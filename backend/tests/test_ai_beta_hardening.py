"""No-credit deterministic and mocked tests for AI beta guardrails."""
import asyncio
import wave
from unittest.mock import AsyncMock

import pytest
from services.audio_extract import is_digital_silence
from services.frame_sampler import representative_times
from services.analysis_cache import AnalysisCache
from services.ai_meter import estimated_cost_usd


def test_exact_silence_does_not_confuse_quiet_audio(tmp_path):
    path = tmp_path / "audio.wav"
    for sample, expected in [(0, True), (100, False)]:
        with wave.open(str(path), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(16000)
            out.writeframes(sample.to_bytes(2, "little", signed=True) * 160)
        assert is_digital_silence(path) is expected


def test_continuous_shot_gets_multiple_bounded_samples():
    times = representative_times([{"start":0,"end":30}], duration_sec=30, max_frames=4)
    assert len(times) == 4
    assert all(0 <= x < 30 for x in times)


def test_stage_reused(monkeypatch):
    import services.analysis_cache as module
    collection = AsyncMock()
    collection.find_one.return_value = {"transcript": {"text": "hello"}}
    monkeypatch.setattr(module, "get_db", lambda: type("DB", (), {"ai_analysis_stage_cache":collection})())
    cache = AnalysisCache({"id":"test","storage_key":"source"}, "user")
    producer = AsyncMock()
    assert asyncio.run(cache.run("transcript", producer)) == {"text":"hello"}
    producer.assert_not_awaited()


def test_unknown_cost_is_not_zero():
    assert estimated_cost_usd("unpriced-model", {"total_tokens":100}) is None
