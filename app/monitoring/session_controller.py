"""Single authoritative monotonic session controller for Study Monitor V2."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from enum import Enum
import time
from typing import Callable

from app.vision.human_tracking.presence_engine import PresenceDecision, PresenceState
from .authorization import AuthorizationMode, MonitoringAuthorization, PresenceAuthorizationPolicy


class SessionState(str, Enum):
    IDLE = "IDLE"
    WAITING_FOR_PRESENCE = "WAITING_FOR_PRESENCE"
    ACTIVE = "ACTIVE"
    AUTOMATIC_PAUSE = "AUTOMATIC_PAUSE"
    MANUAL_PAUSE = "MANUAL_PAUSE"
    COMPLETED = "COMPLETED"
    STOPPED = "STOPPED"


class AccountingCategory(str, Enum):
    CREDITED = "credited"
    PROVISIONAL = "provisional"
    WAITING_INITIAL_PRESENCE = "waiting_for_initial_presence"
    CONFIRMED_ABSENCE = "confirmed_absence"
    RETURN_CONFIRMATION = "return_confirmation"
    MANUAL_PAUSE = "manual_pause"
    CAMERA_INTERRUPTION = "camera_interruption"
    STALE_OBSERVATION = "stale_observation"
    UNRESOLVED_TRACKING_UNCERTAINTY = "unresolved_tracking_uncertainty"
    PHONE_USE = "phone_use"
    UNCONFIRMED_PRESENCE = "unconfirmed_presence"
    OTHER = "other"


NON_CREDIT_CATEGORIES = tuple(
    category
    for category in AccountingCategory
    if category not in (AccountingCategory.CREDITED, AccountingCategory.PROVISIONAL)
)


@dataclass
class SessionInterval:
    start_monotonic: float
    end_monotonic: float
    start_timestamp: str
    end_timestamp: str
    duration_seconds: float
    accounting_category: AccountingCategory
    presence_state: str
    decision_reason: str
    temporary_track_id: int | None = None
    # Estimated activity of credited time; empty when nothing was estimated.
    activity: str = ""


@dataclass(frozen=True)
class SessionSnapshot:
    state: SessionState
    elapsed_seconds: float
    credited_seconds: float
    provisional_seconds: float
    non_credited_seconds: float
    non_credited_categories: dict[str, float]
    goal_seconds: float
    previously_credited_seconds: float
    goal_credited_seconds: float
    remaining_seconds: float
    progress_percent: float
    interruption_count: int
    completion_count: int
    decision_reason: str
    presence_state: str
    running: bool


class SessionController:
    """Own lifecycle, authorization, goals, and non-overlapping time accounting.

    The GUI may issue lifecycle commands and render snapshots, but only this
    controller advances credited duration. Camera/presence policy communicates
    through :meth:`update_presence`.
    """

    def __init__(
        self,
        goal_seconds: float = 0.0,
        *,
        previously_credited_seconds: float = 0.0,
        monotonic_clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], datetime] | None = None,
        max_presence_age_seconds: float = 2.0,
    ) -> None:
        self._clock = monotonic_clock
        self._wall_clock = wall_clock or (lambda: datetime.now(timezone.utc))
        self.max_presence_age_seconds = max(0.0, float(max_presence_age_seconds))
        self.goal_seconds = max(0.0, float(goal_seconds))
        self.previously_credited_seconds = max(0.0, float(previously_credited_seconds))
        self._reset_internal()

    def _reset_internal(self) -> None:
        self.state = SessionState.IDLE
        self._last_tick: float | None = None
        self._anchor_monotonic: float | None = None
        self._anchor_wall: datetime | None = None
        self._category = AccountingCategory.OTHER
        self._presence_state = PresenceState.WAITING.value
        self._reason = "session_idle"
        self._track_id: int | None = None
        self._latest_decision: PresenceDecision | None = None
        self._intervals: list[SessionInterval] = []
        self._has_confirmed_presence = False
        self._interruption_count = 0
        self._completion_count = 0
        self._presence_policy = PresenceAuthorizationPolicy()
        self._activity = ""

    @property
    def intervals(self) -> tuple[SessionInterval, ...]:
        return tuple(replace(interval) for interval in self._intervals)

    def set_goal(self, goal_seconds: float, *, now: float | None = None) -> SessionSnapshot:
        current = self._now(now)
        self._advance(current)
        self.goal_seconds = max(0.0, float(goal_seconds))
        self._complete_if_goal_reached(current)
        return self.snapshot()

    def start(self, now: float | None = None, wall_time: datetime | None = None) -> SessionSnapshot:
        current = self._now(now)
        if self.state not in (SessionState.IDLE, SessionState.STOPPED):
            return self.snapshot()
        if self.state == SessionState.STOPPED and self._intervals:
            return self.snapshot()
        self._anchor_monotonic = current
        wall = wall_time or self._wall_clock()
        self._anchor_wall = wall if wall.tzinfo else wall.replace(tzinfo=timezone.utc)
        self._last_tick = current
        self.state = SessionState.WAITING_FOR_PRESENCE
        self._set_disposition(
            AccountingCategory.WAITING_INITIAL_PRESENCE,
            PresenceState.WAITING.value,
            "waiting_for_initial_presence",
            None,
        )
        self._complete_if_goal_reached(current)
        return self.snapshot()

    def tick(self, now: float | None = None) -> SessionSnapshot:
        self._advance(self._now(now))
        return self.snapshot()

    def update_presence(
        self,
        decision: PresenceDecision,
        now: float | None = None,
        *,
        hold: AccountingCategory | None = None,
        hold_reason: str = "",
    ) -> SessionSnapshot:
        """Apply a presence decision; ``hold`` withholds credit from a present student."""
        self._latest_decision = decision
        authorization = self._presence_policy.evaluate(decision)
        if hold is not None and authorization.mode == AuthorizationMode.CREDIT:
            authorization = replace(
                authorization, mode=AuthorizationMode.NON_CREDIT, reason=hold_reason or hold.value, hold_category=hold.value
            )
        return self.update_authorization(authorization, now)

    def set_activity(self, activity: str, now: float | None = None) -> None:
        """Label credited time from now on. Labels never change the credited amount."""
        if activity != self._activity:
            self._advance(self._now(now))
            self._activity = activity

    def update_authorization(
        self,
        authorization: MonitoringAuthorization,
        now: float | None = None,
    ) -> SessionSnapshot:
        """Apply one policy decision; policies never mutate credited time directly."""
        current = self._now(now)
        self._advance(current)
        if self.state in (SessionState.IDLE, SessionState.STOPPED, SessionState.COMPLETED):
            return self.snapshot()
        if self.state == SessionState.MANUAL_PAUSE:
            self._presence_state = authorization.presence_state.value
            self._reason = "manual_pause_active"
            self._track_id = authorization.temporary_track_id
            return self.snapshot()

        next_category = self._category_for_authorization(authorization)
        if self._category == AccountingCategory.PROVISIONAL and next_category != AccountingCategory.PROVISIONAL:
            if next_category == AccountingCategory.CREDITED:
                self._resolve_provisional(AccountingCategory.CREDITED, "brief_detection_loss_recovered")
            elif next_category == AccountingCategory.CONFIRMED_ABSENCE:
                self._resolve_provisional(AccountingCategory.CONFIRMED_ABSENCE, authorization.reason)
            else:
                self._resolve_provisional(
                    AccountingCategory.UNRESOLVED_TRACKING_UNCERTAINTY,
                    "provisional_time_unresolved_before_" + next_category.value,
                )

        if next_category == AccountingCategory.CREDITED:
            self.state = SessionState.ACTIVE
            self._has_confirmed_presence = True
        elif next_category == AccountingCategory.WAITING_INITIAL_PRESENCE and not self._has_confirmed_presence:
            self.state = SessionState.WAITING_FOR_PRESENCE
        else:
            self.state = SessionState.AUTOMATIC_PAUSE

        if next_category in (AccountingCategory.CAMERA_INTERRUPTION, AccountingCategory.STALE_OBSERVATION):
            if self._category not in (AccountingCategory.CAMERA_INTERRUPTION, AccountingCategory.STALE_OBSERVATION):
                self._interruption_count += 1
        self._set_disposition(
            next_category,
            authorization.presence_state.value,
            authorization.reason,
            authorization.temporary_track_id,
        )
        self._complete_if_goal_reached(current)
        return self.snapshot()

    def pause(self, now: float | None = None) -> SessionSnapshot:
        current = self._now(now)
        self._advance(current)
        if self.state in (SessionState.IDLE, SessionState.STOPPED, SessionState.COMPLETED, SessionState.MANUAL_PAUSE):
            return self.snapshot()
        if self._category == AccountingCategory.PROVISIONAL:
            self._resolve_provisional(AccountingCategory.UNRESOLVED_TRACKING_UNCERTAINTY, "manual_pause_during_provisional_time")
        self.state = SessionState.MANUAL_PAUSE
        self._set_disposition(
            AccountingCategory.MANUAL_PAUSE,
            self._presence_state,
            "manual_pause_active",
            self._track_id,
        )
        return self.snapshot()

    def resume(self, now: float | None = None) -> bool:
        current = self._now(now)
        self._advance(current)
        if self.state != SessionState.MANUAL_PAUSE:
            return False
        decision = self._latest_decision
        fresh = bool(
            decision
            and decision.timer_should_credit
            and decision.camera_available
            and current - decision.timestamp_monotonic <= self.max_presence_age_seconds + 1e-9
        )
        if not fresh:
            self._reason = "manual_resume_requires_fresh_presence"
            return False
        self.state = SessionState.ACTIVE
        self._set_disposition(
            AccountingCategory.CREDITED,
            decision.state.value,
            "manual_resume_with_fresh_presence",
            decision.track_id,
        )
        return True

    def stop(self, now: float | None = None) -> SessionSnapshot:
        current = self._now(now)
        self._advance(current)
        if self.state in (SessionState.IDLE, SessionState.STOPPED):
            return self.snapshot()
        if self.state == SessionState.COMPLETED:
            return self.snapshot()
        if self._category == AccountingCategory.PROVISIONAL:
            self._resolve_provisional(
                AccountingCategory.UNRESOLVED_TRACKING_UNCERTAINTY,
                "session_stopped_during_provisional_time",
            )
        self.state = SessionState.STOPPED
        self._last_tick = None
        self._reason = "session_stopped"
        return self.snapshot()

    def reset(self, *, confirmed: bool = False, now: float | None = None) -> SessionSnapshot:
        current = self._now(now)
        self._advance(current)
        if self._intervals and not confirmed:
            raise ValueError("Reset requires explicit confirmation when session data exists")
        self._reset_internal()
        return self.snapshot()

    def snapshot(self) -> SessionSnapshot:
        credited = self._sum(AccountingCategory.CREDITED)
        provisional = self._sum(AccountingCategory.PROVISIONAL)
        categories = {category.value: self._sum(category) for category in NON_CREDIT_CATEGORIES}
        non_credited = sum(categories.values())
        elapsed = credited + provisional + non_credited
        goal_credited = self.previously_credited_seconds + credited
        remaining = max(0.0, self.goal_seconds - goal_credited) if self.goal_seconds > 0 else 0.0
        progress = (
            min(100.0, 100.0 * goal_credited / self.goal_seconds)
            if self.goal_seconds > 0
            else 0.0
        )
        return SessionSnapshot(
            state=self.state,
            elapsed_seconds=elapsed,
            credited_seconds=credited,
            provisional_seconds=provisional,
            non_credited_seconds=non_credited,
            non_credited_categories=categories,
            goal_seconds=self.goal_seconds,
            previously_credited_seconds=self.previously_credited_seconds,
            goal_credited_seconds=goal_credited,
            remaining_seconds=remaining,
            progress_percent=progress,
            interruption_count=self._interruption_count,
            completion_count=self._completion_count,
            decision_reason=self._reason,
            presence_state=self._presence_state,
            running=self.state not in (SessionState.IDLE, SessionState.STOPPED, SessionState.COMPLETED),
        )

    def _advance(self, now: float) -> None:
        if self._last_tick is None or self.state in (SessionState.IDLE, SessionState.STOPPED, SessionState.COMPLETED):
            return
        if now < self._last_tick:
            now = self._last_tick
        delta = now - self._last_tick
        if delta <= 0:
            return
        if self._category == AccountingCategory.CREDITED and self.goal_seconds > 0:
            credited = self._sum(AccountingCategory.CREDITED)
            allowed = max(0.0, self.goal_seconds - self.previously_credited_seconds - credited)
            used = min(delta, allowed)
            if used > 0:
                boundary = self._last_tick + used
                self._append_interval(self._last_tick, boundary)
                self._last_tick = boundary
            if allowed <= delta + 1e-9:
                self._complete_if_goal_reached(self._last_tick)
                return
        else:
            self._append_interval(self._last_tick, now)
            self._last_tick = now

    def _complete_if_goal_reached(self, now: float) -> None:
        if self.state in (SessionState.IDLE, SessionState.STOPPED, SessionState.COMPLETED):
            return
        if self.goal_seconds <= 0:
            return
        total = self.previously_credited_seconds + self._sum(AccountingCategory.CREDITED)
        if total + 1e-9 < self.goal_seconds:
            return
        if self._category == AccountingCategory.PROVISIONAL:
            self._resolve_provisional(AccountingCategory.UNRESOLVED_TRACKING_UNCERTAINTY, "goal_reached_with_provisional_time")
        self.state = SessionState.COMPLETED
        self._completion_count += 1
        self._last_tick = None
        self._reason = "session_goal_reached"

    def _append_interval(self, start: float, end: float) -> None:
        duration = max(0.0, end - start)
        if duration <= 0:
            return
        interval = SessionInterval(
            start_monotonic=start,
            end_monotonic=end,
            start_timestamp=self._wall_iso(start),
            end_timestamp=self._wall_iso(end),
            duration_seconds=duration,
            accounting_category=self._category,
            presence_state=self._presence_state,
            decision_reason=self._reason,
            temporary_track_id=self._track_id,
            activity=self._activity if self._category == AccountingCategory.CREDITED else "",
        )
        if self._intervals and self._compatible(self._intervals[-1], interval):
            previous = self._intervals[-1]
            previous.end_monotonic = interval.end_monotonic
            previous.end_timestamp = interval.end_timestamp
            previous.duration_seconds += interval.duration_seconds
        else:
            self._intervals.append(interval)

    @staticmethod
    def _compatible(left: SessionInterval, right: SessionInterval) -> bool:
        return bool(
            abs(left.end_monotonic - right.start_monotonic) <= 1e-7
            and left.accounting_category == right.accounting_category
            and left.presence_state == right.presence_state
            and left.decision_reason == right.decision_reason
            and left.temporary_track_id == right.temporary_track_id
            and left.activity == right.activity
        )

    def _resolve_provisional(self, category: AccountingCategory, reason: str) -> None:
        for interval in self._intervals:
            if interval.accounting_category == AccountingCategory.PROVISIONAL:
                interval.accounting_category = category
                interval.decision_reason = reason
        self._merge_all()

    def _merge_all(self) -> None:
        merged: list[SessionInterval] = []
        for interval in self._intervals:
            if merged and self._compatible(merged[-1], interval):
                merged[-1].end_monotonic = interval.end_monotonic
                merged[-1].end_timestamp = interval.end_timestamp
                merged[-1].duration_seconds += interval.duration_seconds
            else:
                merged.append(interval)
        self._intervals = merged

    def _category_for_authorization(self, decision: MonitoringAuthorization) -> AccountingCategory:
        if decision.presence_state == PresenceState.PRESENT and decision.mode == AuthorizationMode.CREDIT:
            return AccountingCategory.CREDITED
        if decision.hold_category:
            return AccountingCategory(decision.hold_category)
        if decision.mode == AuthorizationMode.PROVISIONAL:
            return AccountingCategory.PROVISIONAL
        if decision.presence_state == PresenceState.ABSENT:
            return AccountingCategory.CONFIRMED_ABSENCE
        if decision.presence_state == PresenceState.RETURN_PENDING:
            return AccountingCategory.RETURN_CONFIRMATION
        if decision.presence_state == PresenceState.CAMERA_INTERRUPTED:
            return (
                AccountingCategory.STALE_OBSERVATION
                if "stale" in decision.reason
                else AccountingCategory.CAMERA_INTERRUPTION
            )
        if decision.presence_state == PresenceState.WAITING:
            if self._has_confirmed_presence and not decision.camera_available:
                # The camera has just been reopened; nobody was observed to leave.
                return AccountingCategory.CAMERA_INTERRUPTION
            return (
                AccountingCategory.WAITING_INITIAL_PRESENCE
                if not self._has_confirmed_presence
                else AccountingCategory.CONFIRMED_ABSENCE
            )
        return AccountingCategory.OTHER

    def _set_disposition(
        self,
        category: AccountingCategory,
        presence_state: str,
        reason: str,
        track_id: int | None,
    ) -> None:
        self._category = category
        self._presence_state = presence_state
        self._reason = reason
        self._track_id = track_id

    def _sum(self, category: AccountingCategory) -> float:
        return sum(
            interval.duration_seconds
            for interval in self._intervals
            if interval.accounting_category == category
        )

    def _wall_iso(self, monotonic_value: float) -> str:
        anchor_mono = self._anchor_monotonic if self._anchor_monotonic is not None else monotonic_value
        anchor_wall = self._anchor_wall or self._wall_clock()
        return (anchor_wall + timedelta(seconds=monotonic_value - anchor_mono)).astimezone(timezone.utc).isoformat(
            timespec="milliseconds"
        )

    def _now(self, value: float | None) -> float:
        return float(self._clock() if value is None else value)
