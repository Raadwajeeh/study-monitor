"""Reusable widgets of the dashboard design: hero, tiles, pills, bars and tables."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QFormLayout, QFrame, QHBoxLayout, QHeaderView, QLabel, QPushButton, QSizePolicy,
    QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableWidget, QTableWidgetItem, QToolTip, QVBoxLayout, QWidget,
)

from app.core.formatting import format_duration_hms, format_timestamp
from app.database.models import StudySession, TaskStatus
from app.localization import tr
from app.ui.components.icons import icon, icon_pixmap
from app.ui.themes.theme import ThemePalette, current_palette
from app.vision.camera_manager import CameraInfo


AVATAR_ICONS = {
    "book": "book-open",
    "graduation": "graduation-cap",
    "desk": "lamp-desk",
    "star": "star",
    "leaf": "leaf",
    "rocket": "rocket",
}

TASK_STATUS_STYLE = {
    TaskStatus.COMPLETED: ("good", "check"),
    TaskStatus.IN_PROGRESS: ("info", "timer"),
    TaskStatus.NOT_STARTED: ("neutral", "clock"),
    TaskStatus.NOT_COMPLETED: ("problem", "x"),
    TaskStatus.REST_DAY: ("neutral", "coffee"),
}
TONE_ROLE = Qt.ItemDataRole.UserRole + 1


def camera_label(camera: CameraInfo) -> str:
    """Localised camera name with the size reported by the driver."""
    name = tr("camera.numbered", number=camera.index)
    return f"{name} ({camera.width}x{camera.height})" if camera.width and camera.height else name


def tone_colours(tone: str, palette: ThemePalette) -> tuple[str, str]:
    """Background and text colour of one status tone."""
    return {
        "good": (palette.success_bg, palette.success),
        "info": (palette.info_bg, palette.info),
        "warning": (palette.warning_bg, palette.warning),
        "problem": (palette.danger_bg, palette.danger),
        "primary": (palette.primary, palette.on_primary),
    }.get(tone, (palette.neutral_bg, palette.text))


class TextLabel(QLabel):
    """Follows the reading direction of the window.

    A plain label aligns by its own text, so in Arabic a value of digits only
    would jump to the other side.
    """

    def __init__(self) -> None:
        super().__init__()
        self._align()

    def _align(self) -> None:
        side = Qt.AlignmentFlag.AlignRight if self.isRightToLeft() else Qt.AlignmentFlag.AlignLeft
        self.setAlignment(side | Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignAbsolute)

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().changeEvent(event)
        if event.type() == QEvent.Type.LayoutDirectionChange:
            self._align()


def label(name: str = "", *, wrap: bool = False) -> QLabel:
    """A label with one of the text roles of the stylesheet."""
    widget = TextLabel()
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if name:
        widget.setObjectName(name)
    widget.setWordWrap(wrap)
    return widget


def link_form_labels(root: QWidget) -> None:
    """Make every form label name its field for screen readers."""
    for form in root.findChildren(QFormLayout):
        for row in range(form.rowCount()):
            caption = form.itemAt(row, QFormLayout.ItemRole.LabelRole)
            field = form.itemAt(row, QFormLayout.ItemRole.FieldRole)
            if caption is None or field is None or not isinstance(caption.widget(), QLabel):
                continue
            inner = field.layout()
            target = field.widget() or (inner.itemAt(0).widget() if inner is not None and inner.count() else None)
            if target is not None and target.focusPolicy() != Qt.FocusPolicy.NoFocus:
                caption.widget().setBuddy(target)


def card(margins: tuple[int, int, int, int] = (22, 18, 22, 20), spacing: int = 12) -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("Card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(*margins)
    layout.setSpacing(spacing)
    return frame, layout


def set_button_icon(button: QPushButton, name: str, colour: str, size: int = 18) -> None:
    """Set an icon; next to a text it gets a margin on the side of the text."""
    if button.objectName() == "IconButton":
        button.setIcon(icon(name, colour, size))
        button.setIconSize(QSize(size, size))
        return
    gap = 7
    source = icon_pixmap(name, colour, size)
    ratio = source.devicePixelRatio()
    padded = QPixmap(round((size + gap) * ratio), round(size * ratio))
    padded.setDevicePixelRatio(ratio)
    padded.fill(Qt.GlobalColor.transparent)
    painter = QPainter(padded)
    painter.drawPixmap(gap if button.isRightToLeft() else 0, 0, source)
    painter.end()
    button.setIcon(QIcon(padded))
    button.setIconSize(QSize(size + gap, size))


class HeroFrame(QFrame):
    """The one burgundy surface of a screen; it carries the main task."""

    RADIUS = 24.0

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        palette = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        gradient = QLinearGradient(0, 0, self.width(), self.height())
        gradient.setColorAt(0.0, QColor(palette.hero_from))
        gradient.setColorAt(0.85, QColor(palette.hero_to))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(gradient)
        painter.drawRoundedRect(QRectF(self.rect()), self.RADIUS, self.RADIUS)


class Avatar(QWidget):
    """The student's chosen icon in a gold circle."""

    def __init__(self, size: int = 42, parent=None) -> None:
        super().__init__(parent)
        self._icon = AVATAR_ICONS["book"]
        self.setFixedSize(size, size)

    def set_avatar(self, key: str) -> None:
        self._icon = AVATAR_ICONS.get(key, AVATAR_ICONS["book"])
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(current_palette().gold))
        painter.drawEllipse(self.rect())
        size = round(self.width() * 0.5)
        offset = (self.width() - size) // 2
        painter.drawPixmap(offset, offset, icon_pixmap(self._icon, "#330313", size))


