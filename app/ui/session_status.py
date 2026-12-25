"""Plain-language session messages, separate from the widgets that show them."""

from __future__ import annotations

from dataclasses import dataclass

from app.monitoring.session_controller import SessionState
from app.vision.human_tracking.presence_engine import PresenceState
from app.vision.human_tracking.vision_worker import WorkerSnapshot

TONE_GOOD = "good"
TONE_NEUTRAL = "neutral"
TONE_WARNING = "warning"
TONE_PROBLEM = "problem"


@dataclass(frozen=True)
class SessionMessage:
    """Translation keys ``session.msg.<key>`` and ``session.msg.<key>_hint``."""

    key: str
    tone: str

    @property
    def title_key(self) -> str:
        return f"session.msg.{self.key}"

    @property
    def hint_key(self) -> str:
        return f"session.msg.{self.key}_hint"


# Worker states that a snapshot cannot express, in order of importance.
CAMERA_STATUS_MESSAGES = {
    "model_error": SessionMessage("models_missing", TONE_PROBLEM),
    "camera_open_failed": SessionMessage("camera_unavailable", TONE_PROBLEM),
    "camera_read_failed": SessionMessage("camera_lost", TONE_PROBLEM),
    "reconnecting_camera": SessionMessage("camera_lost", TONE_PROBLEM),
    "opening_camera": SessionMessage("starting", TONE_NEUTRAL),
}


def describe_session(snapshot: WorkerSnapshot | None, *, camera_status: str = "", models_ok: bool = True) -> SessionMessage:
    """Choose the one message that explains what the timer is doing now."""
    if not models_ok:
        return CAMERA_STATUS_MESSAGES["model_error"]
    if snapshot is not None:
        if snapshot.session.state == SessionState.COMPLETED:
            return SessionMessage("completed", TONE_GOOD)
        if snapshot.session.state == SessionState.MANUAL_PAUSE:
            return SessionMessage("paused", TONE_NEUTRAL)
    if camera_status in CAMERA_STATUS_MESSAGES:
        return CAMERA_STATUS_MESSAGES[camera_status]
    if snapshot is None or snapshot.detection is None:
        return SessionMessage("starting", TONE_NEUTRAL)

    presence = snapshot.presence
    reason = snapshot.session.decision_reason
    if reason == "phone_use_confirmed":
        return SessionMessage("phone", TONE_WARNING)
    if reason == "unconfirmed_presence_confirmed" or snapshot.prompt_seconds_left is not None:
        return SessionMessage("respond", TONE_WARNING)
    if presence.state == PresenceState.PRESENT:
        return SessionMessage("studying", TONE_GOOD)
    if presence.state == PresenceState.CAMERA_INTERRUPTED:
        return SessionMessage("camera_slow", TONE_WARNING)
    if presence.state == PresenceState.RETURN_PENDING:
        return SessionMessage("confirming", TONE_NEUTRAL)
    if presence.multiple_people_ambiguous:
        return SessionMessage("several_people", TONE_WARNING)
    if presence.state in (PresenceState.ABSENCE_PENDING, PresenceState.PRESENCE_UNCERTAIN):
        return SessionMessage("not_seen", TONE_WARNING)
    if presence.state == PresenceState.ABSENT:
        return SessionMessage("away", TONE_WARNING)
    return SessionMessage("sit_down", TONE_NEUTRAL)
