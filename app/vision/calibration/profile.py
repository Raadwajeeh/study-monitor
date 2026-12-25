"""Versioned, resolution-independent calibration configuration."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from app.vision.human_tracking.detector_interface import NormalizedBox


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _box(value: object, fallback: NormalizedBox) -> NormalizedBox:
    try:
        points = tuple(float(item) for item in value)  # type: ignore[arg-type]
        if len(points) != 4:
            raise ValueError
        x1, y1, x2, y2 = points
        x1, x2 = sorted((_clamp(x1), _clamp(x2)))
        y1, y2 = sorted((_clamp(y1), _clamp(y2)))
        if x2 - x1 < 0.02 or y2 - y1 < 0.02:
            raise ValueError
        return x1, y1, x2, y2
    except (TypeError, ValueError):
        return fallback


def _polygon(value: object, fallback: tuple[tuple[float, float], ...]) -> tuple[tuple[float, float], ...]:
    try:
        result = tuple((_clamp(float(point[0])), _clamp(float(point[1]))) for point in value)  # type: ignore[arg-type,index]
        return result if len(result) >= 3 else fallback
    except (TypeError, ValueError, IndexError):
        return fallback


@dataclass(frozen=True)
class VisualZone:
    """One independently configurable normalized scene zone."""

    name: str
    bounds: NormalizedBox
    enabled: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "bounds": list(self.bounds), "enabled": self.enabled}

    @classmethod
    def from_dict(cls, name: str, data: object, fallback: NormalizedBox) -> "VisualZone":
        payload = data if isinstance(data, dict) else {}
        return cls(name, _box(payload.get("bounds"), fallback), bool(payload.get("enabled", True)))


@dataclass(frozen=True)
class CalibrationProfile:
    """Saved camera framing profile; contains no frames or biometric identity."""

    camera_identifier: str
    camera_index: int
    resolution: tuple[int, int]
    student_region: NormalizedBox
    workspace_polygon: tuple[tuple[float, float], ...]
    zones: dict[str, VisualZone]
    overall_quality: int = 0
    dimension_scores: dict[str, int] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()
    calibrated_at: str = ""
    status: str = "not_calibrated"
    version: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "camera_identifier": self.camera_identifier,
            "camera_index": self.camera_index,
            "resolution": list(self.resolution),
            "student_region": list(self.student_region),
            "workspace_polygon": [list(point) for point in self.workspace_polygon],
            "zones": {name: zone.to_dict() for name, zone in self.zones.items()},
            "overall_quality": self.overall_quality,
            "dimension_scores": dict(self.dimension_scores),
            "warnings": list(self.warnings),
            "calibrated_at": self.calibrated_at,
            "status": self.status,
        }

    @classmethod
    def from_dict(cls, data: object) -> "CalibrationProfile":
        payload = data if isinstance(data, dict) else {}
        camera_index = int(payload.get("camera_index", 0) or 0)
        camera_identifier = str(payload.get("camera_identifier", f"opencv:unknown:{camera_index}"))
        raw_resolution = payload.get("resolution", (1280, 720))
        try:
            width, height = (max(320, int(raw_resolution[0])), max(240, int(raw_resolution[1])))  # type: ignore[index]
        except (TypeError, ValueError, IndexError):
            width, height = 1280, 720
        fallback = default_profile(camera_identifier, camera_index, (width, height))
        raw_zones = payload.get("zones", {}) if isinstance(payload.get("zones", {}), dict) else {}
        zones = {
            name: VisualZone.from_dict(name, raw_zones.get(name), zone.bounds)
            for name, zone in fallback.zones.items()
        }
        raw_scores = payload.get("dimension_scores", {})
        scores = {str(key): max(0, min(100, int(value))) for key, value in raw_scores.items()} if isinstance(raw_scores, dict) else {}
        return cls(
            camera_identifier=camera_identifier,
            camera_index=camera_index,
            resolution=(width, height),
            student_region=_box(payload.get("student_region"), fallback.student_region),
            workspace_polygon=_polygon(payload.get("workspace_polygon"), fallback.workspace_polygon),
            zones=zones,
            overall_quality=max(0, min(100, int(payload.get("overall_quality", 0) or 0))),
            dimension_scores=scores,
            warnings=tuple(str(item) for item in payload.get("warnings", ()) if str(item)),
            calibrated_at=str(payload.get("calibrated_at", "")),
            status=str(payload.get("status", "not_calibrated")),
            version=max(1, int(payload.get("version", 1) or 1)),
        )

    def requires_recalibration(self, camera_identifier: str, resolution: tuple[int, int]) -> bool:
        if camera_identifier != self.camera_identifier:
            return True
        old_area = max(1, self.resolution[0] * self.resolution[1])
        new_area = max(1, int(resolution[0]) * int(resolution[1]))
        aspect_delta = abs((resolution[0] / max(1, resolution[1])) - (self.resolution[0] / max(1, self.resolution[1])))
        return abs(new_area / old_area - 1.0) > 0.35 or aspect_delta > 0.08

    def completed(self, overall: int, scores: dict[str, int], warnings: tuple[str, ...], status: str) -> "CalibrationProfile":
        return CalibrationProfile(
            self.camera_identifier, self.camera_index, self.resolution, self.student_region,
            self.workspace_polygon, dict(self.zones), overall, dict(scores), warnings,
            datetime.now(timezone.utc).isoformat(timespec="seconds"), status, self.version,
        )


def default_profile(camera_identifier: str, camera_index: int, resolution: tuple[int, int] = (1280, 720)) -> CalibrationProfile:
    student = (0.08, 0.04, 0.92, 0.98)
    workspace = ((0.04, 0.52), (0.96, 0.52), (0.96, 0.97), (0.04, 0.97))
    zones = {
        "face": VisualZone("face", (0.18, 0.03, 0.82, 0.45)),
        "body": VisualZone("body", (0.08, 0.18, 0.92, 0.82)),
        "work": VisualZone("work", (0.04, 0.48, 0.96, 0.98)),
        "device": VisualZone("device", (0.03, 0.35, 0.97, 0.98)),
    }
    return CalibrationProfile(camera_identifier, int(camera_index), resolution, student, workspace, zones)
