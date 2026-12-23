"""High Availability (HA-1) Trigger Monitor, Anti-Flapping FSM, Kernel Advisor, and SSL Sync."""

import asyncio
import datetime
import ipaddress
import logging
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Deque, Dict, List, Optional, Set, Tuple

import psutil

try:
    from core.audit_logger import audit_logger
    from core.icecast_helpers import get_effective_icecast_sockets
    from core.network_inspector import is_ip_nonlocal_bind_enabled
except ImportError:
    from backend.core.audit_logger import audit_logger
    from backend.core.icecast_helpers import get_effective_icecast_sockets
    from backend.core.network_inspector import is_ip_nonlocal_bind_enabled

logger = logging.getLogger("ffmpeg_gui.ha_manager")

_POLL_INTERVAL_SECONDS = 0.5
_MAX_DAMPENED_HOLD_OFF_SECONDS = 30
_MIN_DAMPENED_HOLD_OFF_SECONDS = 10


class HaStandbyBlockedError(RuntimeError):
    """Raised when attempting to start an HA master_only service while its local trigger is STANDBY."""


@dataclass
class TriggerRuntimeState:
    key: str
    committed_state: str = "standby"  # 'active' | 'standby'
    runtime_state: str = "standby"    # 'active' | 'standby' | 'promoting' | 'demoting'
    pending_target: Optional[str] = None
    pending_since_mono: Optional[float] = None
    is_flapping: bool = False
    transition_times: Deque[float] = field(default_factory=deque)
    last_changed_at: Optional[datetime.datetime] = None
    last_probe_raw: Optional[bool] = None
    effective_hold_off: int = 3


def normalize_ip_str(raw: Optional[str]) -> Optional[str]:
    """Normalize IPv4/IPv6 strings (stripping IPv6 %scope suffix if present)."""
    if not raw:
        return None
    clean = str(raw).strip().split("%", 1)[0]
    if not clean:
        return None
    try:
        return str(ipaddress.ip_address(clean))
    except ValueError:
        return None


def probe_ip_presence(target_ip: Optional[str], interface_name: Optional[str] = None) -> bool:
    """Return True if target_ip is currently assigned to a local OS network interface."""
    norm_target = normalize_ip_str(target_ip)
    if not norm_target:
        return False

    iface_filter = (interface_name or "").strip() or None
    try:
        addrs = psutil.net_if_addrs()
    except Exception as exc:
        logger.debug("psutil.net_if_addrs failed during HA probe: %s", exc)
        return False

    if iface_filter:
        candidate_lists = [addrs.get(iface_filter, [])]
    else:
        candidate_lists = list(addrs.values())

    for addr_list in candidate_lists:
        for addr in addr_list:
            norm_addr = normalize_ip_str(getattr(addr, "address", None))
            if norm_addr and norm_addr == norm_target:
                return True
    return False


def has_file_recording_output(output_config: Optional[Dict[str, Any]]) -> bool:
    """Return True if a service writes continuous/segmented recordings to a file output."""
    if not isinstance(output_config, dict):
        return False
    out_type = str(output_config.get("type") or "").strip().lower()
    if out_type == "file":
        return True
    if out_type == "tee":
        targets = output_config.get("tee_targets") or []
        if isinstance(targets, list):
            for t in targets:
                if isinstance(t, dict) and str(t.get("type") or "").strip().lower() == "file":
                    return True
    return False


def _extract_service_file_storage_ids(output_config: Optional[Dict[str, Any]]) -> List[int]:
    """Extract media storage IDs referenced by file outputs in a service."""
    ids: List[int] = []
    if not isinstance(output_config, dict):
        return ids
    out_type = str(output_config.get("type") or "").strip().lower()
    if out_type == "file" and output_config.get("storage_id"):
        try:
            ids.append(int(output_config["storage_id"]))
        except (TypeError, ValueError):
            pass
    elif out_type == "tee":
        for t in (output_config.get("tee_targets") or []):
            if isinstance(t, dict) and str(t.get("type") or "").strip().lower() == "file" and t.get("storage_id"):
                try:
                    ids.append(int(t["storage_id"]))
                except (TypeError, ValueError):
                    pass
    return ids


def _extract_always_on_explicit_ips(svc: Any) -> List[str]:
    """Return explicit non-wildcard IP addresses configured by an always_on service."""
    ips: Set[str] = set()
    cfg = getattr(svc, "config", None) or {}
    svc_type = getattr(svc, "service_type", "")

    if svc_type == "icecast_server":
        ice_cfg = cfg.get("icecast_config") or {}
        for sock in get_effective_icecast_sockets(ice_cfg, include_default_http=True):
            norm = normalize_ip_str(sock.get("bind_address"))
            if norm and norm not in ("0.0.0.0", "::", "127.0.0.1", "::1"):
                ips.add(norm)
    elif svc_type == "mediamtx_hub":
        mtx_cfg = cfg.get("mediamtx_config") or {}
        for key in ("bind_address", "rtmp_address", "rtsp_address", "hls_address", "srt_address", "webrtc_address"):
            val = str(mtx_cfg.get(key) or "").strip()
            host_part = val.rsplit(":", 1)[0].strip("[]") if ":" in val and not val.startswith(":") else val
            norm = normalize_ip_str(host_part)
            if norm and norm not in ("0.0.0.0", "::", "127.0.0.1", "::1"):
                ips.add(norm)
    else:
        in_cfg = cfg.get("input_config") or getattr(svc, "input_config", None) or {}
        out_cfg = cfg.get("output_config") or getattr(svc, "output_config", None) or {}
        for block in (in_cfg, out_cfg):
            if not isinstance(block, dict):
                continue
            for key in ("localaddr", "host", "bind_address", "interface_ip"):
                norm = normalize_ip_str(block.get(key))
                if norm and norm not in ("0.0.0.0", "::", "127.0.0.1", "::1"):
                    ips.add(norm)

    return sorted(ips)


