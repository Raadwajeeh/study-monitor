# Study Monitor for Android

Android version of the Study Monitor desktop application. The front camera of a
phone that stands on the desk checks whether the student is present, and only
that time counts towards the daily study task.

## Install

Copy `study-monitor-1.0.0.apk` to the phone, open it and allow the installation
from this source. Android 9 (API 28) or newer on an ARM phone is required.

## Build

Requires JDK 17 or newer and the Android SDK (platform 36). Android Studio
installs both; open this folder in it, or run:

    ./gradlew :app:assembleRelease          # Windows: gradlew.bat
    ./gradlew :core:test :app:testDebugUnitTest

The package appears in `app/build/outputs/apk/release/`. The interface tests
write pictures of all screens to `app/build/screenshots/`.

## Signing

Without further settings the app is signed with the public test key
`app/debug.keystore`. That is enough for your own phones. For the Play Store,
create a key and a file `keystore.properties` in this folder, and keep both
outside version control:

    storeFile=../my-key.jks
    storePassword=...
    keyAlias=...
    keyPassword=...

An installed app only accepts updates that are signed with the same key.

## Structure

| Part | Content |
|---|---|
| `core` | Presence, activity, time accounting, schedule and password rules, without Android code |
| `app/.../StudySession.kt` | Camera, detection thread, saving |
| `app/.../SceneDetector.kt` | The three detection models (face, pose, objects) |
| `app/.../StudyStore.kt` | Local database |
| `app/.../ui` | Screens |

## Behaviour that differs from the desktop application

- Android gives the camera only to the visible app. Leaving the app or turning
  the screen off therefore stops the time.
- There are no email or WhatsApp messages, no calendar page, no camera
  calibration, no study region and no CSV export.
- Data is not shared with the desktop application.

## Privacy

The app has no internet permission. Images are processed in memory and never
stored. The usage statistics of the MediaPipe library are switched off by
removing its background services from the manifest.

## Limits

- Activities are estimates from visible cues. They do not measure concentration.
- On 809 COCO photos the object model found 74% of phones, 44% of books and 76%
  of laptops with balanced sensitivity. It was not measured with children at a desk.
- The app does not recognise who sits in front of the camera.

## Models

MediaPipe Face Landmarker, Pose Landmarker (lite) and EfficientDet-Lite2 (int8),
all Apache 2.0, from `https://storage.googleapis.com/mediapipe-models/`.
