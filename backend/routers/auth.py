"""Authentication: signup, login, Google OIDC, refresh, me, password reset."""
from __future__ import annotations

import hashlib
import logging
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status

from core.config import settings
from core.deps import get_current_user
from core.security import (
    decode_token,
    hash_password,
    issue_access_token,
    issue_refresh_token,
    utc_now,
    verify_password,
)
from db.mongo import get_db
from models.common import AuthProvider, SubscriptionTier
from services.email_delivery import EmailDeliveryError, send_password_reset
from services.rate_limit import client_key, enforce_rate_limit
from services.quota import quota_period
from models.user import (
    AuthResponse,
    ForgotPasswordBody,
    GoogleAuthBody,
    LoginBody,
    RefreshBody,
    ResetPasswordBody,
    SignupBody,
    TokenPair,
    UserPublic,
)

router = APIRouter(prefix="/auth", tags=["auth"])
logger = logging.getLogger("shortcut.auth")


def _user_to_public(user_doc: dict) -> UserPublic:
    return UserPublic(
        id=user_doc["id"],
        email=user_doc["email"],
        name=user_doc["name"],
        avatar_url=user_doc.get("avatar_url"),
        role=user_doc.get("role", "user"),
        auth_provider=user_doc.get("auth_provider", AuthProvider.email),
        subscription_tier=user_doc.get("subscription_tier", SubscriptionTier.free),
        onboarding_complete=user_doc.get("onboarding_complete", False),
        user_type=user_doc.get("user_type"),
        niche=user_doc.get("niche", []),
        created_at=user_doc["created_at"],
    )


async def _persist_session(user_id: str, refresh_token: str) -> None:
    db = get_db()
    token_hash = hashlib.sha256(refresh_token.encode()).hexdigest()
    await db.sessions.insert_one(
        {
            "id": str(uuid.uuid4()),
            "user_id": user_id,
            "refresh_token_hash": token_hash,
            "expires_at": utc_now() + timedelta(days=settings.JWT_REFRESH_TTL_DAYS),
            "revoked": False,
            "created_at": utc_now(),
        }
    )


async def _audit(user_id: str | None, action: str, metadata: dict | None = None) -> None:
    db = get_db()
    await db.audit_logs.insert_one(
        {
            "id": str(uuid.uuid4()),
            "user_id": user_id,
            "action": action,
            "metadata": metadata or {},
            "created_at": utc_now(),
        }
    )


async def _new_tokens(user_id: str) -> TokenPair:
    access = issue_access_token(user_id)
    refresh = issue_refresh_token(user_id)
    await _persist_session(user_id, refresh)
    return TokenPair(access_token=access, refresh_token=refresh)


@router.post("/signup", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
async def signup(request: Request, body: SignupBody) -> AuthResponse:
    if not body.accept_terms:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error": {
                    "code": "auth.terms_required",
                    "message": "You must accept the Terms of Service and Privacy Policy to create an account.",
                }
            },
        )
    if not settings.SIGNUPS_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": {"code": "signup.disabled", "message": "New signups are temporarily unavailable"}},
        )
    await enforce_rate_limit(
        scope="auth.signup",
        key=client_key(request),
        limit=settings.AUTH_SIGNUP_RATE_LIMIT,
        window_seconds=settings.AUTH_RATE_WINDOW_SEC,
    )
    db = get_db()
    email = body.email.lower().strip()
    if await db.users.find_one({"email": email}, {"_id": 0, "id": 1}):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": {"code": "auth.email_taken", "message": "Email already registered"}},
        )
    user_doc = {
        "id": str(uuid.uuid4()),
        "email": email,
        "password_hash": hash_password(body.password),
        "auth_provider": AuthProvider.email.value,
        "google_id": None,
        "name": body.name.strip(),
        "avatar_url": None,
        "role": "user",
        "subscription_tier": SubscriptionTier.free.value,
        "subscription_status": "active",
        "monthly_project_count": 0,
        "monthly_project_limit": 3,
        "quota_period": quota_period(),
        "onboarding_complete": False,
        "user_type": None,
        "niche": [],
        "terms_version": settings.TERMS_VERSION,
        "terms_accepted_at": utc_now(),
        "created_at": utc_now(),
        "updated_at": utc_now(),
    }
    await db.users.insert_one(user_doc)
    tokens = await _new_tokens(user_doc["id"])
    await _audit(user_doc["id"], "auth.signup")
    return AuthResponse(
        user=_user_to_public(user_doc),
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
    )


