import datetime
import json
import logging
import os
import posixpath
import shutil
import time
import uuid
from typing import Any, Callable, Dict, List, Optional, Tuple

from fastapi import HTTPException
from sqlalchemy.orm import Session

from core.authz import AuthzContext, has_min_level
from core.media_ingestor import MediaIngestor, media_ingestor
from database.models import MediaAsset, MediaFolder, ScheduledTask, Service, Storage
from utils.datetime_utils import format_utc_iso

logger = logging.getLogger("MediaManager")

CLOUDHUB_ROOT_DIR = "_cloudhub"
UPLOADS_STAGING_DIR = ".ffmpeg_gui_uploads"
THUMBS_CACHE_DIR = ".ffmpeg_gui_thumbs"
DEFAULT_CHUNK_SIZE = 2 * 1024 * 1024      # 2 MiB for direct LAN uploads
CLOUDHUB_SAFE_CHUNK_SIZE = 512 * 1024     # 512 KiB raw -> ~683 KiB base64 JSON frame (safe under 1 MiB proxies)
MAX_CHUNK_SIZE = 5 * 1024 * 1024          # 5 MiB hard ceiling per chunk
MIN_FREE_MARGIN_BYTES = 50 * 1024 * 1024  # 50 MiB safety margin

VALID_VISIBILITIES = frozenset({"private", "shared_read", "shared_write"})


def sanitize_name(name: str, *, allow_reserved: bool = False) -> str:
    """Validate a single file or directory name (no slashes, traversal, or control bytes)."""
    cleaned = (name or "").strip()
    if not cleaned or cleaned in (".", ".."):
        raise ValueError("Name cannot be empty or relative traversal")
    if "/" in cleaned or "\\" in cleaned or "\x00" in cleaned:
        raise ValueError("Name cannot contain path separators or null bytes")
    if any(ord(ch) < 32 for ch in cleaned):
        raise ValueError("Name contains invalid control characters")
    if not allow_reserved and cleaned in (CLOUDHUB_ROOT_DIR, UPLOADS_STAGING_DIR, THUMBS_CACHE_DIR):
        raise ValueError(f"Name '{cleaned}' is reserved by the system")
    if cleaned.startswith(".ffmpeg_gui"):
        raise ValueError("Name cannot use internal staging prefix")
    return cleaned


def normalize_rel_posix(rel: Optional[str]) -> str:
    """Normalize a relative POSIX path inside a storage and reject escapes."""
    raw = (rel or "").replace("\\", "/").strip().strip("/")
    if not raw:
        return ""
    if "\x00" in raw:
        raise ValueError("Path contains null bytes")
    parts = [p for p in raw.split("/") if p and p != "."]
    if any(p == ".." for p in parts):
        raise ValueError("Path traversal ('..') is forbidden")
    if parts and parts[0] in (UPLOADS_STAGING_DIR, THUMBS_CACHE_DIR):
        raise ValueError("Access to internal system directory is forbidden")
    return posixpath.normpath("/".join(parts))


def resolve_safe_path(storage_path: str, relative_path: Optional[str]) -> str:
    """Resolve a path inside storage_path safely using realpath + commonpath confinement."""
    root = os.path.realpath(os.path.abspath(storage_path))
    rel = normalize_rel_posix(relative_path)
    if not rel:
        return root
    # Resolve parent realpath + basename so non-existent targets remain protected against parent symlinks
    abs_candidate = os.path.abspath(os.path.join(root, rel))
    parent_real = os.path.realpath(os.path.dirname(abs_candidate))
    if os.path.commonpath([root, parent_real]) != root:
        raise ValueError("Target directory escapes storage root")
    target_real = os.path.realpath(abs_candidate)
    if os.path.commonpath([root, target_real]) != root:
        raise ValueError("Target path escapes storage root")
    return target_real


def get_staging_dir(storage_path: str) -> str:
    root = os.path.realpath(os.path.abspath(storage_path))
    staging = os.path.join(root, UPLOADS_STAGING_DIR)
    os.makedirs(staging, exist_ok=True)
    return staging


def get_thumbs_dir(storage_path: str, create: bool = False) -> str:
    root = os.path.realpath(os.path.abspath(storage_path))
    thumbs = os.path.join(root, THUMBS_CACHE_DIR)
    if create:
        os.makedirs(thumbs, exist_ok=True)
    return thumbs


def get_asset_thumb_path(storage_path: str, asset_id: int) -> str:
    return os.path.join(get_thumbs_dir(storage_path, create=False), f"{int(asset_id)}.jpg")


def delete_asset_thumbnail(storage_path: str, asset_id: int) -> bool:
    if not storage_path or asset_id is None:
        return False
    try:
        thumb_path = get_asset_thumb_path(storage_path, int(asset_id))
        if os.path.isfile(thumb_path):
            os.unlink(thumb_path)
            return True
    except OSError as err:
        logger.debug(f"Failed deleting thumbnail for asset #{asset_id}: {err}")
    return False


def prune_orphan_thumbnails(db: Session, storage: Storage) -> int:
    """Remove cached .ffmpeg_gui_thumbs/*.jpg files whose MediaAsset is deleted or missing."""
    thumbs_dir = get_thumbs_dir(storage.path, create=False)
    if not os.path.isdir(thumbs_dir):
        return 0
    live_ids = {
        row[0]
        for row in db.query(MediaAsset.id)
        .filter(MediaAsset.storage_id == storage.id, MediaAsset.status != "missing")
        .all()
    }
    pruned = 0
    try:
        entries = list(os.scandir(thumbs_dir))
    except OSError:
        return 0
    for entry in entries:
        if not entry.is_file(follow_symlinks=False):
            continue
        stem, ext = os.path.splitext(entry.name)
        if ext.lower() != ".jpg":
            continue
        keep = False
        if stem.isdigit() and int(stem) in live_ids:
            keep = True
        if not keep:
            try:
                os.unlink(entry.path)
                pruned += 1
            except OSError:
                pass
    return pruned


