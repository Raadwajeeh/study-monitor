"""Optional SMTP email notification service with OS keyring integration."""

from __future__ import annotations

import logging
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Optional

import keyring
from keyring.errors import KeyringError, NoKeyringError
from PySide6.QtCore import QThread, Signal

from app.config import KEYRING_SERVICE_NAME
from app.localization import tr

logger = logging.getLogger(__name__)


@dataclass
class SmtpConfig:
    enabled: bool = False
    server: str = ""
    port: int = 587
    encryption: str = "STARTTLS"  # STARTTLS or SSL
    sender_email: str = ""
    username: str = ""
    recipient_email: str = ""


class CredentialStore:
    """Wrapper around OS secure credential storage (keyring)."""

    def __init__(self) -> None:
        self._in_memory_fallback: Optional[str] = None

    @staticmethod
    def is_secure_storage_available() -> bool:
        try:
            backend = keyring.get_keyring()
            name = type(backend).__name__.lower()
            return "fail" not in name and "null" not in name
        except Exception:
            return False

    def save_smtp_password(self, username: str, password: str) -> tuple[bool, str]:
        """Store SMTP password in OS keyring. Never falls back to disk plaintext."""
        self._in_memory_fallback = password
        if not username:
            return False, tr("email.err_username")
        if not self.is_secure_storage_available():
            return (
                False,
                tr("email.err_storage"),
            )
        try:
            keyring.set_password(KEYRING_SERVICE_NAME, username, password)
            return True, ""
        except (NoKeyringError, KeyringError, Exception) as exc:
            logger.warning("Failed storing SMTP password in keyring: %s", exc)
            return False, f"Keyring error: {exc}"

    def get_smtp_password(self, username: str) -> Optional[str]:
        if username and self.is_secure_storage_available():
            try:
                val = keyring.get_password(KEYRING_SERVICE_NAME, username)
                if val:
                    return val
            except Exception as exc:
                logger.debug("Keyring lookup failed: %s", exc)
        return self._in_memory_fallback

    def delete_smtp_password(self, username: str) -> None:
        self._in_memory_fallback = None
        if username and self.is_secure_storage_available():
            try:
                keyring.delete_password(KEYRING_SERVICE_NAME, username)
            except Exception:
                pass


class EmailService:
    """Sends SMTP emails synchronously (invoked inside background worker)."""

    @staticmethod
    def send_email(
        config: SmtpConfig,
        password: Optional[str],
        subject: str,
        body: str,
        timeout: int = 15,
    ) -> tuple[bool, str]:
        if not config.server or not config.sender_email or not config.recipient_email:
            return False, tr("email.err_incomplete")

        msg = EmailMessage()
        msg["From"] = config.sender_email
        msg["To"] = config.recipient_email
        msg["Subject"] = subject
        msg.set_content(body)

        enc = (config.encryption or "STARTTLS").upper()
        if enc not in ("STARTTLS", "SSL"):
            # Without TLS the password and the child's data are readable on the way.
            return False, tr("email.err_encryption")
        try:
            if enc == "SSL":
                ctx = ssl.create_default_context()
                with smtplib.SMTP_SSL(config.server, int(config.port), timeout=timeout, context=ctx) as smtp:
                    if config.username and password:
                        smtp.login(config.username, password)
                    smtp.send_message(msg)
            else:
                with smtplib.SMTP(config.server, int(config.port), timeout=timeout) as smtp:
                    smtp.ehlo()
                    smtp.starttls(context=ssl.create_default_context())
                    smtp.ehlo()
                    if config.username and password:
                        smtp.login(config.username, password)
                    smtp.send_message(msg)
            return True, ""
        except smtplib.SMTPAuthenticationError as exc:
            return False, tr("email.err_login", error=exc)
        except (OSError, smtplib.SMTPException) as exc:
            return False, tr("email.err_delivery", error=exc)
        except Exception as exc:
            return False, tr("email.err_unexpected", error=exc)


class EmailSendWorker(QThread):
    """Background worker to deliver an email without blocking the UI."""

    finished_delivery = Signal(int, bool, str)  # notification_id, success, error_message

    def __init__(
        self,
        notification_id: int,
        config: SmtpConfig,
        password: Optional[str],
        subject: str,
        body: str,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.notification_id = notification_id
        self.config = config
        self.password = password
        self.subject = subject
        self.body = body

    def run(self) -> None:
        ok, err = EmailService.send_email(
            self.config, self.password, self.subject, self.body
        )
        self.finished_delivery.emit(self.notification_id, ok, err)
