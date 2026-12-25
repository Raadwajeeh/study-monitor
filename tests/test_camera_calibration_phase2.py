"""Deterministic, camera-free Phase 2 calibration validation."""

from __future__ import annotations

from dataclasses import replace
import unittest

import cv2
import numpy as np

from app.vision.calibration.profile import CalibrationProfile, VisualZone, default_profile
from app.vision.calibration.quality import CameraQualityAssessor, WEIGHTS
from app.vision.calibration.scene_analyzer import SceneAnalyzer
from app.vision.calibration.temporal import ObservationState, TemporalObservationStore
from app.vision.human_tracking.detector_interface import DetectorFrameResult, HumanDetection, SceneObjectDetection
from app.vision.human_tracking.presence_tracker import TemporalPresenceTracker


def tracking(now: float, *, face: bool = True, left: bool = True, right: bool = True):
    indexed = [(0, 0.50, 0.18, 0.9), (11, 0.40, 0.35, 0.9), (12, 0.60, 0.35, 0.9)]
    if left: indexed.append((15, 0.40, 0.70, 0.9))
    if right: indexed.append((16, 0.60, 0.70, 0.9))
    detection = HumanDetection(
        (0.25, 0.08, 0.75, 0.92), 0.9, pose_confidence=0.9,
        indexed_landmarks=tuple(indexed), face_evidence=face,
        face_bbox=(0.40, 0.08, 0.60, 0.30) if face else None,
        face_confidence=0.9 if face else 0.0, upper_body_evidence=True,
    )
    return TemporalPresenceTracker().update((detection,), now)


def detector(now: float, *, face: bool = True, objects=()):
    return DetectorFrameResult(
        timestamp_monotonic=now, scene_objects=tuple(objects), pose_detected=True,
        person_detected=True, face_detected=face, pose_status="detected",
        person_status="detected", face_status="detected" if face else "no_landmarks",
    )


class CalibrationProfileTests(unittest.TestCase):
    def test_creation_has_four_independent_zones(self):
        profile = default_profile("camera-a", 0)
        self.assertEqual(set(profile.zones), {"face", "body", "work", "device"})

    def test_save_and_load_round_trip(self):
        profile = default_profile("camera-a", 2, (1920, 1080)).completed(82, {"face_visibility": 90}, ("warning",), "needs_improvement")
        self.assertEqual(CalibrationProfile.from_dict(profile.to_dict()), profile)

    def test_coordinates_are_clamped(self):
        raw = default_profile("camera-a", 0).to_dict()
        raw["student_region"] = [-2, -1, 4, 3]
        raw["workspace_polygon"] = [[-1, 0.5], [2, 0.5], [2, 4], [-1, 4]]
        loaded = CalibrationProfile.from_dict(raw)
        self.assertEqual(loaded.student_region, (0.0, 0.0, 1.0, 1.0))
        self.assertTrue(all(0 <= value <= 1 for point in loaded.workspace_polygon for value in point))

    def test_zone_overlap_is_preserved(self):
        profile = default_profile("camera-a", 0)
        zones = dict(profile.zones)
        zones["work"] = VisualZone("work", (0.1, 0.2, 0.9, 0.8))
        zones["device"] = VisualZone("device", (0.2, 0.3, 0.8, 0.7))
        loaded = CalibrationProfile.from_dict(replace(profile, zones=zones).to_dict())
        self.assertEqual(loaded.zones["device"].bounds, (0.2, 0.3, 0.8, 0.7))

    def test_camera_identifier_change_requires_recalibration(self):
        self.assertTrue(default_profile("camera-a", 0).requires_recalibration("camera-b", (1280, 720)))

    def test_significant_resolution_change_requires_recalibration(self):
        self.assertTrue(default_profile("camera-a", 0, (640, 480)).requires_recalibration("camera-a", (1920, 1080)))

    def test_same_aspect_preview_resize_does_not_invalidate(self):
        profile = default_profile("camera-a", 0, (1280, 720))
        self.assertFalse(profile.requires_recalibration("camera-a", (1280, 720)))

    def test_invalid_profile_resets_safely(self):
        profile = CalibrationProfile.from_dict({"camera_index": "0", "student_region": [0.2, 0.2, 0.2, 0.2]})
        self.assertGreater(profile.student_region[2] - profile.student_region[0], 0)


