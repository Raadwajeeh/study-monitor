"""Resource-aware camera performance profiles."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PerformanceProfile:
    name: str
    width: int
    height: int
    preview_fps: int
    inference_fps: float


PROFILES = {
    "economy": PerformanceProfile("economy", 640, 480, 15, 2.0),
    "balanced": PerformanceProfile("balanced", 1280, 720, 20, 4.0),
    "high_accuracy": PerformanceProfile("high_accuracy", 1920, 1080, 24, 7.0),
}


def get_performance_profile(name: str, active_camera_count: int = 1) -> PerformanceProfile:
    profile = PROFILES.get(name, PROFILES["balanced"])
    if active_camera_count <= 1:
        return profile
    factor = max(0.35, 1.0 / active_camera_count)
    return PerformanceProfile(profile.name, profile.width, profile.height, profile.preview_fps, max(1.0, profile.inference_fps * factor))
