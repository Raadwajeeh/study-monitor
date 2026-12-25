"""Daily study task completion celebration dialog."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from app.database.models import DailyTask, NotificationRecord
from app.core.formatting import format_duration_hms, format_timestamp
from app.localization import tr
from app.services.notification_service import NotificationService
from app.ui.components.icons import icon_pixmap
from app.ui.themes.theme import current_palette


class CompletionDialog(QDialog):
    """Confirms the finished daily task and offers a manual WhatsApp message."""

    def __init__(
        self,
        task: DailyTask,
        whatsapp_record: Optional[NotificationRecord],
        notification_service: NotificationService,
        whatsapp_phone: str,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.task = task
        self.whatsapp_record = whatsapp_record
        self.notification_service = notification_service
        self.whatsapp_phone = whatsapp_phone

        self.setWindowTitle(tr("completion.title"))
        self.setMinimumWidth(460)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 24)
        root.setSpacing(14)

        palette = current_palette()
        check_lbl = QLabel()
        check_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        check_lbl.setPixmap(icon_pixmap("check", palette.success, 38))
        check_lbl.setStyleSheet(f"background-color: {palette.success_bg}; border-radius: 36px;")
        check_lbl.setFixedSize(72, 72)

        icon_row = QHBoxLayout()
        icon_row.addStretch()
        icon_row.addWidget(check_lbl)
        icon_row.addStretch()
        root.addLayout(icon_row)

        title = QLabel(tr("completion.title"))
        title.setObjectName("PageTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        msg = QLabel(tr("completion.message"))
        msg.setWordWrap(True)
        msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(title)
        root.addWidget(msg)

        card = QFrame()
        card.setObjectName("Card")
        form = QFormLayout(card)
        form.setContentsMargins(16, 14, 16, 14)
        form.addRow(tr("completion.required"), QLabel(format_duration_hms(task.required_seconds)))
        form.addRow(tr("completion.completed"), QLabel(format_duration_hms(task.credited_seconds)))
        form.addRow(tr("completion.completed_at"), QLabel(format_timestamp(task.completed_at)))
        root.addWidget(card)

        btns = QHBoxLayout()
        if self.whatsapp_record is not None:
            wa_btn = QPushButton(tr("completion.whatsapp_share"))
            wa_btn.clicked.connect(self._open_whatsapp)
            btns.addWidget(wa_btn)

        close_btn = QPushButton(tr("completion.back_dashboard"))
        close_btn.setObjectName("PrimaryButton")
        close_btn.clicked.connect(self.accept)
        btns.addStretch()
        btns.addWidget(close_btn)
        root.addLayout(btns)

    def _open_whatsapp(self) -> None:
        if self.whatsapp_record is None:
            return
        self.notification_service.open_whatsapp_share(
            self.whatsapp_record.id,
            self.whatsapp_phone,
            self.whatsapp_record.body,
        )
