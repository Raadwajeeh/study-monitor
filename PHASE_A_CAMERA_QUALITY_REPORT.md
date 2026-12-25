# Study Monitor — Phase A Camera Quality Report

## Scope and evidence reviewed

Phase A was implemented as a correction to camera-quality diagnostics only. A separate file named `Camera Quality Audit` was not present in the workspace or Git tree; the complete audit requirements supplied with the Phase A request were used as the audit source. The existing source path was inspected before editing.

Reviewed files:

- `app/vision/human_tracking/detector_interface.py`
- `app/vision/human_tracking/mediapipe_backend.py`
- `app/vision/human_tracking/presence_tracker.py` (read only for data-flow compatibility)
- `app/vision/human_tracking/vision_worker.py` (read only for frame/timestamp flow)
- `app/vision/human_tracking/preview_widget.py` and `overlay_geometry.py` (read only for normalized/mirrored coordinate behavior)
- `app/vision/calibration/profile.py`
- `app/vision/calibration/temporal.py`
- `app/vision/calibration/scene_analyzer.py`
- `app/vision/calibration/quality.py`
- `app/vision/calibration/preview.py`
- `app/ui/dialogs/camera_calibration_dialog.py`
- `app/ui/screens/parent_dashboard_screen.py`
- existing calibration and human-tracking test sources

## Original problems and root causes

### Face

`Face Visibility` multiplied a face box by `landmark.presence`. Face Landmarker does not guarantee that this is a per-result model confidence, so valid landmarks and a valid box could still produce a misleading 0%. Cached face output also reached the merged human detection without the quality layer independently rejecting stale timestamps.

### Body

`Upper Body Visibility` was the selected person's combined tracking evidence multiplied by a clipping factor. It was not the coverage of head, shoulder, chest, arm, and wrist pose landmarks.

### Hands

Pose wrist indices 15 and 16 were converted into 0%, 55%, or 100% `Hand Visibility`. No Hand Landmarker exists in this phase, so the old label overstated the available evidence and could not establish palms or fingers.

### Workspace

The saved polygon area was scored as workspace visibility. Polygon size describes configuration, not whether a work surface is visually established in the current image.

### Study materials

Each four-sided contour added a fixed ten points after a fixed base of 35. Shape validity, boundary clarity, area, workspace position, and temporal continuity were not independently represented.

### Devices

No device detection returned a default score of 40%, falsely implying positive device evidence.

### Zones and overall score

Face, Body, Work, and Device zones could be saved and drawn while several scores ignored them. The overall result was a fixed weighted average that converted unavailable evidence into zero or a fabricated default and mixed visibility, image quality, model detections, and geometric estimates without exposing their contributions.

## Files modified for Phase A

- `app/vision/human_tracking/detector_interface.py`
- `app/vision/human_tracking/mediapipe_backend.py`
- `app/vision/calibration/scene_analyzer.py`
- `app/vision/calibration/quality.py`
- `app/vision/calibration/preview.py`
- `app/ui/dialogs/camera_calibration_dialog.py`
- `app/ui/screens/parent_dashboard_screen.py`
- `tests/test_camera_calibration_phase2.py` (deterministic specifications updated; not run)
- `tests/test_camera_quality_phase_a.py` (deterministic specifications added; not run)
- `PHASE_A_CAMERA_QUALITY_REPORT.md`

## Implemented corrections

### Face metrics

The quality path now exposes these separate values:

- detection: valid face box, valid current association, and non-stale face observation;
- model confidence: `unavailable` because Face Landmarker does not expose a reliable per-result score here;
- evidence quality: required landmark validity plus overall finite-landmark validity;
- coverage: a framing/evidence score described below;
- freshness: age of the original face inference result, including cached results;
- clipping: fraction of the raw face box remaining inside the image;
- reasons: stale result, missing box, small face, clipping, or Face Zone mismatch.

The compatibility field `face_confidence` remains present, but newly generated values are explicitly evidence quality. New code uses `face_model_confidence` and `face_evidence_quality` so it does not relabel evidence quality as model confidence.

### Body metrics

Calibration now receives Pose Landmarker `visibility` values independently from the existing combined presence evidence. It reports detected and missing landmarks for head, shoulders, chest/torso bounds, arms, and wrists. Partial visibility remains a scored partial result.

### Wrist, hand, and finger metrics

