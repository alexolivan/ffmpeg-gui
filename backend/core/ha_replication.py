"""HA-2B Service Replication, Distributed Edit Locks, Portable Bindings & Preflight Engine."""

from __future__ import annotations

import copy
import datetime
import hashlib
import json
import os
import re
import uuid
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

try:
    from core.audit_logger import audit_logger
    from core.dependency_manager import dependency_manager
    from core.ha_manager import normalize_ip_str
    from core.notification_manager import notification_manager
    from core.ha_parity import (
        _find_storage_for_path,
        resolve_service_build_id,
        validate_service_ha_build,
        validate_service_ha_media,
    )
    from database.models import (
        HADeletedTombstone,
        HAEditLock,
        HATrigger,
        MediaAsset,
        MediaFolder,
        PeerRemoteNode,
        Service,
        ServiceDependency,
        SoftwareBuild,
        Storage,
        SystemSettings,
    )
except ImportError:
    from backend.core.audit_logger import audit_logger
    from backend.core.dependency_manager import dependency_manager
    from backend.core.ha_manager import normalize_ip_str
    from backend.core.notification_manager import notification_manager
    from backend.core.ha_parity import (
        _find_storage_for_path,
        resolve_service_build_id,
        validate_service_ha_build,
        validate_service_ha_media,
    )
    from backend.database.models import (
        HADeletedTombstone,
        HAEditLock,
        HATrigger,
        MediaAsset,
        MediaFolder,
        PeerRemoteNode,
        Service,
        ServiceDependency,
        SoftwareBuild,
        Storage,
        SystemSettings,
    )

LOCK_TTL_SECONDS = 300
LOCK_HEARTBEAT_SECONDS = 60

_PROVIDER_ID_KEYS = (
    "provider_service_id",
    "target_desktop_service_id",
    "desktop_service_id",
    "pipewire_service_id",
    "backup_service_id",
)
_ALSA_NUMERIC_RE = re.compile(r"^(?:plughw|hw):[0-9]+(?:,[0-9]+)?$", re.IGNORECASE)
_HW_CODEC_HINTS = ("nvenc", "qsv", "vaapi", "cuvid")
_MEDIA_REF_KEYS = (
    "media_asset_id",
    "media_folder_id",
    "storage_id",
    "path",
)
_MEDIA_TRANSIENT_KEYS = (
    "ha_storage_key",
    "ha_relative_path",
    "ha_folder_dir",
)
_BUILD_NUMERIC_KEYS = (
    "ffmpeg_build_id",
    "software_build_id",
    "build_id",
)
_RUNTIME_CFG_KEYS = (
    "manual_fallback_active",
    "notification_mute_mode",
    "notification_mute_until",
    "last_error",
)


def _uuid_provider_key(raw_key: str) -> str:
    return f"ha_{raw_key}_uuid"


def get_local_ha_node_info(db: Session) -> Tuple[str, str]:
    """Return local (ha_node_id, node_name), initializing ha_node_id if unset."""
    settings = db.query(SystemSettings).first()
    if not settings:
        return str(uuid.uuid4()), "local-node"
    node_id = (settings.ha_node_id or "").strip()
    if not node_id:
        node_id = str(uuid.uuid4())
        settings.ha_node_id = node_id
        db.flush()
    node_name = (settings.node_name or node_id).strip()
    return node_id, node_name


def get_local_ha_weight(db: Session) -> int:
    """Return local numeric HA election priority weight clamped to [1, 10000]."""
    settings = db.query(SystemSettings).first()
    raw_weight = getattr(settings, "ha_weight", 100) if settings else 100
    try:
        weight = int(raw_weight if raw_weight is not None else 100)
    except (TypeError, ValueError):
        weight = 100
    return max(1, min(10000, weight))


def cleanup_expired_locks(db: Session, ha_uuid: Optional[str] = None) -> int:
    """Remove expired HAEditLock rows globally or for a specific ha_uuid."""
    now = datetime.datetime.utcnow()
    query = db.query(HAEditLock).filter(HAEditLock.expires_at < now)
    if ha_uuid:
        query = query.filter(HAEditLock.ha_uuid == ha_uuid)
    deleted = query.delete(synchronize_session=False)
    if deleted:
        db.flush()
    return int(deleted or 0)


def ensure_ha_tombstone(
    db: Session,
    ha_uuid: str,
    deleted_revision: int,
    deleted_by_node: Optional[str],
) -> HADeletedTombstone:
    """Idempotently record or advance a deletion tombstone for an HA service UUID."""
    tomb = db.query(HADeletedTombstone).filter(HADeletedTombstone.ha_uuid == ha_uuid).first()
    rev = max(1, int(deleted_revision or 1))
    now = datetime.datetime.utcnow()
    if tomb:
        if int(tomb.deleted_revision or 0) < rev:
            tomb.deleted_revision = rev
            tomb.deleted_by_node = deleted_by_node
            tomb.deleted_at = now
            db.flush()
        return tomb

    tomb = HADeletedTombstone(
        ha_uuid=ha_uuid,
        deleted_revision=rev,
        deleted_by_node=deleted_by_node,
        deleted_at=now,
    )
    db.add(tomb)
    db.flush()
    return tomb


def _parse_url_listen_port(url_value: Any) -> Optional[Tuple[int, str, str]]:
    text = str(url_value or "").strip()
    if not text:
        return None
    low = text.lower()
    if low.startswith("srt://"):
        if "mode=listener" not in low:
            return None
        proto = "udp"
    elif low.startswith(("rtmp://", "rtsp://", "udp://", "tcp://")):
        if "listen=1" not in low and "mode=listener" not in low and not low.startswith("udp://"):
            return None
        proto = "udp" if low.startswith(("srt://", "udp://")) else "tcp"
    else:
        return None
    m = re.match(r"^[a-z0-9+.-]+://([^/:?#]+):([0-9]+)", text, re.IGNORECASE)
    if not m:
        return None
    host = normalize_ip_str(m.group(1)) or m.group(1)
    try:
        return int(m.group(2)), proto, host
    except ValueError:
        return None


