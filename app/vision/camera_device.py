"""Persistent, per-device camera configuration."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.vision.roi_manager import StudyROI


@dataclass
class CameraDeviceConfig:
    device_key: str
    index: int
    name: str
    role: str = "front"
    enabled: bool = True
    primary: bool = False
    width: int = 1280
    height: int = 720
    fps: int = 20
    mirror_horizontal: bool = False
    calibrated: bool = False
    calibration_status: str = "calibration_required"
    roi: StudyROI = field(default_factory=StudyROI)

    @classmethod
    def for_index(cls, index: int, primary: bool = False) -> "CameraDeviceConfig":
        from app.vision.camera_manager import canonical_camera_key
        return cls(canonical_camera_key(index), index, f"Camera {index}", primary=primary)
