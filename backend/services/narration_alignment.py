"""Local audio timestamping for synthesized narration.

Uses faster-whisper word timestamps on the generated audio, not fabricated
script-duration estimates. This is ASR alignment, not a phoneme forced aligner.
No paid transcription requests are made by this module.
"""
from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
import math
import re
import threading
from difflib import SequenceMatcher

from fastapi import HTTPException

from core.config import settings
from db.mongo import get_db
from services.storage import materialize
from services.output_languages import LANGUAGES, localized_copy, translated_caption
from services.voiceover import transcript_matches

_ALIGNMENT_VERSION = 1
_MODEL = None
_MODEL_NAME = None
_MODEL_LOCK = threading.Lock()


def _error(message, status=422):
    return HTTPException(status, detail={"error": {
        "code": "narration_alignment.unavailable", "message": message}})


def ensure_alignment_available():
    if importlib.util.find_spec("faster_whisper") is None:
        raise _error("Narration subtitles need the local timestamping model. Rebuild the beta API with INSTALL_NARRATION_ALIGNMENT=true.", 503)


def validate_words(rows: list[dict], audio_seconds: float) -> list[dict]:
    if not math.isfinite(audio_seconds) or audio_seconds <= 0 or not rows or len(rows) > 2000:
        raise ValueError("No usable narration timings")
    result = []
    previous = 0.0
    for row in rows:
        word = row.get("word")
        start, end = float(row["start"]), float(row["end"])
        if not isinstance(word, str) or not word.strip() or len(word) > 100:
            raise ValueError("Invalid word text")
        if not math.isfinite(start) or not math.isfinite(end) or start < -0.03 or end > audio_seconds + .25:
            raise ValueError("Word timing outside generated audio")
        if start < previous - .12:
            raise ValueError("Overlapping or unordered word timing")
        start = max(0.0, start, previous)
        end = min(end, audio_seconds)
        if end <= start:
            raise ValueError("Invalid word duration")
        result.append({"word": word.strip(), "start": start, "end": end})
        previous = end
    return result


def transcribe_local(path, language, script):
    global _MODEL, _MODEL_NAME
    from faster_whisper import WhisperModel
    # Serialize model initialization/inference so concurrent requests do not
    # multiply model RAM on a small beta machine.
    with _MODEL_LOCK:
        name = settings.NARRATION_ALIGNMENT_MODEL
        if _MODEL is None or _MODEL_NAME != name:
            _MODEL = WhisperModel(name, device="cpu", compute_type="int8",
                cpu_threads=max(1, settings.NARRATION_ALIGNMENT_CPU_THREADS),
                num_workers=1, local_files_only=settings.NARRATION_ALIGNMENT_LOCAL_FILES_ONLY)
            _MODEL_NAME = name
        segments, _ = _MODEL.transcribe(str(path), language=language,
            word_timestamps=True, beam_size=5, temperature=0,
            condition_on_previous_text=False, vad_filter=False,
            initial_prompt=script)
        return [{"word": word.word, "start": word.start, "end": word.end}
                for segment in segments for word in (segment.words or [])]


def alignment_key(asset, script, language):
    # Immutable owned asset ID encodes the synthesis model, voice and script.
    return hashlib.sha256(json.dumps([_ALIGNMENT_VERSION, asset["id"],
        asset["size_bytes"], settings.NARRATION_ALIGNMENT_MODEL, language, script],
        ensure_ascii=False).encode()).hexdigest()


async def aligned_words(asset, script, language):
    key = alignment_key(asset, script, language)
    db = get_db()
    selector = {"id": asset["id"], "user_id": asset["user_id"],
                "project_id": asset["project_id"], "processing_status": "ready"}
    row = await db.assets.find_one(selector, {"_id": 0, "media_metadata.narration_alignment": 1})
    if not row:
        raise _error("The narration audio is no longer available.", 409)
    cached = (row.get("media_metadata") or {}).get("narration_alignment") or {}
    try:
        if cached.get("key") == key:
            words = validate_words(cached.get("words") or [], asset["duration_sec"])
            if transcript_matches(script, " ".join(w["word"] for w in words)):
                return words
    except (ValueError, TypeError, KeyError):
        pass
    ensure_alignment_available()
    def read_audio():
        with materialize(asset["storage_key"], suffix=".wav") as path:
            return transcribe_local(path, language, script)
    try:
        rows = await asyncio.to_thread(read_audio)
        words = validate_words(rows, asset["duration_sec"])
        # Reject a gross ASR/script mismatch rather than publish guessed cues.
        if not transcript_matches(script, " ".join(w["word"] for w in words)):
            raise ValueError("Timestamped transcript does not match narration")
    except Exception as exc:
        raise _error("Could not verify subtitle timing for this narration. Check the local model or use a shorter script.", 503) from exc
    updated = await db.assets.update_one(selector, {"$set": {
        "media_metadata.narration_alignment": {"key": key, "words": words,
            "model": settings.NARRATION_ALIGNMENT_MODEL, "version": _ALIGNMENT_VERSION}}})
    if not updated.matched_count:
        raise _error("The narration was removed during timestamping.", 409)
    return words


