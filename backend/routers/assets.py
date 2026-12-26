"""Asset upload, processing and library routes."""
import os
import uuid
import hashlib
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from starlette.concurrency import run_in_threadpool

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, Response

from core.config import settings
from core.deps import get_current_user
from core.security import utc_now
from db.mongo import get_db
from models.asset import (
    AssetListOut,
    AssetOut,
    AssetUpdate,
    ConfirmUploadBody,
    PresignUploadBody,
    PresignUploadOut,
)
from models.common import AssetKind, UploadStatus
from models.job import JobType
from services import job_service
from services.rate_limit import enforce_rate_limit
from services.storage import LocalStorage, get_storage, valid_local_signature
from services.usage_limits import enforce_confirmed_upload_size, enforce_upload_limits
from services.resumable_upload import PART_BYTES, part_count, part_size, part_key, part_prefix, assemble

router = APIRouter(prefix="/assets", tags=["assets"])


def _to_out(doc: dict, refresh_download_url: bool = True) -> AssetOut:
    if refresh_download_url and doc.get("upload_status") == UploadStatus.uploaded.value and doc.get("purpose") != "reference" and not (doc.get("media_metadata") or {}).get("generated_voiceover"):
        doc = {**doc, "download_url": get_storage().presign_download(doc["storage_key"])}
    return AssetOut(**{k: v for k, v in doc.items() if k != "_id"})


@router.post("/presign-upload", response_model=PresignUploadOut, status_code=status.HTTP_201_CREATED)
async def presign_upload(
    body: PresignUploadBody, user: dict = Depends(get_current_user)
) -> PresignUploadOut:
    await enforce_rate_limit(
        scope="upload.presign",
        key=user["id"],
        limit=settings.UPLOAD_REQUEST_RATE_LIMIT,
        window_seconds=settings.EXPENSIVE_ACTION_RATE_WINDOW_SEC,
    )
    db = get_db()
    if body.project_id:
        project = await db.projects.find_one(
            {"id": body.project_id, "user_id": user["id"]}, {"_id": 0, "id": 1}
        )
        if not project:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "resource.not_found", "message": "Project not found"}},
            )

    # A reselected identical file can resume its pending upload even after an
    # app restart. Never match only the filename or expose another owner's data.
    if body.resume_md5:
        pending = await db.assets.find_one({"user_id":user["id"],"project_id":body.project_id,
            "kind":body.kind.value,"purpose":body.purpose,"size_bytes":body.size_bytes,
            "resume_md5":body.resume_md5,"upload_status":"pending","filename":body.filename})
        if pending and pending.get("resumable"):
            return PresignUploadOut(asset_id=pending["id"],upload_url="",upload_headers={},
                storage_key=pending["storage_key"],expires_at=utc_now()+timedelta(hours=1),resumable=True)
    await enforce_upload_limits(user_id=user["id"], requested_bytes=body.size_bytes)
    storage = get_storage()
    asset_id = str(uuid.uuid4())
    ext = os.path.splitext(body.filename)[1] or ""
    storage_key = storage.build_key(user["id"], body.kind.value, asset_id, ext)
    if body.resume_md5:
        upload_url, headers, expires_at = "", {}, (utc_now()+timedelta(hours=1)).isoformat()
    else:
        upload_url, headers, expires_at = storage.presign_upload(storage_key, ttl_seconds=3600)

    now = utc_now()
    doc = {
        "id": asset_id,
        "user_id": user["id"],
        "project_id": body.project_id,
        "filename": body.filename,
        "mime_type": body.mime_type,
        "kind": body.kind.value,
        "purpose": body.purpose,
        "reference_rights_confirmed_at": now if body.purpose == "reference" else None,
        "size_bytes": body.size_bytes,
        "duration_sec": None,
        "width": None,
        "height": None,
        "media_metadata": {},
        "storage_type": "s3" if storage.__class__.__name__ == "S3Storage" else "local",
        "storage_bucket": storage.bucket,
        "storage_key": storage_key,
        "download_url": None,
        "upload_status": UploadStatus.pending.value,
        "processing_status": "pending",
        "processing_job_id": None,
        "is_watermarked": False,
        "language": None,
        "tags": body.tags,
        "created_at": now,
        "updated_at": now,
    }
    if body.resume_md5:
        doc.update(resume_md5=body.resume_md5,resumable={"status":"receiving","parts":{}})
    await db.assets.insert_one(doc)
    return PresignUploadOut(
        asset_id=asset_id,
        upload_url=upload_url,
        upload_headers=headers,
        storage_key=storage_key,
        expires_at=datetime.fromisoformat(expires_at),
        resumable=bool(body.resume_md5),
    )


