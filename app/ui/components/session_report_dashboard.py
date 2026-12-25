"""Local, deterministic graphical report of one session."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QDialog, QFormLayout, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QTableWidget,
    QTableWidgetItem, QToolTip, QVBoxLayout, QWidget,
)

from app.core.formatting import format_clock, format_duration_hms, format_timestamp
from app.localization import tr
from app.ui.components.widgets import BreakdownBars, StatTile, card, label, prepare_table
from app.ui.themes.theme import current_palette


# Position in ``ThemePalette.chart``. Older sessions stored PROBABLE_* labels.
CHART_SLOTS = {
    "WRITING_LIKELY": 0, "PROBABLE_WRITING": 0,
    "READING_LIKELY": 1, "PROBABLE_READING": 1, "PAGE_TURNING_LIKELY": 1, "PROBABLE_PAGE_TURNING": 1,
    "KEYBOARD_INTERACTION_LIKELY": 2, "PROBABLE_KEYBOARD_USE": 2,
    "SMARTPHONE_INTERACTION_LIKELY": 3, "PROBABLE_PHONE_USE": 3,
    "TABLET_INTERACTION_LIKELY": 3, "PROBABLE_TABLET_USE": 3,
    "LOOKING_AWAY": 4,
}


def activity_colour(activity: str) -> str:
    """Every activity keeps one colour; anything not recognised stays neutral."""
    palette = current_palette()
    slot = CHART_SLOTS.get(activity)
    return palette.text_muted if slot is None else palette.chart[slot]


def activity_rows(seconds_by_activity: dict[str, float]) -> list[tuple[str, float, str, str]]:
    """Rows for :class:`BreakdownBars`; old and new labels of one activity are added up."""
    totals: dict[str, tuple[float, str]] = {}
    for activity, seconds in seconds_by_activity.items():
        name = tr(f"activity.{activity}")
        totals[name] = (totals.get(name, (0.0, ""))[0] + seconds, activity_colour(activity))
    whole = sum(seconds for seconds, _ in totals.values()) or 1.0
    return [
        (name, seconds, f"{format_duration_hms(seconds)} ({seconds / whole:.0%})", colour)
        for name, (seconds, colour) in totals.items()
    ]


def show_session_report(report, parent: QWidget) -> None:
    """Open one session report in its own window."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(tr("parent.session_report"))
    dialog.resize(1120, 780)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(0, 0, 0, 16)
    layout.addWidget(SessionReportDashboard(report, dialog))
    close = QPushButton(tr("common.close"))
    close.setObjectName("PrimaryButton")
    close.clicked.connect(dialog.accept)
    row = QHBoxLayout()
    row.setContentsMargins(28, 0, 28, 0)
    row.addStretch()
    row.addWidget(close)
    layout.addLayout(row)
    dialog.exec()


class TimelineChart(QWidget):
    """One row per activity over the length of the session.

    Counted time is drawn solid and other time as an outline, so that both stay
    distinguishable without colour. Time runs left to right in every language.
    """

    segment_selected = Signal(int)
    ROW_HEIGHT = 34
    AXIS_HEIGHT = 26

    def __init__(self, segments, parent=None) -> None:
        super().__init__(parent)
        self._segments = list(segments)
        self._names: list[str] = []
        for segment in self._segments:
            name = tr(f"activity.{segment.primary_activity}")
            if name not in self._names:
                self._names.append(name)
        self._hits: list[tuple[QRectF, int]] = []
        self.setMinimumHeight(self.ROW_HEIGHT * len(self._names) + self.AXIS_HEIGHT)
        self.setMouseTracking(True)
        self.setAccessibleName(tr("reports.session_timeline"))

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = current_palette()
        total = sum(segment.duration_seconds for segment in self._segments)
        self._hits = []
        if total <= 0:
            return
        metrics = painter.fontMetrics()
        names_width = min(self.width() // 3, max(metrics.horizontalAdvance(name) for name in self._names) + 16)
        rtl = self.isRightToLeft()
        left, width = 0 if rtl else names_width, self.width() - names_width
        absolute = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignAbsolute
        for row, name in enumerate(self._names):
            top = row * self.ROW_HEIGHT
            painter.setPen(QColor(palette.text))
            area = QRectF(width + 12 if rtl else 0, top, names_width - 12, self.ROW_HEIGHT)
            side = Qt.AlignmentFlag.AlignRight if rtl else Qt.AlignmentFlag.AlignLeft
            text = metrics.elidedText(name, Qt.TextElideMode.ElideRight, int(area.width()))
            painter.drawText(area, side | absolute, text)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(palette.track))
            painter.drawRoundedRect(QRectF(left, top + 9, width, 16), 4, 4)
        elapsed = 0.0
        for index, segment in enumerate(self._segments):
            row = self._names.index(tr(f"activity.{segment.primary_activity}"))
            x = left + width * elapsed / total
            rect = QRectF(x, row * self.ROW_HEIGHT + 9, max(3.0, width * segment.duration_seconds / total), 16)
            colour = QColor(activity_colour(segment.primary_activity))
            if segment.credited:
                painter.fillRect(rect, colour)
            else:
                painter.fillRect(rect, QColor(palette.surface))
                painter.setPen(QPen(colour, 1.5))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(rect.adjusted(1, 1, -1, -1))
            self._hits.append((rect.adjusted(-2, -8, 2, 8), index))
            elapsed += segment.duration_seconds
        small = QFont(self.font())
        small.setPixelSize(12)
        painter.setFont(small)
        painter.setPen(QColor(palette.text_muted))
        axis = QRectF(left, self.ROW_HEIGHT * len(self._names) + 4, width, 20)
        started, ended = self._segments[0].started_at, self._segments[-1].ended_at
        painter.drawText(axis, Qt.AlignmentFlag.AlignLeft | absolute, format_timestamp(started, seconds=True))
        painter.drawText(axis, Qt.AlignmentFlag.AlignRight | absolute, format_timestamp(ended, seconds=True))

    def _segment_at(self, position) -> int | None:
        return next((index for rect, index in reversed(self._hits) if rect.contains(position)), None)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        index = self._segment_at(event.position())
        if index is None:
            QToolTip.hideText()
            return
        segment = self._segments[index]
        text = f"{tr(f'activity.{segment.primary_activity}')}: {format_duration_hms(segment.duration_seconds)}"
        QToolTip.showText(event.globalPosition().toPoint(), text, self)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        index = self._segment_at(event.position())
        if index is not None:
            self.segment_selected.emit(index)


