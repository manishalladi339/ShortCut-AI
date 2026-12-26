import pytest
from fastapi import HTTPException
from models.ai_plan import CreateAIEditPlanRequest
from services.preserve_source import compose_preserved_sources
from services.instruction_compliance import inspect_requirements


def fixture():
    assets=[{"id":"b","kind":"video","duration_sec":7,"created_at":"2","processing_status":"ready"},
            {"id":"a","kind":"video","duration_sec":8,"created_at":"1","processing_status":"ready"}]
    records={"a":{"id":"ra","words":[{"start":1,"end":2,"text":"Salt"}],"language":"en"},
             "b":{"id":"rb","visual_observations":[{"description":"Mix"}]}}
    state={"active_sequence_id":"s","sequences":[{"id":"s","timebase":{"numerator":1000,"denominator":1},
           "tracks":[{"id":"v","kind":"video","clips":[]}]}]}
    return assets,records,state


def test_preserve_every_source_in_import_order_without_selection_or_reframe():
    a,r,s=fixture()
    candidates,ops,body=compose_preserved_sources(assets=a,records=r,state=s,
        body=CreateAIEditPlanRequest(preserve_all_source=True))
    clips=[o["payload"] for o in ops if o["operation"]=="add_clip"]
    assert [(c["asset_id"],c["timeline_start"],c["source_start"],c["source_duration"]) for c in clips]==[
        ("a",0,0,8000),("b",8000,0,7000)]
    assert [o["payload"]["text"] for o in ops if o["operation"]=="add_caption"]==["Salt"]
    assert not body.smart_reframe and not body.remove_dead_air and body.target_duration_sec==15
    assert inspect_requirements(operations=ops,body=body,ticks_per_second=1000)["status"]=="passed"


def test_explicit_shorter_duration_cannot_override_no_omissions():
    a,r,s=fixture()
    with pytest.raises(HTTPException,match="Keeping every recorded step"):
        compose_preserved_sources(assets=a,records=r,state=s,
            body=CreateAIEditPlanRequest(preserve_all_source=True,duration_explicit=True,target_duration_sec=10))


def test_missing_source_analysis_is_not_silently_omitted():
    a,r,s=fixture()
    del r["b"]
    with pytest.raises(HTTPException,match="Analyze every original source"):
        compose_preserved_sources(assets=a,records=r,state=s,body=CreateAIEditPlanRequest(preserve_all_source=True))
