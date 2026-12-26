import pytest
from fastapi import HTTPException
from models.ai_plan import CreateAIEditPlanRequest
from services.creation_intent import apply_brief
from services.ai_meter import estimated_cost_usd


def test_duration_and_flags_override_defaults():
    body = CreateAIEditPlanRequest(objective="30 sec lo captions vaddu", locale="te")
    result = apply_brief(body, '{"objective":"Create a short reel without captions","target_duration_sec":30,"include_captions":false}')
    assert result.target_duration_sec == 30
    assert not result.include_captions
    assert result.smart_reframe


def test_vague_brief_keeps_defaults():
    body = CreateAIEditPlanRequest(objective="make it nice", locale="en")
    result = apply_brief(body, '{"objective":"Improve pacing and presentation","target_duration_sec":null}')
    assert result.target_duration_sec == 45


@pytest.mark.parametrize("data", ['not json', '{"objective":"x","target_duration_sec":99999}', '{"objective":"x","include_captions":"false"}', '{"clarification":"Which clip?"}'])
def test_invalid_or_ambiguous_brief_does_not_execute(data):
    with pytest.raises(HTTPException):
        apply_brief(CreateAIEditPlanRequest(locale="en"), data)


def test_usage_estimate():
    assert estimated_cost_usd("gpt-6.1-terra", {"prompt_tokens":1000,"completion_tokens":200}) == pytest.approx(.002)
    assert estimated_cost_usd("whisper-1", {}, 60) == pytest.approx(.006)
    assert estimated_cost_usd("unknown", {}) is None


def test_blank_creator_brief_requests_content_aware_defaults():
    from services.creation_intent import creator_brief
    body=CreateAIEditPlanRequest(locale="te")
    assert "observed silent procedural steps" in creator_brief(body)
    assert "Telugu" not in creator_brief(body)
    assert body.output_languages.caption_language=="original"
    assert creator_brief(CreateAIEditPlanRequest(objective="Keep my original voice"))=="Keep my original voice"


def test_exact_duration_and_cut_count_structured():
    import json
    body=CreateAIEditPlanRequest(locale="en",objective="Exactly 30 seconds and ten cuts")
    parsed=apply_brief(body,json.dumps({"objective":"Thirty seconds, ten cuts",
        "target_duration_sec":30,"exact_duration":True,"exact_cut_count":10}))
    assert parsed.exact_duration and parsed.exact_cut_count==10
    assert parsed.max_clips==11 and parsed.reel_count==1
