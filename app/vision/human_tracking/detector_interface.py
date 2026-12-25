"""Backend-neutral human detector contract."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TypeAlias

import numpy as np


NormalizedBox: TypeAlias = tuple[float, float, float, float]
NormalizedPoint: TypeAlias = tuple[float, float]


@dataclass(frozen=True)
class SceneObjectDetection:
    """One COCO object observation from the local model."""

    category: str
    bbox: NormalizedBox
    confidence: float
    source: str = "efficientdet_coco"


@dataclass(frozen=True)
class HumanDetection:
    """Non-identifying evidence for one visible human candidate."""

    bbox: NormalizedBox
    confidence: float
    pose_confidence: float = 0.0
    person_confidence: float = 0.0
    landmarks: tuple[NormalizedPoint, ...] = ()
    indexed_landmarks: tuple[tuple[int, float, float, float], ...] = ()
    # Calibration-only pose visibility.  This deliberately remains separate
    # from ``indexed_landmarks`` and ``confidence`` so camera-quality metrics
    # cannot change the presence pipeline's established evidence values.
    pose_landmark_visibility: tuple[tuple[int, float, float, float], ...] = ()
    face_evidence: bool = False
    face_landmarks: tuple[NormalizedPoint, ...] = ()
    face_bbox: NormalizedBox | None = None
    face_confidence: float = 0.0
    # Face Landmarker does not expose a per-result detection confidence.  Keep
    # that fact explicit instead of treating landmark.presence as confidence.
    face_model_confidence: float | None = None
    face_evidence_quality: float = 0.0
    face_visible_fraction: float = 0.0
    face_source: str = "none"
    head_yaw_deg: float | None = None
    head_pitch_deg: float | None = None
    head_roll_deg: float | None = None
    upper_body_evidence: bool = False
    source: str = "unknown"


@dataclass(frozen=True)
class DetectorFrameResult:
    timestamp_monotonic: float
    detections: tuple[HumanDetection, ...] = ()
    scene_objects: tuple[SceneObjectDetection, ...] = ()
    backend_name: str = "unknown"
    inference_latency_ms: float = 0.0
    processing_resolution: tuple[int, int] = (0, 0)
    pose_detected: bool = False
    person_detected: bool = False
    face_detected: bool = False
    pose_status: str = "skipped"
    person_status: str = "skipped"
    face_status: str = "disabled"
    pose_inference_latency_ms: float = 0.0
    person_inference_latency_ms: float = 0.0
    face_inference_latency_ms: float = 0.0
    face_observation_timestamp: float | None = None
    pose_inference_ran: bool = False
    person_inference_ran: bool = False
    face_inference_ran: bool = False
    error: str = ""
    debug: dict[str, object] = field(default_factory=dict)


class HumanDetectorBackend(ABC):
    """Replaceable local detector interface used by the presence pipeline."""

    backend_name = "abstract"
    loaded = False
    error_message = ""

    @abstractmethod
    def detect(self, frame_rgb: np.ndarray, timestamp_monotonic: float) -> DetectorFrameResult:
        """Return only observations produced from this frame and timestamp."""

    @abstractmethod
    def close(self) -> None:
        """Release local inference resources."""

