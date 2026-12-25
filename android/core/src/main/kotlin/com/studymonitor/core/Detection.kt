package com.studymonitor.core

import kotlin.math.abs
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min

/** Rectangle in image coordinates normalised to 0..1. */
data class Box(val x1: Double, val y1: Double, val x2: Double, val y2: Double) {
    val width get() = max(0.0, x2 - x1)
    val height get() = max(0.0, y2 - y1)
    val area get() = width * height
    val centerX get() = (x1 + x2) / 2
    val centerY get() = (y1 + y2) / 2

    fun intersection(other: Box): Double =
        max(0.0, min(x2, other.x2) - max(x1, other.x1)) * max(0.0, min(y2, other.y2) - max(y1, other.y1))

    fun iou(other: Box): Double {
        val shared = intersection(other)
        val union = area + other.area - shared
        return if (union > 0) shared / union else 0.0
    }

    fun centerDistance(other: Box): Double = hypot(centerX - other.centerX, centerY - other.centerY)

    /** Part of this box that lies inside [other]. */
    fun shareInside(other: Box): Double = if (area > 0) intersection(other) / area else 0.0

    /** True when two boxes are most likely two detections of one body. */
    fun isSameBody(other: Box): Boolean =
        iou(other) >= 0.45 || max(shareInside(other), other.shareInside(this)) >= 0.75
}

data class Landmark(val index: Int, val x: Double, val y: Double, val evidence: Double)

/** Head angles estimated from face landmarks; no identity is derived. */
data class FaceObservation(val box: Box, val yawDegrees: Double, val pitchDegrees: Double)

data class ObjectObservation(val category: String, val box: Box, val confidence: Double)

/** Non-identifying evidence for one visible human candidate. */
data class HumanDetection(
    val box: Box,
    val confidence: Double,
    val landmarks: List<Landmark> = emptyList(),
    val headYawDegrees: Double? = null,
    val headPitchDegrees: Double? = null,
)

data class SceneObservation(val people: List<HumanDetection>, val objects: List<ObjectObservation>)

/** Combines the raw output of the three local models into people and objects. */
object SceneAssembler {
    const val PERSON = "person"
    const val BOOK = "book"
    const val PHONE = "cell phone"
    const val LAPTOP = "laptop"
    val CATEGORIES = listOf(PERSON, BOOK, PHONE, LAPTOP)

    private const val MIN_LANDMARK_EVIDENCE = 0.25
    private const val MIN_POSE_PERSON_OVERLAP = 0.10

    fun assemble(
        poses: List<List<Landmark>>,
        objects: List<ObjectObservation>,
        faces: List<FaceObservation>,
        minPersonConfidence: Double,
    ): SceneObservation {
        val people = mutableListOf<HumanDetection>()
        val personBoxes = objects.filter { it.category == PERSON && it.confidence >= minPersonConfidence }
        val used = mutableSetOf<Int>()
        for (pose in poses) {
            val detection = fromPose(pose) ?: continue
            val best = personBoxes.indices.maxByOrNull { detection.box.iou(personBoxes[it].box) }
            if (best != null && detection.box.iou(personBoxes[best].box) >= MIN_POSE_PERSON_OVERLAP) {
                used += best
                people += detection.copy(
                    box = personBoxes[best].box,
                    confidence = max(detection.confidence, personBoxes[best].confidence),
                )
            } else {
                people += detection
            }
        }
        personBoxes.forEachIndexed { index, person ->
            if (index !in used) people += HumanDetection(person.box, person.confidence)
        }
        return SceneObservation(people.map { withFace(it, faces) }, objects.filter { it.category != PERSON })
    }

    private fun fromPose(pose: List<Landmark>): HumanDetection? {
        val visible = pose
            .filter { it.evidence >= MIN_LANDMARK_EVIDENCE && it.x.isFinite() && it.y.isFinite() }
            .map { it.copy(x = it.x.coerceIn(0.0, 1.0), y = it.y.coerceIn(0.0, 1.0)) }
        if (visible.isEmpty()) return null
        val box = Box(
            (visible.minOf { it.x } - 0.04).coerceIn(0.0, 1.0),
            (visible.minOf { it.y } - 0.06).coerceIn(0.0, 1.0),
            (visible.maxOf { it.x } + 0.04).coerceIn(0.0, 1.0),
            (visible.maxOf { it.y } + 0.06).coerceIn(0.0, 1.0),
        )
        return HumanDetection(box, visible.sumOf { it.evidence } / visible.size, visible)
    }

    private fun withFace(person: HumanDetection, faces: List<FaceObservation>): HumanDetection {
        val face = faces.filter { person.box.iou(it.box) > 0 }.maxByOrNull { person.box.iou(it.box) } ?: return person
        return person.copy(headYawDegrees = face.yawDegrees, headPitchDegrees = face.pitchDegrees)
    }

    /** Head angles from the 478 face-mesh points given as (x, y) pairs. */
    fun face(points: List<Pair<Double, Double>>): FaceObservation? {
        if (points.size <= 263 || points.any { !it.first.isFinite() || !it.second.isFinite() }) return null
        val box = Box(
            points.minOf { it.first }.coerceIn(0.0, 1.0), points.minOf { it.second }.coerceIn(0.0, 1.0),
            points.maxOf { it.first }.coerceIn(0.0, 1.0), points.maxOf { it.second }.coerceIn(0.0, 1.0),
        )
        val (nose, leftEye, rightEye, chin) = listOf(points[1], points[33], points[263], points[152])
        val eyeDistance = max(1e-5, rightEye.first - leftEye.first)
        val eyeX = (leftEye.first + rightEye.first) / 2
        val eyeY = (leftEye.second + rightEye.second) / 2
        val yaw = ((nose.first - eyeX) / abs(eyeDistance) * 55).coerceIn(-60.0, 60.0)
        val faceHeight = max(1e-5, chin.second - eyeY)
        val pitch = (((nose.second - eyeY) / faceHeight - 0.45) * 70).coerceIn(-50.0, 50.0)
        return FaceObservation(box, yaw, pitch)
    }
}
