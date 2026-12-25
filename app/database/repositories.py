"""Repositories for reading and writing Study Monitor domain entities."""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any, Optional

from app.database.connection import DatabaseManager
from app.database.models import (
    ActivityEvent,
    ActivitySegment,
    AuditLogEntry,
    DailyTask,
    NotificationRecord,
    ParentAuthRecord,
    ParentResetEvent,
    ScheduleOverride,
    SessionStatus,
    StudentProfile,
    StudySession,
    TaskStatus,
    WeeklyScheduleDay,
)


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


class SettingsRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def get(self, key: str, default: Any = None) -> Any:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT value FROM application_settings WHERE key = ?", (key,)
            ).fetchone()
        if row is None:
            return default
        raw = row["value"]
        try:
            return json.loads(raw)
        except Exception:
            return raw

    def set(self, key: str, value: Any) -> None:
        encoded = json.dumps(value)
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO application_settings (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, encoded, now_iso()),
            )


def clean_name(name: str) -> str:
    """One line of plain text: no control characters and no markup brackets."""
    return " ".join("".join(c for c in name if (c.isprintable() or c.isspace()) and c not in "<>").split())[:60]


class StudentRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def get_active_student(self) -> Optional[StudentProfile]:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM student_profile WHERE is_active = 1 ORDER BY id ASC LIMIT 1"
            ).fetchone()
        if not row:
            return None
        return StudentProfile(
            id=row["id"],
            name=row["name"],
            avatar_icon=row["avatar_icon"],
            is_active=bool(row["is_active"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def create_student(self, name: str, avatar_icon: str = "book") -> StudentProfile:
        ts = now_iso()
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO student_profile (name, avatar_icon, is_active, created_at, updated_at)
                VALUES (?, ?, 1, ?, ?)
                """,
                (clean_name(name), avatar_icon, ts, ts),
            )
            sid = int(cur.lastrowid)
        return StudentProfile(
            id=sid,
            name=clean_name(name),
            avatar_icon=avatar_icon,
            is_active=True,
            created_at=ts,
            updated_at=ts,
        )

    def update_student(self, student_id: int, name: str, avatar_icon: str) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE student_profile SET name = ?, avatar_icon = ?, updated_at = ?
                WHERE id = ?
                """,
                (clean_name(name), avatar_icon, now_iso(), student_id),
            )


class ParentAuthRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def get(self) -> Optional[ParentAuthRecord]:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM parent_authentication WHERE id = 1").fetchone()
        if not row:
            return None
        return ParentAuthRecord(
            id=row["id"],
            password_hash=row["password_hash"],
            failed_attempts=row["failed_attempts"],
            locked_until=row["locked_until"],
            updated_at=row["updated_at"],
        )

    def save_password_hash(self, password_hash: str) -> None:
        ts = now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO parent_authentication (id, password_hash, failed_attempts, locked_until, updated_at)
                VALUES (1, ?, 0, NULL, ?)
                ON CONFLICT(id) DO UPDATE SET
                    password_hash = excluded.password_hash,
                    failed_attempts = 0,
                    locked_until = NULL,
                    updated_at = excluded.updated_at
                """,
                (password_hash, ts),
            )

    def update_attempts(self, failed_attempts: int, locked_until: Optional[str]) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE parent_authentication
                SET failed_attempts = ?, locked_until = ?, updated_at = ?
                WHERE id = 1
                """,
                (failed_attempts, locked_until, now_iso()),
            )


class ScheduleRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def get_weekly_schedule(self, student_id: int) -> list[WeeklyScheduleDay]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM weekly_schedule WHERE student_id = ? ORDER BY day_of_week ASC",
                (student_id,),
            ).fetchall()
        return [
            WeeklyScheduleDay(
                id=r["id"],
                student_id=r["student_id"],
                day_of_week=r["day_of_week"],
                required_minutes=r["required_minutes"],
                is_rest_day=bool(r["is_rest_day"]),
                updated_at=r["updated_at"],
            )
            for r in rows
        ]

    def set_weekly_schedule(self, student_id: int, days: dict[int, tuple[int, bool]]) -> None:
        """days maps day_of_week (0..6) -> (required_minutes, is_rest_day)."""
        ts = now_iso()
        with self.db.transaction() as conn:
            for dow, (minutes, is_rest) in days.items():
                mins = 0 if is_rest else max(0, int(minutes))
                conn.execute(
                    """
                    INSERT INTO weekly_schedule (student_id, day_of_week, required_minutes, is_rest_day, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(student_id, day_of_week) DO UPDATE SET
                        required_minutes = excluded.required_minutes,
                        is_rest_day = excluded.is_rest_day,
                        updated_at = excluded.updated_at
                    """,
                    (student_id, int(dow), mins, 1 if is_rest else 0, ts),
                )

    def get_override(self, student_id: int, task_date: str) -> Optional[ScheduleOverride]:
        with self.db.read() as conn:
            r = conn.execute(
                "SELECT * FROM schedule_overrides WHERE student_id = ? AND task_date = ?",
                (student_id, task_date),
            ).fetchone()
        if not r:
            return None
        return ScheduleOverride(
            id=r["id"],
            student_id=r["student_id"],
            task_date=r["task_date"],
            required_minutes=r["required_minutes"],
            is_rest_day=bool(r["is_rest_day"]),
            note=r["note"],
            created_at=r["created_at"],
        )

    def get_overrides_between(self, student_id: int, start_date: str, end_date: str) -> list[ScheduleOverride]:
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT * FROM schedule_overrides
                WHERE student_id = ? AND task_date BETWEEN ? AND ?
                ORDER BY task_date ASC
                """,
                (student_id, start_date, end_date),
            ).fetchall()
        return [
            ScheduleOverride(
                id=r["id"],
                student_id=r["student_id"],
                task_date=r["task_date"],
                required_minutes=r["required_minutes"],
                is_rest_day=bool(r["is_rest_day"]),
                note=r["note"],
                created_at=r["created_at"],
            )
            for r in rows
        ]

    def set_override(
        self, student_id: int, task_date: str, required_minutes: int, is_rest_day: bool, note: str = ""
    ) -> None:
        mins = 0 if is_rest_day else max(0, int(required_minutes))
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO schedule_overrides (student_id, task_date, required_minutes, is_rest_day, note, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(student_id, task_date) DO UPDATE SET
                    required_minutes = excluded.required_minutes,
                    is_rest_day = excluded.is_rest_day,
                    note = excluded.note
                """,
                (student_id, task_date, mins, 1 if is_rest_day else 0, note.strip(), now_iso()),
            )

    def delete_override(self, student_id: int, task_date: str) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "DELETE FROM schedule_overrides WHERE student_id = ? AND task_date = ?",
                (student_id, task_date),
            )


class DailyTaskRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    @staticmethod
    def _row_to_task(r) -> DailyTask:
        return DailyTask(
            id=r["id"],
            student_id=r["student_id"],
            task_date=r["task_date"],
            required_seconds=r["required_seconds"],
            credited_seconds=r["credited_seconds"],
            total_session_seconds=r["total_session_seconds"],
            break_seconds=r["break_seconds"],
            session_count=r["session_count"],
            status=TaskStatus(r["status"]),
            is_rest_day=bool(r["is_rest_day"]),
            completed_at=r["completed_at"],
            completion_notified=bool(r["completion_notified"]),
            notes=r["notes"],
            created_at=r["created_at"],
            updated_at=r["updated_at"],
            completion_revision=r["completion_revision"] if "completion_revision" in r.keys() else 0,
            manual_effective_adjustment_seconds=r["manual_effective_adjustment_seconds"] if "manual_effective_adjustment_seconds" in r.keys() else 0,
        )

    def get_by_date(self, student_id: int, task_date: str) -> Optional[DailyTask]:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM daily_tasks WHERE student_id = ? AND task_date = ?",
                (student_id, task_date),
            ).fetchone()
        return self._row_to_task(row) if row else None

    def get_by_id(self, task_id: int) -> Optional[DailyTask]:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM daily_tasks WHERE id = ?", (task_id,)).fetchone()
        return self._row_to_task(row) if row else None

    def create(
        self,
        student_id: int,
        task_date: str,
        required_seconds: int,
        status: TaskStatus,
        is_rest_day: bool,
        notes: str = "",
    ) -> DailyTask:
        ts = now_iso()
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO daily_tasks (
                    student_id, task_date, required_seconds, credited_seconds,
                    total_session_seconds, break_seconds, session_count, status,
                    is_rest_day, completed_at, completion_notified, notes, created_at, updated_at
                )
                VALUES (?, ?, ?, 0, 0, 0, 0, ?, ?, NULL, 0, ?, ?, ?)
                """,
                (student_id, task_date, required_seconds, status.value, 1 if is_rest_day else 0, notes, ts, ts),
            )
            tid = int(cur.lastrowid)
        task = self.get_by_id(tid)
        assert task is not None
        return task

    def list_between(self, student_id: int, start_date: str, end_date: str) -> list[DailyTask]:
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT * FROM daily_tasks
                WHERE student_id = ? AND task_date BETWEEN ? AND ?
                ORDER BY task_date DESC
                """,
                (student_id, start_date, end_date),
            ).fetchall()
        return [self._row_to_task(r) for r in rows]

    def student_start_date(self, student_id: int) -> Optional[str]:
        """First local date with a history: profile creation, or the end of the deleted records."""
        with self.db.read() as conn:
            row = conn.execute("SELECT created_at FROM student_profile WHERE id = ?", (student_id,)).fetchone()
            kept_from = conn.execute("SELECT value FROM application_settings WHERE key = 'history_start'").fetchone()
        if not row or not row["created_at"]:
            return None
        return max(str(row["created_at"])[:10], str(json.loads(kept_from["value"])) if kept_from else "")

    def list_recent(self, student_id: int, limit: int = 30) -> list[DailyTask]:
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT * FROM daily_tasks
                WHERE student_id = ?
                ORDER BY task_date DESC
                LIMIT ?
                """,
                (student_id, limit),
            ).fetchall()
        return [self._row_to_task(r) for r in rows]

    def list_all(self, student_id: int) -> list[DailyTask]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM daily_tasks WHERE student_id = ? ORDER BY task_date DESC",
                (student_id,),
            ).fetchall()
        return [self._row_to_task(r) for r in rows]

    def update_requirement(
        self, task_id: int, required_seconds: int, is_rest_day: bool, status: TaskStatus
    ) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE daily_tasks
                SET required_seconds = ?, is_rest_day = ?, status = ?, updated_at = ?
                WHERE id = ?
                """,
                (required_seconds, 1 if is_rest_day else 0, status.value, now_iso(), task_id),
            )

    def mark_past_incomplete(self, student_id: int, today_date: str) -> int:
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE daily_tasks
                SET status = ?, updated_at = ?
                WHERE student_id = ? AND task_date < ?
                  AND status IN (?, ?) AND is_rest_day = 0
                """,
                (
                    TaskStatus.NOT_COMPLETED.value,
                    now_iso(),
                    student_id,
                    today_date,
                    TaskStatus.NOT_STARTED.value,
                    TaskStatus.IN_PROGRESS.value,
                ),
            )
            return cur.rowcount

    def apply_parent_time_adjustment(
        self, task_id: int, new_credited_seconds: int, notes: str = ""
    ) -> DailyTask:
        ts = now_iso()
        with self.db.transaction() as conn:
            row = conn.execute("SELECT * FROM daily_tasks WHERE id = ?", (task_id,)).fetchone()
            if not row:
                raise ValueError(f"Daily task {task_id} not found")
            req = row["required_seconds"]
            is_rest = bool(row["is_rest_day"])
            credited = max(0, int(new_credited_seconds))
            effective_sessions = int(conn.execute("SELECT COALESCE(SUM(effective_contribution_seconds),0) AS total FROM study_sessions WHERE daily_task_id=?", (task_id,)).fetchone()["total"])
            manual_adjustment = credited - effective_sessions
            if is_rest:
                new_status = TaskStatus.REST_DAY.value
                completed_at = row["completed_at"]
            elif credited >= req and req > 0:
                new_status = TaskStatus.COMPLETED.value
                completed_at = row["completed_at"] or ts
            elif credited > 0:
                new_status = TaskStatus.IN_PROGRESS.value
                completed_at = None
            else:
                new_status = TaskStatus.NOT_STARTED.value
                completed_at = None

            conn.execute(
                """
                UPDATE daily_tasks
                SET credited_seconds = ?, manual_effective_adjustment_seconds = ?, status = ?, completed_at = ?, notes = ?, updated_at = ?
                WHERE id = ?
                """,
                (credited, manual_adjustment, new_status, completed_at, notes, ts, task_id),
            )
        updated = self.get_by_id(task_id)
        assert updated is not None
        return updated

    def mark_completion_notified(self, task_id: int) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE daily_tasks SET completion_notified = 1, updated_at = ? WHERE id = ?",
                (now_iso(), task_id),
            )


class StudySessionRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    @staticmethod
    def _row_to_session(r) -> StudySession:
        keys = r.keys()
        return StudySession(
            id=r["id"],
            student_id=r["student_id"],
            daily_task_id=r["daily_task_id"],
            started_at=r["started_at"],
            ended_at=r["ended_at"],
            credited_seconds=r["credited_seconds"],
            total_elapsed_seconds=r["total_elapsed_seconds"],
            break_seconds=r["break_seconds"],
            status=SessionStatus(r["status"]),
            end_reason=r["end_reason"],
            last_autosave_at=r["last_autosave_at"],
            unverified_seconds=r["unverified_seconds"] if "unverified_seconds" in keys else 0,
            paused_seconds=r["paused_seconds"] if "paused_seconds" in keys else 0,
            effective_contribution_seconds=r["effective_contribution_seconds"] if "effective_contribution_seconds" in keys else r["credited_seconds"],
            contribution_invalidated=bool(r["contribution_invalidated"]) if "contribution_invalidated" in keys else False,
            reset_status=r["reset_status"] if "reset_status" in keys else "",
            required_seconds_snapshot=r["required_seconds_snapshot"] if "required_seconds_snapshot" in keys else 0,
        )

    def create_session(self, student_id: int, daily_task_id: int) -> StudySession:
        ts = now_iso()
        with self.db.transaction() as conn:
            task_row = conn.execute("SELECT required_seconds FROM daily_tasks WHERE id = ? AND student_id = ?", (daily_task_id, student_id)).fetchone()
            if not task_row:
                raise ValueError("Daily task not found for session")
            cur = conn.execute(
                """
                INSERT INTO study_sessions (
                    student_id, daily_task_id, started_at, ended_at,
                    credited_seconds, total_elapsed_seconds, break_seconds,
                    status, end_reason, last_autosave_at, required_seconds_snapshot
                )
                VALUES (?, ?, ?, NULL, 0, 0, 0, ?, '', ?, ?)
                """,
                (student_id, daily_task_id, ts, SessionStatus.ACTIVE.value, ts, int(task_row["required_seconds"])),
            )
            sid = int(cur.lastrowid)
            conn.execute(
                """
                UPDATE daily_tasks
                SET session_count = session_count + 1,
                    status = CASE WHEN status = ? THEN ? ELSE status END,
                    updated_at = ?
                WHERE id = ?
                """,
                (TaskStatus.NOT_STARTED.value, TaskStatus.IN_PROGRESS.value, ts, daily_task_id),
            )
        row_obj = self.get_by_id(sid)
        assert row_obj is not None
        return row_obj

    def get_by_id(self, session_id: int) -> Optional[StudySession]:
        with self.db.read() as conn:
            r = conn.execute("SELECT * FROM study_sessions WHERE id = ?", (session_id,)).fetchone()
        return self._row_to_session(r) if r else None

    def list_for_task(self, daily_task_id: int) -> list[StudySession]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM study_sessions WHERE daily_task_id = ? ORDER BY started_at DESC",
                (daily_task_id,),
            ).fetchall()
        return [self._row_to_session(r) for r in rows]

    def recover_orphaned_sessions(self) -> int:
        """Close any sessions left ACTIVE/PAUSED after an unexpected shutdown."""
        ts = now_iso()
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE study_sessions
                SET status = ?, ended_at = COALESCE(ended_at, last_autosave_at, ?),
                    end_reason = 'recovered_after_unexpected_exit'
                WHERE status IN (?, ?)
                """,
                (
                    SessionStatus.RECOVERED.value,
                    ts,
                    SessionStatus.ACTIVE.value,
                    SessionStatus.PAUSED.value,
                ),
            )
            return cur.rowcount

    def save_progress(
        self,
        session_id: int,
        daily_task_id: int,
        session_credited: int,
        session_elapsed: int,
        session_break: int,
        task_credited: int,
        task_total_session: int,
        task_break: int,
        complete_task: bool = False,
        end_session: bool = False,
        end_reason: str = "",
        session_unverified: int = 0,
        session_paused: int = 0,
    ) -> tuple[bool, Optional[str]]:
        """Atomically persist session and daily task progress.

        Returns (newly_completed_now, completed_at_iso).
        """
        ts = now_iso()
        newly_completed = False
        completed_at: Optional[str] = None

        with self.db.transaction() as conn:
            session_row = conn.execute(
                "SELECT contribution_invalidated FROM study_sessions WHERE id = ? AND daily_task_id = ?",
                (session_id, daily_task_id),
            ).fetchone()
            if not session_row:
                raise ValueError(f"Study session {session_id} not found for task {daily_task_id}")
            other_effective = conn.execute(
                "SELECT COALESCE(SUM(effective_contribution_seconds), 0) AS total FROM study_sessions WHERE daily_task_id = ? AND id != ?",
                (daily_task_id, session_id),
            ).fetchone()["total"]
            current_effective = 0 if bool(session_row["contribution_invalidated"]) else max(0, int(session_credited))
            manual_adjustment = int(conn.execute("SELECT manual_effective_adjustment_seconds FROM daily_tasks WHERE id=?", (daily_task_id,)).fetchone()["manual_effective_adjustment_seconds"])
            task_credited = max(0, manual_adjustment + int(other_effective) + current_effective)
            task_row = conn.execute(
                "SELECT status, completed_at, required_seconds FROM daily_tasks WHERE id = ?",
                (daily_task_id,),
            ).fetchone()
            if not task_row:
                return False, None

            was_completed = task_row["status"] == TaskStatus.COMPLETED.value
            if complete_task or (
                task_row["required_seconds"] > 0 and task_credited >= task_row["required_seconds"]
            ):
                new_task_status = TaskStatus.COMPLETED.value
                completed_at = task_row["completed_at"] or ts
                if not was_completed:
                    newly_completed = True
            else:
                new_task_status = (
                    TaskStatus.IN_PROGRESS.value
                    if task_credited > 0 or task_total_session > 0
                    else TaskStatus.NOT_STARTED.value
                )
                completed_at = task_row["completed_at"]

            conn.execute(
                """
                UPDATE daily_tasks
                SET credited_seconds = ?,
                    total_session_seconds = ?,
                    break_seconds = ?,
                    status = ?,
                    completed_at = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    max(0, int(task_credited)),
                    max(0, int(task_total_session)),
                    max(0, int(task_break)),
                    new_task_status,
                    completed_at,
                    ts,
                    daily_task_id,
                ),
            )

            sess_status = (
                SessionStatus.COMPLETED.value
                if newly_completed or (complete_task and end_session)
                else (SessionStatus.ENDED.value if end_session else SessionStatus.ACTIVE.value)
            )
            ended_at_val = ts if (end_session or newly_completed or complete_task) else None

            conn.execute(
                """
                UPDATE study_sessions
                SET credited_seconds = ?,
                    effective_contribution_seconds = CASE WHEN contribution_invalidated = 0 THEN ? ELSE effective_contribution_seconds END,
                    total_elapsed_seconds = ?,
                    break_seconds = ?,
                    unverified_seconds = ?,
                    paused_seconds = ?,
                    status = ?,
                    ended_at = COALESCE(?, ended_at),
                    end_reason = CASE WHEN ? != '' THEN ? ELSE end_reason END,
                    last_autosave_at = ?
                WHERE id = ?
                """,
                (
                    max(0, int(session_credited)),
                    current_effective,
                    max(0, int(session_elapsed)),
                    max(0, int(session_break)),
                    max(0, int(session_unverified)),
                    max(0, int(session_paused)),
                    sess_status,
                    ended_at_val,
                    end_reason,
                    end_reason,
                    ts,
                    session_id,
                ),
            )
        return newly_completed, completed_at

    def has_active_session(self, student_id: int) -> bool:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT 1 FROM study_sessions WHERE student_id = ? AND status IN (?, ?) LIMIT 1",
                (student_id, SessionStatus.ACTIVE.value, SessionStatus.PAUSED.value),
            ).fetchone()
        return row is not None

    def list_for_student(self, student_id: int, limit: int = 200) -> list[StudySession]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM study_sessions WHERE student_id = ? ORDER BY started_at DESC LIMIT ?",
                (student_id, limit),
            ).fetchall()
        return [self._row_to_session(row) for row in rows]


class ActivityEventRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def log_event(self, session_id: int, state: str, details: str = "") -> None:
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO activity_events (session_id, timestamp, state, details)
                VALUES (?, ?, ?, ?)
                """,
                (session_id, now_iso(), state, details),
            )

    def list_for_session(self, session_id: int, limit: int = 100) -> list[ActivityEvent]:
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT * FROM activity_events
                WHERE session_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (session_id, limit),
            ).fetchall()
        return [
            ActivityEvent(
                id=r["id"],
                session_id=r["session_id"],
                timestamp=r["timestamp"],
                state=r["state"],
                details=r["details"],
            )
            for r in rows
        ]


