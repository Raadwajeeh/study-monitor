package com.studymonitor.core

import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min

enum class SessionState { IDLE, WAITING, ACTIVE, AUTOMATIC_PAUSE, MANUAL_PAUSE, COMPLETED, STOPPED }

enum class TimeCategory {
    CREDITED, PROVISIONAL, WAITING_INITIAL_PRESENCE, ABSENCE, RETURN_CONFIRMATION, MANUAL_PAUSE,
    CAMERA_INTERRUPTION, STALE_OBSERVATION, UNRESOLVED, PHONE_USE, UNCONFIRMED_PRESENCE,
    /** The app was not in the foreground, so its camera was off. */
    APP_LEFT,
}

/** One stretch of session time with a single category, in seconds since the session started. */
data class SessionInterval(val start: Double, val end: Double, val category: TimeCategory, val activity: Activity?) {
    val duration get() = end - start
}

data class SessionSnapshot(
    val state: SessionState,
    val goalSeconds: Double,
    val previouslyCreditedSeconds: Double,
    val seconds: Map<TimeCategory, Double>,
) {
    val creditedSeconds get() = seconds[TimeCategory.CREDITED] ?: 0.0
    val elapsedSeconds get() = seconds.values.sum()
    val dayCreditedSeconds get() = previouslyCreditedSeconds + creditedSeconds
    val remainingSeconds get() = max(0.0, goalSeconds - dayCreditedSeconds)
    val progress get() = if (goalSeconds > 0) min(1.0, dayCreditedSeconds / goalSeconds) else 0.0
    val running get() = state != SessionState.IDLE && state != SessionState.STOPPED && state != SessionState.COMPLETED
}

/**
 * Owns the lifecycle and non-overlapping time accounting of one session.
 *
 * Only this class advances credited time. All times are monotonic seconds, and
 * elapsed time always equals the sum of all categories.
 */
class SessionController(private val goalSeconds: Double, private val previouslyCreditedSeconds: Double = 0.0) {
    var state = SessionState.IDLE
        private set
    private var startedAt = 0.0
    private var lastTick = 0.0
    private var category = TimeCategory.WAITING_INITIAL_PRESENCE
    private var activity = Activity.PRESENT
    private var confirmedOnce = false
    private var latest: PresenceDecision? = null
    private val ledger = mutableListOf<SessionInterval>()

    val intervals: List<SessionInterval> get() = ledger.toList()

    fun start(now: Double) {
        if (state != SessionState.IDLE) return
        startedAt = now
        lastTick = now
        state = SessionState.WAITING
        completeIfReached()
    }

    fun tick(now: Double): SessionSnapshot {
        advance(now)
        return snapshot()
    }

    /** Applies a decision; [hold] withholds credit and names the reason. */
    fun update(decision: PresenceDecision, now: Double, hold: TimeCategory? = null) {
        latest = decision
        advance(now)
        if (!isRunning() || state == SessionState.MANUAL_PAUSE) return
        val next = categoryFor(decision, hold)
        if (category == TimeCategory.PROVISIONAL && next != TimeCategory.PROVISIONAL) {
            resolveProvisional(if (next == TimeCategory.CREDITED || next == TimeCategory.ABSENCE) next else TimeCategory.UNRESOLVED)
        }
        state = when {
            next == TimeCategory.CREDITED -> SessionState.ACTIVE
            next == TimeCategory.WAITING_INITIAL_PRESENCE || !confirmedOnce -> SessionState.WAITING
            else -> SessionState.AUTOMATIC_PAUSE
        }
        if (next == TimeCategory.CREDITED) confirmedOnce = true
        category = next
        completeIfReached()
    }

    /** Labels credited time from now on. Labels never change the credited amount. */
    fun setActivity(value: Activity, now: Double) {
        if (value == activity) return
        advance(now)
        activity = value
    }

    fun pause(now: Double) {
        advance(now)
        if (!isRunning() || state == SessionState.MANUAL_PAUSE) return
        if (category == TimeCategory.PROVISIONAL) resolveProvisional(TimeCategory.UNRESOLVED)
        state = SessionState.MANUAL_PAUSE
        category = TimeCategory.MANUAL_PAUSE
    }

