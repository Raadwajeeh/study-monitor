"""Study reports: one period at a time, computed from the local database."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QFileDialog, QFormLayout, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from app.core.formatting import format_duration_hms
from app.database.models import StudentProfile, TaskStatus
from app.localization import tr
from app.services.report_service import ReportService
from app.ui.components.session_report_dashboard import activity_rows, show_session_report
from app.ui.components.widgets import (
    BreakdownBars, DayBar, DayBars, SegmentedControl, SessionTable, StatTile, card, label, set_button_icon,
)
from app.ui.screens.dashboard_screen import day_details
from app.ui.themes.theme import current_palette


class ReportsScreen(QWidget):
    """Figures, daily bars, activity breakdown and sessions of the chosen period."""

    PERIODS = ((1, "reports.period_today"), (7, "reports.period_week"), (30, "reports.period_month"))
    MAX_SESSIONS = 60

    def __init__(self, report_service: ReportService, parent=None) -> None:
        super().__init__(parent)
        self.report_service = report_service
        self._student: StudentProfile | None = None
        self._days = 7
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
        header.setSpacing(12)
        self.title_lbl = label("PageTitle")
        self.period_control = SegmentedControl()
        self.period_control.changed.connect(self._change_period)
        self.export_btn = QPushButton()
        self.export_btn.clicked.connect(self._export_summary)
        header.addWidget(self.title_lbl, 1)
        header.addWidget(self.period_control)
        header.addWidget(self.export_btn)
        root.addLayout(header)

        tiles = QGridLayout()
        tiles.setSpacing(16)
        self.total_tile, self.average_tile = StatTile("clock"), StatTile("activity")
        self.days_tile, self.phone_tile = StatTile("circle-check"), StatTile("smartphone")
        for column, tile in enumerate((self.total_tile, self.average_tile, self.days_tile, self.phone_tile)):
            tiles.addWidget(tile, 0, column)
            tiles.setColumnStretch(column, 1)
        root.addLayout(tiles)

        self.days_card, days_layout = card()
        self.days_title_lbl = label("SectionTitle")
        self.days_note_lbl = label("MutedText", wrap=True)
        self.day_bars = DayBars()
        self.day_bars.setMinimumHeight(210)
        days_layout.addWidget(self.days_title_lbl)
        days_layout.addWidget(self.days_note_lbl)
        days_layout.addWidget(self.day_bars)
        root.addWidget(self.days_card)

        body = QHBoxLayout()
        body.setSpacing(16)
        activity_card, activity_layout = card()
        self.activity_title_lbl = label("SectionTitle")
        self.activity_note_lbl = label("MutedText", wrap=True)
        self.activity_bars = BreakdownBars()
        activity_layout.addWidget(self.activity_title_lbl)
        activity_layout.addWidget(self.activity_note_lbl)
        activity_layout.addWidget(self.activity_bars)
        activity_layout.addStretch()
        body.addWidget(activity_card, 3)

        other_card, other_layout = card()
        self.other_title_lbl = label("SectionTitle")
        other_layout.addWidget(self.other_title_lbl)
        form = QFormLayout()
        form.setHorizontalSpacing(24)
        form.setVerticalSpacing(12)
        self._other_rows: dict[str, tuple[QLabel, QLabel]] = {}
        for name in ("absence", "breaks", "uncertain", "resets"):
            caption, value = label("MutedText"), label("Strong")
            self._other_rows[name] = (caption, value)
            form.addRow(caption, value)
        other_layout.addLayout(form)
        other_layout.addStretch()
        body.addWidget(other_card, 2)
        root.addLayout(body)

        sessions_card, sessions_layout = card()
        self.sessions_title_lbl = label("SectionTitle")
        self.sessions_empty_lbl = label("MutedText", wrap=True)
        self.session_table = SessionTable()
        self.session_table.report_requested.connect(self._open_session_report)
        sessions_layout.addWidget(self.sessions_title_lbl)
        sessions_layout.addWidget(self.sessions_empty_lbl)
        sessions_layout.addWidget(self.session_table)
        root.addWidget(sessions_card)
        root.addStretch()

    def refresh(self, student: StudentProfile) -> None:
        self._student = student
        self.title_lbl.setText(tr("reports.title"))
        self.period_control.set_options([(tr(key), days) for days, key in self.PERIODS])
        self.period_control.set_value(self._days)
        self.export_btn.setText(tr("reports.export_report"))
        set_button_icon(self.export_btn, "download", current_palette().text)
        self.days_title_lbl.setText(tr("reports.time_per_day"))
        self.days_note_lbl.setText(tr("dashboard.week_note"))
        self.activity_title_lbl.setText(tr("reports.activity_bars"))
        self.activity_note_lbl.setText(tr("reports.activity_note"))
        self.other_title_lbl.setText(tr("reports.other_time"))
        for name, (caption, _) in self._other_rows.items():
            caption.setText(tr(f"reports.other_{name}"))
        self.sessions_title_lbl.setText(tr("reports.sessions"))
        self.sessions_empty_lbl.setText(tr("reports.no_sessions"))
        self._show_period()

    def _change_period(self, days: int) -> None:
        self._days = int(days)
        self._show_period()

    def _show_period(self) -> None:
        if self._student is None:
            return
        overview = self.report_service.get_overview(self._student.id, self._days, "")
        self.total_tile.update_values(
            tr("reports.total_time"), format_duration_hms(overview.total_credited_seconds),
            tr("reports.of_goal", goal=format_duration_hms(overview.total_required_seconds)),
        )
        self.average_tile.update_values(tr("reports.avg_daily"), format_duration_hms(overview.avg_daily_credited_seconds))
        self.days_tile.update_values(
            tr("reports.completed_days"), f"{overview.completed_days} / {overview.study_days}",
            f"{overview.completion_rate_percent:.0f}%",
        )
        self.phone_tile.update_values(
            tr("dashboard.phone_time"), format_duration_hms(overview.phone_seconds), tr("dashboard.phone_note")
        )
        # A single day needs no chart; its tiles already hold the figures.
        self.days_card.setVisible(self._days > 1)
        if self._days > 1:
            self._show_days()
        activity = overview.activity_seconds or {}
        self.activity_bars.set_rows(activity_rows(activity), tr("reports.no_activity"))
        for name, text in (
            ("absence", format_duration_hms(overview.absence_seconds)),
            ("breaks", format_duration_hms(overview.manual_break_seconds)),
            ("uncertain", format_duration_hms(activity.get("UNCERTAIN_ACTIVITY", 0))),
            ("resets", str(overview.reset_days)),
        ):
            self._other_rows[name][1].setText(text)
        sessions = self.report_service.list_sessions_for_period(self._student.id, self._days)[:self.MAX_SESSIONS]
        self.sessions_empty_lbl.setVisible(not sessions)
        self.session_table.setVisible(bool(sessions))
        self.session_table.show_sessions(sessions)

    def _show_days(self) -> None:
        days = self.report_service.list_days(self._student.id, self._days)
        self.day_bars.set_days([
            DayBar(
                caption=tr(f"days.short.{day.weekday()}") if self._days <= 7 else f"{day.day}/{day.month}",
                seconds=task.credited_seconds if task else 0,
                goal_seconds=task.required_seconds if task else 0,
                details=day_details(
                    day, task.credited_seconds if task else 0, task.required_seconds if task else 0,
                    task.status if task else TaskStatus.NOT_STARTED,
                ),
                highlighted=index == len(days) - 1,
                rest=bool(task and task.is_rest_day),
            )
            for index, (day, task) in enumerate(days)
        ])

    def _open_session_report(self, session_id: int) -> None:
        show_session_report(self.report_service.get_session_report(session_id), self)

    def _export_summary(self) -> None:
        if self._student is None:
            return
        file_path, _ = QFileDialog.getSaveFileName(
            self, tr("reports.export_report"), str(Path.home() / "study_summary_report.csv"), "CSV (*.csv)",
        )
        if not file_path:
            return
        saved = self.report_service.export_summary_csv(self._student.id, Path(file_path))
        QMessageBox.information(self, tr("common.success"), tr("history.export_success", path=str(saved)))
