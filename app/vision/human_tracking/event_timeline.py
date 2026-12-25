"""In-memory, transition-only, non-identifying diagnostic events."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from threading import RLock


@dataclass(frozen=True)
class PresenceEvent:
    event_type: str
    relative_seconds: float
    wall_clock_iso: str
    previous_state: str
    new_state: str
    decision_reason: str
    track_id: int | None


class EventTimeline:
    def __init__(self, session_started_monotonic: float) -> None:
        self._session_started = session_started_monotonic
        self._events: list[PresenceEvent] = []
        self._lock = RLock()

    def record(
        self,
        event_type: str,
        now_monotonic: float,
        *,
        previous_state: str = "",
        new_state: str = "",
        decision_reason: str = "",
        track_id: int | None = None,
        wall_clock: datetime | None = None,
    ) -> PresenceEvent:
        event = PresenceEvent(
            event_type=event_type,
            relative_seconds=max(0.0, now_monotonic - self._session_started),
            wall_clock_iso=(wall_clock or datetime.now().astimezone()).isoformat(timespec="seconds"),
            previous_state=previous_state,
            new_state=new_state,
            decision_reason=decision_reason,
            track_id=track_id,
        )
        with self._lock:
            self._events.append(event)
        return event

    def snapshot(self) -> tuple[PresenceEvent, ...]:
        with self._lock:
            return tuple(self._events)

    def clear(self) -> None:
        with self._lock:
            self._events.clear()

    def export_csv(self, path: Path) -> None:
        """Manual export of derived events only; never frames or biometrics."""
        write_events_csv(self.snapshot(), path)


def write_events_csv(rows: tuple[PresenceEvent, ...], path: Path) -> None:
    """Write an explicit user-requested snapshot of derived events."""
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            (
                "event_type",
                "relative_seconds",
                "wall_clock_iso",
                "previous_state",
                "new_state",
                "decision_reason",
                "temporary_track_id",
            )
        )
        for event in rows:
            writer.writerow(
                (
                    event.event_type,
                    f"{event.relative_seconds:.3f}",
                    event.wall_clock_iso,
                    event.previous_state,
                    event.new_state,
                    event.decision_reason,
                    "" if event.track_id is None else event.track_id,
                )
            )

