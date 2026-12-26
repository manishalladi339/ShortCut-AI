"""Tests for safe granular AI-plan review selection."""
import pytest

from services.plan_review import (
    PlanReviewError,
    assign_operation_ids,
    select_reviewed_operations,
)


def _operations():
    return [
        {"id": "p1", "operation": "add_clip", "payload": {}},
        {"id": "p2", "operation": "add_clip", "payload": {}},
        {"id": "b1", "operation": "add_broll_overlay", "payload": {}},
        {"id": "c1", "operation": "add_caption", "payload": {}},
    ]


def test_assign_operation_ids_makes_ids_present_and_unique():
    operations = [
        {"operation": "add_clip", "payload": {}},
        {"operation": "add_caption", "payload": {}},
    ]
    assign_operation_ids(operations)
    ids = [item["id"] for item in operations]
    assert all(ids)
    assert len(set(ids)) == 2


def test_no_review_selection_applies_everything():
    selected, applied, skipped = select_reviewed_operations(
        _operations(),
        None,
    )
    assert len(selected) == 4
    assert applied == ["p1", "p2", "b1", "c1"]
    assert skipped == []


def test_optional_broll_and_caption_can_be_reviewed_individually():
    selected, applied, skipped = select_reviewed_operations(
        _operations(),
        ["p1", "p2", "c1"],
    )
    assert [item["id"] for item in selected] == ["p1", "p2", "c1"]
    assert applied == ["p1", "p2", "c1"]
    assert skipped == ["b1"]


def test_primary_story_cannot_be_partially_selected():
    with pytest.raises(PlanReviewError) as exc:
        select_reviewed_operations(
            _operations(),
            ["p1", "b1"],
        )
    assert exc.value.code == "planner.primary_story_partial_selection"


def test_unknown_operation_id_is_rejected():
    with pytest.raises(PlanReviewError) as exc:
        select_reviewed_operations(
            _operations(),
            ["p1", "p2", "missing"],
        )
    assert exc.value.code == "planner.unknown_operation_selection"


def test_legacy_plan_requires_regeneration_for_granular_review():
    legacy = [{"operation": "add_clip", "payload": {}}]
    with pytest.raises(PlanReviewError) as exc:
        select_reviewed_operations(legacy, ["anything"])
    assert exc.value.code == "planner.plan_not_reviewable"


def test_music_bed_is_optional_during_granular_review():
    operations = _operations() + [
        {"id": "m1", "operation": "add_music_bed", "payload": {}},
    ]
    selected, applied, skipped = select_reviewed_operations(
        operations,
        ["p1", "p2", "b1", "c1"],
    )
    assert [item["id"] for item in selected] == [
        "p1",
        "p2",
        "b1",
        "c1",
    ]
    assert "m1" not in applied
    assert skipped == ["m1"]


def _narrated_plan(volume=1.):
    from services.voiceover import DISCLOSURE
    return [
        {"id":"v","operation":"add_clip","payload":{"sequence_id":"s","volume":volume}},
        {"id":"n","operation":"add_voiceover","payload":{"sequence_id":"s","asset_id":"voice",
            "timeline_start":0,"metadata":{"output_language":"te"}}},
        {"id":"d","operation":"add_caption","payload":{"sequence_id":"s","start":0,"duration":3000,
            "text":DISCLOSURE["te"],"style":{"source":"voiceover_disclosure","output_language":"te",
                "vertical_position":"voiceover_label"}}},
        {"id":"c","operation":"add_caption","payload":{"sequence_id":"s","style":{"source":"narration_transcript",
            "narration_asset_id":"voice"}}},
    ]


def test_review_narration_disclosure_dependency():
    ops=_narrated_plan()
    assert select_reviewed_operations(ops,None)[0]==ops
    assert select_reviewed_operations(ops,["v","n","d"])[1]==["v","n","d"]
    assert select_reviewed_operations(ops,["v"])[1]==["v"]
    for ids in (["v","n"],["v","d"],["v","c"]):
        with pytest.raises(PlanReviewError):
            select_reviewed_operations(ops,ids)
    ops[2]["payload"]["text"]="Other text"
    with pytest.raises(PlanReviewError,match="missing or altered"):
        select_reviewed_operations(ops,None)


def test_review_cannot_omit_voiceover_if_original_audio_was_attenuated():
    ops=_narrated_plan(volume=.25)
    with pytest.raises(PlanReviewError) as exc:
        select_reviewed_operations(ops,["v"])
    assert exc.value.code=="planner.narration_audio_dependency"


def test_review_cannot_use_narration_subtitle_for_a_different_sequence():
    ops=_narrated_plan()
    ops[3]["payload"]["sequence_id"]="other"
    with pytest.raises(PlanReviewError) as exc:
        select_reviewed_operations(ops,None)
    assert exc.value.code=="planner.narration_caption_dependency"
