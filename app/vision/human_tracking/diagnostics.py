"""Thread-safe, stage-specific performance diagnostics."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from threading import RLock


@dataclass(frozen=True)
class PerformanceSnapshot:
    camera_capture_fps: float = 0.0
    preview_rendering_fps: float = 0.0
    person_detection_fps: float = 0.0
    pose_inference_fps: float = 0.0
    face_inference_fps: float = 0.0
    average_inference_latency_ms: float = 0.0
    recent_peak_inference_latency_ms: float = 0.0
    observation_age_seconds: float | None = None
    intentionally_skipped_frames: int = 0
    capture_failures: int = 0
    frames_replaced_before_inference: int = 0
    stale_results_rejected: int = 0
    worker_status: str = "stopped"


class SlidingRate:
    def __init__(self, window_seconds: float = 3.0) -> None:
        self.window_seconds = window_seconds
        self._timestamps: deque[float] = deque()

    def add(self, now: float) -> None:
        self._timestamps.append(now)
        self._trim(now)

    def rate(self, now: float) -> float:
        self._trim(now)
        if len(self._timestamps) < 2:
            return 0.0
        duration = self._timestamps[-1] - self._timestamps[0]
        return (len(self._timestamps) - 1) / duration if duration > 0 else 0.0

    def reset(self) -> None:
        self._timestamps.clear()

    def _trim(self, now: float) -> None:
        cutoff = now - self.window_seconds
        while self._timestamps and self._timestamps[0] < cutoff:
            self._timestamps.popleft()


class WorkerMetrics:
    def __init__(self, window_seconds: float = 3.0) -> None:
        self._lock = RLock()
        self._capture = SlidingRate(window_seconds)
        self._person = SlidingRate(window_seconds)
        self._pose = SlidingRate(window_seconds)
        self._face = SlidingRate(window_seconds)
        self._latencies: deque[tuple[float, float]] = deque()
        self._window_seconds = window_seconds
        self._intentionally_skipped = 0
        self._capture_failures = 0
        self._stale_results = 0
        self._status = "stopped"

    def capture_frame(self, now: float) -> None:
        with self._lock:
            self._capture.add(now)

    def inference_result(
        self,
        now: float,
        latency_ms: float,
        *,
        person_ran: bool,
        pose_ran: bool,
        face_ran: bool,
    ) -> None:
        with self._lock:
            if person_ran:
                self._person.add(now)
            if pose_ran:
                self._pose.add(now)
            if face_ran:
                self._face.add(now)
            self._latencies.append((now, max(0.0, latency_ms)))
            self._trim_latencies(now)

    def intentionally_skipped(self) -> None:
        with self._lock:
            self._intentionally_skipped += 1

    def capture_failure(self) -> None:
        with self._lock:
            self._capture_failures += 1

    def stale_result_rejected(self) -> None:
        with self._lock:
            self._stale_results += 1

    def set_status(self, status: str) -> None:
        with self._lock:
            self._status = status

    def snapshot(
        self,
        now: float,
        *,
        observation_age_seconds: float | None,
        frames_replaced_before_inference: int,
        preview_rendering_fps: float = 0.0,
    ) -> PerformanceSnapshot:
        with self._lock:
            self._trim_latencies(now)
            latencies = [value for _, value in self._latencies]
            return PerformanceSnapshot(
                camera_capture_fps=self._capture.rate(now),
                preview_rendering_fps=preview_rendering_fps,
                person_detection_fps=self._person.rate(now),
                pose_inference_fps=self._pose.rate(now),
                face_inference_fps=self._face.rate(now),
                average_inference_latency_ms=sum(latencies) / len(latencies) if latencies else 0.0,
                recent_peak_inference_latency_ms=max(latencies, default=0.0),
                observation_age_seconds=observation_age_seconds,
                intentionally_skipped_frames=self._intentionally_skipped,
                capture_failures=self._capture_failures,
                frames_replaced_before_inference=max(0, frames_replaced_before_inference),
                stale_results_rejected=self._stale_results,
                worker_status=self._status,
            )

    def _trim_latencies(self, now: float) -> None:
        cutoff = now - self._window_seconds
        while self._latencies and self._latencies[0][0] < cutoff:
            self._latencies.popleft()

