"""Local warning and completion sound service using Qt Multimedia."""

from __future__ import annotations

import logging
import math
import struct
import wave
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication

from app.config import SOUNDS_DIR

logger = logging.getLogger(__name__)

try:
    from PySide6.QtMultimedia import QSoundEffect
    HAS_QT_MULTIMEDIA = True
except Exception:
    QSoundEffect = None  # type: ignore[assignment]
    HAS_QT_MULTIMEDIA = False


def _write_chime_wav(path: Path, notes: list[tuple[float, float]], volume: float = 0.25) -> None:
    """Synthesize a gentle sine-wave chime WAV file locally."""
    path.parent.mkdir(parents=True, exist_ok=True)
    sample_rate = 22050
    frames = bytearray()
    for freq, dur in notes:
        total_samples = int(sample_rate * dur)
        for i in range(total_samples):
            t = i / sample_rate
            # Smooth attack and exponential decay envelope
            env = min(1.0, i / (sample_rate * 0.02)) * math.exp(-3.5 * (t / max(0.05, dur)))
            val = math.sin(2.0 * math.pi * freq * t) * env * volume
            sample = max(-32767, min(32767, int(val * 32767)))
            frames.extend(struct.pack("<h", sample))

    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(frames))


def ensure_default_sound_assets() -> dict[str, Path]:
    """Create lightweight local WAV sound files if not present."""
    SOUNDS_DIR.mkdir(parents=True, exist_ok=True)
    warning_path = SOUNDS_DIR / "warning.wav"
    complete_path = SOUNDS_DIR / "complete.wav"
    resume_path = SOUNDS_DIR / "resume.wav"

    if not warning_path.exists():
        _write_chime_wav(warning_path, [(523.25, 0.16), (440.0, 0.24)], volume=0.22)
    if not complete_path.exists():
        _write_chime_wav(complete_path, [(523.25, 0.14), (659.25, 0.14), (783.99, 0.30)], volume=0.25)
    if not resume_path.exists():
        _write_chime_wav(resume_path, [(587.33, 0.12), (783.99, 0.18)], volume=0.18)

    return {
        "warning": warning_path,
        "complete": complete_path,
        "resume": resume_path,
    }


class AudioService:
    """Plays local sound cues with safe fallback when audio hardware is absent."""

    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled
        self._paths = ensure_default_sound_assets()
        self._effects: dict[str, Optional[object]] = {}
        self._init_effects()

    def _init_effects(self) -> None:
        if not HAS_QT_MULTIMEDIA or QSoundEffect is None:
            return
        for key, path in self._paths.items():
            try:
                eff = QSoundEffect()
                eff.setSource(QUrl.fromLocalFile(str(path)))
                eff.setVolume(0.6)
                self._effects[key] = eff
            except Exception as exc:
                logger.debug("Could not initialize QSoundEffect for %s: %s", key, exc)
                self._effects[key] = None

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled

    def play(self, cue_name: str) -> None:
        if not self.enabled:
            return
        eff = self._effects.get(cue_name)
        if eff is not None:
            try:
                eff.play()  # type: ignore[attr-defined]
                return
            except Exception as exc:
                logger.debug("Audio playback failed for %s: %s", cue_name, exc)
        try:
            QApplication.beep()
        except Exception:
            pass