Left wrist and right wrist visibility, position, and freshness are reported independently. Hand detection is `unsupported`, and finger landmarks are `unsupported`. Preview labels say `wrist (pose)` rather than `hand`.

### Workspace metrics

The analyzer now separates:

- configured polygon area;
- polygon coverage inside the frame;
- overlap with the configured Work Zone;
- current image-structure evidence inside the effective region;
- freshness.

The Workspace Polygon is the user-configured surface region. The Work Zone is an evaluation constraint. Their overlap is reported, so neither silently replaces the other. If current pixels are uniform, obstructed, too few, or otherwise insufficient, the result is `insufficient_evidence`, not an invented percentage. The estimate does not claim that a desk model was detected.

### Materials and devices

Book model detections remain separate from document geometry candidates. Geometry candidates now include shape validity, relative area, boundary clarity, effective-workspace position, and up-to-three-frame continuity. They remain labelled estimates.

No device detection now produces `not_detected` and legacy `device_visibility` is 0, not 40. Each detection reports category, model confidence, Device Zone position, and freshness. Devices are informational and do not become study-material evidence automatically.

### Four zones and mirroring

- Face Zone contributes to face coverage.
- Body Zone contributes to body framing while raw landmark coverage remains separately visible.
- Work Zone constrains workspace evidence and material position.
- Device Zone labels every device detection as inside or outside the device region.

All saved values remain in the existing unmirrored normalized image coordinate system. `PreviewTransform` mirrors both rendering and pointer input when preview mirroring is configured; inference data and saved historical calibration coordinates are not rewritten.

## Metric formulas: before and after

Percentages below are clamped to 0–100.

### Face

Before:

`face_visibility = face_confidence × clipping × 100`, where face confidence came from average landmark `presence`.

After:

`face_evidence_quality = 70% × required_landmark_validity + 30% × finite_landmark_ratio`

Required landmarks are nose, both eye anchors, and chin. This is labelled evidence quality, not model confidence.

`face_size = min(100, face_box_area / 0.035 × 100)`

`face_freshness = max(0, 1 - result_age / freshness_limit) × 100`

The freshness limit is bounded between 0.75 and 1.5 seconds by analyzer configuration. At zero freshness, the cached face is not a current detection.

`face_coverage = (35% evidence + 25% visible/unclipped box + 20% size + 20% Face Zone overlap) × freshness`

Coverage is unavailable if no valid current face box exists. Missing model confidence no longer forces coverage to zero.

### Body

Before:

`body_visibility = person_tracking_evidence × person_box_clipping × 100`

After:

- head = mean visibility for nose and both ear anchors;
- shoulders = mean visibility for both shoulders;
- chest/torso bounds = mean visibility for shoulders and hips;
- arms = mean visibility for elbows and wrists;
- raw landmark coverage = mean of the four region scores;
- body framing score = `85% × raw landmark coverage + 15% × Body Zone inclusion`.

Person tracking confidence is not used as landmark coverage.

### Hands

Before:

0 visible wrists = 0%, one = 55%, two = 100%, labelled hand visibility.

After:

Each wrist reports its own Pose Landmarker visibility. Hand detection and finger availability are explicitly unsupported and are not included in overall quality.

### Workspace

Before:

`workspace = min(100, polygon_area / 0.28 × 100) - border_penalties`

After:

- configured area = polygon area as a percentage of the image;
- frame coverage = clipped polygon area / configured polygon area;
- Work Zone overlap = polygon/zone intersection / configured polygon area;
- contrast evidence = local grayscale standard deviation normalized at 32;
- edge evidence = local edge density normalized at 0.055;
- visual evidence = `(55% contrast + 45% edge) × Work Zone overlap`.

Visual evidence is unavailable when the current image does not meet minimum pixel, obstruction, contrast, or edge evidence requirements.

### Document geometry

Before:

`min(75, 35 + 10 × rectangle_count)`

After, per candidate:

- base geometry = `50% rectangularity + 25% area suitability + 25% boundary clarity`;
- candidate evidence = `45% base geometry + 20% area + 15% boundary + 10% workspace position + 10% continuity`.

Continuity reaches 100% after a candidate matches across three analyzed frames. Duplicate overlapping contours are suppressed. A score remains a geometric estimate.

### Devices

Before: highest confidence, or 40% when no device was detected.

After: highest confidence only when a supported device is detected; otherwise state is `not_detected` and no positive score is created.

### Overall camera quality

