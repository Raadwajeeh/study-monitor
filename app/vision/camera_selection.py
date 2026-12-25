"""One place that decides which camera a study session uses.

The choice is stored twice for backward compatibility: as ``camera_index`` and
as the first entry of ``camera_configuration["indexes"]``. Both are always
written together so that the student and parent settings cannot disagree.
"""

from __future__ import annotations

from typing import Any

from app.vision.calibration.profile import CalibrationProfile
from app.vision.camera_device import CameraDeviceConfig
from app.vision.camera_manager import canonical_camera_key

DEFAULT_RESOLUTION = (1280, 720)
DEFAULT_ROI = [[0.08, 0.52], [0.92, 0.52], [0.96, 0.96], [0.04, 0.96]]
UNUSABLE_PROFILE_STATES = frozenset({"not_calibrated", "in_progress", "workspace_changed"})


def _configuration(settings_repo) -> dict[str, Any]:
    stored = settings_repo.get("camera_configuration", {})
    return dict(stored) if isinstance(stored, dict) else {}


def selected_camera_index(settings_repo) -> int:
    indexes = _configuration(settings_repo).get("indexes")
    try:
        return int(indexes[0]) if indexes else int(settings_repo.get("camera_index", 0) or 0)
    except (TypeError, ValueError, IndexError, KeyError):
        return 0


def select_camera(settings_repo, index: int) -> None:
    """Make ``index`` the session camera; other stored settings are kept."""
    index = max(0, int(index))
    configuration = _configuration(settings_repo)
    previous = [int(item) for item in configuration.get("indexes", []) if str(item).lstrip("-").isdigit()]
    configuration["indexes"] = [index] + [item for item in previous if item != index]
    configuration["calibrated"] = calibration_profile(configuration, index) is not None
    settings_repo.set("camera_configuration", configuration)
    settings_repo.set("camera_index", index)


def configured_resolution(configuration: dict[str, Any]) -> tuple[int, int]:
    try:
        width, height = (int(item) for item in str(configuration.get("resolution", "")).split("x", 1))
        return (width, height) if width > 0 and height > 0 else DEFAULT_RESOLUTION
    except ValueError:
        return DEFAULT_RESOLUTION


def calibration_profile(configuration: dict[str, Any], index: int) -> CalibrationProfile | None:
    """Return the saved calibration only when it still fits camera and resolution."""
    profiles = configuration.get("calibration_profiles")
    key = canonical_camera_key(index)
    if not isinstance(profiles, dict) or key not in profiles:
        return None
    profile = CalibrationProfile.from_dict(profiles[key])
    if profile.status in UNUSABLE_PROFILE_STATES:
        return None
    return None if profile.requires_recalibration(key, configured_resolution(configuration)) else profile


def study_region(settings_repo) -> tuple[float, float, float, float] | None:
    """Region in which the student must sit, or ``None`` when nothing applies."""
    configuration = _configuration(settings_repo)
    if not configuration.get("study_region_enabled", True):
        return None
    profile = calibration_profile(configuration, selected_camera_index(settings_repo))
    return profile.student_region if profile is not None else None


def session_camera(settings_repo) -> CameraDeviceConfig:
    configuration = _configuration(settings_repo)
    index = selected_camera_index(settings_repo)
    key = canonical_camera_key(index)
    width, height = configured_resolution(configuration)
    mirror = configuration.get("mirror_horizontal", False)
    if isinstance(mirror, dict):
        mirror = mirror.get(key, mirror.get(str(index), False))
    return CameraDeviceConfig(
        device_key=key, index=index, name=f"Camera {index}", primary=True, width=width, height=height,
        mirror_horizontal=bool(mirror), calibrated=calibration_profile(configuration, index) is not None,
    )
