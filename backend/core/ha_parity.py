import configparser
import copy
import datetime
import json
import logging
import os
import re
import secrets
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional, Tuple

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

try:
    from core.audit_logger import audit_logger
    from core.forge_revisions import build_recipe_snapshot, compute_recipe_diff
    from database.models import (
        InstalledSdk,
        MediaAsset,
        MediaFolder,
        PeerRemoteNode,
        Service,
        SoftwareBuild,
        Storage,
        SystemSettings,
    )
except ImportError:
    from backend.core.audit_logger import audit_logger
    from backend.core.forge_revisions import build_recipe_snapshot, compute_recipe_diff
    from backend.database.models import (
        InstalledSdk,
        MediaAsset,
        MediaFolder,
        PeerRemoteNode,
        Service,
        SoftwareBuild,
        Storage,
        SystemSettings,
    )

logger = logging.getLogger("HAParity")

HA_PROBE_PREFIX = ".ffmpeg_gui_ha_probe_"
HA_STORAGE_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,47}$")

SHARED_FS_TYPES = frozenset(
    {
        "nfs",
        "nfs4",
        "cifs",
        "smb3",
        "smbfs",
        "ceph",
        "fuse.ceph",
        "glusterfs",
        "fuse.glusterfs",
        "virtiofs",
        "9p",
        "ocfs2",
        "gfs2",
        "lustre",
        "fuse.sshfs",
    }
)

_SDK_TYPE_MAPPING = {
    "decklink": "decklink",
    "ndi": "ndi",
    "ndi_patch_file": "ndi",
    "nvenc_headers": "nvenc",
}

_SERVICE_BUILD_SOFTWARE_MAP = {
    "ffmpeg_stream": "ffmpeg",
    "icecast_server": "icecast2",
    "mediamtx_hub": "mediamtx",
    "pipewire_hub": "pipewire",
    "kiosk_browser": "chromium",
}


def validate_ha_storage_key(raw_key: Optional[str]) -> str:
    """Validate and normalize a portable ha_storage_key slug."""
    cleaned = (raw_key or "").strip().lower()
    if not HA_STORAGE_KEY_RE.match(cleaned):
        raise HTTPException(
            status_code=400,
            detail={
                "code": "INVALID_HA_STORAGE_KEY",
                "message": "ha_storage_key must be 2-48 lowercase alphanumeric characters, '-' or '_' (starting with [a-z0-9]).",
            },
        )
    return cleaned


def detect_mount_fs_type(path: str, mounts_file: str = "/proc/mounts") -> Tuple[Optional[str], bool]:
    """Detect filesystem type for path from /proc/mounts and classify whether it is network/shared."""
    if not path:
        return None, False
    try:
        from core.storage_probe import is_storage_circuit_open
    except ImportError:
        from backend.core.storage_probe import is_storage_circuit_open

    abs_target = os.path.abspath(path)
    if is_storage_circuit_open(abs_target):
        target = abs_target
    else:
        try:
            target = os.path.realpath(abs_target)
        except OSError:
            target = abs_target

    best_mp_len = -1
    best_fs: Optional[str] = None
    try:
        with open(mounts_file, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) < 3:
                    continue
                mp = parts[1].replace("\\040", " ").replace("\\011", "\t")
                fs_type = parts[2].strip().lower()
                if mp == "/":
                    matched = target.startswith("/")
                else:
                    matched = target == mp or target.startswith(mp.rstrip("/") + "/")
                if matched and len(mp) > best_mp_len:
                    best_mp_len = len(mp)
                    best_fs = fs_type
    except OSError:
        return None, False

    return best_fs, bool(best_fs in SHARED_FS_TYPES)


def cleanup_stale_ha_probes(storage_path: str, max_age_seconds: int = 300) -> int:
    """Remove orphaned .ffmpeg_gui_ha_probe_*.tmp canary files older than max_age_seconds."""
    if not storage_path or not os.path.isdir(storage_path):
        return 0
    removed = 0
    cutoff = time.time() - max(1, int(max_age_seconds))
    try:
        with os.scandir(storage_path) as it:
            for entry in it:
                if not entry.name.startswith(HA_PROBE_PREFIX):
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue
                try:
                    st = entry.stat(follow_symlinks=False)
                    if st.st_mtime < cutoff:
                        os.unlink(entry.path)
                        removed += 1
                except OSError:
                    pass
    except OSError:
        pass
    return removed


def handle_inbound_canary_verify(
    db: Session,
    ha_storage_key: str,
    probe_id: str,
    require_write: bool = True,
    retries: int = 3,
    retry_delay: float = 0.2,
) -> Dict[str, Any]:
    """Verify visibility of an initiator's canary probe file inside the local matching HA media storage."""
    clean_key = (ha_storage_key or "").strip().lower()
    clean_probe = re.sub(r"[^a-zA-Z0-9_-]", "", str(probe_id or ""))
    if not clean_key or not clean_probe:
        return {"status": "error", "detail": "Missing ha_storage_key or probe_id"}

    storage = (
        db.query(Storage)
        .filter(
            Storage.type == "media",
            Storage.is_ha_shared == True,
            Storage.ha_storage_key == clean_key,
        )
        .first()
    )
    if not storage:
        return {"status": "key_not_found", "ha_storage_key": clean_key}

    fs_type, is_shared_fs = detect_mount_fs_type(storage.path)
    probe_filename = f"{HA_PROBE_PREFIX}{clean_probe}.tmp"
    probe_abs = os.path.join(os.path.realpath(os.path.abspath(storage.path)), probe_filename)

    found_payload: Optional[Dict[str, Any]] = None
    attempts = max(1, int(retries))
    for idx in range(attempts):
        if os.path.isfile(probe_abs):
            try:
                with open(probe_abs, "r", encoding="utf-8") as fh:
                    found_payload = json.load(fh)
                break
            except Exception:
                found_payload = None
        if idx + 1 < attempts and retry_delay > 0:
            time.sleep(retry_delay)

    if not found_payload or not isinstance(found_payload, dict):
        return {
            "status": "missing",
            "ha_storage_key": clean_key,
            "fs_type": fs_type,
            "is_shared_fs": is_shared_fs,
            "writable": bool(os.access(storage.path, os.W_OK)),
        }

    writable = bool(os.path.isdir(storage.path) and os.access(storage.path, os.W_OK))
    if require_write and writable:
        write_test = os.path.join(
            os.path.realpath(os.path.abspath(storage.path)),
            f"{HA_PROBE_PREFIX}{clean_probe}_w_{secrets.token_hex(4)}.tmp",
        )
        try:
            with open(write_test, "w", encoding="utf-8") as wfh:
                wfh.write("ok")
                wfh.flush()
                os.fsync(wfh.fileno())
        except OSError:
            writable = False
        finally:
            try:
                if os.path.exists(write_test):
                    os.unlink(write_test)
            except OSError:
                pass

    return {
        "status": "ok",
        "ha_storage_key": clean_key,
        "nonce": found_payload.get("nonce"),
        "fs_type": fs_type,
        "is_shared_fs": is_shared_fs,
        "writable": writable,
    }


