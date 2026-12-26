"""Create-With-Me constrained edit proposal and atomic apply endpoints."""
from __future__ import annotations

import copy
import hashlib
import json
import uuid
from datetime import timedelta
from pymongo.errors import DuplicateKeyError

from fastapi import APIRouter, Depends, HTTPException

from core.config import settings
from services.ai_meter import project_ai_scope
from services.ai_consent import require_ai_consent
from core.deps import get_current_user
from core.security import utc_now
from db.mongo import get_db
from models.constrained_edit import (
    ApplyConstrainedEditRequest,
    ConstrainedEditProposalOut,
    CreateConstrainedEditRequest,
)
from models.project_state import ProjectStateDocument, ProjectStateOut
from routers.project_state import _get_or_create_state
from services.constrained_editing import (
    apply_constrained_operations,
    build_constrained_proposal,
)
from services.creator_memory import refresh_creator_memory
from services.edit_intent_language import interpret_edit, direct_edit_instruction
from services.output_languages import caption_language_revision
from services.voiceover_revision import build_voiceover_revision, parse_voiceover_command
from services.rate_limit import enforce_rate_limit
from services.semantic_broll_editing import build_semantic_broll_replacements
from services.qa_fix_planning import build_qa_fix_proposal

router = APIRouter(prefix="/projects", tags=["constrained-edits"])


def _error(code: str, message: str, status: int = 422) -> HTTPException:
    return HTTPException(
        status_code=status,
        detail={"error": {"code": code, "message": message}},
    )


