"""Thin standalone diagnostic UI over the shared V2 monitoring engine."""

from __future__ import annotations

from dataclasses import replace
import csv
from pathlib import Path
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .preview_widget import DiagnosticPreview, OverlayOptions
from .event_timeline import write_events_csv
from .settings import HumanTrackingSettings
from .vision_worker import (
    CameraCaptureWorker,
    ControlChannel,
    LatestValueBuffer,
    PresenceDecisionWorker,
    RuntimeTrackingConfig,
    VisionInferenceWorker,
    WorkerMetrics,
    WorkerSnapshot,
)


def _seconds(value: float) -> str:
    minutes, seconds = divmod(max(0, int(value)), 60)
    return f"{minutes:02d}:{seconds:02d}"


class HumanTrackingWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Study Monitor — Human Presence Prototype 1.1")
        self.resize(1380, 860)
        self.settings = HumanTrackingSettings()
        self._frame_buffer: LatestValueBuffer | None = None
        self._observation_buffer: LatestValueBuffer | None = None
        self._controls: ControlChannel | None = None
        self._runtime_config: RuntimeTrackingConfig | None = None
        self._metrics: WorkerMetrics | None = None
        self._capture_worker: CameraCaptureWorker | None = None
        self._inference_worker: VisionInferenceWorker | None = None
        self._decision_worker: PresenceDecisionWorker | None = None
        self._last_snapshot: WorkerSnapshot | None = None
        self._last_event_count = -1
        self._build_ui()

    def _build_ui(self) -> None:
        root = QSplitter(Qt.Orientation.Horizontal)
        self.setCentralWidget(root)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        self.preview = DiagnosticPreview()
        self.preview.set_location(self.settings.study_location, self.settings.location_filter_enabled)
        self.preview.location_changed.connect(self._location_changed)
        left_layout.addWidget(self.preview, 1)
        self.primary_state = QLabel("WAITING — camera off")
        self.primary_state.setStyleSheet("font-size:18px;font-weight:700;padding:8px")
        left_layout.addWidget(self.primary_state)
        root.addWidget(left)

        right_split = QSplitter(Qt.Orientation.Vertical)
        right_split.addWidget(self._build_control_and_diagnostics())
        right_split.addWidget(self._build_timeline())
        right_split.setSizes([520, 300])
        root.addWidget(right_split)
        root.setSizes([830, 550])

    def _build_control_and_diagnostics(self) -> QWidget:
        content = QWidget()
        layout = QVBoxLayout(content)

        controls = QGroupBox("Camera, timer, and worker controls")
        control_layout = QVBoxLayout(controls)
        camera_row = QHBoxLayout()
        self.camera_selector = QComboBox()
        for index in self.settings.camera_indices:
            self.camera_selector.addItem(f"Camera index {index}", index)
        camera_row.addWidget(self.camera_selector)
        self.goal_hours = QSpinBox()
        self.goal_hours.setRange(0, 23)
        self.goal_hours.setSuffix(" h")
        self.goal_minutes = QSpinBox()
        self.goal_minutes.setRange(0, 59)
        self.goal_minutes.setValue(30)
        self.goal_minutes.setSuffix(" min")
        camera_row.addWidget(self.goal_hours)
        camera_row.addWidget(self.goal_minutes)
        for text, callback in (
            ("Start Camera", self._start_camera),
            ("Stop Camera", self._stop_camera),
            ("Start Session", self._start_timer),
            ("Pause", self._pause_session),
            ("Resume", self._resume_session),
            ("Stop Session", self._stop_timer),
            ("Reset", self._reset),
        ):
            button = QPushButton(text)
            button.clicked.connect(callback)
            camera_row.addWidget(button)
        control_layout.addLayout(camera_row)
        self.camera_status = QLabel("CAMERA OFF | workers stopped")
        self.camera_status.setStyleSheet("font-weight:700;color:#b33")
        control_layout.addWidget(self.camera_status)

        option_row = QHBoxLayout()
        self.face_enabled = QCheckBox("Optional face landmarks")
        self.face_enabled.setChecked(self.settings.face_detection_enabled)
        self.face_enabled.setToolTip("Applied when the camera workers start; stop and restart to change it.")
        self.mirror_preview = QCheckBox("Mirror preview")
        self.mirror_preview.setChecked(self.settings.mirror_preview)
        self.mirror_preview.toggled.connect(self.preview.set_mirrored)
        self.location_filter = QCheckBox("Enable student-location filtering")
        self.location_filter.setChecked(self.settings.location_filter_enabled)
        self.location_filter.toggled.connect(self._location_filter_toggled)
        self.edit_location = QCheckBox("Edit location")
        self.edit_location.toggled.connect(self.preview.set_location_edit_enabled)
        reset_location = QPushButton("Reset location")
        reset_location.clicked.connect(self._reset_location)
        for widget in (self.face_enabled, self.mirror_preview, self.location_filter, self.edit_location, reset_location):
            option_row.addWidget(widget)
        control_layout.addLayout(option_row)
        layout.addWidget(controls)

        overlays = QGroupBox("Overlay visibility")
        overlay_row = QHBoxLayout(overlays)
        self.overlay_checks: dict[str, QCheckBox] = {}
        for key, label in (
            ("boxes", "Boxes"),
            ("track_labels", "Track IDs"),
            ("source_and_confidence", "Source/confidence"),
            ("body_landmarks", "Body landmarks"),
            ("face_landmarks", "Face landmarks"),
            ("study_location", "Student location"),
        ):
            check = QCheckBox(label)
            check.setChecked(True)
            check.toggled.connect(self._overlay_options_changed)
            self.overlay_checks[key] = check
            overlay_row.addWidget(check)
        layout.addWidget(overlays)

        diagnostics_container = QWidget()
        diagnostic_layout = QHBoxLayout(diagnostics_container)
        detection = QGroupBox("Human detection")
        detection_form = QFormLayout(detection)
        presence = QGroupBox("Presence, tracking, and timer")
        presence_form = QFormLayout(presence)
        performance = QGroupBox("Performance")
        performance_form = QFormLayout(performance)
        self.values: dict[str, QLabel] = {}
        detection_keys = (
            "Person detected",
            "Person detector status",
            "Pose detected",
            "Pose status",
            "Face detection",
            "Face evidence source",
            "Face observation age",
            "Head orientation",
            "Detection confidence",
        )
        presence_keys = (
            "Presence state",
            "Observation age",
            "Temporary track ID",
            "Tracking continuity",
            "Missing duration",
            "Absence progress",
            "Return progress",
            "Exact timer reason",
            "Session lifecycle",
            "Goal",
            "Remaining",
            "Progress",
            "Interruptions",
            "Elapsed",
            "Credited",
            "Provisional",
            "Non-credited",
        )
        performance_keys = (
            "Capture FPS",
            "Preview FPS",
            "Person detection FPS",
            "Pose inference FPS",
            "Face inference FPS",
            "Average latency",
            "Recent peak latency",
            "Intentionally skipped",
            "Capture failures",
            "Frames replaced",
            "Stale results rejected",
            "Processing resolution",
            "Detector backend",
            "Worker status",
        )
        for keys, form in (
            (detection_keys, detection_form),
            (presence_keys, presence_form),
            (performance_keys, performance_form),
        ):
            for key in keys:
                value = QLabel("—")
                value.setWordWrap(True)
                self.values[key] = value
                form.addRow(key, value)
        diagnostic_layout.addWidget(detection)
        diagnostic_layout.addWidget(presence)
        diagnostic_layout.addWidget(performance)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(diagnostics_container)
        layout.addWidget(scroll, 1)
        return content

    def _build_timeline(self) -> QWidget:
        group = QGroupBox("Presence event timeline — derived states only")
        layout = QVBoxLayout(group)
        self.timeline_table = QTableWidget(0, 7)
        self.timeline_table.setHorizontalHeaderLabels(
            ("Relative", "Wall clock", "Event", "Previous", "New", "Reason", "Track")
        )
        self.timeline_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.timeline_table.setAlternatingRowColors(True)
        self.timeline_table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.timeline_table)
        self.duration_progress = QProgressBar()
        self.duration_progress.setRange(0, 1000)
        self.duration_progress.setFormat("Confirmed presence-based credit: %p%")
        layout.addWidget(self.duration_progress)
        self.interval_table = QTableWidget(0, 7)
        self.interval_table.setHorizontalHeaderLabels(
            ("Start", "End", "Duration", "Category", "Presence", "Reason", "Track")
        )
        self.interval_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.interval_table.setAlternatingRowColors(True)
        self.interval_table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.interval_table)
        row = QHBoxLayout()
        clear = QPushButton("Clear Events")
        clear.clicked.connect(self._clear_events)
        export = QPushButton("Export Events CSV…")
        export.clicked.connect(self._export_events)
        export_session = QPushButton("Export Session Ledger CSV…")
        export_session.clicked.connect(self._export_session)
        row.addWidget(clear)
        row.addWidget(export)
        row.addWidget(export_session)
        row.addStretch(1)
        layout.addLayout(row)
        return group

    def _start_camera(self) -> None:
        if self._capture_worker is not None and self._capture_worker.isRunning():
            self.camera_status.setText("Camera already running")
            return
        self._dispose_workers()
        self.preview.clear_frame()
        active_settings = replace(
            self.settings,
            face_detection_enabled=self.face_enabled.isChecked(),
            mirror_preview=self.mirror_preview.isChecked(),
            location_filter_enabled=self.location_filter.isChecked(),
        )
        self._frame_buffer = LatestValueBuffer()
        self._observation_buffer = LatestValueBuffer()
        self._controls = ControlChannel()
        self._runtime_config = RuntimeTrackingConfig(active_settings)
        self._runtime_config.set_location(self.preview.location, self.location_filter.isChecked())
        self._metrics = WorkerMetrics()
        self._decision_worker = PresenceDecisionWorker(
            active_settings,
            self._observation_buffer,
            self._frame_buffer,
            self._metrics,
            self._controls,
            goal_seconds=float(self.goal_hours.value() * 3600 + self.goal_minutes.value() * 60),
        )
        self._inference_worker = VisionInferenceWorker(
            active_settings,
            self._frame_buffer,
            self._observation_buffer,
            self._runtime_config,
            self._metrics,
        )
        self._capture_worker = CameraCaptureWorker(
            int(self.camera_selector.currentData()),
            active_settings,
            self._frame_buffer,
            self._metrics,
            self._controls,
        )
        self._capture_worker.preview_frame.connect(self._on_preview_frame)
        self._capture_worker.status_changed.connect(self._on_worker_status)
        self._inference_worker.status_changed.connect(self._on_worker_status)
        self._decision_worker.status_changed.connect(self._on_worker_status)
        self._decision_worker.snapshot_ready.connect(self._on_snapshot)
        self.preview.set_mirrored(active_settings.mirror_preview)
        self._decision_worker.start()
        self._inference_worker.start()
        self._capture_worker.start()
        self.face_enabled.setEnabled(False)
        self.goal_hours.setEnabled(False)
        self.goal_minutes.setEnabled(False)
        self.camera_status.setText("STARTING CAMERA AND WORKERS…")
        self.camera_status.setStyleSheet("font-weight:700;color:#b26a00")

    def _stop_camera(self) -> None:
        if self._controls is not None:
            self._controls.send("camera_stopped", "camera_stopped_by_user")
        self._dispose_workers()
        self.preview.clear_frame()
        self.face_enabled.setEnabled(True)
        self.goal_hours.setEnabled(True)
        self.goal_minutes.setEnabled(True)
        self.camera_status.setText("CAMERA OFF | workers stopped")
        self.camera_status.setStyleSheet("font-weight:700;color:#b33")
        self.primary_state.setText("CAMERA_INTERRUPTED — camera stopped")

    def _dispose_workers(self) -> None:
        capture, inference, decision = self._capture_worker, self._inference_worker, self._decision_worker
        if capture is not None:
            capture.request_stop()
        if inference is not None:
            inference.request_stop()
        if self._frame_buffer is not None:
            self._frame_buffer.close()
        if capture is not None:
            capture.wait(2500)
        if inference is not None:
            inference.wait(5000)
        if self._observation_buffer is not None:
            self._observation_buffer.close()
        if decision is not None:
            decision.request_stop()
            decision.wait(2500)
        for worker in (capture, inference, decision):
            if worker is not None:
                worker.deleteLater()
        self._capture_worker = None
        self._inference_worker = None
        self._decision_worker = None
        self._frame_buffer = None
        self._observation_buffer = None
        self._controls = None
        self._runtime_config = None
        self._metrics = None

    def _start_timer(self) -> None:
        if self._controls is not None:
            self._controls.send("timer_start")
        else:
            self.camera_status.setText("Start the camera before starting the timer")

    def _stop_timer(self) -> None:
        if self._controls is not None:
            self._controls.send("timer_stop")

    def _pause_session(self) -> None:
        if self._controls is not None:
            self._controls.send("manual_pause")

    def _resume_session(self) -> None:
        if self._controls is not None:
            self._controls.send("manual_resume")

    def _reset(self) -> None:
        if self._last_snapshot is not None and self._last_snapshot.session.elapsed_seconds > 0:
            choice = QMessageBox.question(
                self,
                "Reset session",
                "This session contains accounting data. Reset it?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if choice != QMessageBox.StandardButton.Yes:
                return
        if self._controls is not None:
            self._controls.send("reset")
        self._last_snapshot = None

    def _on_preview_frame(self, frame, timestamp: float, sequence: int) -> None:
        self.preview.set_frame(frame, sequence)

    def _on_snapshot(self, snapshot: WorkerSnapshot) -> None:
        self._last_snapshot = snapshot
        self.preview.set_snapshot(snapshot)
        self._update_diagnostics(snapshot)
        if len(snapshot.events) != self._last_event_count:
            self._last_event_count = len(snapshot.events)
            self._update_timeline(snapshot)

    def _on_worker_status(self, status: str) -> None:
        if status == "capturing":
            self.camera_status.setText("CAMERA ACTIVE | capture, inference, and watchdog separated")
            self.camera_status.setStyleSheet("font-weight:700;color:#198754")
        elif "error" in status.lower() or "unable" in status.lower():
            self.camera_status.setText(status)
            self.camera_status.setStyleSheet("font-weight:700;color:#b33")
        elif status == "capture_stopped":
            self.face_enabled.setEnabled(True)

    def _update_diagnostics(self, snapshot: WorkerSnapshot) -> None:
        presence = snapshot.presence
        detection = snapshot.detection
        tracking = snapshot.tracking
        selected = tracking.selected_track if tracking else None
        performance = snapshot.performance
        face_age = (
            None
            if detection is None or detection.face_observation_timestamp is None
            else max(0.0, snapshot.timestamp_monotonic - detection.face_observation_timestamp)
        )
        head = "unavailable"
        if selected and selected.head_yaw_deg is not None:
            head = f"yaw {selected.head_yaw_deg:.1f}°, pitch {selected.head_pitch_deg:.1f}°, roll {selected.head_roll_deg:.1f}°"
        resolution = detection.processing_resolution if detection else (self.settings.processing_width, self.settings.processing_height)
        values = {
            "Person detected": "yes" if presence.person_detected else "no",
            "Person detector status": detection.person_status if detection else "waiting",
            "Pose detected": "yes" if detection and detection.pose_detected else "no",
            "Pose status": detection.pose_status if detection else "waiting",
            "Face detection": detection.face_status if detection else ("disabled" if not self.face_enabled.isChecked() else "waiting"),
            "Face evidence source": selected.face_source if selected else "none",
            "Face observation age": "—" if face_age is None else f"{face_age:.2f} s",
            "Head orientation": head,
            "Detection confidence": "—" if selected is None else f"{selected.evidence_quality:.0%}",
            "Presence state": presence.state.value,
            "Observation age": "—" if presence.observation_age_seconds is None else f"{presence.observation_age_seconds:.2f} s",
            "Temporary track ID": "—" if presence.track_id is None else str(presence.track_id),
            "Tracking continuity": f"{presence.tracking_continuity:.0%}",
            "Missing duration": f"{presence.track_missing_seconds:.2f} s",
            "Absence progress": f"{presence.absence_confirmation_progress:.0%}",
            "Return progress": f"{presence.return_confirmation_progress:.0%}",
            "Exact timer reason": snapshot.session.decision_reason,
            "Session lifecycle": snapshot.session.state.value,
            "Goal": _seconds(snapshot.session.goal_seconds),
            "Remaining": _seconds(snapshot.session.remaining_seconds),
            "Progress": f"{snapshot.session.progress_percent:.1f}%",
            "Interruptions": str(snapshot.session.interruption_count),
            "Elapsed": _seconds(snapshot.session.elapsed_seconds),
            "Credited": _seconds(snapshot.session.credited_seconds),
            "Provisional": _seconds(snapshot.session.provisional_seconds),
            "Non-credited": _seconds(snapshot.session.non_credited_seconds),
            "Capture FPS": f"{performance.camera_capture_fps:.1f}",
            "Preview FPS": f"{self.preview.preview_fps(snapshot.timestamp_monotonic):.1f}",
            "Person detection FPS": f"{performance.person_detection_fps:.1f}",
            "Pose inference FPS": f"{performance.pose_inference_fps:.1f}",
            "Face inference FPS": f"{performance.face_inference_fps:.1f}",
            "Average latency": f"{performance.average_inference_latency_ms:.1f} ms",
            "Recent peak latency": f"{performance.recent_peak_inference_latency_ms:.1f} ms",
            "Intentionally skipped": str(performance.intentionally_skipped_frames),
            "Capture failures": str(performance.capture_failures),
            "Frames replaced": str(performance.frames_replaced_before_inference),
            "Stale results rejected": str(performance.stale_results_rejected),
            "Processing resolution": f"{resolution[0]} × {resolution[1]}",
            "Detector backend": detection.backend_name if detection else self.settings.detector_backend,
            "Worker status": performance.worker_status,
        }
        for key, value in values.items():
            self.values[key].setText(value)
        self.primary_state.setText(
            f"{snapshot.session.state.value} / {presence.state.value} | presence-based credit {_seconds(snapshot.session.credited_seconds)} | {snapshot.session.decision_reason}"
        )
        self.duration_progress.setValue(int(round(snapshot.session.progress_percent * 10)))
        self._update_interval_table(snapshot)

    def _update_timeline(self, snapshot: WorkerSnapshot) -> None:
        events = snapshot.events
        self.timeline_table.setRowCount(len(events))
        for row, event in enumerate(events):
            values = (
                f"{event.relative_seconds:.2f}s",
                event.wall_clock_iso,
                event.event_type,
                event.previous_state,
                event.new_state,
                event.decision_reason,
                "" if event.track_id is None else str(event.track_id),
            )
            for column, value in enumerate(values):
                self.timeline_table.setItem(row, column, QTableWidgetItem(value))
        if events:
            self.timeline_table.scrollToBottom()

    def _update_interval_table(self, snapshot: WorkerSnapshot) -> None:
        rows = snapshot.intervals
        self.interval_table.setRowCount(len(rows))
        for row, interval in enumerate(rows):
            values = (
                interval.start_timestamp,
                interval.end_timestamp,
                f"{interval.duration_seconds:.3f}s",
                interval.accounting_category.value,
                interval.presence_state,
                interval.decision_reason,
                "" if interval.temporary_track_id is None else str(interval.temporary_track_id),
            )
            for column, value in enumerate(values):
                self.interval_table.setItem(row, column, QTableWidgetItem(value))

    def _overlay_options_changed(self) -> None:
        self.preview.set_overlay_options(
            OverlayOptions(**{key: check.isChecked() for key, check in self.overlay_checks.items()})
        )

    def _location_changed(self, region) -> None:
        self.preview.set_location(region, self.location_filter.isChecked())
        if self._runtime_config is not None:
            self._runtime_config.set_location(region, self.location_filter.isChecked())

    def _location_filter_toggled(self, enabled: bool) -> None:
        region = self.preview.location
        self.preview.set_location(region, enabled)
        if self._runtime_config is not None:
            self._runtime_config.set_location(region, enabled)

    def _reset_location(self) -> None:
        region = (0.10, 0.05, 0.90, 0.98)
        self.preview.set_location(region, self.location_filter.isChecked())
        if self._runtime_config is not None:
            self._runtime_config.set_location(region, self.location_filter.isChecked())

    def _clear_events(self) -> None:
        if self._controls is not None:
            self._controls.send("clear_events")
        elif self._last_snapshot is not None:
            self._last_snapshot = replace(self._last_snapshot, events=())
            self._last_event_count = 0
            self.timeline_table.setRowCount(0)

    def _export_events(self) -> None:
        if self._controls is None and self._last_snapshot is None:
            return
        filename, _ = QFileDialog.getSaveFileName(
            self,
            "Export non-identifying presence events",
            "human_presence_events.csv",
            "CSV files (*.csv)",
        )
        if filename:
            path = Path(filename)
            if self._controls is not None:
                self._controls.send("export_events", path)
            elif self._last_snapshot is not None:
                write_events_csv(self._last_snapshot.events, path)

    def _export_session(self) -> None:
        if self._last_snapshot is None:
            return
        filename, _ = QFileDialog.getSaveFileName(
            self,
            "Export derived session ledger",
            "study_session_ledger.csv",
            "CSV files (*.csv)",
        )
        if not filename:
            return
        with Path(filename).open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            writer.writerow(
                (
                    "start_timestamp",
                    "end_timestamp",
                    "duration_seconds",
                    "accounting_category",
                    "presence_state",
                    "decision_reason",
                    "temporary_track_id",
                )
            )
            for interval in self._last_snapshot.intervals:
                writer.writerow(
                    (
                        interval.start_timestamp,
                        interval.end_timestamp,
                        f"{interval.duration_seconds:.6f}",
                        interval.accounting_category.value,
                        interval.presence_state,
                        interval.decision_reason,
                        "" if interval.temporary_track_id is None else interval.temporary_track_id,
                    )
                )

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._dispose_workers()
        event.accept()


def main() -> int:
    app = QApplication(sys.argv)
    window = HumanTrackingWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