def _fsync_dir(dir_path: str) -> None:
    try:
        dfd = os.open(dir_path, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass


def run_shared_canary_probe(
    db: Session,
    storage: Storage,
    peer_sender: Callable[[Any, int, Dict[str, Any]], Tuple[bool, Optional[Dict[str, Any]], Optional[str]]],
    origin_node_id: Optional[str] = None,
    require_write: bool = True,
) -> Dict[str, Any]:
    """Write an ephemeral canary probe and fan out verification across all consented HA peers."""
    if not storage or storage.type != "media" or not storage.is_ha_shared or not storage.ha_storage_key:
        raise HTTPException(
            status_code=400,
            detail="Storage must be an active 'media' storage with is_ha_shared=True and ha_storage_key set.",
        )

    fs_type, is_shared_fs = detect_mount_fs_type(storage.path)
    storage.ha_storage_fs_type = fs_type

    ha_peers = (
        db.query(PeerRemoteNode)
        .filter(
            PeerRemoteNode.allow_ha_replication == True,
            or_(PeerRemoteNode.node_role == None, PeerRemoteNode.node_role != "voter_only"),
        )
        .order_by(PeerRemoteNode.id)
        .all()
    )

    if not ha_peers:
        storage.ha_storage_verify_status = "unverified"
        detail_obj = {
            "status": "no_peers",
            "message": "No consenting HA peers (allow_ha_replication=True) configured to verify shared visibility.",
            "fs_type": fs_type,
            "is_shared_fs": is_shared_fs,
            "peers": [],
        }
        storage.ha_storage_verify_detail = json.dumps(detail_obj)
        db.commit()
        return detail_obj

    probe_id = uuid.uuid4().hex[:16]
    nonce = secrets.token_hex(32)
    root_real = os.path.realpath(os.path.abspath(storage.path))
    os.makedirs(root_real, exist_ok=True)
    probe_abs = os.path.join(root_real, f"{HA_PROBE_PREFIX}{probe_id}.tmp")

    probe_body = {
        "probe_id": probe_id,
        "nonce": nonce,
        "origin_node": origin_node_id or "local",
        "ha_storage_key": storage.ha_storage_key,
        "ts": datetime.datetime.utcnow().isoformat() + "Z",
    }

    with open(probe_abs, "w", encoding="utf-8") as fh:
        json.dump(probe_body, fh)
        fh.flush()
        os.fsync(fh.fileno())
    _fsync_dir(root_real)

    rpc_payload = {
        "action": "HA_STORAGE_CANARY_VERIFY",
        "ha_storage_key": storage.ha_storage_key,
        "probe_id": probe_id,
        "require_write": bool(require_write),
    }

    peer_targets = [(p.id, p.name) for p in ha_peers]
    peer_results: List[Dict[str, Any]] = []
    try:
        # Query all peers concurrently while sharing probe lifetime inside finally:
        with ThreadPoolExecutor(max_workers=min(8, len(peer_targets))) as pool:
            futures = [
                (pid, pname, pool.submit(peer_sender, db, pid, dict(rpc_payload)))
                for pid, pname in peer_targets
            ]
            for pid, pname, fut in futures:
                try:
                    ok_send, res, err = fut.result()
                except Exception as exc:
                    ok_send, res, err = False, None, str(exc)

                if not ok_send or not isinstance(res, dict):
                    peer_results.append(
                        {
                            "peer_id": pid,
                            "peer_name": pname,
                            "result": "offline",
                            "error": err or "Peer unreachable",
                        }
                    )
                    continue

                r_status = res.get("status")
                r_nonce = res.get("nonce")
                r_writable = bool(res.get("writable", False))
                r_fs = res.get("fs_type")

                if r_status == "ok" and r_nonce == nonce and (not require_write or r_writable):
                    peer_results.append(
                        {
                            "peer_id": pid,
                            "peer_name": pname,
                            "result": "verified",
                            "fs_type": r_fs,
                            "writable": r_writable,
                        }
                    )
                else:
                    fail_reason = r_status or "mismatch"
                    if r_status == "ok" and r_nonce != nonce:
                        fail_reason = "nonce_mismatch"
                    elif r_status == "ok" and require_write and not r_writable:
                        fail_reason = "not_writable"
                    peer_results.append(
                        {
                            "peer_id": pid,
                            "peer_name": pname,
                            "result": "failed",
                            "reason": fail_reason,
                            "fs_type": r_fs,
                            "writable": r_writable,
                        }
                    )
    finally:
        try:
            if os.path.exists(probe_abs):
                os.unlink(probe_abs)
            _fsync_dir(root_real)
        except OSError:
            pass

    failed_peers = [r for r in peer_results if r["result"] == "failed"]
    offline_peers = [r for r in peer_results if r["result"] == "offline"]
    verified_peers = [r for r in peer_results if r["result"] == "verified"]

    now_utc = datetime.datetime.utcnow()
    if failed_peers:
        overall = "failed"
        storage.ha_storage_verify_status = "failed"
    elif offline_peers and verified_peers:
        overall = "partial_offline"
        storage.ha_storage_verify_status = "partial_offline"
        storage.ha_storage_verified_at = now_utc
    elif offline_peers and not verified_peers:
        overall = "unverified"
        storage.ha_storage_verify_status = "unverified"
    else:
        overall = "verified"
        storage.ha_storage_verify_status = "verified"
        storage.ha_storage_verified_at = now_utc

    report: Dict[str, Any] = {
        "status": overall,
        "code": "STORAGE_NOT_TRULY_SHARED" if failed_peers else None,
        "ha_storage_key": storage.ha_storage_key,
        "fs_type": fs_type,
        "is_shared_fs": is_shared_fs,
        "verified_count": len(verified_peers),
        "failed_count": len(failed_peers),
        "offline_count": len(offline_peers),
        "peers": peer_results,
        "verified_at": storage.ha_storage_verified_at.isoformat() + "Z" if storage.ha_storage_verified_at else None,
    }
    storage.ha_storage_verify_detail = json.dumps(report)
    db.commit()

    audit_action = "HA_STORAGE_VERIFY_OK" if overall in ("verified", "partial_offline") else "HA_STORAGE_VERIFY_FAILED"
    audit_logger.log(
        action=audit_action,
        target_type="storage",
        target_id=str(storage.id),
        target_name=f"{storage.name} ({storage.ha_storage_key})",
        channel="system",
        username="ha-parity",
        details=(
            f"Shared Canary Probe '{storage.ha_storage_key}' -> {overall} "
            f"(verified={len(verified_peers)}, failed={len(failed_peers)}, offline={len(offline_peers)}, fs={fs_type})"
        ),
        structured_diff=report,
    )
    return report


def extract_required_sdks(db: Session, build: SoftwareBuild) -> List[Dict[str, str]]:
    """Extract portable SDK descriptors from a SoftwareBuild without leaking local paths."""
    sdks_in = build.sdk_paths if isinstance(build.sdk_paths, dict) else {}
    target_app = (build.software_type or "ffmpeg").strip() or "ffmpeg"
    installed_rows = db.query(InstalledSdk).filter(InstalledSdk.target_app == target_app).all()

    required: List[Dict[str, str]] = []
    seen_slots = set()
    for slot, raw_val in sdks_in.items():
        if not raw_val or slot == "vaapi":
            continue
        s_val = str(raw_val).strip()
        if not s_val:
            continue
        norm_val = os.path.normpath(s_val)
        matched_row: Optional[InstalledSdk] = None
        for sdk in installed_rows:
            rel = str(sdk.relative_path or "").strip()
            sdk_base = os.path.normpath(os.path.join(sdk.storage.path, rel)) if (sdk.storage and sdk.storage.path and rel) else ""
            if (sdk_base and (norm_val == sdk_base or norm_val.startswith(sdk_base + os.sep))) or (rel and rel in norm_val):
                matched_row = sdk
                break

        sdk_type = matched_row.sdk_type if matched_row else _SDK_TYPE_MAPPING.get(slot, slot)
        desc = {
            "slot": str(slot),
            "sdk_type": str(sdk_type),
            "version": str(matched_row.version) if matched_row else os.path.basename(norm_val),
            "name": str(matched_row.name) if matched_row else str(slot),
        }
        seen_slots.add(slot)
        required.append(desc)

    opts = build.build_options if isinstance(build.build_options, dict) else {}
    for opt_key, sdk_t in (("ndi", "ndi"), ("decklink", "decklink"), ("nvenc", "nvenc")):
        if opts.get(opt_key) and opt_key not in seen_slots and f"{opt_key}_headers" not in seen_slots:
            ver_hint = str(opts.get(f"{opt_key}_version") or "").strip()
            required.append(
                {
                    "slot": "nvenc_headers" if opt_key == "nvenc" else opt_key,
                    "sdk_type": sdk_t,
                    "version": ver_hint,
                    "name": f"{sdk_t} SDK",
                }
            )
    return required


def resolve_local_sdk_paths(
    db: Session,
    required_sdks: List[Dict[str, Any]],
    target_app: str = "ffmpeg",
) -> Tuple[Dict[str, str], List[str]]:
    """Resolve portable SDK descriptors against local InstalledSdk records."""
    resolved: Dict[str, str] = {}
    missing: List[str] = []
    if not required_sdks:
        return resolved, missing

    rows = (
        db.query(InstalledSdk)
        .filter(InstalledSdk.target_app == (target_app or "ffmpeg"), InstalledSdk.status == "ready")
        .all()
    )

    for item in required_sdks:
        if not isinstance(item, dict):
            continue
        slot = str(item.get("slot") or item.get("sdk_type") or "").strip()
        sdk_type = str(item.get("sdk_type") or slot).strip()
        req_ver = str(item.get("version") or "").strip()

        candidates = [r for r in rows if r.sdk_type == sdk_type]
        matched: Optional[InstalledSdk] = None
        if req_ver:
            matched = next((r for r in candidates if str(r.version) == req_ver), None)
        elif candidates:
            matched = candidates[0]

        if not matched or not matched.storage or not matched.storage.path:
            label = f"{sdk_type}" + (f" ({req_ver})" if req_ver else "")
            missing.append(label)
            continue

        abs_sdk_path = os.path.join(matched.storage.path, matched.relative_path)
        resolved[slot] = abs_sdk_path
    return resolved, missing


def compute_local_build_ha_state(
    build: SoftwareBuild,
    target_snapshot: Optional[Dict[str, Any]] = None,
    missing_sdks: Optional[List[str]] = None,
) -> Tuple[str, Optional[str]]:
    """Classify local SoftwareBuild HA state into synced | not_ready | build_drift."""
    if missing_sdks:
        return "not_ready", f"Missing required local SDK(s): {', '.join(missing_sdks)}"
    if (build.source_type or "compiled") == "installed":
        return "not_ready", "System ($PATH) installed binaries cannot participate in HA profiles."
    if build.status != "ready":
        return "not_ready", f"Local build status is '{build.status}'; compile/download required."

    stype = build.software_type or "ffmpeg"
    local_compiled = build.compiled_snapshot or build_recipe_snapshot(
        build.version_tag,
        build.build_options,
        build.sdk_paths,
        stype,
    )
    desired = target_snapshot or build_recipe_snapshot(
        build.version_tag,
        build.build_options,
        build.sdk_paths,
        stype,
    )
    diffs = compute_recipe_diff(local_compiled, desired, stype)
    if diffs:
        changed = ", ".join(str(d.get("field")) for d in diffs)
        return "build_drift", f"Local binary recipe differs on: {changed}"
    return "synced", None


def serialize_ha_build_payload(db: Session, build: SoftwareBuild) -> Dict[str, Any]:
    """Serialize a SoftwareBuild into a portable HA_BUILD_SYNC recipe payload (zero IDs/paths)."""
    stype = build.software_type or "ffmpeg"
    canon_snap = build_recipe_snapshot(
        build.version_tag,
        build.build_options,
        build.sdk_paths,
        stype,
    )
    # Strip local paths from canonical sdk_paths inside portable snapshot; keep logical version/sdk hints
    canon_snap["sdk_paths"] = {
        k: os.path.basename(os.path.normpath(str(v)))
        for k, v in (canon_snap.get("sdk_paths") or {}).items()
        if v
    }
    origin_compiled = copy.deepcopy(build.compiled_snapshot) if isinstance(build.compiled_snapshot, dict) else None
    if origin_compiled and isinstance(origin_compiled.get("sdk_paths"), dict):
        origin_compiled["sdk_paths"] = {
            k: os.path.basename(os.path.normpath(str(v)))
            for k, v in origin_compiled["sdk_paths"].items()
            if v
        }

    return {
        "action": "HA_BUILD_SYNC",
        "ha_build_uuid": build.ha_build_uuid,
        "ha_revision": int(build.ha_revision or 1),
        "name": build.name,
        "software_type": stype,
        "source_type": build.source_type or "compiled",
        "version_tag": build.version_tag,
        "recipe_snapshot": canon_snap,
        "required_sdks": extract_required_sdks(db, build),
        "origin_compiled_snapshot": origin_compiled,
    }


def apply_inbound_ha_build_sync(db: Session, payload: Dict[str, Any], peer_label: str) -> Dict[str, Any]:
    """Apply an incoming portable HA_BUILD_SYNC recipe non-destructively on a peer node."""
    ha_uuid = str(payload.get("ha_build_uuid") or "").strip()
    name = str(payload.get("name") or "").strip()
    stype = str(payload.get("software_type") or "ffmpeg").strip() or "ffmpeg"
    source_type = str(payload.get("source_type") or "compiled").strip()
    incoming_rev = int(payload.get("ha_revision") or 1)
    version_tag = str(payload.get("version_tag") or "").strip()

    if not ha_uuid or not name or not version_tag:
        return {"status": "ERROR", "detail": "Invalid HA_BUILD_SYNC payload (missing ha_build_uuid/name/version_tag)"}
    if source_type == "installed":
        return {"status": "ERROR", "detail": "Unmanaged system ('installed') builds cannot be replicated for HA."}

    recipe_snap = payload.get("recipe_snapshot") if isinstance(payload.get("recipe_snapshot"), dict) else {}
    build_opts = copy.deepcopy(recipe_snap.get("build_options") or {})
    required_sdks = payload.get("required_sdks") if isinstance(payload.get("required_sdks"), list) else []
    origin_compiled = payload.get("origin_compiled_snapshot") if isinstance(payload.get("origin_compiled_snapshot"), dict) else recipe_snap

    resolved_sdks, missing_sdks = resolve_local_sdk_paths(db, required_sdks, target_app=stype)

    existing = db.query(SoftwareBuild).filter(SoftwareBuild.ha_build_uuid == ha_uuid).first()
    if existing and int(existing.ha_revision or 0) >= incoming_rev:
        state, err = compute_local_build_ha_state(existing, target_snapshot=origin_compiled, missing_sdks=missing_sdks)
        existing.ha_sync_state = state
        existing.ha_sync_error = err
        db.commit()
        return {"status": "UNCHANGED", "ha_build_uuid": ha_uuid, "ha_sync_state": state}

    if not existing:
        name_collision = (
            db.query(SoftwareBuild)
            .filter(SoftwareBuild.name == name, SoftwareBuild.software_type == stype)
            .first()
        )
        if name_collision and not bool(name_collision.ha_enabled):
            conflict_msg = (
                f"SYNC_CONFLICT: Local non-HA build '{name}' ({stype}) collides with incoming HA profile '{ha_uuid}'."
            )
            audit_logger.log(
                action="HA_SYNC_CONFLICT",
                target_type="build",
                target_id=ha_uuid,
                target_name=name,
                channel="peer",
                username=peer_label,
                details=conflict_msg,
            )
            return {"status": "SYNC_CONFLICT", "code": "SYNC_CONFLICT", "detail": conflict_msg}

        default_build_storage = (
            db.query(Storage)
            .filter(Storage.type == "build", Storage.is_default == True)
            .first()
            or db.query(Storage).filter(Storage.type == "build").first()
        )
        existing = SoftwareBuild(
            name=name,
            software_type=stype,
            source_type=source_type,
            version_tag=version_tag,
            is_managed=True,
            build_options=build_opts,
            sdk_paths=resolved_sdks or None,
            install_path="",
            status="pending",
            is_default=False,
            storage_id=default_build_storage.id if default_build_storage else None,
            ha_enabled=True,
            ha_build_uuid=ha_uuid,
            ha_revision=incoming_rev,
        )
        db.add(existing)
        db.flush()
        storage_root = (
            os.path.abspath(default_build_storage.path)
            if default_build_storage and getattr(default_build_storage, "path", None)
            else os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ffmpeg_builds")
        )
        existing.install_path = os.path.join(storage_root, str(existing.id), "install")
    else:
        existing.name = name
        existing.source_type = source_type
        existing.version_tag = version_tag
        existing.build_options = build_opts
        flag_modified(existing, "build_options")
        existing.sdk_paths = resolved_sdks or None
        flag_modified(existing, "sdk_paths")
        existing.ha_enabled = True
        existing.ha_revision = incoming_rev

    state, err = compute_local_build_ha_state(existing, target_snapshot=origin_compiled, missing_sdks=missing_sdks)
    existing.ha_sync_state = state
    existing.ha_sync_error = err
    db.commit()

    audit_logger.log(
        action="HA_BUILD_DRIFT" if state == "build_drift" else "HA_BUILD_SYNC",
        target_type="build",
        target_id=str(existing.id),
        target_name=f"{existing.name} ({stype})",
        channel="peer",
        username=peer_label,
        details=f"Synced HA build recipe rev={incoming_rev} -> state={state}" + (f" ({err})" if err else ""),
    )
    return {
        "status": "INSTALLED" if state != "build_drift" else "DRIFT",
        "ha_build_uuid": ha_uuid,
        "ha_revision": incoming_rev,
        "ha_sync_state": state,
        "ha_sync_error": err,
    }


def resolve_service_build_id(
    service_type: Optional[str],
    ffmpeg_build_id: Optional[int],
    config: Optional[Dict[str, Any]],
) -> Optional[int]:
    """Resolve the effective SoftwareBuild ID referenced by a service across engine types."""
    stype = (service_type or "ffmpeg_stream").strip()
    if stype == "desktop":
        return None
    cfg = config if isinstance(config, dict) else {}
    nested_key = {
        "icecast_server": "icecast_config",
        "mediamtx_hub": "mediamtx_config",
        "pipewire_hub": "pipewire_config",
        "kiosk_browser": "kiosk_config",
    }.get(stype)
    nested = cfg.get(nested_key) if nested_key and isinstance(cfg.get(nested_key), dict) else {}

    raw_id = (
        ffmpeg_build_id
        or cfg.get("software_build_id")
        or cfg.get("ffmpeg_build_id")
        or cfg.get("build_id")
        or nested.get("software_build_id")
        or nested.get("ffmpeg_build_id")
        or nested.get("build_id")
    )
    if raw_id is None or str(raw_id).strip() in ("", "default"):
        return None
    try:
        return int(raw_id)
    except (TypeError, ValueError):
        return None


def validate_service_ha_build(
    db: Session,
    service_type: Optional[str],
    ffmpeg_build_id: Optional[int],
    config: Optional[Dict[str, Any]],
) -> Optional[SoftwareBuild]:
    """Enforce strict HA Forge build rule (HA build ready required; desktop exempt)."""
    stype = (service_type or "ffmpeg_stream").strip()
    if stype == "desktop":
        return None

    build_id = resolve_service_build_id(stype, ffmpeg_build_id, config)
    if build_id is None:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "HA_BUILD_REQUIRED",
                "message": "HA services require an explicit HA-enabled Forge build profile (the moving 'default' pointer is forbidden).",
            },
        )

    build = db.query(SoftwareBuild).filter(SoftwareBuild.id == build_id).first()
    if not build:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "HA_BUILD_REQUIRED",
                "message": f"Selected SoftwareBuild #{build_id} does not exist.",
            },
        )

    expected_sw = _SERVICE_BUILD_SOFTWARE_MAP.get(stype)
    actual_sw = (build.software_type or "ffmpeg").strip()
    if stype == "kiosk_browser" and actual_sw in ("chromium", "kiosk_cog", "firefox"):
        expected_sw = actual_sw
    if expected_sw and actual_sw != expected_sw:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "HA_BUILD_TYPE_MISMATCH",
                "message": f"Service type '{stype}' cannot use build '{build.name}' ({actual_sw}).",
            },
        )

    if (build.source_type or "compiled") == "installed" or not bool(build.ha_enabled):
        raise HTTPException(
            status_code=400,
            detail={
                "code": "HA_BUILD_NOT_HA",
                "message": f"Build profile '{build.name}' is not marked as an HA profile (or uses unmanaged system $PATH).",
            },
        )

    if build.status != "ready" or (build.ha_sync_state or "synced") == "not_ready":
        raise HTTPException(
            status_code=400,
            detail={
                "code": "HA_BUILD_NOT_READY",
                "message": f"HA build profile '{build.name}' is not ready on this node (status='{build.status}', sync='{build.ha_sync_state}').",
            },
        )

    return build


