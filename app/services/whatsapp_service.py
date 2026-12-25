"""User-confirmed WhatsApp sharing service using official wa.me deep links."""

from __future__ import annotations

import re
from urllib.parse import quote

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices

from app.core.usage_metrics import original_environment


class WhatsAppService:
    """Prepares prefilled wa.me links for manual user-confirmed sending.

    Does NOT automate WhatsApp or send messages automatically.
    """

    @staticmethod
    def sanitize_phone(phone_number: str) -> str:
        return re.sub(r"[^\d]", "", phone_number or "")

    @classmethod
    def build_share_url(cls, phone_number: str, message: str) -> str:
        digits = cls.sanitize_phone(phone_number)
        encoded = quote(message, safe="")
        if digits:
            return f"https://wa.me/{digits}?text={encoded}"
        return f"https://wa.me/?text={encoded}"

    @classmethod
    def open_in_browser(cls, phone_number: str, message: str) -> bool:
        url = cls.build_share_url(phone_number, message)
        with original_environment():
            return QDesktopServices.openUrl(QUrl(url))
