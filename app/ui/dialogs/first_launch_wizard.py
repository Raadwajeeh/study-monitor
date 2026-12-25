"""First-launch setup wizard for Study Monitor."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
)

from app.config import AVATAR_CHOICES, DEFAULT_WEEKLY_MINUTES, SUPPORTED_LANGUAGES
from app.core.authentication import ParentAuthManager
from app.localization import get_i18n, tr
from app.ui.components.icons import icon
from app.ui.components.widgets import AVATAR_ICONS, camera_label, link_form_labels
from app.ui.dialogs.privacy_dialogs import ConsentPanel
from app.ui.themes.theme import current_palette
from app.vision.camera_manager import CameraManager


@dataclass
class FirstLaunchResult:
    student_name: str
    avatar_icon: str
    language: str
    parent_password: str
    weekly_schedule: dict[int, tuple[int, bool]]
    parent_email: str
    parent_whatsapp: str
    camera_index: int
    share_metrics: bool


class FirstLaunchWizard(QDialog):
    """Five-step guided setup displayed on initial application launch."""

    STEPS = ("step1_title", "step_privacy_title", "step2_title", "step3_title", "step4_title")
    PRIVACY, PASSWORD, SCHEDULE, CAMERA = 1, 2, 3, 4

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(640, 520)
        self.resize(700, 700)  # the privacy summary fits without scrolling
        self.setModal(True)
        self.result_data: Optional[FirstLaunchResult] = None
        # Cameras are searched on the page that needs them, not at launch.
        self._cameras_searched = False
        self._build_ui()
        self._apply_texts()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 26, 28, 24)
        root.setSpacing(14)

        self.title_lbl = QLabel()
        self.title_lbl.setObjectName("PageTitle")
        self.subtitle_lbl = QLabel()
        self.subtitle_lbl.setObjectName("MutedText")
        self.subtitle_lbl.setWordWrap(True)
        root.addWidget(self.title_lbl)
        root.addWidget(self.subtitle_lbl)

        self.step_indicator = QLabel()
        self.step_indicator.setObjectName("SectionTitle")
        root.addWidget(self.step_indicator)

        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)

        # Page 1: Student & Language
        p1 = QFrame()
        p1.setObjectName("Card")
        f1 = QFormLayout(p1)
        f1.setContentsMargins(20, 20, 20, 20)
        f1.setSpacing(14)

        self.lang_combo = QComboBox()
        for code, name in SUPPORTED_LANGUAGES.items():
            self.lang_combo.addItem(name, code)
        self.lang_combo.currentIndexChanged.connect(self._on_language_changed)

        self.name_edit = QLineEdit()
        self.avatar_combo = QComboBox()
        for key in AVATAR_CHOICES:
            self.avatar_combo.addItem("", key)

        self.lbl_lang = QLabel()
        self.lbl_name = QLabel()
        self.lbl_avatar = QLabel()
        f1.addRow(self.lbl_lang, self.lang_combo)
        f1.addRow(self.lbl_name, self.name_edit)
        f1.addRow(self.lbl_avatar, self.avatar_combo)
        self.stack.addWidget(p1)

        # Page 2: Privacy; nothing below it opens the camera without consent
        self.consent = ConsentPanel()
        self.stack.addWidget(self.consent)

        # Page 3: Parent Password
        p2 = QFrame()
        p2.setObjectName("Card")
        f2 = QFormLayout(p2)
        f2.setContentsMargins(20, 20, 20, 20)
        f2.setSpacing(14)

        self.pwd_edit = QLineEdit()
        self.pwd_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.pwd_confirm_edit = QLineEdit()
        self.pwd_confirm_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.pwd_hint = QLabel()
        self.pwd_hint.setObjectName("MutedText")
        self.pwd_hint.setWordWrap(True)

        self.lbl_pwd = QLabel()
        self.lbl_pwd_confirm = QLabel()
        f2.addRow(self.lbl_pwd, self.pwd_edit)
        f2.addRow(self.lbl_pwd_confirm, self.pwd_confirm_edit)
        f2.addRow(self.pwd_hint)
        self.stack.addWidget(p2)

        # Page 4: Weekly Schedule
        p3 = QFrame()
        p3.setObjectName("Card")
        v3 = QVBoxLayout(p3)
        v3.setContentsMargins(20, 16, 20, 16)
        v3.setSpacing(10)

        top_row = QHBoxLayout()
        self.lbl_default_dur = QLabel()
        self.default_spin = QSpinBox()
        self.default_spin.setRange(5, 600)
        self.default_spin.setValue(90)
        self.lbl_default_dur.setBuddy(self.default_spin)
        self.apply_default_btn = QPushButton()
        self.apply_default_btn.clicked.connect(self._apply_default_duration)
        top_row.addWidget(self.lbl_default_dur)
        top_row.addWidget(self.default_spin)
        top_row.addWidget(self.apply_default_btn)
        top_row.addStretch()
        v3.addLayout(top_row)

        self.day_rows: dict[int, tuple[QLabel, QSpinBox, QCheckBox]] = {}
        for dow in range(7):
            row = QHBoxLayout()
            dlbl = QLabel()
            dlbl.setMinimumWidth(120)
            spin = QSpinBox()
            spin.setRange(0, 600)
            default_mins = DEFAULT_WEEKLY_MINUTES.get(dow, 60)
            spin.setValue(default_mins)
            rest_cb = QCheckBox()
            rest_cb.setChecked(default_mins <= 0)
            spin.setEnabled(default_mins > 0)
            rest_cb.toggled.connect(lambda checked, s=spin: s.setEnabled(not checked))
            row.addWidget(dlbl)
            row.addWidget(spin)
            row.addWidget(rest_cb)
            row.addStretch()
            v3.addLayout(row)
            self.day_rows[dow] = (dlbl, spin, rest_cb)
        v3.addStretch()
        self.stack.addWidget(p3)

        # Page 5: Notifications & Camera
        p4 = QFrame()
        p4.setObjectName("Card")
        v4 = QVBoxLayout(p4)
        v4.setContentsMargins(20, 20, 20, 20)
        v4.setSpacing(12)

        f4 = QFormLayout()
        f4.setSpacing(12)
        self.email_edit = QLineEdit()
        self.whatsapp_edit = QLineEdit()

        cam_row = QHBoxLayout()
        self.camera_combo = QComboBox()
        self.refresh_cam_btn = QPushButton()
        self.refresh_cam_btn.clicked.connect(self._refresh_cameras)
        cam_row.addWidget(self.camera_combo, 1)
        cam_row.addWidget(self.refresh_cam_btn)

        self.lbl_email = QLabel()
        self.lbl_whatsapp = QLabel()
        self.lbl_camera = QLabel()
        f4.addRow(self.lbl_email, self.email_edit)
        f4.addRow(self.lbl_whatsapp, self.whatsapp_edit)
        f4.addRow(self.lbl_camera, cam_row)
        v4.addLayout(f4)

        v4.addStretch()
        self.stack.addWidget(p4)

        # Navigation buttons
        nav = QHBoxLayout()
        self.back_btn = QPushButton()
        self.back_btn.clicked.connect(self._go_back)
        self.next_btn = QPushButton()
        self.next_btn.setObjectName("PrimaryButton")
        self.next_btn.clicked.connect(self._go_next)
        nav.addWidget(self.back_btn)
        nav.addStretch()
        nav.addWidget(self.next_btn)
        root.addLayout(nav)
        link_form_labels(self)

        self._update_nav_buttons()

    def _on_language_changed(self) -> None:
        code = self.lang_combo.currentData()
        i18n = get_i18n()
        i18n.set_language(code)
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if i18n.is_rtl else Qt.LayoutDirection.LeftToRight
        )
        self._apply_texts()

    def _apply_texts(self) -> None:
        self.setWindowTitle(tr("wizard.title"))
        self.title_lbl.setText(tr("wizard.title"))
        self.subtitle_lbl.setText(tr("wizard.subtitle"))

        self.step_indicator.setText(tr(f"wizard.{self.STEPS[self.stack.currentIndex()]}"))

        self.lbl_lang.setText(tr("wizard.language"))
        self.lbl_name.setText(tr("wizard.student_name"))
        self.name_edit.setPlaceholderText(tr("wizard.student_name_placeholder"))
        self.lbl_avatar.setText(tr("wizard.profile_icon"))
        for index in range(self.avatar_combo.count()):
            key = str(self.avatar_combo.itemData(index))
            self.avatar_combo.setItemText(index, tr(f"avatar.{key}"))
            self.avatar_combo.setItemIcon(index, icon(AVATAR_ICONS.get(key, "user"), current_palette().text))

        self.lbl_pwd.setText(tr("wizard.parent_password"))
        self.lbl_pwd_confirm.setText(tr("wizard.parent_password_confirm"))
        self.pwd_hint.setText(tr("wizard.password_hint"))

        self.lbl_default_dur.setText(tr("wizard.default_duration"))
        self.apply_default_btn.setText(tr("wizard.apply_default_weekdays"))
        for dow, (dlbl, spin, rest_cb) in self.day_rows.items():
            dlbl.setText(tr(f"days.{dow}"))
            spin.setSuffix(f" {tr('common.minutes')}")
            rest_cb.setText(tr("wizard.rest_day"))
            spin.setAccessibleName(tr(f"days.{dow}"))
            rest_cb.setAccessibleName(f"{tr(f'days.{dow}')}: {tr('wizard.rest_day')}")

        self.lbl_email.setText(tr("wizard.parent_email"))
        self.lbl_whatsapp.setText(tr("wizard.parent_whatsapp"))
        self.lbl_camera.setText(tr("wizard.camera_select"))
        self.refresh_cam_btn.setText(tr("wizard.refresh_cameras"))
        self.consent.retranslate()

        self.back_btn.setText(tr("common.back"))
        self._update_nav_buttons()

    def _apply_default_duration(self) -> None:
        val = self.default_spin.value()
        for dow in range(6):  # Mon-Sat
            _, spin, rest_cb = self.day_rows[dow]
            rest_cb.setChecked(False)
            spin.setEnabled(True)
            spin.setValue(val)

    def _refresh_cameras(self) -> None:
        self._cameras_searched = True
        self.camera_combo.clear()
        cams = CameraManager.list_available_cameras()
        if not cams:
            self.camera_combo.addItem(f"{tr('camera.numbered', number=0)} ({tr('common.not_available')})", 0)
        else:
            for c in cams:
                self.camera_combo.addItem(camera_label(c), c.index)

    def _update_nav_buttons(self) -> None:
        idx = self.stack.currentIndex()
        self.back_btn.setEnabled(idx > 0)
        self.next_btn.setText(tr("common.finish") if idx == self.CAMERA else tr("common.next"))
        self.step_indicator.setText(tr(f"wizard.{self.STEPS[self.stack.currentIndex()]}"))

    def _go_back(self) -> None:
        idx = self.stack.currentIndex()
        if idx > 0:
            self.stack.setCurrentIndex(idx - 1)
            self._update_nav_buttons()

    def _go_next(self) -> None:
        idx = self.stack.currentIndex()
        if idx == 0:
            if not self.name_edit.text().strip():
                QMessageBox.warning(self, tr("common.warning"), tr("wizard.err_student_name"))
                return
            self.stack.setCurrentIndex(self.PRIVACY)
            self._update_nav_buttons()
        elif idx == self.PRIVACY:
            if not self.consent.is_accepted():
                QMessageBox.warning(self, tr("common.warning"), tr("privacy.err_consent"))
                return
            self.stack.setCurrentIndex(self.PASSWORD)
            self._update_nav_buttons()
        elif idx == self.PASSWORD:
            p1 = self.pwd_edit.text()
            p2 = self.pwd_confirm_edit.text()
            if len(p1) < ParentAuthManager.MIN_PASSWORD_LENGTH:
                QMessageBox.warning(self, tr("common.warning"), tr("wizard.err_password_short"))
                return
            if p1 != p2:
                QMessageBox.warning(self, tr("common.warning"), tr("wizard.err_password_mismatch"))
                return
            self.stack.setCurrentIndex(self.SCHEDULE)
            self._update_nav_buttons()
        elif idx == self.SCHEDULE:
            self.stack.setCurrentIndex(self.CAMERA)
            if not self._cameras_searched:
                self._refresh_cameras()
            self._update_nav_buttons()
        elif idx == self.CAMERA:
            schedule: dict[int, tuple[int, bool]] = {}
            for dow, (_, spin, rest_cb) in self.day_rows.items():
                is_rest = rest_cb.isChecked() or spin.value() <= 0
                schedule[dow] = (0 if is_rest else spin.value(), is_rest)

            self.result_data = FirstLaunchResult(
                student_name=self.name_edit.text().strip(),
                avatar_icon=str(self.avatar_combo.currentData()),
                language=str(self.lang_combo.currentData()),
                parent_password=self.pwd_edit.text(),
                weekly_schedule=schedule,
                parent_email=self.email_edit.text().strip(),
                parent_whatsapp=self.whatsapp_edit.text().strip(),
                camera_index=int(self.camera_combo.currentData() or 0),
                share_metrics=self.consent.metrics_allowed(),
            )
            self.accept()
