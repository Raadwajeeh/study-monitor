"""Domain dataclasses corresponding to local SQLite records."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional


class TaskStatus(str, Enum):
    NOT_STARTED = "NOT_STARTED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    NOT_COMPLETED = "NOT_COMPLETED"
    REST_DAY = "REST_DAY"


class SessionStatus(str, Enum):
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    ENDED = "ENDED"
    COMPLETED = "COMPLETED"
    RECOVERED = "RECOVERED"


@dataclass
class StudentProfile:
    id: int
    name: str
    avatar_icon: str
    is_active: bool
    created_at: str
    updated_at: str


@dataclass
class ParentAuthRecord:
    id: int
    password_hash: str
    failed_attempts: int
    locked_until: Optional[str]
    updated_at: str


@dataclass
class WeeklyScheduleDay:
    id: int
    student_id: int
    day_of_week: int  # 0 = Monday .. 6 = Sunday
    required_minutes: int
    is_rest_day: bool
    updated_at: str


@dataclass
class ScheduleOverride:
    id: int
    student_id: int
    task_date: str  # YYYY-MM-DD
    required_minutes: int
    is_rest_day: bool
    note: str
    created_at: str


@dataclass
class DailyTask:
    id: int
    student_id: int
    task_date: str  # YYYY-MM-DD
    required_seconds: int
    credited_seconds: int
    total_session_seconds: int
    break_seconds: int
    session_count: int
    status: TaskStatus
    is_rest_day: bool
    completed_at: Optional[str]
    completion_notified: bool
    notes: str
    created_at: str
    updated_at: str
    completion_revision: int = 0
    manual_effective_adjustment_seconds: int = 0

    @property
    def remaining_seconds(self) -> int:
        return max(0, self.required_seconds - self.credited_seconds)

    @property
    def completion_percentage(self) -> float:
        if self.required_seconds <= 0:
            return 100.0 if self.status in (TaskStatus.COMPLETED, TaskStatus.REST_DAY) else 0.0
        return min(100.0, (self.credited_seconds / self.required_seconds) * 100.0)


@dataclass
class StudySession:
    id: int
    student_id: int
    daily_task_id: int
    started_at: str
    ended_at: Optional[str]
    credited_seconds: int
    total_elapsed_seconds: int
    break_seconds: int
    status: SessionStatus
    end_reason: str
    last_autosave_at: str
    unverified_seconds: int = 0
    paused_seconds: int = 0
    effective_contribution_seconds: int = 0
    contribution_invalidated: bool = False
    reset_status: str = ""
    required_seconds_snapshot: int = 0


@dataclass
class ActivitySegment:
    id: int
    session_id: int
    started_at: str
    ended_at: str
    duration_seconds: float
    primary_activity: str
    evidence_quality: float
    credited: bool
    non_credit_reason: str
    source_camera_ids: tuple[str, ...] = ()
    classification_timestamp: str = ""
    evidence_tags: tuple[str, ...] = ()


@dataclass
class ParentResetEvent:
    id: int
    reset_uid: str
    student_id: int
    reset_type: str
    affected_date: str
    affected_session_ids: str
    previous_effective_progress: int
    new_effective_progress: int
    previous_goal: int
    new_goal: int
    reason: str
    created_at: str


@dataclass
class ActivityEvent:
    id: int
    session_id: int
    timestamp: str
    state: str
    details: str


@dataclass
class NotificationRecord:
    id: int
    student_id: int
    daily_task_id: Optional[int]
    channel: str  # LOCAL, EMAIL, WHATSAPP
    recipient: str
    subject: str
    body: str
    status: str  # PENDING, SENT, FAILED, PREPARED, OPENED_FOR_MANUAL_SENDING, SHOWN
    error_message: str
    created_at: str
    updated_at: str


@dataclass
class AuditLogEntry:
    id: int
    action: str
    details: str
    created_at: str
