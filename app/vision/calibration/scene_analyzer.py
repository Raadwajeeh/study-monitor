"""Local, non-cognitive analysis of camera coverage and visible scene evidence."""

from __future__ import annotations

from dataclasses import dataclass
import math

import cv2
import numpy as np

from app.vision.human_tracking.detector_interface import (
    DetectorFrameResult,
    HumanDetection,
    NormalizedBox,
    SceneObjectDetection,
)
from app.vision.human_tracking.presence_tracker import TrackingResult
from .profile import CalibrationProfile, VisualZone
from .temporal import TemporalObservation, TemporalObservationStore


SUPPORTED_STUDY_OBJECTS = frozenset({"book"})
SUPPORTED_DEVICES = frozenset({"laptop", "keyboard", "mouse", "cell phone", "tv"})
UNSUPPORTED_TARGETS = ("notebook", "paper", "pen", "pencil", "tablet")


def _clamp(value: float) -> float:
    value = float(value)
    return max(0.0, min(1.0, value)) if math.isfinite(value) else 0.0


def _inside(point: tuple[float, float], polygon: tuple[tuple[float, float], ...]) -> bool:
    if len(polygon) < 3:
        return False
    return cv2.pointPolygonTest(np.asarray(polygon, dtype=np.float32), point, False) >= 0


