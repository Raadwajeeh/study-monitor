"""Study history statistics, overview aggregation, and CSV export."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from app.database.models import ActivitySegment, DailyTask, StudySession, TaskStatus
from app.database.repositories import ActivityEventRepository, ActivityTimelineRepository, DailyTaskRepository, ProgressResetRepository, StudySessionRepository
from app.localization import tr


# Reasons written by the V2 ledger next to those of historical V1 sessions.
ABSENCE_REASONS = frozenset({"confirmed_absence", "student_not_visible"})
PENDING_ABSENCE_REASONS = frozenset({"confirming_absence"})
CAMERA_REASONS = frozenset({"camera_interruption", "stale_observation", "no_fresh_camera_observation", "no_healthy_camera"})
PREPARATION_REASONS = frozenset({
    "waiting_for_initial_presence", "preparation", "confirming_student_presence", "confirming_study_area", "eligibility_pending",
})
PHONE_REASONS = frozenset({"phone_use", "confirmed_phone_interaction"})
PHONE_ACTIVITIES = frozenset({"PROBABLE_PHONE_USE", "SMARTPHONE_INTERACTION_LIKELY"})
# Older sessions stored PROBABLE_* labels, newer ones store *_LIKELY.
ACTIVITY_LABELS = {
    "WRITING": ("WRITING_LIKELY", "PROBABLE_WRITING"),
    "READING": ("READING_LIKELY", "PROBABLE_READING"),
    "PHONE": tuple(sorted(PHONE_ACTIVITIES)),
}


def plain_cell(text: str) -> str:
    """Keep a spreadsheet from running free text as a formula."""
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


def activity_seconds(totals, kind: str) -> float:
    """Add up one kind of activity over the old and the new label."""
    return sum(totals.get(label, 0) for label in ACTIVITY_LABELS[kind])


def count_episodes(segments: list[ActivitySegment], reasons: frozenset[str]) -> int:
    """Count uninterrupted runs, because one absence can span several rows."""
    return sum(
        1 for index, segment in enumerate(segments)
        if segment.non_credit_reason in reasons
        and (index == 0 or segments[index - 1].non_credit_reason not in reasons)
    )


def count_returns(segments: list[ActivitySegment]) -> int:
    """Count absences that were followed by credited time."""
    returns, absent = 0, False
    for segment in segments:
        if segment.non_credit_reason in ABSENCE_REASONS:
            absent = True
        elif segment.credited and absent:
            returns, absent = returns + 1, False
    return returns


def sum_seconds(segments: list[ActivitySegment], reasons: frozenset[str]) -> float:
    return sum(segment.duration_seconds for segment in segments if segment.non_credit_reason in reasons)


@dataclass
class PeriodOverview:
    label: str
    total_days: int
    study_days: int
    completed_days: int
    total_required_seconds: int
    total_credited_seconds: int
    avg_daily_credited_seconds: int
    completion_rate_percent: float
    activity_seconds: dict[str, float] | None = None
    absence_seconds: float = 0.0
    manual_break_seconds: float = 0.0
    reset_days: int = 0
    phone_seconds: float = 0.0


@dataclass
class WeekSummary:
    """This week up to today, next to the same weekdays of last week."""

    credited_seconds: int
    previous_credited_seconds: int
    completed_days: int
    study_days: int
    avg_daily_credited_seconds: int
    phone_seconds: float
    absence_seconds: float


@dataclass
class SessionReport:
    session: StudySession
    task: DailyTask
    segments: list[ActivitySegment]
    activity_seconds: dict[str, float]
    credited_activity_seconds: dict[str, float]
    credited_seconds: float
    non_credited_seconds: float
    departure_count: int
    manual_break_count: int
    camera_interruption_count: int
    study_area_interruption_count: int
    absence_seconds: int
    manual_break_seconds: int
    technical_interruption_seconds: int
    study_area_interruption_seconds: int
    preparation_seconds: int
    summary: str
    analytics_available: bool
    return_count: int = 0
    interval_elapsed_seconds: float = 0.0
    reconciliation_delta_seconds: float = 0.0
    goal_completion_percent: float = 0.0
    face_body_interruption_seconds: int = 0
    study_material_interruption_seconds: int = 0
    phone_interaction_seconds: int = 0
    prompt_count: int = 0
    prompt_response_count: int = 0
    prompt_timeout_count: int = 0
    laptop_interaction_seconds: int = 0
    tablet_interaction_seconds: int = 0


class ReportService:
    """Computes daily, weekly, and monthly summaries from local SQLite tasks."""

    def __init__(self, task_repo: DailyTaskRepository, session_repo: StudySessionRepository, timeline_repo: ActivityTimelineRepository, reset_repo: ProgressResetRepository, event_repo: ActivityEventRepository | None = None) -> None:
        self.task_repo = task_repo
        self.session_repo = session_repo
        self.timeline_repo = timeline_repo
        self.reset_repo = reset_repo
        self.event_repo = event_repo

    def get_overview(self, student_id: int, days: int, label: str) -> PeriodOverview:
        end = date.today()
        start = end - timedelta(days=max(0, days - 1))
        tasks = self.task_repo.list_between(student_id, start.isoformat(), end.isoformat())

        study_tasks = [t for t in tasks if not t.is_rest_day]
        completed = [t for t in study_tasks if t.status == TaskStatus.COMPLETED]
        tot_req = sum(t.required_seconds for t in study_tasks)
        tot_cred = sum(t.credited_seconds for t in tasks)
        avg_cred = int(tot_cred / len(study_tasks)) if study_tasks else 0
        rate = (len(completed) / len(study_tasks) * 100.0) if study_tasks else 0.0
        activity: dict[str, float] = {}
        absence = 0.0; breaks = 0.0; phone = 0.0
        for task in tasks:
            for session in self.session_repo.list_for_task(task.id):
                for segment in self.timeline_repo.list_for_session(session.id):
                    if segment.credited:
                        activity[segment.primary_activity] = activity.get(segment.primary_activity, 0.0) + segment.duration_seconds
                    if segment.non_credit_reason in ABSENCE_REASONS: absence += segment.duration_seconds
                    # Phone use normally stops the timer, so credited time alone would hide it.
                    if segment.non_credit_reason in PHONE_REASONS or segment.primary_activity in PHONE_ACTIVITIES: phone += segment.duration_seconds
                    if segment.primary_activity == "MANUAL_BREAK": breaks += segment.duration_seconds
        reset_days = len({event.affected_date for event in self.reset_repo.list_for_student(student_id, 500) if start.isoformat() <= event.affected_date <= end.isoformat()})

        return PeriodOverview(
            label=label,
            total_days=len(tasks),
            study_days=len(study_tasks),
            completed_days=len(completed),
            total_required_seconds=tot_req,
            total_credited_seconds=tot_cred,
            avg_daily_credited_seconds=avg_cred,
            completion_rate_percent=rate,
            activity_seconds=activity,
            absence_seconds=absence,
            manual_break_seconds=breaks,
            reset_days=reset_days,
            phone_seconds=phone,
        )

    def get_week_summary(self, student_id: int) -> WeekSummary:
        today = date.today()
        week = self.get_overview(student_id, today.weekday() + 1, "")
        monday = today - timedelta(days=today.weekday())
        previous = self.task_repo.list_between(
            student_id, (monday - timedelta(days=7)).isoformat(), (today - timedelta(days=7)).isoformat()
        )
        return WeekSummary(
            credited_seconds=week.total_credited_seconds,
            previous_credited_seconds=sum(task.credited_seconds for task in previous),
            completed_days=week.completed_days,
            study_days=week.study_days,
            avg_daily_credited_seconds=week.avg_daily_credited_seconds,
            phone_seconds=week.phone_seconds,
            absence_seconds=week.absence_seconds,
        )

    def list_days(self, student_id: int, days: int) -> list[tuple[date, DailyTask | None]]:
        """Every day of the period, also those without a record, oldest first."""
        today = date.today()
        first = today - timedelta(days=days - 1)
        tasks = {task.task_date: task for task in self.task_repo.list_between(student_id, first.isoformat(), today.isoformat())}
        dates = [first + timedelta(days=offset) for offset in range(days)]
        return [(day, tasks.get(day.isoformat())) for day in dates]

    def get_session_report(self, session_id: int) -> SessionReport:
        session = self.session_repo.get_by_id(session_id)
        if session is None:
            raise ValueError("Session not found")
        task = self.task_repo.get_by_id(session.daily_task_id)
        if task is None:
            raise ValueError("Daily task not found")
        segments = self.timeline_repo.list_for_session(session_id)
        totals: dict[str, float] = {}; credited_totals: dict[str, float] = {}
        for segment in segments:
            totals[segment.primary_activity] = totals.get(segment.primary_activity, 0.0) + segment.duration_seconds
            if segment.credited:
                credited_totals[segment.primary_activity] = credited_totals.get(segment.primary_activity, 0.0) + segment.duration_seconds
        departures = count_episodes(segments, ABSENCE_REASONS)
        manual_breaks = sum(1 for s in segments if s.primary_activity == "MANUAL_BREAK")
        camera_interruptions = count_episodes(segments, CAMERA_REASONS)
        area_interruptions = sum(1 for s in segments if s.non_credit_reason == "study_area_not_visible")
        absence_seconds=int(sum_seconds(segments, ABSENCE_REASONS | PENDING_ABSENCE_REASONS))
        manual_break_seconds=int(sum(s.duration_seconds for s in segments if s.primary_activity=="MANUAL_BREAK"))
        technical_seconds=int(sum_seconds(segments, CAMERA_REASONS))
        area_seconds=int(sum(s.duration_seconds for s in segments if s.non_credit_reason=="study_area_not_visible"))
        preparation_seconds=int(sum_seconds(segments, PREPARATION_REASONS))
        interval_elapsed = sum(s.duration_seconds for s in segments)
        interval_credited = sum(s.duration_seconds for s in segments if s.credited)
        interval_non_credited = sum(s.duration_seconds for s in segments if not s.credited)
        credited_value = interval_credited if segments else float(session.credited_seconds)
        non_credited = interval_non_credited if segments else float(max(0, session.total_elapsed_seconds - session.credited_seconds))
        returns = count_returns(segments)
        reconciliation_delta = float(session.total_elapsed_seconds) - interval_elapsed if segments else 0.0
        goal = session.required_seconds_snapshot or task.required_seconds
        goal_pct = min(100.0, credited_value / goal * 100.0) if goal > 0 else 0.0
        summary = self._build_local_summary(session, credited_totals, departures)
        face_body_seconds=int(sum(s.duration_seconds for s in segments if s.non_credit_reason in ("face_not_observable","body_not_observable","face_body_not_associated")))
        material_seconds=int(sum(s.duration_seconds for s in segments if s.non_credit_reason in ("primary_study_material_not_visible","study_material_not_associated","confirming_study_material")))
        phone_seconds=int(sum(s.duration_seconds for s in segments if s.non_credit_reason in PHONE_REASONS or s.primary_activity in PHONE_ACTIVITIES))
        laptop_seconds=int(sum(s.duration_seconds for s in segments if s.primary_activity in ("PROBABLE_KEYBOARD_USE","KEYBOARD_INTERACTION_LIKELY")))
        tablet_seconds=int(sum(s.duration_seconds for s in segments if s.primary_activity in ("PROBABLE_TABLET_USE","TABLET_INTERACTION_LIKELY")))
        events=self.event_repo.list_for_session(session_id,1000) if self.event_repo else []
        prompts=sum(e.state=="PRESENCE_PROMPT_SHOWN" for e in events); responses=sum(e.state=="PRESENCE_PROMPT_RESPONSE" for e in events); timeouts=sum(e.state=="PRESENCE_PROMPT_TIMEOUT" for e in events)
        return SessionReport(session, task, segments, totals, credited_totals, credited_value, non_credited, departures, manual_breaks, camera_interruptions, area_interruptions, absence_seconds, manual_break_seconds, technical_seconds, area_seconds, preparation_seconds, summary, bool(segments), returns, interval_elapsed, reconciliation_delta, goal_pct, face_body_seconds, material_seconds, phone_seconds, prompts, responses, timeouts, laptop_seconds, tablet_seconds)

    def list_sessions_for_period(self, student_id: int, days: int) -> list[StudySession]:
        end = date.today()
        start = end - timedelta(days=max(0, days - 1))
        sessions: list[StudySession] = []
        for task in self.task_repo.list_between(student_id,start.isoformat(),end.isoformat()):
            sessions.extend(self.session_repo.list_for_task(task.id))
        return sorted(sessions,key=lambda item:item.started_at,reverse=True)

    @staticmethod
    def _build_local_summary(session: StudySession, totals: dict[str, float], departures: int) -> str:
        if not totals:
            return tr("reports.analytics_unavailable")
        visible = {key: value for key, value in totals.items() if key not in ("STUDENT_ABSENT", "CAMERA_UNAVAILABLE", "MANUAL_BREAK")}
        most = max(visible, key=visible.get) if visible else "UNCERTAIN_ACTIVITY"
        reading = int((activity_seconds(totals, "READING")) // 60)
        writing = int((activity_seconds(totals, "WRITING")) // 60)
        return tr("reports.session_summary",elapsed=session.total_elapsed_seconds//60,credited=session.credited_seconds//60,activity=tr(f"activity.{most}"),reading=reading,writing=writing,departures=departures)

    def export_history_csv(self, tasks: list[DailyTask], destination: Path) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(
                [
                    "Date",
                    "Status",
                    "Rest Day",
                    "Required Minutes",
                    "Credited Minutes",
                    "Total Session Minutes",
                    "Break Minutes",
                    "Sessions Count",
                    "Completed At",
                    "Estimated Writing Minutes",
                    "Estimated Reading Minutes",
                    "Estimated Page Turning Minutes",
                    "Uncertain Activity Minutes",
                    "Absence Minutes",
                    "Manual Break Minutes",
                    "Reset Sessions",
                    "Notes",
                ]
            )
            for t in tasks:
                activity: dict[str, float] = {}; reset_sessions = 0
                for session in self.session_repo.list_for_task(t.id):
                    if session.contribution_invalidated: reset_sessions += 1
                    for segment in self.timeline_repo.list_for_session(session.id):
                        activity[segment.primary_activity] = activity.get(segment.primary_activity,0.0)+segment.duration_seconds
                writer.writerow(
                    [
                        t.task_date,
                        t.status.value,
                        "Yes" if t.is_rest_day else "No",
                        round(t.required_seconds / 60, 1),
                        round(t.credited_seconds / 60, 1),
                        round(t.total_session_seconds / 60, 1),
                        round(t.break_seconds / 60, 1),
                        t.session_count,
                        t.completed_at or "",
                        round(activity_seconds(activity, "WRITING")/60,1),
                        round(activity_seconds(activity, "READING")/60,1),
                        round((activity.get("PAGE_TURNING_LIKELY",0)+activity.get("PROBABLE_PAGE_TURNING",0))/60,1),
                        round(activity.get("UNCERTAIN_ACTIVITY",0)/60,1),
                        round(activity.get("STUDENT_ABSENT",0)/60,1),
                        round(activity.get("MANUAL_BREAK",0)/60,1),
                        reset_sessions,
                        plain_cell(t.notes),
                    ]
                )
        return destination

    def export_summary_csv(self, student_id: int, destination: Path) -> Path:
        overviews = [
            self.get_overview(student_id, 1, "Today"),
            self.get_overview(student_id, 7, "Last 7 Days"),
            self.get_overview(student_id, 30, "Last 30 Days"),
        ]
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(
                [
                    "Period",
                    "Tracked Days",
                    "Study Days",
                    "Completed Days",
                    "Completion Rate (%)",
                    "Total Required Hours",
                    "Total Credited Hours",
                    "Average Daily Minutes",
                    "Estimated Writing Minutes",
                    "Estimated Reading Minutes",
                    "Estimated Phone Minutes",
                    "Uncertain Minutes",
                    "Absence Minutes",
                    "Manual Break Minutes",
                    "Reset Days",
                ]
            )
            for ov in overviews:
                activity=ov.activity_seconds or {}
                writer.writerow(
                    [
                        ov.label,
                        ov.total_days,
                        ov.study_days,
                        ov.completed_days,
                        f"{ov.completion_rate_percent:.1f}",
                        f"{ov.total_required_seconds / 3600:.2f}",
                        f"{ov.total_credited_seconds / 3600:.2f}",
                        f"{ov.avg_daily_credited_seconds / 60:.1f}",
                        f"{activity_seconds(activity, 'WRITING')/60:.1f}",
                        f"{activity_seconds(activity, 'READING')/60:.1f}",
                        f"{activity_seconds(activity, 'PHONE')/60:.1f}",
                        f"{activity.get('UNCERTAIN_ACTIVITY',0)/60:.1f}",
                        f"{ov.absence_seconds/60:.1f}",
                        f"{ov.manual_break_seconds/60:.1f}",
                        ov.reset_days,
                    ]
                )
        return destination
