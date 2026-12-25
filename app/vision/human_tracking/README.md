# Shared V2 human tracking

This package is the single human-presence implementation used by the production
study screen and `diagnostic.py`.

It combines local MediaPipe Pose VIDEO inference, EfficientDet person evidence,
optional Face Landmarker evidence, temporary geometric tracks, an optional
student-location filter, bounded latest-frame buffers, independent capture and
inference workers, and a freshness watchdog. Face visibility, full-body
visibility, hand motion, objects, and desk detection are not mandatory presence
conditions.

The package emits derived `PresenceDecision` values. Only
`app.monitoring.SessionController` owns lifecycle and time accounting.

No frame, face image, recording, identity embedding, or biometric template is
written by this package.
