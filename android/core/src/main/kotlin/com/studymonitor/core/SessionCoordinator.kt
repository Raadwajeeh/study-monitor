package com.studymonitor.core

import kotlin.math.max
import kotlin.math.min

/** The one message that explains what the timer is doing now. */
enum class SessionMessage(val tone: Tone) {
    STARTING(Tone.NEUTRAL), SIT_DOWN(Tone.NEUTRAL), CONFIRMING(Tone.NEUTRAL), STUDYING(Tone.GOOD),
    NOT_SEEN(Tone.WARNING), AWAY(Tone.WARNING), SEVERAL_PEOPLE(Tone.WARNING), PHONE(Tone.WARNING),
    RESPOND(Tone.WARNING), RESPOND_EXPIRED(Tone.WARNING), PAUSED(Tone.NEUTRAL), COMPLETED(Tone.GOOD),
    CAMERA_UNAVAILABLE(Tone.PROBLEM), CAMERA_SLOW(Tone.WARNING), MODELS_FAILED(Tone.PROBLEM);

    enum class Tone { GOOD, NEUTRAL, WARNING, PROBLEM }
}

data class LiveSnapshot(
    val session: SessionSnapshot,
    val message: SessionMessage,
    val studentVisible: Boolean,
    val indicators: StudyIndicators?,
    /** Seconds left to answer the "are you still there?" question. */
    val promptSecondsLeft: Double?,
    val promptCount: Int,
)

/**
 * Single owner of presence decisions and session updates.
 *
 * It has no Android dependency and is not thread-safe: the caller must use it
 * from one thread, call [observe] for each analysed frame, and [tick] regularly
 * so that a stalled camera or model stops the timer.
 */
class SessionCoordinator(private val settings: TrackingSettings, goalSeconds: Double, previouslyCreditedSeconds: Double) {
    private val tracker = PresenceTracker(settings)
    private var estimator = StudyIndicatorEstimator(settings)
    private val engine = PresenceEngine(settings)
    private val session = SessionController(goalSeconds, previouslyCreditedSeconds)

    private var decision = engine.evaluate(0.0)
    private var tracking: TrackingResult? = null
    private var indicators: StudyIndicators? = null
    private var cameraOpenedAt: Double? = null
    private var cameraFailed = false
    private var appLeft = false
    private var modelsFailed = false
    private var lastObservationAt: Double? = null
    private var hold: TimeCategory? = null

    private var promptStartedAt: Double? = null
    private var promptTimedOut = false
    private var promptAnsweredAt: Double? = null
    private var promptCount = 0

    val intervals get() = session.intervals

    fun start(now: Double) = session.start(now)

    fun cameraOpened(now: Double) {
        cameraFailed = false
        appLeft = false
        cameraOpenedAt = now
        lastObservationAt = null
        tracking = null
        indicators = null
        tracker.reset()
        estimator = StudyIndicatorEstimator(settings)
        apply(engine.cameraReopened(now), now)
    }

    fun cameraFailed(now: Double) = closeCamera(now, failed = true)

    /** Android gives the camera only to a visible app, so leaving it stops the timer. */
    fun appLeft(now: Double) {
        appLeft = true
        closeCamera(now, failed = false)
    }

    private fun closeCamera(now: Double, failed: Boolean) {
        cameraFailed = failed
        cameraOpenedAt = null
        lastObservationAt = null
        tracking = null
        indicators = null
        apply(engine.cameraLost(now), now)
    }

    fun modelsFailed(now: Double) {
        modelsFailed = true
        closeCamera(now, failed = false)
    }

    /** One analysed frame, captured at [capturedAt]. Outdated or reordered results are ignored. */
    fun observe(scene: SceneObservation, frame: GrayFrame, capturedAt: Double, now: Double) {
        val opened = cameraOpenedAt ?: return
        if (capturedAt < opened || lastObservationAt.let { it != null && capturedAt <= it }) return
        if (now - capturedAt > settings.maxObservationAgeSeconds) {
            tick(now)
            return
        }
        lastObservationAt = capturedAt
        val result = tracker.update(scene.people, capturedAt)
        val estimate = estimator.update(frame, scene.objects, result, capturedAt)
        tracking = result
        indicators = estimate
        session.setActivity(estimate.activity, now)
        apply(engine.observe(result, capturedAt, now), now)
    }

