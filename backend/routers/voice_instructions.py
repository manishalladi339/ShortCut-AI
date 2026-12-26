"""Short, user-initiated voice instructions; never apply an edit here."""
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import wave

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from core.config import settings
from core.deps import get_current_user
from db.mongo import get_db
from services.ai_meter import project_ai_scope
from services.ai_consent import require_ai_consent
from services.rate_limit import enforce_rate_limit
from services.transcription import OpenAITranscriptionProvider, TranscriptionError
from services.audio_extract import is_digital_silence

router = APIRouter(prefix="/voice-instructions", tags=["voice-instructions"])
MAX_BYTES = 4 * 1024 * 1024
MAX_SECONDS = 45


def prepare_recording(source: Path, destination: Path) -> None:
    # Native Expo records AAC/M4A. Restrict demuxer/protocol, decode to a
    # bounded PCM window and reject longer input rather than silently truncate.
    try:
        subprocess.run([settings.FFMPEG_PATH, "-v", "error", "-y",
            "-protocol_whitelist", "file,pipe", "-f", "mov", "-i", str(source),
            "-map", "0:a:0", "-vn", "-t", str(MAX_SECONDS + 1),
            "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(destination)],
            capture_output=True, timeout=20, check=True)
        with wave.open(str(destination), "rb") as wav:
            duration = wav.getnframes() / wav.getframerate()
        if not .25 <= duration <= MAX_SECONDS or is_digital_silence(destination):
            raise ValueError("Record a spoken instruction between 1 and 45 seconds.")
    except (OSError, subprocess.SubprocessError, wave.Error, ValueError) as exc:
        raise HTTPException(422, detail="Record a clear spoken instruction up to 45 seconds.") from exc


@router.post("/transcribe")
async def transcribe_instruction(request: Request, project_id: str | None = None,
                                 user: dict = Depends(get_current_user)):
    if not settings.AI_FEATURES_ENABLED or not settings.OPENAI_API_KEY:
        raise HTTPException(503, detail="Voice instructions are unavailable. You can still type.")
    await require_ai_consent(user["id"])
    if project_id and not await get_db().projects.find_one(
            {"id":project_id,"user_id":user["id"]},{"_id":1}):
        raise HTTPException(404, detail="Project not found")
    await enforce_rate_limit(scope="ai.voice_instruction", key=user["id"],
                             limit=10, window_seconds=600)
    with TemporaryDirectory(prefix="shortcut-voice-") as temp:
        source, wav = Path(temp)/"instruction.m4a", Path(temp)/"instruction.wav"
        total = 0
        with source.open("wb") as file:
            async for chunk in request.stream():
                total += len(chunk)
                if total > MAX_BYTES:
                    raise HTTPException(413, detail="Voice recording exceeds 4 MB.")
                if chunk:
                    await run_in_threadpool(file.write, chunk)
        if total == 0:
            raise HTTPException(422, detail="No recording received.")
        await run_in_threadpool(prepare_recording, source, wav)
        try:
            with project_ai_scope(user["id"], project_id):
                result = await OpenAITranscriptionProvider().transcribe(wav)
        except TranscriptionError as exc:
            raise HTTPException(503, detail="Could not transcribe the recording. Please type or try again.") from exc
        text = str(result.get("text") or "").strip()
        if not text or len(text) > 1200:
            raise HTTPException(422, detail="No usable short instruction was recognised. Try a shorter recording.")
        return {"text":text,"language":result.get("language")}
