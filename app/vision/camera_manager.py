"""Cross-platform OpenCV camera enumeration, capture, and visibility diagnostics."""

from __future__ import annotations

import logging
import platform
from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np

logger = logging.getLogger(__name__)

def canonical_camera_key(index: int) -> str:
    """Return one stable-in-app key format, with the camera index as fallback identity."""
    return f"opencv:{platform.system().lower()}:{int(index)}"


@dataclass
class CameraInfo:
    index: int
    label: str
    device_key: str = ""
    backend: str = "opencv"
    width: int = 0
    height: int = 0
    resolutions: tuple[tuple[int, int], ...] = ((640, 480), (1280, 720), (1920, 1080))


class CameraManager:
    """Manages local webcam access via OpenCV without background surveillance."""

    def __init__(self) -> None:
        self._cap: Optional[cv2.VideoCapture] = None
        self._active_index: Optional[int] = None

    @staticmethod
    def _preferred_backend() -> int:
        if platform.system() == "Windows":
            return cv2.CAP_DSHOW
        if platform.system() == "Linux":
            return cv2.CAP_V4L2
        return cv2.CAP_ANY

    @classmethod
    def list_available_cameras(cls, max_index: int = 5) -> list[CameraInfo]:
        """Probe camera indices 0..max_index-1 safely and return available devices."""
        cameras: list[CameraInfo] = []
        backend = cls._preferred_backend()
        for idx in range(max_index):
            cap = None
            try:
                cap = cv2.VideoCapture(idx, backend)
                if not cap.isOpened():
                    cap.release()
                    cap = cv2.VideoCapture(idx)
                if cap.isOpened():
                    ret, _ = cap.read()
                    if ret:
                        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 640)
                        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 480)
                        # OpenCV does not expose a cross-platform hardware ID. Keep an explicit
                        # backend-scoped key and allow a future OS enumerator to replace it.
                        cameras.append(CameraInfo(index=idx, label=f"Camera {idx} ({w}x{h})", device_key=canonical_camera_key(idx), width=w, height=h))
            except Exception as exc:
                logger.debug("Camera probe %d error: %s", idx, exc)
            finally:
                if cap is not None:
                    cap.release()
        return cameras

    def open(self, camera_index: int = 0, width: int = 1280, height: int = 720, fps: int = 20) -> tuple[bool, str]:
        """Open the specified camera index. Returns (success, error_message)."""
        self.release()
        backend = self._preferred_backend()
        try:
            cap = cv2.VideoCapture(camera_index, backend)
            if not cap.isOpened():
                cap.release()
                cap = cv2.VideoCapture(camera_index)
            if not cap.isOpened():
                cap.release()
                return False, f"Unable to open camera {camera_index}. Check connection or permissions."

            cap.set(cv2.CAP_PROP_FRAME_WIDTH, max(320, int(width)))
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, max(240, int(height)))
            cap.set(cv2.CAP_PROP_FPS, max(5, int(fps)))

            ret, frame = cap.read()
            if not ret or frame is None:
                cap.release()
                return False, f"Camera {camera_index} opened but did not return frames (may be in use)."

            self._cap = cap
            self._active_index = camera_index
            logger.info("Opened camera index %d", camera_index)
            return True, ""
        except Exception as exc:
            logger.exception("Failed opening camera %d", camera_index)
            return False, str(exc)

    def read_frame(self) -> tuple[bool, Optional[np.ndarray]]:
        if self._cap is None or not self._cap.isOpened():
            return False, None
        try:
            ret, frame = self._cap.read()
            if not ret or frame is None:
                return False, None
            return True, frame
        except Exception as exc:
            logger.warning("Camera read error: %s", exc)
            return False, None

    def release(self) -> None:
        if self._cap is not None:
            try:
                self._cap.release()
                logger.info("Released camera index %s", self._active_index)
            except Exception as exc:
                logger.warning("Error releasing camera: %s", exc)
            finally:
                self._cap = None
                self._active_index = None

    @staticmethod
    def assess_visibility(
        frame_bgr: np.ndarray,
        low_light_threshold: float = 35.0,
        obstruction_std_threshold: float = 10.0,
    ) -> tuple[bool, bool, float]:
        """Check for camera obstruction or poor lighting.

        Returns (is_obstructed, is_low_light, mean_brightness).
        """
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        mean_val = float(np.mean(gray))
        std_val = float(np.std(gray))

        # Uniform frame (covered lens / blocked sensor) has near-zero variance
        is_obstructed = std_val < obstruction_std_threshold and (mean_val < 30.0 or mean_val > 235.0 or std_val < 5.0)
        is_low_light = mean_val < low_light_threshold
        return is_obstructed, is_low_light, mean_val
