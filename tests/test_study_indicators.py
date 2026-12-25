"""Phone use, stillness, other people in view, and camera reconnection."""

from __future__ import annotations

from dataclasses import replace
import time
import unittest
from unittest import mock

import numpy as np

from app.monitoring.session_controller import AccountingCategory
from app.vision.human_tracking import vision_worker
from app.vision.human_tracking.detector_interface import SceneObjectDetection
from app.vision.human_tracking.diagnostics import WorkerMetrics
from app.vision.human_tracking.presence_tracker import TemporalPresenceTracker
from app.vision.human_tracking.settings import HumanTrackingSettings
from app.vision.human_tracking.study_indicators import (
    HEAD_AWAY, HEAD_DOWN, MotionMonitor, StudyIndicatorEstimator, StudyIndicators,
)
from app.vision.human_tracking.vision_worker import CameraCaptureWorker, ControlChannel, LatestValueBuffer
from tests.test_human_tracking_phase1_1 import CoordinatorHarness, human

STUDENT = (0.25, 0.15, 0.70, 0.95)
VISITOR = (0.80, 0.30, 0.95, 0.75)
PHONE = SceneObjectDetection("cell phone", (0.40, 0.60, 0.48, 0.72), 0.7)


class EstimatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = HumanTrackingSettings(study_indicators_enabled=True)
        self.estimator = StudyIndicatorEstimator(self.settings)
        self.tracker = TemporalPresenceTracker(self.settings)
        self.frame = np.full((120, 160, 3), 120, dtype=np.uint8)

    def observe(self, now: float, objects=(), **head) -> StudyIndicators:
        person = replace(human(STUDENT), **head) if head else human(STUDENT)
        return self.estimator.update(self.frame, tuple(objects), self.tracker.update((person,), now), now)

    def test_phone_needs_sustained_evidence(self) -> None:
        self.assertFalse(self.observe(0.0, [PHONE]).phone_in_use)
        self.assertFalse(self.observe(1.0, [PHONE]).phone_in_use)
        now, result = 1.0, None
        while now < 1.0 + self.settings.phone_confirmation_seconds:
            now += 0.25
            result = self.observe(now, [PHONE])
        self.assertTrue(result.phone_in_use)
        self.assertEqual(result.activity, "SMARTPHONE_INTERACTION_LIKELY")

    def test_phone_missed_in_half_of_the_images_is_still_confirmed(self) -> None:
        results = [self.observe(step * 0.25, [PHONE] if step % 2 else []) for step in range(26)]
        self.assertTrue(results[-1].phone_in_use)

    def test_occasional_false_phone_is_not_confirmed(self) -> None:
        for step in range(60):
            self.assertFalse(self.observe(step * 0.25, [PHONE] if step % 5 == 0 else []).phone_in_use)

    def test_distant_phone_is_ignored(self) -> None:
        far = replace(PHONE, bbox=(0.92, 0.02, 0.98, 0.10))
        for step in range(40):
            self.assertFalse(self.observe(step * 0.25, [far]).phone_visible)

    def test_head_direction(self) -> None:
        self.assertEqual(self.observe(0.0, head_yaw_deg=45.0, head_pitch_deg=0.0).head_direction, HEAD_AWAY)
        self.assertEqual(self.observe(0.3, head_yaw_deg=2.0, head_pitch_deg=8.0).head_direction, HEAD_DOWN)


class MotionTests(unittest.TestCase):
    def setUp(self) -> None:
        settings = HumanTrackingSettings()
        self.monitor = MotionMonitor(settings.motion_pixel_threshold, settings.motion_min_fraction)
        self.random = np.random.default_rng(1)
        self.photo = self.random.integers(0, 255, (24, 32, 3), dtype=np.uint8).repeat(20, 0).repeat(20, 1)

    def frame(self, shift: int = 0, brightness: float = 0.0) -> np.ndarray:
        image = np.roll(self.photo, shift, axis=1).astype(float) + brightness
        return np.clip(image + self.random.normal(0, 3, image.shape), 0, 255).astype(np.uint8)

    def test_photo_with_noise_and_light_changes_stays_still(self) -> None:
        still = 0.0
        for step in range(40):
            still = self.monitor.update(self.frame(brightness=step * 0.2), STUDENT, step * 0.5)
        self.assertAlmostEqual(still, 19.5)

    def test_movement_resets_the_clock(self) -> None:
        for step in range(20):
            self.monitor.update(self.frame(), STUDENT, step * 0.5)
        self.assertEqual(self.monitor.update(self.frame(shift=12), STUDENT, 10.0), 0.0)

    def test_no_student_gives_no_value(self) -> None:
        self.assertIsNone(self.monitor.update(self.frame(), None, 0.0))


