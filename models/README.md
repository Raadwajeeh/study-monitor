# Local V2 models

Study Monitor V2 performs inference locally. The active engine uses exactly:

| File | Purpose | License |
|---|---|---|
| `pose_landmarker_lite.task` | MediaPipe Pose VIDEO body landmarks | Apache-2.0 |
| `efficientdet_lite2.tflite` | EfficientDet COCO person, phone, book and laptop evidence | Apache-2.0 |
| `face_landmarker.task` | Optional face landmarks and coarse head geometry | Apache-2.0 |

Install missing files explicitly with:

```powershell
.\.venv\Scripts\python.exe scripts\setup_models.py
```

The face model is optional supporting evidence. Face visibility, full-body
visibility, hands, objects, and a desk region are not required for presence.
No model performs identity, emotion, gaze, attention, concentration,
comprehension, intent, or learning-effectiveness inference.

During sessions and calibration, the EfficientDet-Lite2 model is also used for supported COCO labels including `book`, `laptop`, `keyboard`, `mouse`,
`cell phone`, and `tv`. It has no dedicated `paper`, `notebook`, `pen`, `pencil`,
or `tablet` class. Any paper/notebook-like rectangle is a geometric estimate,
never reported as a model detection. No additional model or dependency is used.

## Why EfficientDet-Lite2

Measured on 809 COCO images. "Found" counts images with a visible object, "false"
images without one in which it was still reported.

| Sensitivity | Phone found / false | Book found / false | Laptop found / false |
|---|---|---|---|
| Low | 57% / 0.5% | 29% / 0.3% | 68% / 0.4% |
| Balanced | 74% / 1.4% | 44% / 1.0% | 76% / 0.5% |
| High | 77% / 1.6% | 51% / 2.4% | 79% / 1.2% |

With about 1% false images EfficientDet-Lite0 found 61%, 27% and 70%. Lite2 takes
about 2.5 times as long per image. An existing `efficientdet_lite0.tflite` is used
only when the Lite2 file is missing.

The download addresses, fixed versions and SHA-256 checksums are defined in
`scripts/setup_models.py`; a file with another checksum is refused. Models are excluded from Git.
