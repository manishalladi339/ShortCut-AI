"""Explicit, versioned authorization for third-party AI processing.

Stored on the authenticated account; no uploaded media or prompt is retained
in this consent record. Revocation blocks subsequent provider reservations.
"""
from fastapi import HTTPException
from core.config import settings
from db.mongo import get_db

CONSENT_VERSION = "openai-media-v1"


def consent_status(user):
    return {"version": CONSENT_VERSION, "granted": user.get("ai_processing_consent_version")==CONSENT_VERSION}


async def require_ai_consent(user_id):
    if not settings.AI_CONSENT_REQUIRED:
        return
    if not user_id:
        raise HTTPException(403, detail={"error":{"code":"ai.consent_required","message":"Allow third-party AI processing before using AI features."}})
    user=await get_db().users.find_one({"id":user_id},{"_id":0,"ai_processing_consent_version":1})
    if not user or not consent_status(user)["granted"]:
        raise HTTPException(403, detail={"error":{"code":"ai.consent_required","message":"Allow third-party AI processing before using AI features."}})
