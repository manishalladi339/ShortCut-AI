"""Lightweight measurable planner-quality checks."""
from __future__ import annotations


def _candidate_duration(item: dict) -> float:
    planned = item.get("planned_duration_sec")
    if planned is not None:
        return max(0.0, float(planned))
    return max(
        0.0,
        float(item["end"]) - float(item["start"]),
    )


def _max_speaker_run(candidates: list[dict]) -> int:
    maximum = 0
    current_speaker: str | None = None
    current_run = 0
    for item in candidates:
        speaker = item.get("primary_speaker")
        if not speaker:
            current_speaker = None
            current_run = 0
            continue
        if speaker == current_speaker:
            current_run += 1
        else:
            current_speaker = str(speaker)
            current_run = 1
        maximum = max(maximum, current_run)
    return maximum


def _transitions_valid(payload: dict) -> bool:
    duration = int(payload.get("duration") or 0)
    for field in ("transition_in", "transition_out"):
        transition = payload.get(field)
        if transition is None:
            continue
        transition_duration = int(transition.get("duration") or 0)
        if (
            transition.get("kind") != "fade"
            or transition_duration <= 0
            or transition_duration > duration
        ):
            return False
    return True


def _ducking_valid(payload: dict) -> bool:
    ducking = payload.get("ducking")
    if ducking is None:
        return True
    try:
        threshold = float(ducking.get("threshold"))
        ratio = float(ducking.get("ratio"))
        attack_ms = float(ducking.get("attack_ms"))
        release_ms = float(ducking.get("release_ms"))
        makeup = float(ducking.get("makeup", 1.0))
    except (AttributeError, TypeError, ValueError):
        return False
    return (
        isinstance(ducking.get("enabled"), bool)
        and 0.00097563 <= threshold <= 1.0
        and 1.0 <= ratio <= 20.0
        and 0.01 <= attack_ms <= 2000.0
        and 0.01 <= release_ms <= 9000.0
        and 1.0 <= makeup <= 64.0
    )


def _transform_valid(payload: dict) -> bool:
    transform = payload.get("transform")
    if transform is None:
        return True
    try:
        scale = float(transform.get("scale", 1.0))
        position_x = float(transform.get("position_x", 0.0))
        position_y = float(transform.get("position_y", 0.0))
        rotation = float(transform.get("rotation_deg", 0.0))
        opacity = float(transform.get("opacity", 1.0))
    except (AttributeError, TypeError, ValueError):
        return False
    return (
        0.01 < scale <= 10.0
        and -3600.0 <= rotation <= 3600.0
        and 0.0 <= opacity <= 1.0
        and abs(position_x) < 100000.0
        and abs(position_y) < 100000.0
    )


