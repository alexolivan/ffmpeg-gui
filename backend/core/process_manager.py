import asyncio
import copy
import signal
import subprocess
import psutil
import logging
import os
import re
import shlex
import shutil
import urllib.parse
import xml.sax.saxutils as saxutils
from datetime import datetime
from typing import Dict, Optional, Any, List, Tuple
import json
import collections
import random
import uuid
from utils.process_utils import cleanup_rogue_processes, prepare_process_file_permissions
from utils.datetime_utils import format_utc_iso
from core.alsa_manager import alsa_manager
from core.watchdog_telemetry import SIGNAL_HEALTHY_RESET_SECONDS, WatchdogTelemetryTracker


class ConfirmSwitchRequiredError(Exception):
    """Raised when manual return to primary is requested while primary is in alarm."""

    def __init__(self, tripped_sensors: Optional[List[str]] = None):
        self.tripped_sensors = list(tripped_sensors or [])
        super().__init__(
            f"Primary input currently has active alarm(s): {', '.join(self.tripped_sensors) or 'anomaly'}"
        )

class ProcessManager:
    def __init__(self, db_session_factory):
        self.processes: Dict[int, asyncio.subprocess.Process] = {}
        self.log_buffers: Dict[int, collections.deque] = {}
        self.log_generations: Dict[int, int] = {}
        self.log_seqs: Dict[int, int] = {}
        self.sidecar_log_buffers: Dict[str, collections.deque] = {}
        self.sidecar_log_generations: Dict[str, int] = {}
        self.sidecar_log_seqs: Dict[str, int] = {}
        self.restart_counts: Dict[int, int] = {}
        self.pending_restarts: Dict[int, asyncio.Task] = {}
        self.watchdog_tasks: Dict[int, asyncio.Task] = {}
        self.reattached_pids: Dict[int, int] = {}
        self.stopping_processes: Set[int] = set()
        self.stopped_pids: Set[int] = set()
        self.srt_has_had_activity: Dict[int, bool] = {}
        self.watchdog_stalled_since: Dict[int, Optional[datetime]] = {}
        self.watchdog_low_speed_since: Dict[int, Optional[datetime]] = {}
        self.watchdog_high_memory_since: Dict[int, Optional[datetime]] = {}
        self.signal_watchdog_states: Dict[int, Dict[str, Any]] = {}
        self.watchdog_telemetry = WatchdogTelemetryTracker()
        self.db_session_factory = db_session_factory
        if db_session_factory:
            self.dependency_manager.db_session_factory = db_session_factory
            self.dependency_manager.process_manager = self
        self.logger = logging.getLogger("ProcessManager")
        self.ffmpeg_path = self._detect_ffmpeg()
        self._spawn_lock: Optional[asyncio.Lock] = None
        self.ephemeral_configs: Dict[int, str] = {}
        self.auxiliary_processes: Dict[int, List[asyncio.subprocess.Process]] = {}
        self.auxiliary_pids: Dict[int, List[int]] = {}
        self.pipewire_supervisors: Dict[int, Any] = {}
        self.aoip_discovery_supervisors: Dict[int, Any] = {}
        self.segment_watchers: Dict[int, Any] = {}
        self.mediamtx_stats_cache: Dict[int, Dict[str, Any]] = {}
        self.active_remote_leases: Dict[int, List[Tuple[int, int, Optional[str]]]] = {}
        self.terminal_failures: set = set()

    def _extract_service_remote_leases(
        self,
        cfg: Optional[Dict[str, Any]],
        out_cfg: Optional[Dict[str, Any]],
        in_cfg: Optional[Dict[str, Any]],
    ) -> List[Tuple[int, int, Optional[str]]]:
        from core.peer_manager import peer_manager
        return peer_manager.extract_peer_lease_targets(cfg, out_cfg, in_cfg)

    async def _release_remote_lease_targets(
        self,
        session,
        process_id: int,
        targets: List[Tuple[int, int, Optional[str]]],
    ) -> None:
        if not targets:
            return
        from database.models import Service
        from core.peer_manager import peer_manager

        still_needed_unscoped = set()
        try:
            other_active = session.query(Service).filter(
                Service.id != process_id,
                Service.status.in_(["running", "starting", "restarting"]),
            ).all()
            for other in other_active:
                o_cfg = other.config or {}
                o_out = (o_cfg.get("output_config") or other.output_config) or {}
                o_in = (o_cfg.get("input_config") or other.input_config) or {}
                for p_n, p_s, r_p in self._extract_service_remote_leases(o_cfg, o_out, o_in):
                    if r_p is None:
                        still_needed_unscoped.add((p_n, p_s))
        except Exception:
            pass

        for peer_node_id, peer_svc_id, res_path in targets:
            if res_path is None and (peer_node_id, peer_svc_id) in still_needed_unscoped:
                continue
            try:
                await asyncio.to_thread(
                    peer_manager.release_remote_lease,
                    session,
                    int(peer_node_id),
                    int(peer_svc_id),
                    resource_path=res_path,
                )
            except Exception as e:
                self.logger.warning(f"Failed to release remote lease on peer node {peer_node_id} (path={res_path}): {e}")

    def get_mediamtx_telemetry_cached(self, process_id: int) -> Dict[str, Any]:
        """Returns the latest volatile MediaMTX path stats cached during monitor loop."""
        return self.mediamtx_stats_cache.get(process_id, {})

    def _get_spawn_lock(self) -> asyncio.Lock:
        if self._spawn_lock is None:
            self._spawn_lock = asyncio.Lock()
        return self._spawn_lock

    def _detect_ffmpeg(self):
        local_bin = os.path.abspath("./ffmpeg_bin/bin/ffmpeg")
        if os.path.exists(local_bin):
            self.logger.info(f"Using local FFMPEG binary: {local_bin}")
            return local_bin
        return "ffmpeg"

    @property
    def active_processes(self) -> Dict[int, Any]:
        """Provides direct dictionary access to active processes for testing and inspection."""
        return self.processes

    @property
    def dependency_manager(self):
        from core.dependency_manager import dependency_manager
        return dependency_manager

    def get_service_ref_count(self, provider_id: int) -> int:
        return len(self.dependency_manager.get_active_leases(provider_id))

    async def acquire_lease(
        self,
        provider_id: int,
        consumer_type: str = "service",
        consumer_id: Optional[int] = None,
        allow_auto_start: bool = True,
        lease_holder: Optional[str] = None,
        db: Optional[Any] = None
    ) -> bool:
        """Acquires a lease on a provider service (e.g. pipewire_hub, mediamtx, icecast)."""
        consumer_token = str(lease_holder) if lease_holder else f"{consumer_type}:{consumer_id if consumer_id is not None else provider_id}"

        # If provider is stopped and allow_auto_start is True, start it
        is_running = provider_id in self.processes
        if not is_running:
            def _check_db(sess):
                from database.models import Service
                svc = sess.get(Service, provider_id)
                return svc and svc.status == "running"

            if db:
                if _check_db(db):
                    is_running = True
            else:
                with self.db_session_factory() as session:
                    if _check_db(session):
                        is_running = True

        if not is_running:
            if not allow_auto_start:
                raise RuntimeError(f"Service {provider_id} is stopped and allow_auto_start is False.")
            is_on_demand = not self.dependency_manager.is_pinned(provider_id)
            await self.start_process(provider_id, is_restart=False, is_on_demand=is_on_demand)

        with self.dependency_manager.state_lock:
            if provider_id not in self.dependency_manager.active_leases:
                self.dependency_manager.active_leases[provider_id] = set()
            self.dependency_manager.active_leases[provider_id].add(consumer_token)

        self.logger.info(f"Lease acquired on provider {provider_id} by {consumer_token}")
        return True

    async def release_lease(
        self,
        provider_id: int,
        consumer_type: str = "service",
        consumer_id: Optional[int] = None,
        allow_auto_stop: bool = True,
        lease_holder: Optional[str] = None,
        db: Optional[Any] = None
    ) -> bool:
        """Releases a lease on a provider service and triggers auto-stop when 0 if allowed."""
        consumer_token = str(lease_holder) if lease_holder else f"{consumer_type}:{consumer_id if consumer_id is not None else provider_id}"

        remaining = 0
        with self.dependency_manager.state_lock:
            if provider_id in self.dependency_manager.active_leases:
                self.dependency_manager.active_leases[provider_id].discard(consumer_token)
                remaining = len(self.dependency_manager.active_leases[provider_id])

        self.logger.info(f"Lease released on provider {provider_id} by {consumer_token}. Remaining: {remaining}")

        if remaining == 0:
            if not self.dependency_manager.is_pinned(provider_id):
                if allow_auto_stop:
                    self.logger.info(f"Provider {provider_id} reached 0 leases and was On-Demand. Auto-stopping.")
                    await self.stop_process(provider_id)

        return True

    async def start_dependencies(self, process_id: int, allow_auto_start: bool = True):
        from core.dependency_manager import dependency_manager
        await dependency_manager.acquire_dependencies('service', process_id, allow_auto_start=allow_auto_start)

    async def stop_unused_dependencies(self, process_id: int, allow_auto_stop: bool = True):
        from core.dependency_manager import dependency_manager
        await dependency_manager.release_dependencies('service', process_id, allow_auto_stop=allow_auto_stop)

    def _init_log_buffer(self, process_id: int, reset: bool = True):
        """Initialize or rotate in-memory log buffer with monotonic generation and sequence counters."""
        if reset or process_id not in self.log_buffers:
            self.log_buffers[process_id] = collections.deque(maxlen=200)
            self.log_generations[process_id] = self.log_generations.get(process_id, 0) + 1
            self.log_seqs[process_id] = 0

    def _append_log_entry(self, process_id: int, level: str, message: str):
        """Append a structured log entry with a monotonically increasing sequence number."""
        if process_id not in self.log_buffers:
            return
        seq = self.log_seqs.get(process_id, 0) + 1
        self.log_seqs[process_id] = seq
        self.log_buffers[process_id].append({
            "seq": seq,
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "level": level,
            "message": message,
        })

    def _init_sidecar_log_buffer(self, key: str, reset: bool = True):
        """Initialize or rotate an auxiliary sidecar log buffer with monotonic generation/seq tracking."""
        if reset or key not in self.sidecar_log_buffers:
            self.sidecar_log_buffers[key] = collections.deque(maxlen=200)
            self.sidecar_log_generations[key] = self.sidecar_log_generations.get(key, 0) + 1
            self.sidecar_log_seqs[key] = 0

    def _append_sidecar_log_entry(self, key: str, level: str, message: str):
        """Append a structured sidecar log entry with a monotonically increasing sequence number."""
        if key not in self.sidecar_log_buffers:
            self._init_sidecar_log_buffer(key, reset=True)
        seq = self.sidecar_log_seqs.get(key, 0) + 1
        self.sidecar_log_seqs[key] = seq
        self.sidecar_log_buffers[key].append({
            "seq": seq,
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "level": level,
            "message": message,
        })

    def get_process_log_storage_path(self, process_id: Optional[int] = None, log_storage_id: Optional[int] = None, session: Optional[Any] = None) -> str:
        log_storage_path = None
        def _lookup(s):
            nonlocal log_storage_path, log_storage_id
            from database.models import Service, Storage
            if process_id and log_storage_id is None:
                media_proc = s.query(Service).get(process_id)
                if media_proc:
                    log_storage_id = media_proc.log_storage_id
            if log_storage_id:
                storage = s.query(Storage).get(log_storage_id)
                if storage:
                    log_storage_path = storage.path
            if not log_storage_path:
                default_storage = s.query(Storage).filter(Storage.type == "logs", Storage.is_default == True).first()
                if not default_storage:
                    default_storage = s.query(Storage).filter(Storage.type == "logs").first()
                if default_storage:
                    log_storage_path = default_storage.path

        if session is not None:
            _lookup(session)
        else:
            with self.db_session_factory() as s:
                _lookup(s)

        if not log_storage_path:
            log_storage_path = os.path.abspath("data/logs")
        try:
            os.makedirs(log_storage_path, exist_ok=True)
        except Exception:
            pass
        return log_storage_path

    def get_process_log_path(self, process_id: int, log_storage_id: Optional[int] = None, session: Optional[Any] = None) -> str:
        storage_dir = self.get_process_log_storage_path(process_id=process_id, log_storage_id=log_storage_id, session=session)
        return os.path.join(storage_dir, f"process_{process_id}.log")

    async def start_process(self, process_id: int, is_restart: bool = False, is_on_demand: bool = False):
        self.terminal_failures.discard(process_id)
        try:
            from core.ha_manager import ha_manager, HaStandbyBlockedError
        except ImportError:
            from backend.core.ha_manager import ha_manager, HaStandbyBlockedError

        if self.db_session_factory:
            with self.db_session_factory() as ha_chk_session:
                from database.models import Service
                ha_svc = ha_chk_session.get(Service, process_id) if hasattr(ha_chk_session, "get") else ha_chk_session.query(Service).get(process_id)
                if ha_svc:
                    allowed, ha_reason = ha_manager.can_service_start(ha_svc)
                    if not allowed:
                        raise HaStandbyBlockedError(ha_reason or "Service blocked by HA STANDBY policy")

        cleanup_rogue_processes(process_id=process_id)
        
        from core.dependency_manager import dependency_manager
        if not is_restart:
            self.watchdog_telemetry.reset(process_id)
        if not is_restart and not is_on_demand:
            dependency_manager.mark_pinned(process_id)

        # 0. Early log and service resolution for diagnostics
        logs_dir = None
        log_path = None
        svc_name = f"Service #{process_id}"
        with self.db_session_factory() as session:
            from database.models import Service
            svc = session.get(Service, process_id)
            if svc:
                svc_name = svc.name
                log_storage_id = (svc.config or {}).get("log_storage_id")
                logs_dir = self.get_process_log_storage_path(process_id=process_id, log_storage_id=log_storage_id, session=session)
                log_path = os.path.join(logs_dir, f"process_{process_id}.log")

        self._init_log_buffer(process_id, reset=(not is_restart))

        def _record_startup_error(error_msg: str):
            self.logger.error(f"Cannot start service {process_id} ({svc_name}): {error_msg}")
            from datetime import timezone
            now_iso = datetime.now(timezone.utc).isoformat()
            if not now_iso.endswith("Z") and "+" not in now_iso:
                now_iso += "Z"

            err_banner = f"\n--- PROCESS START ERROR AT {now_iso} ---\nERROR: {error_msg}\n"
            if log_path:
                try:
                    os.makedirs(os.path.dirname(log_path), exist_ok=True)
                    write_mode = "ab" if is_restart else "wb"
                    with open(log_path, write_mode) as f:
                        f.write(err_banner.encode("utf-8"))
                except Exception as f_err:
                    self.logger.error(f"Failed writing startup error to {log_path}: {f_err}")

            for line in err_banner.strip().splitlines():
                if line.strip():
                    self._handle_log_msg(process_id, line.strip(), status_re=None)

            try:
                with self.db_session_factory() as session:
                    from database.models import Service, ServiceLog
                    sp = session.get(Service, process_id)
                    if sp:
                        sp.status = 'error'
                        sp.last_error = error_msg
                        session.add(ServiceLog(service_id=process_id, level="ERROR", message=f"Startup Error: {error_msg}"))
                        session.commit()
            except Exception as db_err:
                self.logger.error(f"Failed persisting service error in DB: {db_err}")

        try:
            # Get service config to check dependency permissions
            allow_start_deps = True
            with self.db_session_factory() as session:
                from database.models import Service
                svc = session.get(Service, process_id)
                if svc:
                    allow_start_deps = getattr(svc, 'allow_auto_start_deps', True)

            # Start auto-managed dependencies first
            await self.start_dependencies(process_id, allow_auto_start=allow_start_deps)

            # Acquire on-demand PipeWire Hub lease before acquiring spawn_lock to prevent deadlock
            with self.db_session_factory() as session:
                from database.models import Service
                cur_svc = session.get(Service, process_id)
                if cur_svc:
                    cur_svc_type = getattr(cur_svc, "service_type", None)
                    if cur_svc_type == "desktop":
                        d_cfg_chk = (cur_svc.config or {}).get("desktop_config", cur_svc.config or {})
                        if d_cfg_chk.get("audio_backend") == "pipewire_hub" and d_cfg_chk.get("pipewire_service_id"):
                            pw_svc_id = d_cfg_chk.get("pipewire_service_id")
                            try:
                                await self.acquire_lease(int(pw_svc_id), lease_holder=f"desktop:{process_id}")
                            except Exception as pw_err:
                                self.logger.warning(f"Failed to acquire PipeWire lease for desktop {process_id}: {pw_err}")
                    elif cur_svc_type == "kiosk_browser":
                        k_cfg_chk = (cur_svc.config or {}).get("kiosk_config", {})
                        desk_id_chk = k_cfg_chk.get("target_desktop_service_id") or k_cfg_chk.get("desktop_service_id")
                        if desk_id_chk:
                            try:
                                desk_svc = session.get(Service, int(desk_id_chk)) if hasattr(session, "get") else session.query(Service).get(int(desk_id_chk))
                                if desk_svc:
                                    d_cfg_chk = (desk_svc.config or {}).get("desktop_config", desk_svc.config or {})
                                    if d_cfg_chk.get("audio_backend") == "pipewire_hub" and d_cfg_chk.get("pipewire_service_id"):
                                        pw_svc_id = d_cfg_chk.get("pipewire_service_id")
                                        try:
                                            await self.acquire_lease(int(pw_svc_id), lease_holder=f"kiosk:{process_id}")
                                        except Exception as pw_err:
                                            self.logger.warning(f"Failed to acquire PipeWire lease for kiosk {process_id}: {pw_err}")
                            except (ValueError, TypeError):
                                pass

            # Check and acquire exclusive resource lock for publisher outputs
            from core.resource_lock_manager import resource_lock_manager
            with self.db_session_factory() as session:
                from database.models import Service
                media_proc_chk = session.get(Service, process_id)
                if media_proc_chk:
                    out_cfg_chk = (media_proc_chk.config or {}).get("output_config") or media_proc_chk.output_config
                    new_lock_info = resource_lock_manager.extract_resource_info(out_cfg_chk)
                    resource_lock_manager.release_stale_locks(
                        "service",
                        process_id,
                        keep_key=new_lock_info["key"] if new_lock_info else None,
                    )
                    ok_lock, err_lock, lock_info = resource_lock_manager.acquire_lock(
                        owner_type="service",
                        owner_id=process_id,
                        output_config=out_cfg_chk,
                        owner_name=media_proc_chk.name
                    )
                    if not ok_lock:
                        _record_startup_error(err_lock)
                        await self.stop_unused_dependencies(process_id, allow_auto_stop=True)
                        return

            # Acquire remote peer lease(s) and release any stale previous leases
            with self.db_session_factory() as session:
                from database.models import Service
                svc_remote = session.get(Service, process_id)
                if svc_remote:
                    cfg_remote = svc_remote.config or {}
                    out_cfg_remote = (cfg_remote.get("output_config") or svc_remote.output_config) or {}
                    in_cfg_remote = (cfg_remote.get("input_config") or svc_remote.input_config) or {}
                    next_leases = self._extract_service_remote_leases(cfg_remote, out_cfg_remote, in_cfg_remote)
                    prev_leases = list(self.active_remote_leases.get(process_id) or [])
                    if not prev_leases and isinstance(svc_remote.last_started_config, dict):
                        last_cfg = svc_remote.last_started_config.get("config") or {}
                        prev_leases = self._extract_service_remote_leases(
                            last_cfg,
                            last_cfg.get("output_config"),
                            last_cfg.get("input_config"),
                        )
                    stale_leases = [t for t in prev_leases if t not in next_leases]
                    if stale_leases:
                        await self._release_remote_lease_targets(session, process_id, stale_leases)

                    acquired_here: List[Tuple[int, int, Optional[str]]] = []
                    if next_leases:
                        from core.peer_manager import peer_manager
                        for peer_node_id, peer_svc_id, res_path in next_leases:
                            try:
                                ok_peer, peer_err = await asyncio.to_thread(
                                    peer_manager.acquire_remote_lease,
                                    session,
                                    int(peer_node_id),
                                    int(peer_svc_id),
                                    resource_path=res_path,
                                )
                                if not ok_peer:
                                    err_msg = peer_err or f"Failed to acquire remote lease on peer node {peer_node_id}"
                                    _record_startup_error(err_msg)
                                    await self._release_remote_lease_targets(session, process_id, acquired_here)
                                    self.active_remote_leases.pop(process_id, None)
                                    resource_lock_manager.release_lock("service", process_id)
                                    await self.stop_unused_dependencies(process_id, allow_auto_stop=True)
                                    return
                                acquired_here.append((peer_node_id, peer_svc_id, res_path))
                            except Exception as e:
                                self.logger.warning(f"Failed to acquire remote lease on peer node {peer_node_id}: {e}")
                        self.active_remote_leases[process_id] = list(next_leases)
                    else:
                        self.active_remote_leases.pop(process_id, None)
            
            debug_mode = False
            pw_runtime_dir = None
            pw_config_path = None
            pw_root = None
            segment_watcher = None
            
            # 1. Fetch config and prepare snap in a quick database transaction
            with self.db_session_factory() as session:
                from database.models import Service, FfmpegBuild, ServiceLog, Storage
                media_proc = session.query(Service).get(process_id)
                if not media_proc:
                    _record_startup_error(f"Service {process_id} not found in DB")
                    return

                # Clear old logs from DB to prevent mixing previous execution output
                session.query(ServiceLog).filter(ServiceLog.service_id == process_id).delete()

                # Save configuration snapshot at launch
                media_proc.last_started_config = {
                    "name": media_proc.name,
                    "config": media_proc.config
                }
                if not is_restart:
                    self.restart_counts.pop(process_id, None)
                    media_proc.restart_count = 0
                self.srt_has_had_activity[process_id] = False
                
                pending = self.pending_restarts.pop(process_id, None)
                if pending and pending != asyncio.current_task():
                    pending.cancel()

                cfg = media_proc.config or {}

                # Resolve log_storage
                log_storage_id = cfg.get("log_storage_id")
                log_storage_path = self.get_process_log_storage_path(process_id=process_id, log_storage_id=log_storage_id, session=session)
                logs_dir = log_storage_path
                debug_mode = cfg.get("debug_mode", False)
                svc_type = getattr(media_proc, "service_type", "ffmpeg_stream") or "ffmpeg_stream"

                if svc_type == "mediamtx_hub":
                    mediamtx_bin = "mediamtx"
                    build_id = cfg.get("software_build_id") or cfg.get("ffmpeg_build_id") or cfg.get("build_id")
                    build = None
                    if build_id:
                        build = session.query(FfmpegBuild).get(build_id)
                    
                    if not (build and build.binary_path and os.path.exists(build.binary_path)):
                        # Fallback to default or any ready MediaMTX build in database
                        build = session.query(FfmpegBuild).filter(
                            FfmpegBuild.software_type == 'mediamtx',
                            FfmpegBuild.status == 'ready',
                            FfmpegBuild.is_default == True
                        ).first() or session.query(FfmpegBuild).filter(
                            FfmpegBuild.software_type == 'mediamtx',
                            FfmpegBuild.status == 'ready'
                        ).first()

                    if build and build.binary_path and os.path.exists(build.binary_path):
                        mediamtx_bin = build.binary_path
                        if not cfg.get("software_build_id"):
                            cfg["software_build_id"] = build.id
                            cfg["ffmpeg_build_id"] = build.id
                            media_proc.config = cfg
                    elif shutil.which("mediamtx"):
                        mediamtx_bin = shutil.which("mediamtx")
                    else:
                        raise FileNotFoundError("MediaMTX binary not found. Please install MediaMTX in Settings → Software Engine.")

                    cmd, ephem_path = self._build_mediamtx_config_and_cmd(media_proc, mediamtx_bin, session)
                    self.ephemeral_configs[process_id] = ephem_path
                elif svc_type == "icecast_server":
                    icecast_bin = "icecast2"
                    build_id = cfg.get("software_build_id") or cfg.get("ffmpeg_build_id") or cfg.get("build_id")
                    build = None
                    if build_id:
                        build = session.query(FfmpegBuild).get(build_id)

                    if not (build and build.binary_path and os.path.exists(build.binary_path)):
                        build = session.query(FfmpegBuild).filter(
                            FfmpegBuild.software_type == 'icecast2',
                            FfmpegBuild.status == 'ready',
                            FfmpegBuild.is_default == True
                        ).first() or session.query(FfmpegBuild).filter(
                            FfmpegBuild.software_type == 'icecast2',
                            FfmpegBuild.status == 'ready'
                        ).first()

                    if build and build.binary_path and os.path.exists(build.binary_path):
                        icecast_bin = build.binary_path
                        if not cfg.get("software_build_id"):
                            cfg["software_build_id"] = build.id
                            cfg["ffmpeg_build_id"] = build.id
                            media_proc.config = cfg
                    elif shutil.which("icecast2"):
                        icecast_bin = shutil.which("icecast2")
                    elif shutil.which("icecast"):
                        icecast_bin = shutil.which("icecast")
                    else:
                        raise FileNotFoundError("Icecast2 binary not found. Please install Icecast2 ('sudo apt install icecast2') or compile it in Settings → Software Engine.")

                    cmd, ephem_path = self._build_icecast_config_and_cmd(media_proc, icecast_bin, session, log_storage_path=logs_dir)
                    self.ephemeral_configs[process_id] = ephem_path
                elif svc_type == "desktop":
                    if not shutil.which("Xvfb"):
                        raise FileNotFoundError("Xvfb binary not found. Please install xvfb on the host system.")
                    if not shutil.which("x11vnc"):
                        raise FileNotFoundError("x11vnc binary not found. Please install x11vnc on the host system.")

                    xvfb_cmd, xset_cmd, xsetroot_cmd, x11vnc_cmd, display_num, vnc_port = self._build_desktop_cmds(media_proc)
                    cmd = xvfb_cmd
                elif svc_type == "kiosk_browser":
                    kiosk_cmd, display_num, kiosk_profile_dir = self._build_kiosk_cmds(media_proc, session)
                    cmd = kiosk_cmd
                    k_mode = str((media_proc.config or {}).get("kiosk_config", {}).get("profile_mode", "ephemeral")).lower()
                    if k_mode != "persistent" and kiosk_profile_dir:
                        self.ephemeral_configs[process_id] = kiosk_profile_dir
                elif svc_type == "pipewire_hub":
                    pipewire_bin = None
                    build_id = media_proc.ffmpeg_build_id or cfg.get("software_build_id") or cfg.get("ffmpeg_build_id") or cfg.get("build_id")
                    if build_id:
                        pw_build = session.get(FfmpegBuild, build_id)
                        if pw_build:
                            cand_bin = pw_build.binary_path
                            cand_root = getattr(pw_build, "install_path", None) or getattr(pw_build, "install_dir", None)
                            if cand_root:
                                pw_root = str(cand_root)
                            if not cand_bin and cand_root:
                                test_bin = os.path.join(cand_root, "bin", "pipewire")
                                if os.path.exists(test_bin):
                                    cand_bin = test_bin
                            if cand_bin and os.path.exists(cand_bin):
                                pipewire_bin = cand_bin
                                if not cfg.get("software_build_id"):
                                    cfg["software_build_id"] = pw_build.id
                                    cfg["ffmpeg_build_id"] = pw_build.id
                                    media_proc.config = cfg

                    if not pipewire_bin:
                        from core.software_manager import software_manager
                        pipewire_bin = software_manager.get_active_binary("pipewire", session)
                        if pipewire_bin:
                            pw_build = session.query(FfmpegBuild).filter(
                                FfmpegBuild.software_type == 'pipewire',
                                FfmpegBuild.binary_path == pipewire_bin
                            ).first()
                            if pw_build:
                                cand_root = getattr(pw_build, "install_path", None) or getattr(pw_build, "install_dir", None)
                                if cand_root:
                                    pw_root = str(cand_root)
                            else:
                                # Also check if binary is within any build install directory
                                for b in session.query(FfmpegBuild).filter(FfmpegBuild.software_type == 'pipewire', FfmpegBuild.status == 'ready').all():
                                    b_root = getattr(b, "install_path", None) or getattr(b, "install_dir", None)
                                    if b_root and pipewire_bin.startswith(b_root):
                                        pw_root = str(b_root)
                                        break

                    if not pipewire_bin:
                        pipewire_bin = shutil.which("pipewire")

                    if not pipewire_bin:
                        raise FileNotFoundError("PipeWire binary not found. Please install PipeWire on the host system or compile it in Settings → Software Engine.")

                    if not pw_root and pipewire_bin and os.path.isabs(pipewire_bin) and "/bin/" in pipewire_bin:
                        cand_prefix = pipewire_bin.split("/bin/")[0]
                        if os.path.isdir(os.path.join(cand_prefix, "lib")) or os.path.isdir(os.path.join(cand_prefix, "lib64")):
                            pw_root = cand_prefix

                    cmd, pw_config_path, pw_runtime_dir = self._build_pipewire_config_and_cmd(media_proc, pipewire_bin, session)
                    self.ephemeral_configs[process_id] = pw_config_path
                else:
                    # Determine which FFmpeg binary to use
                    ffmpeg_bin = self.ffmpeg_path  # Default fallback
                    ffmpeg_build_id = cfg.get("ffmpeg_build_id") or cfg.get("build_id")
                    if ffmpeg_build_id:
                        build = session.query(FfmpegBuild).get(ffmpeg_build_id)
                        if build:
                            cand_bin = getattr(build, "ffmpeg_binary", None)
                            if cand_bin and os.path.exists(cand_bin):
                                ffmpeg_bin = cand_bin
                                self.logger.info(f"Using profile-specific binary: {ffmpeg_bin}")
                            else:
                                self.logger.warning(
                                    f"Build ID {ffmpeg_build_id} is not a valid FFmpeg build "
                                    f"(software_type='{getattr(build, 'software_type', 'unknown')}', path='{getattr(build, 'binary_path', None)}'). "
                                    f"Falling back to default FFmpeg binary: {ffmpeg_bin}"
                                )

                    # Resolve and validate paths before starting
                    val_input = copy.deepcopy(cfg.get("input_config", {}))
                    val_output = copy.deepcopy(cfg.get("output_config", {}))
                    val_filter = copy.deepcopy(cfg.get("filter_config", {}) or {})
                    self._resolve_config_paths(val_input, val_output, val_filter)
                    self._validate_paths(val_input, val_output, val_filter)

                    segment_watcher = self._build_segment_watcher(process_id, media_proc, cfg)
                    if segment_watcher is not None:
                        segment_watcher.prepare()

                    cmd = self._build_ffmpeg_cmd(media_proc, ffmpeg_bin)

                proc_name = media_proc.name
                
                # Check if this FFmpeg process consumes or produces to a PipeWire Hub
                pw_provider_id = None
                if svc_type not in ("mediamtx_hub", "icecast_server", "pipewire_hub", "desktop", "kiosk_browser"):
                    check_targets = self._iter_pipewire_targets(cfg)
                    for c in check_targets:
                        if c.get("type") in ("pipewire", "pipewire_hub"):
                            cand_id = c.get("provider_service_id") or c.get("pipewire_service_id")
                            if cand_id:
                                try:
                                    pw_provider_id = int(cand_id)
                                    break
                                except (ValueError, TypeError):
                                    pass

                    if not pw_provider_id:
                        for c in check_targets:
                            if c.get("type") in ("pipewire", "pipewire_hub"):
                                pw_hubs = session.query(Service).filter(Service.service_type == "pipewire_hub").all()
                                if len(pw_hubs) == 1:
                                    pw_provider_id = pw_hubs[0].id
                                    break

                media_proc.last_started_config = {
                    "name": media_proc.name,
                    "config": copy.deepcopy(media_proc.config),
                }
                session.commit()  # Save changes and release write lock immediately!
                
            # Ensure log directory exists and prepare file permissions for progress/preview files
            os.makedirs(logs_dir, exist_ok=True)
            log_path = os.path.join(logs_dir, f"process_{process_id}.log")
            prepare_process_file_permissions(process_id=process_id, logger=self.logger)

            # 2. Spawn subprocess (outside of any database session locks)
            self.logger.info(f"Starting service '{proc_name}' ({svc_type}): {shlex.join(cmd)}")
            sub_env = {**os.environ, "FFMPEG_GUI_PROCESS_ID": str(process_id)}
            if pw_provider_id:
                sub_env["PULSE_SERVER"] = f"unix:/tmp/ffmpeg-gui/pipewire-{pw_provider_id}/pulse.sock"
                sub_env["PIPEWIRE_RUNTIME_DIR"] = f"/tmp/ffmpeg-gui/pipewire-{pw_provider_id}"
                sub_env["PULSE_RUNTIME_PATH"] = f"/tmp/ffmpeg-gui/pipewire-{pw_provider_id}"
            
            tail_start_offset = 0
            try:
                raw_cmd_str = shlex.join(cmd)
                config_path = os.environ.get("CONFIG_FILE_PATH", "/etc/ffmpeg-gui/ffmpeg-gui.conf")
                if not os.path.exists(config_path):
                    config_path = "ffmpeg-gui.conf"
                
                tz_pref = "utc"
                if os.path.exists(config_path):
                    try:
                        import configparser
                        c_parser = configparser.ConfigParser()
                        c_parser.read(config_path)
                        tz_pref = c_parser.get("logging", "timestamp_tz", fallback="utc")
                    except Exception:
                        pass
                
                if tz_pref == "local":
                    now_str = datetime.now().astimezone().isoformat()
                else:
                    from datetime import timezone
                    now_str = datetime.now(timezone.utc).isoformat()
                    if not now_str.endswith("Z") and not "+" in now_str:
                        now_str += "Z"

                if is_restart:
                    header_text = f"\n--- PROCESS RESTART AT {now_str} (Attempt {self.restart_counts.get(process_id, 1)}) ---\nEXACT CLI COMMAND:\n{raw_cmd_str}\n"
                    with open(log_path, "ab") as f:
                        f.write(header_text.encode("utf-8"))
                    for h_line in header_text.strip().splitlines():
                        if h_line.strip():
                            self._handle_log_msg(process_id, h_line.strip(), status_re=None)
                else:
                    header_text = f"--- PROCESS LAUNCH AT {now_str} ---\nEXACT CLI COMMAND:\n{raw_cmd_str}\n"
                    with open(log_path, "wb") as f:
                        f.write(header_text.encode("utf-8"))
                    for h_line in header_text.strip().splitlines():
                        if h_line.strip():
                            self._handle_log_msg(process_id, h_line.strip(), status_re=None)
                if os.path.exists(log_path):
                    tail_start_offset = os.path.getsize(log_path)
            except Exception as file_err:
                self.logger.error(f"Failed to prepare log file: {file_err}")
                
            spawn_lock = self._get_spawn_lock()
            async with spawn_lock:
                if svc_type in ("mediamtx_hub", "icecast_server", "pipewire_hub"):
                    prestarted_ptp_iface: Optional[str] = None
                    if svc_type == "pipewire_hub":
                        pw_pre_cfg = cfg.get("pipewire_config") or cfg
                        aes_pre_net = pw_pre_cfg.get("aes67_network", {})
                        pre_ptp_cfg = aes_pre_net.get("ptp", {})
                        if aes_pre_net.get("enabled") and aes_pre_net.get("interface") and pre_ptp_cfg.get("enabled"):
                            prestarted_ptp_iface = aes_pre_net["interface"]
                            await self._start_ptp4l_sidecar(
                                process_id, prestarted_ptp_iface, pre_ptp_cfg, logs_dir, is_restart=is_restart
                            )
                            from core.pipewire_config import PipeWireConfigGenerator
                            _, uds_ro_path = PipeWireConfigGenerator.get_ptp_uds_paths(process_id)
                            for _ in range(10):
                                if os.path.exists(uds_ro_path):
                                    break
                                await asyncio.sleep(0.05)

                        if pw_runtime_dir:
                            sub_env["PIPEWIRE_RUNTIME_DIR"] = pw_runtime_dir
                            sub_env["XDG_RUNTIME_DIR"] = pw_runtime_dir
                            sub_env["PULSE_RUNTIME_PATH"] = pw_runtime_dir
                        if pw_config_path:
                            sub_env["PIPEWIRE_CONFIG_NAME"] = pw_config_path
                        pw_debug_enabled = bool(debug_mode)
                        sub_env["PIPEWIRE_DEBUG"] = "3,mod.rtp-sink:1,mod.rtp-source:1" if pw_debug_enabled else "2,mod.rtp-sink:1,mod.rtp-source:1"
                        sub_env["PIPEWIRE_LOG_SYSTEMD"] = "false"
                        sub_env["PIPEWIRE_LOG"] = log_path
                        sub_env["PIPEWIRE_LOG_LINE"] = "false"
                        if pw_root and os.path.isdir(pw_root):
                            lib_dirs = [
                                os.path.join(pw_root, "lib"),
                                os.path.join(pw_root, "lib64"),
                                os.path.join(pw_root, "lib/x86_64-linux-gnu"),
                                os.path.join(pw_root, "lib/aarch64-linux-gnu")
                            ]
                            valid_libs = [p for p in lib_dirs if os.path.isdir(p)]
                            if valid_libs:
                                cur_ld = sub_env.get("LD_LIBRARY_PATH", "")
                                sub_env["LD_LIBRARY_PATH"] = ":".join(valid_libs + ([cur_ld] if cur_ld else []))

                            # Export SPA plugin directory and PipeWire module directory if present in build
                            for spa_cand in [os.path.join(pw_root, "lib/spa-0.2"), os.path.join(pw_root, "lib/x86_64-linux-gnu/spa-0.2")]:
                                if os.path.isdir(spa_cand):
                                    sub_env["SPA_PLUGIN_DIR"] = spa_cand
                                    break
                            for mod_cand in [os.path.join(pw_root, "lib/pipewire-0.3"), os.path.join(pw_root, "lib/x86_64-linux-gnu/pipewire-0.3")]:
                                if os.path.isdir(mod_cand):
                                    sub_env["PIPEWIRE_MODULE_DIR"] = mod_cand
                                    break
                    # Decouple stdout to file descriptor so the daemon survives parent reloads without SIGPIPE
                    log_file_handle = open(log_path, "ab", buffering=0)
                    proc = await asyncio.create_subprocess_exec(
                        *cmd,
                        stdout=log_file_handle,
                        stderr=asyncio.subprocess.STDOUT,
                        stdin=asyncio.subprocess.DEVNULL,
                        env=sub_env
                    )
                    try:
                        log_file_handle.close()
                    except Exception:
                        pass
                    self.processes[process_id] = proc
                    asyncio.create_task(self._file_log_tailer(process_id, log_path, proc=proc, start_offset=tail_start_offset))
                    if svc_type == "pipewire_hub":
                        # Fast startup check: verify PipeWire didn't immediately crash due to socket/lock conflict
                        await asyncio.sleep(0.15)
                        if proc.returncode is not None:
                            self.logger.error(
                                f"[PipeWire Hub #{process_id}] PipeWire process died immediately on startup (code: {proc.returncode}). Aborting companion daemon launch."
                            )
                            if prestarted_ptp_iface:
                                self._reap_orphan_ptp4l_for_service(process_id, prestarted_ptp_iface)
                                self.auxiliary_pids.pop(process_id, None)
                            return

                        from core.pipewire_matrix_supervisor import PipeWireMatrixSupervisor
                        supervisor = PipeWireMatrixSupervisor(process_id, self)
                        self.pipewire_supervisors[process_id] = supervisor
                        await supervisor.start()
                        asyncio.create_task(self._restart_dependent_pipewire_consumers(process_id))

                        # Managed AoIP Network Discovery supervisor
                        pw_full_cfg = cfg.get("pipewire_config") or cfg
                        aes_net = pw_full_cfg.get("aes67_network", {})
                        if aes_net.get("enabled"):
                            from core.aoip_discovery_supervisor import AoIpDiscoverySupervisor
                            aoip_sup = AoIpDiscoverySupervisor(process_id, self)
                            self.aoip_discovery_supervisors[process_id] = aoip_sup
                            await aoip_sup.start()

                        # Fallback: launch ptp4l if not already started pre-spawn
                        if aes_net.get("enabled") and aes_net.get("interface") and not prestarted_ptp_iface:
                            ptp_cfg = aes_net.get("ptp", {})
                            if ptp_cfg.get("enabled"):
                                await self._start_ptp4l_sidecar(process_id, aes_net["interface"], ptp_cfg, logs_dir, is_restart=is_restart)
                elif svc_type == "desktop":
                    # Clean up stale X11 lock file and socket if previous Xvfb crashed
                    x_lock_path = f"/tmp/.X{display_num}-lock"
                    x_sock_path = f"/tmp/.X11-unix/X{display_num}"
                    if os.path.exists(x_lock_path):
                        stale = False
                        try:
                            with open(x_lock_path, "r") as lf:
                                lpid_str = lf.read().strip()
                                if lpid_str:
                                    lpid = int(lpid_str)
                                    if not psutil.pid_exists(lpid):
                                        stale = True
                                else:
                                    stale = True
                        except Exception:
                            stale = True

                        if stale:
                            self.logger.warning(f"Cleaning stale X11 lock {x_lock_path} for display :{display_num}")
                            try:
                                os.remove(x_lock_path)
                            except Exception:
                                pass
                            if os.path.exists(x_sock_path):
                                try:
                                    os.remove(x_sock_path)
                                except Exception:
                                    pass

                    log_file_handle = open(log_path, "ab", buffering=0)
                    desktop_sub_env = {**sub_env, "DISPLAY": f":{display_num}"}
                    # 1. Spawn Xvfb
                    proc = await asyncio.create_subprocess_exec(
                        *cmd,
                        stdout=log_file_handle,
                        stderr=asyncio.subprocess.STDOUT,
                        stdin=asyncio.subprocess.DEVNULL,
                        env=desktop_sub_env
                    )
                    self.processes[process_id] = proc
                    try:
                        log_file_handle.close()
                    except Exception:
                        pass

                    # Wait for Xvfb display socket to appear (up to 5s)
                    display_socket = f"/tmp/.X11-unix/X{display_num}"
                    for _ in range(50):
                        if os.path.exists(display_socket):
                            break
                        await asyncio.sleep(0.1)

                    # 1. Spawn x11vnc as permanent X11 client
                    await self._spawn_x11vnc(
                        process_id=process_id,
                        display_num=display_num,
                        vnc_port=vnc_port,
                        log_path=log_path,
                        sub_env=desktop_sub_env
                    )

                    # 2. Allow deliberate settling window (1.5s) for slow/industrial systems
                    # and ensuring x11vnc has fully attached its RFB frame monitoring on the X server
                    await asyncio.sleep(1.5)

                    # 3. Configure root cursor and background canvas via xsetroot with active polling
                    if shutil.which("xsetroot"):
                        for attempt in range(10):
                            try:
                                xsetroot_proc = await asyncio.create_subprocess_exec(
                                    *xsetroot_cmd,
                                    stdout=asyncio.subprocess.DEVNULL,
                                    stderr=asyncio.subprocess.DEVNULL,
                                    env=desktop_sub_env
                                )
                                code = await asyncio.wait_for(xsetroot_proc.wait(), timeout=1.0)
                                if code == 0:
                                    self.logger.info(f"xsetroot canvas/cursor applied to display :{display_num} (attempt {attempt + 1})")
                                    break
                            except Exception as xr_err:
                                self.logger.debug(f"xsetroot attempt {attempt + 1} notice: {xr_err}")
                            await asyncio.sleep(0.2)

                    # 4. Disable screensaver via xset
                    if shutil.which("xset"):
                        try:
                            xset_proc = await asyncio.create_subprocess_exec(
                                *xset_cmd,
                                stdout=asyncio.subprocess.DEVNULL,
                                stderr=asyncio.subprocess.DEVNULL,
                                env=desktop_sub_env
                            )
                            await asyncio.wait_for(xset_proc.wait(), timeout=2.0)
                        except Exception as xset_err:
                            self.logger.warning(f"xset screensaver notice for display :{display_num}: {xset_err}")

                    asyncio.create_task(self._file_log_tailer(process_id, log_path, proc=proc, start_offset=tail_start_offset))
                elif svc_type == "kiosk_browser":
                    log_file_handle = open(log_path, "ab", buffering=0)
                    target_desk_subdevice = None
                    desktop_audio_backend = "alsa_loopback"
                    desktop_pw_service_id = None
                    desktop_pw_sink_id = None
                    with self.db_session_factory() as session:
                        from database.models import Service
                        s_obj = session.get(Service, int(process_id)) if hasattr(session, "get") else session.query(Service).get(int(process_id))
                        k_cfg = (s_obj.config or {}).get("kiosk_config", {}) if s_obj else {}
                        p_mode = str(k_cfg.get("profile_mode", "ephemeral")).lower()
                        desk_id = k_cfg.get("target_desktop_service_id") or k_cfg.get("desktop_service_id")
                        if desk_id:
                            desk_obj = session.get(Service, int(desk_id)) if hasattr(session, "get") else session.query(Service).get(int(desk_id))
                            if desk_obj:
                                d_cfg = (desk_obj.config or {}).get("desktop_config", desk_obj.config or {})
                                desktop_audio_backend = d_cfg.get("audio_backend", "alsa_loopback")
                                desktop_pw_service_id = d_cfg.get("pipewire_service_id")
                                desktop_pw_sink_id = d_cfg.get("pipewire_sink_id")
                                if d_cfg.get("alsa_subdevice") is not None:
                                    try:
                                        target_desk_subdevice = int(d_cfg.get("alsa_subdevice"))
                                    except (ValueError, TypeError):
                                        pass

                    if p_mode == "persistent":
                        kiosk_profile = os.path.abspath(f"data/kiosk_profiles/{process_id}")
                    else:
                        kiosk_profile = self.ephemeral_configs.get(process_id) or f"/tmp/kiosk_{process_id}"

                    cache_dir = os.path.join(kiosk_profile, "cache")
                    config_dir = os.path.join(kiosk_profile, "config")
                    data_dir = os.path.join(kiosk_profile, "data")
                    os.makedirs(cache_dir, exist_ok=True)
                    os.makedirs(config_dir, exist_ok=True)
                    os.makedirs(data_dir, exist_ok=True)

                    is_chromium = any(c in " ".join(cmd[:2]).lower() for c in ("chrome", "chromium"))

                    asound_cfg_file = os.path.join(kiosk_profile, "asound.conf")
                    kiosk_sub_env = {
                        **sub_env,
                        "DISPLAY": f":{display_num}",
                        "HOME": kiosk_profile,
                        "XDG_CACHE_HOME": cache_dir,
                        "XDG_CONFIG_HOME": config_dir,
                        "XDG_DATA_HOME": data_dir,
                        "NO_AT_BRIDGE": "1",
                        "GTK_A11Y": "none",
                        "GTK_MODULES": "",
                        "MOZ_NO_REMOTE": "1",
                    }
                    if os.path.exists(asound_cfg_file):
                        asoundrc_file = os.path.join(kiosk_profile, ".asoundrc")
                        if not os.path.exists(asoundrc_file):
                            try:
                                shutil.copy2(asound_cfg_file, asoundrc_file)
                            except Exception:
                                pass

                    if desktop_audio_backend == "pipewire_hub" and desktop_pw_service_id:
                        kiosk_sub_env["PULSE_SERVER"] = f"unix:/tmp/ffmpeg-gui/pipewire-{desktop_pw_service_id}/pulse.sock"
                        kiosk_sub_env["PIPEWIRE_RUNTIME_DIR"] = f"/tmp/ffmpeg-gui/pipewire-{desktop_pw_service_id}"
                        kiosk_sub_env["PULSE_RUNTIME_PATH"] = f"/tmp/ffmpeg-gui/pipewire-{desktop_pw_service_id}"
                        if desktop_pw_sink_id:
                            kiosk_sub_env["PULSE_SINK"] = str(desktop_pw_sink_id)
                        kiosk_sub_env["PULSE_PROP"] = f"node.name=kiosk_{process_id} application.name=kiosk_{process_id} media.role=browser"

                        if is_chromium:
                            kiosk_sub_env["DBUS_SESSION_BUS_ADDRESS"] = "disabled:"
                        else:
                            kiosk_sub_env.pop("DBUS_SESSION_BUS_ADDRESS", None)
                            kiosk_sub_env.pop("AT_SPI_BUS_ADDRESS", None)
                    else:
                        if is_chromium:
                            # Chromium natively supports "disabled:" to suppress D-Bus autolaunch without error
                            kiosk_sub_env["DBUS_SESSION_BUS_ADDRESS"] = "disabled:"
                        else:
                            # For Firefox/Gecko, ensure any DBus session or AT-SPI addresses are purged so dbus-launch (dbus-x11) can autolaunch cleanly
                            kiosk_sub_env.pop("DBUS_SESSION_BUS_ADDRESS", None)
                            kiosk_sub_env.pop("AT_SPI_BUS_ADDRESS", None)

                            # Configure apulse audio routing to isolated ALSA Loopback subdevice
                            if target_desk_subdevice is not None:
                                alsa_subdevice = target_desk_subdevice
                            elif os.path.exists(asound_cfg_file):
                                try:
                                    with open(asound_cfg_file, "r", encoding="utf-8") as acf:
                                        sub_match = re.search(r"hw:Loopback,0,(\d+)", acf.read())
                                        alsa_subdevice = int(sub_match.group(1)) if sub_match else (int(display_num) % 8)
                                except Exception:
                                    alsa_subdevice = int(display_num) % 8
                            else:
                                alsa_subdevice = int(display_num) % 8

                            kiosk_sub_env["APULSE_PLAYBACK_DEVICE"] = f"plughw:Loopback,0,{alsa_subdevice}"
                            kiosk_sub_env["APULSE_CAPTURE_DEVICE"] = f"plughw:Loopback,0,{alsa_subdevice}"

                            # Ensure LD_LIBRARY_PATH includes apulse multiarch libraries if present
                            apulse_lib_dirs = [
                                "/usr/lib/x86_64-linux-gnu/apulse",
                                "/usr/lib/aarch64-linux-gnu/apulse",
                                "/usr/lib/apulse",
                                "/usr/local/lib/apulse",
                            ]
                            found_apulse_lib = next((p for p in apulse_lib_dirs if os.path.isdir(p)), None)
                            if found_apulse_lib:
                                existing_ld = kiosk_sub_env.get("LD_LIBRARY_PATH", "")
                                kiosk_sub_env["LD_LIBRARY_PATH"] = f"{found_apulse_lib}:{existing_ld}".rstrip(":")
                    proc = await asyncio.create_subprocess_exec(
                        *cmd,
                        stdout=log_file_handle,
                        stderr=asyncio.subprocess.STDOUT,
                        stdin=asyncio.subprocess.DEVNULL,
                        env=kiosk_sub_env
                    )
                    self.processes[process_id] = proc
                    try:
                        log_file_handle.close()
                    except Exception:
                        pass
                    asyncio.create_task(self._file_log_tailer(process_id, log_path, proc=proc, start_offset=tail_start_offset))
                    asyncio.create_task(self._ensure_kiosk_fullscreen(display_num))
                else:
                    proc = await asyncio.create_subprocess_exec(
                        *cmd,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.STDOUT,
                        stdin=asyncio.subprocess.PIPE,
                        env=sub_env
                    )
                    self.processes[process_id] = proc
                    # Start log reader IMMEDIATELY to capture early startup errors or exit messages
                    asyncio.create_task(self._log_reader(process_id, proc, log_path=log_path))
                    if segment_watcher is not None:
                        old_watcher = self.segment_watchers.pop(process_id, None)
                        if old_watcher:
                            try:
                                await old_watcher.stop_and_finalize()
                            except Exception:
                                pass
                        segment_watcher.start()
                        self.segment_watchers[process_id] = segment_watcher
                
                # Short hardware initialization grace gap to allow CUDA / DeckLink / NVENC drivers to bind
                await asyncio.sleep(1.0)
            
            # 3. Update PID and status in a second short database transaction
            with self.db_session_factory() as session:
                from database.models import Service
                media_proc = session.query(Service).get(process_id)
                if media_proc:
                    media_proc.pid = proc.pid
                    media_proc.status = 'running'
                    media_proc.last_error = None
                    media_proc.last_start = datetime.utcnow()
                    media_proc.fps = "0"
                    media_proc.bitrate = "0 kb/s"
                    media_proc.speed = "0x"
                    media_proc.cpu_usage = 0
                    media_proc.ram_usage = 0
                    if isinstance(media_proc.config, dict) and "last_manual_stop_at" in media_proc.config:
                        updated_cfg = dict(media_proc.config)
                        updated_cfg.pop("last_manual_stop_at", None)
                        media_proc.config = updated_cfg
                    session.commit()
            
            # Start watchdog task
            self.watchdog_tasks[process_id] = asyncio.create_task(self._watchdog(process_id, proc))
            self.notify_pipewire_matrix_change()
            
        except Exception as e:
            self.logger.exception(f"Failed to start process {process_id} ({svc_name})")
            _record_startup_error(str(e))
            from core.resource_lock_manager import resource_lock_manager
            resource_lock_manager.release_lock("service", process_id)
            tracked_err_leases = self.active_remote_leases.pop(process_id, [])
            if tracked_err_leases:
                try:
                    with self.db_session_factory() as err_session:
                        await self._release_remote_lease_targets(err_session, process_id, tracked_err_leases)
                except Exception:
                    pass
            await self.stop_unused_dependencies(process_id, allow_auto_stop=True)
            ephem = self.ephemeral_configs.pop(process_id, None)
            if ephem and os.path.exists(ephem):
                try:
                    if os.path.isdir(ephem):
                        shutil.rmtree(ephem, ignore_errors=True)
                    else:
                        os.remove(ephem)
                        ssl_bundle = f"{ephem}.ssl.pem"
                        if os.path.exists(ssl_bundle):
                            os.remove(ssl_bundle)
                except Exception:
                    pass
            pw_rdir = f"/tmp/ffmpeg-gui/pipewire-{process_id}"
            if os.path.exists(pw_rdir):
                try:
                    shutil.rmtree(pw_rdir, ignore_errors=True)
                except Exception:
                    pass
            ptp_conf = f"/dev/shm/ptp4l_{process_id}.conf"
            if os.path.exists(ptp_conf):
                try:
                    os.remove(ptp_conf)
                except Exception:
                    pass
            self.ephemeral_configs.pop(f"ptp_{process_id}", None)
            raise

    def _log_watchdog_audit(self, action: str, process_id: int, process_name: str, details: str):
        """Record automated watchdog/signal/fallback state transition in audit_logs."""
        try:
            try:
                from core.audit_logger import audit_logger
            except ImportError:
                from backend.core.audit_logger import audit_logger
            audit_logger.log(
                action=action,
                target_type="service",
                target_id=process_id,
                target_name=process_name,
                channel="watchdog",
                username="watchdog",
                ip_address="127.0.0.1",
                details=details,
            )
        except Exception as audit_err:
            self.logger.debug(f"Watchdog audit log failed for service {process_id} ({action}): {audit_err}")

    def notify_service_crash(self, process_id: int, process_name: str, exit_code: int = 1, is_initial_crash: bool = True):
        from core.notification_manager import NotificationManager
        nm = NotificationManager()
        if nm.is_service_muted(process_id):
            self.logger.debug(f"Suppressing crash email notification for muted service {process_id} ({process_name})")
            return
        if nm.is_enabled() and nm.config.get("notify_service_failures", True):
            if nm.should_notify_service_failure(proc_id=process_id, proc_name=process_name, is_initial_crash=is_initial_crash, is_recovered=False):
                nm.enqueue_notification({
                    "subject": f"[FFmpeg-GUI Alert] Service Failure: {process_name}",
                    "body": f"Service '{process_name}' (ID: {process_id}) failed/crashed unexpectedly with exit code {exit_code}."
                })

    def notify_service_recovery(self, process_id: int, process_name: str):
        from core.notification_manager import NotificationManager
        nm = NotificationManager()
        if nm.is_service_muted(process_id):
            self.logger.debug(f"Suppressing recovery email notification for muted service {process_id} ({process_name})")
            return
        if nm.is_enabled() and nm.config.get("notify_service_failures", True):
            if nm.should_notify_service_failure(proc_id=process_id, proc_name=process_name, is_initial_crash=False, is_recovered=True):
                nm.enqueue_notification({
                    "subject": f"[FFmpeg-GUI Alert] Service Recovered: {process_name}",
                    "body": f"Service '{process_name}' (ID: {process_id}) has successfully recovered and is running."
                })

    def notify_service_exhausted(self, process_id: int, process_name: str, retries: int):
        from core.notification_manager import NotificationManager
        nm = NotificationManager()
        if nm.is_service_muted(process_id):
            self.logger.debug(f"Suppressing retry-exhausted email notification for muted service {process_id} ({process_name})")
            return
        if nm.is_enabled() and nm.config.get("notify_service_failures", True):
            nm.enqueue_notification({
                "subject": f"[FFmpeg-GUI Alert] Service Failed (Max Retries Reached): {process_name}",
                "body": f"Service '{process_name}' (ID: {process_id}) failed to start after exhausting all {retries} automatic restart attempts. Service stopped."
            })

    async def stop_process(self, process_id: int, graceful: bool = True, is_restart: bool = False, stop_origin: str = "system", ha_demotion: bool = False):
        self.terminal_failures.discard(process_id)
        self.stopping_processes.add(process_id)
        try:
            await self._release_failover_lease_if_active(process_id)
            self.signal_watchdog_states.pop(process_id, None)
            try:
                from core.zmq_controller import cleanup_zmq_socket
            except ImportError:
                from backend.core.zmq_controller import cleanup_zmq_socket
            cleanup_zmq_socket(process_id)
            watchdog_task = self.watchdog_tasks.pop(process_id, None)
            if watchdog_task:
                try:
                    watchdog_task.cancel()
                    await watchdog_task
                except (asyncio.CancelledError, Exception):
                    pass

            pending = self.pending_restarts.pop(process_id, None)
            if pending:
                try:
                    pending.cancel()
                    await pending
                except (asyncio.CancelledError, Exception):
                    pass

            # Determine target PID
            target_pid = None
            proc = self.processes.get(process_id)
            if proc and hasattr(proc, 'pid') and proc.pid:
                target_pid = proc.pid
            else:
                target_pid = self.reattached_pids.pop(process_id, None)
                if not target_pid:
                    try:
                        with self.db_session_factory() as session:
                            from database.models import Service
                            s = session.query(Service).get(process_id)
                            if s and s.pid:
                                target_pid = s.pid
                    except Exception:
                        pass

            if target_pid:
                self.stopped_pids.add(target_pid)

            self.restart_counts.pop(process_id, None)
            
            if proc:
                is_same_loop = getattr(proc, '_loop', None) is asyncio.get_running_loop()
                if graceful:
                    if proc.stdin and is_same_loop:
                        try:
                            proc.stdin.write(b'q')
                            await proc.stdin.drain()
                        except Exception:
                            pass
                    
                    if is_same_loop:
                        try:
                            await asyncio.wait_for(proc.wait(), timeout=1.5)
                        except (asyncio.TimeoutError, RuntimeError, Exception):
                            pass
                    else:
                        if target_pid and psutil.pid_exists(target_pid):
                            try:
                                p = psutil.Process(target_pid)
                                await asyncio.to_thread(p.wait, timeout=1.5)
                            except Exception:
                                pass
                
                is_alive = (proc.returncode is None) or (bool(target_pid) and psutil.pid_exists(target_pid))
                if is_alive:
                    try:
                        proc.terminate()
                    except Exception:
                        if target_pid:
                            try:
                                import signal
                                os.kill(target_pid, signal.SIGTERM)
                            except Exception:
                                pass
                    
                    if is_same_loop:
                        try:
                            await asyncio.wait_for(proc.wait(), timeout=2.0)
                        except (asyncio.TimeoutError, RuntimeError, Exception):
                            self.logger.warning(f"Process {process_id} ignored SIGTERM or cross-loop wait failed. Escalating to SIGKILL.")
                        except Exception as e:
                            self.logger.warning(f"Error terminating process {process_id}: {e}")
                    else:
                        if target_pid and psutil.pid_exists(target_pid):
                            try:
                                p = psutil.Process(target_pid)
                                await asyncio.to_thread(p.wait, timeout=2.0)
                            except Exception:
                                pass
                
                is_alive = (proc.returncode is None) or (bool(target_pid) and psutil.pid_exists(target_pid))
                if is_alive:
                    try:
                        proc.kill()
                    except Exception:
                        if target_pid:
                            try:
                                import signal
                                os.kill(target_pid, signal.SIGKILL)
                            except Exception:
                                pass
                    
                    if is_same_loop:
                        try:
                            await asyncio.wait_for(proc.wait(), timeout=2.0)
                        except Exception as e:
                            self.logger.error(f"Failed to kill process {process_id}: {e}")
                    else:
                        if target_pid and psutil.pid_exists(target_pid):
                            try:
                                p = psutil.Process(target_pid)
                                await asyncio.to_thread(p.wait, timeout=2.0)
                            except Exception:
                                pass
                
                if process_id in self.processes:
                    del self.processes[process_id]

            # Always clear process tracking map (e.g. reattached marker self.processes[id] = None)
            self.processes.pop(process_id, None)
            self.mediamtx_stats_cache.pop(process_id, None)

            seg_watcher = self.segment_watchers.pop(process_id, None)
            if seg_watcher:
                try:
                    await seg_watcher.stop_and_finalize()
                except Exception as sw_err:
                    self.logger.warning(f"Failed finalizing segment watcher for service {process_id}: {sw_err}")

            # Terminate any auxiliary child processes (e.g. x11vnc for desktop services)
            aux_procs = self.auxiliary_processes.pop(process_id, [])
            for aux in aux_procs:
                if aux and aux.returncode is None:
                    try:
                        if graceful:
                            aux.terminate()
                        else:
                            aux.kill()
                    except Exception:
                        pass
            if aux_procs:
                try:
                    same_loop_aux = [
                        aux for aux in aux_procs 
                        if aux and aux.returncode is None and getattr(aux, '_loop', None) is asyncio.get_running_loop()
                    ]
                    if same_loop_aux:
                        await asyncio.wait_for(
                            asyncio.gather(*(aux.wait() for aux in same_loop_aux), return_exceptions=True),
                            timeout=2.0
                        )
                except Exception:
                    pass
                for aux in aux_procs:
                    if aux and aux.returncode is None:
                        try:
                            aux.kill()
                        except Exception:
                            pass

            # Also terminate any auxiliary PIDs tracked by PID (e.g. reattached x11vnc)
            aux_pids = self.auxiliary_pids.pop(process_id, [])
            for aux_pid in aux_pids:
                if psutil.pid_exists(aux_pid):
                    try:
                        ap = psutil.Process(aux_pid)
                        if graceful:
                            ap.terminate()
                        else:
                            ap.kill()
                    except Exception:
                        pass
            if aux_pids:
                try:
                    alive_aux = [psutil.Process(p) for p in aux_pids if psutil.pid_exists(p)]
                    if alive_aux:
                        _, still_alive = psutil.wait_procs(alive_aux, timeout=1.0)
                        for ap in still_alive:
                            try: ap.kill()
                            except Exception: pass
                except Exception:
                    pass

            # Direct OS process termination for reattached processes or surviving PIDs
            if target_pid and psutil.pid_exists(target_pid):
                try:
                    p = psutil.Process(target_pid)
                    children = p.children(recursive=True)
                    if graceful:
                        p.terminate()
                        for c in children:
                            try: c.terminate()
                            except Exception: pass
                        _, still_alive = psutil.wait_procs([p] + children, timeout=1.5)
                    else:
                        still_alive = [p] + children

                    for remaining in still_alive:
                        try:
                            remaining.kill()
                        except Exception:
                            pass
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    try:
                        import signal
                        os.kill(target_pid, signal.SIGTERM if graceful else signal.SIGKILL)
                        if graceful:
                            await asyncio.sleep(0.5)
                            if psutil.pid_exists(target_pid):
                                os.kill(target_pid, signal.SIGKILL)
                    except Exception:
                        pass

            # Clean up ephemeral RAM configuration file or browser profile directory if present
            ephem = self.ephemeral_configs.pop(process_id, None)
            if ephem and os.path.exists(ephem):
                try:
                    if os.path.isdir(ephem):
                        shutil.rmtree(ephem, ignore_errors=True)
                    else:
                        os.remove(ephem)
                        ssl_bundle = f"{ephem}.ssl.pem"
                        if os.path.exists(ssl_bundle):
                            os.remove(ssl_bundle)
                except Exception:
                    pass

            # Clean up PipeWire runtime directory and sockets if present
            pw_runtime_dir = f"/tmp/ffmpeg-gui/pipewire-{process_id}"
            if os.path.exists(pw_runtime_dir):
                try:
                    shutil.rmtree(pw_runtime_dir, ignore_errors=True)
                except Exception:
                    pass

            # Clean up ptp4l configuration if present
            ptp_conf = f"/dev/shm/ptp4l_{process_id}.conf"
            if os.path.exists(ptp_conf):
                try:
                    os.remove(ptp_conf)
                except Exception:
                    pass
            ptp_ephem = self.ephemeral_configs.pop(f"ptp_{process_id}", None)
            if ptp_ephem and os.path.exists(ptp_ephem):
                try:
                    os.remove(ptp_ephem)
                except Exception:
                    pass
            # Clean up ephemeral UDS sockets created for ptp4l in /dev/shm or /tmp
            shm_dir = "/dev/shm" if os.path.exists("/dev/shm") and os.access("/dev/shm", os.W_OK) else "/tmp"
            for uds_f in [os.path.join(shm_dir, f"ptp4l_{process_id}.uds"), os.path.join(shm_dir, f"ptp4lro_{process_id}.uds")]:
                if os.path.exists(uds_f):
                    try:
                        os.remove(uds_f)
                    except Exception:
                        pass

            cleanup_rogue_processes(process_id=process_id)

            # Unmark pinned state if stopped intentionally
            from core.dependency_manager import dependency_manager
            if not is_restart:
                dependency_manager.unmark_pinned(process_id)
                self.watchdog_telemetry.reset(process_id)

            allow_stop_deps = True
            pw_release_svc_id = None
            kiosk_pw_release_svc_id = None
            with self.db_session_factory() as session:
                from database.models import Service
                media_proc = session.query(Service).get(process_id)
                if media_proc:
                    allow_stop_deps = getattr(media_proc, 'allow_auto_stop_deps', True)
                    media_proc.status = 'restarting' if is_restart else 'stopped'
                    media_proc.pid = None
                    media_proc.cpu_usage = 0
                    media_proc.ram_usage = 0
                    media_proc.fps = "0"
                    media_proc.bitrate = "0 kb/s"
                    media_proc.speed = "0x"
                    media_proc.last_stop = datetime.utcnow()
                    media_proc.restart_count = 0
                    if not is_restart and stop_origin == "manual":
                        from utils.datetime_utils import format_utc_iso
                        updated_cfg = dict(media_proc.config or {})
                        updated_cfg["last_manual_stop_at"] = format_utc_iso(media_proc.last_stop)
                        media_proc.config = updated_cfg
                    session.commit()

                    if media_proc.service_type == "pipewire_hub":
                        pw_cfg = (media_proc.config or {}).get("pipewire_config") or media_proc.config or {}
                        nic = pw_cfg.get("aes67_network", {}).get("interface")
                        if nic:
                            from core.resource_lock_manager import resource_manager
                            resource_manager.release_resource("network_interface", nic, owner_type="service", owner_id=process_id)
                        self._reap_orphan_pipewire_for_service(process_id)
                        self._reap_orphan_ptp4l_for_service(process_id)

                    if getattr(media_proc, "service_type", None) == "desktop":
                        d_cfg = (media_proc.config or {}).get("desktop_config", media_proc.config or {})
                        if d_cfg.get("audio_backend") == "pipewire_hub" and d_cfg.get("pipewire_service_id"):
                            pw_release_svc_id = d_cfg.get("pipewire_service_id")

                    if getattr(media_proc, "service_type", None) == "kiosk_browser":
                        k_cfg = (media_proc.config or {}).get("kiosk_config", {})
                        target_desk_id = k_cfg.get("target_desktop_service_id") or k_cfg.get("desktop_service_id")
                        if target_desk_id:
                            try:
                                desk_svc_id_int = int(target_desk_id)
                                desk_svc = session.get(Service, desk_svc_id_int) if hasattr(session, "get") else session.query(Service).get(desk_svc_id_int)
                                if desk_svc:
                                    d_cfg = (desk_svc.config or {}).get("desktop_config", desk_svc.config or {})
                                    if d_cfg.get("audio_backend") == "pipewire_hub" and d_cfg.get("pipewire_service_id"):
                                        kiosk_pw_release_svc_id = d_cfg.get("pipewire_service_id")
                            except (ValueError, TypeError):
                                pass

            if pw_release_svc_id is not None:
                try:
                    await self.release_lease(int(pw_release_svc_id), lease_holder=f"desktop:{process_id}", allow_auto_stop=(not is_restart))
                except Exception as pw_err:
                    self.logger.warning(f"Failed to release PipeWire lease for desktop {process_id}: {pw_err}")

            if kiosk_pw_release_svc_id is not None:
                try:
                    await self.release_lease(int(kiosk_pw_release_svc_id), lease_holder=f"kiosk:{process_id}", allow_auto_stop=(not is_restart))
                except Exception as pw_err:
                    self.logger.warning(f"Failed to release PipeWire lease for kiosk {process_id}: {pw_err}")

            # Stop associated PipeWireMatrixSupervisor and AoIpDiscoverySupervisor if stopping a pipewire_hub
            pw_sup = self.pipewire_supervisors.pop(process_id, None)
            if pw_sup:
                try:
                    await pw_sup.stop()
                except Exception as sup_err:
                    self.logger.warning(f"Error stopping PipeWire supervisor for hub {process_id}: {sup_err}")

            aoip_sup = self.aoip_discovery_supervisors.pop(process_id, None)
            if aoip_sup:
                try:
                    await aoip_sup.stop()
                except Exception as sup_err:
                    self.logger.warning(f"Error stopping AoIP discovery supervisor for hub {process_id}: {sup_err}")

            # Stop any auto-managed dependencies that are no longer needed
            await self.stop_unused_dependencies(process_id, allow_auto_stop=allow_stop_deps)
            self.notify_pipewire_matrix_change()

            # Release remote peer lease(s) & publisher locks (including stale paths on restart)
            from core.resource_lock_manager import resource_lock_manager
            with self.db_session_factory() as session:
                from database.models import Service
                svc_remote = session.get(Service, process_id)
                cfg_remote = (svc_remote.config or {}) if svc_remote else {}
                out_cfg_remote = ((cfg_remote.get("output_config") or (svc_remote.output_config if svc_remote else None)) or {})
                in_cfg_remote = ((cfg_remote.get("input_config") or (svc_remote.input_config if svc_remote else None)) or {})

                tracked_leases = list(self.active_remote_leases.get(process_id) or [])
                if not tracked_leases and svc_remote and isinstance(svc_remote.last_started_config, dict):
                    last_cfg = svc_remote.last_started_config.get("config") or {}
                    tracked_leases = self._extract_service_remote_leases(
                        last_cfg,
                        last_cfg.get("output_config"),
                        last_cfg.get("input_config"),
                    )
                if not tracked_leases and svc_remote:
                    tracked_leases = self._extract_service_remote_leases(cfg_remote, out_cfg_remote, in_cfg_remote)

                if not is_restart:
                    self.active_remote_leases.pop(process_id, None)
                    await self._release_remote_lease_targets(session, process_id, tracked_leases)
                    resource_lock_manager.release_lock("service", process_id)
                else:
                    next_leases = self._extract_service_remote_leases(cfg_remote, out_cfg_remote, in_cfg_remote) if svc_remote else []
                    stale_leases = [t for t in tracked_leases if t not in next_leases]
                    if stale_leases:
                        await self._release_remote_lease_targets(session, process_id, stale_leases)
                        remaining = [t for t in tracked_leases if t in next_leases]
                        if remaining:
                            self.active_remote_leases[process_id] = remaining
                        else:
                            self.active_remote_leases.pop(process_id, None)
                    next_info = resource_lock_manager.extract_resource_info(out_cfg_remote) if svc_remote else None
                    resource_lock_manager.release_stale_locks(
                        "service",
                        process_id,
                        keep_key=next_info["key"] if next_info else None,
                    )
        finally:
            self.stopping_processes.discard(process_id)

    async def stop_all_processes(self, graceful: bool = True):
        """Cleanly stops all active managed child processes (MediaMTX, FFmpeg, Icecast)."""
        self.logger.info("ProcessManager: Stopping all active child processes...")
        
        active_ids = set(self.processes.keys())
        try:
            with self.db_session_factory() as session:
                from database.models import Service
                running_db = session.query(Service).filter(Service.status.in_(["running", "starting", "restarting"])).all()
                for r in running_db:
                    active_ids.add(r.id)
        except Exception as e:
            self.logger.error(f"Error querying active services for stop_all_processes: {e}")

        if active_ids:
            # Shield ALSA hardware mailbox from telemetry during mass shutdown
            async with alsa_manager.hardware_busy_guard():
                # Group processes by ALSA card index
                alsa_card_groups: Dict[int, List[int]] = {}
                non_alsa_ids: List[int] = []

                # Query configs if available
                service_configs = {}
                try:
                    with self.db_session_factory() as session:
                        from database.models import Service
                        svcs = session.query(Service).filter(Service.id.in_(active_ids)).all()
                        for s in svcs:
                            service_configs[s.id] = s.config or {}
                except Exception as e:
                    self.logger.debug(f"Could not load service configs for ALSA grouping: {e}")

                for pid in active_ids:
                    cfg = service_configs.get(pid)
                    proc_entry = self.processes.get(pid)
                    real_pid = getattr(proc_entry, "pid", None) or self.reattached_pids.get(pid)
                    card_idx = alsa_manager.detect_alsa_card_index(config=cfg, pid=real_pid)
                    if card_idx is not None:
                        alsa_card_groups.setdefault(card_idx, []).append(pid)
                    else:
                        non_alsa_ids.append(pid)

                stop_tasks = []

                # Non-ALSA processes can be stopped concurrently without hardware contention
                if non_alsa_ids:
                    stop_tasks.append(
                        asyncio.gather(*[self.stop_process(pid, graceful=graceful, is_restart=False) for pid in non_alsa_ids], return_exceptions=True)
                    )

                # For each physical ALSA card, stagger process teardown sequentially (250-330ms delay) to avoid DSP PCI collision
                for card_idx, card_pids in alsa_card_groups.items():
                    async def _staggered_card_stop(pids: List[int], c_idx: int):
                        for i, pid in enumerate(pids):
                            try:
                                await self.stop_process(pid, graceful=graceful, is_restart=False)
                            except Exception as stop_err:
                                self.logger.warning(f"Error stopping process {pid} on ALSA card {c_idx}: {stop_err}")
                            if i < len(pids) - 1:
                                await asyncio.sleep(0.30)  # ~3 processes/sec stagger delay

                    stop_tasks.append(_staggered_card_stop(card_pids, card_idx))

                await asyncio.gather(*stop_tasks, return_exceptions=True)

        # Final sweep to guarantee no rogue child processes remain in OS
        try:
            cleanup_rogue_processes(active_pids=set())
        except Exception as e:
            self.logger.debug(f"Final rogue process cleanup sweep encountered: {e}")

        self.logger.info("ProcessManager: All child processes have been stopped cleanly.")

    async def restart_process(self, process_id: int):
        """Restarts a process cleanly preserving its pinned state and logs."""
        async with alsa_manager.hardware_busy_guard():
            await self.stop_process(process_id, is_restart=True)
            await asyncio.sleep(0.5)
            await self.start_process(process_id, is_restart=True)

    async def _restart_dependent_pipewire_consumers(self, hub_id: int):
        """
        Restarts running FFmpeg processes and Kiosk browsers that consume or publish audio to this PipeWire Hub,
        allowing them to reconnect to the newly spawned PulseAudio socket.
        """
        pulse_sock = f"/tmp/ffmpeg-gui/pipewire-{hub_id}/pulse.sock"
        for _ in range(30):
            if os.path.exists(pulse_sock):
                break
            await asyncio.sleep(0.1)

        dependent_pids: List[int] = []

        def is_alive(proc_id: int) -> bool:
            proc = self.processes.get(proc_id)
            target_pid = self.reattached_pids.get(proc_id)
            return (proc is not None and getattr(proc, "returncode", None) is None) or (bool(target_pid) and psutil.pid_exists(target_pid))

        try:
            with self.db_session_factory() as session:
                from database.models import Service, ServiceDependency

                all_hubs = session.query(Service).filter(Service.service_type == "pipewire_hub").all()
                is_single_hub = (len(all_hubs) == 1 and all_hubs[0].id == hub_id)

                # 1. Dependency table query
                deps = session.query(ServiceDependency).filter(
                    ServiceDependency.provider_service_id == hub_id,
                    ServiceDependency.consumer_type == "service"
                ).all()
                for dep in deps:
                    if dep.consumer_id != hub_id and is_alive(dep.consumer_id):
                        c_svc = session.get(Service, dep.consumer_id) if hasattr(session, "get") else session.query(Service).get(dep.consumer_id)
                        if c_svc and getattr(c_svc, "service_type", None) not in (
                            "mediamtx_hub", "icecast_server", "pipewire_hub", "desktop"
                        ):
                            if dep.consumer_id not in dependent_pids:
                                dependent_pids.append(dep.consumer_id)

                # 2. Config query across all active processes
                active_ids = {pid for pid in list(self.processes.keys()) + list(self.reattached_pids.keys()) if is_alive(pid) and pid != hub_id}
                candidate_ids = [pid for pid in active_ids if pid not in dependent_pids]
                if candidate_ids:
                    running_svcs = session.query(Service).filter(
                        Service.id.in_(candidate_ids),
                        ~Service.service_type.in_(["mediamtx_hub", "icecast_server", "pipewire_hub", "desktop"])
                    ).all()
                    for svc in running_svcs:
                        s_type = getattr(svc, "service_type", "ffmpeg_stream")
                        if s_type == "kiosk_browser":
                            k_cfg = (svc.config or {}).get("kiosk_config", svc.config or {})
                            desk_id = k_cfg.get("target_desktop_service_id") or k_cfg.get("desktop_service_id")
                            if desk_id:
                                desk_svc = session.get(Service, int(desk_id)) if hasattr(session, "get") else session.query(Service).get(int(desk_id))
                                if desk_svc:
                                    d_cfg = (desk_svc.config or {}).get("desktop_config", desk_svc.config or {})
                                    if d_cfg.get("audio_backend") == "pipewire_hub":
                                        pw_id = d_cfg.get("pipewire_service_id")
                                        if (pw_id and int(pw_id) == hub_id) or (not pw_id and is_single_hub):
                                            if svc.id not in dependent_pids:
                                                dependent_pids.append(svc.id)
                        else:
                            cfg = svc.config or {}
                            for c in self._iter_pipewire_targets(cfg):
                                if c.get("type") in ("pipewire", "pipewire_hub"):
                                    cand_id = c.get("provider_service_id") or c.get("pipewire_service_id")
                                    if (cand_id and int(cand_id) == hub_id) or (not cand_id and is_single_hub):
                                        if svc.id not in dependent_pids:
                                            dependent_pids.append(svc.id)
                                        break
        except Exception as q_err:
            self.logger.warning(f"Error querying dependent PipeWire consumers for hub {hub_id}: {q_err}")

        if not dependent_pids:
            return

        self.logger.info(
            f"[ProcessManager] Reconnecting {len(dependent_pids)} running consumer(s) "
            f"to restarted PipeWire Hub #{hub_id}: {dependent_pids}"
        )

        for c_id in dependent_pids:
            try:
                self.logger.info(f"[ProcessManager] Cascading restart for consumer service #{c_id} (PipeWire Hub #{hub_id})")
                await self.restart_process(c_id)
            except Exception as c_err:
                self.logger.warning(f"[ProcessManager] Failed restarting dependent consumer service #{c_id}: {c_err}")

    # Backward compatibility alias
    _restart_dependent_ffmpeg_consumers = _restart_dependent_pipewire_consumers

    def _resolve_storage_path(self, storage_id: Optional[int], relative_path: Optional[str]) -> Optional[str]:
        if not storage_id:
            return None
        with self.db_session_factory() as session:
            from database.models import Storage
            storage = session.query(Storage).get(storage_id)
            if storage and storage.path:
                return os.path.join(storage.path, relative_path or '')
        return None

    def _resolve_config_paths(self, input_cfg: dict, output_cfg: dict, filter_cfg: dict):
        from core.builders.ffmpeg_builder import FFmpegCommandBuilder
        FFmpegCommandBuilder._resolve_config_paths(
            input_cfg, output_cfg, filter_cfg, db_session_factory=self.db_session_factory
        )

    def _validate_paths(self, input_cfg: dict, output_cfg: dict, filter_cfg: dict):
        inputs = []
        if 'input1' in input_cfg:
            inputs.append(input_cfg['input1'])
            if input_cfg.get('use_secondary_input') and 'input2' in input_cfg:
                inputs.append(input_cfg['input2'])
        else:
            inputs.append(input_cfg)

        for inp in inputs:
            if inp.get('type') == 'file':
                path = inp.get('path')
                if not path:
                    raise ValueError("Input file path is required")
                if not os.path.exists(path):
                    raise FileNotFoundError(f"Input file does not exist: {path}")

        out_type = output_cfg.get('type')
        if out_type == 'file':
            resolved_dir = (output_cfg.get('_resolved_dir') or '').strip()
            if resolved_dir:
                out_dir = os.path.abspath(resolved_dir)
            else:
                path = output_cfg.get('path')
                if not path:
                    raise ValueError("Output file path is required")
                out_dir = os.path.abspath(path) if path.endswith(('/', '\\')) or os.path.isdir(path) else os.path.dirname(os.path.abspath(path))
            if not os.path.exists(out_dir):
                try:
                    os.makedirs(out_dir, exist_ok=True)
                except Exception as e:
                    raise ValueError(f"Output directory does not exist and cannot be created: {out_dir}. Error: {e}")
            if not os.access(out_dir, os.W_OK):
                raise PermissionError(f"Output directory is not writeable: {out_dir}")
        elif out_type == 'hls' and output_cfg.get('hls_method', 'local') == 'local':
            path = output_cfg.get('path')
            if not path:
                raise ValueError("HLS directory path is required")
            out_dir = os.path.abspath(path)
            if not os.path.exists(out_dir):
                try:
                    os.makedirs(out_dir, exist_ok=True)
                except Exception as e:
                    raise ValueError(f"HLS output directory does not exist and cannot be created: {out_dir}. Error: {e}")
            if not os.access(out_dir, os.W_OK):
                raise PermissionError(f"HLS output directory is not writeable: {out_dir}")

        overlays = filter_cfg.get('overlays', [])
        for overlay in overlays:
            if isinstance(overlay, dict) and overlay.get('type') == 'image':
                path = overlay.get('path')
                if not path:
                    raise ValueError("Overlay image path is required")
                if not os.path.exists(path):
                    raise FileNotFoundError(f"Overlay image does not exist: {path}")

    @staticmethod
    def _build_srt_url(srt_cfg: dict, direction: str = "output", ffmpeg_bin: str = "ffmpeg", network_timeout: int = 15) -> str:
        """Helper to build formatted SRT URL supporting MediaMTX access control."""
        from core.builders.ffmpeg_builder import FFmpegCommandBuilder
        return FFmpegCommandBuilder._build_srt_url(srt_cfg, direction=direction, ffmpeg_bin=ffmpeg_bin, network_timeout=network_timeout)

    def _build_ffmpeg_cmd(self, media_proc, ffmpeg_bin, limit_sec=None, execution_id=None):
        """Build the ffmpeg command line using the dedicated FFmpegCommandBuilder."""
        from core.builders.ffmpeg_builder import FFmpegCommandBuilder
        return FFmpegCommandBuilder.build_cmd(
            media_proc, ffmpeg_bin, limit_sec=limit_sec, execution_id=execution_id, db_session_factory=self.db_session_factory
        )

    _build_ffmpeg_stream_cmd = _build_ffmpeg_cmd

    @staticmethod
    def _write_file_atomic(target_path: str, content: str, mode: int = 0o600):
        """Write text atomically via a temporary sibling file and os.replace."""
        parent = os.path.dirname(target_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        tmp_path = os.path.join(parent, f".tmp_{os.path.basename(target_path)}_{uuid.uuid4().hex[:8]}")
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(content)
            try:
                os.chmod(tmp_path, mode)
            except Exception:
                pass
            os.replace(tmp_path, target_path)
        except Exception:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass
            raise

    @staticmethod
    def _build_icecast_relay_xml(mount_dict: dict, mount_name: str, is_v25_or_newer: bool) -> Optional[str]:
        """Build an Icecast2 <relay> XML block from a mountpoint's remote relay config."""
        raw_url = str(mount_dict.get("relay_url") or "").strip()
        if not raw_url:
            return None
        normalized_url = raw_url if "://" in raw_url else f"http://{raw_url}"
        parsed = urllib.parse.urlparse(normalized_url)
        host = parsed.hostname
        if not host:
            return None
        scheme = (parsed.scheme or "http").lower()
        default_port = 443 if scheme == "https" else 80
        port = parsed.port or default_port
        remote_mount = parsed.path or "/"
        if parsed.query:
            remote_mount = f"{remote_mount}?{parsed.query}"
        on_demand = 1 if mount_dict.get("relay_on_demand", False) else 0
        shoutcast_meta = 1 if mount_dict.get("relay_shoutcast_metadata", True) else 0
        raw_retry = mount_dict.get("relay_retry_delay")
        retry_delay = None
        if raw_retry is not None and raw_retry != "":
            try:
                retry_delay = int(raw_retry)
            except (TypeError, ValueError):
                retry_delay = None
        esc = saxutils.escape

        # Resolve upstream credentials: explicit form fields take precedence over URL user:pass@;
        # when a password is supplied without username, Icecast2's standard relay username is "relay".
        explicit_user = str(mount_dict.get("relay_username") or "").strip()
        explicit_pass = str(mount_dict.get("relay_password") or "").strip()
        url_user = urllib.parse.unquote(parsed.username) if parsed.username else ""
        url_pass = urllib.parse.unquote(parsed.password) if parsed.password else ""

        eff_user = explicit_user or url_user
        eff_pass = explicit_pass or url_pass
        if eff_pass and not eff_user:
            eff_user = "relay"

        if is_v25_or_newer:
            netloc_host = f"[{host}]" if ":" in host else host
            clean_uri = f"{scheme}://{netloc_host}:{int(port)}{remote_mount}"
            u_lines = [
                '    <relay>',
                f'        <local-mount>{esc(mount_name)}</local-mount>',
                f'        <on-demand>{on_demand}</on-demand>',
                '        <upstream type="normal">',
                f'            <uri>{esc(clean_uri)}</uri>',
            ]
            if eff_user:
                u_lines.append(f'            <username>{esc(eff_user)}</username>')
            if eff_pass:
                u_lines.append(f'            <password>{esc(eff_pass)}</password>')
            u_lines.extend([
                f'            <relay-shoutcast-metadata>{shoutcast_meta}</relay-shoutcast-metadata>',
                '        </upstream>',
                '    </relay>',
            ])
            return "\n".join(u_lines)

        r_lines = [
            '    <relay>',
            f'        <server>{esc(host)}</server>',
            f'        <port>{int(port)}</port>',
            f'        <mount>{esc(remote_mount)}</mount>',
            f'        <local-mount>{esc(mount_name)}</local-mount>',
            f'        <on-demand>{on_demand}</on-demand>',
            f'        <relay-shoutcast-metadata>{shoutcast_meta}</relay-shoutcast-metadata>',
        ]
        if retry_delay is not None:
            r_lines.append(f'        <retry-delay>{retry_delay}</retry-delay>')
        if eff_user:
            r_lines.append(f'        <username>{esc(eff_user)}</username>')
        if eff_pass:
            r_lines.append(f'        <password>{esc(eff_pass)}</password>')
        r_lines.append('    </relay>')
        return "\n".join(r_lines)

    def _build_mediamtx_config_and_cmd(self, media_proc, mediamtx_bin: str, session, target_path: Optional[str] = None):
        """
        Builds dynamic configuration for MediaMTX in ephemeral RAM (/dev/shm) and returns subprocess command.
        """
        import uuid
        import yaml
        from database.models import Storage

        cfg = media_proc.config or {}
        mtx_cfg = cfg.get("mediamtx_config", {})

        config_dict = {}
        config_dict["logLevel"] = mtx_cfg.get("log_level", "info")
        config_dict["logDestinations"] = ["stdout"]

        # Resolve bind address with fail-safe fallback
        bind_host = (mtx_cfg.get("bind_address") or "").strip()
        bind_prefix = ""
        if bind_host and bind_host not in ("0.0.0.0", "::"):
            try:
                from core.network_inspector import resolve_bind_address
            except ImportError:
                from backend.core.network_inspector import resolve_bind_address
            effective_bind, fell_back, reason = resolve_bind_address(bind_host, fallback_host="0.0.0.0")
            if fell_back:
                self.logger.warning(f"[MediaMTX] Fail-safe fallback: {reason}")
            elif effective_bind not in ("0.0.0.0", "::"):
                bind_prefix = f"{effective_bind}"

        # Protocols & Ports
        rtsp_enabled = mtx_cfg.get("rtsp_enabled", True)
        config_dict["rtsp"] = rtsp_enabled
        if rtsp_enabled:
            config_dict["rtspAddress"] = f"{bind_prefix}:{int(mtx_cfg.get('rtsp_port', 8554))}"
            config_dict["rtpAddress"] = f"{bind_prefix}:{int(mtx_cfg.get('rtp_port', 8000))}"
            config_dict["rtcpAddress"] = f"{bind_prefix}:{int(mtx_cfg.get('rtcp_port', 8001))}"

        rtmp_enabled = mtx_cfg.get("rtmp_enabled", True)
        config_dict["rtmp"] = rtmp_enabled
        if rtmp_enabled:
            config_dict["rtmpAddress"] = f"{bind_prefix}:{int(mtx_cfg.get('rtmp_port', 1935))}"

        hls_enabled = mtx_cfg.get("hls_enabled", True)
        config_dict["hls"] = hls_enabled
        if hls_enabled:
            config_dict["hlsAddress"] = f"{bind_prefix}:{int(mtx_cfg.get('hls_port', 8888))}"
            config_dict["hlsSegmentCount"] = int(mtx_cfg.get("hls_segment_count", 7))
            config_dict["hlsSegmentDuration"] = f"{mtx_cfg.get('hls_segment_duration', 2)}s"

        # Resolve optional HLS storage for path recording
        hls_storage_id = mtx_cfg.get("hls_storage_id") or cfg.get("hls_storage_id")
        hls_storage = None
        hls_dir = None
        if hls_storage_id:
            hls_storage = session.query(Storage).get(hls_storage_id)
            if hls_storage:
                hls_dir = os.path.join(hls_storage.path, f"mediamtx_svc_{media_proc.id}")
                try:
                    os.makedirs(hls_dir, exist_ok=True)
                except Exception as e:
                    self.logger.warning(f"[MediaMTX] Could not create storage dir {hls_dir}: {e}")

        webrtc_enabled = mtx_cfg.get("webrtc_enabled", False)
        config_dict["webrtc"] = webrtc_enabled
        if webrtc_enabled:
            config_dict["webrtcAddress"] = f"{bind_prefix}:{int(mtx_cfg.get('webrtc_port', 8889))}"
            webrtc_udp = int(mtx_cfg.get("webrtc_udp_port", 8189))
            config_dict["webrtcLocalUDPAddress"] = f"{bind_prefix}:{webrtc_udp}"

        srt_enabled = mtx_cfg.get("srt_enabled", False)
        config_dict["srt"] = srt_enabled
        if srt_enabled:
            config_dict["srtAddress"] = f"{bind_prefix}:{int(mtx_cfg.get('srt_port', 8890))}"

        # API & Diagnostics
        api_enabled = mtx_cfg.get("api_enabled", True)
        config_dict["api"] = api_enabled
        if api_enabled:
            config_dict["apiAddress"] = f"{bind_prefix}:{int(mtx_cfg.get('api_port', 9997))}"

        # Resolve build version if available to adapt YAML schema safely across releases
        build_ver_major = 1
        build_ver_minor = 19
        build_id = getattr(media_proc, "ffmpeg_build_id", None) or cfg.get("ffmpeg_build_id") or cfg.get("build_id")
        if build_id:
            from database.models import SoftwareBuild
            build = session.query(SoftwareBuild).get(build_id)
            version_str = getattr(build, "version_tag", None) or getattr(build, "name", None) or ""
            if version_str and isinstance(version_str, str):
                import re
                clean = re.sub(r'^[^\d]*', '', version_str)
                parts = clean.split('.')
                try:
                    build_ver_major = int(parts[0])
                    build_ver_minor = int(parts[1]) if len(parts) > 1 else 0
                except Exception:
                    pass

        # MoQ was introduced in MediaMTX v1.19.0
        if (build_ver_major > 1) or (build_ver_major == 1 and build_ver_minor >= 19):
            config_dict["moq"] = False

        # Playback server was introduced in MediaMTX v1.8.0
        if (build_ver_major > 1) or (build_ver_major == 1 and build_ver_minor >= 8):
            config_dict["playback"] = False

        config_dict["metrics"] = False
        config_dict["pprof"] = False

        # SSL / TLS configuration
        ssl_enabled = mtx_cfg.get("ssl_enabled", False)
        if ssl_enabled:
            server_key = mtx_cfg.get("server_key") or mtx_cfg.get("serverKey")
            server_cert = mtx_cfg.get("server_cert") or mtx_cfg.get("serverCert")
            if not server_key or not server_cert:
                try:
                    from services.cert_manager import CertificateManager
                    cert_mgr = CertificateManager()
                    if not server_key:
                        server_key = cert_mgr.privkey_path
                    if not server_cert:
                        server_cert = cert_mgr.fullchain_path
                except Exception as e:
                    self.logger.warning(f"[MediaMTX] Error resolving SSL certificates: {e}")

            if server_key:
                config_dict["serverKey"] = server_key
                config_dict["rtspServerKey"] = server_key
                config_dict["rtmpServerKey"] = server_key
                config_dict["hlsServerKey"] = server_key
                config_dict["webrtcServerKey"] = server_key
                config_dict["apiServerKey"] = server_key
            if server_cert:
                config_dict["serverCert"] = server_cert
                config_dict["rtspServerCert"] = server_cert
                config_dict["rtmpServerCert"] = server_cert
                config_dict["hlsServerCert"] = server_cert
                config_dict["webrtcServerCert"] = server_cert
                config_dict["apiServerCert"] = server_cert

            if mtx_cfg.get("rtmps_enabled", False):
                config_dict["rtmpEncryption"] = "optional"
                config_dict["rtmpsAddress"] = f"{bind_prefix}:{int(mtx_cfg.get('rtmps_port', 1936))}"

            if mtx_cfg.get("rtsps_enabled", False):
                config_dict["rtspEncryption"] = "optional"
                config_dict["rtspsAddress"] = f"{bind_prefix}:{int(mtx_cfg.get('rtsps_port', 8322))}"

            config_dict["hlsEncryption"] = True
            config_dict["webrtcEncryption"] = True
            config_dict["apiEncryption"] = True

        # Paths / Stream routing & Security
        raw_paths = mtx_cfg.get("paths", {})
        security = mtx_cfg.get("security", {})

        processed_paths = {}

        # Global credentials for all_others
        global_pub_user = security.get("publish_user") or security.get("publishUser") or mtx_cfg.get("publish_user")
        global_pub_pass = security.get("publish_pass") or security.get("publishPass") or mtx_cfg.get("publish_pass")
        global_read_user = security.get("read_user") or security.get("readUser") or mtx_cfg.get("read_user")
        global_read_pass = security.get("read_pass") or security.get("readPass") or mtx_cfg.get("read_pass")

        all_others_entry = {}
        if global_pub_user is not None:
            all_others_entry["publishUser"] = global_pub_user
        if global_pub_pass is not None:
            all_others_entry["publishPass"] = global_pub_pass
        if global_read_user is not None:
            all_others_entry["readUser"] = global_read_user
        if global_read_pass is not None:
            all_others_entry["readPass"] = global_read_pass

        # If paths is provided as a dict or list
        paths_map = {}
        if isinstance(raw_paths, dict):
            paths_map = dict(raw_paths)
        elif isinstance(raw_paths, list):
            for item in raw_paths:
                if isinstance(item, dict):
                    name = item.get("name") or item.get("path")
                    if name:
                        paths_map[name] = item

        # If all_others was explicitly in paths_map, merge it
        if "all_others" in paths_map:
            ao_cfg = paths_map["all_others"]
            if isinstance(ao_cfg, dict):
                for k, v in ao_cfg.items():
                    if k in ["publish_user", "publishUser"]:
                        all_others_entry["publishUser"] = v
                    elif k in ["publish_pass", "publishPass"]:
                        all_others_entry["publishPass"] = v
                    elif k in ["read_user", "readUser"]:
                        all_others_entry["readUser"] = v
                    elif k in ["read_pass", "readPass"]:
                        all_others_entry["readPass"] = v
                    elif k not in ["mode", "name", "path"]:
                        all_others_entry[k] = v

        processed_paths["all_others"] = all_others_entry

        # Process each non-all_others path
        for path_name, path_cfg in paths_map.items():
            if path_name == "all_others" or not isinstance(path_cfg, dict):
                continue

            mode = path_cfg.get("mode", "inherit")
            entry = {}

            if mode == "open":
                entry["publishUser"] = ""
                entry["publishPass"] = ""
                entry["readUser"] = ""
                entry["readPass"] = ""
            elif mode == "custom":
                pub_u = path_cfg.get("publish_user") if "publish_user" in path_cfg else path_cfg.get("publishUser")
                pub_p = path_cfg.get("publish_pass") if "publish_pass" in path_cfg else path_cfg.get("publishPass")
                read_u = path_cfg.get("read_user") if "read_user" in path_cfg else path_cfg.get("readUser")
                read_p = path_cfg.get("read_pass") if "read_pass" in path_cfg else path_cfg.get("readPass")
                if pub_u is not None:
                    entry["publishUser"] = pub_u
                if pub_p is not None:
                    entry["publishPass"] = pub_p
                if read_u is not None:
                    entry["readUser"] = read_u
                if read_p is not None:
                    entry["readPass"] = read_p
            elif mode == "inherit":
                pass

            if path_cfg.get("record") and hls_dir:
                entry["record"] = True
                entry["recordPath"] = os.path.join(hls_dir, "%path/%Y-%m-%d_%H-%M-%S.mp4")
                entry["recordFormat"] = "fmp4"

            # Copy any extra keys provided in path_cfg that are not internal
            internal_keys = {
                "mode", "name", "path", "publish_user", "publishUser",
                "publish_pass", "publishPass", "read_user", "readUser",
                "read_pass", "readPass", "run_on_publish", "runOnPublish",
                "run_on_read", "runOnRead", "source", "record"
            }
            for k, v in path_cfg.items():
                if k not in internal_keys:
                    entry[k] = v

            processed_paths[path_name] = entry

        config_dict["paths"] = processed_paths

        # Custom raw YAML overrides if provided
        raw_yaml = mtx_cfg.get("raw_yaml", "").strip()
        if raw_yaml:
            try:
                parsed_raw = yaml.safe_load(raw_yaml)
                if isinstance(parsed_raw, dict):
                    config_dict.update(parsed_raw)
            except Exception as e:
                self.logger.warning(f"Error parsing raw_yaml for MediaMTX service {media_proc.id}: {e}")

        # Choose RAM filesystem (/dev/shm) with fallback to /tmp
        shm_dir = "/dev/shm" if os.path.exists("/dev/shm") and os.path.isdir("/dev/shm") else "/tmp"
        token = uuid.uuid4().hex[:8]
        ephem_file = target_path or os.path.join(shm_dir, f"ffmpeg_gui_mediamtx_{media_proc.id}_{token}.yml")

        yaml_content = yaml.dump(config_dict, default_flow_style=False)
        self._write_file_atomic(ephem_file, yaml_content, mode=0o600)

        return [mediamtx_bin, ephem_file], ephem_file

    def _build_icecast_config_and_cmd(self, media_proc, icecast_bin: str, session, log_storage_path: Optional[str] = None, target_path: Optional[str] = None):
        """
        Generates a customized, isolated icecast.xml configuration and builds
        the command line execution arguments for an Icecast2 server instance.
        """
        cfg = media_proc.config or {}
        ice_cfg = cfg.get("icecast_config", {})

        port = int(ice_cfg.get("port", 7000))
        http_enabled = ice_cfg.get("http_enabled", True)
        ssl_enabled = ice_cfg.get("ssl_enabled", False)
        ssl_port = int(ice_cfg.get("ssl_port", 7443))

        source_password = ice_cfg.get("source_password", "hackme")
        admin_user = ice_cfg.get("admin_user", "admin")
        admin_password = ice_cfg.get("admin_password", "hackme")
        relay_password = ice_cfg.get("relay_password", "hackme")

        hostname = ice_cfg.get("hostname", "127.0.0.1")
        location = ice_cfg.get("location", "Local Studio")
        admin_email = ice_cfg.get("admin_email", "admin@localhost")

        clients_limit = int(ice_cfg.get("clients_limit", 100))
        sources_limit = int(ice_cfg.get("sources_limit", 10))
        burst_size = int(ice_cfg.get("burst_size", 65536))

        shm_dir = "/dev/shm" if os.path.exists("/dev/shm") and os.access("/dev/shm", os.W_OK) else "/tmp"
        token = uuid.uuid4().hex[:8]
        ephem_file = target_path or os.path.join(shm_dir, f"ffmpeg_gui_icecast_{media_proc.id}_{token}.xml")

        # Log directory
        if log_storage_path:
            os.makedirs(log_storage_path, exist_ok=True)
            log_dir = os.path.join(log_storage_path, f"icecast_{media_proc.id}")
        else:
            log_dir = os.path.join(shm_dir, f"ffmpeg_gui_icecast_logs_{media_proc.id}")
        os.makedirs(log_dir, exist_ok=True)

        # Webroot & Adminroot resolution
        webroot = "/usr/share/icecast2/web"
        adminroot = "/usr/share/icecast2/admin"
        if icecast_bin:
            base_dir = os.path.dirname(os.path.dirname(icecast_bin))
            cand_web = os.path.join(base_dir, "share", "icecast", "web")
            cand_admin = os.path.join(base_dir, "share", "icecast", "admin")
            if os.path.exists(cand_web):
                webroot = cand_web
            if os.path.exists(cand_admin):
                adminroot = cand_admin
        if not os.path.exists(webroot):
            for cand in ["/usr/share/icecast/web", "/usr/local/share/icecast/web"]:
                if os.path.exists(cand):
                    webroot = cand
                    adminroot = cand.replace("/web", "/admin")
                    break

        # Deploy fallback status-json.xsl if webroot exists and lacks it (e.g. Icecast 2.3.x builds)
        status_json_path = os.path.join(webroot, "status-json.xsl")
        if not os.path.exists(status_json_path) and os.path.exists(webroot) and os.access(webroot, os.W_OK):
            try:
                from core.icecast_telemetry import FALLBACK_STATUS_JSON_XSL
                with open(status_json_path, "w", encoding="utf-8") as f_xsl:
                    f_xsl.write(FALLBACK_STATUS_JSON_XSL)
            except Exception:
                pass

        has_status_json = os.path.exists(status_json_path)
        ice_cfg["has_status_json"] = has_status_json

        # Check Icecast version for version-specific XML tags (2.5+ vs 2.4/2.3)
        version_tag = getattr(media_proc, 'software_version', None)
        if not version_tag and media_proc.config and isinstance(media_proc.config, dict):
            version_tag = media_proc.config.get('software_version')
        build_id = getattr(media_proc, 'software_build_id', None) or getattr(media_proc, 'ffmpeg_build_id', None)
        if not version_tag and build_id and session:
            try:
                from database.models import SoftwareBuild
                sb = session.query(SoftwareBuild).get(build_id)
                if sb and sb.version_tag:
                    version_tag = sb.version_tag
            except Exception:
                pass

        if not version_tag and icecast_bin and os.path.exists(icecast_bin):
            try:
                import subprocess
                res = subprocess.run([icecast_bin, "-v"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=2)
                out = (res.stdout or "") + (res.stderr or "")
                import re as re_mod
                m_bin = re_mod.search(r"Icecast\s+([0-9.]+)", out, re_mod.IGNORECASE)
                if m_bin:
                    version_tag = m_bin.group(1)
            except Exception:
                pass

        is_v25_or_newer = False
        if version_tag:
            import re
            m = re.search(r"(\d+)\.(\d+)", str(version_tag))
            if m:
                major, minor = int(m.group(1)), int(m.group(2))
                if major > 2 or (major == 2 and minor >= 5):
                    is_v25_or_newer = True

        # SSL Configuration, Certificate Bundling & Multi-Socket Generation
        try:
            from core.icecast_helpers import get_effective_icecast_sockets
        except ImportError:
            from backend.core.icecast_helpers import get_effective_icecast_sockets
        try:
            from core.network_inspector import resolve_bind_address
        except ImportError:
            from backend.core.network_inspector import resolve_bind_address

        effective_sockets = get_effective_icecast_sockets(ice_cfg, include_default_http=True)
        needs_ssl = bool(ssl_enabled) or any(bool(s.get("ssl")) for s in effective_sockets)

        ssl_cert_xml = ""
        security_xml = ""
        bundle_path = None

        if needs_ssl:
            server_key = ice_cfg.get("server_key")
            server_cert = ice_cfg.get("server_cert")
            if not server_key or not server_cert:
                try:
                    from services.cert_manager import CertificateManager
                    cert_mgr = CertificateManager()
                    if not server_key:
                        server_key = cert_mgr.privkey_path
                    if not server_cert:
                        server_cert = cert_mgr.fullchain_path
                except Exception as e:
                    self.logger.warning(f"[Icecast] Error resolving SSL certificates: {e}")

            if server_key and server_cert and os.path.exists(server_key) and os.path.exists(server_cert):
                bundle_path = f"{ephem_file}.ssl.pem"
                try:
                    with open(server_cert, "r", encoding="utf-8") as f_c:
                        cert_txt = f_c.read().strip()
                    with open(server_key, "r", encoding="utf-8") as f_k:
                        key_txt = f_k.read().strip()
                    self._write_file_atomic(bundle_path, f"{cert_txt}\n\n{key_txt}\n", mode=0o600)

                    if not is_v25_or_newer:
                        ssl_cert_xml = f"<ssl-certificate>{saxutils.escape(bundle_path)}</ssl-certificate>"
                except Exception as b_err:
                    self.logger.error(f"[Icecast] Failed to generate concatenated SSL bundle: {b_err}")
                    bundle_path = None

        # Root alias inside <paths>
        effective_root_alias = str(ice_cfg.get("root_alias") or "").strip()
        if effective_root_alias and os.path.isdir(webroot):
            clean_rel = effective_root_alias.lstrip("/").split("?", 1)[0]
            if clean_rel and not os.path.exists(os.path.join(webroot, clean_rel)):
                if os.path.exists(os.path.join(webroot, "status.xsl")):
                    self.logger.info(
                        f"[Icecast] Root alias '{effective_root_alias}' missing in webroot '{webroot}'; remapping to '/status.xsl'"
                    )
                    effective_root_alias = "/status.xsl"
                else:
                    self.logger.warning(
                        f"[Icecast] Root alias '{effective_root_alias}' missing in webroot '{webroot}' and no 'status.xsl' found; omitting root alias"
                    )
                    effective_root_alias = ""
        if effective_root_alias:
            alias_xml = f'\n        <alias source="/" dest={saxutils.quoteattr(effective_root_alias)}/>'
            ssl_cert_xml = f"{alias_xml}{f'{chr(10)}        {ssl_cert_xml}' if ssl_cert_xml else ''}"

        # In Icecast 2.5+, <tls-context> and <prng-seed> belong inside <security> block
        if is_v25_or_newer:
            tls_part = ""
            if needs_ssl and bundle_path:
                tls_part = f"""
        <tls-context>
            <tls-certificate>{saxutils.escape(bundle_path)}</tls-certificate>
        </tls-context>"""
            security_xml = f"""
    <security>
        <prng-seed type="device" size="32">/dev/urandom</prng-seed>{tls_part}
    </security>"""

        listen_socket_blocks = []
        for sock in effective_sockets:
            sock_is_ssl = bool(sock.get("ssl", False))
            if sock_is_ssl and not bundle_path:
                self.logger.warning(
                    f"[Icecast] Skipping SSL listen-socket {sock.get('bind_address')}:{sock.get('port')} because SSL bundle is not ready."
                )
                continue
            raw_bind = (sock.get("bind_address") or "").strip()
            bind_xml = ""
            if raw_bind and raw_bind not in ("0.0.0.0", "::"):
                effective_bind, fell_back, reason = resolve_bind_address(raw_bind, fallback_host="0.0.0.0")
                if fell_back:
                    self.logger.warning(f"[Icecast] Fail-safe fallback: {reason}")
                elif effective_bind not in ("0.0.0.0", "::"):
                    bind_xml = f"\n        <bind-address>{saxutils.escape(effective_bind)}</bind-address>"
            ssl_line = "\n        <ssl>1</ssl>" if sock_is_ssl else ""
            listen_socket_blocks.append(f"""
    <listen-socket>{bind_xml}
        <port>{int(sock['port'])}</port>{ssl_line}
    </listen-socket>""")

        if not listen_socket_blocks:
            listen_socket_blocks.append(f"""
    <listen-socket>
        <port>{port}</port>
    </listen-socket>""")

        sockets_block = "".join(listen_socket_blocks)

        # Global HTTP Headers
        http_headers_block = ""
        raw_headers = ice_cfg.get("http_headers")
        if isinstance(raw_headers, list):
            header_lines = []
            for hdr in raw_headers:
                if not isinstance(hdr, dict):
                    continue
                h_name = str(hdr.get("name") or "").strip()
                h_val = hdr.get("value")
                if h_name and h_val is not None:
                    header_lines.append(
                        f"        <header name={saxutils.quoteattr(h_name)} value={saxutils.quoteattr(str(h_val))} />"
                    )
            if header_lines:
                http_headers_block = "\n    <http-headers>\n" + "\n".join(header_lines) + "\n    </http-headers>"

        fileserve_block = ""
        if ice_cfg.get("fileserve") is not None:
            fileserve_block = f"\n    <fileserve>{1 if ice_cfg.get('fileserve') else 0}</fileserve>"

        directory_block = ""
        if ice_cfg.get("yp_directory_enabled") is True:
            directory_block = """
    <directory>
        <yp-url-timeout>15</yp-url-timeout>
        <yp-url>http://dir.xiph.org/cgi-bin/yp-cgi</yp-url>
    </directory>"""

        # Mountpoints & Remote Relays
        mounts_list = ice_cfg.get("mounts", [])
        mounts_xml_parts = []
        relays_xml_parts = []
        if isinstance(mounts_list, list):
            for m in mounts_list:
                if not isinstance(m, dict):
                    continue
                m_name = m.get("mount_name", "").strip()
                if not m_name:
                    continue
                if not m_name.startswith("/"):
                    m_name = "/" + m_name
                m_max = m.get("max_listeners")
                fallback = m.get("fallback_mount", "").strip()
                if fallback and not fallback.startswith("/"):
                    fallback = "/" + fallback
                fallback_ovr = m.get("fallback_override", True)
                fallback_when_full = m.get("fallback_when_full")
                m_public = m.get("public")
                m_intro = str(m.get("intro") or "").strip()
                m_burst = m.get("burst_size")
                m_pass = m.get("source_password", "").strip()

                m_lines = ['    <mount type="normal">', f'        <mount-name>{saxutils.escape(m_name)}</mount-name>']
                if m_max is not None and m_max != "":
                    m_lines.append(f'        <max-listeners>{int(m_max)}</max-listeners>')
                if fallback:
                    m_lines.append(f'        <fallback-mount>{saxutils.escape(fallback)}</fallback-mount>')
                    if is_v25_or_newer:
                        fb_override_val = "all" if fallback_ovr else "none"
                    else:
                        fb_override_val = "1" if fallback_ovr else "0"
                    m_lines.append(f'        <fallback-override>{fb_override_val}</fallback-override>')
                    if fallback_when_full is not None:
                        m_lines.append(f'        <fallback-when-full>{1 if fallback_when_full else 0}</fallback-when-full>')
                if m_public is not None and m_public != "":
                    m_lines.append(f'        <public>{int(m_public)}</public>')
                if m_intro:
                    m_lines.append(f'        <intro>{saxutils.escape(m_intro)}</intro>')
                if m_burst is not None and m_burst != "":
                    m_lines.append(f'        <burst-size>{int(m_burst)}</burst-size>')
                if m_pass:
                    m_lines.append(f'        <password>{saxutils.escape(m_pass)}</password>')
                m_lines.append('    </mount>')
                mounts_xml_parts.append("\n".join(m_lines))

                if m.get("relay_enabled"):
                    relay_xml = self._build_icecast_relay_xml(m, m_name, is_v25_or_newer)
                    if relay_xml:
                        relays_xml_parts.append(relay_xml)

        mounts_block = "\n".join(mounts_xml_parts)
        relays_block = "\n".join(relays_xml_parts)

        queue_size = int(ice_cfg.get("queue_size") or 524288)
        client_timeout = int(ice_cfg.get("client_timeout") or 30)
        header_timeout = int(ice_cfg.get("header_timeout") or 15)
        source_timeout = int(ice_cfg.get("source_timeout") or 10)

        # Resolve logsize from config (KiB)
        logsize_kb = 10240
        config_path = os.environ.get("CONFIG_FILE_PATH")
        if config_path and os.path.exists(config_path):
            try:
                import configparser
                c_parser = configparser.ConfigParser()
                c_parser.read(config_path)
                if "logging" in c_parser:
                    max_b = c_parser["logging"].getint("rotation_max_bytes", 10485760)
                    if max_b > 0:
                        logsize_kb = max(1024, int(max_b / 1024))
            except Exception:
                pass

        esc = saxutils.escape
        xml_content = f"""<icecast>
    <location>{esc(str(location))}</location>
    <admin>{esc(str(admin_email))}</admin>
    <hostname>{esc(str(hostname))}</hostname>
{security_xml}
    <limits>
        <clients>{clients_limit}</clients>
        <sources>{sources_limit}</sources>
        <queue-size>{queue_size}</queue-size>
        <client-timeout>{client_timeout}</client-timeout>
        <header-timeout>{header_timeout}</header-timeout>
        <source-timeout>{source_timeout}</source-timeout>
        <burst-size>{burst_size}</burst-size>
    </limits>

    <authentication>
        <source-password>{esc(str(source_password))}</source-password>
        <relay-password>{esc(str(relay_password))}</relay-password>
        <admin-user>{esc(str(admin_user))}</admin-user>
        <admin-password>{esc(str(admin_password))}</admin-password>
    </authentication>
{sockets_block}
{http_headers_block}
{mounts_block}
{relays_block}
{fileserve_block}
{directory_block}

    <paths>
        <logdir>{esc(log_dir)}</logdir>
        <webroot>{esc(webroot)}</webroot>
        <adminroot>{esc(adminroot)}</adminroot>{ssl_cert_xml}
    </paths>

    <logging>
        <accesslog>access.log</accesslog>
        <errorlog>error.log</errorlog>
        <loglevel>3</loglevel>
        <logsize>{logsize_kb}</logsize>
        <logarchive>1</logarchive>
    </logging>
</icecast>
"""
        self._write_file_atomic(ephem_file, xml_content, mode=0o600)

        return [icecast_bin, "-c", ephem_file], ephem_file

    async def reload_process(self, process_id: int) -> Dict[str, Any]:
        """
        Hot-reload configuration in-place for supported infrastructure services
        (MediaMTX via YAML watch + atomic os.replace, Icecast2 via atomic XML os.replace + SIGHUP)
        without dropping active listeners or unaffected streams.
        """
        proc = self.processes.get(process_id)
        real_pid = getattr(proc, "pid", None) or self.reattached_pids.get(process_id)
        if not proc and not real_pid:
            raise RuntimeError(f"Service {process_id} is not currently running")
        if proc and getattr(proc, "returncode", None) is not None:
            raise RuntimeError(f"Service {process_id} is not currently running")

        with self.db_session_factory() as session:
            from database.models import Service, FfmpegBuild
            media_proc = session.query(Service).get(process_id)
            if not media_proc:
                raise ValueError(f"Service {process_id} not found")

            svc_type = getattr(media_proc, "service_type", "ffmpeg_stream") or "ffmpeg_stream"
            if svc_type not in ("mediamtx_hub", "icecast_server"):
                raise ValueError(f"Service type '{svc_type}' does not support live reload")

            target_path = self.ephemeral_configs.get(process_id)
            if not target_path and real_pid:
                try:
                    cmdline = psutil.Process(real_pid).cmdline()
                    if svc_type == "mediamtx_hub":
                        for arg in reversed(cmdline):
                            if arg.endswith(".yml") or arg.endswith(".yaml"):
                                target_path = arg
                                break
                    elif svc_type == "icecast_server":
                        for idx, arg in enumerate(cmdline):
                            if arg == "-c" and idx + 1 < len(cmdline):
                                target_path = cmdline[idx + 1]
                                break
                    if target_path:
                        self.ephemeral_configs[process_id] = target_path
                except Exception as probe_err:
                    self.logger.debug(f"[Reload] Failed to inspect cmdline for PID {real_pid}: {probe_err}")

            if not target_path:
                raise RuntimeError("Active configuration file path could not be resolved; full restart required")

            cfg = media_proc.config or {}
            build_id = cfg.get("software_build_id") or cfg.get("ffmpeg_build_id") or cfg.get("build_id")
            build = session.query(FfmpegBuild).get(build_id) if build_id else None

            if svc_type == "mediamtx_hub":
                mediamtx_bin = (
                    build.binary_path if (build and build.binary_path and os.path.exists(build.binary_path))
                    else (shutil.which("mediamtx") or "mediamtx")
                )
                self._build_mediamtx_config_and_cmd(media_proc, mediamtx_bin, session, target_path=target_path)
                reload_detail = "MediaMTX YAML config updated atomically for live hot-reload"
            else:
                icecast_bin = (
                    build.binary_path if (build and build.binary_path and os.path.exists(build.binary_path))
                    else (shutil.which("icecast2") or shutil.which("icecast") or "icecast2")
                )
                log_storage_id = cfg.get("log_storage_id")
                logs_dir = self.get_process_log_storage_path(
                    process_id=process_id, log_storage_id=log_storage_id, session=session
                )
                self._build_icecast_config_and_cmd(
                    media_proc, icecast_bin, session, log_storage_path=logs_dir, target_path=target_path
                )
                if not real_pid:
                    raise RuntimeError("Icecast2 PID is unavailable for SIGHUP reload")
                os.kill(real_pid, signal.SIGHUP)
                reload_detail = f"Icecast2 XML config updated atomically and SIGHUP sent to PID {real_pid}"

            media_proc.last_started_config = {
                "name": media_proc.name,
                "config": copy.deepcopy(media_proc.config),
            }
            session.commit()

        self.logger.info(f"[Reload #{process_id}] {reload_detail}")
        self._append_log_entry(process_id, "INFO", f"[Panel] {reload_detail}")
        return {"status": "reloaded", "process_id": process_id, "service_type": svc_type, "detail": reload_detail}

    def _reap_orphan_pipewire_for_service(self, service_id: int):
        """
        Scans and terminates any rogue or orphan pipewire process referencing
        this service's configuration file (/dev/shm/pipewire_{service_id}.conf or runtime dir),
        and safely cleans up stale communication lockfiles and sockets.
        """
        conf_token = f"pipewire_{service_id}.conf"
        rdir_token = f"pipewire-{service_id}"
        runtime_dir = f"/tmp/ffmpeg-gui/pipewire-{service_id}"
        try:
            for proc in psutil.process_iter(['pid', 'name', 'cmdline']):
                try:
                    name = (proc.info.get('name') or '').lower()
                    cmdline = proc.info.get('cmdline') or []
                    cmd_str = " ".join(cmdline).lower()
                    if "pipewire" in name or "pipewire" in cmd_str:
                        matches = (conf_token in cmd_str) or (rdir_token in cmd_str)
                        if not matches:
                            try:
                                env = proc.environ()
                                if env.get("FFMPEG_GUI_PROCESS_ID") == str(service_id):
                                    matches = True
                                elif rdir_token in str(env.get("PIPEWIRE_RUNTIME_DIR", "")):
                                    matches = True
                            except Exception:
                                pass
                        if matches:
                            pid = proc.info['pid']
                            self.logger.warning(
                                f"[PipeWire Hub #{service_id}] Killing orphan/rogue pipewire process (PID: {pid})"
                            )
                            try:
                                proc.terminate()
                                try:
                                    proc.wait(timeout=1.0)
                                except (psutil.TimeoutExpired, TimeoutError):
                                    proc.kill()
                            except (psutil.NoSuchProcess, ProcessLookupError):
                                pass
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
        except Exception as e:
            self.logger.debug(f"[PipeWire Hub #{service_id}] Error scanning orphan pipewire: {e}")

        # Stale lockfile & socket cleanup:
        # Remove stale pipewire-0.lock and socket files so the new daemon can bind cleanly without EAGAIN
        if os.path.exists(runtime_dir):
            for stale_file in ["pipewire-0.lock", "pipewire-0", "pipewire-0-manager", "pulse.sock"]:
                sf_path = os.path.join(runtime_dir, stale_file)
                if os.path.exists(sf_path):
                    try:
                        os.remove(sf_path)
                    except Exception:
                        pass

    def _build_pipewire_config_and_cmd(self, media_proc, pipewire_bin: str, session) -> Tuple[List[str], str, str]:
        """
        Builds PipeWire isolated runtime environment, generates config in ephemeral RAM (/dev/shm),
        claims AES67 network interface if needed, and returns (cmd, config_path, runtime_dir).
        """
        from core.pipewire_config import PipeWireConfigGenerator
        from core.resource_lock_manager import resource_manager

        process_id = media_proc.id
        # Pre-flight cleanup: terminate any lingering orphan pipewire and ptp4l processes for this service
        self._reap_orphan_pipewire_for_service(process_id)
        self._reap_orphan_ptp4l_for_service(process_id)

        runtime_dir = f"/tmp/ffmpeg-gui/pipewire-{process_id}"
        os.makedirs(runtime_dir, mode=0o700, exist_ok=True)
        try:
            os.chmod(runtime_dir, 0o700)
        except Exception:
            pass

        shm_dir = "/dev/shm"
        if os.path.isdir(shm_dir) and os.access(shm_dir, os.W_OK):
            config_path = f"/dev/shm/pipewire_{process_id}.conf"
        else:
            config_path = os.path.join(runtime_dir, "pipewire.conf")

        pw_cfg = (media_proc.config or {}).get("pipewire_config") or media_proc.config or {}
        aes67_net = pw_cfg.get("aes67_network", {})
        ptp_support = "software"
        if aes67_net.get("enabled") and aes67_net.get("interface"):
            iface = aes67_net["interface"]
            ok_nic, err_nic, _ = resource_manager.claim_resource(
                resource_type="network_interface",
                identifier=iface,
                owner_type="service",
                owner_id=process_id,
                owner_name=media_proc.name
            )
            if not ok_nic:
                raise RuntimeError(err_nic or f"Network interface '{iface}' is already in use.")
            ptp_support = self._resolve_pipewire_nic_ptp_support(process_id, iface)
            if ptp_support == "none":
                ptp_support = "software"

        PipeWireConfigGenerator.write_config_file(
            process_id, pw_cfg, config_path, runtime_dir, ptp_support=ptp_support
        )

        cmd = [pipewire_bin, "-c", config_path]
        return cmd, config_path, runtime_dir

    def _resolve_pipewire_nic_ptp_support(self, process_id: int, iface: str) -> str:
        """Audit NIC timestamping capability ('hardware', 'software', or 'none')."""
        from core.network_inspector import audit_pipewire_network_capabilities
        try:
            audit_info = audit_pipewire_network_capabilities(probe_network_ptp=False)
            matched = next((i for i in audit_info.get("interfaces", []) if i.get("name") == iface), None)
            return matched.get("ptp_support", "software") if matched else "software"
        except Exception as e:
            self.logger.warning(f"[PipeWire Hub #{process_id}] Failed to audit NIC for PTP: {e}. Defaulting to software.")
            return "software"

    def _reap_orphan_ptp4l_for_service(self, service_id: int, iface: Optional[str] = None):
        """
        Scans and terminates any rogue or orphan ptp4l or phc2sys processes referencing
        this service's ephemeral configuration file (/dev/shm/ptp4l_{service_id}.conf or /tmp/ptp4l_{service_id}.conf)
        or network interface.
        """
        conf_token = f"ptp4l_{service_id}.conf"
        try:
            for proc in psutil.process_iter(['pid', 'name', 'cmdline']):
                try:
                    cmdline = proc.info.get('cmdline') or []
                    cmd_str = " ".join(cmdline)
                    if "ptp4l" in cmd_str and conf_token in cmd_str:
                        self.logger.warning(
                            f"[PipeWire Hub #{service_id}] Killing orphan/rogue ptp4l process (PID: {proc.info['pid']})"
                        )
                        proc.kill()
                    elif iface and "phc2sys" in cmd_str and f"-s {iface}" in cmd_str:
                        self.logger.warning(
                            f"[PipeWire Hub #{service_id}] Killing orphan/rogue phc2sys process for {iface} (PID: {proc.info['pid']})"
                        )
                        proc.kill()
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
        except Exception as e:
            self.logger.debug(f"[PipeWire Hub #{service_id}] Error scanning orphan ptp4l/phc2sys: {e}")

    async def _start_ptp4l_sidecar(self, process_id: int, iface: str, ptp_cfg: Dict[str, Any], logs_dir: str, is_restart: bool = False):
        """
        Launches managed ptp4l master clock daemon as an auxiliary process tied to PipeWire Hub service.
        Generates /dev/shm/ptp4l_{process_id}.conf in ephemeral RAM and applies proper timestamping flags.
        In Dante profile with hardware PTP timestamping (and not forcing local master), also launches
        phc2sys to synchronize CLOCK_REALTIME from the hardware PTP interface (PHC).
        """
        from core.network_inspector import find_system_binary
        from core.pipewire_config import PipeWireConfigGenerator

        # Pre-flight cleanup: terminate any lingering orphan ptp4l or phc2sys process for this service
        self._reap_orphan_ptp4l_for_service(process_id, iface)

        ptp4l_bin = find_system_binary("ptp4l")
        if not ptp4l_bin:
            self.logger.warning(
                f"[PipeWire Hub #{process_id}] ptp4l binary not found on host. "
                f"PTP Master Clock could not be started for interface '{iface}'."
            )
            return

        ptp_support = self._resolve_pipewire_nic_ptp_support(process_id, iface)

        if ptp_support == "none":
            self.logger.warning(
                f"[PipeWire Hub #{process_id}] Network interface '{iface}' has no PTP timestamping support. "
                f"Skipping ptp4l master clock start."
            )
            return

        shm_dir = "/dev/shm" if os.path.exists("/dev/shm") and os.access("/dev/shm", os.W_OK) else "/tmp"
        ptp_conf_path = os.path.join(shm_dir, f"ptp4l_{process_id}.conf")

        PipeWireConfigGenerator.write_ptp4l_config_file(
            service_id=process_id,
            ptp_cfg=ptp_cfg,
            iface=iface,
            target_path=ptp_conf_path,
            ptp_support=ptp_support
        )
        self.ephemeral_configs[f"ptp_{process_id}"] = ptp_conf_path

        ptp_cmd = [ptp4l_bin, "-f", ptp_conf_path, "-i", iface, "-m"]
        if ptp_support == "software":
            ptp_cmd.append("-S")

        self.logger.info(
            f"[PipeWire Hub #{process_id}] Spawning managed PTP master clock ({ptp_support}): {' '.join(ptp_cmd)}"
        )
        try:
            ptp_log_path = os.path.join(logs_dir, f"ptp4l_{process_id}.log")
            from datetime import timezone
            now_iso = datetime.now(timezone.utc).isoformat()
            if not now_iso.endswith("Z") and "+" not in now_iso:
                now_iso += "Z"

            if not is_restart:
                ptp_header = f"--- PTP4L LAUNCH AT {now_iso} ---\nCOMMAND: {' '.join(ptp_cmd)}\n"
                with open(ptp_log_path, "wb") as f:
                    f.write(ptp_header.encode("utf-8"))
            else:
                ptp_header = f"\n--- PTP4L RESTART AT {now_iso} ---\nCOMMAND: {' '.join(ptp_cmd)}\n"
                with open(ptp_log_path, "ab") as f:
                    f.write(ptp_header.encode("utf-8"))

            ptp_log_file = open(ptp_log_path, "ab", buffering=0)
            ptp_proc = await asyncio.create_subprocess_exec(
                *ptp_cmd,
                stdout=ptp_log_file,
                stderr=asyncio.subprocess.STDOUT,
                stdin=asyncio.subprocess.DEVNULL
            )
            try:
                ptp_log_file.close()
            except Exception:
                pass

            self.auxiliary_processes.setdefault(process_id, []).append(ptp_proc)
            if process_id not in self.auxiliary_pids:
                self.auxiliary_pids[process_id] = []
            if ptp_proc.pid and ptp_proc.pid not in self.auxiliary_pids[process_id]:
                self.auxiliary_pids[process_id].append(ptp_proc.pid)

            ptp_key = f"{process_id}:ptp4l"
            self._init_sidecar_log_buffer(ptp_key, reset=True)
            asyncio.create_task(
                self._file_log_tailer(process_id, ptp_log_path, proc=ptp_proc, sidecar_name="ptp4l")
            )
        except Exception as e:
            self.logger.error(f"[PipeWire Hub #{process_id}] Failed to launch ptp4l sidecar: {e}")

        # Note: CLOCK_REALTIME protection
        # We deliberately do NOT spawn phc2sys to synchronize CLOCK_REALTIME from NIC PHC or Dante PTP,
        # preserving the Linux host system clock (NTP / systemd-timesyncd) and preventing timescale
        # collisions with arbitrary hardware PTP epochs (e.g. 1970 ARB). When hardware timestamping
        # is available, ptp4l directly disciplines the NIC PHC (/dev/ptpX).

    def _get_pipewire_sidecar_status(self, process_id: int) -> Dict[str, bool]:
        """Returns live status of auxiliary ptp4l and phc2sys sidecars for a PipeWire Hub."""
        ptp4l_active = False
        phc2sys_active = False
        pids = list(self.auxiliary_pids.get(process_id, []))
        for aux in self.auxiliary_processes.get(process_id, []):
            if aux and aux.pid and aux.pid not in pids:
                pids.append(aux.pid)

        ptp_token = f"ptp4l_{process_id}.conf"
        for pid in pids:
            try:
                if psutil.pid_exists(pid):
                    p = psutil.Process(pid)
                    cmdline = " ".join(p.cmdline() or [])
                    if "ptp4l" in cmdline and ptp_token in cmdline:
                        ptp4l_active = True
                    elif "phc2sys" in cmdline:
                        phc2sys_active = True
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return {"ptp4l_active": ptp4l_active, "phc2sys_active": phc2sys_active}

    async def _ensure_pipewire_sidecars(self, process_id: int):
        """
        Ensures that ptp4l (and phc2sys if configured) sidecars are active and attached for
        a running PipeWire Hub service without killing healthy running processes.
        """
        if not self.db_session_factory:
            return

        with self.db_session_factory() as session:
            from database.models import Service
            media_proc = session.get(Service, process_id) if hasattr(session, "get") else session.query(Service).get(process_id)
            if not media_proc or getattr(media_proc, "service_type", None) != "pipewire_hub":
                return
            cfg = media_proc.config or {}
            pw_cfg = cfg.get("pipewire_config", cfg)
            aes_net = pw_cfg.get("aes67_network", {})
            if not aes_net.get("enabled"):
                return

            iface = aes_net.get("interface")
            ptp_cfg = aes_net.get("ptp", {})
            if not ptp_cfg.get("enabled"):
                return
            log_storage_id = cfg.get("log_storage_id")
            logs_dir = self.get_process_log_storage_path(process_id=process_id, log_storage_id=log_storage_id, session=session)

        # Look for running auxiliary PIDs in OS
        found_pids = self.find_auxiliary_pids(process_id, svc_type="pipewire_hub")
        existing_pids = self.auxiliary_pids.setdefault(process_id, [])

        ptp_alive = False
        phc_alive = False
        ptp_token = f"ptp4l_{process_id}.conf"

        for apid in found_pids:
            if apid not in existing_pids:
                existing_pids.append(apid)
            try:
                if psutil.pid_exists(apid):
                    p = psutil.Process(apid)
                    cmdline = " ".join(p.cmdline() or [])
                    if "ptp4l" in cmdline and ptp_token in cmdline:
                        ptp_alive = True
                        ptp_key = f"{process_id}:ptp4l"
                        if ptp_key not in self.sidecar_log_buffers:
                            self._init_sidecar_log_buffer(ptp_key, reset=True)
                            ptp_log = os.path.join(logs_dir, f"ptp4l_{process_id}.log")
                            asyncio.create_task(self._file_log_tailer(process_id, ptp_log, pid=apid, sidecar_name="ptp4l"))
                    elif "phc2sys" in cmdline and (not iface or f"-s {iface}" in cmdline):
                        phc_alive = True
                        phc_key = f"{process_id}:phc2sys"
                        if phc_key not in self.sidecar_log_buffers:
                            self._init_sidecar_log_buffer(phc_key, reset=True)
                            phc_log = os.path.join(logs_dir, f"phc2sys_{process_id}.log")
                            asyncio.create_task(self._file_log_tailer(process_id, phc_log, pid=apid, sidecar_name="phc2sys"))
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        # If ptp4l is not alive but enabled in configuration, launch it
        if not ptp_alive and iface:
            self.logger.info(f"[PipeWire Hub #{process_id}] ptp4l sidecar not running. Spawning managed sidecar...")
            await self._start_ptp4l_sidecar(process_id, iface, ptp_cfg, logs_dir, is_restart=True)

    def _get_pipewire_tool_binary(self, hub_service_id: int, tool_name: str = "pw-link") -> Tuple[Optional[str], Optional[str]]:
        """Resolves binary path and install_dir for PipeWire CLI tools (pw-link, pw-dump, pw-cli)."""
        tool_bin = None
        install_dir = None
        if self.db_session_factory:
            try:
                with self.db_session_factory() as session:
                    from database.models import Service, SoftwareBuild
                    svc = session.get(Service, hub_service_id) if hasattr(session, "get") else session.query(Service).get(hub_service_id)
                    if svc and svc.config:
                        cfg = svc.config
                        build_id = cfg.get("software_build_id") or cfg.get("ffmpeg_build_id") or cfg.get("build_id")
                        if build_id:
                            build = session.get(SoftwareBuild, build_id) if hasattr(session, "get") else session.query(SoftwareBuild).get(build_id)
                            if build:
                                cand_dir = getattr(build, "install_dir", None) or getattr(build, "install_path", None)
                                if cand_dir:
                                    cand_bin = os.path.join(cand_dir, "bin", tool_name)
                                    if os.path.exists(cand_bin):
                                        tool_bin = cand_bin
                                        install_dir = cand_dir
            except Exception as e:
                self.logger.debug(f"[PipeWireLinker] Error resolving {tool_name} from DB for hub {hub_service_id}: {e}")

        if not tool_bin:
            tool_bin = shutil.which(tool_name)

        return tool_bin, install_dir

    async def get_pipewire_telemetry(self, process_id: int) -> dict:
        """
        Gathers real-time telemetry from an active PipeWire Hub instance via pw-dump.
        Returns active audio nodes, ports, links, and summary metrics.
        """
        empty_summary = {"nodes_count": 0, "ports_count": 0, "links_count": 0}
        if process_id not in self.active_processes:
            return {
                "active": False,
                "nodes": [],
                "ports": [],
                "links": [],
                "streams": [],
                "sidecars": self._get_pipewire_sidecar_status(process_id),
                "raw_summary": empty_summary,
                "error": "Service is not running"
            }

        pw_dump_bin, install_dir = self._get_pipewire_tool_binary(process_id, "pw-dump")
        if not pw_dump_bin:
            return {
                "active": True,
                "nodes": [],
                "ports": [],
                "links": [],
                "streams": [],
                "sidecars": self._get_pipewire_sidecar_status(process_id),
                "raw_summary": empty_summary,
                "error": "pw-dump binary not found"
            }

        runtime_dir = f"/tmp/ffmpeg-gui/pipewire-{process_id}"
        sub_env = {
            **os.environ,
            "PIPEWIRE_RUNTIME_DIR": runtime_dir,
            "PIPEWIRE_REMOTE": "pipewire-0",
            "XDG_RUNTIME_DIR": runtime_dir,
            "PULSE_RUNTIME_PATH": runtime_dir,
            "PIPEWIRE_NO_DBUS": "1",
            "PIPEWIRE_NO_RT": "1",
            "DBUS_SESSION_BUS_ADDRESS": "none",
        }

        if install_dir and os.path.isdir(install_dir):
            lib_dirs = [
                os.path.join(install_dir, "lib"),
                os.path.join(install_dir, "lib64"),
                os.path.join(install_dir, "lib/x86_64-linux-gnu"),
                os.path.join(install_dir, "lib/aarch64-linux-gnu")
            ]
            valid_libs = [p for p in lib_dirs if os.path.isdir(p)]
            if valid_libs:
                cur_ld = sub_env.get("LD_LIBRARY_PATH", "")
                sub_env["LD_LIBRARY_PATH"] = ":".join(valid_libs + ([cur_ld] if cur_ld else []))

        proc = None
        try:
            proc = await asyncio.create_subprocess_exec(
                pw_dump_bin,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=sub_env
            )
            stdout_data, stderr_data = await asyncio.wait_for(proc.communicate(), timeout=5.0)
            if proc.returncode != 0:
                err_msg = stderr_data.decode("utf-8", errors="replace").strip() if stderr_data else f"Exit code {proc.returncode}"
                return {
                    "active": True,
                    "nodes": [],
                    "ports": [],
                    "links": [],
                    "streams": [],
                    "raw_summary": empty_summary,
                    "error": err_msg
                }

            items = json.loads(stdout_data.decode("utf-8", errors="replace"))
            if not isinstance(items, list):
                items = []

            sup = self.get_or_create_pipewire_supervisor(process_id)
            matrix_data = sup.get_matrix_status() if sup else None

            # Query services, tasks, and hub sinks for human entity resolution
            entity_lookup: Dict[str, Dict[str, Any]] = {}
            try:
                with self.db_session_factory() as session:
                    from database.models import Service, ScheduledTask
                    hub_svc = session.get(Service, process_id) if hasattr(session, "get") else session.query(Service).get(process_id)
                    if hub_svc:
                        h_cfg = hub_svc.config or {}
                        pw_cfg = h_cfg.get("pipewire_config", h_cfg)
                        for vs in pw_cfg.get("virtual_sinks", []):
                            if vs.get("id"):
                                s_label = vs.get("name") or vs.get("id")
                                entity_lookup[vs.get("id").lower()] = {"label": s_label, "type": "sink", "id": None}
                                entity_lookup[f"{vs.get('id').lower()}.monitor"] = {"label": f"{s_label} (Monitor)", "type": "sink", "id": None}

                        for rs in pw_cfg.get("remote_sinks", []):
                            if rs.get("id"):
                                rs_label = rs.get("name") or rs.get("id")
                                entity_lookup[rs.get("id").lower()] = {"label": f"{rs_label} [AoIP Rx]", "type": "remote_sink", "id": None}
                                entity_lookup[f"{rs.get('id').lower()}.monitor"] = {"label": f"{rs_label} (Monitor) [AoIP Rx]", "type": "remote_sink", "id": None}

                    for s in session.query(Service).all():
                        s_label = s.alias or s.name or f"Service #{s.id}"
                        info_dict = {"label": s_label, "type": s.service_type, "id": s.id}
                        entity_lookup[f"ffmpeg_service_{s.id}"] = info_dict
                        entity_lookup[f"ffmpeg_proc_{s.id}"] = info_dict
                        entity_lookup[f"ffmpeg_{s.id}"] = info_dict
                        entity_lookup[f"kiosk_{s.id}"] = info_dict
                        entity_lookup[f"desktop_{s.id}"] = info_dict
                        if s.name:
                            entity_lookup[s.name.lower()] = info_dict
                        if s.alias:
                            entity_lookup[s.alias.lower()] = info_dict

                    for t in session.query(ScheduledTask).all():
                        t_label = t.alias or t.name or f"Task #{t.id}"
                        t_dict = {"label": t_label, "type": "task", "id": t.id}
                        entity_lookup[f"ffmpeg_task_{t.id}"] = t_dict
                        entity_lookup[f"ffmpeg_{t.id}"] = t_dict
                        if t.name:
                            entity_lookup[t.name.lower()] = t_dict
                        if t.alias:
                            entity_lookup[t.alias.lower()] = t_dict
            except Exception as e:
                self.logger.debug(f"Failed to build entity lookup for telemetry: {e}")

            nodes = []
            ports = []
            links = []

            for item in items:
                if not isinstance(item, dict):
                    continue
                itype = str(item.get("type", ""))
                info = item.get("info")
                info = info if isinstance(info, dict) else {}
                props = info.get("props")
                props = props if isinstance(props, dict) else {}
                iid = item.get("id")

                if itype.endswith(":Node") or itype == "PipeWire:Interface:Node":
                    node_name = props.get("node.name") if props.get("node.name") is not None else props.get("node.nick")
                    if node_name is None:
                        node_name = f"node-{iid}"

                    matched_info = entity_lookup.get(node_name.lower())
                    if not matched_info:
                        app_name = props.get("application.name") or props.get("media.name") or props.get("node.description")
                        if app_name and app_name.lower() in entity_lookup:
                            matched_info = entity_lookup[app_name.lower()]

                    if not matched_info and node_name.lower() in ("chromium", "firefox", "chrome", "cubeb"):
                        if matrix_data and isinstance(matrix_data.get("routes"), list):
                            for r in matrix_data["routes"]:
                                if r.get("source_entity_type") == "kiosk" and r.get("status") in ("linked", "linking"):
                                    matched_info = {"label": r.get("source_label"), "type": "kiosk", "id": r.get("source_entity_id")}
                                    break

                    nodes.append({
                        "id": iid,
                        "name": node_name,
                        "human_label": matched_info.get("label") if matched_info else (props.get("node.description") if props.get("node.description") and props.get("node.description") != node_name else None),
                        "entity_type": matched_info.get("type") if matched_info else None,
                        "entity_id": matched_info.get("id") if matched_info else None,
                        "media_class": props.get("media.class", ""),
                        "state": info.get("state", "unknown"),
                        "description": props.get("node.description") if props.get("node.description") is not None else (props.get("node.name") or "")
                    })
                elif itype.endswith(":Port") or itype == "PipeWire:Interface:Port":
                    port_name = props.get("port.name") if props.get("port.name") is not None else f"port-{iid}"
                    node_id = props.get("node.id") if props.get("node.id") is not None else info.get("node-id")
                    ports.append({
                        "id": iid,
                        "name": port_name,
                        "direction": props.get("port.direction", ""),
                        "node_id": node_id,
                        "audio_channel": props.get("audio.channel", "")
                    })
                elif itype.endswith(":Link") or itype == "PipeWire:Interface:Link":
                    output_node_id = info.get("output-node-id") if info.get("output-node-id") is not None else props.get("link.output.node")
                    output_port_id = info.get("output-port-id") if info.get("output-port-id") is not None else props.get("link.output.port")
                    input_node_id = info.get("input-node-id") if info.get("input-node-id") is not None else props.get("link.input.node")
                    input_port_id = info.get("input-port-id") if info.get("input-port-id") is not None else props.get("link.input.port")
                    links.append({
                        "id": iid,
                        "output_node_id": output_node_id,
                        "output_port_id": output_port_id,
                        "input_node_id": input_node_id,
                        "input_port_id": input_port_id,
                        "state": info.get("state", "")
                    })

            node_map = {n["id"]: n for n in nodes if "id" in n}
            port_map = {p["id"]: p for p in ports if "id" in p}
            for link in links:
                out_node = node_map.get(link.get("output_node_id"))
                out_port = port_map.get(link.get("output_port_id"))
                in_node = node_map.get(link.get("input_node_id"))
                in_port = port_map.get(link.get("input_port_id"))

                link["output_node_name"] = out_node["name"] if out_node else f"Node #{link.get('output_node_id')}"
                link["output_node_label"] = (out_node.get("human_label") or out_node["name"]) if out_node else f"Node #{link.get('output_node_id')}"
                link["output_port_name"] = out_port["name"] if out_port else f"Port #{link.get('output_port_id')}"
                link["input_node_name"] = in_node["name"] if in_node else f"Node #{link.get('input_node_id')}"
                link["input_node_label"] = (in_node.get("human_label") or in_node["name"]) if in_node else f"Node #{link.get('input_node_id')}"
                link["input_port_name"] = in_port["name"] if in_port else f"Port #{link.get('input_port_id')}"

            sup = self.get_or_create_pipewire_supervisor(process_id)
            matrix_data = sup.get_matrix_status() if sup else None

            aoip_sup = self.get_or_create_aoip_discovery_supervisor(process_id)
            aoip_data = aoip_sup.get_discovery_status() if aoip_sup else None

            sidecar_status = self._get_pipewire_sidecar_status(process_id)

            return {
                "active": True,
                "nodes": nodes,
                "ports": ports,
                "links": links,
                "streams": nodes,
                "matrix": matrix_data,
                "aoip_discovery": aoip_data,
                "sidecars": sidecar_status,
                "raw_summary": {
                    "nodes_count": len(nodes),
                    "ports_count": len(ports),
                    "links_count": len(links)
                },
                "error": None
            }
        except asyncio.TimeoutError:
            self.logger.warning(f"PipeWire telemetry timed out for process {process_id}")
            if proc:
                try:
                    proc.kill()
                    await proc.wait()
                except Exception:
                    pass
            return {
                "active": True,
                "nodes": [],
                "ports": [],
                "links": [],
                "streams": [],
                "raw_summary": empty_summary,
                "error": "pw-dump query timed out (5.0s)"
            }
        except json.JSONDecodeError as jde:
            self.logger.warning(f"PipeWire telemetry failed to parse json for process {process_id}: {jde}")
            return {
                "active": True,
                "nodes": [],
                "ports": [],
                "links": [],
                "streams": [],
                "raw_summary": empty_summary,
                "error": f"Invalid JSON from pw-dump: {jde}"
            }
        except Exception as err:
            self.logger.warning(f"PipeWire telemetry error for process {process_id}: {err}")
            return {
                "active": True,
                "nodes": [],
                "ports": [],
                "links": [],
                "streams": [],
                "raw_summary": empty_summary,
                "error": str(err)
            }
        finally:
            if proc and proc.returncode is None:
                try:
                    proc.kill()
                    await proc.wait()
                except Exception:
                    pass

    def get_or_create_pipewire_supervisor(self, hub_id: int):
        """
        Retrieves the active PipeWireMatrixSupervisor for hub_id, or instantiates and
        starts it on-demand if the parent PipeWire process is alive in OS (self-healing).
        """
        hub_key = int(hub_id)
        sup = self.pipewire_supervisors.get(hub_key)
        if sup:
            return sup

        # Verify hub liveness in OS (either normal subprocess or reattached PID)
        target_pid = self.reattached_pids.get(hub_key)
        proc = self.processes.get(hub_key)
        is_alive = (proc is not None and getattr(proc, "returncode", None) is None) or (bool(target_pid) and psutil.pid_exists(target_pid))
        if is_alive:
            try:
                with self.db_session_factory() as session:
                    from database.models import Service
                    s_obj = session.get(Service, hub_key) if hasattr(session, "get") else session.query(Service).get(hub_key)
                    if s_obj and getattr(s_obj, "service_type", None) == "pipewire_hub":
                        from core.pipewire_matrix_supervisor import PipeWireMatrixSupervisor
                        sup = PipeWireMatrixSupervisor(hub_key, self)
                        self.pipewire_supervisors[hub_key] = sup
                        try:
                            loop = asyncio.get_running_loop()
                            loop.create_task(sup.start())
                        except RuntimeError:
                            asyncio.create_task(sup.start())
                        self.logger.info(f"Self-healed missing PipeWireMatrixSupervisor for running hub #{hub_key}")
                        return sup
            except Exception as e:
                self.logger.error(f"Failed to auto-heal supervisor for hub #{hub_key}: {e}")
        return None

    def get_or_create_aoip_discovery_supervisor(self, hub_id: int):
        """
        Retrieves the active AoIpDiscoverySupervisor for hub_id, or instantiates and
        starts it on-demand if the parent PipeWire process is alive in OS (self-healing).
        """
        hub_key = int(hub_id)
        sup = self.aoip_discovery_supervisors.get(hub_key)
        if sup:
            return sup

        target_pid = self.reattached_pids.get(hub_key)
        proc = self.processes.get(hub_key)
        is_alive = (proc is not None and getattr(proc, "returncode", None) is None) or (bool(target_pid) and psutil.pid_exists(target_pid))
        if is_alive:
            try:
                with self.db_session_factory() as session:
                    from database.models import Service
                    s_obj = session.get(Service, hub_key) if hasattr(session, "get") else session.query(Service).get(hub_key)
                    if s_obj and getattr(s_obj, "service_type", None) == "pipewire_hub":
                        h_cfg = s_obj.config or {}
                        pw_cfg = h_cfg.get("pipewire_config", h_cfg)
                        aes_net = pw_cfg.get("aes67_network", {})
                        if aes_net.get("enabled"):
                            from core.aoip_discovery_supervisor import AoIpDiscoverySupervisor
                            sup = AoIpDiscoverySupervisor(hub_key, self)
                            self.aoip_discovery_supervisors[hub_key] = sup
                            try:
                                loop = asyncio.get_running_loop()
                                loop.create_task(sup.start())
                            except RuntimeError:
                                asyncio.create_task(sup.start())
                            self.logger.info(f"Self-healed missing AoIpDiscoverySupervisor for running hub #{hub_key}")
                            return sup
            except Exception as e:
                self.logger.error(f"Failed to auto-heal AoIP discovery supervisor for hub #{hub_key}: {e}")
        return None

    def notify_pipewire_matrix_change(self, hub_id: Optional[int] = None):
        """Notifies active PipeWireMatrixSupervisor(s) to immediately re-evaluate and reconcile connections."""
        if hub_id is not None:
            sup = self.get_or_create_pipewire_supervisor(int(hub_id))
            if sup:
                sup.trigger_reconcile()
        else:
            # Check all running processes to ensure any surviving hubs have supervisors
            all_active_keys = set(list(self.processes.keys()) + list(self.reattached_pids.keys()))
            for p_id in all_active_keys:
                self.get_or_create_pipewire_supervisor(p_id)
            for sup in list(self.pipewire_supervisors.values()):
                sup.trigger_reconcile()

    def _build_desktop_cmds(self, media_proc) -> Tuple[List[str], List[str], List[str], int, int]:
        """
        Builds command arguments for Xvfb, xset, and x11vnc for a virtual desktop service.
        Returns (xvfb_cmd, xset_cmd, x11vnc_cmd, display_num, vnc_port).
        """
        cfg = media_proc.config or {}
        desk_cfg = cfg.get("desktop_config", cfg)
        display_num = int(desk_cfg.get("display_num", 99))
        resolution = str(desk_cfg.get("resolution", "1920x1080"))
        color_depth = int(desk_cfg.get("color_depth", 24))
        vnc_port = int(desk_cfg.get("vnc_port", 5900 + display_num))

        xvfb_bin = shutil.which("Xvfb") or "Xvfb"
        xvfb_cmd = [
            xvfb_bin,
            f":{display_num}",
            "-screen", "0", f"{resolution}x{color_depth}",
            "-nocursor",
            "-noreset",
            "-nolisten", "tcp",
            "-s", "0",
            "-dpms",
        ]

        xset_bin = shutil.which("xset") or "xset"
        xset_cmd = [
            xset_bin,
            "-display", f":{display_num}",
            "s", "off",
            "-dpms",
            "s", "noblank",
        ]

        xsetroot_bin = shutil.which("xsetroot") or "xsetroot"
        bg_color = str(desk_cfg.get("bg_color", "#1e293b"))
        xsetroot_cmd = [
            xsetroot_bin,
            "-display", f":{display_num}",
            "-cursor_name", "left_ptr",
            "-solid", bg_color,
        ]

        x11vnc_bin = shutil.which("x11vnc") or "x11vnc"
        x11vnc_cmd = [
            x11vnc_bin,
            "-display", f":{display_num}",
            "-rfbport", str(vnc_port),
            "-localhost",
            "-nopw",
            "-forever",
            "-shared",
            "-cursor", "arrow",
            "-nocursorshape",
        ]

        return xvfb_cmd, xset_cmd, xsetroot_cmd, x11vnc_cmd, display_num, vnc_port

    @staticmethod
    def _iter_pipewire_targets(cfg: dict) -> List[dict]:
        """Collect all PipeWire-eligible endpoint dicts across primary I/O and active ZMQ fallback."""
        if not isinstance(cfg, dict):
            return []
        inp_c = cfg.get("input_config", {})
        out_c = cfg.get("output_config", {})
        targets: List[Any] = [inp_c, out_c]
        if isinstance(inp_c, dict):
            if "input1" in inp_c:
                targets.append(inp_c.get("input1"))
            if "input2" in inp_c:
                targets.append(inp_c.get("input2"))

        try:
            from core.zmq_fallback import is_zmq_fallback_enabled
        except ImportError:
            from backend.core.zmq_fallback import is_zmq_fallback_enabled

        if is_zmq_fallback_enabled(cfg):
            fb_c = cfg.get("fallback_input")
            if isinstance(fb_c, dict):
                targets.append(fb_c)
                if "input1" in fb_c:
                    targets.append(fb_c.get("input1"))
                if fb_c.get("use_secondary_input") and "input2" in fb_c:
                    targets.append(fb_c.get("input2"))

        return [t for t in targets if isinstance(t, dict)]

    @staticmethod
    def _is_sound_server_available() -> bool:
        """Checks if a local PulseAudio or PipeWire daemon socket is available."""
        if os.environ.get("PULSE_SERVER"):
            return True
        uid = os.geteuid() if hasattr(os, "geteuid") else 1000
        for sock in (f"/run/user/{uid}/pulse/native", f"/run/user/{uid}/pipewire-0", "/var/run/pulse/native"):
            if os.path.exists(sock):
                return True
        return False

    def _build_kiosk_cmds(self, media_proc, session) -> Tuple[List[str], int, Optional[str]]:
        """
        Builds the CLI launch arguments for a kiosk_browser service using the Launcher Strategy Pattern.
        Returns: (cmd, display_num, ephemeral_profile_dir)
        """
        from database.models import Service, FfmpegBuild
        from core.software_manager import software_manager

        cfg = media_proc.config or {}
        k_cfg = cfg.get("kiosk_config", cfg)

        # 1. Resolve target Virtual Desktop and DISPLAY
        desktop_id = k_cfg.get("desktop_service_id") or k_cfg.get("target_desktop_service_id")
        if not desktop_id:
            raise ValueError(f"Kiosk service '{media_proc.name}' requires a linked Virtual Desktop (desktop_service_id).")

        desktop_svc = session.get(Service, int(desktop_id)) if hasattr(session, "get") else session.query(Service).get(int(desktop_id))
        if not desktop_svc:
            raise ValueError(f"Target Virtual Desktop service #{desktop_id} was not found.")

        d_cfg = (desktop_svc.config or {}).get("desktop_config", desktop_svc.config or {})
        display_num = int(d_cfg.get("display_num", 99))
        resolution = str(d_cfg.get("resolution", "1920x1080")).lower()
        if "x" in resolution:
            parts = resolution.split("x", 1)
            try:
                desk_width = int(parts[0].strip())
                desk_height = int(parts[1].strip())
            except ValueError:
                desk_width, desk_height = 1920, 1080
        else:
            desk_width, desk_height = 1920, 1080

        # 2. Resolve browser engine and binary
        engine_id = str(k_cfg.get("engine_id", "chromium")).lower()
        if engine_id not in ("chromium", "firefox"):
            engine_id = "chromium"

        build_id = k_cfg.get("build_id") or cfg.get("software_build_id") or cfg.get("ffmpeg_build_id") or getattr(media_proc, "ffmpeg_build_id", None)
        browser_bin = None

        if build_id and str(build_id).lower() != "system":
            build = session.get(FfmpegBuild, int(build_id)) if hasattr(session, "get") else session.query(FfmpegBuild).get(int(build_id))
            if build and build.binary_path and os.path.exists(build.binary_path):
                browser_bin = build.binary_path
                if build.software_type in ("chromium", "firefox"):
                    engine_id = build.software_type

        if not browser_bin:
            # Fallback to system audit or PATH
            audit_res = software_manager.audit_system_binary(engine_id)
            if audit_res.get("found") and audit_res.get("path"):
                browser_bin = audit_res["path"]
            elif engine_id == "chromium":
                browser_bin = shutil.which("chromium") or shutil.which("google-chrome") or shutil.which("chromium-browser")
            elif engine_id == "firefox":
                browser_bin = shutil.which("firefox") or shutil.which("firefox-esr")

        if not browser_bin or not os.path.exists(browser_bin):
            raise FileNotFoundError(
                f"No executable binary found for browser engine '{engine_id}'. "
                f"Please install {engine_id} on the host system or provision an official release in Settings → Software."
            )

        desktop_audio_backend = d_cfg.get("audio_backend", "alsa_loopback")

        apulse_bin = None
        if engine_id == "firefox" and desktop_audio_backend != "pipewire_hub":
            apulse_bin = shutil.which("apulse")
            if not apulse_bin:
                if not self._is_sound_server_available():
                    raise FileNotFoundError(
                        "Firefox audio on raw ALSA systems requires 'apulse'. "
                        "Please install apulse on the host system ('sudo apt update && sudo apt install -y apulse')."
                    )
                self.logger.warning(
                    "apulse not found on host; Firefox will attempt to use system PulseAudio/PipeWire "
                    "which may not route audio to the isolated ALSA Loopback device."
                )

        # 3. Kiosk options
        target_source = str(k_cfg.get("target_source", "https://google.com")).strip()
        if not target_source:
            target_source = "about:blank"

        hide_scrollbars = bool(k_cfg.get("hide_scrollbars", True))
        gpu_accel = str(k_cfg.get("gpu_acceleration", "auto")).lower()
        custom_flags = str(k_cfg.get("custom_flags", "")).strip()

        # Resolve Profile Mode: 'ephemeral' vs 'persistent'
        profile_mode = str(k_cfg.get("profile_mode", "ephemeral")).lower()
        if profile_mode == "persistent":
            persistent_base = os.path.abspath("data/kiosk_profiles")
            os.makedirs(persistent_base, exist_ok=True)
            profile_dir = os.path.join(persistent_base, str(media_proc.id))
            ephemeral_profile_dir = None
        else:
            prefix = "cr" if engine_id == "chromium" else "ff"
            profile_dir = f"/tmp/kiosk_{prefix}_{media_proc.id}"
            ephemeral_profile_dir = profile_dir
        os.makedirs(profile_dir, exist_ok=True)

        # Resolve ALSA Loopback Subdevice for browser audio isolation
        raw_sub = d_cfg.get("alsa_subdevice")
        if raw_sub is not None:
            try:
                alsa_subdevice = int(raw_sub)
            except (ValueError, TypeError):
                alsa_subdevice = int(display_num) % 8
        else:
            alsa_subdevice = int(display_num) % 8

        # Generate sandboxed asound.conf and .asoundrc pointing to hw:Loopback,0,<subdevice>
        if desktop_audio_backend != "pipewire_hub":
            asound_content = (
                f"pcm.!default {{\n"
                f"    type plug\n"
                f"    slave.pcm \"hw:Loopback,0,{alsa_subdevice}\"\n"
                f"}}\n"
                f"ctl.!default {{\n"
                f"    type hw\n"
                f"    card \"Loopback\"\n"
                f"}}\n"
            )
            for fname in ("asound.conf", ".asoundrc"):
                fpath = os.path.join(profile_dir, fname)
                try:
                    with open(fpath, "w", encoding="utf-8") as af:
                        af.write(asound_content)
                except Exception as a_err:
                    self.logger.warning(f"Failed to write ALSA sandbox config {fname} in {profile_dir}: {a_err}")

        # Resolve Cache Mode: 'ram', 'disabled', or 'custom'
        # Backwards compatibility: disk_cache_disabled maps to cache_mode='disabled'
        if "cache_mode" in k_cfg:
            cache_mode = str(k_cfg.get("cache_mode", "ram")).lower()
        else:
            cache_mode = "disabled" if k_cfg.get("disk_cache_disabled") is True else "ram"

        cache_dir = None
        if cache_mode != "disabled":
            cache_dir = self.get_kiosk_cache_dir(media_proc.id, session=session)
            os.makedirs(cache_dir, exist_ok=True)
        active_prefix = "cr" if engine_id == "chromium" else "ff"
        try:
            self.cleanup_kiosk_caches(
                media_proc.id,
                keep_prefix=None if cache_mode == "disabled" else active_prefix,
                session=session,
            )
        except Exception as cache_err:
            self.logger.debug(f"Kiosk cache hygiene notice for service #{media_proc.id}: {cache_err}")

        # 4. Launcher Strategy implementation
        if engine_id == "chromium":
            cmd = [
                browser_bin,
                f"--user-data-dir={profile_dir}",
            ]
            if desktop_audio_backend != "pipewire_hub":
                cmd.append(f"--alsa-output-device=plughw:Loopback,0,{alsa_subdevice}")
                cmd.append("--disable-features=Translate,TranslateUI,BlinkGenPropertyTrees")
            else:
                cmd.append("--disable-features=Translate,TranslateUI,BlinkGenPropertyTrees,AudioServiceSandbox")
            cmd.extend([
                "--no-first-run",
                "--noerrdialogs",
                "--disable-session-crashed-bubble",
                "--disable-translate",
                "--autoplay-policy=no-user-gesture-required",
                "--disable-dev-shm-usage",
                "--disable-crash-reporter",
                "--no-crashpad",
                "--disable-breakpad",
                "--disable-infobars",
                "--test-type",
                "--no-default-browser-check",
                "--password-store=basic",
                "--use-mock-keychain",
                "--disable-blink-features=AutomationControlled",
                "--disable-sync",
                "--disable-background-networking",
                "--disable-component-update",
                "--disable-domain-reliability",
                "--disable-client-side-phishing-detection",
                "--disable-default-apps",
                "--log-level=3",
                "--silent-debugger-extension-api",
                "--window-position=0,0",
                f"--window-size={desk_width},{desk_height}",
                "--start-fullscreen",
                "--start-maximized",
                "--kiosk",
            ])

            # In Chromium profile: write Preferences to disable translate popup
            default_pref_dir = os.path.join(profile_dir, "Default")
            os.makedirs(default_pref_dir, exist_ok=True)
            pref_file = os.path.join(default_pref_dir, "Preferences")
            try:
                import json
                existing_prefs = {}
                if os.path.exists(pref_file):
                    with open(pref_file, "r", encoding="utf-8") as pf:
                        existing_prefs = json.load(pf)
                existing_prefs["translate"] = {"enabled": False}
                existing_prefs["translate_blocked_languages"] = ["all"]
                with open(pref_file, "w", encoding="utf-8") as pf:
                    json.dump(existing_prefs, pf, indent=2)
            except Exception as pref_err:
                self.logger.debug(f"Failed to inject Chromium preferences: {pref_err}")

            if os.geteuid() == 0 or os.environ.get("FFMPEG_GUI_CONTAINER"):
                cmd.append("--no-sandbox")

            if hide_scrollbars:
                cmd.extend(["--hide-scrollbars", "--disable-overlay-scrollbar"])
            if cache_mode == "disabled":
                cmd.extend(["--disk-cache-dir=/dev/null", "--media-cache-size=1", "--disk-cache-size=1"])
            else:
                cmd.extend([
                    f"--disk-cache-dir={cache_dir}",
                    f"--shader-cache-dir={os.path.join(cache_dir, 'shaders')}",
                    "--disk-cache-size=104857600",
                    "--media-cache-size=52428800"
                ])
            if gpu_accel == "enabled":
                cmd.extend(["--enable-gpu-rasterization", "--ignore-gpu-blocklist"])
            elif gpu_accel == "disabled":
                cmd.append("--disable-gpu")
            if custom_flags:
                cmd.extend(shlex.split(custom_flags))

            cmd.append(target_source)

        else:  # firefox
            # Clean stale lock files from previous runs to prevent "profile cannot be loaded or is in use"
            for lock_name in ("lock", ".parentlock", "parent.lock"):
                lock_path = os.path.join(profile_dir, lock_name)
                if os.path.islink(lock_path) or os.path.exists(lock_path):
                    try:
                        os.unlink(lock_path)
                    except OSError:
                        pass

            user_js_lines = [
                '// Auto-generated by ffmpeg-gui for Kiosk Service',
                'user_pref("browser.shell.checkDefaultBrowser", false);',
                'user_pref("browser.startup.page", 0);',
                'user_pref("browser.translations.enable", false);',
                'user_pref("browser.sessionstore.resume_from_crash", false);',
                'user_pref("browser.sessionstore.max_resumed_crashes", -1);',
                'user_pref("toolkit.startup.max_resumed_crashes", -1);',
                'user_pref("media.autoplay.default", 0);',
                'user_pref("media.autoplay.blocking_policy", 0);',
                'user_pref("media.cubeb.backend", "pulse");',
                'user_pref("media.cubeb.sandbox", false);',
                'user_pref("security.sandbox.content.write_path_whitelist", "/dev/snd/");',
                'user_pref("security.sandbox.content.read_path_whitelist", "/dev/snd/,/sys/devices/");',
                'user_pref("toolkit.telemetry.enabled", false);',
                'user_pref("datareporting.healthreport.uploadEnabled", false);',
                'user_pref("accessibility.force_disabled", 1);',
                'user_pref("app.normandy.enabled", false);',
                'user_pref("app.shield.optoutstudies.enabled", false);',
                'user_pref("browser.discovery.enabled", false);',
                'user_pref("extensions.pocket.enabled", false);',
                'user_pref("network.captive-portal-service.enabled", false);',
                f'user_pref("browser.window.width", {desk_width});',
                f'user_pref("browser.window.height", {desk_height});',
                'user_pref("privacy.resistFingerprinting", false);',
            ]

            if cache_mode == "disabled":
                user_js_lines.extend([
                    'user_pref("browser.cache.disk.enable", false);',
                    'user_pref("browser.cache.memory.enable", true);',
                ])
            else:
                user_js_lines.extend([
                    'user_pref("browser.cache.disk.enable", true);',
                    f'user_pref("browser.cache.disk.parent_directory", "{cache_dir}");',
                    'user_pref("browser.cache.disk.smart_size.enabled", false);',
                    'user_pref("browser.cache.disk.capacity", 102400);',
                    'user_pref("media.cache_size", 51200);',
                ])

            if gpu_accel == "enabled":
                user_js_lines.append('user_pref("layers.acceleration.force-enabled", true);')

            # Unattended Kiosk Display Shield: suppress browser notification bars, infobars and banners
            user_js_lines.append('user_pref("toolkit.legacyUserProfileCustomizations.stylesheets", true);')
            chrome_dir = os.path.join(profile_dir, "chrome")
            os.makedirs(chrome_dir, exist_ok=True)
            css_path = os.path.join(chrome_dir, "userChrome.css")
            css_rules = [
                "/* Unattended Kiosk Display: suppress browser notification bars, infobars and banners */",
                "notificationbox,",
                "notification-message-bar,",
                ".notificationbox-stack,",
                "#global-notificationbox,",
                "#tab-notification-deck {",
                "    display: none !important;",
                "}"
            ]
            if hide_scrollbars:
                css_rules.append("/* Hide scrollbars */")
                css_rules.append("* { scrollbar-width: none !important; }")
            with open(css_path, "w", encoding="utf-8") as f:
                f.write("\n".join(css_rules) + "\n")

            user_js_path = os.path.join(profile_dir, "user.js")
            with open(user_js_path, "w", encoding="utf-8") as f:
                f.write("\n".join(user_js_lines) + "\n")

            cmd = [
                browser_bin,
                "--kiosk",
                "--no-remote",
                "-width", str(desk_width),
                "-height", str(desk_height),
                "-profile", profile_dir
            ]
            if custom_flags:
                cmd.extend(shlex.split(custom_flags))

            cmd.append(target_source)

            if apulse_bin:
                cmd.insert(0, apulse_bin)

        # Ensure executable permissions on browser binary and any sibling helpers
        bin_dir = os.path.dirname(browser_bin)
        if os.path.isdir(bin_dir):
            for helper in ("chrome_crashpad_handler", "chrome-sandbox", "crashreporter", "glxtest", "vaapitest"):
                h_path = os.path.join(bin_dir, helper)
                if os.path.exists(h_path):
                    try:
                        os.chmod(h_path, 0o755)
                    except Exception:
                        pass
        try:
            os.chmod(browser_bin, 0o755)
        except Exception:
            pass

        return cmd, display_num, profile_dir

    async def _ensure_kiosk_fullscreen(self, display_num: int):
        """Asynchronously snaps and resizes kiosk browser windows to full screen if xdotool is present."""
        xdotool_bin = shutil.which("xdotool")
        if not xdotool_bin:
            return

        env = {**os.environ, "DISPLAY": f":{display_num}"}
        # Check at 1s, 2.5s, 5s after launch to catch the window once it is mapped on X11
        for delay in (1.0, 1.5, 2.5):
            await asyncio.sleep(delay)
            try:
                geom_proc = await asyncio.create_subprocess_exec(
                    xdotool_bin, "getdisplaygeometry",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                    env=env
                )
                stdout, _ = await asyncio.wait_for(geom_proc.communicate(), timeout=1.0)
                parts = stdout.decode("utf-8").strip().split()
                if len(parts) >= 2:
                    w, h = parts[0], parts[1]
                else:
                    w, h = "1920", "1080"

                search_proc = await asyncio.create_subprocess_exec(
                    xdotool_bin, "search", "--onlyvisible", "--name", ".*",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                    env=env
                )
                stdout, _ = await asyncio.wait_for(search_proc.communicate(), timeout=2.0)
                wids = [wid.strip() for wid in stdout.decode("utf-8").splitlines() if wid.strip()]
                for wid in wids:
                    await asyncio.create_subprocess_exec(
                        xdotool_bin, "windowmove", wid, "0", "0",
                        stdout=asyncio.subprocess.DEVNULL,
                        stderr=asyncio.subprocess.DEVNULL,
                        env=env
                    )
                    await asyncio.create_subprocess_exec(
                        xdotool_bin, "windowsize", wid, w, h,
                        stdout=asyncio.subprocess.DEVNULL,
                        stderr=asyncio.subprocess.DEVNULL,
                        env=env
                    )
                    await asyncio.create_subprocess_exec(
                        xdotool_bin, "windowraise", wid,
                        stdout=asyncio.subprocess.DEVNULL,
                        stderr=asyncio.subprocess.DEVNULL,
                        env=env
                    )
            except Exception as e:
                self.logger.debug(f"xdotool kiosk window sizing notice for display :{display_num}: {e}")

    def get_kiosk_cache_dir(self, service_id: int, session=None) -> str:
        """Resolves the designated cache directory path for a kiosk_browser service."""
        from database.models import Service, Storage
        close_session = False
        if session is None:
            session = self.db_session_factory()
            close_session = True
        try:
            svc = session.get(Service, int(service_id)) if hasattr(session, "get") else session.query(Service).get(int(service_id))
            engine_id = "chromium"
            cache_storage_id = None
            if svc and svc.config:
                k_cfg = svc.config.get("kiosk_config", svc.config)
                engine_id = str(k_cfg.get("engine_id", "chromium")).lower()
                cache_storage_id = k_cfg.get("cache_storage_id")

            base_cache_path = None
            if cache_storage_id:
                st = session.get(Storage, int(cache_storage_id)) if hasattr(session, "get") else session.query(Storage).get(int(cache_storage_id))
                if st and st.path:
                    base_cache_path = st.path

            if not base_cache_path:
                def_st = session.query(Storage).filter(Storage.type == "cache", Storage.is_default == True).first()
                if def_st and def_st.path:
                    base_cache_path = def_st.path
                else:
                    base_cache_path = "/dev/shm/ffmpeg-gui-cache" if os.path.exists("/dev/shm") else os.path.abspath("data/cache")

            prefix = "cr" if "chrome" in engine_id or "chromium" in engine_id else "ff"
            return os.path.join(base_cache_path, f"{prefix}_{service_id}")
        finally:
            if close_session:
                session.close()

    def cleanup_kiosk_caches(self, service_id: int, keep_prefix: Optional[str] = None, session=None) -> int:
        """
        Reclaim Chromium/Firefox kiosk cache directories across active base paths.
        When keep_prefix ('cr' or 'ff') is set, only stale sibling engine caches are removed.
        """
        from database.models import Service, Storage
        close_session = False
        if session is None:
            session = self.db_session_factory()
            close_session = True
        freed_bytes = 0
        try:
            candidate_roots = set()
            svc = session.get(Service, int(service_id)) if hasattr(session, "get") else session.query(Service).get(int(service_id))
            if svc:
                k_cfg = (svc.config or {}).get("kiosk_config", svc.config or {})
                cache_storage_id = k_cfg.get("cache_storage_id")
                if cache_storage_id:
                    st = session.get(Storage, int(cache_storage_id)) if hasattr(session, "get") else session.query(Storage).get(int(cache_storage_id))
                    if st and st.path:
                        candidate_roots.add(st.path)
            def_st = session.query(Storage).filter(Storage.type == "cache", Storage.is_default == True).first()
            if def_st and def_st.path:
                candidate_roots.add(def_st.path)
            candidate_roots.add("/dev/shm/ffmpeg-gui-cache" if os.path.exists("/dev/shm") else os.path.abspath("data/cache"))

            for root_dir in candidate_roots:
                for prefix in ("cr", "ff"):
                    if keep_prefix and prefix == keep_prefix:
                        continue
                    target = os.path.join(root_dir, f"{prefix}_{int(service_id)}")
                    if os.path.exists(target):
                        for r, _dirs, files in os.walk(target):
                            for fn in files:
                                try:
                                    freed_bytes += os.path.getsize(os.path.join(r, fn))
                                except OSError:
                                    pass
                        try:
                            shutil.rmtree(target, ignore_errors=True)
                        except Exception as e:
                            self.logger.warning(f"Error purging kiosk cache {target}: {e}")
        finally:
            if close_session:
                session.close()
        return freed_bytes

    def clear_kiosk_cache(self, service_id: int, session=None) -> int:
        """Purges all kiosk browser cache directories (cr_<id> & ff_<id>) and returns freed bytes."""
        active_cache_dir = self.get_kiosk_cache_dir(service_id, session=session)
        freed_bytes = self.cleanup_kiosk_caches(service_id, keep_prefix=None, session=session)
        try:
            os.makedirs(active_cache_dir, exist_ok=True)
        except OSError:
            pass
        return freed_bytes

    async def _spawn_x11vnc(
        self,
        process_id: int,
        display_num: int,
        vnc_port: int,
        log_path: str,
        sub_env: Optional[dict] = None
    ) -> Optional[asyncio.subprocess.Process]:
        """Spawns an x11vnc subprocess for the specified virtual desktop display."""
        x11vnc_bin = shutil.which("x11vnc")
        if not x11vnc_bin:
            self.logger.error("x11vnc binary not found on host system.")
            return None

        x11vnc_cmd = [
            x11vnc_bin,
            "-display", f":{display_num}",
            "-rfbport", str(vnc_port),
            "-localhost",
            "-nopw",
            "-forever",
            "-shared",
            "-cursor", "arrow",
            "-nocursorshape",
        ]
        base_env = sub_env or os.environ
        vnc_env = {
            **base_env,
            "FFMPEG_GUI_PROCESS_ID": str(process_id),
            "DISPLAY": f":{display_num}"
        }

        try:
            log_handle = open(log_path, "ab", buffering=0)
            vnc_proc = await asyncio.create_subprocess_exec(
                *x11vnc_cmd,
                stdout=log_handle,
                stderr=asyncio.subprocess.STDOUT,
                stdin=asyncio.subprocess.DEVNULL,
                env=vnc_env
            )
            try:
                log_handle.close()
            except Exception:
                pass

            if process_id not in self.auxiliary_processes:
                self.auxiliary_processes[process_id] = []
            self.auxiliary_processes[process_id].append(vnc_proc)

            if process_id not in self.auxiliary_pids:
                self.auxiliary_pids[process_id] = []
            if vnc_proc.pid not in self.auxiliary_pids[process_id]:
                self.auxiliary_pids[process_id].append(vnc_proc.pid)

            self.logger.info(f"Spawned x11vnc for desktop service {process_id} (PID: {vnc_proc.pid}, port: {vnc_port}, display: :{display_num})")
            return vnc_proc
        except Exception as e:
            self.logger.error(f"Failed to spawn x11vnc for service {process_id}: {e}")
            return None

    def find_auxiliary_pids(self, process_id: int, svc_type: str = "desktop") -> List[int]:
        """
        Discovers active auxiliary OS processes associated with this service ID (e.g. x11vnc, browser for desktop,
        or ptp4l, phc2sys for pipewire_hub).
        """
        if svc_type not in ("desktop", "pipewire_hub"):
            return []

        if svc_type == "pipewire_hub":
            aux_pids = []
            ptp_token = f"ptp4l_{process_id}.conf"
            # Look up interface for phc2sys matching if applicable
            target_iface = None
            if self.db_session_factory:
                try:
                    with self.db_session_factory() as session:
                        from database.models import Service
                        s_proc = session.get(Service, process_id) if hasattr(session, "get") else session.query(Service).get(process_id)
                        if s_proc:
                            cfg = s_proc.config or {}
                            pw_cfg = cfg.get("pipewire_config", cfg)
                            aes_net = pw_cfg.get("aes67_network", {})
                            if aes_net.get("enabled"):
                                target_iface = aes_net.get("interface")
                except Exception:
                    pass

            for proc in psutil.process_iter(['pid', 'name', 'cmdline']):
                try:
                    pid = proc.info['pid']
                    cmdline = proc.info.get('cmdline') or []
                    cmd_str = " ".join(cmdline)
                    if "ptp4l" in cmd_str and ptp_token in cmd_str:
                        if pid not in aux_pids:
                            aux_pids.append(pid)
                    elif target_iface and "phc2sys" in cmd_str and f"-s {target_iface}" in cmd_str:
                        if pid not in aux_pids:
                            aux_pids.append(pid)
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                    continue
            return aux_pids

        with self.db_session_factory() as session:
            from database.models import Service
            media_proc = session.get(Service, process_id) if hasattr(session, "get") else session.query(Service).get(process_id)
            if not media_proc or getattr(media_proc, "service_type", None) != "desktop":
                return []
            desk_cfg = (media_proc.config or {}).get("desktop_config", media_proc.config or {})
            target_display = int(desk_cfg.get("display_num", 99))

        aux_pids = []
        str_proc_id = str(process_id)
        main_pid = self.reattached_pids.get(process_id) or (self.processes.get(process_id).pid if self.processes.get(process_id) else None)

        for proc in psutil.process_iter(['pid', 'name']):
            try:
                pid = proc.info['pid']
                if main_pid is not None and pid == main_pid:
                    continue

                name = (proc.info['name'] or '').lower()
                # Auxiliary binaries for desktop (Xvfb is the main process, never an auxiliary)
                is_target = any(bin_name in name for bin_name in ['x11vnc', 'chromium', 'chrome', 'firefox', 'cog'])
                if not is_target:
                    continue

                matches = False
                try:
                    env = proc.environ()
                    if env.get("FFMPEG_GUI_PROCESS_ID") == str_proc_id:
                        matches = True
                except Exception:
                    pass

                if not matches:
                    try:
                        cmdline = " ".join(proc.cmdline())
                        disp_str = f":{target_display}"
                        if disp_str in cmdline:
                            matches = True
                    except Exception:
                        pass

                if matches and pid not in aux_pids:
                    aux_pids.append(pid)
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
        return aux_pids

    async def _ensure_desktop_vnc(self, process_id: int, log_path: Optional[str] = None):
        """Ensures that x11vnc is running for a desktop service whose Xvfb is alive."""
        with self.db_session_factory() as session:
            from database.models import Service
            media_proc = session.get(Service, process_id) if hasattr(session, "get") else session.query(Service).get(process_id)
            if not media_proc or getattr(media_proc, "service_type", None) != "desktop":
                return
            desk_cfg = (media_proc.config or {}).get("desktop_config", media_proc.config or {})
            display_num = int(desk_cfg.get("display_num", 99))
            vnc_port = int(desk_cfg.get("vnc_port", 5900 + display_num))
            if not log_path:
                log_path = self.get_process_log_path(process_id, media_proc.log_storage_id, session=session)

        # Check if an x11vnc process is already alive in tracked auxiliary PIDs
        existing_pids = list(self.auxiliary_pids.get(process_id, []))
        for apid in existing_pids:
            try:
                p = psutil.Process(apid)
                if "x11vnc" in (p.name() or "").lower() and p.is_running():
                    return
            except Exception:
                pass

        # Also search OS in case it was already running untracked
        found_pids = self.find_auxiliary_pids(process_id, svc_type="desktop")
        for fpid in found_pids:
            try:
                p = psutil.Process(fpid)
                if "x11vnc" in (p.name() or "").lower() and p.is_running():
                    if fpid not in self.auxiliary_pids.setdefault(process_id, []):
                        self.auxiliary_pids[process_id].append(fpid)
                    return
            except Exception:
                pass

        # Spawn x11vnc
        await self._spawn_x11vnc(
            process_id=process_id,
            display_num=display_num,
            vnc_port=vnc_port,
            log_path=log_path
        )

    def _rotate_or_truncate_active_process_log(
        self, process_id: int, log_path: str, log_file_obj, limit_bytes: int
    ):
        """Compresses or truncates an active process log file in-place when it exceeds limit_bytes."""
        import gzip
        import shutil

        parent_dir = os.path.dirname(os.path.abspath(log_path))
        rotated_ok = False
        tmp_path = f"{log_path}.1.gz.rot_tmp"
        try:
            usage = shutil.disk_usage(parent_dir)
            has_room = (
                usage.total > 0
                and (usage.used / usage.total) < 0.85
                and usage.free > max(limit_bytes // 2, 1024 * 1024)
            )
            if has_room:
                max_live_backups = 3
                for idx in range(max_live_backups - 1, 0, -1):
                    src = f"{log_path}.{idx}.gz"
                    dst = f"{log_path}.{idx + 1}.gz"
                    if os.path.exists(src):
                        try:
                            os.replace(src, dst)
                        except Exception:
                            pass
                with open(log_path, "rb") as f_in:
                    with gzip.open(tmp_path, "wb") as f_out:
                        shutil.copyfileobj(f_in, f_out)
                os.replace(tmp_path, f"{log_path}.1.gz")
                rotated_ok = True
        except Exception as rot_err:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass
            self.logger.debug(f"Live compression rotation skipped for {log_path}: {rot_err}")

        try:
            log_file_obj.flush()
        except Exception:
            pass
        try:
            os.ftruncate(log_file_obj.fileno(), 0)
            log_file_obj.seek(0)
        except Exception:
            try:
                os.truncate(log_path, 0)
            except Exception:
                pass

        action_label = "rotated to .1.gz" if rotated_ok else "truncated in-place"
        warn_msg = (
            f"[SYSTEM] Log file exceeded maximum size limit ({limit_bytes} bytes) "
            f"and was {action_label} to protect RAM/storage."
        )
        self._handle_log_msg(process_id, warn_msg, status_re=None)

    async def _log_reader(
        self,
        process_id: int,
        proc: asyncio.subprocess.Process,
        log_path: Optional[str] = None,
        max_log_bytes: Optional[int] = None,
    ):
        import re
        import time
        # Regex for ffmpeg status line (supports bitrate=N/A for DeckLink/NDI outputs, and optional fps for audio-only outputs)
        status_re = re.compile(r"(?:fps=\s*([\d.]+).*?)?bitrate=\s*([\d.]+kbits/s|N/A).*speed=\s*([\d.]+x)")
        buffer = bytearray()
        limit_bytes = max_log_bytes if (max_log_bytes and max_log_bytes > 0) else self._get_max_log_file_bytes()
        check_step_bytes = min(262144, max(512, limit_bytes // 4))
        bytes_since_check = 0
        last_check_ts = time.monotonic()

        log_file = None
        if log_path:
            try:
                log_file = open(log_path, "ab", buffering=0)
            except Exception as e:
                self.logger.error(f"Failed to open log file {log_path} for writing: {e}")

        try:
            while True:
                if proc is None or proc.stdout is None:
                    break
                chunk = await proc.stdout.read(4096)
                if not chunk:
                    if buffer:
                        msg = buffer.decode('utf-8', errors='replace').strip()
                        if msg:
                            self._handle_log_msg(process_id, msg, status_re)
                    break

                if log_file:
                    try:
                        log_file.write(chunk)
                        bytes_since_check += len(chunk)
                        now_m = time.monotonic()
                        if bytes_since_check >= check_step_bytes or (now_m - last_check_ts) >= 5.0:
                            bytes_since_check = 0
                            last_check_ts = now_m
                            if log_path and os.path.exists(log_path) and os.path.getsize(log_path) > limit_bytes:
                                self._rotate_or_truncate_active_process_log(
                                    process_id, log_path, log_file, limit_bytes
                                )
                    except Exception as e:
                        self.logger.error(f"Error writing log chunk for process {process_id}: {e}")
                
                for b in chunk:
                    char = bytes([b])
                    if char in (b'\r', b'\n'):
                        if buffer:
                            msg = buffer.decode('utf-8', errors='replace').strip()
                            buffer.clear()
                            if msg:
                                self._handle_log_msg(process_id, msg, status_re)
                    else:
                        buffer.extend(char)
                        if len(buffer) > 65536:
                            msg = buffer.decode('utf-8', errors='replace').strip()
                            buffer.clear()
                            if msg:
                                self._handle_log_msg(process_id, msg, status_re)
        finally:
            if log_file:
                try:
                    log_file.close()
                except Exception:
                    pass

    def _get_or_init_signal_state(self, process_id: int) -> Dict[str, Any]:
        if process_id not in self.signal_watchdog_states:
            self.signal_watchdog_states[process_id] = {
                "state": "normal",
                "silence": False,
                "black": False,
                "freeze": False,
                "black_since": None,
                "recovering_since": None,
                "alarm_since": None,
                "tripped_sensors": [],
                "active_backup_id": None,
                "active_input_slot": "primary",
                "switch_reason": "normal",
                "last_switch_at": None,
                "manual_primary_ack": False,
            }
        return self.signal_watchdog_states[process_id]

    def get_signal_watchdog_state(self, process_id: int) -> Dict[str, Any]:
        st = self.signal_watchdog_states.get(process_id)
        if not st:
            return {
                "state": "normal",
                "silence": False,
                "black": False,
                "freeze": False,
                "black_since": None,
                "recovering_since": None,
                "alarm_since": None,
                "tripped_sensors": [],
                "active_backup_id": None,
                "active_input_slot": "primary",
                "switch_reason": "normal",
                "last_switch_at": None,
                "manual_primary_ack": False,
            }
        return dict(st)

    def get_signal_watchdog_state_json(self, process_id: int) -> Dict[str, Any]:
        """Return a JSON-safe snapshot of live signal watchdog state with ISO UTC timestamps."""
        st = self.get_signal_watchdog_state(process_id)
        for key in ("black_since", "recovering_since", "alarm_since", "last_switch_at"):
            val = st.get(key)
            if isinstance(val, datetime):
                st[key] = format_utc_iso(val)
        return st

    async def switch_service_input(
        self,
        process_id: int,
        target: str,
        reason: str = "manual_override",
        confirm_while_alarm: bool = False,
        db_session=None,
    ) -> Dict[str, Any]:
        """
        Atomically switch active FFmpeg input slot ('primary' | 'fallback') via ZMQ IPC.
        State is mutated ONLY after FFmpeg confirms ZMQ command success.
        """
        if target not in ("primary", "fallback"):
            raise ValueError(f"Invalid switch target '{target}'")

        is_running = (process_id in self.processes) or (process_id in self.reattached_pids)
        if not is_running:
            raise RuntimeError(f"Service #{process_id} is not running")

        def _load_service(sess):
            from database.models import Service
            svc_obj = sess.query(Service).get(process_id)
            if not svc_obj:
                raise ValueError(f"Service #{process_id} not found")
            if getattr(svc_obj, "service_type", None) not in (None, "", "ffmpeg_stream"):
                raise ValueError("Live input switching is only supported for ffmpeg_stream services")
            cfg = copy.deepcopy(getattr(svc_obj, "config", None) or {})
            if getattr(svc_obj, "input_config", None) and "input_config" not in cfg:
                cfg["input_config"] = svc_obj.input_config
            if getattr(svc_obj, "output_config", None) and "output_config" not in cfg:
                cfg["output_config"] = svc_obj.output_config
            return svc_obj, cfg

        if db_session is not None:
            svc_obj, cfg = _load_service(db_session)
        else:
            with self.db_session_factory() as temp_sess:
                svc_obj, cfg = _load_service(temp_sess)

        try:
            from core.zmq_fallback import compute_effective_av_flags, is_zmq_fallback_enabled
            from core.zmq_controller import ZmqFilterController
        except ImportError:
            from backend.core.zmq_fallback import compute_effective_av_flags, is_zmq_fallback_enabled
            from backend.core.zmq_controller import ZmqFilterController

        if not is_zmq_fallback_enabled(cfg):
            raise ValueError("Service does not have seamless ZMQ input fallback active")

        has_video, has_audio = compute_effective_av_flags(
            cfg.get("input_config") or {},
            cfg.get("output_config") or {},
        )
        st = self._get_or_init_signal_state(process_id)
        in_alarm = st.get("state") in ("alarm", "recovering") or bool(st.get("tripped_sensors"))

        if reason == "manual_override" and target == "primary" and in_alarm and not confirm_while_alarm:
            raise ConfirmSwitchRequiredError(st.get("tripped_sensors") or [])

        res = await asyncio.to_thread(
            ZmqFilterController.switch_input,
            process_id,
            target,
            has_video,
            has_audio,
        )

        st["active_input_slot"] = target
        st["last_switch_at"] = datetime.utcnow()
        if reason == "manual_override":
            if target == "fallback":
                st["switch_reason"] = "manual_override"
                st["manual_primary_ack"] = False
            else:
                st["switch_reason"] = "normal"
                st["manual_primary_ack"] = bool(in_alarm)
        elif reason == "watchdog_alarm":
            st["switch_reason"] = "watchdog_alarm"
            st["manual_primary_ack"] = False
        else:
            st["switch_reason"] = "normal"
            st["manual_primary_ack"] = False

        return {
            "status": "switched",
            "service_id": process_id,
            "active_input_slot": st["active_input_slot"],
            "switch_reason": st["switch_reason"],
            "latency_ms": res.get("latency_ms"),
            "signal_watchdog_state": self.get_signal_watchdog_state_json(process_id),
        }

    def get_watchdog_telemetry(self, process_id: int) -> Dict[str, Any]:
        """Return persistent-across-restarts watchdog counters, flapping flag, and last trip metadata."""
        return self.watchdog_telemetry.get_snapshot(process_id)

    def reset_watchdog_telemetry(self, process_id: int) -> Dict[str, Any]:
        """Clear accumulated watchdog session counters and flapping history for a service."""
        return self.watchdog_telemetry.reset(process_id)

    def _trigger_signal_self_restart(self, process_id: int, proc: Optional[asyncio.subprocess.Process]) -> None:
        self.logger.warning(f"Signal Watchdog triggering self-restart for service {process_id}")
        if hasattr(self, "restart_process"):
            asyncio.create_task(self.restart_process(process_id))
        elif proc is not None:
            try:
                proc.terminate()
            except Exception:
                pass

    async def _release_failover_lease_if_active(self, process_id: int):
        st = self.signal_watchdog_states.get(process_id)
        if not st:
            return
        active_backup_id = st.get("active_backup_id")
        if active_backup_id is not None:
            st["active_backup_id"] = None
            try:
                await self.release_lease(
                    int(active_backup_id),
                    consumer_type="failover",
                    consumer_id=process_id,
                    allow_auto_stop=True,
                    lease_holder=f"failover:{process_id}",
                )
            except Exception as e:
                self.logger.error(f"Failed to release failover lease for {process_id} -> {active_backup_id}: {e}")

    async def _evaluate_signal_watchdog(
        self, process_id: int, media_proc, proc, pid, start_time: datetime, session
    ):
        cfg = getattr(media_proc, "config", None) or {}
        sw = cfg.get("signal_watchdog") or {}
        if not isinstance(sw, dict):
            return

        input_cfg = getattr(media_proc, "input_config", None) or {}
        codec_cfg = getattr(media_proc, "codec_config", None) or {}
        has_video = input_cfg.get("has_video", True) and codec_cfg.get("vcodec") != "copy"
        has_audio = input_cfg.get("has_audio", True) and codec_cfg.get("acodec") != "copy"

        silence_active = bool(sw.get("silence_enabled")) and has_audio
        black_active = bool(sw.get("black_enabled")) and has_video
        freeze_active = bool(sw.get("freeze_enabled")) and has_video

        if not (silence_active or black_active or freeze_active):
            return

        now = datetime.utcnow()
        if start_time and (now - start_time).total_seconds() < 15:
            return

        st = self._get_or_init_signal_state(process_id)
        if st.get("black_since") is not None:
            black_dur = float(sw.get("black_duration", 5) or 5)
            st["black"] = (now - st["black_since"]).total_seconds() >= black_dur
        else:
            st["black"] = False

        tripped = []
        if silence_active and st.get("silence"):
            tripped.append("silence")
        if black_active and st.get("black"):
            tripped.append("black")
        if freeze_active and st.get("freeze"):
            tripped.append("freeze")
        st["tripped_sensors"] = tripped

        enabled_count = int(silence_active) + int(black_active) + int(freeze_active)
        logic = (sw.get("condition_logic") or "or").lower()
        is_anomaly = (len(tripped) == enabled_count) if logic == "and" else (len(tripped) > 0)

        prev_state = st["state"]
        reaction_mode = sw.get("reaction_mode") or "alert_only"
        backup_id = sw.get("backup_service_id")
        backup_name = None
        if backup_id:
            try:
                from database.models import Service
                b_svc = session.query(Service).get(int(backup_id))
                if b_svc:
                    backup_name = b_svc.name
            except Exception:
                pass

        from core.notification_manager import NotificationManager
        from database.models import ServiceLog

        if is_anomaly:
            st["recovering_since"] = None
            if prev_state != "alarm":
                st["state"] = "alarm"
                st["alarm_since"] = now
                try:
                    session.add(ServiceLog(
                        service_id=process_id,
                        level="ERROR",
                        message=f"Signal Watchdog ALARM ({', '.join(tripped)}). Reaction: {reaction_mode}",
                    ))
                    session.commit()
                except Exception:
                    pass

                try:
                    from core.ha_manager import ha_manager
                except ImportError:
                    from backend.core.ha_manager import ha_manager
                if ha_manager.should_send_signal_email(media_proc):
                    NotificationManager().notify_signal_alarm(
                        process_id, media_proc.name, tripped, reaction_mode, backup_name
                    )
                self._log_watchdog_audit(
                    "SIGNAL_ALARM",
                    process_id,
                    media_proc.name,
                    f"Sensors tripped: {', '.join(tripped)}; reaction: {reaction_mode}",
                )

                if reaction_mode == "restart_self":
                    allowed, wait_sec = self.watchdog_telemetry.can_trigger_signal_restart(process_id)
                    if allowed:
                        self.watchdog_telemetry.record_signal_trip(
                            process_id, tripped, reaction_mode, restarted=True
                        )
                        self._trigger_signal_self_restart(process_id, proc)
                    else:
                        self.watchdog_telemetry.record_signal_trip(
                            process_id, tripped, "restart_cooldown", restarted=False
                        )
                        self.logger.warning(
                            f"Signal Watchdog self-restart for service {process_id} suppressed for {wait_sec}s (progressive backoff)."
                        )
                else:
                    self.watchdog_telemetry.record_signal_trip(
                        process_id, tripped, reaction_mode, restarted=False
                    )
                    if reaction_mode == "activate_backup" and backup_id and int(backup_id) != int(process_id):
                        is_on_failover_lease = False
                        with self.dependency_manager.state_lock:
                            leases = self.dependency_manager.active_leases.get(process_id, set())
                            is_pinned = process_id in self.dependency_manager.pinned_services
                            if any(str(l).startswith("failover:") for l in leases) and not is_pinned:
                                is_on_failover_lease = True
                        if is_on_failover_lease:
                            self.logger.warning(
                                f"Signal Watchdog 1-hop anti-cascade: suppressing backup {backup_id} for {process_id}"
                            )
                        else:
                            await self.acquire_lease(
                                int(backup_id),
                                consumer_type="failover",
                                consumer_id=process_id,
                                allow_auto_start=True,
                                lease_holder=f"failover:{process_id}",
                            )
                            st["active_backup_id"] = int(backup_id)
                    elif (
                        reaction_mode == "switch_to_fallback"
                        and not st.get("manual_primary_ack")
                        and st.get("active_input_slot", "primary") == "primary"
                        and st.get("switch_reason", "normal") == "normal"
                    ):
                        try:
                            from core.zmq_fallback import is_zmq_fallback_enabled
                        except ImportError:
                            from backend.core.zmq_fallback import is_zmq_fallback_enabled
                        if is_zmq_fallback_enabled(cfg):
                            try:
                                await self.switch_service_input(
                                    process_id,
                                    "fallback",
                                    reason="watchdog_alarm",
                                    db_session=session,
                                )
                                try:
                                    session.add(ServiceLog(
                                        service_id=process_id,
                                        level="INFO",
                                        message=f"Signal Watchdog switched service {media_proc.name} to FALLBACK via ZMQ",
                                    ))
                                    session.commit()
                                except Exception:
                                    pass
                                self._log_watchdog_audit(
                                    "FALLBACK_SWITCH",
                                    process_id,
                                    media_proc.name,
                                    f"Signal Watchdog switched input to FALLBACK via ZMQ ({', '.join(tripped)})",
                                )
                            except Exception as sw_err:
                                self.logger.error(f"ZMQ auto-failover failed for service {process_id}: {sw_err}")
                                try:
                                    session.add(ServiceLog(
                                        service_id=process_id,
                                        level="ERROR",
                                        message=f"ZMQ auto-failover failed for service {media_proc.name}: {sw_err}",
                                    ))
                                    session.commit()
                                except Exception:
                                    pass
            elif reaction_mode == "restart_self":
                allowed, _ = self.watchdog_telemetry.can_trigger_signal_restart(process_id)
                if allowed:
                    self.watchdog_telemetry.record_signal_restart_only(
                        process_id, tripped, reaction_mode
                    )
                    self._trigger_signal_self_restart(process_id, proc)
        else:
            if prev_state == "alarm":
                st["state"] = "recovering"
                st["recovering_since"] = now
            elif prev_state == "recovering":
                rec_delay = float(sw.get("recovery_delay", 15) or 0)
                rec_since = st.get("recovering_since") or now
                if (now - rec_since).total_seconds() >= rec_delay:
                    st["state"] = "normal"
                    st["recovering_since"] = None
                    st["alarm_since"] = None
                    st["manual_primary_ack"] = False
                    self.watchdog_telemetry.mark_signal_healthy(process_id)
                    await self._release_failover_lease_if_active(process_id)
                    if reaction_mode == "switch_to_fallback" and st.get("active_input_slot") == "fallback":
                        if st.get("switch_reason") == "watchdog_alarm":
                            try:
                                await self.switch_service_input(
                                    process_id,
                                    "primary",
                                    reason="normal",
                                    db_session=session,
                                )
                                try:
                                    session.add(ServiceLog(
                                        service_id=process_id,
                                        level="INFO",
                                        message=f"Signal Watchdog failback returned service {media_proc.name} to PRIMARY via ZMQ",
                                    ))
                                    session.commit()
                                except Exception:
                                    pass
                                self._log_watchdog_audit(
                                    "FALLBACK_RECOVERY",
                                    process_id,
                                    media_proc.name,
                                    "Signal Watchdog failback returned input to PRIMARY via ZMQ",
                                )
                            except Exception as fb_err:
                                self.logger.error(f"ZMQ auto-failback failed for service {process_id}: {fb_err}")
                        elif st.get("switch_reason") == "manual_override":
                            self.logger.info(
                                f"Signal Watchdog recovered for service {process_id}, keeping FALLBACK because manual_override is active."
                            )
                    try:
                        session.add(ServiceLog(
                            service_id=process_id,
                            level="INFO",
                            message=f"Signal Watchdog RECOVERED for service {media_proc.name}",
                        ))
                        session.commit()
                    except Exception:
                        pass
                    try:
                        from core.ha_manager import ha_manager
                    except ImportError:
                        from backend.core.ha_manager import ha_manager
                    if ha_manager.should_send_signal_email(media_proc):
                        NotificationManager().notify_signal_recovery(
                            process_id, media_proc.name, reaction_mode, backup_name
                        )
                    self._log_watchdog_audit(
                        "SIGNAL_RECOVERY",
                        process_id,
                        media_proc.name,
                        f"Signal Watchdog recovered (reaction: {reaction_mode})",
                    )
            elif prev_state == "normal":
                st["manual_primary_ack"] = False
                if start_time and (now - start_time).total_seconds() >= SIGNAL_HEALTHY_RESET_SECONDS:
                    self.watchdog_telemetry.mark_signal_healthy(process_id)

    def _handle_log_msg(self, process_id: int, msg: str, status_re):
        lower_msg = msg.lower()
        if any(kw in lower_msg for kw in ["error", "failed", "invalid", "could not", "cannot"]):
            level = "ERROR"
        else:
            level = "INFO"
        
        # Append to in-memory deque
        self._append_log_entry(process_id, level, msg)
        
        # Update real-time stats if it's a status line
        if status_re:
            match = status_re.search(msg)
            if match:
                fps, bitrate, speed = match.groups()
                with self.db_session_factory() as session:
                    from database.models import Service
                    media_proc = session.query(Service).get(process_id)
                    if media_proc:
                        media_proc.fps = fps if fps is not None else "N/A"
                        media_proc.bitrate = bitrate
                        media_proc.speed = speed
                        session.commit()

        # In-band signal watchdog stderr parsing
        if "silence_start:" in msg:
            self._get_or_init_signal_state(process_id)["silence"] = True
        elif "silence_end:" in msg:
            self._get_or_init_signal_state(process_id)["silence"] = False
        elif "lavfi.freezedetect.freeze_start:" in msg:
            self._get_or_init_signal_state(process_id)["freeze"] = True
        elif "lavfi.freezedetect.freeze_end:" in msg:
            self._get_or_init_signal_state(process_id)["freeze"] = False
        elif "lavfi.black_start=" in msg:
            st = self._get_or_init_signal_state(process_id)
            if st["black_since"] is None:
                st["black_since"] = datetime.utcnow()
        elif "lavfi.black_end=" in msg:
            st = self._get_or_init_signal_state(process_id)
            st["black_since"] = None
            st["black"] = False

        self.logger.debug(f"[{process_id}] {msg}")

    def _handle_sidecar_log_msg(self, process_id: int, sidecar_name: str, msg: str):
        key = f"{process_id}:{sidecar_name}"
        lower_msg = msg.lower()
        if any(kw in lower_msg for kw in ["error", "failed", "invalid", "could not", "cannot"]):
            level = "ERROR"
        elif any(kw in lower_msg for kw in ["warn", "warning"]):
            level = "WARN"
        else:
            level = "INFO"

        self._append_sidecar_log_entry(key, level, msg)
        self.logger.debug(f"[{process_id}:{sidecar_name}] {msg}")

    def _get_max_log_file_bytes(self) -> int:
        """Read max log file size in bytes from ffmpeg-gui.conf (default 10 MB = 10485760)."""
        config_path = os.environ.get("CONFIG_FILE_PATH", "/etc/ffmpeg-gui/ffmpeg-gui.conf")
        if not os.path.exists(config_path):
            config_path = "ffmpeg-gui.conf"
        if os.path.exists(config_path):
            try:
                import configparser
                cfg = configparser.ConfigParser()
                cfg.read(config_path)
                val = cfg.getint("logging", "rotation_max_bytes", fallback=10485760)
                return max(1048576, val)  # Minimum 1 MB safety floor
            except Exception:
                pass
        return 10485760

    async def _file_log_tailer(
        self,
        process_id: int,
        log_path: str,
        proc: Optional[asyncio.subprocess.Process] = None,
        pid: Optional[int] = None,
        max_log_bytes: Optional[int] = None,
        sidecar_name: Optional[str] = None,
        start_offset: int = 0
    ):
        """Tails the physical log file on disk for daemon services and enforces a real-time size circuit breaker."""
        import time
        effective_pid = pid or (proc.pid if proc else None)
        limit_bytes = max_log_bytes if (max_log_bytes and max_log_bytes > 0) else self._get_max_log_file_bytes()
        check_counter = 0
        lines_since_check = 0
        last_size_check = time.monotonic()
        try:
            await asyncio.sleep(0.1)
            if not os.path.exists(log_path):
                return
            with open(log_path, "r", encoding="utf-8", errors="replace") as f:
                if start_offset > 0:
                    f.seek(min(start_offset, os.path.getsize(log_path)))
                while True:
                    line = f.readline()
                    if line:
                        msg = line.strip()
                        if msg:
                            if "missing timeout" in msg.lower():
                                continue
                            if sidecar_name:
                                self._handle_sidecar_log_msg(process_id, sidecar_name, msg)
                            else:
                                self._handle_log_msg(process_id, msg, status_re=None)
                        lines_since_check += 1
                        now_m = time.monotonic()
                        if lines_since_check >= 20 or (now_m - last_size_check) >= 2.0:
                            lines_since_check = 0
                            last_size_check = now_m
                            try:
                                if os.path.exists(log_path) and os.path.getsize(log_path) > limit_bytes:
                                    os.truncate(log_path, 0)
                                    f.seek(0, os.SEEK_SET)
                                    warn_msg = (
                                        f"[SYSTEM] Log file exceeded maximum size limit ({limit_bytes} bytes) "
                                        "and was truncated in-place to protect RAM/storage."
                                    )
                                    self._handle_log_msg(process_id, warn_msg, status_re=None)
                            except Exception as trunc_err:
                                self.logger.debug(f"Could not truncate flooded log {log_path}: {trunc_err}")
                        continue

                    # Only check if process has exited once EOF on the current log stream is reached
                    is_done = False
                    if proc is not None:
                        if proc.returncode is not None:
                            is_done = True
                    elif effective_pid is not None:
                        if not psutil.pid_exists(effective_pid):
                            is_done = True
                    else:
                        is_done = True

                    if not sidecar_name and (process_id not in self.processes and process_id not in self.reattached_pids):
                        is_done = True
                    elif sidecar_name and (process_id not in self.processes and process_id not in self.reattached_pids):
                        is_done = True

                    if is_done:
                        # Drain any trailing lines written right before exit
                        while True:
                            trailing = f.readline()
                            if not trailing:
                                break
                            t_msg = trailing.strip()
                            if t_msg:
                                if "missing timeout" in t_msg.lower():
                                    continue
                                if sidecar_name:
                                    self._handle_sidecar_log_msg(process_id, sidecar_name, t_msg)
                                else:
                                    self._handle_log_msg(process_id, t_msg, status_re=None)
                        break

                    check_counter += 1
                    if check_counter >= 20:
                        check_counter = 0
                        try:
                            if os.path.exists(log_path) and os.path.getsize(log_path) > limit_bytes:
                                os.truncate(log_path, 0)
                                f.seek(0, os.SEEK_SET)
                                warn_msg = (
                                    f"[SYSTEM] Log file exceeded maximum size limit ({limit_bytes} bytes) "
                                    "and was truncated in-place to protect RAM/storage."
                                )
                                self._handle_log_msg(process_id, warn_msg, status_re=None)
                                continue
                        except Exception as trunc_err:
                            self.logger.debug(f"Could not truncate flooded log {log_path}: {trunc_err}")

                    await asyncio.sleep(0.5)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            self.logger.debug(f"File log tailer stopped for process {process_id}: {e}")

    async def _probe_url(self, url: str, ffprobe_bin: str) -> bool:
        cmd = [ffprobe_bin, "-t", "2", "-v", "quiet", url]
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
            await asyncio.wait_for(proc.wait(), timeout=4.0)
            return proc.returncode == 0
        except Exception:
            return False

    def get_watchdog_max_backoff(self) -> int:
        config_path = os.environ.get("CONFIG_FILE_PATH", "ffmpeg-gui.conf")
        if os.path.exists(config_path):
            try:
                import configparser
                cfg = configparser.ConfigParser()
                cfg.read(config_path)
                if "watchdog" in cfg:
                    return cfg.getint("watchdog", "watchdog_max_backoff", fallback=30)
            except Exception:
                pass
        return 30

    def get_network_wait_timeout(self) -> int:
        config_path = os.environ.get("CONFIG_FILE_PATH", "ffmpeg-gui.conf")
        if os.path.exists(config_path):
            try:
                import configparser
                cfg = configparser.ConfigParser()
                cfg.read(config_path)
                if "watchdog" in cfg:
                    return cfg.getint("watchdog", "network_wait_timeout", fallback=60)
            except Exception:
                pass
        return 60

    def get_watchdog_hard_memory_limit(self) -> int:
        config_path = os.environ.get("CONFIG_FILE_PATH", "ffmpeg-gui.conf")
        if os.path.exists(config_path):
            try:
                import configparser
                cfg = configparser.ConfigParser()
                cfg.read(config_path)
                if "watchdog" in cfg:
                    return cfg.getint("watchdog", "watchdog_hard_memory_limit_mb", fallback=4096)
                if "software_engines" in cfg:
                    return cfg.getint("software_engines", "ffmpeg_hard_memory_limit_mb", fallback=4096)
            except Exception:
                pass
        return 4096

    async def _async_check_network_readiness(self, input_config: dict, timeout: float = 60.0) -> bool:
        """
        Asynchronously check if a network-dependent input (RTMP, SRT, RTSP, HTTP, UDP) has network connectivity
        and DNS resolution ready. Returns True if ready or non-network input.
        """
        if not input_config:
            return True

        url = str(input_config.get("url") or input_config.get("path") or "")
        if not url:
            return True

        url_lower = url.lower()
        is_network = any(url_lower.startswith(p) for p in ["rtmp://", "rtmps://", "srt://", "rtsp://", "http://", "https://", "udp://"])
        if not is_network:
            return True

        import re
        match = re.search(r'://([^/:\?]+)', url)
        if not match:
            return True

        host = match.group(1)
        if host in ["0.0.0.0", "127.0.0.1", "localhost"]:
            return True

        loop = asyncio.get_event_loop()
        start_time = loop.time()
        check_interval = 5.0

        while loop.time() - start_time < timeout:
            try:
                await loop.getaddrinfo(host, None)
                return True
            except Exception:
                await asyncio.sleep(check_interval)

        return False

    async def _delayed_restart(self, process_id: int, delay: float = 5.0):
        try:
            await asyncio.sleep(delay)
            if process_id in self.processes:
                return

            with self.db_session_factory() as session:
                from database.models import Service, ServiceLog
                media_proc = session.query(Service).get(process_id)
                if not media_proc or media_proc.status == 'stopped':
                    self.logger.info(f"Watchdog: Service {process_id} status is stopped or deleted. Aborting restart.")
                    return

                # Pre-flight network readiness check
                net_timeout = self.get_network_wait_timeout()
                cfg = media_proc.config or {}
                is_net_ready = await self._async_check_network_readiness(cfg.get('input_config', {}), timeout=net_timeout)
                if not is_net_ready:
                    self.logger.warning(f"Watchdog: Network/DNS not ready for service {process_id} after {net_timeout}s timeout. Aborting restart attempt.")
                    return

                self.logger.info(f"Watchdog triggering restart for service {process_id}")
                log = ServiceLog(
                    service_id=process_id,
                    level='INFO',
                    message="Watchdog: Triggering automatic restart."
                )
                session.add(log)
                session.commit()

            await self.start_process(process_id, is_restart=True)
        except asyncio.CancelledError:
            self.logger.info(f"Watchdog: Cancelled pending restart for process {process_id}")
            raise
        finally:
            if self.pending_restarts.get(process_id) == asyncio.current_task():
                self.pending_restarts.pop(process_id, None)

    async def _safe_terminate_process(self, proc: Optional[asyncio.subprocess.Process] = None, pid: Optional[int] = None, timeout: float = 1.5):
        """
        Gracefully terminates a process using SIGTERM so audio drivers (e.g. snd-asihpi/ALSA)
        can execute snd_pcm_close() and release DSP hardware cleanly, falling back to SIGKILL
        only if the process does not terminate within timeout.
        """
        import signal
        if proc is not None:
            try:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=timeout)
                    return
                except asyncio.TimeoutError:
                    self.logger.warning(f"Process {pid} did not exit after {timeout}s on SIGTERM; escalating to SIGKILL")
                    proc.kill()
            except ProcessLookupError:
                pass
            except Exception as e:
                self.logger.error(f"Error terminating process via proc: {e}")
                try:
                    proc.kill()
                except Exception:
                    pass
        elif pid is not None:
            try:
                os.kill(pid, signal.SIGTERM)
                # Wait briefly for process to exit
                for _ in range(int(timeout * 10)):
                    await asyncio.sleep(0.1)
                    try:
                        os.kill(pid, 0)
                    except OSError:
                        return
                self.logger.warning(f"PID {pid} did not exit after {timeout}s on SIGTERM; escalating to SIGKILL")
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except Exception as e:
                self.logger.error(f"Error terminating PID {pid}: {e}")
                try:
                    os.kill(pid, signal.SIGKILL)
                except Exception:
                    pass

    async def _watchdog(self, process_id: int, proc: Optional[asyncio.subprocess.Process] = None, pid: Optional[int] = None):
        pid = pid or (proc.pid if proc else None)
        if not pid:
            self.logger.error(f"Watchdog: No PID found for process {process_id}")
            return

        # Access progress log file (Xs suffix = service)
        shm_path = f"/dev/shm/ffmpeg_progress_{process_id}s.log"
        tmp_path = f"/tmp/ffmpeg_progress_{process_id}s.log"
        if os.path.exists("/dev/shm") and os.access("/dev/shm", os.W_OK):
            progress_log_path = shm_path
        else:
            progress_log_path = tmp_path

        was_unexpected = False
        is_cancelled = False
        self.watchdog_stalled_since[process_id] = None
        self.watchdog_low_speed_since[process_id] = None
        self.watchdog_high_memory_since[process_id] = None

        try:
            p = psutil.Process(pid)
            p.cpu_percent(interval=None)
        except Exception:
            p = None

        prev_frame = None
        prev_out_time_us = None
        has_had_activity = False
        start_time = datetime.utcnow()
        recovery_notified = False

        try:
            while True:
                # Check if running
                if proc is not None:
                    running = (proc.returncode is None)
                else:
                    running = psutil.pid_exists(pid)

                if not running:
                    break

                # For services with auxiliary processes (e.g. x11vnc for desktop services), check their health
                aux_pids = list(self.auxiliary_pids.get(process_id, []))
                for aux in self.auxiliary_processes.get(process_id, []):
                    if aux and aux.pid and aux.pid not in aux_pids:
                        aux_pids.append(aux.pid)

                aux_dead = False
                for aux_pid in aux_pids:
                    if not psutil.pid_exists(aux_pid):
                        aux_dead = True
                        break

                if aux_dead:
                    # Detect svc_type for appropriate recovery
                    with self.db_session_factory() as session:
                        from database.models import Service
                        _proc = session.get(Service, process_id) if hasattr(session, "get") else session.query(Service).get(process_id)
                        _svc_type = getattr(_proc, "service_type", "ffmpeg_stream") or "ffmpeg_stream" if _proc else "ffmpeg_stream"

                    if _svc_type == "desktop":
                        self.logger.warning(f"Auxiliary process for desktop service {process_id} terminated. Attempting self-healing respawn...")
                        self.auxiliary_pids[process_id] = [ap for ap in self.auxiliary_pids.get(process_id, []) if psutil.pid_exists(ap)]
                        self.auxiliary_processes[process_id] = [ap for ap in self.auxiliary_processes.get(process_id, []) if ap.returncode is None and psutil.pid_exists(ap.pid)]
                        await self._ensure_desktop_vnc(process_id)
                    elif _svc_type == "pipewire_hub":
                        self.logger.warning(f"[PipeWire Hub #{process_id}] Auxiliary sidecar process terminated unexpectedly. Attempting self-healing respawn...")
                        # Prune dead auxiliary references so watchdog continues monitoring the healthy main PipeWire process
                        self.auxiliary_pids[process_id] = [ap for ap in self.auxiliary_pids.get(process_id, []) if psutil.pid_exists(ap)]
                        self.auxiliary_processes[process_id] = [ap for ap in self.auxiliary_processes.get(process_id, []) if ap.returncode is None and psutil.pid_exists(ap.pid)]
                        await self._ensure_pipewire_sidecars(process_id)
                    else:
                        self.logger.warning(f"Auxiliary process for service {process_id} terminated unexpectedly.")
                        break

                # Get system metrics
                cpu = 0
                mem = 0
                if p:
                    try:
                        cpu_raw = p.cpu_percent(interval=None)
                        num_cores = psutil.cpu_count() or 1
                        cpu = cpu_raw / num_cores
                        mem = p.memory_info().rss / (1024 * 1024)  # MB
                    except Exception as e:
                        self.logger.warning(f"Watchdog failed to get psutil metrics for PID {pid}: {e}")

                # Read progress log file (O(1) tail read to prevent memory/CPU saturation on long-running services)
                from utils.process_utils import read_tail_progress, truncate_progress_log_if_large
                tail_stats = read_tail_progress(progress_log_path)
                frame = tail_stats.get("frame")
                fps = tail_stats.get("fps")
                bitrate = tail_stats.get("bitrate")
                speed = tail_stats.get("speed")
                out_time_us = tail_stats.get("out_time_us")
                truncate_progress_log_if_large(progress_log_path)

                # Update database
                try:
                    with self.db_session_factory() as session:
                        from database.models import Service
                        media_proc = session.query(Service).get(process_id)
                        if media_proc:
                            is_icecast = (getattr(media_proc, 'service_type', '') == 'icecast_server')
                            if is_icecast:
                                ice_cfg = media_proc.config.get('icecast_config', {}) if media_proc.config else {}
                                try:
                                    from core.icecast_helpers import get_icecast_telemetry_target
                                except ImportError:
                                    from backend.core.icecast_helpers import get_icecast_telemetry_target
                                h_host, h_port, use_ssl = get_icecast_telemetry_target(ice_cfg)
                                admin_user = ice_cfg.get('admin_user', 'admin')
                                admin_password = ice_cfg.get('admin_password', 'hackme')
                                v_tag = getattr(media_proc, 'software_version', None) or (media_proc.config.get('software_version') if media_proc.config else None)
                                build_id = getattr(media_proc, 'software_build_id', None) or getattr(media_proc, 'ffmpeg_build_id', None)
                                if not v_tag and build_id and session:
                                    try:
                                        from database.models import SoftwareBuild
                                        sb = session.query(SoftwareBuild).get(build_id)
                                        if sb and sb.version_tag:
                                            v_tag = sb.version_tag
                                    except Exception:
                                        pass
                                from core.builders.ffmpeg_builder import FFmpegCommandBuilder
                                is_legacy = FFmpegCommandBuilder._is_legacy_icecast(v_tag or media_proc.name or "")
                                has_status_json = not is_legacy
                                try:
                                    from core.icecast_telemetry import fetch_icecast_telemetry
                                    data = fetch_icecast_telemetry(h_port, admin_user, admin_password, has_status_json=has_status_json, is_legacy=is_legacy, use_ssl=use_ssl, host=h_host)
                                    if data:
                                        icestats = data.get("icestats", {})
                                        sources = icestats.get("source", [])
                                        if isinstance(sources, dict):
                                            sources = [sources]
                                        elif not isinstance(sources, list):
                                            sources = []

                                        raw_listeners = icestats.get("listeners")
                                        if raw_listeners is not None:
                                            try:
                                                g_listeners = int(raw_listeners)
                                            except (ValueError, TypeError):
                                                g_listeners = 0
                                        else:
                                            g_listeners = sum(int(s.get("listeners", 0) or 0) for s in sources if isinstance(s, dict))

                                        prev_stats = (media_proc.config or {}).get("icecast_stats", {})
                                        prev_peak = int(prev_stats.get("listener_peak", 0) or 0)

                                        active_mounts = len(sources)
                                        sources_list = []
                                        source_peaks = []
                                        for s in sources:
                                            if not isinstance(s, dict):
                                                continue
                                            raw_p = s.get("listener_peak", s.get("peak", 0))
                                            try:
                                                peak = int(raw_p or 0)
                                            except (ValueError, TypeError):
                                                peak = 0
                                            source_peaks.append(peak)

                                            mount_path = s.get("mount")
                                            if not mount_path:
                                                listen_url = s.get("listenurl", "")
                                                mount_path = listen_url.split(f":{h_port}")[-1] if f":{h_port}" in listen_url else listen_url

                                            try:
                                                curr_listeners = int(s.get("listeners", 0) or 0)
                                            except (ValueError, TypeError):
                                                curr_listeners = 0

                                            sources_list.append({
                                                "mount": mount_path,
                                                "listeners": curr_listeners,
                                                "peak": peak,
                                                "bitrate": s.get("bitrate", 0),
                                                "title": s.get("title") or s.get("stream_name", "")
                                            })

                                        max_peak = max([prev_peak] + source_peaks)
                                        new_cfg = dict(media_proc.config)
                                        new_cfg["icecast_stats"] = {
                                            "listeners": g_listeners,
                                            "listener_peak": max_peak,
                                            "active_mounts": active_mounts,
                                            "sources": sources_list
                                        }
                                        media_proc.config = new_cfg
                                except Exception:
                                    pass

                            is_mediamtx = (getattr(media_proc, 'service_type', '') == 'mediamtx_hub')
                            if is_mediamtx:
                                try:
                                    cfg = media_proc.config or {}
                                    mtx_cfg = cfg.get("mediamtx_config") or {}
                                    api_port = mtx_cfg.get("api_port", 9997)
                                    api_enabled = mtx_cfg.get("api_enabled", True)
                                    if api_enabled:
                                        import requests
                                        resp = requests.get(f"http://127.0.0.1:{api_port}/v3/paths/list", timeout=1.5)
                                        if resp.status_code == 200:
                                            self.mediamtx_stats_cache[process_id] = resp.json()
                                except Exception:
                                    pass

                            svc_type = getattr(media_proc, 'service_type', 'ffmpeg_stream')
                            if svc_type != 'ffmpeg_stream':
                                media_proc.fps = None
                                media_proc.bitrate = None
                                media_proc.speed = None
                            else:
                                media_proc.fps = fps if fps is not None else "0"
                                media_proc.bitrate = bitrate if bitrate is not None else "0 kb/s"
                                media_proc.speed = speed if speed is not None else "0x"
                            media_proc.cpu_usage = round(cpu, 1) if cpu < 10 else int(cpu)
                            media_proc.ram_usage = int(mem)
                            session.commit()

                            if not recovery_notified:
                                elapsed = (datetime.utcnow() - start_time).total_seconds()
                                if elapsed > 60:
                                    recovery_notified = True
                                    try:
                                        from core.notification_manager import NotificationManager
                                        nm_rec = NotificationManager()
                                        had_prior_failure = (
                                            self.restart_counts.get(process_id, 0) > 0
                                            or str(process_id) in nm_rec._failed_services
                                        )
                                    except Exception:
                                        had_prior_failure = self.restart_counts.get(process_id, 0) > 0
                                    self.notify_service_recovery(process_id, media_proc.name)
                                    if had_prior_failure:
                                        self._log_watchdog_audit(
                                            "WATCHDOG_RECOVERY",
                                            process_id,
                                            media_proc.name,
                                            f"Service stabilized for {int(elapsed)}s after prior failure/restart",
                                        )

                            # Check for initial activity (e.g. frame > 0 or out_time_us > 0 at least once)
                            if (frame is not None and frame > 0) or (out_time_us is not None and out_time_us > 0):
                                has_had_activity = True

                            is_ffmpeg_service = (getattr(media_proc, 'service_type', 'ffmpeg_stream') == 'ffmpeg_stream')

                            # FFmpeg-specific Deep Transcode Watchdog Checks
                            if is_ffmpeg_service:
                                # Check speed degradation
                                speed_val = None
                                if speed and speed != "N/A":
                                    try:
                                        speed_val = float(speed.replace("x", "").strip())
                                    except ValueError:
                                        pass

                                cfg = media_proc.config or {}
                                watchdog_enabled = cfg.get('watchdog_enabled', False)
                                watchdog_min_speed = cfg.get('watchdog_min_speed')
                                if watchdog_enabled and watchdog_min_speed is not None:
                                    elapsed = (datetime.utcnow() - start_time).total_seconds()
                                    if elapsed > 30:
                                        if speed_val is not None and speed_val < watchdog_min_speed:
                                            if self.watchdog_low_speed_since.get(process_id) is None:
                                                self.watchdog_low_speed_since[process_id] = datetime.utcnow()
                                            else:
                                                watchdog_min_speed_duration = cfg.get('watchdog_min_speed_duration', 30)
                                                duration = watchdog_min_speed_duration if watchdog_min_speed_duration is not None else 30
                                                low_speed_duration = (datetime.utcnow() - self.watchdog_low_speed_since[process_id]).total_seconds()
                                                if low_speed_duration > duration:
                                                    log_msg = f"Watchdog: Stream speed ({speed_val}x) fell below minimum threshold ({watchdog_min_speed}x) for more than {duration}s. Force killing..."
                                                    self.logger.error(log_msg)
                                                    
                                                    from database.models import ProcessLog
                                                    log = ProcessLog(
                                                        process_id=process_id,
                                                        level='ERROR',
                                                        message=log_msg
                                                    )
                                                    session.add(log)
                                                    session.commit()

                                                    await self._safe_terminate_process(proc=proc, pid=pid)
                                        else:
                                            self.watchdog_low_speed_since[process_id] = None

                                # Check memory threshold (Soft limit per service + Global hard cap)
                                hard_cap = self.get_watchdog_hard_memory_limit()
                                soft_limit = cfg.get('watchdog_max_memory_mb')
                                if soft_limit is not None:
                                    try:
                                        soft_limit = int(soft_limit)
                                    except (ValueError, TypeError):
                                        soft_limit = None

                                if soft_limit is not None and soft_limit > 0:
                                    effective_mem_limit = min(soft_limit, hard_cap)
                                    limit_desc = f"soft threshold ({effective_mem_limit} MB)"
                                else:
                                    effective_mem_limit = hard_cap
                                    limit_desc = f"global hard ceiling ({effective_mem_limit} MB)"

                                mem_duration = cfg.get('watchdog_max_memory_duration', 30)
                                try:
                                    mem_duration = int(mem_duration)
                                except (ValueError, TypeError):
                                    mem_duration = 30

                                if watchdog_enabled and effective_mem_limit and mem > effective_mem_limit:
                                    if self.watchdog_high_memory_since.get(process_id) is None:
                                        self.watchdog_high_memory_since[process_id] = datetime.utcnow()
                                    else:
                                        high_mem_duration = (datetime.utcnow() - self.watchdog_high_memory_since[process_id]).total_seconds()
                                        if high_mem_duration > mem_duration:
                                            log_msg = f"Watchdog: Process RAM ({int(mem)} MB) exceeded {limit_desc} for more than {mem_duration}s. Force killing to protect host..."
                                            self.logger.error(log_msg)

                                            from database.models import ProcessLog
                                            log = ProcessLog(
                                                process_id=process_id,
                                                level='ERROR',
                                                message=log_msg
                                            )
                                            session.add(log)
                                            session.commit()

                                            await self._safe_terminate_process(proc=proc, pid=pid)
                                            self.watchdog_high_memory_since[process_id] = None
                                else:
                                    self.watchdog_high_memory_since[process_id] = None

                                # Check startup stall (process running for > network_wait_timeout with zero activity/frames)
                                elapsed_since_start = (datetime.utcnow() - start_time).total_seconds()
                                net_timeout_cfg = self.get_network_wait_timeout()
                                
                                # Do not force kill listeners awaiting connections on startup (Rule XIII)
                                cfg_str = str(media_proc.config or {}).lower()
                                is_listener = ("mode=listener" in cfg_str) or \
                                              (isinstance(media_proc.input_config, dict) and media_proc.input_config.get('mode') == 'listener') or \
                                              (isinstance(media_proc.output_config, dict) and media_proc.output_config.get('mode') == 'listener')
                                              
                                if media_proc.type == 'service' and media_proc.watchdog_enabled and not has_had_activity and not is_listener:
                                    if elapsed_since_start > net_timeout_cfg:
                                        log_msg = f"Watchdog: Service failed to produce any frames/progress after {int(elapsed_since_start)}s (hung at startup/network connection). Force killing..."
                                        self.logger.error(log_msg)
                                        from database.models import ProcessLog
                                        log = ProcessLog(
                                            process_id=process_id,
                                            level='ERROR',
                                            message=log_msg
                                        )
                                        session.add(log)
                                        session.commit()

                                        await self._safe_terminate_process(proc=proc, pid=pid)

                                # Compare with previous iteration when activity is present
                                if has_had_activity:
                                    if prev_out_time_us is None:
                                        prev_frame = frame
                                        prev_out_time_us = out_time_us
                                        self.watchdog_stalled_since[process_id] = None
                                    else:
                                        if frame == prev_frame and out_time_us == prev_out_time_us:
                                            if self.watchdog_stalled_since.get(process_id) is None:
                                                self.watchdog_stalled_since[process_id] = datetime.utcnow()
                                            elif (datetime.utcnow() - self.watchdog_stalled_since[process_id]).total_seconds() > 15:
                                                if media_proc.type == 'service' and media_proc.watchdog_enabled:
                                                    log_msg = "Watchdog: Stream pipeline has frozen (frame/time count stalled for 15s). Force killing..."
                                                    self.logger.error(log_msg)
                                                    
                                                    from database.models import ProcessLog
                                                    log = ProcessLog(
                                                        process_id=process_id,
                                                        level='ERROR',
                                                        message=log_msg
                                                    )
                                                    session.add(log)
                                                    session.commit()

                                                    # Gracefully terminate the process allowing audio driver cleanup
                                                    await self._safe_terminate_process(proc=proc, pid=pid)

                                                    self.watchdog_stalled_since[process_id] = None
                                        else:
                                            # They have changed
                                            self.watchdog_stalled_since[process_id] = None
                                            prev_frame = frame
                                            prev_out_time_us = out_time_us

                                await self._evaluate_signal_watchdog(
                                    process_id, media_proc, proc, pid, start_time, session
                                )
                except Exception as db_err:
                    self.logger.error(f"Watchdog database error for process {process_id}: {db_err}")

                await asyncio.sleep(2)
        except asyncio.CancelledError:
            is_cancelled = True
            self.logger.info(f"Watchdog for process {process_id} (PID {pid}) cancelled.")
        except psutil.NoSuchProcess:
            self.logger.warning(f"Watchdog: Process PID {pid} disappeared.")
        except Exception as loop_err:
            self.logger.error(f"Watchdog loop encountered error for process {process_id}: {loop_err}")
        finally:
            if self.watchdog_tasks.get(process_id) == asyncio.current_task():
                self.watchdog_tasks.pop(process_id, None)

            await self._release_failover_lease_if_active(process_id)
            self.signal_watchdog_states.pop(process_id, None)

            if is_cancelled:
                return

            if proc is not None:
                if getattr(proc, '_loop', None) is asyncio.get_running_loop():
                    try:
                        await proc.wait()
                        exit_code = proc.returncode
                    except Exception:
                        exit_code = 0
                else:
                    if pid and psutil.pid_exists(pid):
                        try:
                            p = psutil.Process(pid)
                            await asyncio.to_thread(p.wait, timeout=2.0)
                        except Exception:
                            pass
                    exit_code = getattr(proc, 'returncode', 0) or 0
            else:
                exit_code = 0

            # If process was stopped/restarted intentionally or replaced by a new process instance,
            # exit cleanly without overwriting DB state or triggering false watchdog recovery.
            is_intentional_stop = pid in self.stopped_pids or process_id in self.stopping_processes or self.processes.get(process_id) is not proc
            self.stopped_pids.discard(pid)

            if is_intentional_stop:
                self.logger.info(f"Watchdog for process {process_id} (PID {pid}) exiting cleanly without DB update (replaced or stopped).")
                return

            seg_watcher = self.segment_watchers.pop(process_id, None)
            if seg_watcher:
                try:
                    await seg_watcher.stop_and_finalize()
                except Exception as sw_err:
                    self.logger.warning(f"Watchdog failed finalizing segment watcher for service {process_id}: {sw_err}")

            was_unexpected = True

            try:
                with self.db_session_factory() as session:
                    from database.models import Service, ServiceLog
                    media_proc = session.query(Service).get(process_id)
                    if media_proc:
                        # Clean up stats
                        media_proc.cpu_usage = 0
                        media_proc.ram_usage = 0
                        media_proc.fps = "0"
                        media_proc.bitrate = "0 kb/s"
                        media_proc.speed = "0x"

                        cfg = media_proc.config or {}
                        watchdog_enabled = cfg.get('watchdog_enabled', False)
                        watchdog_retries = cfg.get('watchdog_retries', 5)
                        circuit_breaker_enabled = getattr(media_proc, 'watchdog_circuit_breaker', True)

                        # Check circuit breaker before scheduling any restart
                        circuit_breaker_tripped = False
                        fatal_reason = None
                        execution_duration = (datetime.utcnow() - start_time).total_seconds()

                        if was_unexpected and watchdog_enabled and circuit_breaker_enabled:
                            recent_log_lines = []
                            if process_id in self.log_buffers:
                                recent_log_lines = [entry.get("message", "") for entry in self.log_buffers[process_id]]
                            if not recent_log_lines:
                                try:
                                    log_path = self.get_process_log_path(process_id, session=session)
                                    if os.path.exists(log_path):
                                        f_size = os.path.getsize(log_path)
                                        with open(log_path, "rb") as f:
                                            if f_size > 32768:
                                                f.seek(f_size - 32768)
                                            chunk = f.read().decode("utf-8", errors="replace")
                                        recent_log_lines = [line.strip() for line in chunk.splitlines()[-60:]]
                                except Exception as log_err:
                                    self.logger.warning(f"Watchdog failed to read log file for circuit breaker: {log_err}")

                            from core.circuit_breaker import analyze_fatal_error
                            is_fatal, fatal_reason = analyze_fatal_error(recent_log_lines, execution_duration)
                            if is_fatal:
                                circuit_breaker_tripped = True

                        will_restart = False
                        if was_unexpected and watchdog_enabled and not circuit_breaker_tripped:
                            retries = watchdog_retries
                            current_restarts = self.restart_counts.get(process_id, 0)
                            if retries == -1 or current_restarts < retries:
                                will_restart = True

                        if will_restart:
                            media_proc.status = 'error'
                        else:
                            if exit_code != 0:
                                media_proc.status = 'error'
                            else:
                                media_proc.status = 'stopped'

                        media_proc.pid = None
                        media_proc.last_stop = datetime.utcnow()

                        # Persist log buffer if there was an error exit
                        if exit_code != 0 and process_id in self.log_buffers:
                            log_entries = list(self.log_buffers[process_id])
                            db_logs = []
                            for entry in log_entries:
                                ts_str = entry["timestamp"].rstrip("Z")
                                ts = datetime.fromisoformat(ts_str)
                                db_logs.append(ServiceLog(
                                    service_id=process_id,
                                    timestamp=ts,
                                    level=entry["level"],
                                    message=entry["message"]
                                ))
                            if db_logs:
                                session.add_all(db_logs)

                        # Log the exit summary
                        log = ServiceLog(
                            service_id=process_id,
                            level='INFO' if exit_code == 0 else 'ERROR',
                            message=f"Process exited with code {exit_code}"
                        )
                        session.add(log)

                        if circuit_breaker_tripped:
                            cb_msg = f"Watchdog: Circuit Breaker tripped ({fatal_reason}). Process failed fatally within {execution_duration:.2f}s. Aborting automatic retries."
                            self.logger.warning(cb_msg)
                            cb_log = ServiceLog(
                                service_id=process_id,
                                level='ERROR',
                                message=cb_msg
                            )
                            session.add(cb_log)
                            media_proc.status = 'error'
                            self.terminal_failures.add(process_id)
                            media_proc.restart_count = 0
                            self.restart_counts.pop(process_id, None)
                            from core.resource_lock_manager import resource_lock_manager
                            resource_lock_manager.release_lock("service", process_id)

                        session.commit()
                        if circuit_breaker_tripped:
                            cb_leases = self.active_remote_leases.pop(process_id, [])
                            if cb_leases:
                                await self._release_remote_lease_targets(session, process_id, cb_leases)

                        # Handle notification hook for unexpected exit
                        if was_unexpected:
                            current_restarts = self.restart_counts.get(process_id, 0)
                            if circuit_breaker_tripped:
                                self.notify_service_crash(process_id, media_proc.name, exit_code=exit_code, is_initial_crash=True)
                                self._log_watchdog_audit(
                                    "SERVICE_CRASH",
                                    process_id,
                                    media_proc.name,
                                    f"Unexpected exit (code={exit_code}); circuit breaker tripped after rapid crashes",
                                )
                            elif not watchdog_enabled or watchdog_retries == 0:
                                # No watchdog: notify single crash immediately
                                if exit_code != 0:
                                    self.terminal_failures.add(process_id)
                                self.notify_service_crash(process_id, media_proc.name, exit_code=exit_code, is_initial_crash=True)
                                self._log_watchdog_audit(
                                    "SERVICE_CRASH",
                                    process_id,
                                    media_proc.name,
                                    f"Unexpected exit (code={exit_code}); auto-restart disabled",
                                )
                            elif watchdog_retries == -1:
                                # Infinite retries: notify on initial crash (attempt 0), silence intermediate retries
                                is_initial = (current_restarts == 0)
                                self.notify_service_crash(process_id, media_proc.name, exit_code=exit_code, is_initial_crash=is_initial)
                                if is_initial:
                                    self._log_watchdog_audit(
                                        "SERVICE_CRASH",
                                        process_id,
                                        media_proc.name,
                                        f"Unexpected exit (code={exit_code}); initial crash",
                                    )
                            else:
                                # Finite retries (N > 0): record initial crash in audit without spamming intermediate attempts
                                if current_restarts == 0:
                                    self._log_watchdog_audit(
                                        "SERVICE_CRASH",
                                        process_id,
                                        media_proc.name,
                                        f"Unexpected exit (code={exit_code}); starting watchdog retries (max={watchdog_retries})",
                                    )

                        # Handle automatic restart if enabled and unexpected
                        if was_unexpected and watchdog_enabled and not circuit_breaker_tripped:
                            retries = watchdog_retries
                            current_restarts = self.restart_counts.get(process_id, 0)
                            if retries == -1 or current_restarts < retries:
                                self.restart_counts[process_id] = current_restarts + 1
                                media_proc.restart_count = self.restart_counts[process_id]
                                self.watchdog_telemetry.record_process_restart(process_id)

                                base_delay = 5
                                max_cap = self.get_watchdog_max_backoff()
                                # Add random jitter (0.5s - 2.5s) to break lockstep concurrent retries
                                jitter = round(random.uniform(0.5, 2.5), 1)
                                backoff_delay = min(max_cap, base_delay * (2 ** max(0, self.restart_counts[process_id] - 1))) + jitter

                                self.logger.info(f"Watchdog: unexpectedly exited. Scheduling restart attempt {self.restart_counts[process_id]}/{retries if retries != -1 else 'inf'} in {backoff_delay}s...")
                                attempt_label = f"{self.restart_counts[process_id]}/{retries if retries != -1 else 'inf'}"
                                self._log_watchdog_audit(
                                    "WATCHDOG_RESTART",
                                    process_id,
                                    media_proc.name,
                                    f"Attempt {attempt_label} scheduled in {backoff_delay}s (exit_code={exit_code})",
                                )
                                restart_log = ServiceLog(
                                    service_id=process_id,
                                    level='WARNING',
                                    message=f"Watchdog: Unexpected exit detected. Restarting (attempt {self.restart_counts[process_id]}/{retries if retries != -1 else 'inf'}) in {backoff_delay} seconds..."
                                )
                                session.add(restart_log)
                                session.commit()
                                old_task = self.pending_restarts.pop(process_id, None)
                                if old_task:
                                    try:
                                        old_task.cancel()
                                    except Exception:
                                        pass
                                task = asyncio.create_task(self._delayed_restart(process_id, delay=backoff_delay))
                                self.pending_restarts[process_id] = task
                            else:
                                self.logger.warning(f"Watchdog: Max restart attempts ({retries}) reached for service {process_id}. Giving up.")
                                limit_log = ServiceLog(
                                    service_id=process_id,
                                    level='ERROR',
                                    message=f"Watchdog: Max restart attempts ({retries}) reached. Service stopped."
                                )
                                session.add(limit_log)
                                media_proc.status = 'stopped'
                                media_proc.restart_count = 0
                                media_proc.pid = None
                                media_proc.cpu_usage = 0
                                media_proc.ram_usage = 0
                                media_proc.fps = "0"
                                media_proc.bitrate = "0 kb/s"
                                media_proc.speed = "0x"
                                self.restart_counts.pop(process_id, None)
                                from core.resource_lock_manager import resource_lock_manager
                                resource_lock_manager.release_lock("service", process_id)
                                session.commit()
                                exh_leases = self.active_remote_leases.pop(process_id, [])
                                if exh_leases:
                                    await self._release_remote_lease_targets(session, process_id, exh_leases)
                                # Notify finite retry exhaustion (1 single email when max retries reached!)
                                self.terminal_failures.add(process_id)
                                self.notify_service_exhausted(process_id, media_proc.name, retries=retries)
                                self._log_watchdog_audit(
                                    "WATCHDOG_EXHAUSTED",
                                    process_id,
                                    media_proc.name,
                                    f"Service stopped after exhausting all {retries} watchdog retry attempts",
                                )
            except Exception as db_err:
                self.logger.error(f"Watchdog cleanup database error for service {process_id}: {db_err}")

            # Clean up memory buffer and tracking flags
            self.srt_has_had_activity.pop(process_id, None)
            self.watchdog_stalled_since.pop(process_id, None)
            self.watchdog_low_speed_since.pop(process_id, None)
            self.watchdog_high_memory_since.pop(process_id, None)
            if process_id in self.log_buffers:
                del self.log_buffers[process_id]

            if process_id in self.processes:
                del self.processes[process_id]
            self.mediamtx_stats_cache.pop(process_id, None)

    def _build_segment_watcher(self, process_id: int, media_proc: Any, cfg: Optional[dict] = None):
        """Construct a ServiceSegmentWatcher if process outputs to a local file/Media Storage."""
        raw_cfg = cfg if cfg is not None else (getattr(media_proc, "config", None) or {})
        val_input = copy.deepcopy(raw_cfg.get("input_config") or getattr(media_proc, "input_config", None) or {})
        val_output = copy.deepcopy(raw_cfg.get("output_config") or getattr(media_proc, "output_config", None) or {})
        val_filter = copy.deepcopy(raw_cfg.get("filter_config") or getattr(media_proc, "filter_config", None) or {})
        val_codec = raw_cfg.get("codec_config") or getattr(media_proc, "codec_config", None) or {}
        if val_output.get("type") != "file":
            return None

        self._resolve_config_paths(val_input, val_output, val_filter)
        from core.authz import is_video_stream_enabled
        from core.media_recording import (
            ServiceSegmentWatcher,
            build_service_segment_pattern,
            get_segment_list_path,
        )

        eff_has_video = is_video_stream_enabled(val_input, val_codec)
        _pat, out_dir, prefix, spec = build_service_segment_pattern(
            val_output,
            has_video=eff_has_video,
        )
        return ServiceSegmentWatcher(
            service_id=process_id,
            db_session_factory=self.db_session_factory,
            out_dir=out_dir,
            prefix=prefix,
            ext=spec["ext"],
            segment_list_path=get_segment_list_path(process_id),
            max_segments=int(val_output.get("max_segments") or 0),
        )

    def reattach_process(self, process_id: int, pid: int) -> List[int]:
        reattach_segment_watcher = None
        with self.db_session_factory() as session:
            from database.models import Service
            media_proc = session.get(Service, process_id) if hasattr(session, "get") else session.query(Service).get(process_id)
            if not media_proc:
                self.logger.error(f"Cannot reattach service {process_id}: not found in DB")
                return [pid]
            svc_type = getattr(media_proc, "service_type", "ffmpeg_stream") or "ffmpeg_stream"
            log_path = self.get_process_log_path(process_id, media_proc.log_storage_id, session=session)
            out_cfg = (media_proc.config or {}).get("output_config") or media_proc.output_config
            proc_name = media_proc.name
            if svc_type not in ("mediamtx_hub", "icecast_server", "pipewire_hub", "desktop", "kiosk_browser"):
                try:
                    reattach_segment_watcher = self._build_segment_watcher(process_id, media_proc)
                except Exception as sw_err:
                    self.logger.warning(f"Failed building segment watcher for reattached service {process_id}: {sw_err}")

        self.processes[process_id] = None
        self.reattached_pids[process_id] = pid
        self.watchdog_tasks[process_id] = asyncio.create_task(self._watchdog(process_id, pid=pid))

        if reattach_segment_watcher is not None:
            proc_create_time: Optional[float] = None
            try:
                proc_create_time = psutil.Process(pid).create_time()
            except Exception:
                pass
            old_watcher = self.segment_watchers.pop(process_id, None)
            if old_watcher:
                old_watcher._running = False
            reattach_segment_watcher.attach_existing(started_at_ts=proc_create_time)
            reattach_segment_watcher.start()
            self.segment_watchers[process_id] = reattach_segment_watcher
            self.logger.info(f"Re-attached ServiceSegmentWatcher for service {process_id} (PID {pid}).")

        # Discover and register auxiliary processes (e.g. x11vnc, browser for desktop, or ptp4l/phc2sys for pipewire)
        if svc_type == "desktop":
            found_aux = self.find_auxiliary_pids(process_id, svc_type=svc_type)
            self.auxiliary_pids[process_id] = list(found_aux)

            has_x11vnc = False
            for apid in found_aux:
                try:
                    if "x11vnc" in (psutil.Process(apid).name() or "").lower():
                        has_x11vnc = True
                        break
                except Exception:
                    pass
            if not has_x11vnc:
                self.logger.warning(f"Reattached desktop service {process_id} is missing x11vnc. Scheduling auto-spawn.")
                asyncio.create_task(self._ensure_desktop_vnc(process_id, log_path))
        elif svc_type == "pipewire_hub":
            found_aux = self.find_auxiliary_pids(process_id, svc_type=svc_type)
            self.auxiliary_pids[process_id] = list(found_aux)
            asyncio.create_task(self._ensure_pipewire_sidecars(process_id))
        else:
            self.auxiliary_pids[process_id] = []

        if svc_type in ("mediamtx_hub", "icecast_server", "desktop", "pipewire_hub"):
            self._init_log_buffer(process_id, reset=True)
            asyncio.create_task(self._file_log_tailer(process_id, log_path, pid=pid))

        if svc_type == "pipewire_hub":
            self.get_or_create_pipewire_supervisor(process_id)
            self.get_or_create_aoip_discovery_supervisor(process_id)

        # Re-register with dependency manager as pinned and restore active leases
        try:
            from core.dependency_manager import dependency_manager
            dependency_manager.mark_pinned(process_id)
            with self.db_session_factory() as session:
                from database.models import Service, ServiceDependency
                proc_model = session.get(Service, process_id) if hasattr(session, "get") else session.query(Service).get(process_id)
                if proc_model:
                    cfg_model = proc_model.config or {}
                    if svc_type == "desktop":
                        d_cfg = cfg_model.get("desktop_config", cfg_model)
                        if d_cfg.get("audio_backend") == "pipewire_hub" and d_cfg.get("pipewire_service_id"):
                            try:
                                pw_id = int(d_cfg.get("pipewire_service_id"))
                                with dependency_manager.state_lock:
                                    if pw_id not in dependency_manager.active_leases:
                                        dependency_manager.active_leases[pw_id] = set()
                                    dependency_manager.active_leases[pw_id].add(f"desktop:{process_id}")
                            except (ValueError, TypeError):
                                pass
                    elif svc_type == "kiosk_browser":
                        k_cfg = cfg_model.get("kiosk_config", cfg_model)
                        desk_id_raw = (
                            k_cfg.get("target_desktop_service_id") or
                            k_cfg.get("desktop_service_id") or
                            cfg_model.get("target_desktop_service_id") or
                            cfg_model.get("desktop_service_id")
                        )
                        if desk_id_raw:
                            try:
                                d_id = int(desk_id_raw)
                                with dependency_manager.state_lock:
                                    if d_id not in dependency_manager.active_leases:
                                        dependency_manager.active_leases[d_id] = set()
                                    dependency_manager.active_leases[d_id].add(f"service:{process_id}")
                                desk_svc = session.get(Service, d_id) if hasattr(session, "get") else session.query(Service).get(d_id)
                                if desk_svc:
                                    td_cfg = (desk_svc.config or {}).get("desktop_config", desk_svc.config or {})
                                    if td_cfg.get("audio_backend") == "pipewire_hub" and td_cfg.get("pipewire_service_id"):
                                        pw_id = int(td_cfg.get("pipewire_service_id"))
                                        with dependency_manager.state_lock:
                                            if pw_id not in dependency_manager.active_leases:
                                                dependency_manager.active_leases[pw_id] = set()
                                            dependency_manager.active_leases[pw_id].add(f"kiosk:{process_id}")
                            except (ValueError, TypeError):
                                pass
                    elif svc_type in ("ffmpeg_stream", "stream"):
                        deps = session.query(ServiceDependency).filter(
                            ServiceDependency.consumer_type == 'service',
                            ServiceDependency.consumer_id == process_id
                        ).all()
                        with dependency_manager.state_lock:
                            for dep in deps:
                                if dep.provider_service_id not in dependency_manager.active_leases:
                                    dependency_manager.active_leases[dep.provider_service_id] = set()
                                dependency_manager.active_leases[dep.provider_service_id].add(f"service:{process_id}")
        except Exception as pin_err:
            self.logger.warning(f"Failed to pin/re-register leases for reattached service {process_id}: {pin_err}")

        # Re-acquire local publisher resource lock for the re-attached alive process
        try:
            from core.resource_lock_manager import resource_lock_manager
            resource_lock_manager.acquire_lock("service", process_id, out_cfg, owner_name=proc_name)
        except Exception as lock_err:
            self.logger.warning(f"Failed to re-acquire resource lock on reattach for service {process_id}: {lock_err}")

        return [pid] + list(self.auxiliary_pids.get(process_id, []))

    async def reload_ssl_services(self, db_session = None, log_fn = None) -> list:
        """Gracefully restarts any active/running services configured with TLS/SSL encryption."""
        # Check if auto_reload_ssl_services is explicitly disabled in settings/configuration
        config_path = os.environ.get("CONFIG_FILE_PATH", "ffmpeg-gui.conf")
        if os.path.exists(config_path):
            try:
                import configparser
                config = configparser.ConfigParser()
                config.read(config_path)
                if "ssl" in config:
                    auto_reload = config.getboolean("ssl", "auto_reload_ssl_services", fallback=True)
                    if not auto_reload:
                        msg = "SSL certificate updated, but auto-reload of SSL services is disabled in Settings. Skipping automatic service restart."
                        self.logger.info(msg)
                        if log_fn:
                            try: log_fn(msg)
                            except Exception: pass
                        return []
            except Exception:
                pass

        from database.models import Service

        def _get_running_services(session):
            return session.query(Service).filter(Service.status == "running").all()

        if db_session:
            running_services = _get_running_services(db_session)
        elif self.db_session_factory:
            with self.db_session_factory() as session:
                running_services = _get_running_services(session)
        else:
            return []

        try:
            from core.icecast_helpers import get_effective_icecast_sockets
            from core.ha_manager import ha_manager
        except ImportError:
            from backend.core.icecast_helpers import get_effective_icecast_sockets
            from backend.core.ha_manager import ha_manager

        reloaded = []
        for svc in running_services:
            is_live_local = (svc.id in self.processes) or (svc.id in self.reattached_pids)
            if not is_live_local:
                continue
            allowed_ha, _ = ha_manager.can_service_start(svc)
            if not allowed_ha:
                continue

            cfg = svc.config or {}
            mediamtx_cfg = cfg.get("mediamtx_config", {})
            icecast_cfg = cfg.get("icecast_config", {})

            icecast_has_ssl = (
                icecast_cfg.get("ssl_enabled") is True
                or any(bool(s.get("ssl")) for s in get_effective_icecast_sockets(icecast_cfg, include_default_http=False))
            )

            is_ssl = (
                mediamtx_cfg.get("ssl_enabled") is True or
                icecast_has_ssl or
                cfg.get("ssl_enabled") is True
            )

            if is_ssl:
                msg = f"Reloading SSL-enabled service '{svc.name}' (ID: {svc.id}) to apply updated TLS certificates..."
                self.logger.info(msg)
                if log_fn:
                    try:
                        log_fn(msg)
                    except Exception:
                        pass

                await self.stop_process(svc.id, is_restart=True)
                await asyncio.sleep(0.5)
                await self.start_process(svc.id, is_restart=True)

                reloaded.append({
                    "id": svc.id,
                    "name": svc.name,
                    "service_type": svc.service_type
                })

        return reloaded

