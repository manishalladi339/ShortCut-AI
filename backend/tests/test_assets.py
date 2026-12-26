"""Asset upload and processing-queue integration tests."""
import requests


def test_presign_upload_creates_pending_asset(api_url, session, fresh_user):
    headers = fresh_user["auth_headers"]
    payload = {
        "filename": "TEST_clip.mp4",
        "mime_type": "video/mp4",
        "kind": "video",
        "size_bytes": 1234,
        "tags": ["test"],
    }
    response = session.post(f"{api_url}/assets/presign-upload", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    body = response.json()
    for key in ("asset_id", "upload_url", "upload_headers", "storage_key", "expires_at"):
        assert key in body

    response = session.get(f"{api_url}/assets", headers=headers)
    assert response.status_code == 200
    asset = next(
        item for item in response.json()["items"] if item["id"] == body["asset_id"]
    )
    assert asset["upload_status"] == "pending"
    assert asset["processing_status"] == "pending"


def test_full_upload_confirmation_enqueues_processing_job(
    api_url, base_url, session, fresh_user
):
    headers = fresh_user["auth_headers"]
    response = session.post(
        f"{api_url}/assets/presign-upload",
        json={
            "filename": "TEST_full.mp4",
            "mime_type": "video/mp4",
            "kind": "video",
            "size_bytes": 5,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    presigned = response.json()
    asset_id = presigned["asset_id"]
    upload_url = presigned["upload_url"]
    if upload_url.startswith("/"):
        upload_url = base_url + upload_url

    binary = b"HELLO"
    put = requests.put(
        upload_url,
        data=binary,
        headers=presigned["upload_headers"],
        timeout=20,
    )
    assert put.status_code == 200, put.text

    response = session.post(
        f"{api_url}/assets/{asset_id}/confirm",
        json={},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    confirmed = response.json()
    assert confirmed["upload_status"] == "uploaded"
    assert confirmed["processing_status"] == "queued"
    assert confirmed["processing_job_id"]
    assert confirmed["size_bytes"] == len(binary)
    assert confirmed["download_url"]

    job_response = session.get(
        f"{api_url}/jobs/{confirmed['processing_job_id']}", headers=headers
    )
    assert job_response.status_code == 200
    assert job_response.json()["type"] == "media_probe"
    assert job_response.json()["status"] == "queued"

    # Reconfirm is idempotent and returns the same processing job.
    second = session.post(
        f"{api_url}/assets/{asset_id}/confirm", json={}, headers=headers
    )
    assert second.status_code == 200
    assert second.json()["processing_job_id"] == confirmed["processing_job_id"]

    response = session.get(f"{api_url}/assets?kind=video", headers=headers)
    assert response.status_code == 200
    assert any(item["id"] == asset_id for item in response.json()["items"])

    response = session.delete(f"{api_url}/assets/{asset_id}", headers=headers)
    assert response.status_code == 200
    response = session.get(f"{api_url}/assets/{asset_id}", headers=headers)
    assert response.status_code == 404


def test_confirm_without_upload_400(api_url, session, fresh_user):
    headers = fresh_user["auth_headers"]
    response = session.post(
        f"{api_url}/assets/presign-upload",
        json={
            "filename": "TEST_noput.mp4",
            "mime_type": "video/mp4",
            "kind": "video",
            "size_bytes": 10,
        },
        headers=headers,
    )
    asset_id = response.json()["asset_id"]

    response = session.post(
        f"{api_url}/assets/{asset_id}/confirm", json={}, headers=headers
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "asset.binary_missing"


def test_assets_require_auth(api_url, session):
    response = session.get(f"{api_url}/assets")
    assert response.status_code == 401


def test_local_stream_upload_and_empty_retry_preserve_object(
    api_url, base_url, session, fresh_user
):
    response = session.post(
        f"{api_url}/assets/presign-upload",
        json={"filename": "TEST_stream.mp4", "mime_type": "video/mp4",
              "kind": "video", "size_bytes": 9},
        headers=fresh_user["auth_headers"],
    )
    assert response.status_code == 201, response.text
    ticket = response.json()
    url = ticket["upload_url"]
    if url.startswith("/"):
        url = base_url + url
    if "/_local-storage/" not in url:
        import pytest
        pytest.skip("Local storage stream regression")
    put = requests.put(url, data=iter([b"abc", b"def", b"ghi"]),
                       headers=ticket["upload_headers"], timeout=20)
    assert put.status_code == 200, put.text
    assert put.json()["bytes"] == 9
    empty = requests.put(url, data=b"", headers=ticket["upload_headers"], timeout=20)
    assert empty.status_code == 400, empty.text
    # The PUT capability is not a GET capability. Confirm then obtain an
    # owner-authorized download URL from the normal asset API.
    assert requests.get(url, timeout=20).status_code == 403
    confirmed=session.post(f"{api_url}/assets/{ticket['asset_id']}/confirm",
                           headers=fresh_user["auth_headers"],json={})
    assert confirmed.status_code==200,confirmed.text
    download=confirmed.json()["download_url"]
    assert requests.get(download,timeout=20).content==b"abcdefghi"
    assert requests.put(url,data=b"abcdefghi",headers=ticket["upload_headers"],timeout=20).status_code==409
    assert requests.get(download.split("?")[0],timeout=20).status_code==403


def test_local_stream_limit_and_disconnect_leave_existing_object(tmp_path, monkeypatch):
    import asyncio
    import pytest
    from fastapi import HTTPException
    from routers import assets
    from services.storage import LocalStorage

    storage = LocalStorage.__new__(LocalStorage)
    storage.root = tmp_path
    monkeypatch.setattr(assets, "_local_storage", lambda: storage)
    monkeypatch.setattr(assets.settings, "MAX_UPLOAD_BYTES", 5)
    storage.write_local("test.mp4", b"old")

    class TooLarge:
        async def stream(self):
            yield b"123"
            yield b"456"

    class Interrupted:
        async def stream(self):
            yield b"new"
            raise RuntimeError("connection lost")

    with pytest.raises(HTTPException) as error:
        asyncio.run(assets._stream_local_upload(storage, "test.mp4", TooLarge(), 5))
    assert error.value.status_code == 413
    with pytest.raises(RuntimeError, match="connection lost"):
        asyncio.run(assets._stream_local_upload(storage, "test.mp4", Interrupted(), 5))
    assert storage.local_path("test.mp4").read_bytes() == b"old"
    assert list(tmp_path.iterdir()) == [storage.local_path("test.mp4")]



def test_partial_upload_cannot_be_confirmed_and_full_retry_recovers(api_url, base_url, session, fresh_user):
    headers=fresh_user["auth_headers"]
    r=session.post(f"{api_url}/assets/presign-upload",headers=headers,
        json={"filename":"TEST_partial.mp4","kind":"video","mime_type":"video/mp4","size_bytes":9})
    assert r.status_code==201,r.text
    ticket=r.json()
    url=ticket["upload_url"]
    if url.startswith("/"):
        url=base_url+url
    assert requests.put(url,data=b"abc",headers=ticket["upload_headers"],timeout=20).ok
    confirmation=session.post(f"{api_url}/assets/{ticket['asset_id']}/confirm",headers=headers,json={})
    assert confirmation.status_code==400,confirmation.text
    assert confirmation.json()["error"]["code"]=="asset.incomplete_upload"
    assert requests.put(url,data=b"abcdefghi",headers=ticket["upload_headers"],timeout=20).ok
    confirmation=session.post(f"{api_url}/assets/{ticket['asset_id']}/confirm",headers=headers,json={})
    assert confirmation.status_code==200,confirmation.text
    assert confirmation.json()["size_bytes"]==9



def test_resumable_upload_recovers_completed_parts_and_checks_full_file(api_url, session, fresh_user):
    import hashlib
    from services.resumable_upload import PART_BYTES
    headers=fresh_user["auth_headers"]
    first=b"a"*PART_BYTES
    tail=b"last chunk"
    data=first+tail
    payload={"filename":"TEST_resume.mp4","kind":"video","mime_type":"video/mp4",
             "size_bytes":len(data),"resume_md5":hashlib.md5(data).hexdigest()}
    start=session.post(f"{api_url}/assets/presign-upload",json=payload,headers=headers)
    assert start.status_code==201,start.text
    ticket=start.json()
    assert ticket["resumable"] and not ticket["upload_url"]
    base=f"{api_url}/assets/{ticket['asset_id']}"
    parts=base+"/upload-parts"
    assert session.put(parts+"/0",headers=headers,data=first,timeout=60).status_code==200
    assert session.get(parts,headers=headers).json()["completed_parts"]==[0]
    reopened=session.post(f"{api_url}/assets/presign-upload",headers=headers,json=payload)
    assert reopened.json()["asset_id"]==ticket["asset_id"]
    assert session.post(parts+"/complete",headers=headers,json={}).status_code==409
    assert session.post(base+"/confirm",headers=headers,json={}).status_code==400
    assert session.put(parts+"/1",headers=headers,data=b"bad").status_code==400
    assert session.put(parts+"/1",headers=headers,data=tail).status_code==200
    assert session.put(parts+"/1",headers=headers,data=tail).status_code==200
    assert session.put(parts+"/1",headers=headers,data=b"wrong data").status_code==409
    assert session.post(parts+"/complete",headers=headers,json={},timeout=60).status_code==200
    assert session.post(parts+"/complete",headers=headers,json={}).status_code==200
    result=session.post(base+"/confirm",headers=headers,json={})
    assert result.status_code==200,result.text
    assert result.json()["size_bytes"]==len(data)
    assert session.get(parts).status_code==401
    assert session.delete(base,headers=headers).status_code==200


def test_local_storage_capability_is_method_key_and_expiry_bound(monkeypatch):
    from datetime import datetime, timezone, timedelta
    from urllib.parse import urlsplit, parse_qs
    from services import storage
    now=datetime(2026,1,1,tzinfo=timezone.utc)
    monkeypatch.setattr(storage,"utc_now",lambda:now)
    secret=b"k"*32
    url,_=storage._signed_local_url("GET","users/a/exports/video.mp4",60,secret=secret)
    query=parse_qs(urlsplit(url).query)
    expires,signature=query["expires"][0],query["signature"][0]
    def check(*args):
        return storage.valid_local_signature(*args,secret=secret)
    assert check("GET","users/a/exports/video.mp4",expires,signature)
    assert not check("PUT","users/a/exports/video.mp4",expires,signature)
    assert not check("GET","users/b/exports/video.mp4",expires,signature)
    assert not check("GET","users/a/exports/video.mp4",str(int(expires)+600),signature)
    assert not check("GET","users/a/exports/video.mp4",expires,"")
    monkeypatch.setattr(storage,"utc_now",lambda:now+timedelta(seconds=60))
    assert not check("GET","users/a/exports/video.mp4",expires,signature)


def test_local_signing_key_is_random_persistent_and_shared(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from services.storage import _load_local_signing_key, _local_signature, valid_local_signature
    from services import storage
    from datetime import timedelta
    with ThreadPoolExecutor(max_workers=8) as pool:
        keys=list(pool.map(lambda _: _load_local_signing_key(tmp_path),range(16)))
    assert len(set(keys))==1 and len(keys[0])==32
    assert keys[0]==_load_local_signing_key(tmp_path)
    other=tmp_path/"other"
    other.mkdir()
    assert _load_local_signing_key(other)!=keys[0]
    expiry=int((storage.utc_now()+timedelta(minutes=5)).timestamp())
    media="users/a/exports/a.mp4"
    forged=_local_signature("GET",media,expiry,secret=storage.settings.JWT_SECRET.encode())
    assert not valid_local_signature("GET",media,str(expiry),forged,secret=keys[0])
    internal="users/../.shortcut-media-signing-key"
    signed=_local_signature("GET",internal,expiry,secret=keys[0])
    assert not valid_local_signature("GET",internal,str(expiry),signed,secret=keys[0])
