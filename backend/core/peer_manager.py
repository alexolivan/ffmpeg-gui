import json
import time
import uuid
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

_SELF_SIGNED_LOCK = threading.Lock()
_SELF_SIGNED_ENDPOINTS = set()


def _post_peer_json(endpoint: str, base_url: str, json_body: Dict[str, Any], headers: Dict[str, str], timeout: float):
    base_key = (base_url or "").rstrip("/")
    with _SELF_SIGNED_LOCK:
        skip_verify = base_key in _SELF_SIGNED_ENDPOINTS
    if skip_verify:
        return requests.post(endpoint, json=json_body, headers=headers, timeout=timeout, verify=False)
    try:
        return requests.post(endpoint, json=json_body, headers=headers, timeout=timeout)
    except requests.exceptions.SSLError:
        if base_key:
            with _SELF_SIGNED_LOCK:
                _SELF_SIGNED_ENDPOINTS.add(base_key)
        return requests.post(endpoint, json=json_body, headers=headers, timeout=timeout, verify=False)


_VOTER_ALLOWED_ACTIONS = frozenset(
    {"PING", "HA_ELECTION_VOTE", "HA_ELECTION_STEPDOWN", "HA_ELECTION_STATUS"}
)


def is_ha_member_peer(node: Any) -> bool:
    """Return True if peer is a full HA cluster member (not voter_only)."""
    if not node or not bool(getattr(node, "allow_ha_replication", False)):
        return False
    return str(getattr(node, "node_role", "member") or "member").strip().lower() != "voter_only"


def is_election_voter_peer(node: Any) -> bool:
    """Return True if peer participates in cluster_election quorum voting."""
    if not node:
        return False
    role = str(getattr(node, "node_role", "member") or "member").strip().lower()
    return bool(getattr(node, "allow_ha_replication", False)) or role == "voter_only"


