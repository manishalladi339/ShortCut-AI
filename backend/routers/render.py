"""Render-plan and export API."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pymongo.errors import DuplicateKeyError

from core.config import settings
from core.deps import get_current_user
from core.security import utc_now
from db.mongo import get_db
from models.export import ExportOut, ExportRequest
from models.job import JobType
from models.render_plan import RenderPlan
from services import job_service
from services.export_recovery import export_updates_from_job
from services.render_plan import compile_render_plan
from services.preview_policy import (PREVIEW_PRESET, preview_plan, preview_approval_query,
                                     render_fingerprint, render_identity_query, artifact_matches_plan)
from services.rate_limit import enforce_rate_limit
from services.storage import get_storage
from services.usage_limits import enforce_daily_render_limit, enforce_render_concurrency

router = APIRouter(prefix="/projects", tags=["render"])


async def _reconcile_export_from_job(doc: dict) -> dict:
    """Repair an export record from its durable job result/status when needed."""
    if doc.get("status") == "completed" and doc.get("storage_key"):
        return doc

    job_id = doc.get("job_id")
    if not job_id:
        return doc

    job = await get_db().jobs.find_one(
        {
            "id": job_id,
            "user_id": doc.get("user_id"),
        },
        {"_id": 0},
    )
    if not job:
        return doc

    updates = export_updates_from_job(doc, job, fallback_now=utc_now())
    if not updates:
        return doc

    await get_db().exports.update_one(
        {
            "id": doc["id"],
            "user_id": doc["user_id"],
            "status": {"$ne": "completed"},
        },
        {"$set": updates},
    )
    return {**doc, **updates}


def _export_out(doc: dict, current_plan: RenderPlan | None = None) -> ExportOut:
    download_url = None
    preview_url = None
    if doc.get("storage_key") and doc.get("status") == "completed":
        if doc["preset"] == PREVIEW_PRESET:
            preview_url = get_storage().presign_download(doc["storage_key"], ttl_seconds=600)
        elif doc.get("qa_status") != "failed":
            download_url = get_storage().presign_download(doc["storage_key"])
    current_version = (current_plan.project_state_version
                       if current_plan is not None and artifact_matches_plan(doc,current_plan) else None)
    return ExportOut(**{**doc, "download_url": download_url, "preview_url": preview_url,
                        "current_project_state_version":current_version})


async def _current_export_plan(project_id: str, user_id: str, sequence_id: str) -> RenderPlan | None:
    try:
        return await compile_render_plan(project_id=project_id,user_id=user_id,sequence_id=sequence_id)
    except HTTPException:
        # Historical exports remain available, but cannot approve an edit
        # whose current source or sequence is no longer valid.
        return None


@router.post("/{project_id}/render-plan", response_model=RenderPlan)
async def create_render_plan(
    project_id: str,
    sequence_id: str | None = Query(default=None),
    user: dict = Depends(get_current_user),
) -> RenderPlan:
    return await compile_render_plan(
        project_id=project_id,
        user_id=user["id"],
        sequence_id=sequence_id,
    )


@router.post(
    "/{project_id}/exports",
    response_model=ExportOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_export(
    project_id: str,
    body: ExportRequest,
    user: dict = Depends(get_current_user),
) -> ExportOut:
    if not settings.RENDERS_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": {"code": "render.disabled", "message": "Rendering is temporarily unavailable"}},
        )
    plan = await compile_render_plan(
        project_id=project_id,
        user_id=user["id"],
        sequence_id=body.sequence_id,
    )
    if not plan.clips:
        raise HTTPException(
            status_code=422,
            detail={"error": {"code": "render.empty_sequence", "message": "Sequence has no renderable clips"}},
        )

    db = get_db()
    canonical_plan = plan
    fingerprint = render_fingerprint(canonical_plan)
    if body.preset == PREVIEW_PRESET:
        plan = preview_plan(plan)
    else:
        approved = await db.exports.find_one(
            preview_approval_query(canonical_plan, user["id"], body.approved_preview_id, fingerprint)
        )
        if not approved or not approved.get("storage_key"):
            raise HTTPException(status_code=409, detail={"error": {
                "code": "render.preview_required",
                "message": "Review and approve a completed preview of this exact edit that has no failed quality checks before exporting.",
            }})
        # Development/staging beta exports are free. Never release unpaid clean
        # exports in production until server-side purchase entitlements exist.
        if settings.ENVIRONMENT == "production":
            raise HTTPException(status_code=503, detail={"error": {
                "code": "render.paid_export_unavailable",
                "message": "Final exports are not available in this deployment yet.",
            }})

    # Repeated taps must not enqueue duplicate expensive renders for the exact
    # same canonical timeline version. Completed renders are reusable, too.
    existing = await db.exports.find_one(
        {
            "user_id": user["id"],
            "project_id": project_id,
            "sequence_id": plan.sequence_id,
            **render_identity_query(canonical_plan,fingerprint),
            "preset": body.preset,
            "status": {"$in": ["queued", "rendering", "completed"]},
        },
        {"_id": 0},
        sort=[("created_at", -1)],
    )
    if existing:
        existing = await _reconcile_export_from_job(existing)
        return _export_out(existing,canonical_plan)

    # Only new render work consumes existing beta resource protections.
    await enforce_rate_limit(
        scope="render.create", key=user["id"],
        limit=settings.RENDER_RATE_LIMIT,
        window_seconds=settings.EXPENSIVE_ACTION_RATE_WINDOW_SEC,
    )
    await enforce_render_concurrency(user_id=user["id"])
    await enforce_daily_render_limit(user=user)
    now = utc_now()
    export_id = str(uuid.uuid4())
    job_id = str(uuid.uuid4())
    doc = {
        "id": export_id,
        "user_id": user["id"],
        "project_id": project_id,
        "sequence_id": plan.sequence_id,
        "project_state_version": plan.project_state_version,
        "render_fingerprint": fingerprint,
        "status": "queued",
        "active": True,
        "preset": body.preset,
        "job_id": job_id,
        "approved_preview_id": body.approved_preview_id,
        "storage_key": None,
        "duration_sec": None,
        "render_metadata": {},
        "qa_status": None,
        "qa_report": None,
        "created_at": now,
        "updated_at": now,
    }
    try:
        await db.exports.insert_one(doc)
    except DuplicateKeyError:
        # A concurrent request reserved this version first; no orphan job
        # has been enqueued by the losing request.
        existing = await db.exports.find_one(
            {
                "user_id": user["id"],
                "project_id": project_id,
                "sequence_id": plan.sequence_id,
                **render_identity_query(canonical_plan,fingerprint),
                "preset": body.preset,
                "status": {"$in": ["queued", "rendering", "completed"]},
            },
            {"_id": 0},
            sort=[("created_at", -1)],
        )
        if existing:
            existing = await _reconcile_export_from_job(existing)
            return _export_out(existing,canonical_plan)
        raise HTTPException(
            status_code=409,
            detail={
                "error": {
                    "code": "render.request_race",
                    "message": "Another render request changed state; retry the export.",
                }
            },
        )
    try:
        await job_service.enqueue(
            user_id=user["id"], project_id=project_id,
            job_type=JobType.render_export, job_id=job_id,
            payload={"export_id": export_id, "preset": body.preset,
                     "render_plan": plan.model_dump(mode="json")},
            max_attempts=2,
        )
    except Exception:
        await db.exports.update_one({"id": export_id}, {"$set": {
            "status": "failed", "active": False, "updated_at": utc_now(),
        }})
        raise
    return _export_out(doc,canonical_plan)


@router.get("/{project_id}/exports", response_model=list[ExportOut])
async def list_exports(
    project_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    user: dict = Depends(get_current_user),
) -> list[ExportOut]:
    docs = await (
        get_db().exports.find(
            {"project_id": project_id, "user_id": user["id"]}, {"_id": 0}
        )
        .sort("created_at", -1)
        .limit(limit)
        .to_list(limit)
    )
    reconciled = [await _reconcile_export_from_job(doc) for doc in docs]
    plans={}
    for doc in reconciled:
        sid=doc["sequence_id"]
        if sid not in plans:
            plans[sid]=await _current_export_plan(project_id,user["id"],sid)
    return [_export_out(doc,plans[doc["sequence_id"]]) for doc in reconciled]


@router.get("/{project_id}/exports/{export_id}", response_model=ExportOut)
async def get_export(
    project_id: str,
    export_id: str,
    user: dict = Depends(get_current_user),
) -> ExportOut:
    doc = await get_db().exports.find_one(
        {"id": export_id, "project_id": project_id, "user_id": user["id"]},
        {"_id": 0},
    )
    if not doc:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "resource.not_found", "message": "Export not found"}},
        )
    doc = await _reconcile_export_from_job(doc)
    plan=await _current_export_plan(project_id,user["id"],doc["sequence_id"])
    return _export_out(doc,plan)