def extract_service_listening_ports(
    service_type: Optional[str],
    config: Optional[Dict[str, Any]],
) -> List[Tuple[int, str, str]]:
    """Extract normalized (port, proto, bind_address) listeners for any Service type."""
    stype = (service_type or "ffmpeg_stream").strip()
    cfg = config if isinstance(config, dict) else {}
    ports: List[Tuple[int, str, str]] = []

    if stype == "icecast_server":
        ic = cfg.get("icecast_config") if isinstance(cfg.get("icecast_config"), dict) else {}
        sockets = ic.get("listen_sockets") if isinstance(ic.get("listen_sockets"), list) else []
        if sockets:
            for sock in sockets:
                if not isinstance(sock, dict):
                    continue
                try:
                    p = int(sock.get("port") or 0)
                except (TypeError, ValueError):
                    p = 0
                if p > 0:
                    bind = normalize_ip_str(sock.get("bind_address")) or "0.0.0.0"
                    ports.append((p, "tcp", bind))
        elif ic.get("port"):
            try:
                p = int(ic["port"])
            except (TypeError, ValueError):
                p = 0
            if p > 0:
                bind = normalize_ip_str(ic.get("bind_address")) or "0.0.0.0"
                ports.append((p, "tcp", bind))

    elif stype == "mediamtx_hub":
        mtx = cfg.get("mediamtx_config") if isinstance(cfg.get("mediamtx_config"), dict) else {}
        bind = normalize_ip_str(mtx.get("bind_address")) or "0.0.0.0"
        proto_specs = (
            ("rtsp_enabled", "rtsp_port", "tcp"),
            ("rtmp_enabled", "rtmp_port", "tcp"),
            ("hls_enabled", "hls_port", "tcp"),
            ("webrtc_enabled", "webrtc_port", "tcp"),
            ("srt_enabled", "srt_port", "udp"),
            ("api_enabled", "api_port", "tcp"),
        )
        for en_k, port_k, proto in proto_specs:
            if mtx.get(en_k) and mtx.get(port_k):
                try:
                    p = int(mtx[port_k])
                except (TypeError, ValueError):
                    p = 0
                if p > 0:
                    ports.append((p, proto, bind))

    elif stype == "pipewire_hub":
        pw = cfg.get("pipewire_config") if isinstance(cfg.get("pipewire_config"), dict) else {}
        if pw.get("network_sink_enabled") and pw.get("network_sink_port"):
            try:
                p = int(pw["network_sink_port"])
            except (TypeError, ValueError):
                p = 0
            if p > 0:
                bind = normalize_ip_str(pw.get("network_sink_bind")) or "0.0.0.0"
                ports.append((p, "tcp", bind))

    elif stype == "desktop":
        dt = cfg.get("desktop_config") if isinstance(cfg.get("desktop_config"), dict) else {}
        for k in ("vnc_port", "novnc_port", "ws_port"):
            if dt.get(k):
                try:
                    p = int(dt[k])
                except (TypeError, ValueError):
                    p = 0
                if p > 0:
                    ports.append((p, "tcp", normalize_ip_str(dt.get("bind_address")) or "127.0.0.1"))

    else:
        for slot_key in ("input_config", "fallback_input", "output_config"):
            node = cfg.get(slot_key)
            if not isinstance(node, dict):
                continue
            for cand in (node, *(node.get("tee_targets") or [] if isinstance(node.get("tee_targets"), list) else [])):
                if not isinstance(cand, dict):
                    continue
                for url_k in ("url", "path", "target"):
                    parsed = _parse_url_listen_port(cand.get(url_k))
                    if parsed:
                        ports.append(parsed)

    # Deduplicate preserving order
    return list(dict.fromkeys(ports))


def _binds_overlap(bind_a: str, bind_b: str) -> bool:
    a = (bind_a or "0.0.0.0").strip()
    b = (bind_b or "0.0.0.0").strip()
    if a in ("0.0.0.0", "::", "") or b in ("0.0.0.0", "::", ""):
        return True
    return a == b


