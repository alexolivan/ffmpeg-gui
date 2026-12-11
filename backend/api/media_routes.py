import os
import posixpath
import shutil
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from core.audit_logger import audit_logger
from core.authz import AuthzContext
from core.media_ingestor import media_ingestor
from core.media_manager import (
    abort_chunked_upload,
    can_folder_action,
    complete_chunked_upload,
    create_subfolder,
    delete_asset_thumbnail,
    ensure_storage_system_folders,
    find_asset_references,
    find_upload_storage,
    get_asset_thumb_path,
    init_chunked_upload,
    require_folder_action,
    rescan_storage,
    resolve_safe_path,
    sanitize_name,
    serialize_asset,
    serialize_folder,
    write_upload_chunk,
)
from database.db import SessionLocal, get_db
from database.models import MediaAsset, MediaFolder, Storage

router = APIRouter(prefix="/api/media", tags=["media"])

STREAM_CHUNK_SIZE = 256 * 1024  # 256 KiB streaming slices (Range 206 + CloudHub friendly)


class MediaFolderCreate(BaseModel):
    storage_id: int
    parent_id: Optional[int] = None
    name: str
    visibility: Optional[str] = None


class MediaFolderUpdate(BaseModel):
    name: Optional[str] = None
    visibility: Optional[str] = None


class MediaAssetUpdate(BaseModel):
    filename: Optional[str] = None
    folder_id: Optional[int] = None
    notes: Optional[str] = None


class MediaRescanRequest(BaseModel):
    storage_id: int
    folder_id: Optional[int] = None


class MediaPurgeMissingRequest(BaseModel):
    storage_id: Optional[int] = None


class ChunkedUploadInitRequest(BaseModel):
    storage_id: int
    folder_id: int
    filename: str
    total_size_bytes: int
    chunk_size_bytes: Optional[int] = None
    overwrite: bool = False


def _get_media_storage_or_404(db: Session, storage_id: int) -> Storage:
    st = db.query(Storage).filter(Storage.id == storage_id, Storage.type == "media").first()
    if not st:
        raise HTTPException(status_code=404, detail="Media storage not found")
    return st


def _disk_stats_safe(path: str) -> Dict[str, Any]:
    try:
        usage = shutil.disk_usage(os.path.realpath(path))
        pct = round((usage.used / usage.total) * 100, 2) if usage.total > 0 else 0.0
        return {"total": usage.total, "used": usage.used, "free": usage.free, "percent": pct}
    except Exception:
        return {"total": 0, "used": 0, "free": 0, "percent": 0.0}


@router.get("/storages")
def list_media_storages(request: Request, db: Session = Depends(get_db)):
    ctx = AuthzContext.from_request(request)
    storages = db.query(Storage).filter(Storage.type == "media").order_by(Storage.id.asc()).all()
    results: List[Dict[str, Any]] = []
    for st in storages:
        ensure_storage_system_folders(db, st)
        folders = db.query(MediaFolder).filter(MediaFolder.storage_id == st.id).all()
        readable_folder_ids = [f.id for f in folders if can_folder_action(ctx, f, "read")]
        asset_count = 0
        if readable_folder_ids:
            asset_count = (
                db.query(MediaAsset)
                .filter(MediaAsset.folder_id.in_(readable_folder_ids))
                .count()
            )
        stats = _disk_stats_safe(st.path)
        results.append({
            "id": st.id,
            "name": st.name,
            "path": st.path,
            "is_default": bool(st.is_default),
            "stats": stats,
            "asset_count": asset_count,
        })
    return results


@router.get("/folders")
def list_media_folders(
    request: Request,
    storage_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
):
    ctx = AuthzContext.from_request(request)
    if storage_id is not None:
        st = _get_media_storage_or_404(db, storage_id)
        ensure_storage_system_folders(db, st)
        folders = (
            db.query(MediaFolder)
            .filter(MediaFolder.storage_id == storage_id)
            .order_by(MediaFolder.relative_dir.asc())
            .all()
        )
    else:
        for st in db.query(Storage).filter(Storage.type == "media").all():
            ensure_storage_system_folders(db, st)
        folders = (
            db.query(MediaFolder)
            .order_by(MediaFolder.storage_id.asc(), MediaFolder.relative_dir.asc())
            .all()
        )

    visible_folders = [f for f in folders if can_folder_action(ctx, f, "read")]
    out = []
    for f in visible_folders:
        cnt = db.query(MediaAsset).filter(MediaAsset.folder_id == f.id).count()
        out.append(serialize_folder(f, ctx, asset_count=cnt))
    return out


