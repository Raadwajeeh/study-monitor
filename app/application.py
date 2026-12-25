"""Application bootstrap, dependency wiring, and first-launch setup coordinator."""

from __future__ import annotations

import logging
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from app.config import APP_NAME, configure_logging
from app.core import usage_metrics
from app.core.authentication import ParentAuthManager
from app.core.privacy import DEFAULT_RETENTION_DAYS, PrivacyManager
from app.core.schedule_manager import ScheduleManager
from app.core.task_manager import TaskManager
from app.database.connection import DatabaseManager
from app.database.migrations import initialize_database
from app.database.repositories import (
    ActivityEventRepository,
    ActivityTimelineRepository,
    AuditLogRepository,
    DailyTaskRepository,
    NotificationRepository,
    ParentAuthRepository,
    ProgressResetRepository,
    ScheduleRepository,
    SettingsRepository,
    StudentRepository,
    StudySessionRepository,
)
from app.localization import get_i18n
from app.services.audio_service import AudioService
from app.services.backup_service import BackupService
from app.services.email_service import CredentialStore
from app.services.notification_service import NotificationService
from app.services.report_service import ReportService
from app.ui.dialogs.first_launch_wizard import FirstLaunchWizard
from app.ui.dialogs.parent_auth_dialog import ParentAuthDialog
from app.ui.dialogs.privacy_dialogs import PrivacyConsentDialog
from app.ui.dialogs.recovery_code_dialog import RecoveryCodeDialog
from app.ui.main_window import MainWindow
from app.ui.themes.theme import build_stylesheet
from app.vision.camera_manager import canonical_camera_key
from app.vision.camera_selection import DEFAULT_ROI, select_camera

logger = logging.getLogger(__name__)


