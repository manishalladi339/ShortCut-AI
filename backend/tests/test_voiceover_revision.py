import asyncio
import copy
from types import SimpleNamespace

import pytest
from models.project_state import ProjectStateDocument, Sequence, Track, Clip, CaptionCue
from services import voiceover_revision as revision
from services.constrained_editing import apply_constrained_operations
from services.voiceover import DISCLOSURE


def fixture():
    primary=Track(id="video",kind="video",name="Video",clips=[
        Clip(id="v",asset_id="source",timeline_start=0,duration=10000,source_start=5000,source_duration=10000,volume=.6)])
    audio=Track(id="audio",kind="audio",name="Audio",clips=[
        Clip(id="music",asset_id="song",timeline_start=0,duration=10000,source_duration=10000,volume=.12,
             metadata={"music_bed":True})])
    seq=Sequence(id="s",name="Reel",tracks=[primary,audio,Track(id="c",name="Captions",kind="caption")],
        captions=[CaptionCue(id="speech",start=100,duration=500,text="Add salt.",style={"source":"transcript"}),
                  CaptionCue(id="title",start=0,duration=3000,text="Recipe",style={"source":"generated_overlay"})])
    other=Sequence(id="other",name="Other")
    return ProjectStateDocument(project_id="p",user_id="u",version=2,active_sequence_id="s",
        sequences=[seq,other],created_at="2026-12-26",updated_at="2026-12-26").model_dump()


def fake_payload(state, replace=True, policy="duck"):
    cue={"id":"disclosure","start":0,"duration":3000,"text":DISCLOSURE["te"],
        "style":{"source":"voiceover_disclosure","vertical_position":"voiceover_label","output_language":"te"}}
    speech={"id":"narrated","start":100,"duration":800,"text":"ఉప్పు వేయండి",
        "style":{"source":"narration_transcript","narration_asset_id":"new-narration",
                 "timing_quality":"local_asr_word_timestamps"}}
    return {"sequence_id":"s","track_id":"audio","audio_policy":policy,"replace_source_captions":replace,
            "clip":Clip(id="n",asset_id="new-narration",timeline_start=0,duration=2000,source_duration=2000,
                metadata={"voiceover":True,"ai_generated":True,"output_language":"te"}).model_dump(),
            "captions":[cue,speech] if replace else [cue]}


def test_narration_review_is_atomic_and_preserves_unrelated_media():
    state=fixture()
    before=copy.deepcopy(state)
    payload=fake_payload(state)
    out=apply_constrained_operations(state=state,operations=[
        {"operation":"add_reviewed_voiceover","component":"narration","payload":payload}])
    assert state==before and out["sequences"][1]==before["sequences"][1]
    v=out["sequences"][0]["tracks"][0]["clips"][0]
    assert v["volume"]==.15 and {k:x for k,x in v.items() if k!="volume"}=={
        k:x for k,x in before["sequences"][0]["tracks"][0]["clips"][0].items() if k!="volume"}
    assert out["sequences"][0]["tracks"][1]["clips"][0]==before["sequences"][0]["tracks"][1]["clips"][0]
    assert {c["id"] for c in out["sequences"][0]["captions"]}=={"title","disclosure","narrated"}


@pytest.mark.parametrize("problem",["no_disclosure","locked","wrong_provenance","existing","compound"])
def test_narration_rejects_unsafe_edits(problem):
    state=fixture()
    payload=fake_payload(state)
    op={"operation":"add_reviewed_voiceover","component":"narration","payload":payload}
    ops=[op]
    if problem=="no_disclosure":payload["captions"].pop(0)
    if problem=="locked":state["sequences"][0]["tracks"][0]["locked"]=True
    if problem=="wrong_provenance":payload["captions"][1]["style"]["narration_asset_id"]="different"
    if problem=="existing":state["sequences"][0]["tracks"][1]["clips"].append(payload["clip"])
    if problem=="compound":ops.append(op)
    with pytest.raises(ValueError):
        apply_constrained_operations(state=state,operations=ops)


def test_evidence_excludes_unretained_source_and_reference_content():
    clip=fixture()["sequences"][0]["tracks"][0]["clips"][0]
    record={"segments":[{"start":0,"end":2,"text":"outside"},{"start":5,"end":8,"text":"inside"},
                         {"start":13,"end":16,"text":"partial"}],
            "visual_observations":[{"time":3,"description":"old"},{"time":10,"description":"stirring"},
                                   {"time":15,"description":"next scene"}]}
    assert revision.source_evidence(record,clip,1000)==["Original speech: inside","Observed visual: stirring"]


def test_reviewed_narration_reuses_grounded_pipeline_without_mutating(monkeypatch):
    state=fixture()
    before=copy.deepcopy(state)
    monkeypatch.setattr(revision.settings,"AI_FEATURES_ENABLED",True)
    monkeypatch.setattr(revision.settings,"VOICEOVER_ENABLED",True)
    monkeypatch.setattr(revision.settings,"OPENAI_API_KEY","test-only")
    class Assets:
        async def find_one(self,query,projection):
            assert query["user_id"]=="u" and query["purpose"]=={"$ne":"reference"}
            return {"id":"source","duration_sec":20,"size_bytes":100}
    class Records:
        async def find_one(self,query,projection,sort):
            assert query["asset_id"]=="source" and query["status"]=="completed"
            return {"segments":[{"start":5,"end":8,"text":"Add salt."},{"start":15,"end":20,"text":"Outside"}]}
    monkeypatch.setattr(revision,"get_db",lambda:SimpleNamespace(assets=Assets(),media_intelligence=Records()))
    async def prepare(plan,state,prefs,include_captions):
        assert prefs.voiceover_language=="te" and not include_captions
        assert plan["candidates"]==[{"text":"Original speech: Add salt."}]
        payload=fake_payload(state,False)
        plan["operations"].append({"operation":"add_voiceover","payload":payload["clip"]})
        plan["operations"].append({"operation":"add_caption","payload":payload["captions"][0]})
    monkeypatch.setattr(revision,"prepare_output_languages",prepare)
    proposal=asyncio.run(revision.build_voiceover_revision(project_id="p",user_id="u",state=state,
                  instruction="add voiceover in te source audio preserve"))
    assert state==before and proposal["project_state_version"]==2
    assert proposal["operations"][0]["payload"]["audio_policy"]=="preserve"
    out=apply_constrained_operations(state=state,operations=proposal["operations"])
    assert out["sequences"][0]["tracks"][0]["clips"][0]["volume"]==.6
    assert {c["id"] for c in out["sequences"][0]["captions"]} >= {"speech","title"}


def test_narration_grammar_rejects_unscoped_compound_and_negated_commands():
    assert revision.parse_voiceover_command("add voiceover in kn with captions in ta source audio mute")
    for bad in ("don't add voiceover in te","add voiceover in te from 5 to 10 seconds",
                "add voiceover in te and change the music","add voiceover in ja"):
        assert revision.parse_voiceover_command(bad) is None
