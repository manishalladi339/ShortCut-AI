import asyncio
import copy

import pytest
from fastapi import HTTPException

from models.ai_plan import OutputLanguagePreferences, CreateAIEditPlanRequest
from services import narration_alignment as alignment, output_languages
from services.plan_review import select_reviewed_operations, PlanReviewError


WORDS = [
    {"word": "Add", "start": .2, "end": .5},
    {"word": "salt.", "start": .6, "end": 1.2},
    {"word": "Mix", "start": 2.4, "end": 2.8},
    {"word": "well.", "start": 2.9, "end": 3.4},
]
CLIP = {"sequence_id": "s", "asset_id": "voice", "timeline_start": 1000,
        "source_start": 0, "source_duration": 4000, "duration": 3200, "playback_rate": 1.25}


def test_measured_gaps_and_playback_speed():
    cues = alignment.timed_cues(alignment.validate_words(WORDS, 4), CLIP, 1000)
    assert cues == [
        {"start": 1160, "duration": 800, "text": "Add salt."},
        {"start": 2920, "duration": 800, "text": "Mix well."},
    ]
    assert cues[1]["start"] > cues[0]["start"] + cues[0]["duration"]
    word_cues = alignment.timed_cues(WORDS, CLIP, 1000, "word")
    assert len(word_cues) == 4
    assert word_cues[0] == {"start": 1160, "duration": 240, "text": "Add"}


@pytest.mark.parametrize("rows", [
    [], [{"word": "bad", "start": 1, "end": 0}],
    [{"word": "bad", "start": 0, "end": 100}],
    [{"word": "bad", "start": float("nan"), "end": 1}],
    [{"word": "first", "start": 0, "end": 2}, {"word": "second", "start": 1, "end": 3}],
])
def test_invalid_timestamps_rejected(rows):
    with pytest.raises(ValueError):
        alignment.validate_words(rows, 4)


def test_language_defaults_are_independent():
    request = CreateAIEditPlanRequest(locale="te")
    assert request.output_languages.caption_source == "auto"
    assert request.output_languages.caption_granularity == "phrase"
    assert request.output_languages.caption_language == "original"


def test_narration_translation_preserves_timing_and_does_not_call_speech_provider(monkeypatch):
    async def words(*args):
        return WORDS
    async def translate(**kwargs):
        assert kwargs["payload"]["caption_language"] == "Telugu"
        assert kwargs["payload"]["captions"][0]["text"] == "Add salt."
        return {"captions": ["ఉప్పు వేయండి.", "బాగా కలపండి."], "overlay": "", "narration": "", "key": "translated"}
    monkeypatch.setattr(alignment, "aligned_words", words)
    monkeypatch.setattr(alignment, "localized_copy", translate)
    plan = {"user_id": "u", "project_id": "p", "operations": [],
            "output_copy": {"narration": "Add salt. Mix well."}}
    prefs = OutputLanguagePreferences(voiceover_language="en", caption_language="te")
    asyncio.run(alignment.prepare_narration_captions(plan, {"id": "s"}, prefs,
                {"id": "voice"}, CLIP, 1000))
    cues = [op["payload"] for op in plan["operations"]]
    assert [c["text"] for c in cues] == ["ఉప్పు వేయండి.", "బాగా కలపండి."]
    assert [(c["start"], c["duration"]) for c in cues] == [(1160, 800), (2920, 800)]
    assert cues[0]["style"]["original_text"] == "Add salt."
    assert cues[0]["style"]["narration_asset_id"] == "voice"
    assert cues[0]["style"]["narration_relative_start"] == 160
    assert plan["narration_caption_copy_key"] == "translated"


