package com.studymonitor.core

/** How readily a phone, a book or an absence is recognised. */
enum class Sensitivity { LOW, BALANCED, HIGH }

/**
 * Detection thresholds, with the same meaning and defaults as the desktop
 * application. The object thresholds were measured there for EfficientDet-Lite2
 * on 809 COCO photos; none of the values was validated with children at a desk.
 */
data class TrackingSettings(
    val absenceConfirmationSeconds: Double = 5.0,
    val returnConfirmationSeconds: Double = 2.0,
    val maxObservationAgeSeconds: Double = 2.0,
    val trackExpirationSeconds: Double = 2.0,
    val uncertainToleranceSeconds: Double = 1.0,
    val minPresenceEvidence: Double = 0.45,
    val minIouForAssociation: Double = 0.12,
    val maxCenterDistance: Double = 0.30,
    val inferenceFps: Double = 4.0,
    val faceInferenceFps: Double = 2.0,
    val minPoseConfidence: Double = 0.45,
    val minPersonConfidence: Double = 0.38,
    val minFaceConfidence: Double = 0.50,
    val otherPersonExclusionSeconds: Double = 20.0,
    val phoneBlockingEnabled: Boolean = true,
    val phoneConfirmationSeconds: Double = 5.0,
    val phoneObservedRatio: Double = 0.4,
    val phoneMinConfidence: Double = 0.34,
    val bookMinConfidence: Double = 0.30,
    val laptopMinConfidence: Double = 0.22,
    val headAwayYawDegrees: Double = 30.0,
    val headDownPitchDegrees: Double = 0.0,
    val headAwayNoseRatio: Double = 0.18,
    val handMovementRatio: Double = 0.05,
    val stillnessPromptEnabled: Boolean = true,
    val stillnessPromptSeconds: Double = 120.0,
    val stillnessResponseSeconds: Double = 30.0,
    val motionPixelThreshold: Double = 10.0,
    val motionMinFraction: Double = 0.01,
) {
    fun with(sensitivity: Sensitivity): TrackingSettings = when (sensitivity) {
        Sensitivity.LOW -> copy(
            phoneMinConfidence = 0.46, bookMinConfidence = 0.40, laptopMinConfidence = 0.34,
            phoneConfirmationSeconds = 8.0, absenceConfirmationSeconds = 8.0,
        )
        Sensitivity.BALANCED -> this
        Sensitivity.HIGH -> copy(
            phoneMinConfidence = 0.28, bookMinConfidence = 0.24, laptopMinConfidence = 0.16,
            phoneConfirmationSeconds = 3.0, absenceConfirmationSeconds = 3.0,
        )
    }
}
