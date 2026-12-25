"""Authoritative Study Monitor V2 local human-presence engine."""

from .presence_engine import PresenceDecision, PresenceEngine, PresenceState
from .settings import HumanTrackingSettings

__all__ = [
    "PresenceDecision",
    "PresenceEngine",
    "PresenceState",
    "HumanTrackingSettings",
]
