import wave
from pathlib import Path

import numpy as np
import pytest

from models.ai_plan import CreateAIEditPlanRequest
from services import voice_isolation as isolation
from services.audio_cleanup import apply_source_cleanup
from fastapi import HTTPException


def write_wave(path,count,amplitude=1000):
    path.parent.mkdir(parents=True,exist_ok=True)
    with wave.open(str(path),"wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(isolation.RATE)
        f.writeframes(np.full(count*2,amplitude,dtype="<i2").tobytes())


def test_disabled_separator_never_falls_back_to_denoise(monkeypatch,tmp_path):
    monkeypatch.setattr(isolation,"available",lambda:False)
    with pytest.raises(isolation.VoiceIsolationError):
        isolation.isolate_clip(tmp_path/"source.mp4",0,1,tmp_path)
    plan={"operations":[{"operation":"add_clip","payload":{"metadata":{}}}]}
    with pytest.raises(HTTPException):
        apply_source_cleanup(plan,CreateAIEditPlanRequest(audio_cleanup="isolate_voice"))
    assert not plan["operations"][0]["payload"]["metadata"]


def test_separator_uses_local_repository_and_returns_exact_samples(monkeypatch,tmp_path):
    monkeypatch.setattr(isolation,"available",lambda:True)
    monkeypatch.setattr(isolation.settings,"VOICE_ISOLATION_MODEL_REPO","/trusted/local/weights")
    calls=[]
    def fake_run(command,timeout):
        calls.append(command)
        if command[0]=="demucs":
            assert command[command.index("--repo")+1]=="/trusted/local/weights"
            assert command[command.index("--two-stems")+1]=="vocals"
            write_wave(Path(command[command.index("-o")+1])/"htdemucs"/"source"/"vocals.wav",44100)
        else:
            write_wave(Path(command[-1]),44090)
    monkeypatch.setattr(isolation,"_run",fake_run)
    result=isolation.isolate_clip(tmp_path/"source.mp4",3,1,tmp_path/"job")
    with wave.open(str(result),"rb") as f:
        assert f.getnframes()==44100
        assert f.getframerate()==44100
    assert calls[0][calls[0].index("-ss")+1]=="3"
    assert len(calls)==3


def test_separator_rejects_large_or_misaligned_output(monkeypatch,tmp_path):
    for lengths in ([31],[30]*5,[-1]):
        with pytest.raises(isolation.VoiceIsolationError):
            isolation.validate_budget(lengths)
    monkeypatch.setattr(isolation,"available",lambda:True)
    def fake_run(command,timeout):
        if command[0]=="demucs":
            write_wave(Path(command[command.index("-o")+1])/"htdemucs"/"source"/"vocals.wav",44100)
        else:
            write_wave(Path(command[-1]),44100 if str(command[-1]).endswith("source.wav") else 20000)
    monkeypatch.setattr(isolation,"_run",fake_run)
    with pytest.raises(isolation.VoiceIsolationError,match="timing"):
        isolation.isolate_clip(tmp_path/"source.mp4",0,1,tmp_path/"job")


def test_separated_signal_rejects_silent_clipped_and_excessively_amplified_stems():
    original=np.full(44100,1000,dtype="<i2").tobytes()
    isolation.validate_stem_signal(original,np.full(44100,900,dtype="<i2").tobytes())
    for bad in (0,1,32767,12000):
        with pytest.raises(isolation.VoiceIsolationError):
            isolation.validate_stem_signal(original,np.full(44100,bad,dtype="<i2").tobytes())


def test_voice_model_requires_exact_operator_verified_manifest(monkeypatch,tmp_path):
    import hashlib
    monkeypatch.setattr(isolation.settings,"VOICE_ISOLATION_ENABLED",True)
    monkeypatch.setattr(isolation.settings,"VOICE_ISOLATION_MODEL_REPO",str(tmp_path))
    monkeypatch.setattr(isolation.shutil,"which",lambda name:"/trusted/demucs")
    weights=tmp_path/isolation.MODEL_FILENAME
    weights.write_bytes(b"test-checkpoint-not-a-real-model")
    config=tmp_path/"htdemucs.yaml"
    config.write_text("models: ['955717e8']\n")
    digest=hashlib.sha256(weights.read_bytes()).hexdigest()
    monkeypatch.setattr(isolation.settings,"VOICE_ISOLATION_MODEL_SHA256","")
    assert not isolation.available()
    monkeypatch.setattr(isolation.settings,"VOICE_ISOLATION_MODEL_SHA256",digest)
    assert isolation.available()
    config.write_text("models: ['unknown']\n")
    assert not isolation.available()
    config.write_text("models: ['955717e8']\n")
    extra=tmp_path/"unknown.th"
    extra.write_bytes(b"other")
    assert not isolation.available()
    extra.unlink()
    weights.write_bytes(b"tampered-checkpoint")
    assert not isolation.available()
