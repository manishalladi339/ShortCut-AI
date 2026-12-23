"""Provider abstraction for speech transcription and optional diarization."""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

import httpx

from core.config import settings
from services.ai_meter import reserve_call, record_response
import math
import wave
import io
from tempfile import TemporaryDirectory


class TranscriptionError(RuntimeError):
    pass


class TranscriptionProvider(Protocol):
    async def transcribe(self, audio_path: Path, *, cache=None, silences=None) -> dict: ...


class OpenAITranscriptionProvider:
    async def transcribe(self, audio_path: Path, *, cache=None, silences=None) -> dict:
        if not settings.OPENAI_API_KEY:
            raise TranscriptionError("OPENAI_API_KEY is required for transcription")

        with wave.open(str(audio_path), 'rb') as audio:
            seconds = audio.getnframes() / max(1, audio.getframerate())
        if seconds > settings.AI_BETA_MAX_AUDIO_SEC:
            raise TranscriptionError('Beta audio exceeds the per-asset analysis limit. Split into shorter clips.')
        ticket = await reserve_call('transcription', settings.TRANSCRIPTION_MODEL, max(1, math.ceil(seconds / 60)))
        headers = {"Authorization": f"Bearer {settings.OPENAI_API_KEY}"}
        diarize = "transcribe-diarize" in settings.TRANSCRIPTION_MODEL.lower()
        if diarize:
            data = {
                "model": settings.TRANSCRIPTION_MODEL,
                "response_format": "diarized_json",
                "chunking_strategy": "auto",
            }
        else:
            data = {
                "model": settings.TRANSCRIPTION_MODEL,
                "response_format": "verbose_json",
                "timestamp_granularities[]": ["word", "segment"],
            }

        try:
            async with httpx.AsyncClient(
                timeout=settings.MEDIA_INTELLIGENCE_TIMEOUT_SEC
            ) as client:
                with audio_path.open("rb") as handle:
                    response = await client.post(
                        f"{settings.OPENAI_API_BASE.rstrip('/')}/audio/transcriptions",
                        headers=headers,
                        data=data,
                        files={"file": (audio_path.name, handle, "audio/wav")},
                    )
        except httpx.HTTPError as exc:
            raise TranscriptionError(str(exc)) from exc

        await record_response(ticket, response, model=settings.TRANSCRIPTION_MODEL, audio_seconds=seconds)
        if response.status_code >= 400:
            raise TranscriptionError(
                f"transcription provider returned {response.status_code}: "
                f"{response.text[:1000]}"
            )

        payload = response.json()
        segments = payload.get("segments") or []
        speakers = sorted(
            {
                str(segment.get("speaker")).strip()
                for segment in segments
                if segment.get("speaker") not in (None, "")
            }
        )
        return {
            "text": payload.get("text", ""),
            "language": payload.get("language"),
            "words": payload.get("words") or [],
            "segments": segments,
            "speakers": speakers,
            "diarized": diarize,
            "timing_quality": "provider_timestamps",
            "provider": "openai-compatible",
            "model": settings.TRANSCRIPTION_MODEL,
        }


def chunk_ranges(frame_count: int, rate: int, silences: list[dict] | None = None) -> list[tuple[int, int]]:
    """Prefer real silence boundaries; otherwise bound chunks by source PCM frames.

    Ranges are actual audio windows, never claimed as precise spoken-word timings.
    """
    if frame_count <= 0 or rate <= 0:
        return []
    boundaries = sorted({round((float(s["start"]) + float(s["end"])) * rate / 2)
                         for s in silences or [] if float(s["end"]) > float(s["start"])})
    result = []
    cursor = 0
    while cursor < frame_count:
        remaining = frame_count - cursor
        if remaining <= 14 * rate:
            end = frame_count
        else:
            target = cursor + 10 * rate
            options = [b for b in boundaries if cursor + 6 * rate <= b <= cursor + 14 * rate]
            end = min(options, key=lambda b: abs(b - target)) if options else target
        result.append((cursor, end))
        cursor = end
    return result


