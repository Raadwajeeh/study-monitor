"""Truthful short-lived scene observations with explicit freshness states."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class ObservationState(str, Enum):
    CURRENT = "current"
    TEMPORARILY_OCCLUDED = "temporarily_occluded"
    EXPIRED = "expired"
    NOT_DETECTED = "not_detected"
    UNAVAILABLE = "unavailable"
    CAMERA_UNAVAILABLE = "camera_unavailable"


@dataclass(frozen=True)
class TemporalObservation:
    key: str
    state: ObservationState
    confidence: float
    last_observed_at: float | None
    age_seconds: float | None
    current: bool
    payload: object = None


class TemporalObservationStore:
    """Retains identity briefly, but never labels historical evidence as current."""

    def __init__(self, grace_seconds: float = 1.5, stale_seconds: float = 3.0) -> None:
        if grace_seconds < 0 or stale_seconds <= grace_seconds:
            raise ValueError("stale_seconds must be greater than grace_seconds >= 0")
        self.grace_seconds = float(grace_seconds)
        self.stale_seconds = float(stale_seconds)
        self._observations: dict[str, tuple[float, float, object]] = {}

    def update(self, key: str, now: float, detected: bool, confidence: float = 0.0, payload: object = None, *, available: bool = True, camera_available: bool = True) -> TemporalObservation:
        if not camera_available:
            return self._historical(key, now, ObservationState.CAMERA_UNAVAILABLE)
        if not available:
            return self._historical(key, now, ObservationState.UNAVAILABLE)
        if detected:
            confidence = max(0.0, min(1.0, float(confidence)))
            self._observations[key] = (float(now), confidence, payload)
            return TemporalObservation(key, ObservationState.CURRENT, confidence, float(now), 0.0, True, payload)
        return self._historical(key, now, ObservationState.NOT_DETECTED)

    def _historical(self, key: str, now: float, empty_state: ObservationState) -> TemporalObservation:
        previous = self._observations.get(key)
        if previous is None:
            return TemporalObservation(key, empty_state, 0.0, None, None, False)
        timestamp, confidence, payload = previous
        age = max(0.0, float(now) - timestamp)
        if age <= self.grace_seconds:
            decayed = confidence * max(0.0, 1.0 - age / max(self.grace_seconds, 1e-9) * 0.5)
            return TemporalObservation(key, ObservationState.TEMPORARILY_OCCLUDED, decayed, timestamp, age, False, payload)
        if age <= self.stale_seconds:
            return TemporalObservation(key, ObservationState.EXPIRED, 0.0, timestamp, age, False, payload)
        self._observations.pop(key, None)
        return TemporalObservation(key, empty_state, 0.0, timestamp, age, False)

    def reset(self) -> None:
        self._observations.clear()
