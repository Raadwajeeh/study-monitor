package com.studymonitor.core

import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sqrt

/** Estimated visible activity. None of these measures attention or learning. */
enum class Activity { PRESENT, WRITING, READING, COMPUTER, LOOKING_AWAY, PHONE }

enum class HeadDirection { UNKNOWN, DOWN, FORWARD, AWAY }

enum class Hands { NOT_VISIBLE, STILL, MOVING }

data class StudyIndicators(
    val time: Double,
    val phoneVisible: Boolean = false,
    val phoneInUse: Boolean = false,
    val bookVisible: Boolean = false,
    val laptopVisible: Boolean = false,
    val head: HeadDirection = HeadDirection.UNKNOWN,
    val hands: Hands = Hands.NOT_VISIBLE,
    val activity: Activity = Activity.PRESENT,
    /** Time since the last visible movement, or null without a tracked student. */
    val stillSeconds: Double? = null,
)

/** Small greyscale image used only to measure movement; it is never stored. */
class GrayFrame(val width: Int, val height: Int, val pixels: IntArray) {
    init {
        require(pixels.size == width * height)
    }

    /** 5x5 binomial blur that suppresses sensor noise; edges are mirrored. */
    fun blurred(): GrayFrame {
        val horizontal = convolve(pixels) { x, y, offset -> y * width + mirror(x + offset, width) }
        return GrayFrame(width, height, convolve(horizontal) { x, y, offset -> mirror(y + offset, height) * width + x })
    }

    private inline fun convolve(source: IntArray, position: (Int, Int, Int) -> Int): IntArray {
        val result = IntArray(source.size)
        for (y in 0 until height) for (x in 0 until width) {
            var sum = 8
            for (offset in -2..2) sum += KERNEL[offset + 2] * source[position(x, y, offset)]
            result[y * width + x] = sum shr 4
        }
        return result
    }

    private fun mirror(value: Int, size: Int): Int = when {
        value < 0 -> min(-value, size - 1)
        value >= size -> max(0, 2 * size - 2 - value)
        else -> value
    }

    companion object {
        private val KERNEL = intArrayOf(1, 4, 6, 4, 1)
        private const val SHORT_SIDE = 120

        /** Average blocks of an ARGB image down to a short side of 120 pixels. */
        fun fromArgb(argb: IntArray, width: Int, height: Int): GrayFrame {
            val scale = max(1.0, min(width, height).toDouble() / SHORT_SIDE)
            val outWidth = max(1, (width / scale).roundToInt())
            val outHeight = max(1, (height / scale).roundToInt())
            val sums = LongArray(outWidth * outHeight)
            val counts = IntArray(sums.size)
            for (y in 0 until height) {
                val row = y * outHeight / height * outWidth
                for (x in 0 until width) {
                    val color = argb[y * width + x]
                    val cell = row + x * outWidth / width
                    sums[cell] += (299L * (color shr 16 and 0xFF) + 587L * (color shr 8 and 0xFF) + 114L * (color and 0xFF))
                    counts[cell]++
                }
            }
            return GrayFrame(outWidth, outHeight, IntArray(sums.size) { (sums[it] / (1000L * max(1, counts[it]))).toInt() })
        }
    }
}

/**
 * Measures whether pixels inside the student's box change over time.
 *
 * A printed photo or a frozen camera image shows sensor noise only. The median
 * difference is removed so that automatic exposure does not count as movement.
 */
class MotionMonitor(private val pixelThreshold: Double, private val minMovingFraction: Double) {
    private val history = ArrayDeque<Pair<Double, GrayFrame>>()
    private var lastMotionAt: Double? = null

    fun update(frame: GrayFrame, box: Box?, now: Double): Double? {
        val current = frame.blurred()
        if (history.isNotEmpty() && (history[0].second.width != frame.width || history[0].second.height != frame.height)) history.clear()
        history.addLast(now to current)
        while (history.size > 1 && now - history[1].first >= COMPARISON_SECONDS) history.removeFirst()
        if (box == null) {
            lastMotionAt = null
            return null
        }
        val (referenceTime, reference) = history.first()
        val moved = now - referenceTime >= COMPARISON_SECONDS && movingFraction(current, reference, box) >= minMovingFraction
        val last = if (moved) now else lastMotionAt ?: now
        lastMotionAt = last
        return max(0.0, now - last)
    }

