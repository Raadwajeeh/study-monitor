package com.studymonitor.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

private val STUDENT = Box(0.25, 0.15, 0.70, 0.95)
private val VISITOR = Box(0.80, 0.30, 0.95, 0.75)
private val PHONE = ObjectObservation(SceneAssembler.PHONE, Box(0.40, 0.60, 0.48, 0.72), 0.7)

private fun human(box: Box) = HumanDetection(box, 0.9)

/** Feeds a coordinator with synthetic frames, four per second. */
private class Harness(goal: Double = 0.0, previous: Double = 0.0, val settings: TrackingSettings = TrackingSettings()) {
    val coordinator = SessionCoordinator(settings, goal, previous)
    var now = 100.0
    var moving = true
    private var step = 0

    init {
        coordinator.start(now)
        coordinator.cameraOpened(now)
    }

    private fun frame(): GrayFrame {
        val offset = if (moving) (step % 8) * 6 else 0
        return GrayFrame(120, 160, IntArray(120 * 160) { ((it % 120 + offset) / 12 % 2) * 200 })
    }

    fun run(seconds: Double, people: List<Box> = listOf(STUDENT), objects: List<ObjectObservation> = emptyList()) {
        repeat((seconds * 4).toInt()) {
            now += 0.25
            step++
            coordinator.observe(SceneObservation(people.map(::human), objects), frame(), now - 0.05, now)
        }
    }

    fun silence(seconds: Double) = repeat((seconds * 4).toInt()) {
        now += 0.25
        coordinator.tick(now)
    }

    val live get() = coordinator.snapshot(now)
    val credited get() = live.session.creditedSeconds

    fun seconds(category: TimeCategory) = live.session.seconds[category] ?: 0.0

    fun assertLedger() {
        val intervals = coordinator.intervals
        assertEquals(live.session.elapsedSeconds, intervals.sumOf { it.duration }, 1e-6)
        intervals.zipWithNext().forEach { (left, right) -> assertEquals(left.end, right.start, 1e-6) }
    }
}

class PresenceAndSessionTest {
    @Test
    fun `nothing is credited before somebody is seen`() {
        val h = Harness()
        h.run(10.0, people = emptyList())
        assertEquals(0.0, h.credited, 0.0)
        assertEquals(SessionMessage.SIT_DOWN, h.live.message)
    }

    @Test
    fun `presence is confirmed after two seconds and then credited`() {
        val h = Harness()
        h.run(1.5)
        assertEquals(SessionMessage.CONFIRMING, h.live.message)
        h.run(10.5)
        assertEquals(SessionMessage.STUDYING, h.live.message)
        assertEquals(9.75, h.credited, 0.3)
        h.assertLedger()
    }

    @Test
    fun `a brief loss is credited afterwards`() {
        val h = Harness()
        h.run(10.0)
        val before = h.credited
        h.run(2.0, people = emptyList())
        assertEquals(SessionMessage.NOT_SEEN, h.live.message)
        h.run(2.0)
        assertEquals(before + 4.0, h.credited, 0.3)
        assertEquals(0.0, h.seconds(TimeCategory.PROVISIONAL), 1e-9)
        h.assertLedger()
    }

    @Test
    fun `a confirmed absence is never credited, from its first second`() {
        val h = Harness()
        h.run(10.0)
        val before = h.credited
        h.run(20.0, people = emptyList())
        assertEquals(SessionMessage.AWAY, h.live.message)
        assertEquals(before, h.credited, 0.3)
        assertEquals(20.0, h.seconds(TimeCategory.ABSENCE), 0.3)
        h.run(10.0)
        assertEquals(before + 8.0, h.credited, 0.6)
        h.assertLedger()
    }

    @Test
    fun `a stalled camera stops credit at the freshness limit`() {
        val h = Harness()
        h.run(10.0)
        val before = h.credited
        h.silence(20.0)
        assertEquals(before + h.settings.maxObservationAgeSeconds, h.credited, 0.3)
        assertEquals(SessionMessage.CAMERA_SLOW, h.live.message)
        assertEquals(18.0, h.seconds(TimeCategory.STALE_OBSERVATION), 0.4)
        h.assertLedger()
    }

