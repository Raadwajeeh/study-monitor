"""Application configuration, platform paths, and default thresholds."""

from __future__ import annotations

import logging
import os
import platform
import sys
from dataclasses import dataclass
from pathlib import Path


APP_NAME = "Study Monitor"
APP_VERSION = "2.3.0"
DB_SCHEMA_VERSION = 7
KEYRING_SERVICE_NAME = "StudyMonitorV1_SMTP"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = PROJECT_ROOT / "models"
ASSETS_DIR = PROJECT_ROOT / "assets"
SOUNDS_DIR = ASSETS_DIR / "sounds"
ICONS_DIR = ASSETS_DIR / "icons"
FONTS_DIR = ASSETS_DIR / "fonts"
LOCALIZATION_DIR = PROJECT_ROOT / "app" / "localization"
LEGAL_DIR = PROJECT_ROOT / "app" / "legal"


def get_app_data_dir() -> Path:
    """Return a platform-appropriate writable directory for local app data."""
    override = os.environ.get("STUDY_MONITOR_DATA_DIR")
    if override:
        base = Path(override)
    elif platform.system() == "Windows":
        local_app_data = os.environ.get("LOCALAPPDATA")
        base = Path(local_app_data) / "StudyMonitor" if local_app_data else Path.home() / "AppData" / "Local" / "StudyMonitor"
    else:
        xdg_data = os.environ.get("XDG_DATA_HOME")
        base = Path(xdg_data) / "study-monitor" if xdg_data else Path.home() / ".local" / "share" / "study-monitor"
    # Windows keeps this folder private to the account; elsewhere the mode does.
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    return base


def get_database_path() -> Path:
    return get_app_data_dir() / "study_monitor.db"


def get_logs_dir() -> Path:
    logs_dir = get_app_data_dir() / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    return logs_dir


