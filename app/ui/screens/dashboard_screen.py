"""Student dashboard: today's task, this week, and the latest sessions."""

from __future__ import annotations

from datetime import date

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QScrollArea, QVBoxLayout, QWidget

from app.core.formatting import format_clock, format_duration_hms, format_long_date
from app.database.models import DailyTask, StudentProfile, StudySession, TaskStatus
from app.localization import tr
from app.services.report_service import WeekSummary
from app.ui.components.widgets import (
    DayBar, DayBars, HeroFrame, Pill, ProgressLine, SessionTable, StatTile, StatusBadge, card, label,
    set_button_icon,
)
from app.ui.themes.theme import ThemePalette


def day_details(day: date, credited: float, required: float, status: TaskStatus) -> str:
    """One sentence about a day, for tooltips and screen readers."""
    if status == TaskStatus.REST_DAY and not credited:
        return f"{format_long_date(day)}: {tr('status.rest_day')}"
    return tr(
        "dashboard.day_details", day=format_long_date(day), credited=format_duration_hms(credited),
        goal=format_duration_hms(required), status=tr(f"status.{status.value.lower()}"),
    )


class DashboardScreen(QWidget):
    """Default screen of Student Mode."""

    start_study_requested = Signal()
    session_report_requested = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        container = QWidget()
        scroll.setWidget(container)
        root = QVBoxLayout(container)
        root.setContentsMargins(28, 24, 28, 28)
        root.setSpacing(16)

        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.welcome_lbl = label("PageTitle")
        self.date_lbl = label("MutedText")
        titles.addWidget(self.welcome_lbl)
        titles.addWidget(self.date_lbl)
        header.addLayout(titles, 1)
        self.privacy_pill = Pill()
        header.addWidget(self.privacy_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(header)

        top = QHBoxLayout()
        top.setSpacing(16)
        top.addWidget(self._build_hero(), 11)
        week_card, week_layout = card()
        self.week_title_lbl = label("SectionTitle")
        self.week_note_lbl = label("MutedText", wrap=True)
        self.week_bars = DayBars()
        week_layout.addWidget(self.week_title_lbl)
        week_layout.addWidget(self.week_note_lbl)
        week_layout.addWidget(self.week_bars, 1)
        top.addWidget(week_card, 9)
        root.addLayout(top)

        tiles = QHBoxLayout()
        tiles.setSpacing(16)
        self.week_tile = StatTile("clock")
        self.days_tile = StatTile("circle-check")
        self.phone_tile = StatTile("smartphone")
        self.absence_tile = StatTile("user-x")
        for tile in (self.week_tile, self.days_tile, self.phone_tile, self.absence_tile):
            tiles.addWidget(tile, 1)
        root.addLayout(tiles)

        sessions_card, sessions_layout = card()
        self.recent_title_lbl = label("SectionTitle")
        self.empty_lbl = label("MutedText", wrap=True)
        self.session_table = SessionTable()
        self.session_table.report_requested.connect(self.session_report_requested)
        sessions_layout.addWidget(self.recent_title_lbl)
        sessions_layout.addWidget(self.empty_lbl)
        sessions_layout.addWidget(self.session_table)
        root.addWidget(sessions_card)
        root.addStretch()

    def _build_hero(self) -> HeroFrame:
        hero = HeroFrame()
        layout = QVBoxLayout(hero)
        layout.setContentsMargins(28, 24, 28, 26)
        layout.setSpacing(6)
        top = QHBoxLayout()
        self.today_title_lbl = label("HeroTitle")
        self.task_badge = StatusBadge()
        top.addWidget(self.today_title_lbl, 1)
        top.addWidget(self.task_badge)
        self.remaining_lbl = label("HeroValue")
        self.remaining_caption_lbl = label("HeroText", wrap=True)
        self.progress_line = ProgressLine(on_hero=True)
        self.progress_lbl = label("HeroText")
        self.start_btn = QPushButton()
        self.start_btn.setObjectName("HeroButton")
        self.start_btn.clicked.connect(self.start_study_requested.emit)
        layout.addLayout(top)
        layout.addStretch()
        layout.addWidget(self.remaining_lbl)
        layout.addWidget(self.remaining_caption_lbl)
        layout.addSpacing(10)
        layout.addWidget(self.progress_line)
        layout.addWidget(self.progress_lbl)
        layout.addSpacing(12)
        layout.addWidget(self.start_btn, 0, Qt.AlignmentFlag.AlignLeading)
        hero.setMinimumHeight(300)
        return hero

    def refresh(
        self,
        student: StudentProfile,
        today_task: DailyTask,
        week_overview: list[dict],
        summary: WeekSummary,
        sessions: list[StudySession],
        palette: ThemePalette,
    ) -> None:
        self.welcome_lbl.setText(tr("dashboard.welcome", name=student.name))
        self.date_lbl.setText(format_long_date(date.today()))
        self.privacy_pill.show_status(tr("dashboard.camera_off_note"), "neutral", "camera-off", palette)
        self._show_today(today_task, palette)
        self._show_week(week_overview, summary)
        self.recent_title_lbl.setText(tr("dashboard.recent_sessions"))
        self.empty_lbl.setText(tr("dashboard.no_history"))
        self.empty_lbl.setVisible(not sessions)
        self.session_table.setVisible(bool(sessions))
        self.session_table.show_sessions(sessions[:5])

    def _show_today(self, task: DailyTask, palette: ThemePalette) -> None:
        self.today_title_lbl.setText(tr("dashboard.today_task"))
        self.task_badge.set_task_status(task.status, palette)
        resting = task.is_rest_day or task.status == TaskStatus.REST_DAY
        completed = task.status == TaskStatus.COMPLETED
        if completed or resting:
            self.remaining_lbl.setText(format_clock(task.credited_seconds))
            self.remaining_caption_lbl.setText(
                tr("dashboard.task_completed_banner") if completed else tr("dashboard.rest_day_banner")
            )
        else:
            self.remaining_lbl.setText(format_clock(task.remaining_seconds))
            self.remaining_caption_lbl.setText(
                tr("dashboard.reopened_by_parent") if task.completion_revision > 0 else tr("dashboard.remaining_duration")
            )
        # A rest day has no goal, so there is nothing to compare or to start.
        self.remaining_lbl.setVisible(not resting or task.credited_seconds > 0)
        self.progress_line.setVisible(not resting)
        self.progress_lbl.setVisible(not resting)
        self.progress_line.set_percent(task.completion_percentage)
        self.progress_lbl.setText(tr(
            "dashboard.progress_text", credited=format_duration_hms(task.credited_seconds),
            goal=format_duration_hms(task.required_seconds), percent=int(task.completion_percentage),
        ))
        self.start_btn.setVisible(not completed and not resting)
        set_button_icon(self.start_btn, "play", palette.hero_to)
        self.start_btn.setText(tr("dashboard.continue_study") if task.credited_seconds > 0 else tr("dashboard.start_study"))

    def _show_week(self, week_overview: list[dict], summary: WeekSummary) -> None:
        self.week_title_lbl.setText(tr("dashboard.this_week"))
        self.week_note_lbl.setText(tr("dashboard.week_note"))
        self.week_bars.set_days([
            DayBar(
                caption=tr(f"days.short.{entry['day_of_week']}"),
                seconds=entry["credited_seconds"],
                goal_seconds=entry["required_seconds"],
                details=day_details(entry["date"], entry["credited_seconds"], entry["required_seconds"], entry["status"]),
                highlighted=entry["is_today"],
                rest=entry["status"] == TaskStatus.REST_DAY,
            )
            for entry in week_overview[:7]
        ])
        difference = summary.credited_seconds - summary.previous_credited_seconds
        if not summary.previous_credited_seconds:
            comparison = tr("dashboard.no_comparison")
        elif difference == 0:
            comparison = tr("dashboard.same_as_last_week")
        else:
            key = "dashboard.more_than_last_week" if difference > 0 else "dashboard.less_than_last_week"
            comparison = tr(key, duration=format_duration_hms(abs(difference)))
        self.week_tile.update_values(tr("dashboard.week_total"), format_duration_hms(summary.credited_seconds), comparison)
        self.days_tile.update_values(
            tr("reports.completed_days"), f"{summary.completed_days} / {summary.study_days}",
            tr("dashboard.average_per_day", duration=format_duration_hms(summary.avg_daily_credited_seconds)),
        )
        self.phone_tile.update_values(
            tr("dashboard.phone_time"), format_duration_hms(summary.phone_seconds), tr("dashboard.phone_note")
        )
        self.absence_tile.update_values(
            tr("dashboard.absence_time"), format_duration_hms(summary.absence_seconds), tr("dashboard.absence_note")
        )
