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


def test_reference_fade_does_not_change_actual_duration_reporting():
    clip=video(transition_in={"kind":"fade","duration":500},metadata={"reference_visual_only_fade_in":True})
    result=inspect([clip],reference_asset_id="ref",reference_transitions=True)
    assert result["status"]=="passed" and result["actual_duration_sec"]==10


def test_visual_retiming_does_not_change_actual_duration_reporting():
    ops=[video(duration=5100,source_duration=5000,playback_rate=5000/5100,volume=0.,
        metadata={"source_kind":"visual","music_retime_original_start":0,"music_retime_original_duration":5000}),
         video(timeline_start=5100,duration=4900,source_duration=5000,playback_rate=5000/4900,volume=0.,
        metadata={"source_kind":"visual","music_retime_original_start":5000,"music_retime_original_duration":5000}),
         op("add_music_bed",asset_id="m",metadata={"music_alignment":{"status":"measured_onset_alignment"}})]
    result=inspect(ops,music_asset_id="m",music_beat_sync=True,music_retime_visuals=True,include_captions=False,
        output_languages={"original_audio":"mute"})
    assert result["status"]=="passed" and result["actual_duration_sec"]==10


def test_preserve_all_source_manifest_detects_omission_shortening_and_reordering():
    import copy
    body=CreateAIEditPlanRequest(target_duration_sec=10,preserve_all_source=True,include_captions=False)
    ops=[video(asset_id="a",duration=4000,source_start=0,source_duration=4000,metadata={"preserve_all_source":True}),
         video(asset_id="b",timeline_start=4000,duration=6000,source_start=0,source_duration=6000,metadata={"preserve_all_source":True})]
    def check(operations):
        return inspect_requirements(operations=operations,body=body,ticks_per_second=1000,
                                    expected_full_sources=[("a",4000),("b",6000)])
    assert check(ops)["status"]=="passed"
    assert check(ops[:1])["status"]=="failed"
    for defect in ("shorten","reorder","duplicate","source_offset","speed","overlay","fade"):
        broken=copy.deepcopy(ops)
        a,b=[o["payload"] for o in broken]
        if defect=="shorten":b.update(duration=5000,source_duration=5000)
        if defect=="reorder":a["asset_id"],b["asset_id"]=b["asset_id"],a["asset_id"]
        if defect=="duplicate":b["asset_id"]="a"
        if defect=="source_offset":b["source_start"]=100
        if defect=="speed":b["playback_rate"]=1.01
        if defect=="overlay":broken.append(op("add_broll_overlay",timeline_start=500,duration=1000))
        if defect=="fade":b["transition_out"]={"kind":"fade","duration":100}
        assert any(i["code"]=="intent.preserve_source" for i in check(broken)["issues"])