    private fun movingFraction(current: GrayFrame, reference: GrayFrame, box: Box): Double {
        val x1 = (box.x1 * current.width).toInt().coerceIn(0, current.width - 1)
        val y1 = (box.y1 * current.height).toInt().coerceIn(0, current.height - 1)
        val x2 = ceil(box.x2 * current.width).toInt().coerceIn(x1 + 1, current.width)
        val y2 = ceil(box.y2 * current.height).toInt().coerceIn(y1 + 1, current.height)
        val differences = IntArray((x2 - x1) * (y2 - y1))
        var index = 0
        for (y in y1 until y2) for (x in x1 until x2) {
            val position = y * current.width + x
            differences[index++] = current.pixels[position] - reference.pixels[position]
        }
        val median = differences.sortedArray()[differences.size / 2]
        return differences.count { abs(it - median) > pixelThreshold }.toDouble() / differences.size
    }

    private companion object {
        const val COMPARISON_SECONDS = 1.0
    }
}

/** Turns per-frame evidence into a stable, explainable activity estimate. */
class StudyIndicatorEstimator(private val settings: TrackingSettings) {
    private val motion = MotionMonitor(settings.motionPixelThreshold, settings.motionMinFraction)
    private var trackId: Int? = null
    private val phoneHistory = ArrayDeque<Pair<Double, Boolean>>()
    private val activityHistory = ArrayDeque<Pair<Double, Activity>>()
    private val wrists = mapOf(LEFT_WRIST to ArrayDeque<Landmarked>(), RIGHT_WRIST to ArrayDeque())
    private var activity = Activity.PRESENT
    private var activitySince = Double.NEGATIVE_INFINITY
    private var lastSeen: Double? = null

    private class Landmarked(val time: Double, val x: Double, val y: Double)

    private fun resetStudent() {
        trackId = null
        phoneHistory.clear()
        activityHistory.clear()
        wrists.values.forEach { it.clear() }
        activity = Activity.PRESENT
        activitySince = Double.NEGATIVE_INFINITY
        lastSeen = null
    }

    fun update(frame: GrayFrame, objects: List<ObjectObservation>, tracking: TrackingResult, now: Double): StudyIndicators {
        val track = tracking.selected?.takeIf { it.missingSeconds <= 0 }
        val still = motion.update(frame, track?.box, now)
        if (track == null) {
            if (lastSeen.let { it != null && now - it > MAX_GAP_SECONDS }) resetStudent()
            return StudyIndicators(now)
        }
        if (trackId != null && trackId != track.id) resetStudent()
        trackId = track.id
        lastSeen = now

        val phoneVisible = isNear(objects, SceneAssembler.PHONE, settings.phoneMinConfidence, track.box)
        val indicators = StudyIndicators(
            time = now,
            phoneVisible = phoneVisible,
            phoneInUse = confirmPhone(phoneVisible, now),
            bookVisible = isNear(objects, SceneAssembler.BOOK, settings.bookMinConfidence, track.box),
            laptopVisible = isNear(objects, SceneAssembler.LAPTOP, settings.laptopMinConfidence, track.box),
            head = headDirection(track.detection),
            hands = hands(track, now),
            stillSeconds = still,
        )
        return indicators.copy(activity = stabilise(classify(indicators), now))
    }

    /** An object counts only inside the student's direct surroundings. */
    private fun isNear(objects: List<ObjectObservation>, category: String, minimum: Double, box: Box): Boolean {
        val marginX = 0.25 * box.width
        val marginY = 0.25 * box.height
        return objects.any {
            it.category == category && it.confidence >= minimum &&
                it.box.centerX in (box.x1 - marginX)..(box.x2 + marginX) &&
                it.box.centerY in (box.y1 - marginY)..(box.y2 + marginY)
        }
    }

    private fun confirmPhone(visible: Boolean, now: Double): Boolean {
        val window = max(0.5, settings.phoneConfirmationSeconds)
        phoneHistory.addLast(now to visible)
        // One sample from before the window proves that the window is covered.
        while (phoneHistory.size > 1 && now - phoneHistory[1].first >= window) phoneHistory.removeFirst()
        if (now - phoneHistory.first().first < window) return false
        return phoneHistory.count { it.second }.toDouble() / phoneHistory.size >= settings.phoneObservedRatio
    }

    private fun headDirection(person: HumanDetection): HeadDirection {
        val yaw = person.headYawDegrees
        val pitch = person.headPitchDegrees
        if (yaw == null || pitch == null) return headDirectionFromPose(person)
        return when {
            abs(yaw) >= settings.headAwayYawDegrees -> HeadDirection.AWAY
            pitch >= settings.headDownPitchDegrees -> HeadDirection.DOWN
            else -> HeadDirection.FORWARD
        }
    }

