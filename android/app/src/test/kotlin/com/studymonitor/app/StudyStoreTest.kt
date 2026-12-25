package com.studymonitor.app

import com.studymonitor.core.Activity
import com.studymonitor.core.SessionInterval
import com.studymonitor.core.SessionSnapshot
import com.studymonitor.core.SessionState
import com.studymonitor.core.TimeCategory
import com.studymonitor.core.WeeklySchedule
import java.time.DayOfWeek
import java.time.Instant
import java.time.LocalDate
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [28, 36], application = android.app.Application::class)
class StudyStoreTest {
    private val store = StudyStore(RuntimeEnvironment.getApplication(), null)
    private val monday = LocalDate.of(2026, 1, 5)
    private val schedule = WeeklySchedule(DayOfWeek.entries.associateWith { if (it == DayOfWeek.SUNDAY) 0 else 60 })

    @After fun close() = store.close()

    private fun setUp(first: LocalDate) {
        store.saveSchedule(schedule, first)
        store.putSetting(StudyStore.KEY_FIRST_DAY, first.toString())
    }

    private fun save(id: Long, vararg intervals: SessionInterval) {
        val seconds = intervals.groupBy { it.category }.mapValues { (_, list) -> list.sumOf { it.duration } }
        store.saveSession(id, SessionSnapshot(SessionState.ACTIVE, 3600.0, 0.0, seconds), intervals.toList())
    }

    @Test fun missedDaysAreFilledAndEarlierDaysAreNotPlanned() {
        setUp(monday.plusDays(1))
        val friday = monday.plusDays(4)
        store.prepareDays(friday)
        assertEquals(listOf(0, 3600, 3600, 3600, 3600, 3600, 0), store.week(friday).map { it.requiredSeconds })
        assertEquals(4, store.days(monday, friday).size)
    }

    @Test fun autosaveReplacesTheSessionInsteadOfAddingToIt() {
        setUp(monday)
        store.prepareDays(monday)
        val id = store.createSession(monday, Instant.EPOCH)
        save(id, SessionInterval(0.0, 15.0, TimeCategory.CREDITED, Activity.WRITING))
        save(
            id, SessionInterval(0.0, 30.0, TimeCategory.CREDITED, Activity.WRITING),
            SessionInterval(30.0, 50.0, TimeCategory.ABSENCE, null), SessionInterval(50.0, 60.0, TimeCategory.PHONE_USE, null),
        )
        assertEquals(30, store.day(monday).creditedSeconds)
        val record = store.session(id)!!
        assertEquals(60, record.elapsedSeconds)
        assertEquals(3, record.intervals.size)
        assertEquals(Activity.WRITING, record.intervals.first().activity)
        assertEquals(1, record.absences)
        assertEquals(20.0, store.categorySeconds(monday, monday)[TimeCategory.ABSENCE]!!, 1e-6)
        assertNull(store.categorySeconds(monday.plusDays(1), monday.plusDays(2))[TimeCategory.ABSENCE])
    }

    @Test fun parentCorrectionSetsTheDayTotalAndKeepsTheSession() {
        setUp(monday)
        store.prepareDays(monday)
        val id = store.createSession(monday, Instant.EPOCH)
        save(id, SessionInterval(0.0, 600.0, TimeCategory.CREDITED, Activity.PRESENT))
        store.setCreditedMinutes(monday, 25)
        assertEquals(25 * 60, store.day(monday).creditedSeconds)
        assertEquals(600, store.session(id)!!.creditedSeconds)
        store.setCreditedMinutes(monday, 0)
        assertEquals(0, store.day(monday).creditedSeconds)
    }

    @Test fun oldRecordsAreDeletedAndDoNotComeBackAsMissedDays() {
        setUp(monday)
        store.prepareDays(monday.plusDays(4))
        val old = store.createSession(monday, Instant.EPOCH)
        save(old, SessionInterval(0.0, 600.0, TimeCategory.CREDITED, Activity.PRESENT))
        store.deleteBefore(monday.plusDays(2))
        store.prepareDays(monday.plusDays(4))
        assertNull(store.session(old))
        assertEquals(3, store.days(monday, monday.plusDays(4)).size)
        assertEquals(schedule, store.schedule())
    }

    @Test fun newScheduleChangesTodayButNotThePastOrAnOwnGoal() {
        setUp(monday)
        store.prepareDays(monday.plusDays(1))
        store.saveSchedule(WeeklySchedule(DayOfWeek.entries.associateWith { 30 }), monday.plusDays(1))
        assertEquals(3600, store.day(monday).requiredSeconds)
        assertEquals(1800, store.day(monday.plusDays(1)).requiredSeconds)
        store.setDayGoal(monday.plusDays(1), 45)
        store.saveSchedule(schedule, monday.plusDays(1))
        assertEquals(45 * 60, store.day(monday.plusDays(1)).requiredSeconds)
    }
}
