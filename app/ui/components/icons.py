"""Lucide icons, drawn in the colour of the text they accompany."""

from __future__ import annotations

from functools import lru_cache
import logging

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from app.config import ICONS_DIR

logger = logging.getLogger(__name__)


@lru_cache(maxsize=64)
def _source(name: str) -> str:
    try:
        return (ICONS_DIR / "lucide" / f"{name}.svg").read_text(encoding="utf-8")
    except OSError:
        logger.warning("Missing icon %s", name)
        return ""


@lru_cache(maxsize=256)
def _render(name: str, colour: str, size: int, ratio: float) -> QPixmap:
    pixmap = QPixmap(QSize(round(size * ratio), round(size * ratio)))
    pixmap.fill(Qt.GlobalColor.transparent)
    source = _source(name)
    if source:
        renderer = QSvgRenderer(QByteArray(source.replace("currentColor", colour).encode("utf-8")))
        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def icon_pixmap(name: str, colour: str, size: int = 20) -> QPixmap:
    screen = QGuiApplication.primaryScreen()
    return _render(name, colour, size, max(1.0, screen.devicePixelRatio() if screen else 1.0))


def icon(name: str, colour: str, size: int = 20) -> QIcon:
    return QIcon(icon_pixmap(name, colour, size))
