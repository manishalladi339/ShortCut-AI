import json
import pytest
from models.ai_plan import CreateAIEditPlanRequest
from services.creation_intent import apply_brief
from services.repurpose import candidate_windows, normalize_segments, select_distinct, validate_rank, create_sequence


def test_interpreter_distinguishes_reel_count_from_clip_count():
    body=CreateAIEditPlanRequest(locale="te")
    result=apply_brief(body,json.dumps({"objective":"Pick ten distinct hooks","reel_count":10,"target_duration_sec":45}))
    assert result.reel_count==10 and result.target_duration_sec==45 and result.locale=="te"
    single=apply_brief(body,json.dumps({"objective":"Use ten cuts","reel_count":1}))
    assert single.reel_count==1


def test_rank_rejects_unknown_and_incomplete_ids():
    rows=[{"id":"a"},{"id":"b"}]
    assert validate_rank('{"rankings":[{"id":"a","score":90},{"id":"b","score":50}]}',rows)=={"a":.9,"b":.5}
    for content in ['{"rankings":[{"id":"a","score":90}]}','{"rankings":[{"id":"x","score":90},{"id":"b","score":50}]}',
                    '{"rankings":[{"id":"a","score":101},{"id":"b","score":50}]}']:
        with pytest.raises(ValueError):validate_rank(content,rows)


def test_select_distinct_refuses_overlap_and_duplicate():
    rows=[{"id":"a","start":0,"end":30,"text":"why mistakes happen at work","score":.9},
          {"id":"b","start":10,"end":40,"text":"some different words","score":.8},
          {"id":"c","start":40,"end":70,"text":"why mistakes happen at work","score":.7},
          {"id":"d","start":80,"end":110,"text":"cooking rice needs enough water","score":.6}]
    assert [r["id"] for r in select_distinct(rows,{},10)]==["a","d"]


def test_windows_cover_late_content_and_sequence_uses_real_source_timing():
    rows=[]
    for i in range(30):
        rows.append({"start":i*40,"end":i*40+35,"text":f"Why topic {i} matters. Here is a complete explanation with a practical example about this topic."})
    segments=normalize_segments(rows,1200)
    windows=candidate_windows(segments,35,1200)
    assert any(w["start"]>1000 for w in windows)
    row={**windows[-1],"editorial_score":80}
    seq=create_sequence(row,{"id":"asset","width":1920,"height":1080},{"id":"analysis","timing_quality":"provider_timestamps"},1,10,CreateAIEditPlanRequest())
    clip=seq["tracks"][0]["clips"][0]
    assert clip["asset_id"]=="asset" and clip["source_start"]==round(row["start"]*1000)
    assert clip["timeline_start"]==0 and clip["duration"]==round(row["end"]*1000)-clip["source_start"]
    assert seq["captions"][0]["start"]==0
    assert seq["metadata"]["hook"]==row["hook"]
    assert seq["metadata"]["requested_count"]==10


def test_distinct_selection_recovers_two_adjacent_reels_blocked_by_best_window():
    candidates=[
        {"id":"middle","start":15,"end":45,"text":"a compelling story with a surprise ending","score":.99},
        {"id":"left","start":0,"end":30,"text":"how chefs prepare fresh seasonal vegetables","score":.80},
        {"id":"right","start":30,"end":60,"text":"why consistent exercise improves your endurance","score":.70},
    ]
    assert [r["id"] for r in select_distinct(candidates,{},1)]==["middle"]
    assert [r["id"] for r in select_distinct(candidates,{},2)]==["left","right"]


@pytest.mark.parametrize("count", [1, 2, 10])
def test_reel_count_within_beta_limit(count):
    body = CreateAIEditPlanRequest(reel_count=count)
    assert body.reel_count == count
    interpreted = apply_brief(body, json.dumps({"objective": "Separate reels", "reel_count": count}))
    assert interpreted.reel_count == count


