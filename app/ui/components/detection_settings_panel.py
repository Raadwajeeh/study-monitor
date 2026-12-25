"""Parent settings for detection, timer rules and the session camera.

Every control on this panel changes the behaviour of a study session. Values of
retired settings stay in the database untouched but are no longer offered.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from app.config import (
    CUSTOM_SENSITIVITY, DETECTION_SENSITIVITY, DetectionThresholds, matching_sensitivity, upgrade_stored_thresholds,
)
from app.database.repositories import SettingsRepository
from app.localization import tr
from app.ui.components.widgets import SegmentedControl, card, label, set_button_icon
from app.ui.themes.theme import current_palette
from app.vision.camera_selection import (
    calibration_profile, configured_resolution, select_camera, selected_camera_index,
)

RESOLUTIONS = ((640, 480), (1280, 720), (1920, 1080))
PERFORMANCE_PROFILES = ("economy", "balanced", "high_accuracy")
SELECTABLE_CAMERAS = 5

# setting: (minimum, maximum, step); confidences have a step below one.
PRESENCE_FIELDS = {
    "absence_confirmation_seconds": (1.0, 60.0, 1.0),
    "return_confirmation_seconds": (1.0, 30.0, 1.0),
    "frame_stale_seconds": (0.5, 10.0, 0.5),
    "stillness_prompt_seconds": (30.0, 900.0, 10.0),
    "stillness_response_seconds": (10.0, 120.0, 5.0),
}
INDICATOR_FIELDS = {
    "phone_interaction_confirmation_seconds": (2.0, 60.0, 1.0),
    "phone_min_confidence": (0.10, 0.95, 0.05),
    "book_min_confidence": (0.10, 0.95, 0.05),
    "laptop_min_confidence": (0.10, 0.95, 0.05),
}
CONFIDENCE_FIELDS = {
    "person_min_confidence": (0.10, 0.95, 0.05),
    "body_min_confidence": (0.10, 0.95, 0.05),
    "face_min_confidence": (0.10, 0.95, 0.05),
}
SESSION_FIELDS = {
    "warning_cooldown_seconds": (5.0, 300.0, 5.0),
    "autosave_interval_seconds": (1.0, 60.0, 1.0),
}
SWITCHES = ("presence_prompt_enabled", "phone_detection_enabled", "phone_blocking_enabled")


class DetectionSettingsPanel(QWidget):
    """Loads, validates and stores detection settings; owns no other state."""

    calibration_requested = Signal(int)

    def __init__(self, settings_repo: SettingsRepository, parent=None) -> None:
        super().__init__(parent)
        self.settings_repo = settings_repo
        self.fields: dict[str, QDoubleSpinBox] = {}
        self.switches: dict[str, QCheckBox] = {}
        self._captions: dict[str, QLabel] = {}
        root = QVBoxLayout(self); root.setContentsMargins(0, 0, 0, 0); root.setSpacing(16)
        self._build_sensitivity_card(root)
        self._build_camera_card(root)
        self.advanced_btn = QPushButton(); self.advanced_btn.setCheckable(True)
        self.advanced_btn.toggled.connect(self._show_advanced)
        root.addWidget(self.advanced_btn, 0, Qt.AlignmentFlag.AlignLeading)
        self.advanced = QWidget(); advanced_layout = QVBoxLayout(self.advanced)
        advanced_layout.setContentsMargins(0, 0, 0, 0); advanced_layout.setSpacing(16)
        for title, fields in (
            ("presence", PRESENCE_FIELDS), ("indicators", INDICATOR_FIELDS),
            ("sensitivity", CONFIDENCE_FIELDS), ("session", SESSION_FIELDS),
        ):
            form = self._add_card(advanced_layout, title)
            for name, limits in fields.items():
                self._add_number(form, name, limits)
        root.addWidget(self.advanced); self.advanced.hide()
        for name in DETECTION_SENSITIVITY["balanced"]:
            self.fields[name].valueChanged.connect(self._show_matching_level)
        self.switches["phone_detection_enabled"].toggled.connect(self.switches["phone_blocking_enabled"].setEnabled)
        self.retranslate()

    def _add_card(self, root: QVBoxLayout, name: str) -> QFormLayout:
        frame, layout = card()
        title = label("SectionTitle"); layout.addWidget(title)
        note = label("MutedText", wrap=True); layout.addWidget(note)
        self._captions[f"title.{name}"], self._captions[f"note.{name}"] = title, note
        form = QFormLayout(); form.setHorizontalSpacing(20); form.setVerticalSpacing(12); layout.addLayout(form); root.addWidget(frame)
        return form

    def _add_number(self, form: QFormLayout, name: str, limits: tuple[float, float, float]) -> None:
        minimum, maximum, step = limits
        field = QDoubleSpinBox(); field.setRange(minimum, maximum); field.setSingleStep(step)
        field.setDecimals(2 if step < 0.5 else 1)
        self.fields[name] = field; self._captions[name] = QLabel(); form.addRow(self._captions[name], field)

    def _build_sensitivity_card(self, root: QVBoxLayout) -> None:
        form = self._add_card(root, "level")
        self.level_control = SegmentedControl(); self.level_control.changed.connect(self._apply_level)
        self.level_note = label(wrap=True)
        form.addRow(self.level_control); form.addRow(self.level_note)
        for name in SWITCHES:
            self.switches[name] = QCheckBox(); form.addRow(self.switches[name])

    def _apply_level(self, level: str) -> None:
        for name, value in DETECTION_SENSITIVITY[level].items():
            self.fields[name].setValue(value)
        self._show_matching_level()

    def _show_matching_level(self, _value: float = 0.0) -> None:
        """The switch always describes the numbers, also after a manual change."""
        level = self._level()
        self.level_control.set_value(level)
        values = {name: self.fields[name].value() for name in DETECTION_SENSITIVITY["balanced"]}
        self.level_note.setText(
            tr("detection.level_custom_note") if level == CUSTOM_SENSITIVITY else tr(
                f"detection.level_{level}_note", phone=int(values["phone_interaction_confirmation_seconds"]),
                absence=int(values["absence_confirmation_seconds"]),
            )
        )

    def _level(self) -> str:
        return matching_sensitivity({name: field.value() for name, field in self.fields.items()})

    def _show_advanced(self, shown: bool) -> None:
        self.advanced.setVisible(shown)
        self.advanced_btn.setText(tr("detection.hide_advanced") if shown else tr("detection.show_advanced"))

    def _build_camera_card(self, root: QVBoxLayout) -> None:
        form = self._add_card(root, "camera")
        self.camera_combo = QComboBox(); self.camera_combo.currentIndexChanged.connect(self._show_calibration_state)
        self.resolution_combo = QComboBox()
        for width, height in RESOLUTIONS: self.resolution_combo.addItem(f"{width}x{height}", (width, height))
        self.performance_combo = QComboBox()
        self.region_cb = QCheckBox(); self.debug_cb = QCheckBox()
        self.calibration_state = QLabel(); self.calibration_state.setWordWrap(True)
        self.calibrate_btn = QPushButton(); self.calibrate_btn.clicked.connect(lambda: self.calibration_requested.emit(int(self.camera_combo.currentData() or 0)))
        for name, widget in (("camera", self.camera_combo), ("resolution", self.resolution_combo), ("performance", self.performance_combo)):
            self._captions[name] = QLabel(); form.addRow(self._captions[name], widget)
        form.addRow(self.calibration_state); form.addRow("", self.calibrate_btn); form.addRow(self.region_cb); form.addRow(self.debug_cb)

    # ------------------------------------------------------------- contents
    def retranslate(self) -> None:
        for name, caption in self._captions.items(): caption.setText(tr(f"detection.{name}"))
        self.level_control.set_options([(tr(f"detection.level_{name}"), name) for name in DETECTION_SENSITIVITY])
        self._show_advanced(self.advanced_btn.isChecked())
        set_button_icon(self.advanced_btn, "sliders-horizontal", current_palette().text)
        self._show_matching_level()
        for name, switch in self.switches.items(): switch.setText(tr(f"detection.{name}"))
        for name, field in self.fields.items():
            if field.singleStep() >= 0.5: field.setSuffix(f" {tr('common.seconds')}")
        self.region_cb.setText(tr("detection.study_region_enabled")); self.debug_cb.setText(tr("detection.debug_mode"))
        self.calibrate_btn.setText(tr("detection.open_calibration"))
        self._fill(self.performance_combo, [(tr(f"detection.performance_{name}"), name) for name in PERFORMANCE_PROFILES])
        self._fill(self.camera_combo, [(tr("camera.numbered", number=index), index) for index in range(SELECTABLE_CAMERAS)])
        self._show_calibration_state()

    @staticmethod
    def _fill(combo: QComboBox, items: list[tuple[str, object]]) -> None:
        """Replace item texts while keeping the current choice."""
        current = combo.currentData()
        combo.blockSignals(True); combo.clear()
        for text, value in items: combo.addItem(text, value)
        combo.setCurrentIndex(max(0, combo.findData(current))); combo.blockSignals(False)

    def load(self) -> None:
        """Show the stored values in the current language."""
        self.retranslate()
        stored = upgrade_stored_thresholds(self.settings_repo.get("thresholds", {}))
        defaults = DetectionThresholds()
        for name, field in self.fields.items(): field.setValue(float(stored.get(name, getattr(defaults, name))))
        for name, switch in self.switches.items(): switch.setChecked(bool(stored.get(name, getattr(defaults, name))))
        self.switches["phone_blocking_enabled"].setEnabled(self.switches["phone_detection_enabled"].isChecked())
        configuration = self.settings_repo.get("camera_configuration", {}) or {}
        index = selected_camera_index(self.settings_repo)
        if self.camera_combo.findData(index) < 0: self.camera_combo.addItem(tr("camera.numbered", number=index), index)
        self.camera_combo.setCurrentIndex(self.camera_combo.findData(index))
        width, height = configured_resolution(configuration)
        if self.resolution_combo.findText(f"{width}x{height}") < 0: self.resolution_combo.addItem(f"{width}x{height}", (width, height))
        self.resolution_combo.setCurrentIndex(self.resolution_combo.findText(f"{width}x{height}"))
        self.performance_combo.setCurrentIndex(max(0, self.performance_combo.findData(configuration.get("performance_profile", "balanced"))))
        self.region_cb.setChecked(bool(configuration.get("study_region_enabled", True)))
        self.debug_cb.setChecked(bool(configuration.get("debug_mode", False)))
        self._show_calibration_state()

    def save(self) -> dict[str, object]:
        """Store the shown values and return the thresholds for the audit log."""
        thresholds = dict(self.settings_repo.get("thresholds", {}) or {})
        changed = {name: field.value() for name, field in self.fields.items()}
        changed.update({name: switch.isChecked() for name, switch in self.switches.items()})
        changed["sensitivity"] = self._level()
        thresholds.update(changed)
        self.settings_repo.set("thresholds", thresholds)
        configuration = dict(self.settings_repo.get("camera_configuration", {}) or {})
        configuration.update({
            "resolution": self.resolution_combo.currentText(),
            "performance_profile": self.performance_combo.currentData(),
            "study_region_enabled": self.region_cb.isChecked(),
            "debug_mode": self.debug_cb.isChecked(),
        })
        self.settings_repo.set("camera_configuration", configuration)
        select_camera(self.settings_repo, int(self.camera_combo.currentData() or 0))
        self._show_calibration_state()
        return changed

    def _show_calibration_state(self, _index: int = -1) -> None:
        configuration = self.settings_repo.get("camera_configuration", {}) or {}
        profile = calibration_profile(configuration, int(self.camera_combo.currentData() or 0))
        self.calibration_state.setText(
            tr("detection.not_calibrated") if profile is None else tr("detection.calibrated", quality=profile.overall_quality)
        )