Available visibility dimensions use base weights:

- face coverage: 30;
- body framing evidence (landmarks, zone, and freshness): 30;
- workspace visual evidence: 25;
- material evidence: 15.

Unavailable dimensions are excluded and remaining weights are normalized. The UI shows the exact normalized contribution of every included dimension. Device evidence and wrist evidence do not contribute.

Body and workspace contributions are reduced by their separately reported freshness before weighting. Book-model and document-geometry evidence have independent freshness values; each is freshness-adjusted before the stronger available material source is used. Face coverage already contains its face-result freshness factor.

Image quality remains separate:

`image_quality = ((lighting + sharpness) / 2) × image freshness`

When at least two of face, body, and workspace evidence are available and the image is not obstructed:

`overall_camera_quality = 80% × visibility_evidence + 20% × image_quality`

Statuses are `good`, `acceptable`, `needs_improvement`, and `insufficient_evidence`. The result describes camera visibility only and is not a judgment of concentration, comprehension, intent, study behavior, or learning effectiveness.

## Model limitations and remaining work

- Face Landmarker has no reliable per-result model-confidence value exposed by this path.
- No Hand Landmarker is installed; palms, hands, and fingers cannot be confirmed.
- Workspace evidence is geometric/image evidence, not a learned desk-surface detection.
- Paper and notebook are geometric candidates; the object model does not detect them as classes.
- Pen, pencil, paper, notebook, and tablet classes are unsupported.
- Device presence does not establish device use or distraction.
- Real-camera behavior, GUI layout, mirrored interaction, and threshold suitability remain unverified because Phase A explicitly prohibited launching the camera or GUI.
- The standalone prior audit report was not available as a workspace file; if it contains requirements beyond the supplied Phase A request, they still require reconciliation.

## Compatibility considerations

- Existing detector fields and legacy scalar scene scores remain available.
- New detector fields are additive and default safely for older/synthetic callers.
- Existing calibration profile parsing accepts arbitrary historical dimension-score keys, so old profiles remain readable.
- Newly saved profiles may contain the corrected dimension names rather than only the old misleading names.
- Calibration profile version, application version, SQLite schema, and stored historical coordinates were not changed.
- No new model, dependency, external service, or network path was added.

## Manual verification steps for the owner

Do these only after making a recoverable backup of settings/user data:

1. Open Advanced Camera Calibration for the primary camera and start preview manually.
2. Confirm a fresh visible face shows Detection = yes, non-zero Coverage/Evidence, Model confidence = not provided, and high Freshness.
3. Cover or leave the face out of frame. Confirm the last face becomes stale and is not presented as current.
4. Move the Face Zone away from the face and confirm its zone reason and coverage change; restore it afterward.
5. Show only part of the upper body. Confirm detected/missing landmark names and partial coverage rather than automatic failure.
6. Move the Body Zone and confirm the raw landmark list stays truthful while the framing score changes.
7. Show one and then both wrists. Confirm only wrist percentages/positions change and hand/finger detection stays unsupported.
8. Compare a uniform/obstructed workspace view with a detailed, well-lit workspace. Confirm uniform evidence becomes `insufficient_evidence`.
9. Move the Work Zone away from the Workspace Polygon. Confirm the overlap warning appears and restore the zone.
10. Present a book and a paper-like rectangle separately. Confirm book model confidence and geometry estimate remain distinct.
11. Hold a random rectangular object in the workspace. Confirm it remains a document geometry candidate and is never called a confirmed book/notebook.
12. Remove all supported devices. Confirm state = `not_detected` and no default 40% appears.
13. Present a supported device inside and outside Device Zone. Confirm class, confidence, position, and freshness are shown.
14. If preview mirroring is enabled in configuration, drag every zone and polygon corner and confirm overlays remain aligned with the mirrored image after saving/reopening.
15. Run the framing assessment. Confirm visibility, image quality, unavailable states, and each overall contribution are displayed separately.
16. Export the JSON diagnostic report and confirm no frame, recording, face identity, or biometric template is present.
17. Separately verify an ordinary study session using the owner's real-camera checklist and confirm its existing presence/timer behavior is unchanged.

The deterministic test sources were added/updated but were not executed, as required for this phase.

## Explicit non-regression statement

Phase A did not modify the timer engine, presence state machine, `SessionController`, time-credit rules, SQLite database code, or database schema. It did not change the application version. No Phase B or Phase C work was started.