def evaluate_plan(plan: dict) -> dict:
    candidates = plan.get("candidates") or []
    operations = plan.get("operations") or []
    candidate_keys = {
        (item["asset_id"], item["unit_index"], item.get("source_kind", "transcript"))
        for item in candidates
    }

    selected_duration_sec = round(
        sum(_candidate_duration(item) for item in candidates),
        3,
    )
    dead_air_removed_sec = round(
        sum(
            max(0.0, float(item.get("dead_air_removed_sec") or 0.0))
            for item in candidates
        ),
        3,
    )
    scores = [
        float(item.get("final_score", 0.0))
        for item in candidates
    ]
    roles = [
        str(item.get("narrative_role") or "")
        for item in candidates
    ]
    primary_speakers = [
        str(item.get("primary_speaker"))
        for item in candidates
        if item.get("primary_speaker")
    ]
    speaker_switches = sum(
        1
        for previous, current in zip(
            primary_speakers,
            primary_speakers[1:],
        )
        if previous != current
    )

    grounded = True
    transitions_valid = True
    ducking_valid = True
    transforms_valid = True
    for operation in operations:
        operation_type = operation.get("operation")
        payload = operation.get("payload") or {}
        metadata = payload.get("metadata") or {}

        if operation_type == "add_clip":
            key = (
                payload.get("asset_id"),
                metadata.get("source_unit_index"),
                metadata.get("source_kind", "transcript"),
            )
            if key not in candidate_keys:
                grounded = False
            transforms_valid = transforms_valid and _transform_valid(payload)
            reframe = metadata.get("reframe")
            if reframe is not None:
                if (
                    reframe.get("observation_index") is None
                    or reframe.get("identity_claimed") is not False
                    or float(reframe.get("confidence") or 0.0) <= 0.0
                ):
                    grounded = False

        elif operation_type == "add_broll_overlay":
            if (
                not payload.get("asset_id")
                or not metadata.get("source_intelligence_id")
                or metadata.get("source_observation_index") is None
            ):
                grounded = False
            transitions_valid = (
                transitions_valid and _transitions_valid(payload)
            )

        elif operation_type == "add_music_bed":
            if (
                not payload.get("asset_id")
                or not metadata.get("music_bed")
                or not metadata.get("user_selected_music")
            ):
                grounded = False
            volume = float(payload.get("volume", -1.0))
            if volume < 0.0 or volume > 1.0:
                grounded = False
            transitions_valid = (
                transitions_valid and _transitions_valid(payload)
            )
            ducking_valid = ducking_valid and _ducking_valid(payload)

        elif operation_type == "add_voiceover":
            if not payload.get("asset_id") or not metadata.get("voiceover") or not metadata.get("ai_generated"):
                grounded = False
            if not 0.0 <= float(payload.get("volume", -1.0)) <= 1.0:
                grounded = False

        elif operation_type == "add_caption":
            style = payload.get("style") or {}
            if style.get("source") not in {"transcript", "generated_overlay", "voiceover_disclosure", "narration_transcript"}:
                grounded = False

    story_beats = plan.get("story_beats") or []
    story_evidence_keys = [
        key
        for beat in story_beats
        for key in (beat.get("evidence_keys") or [])
    ]
    valid_story_keys = {
        item.get("process_evidence_key") or f"{item['asset_id']}:{item['unit_index']}"
        for item in candidates
    }
    story_beats_grounded = (
        all(key in valid_story_keys for key in story_evidence_keys)
        and len(story_evidence_keys) == len(set(story_evidence_keys))
        and set(story_evidence_keys) == valid_story_keys
    ) if candidates else not story_evidence_keys

    smart_reframed_clip_count = sum(
        1
        for operation in operations
        if operation.get("operation") == "add_clip"
        and bool(
            ((operation.get("payload") or {}).get("metadata") or {}).get("reframe")
        )
    )
    primary_clip_part_count = sum(
        1
        for operation in operations
        if operation.get("operation") == "add_clip"
    )
    rhythm_snapped_overlay_count = sum(
        1
        for operation in operations
        if operation.get("operation") == "add_broll_overlay"
        and bool(
            ((operation.get("payload") or {}).get("metadata") or {}).get(
                "rhythm_snapped"
            )
        )
    )
    faded_overlay_count = sum(
        1
        for operation in operations
        if operation.get("operation") == "add_broll_overlay"
        and (operation.get("payload") or {}).get("transition_in")
        and (operation.get("payload") or {}).get("transition_out")
    )
    music_bed_count = sum(
        1
        for operation in operations
        if operation.get("operation") == "add_music_bed"
    )
    ducked_music_bed_count = sum(
        1
        for operation in operations
        if operation.get("operation") == "add_music_bed"
        and bool(((operation.get("payload") or {}).get("ducking") or {}).get("enabled"))
    )

    return {
        "operation_count": len(operations),
        "selected_duration_sec": selected_duration_sec,
        "dead_air_removed_sec": dead_air_removed_sec,
        "primary_clip_part_count": primary_clip_part_count,
        "smart_reframed_clip_count": smart_reframed_clip_count,
        "rhythm_snapped_overlay_count": rhythm_snapped_overlay_count,
        "faded_overlay_count": faded_overlay_count,
        "music_bed_count": music_bed_count,
        "ducked_music_bed_count": ducked_music_bed_count,
        "transitions_valid": transitions_valid,
        "ducking_valid": ducking_valid,
        "transforms_valid": transforms_valid,
        "average_highlight_score": (
            round(sum(scores) / len(scores), 4)
            if scores
            else 0.0
        ),
        "hook_present": "hook" in roles,
        "payoff_present": "payoff" in roles,
        "all_operations_grounded": grounded,
        "candidate_count": len(candidates),
        "story_beat_count": len(story_beats),
        "story_beats_grounded": story_beats_grounded,
        "project_topic_count": len(plan.get("project_topics") or []),
        "speaker_count": len(set(primary_speakers)),
        "speaker_switch_count": speaker_switches,
        "max_same_speaker_run": _max_speaker_run(candidates),
    }
