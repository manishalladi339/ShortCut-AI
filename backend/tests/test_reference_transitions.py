import copy
import numpy as np
import pytest
from models.ai_plan import CreateAIEditPlanRequest
from services.reference_transitions import measure_fade,apply_boundary_fades
from services.instruction_compliance import inspect_requirements


def test_fade_requires_matching_spatial_texture_and_ramp():
    rng=np.random.default_rng(19)
    texture=rng.uniform(60,220,(36,64))
    frames=np.array([texture*min(1,i/12) for i in range(24)],dtype=np.uint8)
    assert .8<=measure_fade(frames)<=1.1
    assert measure_fade(frames[::-1]) is None
    assert measure_fade(np.array([np.zeros_like(texture)]*8+[texture]*16)) is None
    random_frames=np.array([rng.uniform(60,220,(36,64))*min(1,i/12)
                            for i in range(24)],dtype=np.uint8)
    assert measure_fade(random_frames) is None


def test_fades_only_change_visual_boundaries_and_respect_duration_cap():
    ops=[{"operation":"add_clip","payload":{"asset_id":str(i),"timeline_start":i*3000,
           "duration":3000,"source_start":0,"source_duration":3000}} for i in range(3)]
    ops.append({"operation":"add_caption","payload":{"text":"Hello","start":50,"duration":1000}})
    before=copy.deepcopy(ops)
    apply_boundary_fades(ops,{"opening_fade_sec":1.0,"closing_fade_sec":.8},1000)
    assert ops[0]["payload"]["transition_in"]=={"kind":"fade","duration":450}
    assert ops[2]["payload"]["transition_out"]=={"kind":"fade","duration":450}
    assert ops[1]==before[1] and ops[3]==before[3]
    for i in (0,2):
        assert all(ops[i]["payload"][key]==value for key,value in before[i]["payload"].items())
    body=CreateAIEditPlanRequest(reference_asset_id="owned",reference_transitions=True,target_duration_sec=9)
    assert inspect_requirements(operations=ops,body=body,ticks_per_second=1000)["status"]=="passed"
    assert inspect_requirements(operations=ops,body=body.model_copy(update={"reference_transitions":False}),ticks_per_second=1000)["status"]=="failed"
    ops[0]["payload"]["transition_in"]["duration"]=1000
    assert inspect_requirements(operations=ops,body=body,ticks_per_second=1000)["status"]=="failed"


def test_unknown_evidence_and_explicit_existing_transition_are_not_overwritten():
    payload={"asset_id":"source","timeline_start":0,"duration":5000,"source_duration":5000,
             "source_start":0,"transition_in":{"kind":"fade","duration":200}}
    ops=[{"operation":"add_clip","payload":payload}]
    before=copy.deepcopy(ops)
    apply_boundary_fades(ops,{"opening_fade_sec":1},1000)
    assert ops==before
    body=CreateAIEditPlanRequest(reference_asset_id="owned",reference_transitions=True,target_duration_sec=5)
    result=inspect_requirements(operations=ops,body=body,ticks_per_second=1000)
    assert any(i["code"]=="intent.reference_transitions" and i["severity"]=="warning" for i in result["issues"])


def test_decoded_boundary_fade_measurement_from_video(tmp_path):
    import subprocess
    from services.reference_transitions import decode_boundary
    source=tmp_path/"fade.mp4"
    # A stationary textured source makes fade evidence distinguishable from cuts.
    subprocess.run(["ffmpeg","-v","error","-y","-f","lavfi","-i",
                    "testsrc2=s=160x90:r=24:d=1","-vf",
                    "tpad=stop_mode=clone:stop_duration=5,fade=t=in:st=0:d=0.8,fade=t=out:st=5:d=0.9",
                    "-t","6","-c:v","libx264","-pix_fmt","yuv420p",str(source)],
                    check=True,capture_output=True)
    # testsrc2 changes during its initial second; the opening is not a
    # reliable stationary-fade fixture, but the closing is.
    frames=decode_boundary(source,4,2)
    measured=measure_fade(frames[::-1])
    assert measured is not None and .6<=measured<=1.1


def test_reference_boundary_fade_does_not_conflict_with_existing_broll():
    ops=[{"operation":"add_clip","payload":{"timeline_start":0,"duration":5000}},
         {"operation":"add_clip","payload":{"timeline_start":5000,"duration":5000}},
         {"operation":"add_broll_overlay","payload":{"timeline_start":0,"duration":2000}}]
    before=copy.deepcopy(ops)
    apply_boundary_fades(ops,{"opening_fade_sec":1,"closing_fade_sec":1},1000)
    assert ops[0]==before[0] and ops[2]==before[2]
    assert ops[1]["payload"]["transition_out"]=={"kind":"fade","duration":750}