def _assert_storage_ha_shared(storage: Optional[Storage], slot_label: str) -> None:
    if not storage or storage.type != "media" or not bool(storage.is_ha_shared) or not (storage.ha_storage_key or "").strip():
        st_name = storage.name if storage else "local path"
        raise HTTPException(
            status_code=400,
            detail={
                "code": "HA_MEDIA_NOT_SHARED",
                "slot": slot_label,
                "message": (
                    f"HA media slot '{slot_label}' references '{st_name}', which is not an HA shared media storage "
                    "(enable is_ha_shared and set ha_storage_key on a 'media' storage)."
                ),
            },
        )


def _find_storage_for_path(db: Session, raw_path: Optional[str]) -> Optional[Storage]:
    path_str = (raw_path or "").strip()
    if not path_str:
        return None
    try:
        abs_real = os.path.realpath(os.path.abspath(path_str))
    except OSError:
        abs_real = os.path.abspath(path_str)
    best_st: Optional[Storage] = None
    best_len = -1
    for st in db.query(Storage).all():
        if not st.path:
            continue
        try:
            st_real = os.path.realpath(os.path.abspath(st.path))
            if os.path.commonpath([st_real, abs_real]) == st_real and len(st_real) > best_len:
                best_st = st
                best_len = len(st_real)
        except Exception:
            continue
    return best_st


