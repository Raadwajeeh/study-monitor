"""Parent password verification dialog with recovery by code."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.core.authentication import ParentAuthManager
from app.localization import tr
from app.ui.dialogs.recovery_code_dialog import RecoveryCodeDialog


class ParentAuthDialog(QDialog):
    """Prompts for the parent password before unlocking Parent Mode."""

    def __init__(self, auth_manager: ParentAuthManager, parent=None) -> None:
        super().__init__(parent)
        self.auth_manager = auth_manager
        self.setWindowTitle(tr("parent.auth_title"))
        self.setMinimumWidth(440)
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 24, 26, 22)
        layout.setSpacing(12)
        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_password_page())
        self.pages.addWidget(self._build_recovery_page())
        layout.addWidget(self.pages)

        self.error_lbl = QLabel("")
        self.error_lbl.setObjectName("ErrorText")
        self.error_lbl.setWordWrap(True)
        self.error_lbl.hide()
        layout.addWidget(self.error_lbl)

        buttons = QHBoxLayout()
        self.switch_btn = QPushButton()
        self.switch_btn.setAutoDefault(False)
        self.switch_btn.clicked.connect(lambda: self._show_page(1 - self.pages.currentIndex()))
        cancel_btn = QPushButton(tr("common.cancel"))
        cancel_btn.setAutoDefault(False)
        cancel_btn.clicked.connect(self.reject)
        self.confirm_btn = QPushButton(tr("common.confirm"))
        self.confirm_btn.setObjectName("PrimaryButton")
        self.confirm_btn.setDefault(True)
        self.confirm_btn.clicked.connect(self._confirm)
        buttons.addWidget(self.switch_btn)
        buttons.addStretch()
        buttons.addWidget(cancel_btn)
        buttons.addWidget(self.confirm_btn)
        layout.addLayout(buttons)
        self._show_page(0)

    @staticmethod
    def _password_field() -> QLineEdit:
        field = QLineEdit()
        field.setEchoMode(QLineEdit.EchoMode.Password)
        return field

    @staticmethod
    def _page(title_key: str, text: str) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        title = QLabel(tr(title_key))
        title.setObjectName("SectionTitle")
        prompt = QLabel(text)
        prompt.setWordWrap(True)
        prompt.setObjectName("MutedText")
        layout.addWidget(title)
        layout.addWidget(prompt)
        return page, layout

    def _build_password_page(self) -> QWidget:
        page, layout = self._page("parent.auth_title", tr("parent.auth_prompt"))
        self.pwd_edit = self._password_field()
        self.pwd_edit.setAccessibleName(tr("wizard.parent_password"))
        layout.addWidget(self.pwd_edit)
        layout.addStretch()
        return page

    def _build_recovery_page(self) -> QWidget:
        available = self.auth_manager.has_recovery_code()
        page, layout = self._page("recovery.reset_title", tr("recovery.reset_prompt") if available else tr("recovery.unavailable"))
        form = QFormLayout()
        self.code_edit = QLineEdit()
        self.code_edit.setPlaceholderText("XXXX-XXXX-XXXX-XXXX")
        self.new_pwd_edit = self._password_field()
        self.repeat_pwd_edit = self._password_field()
        form.addRow(tr("recovery.code"), self.code_edit)
        form.addRow(tr("parent.new_password"), self.new_pwd_edit)
        form.addRow(tr("parent.confirm_password"), self.repeat_pwd_edit)
        for field in (self.code_edit, self.new_pwd_edit, self.repeat_pwd_edit):
            field.setEnabled(available)
        layout.addLayout(form)
        return page

    def _show_page(self, index: int) -> None:
        self.pages.setCurrentIndex(index)
        self.error_lbl.hide()
        self.switch_btn.setText(tr("common.back") if index else tr("recovery.forgot"))
        self.confirm_btn.setEnabled(index == 0 or self.auth_manager.has_recovery_code())
        (self.code_edit if index else self.pwd_edit).setFocus()

    def _confirm(self) -> None:
        if self.pages.currentIndex() == 0:
            self._attempt_unlock()
        else:
            self._attempt_recovery()

    def _attempt_unlock(self) -> None:
        ok, lock_remaining = self.auth_manager.verify_password(self.pwd_edit.text())
        if ok:
            self.accept()
            return
        self._show_error(tr("parent.auth_wrong"), lock_remaining)
        self.pwd_edit.clear()
        self.pwd_edit.setFocus()

    def _attempt_recovery(self) -> None:
        new_password = self.new_pwd_edit.text()
        if len(new_password) < self.auth_manager.MIN_PASSWORD_LENGTH:
            self._show_error(tr("wizard.err_password_short"))
            return
        if new_password != self.repeat_pwd_edit.text():
            self._show_error(tr("wizard.err_password_mismatch"))
            return
        ok, lock_remaining = self.auth_manager.reset_password_with_recovery_code(self.code_edit.text(), new_password)
        if not ok:
            self._show_error(tr("recovery.wrong_code"), lock_remaining)
            return
        # The used code is invalid now, so the parent needs its successor.
        RecoveryCodeDialog(self.auth_manager.create_recovery_code(), self).exec()
        self.accept()

    def _show_error(self, message: str, lock_remaining: int | None = None) -> None:
        if lock_remaining is not None:
            message = f"{message} {tr('parent.auth_locked', seconds=lock_remaining)}"
        self.error_lbl.setText(message)
        self.error_lbl.show()
