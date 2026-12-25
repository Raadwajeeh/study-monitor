"""Local VIDEO-mode pose/person detector with optional face diagnostics."""

from __future__ import annotations

from dataclasses import dataclass
import math
import time
from pathlib import Path

# Before MediaPipe: this import holds back its usage metrics.
from app.core import usage_metrics  # noqa: F401
import mediapipe as mp
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision as mp_vision
import numpy as np

from .detector_interface import (
    DetectorFrameResult,
    HumanDetection,
    NormalizedBox,
    NormalizedPoint,
    SceneObjectDetection,
)


# COCO labels that are relevant to a study desk.
SCENE_CATEGORIES = ("person", "book", "cell phone", "laptop", "keyboard", "mouse", "tv")


def _clamp(value: float) -> float:
    value = float(value)
    return max(0.0, min(1.0, value)) if math.isfinite(value) else 0.0


def _iou(a: NormalizedBox, b: NormalizedBox) -> float:
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    intersection = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    union = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    union += max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1]) - intersection
    return intersection / union if union > 0 else 0.0


@dataclass(frozen=True)
class _FaceObservation:
    bbox: NormalizedBox
    landmarks: tuple[NormalizedPoint, ...]
    model_confidence: float | None
    evidence_quality: float
    visible_fraction: float
    yaw_deg: float
    pitch_deg: float
    roll_deg: float