@pytest.mark.parametrize("count", [11, 20])
def test_reel_count_above_beta_limit_rejected(count):
    from fastapi import HTTPException
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        CreateAIEditPlanRequest(reel_count=count)
    with pytest.raises(HTTPException) as error:
        apply_brief(CreateAIEditPlanRequest(), json.dumps({"objective": "Separate reels", "reel_count": count}))
    assert error.value.status_code == 422
    assert error.value.detail["error"]["code"] == "repurpose.reel_limit"



def test_repurpose_uses_shared_speech_captions_and_silence_removal():
    row = {"start":0,"end":12,"hook":"First point.","text":"First point. Second point.",
           "editorial_score":80,"segments":[{"start":0,"end":3,"text":"First point."},
                                            {"start":8,"end":12,"text":"Second point."}]}
    record = {"id":"analysis","segments":row["segments"],"silences":[{"start":3,"end":8}],
              "words":[{"start":0,"end":1,"text":"First"},{"start":1,"end":2,"text":"point."},
                       {"start":8,"end":9,"text":"Second"},{"start":9,"end":10,"text":"point."}]}
    seq = create_sequence(row,{"id":"asset","width":1920,"height":1080},record,1,2,
                          CreateAIEditPlanRequest(smart_reframe=False))
    clips = seq["tracks"][0]["clips"]
    assert len(clips) == 2
    assert clips[1]["timeline_start"] == clips[0]["duration"]
    assert sum(c["duration"] for c in clips) < 12000
    assert " ".join(c["text"] for c in seq["captions"]) == "First point. Second point."
    assert seq["captions"][1]["start"] < 8000



def test_selection_prefers_best_repeated_message_and_respects_editorial_floor():
    rows=[{"id":"best","start":0,"end":30,"text":"one clear explanation about an important subject","score":.8},
          {"id":"repeat","start":40,"end":70,"text":"one clear explanation about an important subject","score":.8},
          {"id":"weak","start":75,"end":105,"text":"another unrelated incomplete fragment","score":.9}]
    scores={"best":.85,"repeat":.7,"weak":.3}
    result=select_distinct(rows,scores,10,min_model_score=.5)
    assert [r["id"] for r in result] == ["best"]


def test_candidate_shortlist_retains_alternative_endings_without_extra_budget():
    segments=normalize_segments([{"start":i*5,"end":i*5+5,
        "text":f"Why this particular example {i} matters for a complete explanation."}
        for i in range(36)],180)
    result=candidate_windows(segments,20,180,limit=30)
    assert len(result)<=30
    assert any(a["start"]==b["start"] and a["end"]!=b["end"]
               for i,a in enumerate(result) for b in result[i+1:])
    assert min(r["start"] for r in result)<60
    assert max(r["start"] for r in result)>120


@pytest.mark.parametrize("content",[
    '{"rankings":[{"id":"a","score":90,"score":50}]}',
    '{"rankings":[{"id":"a","score":90,"invented":"hook"}]}',
    '{"rankings":[{"id":[],"score":90}]}',
    '{"rankings":[{"id":"a","score":NaN}]}',
])
def test_rank_rejects_ambiguous_or_malformed_model_evidence(content):
    with pytest.raises(ValueError):
        validate_rank(content,[{"id":"a"}])


def test_reel_length_gate_checks_edited_duration_before_ranking():
    from services.repurpose import eligible_reel_windows
    rows=[{"id":"short_after_silence","start":0,"end":20,"segments":[]},
          {"id":"valid","start":30,"end":50,"segments":[]},
          {"id":"too_long","start":60,"end":125,"segments":[]}]
    record={"segments":[{"start":0,"end":4,"text":"Intro."},{"start":15,"end":20,"text":"End."},
                        {"start":30,"end":50,"text":"Valid."},{"start":60,"end":125,"text":"Long."}],
            "silences":[{"start":4,"end":15}]}
    body=CreateAIEditPlanRequest(remove_dead_air=True)
    assert [r["id"] for r in eligible_reel_windows(rows,record,body)]==["valid"]
    body=CreateAIEditPlanRequest(remove_dead_air=False)
    assert [r["id"] for r in eligible_reel_windows(rows,record,body)]==["short_after_silence","valid"]


