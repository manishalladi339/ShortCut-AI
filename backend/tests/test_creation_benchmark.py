import json
from pathlib import Path
import pytest
from fastapi import HTTPException
from models.ai_plan import CreateAIEditPlanRequest
from services.creation_intent import apply_brief
from services.creation_benchmark import score_case, score_benchmark
from services.edit_intent_language import parse_interpretation
from services.output_languages import validate_copy

CASES=json.loads((Path(__file__).resolve().parents[1]/"benchmarks"/"creation_intent_cases.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case",CASES,ids=lambda case:case["id"])
def test_expected_structured_fixture_satisfies_contract(case):
    # This is a fixture sanity check, not a live model evaluation.
    if case.get("expected_error"):
        response={"clarification":"Please clarify the unsupported request."}
    else:
        response={"objective":"Grounded editing request"}
        for path,value in case["expected"].items():
            if "." in path:
                parent,key=path.split(".")
                response.setdefault(parent,{})[key]=value
            else:
                response[path]=value
    assert score_case(case,response)["status"]=="passed"


def test_benchmark_never_counts_missing_predictions_as_passes():
    result=score_benchmark(CASES,{"en-1":{"objective":"Edit","target_duration_sec":20,"include_captions":True}})
    assert result["failed"]==1 and result["passed"]==0
    assert result["not_run"]==len(CASES)-1
    assert score_benchmark(CASES,{})["pass_rate"] is None


@pytest.mark.parametrize("content",[
    '{"objective":"Edit","include_captions":false,"include_captions":true}',
    '{"objective":"Edit","unknown_operation":"delete_all"}',
    '{"objective":"Edit","target_duration_sec":NaN}',
    '{"objective":"Edit","clarification":123}',
    '{"objective":"Edit","output_languages":{"caption_language":"te","caption_language":"en"}}',
])
def test_model_boundary_rejects_ambiguous_json(content):
    with pytest.raises(HTTPException):
        apply_brief(CreateAIEditPlanRequest(),content)


def test_other_model_boundaries_reject_duplicate_fields():
    with pytest.raises(ValueError):
        parse_interpretation('{"instruction":"Keep captions","instruction":"Remove captions","interpretation":"OK"}')
    with pytest.raises(ValueError):
        validate_copy('{"captions":["one"],"captions":["different"]}',1,False)
