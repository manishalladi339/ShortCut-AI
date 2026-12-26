import asyncio
import pytest

from services.music_alignment import optimize_music_start, align_music
from services.creation_intent import apply_brief
from models.ai_plan import CreateAIEditPlanRequest
from fastapi import HTTPException


def test_measured_phase_alignment_does_not_need_to_move_cuts():
    cuts=[1.2,2.2,3.2,4.2]
    onsets=[.5*i for i in range(1,17)]
    start,report=optimize_music_start(cuts,onsets,start=0,duration=5,available=8)
    assert start==pytest.approx(.3)
    assert report["matched_cuts"]==4
    assert report["total_cuts"]==4
    assert report["original_matched_cuts"]==0


def test_weak_or_unavailable_rhythm_preserves_offset():
    for onsets in ([],[.2,.8,2.9]):
        start,report=optimize_music_start([1,2,3],onsets,start=.4,duration=5,available=6)
        assert start==.4
        assert report["status"]=="insufficient_rhythm_evidence"
    start,report=optimize_music_start([1.2,2.2,3.2],[.5*i for i in range(1,11)],
                                     start=0,duration=5,available=5)
    assert start==0
    assert report["status"]=="weak_cut_alignment"


def test_alignment_keeps_video_operations_unchanged():
    ops=[{"operation":"add_clip","payload":{"timeline_start":t,"duration":1000}}
         for t in (0,1200,2200,3200)]
    before=repr(ops)
    tick,report=asyncio.run(align_music({"duration_sec":8},ops,start_tick=0,duration_ticks=5000,
                                  ticks_per_second=1000,onsets=[.5*i for i in range(1,17)]))
    assert tick==300
    assert repr(ops)==before
    assert report["matched_cuts"]==3


def test_explicit_music_intent_requires_selected_audio():
    with pytest.raises(HTTPException):
        apply_brief(CreateAIEditPlanRequest(), '{"objective":"Beat cut","music_beat_sync":true}')
    result=apply_brief(CreateAIEditPlanRequest(music_asset_id="authorized"),
                      '{"objective":"Beat cut","music_beat_sync":true}')
    assert result.music_beat_sync
    result=apply_brief(result,'{"objective":"No music","use_selected_music":false}')
    assert not result.music_beat_sync and result.music_asset_id is None


def _visual_montage():
    starts=[0,2100,4000]
    durations=[2100,1900,2000]
    return [{"operation":"add_clip","payload":{"timeline_start":start,"duration":duration,
            "source_start":i*3000,"source_duration":duration,"asset_id":"a"+str(i),
            "metadata":{"source_kind":"visual"}}} for i,(start,duration) in enumerate(zip(starts,durations))]


def test_visual_beat_retime_improves_real_cut_alignment_with_fixed_duration_and_sources():
    from services.music_alignment import retime_visual_cuts
    ops=_visual_montage()
    original=[(o["payload"]["asset_id"],o["payload"]["source_start"],o["payload"]["source_duration"]) for o in ops]
    report=retime_visual_cuts(ops,[.5*i for i in range(1,17)],music_start_tick=0,
                            duration_ticks=6000,ticks_per_second=1000)
    # First clip requires 1.05x speed; the second requires .95x.
    assert report["status"]=="retimed_visual_cuts"
    assert report["matched_cuts"]==2 and report["retimed_cuts"]==1
    assert [o["payload"]["timeline_start"] for o in ops]==[0,2000,4000]
    assert all(.95<=o["payload"].get("playback_rate",1)<=1.05 for o in ops)
    assert [(o["payload"]["asset_id"],o["payload"]["source_start"],o["payload"]["source_duration"]) for o in ops]==original
    assert sum(o["payload"]["duration"] for o in ops)==6000


@pytest.mark.parametrize("conflict",["speech","captions","preserve","transition","gap","existing_speed"])
def test_visual_beat_retime_refuses_complex_or_protected_timelines(conflict):
    import copy
    from services.music_alignment import retime_visual_cuts
    ops=_visual_montage()
    p=ops[0]["payload"]
    if conflict=="speech":p["metadata"]["source_kind"]="transcript"
    if conflict=="captions":ops.append({"operation":"add_caption","payload":{}})
    if conflict=="preserve":p["metadata"]["preserve_all_source"]=True
    if conflict=="transition":p["transition_in"]={"kind":"fade","duration":100}
    if conflict=="gap":ops[1]["payload"]["timeline_start"]+=100
    if conflict=="existing_speed":p["playback_rate"]=1.02
    before=copy.deepcopy(ops)
    assert retime_visual_cuts(ops,[.5*i for i in range(1,17)],music_start_tick=0,
                              duration_ticks=6000,ticks_per_second=1000)["status"]=="ineligible_visual_timeline"
    assert ops==before


def test_visual_retiming_requires_explicit_compatible_request():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        CreateAIEditPlanRequest(music_asset_id="m",music_beat_sync=True,music_retime_visuals=True)
    body=CreateAIEditPlanRequest(music_asset_id="m",music_beat_sync=True,music_retime_visuals=True,
        include_captions=False,output_languages={"original_audio":"mute"})
    assert body.music_retime_visuals
    assert not apply_brief(body,'{"objective":"No music","use_selected_music":false}').music_retime_visuals
    assert not apply_brief(body,'{"objective":"No beat matching","music_beat_sync":false}').music_retime_visuals


def test_alignment_with_explicit_visual_retiming_passes_independent_compliance():
    from services.instruction_compliance import inspect_requirements
    ops=_visual_montage()
    # A track exactly as long as the montage cannot shift its source offset.
    tick,report=asyncio.run(align_music({"duration_sec":6},ops,start_tick=0,
        duration_ticks=6000,ticks_per_second=1000,onsets=[.5*i for i in range(1,13)],retime_visuals=True))
    assert tick==0 and report["visual_retiming"]["status"]=="retimed_visual_cuts"
    assert report["matched_cuts"]==2
    for op in ops:
        op["payload"]["volume"]=0.
    ops.append({"operation":"add_music_bed","payload":{"asset_id":"m","timeline_start":0,"duration":6000,
        "source_start":tick,"source_duration":6000,"metadata":{"music_alignment":report}}})
    body=CreateAIEditPlanRequest(target_duration_sec=6,exact_duration=True,exact_cut_count=2,music_asset_id="m",
        music_beat_sync=True,music_retime_visuals=True,include_captions=False,output_languages={"original_audio":"mute"})
    assert inspect_requirements(operations=ops,body=body,ticks_per_second=1000)["status"]=="passed"
    unauthorized=body.model_copy(update={"music_retime_visuals":False})
    assert inspect_requirements(operations=ops,body=unauthorized,ticks_per_second=1000)["status"]=="failed"


def test_single_cut_can_match_reliably_measured_music_without_retiming():
    start,report=optimize_music_start([1.2],[.5*i for i in range(1,13)],
                                    start=0,duration=4,available=6)
    assert start==pytest.approx(.3)
    assert report["matched_cuts"]==report["total_cuts"]==1
    assert report["status"]=="measured_onset_alignment"


def test_one_transient_never_certifies_two_adjacent_cuts():
    from services.music_alignment import count_distinct_onset_matches
    assert count_distinct_onset_matches([.95,1.05],[1.],.075)==1
    assert count_distinct_onset_matches([.95,1.05],[.94,1.04],.075)==2
    assert count_distinct_onset_matches([1.,2.],[1.,1.,2.],.075)==2
