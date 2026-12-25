package com.studymonitor.core

import java.util.Random
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ObservationTest {
    private val whole = Box(0.1, 0.1, 0.9, 0.9)
    private val random = Random(1)
    private val picture = IntArray(120 * 160).also { pixels ->
        val blocks = IntArray(12 * 16) { random.nextInt(256) }
        for (y in 0 until 160) for (x in 0 until 120) pixels[y * 120 + x] = blocks[y / 10 * 12 + x / 10]
    }

    private fun frame(shift: Int = 0, light: Double = 0.0) = GrayFrame(120, 160, IntArray(picture.size) {
        val x = (it % 120 + shift) % 120
        (picture[it / 120 * 120 + x] + light + random.nextGaussian() * 3).toInt().coerceIn(0, 255)
    })

    @Test
    fun `noise and slow light changes are not movement`() {
        val monitor = MotionMonitor(10.0, 0.01)
        var still: Double? = null
        for (step in 0 until 40) still = monitor.update(frame(light = step * 0.2), whole, step * 0.5)
        assertEquals(19.5, still!!, 1e-9)
    }

    @Test
    fun `movement resets the clock and no student gives no value`() {
        val monitor = MotionMonitor(10.0, 0.01)
        for (step in 0 until 20) monitor.update(frame(), whole, step * 0.5)
        assertEquals(0.0, monitor.update(frame(shift = 5), whole, 10.0)!!, 0.0)
        assertNull(monitor.update(frame(), null, 10.5))
    }

    @Test
    fun `a camera image is averaged to the measuring size`() {
        val gray = GrayFrame.fromArgb(IntArray(480 * 640) { if (it % 480 < 240) -0x1 else -0x1000000 }, 480, 640)
        assertEquals(120, gray.width)
        assertEquals(160, gray.height)
        assertEquals(255, gray.pixels[0])
        assertEquals(0, gray.pixels[119])
    }

    @Test
    fun `pose and person box of one body become one person`() {
        val pose = listOf(Landmark(0, 0.5, 0.2, 0.9), Landmark(11, 0.6, 0.5, 0.9), Landmark(12, 0.4, 0.5, 0.9), Landmark(16, 0.4, 1.4, 0.1))
        val objects = listOf(
            ObjectObservation("person", Box(0.3, 0.1, 0.7, 0.9), 0.8),
            ObjectObservation("person", Box(0.0, 0.0, 0.1, 0.1), 0.2),
            ObjectObservation("book", Box(0.4, 0.8, 0.6, 0.9), 0.5),
        )
        val scene = SceneAssembler.assemble(listOf(pose), objects, emptyList(), 0.38)
        assertEquals(1, scene.people.size)
        assertEquals(objects[0].box, scene.people[0].box)
        assertEquals(listOf("book"), scene.objects.map { it.category })
    }

    @Test
    fun `head angles follow the nose`() {
        fun face(noseX: Double, noseY: Double) = SceneAssembler.face(List(478) {
            when (it) {
                1 -> noseX to noseY
                33 -> 0.45 to 0.40
                263 -> 0.55 to 0.40
                152 -> 0.50 to 0.60
                else -> 0.50 to 0.50
            }
        })!!
        assertEquals(0.0, face(0.50, 0.49).yawDegrees, 1e-6)
        assertTrue(face(0.57, 0.49).yawDegrees > 30)
        assertTrue(face(0.50, 0.55).pitchDegrees > 0)
        assertNull(SceneAssembler.face(emptyList()))
    }

    @Test
    fun `cues are ranked`() {
        val writing = StudyIndicators(0.0, head = HeadDirection.DOWN, hands = Hands.MOVING, bookVisible = true)
        assertEquals(Activity.WRITING, StudyIndicatorEstimator.classify(writing))
        assertEquals(Activity.READING, StudyIndicatorEstimator.classify(writing.copy(hands = Hands.STILL)))
        assertEquals(Activity.COMPUTER, StudyIndicatorEstimator.classify(writing.copy(laptopVisible = true)))
        assertEquals(Activity.LOOKING_AWAY, StudyIndicatorEstimator.classify(writing.copy(head = HeadDirection.AWAY)))
        assertEquals(Activity.PHONE, StudyIndicatorEstimator.classify(writing.copy(phoneInUse = true)))
    }
}