def ensure_storage_system_folders(db: Session, storage: Storage) -> Tuple[MediaFolder, MediaFolder]:
    """Ensure a Media Storage has its two system root folders: Local/Owner and Shared/CloudHub."""
    if not storage or storage.type != "media":
        raise ValueError("Folders are only provisioned for storages of type 'media'")

    try:
        from core.storage_probe import probe_storage_sync
    except ImportError:
        from backend.core.storage_probe import probe_storage_sync

    probe = probe_storage_sync(storage.path, timeout=2.0, ensure_dir=True)
    if probe.timed_out or not probe.exists:
        raise OSError(probe.write_error or "Storage path unavailable")

    os.makedirs(storage.path, exist_ok=True)
    cloudhub_disk = os.path.join(os.path.realpath(storage.path), CLOUDHUB_ROOT_DIR)
    os.makedirs(cloudhub_disk, exist_ok=True)

    owner_folder = (
        db.query(MediaFolder)
        .filter(MediaFolder.storage_id == storage.id, MediaFolder.relative_dir == "")
        .first()
    )
    if not owner_folder:
        owner_folder = MediaFolder(
            storage_id=storage.id,
            parent_id=None,
            name="Local / Owner",
            relative_dir="",
            is_system=True,
            is_owner_folder=True,
            owner_username=None,
            visibility="private",
            created_by="system",
        )
        db.add(owner_folder)
        db.commit()
        db.refresh(owner_folder)

    cloudhub_folder = (
        db.query(MediaFolder)
        .filter(MediaFolder.storage_id == storage.id, MediaFolder.relative_dir == CLOUDHUB_ROOT_DIR)
        .first()
    )
    if not cloudhub_folder:
        cloudhub_folder = MediaFolder(
            storage_id=storage.id,
            parent_id=None,
            name="Shared / CloudHub",
            relative_dir=CLOUDHUB_ROOT_DIR,
            is_system=True,
            is_owner_folder=False,
            owner_username=None,
            visibility="shared_write",
            created_by="system",
        )
        db.add(cloudhub_folder)
        db.commit()
        db.refresh(cloudhub_folder)

    return owner_folder, cloudhub_folder


def ensure_all_media_storage_folders(db: Session) -> None:
    storages = db.query(Storage).filter(Storage.type == "media").all()
    for st in storages:
        try:
            ensure_storage_system_folders(db, st)
        except Exception as err:
            logger.warning(f"Failed provisioning media folders for storage #{st.id} ({st.path}): {err}")


def can_folder_action(ctx: AuthzContext, folder: MediaFolder, action: str) -> bool:
    """
    Evaluate RBAC + Folder Ownership hierarchy.

    Actions: 'read', 'upload', 'manage', 'delete', 'set_visibility'.
    """
    if ctx.is_owner:
        return True

    media_lvl = ctx.domain_level("media")
    if folder.is_owner_folder:
        # CloudHub operators/admins can NEVER mutate Owner folders; read only when Owner shared it.
        if action == "read":
            return folder.visibility == "shared_read" and has_min_level(media_lvl, "monitor")
        return False

    # Inside _cloudhub/ space:
    # Tenant admin (media:admin) holds top authority across all _cloudhub folders (even other users' private).
    if has_min_level(media_lvl, "admin"):
        return True

    is_creator = bool(folder.owner_username and folder.owner_username == ctx.username)
    if folder.visibility == "private" and not is_creator:
        return False

    if action == "read":
        return has_min_level(media_lvl, "monitor")
    if action == "upload":
        return has_min_level(media_lvl, "operate") and (is_creator or folder.visibility == "shared_write")
    if action == "manage":
        return has_min_level(media_lvl, "manage") and (is_creator or folder.visibility == "shared_write")
    if action == "set_visibility":
        return has_min_level(media_lvl, "manage") and is_creator
    if action == "delete":
        return False
    return False


def require_folder_action(ctx: AuthzContext, folder: MediaFolder, action: str) -> None:
    if not can_folder_action(ctx, folder, action):
        raise HTTPException(
            status_code=403,
            detail=f"Insufficient permissions to {action} media folder '{folder.name}'",
        )


def serialize_folder(folder: MediaFolder, ctx: AuthzContext, asset_count: Optional[int] = None) -> Dict[str, Any]:
    return {
        "id": folder.id,
        "storage_id": folder.storage_id,
        "parent_id": folder.parent_id,
        "name": folder.name,
        "relative_dir": folder.relative_dir,
        "is_system": bool(folder.is_system),
        "is_owner_folder": bool(folder.is_owner_folder),
        "owner_username": folder.owner_username,
        "visibility": folder.visibility,
        "created_by": folder.created_by,
        "created_at": format_utc_iso(folder.created_at),
        "updated_at": format_utc_iso(folder.updated_at),
        "asset_count": asset_count,
        "permissions": {
            "can_read": can_folder_action(ctx, folder, "read"),
            "can_upload": can_folder_action(ctx, folder, "upload"),
            "can_manage": can_folder_action(ctx, folder, "manage"),
            "can_delete": can_folder_action(ctx, folder, "delete") and not bool(folder.is_system),
            "can_set_visibility": can_folder_action(ctx, folder, "set_visibility"),
        },
    }


def _extract_input_nodes(input_cfg: Optional[dict]) -> List[dict]:
    if not isinstance(input_cfg, dict):
        return []
    nodes: List[dict] = []
    if "input1" in input_cfg and isinstance(input_cfg["input1"], dict):
        nodes.append(input_cfg["input1"])
    if input_cfg.get("use_secondary_input") and isinstance(input_cfg.get("input2"), dict):
        nodes.append(input_cfg["input2"])
    if not nodes and input_cfg.get("type"):
        nodes.append(input_cfg)
    return nodes


