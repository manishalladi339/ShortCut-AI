"""AI edit-plan proposal endpoints.

Plans are proposals only. They never mutate ProjectState automatically.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from core.config import settings
from services.ai_meter import project_ai_scope
from services.ai_consent import require_ai_consent
from services.creation_intent import interpret_creation
from core.deps import get_current_user
from db.mongo import get_db
from models.ai_plan import AIEditPlanOut, ApplyAIEditPlanRequest, CreateAIEditPlanRequest
from models.project_state import ProjectStateOut
from services.ai_edit_planner import build_plan
from services.preserve_source import build_preserved_plan
from services.reference_style import load_reference_style, load_blended_reference_style, apply_reference_style
from services.output_languages import prepare_output_languages
from services.creator_memory import refresh_creator_memory
from services.apply_ai_plan import apply_plan
from services.music_ducking import apply_music_ducking_policy
from services.planner_evaluation import evaluate_plan
from services.instruction_compliance import inspect_requirements
from services.audio_cleanup import apply_source_cleanup
from services.rate_limit import enforce_rate_limit
from services.usage_limits import enforce_daily_ai_plan_limit
from services.repurpose import generate_repurpose_sequences

router = APIRouter(prefix="/projects", tags=["ai-planner"])


@router.post(
    "/{project_id}/ai-plans",
    response_model=AIEditPlanOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_ai_edit_plan(
    project_id: str,
    body: CreateAIEditPlanRequest,
    user: dict = Depends(get_current_user),
) -> AIEditPlanOut:
    if not settings.AI_FEATURES_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": {"code": "ai.disabled", "message": "AI editing is temporarily unavailable"}},
        )
    await enforce_rate_limit(
        scope="ai.plan",
        key=user["id"],
        limit=settings.AI_PLAN_RATE_LIMIT,
        window_seconds=settings.EXPENSIVE_ACTION_RATE_WINDOW_SEC,
    )
    db = get_db()
    project = await db.projects.find_one(
        {"id": project_id, "user_id": user["id"], "archived": False},
        {"_id": 0},
    )
    if not project:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "resource.not_found", "message": "Project not found"}},
        )

    state = await db.project_states.find_one(
        {"project_id": project_id, "user_id": user["id"]},
        {"_id": 0},
    )
    if not state:
        raise HTTPException(
            status_code=409,
            detail={
                "error": {
                    "code": "planner.state_not_initialized",
                    "message": "Open the project state before creating an AI edit plan",
                }
            },
        )

    await enforce_daily_ai_plan_limit(user=user)
    with project_ai_scope(user["id"], project_id):
        if body.locale:
            if not settings.OPENAI_API_KEY:
                raise HTTPException(503, detail="AI is not configured. Quick Cut is still available.")
            await require_ai_consent(user["id"])
            sources = await db.assets.find(
                {"project_id": project_id, "user_id": user["id"], "processing_status": "ready", "purpose": {"$ne": "reference"}},
                {"_id": 0, "id": 1, "filename": 1, "kind": 1, "duration_sec": 1},
            ).to_list(12)
            # Reuse existing analysis to interpret content-aware goals; no
            # additional vision or transcription call is needed.
            records = await db.media_intelligence.find(
                {"project_id": project_id, "user_id": user["id"], "status": "completed",
                 "asset_id": {"$in": [s["id"] for s in sources]}},
                {"_id": 0, "asset_id": 1, "visual_observations": 1, "semantic_units": 1},
            ).sort("updated_at", -1).to_list(36)
            latest = {}
            for record in records:
                latest.setdefault(record["asset_id"], record)
            for source in sources:
                record = latest.get(source.pop("id"), {})
                observations = record.get("visual_observations") or []
                indices = sorted({round(i*(len(observations)-1)/3) for i in range(4)}) if observations else []
                source["observed_actions"] = [
                    str(observations[i].get("description") or "")[:220] for i in indices]
                source["spoken_examples"] = [
                    str(unit.get("text") or "")[:220] for unit in (record.get("semantic_units") or [])[:2]]
            body = await interpret_creation(body, sources)
        if body.audio_cleanup=="isolate_voice":
            from services.voice_isolation import available
            if not available():
                raise HTTPException(503, detail="Voice isolation requires a provisioned local model and runtime. No draft was changed.")
        if body.reel_count > 1:
            raise HTTPException(409, detail={"error": {
                "code": "planner.repurpose_requested", "message": "Create separate reels from one long video.",
                "reel_count": body.reel_count, "repurpose_request": body.model_dump(mode="json")}})
        reference = (await load_blended_reference_style(user["id"], body.reference_asset_ids)
                     if body.reference_asset_ids else
                     await load_reference_style(user["id"], body.reference_asset_id) if body.reference_asset_id else None)
        if body.preserve_all_source:
            plan,body=await build_preserved_plan(project=project,user_id=user["id"],state=state,body=body)
        elif reference:
            plan = await build_plan(project=project, user_id=user["id"], state=state, body=body, reference_style=reference)
        else:
            plan = await build_plan(project=project, user_id=user["id"], state=state, body=body)
        if body.audio_cleanup=="isolate_voice":
            from services.voice_isolation import validate_budget, VoiceIsolationError
            sequence=next(s for s in state["sequences"] if s["id"]==state["active_sequence_id"])
            tps=sequence["timebase"]["numerator"]/sequence["timebase"]["denominator"]
            try:
                validate_budget([op["payload"]["source_duration"]/tps for op in plan["operations"] if op["operation"]=="add_clip"])
            except VoiceIsolationError as exc:
                raise HTTPException(422,detail=str(exc)) from exc
        await prepare_output_languages(plan, state, body.output_languages, include_captions=body.include_captions)
        if reference:
            apply_reference_style(plan, reference, body.objective or "", allow_color=body.reference_color_grading)
            if body.reference_transitions:
                from services.reference_transitions import load_reference_boundaries, apply_boundary_fades
                boundaries=await load_reference_boundaries(user["id"],body.reference_asset_ids or [body.reference_asset_id])
                sequence=next(s for s in state["sequences"] if s["id"]==state["active_sequence_id"])
                tps=sequence["timebase"]["numerator"]/sequence["timebase"]["denominator"]
                apply_boundary_fades(plan["operations"],boundaries,tps)
                plan["reference_style"]={**reference,"boundary_fades":boundaries}
    apply_music_ducking_policy(plan, body)
    apply_source_cleanup(plan, body)
    plan["evaluation"] = evaluate_plan(plan)
    sequence = next(s for s in state["sequences"] if s["id"] == state["active_sequence_id"])
    compliance = inspect_requirements(operations=plan["operations"], body=body,
        ticks_per_second=sequence["timebase"]["numerator"]/sequence["timebase"]["denominator"],
        expected_full_sources=plan.pop("_expected_full_sources",None))
    plan["evaluation"]["instruction_compliance"] = compliance
    if compliance["status"] == "failed":
        raise HTTPException(422, detail={"error": {"code": "planner.instruction_compliance",
            "message": next(i["message"] for i in compliance["issues"] if i["severity"] == "error"),
            "issues": compliance["issues"]}})
    await db.ai_edit_plans.insert_one(plan.copy())
    return AIEditPlanOut(**plan)


@router.get("/{project_id}/ai-plans", response_model=list[AIEditPlanOut])
async def list_ai_edit_plans(
    project_id: str,
    user: dict = Depends(get_current_user),
) -> list[AIEditPlanOut]:
    docs = await (
        get_db().ai_edit_plans.find(
            {"project_id": project_id, "user_id": user["id"]},
            {"_id": 0},
        )
        .sort("created_at", -1)
        .limit(50)
        .to_list(50)
    )
    return [AIEditPlanOut(**doc) for doc in docs]


@router.get("/{project_id}/ai-plans/{plan_id}", response_model=AIEditPlanOut)
async def get_ai_edit_plan(
    project_id: str,
    plan_id: str,
    user: dict = Depends(get_current_user),
) -> AIEditPlanOut:
    doc = await get_db().ai_edit_plans.find_one(
        {"id": plan_id, "project_id": project_id, "user_id": user["id"]},
        {"_id": 0},
    )
    if not doc:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "planner.plan_not_found", "message": "AI edit plan not found"}},
        )
    return AIEditPlanOut(**doc)


@router.post(
    "/{project_id}/ai-plans/{plan_id}/apply",
    response_model=ProjectStateOut,
)
async def apply_ai_edit_plan(
    project_id: str,
    plan_id: str,
    body: ApplyAIEditPlanRequest,
    user: dict = Depends(get_current_user),
) -> ProjectStateOut:
    plan = await get_db().ai_edit_plans.find_one(
        {"id": plan_id, "project_id": project_id, "user_id": user["id"]},
        {"_id": 0},
    )
    if not plan:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "planner.plan_not_found", "message": "AI edit plan not found"}},
        )
    state = await apply_plan(
        plan=plan,
        user_id=user["id"],
        expected_version=body.expected_version,
        replace_existing_video_clips=body.replace_existing_video_clips,
        operation_ids=body.operation_ids,
    )
    await refresh_creator_memory(user_id=user["id"])
    return ProjectStateOut(**state)

 
@router.get("/{project_id}/ai-usage")
async def get_project_ai_usage(project_id: str, user: dict = Depends(get_current_user)) -> dict:
    db = get_db()
    if not await db.projects.find_one({"id": project_id, "user_id": user["id"]}, {"_id": 1}):
        raise HTTPException(404, detail="Project not found")
    row = await db.ai_project_budgets.find_one({"_id": f"{user['id']}:{project_id}"}, {"_id": 0}) or {}
    calls = row.get("calls") or []
    known = [call["estimated_usd"] for call in calls if isinstance(call.get("estimated_usd"), (int, float))]
    return {"call_count": len(calls), "estimated_recorded_usd": round(sum(known), 6),
            "unpriced_or_unconfirmed_calls": len(calls) - len(known),
            "reserved_cents": row.get("reserved_cents", 0),
            "reservation_limit_cents": settings.AI_PROJECT_RESERVATION_CENTS,
            "is_invoice_total": False}


@router.post("/{project_id}/repurpose", response_model=ProjectStateOut)
async def repurpose_long_video(
    project_id: str, body: CreateAIEditPlanRequest, user: dict = Depends(get_current_user),
) -> ProjectStateOut:
    """Create one editable sequence per distinct, grounded spoken highlight."""
    if not settings.AI_FEATURES_ENABLED or not settings.OPENAI_API_KEY:
        raise HTTPException(503, detail="AI repurposing is not configured.")
    await require_ai_consent(user["id"])
    await enforce_rate_limit(scope="ai.repurpose", key=user["id"], limit=settings.AI_PLAN_RATE_LIMIT,
                             window_seconds=settings.EXPENSIVE_ACTION_RATE_WINDOW_SEC)
    db = get_db()
    project = await db.projects.find_one({"id": project_id, "user_id": user["id"], "archived": False}, {"_id":0})
    if not project:
        raise HTTPException(404, detail="Project not found")
    from routers.project_state import _get_or_create_state
    state = await _get_or_create_state(project_id,user["id"])
    # Idempotent recovery after a lost response. Never overwrite a prior edit.
    if any((s.get("metadata") or {}).get("repurpose") for s in state["sequences"]):
        return ProjectStateOut(**state)
    if any(t.get("clips") or s.get("captions") for s in state["sequences"] for t in s["tracks"]):
        raise HTTPException(409,detail="Start a new project to repurpose a long video.")
    with project_ai_scope(user["id"],project_id):
        candidate = await generate_repurpose_sequences(project,state,body,user["id"])
    return ProjectStateOut(**candidate)