async def _owned_resumable(asset_id: str, user_id: str):
    doc = await get_db().assets.find_one({"id":asset_id,"user_id":user_id,"resume_md5":{"$exists":True}},{"_id":0})
    if not doc or not doc.get("resume_md5") or not doc.get("resumable"):
        raise HTTPException(404, detail="Resumable upload not found.")
    return doc


@router.get("/{asset_id}/upload-parts")
async def upload_parts_status(asset_id: str, user: dict = Depends(get_current_user)):
    doc = await _owned_resumable(asset_id,user["id"])
    session = doc["resumable"]
    return {"part_size":PART_BYTES,"part_count":part_count(doc["size_bytes"]),
            "completed_parts":sorted(int(key[1:]) for key in session.get("parts",{})),
            "status":session["status"]}


@router.put("/{asset_id}/upload-parts/{index}")
async def upload_part(asset_id: str, index: int, request: Request,
                      user: dict = Depends(get_current_user)):
    doc = await _owned_resumable(asset_id,user["id"])
    if doc["upload_status"] != "pending" or doc["resumable"]["status"] != "receiving":
        raise HTTPException(409, detail="Upload is not accepting parts.")
    try:
        expected = part_size(doc["size_bytes"],index)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    await enforce_rate_limit(scope="upload.parts",key=user["id"]+":"+asset_id,
                             limit=3000,window_seconds=3600)
    path_key = "resumable.parts.p"+str(index)
    db = get_db()
    storage = get_storage()
    with TemporaryDirectory(prefix="shortcut-part-") as temp:
        file = Path(temp)/"part"
        size = 0
        digest = hashlib.sha256()
        with file.open("wb") as output:
            async for chunk in request.stream():
                size += len(chunk)
                if size > expected:
                    raise HTTPException(413,detail="Part exceeds expected size.")
                digest.update(chunk)
                if chunk:
                    await run_in_threadpool(output.write,chunk)
        if size != expected:
            raise HTTPException(400,detail="Part is incomplete; retry this part.")
        checksum=digest.hexdigest()
        existing=doc["resumable"].get("parts",{}).get("p"+str(index))
        if existing:
            if existing["sha256"]!=checksum:
                raise HTTPException(409,detail="Part differs from the previously uploaded bytes.")
            return {"index":index,"bytes":size}
        # Unique staging object for each writer prevents an identical
        # concurrent retry from overwriting a part already being assembled.
        key=part_key(doc,index,checksum+"-"+uuid.uuid4().hex)
        await run_in_threadpool(storage.upload_file,key,file,"application/octet-stream")
        update=await db.assets.update_one(
            {"id":asset_id,"user_id":user["id"],"upload_status":"pending",
             "resumable.status":"receiving",path_key:{"$exists":False}},
            {"$set":{path_key:{"key":key,"sha256":checksum},"updated_at":utc_now()}})
        if not update.modified_count:
            current=await db.assets.find_one({"id":asset_id,"user_id":user["id"]},{"resumable":1})
            part=((current or {}).get("resumable") or {}).get("parts",{}).get("p"+str(index))
            await run_in_threadpool(storage.delete,key)
            if not part or part["sha256"]!=checksum:
                raise HTTPException(409,detail="Upload changed; refresh and retry.")
    return {"index":index,"bytes":size}