def configure_logging() -> Path:
    """Configure local rotating file and console logging."""
    from logging.handlers import RotatingFileHandler

    log_path = get_logs_dir() / "study_monitor.log"
    root = logging.getLogger()
    if root.handlers:
        return log_path

    root.setLevel(logging.INFO)
    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = RotatingFileHandler(
        log_path, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    if sys.stderr is not None:
        # pythonw.exe has no console.
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(formatter)
        root.addHandler(console_handler)

    return log_path


def clear_logs(folder: Path) -> None:
    """Empty the log in use, which Windows cannot delete, and delete older ones."""
    from logging.handlers import RotatingFileHandler

    current = folder / "study_monitor.log"
    for handler in logging.getLogger().handlers:
        if isinstance(handler, RotatingFileHandler) and Path(handler.baseFilename) == current.absolute():
            handler.acquire()
            try:
                if handler.stream is not None:
                    handler.stream.truncate(0)
            finally:
                handler.release()
            break
    else:
        current.unlink(missing_ok=True)
    for old in folder.glob("study_monitor.log.*"):
        old.unlink(missing_ok=True)


@dataclass
class DetectionThresholds:
    """Configurable initial defaults for detection, smoothing, and timer rules.

    Note: These values are initial engineering defaults for V2 evaluation,
    not scientifically validated thresholds.
    """

    positive_activity_confirmation_seconds: float = 2.0
    study_area_confirmation_seconds: float = 2.0
    absence_confirmation_seconds: float = 5.0
    return_confirmation_seconds: float = 2.0
    max_uncertain_continuation_seconds: float = 30.0
    uncertain_grace_seconds: float = 30.0
    autosave_interval_seconds: float = 15.0
    activity_analytics_interval_seconds: float = 1.0
    activity_stabilization_seconds: float = 3.0
    warning_cooldown_seconds: float = 30.0
    non_study_confirmation_seconds: float = 3.5
    obstruction_confirmation_seconds: float = 3.0
    evidence_expiration_seconds: float = 2.0
    frame_stale_seconds: float = 2.0
    positive_evidence_coverage: float = 0.70
    detection_loss_tolerance_seconds: float = 0.75

    person_min_confidence: float = 0.38
    face_min_confidence: float = 0.50
    body_min_confidence: float = 0.45
    hand_min_confidence: float = 0.45
    object_min_confidence: float = 0.38
    phone_min_confidence: float = 0.34
    book_min_confidence: float = 0.30
    notebook_min_geometry_confidence: float = 0.58
    paper_min_geometry_confidence: float = 0.58
    pen_min_confidence: float = 0.45
    laptop_min_confidence: float = 0.22
    tablet_min_confidence: float = 0.45
    material_temporal_confirmation_seconds: float = 1.25
    phone_interaction_confirmation_seconds: float = 5.0
    phone_detection_enabled: bool = True
    phone_blocking_enabled: bool = True
    presence_prompt_enabled: bool = True
    stillness_prompt_seconds: float = 120.0
    stillness_response_seconds: float = 30.0
    presence_prompt_trigger_seconds: float = 3.0
    presence_prompt_timeout_seconds: float = 10.0
    unusual_behavior_notification_enabled: bool = True

    low_light_brightness_threshold: float = 35.0
    overexposed_brightness_threshold: float = 232.0
    obstruction_std_threshold: float = 10.0
    hand_movement_threshold: float = 0.008
    writing_movement_threshold: float = 0.006
    page_turn_movement_threshold: float = 0.035
    temporal_window_seconds: float = 5.0

    # Study sensitivity is separate from camera performance profiles.
    study_sensitivity_profile: str = "balanced"  # flexible, balanced, strict
    flexible_score_threshold: float = 50.0
    balanced_score_threshold: float = 65.0
    strict_score_threshold: float = 80.0
    custom_score_threshold: float | None = None
    score_weight_student_present: float = 25.0
    score_weight_study_position: float = 15.0
    score_weight_hand_near_area: float = 10.0
    score_weight_head_toward_area: float = 20.0
    score_weight_writing_movement: float = 30.0
    score_weight_study_material: float = 15.0
    score_weight_pen_or_pencil: float = 5.0
    score_weight_page_turning: float = 25.0
    score_weight_material_interaction: float = 20.0

    # Automatic study-area and geometric document estimation.  These are
    # heuristic evidence thresholds, never model confidence values.
    automatic_calibration: bool = True
    automatic_roi_stability_seconds: float = 1.5
    document_min_area_ratio: float = 0.015
    document_max_area_ratio: float = 0.65
    document_min_rectangularity: float = 0.68

    inference_fps: float = 4.0
    preview_fps: float = 20.0
    performance_profile: str = "balanced"  # economy, balanced, high_accuracy


# What a parent chooses with one switch instead of separate numbers. "balanced"
# equals the defaults above. The object confidences come from a comparison on
# 809 COCO images; models/README.md lists the measured results.
DETECTION_SENSITIVITY: dict[str, dict[str, float]] = {
    "low": {
        "phone_min_confidence": 0.46,
        "book_min_confidence": 0.40,
        "laptop_min_confidence": 0.34,
        "phone_interaction_confirmation_seconds": 8.0,
        "absence_confirmation_seconds": 8.0,
    },
    "balanced": {
        "phone_min_confidence": 0.34,
        "book_min_confidence": 0.30,
        "laptop_min_confidence": 0.22,
        "phone_interaction_confirmation_seconds": 5.0,
        "absence_confirmation_seconds": 5.0,
    },
    "high": {
        "phone_min_confidence": 0.28,
        "book_min_confidence": 0.24,
        "laptop_min_confidence": 0.16,
        "phone_interaction_confirmation_seconds": 3.0,
        "absence_confirmation_seconds": 3.0,
    },
}
CUSTOM_SENSITIVITY = "custom"

# Defaults up to version 2.1. A stored copy of them was never a choice.
_FORMER_SENSITIVITY_DEFAULTS = {
    "phone_min_confidence": 0.34,
    "book_min_confidence": 0.25,
    "laptop_min_confidence": 0.30,
    "phone_interaction_confirmation_seconds": 5.0,
    "absence_confirmation_seconds": 3.0,
}


def matching_sensitivity(values: dict[str, float]) -> str:
    """Name of the preset these values equal, or ``custom``."""
    for name, preset in DETECTION_SENSITIVITY.items():
        if all(abs(float(values[key]) - value) < 1e-6 for key, value in preset.items()):
            return name
    return CUSTOM_SENSITIVITY


def upgrade_stored_thresholds(stored: dict[str, object] | None) -> dict[str, object]:
    """Return stored thresholds with untouched former defaults replaced.

    Once a parent saves the settings of this version, ``sensitivity`` is stored
    with them and the numbers are left alone.
    """
    values = dict(stored or {})
    if "sensitivity" in values:
        return values
    known = {key: values.get(key) for key in _FORMER_SENSITIVITY_DEFAULTS}
    if all(value is None or abs(float(value) - _FORMER_SENSITIVITY_DEFAULTS[key]) < 1e-6 for key, value in known.items()):
        values.update(DETECTION_SENSITIVITY["balanced"])
    return values


SUPPORTED_LANGUAGES = {
    "en": "English",
    "ar": "العربية",
    "nl": "Nederlands",
}

RTL_LANGUAGES = {"ar"}

AVATAR_CHOICES = [
    "book",
    "graduation",
    "desk",
    "star",
    "leaf",
    "rocket",
]

DEFAULT_WEEKLY_MINUTES = {
    0: 120,  # Monday
    1: 90,   # Tuesday
    2: 120,  # Wednesday
    3: 90,   # Thursday
    4: 60,   # Friday
    5: 120,  # Saturday
    6: 0,    # Sunday (Rest Day)
}