def detect_local_port_collisions(
    db: Session,
    service_type: Optional[str],
    config: Optional[Dict[str, Any]],
    exclude_ha_uuid: Optional[str] = None,
    exclude_service_id: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Detect listening port collisions against non-HA or distinct HA services on this node."""
    incoming_ports = extract_service_listening_ports(service_type, config)
    if not incoming_ports:
        return []

    collisions: List[Dict[str, Any]] = []
    for existing in db.query(Service).all():
        if exclude_service_id is not None and existing.id == exclude_service_id:
            continue
        if exclude_ha_uuid and existing.ha_uuid == exclude_ha_uuid:
            continue
        existing_ports = extract_service_listening_ports(existing.service_type, existing.config)
        for p_in, proto_in, bind_in in incoming_ports:
            for p_ex, proto_ex, bind_ex in existing_ports:
                if p_in == p_ex and proto_in == proto_ex and _binds_overlap(bind_in, bind_ex):
                    collisions.append(
                        {
                            "code": "PORT_COLLISION",
                            "severity": "error",
                            "port": p_in,
                            "proto": proto_in,
                            "bind_address": bind_in,
                            "conflicting_service_id": existing.id,
                            "conflicting_service_name": existing.name,
                            "conflicting_is_ha": bool(existing.ha_enabled),
                            "message": (
                                f"Port {p_in}/{proto_in} ({bind_in}) collides with existing service "
                                f"'{existing.name}' (#{existing.id}, bind={bind_ex})."
                            ),
                        }
                    )
    return collisions


def _scan_hw_warnings(config: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Return non-blocking hardware and ALSA numeric index warnings for local verification."""
    cfg = config if isinstance(config, dict) else {}
    warnings: List[Dict[str, Any]] = []

    slots: List[Tuple[str, Dict[str, Any]]] = []
    in_cfg = cfg.get("input_config")
    if isinstance(in_cfg, dict):
        slots.append(("input_config", in_cfg))
        for k in ("input1", "input2"):
            if isinstance(in_cfg.get(k), dict):
                slots.append((f"input_config.{k}", in_cfg[k]))
    fb_cfg = cfg.get("fallback_input")
    if isinstance(fb_cfg, dict):
        slots.append(("fallback_input", fb_cfg))

    for slot_name, node in slots:
        ntype = str(node.get("type") or "").strip().lower()
        device = str(node.get("device") or node.get("path") or "").strip()
        if ntype == "alsa" and device and _ALSA_NUMERIC_RE.match(device):
            warnings.append(
                {
                    "code": "ALSA_NUMERIC_INDEX_WARNING",
                    "severity": "warning",
                    "slot": slot_name,
                    "message": (
                        f"Slot '{slot_name}' uses numeric ALSA index '{device}', which may shift across peers; "
                        "prefer persistent 'hw:CARD=...' naming."
                    ),
                }
            )
        elif ntype == "v4l2" and device and device.startswith("/dev/") and not os.path.exists(device):
            warnings.append(
                {
                    "code": "HW_MISMATCH_WARNING",
                    "severity": "warning",
                    "slot": slot_name,
                    "message": f"V4L2 device '{device}' for '{slot_name}' is not present on this node.",
                }
            )
        elif ntype == "decklink":
            warnings.append(
                {
                    "code": "HW_MISMATCH_WARNING",
                    "severity": "warning",
                    "slot": slot_name,
                    "message": f"Service uses DeckLink input '{device or 'unnamed'}' on '{slot_name}'; ensure identical capture hardware on this node.",
                }
            )

    codec_cfg = cfg.get("codec_config")
    if isinstance(codec_cfg, dict):
        codec_blob = json.dumps(codec_cfg).lower()
        for hint in _HW_CODEC_HINTS:
            if hint in codec_blob:
                warnings.append(
                    {
                        "code": "HW_MISMATCH_WARNING",
                        "severity": "warning",
                        "slot": "codec_config",
                        "message": f"Service uses hardware acceleration hint '{hint}'; verify matching GPU/driver support on peers.",
                    }
                )
                break

    return warnings


def _rewrite_media_node_to_portable(db: Session, node: Dict[str, Any], slot_label: str) -> None:
    asset_id = node.get("media_asset_id")
    folder_id = node.get("media_folder_id")
    storage_id = node.get("storage_id")
    raw_path = node.get("path")

    resolved_storage: Optional[Storage] = None
    resolved_rel_path: Optional[str] = None
    resolved_folder_dir: Optional[str] = None

    if asset_id not in (None, ""):
        asset = db.query(MediaAsset).filter(MediaAsset.id == int(asset_id)).first()
        if asset:
            resolved_storage = db.query(Storage).filter(Storage.id == asset.storage_id).first()
            resolved_rel_path = asset.relative_path
            if asset.folder_id:
                folder = db.query(MediaFolder).filter(MediaFolder.id == asset.folder_id).first()
                if folder:
                    resolved_folder_dir = folder.relative_dir
    elif folder_id not in (None, ""):
        folder = db.query(MediaFolder).filter(MediaFolder.id == int(folder_id)).first()
        if folder:
            resolved_storage = db.query(Storage).filter(Storage.id == folder.storage_id).first()
            resolved_folder_dir = folder.relative_dir
    elif storage_id not in (None, ""):
        resolved_storage = db.query(Storage).filter(Storage.id == int(storage_id)).first()
        if resolved_storage and raw_path:
            try:
                resolved_rel_path = os.path.relpath(
                    os.path.realpath(os.path.abspath(str(raw_path))),
                    os.path.realpath(os.path.abspath(resolved_storage.path)),
                )
            except Exception:
                resolved_rel_path = None
    elif raw_path:
        resolved_storage = _find_storage_for_path(db, str(raw_path))
        if resolved_storage:
            try:
                resolved_rel_path = os.path.relpath(
                    os.path.realpath(os.path.abspath(str(raw_path))),
                    os.path.realpath(os.path.abspath(resolved_storage.path)),
                )
            except Exception:
                resolved_rel_path = None

    if not resolved_storage or not bool(resolved_storage.is_ha_shared) or not (resolved_storage.ha_storage_key or "").strip():
        raise HTTPException(
            status_code=400,
            detail={
                "code": "HA_MEDIA_NOT_SHARED",
                "slot": slot_label,
                "message": f"Slot '{slot_label}' must reside on an HA shared media storage before replication.",
            },
        )

    for k in ("media_asset_id", "media_folder_id", "storage_id", "path"):
        node.pop(k, None)
    node["ha_storage_key"] = resolved_storage.ha_storage_key
    if resolved_rel_path is not None and resolved_rel_path != ".":
        node["ha_relative_path"] = resolved_rel_path
    if resolved_folder_dir is not None:
        node["ha_folder_dir"] = resolved_folder_dir


def _rewrite_providers_to_portable(db: Session, obj: Any, strict: bool = True) -> None:
    if isinstance(obj, list):
        for item in obj:
            _rewrite_providers_to_portable(db, item, strict=strict)
        return
    if not isinstance(obj, dict):
        return

    for k in list(obj.keys()):
        if k in _PROVIDER_ID_KEYS:
            val = obj.pop(k)
            if val in (None, ""):
                continue
            try:
                pid = int(val)
            except (TypeError, ValueError):
                continue
            prov = db.query(Service).filter(Service.id == pid).first()
            if not prov or not bool(prov.ha_enabled) or not (prov.ha_uuid or "").strip():
                if strict:
                    raise HTTPException(
                        status_code=400,
                        detail={
                            "code": "HA_PROVIDER_NOT_HA",
                            "field": k,
                            "provider_id": pid,
                            "message": (
                                f"Dependency '{prov.name if prov else f'#{pid}'}' referenced by '{k}' "
                                "must also be HA-enabled before replicating this consumer service."
                            ),
                        },
                    )
                continue
            obj[_uuid_provider_key(k)] = prov.ha_uuid
        elif k in _BUILD_NUMERIC_KEYS:
            obj.pop(k, None)
        else:
            _rewrite_providers_to_portable(db, obj[k], strict=strict)


def _walk_media_slots_to_portable(db: Session, cfg: Dict[str, Any]) -> None:
    # 1. Input slots
    in_cfg = cfg.get("input_config")
    if isinstance(in_cfg, dict):
        candidates = [("input_config", in_cfg)]
        for sub_k in ("input1", "input2"):
            if isinstance(in_cfg.get(sub_k), dict):
                candidates.append((f"input_config.{sub_k}", in_cfg[sub_k]))
        for label, node in candidates:
            ntype = str(node.get("type") or "").strip().lower()
            if ntype in ("file", "playlist"):
                if any(node.get(k) not in (None, "") for k in _MEDIA_REF_KEYS):
                    _rewrite_media_node_to_portable(db, node, label)
                if isinstance(node.get("items"), list):
                    for idx, item in enumerate(node["items"]):
                        if isinstance(item, dict) and any(item.get(k) not in (None, "") for k in _MEDIA_REF_KEYS):
                            _rewrite_media_node_to_portable(db, item, f"{label}.items[{idx}]")

    # 2. Fallback input
    fb_cfg = cfg.get("fallback_input")
    if isinstance(fb_cfg, dict):
        fb_type = str(fb_cfg.get("type") or "").strip().lower()
        if fb_type in ("file", "playlist"):
            if any(fb_cfg.get(k) not in (None, "") for k in _MEDIA_REF_KEYS):
                _rewrite_media_node_to_portable(db, fb_cfg, "fallback_input")
            if isinstance(fb_cfg.get("items"), list):
                for idx, item in enumerate(fb_cfg["items"]):
                    if isinstance(item, dict) and any(item.get(k) not in (None, "") for k in _MEDIA_REF_KEYS):
                        _rewrite_media_node_to_portable(db, item, f"fallback_input.items[{idx}]")

    # 3. Filter overlays
    flt_cfg = cfg.get("filter_config")
    overlays = flt_cfg.get("overlays") if isinstance(flt_cfg, dict) else None
    if isinstance(overlays, list):
        for idx, ov in enumerate(overlays):
            if isinstance(ov, dict) and str(ov.get("type") or "").strip().lower() == "image":
                if any(ov.get(k) not in (None, "") for k in _MEDIA_REF_KEYS):
                    _rewrite_media_node_to_portable(db, ov, f"filter_config.overlays[{idx}]")

    # 4. Output file / hls (including tee targets)
    out_cfg = cfg.get("output_config")
    if isinstance(out_cfg, dict):
        out_targets = [("output_config", out_cfg)]
        if str(out_cfg.get("type") or "").strip().lower() == "tee" and isinstance(out_cfg.get("tee_targets"), list):
            for idx, tgt in enumerate(out_cfg["tee_targets"]):
                if isinstance(tgt, dict):
                    out_targets.append((f"output_config.tee_targets[{idx}]", tgt))
        for label, tgt in out_targets:
            out_type = str(tgt.get("type") or "").strip().lower()
            if out_type == "file" and any(tgt.get(k) not in (None, "") for k in _MEDIA_REF_KEYS):
                _rewrite_media_node_to_portable(db, tgt, label)
            elif out_type == "hls":
                has_media_ref = any(tgt.get(k) not in (None, "") for k in ("media_folder_id", "media_asset_id", "storage_id"))
                matched_st = _find_storage_for_path(db, str(tgt.get("path"))) if tgt.get("path") else None
                if has_media_ref or (matched_st and matched_st.type == "media"):
                    _rewrite_media_node_to_portable(db, tgt, label)


def serialize_ha_service_payload(db: Session, svc: Service, strict: bool = True) -> Dict[str, Any]:
    """Serialize an HA Service into a portable node-agnostic JSON payload ready for cluster sync."""
    stype = (svc.service_type or "ffmpeg_stream").strip()
    raw_cfg = copy.deepcopy(svc.config if isinstance(svc.config, dict) else {})

    build_id = resolve_service_build_id(stype, None, raw_cfg)
    ha_build_uuid: Optional[str] = None
    ha_build_name: Optional[str] = None
    ha_build_revision: Optional[int] = None
    if stype != "desktop" and build_id is not None:
        if strict:
            build = validate_service_ha_build(db, stype, None, raw_cfg)
        else:
            build = db.query(SoftwareBuild).filter(SoftwareBuild.id == build_id).first()
        if build:
            ha_build_uuid = build.ha_build_uuid
            ha_build_name = build.name
            ha_build_revision = int(build.ha_revision or 0)
    elif stype != "desktop" and strict:
        validate_service_ha_build(db, stype, None, raw_cfg)

    if strict:
        validate_service_ha_media(db, None, None, None, None, config=raw_cfg)

    _walk_media_slots_to_portable(db, raw_cfg)

    log_st_id = raw_cfg.pop("log_storage_id", None)
    if log_st_id not in (None, ""):
        try:
            log_st = db.query(Storage).filter(Storage.id == int(log_st_id)).first()
            if log_st and log_st.is_ha_shared and log_st.ha_storage_key:
                raw_cfg["ha_log_storage_key"] = log_st.ha_storage_key
        except (TypeError, ValueError):
            pass

    manual_fb = bool(raw_cfg.get("manual_fallback_active", False))
    mute_mode = str(raw_cfg.get("notification_mute_mode") or "none").strip().lower()
    if mute_mode not in ("none", "indefinite", "until"):
        mute_mode = "none"
    mute_until = raw_cfg.get("notification_mute_until") if mute_mode == "until" else None
    for rk in _RUNTIME_CFG_KEYS:
        raw_cfg.pop(rk, None)

    # HA-managed services always enforce auto_start=False & allow_peer_lease=False
    raw_cfg.pop("auto_start", None)
    raw_cfg.pop("allow_peer_lease", None)

    _rewrite_providers_to_portable(db, raw_cfg, strict=strict)

    local_node_id, _ = get_local_ha_node_info(db)
    settings = db.query(SystemSettings).first()
    source_bstd = (getattr(settings, "broadcast_standard", None) or "50hz") if settings else "50hz"
    payload: Dict[str, Any] = {
        "ha_uuid": svc.ha_uuid,
        "ha_revision": int(svc.ha_revision or 1),
        "ha_origin_node": svc.ha_origin_node or local_node_id,
        "name": svc.name,
        "alias": getattr(svc, "alias", None),
        "service_type": stype,
        "ha_policy": getattr(svc, "ha_policy", None) or "master_only",
        "ha_trigger_key": svc.ha_trigger_key,
        "ha_critical_for_health": bool(getattr(svc, "ha_critical_for_health", False)),
        "source_broadcast_standard": source_bstd,
        "ha_build_uuid": ha_build_uuid,
        "ha_build_name": ha_build_name,
        "ha_build_revision": ha_build_revision,
        "config": raw_cfg,
        "runtime": {
            "ha_desired_running": bool(getattr(svc, "ha_desired_running", True)),
            "notification_mute_mode": mute_mode,
            "notification_mute_until": mute_until,
            "manual_fallback_active": manual_fb,
        },
    }
    payload["ha_config_hash"] = compute_ha_service_config_hash(payload)
    return payload


def compute_ha_service_config_hash(payload: Dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 digest over portable service configuration fields."""
    canonical_subset = {
        "name": payload.get("name"),
        "alias": payload.get("alias"),
        "service_type": payload.get("service_type") or "ffmpeg_stream",
        "ha_policy": payload.get("ha_policy") or "master_only",
        "ha_trigger_key": payload.get("ha_trigger_key"),
        "ha_critical_for_health": bool(payload.get("ha_critical_for_health", False)),
        "ha_build_uuid": payload.get("ha_build_uuid"),
        "config": payload.get("config") or {},
    }
    raw = json.dumps(canonical_subset, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _resolve_media_node_locally(
    db: Session,
    node: Dict[str, Any],
    slot_label: str,
    blockers: List[Dict[str, Any]],
) -> None:
    skey = (node.get("ha_storage_key") or "").strip()
    if not skey:
        return
    rel_path = node.get("ha_relative_path")
    folder_dir = node.get("ha_folder_dir")
    for k in _MEDIA_TRANSIENT_KEYS:
        node.pop(k, None)

    st = (
        db.query(Storage)
        .filter(
            Storage.type == "media",
            Storage.is_ha_shared == True,
            Storage.ha_storage_key == skey,
        )
        .first()
    )
    if not st:
        blockers.append(
            {
                "code": "HA_STORAGE_MISSING",
                "severity": "error",
                "slot": slot_label,
                "target": skey,
                "message": f"Shared media storage key '{skey}' required by '{slot_label}' does not exist on this node.",
            }
        )
        return

    node["storage_id"] = st.id
    if folder_dir is not None:
        folder = (
            db.query(MediaFolder)
            .filter(MediaFolder.storage_id == st.id, MediaFolder.relative_dir == str(folder_dir))
            .first()
        )
        if folder:
            node["media_folder_id"] = folder.id

    if rel_path:
        clean_rel = str(rel_path).lstrip("/")
        node["path"] = os.path.join(st.path, clean_rel)
        asset = (
            db.query(MediaAsset)
            .filter(MediaAsset.storage_id == st.id, MediaAsset.relative_path == clean_rel)
            .first()
        )
        if asset:
            node["media_asset_id"] = asset.id
            if asset.folder_id:
                node["media_folder_id"] = asset.folder_id
    elif folder_dir is not None:
        node["path"] = os.path.join(st.path, str(folder_dir)) if folder_dir else st.path


def _resolve_portable_providers_locally(
    db: Session,
    obj: Any,
    blockers: List[Dict[str, Any]],
) -> None:
    if isinstance(obj, list):
        for item in obj:
            _resolve_portable_providers_locally(db, item, blockers)
        return
    if not isinstance(obj, dict):
        return

    for k in list(obj.keys()):
        for raw_key in _PROVIDER_ID_KEYS:
            if k == _uuid_provider_key(raw_key):
                prov_uuid = str(obj.pop(k) or "").strip()
                if not prov_uuid:
                    continue
                prov = (
                    db.query(Service)
                    .filter(Service.ha_uuid == prov_uuid, Service.ha_enabled == True)
                    .first()
                )
                if not prov:
                    blockers.append(
                        {
                            "code": "HA_PROVIDER_MISSING",
                            "severity": "error",
                            "field": raw_key,
                            "target": prov_uuid,
                            "message": f"Upstream HA dependency (UUID {prov_uuid}) is not replicated on this node.",
                        }
                    )
                else:
                    obj[raw_key] = prov.id
                break
        else:
            _resolve_portable_providers_locally(db, obj[k], blockers)


def resolve_portable_ha_service_locally(
    db: Session,
    payload: Dict[str, Any],
    exclude_ha_uuid: Optional[str] = None,
    exclude_service_id: Optional[int] = None,
) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Validate and translate a portable HA payload into local DB IDs/paths.
    Returns (resolved_data_or_None_if_blocked, blockers, warnings).
    """
    blockers: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    ha_uuid = str(payload.get("ha_uuid") or "").strip()
    stype = (payload.get("service_type") or "ffmpeg_stream").strip()
    cfg = copy.deepcopy(payload.get("config") if isinstance(payload.get("config"), dict) else {})

    # 1. Build lookup & readiness
    local_build_id: Optional[int] = None
    if stype != "desktop":
        build_uuid = str(payload.get("ha_build_uuid") or "").strip()
        if not build_uuid:
            blockers.append(
                {
                    "code": "HA_BUILD_MISSING",
                    "severity": "error",
                    "message": "Portable service payload is missing 'ha_build_uuid'.",
                }
            )
        else:
            build = (
                db.query(SoftwareBuild)
                .filter(SoftwareBuild.ha_build_uuid == build_uuid, SoftwareBuild.ha_enabled == True)
                .first()
            )
            if not build:
                blockers.append(
                    {
                        "code": "HA_BUILD_MISSING",
                        "severity": "error",
                        "target": build_uuid,
                        "message": f"Required HA Forge build '{payload.get('ha_build_name') or build_uuid}' is missing on this node.",
                    }
                )
            elif build.status != "ready" or (build.ha_sync_state or "synced") == "not_ready":
                blockers.append(
                    {
                        "code": "HA_BUILD_NOT_READY",
                        "severity": "error",
                        "target": build_uuid,
                        "message": f"Required HA Forge build '{build.name}' is not ready on this node (status='{build.status}').",
                    }
                )
            else:
                local_build_id = build.id
                exp_rev = payload.get("ha_build_revision")
                if build.ha_sync_state == "build_drift" or (exp_rev is not None and int(build.ha_revision or 0) != int(exp_rev)):
                    warnings.append(
                        {
                            "code": "HA_BUILD_DRIFT",
                            "severity": "warning",
                            "target": build_uuid,
                            "message": (
                                f"HA build '{build.name}' revision mismatch on this node "
                                f"(local=v{build.ha_revision}, expected=v{exp_rev})."
                            ),
                        }
                    )

    if local_build_id is not None:
        cfg["ffmpeg_build_id"] = local_build_id

    # 2. Log storage translation (optional)
    log_skey = cfg.pop("ha_log_storage_key", None)
    if log_skey:
        log_st = (
            db.query(Storage)
            .filter(Storage.is_ha_shared == True, Storage.ha_storage_key == str(log_skey))
            .first()
        )
        if log_st:
            cfg["log_storage_id"] = log_st.id
        else:
            warnings.append(
                {
                    "code": "HA_LOG_STORAGE_MISSING",
                    "severity": "warning",
                    "target": str(log_skey),
                    "message": f"Shared log storage '{log_skey}' not present locally; using default node log storage.",
                }
            )

    # 3. Walk 4 media slots
    in_cfg = cfg.get("input_config")
    if isinstance(in_cfg, dict):
        nodes = [("input_config", in_cfg)]
        for sub_k in ("input1", "input2"):
            if isinstance(in_cfg.get(sub_k), dict):
                nodes.append((f"input_config.{sub_k}", in_cfg[sub_k]))
        for label, node in nodes:
            _resolve_media_node_locally(db, node, label, blockers)
            if isinstance(node.get("items"), list):
                for idx, item in enumerate(node["items"]):
                    if isinstance(item, dict):
                        _resolve_media_node_locally(db, item, f"{label}.items[{idx}]", blockers)

    fb_cfg = cfg.get("fallback_input")
    if isinstance(fb_cfg, dict):
        _resolve_media_node_locally(db, fb_cfg, "fallback_input", blockers)
        if isinstance(fb_cfg.get("items"), list):
            for idx, item in enumerate(fb_cfg["items"]):
                if isinstance(item, dict):
                    _resolve_media_node_locally(db, item, f"fallback_input.items[{idx}]", blockers)

    flt_cfg = cfg.get("filter_config")
    overlays = flt_cfg.get("overlays") if isinstance(flt_cfg, dict) else None
    if isinstance(overlays, list):
        for idx, ov in enumerate(overlays):
            if isinstance(ov, dict):
                _resolve_media_node_locally(db, ov, f"filter_config.overlays[{idx}]", blockers)

    out_cfg = cfg.get("output_config")
    if isinstance(out_cfg, dict):
        _resolve_media_node_locally(db, out_cfg, "output_config", blockers)
        if isinstance(out_cfg.get("tee_targets"), list):
            for idx, tgt in enumerate(out_cfg["tee_targets"]):
                if isinstance(tgt, dict):
                    _resolve_media_node_locally(db, tgt, f"output_config.tee_targets[{idx}]", blockers)

    # 4. Resolve upstream HA provider dependencies
    _resolve_portable_providers_locally(db, cfg, blockers)

    # 5. Trigger check (warning only)
    tkey = (payload.get("ha_trigger_key") or "").strip() or None
    if tkey:
        trig = db.query(HATrigger).filter(HATrigger.key == tkey).first()
        if not trig:
            warnings.append(
                {
                    "code": "HA_TRIGGER_MISSING_ON_PEER",
                    "severity": "warning",
                    "target": tkey,
                    "message": f"HA trigger '{tkey}' is not configured on this node yet.",
                }
            )

    # 6. Port collision check
    port_collisions = detect_local_port_collisions(
        db,
        stype,
        cfg,
        exclude_ha_uuid=exclude_ha_uuid or ha_uuid or None,
        exclude_service_id=exclude_service_id,
    )
    blockers.extend(port_collisions)

    # 7. Broadcast standard + HW + ALSA hints (non-blocking)
    settings = db.query(SystemSettings).first()
    local_bstd = (getattr(settings, "broadcast_standard", None) or "50hz") if settings else "50hz"
    incoming_bstd = payload.get("source_broadcast_standard")
    if incoming_bstd and incoming_bstd != local_bstd:
        warnings.append(
            {
                "code": "BROADCAST_STD_MISMATCH_WARNING",
                "severity": "warning",
                "message": f"Source node broadcast_standard '{incoming_bstd}' differs from local node '{local_bstd}'.",
            }
        )
    warnings.extend(_scan_hw_warnings(cfg))

    if blockers:
        return None, blockers, warnings

    return {
        "ffmpeg_build_id": local_build_id,
        "config": cfg,
    }, [], warnings


# ---------------------------------------------------------------------------
# Distributed Edit Lock Evaluation & Inbound Lock Handlers
# ---------------------------------------------------------------------------

def evaluate_lock_consensus(
    ha_peers: List[PeerRemoteNode],
    peer_results: List[Dict[str, Any]],
    allow_degraded: bool = True,
) -> Dict[str, Any]:
    """
    Evaluate cluster lock consensus:
    - 0 HA peers: zero-peer bypass (allowed without degraded mode).
    - Explicit conflict from any peer: always rejected (locked_by_other / stale_revision).
    - 2-node cluster (1 HA peer): allowed in degraded_mode=True if peer is unreachable and allow_degraded=True.
    - >=3 nodes: strict majority quorum ((N // 2) + 1).
    """
    total_nodes = 1 + len(ha_peers)
    if len(ha_peers) == 0:
        return {
            "allowed": True,
            "zero_peer_bypass": True,
            "degraded_mode": False,
            "quorum_required": 1,
            "votes": 1,
            "total_nodes": 1,
            "conflict": None,
            "offline_peers": [],
        }

    quorum_required = (total_nodes // 2) + 1
    votes = 1  # Local node vote
    offline_peers: List[Dict[str, Any]] = []

    for res in peer_results:
        if res.get("granted"):
            votes += 1
        elif res.get("code") in ("HA_EDIT_LOCKED", "HA_STALE_REVISION"):
            return {
                "allowed": False,
                "zero_peer_bypass": False,
                "degraded_mode": False,
                "quorum_required": quorum_required,
                "votes": votes,
                "total_nodes": total_nodes,
                "conflict": res,
                "offline_peers": offline_peers,
            }
        else:
            offline_peers.append(
                {
                    "peer_id": res.get("peer_id"),
                    "peer_name": res.get("peer_name"),
                    "error": res.get("error") or res.get("message") or "unreachable",
                }
            )

    if votes >= quorum_required:
        return {
            "allowed": True,
            "zero_peer_bypass": False,
            "degraded_mode": len(offline_peers) > 0,
            "quorum_required": quorum_required,
            "votes": votes,
            "total_nodes": total_nodes,
            "conflict": None,
            "offline_peers": offline_peers,
        }

    if total_nodes == 2 and allow_degraded and len(offline_peers) == 1:
        return {
            "allowed": True,
            "zero_peer_bypass": False,
            "degraded_mode": True,
            "quorum_required": quorum_required,
            "votes": votes,
            "total_nodes": total_nodes,
            "conflict": None,
            "offline_peers": offline_peers,
        }

    return {
        "allowed": False,
        "zero_peer_bypass": False,
        "degraded_mode": False,
        "quorum_required": quorum_required,
        "votes": votes,
        "total_nodes": total_nodes,
        "conflict": {
            "code": "HA_QUORUM_UNREACHABLE",
            "message": f"Consensus quorum {votes}/{quorum_required} not reached across {total_nodes} cluster nodes.",
        },
        "offline_peers": offline_peers,
    }


def _serialize_lock(lock: HAEditLock) -> Dict[str, Any]:
    now = datetime.datetime.utcnow()
    remaining = max(0, int((lock.expires_at - now).total_seconds())) if lock.expires_at else 0
    return {
        "ha_uuid": lock.ha_uuid,
        "holder_node_id": lock.holder_node_id,
        "holder_node_name": lock.holder_node_name,
        "holder_actor": lock.holder_actor,
        "lock_token": lock.lock_token,
        "base_revision": int(lock.base_revision or 0),
        "degraded_mode": bool(lock.degraded_mode),
        "acquired_at": lock.acquired_at.isoformat() if lock.acquired_at else None,
        "expires_at": lock.expires_at.isoformat() if lock.expires_at else None,
        "remaining_seconds": remaining,
    }


def get_local_active_lock(db: Session, ha_uuid: str) -> Optional[Dict[str, Any]]:
    cleanup_expired_locks(db, ha_uuid)
    lock = db.query(HAEditLock).filter(HAEditLock.ha_uuid == ha_uuid).first()
    return _serialize_lock(lock) if lock else None


def handle_inbound_ha_lock_acquire(db: Session, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Acquire or re-enter a local HAEditLock record in response to an acquire RPC or local request."""
    ha_uuid = str(payload.get("ha_uuid") or "").strip()
    if not ha_uuid:
        return {"granted": False, "code": "INVALID_HA_UUID", "message": "Missing ha_uuid"}

    cleanup_expired_locks(db, ha_uuid)
    holder_node_id = str(payload.get("holder_node_id") or "").strip()
    holder_node_name = str(payload.get("holder_node_name") or holder_node_id).strip()
    holder_actor = str(payload.get("holder_actor") or "operator").strip()
    lock_token = str(payload.get("lock_token") or "").strip()
    base_revision = int(payload.get("base_revision") or 0)
    degraded_mode = bool(payload.get("degraded_mode", False))

    svc = db.query(Service).filter(Service.ha_uuid == ha_uuid).first()
    if svc and int(svc.ha_revision or 0) > base_revision:
        return {
            "granted": False,
            "code": "HA_STALE_REVISION",
            "local_revision": int(svc.ha_revision or 0),
            "base_revision": base_revision,
            "message": f"Target node already holds newer HA revision v{svc.ha_revision} (base=v{base_revision}).",
        }

    now = datetime.datetime.utcnow()
    expires = now + datetime.timedelta(seconds=LOCK_TTL_SECONDS)
    existing = db.query(HAEditLock).filter(HAEditLock.ha_uuid == ha_uuid).first()
    if existing:
        same_token = bool(lock_token and existing.lock_token == lock_token)
        same_owner = (
            existing.holder_node_id == holder_node_id
            and existing.holder_actor == holder_actor
        )
        if not (same_token or same_owner):
            return {
                "granted": False,
                "code": "HA_EDIT_LOCKED",
                "lock": _serialize_lock(existing),
                "message": (
                    f"Service is currently locked for editing by '{existing.holder_actor}' "
                    f"on '{existing.holder_node_name}'."
                ),
            }
        existing.lock_token = lock_token or existing.lock_token
        existing.holder_node_name = holder_node_name
        existing.base_revision = base_revision
        existing.degraded_mode = degraded_mode
        existing.expires_at = expires
        db.commit()
        return {"granted": True, "lock": _serialize_lock(existing)}

    new_lock = HAEditLock(
        ha_uuid=ha_uuid,
        holder_node_id=holder_node_id,
        holder_node_name=holder_node_name,
        holder_actor=holder_actor,
        lock_token=lock_token or str(uuid.uuid4()),
        base_revision=base_revision,
        degraded_mode=degraded_mode,
        acquired_at=now,
        expires_at=expires,
    )
    db.add(new_lock)
    db.commit()
    return {"granted": True, "lock": _serialize_lock(new_lock)}


def handle_inbound_ha_lock_renew(db: Session, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Extend TTL of an existing HAEditLock matching lock_token."""
    ha_uuid = str(payload.get("ha_uuid") or "").strip()
    lock_token = str(payload.get("lock_token") or "").strip()
    cleanup_expired_locks(db, ha_uuid)
    existing = db.query(HAEditLock).filter(HAEditLock.ha_uuid == ha_uuid).first()
    if not existing:
        return {"granted": False, "code": "HA_LOCK_EXPIRED", "message": "Edit lock expired or not held."}
    if existing.lock_token != lock_token:
        return {
            "granted": False,
            "code": "HA_EDIT_LOCKED",
            "lock": _serialize_lock(existing),
            "message": f"Edit lock held by '{existing.holder_actor}' on '{existing.holder_node_name}'.",
        }
    existing.expires_at = datetime.datetime.utcnow() + datetime.timedelta(seconds=LOCK_TTL_SECONDS)
    if "degraded_mode" in payload:
        existing.degraded_mode = bool(payload["degraded_mode"])
    db.commit()
    return {"granted": True, "lock": _serialize_lock(existing)}


def handle_inbound_ha_lock_release(db: Session, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Release local HAEditLock if token matches or force=True."""
    ha_uuid = str(payload.get("ha_uuid") or "").strip()
    lock_token = str(payload.get("lock_token") or "").strip()
    force = bool(payload.get("force", False))
    existing = db.query(HAEditLock).filter(HAEditLock.ha_uuid == ha_uuid).first()
    if not existing:
        return {"released": True, "already_absent": True}
    if not force and lock_token and existing.lock_token != lock_token:
        return {
            "released": False,
            "code": "HA_EDIT_LOCKED",
            "lock": _serialize_lock(existing),
            "message": f"Cannot release lock owned by '{existing.holder_actor}' on '{existing.holder_node_name}'.",
        }
    db.delete(existing)
    db.commit()
    return {"released": True}


# ---------------------------------------------------------------------------
# Inbound Pre-flight, Service Sync, Tombstone Delete, Runtime State Sync
# ---------------------------------------------------------------------------

def handle_inbound_preflight(db: Session, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Run non-mutating pre-flight checks on this node for an incoming portable HA service."""
    ha_uuid = str(payload.get("ha_uuid") or "").strip()
    tomb = db.query(HADeletedTombstone).filter(HADeletedTombstone.ha_uuid == ha_uuid).first() if ha_uuid else None
    incoming_rev = int(payload.get("ha_revision") or 1)
    if tomb and int(tomb.deleted_revision or 0) >= incoming_rev:
        return {
            "ok": False,
            "status": "TOMBSTONE_SUPERSEDED",
            "blockers": [
                {
                    "code": "TOMBSTONE_SUPERSEDED",
                    "severity": "error",
                    "message": f"Service {ha_uuid} was deleted at revision v{tomb.deleted_revision}.",
                }
            ],
            "warnings": [],
        }

    resolved, blockers, warnings = resolve_portable_ha_service_locally(
        db,
        payload,
        exclude_ha_uuid=ha_uuid or None,
    )
    return {
        "ok": len(blockers) == 0,
        "status": "OK" if len(blockers) == 0 else "BLOCKED",
        "blockers": blockers,
        "warnings": warnings,
        "local_build_id": resolved.get("ffmpeg_build_id") if resolved else None,
    }


def _dedupe_service_name(db: Session, desired_name: str, ha_uuid: str) -> str:
    conflict = (
        db.query(Service)
        .filter(Service.name == desired_name, Service.ha_uuid != ha_uuid)
        .first()
    )
    if not conflict:
        return desired_name
    base = f"{desired_name} (HA)"
    candidate = base
    idx = 2
    while db.query(Service).filter(Service.name == candidate, Service.ha_uuid != ha_uuid).first():
        candidate = f"{base} #{idx}"
        idx += 1
    return candidate


def apply_inbound_ha_service_sync(
    db: Session,
    payload: Dict[str, Any],
    source_peer_name: str = "peer",
    source_ip: Optional[str] = None,
) -> Dict[str, Any]:
    """Apply an inbound HA service snapshot with LWW + split-brain conflict detection."""
    ha_uuid = str(payload.get("ha_uuid") or "").strip()
    if not ha_uuid:
        raise HTTPException(status_code=400, detail="Missing ha_uuid in HA_SYNC_PUSH payload")

    incoming_rev = max(1, int(payload.get("ha_revision") or 1))
    incoming_hash = payload.get("ha_config_hash") or compute_ha_service_config_hash(payload)

    tomb = db.query(HADeletedTombstone).filter(HADeletedTombstone.ha_uuid == ha_uuid).first()
    if tomb and int(tomb.deleted_revision or 0) >= incoming_rev:
        return {
            "status": "IGNORED_TOMBSTONE",
            "ha_uuid": ha_uuid,
            "tombstone_revision": int(tomb.deleted_revision or 0),
        }

    svc = db.query(Service).filter(Service.ha_uuid == ha_uuid).first()
    if svc:
        local_rev = int(svc.ha_revision or 0)
        if local_rev > incoming_rev:
            return {
                "status": "IGNORED_STALE",
                "service_id": svc.id,
                "ha_uuid": ha_uuid,
                "local_revision": local_rev,
                "incoming_revision": incoming_rev,
            }
        if local_rev == incoming_rev:
            stored_hash = svc.ha_config_hash or ""
            if stored_hash == incoming_hash and (svc.ha_sync_state or "synced") == "synced":
                return {
                    "status": "ALREADY_SYNCED",
                    "service_id": svc.id,
                    "ha_uuid": ha_uuid,
                    "ha_revision": local_rev,
                }
            fresh_local_hash = stored_hash
            try:
                fresh_local_hash = serialize_ha_service_payload(db, svc, strict=False)["ha_config_hash"]
            except Exception:
                pass
            if fresh_local_hash == incoming_hash:
                svc.ha_config_hash = fresh_local_hash
                svc.ha_sync_state = "synced"
                svc.ha_sync_error = None
                db.commit()
                return {
                    "status": "ALREADY_SYNCED",
                    "service_id": svc.id,
                    "ha_uuid": ha_uuid,
                    "ha_revision": local_rev,
                    "healed_hash": True,
                }
            if stored_hash and fresh_local_hash != incoming_hash:
                err_msg = f"Split-brain conflict at revision v{incoming_rev} with '{source_peer_name}'."
                already_conflicted = (
                    svc.ha_sync_state == "sync_conflict" and svc.ha_sync_error == err_msg
                )
                svc.ha_sync_state = "sync_conflict"
                svc.ha_sync_error = err_msg
                db.commit()
                if not already_conflicted:
                    audit_logger.log(
                        action="HA_SERVICE_SYNC_CONFLICT",
                        target_type="service",
                        target_id=str(svc.id),
                        target_name=svc.name,
                        channel="system",
                        username=source_peer_name,
                        ip_address=source_ip,
                        details=svc.ha_sync_error,
                        structured_diff={
                            "ha_uuid": ha_uuid,
                            "ha_revision": incoming_rev,
                            "local_hash": fresh_local_hash,
                            "incoming_hash": incoming_hash,
                        },
                    )
                return {
                    "status": "SYNC_CONFLICT",
                    "service_id": svc.id,
                    "ha_uuid": ha_uuid,
                    "ha_revision": incoming_rev,
                    "message": svc.ha_sync_error,
                }

    resolved, blockers, warnings = resolve_portable_ha_service_locally(
        db,
        payload,
        exclude_ha_uuid=ha_uuid,
        exclude_service_id=svc.id if svc else None,
    )
    if blockers or not resolved:
        err_msg = blockers[0]["message"] if blockers else "HA preflight failed"
        if svc:
            svc.ha_sync_state = "sync_error"
            svc.ha_sync_error = err_msg
            db.commit()
        return {
            "status": "PREFLIGHT_FAILED",
            "ha_uuid": ha_uuid,
            "blockers": blockers,
            "warnings": warnings,
            "message": err_msg,
        }

    local_cfg = copy.deepcopy(resolved["config"])
    local_cfg["auto_start"] = False
    local_cfg["allow_peer_lease"] = False
    runtime = payload.get("runtime") if isinstance(payload.get("runtime"), dict) else {}
    if "manual_fallback_active" in runtime:
        local_cfg["manual_fallback_active"] = bool(runtime["manual_fallback_active"])
    mute_mode = str(runtime.get("notification_mute_mode") or "none").strip().lower()
    mute_until = runtime.get("notification_mute_until") if mute_mode == "until" else None
    if mute_mode in ("indefinite", "until"):
        local_cfg["notification_mute_mode"] = mute_mode
        if mute_until:
            local_cfg["notification_mute_until"] = mute_until
        else:
            local_cfg.pop("notification_mute_until", None)
    else:
        local_cfg.pop("notification_mute_mode", None)
        local_cfg.pop("notification_mute_until", None)

    desired_running = runtime.get("ha_desired_running", runtime.get("ha_armed"))

    created = svc is None
    safe_name = _dedupe_service_name(db, str(payload.get("name") or f"HA-{ha_uuid[:8]}"), ha_uuid)
    if created:
        svc = Service(
            name=safe_name,
            alias=payload.get("alias"),
            service_type=payload.get("service_type") or "ffmpeg_stream",
            status="stopped",
            config=local_cfg,
            ha_enabled=True,
            ha_policy=payload.get("ha_policy") or "master_only",
            ha_uuid=ha_uuid,
            ha_trigger_key=payload.get("ha_trigger_key"),
            ha_critical_for_health=bool(payload.get("ha_critical_for_health", False)),
            ha_desired_running=bool(True if desired_running is None else desired_running),
            ha_revision=incoming_rev,
            ha_origin_node=payload.get("ha_origin_node"),
            ha_sync_state="synced",
            ha_sync_error=None,
            ha_config_hash=incoming_hash,
        )
        db.add(svc)
        db.flush()
    else:
        svc.name = safe_name
        if "alias" in payload:
            svc.alias = payload.get("alias")
        svc.service_type = payload.get("service_type") or svc.service_type
        svc.config = local_cfg
        try:
            flag_modified(svc, "config")
        except Exception:
            pass
        svc.ha_enabled = True
        svc.ha_policy = payload.get("ha_policy") or svc.ha_policy
        svc.ha_trigger_key = payload.get("ha_trigger_key")
        svc.ha_critical_for_health = bool(payload.get("ha_critical_for_health", False))
        if desired_running is not None:
            svc.ha_desired_running = bool(desired_running)
        svc.ha_revision = incoming_rev
        svc.ha_origin_node = payload.get("ha_origin_node")
        svc.ha_sync_state = "synced"
        svc.ha_sync_error = None
        svc.ha_config_hash = incoming_hash
        db.flush()

    try:
        notification_manager.set_service_mute(
            svc.id,
            mute_mode if mute_mode in ("indefinite", "until") else "none",
            mute_until,
        )
    except Exception:
        pass

    try:
        dependency_manager.sync_auto_dependencies(
            "service",
            svc.id,
            local_cfg.get("input_config"),
            local_cfg.get("output_config"),
            db,
        )
    except Exception:
        pass

    # Clear lock held on previous revision so cluster does not stay stalled
    db.query(HAEditLock).filter(
        HAEditLock.ha_uuid == ha_uuid,
        HAEditLock.base_revision < incoming_rev,
    ).delete(synchronize_session=False)

    db.commit()

    try:
        try:
            from core.ha_manager import ha_manager
        except ImportError:
            from backend.core.ha_manager import ha_manager
        ha_manager.schedule_service_reconcile(svc.id)
    except Exception:
        pass

    audit_logger.log(
        action="HA_SERVICE_REPLICATED",
        target_type="service",
        target_id=str(svc.id),
        target_name=svc.name,
        channel="system",
        username=source_peer_name,
        ip_address=source_ip,
        details=f"{'Created' if created else 'Updated'} replicated HA service '{svc.name}' (rev v{incoming_rev}).",
        structured_diff={
            "ha_uuid": ha_uuid,
            "ha_revision": incoming_rev,
            "created": created,
            "warnings": warnings,
        },
    )

    return {
        "status": "CREATED" if created else "UPDATED",
        "service_id": svc.id,
        "ha_uuid": ha_uuid,
        "ha_revision": incoming_rev,
        "pending_restart": bool(svc.status == "running" and svc.pending_changes),
        "warnings": warnings,
    }


def apply_inbound_ha_service_delete(
    db: Session,
    ha_uuid: str,
    deleted_revision: int,
    deleted_by_node: Optional[str],
    source_peer_name: str = "peer",
    source_ip: Optional[str] = None,
) -> Dict[str, Any]:
    """Delete an HA service locally and persist a tombstone so offline peers follow suit on sync."""
    clean_uuid = str(ha_uuid or "").strip()
    if not clean_uuid:
        raise HTTPException(status_code=400, detail="Missing ha_uuid")

    svc = db.query(Service).filter(Service.ha_uuid == clean_uuid).first()
    eff_rev = max(int(deleted_revision or 1), int(svc.ha_revision or 0) + 1 if svc else 1)
    ensure_ha_tombstone(db, clean_uuid, eff_rev, deleted_by_node)
    db.query(HAEditLock).filter(HAEditLock.ha_uuid == clean_uuid).delete(synchronize_session=False)

    deleted_name = None
    deleted_id = None
    if svc:
        deleted_name = svc.name
        deleted_id = svc.id
        db.query(ServiceDependency).filter(
            (ServiceDependency.provider_service_id == svc.id)
            | ((ServiceDependency.consumer_type == "service") & (ServiceDependency.consumer_id == svc.id))
        ).delete(synchronize_session=False)
        db.delete(svc)

    db.commit()

    if deleted_id is not None:
        audit_logger.log(
            action="HA_SERVICE_CLUSTER_DELETED",
            target_type="service",
            target_id=str(deleted_id),
            target_name=deleted_name,
            channel="system",
            username=source_peer_name,
            ip_address=source_ip,
            details=f"Cluster-deleted HA service '{deleted_name}' (UUID {clean_uuid}, rev v{eff_rev}).",
            structured_diff={"ha_uuid": clean_uuid, "deleted_revision": eff_rev},
        )

    return {
        "status": "DELETED" if deleted_id is not None else "TOMBSTONED",
        "ha_uuid": clean_uuid,
        "deleted_service_id": deleted_id,
        "deleted_revision": eff_rev,
    }


def apply_inbound_runtime_state_sync(
    db: Session,
    payload: Dict[str, Any],
    source_peer_name: str = "peer",
    source_ip: Optional[str] = None,
) -> Dict[str, Any]:
    """Apply non-revision runtime toggles (ha_desired_running, notification mute, manual_fallback_active)."""
    ha_uuid = str(payload.get("ha_uuid") or "").strip()
    svc = db.query(Service).filter(Service.ha_uuid == ha_uuid).first() if ha_uuid else None
    if not svc:
        return {"status": "NOT_FOUND", "ha_uuid": ha_uuid}

    changed: Dict[str, Any] = {}
    fallback_target: Optional[str] = None
    mute_changed: Optional[Tuple[str, Optional[str]]] = None

    raw_desired = payload.get("ha_desired_running", payload.get("ha_armed"))
    if raw_desired is not None:
        new_armed = bool(raw_desired)
        if bool(svc.ha_desired_running) != new_armed:
            changed["ha_desired_running"] = {"old": bool(svc.ha_desired_running), "new": new_armed}
            svc.ha_desired_running = new_armed

    cfg = copy.deepcopy(svc.config if isinstance(svc.config, dict) else {})
    cfg_dirty = False

    if "notification_mute_mode" in payload and payload["notification_mute_mode"] is not None:
        new_mode = str(payload["notification_mute_mode"]).strip().lower()
        if new_mode not in ("none", "indefinite", "until"):
            new_mode = "none"
        new_until = payload.get("notification_mute_until") if new_mode == "until" else None
        old_mode = str(cfg.get("notification_mute_mode") or "none").strip().lower()
        old_until = cfg.get("notification_mute_until")
        if old_mode != new_mode or old_until != new_until:
            if new_mode == "none":
                cfg.pop("notification_mute_mode", None)
                cfg.pop("notification_mute_until", None)
            else:
                cfg["notification_mute_mode"] = new_mode
                if new_until:
                    cfg["notification_mute_until"] = new_until
                else:
                    cfg.pop("notification_mute_until", None)
            cfg_dirty = True
            changed["notification_mute"] = {
                "old": {"mode": old_mode, "until": old_until},
                "new": {"mode": new_mode, "until": new_until},
            }
            mute_changed = (new_mode, new_until)

    if "manual_fallback_active" in payload and payload["manual_fallback_active"] is not None:
        new_fb = bool(payload["manual_fallback_active"])
        old_fb = bool(cfg.get("manual_fallback_active", False))
        if old_fb != new_fb:
            cfg["manual_fallback_active"] = new_fb
            cfg_dirty = True
            changed["manual_fallback_active"] = {"old": old_fb, "new": new_fb}
            fallback_target = "fallback" if new_fb else "primary"

    if cfg_dirty:
        svc.config = cfg
        try:
            flag_modified(svc, "config")
        except Exception:
            pass

    if changed:
        db.commit()
        if mute_changed is not None:
            try:
                notification_manager.set_service_mute(svc.id, mute_changed[0], mute_changed[1])
            except Exception:
                pass
        audit_logger.log(
            action="HA_RUNTIME_STATE_SYNCED",
            target_type="service",
            target_id=str(svc.id),
            target_name=svc.name,
            channel="system",
            username=source_peer_name,
            ip_address=source_ip,
            details=f"Synchronized runtime HA state on '{svc.name}' from '{source_peer_name}'.",
            structured_diff=changed,
        )

    return {
        "status": "UPDATED" if changed else "UNCHANGED",
        "service_id": svc.id,
        "ha_uuid": ha_uuid,
        "changed": changed,
        "fallback_target": fallback_target,
        "mute_changed": list(mute_changed) if mute_changed is not None else None,
        "ha_desired_running_changed": "ha_desired_running" in changed,
    }
