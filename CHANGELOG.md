# Changelog

## 2.3.0 — 2026-12-25

Added
- Privacy notice and terms of use in Arabic, English and Dutch. The camera is used only
  after consent of a parent, which can be withdrawn. Existing installations are asked once.
- MediaPipe usage metrics go to Google only with a separate permission.
- Storage period of 90, 180 or 365 days. New installations use 365 days; existing
  ones keep everything until a parent chooses otherwise.
- `THIRD_PARTY_NOTICES.md`.

Security
- New parent passwords need 8 characters. Repeated wrong attempts lock for longer, up to an hour.
- Parent mode locks when it is left.
- E-mail without encryption is no longer possible.
- Model files are downloaded in a fixed version and checked by SHA-256.
- Restoring checks the size and content of a backup and switches e-mail off when its
  mail settings differ. Deleted records are overwritten in the database.
- Notes in CSV exports cannot run as spreadsheet formulas.
- "Delete all data" also removes logs and the stored mail password.

Changed
- Input borders and focus rings have a contrast of at least 3:1; fields are linked to
  their labels for screen readers.

Fixed
- The CSV summary had phone minutes under the heading "Estimated Page Turning Minutes".

## 2.2.0 — 2026-12-25

Changed
- New dashboard interface in light and dark: grouped sidebar, today's task, week
  chart, key figures and latest sessions. `docs/DESIGN.md` describes it.
- Reports show one period at a time with daily bars and an activity breakdown.
- The session screen shows in plain words what the camera recognises.
- EfficientDet-Lite2 replaces Lite0 and finds more phones and books.
- Phone use is confirmed when the phone is seen in 40% of the checks instead of 60%.
- Absence is confirmed after 5 seconds instead of 3. Settings that were never
  changed follow the new defaults; values a parent chose are kept.

Added
- Three sensitivity levels; separate numbers moved to the advanced settings.
- Bundled fonts and icons, and translated Yes, No and OK buttons.

Fixed
- Period reports showed no phone time when phone use had stopped the timer.

## 2.1.0 — 2026-12-22

Fixed
- Reports counted absence, returns, camera interruptions and prompts as zero.
- The camera chosen in the settings was ignored; the settings page searched for
  cameras at every launch.
- A second person in view stopped the timer.
- Missed days disappeared from the statistics, and a future date exception closed
  today's task.
- A lost camera ended the session; it now reconnects by itself.
- Detection settings and the calibrated study region had no effect in sessions.
- Installing the project with pip failed.

Added
- Study indicators: phone, book, laptop, head direction, hands, estimated activity.
- Confirmed phone use stops the timer (can be switched off).
- A question on screen after two minutes without movement, against photos.
- Recovery code for the parent password.
- A copy of the current data before every restore.
- A simple session screen for the student; technical details are optional.
- Complete Arabic, English and Dutch texts, dates and durations.

## 2.0.0-dev — Advanced Phase 2 calibration

- Added a dedicated, explicit-start camera calibration interface with editable
  student/workspace regions and four independently configurable visual zones.
- Added calibration-only supported COCO object evidence, geometric document
  estimates, image-quality diagnostics, temporal occlusion/expiry states, and a
  transparent seven-dimension 0–100 camera-quality assessment.
- Added normalized, versioned calibration profiles and recalibration checks for
  camera or significant resolution changes.
- Preserved the presence state machine, timer authorization, dependencies,
  local-only privacy boundary, and single-camera default.
- Added 31 deterministic camera-free calibration tests; the full 87-test suite
  passes without opening a camera or GUI.

## 2.0.0-dev — Phase 2 — 2026-12-16

- Consolidated the validated Phase 1.1 human tracker under `app/vision/human_tracking`.
- Added one authoritative session controller and explicit monitoring authorization contract.
- Added lifecycle states, exact goal completion, manual pause/resume, provisional reconciliation, categorized non-credit time, and a non-overlapping interval ledger.
- Replaced the production study-session monitoring path with the shared V2 runtime.
- Added additive SQLite schema V7 ledger persistence and backward-compatible report synchronization.
- Added the shared diagnostic entry point, goal controls, interval table, duration view, and manual derived-data export.
- Removed superseded V1.5.1 scoring, presence, timer, vision-worker, and prototype duplicates.
- Removed the unused hand model and obsolete validation/report artifacts from the active tree.
- Added deterministic lifecycle/accounting and temporary-database validation.

V2 remains a development foundation pending real-camera, GUI/RTL, and production-migration acceptance.