class Pill(QFrame):
    """Short status text on a tinted ground, with an icon so colour is never the only cue."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Pill")
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(30)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(11, 0, 13, 0)
        layout.setSpacing(6)
        self.icon_label = QLabel()
        self.text_label = QLabel()
        layout.addWidget(self.icon_label)
        layout.addWidget(self.text_label)

    def show_status(self, text: str, tone: str, icon_name: str, palette: ThemePalette | None = None) -> None:
        background, colour = tone_colours(tone, palette or current_palette())
        self.icon_label.setPixmap(icon_pixmap(icon_name, colour, 15))
        self.text_label.setText(text)
        self.setStyleSheet(
            f"QFrame#Pill {{ background-color: {background}; border: none; border-radius: 14px; }}"
            f"QFrame#Pill QLabel {{ color: {colour}; font-size: 13px; font-weight: 600; }}"
        )


class StatusBadge(Pill):
    """Pill for the status of one study day."""

    def set_task_status(self, status: TaskStatus, palette: ThemePalette) -> None:
        tone, icon_name = TASK_STATUS_STYLE.get(status, ("neutral", "info"))
        self.show_status(tr(f"status.{status.value.lower()}"), tone, icon_name, palette)


class StatTile(QFrame):
    """One figure with its name, an icon and an optional comparison."""

    def __init__(self, icon_name: str, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self._icon_name = icon_name
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.icon_label = QLabel()
        self.title_label = label("MutedText", wrap=True)
        top.addWidget(self.icon_label)
        top.addWidget(self.title_label, 1)
        self.value_label = label("MetricValue")
        self.subtitle_label = label("MutedText", wrap=True)
        layout.addLayout(top)
        layout.addWidget(self.value_label)
        layout.addWidget(self.subtitle_label)
        layout.addStretch()

    def update_values(self, title: str, value: str, subtitle: str = "") -> None:
        self.icon_label.setPixmap(icon_pixmap(self._icon_name, current_palette().bar, 18))
        self.title_label.setText(title)
        self.value_label.setText(value)
        self.subtitle_label.setText(subtitle)
        self.subtitle_label.setVisible(bool(subtitle))


class ProgressLine(QWidget):
    """Rounded progress line; colours suit either the hero or a white card."""

    def __init__(self, on_hero: bool = False, parent=None) -> None:
        super().__init__(parent)
        self._on_hero = on_hero
        self._percent = 0.0
        self.setFixedHeight(10)

    def set_percent(self, percent: float) -> None:
        self._percent = max(0.0, min(100.0, float(percent)))
        self.setAccessibleName(f"{self._percent:.0f}%")
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        palette = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        track = QColor("#FFFFFF") if self._on_hero else QColor(palette.track)
        if self._on_hero:
            track.setAlpha(46)
        radius = self.height() / 2
        painter.setBrush(track)
        painter.drawRoundedRect(QRectF(self.rect()), radius, radius)
        if self._percent > 0:
            width = max(float(self.height()), self.width() * self._percent / 100.0)
            left = self.width() - width if self.isRightToLeft() else 0.0
            painter.setBrush(QColor(palette.gold if self._on_hero else palette.primary))
            painter.drawRoundedRect(QRectF(left, 0, width, self.height()), radius, radius)


class SegmentedControl(QFrame):
    """A few exclusive choices next to each other."""

    changed = Signal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Segments")
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(3, 3, 3, 3)
        self._layout.setSpacing(2)
        self._group = QButtonGroup(self)
        self._buttons: dict[object, QPushButton] = {}

    def set_options(self, options: list[tuple[str, object]]) -> None:
        """Create the choices once and only replace their texts afterwards."""
        for text, data in options:
            if data not in self._buttons:
                button = QPushButton()
                button.setObjectName("Segment")
                button.setCheckable(True)
                button.clicked.connect(lambda _checked=False, value=data: self.changed.emit(value))
                self._group.addButton(button)
                self._layout.addWidget(button)
                self._buttons[data] = button
            self._buttons[data].setText(text)

    def value(self) -> object:
        return next((data for data, button in self._buttons.items() if button.isChecked()), None)

    def set_value(self, value: object) -> None:
        """Select one choice, or none when the value is not offered."""
        self._group.setExclusive(False)
        for data, button in self._buttons.items():
            button.setChecked(data == value)
        self._group.setExclusive(True)


@dataclass(frozen=True)
class DayBar:
    caption: str
    seconds: float
    goal_seconds: float
    details: str
    highlighted: bool = False
    rest: bool = False


class DayBars(QWidget):
    """Study time per day as bars standing in tracks; the track is that day's goal."""

    CAPTION_HEIGHT = 26
    VALUE_HEIGHT = 22

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._days: list[DayBar] = []
        self.setMouseTracking(True)
        self.setMinimumHeight(170)

    def set_days(self, days: list[DayBar]) -> None:
        self._days = list(days)
        self.setAccessibleDescription("; ".join(day.details for day in self._days))
        self.update()

    def _slot(self, index: int) -> tuple[float, float]:
        """Left edge and width of one day, mirrored for right-to-left text."""
        width = self.width() / max(1, len(self._days))
        position = len(self._days) - 1 - index if self.isRightToLeft() else index
        return position * width, width

    def paintEvent(self, event) -> None:  # noqa: N802
        if not self._days:
            return
        palette = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        top, bottom = self.VALUE_HEIGHT, self.height() - self.CAPTION_HEIGHT
        scale = max(max(day.seconds, day.goal_seconds) for day in self._days) or 1.0
        dense = len(self._days) > 10
        small = QFont(self.font())
        small.setPixelSize(12)
        strong = QFont(small)
        strong.setWeight(QFont.Weight.Bold)
        for index, day in enumerate(self._days):
            left, slot = self._slot(index)
            width = min(34.0, slot * 0.66)
            x = left + (slot - width) / 2
            radius = min(8.0, width / 2)
            painter.setPen(Qt.PenStyle.NoPen)
            goal = max(day.goal_seconds, day.seconds)
            if goal > 0:
                height = max(2 * radius, (bottom - top) * goal / scale)
                painter.setBrush(QColor(palette.track))
                painter.drawRoundedRect(QRectF(x, bottom - height, width, height), radius, radius)
            if day.seconds > 0:
                height = max(2 * radius, (bottom - top) * day.seconds / scale)
                painter.setBrush(QColor(palette.primary if day.highlighted else palette.bar))
                painter.drawRoundedRect(QRectF(x, bottom - height, width, height), radius, radius)
            if day.rest and not day.seconds:
                painter.drawPixmap(round(left + slot / 2 - 8), bottom - 22, icon_pixmap("coffee", palette.text_muted, 16))
            painter.setPen(QColor(palette.text if day.highlighted else palette.text_muted))
            painter.setFont(strong if day.highlighted else small)
            if not dense or index % 5 == len(self._days) % 5 - 1 or index == len(self._days) - 1:
                painter.drawText(
                    QRectF(left - 14, bottom + 6, slot + 28, 18), Qt.AlignmentFlag.AlignCenter, day.caption
                )
            if not dense and day.seconds >= 60:
                height = (bottom - top) * goal / scale
                painter.drawText(
                    QRectF(left, bottom - height - 20, slot, 18), Qt.AlignmentFlag.AlignCenter, str(int(day.seconds // 60))
                )

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.ToolTip and self._days:
            index = min(len(self._days) - 1, max(0, int(event.pos().x() / max(1.0, self.width() / len(self._days)))))
            if self.isRightToLeft():
                index = len(self._days) - 1 - index
            QToolTip.showText(event.globalPos(), self._days[index].details, self)
            return True
        return super().event(event)


class BreakdownBars(QWidget):
    """Named amounts, longest first, each with its value next to the bar."""

    ROW_HEIGHT = 46

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._rows: list[tuple[str, float, str, str]] = []
        self._empty_text = ""

    def set_rows(self, rows: list[tuple[str, float, str, str]], empty_text: str) -> None:
        """Rows hold a name, an amount, the amount as text and a colour."""
        self._rows = sorted((row for row in rows if row[1] > 0), key=lambda row: row[1], reverse=True)
        self._empty_text = empty_text
        self.setMinimumHeight(max(70, self.ROW_HEIGHT * len(self._rows)))
        self.setAccessibleDescription("; ".join(f"{name}: {text}" for name, _, text, _ in self._rows))
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        palette = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self._rows:
            painter.setPen(QColor(palette.text_muted))
            flags = Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeading | Qt.TextFlag.TextWordWrap
            painter.drawText(self.rect(), flags, self._empty_text)
            return
        maximum = self._rows[0][1]
        start, end = Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignRight
        if self.isRightToLeft():
            start, end = end, start
        for index, (name, amount, text, colour) in enumerate(self._rows):
            top = index * self.ROW_HEIGHT
            line = QRectF(0, top, self.width(), 22)
            absolute = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignAbsolute
            painter.setPen(QColor(palette.text))
            painter.drawText(line, start | absolute, name)
            painter.setPen(QColor(palette.text_muted))
            painter.drawText(line, end | absolute, text)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(palette.track))
            painter.drawRoundedRect(QRectF(0, top + 25, self.width(), 10), 5, 5)
            width = max(10.0, self.width() * amount / maximum)
            painter.setBrush(QColor(colour))
            painter.drawRoundedRect(QRectF(self.width() - width if self.isRightToLeft() else 0, top + 25, width, 10), 5, 5)


class PillDelegate(QStyledItemDelegate):
    """Draws table cells that carry a tone as status pills."""

    def paint(self, painter, option, index) -> None:
        tone = index.data(TONE_ROLE)
        if not tone:
            super().paint(painter, option, index)
            return
        base = QStyleOptionViewItem(option)
        self.initStyleOption(base, index)
        base.text = ""
        base.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, base, painter, base.widget)
        background, colour = tone_colours(tone, current_palette())
        text = str(index.data())
        font = QFont(option.font)
        font.setPixelSize(13)
        font.setWeight(QFont.Weight.DemiBold)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(font)
        width = min(option.rect.width() - 12.0, painter.fontMetrics().horizontalAdvance(text) + 26.0)
        left = option.rect.right() - 9 - width if option.direction == Qt.LayoutDirection.RightToLeft else option.rect.left() + 9
        pill = QRectF(left, option.rect.center().y() - 13, width, 27)
        path = QPainterPath()
        path.addRoundedRect(pill, 13.5, 13.5)
        painter.fillPath(path, QColor(background))
        painter.setPen(QColor(colour))
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()


