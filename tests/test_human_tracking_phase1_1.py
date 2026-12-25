"""Deterministic, non-GUI, non-camera validation for Phase 1.1."""

from __future__ import annotations

import time
import unittest

import numpy as np

from app.vision.human_tracking.detector_interface import DetectorFrameResult, HumanDetection
from app.vision.human_tracking.diagnostics import WorkerMetrics
from app.vision.human_tracking.mediapipe_backend import MediaPipeHumanDetector
from app.vision.human_tracking.overlay_geometry import PreviewTransform
from app.vision.human_tracking.presence_engine import PresenceState
from app.vision.human_tracking.presence_tracker import TemporalPresenceTracker
from app.vision.human_tracking.settings import HumanTrackingSettings
from app.vision.human_tracking.vision_worker import (
    CapturedFrame,
    LatestValueBuffer,
    ObservationPacket,
    PresenceCoordinator,
)


def human(
    bbox=(0.25, 0.15, 0.70, 0.95),
    *,
    face_landmarks=(),
    face_source="none",
) -> HumanDetection:
    return HumanDetection(
        bbox=bbox,
        confidence=0.85,
        pose_confidence=0.80,
        person_confidence=0.85,
        landmarks=((0.45, 0.20), (0.35, 0.40), (0.58, 0.40)),
        face_evidence=bool(face_landmarks),
        face_landmarks=tuple(face_landmarks),
        face_bbox=(0.38, 0.15, 0.55, 0.34) if face_landmarks else None,
        face_confidence=0.78 if face_landmarks else 0.0,
        face_source=face_source,
        head_yaw_deg=2.0 if face_landmarks else None,
        head_pitch_deg=-3.0 if face_landmarks else None,
        head_roll_deg=1.0 if face_landmarks else None,
        upper_body_evidence=True,
        source="synthetic",
    )


class CoordinatorHarness:
    def __init__(self) -> None:
        self.settings = HumanTrackingSettings()
        self.metrics = WorkerMetrics()
        self.frame_buffer = LatestValueBuffer()
        self.coordinator = PresenceCoordinator(self.settings, self.metrics, self.frame_buffer, 0.0)
        self.tracker = TemporalPresenceTracker(self.settings)
        self.sequence = 0

    def packet(self, timestamp: float, detections=(human(),)) -> ObservationPacket:
        self.sequence += 1
        detection = DetectorFrameResult(
            timestamp_monotonic=timestamp,
            detections=tuple(detections),
            backend_name="synthetic",
            processing_resolution=(640, 480),
            pose_detected=any(item.landmarks for item in detections),
            person_detected=bool(detections),
            face_detected=any(item.face_landmarks for item in detections),
            pose_status="detected" if detections else "no_landmarks",
            person_status="detected" if detections else "no_detections",
            face_status="detected" if any(item.face_landmarks for item in detections) else "disabled",
        )
        tracking = self.tracker.update(tuple(detections), timestamp)
        return ObservationPacket(timestamp, timestamp + 0.05, self.sequence, detection, tracking)

    def establish(self) -> None:
        self.coordinator.camera_started(0.0)
        self.coordinator.timer_start(0.0)
        self.coordinator.accept_observation(self.packet(0.0), 0.05)
        self.coordinator.accept_observation(self.packet(2.0), 2.05)
        assert self.coordinator.last_decision.state == PresenceState.PRESENT