class TemporalObservationTests(unittest.TestCase):
    def setUp(self):
        self.store = TemporalObservationStore(1.0, 2.0)

    def test_current_detection(self):
        self.assertEqual(self.store.update("hand", 10, True, 0.8).state, ObservationState.CURRENT)

    def test_one_miss_is_temporary_occlusion(self):
        self.store.update("hand", 10, True, 0.8)
        value = self.store.update("hand", 10.5, False)
        self.assertEqual(value.state, ObservationState.TEMPORARILY_OCCLUDED)
        self.assertFalse(value.current)

    def test_expired_is_not_current(self):
        self.store.update("hand", 10, True, 0.8)
        value = self.store.update("hand", 11.5, False)
        self.assertEqual(value.state, ObservationState.EXPIRED)
        self.assertEqual(value.confidence, 0)

    def test_old_identity_is_removed(self):
        self.store.update("hand", 10, True, 0.8)
        value = self.store.update("hand", 13, False)
        self.assertEqual(value.state, ObservationState.NOT_DETECTED)
        self.assertIsNone(value.payload)

    def test_detection_unavailable_is_distinct(self):
        self.assertEqual(self.store.update("face", 1, False, available=False).state, ObservationState.UNAVAILABLE)

    def test_camera_unavailable_is_distinct(self):
        self.assertEqual(self.store.update("face", 1, False, camera_available=False).state, ObservationState.CAMERA_UNAVAILABLE)


class SceneAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.analyzer = SceneAnalyzer(1.0, 2.0)
        self.profile = default_profile("camera-a", 0)
        self.frame = np.full((480, 640, 3), 125, dtype=np.uint8)
        cv2.rectangle(self.frame, (120, 280), (500, 430), (245, 245, 245), -1)
        cv2.rectangle(self.frame, (120, 280), (500, 430), (20, 20, 20), 4)

    def analyze(self, now=10.0, **kwargs):
        return self.analyzer.analyze(self.frame, detector(now, **kwargs), tracking(now), self.profile, now)

    def test_face_body_and_hands_visible(self):
        scene = self.analyze()
        self.assertTrue(scene.face.current and scene.body.current)
        self.assertEqual(scene.hand_visibility, 90)
        self.assertIsNone(scene.hand_quality.left_hand_detection)

    def test_face_missing(self):
        scene = self.analyzer.analyze(self.frame, detector(10, face=False), tracking(10, face=False), self.profile, 10)
        self.assertEqual(scene.face.state, ObservationState.NOT_DETECTED)

    def test_partial_hand_visibility(self):
        scene = self.analyzer.analyze(self.frame, detector(10), tracking(10, right=False), self.profile, 10)
        self.assertEqual(scene.hand_visibility, 45)

    def test_hand_temporary_occlusion(self):
        self.analyze(10)
        scene = self.analyzer.analyze(self.frame, detector(10.5), tracking(10.5, left=False), self.profile, 10.5)
        self.assertEqual(scene.left_hand.state, ObservationState.TEMPORARILY_OCCLUDED)

    def test_geometric_document_is_labelled_estimate(self):
        scene = self.analyze()
        self.assertGreaterEqual(len(scene.geometric_documents), 1)
        self.assertTrue(any("geometric estimates" in item for item in scene.limitations))

    def test_supported_book_is_model_evidence(self):
        book = SceneObjectDetection("book", (0.3, 0.6, 0.6, 0.9), 0.88)
        scene = self.analyze(objects=(book,))
        self.assertGreaterEqual(scene.material_visibility, 88)

    def test_phone_visibility_is_not_phone_use(self):
        phone = SceneObjectDetection("cell phone", (0.3, 0.6, 0.4, 0.8), 0.9)
        scene = self.analyze(objects=(phone,))
        self.assertEqual(scene.scene_objects[0].category, "cell phone")
        self.assertTrue(any("no use classification" in item for item in scene.interaction_estimates))
        self.assertTrue(any("not a classification" in item for item in scene.limitations))

    def test_workspace_partially_outside_frame_warns_through_low_score(self):
        clipped = replace(self.profile, workspace_polygon=((0, 0.8), (1, 0.8), (1, 1), (0, 1)))
        scene = self.analyzer.analyze(self.frame, detector(10), tracking(10), clipped, 10)
        self.assertLess(scene.workspace_coverage, 60)

    def test_dark_frame_has_poor_lighting(self):
        dark = np.zeros((480, 640, 3), dtype=np.uint8)
        scene = self.analyzer.analyze(dark, detector(10), tracking(10), self.profile, 10)
        self.assertLess(scene.image_quality.lighting_score, 20)

    def test_camera_disconnected_status(self):
        scene = self.analyzer.analyze(None, None, None, self.profile, 10, camera_available=False)
        self.assertEqual(scene.body.state, ObservationState.CAMERA_UNAVAILABLE)


