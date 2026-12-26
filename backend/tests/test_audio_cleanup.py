import math
import random
import shutil
import struct
import subprocess
from array import array

import pytest
from models.ai_plan import CreateAIEditPlanRequest
from services.audio_cleanup import source_cleanup_filter, apply_source_cleanup
from services.creation_intent import apply_brief
from services.instruction_compliance import inspect_requirements


def test_cleanup_is_disabled_by_default_and_only_applied_to_source():
    ops=[{"operation":kind,"payload":{"metadata":{}}} for kind in
         ("add_clip","add_music_bed","add_voiceover","add_broll_overlay")]
    plan={"operations":ops}
    apply_source_cleanup(plan,CreateAIEditPlanRequest())
    assert all(not op["payload"]["metadata"] for op in ops)
    body=apply_brief(CreateAIEditPlanRequest(locale="te"),
        '{"objective":"Reduce background noise","audio_cleanup":"light"}')
    apply_source_cleanup(plan,body)
    assert ops[0]["payload"]["metadata"]["audio_cleanup"]=="light"
    assert all(not op["payload"]["metadata"] for op in ops[1:])
    assert not source_cleanup_filter("off")
    with pytest.raises(ValueError):
        source_cleanup_filter("untrusted,volume=0")


def test_cleanup_compliance_prevents_unrequested_or_missing_cleanup():
    op={"operation":"add_clip","payload":{"timeline_start":0,"duration":45000,
                                         "metadata":{"audio_cleanup":"light"}}}
    report=inspect_requirements(operations=[op],body=CreateAIEditPlanRequest(),ticks_per_second=1000)
    assert any(i["code"]=="intent.audio_cleanup" for i in report["issues"])
    report=inspect_requirements(operations=[op],body=CreateAIEditPlanRequest(audio_cleanup="light"),ticks_per_second=1000)
    assert report["status"]=="passed"


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg unavailable")
@pytest.mark.parametrize("mode", ["light", "strong"])
def test_local_cleanup_reduces_low_frequency_rumble_and_retains_tone(mode):
    rate=16000
    rng=random.Random(923)
    samples=[.08*math.sin(2*math.pi*35*i/rate)+.12*math.sin(2*math.pi*650*i/rate)
             +rng.uniform(-.005,.005) for i in range(rate*3)]
    raw=struct.pack("<"+"f"*len(samples),*samples)
    result=subprocess.run(["ffmpeg","-v","error","-f","f32le","-ar",str(rate),"-ac","1","-i","pipe:0",
        "-af",source_cleanup_filter(mode),"-f","f32le","-ac","1","-ar",str(rate),"pipe:1"],
        input=raw,capture_output=True,check=True)
    cleaned=array("f",result.stdout)
    assert abs(len(cleaned)-len(samples))<=rate*.05
    def amplitude(values,freq):
        start,end=rate,rate*2
        return 2/rate*math.hypot(
            sum(values[i]*math.sin(2*math.pi*freq*i/rate) for i in range(start,end)),
            sum(values[i]*math.cos(2*math.pi*freq*i/rate) for i in range(start,end)))
    assert amplitude(cleaned,35)<amplitude(samples,35)*.6
    assert .75<amplitude(cleaned,650)/amplitude(samples,650)<1.2