class MediaPipeHumanDetector:
    """Pose-first presence evidence with independent optional face landmarks.

    Pose and EfficientDet person inference run for every submitted inference
    frame. Face inference is lower-frequency supplementary diagnostics. Cached
    face results retain their original timestamp and never authorize presence.
    """

    backend_name = "mediapipe_pose_video+efficientdet_lite0_video"

    def __init__(
        self,
        pose_model_path: Path,
        object_model_path: Path,
        face_model_path: Path | None = None,
        min_pose_confidence: float = 0.45,
        min_person_confidence: float = 0.38,
        min_face_confidence: float = 0.50,
        face_detection_enabled: bool = True,
        face_inference_fps: float = 2.0,
        scene_object_detection_enabled: bool = False,
        scene_object_min_confidence: float | None = None,
    ) -> None:
        self.loaded = False
        self.error_message = ""
        self.face_available = False
        self.face_error_message = ""
        self.face_detection_enabled = bool(face_detection_enabled)
        self.scene_object_detection_enabled = bool(scene_object_detection_enabled)
        self.min_person_confidence = float(min_person_confidence)
        self.scene_object_min_confidence = float(
            min_person_confidence if scene_object_min_confidence is None else scene_object_min_confidence
        )
        self.face_inference_interval = 1.0 / max(0.1, float(face_inference_fps))
        self._pose = None
        self._objects = None
        self._face = None
        self._last_timestamp_ms = -1
        self._last_face_started = -1e9
        self._last_face_timestamp: float | None = None
        self._last_faces: tuple[_FaceObservation, ...] = ()
        try:
            if not pose_model_path.exists():
                raise FileNotFoundError(f"Pose model not found: {pose_model_path}")
            pose_options = mp_vision.PoseLandmarkerOptions(
                base_options=mp_python.BaseOptions(model_asset_path=str(pose_model_path)),
                running_mode=mp_vision.RunningMode.VIDEO,
                num_poses=2,
                min_pose_detection_confidence=min_pose_confidence,
                min_pose_presence_confidence=min_pose_confidence,
                min_tracking_confidence=min_pose_confidence,
            )
            self._pose = mp_vision.PoseLandmarker.create_from_options(pose_options)
            if object_model_path.exists():
                object_options = mp_vision.ObjectDetectorOptions(
                    base_options=mp_python.BaseOptions(model_asset_path=str(object_model_path)),
                    running_mode=mp_vision.RunningMode.VIDEO,
                    # Objects must not push a person out of a short result list.
                    max_results=(16 if self.scene_object_detection_enabled else 6),
                    score_threshold=(
                        min(self.min_person_confidence, self.scene_object_min_confidence)
                        if self.scene_object_detection_enabled
                        else self.min_person_confidence
                    ),
                    category_allowlist=(
                        list(SCENE_CATEGORIES) if self.scene_object_detection_enabled else ["person"]
                    ),
                )
                self._objects = mp_vision.ObjectDetector.create_from_options(object_options)
            self.loaded = True
        except Exception as exc:
            self.error_message = str(exc)
            self.close()
            return

        if self.face_detection_enabled and face_model_path is not None:
            if not face_model_path.exists():
                self.face_error_message = f"Face model not found: {face_model_path}"
            else:
                try:
                    face_options = mp_vision.FaceLandmarkerOptions(
                        base_options=mp_python.BaseOptions(model_asset_path=str(face_model_path)),
                        running_mode=mp_vision.RunningMode.VIDEO,
                        num_faces=2,
                        min_face_detection_confidence=min_face_confidence,
                        min_face_presence_confidence=min_face_confidence,
                        min_tracking_confidence=min_face_confidence,
                        output_face_blendshapes=False,
                        output_facial_transformation_matrixes=False,
                    )
                    self._face = mp_vision.FaceLandmarker.create_from_options(face_options)
                    self.face_available = True
                except Exception as exc:
                    self.face_error_message = str(exc)

    def detect(self, frame_rgb: np.ndarray, timestamp_monotonic: float) -> DetectorFrameResult:
        started = time.monotonic()
        height, width = frame_rgb.shape[:2]
        if not self.loaded or self._pose is None:
            return DetectorFrameResult(
                timestamp_monotonic,
                backend_name=self.backend_name,
                processing_resolution=(width, height),
                pose_status="failed",
                person_status="failed",
                face_status="unavailable",
                error=self.error_message or "Detector is not loaded",
            )
        timestamp_ms = max(self._last_timestamp_ms + 1, int(timestamp_monotonic * 1000.0))
        self._last_timestamp_ms = timestamp_ms
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(frame_rgb))
        debug: dict[str, object] = {}
        errors: list[str] = []

        pose_started = time.monotonic()
        pose_detections: list[HumanDetection] = []
        raw_pose_count = 0
        pose_status = "no_landmarks"
        try:
            pose_result = self._pose.detect_for_video(image, timestamp_ms)
            raw_pose_count = len(pose_result.pose_landmarks)
            filtered_pose_count = 0
            for pose in pose_result.pose_landmarks:
                visible: list[tuple[int, float, float, float]] = []
                calibration_visibility: list[tuple[int, float, float, float]] = []
                for index, landmark in enumerate(pose):
                    visibility = _clamp(float(getattr(landmark, "visibility", 0.0) or 0.0))
                    if math.isfinite(float(landmark.x)) and math.isfinite(float(landmark.y)):
                        calibration_visibility.append((index, _clamp(landmark.x), _clamp(landmark.y), visibility))
                    evidence = max(
                        visibility,
                        float(getattr(landmark, "presence", 0.0) or 0.0),
                    )
                    if evidence >= 0.25:
                        visible.append((index, _clamp(landmark.x), _clamp(landmark.y), evidence))
                if not visible:
                    filtered_pose_count += 1
                    continue
                xs = [item[1] for item in visible]
                ys = [item[2] for item in visible]
                box = (
                    _clamp(min(xs) - 0.04),
                    _clamp(min(ys) - 0.06),
                    _clamp(max(xs) + 0.04),
                    _clamp(max(ys) + 0.06),
                )
                landmark_points = tuple((item[1], item[2]) for item in visible)
                indexed_landmarks = tuple((item[0], item[1], item[2], item[3]) for item in visible)
                visible_indices = {item[0] for item in visible if item[3] >= 0.45}
                upper = len(visible_indices.intersection({0, 11, 12, 13, 14, 15, 16, 23, 24})) >= 2
                confidence = sum(item[3] for item in visible) / len(visible)
                pose_face = bool(visible_indices.intersection({0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10}))
                pose_detections.append(
                    HumanDetection(
                        bbox=box,
                        confidence=confidence,
                        pose_confidence=confidence,
                        landmarks=landmark_points,
                        indexed_landmarks=indexed_landmarks,
                        pose_landmark_visibility=tuple(calibration_visibility),
                        face_evidence=pose_face,
                        face_source="pose_inferred" if pose_face else "none",
                        upper_body_evidence=upper,
                        source="mediapipe_pose",
                    )
                )
            if pose_detections:
                pose_status = "detected"
            elif raw_pose_count:
                pose_status = "filtered"
            debug["raw_pose_candidates"] = raw_pose_count
            debug["filtered_pose_candidates"] = filtered_pose_count
        except Exception as exc:
            pose_status = "failed"
            errors.append(f"pose: {exc}")
        pose_latency = (time.monotonic() - pose_started) * 1000.0

        person_started = time.monotonic()
        person_boxes: list[tuple[NormalizedBox, float]] = []
        scene_objects: list[SceneObjectDetection] = []
        person_status = "unavailable"
        if self._objects is not None:
            try:
                object_result = self._objects.detect_for_video(image, timestamp_ms)
                for detection in object_result.detections:
                    if not detection.categories:
                        continue
                    category = detection.categories[0]
                    category_name = (category.category_name or "").lower()
                    bbox = detection.bounding_box
                    box = (
                        _clamp(bbox.origin_x / width),
                        _clamp(bbox.origin_y / height),
                        _clamp((bbox.origin_x + bbox.width) / width),
                        _clamp((bbox.origin_y + bbox.height) / height),
                    )
                    score = float(category.score or 0.0)
                    if category_name == "person":
                        if score >= self.min_person_confidence:
                            person_boxes.append((box, score))
                    elif self.scene_object_detection_enabled and score >= self.scene_object_min_confidence:
                        scene_objects.append(SceneObjectDetection(category_name, box, score))
                person_status = "detected" if person_boxes else "no_detections"
            except Exception as exc:
                person_status = "failed"
                errors.append(f"person: {exc}")
        person_latency = (time.monotonic() - person_started) * 1000.0

        face_latency = 0.0
        face_ran = False
        if not self.face_detection_enabled:
            face_status = "disabled"
            faces: tuple[_FaceObservation, ...] = ()
            face_timestamp = None
        elif not self.face_available or self._face is None:
            face_status = "unavailable"
            faces = ()
            face_timestamp = None
            if self.face_error_message:
                debug["face_error"] = self.face_error_message
        elif timestamp_monotonic - self._last_face_started < self.face_inference_interval:
            face_status = "skipped_cached" if self._last_faces else "skipped"
            faces = self._last_faces
            face_timestamp = self._last_face_timestamp
        else:
            face_ran = True
            self._last_face_started = timestamp_monotonic
            face_started = time.monotonic()
            try:
                face_result = self._face.detect_for_video(image, timestamp_ms)
                parsed_faces = tuple(self._parse_face(face) for face in face_result.face_landmarks if face)
                self._last_faces = parsed_faces
                self._last_face_timestamp = timestamp_monotonic
                faces = parsed_faces
                face_timestamp = timestamp_monotonic
                face_status = "detected" if faces else "no_landmarks"
            except Exception as exc:
                faces = self._last_faces
                face_timestamp = self._last_face_timestamp
                face_status = "failed"
                debug["face_runtime_error"] = str(exc)
            face_latency = (time.monotonic() - face_started) * 1000.0

        merged: list[HumanDetection] = []
        used_person_boxes: set[int] = set()
        for pose_detection in pose_detections:
            best_index = max(
                range(len(person_boxes)),
                key=lambda index: _iou(pose_detection.bbox, person_boxes[index][0]),
                default=-1,
            )
            if best_index >= 0 and _iou(pose_detection.bbox, person_boxes[best_index][0]) >= 0.10:
                person_box, person_confidence = person_boxes[best_index]
                used_person_boxes.add(best_index)
                merged.append(self._with_person_and_face(pose_detection, person_box, person_confidence, faces))
            else:
                merged.append(self._with_face(pose_detection, faces))
        for index, (box, confidence) in enumerate(person_boxes):
            if index not in used_person_boxes:
                merged.append(
                    self._with_face(
                        HumanDetection(
                            bbox=box,
                            confidence=confidence,
                            person_confidence=confidence,
                            upper_body_evidence=False,
                            source="efficientdet_person",
                        ),
                        faces,
                    )
                )

        debug["pose_candidates"] = len(pose_detections)
        debug["person_boxes"] = len(person_boxes)
        debug["face_candidates"] = len(faces)
        if errors:
            debug["nonfatal_errors"] = tuple(errors)
        fatal_error = " | ".join(errors) if pose_status == "failed" and person_status in ("failed", "unavailable") else ""
        return DetectorFrameResult(
            timestamp_monotonic=timestamp_monotonic,
            detections=tuple(merged),
            scene_objects=tuple(scene_objects),
            backend_name=self.backend_name,
            inference_latency_ms=(time.monotonic() - started) * 1000.0,
            processing_resolution=(width, height),
            pose_detected=bool(pose_detections),
            person_detected=bool(merged),
            face_detected=bool(faces),
            pose_status=pose_status,
            person_status=person_status,
            face_status=face_status,
            pose_inference_latency_ms=pose_latency,
            person_inference_latency_ms=person_latency,
            face_inference_latency_ms=face_latency,
            face_observation_timestamp=face_timestamp,
            pose_inference_ran=True,
            person_inference_ran=self._objects is not None,
            face_inference_ran=face_ran,
            error=fatal_error,
            debug=debug,
        )

    @staticmethod
    def _parse_face(face) -> _FaceObservation:
        raw_points = tuple((float(point.x), float(point.y)) for point in face)
        points = tuple((_clamp(x), _clamp(y)) for x, y in raw_points)
        finite_points = [point for point in raw_points if all(math.isfinite(value) for value in point)]
        xs = [point[0] for point in finite_points] or [0.0]
        ys = [point[1] for point in finite_points] or [0.0]
        raw_bbox = (min(xs), min(ys), max(xs), max(ys))
        bbox = tuple(_clamp(value) for value in raw_bbox)
        raw_area = max(0.0, raw_bbox[2] - raw_bbox[0]) * max(0.0, raw_bbox[3] - raw_bbox[1])
        visible_area = max(0.0, bbox[2] - bbox[0]) * max(0.0, bbox[3] - bbox[1])
        visible_fraction = min(1.0, visible_area / raw_area) if raw_area > 1e-9 else 0.0
        required = (1, 33, 263, 152)
        required_valid = sum(
            1 for index in required
            if index < len(raw_points) and all(math.isfinite(value) for value in raw_points[index])
        )
        finite_ratio = sum(1 for point in raw_points if all(math.isfinite(value) for value in point)) / max(1, len(raw_points))
        evidence_quality = min(1.0, 0.7 * required_valid / len(required) + 0.3 * finite_ratio)
        nose, left_eye, right_eye, chin = face[1], face[33], face[263], face[152]
        eye_dx = max(1e-5, float(right_eye.x - left_eye.x))
        eye_mid_x = (left_eye.x + right_eye.x) / 2.0
        eye_mid_y = (left_eye.y + right_eye.y) / 2.0
        yaw = max(-60.0, min(60.0, ((nose.x - eye_mid_x) / abs(eye_dx)) * 55.0))
        face_height = max(1e-5, float(chin.y - eye_mid_y))
        pitch = max(-50.0, min(50.0, ((nose.y - eye_mid_y) / face_height - 0.45) * 70.0))
        roll = max(-45.0, min(45.0, math.degrees(math.atan2(right_eye.y - left_eye.y, eye_dx))))
        return _FaceObservation(
            bbox, points, None, evidence_quality, visible_fraction,
            float(yaw), float(pitch), float(roll),
        )

    @staticmethod
    def _matching_face(box: NormalizedBox, faces: tuple[_FaceObservation, ...]) -> _FaceObservation | None:
        matches = [face for face in faces if _iou(box, face.bbox) > 0.0]
        return max(matches, key=lambda face: _iou(box, face.bbox), default=None)

    def _with_face(self, detection: HumanDetection, faces: tuple[_FaceObservation, ...]) -> HumanDetection:
        face = self._matching_face(detection.bbox, faces)
        if face is None:
            return detection
        return HumanDetection(
            bbox=detection.bbox,
            confidence=detection.confidence,
            pose_confidence=detection.pose_confidence,
            person_confidence=detection.person_confidence,
            landmarks=detection.landmarks,
            indexed_landmarks=detection.indexed_landmarks,
            pose_landmark_visibility=detection.pose_landmark_visibility,
            face_evidence=True,
            face_landmarks=face.landmarks,
            face_bbox=face.bbox,
            # Retained only as a compatibility field.  It now carries evidence
            # quality rather than an invented model-confidence value.
            face_confidence=face.evidence_quality,
            face_model_confidence=face.model_confidence,
            face_evidence_quality=face.evidence_quality,
            face_visible_fraction=face.visible_fraction,
            face_source="face_landmarker",
            head_yaw_deg=face.yaw_deg,
            head_pitch_deg=face.pitch_deg,
            head_roll_deg=face.roll_deg,
            upper_body_evidence=detection.upper_body_evidence,
            source=detection.source,
        )

    def _with_person_and_face(
        self,
        pose: HumanDetection,
        person_box: NormalizedBox,
        person_confidence: float,
        faces: tuple[_FaceObservation, ...],
    ) -> HumanDetection:
        combined = HumanDetection(
            bbox=person_box,
            confidence=max(pose.confidence, person_confidence),
            pose_confidence=pose.pose_confidence,
            person_confidence=person_confidence,
            landmarks=pose.landmarks,
            indexed_landmarks=pose.indexed_landmarks,
            pose_landmark_visibility=pose.pose_landmark_visibility,
            face_evidence=pose.face_evidence,
            face_source=pose.face_source,
            upper_body_evidence=pose.upper_body_evidence,
            source="mediapipe_pose+efficientdet_person",
        )
        return self._with_face(combined, faces)

    def close(self) -> None:
        for resource_name in ("_pose", "_objects", "_face"):
            resource = getattr(self, resource_name, None)
            if resource is not None:
                try:
                    resource.close()
                except Exception:
                    pass
                setattr(self, resource_name, None)
        self.loaded = False
        self.face_available = False

