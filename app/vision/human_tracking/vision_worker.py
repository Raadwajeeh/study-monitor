"""Bounded capture, inference, and presence-decision worker architecture."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from pathlib import Path
from queue import Empty, Queue
from threading import Condition, Event, RLock
import time

import cv2
import numpy as np
from PySide6.QtCore import QThread, Signal

from app.monitoring.session_controller import AccountingCategory, SessionController, SessionInterval, SessionSnapshot, SessionState

from .camera_source import CameraSource
from .detector_interface import DetectorFrameResult, NormalizedBox
from .diagnostics import PerformanceSnapshot, WorkerMetrics
from .event_timeline import EventTimeline, PresenceEvent
from .mediapipe_backend import MediaPipeHumanDetector
from .presence_engine import PresenceDecision, PresenceEngine, PresenceFrame, PresenceState
from .presence_tracker import TemporalPresenceTracker, TrackingResult
from .settings import HumanTrackingSettings
from .study_indicators import StudyIndicatorEstimator, StudyIndicators


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CapturedFrame:
    frame_bgr: np.ndarray
    timestamp_monotonic: float
    sequence: int


@dataclass(frozen=True)
class ObservationPacket:
    capture_timestamp: float
    completed_timestamp: float
    sequence: int
    detection: DetectorFrameResult
    tracking: TrackingResult
    indicators: StudyIndicators | None = None


@dataclass(frozen=True)
class WorkerSnapshot:
    timestamp_monotonic: float
    detection: DetectorFrameResult | None
    tracking: TrackingResult | None
    presence: PresenceDecision
    session: SessionSnapshot
    intervals: tuple[SessionInterval, ...]
    performance: PerformanceSnapshot
    events: tuple[PresenceEvent, ...]
    indicators: StudyIndicators | None = None
    # Seconds left to answer the "are you still there?" question, or ``None``.
    prompt_seconds_left: float | None = None


class LatestValueBuffer:
    """One-slot buffer: producers replace stale work instead of building backlog."""

    def __init__(self) -> None:
        self._condition = Condition()
        self._item = None
        self._closed = False
        self._replaced = 0

    @property
    def replaced_count(self) -> int:
        with self._condition:
            return self._replaced

    @property
    def closed(self) -> bool:
        with self._condition:
            return self._closed

    def put(self, item) -> bool:
        with self._condition:
            if self._closed:
                return False
            if self._item is not None:
                self._replaced += 1
            self._item = item
            self._condition.notify()
            return True

    def take_latest(self, timeout: float | None = None):
        with self._condition:
            if self._item is None and not self._closed:
                self._condition.wait(timeout)
            item = self._item
            self._item = None
            return item

    def close(self) -> None:
        with self._condition:
            self._closed = True
            self._condition.notify_all()


class RuntimeTrackingConfig:
    def __init__(self, settings: HumanTrackingSettings) -> None:
        self._lock = RLock()
        self._region = settings.study_location
        self._enabled = settings.location_filter_enabled

    def set_location(self, region: NormalizedBox, enabled: bool) -> None:
        x1, y1, x2, y2 = region
        if not (0.0 <= x1 < x2 <= 1.0 and 0.0 <= y1 < y2 <= 1.0):
            raise ValueError("Location must be a non-empty normalized rectangle")
        with self._lock:
            self._region = region
            self._enabled = bool(enabled)

    def snapshot(self) -> tuple[NormalizedBox, bool]:
        with self._lock:
            return self._region, self._enabled


class ControlChannel:
    def __init__(self) -> None:
        self._queue: Queue[tuple[str, object, float]] = Queue()

    def send(self, command: str, payload: object = None, now: float | None = None) -> None:
        self._queue.put((command, payload, time.monotonic() if now is None else now))

    def drain(self) -> tuple[tuple[str, object, float], ...]:
        commands: list[tuple[str, object, float]] = []
        while True:
            try:
                commands.append(self._queue.get_nowait())
            except Empty:
                return tuple(commands)


class PresenceCoordinator:
    """Single owner of presence decisions and session-controller updates.

    The coordinator is independent from Qt and is exercised by deterministic
    tests. A watchdog call remains valid when camera or inference threads stall.
    """

    def __init__(
        self,
        settings: HumanTrackingSettings,
        metrics: WorkerMetrics,
        frame_buffer: LatestValueBuffer,
        started_monotonic: float,
        goal_seconds: float = 0.0,
        previously_credited_seconds: float = 0.0,
    ) -> None:
        self.settings = settings
        self.metrics = metrics
        self.frame_buffer = frame_buffer
        self.engine = PresenceEngine(settings)
        self.session = SessionController(
            goal_seconds,
            previously_credited_seconds=previously_credited_seconds,
            max_presence_age_seconds=settings.max_observation_age_seconds,
        )
        self.timeline = EventTimeline(started_monotonic)
        self.camera_active = False
        self.camera_started_at: float | None = None
        self.last_observation_timestamp: float | None = None
        self.last_detection: DetectorFrameResult | None = None
        self.last_tracking: TrackingResult | None = None
        self.last_decision = self.engine.update(None, started_monotonic)
        self._previous_person_detected = False
        self._previous_timer_credit = False
        self._presence_confirmed_once = False
        self.last_indicators: StudyIndicators | None = None
        self._hold: AccountingCategory | None = None
        self._prompt_started_at: float | None = None
        self._prompt_timed_out = False
        self._prompt_answered_at: float | None = None

    def confirm_presence(self, now: float) -> None:
        """The student answered the stillness question on screen."""
        self._prompt_answered_at = now
        if self._prompt_started_at is not None:
            self._close_prompt("presence_prompt_response", "answered_on_screen", now)

    def _close_prompt(self, event_type: str, reason: str, now: float) -> None:
        self._prompt_started_at = None
        self._prompt_timed_out = False
        self._record_state_event(event_type, reason, now)

    def _record_state_event(self, event_type: str, reason: str, now: float) -> None:
        state = self.last_decision.state.value
        self.timeline.record(
            event_type, now, previous_state=state, new_state=state,
            decision_reason=reason, track_id=self.last_decision.track_id,
        )

    def _credit_hold(self, decision: PresenceDecision, now: float) -> AccountingCategory | None:
        """Decide whether a present student's time must be withheld, and why."""
        indicators = self.last_indicators
        if (
            decision.state != PresenceState.PRESENT
            or indicators is None
            or now - indicators.timestamp_monotonic > self.settings.max_observation_age_seconds
        ):
            if self._prompt_started_at is not None and decision.state != PresenceState.PRESENT:
                self._close_prompt("presence_prompt_cancelled", "student_no_longer_present", now)
            return None
        self._update_stillness_prompt(indicators, now)
        if self._prompt_timed_out:
            return AccountingCategory.UNCONFIRMED_PRESENCE
        if self.settings.phone_blocking_enabled and indicators.phone_in_use:
            return AccountingCategory.PHONE_USE
        return None

    def _update_stillness_prompt(self, indicators: StudyIndicators, now: float) -> None:
        if not self.settings.stillness_prompt_enabled:
            return
        still = indicators.still_seconds or 0.0
        if self._prompt_answered_at is not None:
            still = min(still, max(0.0, now - self._prompt_answered_at))
        if still < self.settings.stillness_prompt_seconds:
            if self._prompt_started_at is not None:
                self._close_prompt("presence_prompt_cancelled", "movement_observed", now)
            return
        if self._prompt_started_at is None:
            if self.session.snapshot().state != SessionState.ACTIVE:
                return
            self._prompt_started_at = now
            self._record_state_event("presence_prompt_shown", "no_visible_movement", now)
        elif not self._prompt_timed_out and now - self._prompt_started_at >= self.settings.stillness_response_seconds:
            self._prompt_timed_out = True
            self._record_state_event("presence_prompt_timeout", "no_movement_and_no_answer", now)

    def _prompt_seconds_left(self, now: float) -> float | None:
        if self._prompt_started_at is None:
            return None
        return max(0.0, self.settings.stillness_response_seconds - (now - self._prompt_started_at))

    def camera_started(self, now: float) -> None:
        self.camera_active = True
        self.camera_started_at = now
        self.engine.reset()
        self.last_observation_timestamp = None
        self.last_indicators = None
        previous = self.last_decision.state.value
        self.last_decision = self.engine.update(None, now)
        self.timeline.record(
            "camera_started",
            now,
            previous_state=previous,
            new_state=self.last_decision.state.value,
            decision_reason="camera_opened_by_user",
        )

    def camera_stopped(self, now: float, reason: str = "camera_stopped_by_user") -> None:
        self.camera_active = False
        previous = self.last_decision.state
        frame = PresenceFrame(now, False, False, None, reason)
        decision = self.engine.update(frame, now)
        self._apply_decision(decision, now, previous, event_override="camera_stopped")

    def timer_start(self, now: float) -> None:
        was_running = self.session.snapshot().running
        self.session.start(now)
        if not was_running:
            self.timeline.record(
                "timer_resumed",
                now,
                previous_state=self.last_decision.state.value,
                new_state=self.last_decision.state.value,
                decision_reason="manual_timer_start",
                track_id=self.last_decision.track_id,
            )

    def timer_stop(self, now: float) -> None:
        was_running = self.session.snapshot().running
        self.session.stop(now)
        if was_running:
            self.timeline.record(
                "timer_suspended",
                now,
                previous_state=self.last_decision.state.value,
                new_state=self.last_decision.state.value,
                decision_reason="manual_timer_stop",
                track_id=self.last_decision.track_id,
            )

    def manual_pause(self, now: float) -> None:
        before = self.session.snapshot().state
        after = self.session.pause(now)
        if after.state != before:
            self.timeline.record(
                "manual_pause",
                now,
                previous_state=before.value,
                new_state=after.state.value,
                decision_reason=after.decision_reason,
                track_id=self.last_decision.track_id,
            )

    def manual_resume(self, now: float) -> None:
        before = self.session.snapshot().state
        resumed = self.session.resume(now)
        after = self.session.snapshot()
        self.timeline.record(
            "manual_resume" if resumed else "manual_resume_rejected",
            now,
            previous_state=before.value,
            new_state=after.state.value,
            decision_reason=after.decision_reason,
            track_id=self.last_decision.track_id,
        )

    def reset(self, now: float) -> None:
        self.engine.reset()
        self.session.reset(confirmed=True, now=now)
        self.last_observation_timestamp = None
        self.last_detection = None
        self.last_tracking = None
        self.last_decision = self.engine.update(None, now)
        self._previous_person_detected = False
        self._previous_timer_credit = False
        self._presence_confirmed_once = False
        self.last_indicators = None
        self._hold = None
        self._prompt_started_at = None
        self._prompt_timed_out = False
        self._prompt_answered_at = None

    def accept_observation(self, packet: ObservationPacket, now: float) -> bool:
        if self.last_observation_timestamp is not None and packet.capture_timestamp <= self.last_observation_timestamp:
            self.metrics.stale_result_rejected()
            return False
        if now - packet.capture_timestamp > self.settings.max_observation_age_seconds:
            self.metrics.stale_result_rejected()
            previous = self.last_decision.state
            decision = self.engine.update(
                PresenceFrame(
                    packet.capture_timestamp,
                    True,
                    False,
                    None,
                    "stale_queued_observation",
                ),
                now,
            )
            self._apply_decision(
                decision,
                now,
                previous,
                effective_transition_time=packet.capture_timestamp
                + self.settings.max_observation_age_seconds,
            )
            return False
        self.last_observation_timestamp = packet.capture_timestamp
        self.last_detection = packet.detection
        self.last_tracking = packet.tracking
        self.last_indicators = packet.indicators
        if packet.indicators is not None:
            self.session.set_activity(packet.indicators.activity, now)
        previous = self.last_decision.state
        frame = PresenceFrame(
            timestamp_monotonic=packet.capture_timestamp,
            camera_available=True,
            frame_fresh=True,
            tracking=packet.tracking,
            camera_reason=packet.detection.error,
        )
        decision = self.engine.update(frame, now)
        self._record_tracking_events(packet.tracking, decision, now)
        self._apply_decision(decision, now, previous)
        return True

    def watchdog(self, now: float) -> None:
        previous = self.last_decision.state
        freshness_deadline: float | None = None
        if self.camera_active and self.last_observation_timestamp is None:
            started = self.camera_started_at if self.camera_started_at is not None else now
            if now - started > self.settings.max_observation_age_seconds:
                freshness_deadline = started + self.settings.max_observation_age_seconds
                decision = self.engine.update(
                    PresenceFrame(started, True, False, None, "no_inference_observation"),
                    now,
                )
            else:
                decision = self.engine.update(None, now)
        else:
            decision = self.engine.update(None, now)
            if (
                self.camera_active
                and self.last_observation_timestamp is not None
                and now - self.last_observation_timestamp > self.settings.max_observation_age_seconds
            ):
                freshness_deadline = self.last_observation_timestamp + self.settings.max_observation_age_seconds
        self._apply_decision(
            decision,
            now,
            previous,
            effective_transition_time=freshness_deadline,
        )

    def snapshot(self, now: float) -> WorkerSnapshot:
        observation_age = (
            None
            if self.last_observation_timestamp is None
            else max(0.0, now - self.last_observation_timestamp)
        )
        performance = self.metrics.snapshot(
            now,
            observation_age_seconds=observation_age,
            frames_replaced_before_inference=self.frame_buffer.replaced_count,
        )
        return WorkerSnapshot(
            timestamp_monotonic=now,
            detection=self.last_detection,
            tracking=self.last_tracking,
            presence=self.last_decision,
            session=self.session.tick(now),
            intervals=self.session.intervals,
            performance=performance,
            events=self.timeline.snapshot(),
            indicators=self.last_indicators,
            prompt_seconds_left=self._prompt_seconds_left(now),
        )

    def _apply_decision(
        self,
        decision: PresenceDecision,
        now: float,
        previous_state: PresenceState,
        event_override: str | None = None,
        effective_transition_time: float | None = None,
    ) -> None:
        snapshot_before = self.session.snapshot()
        if effective_transition_time is not None and effective_transition_time < now:
            self.session.update_presence(decision, effective_transition_time)
        self.last_decision = decision
        hold = self._credit_hold(decision, now)
        session_snapshot = self.session.update_presence(
            decision, now, hold=hold, hold_reason="" if hold is None else f"{hold.value}_confirmed"
        )
        if hold != self._hold:
            if AccountingCategory.PHONE_USE in (hold, self._hold):
                started = hold == AccountingCategory.PHONE_USE
                self._record_state_event("phone_use_started" if started else "phone_use_ended", "phone_near_student", now)
            self._hold = hold
        if event_override:
            self.timeline.record(
                event_override,
                now,
                previous_state=previous_state.value,
                new_state=decision.state.value,
                decision_reason=decision.reason,
                track_id=decision.track_id,
            )
        if previous_state != decision.state:
            if decision.state == PresenceState.PRESENT:
                event_type = "return_confirmed" if self._presence_confirmed_once else "presence_confirmed"
                self._presence_confirmed_once = True
            elif decision.state == PresenceState.RETURN_PENDING:
                event_type = "student_returned" if self._presence_confirmed_once else "return_confirmation_started"
            else:
                event_type = {
                PresenceState.PRESENCE_UNCERTAIN: "tracking_uncertainty_started",
                PresenceState.ABSENCE_PENDING: "absence_pending",
                PresenceState.ABSENT: "absence_confirmed",
                PresenceState.CAMERA_INTERRUPTED: "stale_observation_detected" if "stale" in decision.reason or "inference" in decision.reason else "camera_interrupted",
                PresenceState.WAITING: "waiting_for_student",
                }.get(decision.state, "presence_state_changed")
            self.timeline.record(
                event_type,
                now,
                previous_state=previous_state.value,
                new_state=decision.state.value,
                decision_reason=decision.reason,
                track_id=decision.track_id,
            )
        if decision.person_detected and not self._previous_person_detected:
            self.timeline.record(
                "student_detected",
                now,
                previous_state=previous_state.value,
                new_state=decision.state.value,
                decision_reason=decision.reason,
                track_id=decision.track_id,
            )
        self._previous_person_detected = decision.person_detected
        if snapshot_before.running and decision.timer_should_credit != self._previous_timer_credit:
            self.timeline.record(
                "timer_resumed" if decision.timer_should_credit else "timer_suspended",
                now,
                previous_state=previous_state.value,
                new_state=decision.state.value,
                decision_reason=decision.reason,
                track_id=decision.track_id,
            )
        self._previous_timer_credit = decision.timer_should_credit
        # Access the snapshot so accounting and goal completion happen here.
        _ = session_snapshot

    def _record_tracking_events(self, tracking: TrackingResult, decision: PresenceDecision, now: float) -> None:
        for track_id in tracking.expired_track_ids:
            self.timeline.record(
                "track_expired",
                now,
                previous_state=self.last_decision.state.value,
                new_state=self.last_decision.state.value,
                decision_reason=tracking.reason,
                track_id=track_id,
            )
        if tracking.selected_track_changed:
            self.timeline.record(
                "track_changed",
                now,
                previous_state=self.last_decision.state.value,
                new_state=decision.state.value,
                decision_reason=tracking.reason,
                track_id=decision.track_id,
            )


