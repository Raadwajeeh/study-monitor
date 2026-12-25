package com.studymonitor.core

data class TrackSnapshot(
    val id: Int,
    val box: Box,
    val missingSeconds: Double,
    val evidence: Double,
    val detection: HumanDetection,
)

data class TrackingResult(val selected: TrackSnapshot?, val ambiguous: Boolean, val othersVisible: Boolean)

/**
 * Associates detections across frames and keeps following one student.
 *
 * Track ids are temporary integers. Somebody seen beside the student does not
 * inherit the role when the student leaves; this is geometric bookkeeping, not
 * recognition of a person.
 */
class PresenceTracker(private val settings: TrackingSettings) {
    private class Track(val id: Int, var box: Box, var lastSeen: Double, var detection: HumanDetection) {
        var besideStudentAt: Double? = null
        val evidence get() = detection.confidence

        fun update(detection: HumanDetection, now: Double) {
            val new = detection.box
            fun mix(old: Double, fresh: Double) = SMOOTHING * fresh + (1 - SMOOTHING) * old
            box = Box(mix(box.x1, new.x1), mix(box.y1, new.y1), mix(box.x2, new.x2), mix(box.y2, new.y2))
            lastSeen = now
            this.detection = detection
        }
    }

    private val tracks = mutableMapOf<Int, Track>()
    private var nextId = 1
    private var selectedId: Int? = null

    fun reset() {
        tracks.clear()
        selectedId = null
    }

    fun update(detections: List<HumanDetection>, now: Double): TrackingResult {
        tracks.values.removeAll { now - it.lastSeen > settings.trackExpirationSeconds }
        if (selectedId !in tracks) selectedId = null
        associate(detections, now)

        val observed = tracks.values.filter { it.lastSeen == now && it.evidence >= settings.minPresenceEvidence }
        val current = selectedId?.let(tracks::get)
        var ambiguous = false
        val selected = if (current != null) {
            if (current.lastSeen == now) {
                tracks.values
                    .filter { it !== current && it.lastSeen == now && !it.box.isSameBody(current.box) }
                    .forEach { it.besideStudentAt = now }
            }
            current
        } else {
            val candidates = observed
                .filter { track -> track.besideStudentAt.let { it == null || now - it > settings.otherPersonExclusionSeconds } }
                .sortedByDescending { it.box.area }
            val nearest = candidates.firstOrNull()
            val other = candidates.drop(1).firstOrNull { nearest != null && !it.box.isSameBody(nearest.box) }
            // The student sits closest to the camera. Similar sizes stay undecided.
            ambiguous = nearest != null && other != null && nearest.box.area < CLEARLY_NEARER * other.box.area
            if (ambiguous) null else nearest?.also { selectedId = it.id }
        }
        return TrackingResult(
            selected?.let { TrackSnapshot(it.id, it.box, now - it.lastSeen, it.evidence, it.detection) },
            ambiguous,
            observed.any { it !== selected && (selected == null || !it.box.isSameBody(selected.box)) },
        )
    }

    private fun associate(detections: List<HumanDetection>, now: Double) {
        data class Match(val score: Double, val track: Track, val detection: Int)

        val matches = tracks.values.flatMap { track ->
            detections.indices.mapNotNull { index ->
                val iou = track.box.iou(detections[index].box)
                val distance = track.box.centerDistance(detections[index].box)
                val near = iou >= settings.minIouForAssociation || distance <= settings.maxCenterDistance
                if (near) Match(iou - 0.35 * distance, track, index) else null
            }
        }.sortedByDescending { it.score }
        val usedTracks = mutableSetOf<Int>()
        val usedDetections = mutableSetOf<Int>()
        for (match in matches) {
            if (match.track.id in usedTracks || match.detection in usedDetections) continue
            match.track.update(detections[match.detection], now)
            usedTracks += match.track.id
            usedDetections += match.detection
        }
        detections.forEachIndexed { index, detection ->
            if (index !in usedDetections) {
                val id = nextId++
                tracks[id] = Track(id, detection.box, now, detection)
            }
        }
    }

    private companion object {
        /** Reduces box jitter without making an old box look like a fresh one. */
        const val SMOOTHING = 0.65
        const val CLEARLY_NEARER = 1.4
    }
}
