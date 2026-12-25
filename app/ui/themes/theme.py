"""Colour tokens, bundled fonts, and the QSS builder for the light and dark theme.

``docs/DESIGN.md`` explains the roles. Widgets that paint themselves take their
colours from :func:`current_palette`, so no screen carries colour values.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging

from PySide6.QtGui import QFontDatabase

from app.config import FONTS_DIR, ICONS_DIR

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ThemePalette:
    name: str
    bg: str
    surface: str
    surface_alt: str
    sidebar_bg: str
    border: str
    field_border: str
    text: str
    text_muted: str
    primary: str
    primary_hover: str
    on_primary: str
    gold: str
    focus_on_primary: str
    track: str
    bar: str
    hero_from: str
    hero_to: str
    hero_text: str
    hero_muted: str
    success: str
    success_bg: str
    warning: str
    warning_bg: str
    danger: str
    danger_bg: str
    info: str
    info_bg: str
    neutral_bg: str
    # Fixed order: writing, reading, computer, phone, looking away. Checked for
    # colour-blind separation and contrast against ``surface``.
    chart: tuple[str, str, str, str, str]


LIGHT_PALETTE = ThemePalette(
    name="light",
    bg="#F5F1EB",
    surface="#FFFFFF",
    surface_alt="#FAF6F1",
    sidebar_bg="#FFFFFF",
    border="#E0D6CC",
    field_border="#8F8084",
    text="#1B1114",
    text_muted="#665A5E",
    primary="#330313",
    primary_hover="#602032",
    on_primary="#FFFFFF",
    gold="#D1AF6F",
    focus_on_primary="#D1AF6F",
    track="#EDE5DE",
    bar="#B07287",
    hero_from="#702440",
    hero_to="#330313",
    hero_text="#FFF9F0",
    hero_muted="#E6CFD2",
    success="#14532D",
    success_bg="#DCFCE7",
    warning="#78350F",
    warning_bg="#FEF3C7",
    danger="#7F1D1D",
    danger_bg="#FEE2E2",
    info="#0C4A6E",
    info_bg="#E0F2FE",
    neutral_bg="#EDE5DE",
    chart=("#A33A63", "#B8862B", "#1F7FB0", "#D2562C", "#6A55B8"),
)

DARK_PALETTE = ThemePalette(
    name="dark",
    bg="#1A0E12",
    surface="#26161C",
    surface_alt="#301D24",
    sidebar_bg="#1F1217",
    border="#4A343D",
    field_border="#947C84",
    text="#F8EFE8",
    text_muted="#C4B0B5",
    primary="#D1AF6F",
    primary_hover="#E2C78F",
    on_primary="#1A0E12",
    gold="#D1AF6F",
    focus_on_primary="#1A0E12",
    track="#3D2830",
    bar="#B07287",
    hero_from="#702440",
    hero_to="#3D0819",
    hero_text="#FFF9F0",
    hero_muted="#E6CFD2",
    success="#86EFAC",
    success_bg="#15351F",
    warning="#FCD34D",
    warning_bg="#42300C",
    danger="#FCA5A5",
    danger_bg="#4C1A1D",
    info="#7DD3FC",
    info_bg="#12323F",
    neutral_bg="#3D2830",
    chart=("#CF6590", "#B98A32", "#2E93C9", "#D9673F", "#8C78D8"),
)

_current = LIGHT_PALETTE
_fonts_loaded = False


def get_palette(theme_name: str) -> ThemePalette:
    return DARK_PALETTE if theme_name == "dark" else LIGHT_PALETTE


def current_palette() -> ThemePalette:
    """Palette of the stylesheet that was built last."""
    return _current


def load_fonts() -> None:
    """Register the bundled fonts once; a missing file falls back to the system font."""
    global _fonts_loaded
    if _fonts_loaded:
        return
    _fonts_loaded = True
    for path in sorted(FONTS_DIR.glob("*.ttf")):
        if QFontDatabase.addApplicationFont(str(path)) < 0:
            logger.warning("Could not load font %s", path.name)


def font_stack(rtl: bool) -> str:
    """Arabic comes first in Arabic, so that digits match the surrounding text."""
    latin, arabic = '"Plus Jakarta Sans"', '"IBM Plex Sans Arabic"'
    first, second = (arabic, latin) if rtl else (latin, arabic)
    return f'{first}, {second}, "Segoe UI", sans-serif'


def build_stylesheet(theme_name: str, rtl: bool = False) -> str:
    global _current
    load_fonts()
    p = _current = get_palette(theme_name)
    down, up = ((ICONS_DIR / f"chevron-{name}.svg").as_posix() for name in ("down", "up"))
    check = (ICONS_DIR / ("check-dark.svg" if p.name == "dark" else "check.svg")).as_posix()
    return f"""
    QMainWindow, QDialog, QWidget {{
        background-color: {p.bg};
        color: {p.text};
        font-family: {font_stack(rtl)};
        font-size: 14px;
        selection-background-color: {p.primary};
        selection-color: {p.on_primary};
    }}

    QLabel, QCheckBox, QRadioButton, QWidget#Plain {{ background: transparent; }}
    QToolTip {{
        background-color: {p.text};
        color: {p.surface};
        border: none;
        padding: 6px 10px;
    }}

    QFrame#Sidebar {{ background-color: {p.sidebar_bg}; border: none; }}
    QFrame#Card {{ background-color: {p.surface}; border: none; border-radius: 20px; }}
    QFrame#SubCard {{ background-color: {p.surface_alt}; border: none; border-radius: 14px; }}
    QFrame#Card QWidget#Plain {{ background: transparent; }}
    QFrame#Divider {{ background-color: {p.track}; border: none; max-height: 1px; min-height: 1px; }}

    QLabel#PageTitle {{ font-size: 25px; font-weight: 700; }}
    QLabel#SectionTitle {{ font-size: 16px; font-weight: 600; }}
    QLabel#MutedText {{ color: {p.text_muted}; font-size: 13px; }}
    QLabel#MetricValue {{ font-size: 25px; font-weight: 700; }}
    QLabel#NavSection {{ color: {p.text_muted}; font-size: 12px; font-weight: 600; padding: 0px 14px; }}
    QLabel#Strong {{ font-weight: 600; }}
    QLabel#ErrorText {{ color: {p.danger}; font-weight: 600; }}
    QLabel#HeroTitle {{ color: {p.hero_text}; font-size: 17px; font-weight: 600; }}
    QLabel#HeroValue {{ color: {p.hero_text}; font-size: 46px; font-weight: 700; }}
    QLabel#TimerValue {{ color: {p.hero_text}; font-size: 60px; font-weight: 700; }}
    QLabel#HeroText {{ color: {p.hero_muted}; font-size: 14px; }}

    QPushButton {{
        background-color: {p.surface};
        color: {p.text};
        border: 1px solid {p.border};
        border-radius: 18px;
        padding: 8px 18px;
        min-height: 18px;
        font-weight: 600;
    }}
    QPushButton:hover {{ border-color: {p.primary}; background-color: {p.surface_alt}; }}
    QPushButton:pressed {{ background-color: {p.track}; }}
    QPushButton:focus {{ border: 2px solid {p.primary}; padding: 7px 17px; }}
    QPushButton:disabled {{ color: {p.text_muted}; background-color: {p.track}; border-color: {p.track}; }}

    QPushButton#PrimaryButton {{ background-color: {p.primary}; color: {p.on_primary}; border: 1px solid {p.primary}; }}
    QPushButton#PrimaryButton:hover, QPushButton#PrimaryButton:pressed {{
        background-color: {p.primary_hover}; border-color: {p.primary_hover};
    }}
    QPushButton#PrimaryButton:focus {{ border: 2px solid {p.focus_on_primary}; }}
    QPushButton#PrimaryButton:disabled {{ color: {p.text_muted}; background-color: {p.track}; border-color: {p.track}; }}

    QPushButton#HeroButton {{
        background-color: {p.hero_text}; color: #330313; border: 1px solid {p.hero_text};
        border-radius: 23px; min-height: 26px; padding: 9px 24px; font-size: 15px; font-weight: 700;
    }}
    QPushButton#HeroButton:hover, QPushButton#HeroButton:pressed {{ background-color: {p.gold}; border-color: {p.gold}; }}
    QPushButton#HeroButton:focus {{ border: 2px solid {p.gold}; padding: 8px 23px; }}

    QPushButton#HeroOutlineButton {{
        background-color: transparent; color: {p.hero_text}; border: 1px solid {p.bar};
        border-radius: 23px; min-height: 26px; padding: 9px 24px; font-size: 15px; font-weight: 600;
    }}
    QPushButton#HeroOutlineButton:hover, QPushButton#HeroOutlineButton:pressed {{ background-color: {p.hero_from}; border-color: {p.hero_text}; }}
    QPushButton#HeroOutlineButton:focus {{ border: 2px solid {p.gold}; padding: 8px 23px; }}

    QPushButton#DangerButton {{ background-color: {p.danger_bg}; color: {p.danger}; border: 1px solid {p.danger_bg}; }}
    QPushButton#DangerButton:hover {{ border-color: {p.danger}; }}
    QPushButton#DangerButton:focus {{ border: 2px solid {p.danger}; }}

    QPushButton#LinkButton {{ background-color: {p.surface}; border: none; color: {p.text}; padding: 6px 10px; }}
    QPushButton#LinkButton:hover {{ background-color: {p.track}; }}
    QPushButton#LinkButton:focus {{ border: 2px solid {p.primary}; padding: 4px 8px; }}

    QPushButton#IconButton {{ padding: 0px; border-radius: 19px; min-width: 36px; max-width: 36px; min-height: 36px; max-height: 36px; }}

    QPushButton#NavButton {{
        text-align: left; padding: 11px 14px; min-height: 20px; border: none; border-radius: 20px;
        background-color: transparent; font-weight: 500;
    }}
    QPushButton#NavButton:hover {{ background-color: {p.track}; }}
    QPushButton#NavButton:focus {{ border: 2px solid {p.primary}; padding: 9px 12px; }}
    QPushButton#NavButton[active="true"] {{ background-color: {p.primary}; color: {p.on_primary}; font-weight: 600; }}
    QPushButton#NavButton[active="true"]:focus {{ border: 2px solid {p.focus_on_primary}; }}

    QFrame#Segments {{ background-color: {p.track}; border: none; border-radius: 19px; }}
    QPushButton#Segment {{
        background: transparent; border: none; border-radius: 15px; padding: 7px 18px; min-height: 18px; color: {p.text}; font-weight: 600;
    }}
    QPushButton#Segment:hover {{ background-color: {p.surface_alt}; }}
    QPushButton#Segment:focus {{ border: 2px solid {p.primary}; padding: 5px 16px; }}
    QPushButton#Segment:checked {{ background-color: {p.primary}; color: {p.on_primary}; }}
    QPushButton#Segment:checked:focus {{ border: 2px solid {p.focus_on_primary}; }}

    QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QDateEdit, QTextEdit {{
        background-color: {p.surface};
        color: {p.text};
        border: 1px solid {p.field_border};
        border-radius: 12px;
        padding: 7px 12px;
        min-height: 22px;
    }}
    QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover, QDateEdit:hover {{ border-color: {p.primary}; }}
    QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QDateEdit:focus {{
        border: 2px solid {p.primary}; padding: 6px 11px;
    }}
    QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled, QDateEdit:disabled {{
        background-color: {p.track}; color: {p.text_muted}; border-color: {p.track};
    }}
    QComboBox QAbstractItemView {{
        background-color: {p.surface}; color: {p.text}; border: 1px solid {p.border}; padding: 4px; outline: none;
        selection-background-color: {p.primary}; selection-color: {p.on_primary};
    }}
    QComboBox QAbstractItemView::item {{ min-height: 30px; padding: 2px 8px; }}
    QComboBox::drop-down, QDateEdit::drop-down {{ border: none; width: 28px; }}
    QComboBox::down-arrow, QDateEdit::down-arrow, QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
        image: url("{down}"); width: 11px; height: 11px;
    }}
    QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url("{up}"); width: 11px; height: 11px; }}
    QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
        border: none; background: transparent; width: 24px;
    }}

    QCheckBox {{ spacing: 10px; min-height: 28px; }}
    QCheckBox::indicator, QGroupBox::indicator {{
        width: 18px; height: 18px; border: 1px solid {p.text_muted}; border-radius: 6px; background-color: {p.surface};
    }}
    QCheckBox::indicator:hover {{ border-color: {p.primary}; }}
    QCheckBox::indicator:focus {{ border: 2px solid {p.primary}; }}
    QCheckBox::indicator:checked, QGroupBox::indicator:checked {{
        border-color: {p.primary}; background-color: {p.primary}; image: url("{check}");
    }}
    QCheckBox::indicator:checked:focus {{ border: 2px solid {p.focus_on_primary}; }}
    QCheckBox:disabled {{ color: {p.text_muted}; }}

    QGroupBox {{
        background-color: {p.surface}; border: none; border-radius: 16px; margin-top: 30px; padding: 12px; font-weight: 600;
    }}
    QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top left; padding: 4px 6px; }}
    QGroupBox QWidget {{ background-color: transparent; font-weight: 400; }}
    QGroupBox QLineEdit, QGroupBox QDoubleSpinBox, QGroupBox QComboBox {{ background-color: {p.surface}; }}
    QSplitter::handle {{ background: transparent; width: 10px; }}

    QTableWidget {{
        background-color: transparent; alternate-background-color: {p.surface_alt}; border: none; outline: none;
        selection-background-color: {p.surface_alt}; selection-color: {p.text};
    }}
    QTableWidget::item {{ border-bottom: 1px solid {p.track}; padding: 0px 10px; }}
    QTableWidget::item:selected {{ background-color: {p.track}; color: {p.text}; }}
    QTableWidget:focus {{ border: none; }}
    QHeaderView {{ background: transparent; }}
    QHeaderView::section {{
        background-color: transparent; color: {p.text_muted}; padding: 8px 10px; border: none;
        border-bottom: 1px solid {p.border}; font-size: 13px; font-weight: 600;
    }}
    QTableCornerButton::section {{ background: transparent; border: none; }}

    QCalendarWidget QAbstractItemView {{ background-color: transparent; outline: none; font-size: 14px; }}
    QCalendarWidget QWidget {{ background: transparent; alternate-background-color: transparent; }}
    QCalendarWidget QMenu, QCalendarWidget QSpinBox {{ background-color: {p.surface}; }}
    QCalendarWidget QToolButton {{ color: {p.text}; background: transparent; border-radius: 8px; padding: 4px 8px; }}
    QCalendarWidget QToolButton:hover {{ background-color: {p.track}; }}
    QCalendarWidget QToolButton#qt_calendar_prevmonth, QCalendarWidget QToolButton#qt_calendar_nextmonth {{
        qproperty-icon: none; width: 0px; padding: 0px;
    }}
    QMenu {{ background-color: {p.surface}; border: 1px solid {p.border}; padding: 4px; }}
    QMenu::item {{ padding: 7px 20px; }}
    QMenu::item:selected {{ background-color: {p.primary}; color: {p.on_primary}; }}

    QTabWidget::pane {{ border: none; background: transparent; }}
    QTabWidget::tab-bar {{ left: 0px; }}
    QTabBar {{ background: transparent; qproperty-drawBase: 0; }}
    QTabBar::tab {{
        background-color: {p.surface}; color: {p.text}; border: none; border-radius: 17px;
        padding: 9px 18px; min-height: 18px; margin: 2px 6px 12px 0px; font-weight: 600;
    }}
    QTabBar::tab:hover {{ background-color: {p.track}; }}
    QTabBar::tab:selected {{ background-color: {p.primary}; color: {p.on_primary}; }}
    QTabBar::tab:focus {{ border: 2px solid {p.primary}; padding: 7px 16px; }}
    QTabBar::tab:selected:focus {{ border: 2px solid {p.focus_on_primary}; }}

    QStatusBar {{ background-color: {p.surface}; }}
    QScrollArea {{ border: none; background-color: transparent; }}
    QScrollBar:vertical {{ background: transparent; width: 12px; margin: 2px; }}
    QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 2px; }}
    QScrollBar::handle {{ background-color: {p.border}; border-radius: 4px; min-height: 36px; min-width: 36px; }}
    QScrollBar::handle:hover {{ background-color: {p.bar}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0px; height: 0px; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    """