def find_asset_references(
    db: Session,
    asset: MediaAsset,
    storage_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Find all Services and ScheduledTasks referencing this MediaAsset by ID or file path."""
    if storage_path is None:
        st = db.query(Storage).filter(Storage.id == asset.storage_id).first()
        storage_path = st.path if st else ""

    abs_asset = ""
    if storage_path:
        try:
            abs_asset = os.path.realpath(os.path.join(storage_path, asset.relative_path))
        except Exception:
            abs_asset = ""

    def _matches_node(node: Any) -> bool:
        if not isinstance(node, dict):
            return False
        if node.get("media_asset_id") == asset.id:
            return True
        if (
            node.get("storage_id") == asset.storage_id
            and normalize_safe_eq(node.get("relative_path"), asset.relative_path)
        ):
            return True
        raw_p = node.get("path")
        if raw_p and abs_asset:
            try:
                if os.path.realpath(os.path.abspath(str(raw_p))) == abs_asset:
                    return True
            except Exception:
                pass
        return False

    refs: List[Dict[str, Any]] = []
    for svc in db.query(Service).all():
        cfg = svc.config or {}
        nodes_to_check = _extract_input_nodes(cfg.get("input_config")) + _extract_input_nodes(cfg.get("fallback_input"))
        matched = any(_matches_node(n) for n in nodes_to_check)
        if not matched:
            overlays = (cfg.get("filter_config") or {}).get("overlays") or []
            matched = any(_matches_node(ov) for ov in overlays if isinstance(ov, dict) and ov.get("type") == "image")
        if matched:
            refs.append({
                "entity_type": "service",
                "id": svc.id,
                "name": svc.name,
                "status": svc.status,
                "is_running": svc.status in ("running", "starting", "restarting"),
            })

    for task in db.query(ScheduledTask).all():
        matched = any(_matches_node(n) for n in _extract_input_nodes(task.input_config))
        if not matched:
            overlays = (task.filter_config or {}).get("overlays") or []
            matched = any(_matches_node(ov) for ov in overlays if isinstance(ov, dict) and ov.get("type") == "image")
        if matched:
            refs.append({
                "entity_type": "task",
                "id": task.id,
                "name": task.name,
                "status": "active" if task.is_active else "paused",
                "is_running": False,
            })

    return refs


def normalize_safe_eq(a: Optional[str], b: str) -> bool:
    if not a:
        return False
    try:
        return normalize_rel_posix(a) == normalize_rel_posix(b)
    except ValueError:
        return False


def serialize_asset(
    asset: MediaAsset,
    folder: Optional[MediaFolder] = None,
    used_by: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    return {
        "id": asset.id,
        "storage_id": asset.storage_id,
        "folder_id": asset.folder_id,
        "folder_name": folder.name if folder else None,
        "folder_relative_dir": folder.relative_dir if folder else None,
        "relative_path": asset.relative_path,
        "filename": asset.filename,
        "media_kind": asset.media_kind,
        "status": asset.status,
        "origin": asset.origin,
        "size_bytes": asset.size_bytes,
        "mtime_ns": asset.mtime_ns,
        "mime_type": asset.mime_type,
        "container_format": asset.container_format,
        "duration_sec": asset.duration_sec,
        "width": asset.width,
        "height": asset.height,
        "fps": asset.fps,
        "video_codec": asset.video_codec,
        "audio_codec": asset.audio_codec,
        "audio_channels": asset.audio_channels,
        "sample_rate": asset.sample_rate,
        "bitrate_kbps": asset.bitrate_kbps,
        "has_alpha": bool(asset.has_alpha),
        "browser_playable": bool(asset.browser_playable),
        "probe_error": asset.probe_error,
        "source_service_id": asset.source_service_id,
        "source_task_id": asset.source_task_id,
        "created_by": asset.created_by,
        "created_channel": asset.created_channel,
        "notes": asset.notes,
        "used_by": used_by if used_by is not None else [],
        "created_at": format_utc_iso(asset.created_at),
        "updated_at": format_utc_iso(asset.updated_at),
    }


def _deepest_matching_folder(folders: List[MediaFolder], rel_dir: str) -> MediaFolder:
    rel_dir = (rel_dir or "").strip("/")
    exact = next((f for f in folders if f.relative_dir == rel_dir), None)
    if exact:
        return exact
    # Fall back to longest matching prefix folder, or Local/Owner ("")
    best: Optional[MediaFolder] = None
    best_len = -1
    for f in folders:
        if f.relative_dir == "":
            if best_len < 0:
                best = f
                best_len = 0
        elif rel_dir == f.relative_dir or rel_dir.startswith(f.relative_dir + "/"):
            if len(f.relative_dir) > best_len:
                best = f
                best_len = len(f.relative_dir)
    assert best is not None
    return best


def create_subfolder(
    db: Session,
    storage: Storage,
    parent_folder: MediaFolder,
    name: str,
    visibility: Optional[str],
    ctx: AuthzContext,
) -> MediaFolder:
    require_folder_action(ctx, parent_folder, "upload")
    clean_name = sanitize_name(name)
    rel_dir = f"{parent_folder.relative_dir}/{clean_name}" if parent_folder.relative_dir else clean_name
    abs_dir = resolve_safe_path(storage.path, rel_dir)

    existing = (
        db.query(MediaFolder)
        .filter(MediaFolder.storage_id == storage.id, MediaFolder.relative_dir == rel_dir)
        .first()
    )
    if existing:
        raise HTTPException(status_code=409, detail=f"Folder '{clean_name}' already exists here")

    is_owner_tree = bool(parent_folder.is_owner_folder)
    if is_owner_tree:
        eff_vis = visibility if visibility in ("private", "shared_read") else "private"
        eff_owner_user = None
    else:
        eff_vis = visibility if visibility in VALID_VISIBILITIES else "shared_write"
        eff_owner_user = None if ctx.is_owner else ctx.username

    os.makedirs(abs_dir, exist_ok=True)
    folder = MediaFolder(
        storage_id=storage.id,
        parent_id=parent_folder.id,
        name=clean_name,
        relative_dir=rel_dir,
        is_system=False,
        is_owner_folder=is_owner_tree,
        owner_username=eff_owner_user,
        visibility=eff_vis,
        created_by=ctx.username or "admin",
    )
    db.add(folder)
    db.commit()
    db.refresh(folder)
    return folder


def _cleanup_stale_upload_files_in_storage(storage_path: str, max_age_hours: int = 24) -> int:
    staging = os.path.join(os.path.realpath(os.path.abspath(storage_path)), UPLOADS_STAGING_DIR)
    if not os.path.isdir(staging):
        return 0
    cutoff = time.time() - (max_age_hours * 3600)
    removed = 0
    for entry in os.scandir(staging):
        if not entry.is_file():
            continue
        try:
            if entry.stat().st_mtime < cutoff:
                os.unlink(entry.path)
                removed += 1
        except Exception as err:
            logger.debug(f"Could not clean stale staging file {entry.path}: {err}")
    return removed


def cleanup_stale_uploads(db: Session, max_age_hours: int = 24) -> int:
    try:
        from core.storage_probe import probe_storage_sync
    except ImportError:
        from backend.core.storage_probe import probe_storage_sync

    total = 0
    for st in db.query(Storage).filter(Storage.type == "media").all():
        probe = probe_storage_sync(st.path, timeout=2.0, ensure_dir=False)
        if probe.timed_out or not probe.exists:
            logger.warning(f"Skipping stale upload cleanup for unavailable storage #{st.id} ({st.path}): {probe.write_error}")
            continue
        total += _cleanup_stale_upload_files_in_storage(st.path, max_age_hours=max_age_hours)
    return total


def init_chunked_upload(
    db: Session,
    storage: Storage,
    folder: MediaFolder,
    filename: str,
    total_size_bytes: int,
    chunk_size_bytes: Optional[int],
    overwrite: bool,
    ctx: AuthzContext,
    via_cloudhub: bool = False,
) -> Dict[str, Any]:
    require_folder_action(ctx, folder, "upload")
    clean_filename = sanitize_name(filename)
    if total_size_bytes < 0:
        raise HTTPException(status_code=400, detail="total_size_bytes must be >= 0")

    is_tunnel = via_cloudhub or ctx.channel == "cloudhub"
    max_allowed = CLOUDHUB_SAFE_CHUNK_SIZE if is_tunnel else MAX_CHUNK_SIZE
    default_size = CLOUDHUB_SAFE_CHUNK_SIZE if is_tunnel else DEFAULT_CHUNK_SIZE
    chunk_size = min(max_allowed, max(64 * 1024, int(chunk_size_bytes or default_size)))
    rel_path = f"{folder.relative_dir}/{clean_filename}" if folder.relative_dir else clean_filename
    target_abs = resolve_safe_path(storage.path, rel_path)

    try:
        from core.storage_probe import probe_storage_sync
    except ImportError:
        from backend.core.storage_probe import probe_storage_sync

    probe = probe_storage_sync(storage.path, timeout=2.0, ensure_dir=False)
    if probe.timed_out:
        raise HTTPException(status_code=503, detail=f"Target Media Storage is unresponsive: {probe.write_error}")
    if not probe.exists:
        raise HTTPException(status_code=503, detail="Target Media Storage is unavailable")

    required_bytes = total_size_bytes + MIN_FREE_MARGIN_BYTES
    if probe.free < total_size_bytes or (total_size_bytes > 0 and probe.free < required_bytes and probe.free < total_size_bytes * 1.05):
        raise HTTPException(status_code=507, detail="Insufficient free space in target Media Storage")

    existing = (
        db.query(MediaAsset)
        .filter(MediaAsset.storage_id == storage.id, MediaAsset.relative_path == rel_path)
        .first()
    )
    if existing or os.path.exists(target_abs):
        if not overwrite:
            raise HTTPException(status_code=409, detail=f"File '{clean_filename}' already exists in this folder")
        if existing:
            if existing.status in ("recording", "ingesting"):
                raise HTTPException(status_code=409, detail="Cannot overwrite file currently being recorded or ingested")
            refs = find_asset_references(db, existing, storage_path=storage.path)
            if any(r["is_running"] for r in refs):
                raise HTTPException(status_code=409, detail="Cannot overwrite asset in use by a running service")
            if not can_folder_action(ctx, folder, "manage") and existing.created_by != ctx.username:
                raise HTTPException(status_code=403, detail="Insufficient permissions to overwrite existing file")

    staging = get_staging_dir(storage.path)
    upload_id = uuid.uuid4().hex
    part_path = os.path.join(staging, f"{upload_id}.part")
    meta_path = os.path.join(staging, f"{upload_id}.json")

    with open(part_path, "wb"):
        pass
    meta = {
        "upload_id": upload_id,
        "storage_id": storage.id,
        "folder_id": folder.id,
        "filename": clean_filename,
        "relative_path": rel_path,
        "total_size_bytes": int(total_size_bytes),
        "chunk_size_bytes": chunk_size,
        "received_bytes": 0,
        "next_index": 0,
        "overwrite": bool(overwrite),
        "created_by": ctx.username or "admin",
        "created_channel": ctx.channel or "local_gui",
        "is_owner": bool(ctx.is_owner),
        "created_at": datetime.datetime.utcnow().isoformat() + "Z",
    }
    with open(meta_path, "w", encoding="utf-8") as mf:
        json.dump(meta, mf)

    return {
        "upload_id": upload_id,
        "chunk_size_bytes": chunk_size,
        "received_bytes": 0,
        "relative_path": rel_path,
    }


def _load_upload_meta(storage: Storage, upload_id: str, ctx: AuthzContext) -> Tuple[str, str, Dict[str, Any]]:
    safe_id = sanitize_name(upload_id)
    staging = get_staging_dir(storage.path)
    part_path = os.path.join(staging, f"{safe_id}.part")
    meta_path = os.path.join(staging, f"{safe_id}.json")
    if not os.path.isfile(meta_path) or not os.path.isfile(part_path):
        raise HTTPException(status_code=404, detail="Upload session not found or expired")
    with open(meta_path, "r", encoding="utf-8") as mf:
        meta = json.load(mf)
    if not ctx.is_owner and meta.get("created_by") != ctx.username:
        raise HTTPException(status_code=403, detail="Cannot access upload session started by another user")
    return part_path, meta_path, meta


def find_upload_storage(db: Session, upload_id: str) -> Optional[Storage]:
    safe_id = sanitize_name(upload_id)
    for st in db.query(Storage).filter(Storage.type == "media").all():
        meta_path = os.path.join(os.path.realpath(st.path), UPLOADS_STAGING_DIR, f"{safe_id}.json")
        if os.path.isfile(meta_path):
            return st
    return None


def write_upload_chunk(
    storage: Storage,
    upload_id: str,
    index: int,
    raw_bytes: bytes,
    ctx: AuthzContext,
) -> Dict[str, Any]:
    if len(raw_bytes) > MAX_CHUNK_SIZE:
        raise HTTPException(status_code=413, detail=f"Chunk exceeds max size of {MAX_CHUNK_SIZE} bytes")
    part_path, meta_path, meta = _load_upload_meta(storage, upload_id, ctx)

    expected_idx = int(meta.get("next_index", 0))
    if index == expected_idx - 1 and index >= 0:
        # Idempotent retry of the previous chunk
        return {
            "upload_id": upload_id,
            "index": index,
            "received_bytes": meta["received_bytes"],
            "total_size_bytes": meta["total_size_bytes"],
            "duplicate_ignored": True,
        }
    if index != expected_idx:
        raise HTTPException(
            status_code=409,
            detail=f"Out-of-order chunk index {index}; expected {expected_idx}",
        )

    new_received = int(meta["received_bytes"]) + len(raw_bytes)
    if new_received > int(meta["total_size_bytes"]):
        raise HTTPException(status_code=400, detail="Uploaded bytes exceed declared total_size_bytes")

    with open(part_path, "ab") as pf:
        pf.write(raw_bytes)

    meta["received_bytes"] = new_received
    meta["next_index"] = expected_idx + 1
    with open(meta_path, "w", encoding="utf-8") as mf:
        json.dump(meta, mf)

    return {
        "upload_id": upload_id,
        "index": index,
        "received_bytes": new_received,
        "total_size_bytes": meta["total_size_bytes"],
    }


async def complete_chunked_upload(
    db: Session,
    storage: Storage,
    upload_id: str,
    ctx: AuthzContext,
    db_session_factory: Callable,
    ingestor: MediaIngestor = media_ingestor,
) -> Dict[str, Any]:
    part_path, meta_path, meta = _load_upload_meta(storage, upload_id, ctx)
    if int(meta["received_bytes"]) != int(meta["total_size_bytes"]):
        raise HTTPException(
            status_code=400,
            detail=f"Incomplete upload: received {meta['received_bytes']} of {meta['total_size_bytes']} bytes",
        )

    folder = db.query(MediaFolder).filter(MediaFolder.id == int(meta["folder_id"])).first()
    if not folder:
        raise HTTPException(status_code=404, detail="Target folder no longer exists")
    require_folder_action(ctx, folder, "upload")

    rel_path = meta["relative_path"]
    target_abs = resolve_safe_path(storage.path, rel_path)
    os.makedirs(os.path.dirname(target_abs), exist_ok=True)
    os.replace(part_path, target_abs)
    try:
        os.unlink(meta_path)
    except OSError:
        pass

    stat = os.stat(target_abs)
    asset = (
        db.query(MediaAsset)
        .filter(MediaAsset.storage_id == storage.id, MediaAsset.relative_path == rel_path)
        .first()
    )
    if asset:
        asset.folder_id = folder.id
        asset.filename = meta["filename"]
        asset.status = "ingesting"
        asset.origin = "upload"
        asset.size_bytes = stat.st_size
        asset.mtime_ns = stat.st_mtime_ns
        asset.created_by = meta["created_by"]
        asset.created_channel = meta["created_channel"]
    else:
        asset = MediaAsset(
            storage_id=storage.id,
            folder_id=folder.id,
            relative_path=rel_path,
            filename=meta["filename"],
            media_kind="other",
            status="ingesting",
            origin="upload",
            size_bytes=stat.st_size,
            mtime_ns=stat.st_mtime_ns,
            created_by=meta["created_by"],
            created_channel=meta["created_channel"],
        )
        db.add(asset)
    db.commit()
    db.refresh(asset)

    await ingestor.ingest_asset(asset.id, db_session_factory)
    db.expire_all()
    refreshed = db.query(MediaAsset).filter(MediaAsset.id == asset.id).first()
    return serialize_asset(refreshed, folder=folder, used_by=[])


def abort_chunked_upload(storage: Storage, upload_id: str, ctx: AuthzContext) -> None:
    part_path, meta_path, _ = _load_upload_meta(storage, upload_id, ctx)
    for p in (part_path, meta_path):
        try:
            if os.path.exists(p):
                os.unlink(p)
        except OSError:
            pass


async def rescan_storage(
    db: Session,
    storage: Storage,
    db_session_factory: Callable,
    target_folder: Optional[MediaFolder] = None,
    ingestor: MediaIngestor = media_ingestor,
) -> Dict[str, int]:
    """Incrementally reconcile filesystem under storage (or target_folder subtree) with SQLite catalog."""
    try:
        from core.ha_parity import cleanup_stale_ha_probes
        cleanup_stale_ha_probes(storage.path)
    except Exception:
        pass
    owner_root, cloudhub_root = ensure_storage_system_folders(db, storage)
    all_folders = (
        db.query(MediaFolder)
        .filter(MediaFolder.storage_id == storage.id)
        .all()
    )
    folder_by_rel: Dict[str, MediaFolder] = {f.relative_dir: f for f in all_folders}

    storage_real = os.path.realpath(os.path.abspath(storage.path))
    scan_rel_prefix = target_folder.relative_dir if target_folder else ""
    scan_abs = resolve_safe_path(storage.path, scan_rel_prefix)

    scanned = 0
    added = 0
    updated = 0
    missing = 0
    errors = 0
    seen_rel_paths = set()
    to_ingest_ids: List[int] = []

    if os.path.isdir(scan_abs):
        for current_root, dirnames, filenames in os.walk(scan_abs, followlinks=False):
            # Prune staging, thumbs and hidden directories
            dirnames[:] = sorted(
                d for d in dirnames
                if d not in (UPLOADS_STAGING_DIR, THUMBS_CACHE_DIR) and not d.startswith(".")
            )
            rel_dir_raw = os.path.relpath(current_root, storage_real)
            rel_dir = "" if rel_dir_raw == "." else rel_dir_raw.replace(os.sep, "/").strip("/")

            # Auto-provision folder records for newly discovered subdirectories on disk
            if rel_dir and rel_dir not in folder_by_rel:
                parent_rel = posixpath.dirname(rel_dir)
                if parent_rel == ".":
                    parent_rel = ""
                parent_obj = folder_by_rel.get(parent_rel) or (
                    cloudhub_root if rel_dir == CLOUDHUB_ROOT_DIR or rel_dir.startswith(CLOUDHUB_ROOT_DIR + "/") else owner_root
                )
                in_cloudhub = rel_dir == CLOUDHUB_ROOT_DIR or rel_dir.startswith(CLOUDHUB_ROOT_DIR + "/")
                new_folder = MediaFolder(
                    storage_id=storage.id,
                    parent_id=parent_obj.id,
                    name=posixpath.basename(rel_dir),
                    relative_dir=rel_dir,
                    is_system=False,
                    is_owner_folder=not in_cloudhub,
                    owner_username=None,
                    visibility="shared_write" if in_cloudhub else "private",
                    created_by="system",
                )
                db.add(new_folder)
                db.commit()
                db.refresh(new_folder)
                folder_by_rel[rel_dir] = new_folder
                all_folders.append(new_folder)

            folder_obj = _deepest_matching_folder(all_folders, rel_dir)

            for fname in sorted(filenames):
                if fname.startswith("."):
                    continue
                abs_file = os.path.join(current_root, fname)
                if not os.path.isfile(abs_file) or os.path.islink(abs_file):
                    continue
                rel_file = f"{rel_dir}/{fname}" if rel_dir else fname
                seen_rel_paths.add(rel_file)
                scanned += 1
                try:
                    st_res = os.stat(abs_file)
                except OSError:
                    errors += 1
                    continue

                asset = (
                    db.query(MediaAsset)
                    .filter(MediaAsset.storage_id == storage.id, MediaAsset.relative_path == rel_file)
                    .first()
                )
                if asset:
                    if (
                        asset.size_bytes == st_res.st_size
                        and asset.mtime_ns == st_res.st_mtime_ns
                        and asset.status == "ready"
                        and asset.folder_id == folder_obj.id
                    ):
                        continue
                    if asset.status == "recording":
                        continue
                    asset.folder_id = folder_obj.id
                    asset.size_bytes = st_res.st_size
                    asset.mtime_ns = st_res.st_mtime_ns
                    asset.status = "ingesting"
                    db.commit()
                    updated += 1
                    to_ingest_ids.append(asset.id)
                else:
                    asset = MediaAsset(
                        storage_id=storage.id,
                        folder_id=folder_obj.id,
                        relative_path=rel_file,
                        filename=fname,
                        media_kind="other",
                        status="ingesting",
                        origin="discovered",
                        size_bytes=st_res.st_size,
                        mtime_ns=st_res.st_mtime_ns,
                        created_by="system",
                        created_channel="rescan",
                    )
                    db.add(asset)
                    db.commit()
                    db.refresh(asset)
                    added += 1
                    to_ingest_ids.append(asset.id)

    # Mark missing assets in scope that no longer exist on disk
    existing_assets = db.query(MediaAsset).filter(MediaAsset.storage_id == storage.id).all()
    for asset in existing_assets:
        if scan_rel_prefix:
            if not (asset.relative_path == scan_rel_prefix or asset.relative_path.startswith(scan_rel_prefix + "/")):
                continue
        if asset.status in ("recording", "ingesting"):
            continue
        if asset.relative_path not in seen_rel_paths:
            if asset.status != "missing":
                asset.status = "missing"
                delete_asset_thumbnail(storage.path, asset.id)
                missing += 1
    db.commit()

    # Probe queued assets sequentially/bounded via MediaIngestor semaphore
    for aid in to_ingest_ids:
        res = await ingestor.ingest_asset(aid, db_session_factory)
        if res and res.get("status") == "error":
            errors += 1

    pruned_thumbs = prune_orphan_thumbnails(db, storage)

    return {
        "scanned": scanned,
        "added": added,
        "updated": updated,
        "missing": missing,
        "errors": errors,
        "pruned_thumbs": pruned_thumbs,
    }


def resolve_media_asset_path(
    db: Session,
    asset_id: Any,
) -> Optional[Tuple[str, int, str]]:
    """Resolve (abs_path, storage_id, relative_path) for a cataloged MediaAsset ID."""
    if asset_id is None:
        return None
    try:
        aid = int(asset_id)
    except (TypeError, ValueError):
        return None
    asset = db.query(MediaAsset).filter(MediaAsset.id == aid).first()
    if not asset:
        return None
    storage = db.query(Storage).filter(Storage.id == asset.storage_id).first()
    if not storage or not storage.path:
        return None
    return resolve_safe_path(storage.path, asset.relative_path), storage.id, asset.relative_path


def resolve_media_folder_dir(
    db: Session,
    folder_id: Any,
) -> Optional[Tuple[str, int, str]]:
    """Resolve (abs_dir, storage_id, relative_dir) for a MediaFolder ID."""
    if folder_id is None:
        return None
    try:
        fid = int(folder_id)
    except (TypeError, ValueError):
        return None
    folder = db.query(MediaFolder).filter(MediaFolder.id == fid).first()
    if not folder:
        return None
    storage = db.query(Storage).filter(Storage.id == folder.storage_id).first()
    if not storage or not storage.path:
        return None
    return resolve_safe_path(storage.path, folder.relative_dir), storage.id, folder.relative_dir


def find_containing_folder(db: Session, storage: Storage, rel_posix: str) -> MediaFolder:
    """Return deepest cataloged MediaFolder matching rel_posix (auto-provisioning system roots)."""
    ensure_storage_system_folders(db, storage)
    all_folders = db.query(MediaFolder).filter(MediaFolder.storage_id == storage.id).all()
    clean_rel = (rel_posix or "").strip("/")
    return _deepest_matching_folder(all_folders, clean_rel)


def _resolve_manual_storage_and_folder(
    db: Session,
    ctx: AuthzContext,
    storage_id: Any,
    relative_path: Optional[str],
    raw_path: Optional[str],
) -> Tuple[Optional[Storage], Optional[MediaFolder], str]:
    """Confine manual file paths to Storage(type='media') and locate enclosing MediaFolder."""
    if storage_id is not None and str(storage_id).strip() != "":
        try:
            sid = int(storage_id)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="Invalid storage_id")
        storage = db.query(Storage).filter(Storage.id == sid, Storage.type == "media").first()
        if not storage:
            raise HTTPException(
                status_code=403 if not ctx.is_owner else 404,
                detail="Target storage is not an authorized Media Storage",
            )
        try:
            rel_posix = normalize_rel_posix(relative_path or "")
        except ValueError as ve:
            raise HTTPException(status_code=400, detail=str(ve))
        resolve_safe_path(storage.path, rel_posix)
        folder = find_containing_folder(db, storage, rel_posix)
        return storage, folder, rel_posix

    path_str = (raw_path or "").strip()
    if not path_str:
        return None, None, ""

    try:
        abs_real = os.path.realpath(os.path.abspath(path_str))
    except OSError:
        if not ctx.is_owner:
            raise HTTPException(status_code=403, detail="Invalid file path outside Media Storage")
        return None, None, ""

    best_st: Optional[Storage] = None
    best_len = -1
    for st in db.query(Storage).filter(Storage.type == "media").all():
        if not st.path:
            continue
        try:
            st_real = os.path.realpath(os.path.abspath(st.path))
            if os.path.commonpath([st_real, abs_real]) == st_real and len(st_real) > best_len:
                best_st = st
                best_len = len(st_real)
        except Exception:
            continue

    if not best_st:
        if not ctx.is_owner:
            raise HTTPException(
                status_code=403,
                detail="CloudHub users may only reference files inside an authorized Media Storage",
            )
        return None, None, ""

    st_real = os.path.realpath(os.path.abspath(best_st.path))
    rel_raw = "" if abs_real == st_real else os.path.relpath(abs_real, st_real).replace(os.sep, "/").strip("/")
    try:
        rel_posix = normalize_rel_posix(rel_raw)
    except ValueError as ve:
        raise HTTPException(status_code=403 if not ctx.is_owner else 400, detail=str(ve))
    folder = find_containing_folder(db, best_st, rel_posix)
    return best_st, folder, rel_posix


def validate_and_sync_media_io_config(
    db: Session,
    ctx: AuthzContext,
    input_cfg: Optional[dict],
    output_cfg: Optional[dict],
    filter_cfg: Optional[dict],
    fallback_cfg: Optional[dict] = None,
) -> None:
    """Sync managed media_asset_id / media_folder_id references and enforce CloudHub path confinement."""
    # 1. Input nodes (primary + optional fallback)
    for node in _extract_input_nodes(input_cfg) + _extract_input_nodes(fallback_cfg):
        if not isinstance(node, dict) or node.get("type") != "file":
            continue
        asset_id = node.get("media_asset_id")
        if asset_id is not None and str(asset_id).strip() != "":
            try:
                aid = int(asset_id)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="Invalid input media_asset_id")
            asset = db.query(MediaAsset).filter(MediaAsset.id == aid).first()
            if not asset:
                raise HTTPException(status_code=404, detail="Selected input media asset not found")
            folder = db.query(MediaFolder).filter(MediaFolder.id == asset.folder_id).first()
            storage = db.query(Storage).filter(Storage.id == asset.storage_id).first()
            if not folder or not storage:
                raise HTTPException(status_code=404, detail="Selected input media asset storage/folder not found")
            if not ctx.is_owner:
                require_folder_action(ctx, folder, "read")
            node["media_source_mode"] = "managed"
            node["media_asset_id"] = asset.id
            node["storage_id"] = asset.storage_id
            node["relative_path"] = asset.relative_path
            node["path"] = resolve_safe_path(storage.path, asset.relative_path)
        elif not ctx.is_owner:
            storage, folder, rel_posix = _resolve_manual_storage_and_folder(
                db, ctx, node.get("storage_id"), node.get("relative_path"), node.get("path")
            )
            if folder:
                require_folder_action(ctx, folder, "read")
                if storage and rel_posix:
                    node["storage_id"] = storage.id
                    node["relative_path"] = rel_posix

    # 2. Image Overlays
    overlays = (filter_cfg or {}).get("overlays") or []
    if isinstance(overlays, list):
        for ov in overlays:
            if not isinstance(ov, dict) or ov.get("type") != "image":
                continue
            asset_id = ov.get("media_asset_id")
            if asset_id is not None and str(asset_id).strip() != "":
                try:
                    aid = int(asset_id)
                except (TypeError, ValueError):
                    raise HTTPException(status_code=400, detail="Invalid overlay media_asset_id")
                asset = db.query(MediaAsset).filter(MediaAsset.id == aid).first()
                if not asset:
                    raise HTTPException(status_code=404, detail="Selected overlay image asset not found")
                folder = db.query(MediaFolder).filter(MediaFolder.id == asset.folder_id).first()
                storage = db.query(Storage).filter(Storage.id == asset.storage_id).first()
                if not folder or not storage:
                    raise HTTPException(status_code=404, detail="Selected overlay image storage/folder not found")
                if not ctx.is_owner:
                    require_folder_action(ctx, folder, "read")
                ov["media_source_mode"] = "managed"
                ov["media_asset_id"] = asset.id
                ov["storage_id"] = asset.storage_id
                ov["relative_path"] = asset.relative_path
                ov["path"] = resolve_safe_path(storage.path, asset.relative_path)
            elif not ctx.is_owner:
                storage, folder, rel_posix = _resolve_manual_storage_and_folder(
                    db, ctx, ov.get("storage_id"), ov.get("relative_path"), ov.get("path")
                )
                if folder:
                    require_folder_action(ctx, folder, "read")
                    if storage and rel_posix:
                        ov["storage_id"] = storage.id
                        ov["relative_path"] = rel_posix

    # 3. Output file destination
    if isinstance(output_cfg, dict) and output_cfg.get("type") == "file":
        if bool(output_cfg.get("align_to_clock")):
            from core.media_recording import is_valid_wallclock_segment_duration

            seg_dur_val = output_cfg.get("segment_duration_seconds")
            effective_seg_dur = 1800 if seg_dur_val is None else seg_dur_val
            if not is_valid_wallclock_segment_duration(effective_seg_dur):
                raise HTTPException(
                    status_code=400,
                    detail="Wallclock alignment requires segment_duration_seconds to evenly divide 3600s (1 hour), e.g. 300, 600, 900, 1200, 1800, or 3600.",
                )

        folder_id = output_cfg.get("media_folder_id")
        if folder_id is not None and str(folder_id).strip() != "":
            try:
                fid = int(folder_id)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="Invalid output media_folder_id")
            folder = db.query(MediaFolder).filter(MediaFolder.id == fid).first()
            if not folder:
                raise HTTPException(status_code=404, detail="Selected output media folder not found")
            storage = db.query(Storage).filter(Storage.id == folder.storage_id).first()
            if not storage:
                raise HTTPException(status_code=404, detail="Selected output media storage not found")
            if not ctx.is_owner:
                require_folder_action(ctx, folder, "upload")
            raw_prefix = output_cfg.get("filename_prefix")
            if raw_prefix is not None and str(raw_prefix).strip() != "":
                try:
                    sanitize_name(str(raw_prefix))
                except ValueError as ve:
                    raise HTTPException(status_code=400, detail=f"Invalid filename_prefix: {ve}")
            output_cfg["media_source_mode"] = "managed"
            output_cfg["media_folder_id"] = folder.id
            output_cfg["storage_id"] = storage.id
            output_cfg["relative_path"] = folder.relative_dir
        elif not ctx.is_owner:
            storage, folder, rel_posix = _resolve_manual_storage_and_folder(
                db, ctx, output_cfg.get("storage_id"), output_cfg.get("relative_path"), output_cfg.get("path")
            )
            if folder:
                require_folder_action(ctx, folder, "upload")
                if storage and rel_posix:
                    output_cfg["storage_id"] = storage.id
                    output_cfg["relative_path"] = rel_posix


def is_cloudhub_scoped_cleanup_task(db: Session, in_cfg: Optional[Dict[str, Any]]) -> bool:
    """Return True if an existing media_cleanup task is safely confined to _cloudhub/."""
    cfg = in_cfg if isinstance(in_cfg, dict) else {}
    if bool(cfg.get("scope_cloudhub_only")):
        return True
    raw_fid = cfg.get("folder_id")
    if raw_fid is None or str(raw_fid).strip() == "":
        return False
    try:
        fid = int(raw_fid)
    except (TypeError, ValueError):
        return False
    folder = db.query(MediaFolder).filter(MediaFolder.id == fid).first()
    if not folder:
        return False
    return (not bool(folder.is_owner_folder)) and (
        folder.relative_dir == CLOUDHUB_ROOT_DIR
        or folder.relative_dir.startswith(CLOUDHUB_ROOT_DIR + "/")
    )


def validate_media_cleanup_config(
    db: Session,
    ctx: AuthzContext,
    in_cfg: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Validate and normalize system://media_cleanup input_config with RBAC & CloudHub confinement."""
    if not ctx.is_owner and not ctx.has_domain("media", "admin"):
        raise HTTPException(
            status_code=403,
            detail="Media 'admin' permission required to manage media cleanup tasks",
        )

    cfg = dict(in_cfg) if isinstance(in_cfg, dict) else {}

    raw_sid = cfg.get("storage_id")
    if raw_sid is None or str(raw_sid).strip() == "":
        raise HTTPException(status_code=400, detail="storage_id is required for media_cleanup tasks")
    try:
        sid = int(raw_sid)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Invalid storage_id for media_cleanup task")

    storage = db.query(Storage).filter(Storage.id == sid).first()
    if not storage or storage.type != "media":
        raise HTTPException(status_code=400, detail="Selected storage does not exist or is not a media storage")

    ensure_storage_system_folders(db, storage)

    raw_fid = cfg.get("folder_id")
    folder_id: Optional[int] = None
    if raw_fid is not None and str(raw_fid).strip() != "":
        try:
            fid = int(raw_fid)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="Invalid folder_id for media_cleanup task")
        folder = db.query(MediaFolder).filter(MediaFolder.id == fid).first()
        if not folder or folder.storage_id != storage.id:
            raise HTTPException(status_code=400, detail="Selected media folder does not belong to the chosen storage")
        if not ctx.is_owner and folder.is_owner_folder:
            raise HTTPException(
                status_code=403,
                detail="CloudHub operators cannot target Local / Owner folders for media cleanup",
            )
        folder_id = folder.id

    scope_cloudhub_only = True if not ctx.is_owner else bool(cfg.get("scope_cloudhub_only", False))
    include_subfolders = bool(cfg.get("include_subfolders", True))

    origin_filter = str(cfg.get("origin_filter") or "ffmpeg_output_only").strip()
    if origin_filter not in ("ffmpeg_output_only", "all"):
        raise HTTPException(status_code=400, detail="origin_filter must be 'ffmpeg_output_only' or 'all'")

    raw_age = cfg.get("max_age_hours")
    max_age_hours: Optional[int] = None
    if raw_age is not None and str(raw_age).strip() != "":
        try:
            max_age_hours = int(raw_age)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="max_age_hours must be an integer")
        if max_age_hours < 1:
            raise HTTPException(status_code=400, detail="max_age_hours must be >= 1")

    raw_usage = cfg.get("max_usage_percent")
    max_usage_percent: Optional[int] = None
    if raw_usage is not None and str(raw_usage).strip() != "":
        try:
            max_usage_percent = int(raw_usage)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="max_usage_percent must be an integer")
        if max_usage_percent < 10 or max_usage_percent > 99:
            raise HTTPException(status_code=400, detail="max_usage_percent must be between 10 and 99")

    purge_missing_records = bool(cfg.get("purge_missing_records", True))
    dry_run = bool(cfg.get("dry_run", False))

    if max_age_hours is None and max_usage_percent is None and not purge_missing_records:
        raise HTTPException(
            status_code=400,
            detail="Enable at least one cleanup rule: max_age_hours, max_usage_percent, or purge_missing_records",
        )

    return {
        "type": "media_cleanup",
        "storage_id": storage.id,
        "folder_id": folder_id,
        "scope_cloudhub_only": scope_cloudhub_only,
        "include_subfolders": include_subfolders,
        "origin_filter": origin_filter,
        "max_age_hours": max_age_hours,
        "max_usage_percent": max_usage_percent,
        "purge_missing_records": purge_missing_records,
        "dry_run": dry_run,
    }