class GPTTranscribeProvider:
    """Opt-in supported model with source-window-aligned, not word-level, captions."""
    async def transcribe(self, audio_path: Path, *, cache=None, silences=None) -> dict:
        if not settings.OPENAI_API_KEY:
            raise TranscriptionError("OPENAI_API_KEY is required for transcription")
        segments, language_codes = [], []
        with wave.open(str(audio_path), "rb") as source:
            rate, count = source.getframerate(), source.getnframes()
            if count / max(rate, 1) > settings.AI_BETA_MAX_AUDIO_SEC:
                raise TranscriptionError("Beta audio exceeds the per-asset analysis limit.")
            ranges = chunk_ranges(count, rate, silences)
            for index, (start, end) in enumerate(ranges):
                source.setpos(start)
                audio = source.readframes(end - start)
                buffer = io.BytesIO()
                with wave.open(buffer, "wb") as output:
                    output.setnchannels(source.getnchannels())
                    output.setsampwidth(source.getsampwidth())
                    output.setframerate(rate)
                    output.writeframes(audio)
                seconds = (end - start) / rate

                async def send_chunk():
                    ticket = await reserve_call("transcription_chunk", "gpt-transcribe", max(1, math.ceil(seconds / 60)))
                    try:
                        async with httpx.AsyncClient(timeout=settings.AI_PLANNER_TIMEOUT_SEC) as client:
                            response = await client.post(
                                f"{settings.OPENAI_API_BASE.rstrip('/')}/audio/transcriptions",
                                headers={"Authorization": f"Bearer {settings.OPENAI_API_KEY}"},
                                data={"model": "gpt-transcribe", "response_format": "json"},
                                files={"file": ("chunk.wav", buffer.getvalue(), "audio/wav")},
                            )
                    except httpx.HTTPError as exc:
                        raise TranscriptionError(str(exc)) from exc
                    await record_response(ticket, response, model="gpt-transcribe", audio_seconds=seconds)
                    if not response.is_success:
                        raise TranscriptionError(f"Transcription failed ({response.status_code})")
                    payload = response.json()
                    if not isinstance(payload.get("text"), str):
                        raise TranscriptionError("Transcription response has no text")
                    return {"text": payload["text"], "languages": payload.get("languages") or []}

                chunk = await cache.run(f"transcription_chunk_{index}", send_chunk) if cache else await send_chunk()
                text = chunk["text"].strip()
                if text:
                    segments.append({"start": start / rate, "end": end / rate, "text": text})
                for language in chunk.get("languages") or []:
                    if isinstance(language, dict) and isinstance(language.get("code"), str):
                        language_codes.append(language["code"])
        return {"text": " ".join(s["text"] for s in segments),
                "language": language_codes[0] if language_codes else None,
                "words": [], "segments": segments, "speakers": [], "diarized": False,
                "provider": "openai-compatible", "model": "gpt-transcribe",
                "timing_quality": "chunk_aligned"}


def get_transcription_provider() -> TranscriptionProvider:
    provider = settings.TRANSCRIPTION_PROVIDER.lower()
    if provider == "openai":
        if settings.TRANSCRIPTION_MODEL == "gpt-transcribe":
            return GPTTranscribeProvider()
        return OpenAITranscriptionProvider()
    raise TranscriptionError(f"unsupported transcription provider: {provider}")


def long_audio_ranges(frame_count: int, rate: int, limit_sec: int, silences=None):
    """Partition the complete source without gaps; favor measured pauses."""
    if frame_count <= 0 or rate <= 0 or limit_sec < 10:
        raise TranscriptionError("Invalid long audio configuration")
    # 16kHz mono WAV slices stay comfortably below normal multipart limits.
    maximum = min(240, limit_sec) * rate
    pauses = sorted({round((float(s["start"]) + float(s["end"]))*rate/2)
                     for s in silences or [] if float(s["end"]) > float(s["start"])})
    cursor = 0
    while cursor < frame_count:
        end = min(frame_count, cursor + maximum)
        if end < frame_count:
            options = [b for b in pauses if end - 20*rate <= b <= end and b > cursor + rate]
            if options:
                end = max(options)
        yield cursor, end
        cursor = end


