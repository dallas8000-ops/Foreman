"""Speech to text on this PC.

The recording goes to one file in the data folder, a local whisper model reads
it, and the file is deleted at once. No audio goes to the internet.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

from .db import DATA_DIR

# Model sizes: tiny.en (fast, rough), base.en (default), small.en (slower, better).
MODEL_NAME = os.environ.get("FOREMAN_STT_MODEL", "base.en").strip() or "base.en"
# Set FOREMAN_STT_LANG=auto to let the model guess the language.
LANGUAGE = os.environ.get("FOREMAN_STT_LANG", "en").strip() or "en"
MODEL_DIR = DATA_DIR / "models"
SUFFIX = {
    "audio/webm": ".webm",
    "audio/ogg": ".ogg",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/mp4": ".mp4",
    "audio/mpeg": ".mp3",
}

_BUILD = threading.Lock()
_RUN = threading.Lock()
_MODEL = None


def available() -> bool:
    """True when the local whisper library is installed."""
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        return False
    return True


def model():
    """Load the model once. The first call downloads it to the data folder."""
    global _MODEL
    with _BUILD:
        if _MODEL is None:
            from faster_whisper import WhisperModel

            MODEL_DIR.mkdir(parents=True, exist_ok=True)
            _MODEL = WhisperModel(
                MODEL_NAME,
                device="cpu",
                compute_type="int8",
                download_root=str(MODEL_DIR),
            )
        return _MODEL


def transcribe(audio: bytes, suffix: str = ".webm") -> str:
    """Turn one recording into text. A too-short recording gives an empty text."""
    if len(audio) < 1200:
        return ""
    path = _write(audio, suffix)
    try:
        with _RUN:
            segments, _info = model().transcribe(
                str(path),
                language=None if LANGUAGE == "auto" else LANGUAGE,
                beam_size=1,
                vad_filter=True,
            )
            return " ".join(segment.text.strip() for segment in segments).strip()
    finally:
        path.unlink(missing_ok=True)


def _write(audio: bytes, suffix: str) -> Path:
    """Put the recording in the data folder. The name is not a guess."""
    folder = DATA_DIR / "tmp"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"voice-{os.getpid()}-{threading.get_ident()}{suffix}"
    path.write_bytes(audio)
    return path