    /** Recognises a head turned so far that the face model finds no face. */
    private fun headDirectionFromPose(person: HumanDetection): HeadDirection {
        val points = person.landmarks.associateBy { it.index }
        val nose = points[NOSE] ?: return HeadDirection.UNKNOWN
        val leftEar = points[LEFT_EAR] ?: return HeadDirection.UNKNOWN
        val rightEar = points[RIGHT_EAR] ?: return HeadDirection.UNKNOWN
        val left = points[LEFT_SHOULDER] ?: return HeadDirection.UNKNOWN
        val right = points[RIGHT_SHOULDER] ?: return HeadDirection.UNKNOWN
        val shoulders = abs(left.x - right.x)
        if (shoulders < 0.05) return HeadDirection.UNKNOWN
        val offset = abs(nose.x - (leftEar.x + rightEar.x) / 2)
        return if (offset / shoulders >= settings.headAwayNoseRatio) HeadDirection.AWAY else HeadDirection.UNKNOWN
    }

    private fun hands(track: TrackSnapshot, now: Double): Hands {
        val points = track.detection.landmarks.filter { it.evidence >= 0.5 }.associateBy { it.index }
        val left = points[LEFT_SHOULDER]
        val right = points[RIGHT_SHOULDER]
        val scale = max(0.05, if (left != null && right != null) hypot(left.x - right.x, left.y - right.y) else 0.5 * track.box.width)
        var visible = false
        var moving = false
        for ((index, history) in wrists) {
            points[index]?.let {
                visible = true
                history.addLast(Landmarked(now, it.x, it.y))
            }
            while (history.isNotEmpty() && now - history.first().time > HAND_WINDOW_SECONDS) history.removeFirst()
            if (history.size >= 3) {
                val spread = hypot(deviation(history.map { it.x }), deviation(history.map { it.y }))
                moving = moving || spread / scale >= settings.handMovementRatio
            }
        }
        return if (!visible) Hands.NOT_VISIBLE else if (moving) Hands.MOVING else Hands.STILL
    }

    private fun deviation(values: List<Double>): Double {
        val mean = values.average()
        return sqrt(values.sumOf { (it - mean) * (it - mean) } / values.size)
    }

    /** Changes the label only for a sustained majority, to keep reports readable. */
    private fun stabilise(observed: Activity, now: Double): Activity {
        activityHistory.addLast(now to observed)
        while (now - activityHistory.first().first > ACTIVITY_WINDOW_SECONDS) activityHistory.removeFirst()
        val (label, count) = activityHistory.groupingBy { it.second }.eachCount().maxByOrNull { it.value }!!
        val covered = now - activityHistory.first().first >= 0.5 * ACTIVITY_WINDOW_SECONDS
        val held = now - activitySince >= ACTIVITY_MIN_HOLD_SECONDS
        val next = when {
            observed == Activity.PHONE -> observed // Already sustained evidence.
            covered && held && count * 2 > activityHistory.size -> label
            else -> activity
        }
        if (next != activity) {
            activity = next
            activitySince = now
        }
        return activity
    }

    companion object {
        const val NOSE = 0
        const val LEFT_EAR = 7
        const val RIGHT_EAR = 8
        const val LEFT_SHOULDER = 11
        const val RIGHT_SHOULDER = 12
        const val LEFT_WRIST = 15
        const val RIGHT_WRIST = 16
        private const val HAND_WINDOW_SECONDS = 1.5
        private const val ACTIVITY_WINDOW_SECONDS = 6.0
        private const val ACTIVITY_MIN_HOLD_SECONDS = 10.0
        private const val MAX_GAP_SECONDS = 3.0

        /** Labels one observation; the order expresses which cue wins. */
        fun classify(indicators: StudyIndicators): Activity {
            val moving = indicators.hands == Hands.MOVING
            val down = indicators.head == HeadDirection.DOWN
            return when {
                indicators.phoneInUse -> Activity.PHONE
                indicators.head == HeadDirection.AWAY -> Activity.LOOKING_AWAY
                indicators.laptopVisible && moving -> Activity.COMPUTER
                down && moving -> Activity.WRITING
                down || indicators.bookVisible -> Activity.READING
                else -> Activity.PRESENT
            }
        }
    }
}
