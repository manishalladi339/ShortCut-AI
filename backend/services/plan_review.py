"""Human-review helpers for applying AI edit-plan operations safely."""
from __future__ import annotations

import uuid


class PlanReviewError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def assign_operation_ids(operations: list[dict]) -> list[dict]:
    """Ensure newly generated operations have stable IDs inside their plan."""
    seen: set[str] = set()
    for operation in operations:
        operation_id = str(operation.get("id") or "").strip()
        if not operation_id or operation_id in seen:
            operation_id = str(uuid.uuid4())
            operation["id"] = operation_id
        seen.add(operation_id)
    return operations


def select_reviewed_operations(
    operations: list[dict],
    requested_ids: list[str] | None,
) -> tuple[list[dict], list[str], list[str]]:
    """Select reviewed operations while preserving the canonical primary story.

    Granular review may omit optional B-roll/caption operations. Primary
    add_clip operations are treated as one atomic story/timing group because
    captions and overlays are positioned against that output timeline.
    """
    if requested_ids is None:
        _validate_narration_review(operations,operations)
        ids = [
            str(operation.get("id"))
            for operation in operations
            if operation.get("id")
        ]
        return list(operations), ids, []

    if len(requested_ids) != len(set(requested_ids)):
        raise PlanReviewError(
            "planner.duplicate_operation_selection",
            "Operation selection contains duplicate IDs",
        )

    if any(not operation.get("id") for operation in operations):
        raise PlanReviewError(
            "planner.plan_not_reviewable",
            "This older AI plan has no operation IDs; regenerate it for granular review",
        )

    by_id = {str(operation["id"]): operation for operation in operations}
    unknown = sorted(set(requested_ids) - set(by_id))
    if unknown:
        raise PlanReviewError(
            "planner.unknown_operation_selection",
            f"Selected operation IDs are not part of this plan: {', '.join(unknown)}",
        )

    selected_set = set(requested_ids)
    primary_ids = {
        str(operation["id"])
        for operation in operations
        if operation.get("operation") == "add_clip"
    }
    if primary_ids and not primary_ids.issubset(selected_set):
        raise PlanReviewError(
            "planner.primary_story_partial_selection",
            "Primary story clips must be applied together; review B-roll and captions individually",
        )

    selected = [
        operation
        for operation in operations
        if str(operation["id"]) in selected_set
    ]
    narration_ids = {op["payload"]["asset_id"] for op in selected
                     if op.get("operation") == "add_voiceover"}
    for op in selected:
        style = (op.get("payload") or {}).get("style") or {}
        if style.get("source") == "narration_transcript" and style.get("narration_asset_id") not in narration_ids:
            raise PlanReviewError("planner.narration_caption_dependency",
                                  "Narration subtitles require the associated voiceover.")
    _validate_narration_review(operations,selected)
    applied_ids = [str(operation["id"]) for operation in selected]
    skipped_ids = [
        str(operation["id"])
        for operation in operations
        if str(operation["id"]) not in selected_set
    ]
    return selected, applied_ids, skipped_ids


def _validate_narration_review(all_operations, selected):
    """Never allow synthetic narration without its corresponding disclosure.

    Every initial narration plan currently supports a single voice per
    sequence. Preserve the existing narration-caption dependency check, and
    disallow omission of narration if the primary source was attenuated.
    """
    voices={}
    disclosures={}
    for op in selected:
        payload=op.get("payload") or {}
        sid=payload.get("sequence_id")
        if op.get("operation")=="add_voiceover":
            voices.setdefault(sid,[]).append(payload)
        if op.get("operation")=="add_caption" and (payload.get("style") or {}).get("source")=="voiceover_disclosure":
            disclosures.setdefault(sid,[]).append(payload)
    if set(voices)!=set(disclosures):
        raise PlanReviewError("planner.narration_disclosure_dependency",
                              "AI narration and its disclosure must be applied together.")
    if voices:
        from services.voiceover import DISCLOSURE
        for sid,group in voices.items():
            labels=disclosures[sid]
            if len(group)!=1 or len(labels)!=1:
                raise PlanReviewError("planner.narration_disclosure_dependency","Exactly one disclosure is required for each narrated sequence.")
            voice,label=group[0],labels[0]
            lang=(voice.get("metadata") or {}).get("output_language")
            style=label.get("style") or {}
            if (lang not in DISCLOSURE or label.get("text")!=DISCLOSURE[lang]
                or style.get("output_language")!=lang or style.get("vertical_position")!="voiceover_label"
                or label.get("start")!=voice.get("timeline_start") or not isinstance(label.get("duration"),int)
                or label["duration"]<=0):
                raise PlanReviewError("planner.narration_disclosure_dependency","The AI narration disclosure is missing or altered.")
    planned={op.get("payload",{}).get("sequence_id") for op in all_operations if op.get("operation")=="add_voiceover"}
    for op in selected:
        payload=op.get("payload") or {}
        if (op.get("operation")=="add_clip" and payload.get("sequence_id") in planned-voices.keys()
            and float(payload.get("volume",1.0))<1.0):
            raise PlanReviewError("planner.narration_audio_dependency",
                "Removing narration would leave the original audio reduced or muted. Regenerate without narration.")
        if op.get("operation")=="add_caption" and (payload.get("style") or {}).get("source")=="narration_transcript":
            group=voices.get(payload.get("sequence_id"),[])
            if not any(v.get("asset_id")==payload["style"].get("narration_asset_id") for v in group):
                raise PlanReviewError("planner.narration_caption_dependency",
                                      "Narration subtitles require the associated voiceover.")
