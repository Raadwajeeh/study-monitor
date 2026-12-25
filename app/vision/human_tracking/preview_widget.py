"""Resizable preview with truthful normalized overlays and location editing."""

from __future__ import annotations

from dataclasses import dataclass
import time

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from .detector_interface import NormalizedBox
from .diagnostics import SlidingRate
from .overlay_geometry import PreviewTransform
from .vision_worker import WorkerSnapshot


@dataclass
class OverlayOptions:
    boxes: bool = True
    track_labels: bool = True
    source_and_confidence: bool = True
    body_landmarks: bool = True
    face_landmarks: bool = True
    study_location: bool = True


class DiagnosticPreview(QWidget):
    location_changed = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumSize(520, 360)
        self.setMouseTracking(True)
        self._frame: np.ndarray | None = None
        self._frame_sequence = 0
        self._painted_sequence = -1
        self._snapshot: WorkerSnapshot | None = None
        self._mirrored = False
        self._options = OverlayOptions()
        self._location: NormalizedBox = (0.10, 0.05, 0.90, 0.98)
        self._location_filter_enabled = False
        self._location_edit_enabled = False
        self._drag_handle: int | str | None = None
        self._drag_start: tuple[float, float] | None = None
        self._render_rate = SlidingRate(3.0)
        self._camera_off_text = "Camera is off — activation requires Start Camera"
        self._location_text = "student location"

    def set_texts(self, *, camera_off: str, location: str) -> None:
        """Replace the built-in English texts of the standalone diagnostics."""
        self._camera_off_text, self._location_text = camera_off, location
        self.update()

    def set_frame(self, frame_bgr: np.ndarray, sequence: int) -> None:
        self._frame = frame_bgr
        self._frame_sequence = sequence
        self.update()

    def clear_frame(self) -> None:
        self._frame = None
        self._snapshot = None
        self._frame_sequence = 0
        self._painted_sequence = -1
        self.update()

    def set_snapshot(self, snapshot: WorkerSnapshot) -> None:
        self._snapshot = snapshot
        self.update()

    def set_mirrored(self, mirrored: bool) -> None:
        self._mirrored = bool(mirrored)
        self.update()

    def set_overlay_options(self, options: OverlayOptions) -> None:
        self._options = options
        self.update()

    def set_location(self, region: NormalizedBox, enabled: bool) -> None:
        self._location = region
        self._location_filter_enabled = enabled
        self.update()

    @property
    def location(self) -> NormalizedBox:
        return self._location

    def set_location_edit_enabled(self, enabled: bool) -> None:
        self._location_edit_enabled = bool(enabled)
        self.setCursor(Qt.CursorShape.CrossCursor if enabled else Qt.CursorShape.ArrowCursor)

    def preview_fps(self, now: float | None = None) -> float:
        return self._render_rate.rate(time.monotonic() if now is None else now)

    def transform(self) -> PreviewTransform:
        if self._frame is None:
            return PreviewTransform((1, 1), (self.width(), self.height()), self._mirrored)
        height, width = self._frame.shape[:2]
        return PreviewTransform((width, height), (self.width(), self.height()), self._mirrored)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        corners = QPainterPath()
        corners.addRoundedRect(QRectF(self.rect()), 14, 14)
        painter.setClipPath(corners)
        painter.fillRect(self.rect(), QColor("#1a0e12"))
        if self._frame is None:
            painter.setPen(QColor("#f8efe8"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._camera_off_text)
            return
        rgb = np.ascontiguousarray(self._frame[:, :, ::-1])
        height, width, channels = rgb.shape
        image = QImage(rgb.data, width, height, channels * width, QImage.Format.Format_RGB888)
        if self._mirrored:
            image = image.mirrored(True, False)
        left, top, shown_width, shown_height = self.transform().content_rect
        painter.drawImage(QRectF(left, top, shown_width, shown_height), image)
        if self._frame_sequence != self._painted_sequence:
            self._painted_sequence = self._frame_sequence
            self._render_rate.add(time.monotonic())
        self._draw_overlays(painter)

    def _draw_overlays(self, painter: QPainter) -> None:
        transform = self.transform()
        snapshot = self._snapshot
        if snapshot and snapshot.tracking:
            tracking = snapshot.tracking
            selected_id = snapshot.presence.track_id
            for track in tracking.active_tracks:
                selected = track.track_id == selected_id
                if track.missing_seconds > 0:
                    color, style = QColor("#9aa0a6"), Qt.PenStyle.DotLine
                elif tracking.ambiguous and selected:
                    color, style = QColor("#ff9800"), Qt.PenStyle.DashLine
                elif selected:
                    color, style = QColor("#35c759"), Qt.PenStyle.SolidLine
                else:
                    color, style = QColor("#29b6f6"), Qt.PenStyle.DashLine
                self._draw_track(painter, transform, track, color, style, selected)
            for track in tracking.expired_tracks:
                self._draw_track(
                    painter,
                    transform,
                    track,
                    QColor("#ef5350"),
                    Qt.PenStyle.DashDotLine,
                    False,
                    label_suffix=" expired",
                )
        if self._options.study_location:
            rect = QRectF(*transform.normalized_box_to_target(self._location))
            color = QColor("#ffb74d") if self._location_filter_enabled else QColor("#8d6e63")
            painter.setPen(QPen(color, 2 if self._location_filter_enabled else 1, Qt.PenStyle.DashLine))
            painter.drawRect(rect)
            painter.drawText(rect.adjusted(4, 4, -4, -4), Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft, self._location_text)
            if self._location_edit_enabled:
                painter.setBrush(color)
                for point in (rect.topLeft(), rect.topRight(), rect.bottomRight(), rect.bottomLeft()):
                    painter.drawEllipse(point, 5, 5)

    def _draw_track(self, painter, transform, track, color, style, selected, label_suffix: str = "") -> None:
        rect = QRectF(*transform.normalized_box_to_target(track.bbox))
        if self._options.boxes:
            painter.setPen(QPen(color, 3 if selected else 2, style))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rect)
        if self._options.track_labels:
            parts = [f"track {track.track_id}{label_suffix}"]
            if self._options.source_and_confidence:
                parts.append(track.source)
                parts.append(f"{track.evidence_quality:.0%}")
            painter.setPen(QPen(color, 1))
            painter.drawText(QPointF(rect.left(), max(14.0, rect.top() - 5.0)), " | ".join(parts))
        if self._options.body_landmarks:
            painter.setPen(QPen(QColor("#fff9f0"), 4))
            for point in track.landmarks:
                x, y = transform.normalized_to_target(point)
                painter.drawPoint(QPointF(x, y))
        if self._options.face_landmarks and track.face_bbox is not None:
            face_rect = QRectF(*transform.normalized_box_to_target(track.face_bbox))
            painter.setPen(QPen(QColor("#d1af6f"), 1, Qt.PenStyle.SolidLine))
            painter.drawRect(face_rect)
            for point in track.face_landmarks:
                x, y = transform.normalized_to_target(point)
                painter.drawPoint(QPointF(x, y))

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if not self._location_edit_enabled or event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        transform = self.transform()
        rect = QRectF(*transform.normalized_box_to_target(self._location))
        points = (rect.topLeft(), rect.topRight(), rect.bottomRight(), rect.bottomLeft())
        cursor = event.position()
        distances = [abs(cursor.x() - point.x()) + abs(cursor.y() - point.y()) for point in points]
        nearest = min(range(4), key=distances.__getitem__)
        if distances[nearest] <= 24.0:
            self._drag_handle = nearest
        else:
            self._drag_handle = "new"
            self._drag_start = transform.target_to_normalized((cursor.x(), cursor.y()))
            self._location = (*self._drag_start, *self._drag_start)
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_handle is None:
            return super().mouseMoveEvent(event)
        current = self.transform().target_to_normalized((event.position().x(), event.position().y()))
        x1, y1, x2, y2 = self._location
        if self._drag_handle == "new" and self._drag_start is not None:
            x1, x2 = sorted((self._drag_start[0], current[0]))
            y1, y2 = sorted((self._drag_start[1], current[1]))
        elif self._drag_handle == 0:
            x1, y1 = current
        elif self._drag_handle == 1:
            x2, y1 = current
        elif self._drag_handle == 2:
            x2, y2 = current
        elif self._drag_handle == 3:
            x1, y2 = current
        x1, x2 = sorted((x1, x2))
        y1, y2 = sorted((y1, y2))
        if x2 - x1 >= 0.03 and y2 - y1 >= 0.03:
            self._location = (x1, y1, x2, y2)
            self.update()
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_handle is not None:
            self._drag_handle = None
            self._drag_start = None
            self.location_changed.emit(self._location)
            event.accept()
            return
        super().mouseReleaseEvent(event)

