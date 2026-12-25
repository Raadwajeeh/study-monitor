"""Deterministic Phase A specifications. Intentionally not camera-dependent."""

from __future__ import annotations

from dataclasses import replace
import unittest

import numpy as np

from app.vision.calibration.profile import default_profile
from app.vision.calibration.quality import CameraQualityAssessor
from app.vision.calibration.scene_analyzer import SceneAnalyzer
from app.vision.human_tracking.detector_interface import DetectorFrameResult, HumanDetection
from app.vision.human_tracking.presence_tracker import TemporalPresenceTracker


def _inputs(now: float = 10.0, *, face_timestamp: float | None = 10.0):
    landmarks = (
        (0, 0.50, 0.15, 0.90), (7, 0.45, 0.18, 0.80), (8, 0.55, 0.18, 0.80),
        (11, 0.40, 0.34, 0.90), (12, 0.60, 0.34, 0.90),
        (13, 0.35, 0.50, 0.75), (14, 0.65, 0.50, 0.75),
        (15, 0.32, 0.67, 0.70), (16, 0.68, 0.67, 0.70),
        (23, 0.43, 0.65, 0.85), (24, 0.57, 0.65, 0.85),
    )
    human = HumanDetection(
        bbox=(0.25, 0.08, 0.75, 0.92), confidence=0.90,
        indexed_landmarks=landmarks, pose_landmark_visibility=landmarks,
        face_evidence=True, face_bbox=(0.40, 0.08, 0.60, 0.30),
        face_confidence=0.95, face_model_confidence=None,
        face_evidence_quality=0.95, face_visible_fraction=1.0,
        upper_body_evidence=True,
    )
    detector = DetectorFrameResult(
        timestamp_monotonic=now, detections=(human,), pose_detected=True,
        person_detected=True, face_detected=True, pose_status="detected",
        person_status="detected", face_status="detected",
        face_observation_timestamp=face_timestamp,
    )
    tracking = TemporalPresenceTracker().update((human,), now)
    return detector, tracking


class PhaseACameraQualityTests(unittest.TestCase):
    def setUp(self):
        self.analyzer = SceneAnalyzer()
        self.profile = default_profile("camera-a", 0)
        self.frame = np.zeros((480, 640, 3), dtype=np.uint8)
        self.frame[220:440, 60:580] = 170
        self.frame[260:420:12, 100:540] = 230

    def test_face_coverage_does_not_require_invented_model_confidence(self):
        detection, tracking = _inputs()
        scene = self.analyzer.analyze(self.frame, detection, tracking, self.profile, 10.0)
        self.assertIsNone(scene.face_quality.model_confidence)
        self.assertGreater(scene.face_quality.coverage or 0, 0)

    def test_stale_face_is_not_current_detection(self):
        detection, tracking = _inputs(now=10.0, face_timestamp=7.0)
        scene = self.analyzer.analyze(self.frame, detection, tracking, self.profile, 10.0)
        self.assertFalse(scene.face_quality.detected)
        self.assertIsNone(scene.face_quality.coverage)

    def test_wrist_evidence_is_not_hand_detection(self):
        detection, tracking = _inputs()
        scene = self.analyzer.analyze(self.frame, detection, tracking, self.profile, 10.0)
        self.assertGreater(scene.hand_quality.left_wrist_visibility or 0, 0)
        self.assertIsNone(scene.hand_quality.left_hand_detection)
        self.assertFalse(scene.hand_quality.finger_landmarks_available)

    def test_no_device_has_no_fabricated_visibility_score(self):
        detection, tracking = _inputs()
        scene = self.analyzer.analyze(self.frame, detection, tracking, self.profile, 10.0)
        self.assertEqual(scene.device_quality.state, "not_detected")
        self.assertEqual(scene.device_visibility, 0)

    def test_uniform_workspace_reports_insufficient_evidence(self):
        detection, tracking = _inputs()
        uniform = np.full((480, 640, 3), 125, dtype=np.uint8)
        scene = self.analyzer.analyze(uniform, detection, tracking, self.profile, 10.0)
        self.assertIsNone(scene.workspace_quality.visual_evidence)
        self.assertEqual(scene.workspace_quality.state, "insufficient_evidence")

    def test_face_zone_changes_face_coverage(self):
        detection, tracking = _inputs()
        normal = self.analyzer.analyze(self.frame, detection, tracking, self.profile, 10.0)
        zones = dict(self.profile.zones)
        zones["face"] = replace(zones["face"], bounds=(0.0, 0.70, 0.20, 0.98))
        moved = self.analyzer.analyze(self.frame, detection, tracking, replace(self.profile, zones=zones), 10.0)
        self.assertLess(moved.face_quality.coverage or 0, normal.face_quality.coverage or 0)

    def test_overall_exposes_visibility_and_image_components(self):
        detection, tracking = _inputs()
        result = CameraQualityAssessor().assess(self.analyzer.analyze(self.frame, detection, tracking, self.profile, 10.0))
        self.assertIsNotNone(result.visibility_score)
        self.assertIsNotNone(result.image_score)
        self.assertNotIn("devices", result.contributions)


if __name__ == "__main__":
    unittest.main()
