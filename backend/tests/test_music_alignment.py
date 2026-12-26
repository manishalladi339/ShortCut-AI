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


@pytest.mark.asyncio
async def test_alignment_keeps_video_operations_unchanged():
    ops=[{"operation":"add_clip","payload":{"timeline_start":t,"duration":1000}}
         for t in (0,1200,2200,3200)]
    before=repr(ops)
    tick,report=await align_music({"duration_sec":8},ops,start_tick=0,duration_ticks=5000,
                                  ticks_per_second=1000,onsets=[.5*i for i in range(1,17)])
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