def _inspect_media_ref_node(db: Session, node: Any, slot_label: str, require_explicit_when_file: bool = True) -> None:
    if not isinstance(node, dict):
        return
    asset_id = node.get("media_asset_id")
    folder_id = node.get("media_folder_id")
    storage_id = node.get("storage_id")
    raw_path = node.get("path")

    if asset_id is not None and str(asset_id).strip() != "":
        asset = db.query(MediaAsset).filter(MediaAsset.id == int(asset_id)).first()
        storage = db.query(Storage).filter(Storage.id == asset.storage_id).first() if asset else None
        _assert_storage_ha_shared(storage, slot_label)
        return

    if folder_id is not None and str(folder_id).strip() != "":
        folder = db.query(MediaFolder).filter(MediaFolder.id == int(folder_id)).first()
        storage = db.query(Storage).filter(Storage.id == folder.storage_id).first() if folder else None
        _assert_storage_ha_shared(storage, slot_label)
        return

    if storage_id is not None and str(storage_id).strip() != "":
        storage = db.query(Storage).filter(Storage.id == int(storage_id)).first()
        _assert_storage_ha_shared(storage, slot_label)
        return

    if raw_path and str(raw_path).strip():
        matched_st = _find_storage_for_path(db, str(raw_path))
        if matched_st or require_explicit_when_file:
            _assert_storage_ha_shared(matched_st, slot_label)
    elif require_explicit_when_file:
        _assert_storage_ha_shared(None, slot_label)