def test_voiceover_without_source_speech_uses_narration_subtitles(monkeypatch):
    from services import voiceover
    monkeypatch.setattr(alignment, "ensure_alignment_available", lambda: None)
    monkeypatch.setattr(output_languages.settings, "VOICEOVER_ENABLED", True)
    monkeypatch.setattr(output_languages.settings, "OPENAI_API_KEY", "mock-not-a-real-key")
    async def fake_copy(**kwargs):
        assert kwargs["payload"]["captions"] == []
        return {"captions": [], "overlay": "", "narration": "Add salt. Mix well.", "key": "script"}
    async def fake_voice(plan, sequence, prefs, end, tps):
        plan["operations"].append({"operation": "add_voiceover", "payload": copy.deepcopy(CLIP)})
        return {"id": "voice"}, copy.deepcopy(CLIP)
    async def fake_words(*args):
        return WORDS
    monkeypatch.setattr(output_languages, "localized_copy", fake_copy)
    monkeypatch.setattr(voiceover, "add_voiceover_to_plan", fake_voice)
    monkeypatch.setattr(alignment, "aligned_words", fake_words)
    state = {"active_sequence_id": "s", "sequences": [
        {"id": "s", "timebase": {"numerator": 1000, "denominator": 1}}]}
    plan = {"user_id": "u", "project_id": "p", "operations": [
        {"operation": "add_clip", "payload": {"timeline_start": 0, "duration": 10000}}]}
    asyncio.run(output_languages.prepare_output_languages(plan, state,
        OutputLanguagePreferences(voiceover_language="en", caption_language="en")))
    assert len([op for op in plan["operations"] if op["operation"] == "add_caption"]) == 2


def test_narration_subtitles_cannot_be_selected_without_voice():
    from services.voiceover import DISCLOSURE
    ops = [{"id": "story", "operation": "add_clip", "payload": {"sequence_id":"s"}},
           {"id": "voice", "operation": "add_voiceover", "payload": {
               "asset_id": "asset", "sequence_id":"s", "timeline_start":0,
               "metadata":{"output_language":"en"}}},
           {"id": "disclosure", "operation": "add_caption", "payload": {
               "sequence_id":"s", "start":0, "duration":3000, "text":DISCLOSURE["en"],
               "style":{"source":"voiceover_disclosure","output_language":"en","vertical_position":"voiceover_label"}}},
           {"id": "cue", "operation": "add_caption", "payload": {
               "sequence_id":"s",
               "style": {"source": "narration_transcript", "narration_asset_id": "asset"}}}]
    with pytest.raises(PlanReviewError):
        select_reviewed_operations(ops, ["story", "cue"])
    with pytest.raises(PlanReviewError):
        select_reviewed_operations(ops, ["story", "voice", "cue"])
    selected, _, _ = select_reviewed_operations(ops, ["story", "voice", "disclosure", "cue"])
    assert selected == ops


def test_same_language_narration_no_translation_call(monkeypatch):
    async def words(*args):
        return WORDS
    async def fail(**kwargs):
        raise AssertionError("A same-language caption must not use paid translation")
    monkeypatch.setattr(alignment, "aligned_words", words)
    monkeypatch.setattr(alignment, "localized_copy", fail)
    plan = {"operations": [], "output_copy": {"narration": "Add salt. Mix well."}}
    asyncio.run(alignment.prepare_narration_captions(plan, {"id":"s"},
        OutputLanguagePreferences(voiceover_language="en", caption_language="en"),
        {"id":"voice"}, CLIP, 1000))
    assert plan["operations"][0]["payload"]["text"] == "Add salt."


def test_cached_timestamps_do_not_run_model(monkeypatch):
    asset = {"id":"voice", "user_id":"u", "project_id":"p", "duration_sec":4,
             "size_bytes":200, "storage_key":"key"}
    key = alignment.alignment_key(asset, "Add salt. Mix well.", "en")
    class Assets:
        async def find_one(self, *args):
            return {"media_metadata": {"narration_alignment": {"key":key, "words":WORDS}}}
    class DB:
        assets = Assets()
    monkeypatch.setattr(alignment, "get_db", lambda: DB())
    def fail():
        raise AssertionError("Cache should avoid model loading")
    monkeypatch.setattr(alignment, "ensure_alignment_available", fail)
    assert asyncio.run(alignment.aligned_words(asset, "Add salt. Mix well.", "en")) == WORDS
