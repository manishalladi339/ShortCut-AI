"""Audio extraction for speech/media intelligence."""
from __future__ import annotations

import subprocess
from pathlib import Path

from core.config import settings


class AudioExtractError(RuntimeError):
    pass


def extract_mono_16k(source: Path, destination: Path) -> None:
    command = [
        settings.FFMPEG_PATH,
        "-y",
        "-i",
        str(source),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(destination),
    ]
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=settings.MEDIA_INTELLIGENCE_TIMEOUT_SEC,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        raise AudioExtractError(str(exc)) from exc
    if completed.returncode != 0:
        raise AudioExtractError((completed.stderr or "audio extraction failed")[-3000:])

 
def has_audio_stream(source: Path) -> bool:
    """Distinguish absent audio from FFmpeg failures."""
    command = [settings.FFPROBE_PATH, "-v", "error", "-select_streams", "a",
               "-show_entries", "stream=index", "-of", "csv=p=0", str(source)]
    try:
        result = subprocess.run(command, capture_output=True, text=True,
                                timeout=settings.MEDIA_PROBE_TIMEOUT_SEC, check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        raise AudioExtractError("Could not inspect audio streams") from exc
    return bool(result.stdout.strip())


def is_digital_silence(path: Path) -> bool:
    """Only skip near-exact PCM silence, not quiet speech or background music."""
    import wave
    from array import array
    with wave.open(str(path), "rb") as source:
        if source.getsampwidth() != 2:
            return False
        while data := source.readframes(16000):
            samples = array("h", data)
            if any(abs(sample) > 4 for sample in samples):
                return False
    return True
