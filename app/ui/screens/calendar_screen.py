"""Study calendar: a month of day states and the details of one day."""

from __future__ import annotations

from datetime import date

from PySide6.QtCore import QDate, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QTextCharFormat
from PySide6.QtWidgets import (
    QCalendarWidget, QFormLayout, QHBoxLayout, QLabel, QPushButton, QTableView, QVBoxLayout, QWidget,
)

from app.core.formatting import format_duration_hms, format_long_date, format_timestamp
from app.core.schedule_manager import ScheduleManager
from app.database.models import DailyTask, StudentProfile, TaskStatus
from app.database.repositories import DailyTaskRepository
from app.localization import tr, ui_locale
from app.ui.components.icons import icon_pixmap
from app.ui.components.widgets import (
    TASK_STATUS_STYLE, Pill, StatusBadge, card, label, set_button_icon, tone_colours,
)
from app.ui.themes.theme import ThemePalette, current_palette


class MonthCalendar(QCalendarWidget):
    """Month grid that draws every recorded day as a rounded, tinted cell."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._tasks: dict[str, DailyTask] = {}
        self.setGridVisible(False)
        self.setNavigationBarVisible(False)
        self.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        self.setHorizontalHeaderFormat(QCalendarWidget.HorizontalHeaderFormat.ShortDayNames)
        self.setMinimumSize(420, 380)
        # The styled header would otherwise demand columns wider than the card
        # and push the last day of the week out of view.
        for view in self.findChildren(QTableView):
            view.horizontalHeader().setMinimumSectionSize(24)

    def show_tasks(self, tasks: dict[str, DailyTask]) -> None:
        self._tasks = tasks
        header = QTextCharFormat()
        header.setForeground(QColor(current_palette().text_muted))
        self.setHeaderTextFormat(header)
        for day in Qt.DayOfWeek:
            self.setWeekdayTextFormat(day, header)
        self.updateCells()

    def paintCell(self, painter: QPainter, rect, day: QDate) -> None:  # noqa: N802 - Qt API
        palette = current_palette()
        shown = day.month() == self.monthShown()
        task = self._tasks.get(day.toString("yyyy-MM-dd")) if shown else None
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        cell = QRectF(rect).adjusted(3, 3, -3, -3)
        painter.fillRect(rect, QColor(palette.surface))
        colour = palette.text if shown else palette.border
        if task is not None:
            tone, icon_name = TASK_STATUS_STYLE.get(task.status, ("neutral", "info"))
            background, colour = tone_colours(tone, palette)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(background))
            painter.drawRoundedRect(cell, 12, 12)
            if cell.height() >= 42:
                painter.drawPixmap(round(cell.center().x() - 7), round(cell.bottom() - 21), icon_pixmap(icon_name, colour, 14))
        if day == self.selectedDate():
            painter.setPen(QPen(QColor(palette.primary), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(cell.adjusted(1, 1, -1, -1), 11, 11)
        font = QFont(painter.font())
        font.setPixelSize(15)
        font.setWeight(QFont.Weight.Bold if day == QDate.currentDate() else QFont.Weight.Medium)
        painter.setFont(font)
        painter.setPen(QColor(colour))
        area = cell.adjusted(0, 0, 0, -16) if task is not None and cell.height() >= 42 else cell
        painter.drawText(area, Qt.AlignmentFlag.AlignCenter, str(day.day()))
        painter.restore()


class CalendarScreen(QWidget):
    """Month view with a legend and the details of the selected day."""

    LEGEND = (TaskStatus.COMPLETED, TaskStatus.IN_PROGRESS, TaskStatus.NOT_COMPLETED, TaskStatus.REST_DAY)

    def __init__(self, task_repo: DailyTaskRepository, schedule_manager: ScheduleManager, parent=None) -> None:
        super().__init__(parent)
        self.task_repo = task_repo
        self.schedule_manager = schedule_manager
        self._student: StudentProfile | None = None
        self._palette = current_palette()
        self._tasks_by_date: dict[str, DailyTask] = {}
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 28)
        root.setSpacing(16)
        self.title_lbl = label("PageTitle")
        root.addWidget(self.title_lbl)
        body = QHBoxLayout()
        body.setSpacing(16)

        month_card, month_layout = card()
        month_row = QHBoxLayout()
        self.month_lbl = label("SectionTitle")
        self.prev_btn, self.next_btn = QPushButton(), QPushButton()
        for button in (self.prev_btn, self.next_btn):
            button.setObjectName("IconButton")
        self.calendar = MonthCalendar()
        self.prev_btn.clicked.connect(self.calendar.showPreviousMonth)
        self.next_btn.clicked.connect(self.calendar.showNextMonth)
        self.calendar.selectionChanged.connect(self._show_selected_day)
        self.calendar.currentPageChanged.connect(self._show_month_name)
        month_row.addWidget(self.month_lbl, 1)
        month_row.addWidget(self.prev_btn)
        month_row.addWidget(self.next_btn)
        month_layout.addLayout(month_row)
        month_layout.addWidget(self.calendar, 1)
        legend = QHBoxLayout()
        legend.setSpacing(8)
        self._legend = {status: StatusBadge() for status in self.LEGEND}
        for pill in self._legend.values():
            legend.addWidget(pill)
        legend.addStretch()
        month_layout.addLayout(legend)
        body.addWidget(month_card, 5)

        detail_card, detail_layout = card()
        self.selected_date_lbl = label("SectionTitle", wrap=True)
        self.day_status_badge: Pill = StatusBadge()
        detail_layout.addWidget(self.selected_date_lbl)
        detail_layout.addWidget(self.day_status_badge)
        detail_layout.addSpacing(6)
        form = QFormLayout()
        form.setHorizontalSpacing(20)
        form.setVerticalSpacing(13)
        self._details: dict[str, tuple[QLabel, QLabel]] = {}
        for key in (
            "history.col_required", "history.col_credited", "calendar.sessions_count", "history.col_completed_at",
            "calendar.override_note",
        ):
            caption, value = label("MutedText"), label("Strong", wrap=True)
            self._details[key] = (caption, value)
            form.addRow(caption, value)
        detail_layout.addLayout(form)
        detail_layout.addStretch()
        body.addWidget(detail_card, 3)
        root.addLayout(body, 1)

    def refresh(self, student: StudentProfile, palette: ThemePalette) -> None:
        self._student = student
        self._palette = palette
        self.title_lbl.setText(tr("calendar.title"))
        self.calendar.setLocale(ui_locale())
        self.calendar.setFirstDayOfWeek(Qt.DayOfWeek.Monday)
        # The arrow points to where the month lies in the reading direction.
        earlier, later = ("chevron-right", "chevron-left") if self.isRightToLeft() else ("chevron-left", "chevron-right")
        for button, icon_name, key in (
            (self.prev_btn, earlier, "calendar.prev_month"), (self.next_btn, later, "calendar.next_month"),
        ):
            set_button_icon(button, icon_name, palette.text)
            button.setToolTip(tr(key))
            button.setAccessibleName(tr(key))
        for status, pill in self._legend.items():
            pill.set_task_status(status, palette)
        for key, (caption, _) in self._details.items():
            caption.setText(tr(key))
        self._tasks_by_date = {task.task_date: task for task in self.task_repo.list_all(student.id)}
        self.calendar.show_tasks(self._tasks_by_date)
        self._show_month_name(self.calendar.yearShown(), self.calendar.monthShown())
        self._show_selected_day()

    def _show_month_name(self, year: int, month: int) -> None:
        self.month_lbl.setText(f"{tr(f'months.{month}')} {year}")

    def _show_selected_day(self) -> None:
        if self._student is None:
            return
        chosen = self.calendar.selectedDate()
        day = date(chosen.year(), chosen.month(), chosen.day())
        self.selected_date_lbl.setText(format_long_date(day))
        task = self._tasks_by_date.get(day.isoformat())
        if task is not None:
            override = self.schedule_manager.get_override(self._student.id, day.isoformat())
            notes = dict.fromkeys(note for note in (task.notes, override.note if override else "") if note)
            status = task.status
            values = (
                format_duration_hms(task.required_seconds), format_duration_hms(task.credited_seconds),
                str(task.session_count), format_timestamp(task.completed_at), "\n".join(notes) or "-",
            )
        else:
            required, resting, note = self.schedule_manager.resolve_requirement_for_date(self._student.id, day)
            status = TaskStatus.REST_DAY if resting else TaskStatus.NOT_STARTED
            values = (format_duration_hms(required), format_duration_hms(0), "0", "-", note or "-")
        self.day_status_badge.set_task_status(status, self._palette)
        for (_, value), text in zip(self._details.values(), values):
            value.setText(text)
