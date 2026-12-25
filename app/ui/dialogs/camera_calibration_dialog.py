"""Dedicated, user-initiated advanced camera calibration workflow."""

from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout,
    QLabel, QPushButton, QScrollArea, QSplitter, QVBoxLayout, QWidget,
)

from app.localization import tr
from app.ui.worker_cleanup import release_worker
from app.vision.calibration.preview import CalibrationPreview
from app.vision.calibration.profile import CalibrationProfile, default_profile
from app.vision.calibration.quality import CameraQualityAssessment, CameraQualityAssessor
from app.vision.calibration.scene_analyzer import SceneAnalysis, SceneAnalyzer
from app.vision.camera_manager import canonical_camera_key
from app.vision.human_tracking.preview_widget import OverlayOptions
from app.vision.human_tracking.settings import HumanTrackingSettings
from app.vision.human_tracking.vision_worker import (
    CameraCaptureWorker, ControlChannel, LatestValueBuffer, PresenceDecisionWorker,
    RuntimeTrackingConfig, VisionInferenceWorker, WorkerMetrics, WorkerSnapshot,
)


# Below these scores the matching advice is shown; see CameraQualityAssessor.
ADVICE_LIMITS = {
    "face_coverage": 50, "body_framing_evidence": 50, "workspace_visual_evidence": 40, "image_quality": 45,
}


def describe_worker_status(status: str) -> str:
    """Translate the worker states a parent can act on; others stay hidden."""
    keys = {
        "model_error": "session.msg.models_missing_hint", "camera_open_failed": "session.msg.camera_unavailable_hint",
        "camera_read_failed": "session.msg.camera_lost_hint", "capturing": "calibration.running",
    }
    return tr(keys[status]) if status in keys else ""


def framing_advice(quality: CameraQualityAssessment) -> list[str]:
    """Say what to improve for every dimension that is missing or too low."""
    return [
        tr(f"calibration.advice_{name}") for name, limit in ADVICE_LIMITS.items()
        if quality.dimension_scores.get(name) is None or quality.dimension_scores[name] < limit
    ]