class Phase11OptimizationTests(unittest.TestCase):
    def test_01_worker_latest_frame_buffer_replaces_backlog(self) -> None:
        buffer = LatestValueBuffer()
        first = CapturedFrame(np.zeros((2, 2, 3), dtype=np.uint8), 1.0, 1)
        second = CapturedFrame(np.ones((2, 2, 3), dtype=np.uint8), 2.0, 2)
        buffer.put(first)
        buffer.put(second)
        latest = buffer.take_latest(0.0)
        self.assertEqual(latest.sequence, 2)
        self.assertEqual(buffer.replaced_count, 1)

    def test_02_inference_interruption_triggers_freshness_watchdog(self) -> None:
        h = CoordinatorHarness()
        h.establish()
        h.coordinator.watchdog(4.10)
        snapshot = h.coordinator.snapshot(4.10)
        self.assertEqual(snapshot.presence.state, PresenceState.CAMERA_INTERRUPTED)
        # Return confirmation completed at decision time 2.05; freshness ended
        # at capture timestamp 2.0 + 2.0 seconds = 4.0.
        self.assertAlmostEqual(snapshot.session.credited_seconds, 1.95, places=6)
        self.assertAlmostEqual(snapshot.session.non_credited_seconds, 2.15, places=6)

    def test_03_stale_queued_result_is_rejected(self) -> None:
        h = CoordinatorHarness()
        h.coordinator.camera_started(0.0)
        delayed = h.packet(0.0)
        self.assertFalse(h.coordinator.accept_observation(delayed, 2.10))
        snapshot = h.coordinator.snapshot(2.10)
        self.assertIsNone(h.coordinator.last_observation_timestamp)
        self.assertEqual(snapshot.presence.state, PresenceState.CAMERA_INTERRUPTED)
        self.assertEqual(snapshot.performance.stale_results_rejected, 1)

    def test_04_equal_or_reversed_frame_timestamp_order_is_rejected(self) -> None:
        h = CoordinatorHarness()
        h.coordinator.camera_started(0.0)
        accepted = h.packet(1.0)
        self.assertTrue(h.coordinator.accept_observation(accepted, 1.05))
        duplicate = ObservationPacket(1.0, 1.10, 99, accepted.detection, accepted.tracking)
        self.assertFalse(h.coordinator.accept_observation(duplicate, 1.10))

    def test_05_camera_shutdown_suspends_timer_without_absence(self) -> None:
        h = CoordinatorHarness()
        h.establish()
        h.coordinator.camera_stopped(3.0)
        snapshot = h.coordinator.snapshot(3.0)
        self.assertEqual(snapshot.presence.state, PresenceState.CAMERA_INTERRUPTED)
        self.assertIsNone(snapshot.presence.absence_started_monotonic)
        self.assertFalse(snapshot.presence.timer_should_credit)

    def test_06_tracking_expiration_is_reported(self) -> None:
        settings = HumanTrackingSettings()
        tracker = TemporalPresenceTracker(settings)
        tracker.update((human(),), 0.0)
        result = tracker.update((), settings.track_expiration_seconds + 0.1)
        self.assertEqual(result.expired_track_ids, (1,))
        self.assertEqual(result.expired_tracks[0].track_id, 1)
        self.assertIsNone(result.selected_track)

    def test_07_optional_actual_face_evidence_is_preserved(self) -> None:
        settings = HumanTrackingSettings()
        tracker = TemporalPresenceTracker(settings)
        face_points = ((0.42, 0.20), (0.50, 0.20), (0.46, 0.28))
        result = tracker.update((human(face_landmarks=face_points, face_source="face_landmarker"),), 0.0)
        selected = result.selected_track
        self.assertIsNotNone(selected)
        self.assertEqual(selected.face_source, "face_landmarker")
        self.assertEqual(selected.face_landmarks, face_points)

    def test_08_disabled_face_detector_stays_optional(self) -> None:
        settings = HumanTrackingSettings(face_detection_enabled=False)
        detector = MediaPipeHumanDetector(
            settings.pose_model_path,
            settings.object_model_path,
            settings.face_model_path,
            face_detection_enabled=False,
        )
        try:
            self.assertTrue(detector.loaded, detector.error_message)
            self.assertFalse(detector.face_available)
            result = detector.detect(np.zeros((480, 640, 3), dtype=np.uint8), time.monotonic())
            self.assertEqual(result.face_status, "disabled")
        finally:
            detector.close()

    def test_09_student_location_filter_is_optional(self) -> None:
        settings = HumanTrackingSettings()
        tracker = TemporalPresenceTracker(settings)
        tracker.set_study_location((0.0, 0.0, 0.40, 1.0), True)
        outside = human((0.65, 0.15, 0.95, 0.95))
        filtered = tracker.update((outside,), 0.0)
        self.assertIsNone(filtered.selected_track)
        tracker.reset()
        tracker.set_study_location((0.0, 0.0, 0.40, 1.0), False)
        unfiltered = tracker.update((outside,), 1.0)
        self.assertIsNotNone(unfiltered.selected_track)

    def test_10_overlay_transform_handles_letterbox_and_mirror(self) -> None:
        normal = PreviewTransform((640, 480), (1000, 500), False)
        mirrored = PreviewTransform((640, 480), (1000, 500), True)
        for actual, expected in zip(normal.content_rect, (166.66666666666663, 0.0, 666.6666666666667, 500.0)):
            self.assertAlmostEqual(actual, expected)
        left = normal.normalized_to_target((0.25, 0.5))
        mirrored_right = mirrored.normalized_to_target((0.25, 0.5))
        self.assertAlmostEqual(left[0] + mirrored_right[0], 1000.0)
        round_trip = mirrored.target_to_normalized(mirrored_right)
        self.assertAlmostEqual(round_trip[0], 0.25)
        self.assertAlmostEqual(round_trip[1], 0.5)

    def test_11_event_timeline_records_transitions_not_frames(self) -> None:
        h = CoordinatorHarness()
        h.establish()
        first_count = len(h.coordinator.timeline.snapshot())
        h.coordinator.watchdog(2.10)
        h.coordinator.watchdog(2.20)
        self.assertEqual(len(h.coordinator.timeline.snapshot()), first_count)
        event_types = [event.event_type for event in h.coordinator.timeline.snapshot()]
        self.assertIn("camera_started", event_types)
        self.assertIn("student_detected", event_types)
        self.assertIn("presence_confirmed", event_types)

    def test_12_timer_reconciliation_invariant_with_stale_transition(self) -> None:
        h = CoordinatorHarness()
        h.establish()
        h.coordinator.watchdog(5.0)
        timer = h.coordinator.snapshot(5.0).session
        self.assertAlmostEqual(
            timer.elapsed_seconds,
            timer.credited_seconds + timer.provisional_seconds + timer.non_credited_seconds,
        )
        self.assertEqual(timer.provisional_seconds, 0.0)

    def test_13_repeated_camera_start_stop_cycles(self) -> None:
        h = CoordinatorHarness()
        h.coordinator.camera_started(0.0)
        h.coordinator.camera_stopped(1.0)
        h.coordinator.camera_started(2.0)
        h.coordinator.camera_stopped(3.0)
        events = h.coordinator.timeline.snapshot()
        self.assertEqual(sum(event.event_type == "camera_started" for event in events), 2)
        self.assertEqual(sum(event.event_type == "camera_stopped" for event in events), 2)
        self.assertEqual(h.coordinator.last_decision.state, PresenceState.CAMERA_INTERRUPTED)


if __name__ == "__main__":
    unittest.main()

