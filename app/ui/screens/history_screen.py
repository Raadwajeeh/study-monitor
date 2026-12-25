"""Study history: one row per day, with the sessions of the selected day."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QHBoxLayout, QMessageBox, QPushButton, QScrollArea, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from app.core.formatting import format_duration_hms, format_timestamp
from app.database.models import DailyTask, StudentProfile, TaskStatus
from app.database.repositories import DailyTaskRepository
from app.localization import tr
from app.services.report_service import ReportService
from app.ui.components.session_report_dashboard import show_session_report
from app.ui.components.widgets import SessionTable, card, label, prepare_table, set_button_icon, status_item
from app.ui.themes.theme import current_palette


class HistoryScreen(QWidget):
    """Daily study records with a status filter and CSV export."""

    def __init__(self, task_repo: DailyTaskRepository, report_service: ReportService, parent=None) -> None:
        super().__init__(parent)
        self.task_repo = task_repo
        self.report_service = report_service
        self._student: StudentProfile | None = None
        self._filtered_tasks: list[DailyTask] = []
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
        self.filter_combo = QComboBox()
        self.filter_combo.setMinimumWidth(190)
        self.filter_combo.currentIndexChanged.connect(self._apply_filter)
        self.export_btn = QPushButton()
        self.export_btn.clicked.connect(self._export_csv)
        header.addWidget(self.title_lbl, 1)
        header.addWidget(self.filter_combo)
        header.addWidget(self.export_btn)
        root.addLayout(header)

        days_card, days_layout = card()
        self.empty_lbl = label("MutedText", wrap=True)
        self.table = QTableWidget(0, 8)
        prepare_table(self.table)
        self.table.setMinimumHeight(330)
        self.table.itemSelectionChanged.connect(self._show_sessions)
        days_layout.addWidget(self.empty_lbl)
        days_layout.addWidget(self.table)
        root.addWidget(days_card, 1)

        self.sessions_card, sessions_layout = card()
        self.sessions_title_lbl = label("SectionTitle")
        self.sessions_empty_lbl = label("MutedText", wrap=True)
        self.session_table = SessionTable()
        self.session_table.report_requested.connect(self._open_session_report)
        sessions_layout.addWidget(self.sessions_title_lbl)
        sessions_layout.addWidget(self.sessions_empty_lbl)
        sessions_layout.addWidget(self.session_table)
        root.addWidget(self.sessions_card)

    def refresh(self, student: StudentProfile) -> None:
        self._student = student
        self.title_lbl.setText(tr("history.title"))
        self.export_btn.setText(tr("history.export_csv"))
        set_button_icon(self.export_btn, "download", current_palette().text)
        self.empty_lbl.setText(tr("history.empty"))
        self.sessions_empty_lbl.setText(tr("history.no_sessions"))

        chosen = self.filter_combo.currentData()
        self.filter_combo.setAccessibleName(tr("history.filter"))
        self.filter_combo.blockSignals(True)
        self.filter_combo.clear()
        self.filter_combo.addItem(tr("history.filter_all"), "ALL")
        for status in TaskStatus:
            self.filter_combo.addItem(tr(f"status.{status.value.lower()}"), status.value)
        self.filter_combo.setCurrentIndex(max(0, self.filter_combo.findData(chosen)))
        self.filter_combo.blockSignals(False)

        self.table.setHorizontalHeaderLabels([
            tr("history.col_date"), tr("history.col_required"), tr("history.col_credited"), tr("history.col_session_total"),
            tr("history.col_break"), tr("history.col_sessions"), tr("history.col_status"), tr("history.col_completed_at"),
        ])
        self._apply_filter()

    def _apply_filter(self) -> None:
        if self._student is None:
            return
        tasks = self.task_repo.list_all(self._student.id)
        chosen = self.filter_combo.currentData()
        self._filtered_tasks = [task for task in tasks if chosen in (None, "ALL", task.status.value)]
        self.empty_lbl.setVisible(not self._filtered_tasks)
        self.table.setVisible(bool(self._filtered_tasks))
        self.sessions_card.setVisible(bool(self._filtered_tasks))

        self.table.blockSignals(True)
        self.table.setRowCount(len(self._filtered_tasks))
        for row, task in enumerate(self._filtered_tasks):
            day = QTableWidgetItem(task.task_date)
            day.setData(Qt.ItemDataRole.UserRole, task.id)
            self.table.setItem(row, 0, day)
            self.table.setItem(row, 1, QTableWidgetItem(format_duration_hms(task.required_seconds)))
            self.table.setItem(row, 2, QTableWidgetItem(format_duration_hms(task.credited_seconds)))
            self.table.setItem(row, 3, QTableWidgetItem(format_duration_hms(task.total_session_seconds)))
            self.table.setItem(row, 4, QTableWidgetItem(format_duration_hms(task.break_seconds)))
            self.table.setItem(row, 5, QTableWidgetItem(str(task.session_count)))
            self.table.setItem(row, 6, status_item(task.status))
            completed = format_timestamp(task.completed_at)
            self.table.setItem(row, 7, QTableWidgetItem(completed.split(" ")[-1]))
            self.table.item(row, 7).setToolTip(completed)
        self.table.blockSignals(False)
        if self._filtered_tasks:
            self.table.setCurrentCell(0, 0)
            self._show_sessions()

    def _show_sessions(self) -> None:
        item = self.table.item(self.table.currentRow(), 0)
        if item is None:
            return
        sessions = self.report_service.session_repo.list_for_task(int(item.data(Qt.ItemDataRole.UserRole)))
        self.sessions_title_lbl.setText(tr("history.sessions_of_day", day=item.text()))
        self.sessions_empty_lbl.setVisible(not sessions)
        self.session_table.setVisible(bool(sessions))
        self.session_table.show_sessions(sorted(sessions, key=lambda session: session.started_at, reverse=True))

    def _open_session_report(self, session_id: int) -> None:
        show_session_report(self.report_service.get_session_report(session_id), self)

    def _export_csv(self) -> None:
        if not self._filtered_tasks:
            QMessageBox.information(self, tr("common.info"), tr("history.empty"))
            return
        file_path, _ = QFileDialog.getSaveFileName(
            self, tr("history.export_csv"), str(Path.home() / "study_history.csv"), "CSV (*.csv)",
        )
        if not file_path:
            return
        saved = self.report_service.export_history_csv(self._filtered_tasks, Path(file_path))
        QMessageBox.information(self, tr("common.success"), tr("history.export_success", path=str(saved)))