@router.post("/folders")
def create_media_folder(
    payload: MediaFolderCreate,
    request: Request,
    db: Session = Depends(get_db),
):
    ctx = AuthzContext.from_request(request)
    storage = _get_media_storage_or_404(db, payload.storage_id)
    owner_root, cloudhub_root = ensure_storage_system_folders(db, storage)

    if payload.parent_id is not None:
        parent = (
            db.query(MediaFolder)
            .filter(MediaFolder.id == payload.parent_id, MediaFolder.storage_id == storage.id)
            .first()
        )
        if not parent:
            raise HTTPException(status_code=404, detail="Parent folder not found")
    else:
        parent = owner_root if ctx.is_owner else cloudhub_root

    try:
        folder = create_subfolder(db, storage, parent, payload.name, payload.visibility, ctx)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

    actor = audit_logger.extract_actor_info(request)
    audit_logger.log(
        action="MEDIA_FOLDER_CREATE",
        target_type="media_folder",
        target_id=folder.id,
        target_name=folder.relative_dir or folder.name,
        channel=actor["channel"],
        username=actor["username"],
        ip_address=actor["ip_address"],
        details=f"Created media folder '{folder.relative_dir}' (visibility={folder.visibility})",
    )
    return serialize_folder(folder, ctx, asset_count=0)


@router.patch("/folders/{folder_id}")
def update_media_folder(
    folder_id: int,
    payload: MediaFolderUpdate,
    request: Request,
    db: Session = Depends(get_db),
):
    ctx = AuthzContext.from_request(request)
    folder = db.query(MediaFolder).filter(MediaFolder.id == folder_id).first()
    if not folder:
        raise HTTPException(status_code=404, detail="Folder not found")
    storage = _get_media_storage_or_404(db, folder.storage_id)

    changes: List[str] = []
    if payload.visibility is not None:
        require_folder_action(ctx, folder, "set_visibility")
        if folder.is_owner_folder:
            if payload.visibility not in ("private", "shared_read"):
                raise HTTPException(
                    status_code=400,
                    detail="Owner folders only support 'private' or 'shared_read' visibility",
                )
        elif payload.visibility not in ("private", "shared_read", "shared_write"):
            raise HTTPException(status_code=400, detail="Invalid folder visibility")
        folder.visibility = payload.visibility
        changes.append(f"visibility={payload.visibility}")

    if payload.name is not None and payload.name.strip() != folder.name:
        if folder.is_system:
            raise HTTPException(status_code=400, detail="System root folders cannot be renamed")
        require_folder_action(ctx, folder, "manage")
        try:
            new_name = sanitize_name(payload.name)
        except ValueError as ve:
            raise HTTPException(status_code=400, detail=str(ve))

        old_rel = folder.relative_dir
        parent_rel = posixpath.dirname(old_rel)
        if parent_rel == ".":
            parent_rel = ""
        new_rel = f"{parent_rel}/{new_name}" if parent_rel else new_name

        conflict = (
            db.query(MediaFolder)
            .filter(MediaFolder.storage_id == storage.id, MediaFolder.relative_dir == new_rel, MediaFolder.id != folder.id)
            .first()
        )
        if conflict:
            raise HTTPException(status_code=409, detail=f"Folder '{new_name}' already exists")

        # Check locks across subtree assets before renaming directory on disk
        subtree_folders = (
            db.query(MediaFolder)
            .filter(
                MediaFolder.storage_id == storage.id,
                (MediaFolder.relative_dir == old_rel) | (MediaFolder.relative_dir.like(f"{old_rel}/%")),
            )
            .all()
        )
        subtree_ids = [sf.id for sf in subtree_folders]
        subtree_assets = (
            db.query(MediaAsset)
            .filter(MediaAsset.folder_id.in_(subtree_ids))
            .all()
        )
        for asset in subtree_assets:
            if asset.status in ("recording", "ingesting"):
                raise HTTPException(status_code=409, detail=f"Cannot rename folder: asset '{asset.filename}' is currently recording or ingesting")
            if any(r["is_running"] for r in find_asset_references(db, asset, storage_path=storage.path)):
                raise HTTPException(status_code=409, detail=f"Cannot rename folder: asset '{asset.filename}' is used by a running service")

        old_abs = resolve_safe_path(storage.path, old_rel)
        new_abs = resolve_safe_path(storage.path, new_rel)
        if os.path.exists(new_abs):
            raise HTTPException(status_code=409, detail="Target folder path already exists on disk")
        if os.path.exists(old_abs):
            os.replace(old_abs, new_abs)

        for sf in subtree_folders:
            if sf.id == folder.id:
                sf.name = new_name
                sf.relative_dir = new_rel
            else:
                suffix = sf.relative_dir[len(old_rel):]
                sf.relative_dir = new_rel + suffix

        for asset in subtree_assets:
            suffix = asset.relative_path[len(old_rel):]
            asset.relative_path = new_rel + suffix

        changes.append(f"name={new_name}")

    db.commit()
    db.refresh(folder)
    actor = audit_logger.extract_actor_info(request)
    if changes:
        audit_logger.log(
            action="MEDIA_FOLDER_UPDATE",
            target_type="media_folder",
            target_id=folder.id,
            target_name=folder.relative_dir or folder.name,
            channel=actor["channel"],
            username=actor["username"],
            ip_address=actor["ip_address"],
            changes=", ".join(changes),
        )
    cnt = db.query(MediaAsset).filter(MediaAsset.folder_id == folder.id).count()
    return serialize_folder(folder, ctx, asset_count=cnt)