def _ha_member_query_filter():
    return (PeerRemoteNode.allow_ha_replication == True, or_(PeerRemoteNode.node_role == None, PeerRemoteNode.node_role != "voter_only"))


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
        self._election_coordinator: Any = None
        self._witness_beacon_last_probe: Dict[str, float] = {}
        self._witness_probe_lock = threading.Lock()

    def set_election_coordinator(self, coordinator: Any) -> None:
        self._election_coordinator = coordinator

    @staticmethod
    def _build_witness_candidate_urls(
        scheme: str,
        port: int,
        ips: List[str],
        sender_ip: Optional[str] = None,
    ) -> List[str]:
        norm_scheme = "http" if str(scheme or "https").strip().lower() == "http" else "https"
        try:
            norm_port = int(port)
        except (TypeError, ValueError):
            return []
        if norm_port < 1 or norm_port > 65535:
            return []

        import ipaddress
        local_nets = []
        try:
            from core.discovery_beacon import get_advertisable_interfaces
            for iface in get_advertisable_interfaces():
                try:
                    local_nets.append(ipaddress.IPv4Interface(f"{iface['ip']}/{iface['netmask']}").network)
                except Exception:
                    pass
        except Exception:
            pass

        allow_loopback = bool(sender_ip and str(sender_ip).startswith("127."))
        raw_candidates: List[str] = []
        if sender_ip:
            raw_candidates.append(str(sender_ip).strip())
        for ip_item in ips or []:
            if isinstance(ip_item, str) and ip_item.strip():
                raw_candidates.append(ip_item.strip())

        same_subnet: List[str] = []
        other: List[str] = []
        seen = set()
        for ip_str in raw_candidates:
            if ip_str in seen:
                continue
            try:
                ip_obj = ipaddress.IPv4Address(ip_str)
            except ValueError:
                continue
            if ip_obj.is_unspecified or ip_obj.is_multicast:
                continue
            if ip_obj.is_loopback and not allow_loopback:
                continue
            seen.add(ip_str)
            url = f"{norm_scheme}://{ip_str}:{norm_port}"
            if any(ip_obj in net for net in local_nets):
                same_subnet.append(url)
            else:
                other.append(url)
        return same_subnet + other

    def _verify_and_update_witness_endpoint(
        self,
        db_session: Any,
        node: Any,
        candidate_urls: List[str],
        source: str,
        announced_node_id: Optional[str] = None,
    ) -> Tuple[bool, Optional[str]]:
        if str(getattr(node, "node_role", "member") or "member").strip().lower() != "voter_only":
            return False, None

        for url in candidate_urls:
            t0 = time.time()
            ok, res, _err = self._send_encrypted_rpc_direct(
                url,
                node.token_id,
                node.secret_key,
                {"action": "PING"},
                timeout=3,
            )
            if not ok or not isinstance(res, dict):
                continue
            if res.get("status") != "OK":
                continue
            if str(res.get("node_role", "")).strip().lower() != "voter_only":
                continue
            if announced_node_id and str(res.get("ha_node_id") or "") != str(announced_node_id):
                continue

            latency_ms = int((time.time() - t0) * 1000)
            old_url = node.base_url
            changed = url != old_url
            node.base_url = url
            node.status = "online"
            node.latency_ms = latency_ms
            node.last_seen = datetime.datetime.utcnow()
            node.last_error = None
            node.cached_services_json = []
            db_session.commit()

            if changed:
                logger.info(
                    "Updated voter_only witness '%s' endpoint (%s): %s -> %s",
                    node.name,
                    source,
                    old_url,
                    url,
                )
                try:
                    try:
                        from core.audit_logger import audit_logger
                    except ImportError:
                        from backend.core.audit_logger import audit_logger
                    audit_logger.log(
                        action="HA_WITNESS_ENDPOINT_UPDATED",
                        target_type="system",
                        target_id=str(node.id),
                        target_name=node.name,
                        details=f"Witness '{node.name}' endpoint updated via {source}: {old_url} -> {url}",
                        structured_diff={"source": source, "old_base_url": old_url, "new_base_url": url},
                        channel="system",
                        username="ha-monitor",
                    )
                except Exception as audit_err:
                    logger.debug("Witness endpoint audit log failed softly: %s", audit_err)
            return changed, url

        return False, None

    def handle_quorator_beacon(
        self,
        db_session: Any,
        payload: Dict[str, Any],
        sender_ip: str,
        cooldown_seconds: float = 8.0,
    ) -> List[Dict[str, Any]]:
        """Process an inbound UDP beacon from ffmpeg-gui-quorator and verify matching voter_only peers via encrypted PING."""
        if not isinstance(payload, dict) or payload.get("app") != "ffmpeg-gui-quorator":
            return []
        token_ids = payload.get("token_ids")
        if not isinstance(token_ids, list) or not token_ids:
            return []

        clean_tokens = [str(t).strip() for t in token_ids if isinstance(t, str) and t.strip()]
        if not clean_tokens:
            return []

        candidate_urls = self._build_witness_candidate_urls(
            scheme=payload.get("scheme", "https"),
            port=payload.get("port", 9443),
            ips=payload.get("ips") if isinstance(payload.get("ips"), list) else [],
            sender_ip=sender_ip,
        )
        if not candidate_urls:
            return []

        announced_node_id = str(payload.get("node_id") or "").strip() or None
        nodes = (
            db_session.query(PeerRemoteNode)
            .filter(PeerRemoteNode.node_role == "voter_only", PeerRemoteNode.token_id.in_(clean_tokens))
            .all()
        )
        if not nodes:
            return []

        now = time.monotonic()
        results: List[Dict[str, Any]] = []
        for node in nodes:
            if node.status == "online" and node.base_url in candidate_urls:
                continue
            with self._witness_probe_lock:
                last_probe = self._witness_beacon_last_probe.get(node.token_id, 0.0)
                if last_probe > 0.0 and (now - last_probe) < cooldown_seconds:
                    continue
                self._witness_beacon_last_probe[node.token_id] = now

            updated, new_url = self._verify_and_update_witness_endpoint(
                db_session=db_session,
                node=node,
                candidate_urls=candidate_urls,
                source="udp_beacon",
                announced_node_id=announced_node_id,
            )
            if new_url:
                results.append({"node_id": node.id, "updated": updated, "base_url": new_url})
        return results

    def handle_witness_announce(
        self,
        db_session: Any,
        token_id: Optional[str],
        encrypted_pkg: Dict[str, Any],
        client_ip: Optional[str] = None,
    ) -> Tuple[int, Dict[str, Any]]:
        """Handle encrypted unicast HA_WITNESS_ANNOUNCE from a voter_only Quorator witness."""
        clean_token_id = str(token_id or "").strip()
        if not clean_token_id:
            return 400, {"detail": "Missing X-Peer-Key-ID header"}

        node = (
            db_session.query(PeerRemoteNode)
            .filter(PeerRemoteNode.token_id == clean_token_id, PeerRemoteNode.node_role == "voter_only")
            .first()
        )
        if not node:
            return 401, {"detail": "Unknown voter_only witness token"}

        try:
            req = PeerCrypto.decrypt_payload(encrypted_pkg, node.secret_key)
        except Exception as exc:
            return 401, {"detail": f"Decryption / Authentication failed: {exc}"}

        if req.get("action") != "HA_WITNESS_ANNOUNCE":
            return 403, {"detail": "Expected HA_WITNESS_ANNOUNCE action"}

        candidate_urls = self._build_witness_candidate_urls(
            scheme=req.get("scheme", "https"),
            port=req.get("port", 9443),
            ips=req.get("ips") if isinstance(req.get("ips"), list) else [],
            sender_ip=client_ip,
        )
        if not candidate_urls:
            return 400, {"detail": "No valid candidate witness endpoints"}

        updated, verified_url = self._verify_and_update_witness_endpoint(
            db_session=db_session,
            node=node,
            candidate_urls=candidate_urls,
            source="unicast_announce",
            announced_node_id=str(req.get("node_id") or "").strip() or None,
        )
        if not verified_url:
            return 502, {"detail": "Failed to verify announced witness endpoint via encrypted PING"}

        enc_res = PeerCrypto.encrypt_payload(
            {"status": "OK", "updated": updated, "base_url": verified_url},
            node.secret_key,
        )
        return 200, enc_res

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
        inbound_role = str(getattr(inbound_key, "node_role", "member") or "member").strip().lower()
        is_voter_only = inbound_role == "voter_only"
        if is_voter_only and action not in _VOTER_ALLOWED_ACTIONS:
            return 403, {"detail": "Action not allowed for voter_only peer role"}

        ha_replicated_consented = bool(getattr(inbound_key, "allow_ha_replication", False)) and not is_voter_only
        ha_ssl_consented = bool(ha_replicated_consented and getattr(inbound_key, "ha_ssl_sync_enabled", False))
        ha_election_consented = bool(getattr(inbound_key, "allow_ha_replication", False)) or is_voter_only
        if process_manager is not None:
            self._process_manager_ref = process_manager

        res_payload: Dict[str, Any] = {}
        pending_pm_op: Optional[Dict[str, Any]] = None
        defer_pm_effects = bool(kwargs.pop("defer_pm_effects", False))
        req_client_ip = kwargs.get("client_ip")
        ha_mgr = kwargs.get("ha_manager")

        if action == "PING":
            try:
                from core.ha_replication import get_local_ha_node_info, get_local_ha_weight
            except ImportError:
                from backend.core.ha_replication import get_local_ha_node_info, get_local_ha_weight
            local_node_id, _ = get_local_ha_node_info(db_session)
            local_weight = get_local_ha_weight(db_session)
            res_payload = {
                "status": "OK",
                "protocol_version": 2,
                "ha_node_id": local_node_id,
                "ha_weight": local_weight,
                "node_role": "member",
            }

        elif action in ("HA_ELECTION_VOTE", "HA_ELECTION_STEPDOWN", "HA_ELECTION_STATUS"):
            if not ha_election_consented:
                return 403, {"detail": "HA election consent not enabled for this inbound key"}
            coord = self._election_coordinator
            if coord is None:
                try:
                    from core.ha_election import ha_election_coordinator
                    coord = ha_election_coordinator
                except ImportError:
                    from backend.core.ha_election import ha_election_coordinator
                    coord = ha_election_coordinator
            try:
                from core.ha_replication import get_local_ha_node_info
            except ImportError:
                from backend.core.ha_replication import get_local_ha_node_info
            local_node_id, _ = get_local_ha_node_info(db_session)
            if action == "HA_ELECTION_VOTE":
                res_payload = coord.handle_vote_request(req, local_node_id=local_node_id, local_role="member")
            elif action == "HA_ELECTION_STEPDOWN":
                res_payload = coord.handle_stepdown_request(req)
            else:
                res_payload = coord.get_voter_status(local_node_id=local_node_id, local_role="member")

        elif action == "DISCOVER_SERVICES":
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

        elif action in (
            "HA_LOCK_ACQUIRE",
            "HA_LOCK_RENEW",
            "HA_LOCK_RELEASE",
            "HA_PREFLIGHT_CHECK",
            "HA_SYNC_PUSH",
            "HA_SYNC_PULL",
            "HA_SERVICE_DELETE",
            "HA_RUNTIME_STATE_SYNC",
            "HA_SERVICE_RESTART",
        ):
            if not ha_replicated_consented:
                return 403, {"detail": "HA replication consent not enabled for this inbound key"}
            try:
                from core.ha_replication import (
                    apply_inbound_ha_service_delete,
                    apply_inbound_ha_service_sync,
                    apply_inbound_runtime_state_sync,
                    handle_inbound_ha_lock_acquire,
                    handle_inbound_ha_lock_release,
                    handle_inbound_ha_lock_renew,
                    handle_inbound_preflight,
                    serialize_ha_service_payload,
                )
                from database.models import HADeletedTombstone
            except ImportError:
                from backend.core.ha_replication import (
                    apply_inbound_ha_service_delete,
                    apply_inbound_ha_service_sync,
                    apply_inbound_runtime_state_sync,
                    handle_inbound_ha_lock_acquire,
                    handle_inbound_ha_lock_release,
                    handle_inbound_ha_lock_renew,
                    handle_inbound_preflight,
                    serialize_ha_service_payload,
                )
                from backend.database.models import HADeletedTombstone

            peer_label = inbound_key.alias or token_id
            if action == "HA_LOCK_ACQUIRE":
                res_payload = {"status": "OK", **handle_inbound_ha_lock_acquire(db_session, req)}
            elif action == "HA_LOCK_RENEW":
                res_payload = {"status": "OK", **handle_inbound_ha_lock_renew(db_session, req)}
            elif action == "HA_LOCK_RELEASE":
                res_payload = {"status": "OK", **handle_inbound_ha_lock_release(db_session, req)}
            elif action == "HA_PREFLIGHT_CHECK":
                res_payload = handle_inbound_preflight(db_session, req.get("service") or req)
            elif action == "HA_SYNC_PUSH":
                res = apply_inbound_ha_service_sync(
                    db_session,
                    req.get("service") or req,
                    source_peer_name=peer_label,
                    source_ip=req_client_ip,
                )
                res_payload = {"status": res.get("status", "OK"), **res}
            elif action == "HA_SYNC_PULL":
                target_uuid = str(req.get("ha_uuid") or "").strip()
                if target_uuid:
                    tomb = (
                        db_session.query(HADeletedTombstone)
                        .filter(HADeletedTombstone.ha_uuid == target_uuid)
                        .first()
                    )
                    svc = db_session.query(Service).filter(Service.ha_uuid == target_uuid).first()
                    if tomb and (not svc or int(tomb.deleted_revision or 0) >= int(svc.ha_revision or 0)):
                        res_payload = {
                            "status": "TOMBSTONED",
                            "ha_uuid": target_uuid,
                            "deleted_revision": int(tomb.deleted_revision or 1),
                            "deleted_by_node": tomb.deleted_by_node,
                        }
                    elif not svc:
                        res_payload = {"status": "NOT_FOUND", "ha_uuid": target_uuid}
                    else:
                        pull_payload = serialize_ha_service_payload(db_session, svc, strict=False)
                        if (svc.ha_sync_state or "synced") == "synced" and svc.ha_config_hash != pull_payload["ha_config_hash"]:
                            svc.ha_config_hash = pull_payload["ha_config_hash"]
                            db_session.commit()
                        res_payload = {
                            "status": "OK",
                            "service": pull_payload,
                        }
                else:
                    all_ha = db_session.query(Service).filter(Service.ha_enabled == True).order_by(Service.id).all()
                    all_tombs = db_session.query(HADeletedTombstone).order_by(HADeletedTombstone.ha_uuid).all()
                    serialized_list = []
                    dirty_hash = False
                    for s in all_ha:
                        p = serialize_ha_service_payload(db_session, s, strict=False)
                        if (s.ha_sync_state or "synced") == "synced" and s.ha_config_hash != p["ha_config_hash"]:
                            s.ha_config_hash = p["ha_config_hash"]
                            dirty_hash = True
                        serialized_list.append(p)
                    if dirty_hash:
                        db_session.commit()
                    res_payload = {
                        "status": "OK",
                        "services": serialized_list,
                        "tombstones": [
                            {
                                "ha_uuid": t.ha_uuid,
                                "deleted_revision": int(t.deleted_revision or 1),
                                "deleted_by_node": t.deleted_by_node,
                            }
                            for t in all_tombs
                        ],
                    }
            elif action == "HA_SERVICE_DELETE":
                target_uuid = str(req.get("ha_uuid") or "").strip()
                del_rev = int(req.get("deleted_revision") or 1)
                del_by = req.get("deleted_by_node")
                svc = db_session.query(Service).filter(Service.ha_uuid == target_uuid).first() if target_uuid else None
                if svc and svc.status == "running" and process_manager is not None:
                    pending_pm_op = {
                        "op": "delete_after_stop",
                        "service_id": svc.id,
                        "ha_uuid": target_uuid,
                        "deleted_revision": del_rev,
                        "deleted_by_node": del_by,
                        "peer_label": peer_label,
                        "source_ip": req_client_ip,
                    }
                    res_payload = {"status": "PENDING_STOP", "ha_uuid": target_uuid}
                else:
                    res = apply_inbound_ha_service_delete(
                        db_session,
                        target_uuid,
                        del_rev,
                        del_by,
                        source_peer_name=peer_label,
                        source_ip=req_client_ip,
                    )
                    res_payload = {"status": res.get("status", "OK"), **res}
            elif action == "HA_RUNTIME_STATE_SYNC":
                res = apply_inbound_runtime_state_sync(
                    db_session,
                    req,
                    source_peer_name=peer_label,
                    source_ip=req_client_ip,
                )
                res_payload = {"status": res.get("status", "OK"), **res}
                if process_manager is not None and res.get("service_id") and (
                    res.get("fallback_target") or res.get("ha_desired_running_changed")
                ):
                    pending_pm_op = {
                        "op": "runtime_sync_apply",
                        "service_id": res["service_id"],
                        "fallback_target": res.get("fallback_target"),
                        "ha_desired_running_changed": bool(res.get("ha_desired_running_changed")),
                    }
            elif action == "HA_SERVICE_RESTART":
                target_uuid = str(req.get("ha_uuid") or "").strip()
                svc = db_session.query(Service).filter(Service.ha_uuid == target_uuid).first() if target_uuid else None
                if not svc:
                    res_payload = {"status": "NOT_FOUND", "ok": False, "ha_uuid": target_uuid}
                elif svc.status != "running":
                    res_payload = {
                        "status": "SKIPPED_STANDBY",
                        "ok": True,
                        "service_id": svc.id,
                        "ha_uuid": target_uuid,
                        "service_status": svc.status,
                    }
                elif process_manager is None:
                    res_payload = {"status": "ERROR", "ok": False, "detail": "ProcessManager unavailable"}
                else:
                    pending_pm_op = {
                        "op": "rolling_restart_node",
                        "service_id": svc.id,
                        "ha_uuid": target_uuid,
                        "mode": str(req.get("mode") or "auto").lower(),
                    }
                    res_payload = {"status": "PENDING_RESTART", "ok": True, "service_id": svc.id}

        else:
            res_payload = {"status": "ERROR", "detail": f"Unknown action: {action}"}

        if pending_pm_op and not defer_pm_effects:
            try:
                asyncio.get_running_loop()
                has_loop = True
            except RuntimeError:
                has_loop = False
            if not has_loop:
                res_payload = asyncio.run(
                    self._execute_pm_op(db_session, process_manager, ha_mgr, pending_pm_op, res_payload)
                )
            else:
                # Caller is inside an event loop using sync signature; schedule best-effort background task
                asyncio.get_running_loop().create_task(
                    self._execute_pm_op(db_session, process_manager, ha_mgr, pending_pm_op, res_payload)
                )

        if defer_pm_effects:
            return 200, {
                "__deferred_pm_op__": pending_pm_op,
                "__res_payload__": res_payload,
                "__secret_key__": inbound_key.secret_key,
            }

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
        if not is_ha_member_peer(node) or not getattr(node, "ha_ssl_sync_enabled", False):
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

        is_voter = str(getattr(node, "node_role", "member") or "member").strip().lower() == "voter_only"
        prev_status = str(getattr(node, "status", "") or "").strip().lower()
        req_payload = (
            {"action": "PING"}
            if is_voter
            else {"action": "DISCOVER_SERVICES", "known_version": node.catalog_version or 0}
        )
        try:
            enc_pkg = PeerCrypto.encrypt_payload(req_payload, node.secret_key)
            endpoint = f"{node.base_url.rstrip('/')}/api/peer-federation/v1/rpc"
            headers = {
                "X-Peer-Key-ID": node.token_id,
                "Content-Type": "application/json"
            }
            
            t0 = time.time()
            resp = _post_peer_json(endpoint, node.base_url, enc_pkg, headers, timeout=5)
            latency_ms = int((time.time() - t0) * 1000)
            
            if resp.status_code != 200:
                node.status = "offline"
                node.last_error = f"HTTP {resp.status_code}: {resp.text[:100]}"
                db_session.commit()
                if is_voter and prev_status == "online":
                    try:
                        from core.audit_logger import audit_logger
                    except ImportError:
                        from backend.core.audit_logger import audit_logger
                    audit_logger.log(
                        action="HA_WITNESS_OFFLINE",
                        target_type="system",
                        target_id=str(node.id),
                        target_name=node.name,
                        channel="system",
                        details=f"Quorum witness '{node.name}' went offline ({node.last_error}).",
                    )
                return False, node.last_error

            dec_res = PeerCrypto.decrypt_payload(resp.json(), node.secret_key)
            node.status = "online"
            node.latency_ms = latency_ms
            node.last_seen = datetime.datetime.utcnow()
            node.last_error = None

            if is_voter:
                node.cached_services_json = []
                db_session.commit()
                if prev_status in ("offline", "error"):
                    try:
                        from core.audit_logger import audit_logger
                    except ImportError:
                        from backend.core.audit_logger import audit_logger
                    audit_logger.log(
                        action="HA_WITNESS_ONLINE",
                        target_type="system",
                        target_id=str(node.id),
                        target_name=node.name,
                        channel="system",
                        details=f"Quorum witness '{node.name}' is back online ({node.base_url}, {latency_ms}ms).",
                    )
                return True, None

            if dec_res.get("status") == "CHANGED":
                node.cached_services_json = dec_res.get("services", [])
                node.catalog_version = dec_res.get("version", 0)

            db_session.commit()
            try:
                self._reconcile_ssl_on_peer_sync(db_session, node, dec_res)
            except Exception as ssl_sync_err:
                logger.warning(f"Peer SSL catch-up sync error for node {node.id}: {ssl_sync_err}")
            if is_ha_member_peer(node) and isinstance(dec_res.get("ha_parity"), dict):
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
                try:
                    self._reconcile_ha_services_on_peer_sync(db_session, node, dec_res["ha_parity"])
                except Exception as ha_svc_sync_err:
                    try:
                        db_session.rollback()
                    except Exception:
                        pass
                    logger.warning(f"Peer HA service catch-up error for node {node.id}: {ha_svc_sync_err}")
            return True, None

        except Exception as e:
            node.status = "offline"
            node.last_error = str(e)
            db_session.commit()
            if is_voter and prev_status == "online":
                try:
                    from core.audit_logger import audit_logger
                except ImportError:
                    from backend.core.audit_logger import audit_logger
                audit_logger.log(
                    action="HA_WITNESS_OFFLINE",
                    target_type="system",
                    target_id=str(node.id),
                    target_name=node.name,
                    channel="system",
                    details=f"Quorum witness '{node.name}' went offline ({node.last_error}).",
                )
            return False, str(e)

    def sync_all_remote_nodes(self, db_session) -> None:
        nodes = db_session.query(PeerRemoteNode).all()
        for node in nodes:
            try:
                self.sync_remote_node(node.id, db_session)
            except Exception as e:
                logger.error(f"Error syncing peer node {node.name} (ID: {node.id}): {e}")

    def _send_rpc_to_node(self, db_session, node_id: int, payload: Dict[str, Any], timeout: float = 5) -> Tuple[bool, Optional[Dict[str, Any]], Optional[str]]:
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
            resp = _post_peer_json(endpoint, base_url, enc_pkg, headers, timeout=timeout)
            if resp.status_code not in (200, 409):
                return False, None, f"HTTP {resp.status_code}: {resp.text[:100]}"
            dec_res = PeerCrypto.decrypt_payload(resp.json(), secret_key)
            return True, dec_res, None
        except Exception as e:
            return False, None, str(e)

    def send_election_vote(self, db_session, peer_id: int, payload: Dict[str, Any], timeout: float = 1.5) -> Tuple[bool, Optional[Dict[str, Any]], Optional[str]]:
        return self._send_rpc_to_node(db_session, peer_id, {"action": "HA_ELECTION_VOTE", **payload}, timeout=timeout)

    def send_election_stepdown(self, db_session, peer_id: int, payload: Dict[str, Any], timeout: float = 2.0) -> Tuple[bool, Optional[Dict[str, Any]], Optional[str]]:
        return self._send_rpc_to_node(db_session, peer_id, {"action": "HA_ELECTION_STEPDOWN", **payload}, timeout=timeout)

    def get_peer_election_status(self, db_session, peer_id: int, timeout: float = 2.0) -> Tuple[bool, Optional[Dict[str, Any]], Optional[str]]:
        return self._send_rpc_to_node(db_session, peer_id, {"action": "HA_ELECTION_STATUS"}, timeout=timeout)

    def _reconcile_ha_builds_on_peer_sync(
        self,
        db_session,
        node: PeerRemoteNode,
        remote_parity: Dict[str, Any],
    ) -> None:
        """Pull missing or newer HA Forge recipes from an online consented HA peer."""
        if not is_ha_member_peer(node):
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
            .filter(*_ha_member_query_filter())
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
            .filter(*_ha_member_query_filter())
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

    # ------------------------------------------------------------------
    # HA-2B Async RPC Execution, Catch-up Reconciliation & Orchestration
    # ------------------------------------------------------------------

    @staticmethod
    def _send_encrypted_rpc_direct(
        base_url: str,
        token_id: str,
        secret_key: str,
        payload: Dict[str, Any],
        timeout: int = 8,
    ) -> Tuple[bool, Optional[Dict[str, Any]], Optional[str]]:
        try:
            enc_pkg = PeerCrypto.encrypt_payload(payload, secret_key)
            endpoint = f"{base_url.rstrip('/')}/api/peer-federation/v1/rpc"
            headers = {
                "X-Peer-Key-ID": token_id,
                "Content-Type": "application/json",
            }
            resp = _post_peer_json(endpoint, base_url, enc_pkg, headers, timeout=timeout)
            if resp.status_code != 200:
                return False, None, f"HTTP {resp.status_code}: {resp.text[:200]}"
            dec_res = PeerCrypto.decrypt_payload(resp.json(), secret_key)
            return True, dec_res, None
        except Exception as exc:
            return False, None, str(exc)

    async def _execute_pm_op(
        self,
        db_session,
        process_manager,
        ha_manager,
        op: Optional[Dict[str, Any]],
        res_payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        if not op:
            return res_payload
        kind = op.get("op")
        if kind == "delete_after_stop":
            svc_id = op["service_id"]
            if process_manager is not None:
                try:
                    res = process_manager.stop_process(svc_id, stop_origin="manual")
                    if asyncio.iscoroutine(res):
                        await res
                except Exception as stop_err:
                    logger.warning(f"HA_SERVICE_DELETE stop error on service {svc_id}: {stop_err}")
            try:
                from core.ha_replication import apply_inbound_ha_service_delete
            except ImportError:
                from backend.core.ha_replication import apply_inbound_ha_service_delete
            del_res = apply_inbound_ha_service_delete(
                db_session,
                op["ha_uuid"],
                op["deleted_revision"],
                op.get("deleted_by_node"),
                source_peer_name=op.get("peer_label") or "peer",
                source_ip=op.get("source_ip"),
            )
            return {"status": del_res.get("status", "OK"), **del_res}

        if kind == "runtime_sync_apply":
            svc_id = op["service_id"]
            svc = db_session.query(Service).get(svc_id)
            if not svc:
                return res_payload
            if op.get("fallback_target") and svc.status == "running" and process_manager is not None:
                if hasattr(process_manager, "switch_service_input"):
                    try:
                        await process_manager.switch_service_input(
                            svc_id,
                            op["fallback_target"],
                            reason="ha_runtime_sync",
                            confirm_while_alarm=True,
                            db_session=db_session,
                        )
                    except Exception as sw_err:
                        logger.warning(f"HA_RUNTIME_STATE_SYNC switch_service_input failed on {svc_id}: {sw_err}")
            if op.get("ha_desired_running_changed") and process_manager is not None:
                desired = bool(getattr(svc, "ha_desired_running", True))
                try:
                    if not desired and svc.status in ("running", "restarting", "starting"):
                        await process_manager.stop_process(svc_id, stop_origin="manual")
                    elif desired and ha_manager is not None and svc.status not in ("running", "restarting", "starting"):
                        allowed, _ = ha_manager.can_service_start(svc)
                        if allowed:
                            await process_manager.start_process(svc_id, is_restart=False)
                except Exception as arm_err:
                    logger.warning(f"HA_RUNTIME_STATE_SYNC arm apply error on {svc_id}: {arm_err}")
            return res_payload

        if kind == "rolling_restart_node":
            svc_id = op["service_id"]
            svc = db_session.query(Service).get(svc_id)
            if not svc:
                return {"status": "NOT_FOUND", "ok": False, "service_id": svc_id}
            if svc.status != "running":
                return {"status": "SKIPPED_STANDBY", "ok": True, "service_id": svc_id, "service_status": svc.status}
            req_mode = str(op.get("mode") or "auto").lower()
            try:
                pcm = svc.pending_change_mode
            except Exception:
                pcm = "restart"
            should_reload = (
                req_mode == "reload"
                or (req_mode == "auto" and pcm == "reload")
            )
            try:
                if should_reload and hasattr(process_manager, "reload_process"):
                    await process_manager.reload_process(svc_id)
                    action_taken = "reload"
                else:
                    await process_manager.restart_process(svc_id)
                    action_taken = "restart"
                await asyncio.sleep(0.5)
                db_session.expire(svc)
                svc = db_session.query(Service).get(svc_id)
                alive = bool(svc and svc.status == "running")
                if not alive:
                    return {
                        "status": "FAILED",
                        "ok": False,
                        "service_id": svc_id,
                        "action_taken": action_taken,
                        "service_status": svc.status if svc else "missing",
                        "detail": f"Service entered '{svc.status if svc else 'missing'}' instead of 'running' after {action_taken}.",
                    }
                return {
                    "status": "OK",
                    "ok": True,
                    "service_id": svc_id,
                    "action_taken": action_taken,
                    "service_status": svc.status,
                }
            except Exception as rr_err:
                return {"status": "FAILED", "ok": False, "service_id": svc_id, "detail": str(rr_err)}

        return res_payload

    async def handle_inbound_rpc_async(
        self,
        token_id=None,
        encrypted_pkg=None,
        db_session=None,
        process_manager=None,
        ha_manager=None,
        client_ip: Optional[str] = None,
    ) -> Tuple[int, Dict[str, Any]]:
        """Async variant of handle_inbound_rpc that awaits ProcessManager effects on the active loop."""
        if process_manager is not None:
            self._process_manager_ref = process_manager
        try:
            self._main_loop = asyncio.get_running_loop()
        except RuntimeError:
            pass

        status_code, data = self.handle_inbound_rpc(
            token_id=token_id,
            encrypted_pkg=encrypted_pkg,
            db_session=db_session,
            process_manager=process_manager,
            ha_manager=ha_manager,
            client_ip=client_ip,
            defer_pm_effects=True,
        )
        if status_code != 200 or "__deferred_pm_op__" not in data:
            return status_code, data

        pending_op = data["__deferred_pm_op__"]
        res_payload = data["__res_payload__"]
        secret_key = data["__secret_key__"]
        if pending_op:
            res_payload = await self._execute_pm_op(db_session, process_manager, ha_manager, pending_op, res_payload)

        encrypted_res = PeerCrypto.encrypt_payload(res_payload, secret_key)
        return 200, encrypted_res

    def _reconcile_ha_services_on_peer_sync(
        self,
        db_session,
        node: PeerRemoteNode,
        remote_parity: Dict[str, Any],
    ) -> None:
        """Catch-up reconciliation of HA services & tombstones after a peer comes online."""
        if not is_ha_member_peer(node):
            return
        try:
            from core.ha_replication import (
                apply_inbound_ha_service_delete,
                apply_inbound_ha_service_sync,
                ensure_ha_tombstone,
                serialize_ha_service_payload,
            )
            from database.models import HADeletedTombstone
        except ImportError:
            from backend.core.ha_replication import (
                apply_inbound_ha_service_delete,
                apply_inbound_ha_service_sync,
                ensure_ha_tombstone,
                serialize_ha_service_payload,
            )
            from backend.database.models import HADeletedTombstone

        remote_tombs = {
            t.get("ha_uuid"): t
            for t in (remote_parity.get("ha_tombstones") or [])
            if t.get("ha_uuid")
        }
        remote_services = {
            s.get("ha_uuid"): s
            for s in (remote_parity.get("ha_services") or [])
            if s.get("ha_uuid")
        }

        local_services = {
            s.ha_uuid: s
            for s in db_session.query(Service).filter(Service.ha_enabled == True).all()
            if s.ha_uuid
        }
        local_tombs = {
            t.ha_uuid: t
            for t in db_session.query(HADeletedTombstone).all()
            if t.ha_uuid
        }

        # 1. Apply remote tombstones locally
        for t_uuid, rt in remote_tombs.items():
            rt_rev = int(rt.get("deleted_revision") or 1)
            local_svc = local_services.get(t_uuid)
            local_tomb = local_tombs.get(t_uuid)
            if local_svc and rt_rev >= int(local_svc.ha_revision or 0):
                pm = getattr(self, "_process_manager_ref", None)
                loop = getattr(self, "_main_loop", None)
                if local_svc.status == "running" and pm is not None and loop is not None and loop.is_running():
                    try:
                        fut = asyncio.run_coroutine_threadsafe(pm.stop_process(local_svc.id, stop_origin="manual"), loop)
                        fut.result(timeout=8)
                    except Exception as stop_err:
                        logger.warning(f"Catch-up tombstone stop failed on service {local_svc.id}: {stop_err}")
                apply_inbound_ha_service_delete(
                    db_session,
                    t_uuid,
                    rt_rev,
                    rt.get("deleted_by_node"),
                    source_peer_name=node.name,
                )
                local_services.pop(t_uuid, None)
                local_tombs[t_uuid] = ensure_ha_tombstone(db_session, t_uuid, rt_rev, rt.get("deleted_by_node"))
            elif not local_tomb or int(local_tomb.deleted_revision or 0) < rt_rev:
                local_tombs[t_uuid] = ensure_ha_tombstone(db_session, t_uuid, rt_rev, rt.get("deleted_by_node"))
                db_session.commit()

        # 2. Propagate local tombstones to peer if peer still hosts the deleted service
        for t_uuid, lt in local_tombs.items():
            if t_uuid in remote_services:
                rsvc = remote_services[t_uuid]
                if int(lt.deleted_revision or 0) >= int(rsvc.get("ha_revision") or 0):
                    self._send_rpc_to_node(
                        db_session,
                        node.id,
                        {
                            "action": "HA_SERVICE_DELETE",
                            "ha_uuid": t_uuid,
                            "deleted_revision": int(lt.deleted_revision or 1),
                            "deleted_by_node": lt.deleted_by_node,
                        },
                    )
                    remote_services.pop(t_uuid, None)

        # 3. Pull missing/newer services from peer
        for suuid, rmeta in remote_services.items():
            r_rev = int(rmeta.get("ha_revision") or 1)
            local_tomb = local_tombs.get(suuid)
            if local_tomb and int(local_tomb.deleted_revision or 0) >= r_rev:
                continue
            local_svc = local_services.get(suuid)
            local_rev = int(local_svc.ha_revision or 0) if local_svc else 0
            remote_hash = rmeta.get("ha_config_hash")
            same_rev_diff = (
                local_svc is not None
                and r_rev == local_rev
                and remote_hash
                and local_svc.ha_config_hash
                and remote_hash != local_svc.ha_config_hash
            )
            if same_rev_diff:
                fresh_local_hash = local_svc.ha_config_hash
                try:
                    fresh_local_hash = serialize_ha_service_payload(db_session, local_svc, strict=False)["ha_config_hash"]
                except Exception:
                    pass
                if fresh_local_hash == remote_hash:
                    local_svc.ha_config_hash = fresh_local_hash
                    local_svc.ha_sync_state = "synced"
                    local_svc.ha_sync_error = None
                    db_session.commit()
                    continue
                if local_svc.ha_sync_state == "sync_conflict":
                    continue
            should_pull = (local_svc is None) or (r_rev > local_rev) or same_rev_diff
            if should_pull:
                ok, pull_res, _ = self._send_rpc_to_node(
                    db_session,
                    node.id,
                    {"action": "HA_SYNC_PULL", "ha_uuid": suuid},
                )
                if ok and isinstance(pull_res, dict) and pull_res.get("status") == "OK" and isinstance(pull_res.get("service"), dict):
                    apply_inbound_ha_service_sync(
                        db_session,
                        pull_res["service"],
                        source_peer_name=node.name,
                    )

        # 4. Push missing/newer local HA services to peer
        for suuid, lsvc in list(local_services.items()):
            l_rev = int(lsvc.ha_revision or 1)
            rt = remote_tombs.get(suuid)
            if rt and int(rt.get("deleted_revision") or 0) >= l_rev:
                continue
            rmeta = remote_services.get(suuid)
            if rmeta is None or l_rev > int(rmeta.get("ha_revision") or 0):
                try:
                    payload = serialize_ha_service_payload(db_session, lsvc, strict=False)
                except Exception as ser_err:
                    logger.warning(f"Skipping HA push catch-up for service {lsvc.id}: {ser_err}")
                    continue
                if (lsvc.ha_sync_state or "synced") == "synced" and lsvc.ha_config_hash != payload["ha_config_hash"]:
                    lsvc.ha_config_hash = payload["ha_config_hash"]
                    db_session.commit()
                self._send_rpc_to_node(
                    db_session,
                    node.id,
                    {"action": "HA_SYNC_PUSH", "service": payload},
                )

    def acquire_ha_edit_lock(
        self,
        db_session,
        service_id: int,
        actor: str = "operator",
        allow_degraded: bool = True,
    ) -> Dict[str, Any]:
        """Acquire a cluster-wide distributed edit lock before editing an HA service."""
        try:
            from core.ha_replication import (
                evaluate_lock_consensus,
                get_local_ha_node_info,
                handle_inbound_ha_lock_acquire,
                handle_inbound_ha_lock_release,
            )
        except ImportError:
            from backend.core.ha_replication import (
                evaluate_lock_consensus,
                get_local_ha_node_info,
                handle_inbound_ha_lock_acquire,
                handle_inbound_ha_lock_release,
            )

        svc = db_session.query(Service).get(service_id)
        if not svc or not getattr(svc, "ha_enabled", False) or not svc.ha_uuid:
            return {"status": "NOT_HA", "granted": True, "zero_peer_bypass": True}

        local_node_id, local_node_name = get_local_ha_node_info(db_session)
        lock_token = str(uuid.uuid4())
        lock_req = {
            "ha_uuid": svc.ha_uuid,
            "holder_node_id": local_node_id,
            "holder_node_name": local_node_name,
            "holder_actor": actor or "operator",
            "lock_token": lock_token,
            "base_revision": int(svc.ha_revision or 0),
            "degraded_mode": False,
        }

        local_res = handle_inbound_ha_lock_acquire(db_session, lock_req)
        if not local_res.get("granted"):
            return {
                "status": "REJECTED",
                "granted": False,
                "code": local_res.get("code", "HA_EDIT_LOCKED"),
                "lock": local_res.get("lock"),
                "message": local_res.get("message"),
            }

        lock_token = local_res["lock"]["lock_token"]
        lock_req["lock_token"] = lock_token

        ha_peers = (
            db_session.query(PeerRemoteNode)
            .filter(*_ha_member_query_filter())
            .order_by(PeerRemoteNode.id)
            .all()
        )
        peer_results: List[Dict[str, Any]] = []
        granted_peer_ids: List[int] = []
        for peer in ha_peers:
            ok, rpc_res, rpc_err = self._send_rpc_to_node(
                db_session,
                peer.id,
                {"action": "HA_LOCK_ACQUIRE", **lock_req},
            )
            if not ok or not isinstance(rpc_res, dict):
                peer_results.append({"peer_id": peer.id, "peer_name": peer.name, "granted": False, "error": rpc_err})
            elif rpc_res.get("granted"):
                peer_results.append({"peer_id": peer.id, "peer_name": peer.name, "granted": True})
                granted_peer_ids.append(peer.id)
            else:
                peer_results.append(
                    {
                        "peer_id": peer.id,
                        "peer_name": peer.name,
                        "granted": False,
                        "code": rpc_res.get("code", "HA_EDIT_LOCKED"),
                        "lock": rpc_res.get("lock"),
                        "message": rpc_res.get("message"),
                    }
                )

        consensus = evaluate_lock_consensus(ha_peers, peer_results, allow_degraded=allow_degraded)
        if not consensus["allowed"]:
            # Rollback acquired peer locks + local lock
            for pid in granted_peer_ids:
                self._send_rpc_to_node(
                    db_session,
                    pid,
                    {"action": "HA_LOCK_RELEASE", "ha_uuid": svc.ha_uuid, "lock_token": lock_token},
                )
            handle_inbound_ha_lock_release(db_session, {"ha_uuid": svc.ha_uuid, "lock_token": lock_token, "force": True})
            conflict = consensus.get("conflict") or {}
            return {
                "status": "REJECTED",
                "granted": False,
                "code": conflict.get("code", "HA_EDIT_LOCKED"),
                "lock": conflict.get("lock"),
                "message": conflict.get("message") or "Failed to acquire HA edit lock quorum.",
                "consensus": consensus,
            }

        if consensus.get("degraded_mode"):
            try:
                from database.models import HAEditLock
            except ImportError:
                from backend.database.models import HAEditLock
            local_lock = db_session.query(HAEditLock).filter(HAEditLock.ha_uuid == svc.ha_uuid).first()
            if local_lock:
                local_lock.degraded_mode = True
                db_session.commit()
                local_res["lock"]["degraded_mode"] = True

        return {
            "status": "GRANTED",
            "granted": True,
            "lock": local_res["lock"],
            **consensus,
        }

    def renew_ha_edit_lock(
        self,
        db_session,
        service_id: int,
        lock_token: str,
    ) -> Dict[str, Any]:
        try:
            from core.ha_replication import handle_inbound_ha_lock_renew
        except ImportError:
            from backend.core.ha_replication import handle_inbound_ha_lock_renew

        svc = db_session.query(Service).get(service_id)
        if not svc or not getattr(svc, "ha_enabled", False) or not svc.ha_uuid:
            return {"status": "NOT_HA", "granted": True}

        local_res = handle_inbound_ha_lock_renew(
            db_session,
            {"ha_uuid": svc.ha_uuid, "lock_token": lock_token},
        )
        if not local_res.get("granted"):
            return {"status": "REJECTED", **local_res}

        ha_peers = (
            db_session.query(PeerRemoteNode)
            .filter(*_ha_member_query_filter())
            .order_by(PeerRemoteNode.id)
            .all()
        )
        for peer in ha_peers:
            self._send_rpc_to_node(
                db_session,
                peer.id,
                {"action": "HA_LOCK_RENEW", "ha_uuid": svc.ha_uuid, "lock_token": lock_token},
            )
        return {"status": "RENEWED", **local_res}

    def release_ha_edit_lock(
        self,
        db_session,
        service_id: Optional[int] = None,
        lock_token: Optional[str] = None,
        force: bool = False,
        ha_uuid: Optional[str] = None,
    ) -> Dict[str, Any]:
        try:
            from core.ha_replication import handle_inbound_ha_lock_release
        except ImportError:
            from backend.core.ha_replication import handle_inbound_ha_lock_release

        eff_uuid = ha_uuid
        if not eff_uuid and service_id is not None:
            svc = db_session.query(Service).get(service_id)
            eff_uuid = svc.ha_uuid if svc else None
        if not eff_uuid:
            return {"released": True, "already_absent": True}

        local_res = handle_inbound_ha_lock_release(
            db_session,
            {"ha_uuid": eff_uuid, "lock_token": lock_token or "", "force": force},
        )
        ha_peers = (
            db_session.query(PeerRemoteNode)
            .filter(*_ha_member_query_filter())
            .order_by(PeerRemoteNode.id)
            .all()
        )
        for peer in ha_peers:
            self._send_rpc_to_node(
                db_session,
                peer.id,
                {
                    "action": "HA_LOCK_RELEASE",
                    "ha_uuid": eff_uuid,
                    "lock_token": lock_token or "",
                    "force": force,
                },
            )
        return local_res

    def run_ha_service_preflight(self, db_session, service_id: int) -> Dict[str, Any]:
        """Run distributed preflight verification across all HA replication peers for a service."""
        try:
            from core.ha_replication import serialize_ha_service_payload
        except ImportError:
            from backend.core.ha_replication import serialize_ha_service_payload

        svc = db_session.query(Service).get(service_id)
        if not svc:
            return {"ok": False, "blockers": [{"code": "NOT_FOUND", "message": "Service not found"}], "warnings": [], "peers": []}

        payload = serialize_ha_service_payload(db_session, svc, strict=False)
        ha_peers = (
            db_session.query(PeerRemoteNode)
            .filter(*_ha_member_query_filter())
            .order_by(PeerRemoteNode.id)
            .all()
        )
        peer_reports: List[Dict[str, Any]] = []
        all_blockers: List[Dict[str, Any]] = []
        all_warnings: List[Dict[str, Any]] = []
        for peer in ha_peers:
            ok, rpc_res, rpc_err = self._send_rpc_to_node(
                db_session,
                peer.id,
                {"action": "HA_PREFLIGHT_CHECK", "service": payload},
            )
            if not ok or not isinstance(rpc_res, dict):
                peer_reports.append({"peer_id": peer.id, "peer_name": peer.name, "status": "offline", "error": rpc_err})
                continue
            p_blockers = rpc_res.get("blockers") or []
            p_warnings = rpc_res.get("warnings") or []
            for b in p_blockers:
                all_blockers.append({**b, "peer": peer.name, "peer_id": peer.id})
            for w in p_warnings:
                all_warnings.append({**w, "peer": peer.name, "peer_id": peer.id})
            peer_reports.append(
                {
                    "peer_id": peer.id,
                    "peer_name": peer.name,
                    "status": rpc_res.get("status", "OK"),
                    "ok": bool(rpc_res.get("ok", True)),
                    "blockers": p_blockers,
                    "warnings": p_warnings,
                }
            )
        return {
            "ok": len(all_blockers) == 0,
            "service_id": svc.id,
            "ha_uuid": svc.ha_uuid,
            "blockers": all_blockers,
            "warnings": all_warnings,
            "peers": peer_reports,
        }

    def push_ha_service_to_peers(
        self,
        db_session,
        service_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Push one HA service (or all local HA services) to all HA-replication peers."""
        try:
            from core.ha_replication import serialize_ha_service_payload
        except ImportError:
            from backend.core.ha_replication import serialize_ha_service_payload

        query = db_session.query(Service).filter(Service.ha_enabled == True)
        if service_id is not None:
            query = query.filter(Service.id == service_id)
        services = query.order_by(Service.id).all()

        ha_peers = (
            db_session.query(PeerRemoteNode)
            .filter(*_ha_member_query_filter())
            .order_by(PeerRemoteNode.id)
            .all()
        )

        results: List[Dict[str, Any]] = []
        for svc in services:
            if not svc.ha_uuid:
                continue
            payload = serialize_ha_service_payload(db_session, svc, strict=False)
            svc_peer_outcomes: List[Dict[str, Any]] = []
            for peer in ha_peers:
                ok, rpc_res, rpc_err = self._send_rpc_to_node(
                    db_session,
                    peer.id,
                    {"action": "HA_SYNC_PUSH", "service": payload},
                )
                if not ok or not isinstance(rpc_res, dict):
                    svc_peer_outcomes.append(
                        {"peer_id": peer.id, "peer_name": peer.name, "status": "OFFLINE", "error": rpc_err}
                    )
                else:
                    svc_peer_outcomes.append(
                        {
                            "peer_id": peer.id,
                            "peer_name": peer.name,
                            "status": rpc_res.get("status", "OK"),
                            "pending_restart": bool(rpc_res.get("pending_restart", False)),
                            "warnings": rpc_res.get("warnings") or [],
                            "blockers": rpc_res.get("blockers") or [],
                            "message": rpc_res.get("message"),
                        }
                    )
            results.append(
                {
                    "service_id": svc.id,
                    "ha_uuid": svc.ha_uuid,
                    "name": svc.name,
                    "ha_revision": int(svc.ha_revision or 1),
                    "peers": svc_peer_outcomes,
                }
            )
        return {"status": "OK", "pushed_count": len(results), "services": results}

    def push_ha_service_delete_to_peers(
        self,
        db_session,
        ha_uuid: str,
        deleted_revision: int,
        deleted_by_node: Optional[str],
    ) -> Dict[str, Any]:
        ha_peers = (
            db_session.query(PeerRemoteNode)
            .filter(*_ha_member_query_filter())
            .order_by(PeerRemoteNode.id)
            .all()
        )
        peer_outcomes: List[Dict[str, Any]] = []
        for peer in ha_peers:
            ok, rpc_res, rpc_err = self._send_rpc_to_node(
                db_session,
                peer.id,
                {
                    "action": "HA_SERVICE_DELETE",
                    "ha_uuid": ha_uuid,
                    "deleted_revision": int(deleted_revision or 1),
                    "deleted_by_node": deleted_by_node,
                },
            )
            peer_outcomes.append(
                {
                    "peer_id": peer.id,
                    "peer_name": peer.name,
                    "status": rpc_res.get("status", "OK") if ok and isinstance(rpc_res, dict) else "OFFLINE",
                    "error": rpc_err,
                }
            )
        return {"status": "OK", "ha_uuid": ha_uuid, "peers": peer_outcomes}

    def push_ha_runtime_state_to_peers(
        self,
        db_session,
        svc: Service,
        updates: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Best-effort broadcast of non-revision runtime toggles across HA peers."""
        if not svc or not getattr(svc, "ha_enabled", False) or not svc.ha_uuid:
            return {"status": "SKIPPED", "peers": []}
        ha_peers = (
            db_session.query(PeerRemoteNode)
            .filter(*_ha_member_query_filter())
            .order_by(PeerRemoteNode.id)
            .all()
        )
        payload = {"action": "HA_RUNTIME_STATE_SYNC", "ha_uuid": svc.ha_uuid, **updates}
        outcomes: List[Dict[str, Any]] = []
        for peer in ha_peers:
            ok, rpc_res, rpc_err = self._send_rpc_to_node(db_session, peer.id, payload)
            outcomes.append(
                {
                    "peer_id": peer.id,
                    "peer_name": peer.name,
                    "status": rpc_res.get("status", "OK") if ok and isinstance(rpc_res, dict) else "OFFLINE",
                    "error": rpc_err,
                }
            )
        return {"status": "OK", "peers": outcomes}

    def get_ha_service_cluster_status(
        self,
        db_session,
        service_id: Optional[int] = None,
        refresh_live: bool = False,
    ) -> Dict[str, Any]:
        try:
            from core.ha_replication import get_local_active_lock
        except ImportError:
            from backend.core.ha_replication import get_local_active_lock

        parity = self.get_cluster_parity(db_session, refresh_live=refresh_live)
        local_svcs = (parity.get("local") or {}).get("ha_services") or []
        if service_id is not None:
            local_svcs = [s for s in local_svcs if s.get("service_id") == service_id]

        peers = parity.get("peers") or []
        items: List[Dict[str, Any]] = []
        for ls in local_svcs:
            suuid = ls.get("ha_uuid")
            active_lock = get_local_active_lock(db_session, suuid) if suuid else None
            peer_states: List[Dict[str, Any]] = []
            pending_restarts = 1 if ls.get("pending_restart") else 0
            for p in peers:
                snap = p.get("snapshot") or {}
                ps_map = {x.get("ha_uuid"): x for x in (snap.get("ha_services") or []) if x.get("ha_uuid")}
                ps = ps_map.get(suuid)
                if ps and ps.get("pending_restart"):
                    pending_restarts += 1
                peer_states.append(
                    {
                        "peer_id": p.get("peer_id"),
                        "peer_name": p.get("peer_name"),
                        "peer_status": p.get("status"),
                        "service": ps,
                    }
                )
            items.append(
                {
                    **ls,
                    "active_lock": active_lock,
                    "pending_restarts_count": pending_restarts,
                    "peers": peer_states,
                }
            )

        return {
            "local_node_id": (parity.get("local") or {}).get("ha_node_id"),
            "services": items,
            "warnings": parity.get("warnings") or [],
        }

    def resolve_ha_service_conflict(
        self,
        db_session,
        service_id: int,
        winner: str = "local",
        peer_id: Optional[int] = None,
        actor: str = "admin",
    ) -> Dict[str, Any]:
        try:
            from core.audit_logger import audit_logger
            from core.ha_replication import (
                apply_inbound_ha_service_sync,
                compute_ha_service_config_hash,
                get_local_ha_node_info,
                serialize_ha_service_payload,
            )
        except ImportError:
            from backend.core.audit_logger import audit_logger
            from backend.core.ha_replication import (
                apply_inbound_ha_service_sync,
                compute_ha_service_config_hash,
                get_local_ha_node_info,
                serialize_ha_service_payload,
            )

        svc = db_session.query(Service).get(service_id)
        if not svc or not getattr(svc, "ha_enabled", False) or not svc.ha_uuid:
            return {"status": "ERROR", "detail": "Service is not HA-enabled"}

        local_node_id, _ = get_local_ha_node_info(db_session)
        if winner == "peer":
            if peer_id is None:
                return {"status": "ERROR", "detail": "peer_id is required when winner='peer'"}
            peer = db_session.query(PeerRemoteNode).get(peer_id)
            if not peer:
                return {"status": "ERROR", "detail": "Peer not found"}
            ok, pull_res, rpc_err = self._send_rpc_to_node(
                db_session,
                peer.id,
                {"action": "HA_SYNC_PULL", "ha_uuid": svc.ha_uuid},
            )
            if not ok or not isinstance(pull_res, dict) or pull_res.get("status") != "OK":
                return {"status": "ERROR", "detail": rpc_err or "Failed to pull conflict winner from peer"}
            incoming = dict(pull_res["service"])
            incoming["ha_revision"] = max(int(svc.ha_revision or 0), int(incoming.get("ha_revision") or 0)) + 1
            incoming["ha_config_hash"] = compute_ha_service_config_hash(incoming)
            res = apply_inbound_ha_service_sync(db_session, incoming, source_peer_name=peer.name)
            push_summary = self.push_ha_service_to_peers(db_session, service_id=svc.id)
            audit_logger.log(
                action="HA_CONFLICT_RESOLVED",
                target_type="service",
                target_id=str(svc.id),
                target_name=svc.name,
                channel="local_gui",
                username=actor,
                details=f"Resolved HA split-brain conflict using peer '{peer.name}' as winner.",
            )
            return {"status": "RESOLVED", "winner": "peer", "sync": res, "push": push_summary}

        # Default: winner == 'local'
        svc.ha_revision = int(svc.ha_revision or 0) + 1
        svc.ha_origin_node = local_node_id
        svc.ha_sync_state = "synced"
        svc.ha_sync_error = None
        payload = serialize_ha_service_payload(db_session, svc, strict=False)
        svc.ha_config_hash = payload["ha_config_hash"]
        db_session.commit()
        push_summary = self.push_ha_service_to_peers(db_session, service_id=svc.id)
        audit_logger.log(
            action="HA_CONFLICT_RESOLVED",
            target_type="service",
            target_id=str(svc.id),
            target_name=svc.name,
            channel="local_gui",
            username=actor,
            details=f"Resolved HA split-brain conflict using local node copy as winner (rev v{svc.ha_revision}).",
        )
        return {"status": "RESOLVED", "winner": "local", "ha_revision": svc.ha_revision, "push": push_summary}

    async def execute_ha_rolling_restart(
        self,
        db_session,
        service_id: int,
        process_manager,
        ha_manager,
        actor: str = "admin",
        mode: str = "auto",
    ) -> Dict[str, Any]:
        """
        Zero-blindness HA Rolling Restart:
        1. Restart STANDBY/canary peers first and verify post-restart health.
        2. Abort immediately BEFORE touching ACTIVE node(s) if any standby fails.
        3. Restart/reload ACTIVE node last only after all standbys succeed.
        """
        try:
            from core.audit_logger import audit_logger
        except ImportError:
            from backend.core.audit_logger import audit_logger

        svc = db_session.query(Service).get(service_id)
        if not svc or not getattr(svc, "ha_enabled", False) or not svc.ha_uuid:
            return {"status": "ERROR", "detail": "Service is not HA-enabled", "steps": []}

        ha_uuid = svc.ha_uuid
        local_active = False
        if svc.status == "running":
            if getattr(svc, "ha_policy", "master_only") == "always_on" and ha_manager and svc.ha_trigger_key:
                local_active = ha_manager.get_trigger_state(svc.ha_trigger_key) == "active"
            else:
                local_active = True

        ha_peers = (
            db_session.query(PeerRemoteNode)
            .filter(*_ha_member_query_filter())
            .order_by(PeerRemoteNode.id)
            .all()
        )
        peer_infos = [
            {
                "id": p.id,
                "name": p.name,
                "base_url": p.base_url,
                "token_id": p.token_id,
                "secret_key": p.secret_key,
            }
            for p in ha_peers
        ]

        standby_peers: List[Dict[str, Any]] = []
        active_peers: List[Dict[str, Any]] = []
        for pinfo in peer_infos:
            ok, snap, _ = await asyncio.to_thread(
                self._send_encrypted_rpc_direct,
                pinfo["base_url"],
                pinfo["token_id"],
                pinfo["secret_key"],
                {"action": "HA_PARITY_SNAPSHOT"},
            )
            if not ok or not isinstance(snap, dict):
                pinfo["peer_service_status"] = "offline"
                standby_peers.append(pinfo)
                continue
            r_svc = next((x for x in (snap.get("ha_services") or []) if x.get("ha_uuid") == ha_uuid), None)
            pinfo["peer_service_status"] = r_svc.get("status") if r_svc else "missing"
            if r_svc and r_svc.get("status") == "running" and not local_active:
                active_peers.append(pinfo)
            else:
                standby_peers.append(pinfo)

        steps: List[Dict[str, Any]] = []

        # Build execution order: standbys first (remote standbys + local if standby), active last
        standby_targets = [("peer", p) for p in standby_peers]
        active_targets = [("peer", p) for p in active_peers]
        if not local_active:
            standby_targets.append(("local", None))
        else:
            active_targets.append(("local", None))

        eff_mode = str(mode or "auto").lower()

        async def _restart_one(kind: str, info: Optional[Dict[str, Any]], role: str) -> Tuple[bool, Dict[str, Any]]:
            if kind == "local":
                res = await self._execute_pm_op(
                    db_session,
                    process_manager,
                    ha_manager,
                    {"op": "rolling_restart_node", "service_id": svc.id, "ha_uuid": ha_uuid, "mode": eff_mode},
                    {},
                )
                ok_step = bool(res.get("ok", True))
                return ok_step, {"node": "local", "role": role, **res}

            assert info is not None
            if info.get("peer_service_status") == "offline":
                return False, {
                    "node": info["name"],
                    "peer_id": info["id"],
                    "role": role,
                    "status": "FAILED",
                    "ok": False,
                    "detail": f"Peer '{info['name']}' is offline/unreachable.",
                }
            ok_rpc, rpc_res, rpc_err = await asyncio.to_thread(
                self._send_encrypted_rpc_direct,
                info["base_url"],
                info["token_id"],
                info["secret_key"],
                {"action": "HA_SERVICE_RESTART", "ha_uuid": ha_uuid, "mode": eff_mode},
                15,
            )
            if not ok_rpc or not isinstance(rpc_res, dict):
                return False, {
                    "node": info["name"],
                    "peer_id": info["id"],
                    "role": role,
                    "status": "FAILED",
                    "ok": False,
                    "detail": rpc_err or "RPC failed",
                }
            ok_step = bool(rpc_res.get("ok", rpc_res.get("status") in ("OK", "SKIPPED_STANDBY")))
            return ok_step, {"node": info["name"], "peer_id": info["id"], "role": role, **rpc_res}

        # Phase 1: Standbys / Canaries
        for kind, info in standby_targets:
            ok_step, step_entry = await _restart_one(kind, info, "standby")
            steps.append(step_entry)
            if not ok_step:
                audit_logger.log(
                    action="HA_ROLLING_RESTART_ABORTED",
                    target_type="service",
                    target_id=str(svc.id),
                    target_name=svc.name,
                    channel="local_gui",
                    username=actor,
                    details=(
                        f"HA Rolling Restart aborted at standby canary '{step_entry.get('node')}' "
                        f"before touching ACTIVE node: {step_entry.get('detail')}"
                    ),
                    structured_diff={"steps": steps},
                )
                return {
                    "status": "ABORTED_CANARY_FAILED",
                    "aborted_at_node": step_entry.get("node"),
                    "detail": step_entry.get("detail") or "Standby canary restart check failed",
                    "steps": steps,
                }

        # Phase 2: Active node(s)
        for kind, info in active_targets:
            ok_step, step_entry = await _restart_one(kind, info, "active")
            steps.append(step_entry)
            if not ok_step:
                return {
                    "status": "PARTIAL_ACTIVE_FAILED",
                    "failed_node": step_entry.get("node"),
                    "detail": step_entry.get("detail") or "Active node restart failed",
                    "steps": steps,
                }

        audit_logger.log(
            action="HA_ROLLING_RESTART_COMPLETED",
            target_type="service",
            target_id=str(svc.id),
            target_name=svc.name,
            channel="local_gui",
            username=actor,
            details=f"Completed HA Rolling Restart for '{svc.name}' across {len(steps)} node(s).",
            structured_diff={"steps": steps},
        )
        return {"status": "COMPLETED", "steps": steps}


peer_manager = PeerManager()