def validate_service_ha_media(
    db: Session,
    input_config: Optional[Dict[str, Any]],
    fallback_input: Optional[Dict[str, Any]],
    filter_config: Optional[Dict[str, Any]],
    output_config: Optional[Dict[str, Any]],
    config: Optional[Dict[str, Any]] = None,
) -> None:
    """Enforce that all 4 media usage slots in an HA service reside on HA-shared media storages."""
    cfg = config if isinstance(config, dict) else {}
    in_cfg = input_config if isinstance(input_config, dict) else cfg.get("input_config")
    fb_cfg = fallback_input if isinstance(fallback_input, dict) else cfg.get("fallback_input")
    flt_cfg = filter_config if isinstance(filter_config, dict) else cfg.get("filter_config")
    out_cfg = output_config if isinstance(output_config, dict) else cfg.get("output_config")

    # 1. Input slots (input1 / input2 / direct / playlist)
    if isinstance(in_cfg, dict):
        nodes = [in_cfg]
        for sub_k in ("input1", "input2"):
            if isinstance(in_cfg.get(sub_k), dict):
                nodes.append(in_cfg[sub_k])
        for idx, node in enumerate(nodes):
            ntype = str(node.get("type") or "").strip().lower()
            if ntype in ("file", "playlist"):
                _inspect_media_ref_node(db, node, f"input[{idx}]", require_explicit_when_file=(ntype == "file" and not node.get("items")))
                if isinstance(node.get("items"), list):
                    for item_idx, item in enumerate(node["items"]):
                        _inspect_media_ref_node(db, item, f"input[{idx}].items[{item_idx}]", require_explicit_when_file=True)

    # 2. Fallback input
    if isinstance(fb_cfg, dict):
        fb_type = str(fb_cfg.get("type") or "").strip().lower()
        if fb_type in ("file", "playlist"):
            _inspect_media_ref_node(db, fb_cfg, "fallback_input", require_explicit_when_file=(fb_type == "file" and not fb_cfg.get("items")))
            if isinstance(fb_cfg.get("items"), list):
                for item_idx, item in enumerate(fb_cfg["items"]):
                    _inspect_media_ref_node(db, item, f"fallback_input.items[{item_idx}]", require_explicit_when_file=True)

    # 3. Filter overlays[]
    overlays = flt_cfg.get("overlays") if isinstance(flt_cfg, dict) else None
    if isinstance(overlays, list):
        for ov_idx, ov in enumerate(overlays):
            if isinstance(ov, dict) and str(ov.get("type") or "").strip().lower() == "image":
                _inspect_media_ref_node(db, ov, f"filter_config.overlays[{ov_idx}]", require_explicit_when_file=True)

    # 4. Output file / hls (including tee targets)
    out_targets: List[Tuple[str, Dict[str, Any]]] = []
    if isinstance(out_cfg, dict):
        out_targets.append(("output_config", out_cfg))
        if str(out_cfg.get("type") or "").strip().lower() == "tee" and isinstance(out_cfg.get("tee_targets"), list):
            for t_idx, tgt in enumerate(out_cfg["tee_targets"]):
                if isinstance(tgt, dict):
                    out_targets.append((f"output_config.tee_targets[{t_idx}]", tgt))

    for slot_name, target in out_targets:
        out_type = str(target.get("type") or "").strip().lower()
        if out_type == "file":
            _inspect_media_ref_node(db, target, slot_name, require_explicit_when_file=True)
        elif out_type == "hls":
            has_media_ref = any(
                target.get(k) not in (None, "")
                for k in ("media_folder_id", "media_asset_id", "storage_id")
            )
            if has_media_ref:
                _inspect_media_ref_node(db, target, slot_name, require_explicit_when_file=False)
            elif target.get("path"):
                matched_st = _find_storage_for_path(db, str(target.get("path")))
                if matched_st and matched_st.type == "media":
                    _assert_storage_ha_shared(matched_st, slot_name)


