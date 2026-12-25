"""Download the official local models used by Study Monitor V2."""

from __future__ import annotations

import hashlib
import sys
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = PROJECT_ROOT / "models"

# Fixed versions with their checksums, so that a changed file is never used.
MODELS = [
    {
        "filename": "pose_landmarker_lite.task",
        "url": "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task",
        "sha256": "59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a",
        "license": "Apache-2.0 (Google MediaPipe)",
    },
    {
        "filename": "face_landmarker.task",
        "url": "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task",
        "sha256": "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff",
        "license": "Apache-2.0 (Google MediaPipe)",
    },
    {
        "filename": "efficientdet_lite2.tflite",
        "url": "https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite2/int8/1/efficientdet_lite2.tflite",
        "sha256": "b3f50554cb0ea559e90328845f7d9ba4d13c8bff372914d24e06bc8bb72fa896",
        "license": "Apache-2.0 (Google MediaPipe / TensorFlow)",
    },
]


def is_genuine(path: Path, item: dict[str, str]) -> bool:
    """Compare a model file with the published version the tests were run with."""
    return path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == item["sha256"]


def _progress_hook(block_num: int, block_size: int, total_size: int) -> None:
    if total_size <= 0:
        return
    downloaded = min(total_size, block_num * block_size)
    pct = downloaded * 100.0 / total_size
    sys.stdout.write(f"\r  Progress: {pct:5.1f}% ({downloaded // 1024} / {total_size // 1024} KB)")
    sys.stdout.flush()


def download_models(force: bool = False) -> bool:
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    all_ok = True
    for item in MODELS:
        dest = MODELS_DIR / item["filename"]
        if not force and is_genuine(dest, item):
            print(f"[OK] {item['filename']} already exists ({dest.stat().st_size:,} bytes)")
            continue

        print(f"[DOWNLOADING] {item['filename']} from {item['url']}")
        tmp = dest.with_suffix(dest.suffix + ".part")
        try:
            urllib.request.urlretrieve(item["url"], tmp, reporthook=_progress_hook)
            print()
            if not is_genuine(tmp, item):
                raise RuntimeError("The checksum of the downloaded file is wrong")
            tmp.replace(dest)
            print(f"[SAVED] {dest} ({dest.stat().st_size:,} bytes)")
        except Exception as exc:
            print(f"\n[ERROR] Failed to download {item['filename']}: {exc}")
            if tmp.exists():
                tmp.unlink()
            all_ok = False
    return all_ok


if __name__ == "__main__":
    force_flag = "--force" in sys.argv
    success = download_models(force=force_flag)
    sys.exit(0 if success else 1)
