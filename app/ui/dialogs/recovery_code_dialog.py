"""Shows a freshly created recovery code exactly once."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from app.localization import tr
from app.ui.themes.theme import current_palette


class RecoveryCodeDialog(QDialog):
    """The code cannot be shown again, so closing requires a confirmation."""

    def __init__(self, code: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("recovery.title")); self.setMinimumWidth(460); self.setModal(True)
        layout = QVBoxLayout(self); layout.setContentsMargins(26, 24, 26, 22); layout.setSpacing(12)
        title = QLabel(tr("recovery.title")); title.setObjectName("SectionTitle")
        explanation = QLabel(tr("recovery.explanation")); explanation.setWordWrap(True)
        self.code_lbl = QLabel(code); self.code_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.code_lbl.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.code_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.code_lbl.setStyleSheet(f"background-color: {current_palette().track}; border-radius: 14px; padding: 16px; font-size: 22px; font-weight: 700;")
        copy = QPushButton(tr("recovery.copy")); copy.clicked.connect(lambda: QApplication.clipboard().setText(code))
        self.saved_cb = QCheckBox(tr("recovery.saved"))
        self.close_btn = QPushButton(tr("common.close")); self.close_btn.setObjectName("PrimaryButton"); self.close_btn.setEnabled(False)
        self.saved_cb.toggled.connect(self.close_btn.setEnabled); self.close_btn.clicked.connect(self.accept)
        buttons = QHBoxLayout(); buttons.addWidget(copy); buttons.addStretch(); buttons.addWidget(self.close_btn)
        for widget in (title, explanation, self.code_lbl, self.saved_cb): layout.addWidget(widget)
        layout.addLayout(buttons)

    def reject(self) -> None:
        """Escape and the window button do nothing until the code was saved."""
        if self.saved_cb.isChecked():
            super().reject()