class CreditHoldTests(unittest.TestCase):
    def setUp(self) -> None:
        self.h = CoordinatorHarness()
        self.h.settings = self.h.coordinator.settings = HumanTrackingSettings(
            study_indicators_enabled=True, phone_blocking_enabled=True, stillness_prompt_enabled=True,
        )
        self.h.establish()
        self.now = 2.05

    def run_for(self, seconds: float, **indicators) -> None:
        end = self.now + seconds
        while self.now < end - 1e-9:
            self.now += 0.5
            packet = replace(self.h.packet(self.now - 0.05), indicators=StudyIndicators(self.now, **indicators))
            self.h.coordinator.accept_observation(packet, self.now)

    def session(self):
        return self.h.coordinator.snapshot(self.now).session

    def test_phone_use_stops_credit_and_is_reported(self) -> None:
        self.run_for(5, still_seconds=0.0)
        credited = self.session().credited_seconds
        self.run_for(10, still_seconds=0.0, phone_in_use=True)
        session = self.session()
        self.assertAlmostEqual(session.credited_seconds, credited, delta=0.6)
        self.assertGreater(session.non_credited_categories[AccountingCategory.PHONE_USE.value], 9)
        self.run_for(5, still_seconds=0.0)
        self.assertGreater(self.session().credited_seconds, credited + 4)

    def test_unanswered_question_stops_credit_until_answered(self) -> None:
        self.run_for(1, still_seconds=130.0)
        self.assertIsNotNone(self.h.coordinator.snapshot(self.now).prompt_seconds_left)
        credited = self.session().credited_seconds
        self.run_for(29, still_seconds=140.0)
        self.assertGreater(self.session().credited_seconds, credited + 27)
        self.run_for(20, still_seconds=170.0)
        blocked = self.session()
        self.assertGreater(blocked.non_credited_categories[AccountingCategory.UNCONFIRMED_PRESENCE.value], 15)
        self.h.coordinator.confirm_presence(self.now)
        self.run_for(10, still_seconds=180.0)
        self.assertGreater(self.session().credited_seconds, blocked.credited_seconds + 8)

    def test_movement_cancels_the_question(self) -> None:
        self.run_for(1, still_seconds=130.0)
        self.run_for(1, still_seconds=0.0)
        self.assertIsNone(self.h.coordinator.snapshot(self.now).prompt_seconds_left)


class OtherPeopleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = HumanTrackingSettings(follow_target_among_others=True)
        self.tracker = TemporalPresenceTracker(self.settings)
        self.tracker.update((human(STUDENT),), 0.0)
        self.student_id = self.tracker.update((human(STUDENT),), 0.5).selected_track.track_id

    def test_visitor_does_not_interrupt_the_student(self) -> None:
        for step in range(2, 10):
            result = self.tracker.update((human(STUDENT), human(VISITOR)), step * 0.5)
            self.assertFalse(result.ambiguous)
            self.assertEqual(result.selected_track.track_id, self.student_id)

    def test_visitor_does_not_replace_the_student(self) -> None:
        now = 1.0
        for _ in range(4):
            self.tracker.update((human(STUDENT), human(VISITOR)), now)
            now += 0.5
        for _ in range(20):
            result = self.tracker.update((human(VISITOR),), now)
            now += 0.5
        self.assertIsNone(result.selected_track)
        self.assertEqual(result.reason, "only_another_person_visible")


class CameraReconnectTests(unittest.TestCase):
    def test_camera_is_reopened_with_one_event_per_outage(self) -> None:
        opened = []

        class FakeCamera:
            def open(self, *_args) -> bool:
                opened.append(self)
                self.reads = 0
                return len(opened) != 2  # The second attempt fails completely.

            def read(self):
                time.sleep(0.002)
                self.reads += 1
                alive = len(opened) >= 3 or self.reads <= 3
                return alive, np.zeros((4, 4, 3), np.uint8) if alive else None

            def close(self) -> None:
                pass

        controls = ControlChannel()
        statuses = []
        with mock.patch.object(vision_worker, "CameraSource", FakeCamera), \
                mock.patch.multiple(CameraCaptureWorker, RETRY_SECONDS=0.01, MAX_RETRY_SECONDS=0.02):
            worker = CameraCaptureWorker(0, HumanTrackingSettings(), LatestValueBuffer(), WorkerMetrics(), controls)
            worker._announce = statuses.append
            worker.start()
            deadline = time.monotonic() + 10
            while statuses.count("capturing") < 2 and time.monotonic() < deadline:
                time.sleep(0.01)
            worker.request_stop()
            self.assertTrue(worker.wait(5000))
        commands = [name for name, _, _ in controls.drain()]
        self.assertEqual(statuses.count("capturing"), 2)
        self.assertEqual(commands.count("camera_started"), 2)
        self.assertEqual(commands[-1], "camera_stopped")
        self.assertIn("reconnecting_camera", statuses)


if __name__ == "__main__":
    unittest.main()
