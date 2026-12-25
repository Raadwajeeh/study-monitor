"""Pure coordinate transforms for mirrored, resized, letterboxed previews."""

from __future__ import annotations

from dataclasses import dataclass

from .detector_interface import NormalizedBox, NormalizedPoint


@dataclass(frozen=True)
class PreviewTransform:
    source_size: tuple[int, int]
    target_size: tuple[int, int]
    mirrored: bool = False

    @property
    def content_rect(self) -> tuple[float, float, float, float]:
        source_width, source_height = self.source_size
        target_width, target_height = self.target_size
        if source_width <= 0 or source_height <= 0 or target_width <= 0 or target_height <= 0:
            return (0.0, 0.0, 0.0, 0.0)
        scale = min(target_width / source_width, target_height / source_height)
        width, height = source_width * scale, source_height * scale
        return ((target_width - width) / 2.0, (target_height - height) / 2.0, width, height)

    def normalized_to_target(self, point: NormalizedPoint) -> tuple[float, float]:
        x, y = point
        if self.mirrored:
            x = 1.0 - x
        left, top, width, height = self.content_rect
        return left + x * width, top + y * height

    def target_to_normalized(self, point: tuple[float, float], clamp: bool = True) -> NormalizedPoint:
        left, top, width, height = self.content_rect
        if width <= 0 or height <= 0:
            return (0.0, 0.0)
        x = (point[0] - left) / width
        y = (point[1] - top) / height
        if self.mirrored:
            x = 1.0 - x
        if clamp:
            x = max(0.0, min(1.0, x))
            y = max(0.0, min(1.0, y))
        return x, y

    def normalized_box_to_target(self, box: NormalizedBox) -> tuple[float, float, float, float]:
        first = self.normalized_to_target((box[0], box[1]))
        second = self.normalized_to_target((box[2], box[3]))
        left, right = sorted((first[0], second[0]))
        top, bottom = sorted((first[1], second[1]))
        return left, top, right - left, bottom - top

    def target_box_to_normalized(self, box: tuple[float, float, float, float]) -> NormalizedBox:
        first = self.target_to_normalized((box[0], box[1]))
        second = self.target_to_normalized((box[0] + box[2], box[1] + box[3]))
        x1, x2 = sorted((first[0], second[0]))
        y1, y2 = sorted((first[1], second[1]))
        return x1, y1, x2, y2