def prepare_table(table: QTableWidget, *, row_height: int = 46) -> None:
    """Quiet table: separated rows, no grid, whole rows selectable."""
    table.setShowGrid(False)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(row_height)
    header = table.horizontalHeader()
    header.setHighlightSections(False)
    header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeading | Qt.AlignmentFlag.AlignVCenter)
    table.setItemDelegate(PillDelegate(table))
    table.setFrameShape(QFrame.Shape.NoFrame)


def status_item(status: TaskStatus) -> QTableWidgetItem:
    item = QTableWidgetItem(tr(f"status.{status.value.lower()}"))
    item.setData(TONE_ROLE, TASK_STATUS_STYLE.get(status, ("neutral", ""))[0])
    return item


class SessionTable(QTableWidget):
    """Study sessions, newest first, each with a way into its report."""

    report_requested = Signal(int)
    TONES = {"COMPLETED": "good", "ACTIVE": "info", "RECOVERED": "warning"}

    def __init__(self, parent=None) -> None:
        super().__init__(0, 5, parent)
        prepare_table(self)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)

    def show_sessions(self, sessions: list[StudySession]) -> None:
        self.setHorizontalHeaderLabels([
            tr("sessions.started"), tr("history.col_credited"), tr("history.col_session_total"), tr("history.col_status"), "",
        ])
        for row in range(self.rowCount()):
            # Qt deletes replaced buttons later and would still draw them until then.
            previous = self.cellWidget(row, 4)
            if previous is not None:
                previous.hide()
        self.setRowCount(len(sessions))
        for row, session in enumerate(sessions):
            self.setItem(row, 0, QTableWidgetItem(format_timestamp(session.started_at)))
            self.setItem(row, 1, QTableWidgetItem(format_duration_hms(session.credited_seconds)))
            self.setItem(row, 2, QTableWidgetItem(format_duration_hms(session.total_elapsed_seconds)))
            reset = bool(session.contribution_invalidated)
            status = QTableWidgetItem(
                tr("sessions.reset") if reset else tr(f"session.status_{session.status.value.lower()}")
            )
            status.setData(TONE_ROLE, "warning" if reset else self.TONES.get(session.status.value, "neutral"))
            self.setItem(row, 3, status)
            button = QPushButton(tr("sessions.open"))
            button.setObjectName("LinkButton")
            set_button_icon(button, "file-text", current_palette().text, 17)
            button.clicked.connect(lambda _checked=False, number=session.id: self.report_requested.emit(number))
            self.setCellWidget(row, 4, button)
            button.ensurePolished()
            self.setColumnWidth(4, button.sizeHint().width() + 28)
        height = self.horizontalHeader().sizeHint().height() + len(sessions) * self.verticalHeader().defaultSectionSize() + 4
        self.setFixedHeight(height)