@router.post(
    "/{project_id}/constrained-edits",
    response_model=ConstrainedEditProposalOut,
)
async def create_constrained_edit(
    project_id: str,
    body: CreateConstrainedEditRequest,
    user: dict = Depends(get_current_user),
) -> ConstrainedEditProposalOut:
    state = await _get_or_create_state(project_id, user["id"])
    if body.sequence_id:
        if not any(s["id"] == body.sequence_id for s in state["sequences"]):
            raise _error("edit.sequence_not_found", "Sequence not found",404)
        state = {**state,"active_sequence_id":body.sequence_id}
    # A lost response or repeated tap must not re-run AI interpretation of
    # an already prepared request on the exact same version and reel.
    signature=hashlib.sha256(json.dumps([1,body.instruction.strip(),body.locale,
        body.scope_start_sec,body.scope_end_sec],ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
    pending_selector={"project_id":project_id,"user_id":user["id"],
        "sequence_id":state["active_sequence_id"],"project_state_version":state["version"],
        "status":"proposed","request_signature":signature}
    existing=await get_db().ai_constrained_edit_proposals.find_one(pending_selector,{"_id":0},
        sort=[("created_at",-1)])
    if existing:
        return ConstrainedEditProposalOut(**existing)
    # Database-backed single-flight, across API workers. Fence release with
    # a random token. Expired leases can be reclaimed after a process dies.
    db=get_db()
    lock_key="edit:"+hashlib.sha256(json.dumps([user["id"],project_id,
        state["active_sequence_id"],state["version"],signature],separators=(",",":")).encode()).hexdigest()
    token=uuid.uuid4().hex
    now=utc_now()
    try:
        await db.ai_analysis_locks.update_one(
            {"_id":lock_key,"expires_at":{"$lte":now}},
            {"$set":{"token":token,"user_id":user["id"],"project_id":project_id,
                     "expires_at":now+timedelta(minutes=20)}},upsert=True)
    except DuplicateKeyError:
        existing=await db.ai_constrained_edit_proposals.find_one(pending_selector,{"_id":0})
        if existing:
            return ConstrainedEditProposalOut(**existing)
        raise _error("edit.in_progress","This change is already being prepared. Reopen the reel to review it.",409)
    try:
        existing=await db.ai_constrained_edit_proposals.find_one(pending_selector,{"_id":0})
        if existing:
            return ConstrainedEditProposalOut(**existing)
        return await _prepare_locked_edit(project_id,body,user,state,signature,lock_key,token)
    finally:
        await db.ai_analysis_locks.delete_one({"_id":lock_key,"token":token})


async def _prepare_locked_edit(project_id,body,user,state,signature,lock_key,token):
    instruction = body.instruction
    localized_interpretation = None
    try:
        # Only the new conversational client opts into the paid adapter. Legacy callers retain their existing deterministic behavior.
        direct_variant=instruction.strip().lower() in {"create new variant","make a completely new variant while preserving this reel"}
        direct=direct_edit_instruction(instruction,body.locale) if body.locale else None
        if direct:
            instruction,localized_interpretation=direct
        elif body.locale and settings.OPENAI_API_KEY and not direct_variant and not parse_voiceover_command(instruction):
            if not settings.AI_FEATURES_ENABLED:
                raise _error("ai.disabled", "AI editing is temporarily unavailable", 503)
            await require_ai_consent(user["id"])
            await enforce_rate_limit(
                scope="ai.locale_edit", key=user["id"], limit=settings.AI_PLAN_RATE_LIMIT,
                window_seconds=settings.EXPENSIVE_ACTION_RATE_WINDOW_SEC,
            )
            sequence = next((s for s in state.get("sequences", []) if s.get("id") == state.get("active_sequence_id")), {})
            history = await get_db().ai_constrained_edit_proposals.find(
                {"project_id": project_id, "user_id": user["id"], "status": "applied",
                 "sequence_id": state["active_sequence_id"]},
                {"_id": 0, "instruction": 1, "normalized_instruction": 1,
                 "applied_project_state_version": 1, "interpreted_intents": 1},
            ).sort("updated_at", -1).to_list(8)
            # History is bounded, user- and sequence-scoped, and persists across
            # app restarts. The current state remains the source of truth.
            prior = history[0] if history else None
            context = {"tracks": [{"kind": t.get("kind"), "clip_count": len(t.get("clips", []))}
                                  for t in sequence.get("tracks", [])],
                       "caption_count": len(sequence.get("captions", [])),
                       "last_applied_request": prior,
                       "recent_applied_requests": list(reversed(history)),
                       "current_state_version": state["version"],
                       "scope_start_sec": body.scope_start_sec, "scope_end_sec": body.scope_end_sec}
            with project_ai_scope(user["id"], project_id):
                instruction, localized_interpretation = await interpret_edit(body.instruction, body.locale, context=context)
        language_cache = {}
        if parse_voiceover_command(instruction):
            await enforce_rate_limit(scope="ai.narration_revision",key=user["id"],
                limit=settings.AI_PLAN_RATE_LIMIT,window_seconds=settings.EXPENSIVE_ACTION_RATE_WINDOW_SEC)
        with project_ai_scope(user["id"], project_id):
            narration_proposal = await build_voiceover_revision(
                project_id=project_id,user_id=user["id"],state=state,instruction=instruction,
                scope_start_sec=body.scope_start_sec,scope_end_sec=body.scope_end_sec)
        if narration_proposal is not None:
            proposal = narration_proposal
        else:
            with project_ai_scope(user["id"], project_id):
                language_revision = await caption_language_revision(
                    user_id=user["id"], project_id=project_id, state=state,
                    instruction=instruction, scope_start_sec=body.scope_start_sec,
                    scope_end_sec=body.scope_end_sec,
                )
                language_cache = {}
                if language_revision is not None:
                    additional_intents, additional_operations, language_cache = language_revision
                else:
                    additional_intents, additional_operations = await build_semantic_broll_replacements(
                        project_id=project_id,
                        user_id=user["id"],
                        state=state,
                        instruction=instruction,
                        scope_start_sec=body.scope_start_sec,
                        scope_end_sec=body.scope_end_sec,
                    )
            proposal = build_constrained_proposal(
                project_id=project_id,
                user_id=user["id"],
                state=state,
                instruction=instruction,
                scope_start_sec=body.scope_start_sec,
                scope_end_sec=body.scope_end_sec,
                additional_intents=additional_intents,
                additional_operations=additional_operations,
            )
    except ValueError as exc:
        raise _error("constrained_edit.unsupported_or_empty", str(exc)) from exc

    now = utc_now()
    proposal = {
        "id": str(uuid.uuid4()),
        **proposal,
        **language_cache,
        "sequence_id":state["active_sequence_id"],
        "request_signature":signature,
        "instruction": body.instruction,
        "normalized_instruction": instruction if localized_interpretation else None,
        "localized_interpretation": localized_interpretation,
        "created_at": now,
        "updated_at": now,
        "applied_project_state_version": None,
        "applied_operation_ids": [],
        "skipped_operation_ids": [],
    }
    # Reject stale in-flight results instead of displaying an unusable proposal.
    current=await _get_or_create_state(project_id,user["id"])
    if current["version"]!=state["version"]:
        raise _error("project_state.version_conflict","The reel changed while the request was prepared. Try again on the current edit.",409)
    if not await get_db().ai_analysis_locks.find_one({"_id":lock_key,"token":token,
            "expires_at":{"$gt":utc_now()}},{"_id":1}):
        raise _error("edit.lease_expired","The edit preparation expired. Reopen the project before trying again.",409)
    await get_db().ai_constrained_edit_proposals.insert_one(copy.deepcopy(proposal))
    return ConstrainedEditProposalOut(**proposal)


@router.get(
    "/{project_id}/constrained-edits",
    response_model=list[ConstrainedEditProposalOut],
)
async def list_constrained_edits(
    project_id: str,
    sequence_id: str | None = None,
    user: dict = Depends(get_current_user),
) -> list[ConstrainedEditProposalOut]:
    # Ownership is enforced by the canonical state lookup.
    await _get_or_create_state(project_id, user["id"])
    docs = await get_db().ai_constrained_edit_proposals.find(
        {"project_id": project_id, "user_id": user["id"],
         **({"sequence_id": sequence_id} if sequence_id else {})},
        {"_id": 0},
    ).sort("created_at", -1).limit(50).to_list(50)
    return [ConstrainedEditProposalOut(**doc) for doc in docs]


@router.post(
    "/{project_id}/exports/{export_id}/qa-fix-proposal",
    response_model=ConstrainedEditProposalOut,
)
async def create_qa_fix_proposal(
    project_id: str,
    export_id: str,
    user: dict = Depends(get_current_user),
) -> ConstrainedEditProposalOut:
    db = get_db()
    state = await _get_or_create_state(project_id, user["id"])
    export_doc = await db.exports.find_one(
        {
            "id": export_id,
            "project_id": project_id,
            "user_id": user["id"],
        },
        {"_id": 0},
    )
    if not export_doc:
        raise _error("qa_fix.export_not_found", "Export not found", 404)
    if export_doc.get("status") != "completed" or not export_doc.get("qa_report"):
        raise _error(
            "qa_fix.export_not_ready",
            "Export QA is not available yet",
            409,
        )
    from services.preview_policy import artifact_matches_plan
    from services.render_plan import compile_render_plan
    current_plan=await compile_render_plan(project_id=project_id,user_id=user["id"],sequence_id=export_doc["sequence_id"])
    if current_plan.project_state_version!=state["version"] or not artifact_matches_plan(export_doc,current_plan):
        raise HTTPException(
            status_code=409,
            detail={
                "error": {
                    "code": "qa_fix.stale_export",
                    "message": (
                        "The timeline changed after this export. Render the current "
                        "ProjectState before building QA fixes."
                    ),
                    "export_version": export_doc.get("project_state_version"),
                    "current_version": state["version"],
                }
            },
        )

    try:
        proposal = build_qa_fix_proposal(
            project_id=project_id,
            user_id=user["id"],
            state=state,
            export_doc=export_doc,
        )
    except ValueError as exc:
        raise _error("qa_fix.no_safe_fixes", str(exc)) from exc

    now = utc_now()
    proposal = {
        "id": str(uuid.uuid4()),
        **proposal,
        "created_at": now,
        "updated_at": now,
        "applied_project_state_version": None,
        "applied_operation_ids": [],
        "skipped_operation_ids": [],
        "source_export_id": export_id,
        "sequence_id": export_doc["sequence_id"],
    }
    await db.ai_constrained_edit_proposals.insert_one(copy.deepcopy(proposal))
    return ConstrainedEditProposalOut(**proposal)


@router.post(
    "/{project_id}/constrained-edits/{proposal_id}/apply",
    response_model=ProjectStateOut,
)
async def apply_constrained_edit(
    project_id: str,
    proposal_id: str,
    body: ApplyConstrainedEditRequest,
    user: dict = Depends(get_current_user),
) -> ProjectStateOut:
    db = get_db()
    proposal = await db.ai_constrained_edit_proposals.find_one(
        {
            "id": proposal_id,
            "project_id": project_id,
            "user_id": user["id"],
            "status": "proposed",
        },
        {"_id": 0},
    )
    if not proposal:
        raise _error("constrained_edit.not_found", "Edit proposal not found", 404)

    state = await _get_or_create_state(project_id, user["id"])
    expected = int(body.expected_version)
    if state["version"] != expected or proposal["project_state_version"] != expected:
        raise HTTPException(
            status_code=409,
            detail={
                "error": {
                    "code": "project_state.version_conflict",
                    "message": "Timeline changed after this AI proposal was created",
                    "current_version": state["version"],
                }
            },
        )

    all_operations = proposal.get("operations") or []
    available_ids = {operation["id"] for operation in all_operations}
    selected_ids = (
        list(dict.fromkeys(body.operation_ids))
        if body.operation_ids is not None
        else [operation["id"] for operation in all_operations]
    )
    if any(operation_id not in available_ids for operation_id in selected_ids):
        raise _error(
            "constrained_edit.invalid_operation_selection",
            "One or more selected operations do not belong to this proposal",
        )
    selected = [
        operation for operation in all_operations if operation["id"] in selected_ids
    ]
    if not selected:
        raise _error("constrained_edit.empty_selection", "Select at least one change")

    narration_operations = [op for op in selected if op.get("operation")=="add_reviewed_voiceover"]
    if narration_operations:
        if len(all_operations)!=1 or len(selected)!=1:
            raise _error("constrained_edit.narration_atomic","Narration and disclosure must be applied together.")
        payload=narration_operations[0]["payload"]
        clip=payload["clip"]
        asset=await db.assets.find_one({"id":clip["asset_id"],"user_id":user["id"],
            "project_id":project_id,"kind":"audio","purpose":{"$ne":"reference"},
            "processing_status":"ready","upload_status":"uploaded"},{"_id":0})
        seq=next((s for s in state["sequences"] if s["id"]==payload["sequence_id"]),None)
        if not asset or not seq or not (asset.get("media_metadata") or {}).get("generated_voiceover"):
            raise _error("constrained_edit.narration_unavailable","Generated narration is no longer available.",409)
        tb=seq["timebase"]
        tps=tb["numerator"]/tb["denominator"]
        if (asset.get("language")!=(clip.get("metadata") or {}).get("output_language")
            or clip["source_start"]+clip["source_duration"]>round(float(asset.get("duration_sec") or 0)*tps)+1):
            raise _error("constrained_edit.narration_changed","The generated narration source changed.",409)

    replacement_operations = [
        operation
        for operation in selected
        if operation.get("operation") == "replace_broll"
    ]
    if replacement_operations:
        replacement_asset_ids = sorted(
            {
                str((operation.get("payload") or {}).get("asset_id") or "")
                for operation in replacement_operations
            }
            - {""}
        )
        assets = await db.assets.find(
            {
                "id": {"$in": replacement_asset_ids},
                "user_id": user["id"],
                "processing_status": "ready",
                "kind": "video",
                "purpose": {"$ne": "reference"},
            },
            {"_id": 0, "id": 1, "duration_sec": 1},
        ).to_list(len(replacement_asset_ids))
        assets_by_id = {asset["id"]: asset for asset in assets}
        if set(replacement_asset_ids) != set(assets_by_id):
            raise _error(
                "constrained_edit.replacement_asset_unavailable",
                "A proposed replacement B-roll asset is no longer ready or available",
                409,
            )

        sequence_by_id = {
            sequence["id"]: sequence for sequence in state.get("sequences") or []
        }
        for operation in replacement_operations:
            payload = operation.get("payload") or {}
            sequence = sequence_by_id.get(str(payload.get("sequence_id") or ""))
            asset = assets_by_id.get(str(payload.get("asset_id") or ""))
            if not sequence or not asset:
                raise _error(
                    "constrained_edit.replacement_source_changed",
                    "A proposed B-roll replacement source is no longer valid",
                    409,
                )
            timebase = sequence.get("timebase") or {}
            tps = float(timebase.get("numerator") or 1000) / float(
                timebase.get("denominator") or 1
            )
            source_end = int(payload.get("source_start") or 0) + int(
                payload.get("source_duration") or 0
            )
            duration_ticks = round(float(asset.get("duration_sec") or 0.0) * tps)
            if source_end > duration_ticks + 1:
                raise _error(
                    "constrained_edit.replacement_source_out_of_bounds",
                    "A proposed B-roll replacement source range is no longer available",
                    409,
                )

    try:
        candidate = apply_constrained_operations(state=state, operations=selected)
    except ValueError as exc:
        raise _error("constrained_edit.invalid_mutation", str(exc), 409) from exc

    now = utc_now()
    candidate["version"] = state["version"] + 1
    candidate["updated_at"] = now
    candidate = ProjectStateDocument(**candidate).model_dump()

    result = await db.project_states.replace_one(
        {
            "project_id": project_id,
            "user_id": user["id"],
            "version": expected,
        },
        candidate,
    )
    if result.modified_count != 1:
        latest = await db.project_states.find_one(
            {"project_id": project_id, "user_id": user["id"]},
            {"_id": 0, "version": 1},
        )
        raise HTTPException(
            status_code=409,
            detail={
                "error": {
                    "code": "project_state.version_conflict",
                    "message": "Timeline changed while the proposal was being applied",
                    "current_version": (latest or {}).get("version", expected),
                }
            },
        )

    selected_set = set(selected_ids)
    skipped_ids = [
        operation["id"]
        for operation in all_operations
        if operation["id"] not in selected_set
    ]
    await db.edit_operations.insert_one(
        {
            "id": str(uuid.uuid4()),
            "project_id": project_id,
            "user_id": user["id"],
            "from_version": expected,
            "to_version": candidate["version"],
            "operation": "apply_constrained_ai_edit",
            "payload": {
                "proposal_id": proposal_id,
                "instruction": proposal["instruction"],
                "applied_operation_ids": selected_ids,
                "skipped_operation_ids": skipped_ids,
            },
            "created_at": now,
        }
    )
    await db.project_state_versions.insert_one(
        {
            **copy.deepcopy(candidate),
            "snapshot_created_at": now,
            "operation": f"apply_constrained_ai_edit:{proposal_id}",
        }
    )
    await db.ai_constrained_edit_proposals.update_one(
        {"id": proposal_id, "user_id": user["id"], "status": "proposed"},
        {
            "$set": {
                "status": "applied",
                "applied_project_state_version": candidate["version"],
                "applied_operation_ids": selected_ids,
                "skipped_operation_ids": skipped_ids,
                "updated_at": now,
            }
        },
    )
    await refresh_creator_memory(user_id=user["id"])
    return ProjectStateOut(**candidate)
