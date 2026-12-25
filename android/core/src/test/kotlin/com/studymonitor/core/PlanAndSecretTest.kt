package com.studymonitor.core

import java.time.DayOfWeek
import java.time.LocalDate
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PlanAndSecretTest {
    private val today = LocalDate.of(2026, 12, 25)

    @Test
    fun `schedule keeps its days`() {
        assertEquals(WeeklySchedule.DEFAULT, WeeklySchedule.decode(WeeklySchedule.DEFAULT.encode()))
        assertEquals(0, WeeklySchedule.DEFAULT.minutesFor(DayOfWeek.SUNDAY))
    }

    @Test
    fun `status depends on time, requirement and date`() {
        assertEquals(DayStatus.REST_DAY, StudyDay(today, 0, 0).status(today))
        assertEquals(DayStatus.NOT_STARTED, StudyDay(today, 60, 0).status(today))
        assertEquals(DayStatus.IN_PROGRESS, StudyDay(today, 60, 30).status(today))
        assertEquals(DayStatus.COMPLETED, StudyDay(today, 60, 60).status(today))
        assertEquals(DayStatus.NOT_COMPLETED, StudyDay(today.minusDays(1), 60, 30).status(today))
    }

    @Test
    fun `summary and streak ignore rest days and an unfinished today`() {
        val days = listOf(
            StudyDay(today, 60, 10), StudyDay(today.minusDays(1), 60, 60), StudyDay(today.minusDays(2), 0, 0),
            StudyDay(today.minusDays(3), 60, 60), StudyDay(today.minusDays(4), 60, 0), StudyDay(today.minusDays(5), 60, 60),
        )
        assertEquals(PeriodSummary(190, 4, 3), PeriodSummary.of(days, today))
        assertEquals(2, PeriodSummary.streak(days, today))
    }

    @Test
    fun `only the right secret matches`() {
        val stored = ParentSecret.hash("geheim1", iterations = 1000)
        assertTrue(ParentSecret.matches("geheim1", stored))
        assertFalse(ParentSecret.matches("geheim2", stored))
        assertFalse(ParentSecret.matches("", stored))
        assertFalse(stored.contains("geheim1"))
        val code = ParentSecret.newRecoveryCode()
        assertEquals(19, code.length)
        assertEquals(code.replace("-", ""), ParentSecret.normalizeCode(code.lowercase()))
    }

    @Test
    fun `five failures lock for a minute`() {
        var limiter = AttemptLimiter()
        repeat(4) { limiter = limiter.afterFailure(1000) }
        assertEquals(0, limiter.secondsLocked(1000))
        limiter = limiter.afterFailure(1000)
        assertTrue(limiter.secondsLocked(2000) in 59..60)
        assertEquals(0, limiter.secondsLocked(62_000))
        // Each further failure doubles the lock, up to one hour.
        assertTrue(limiter.afterFailure(62_000).secondsLocked(62_000) in 120..121)
        repeat(40) { limiter = limiter.afterFailure(0) }
        assertTrue(limiter.secondsLocked(0) in 3600..3601)
    }
}
