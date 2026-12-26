import json
import pytest
from models.ai_plan import CreateAIEditPlanRequest, OutputLanguagePreferences
from services.creation_intent import apply_brief
from services.output_languages import validate_copy, translated_caption, original_caption
from fastapi import HTTPException


def test_locale_does_not_set_output_language():
    body = CreateAIEditPlanRequest(locale="te")
    assert body.output_languages.caption_language == "original"
    assert body.output_languages.voiceover_language is None
    assert body.output_languages.overlay_language is None
    parsed = apply_brief(body, json.dumps({"objective": "make a cooking video",
        "output_languages": {"caption_language": "hi", "voiceover_language": "en", "overlay_language": "ta"}}))
    assert parsed.locale == "te"
    assert parsed.output_languages.caption_language == "hi"
    assert parsed.output_languages.voiceover_language == "en"
    assert parsed.output_languages.overlay_language == "ta"


def test_translation_preserves_timing_and_original():
    cue = {"text": "Add salt", "start": 10, "duration": 100, "style": {"preset": "social"}}
    translated = translated_caption(cue, "ఉప్పు వేయండి", "te")
    assert translated["start"] == 10 and translated["duration"] == 100
    assert original_caption(translated) == "Add salt"
    assert original_caption(translated_caption(translated, "नमक डालें", "hi")) == "Add salt"
    assert cue["text"] == "Add salt"


def test_invalid_copy_and_language_rejected():
    with pytest.raises(ValueError):
        validate_copy('{"captions":["one"]}', 2, False)
    with pytest.raises(ValueError):
        validate_copy('{"captions":[],"overlay":""}', 0, True)
    with pytest.raises(HTTPException):
        apply_brief(CreateAIEditPlanRequest(locale="te"), json.dumps({"objective": "edit",
            "output_languages": {"caption_language": "invented"}}))


def test_script_validation_rejects_obvious_wrong_script():
    from services.output_languages import validate_requested_script
    validate_requested_script("వంట సిద్ధం", "Telugu")
    validate_requested_script("AI 2026", "Telugu")
    with pytest.raises(ValueError):
        validate_requested_script("தமிழ் சமையல்", "Telugu")


def test_voiceover_duration_and_transcript_guard():
    from services.voiceover import timing, transcript_matches
    assert timing(12, 15000, 1000) == (12000, 12000, 1)
    assert timing(11, 10000, 1000) == (11000, 10000, 1.1)
    with pytest.raises(ValueError):
        timing(30, 10000, 1000)
    assert transcript_matches("ఉప్పు వేయండి!", "ఉప్పు వేయండి.")
    assert not transcript_matches("Add salt to the rice.", "Please subscribe to my channel.")
    assert not transcript_matches("Hello", "")


def test_prepare_independent_output_languages(monkeypatch):
    import asyncio
    from services import output_languages
    calls = []
    async def fake_copy(**kwargs):
        calls.append(kwargs["payload"])
        return {"captions": ["नमक डालें"], "overlay": "சுவையான உணவு", "narration": "", "key": "mock"}
    monkeypatch.setattr(output_languages, "localized_copy", fake_copy)
    state = {"active_sequence_id": "s", "sequences": [{"id": "s", "timebase": {"numerator": 1000, "denominator": 1}}]}
    plan = {"user_id": "u", "project_id": "p", "operations": [
        {"operation": "add_clip", "payload": {"timeline_start": 0, "duration": 10000, "volume": .9}},
        {"operation": "add_caption", "payload": {"text": "Add salt", "start": 0, "duration": 2000,
                                                  "style": {"source": "transcript"}}},
    ]}
    prefs = OutputLanguagePreferences(caption_language="hi", overlay_language="ta", overlay_request="opening title")
    asyncio.run(output_languages.prepare_output_languages(plan, state, prefs))
    assert calls[0]["caption_language"] == "Hindi"
    assert calls[0]["overlay_language"] == "Tamil"
    assert plan["operations"][0]["payload"]["volume"] == .9
    assert plan["operations"][1]["payload"]["text"] == "नमक डालें"
    assert plan["operations"][1]["payload"]["duration"] == 2000
    assert plan["operations"][2]["payload"]["text"] == "சுவையான உணவு"
    assert all(op["id"] for op in plan["operations"])


