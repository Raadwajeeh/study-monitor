"""Resolution-independent study-region geometry helpers."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

import cv2
import numpy as np


@dataclass
class StudyROI:
    polygon: list[tuple[float, float]] = field(default_factory=list)

    @property
    def configured(self) -> bool:
        return len(self.polygon) >= 3

    def normalized(self) -> "StudyROI":
        return StudyROI([(min(1.0, max(0.0, x)), min(1.0, max(0.0, y))) for x, y in self.polygon])

    def to_json(self) -> str:
        return json.dumps({"polygon": self.normalized().polygon}, separators=(",", ":"))

    @classmethod
    def from_json(cls, value: str | None) -> "StudyROI":
        try:
            data = json.loads(value or "{}")
            points = [(float(p[0]), float(p[1])) for p in data.get("polygon", [])]
            return cls(points).normalized()
        except (TypeError, ValueError, json.JSONDecodeError, IndexError):
            return cls()

    def pixels(self, width: int, height: int, mirrored: bool = False) -> list[tuple[int, int]]:
        result = []
        for x, y in self.normalized().polygon:
            px = (1.0 - x if mirrored else x) * max(1, width - 1)
            result.append((int(round(px)), int(round(y * max(1, height - 1)))))
        return result

    def contains(self, point: tuple[int, int], width: int, height: int, mirrored: bool = False) -> bool:
        pts = self.pixels(width, height, mirrored)
        if len(pts) < 3:
            return False
        return cv2.pointPolygonTest(np.asarray(pts, dtype=np.int32), point, False) >= 0

    def intersects_box(self, box: tuple[int, int, int, int], width: int, height: int) -> bool:
        pts = self.pixels(width, height)
        if len(pts) < 3:
            return False
        x1, y1, x2, y2 = box
        centre = ((x1 + x2) // 2, (y1 + y2) // 2)
        return cv2.pointPolygonTest(np.asarray(pts, dtype=np.int32), centre, False) >= 0

    def mask(self, width: int, height: int) -> np.ndarray:
        mask = np.zeros((height, width), dtype=np.uint8)
        pts = self.pixels(width, height)
        if len(pts) >= 3:
            cv2.fillPoly(mask, [np.asarray(pts, dtype=np.int32)], 255)
        return mask
