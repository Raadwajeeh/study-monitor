"""Weekly study schedule and date-specific override management."""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from app.config import DEFAULT_WEEKLY_MINUTES
from app.database.models import ScheduleOverride, WeeklyScheduleDay
from app.database.repositories import AuditLogRepository, ScheduleRepository


class ScheduleManager:
    """Resolves required study duration for any date using overrides and weekly schedules."""

    def __init__(
        self,
        schedule_repo: ScheduleRepository,
        audit_repo: AuditLogRepository,
    ) -> None:
        self.schedule_repo = schedule_repo
        self.audit_repo = audit_repo

    def initialize_default_schedule(
        self, student_id: int, weekly_minutes: Optional[dict[int, int]] = None
    ) -> None:
        source = weekly_minutes or DEFAULT_WEEKLY_MINUTES
        days: dict[int, tuple[int, bool]] = {}
        for dow in range(7):
            mins = int(source.get(dow, 0))
            days[dow] = (mins, mins <= 0)
        self.schedule_repo.set_weekly_schedule(student_id, days)

    def get_weekly_schedule(self, student_id: int) -> list[WeeklyScheduleDay]:
        days = self.schedule_repo.get_weekly_schedule(student_id)
        if not days:
            self.initialize_default_schedule(student_id)
            days = self.schedule_repo.get_weekly_schedule(student_id)
        return days

    def save_weekly_schedule(
        self, student_id: int, days: dict[int, tuple[int, bool]]
    ) -> None:
        self.schedule_repo.set_weekly_schedule(student_id, days)
        summary = ", ".join(
            f"d{dow}:{'REST' if rest else f'{mins}m'}" for dow, (mins, rest) in sorted(days.items())
        )
        self.audit_repo.log("weekly_schedule_updated", summary)

    def set_date_override(
        self,
        student_id: int,
        task_date: str,
        required_minutes: int,
        is_rest_day: bool,
        note: str = "",
    ) -> None:
        self.schedule_repo.set_override(student_id, task_date, required_minutes, is_rest_day, note)
        self.audit_repo.log(
            "schedule_override_set",
            f"{task_date}: {'REST' if is_rest_day else f'{required_minutes}m'} ({note})",
        )

    def remove_date_override(self, student_id: int, task_date: str) -> None:
        self.schedule_repo.delete_override(student_id, task_date)
        self.audit_repo.log("schedule_override_removed", task_date)

    def get_override(self, student_id: int, task_date: str) -> Optional[ScheduleOverride]:
        return self.schedule_repo.get_override(student_id, task_date)

    def resolve_requirement_for_date(
        self, student_id: int, target_date: date
    ) -> tuple[int, bool, str]:
        """Return (required_seconds, is_rest_day, source_note) for target_date."""
        date_str = target_date.isoformat()
        override = self.schedule_repo.get_override(student_id, date_str)
        if override is not None:
            is_rest = override.is_rest_day or override.required_minutes <= 0
            return (0 if is_rest else override.required_minutes * 60), is_rest, override.note

        weekly = {d.day_of_week: d for d in self.get_weekly_schedule(student_id)}
        day_cfg = weekly.get(target_date.weekday())
        if day_cfg is None:
            mins = DEFAULT_WEEKLY_MINUTES.get(target_date.weekday(), 60)
            is_rest = mins <= 0
            return (0 if is_rest else mins * 60), is_rest, ""

        is_rest = day_cfg.is_rest_day or day_cfg.required_minutes <= 0
        return (0 if is_rest else day_cfg.required_minutes * 60), is_rest, ""

    @staticmethod
    def parse_date(date_str: str) -> date:
        return datetime.strptime(date_str, "%Y-%m-%d").date()