def test_caption_revision_does_not_translate_generated_title(monkeypatch):
    import asyncio
    from services import output_languages
    async def fake_copy(**kwargs):
        assert kwargs["payload"]["captions"] == [{"text": "Add salt", "seconds": 2}]
        return {"captions": ["ఉప్పు వేయండి"], "overlay": "", "narration": "", "key": "revision"}
    monkeypatch.setattr(output_languages, "localized_copy", fake_copy)
    state = {"active_sequence_id": "s", "sequences": [{"id": "s", "timebase": {"numerator": 1000, "denominator": 1},
        "captions": [
            {"id": "a", "text": "नमक डालें", "duration": 2000, "style": {"original_text": "Add salt"}},
            {"id": "b", "text": "Cooking", "duration": 2000, "style": {"source": "generated_overlay"}},
        ]}]}
    intents, operations, cache = asyncio.run(output_languages.caption_language_revision(
        user_id="u", project_id="p", state=state, instruction="translate captions to te"))
    assert intents == ["translate_captions"]
    assert len(operations) == 1 and operations[0]["payload"]["caption_id"] == "a"
    assert operations[0]["payload"]["text"] == "ఉప్పు వేయండి"
    assert cache["output_copy_key"] == "revision"


def test_exact_title_does_not_require_model_to_rewrite_it(monkeypatch):
    import asyncio
    from services import output_languages
    async def fail_copy(**kwargs):
        raise AssertionError("Exact title alone does not require generated copy")
    monkeypatch.setattr(output_languages,"localized_copy",fail_copy)
    original="అమ్మ చేతి వంట"
    body=CreateAIEditPlanRequest(locale="te",objective="Show the exact title '"+original+"' in Telugu.")
    prefs=apply_brief(body,json.dumps({"objective":"Show title","output_languages":{
        "overlay_language":"te","overlay_request":"opening title","overlay_text":original}})).output_languages
    state={"active_sequence_id":"s","sequences":[{"id":"s","timebase":{"numerator":1000,"denominator":1}}]}
    plan={"user_id":"u","project_id":"p","operations":[
        {"operation":"add_clip","payload":{"timeline_start":0,"duration":10000,"volume":1}}]}
    asyncio.run(output_languages.prepare_output_languages(plan,state,prefs))
    assert plan["operations"][-1]["payload"]["text"]==original
    with pytest.raises(HTTPException):
        apply_brief(body,json.dumps({"objective":"Show title","output_languages":{
            "overlay_language":"te","overlay_request":"opening title","overlay_text":"invented"}}))


def test_source_word_mode_same_language_without_translation(monkeypatch):
    import asyncio
    from services import output_languages
    async def fail_copy(**kwargs):
        raise AssertionError("Same-language word mode must not translate")
    monkeypatch.setattr(output_languages,"localized_copy",fail_copy)
    state={"active_sequence_id":"s","sequences":[{"id":"s","timebase":{"numerator":1000,"denominator":1}}]}
    plan={"user_id":"u","project_id":"p","operations":[
        {"operation":"add_clip","payload":{"timeline_start":0,"duration":10000,"volume":1}},
        {"operation":"add_caption","payload":{"start":0,"duration":500,"text":"ఉప్పు","style":{
            "source":"transcript","timing_quality":"provider_word_timestamps","caption_granularity":"word","original_language":"te"}}}]}
    asyncio.run(output_languages.prepare_output_languages(plan,state,
        OutputLanguagePreferences(caption_language="te",caption_granularity="word")))
    assert plan["operations"][1]["payload"]["text"]=="ఉప్పు"
    with pytest.raises(HTTPException):
        asyncio.run(output_languages.prepare_output_languages(plan,state,
            OutputLanguagePreferences(caption_language="hi",caption_granularity="word")))


def test_scoped_translation_only_changes_fully_contained_cues(monkeypatch):
    import asyncio
    from services import output_languages
    from services.constrained_editing import apply_constrained_operations
    async def fake_copy(**kwargs):
        assert kwargs["payload"]["captions"]==[{"text":"Add salt","seconds":2}]
        return {"captions":["नमक डालें"],"overlay":"","narration":"","key":"mock"}
    monkeypatch.setattr(output_languages,"localized_copy",fake_copy)
    state={"project_id":"p","user_id":"u","version":1,"created_at":"2026-12-26","updated_at":"2026-12-26",
        "active_sequence_id":"s","sequences":[{"id":"s","name":"Main","timebase":{"numerator":1000,"denominator":1},
        "captions":[{"id":"a","start":1000,"duration":2000,"text":"Add salt"},
                    {"id":"b","start":4000,"duration":2000,"text":"Crossing"},
                    {"id":"c","start":7000,"duration":1000,"text":"Later"}]}]}
    _,ops,_=asyncio.run(output_languages.caption_language_revision(user_id="u",project_id="p",
        state=state,instruction="translate captions to hi from 0 to 5 seconds"))
    assert [op["payload"]["caption_id"] for op in ops]==["a"]
    changed=apply_constrained_operations(state=state,operations=ops)
    assert [(c["text"],c["start"],c["duration"]) for c in changed["sequences"][0]["captions"]]==[
        ("नमक डालें",1000,2000),("Crossing",4000,2000),("Later",7000,1000)]