@router.post("/{asset_id}/upload-parts/complete")
async def complete_upload_parts(asset_id: str, user: dict = Depends(get_current_user)):
    doc=await _owned_resumable(asset_id,user["id"])
    if doc["resumable"]["status"]=="ready":
        return {"ok":True}
    if len(doc["resumable"].get("parts",{}))!=part_count(doc["size_bytes"]):
        raise HTTPException(409,detail="Some upload parts have not arrived.")
    db=get_db()
    now=utc_now()
    token=str(uuid.uuid4())
    claim=await db.assets.update_one(
        {"id":asset_id,"user_id":user["id"],"upload_status":"pending",
         "$or":[{"resumable.status":"receiving"},
                {"resumable.status":"assembling","resumable.lease_until":{"$lt":now}}]},
        {"$set":{"resumable.status":"assembling","resumable.lease_until":now+timedelta(minutes=30),
                 "resumable.token":token}})
    if not claim.modified_count:
        raise HTTPException(409,detail="Upload is already being assembled. Try again shortly.")
    selector={"id":asset_id,"user_id":user["id"],"resumable.token":token,"resumable.status":"assembling"}
    storage=get_storage()
    try:
        with TemporaryDirectory(prefix="shortcut-assemble-") as temp:
            destination=Path(temp)/"complete"
            await run_in_threadpool(assemble,storage,doc,doc["resumable"]["parts"],destination)
            await run_in_threadpool(storage.upload_file,doc["storage_key"],destination,doc["mime_type"])
        updated=await db.assets.update_one(selector,{"$set":{"resumable.status":"ready","updated_at":utc_now()},
                                                       "$unset":{"resumable.token":"","resumable.lease_until":""}})
        if not updated.modified_count:
            raise HTTPException(409,detail="Upload session changed. Refresh the project.")
    except Exception as exc:
        await db.assets.update_one(selector,{"$set":{"resumable.status":"receiving"},
                                             "$unset":{"resumable.token":"","resumable.lease_until":""}})
        if isinstance(exc,ValueError):
            raise HTTPException(422,detail=str(exc)) from exc
        raise
    # Once ready, the durable final object is the source of truth. Cleanup is
    # best-effort; normal asset deletion also removes the staging prefix.
    try:
        await run_in_threadpool(storage.delete_prefix,part_prefix(doc))
    except Exception:
        pass
    return {"ok":True}


@router.post("/{asset_id}/confirm", response_model=AssetOut)
async def confirm_upload(
    asset_id: str,
    _body: ConfirmUploadBody,
    user: dict = Depends(get_current_user),
) -> AssetOut:
    db = get_db()
    doc = await db.assets.find_one({"id": asset_id, "user_id": user["id"]}, {"_id": 0})
    if not doc:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "resource.not_found", "message": "Asset not found"}},
        )

    if doc.get("resumable") and doc["resumable"]["status"] != "ready":
        raise HTTPException(400,detail={"error":{"code":"asset.incomplete_upload","message":"Finish the upload before confirming."}})
    storage = get_storage()
    if not storage.exists(doc["storage_key"]):
        raise HTTPException(
            status_code=400,
            detail={"error": {"code": "asset.binary_missing", "message": "Upload not received yet"}},
        )

    actual_size = storage.size(doc["storage_key"])
    if actual_size <= 0:
        raise HTTPException(
            status_code=400,
            detail={"error": {"code": "asset.empty", "message": "Uploaded file is empty"}},
        )
    if doc.get("purpose") == "reference" and actual_size > 150 * 1024 * 1024:
        storage.delete(doc["storage_key"])
        await db.assets.delete_one({"id": asset_id, "user_id": user["id"]})
        raise HTTPException(422, detail="Reference video exceeds 150 MB")
    try:
        await enforce_confirmed_upload_size(
            user_id=user["id"],
            asset_id=asset_id,
            actual_bytes=actual_size,
        )
    except HTTPException:
        storage.delete(doc["storage_key"])
        await db.assets.delete_one({"id": asset_id, "user_id": user["id"]})
        raise

    if doc.get("upload_status") == UploadStatus.pending.value and actual_size != doc["size_bytes"]:
        raise HTTPException(400, detail={"error": {"code": "asset.incomplete_upload",
            "message": "Uploaded bytes do not match the selected file. Retry the upload."}})

    # Confirmation is idempotent: do not enqueue duplicate processing jobs.
    if doc.get("upload_status") == UploadStatus.uploaded.value and doc.get("processing_job_id"):
        fresh = await db.assets.find_one({"id": asset_id}, {"_id": 0})
        return _to_out(fresh)

    job = await job_service.enqueue(
        user_id=user["id"],
        project_id=doc.get("project_id"),
        asset_id=asset_id,
        job_type=JobType.media_probe,
    )
    await db.assets.update_one(
        {"id": asset_id, "user_id": user["id"]},
        {
            "$set": {
                "upload_status": UploadStatus.uploaded.value,
                "processing_status": "queued",
                "processing_job_id": job["id"],
                "size_bytes": actual_size,
                "updated_at": utc_now(),
            }
        },
    )
    fresh = await db.assets.find_one({"id": asset_id}, {"_id": 0})
    return _to_out(fresh)


