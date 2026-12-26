"""Versioned consent API and provider boundary; no real provider calls."""
import asyncio
from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from services import ai_consent, ai_meter


def test_permission_is_explicit_versioned_and_revocable(api_url,session,fresh_user):
    url=f"{api_url}/auth/ai-consent"
    headers=fresh_user["auth_headers"]
    current=session.get(url,headers=headers)
    assert current.status_code==200,current.text
    assert current.json()=={"version":ai_consent.CONSENT_VERSION,"granted":False}
    assert session.get(url).status_code==401
    for invalid in ({"version":"old","granted":True},
                    {"version":ai_consent.CONSENT_VERSION,"granted":"true"},
                    {"version":ai_consent.CONSENT_VERSION,"granted":True,"user_id":"other"}):
        assert session.put(url,headers=headers,json=invalid).status_code==422
    grant=session.put(url,headers=headers,json={"version":ai_consent.CONSENT_VERSION,"granted":True})
    assert grant.status_code==200,grant.text
    assert grant.json()["granted"] is True
    assert session.get(url,headers=headers).json()["granted"] is True
    revoke=session.put(url,headers=headers,json={"version":ai_consent.CONSENT_VERSION,"granted":False})
    assert revoke.status_code==200,revoke.text
    assert session.get(url,headers=headers).json()["granted"] is False


def test_reservation_denied_before_budget_write_when_permission_missing(monkeypatch):
    monkeypatch.setattr(ai_consent.settings,"AI_CONSENT_REQUIRED",True)
    monkeypatch.setattr(ai_meter.settings,"AI_FEATURES_ENABLED",True)
    account={"ai_processing_consent_version":None}
    class Users:
        async def find_one(self,selector,projection):
            return account if selector["id"]=="u" else None
    monkeypatch.setattr(ai_consent,"get_db",lambda:SimpleNamespace(users=Users()))
    def no_budget_write():
        raise AssertionError("No budget access without permission")
    monkeypatch.setattr(ai_meter,"get_db",no_budget_write)
    async def run():
        with ai_meter.project_ai_scope("u","p"):
            with pytest.raises(HTTPException) as exc:
                await ai_meter.reserve_call("transcription","mock",1)
            assert exc.value.status_code==403
            assert exc.value.detail["error"]["code"]=="ai.consent_required"
            account["ai_processing_consent_version"]="old"
            with pytest.raises(HTTPException):
                await ai_meter.reserve_call("vision","mock",1)
            account["ai_processing_consent_version"]=ai_consent.CONSENT_VERSION
            await ai_consent.require_ai_consent("u")
            account["ai_processing_consent_version"]=None
            with pytest.raises(HTTPException):
                await ai_meter.reserve_call("voiceover","mock",1)
        with pytest.raises(HTTPException):
            await ai_meter.reserve_call("vision","mock",1)
    asyncio.run(run())