    /** Ends a break only for a student who is visible now. */
    fun resume(now: Double, maxDecisionAge: Double): Boolean {
        advance(now)
        val decision = latest
        if (state != SessionState.MANUAL_PAUSE || decision == null) return false
        if (!decision.credits || now - decision.time > maxDecisionAge + 1e-9) return false
        state = SessionState.ACTIVE
        category = TimeCategory.CREDITED
        confirmedOnce = true
        return true
    }

    fun stop(now: Double) {
        advance(now)
        if (!isRunning()) return
        if (category == TimeCategory.PROVISIONAL) resolveProvisional(TimeCategory.UNRESOLVED)
        state = SessionState.STOPPED
    }

    fun snapshot() = SessionSnapshot(
        state, goalSeconds, previouslyCreditedSeconds,
        ledger.groupBy { it.category }.mapValues { entry -> entry.value.sumOf { it.duration } },
    )

    private fun isRunning() = state != SessionState.IDLE && state != SessionState.STOPPED && state != SessionState.COMPLETED

    private fun credited() = ledger.filter { it.category == TimeCategory.CREDITED }.sumOf { it.duration }

    private fun advance(now: Double) {
        if (!isRunning() || now <= lastTick) return
        if (category == TimeCategory.CREDITED && goalSeconds > 0) {
            val allowed = max(0.0, goalSeconds - previouslyCreditedSeconds - credited())
            append(lastTick, lastTick + min(now - lastTick, allowed))
            lastTick = now
            completeIfReached()
        } else {
            append(lastTick, now)
            lastTick = now
        }
    }

    private fun completeIfReached() {
        if (!isRunning() || goalSeconds <= 0) return
        if (previouslyCreditedSeconds + credited() + 1e-9 < goalSeconds) return
        if (category == TimeCategory.PROVISIONAL) resolveProvisional(TimeCategory.UNRESOLVED)
        state = SessionState.COMPLETED
    }

    private fun append(start: Double, end: Double) {
        if (end - start <= 0) return
        add(ledger, SessionInterval(start - startedAt, end - startedAt, category, activity.takeIf { category == TimeCategory.CREDITED }))
    }

    private fun add(target: MutableList<SessionInterval>, next: SessionInterval) {
        val last = target.lastOrNull()
        if (last != null && last.category == next.category && last.activity == next.activity && abs(last.end - next.start) <= 1e-7) {
            target[target.lastIndex] = last.copy(end = next.end)
        } else {
            target += next
        }
    }

    private fun resolveProvisional(into: TimeCategory) {
        val merged = mutableListOf<SessionInterval>()
        for (interval in ledger) {
            val credited = into == TimeCategory.CREDITED
            add(merged, if (interval.category == TimeCategory.PROVISIONAL) interval.copy(category = into, activity = activity.takeIf { credited }) else interval)
        }
        ledger.clear()
        ledger += merged
    }

    private fun categoryFor(decision: PresenceDecision, hold: TimeCategory?): TimeCategory = hold ?: when (decision.state) {
        PresenceState.PRESENT -> TimeCategory.CREDITED
        PresenceState.UNCERTAIN, PresenceState.ABSENCE_PENDING -> TimeCategory.PROVISIONAL
        PresenceState.ABSENT -> TimeCategory.ABSENCE
        PresenceState.RETURN_PENDING -> TimeCategory.RETURN_CONFIRMATION
        PresenceState.CAMERA_INTERRUPTED -> if (decision.stale) TimeCategory.STALE_OBSERVATION else TimeCategory.CAMERA_INTERRUPTION
        PresenceState.WAITING -> when {
            !confirmedOnce -> TimeCategory.WAITING_INITIAL_PRESENCE
            // The camera has just been reopened; nobody was observed to leave.
            !decision.cameraAvailable -> TimeCategory.CAMERA_INTERRUPTION
            else -> TimeCategory.ABSENCE
        }
    }
}
