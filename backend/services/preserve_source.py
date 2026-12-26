"""Explicit no-omissions mode: source chronology, not inferred action completeness."""
from __future__ import annotations
import math
import uuid
from fastapi import HTTPException
from core.security import utc_now
from db.mongo import get_db
from services.analysis_cache import analysis_signature
from services.output_languages import source_language_code
from services.plan_review import assign_operation_ids
from services.transition_planning import bounded_fade_ticks
from services.music_alignment import align_music
from services.speech_quality import verified_source_cues, SpeechQualityError


def fail(message):
    return HTTPException(422,detail={"error":{"code":"planner.preserve_source","message":message}})


def compose_preserved_sources(*,assets,records,state,body,music_asset=None):
    """Every uploaded visual source in import order; no action guessing, no cuts within files."""
    if not assets or len(assets)>(30 if body.director_mode=="standard" else 80):
        raise fail("Choose a supported number of ready original clips.")
    if body.include_speakers or body.exclude_speakers:
        raise fail("Full-source preservation cannot combine speaker filtering. Request a separate edit.")
    seq=next((s for s in state["sequences"] if s["id"]==state["active_sequence_id"]),None)
    if not seq:
        raise fail("Open the draft before creating an edit.")
    track=next((t for t in seq["tracks"] if t["kind"]=="video"),None)
    if not track or track.get("clips"):
        raise fail("Create a new draft to preserve the full original sources.")
    tps=seq["timebase"]["numerator"]/seq["timebase"]["denominator"]
    cursor=0
    candidates=[]
    operations=[]
    prefs=body.output_languages
    narration=prefs.caption_source=="narration" or (prefs.caption_source=="auto" and bool(prefs.voiceover_language))
    granularity="phrase" if narration else prefs.caption_granularity
    for index,asset in enumerate(sorted(assets,key=lambda a:(str(a.get("created_at") or ""),a["id"]))):
        if asset.get("processing_status")!="ready" or asset.get("purpose")=="reference" or asset.get("kind") not in {"video","image"}:
            raise fail("Every original source must be ready before making a no-omissions edit.")
        record=records.get(asset["id"])
        if not record:
            raise fail("Analyze every original source before making a no-omissions edit.")
        duration=4. if asset["kind"]=="image" else float(asset.get("duration_sec") or 0)
        if not math.isfinite(duration) or duration<=0:
            raise fail("An original source has no valid measured duration.")
        ticks=max(1,round(duration*tps))
        speech=bool(record.get("words") or record.get("segments"))
        kind="transcript" if speech else "visual"
        text=str(record.get("transcript_text") or "").strip()
        if not text:
            text="; ".join(str(item.get("description") or "") for item in (record.get("visual_observations") or [])[:8])
        role="hook" if index==0 else "payoff" if index==len(assets)-1 else "body"
        candidates.append({"asset_id":asset["id"],"intelligence_id":record["id"],"unit_index":0,
            "source_kind":kind,"start":0.,"end":duration,"text":text[:2000],
            "heuristic_score":1.,"relevance_score":1.,"final_score":1.,
            "narrative_role":role,"reasons":["Complete source preserved at creator's explicit request"],
            "source_segments":[{"start":0.,"end":duration}],"planned_duration_sec":ticks/tps})
        operations.append({"operation":"add_clip","reason":"Preserve the complete original source in import order",
            "payload":{"sequence_id":seq["id"],"track_id":track["id"],"asset_id":asset["id"],
            "timeline_start":cursor,"duration":ticks,"source_start":0,"source_duration":ticks,"volume":1.,
            "metadata":{"source_intelligence_id":record["id"],"source_unit_index":0,"source_kind":kind,
                        "preserve_all_source":True,"narrative_role":role,"dead_air_removed_sec":0.}}})
        if body.include_captions and speech:
            try:
                cues=verified_source_cues(record=record,source_ranges=[{"start":0.,"end":duration}],
                    timeline_start=cursor,ticks_per_second=tps,granularity=granularity)
            except SpeechQualityError as exc:
                raise fail(str(exc)) from exc
            for cue in cues:
                operations.append({"operation":"add_caption","reason":"Measured speech in preserved original footage",
                    "payload":{"sequence_id":seq["id"],"start":cue["start"],"duration":cue["duration"],
                    "text":cue["text"],"style":{"source":"transcript","original_text":cue["text"],
                    "original_language":source_language_code(record.get("language")),
                    "caption_granularity":granularity,"timing_quality":cue["timing_quality"],"preset":"social",
                    **({"measured_word_spans":cue["measured_word_spans"]} if cue.get("measured_word_spans") else {})}}})
        cursor+=ticks
    actual=cursor/tps
    limit=300 if body.director_mode=="standard" else 900
    if not 5<=actual<=limit:
        raise fail("The full footage is outside the supported single-edit duration. Use fewer sources or explicitly permit selection.")
    if (body.duration_explicit or body.exact_duration) and cursor!=round(body.target_duration_sec*tps):
        raise fail("Keeping every recorded step conflicts with the requested duration. Allow the full length or explicitly permit selection.")
    if body.music_asset_id:
        if not music_asset or music_asset.get("id")!=body.music_asset_id:
            raise fail("Choose a ready, authorized music asset from this project.")
        audio=next((t for t in seq["tracks"] if t["kind"]=="audio" and not t.get("locked") and not t.get("muted")),None)
        if not audio or audio.get("clips"):
            raise fail("An empty unlocked and unmuted audio track is required.")
        source_start=round(body.music_source_start_sec*tps)
        available=float(music_asset.get("duration_sec") or 0)
        if not math.isfinite(available) or source_start+cursor>round(available*tps):
            raise fail("Selected music is too short for all original footage. Choose a longer track.")
        fade,_=bounded_fade_ticks(clip_duration_ticks=cursor,ticks_per_second=tps,requested_fade_sec=body.music_fade_sec)
        transition={"kind":"fade","duration":fade} if fade else None
        operations.append({"operation":"add_music_bed","reason":"Place creator-selected music under full original footage",
            "payload":{"sequence_id":seq["id"],"track_id":audio["id"],"asset_id":music_asset["id"],
                "timeline_start":0,"duration":cursor,"source_start":source_start,"source_duration":cursor,
                "volume":body.music_volume,"transition_in":transition,"transition_out":transition,
                "metadata":{"music_bed":True,"user_selected_music":True}}})
    adjusted=body.model_copy(update={"target_duration_sec":actual,"remove_dead_air":False,"smart_reframe":False})
    assign_operation_ids(operations)
    return candidates,operations,adjusted


