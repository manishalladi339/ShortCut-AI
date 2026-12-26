"""Grounded Create-For-Me edit proposal builder."""
from __future__ import annotations

import uuid

from fastapi import HTTPException

from core.config import settings
from core.security import utc_now
from db.mongo import get_db
from models.ai_plan import CreateAIEditPlanRequest
from services.broll_planning import (
    bounded_broll_source_range,
    build_visual_candidates,
    recommend_broll_for_highlight,
)
from services.conversation_pacing import rebalance_speaker_runs
from services.creator_memory import (
    creator_allows_broll,
    creator_caption_style,
    get_creator_memory,
)
from services.dead_air import compact_source_ranges
from services.speech_quality import protect_speech_ranges, verified_source_cues, SpeechQualityError
from services.process_story import select_process_candidates
from services.embeddings import get_embedding_provider
from services.highlight_scoring import (
    combine_scores,
    heuristic_highlight_score,
    select_non_overlapping,
)
from services.narrative_planning import structure_narrative, narrative_is_deterministic
from services.analysis_cache import analysis_signature
from services.multi_asset_director import (
    build_director_brief,
    select_multi_asset_candidates,
)
from services.planner_evaluation import evaluate_plan
from services.plan_review import assign_operation_ids
from services.project_intelligence import (
    build_and_store_project_intelligence,
    latest_records_per_asset,
)
from services.reframing import build_reframe_suggestion
from services.dense_tracking import refine_subject_reframe
from services.music_alignment import align_music
from services.rhythm_editing import map_rhythm_to_timeline, snap_forward_to_rhythm
from services.semantic_search import cosine_similarity
from services.silence_editing import snap_outward_to_silence
from services.speaker_editing import (
    normalize_speakers,
    primary_speaker,
    speaker_allowed,
)
from services.story_director import build_story_beats
from services.visual_story import build_visual_story_candidates, chronological_visual_narrative
from services.transition_planning import broll_fade_ticks, bounded_fade_ticks


def _candidate_key(item: dict) -> str:
    return f"{item['asset_id']}:{item['unit_index']}"


def _nearest_visual(record: dict, start: float, end: float) -> dict | None:
    observations = record.get("visual_observations") or []
    if not observations:
        return None
    midpoint = start + (end - start) / 2.0
    nearby = min(
        observations,
        key=lambda item: abs(float(item.get("time") or 0.0) - midpoint),
    )
    return (
        nearby
        if abs(float(nearby.get("time") or 0.0) - midpoint) <= 12.0
        else None
    )