def _box_centre(box: NormalizedBox) -> tuple[float, float]:
    return (box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0


def _box_area(box: NormalizedBox) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def _box_overlap(box: NormalizedBox, zone: NormalizedBox) -> float:
    x1, y1 = max(box[0], zone[0]), max(box[1], zone[1])
    x2, y2 = min(box[2], zone[2]), min(box[3], zone[3])
    return max(0.0, x2 - x1) * max(0.0, y2 - y1) / max(_box_area(box), 1e-9)


def _iou(first: NormalizedBox, second: NormalizedBox) -> float:
    x1, y1 = max(first[0], second[0]), max(first[1], second[1])
    x2, y2 = min(first[2], second[2]), min(first[3], second[3])
    intersection = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    union = _box_area(first) + _box_area(second) - intersection
    return intersection / union if union > 0 else 0.0


def _zone(profile: CalibrationProfile, name: str) -> VisualZone | None:
    zone = profile.zones.get(name)
    return zone if zone and zone.enabled else None


def _polygon_area(polygon: tuple[tuple[float, float], ...]) -> float:
    if len(polygon) < 3:
        return 0.0
    return abs(float(cv2.contourArea(np.asarray(polygon, dtype=np.float32))))


@dataclass(frozen=True)
class ImageQuality:
    brightness: float
    lighting_score: int
    sharpness: float
    sharpness_score: int
    obstructed: bool
    freshness: int


@dataclass(frozen=True)
class FaceQuality:
    detected: bool
    model_confidence: float | None
    evidence_quality: int | None
    coverage: int | None
    freshness: int
    clipping: int | None
    size_score: int | None
    zone_score: int | None
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class BodyQuality:
    landmark_coverage: int | None
    framing_score: int | None
    freshness: int
    detected_landmarks: tuple[str, ...]
    missing_landmarks: tuple[str, ...]
    region_scores: dict[str, int]
    zone_score: int | None
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class HandQuality:
    left_wrist_visibility: int | None
    right_wrist_visibility: int | None
    left_hand_detection: bool | None
    right_hand_detection: bool | None
    finger_landmarks_available: bool
    left_position: tuple[float, float] | None
    right_position: tuple[float, float] | None
    freshness: int
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class WorkspaceQuality:
    configured_area: int
    frame_coverage: int
    visual_evidence: int | None
    freshness: int
    state: str
    work_zone_overlap: int
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class DocumentCandidate:
    bbox: NormalizedBox
    geometry_quality: int
    area_score: int
    boundary_clarity: int
    workspace_position: int
    continuity: int


@dataclass(frozen=True)
class MaterialQuality:
    book_model_confidence: int | None
    book_model_state: str
    book_position: str
    document_geometry_quality: int | None
    candidates: tuple[DocumentCandidate, ...]
    model_freshness: int
    geometry_freshness: int
    freshness: int
    state: str
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class DeviceObservation:
    category: str
    confidence: int
    position: str
    freshness: int


@dataclass(frozen=True)
class DeviceQuality:
    state: str
    detections: tuple[DeviceObservation, ...]
    supported_categories: tuple[str, ...]
    unsupported_categories: tuple[str, ...]


@dataclass(frozen=True)
class SceneAnalysis:
    timestamp_monotonic: float
    face: TemporalObservation
    body: TemporalObservation
    left_hand: TemporalObservation
    right_hand: TemporalObservation
    objects: tuple[TemporalObservation, ...]
    geometric_documents: tuple[NormalizedBox, ...]
    image_quality: ImageQuality
    workspace_coverage: int
    face_visibility: int
    body_visibility: int
    hand_visibility: int
    material_visibility: int
    device_visibility: int
    scene_objects: tuple[SceneObjectDetection, ...]
    head_orientation: str
    body_movement: float
    hand_movement: float
    interaction_estimates: tuple[str, ...]
    limitations: tuple[str, ...]
    face_quality: FaceQuality
    body_quality: BodyQuality
    hand_quality: HandQuality
    workspace_quality: WorkspaceQuality
    material_quality: MaterialQuality
    device_quality: DeviceQuality


class SceneAnalyzer:
    """Combines current detector output, geometry, image quality and short history."""

    def __init__(self, grace_seconds: float = 1.5, stale_seconds: float = 3.0) -> None:
        self.temporal = TemporalObservationStore(grace_seconds, stale_seconds)
        self._previous_points: dict[str, tuple[float, float, float]] = {}
        self._document_history: tuple[tuple[NormalizedBox, int], ...] = ()
        self.face_stale_seconds = max(0.75, min(float(stale_seconds), 1.5))
        self.observation_stale_seconds = max(0.75, min(float(stale_seconds), 1.5))

    def analyze(
        self,
        frame_bgr: np.ndarray | None,
        detection: DetectorFrameResult | None,
        tracking: TrackingResult | None,
        profile: CalibrationProfile,
        now: float,
        *,
        camera_available: bool = True,
        frame_timestamp: float | None = None,
    ) -> SceneAnalysis:
        selected = tracking.selected_track if tracking else None
        detection_age = max(0.0, now - detection.timestamp_monotonic) if detection else self.observation_stale_seconds
        detection_freshness = int(round(100 * max(0.0, 1.0 - detection_age / self.observation_stale_seconds)))
        frame_age = max(0.0, now - frame_timestamp) if frame_timestamp is not None else 0.0
        frame_freshness = int(round(100 * max(0.0, 1.0 - frame_age / self.observation_stale_seconds)))
        fresh_track = bool(selected and selected.missing_seconds <= 1e-6 and detection_freshness > 0)
        matched = self._matched_detection(detection, selected.bbox if selected and fresh_track else None)
        if matched is None and selected and fresh_track:
            # Backward compatibility for callers that supply a tracking
            # snapshot without retaining DetectorFrameResult.detections.
            matched = HumanDetection(
                bbox=selected.bbox,
                confidence=selected.evidence_quality,
                landmarks=selected.landmarks,
                indexed_landmarks=selected.indexed_landmarks,
                face_evidence=selected.face_evidence,
                face_landmarks=selected.face_landmarks,
                face_bbox=selected.face_bbox,
                face_confidence=selected.face_confidence,
                face_source=selected.face_source,
                head_yaw_deg=selected.head_yaw_deg,
                head_pitch_deg=selected.head_pitch_deg,
                head_roll_deg=selected.head_roll_deg,
                upper_body_evidence=selected.upper_body_evidence,
                source=selected.source,
            )

        face_quality = self._face_quality(detection, matched, profile, now, camera_available)
        face_available = bool(detection and detection.face_status not in {"disabled", "unavailable", "failed"})
        face = self.temporal.update(
            "face", now, face_quality.detected,
            (face_quality.evidence_quality or 0) / 100.0,
            matched.face_bbox if matched else None,
            available=face_available, camera_available=camera_available,
        )

        body_quality = self._body_quality(matched, selected, profile, detection_freshness, camera_available)
        body_detected = body_quality.landmark_coverage is not None and bool(body_quality.detected_landmarks)
        body = self.temporal.update(
            "body", now, body_detected,
            (body_quality.landmark_coverage or 0) / 100.0,
            selected.bbox if selected else None,
            available=bool(detection and detection.pose_status not in {"unavailable", "failed"}),
            camera_available=camera_available,
        )

        indexed = {item[0]: item for item in (matched.pose_landmark_visibility or matched.indexed_landmarks)} if matched else {}
        hands: list[TemporalObservation] = []
        for key, index in (("left_hand", 15), ("right_hand", 16)):
            landmark = indexed.get(index)
            visible = bool(fresh_track and landmark and landmark[3] >= 0.35)
            payload = (landmark[1], landmark[2]) if landmark else None
            hands.append(self.temporal.update(
                key, now, visible, landmark[3] if landmark else 0.0, payload,
                available=bool(detection and detection.pose_status not in {"unavailable", "failed"}),
                camera_available=camera_available,
            ))
        hand_quality = self._hand_quality(indexed, detection_freshness if fresh_track else 0, camera_available)

        scene_objects = detection.scene_objects if detection and detection_freshness > 0 else ()
        object_observations: list[TemporalObservation] = []
        objects_available = bool(detection and detection.person_status not in {"unavailable", "failed"})
        for category in sorted(SUPPORTED_STUDY_OBJECTS | SUPPORTED_DEVICES):
            matches = [item for item in scene_objects if item.category == category]
            best = max(matches, key=lambda item: item.confidence, default=None)
            object_observations.append(self.temporal.update(
                f"object:{category}", now, best is not None,
                best.confidence if best else 0.0, best,
                available=objects_available, camera_available=camera_available,
            ))

        image_quality = self._image_quality(frame_bgr, frame_freshness)
        workspace_quality = self._workspace_quality(frame_bgr, profile, image_quality, camera_available, frame_freshness)
        candidates = self._document_candidates(frame_bgr if frame_freshness > 0 else None, profile)
        material_quality = self._material_quality(scene_objects, candidates, profile, camera_available, objects_available, detection_freshness, frame_freshness)
        device_quality = self._device_quality(scene_objects, profile, camera_available, objects_available, detection_freshness)

        body_movement = self._movement("body", _box_centre(selected.bbox) if selected and fresh_track else None, now)
        hand_movement = max(
            self._movement("left_hand", hands[0].payload if hands[0].current else None, now),
            self._movement("right_hand", hands[1].payload if hands[1].current else None, now),
        )
        orientation = "unavailable"
        if selected and face_quality.detected and selected.head_yaw_deg is not None:
            orientation = f"yaw {selected.head_yaw_deg:.0f}°, pitch {selected.head_pitch_deg or 0.0:.0f}°, roll {selected.head_roll_deg or 0.0:.0f}° (estimate)"

        current_wrists = [item.payload for item in hands if item.current and item.payload]
        interactions: list[str] = []
        for item in scene_objects:
            inside_workspace = self._inside_effective_workspace(_box_centre(item.bbox), profile)
            near_hand = any(self._point_near_box(point, item.bbox, 0.08) for point in current_wrists)
            if item.category == "cell phone":
                state = "potentially wrist-near" if near_hand else ("visible in workspace" if inside_workspace else "visible")
                interactions.append(f"phone: {state}; no use classification")
            else:
                location = "inside workspace" if inside_workspace else "outside workspace"
                interactions.append(f"{item.category}: {location}" + ("; wrist-near estimate" if near_hand else ""))
        for index, candidate in enumerate(candidates, start=1):
            if any(self._point_near_box(point, candidate.bbox, 0.06) for point in current_wrists):
                interactions.append(f"geometric document candidate {index}: wrist-near estimate")

        limitations = (
            "Face Landmarker supplies landmarks, not a per-result model confidence; face evidence quality is labelled separately.",
            "Wrist landmarks come from Pose Landmarker; no Hand Landmarker or finger landmarks are available.",
            "Workspace visual evidence is an image/geometry estimate, not model detection of a desk surface.",
            "Paper/notebook candidates are geometric estimates, not model detections.",
            "The current object model has no pen, pencil, paper, notebook or tablet class.",
            "Device detection is not a classification of device use, distraction, or study activity.",
        )
        return SceneAnalysis(
            float(now), face, body, hands[0], hands[1], tuple(object_observations),
            tuple(item.bbox for item in candidates), image_quality,
            workspace_quality.visual_evidence or 0,
            face_quality.coverage or 0,
            body_quality.landmark_coverage or 0,
            int(round(((hand_quality.left_wrist_visibility or 0) + (hand_quality.right_wrist_visibility or 0)) / 2)),
            max(filter(lambda value: value is not None, (material_quality.book_model_confidence, material_quality.document_geometry_quality)), default=0),
            max((item.confidence for item in device_quality.detections), default=0),
            tuple(scene_objects), orientation, body_movement, hand_movement,
            tuple(interactions), limitations, face_quality, body_quality, hand_quality,
            workspace_quality, material_quality, device_quality,
        )

    @staticmethod
    def _matched_detection(detection: DetectorFrameResult | None, box: NormalizedBox | None) -> HumanDetection | None:
        if detection is None or box is None:
            return None
        candidate = max(detection.detections, key=lambda item: _iou(item.bbox, box), default=None)
        return candidate if candidate is not None and _iou(candidate.bbox, box) >= 0.05 else None

    def _face_quality(self, detection, matched, profile, now, camera_available) -> FaceQuality:
        reasons: list[str] = []
        if not camera_available:
            return FaceQuality(False, None, None, None, 0, None, None, None, ("Camera unavailable.",))
        if detection is None or detection.face_status in {"disabled", "unavailable", "failed"}:
            return FaceQuality(False, None, None, None, 0, None, None, None, (f"Face model {detection.face_status if detection else 'unavailable'}.",))
        timestamp = detection.face_observation_timestamp
        if timestamp is None and detection.face_status == "detected":
            timestamp = detection.timestamp_monotonic
        age = max(0.0, now - timestamp) if timestamp is not None else self.face_stale_seconds
        freshness = int(round(100 * max(0.0, 1.0 - age / self.face_stale_seconds)))
        if freshness == 0:
            reasons.append(f"Face result is stale ({age:.2f}s old).")
        box = matched.face_bbox if matched else None
        valid_box = bool(box and _box_area(box) > 1e-5)
        detected = bool(valid_box and freshness > 0 and matched and matched.face_evidence)
        if not valid_box:
            reasons.append("No valid current face bounding box.")
        evidence = None
        model_confidence = matched.face_model_confidence if matched else None
        if matched and valid_box:
            evidence_value = matched.face_evidence_quality or matched.face_confidence
            evidence = int(round(100 * _clamp(evidence_value)))
            if matched.face_evidence_quality <= 0 and matched.face_confidence > 0:
                reasons.append("Legacy face evidence value used; no model confidence is available.")
        clipping = int(round(100 * _clamp(matched.face_visible_fraction))) if matched and matched.face_visible_fraction > 0 else (100 if valid_box else None)
        size = int(round(100 * min(1.0, _box_area(box) / 0.035))) if box else None
        zone = _zone(profile, "face")
        zone_score = int(round(100 * _box_overlap(box, zone.bounds))) if box and zone else (100 if box else None)
        if clipping is not None and clipping < 85:
            reasons.append("Face is clipped by the image boundary.")
        if size is not None and size < 45:
            reasons.append("Face occupies a small part of the frame.")
        if zone_score is not None and zone_score < 60:
            reasons.append("Face lies partly outside the configured Face Zone.")
        coverage = None
        if detected and evidence is not None and clipping is not None and size is not None and zone_score is not None:
            coverage = int(round((0.35 * evidence + 0.25 * clipping + 0.20 * size + 0.20 * zone_score) * freshness / 100.0))
        if model_confidence is None:
            reasons.append("Per-result face model confidence is not provided; it is not inferred from landmark presence.")
        return FaceQuality(detected, model_confidence, evidence, coverage, freshness, clipping, size, zone_score, tuple(reasons))

    @staticmethod
    def _body_quality(matched, selected, profile, detection_freshness, camera_available) -> BodyQuality:
        names = {0: "nose", 7: "left ear", 8: "right ear", 11: "left shoulder", 12: "right shoulder", 13: "left elbow", 14: "right elbow", 15: "left wrist", 16: "right wrist", 23: "left hip", 24: "right hip"}
        if not camera_available:
            return BodyQuality(None, None, 0, (), tuple(names.values()), {}, None, ("Camera unavailable.",))
        raw = matched.pose_landmark_visibility if matched else ()
        if not raw and matched:
            raw = matched.indexed_landmarks
        indexed = {item[0]: item for item in raw}
        detected = tuple(name for index, name in names.items() if index in indexed and indexed[index][3] >= 0.35)
        missing = tuple(name for index, name in names.items() if index not in indexed or indexed[index][3] < 0.35)
        groups = {"head": (0, 7, 8), "shoulders": (11, 12), "chest": (11, 12, 23, 24), "arms": (13, 14, 15, 16)}
        region_scores = {name: int(round(100 * sum(_clamp(indexed[index][3]) for index in indices if index in indexed) / len(indices))) for name, indices in groups.items()}
        freshness = detection_freshness if matched and selected and selected.missing_seconds <= 1e-6 else 0
        coverage = int(round(sum(region_scores.values()) / len(region_scores))) if raw and freshness else None
        zone = _zone(profile, "body")
        visible_points = [(item[1], item[2]) for item in raw if item[3] >= 0.35]
        zone_score = int(round(100 * sum(1 for point in visible_points if zone and zone.bounds[0] <= point[0] <= zone.bounds[2] and zone.bounds[1] <= point[1] <= zone.bounds[3]) / len(visible_points))) if visible_points and zone else (100 if visible_points else None)
        framing_score = int(round(0.85 * coverage + 0.15 * zone_score)) if coverage is not None and zone_score is not None else coverage
        reasons = []
        if not raw:
            reasons.append("No current Pose Landmarker evidence.")
        if missing:
            reasons.append("Missing or low-visibility landmarks: " + ", ".join(missing) + ".")
        if zone_score is not None and zone_score < 60:
            reasons.append("Many visible pose landmarks lie outside the configured Body Zone.")
        return BodyQuality(coverage, framing_score, freshness, detected, missing, region_scores, zone_score, tuple(reasons))

    @staticmethod
    def _hand_quality(indexed, freshness, camera_available) -> HandQuality:
        if not camera_available:
            return HandQuality(None, None, None, None, False, None, None, 0, ("Camera unavailable.",))
        left, right = indexed.get(15), indexed.get(16)
        left_score = int(round(100 * _clamp(left[3]))) if left and freshness > 0 else 0
        right_score = int(round(100 * _clamp(right[3]))) if right and freshness > 0 else 0
        reasons = ["No Hand Landmarker is installed; hand detection and finger landmarks are unsupported in Phase A."]
        if not left or left_score < 35:
            reasons.append("Left wrist is missing or low visibility.")
        if not right or right_score < 35:
            reasons.append("Right wrist is missing or low visibility.")
        return HandQuality(left_score, right_score, None, None, False, (left[1], left[2]) if left and freshness > 0 else None, (right[1], right[2]) if right and freshness > 0 else None, freshness, tuple(reasons))

    @staticmethod
    def _workspace_quality(frame, profile, image_quality, camera_available, freshness) -> WorkspaceQuality:
        polygon = profile.workspace_polygon
        area = _polygon_area(polygon)
        configured = int(round(100 * _clamp(area)))
        if not camera_available or frame is None or frame.size == 0 or freshness <= 0:
            return WorkspaceQuality(configured, 0, None, 0, "insufficient_evidence", 0, ("No fresh image is available.",))
        clipped = tuple((_clamp(x), _clamp(y)) for x, y in polygon)
        frame_coverage = int(round(100 * _polygon_area(clipped) / area)) if area > 1e-9 else 0
        work_zone = _zone(profile, "work")
        if work_zone:
            geometry_size = 1000
            polygon_mask = np.zeros((geometry_size, geometry_size), dtype=np.uint8)
            polygon_points = np.asarray([(int(x * (geometry_size - 1)), int(y * (geometry_size - 1))) for x, y in clipped], dtype=np.int32)
            cv2.fillPoly(polygon_mask, [polygon_points], 1)
            zone_mask_geometry = np.zeros_like(polygon_mask)
            x1, y1, x2, y2 = work_zone.bounds
            cv2.rectangle(zone_mask_geometry, (int(x1 * geometry_size), int(y1 * geometry_size)), (int(x2 * geometry_size), int(y2 * geometry_size)), 1, -1)
            overlap_pixels = int(np.count_nonzero(cv2.bitwise_and(polygon_mask, zone_mask_geometry)))
            polygon_pixels = int(np.count_nonzero(polygon_mask))
            work_overlap = int(round(100 * overlap_pixels / polygon_pixels)) if polygon_pixels else 0
        else:
            work_overlap = 100
        height, width = frame.shape[:2]
        mask = np.zeros((height, width), dtype=np.uint8)
        points = np.asarray([(int(x * (width - 1)), int(y * (height - 1))) for x, y in clipped], dtype=np.int32)
        if len(points) >= 3:
            cv2.fillPoly(mask, [points], 255)
        if work_zone:
            zone_mask = np.zeros_like(mask)
            x1, y1, x2, y2 = work_zone.bounds
            cv2.rectangle(zone_mask, (int(x1 * width), int(y1 * height)), (int(x2 * width), int(y2 * height)), 255, -1)
            mask = cv2.bitwise_and(mask, zone_mask)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        pixels = gray[mask > 0]
        reasons: list[str] = []
        evidence: int | None = None
        state = "insufficient_evidence"
        if pixels.size >= max(100, int(width * height * 0.005)) and not image_quality.obstructed:
            local_std = float(np.std(pixels))
            edges = cv2.Canny(gray, 55, 150)
            edge_density = float(np.count_nonzero(edges[mask > 0])) / max(1, pixels.size)
            if local_std >= 6.0 or edge_density >= 0.012:
                contrast_score = min(100.0, local_std / 32.0 * 100.0)
                edge_score = min(100.0, edge_density / 0.055 * 100.0)
                evidence = int(round((0.55 * contrast_score + 0.45 * edge_score) * work_overlap / 100.0))
                state = "geometric_estimate"
            else:
                reasons.append("The configured region has too little visual variation for a reliable geometry estimate.")
        else:
            reasons.append("The configured workspace has insufficient fresh, unobstructed pixels.")
        if work_overlap < 70:
            reasons.append("Workspace Polygon lies substantially outside the configured Work Zone.")
        reasons.append("Visual evidence estimates image structure only; it does not confirm a desk surface.")
        return WorkspaceQuality(configured, frame_coverage, evidence, freshness, state, work_overlap, tuple(reasons))

    def _document_candidates(self, frame, profile) -> tuple[DocumentCandidate, ...]:
        if frame is None or frame.size == 0 or len(profile.workspace_polygon) < 3:
            self._document_history = ()
            return ()
        height, width = frame.shape[:2]
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 55, 150)
        contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        raw: list[tuple[NormalizedBox, int, int, int]] = []
        for contour in contours:
            perimeter = cv2.arcLength(contour, True)
            if perimeter <= 0:
                continue
            approx = cv2.approxPolyDP(contour, 0.025 * perimeter, True)
            if len(approx) != 4 or not cv2.isContourConvex(approx):
                continue
            x, y, w, h = cv2.boundingRect(approx)
            area_ratio = (w * h) / max(1.0, width * height)
            if not 0.008 <= area_ratio <= 0.35 or min(w, h) < 18:
                continue
            box = (x / width, y / height, (x + w) / width, (y + h) / height)
            if not self._inside_effective_workspace(_box_centre(box), profile):
                continue
            contour_area = abs(float(cv2.contourArea(approx)))
            rectangularity = _clamp(contour_area / max(1.0, w * h))
            area_score = int(round(100 * min(1.0, area_ratio / 0.06)))
            boundary = int(round(100 * min(1.0, perimeter / max(1.0, 2.0 * (w + h)))))
            geometry = int(round(100 * (0.50 * rectangularity + 0.25 * area_score / 100 + 0.25 * boundary / 100)))
            if any(_iou(box, prior[0]) > 0.75 for prior in raw):
                continue
            raw.append((box, geometry, area_score, boundary))
        result: list[DocumentCandidate] = []
        history: list[tuple[NormalizedBox, int]] = []
        for box, geometry, area_score, boundary in sorted(raw, key=lambda item: item[1], reverse=True)[:4]:
            previous_streak = max((streak for old_box, streak in self._document_history if _iou(box, old_box) >= 0.45), default=0)
            streak = previous_streak + 1
            continuity = min(100, int(round(streak / 3.0 * 100)))
            position = 100
            combined = int(round(0.45 * geometry + 0.20 * area_score + 0.15 * boundary + 0.10 * position + 0.10 * continuity))
            result.append(DocumentCandidate(box, combined, area_score, boundary, position, continuity))
            history.append((box, streak))
        self._document_history = tuple(history)
        return tuple(result)

    @staticmethod
    def _material_quality(objects, candidates, profile, camera_available, model_available, model_freshness, geometry_freshness) -> MaterialQuality:
        if not camera_available:
            return MaterialQuality(None, "unavailable", "unavailable", None, (), 0, 0, 0, "unavailable", ("Camera unavailable.",))
        books = [item for item in objects if item.category == "book"]
        best_book = max(books, key=lambda item: item.confidence, default=None)
        book_confidence = int(round(100 * best_book.confidence)) if best_book else None
        book_model_state = "detected" if best_book else ("not_detected" if model_available and model_freshness > 0 else "unavailable")
        book_position = "not_detected" if book_model_state == "not_detected" else "unavailable"
        if best_book:
            book_position = "inside_workspace" if SceneAnalyzer._inside_effective_workspace(_box_centre(best_book.bbox), profile) else "outside_workspace"
        geometry = max((item.geometry_quality for item in candidates), default=None)
        reasons: list[str] = []
        if book_model_state == "unavailable":
            reasons.append("Book model result is unavailable or stale.")
        elif best_book is None:
            reasons.append("Book model: not detected.")
        elif book_position == "outside_workspace":
            reasons.append("Book model detection is outside the effective workspace.")
        if geometry is None:
            reasons.append("No valid paper/document geometry candidate.")
        else:
            reasons.append("Document candidates are geometric estimates, not confirmed books or notebooks.")
        state = "model_detected" if best_book else ("geometry_estimate" if candidates else ("unavailable" if book_model_state == "unavailable" else "not_detected"))
        freshness = max(model_freshness if best_book else 0, geometry_freshness if candidates else 0)
        return MaterialQuality(book_confidence, book_model_state, book_position, geometry, candidates, model_freshness, geometry_freshness, freshness, state, tuple(reasons))

    @staticmethod
    def _device_quality(objects, profile, camera_available, model_available, freshness) -> DeviceQuality:
        if not camera_available:
            return DeviceQuality("unavailable", (), tuple(sorted(SUPPORTED_DEVICES)), UNSUPPORTED_TARGETS)
        if not model_available or freshness <= 0:
            return DeviceQuality("unavailable", (), tuple(sorted(SUPPORTED_DEVICES)), UNSUPPORTED_TARGETS)
        zone = _zone(profile, "device")
        detected: list[DeviceObservation] = []
        for item in objects:
            if item.category not in SUPPORTED_DEVICES:
                continue
            centre = _box_centre(item.bbox)
            in_zone = bool(not zone or zone.bounds[0] <= centre[0] <= zone.bounds[2] and zone.bounds[1] <= centre[1] <= zone.bounds[3])
            detected.append(DeviceObservation(item.category, int(round(100 * item.confidence)), "inside_device_zone" if in_zone else "outside_device_zone", freshness))
        return DeviceQuality("detected" if detected else "not_detected", tuple(detected), tuple(sorted(SUPPORTED_DEVICES)), UNSUPPORTED_TARGETS)

    @staticmethod
    def _inside_effective_workspace(point, profile) -> bool:
        if not _inside(point, profile.workspace_polygon):
            return False
        work_zone = _zone(profile, "work")
        return not work_zone or work_zone.bounds[0] <= point[0] <= work_zone.bounds[2] and work_zone.bounds[1] <= point[1] <= work_zone.bounds[3]

    def _movement(self, key: str, point: object, now: float) -> float:
        if not isinstance(point, tuple) or len(point) != 2:
            return 0.0
        x, y = float(point[0]), float(point[1])
        previous = self._previous_points.get(key)
        self._previous_points[key] = (x, y, float(now))
        if previous is None or now <= previous[2]:
            return 0.0
        return math.hypot(x - previous[0], y - previous[1]) / (now - previous[2])

    @staticmethod
    def _point_near_box(point: tuple[float, float], box: NormalizedBox, margin: float) -> bool:
        return box[0] - margin <= point[0] <= box[2] + margin and box[1] - margin <= point[1] <= box[3] + margin

    @staticmethod
    def _image_quality(frame_bgr: np.ndarray | None, freshness: int = 100) -> ImageQuality:
        if frame_bgr is None or frame_bgr.size == 0:
            return ImageQuality(0.0, 0, 0.0, 0, True, 0)
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        brightness = float(np.mean(gray))
        variance = float(np.var(gray))
        sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        lighting = int(round(max(0.0, 100.0 - abs(brightness - 125.0) / 1.15)))
        sharpness_score = int(round(min(100.0, sharpness / 120.0 * 100.0)))
        return ImageQuality(brightness, lighting, sharpness, sharpness_score, variance < 25.0, freshness)