@router.delete("/folders/{folder_id}")
def delete_media_folder(
    folder_id: int,
    request: Request,
    recursive: bool = Query(False),
    db: Session = Depends(get_db),
):
    ctx = AuthzContext.from_request(request)
    folder = db.query(MediaFolder).filter(MediaFolder.id == folder_id).first()
    if not folder:
        raise HTTPException(status_code=404, detail="Folder not found")
    if folder.is_system:
        raise HTTPException(status_code=400, detail="System root folders cannot be deleted")
    require_folder_action(ctx, folder, "delete")
    storage = _get_media_storage_or_404(db, folder.storage_id)

    rel_prefix = folder.relative_dir
    subtree_folders = (
        db.query(MediaFolder)
        .filter(
            MediaFolder.storage_id == storage.id,
            (MediaFolder.relative_dir == rel_prefix) | (MediaFolder.relative_dir.like(f"{rel_prefix}/%")),
        )
        .all()
    )
    subtree_ids = [sf.id for sf in subtree_folders]
    subtree_assets = db.query(MediaAsset).filter(MediaAsset.folder_id.in_(subtree_ids)).all()

    if not recursive and (len(subtree_folders) > 1 or len(subtree_assets) > 0):
        raise HTTPException(status_code=409, detail="Folder is not empty; confirm recursive deletion")

    for asset in subtree_assets:
        if asset.status in ("recording", "ingesting"):
            raise HTTPException(status_code=409, detail=f"Cannot delete folder: '{asset.filename}' is currently {asset.status}")
        if any(r["is_running"] for r in find_asset_references(db, asset, storage_path=storage.path)):
            raise HTTPException(status_code=409, detail=f"Cannot delete folder: '{asset.filename}' is in use by a running service")

    abs_dir = resolve_safe_path(storage.path, rel_prefix)
    deleted_asset_ids = [a.id for a in subtree_assets]
    # Delete deepest child folders first cleanly
    for sf in sorted(subtree_folders, key=lambda x: len(x.relative_dir), reverse=True):
        db.delete(sf)
    db.commit()

    for aid in deleted_asset_ids:
        delete_asset_thumbnail(storage.path, aid)

    if os.path.isdir(abs_dir):
        shutil.rmtree(abs_dir, ignore_errors=True)

    actor = audit_logger.extract_actor_info(request)
    audit_logger.log(
        action="MEDIA_FOLDER_DELETE",
        target_type="media_folder",
        target_id=folder_id,
        target_name=rel_prefix,
        channel=actor["channel"],
        username=actor["username"],
        ip_address=actor["ip_address"],
        details=f"Deleted folder '{rel_prefix}' (recursive={recursive})",
    )
    return {"status": "deleted", "id": folder_id}


