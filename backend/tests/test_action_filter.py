import asyncio
import json
from pathlib import Path

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from models.ai_plan import CreateAIEditPlanRequest
from services import action_filter
from services.creation_intent import apply_brief
from services.instruction_compliance import inspect_requirements


def test_action_interpretation_is_explicit_and_validates_conflicting_modes():
    parsed=apply_brief(CreateAIEditPlanRequest(locale="te"),json.dumps({
        "objective":"Show only onion chopping","required_visual_action":"chopping onions"}))
    assert parsed.required_visual_action=="chopping onions"
    for extra in ({"reel_count":2},{"preserve_all_source":True},{"include_speakers":["A"]}):
        with pytest.raises(ValidationError):
            CreateAIEditPlanRequest(required_visual_action="chopping onions",**extra)
    assert CreateAIEditPlanRequest().required_visual_action is None


def test_strict_action_labels_reject_unknown_missing_duplicate_or_boolean_ids():
    assert action_filter.validate_labels('{"observations":[{"id":1,"match":"yes"},{"id":2,"match":"uncertain"}]}',{1,2})=={1:"yes",2:"uncertain"}
    for raw in ('{"observations":[{"id":1,"match":"yes"}]}',
                '{"observations":[{"id":1,"match":"yes"},{"id":1,"match":"no"}]}',
                '{"observations":[{"id":1,"match":"probably"},{"id":2,"match":"yes"}]}',
                '{"observations":[{"id":true,"match":"yes"},{"id":2,"match":"yes"}]}'):
        with pytest.raises(ValueError):action_filter.validate_labels(raw,{1,2})


def test_uncertain_negative_and_scene_cut_break_positive_action_ranges():
    times=list(range(9))
    labels={i:"yes" for i in range(9)}
    labels[3]="uncertain"
    labels[7]="no"
    assert action_filter.positive_ranges(times,labels,[{"start":5.5}])==[
        {"start":0,"end":2},{"start":4,"end":5}]
    assert action_filter.positive_ranges([0,4],{0:"yes",1:"yes"},[])==[]
    assert action_filter.positive_ranges([0,1,2],{0:"yes",2:"yes"},[])==[]


def test_action_candidate_path_does_not_select_nonmatching_footage(monkeypatch):
    body=CreateAIEditPlanRequest(required_visual_action="chopping onions",target_duration_sec=10,
                                 min_clip_sec=2,max_clip_sec=4)
    record={"id":"analysis","asset_id":"source","scenes":[]}
    asset={"id":"source","kind":"video","duration_sec":9,"storage_key":"owned"}
    def extract(asset,directory,times):
        return [(i,t,Path(directory)/str(i)) for i,t in enumerate(times)]
    async def classify(frames,action):
        assert action=="chopping onions"
        return {i:"yes" if 2<=time<=5 else "no" for i,time,_ in frames}
    monkeypatch.setattr(action_filter,"extract_dense_frames",extract)
    monkeypatch.setattr(action_filter,"classify_action",classify)
    candidates=asyncio.run(action_filter.action_candidates([record],{"source":asset},body,[.1,.2]))
    assert len(candidates)==1 and candidates[0]["start"]==2 and candidates[0]["end"]==5
    assert candidates[0]["strict_action_range"]==[2,5]
    asset["duration_sec"]=120
    with pytest.raises(HTTPException,match=""):
        asyncio.run(action_filter.action_candidates([record],{"source":asset},body,[.1,.2]))


def test_action_compliance_rejects_unverified_or_outside_source_range():
    body=CreateAIEditPlanRequest(required_visual_action="chopping onions",include_captions=False,target_duration_sec=5)
    clip={"timeline_start":0,"duration":5000,"source_start":2000,"source_duration":5000,
          "metadata":{"required_visual_action":"chopping onions","strict_action_range":[2,7]}}
    ops=[{"operation":"add_clip","payload":clip}]
    assert inspect_requirements(operations=ops,body=body,ticks_per_second=1000)["status"]=="passed"
    clip["source_start"]=1000
    assert inspect_requirements(operations=ops,body=body,ticks_per_second=1000)["status"]=="failed"
    clip["source_start"]=2000
    ops.append({"operation":"add_broll_overlay","payload":{"metadata":{}}})
    assert inspect_requirements(operations=ops,body=body,ticks_per_second=1000)["status"]=="failed"
