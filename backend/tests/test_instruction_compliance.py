from models.ai_plan import CreateAIEditPlanRequest, OutputLanguagePreferences
from services.instruction_compliance import inspect_requirements


def op(kind, **payload):
    return {"operation":kind,"payload":payload}


def inspect(ops, **kwargs):
    return inspect_requirements(operations=ops,body=CreateAIEditPlanRequest(
        target_duration_sec=10, **kwargs),ticks_per_second=1000)


def video(**kwargs):
    return op("add_clip",**{"timeline_start":0,"duration":10000,"volume":1.,**kwargs})


def test_unchanged_video_passes_without_speech_or_optional_features():
    assert inspect([video()])["status"] == "passed"


def test_forbidden_captions_grade_and_volume_changes_are_detected():
    r=inspect([video(volume=.5,metadata={"reference_color_grade":"warm"}),
        op("add_caption",start=0,duration=500,text="hello",style={"source":"transcript"})],
        include_captions=False)
    assert r["status"]=="failed"
    assert {x["code"] for x in r["issues"]}=={
        "intent.unrequested_captions","intent.unrequested_grade","intent.source_audio"}


def test_language_mismatch_and_missing_overlay_are_detected():
    r=inspect([video(),op("add_caption",start=0,duration=1000,text="Hello",
        style={"source":"transcript","output_language":"en"})],
        output_languages=OutputLanguagePreferences(caption_language="te",
            overlay_language="te",overlay_request="title"))
    assert {x["code"] for x in r["issues"]}=={"intent.caption_language","intent.overlay"}


def test_voiceover_disclosure_does_not_violate_disabled_subtitles():
    r=inspect([video(),op("add_voiceover",metadata={"output_language":"hi"}),
        op("add_caption",start=0,duration=1000,text="AI narration",
            style={"source":"voiceover_disclosure"})],include_captions=False,
        output_languages=OutputLanguagePreferences(voiceover_language="hi"))
    assert r["status"]=="passed"


def test_duration_variation_reported_not_hidden_or_padded():
    r=inspect([video(duration=6000)])
    assert r["status"]=="warnings"
    assert r["actual_duration_sec"]==6
    assert r["issues"][0]["code"]=="intent.duration_variance"


def test_requested_muting_and_no_unrequested_music():
    r=inspect([video(volume=0),op("add_music_bed",asset_id="unrequested")],
        output_languages=OutputLanguagePreferences(original_audio="mute"))
    assert [x["code"] for x in r["issues"]]==["intent.music"]


def test_caption_must_fit_final_timeline():
    r=inspect([video(),op("add_caption",start=9900,duration=200,text="end")])
    assert r["status"]=="failed"
    assert [x["code"] for x in r["issues"]]==["intent.caption_bounds"]


def test_exact_duration_refuses_shorter_edit_instead_of_padding():
    assert inspect([video(duration=9999)],exact_duration=True)["status"]=="failed"
    assert inspect([video()],exact_duration=True)["status"]=="passed"


def test_exact_cut_count_requires_contiguous_primary_clips():
    clips=[video(duration=5000),video(timeline_start=5000,duration=5000)]
    assert inspect(clips,exact_cut_count=1)["status"]=="passed"
    assert inspect(clips,exact_cut_count=2)["status"]=="failed"
    assert inspect([video(duration=4000),clips[1]],exact_cut_count=1)["status"]=="failed"
