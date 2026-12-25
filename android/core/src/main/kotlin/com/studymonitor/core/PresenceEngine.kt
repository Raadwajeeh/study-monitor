package com.studymonitor.core

enum class PresenceState { WAITING, PRESENT, UNCERTAIN, ABSENCE_PENDING, ABSENT, RETURN_PENDING, CAMERA_INTERRUPTED }

data class PresenceDecision(
    val time: Double,
    val state: PresenceState,
    val cameraAvailable: Boolean,
    val stale: Boolean = false,
    val ambiguous: Boolean = false,
    val trackId: Int? = null,
) {
    val credits get() = state == PresenceState.PRESENT
    val provisional get() = state == PresenceState.ABSENCE_PENDING || state == PresenceState.UNCERTAIN
}

/** Determines physical presence only; never infers attention or activity. */
class PresenceEngine(private val settings: TrackingSettings) {
    private var state = PresenceState.WAITING
    private var everPresent = false
    private var absenceStarted: Double? = null
    private var returnStarted: Double? = null
    private var uncertainStarted: Double? = null
    private var observationTime: Double? = null
    private var cameraAvailable = false
    private var tracking: TrackingResult? = null

    /** A new observation, made at [observedAt] and evaluated at [now]. */
    fun observe(result: TrackingResult, observedAt: Double, now: Double): PresenceDecision {
        tracking = result
        observationTime = observedAt
        cameraAvailable = true
        return evaluate(now)
    }

    fun cameraLost(now: Double): PresenceDecision {
        cameraAvailable = false
        observationTime = now
        tracking = null
        return evaluate(now)
    }

    /** The camera works, but no observation has arrived since [since]. */
    fun noObservation(since: Double, now: Double): PresenceDecision {
        cameraAvailable = true
        observationTime = since
        tracking = null
        return evaluate(now)
    }

    /** Forget observations after the camera was reopened, but not that somebody was present. */
    fun cameraReopened(now: Double): PresenceDecision {
        state = PresenceState.WAITING
        everPresent = false
        discardWindows()
        observationTime = null
        cameraAvailable = false
        tracking = null
        return evaluate(now)
    }

    fun evaluate(now: Double): PresenceDecision {
        val observed = observationTime
        val fresh = observed != null && now - observed <= settings.maxObservationAgeSeconds + EPSILON
        if (!cameraAvailable || !fresh) {
            discardWindows()
            state = if (observed == null) PresenceState.WAITING else PresenceState.CAMERA_INTERRUPTED
            return decision(now, stale = cameraAvailable)
        }
        val result = tracking
        val track = result?.selected
        val reliable = track != null && track.missingSeconds <= EPSILON && track.evidence >= settings.minPresenceEvidence
        state = when {
            result?.ambiguous == true -> whenAmbiguous(now)
            reliable -> whenSeen(now)
            else -> whenMissing(now)
        }
        return decision(now)
    }

    private fun whenAmbiguous(now: Double): PresenceState {
        returnStarted = null
        if (!everPresent) return PresenceState.WAITING
        val started = uncertainStarted ?: now.also { uncertainStarted = it }
        if (now - started <= settings.uncertainToleranceSeconds) return PresenceState.UNCERTAIN
        val absent = absenceStarted ?: started.also { absenceStarted = it }
        return if (reached(absent, settings.absenceConfirmationSeconds, now)) PresenceState.ABSENT else PresenceState.ABSENCE_PENDING
    }

    private fun whenSeen(now: Double): PresenceState {
        uncertainStarted = null
        if (state == PresenceState.PRESENT || state == PresenceState.ABSENCE_PENDING || state == PresenceState.UNCERTAIN) {
            // A recovery before confirmation keeps the provisional time.
            absenceStarted = null
            returnStarted = null
            return PresenceState.PRESENT
        }
        absenceStarted = null
        val started = returnStarted ?: now.also { returnStarted = it }
        if (!reached(started, settings.returnConfirmationSeconds, now)) return PresenceState.RETURN_PENDING
        everPresent = true
        returnStarted = null
        return PresenceState.PRESENT
    }

    private fun whenMissing(now: Double): PresenceState {
        returnStarted = null
        if (!everPresent) return PresenceState.WAITING
        val started = absenceStarted ?: now.also { absenceStarted = it }
        return if (reached(started, settings.absenceConfirmationSeconds, now)) PresenceState.ABSENT else PresenceState.ABSENCE_PENDING
    }

    private fun reached(started: Double, required: Double, now: Double) = now - started + EPSILON >= required

    private fun discardWindows() {
        absenceStarted = null
        returnStarted = null
        uncertainStarted = null
    }

    private fun decision(now: Double, stale: Boolean = false) = PresenceDecision(
        time = now,
        state = state,
        cameraAvailable = cameraAvailable,
        stale = stale,
        ambiguous = tracking?.ambiguous == true,
        trackId = tracking?.selected?.id,
    )

    private companion object {
        const val EPSILON = 1e-9
    }
}