class QualityAssessmentTests(unittest.TestCase):
    def setUp(self):
        analyzer = SceneAnalyzer()
        # A uniform image counts as an obstructed camera, so the desk is drawn.
        frame = np.full((480, 640, 3), 125, dtype=np.uint8)
        cv2.rectangle(frame, (120, 280), (500, 430), (245, 245, 245), -1)
        self.scene = analyzer.analyze(frame, detector(10), tracking(10), default_profile("camera-a", 0), 10)

    def test_weights_total_one_hundred(self):
        self.assertEqual(sum(WEIGHTS.values()), 100)

    def test_score_is_exact_weighted_average(self):
        result = CameraQualityAssessor().assess(self.scene)
        self.assertEqual(result.overall_score, round(0.8 * result.visibility_score + 0.2 * result.image_score))
        self.assertIn("visibility_component", result.contributions)

    def test_missing_workspace_warning_is_not_hidden(self):
        workspace = replace(self.scene.workspace_quality, visual_evidence=None, state="insufficient_evidence")
        scene = replace(self.scene, workspace_quality=workspace)
        result = CameraQualityAssessor().assess(scene)
        self.assertTrue(any("Workspace" in warning for warning in result.warnings))

    def test_poor_lighting_warning(self):
        quality = replace(self.scene.image_quality, lighting_score=0, sharpness_score=0)
        result = CameraQualityAssessor().assess(replace(self.scene, image_quality=quality))
        self.assertTrue(any("Image quality is low" in warning for warning in result.warnings))

    def test_partial_body_warning(self):
        body = replace(self.scene.body_quality, landmark_coverage=30, framing_score=30)
        result = CameraQualityAssessor().assess(replace(self.scene, body_quality=body))
        self.assertTrue(any("Upper-body" in warning for warning in result.warnings))

    def test_hand_detection_is_explicitly_unsupported(self):
        result = CameraQualityAssessor().assess(self.scene)
        self.assertEqual(result.dimension_states["hand_detection"], "unsupported")

    def test_repositioning_changes_quality(self):
        assessor = CameraQualityAssessor()
        low_scene = replace(self.scene, workspace_quality=replace(self.scene.workspace_quality, visual_evidence=10), face_quality=replace(self.scene.face_quality, coverage=10))
        high_scene = replace(self.scene, workspace_quality=replace(self.scene.workspace_quality, visual_evidence=100), face_quality=replace(self.scene.face_quality, coverage=100))
        low = assessor.assess(low_scene)
        high = assessor.assess(high_scene)
        self.assertGreater(high.overall_score, low.overall_score)


if __name__ == "__main__":
    unittest.main()