@router.get("", response_model=AssetListOut)
async def list_assets(
    kind: AssetKind | None = None,
    project_id: str | None = None,
    q: str | None = None,
    tag: str | None = None,
    include_references: bool = False,
    reference_only: bool = False,
    limit: int = Query(default=20, ge=1, le=100),
    user: dict = Depends(get_current_user),
) -> AssetListOut:
    db = get_db()
    query: dict = {"user_id": user["id"]}
    if reference_only:
        query["purpose"] = "reference"
    elif not include_references:
        query["purpose"] = {"$ne": "reference"}
    if kind:
        query["kind"] = kind.value
    if project_id:
        query["project_id"] = project_id
    if tag:
        query["tags"] = tag
    if q:
        query["filename"] = {"$regex": q, "$options": "i"}

    cursor = db.assets.find(query, {"_id": 0}).sort("created_at", -1).limit(limit + 1)
    docs = await cursor.to_list(limit + 1)
    has_more = len(docs) > limit
    docs = docs[:limit]
    return AssetListOut(items=[_to_out(doc) for doc in docs], has_more=has_more)


@router.get("/{asset_id}", response_model=AssetOut)
async def get_asset(asset_id: str, user: dict = Depends(get_current_user)) -> AssetOut:
    doc = await get_db().assets.find_one(
        {"id": asset_id, "user_id": user["id"]}, {"_id": 0}
    )
    if not doc:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "resource.not_found", "message": "Asset not found"}},
        )
    return _to_out(doc)


@router.patch("/{asset_id}", response_model=AssetOut)
async def update_asset(
    asset_id: str, body: AssetUpdate, user: dict = Depends(get_current_user)
) -> AssetOut:
    db = get_db()
    update: dict = {"updated_at": utc_now()}
    if body.filename is not None:
        update["filename"] = body.filename
    if body.tags is not None:
        update["tags"] = body.tags

    result = await db.assets.update_one(
        {"id": asset_id, "user_id": user["id"]}, {"$set": update}
    )
    if result.matched_count == 0:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "resource.not_found", "message": "Asset not found"}},
        )
    fresh = await db.assets.find_one({"id": asset_id}, {"_id": 0})
    return _to_out(fresh)


