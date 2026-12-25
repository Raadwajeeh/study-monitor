"""Shared fixtures: an isolated database and a synthetic student."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractButton, QAbstractSpinBox, QComboBox, QLineEdit, QWidget

from app.core.authentication import ParentAuthManager
from app.core.schedule_manager import ScheduleManager
from app.core.task_manager import TaskManager
from app.database.connection import DatabaseManager
from app.database.migrations import initialize_database
from app.database.repositories import (
    ActivityEventRepository, ActivityTimelineRepository, AuditLogRepository, DailyTaskRepository,
    ParentAuthRepository, ProgressResetRepository, ScheduleRepository, SettingsRepository,
    StudentRepository, StudySessionRepository,
)
from app.services.report_service import ReportService


def unnamed_controls(root: QWidget) -> list[str]:
    """Controls that a screen reader could announce only by their type."""
    labelled = {label.buddy() for label in root.findChildren(QWidget) if hasattr(label, "buddy") and label.buddy()}
    missing = []
    for widget in root.findChildren(QWidget):
        if not isinstance(widget, (QAbstractButton, QAbstractSpinBox, QComboBox, QLineEdit)):
            continue
        if widget.objectName().startswith("qt_") or widget.focusPolicy() == Qt.FocusPolicy.NoFocus:
            continue
        text = widget.text() if isinstance(widget, QAbstractButton) else ""
        if not (text.strip() or widget.accessibleName() or widget in labelled):
            missing.append(f"{type(widget).__name__} {widget.objectName()} in {type(widget.parent()).__name__}")
    return missing


class DatabaseTestCase(unittest.TestCase):
    """Gives every test its own database in a temporary folder."""

    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.db = DatabaseManager(self.folder / "study_monitor.db")
        initialize_database(self.db)
        self.settings = SettingsRepository(self.db)
        self.audit = AuditLogRepository(self.db)
        self.tasks = DailyTaskRepository(self.db)
        self.sessions = StudySessionRepository(self.db)
        self.events = ActivityEventRepository(self.db)
        self.timeline = ActivityTimelineRepository(self.db)
        self.schedule = ScheduleManager(ScheduleRepository(self.db), self.audit)
        self.task_manager = TaskManager(self.tasks, self.schedule, self.audit)
        self.auth = ParentAuthManager(ParentAuthRepository(self.db), self.audit, self.settings)
        self.reports = ReportService(
            self.tasks, self.sessions, self.timeline, ProgressResetRepository(self.db), self.events
        )
        self.student = StudentRepository(self.db).create_student("Test", "book")
        # One hour on every day, so that no test depends on the weekday.
        self.schedule.save_weekly_schedule(self.student.id, {day: (60, False) for day in range(7)})
