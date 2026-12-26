"""Versioned per-asset stage cache. Never share results across users."""
from __future__ import annotations

import hashlib
import json

from core.config import settings
from core.security import utc_now
from db.mongo import get_db


def analysis_signature(asset: dict) -> str:
    values = ["v2", asset.get("id"), asset.get("storage_key"),
              asset.get("size_bytes"), settings.TRANSCRIPTION_MODEL,
              settings.TRANSCRIPTION_PROVIDER, settings.VISION_MODEL,
              settings.VISION_PROVIDER, settings.MAX_VISION_FRAMES,
              settings.EMBEDDING_MODEL, settings.EMBEDDING_PROVIDER,
              settings.SCENE_DETECTION_THRESHOLD]
    from services.video_color import sdr_analysis_filter
    if sdr_analysis_filter(asset.get("media_metadata") or {}):
        values.append("normalized_sdr_vision_v1")
    if float(asset.get("duration_sec") or 0) > settings.AI_BETA_MAX_AUDIO_SEC:
        values.extend(["long_audio_v1", settings.AI_BETA_MAX_AUDIO_SEC, settings.REPURPOSE_MAX_SOURCE_SEC])
    return hashlib.sha256(json.dumps(values, default=str).encode()).hexdigest()


class AnalysisCache:
    def __init__(self, asset: dict, user_id: str):
        self.key = user_id + ":" + analysis_signature(asset)
        self.user_id = user_id
        self.asset_id = asset["id"]

    async def run(self, stage: str, producer):
        db = get_db()
        doc = await db.ai_analysis_stage_cache.find_one({"_id": self.key}, {stage: 1})
        if doc and stage in doc:
            return doc[stage]
        value = await producer()
        owner_query = {"id": self.asset_id, "user_id": self.user_id}
        if not await db.assets.find_one(owner_query, {"_id": 1}):
            raise RuntimeError("Source was deleted during analysis")
        await db.ai_analysis_stage_cache.update_one(
            {"_id": self.key}, {"$set": {stage: value, "updated_at": utc_now(),
            "user_id": self.user_id, "asset_id": self.asset_id}}, upsert=True,
        )
        if not await db.assets.find_one(owner_query, {"_id": 1}):
            await db.ai_analysis_stage_cache.delete_one({"_id": self.key})
            raise RuntimeError("Source was deleted during analysis")
        return value
