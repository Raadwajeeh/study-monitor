"""Configuration for the shared Study Monitor V2 human-tracking engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[3]
OBJECT_MODEL_NAMES = ("efficientdet_lite2.tflite", "efficientdet_lite0.tflite")


def installed_object_model() -> Path:
    """Prefer the more accurate model; older installations only have Lite0."""
    paths = [PROJECT_ROOT / "models" / name for name in OBJECT_MODEL_NAMES]
    return next((path for path in paths if path.exists()), paths[0])


@dataclass(frozen=True)
class HumanTrackingSettings:
    """Engineering defaults; these thresholds are not scientifically validated."""

    absence_confirmation_seconds: float = 3.0
    return_confirmation_seconds: float = 2.0
    max_observation_age_seconds: float = 2.0
    track_expiration_seconds: float = 2.0
    uncertain_tolerance_seconds: float = 1.0
    min_presence_evidence: float = 0.45
    min_iou_for_association: float = 0.12
    max_center_distance: float = 0.30
    processing_width: int = 640
    processing_height: int = 480
    requested_camera_fps: int = 20
    inference_fps: float = 5.0
    face_inference_fps: float = 2.0
    face_detection_enabled: bool = True
    scene_object_detection_enabled: bool = False
    min_pose_confidence: float = 0.45
    min_person_confidence: float = 0.38
    min_face_confidence: float = 0.50
    # Keep following the selected student while somebody else is also visible.
    # Off by default so that diagnostics keep reporting every ambiguity.
    follow_target_among_others: bool = False
    other_person_exclusion_seconds: float = 20.0
    study_indicators_enabled: bool = False
    phone_detection_enabled: bool = True
    phone_blocking_enabled: bool = False
    phone_confirmation_seconds: float = 5.0
    phone_min_confidence: float = 0.34
    book_min_confidence: float = 0.30
    laptop_min_confidence: float = 0.22
    head_away_yaw_degrees: float = 30.0
    head_down_pitch_degrees: float = 0.0
    # Nose offset from the ears, in shoulder widths, when no face is detected.
    head_away_nose_ratio: float = 0.18
    hand_movement_ratio: float = 0.05
    # A student without any visible movement is asked to respond, because a
    # photo in front of the camera looks exactly like that.
    stillness_prompt_enabled: bool = False
    stillness_prompt_seconds: float = 120.0
    stillness_response_seconds: float = 30.0
    motion_pixel_threshold: float = 10.0
    motion_min_fraction: float = 0.01
    mirror_preview: bool = False
    location_filter_enabled: bool = False
    detector_backend: str = "mediapipe_pose_efficientdet"
    pose_model_path: Path = PROJECT_ROOT / "models" / "pose_landmarker_lite.task"
    object_model_path: Path = field(default_factory=installed_object_model)
    face_model_path: Path = PROJECT_ROOT / "models" / "face_landmarker.task"
    # Normalized x1, y1, x2, y2. The whole frame is the safe default until a
    # user intentionally configures a narrower study location.
    study_location: tuple[float, float, float, float] = (0.10, 0.05, 0.90, 0.98)
    camera_indices: tuple[int, ...] = field(default_factory=lambda: tuple(range(5)))