class CameraCaptureWorker(QThread):
    preview_frame = Signal(object, float, int)
    status_changed = Signal(str)

    MAX_READ_FAILURES = 5
    RETRY_SECONDS = 1.0
    MAX_RETRY_SECONDS = 5.0

    def __init__(
        self,
        camera_index: int,
        settings: HumanTrackingSettings,
        frame_buffer: LatestValueBuffer,
        metrics: WorkerMetrics,
        controls: ControlChannel,
    ) -> None:
        super().__init__()
        self.camera_index = camera_index
        self.settings = settings
        self.frame_buffer = frame_buffer
        self.metrics = metrics
        self.controls = controls
        self._stop = Event()

    def request_stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        """Capture until stopped, reopening the camera whenever it disappears."""
        sequence = 0
        attempt = 0
        reported_reason = ""
        try:
            while not self._stop.is_set():
                self._announce("opening_camera" if attempt == 0 else "reconnecting_camera")
                camera = CameraSource()
                opened_at: float | None = None
                try:
                    if camera.open(
                        self.camera_index,
                        self.settings.processing_width,
                        self.settings.processing_height,
                        self.settings.requested_camera_fps,
                    ):
                        opened_at = time.monotonic()
                        first_sequence = sequence
                        sequence = self._capture_until_failure(camera, sequence)
                        reason = "camera_read_failed"
                        if sequence > first_sequence:
                            attempt = 0
                            reported_reason = ""
                    else:
                        reason = "camera_open_failed"
                finally:
                    camera.close()
                if self._stop.is_set():
                    if opened_at is not None:
                        self.controls.send("camera_stopped", "capture_worker_stopped")
                    break
                if reason != reported_reason:
                    # One event per interruption, not one per retry.
                    self.controls.send("camera_interrupted", reason)
                    reported_reason = reason
                self._announce(reason)
                attempt += 1
                self._stop.wait(min(self.MAX_RETRY_SECONDS, self.RETRY_SECONDS * attempt))
        finally:
            self.frame_buffer.close()
            self._announce("capture_stopped")

    def _announce(self, status: str) -> None:
        self.metrics.set_status(status)
        self.status_changed.emit(status)

    def _capture_until_failure(self, camera: CameraSource, sequence: int) -> int:
        """Forward frames until stopped or until reads keep failing."""
        consecutive_failures = 0
        announced = False
        while not self._stop.is_set():
            ok, frame = camera.read()
            now = time.monotonic()
            if not ok or frame is None:
                self.metrics.capture_failure()
                consecutive_failures += 1
                if consecutive_failures >= self.MAX_READ_FAILURES:
                    break
                self._stop.wait(0.025)
                continue
            if not announced:
                # Announced on the first real frame: some drivers "open" a
                # camera that never delivers an image.
                self.controls.send("camera_started", None, now)
                self._announce("capturing")
                announced = True
            consecutive_failures = 0
            sequence += 1
            self.frame_buffer.put(CapturedFrame(frame, now, sequence))
            self.metrics.capture_frame(now)
            self.preview_frame.emit(frame, now, sequence)
        return sequence


