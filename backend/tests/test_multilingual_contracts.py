"""No-credit multilingual contracts; fixtures are human-authored, not live model results."""
import json
import unicodedata
import pytest
from models.ai_plan import CreateAIEditPlanRequest
from services.creation_intent import apply_brief
from services.multilingual_text import normalized_tokens, hook_hits, complete_sentence
from services.highlight_scoring import heuristic_highlight_score
from services.output_languages import LANGUAGES, validate_requested_script, translated_caption
from services.speech_quality import verified_source_cues
from services.caption_rendering import _caption_font

FIXTURES = [
    ("en","Why","Add salt and stir well.","Arial"),
    ("hi","क्यों","नमक डालें और अच्छी तरह मिलाएं।","Noto Sans Devanagari"),
    ("te","ఎందుకు","ఉప్పు వేసి బాగా కలపండి.","Noto Sans Telugu"),
    ("ta","ஏன்","உப்பு சேர்த்து நன்றாக கலக்கவும்.","Noto Sans Tamil"),
    ("kn","ಯಾಕೆ","ಉಪ್ಪು ಹಾಕಿ ಚೆನ್ನಾಗಿ ಕಲಸಿ.","Noto Sans Kannada"),
    ("ml","എന്തുകൊണ്ട്","ഉപ്പ് ചേർത്ത് നന്നായി ഇളക്കുക.","Noto Sans Malayalam"),
]


@pytest.mark.parametrize("locale",list(LANGUAGES))
@pytest.mark.parametrize("output,hook,text,font",FIXTURES)
def test_all_interface_output_language_pairs(locale,output,hook,text,font):
    body=CreateAIEditPlanRequest(locale=locale,objective="Keep original audio")
    parsed=apply_brief(body,json.dumps({"objective":"Keep original audio",
        "output_languages":{"caption_language":output,"original_audio":"preserve"}},ensure_ascii=False))
    assert parsed.locale==locale
    assert parsed.output_languages.caption_language==output
    assert parsed.output_languages.original_audio=="preserve"
    cue={"text":"Add salt and stir well.","start":100,"duration":2000,"style":{}}
    translated=translated_caption(cue,text,output)
    assert translated["text"]==text and translated["start"]==100 and translated["duration"]==2000
    assert translated["style"]["original_text"]==cue["text"]
    assert translated["style"]["output_language"]==output
    validate_requested_script(text,LANGUAGES[output])
    assert _caption_font(text)==font


@pytest.mark.parametrize("code,hook,text,font",FIXTURES)
def test_regional_hook_and_measured_caption_contract(code,hook,text,font):
    line=hook+"? "+text
    assert hook_hits(line)
    assert complete_sentence(line)
    score,reasons=heuristic_highlight_score({"start":0,"end":8,"text":line},asset_duration_sec=None)
    assert any("hook language" in reason for reason in reasons)
    words=[{"start":i*.4,"end":i*.4+.3,"text":w} for i,w in enumerate(line.split())]
    cues=verified_source_cues(record={"words":words},source_ranges=[{"start":0,"end":8}],
                              timeline_start=0,ticks_per_second=1000)
    assert " ".join(c["text"] for c in cues)==line


@pytest.mark.parametrize("code",["hi","te","ta","kn","ml"])
def test_untranslated_sentence_is_not_accepted_as_regional_subtitle(code):
    with pytest.raises(ValueError):
        validate_requested_script("This is a complete English sentence.",LANGUAGES[code])
    validate_requested_script("iPhone 2026",LANGUAGES[code])


@pytest.mark.parametrize("value",["తెలుగు","தமிழ்","हिन्दी","ಕನ್ನಡ","മലയാളം","café"])
def test_combining_marks_and_canonical_equivalence(value):
    assert normalized_tokens(value)==normalized_tokens(unicodedata.normalize("NFD",value))
    assert len(normalized_tokens(value))==1


def test_hook_matches_whole_words_not_substrings():
    assert not hook_hits("showcase butter")
    assert hook_hits("enduku captions vaddu?")=={"enduku"}
