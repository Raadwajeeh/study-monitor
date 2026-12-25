"""Main application window with sidebar navigation, mode management, and safe shutdown."""

from __future__ import annotations

from dataclasses import fields
import logging

from PySide6.QtCore import QLibraryInfo, Qt, QTimer, QTranslator, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.config import DetectionThresholds, upgrade_stored_thresholds
from app.core.authentication import ParentAuthManager
from app.core.privacy import PrivacyManager
from app.core.schedule_manager import ScheduleManager
from app.core.task_manager import TaskManager
from app.database.models import DailyTask
from app.database.repositories import (
    ActivityEventRepository,
    ActivityTimelineRepository,
    AuditLogRepository,
    DailyTaskRepository,
    NotificationRepository,
    ProgressResetRepository,
    SettingsRepository,
    StudentRepository,
    StudySessionRepository,
)
from app.localization import get_i18n, tr
from app.services.audio_service import AudioService
from app.services.backup_service import BackupService
from app.services.email_service import CredentialStore
from app.services.notification_service import NotificationService
from app.services.report_service import ReportService
from app.ui.components.icons import icon_pixmap
from app.ui.components.session_report_dashboard import show_session_report
from app.ui.components.widgets import Avatar, label, set_button_icon
from app.ui.dialogs.completion_dialog import CompletionDialog
from app.ui.dialogs.parent_auth_dialog import ParentAuthDialog
from app.ui.dialogs.recovery_code_dialog import RecoveryCodeDialog
from app.ui.screens.calendar_screen import CalendarScreen
from app.ui.screens.dashboard_screen import DashboardScreen
from app.ui.screens.history_screen import HistoryScreen
from app.ui.screens.parent_dashboard_screen import ParentDashboardScreen
from app.ui.screens.reports_screen import ReportsScreen
from app.ui.screens.settings_screen import SettingsScreen
from app.ui.screens.study_session_screen import StudySessionScreen
from app.ui.themes.theme import ThemePalette, build_stylesheet, get_palette
from app.ui.worker_cleanup import wait_for_lingering_workers
from app.vision.camera_selection import session_camera, study_region
from app.vision.performance_manager import get_performance_profile

logger = logging.getLogger(__name__)