async def build_preserved_plan(*,project,user_id,state,body):
    db=get_db()
    assets=await db.assets.find({"user_id":user_id,"project_id":project["id"],"purpose":{"$ne":"reference"},
        "kind":{"$in":["video","image"]}},{"_id":0}).to_list(81)
    records={}
    for asset in assets:
        row=await db.media_intelligence.find_one({"user_id":user_id,"asset_id":asset["id"],
            "status":"completed","analysis_signature":analysis_signature(asset)},{"_id":0},sort=[("created_at",-1)])
        if row:
            records[asset["id"]]=row
    music_asset=None
    if body.music_asset_id:
        music_asset=await db.assets.find_one({"id":body.music_asset_id,"user_id":user_id,"project_id":project["id"],
            "kind":"audio","purpose":{"$ne":"reference"},"processing_status":"ready","upload_status":"uploaded",
            "media_metadata.generated_voiceover":{"$ne":True}},{"_id":0})
    candidates,operations,adjusted=compose_preserved_sources(assets=assets,records=records,state=state,body=body,music_asset=music_asset)
    if music_asset and body.music_beat_sync:
        sequence=next(s for s in state["sequences"] if s["id"]==state["active_sequence_id"])
        tps=sequence["timebase"]["numerator"]/sequence["timebase"]["denominator"]
        music=next(op["payload"] for op in operations if op["operation"]=="add_music_bed")
        music["source_start"],report=await align_music(music_asset,operations,start_tick=music["source_start"],
            duration_ticks=music["duration"],ticks_per_second=tps)
        music["metadata"]["music_alignment"]=report
    seq=next(s for s in state["sequences"] if s["id"]==state["active_sequence_id"])
    tps=seq["timebase"]["numerator"]/seq["timebase"]["denominator"]
    expected=[(a["id"],max(1,round((4. if a["kind"]=="image" else float(a["duration_sec"]))*tps)))
              for a in sorted(assets,key=lambda a:(str(a.get("created_at") or ""),a["id"]))]
    now=utc_now()
    return {"_expected_full_sources":expected,"id":str(uuid.uuid4()),"project_id":project["id"],"user_id":user_id,
        "project_state_version":state["version"],"status":"proposed",
        "objective":body.objective or "Preserve complete source footage",
        "target_duration_sec":adjusted.target_duration_sec,"candidates":candidates,"operations":operations,
        "narrative_summary":"Complete original sources retained in import order; no inferred steps or removed pauses.",
        "narrative_provider":"preserve_all_source","director_mode":body.director_mode,
        "created_at":now,"updated_at":now},adjusted
