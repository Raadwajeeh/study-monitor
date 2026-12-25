package com.studymonitor.core

import java.time.DayOfWeek
import java.time.LocalDate

/** Required minutes per weekday; zero means a rest day. */
data class WeeklySchedule(val minutes: Map<DayOfWeek, Int>) {
    fun minutesFor(day: DayOfWeek) = minutes[day] ?: 0

    fun encode() = DayOfWeek.entries.joinToString(",") { minutesFor(it).toString() }

    companion object {
        val DEFAULT = decode("120,90,120,90,60,120,0")

        fun decode(text: String): WeeklySchedule {
            val values = text.split(",").map { it.trim().toInt().coerceIn(0, 24 * 60) }
            require(values.size == 7) { "A weekly schedule has seven days" }
            return WeeklySchedule(DayOfWeek.entries.zip(values).toMap())
        }
    }
}

enum class DayStatus { NOT_STARTED, IN_PROGRESS, COMPLETED, NOT_COMPLETED, REST_DAY }

data class StudyDay(val date: LocalDate, val requiredSeconds: Int, val creditedSeconds: Int) {
    val isRestDay get() = requiredSeconds <= 0
    val remainingSeconds get() = (requiredSeconds - creditedSeconds).coerceAtLeast(0)
    val progress get() = if (requiredSeconds > 0) (creditedSeconds.toFloat() / requiredSeconds).coerceAtMost(1f) else 0f

    fun status(today: LocalDate): DayStatus = when {
        isRestDay -> DayStatus.REST_DAY
        creditedSeconds >= requiredSeconds -> DayStatus.COMPLETED
        date < today -> DayStatus.NOT_COMPLETED
        creditedSeconds > 0 -> DayStatus.IN_PROGRESS
        else -> DayStatus.NOT_STARTED
    }
}

data class PeriodSummary(val studySeconds: Int, val studyDays: Int, val completedDays: Int) {
    val completionRate get() = if (studyDays > 0) completedDays.toFloat() / studyDays else 0f

    companion object {
        /** Today counts as a study day only once it is completed, because it is not over yet. */
        fun of(days: List<StudyDay>, today: LocalDate): PeriodSummary {
            val completed = days.count { it.status(today) == DayStatus.COMPLETED }
            val missed = days.count { it.status(today) == DayStatus.NOT_COMPLETED }
            return PeriodSummary(days.sumOf { it.creditedSeconds }, completed + missed, completed)
        }

        /** Consecutive completed study days up to today; rest days do not break it. */
        fun streak(days: List<StudyDay>, today: LocalDate): Int {
            var count = 0
            for (day in days.filter { it.date <= today }.sortedByDescending { it.date }) {
                when (day.status(today)) {
                    DayStatus.COMPLETED -> count++
                    DayStatus.NOT_COMPLETED -> return count
                    else -> Unit
                }
            }
            return count
        }
    }
}
