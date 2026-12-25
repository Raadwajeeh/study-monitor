"""Freshness-aware human presence state machine."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .presence_tracker import TrackingResult
from .settings import HumanTrackingSettings


class PresenceState(str, Enum):
    WAITING = "WAITING"
    PRESENT = "PRESENT"
    PRESENCE_UNCERTAIN = "PRESENCE_UNCERTAIN"
    ABSENCE_PENDING = "ABSENCE_PENDING"
    ABSENT = "ABSENT"
    RETURN_PENDING = "RETURN_PENDING"
    CAMERA_INTERRUPTED = "CAMERA_INTERRUPTED"


@dataclass(frozen=True)
class PresenceFrame:
    timestamp_monotonic: float
    camera_available: bool
    frame_fresh: bool
    tracking: TrackingResult | None
    camera_reason: str = ""


@dataclass(frozen=True)
class PresenceDecision:
    timestamp_monotonic: float
    state: PresenceState
    timer_should_credit: bool
    timer_is_provisional: bool
    reason: str
    observation_age_seconds: float | None
    track_id: int | None
    track_age_seconds: float
    track_missing_seconds: float
    tracking_continuity: float
    evidence_quality: float
    face_evidence: bool
    upper_body_evidence: bool
    person_detected: bool
    multiple_people_ambiguous: bool
    absence_confirmation_progress: float
    return_confirmation_progress: float
    absence_started_monotonic: float | None
    camera_available: bool


class PresenceEngine:
    """Determine physical presence only; never infer attention or activity."""

    def __init__(self, settings: HumanTrackingSettings | None = None) -> None:
        self.settings = settings or HumanTrackingSettings()
        self.reset()

    def reset(self) -> None:
        self.state = PresenceState.WAITING
        self._ever_present = False
        self._absence_started: float | None = None
        self._return_started: float | None = None
        self._uncertain_started: float | None = None
        self._last_frame: PresenceFrame | None = None

    def update(self, frame: PresenceFrame | None, now: float) -> PresenceDecision:
        if frame is not None:
            self._last_frame = frame
        active = self._last_frame
        observation_age = None if active is None else max(0.0, now - active.timestamp_monotonic)
        camera_available = bool(active and active.camera_available)
        observation_fresh = bool(
            active
            and active.frame_fresh
            and observation_age is not None
            and observation_age <= self.settings.max_observation_age_seconds
        )
        if not camera_available or not observation_fresh:
            self._discard_pending_windows()
            self.state = PresenceState.CAMERA_INTERRUPTED if active is not None else PresenceState.WAITING
            reason = active.camera_reason if active and active.camera_reason else (
                "camera_observation_stale" if camera_available else "camera_unavailable"
            )
            return self._decision(now, observation_age, reason)

        tracking = active.tracking
        track = tracking.selected_track if tracking else None
        ambiguous = bool(tracking and tracking.ambiguous)
        reliable = bool(
            track
            and track.missing_seconds <= 1e-9
            and track.associated_with_study_location
            and track.evidence_quality >= self.settings.min_presence_evidence
        )
        if ambiguous:
            self._return_started = None
            if self._ever_present:
                self._uncertain_started = self._uncertain_started if self._uncertain_started is not None else now
                uncertain_duration = now - self._uncertain_started
                if uncertain_duration <= self.settings.uncertain_tolerance_seconds:
                    self.state = PresenceState.PRESENCE_UNCERTAIN
                    return self._decision(now, observation_age, "multiple_people_ambiguous")
                self._absence_started = self._absence_started if self._absence_started is not None else self._uncertain_started
                if self._progress(self._absence_started, self.settings.absence_confirmation_seconds, now) >= 1.0:
                    self.state = PresenceState.ABSENT
                    return self._decision(now, observation_age, "prolonged_ambiguity_treated_as_absence")
                self.state = PresenceState.ABSENCE_PENDING
                return self._decision(now, observation_age, "prolonged_ambiguity_confirming_absence")
            else:
                self.state = PresenceState.WAITING
            return self._decision(now, observation_age, "multiple_people_ambiguous")

        if reliable:
            if self.state == PresenceState.PRESENCE_UNCERTAIN and self._uncertain_started is not None:
                self._uncertain_started = None
                self.state = PresenceState.PRESENT
                return self._decision(now, observation_age, "brief_ambiguity_resolved")
            self._uncertain_started = None
            if self.state in (PresenceState.PRESENT, PresenceState.ABSENCE_PENDING) and self._absence_started is not None:
                # A recovery before confirmation preserves the provisional interval.
                self._absence_started = None
                self._return_started = None
                self.state = PresenceState.PRESENT
                return self._decision(now, observation_age, "brief_detection_loss_recovered")
            if self.state == PresenceState.PRESENT:
                return self._decision(now, observation_age, "fresh_tracked_presence")
            self._absence_started = None
            self._return_started = self._return_started if self._return_started is not None else now
            progress = self._progress(self._return_started, self.settings.return_confirmation_seconds, now)
            if progress >= 1.0:
                self.state = PresenceState.PRESENT
                self._ever_present = True
                self._return_started = None
                return self._decision(now, observation_age, "return_confirmed")
            self.state = PresenceState.RETURN_PENDING
            return self._decision(now, observation_age, "confirming_fresh_presence")

        self._return_started = None
        if not self._ever_present:
            self.state = PresenceState.WAITING
            return self._decision(now, observation_age, "no_person_at_study_location")
        self._absence_started = self._absence_started if self._absence_started is not None else now
        progress = self._progress(self._absence_started, self.settings.absence_confirmation_seconds, now)
        if progress >= 1.0:
            self.state = PresenceState.ABSENT
            return self._decision(now, observation_age, "absence_confirmed_from_first_missing_observation")
        self.state = PresenceState.ABSENCE_PENDING
        return self._decision(now, observation_age, "confirming_absence")

    def _discard_pending_windows(self) -> None:
        self._return_started = None
        self._uncertain_started = None
        self._absence_started = None

    @staticmethod
    def _progress(started: float | None, required: float, now: float) -> float:
        if started is None:
            return 0.0
        if required <= 0:
            return 1.0
        elapsed = max(0.0, now - started)
        if elapsed + 1e-9 >= required:
            return 1.0
        return min(1.0, elapsed / required)

    def _decision(self, now: float, observation_age: float | None, reason: str) -> PresenceDecision:
        active = self._last_frame
        tracking = active.tracking if active else None
        track = tracking.selected_track if tracking else None
        provisional = self.state in (PresenceState.ABSENCE_PENDING, PresenceState.PRESENCE_UNCERTAIN)
        return PresenceDecision(
            timestamp_monotonic=now,
            state=self.state,
            timer_should_credit=self.state == PresenceState.PRESENT,
            timer_is_provisional=provisional,
            reason=reason,
            observation_age_seconds=observation_age,
            track_id=track.track_id if track else None,
            track_age_seconds=track.age_seconds if track else 0.0,
            track_missing_seconds=track.missing_seconds if track else 0.0,
            tracking_continuity=track.continuity if track else 0.0,
            evidence_quality=track.evidence_quality if track else 0.0,
            face_evidence=bool(track and track.face_evidence),
            upper_body_evidence=bool(track and track.upper_body_evidence),
            person_detected=bool(track and track.missing_seconds <= 1e-9),
            multiple_people_ambiguous=bool(tracking and tracking.ambiguous),
            absence_confirmation_progress=self._progress(
                self._absence_started, self.settings.absence_confirmation_seconds, now
            ),
            return_confirmation_progress=self._progress(
                self._return_started, self.settings.return_confirmation_seconds, now
            ),
            absence_started_monotonic=self._absence_started,
            camera_available=bool(active and active.camera_available),
        )