    /** Watchdog and clock; stops credit when observations no longer arrive. */
    fun tick(now: Double) {
        val opened = cameraOpenedAt
        if (opened == null) {
            session.tick(now)
            return
        }
        val since = lastObservationAt ?: opened
        val deadline = since + settings.maxObservationAgeSeconds
        if (now > deadline) {
            // Credit ends at the moment the last observation became too old.
            val next = engine.noObservation(since, now)
            session.update(next, deadline)
            apply(next, now)
        } else if (lastObservationAt != null) {
            apply(engine.evaluate(now), now)
        } else {
            session.tick(now)
        }
    }

    fun confirmPresence(now: Double) {
        promptAnsweredAt = now
        closePrompt()
        apply(decision, now)
    }

    fun pause(now: Double) {
        session.pause(now)
        closePrompt()
    }

    fun resume(now: Double): Boolean {
        val resumed = session.resume(now, settings.maxObservationAgeSeconds)
        if (resumed) confirmPresence(now) // Pressing the button also answers the question.
        return resumed
    }

    fun stop(now: Double) = session.stop(now)

    fun snapshot(now: Double): LiveSnapshot {
        val current = session.tick(now)
        return LiveSnapshot(
            session = current,
            message = describe(current),
            studentVisible = tracking?.selected.let { it != null && it.missingSeconds <= 0 },
            indicators = indicators,
            promptSecondsLeft = promptStartedAt?.let { max(0.0, settings.stillnessResponseSeconds - (now - it)) },
            promptCount = promptCount,
        )
    }

    private fun apply(next: PresenceDecision, now: Double) {
        decision = next
        hold = creditHold(next, now)
        session.update(next, now, hold)
    }

    /** Decides whether a present student's time must be withheld, and why. */
    private fun creditHold(decision: PresenceDecision, now: Double): TimeCategory? {
        val current = indicators
        if (decision.state != PresenceState.PRESENT || current == null) {
            closePrompt()
            return if (appLeft) TimeCategory.APP_LEFT else null
        }
        updatePrompt(current, now)
        return when {
            promptTimedOut -> TimeCategory.UNCONFIRMED_PRESENCE
            settings.phoneBlockingEnabled && current.phoneInUse -> TimeCategory.PHONE_USE
            else -> null
        }
    }

    private fun updatePrompt(current: StudyIndicators, now: Double) {
        if (!settings.stillnessPromptEnabled) return
        val still = min(current.stillSeconds ?: 0.0, promptAnsweredAt?.let { max(0.0, now - it) } ?: Double.MAX_VALUE)
        if (still < settings.stillnessPromptSeconds) {
            closePrompt()
            return
        }
        val started = promptStartedAt
        if (started == null) {
            if (session.state != SessionState.ACTIVE) return
            promptStartedAt = now
            promptCount++
        } else if (now - started >= settings.stillnessResponseSeconds) {
            promptTimedOut = true
        }
    }

    private fun closePrompt() {
        promptStartedAt = null
        promptTimedOut = false
    }

    private fun describe(current: SessionSnapshot): SessionMessage = when {
        modelsFailed -> SessionMessage.MODELS_FAILED
        current.state == SessionState.COMPLETED -> SessionMessage.COMPLETED
        current.state == SessionState.MANUAL_PAUSE -> SessionMessage.PAUSED
        cameraFailed -> SessionMessage.CAMERA_UNAVAILABLE
        cameraOpenedAt == null || decision.state == PresenceState.WAITING && lastObservationAt == null -> SessionMessage.STARTING
        promptTimedOut -> SessionMessage.RESPOND_EXPIRED
        promptStartedAt != null -> SessionMessage.RESPOND
        hold == TimeCategory.PHONE_USE -> SessionMessage.PHONE
        else -> when (decision.state) {
            PresenceState.PRESENT -> SessionMessage.STUDYING
            PresenceState.CAMERA_INTERRUPTED -> if (lastObservationAt == null) SessionMessage.STARTING else SessionMessage.CAMERA_SLOW
            PresenceState.RETURN_PENDING -> SessionMessage.CONFIRMING
            else -> when {
                decision.ambiguous -> SessionMessage.SEVERAL_PEOPLE
                decision.provisional -> SessionMessage.NOT_SEEN
                decision.state == PresenceState.ABSENT -> SessionMessage.AWAY
                else -> SessionMessage.SIT_DOWN
            }
        }
    }
}