class ActivityTimelineRepository:
    """Stores merged primary activity intervals without frames or landmarks."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def record_interval(self, session_id: int, started_at: str, ended_at: str, duration_seconds: float, primary_activity: str, evidence_quality: float, credited: bool, non_credit_reason: str = "", merge_gap_seconds: float = 0.25, source_camera_ids: list[str] | tuple[str, ...] | None = None, classification_timestamp: str = "", evidence_tags: list[str] | tuple[str, ...] | None = None) -> None:
        duration = max(0.0, float(duration_seconds))
        if duration <= 0.0:
            return
        with self.db.transaction() as conn:
            last = conn.execute(
                "SELECT * FROM session_activity_segments WHERE session_id = ? ORDER BY id DESC LIMIT 1",
                (session_id,),
            ).fetchone()
            sources_json = json.dumps(sorted(set(source_camera_ids or [])), separators=(",", ":"))
            tags_json = json.dumps(sorted(set(evidence_tags or [])), separators=(",", ":"))
            gap_ok = False
            if last:
                try:
                    gap = (datetime.fromisoformat(started_at) - datetime.fromisoformat(last["ended_at"])).total_seconds()
                    gap_ok = -0.001 <= gap <= max(0.0, merge_gap_seconds)
                except (TypeError, ValueError):
                    gap_ok = False
            compatible = bool(
                last
                and gap_ok
                and last["primary_activity"] == primary_activity
                and bool(last["credited"]) == bool(credited)
                and last["non_credit_reason"] == non_credit_reason
                and last["source_camera_ids_json"] == sources_json
            )
            if compatible:
                conn.execute(
                    "UPDATE session_activity_segments SET ended_at = ?, duration_seconds = duration_seconds + ?, evidence_quality = MAX(evidence_quality, ?), classification_timestamp = ?, evidence_tags_json = ? WHERE id = ?",
                    (ended_at, duration, max(0.0, min(1.0, evidence_quality)), classification_timestamp, tags_json, last["id"]),
                )
            else:
                conn.execute(
                    "INSERT INTO session_activity_segments (session_id, started_at, ended_at, duration_seconds, primary_activity, evidence_quality, credited, non_credit_reason, source_camera_ids_json, classification_timestamp, evidence_tags_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (session_id, started_at, ended_at, duration, primary_activity, max(0.0, min(1.0, evidence_quality)), 1 if credited else 0, non_credit_reason, sources_json, classification_timestamp, tags_json),
                )

    def resolve_pending_absence(self, session_id: int, started_at: str, *, credited: bool, non_credit_reason: str) -> int:
        """Resolve intervals provisionally held from the first missing observation."""
        resolved_activity = {
            "student_not_visible": "STUDENT_ABSENT",
            "no_fresh_camera_observation": "CAMERA_UNAVAILABLE",
            "no_healthy_camera": "CAMERA_UNAVAILABLE",
            "manual_pause_active": "MANUAL_BREAK",
            "study_area_not_visible": "STUDY_AREA_NOT_VISIBLE",
        }.get(non_credit_reason)
        with self.db.transaction() as conn:
            cur = conn.execute(
                "UPDATE session_activity_segments SET credited = ?, non_credit_reason = ?, primary_activity = CASE WHEN ? IS NULL THEN primary_activity ELSE ? END WHERE session_id = ? AND started_at >= ? AND non_credit_reason = 'confirming_absence'",
                (1 if credited else 0, "" if credited else non_credit_reason, resolved_activity, resolved_activity, session_id, started_at),
            )
            return cur.rowcount

    def list_for_session(self, session_id: int) -> list[ActivitySegment]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM session_activity_segments WHERE session_id = ? ORDER BY started_at ASC, id ASC",
                (session_id,),
            ).fetchall()
        return [ActivitySegment(r["id"], r["session_id"], r["started_at"], r["ended_at"], float(r["duration_seconds"]), r["primary_activity"], float(r["evidence_quality"]), bool(r["credited"]), r["non_credit_reason"], tuple(json.loads(r["source_camera_ids_json"] or "[]")), r["classification_timestamp"], tuple(json.loads(r["evidence_tags_json"] or "[]"))) for r in rows]

    def summarize_session(self, session_id: int) -> dict[str, float]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT primary_activity, credited, SUM(duration_seconds) AS seconds FROM session_activity_segments WHERE session_id = ? GROUP BY primary_activity, credited",
                (session_id,),
            ).fetchall()
        return {f"{'credited' if r['credited'] else 'non_credited'}:{r['primary_activity']}": float(r["seconds"] or 0.0) for r in rows}

    def finalize_summary(self, session_id: int) -> dict[str, float]:
        summary = self.summarize_session(session_id)
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO session_activity_summaries (session_id, summary_json, updated_at) VALUES (?, ?, ?) ON CONFLICT(session_id) DO UPDATE SET summary_json=excluded.summary_json, updated_at=excluded.updated_at",
                (session_id, json.dumps(summary, sort_keys=True), now_iso()),
            )
        return summary

    def replace_session_ledger(
        self,
        session_id: int,
        intervals,
        *,
        sync_activity_segments: bool = False,
        source_camera_ids: list[str] | tuple[str, ...] | None = None,
    ) -> None:
        """Persist the controller's non-overlapping ledger for one active session.

        Replacing only the selected session keeps provisional reconciliation
        exact without rewriting historical sessions. Final synchronization also
        keeps existing report screens backward compatible.
        """
        rows = list(intervals)
        sources_json = json.dumps(sorted(set(source_camera_ids or [])), separators=(",", ":"))
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM session_interval_ledger WHERE session_id = ?", (session_id,))
            conn.executemany(
                """
                INSERT INTO session_interval_ledger (
                    session_id, sequence_no, started_at, ended_at,
                    duration_seconds, accounting_category, presence_state,
                    decision_reason, temporary_track_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        session_id,
                        sequence,
                        interval.start_timestamp,
                        interval.end_timestamp,
                        max(0.0, float(interval.duration_seconds)),
                        interval.accounting_category.value,
                        interval.presence_state,
                        interval.decision_reason,
                        interval.temporary_track_id,
                    )
                    for sequence, interval in enumerate(rows)
                ],
            )
            if not sync_activity_segments:
                return
            conn.execute("DELETE FROM session_activity_segments WHERE session_id = ?", (session_id,))
            for interval in rows:
                category = interval.accounting_category.value
                credited = category == "credited"
                activity = {
                    "credited": "PRESENCE_CONFIRMED",
                    "provisional": "PRESENCE_PROVISIONAL",
                    "waiting_for_initial_presence": "WAITING_FOR_PRESENCE",
                    "confirmed_absence": "STUDENT_ABSENT",
                    "return_confirmation": "RETURN_CONFIRMATION",
                    "manual_pause": "MANUAL_BREAK",
                    "camera_interruption": "CAMERA_UNAVAILABLE",
                    "stale_observation": "STALE_OBSERVATION",
                    "unresolved_tracking_uncertainty": "TRACKING_UNCERTAINTY",
                    "phone_use": "SMARTPHONE_INTERACTION_LIKELY",
                    "unconfirmed_presence": "UNCONFIRMED_PRESENCE",
                }.get(category, "OTHER_NON_CREDIT")
                if credited and getattr(interval, "activity", ""):
                    activity = interval.activity
                conn.execute(
                    """
                    INSERT INTO session_activity_segments (
                        session_id, started_at, ended_at, duration_seconds,
                        primary_activity, evidence_quality, credited,
                        non_credit_reason, source_camera_ids_json,
                        classification_timestamp, evidence_tags_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        session_id,
                        interval.start_timestamp,
                        interval.end_timestamp,
                        max(0.0, float(interval.duration_seconds)),
                        activity,
                        1.0 if credited else 0.0,
                        1 if credited else 0,
                        "" if credited else category,
                        sources_json,
                        interval.end_timestamp,
                        json.dumps([interval.presence_state], separators=(",", ":")),
                    ),
                )

    def list_session_ledger(self, session_id: int) -> list[dict[str, object]]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM session_interval_ledger WHERE session_id = ? ORDER BY sequence_no",
                (session_id,),
            ).fetchall()
        return [dict(row) for row in rows]


class ProgressResetRepository:
    """Atomic, parent-only-by-caller progress invalidation with immutable audit rows."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def reset_session(self, student_id: int, session_id: int, reason: str = "") -> ParentResetEvent:
        reset_uid = str(uuid.uuid4())
        with self.db.transaction() as conn:
            session = conn.execute("SELECT * FROM study_sessions WHERE id = ? AND student_id = ?", (session_id, student_id)).fetchone()
            if not session:
                raise ValueError("Selected session does not belong to the selected student")
            if session["status"] in (SessionStatus.ACTIVE.value, SessionStatus.PAUSED.value):
                raise ValueError("An active session must be finalized before reset")
            if bool(session["contribution_invalidated"]):
                raise ValueError("This session contribution is already reset")
            task = conn.execute("SELECT * FROM daily_tasks WHERE id = ? AND student_id = ?", (session["daily_task_id"], student_id)).fetchone()
            if not task:
                raise ValueError("Daily task not found")
            previous = int(task["credited_seconds"])
            expected = max(0, previous - int(session["effective_contribution_seconds"]))
            conn.execute("UPDATE study_sessions SET effective_contribution_seconds = 0, contribution_invalidated = 1, reset_status = 'RESET_BY_PARENT' WHERE id = ?", (session_id,))
            new_progress = self._recalculate_task(conn, task["id"], increment_revision=True, target_progress=expected)
            self._insert_reset(conn, reset_uid, student_id, "SESSION", task["task_date"], str(session_id), previous, new_progress, task["required_seconds"], task["required_seconds"], reason)
        return self.get_by_uid(reset_uid)

    def reset_day(self, student_id: int, task_date: str, reason: str = "", new_required_seconds: int | None = None) -> ParentResetEvent:
        reset_uid = str(uuid.uuid4())
        with self.db.transaction() as conn:
            active = conn.execute("SELECT 1 FROM study_sessions s JOIN daily_tasks t ON t.id=s.daily_task_id WHERE t.student_id=? AND t.task_date=? AND s.status IN (?,?) LIMIT 1", (student_id, task_date, SessionStatus.ACTIVE.value, SessionStatus.PAUSED.value)).fetchone()
            if active:
                raise ValueError("An active session must be finalized before reset")
            task = conn.execute("SELECT * FROM daily_tasks WHERE student_id = ? AND task_date = ?", (student_id, task_date)).fetchone()
            if not task:
                raise ValueError("Daily task not found")
            sessions = conn.execute("SELECT id FROM study_sessions WHERE daily_task_id = ? AND contribution_invalidated = 0 AND effective_contribution_seconds > 0", (task["id"],)).fetchall()
            if not sessions and new_required_seconds is None:
                raise ValueError("Daily effective progress is already zero")
            previous = int(task["credited_seconds"]); old_goal = int(task["required_seconds"])
            ids = [str(row["id"]) for row in sessions]
            conn.execute("UPDATE study_sessions SET effective_contribution_seconds=0, contribution_invalidated=1, reset_status='RESET_BY_PARENT' WHERE daily_task_id=? AND contribution_invalidated=0", (task["id"],))
            goal = old_goal if new_required_seconds is None else max(0, int(new_required_seconds))
            is_rest = goal == 0
            status = TaskStatus.REST_DAY.value if is_rest else TaskStatus.NOT_STARTED.value
            conn.execute("UPDATE daily_tasks SET required_seconds=?, credited_seconds=0, manual_effective_adjustment_seconds=0, status=?, is_rest_day=?, completed_at=NULL, completion_notified=0, completion_revision=completion_revision+1, updated_at=? WHERE id=?", (goal, status, 1 if is_rest else 0, now_iso(), task["id"]))
            if new_required_seconds is not None:
                conn.execute("INSERT INTO schedule_overrides (student_id, task_date, required_minutes, is_rest_day, note, created_at) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(student_id, task_date) DO UPDATE SET required_minutes=excluded.required_minutes, is_rest_day=excluded.is_rest_day, note=excluded.note", (student_id, task_date, int(round(goal/60)), 1 if is_rest else 0, "Parent reset goal override", now_iso()))
            self._insert_reset(conn, reset_uid, student_id, "DAY_AND_GOAL" if new_required_seconds is not None else "DAY", task_date, ",".join(ids), previous, 0, old_goal, goal, reason)
        return self.get_by_uid(reset_uid)

    @staticmethod
    def _recalculate_task(conn, task_id: int, increment_revision: bool, target_progress: int | None = None) -> int:
        task = conn.execute("SELECT * FROM daily_tasks WHERE id=?", (task_id,)).fetchone()
        total = max(0, int(target_progress)) if target_progress is not None else int(conn.execute("SELECT COALESCE(SUM(effective_contribution_seconds),0) AS total FROM study_sessions WHERE daily_task_id=?", (task_id,)).fetchone()["total"])
        status = TaskStatus.COMPLETED.value if task["required_seconds"] > 0 and total >= task["required_seconds"] else (TaskStatus.IN_PROGRESS.value if total > 0 else TaskStatus.NOT_STARTED.value)
        conn.execute("UPDATE daily_tasks SET credited_seconds=?, status=?, completed_at=CASE WHEN ?=? THEN completed_at ELSE NULL END, completion_notified=CASE WHEN ?=? THEN completion_notified ELSE 0 END, completion_revision=completion_revision+?, updated_at=? WHERE id=?", (total, status, status, TaskStatus.COMPLETED.value, status, TaskStatus.COMPLETED.value, 1 if increment_revision else 0, now_iso(), task_id))
        return total

    @staticmethod
    def _insert_reset(conn, uid: str, student_id: int, reset_type: str, affected_date: str, session_ids: str, previous: int, new: int, old_goal: int, new_goal: int, reason: str) -> None:
        conn.execute("INSERT INTO parent_reset_events (reset_uid, student_id, reset_type, affected_date, affected_session_ids, previous_effective_progress, new_effective_progress, previous_goal, new_goal, reason, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (uid, student_id, reset_type, affected_date, session_ids, previous, new, old_goal, new_goal, reason.strip(), now_iso()))

    def get_by_uid(self, uid: str) -> ParentResetEvent:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM parent_reset_events WHERE reset_uid=?", (uid,)).fetchone()
        if not row:
            raise ValueError("Reset event not found")
        return self._row(row)

    def list_for_student(self, student_id: int, limit: int = 100) -> list[ParentResetEvent]:
        with self.db.read() as conn:
            rows = conn.execute("SELECT * FROM parent_reset_events WHERE student_id=? ORDER BY id DESC LIMIT ?", (student_id, limit)).fetchall()
        return [self._row(row) for row in rows]

    @staticmethod
    def _row(row) -> ParentResetEvent:
        return ParentResetEvent(row["id"], row["reset_uid"], row["student_id"], row["reset_type"], row["affected_date"], row["affected_session_ids"], row["previous_effective_progress"], row["new_effective_progress"], row["previous_goal"], row["new_goal"], row["reason"], row["created_at"])


class NotificationRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    @staticmethod
    def _row_to_record(r) -> NotificationRecord:
        return NotificationRecord(
            id=r["id"],
            student_id=r["student_id"],
            daily_task_id=r["daily_task_id"],
            channel=r["channel"],
            recipient=r["recipient"],
            subject=r["subject"],
            body=r["body"],
            status=r["status"],
            error_message=r["error_message"],
            created_at=r["created_at"],
            updated_at=r["updated_at"],
        )

    def create(
        self,
        student_id: int,
        daily_task_id: Optional[int],
        channel: str,
        recipient: str,
        subject: str,
        body: str,
        status: str,
        error_message: str = "",
    ) -> NotificationRecord:
        ts = now_iso()
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO notification_history (
                    student_id, daily_task_id, channel, recipient,
                    subject, body, status, error_message, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (student_id, daily_task_id, channel, recipient, subject, body, status, error_message, ts, ts),
            )
            nid = int(cur.lastrowid)
        rec = self.get_by_id(nid)
        assert rec is not None
        return rec

    def get_by_id(self, notification_id: int) -> Optional[NotificationRecord]:
        with self.db.read() as conn:
            r = conn.execute(
                "SELECT * FROM notification_history WHERE id = ?", (notification_id,)
            ).fetchone()
        return self._row_to_record(r) if r else None

    def update_status(self, notification_id: int, status: str, error_message: str = "") -> None:
        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE notification_history
                SET status = ?, error_message = ?, updated_at = ?
                WHERE id = ?
                """,
                (status, error_message, now_iso(), notification_id),
            )

    def list_recent(self, limit: int = 50) -> list[NotificationRecord]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM notification_history ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._row_to_record(r) for r in rows]


class AuditLogRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def log(self, action: str, details: str = "") -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO administrative_audit_log (action, details, created_at) VALUES (?, ?, ?)",
                (action, details, now_iso()),
            )

    def list_recent(self, limit: int = 100) -> list[AuditLogEntry]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM administrative_audit_log ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            AuditLogEntry(
                id=r["id"],
                action=r["action"],
                details=r["details"],
                created_at=r["created_at"],
            )
            for r in rows
        ]
