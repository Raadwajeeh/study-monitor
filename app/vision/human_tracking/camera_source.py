"""Explicit-action camera source for the shared local V2 runtime."""

from __future__ import annotations

import platform

import cv2
import numpy as np


class CameraSource:
    """Never probes or opens a physical camera during construction."""

    def __init__(self) -> None:
        self._capture: cv2.VideoCapture | None = None
        self.camera_index: int | None = None
        self.error_message = ""

    @property
    def active(self) -> bool:
        return bool(self._capture is not None and self._capture.isOpened())

    @staticmethod
    def selectable_indices(maximum: int = 5) -> tuple[int, ...]:
        """Return choices without probing devices or activating camera LEDs."""
        return tuple(range(maximum))

    def open(self, index: int, width: int, height: int, fps: int) -> bool:
        self.close()
        backend = cv2.CAP_DSHOW if platform.system() == "Windows" else cv2.CAP_ANY
        capture = cv2.VideoCapture(index, backend)
        if not capture.isOpened() and backend != cv2.CAP_ANY:
            capture.release()
            capture = cv2.VideoCapture(index)
        if not capture.isOpened():
            capture.release()
            self.error_message = f"Unable to open camera {index}"
            return False
        capture.set(cv2.CAP_PROP_FRAME_WIDTH, max(320, int(width)))
        capture.set(cv2.CAP_PROP_FRAME_HEIGHT, max(240, int(height)))
        capture.set(cv2.CAP_PROP_FPS, max(5, int(fps)))
        self._capture = capture
        self.camera_index = index
        self.error_message = ""
        return True

    def read(self) -> tuple[bool, np.ndarray | None]:
        if not self.active or self._capture is None:
            return False, None
        ok, frame = self._capture.read()
        if not ok or frame is None:
            self.error_message = "Camera stopped returning frames"
            return False, None
        return True, frame

    def close(self) -> None:
        if self._capture is not None:
            self._capture.release()
        self._capture = None
        self.camera_index = None