@router.post("/login", response_model=AuthResponse)
async def login(request: Request, body: LoginBody) -> AuthResponse:
    await enforce_rate_limit(
        scope="auth.login",
        key=client_key(request),
        limit=settings.AUTH_LOGIN_RATE_LIMIT,
        window_seconds=settings.AUTH_RATE_WINDOW_SEC,
    )
    db = get_db()
    email = body.email.lower().strip()
    user = await db.users.find_one({"email": email}, {"_id": 0})
    if not user or not user.get("password_hash"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": {"code": "auth.invalid_credentials", "message": "Invalid email or password"}},
        )
    if not verify_password(body.password, user["password_hash"]):
        await _audit(user["id"], "auth.login_failed")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": {"code": "auth.invalid_credentials", "message": "Invalid email or password"}},
        )
    tokens = await _new_tokens(user["id"])
    await _audit(user["id"], "auth.login")
    return AuthResponse(
        user=_user_to_public(user),
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
    )


@router.post("/google", response_model=AuthResponse)
async def google_login(request: Request, body: GoogleAuthBody) -> AuthResponse:
    """Verify a Google-issued OIDC ID token and issue ShortCut JWTs."""
    await enforce_rate_limit(
        scope="auth.google",
        key=client_key(request),
        limit=settings.AUTH_LOGIN_RATE_LIMIT,
        window_seconds=settings.AUTH_RATE_WINDOW_SEC,
    )
    if not settings.GOOGLE_AUTH_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": {"code": "auth.google_disabled", "message": "Google sign-in is not enabled"}},
        )

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.get(
                "https://oauth2.googleapis.com/tokeninfo",
                params={"id_token": body.id_token},
            )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"error": {"code": "auth.google_unreachable", "message": "Google verification is unavailable"}},
        ) from exc

    if r.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": {"code": "auth.google_invalid", "message": "Google token verification failed"}},
        )

    data = r.json()
    audience = str(data.get("aud") or "")
    issuer = str(data.get("iss") or "")
    verified = str(data.get("email_verified") or "").lower() == "true"
    google_email = str(data.get("email") or "").lower().strip()
    google_id = str(data.get("sub") or "").strip()
    name = str(data.get("name") or google_email.split("@")[0]).strip()
    picture = data.get("picture")

    if (
        audience not in settings.GOOGLE_CLIENT_IDS
        or issuer not in {"accounts.google.com", "https://accounts.google.com"}
        or not verified
        or not google_email
        or not google_id
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": {"code": "auth.google_invalid", "message": "Google identity claims are invalid"}},
        )

    db = get_db()
    existing = await db.users.find_one({"email": google_email}, {"_id": 0})
    if not existing and not body.accept_terms:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error": {
                    "code": "auth.terms_required",
                    "message": "You must accept the Terms of Service and Privacy Policy to create an account.",
                }
            },
        )
    if existing:
        update = {"google_id": google_id, "updated_at": utc_now()}
        if not existing.get("avatar_url") and picture:
            update["avatar_url"] = picture
        update["auth_provider"] = (
            AuthProvider.both.value
            if existing.get("password_hash")
            else AuthProvider.google.value
        )
        await db.users.update_one({"id": existing["id"]}, {"$set": update})
        existing.update(update)
        user_doc = existing
    else:
        user_doc = {
            "id": str(uuid.uuid4()),
            "email": google_email,
            "password_hash": None,
            "auth_provider": AuthProvider.google.value,
            "google_id": google_id,
            "name": name or google_email.split("@")[0],
            "avatar_url": picture,
            "role": "user",
            "subscription_tier": SubscriptionTier.free.value,
            "subscription_status": "active",
            "monthly_project_count": 0,
            "monthly_project_limit": 3,
            "quota_period": quota_period(),
            "onboarding_complete": False,
            "user_type": None,
            "niche": [],
            "terms_version": settings.TERMS_VERSION,
            "terms_accepted_at": utc_now(),
            "created_at": utc_now(),
            "updated_at": utc_now(),
        }
        await db.users.insert_one(user_doc)

    tokens = await _new_tokens(user_doc["id"])
    await _audit(user_doc["id"], "auth.google_login")
    return AuthResponse(
        user=_user_to_public(user_doc),
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
    )


@router.post("/refresh", response_model=TokenPair)
async def refresh_tokens(body: RefreshBody) -> TokenPair:
    db = get_db()
    try:
        payload = decode_token(body.refresh_token)
        if payload.get("kind") != "refresh":
            raise ValueError("not_a_refresh_token")
        user_id = payload["sub"]
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": {"code": "auth.token_expired", "message": str(e)}},
        )
    token_hash = hashlib.sha256(body.refresh_token.encode()).hexdigest()
    session = await db.sessions.find_one(
        {"refresh_token_hash": token_hash, "revoked": False}, {"_id": 0}
    )
    if not session:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": {"code": "auth.session_revoked", "message": "Session no longer valid"}},
        )
    # Rotate: revoke old session, issue new.
    await db.sessions.update_one(
        {"refresh_token_hash": token_hash}, {"$set": {"revoked": True}}
    )
    tokens = await _new_tokens(user_id)
    return tokens


