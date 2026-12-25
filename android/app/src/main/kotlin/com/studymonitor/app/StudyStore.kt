package com.studymonitor.app

import android.content.ContentValues
import android.content.Context
import android.database.Cursor
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import com.studymonitor.core.Activity
import com.studymonitor.core.SessionInterval
import com.studymonitor.core.SessionSnapshot
import com.studymonitor.core.StudyDay
import com.studymonitor.core.TimeCategory
import com.studymonitor.core.WeeklySchedule
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import kotlin.math.roundToInt

data class SessionRecord(
    val id: Long,
    val date: LocalDate,
    val startedAt: Instant,
    val creditedSeconds: Int,
    val elapsedSeconds: Int,
    val intervals: List<SessionInterval> = emptyList(),
) {
    val absences get() = intervals.count { it.category == TimeCategory.ABSENCE }
}

/**
 * Local database with schedules, days, sessions and settings. It stores times
 * and categories only, never images. All methods block; call them off the main
 * thread.
 */
class StudyStore(private val context: Context, name: String? = "study_monitor.db") : SQLiteOpenHelper(context, name, null, 1) {

    override fun onConfigure(db: SQLiteDatabase) {
        db.setForeignKeyConstraintsEnabled(true)
        // Overwrites deleted records instead of only releasing their space.
        db.rawQuery("PRAGMA secure_delete = ON", null).use { it.moveToFirst() }
    }

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE setting (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        db.execSQL("CREATE TABLE day_override (date TEXT PRIMARY KEY, minutes INTEGER NOT NULL)")
        db.execSQL(
            "CREATE TABLE day (date TEXT PRIMARY KEY, required_seconds INTEGER NOT NULL, " +
                "adjustment_seconds INTEGER NOT NULL DEFAULT 0)",
        )
        db.execSQL(
            "CREATE TABLE session (id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT NOT NULL REFERENCES day(date), " +
                "started_at INTEGER NOT NULL, credited_seconds REAL NOT NULL DEFAULT 0, elapsed_seconds REAL NOT NULL DEFAULT 0)",
        )
        db.execSQL("CREATE INDEX session_date ON session(date)")
        db.execSQL(
            "CREATE TABLE interval (session_id INTEGER NOT NULL REFERENCES session(id) ON DELETE CASCADE, " +
                "start_seconds REAL NOT NULL, end_seconds REAL NOT NULL, category TEXT NOT NULL, activity TEXT)",
        )
        db.execSQL("CREATE INDEX interval_session ON interval(session_id)")
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) = Unit

    // ---------------------------------------------------------------- settings

    fun setting(key: String): String? =
        readableDatabase.rawQuery("SELECT value FROM setting WHERE key = ?", arrayOf(key)).firstOrNull { getString(0) }

    fun putSetting(key: String, value: String) {
        val values = ContentValues().apply { put("key", key); put("value", value) }
        writableDatabase.insertWithOnConflict("setting", null, values, SQLiteDatabase.CONFLICT_REPLACE)
    }

    fun schedule(): WeeklySchedule = setting(KEY_SCHEDULE)?.let(WeeklySchedule::decode) ?: WeeklySchedule.DEFAULT

    // -------------------------------------------------------------------- days

    /**
     * Makes sure that every day from the setup until [today] exists. Missed days
     * get the schedule that is valid now, because older ones are not stored.
     */
    fun prepareDays(today: LocalDate) {
        val first = setting(KEY_FIRST_DAY)?.let(LocalDate::parse) ?: return
        inTransaction { db ->
            var date = maxOf(first, today.minusDays(MAX_BACKFILL_DAYS))
            while (date <= today) {
                val values = ContentValues().apply { put("date", date.toString()); put("required_seconds", requiredSeconds(date)) }
                db.insertWithOnConflict("day", null, values, SQLiteDatabase.CONFLICT_IGNORE)
                date = date.plusDays(1)
            }
        }
    }

    fun day(date: LocalDate): StudyDay = days(date, date).firstOrNull() ?: StudyDay(date, requiredSeconds(date), 0)

    /** Recorded days, oldest first. */
    fun days(from: LocalDate, to: LocalDate): List<StudyDay> = readableDatabase.rawQuery(
        "SELECT d.date, d.required_seconds, d.adjustment_seconds + COALESCE((SELECT SUM(s.credited_seconds) FROM session s " +
            "WHERE s.date = d.date), 0) FROM day d WHERE d.date BETWEEN ? AND ? ORDER BY d.date",
        arrayOf(from.toString(), to.toString()),
    ).toList { StudyDay(LocalDate.parse(getString(0)), getInt(1), wholeSeconds(getDouble(2))) }

    /** The seven days from Monday; days that are still to come follow the schedule. */
    fun week(today: LocalDate): List<StudyDay> {
        val monday = today.minusDays(today.dayOfWeek.value - 1L)
        val recorded = days(monday, monday.plusDays(6)).associateBy { it.date }
        return (0L..6L).map { monday.plusDays(it) }.map { date ->
            // Days before the setup were never planned.
            recorded[date] ?: StudyDay(date, if (date < today) 0 else requiredSeconds(date), 0)
        }
    }

    fun saveSchedule(schedule: WeeklySchedule, today: LocalDate) = inTransaction {
        putSetting(KEY_SCHEDULE, schedule.encode())
        refreshRequirement(today)
    }

    fun setDayGoal(date: LocalDate, minutes: Int) = inTransaction { db ->
        val values = ContentValues().apply { put("date", date.toString()); put("minutes", minutes) }
        db.insertWithOnConflict("day_override", null, values, SQLiteDatabase.CONFLICT_REPLACE)
        refreshRequirement(date)
    }