class HAManager:
    """Autonomous HA Trigger Monitor, Anti-Flapping FSM, Kernel Advisor, and SSL Sync Coordinator."""

    def __init__(self):
        self.db_session_factory: Optional[Callable] = None
        self.process_manager: Any = None
        self.election_coordinator: Any = None
        self._runtime: Dict[str, TriggerRuntimeState] = {}
        self._monitor_task: Optional[asyncio.Task] = None
        self._stop_event: Optional[asyncio.Event] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._transition_lock = asyncio.Lock()

    def configure(self, db_session_factory: Callable, process_manager: Any = None, election_coordinator: Any = None) -> None:
        self.db_session_factory = db_session_factory
        self.process_manager = process_manager
        if election_coordinator is not None:
            self.election_coordinator = election_coordinator

    def set_election_coordinator(self, election_coordinator: Any) -> None:
        self.election_coordinator = election_coordinator

    def reset_runtime_state(self) -> None:
        self._runtime.clear()
        self._loop = None

    @staticmethod
    def _effective_hold_off(trigger_row: Any, is_flapping: bool) -> int:
        base_hold = max(0, int(getattr(trigger_row, "hold_off_seconds", 3) or 0))
        if not is_flapping:
            return base_hold
        return min(max(base_hold * 2, _MIN_DAMPENED_HOLD_OFF_SECONDS), _MAX_DAMPENED_HOLD_OFF_SECONDS)

    def initialize_triggers_sync(self) -> Dict[str, str]:
        """Synchronously evaluate initial trigger states from live network interfaces / DB before boot autostart."""
        states: Dict[str, str] = {}
        if not self.db_session_factory:
            return states

        try:
            from database.models import HATrigger
        except ImportError:
            from backend.database.models import HATrigger

        with self.db_session_factory() as db:
            triggers = db.query(HATrigger).order_by(HATrigger.id).all()
            changed = False
            now_utc = datetime.datetime.utcnow()
            active_keys = set()

            for trig in triggers:
                active_keys.add(trig.key)
                if trig.trigger_type == "ip_presence":
                    is_active = probe_ip_presence(trig.target_ip, trig.interface_name)
                    init_state = "active" if is_active else "standby"
                elif trig.trigger_type == "cluster_election":
                    init_state = "standby"
                else:
                    raw = str(trig.last_state or "standby").lower()
                    init_state = "active" if raw == "active" else "standby"

                if trig.last_state != init_state:
                    trig.last_state = init_state
                    trig.last_changed_at = now_utc
                    changed = True

                prev_rt = self._runtime.get(trig.key)
                self._runtime[trig.key] = TriggerRuntimeState(
                    key=trig.key,
                    committed_state=init_state,
                    runtime_state=init_state,
                    is_flapping=prev_rt.is_flapping if prev_rt else False,
                    transition_times=prev_rt.transition_times if prev_rt else deque(),
                    last_changed_at=trig.last_changed_at,
                    last_probe_raw=(init_state == "active"),
                    effective_hold_off=self._effective_hold_off(trig, prev_rt.is_flapping if prev_rt else False),
                )
                states[trig.key] = init_state

            # Remove stale triggers deleted from DB
            for stale_key in list(self._runtime.keys()):
                if stale_key not in active_keys:
                    self._runtime.pop(stale_key, None)

            if changed:
                db.commit()

        return states

    def reload_triggers(self) -> None:
        """Reload trigger configuration in-place without resetting committed states or flapping history."""
        if not self.db_session_factory:
            return
        try:
            from database.models import HATrigger
        except ImportError:
            from backend.database.models import HATrigger

        with self.db_session_factory() as db:
            triggers = db.query(HATrigger).all()
            seen: Set[str] = set()
            for trig in triggers:
                seen.add(trig.key)
                rt = self._runtime.get(trig.key)
                if rt is None:
                    if trig.trigger_type == "ip_presence":
                        init_state = "active" if probe_ip_presence(trig.target_ip, trig.interface_name) else "standby"
                    elif trig.trigger_type == "cluster_election":
                        init_state = "standby"
                    else:
                        init_state = "active" if str(trig.last_state).lower() == "active" else "standby"
                    if trig.last_state != init_state:
                        trig.last_state = init_state
                        trig.last_changed_at = datetime.datetime.utcnow()
                        db.commit()
                    self._runtime[trig.key] = TriggerRuntimeState(
                        key=trig.key,
                        committed_state=init_state,
                        runtime_state=init_state,
                        last_changed_at=trig.last_changed_at,
                        last_probe_raw=(init_state == "active"),
                        effective_hold_off=self._effective_hold_off(trig, False),
                    )
                else:
                    rt.effective_hold_off = self._effective_hold_off(trig, rt.is_flapping)

            for stale in list(self._runtime.keys()):
                if stale not in seen:
                    self._runtime.pop(stale, None)

    def get_trigger_state(self, key: Optional[str]) -> str:
        """Return committed state ('active', 'standby', or 'unknown') for a trigger key."""
        if not key:
            return "unknown"
        rt = self._runtime.get(key)
        if rt:
            return rt.committed_state
        if self.db_session_factory:
            try:
                from database.models import HATrigger
            except ImportError:
                from backend.database.models import HATrigger
            with self.db_session_factory() as db:
                trig = db.query(HATrigger).filter(HATrigger.key == key).first()
                if trig:
                    if trig.trigger_type == "ip_presence":
                        return "active" if probe_ip_presence(trig.target_ip, trig.interface_name) else "standby"
                    return str(trig.last_state or "standby").lower()
        return "unknown"

    def get_trigger_runtime(self, key: str) -> Optional[TriggerRuntimeState]:
        return self._runtime.get(key)

    def evaluate_trigger_tick(
        self,
        trigger_row: Any,
        raw_active: bool,
        now_mono: Optional[float] = None,
    ) -> Optional[Tuple[str, str]]:
        """
        Advance the anti-flapping FSM for one trigger tick.
        Returns (old_state, new_state) if a committed transition happened, else None.
        """
        now_m = now_mono if now_mono is not None else time.monotonic()
        key = trigger_row.key
        rt = self._runtime.get(key)
        if rt is None:
            init = "active" if str(getattr(trigger_row, "last_state", "standby")).lower() == "active" else "standby"
            rt = TriggerRuntimeState(
                key=key,
                committed_state=init,
                runtime_state=init,
                last_changed_at=getattr(trigger_row, "last_changed_at", None),
                effective_hold_off=self._effective_hold_off(trigger_row, False),
            )
            self._runtime[key] = rt

        rt.last_probe_raw = bool(raw_active)

        flap_window = max(1, int(getattr(trigger_row, "flap_window_seconds", 300) or 300))
        flap_threshold = max(2, int(getattr(trigger_row, "flap_threshold", 4) or 4))

        # Prune stale confirmed transitions outside flap_window
        while rt.transition_times and (now_m - rt.transition_times[0]) > flap_window:
            rt.transition_times.popleft()

        if rt.is_flapping and not rt.transition_times:
            rt.is_flapping = False
            rt.effective_hold_off = self._effective_hold_off(trigger_row, False)
            self._audit_event(
                action="HA_TRIGGER_STABLE",
                target_type="system",
                target_id=key,
                target_name=getattr(trigger_row, "name", key),
                summary=f"HA Trigger '{key}' stabilized with 0 transitions over {flap_window}s; dampening cleared.",
            )

        rt.effective_hold_off = self._effective_hold_off(trigger_row, rt.is_flapping)
        demote_grace = max(0, int(getattr(trigger_row, "demote_grace_seconds", 1) or 0))

        # FSM evaluation
        if rt.committed_state == "standby":
            if raw_active:
                if rt.pending_target != "active":
                    rt.pending_target = "active"
                    rt.pending_since_mono = now_m
                elapsed = now_m - (rt.pending_since_mono if rt.pending_since_mono is not None else now_m)
                if elapsed >= rt.effective_hold_off:
                    return self._commit_transition(trigger_row, rt, "standby", "active", now_m, flap_window, flap_threshold)
                rt.runtime_state = "promoting"
            else:
                # Dropped back before hold_off expired -> clean reset
                rt.pending_target = None
                rt.pending_since_mono = None
                rt.runtime_state = "standby"
            return None

        # committed_state == "active"
        if not raw_active:
            if rt.pending_target != "standby":
                rt.pending_target = "standby"
                rt.pending_since_mono = now_m
            elapsed = now_m - (rt.pending_since_mono if rt.pending_since_mono is not None else now_m)
            # CRITICAL SAFETY RULE: demotion is NEVER delayed by flap dampening
            if elapsed >= demote_grace:
                return self._commit_transition(trigger_row, rt, "active", "standby", now_m, flap_window, flap_threshold)
            rt.runtime_state = "demoting"
        else:
            # Transient glitch absorbed within demote_grace
            rt.pending_target = None
            rt.pending_since_mono = None
            rt.runtime_state = "active"

        return None

    def _commit_transition(
        self,
        trigger_row: Any,
        rt: TriggerRuntimeState,
        old_state: str,
        new_state: str,
        now_m: float,
        flap_window: int,
        flap_threshold: int,
    ) -> Tuple[str, str]:
        now_utc = datetime.datetime.utcnow()
        rt.committed_state = new_state
        rt.runtime_state = new_state
        rt.pending_target = None
        rt.pending_since_mono = None
        rt.last_changed_at = now_utc

        rt.transition_times.append(now_m)
        while rt.transition_times and (now_m - rt.transition_times[0]) > flap_window:
            rt.transition_times.popleft()

        if not rt.is_flapping and len(rt.transition_times) >= flap_threshold:
            rt.is_flapping = True
            rt.effective_hold_off = self._effective_hold_off(trigger_row, True)
            self._audit_event(
                action="HA_TRIGGER_FLAPPING",
                target_type="system",
                target_id=rt.key,
                target_name=getattr(trigger_row, "name", rt.key),
                summary=(
                    f"HA Trigger '{rt.key}' entered FLAPPING state ({len(rt.transition_times)} transitions in {flap_window}s); "
                    f"promotion hold-off dampened to {rt.effective_hold_off}s."
                ),
            )

        self._audit_event(
            action="HA_TRIGGER_CHANGE",
            target_type="system",
            target_id=rt.key,
            target_name=getattr(trigger_row, "name", rt.key),
            summary=f"HA Trigger '{rt.key}' transitioned {old_state.upper()} -> {new_state.upper()} ({getattr(trigger_row, 'trigger_type', 'unknown')}).",
            changes={"state": {"old": old_state, "new": new_state}},
        )

        return (old_state, new_state)

    async def set_external_signal(
        self,
        key: str,
        target_state: str,
        force: bool = False,
        channel: str = "local_cli",
        username: str = "system",
    ) -> Dict[str, Any]:
        """Set state on an external_signal trigger (respecting hold-off unless force=True)."""
        clean_state = str(target_state or "").strip().lower()
        if clean_state not in ("active", "standby"):
            raise ValueError("Signal state must be 'active' or 'standby'")

        if not self.db_session_factory:
            raise RuntimeError("HAManager database factory is not configured")

        try:
            from database.models import HATrigger
        except ImportError:
            from backend.database.models import HATrigger

        transition: Optional[Tuple[str, str]] = None
        with self.db_session_factory() as db:
            trig = db.query(HATrigger).filter(HATrigger.key == key).first()
            if not trig:
                raise KeyError(f"HA trigger '{key}' not found")
            if trig.trigger_type != "external_signal":
                raise ValueError(f"HA trigger '{key}' is type '{trig.trigger_type}', not 'external_signal'")

            now_m = time.monotonic()
            rt = self._runtime.get(key)
            if rt is None:
                cur = "active" if str(trig.last_state or "standby").lower() == "active" else "standby"
                rt = TriggerRuntimeState(
                    key=key,
                    committed_state=cur,
                    runtime_state=cur,
                    last_changed_at=trig.last_changed_at,
                    effective_hold_off=self._effective_hold_off(trig, False),
                )
                self._runtime[key] = rt

            raw_active = (clean_state == "active")
            rt.last_probe_raw = raw_active
            old_committed = rt.committed_state

            if force or (raw_active and int(trig.hold_off_seconds or 0) == 0 and not rt.is_flapping) or (
                not raw_active and int(trig.demote_grace_seconds or 0) == 0
            ):
                if old_committed != clean_state:
                    flap_window = max(1, int(trig.flap_window_seconds or 300))
                    flap_threshold = max(2, int(trig.flap_threshold or 4))
                    transition = self._commit_transition(trig, rt, old_committed, clean_state, now_m, flap_window, flap_threshold)
                    trig.last_state = clean_state
                    trig.last_changed_at = rt.last_changed_at
                    db.commit()
            else:
                # Store target raw intent via DB + pending FSM so monitor loop completes hysteresis
                transition = self.evaluate_trigger_tick(trig, raw_active, now_m)
                if transition:
                    trig.last_state = transition[1]
                    trig.last_changed_at = rt.last_changed_at
                    db.commit()

            rt_snapshot = {
                "key": key,
                "committed_state": rt.committed_state,
                "runtime_state": rt.runtime_state,
                "is_flapping": rt.is_flapping,
                "desired_signal": clean_state,
            }

        if transition:
            await self._on_trigger_transition(key, transition[0], transition[1])

        return rt_snapshot

    async def start_monitor_loop(self) -> None:
        if self._monitor_task and not self._monitor_task.done():
            return
        self._loop = asyncio.get_running_loop()
        self._stop_event = asyncio.Event()
        self._monitor_task = asyncio.create_task(self._monitor_loop())
        logger.info("HAManager trigger monitor loop started (interval=%.1fs).", _POLL_INTERVAL_SECONDS)

    async def stop_monitor_loop(self) -> None:
        if self._stop_event:
            self._stop_event.set()
        if self._monitor_task and not self._monitor_task.done():
            self._monitor_task.cancel()
            try:
                await self._monitor_task
            except asyncio.CancelledError:
                pass
        self._monitor_task = None
        self._loop = None

    async def _monitor_loop(self) -> None:
        while self._stop_event and not self._stop_event.is_set():
            try:
                await self.poll_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.error("HAManager monitor tick failed: %s", exc)
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=_POLL_INTERVAL_SECONDS)
            except asyncio.TimeoutError:
                pass

    def _get_election_coordinator(self) -> Any:
        if self.election_coordinator is not None:
            return self.election_coordinator
        try:
            from core.ha_election import ha_election_coordinator
            self.election_coordinator = ha_election_coordinator
        except ImportError:
            from backend.core.ha_election import ha_election_coordinator
            self.election_coordinator = ha_election_coordinator
        return self.election_coordinator

    async def step_down_trigger(
        self,
        key: str,
        actor: str = "ha-monitor",
        reason: str = "manual",
    ) -> Dict[str, Any]:
        """Step down gracefully from cluster_election leadership without split-brain overlap."""
        if not self.db_session_factory:
            return {"status": "ERROR", "detail": "HAManager not configured"}
        try:
            from database.models import HATrigger
            from core.ha_replication import get_local_ha_node_info, get_local_ha_weight
            from core.peer_manager import peer_manager
        except ImportError:
            from backend.database.models import HATrigger
            from backend.core.ha_replication import get_local_ha_node_info, get_local_ha_weight
            from backend.core.peer_manager import peer_manager

        with self.db_session_factory() as db:
            trig = db.query(HATrigger).filter(HATrigger.key == key).first()
            if not trig:
                return {"status": "NOT_FOUND", "detail": f"HA trigger '{key}' not found"}
            if trig.trigger_type != "cluster_election":
                return {"status": "INVALID_TYPE", "detail": f"Trigger '{key}' is not a cluster_election trigger"}

            now_m = time.monotonic()
            rt = self._runtime.get(key)
            if rt is None:
                init = "active" if str(trig.last_state or "standby").lower() == "active" else "standby"
                rt = TriggerRuntimeState(
                    key=key,
                    committed_state=init,
                    runtime_state=init,
                    effective_hold_off=self._effective_hold_off(trig, False),
                )
                self._runtime[key] = rt

            old_state = rt.committed_state
            did_transition = False
            if old_state != "standby":
                flap_w = max(1, int(trig.flap_window_seconds or 300))
                flap_t = max(2, int(trig.flap_threshold or 4))
                self._commit_transition(trig, rt, old_state, "standby", now_m, flap_w, flap_t)
                trig.last_state = "standby"
                trig.last_changed_at = rt.last_changed_at
                db.commit()
                did_transition = True
            else:
                rt.runtime_state = "standby"
                rt.pending_target = None
                rt.pending_since_mono = None
            rt.last_probe_raw = False

        # Stop master_only services FIRST before releasing voter leases
        if did_transition:
            await self._on_trigger_transition(key, old_state, "standby")

        coord = self._get_election_coordinator()

        def _release_remote() -> Dict[str, Any]:
            with self.db_session_factory() as tdb:
                trow = tdb.query(HATrigger).filter(HATrigger.key == key).first()
                if not trow:
                    return {"status": "NOT_FOUND"}
                local_nid, local_nname = get_local_ha_node_info(tdb)
                return coord.initiate_step_down(
                    tdb,
                    trow,
                    local_node_id=local_nid,
                    local_node_name=local_nname,
                    peer_manager=peer_manager,
                    reason=reason,
                    actor=actor,
                    audit_fn=self._audit_event,
                )

        release_res = await asyncio.to_thread(_release_remote)
        return {
            "status": "OK",
            "key": key,
            "committed_state": "standby",
            "transitioned": did_transition,
            **release_res,
        }

    async def poll_once(self) -> List[Tuple[str, str, str]]:
        """Evaluate one poll cycle across all triggers; returns committed (key, old_state, new_state) transitions."""
        if not self.db_session_factory:
            return []
        try:
            from database.models import HATrigger
            from core.ha_replication import get_local_ha_node_info, get_local_ha_weight
            from core.peer_manager import peer_manager
        except ImportError:
            from backend.database.models import HATrigger
            from backend.core.ha_replication import get_local_ha_node_info, get_local_ha_weight
            from backend.core.peer_manager import peer_manager

        transitions: List[Tuple[str, str, str]] = []
        preempt_keys: List[str] = []
        now_m = time.monotonic()

        with self.db_session_factory() as db:
            election_items = [
                (
                    t.key,
                    self._runtime[t.key].committed_state
                    if t.key in self._runtime
                    else str(t.last_state or "standby").lower(),
                )
                for t in db.query(HATrigger).filter(HATrigger.trigger_type == "cluster_election").order_by(HATrigger.id).all()
            ]

        election_results: Dict[str, Tuple[bool, bool]] = {}
        if election_items:
            coord = self._get_election_coordinator()

            def _eval_elections() -> Dict[str, Tuple[bool, bool]]:
                out: Dict[str, Tuple[bool, bool]] = {}
                with self.db_session_factory() as edb:
                    local_nid, local_nname = get_local_ha_node_info(edb)
                    local_w = get_local_ha_weight(edb)
                    for e_key, comm_s in election_items:
                        etrow = edb.query(HATrigger).filter(HATrigger.key == e_key).first()
                        if etrow:
                            out[e_key] = coord.evaluate_trigger_election(
                                edb,
                                etrow,
                                local_node_id=local_nid,
                                local_node_name=local_nname,
                                local_weight=local_w,
                                committed_state=comm_s,
                                peer_manager=peer_manager,
                                audit_fn=self._audit_event,
                            )
                return out

            election_results = await asyncio.to_thread(_eval_elections)

        with self.db_session_factory() as db:
            triggers = db.query(HATrigger).order_by(HATrigger.id).all()
            db_dirty = False
            for trig in triggers:
                if trig.trigger_type == "ip_presence":
                    raw_active = probe_ip_presence(trig.target_ip, trig.interface_name)
                elif trig.trigger_type == "cluster_election":
                    raw_active, want_preempt = election_results.get(
                        trig.key,
                        (str(trig.last_state or "standby").lower() == "active", False),
                    )
                    if want_preempt:
                        preempt_keys.append(trig.key)
                else:
                    rt = self._runtime.get(trig.key)
                    if rt and rt.last_probe_raw is not None:
                        raw_active = rt.last_probe_raw
                    else:
                        raw_active = str(trig.last_state or "standby").lower() == "active"

                tr = self.evaluate_trigger_tick(trig, raw_active, now_m)
                if tr:
                    old_s, new_s = tr
                    trig.last_state = new_s
                    trig.last_changed_at = self._runtime[trig.key].last_changed_at
                    db_dirty = True
                    transitions.append((trig.key, old_s, new_s))

            if db_dirty:
                db.commit()

        for key, old_s, new_s in transitions:
            await self._on_trigger_transition(key, old_s, new_s)

        for pkey in preempt_keys:
            snap = self._get_election_coordinator().get_election_snapshot(pkey) or {}
            sd_reason = "not_ready" if snap.get("readiness_blocked_reason") else "preempt"
            await self.step_down_trigger(pkey, actor="ha-monitor", reason=sd_reason)

        return transitions

    async def _on_trigger_transition(self, key: str, old_state: str, new_state: str) -> None:
        """Apply HA master_only lifecycle actions upon confirmed trigger transition."""
        if not self.db_session_factory or not self.process_manager:
            return

        async with self._transition_lock:
            try:
                from database.models import Service, Storage
            except ImportError:
                from backend.database.models import Service, Storage

            if new_state == "active":
                with self.db_session_factory() as db:
                    candidates = (
                        db.query(Service)
                        .filter(
                            Service.ha_enabled == True,
                            Service.ha_trigger_key == key,
                            Service.ha_policy == "master_only",
                            Service.ha_desired_running == True,
                        )
                        .all()
                    )
                    candidates.sort(key=lambda s: (getattr(s, "startup_order", 1) or 1, getattr(s, "startup_delay", 0) or 0, s.id))
                    plan = [
                        {
                            "id": s.id,
                            "name": s.name,
                            "delay": int(getattr(s, "startup_delay", 0) or 0),
                            "storage_ids": _extract_service_file_storage_ids((s.config or {}).get("output_config") or getattr(s, "output_config", None)),
                        }
                        for s in candidates
                    ]

                rescanned_storages: Set[int] = set()
                for item in plan:
                    sid = item["id"]
                    if item["storage_ids"]:
                        await self._rescan_storages_before_start(item["storage_ids"], rescanned_storages)
                    if item["delay"] > 0:
                        await asyncio.sleep(min(item["delay"], 5))
                    try:
                        await self.process_manager.start_process(sid, is_restart=False)
                        self._audit_event(
                            action="HA_SERVICE_FAILOVER_START",
                            target_type="service",
                            target_id=str(sid),
                            target_name=item["name"],
                            summary=f"Started HA master_only service '{item['name']}' after trigger '{key}' became ACTIVE.",
                        )
                    except Exception as exc:
                        logger.error("HAManager failed to start master_only service %s on trigger %s -> ACTIVE: %s", sid, key, exc)

            elif new_state == "standby":
                with self.db_session_factory() as db:
                    candidates = (
                        db.query(Service)
                        .filter(
                            Service.ha_enabled == True,
                            Service.ha_trigger_key == key,
                            Service.ha_policy == "master_only",
                        )
                        .all()
                    )
                    plan = [{"id": s.id, "name": s.name, "status": s.status} for s in candidates]

                for item in plan:
                    sid = item["id"]
                    is_live = (
                        sid in getattr(self.process_manager, "processes", {})
                        or sid in getattr(self.process_manager, "reattached_pids", {})
                        or sid in getattr(self.process_manager, "pending_restarts", {})
                        or item["status"] in ("running", "restarting")
                    )
                    if not is_live:
                        continue
                    try:
                        # Intentional HA demotion stop MUST NOT flip ha_desired_running
                        await self.process_manager.stop_process(sid, ha_demotion=True)
                        self._audit_event(
                            action="HA_SERVICE_FAILOVER_STOP",
                            target_type="service",
                            target_id=str(sid),
                            target_name=item["name"],
                            summary=f"Stopped HA master_only service '{item['name']}' after trigger '{key}' became STANDBY.",
                        )
                    except TypeError:
                        # Fallback if stop_process test double doesn't accept ha_demotion
                        await self.process_manager.stop_process(sid)
                    except Exception as exc:
                        logger.error("HAManager failed stopping master_only service %s on trigger %s -> STANDBY: %s", sid, key, exc)

    async def reconcile_service_lifecycle(self, service_id: int) -> str:
        """Align a single HA master_only service immediately with its trigger's current state."""
        if not self.db_session_factory or not self.process_manager:
            return "noop"

        async with self._transition_lock:
            try:
                from database.models import Service
            except ImportError:
                from backend.database.models import Service

            with self.db_session_factory() as db:
                svc = db.query(Service).filter(Service.id == service_id).first()
                if (
                    not svc
                    or not bool(getattr(svc, "ha_enabled", False))
                    or str(getattr(svc, "ha_policy", "master_only") or "master_only").lower() != "master_only"
                ):
                    return "noop"
                trig_key = getattr(svc, "ha_trigger_key", None)
                desired_running = bool(getattr(svc, "ha_desired_running", True))
                svc_name = svc.name
                svc_status = svc.status
                storage_ids = _extract_service_file_storage_ids(
                    (svc.config or {}).get("output_config") or getattr(svc, "output_config", None)
                )

            trig_state = self.get_trigger_state(trig_key)
            is_live = (
                service_id in getattr(self.process_manager, "processes", {})
                or service_id in getattr(self.process_manager, "reattached_pids", {})
                or service_id in getattr(self.process_manager, "pending_restarts", {})
                or svc_status in ("running", "restarting")
            )

            if trig_state == "active" and desired_running and not is_live:
                if storage_ids:
                    await self._rescan_storages_before_start(storage_ids, set())
                try:
                    await self.process_manager.start_process(service_id, is_restart=False)
                    self._audit_event(
                        action="HA_SERVICE_FAILOVER_START",
                        target_type="service",
                        target_id=str(service_id),
                        target_name=svc_name,
                        summary=f"Started HA master_only service '{svc_name}' to match ACTIVE trigger '{trig_key}'.",
                    )
                    return "started"
                except Exception as exc:
                    logger.error(
                        "HAManager failed reconciling start for master_only service %s (trigger=%s): %s",
                        service_id,
                        trig_key,
                        exc,
                    )
                    return "error"

            if trig_state != "active" and is_live:
                try:
                    await self.process_manager.stop_process(service_id, ha_demotion=True)
                    self._audit_event(
                        action="HA_SERVICE_FAILOVER_STOP",
                        target_type="service",
                        target_id=str(service_id),
                        target_name=svc_name,
                        summary=f"Stopped HA master_only service '{svc_name}' to match STANDBY trigger '{trig_key}'.",
                    )
                    return "stopped"
                except TypeError:
                    await self.process_manager.stop_process(service_id)
                    return "stopped"
                except Exception as exc:
                    logger.error(
                        "HAManager failed reconciling stop for master_only service %s (trigger=%s): %s",
                        service_id,
                        trig_key,
                        exc,
                    )
                    return "error"

            return "noop"

    def schedule_service_reconcile(self, service_id: int) -> None:
        """Schedule non-blocking lifecycle reconciliation on the main asyncio loop."""
        loop = self._loop
        if loop is None or not loop.is_running() or self.process_manager is None:
            return
        try:
            asyncio.run_coroutine_threadsafe(self.reconcile_service_lifecycle(service_id), loop)
        except Exception as exc:
            logger.warning("Failed scheduling HA lifecycle reconcile for service %s: %s", service_id, exc)

    async def _rescan_storages_before_start(self, storage_ids: List[int], already_done: Set[int]) -> None:
        if not self.db_session_factory:
            return
        try:
            from core import media_manager
            from database.models import Storage
        except ImportError:
            from backend.core import media_manager
            from backend.database.models import Storage

        for st_id in storage_ids:
            if st_id in already_done:
                continue
            already_done.add(st_id)
            try:
                with self.db_session_factory() as db:
                    storage = db.query(Storage).filter(Storage.id == st_id).first()
                    if storage:
                        await media_manager.rescan_storage(db, storage, self.db_session_factory)
            except Exception as exc:
                logger.warning("HAManager NAS rescan before failover start failed for storage %s: %s", st_id, exc)

    def can_service_start(self, svc: Any) -> Tuple[bool, Optional[str]]:
        """Check whether an HA service is permitted to run on this node right now."""
        if not svc or not getattr(svc, "ha_enabled", False):
            return True, None
        policy = str(getattr(svc, "ha_policy", "master_only") or "master_only").lower()
        if policy != "master_only":
            return True, None
        trig_key = getattr(svc, "ha_trigger_key", None)
        state = self.get_trigger_state(trig_key)
        if state != "active":
            return False, (
                f"Service '{getattr(svc, 'name', getattr(svc, 'id', ''))}' uses HA policy 'master_only' "
                f"bound to trigger '{trig_key}', which is currently '{state.upper()}' on this node."
            )
        return True, None

    def should_service_run_on_boot(self, svc: Any) -> Tuple[bool, Optional[str]]:
        """Gate boot auto_start according to HA policy, trigger state, and manual pause flag."""
        if not svc or not getattr(svc, "ha_enabled", False):
            return True, None
        if not getattr(svc, "ha_desired_running", True):
            return False, "Service is paused manually by operator (ha_desired_running=False)"
        allowed, reason = self.can_service_start(svc)
        if not allowed:
            return False, reason
        return True, None

    def should_send_signal_email(self, svc: Any) -> bool:
        """For HA always_on services, send Signal Watchdog emails only from the ACTIVE node."""
        if not svc or not getattr(svc, "ha_enabled", False):
            return True
        policy = str(getattr(svc, "ha_policy", "master_only") or "master_only").lower()
        if policy == "always_on":
            return self.get_trigger_state(getattr(svc, "ha_trigger_key", None)) == "active"
        return True

    def evaluate_trigger_health(self, db: Any, trigger_key: str) -> Tuple[int, Dict[str, Any]]:
        """
        Passive HTTP healthcheck evaluator for GET /api/ha/health/{trigger_key}.
        Returns 404 when disabled/missing, 503 ONLY when a critical armed service hits terminal failure.
        Immune to Watchdog transient retries, STANDBY master_only stops, and Signal Watchdog / ZMQ.
        """
        try:
            from database.models import HATrigger, Service
        except ImportError:
            from backend.database.models import HATrigger, Service

        trig = db.query(HATrigger).filter(HATrigger.key == trigger_key).first()
        if not trig or not bool(getattr(trig, "health_enabled", False)):
            return 404, {"status": "disabled", "detail": f"Health endpoint disabled or trigger '{trigger_key}' not found"}

        critical_services = (
            db.query(Service)
            .filter(
                Service.ha_enabled == True,
                Service.ha_trigger_key == trigger_key,
                Service.ha_critical_for_health == True,
                Service.ha_desired_running == True,
            )
            .all()
        )

        pending_restarts = getattr(self.process_manager, "pending_restarts", {}) if self.process_manager else {}
        terminal_failures = getattr(self.process_manager, "terminal_failures", set()) if self.process_manager else set()

        failed_critical: List[Dict[str, Any]] = []
        for svc in critical_services:
            if svc.id in pending_restarts:
                continue
            is_terminal = (svc.status == "error") or (svc.id in terminal_failures)
            if is_terminal:
                failed_critical.append({"id": svc.id, "name": svc.name, "status": svc.status})

        rt_state = self.get_trigger_state(trigger_key)
        if failed_critical:
            return 503, {
                "status": "unhealthy",
                "trigger_key": trigger_key,
                "trigger_state": rt_state,
                "critical_services": len(critical_services),
                "failed_services": failed_critical,
            }

        return 200, {
            "status": "ok",
            "trigger_key": trigger_key,
            "trigger_state": rt_state,
            "critical_services": len(critical_services),
            "failed_services": [],
        }

    def get_kernel_advisor(self, db: Any) -> Dict[str, Any]:
        """Inspect net.ipv4.ip_nonlocal_bind and identify always_on services explicitly binding VIPs."""
        try:
            from database.models import HATrigger, Service
        except ImportError:
            from backend.database.models import HATrigger, Service

        nonlocal_bind = bool(is_ip_nonlocal_bind_enabled())
        ip_triggers = {
            normalize_ip_str(t.target_ip): t.key
            for t in db.query(HATrigger).filter(HATrigger.trigger_type == "ip_presence").all()
            if normalize_ip_str(t.target_ip)
        }

        always_on_vip_services: List[Dict[str, Any]] = []
        ha_services = (
            db.query(Service)
            .filter(Service.ha_enabled == True, Service.ha_policy == "always_on")
            .all()
        )
        for svc in ha_services:
            svc_ips = _extract_always_on_explicit_ips(svc)
            matched = [ip for ip in svc_ips if ip in ip_triggers]
            if matched:
                always_on_vip_services.append({
                    "id": svc.id,
                    "name": svc.name,
                    "trigger_key": svc.ha_trigger_key,
                    "vip_binds": matched,
                })

        needs_nonlocal_bind = len(always_on_vip_services) > 0
        level = "warning" if (needs_nonlocal_bind and not nonlocal_bind) else "ok"
        return {
            "ip_nonlocal_bind": nonlocal_bind,
            "needs_nonlocal_bind": needs_nonlocal_bind,
            "level": level,
            "always_on_vip_services": always_on_vip_services,
            "remediation_command": "sysctl -w net.ipv4.ip_nonlocal_bind=1",
            "persistent_hint": "echo 'net.ipv4.ip_nonlocal_bind = 1' > /etc/sysctl.d/99-ffmpeg-gui-ha.conf && sysctl --system",
        }

    def render_keepalived_template(
        self,
        trigger: Any,
        priority: int = 100,
        state: str = "BACKUP",
        virtual_router_id: int = 51,
        gui_port: int = 8000,
    ) -> str:
        """Render a read-only keepalived.conf snippet aligned with a local HATrigger."""
        safe_key = "".join(c if c.isalnum() or c == "_" else "_" for c in str(trigger.key)).upper()
        iface = (getattr(trigger, "interface_name", None) or "eth0").strip()
        vip = (getattr(trigger, "target_ip", None) or "<VIRTUAL_IP>/24").strip()
        clean_state = "MASTER" if str(state).upper() == "MASTER" else "BACKUP"
        health_url = f"http://127.0.0.1:{int(gui_port)}/api/ha/health/{trigger.key}"

        lines: List[str] = ["# Generated by ffmpeg-gui HA Kernel & Keepalived Advisor (read-only template)"]
        if getattr(trigger, "health_enabled", False):
            lines.extend([
                f"vrrp_script chk_ffmpeg_gui_{safe_key.lower()} {{",
                f'    script "curl -fsS --max-time 2 {health_url} >/dev/null"',
                "    interval 2",
                "    weight -20",
                "    fall 2",
                "    rise 2",
                "}",
                "",
            ])
        else:
            lines.extend([
                f"# Passive healthcheck disabled on trigger '{trigger.key}'.",
                f"# Enable 'health_enabled' if you want keepalived to track {health_url}",
                "",
            ])

        lines.extend([
            f"vrrp_instance VI_{safe_key} {{",
            f"    state {clean_state}",
            f"    interface {iface}",
            f"    virtual_router_id {int(virtual_router_id)}",
            f"    priority {int(priority)}",
            "    advert_int 1",
            "    authentication {",
            "        auth_type PASS",
            "        auth_pass CHANGE_ME_8C",
            "    }",
            "    virtual_ipaddress {",
            f"        {vip}",
            "    }",
        ])
        if getattr(trigger, "health_enabled", False):
            lines.extend([
                "    track_script {",
                f"        chk_ffmpeg_gui_{safe_key.lower()}",
                "    }",
            ])
        lines.append("}")
        return "\n".join(lines) + "\n"

    def get_all_trigger_statuses(self, db: Any) -> List[Dict[str, Any]]:
        """Return serialized HATriggers enriched with live FSM and linked services summary."""
        try:
            from database.models import HATrigger, Service
        except ImportError:
            from backend.database.models import HATrigger, Service

        triggers = db.query(HATrigger).order_by(HATrigger.id).all()
        ha_services = db.query(Service).filter(Service.ha_enabled == True).order_by(Service.id).all()
        svcs_by_key: Dict[str, List[Dict[str, Any]]] = {}
        for s in ha_services:
            if s.ha_trigger_key:
                svcs_by_key.setdefault(s.ha_trigger_key, []).append({
                    "id": s.id,
                    "name": s.name,
                    "service_type": s.service_type,
                    "ha_policy": s.ha_policy or "master_only",
                    "ha_desired_running": bool(getattr(s, "ha_desired_running", True)),
                    "ha_critical_for_health": bool(getattr(s, "ha_critical_for_health", False)),
                    "status": s.status,
                })

        coord = self._get_election_coordinator() if any(t.trigger_type == "cluster_election" for t in triggers) else None
        result: List[Dict[str, Any]] = []
        now_m = time.monotonic()
        for t in triggers:
            rt = self._runtime.get(t.key)
            committed = rt.committed_state if rt else (str(t.last_state or "standby").lower())
            runtime_state = rt.runtime_state if rt else committed
            is_flapping = bool(rt.is_flapping) if rt else False
            flap_win = max(1, int(t.flap_window_seconds or 300))
            flap_cnt = len([ts for ts in rt.transition_times if (now_m - ts) <= flap_win]) if rt else 0
            eff_hold = self._effective_hold_off(t, is_flapping)
            last_changed = (rt.last_changed_at if rt and rt.last_changed_at else t.last_changed_at)
            election_snap = None
            if t.trigger_type == "cluster_election" and coord is not None:
                election_snap = coord.get_election_snapshot(t.key)
                if election_snap is None:
                    eligible = coord.get_eligible_voter_peers(db, t)
                    n_v = 1 + len(eligible)
                    try:
                        from core.ha_election import compute_quorum_meta
                    except ImportError:
                        from backend.core.ha_election import compute_quorum_meta
                    q_req, q_warn = compute_quorum_meta(n_v)
                    election_snap = {
                        "trigger_key": t.key,
                        "epoch": 1,
                        "votes_granted": 0,
                        "quorum_required": q_req,
                        "voters_total": n_v,
                        "leader_node_id": None,
                        "lease_remaining_seconds": 0.0,
                        "quorum_warning": q_warn,
                        "peer_votes": [],
                    }
            result.append({
                "id": t.id,
                "key": t.key,
                "name": t.name,
                "trigger_type": t.trigger_type,
                "target_ip": t.target_ip,
                "interface_name": t.interface_name,
                "hold_off_seconds": int(t.hold_off_seconds or 0),
                "demote_grace_seconds": int(t.demote_grace_seconds or 0),
                "flap_window_seconds": int(t.flap_window_seconds or 300),
                "flap_threshold": int(t.flap_threshold or 4),
                "health_enabled": bool(t.health_enabled),
                "election_heartbeat_interval_seconds": int(getattr(t, "election_heartbeat_interval_seconds", 2) or 2),
                "election_lease_ttl_seconds": int(getattr(t, "election_lease_ttl_seconds", 10) or 10),
                "election_preempt": bool(getattr(t, "election_preempt", False)),
                "election_peer_ids": getattr(t, "election_peer_ids", None),
                "election": election_snap,
                "last_state": committed,
                "runtime_state": runtime_state,
                "is_flapping": is_flapping,
                "flap_count_in_window": flap_cnt,
                "effective_hold_off": eff_hold,
                "last_changed_at": last_changed.isoformat() + "Z" if last_changed else None,
                "linked_services": svcs_by_key.get(t.key, []),
            })
        return result

    def get_ssl_owner_state(self, db: Any) -> Dict[str, Any]:
        """Return configured ha_ssl_trigger_key and its local committed state ('active'|'standby'|None)."""
        try:
            from database.models import SystemSettings
        except ImportError:
            from backend.database.models import SystemSettings

        settings = db.query(SystemSettings).first()
        ssl_trigger_key = getattr(settings, "ha_ssl_trigger_key", None) if settings else None
        if not ssl_trigger_key:
            return {"ha_ssl_trigger_key": None, "state": None, "is_standby": False}
        state = self.get_trigger_state(ssl_trigger_key)
        return {
            "ha_ssl_trigger_key": ssl_trigger_key,
            "state": state,
            "is_standby": state != "active",
        }

    async def push_ssl_to_ha_peers(self, db_session: Any = None, force: bool = False) -> Dict[str, Any]:
        """Push active SSL certificate pair over encrypted P2P RPC to consenting HA peer nodes."""
        try:
            from services.cert_manager import CertificateManager
        except ImportError:
            from backend.services.cert_manager import CertificateManager

        cert_mgr = CertificateManager()
        pair = cert_mgr.read_cert_pair_pem()
        if not pair:
            return {
                "pushed": 0,
                "unchanged": 0,
                "failed": 0,
                "skipped": 0,
                "errors": ["No valid local SSL certificate pair"],
                "results": [],
            }

        cert_bytes, key_bytes = pair
        status = cert_mgr.get_cert_status()
        sha256 = cert_mgr.get_cert_fingerprint_sha256()

        def _push_with_db(db_obj: Any) -> Tuple[List[Dict[str, Any]], int, int, int, List[str]]:
            try:
                from sqlalchemy import or_
                from database.models import PeerRemoteNode
                from core.peer_manager import peer_manager
            except ImportError:
                from sqlalchemy import or_
                from backend.database.models import PeerRemoteNode
                from backend.core.peer_manager import peer_manager

            peers = (
                db_obj.query(PeerRemoteNode)
                .filter(
                    PeerRemoteNode.allow_ha_replication == True,
                    PeerRemoteNode.ha_ssl_sync_enabled == True,
                    or_(PeerRemoteNode.node_role == None, PeerRemoteNode.node_role != "voter_only"),
                )
                .order_by(PeerRemoteNode.id)
                .all()
            )
            peer_list = [{"id": p.id, "name": p.name} for p in peers]
            if not peer_list:
                return [], 0, 0, 0, []

            payload = {
                "action": "HA_SSL_SYNC",
                "fullchain_pem": cert_bytes.decode("utf-8"),
                "privkey_pem": key_bytes.decode("utf-8"),
                "sha256": sha256,
                "domain": status.get("domain"),
                "not_after": status.get("expires_at"),
                "source_mode": status.get("mode") or "custom",
                "force": bool(force),
            }

            results: List[Dict[str, Any]] = []
            errors: List[str] = []
            pushed = 0
            unchanged = 0
            failed = 0

            for peer_info in peer_list:
                ok, res, err = peer_manager._send_rpc_to_node(db_obj, peer_info["id"], payload)
                if not ok or not isinstance(res, dict):
                    failed += 1
                    msg = err or "RPC transport failure"
                    errors.append(f"{peer_info['name']}: {msg}")
                    results.append({"node_id": peer_info["id"], "name": peer_info["name"], "status": "error", "detail": msg})
                    continue

                rpc_status = str(res.get("status") or "").upper()
                if rpc_status == "INSTALLED":
                    pushed += 1
                    results.append({"node_id": peer_info["id"], "name": peer_info["name"], "status": "installed", "sha256": res.get("sha256")})
                elif rpc_status == "UNCHANGED":
                    unchanged += 1
                    results.append({"node_id": peer_info["id"], "name": peer_info["name"], "status": "unchanged", "sha256": res.get("sha256")})
                else:
                    failed += 1
                    detail = res.get("detail") or f"Unexpected status: {rpc_status}"
                    errors.append(f"{peer_info['name']}: {detail}")
                    results.append({"node_id": peer_info["id"], "name": peer_info["name"], "status": "error", "detail": detail})

            return results, pushed, unchanged, failed, errors

        if self.db_session_factory is not None:
            def _worker() -> Tuple[List[Dict[str, Any]], int, int, int, List[str]]:
                with self.db_session_factory() as thread_db:
                    return _push_with_db(thread_db)

            results, pushed, unchanged, failed, errors = await asyncio.to_thread(_worker)
        elif db_session is not None:
            results, pushed, unchanged, failed, errors = _push_with_db(db_session)
        else:
            return {"pushed": 0, "unchanged": 0, "failed": 0, "skipped": 0, "errors": ["No DB session available"], "results": []}

        if results:
            domain_label = status.get("domain") or "ssl"
            self._audit_event(
                action="HA_SSL_SYNC",
                target_type="ssl",
                target_id=str(domain_label),
                target_name=str(domain_label),
                summary=f"SSL distribution to {len(results)} HA peer(s): {pushed} installed, {unchanged} unchanged, {failed} failed",
                changes={"sha256": sha256, "pushed": pushed, "unchanged": unchanged, "failed": failed, "results": results},
            )

        return {
            "pushed": pushed,
            "unchanged": unchanged,
            "failed": failed,
            "skipped": 0,
            "sha256": sha256,
            "errors": errors,
            "results": results,
        }

    def _audit_event(
        self,
        action: str,
        target_type: str,
        target_id: str,
        target_name: str,
        summary: str,
        changes: Optional[Dict[str, Any]] = None,
    ) -> None:
        try:
            audit_logger.log(
                action=action,
                target_type=target_type,
                target_id=target_id,
                target_name=target_name,
                details=summary,
                structured_diff=changes,
                channel="system",
                username="ha-monitor",
            )
        except Exception as exc:
            logger.debug("HA audit_logger hook failed softly: %s", exc)


ha_manager = HAManager()
