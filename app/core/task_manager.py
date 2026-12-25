"""Daily task generation, status synchronization, and parent time adjustments."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from app.core.schedule_manager import ScheduleManager
from app.database.models import DailyTask, TaskStatus
from app.database.repositories import AuditLogRepository, DailyTaskRepository


class TaskManager:
    """Manages daily tasks without retroactively mutating completed history."""

    def __init__(
        self,
        task_repo: DailyTaskRepository,
        schedule_manager: ScheduleManager,
        audit_repo: AuditLogRepository,
    ) -> None:
        self.task_repo = task_repo
        self.schedule_manager = schedule_manager
        self.audit_repo = audit_repo

    MAX_BACKFILL_DAYS = 366

    def backfill_missed_days(self, student_id: int, today: Optional[date] = None) -> int:
        """Create rows for days on which the application was never opened.

        Without them a missed study day would vanish from the statistics. The
        range starts when the student profile was created. Requirements follow
        the schedule and date overrides that apply now, because earlier versions
        of the schedule are not stored. Returns the number of added days.
        """
        target_date = today or date.today()
        start_text = self.task_repo.student_start_date(student_id)
        if start_text is None:
            return 0
        first = max(
            self.schedule_manager.parse_date(start_text),
            target_date - timedelta(days=self.MAX_BACKFILL_DAYS),
        )
        yesterday = target_date - timedelta(days=1)
        recorded = {
            task.task_date
            for task in self.task_repo.list_between(student_id, first.isoformat(), yesterday.isoformat())
        }
        added = 0
        for offset in range((target_date - first).days):
            day = first + timedelta(days=offset)
            if day.isoformat() in recorded:
                continue
            required, is_rest, note = self.schedule_manager.resolve_requirement_for_date(student_id, day)
            self.task_repo.create(
                student_id=student_id,
                task_date=day.isoformat(),
                required_seconds=required,
                status=TaskStatus.REST_DAY if is_rest else TaskStatus.NOT_COMPLETED,
                is_rest_day=is_rest,
                notes=note,
            )
            added += 1
        return added

    def ensure_today_task(self, student_id: int, today: Optional[date] = None) -> DailyTask:
        target_date = today or date.today()
        today_str = target_date.isoformat()

        if target_date <= date.today():
            # A future date only occurs when a parent plans ahead; that must not
            # close today's unfinished task.
            self.task_repo.mark_past_incomplete(student_id, today_str)
            self.backfill_missed_days(student_id, target_date)

        existing = self.task_repo.get_by_date(student_id, today_str)
        if existing is not None:
            return existing

        req_sec, is_rest, note = self.schedule_manager.resolve_requirement_for_date(
            student_id, target_date
        )
        status = TaskStatus.REST_DAY if is_rest else TaskStatus.NOT_STARTED
        return self.task_repo.create(
            student_id=student_id,
            task_date=today_str,
            required_seconds=req_sec,
            status=status,
            is_rest_day=is_rest,
            notes=note,
        )

    def sync_today_requirement_if_editable(
        self, student_id: int, target_date: Optional[date] = None
    ) -> DailyTask:
        """Apply schedule/override edits to a task that may still change.

        Today and future tasks follow the schedule until they are completed. A
        past task changes only when no study time was recorded on that day.
        """
        dt = target_date or date.today()
        date_str = dt.isoformat()
        existing = self.task_repo.get_by_date(student_id, date_str)
        if existing is None:
            created = self.ensure_today_task(student_id, dt)
            if dt < date.today():
                self.task_repo.mark_past_incomplete(student_id, date.today().isoformat())
            return self.task_repo.get_by_id(created.id) or created

        in_past = dt < date.today()
        excusable = existing.credited_seconds == 0 and existing.status in (TaskStatus.NOT_COMPLETED, TaskStatus.REST_DAY)
        if existing.status == TaskStatus.COMPLETED or (in_past and not excusable):
            return existing

        req_sec, is_rest, _ = self.schedule_manager.resolve_requirement_for_date(student_id, dt)
        if in_past:
            # A parent may excuse a day on which nothing was recorded.
            new_status = TaskStatus.REST_DAY if is_rest else TaskStatus.NOT_COMPLETED
        elif is_rest:
            new_status = TaskStatus.REST_DAY
        elif existing.credited_seconds >= req_sec and req_sec > 0:
            new_status = TaskStatus.COMPLETED
        elif existing.credited_seconds > 0:
            new_status = TaskStatus.IN_PROGRESS
        else:
            new_status = TaskStatus.NOT_STARTED

        self.task_repo.update_requirement(existing.id, req_sec, is_rest, new_status)
        updated = self.task_repo.get_by_id(existing.id)
        assert updated is not None
        return updated

    def get_current_week_overview(
        self, student_id: int, reference_date: Optional[date] = None
    ) -> list[dict]:
        """Return 7 entries (Mon..Sun) with task or projected schedule status."""
        ref = reference_date or date.today()
        monday = ref - timedelta(days=ref.weekday())
        sunday = monday + timedelta(days=6)
        tasks = {
            t.task_date: t
            for t in self.task_repo.list_between(student_id, monday.isoformat(), sunday.isoformat())
        }
        result: list[dict] = []
        for i in range(7):
            day_dt = monday + timedelta(days=i)
            day_str = day_dt.isoformat()
            task = tasks.get(day_str)
            if task is not None:
                result.append(
                    {
                        "date": day_dt,
                        "date_str": day_str,
                        "day_of_week": i,
                        "status": task.status,
                        "required_seconds": task.required_seconds,
                        "credited_seconds": task.credited_seconds,
                        "is_today": day_dt == ref,
                    }
                )
            else:
                req_sec, is_rest, _ = self.schedule_manager.resolve_requirement_for_date(
                    student_id, day_dt
                )
                if is_rest:
                    st = TaskStatus.REST_DAY
                elif day_dt < ref:
                    st = TaskStatus.NOT_STARTED
                else:
                    st = TaskStatus.NOT_STARTED
                result.append(
                    {
                        "date": day_dt,
                        "date_str": day_str,
                        "day_of_week": i,
                        "status": st,
                        "required_seconds": req_sec,
                        "credited_seconds": 0,
                        "is_today": day_dt == ref,
                    }
                )
        return result

    def adjust_credited_time(
        self, student_id: int, task_date: str, new_credited_minutes: int, reason: str
    ) -> DailyTask:
        dt = self.schedule_manager.parse_date(task_date)
        task = self.task_repo.get_by_date(student_id, task_date)
        if task is None:
            req_sec, is_rest, _ = self.schedule_manager.resolve_requirement_for_date(student_id, dt)
            status = TaskStatus.REST_DAY if is_rest else TaskStatus.NOT_STARTED
            task = self.task_repo.create(student_id, task_date, req_sec, status, is_rest)

        new_sec = max(0, int(new_credited_minutes) * 60)
        note = f"Parent adjustment ({reason.strip()})" if reason.strip() else "Parent adjustment"
        updated = self.task_repo.apply_parent_time_adjustment(task.id, new_sec, note)
        self.audit_repo.log(
            "credited_time_adjusted",
            f"{task_date}: {task.credited_seconds // 60}m -> {new_credited_minutes}m ({reason.strip()})",
        )
        return updated
