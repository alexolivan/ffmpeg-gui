import json
import time
import asyncio
import logging
import hashlib
import datetime
import threading
from typing import Dict, Any, List, Optional, Tuple
import requests
from sqlalchemy import or_

from core.peer_crypto import PeerCrypto
from database.models import Service, PeerInboundKey, PeerRemoteNode, SoftwareBuild, SystemSettings

logger = logging.getLogger("PeerManager")

class PeerManager:
    _instance = None

    def __new__(cls, *args, **kwargs):
        if not cls._instance:
            cls._instance = super(PeerManager, cls).__new__(cls, *args, **kwargs)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True
        # Remote leases mapping: service_id -> { token_id: last_timestamp }
        self._active_remote_leases: Dict[int, Dict[str, float]] = {}
        self._cached_catalog_version: int = 1
        self._cached_catalog_hash: str = ""
        self._peer_parity_cache: Dict[int, Dict[str, Any]] = {}
        self._rpc_db_lock = threading.Lock()

    def get_active_remote_lease_count(self, service_id: int) -> int:
        self.purge_expired_leases()
        return len(self._active_remote_leases.get(service_id, {}))

    def purge_expired_leases(self, timeout_seconds: int = 90, db_session = None) -> None:
        if not isinstance(timeout_seconds, (int, float)):
            db_session = timeout_seconds
            timeout_seconds = 90
        now = time.time()
        try:
            from core.resource_lock_manager import resource_lock_manager
            resource_lock_manager.purge_expired_peer_locks(timeout_seconds=timeout_seconds)
        except Exception as err:
            logger.warning(f"Failed to purge expired peer path locks: {err}")

        for svc_id in list(self._active_remote_leases.keys()):
            leases = self._active_remote_leases[svc_id]
            for tok in list(leases.keys()):
                if now - leases[tok] > timeout_seconds:
                    logger.info(f"Peer lease expired for service {svc_id} from token {tok}")
                    del leases[tok]
                    try:
                        from core.resource_lock_manager import resource_lock_manager
                        resource_lock_manager.release_peer_locks(tok, service_id=svc_id)
                    except Exception as err:
                        logger.warning(f"Failed to release peer locks on lease expiry: {err}")
            if not leases:
                del self._active_remote_leases[svc_id]

    def get_active_remote_leases(self, service_id: int, db_session = None) -> List[str]:
        """
        Returns a list of active remote peer lease identifiers for a service,
        e.g. ['peer:test1'] or ['peer:fgp_k_...']
        """
        self.purge_expired_leases()
        token_timestamps = self._active_remote_leases.get(service_id, {})
        if not token_timestamps:
            return []

        aliases = {}
        if db_session:
            from database.models import PeerInboundKey
            try:
                keys = db_session.query(PeerInboundKey).filter(PeerInboundKey.token_id.in_(list(token_timestamps.keys()))).all()
                aliases = {k.token_id: k.alias for k in keys if k.alias}
            except Exception as e:
                logger.debug(f"Could not resolve inbound key aliases: {e}")

        results = []
        for tok in token_timestamps.keys():
            label = aliases.get(tok) or tok[:10]
            results.append(f"peer:{label}")
        return results

    @staticmethod
    def extract_peer_lease_targets(
        cfg: Optional[Dict[str, Any]],
        out_cfg: Optional[Dict[str, Any]],
        in_cfg: Optional[Dict[str, Any]],
    ) -> List[Tuple[int, int, Optional[str]]]:
        """
        Extracts active `(peer_node_id, peer_service_id, resource_path)` lease targets
        while ignoring stale/zombie peer metadata on non-peer or manual I/O configurations.
        """
        from core.resource_lock_manager import resource_lock_manager

        _PEER_OUTPUT_TYPES = {"srt", "rtsp", "rtmp", "whip", "icecast"}
        _PEER_INPUT_TYPES = {"srt", "rtsp", "rtmp", "hls", "whip", "icecast", "http_audio"}

        targets: List[Tuple[int, int, Optional[str]]] = []
        seen = set()

        def _add(p_node: Any, p_svc: Any, r_path: Optional[str]) -> None:
            if p_node is None or p_svc is None or p_node == "" or p_svc == "":
                return
            try:
                item = (int(p_node), int(p_svc), r_path)
            except (ValueError, TypeError):
                return
            if item not in seen:
                seen.add(item)
                targets.append(item)

        if isinstance(out_cfg, dict):
            out_type = (out_cfg.get("type") or "").lower()
            is_manual_or_external = (
                (out_type in ("srt", "rtsp", "rtmp", "whip") and (
                    out_cfg.get("mediamtx_mode") is False
                    or out_cfg.get("service_target") == "manual"
                    or out_cfg.get("mediamtx_target_type") == "external"
                ))
                or (out_type == "icecast" and out_cfg.get("icecast_mode") == "remote")
            )
            if out_type in _PEER_OUTPUT_TYPES and not is_manual_or_external:
                p_node = out_cfg.get("peer_node_id")
                p_svc = out_cfg.get("peer_service_id")
                if p_node and p_svc:
                    res_info = resource_lock_manager.extract_resource_info(out_cfg)
                    res_path = res_info["resource_path"] if res_info else None
                    _add(p_node, p_svc, res_path)

        input_candidates: List[Dict[str, Any]] = []
        if isinstance(in_cfg, dict):
            if "input1" in in_cfg and isinstance(in_cfg.get("input1"), dict):
                input_candidates.append(in_cfg["input1"])
            else:
                input_candidates.append(in_cfg)
            if in_cfg.get("use_secondary_input") and isinstance(in_cfg.get("input2"), dict):
                input_candidates.append(in_cfg["input2"])

        if isinstance(cfg, dict):
            fb = cfg.get("fallback_input")
            wd = cfg.get("signal_watchdog") or {}
            if isinstance(fb, dict) and wd.get("enabled") is not False and wd.get("reaction_mode") == "switch_to_fallback":
                if isinstance(fb.get("input1"), dict):
                    input_candidates.append(fb["input1"])
                if fb.get("use_secondary_input") and isinstance(fb.get("input2"), dict):
                    input_candidates.append(fb["input2"])

        for sub in input_candidates:
            in_type = (sub.get("type") or "").lower()
            is_external = (
                sub.get("service_target") == "manual"
                or sub.get("mediamtx_target_type") == "external"
                or sub.get("icecast_target_type") == "external"
            )
            if in_type in _PEER_INPUT_TYPES and not is_external:
                _add(sub.get("peer_node_id"), sub.get("peer_service_id"), None)

        return targets

    def send_all_active_remote_heartbeats(self, db_session) -> None:
        """
        Sends HEARTBEAT RPC for all locally running services and tasks
        that lease auxiliary services on remote peer nodes.
        Includes resource_path to auto-restore remote publisher locks.
        """
        from database.models import Service, ScheduledTask
        active_leases = set()

        try:
            running_services = db_session.query(Service).filter(Service.status == "running").all()
            for s in running_services:
                cfg = s.config or {}
                out_cfg = cfg.get("output_config", {}) or (s.output_config or {})
                in_cfg = cfg.get("input_config", {}) or (s.input_config or {})
                for item in self.extract_peer_lease_targets(cfg, out_cfg, in_cfg):
                    active_leases.add(item)
        except Exception as e:
            logger.warning(f"Failed to query running services for peer heartbeat: {e}")

        try:
            running_tasks = db_session.query(ScheduledTask).filter(ScheduledTask.status == "running").all()
            for t in running_tasks:
                out_cfg = t.output_config or {}
                in_cfg = t.input_config or {}
                for item in self.extract_peer_lease_targets(None, out_cfg, in_cfg):
                    active_leases.add(item)
        except Exception as e:
            logger.debug(f"Failed to query running tasks for peer heartbeat: {e}")

        for p_node, p_svc, res_path in active_leases:
            try:
                self.send_remote_heartbeat(db_session, p_node, p_svc, resource_path=res_path)
            except Exception as err:
                logger.warning(f"Failed to send remote heartbeat to peer {p_node} for service {p_svc} (path={res_path}): {err}")

    def _extract_service_protocols(self, svc: Service, is_legacy: bool = False, software_version: Optional[str] = None) -> Dict[str, Any]:
        cfg = svc.config or {}
        protocols = {}
        if svc.service_type == "mediamtx_hub":
            mtx = cfg.get("mediamtx_config", {})
            protocols["srt_enabled"] = bool(mtx.get("srt_enabled", True))
            protocols["srt_port"] = mtx.get("srt_port", 8890)
            protocols["rtmp_enabled"] = bool(mtx.get("rtmp_enabled", True))
            protocols["rtmp_port"] = mtx.get("rtmp_port", 1935)
            protocols["rtmps_enabled"] = bool(mtx.get("rtmps_enabled", False))
            protocols["rtmps_port"] = mtx.get("rtmps_port", 1936)
            protocols["hls_enabled"] = bool(mtx.get("hls_enabled", True))
            protocols["hls_port"] = mtx.get("hls_port", 8888)
            protocols["webrtc_enabled"] = bool(mtx.get("webrtc_enabled", True))
            protocols["webrtc_port"] = mtx.get("webrtc_port", 8889)
            protocols["paths"] = mtx.get("paths", [])
            protocols["security"] = mtx.get("security", {})
        elif svc.service_type == "icecast_server":
            ice = cfg.get("icecast_config", {})
            try:
                from core.icecast_helpers import sync_legacy_icecast_port_fields
            except ImportError:
                from backend.core.icecast_helpers import sync_legacy_icecast_port_fields
            ice_norm = sync_legacy_icecast_port_fields(dict(ice or {}))
            protocols["http_enabled"] = bool(ice_norm.get("http_enabled", True))
            protocols["port"] = ice_norm.get("port", 8000)
            protocols["ssl_port"] = ice_norm.get("ssl_port", 8443)
            protocols["ssl_enabled"] = bool(ice_norm.get("ssl_enabled", False))
            if ice_norm.get("listen_sockets"):
                protocols["listen_sockets"] = ice_norm["listen_sockets"]
            protocols["mounts"] = ice_norm.get("mounts", [])
            protocols["source_password"] = ice_norm.get("source_password", "")
            protocols["is_legacy"] = is_legacy
            if software_version:
                protocols["software_version"] = software_version
        return protocols

    def get_shared_catalog(self, db_session, allowed_service_ids: Optional[List[int]] = None) -> List[Dict[str, Any]]:
        from database.models import SoftwareBuild
        from core.builders.ffmpeg_builder import FFmpegCommandBuilder

        query = db_session.query(Service).filter(
            Service.is_shared_with_peers == True,
            Service.service_type.in_(["mediamtx_hub", "icecast_server"])
        )
        services = query.all()
        catalog = []
        for svc in services:
            if allowed_service_ids and svc.id not in allowed_service_ids:
                continue

            cfg = svc.config or {}
            is_legacy = False
            software_version = None

            if svc.service_type == "icecast_server":
                build_id = cfg.get("software_build_id") or cfg.get("ffmpeg_build_id") or getattr(svc, 'ffmpeg_build_id', None)
                build = None
                if build_id:
                    build = db_session.query(SoftwareBuild).get(build_id)
                if not build:
                    build = db_session.query(SoftwareBuild).filter(
                        SoftwareBuild.software_type == 'icecast2',
                        SoftwareBuild.status == 'ready',
                        SoftwareBuild.is_default == True
                    ).first() or db_session.query(SoftwareBuild).filter(
                        SoftwareBuild.software_type == 'icecast2',
                        SoftwareBuild.status == 'ready'
                    ).first()
                if build:
                    software_version = build.version_tag or build.name
                    is_legacy = FFmpegCommandBuilder._is_legacy_icecast(software_version)
                if not is_legacy:
                    is_legacy = (
                        FFmpegCommandBuilder._is_legacy_icecast(svc.name or '')
                        or FFmpegCommandBuilder._is_legacy_icecast(svc.alias or '')
                        or bool(cfg.get("icecast_config", {}).get("is_legacy", False))
                        or bool(cfg.get("is_legacy", False))
                    )

            protocols = self._extract_service_protocols(svc, is_legacy=is_legacy, software_version=software_version)

            entry = {
                "id": svc.id,
                "name": svc.name,
                "alias": svc.alias,
                "service_type": svc.service_type,
                "status": svc.status,
                "allow_peer_lease": bool(svc.allow_peer_lease),
                "protocols": protocols,
            }
            if svc.service_type == "icecast_server":
                entry["is_legacy"] = is_legacy
                if software_version:
                    entry["software_version"] = software_version

            catalog.append(entry)
        return catalog

    def get_catalog_version_and_hash(self, db_session) -> Tuple[int, str]:
        catalog = self.get_shared_catalog(db_session)
        catalog_bytes = json.dumps(catalog, sort_keys=True, separators=(',', ':')).encode("utf-8")
        current_hash = hashlib.sha256(catalog_bytes).hexdigest()[:16]
        if current_hash != self._cached_catalog_hash:
            if self._cached_catalog_hash:
                self._cached_catalog_version += 1
            self._cached_catalog_hash = current_hash
        return self._cached_catalog_version, self._cached_catalog_hash

    def handle_inbound_rpc(
        self,
        token_id=None,
        encrypted_pkg=None,
        db_session=None,
        process_manager=None,
        **kwargs
    ) -> Tuple[int, Dict[str, Any]]:
        """
        Handles incoming RPC request from a peer client.
        Supports both (token_id, encrypted_pkg, db_session) and (db_session, token_id, encrypted_pkg),
        as well as keyword arguments.
        Returns: (http_status_code, response_dict)
        """
        if db_session is None and "db" in kwargs:
            db_session = kwargs.pop("db")
        if encrypted_pkg is None and "encrypted_body" in kwargs:
            encrypted_pkg = kwargs.pop("encrypted_body")

        if hasattr(token_id, "query"):
            actual_db = token_id
            actual_token = encrypted_pkg
            actual_pkg = db_session
            db_session = actual_db
            token_id = actual_token
            encrypted_pkg = actual_pkg
        inbound_key = db_session.query(PeerInboundKey).filter(PeerInboundKey.token_id == token_id).first()
        if not inbound_key:
            return 401, {"detail": "Invalid or unknown Peer Token ID"}
        if inbound_key.status != "active":
            return 401, {"detail": f"Peer Token is {inbound_key.status}"}

        inbound_key.last_used_at = datetime.datetime.utcnow()
        db_session.commit()

        try:
            req = PeerCrypto.decrypt_payload(encrypted_pkg, inbound_key.secret_key)
        except Exception as e:
            return 401, {"detail": f"Decryption / Authentication failed: {str(e)}"}

        action = req.get("action")
        cat_ver, cat_hash = self.get_catalog_version_and_hash(db_session)
        ha_replicated_consented = bool(getattr(inbound_key, "allow_ha_replication", False))
        ha_ssl_consented = bool(ha_replicated_consented and getattr(inbound_key, "ha_ssl_sync_enabled", False))

        res_payload: Dict[str, Any] = {}

        if action == "DISCOVER_SERVICES":
            known_ver = req.get("known_version", 0)
            if known_ver == cat_ver:
                res_payload = {"status": "UNCHANGED", "version": cat_ver, "hash": cat_hash}
            else:
                catalog = self.get_shared_catalog(db_session, inbound_key.allowed_services)
                res_payload = {
                    "status": "CHANGED",
                    "version": cat_ver,
                    "hash": cat_hash,
                    "services": catalog
                }
            if ha_ssl_consented:
                res_payload.update(self._build_ssl_discovery_metadata(db_session))
            if ha_replicated_consented:
                try:
                    from core.ha_parity import build_local_parity_snapshot
                except ImportError:
                    from backend.core.ha_parity import build_local_parity_snapshot
                res_payload["ha_parity"] = build_local_parity_snapshot(db_session)

        elif action == "GET_RESOURCE_LOCKS":
            from core.resource_lock_manager import resource_lock_manager
            self.purge_expired_leases()
            raw_svc_id = req.get("service_id")
            all_locks = resource_lock_manager.get_active_locks()
            if raw_svc_id is not None:
                try:
                    s_id = int(raw_svc_id)
                except (ValueError, TypeError):
                    s_id = raw_svc_id
                filtered_locks = [
                    l for l in all_locks
                    if str(l.get("target_id")) == str(s_id) or str(l.get("service_id")) == str(s_id)
                ]
            else:
                filtered_locks = all_locks
            logger.info(f"[Inbound RPC] GET_RESOURCE_LOCKS: Returning {len(filtered_locks)} locks (filter service_id={raw_svc_id}) to token {token_id}")
            res_payload = {"status": "OK", "locks": filtered_locks}

        elif action == "ACQUIRE_LEASE":
            self.purge_expired_leases()
            raw_svc_id = req.get("service_id")
            resource_path = req.get("resource_path")
            try:
                svc_id = int(raw_svc_id)
            except (ValueError, TypeError):
                svc_id = raw_svc_id
            svc = db_session.query(Service).get(svc_id)
            if not svc:
                logger.warning(f"[Inbound RPC] ACQUIRE_LEASE: Service {svc_id} not found in DB")
                res_payload = {"status": "ERROR", "detail": f"Service {svc_id} not found"}
            elif not svc.is_shared_with_peers:
                logger.warning(f"[Inbound RPC] ACQUIRE_LEASE: Service {svc_id} ({svc.name}) is not shared with peers")
                res_payload = {"status": "ERROR", "detail": f"Service {svc_id} is not shared with peers"}
            elif getattr(svc, "ha_enabled", False) and not svc.allow_peer_lease:
                try:
                    from core.ha_manager import ha_manager
                except ImportError:
                    from backend.core.ha_manager import ha_manager
                if (
                    str(getattr(svc, "ha_policy", "master_only") or "master_only") == "master_only"
                    and ha_manager.get_trigger_state(getattr(svc, "ha_trigger_key", None)) != "active"
                ):
                    logger.warning(f"[Inbound RPC] ACQUIRE_LEASE: Rejecting HA master_only service {svc_id} on STANDBY node")
                    res_payload = {"status": "ERROR", "detail": "Service is HA master_only on STANDBY node"}
                else:
                    logger.warning(f"[Inbound RPC] ACQUIRE_LEASE: Service {svc_id} ({svc.name}) is HA-managed (allow_peer_lease=False)")
                    res_payload = {"status": "ERROR", "detail": f"Service {svc_id} does not allow peer lease"}
            elif not svc.allow_peer_lease:
                logger.warning(f"[Inbound RPC] ACQUIRE_LEASE: Service {svc_id} ({svc.name}) does not allow peer lease")
                res_payload = {"status": "ERROR", "detail": f"Service {svc_id} does not allow peer lease"}
            elif getattr(svc, "ha_enabled", False):
                try:
                    from core.ha_manager import ha_manager
                except ImportError:
                    from backend.core.ha_manager import ha_manager
                if (
                    str(getattr(svc, "ha_policy", "master_only") or "master_only") == "master_only"
                    and ha_manager.get_trigger_state(getattr(svc, "ha_trigger_key", None)) != "active"
                ):
                    logger.warning(f"[Inbound RPC] ACQUIRE_LEASE: Rejecting HA master_only service {svc_id} on STANDBY node")
                    res_payload = {"status": "ERROR", "detail": "Service is HA master_only on STANDBY node"}
                else:
                    conflict_err = None
                    if resource_path:
                        from core.resource_lock_manager import resource_lock_manager
                        raw_type = getattr(svc, 'service_type', '')
                        mapped_type = 'icecast' if raw_type == 'icecast_server' else ('mediamtx' if raw_type == 'mediamtx_hub' else 'generic')
                        ok_lock, err_lock, _ = resource_lock_manager.acquire_peer_lock(
                            token_id=token_id,
                            service_id=svc_id,
                            service_type=mapped_type,
                            resource_path=resource_path,
                            peer_name=inbound_key.alias or f"Peer {token_id}"
                        )
                        if not ok_lock:
                            conflict_err = err_lock
                    if conflict_err:
                        res_payload = {"status": "CONFLICT", "detail": conflict_err}
                    else:
                        self._active_remote_leases.setdefault(svc_id, {})[token_id] = time.time()
                        res_payload = {
                            "status": "LEASE_ACQUIRED",
                            "service_status": svc.status,
                            "lease_count": len(self._active_remote_leases[svc_id]),
                        }
            else:
                conflict_err = None
                if resource_path:
                    from core.resource_lock_manager import resource_lock_manager
                    raw_type = getattr(svc, 'service_type', '')
                    mapped_type = 'icecast' if raw_type == 'icecast_server' else ('mediamtx' if raw_type == 'mediamtx_hub' else 'generic')
                    ok_lock, err_lock, lock_entry = resource_lock_manager.acquire_peer_lock(
                        token_id=token_id,
                        service_id=svc_id,
                        service_type=mapped_type,
                        resource_path=resource_path,
                        peer_name=inbound_key.alias or f"Peer {token_id}"
                    )
                    if not ok_lock:
                        conflict_err = err_lock

                if conflict_err:
                    res_payload = {"status": "CONFLICT", "detail": conflict_err}
                else:
                    if svc_id not in self._active_remote_leases:
                        self._active_remote_leases[svc_id] = {}
                    self._active_remote_leases[svc_id][token_id] = time.time()
                    logger.info(f"[Inbound RPC] ACQUIRE_LEASE: Acquired lease on service {svc_id} ({svc.name}) for token {token_id}. Total leases: {len(self._active_remote_leases[svc_id])}")
                    
                    # Auto-start service if stopped and process_manager available (NEVER for HA services)
                    if svc.status != "running" and process_manager and not getattr(svc, "ha_enabled", False):
                        try:
                            import asyncio
                            # Trigger background start if async event loop active
                            loop = asyncio.get_event_loop()
                            if loop.is_running():
                                asyncio.create_task(process_manager.start_process(svc_id))
                        except Exception as err:
                            logger.warning(f"Failed to auto-start leased service {svc_id}: {err}")

                    res_payload = {
                        "status": "LEASE_ACQUIRED",
                        "service_status": svc.status,
                        "lease_count": len(self._active_remote_leases[svc_id])
                    }

        elif action == "HEARTBEAT":
            raw_svc_id = req.get("service_id")
            resource_path = req.get("resource_path")
            try:
                svc_id = int(raw_svc_id)
            except (ValueError, TypeError):
                svc_id = raw_svc_id

            svc = db_session.get(Service, svc_id) if hasattr(db_session, "get") else db_session.query(Service).get(svc_id)
            if not svc or not svc.is_shared_with_peers or not svc.allow_peer_lease:
                res_payload = {"status": "LEASE_NOT_FOUND"}
            else:
                is_reacquired = False
                if svc_id not in self._active_remote_leases:
                    self._active_remote_leases[svc_id] = {}
                if token_id not in self._active_remote_leases[svc_id]:
                    is_reacquired = True
                self._active_remote_leases[svc_id][token_id] = time.time()

                if resource_path:
                    from core.resource_lock_manager import resource_lock_manager
                    raw_type = getattr(svc, 'service_type', '')
                    mapped_type = 'icecast' if raw_type == 'icecast_server' else ('mediamtx' if raw_type == 'mediamtx_hub' else 'generic')
                    ok_lock, err_lock, lock_entry = resource_lock_manager.acquire_peer_lock(
                        token_id=token_id,
                        service_id=svc_id,
                        service_type=mapped_type,
                        resource_path=resource_path,
                        peer_name=inbound_key.alias or f"Peer {token_id}"
                    )
                    if not ok_lock:
                        logger.warning(f"[Inbound RPC] HEARTBEAT: Conflict refreshing lock on '{resource_path}' for token {token_id}: {err_lock}")

                if is_reacquired:
                    logger.info(f"[Inbound RPC] HEARTBEAT: Auto-reacquired lease for service {svc_id} ({svc.name}) from token {token_id} (path='{resource_path}')")
                    res_payload = {"status": "LEASE_REACQUIRED"}
                else:
                    res_payload = {"status": "HEARTBEAT_ACK"}

        elif action == "RELEASE_LEASE":
            raw_svc_id = req.get("service_id")
            resource_path = req.get("resource_path")
            try:
                svc_id = int(raw_svc_id)
            except (ValueError, TypeError):
                svc_id = raw_svc_id

            remaining_path_locks = False
            try:
                from core.resource_lock_manager import resource_lock_manager
                resource_lock_manager.release_peer_locks(token_id, service_id=svc_id, resource_path=resource_path)
                if resource_path is not None:
                    remaining_path_locks = resource_lock_manager.has_peer_locks(token_id, service_id=svc_id)
            except Exception as err:
                logger.warning(f"Failed to release peer locks on RELEASE_LEASE: {err}")

            if svc_id in self._active_remote_leases and (resource_path is None or not remaining_path_locks):
                self._active_remote_leases[svc_id].pop(token_id, None)
                if not self._active_remote_leases[svc_id]:
                    del self._active_remote_leases[svc_id]
            res_payload = {"status": "LEASE_RELEASED"}

        elif action in ("HA_SSL_SYNC", "HA_SSL_STATUS", "HA_SSL_PULL"):
            if not ha_ssl_consented:
                return 403, {"detail": "HA SSL replication consent not enabled for this inbound key"}
            if action == "HA_SSL_STATUS":
                meta = self._get_local_ssl_status_payload(db_session)
                res_payload = {"status": "OK", **meta}
            elif action == "HA_SSL_PULL":
                res_payload = self._build_ssl_pull_payload(db_session)
            else:
                res_payload = self._handle_inbound_ssl_sync(
                    req=req,
                    peer_label=inbound_key.alias or token_id,
                    process_manager=process_manager,
                )

        elif action in ("HA_BUILD_SYNC", "HA_BUILD_PULL", "HA_STORAGE_CANARY_VERIFY", "HA_PARITY_SNAPSHOT"):
            if not ha_replicated_consented:
                return 403, {"detail": "HA replication consent not enabled for this inbound key"}
            try:
                from core.ha_parity import (
                    apply_inbound_ha_build_sync,
                    build_local_parity_snapshot,
                    handle_inbound_canary_verify,
                    serialize_ha_build_payload,
                )
            except ImportError:
                from backend.core.ha_parity import (
                    apply_inbound_ha_build_sync,
                    build_local_parity_snapshot,
                    handle_inbound_canary_verify,
                    serialize_ha_build_payload,
                )

            if action == "HA_BUILD_SYNC":
                res_payload = apply_inbound_ha_build_sync(
                    db_session, req, peer_label=inbound_key.alias or token_id
                )
            elif action == "HA_BUILD_PULL":
                target_uuid = str(req.get("ha_build_uuid") or "").strip()
                q = db_session.query(SoftwareBuild).filter(SoftwareBuild.ha_enabled == True)
                if target_uuid:
                    q = q.filter(SoftwareBuild.ha_build_uuid == target_uuid)
                rows = q.order_by(SoftwareBuild.id).all()
                res_payload = {
                    "status": "OK",
                    "builds": [serialize_ha_build_payload(db_session, b) for b in rows],
                }
            elif action == "HA_STORAGE_CANARY_VERIFY":
                res_payload = handle_inbound_canary_verify(
                    db=db_session,
                    ha_storage_key=str(req.get("ha_storage_key") or ""),
                    probe_id=str(req.get("probe_id") or ""),
                    require_write=bool(req.get("require_write", True)),
                )
            else:
                res_payload = {"status": "OK", **build_local_parity_snapshot(db_session)}

        else:
            res_payload = {"status": "ERROR", "detail": f"Unknown action: {action}"}

        encrypted_res = PeerCrypto.encrypt_payload(res_payload, inbound_key.secret_key)
        return 200, encrypted_res

    def _get_local_ssl_status_payload(self, db_session) -> Dict[str, Any]:
        try:
            from services.cert_manager import CertificateManager
            from core.ha_manager import ha_manager
        except ImportError:
            from backend.services.cert_manager import CertificateManager
            from backend.core.ha_manager import ha_manager

        cert_mgr = CertificateManager()
        status = cert_mgr.get_cert_status()
        sha256 = cert_mgr.get_cert_fingerprint_sha256()
        owner_info = ha_manager.get_ssl_owner_state(db_session)
        return {
            "sha256": sha256,
            "valid": bool(status.get("valid", False)),
            "domain": status.get("domain"),
            "expires_at": status.get("expires_at"),
            "mode": status.get("mode"),
            "ssl_trigger_state": owner_info.get("state"),
        }

    def _build_ssl_discovery_metadata(self, db_session) -> Dict[str, Any]:
        meta = self._get_local_ssl_status_payload(db_session)
        return {
            "ssl_cert_sha256": meta.get("sha256") if meta.get("valid") else None,
            "ssl_not_after": meta.get("expires_at") if meta.get("valid") else None,
            "ssl_trigger_state": meta.get("ssl_trigger_state"),
        }

    def _build_ssl_pull_payload(self, db_session) -> Dict[str, Any]:
        try:
            from services.cert_manager import CertificateManager
            from core.ha_manager import ha_manager
        except ImportError:
            from backend.services.cert_manager import CertificateManager
            from backend.core.ha_manager import ha_manager

        cert_mgr = CertificateManager()
        pair = cert_mgr.read_cert_pair_pem()
        if not pair:
            return {"status": "NO_CERT"}
        cert_bytes, key_bytes = pair
        status = cert_mgr.get_cert_status()
        sha256 = cert_mgr.get_cert_fingerprint_sha256()
        owner_info = ha_manager.get_ssl_owner_state(db_session)
        return {
            "status": "OK",
            "fullchain_pem": cert_bytes.decode("utf-8"),
            "privkey_pem": key_bytes.decode("utf-8"),
            "sha256": sha256,
            "domain": status.get("domain"),
            "not_after": status.get("expires_at"),
            "source_mode": status.get("mode") or "custom",
            "ssl_trigger_state": owner_info.get("state"),
        }

    @staticmethod
    def _trigger_local_ssl_reload(process_manager: Any) -> None:
        if process_manager is None or not hasattr(process_manager, "reload_ssl_services"):
            return
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(process_manager.reload_ssl_services())
        except RuntimeError:
            try:
                asyncio.run(process_manager.reload_ssl_services())
            except Exception as err:
                logger.warning(f"Async SSL service reload failed after replication: {err}")

    def _install_replicated_ssl(
        self,
        fullchain_pem: Any,
        privkey_pem: Any,
        peer_label: str,
        process_manager: Any = None,
        force: bool = False,
        direction: str = "push",
        domain_hint: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not isinstance(fullchain_pem, str) or not isinstance(privkey_pem, str) or not fullchain_pem.strip() or not privkey_pem.strip():
            return {"status": "ERROR", "detail": "Missing or invalid PEM certificate payload"}

        try:
            from services.cert_manager import CertificateManager
            from core.audit_logger import audit_logger
        except ImportError:
            from backend.services.cert_manager import CertificateManager
            from backend.core.audit_logger import audit_logger

        cert_bytes = fullchain_pem.encode("utf-8")
        key_bytes = privkey_pem.encode("utf-8")
        cert_mgr = CertificateManager()

        valid, err = cert_mgr.validate_keypair(cert_bytes, key_bytes)
        if not valid:
            return {"status": "ERROR", "detail": err or "Certificate keypair validation failed"}

        incoming_sha = hashlib.sha256(cert_bytes).hexdigest()
        current_sha = cert_mgr.get_cert_fingerprint_sha256()
        if not force and current_sha and current_sha == incoming_sha:
            return {"status": "UNCHANGED", "sha256": current_sha}

        ok, save_err = cert_mgr.save_custom_cert(
            cert_bytes,
            key_bytes,
            mode="acme_replica",
            extra_meta={"replicated_from": peer_label, "sync_direction": direction},
        )
        if not ok:
            return {"status": "ERROR", "detail": save_err or "Failed to persist replicated SSL certificate"}

        self._trigger_local_ssl_reload(process_manager)
        try:
            status = cert_mgr.get_cert_status()
            dom = status.get("domain") or domain_hint or "ssl"
            audit_logger.log(
                action="HA_SSL_SYNC",
                target_type="ssl",
                target_id=str(dom),
                target_name=str(dom),
                details=f"Installed replicated SSL certificate ({direction}) from peer '{peer_label}'",
                structured_diff={"sha256": incoming_sha, "mode": "acme_replica", "direction": direction, "peer": peer_label},
                channel="p2p",
                username="ha-ssl-sync",
            )
        except Exception:
            pass
        return {"status": "INSTALLED", "sha256": incoming_sha, "mode": "acme_replica"}

    def _handle_inbound_ssl_sync(self, req: Dict[str, Any], peer_label: str, process_manager: Any = None) -> Dict[str, Any]:
        return self._install_replicated_ssl(
            fullchain_pem=req.get("fullchain_pem"),
            privkey_pem=req.get("privkey_pem"),
            peer_label=peer_label,
            process_manager=process_manager,
            force=bool(req.get("force", False)),
            direction="inbound_push",
            domain_hint=req.get("domain"),
        )

    def _reconcile_ssl_on_peer_sync(self, db_session, node: PeerRemoteNode, dec_res: Dict[str, Any]) -> None:
        """Perform automatic ACTIVE->STANDBY catch-up SSL sync upon remote peer reconnect/discovery."""
        if not (getattr(node, "allow_ha_replication", False) and getattr(node, "ha_ssl_sync_enabled", False)):
            return
        if "ssl_cert_sha256" not in dec_res and "ssl_trigger_state" not in dec_res:
            return

        try:
            from services.cert_manager import CertificateManager
            from core.ha_manager import ha_manager
        except ImportError:
            from backend.services.cert_manager import CertificateManager
            from backend.core.ha_manager import ha_manager

        owner_info = ha_manager.get_ssl_owner_state(db_session)
        local_role = owner_info.get("state")
        remote_sha = dec_res.get("ssl_cert_sha256")
        remote_role = dec_res.get("ssl_trigger_state")

        cert_mgr = CertificateManager()
        local_sha = cert_mgr.get_cert_fingerprint_sha256()

        if local_role == "active" and remote_role != "active":
            pair = cert_mgr.read_cert_pair_pem()
            if pair and local_sha and local_sha != remote_sha:
                status = cert_mgr.get_cert_status()
                push_payload = {
                    "action": "HA_SSL_SYNC",
                    "fullchain_pem": pair[0].decode("utf-8"),
                    "privkey_pem": pair[1].decode("utf-8"),
                    "sha256": local_sha,
                    "domain": status.get("domain"),
                    "not_after": status.get("expires_at"),
                    "source_mode": status.get("mode") or "custom",
                    "force": False,
                }
                self._send_rpc_to_node(db_session, node.id, push_payload)
        elif local_role == "standby" and remote_role == "active" and remote_sha and remote_sha != local_sha:
            ok, pull_res, _ = self._send_rpc_to_node(db_session, node.id, {"action": "HA_SSL_PULL"})
            if ok and isinstance(pull_res, dict) and pull_res.get("status") == "OK":
                self._install_replicated_ssl(
                    fullchain_pem=pull_res.get("fullchain_pem"),
                    privkey_pem=pull_res.get("privkey_pem"),
                    peer_label=node.name or node.token_id,
                    process_manager=ha_manager.process_manager,
                    force=False,
                    direction="reconnect_pull",
                    domain_hint=pull_res.get("domain"),
                )

    def sync_remote_node(self, arg1, arg2) -> Tuple[bool, Optional[str]]:
        """
        Synchronizes a registered remote peer node by issuing a DISCOVER_SERVICES RPC.
        Supports both (node_id_or_node, db_session) and (db_session, node_id_or_node).
        Returns: (success: bool, error_message: Optional[str])
        """
        if hasattr(arg1, "query"):
            db_session = arg1
            node_target = arg2
        else:
            node_target = arg1
            db_session = arg2

        if isinstance(node_target, int):
            node = db_session.query(PeerRemoteNode).get(node_target)
        elif hasattr(node_target, "id"):
            node = node_target
        else:
            node = db_session.query(PeerRemoteNode).get(int(node_target))
        if not node:
            return False, "Node not found"

        req_payload = {
            "action": "DISCOVER_SERVICES",
            "known_version": node.catalog_version or 0
        }
        try:
            enc_pkg = PeerCrypto.encrypt_payload(req_payload, node.secret_key)
            endpoint = f"{node.base_url.rstrip('/')}/api/peer-federation/v1/rpc"
            headers = {
                "X-Peer-Key-ID": node.token_id,
                "Content-Type": "application/json"
            }
            
            t0 = time.time()
            try:
                resp = requests.post(endpoint, json=enc_pkg, headers=headers, timeout=5)
            except requests.exceptions.SSLError:
                resp = requests.post(endpoint, json=enc_pkg, headers=headers, timeout=5, verify=False)
            latency_ms = int((time.time() - t0) * 1000)
            
            if resp.status_code != 200:
                node.status = "offline"
                node.last_error = f"HTTP {resp.status_code}: {resp.text[:100]}"
                db_session.commit()
                return False, node.last_error

            dec_res = PeerCrypto.decrypt_payload(resp.json(), node.secret_key)
            node.status = "online"
            node.latency_ms = latency_ms
            node.last_seen = datetime.datetime.utcnow()
            node.last_error = None

            if dec_res.get("status") == "CHANGED":
                node.cached_services_json = dec_res.get("services", [])
                node.catalog_version = dec_res.get("version", 0)

            db_session.commit()
            try:
                self._reconcile_ssl_on_peer_sync(db_session, node, dec_res)
            except Exception as ssl_sync_err:
                logger.warning(f"Peer SSL catch-up sync error for node {node.id}: {ssl_sync_err}")
            if getattr(node, "allow_ha_replication", False) and isinstance(dec_res.get("ha_parity"), dict):
                self._peer_parity_cache[node.id] = {
                    "peer_id": node.id,
                    "peer_name": node.name,
                    "status": "online",
                    "snapshot": dec_res["ha_parity"],
                    "updated_at": datetime.datetime.utcnow().isoformat() + "Z",
                }
                try:
                    self._reconcile_ha_builds_on_peer_sync(db_session, node, dec_res["ha_parity"])
                except Exception as ha_sync_err:
                    try:
                        db_session.rollback()
                    except Exception:
                        pass
                    logger.warning(f"Peer HA build catch-up error for node {node.id}: {ha_sync_err}")
            return True, None

        except Exception as e:
            node.status = "offline"
            node.last_error = str(e)
            db_session.commit()
            return False, str(e)

    def sync_all_remote_nodes(self, db_session) -> None:
        nodes = db_session.query(PeerRemoteNode).all()
        for node in nodes:
            try:
                self.sync_remote_node(node.id, db_session)
            except Exception as e:
                logger.error(f"Error syncing peer node {node.name} (ID: {node.id}): {e}")

    def _send_rpc_to_node(self, db_session, node_id: int, payload: Dict[str, Any]) -> Tuple[bool, Optional[Dict[str, Any]], Optional[str]]:
        with self._rpc_db_lock:
            node = db_session.get(PeerRemoteNode, node_id) if hasattr(db_session, "get") else db_session.query(PeerRemoteNode).get(node_id)
            if not node:
                return False, None, "Peer node not found"
            base_url = node.base_url
            token_id = node.token_id
            secret_key = node.secret_key
        try:
            enc_pkg = PeerCrypto.encrypt_payload(payload, secret_key)
            endpoint = f"{base_url.rstrip('/')}/api/peer-federation/v1/rpc"
            headers = {
                "X-Peer-Key-ID": token_id,
                "Content-Type": "application/json"
            }
            try:
                resp = requests.post(endpoint, json=enc_pkg, headers=headers, timeout=5)
            except requests.exceptions.SSLError:
                resp = requests.post(endpoint, json=enc_pkg, headers=headers, timeout=5, verify=False)
            if resp.status_code not in (200, 409):
                return False, None, f"HTTP {resp.status_code}: {resp.text[:100]}"
            dec_res = PeerCrypto.decrypt_payload(resp.json(), secret_key)
            return True, dec_res, None
        except Exception as e:
            return False, None, str(e)

    def _reconcile_ha_builds_on_peer_sync(
        self,
        db_session,
        node: PeerRemoteNode,
        remote_parity: Dict[str, Any],
    ) -> None:
        """Pull missing or newer HA Forge recipes from an online consented HA peer."""
        if not getattr(node, "allow_ha_replication", False):
            return
        remote_builds = remote_parity.get("ha_builds") or []
        if not isinstance(remote_builds, list) or not remote_builds:
            return

        local_by_uuid = {
            b.ha_build_uuid: int(b.ha_revision or 0)
            for b in db_session.query(SoftwareBuild).filter(SoftwareBuild.ha_enabled == True).all()
            if b.ha_build_uuid
        }
        needed_uuids = [
            str(rb.get("ha_build_uuid"))
            for rb in remote_builds
            if isinstance(rb, dict)
            and rb.get("ha_build_uuid")
            and (
                str(rb.get("ha_build_uuid")) not in local_by_uuid
                or int(rb.get("ha_revision") or 0) > local_by_uuid[str(rb.get("ha_build_uuid"))]
            )
        ]
        if not needed_uuids:
            return

        ok, pull_res, _ = self._send_rpc_to_node(db_session, node.id, {"action": "HA_BUILD_PULL"})
        if not ok or not isinstance(pull_res, dict) or pull_res.get("status") != "OK":
            return

        try:
            from core.ha_parity import apply_inbound_ha_build_sync
        except ImportError:
            from backend.core.ha_parity import apply_inbound_ha_build_sync

        for item in pull_res.get("builds") or []:
            if isinstance(item, dict) and str(item.get("ha_build_uuid") or "") in needed_uuids:
                apply_inbound_ha_build_sync(db_session, item, peer_label=node.name or node.token_id)

    def push_ha_builds_to_peers(self, db_session, build_id: Optional[int] = None) -> Dict[str, Any]:
        """Push one or all HA Forge build recipes over encrypted P2P RPC to consenting HA peers."""
        try:
            from core.ha_parity import serialize_ha_build_payload
        except ImportError:
            from backend.core.ha_parity import serialize_ha_build_payload

        q = db_session.query(SoftwareBuild).filter(
            SoftwareBuild.ha_enabled == True,
            or_(SoftwareBuild.source_type == None, SoftwareBuild.source_type != "installed"),
        )
        if build_id is not None:
            q = q.filter(SoftwareBuild.id == build_id)
        builds = q.order_by(SoftwareBuild.id).all()

        ha_peers = (
            db_session.query(PeerRemoteNode)
            .filter(PeerRemoteNode.allow_ha_replication == True)
            .order_by(PeerRemoteNode.id)
            .all()
        )
        summary: Dict[str, Any] = {
            "pushed": 0,
            "unchanged": 0,
            "conflicts": 0,
            "failed": 0,
            "details": [],
        }
        if not builds or not ha_peers:
            return summary

        for bld in builds:
            payload = serialize_ha_build_payload(db_session, bld)
            for peer in ha_peers:
                ok, res, err = self._send_rpc_to_node(db_session, peer.id, payload)
                if not ok or not isinstance(res, dict):
                    summary["failed"] += 1
                    summary["details"].append(
                        {"build": bld.name, "peer": peer.name, "status": "failed", "error": err}
                    )
                    continue
                st = res.get("status")
                if st in ("INSTALLED", "DRIFT"):
                    summary["pushed"] += 1
                elif st == "UNCHANGED":
                    summary["unchanged"] += 1
                elif st == "SYNC_CONFLICT":
                    summary["conflicts"] += 1
                else:
                    summary["failed"] += 1
                summary["details"].append(
                    {"build": bld.name, "peer": peer.name, "status": st, "detail": res.get("detail")}
                )
        return summary

    def get_cluster_parity(self, db_session, refresh_live: bool = True) -> Dict[str, Any]:
        """Collect cluster parity snapshots across consenting HA peers and compute cluster parity report."""
        try:
            from core.ha_parity import compute_cluster_parity
        except ImportError:
            from backend.core.ha_parity import compute_cluster_parity

        ha_peers = (
            db_session.query(PeerRemoteNode)
            .filter(PeerRemoteNode.allow_ha_replication == True)
            .order_by(PeerRemoteNode.id)
            .all()
        )
        peer_entries: List[Dict[str, Any]] = []
        for peer in ha_peers:
            if refresh_live:
                ok, res, err = self._send_rpc_to_node(db_session, peer.id, {"action": "HA_PARITY_SNAPSHOT"})
                if ok and isinstance(res, dict) and res.get("status") == "OK":
                    entry = {
                        "peer_id": peer.id,
                        "peer_name": peer.name,
                        "status": "online",
                        "snapshot": res,
                        "updated_at": datetime.datetime.utcnow().isoformat() + "Z",
                    }
                    self._peer_parity_cache[peer.id] = entry
                    peer_entries.append(entry)
                    continue
            cached = self._peer_parity_cache.get(peer.id)
            if cached:
                peer_entries.append({**cached, "status": peer.status or cached.get("status", "offline")})
            else:
                peer_entries.append(
                    {
                        "peer_id": peer.id,
                        "peer_name": peer.name,
                        "status": peer.status or "offline",
                        "snapshot": None,
                    }
                )
        return compute_cluster_parity(db_session, peer_entries)

    def acquire_remote_lease(self, db_session, node_id: int, service_id: int, resource_path: Optional[str] = None) -> Tuple[bool, Optional[str]]:
        payload = {
            "action": "ACQUIRE_LEASE",
            "service_id": service_id
        }
        if resource_path:
            payload["resource_path"] = resource_path
        success, res, err = self._send_rpc_to_node(db_session, node_id, payload)
        if not success:
            return False, err
        if not res or res.get("status") in ("ERROR", "CONFLICT"):
            return False, res.get("detail", "Failed to acquire remote lease") if res else "Unknown error"
        return True, None

    def send_remote_heartbeat(self, db_session, node_id: int, service_id: int, resource_path: Optional[str] = None) -> Tuple[bool, Optional[str]]:
        payload = {
            "action": "HEARTBEAT",
            "service_id": service_id
        }
        if resource_path:
            payload["resource_path"] = resource_path
        success, res, err = self._send_rpc_to_node(db_session, node_id, payload)
        if not success:
            return False, err
        return True, None

    def release_remote_lease(self, db_session, node_id: int, service_id: int, resource_path: Optional[str] = None) -> Tuple[bool, Optional[str]]:
        payload = {
            "action": "RELEASE_LEASE",
            "service_id": service_id
        }
        if resource_path:
            payload["resource_path"] = resource_path
        success, res, err = self._send_rpc_to_node(db_session, node_id, payload)
        if not success:
            return False, err
        return True, None

    def get_remote_resource_locks(self, db_session, node_id: int, service_id: Optional[int] = None) -> List[Dict[str, Any]]:
        """
        Queries a remote peer node for active publisher resource locks (mountpoints & stream paths).
        Marks `is_own_lease = True` if the lock is held by this node's token.
        """
        node = db_session.get(PeerRemoteNode, node_id) if hasattr(db_session, "get") else db_session.query(PeerRemoteNode).get(node_id)
        if not node:
            logger.warning(f"[PeerManager] get_remote_resource_locks: Remote node ID {node_id} not found in DB")
            return []

        payload: Dict[str, Any] = {"action": "GET_RESOURCE_LOCKS"}
        if service_id is not None:
            payload["service_id"] = service_id

        success, res, err = self._send_rpc_to_node(db_session, node_id, payload)
        if not success:
            logger.warning(f"[PeerManager] get_remote_resource_locks: RPC failed for node {node_id} ({node.name}): {err}")
            return []
        if not res or res.get("status") != "OK":
            logger.warning(f"[PeerManager] get_remote_resource_locks: Node {node_id} ({node.name}) returned status: {res}")
            return []

        locks = res.get("locks", [])
        logger.info(f"[PeerManager] get_remote_resource_locks: Node {node_id} ({node.name}) returned {len(locks)} active locks")
        enriched = []
        for l in locks:
            lock_copy = dict(l)
            is_own = (
                lock_copy.get("owner_type") == "remote_peer" and
                str(lock_copy.get("owner_id")) == str(node.token_id)
            )
            lock_copy["is_own_lease"] = is_own
            lock_copy["peer_node_id"] = node_id
            enriched.append(lock_copy)
        return enriched

peer_manager = PeerManager()