def _read_local_smtp_enabled() -> bool:
    """Read SMTP enabled flag from INI config ([notifications] enabled) or notification_manager."""
    cfg_path = os.environ.get("CONFIG_FILE_PATH")
    if cfg_path and os.path.exists(cfg_path):
        try:
            cp = configparser.ConfigParser()
            cp.read(cfg_path)
            if cp.has_section("notifications") and cp.has_option("notifications", "enabled"):
                return cp.getboolean("notifications", "enabled", fallback=False)
        except Exception:
            pass
    try:
        from core.notification_manager import notification_manager
        return bool((getattr(notification_manager, "config", None) or {}).get("enabled", False))
    except Exception:
        try:
            from backend.core.notification_manager import notification_manager
            return bool((getattr(notification_manager, "config", None) or {}).get("enabled", False))
        except Exception:
            return False


def build_local_parity_snapshot(db: Session) -> Dict[str, Any]:
    """Assemble non-sensitive local node HA parity metadata (never leaks SMTP passwords)."""
    try:
        from database.models import HADeletedTombstone, Service
    except ImportError:
        from backend.database.models import HADeletedTombstone, Service

    settings = db.query(SystemSettings).first()
    smtp_enabled = _read_local_smtp_enabled()
    broadcast_std = getattr(settings, "broadcast_standard", "50hz") or "50hz"

    ha_builds = []
    for b in db.query(SoftwareBuild).filter(SoftwareBuild.ha_enabled == True).order_by(SoftwareBuild.id).all():
        ha_builds.append(
            {
                "ha_build_uuid": b.ha_build_uuid,
                "name": b.name,
                "software_type": b.software_type or "ffmpeg",
                "ha_revision": int(b.ha_revision or 0),
                "status": b.status,
                "ha_sync_state": b.ha_sync_state or "synced",
                "ha_sync_error": b.ha_sync_error,
            }
        )

    ha_storages = []
    for s in db.query(Storage).filter(Storage.type == "media", Storage.is_ha_shared == True).order_by(Storage.id).all():
        fs_type, is_shared_fs = detect_mount_fs_type(s.path)
        ha_storages.append(
            {
                "ha_storage_key": s.ha_storage_key,
                "name": s.name,
                "fs_type": fs_type or s.ha_storage_fs_type,
                "is_shared_fs": is_shared_fs,
                "verify_status": s.ha_storage_verify_status or "unverified",
            }
        )

    ha_services = []
    for svc in db.query(Service).filter(Service.ha_enabled == True).order_by(Service.id).all():
        try:
            pcm = svc.pending_change_mode
        except Exception:
            pcm = "none"
        ha_services.append(
            {
                "ha_uuid": svc.ha_uuid,
                "service_id": svc.id,
                "name": svc.name,
                "service_type": svc.service_type or "ffmpeg_stream",
                "ha_revision": int(svc.ha_revision or 0),
                "ha_config_hash": svc.ha_config_hash,
                "ha_sync_state": svc.ha_sync_state or "synced",
                "ha_sync_error": svc.ha_sync_error,
                "ha_policy": getattr(svc, "ha_policy", None) or "master_only",
                "ha_trigger_key": svc.ha_trigger_key,
                "ha_desired_running": bool(getattr(svc, "ha_desired_running", True)),
                "status": svc.status,
                "pending_restart": bool(svc.status == "running" and pcm != "none"),
                "pending_change_mode": pcm,
            }
        )

    ha_tombstones = []
    for tomb in db.query(HADeletedTombstone).order_by(HADeletedTombstone.ha_uuid).all():
        ha_tombstones.append(
            {
                "ha_uuid": tomb.ha_uuid,
                "deleted_revision": int(tomb.deleted_revision or 1),
                "deleted_by_node": tomb.deleted_by_node,
            }
        )

    return {
        "ha_node_id": getattr(settings, "ha_node_id", None) if settings else None,
        "ha_weight": int(getattr(settings, "ha_weight", 100) or 100) if settings else 100,
        "smtp_enabled": smtp_enabled,
        "broadcast_standard": broadcast_std,
        "ha_builds": ha_builds,
        "ha_storages": ha_storages,
        "ha_services": ha_services,
        "ha_tombstones": ha_tombstones,
    }


