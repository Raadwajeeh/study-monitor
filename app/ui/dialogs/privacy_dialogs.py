"""Privacy notice, terms, and the consent that precedes any use of the camera."""

from __future__ import annotations

import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QTextBrowser, QVBoxLayout, QWidget,
)

from app.config import LEGAL_DIR
from app.localization import get_i18n, tr

PUBLISHER_FIELDS = ("name", "address", "email", "phone", "kvk", "vat")


def publisher_section() -> str:
    """Contact details from publisher.json; says so when they are not filled in."""
    try:
        details = json.loads((LEGAL_DIR / "publisher.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        details = {}
    rows = [f"- {tr(f'publisher.{key}')}: {details[key]}" for key in PUBLISHER_FIELDS if str(details.get(key, "")).strip()]
    return f"\n\n## {tr('publisher.title')}\n\n" + ("\n".join(rows) if rows else tr("publisher.missing"))


def legal_text(kind: str) -> str:
    """``privacy`` or ``terms`` in the language of the application, as Markdown."""
    path = LEGAL_DIR / f"{kind}.{get_i18n().language}.md"
    return path.read_text(encoding="utf-8") + publisher_section()


class LegalTextDialog(QDialog):
    def __init__(self, kind: str, parent=None) -> None:
        super().__init__(parent)
        title = tr("privacy.read_notice") if kind == "privacy" else tr("privacy.read_terms")
        self.setWindowTitle(title)
        self.resize(720, 640)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        self.view = QTextBrowser()
        self.view.setAccessibleName(title)
        self.view.setOpenExternalLinks(True)
        self.view.setMarkdown(legal_text(kind))
        layout.addWidget(self.view)
        close = QPushButton(tr("common.close"))
        close.setObjectName("PrimaryButton")
        close.clicked.connect(self.accept)
        layout.addWidget(close, 0, Qt.AlignmentFlag.AlignTrailing)
        self.view.setFocus()


class ConsentPanel(QFrame):
    """Summary, full texts, required consent, and a separate optional one."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 16, 20, 16)
        outer.setSpacing(12)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        inner.setObjectName("Plain")
        text_box = QVBoxLayout(inner)
        text_box.setContentsMargins(0, 0, 8, 0)
        self.summary_lbl = QLabel()
        self.summary_lbl.setWordWrap(True)
        self.summary_lbl.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeading)
        text_box.addWidget(self.summary_lbl)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)

        row = QHBoxLayout()
        self.notice_btn = QPushButton()
        self.notice_btn.clicked.connect(lambda: LegalTextDialog("privacy", self).exec())
        self.terms_btn = QPushButton()
        self.terms_btn.clicked.connect(lambda: LegalTextDialog("terms", self).exec())
        row.addWidget(self.notice_btn)
        row.addWidget(self.terms_btn)
        row.addStretch()
        outer.addLayout(row)

        # A check box cannot wrap its text, so the text is a label beside it.
        self.consent_cb, self.consent_lbl = self._add_choice(outer)
        self.metrics_cb, self.metrics_lbl = self._add_choice(outer)
        self.retranslate()

    @staticmethod
    def _add_choice(outer: QVBoxLayout) -> tuple[QCheckBox, QLabel]:
        row = QHBoxLayout()
        row.setSpacing(8)
        box, text = QCheckBox(), QLabel()
        text.setWordWrap(True)
        text.setBuddy(box)
        row.addWidget(box, 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(text, 1)
        outer.addLayout(row)
        return box, text

    def retranslate(self) -> None:
        self.summary_lbl.setText(tr("privacy.summary"))
        self.notice_btn.setText(tr("privacy.read_notice"))
        self.terms_btn.setText(tr("privacy.read_terms"))
        for box, text, key in (
            (self.consent_cb, self.consent_lbl, "privacy.consent"), (self.metrics_cb, self.metrics_lbl, "privacy.metrics_consent"),
        ):
            text.setText(tr(key))
            box.setAccessibleName(tr(key))
        self.metrics_lbl.setText(f"{tr('privacy.metrics_consent')}\n{tr('privacy.metrics_note')}")

    def is_accepted(self) -> bool:
        return self.consent_cb.isChecked()

    def metrics_allowed(self) -> bool:
        return self.metrics_cb.isChecked()


class PrivacyConsentDialog(QDialog):
    """Asks an existing installation; refusing closes the application."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("privacy.dialog_title"))
        self.setModal(True)
        self.resize(660, 580)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 24, 26, 22)
        layout.setSpacing(12)
        title = QLabel(tr("privacy.dialog_title"))
        title.setObjectName("SectionTitle")
        prompt = QLabel(tr("privacy.dialog_prompt"))
        prompt.setObjectName("MutedText")
        prompt.setWordWrap(True)
        self.panel = ConsentPanel()
        layout.addWidget(title)
        layout.addWidget(prompt)
        layout.addWidget(self.panel, 1)
        row = QHBoxLayout()
        decline = QPushButton(tr("privacy.decline"))
        decline.setAutoDefault(False)
        decline.clicked.connect(self.reject)
        self.accept_btn = QPushButton(tr("privacy.accept"))
        self.accept_btn.setObjectName("PrimaryButton")
        self.accept_btn.setEnabled(False)
        self.accept_btn.clicked.connect(self.accept)
        self.panel.consent_cb.toggled.connect(self.accept_btn.setEnabled)
        row.addWidget(decline)
        row.addStretch()
        row.addWidget(self.accept_btn)
        layout.addLayout(row)