def test_reel_length_gate_includes_exact_supported_endpoints():
    from services.repurpose import eligible_reel_windows
    body=CreateAIEditPlanRequest(remove_dead_air=False)
    rows=[{"id":str(n),"start":0,"end":n,"segments":[]} for n in (14.999,15,60,60.001)]
    assert [r["id"] for r in eligible_reel_windows(rows,{},body)]==["15","60"]


def test_visual_first_repurposing_keeps_distinct_observed_passages_without_fake_captions():
    from services.repurpose import visual_candidate_windows, eligible_reel_windows
    record={"id":"visual","silences":[{"start":1,"end":119}],"visual_observations":[
        {"time":2,"description":"Onions peeled"},{"time":12,"description":"Diced onion pieces"},
        {"time":32,"description":"Tomatoes sliced"},{"time":42,"description":"Tomato puree"},
        {"time":62,"description":"Oil heated in pan"},{"time":72,"description":"Spices frying"},
        {"time":92,"description":"Rice placed in bowl"},{"time":102,"description":"Finished plated meal"}],
        "scenes":[{"start":t} for t in (0,30,60,90)]}
    body=CreateAIEditPlanRequest(reel_count=4,target_duration_sec=20,story_strategy="process",smart_reframe=False)
    windows=eligible_reel_windows(visual_candidate_windows(record,20,120),record,body)
    rows=select_distinct(windows,{w["id"]:.9 for w in windows},4,min_model_score=.5)
    assert len(rows)==4
    for i,row in enumerate(rows,1):
        seq=create_sequence(row,{"id":"source"},record,i,4,body)
        assert seq["captions"]==[] and seq["metadata"]["evidence_type"]=="visual"
        assert len(seq["tracks"][0]["clips"])==1
        clip=seq["tracks"][0]["clips"][0]
        assert 15000<=clip["duration"]<=60000
        assert clip["source_start"]==round(row["start"]*1000)
        assert not clip["metadata"]["speech_source"]
    assert all(a["end"]<=b["start"] for a,b in zip(sorted(rows,key=lambda r:r["start"]),sorted(rows,key=lambda r:r["start"])[1:]))


def test_visual_repurposing_refuses_sparse_or_repeated_evidence():
    from services.repurpose import visual_candidate_windows
    assert visual_candidate_windows({"visual_observations":[{"time":5,"description":"One action"}]},20,60)==[]
    assert visual_candidate_windows({"visual_observations":[{"time":5,"description":"Same"},
        {"time":15,"description":"Same"}]},20,60)==[]


def _output_fixture(body):
    row = {"start": 0, "end": 20, "hook": "Add salt.",
           "text": "Add salt. Stir the ingredients.", "editorial_score": 90,
           "segments": [{"start": 0, "end": 20, "text": "Add salt. Stir the ingredients."}]}
    record = {"id": "analysis", "segments": row["segments"]}
    return row, create_sequence(row, {"id": "source"}, record, 1, 2, body)