class VisionInferenceWorker(QThread):
    status_changed = Signal(str)

    def __init__(
        self,
        settings: HumanTrackingSettings,
        frame_buffer: LatestValueBuffer,
        observation_buffer: LatestValueBuffer,
        runtime_config: RuntimeTrackingConfig,
        metrics: WorkerMetrics,
    ) -> None:
        super().__init__()
        self.settings = settings
        self.frame_buffer = frame_buffer
        self.observation_buffer = observation_buffer
        self.runtime_config = runtime_config
        self.metrics = metrics
        self._stop = Event()

    def request_stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        detector: MediaPipeHumanDetector | None = None
        try:
            self.metrics.set_status("initializing_models")
            self.status_changed.emit("initializing_models")
            detector = MediaPipeHumanDetector(
                self.settings.pose_model_path,
                self.settings.object_model_path,
                self.settings.face_model_path,
                min_pose_confidence=self.settings.min_pose_confidence,
                min_person_confidence=self.settings.min_person_confidence,
                min_face_confidence=self.settings.min_face_confidence,
                face_detection_enabled=self.settings.face_detection_enabled,
                face_inference_fps=self.settings.face_inference_fps,
                scene_object_detection_enabled=(
                    self.settings.scene_object_detection_enabled or self.settings.study_indicators_enabled
                ),
                scene_object_min_confidence=(
                    min(
                        self.settings.phone_min_confidence,
                        self.settings.book_min_confidence,
                        self.settings.laptop_min_confidence,
                    )
                    if self.settings.study_indicators_enabled
                    else None
                ),
            )
            if not detector.loaded:
                logger.error("Detection models could not be loaded: %s", detector.error_message)
                self.metrics.set_status("model_error")
                self.status_changed.emit("model_error")
                return
            tracker = TemporalPresenceTracker(self.settings)
            estimator = StudyIndicatorEstimator(self.settings) if self.settings.study_indicators_enabled else None
            interval = 1.0 / max(1.0, self.settings.inference_fps)
            next_due = -1e9
            last_sequence = 0
            last_timestamp = -1e9
            self.metrics.set_status("inference_ready")
            self.status_changed.emit("inference_ready")
            while not self._stop.is_set():
                captured: CapturedFrame | None = self.frame_buffer.take_latest(0.10)
                if captured is None:
                    if self.frame_buffer.closed:
                        break
                    continue
                if captured.sequence <= last_sequence or captured.timestamp_monotonic <= last_timestamp:
                    self.metrics.stale_result_rejected()
                    continue
                last_sequence = captured.sequence
                last_timestamp = captured.timestamp_monotonic
                if captured.timestamp_monotonic < next_due:
                    self.metrics.intentionally_skipped()
                    continue
                next_due = captured.timestamp_monotonic + interval
                region, enabled = self.runtime_config.snapshot()
                tracker.set_study_location(region, enabled)
                resized = cv2.resize(
                    captured.frame_bgr,
                    (self.settings.processing_width, self.settings.processing_height),
                    interpolation=cv2.INTER_AREA,
                )
                rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
                detection = detector.detect(rgb, captured.timestamp_monotonic)
                completed = time.monotonic()
                tracking = tracker.update(detection.detections, captured.timestamp_monotonic)
                indicators = (
                    estimator.update(rgb, detection.scene_objects, tracking, captured.timestamp_monotonic)
                    if estimator is not None
                    else None
                )
                packet = ObservationPacket(
                    capture_timestamp=captured.timestamp_monotonic,
                    completed_timestamp=completed,
                    sequence=captured.sequence,
                    detection=detection,
                    tracking=tracking,
                    indicators=indicators,
                )
                self.observation_buffer.put(packet)
                self.metrics.inference_result(
                    completed,
                    detection.inference_latency_ms,
                    person_ran=detection.person_inference_ran,
                    pose_ran=detection.pose_inference_ran,
                    face_ran=detection.face_inference_ran,
                )
        finally:
            if detector is not None:
                detector.close()
            self.metrics.set_status("inference_stopped")
            self.status_changed.emit("inference_stopped")