class StudyMonitorApplication:
    """Initializes local storage, services, first-launch wizard, and main window."""

    def __init__(self) -> None:
        configure_logging()
        self.qt_app = QApplication(sys.argv)
        self.qt_app.setApplicationName(APP_NAME)
        self.qt_app.setStyle("Fusion")

        try:
            self.db_manager = DatabaseManager()
            initialize_database(self.db_manager)
        except Exception as exc:
            logger.exception("Failed to initialize SQLite database")
            QMessageBox.critical(
                None,
                "Database Error",
                f"Unable to open or initialize the local SQLite database:\n{exc}",
            )
            raise SystemExit(1)

        # Repositories
        self.settings_repo = SettingsRepository(self.db_manager)
        self.student_repo = StudentRepository(self.db_manager)
        self.parent_auth_repo = ParentAuthRepository(self.db_manager)
        self.schedule_repo = ScheduleRepository(self.db_manager)
        self.task_repo = DailyTaskRepository(self.db_manager)
        self.session_repo = StudySessionRepository(self.db_manager)
        self.event_repo = ActivityEventRepository(self.db_manager)
        self.timeline_repo = ActivityTimelineRepository(self.db_manager)
        self.reset_repo = ProgressResetRepository(self.db_manager)
        self.notif_repo = NotificationRepository(self.db_manager)
        self.audit_repo = AuditLogRepository(self.db_manager)

        # Recover any sessions orphaned by crash/power loss
        recovered = self.session_repo.recover_orphaned_sessions()
        if recovered:
            logger.info("Recovered %d orphaned study session(s) from previous run.", recovered)

        # Core managers & services
        self.auth_manager = ParentAuthManager(self.parent_auth_repo, self.audit_repo, self.settings_repo)
        self.schedule_manager = ScheduleManager(self.schedule_repo, self.audit_repo)
        self.task_manager = TaskManager(self.task_repo, self.schedule_manager, self.audit_repo)
        self.credential_store = CredentialStore()
        self.audio_service = AudioService(bool(self.settings_repo.get("sounds_enabled", True)))
        self.notification_service = NotificationService(
            self.settings_repo, self.notif_repo, self.task_repo, self.credential_store
        )
        self.report_service = ReportService(self.task_repo, self.session_repo, self.timeline_repo, self.reset_repo, self.event_repo)
        self.backup_service = BackupService(self.db_manager)
        self.privacy = PrivacyManager(self.db_manager, self.settings_repo, self.audit_repo)

        self.main_window: MainWindow | None = None

    def run(self) -> int:
        if not self._ensure_first_launch_completed():
            return 0

        self._launch_main_window()
        return self.qt_app.exec()

    def _ensure_first_launch_completed(self) -> bool:
        student = self.student_repo.get_active_student()
        if student is not None and self.auth_manager.is_configured():
            return self._ensure_privacy_consent()

        self.qt_app.setStyleSheet(build_stylesheet("light"))
        wizard = FirstLaunchWizard()
        if wizard.exec() != FirstLaunchWizard.DialogCode.Accepted or wizard.result_data is None:
            return False

        res = wizard.result_data
        i18n = get_i18n()
        i18n.set_language(res.language)

        student = self.student_repo.create_student(res.student_name, res.avatar_icon)
        self.auth_manager.set_initial_password(res.parent_password)
        self.schedule_manager.save_weekly_schedule(student.id, res.weekly_schedule)

        self.settings_repo.set("language", res.language)
        self.settings_repo.set("theme", "light")
        self.settings_repo.set("camera_configuration", {
            "mode": "single", "indexes": [res.camera_index], "roles": ["front"],
            "resolution": "1280x720", "performance_profile": "balanced",
            "debug_mode": False, "automatic_calibration": True, "calibrated": False,
            "calibrated_cameras": {canonical_camera_key(res.camera_index): False},
            "rois": {canonical_camera_key(res.camera_index): DEFAULT_ROI},
        })
        select_camera(self.settings_repo, res.camera_index)
        self.settings_repo.set("parent_email", res.parent_email)
        self.settings_repo.set("parent_whatsapp", res.parent_whatsapp)
        self.settings_repo.set("whatsapp_enabled", bool(res.parent_whatsapp))
        self.settings_repo.set("email_enabled", False)
        self.settings_repo.set("sounds_enabled", True)
        self.settings_repo.set("show_overlays", True)
        self.privacy.set_retention_days(DEFAULT_RETENTION_DAYS)
        self.privacy.give_consent(res.share_metrics)

        self.task_manager.ensure_today_task(student.id)
        self.qt_app.setLayoutDirection(Qt.LayoutDirection.RightToLeft if i18n.is_rtl else Qt.LayoutDirection.LeftToRight)
        RecoveryCodeDialog(self.auth_manager.create_recovery_code()).exec()
        self.audit_repo.log("first_launch_completed", f"lang={res.language}")
        return True

    def _ensure_privacy_consent(self) -> bool:
        """Installations from before the notice, or after a withdrawal, are asked once."""
        if self.privacy.has_consent():
            return True
        i18n = get_i18n()
        i18n.set_language(str(self.settings_repo.get("language", "en")))
        self.qt_app.setLayoutDirection(Qt.LayoutDirection.RightToLeft if i18n.is_rtl else Qt.LayoutDirection.LeftToRight)
        self.qt_app.setStyleSheet(build_stylesheet(str(self.settings_repo.get("theme", "light")), i18n.is_rtl))
        consent = PrivacyConsentDialog()
        if consent.exec() != PrivacyConsentDialog.DialogCode.Accepted:
            return False
        # The child must not be able to agree in the parent's place.
        if ParentAuthDialog(self.auth_manager).exec() != ParentAuthDialog.DialogCode.Accepted:
            return False
        self.auth_manager.lock()
        self.privacy.give_consent(consent.panel.metrics_allowed())
        return True

    def _launch_main_window(self) -> None:
        usage_metrics.set_allowed(self.privacy.metrics_allowed())
        self.privacy.delete_expired_records()
        self.main_window = MainWindow(
            settings_repo=self.settings_repo,
            student_repo=self.student_repo,
            task_repo=self.task_repo,
            session_repo=self.session_repo,
            event_repo=self.event_repo,
            timeline_repo=self.timeline_repo,
            reset_repo=self.reset_repo,
            notif_repo=self.notif_repo,
            audit_repo=self.audit_repo,
            auth_manager=self.auth_manager,
            schedule_manager=self.schedule_manager,
            task_manager=self.task_manager,
            notification_service=self.notification_service,
            credential_store=self.credential_store,
            audio_service=self.audio_service,
            report_service=self.report_service,
            backup_service=self.backup_service,
            privacy=self.privacy,
        )
        self.main_window.reset_completed.connect(self._handle_app_reset)
        self.main_window.consent_withdrawn.connect(self._handle_app_reset)
        self.main_window.show()

    def _handle_app_reset(self) -> None:
        if self.main_window is not None:
            self.main_window.close()
            self.main_window.deleteLater()
            self.main_window = None
        if self._ensure_first_launch_completed():
            self._launch_main_window()
        else:
            self.qt_app.quit()