class CameraCalibrationDialog(QDialog):
    """Calibration stays independent of session timing and starts only on click."""

    def __init__(self, camera_index: int, polygon: list[tuple[float, float]] | None = None, parent=None, profile: object = None, mirror_preview: bool = False) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("calibration.window_title"))
        self.resize(1380, 860)
        self.camera_index = int(camera_index)
        self.profile = CalibrationProfile.from_dict(profile) if profile else default_profile(canonical_camera_key(camera_index), camera_index)
        if polygon and len(polygon) >= 3:
            self.profile = replace(self.profile, workspace_polygon=tuple(polygon))
        self.saved_polygon: list[tuple[float, float]] = []
        self.saved_profile: dict[str, object] | None = None
        self._scene_analyzer, self._quality_assessor = SceneAnalyzer(), CameraQualityAssessor()
        self._scene: SceneAnalysis | None = None
        self._quality: CameraQualityAssessment | None = None
        self._last_frame = None
        self._last_frame_timestamp: float | None = None
        self._mirror_preview = bool(mirror_preview)
        self._loading_zone = False
        self._workers = (None, None, None)
        self._frame_buffer = self._observation_buffer = self._controls = self._runtime_config = self._metrics = None
        self._build_ui()
        # Detection and saved zones always use unmirrored normalized image
        # coordinates. PreviewTransform mirrors both drawing and pointer input.
        self.preview.set_mirrored(self._mirror_preview)
        self.preview.set_texts(camera_off=tr("session.camera_off"), location=tr("calibration.student_region")); self.preview.set_workspace_text(tr("calibration.overlay_workspace"))
        self.preview.set_profile(self.profile)
        self.preview.location_changed.connect(self._student_region_changed)
        self.preview.workspace_changed.connect(self._workspace_changed)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        note = QLabel(tr("calibration.note"))
        note.setWordWrap(True); root.addWidget(note)
        splitter = QSplitter(Qt.Orientation.Horizontal); root.addWidget(splitter, 1)
        left = QWidget(); left_layout = QVBoxLayout(left)
        self.preview = CalibrationPreview(); left_layout.addWidget(self.preview, 1)
        controls = QHBoxLayout(); self.resolution = QComboBox(); self.resolution.setAccessibleName(tr("detection.resolution"))
        for width, height in ((640, 480), (1280, 720), (1920, 1080)):
            self.resolution.addItem(f"{width}x{height}", (width, height))
        saved_size = self.resolution.findText("{}x{}".format(*self.profile.resolution)); self.resolution.setCurrentIndex(saved_size if saved_size >= 0 else 1)
        self.start_btn = QPushButton(tr("calibration.start")); self.stop_btn = QPushButton(tr("calibration.stop")); self.stop_btn.setEnabled(False)
        self.run_btn = QPushButton(tr("calibration.assess")); self.run_btn.setEnabled(False)
        self.start_btn.clicked.connect(self._start_preview); self.stop_btn.clicked.connect(self._stop_preview); self.run_btn.clicked.connect(self._run_assessment)
        controls.addWidget(QLabel(tr("camera.numbered", number=self.camera_index))); controls.addWidget(self.resolution)
        controls.addWidget(self.start_btn); controls.addWidget(self.stop_btn); controls.addWidget(self.run_btn); left_layout.addLayout(controls)
        self.status = QLabel(tr("calibration.preview_off"))
        self.status.setWordWrap(True); left_layout.addWidget(self.status); splitter.addWidget(left)

        right_scroll = QScrollArea(); right_scroll.setWidgetResizable(True); right = QWidget(); right_scroll.setWidget(right); panel = QVBoxLayout(right)
        edit_group = QGroupBox(tr("calibration.regions")); edit_layout = QVBoxLayout(edit_group)
        self.edit_student = QCheckBox(tr("calibration.edit_student")); self.edit_workspace = QCheckBox(tr("calibration.edit_workspace"))
        self.edit_student.toggled.connect(self._student_edit_toggled); self.edit_workspace.toggled.connect(self._workspace_edit_toggled)
        reset = QPushButton(tr("calibration.reset_regions")); reset.clicked.connect(self._reset_regions)
        region_note = QLabel(tr("calibration.region_note")); region_note.setWordWrap(True); region_note.setObjectName("MutedText")
        edit_layout.addWidget(region_note); edit_layout.addWidget(self.edit_student); edit_layout.addWidget(self.edit_workspace); edit_layout.addWidget(reset)
        zone_form = QFormLayout(); self.zone_combo = QComboBox()
        for name in ("face", "body", "work", "device"): self.zone_combo.addItem(tr(f"calibration.zone_{name}"), name)
        self.zone_combo.currentIndexChanged.connect(self._load_selected_zone)
        self.zone_values: list[QDoubleSpinBox] = []
        zone_row = QGridLayout()
        for position, label in enumerate(("x1", "y1", "x2", "y2")):
            spin = QDoubleSpinBox(); spin.setRange(0.0, 1.0); spin.setDecimals(3); spin.setSingleStep(0.01); spin.setPrefix(label + " "); spin.setAccessibleName(f"{tr('calibration.zone_bounds')}: {label}"); spin.valueChanged.connect(self._zone_changed)
            self.zone_values.append(spin); zone_row.addWidget(spin, position // 2, position % 2)
        zone_form.addRow(tr("calibration.edit_zone"), self.zone_combo); zone_form.addRow(tr("calibration.zone_bounds"), zone_row)
        panel.addWidget(edit_group)
        # Zone numbers, overlay switches and raw measurements only help a developer.
        self.technical = QWidget(); technical_layout = QVBoxLayout(self.technical); technical_layout.setContentsMargins(0, 0, 0, 0); technical_layout.addLayout(zone_form)
        overlay_group = QGroupBox(tr("calibration.overlays")); overlay_layout = QVBoxLayout(overlay_group); self.overlays: dict[str, QCheckBox] = {}
        for key in ("person", "pose", "face", "hands", "workspace", "objects", "zones"):
            check = QCheckBox(tr(f"calibration.overlay_{key}")); check.setChecked(key in ("person", "workspace")); check.toggled.connect(self._overlay_changed); self.overlays[key] = check; overlay_layout.addWidget(check)
        technical_layout.addWidget(overlay_group)
        diagnostics = QGroupBox(tr("calibration.diagnostics")); form = QFormLayout(diagnostics); self.values: dict[str, QLabel] = {}
        for key in ("Connection", "Capture FPS", "Processing latency", "Face", "Head orientation", "Body landmarks", "Body movement", "Wrists / hands / fingers", "Hand movement", "Workspace", "Study materials", "Devices", "Interaction estimates", "Lighting", "Sharpness"):
            value = QLabel("—"); value.setWordWrap(True); self.values[key] = value; form.addRow(key, value)
        technical_layout.addWidget(diagnostics)
        result = QGroupBox(tr("calibration.result")); result_layout = QVBoxLayout(result)
        self.score = QLabel(tr("calibration.not_assessed")); self.score.setStyleSheet("font-size:18px;font-weight:700")
        self.dimensions = QLabel("—"); self.dimensions.setWordWrap(True); self.warnings = QLabel(""); self.warnings.setWordWrap(True)
        result_layout.addWidget(self.score); result_layout.addWidget(self.dimensions); result_layout.addWidget(self.warnings); panel.addWidget(result)
        self.export_btn = QPushButton(tr("calibration.export")); self.export_btn.clicked.connect(self._export_report); self.export_btn.setEnabled(False)
        self.save_btn = QPushButton(tr("calibration.save")); self.save_btn.clicked.connect(self._save); self.save_btn.setEnabled(False)
        cancel = QPushButton(tr("common.cancel")); cancel.clicked.connect(self.reject)
        self.save_btn.setObjectName("PrimaryButton")
        panel.addWidget(self.save_btn); panel.addWidget(cancel)
        self.technical_cb = QCheckBox(tr("calibration.show_technical")); self.technical_cb.toggled.connect(self.technical.setVisible)
        technical_layout.addWidget(self.export_btn); self.technical.hide()
        panel.addWidget(self.technical_cb); panel.addWidget(self.technical); panel.addStretch()
        self._overlay_changed()
        splitter.addWidget(right_scroll); splitter.setSizes([900, 480])
        self._load_selected_zone()

    def _start_preview(self) -> None:
        if self._workers[0] is not None: return
        width, height = self.resolution.currentData()
        self.profile = replace(self.profile, camera_identifier=canonical_camera_key(self.camera_index), camera_index=self.camera_index, resolution=(width, height), status="in_progress")
        settings = HumanTrackingSettings(processing_width=min(width, 1280), processing_height=min(height, 720), requested_camera_fps=20, inference_fps=5.0, face_inference_fps=2.0, face_detection_enabled=True, scene_object_detection_enabled=True, study_location=self.profile.student_region, location_filter_enabled=False, mirror_preview=self._mirror_preview)
        self._frame_buffer, self._observation_buffer = LatestValueBuffer(), LatestValueBuffer()
        self._controls, self._runtime_config, self._metrics = ControlChannel(), RuntimeTrackingConfig(settings), WorkerMetrics()
        decision = PresenceDecisionWorker(settings, self._observation_buffer, self._frame_buffer, self._metrics, self._controls)
        inference = VisionInferenceWorker(settings, self._frame_buffer, self._observation_buffer, self._runtime_config, self._metrics)
        capture = CameraCaptureWorker(self.camera_index, settings, self._frame_buffer, self._metrics, self._controls)
        capture.preview_frame.connect(self._on_frame); capture.status_changed.connect(self._on_status); inference.status_changed.connect(self._on_status); decision.status_changed.connect(self._on_status); decision.snapshot_ready.connect(self._on_snapshot)
        self._workers = capture, inference, decision; decision.start(); inference.start(); capture.start()
        self.start_btn.setEnabled(False); self.stop_btn.setEnabled(True); self.run_btn.setEnabled(True); self.resolution.setEnabled(False)
        self.status.setText(tr("calibration.starting"))

    def _stop_preview(self) -> None:
        capture, inference, decision = self._workers
        if capture is not None: capture.request_stop()
        if inference is not None: inference.request_stop()
        if self._frame_buffer is not None: self._frame_buffer.close()
        if capture is not None: capture.wait(2500)
        if inference is not None: inference.wait(5000)
        if self._observation_buffer is not None: self._observation_buffer.close()
        if decision is not None: decision.request_stop(); decision.wait(2500)
        for worker in self._workers:
            release_worker(worker)
        self._workers = (None, None, None); self._frame_buffer = self._observation_buffer = self._controls = self._runtime_config = self._metrics = None
        self.start_btn.setEnabled(True); self.stop_btn.setEnabled(False); self.run_btn.setEnabled(False); self.resolution.setEnabled(True)
        self.values["Connection"].setText("Stopped"); self.status.setText(tr("calibration.stopped"))

    def _on_frame(self, frame, timestamp: float, sequence: int) -> None:
        self._last_frame = frame; self._last_frame_timestamp = float(timestamp); self.preview.set_frame(frame, sequence)

    def _on_status(self, status: str) -> None:
        self.values["Connection"].setText(status)
        message = describe_worker_status(status)
        if message: self.status.setText(message)

    def _on_snapshot(self, snapshot: WorkerSnapshot) -> None:
        self.preview.set_snapshot(snapshot); self.values["Capture FPS"].setText(f"{snapshot.performance.camera_capture_fps:.1f}"); self.values["Processing latency"].setText(f"{snapshot.performance.average_inference_latency_ms:.1f} ms")
        if self._last_frame is None: return
        self._scene = self._scene_analyzer.analyze(self._last_frame, snapshot.detection, snapshot.tracking, self.profile, snapshot.timestamp_monotonic, frame_timestamp=self._last_frame_timestamp)
        self.preview.set_scene(self._scene); self._render_scene()

    def _render_scene(self) -> None:
        if self._scene is None: return
        scene = self._scene
        face = scene.face_quality
        confidence = "not provided" if face.model_confidence is None else f"{face.model_confidence:.0%}"
        coverage = "insufficient evidence" if face.coverage is None else f"{face.coverage}%"
        evidence = "unavailable" if face.evidence_quality is None else f"{face.evidence_quality}%"
        self.values["Face"].setText(
            f"Detection: {'yes' if face.detected else 'no'} | Coverage: {coverage} | "
            f"Freshness: {face.freshness}% | Evidence quality: {evidence} | Model confidence: {confidence}\n"
            + (" ".join(face.reasons) or "No face-quality warning.")
        )
        body = scene.body_quality
        body_coverage = "insufficient evidence" if body.landmark_coverage is None else f"{body.landmark_coverage}%"
        body_framing = "unavailable" if body.framing_score is None else f"{body.framing_score}%"
        body_zone = "unavailable" if body.zone_score is None else f"{body.zone_score}%"
        self.values["Body landmarks"].setText(
            f"Landmark coverage: {body_coverage} | Framing score: {body_framing} | Freshness: {body.freshness}% | Zone: {body_zone}\n"
            f"Detected: {', '.join(body.detected_landmarks) or 'none'}\nMissing: {', '.join(body.missing_landmarks) or 'none'}"
        )
        self.values["Head orientation"].setText(scene.head_orientation)
        self.values["Body movement"].setText(f"{scene.body_movement:.3f} normalized units/s (temporal estimate)")
        hands = scene.hand_quality
        self.values["Wrists / hands / fingers"].setText(
            f"Left wrist: {hands.left_wrist_visibility if hands.left_wrist_visibility is not None else 'unavailable'}% | "
            f"Right wrist: {hands.right_wrist_visibility if hands.right_wrist_visibility is not None else 'unavailable'}% | "
            "Hand detection: unsupported | Fingers: unsupported\n" + " ".join(hands.reasons)
        )
        self.values["Hand movement"].setText(f"{scene.hand_movement:.3f} normalized units/s (temporal estimate)")
        workspace = scene.workspace_quality
        workspace_evidence = "insufficient_evidence" if workspace.visual_evidence is None else f"{workspace.visual_evidence}% geometric estimate"
        self.values["Workspace"].setText(
            f"Configured area: {workspace.configured_area}% of frame | Frame coverage: {workspace.frame_coverage}% | "
            f"Visual evidence: {workspace_evidence} | Freshness: {workspace.freshness}% | Work Zone overlap: {workspace.work_zone_overlap}%\n"
            + " ".join(workspace.reasons)
        )
        materials = scene.material_quality
        book = materials.book_model_state if materials.book_model_confidence is None else f"{materials.book_model_confidence}% ({materials.book_position})"
        geometry = "none" if materials.document_geometry_quality is None else f"{materials.document_geometry_quality}% estimate"
        self.values["Study materials"].setText(
            f"Book model: {book} | Model freshness: {materials.model_freshness}% | "
            f"Document geometry: {geometry} | Geometry freshness: {materials.geometry_freshness}%\n"
            + " ".join(materials.reasons)
        )
        devices = scene.device_quality
        device_lines = [f"{item.category}: {item.confidence}% | {item.position} | freshness {item.freshness}%" for item in devices.detections]
        self.values["Devices"].setText(
            f"State: {devices.state}\n"
            + ("\n".join(device_lines) if device_lines else "No supported device detected.")
            + "\nUnsupported by current model: " + ", ".join(devices.unsupported_categories)
        )
        self.values["Interaction estimates"].setText("\n".join(scene.interaction_estimates) or "No hand/object proximity estimate")
        self.values["Lighting"].setText(f"{scene.image_quality.lighting_score}% (mean {scene.image_quality.brightness:.0f}; freshness {scene.image_quality.freshness}%)")
        self.values["Sharpness"].setText(f"{scene.image_quality.sharpness_score}% (Laplacian {scene.image_quality.sharpness:.0f}; freshness {scene.image_quality.freshness}%)")

    def _run_assessment(self) -> None:
        if self._scene is None: self.status.setText(tr("calibration.wait_for_frame")); return
        self._quality = self._quality_assessor.assess(self._scene)
        overall = self._quality.overall_score
        self.score.setText(
            tr("calibration.insufficient") if overall is None
            else tr("calibration.overall", score=overall, status=tr(f"calibration.status_{self._quality.status}"))
        )
        self.dimensions.setText("\n".join(
            f"{tr(f'calibration.dimension_{key}')}: {value}%" for key, value in self._quality.dimension_scores.items()
        ))
        self.warnings.setText("\n".join(f"• {item}" for item in framing_advice(self._quality)) or tr("calibration.no_warnings"))
        self.export_btn.setEnabled(True); self.save_btn.setEnabled(self._quality.overall_score is not None); self.status.setText(tr("calibration.assessed") if self._quality.overall_score is not None else tr("calibration.need_evidence"))

    def _student_region_changed(self, region) -> None:
        self.profile = replace(self.profile, student_region=tuple(region), status="in_progress")
        if self._runtime_config: self._runtime_config.set_location(tuple(region), False)

    def _workspace_changed(self, polygon) -> None: self.profile = replace(self.profile, workspace_polygon=tuple(polygon), status="in_progress")
    def _student_edit_toggled(self, enabled: bool) -> None:
        if enabled: self.edit_workspace.setChecked(False)
        self.preview.set_location_edit_enabled(enabled)
    def _workspace_edit_toggled(self, enabled: bool) -> None:
        if enabled: self.edit_student.setChecked(False)
        self.preview.set_workspace_edit_enabled(enabled)
    def _reset_regions(self) -> None:
        reset = default_profile(self.profile.camera_identifier, self.camera_index, self.profile.resolution)
        self.profile = replace(self.profile, student_region=reset.student_region, workspace_polygon=reset.workspace_polygon, zones=reset.zones, status="in_progress"); self.preview.set_profile(self.profile)
        self._load_selected_zone()
    def _load_selected_zone(self, _index: int = -1) -> None:
        name = self.zone_combo.currentData()
        if not name or name not in self.profile.zones: return
        self._loading_zone = True
        for spin, value in zip(self.zone_values, self.profile.zones[name].bounds): spin.setValue(value)
        self._loading_zone = False
    def _zone_changed(self, _value: float = 0.0) -> None:
        if self._loading_zone: return
        name = self.zone_combo.currentData(); values = tuple(spin.value() for spin in self.zone_values)
        if not name or values[2] - values[0] < 0.02 or values[3] - values[1] < 0.02: return
        zones = dict(self.profile.zones); zones[name] = replace(zones[name], bounds=values)
        self.profile = replace(self.profile, zones=zones, status="in_progress"); self.preview.set_profile(self.profile)
    def _overlay_changed(self) -> None:
        self.preview.set_overlay_options(OverlayOptions(boxes=self.overlays["person"].isChecked(), track_labels=self.overlays["person"].isChecked(), source_and_confidence=True, body_landmarks=self.overlays["pose"].isChecked(), face_landmarks=self.overlays["face"].isChecked(), study_location=True))
        self.preview.set_calibration_overlays(workspace=self.overlays["workspace"].isChecked(), objects=self.overlays["objects"].isChecked(), zones=self.overlays["zones"].isChecked(), hands=self.overlays["hands"].isChecked())
    def _report(self) -> dict[str, object]:
        assessment = {"overall_score": self._quality.overall_score, "visibility_score": self._quality.visibility_score, "image_score": self._quality.image_score, "dimension_scores": self._quality.dimension_scores, "dimension_states": self._quality.dimension_states, "contributions": self._quality.contributions, "explanations": self._quality.explanations, "warnings": list(self._quality.warnings), "status": self._quality.status} if self._quality else None
        return {"profile": self.profile.to_dict(), "assessment": assessment, "model_capabilities": {"model_detections": ["book", "laptop", "keyboard", "mouse", "cell phone", "tv/monitor"], "geometric_estimates": ["paper/document rectangle", "workspace image structure"], "unsupported": ["hand/finger landmarks", "pen", "pencil", "paper model", "notebook model", "tablet"]}, "privacy": "No frames, recordings, facial identity data or biometric templates are included."}
    def _export_report(self) -> None:
        filename, _ = QFileDialog.getSaveFileName(self, tr("calibration.export"), "camera_calibration_report.json", "JSON (*.json)")
        if filename: Path(filename).write_text(json.dumps(self._report(), indent=2), encoding="utf-8")
    def _save(self) -> None:
        if self._quality is None or self._quality.overall_score is None: self.status.setText(tr("calibration.need_evidence")); return
        completed = self.profile.completed(self._quality.overall_score, self._quality.dimension_scores, self._quality.warnings, self._quality.status)
        self.profile = completed; self.saved_profile = completed.to_dict(); self.saved_polygon = list(completed.workspace_polygon); self.accept()
    def done(self, result: int) -> None:
        self._stop_preview(); super().done(result)