def compute_cluster_parity(db: Session, peer_entries: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Compare local node parity snapshot against all HA peers and emit actionable warnings."""
    local = build_local_parity_snapshot(db)
    warnings: List[Dict[str, Any]] = []

    local_builds_by_uuid = {b["ha_build_uuid"]: b for b in local["ha_builds"] if b.get("ha_build_uuid")}
    local_storages_by_key = {s["ha_storage_key"]: s for s in local["ha_storages"] if s.get("ha_storage_key")}
    local_services_by_uuid = {s["ha_uuid"]: s for s in local.get("ha_services", []) if s.get("ha_uuid")}

    for ls_item in local.get("ha_services", []):
        sync_st = ls_item.get("ha_sync_state") or "synced"
        if sync_st == "sync_conflict":
            warnings.append(
                {
                    "code": "HA_SERVICE_SYNC_CONFLICT",
                    "severity": "error",
                    "target": ls_item.get("ha_uuid"),
                    "message": f"Local HA service '{ls_item.get('name')}' has a split-brain sync conflict.",
                }
            )
        elif sync_st in ("sync_error", "pending_pull"):
            warnings.append(
                {
                    "code": "HA_SERVICE_REVISION_DRIFT",
                    "severity": "warning",
                    "target": ls_item.get("ha_uuid"),
                    "message": f"Local HA service '{ls_item.get('name')}' sync state is '{sync_st}'.",
                }
            )
        if ls_item.get("pending_restart"):
            warnings.append(
                {
                    "code": "HA_SERVICE_PENDING_RESTART",
                    "severity": "warning",
                    "target": ls_item.get("ha_uuid"),
                    "message": f"Local running HA service '{ls_item.get('name')}' has pending changes awaiting restart/reload.",
                }
            )

    for st_item in local["ha_storages"]:
        if st_item.get("verify_status") != "verified":
            warnings.append(
                {
                    "code": "HA_STORAGE_UNVERIFIED",
                    "severity": "error" if st_item.get("verify_status") == "failed" else "warning",
                    "target": st_item.get("ha_storage_key"),
                    "message": f"Shared storage '{st_item.get('ha_storage_key')}' status is '{st_item.get('verify_status')}'.",
                }
            )
    for b_item in local["ha_builds"]:
        sync_st = b_item.get("ha_sync_state")
        if sync_st in ("build_drift", "not_ready", "sync_conflict"):
            warnings.append(
                {
                    "code": "HA_BUILD_DRIFT" if sync_st == "build_drift" else "HA_BUILD_NOT_READY",
                    "severity": "warning" if sync_st == "build_drift" else "error",
                    "target": b_item.get("ha_build_uuid"),
                    "message": f"Local HA build '{b_item.get('name')}' state is '{sync_st}'.",
                }
            )

    for entry in peer_entries:
        snap = entry.get("snapshot")
        peer_name = entry.get("peer_name") or f"Peer #{entry.get('peer_id')}"
        if not isinstance(snap, dict):
            continue

        if bool(snap.get("smtp_enabled", False)) != bool(local["smtp_enabled"]):
            warnings.append(
                {
                    "code": "SMTP_PARITY_WARNING",
                    "severity": "warning",
                    "peer": peer_name,
                    "message": (
                        f"SMTP parity mismatch with '{peer_name}' "
                        f"(local enabled={local['smtp_enabled']}, peer enabled={bool(snap.get('smtp_enabled', False))})."
                    ),
                }
            )

        peer_bstd = snap.get("broadcast_standard") or "50hz"
        if peer_bstd != local["broadcast_standard"]:
            warnings.append(
                {
                    "code": "BROADCAST_STD_MISMATCH_WARNING",
                    "severity": "warning",
                    "peer": peer_name,
                    "message": (
                        f"Broadcast standard mismatch with '{peer_name}' "
                        f"(local={local['broadcast_standard']}, peer={peer_bstd})."
                    ),
                }
            )

        peer_builds = {b.get("ha_build_uuid"): b for b in (snap.get("ha_builds") or []) if b.get("ha_build_uuid")}
        for buuid, lb in local_builds_by_uuid.items():
            pb = peer_builds.get(buuid)
            if not pb:
                warnings.append(
                    {
                        "code": "HA_BUILD_MISSING_ON_PEER",
                        "severity": "warning",
                        "peer": peer_name,
                        "target": buuid,
                        "message": f"HA build '{lb.get('name')}' is missing on peer '{peer_name}'.",
                    }
                )
            elif pb.get("ha_sync_state") == "build_drift":
                warnings.append(
                    {
                        "code": "HA_BUILD_DRIFT",
                        "severity": "warning",
                        "peer": peer_name,
                        "target": buuid,
                        "message": f"Peer '{peer_name}' reports build drift on '{lb.get('name')}'.",
                    }
                )
            elif pb.get("ha_sync_state") == "not_ready" or pb.get("status") != "ready":
                warnings.append(
                    {
                        "code": "HA_BUILD_NOT_READY",
                        "severity": "error",
                        "peer": peer_name,
                        "target": buuid,
                        "message": f"HA build '{lb.get('name')}' is not ready on peer '{peer_name}'.",
                    }
                )

        peer_storages = {s.get("ha_storage_key"): s for s in (snap.get("ha_storages") or []) if s.get("ha_storage_key")}
        for skey in local_storages_by_key:
            ps = peer_storages.get(skey)
            if not ps:
                warnings.append(
                    {
                        "code": "HA_STORAGE_MISSING_ON_PEER",
                        "severity": "error",
                        "peer": peer_name,
                        "target": skey,
                        "message": f"Shared storage key '{skey}' is missing on peer '{peer_name}'.",
                    }
                )

        peer_services = {sv.get("ha_uuid"): sv for sv in (snap.get("ha_services") or []) if sv.get("ha_uuid")}
        for suuid, ls_item in local_services_by_uuid.items():
            ps = peer_services.get(suuid)
            if not ps:
                warnings.append(
                    {
                        "code": "HA_SERVICE_MISSING_ON_PEER",
                        "severity": "warning",
                        "peer": peer_name,
                        "target": suuid,
                        "message": f"HA service '{ls_item.get('name')}' is missing on peer '{peer_name}'.",
                    }
                )
            else:
                if ps.get("ha_sync_state") == "sync_conflict":
                    warnings.append(
                        {
                            "code": "HA_SERVICE_SYNC_CONFLICT",
                            "severity": "error",
                            "peer": peer_name,
                            "target": suuid,
                            "message": f"Peer '{peer_name}' reports split-brain sync conflict on HA service '{ls_item.get('name')}'.",
                        }
                    )
                if int(ps.get("ha_revision") or 0) != int(ls_item.get("ha_revision") or 0) or (
                    ps.get("ha_config_hash") and ls_item.get("ha_config_hash") and ps.get("ha_config_hash") != ls_item.get("ha_config_hash")
                ):
                    warnings.append(
                        {
                            "code": "HA_SERVICE_REVISION_DRIFT",
                            "severity": "warning",
                            "peer": peer_name,
                            "target": suuid,
                            "message": (
                                f"HA service '{ls_item.get('name')}' revision/hash differs on '{peer_name}' "
                                f"(local=v{ls_item.get('ha_revision')}, peer=v{ps.get('ha_revision')})."
                            ),
                        }
                    )
                if ps.get("pending_restart"):
                    warnings.append(
                        {
                            "code": "HA_SERVICE_PENDING_RESTART",
                            "severity": "warning",
                            "peer": peer_name,
                            "target": suuid,
                            "message": f"HA service '{ls_item.get('name')}' on peer '{peer_name}' has pending changes awaiting restart.",
                        }
                    )

    return {
        "local": local,
        "peers": peer_entries,
        "warnings": warnings,
        "parity_ok": len(warnings) == 0,
    }