    @Test
    fun `a late single tick does not credit the gap`() {
        val h = Harness()
        h.run(10.0)
        val before = h.credited
        h.now += 3600
        h.coordinator.tick(h.now)
        assertEquals(before + h.settings.maxObservationAgeSeconds, h.credited, 0.3)
    }

    @Test
    fun `outdated and reordered results are rejected`() {
        val h = Harness()
        val frame = GrayFrame(4, 4, IntArray(16))
        val scene = SceneObservation(listOf(human(STUDENT)), emptyList())
        h.run(1.0, people = emptyList())
        h.coordinator.observe(scene, frame, h.now - 0.5, h.now)
        assertFalse(h.live.studentVisible)
        h.coordinator.observe(scene, frame, h.now, h.now + 5)
        assertFalse(h.live.studentVisible)
    }

    @Test
    fun `leaving the app stops credit and is reported`() {
        val h = Harness()
        h.run(10.0)
        val before = h.credited
        h.coordinator.appLeft(h.now)
        h.silence(30.0)
        h.coordinator.cameraOpened(h.now)
        assertEquals(before, h.credited, 1e-6)
        assertEquals(30.0, h.seconds(TimeCategory.APP_LEFT), 0.01)
        h.run(10.0)
        assertEquals(before + 8.0, h.credited, 0.6)
        h.assertLedger()
    }

    @Test
    fun `a camera failure is shown and recovers`() {
        val h = Harness()
        h.run(5.0)
        h.coordinator.cameraFailed(h.now)
        h.silence(5.0)
        assertEquals(SessionMessage.CAMERA_UNAVAILABLE, h.live.message)
        assertEquals(5.0, h.seconds(TimeCategory.CAMERA_INTERRUPTION), 0.01)
        h.coordinator.cameraOpened(h.now)
        h.run(5.0)
        assertEquals(SessionMessage.STUDYING, h.live.message)
    }

    @Test
    fun `a break ends only for a visible student`() {
        val h = Harness()
        h.run(10.0)
        h.coordinator.pause(h.now)
        val before = h.credited
        h.run(10.0)
        assertEquals(SessionMessage.PAUSED, h.live.message)
        assertEquals(before, h.credited, 1e-6)
        assertEquals(10.0, h.seconds(TimeCategory.MANUAL_PAUSE), 0.01)
        h.run(5.0, people = emptyList())
        assertFalse(h.coordinator.resume(h.now))
        h.run(5.0)
        assertTrue(h.coordinator.resume(h.now))
        h.run(5.0)
        assertEquals(before + 5.0, h.credited, 0.1)
    }

    @Test
    fun `the goal is reached exactly and nothing is credited afterwards`() {
        val h = Harness(goal = 60.0, previous = 50.0)
        h.run(60.0)
        assertEquals(SessionState.COMPLETED, h.live.session.state)
        assertEquals(10.0, h.credited, 1e-6)
        assertEquals(60.0, h.live.session.dayCreditedSeconds, 1e-6)
        assertEquals(SessionMessage.COMPLETED, h.live.message)
    }

    @Test
    fun `time without a decision is not credited when the session stops`() {
        val h = Harness()
        h.run(10.0)
        val before = h.credited
        h.run(2.0, people = emptyList())
        h.coordinator.stop(h.now)
        assertEquals(before, h.credited, 0.3)
        assertEquals(SessionState.STOPPED, h.live.session.state)
        assertTrue(h.seconds(TimeCategory.UNRESOLVED) > 1)
    }

