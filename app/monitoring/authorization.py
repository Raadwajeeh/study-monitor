"""Explicit policy-to-session authorization contract for current and later phases."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from app.vision.human_tracking.presence_engine import PresenceDecision, PresenceState


class AuthorizationMode(str, Enum):
    CREDIT = "credit"
    PROVISIONAL = "provisional"
    NON_CREDIT = "non_credit"


@dataclass(frozen=True)
class MonitoringAuthorization:
    timestamp_monotonic: float
    mode: AuthorizationMode
    presence_state: PresenceState
    reason: str
    temporary_track_id: int | None
    camera_available: bool
    # Optional accounting category for time that a policy withholds although
    # the student is present, for example confirmed phone use.
    hold_category: str = ""


class MonitoringPolicy(Protocol):
    """A policy may authorize time; it never increments time itself."""

    def evaluate(self, observation: object) -> MonitoringAuthorization:
        ...


class PresenceAuthorizationPolicy:
    """Current V2 policy: fresh, confirmed human presence and camera health."""

    def evaluate(self, observation: PresenceDecision) -> MonitoringAuthorization:
        mode = (
            AuthorizationMode.CREDIT
            if observation.timer_should_credit
            else AuthorizationMode.PROVISIONAL
            if observation.timer_is_provisional
            else AuthorizationMode.NON_CREDIT
        )
        return MonitoringAuthorization(
            timestamp_monotonic=observation.timestamp_monotonic,
            mode=mode,
            presence_state=observation.state,
            reason=observation.reason,
            temporary_track_id=observation.track_id,
            camera_available=observation.camera_available,
        )
