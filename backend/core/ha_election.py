"""High Availability Phase HA-3A Internal Cluster Consensus Engine (`cluster_election`)."""

from collections import deque
from concurrent.futures import ThreadPoolExecutor
import datetime
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Deque, Dict, List, Optional, Set, Tuple

logger = logging.getLogger("ffmpeg_gui.ha_election")


def compute_quorum_meta(voters_total: int) -> Tuple[int, Optional[str]]:
    """Return strict majority quorum required and optional topology warning code."""
    n = max(1, int(voters_total))
    quorum = (n // 2) + 1
    if n < 2:
        return quorum, "SOLO_ELECTION_NODE"
    if n % 2 == 0:
        return quorum, "EVEN_QUORUM_NO_FAULT_TOLERANCE"
    return quorum, None


@dataclass
class VoterLease:
    trigger_key: str
    leader_node_id: str
    leader_weight: int
    epoch: int
    granted_mono: float
    ttl_seconds: float
    last_seen_superior_mono: Optional[float] = None
    last_seen_superior_node_id: Optional[str] = None
    last_seen_superior_weight: int = 0


@dataclass
class ElectionRuntimeState:
    trigger_key: str
    last_round_mono: float = 0.0
    last_raw_active: bool = False
    epoch: int = 1
    votes_granted: int = 0
    quorum_required: int = 1
    voters_total: int = 1
    leader_node_id: Optional[str] = None
    lease_remaining_seconds: float = 0.0
    quorum_warning: Optional[str] = None
    step_down_until_mono: float = 0.0
    split_backoff_until_mono: float = 0.0
    cold_start_yielded_once: bool = False
    preempt_requested_streak: int = 0
    was_active_leader: bool = False
    readiness_blocked_reason: Optional[str] = None
    leader_name: Optional[str] = None
    peer_votes: List[Dict[str, Any]] = field(default_factory=list)


def evaluate_trigger_local_readiness(db: Any, trigger_key: str) -> Tuple[bool, Optional[str]]:
    """Verify local node readiness for all HA master_only services linked to trigger_key."""
    if not hasattr(db, "query"):
        return True, None
    try:
        from database.models import Service, SoftwareBuild
        from core.ha_parity import resolve_service_build_id
    except ImportError:
        from backend.database.models import Service, SoftwareBuild
        from backend.core.ha_parity import resolve_service_build_id

    services = (
        db.query(Service)
        .filter(
            Service.ha_enabled == True,
            Service.ha_trigger_key == trigger_key,
            Service.ha_policy == "master_only",
        )
        .all()
    )
    if not services:
        return True, None

    for svc in services:
        if (getattr(svc, "ha_sync_state", None) or "synced") == "sync_error":
            return False, f"HA service '{svc.name}' is in sync_error"
        stype = (getattr(svc, "service_type", None) or "ffmpeg_stream").strip()
        if stype != "desktop":
            build_id = resolve_service_build_id(stype, None, getattr(svc, "config", None))
            if build_id is not None:
                build = db.query(SoftwareBuild).filter(SoftwareBuild.id == build_id).first()
                if (
                    not build
                    or (build.status or "") != "ready"
                    or (build.ha_sync_state or "synced") == "not_ready"
                ):
                    return (
                        False,
                        f"Required HA build '{build.name if build else build_id}' for service '{svc.name}' is not ready",
                    )
    return True, None


class HAElectionCoordinator:
    """Thread-safe quorum voter lease store + cluster_election round evaluator."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._voter_leases: Dict[str, VoterLease] = {}
        self._voter_events: Deque[Dict[str, Any]] = deque(maxlen=50)
        self._elections: Dict[str, ElectionRuntimeState] = {}
        self._known_peer_node_ids: Dict[int, str] = {}

    def _prune_expired_leases_locked(self, now_m: float) -> None:
        for k in list(self._voter_leases.keys()):
            lease = self._voter_leases[k]
            if (now_m - lease.granted_mono) >= lease.ttl_seconds:
                self._voter_leases.pop(k, None)
                self._record_voter_event_locked(
                    event="LEASE_EXPIRED",
                    trigger_key=k,
                    node_id=lease.leader_node_id,
                    epoch=lease.epoch,
                )

    def _record_voter_event_locked(
        self,
        event: str,
        trigger_key: str,
        node_id: Optional[str],
        epoch: int,
    ) -> None:
        self._voter_events.appendleft(
            {
                "timestamp": datetime.datetime.utcnow().isoformat() + "Z",
                "event": event,
                "trigger_key": trigger_key,
                "node_id": node_id,
                "epoch": epoch,
            }
        )

    def handle_vote_request(
        self,
        req: Dict[str, Any],
        local_node_id: str,
        local_role: str = "member",
        now_mono: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Evaluate an inbound HA_ELECTION_VOTE RPC against exclusive RAM lease state."""
        now_m = now_mono if now_mono is not None else time.monotonic()
        trigger_key = str(req.get("trigger_key") or "").strip()
        cand_id = str(req.get("candidate_node_id") or "").strip()
        cand_weight = max(1, int(req.get("candidate_weight") or 100))
        epoch = max(1, int(req.get("epoch") or 1))
        ttl = max(3.0, min(120.0, float(req.get("lease_ttl_seconds") or 10.0)))
        preempt = bool(req.get("preempt", False))

        if not trigger_key or not cand_id:
            return {
                "status": "ERROR",
                "trigger_key": trigger_key,
                "vote_granted": False,
                "reason": "MISSING_CANDIDATE_OR_TRIGGER",
                "voter_node_id": local_node_id,
                "voter_role": local_role,
            }

        with self._lock:
            self._prune_expired_leases_locked(now_m)
            lease = self._voter_leases.get(trigger_key)

            if lease is None:
                self._voter_leases[trigger_key] = VoterLease(
                    trigger_key=trigger_key,
                    leader_node_id=cand_id,
                    leader_weight=cand_weight,
                    epoch=epoch,
                    granted_mono=now_m,
                    ttl_seconds=ttl,
                )
                self._record_voter_event_locked("LEASE_ACQUIRED", trigger_key, cand_id, epoch)
                return {
                    "status": "OK",
                    "trigger_key": trigger_key,
                    "vote_granted": True,
                    "leader_node_id": cand_id,
                    "leader_weight": cand_weight,
                    "epoch": epoch,
                    "lease_remaining_seconds": round(ttl, 2),
                    "step_down_recommended": False,
                    "voter_node_id": local_node_id,
                    "voter_role": local_role,
                    "reason": "LEASE_ACQUIRED",
                }

            if lease.leader_node_id == cand_id:
                lease.granted_mono = now_m
                lease.ttl_seconds = ttl
                lease.leader_weight = cand_weight
                lease.epoch = max(lease.epoch, epoch)

                sup_fresh = (
                    lease.last_seen_superior_node_id is not None
                    and lease.last_seen_superior_mono is not None
                    and (now_m - lease.last_seen_superior_mono) <= lease.ttl_seconds
                )
                step_down_rec = bool(
                    preempt
                    and sup_fresh
                    and (lease.last_seen_superior_weight, lease.last_seen_superior_node_id)
                    > (lease.leader_weight, lease.leader_node_id)
                )
                return {
                    "status": "OK",
                    "trigger_key": trigger_key,
                    "vote_granted": True,
                    "leader_node_id": lease.leader_node_id,
                    "leader_weight": lease.leader_weight,
                    "epoch": lease.epoch,
                    "lease_remaining_seconds": round(ttl, 2),
                    "step_down_recommended": step_down_rec,
                    "voter_node_id": local_node_id,
                    "voter_role": local_role,
                    "reason": "LEASE_RENEWED",
                }

            # Lease currently held by another leader -> record superior contender if any, strictly deny vote
            if (cand_weight, cand_id) > (lease.leader_weight, lease.leader_node_id):
                lease.last_seen_superior_mono = now_m
                lease.last_seen_superior_node_id = cand_id
                lease.last_seen_superior_weight = cand_weight

            rem = max(0.0, lease.ttl_seconds - (now_m - lease.granted_mono))
            return {
                "status": "OK",
                "trigger_key": trigger_key,
                "vote_granted": False,
                "leader_node_id": lease.leader_node_id,
                "leader_weight": lease.leader_weight,
                "epoch": lease.epoch,
                "lease_remaining_seconds": round(rem, 2),
                "step_down_recommended": False,
                "voter_node_id": local_node_id,
                "voter_role": local_role,
                "reason": "LEASE_HELD_BY_OTHER",
            }

    def handle_stepdown_request(
        self,
        req: Dict[str, Any],
        now_mono: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Release active voter lease cleanly when the current leader explicitly steps down."""
        now_m = now_mono if now_mono is not None else time.monotonic()
        trigger_key = str(req.get("trigger_key") or "").strip()
        node_id = str(req.get("node_id") or "").strip()
        if not trigger_key or not node_id:
            return {"status": "ERROR", "released": False, "detail": "Missing trigger_key or node_id"}

        with self._lock:
            self._prune_expired_leases_locked(now_m)
            lease = self._voter_leases.get(trigger_key)
            if lease and lease.leader_node_id == node_id:
                self._voter_leases.pop(trigger_key, None)
                self._record_voter_event_locked("LEASE_STEPDOWN", trigger_key, node_id, lease.epoch)
                rt = self._elections.get(trigger_key)
                if rt is not None:
                    rt.split_backoff_until_mono = 0.0
                return {"status": "OK", "trigger_key": trigger_key, "released": True}
            return {"status": "OK", "trigger_key": trigger_key, "released": False}

    def get_voter_status(
        self,
        local_node_id: str,
        local_role: str = "member",
        now_mono: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Return active voter leases and recent failover ring-buffer events."""
        now_m = now_mono if now_mono is not None else time.monotonic()
        with self._lock:
            self._prune_expired_leases_locked(now_m)
            leases_out: Dict[str, Any] = {}
            for k, lease in self._voter_leases.items():
                rem = max(0.0, lease.ttl_seconds - (now_m - lease.granted_mono))
                leases_out[k] = {
                    "trigger_key": k,
                    "leader_node_id": lease.leader_node_id,
                    "leader_weight": lease.leader_weight,
                    "epoch": lease.epoch,
                    "ttl_seconds": lease.ttl_seconds,
                    "lease_remaining_seconds": round(rem, 2),
                }
            return {
                "status": "OK",
                "voter_node_id": local_node_id,
                "voter_role": local_role,
                "leases": leases_out,
                "recent_events": list(self._voter_events),
            }

    def get_eligible_voter_peers(self, db: Any, trig: Any) -> List[Any]:
        """Return PeerRemoteNode rows eligible to vote for a cluster_election trigger."""
        try:
            from database.models import PeerRemoteNode
            from core.peer_manager import is_election_voter_peer
        except ImportError:
            from backend.database.models import PeerRemoteNode
            from backend.core.peer_manager import is_election_voter_peer

        peers = db.query(PeerRemoteNode).order_by(PeerRemoteNode.id).all()
        eligible = [p for p in peers if is_election_voter_peer(p)]
        filter_ids = getattr(trig, "election_peer_ids", None)
        if isinstance(filter_ids, list) and len(filter_ids) > 0:
            allowed: Set[int] = set()
            for item in filter_ids:
                try:
                    allowed.add(int(item))
                except (TypeError, ValueError):
                    pass
            eligible = [p for p in eligible if p.id in allowed]
        return eligible

    def get_election_snapshot(self, key: str) -> Optional[Dict[str, Any]]:
        """Return serializable election runtime summary for one trigger key."""
        with self._lock:
            rt = self._elections.get(key)
            if not rt:
                return None
            return {
                "trigger_key": rt.trigger_key,
                "epoch": rt.epoch,
                "votes_granted": rt.votes_granted,
                "quorum_required": rt.quorum_required,
                "voters_total": rt.voters_total,
                "leader_node_id": rt.leader_node_id,
                "leader_name": rt.leader_name,
                "lease_remaining_seconds": round(rt.lease_remaining_seconds, 2),
                "quorum_warning": rt.quorum_warning,
                "readiness_blocked_reason": rt.readiness_blocked_reason,
                "peer_votes": list(rt.peer_votes),
            }

    def evaluate_trigger_election(
        self,
        db: Any,
        trig: Any,
        local_node_id: str,
        local_weight: int,
        committed_state: str,
        peer_manager: Any,
        audit_fn: Optional[Callable[..., None]] = None,
        rpc_sender: Optional[Callable[[Dict[str, Any], Dict[str, Any], float], Tuple[bool, Optional[Dict[str, Any]], Optional[str]]]] = None,
        now_mono: Optional[float] = None,
        now_utc: Optional[datetime.datetime] = None,
        local_node_name: Optional[str] = None,
    ) -> Tuple[bool, bool]:
        """
        Evaluate one tick for a cluster_election trigger.
        Returns (raw_active, trigger_preempt_stepdown).
        """
        now_m = now_mono if now_mono is not None else time.monotonic()
        utc_now = now_utc if now_utc is not None else datetime.datetime.utcnow()

        key = trig.key
        hb_interval = max(1, min(10, int(getattr(trig, "election_heartbeat_interval_seconds", 2) or 2)))
        lease_ttl = max(6, min(60, int(getattr(trig, "election_lease_ttl_seconds", 10) or 10)))
        preempt = bool(getattr(trig, "election_preempt", False))
        is_currently_active = str(committed_state or "standby").lower() == "active"

        with self._lock:
            rt = self._elections.get(key)
            if rt is None:
                rt = ElectionRuntimeState(trigger_key=key)
                self._elections[key] = rt

            if now_m < rt.step_down_until_mono:
                rt.last_raw_active = False
                rt.votes_granted = 0
                rt.was_active_leader = False
                return False, False

            if now_m < rt.split_backoff_until_mono:
                self._prune_expired_leases_locked(now_m)
                lease_now = self._voter_leases.get(key)
                rt.last_raw_active = False
                rt.votes_granted = 0
                rt.was_active_leader = False
                if lease_now and lease_now.leader_node_id != local_node_id:
                    rt.leader_node_id = lease_now.leader_node_id
                return False, False

            if rt.last_round_mono > 0.0 and (now_m - rt.last_round_mono) < hb_interval:
                return rt.last_raw_active, False

        eligible_peers = self.get_eligible_voter_peers(db, trig)
        voters_total = 1 + len(eligible_peers)
        quorum_req, quorum_warning = compute_quorum_meta(voters_total)

        is_ready, blocked_reason = evaluate_trigger_local_readiness(db, key)
        if not is_ready:
            with self._lock:
                self._prune_expired_leases_locked(now_m)
                cur_local_lease = self._voter_leases.get(key)
                if cur_local_lease and cur_local_lease.leader_node_id == local_node_id:
                    self._voter_leases.pop(key, None)
                    self._record_voter_event_locked("SELF_LEASE_RELEASED_NOT_READY", key, local_node_id, rt.epoch)
                prev_reason = rt.readiness_blocked_reason
                rt.last_round_mono = now_m
                rt.voters_total = voters_total
                rt.quorum_required = quorum_req
                rt.quorum_warning = quorum_warning
                rt.votes_granted = 0
                rt.last_raw_active = False
                rt.readiness_blocked_reason = blocked_reason
                if not is_currently_active:
                    rt.was_active_leader = False
                should_log = prev_reason != blocked_reason
            if should_log and audit_fn:
                audit_fn(
                    action="HA_ELECTION_CANDIDACY_BLOCKED",
                    target_type="system",
                    target_id=key,
                    target_name=trig.name,
                    summary=f"Node skipped candidacy for '{key}': {blocked_reason}.",
                    changes={"reason": blocked_reason, "local_node_id": local_node_id},
                )
            return False, is_currently_active

        with self._lock:
            rt.readiness_blocked_reason = None
        try:
            safe_local_weight = max(1, int(local_weight if local_weight is not None else 100))
        except (TypeError, ValueError):
            safe_local_weight = 100

        peer_snapshots = [
            {
                "id": p.id,
                "name": p.name,
                "base_url": p.base_url,
                "token_id": p.token_id,
                "secret_key": p.secret_key,
                "ha_weight": int(getattr(p, "ha_weight", 100) or 100),
                "node_role": str(getattr(p, "node_role", "member") or "member").lower(),
                "status": str(getattr(p, "status", "offline") or "offline").lower(),
                "last_seen": getattr(p, "last_seen", None),
                "ha_node_id": self._known_peer_node_ids.get(p.id, ""),
            }
            for p in eligible_peers
        ]

        # Check active local voter lease before contesting
        with self._lock:
            self._prune_expired_leases_locked(now_m)
            rt.voters_total = voters_total
            rt.quorum_required = quorum_req
            rt.quorum_warning = quorum_warning
            existing_local_lease = self._voter_leases.get(key)
            known_leader = existing_local_lease.leader_node_id if existing_local_lease else rt.leader_node_id
            cold_yielded = rt.cold_start_yielded_once
            next_epoch = max(rt.epoch, existing_local_lease.epoch if existing_local_lease else 1)

        # Cold-start tie-breaker yield: let strictly higher-priority live member win first cycle cleanly
        if not is_currently_active and not known_leader and not cold_yielded:
            superior_live = False
            for ps in peer_snapshots:
                if ps["node_role"] == "voter_only":
                    continue
                seen_recent = (
                    ps["last_seen"] is not None
                    and (utc_now - ps["last_seen"]).total_seconds() <= float(lease_ttl)
                ) or ps["status"] == "online"
                if not seen_recent:
                    continue
                peer_rank = (ps["ha_weight"], ps["ha_node_id"])
                local_rank = (safe_local_weight, local_node_id)
                if ps["ha_weight"] > safe_local_weight or (
                    ps["ha_weight"] == safe_local_weight and ps["ha_node_id"] and peer_rank > local_rank
                ):
                    superior_live = True
                    break
            if superior_live:
                with self._lock:
                    rt.cold_start_yielded_once = True
                    rt.last_round_mono = now_m
                    rt.voters_total = voters_total
                    rt.quorum_required = quorum_req
                    rt.quorum_warning = quorum_warning
                    rt.last_raw_active = False
                return False, False

        # Candidate votes locally + across all eligible peers
        vote_req = {
            "trigger_key": key,
            "candidate_node_id": local_node_id,
            "candidate_weight": safe_local_weight,
            "candidate_state": "active" if is_currently_active else "promoting",
            "epoch": next_epoch,
            "lease_ttl_seconds": lease_ttl,
            "preempt": preempt,
        }
        if local_node_name:
            vote_req["candidate_name"] = local_node_name

        local_vote = self.handle_vote_request(vote_req, local_node_id=local_node_id, local_role="member", now_mono=now_m)
        votes_granted = 1 if local_vote.get("vote_granted") else 0
        local_leader = local_vote.get("leader_node_id")
        observed_leader = local_leader if (local_leader and local_leader != local_node_id) else None
        min_remaining = float(local_vote.get("lease_remaining_seconds") or 0.0) if local_vote.get("vote_granted") else 0.0
        preempt_votes = 1 if (local_vote.get("vote_granted") and local_vote.get("step_down_recommended")) else 0
        granted_remote_peers: List[Dict[str, Any]] = []
        superior_rival_denied = False

        peer_vote_records: List[Dict[str, Any]] = [
            {
                "peer_id": None,
                "name": "local",
                "node_role": "member",
                "vote_granted": bool(local_vote.get("vote_granted")),
                "reason": local_vote.get("reason"),
            }
        ]

        if peer_snapshots:
            rpc_timeout = min(2.0, max(0.8, hb_interval * 0.75))

            def _default_send(ps: Dict[str, Any], payload: Dict[str, Any], tout: float):
                return peer_manager._send_encrypted_rpc_direct(
                    ps["base_url"],
                    ps["token_id"],
                    ps["secret_key"],
                    {"action": "HA_ELECTION_VOTE", **payload},
                    timeout=tout,
                )

            sender = rpc_sender or _default_send
            with ThreadPoolExecutor(max_workers=min(8, len(peer_snapshots))) as pool:
                futs = [(ps, pool.submit(sender, ps, dict(vote_req), rpc_timeout)) for ps in peer_snapshots]
                for ps, fut in futs:
                    try:
                        ok_send, res, err = fut.result()
                    except Exception as exc:
                        ok_send, res, err = False, None, str(exc)

                    if ok_send and isinstance(res, dict) and res.get("status") == "OK":
                        granted = bool(res.get("vote_granted"))
                        voter_nid = res.get("voter_node_id")
                        if voter_nid:
                            self._known_peer_node_ids[ps["id"]] = str(voter_nid)
                        if granted:
                            votes_granted += 1
                            granted_remote_peers.append(ps)
                            rem_p = float(res.get("lease_remaining_seconds") or 0.0)
                            min_remaining = min(min_remaining, rem_p) if min_remaining > 0 else rem_p
                            if res.get("step_down_recommended"):
                                preempt_votes += 1
                        else:
                            res_leader = res.get("leader_node_id")
                            if res_leader and res_leader != local_node_id and not observed_leader:
                                observed_leader = res_leader
                            if res.get("reason") == "LEASE_HELD_BY_OTHER":
                                rival_weight = int(res.get("leader_weight") or ps["ha_weight"] or 100)
                                rival_id = str(res_leader or voter_nid or "")
                                if (rival_weight, rival_id) > (safe_local_weight, local_node_id):
                                    superior_rival_denied = True
                        peer_vote_records.append(
                            {
                                "peer_id": ps["id"],
                                "name": ps["name"],
                                "node_role": ps["node_role"],
                                "vote_granted": granted,
                                "reason": res.get("reason"),
                                "leader_node_id": res.get("leader_node_id"),
                            }
                        )
                    else:
                        peer_vote_records.append(
                            {
                                "peer_id": ps["id"],
                                "name": ps["name"],
                                "node_role": ps["node_role"],
                                "vote_granted": False,
                                "reason": "OFFLINE",
                                "error": err,
                            }
                        )

        has_quorum = votes_granted >= quorum_req
        trigger_preempt_stepdown = bool(
            preempt and is_currently_active and has_quorum and preempt_votes >= quorum_req
        )

        if not has_quorum and granted_remote_peers and rpc_sender is None:
            for g_ps in granted_remote_peers:
                try:
                    peer_manager._send_encrypted_rpc_direct(
                        g_ps["base_url"],
                        g_ps["token_id"],
                        g_ps["secret_key"],
                        {
                            "action": "HA_ELECTION_STEPDOWN",
                            "trigger_key": key,
                            "node_id": local_node_id,
                            "epoch": next_epoch,
                            "reason": "no_quorum",
                        },
                        timeout=1.0,
                    )
                except Exception:
                    pass

        with self._lock:
            if has_quorum:
                rt.split_backoff_until_mono = 0.0
            else:
                cur_local_lease = self._voter_leases.get(key)
                if cur_local_lease and cur_local_lease.leader_node_id == local_node_id:
                    self._voter_leases.pop(key, None)
                    self._record_voter_event_locked("SELF_LEASE_RELEASED_NO_QUORUM", key, local_node_id, next_epoch)
                if superior_rival_denied and not is_currently_active and bool(local_vote.get("vote_granted")):
                    rt.split_backoff_until_mono = now_m + max(2.0, float(hb_interval) * 2.0)

            rt.last_round_mono = now_m
            rt.voters_total = voters_total
            rt.quorum_required = quorum_req
            rt.quorum_warning = quorum_warning
            rt.votes_granted = votes_granted
            rt.peer_votes = peer_vote_records
            rt.leader_node_id = local_node_id if has_quorum else observed_leader
            if has_quorum:
                rt.leader_name = local_node_name or local_node_id
            elif observed_leader:
                resolved_name: Optional[str] = None
                for ps in peer_snapshots:
                    if ps.get("ha_node_id") and ps["ha_node_id"] == observed_leader:
                        resolved_name = ps.get("name")
                        break
                if not resolved_name:
                    for pv in peer_vote_records:
                        if (
                            pv.get("node_role") != "voter_only"
                            and pv.get("leader_node_id") == observed_leader
                            and pv.get("name")
                            and pv.get("name") != "local"
                        ):
                            resolved_name = pv.get("name")
                            break
                rt.leader_name = resolved_name
            else:
                rt.leader_name = None
            rt.lease_remaining_seconds = min_remaining if has_quorum else 0.0
            rt.last_raw_active = has_quorum

            was_leader = rt.was_active_leader
            if has_quorum and not was_leader:
                rt.was_active_leader = True
                rt.cold_start_yielded_once = False
                if audit_fn:
                    audit_fn(
                        action="HA_ELECTION_WON",
                        target_type="system",
                        target_id=key,
                        target_name=trig.name,
                        summary=f"Cluster election trigger '{key}' won quorum ({votes_granted}/{voters_total}, required={quorum_req}).",
                        changes={
                            "votes_granted": votes_granted,
                            "voters_total": voters_total,
                            "quorum_required": quorum_req,
                            "epoch": rt.epoch,
                        },
                    )
            elif not has_quorum and was_leader:
                rt.was_active_leader = False
                rt.epoch += 1
                if audit_fn:
                    audit_fn(
                        action="HA_ELECTION_LOST_QUORUM",
                        target_type="system",
                        target_id=key,
                        target_name=trig.name,
                        summary=f"Cluster election trigger '{key}' lost quorum ({votes_granted}/{voters_total}, required={quorum_req}) — self-fencing to STANDBY.",
                        changes={
                            "votes_granted": votes_granted,
                            "voters_total": voters_total,
                            "quorum_required": quorum_req,
                            "observed_leader": observed_leader,
                        },
                    )

        return has_quorum, trigger_preempt_stepdown

    def initiate_step_down(
        self,
        db: Any,
        trig: Any,
        local_node_id: str,
        peer_manager: Any,
        reason: str = "manual",
        actor: str = "ha-monitor",
        audit_fn: Optional[Callable[..., None]] = None,
        rpc_sender: Optional[Callable[[Dict[str, Any], Dict[str, Any], float], Tuple[bool, Optional[Dict[str, Any]], Optional[str]]]] = None,
        now_mono: Optional[float] = None,
        local_node_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Broadcast HA_ELECTION_STEPDOWN and enter cooldown so a clean peer assumes leadership."""
        now_m = now_mono if now_mono is not None else time.monotonic()
        key = trig.key
        lease_ttl = max(6, min(60, int(getattr(trig, "election_lease_ttl_seconds", 10) or 10)))

        with self._lock:
            rt = self._elections.setdefault(key, ElectionRuntimeState(trigger_key=key))
            rt.step_down_until_mono = now_m + float(lease_ttl) + 2.0
            rt.split_backoff_until_mono = 0.0
            rt.last_raw_active = False
            rt.was_active_leader = False
            epoch = rt.epoch
            rt.epoch += 1

        stepdown_payload = {
            "trigger_key": key,
            "node_id": local_node_id,
            "epoch": epoch,
            "reason": reason,
        }
        if local_node_name:
            stepdown_payload["node_name"] = local_node_name
        self.handle_stepdown_request(stepdown_payload, now_mono=now_m)

        eligible_peers = self.get_eligible_voter_peers(db, trig)
        peer_outcomes: List[Dict[str, Any]] = []
        for p in eligible_peers:
            ps = {
                "id": p.id,
                "name": p.name,
                "base_url": p.base_url,
                "token_id": p.token_id,
                "secret_key": p.secret_key,
            }
            if rpc_sender:
                ok, res, err = rpc_sender(ps, dict(stepdown_payload), 2.0)
            else:
                ok, res, err = peer_manager._send_encrypted_rpc_direct(
                    p.base_url,
                    p.token_id,
                    p.secret_key,
                    {"action": "HA_ELECTION_STEPDOWN", **stepdown_payload},
                    timeout=2.0,
                )
            peer_outcomes.append(
                {
                    "peer_id": p.id,
                    "peer_name": p.name,
                    "released": bool(ok and isinstance(res, dict) and res.get("released")),
                    "ok": bool(ok),
                    "error": err,
                }
            )

        action_name = "HA_ELECTION_PREEMPTED" if reason == "preempt" else "HA_ELECTION_STEPDOWN"
        if audit_fn:
            audit_fn(
                action=action_name,
                target_type="system",
                target_id=key,
                target_name=trig.name,
                summary=f"Leader node stepped down cluster election trigger '{key}' ({reason}, actor={actor}).",
                changes={"reason": reason, "actor": actor, "epoch": epoch, "peers": peer_outcomes},
            )

        return {
            "status": "OK",
            "trigger_key": key,
            "reason": reason,
            "cooldown_seconds": lease_ttl + 2,
            "peers": peer_outcomes,
        }


ha_election_coordinator = HAElectionCoordinator()