    @Test
    fun `phone use needs sustained evidence, stops credit and ends`() {
        val h = Harness()
        h.run(10.0)
        h.run(2.0, objects = listOf(PHONE))
        assertEquals(SessionMessage.STUDYING, h.live.message)
        h.run(6.0, objects = listOf(PHONE))
        assertEquals(SessionMessage.PHONE, h.live.message)
        val before = h.credited
        h.run(10.0, objects = listOf(PHONE))
        assertEquals(before, h.credited, 1e-6)
        assertTrue(h.seconds(TimeCategory.PHONE_USE) > 9)
        h.run(10.0)
        assertTrue(h.credited > before + 5)
    }

    @Test
    fun `a phone that is seen now and then is still confirmed`() {
        val h = Harness()
        h.run(5.0)
        repeat(8) {
            h.run(0.5, objects = listOf(PHONE))
            h.run(0.5)
        }
        assertEquals(SessionMessage.PHONE, h.live.message)
    }

    @Test
    fun `higher sensitivity confirms an absence sooner`() {
        val messages = Sensitivity.entries.map {
            val h = Harness(settings = TrackingSettings().with(it))
            h.run(5.0)
            h.run(6.0, people = emptyList())
            h.live.message
        }
        assertEquals(listOf(SessionMessage.NOT_SEEN, SessionMessage.AWAY, SessionMessage.AWAY), messages)
    }

    @Test
    fun `phone use can be reported without stopping credit`() {
        val h = Harness(settings = TrackingSettings(phoneBlockingEnabled = false))
        h.run(20.0, objects = listOf(PHONE))
        assertEquals(SessionMessage.STUDYING, h.live.message)
        assertEquals(Activity.PHONE, h.live.indicators?.activity)
    }

    @Test
    fun `a still picture is questioned and stops counting without an answer`() {
        val h = Harness()
        h.run(5.0)
        h.moving = false
        h.run(125.0)
        assertEquals(SessionMessage.RESPOND, h.live.message)
        assertNotNull(h.live.promptSecondsLeft)
        h.run(35.0)
        assertEquals(SessionMessage.RESPOND_EXPIRED, h.live.message)
        val before = h.credited
        h.run(30.0)
        assertEquals(before, h.credited, 1e-6)
        h.coordinator.confirmPresence(h.now)
        h.run(30.0)
        assertEquals(before + 30.0, h.credited, 0.6)
        assertEquals(1, h.live.promptCount)
    }

    @Test
    fun `movement cancels the question`() {
        val h = Harness()
        h.run(5.0)
        h.moving = false
        h.run(125.0)
        h.moving = true
        h.run(3.0)
        assertNull(h.live.promptSecondsLeft)
        assertEquals(SessionMessage.STUDYING, h.live.message)
    }

    @Test
    fun `a visitor neither interrupts nor replaces the student`() {
        val h = Harness()
        h.run(5.0)
        h.run(10.0, people = listOf(STUDENT, VISITOR))
        assertEquals(SessionMessage.STUDYING, h.live.message)
        h.run(10.0, people = listOf(VISITOR))
        assertEquals(SessionMessage.AWAY, h.live.message)
    }

    @Test
    fun `two equally near people are not guessed`() {
        val h = Harness()
        h.run(10.0, people = listOf(Box(0.02, 0.2, 0.42, 0.9), Box(0.55, 0.2, 0.95, 0.9)))
        assertEquals(SessionMessage.SEVERAL_PEOPLE, h.live.message)
        assertEquals(0.0, h.credited, 0.0)
    }

    @Test
    fun `failed models are never credited`() {
        val h = Harness()
        h.coordinator.modelsFailed(h.now)
        h.run(10.0)
        assertEquals(0.0, h.credited, 0.0)
        assertEquals(SessionMessage.MODELS_FAILED, h.live.message)
    }

    @Test
    fun `a four hour session stays consistent`() {
        val h = Harness()
        repeat(48) {
            h.run(290.0)
            h.run(10.0, people = emptyList())
        }
        h.assertLedger()
        assertEquals(4 * 3600.0, h.live.session.elapsedSeconds, 1.0)
        assertEquals(480.0, h.seconds(TimeCategory.ABSENCE), 15.0)
    }
}