    /** A parent correction is kept apart from the measured sessions. */
    fun setCreditedMinutes(date: LocalDate, minutes: Int) = inTransaction { db ->
        db.execSQL(
            "UPDATE day SET adjustment_seconds = ? - COALESCE((SELECT SUM(credited_seconds) FROM session WHERE date = ?), 0) WHERE date = ?",
            arrayOf<Any>(minutes * 60, date.toString(), date.toString()),
        )
    }

    private fun requiredSeconds(date: LocalDate): Int {
        val override = readableDatabase
            .rawQuery("SELECT minutes FROM day_override WHERE date = ?", arrayOf(date.toString())).firstOrNull { getInt(0) }
        return 60 * (override ?: schedule().minutesFor(date.dayOfWeek))
    }

    private fun refreshRequirement(date: LocalDate) {
        val values = ContentValues().apply { put("required_seconds", requiredSeconds(date)) }
        writableDatabase.update("day", values, "date = ?", arrayOf(date.toString()))
    }

    // ---------------------------------------------------------------- sessions

    fun createSession(date: LocalDate, startedAt: Instant): Long {
        val values = ContentValues().apply { put("date", date.toString()); put("started_at", startedAt.toEpochMilli()) }
        return writableDatabase.insertOrThrow("session", null, values)
    }

    /** Replaces the stored state, so that a report exists even after a crash. */
    fun saveSession(id: Long, snapshot: SessionSnapshot, intervals: List<SessionInterval>) = inTransaction { db ->
        val totals = ContentValues().apply {
            put("credited_seconds", snapshot.creditedSeconds)
            put("elapsed_seconds", snapshot.elapsedSeconds)
        }
        db.update("session", totals, "id = ?", arrayOf(id.toString()))
        db.delete("interval", "session_id = ?", arrayOf(id.toString()))
        for (interval in intervals) {
            val values = ContentValues().apply {
                put("session_id", id)
                put("start_seconds", interval.start)
                put("end_seconds", interval.end)
                put("category", interval.category.name)
                put("activity", interval.activity?.name)
            }
            db.insertOrThrow("interval", null, values)
        }
    }

    /** Seconds per category over all sessions of these days. */
    fun categorySeconds(from: LocalDate, to: LocalDate): Map<TimeCategory, Double> = readableDatabase.rawQuery(
        "SELECT i.category, SUM(i.end_seconds - i.start_seconds) FROM interval i JOIN session s ON s.id = i.session_id " +
            "WHERE s.date BETWEEN ? AND ? GROUP BY i.category",
        arrayOf(from.toString(), to.toString()),
    ).toList { TimeCategory.valueOf(getString(0)) to getDouble(1) }.toMap()

    /** Newest first; sessions in which nothing was measured are left out. */
    fun sessions(limit: Int): List<SessionRecord> = readableDatabase.rawQuery(
        "$SELECT_SESSION WHERE elapsed_seconds >= 1 ORDER BY started_at DESC LIMIT ?", arrayOf(limit.toString()),
    ).toList { sessionRecord() }

    fun session(id: Long): SessionRecord? {
        val arguments = arrayOf(id.toString())
        val record = readableDatabase.rawQuery("$SELECT_SESSION WHERE id = ?", arguments).firstOrNull { sessionRecord() }
        val intervals = readableDatabase.rawQuery(
            "SELECT start_seconds, end_seconds, category, activity FROM interval WHERE session_id = ? ORDER BY start_seconds", arguments,
        ).toList {
            SessionInterval(getDouble(0), getDouble(1), TimeCategory.valueOf(getString(2)), getString(3)?.let(Activity::valueOf))
        }
        return record?.copy(intervals = intervals)
    }

    private fun Cursor.sessionRecord() = SessionRecord(
        getLong(0), LocalDate.parse(getString(1)), Instant.ofEpochMilli(getLong(2)), wholeSeconds(getDouble(3)), wholeSeconds(getDouble(4)),
    )

    // ---------------------------------------------------------------- deletion

    /** Removes days and sessions before [first]; the settings stay. */
    fun deleteBefore(first: LocalDate) = inTransaction { db ->
        val limit = arrayOf(first.toString())
        db.delete("session", "date < ?", limit)
        db.delete("day", "date < ?", limit)
        db.delete("day_override", "date < ?", limit)
        val start = setting(KEY_FIRST_DAY)?.let(LocalDate::parse)
        // Otherwise the deleted days would come back as missed days.
        if (start != null && start < first) putSetting(KEY_FIRST_DAY, first.toString())
    }

    /** Removes the whole database; the next use creates an empty one. */
    fun deleteAll() {
        val name = databaseName
        close()
        if (name != null) context.deleteDatabase(name)
    }

    private fun <T> inTransaction(block: (SQLiteDatabase) -> T): T {
        val db = writableDatabase
        db.beginTransaction()
        try {
            return block(db).also { db.setTransactionSuccessful() }
        } finally {
            db.endTransaction()
        }
    }

    companion object {
        const val KEY_SCHEDULE = "schedule"
        const val KEY_FIRST_DAY = "first_day"
        private const val MAX_BACKFILL_DAYS = 366L
        private const val SELECT_SESSION = "SELECT id, date, started_at, credited_seconds, elapsed_seconds FROM session"

        /** Rounding keeps a goal that was reached at 3599.9999 seconds complete. */
        private fun wholeSeconds(value: Double) = value.roundToInt().coerceAtLeast(0)

        private inline fun <T> Cursor.toList(read: Cursor.() -> T): List<T> = use {
            buildList { while (moveToNext()) add(read()) }
        }

        private inline fun <T : Any> Cursor.firstOrNull(read: Cursor.() -> T?): T? = use { if (moveToFirst()) read() else null }
    }
}

fun Instant.localTime() = atZone(ZoneId.systemDefault()).toLocalTime()