def test_batch_literal_title_and_selected_music_preserve_source(monkeypatch):
    import asyncio
    from services import output_languages
    from services.repurpose import prepare_reel_output, reel_operations
    from services.instruction_compliance import inspect_requirements
    body = CreateAIEditPlanRequest(reel_count=2, target_duration_sec=20,
        smart_reframe=False, include_captions=False, music_asset_id="music",
        output_languages={"overlay_language": "te", "overlay_request": "opening title",
                          "overlay_text": "అమ్మ చేతి వంట"})
    row, seq = _output_fixture(body)
    async def unexpected_copy(**kwargs):
        pytest.fail("A literal title must not spend AI credits")
    monkeypatch.setattr(output_languages, "localized_copy", unexpected_copy)
    original = seq["tracks"][0]["clips"][0].copy()
    asyncio.run(prepare_reel_output(seq, row, body, "u", "p",
                                   {"id": "music", "duration_sec": 25}))
    assert seq["tracks"][0]["clips"][0] == original
    title = seq["captions"][0]
    assert title["text"] == "అమ్మ చేతి వంట" and title["start"] == 0 and title["duration"] == 3000
    music = next(t for t in seq["tracks"] if t["kind"] == "audio")["clips"][0]
    assert music["asset_id"] == "music" and music["duration"] == 20000
    assert music["ducking"]["enabled"] and music["metadata"]["music_bed"]
    assert inspect_requirements(operations=reel_operations(seq), body=body,
                                ticks_per_second=1000)["status"] == "passed"


def test_batch_rejects_short_music_without_mutating_reel():
    import asyncio
    import copy
    from fastapi import HTTPException
    from services.repurpose import prepare_reel_output
    body = CreateAIEditPlanRequest(reel_count=2, target_duration_sec=20, include_captions=False,
                                   music_asset_id="music", smart_reframe=False)
    row, seq = _output_fixture(body)
    before = copy.deepcopy(seq)
    with pytest.raises(HTTPException):
        asyncio.run(prepare_reel_output(seq, row, body, "u", "p", {"id": "music", "duration_sec": 5}))
    assert seq == before


def test_batch_narration_uses_measured_caption_pipeline_and_preserves_disclosure(monkeypatch):
    import asyncio
    from services import output_languages, voiceover, narration_alignment
    from services.repurpose import prepare_reel_output, reel_operations
    from services.instruction_compliance import inspect_requirements
    body = CreateAIEditPlanRequest(reel_count=2, target_duration_sec=20, smart_reframe=False,
        output_languages={"voiceover_language": "kn", "caption_language": "ta",
                          "caption_source": "narration", "original_audio": "mute"})
    row, seq = _output_fixture(body)
    assert not seq["captions"]
    monkeypatch.setattr(output_languages.settings, "VOICEOVER_ENABLED", True)
    monkeypatch.setattr(output_languages.settings, "OPENAI_API_KEY", "test-only")
    monkeypatch.setattr(narration_alignment, "ensure_alignment_available", lambda: None)
    async def script_copy(**kwargs):
        assert kwargs["payload"]["evidence"] == [row["text"]]
        assert kwargs["payload"]["voiceover_language"] == "Kannada"
        return {"captions": [], "overlay": "", "narration": "ಉಪ್ಪು ಹಾಕಿ", "key": "script"}
    async def fake_asset(plan, prefs, script):
        assert script == "ಉಪ್ಪು ಹಾಕಿ"
        return {"id": "narration", "duration_sec": 2}
    async def fake_words(asset, script, language):
        assert language == "kn"
        return [{"word": "ಉಪ್ಪು", "start": 0.2, "end": 0.7},
                {"word": "ಹಾಕಿ", "start": 0.9, "end": 1.6}]
    async def translate(**kwargs):
        assert kwargs["payload"]["caption_language"] == "Tamil"
        return {"captions": ["உப்பு சேர்க்கவும்"], "overlay": "", "narration": "", "key": "translation"}
    monkeypatch.setattr(output_languages, "localized_copy", script_copy)
    monkeypatch.setattr(voiceover, "owned_voiceover", fake_asset)
    monkeypatch.setattr(narration_alignment, "aligned_words", fake_words)
    monkeypatch.setattr(narration_alignment, "localized_copy", translate)
    asyncio.run(prepare_reel_output(seq, row, body, "u", "p"))
    assert seq["tracks"][0]["clips"][0]["volume"] == 0
    narration = next(t for t in seq["tracks"] if t["kind"] == "audio")["clips"][0]
    assert narration["asset_id"] == "narration" and narration["volume"] == 1
    caption = next(c for c in seq["captions"] if c["style"]["source"] == "narration_transcript")
    assert (caption["start"], caption["duration"], caption["text"]) == (200, 1400, "உப்பு சேர்க்கவும்")
    assert caption["style"]["original_language"] == "kn"
    assert any(c["style"]["source"] == "voiceover_disclosure" for c in seq["captions"])
    assert inspect_requirements(operations=reel_operations(seq), body=body,
                                ticks_per_second=1000)["status"] == "passed"