def offset_timestamp_rows(rows, offset, duration, chunk_index):
    result = []
    for row in rows or []:
        try:
            start,end = float(row["start"]),float(row["end"])
            if not math.isfinite(start) or not math.isfinite(end):
                continue
            start,end = max(0.,start),min(duration,end)
            if end <= start:
                continue
            item = {**row,"start":round(start+offset,6),"end":round(end+offset,6)}
            # Chunk-local diarization labels do not imply cross-chunk identity.
            if item.get("speaker") is not None:
                item["speaker"] = f"chunk{chunk_index}:{item['speaker']}"
            result.append(item)
        except (KeyError,TypeError,ValueError):
            continue
    return result


class _SliceCache:
    def __init__(self, cache, prefix):
        self.cache,self.prefix=cache,prefix

    async def run(self, stage, producer):
        return await self.cache.run(self.prefix+"_"+stage,producer)


async def transcribe_complete_audio(audio_path: Path, *, cache=None, silences=None, progress=None):
    """Use the existing provider for short audio; cache long source slices independently."""
    provider = get_transcription_provider()
    with wave.open(str(audio_path),"rb") as source:
        rate,count=source.getframerate(),source.getnframes()
        seconds=count/max(rate,1)
        if seconds <= settings.AI_BETA_MAX_AUDIO_SEC:
            return await provider.transcribe(audio_path,cache=cache,silences=silences)
        if seconds > settings.REPURPOSE_MAX_SOURCE_SEC:
            raise TranscriptionError("Long-video beta source exceeds the configured duration limit.")
        ranges=list(long_audio_ranges(count,rate,settings.AI_BETA_MAX_AUDIO_SEC,silences))
        words,segments,texts,languages,speakers=[],[],[],[],set()
        quality=set()
        with TemporaryDirectory(prefix="shortcut-long-audio-") as folder:
            path=Path(folder)/"slice.wav"
            for index,(start,end) in enumerate(ranges):
                if progress:
                    await progress(index,len(ranges))
                source.setpos(start)
                with wave.open(str(path),"wb") as output:
                    output.setnchannels(source.getnchannels())
                    output.setsampwidth(source.getsampwidth())
                    output.setframerate(rate)
                    output.writeframes(source.readframes(end-start))
                offset,duration=start/rate,(end-start)/rate
                local_silences=[{"start":max(0.,float(s["start"])-offset),
                                  "end":min(duration,float(s["end"])-offset)}
                    for s in silences or [] if float(s["end"])>offset and float(s["start"])<offset+duration]
                sliced_cache=_SliceCache(cache,f"long_{index}") if cache else None
                async def run_slice():
                    return await provider.transcribe(path,cache=sliced_cache,silences=local_silences)
                result=await cache.run(f"long_slice_{index}",run_slice) if cache else await run_slice()
                words.extend(offset_timestamp_rows(result.get("words"),offset,duration,index))
                segments.extend(offset_timestamp_rows(result.get("segments"),offset,duration,index))
                texts.append(str(result.get("text") or "").strip())
                if result.get("language"):
                    languages.append(result["language"])
                speakers.update(str(s["speaker"]) for s in segments if s.get("speaker") is not None)
                quality.add(result.get("timing_quality","unknown"))
        if not segments and any(texts):
            raise TranscriptionError("Long transcription did not return usable timestamps.")
        return {"text":" ".join(t for t in texts if t),"words":words,"segments":segments,
                "language":languages[0] if languages else None,"speakers":sorted(speakers),
                "diarized":False,"provider":"openai-compatible","model":settings.TRANSCRIPTION_MODEL,
                "timing_quality":next(iter(quality)) if len(quality)==1 else "mixed"}
