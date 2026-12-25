"""Study screen: a simple view for the student over the shared V2 runtime."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QLabel,
    QMessageBox, QPushButton, QScrollArea, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from app.config import DetectionThresholds
from app.core.formatting import format_clock
from app.database.models import DailyTask, StudentProfile, StudySession
from app.database.repositories import ActivityEventRepository, ActivityTimelineRepository, StudySessionRepository
from app.localization import tr
from app.monitoring.session_controller import SessionState
from app.services.audio_service import AudioService
from app.ui.components.icons import icon_pixmap
from app.ui.components.widgets import (
    HeroFrame, Pill, ProgressLine, card, label, prepare_table, set_button_icon, tone_colours,
)
from app.ui.session_status import (
    TONE_GOOD, TONE_NEUTRAL, TONE_PROBLEM, TONE_WARNING, SessionMessage, describe_session,
)
from app.ui.themes.theme import ThemePalette, get_palette
from app.ui.worker_cleanup import release_worker
from app.vision.camera_device import CameraDeviceConfig
from app.vision.human_tracking.event_timeline import write_events_csv
from app.vision.human_tracking.preview_widget import DiagnosticPreview, OverlayOptions
from app.vision.human_tracking.presence_engine import PresenceState
from app.vision.human_tracking.settings import HumanTrackingSettings
from app.vision.human_tracking.study_indicators import (
    ACTIVITY_COMPUTER, ACTIVITY_READING, ACTIVITY_WRITING, HEAD_AWAY, HEAD_UNKNOWN,
)
from app.vision.human_tracking.vision_worker import (
    CameraCaptureWorker, ControlChannel, LatestValueBuffer, PresenceDecisionWorker,
    RuntimeTrackingConfig, VisionInferenceWorker, WorkerMetrics, WorkerSnapshot,
)


def build_tracking_settings(
    thresholds: DetectionThresholds,
    camera: CameraDeviceConfig,
    study_region: tuple[float, float, float, float] | None,
) -> HumanTrackingSettings:
    """Translate everything a parent can configure into runtime settings."""
    region = {} if study_region is None else {"study_location": study_region}
    return HumanTrackingSettings(
        absence_confirmation_seconds=thresholds.absence_confirmation_seconds,
        return_confirmation_seconds=thresholds.return_confirmation_seconds,
        max_observation_age_seconds=thresholds.frame_stale_seconds,
        track_expiration_seconds=max(thresholds.frame_stale_seconds, 2.0),
        inference_fps=thresholds.inference_fps,
        requested_camera_fps=max(1, int(camera.fps)),
        processing_width=max(160, min(int(camera.width), 1280)),
        processing_height=max(120, min(int(camera.height), 720)),
        mirror_preview=bool(camera.mirror_horizontal),
        location_filter_enabled=study_region is not None,
        min_pose_confidence=thresholds.body_min_confidence,
        min_person_confidence=thresholds.person_min_confidence,
        min_face_confidence=thresholds.face_min_confidence,
        follow_target_among_others=True,
        study_indicators_enabled=True,
        phone_detection_enabled=thresholds.phone_detection_enabled,
        phone_blocking_enabled=thresholds.phone_detection_enabled and thresholds.phone_blocking_enabled,
        phone_confirmation_seconds=thresholds.phone_interaction_confirmation_seconds,
        phone_min_confidence=thresholds.phone_min_confidence,
        book_min_confidence=thresholds.book_min_confidence,
        laptop_min_confidence=thresholds.laptop_min_confidence,
        stillness_prompt_enabled=thresholds.presence_prompt_enabled,
        stillness_prompt_seconds=thresholds.stillness_prompt_seconds,
        stillness_response_seconds=thresholds.stillness_response_seconds,
        **region,
    )


class StudySessionScreen(QWidget):
    """Thin GUI consumer; the shared controller alone owns credited duration."""

    session_finished = Signal()
    task_completed = Signal(object)

    RENDER_INTERVAL_SECONDS = 0.2
    RESUME_REFUSED_SECONDS = 5.0
    TONE_STYLES = {TONE_GOOD: "good", TONE_NEUTRAL: "info", TONE_WARNING: "warning", TONE_PROBLEM: "problem"}
    MESSAGE_ICONS = {
        "studying": "circle-check", "completed": "circle-check", "paused": "coffee", "phone": "smartphone",
        "away": "user-x", "not_seen": "user-x", "respond": "hand", "several_people": "users", "sit_down": "user",
        "camera_unavailable": "camera-off", "camera_lost": "camera-off",
    }
    ACTIVITY_ICONS = {
        ACTIVITY_WRITING: "pencil-line", ACTIVITY_READING: "book-open", ACTIVITY_COMPUTER: "laptop",
    }

    def __init__(self, session_repo: StudySessionRepository, event_repo: ActivityEventRepository,
                 timeline_repo: ActivityTimelineRepository, audio_service: AudioService, parent=None) -> None:
        super().__init__(parent)
        self.session_repo = session_repo
        self.event_repo = event_repo
        self.timeline_repo = timeline_repo
        self.audio_service = audio_service
        self._student: Optional[StudentProfile] = None
        self._task: Optional[DailyTask] = None
        self._session: Optional[StudySession] = None
        self._palette = get_palette("light")
        self._thresholds = DetectionThresholds()
        self._snapshot: WorkerSnapshot | None = None
        self._camera_id = ""
        self._finalizing = False
        self._frame_buffer: LatestValueBuffer | None = None
        self._observation_buffer: LatestValueBuffer | None = None
        self._controls: ControlChannel | None = None
        self._runtime_config: RuntimeTrackingConfig | None = None
        self._metrics: WorkerMetrics | None = None
        self._capture_worker: CameraCaptureWorker | None = None
        self._inference_worker: VisionInferenceWorker | None = None
        self._decision_worker: PresenceDecisionWorker | None = None
        self._region_active = False
        self._show_details = False
        self._reset_session_view_state()
        self._build_ui()
        self.retranslate()

    def _reset_session_view_state(self) -> None:
        self._last_persisted_at = -1e9
        self._last_rendered_at = -1e9
        self._persisted_event_count = 0
        self._completion_handled = False
        self._camera_status = ""
        self._models_ok = True
        self._message: SessionMessage | None = None
        self._last_cue_at = -1e9
        self._resume_refused_until = -1e9
        self._shown_interval_count = -1

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 20, 28, 24)
        root.setSpacing(14)
        header = QHBoxLayout()
        self.title_lbl = label("PageTitle")
        self.camera_indicator = Pill()
        header.addWidget(self.title_lbl, 1)
        header.addWidget(self.camera_indicator)
        root.addLayout(header)
        root.addWidget(self._build_status_card())
        body = QHBoxLayout()
        body.setSpacing(16)
        body.addWidget(self._build_preview_card(), 3)
        body.addWidget(self._build_timer_card(), 2)
        root.addLayout(body, 3)
        self._build_details(root)

    def _build_status_card(self) -> QFrame:
        self.status_card = QFrame()
        self.status_card.setObjectName("SessionStatus")
        layout = QHBoxLayout(self.status_card)
        layout.setContentsMargins(22, 14, 22, 14)
        layout.setSpacing(16)
        self.status_icon = QLabel()
        texts = QVBoxLayout()
        texts.setSpacing(2)
        self.status_lbl = label("StatusTitle", wrap=True)
        self.status_hint_lbl = label(wrap=True)
        texts.addWidget(self.status_lbl)
        texts.addWidget(self.status_hint_lbl)
        self.confirm_btn = QPushButton()
        self.confirm_btn.setObjectName("PrimaryButton")
        self.confirm_btn.setMinimumHeight(48)
        self.confirm_btn.clicked.connect(self._confirm_presence)
        self.confirm_btn.hide()
        layout.addWidget(self.status_icon)
        layout.addLayout(texts, 1)
        layout.addWidget(self.confirm_btn)
        return self.status_card

    def _build_preview_card(self) -> QFrame:
        frame, layout = card(margins=(14, 14, 14, 14), spacing=10)
        self.preview = DiagnosticPreview()
        self.preview.setMinimumSize(380, 240)
        layout.addWidget(self.preview, 1)
        signals = QHBoxLayout()
        signals.setSpacing(8)
        self._signals = {name: Pill() for name in ("presence", "head", "activity", "phone")}
        for pill in self._signals.values():
            signals.addWidget(pill)
        signals.addStretch()
        layout.addLayout(signals)
        self.overlay_cb = QCheckBox()
        self.overlay_cb.setChecked(True)
        self.overlay_cb.toggled.connect(self._set_overlays)
        self.privacy_lbl = label("MutedText", wrap=True)
        layout.addWidget(self.overlay_cb)
        layout.addWidget(self.privacy_lbl)
        return frame

    def _build_timer_card(self) -> HeroFrame:
        hero = HeroFrame()
        hero.setMinimumWidth(320)
        layout = QVBoxLayout(hero)
        layout.setContentsMargins(28, 26, 28, 26)
        layout.setSpacing(8)
        self.remaining_caption = label("HeroTitle")
        self.remaining_v = label("TimerValue")
        self.remaining_v.setText("00:00")
        self.progress_line = ProgressLine(on_hero=True)
        self.credited_lbl = label("HeroText", wrap=True)
        self.pause_btn = QPushButton()
        self.pause_btn.setObjectName("HeroButton")
        self.pause_btn.clicked.connect(self._toggle_pause)
        self.end_btn = QPushButton()
        self.end_btn.setObjectName("HeroOutlineButton")
        self.end_btn.clicked.connect(self._end_session)
        layout.addWidget(self.remaining_caption)
        layout.addWidget(self.remaining_v)
        layout.addSpacing(8)
        layout.addWidget(self.progress_line)
        layout.addWidget(self.credited_lbl)
        layout.addStretch(1)
        layout.addWidget(self.pause_btn)
        layout.addWidget(self.end_btn)
        return hero

    def _build_details(self, root: QVBoxLayout) -> None:
        """Technical view, shown only when a parent enabled it."""
        self.details = QScrollArea(); self.details.setWidgetResizable(True); self.details.hide()
        content = QWidget(); self.details.setWidget(content); layout = QHBoxLayout(content)
        summary = QWidget(); summary_layout = QVBoxLayout(summary); form = QFormLayout()
        self._detail_rows: dict[str, tuple[QLabel, QLabel]] = {}
        for key in ("presence", "reason", "indicators", "provisional", "non_credited", "interruptions"):
            caption, value = QLabel(), QLabel("—"); value.setWordWrap(True)
            self._detail_rows[key] = (caption, value); form.addRow(caption, value)
        summary_layout.addLayout(form)
        self.duration_table = QTableWidget(0, 2); prepare_table(self.duration_table, row_height=32)
        summary_layout.addWidget(self.duration_table)
        self.export_btn = QPushButton(); self.export_btn.clicked.connect(self._export_events); summary_layout.addWidget(self.export_btn)
        layout.addWidget(summary, 1)
        self.interval_table = QTableWidget(0, 6)
        prepare_table(self.interval_table, row_height=32); layout.addWidget(self.interval_table, 2)
        root.addWidget(self.details, 2)

    def retranslate(self) -> None:
        self.title_lbl.setText(tr("session.title"))
        self.overlay_cb.setText(tr("session.show_overlays"))
        self.privacy_lbl.setText(tr("session.local_privacy_v2"))
        self.remaining_caption.setText(tr("dashboard.remaining_duration"))
        self.end_btn.setText(tr("session.end_session"))
        self.confirm_btn.setText(tr("session.presence_confirm"))
        self.export_btn.setText(tr("session.export_diagnostics"))
        for key, text_key in (
            ("presence", "session.presence_state"), ("reason", "session.decision_reason"), ("indicators", "session.indicators"),
            ("provisional", "session.provisional_time"), ("non_credited", "session.non_credited_time"), ("interruptions", "session.interruptions"),
        ):
            self._detail_rows[key][0].setText(tr(text_key))
        self.duration_table.setHorizontalHeaderLabels([tr("session.accounting_category"), tr("session.duration")])
        self.interval_table.setHorizontalHeaderLabels([
            tr("parent.timeline_start"), tr("parent.timeline_end"), tr("session.duration"),
            tr("session.accounting_category"), tr("parent.timeline_activity"), tr("session.decision_reason"),
        ])
        self.preview.set_texts(camera_off=tr("session.camera_off"), location=tr("session.study_region"))
        self._shown_interval_count = -1
        self._update_camera_indicator(); self._update_pause_text(); self._show_message(); self._show_signals()

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        self._update_camera_indicator(); self._update_pause_text(); self._show_message(); self._show_signals()

    # ------------------------------------------------------------- lifecycle
    def is_session_active(self) -> bool:
        return self._session is not None and not self._finalizing

    def start_session(self, student: StudentProfile, task: DailyTask, camera: CameraDeviceConfig,
                      thresholds: DetectionThresholds, show_overlays: bool, palette: ThemePalette,
                      study_region: tuple[float, float, float, float] | None = None, show_details: bool = False) -> None:
        if self.is_session_active():
            return
        self._student, self._task, self._thresholds, self._palette = student, task, thresholds, palette
        self._snapshot = None; self._finalizing = False
        self._reset_session_view_state()
        self._show_details = show_details
        self.overlay_cb.setChecked(show_overlays); self.details.setVisible(show_details)
        self._session = self.session_repo.create_session(student.id, task.id)
        self.event_repo.log_event(self._session.id, SessionState.WAITING_FOR_PRESENCE.value, "v2_session_started")
        self._camera_id = camera.device_key
        settings = build_tracking_settings(thresholds, camera, study_region)
        self._region_active = settings.location_filter_enabled
        self.preview.set_location(settings.study_location, self._region_active); self._set_overlays(show_overlays)
        self._frame_buffer = LatestValueBuffer(); self._observation_buffer = LatestValueBuffer(); self._controls = ControlChannel()
        self._runtime_config = RuntimeTrackingConfig(settings); self._metrics = WorkerMetrics()
        self._decision_worker = PresenceDecisionWorker(
            settings, self._observation_buffer, self._frame_buffer, self._metrics, self._controls,
            goal_seconds=float(task.required_seconds), previously_credited_seconds=float(task.credited_seconds),
        )
        self._inference_worker = VisionInferenceWorker(settings, self._frame_buffer, self._observation_buffer, self._runtime_config, self._metrics)
        self._capture_worker = CameraCaptureWorker(int(camera.index), settings, self._frame_buffer, self._metrics, self._controls)
        self._capture_worker.preview_frame.connect(self._on_preview_frame); self._capture_worker.status_changed.connect(self._on_worker_status)
        self._inference_worker.status_changed.connect(self._on_worker_status)
        self._decision_worker.snapshot_ready.connect(self._on_snapshot); self.preview.set_mirrored(settings.mirror_preview)
        self._decision_worker.start(); self._inference_worker.start(); self._capture_worker.start(); self._controls.send("timer_start")
        self._show_progress(task.credited_seconds, task.required_seconds)
        self._update_camera_indicator(); self._update_pause_text(); self._show_message()

    def stop_and_save(self, reason: str = "user_ended", emit_finished: bool = True) -> None:
        if self._session is None or self._finalizing:
            return
        self._finalizing = True; final_snapshot = self._dispose_workers()
        if final_snapshot is not None:
            self._snapshot = final_snapshot; self._persist_worker_events(final_snapshot)
            self._persist(final=True, end_reason=reason)
        self.event_repo.log_event(self._session.id, SessionState.STOPPED.value, reason); self.timeline_repo.finalize_summary(self._session.id)
        self._session = None; self._finalizing = False
        self._clear_session_view()
        if emit_finished:
            self.session_finished.emit()

    def _clear_session_view(self) -> None:
        self._camera_status = ""
        self.confirm_btn.hide(); self.preview.clear_frame(); self._update_camera_indicator()

    def _dispose_workers(self) -> WorkerSnapshot | None:
        capture, inference, decision = self._capture_worker, self._inference_worker, self._decision_worker
        for worker in (capture, inference):
            if worker is not None: worker.request_stop()
        if self._frame_buffer is not None: self._frame_buffer.close()
        if capture is not None: capture.wait(2500)
        if inference is not None: inference.wait(5000)
        if self._observation_buffer is not None: self._observation_buffer.close()
        if decision is not None: decision.request_stop(); decision.wait(2500)
        final_snapshot = decision.last_snapshot if decision is not None else self._snapshot
        for worker in (capture, inference, decision):
            release_worker(worker)
        self._capture_worker = None; self._inference_worker = None; self._decision_worker = None
        self._frame_buffer = None; self._observation_buffer = None; self._controls = None; self._runtime_config = None; self._metrics = None
        return final_snapshot

    # --------------------------------------------------------------- signals
    def _on_preview_frame(self, frame, _timestamp: float, sequence: int) -> None:
        if self.is_session_active():
            self.preview.set_frame(frame, sequence)

    def _on_worker_status(self, status: str) -> None:
        if not self.is_session_active():
            return
        if status == "model_error":
            self._models_ok = False
            self._play_cue("warning")
        elif status in ("opening_camera", "reconnecting_camera", "camera_open_failed", "camera_read_failed", "capturing", "capture_stopped"):
            if status in ("camera_open_failed", "camera_read_failed"):
                self.preview.clear_frame()
                self._play_cue("warning")
            self._camera_status = status
        else:
            return
        self._update_camera_indicator(); self._show_message()

    def _on_snapshot(self, snapshot: WorkerSnapshot) -> None:
        if not self.is_session_active():
            return
        self._snapshot = snapshot; self.preview.set_snapshot(snapshot); self._persist_worker_events(snapshot)
        now = time.monotonic()
        completed = snapshot.session.state == SessionState.COMPLETED
        if completed or now - self._last_rendered_at >= self.RENDER_INTERVAL_SECONDS:
            self._render(snapshot); self._last_rendered_at = now
        if completed and not self._completion_handled:
            self._finish_completed_task()
        elif now - self._last_persisted_at >= max(1.0, self._thresholds.autosave_interval_seconds):
            self._persist(final=False); self._last_persisted_at = now

    def _finish_completed_task(self) -> None:
        self._completion_handled = True; self.audio_service.play("complete"); completed_task = self._task
        final_snapshot = self._dispose_workers()
        if final_snapshot is not None: self._snapshot = final_snapshot
        self._persist(final=True, end_reason="goal_reached", complete_task=True)
        if self._session is not None: self.timeline_repo.finalize_summary(self._session.id)
        self._session = None; self._clear_session_view()
        if completed_task is not None: self.task_completed.emit(completed_task)

    # ------------------------------------------------------------- rendering
    def _render(self, snapshot: WorkerSnapshot) -> None:
        session = snapshot.session
        self._show_progress(session.goal_credited_seconds, session.goal_seconds)
        self._show_message(); self._show_signals(); self._update_pause_text()
        if self.details.isVisibleTo(self):
            self._render_details(snapshot)

    def _show_progress(self, credited: float, goal: float) -> None:
        percent = min(100.0, 100.0 * credited / goal) if goal > 0 else 0.0
        self.progress_line.set_percent(percent)
        self.remaining_v.setText(format_clock(max(0.0, goal - credited)))
        self.credited_lbl.setText(tr("session.credited_of_goal", credited=format_clock(credited), goal=format_clock(goal)))

    def _show_message(self) -> None:
        """Explain in one sentence whether time is counted, and what to do."""
        message = describe_session(self._snapshot, camera_status=self._camera_status, models_ok=self._models_ok)
        if message.key == "paused" and time.monotonic() < self._resume_refused_until:
            message = SessionMessage("resume_refused", TONE_WARNING)
        prompt = self._snapshot.prompt_seconds_left if self._snapshot is not None else None
        hint = tr(message.hint_key, seconds=int(round(prompt or 0)))
        if message.key == "respond" and not prompt:
            hint = tr("session.msg.respond_expired_hint")
        self.status_lbl.setText(tr(message.title_key)); self.status_hint_lbl.setText(hint)
        self.confirm_btn.setVisible(message.key == "respond")
        if message == self._message and self.status_card.property("palette") == self._palette.name:
            return
        self._announce_change(self._message, message)
        self._message = message
        background, colour = tone_colours(self.TONE_STYLES[message.tone], self._palette)
        self.status_card.setProperty("palette", self._palette.name)
        self.status_card.setStyleSheet(
            f"QFrame#SessionStatus {{ background-color: {background}; border: none; border-radius: 20px; }}"
            f"QFrame#SessionStatus QLabel {{ background: transparent; color: {colour}; font-size: 14px; }}"
            f"QFrame#SessionStatus QLabel#StatusTitle {{ font-size: 21px; font-weight: 700; }}"
        )
        icon_name = self.MESSAGE_ICONS.get(message.key, "camera" if message.tone == TONE_NEUTRAL else "triangle-alert")
        self.status_icon.setPixmap(icon_pixmap(icon_name, colour, 30))

    def _show_signals(self) -> None:
        """What the camera recognises now, in the words a child knows."""
        snapshot = self._snapshot
        active = snapshot is not None and self._session is not None and self._camera_status == "capturing"
        present = active and snapshot.presence.state in (PresenceState.PRESENT, PresenceState.RETURN_PENDING)
        self._signals["presence"].setVisible(active)
        self._signals["presence"].show_status(
            tr("signals.present") if present else tr("signals.not_present"), "good" if present else "neutral",
            "user-check" if present else "user-x", self._palette,
        )
        indicators = snapshot.indicators if present else None
        for name in ("head", "activity", "phone"):
            self._signals[name].setVisible(False)
        if indicators is None:
            return
        if indicators.head_direction != HEAD_UNKNOWN:
            away = indicators.head_direction == HEAD_AWAY
            self._signals["head"].show_status(
                tr(f"signals.head_{indicators.head_direction}"), "warning" if away else "neutral", "eye", self._palette
            )
            self._signals["head"].show()
        if indicators.activity in self.ACTIVITY_ICONS:
            self._signals["activity"].show_status(
                tr(f"signals.{indicators.activity}"), "info", self.ACTIVITY_ICONS[indicators.activity], self._palette
            )
            self._signals["activity"].show()
        if indicators.phone_visible or indicators.phone_in_use:
            self._signals["phone"].show_status(tr("signals.phone"), "warning", "smartphone", self._palette)
            self._signals["phone"].show()
        # Any other signal already implies that the student is visible.
        self._signals["presence"].setVisible(all(self._signals[name].isHidden() for name in ("head", "activity", "phone")))

    def _announce_change(self, previous: SessionMessage | None, current: SessionMessage) -> None:
        if not self.is_session_active():
            return
        if current.key in ("away", "respond", "phone"):
            self._play_cue("warning")
        elif current.key == "studying" and previous is not None and previous.key in ("away", "confirming", "respond", "phone"):
            self._play_cue("resume")

    def _play_cue(self, cue: str) -> None:
        now = time.monotonic()
        if cue == "warning":
            if now - self._last_cue_at < self._thresholds.warning_cooldown_seconds:
                return
            self._last_cue_at = now
        self.audio_service.play(cue)

    def _render_details(self, snapshot: WorkerSnapshot) -> None:
        session = snapshot.session
        values = {
            "presence": tr(f"presence.{session.presence_state}"),
            "reason": session.decision_reason,
            "indicators": self._describe_indicators(snapshot),
            "provisional": format_clock(session.provisional_seconds),
            "non_credited": format_clock(session.non_credited_seconds),
            "interruptions": str(session.interruption_count),
        }
        for key, value in values.items():
            self._detail_rows[key][1].setText(value)
        categories = [("credited", session.credited_seconds), ("provisional", session.provisional_seconds)]
        categories.extend((key, value) for key, value in session.non_credited_categories.items() if value > 0)
        self.duration_table.setRowCount(len(categories))
        for row, (category, seconds) in enumerate(categories):
            self.duration_table.setItem(row, 0, QTableWidgetItem(tr(f"category.{category}")))
            self.duration_table.setItem(row, 1, QTableWidgetItem(format_clock(seconds)))
        self._render_intervals(snapshot.intervals)

    def _render_intervals(self, intervals) -> None:
        """Only the last row grows; rewrite all rows only when their number changed."""
        first = max(0, len(intervals) - 1) if len(intervals) == self._shown_interval_count else 0
        self.interval_table.setRowCount(len(intervals)); self._shown_interval_count = len(intervals)
        for row in range(first, len(intervals)):
            interval = intervals[row]
            values = (
                format_clock(interval.start_monotonic - intervals[0].start_monotonic),
                format_clock(interval.end_monotonic - intervals[0].start_monotonic),
                format_clock(interval.duration_seconds), tr(f"category.{interval.accounting_category.value}"),
                tr(f"activity.{interval.activity}") if interval.activity else "—", interval.decision_reason,
            )
            for column, value in enumerate(values): self.interval_table.setItem(row, column, QTableWidgetItem(value))

    @staticmethod
    def _describe_indicators(snapshot: WorkerSnapshot) -> str:
        indicators = snapshot.indicators
        if indicators is None:
            return "—"
        seen = [
            tr(key) for key, visible in (
                ("session.signal_phone", indicators.phone_visible), ("session.signal_book", indicators.book_visible),
                ("session.signal_laptop", indicators.laptop_visible),
            ) if visible
        ]
        return tr(
            "session.indicator_summary", activity=tr(f"activity.{indicators.activity}"),
            objects=", ".join(seen) or tr("common.none"), head=tr(f"head.{indicators.head_direction}"), hands=tr(f"hands.{indicators.hands}"),
        )

    # ----------------------------------------------------------- persistence
    def _persist_worker_events(self, snapshot: WorkerSnapshot) -> None:
        if self._session is None: return
        for event in snapshot.events[self._persisted_event_count:]:
            # Reports look prompt outcomes up by state.
            state = event.event_type.upper() if event.event_type.startswith("presence_prompt") else event.new_state or event.event_type
            self.event_repo.log_event(self._session.id, state, f"{event.event_type}:{event.decision_reason}")
        self._persisted_event_count = len(snapshot.events)

    def _persist(self, *, final: bool, end_reason: str = "", complete_task: bool = False) -> None:
        if self._session is None or self._task is None or self._snapshot is None: return
        snap = self._snapshot.session
        # Report rows are kept current during the session, so that a report
        # still exists after a power failure.
        self.timeline_repo.replace_session_ledger(
            self._session.id, self._snapshot.intervals, sync_activity_segments=True,
            source_camera_ids=[self._camera_id] if self._camera_id else [],
        )
        manual_pause = snap.non_credited_categories.get("manual_pause", 0.0)
        unresolved = snap.non_credited_categories.get("unresolved_tracking_uncertainty", 0.0)
        self.session_repo.save_progress(
            self._session.id, self._task.id, int(snap.credited_seconds), int(snap.elapsed_seconds), int(manual_pause),
            int(self._task.credited_seconds + snap.credited_seconds), int(self._task.total_session_seconds + snap.elapsed_seconds),
            int(self._task.break_seconds + manual_pause), complete_task=complete_task or snap.state == SessionState.COMPLETED,
            end_session=final, end_reason=end_reason, session_unverified=int(snap.provisional_seconds + unresolved),
            session_paused=int(snap.non_credited_seconds),
        )

    # --------------------------------------------------------------- actions
    def _confirm_presence(self) -> None:
        if self._controls is not None:
            self._controls.send("confirm_presence"); self.confirm_btn.hide()

    def _toggle_pause(self) -> None:
        if self._controls is None or self._snapshot is None: return
        if self._snapshot.session.state != SessionState.MANUAL_PAUSE:
            self._controls.send("manual_pause"); return
        if not self._snapshot.presence.timer_should_credit:
            # The controller only resumes for a student it can see.
            self._resume_refused_until = time.monotonic() + self.RESUME_REFUSED_SECONDS
            self._show_message(); return
        self._controls.send("manual_resume")

    def _update_pause_text(self) -> None:
        manual = bool(self._snapshot and self._snapshot.session.state == SessionState.MANUAL_PAUSE)
        self.pause_btn.setText(tr("session.resume_study") if manual else tr("session.pause_break"))
        set_button_icon(self.pause_btn, "play" if manual else "pause", "#330313")
        set_button_icon(self.end_btn, "square", self._palette.hero_text, 16)

    def _end_session(self) -> None:
        if self._session is None: return
        answer = QMessageBox.question(self, tr("session.end_session"), tr("session.confirm_end"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes: self.stop_and_save()

    def _set_overlays(self, enabled: bool) -> None:
        # Without an active region the rectangle would suggest a rule that does not apply.
        self.preview.set_overlay_options(OverlayOptions(
            boxes=enabled, track_labels=enabled and self._show_details, source_and_confidence=enabled and self._show_details,
            body_landmarks=enabled, face_landmarks=enabled, study_location=enabled and self._region_active,
        ))

    def _update_camera_indicator(self) -> None:
        if self._session is None or self._camera_status in ("", "capture_stopped"):
            state = ("session.camera_off", "neutral", "camera-off")
        elif self._camera_status == "capturing":
            state = ("session.camera_on", "problem", "camera")
        elif self._camera_status == "opening_camera":
            state = ("session.camera_opening", "warning", "camera")
        else:
            state = ("session.camera_reconnecting", "warning", "camera-off")
        self.camera_indicator.show_status(tr(state[0]), state[1], state[2], self._palette)

    def _export_events(self) -> None:
        if self._snapshot is None: return
        filename, _ = QFileDialog.getSaveFileName(self, tr("session.export_diagnostics"), "study_session_events.csv", "CSV (*.csv)")
        if filename: write_events_csv(self._snapshot.events, Path(filename))