def group_words(words, granularity="phrase"):
    """Use measured start/end; never distribute words uniformly over audio."""
    if granularity == "word":
        return [[w] for w in words]
    groups, current = [], []
    for word in words:
        if current and (len(current) >= 7 or word["end"] - current[0]["start"] > 3.5
                        or word["start"] - current[-1]["end"] > .45
                        or len(" ".join(w["word"] for w in current+[word])) > 90):
            groups.append(current)
            current = []
        current.append(word)
        if re.search(r"[.!?।॥…]$", word["word"]):
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    return groups


def timed_cues(words, clip, tps, granularity="phrase", *, include_word_spans=False):
    if not math.isfinite(tps) or tps <= 0:
        raise ValueError("Invalid timebase")
    rate = float(clip["playback_rate"])
    if not math.isfinite(rate) or rate <= 0:
        raise ValueError("Invalid narration playback rate")
    source_start = int(clip["source_start"])
    source_end = source_start + int(clip["source_duration"])
    clip_start, clip_end = int(clip["timeline_start"]), int(clip["timeline_start"]) + int(clip["duration"])
    result = []
    previous = clip_start
    for group in group_words(words, granularity):
        start = max(source_start, round(group[0]["start"] * tps))
        end = min(source_end, round(group[-1]["end"] * tps))
        if end <= start:
            continue
        mapped_start = max(previous, clip_start + round((start-source_start)/rate))
        mapped_end = min(clip_end, clip_start + round((end-source_start)/rate))
        if mapped_end <= mapped_start:
            continue
        result.append({"start": mapped_start, "duration": mapped_end-mapped_start,
                       "text": " ".join(w["word"] for w in group)})
        if include_word_spans:
            spans=[]
            for word in group:
                wa=max(mapped_start,clip_start+round((round(word["start"]*tps)-source_start)/rate))
                wb=min(mapped_end,clip_start+round((round(word["end"]*tps)-source_start)/rate))
                if wb>wa:
                    spans.append({"start":wa,"end":wb,"text":word["word"]})
            if len(spans)==len(group):
                result[-1]["measured_word_spans"]=spans
        previous = mapped_end
    if not result:
        raise ValueError("No caption timing overlaps the rendered narration")
    return result


async def prepare_narration_captions(plan, sequence, prefs, asset, clip, tps):
    script = plan["output_copy"]["narration"]
    words = await aligned_words(asset, script, prefs.voiceover_language)
    try:
        cues = timed_cues(words, clip, tps, prefs.caption_granularity,include_word_spans=True)
    except ValueError as exc:
        raise _error(str(exc)) from exc
    target = prefs.caption_language
    texts = [c["text"] for c in cues]
    if target not in {"original", prefs.voiceover_language}:
        payload = {"caption_language": LANGUAGES[target], "captions": [
            {"text": c["text"], "seconds": c["duration"]/tps} for c in cues],
            "overlay_language": None, "overlay_request": None, "voiceover_language": None,
            "narration_seconds": None, "narration_brief": None, "evidence": []}
        # The script/overlay copy has a separate cache key. Keep narration
        # translation as a second owned cached result on the same plan.
        copy = await localized_copy(user_id=plan["user_id"], project_id=plan["project_id"], payload=payload)
        texts = copy["captions"]
        plan["narration_caption_copy_key"] = copy["key"]
        plan["narration_caption_copy"] = {k:v for k,v in copy.items() if k != "key"}
    for cue, text in zip(cues, texts, strict=True):
        spans=cue.pop("measured_word_spans",None)
        cue["sequence_id"] = sequence["id"]
        cue["style"] = {"source": "narration_transcript", "narration_asset_id": asset["id"],
                        "timing_quality": "local_asr_word_timestamps", "original_language": prefs.voiceover_language,
                        "caption_granularity": prefs.caption_granularity,
                        **({"measured_word_spans":spans} if spans else {}),
                        "narration_relative_start": cue["start"] - clip["timeline_start"],
                        "narration_duration": cue["duration"],
                        "narration_source_start": clip["source_start"],
                        "narration_source_duration": clip["source_duration"],
                        "narration_playback_rate": clip["playback_rate"]}
        cue = translated_caption(cue, text, target)
        plan["operations"].append({"operation": "add_caption", "payload": cue,
            "reason": "Subtitle synchronized to measured generated narration audio"})