@router.get("/assets")
def list_media_assets(
    request: Request,
    storage_id: Optional[int] = Query(None),
    folder_id: Optional[int] = Query(None),
    include_subfolders: bool = Query(False),
    media_kind: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    origin: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    only_browser_playable: bool = Query(False),
    sort_by: str = Query("name"),
    sort_dir: str = Query("asc"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    ctx = AuthzContext.from_request(request)
    folder_q = db.query(MediaFolder)
    if storage_id is not None:
        folder_q = folder_q.filter(MediaFolder.storage_id == storage_id)
    all_folders = folder_q.all()
    folder_map = {f.id: f for f in all_folders}

    readable_ids: List[int] = []
    if folder_id is not None:
        target = db.query(MediaFolder).filter(MediaFolder.id == folder_id).first()
        if not target:
            raise HTTPException(status_code=404, detail="Folder not found")
        require_folder_action(ctx, target, "read")
        if include_subfolders and target.relative_dir:
            readable_ids = [
                f.id for f in all_folders
                if f.storage_id == target.storage_id
                and (f.id == target.id or f.relative_dir.startswith(target.relative_dir + "/"))
                and can_folder_action(ctx, f, "read")
            ]
        elif include_subfolders and target.relative_dir == "":
            readable_ids = [
                f.id for f in all_folders
                if f.storage_id == target.storage_id
                and f.is_owner_folder
                and can_folder_action(ctx, f, "read")
            ]
        else:
            readable_ids = [target.id]
    else:
        readable_ids = [f.id for f in all_folders if can_folder_action(ctx, f, "read")]

    if not readable_ids:
        return {"items": [], "total": 0}

    query = db.query(MediaAsset).filter(MediaAsset.folder_id.in_(readable_ids))
    if media_kind:
        query = query.filter(MediaAsset.media_kind == media_kind)
    if status:
        query = query.filter(MediaAsset.status == status)
    if origin:
        query = query.filter(MediaAsset.origin == origin)
    if only_browser_playable:
        query = query.filter(MediaAsset.browser_playable == True)
    if q and q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(
            (MediaAsset.filename.ilike(like)) | (MediaAsset.notes.ilike(like))
        )

    sort_key = (sort_by or "name").strip().lower()
    desc_order = (sort_dir or "asc").strip().lower() == "desc"

    def _order_expr(col, case_insensitive: bool = False):
        expr = func.lower(col) if case_insensitive else col
        return expr.desc() if desc_order else expr.asc()

    sort_clauses_map = {
        "name": [_order_expr(MediaAsset.filename, case_insensitive=True)],
        "date": [_order_expr(func.coalesce(MediaAsset.updated_at, MediaAsset.created_at)), _order_expr(MediaAsset.filename, case_insensitive=True)],
        "size": [_order_expr(MediaAsset.size_bytes), _order_expr(MediaAsset.filename, case_insensitive=True)],
        "kind": [_order_expr(MediaAsset.media_kind), _order_expr(MediaAsset.filename, case_insensitive=True)],
    }
    order_clauses = sort_clauses_map.get(sort_key, sort_clauses_map["name"])
    tie_breaker = MediaAsset.id.desc() if desc_order else MediaAsset.id.asc()

    total = query.count()
    assets = (
        query.order_by(*order_clauses, tie_breaker)
        .offset(offset)
        .limit(limit)
        .all()
    )

    storages_map = {s.id: s.path for s in db.query(Storage).filter(Storage.type == "media").all()}
    items = [
        serialize_asset(
            a,
            folder=folder_map.get(a.folder_id),
            used_by=find_asset_references(db, a, storage_path=storages_map.get(a.storage_id, "")),
        )
        for a in assets
    ]
    return {"items": items, "total": total}


@router.get("/assets/{asset_id}")
def get_media_asset(asset_id: int, request: Request, db: Session = Depends(get_db)):
    ctx = AuthzContext.from_request(request)
    asset = db.query(MediaAsset).filter(MediaAsset.id == asset_id).first()
    if not asset:
        raise HTTPException(status_code=404, detail="Media asset not found")
    folder = db.query(MediaFolder).filter(MediaFolder.id == asset.folder_id).first()
    if not folder:
        raise HTTPException(status_code=404, detail="Asset folder not found")
    require_folder_action(ctx, folder, "read")
    storage = _get_media_storage_or_404(db, asset.storage_id)
    refs = find_asset_references(db, asset, storage_path=storage.path)
    return serialize_asset(asset, folder=folder, used_by=refs)


def _has_asset_summary_access(
    ctx: AuthzContext,
    db: Session,
    asset: MediaAsset,
    folder: MediaFolder,
    storage_path: str,
) -> Tuple[bool, bool]:
    """Return (can_read_folder, has_view_or_ref_access)."""
    from core.authz import has_min_level

    can_read_folder = can_folder_action(ctx, folder, "read")
    if can_read_folder:
        return True, True
    refs = find_asset_references(db, asset, storage_path=storage_path)
    has_ref_access = any(
        (r["entity_type"] == "service" and has_min_level(ctx.service_level(db, int(r["id"])), "monitor"))
        or (r["entity_type"] == "task" and has_min_level(ctx.task_level(int(r["id"]), db=db), "monitor"))
        for r in refs
    )
    return False, has_ref_access


@router.get("/assets/{asset_id}/summary")
def get_media_asset_summary(asset_id: int, request: Request, db: Session = Depends(get_db)):
    """Return safe ffprobe summary for an asset readable directly or referenced by a visible service/task."""
    ctx = AuthzContext.from_request(request)
    asset = db.query(MediaAsset).filter(MediaAsset.id == asset_id).first()
    if not asset:
        raise HTTPException(status_code=404, detail="Media asset not found")
    folder = db.query(MediaFolder).filter(MediaFolder.id == asset.folder_id).first()
    if not folder:
        raise HTTPException(status_code=404, detail="Asset folder not found")
    storage = _get_media_storage_or_404(db, asset.storage_id)

    can_read_folder, allowed = _has_asset_summary_access(ctx, db, asset, folder, storage.path)
    if not allowed:
        raise HTTPException(status_code=403, detail="Insufficient permissions to view media asset summary")

    return {
        "id": asset.id,
        "storage_id": asset.storage_id,
        "folder_id": asset.folder_id,
        "relative_path": asset.relative_path,
        "filename": asset.filename,
        "media_kind": asset.media_kind,
        "status": asset.status,
        "size_bytes": asset.size_bytes,
        "duration_sec": asset.duration_sec,
        "width": asset.width,
        "height": asset.height,
        "fps": asset.fps,
        "video_codec": asset.video_codec,
        "audio_codec": asset.audio_codec,
        "has_alpha": bool(asset.has_alpha),
        "browser_playable": bool(asset.browser_playable),
        "can_preview": can_read_folder,
    }


@router.get("/assets/{asset_id}/thumb")
async def get_media_asset_thumbnail(asset_id: int, request: Request, db: Session = Depends(get_db)):
    """Serve disk-cached JPEG thumbnail for image/video assets, generating on-demand if missing."""
    ctx = AuthzContext.from_request(request)
    asset = db.query(MediaAsset).filter(MediaAsset.id == asset_id).first()
    if not asset:
        raise HTTPException(status_code=404, detail="Media asset not found")
    folder = db.query(MediaFolder).filter(MediaFolder.id == asset.folder_id).first()
    if not folder:
        raise HTTPException(status_code=404, detail="Asset folder not found")
    storage = _get_media_storage_or_404(db, asset.storage_id)

    _can_read, allowed = _has_asset_summary_access(ctx, db, asset, folder, storage.path)
    if not allowed:
        raise HTTPException(status_code=403, detail="Insufficient permissions to view thumbnail")

    if asset.status != "ready" or asset.media_kind not in ("image", "video"):
        raise HTTPException(status_code=404, detail="Thumbnail not available for this media type")

    thumb_path = get_asset_thumb_path(storage.path, asset.id)
    needs_regen = not os.path.isfile(thumb_path)
    if not needs_regen and asset.mtime_ns:
        try:
            thumb_stat = os.stat(thumb_path)
            if thumb_stat.st_mtime_ns < asset.mtime_ns:
                needs_regen = True
        except OSError:
            needs_regen = True

    if needs_regen:
        abs_path = resolve_safe_path(storage.path, asset.relative_path)
        ok = await media_ingestor.generate_thumbnail(
            abs_path,
            thumb_path,
            asset.media_kind,
            duration_sec=asset.duration_sec,
            db_session_factory=SessionLocal,
        )
        if not ok:
            raise HTTPException(status_code=404, detail="Thumbnail unavailable")

    if not os.path.isfile(thumb_path):
        raise HTTPException(status_code=404, detail="Thumbnail unavailable")

    return FileResponse(
        thumb_path,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=86400"},
    )


@router.patch("/assets/{asset_id}")
def update_media_asset(
    asset_id: int,
    payload: MediaAssetUpdate,
    request: Request,
    db: Session = Depends(get_db),
):
    ctx = AuthzContext.from_request(request)
    asset = db.query(MediaAsset).filter(MediaAsset.id == asset_id).first()
    if not asset:
        raise HTTPException(status_code=404, detail="Media asset not found")
    folder = db.query(MediaFolder).filter(MediaFolder.id == asset.folder_id).first()
    if not folder:
        raise HTTPException(status_code=404, detail="Asset folder not found")
    require_folder_action(ctx, folder, "manage")
    storage = _get_media_storage_or_404(db, asset.storage_id)

    changes: List[str] = []
    if payload.notes is not None:
        asset.notes = payload.notes.strip() or None
        changes.append("notes")

    target_folder = folder
    if payload.folder_id is not None and payload.folder_id != asset.folder_id:
        dest = (
            db.query(MediaFolder)
            .filter(MediaFolder.id == payload.folder_id, MediaFolder.storage_id == storage.id)
            .first()
        )
        if not dest:
            raise HTTPException(status_code=404, detail="Destination folder not found in same storage")
        require_folder_action(ctx, dest, "upload")
        target_folder = dest

    try:
        new_filename = sanitize_name(payload.filename) if payload.filename is not None else asset.filename
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

    if target_folder.id != asset.folder_id or new_filename != asset.filename:
        if asset.status in ("recording", "ingesting"):
            raise HTTPException(status_code=409, detail="Cannot move or rename asset while recording or ingesting")
        if any(r["is_running"] for r in find_asset_references(db, asset, storage_path=storage.path)):
            raise HTTPException(status_code=409, detail="Cannot move or rename asset used by a running service")

        new_rel = f"{target_folder.relative_dir}/{new_filename}" if target_folder.relative_dir else new_filename
        conflict = (
            db.query(MediaAsset)
            .filter(MediaAsset.storage_id == storage.id, MediaAsset.relative_path == new_rel, MediaAsset.id != asset.id)
            .first()
        )
        if conflict:
            raise HTTPException(status_code=409, detail=f"Target '{new_filename}' already exists in destination folder")

        old_abs = resolve_safe_path(storage.path, asset.relative_path)
        new_abs = resolve_safe_path(storage.path, new_rel)
        if os.path.exists(new_abs):
            raise HTTPException(status_code=409, detail="Destination file already exists on disk")
        if os.path.isfile(old_abs):
            os.makedirs(os.path.dirname(new_abs), exist_ok=True)
            os.replace(old_abs, new_abs)

        asset.folder_id = target_folder.id
        asset.filename = new_filename
        asset.relative_path = new_rel
        changes.append(f"path={new_rel}")

    db.commit()
    db.refresh(asset)
    actor = audit_logger.extract_actor_info(request)
    if changes:
        audit_logger.log(
            action="MEDIA_ASSET_UPDATE",
            target_type="media_asset",
            target_id=asset.id,
            target_name=asset.filename,
            channel=actor["channel"],
            username=actor["username"],
            ip_address=actor["ip_address"],
            changes=", ".join(changes),
        )
    refs = find_asset_references(db, asset, storage_path=storage.path)
    return serialize_asset(asset, folder=target_folder, used_by=refs)


@router.delete("/assets/{asset_id}")
def delete_media_asset(
    asset_id: int,
    request: Request,
    force: bool = Query(False),
    db: Session = Depends(get_db),
):
    ctx = AuthzContext.from_request(request)
    asset = db.query(MediaAsset).filter(MediaAsset.id == asset_id).first()
    if not asset:
        raise HTTPException(status_code=404, detail="Media asset not found")
    folder = db.query(MediaFolder).filter(MediaFolder.id == asset.folder_id).first()
    if not folder:
        raise HTTPException(status_code=404, detail="Asset folder not found")
    require_folder_action(ctx, folder, "delete")

    if asset.status in ("recording", "ingesting"):
        raise HTTPException(status_code=409, detail="Cannot delete asset while recording or ingesting")

    storage = _get_media_storage_or_404(db, asset.storage_id)
    refs = find_asset_references(db, asset, storage_path=storage.path)
    if any(r["is_running"] for r in refs):
        raise HTTPException(status_code=409, detail="Cannot delete asset referenced by a running service")
    if refs and not force:
        raise HTTPException(
            status_code=409,
            detail=f"Asset is referenced by {len(refs)} configuration(s); confirm force deletion to proceed",
        )

    abs_path = resolve_safe_path(storage.path, asset.relative_path)
    filename = asset.filename
    rel_path = asset.relative_path
    db.delete(asset)
    db.commit()

    if os.path.isfile(abs_path):
        try:
            os.unlink(abs_path)
        except OSError:
            pass
    delete_asset_thumbnail(storage.path, asset_id)

    actor = audit_logger.extract_actor_info(request)
    audit_logger.log(
        action="MEDIA_ASSET_DELETE",
        target_type="media_asset",
        target_id=asset_id,
        target_name=filename,
        channel=actor["channel"],
        username=actor["username"],
        ip_address=actor["ip_address"],
        details=f"Deleted '{rel_path}'",
    )
    return {"status": "deleted", "id": asset_id}


@router.post("/rescan")
async def rescan_media_endpoint(
    payload: MediaRescanRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    ctx = AuthzContext.from_request(request)
    storage = _get_media_storage_or_404(db, payload.storage_id)
    owner_root, cloudhub_root = ensure_storage_system_folders(db, storage)

    target_folder: Optional[MediaFolder] = None
    if payload.folder_id is not None:
        target_folder = (
            db.query(MediaFolder)
            .filter(MediaFolder.id == payload.folder_id, MediaFolder.storage_id == storage.id)
            .first()
        )
        if not target_folder:
            raise HTTPException(status_code=404, detail="Target folder not found")
        require_folder_action(ctx, target_folder, "manage")
    elif not ctx.is_owner:
        # Non-owners rescanning at storage level are scoped exclusively to _cloudhub/
        require_folder_action(ctx, cloudhub_root, "manage")
        target_folder = cloudhub_root

    summary = await rescan_storage(db, storage, SessionLocal, target_folder=target_folder)
    actor = audit_logger.extract_actor_info(request)
    audit_logger.log(
        action="MEDIA_RESCAN",
        target_type="storage",
        target_id=storage.id,
        target_name=storage.name,
        channel=actor["channel"],
        username=actor["username"],
        ip_address=actor["ip_address"],
        details=f"Rescan completed: {summary}",
    )
    return summary


@router.post("/assets/purge-missing")
def purge_missing_assets(
    payload: MediaPurgeMissingRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    ctx = AuthzContext.from_request(request)
    q = db.query(MediaAsset).filter(MediaAsset.status == "missing")
    if payload.storage_id is not None:
        q = q.filter(MediaAsset.storage_id == payload.storage_id)
    missing_assets = q.all()

    folder_cache: Dict[int, MediaFolder] = {f.id: f for f in db.query(MediaFolder).all()}
    storage_paths: Dict[int, str] = {
        s.id: s.path for s in db.query(Storage).filter(Storage.type == "media").all()
    }
    purged = 0
    for asset in missing_assets:
        folder = folder_cache.get(asset.folder_id)
        if not folder or not can_folder_action(ctx, folder, "delete"):
            continue
        st_path = storage_paths.get(asset.storage_id, "")
        aid = asset.id
        db.delete(asset)
        if st_path:
            delete_asset_thumbnail(st_path, aid)
        purged += 1
    db.commit()
    return {"purged": purged}


@router.post("/uploads/init")
def media_upload_init(
    payload: ChunkedUploadInitRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    ctx = AuthzContext.from_request(request)
    storage = _get_media_storage_or_404(db, payload.storage_id)
    ensure_storage_system_folders(db, storage)
    folder = (
        db.query(MediaFolder)
        .filter(MediaFolder.id == payload.folder_id, MediaFolder.storage_id == storage.id)
        .first()
    )
    if not folder:
        raise HTTPException(status_code=404, detail="Target folder not found")

    try:
        via_cloudhub = (
            ctx.channel == "cloudhub"
            or request.scope.get("server") == ("cloudhub-tunnel", 0)
        )
        return init_chunked_upload(
            db=db,
            storage=storage,
            folder=folder,
            filename=payload.filename,
            total_size_bytes=payload.total_size_bytes,
            chunk_size_bytes=payload.chunk_size_bytes,
            overwrite=payload.overwrite,
            ctx=ctx,
            via_cloudhub=via_cloudhub,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@router.put("/uploads/{upload_id}/chunk")
async def media_upload_chunk(
    upload_id: str,
    request: Request,
    index: int = Query(..., ge=0),
    db: Session = Depends(get_db),
):
    ctx = AuthzContext.from_request(request)
    storage = find_upload_storage(db, upload_id)
    if not storage:
        raise HTTPException(status_code=404, detail="Upload session not found")
    raw_bytes = await request.body()
    return write_upload_chunk(storage, upload_id, index, raw_bytes, ctx)


@router.post("/uploads/{upload_id}/complete")
async def media_upload_complete(
    upload_id: str,
    request: Request,
    db: Session = Depends(get_db),
):
    ctx = AuthzContext.from_request(request)
    storage = find_upload_storage(db, upload_id)
    if not storage:
        raise HTTPException(status_code=404, detail="Upload session not found")

    result = await complete_chunked_upload(
        db=db,
        storage=storage,
        upload_id=upload_id,
        ctx=ctx,
        db_session_factory=SessionLocal,
    )
    actor = audit_logger.extract_actor_info(request)
    audit_logger.log(
        action="MEDIA_ASSET_UPLOAD",
        target_type="media_asset",
        target_id=result["id"],
        target_name=result["filename"],
        channel=actor["channel"],
        username=actor["username"],
        ip_address=actor["ip_address"],
        details=f"Uploaded '{result['relative_path']}' ({result['size_bytes']} bytes)",
    )
    return result


@router.delete("/uploads/{upload_id}")
def media_upload_abort(
    upload_id: str,
    request: Request,
    db: Session = Depends(get_db),
):
    ctx = AuthzContext.from_request(request)
    storage = find_upload_storage(db, upload_id)
    if not storage:
        raise HTTPException(status_code=404, detail="Upload session not found")
    abort_chunked_upload(storage, upload_id, ctx)
    return {"status": "aborted", "upload_id": upload_id}


def _file_slice_iterator(path: str, start: int, length: int):
    remaining = length
    with open(path, "rb") as f:
        f.seek(start)
        while remaining > 0:
            chunk = f.read(min(STREAM_CHUNK_SIZE, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


def _parse_range_header(range_header: str, file_size: int):
    if not range_header or not range_header.lower().startswith("bytes="):
        return None
    spec = range_header[6:].split(",", 1)[0].strip()
    if "-" not in spec:
        raise ValueError("Malformed Range header")
    start_s, end_s = spec.split("-", 1)
    if not start_s:
        # Suffix byte range: bytes=-N
        suffix = int(end_s)
        if suffix <= 0 or file_size == 0:
            raise ValueError("Invalid suffix range")
        start = max(0, file_size - suffix)
        end = file_size - 1
    else:
        start = int(start_s)
        end = int(end_s) if end_s else file_size - 1
    if start < 0 or start >= file_size or end < start:
        raise ValueError("Range out of bounds")
    end = min(end, file_size - 1)
    return start, end


@router.get("/assets/{asset_id}/stream")
def stream_media_asset(asset_id: int, request: Request, db: Session = Depends(get_db)):
    ctx = AuthzContext.from_request(request)
    asset = db.query(MediaAsset).filter(MediaAsset.id == asset_id).first()
    if not asset:
        raise HTTPException(status_code=404, detail="Media asset not found")
    folder = db.query(MediaFolder).filter(MediaFolder.id == asset.folder_id).first()
    if not folder:
        raise HTTPException(status_code=404, detail="Asset folder not found")
    require_folder_action(ctx, folder, "read")
    storage = _get_media_storage_or_404(db, asset.storage_id)
    abs_path = resolve_safe_path(storage.path, asset.relative_path)
    if not os.path.isfile(abs_path):
        raise HTTPException(status_code=404, detail="Media file not found on disk")

    file_size = os.path.getsize(abs_path)
    media_type = asset.mime_type or "application/octet-stream"
    range_header = request.headers.get("range")

    if range_header and file_size > 0:
        try:
            parsed = _parse_range_header(range_header, file_size)
        except ValueError:
            raise HTTPException(
                status_code=416,
                detail="Requested Range Not Satisfiable",
                headers={"Content-Range": f"bytes */{file_size}"},
            )
        if parsed:
            start, end = parsed
            length = end - start + 1
            headers = {
                "Accept-Ranges": "bytes",
                "Content-Range": f"bytes {start}-{end}/{file_size}",
                "Content-Length": str(length),
            }
            return StreamingResponse(
                _file_slice_iterator(abs_path, start, length),
                status_code=206,
                media_type=media_type,
                headers=headers,
            )

    headers = {
        "Accept-Ranges": "bytes",
        "Content-Length": str(file_size),
    }
    return StreamingResponse(
        _file_slice_iterator(abs_path, 0, file_size),
        status_code=200,
        media_type=media_type,
        headers=headers,
    )


@router.get("/assets/{asset_id}/download")
def download_media_asset(asset_id: int, request: Request, db: Session = Depends(get_db)):
    ctx = AuthzContext.from_request(request)
    asset = db.query(MediaAsset).filter(MediaAsset.id == asset_id).first()
    if not asset:
        raise HTTPException(status_code=404, detail="Media asset not found")
    folder = db.query(MediaFolder).filter(MediaFolder.id == asset.folder_id).first()
    if not folder:
        raise HTTPException(status_code=404, detail="Asset folder not found")
    require_folder_action(ctx, folder, "read")
    storage = _get_media_storage_or_404(db, asset.storage_id)
    abs_path = resolve_safe_path(storage.path, asset.relative_path)
    if not os.path.isfile(abs_path):
        raise HTTPException(status_code=404, detail="Media file not found on disk")

    file_size = os.path.getsize(abs_path)
    safe_dl_name = asset.filename.replace('"', "").replace("\n", "").replace("\r", "")
    return StreamingResponse(
        _file_slice_iterator(abs_path, 0, file_size),
        media_type=asset.mime_type or "application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_dl_name}"',
            "Content-Length": str(file_size),
        },
    )
