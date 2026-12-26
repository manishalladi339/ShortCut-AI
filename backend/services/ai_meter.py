"""Fail-closed request reservations for project-scoped beta AI operations.
Reservations are conservative planning allowances, not provider billing totals.
Keep them even on failure/timeout because a request may have been billed.
"""
from __future__ import annotations

import logging
import math
import uuid
from contextlib import contextmanager
from contextvars import ContextVar

from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError

from core.config import settings
from core.security import utc_now
from db.mongo import get_db
from services.ai_consent import require_ai_consent

log = logging.getLogger(__name__)
_scope = ContextVar("ai_project_scope", default=None)


@contextmanager
def project_ai_scope(user_id: str, project_id: str | None):
    token = _scope.set((user_id, project_id or "unassigned"))
    try:
        yield
    finally:
        _scope.reset(token)


async def reserve_call(kind: str, model: str, cents: int):
    scope = _scope.get()
    if not settings.AI_FEATURES_ENABLED:
        raise HTTPException(503, detail='AI is temporarily disabled.')
    if settings.AI_CONSENT_REQUIRED:
        await require_ai_consent(scope[0] if scope else None)
    if scope is None and settings.AI_GLOBAL_RESERVATION_CENTS > 0:
        raise HTTPException(503, detail='AI request has no project accounting scope.')
    if scope is None:
        return None
    user_id, project_id = scope
    cap = settings.AI_PROJECT_RESERVATION_CENTS
    cents = max(1, int(cents))
    if cap <= 0 or cents > cap:
        raise HTTPException(429, detail="Project AI allowance exhausted.")
    db = get_db()
    key = f"{user_id}:{project_id}"
    try:
        await db.ai_project_budgets.update_one(
            {"_id": key}, {"$setOnInsert": {"reserved_cents": 0, "user_id": user_id, "project_id": project_id}}, upsert=True,
        )
    except DuplicateKeyError:
        pass
    request_id = str(uuid.uuid4())
    entry = {"id": request_id, "kind": kind, "model": model,
             "reserved_cents": cents, "created_at": utc_now(), "status": "reserved"}
    result = await db.ai_project_budgets.update_one(
        {"_id": key, "reserved_cents": {"$lte": cap - cents}},
        {"$inc": {"reserved_cents": cents}, "$push": {"calls": entry}},
    )
    if not result.modified_count:
        raise HTTPException(429, detail="Project AI allowance exhausted. Try a smaller project or Quick Cut.")
    global_cap = settings.AI_GLOBAL_RESERVATION_CENTS
    if global_cap > 0:
        try:
            await db.ai_global_budget.update_one({"_id": "local-beta"}, {"$setOnInsert": {"reserved_cents": 0}}, upsert=True)
        except DuplicateKeyError:
            pass
        global_result = await db.ai_global_budget.update_one(
            {"_id": "local-beta", "reserved_cents": {"$lte": global_cap - cents}},
            {"$inc": {"reserved_cents": cents}},
        )
        if not global_result.modified_count:
            await db.ai_project_budgets.update_one({"_id": key, "calls.id": request_id},
                {"$inc": {"reserved_cents": -cents}, "$pull": {"calls": {"id": request_id}}})
            raise HTTPException(429, detail="Local beta AI allowance exhausted. Quick Cut still works.")
    return (key, request_id)


def estimated_cost_usd(model: str, usage: dict, audio_seconds: float | None = None):
    if model in {"whisper-1", "gpt-transcribe"} and audio_seconds is not None:
        return math.ceil(audio_seconds) / 60 * (0.006 if model == "whisper-1" else 0.0045)
    if model == "gpt-6.1-terra":
        i = usage.get("prompt_tokens", usage.get("input_tokens"))
        o = usage.get("completion_tokens", usage.get("output_tokens"))
        if isinstance(i, int) and isinstance(o, int):
            return (i + 5 * o) / 1_000_000
    if model == "text-embedding-3-small":
        n = usage.get("total_tokens", usage.get("prompt_tokens"))
        if isinstance(n, int):
            return n * 0.02 / 1_000_000
    return None


async def record_response(ticket, response, *, model: str, audio_seconds=None):
    if ticket is None:
        return
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    usage = payload.get("usage") if isinstance(payload, dict) else None
    usage = usage if isinstance(usage, dict) else {}
    key, request_id = ticket
    status = "response_ok" if response.is_success else "response_error"
    try:
        await get_db().ai_project_budgets.update_one(
            {"_id": key, "calls.id": request_id},
            {"$set": {"calls.$.status": status, "calls.$.http_status": response.status_code,
                      "calls.$.provider_usage": usage,
                      "calls.$.estimated_usd": estimated_cost_usd(model, usage, audio_seconds) if response.is_success else None,
                      "calls.$.provider_request_id": response.headers.get("x-request-id")}},
        )
    except Exception:
        log.exception("Unable to record provider usage; reservation retained")

async def record_realtime_response(ticket, *, response_id: str | None, usage: dict, status: str):
    """Record the provider-reported usage; no fabricated rate for new models."""
    if ticket is None:
        return
    key, request_id = ticket
    try:
        await get_db().ai_project_budgets.update_one(
            {"_id": key, "calls.id": request_id},
            {"$set": {"calls.$.status": status,
                      "calls.$.provider_usage": usage,
                      "calls.$.estimated_usd": None,
                      "calls.$.provider_request_id": response_id}},
        )
    except Exception:
        log.exception("Unable to record realtime usage; reservation retained")
