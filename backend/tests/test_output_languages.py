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