class SessionReportDashboard(QScrollArea):
    """Figures, activity distribution, timeline and intervals of one session."""

    def __init__(self, report, parent=None) -> None:
        super().__init__(parent)
        self.report = report
        self.setWidgetResizable(True)
        self.setAccessibleName(tr("reports.session_dashboard"))
        container = QWidget()
        self.setWidget(container)
        root = QVBoxLayout(container)
        root.setContentsMargins(28, 24, 28, 20)
        root.setSpacing(16)
        self._add_header(root)
        self._add_figures(root)
        if not report.analytics_available:
            missing = label("MutedText", wrap=True)
            missing.setText(tr("reports.analytics_unavailable"))
            root.addWidget(missing)
            root.addStretch()
            return
        body = QHBoxLayout()
        body.setSpacing(16)
        body.addWidget(self._activity_card(), 1)
        body.addWidget(self._accounting_card(), 1)
        root.addLayout(body)
        root.addWidget(self._timeline_card())
        self._add_intervals(root)
        root.addStretch()

    def _add_header(self, root: QVBoxLayout) -> None:
        session = self.report.session
        title = label("PageTitle")
        title.setText(tr("reports.session_dashboard"))
        status = tr("sessions.reset") if session.reset_status else tr(f"session.status_{session.status.value.lower()}")
        line = label("MutedText", wrap=True)
        line.setText(tr("reports.session_status_line", session=session.id, date=self.report.task.task_date, status=status))
        summary = label(wrap=True)
        summary.setText(self.report.summary)
        for widget in (title, line, summary):
            root.addWidget(widget)

    def _add_figures(self, root: QVBoxLayout) -> None:
        report = self.report
        grid = QGridLayout()
        grid.setSpacing(16)
        figures = (
            ("clock", "reports.kpi_credited", format_clock(report.credited_seconds)),
            ("target", "reports.kpi_goal", f"{report.goal_completion_percent:.0f}%"),
            ("smartphone", "reports.kpi_phone", format_clock(report.phone_interaction_seconds)),
            ("user-x", "reports.kpi_absence", format_clock(report.absence_seconds)),
        )
        for column, (icon_name, key, value) in enumerate(figures):
            tile = StatTile(icon_name)
            tile.update_values(tr(key), value)
            grid.addWidget(tile, 0, column)
            grid.setColumnStretch(column, 1)
        root.addLayout(grid)

    @staticmethod
    def _heading(key: str) -> QLabel:
        heading = label("SectionTitle")
        heading.setText(tr(key))
        return heading

    def _activity_card(self) -> QWidget:
        frame, layout = card()
        activity = self.report.credited_activity_seconds
        layout.addWidget(self._heading("reports.activity_bars"))
        note = label("MutedText", wrap=True)
        note.setText(tr("reports.chart_denominator", duration=format_duration_hms(sum(activity.values()))))
        layout.addWidget(note)
        bars = BreakdownBars()
        bars.set_rows(activity_rows(activity), tr("reports.analytics_unavailable"))
        layout.addWidget(bars)
        layout.addStretch()
        return frame

    def _accounting_card(self) -> QWidget:
        report = self.report
        frame, layout = card()
        layout.addWidget(self._heading("reports.interruption_summary"))
        form = QFormLayout()
        form.setHorizontalSpacing(24)
        form.setVerticalSpacing(11)

        def counted(count: int, seconds: float) -> str:
            return tr("reports.count_and_time", count=count, duration=format_duration_hms(seconds))

        elapsed = report.interval_elapsed_seconds
        rows = [
            ("reports.kpi_elapsed", format_duration_hms(elapsed)),
            ("reports.kpi_noncredited", format_duration_hms(report.non_credited_seconds)),
            ("reports.kpi_absence", counted(report.departure_count, report.absence_seconds)),
            ("reports.kpi_technical", counted(report.camera_interruption_count, report.technical_interruption_seconds)),
            ("reports.kpi_break", counted(report.manual_break_count, report.manual_break_seconds)),
            ("reports.kpi_prompts", str(report.prompt_count)),
        ]
        # Only sessions of the first version recorded these interruptions.
        for key, seconds in (
            ("reports.kpi_face_body", report.face_body_interruption_seconds),
            ("reports.kpi_material", report.study_material_interruption_seconds),
        ):
            if seconds:
                rows.append((key, format_duration_hms(seconds)))
        for key, value in rows:
            name, amount = label("MutedText"), label("Strong", wrap=True)
            name.setText(tr(key))
            amount.setText(value)
            form.addRow(name, amount)
        layout.addLayout(form)
        layout.addStretch()
        return frame

    def _timeline_card(self) -> QWidget:
        frame, layout = card()
        layout.addWidget(self._heading("reports.session_timeline"))
        note = label("MutedText", wrap=True)
        note.setText(tr("reports.timeline_note"))
        layout.addWidget(note)
        timeline = TimelineChart(self.report.segments)
        timeline.segment_selected.connect(self._show_segment)
        layout.addWidget(timeline)
        self.detail = label("MutedText", wrap=True)
        self.detail.setText(tr("reports.select_segment"))
        layout.addWidget(self.detail)
        return frame

    def _add_intervals(self, root: QVBoxLayout) -> None:
        self.table = QTableWidget(0, 8)
        prepare_table(self.table, row_height=38)
        self.table.setMinimumHeight(320)
        self.table.setHorizontalHeaderLabels([
            tr("parent.timeline_start"), tr("parent.timeline_end"), tr("parent.timeline_duration"),
            tr("parent.timeline_activity"), tr("parent.timeline_credit"), tr("parent.timeline_reason"),
            tr("reports.source_camera"), tr("reports.evidence_quality"),
        ])
        self.table.setVisible(False)
        self.table.setRowCount(len(self.report.segments))
        for row, segment in enumerate(self.report.segments):
            values = (
                format_timestamp(segment.started_at, seconds=True).split(" ")[-1],
                format_timestamp(segment.ended_at, seconds=True).split(" ")[-1],
                format_clock(segment.duration_seconds), tr(f"activity.{segment.primary_activity}"),
                tr("common.yes") if segment.credited else tr("common.no"),
                tr(f"eligibility.{segment.non_credit_reason}") if segment.non_credit_reason else "-",
                ", ".join(segment.source_camera_ids) or "-", f"{segment.evidence_quality:.0%}",
            )
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(value))
        toggle = QPushButton(tr("reports.show_events"))
        toggle.setCheckable(True)

        def show(visible: bool) -> None:
            self.table.setVisible(visible)
            toggle.setText(tr("reports.hide_events") if visible else tr("reports.show_events"))

        toggle.toggled.connect(show)
        root.addWidget(toggle, 0, Qt.AlignmentFlag.AlignLeading)
        root.addWidget(self.table)

    def _show_segment(self, index: int) -> None:
        segment = self.report.segments[index]
        reason = (
            tr(f"eligibility.{segment.non_credit_reason}") if segment.non_credit_reason else tr("reports.credited_interval")
        )
        self.detail.setText(tr(
            "reports.segment_detail", start=format_timestamp(segment.started_at, seconds=True),
            end=format_timestamp(segment.ended_at, seconds=True), duration=format_clock(segment.duration_seconds),
            activity=tr(f"activity.{segment.primary_activity}"),
            credit=tr("common.yes") if segment.credited else tr("common.no"), reason=reason,
            quality=f"{segment.evidence_quality:.0%}", cameras=", ".join(segment.source_camera_ids) or "-",
        ))