@router.post("/logout")
async def logout(body: RefreshBody, _user: dict = Depends(get_current_user)) -> dict:
    db = get_db()
    token_hash = hashlib.sha256(body.refresh_token.encode()).hexdigest()
    await db.sessions.update_one({"refresh_token_hash": token_hash}, {"$set": {"revoked": True}})
    return {"ok": True}


@router.post("/forgot-password")
async def forgot_password(request: Request, body: ForgotPasswordBody) -> dict:
    """Always returns 200 to avoid email enumeration. Stores a reset token if user exists."""
    await enforce_rate_limit(
        scope="auth.forgot_password",
        key=client_key(request),
        limit=settings.AUTH_RESET_RATE_LIMIT,
        window_seconds=settings.AUTH_RATE_WINDOW_SEC,
    )
    db = get_db()
    email = body.email.lower().strip()
    user = await db.users.find_one({"email": email}, {"_id": 0, "id": 1})
    if user:
        token = secrets.token_urlsafe(32)
        reset_doc = {
            "id": str(uuid.uuid4()),
            "user_id": user["id"],
            "token_hash": hashlib.sha256(token.encode()).hexdigest(),
            "expires_at": utc_now() + timedelta(hours=1),
            "used": False,
            "created_at": utc_now(),
        }
        if settings.ENVIRONMENT in {"development", "test"}:
            reset_doc["_dev_token"] = token
        await db.password_resets.insert_one(reset_doc)
        await _audit(user["id"], "auth.password_reset_requested")

        if settings.ENVIRONMENT not in {"development", "test"}:
            try:
                delivered = await send_password_reset(email, token)
                if not delivered:
                    raise EmailDeliveryError(
                        "Password-reset email delivery is disabled"
                    )
                await _audit(user["id"], "auth.password_reset_delivered")
            except EmailDeliveryError as exc:
                # Preserve the anti-enumeration response while ensuring a token
                # that was never delivered cannot linger as an active reset.
                await db.password_resets.delete_one({"id": reset_doc["id"]})
                await _audit(
                    user["id"],
                    "auth.password_reset_delivery_failed",
                    {"provider": settings.PASSWORD_RESET_EMAIL_PROVIDER},
                )
                logger.error(
                    "password_reset_delivery_failed user_id=%s provider=%s error=%s",
                    user["id"],
                    settings.PASSWORD_RESET_EMAIL_PROVIDER,
                    type(exc).__name__,
                )
    return {"ok": True}


@router.post("/reset-password")
async def reset_password(request: Request, body: ResetPasswordBody) -> dict:
    await enforce_rate_limit(
        scope="auth.reset_password",
        key=client_key(request),
        limit=settings.AUTH_RESET_RATE_LIMIT,
        window_seconds=settings.AUTH_RATE_WINDOW_SEC,
    )
    db = get_db()
    token_hash = hashlib.sha256(body.token.encode()).hexdigest()
    rec = await db.password_resets.find_one(
        {"token_hash": token_hash, "used": False}, {"_id": 0}
    )
    if not rec:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": {"code": "auth.invalid_reset_token", "message": "Invalid or used token"}},
        )
    exp = rec["expires_at"]
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if exp < utc_now():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": {"code": "auth.expired_reset_token", "message": "Token expired"}},
        )
    await db.users.update_one(
        {"id": rec["user_id"]},
        {"$set": {"password_hash": hash_password(body.new_password), "updated_at": utc_now()}},
    )
    await db.password_resets.update_one(
        {"token_hash": token_hash}, {"$set": {"used": True}}
    )
    # Revoke all sessions for safety.
    await db.sessions.update_many({"user_id": rec["user_id"]}, {"$set": {"revoked": True}})
    await _audit(rec["user_id"], "auth.password_reset_completed")
    return {"ok": True}


@router.get("/me", response_model=UserPublic)
async def me(user: dict = Depends(get_current_user)) -> UserPublic:
    return _user_to_public(user)


@router.get("/ai-consent")
async def get_ai_consent(user: dict = Depends(get_current_user)):
    from services.ai_consent import consent_status
    return consent_status(user)


@router.put("/ai-consent")
async def set_ai_consent(body: dict, user: dict = Depends(get_current_user)):
    from services.ai_consent import CONSENT_VERSION, consent_status
    if set(body)!={"version","granted"} or body.get("version")!=CONSENT_VERSION or type(body.get("granted")) is not bool:
        raise HTTPException(422,detail="Review the current AI consent notice and choose whether to allow processing.")
    changes={"ai_processing_consent_version":CONSENT_VERSION if body["granted"] else None,
             "ai_processing_consent_updated_at":utc_now()}
    result=await get_db().users.update_one({"id":user["id"]},{"$set":changes})
    if not result.matched_count:
        raise HTTPException(404,detail="Account not found.")
    return consent_status(changes)
