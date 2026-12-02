import datetime
import math
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from utils.datetime_utils import format_utc_iso

FLAPPING_WINDOW_SECONDS = 600
FLAPPING_THRESHOLD = 3
SIGNAL_RESTART_BACKOFF_STEPS = (15, 30, 60, 120)
SIGNAL_HEALTHY_RESET_SECONDS = 180
VALID_SENSORS = ("process", "silence", "black", "freeze")


def _new_process_state() -> Dict[str, Any]:
    return {
        "counters": {sensor: 0 for sensor in VALID_SENSORS},
        "recent_restart_timestamps": [],
        "consecutive_signal_restarts": 0,
        "last_signal_restart_at": None,
        "last_trip": None,
    }


def _zeroed_snapshot() -> Dict[str, Any]:
    return {
        "counters": {sensor: 0 for sensor in VALID_SENSORS},
        "total_trips": 0,
        "recent_restarts": 0,
        "window_minutes": int(FLAPPING_WINDOW_SECONDS // 60),
        "is_flapping": False,
        "flapping_threshold": FLAPPING_THRESHOLD,
        "consecutive_signal_restarts": 0,
        "signal_restart_backoff_seconds": 0,
        "last_trip": None,
    }


class WatchdogTelemetryTracker:
    """
    Thread-safe in-memory tracker for Watchdog trip counters per sensor,
    sliding-window flapping detection, and Signal Watchdog restart backoff.
    Session state survives automatic restarts (is_restart=True) and clears on manual start/stop/reset.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._states: Dict[int, Dict[str, Any]] = {}

    @staticmethod
    def _prune_window(st: Dict[str, Any], now_ts: float) -> None:
        cutoff = now_ts - FLAPPING_WINDOW_SECONDS
        st["recent_restart_timestamps"] = [
            ts for ts in st["recent_restart_timestamps"] if ts >= cutoff
        ]

    @staticmethod
    def _compute_backoff_unlocked(st: Dict[str, Any], now_ts: float) -> Tuple[bool, int]:
        consecutive = int(st.get("consecutive_signal_restarts", 0) or 0)
        last_at = st.get("last_signal_restart_at")
        if consecutive <= 0 or last_at is None:
            return True, 0
        step_idx = min(consecutive - 1, len(SIGNAL_RESTART_BACKOFF_STEPS) - 1)
        required = SIGNAL_RESTART_BACKOFF_STEPS[step_idx]
        elapsed = now_ts - float(last_at)
        if elapsed >= required:
            return True, 0
        return False, max(1, int(math.ceil(required - elapsed)))

    @staticmethod
    def _format_ts_iso(now_ts: float) -> str:
        dt_utc = datetime.datetime.fromtimestamp(now_ts, tz=datetime.timezone.utc).replace(tzinfo=None)
        return format_utc_iso(dt_utc)

    def _build_snapshot_unlocked(self, st: Dict[str, Any], now_ts: float) -> Dict[str, Any]:
        self._prune_window(st, now_ts)
        counters = {s: int(st["counters"].get(s, 0) or 0) for s in VALID_SENSORS}
        recent_restarts = len(st["recent_restart_timestamps"])
        _, remaining_backoff = self._compute_backoff_unlocked(st, now_ts)
        last_trip = dict(st["last_trip"]) if isinstance(st.get("last_trip"), dict) else None
        if last_trip and isinstance(last_trip.get("sensors"), list):
            last_trip["sensors"] = list(last_trip["sensors"])
        return {
            "counters": counters,
            "total_trips": sum(counters.values()),
            "recent_restarts": recent_restarts,
            "window_minutes": int(FLAPPING_WINDOW_SECONDS // 60),
            "is_flapping": recent_restarts >= FLAPPING_THRESHOLD,
            "flapping_threshold": FLAPPING_THRESHOLD,
            "consecutive_signal_restarts": int(st.get("consecutive_signal_restarts", 0) or 0),
            "signal_restart_backoff_seconds": remaining_backoff,
            "last_trip": last_trip,
        }

    def record_process_restart(self, process_id: int, now_ts: Optional[float] = None) -> Dict[str, Any]:
        ts = time.time() if now_ts is None else float(now_ts)
        with self._lock:
            st = self._states.setdefault(process_id, _new_process_state())
            st["counters"]["process"] += 1
            st["recent_restart_timestamps"].append(ts)
            st["last_trip"] = {
                "sensor": "process",
                "sensors": ["process"],
                "reaction": "process_restart",
                "at": self._format_ts_iso(ts),
            }
            return self._build_snapshot_unlocked(st, ts)

    def record_signal_trip(
        self,
        process_id: int,
        tripped_sensors: List[str],
        reaction_mode: str,
        restarted: bool = False,
        now_ts: Optional[float] = None,
    ) -> Dict[str, Any]:
        ts = time.time() if now_ts is None else float(now_ts)
        valid_tripped = [s for s in (tripped_sensors or []) if s in VALID_SENSORS and s != "process"]
        with self._lock:
            st = self._states.setdefault(process_id, _new_process_state())
            for sensor in valid_tripped:
                st["counters"][sensor] += 1
            if valid_tripped:
                st["last_trip"] = {
                    "sensor": valid_tripped[0],
                    "sensors": list(valid_tripped),
                    "reaction": reaction_mode,
                    "at": self._format_ts_iso(ts),
                }
            if restarted:
                st["recent_restart_timestamps"].append(ts)
                st["consecutive_signal_restarts"] += 1
                st["last_signal_restart_at"] = ts
            return self._build_snapshot_unlocked(st, ts)

    def record_signal_restart_only(
        self,
        process_id: int,
        tripped_sensors: List[str],
        reaction_mode: str = "restart_self",
        now_ts: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Record a delayed signal-triggered restart after backoff cooldown without double-counting sensor trips."""
        ts = time.time() if now_ts is None else float(now_ts)
        valid_tripped = [s for s in (tripped_sensors or []) if s in VALID_SENSORS and s != "process"]
        with self._lock:
            st = self._states.setdefault(process_id, _new_process_state())
            st["recent_restart_timestamps"].append(ts)
            st["consecutive_signal_restarts"] += 1
            st["last_signal_restart_at"] = ts
            if valid_tripped:
                st["last_trip"] = {
                    "sensor": valid_tripped[0],
                    "sensors": list(valid_tripped),
                    "reaction": reaction_mode,
                    "at": self._format_ts_iso(ts),
                }
            return self._build_snapshot_unlocked(st, ts)

    def can_trigger_signal_restart(
        self, process_id: int, now_ts: Optional[float] = None
    ) -> Tuple[bool, int]:
        ts = time.time() if now_ts is None else float(now_ts)
        with self._lock:
            st = self._states.get(process_id)
            if not st:
                return True, 0
            return self._compute_backoff_unlocked(st, ts)

    def mark_signal_healthy(self, process_id: int, now_ts: Optional[float] = None) -> None:
        with self._lock:
            st = self._states.get(process_id)
            if not st:
                return
            st["consecutive_signal_restarts"] = 0
            st["last_signal_restart_at"] = None

    def reset(self, process_id: int) -> Dict[str, Any]:
        with self._lock:
            self._states.pop(process_id, None)
            return _zeroed_snapshot()

    def get_snapshot(self, process_id: int, now_ts: Optional[float] = None) -> Dict[str, Any]:
        ts = time.time() if now_ts is None else float(now_ts)
        with self._lock:
            st = self._states.get(process_id)
            if not st:
                return _zeroed_snapshot()
            return self._build_snapshot_unlocked(st, ts)