class PresenceDecisionWorker(QThread):
    snapshot_ready = Signal(object)
    status_changed = Signal(str)

    def __init__(
        self,
        settings: HumanTrackingSettings,
        observation_buffer: LatestValueBuffer,
        frame_buffer: LatestValueBuffer,
        metrics: WorkerMetrics,
        controls: ControlChannel,
        goal_seconds: float = 0.0,
        previously_credited_seconds: float = 0.0,
    ) -> None:
        super().__init__()
        self.settings = settings
        self.observation_buffer = observation_buffer
        self.frame_buffer = frame_buffer
        self.metrics = metrics
        self.controls = controls
        self.goal_seconds = max(0.0, float(goal_seconds))
        self.previously_credited_seconds = max(0.0, float(previously_credited_seconds))
        self._stop = Event()
        self._coordinator: PresenceCoordinator | None = None
        self.last_snapshot: WorkerSnapshot | None = None

    def request_stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        coordinator = PresenceCoordinator(
            self.settings,
            self.metrics,
            self.frame_buffer,
            time.monotonic(),
            self.goal_seconds,
            self.previously_credited_seconds,
        )
        self._coordinator = coordinator
        self.status_changed.emit("watchdog_running")
        while not self._stop.is_set():
            for command, payload, command_time in self.controls.drain():
                if command == "camera_started":
                    coordinator.camera_started(command_time)
                elif command in ("camera_stopped", "camera_interrupted"):
                    coordinator.camera_stopped(command_time, str(payload or command))
                elif command == "timer_start":
                    coordinator.timer_start(command_time)
                elif command == "timer_stop":
                    coordinator.timer_stop(command_time)
                elif command == "manual_pause":
                    coordinator.manual_pause(command_time)
                elif command == "manual_resume":
                    coordinator.manual_resume(command_time)
                elif command == "confirm_presence":
                    coordinator.confirm_presence(command_time)
                elif command == "reset":
                    coordinator.reset(command_time)
                elif command == "clear_events":
                    coordinator.timeline.clear()
                elif command == "export_events" and isinstance(payload, Path):
                    coordinator.timeline.export_csv(payload)
            packet: ObservationPacket | None = self.observation_buffer.take_latest(0.05)
            now = time.monotonic()
            if packet is not None:
                coordinator.accept_observation(packet, now)
            else:
                coordinator.watchdog(now)
            self.last_snapshot = coordinator.snapshot(now)
            self.snapshot_ready.emit(self.last_snapshot)
        final_now = time.monotonic()
        coordinator.watchdog(final_now)
        coordinator.timer_stop(final_now)
        self.last_snapshot = coordinator.snapshot(final_now)
        self.snapshot_ready.emit(self.last_snapshot)
        self.status_changed.emit("watchdog_stopped")

