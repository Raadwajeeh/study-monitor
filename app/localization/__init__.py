"""Centralized localization manager supporting English, Arabic (RTL), and Dutch."""

from __future__ import annotations

import json
import logging
from typing import Any

from PySide6.QtCore import QLocale

from app.config import LOCALIZATION_DIR, RTL_LANGUAGES, SUPPORTED_LANGUAGES

logger = logging.getLogger(__name__)


class LocalizationManager:
    """Loads JSON translation catalogs and resolves localized strings."""

    def __init__(self, initial_language: str = "en") -> None:
        self._catalogs: dict[str, dict[str, str]] = {}
        self._language = "en"
        self._load_all_catalogs()
        self.set_language(initial_language)

    def _load_all_catalogs(self) -> None:
        for code in SUPPORTED_LANGUAGES:
            path = LOCALIZATION_DIR / f"{code}.json"
            if path.exists():
                try:
                    with path.open("r", encoding="utf-8") as f:
                        data = json.load(f)
                    if isinstance(data, dict):
                        self._catalogs[code] = {str(k): str(v) for k, v in data.items()}
                except Exception as exc:
                    logger.error("Failed to load translation file %s: %s", path, exc)
                    self._catalogs[code] = {}
            else:
                logger.warning("Missing translation file: %s", path)
                self._catalogs[code] = {}

    @property
    def language(self) -> str:
        return self._language

    @property
    def is_rtl(self) -> bool:
        return self._language in RTL_LANGUAGES

    def set_language(self, language_code: str) -> None:
        if language_code in SUPPORTED_LANGUAGES:
            self._language = language_code
        else:
            logger.warning("Unsupported language '%s', falling back to 'en'", language_code)
            self._language = "en"

    def tr(self, key: str, **kwargs: Any) -> str:
        """Translate key in current language with fallback to English and format args."""
        text = (
            self._catalogs.get(self._language, {}).get(key)
            or self._catalogs.get("en", {}).get(key)
            or key
        )
        if kwargs:
            try:
                return text.format(**kwargs)
            except Exception:
                return text
        return text

    def get_available_languages(self) -> dict[str, str]:
        return dict(SUPPORTED_LANGUAGES)


_default_i18n: LocalizationManager | None = None


def get_i18n() -> LocalizationManager:
    global _default_i18n
    if _default_i18n is None:
        _default_i18n = LocalizationManager("en")
    return _default_i18n


def tr(key: str, **kwargs: Any) -> str:
    return get_i18n().tr(key, **kwargs)


def ui_locale() -> QLocale:
    """Locale for Qt widgets such as calendars, with Western digits everywhere."""
    if get_i18n().language == "ar":
        return QLocale("ar_AE")
    return QLocale(get_i18n().language)
