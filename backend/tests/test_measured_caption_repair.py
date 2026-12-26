import copy
import pytest

from services.caption_qa_policy import measured_long_caption_parts
from services.qa_fix_planning import build_qa_fix_proposal
from services.constrained_editing import apply_constrained_operations
from services.export_qa import analyze_plan_quality
from services.speech_captions import source_caption_cues
from models.render_plan import RenderPlan,RenderClip,RenderCaption


def measured_cue(narration=False):
    words=["extraordinary","professional","cinematography","composition","demonstration","characterization",
           "international","communication","collaboration","synchronization","documentary"]
    spans=[{"start":1000+i*300,"end":1200+i*300,"text":w} for i,w in enumerate(words)]
    text=" ".join(words)
    style={"source":"narration_transcript" if narration else "transcript",
           "timing_quality":"local_asr_word_timestamps" if narration else "provider_word_timestamps",
           "caption_granularity":"phrase","original_text":text,"original_language":"en",
           "measured_word_spans":spans}
    if narration:
        style.update(narration_asset_id="voice",narration_relative_start=1000,narration_duration=3200,
                     narration_source_start=0,narration_source_duration=10000,narration_playback_rate=1.)
    return {"id":"long","start":1000,"duration":3200,"text":text,"style":style}


def state_with(cue):
    return {"project_id":"p","user_id":"u","version":1,"active_sequence_id":"s",
            "created_at":"2026-12-26","updated_at":"2026-12-26","sequences":[
                {"id":"s","name":"Reel","tracks":[{"id":"v","name":"Video","kind":"video","clips":[
                    {"id":"clip","asset_id":"a","timeline_start":0,"duration":10000,
                     "source_start":0,"source_duration":10000}]}],"captions":[cue]}]}


def report():
    return {"id":"export","sequence_id":"s","project_state_version":1,"qa_report":{"issues":[
        {"code":"captions.long_text","auto_fixable":True,"evidence":{"caption_id":"long"}}]}}


@pytest.mark.parametrize("narration",[False,True])
def test_measured_split_uses_actual_boundaries_and_preserves_text(narration):
    cue=measured_cue(narration)
    parts=measured_long_caption_parts(cue,visual_end=10000)
    assert len(parts)>1 and " ".join(p["text"] for p in parts)==cue["text"]
    assert [w for p in parts for w in p["measured_word_spans"]]==cue["style"]["measured_word_spans"]
    state=state_with(cue)
    proposal=build_qa_fix_proposal(project_id="p",user_id="u",state=state,export_doc=report())
    fixed=apply_constrained_operations(state=state,operations=proposal["operations"])
    new=fixed["sequences"][0]["captions"]
    assert " ".join(c["text"] for c in new)==cue["text"]
    assert all(len(c["text"])<=90 for c in new)
    if narration:
        assert all(c["start"]==c["style"]["narration_relative_start"] and
                   c["duration"]==c["style"]["narration_duration"] for c in new)
    forged=copy.deepcopy(proposal["operations"])
    forged[0]["payload"]["replacements"][0]["duration"]-=1
    with pytest.raises(ValueError,match="word timing"):
        apply_constrained_operations(state=state,operations=forged)


@pytest.mark.parametrize("defect",["translated","moved","overlap","out_of_bounds","no_evidence","disclosure"])
def test_measured_split_never_guesses_or_changes_disclosure(defect):
    cue=measured_cue()
    if defect=="translated":cue["style"]["output_language"]="te"
    if defect=="moved":cue["start"]+=100
    if defect=="overlap":cue["style"]["measured_word_spans"][1]["start"]=1100
    if defect=="no_evidence":cue["style"].pop("measured_word_spans")
    if defect=="disclosure":cue["style"]["source"]="voiceover_disclosure"
    assert not measured_long_caption_parts(cue,visual_end=3000 if defect=="out_of_bounds" else 10000)
    if defect!="out_of_bounds":
        with pytest.raises(ValueError,match="no currently supported safe QA fixes"):
            build_qa_fix_proposal(project_id="p",user_id="u",state=state_with(cue),export_doc=report())


def test_export_qa_advertises_only_measured_safe_split():
    cue=measured_cue()
    plan=RenderPlan(project_id="p",project_state_version=1,sequence_id="s",width=1080,height=1920,
                    timebase_numerator=1000,timebase_denominator=1,duration_ticks=10000,
                    clips=[RenderClip(clip_id="v",track_id="v",track_kind="video",track_index=0,
                        asset_id="a",source_storage_key="a",timeline_start=0,duration=10000,
                        source_start=0,source_duration=10000,playback_rate=1,volume=1)],
                    captions=[RenderCaption(**cue)])
    issues,_=analyze_plan_quality(plan)
    assert next(i for i in issues if i["code"]=="captions.long_text")["auto_fixable"]
    plan.captions[0].style["output_language"]="te"
    issues,_=analyze_plan_quality(plan)
    assert not next(i for i in issues if i["code"]=="captions.long_text")["auto_fixable"]


def test_source_provenance_tracks_compacted_timeline():
    cues=source_caption_cues(record={"words":[{"start":4.2,"end":4.5,"text":"Add"},
        {"start":4.6,"end":4.9,"text":"salt."}]},source_ranges=[{"start":0,"end":1},{"start":4,"end":5}],
        timeline_start=0,ticks_per_second=1000)
    assert cues[0]["measured_word_spans"]==[
        {"start":1200,"end":1500,"text":"Add"},{"start":1600,"end":1900,"text":"salt."}]