async def build_plan(
    *,
    project: dict,
    user_id: str,
    state: dict,
    body: CreateAIEditPlanRequest,
    reference_style: dict | None = None,
) -> dict:
    db = get_db()
    creator_memory = await get_creator_memory(user_id=user_id)
    learned_caption_style = creator_caption_style(creator_memory)
    records = await db.media_intelligence.find(
        {
            "project_id": project["id"],
            "user_id": user_id,
            "status": "completed",
            "embedding_model": settings.EMBEDDING_MODEL,
        },
        {"_id": 0},
    ).to_list(500)
    records = latest_records_per_asset(records)
    if not records:
        raise HTTPException(
            status_code=409,
            detail={
                "error": {
                    "code": "planner.no_intelligence",
                    "message": (
                        "Analyze at least one project media asset before "
                        "creating an AI edit plan"
                    ),
                }
            },
        )

    objective = (
        (body.objective or "").strip()
        or (project.get("prompt") or "").strip()
        or (project.get("description") or "").strip()
        or f"Create a strong {project.get('content_type', 'short-form')} edit"
    )
    query_vector = (await get_embedding_provider().embed([objective]))[0]
    # Style is not a semantic search query: retrieve original footage by the
    # user's own subject, then pass only safe style hints to the director.
    narrative_objective = objective
    if reference_style:
        from services.reference_style import director_hint
        narrative_objective += "\n" + director_hint(reference_style)

    asset_ids = [record["asset_id"] for record in records]
    asset_docs = await db.assets.find(
        {"id": {"$in": asset_ids}, "user_id": user_id, "purpose": {"$ne": "reference"}},
        {
            "_id": 0,
            "id": 1,
            "filename": 1,
            "duration_sec": 1,
            "kind": 1,
            "width": 1,
            "height": 1,
            "created_at": 1,
            "storage_key": 1,
            "size_bytes": 1,
        },
    ).to_list(len(asset_ids))
    assets = {asset["id"]: asset for asset in asset_docs}
    records = [record for record in records if record["asset_id"] in assets]
    if not records:
        raise HTTPException(409, detail="Analyze your original footage first; a reference is not source footage.")
    if body.locale or body.required_visual_action:
        records = [r for r in records if r.get("asset_id") in assets and
                   r.get("analysis_signature") == analysis_signature(assets[r["asset_id"]])]
        if not records:
            raise HTTPException(409, detail="Analyze your media with the current AI configuration first.")
    records_by_id = {record["id"]: record for record in records}
    visual_candidates = [
        candidate
        for record in records
        for candidate in build_visual_candidates(record)
    ]
    project_intelligence = await build_and_store_project_intelligence(
        project_id=project["id"],
        user_id=user_id,
        records=records,
        assets=asset_docs,
    )

    candidates: list[dict] = []
    for record in records:
        units = record.get("semantic_units") or []
        vectors = record.get("semantic_vectors") or []
        asset = assets.get(record["asset_id"])
        if not asset or asset.get("kind") != "video":
            continue

        silences = record.get("silences") or []
        for index, unit in enumerate(units):
            if index >= len(vectors):
                continue

            speakers = normalize_speakers(unit)
            if not speaker_allowed(
                speakers,
                include=body.include_speakers,
                exclude=body.exclude_speakers,
            ):
                continue

            refined_start, refined_end, silence_reasons = snap_outward_to_silence(
                start=float(unit["start"]),
                end=float(unit["end"]),
                silences=silences,
                snap_window_sec=settings.SILENCE_SNAP_WINDOW_SEC,
            )
            refined_unit = {
                **unit,
                "start": refined_start,
                "end": refined_end,
            }
            heuristic, reasons = heuristic_highlight_score(
                refined_unit,
                asset_duration_sec=asset.get("duration_sec"),
            )
            reasons.extend(silence_reasons)
            if speakers:
                reasons.append("speaker-aware diarization context")

            relevance = cosine_similarity(query_vector, vectors[index])
            visual = _nearest_visual(record, refined_start, refined_end)
            visual_bonus = 0.0
            if visual:
                if visual.get("description"):
                    visual_bonus += 0.025
                    reasons.append("nearby visual context available")
                if visual.get("text_on_screen"):
                    visual_bonus += 0.015
                    reasons.append("nearby on-screen text")

            final = min(
                1.0,
                combine_scores(heuristic, relevance) + visual_bonus,
            )
            candidates.append(
                {
                    "asset_id": record["asset_id"],
                    "intelligence_id": record["id"],
                    "unit_index": index,
                    "start": refined_start,
                    "end": refined_end,
                    "text": unit["text"],
                    "heuristic_score": heuristic,
                    "relevance_score": relevance,
                    "final_score": final,
                    "reasons": reasons + ["semantic relevance to objective"],
                    "narrative_role": None,
                    "speakers": speakers,
                    "primary_speaker": primary_speaker(speakers),
                    "source_segments": [],
                    "dead_air_removed_sec": 0.0,
                    "planned_duration_sec": None,
                    "visual_context": visual,
                    "semantic_vector": vectors[index],
                }
            )

    action_mode=bool(body.required_visual_action)
    if action_mode:
        from services.action_filter import action_candidates
        candidates=await action_candidates(records,assets,body,query_vector)
    visual_only = action_mode or (not candidates and not body.include_speakers and not body.exclude_speakers)
    if visual_only and not action_mode:
        if reference_style:
            from services.reference_style import visual_pacing
            min_clip, max_clip, max_clips = visual_pacing(body, reference_style)
            original_body = body
            body = body.model_copy(update={"min_clip_sec": min_clip, "max_clip_sec": max_clip, "max_clips": max_clips})
        candidates = build_visual_story_candidates(
            visual_candidates, assets, query_vector,
            min_clip_sec=body.min_clip_sec, max_clip_sec=body.max_clip_sec,
        )
        if not candidates and reference_style:
            body = original_body
            candidates = build_visual_story_candidates(visual_candidates, assets, query_vector,
                min_clip_sec=body.min_clip_sec, max_clip_sec=body.max_clip_sec)
    process_mode = not action_mode and body.story_strategy == "process" and not body.include_speakers and not body.exclude_speakers
    if process_mode:
        # Include real visual actions even when another part of the source
        # has speech. Do not demote an essential step to optional B-roll.
        if not visual_only:
            candidates.extend(build_visual_story_candidates(
                visual_candidates, assets, query_vector,
                min_clip_sec=body.min_clip_sec, max_clip_sec=body.max_clip_sec,
            ))
        safe_candidates = []
        for item in candidates:
            record = records_by_id.get(item["intelligence_id"]) or {}
            ranges = protect_speech_ranges(record, [{"start": item["start"], "end": item["end"]}])
            if not ranges:
                continue
            item = {**item, "start": ranges[0]["start"], "end": ranges[-1]["end"]}
            if item.get("source_kind") == "visual":
                time = (item.get("visual_context") or {}).get("time")
                if time is not None and not item["start"] <= float(time) <= item["end"]:
                    continue
            safe_candidates.append(item)
        chosen = select_process_candidates(
            safe_candidates, assets, target_duration_sec=body.target_duration_sec,
            max_clips=body.max_clips, min_clip_sec=body.min_clip_sec, max_clip_sec=body.max_clip_sec,
        )
        expected_sources = {asset["id"] for asset in asset_docs if asset.get("kind") in {"video", "image"}}
        if expected_sources != {item["asset_id"] for item in chosen}:
            raise HTTPException(422, detail={"error": {
                "code": "planner.process_coverage",
                "message": "I cannot retain evidence from every source within this duration. Try a longer video or fewer source clips.",
            }})
    elif body.director_mode == "multi_asset" and not action_mode:
        chosen = select_multi_asset_candidates(
            candidates,
            target_duration_sec=body.target_duration_sec,
            max_clips=body.max_clips,
            min_clip_sec=body.min_clip_sec,
            max_clip_sec=body.max_clip_sec,
            min_source_assets=body.min_source_assets,
            max_source_share=body.max_source_share,
            project_intelligence=project_intelligence,
        )
    else:
        chosen = select_non_overlapping(
            candidates,
            target_duration_sec=body.target_duration_sec,
            max_clips=body.max_clips,
            min_clip_sec=body.min_clip_sec,
            max_clip_sec=body.max_clip_sec,
        )
    if not chosen:
        raise HTTPException(
            status_code=422,
            detail={
                "error": {
                    "code": "planner.no_viable_highlights",
                    "message": (
                        "No analyzed spoken or visual moments met the requested "
                        "clip constraints"
                    ),
                }
            },
        )

    if action_mode:
        narrative=chronological_visual_narrative(chosen,assets)
        ordered=sorted(chosen,key=lambda item:(str(assets[item["asset_id"]].get("created_at") or ""),item["asset_id"],item["start"]))
        for i,candidate in enumerate(ordered):
            candidate["narrative_role"]="hook" if i==0 else "payoff" if i==len(ordered)-1 else "body"
    elif process_mode:
        ordered = chosen
        for i, candidate in enumerate(ordered):
            candidate["narrative_role"] = "hook" if i == 0 else "payoff" if i == len(ordered)-1 else "body"
            candidate["process_evidence_key"] = f"{candidate['asset_id']}:{candidate.get('source_kind','transcript')}:{candidate['unit_index']}"
        narrative = {"provider": "grounded_process", "model": None,
                     "narrative_summary": "Chronological source coverage of observed procedural moments. Review for any missing steps.",
                     "audience_profile": {}, "caption_suggestion": "", "cta_suggestion": ""}
    else:
        narrative = (
            chronological_visual_narrative(chosen, assets)
            if visual_only and narrative_is_deterministic() else await structure_narrative(
                objective=narrative_objective,
                project=project,
                candidates=chosen,
                target_audience=body.target_audience,
                project_intelligence=project_intelligence,
            )
        )
        chosen_by_key = {_candidate_key(item): item for item in chosen}
        ordered: list[dict] = []

        for key in narrative.get("ordered_keys") or []:
            candidate = chosen_by_key.get(key)
            if candidate:
                candidate["narrative_role"] = (
                    narrative.get("roles") or {}
                ).get(key, "body")
                ordered.append(candidate)

        seen = {_candidate_key(item) for item in ordered}
        for candidate in sorted(
            chosen,
            key=lambda item: (item["asset_id"], item["start"]),
        ):
            if _candidate_key(candidate) not in seen:
                candidate["narrative_role"] = (
                    narrative.get("roles") or {}
                ).get(_candidate_key(candidate), "body")
                ordered.append(candidate)

        if not visual_only:
            ordered = rebalance_speaker_runs(
                ordered,
                max_same_speaker_run=body.max_same_speaker_run,
            )

    director_brief = (
        build_director_brief(
            objective=objective,
            target_duration_sec=body.target_duration_sec,
            selected=ordered,
            project_intelligence=project_intelligence,
            assets=asset_docs,
            min_source_assets=body.min_source_assets,
            max_source_share=body.max_source_share,
        )
        if body.director_mode == "multi_asset" and not visual_only and not process_mode
        else {}
    )

    sequence = next(
        (
            seq
            for seq in state["sequences"]
            if seq["id"] == state["active_sequence_id"]
        ),
        None,
    )
    if not sequence:
        raise HTTPException(
            status_code=409,
            detail="Active sequence is unavailable",
        )

    video_track = next(
        (
            track
            for track in sequence["tracks"]
            if track["kind"] == "video"
        ),
        None,
    )
    if not video_track:
        raise HTTPException(
            status_code=409,
            detail="Active sequence has no video track",
        )

    overlay_track = next(
        (
            track
            for track in sequence["tracks"]
            if track["kind"] == "overlay" and not track.get("locked")
        ),
        None,
    )
    audio_track = next(
        (
            track
            for track in sequence["tracks"]
            if track["kind"] == "audio" and not track.get("locked")
        ),
        None,
    )
    music_asset = None
    if body.music_asset_id:
        if not audio_track:
            raise HTTPException(
                status_code=409,
                detail={
                    "error": {
                        "code": "planner.audio_track_unavailable",
                        "message": "An unlocked audio track is required for a music bed",
                    }
                },
            )
        music_asset = await db.assets.find_one(
            {
                "id": body.music_asset_id,
                "user_id": user_id,
                "project_id": project["id"],
                "purpose": {"$ne":"reference"},
                "upload_status": "uploaded",
                "media_metadata.generated_voiceover": {"$ne":True},
                "processing_status": "ready",
            },
            {"_id": 0, "id": 1, "kind": 1, "duration_sec": 1, "storage_key": 1},
        )
        if not music_asset:
            raise HTTPException(
                status_code=409,
                detail={
                    "error": {
                        "code": "planner.music_asset_unavailable",
                        "message": "Selected music asset is not available or ready",
                    }
                },
            )
        if music_asset.get("kind") != "audio":
            raise HTTPException(
                status_code=422,
                detail={
                    "error": {
                        "code": "planner.music_asset_not_audio",
                        "message": "Selected music asset must be an audio asset",
                    }
                },
            )

    ticks_per_second = (
        sequence["timebase"]["numerator"]
        / sequence["timebase"]["denominator"]
    )

    timeline_cursor = 0
    operations: list[dict] = []
    broll_recommendations: list[dict] = []

    for candidate_index, candidate in enumerate(ordered):
        role = candidate.get("narrative_role") or "body"
        candidate_visual = candidate.get("source_kind") == "visual"
        semantic_vector = candidate.pop("semantic_vector")
        record = records_by_id.get(candidate["intelligence_id"]) or {}
        silences = record.get("silences") or []
        asset = assets.get(candidate["asset_id"]) or {}

        reframe = None
        if body.smart_reframe and not action_mode:
            reframe = build_reframe_suggestion(
                record=record,
                start=float(candidate["start"]),
                end=float(candidate["end"]),
                source_width=asset.get("width"),
                source_height=asset.get("height"),
                target_width=int(sequence["width"]),
                target_height=int(sequence["height"]),
            )
        candidate["reframe_suggestion"] = reframe
        if reframe:
            candidate.setdefault("reasons", []).append(
                "subject-aware reframe from visual observation "
                f"{reframe['observation_index']} "
                f"({reframe['strategy']}, confidence {reframe['confidence']:.2f})"
            )

        if body.remove_dead_air and not visual_only and not candidate_visual and not process_mode:
            source_segments, dead_air_removed = compact_source_ranges(
                start=float(candidate["start"]),
                end=float(candidate["end"]),
                silences=silences,
                min_dead_air_sec=body.dead_air_min_sec,
            )
        else:
            source_segments = [
                {
                    "start": float(candidate["start"]),
                    "end": float(candidate["end"]),
                }
            ]
            dead_air_removed = 0.0

        if not visual_only or process_mode or action_mode:
            source_segments = protect_speech_ranges(record, source_segments)
            if not source_segments:
                raise HTTPException(422, detail={"error": {
                    "code": "planner.unsafe_speech_cut",
                    "message": "A selected passage cannot be cut safely with the available speech timing. Try a longer edit.",
                }})
            # Recompute the actual internal silence removed after restoring
            # any gaps that intersect measured speech.
            dead_air_removed = max(0.0, source_segments[-1]["end"] - source_segments[0]["start"]
                - sum(part["end"] - part["start"] for part in source_segments))
        candidate["source_segments"] = source_segments
        candidate["dead_air_removed_sec"] = dead_air_removed
        if dead_air_removed > 0:
            candidate.setdefault("reasons", []).append(
                f"removed {dead_air_removed:.2f}s internal dead air"
            )

        candidate_timeline_start = timeline_cursor
        part_count = len(source_segments)
        for part_index, source_segment in enumerate(source_segments):
            # Motion keyframes belong to the individual retained clip, not
            # the pre-compaction source window. Recompute for each part.
            if body.smart_reframe and not action_mode:
                reframe = await refine_subject_reframe(
                    record, asset, float(source_segment["start"]), float(source_segment["end"]),
                    int(sequence["width"]), int(sequence["height"]),
                )
                if part_index == 0:
                    candidate["reframe_suggestion"] = reframe
            source_start = round(
                float(source_segment["start"]) * ticks_per_second
            )
            part_duration = max(
                1,
                round(
                    (
                        float(source_segment["end"])
                        - float(source_segment["start"])
                    )
                    * ticks_per_second
                ),
            )
            operations.append(
                {
                    "operation": "add_clip",
                    "payload": {
                        "sequence_id": sequence["id"],
                        "track_id": video_track["id"],
                        "asset_id": candidate["asset_id"],
                        "timeline_start": timeline_cursor,
                        "duration": part_duration,
                        "source_start": source_start,
                        "source_duration": part_duration,
                        **(
                            {"transform": reframe["transform"]}
                            if reframe
                            else {}
                        ),
                        "metadata": {
                            "ai_plan": True,
                            "source_intelligence_id": candidate[
                                "intelligence_id"
                            ],
                            "source_unit_index": candidate["unit_index"],
                            "source_kind": "visual" if candidate_visual else "transcript",
                            **({"required_visual_action":body.required_visual_action,"strict_action_range":candidate["strict_action_range"]} if action_mode else {}),
                            **({"source_observation_index": candidate["unit_index"]} if candidate_visual else {}),
                            "source_part_index": part_index,
                            "source_part_count": part_count,
                            "dead_air_removed_sec": dead_air_removed,
                            "highlight_score": candidate["final_score"],
                            "narrative_role": role,
                            "speakers": candidate.get("speakers") or [],
                            "primary_speaker": candidate.get(
                                "primary_speaker"
                            ),
                            "visual_context": candidate.get(
                                "visual_context"
                            ),
                            "reframe": (
                                {
                                    key: value
                                    for key, value in reframe.items()
                                    if key != "transform"
                                }
                                if reframe
                                else None
                            ),
                        },
                    },
                    "reason": (
                        f"{role.title()} source part "
                        f"{part_index + 1}/{part_count} selected from "
                        f"grounded evidence with score "
                        f"{candidate['final_score']:.3f}: "
                        f"{candidate['text'][:180]}"
                        + (
                            f" · subject-aware reframe: {reframe['strategy']} "
                            f"({reframe['confidence']:.2f})"
                            if reframe
                            else ""
                        )
                    ),
                }
            )
            timeline_cursor += part_duration

        candidate_duration = timeline_cursor - candidate_timeline_start
        candidate["planned_duration_sec"] = round(
            candidate_duration / ticks_per_second,
            6,
        )

        beat_grid = record.get("beat_grid") or None
        timing_signal = "energy_onset"
        timing_events = record.get("rhythm_events") or []
        if beat_grid and beat_grid.get("beats"):
            timing_signal = "beat_grid"
            timing_events = [
                {
                    "time": beat,
                    "strength": float(beat_grid.get("confidence") or 0.0),
                }
                for beat in beat_grid["beats"]
            ]

        mapped_rhythm = map_rhythm_to_timeline(
            source_segments=source_segments,
            rhythm_events=timing_events,
            timeline_start=candidate_timeline_start,
            ticks_per_second=ticks_per_second,
        )
        broll_timeline_start = candidate_timeline_start
        rhythm_event = None
        if body.rhythm_snap_broll:
            broll_timeline_start, rhythm_event = snap_forward_to_rhythm(
                desired_tick=candidate_timeline_start,
                rhythm_events=mapped_rhythm,
                max_delay_ticks=round(
                    body.rhythm_snap_window_sec * ticks_per_second
                ),
                min_strength=0.05,
            )
            if rhythm_event:
                rhythm_event = {
                    **rhythm_event,
                    "signal": timing_signal,
                    "bpm": (
                        beat_grid.get("bpm")
                        if timing_signal == "beat_grid"
                        else None
                    ),
                    "confidence": (
                        beat_grid.get("confidence")
                        if timing_signal == "beat_grid"
                        else rhythm_event.get("strength")
                    ),
                }

        broll = [] if visual_only or candidate_visual or process_mode else recommend_broll_for_highlight(
            highlight=candidate,
            visual_candidates=visual_candidates,
            highlight_vector=semantic_vector,
            limit=3,
        )
        broll_available_duration = max(
            0,
            candidate_timeline_start
            + candidate_duration
            - broll_timeline_start,
        )
        if broll:
            broll_recommendations.append(
                {
                    "for_asset_id": candidate["asset_id"],
                    "for_unit_index": candidate["unit_index"],
                    "timeline_start": broll_timeline_start,
                    "duration": max(1, broll_available_duration),
                    "candidates": broll,
                    "rhythm_event": rhythm_event,
                }
            )

        if (
            overlay_track
            and broll
            and broll_available_duration > 0
            and creator_allows_broll(creator_memory, candidate_index)
        ):
            best = broll[0]
            broll_asset = assets.get(best["asset_id"])
            target_broll_duration = min(
                broll_available_duration,
                max(1, round(3.0 * ticks_per_second)),
            )
            if (broll_asset or {}).get("kind") == "image":
                source_range = (
                    (0, target_broll_duration)
                    if target_broll_duration > 0
                    else None
                )
            else:
                source_range = bounded_broll_source_range(
                    observation_time_sec=float(best["time"]),
                    asset_duration_sec=float(
                        (broll_asset or {}).get("duration_sec") or 0.0
                    ),
                    target_duration_ticks=target_broll_duration,
                    ticks_per_second=ticks_per_second,
                )
            if source_range:
                broll_source_start, broll_duration = source_range
                fade_ticks = 0
                fade_meta = {"strategy": "disabled"}
                if body.broll_fade:
                    fade_ticks, fade_meta = broll_fade_ticks(
                        clip_duration_ticks=broll_duration,
                        ticks_per_second=ticks_per_second,
                        requested_fade_sec=body.broll_fade_sec,
                        rhythm_event=rhythm_event,
                    )
                transition = (
                    {"kind": "fade", "duration": fade_ticks}
                    if fade_ticks > 0
                    else None
                )
                operations.append(
                    {
                        "operation": "add_broll_overlay",
                        "payload": {
                            "sequence_id": sequence["id"],
                            "track_id": overlay_track["id"],
                            "asset_id": best["asset_id"],
                            "timeline_start": broll_timeline_start,
                            "duration": broll_duration,
                            "source_start": broll_source_start,
                            "source_duration": broll_duration,
                            "volume": 0.0,
                            "transition_in": transition,
                            "transition_out": transition,
                            "metadata": {
                                "ai_plan": True,
                                "broll": True,
                                "source_intelligence_id": best[
                                    "intelligence_id"
                                ],
                                "source_observation_index": best[
                                    "observation_index"
                                ],
                                "broll_relevance_score": best[
                                    "relevance_score"
                                ],
                                "replaces_primary_visual": True,
                                "source_asset_kind": (
                                    (broll_asset or {}).get("kind")
                                ),
                                "still_image_hold": (
                                    (broll_asset or {}).get("kind") == "image"
                                ),
                                "rhythm_snapped": rhythm_event is not None,
                                "rhythm_source_time": (
                                    rhythm_event.get("source_time")
                                    if rhythm_event
                                    else None
                                ),
                                "rhythm_strength": (
                                    rhythm_event.get("strength")
                                    if rhythm_event
                                    else None
                                ),
                                "rhythm_signal": (
                                    rhythm_event.get("signal")
                                    if rhythm_event
                                    else None
                                ),
                                "rhythm_bpm": (
                                    rhythm_event.get("bpm")
                                    if rhythm_event
                                    else None
                                ),
                                "rhythm_confidence": (
                                    rhythm_event.get("confidence")
                                    if rhythm_event
                                    else None
                                ),
                                "transition_strategy": fade_meta.get(
                                    "strategy"
                                ),
                                "transition_fade_ticks": fade_ticks,
                                "transition_fade_sec": fade_meta.get(
                                    "planned_fade_sec"
                                ),
                            },
                        },
                        "reason": (
                            f"Grounded B-roll from {best['asset_id']} at "
                            f"{best['time']:.3f}s matched this spoken "
                            f"highlight with similarity "
                            f"{best['relevance_score']:.3f}"
                            + (
                                " and its entrance was snapped to a "
                                "nearby measured audio onset"
                                if rhythm_event
                                else ""
                            )
                            + (
                                f" with {fade_meta.get('strategy')} "
                                "fade transitions"
                                if fade_ticks > 0
                                else ""
                            )
                        ),
                    }
                )

        if body.include_captions and (not visual_only or process_mode or action_mode):
            from services.output_languages import source_language_code
            prefs=body.output_languages
            uses_narration=(prefs.caption_source=="narration" or
                            (prefs.caption_source=="auto" and bool(prefs.voiceover_language)))
            granularity="phrase" if uses_narration else prefs.caption_granularity
            language=source_language_code(record.get("language"))
            try:
                measured_cues = verified_source_cues(
                    record=record, source_ranges=source_segments,
                    timeline_start=candidate_timeline_start,
                    ticks_per_second=ticks_per_second, granularity=granularity,
                )
            except SpeechQualityError as exc:
                raise HTTPException(422, detail={"error": {
                    "code": "planner.caption_coverage", "message": str(exc),
                }}) from exc
            for cue in measured_cues:
                operations.append({
                    "operation": "add_caption",
                    "payload": {
                        "sequence_id": sequence["id"],
                        "start": cue["start"],
                        "duration": cue["duration"],
                        "text": cue["text"],
                        "style": {
                            "source": "transcript",
                            "narrative_role": role,
                            "speaker": cue.get("speaker") or candidate.get("primary_speaker"),
                            **learned_caption_style,
                            "timing_quality": cue["timing_quality"],
                            **({"measured_word_spans":cue["measured_word_spans"]} if cue.get("measured_word_spans") else {}),
                            "caption_granularity": granularity,
                            "original_language": language,
                        },
                    },
                    "reason": "Speech caption mapped from measured source timing to retained footage",
                })

    story_beats = build_story_beats(
        ordered_candidates=ordered,
        project_intelligence=project_intelligence,
        target_duration_sec=body.target_duration_sec,
    )

    if music_asset:
        output_duration = timeline_cursor
        music_source_start = round(
            body.music_source_start_sec * ticks_per_second
        )
        music_duration_ticks = round(
            float(music_asset.get("duration_sec") or 0.0)
            * ticks_per_second
        )
        if output_duration <= 0:
            raise HTTPException(
                status_code=422,
                detail={
                    "error": {
                        "code": "planner.empty_output",
                        "message": "Music cannot be added to an empty output timeline",
                    }
                },
            )
        if music_source_start + output_duration > music_duration_ticks + 1:
            raise HTTPException(
                status_code=422,
                detail={
                    "error": {
                        "code": "planner.music_asset_too_short",
                        "message": (
                            "Selected music does not have enough remaining "
                            "duration to cover the planned output"
                        ),
                        "asset_id": music_asset["id"],
                        "required_duration_sec": round(
                            output_duration / ticks_per_second,
                            3,
                        ),
                        "source_start_sec": body.music_source_start_sec,
                    }
                },
            )

        music_alignment = None
        if body.music_beat_sync:
            music_source_start,music_alignment=await align_music(music_asset,operations,start_tick=music_source_start,
                duration_ticks=output_duration,ticks_per_second=ticks_per_second,retime_visuals=body.music_retime_visuals)
            if body.music_retime_visuals:
                for candidate in ordered:
                    parts=[op["payload"] for op in operations if op["operation"]=="add_clip" and
                           (op["payload"].get("metadata") or {}).get("source_intelligence_id")==candidate["intelligence_id"] and
                           (op["payload"].get("metadata") or {}).get("source_unit_index")==candidate["unit_index"]]
                    if parts:
                        candidate["planned_duration_sec"]=round(sum(p["duration"] for p in parts)/ticks_per_second,3)
        music_fade_ticks, music_fade_meta = bounded_fade_ticks(
            clip_duration_ticks=output_duration,
            ticks_per_second=ticks_per_second,
            requested_fade_sec=body.music_fade_sec,
        )
        music_transition = (
            {"kind": "fade", "duration": music_fade_ticks}
            if music_fade_ticks > 0
            else None
        )
        operations.append(
            {
                "operation": "add_music_bed",
                "payload": {
                    "sequence_id": sequence["id"],
                    "track_id": audio_track["id"],
                    "asset_id": music_asset["id"],
                    "timeline_start": 0,
                    "duration": output_duration,
                    "source_start": music_source_start,
                    "source_duration": output_duration,
                    "volume": body.music_volume,
                    "transition_in": music_transition,
                    "transition_out": music_transition,
                    "metadata": {
                        "ai_plan": True,
                        "music_bed": True,
                        "user_selected_music": True,
                        "music_volume": body.music_volume,
                        "music_source_start_sec": music_source_start/ticks_per_second,
                        **({"music_alignment":music_alignment} if music_alignment else {}),
                        "transition_strategy": music_fade_meta.get("strategy"),
                        "transition_fade_ticks": music_fade_ticks,
                        "transition_fade_sec": music_fade_meta.get(
                            "planned_fade_sec"
                        ),
                    },
                },
                "reason": (
                    "User-selected music bed placed under the complete "
                    "planned output with deterministic volume and fades"
                    + (f"; music onset alignment: {music_alignment['matched_cuts']}/{music_alignment['total_cuts']} cuts within 75ms" if music_alignment else "")
                ),
            }
        )

    assign_operation_ids(operations)
    now = utc_now()
    plan = {
        "id": str(uuid.uuid4()),
        "project_id": project["id"],
        "user_id": user_id,
        "project_state_version": state["version"],
        "status": "proposed",
        "objective": objective,
        "target_duration_sec": body.target_duration_sec,
        "candidates": ordered,
        "operations": operations,
        "broll_recommendations": broll_recommendations,
        "project_intelligence_id": project_intelligence.get("id"),
        "project_intelligence_summary": project_intelligence.get("summary") or "",
        "project_topics": project_intelligence.get("topic_clusters") or [],
        "story_beats": story_beats,
        "creator_memory_id": creator_memory.get("id"),
        "creator_memory_summary": creator_memory.get("summary") or "",
        "creator_memory_preferences": creator_memory.get("preferences") or {},
        "creator_memory_confidence": creator_memory.get("confidence") or {},
        "creator_memory_evidence_count": int(creator_memory.get("evidence_count") or 0),
        "audience_profile": narrative.get("audience_profile") or {},
        "narrative_summary": str(
            narrative.get("narrative_summary") or ""
        ),
        "caption_suggestion": str(
            narrative.get("caption_suggestion") or ""
        ),
        "cta_suggestion": str(narrative.get("cta_suggestion") or ""),
        "narrative_provider": narrative.get("provider"),
        "narrative_model": narrative.get("model"),
        "evaluation": {},
        "director_mode": body.director_mode,
        "director_brief": director_brief,
        "source_mix": director_brief.get("source_mix") or [],
        "created_at": now,
        "updated_at": now,
    }
    plan["evaluation"] = evaluate_plan(plan)
    return plan