def test_explicit_no_music_clears_selected_asset_and_unselected_music_clarifies():
    from fastapi import HTTPException
    selected = CreateAIEditPlanRequest(music_asset_id="owned")
    assert apply_brief(selected, json.dumps({"objective": "No background music",
                                             "use_selected_music": False})).music_asset_id is None
    assert apply_brief(selected, json.dumps({"objective": "Use the music",
                                             "use_selected_music": True})).music_asset_id == "owned"
    with pytest.raises(HTTPException) as error:
        apply_brief(CreateAIEditPlanRequest(), json.dumps({"objective": "Add music",
                                                          "use_selected_music": True}))
    assert error.value.detail["error"]["code"] == "ai.clarification_required"


def test_batch_word_captions_preserve_timestamps_and_skip_same_language_copy(monkeypatch):
    import asyncio
    from services import repurpose
    row={"start":0,"end":20,"hook":"Add salt.","text":"Add salt. Stir slowly.",
         "editorial_score":90,"segments":[{"start":0,"end":20,"text":"Add salt. Stir slowly."}]}
    record={"id":"analysis","language":"en","segments":row["segments"],
            "words":[{"start":1,"end":1.3,"text":"Add"},{"start":1.5,"end":2,"text":"salt."},
                     {"start":12,"end":12.4,"text":"Stir"},{"start":13,"end":13.7,"text":"slowly."}]}
    body=CreateAIEditPlanRequest(reel_count=2,target_duration_sec=20,remove_dead_air=False,
        smart_reframe=False,output_languages={"caption_granularity":"word","caption_language":"en"})
    assert repurpose.eligible_reel_windows([row],record,body)==[row]
    seq=create_sequence(row,{"id":"source"},record,1,2,body)
    assert [c["text"] for c in seq["captions"]]==["Add","salt.","Stir","slowly."]
    assert [c["start"] for c in seq["captions"]]==[1000,1500,12000,13000]
    assert all(c["style"]["caption_granularity"]=="word" and c["style"]["original_language"]=="en" for c in seq["captions"])
    async def unexpected(**kwargs):
        pytest.fail("Same-language measured words must not trigger translation.")
    monkeypatch.setattr(repurpose,"localized_copy",unexpected)
    asyncio.run(repurpose.translate_sequences([seq],body,"u","p"))


def test_batch_word_captions_reject_missing_overlapping_or_translated_timing():
    from fastapi import HTTPException
    from services.repurpose import eligible_reel_windows
    row={"start":0,"end":20,"hook":"Add salt.","text":"Add salt.",
         "editorial_score":90,"segments":[{"start":0,"end":20,"text":"Add salt."}]}
    body=CreateAIEditPlanRequest(reel_count=2,target_duration_sec=20,remove_dead_air=False,
        smart_reframe=False,output_languages={"caption_granularity":"word"})
    record={"id":"analysis","language":"en","segments":row["segments"]}
    assert eligible_reel_windows([row],record,body)==[]
    record["words"]=[{"start":1,"end":2,"text":"Add"},{"start":1.9,"end":2.5,"text":"salt."}]
    assert eligible_reel_windows([row],record,body)==[]
    record["words"][1]["start"]=2.1
    translated=body.model_copy(update={"output_languages":body.output_languages.model_copy(update={"caption_language":"te"})})
    with pytest.raises(HTTPException):
        create_sequence(row,{"id":"source"},record,1,2,translated)
