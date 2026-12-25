"""Coordinates local, SMTP email, and manual WhatsApp completion notifications."""

from __future__ import annotations

import logging
from typing import Optional

from PySide6.QtCore import QObject, Signal

from app.core.formatting import format_duration_hms
from app.database.models import DailyTask, NotificationRecord, StudentProfile
from app.database.repositories import DailyTaskRepository, NotificationRepository, SettingsRepository
from app.localization import tr
from app.services.email_service import CredentialStore, EmailSendWorker, SmtpConfig
from app.services.whatsapp_service import WhatsAppService

logger = logging.getLogger(__name__)


class NotificationService(QObject):
    """Handles completion notifications cleanly and prevents duplicates."""

    local_notification_requested = Signal(str, str)  # title, body
    email_status_updated = Signal(int, str, str)     # notification_id, status, error

    def __init__(
        self,
        settings_repo: SettingsRepository,
        notif_repo: NotificationRepository,
        task_repo: DailyTaskRepository,
        credential_store: CredentialStore,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.settings_repo = settings_repo
        self.notif_repo = notif_repo
        self.task_repo = task_repo
        self.credential_store = credential_store
        self._active_workers: list[EmailSendWorker] = []

    def get_smtp_config(self) -> SmtpConfig:
        return SmtpConfig(
            enabled=bool(self.settings_repo.get("email_enabled", False)),
            server=str(self.settings_repo.get("smtp_server", "")),
            port=int(self.settings_repo.get("smtp_port", 587)),
            encryption=str(self.settings_repo.get("smtp_encryption", "STARTTLS")),
            sender_email=str(self.settings_repo.get("smtp_sender", "")),
            username=str(self.settings_repo.get("smtp_username", "")),
            recipient_email=str(self.settings_repo.get("parent_email", "")),
        )

    def build_completion_message(self, student: StudentProfile, task: DailyTask) -> tuple[str, str]:
        subject = tr("email.subject", student=student.name)
        body = tr(
            "whatsapp.template",
            student=student.name,
            target=format_duration_hms(task.required_seconds),
            actual=format_duration_hms(task.credited_seconds),
            date=task.task_date,
        )
        return subject, body

    def notify_task_completed(self, student: StudentProfile, task: DailyTask) -> Optional[NotificationRecord]:
        """Trigger completion notifications exactly once per daily task.

        Returns the prepared WhatsApp NotificationRecord if WhatsApp sharing is enabled.
        """
        fresh_task = self.task_repo.get_by_id(task.id)
        if fresh_task is None or fresh_task.completion_notified:
            return None

        self.task_repo.mark_completion_notified(fresh_task.id)
        subject, body = self.build_completion_message(student, fresh_task)

        # 1. Local in-app notification (always works offline)
        self.notif_repo.create(
            student_id=student.id,
            daily_task_id=fresh_task.id,
            channel="LOCAL",
            recipient=student.name,
            subject=subject,
            body=body,
            status="SHOWN",
        )
        self.local_notification_requested.emit(tr("completion.title"), body)

        # 2. Optional SMTP email notification in background
        smtp_cfg = self.get_smtp_config()
        if smtp_cfg.enabled and smtp_cfg.recipient_email:
            rec = self.notif_repo.create(
                student_id=student.id,
                daily_task_id=fresh_task.id,
                channel="EMAIL",
                recipient=smtp_cfg.recipient_email,
                subject=subject,
                body=body,
                status="PENDING",
            )
            self._dispatch_email_worker(rec.id, smtp_cfg, subject, body)

        # 3. Optional WhatsApp manual-share record (never auto-sent)
        wa_record: Optional[NotificationRecord] = None
        wa_enabled = bool(self.settings_repo.get("whatsapp_enabled", True))
        wa_phone = str(self.settings_repo.get("parent_whatsapp", ""))
        if wa_enabled and wa_phone:
            wa_record = self.notif_repo.create(
                student_id=student.id,
                daily_task_id=fresh_task.id,
                channel="WHATSAPP",
                recipient=wa_phone,
                subject=subject,
                body=body,
                status="PREPARED",
            )
        return wa_record

    def retry_email_notification(self, notification_id: int) -> None:
        rec = self.notif_repo.get_by_id(notification_id)
        if rec is None or rec.channel != "EMAIL":
            return
        cfg = self.get_smtp_config()
        if not cfg.recipient_email:
            cfg.recipient_email = rec.recipient
        self.notif_repo.update_status(rec.id, "PENDING", "")
        self._dispatch_email_worker(rec.id, cfg, rec.subject, rec.body)

    def send_test_email(self, student_id: int, config: SmtpConfig, password: Optional[str]) -> int:
        subject = tr("email.test_subject")
        body = tr("email.test_body")
        rec = self.notif_repo.create(
            student_id=student_id,
            daily_task_id=None,
            channel="EMAIL",
            recipient=config.recipient_email,
            subject=subject,
            body=body,
            status="PENDING",
        )
        worker = EmailSendWorker(rec.id, config, password, subject, body, self)
        worker.finished_delivery.connect(self._on_email_finished)
        worker.finished.connect(lambda w=worker: self._cleanup_worker(w))
        self._active_workers.append(worker)
        worker.start()
        return rec.id

    def open_whatsapp_share(self, notification_id: Optional[int], phone: str, message: str) -> bool:
        opened = WhatsAppService.open_in_browser(phone, message)
        if notification_id is not None and opened:
            self.notif_repo.update_status(notification_id, "OPENED_FOR_MANUAL_SENDING", "")
        return opened

    def _dispatch_email_worker(
        self, notification_id: int, config: SmtpConfig, subject: str, body: str
    ) -> None:
        pwd = self.credential_store.get_smtp_password(config.username)
        worker = EmailSendWorker(notification_id, config, pwd, subject, body, self)
        worker.finished_delivery.connect(self._on_email_finished)
        worker.finished.connect(lambda w=worker: self._cleanup_worker(w))
        self._active_workers.append(worker)
        worker.start()

    def _on_email_finished(self, notification_id: int, success: bool, error_message: str) -> None:
        status = "SENT" if success else "FAILED"
        self.notif_repo.update_status(notification_id, status, error_message)
        self.email_status_updated.emit(notification_id, status, error_message)

    def _cleanup_worker(self, worker: EmailSendWorker) -> None:
        if worker in self._active_workers:
            self._active_workers.remove(worker)
        worker.deleteLater()
