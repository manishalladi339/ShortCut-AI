import asyncio
import wave
from pathlib import Path
import pytest
from services import transcription as t


def test_long_ranges_cover_all_audio_and_prefer_pause():
    ranges=list(t.long_audio_ranges(6500,10,240,[{"start":228,"end":230}]))
    assert ranges[0]==(0,2290)
    assert ranges[-1][1]==6500
    assert all(a[1]==b[0] for a,b in zip(ranges,ranges[1:]))
    assert all(0<end-start<=2400 for start,end in ranges)


def test_offset_and_chunk_local_speakers():
    rows=t.offset_timestamp_rows([{"text":"hello","start":1,"end":3,"speaker":"A"},
                                  {"text":"bad","start":float("nan"),"end":3}],240,10,2)
    assert rows==[{"text":"hello","start":241.0,"end":243.0,"speaker":"chunk2:A"}]


def test_complete_audio_uses_cached_slices_and_absolute_timing(tmp_path,monkeypatch):
    path=tmp_path/"audio.wav"
    with wave.open(str(path),"wb") as file:
        file.setnchannels(1);file.setsampwidth(2);file.setframerate(10)
        file.writeframes(bytes(2*10*25))
    monkeypatch.setattr(t.settings,"AI_BETA_MAX_AUDIO_SEC",10)
    monkeypatch.setattr(t.settings,"REPURPOSE_MAX_SOURCE_SEC",60)
    calls=[]
    class Provider:
        async def transcribe(self,path,**kwargs):
            calls.append(1)
            return {"text":"Hello there.","segments":[{"text":"Hello there.","start":0,"end":2}],
                    "words":[],"timing_quality":"provider_timestamps","language":"en"}
    class Cache:
        def __init__(self):self.data={}
        async def run(self,key,fn):
            if key not in self.data:self.data[key]=await fn()
            return self.data[key]
    monkeypatch.setattr(t,"get_transcription_provider",lambda:Provider())
    cache=Cache()
    result=asyncio.run(t.transcribe_complete_audio(path,cache=cache))
    assert [s["start"] for s in result["segments"]]==[0,10,20]
    assert len(calls)==3
    assert asyncio.run(t.transcribe_complete_audio(path,cache=cache))==result
    assert len(calls)==3
