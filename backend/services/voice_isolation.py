"""Experimental voice/accompaniment separation using provisioned local Demucs weights.

This is not denoise, speaker identification or a promise of perfect isolation.
No network fetch or paid provider call is made by ShortCut. The operator must
install a vetted Demucs runtime and provide a trusted read-only model repository.
"""
from __future__ import annotations

import math
import hashlib
import re
from functools import lru_cache
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np
from core.config import settings

RATE=44100
MAX_CLIP_SEC=30
MAX_TOTAL_SEC=120


class VoiceIsolationError(RuntimeError):
    pass


MODEL_FILENAME="955717e8-8726e21a.th"


@lru_cache(maxsize=4)
def _checked_digest(path,size,mtime_ns,inode):
    with open(path,"rb") as handle:
        return hashlib.file_digest(handle,"sha256").hexdigest()


def available():
    # Only a specifically provisioned, operator-verified official checkpoint.
    # Never treat an arbitrary uploaded .th file as a usable model.
    if not settings.VOICE_ISOLATION_ENABLED or not settings.VOICE_ISOLATION_MODEL_REPO or not shutil.which("demucs"):
        return False
    expected=settings.VOICE_ISOLATION_MODEL_SHA256.strip().lower()
    if not re.fullmatch(r"[a-f0-9]{64}",expected):
        return False
    repo=Path(settings.VOICE_ISOLATION_MODEL_REPO)
    weights=repo/MODEL_FILENAME
    config=repo/"htdemucs.yaml"
    try:
        if weights.is_symlink() or config.is_symlink() or not weights.is_file() or not config.is_file():
            return False
        if config.stat().st_size>128 or config.read_text(encoding="utf-8").strip()!="models: ['955717e8']":
            return False
        if list(repo.glob("*.th"))!=[weights]:
            return False
        info=weights.stat()
        if not 0<info.st_size<=512*1024*1024:
            return False
        return _checked_digest(str(weights),info.st_size,info.st_mtime_ns,info.st_ino)==expected
    except (OSError,UnicodeError):
        return False


def validate_budget(durations):
    durations=list(durations)
    if any(not math.isfinite(d) or d<=0 or d>MAX_CLIP_SEC for d in durations) or sum(durations)>MAX_TOTAL_SEC:
        raise VoiceIsolationError("Voice isolation supports at most 30 seconds per retained clip and 120 seconds per edit.")


def _read_pcm(path):
    with wave.open(str(path),"rb") as f:
        if f.getframerate()!=RATE or f.getnchannels()!=2 or f.getsampwidth()!=2:
            raise VoiceIsolationError("Voice isolation returned unsupported audio format.")
        count=f.getnframes()
        if count>RATE*(MAX_CLIP_SEC+1):
            raise VoiceIsolationError("Voice isolation returned too much audio.")
        data=f.readframes(count)
    if len(data)!=count*4:
        raise VoiceIsolationError("Voice isolation returned incomplete PCM audio.")
    return count,data


def _run(command, timeout):
    try:
        result=subprocess.run(command,capture_output=True,timeout=timeout)
        if result.returncode:
            raise VoiceIsolationError("Local voice isolation could not complete. No substitute denoise was applied.")
    except (OSError,subprocess.SubprocessError) as exc:
        raise VoiceIsolationError("Local voice isolation runtime was unavailable or timed out.") from exc


def isolate_clip(source, start, duration, directory):
    """Extract a bounded source range, separate vocals, enforce sample alignment.

    The result starts at source-relative zero, with exactly the requested
    sample count. The renderer retains its original timeline, playback speed,
    volume, transitions and separate music/narration inputs.
    """
    if not available():
        raise VoiceIsolationError("Voice isolation is not provisioned on this server.")
    if not math.isfinite(start) or start<0:
        raise VoiceIsolationError("Invalid voice isolation source start.")
    validate_budget([duration])
    directory.mkdir(parents=True,exist_ok=True)
    original=directory/"source.wav"
    requested=round(duration*RATE)
    _run([settings.FFMPEG_PATH,"-v","error","-y","-ss",str(start),"-i",str(source),
          "-t",str(duration),"-vn","-ac","2","-ar",str(RATE),"-c:a","pcm_s16le",
          str(original)],45)
    count,original_data=_read_pcm(original)
    if abs(count-requested)>round(.03*RATE):
        raise VoiceIsolationError("Source audio did not cover the retained clip.")
    # The local repo flag disables remote model resolution. Never use a
    # creator-supplied model name, executable, path, or shell command.
    _run(["demucs","--repo",settings.VOICE_ISOLATION_MODEL_REPO,"-n","htdemucs",
          "--two-stems","vocals","--shifts","0","-d","cpu","-j","1",
          "-o",str(directory/"stems"),str(original)],settings.VOICE_ISOLATION_TIMEOUT_SEC)
    stem=directory/"stems"/"htdemucs"/"source"/"vocals.wav"
    if not stem.is_file():
        raise VoiceIsolationError("The local separator did not produce a vocals stem.")
    normalized=directory/"normalized.wav"
    _run([settings.FFMPEG_PATH,"-v","error","-y","-i",str(stem),"-ac","2","-ar",str(RATE),
          "-c:a","pcm_s16le",str(normalized)],45)
    count,data=_read_pcm(normalized)
    if abs(count-requested)>round(.03*RATE):
        raise VoiceIsolationError("Voice isolation changed source timing unexpectedly.")
    validate_stem_signal(original_data,data)
    # Only tolerate container rounding at the end; do not time-stretch,
    # invent speech, or insert silence into the interior of the clip.
    data=(data+b"\0"*max(0,(requested-count)*4))[:requested*4]
    result=directory/"isolated.wav"
    with wave.open(str(result),"wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes(data)
    return result


def validate_stem_signal(original, isolated):
    """Conservative electrical checks, not semantic speech-quality scoring."""
    source=np.frombuffer(original,dtype="<i2").astype(np.float32)/32768.
    stem=np.frombuffer(isolated,dtype="<i2").astype(np.float32)/32768.
    if not source.size or not stem.size:
        raise VoiceIsolationError("Voice isolation returned incomplete audio.")
    source_rms=float(np.sqrt(np.mean(source**2)))
    stem_rms=float(np.sqrt(np.mean(stem**2)))
    if stem_rms<max(.0002,.005*source_rms):
        raise VoiceIsolationError("Voice isolation returned an almost silent signal. Review the original instead.")
    if float(np.mean(np.abs(stem)>=.999))>max(.01,float(np.mean(np.abs(source)>=.999))+.005):
        raise VoiceIsolationError("Voice isolation introduced excessive clipping. Review the original instead.")
    if stem_rms>max(.05,source_rms*4):
        raise VoiceIsolationError("Voice isolation unexpectedly amplified the audio. Review the original instead.")
