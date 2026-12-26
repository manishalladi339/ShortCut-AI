"""Media-intelligence API."""
from __future__ import annotations

import uuid
from datetime import timedelta
from pymongo.errors import DuplicateKeyError
from services.analysis_cache import analysis_signature
from services.ai_consent import require_ai_consent
from services.video_color import source_color_error

from fastapi import APIRouter, Depends, HTTPException, status

from core.config import settings
from core.deps import get_current_user
from core.security import utc_now
from db.mongo import get_db
from models.job import JobType
from models.media_intelligence import AnalyzeAssetOut, MediaIntelligenceOut
from services import job_service
from services.rate_limit import enforce_rate_limit
from services.usage_limits import enforce_daily_intelligence_limit

router = APIRouter(prefix="/assets", tags=["media-intelligence"])


async def _owned_ready_asset(asset_id: str, user_id: str) -> dict:
    asset = await get_db().assets.find_one(
        {"id": asset_id, "user_id": user_id}, {"_id": 0}
    )
    if not asset:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "resource.not_found", "message": "Asset not found"}},
        )
    if asset.get("purpose") == "reference":
        raise HTTPException(422, detail="Reference videos are analyzed only for style, never as source footage.")
    if asset.get("processing_status") != "ready":
        raise HTTPException(
            status_code=409,
            detail={"error": {"code": "intelligence.asset_not_ready", "message": "Asset is still processing"}},
        )
    if asset.get("kind") not in {"video", "audio", "image"}:
        raise HTTPException(
            status_code=422,
            detail={"error": {"code": "intelligence.unsupported_asset", "message": "Only video, audio and image assets are supported"}},
        )
    return asset


@router.post(
    "/{asset_id}/analyze",
    response_model=AnalyzeAssetOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def analyze_asset(
    asset_id: str,
    user: dict = Depends(get_current_user),
) -> AnalyzeAssetOut:
    if not settings.AI_FEATURES_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": {"code": "ai.disabled", "message": "Media intelligence is temporarily unavailable"}},
        )
    await enforce_rate_limit(
        scope="ai.analyze",
        key=user["id"],
        limit=settings.ANALYZE_RATE_LIMIT,
        window_seconds=settings.EXPENSIVE_ACTION_RATE_WINDOW_SEC,
    )
    db = get_db()
    asset = await _owned_ready_asset(asset_id, user["id"])

    color_error=source_color_error(asset.get("kind"),asset.get("media_metadata"))
    if color_error:
        raise HTTPException(422,detail={"error":{"code":"media.unsupported_color","message":color_error}})
    if not settings.OPENAI_API_KEY:
        raise HTTPException(status_code=503, detail="AI is not configured. Quick Cut is still available.")
    signature = analysis_signature(asset)
    lock_key = user["id"] + ":" + asset_id
    token = str(uuid.uuid4())
    now = utc_now()
    try:
        await db.ai_analysis_locks.update_one(
            {"_id": lock_key, "expires_at": {"$lte": now}},
            {"$set": {"token": token, "user_id": user["id"], "expires_at": now + timedelta(seconds=60)}},
            upsert=True,
        )
    except DuplicateKeyError:
        raise HTTPException(409, detail="Media analysis is already being queued. Try again shortly.")
    try:
        existing = await db.media_intelligence.find_one(
            {"asset_id": asset_id, "user_id": user["id"], "status": {"$in": ["queued", "running", "completed"]},
             "analysis_signature": signature},
            {"_id": 0}, sort=[("created_at", -1)],
        )
        if existing:
            if existing["status"] == "completed" or await db.jobs.find_one({"id": existing["job_id"]}, {"_id": 1}):
                return AnalyzeAssetOut(job_id=existing["job_id"], intelligence_id=existing["id"], status=existing["status"])
            await db.media_intelligence.update_one({"id": existing["id"]}, {"$set": {"status": "failed", "updated_at": now}})
        await require_ai_consent(user["id"])
        await enforce_daily_intelligence_limit(user=user)
        intelligence_id = str(uuid.uuid4())
        job_id = str(uuid.uuid4())
        doc = {
            "id": intelligence_id, "asset_id": asset_id, "user_id": user["id"],
            "project_id": asset.get("project_id"), "job_id": job_id, "status": "queued",
            "analysis_signature": signature, "language": None, "transcript_text": "",
            "words": [], "segments": [], "scenes": [], "semantic_units": [],
            "provider": None, "model": None, "created_at": now, "updated_at": now,
        }
        await db.media_intelligence.insert_one(doc)
        try:
            await job_service.enqueue(
                user_id=user["id"], project_id=asset.get("project_id"), asset_id=asset_id,
                job_type=JobType.media_intelligence, payload={"intelligence_id": intelligence_id},
                max_attempts=1, job_id=job_id,
            )
        except Exception:
            # The enqueue may have succeeded despite a lost response. Reconcile before failing.
            if not await db.jobs.find_one({"id": job_id}, {"_id": 1}):
                await db.media_intelligence.update_one({"id": intelligence_id}, {"$set": {"status": "failed", "updated_at": utc_now()}})
                raise
        return AnalyzeAssetOut(job_id=job_id, intelligence_id=intelligence_id, status="queued")
    finally:
        await db.ai_analysis_locks.delete_one({"_id": lock_key, "token": token})


@router.get("/{asset_id}/intelligence", response_model=MediaIntelligenceOut)
async def get_asset_intelligence(
    asset_id: str,
    user: dict = Depends(get_current_user),
) -> MediaIntelligenceOut:
    asset = await _owned_ready_asset(asset_id, user["id"])
    doc = await get_db().media_intelligence.find_one(
        {"asset_id": asset_id, "user_id": user["id"], "analysis_signature": analysis_signature(asset)},
        {"_id": 0},
        sort=[("created_at", -1)],
    )
    if not doc:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "intelligence.not_found", "message": "No analysis exists for this asset"}},
        )
    return MediaIntelligenceOut(**doc)
