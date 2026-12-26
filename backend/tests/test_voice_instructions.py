import subprocess
import shutil
from pathlib import Path
import pytest
from fastapi import HTTPException
from routers.voice_instructions import prepare_recording, MAX_SECONDS


@pytest.mark.skipif(not shutil.which("ffmpeg"),reason="ffmpeg unavailable")
@pytest.mark.parametrize("duration,silent,accepted",[(1,False,True),(46,False,False),(1,True,False)])
def test_voice_duration_and_digital_silence_guard(tmp_path,duration,silent,accepted):
    source=tmp_path/"voice.m4a"
    signal="anullsrc=r=16000:cl=mono" if silent else "sine=frequency=500:sample_rate=16000"
    subprocess.run(["ffmpeg","-v","error","-y","-f","lavfi","-i",signal,
        "-t",str(duration),"-c:a","aac",str(source)],check=True)
    if accepted:
        prepare_recording(source,tmp_path/"voice.wav")
        assert (tmp_path/"voice.wav").stat().st_size>0
    else:
        with pytest.raises(HTTPException) as error:
            prepare_recording(source,tmp_path/"voice.wav")
        assert error.value.status_code==422


def test_invalid_voice_file_is_rejected_without_provider_call(tmp_path):
    source=tmp_path/"voice.m4a"
    source.write_bytes(b"not audio")
    with pytest.raises(HTTPException) as error:
        prepare_recording(source,tmp_path/"voice.wav")
    assert error.value.status_code==422