@router.delete("/{asset_id}")
async def delete_asset(asset_id: str, user: dict = Depends(get_current_user)) -> dict:
    db = get_db()
    doc = await db.assets.find_one({"id": asset_id, "user_id": user["id"]}, {"_id": 0})
    if not doc:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "resource.not_found", "message": "Asset not found"}},
        )

    storage = get_storage()
    if doc.get("resumable",{}).get("status")=="assembling" and await db.assets.find_one(
            {"id":asset_id,"user_id":user["id"],"resumable.status":"assembling",
             "resumable.lease_until":{"$gt":utc_now()}},{"_id":1}):
        raise HTTPException(409,detail="The upload is being assembled. Try again shortly.")
    storage.delete(doc["storage_key"])
    if doc.get("resumable"):
        storage.delete_prefix(part_prefix(doc))
    storage.delete_prefix(f"users/{user['id']}/derived/{asset_id}/")
    await db.jobs.delete_many({"asset_id": asset_id, "user_id": user["id"]})
    await db.assets.delete_one({"id": asset_id, "user_id": user["id"]})
    await db.ai_analysis_stage_cache.delete_many({"asset_id": asset_id, "user_id": user["id"]})
    await db.media_intelligence.delete_many({"asset_id": asset_id, "user_id": user["id"]})
    await db.ai_analysis_locks.delete_one({"_id": user["id"] + ":" + asset_id})
    return {"ok": True}


local_storage_router = APIRouter(prefix="/_local-storage", tags=["local-storage"])


def _local_storage() -> LocalStorage:
    storage = get_storage()
    if not isinstance(storage, LocalStorage):
        raise HTTPException(status_code=404, detail="Local storage endpoint disabled")
    return storage


def _require_local_signature(method: str, storage_key: str, request: Request) -> None:
    if not valid_local_signature(method, storage_key, request.query_params.get("expires"),
                                 request.query_params.get("signature"), secret=_local_storage().signing_key()):
        raise HTTPException(403, detail="Invalid or expired media URL.")


@local_storage_router.put("/{storage_key:path}")
async def local_put(storage_key: str, request: Request) -> dict:
    _require_local_signature("PUT", storage_key, request)
    storage = _local_storage()
    # Even a valid outstanding upload ticket cannot overwrite confirmed media.
    doc = await get_db().assets.find_one({"storage_key": storage_key, "upload_status": "pending",
                                          "resumable": {"$exists": False}}, {"size_bytes": 1})
    if not doc:
        raise HTTPException(409, detail="Upload is no longer pending.")
    async def still_pending():
        return bool(await get_db().assets.find_one({"_id": doc["_id"], "upload_status": "pending"}, {"_id": 1}))
    return await _stream_local_upload(storage, storage_key, request,
                                      min(settings.MAX_UPLOAD_BYTES, doc["size_bytes"]), still_pending)


async def _stream_local_upload(storage, storage_key: str, request, limit: int, still_pending=None) -> dict:
    # Do not buffer the complete body or expose a partially written object.
    path = storage.local_path(storage_key)
    path.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    temporary_path = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=".upload-", delete=False) as temporary:
            temporary_path = Path(temporary.name)
            async for chunk in request.stream():
                written += len(chunk)
                if written > limit:
                    raise HTTPException(
                        status_code=413,
                        detail={"error": {"code": "upload.too_large", "message": "Upload exceeds the configured size limit"}},
                    )
                if chunk:
                    await run_in_threadpool(temporary.write, chunk)
        if not written:
            raise HTTPException(
                status_code=400,
                detail={"error": {"code": "upload.empty", "message": "Empty body"}},
            )
        if still_pending is not None and not await still_pending():
            raise HTTPException(409, detail="Upload is no longer pending.")
        await run_in_threadpool(temporary_path.replace, path)
        return {"ok": True, "bytes": written}
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


@local_storage_router.get("/{storage_key:path}")
async def local_get(storage_key: str, request: Request) -> Response:
    _require_local_signature("GET", storage_key, request)
    path: Path = _local_storage().local_path(storage_key)
    if not path.is_file():
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "asset.not_found", "message": "Object not found"}},
        )
    return FileResponse(path, headers={"Cache-Control": "private, no-store"})
