"""Calibration preview with independently switchable scene overlays and zone editing."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPen, QPolygonF

from app.vision.human_tracking.preview_widget import DiagnosticPreview
from .profile import CalibrationProfile
from .scene_analyzer import SceneAnalysis


class CalibrationPreview(DiagnosticPreview):
    workspace_changed = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self._profile: CalibrationProfile | None = None
        self._scene: SceneAnalysis | None = None
        self._workspace_edit = False
        self._workspace_text = "workspace"
        self._workspace_drag: int | str | None = None
        self._workspace_start: tuple[float, float] | None = None
        self._show_workspace = self._show_objects = self._show_zones = self._show_hands = True

    def set_workspace_text(self, text: str) -> None:
        self._workspace_text = text
        self.update()

    def set_profile(self, profile: CalibrationProfile) -> None:
        self._profile = profile
        self.set_location(profile.student_region, True)
        self.update()

    def set_scene(self, scene: SceneAnalysis | None) -> None:
        self._scene = scene
        self.update()

    def set_calibration_overlays(self, *, workspace: bool, objects: bool, zones: bool, hands: bool) -> None:
        self._show_workspace, self._show_objects = bool(workspace), bool(objects)
        self._show_zones, self._show_hands = bool(zones), bool(hands)
        self.update()

    def set_workspace_edit_enabled(self, enabled: bool) -> None:
        self._workspace_edit = bool(enabled)
        if enabled:
            self.set_location_edit_enabled(False)
        self.setCursor(Qt.CursorShape.CrossCursor if enabled else Qt.CursorShape.ArrowCursor)

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if self._profile is None:
            return
        painter = QPainter(self)
        transform = self.transform()
        if self._show_zones:
            colors = {"face": "#ab47bc", "body": "#29b6f6", "work": "#ffb74d", "device": "#66bb6a"}
            for name, zone in self._profile.zones.items():
                if not zone.enabled:
                    continue
                rect = QRectF(*transform.normalized_box_to_target(zone.bounds))
                painter.setPen(QPen(QColor(colors.get(name, "#eeeeee")), 1, Qt.PenStyle.DotLine))
                painter.drawRect(rect)
                painter.drawText(rect.adjusted(3, 3, -3, -3), Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight, name)
        if self._show_workspace:
            points = [QPointF(*transform.normalized_to_target(point)) for point in self._profile.workspace_polygon]
            painter.setPen(QPen(QColor("#ffb300"), 3, Qt.PenStyle.DashLine))
            if len(points) >= 3:
                painter.drawPolygon(QPolygonF(points))
                painter.drawText(points[0] + QPointF(4, -5), self._workspace_text)
                if self._workspace_edit:
                    painter.setBrush(QColor("#ffb300"))
                    for point in points:
                        painter.drawEllipse(point, 5, 5)
        if self._scene and self._show_objects:
            for item in self._scene.scene_objects:
                rect = QRectF(*transform.normalized_box_to_target(item.bbox))
                painter.setPen(QPen(QColor("#26a69a"), 2))
                painter.drawRect(rect)
                painter.drawText(rect.topLeft() + QPointF(2, -3), f"{item.category} {item.confidence:.0%} (model)")
            for box in self._scene.geometric_documents:
                rect = QRectF(*transform.normalized_box_to_target(box))
                painter.setPen(QPen(QColor("#ffee58"), 2, Qt.PenStyle.DashDotLine))
                painter.drawRect(rect)
                painter.drawText(rect.topLeft() + QPointF(2, -3), "document geometry (estimate)")
        if self._scene and self._show_hands:
            for label, observation in (("L wrist (pose)", self._scene.left_hand), ("R wrist (pose)", self._scene.right_hand)):
                if observation.payload and observation.current:
                    point = QPointF(*transform.normalized_to_target(observation.payload))
                    painter.setPen(QPen(QColor("#ef5350"), 5))
                    painter.drawEllipse(point, 7, 7)
                    painter.drawText(point + QPointF(8, -8), label)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if not self._workspace_edit or self._profile is None or event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        transform = self.transform()
        points = [QPointF(*transform.normalized_to_target(point)) for point in self._profile.workspace_polygon]
        cursor = event.position()
        distances = [abs(cursor.x() - point.x()) + abs(cursor.y() - point.y()) for point in points]
        nearest = min(range(len(points)), key=distances.__getitem__) if points else -1
        if nearest >= 0 and distances[nearest] <= 24:
            self._workspace_drag = nearest
        else:
            self._workspace_drag = "new"
            self._workspace_start = transform.target_to_normalized((cursor.x(), cursor.y()))
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._workspace_drag is None or self._profile is None:
            return super().mouseMoveEvent(event)
        current = self.transform().target_to_normalized((event.position().x(), event.position().y()))
        points = list(self._profile.workspace_polygon)
        if self._workspace_drag == "new" and self._workspace_start:
            x1, x2 = sorted((self._workspace_start[0], current[0]))
            y1, y2 = sorted((self._workspace_start[1], current[1]))
            if x2 - x1 >= 0.03 and y2 - y1 >= 0.03:
                points = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
        elif isinstance(self._workspace_drag, int) and self._workspace_drag < len(points):
            points[self._workspace_drag] = current
        self._profile = replace(self._profile, workspace_polygon=tuple(points))
        self.update()
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._workspace_drag is not None:
            self._workspace_drag = None
            self._workspace_start = None
            if self._profile:
                self.workspace_changed.emit(self._profile.workspace_polygon)
            event.accept()
            return
        super().mouseReleaseEvent(event)
