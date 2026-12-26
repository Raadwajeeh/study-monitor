# Study Monitor

Study Monitor is a local PySide6 desktop application for presence-based study
session timing. V2 uses one shared human-tracking engine and one authoritative
session controller in both the application and the diagnostic interface.

Time is credited while the camera shows a fresh, reliable track of the student.
Credit stops for confirmed absence, for confirmed phone use, and when nothing has
moved for two minutes and the student does not answer the question on screen. The
estimated activity (reading, writing, computer, looking away) is reported but does
not change the credited time. None of this measures concentration, comprehension,
intent, or learning effectiveness.

The Windows, Linux and macOS version is in this folder. The Android version has its
own code and instructions in [`android/`](android/README.md).

![Dashboard of Study Monitor with example data](docs/screenshot.webp)

## Requirements and installation

- Python 3.11 or newer
- Windows, Linux, or macOS with a supported local camera
- Local model files documented in `models/README.md`

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts\setup_models.py
```

On Windows, `Start_Study_Monitor.bat` does the same on first use and then opens
the application.

No cloud inference or external AI service is used.

## Detection sensitivity

Parent mode, tab Detection, offers three levels. They set how certain the model
must be about a phone, book or laptop, and how long phone use and absence must
last before they count: 8 seconds (low), 5 seconds (balanced, the default) or
3 seconds (high). The separate numbers are under the advanced settings.

## Active entry points

Desktop application:

```powershell
.\.venv\Scripts\python.exe main.py
```

Standalone diagnostics over the same shared implementation:

```powershell
.\.venv\Scripts\python.exe diagnostic.py
```

The camera is activated only after an explicit user action in either interface.

## Architecture

- `app/vision/human_tracking/`: capture, MediaPipe Pose VIDEO inference,
  EfficientDet person evidence, optional face landmarks, temporary tracking,
  freshness watchdog, study indicators, overlays, and event timeline.
- `app/monitoring/session_controller.py`: lifecycle, monotonic accounting,
  session goals, manual/automatic pause semantics, reconciliation, and ledger.
- `app/vision/camera_selection.py`: the only place that decides which camera,
  resolution, and study region a session uses.
- `app/database/`: backward-compatible SQLite schema and repositories.
- `app/ui/`: student, parent, reports, settings, and the production study screen.
- `models/`, `assets/`: local runtime resources, including fonts and icons.
- `docs/DESIGN.md`: colours, type, layout and components of the interface.
- `tests/`: deterministic validation without a camera; GUI tests run off screen.

The lifecycle states are `IDLE`, `WAITING_FOR_PRESENCE`, `ACTIVE`,
`AUTOMATIC_PAUSE`, `MANUAL_PAUSE`, `COMPLETED`, and `STOPPED`. The accounting
invariant is always:

```text
elapsed = credited + provisional + non_credited
non_credited = sum(non_credited_categories)
```

All durations use a monotonic clock. Wall-clock timestamps are reporting fields
only. Session interval rows contain derived state and timing metadata, never
camera frames or biometric templates.

## Validation

The project uses the Python standard-library test runner:

```powershell
.\.venv\Scripts\python.exe -m unittest -v
.\.venv\Scripts\python.exe -m compileall -q app tests main.py diagnostic.py
```

The tests open neither a camera nor a visible window. Behaviour with a real camera
has to be checked by hand.

## Privacy and data

Processing remains local. The application does not store or transmit camera
frames, face images, recordings, audio, facial identity embeddings, or biometric
templates. The production database lives in the platform-specific Study Monitor
application-data directory and is excluded from Git.

- The camera is used only after a parent has accepted the privacy notice
  (`app/legal/`, in Arabic, English and Dutch). Consent can be withdrawn in parent mode.
- MediaPipe normally sends metrics about its own use to Google. `app/core/usage_metrics.py`
  holds them back unless a parent allows them. The Google APIs Terms contain a
  clause about not interfering with monitoring; whether it covers this case has to
  be settled before the application is published.
- New installations delete records after 365 days. Existing ones keep everything
  until a parent chooses a period.
- The database is not encrypted. Everybody with access to the same operating system
  account can read or delete it. Give the student a separate account if that matters.
- E-mail is sent over STARTTLS or SSL only.

Before the application is offered to others, fill in `app/legal/publisher.json` and
choose a licence for the application itself; neither is included. See also
`THIRD_PARTY_NOTICES.md`.

Schema migrations are additive. Historical sessions and legacy activity values
remain readable. Before applying a release migration to production data, validate
it on an isolated copy.

## Forgotten parent password

The first setup shows a recovery code once. Parent mode offers one to older
installations. "Forgot password?" in the sign-in window accepts that code. Without
a code the password cannot be reset inside the application.

## Current limitations

- Phones and books are often missed, above all when they are small, partly
  covered, or badly lit. On 87 COCO val2017 photos with a visible phone the model
  found it in 74% at balanced sensitivity, with false detections in 1.4% of the 639
  photos without one. `models/README.md` lists every level. These photos do not show
  a child at a desk, so the figures in daily use can differ.
- Nobody is recognised. A person seen beside the student is ignored for 20 seconds
  after the student leaves, but somebody who walks in later can take over.
- A photo that is moved by hand defeats the stillness check.
- Days on which the application was not opened are added afterwards with the
  schedule that is valid now, because earlier schedules are not stored.
- One camera is used per session.
