"""General Application Settings screen (theme, language, camera, sounds, privacy)."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.config import SUPPORTED_LANGUAGES
from app.database.repositories import SettingsRepository
from app.localization import tr
from app.ui.components.widgets import camera_label, card, label, link_form_labels
from app.ui.dialogs.privacy_dialogs import LegalTextDialog
from app.vision.camera_manager import CameraInfo, CameraManager
from app.vision.camera_selection import select_camera, selected_camera_index


class SettingsScreen(QWidget):
    """Non-administrative preferences accessible to the student."""

    settings_updated = Signal()

    def __init__(self, settings_repo: SettingsRepository, parent=None) -> None:
        super().__init__(parent)
        self.settings_repo = settings_repo
        self._cameras: list[CameraInfo] = []
        self._probed = False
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

        self.title_lbl = label("PageTitle")
        root.addWidget(self.title_lbl)

        # Appearance & Language card
        card1, v1 = card()
        self.sec1_lbl = label("SectionTitle")
        v1.addWidget(self.sec1_lbl)

        f1 = QFormLayout()
        f1.setHorizontalSpacing(20)
        f1.setVerticalSpacing(12)
        self.lbl_theme = QLabel()
        self.theme_combo = QComboBox()
        self.lbl_lang = QLabel()
        self.lang_combo = QComboBox()
        f1.addRow(self.lbl_theme, self.theme_combo)
        f1.addRow(self.lbl_lang, self.lang_combo)
        v1.addLayout(f1)
        root.addWidget(card1)

        # Camera & Audio card
        card2, v2 = card()
        self.sec2_lbl = label("SectionTitle")
        v2.addWidget(self.sec2_lbl)

        cam_row = QHBoxLayout()
        cam_row.setSpacing(10)
        self.camera_combo = QComboBox()
        self.refresh_cam_btn = QPushButton()
        self.refresh_cam_btn.clicked.connect(self._search_cameras)
        cam_row.addWidget(self.camera_combo, 1)
        cam_row.addWidget(self.refresh_cam_btn)

        f2 = QFormLayout()
        f2.setHorizontalSpacing(20)
        self.lbl_cam = QLabel()
        f2.addRow(self.lbl_cam, cam_row)
        v2.addLayout(f2)

        self.sounds_cb = QCheckBox()
        self.overlays_cb = QCheckBox()
        v2.addWidget(self.sounds_cb)
        v2.addWidget(self.overlays_cb)
        root.addWidget(card2)

        # Privacy & Parent Note card
        card3, v3 = card()
        self.sec3_lbl = label("SectionTitle")
        self.privacy_text = QLabel()
        self.privacy_text.setWordWrap(True)
        self.parent_note_lbl = label("MutedText")
        self.parent_note_lbl.setWordWrap(True)
        v3.addWidget(self.sec3_lbl)
        v3.addWidget(self.privacy_text)
        v3.addWidget(self.parent_note_lbl)
        legal_row = QHBoxLayout()
        self.read_privacy_btn = QPushButton()
        self.read_privacy_btn.clicked.connect(lambda: LegalTextDialog("privacy", self).exec())
        self.read_terms_btn = QPushButton()
        self.read_terms_btn.clicked.connect(lambda: LegalTextDialog("terms", self).exec())
        legal_row.addWidget(self.read_privacy_btn)
        legal_row.addWidget(self.read_terms_btn)
        legal_row.addStretch()
        v3.addLayout(legal_row)
        root.addWidget(card3)

        btn_row = QHBoxLayout()
        self.save_btn = QPushButton()
        self.save_btn.setObjectName("PrimaryButton")
        self.save_btn.clicked.connect(self._save)
        btn_row.addWidget(self.save_btn)
        btn_row.addStretch()
        root.addLayout(btn_row)
        root.addStretch()
        link_form_labels(self)

    def set_session_active(self, active: bool) -> None:
        """A running session owns the camera, so searching must wait."""
        self.refresh_cam_btn.setEnabled(not active)

    def refresh(self) -> None:
        self.title_lbl.setText(tr("settings.title"))
        self.sec1_lbl.setText(tr("settings.appearance"))
        self.lbl_theme.setText(tr("settings.theme"))
        self.lbl_lang.setText(tr("settings.language"))
        self.sec2_lbl.setText(tr("settings.camera_and_sound"))
        self.lbl_cam.setText(tr("settings.camera"))
        self.refresh_cam_btn.setText(tr("wizard.refresh_cameras"))
        self.sounds_cb.setText(tr("settings.enable_sounds"))
        self.overlays_cb.setText(tr("settings.show_overlays"))
        self.sec3_lbl.setText(tr("settings.privacy_about"))
        self.privacy_text.setText(tr("wizard.privacy_note") + "\n\n" + tr("session.privacy_info"))
        self.parent_note_lbl.setText(tr("settings.parent_note"))
        self.read_privacy_btn.setText(tr("privacy.read_notice"))
        self.read_terms_btn.setText(tr("privacy.read_terms"))
        self.save_btn.setText(tr("settings.save_settings"))

        cur_theme = str(self.settings_repo.get("theme", "light"))
        self.theme_combo.clear()
        self.theme_combo.addItem(tr("theme.light"), "light")
        self.theme_combo.addItem(tr("theme.dark"), "dark")
        self.theme_combo.setCurrentIndex(1 if cur_theme == "dark" else 0)

        cur_lang = str(self.settings_repo.get("language", "en"))
        self.lang_combo.clear()
        for code, name in SUPPORTED_LANGUAGES.items():
            self.lang_combo.addItem(name, code)
        idx = self.lang_combo.findData(cur_lang)
        if idx >= 0:
            self.lang_combo.setCurrentIndex(idx)

        self._show_known_cameras(selected_camera_index(self.settings_repo))

        self.sounds_cb.setChecked(bool(self.settings_repo.get("sounds_enabled", True)))
        self.overlays_cb.setChecked(bool(self.settings_repo.get("show_overlays", True)))

    def _show_known_cameras(self, selected: int) -> None:
        """List the cameras found earlier without opening any device.

        Probing switches camera lights on and takes seconds, so it happens only
        when the user presses the search button.
        """
        self.camera_combo.clear()
        for camera in self._cameras:
            self.camera_combo.addItem(camera_label(camera), camera.index)
        if self.camera_combo.findData(selected) < 0:
            name = tr("camera.numbered", number=selected)
            if self._probed:
                name = f"{name} ({tr('common.not_available')})"
            self.camera_combo.addItem(name, selected)
        self.camera_combo.setCurrentIndex(self.camera_combo.findData(selected))

    def _search_cameras(self) -> None:
        selected = int(self.camera_combo.currentData() or 0)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self._cameras = CameraManager.list_available_cameras()
        finally:
            QApplication.restoreOverrideCursor()
        self._probed = True
        self._show_known_cameras(selected)

    def _save(self) -> None:
        self.settings_repo.set("theme", self.theme_combo.currentData())
        self.settings_repo.set("language", self.lang_combo.currentData())
        select_camera(self.settings_repo, int(self.camera_combo.currentData() or 0))
        self.settings_repo.set("sounds_enabled", self.sounds_cb.isChecked())
        self.settings_repo.set("show_overlays", self.overlays_cb.isChecked())
        self.settings_updated.emit()
        QMessageBox.information(self, tr("common.success"), tr("settings.saved"))