def resolve_cleanup_folder_ids(
    db: Session,
    storage: Storage,
    folder_id: Optional[int],
    include_subfolders: bool,
    scope_cloudhub_only: bool,
) -> List[int]:
    """Resolve eligible MediaFolder IDs within storage respecting subfolder recursion and _cloudhub confinement."""
    all_folders = (
        db.query(MediaFolder)
        .filter(MediaFolder.storage_id == storage.id)
        .all()
    )
    if scope_cloudhub_only:
        eligible = [
            f for f in all_folders
            if (not bool(f.is_owner_folder))
            and (f.relative_dir == CLOUDHUB_ROOT_DIR or f.relative_dir.startswith(CLOUDHUB_ROOT_DIR + "/"))
        ]
    else:
        eligible = list(all_folders)

    if folder_id is None:
        return [f.id for f in eligible]

    by_id = {f.id: f for f in eligible}
    target = by_id.get(folder_id)
    if target is None:
        raise ValueError(
            f"Target folder #{folder_id} not found in storage #{storage.id}"
            + (" within CloudHub scope" if scope_cloudhub_only else "")
        )

    if not include_subfolders:
        return [target.id]

    # Collect target and all descendants via parent_id tree plus matching POSIX prefix inside same owner/shared zone
    children_by_parent: Dict[Optional[int], List[MediaFolder]] = {}
    for f in eligible:
        children_by_parent.setdefault(f.parent_id, []).append(f)

    selected_ids = set()
    queue = [target.id]
    while queue:
        cur_id = queue.pop(0)
        if cur_id in selected_ids:
            continue
        selected_ids.add(cur_id)
        for child in children_by_parent.get(cur_id, []):
            queue.append(child.id)

    for f in eligible:
        if f.id in selected_ids or bool(f.is_owner_folder) != bool(target.is_owner_folder):
            continue
        if target.relative_dir == "":
            # Local / Owner root subtree only (owner check above already excludes _cloudhub/)
            selected_ids.add(f.id)
        elif f.relative_dir == target.relative_dir or f.relative_dir.startswith(target.relative_dir + "/"):
            selected_ids.add(f.id)

    return [f.id for f in eligible if f.id in selected_ids]


