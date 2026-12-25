"""Environment setup helper: verifies Python >= 3.11, installs dependencies, creates sounds, downloads models."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


def main() -> int:
    if sys.version_info < (3, 11):
        print(f"Python 3.11+ is required. Current version: {sys.version}")
        return 1

    req_file = PROJECT_ROOT / "requirements.txt"
    print("Installing Python dependencies from requirements.txt...")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "-r", str(req_file)])

    print("Generating local audio notification assets...")
    from app.services.audio_service import ensure_default_sound_assets
    ensure_default_sound_assets()

    print("Downloading official MediaPipe local models...")
    from scripts.setup_models import download_models
    if not download_models():
        print("One or more models failed to download. Re-run scripts/setup_models.py.")
        return 1

    print("Setup complete. Launch Study Monitor with: python main.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
