"""Password-protected Parent Dashboard screen with full administrative controls."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from PySide6.QtCore import QDate, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.config import AVATAR_CHOICES
from app.core.authentication import ParentAuthManager
from app.core import usage_metrics
from app.core.formatting import format_duration_hms, format_timestamp
from app.core.privacy import RETENTION_CHOICES, PrivacyManager
from app.core.schedule_manager import ScheduleManager
from app.core.task_manager import TaskManager
from app.database.models import StudentProfile
from app.database.repositories import (
    AuditLogRepository,
    DailyTaskRepository,
    NotificationRepository,
    ActivityTimelineRepository,
    ProgressResetRepository,
    SettingsRepository,
    StudySessionRepository,
    StudentRepository,
)
from app.localization import tr
from app.services.backup_service import BackupService
from app.services.email_service import CredentialStore, SmtpConfig
from app.services.notification_service import NotificationService
from app.services.report_service import ReportService
from app.ui.components.detection_settings_panel import DetectionSettingsPanel
from app.ui.components.session_report_dashboard import show_session_report
from app.ui.components.icons import icon
from app.ui.components.widgets import AVATAR_ICONS, link_form_labels, prepare_table, set_button_icon
from app.ui.themes.theme import current_palette
from app.ui.dialogs.camera_calibration_dialog import CameraCalibrationDialog
from app.ui.dialogs.privacy_dialogs import LegalTextDialog
from app.ui.dialogs.recovery_code_dialog import RecoveryCodeDialog
from app.vision.camera_manager import canonical_camera_key
from app.vision.camera_selection import DEFAULT_RESOLUTION, DEFAULT_ROI, select_camera


class ParentDashboardScreen(QWidget):
    """Administrative control center protected by Parent Mode authentication."""

    lock_requested = Signal()
    data_changed = Signal()
    app_reset_requested = Signal()
    consent_withdrawn = Signal()

    def __init__(
        self,
        auth_manager: ParentAuthManager,
        student_repo: StudentRepository,
        settings_repo: SettingsRepository,
        schedule_manager: ScheduleManager,
        task_manager: TaskManager,
        task_repo: DailyTaskRepository,
        session_repo: StudySessionRepository,
        timeline_repo: ActivityTimelineRepository,
        reset_repo: ProgressResetRepository,
        report_service: ReportService,
        notif_repo: NotificationRepository,
        audit_repo: AuditLogRepository,
        notification_service: NotificationService,
        credential_store: CredentialStore,
        backup_service: BackupService,
        privacy: PrivacyManager,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.auth_manager = auth_manager
        self.student_repo = student_repo
        self.settings_repo = settings_repo
        self.schedule_manager = schedule_manager
        self.task_manager = task_manager
        self.task_repo = task_repo
        self.session_repo = session_repo
        self.timeline_repo = timeline_repo
        self.reset_repo = reset_repo
        self.report_service = report_service
        self.notif_repo = notif_repo
        self.audit_repo = audit_repo
        self.notification_service = notification_service
        self.credential_store = credential_store
        self.backup_service = backup_service
        self.privacy = privacy

        self._student: StudentProfile | None = None
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 12)
        root.setSpacing(14)

        hdr = QHBoxLayout()
        self.title_lbl = QLabel()
        self.title_lbl.setObjectName("PageTitle")
        hdr.addWidget(self.title_lbl)
        hdr.addStretch()
        self.lock_btn = QPushButton()
        self.lock_btn.setObjectName("DangerButton")
        self.lock_btn.clicked.connect(self.lock_requested.emit)
        hdr.addWidget(self.lock_btn)
        root.addLayout(hdr)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        self._build_overview_tab()
        self._build_schedule_tab()
        self._build_detection_tab()
        self._build_notifications_tab()
        self._build_progress_management_tab()
        self._build_security_tab()
        link_form_labels(self)

    def _build_progress_management_tab(self) -> None:
        scroll = QScrollArea(); scroll.setWidgetResizable(True)
        w = QWidget(); scroll.setWidget(w); lay = QVBoxLayout(w); lay.setContentsMargins(0, 0, 10, 14); lay.setSpacing(16)
        self.reset_notice_lbl = QLabel(); self.reset_notice_lbl.setWordWrap(True); self.reset_notice_lbl.setObjectName("MutedText"); lay.addWidget(self.reset_notice_lbl)
        card = QFrame(); card.setObjectName("Card"); form = QFormLayout(card); form.setContentsMargins(22, 18, 22, 20); form.setHorizontalSpacing(20); form.setVerticalSpacing(12)
        self.reset_date_edit = QDateEdit(QDate.currentDate()); self.reset_date_edit.setCalendarPopup(True); self.reset_date_edit.setDisplayFormat("yyyy-MM-dd"); self.reset_date_edit.dateChanged.connect(self._refresh_progress_management)
        self.reset_session_combo = QComboBox()
        self.reset_reason_edit = QLineEdit()
        self.reset_goal_spin = QSpinBox(); self.reset_goal_spin.setRange(0,1440); self.reset_goal_spin.setSuffix(f" {tr('common.minutes')}")
        self.reset_preview_lbl = QLabel(); self.reset_preview_lbl.setWordWrap(True)
        self.lbl_reset_date=QLabel(); self.lbl_reset_session=QLabel(); self.lbl_reset_reason=QLabel(); self.lbl_reset_goal=QLabel()
        form.addRow(self.lbl_reset_date,self.reset_date_edit); form.addRow(self.lbl_reset_session,self.reset_session_combo); form.addRow(self.lbl_reset_reason,self.reset_reason_edit); form.addRow(self.lbl_reset_goal,self.reset_goal_spin); form.addRow(self.reset_preview_lbl)
        lay.addWidget(card)
        row = QGridLayout(); row.setSpacing(10); self.session_report_btn=QPushButton(tr("parent.open_session_report")); self.session_report_btn.clicked.connect(self._open_selected_session_report); self.reset_session_btn=QPushButton(tr("parent.reset_session")); self.reset_session_btn.clicked.connect(self._reset_selected_session); self.reset_day_btn=QPushButton(tr("parent.reset_day")); self.reset_day_btn.clicked.connect(self._reset_selected_day); self.reset_goal_btn=QPushButton(tr("parent.reset_day_goal")); self.reset_goal_btn.clicked.connect(self._reset_day_and_goal)
        for position, button in enumerate((self.session_report_btn, self.reset_session_btn, self.reset_day_btn, self.reset_goal_btn)): row.addWidget(button, position // 2, position % 2)
        lay.addLayout(row)
        self.reset_history_title=QLabel(); self.reset_history_title.setObjectName("SectionTitle"); lay.addWidget(self.reset_history_title)
        self.reset_history_table=QTableWidget(0,7); prepare_table(self.reset_history_table, row_height=38); self.reset_history_table.setMinimumHeight(240); self.reset_history_table.setHorizontalHeaderLabels([tr("parent.reset_type"),tr("parent.reset_date"),tr("parent.previous_progress"),tr("parent.new_progress"),tr("parent.previous_goal"),tr("parent.new_goal"),tr("parent.reset_timestamp")]); lay.addWidget(self.reset_history_table)
        self.tabs.addTab(scroll,tr("parent.tab_progress"))

    # ------------------------------------------------------------------ Tab 1
    def _build_overview_tab(self) -> None:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        w = QWidget()
        scroll.setWidget(w)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 10, 14)
        lay.setSpacing(16)

        # Student Profile edit
        prof_card = QFrame()
        prof_card.setObjectName("Card")
        pl = QVBoxLayout(prof_card)
        pl.setContentsMargins(22, 18, 22, 20)
        pl.setSpacing(12)
        self.prof_title = QLabel()
        self.prof_title.setObjectName("SectionTitle")
        pl.addWidget(self.prof_title)

        pf = QFormLayout()
        self.student_name_edit = QLineEdit()
        self.student_avatar_combo = QComboBox()
        for k in AVATAR_CHOICES:
            self.student_avatar_combo.addItem("", k)
        self.lbl_stu_name = QLabel()
        self.lbl_stu_avatar = QLabel()
        pf.addRow(self.lbl_stu_name, self.student_name_edit)
        pf.addRow(self.lbl_stu_avatar, self.student_avatar_combo)
        pl.addLayout(pf)

        self.save_student_btn = QPushButton()
        self.save_student_btn.setObjectName("PrimaryButton")
        self.save_student_btn.clicked.connect(self._save_student_profile)
        pl.addWidget(self.save_student_btn, 0, Qt.AlignmentFlag.AlignLeading)
        lay.addWidget(prof_card)

        # Correct credited time
        adj_card = QFrame()
        adj_card.setObjectName("Card")
        al = QVBoxLayout(adj_card)
        al.setContentsMargins(22, 18, 22, 20)
        al.setSpacing(12)
        self.adj_title = QLabel()
        self.adj_title.setObjectName("SectionTitle")
        al.addWidget(self.adj_title)

        af = QFormLayout()
        self.adj_date_edit = QDateEdit(QDate.currentDate())
        self.adj_date_edit.setCalendarPopup(True)
        self.adj_date_edit.setDisplayFormat("yyyy-MM-dd")
        self.adj_minutes_spin = QSpinBox()
        self.adj_minutes_spin.setRange(0, 1440)
        self.adj_reason_edit = QLineEdit()

        self.lbl_adj_date = QLabel()
        self.lbl_adj_mins = QLabel()
        self.lbl_adj_reason = QLabel()
        af.addRow(self.lbl_adj_date, self.adj_date_edit)
        af.addRow(self.lbl_adj_mins, self.adj_minutes_spin)
        af.addRow(self.lbl_adj_reason, self.adj_reason_edit)
        al.addLayout(af)

        self.apply_adj_btn = QPushButton()
        self.apply_adj_btn.setObjectName("PrimaryButton")
        self.apply_adj_btn.clicked.connect(self._apply_time_adjustment)
        al.addWidget(self.apply_adj_btn, 0, Qt.AlignmentFlag.AlignLeading)
        lay.addWidget(adj_card)

        # Today's quick summary table
        self.overview_summary_lbl = QLabel()
        self.overview_summary_lbl.setWordWrap(True)
        lay.addWidget(self.overview_summary_lbl)
        lay.addStretch()

        self.tabs.addTab(scroll, "")

    # ------------------------------------------------------------------ Tab 2
    def _build_schedule_tab(self) -> None:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        w = QWidget()
        scroll.setWidget(w)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 10, 14)
        lay.setSpacing(16)

        sched_card = QFrame()
        sched_card.setObjectName("Card")
        sl = QVBoxLayout(sched_card)
        sl.setContentsMargins(22, 18, 22, 20)
        sl.setSpacing(12)
        self.sched_notice_lbl = QLabel()
        self.sched_notice_lbl.setObjectName("MutedText")
        self.sched_notice_lbl.setWordWrap(True)
        sl.addWidget(self.sched_notice_lbl)

        self.sched_rows: dict[int, tuple[QLabel, QSpinBox, QCheckBox]] = {}
        for dow in range(7):
            row = QHBoxLayout()
            dlbl = QLabel()
            dlbl.setMinimumWidth(120)
            spin = QSpinBox()
            spin.setRange(0, 600)
            rest_cb = QCheckBox()
            rest_cb.toggled.connect(lambda checked, s=spin: s.setEnabled(not checked))
            row.addWidget(dlbl)
            row.addWidget(spin)
            row.addWidget(rest_cb)
            row.addStretch()
            sl.addLayout(row)
            self.sched_rows[dow] = (dlbl, spin, rest_cb)

        self.save_sched_btn = QPushButton()
        self.save_sched_btn.setObjectName("PrimaryButton")
        self.save_sched_btn.clicked.connect(self._save_weekly_schedule)
        sl.addWidget(self.save_sched_btn, 0, Qt.AlignmentFlag.AlignLeading)
        lay.addWidget(sched_card)

        # Date override
        ov_card = QFrame()
        ov_card.setObjectName("Card")
        ol = QVBoxLayout(ov_card)
        ol.setContentsMargins(22, 18, 22, 20)
        ol.setSpacing(12)
        self.ov_title = QLabel()
        self.ov_title.setObjectName("SectionTitle")
        ol.addWidget(self.ov_title)

        of = QFormLayout()
        self.ov_date_edit = QDateEdit(QDate.currentDate())
        self.ov_date_edit.setCalendarPopup(True)
        self.ov_date_edit.setDisplayFormat("yyyy-MM-dd")
        self.ov_mins_spin = QSpinBox()
        self.ov_mins_spin.setRange(0, 600)
        self.ov_note_edit = QLineEdit()
        self.lbl_ov_date = QLabel()
        self.lbl_ov_mins = QLabel()
        self.lbl_ov_note = QLabel()
        of.addRow(self.lbl_ov_date, self.ov_date_edit)
        of.addRow(self.lbl_ov_mins, self.ov_mins_spin)
        of.addRow(self.lbl_ov_note, self.ov_note_edit)
        ol.addLayout(of)

        ov_btns = QHBoxLayout()
        self.apply_ov_btn = QPushButton()
        self.apply_ov_btn.setObjectName("PrimaryButton")
        self.apply_ov_btn.clicked.connect(self._apply_override)
        self.remove_ov_btn = QPushButton()
        self.remove_ov_btn.clicked.connect(self._remove_override)
        ov_btns.addWidget(self.apply_ov_btn)
        ov_btns.addWidget(self.remove_ov_btn)
        ov_btns.addStretch()
        ol.addLayout(ov_btns)
        lay.addWidget(ov_card)
        lay.addStretch()

        self.tabs.addTab(scroll, "")

    # ------------------------------------------------------------------ Tab 3
    def _build_detection_tab(self) -> None:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        w = QWidget()
        scroll.setWidget(w)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 10, 14)
        lay.setSpacing(16)

        self.thresh_notice_lbl = QLabel()
        self.thresh_notice_lbl.setObjectName("MutedText")
        self.thresh_notice_lbl.setWordWrap(True)
        lay.addWidget(self.thresh_notice_lbl)

        self.detection_panel = DetectionSettingsPanel(self.settings_repo)
        self.detection_panel.calibration_requested.connect(self._open_camera_calibration)
        lay.addWidget(self.detection_panel)

        self.save_thresh_btn = QPushButton()
        self.save_thresh_btn.setObjectName("PrimaryButton")
        self.save_thresh_btn.clicked.connect(self._save_thresholds)
        lay.addWidget(self.save_thresh_btn, 0, Qt.AlignmentFlag.AlignLeading)
        lay.addStretch()

        self.tabs.addTab(scroll, "")

    # ------------------------------------------------------------------ Tab 4
    def _build_notifications_tab(self) -> None:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        w = QWidget()
        scroll.setWidget(w)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 10, 14)
        lay.setSpacing(16)

        # SMTP Card
        smtp_card = QFrame()
        smtp_card.setObjectName("Card")
        sl = QVBoxLayout(smtp_card)
        sl.setContentsMargins(22, 18, 22, 20)
        sl.setSpacing(12)
        self.email_enable_cb = QCheckBox()
        sl.addWidget(self.email_enable_cb)

        self.keyring_lbl = QLabel()
        self.keyring_lbl.setObjectName("MutedText")
        self.keyring_lbl.setWordWrap(True)
        sl.addWidget(self.keyring_lbl)

        sf = QFormLayout()
        self.smtp_server_edit = QLineEdit()
        self.smtp_port_spin = QSpinBox()
        self.smtp_port_spin.setRange(1, 65535)
        self.smtp_enc_combo = QComboBox()
        self.smtp_enc_combo.addItems(["STARTTLS", "SSL"])
        self.smtp_sender_edit = QLineEdit()
        self.smtp_user_edit = QLineEdit()
        self.smtp_pass_edit = QLineEdit()
        self.smtp_pass_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.smtp_recip_edit = QLineEdit()

        self.lbl_srv = QLabel()
        self.lbl_port = QLabel()
        self.lbl_enc = QLabel()
        self.lbl_snd = QLabel()
        self.lbl_usr = QLabel()
        self.lbl_pwd = QLabel()
        self.lbl_rec = QLabel()

        sf.addRow(self.lbl_srv, self.smtp_server_edit)
        sf.addRow(self.lbl_port, self.smtp_port_spin)
        sf.addRow(self.lbl_enc, self.smtp_enc_combo)
        sf.addRow(self.lbl_snd, self.smtp_sender_edit)
        sf.addRow(self.lbl_usr, self.smtp_user_edit)
        sf.addRow(self.lbl_pwd, self.smtp_pass_edit)
        sf.addRow(self.lbl_rec, self.smtp_recip_edit)
        sl.addLayout(sf)

        smtp_btns = QHBoxLayout()
        self.save_notif_btn = QPushButton()
        self.save_notif_btn.setObjectName("PrimaryButton")
        self.save_notif_btn.clicked.connect(self._save_notification_settings)
        self.test_email_btn = QPushButton()
        self.test_email_btn.clicked.connect(self._send_test_email)
        smtp_btns.addWidget(self.save_notif_btn)
        smtp_btns.addWidget(self.test_email_btn)
        smtp_btns.addStretch()
        sl.addLayout(smtp_btns)
        lay.addWidget(smtp_card)

        # WhatsApp Card
        wa_card = QFrame()
        wa_card.setObjectName("Card")
        wl = QVBoxLayout(wa_card)
        wl.setContentsMargins(22, 18, 22, 20)
        wl.setSpacing(12)
        self.wa_enable_cb = QCheckBox()
        wl.addWidget(self.wa_enable_cb)
        wf = QFormLayout()
        self.wa_phone_edit = QLineEdit()
        self.lbl_wa_phone = QLabel()
        wf.addRow(self.lbl_wa_phone, self.wa_phone_edit)
        wl.addLayout(wf)
        self.wa_disclaimer_lbl = QLabel()
        self.wa_disclaimer_lbl.setObjectName("MutedText")
        self.wa_disclaimer_lbl.setWordWrap(True)
        wl.addWidget(self.wa_disclaimer_lbl)
        lay.addWidget(wa_card)

        # Notification History
        self.notif_hist_lbl = QLabel()
        self.notif_hist_lbl.setObjectName("SectionTitle")
        lay.addWidget(self.notif_hist_lbl)

        self.notif_table = QTableWidget(0, 6)
        prepare_table(self.notif_table, row_height=38)
        self.notif_table.setMinimumHeight(240)
        lay.addWidget(self.notif_table)

        nh_btns = QHBoxLayout()
        self.retry_email_btn = QPushButton()
        self.retry_email_btn.clicked.connect(self._retry_selected_email)
        self.open_wa_btn = QPushButton()
        self.open_wa_btn.clicked.connect(self._open_selected_whatsapp)
        nh_btns.addWidget(self.retry_email_btn)
        nh_btns.addWidget(self.open_wa_btn)
        nh_btns.addStretch()
        lay.addLayout(nh_btns)

        self.tabs.addTab(scroll, "")

    # ------------------------------------------------------------------ Tab 5
    def _build_security_tab(self) -> None:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        w = QWidget()
        scroll.setWidget(w)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 10, 14)
        lay.setSpacing(16)

        # Password change
        pw_card = QFrame()
        pw_card.setObjectName("Card")
        pwl = QVBoxLayout(pw_card)
        pwl.setContentsMargins(22, 18, 22, 20)
        pwl.setSpacing(12)
        self.pw_title = QLabel()
        self.pw_title.setObjectName("SectionTitle")
        pwl.addWidget(self.pw_title)

        pf = QFormLayout()
        self.cur_pw_edit = QLineEdit()
        self.cur_pw_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.new_pw_edit = QLineEdit()
        self.new_pw_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.conf_pw_edit = QLineEdit()
        self.conf_pw_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.lbl_cur_pw = QLabel()
        self.lbl_new_pw = QLabel()
        self.lbl_conf_pw = QLabel()
        pf.addRow(self.lbl_cur_pw, self.cur_pw_edit)
        pf.addRow(self.lbl_new_pw, self.new_pw_edit)
        pf.addRow(self.lbl_conf_pw, self.conf_pw_edit)
        pwl.addLayout(pf)

        self.change_pw_btn = QPushButton()
        self.change_pw_btn.setObjectName("PrimaryButton")
        self.change_pw_btn.clicked.connect(self._change_password)
        pwl.addWidget(self.change_pw_btn, 0, Qt.AlignmentFlag.AlignLeading)
        self.recovery_state_lbl = QLabel()
        self.recovery_state_lbl.setWordWrap(True)
        pwl.addWidget(self.recovery_state_lbl)
        self.recovery_btn = QPushButton()
        self.recovery_btn.clicked.connect(self._create_recovery_code)
        pwl.addWidget(self.recovery_btn, 0, Qt.AlignmentFlag.AlignLeading)
        lay.addWidget(pw_card)

        # Backup / Restore / Reset
        bk_card = QFrame()
        bk_card.setObjectName("Card")
        bkl = QHBoxLayout(bk_card)
        bkl.setContentsMargins(22, 18, 22, 20)
        bkl.setSpacing(12)
        self.backup_btn = QPushButton()
        self.backup_btn.clicked.connect(self._create_backup)
        self.restore_btn = QPushButton()
        self.restore_btn.clicked.connect(self._restore_backup)
        self.reset_btn = QPushButton()
        self.reset_btn.setObjectName("DangerButton")
        self.reset_btn.clicked.connect(self._reset_all_data)
        bkl.addWidget(self.backup_btn)
        bkl.addWidget(self.restore_btn)
        bkl.addStretch()
        bkl.addWidget(self.reset_btn)
        lay.addWidget(bk_card)
        lay.addWidget(self._build_privacy_card())

        # Audit log
        self.audit_title = QLabel()
        self.audit_title.setObjectName("SectionTitle")
        lay.addWidget(self.audit_title)
        self.audit_table = QTableWidget(0, 3)
        prepare_table(self.audit_table, row_height=38)
        self.audit_table.setMinimumHeight(240)
        lay.addWidget(self.audit_table)

        self.tabs.addTab(scroll, "")

    def _build_privacy_card(self) -> QFrame:
        frame = QFrame()
        frame.setObjectName("Card")
        box = QVBoxLayout(frame)
        box.setContentsMargins(22, 18, 22, 20)
        box.setSpacing(12)
        self.privacy_title = QLabel()
        self.privacy_title.setObjectName("SectionTitle")
        box.addWidget(self.privacy_title)

        form = QFormLayout()
        form.setHorizontalSpacing(20)
        self.lbl_retention = QLabel()
        self.retention_combo = QComboBox()
        for days in RETENTION_CHOICES:
            self.retention_combo.addItem("", days)
        form.addRow(self.lbl_retention, self.retention_combo)
        box.addLayout(form)
        self.metrics_cb = QCheckBox()
        box.addWidget(self.metrics_cb)
        self.metrics_note = QLabel()
        self.metrics_note.setObjectName("MutedText")
        self.metrics_note.setWordWrap(True)
        box.addWidget(self.metrics_note)

        row = QGridLayout()
        row.setSpacing(10)
        self.save_privacy_btn = QPushButton()
        self.save_privacy_btn.setObjectName("PrimaryButton")
        self.save_privacy_btn.clicked.connect(self._save_privacy_settings)
        self.read_privacy_btn = QPushButton()
        self.read_privacy_btn.clicked.connect(lambda: LegalTextDialog("privacy", self).exec())
        self.read_terms_btn = QPushButton()
        self.read_terms_btn.clicked.connect(lambda: LegalTextDialog("terms", self).exec())
        self.withdraw_btn = QPushButton()
        self.withdraw_btn.setObjectName("DangerButton")
        self.withdraw_btn.clicked.connect(self._withdraw_consent)
        for position, button in enumerate((self.save_privacy_btn, self.withdraw_btn, self.read_privacy_btn, self.read_terms_btn)):
            row.addWidget(button, position // 2, position % 2)
        box.addLayout(row)
        return frame

    # ------------------------------------------------------------------ Refresh
    def refresh(self, student: StudentProfile) -> None:
        self._student = student
        self._retranslate()

        # Overview
        self.student_name_edit.setText(student.name)
        idx = self.student_avatar_combo.findData(student.avatar_icon)
        if idx >= 0:
            self.student_avatar_combo.setCurrentIndex(idx)

        today_task = self.task_manager.ensure_today_task(student.id)
        self.overview_summary_lbl.setText(
            f"{tr('dashboard.today_task')}: {format_duration_hms(today_task.credited_seconds)} / "
            f"{format_duration_hms(today_task.required_seconds)} ({tr(f'status.{today_task.status.value.lower()}')})"
        )

        # Schedule
        weekly = {d.day_of_week: d for d in self.schedule_manager.get_weekly_schedule(student.id)}
        for dow, (_, spin, rest_cb) in self.sched_rows.items():
            cfg = weekly.get(dow)
            if cfg:
                rest_cb.setChecked(cfg.is_rest_day)
                spin.setValue(cfg.required_minutes)
                spin.setEnabled(not cfg.is_rest_day)

        self.detection_panel.load()

        # Notifications
        smtp_cfg = self.notification_service.get_smtp_config()
        self.email_enable_cb.setChecked(smtp_cfg.enabled)
        self.smtp_server_edit.setText(smtp_cfg.server)
        self.smtp_port_spin.setValue(smtp_cfg.port)
        enc_idx = self.smtp_enc_combo.findText(smtp_cfg.encryption)
        if enc_idx >= 0:
            self.smtp_enc_combo.setCurrentIndex(enc_idx)
        self.smtp_sender_edit.setText(smtp_cfg.sender_email)
        self.smtp_user_edit.setText(smtp_cfg.username)
        existing_pwd = self.credential_store.get_smtp_password(smtp_cfg.username)
        self.smtp_pass_edit.setText(existing_pwd or "")
        self.smtp_recip_edit.setText(smtp_cfg.recipient_email)

        self.keyring_lbl.setText(
            tr("parent.keyring_available")
            if self.credential_store.is_secure_storage_available()
            else tr("parent.keyring_unavailable")
        )
        self.wa_enable_cb.setChecked(bool(self.settings_repo.get("whatsapp_enabled", True)))
        self.wa_phone_edit.setText(str(self.settings_repo.get("parent_whatsapp", "")))
        self.retention_combo.setCurrentIndex(self.retention_combo.findData(self.privacy.retention_days()))
        self.metrics_cb.setChecked(self.privacy.metrics_allowed())
        self.refresh_notification_history()
        self._refresh_progress_management()
        self._refresh_audit_log()

    def _selected_reset_date(self) -> str:
        qd=self.reset_date_edit.date(); return date(qd.year(),qd.month(),qd.day()).isoformat()

    def _refresh_progress_management(self) -> None:
        if self._student is None:
            return
        date_str=self._selected_reset_date(); task=self.task_repo.get_by_date(self._student.id,date_str)
        self.reset_session_combo.clear()
        if task:
            for session in self.session_repo.list_for_task(task.id):
                status=tr("parent.reset_by_parent") if session.contribution_invalidated else tr(f"session.status_{session.status.value.lower()}")
                self.reset_session_combo.addItem(f"#{session.id} | {format_timestamp(session.started_at)} | {format_duration_hms(session.credited_seconds)} | {status}",session.id)
            self.reset_goal_spin.setValue(task.required_seconds//60)
            self.reset_preview_lbl.setText(tr("parent.reset_preview",student=self._student.name,date=date_str,progress=format_duration_hms(task.credited_seconds),goal=format_duration_hms(task.required_seconds),remaining=format_duration_hms(task.remaining_seconds)))
        else:
            self.reset_preview_lbl.setText(tr("parent.no_daily_task"))
        events=self.reset_repo.list_for_student(self._student.id,100); self.reset_history_table.setRowCount(0)
        for event in events:
            row=self.reset_history_table.rowCount(); self.reset_history_table.insertRow(row)
            values=(tr(f"parent.reset_type_{event.reset_type}"),event.affected_date,format_duration_hms(event.previous_effective_progress),format_duration_hms(event.new_effective_progress),format_duration_hms(event.previous_goal),format_duration_hms(event.new_goal),format_timestamp(event.created_at))
            for col,value in enumerate(values): self.reset_history_table.setItem(row,col,QTableWidgetItem(str(value)))

    def _require_parent_reset_access(self) -> bool:
        if not self.auth_manager.is_unlocked():
            QMessageBox.warning(self,tr("common.warning"),tr("parent.reset_access_denied")); return False
        if self._student and self.session_repo.has_active_session(self._student.id):
            QMessageBox.warning(self,tr("common.warning"),tr("parent.finish_active_session_first")); return False
        return True

    def _confirm_reset(self, operation: str, expected_progress: int, expected_goal: int) -> bool:
        if self._student is None: return False
        task=self.task_repo.get_by_date(self._student.id,self._selected_reset_date())
        if task is None: return False
        message=tr("parent.reset_confirmation",operation=operation,student=self._student.name,date=task.task_date,current=format_duration_hms(task.credited_seconds),goal=format_duration_hms(task.required_seconds),after=format_duration_hms(expected_progress),remaining=format_duration_hms(max(0,expected_goal-expected_progress)))
        return QMessageBox.question(self,tr("parent.confirm_reset_title"),message,QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No)==QMessageBox.StandardButton.Yes

    def _reset_selected_session(self) -> None:
        if not self._require_parent_reset_access() or self._student is None: return
        session_id=self.reset_session_combo.currentData()
        if session_id is None: return
        session=self.session_repo.get_by_id(int(session_id)); task=self.task_repo.get_by_date(self._student.id,self._selected_reset_date())
        if not session or not task: return
        expected=max(0,task.credited_seconds-session.effective_contribution_seconds)
        if not self._confirm_reset(tr("parent.reset_session"),expected,task.required_seconds): return
        try: self.reset_repo.reset_session(self._student.id,int(session_id),self.reset_reason_edit.text())
        except ValueError as exc: self.audit_repo.log("parent_reset_rejected",str(exc)); QMessageBox.warning(self,tr("common.warning"),tr("parent.reset_failed")); return
        self.audit_repo.log("parent_session_reset",f"student={self._student.id}, session={session_id}"); self.data_changed.emit(); self._refresh_progress_management()

    def _reset_selected_day(self) -> None:
        if not self._require_parent_reset_access() or self._student is None: return
        task=self.task_repo.get_by_date(self._student.id,self._selected_reset_date())
        if not task or not self._confirm_reset(tr("parent.reset_day"),0,task.required_seconds): return
        try: self.reset_repo.reset_day(self._student.id,task.task_date,self.reset_reason_edit.text())
        except ValueError as exc: self.audit_repo.log("parent_reset_rejected",str(exc)); QMessageBox.warning(self,tr("common.warning"),tr("parent.reset_failed")); return
        self.audit_repo.log("parent_day_reset",f"student={self._student.id}, date={task.task_date}"); self.data_changed.emit(); self._refresh_progress_management()

    def _reset_day_and_goal(self) -> None:
        if not self._require_parent_reset_access() or self._student is None: return
        task=self.task_repo.get_by_date(self._student.id,self._selected_reset_date()); new_goal=self.reset_goal_spin.value()*60
        if not task or not self._confirm_reset(tr("parent.reset_day_goal"),0,new_goal): return
        try: self.reset_repo.reset_day(self._student.id,task.task_date,self.reset_reason_edit.text(),new_goal)
        except ValueError as exc: self.audit_repo.log("parent_reset_rejected",str(exc)); QMessageBox.warning(self,tr("common.warning"),tr("parent.reset_failed")); return
        self.audit_repo.log("parent_day_goal_reset",f"student={self._student.id}, date={task.task_date}, goal={new_goal}"); self.data_changed.emit(); self._refresh_progress_management()

    def _open_selected_session_report(self) -> None:
        if not self.auth_manager.is_unlocked():
            QMessageBox.warning(self,tr("common.warning"),tr("parent.reset_access_denied")); return
        session_id=self.reset_session_combo.currentData()
        if session_id is None: return
        show_session_report(self.report_service.get_session_report(int(session_id)), self)

    def refresh_notification_history(self) -> None:
        recs = self.notif_repo.list_recent(40)
        self.notif_table.setRowCount(0)
        for rec in recs:
            r = self.notif_table.rowCount()
            self.notif_table.insertRow(r)
            id_item = QTableWidgetItem(str(rec.id))
            id_item.setData(256, rec.id)
            self.notif_table.setItem(r, 0, id_item)
            self.notif_table.setItem(r, 1, QTableWidgetItem(tr(f"notif.channel_{rec.channel.lower()}")))
            self.notif_table.setItem(r, 2, QTableWidgetItem(rec.recipient))
            self.notif_table.setItem(r, 3, QTableWidgetItem(tr(f"notif.status_{rec.status.lower()}")))
            self.notif_table.setItem(r, 4, QTableWidgetItem(rec.error_message or "-"))
            self.notif_table.setItem(r, 5, QTableWidgetItem(format_timestamp(rec.created_at)))

    def _refresh_audit_log(self) -> None:
        entries = self.audit_repo.list_recent(50)
        self.audit_table.setRowCount(0)
        for e in entries:
            r = self.audit_table.rowCount()
            self.audit_table.insertRow(r)
            self.audit_table.setItem(r, 0, QTableWidgetItem(format_timestamp(e.created_at)))
            self.audit_table.setItem(r, 1, QTableWidgetItem(tr(f"audit.{e.action}")))
            self.audit_table.setItem(r, 2, QTableWidgetItem(e.details))

    def _retranslate(self) -> None:
        self.title_lbl.setText(tr("mode.parent"))
        self.lock_btn.setText(tr("mode.lock_parent"))

        self.tabs.setTabText(0, tr("parent.tab_overview").replace("&", "&&"))
        self.tabs.setTabText(1, tr("parent.tab_schedule").replace("&", "&&"))
        self.tabs.setTabText(2, tr("parent.tab_detection").replace("&", "&&"))
        self.tabs.setTabText(3, tr("parent.tab_notifications").replace("&", "&&"))
        self.tabs.setTabText(4, tr("parent.tab_progress").replace("&", "&&"))
        self.tabs.setTabText(5, tr("parent.tab_security").replace("&", "&&"))

        colour = current_palette().text
        set_button_icon(self.lock_btn, "lock", current_palette().danger)
        for button, icon_name in (
            (self.session_report_btn, "file-text"), (self.reset_session_btn, "rotate-ccw"), (self.reset_day_btn, "rotate-ccw"),
            (self.reset_goal_btn, "target"), (self.recovery_btn, "key-round"),
        ):
            set_button_icon(button, icon_name, colour)

        self.prof_title.setText(tr("parent.student_profile"))
        self.lbl_stu_name.setText(tr("wizard.student_name"))
        self.lbl_stu_avatar.setText(tr("wizard.profile_icon"))
        for index in range(self.student_avatar_combo.count()):
            key = str(self.student_avatar_combo.itemData(index))
            self.student_avatar_combo.setItemText(index, tr(f"avatar.{key}"))
            self.student_avatar_combo.setItemIcon(index, icon(AVATAR_ICONS.get(key, "user"), current_palette().text))
        self.save_student_btn.setText(tr("common.save"))

        self.adj_title.setText(tr("parent.adjust_time"))
        self.lbl_adj_date.setText(tr("parent.adjust_date"))
        self.lbl_adj_mins.setText(tr("parent.adjust_minutes"))
        self.lbl_adj_reason.setText(tr("parent.adjust_reason"))
        self.apply_adj_btn.setText(tr("parent.apply_adjustment"))

        self.sched_notice_lbl.setText(tr("parent.schedule_notice"))
        for dow, (dlbl, spin, rest_cb) in self.sched_rows.items():
            dlbl.setText(tr(f"days.{dow}"))
            spin.setSuffix(f" {tr('common.minutes')}")
            rest_cb.setText(tr("wizard.rest_day"))
            spin.setAccessibleName(tr(f"days.{dow}"))
            rest_cb.setAccessibleName(f"{tr(f'days.{dow}')}: {tr('wizard.rest_day')}")
        self.save_sched_btn.setText(tr("parent.save_schedule"))

        self.ov_title.setText(tr("parent.override_date"))
        self.lbl_ov_date.setText(tr("parent.adjust_date"))
        self.lbl_ov_mins.setText(tr("parent.override_minutes"))
        self.lbl_ov_note.setText(tr("parent.override_note"))
        self.apply_ov_btn.setText(tr("parent.apply_override"))
        self.remove_ov_btn.setText(tr("parent.remove_override"))

        self.thresh_notice_lbl.setText(tr("parent.thresholds_notice"))
        self.save_thresh_btn.setText(tr("parent.save_thresholds"))

        self.reset_notice_lbl.setText(tr("parent.reset_notice")); self.lbl_reset_date.setText(tr("parent.reset_date")); self.lbl_reset_session.setText(tr("parent.reset_session")); self.lbl_reset_reason.setText(tr("parent.reset_reason")); self.lbl_reset_goal.setText(tr("parent.new_goal")); self.reset_goal_spin.setSuffix(f" {tr('common.minutes')}")
        self.session_report_btn.setText(tr("parent.open_session_report")); self.reset_session_btn.setText(tr("parent.reset_session")); self.reset_day_btn.setText(tr("parent.reset_day")); self.reset_goal_btn.setText(tr("parent.reset_day_goal")); self.reset_history_title.setText(tr("parent.reset_history")); self.reset_history_table.setHorizontalHeaderLabels([tr("parent.reset_type"),tr("parent.reset_date"),tr("parent.previous_progress"),tr("parent.new_progress"),tr("parent.previous_goal"),tr("parent.new_goal"),tr("parent.reset_timestamp")])

        self.email_enable_cb.setText(tr("parent.email_enable"))
        self.lbl_srv.setText(tr("parent.smtp_server"))
        self.lbl_port.setText(tr("parent.smtp_port"))
        self.lbl_enc.setText(tr("parent.smtp_encryption"))
        self.lbl_snd.setText(tr("parent.smtp_sender"))
        self.lbl_usr.setText(tr("parent.smtp_username"))
        self.lbl_pwd.setText(tr("parent.smtp_password"))
        self.lbl_rec.setText(tr("parent.smtp_recipient"))
        self.save_notif_btn.setText(tr("common.save"))
        self.test_email_btn.setText(tr("parent.test_email"))
        self.wa_enable_cb.setText(tr("parent.whatsapp_enable"))
        self.lbl_wa_phone.setText(tr("parent.whatsapp_phone"))
        self.wa_disclaimer_lbl.setText(tr("parent.whatsapp_disclaimer"))
        self.notif_hist_lbl.setText(tr("parent.notification_history"))
        self.retry_email_btn.setText(tr("parent.retry_notification"))
        self.open_wa_btn.setText(tr("parent.open_whatsapp"))
        self.notif_table.setHorizontalHeaderLabels(
            [tr(f"parent.notif_{name}") for name in ("id", "channel", "recipient", "status", "error", "created")]
        )

        self.pw_title.setText(tr("parent.change_password"))
        self.lbl_cur_pw.setText(tr("parent.current_password"))
        self.lbl_new_pw.setText(tr("parent.new_password"))
        self.lbl_conf_pw.setText(tr("parent.confirm_password"))
        self.change_pw_btn.setText(tr("parent.change_password"))
        self.recovery_btn.setText(tr("recovery.create"))
        self.recovery_state_lbl.setText(tr("recovery.exists") if self.auth_manager.has_recovery_code() else tr("recovery.missing"))
        self.backup_btn.setText(tr("parent.create_backup"))
        self.restore_btn.setText(tr("parent.restore_backup"))
        self.reset_btn.setText(tr("parent.reset_data"))
        self.privacy_title.setText(tr("privacy.card_title"))
        self.lbl_retention.setText(tr("privacy.retention"))
        for index, days in enumerate(RETENTION_CHOICES):
            self.retention_combo.setItemText(index, tr("privacy.retention_days", days=days) if days else tr("privacy.retention_all"))
        self.metrics_cb.setText(tr("privacy.metrics_consent"))
        self.metrics_note.setText(tr("privacy.metrics_note"))
        self.save_privacy_btn.setText(tr("common.save"))
        self.read_privacy_btn.setText(tr("privacy.read_notice"))
        self.read_terms_btn.setText(tr("privacy.read_terms"))
        self.withdraw_btn.setText(tr("privacy.withdraw"))
        self.reset_history_table.setAccessibleName(tr("parent.reset_history"))
        self.notif_table.setAccessibleName(tr("parent.notification_history"))
        self.audit_table.setAccessibleName(tr("parent.audit_log"))
        self.audit_title.setText(tr("parent.audit_log"))
        self.audit_table.setHorizontalHeaderLabels([tr("parent.audit_time"), tr("parent.audit_action"), tr("parent.audit_details")])

    # ------------------------------------------------------------------ Actions
    def _save_student_profile(self) -> None:
        if self._student is None:
            return
        name = self.student_name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, tr("common.warning"), tr("wizard.err_student_name"))
            return
        avatar = str(self.student_avatar_combo.currentData())
        self.student_repo.update_student(self._student.id, name, avatar)
        self.audit_repo.log("student_profile_updated", f"{name} ({avatar})")
        self.data_changed.emit()
        QMessageBox.information(self, tr("common.success"), tr("settings.saved"))

    def _apply_time_adjustment(self) -> None:
        if self._student is None:
            return
        qd = self.adj_date_edit.date()
        date_str = date(qd.year(), qd.month(), qd.day()).isoformat()
        mins = self.adj_minutes_spin.value()
        reason = self.adj_reason_edit.text().strip()
        self.task_manager.adjust_credited_time(self._student.id, date_str, mins, reason)
        self.data_changed.emit()
        self._refresh_audit_log()
        QMessageBox.information(self, tr("common.success"), tr("settings.saved"))

    def _save_weekly_schedule(self) -> None:
        if self._student is None:
            return
        days: dict[int, tuple[int, bool]] = {}
        for dow, (_, spin, rest_cb) in self.sched_rows.items():
            is_rest = rest_cb.isChecked() or spin.value() <= 0
            days[dow] = (0 if is_rest else spin.value(), is_rest)
        self.schedule_manager.save_weekly_schedule(self._student.id, days)
        self.task_manager.sync_today_requirement_if_editable(self._student.id)
        self.data_changed.emit()
        self._refresh_audit_log()
        QMessageBox.information(self, tr("common.success"), tr("settings.saved"))

    def _apply_override(self) -> None:
        if self._student is None:
            return
        qd = self.ov_date_edit.date()
        py_date = date(qd.year(), qd.month(), qd.day())
        mins = self.ov_mins_spin.value()
        is_rest = mins <= 0
        self.schedule_manager.set_date_override(
            self._student.id, py_date.isoformat(), mins, is_rest, self.ov_note_edit.text()
        )
        self.task_manager.sync_today_requirement_if_editable(self._student.id, py_date)
        self.data_changed.emit()
        self._refresh_audit_log()
        QMessageBox.information(self, tr("common.success"), tr("settings.saved"))

    def _remove_override(self) -> None:
        if self._student is None:
            return
        qd = self.ov_date_edit.date()
        py_date = date(qd.year(), qd.month(), qd.day())
        self.schedule_manager.remove_date_override(self._student.id, py_date.isoformat())
        self.task_manager.sync_today_requirement_if_editable(self._student.id, py_date)
        self.data_changed.emit()
        self._refresh_audit_log()
        QMessageBox.information(self, tr("common.success"), tr("settings.saved"))

    def _save_thresholds(self) -> None:
        saved = self.detection_panel.save()
        self.audit_repo.log("thresholds_updated", str(saved))
        self._refresh_audit_log()
        self.data_changed.emit()
        QMessageBox.information(self, tr("common.success"), tr("settings.saved"))

    def _open_camera_calibration(self, camera_index: int) -> None:
        cfg = dict(self.settings_repo.get("camera_configuration", {}) or {})
        camera_key = canonical_camera_key(camera_index)
        rois = dict(cfg.get("rois", {}))
        existing = rois.get(camera_key, rois.get(str(camera_index), DEFAULT_ROI))
        profiles = dict(cfg.get("calibration_profiles", {}))
        mirror_setting = cfg.get("mirror_horizontal", False)
        if isinstance(mirror_setting, dict):
            mirror_setting = mirror_setting.get(camera_key, mirror_setting.get(str(camera_index), False))
        dialog = CameraCalibrationDialog(camera_index, [(float(p[0]), float(p[1])) for p in existing], self, profiles.get(camera_key), bool(mirror_setting))
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.saved_profile is None:
            return
        rois[camera_key] = dialog.saved_polygon
        profiles[camera_key] = dialog.saved_profile
        cfg["rois"] = rois
        cfg["calibration_profiles"] = profiles
        cfg["calibrated_cameras"] = {**dict(cfg.get("calibrated_cameras", {})), camera_key: True}
        cfg["resolution"] = "x".join(str(item) for item in dialog.saved_profile.get("resolution", DEFAULT_RESOLUTION))
        self.settings_repo.set("camera_configuration", cfg)
        select_camera(self.settings_repo, camera_index)
        self.detection_panel.load()
        self.audit_repo.log("camera_calibrated", f"camera={camera_index}")
        self._refresh_audit_log()

    def _save_notification_settings(self) -> None:
        self.settings_repo.set("email_enabled", self.email_enable_cb.isChecked())
        self.settings_repo.set("smtp_server", self.smtp_server_edit.text().strip())
        self.settings_repo.set("smtp_port", self.smtp_port_spin.value())
        self.settings_repo.set("smtp_encryption", self.smtp_enc_combo.currentText())
        self.settings_repo.set("smtp_sender", self.smtp_sender_edit.text().strip())
        username = self.smtp_user_edit.text().strip()
        self.settings_repo.set("smtp_username", username)
        self.settings_repo.set("parent_email", self.smtp_recip_edit.text().strip())
        self.settings_repo.set("whatsapp_enabled", self.wa_enable_cb.isChecked())
        self.settings_repo.set("parent_whatsapp", self.wa_phone_edit.text().strip())

        pwd = self.smtp_pass_edit.text()
        if pwd:
            ok, msg = self.credential_store.save_smtp_password(username, pwd)
            if not ok:
                QMessageBox.warning(self, tr("common.warning"), msg)

        self.audit_repo.log("notification_settings_updated", f"email={self.email_enable_cb.isChecked()}")
        self._refresh_audit_log()
        QMessageBox.information(self, tr("common.success"), tr("settings.saved"))

    def _send_test_email(self) -> None:
        if self._student is None:
            return
        cfg = SmtpConfig(
            enabled=True,
            server=self.smtp_server_edit.text().strip(),
            port=self.smtp_port_spin.value(),
            encryption=self.smtp_enc_combo.currentText(),
            sender_email=self.smtp_sender_edit.text().strip(),
            username=self.smtp_user_edit.text().strip(),
            recipient_email=self.smtp_recip_edit.text().strip(),
        )
        pwd = self.smtp_pass_edit.text() or self.credential_store.get_smtp_password(cfg.username)
        self.notification_service.send_test_email(self._student.id, cfg, pwd)
        self.refresh_notification_history()
        QMessageBox.information(self, tr("common.info"), tr("notif.email_pending"))

    def _selected_notification_id(self) -> int | None:
        row = self.notif_table.currentRow()
        if row < 0:
            return None
        item = self.notif_table.item(row, 0)
        return int(item.data(256)) if item else None

    def _retry_selected_email(self) -> None:
        nid = self._selected_notification_id()
        if nid is None:
            return
        self.notification_service.retry_email_notification(nid)
        self.refresh_notification_history()

    def _open_selected_whatsapp(self) -> None:
        nid = self._selected_notification_id()
        if nid is None:
            return
        rec = self.notif_repo.get_by_id(nid)
        if rec and rec.channel == "WHATSAPP":
            self.notification_service.open_whatsapp_share(rec.id, rec.recipient, rec.body)
            self.refresh_notification_history()

    def _change_password(self) -> None:
        cur = self.cur_pw_edit.text()
        new1 = self.new_pw_edit.text()
        new2 = self.conf_pw_edit.text()
        if len(new1) < self.auth_manager.MIN_PASSWORD_LENGTH:
            QMessageBox.warning(self, tr("common.warning"), tr("wizard.err_password_short"))
            return
        if new1 != new2:
            QMessageBox.warning(self, tr("common.warning"), tr("wizard.err_password_mismatch"))
            return
        if not self.auth_manager.change_password(cur, new1):
            QMessageBox.warning(self, tr("common.error"), tr("parent.auth_wrong"))
            return
        self.cur_pw_edit.clear()
        self.new_pw_edit.clear()
        self.conf_pw_edit.clear()
        self._refresh_audit_log()
        QMessageBox.information(self, tr("common.success"), tr("settings.saved"))

    def _create_recovery_code(self) -> None:
        if not self.auth_manager.is_unlocked():
            QMessageBox.warning(self, tr("common.warning"), tr("parent.reset_access_denied"))
            return
        if self.auth_manager.has_recovery_code():
            answer = QMessageBox.question(self, tr("recovery.create"), tr("recovery.replace_confirm"))
            if answer != QMessageBox.StandardButton.Yes:
                return
        RecoveryCodeDialog(self.auth_manager.create_recovery_code(), self).exec()
        self.recovery_state_lbl.setText(tr("recovery.exists"))
        self._refresh_audit_log()

    def _create_backup(self) -> None:
        default_name = f"study_monitor_backup_{date.today().isoformat()}.zip"
        dest, _ = QFileDialog.getSaveFileName(
            self,
            tr("parent.create_backup"),
            str(Path.home() / default_name),
            "ZIP (*.zip)",
        )
        if not dest:
            return
        saved = self.backup_service.create_backup(Path(dest))
        self.audit_repo.log("backup_created", str(saved))
        self._refresh_audit_log()
        QMessageBox.information(self, tr("common.success"), str(saved))

    def _restore_backup(self) -> None:
        src, _ = QFileDialog.getOpenFileName(
            self,
            tr("parent.restore_backup"),
            str(Path.home()),
            "ZIP (*.zip)",
        )
        if not src:
            return
        ok, err = self.backup_service.restore_backup(Path(src))
        if not ok:
            QMessageBox.critical(self, tr("common.error"), err)
            return
        self.audit_repo.log("backup_restored", src)
        self.data_changed.emit()
        QMessageBox.information(self, tr("common.success"), tr("settings.saved"))

    def _save_privacy_settings(self) -> None:
        days = int(self.retention_combo.currentData())
        expired = self.privacy.count_expired_days(days)
        if expired:
            answer = QMessageBox.question(self, tr("privacy.retention"), tr("privacy.retention_confirm", count=expired))
            if answer != QMessageBox.StandardButton.Yes:
                self.retention_combo.setCurrentIndex(self.retention_combo.findData(self.privacy.retention_days()))
                return
        self.privacy.set_retention_days(days)
        self.privacy.delete_expired_records()
        self.privacy.set_metrics_allowed(self.metrics_cb.isChecked())
        usage_metrics.set_allowed(self.privacy.metrics_allowed())
        self.data_changed.emit()
        QMessageBox.information(self, tr("common.success"), tr("settings.saved"))

    def _withdraw_consent(self) -> None:
        answer = QMessageBox.question(self, tr("privacy.withdraw"), tr("privacy.withdraw_confirm"))
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.privacy.withdraw_consent()
        usage_metrics.set_allowed(False)
        self.auth_manager.lock()
        self.consent_withdrawn.emit()

    def _reset_all_data(self) -> None:
        text, ok = QInputDialog.getText(
            self,
            tr("parent.reset_data"),
            tr("parent.reset_confirm"),
        )
        if not ok or text.strip() != "RESET":
            return
        self.credential_store.delete_smtp_password(str(self.settings_repo.get("smtp_username", "")))
        self.backup_service.reset_all_data()
        self.auth_manager.lock()
        self.app_reset_requested.emit()