class MainWindow(QMainWindow):
    """Primary desktop window coordinating Student Mode and Parent Mode."""

    reset_completed = Signal()
    consent_withdrawn = Signal()

    NAV_SECTIONS = (
        ("study", ("dashboard", "study_session", "calendar")),
        ("results", ("history", "reports")),
        ("manage", ("settings", "parent_mode")),
    )
    NAV_KEYS = [key for _, keys in NAV_SECTIONS for key in keys]
    NAV_ICONS = {
        "dashboard": "house",
        "study_session": "play",
        "calendar": "calendar-days",
        "history": "history",
        "reports": "chart-column",
        "settings": "settings",
        "parent_mode": "shield-check",
    }

    def __init__(
        self,
        settings_repo: SettingsRepository,
        student_repo: StudentRepository,
        task_repo: DailyTaskRepository,
        session_repo: StudySessionRepository,
        event_repo: ActivityEventRepository,
        timeline_repo: ActivityTimelineRepository,
        reset_repo: ProgressResetRepository,
        notif_repo: NotificationRepository,
        audit_repo: AuditLogRepository,
        auth_manager: ParentAuthManager,
        schedule_manager: ScheduleManager,
        task_manager: TaskManager,
        notification_service: NotificationService,
        credential_store: CredentialStore,
        audio_service: AudioService,
        report_service: ReportService,
        backup_service: BackupService,
        privacy: PrivacyManager,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.settings_repo = settings_repo
        self.student_repo = student_repo
        self.task_repo = task_repo
        self.session_repo = session_repo
        self.event_repo = event_repo
        self.timeline_repo = timeline_repo
        self.reset_repo = reset_repo
        self.notif_repo = notif_repo
        self.audit_repo = audit_repo
        self.auth_manager = auth_manager
        self.schedule_manager = schedule_manager
        self.task_manager = task_manager
        self.notification_service = notification_service
        self.credential_store = credential_store
        self.audio_service = audio_service
        self.report_service = report_service
        self.backup_service = backup_service
        self.privacy = privacy

        self._palette: ThemePalette = get_palette("light")
        self._nav_buttons: dict[str, QPushButton] = {}
        self._current_nav = "dashboard"

        # Parent session inactivity check every 15s
        self._parent_timeout_timer = QTimer(self)
        self._parent_timeout_timer.setInterval(15_000)
        self._parent_timeout_timer.timeout.connect(self._check_parent_timeout)
        self._parent_timeout_timer.start()

        self.setMinimumSize(1080, 720)
        self._qt_texts = QTranslator(self)
        self._build_ui()
        self._connect_signals()
        self.apply_preferences_and_refresh()

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._build_sidebar())

        # Stacked content screens
        self.stack = QStackedWidget()
        self.dashboard_screen = DashboardScreen()
        self.study_session_screen = StudySessionScreen(
            self.session_repo, self.event_repo, self.timeline_repo, self.audio_service
        )
        self.calendar_screen = CalendarScreen(self.task_repo, self.schedule_manager)
        self.history_screen = HistoryScreen(self.task_repo, self.report_service)
        self.reports_screen = ReportsScreen(self.report_service)
        self.settings_screen = SettingsScreen(self.settings_repo)
        self.parent_screen = ParentDashboardScreen(
            auth_manager=self.auth_manager,
            student_repo=self.student_repo,
            settings_repo=self.settings_repo,
            schedule_manager=self.schedule_manager,
            task_manager=self.task_manager,
            task_repo=self.task_repo,
            session_repo=self.session_repo,
            timeline_repo=self.timeline_repo,
            reset_repo=self.reset_repo,
            report_service=self.report_service,
            notif_repo=self.notif_repo,
            audit_repo=self.audit_repo,
            notification_service=self.notification_service,
            credential_store=self.credential_store,
            backup_service=self.backup_service,
            privacy=self.privacy,
        )

        self._screens: dict[str, QWidget] = {
            "dashboard": self.dashboard_screen,
            "study_session": self.study_session_screen,
            "calendar": self.calendar_screen,
            "history": self.history_screen,
            "reports": self.reports_screen,
            "settings": self.settings_screen,
            "parent_mode": self.parent_screen,
        }
        for key in self.NAV_KEYS:
            self.stack.addWidget(self._screens[key])

        root.addWidget(self.stack, 1)

    def _build_sidebar(self) -> QFrame:
        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setFixedWidth(248)
        layout = QVBoxLayout(self.sidebar)
        layout.setContentsMargins(14, 22, 14, 16)
        layout.setSpacing(4)

        brand = QHBoxLayout()
        brand.setContentsMargins(8, 0, 8, 0)
        brand.setSpacing(10)
        self.app_brand_icon = QLabel()
        self.app_brand_lbl = label("SectionTitle")
        brand.addWidget(self.app_brand_icon)
        brand.addWidget(self.app_brand_lbl, 1)
        layout.addLayout(brand)
        layout.addSpacing(14)

        self._nav_captions: dict[str, QLabel] = {}
        for section, keys in self.NAV_SECTIONS:
            caption = label("NavSection")
            self._nav_captions[section] = caption
            layout.addSpacing(10)
            layout.addWidget(caption)
            for key in keys:
                button = QPushButton()
                button.setObjectName("NavButton")
                button.setProperty("active", "false")
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                button.clicked.connect(lambda _=False, k=key: self.navigate_to(k))
                layout.addWidget(button)
                self._nav_buttons[key] = button
        layout.addStretch()

        account = QFrame()
        account.setObjectName("SubCard")
        row = QHBoxLayout(account)
        row.setContentsMargins(10, 10, 8, 10)
        row.setSpacing(10)
        self.avatar = Avatar(40)
        names = QVBoxLayout()
        names.setSpacing(0)
        self.student_name_lbl = label("Strong")
        self.mode_lbl = label("MutedText")
        names.addWidget(self.student_name_lbl)
        names.addWidget(self.mode_lbl)
        self.theme_toggle_btn = QPushButton()
        self.theme_toggle_btn.setObjectName("IconButton")
        self.theme_toggle_btn.clicked.connect(self._toggle_theme)
        row.addWidget(self.avatar)
        row.addLayout(names, 1)
        row.addWidget(self.theme_toggle_btn)
        layout.addWidget(account)
        return self.sidebar

    def _connect_signals(self) -> None:
        self.dashboard_screen.start_study_requested.connect(self._start_or_resume_study)
        self.dashboard_screen.session_report_requested.connect(self._open_session_report)
        self.study_session_screen.session_finished.connect(self._on_session_finished)
        self.study_session_screen.task_completed.connect(self._on_task_completed)
        self.settings_screen.settings_updated.connect(self.apply_preferences_and_refresh)
        self.parent_screen.lock_requested.connect(self._lock_parent_mode)
        self.parent_screen.data_changed.connect(self.refresh_all_screens)
        self.parent_screen.app_reset_requested.connect(self.reset_completed.emit)
        self.parent_screen.consent_withdrawn.connect(self.consent_withdrawn.emit)

        self.notification_service.local_notification_requested.connect(
            self._on_local_notification
        )
        self.notification_service.email_status_updated.connect(
            lambda *_: self.parent_screen.refresh_notification_history()
        )

    def apply_preferences_and_refresh(self) -> None:
        theme = str(self.settings_repo.get("theme", "light"))
        lang = str(self.settings_repo.get("language", "en"))
        sounds_enabled = bool(self.settings_repo.get("sounds_enabled", True))

        i18n = get_i18n()
        i18n.set_language(lang)
        self.audio_service.set_enabled(sounds_enabled)

        app = QApplication.instance()
        if app is not None:
            app.setLayoutDirection(
                Qt.LayoutDirection.RightToLeft if i18n.is_rtl else Qt.LayoutDirection.LeftToRight
            )
            app.setStyleSheet(build_stylesheet(theme, i18n.is_rtl))
            self._load_qt_texts(app, lang)

        self._palette = get_palette(theme)
        self.study_session_screen.apply_theme(self._palette)
        self.retranslate()
        self.refresh_all_screens()

    def _load_qt_texts(self, app: QApplication, language: str) -> None:
        """Translate the buttons that Qt itself supplies, such as Yes and No."""
        app.removeTranslator(self._qt_texts)
        folder = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
        if self._qt_texts.load(f"qtbase_{language}", folder):
            app.installTranslator(self._qt_texts)

    def retranslate(self) -> None:
        self.setWindowTitle(tr("app.name"))
        self.app_brand_lbl.setText(tr("app.name"))
        self.app_brand_lbl.setToolTip(tr("app.tagline"))
        self.app_brand_icon.setPixmap(icon_pixmap("graduation-cap", self._palette.text, 26))
        for section, caption in self._nav_captions.items():
            caption.setText(tr(f"nav.section_{section}"))
        for key, btn in self._nav_buttons.items():
            btn.setText(tr(f"nav.{key}"))
        self._paint_nav_icons()
        dark = self._palette.name == "dark"
        set_button_icon(self.theme_toggle_btn, "sun" if dark else "moon", self._palette.text)
        self.theme_toggle_btn.setToolTip(tr("theme.light") if dark else tr("theme.dark"))
        self.theme_toggle_btn.setAccessibleName(self.theme_toggle_btn.toolTip())
        self.study_session_screen.retranslate()
        self._update_mode_badge()

    def _paint_nav_icons(self) -> None:
        for key, button in self._nav_buttons.items():
            active = button.property("active") == "true"
            set_button_icon(button, self.NAV_ICONS[key], self._palette.on_primary if active else self._palette.text_muted, 19)

    def _update_mode_badge(self) -> None:
        if self.auth_manager.is_unlocked() and self._current_nav == "parent_mode":
            self.mode_lbl.setText(tr("mode.parent_unlocked"))
        else:
            self.mode_lbl.setText(tr("mode.student"))

    def refresh_all_screens(self) -> None:
        student = self.student_repo.get_active_student()
        if student is None:
            return
        self.avatar.set_avatar(student.avatar_icon)
        self.student_name_lbl.setText(student.name)

        today_task = self.task_manager.ensure_today_task(student.id)
        week_overview = self.task_manager.get_current_week_overview(student.id)
        self.dashboard_screen.refresh(
            student, today_task, week_overview, self.report_service.get_week_summary(student.id),
            self.session_repo.list_for_student(student.id, limit=5), self._palette,
        )
        self.calendar_screen.refresh(student, self._palette)
        self.history_screen.refresh(student)
        self.reports_screen.refresh(student)
        self.settings_screen.refresh()
        self.settings_screen.set_session_active(self.study_session_screen.is_session_active())
        if self.auth_manager.is_unlocked():
            self.parent_screen.refresh(student)

    def navigate_to(self, key: str) -> None:
        if key == "parent_mode":
            if self.study_session_screen.is_session_active():
                QMessageBox.information(
                    self,
                    tr("common.info"),
                    tr("session.finish_before_parent_mode"),
                )
                return
            if not self.auth_manager.is_unlocked():
                dlg = ParentAuthDialog(self.auth_manager, self)
                if dlg.exec() != ParentAuthDialog.DialogCode.Accepted:
                    return
            self.auth_manager.refresh_session()
            if not self.auth_manager.has_recovery_code():
                self._offer_recovery_code()

        if key == "study_session" and not self.study_session_screen.is_session_active():
            self._start_or_resume_study()
            return

        self._set_active_nav(key)
        self.refresh_all_screens()

    def _offer_recovery_code(self) -> None:
        """Installations from before recovery codes existed have none yet."""
        answer = QMessageBox.question(self, tr("recovery.title"), tr("recovery.offer"))
        if answer == QMessageBox.StandardButton.Yes:
            RecoveryCodeDialog(self.auth_manager.create_recovery_code(), self).exec()

    def _set_active_nav(self, key: str) -> None:
        if self._current_nav == "parent_mode" and key != "parent_mode":
            # Otherwise the student could open it again without the password.
            self.auth_manager.lock()
        self._current_nav = key
        for k, btn in self._nav_buttons.items():
            btn.setProperty("active", "true" if k == key else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self._paint_nav_icons()
        self.stack.setCurrentWidget(self._screens[key])
        self._update_mode_badge()

    def _load_thresholds(self) -> DetectionThresholds:
        """Combine stored thresholds with the selected performance profile."""
        stored = upgrade_stored_thresholds(self.settings_repo.get("thresholds", {}))
        configuration = self.settings_repo.get("camera_configuration", {}) or {}
        performance = get_performance_profile(str(configuration.get("performance_profile", "balanced")))
        values = {}
        for field in fields(DetectionThresholds):
            if field.name not in stored or stored[field.name] is None:
                continue
            default = getattr(DetectionThresholds(), field.name)
            # Stored JSON may hold integers for float settings.
            values[field.name] = type(default)(stored[field.name]) if default is not None else stored[field.name]
        values.update(inference_fps=performance.inference_fps, preview_fps=performance.preview_fps, performance_profile=performance.name)
        return DetectionThresholds(**values)

    def _start_or_resume_study(self) -> None:
        student = self.student_repo.get_active_student()
        if student is None:
            return
        task = self.task_manager.ensure_today_task(student.id)
        if task.is_rest_day or task.required_seconds <= 0:
            QMessageBox.information(self, tr("common.info"), tr("dashboard.rest_day_banner"))
            return
        if task.status.value == "COMPLETED":
            QMessageBox.information(self, tr("common.info"), tr("dashboard.task_completed_banner"))
            return

        if not self.study_session_screen.is_session_active():
            configuration = self.settings_repo.get("camera_configuration", {}) or {}
            self.study_session_screen.start_session(
                student=student,
                task=task,
                camera=session_camera(self.settings_repo),
                thresholds=self._load_thresholds(),
                show_overlays=bool(self.settings_repo.get("show_overlays", True)),
                palette=self._palette,
                study_region=study_region(self.settings_repo),
                show_details=bool(configuration.get("debug_mode", False)),
            )
        self._set_active_nav("study_session")

    def _open_session_report(self, session_id: int) -> None:
        show_session_report(self.report_service.get_session_report(session_id), self)

    def _on_session_finished(self) -> None:
        self._set_active_nav("dashboard")
        self.refresh_all_screens()

    def _on_task_completed(self, task: DailyTask) -> None:
        student = self.student_repo.get_active_student()
        fresh_task = self.task_repo.get_by_id(task.id) or task
        wa_record = None
        if student is not None:
            wa_record = self.notification_service.notify_task_completed(student, fresh_task)

        wa_phone = str(self.settings_repo.get("parent_whatsapp", ""))
        dlg = CompletionDialog(
            task=fresh_task,
            whatsapp_record=wa_record,
            notification_service=self.notification_service,
            whatsapp_phone=wa_phone,
            parent=self,
        )
        dlg.exec()
        self._set_active_nav("dashboard")
        self.refresh_all_screens()

    def _on_local_notification(self, title: str, _body: str) -> None:
        self.statusBar().showMessage(title, 8000)

    def _lock_parent_mode(self) -> None:
        self.auth_manager.lock()
        if self._current_nav == "parent_mode":
            self._set_active_nav("dashboard")
        self._update_mode_badge()

    def _check_parent_timeout(self) -> None:
        if self._current_nav == "parent_mode" and not self.auth_manager.is_unlocked():
            self._set_active_nav("dashboard")
            QMessageBox.information(self, tr("common.info"), tr("parent.session_expired"))

    def _toggle_theme(self) -> None:
        cur = str(self.settings_repo.get("theme", "light"))
        nxt = "dark" if cur == "light" else "light"
        self.settings_repo.set("theme", nxt)
        self.apply_preferences_and_refresh()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.study_session_screen.is_session_active():
            self.study_session_screen.stop_and_save(reason="application_closed", emit_finished=False)
        wait_for_lingering_workers()
        super().closeEvent(event)
