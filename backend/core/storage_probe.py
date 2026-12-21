"""Non-blocking filesystem storage probe with per-path timeout and circuit breaker.

Prevents hung or offline network mounts (e.g., NFS ``hard`` mounts entering kernel
``D`` state) from freezing the FastAPI asyncio event loop, CloudHub reverse tunnel,
scheduler, or exhausting thread pools.
"""

import asyncio
import logging
import os
import shutil
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional

logger = logging.getLogger("ffmpeg_gui.storage_probe")


@dataclass(frozen=True)
class StorageProbeResult:
    """Immutable snapshot returned by a bounded storage probe."""

    path: str
    exists: bool
    is_dir: bool
    total: int = 0
    used: int = 0
    free: int = 0
    percent: float = 0.0
    is_writable: bool = False
    write_error: Optional[str] = None
    timed_out: bool = False
    circuit_open: bool = False
    ok: bool = False

    def to_disk_stats(self) -> Dict[str, Any]:
        return {
            "total": self.total,
            "used": self.used,
            "free": self.free,
            "percent": self.percent,
        }


@dataclass
class _ProbeSlot:
    in_flight: bool = False
    done_event: Optional[threading.Event] = None
    last_result: Optional[StorageProbeResult] = None
    last_ok_mono: float = 0.0
    consecutive_timeouts: int = 0
    circuit_open_until_mono: float = 0.0


def _default_raw_probe(norm_path: str, ensure_dir: bool) -> StorageProbeResult:
    """Execute blocking filesystem checks inside an isolated daemon worker thread."""
    try:
        if ensure_dir and not os.path.exists(norm_path):
            try:
                os.makedirs(norm_path, exist_ok=True)
            except OSError:
                pass
        exists = os.path.exists(norm_path)
        is_dir = os.path.isdir(norm_path) if exists else False
        if not exists:
            return StorageProbeResult(
                path=norm_path,
                exists=False,
                is_dir=False,
                is_writable=False,
                write_error="Path does not exist",
                ok=False,
            )
        usage = shutil.disk_usage(norm_path)
        total = int(usage.total)
        used = int(usage.used)
        free = int(usage.free)
        percent = round((used / total) * 100, 2) if total > 0 else 0.0
        is_writable = bool(os.access(norm_path, os.W_OK))
        write_error = None if is_writable else "Permission denied"
        return StorageProbeResult(
            path=norm_path,
            exists=True,
            is_dir=is_dir,
            total=total,
            used=used,
            free=free,
            percent=percent,
            is_writable=is_writable,
            write_error=write_error,
            ok=True,
        )
    except (FileNotFoundError, PermissionError, OSError) as exc:
        return StorageProbeResult(
            path=norm_path,
            exists=False,
            is_dir=False,
            is_writable=False,
            write_error=str(exc),
            ok=False,
        )


def _normalize_path(path: str) -> str:
    """Normalize path without touching the filesystem (never calls realpath/lstat)."""
    return os.path.abspath(path)


class StorageProbeManager:
    """Thread-safe bounded probe coordinator with at most one worker thread per path."""

    def __init__(
        self,
        default_timeout: float = 2.0,
        base_cooldown: float = 15.0,
        max_cooldown: float = 60.0,
        cache_ttl: float = 1.5,
        probe_fn: Optional[Callable[[str, bool], StorageProbeResult]] = None,
    ) -> None:
        self.default_timeout = float(default_timeout)
        self.base_cooldown = float(base_cooldown)
        self.max_cooldown = float(max_cooldown)
        self.cache_ttl = float(cache_ttl)
        self._probe_fn = probe_fn or _default_raw_probe
        self._lock = threading.Lock()
        self._slots: Dict[str, _ProbeSlot] = {}

    def reset(self) -> None:
        with self._lock:
            self._slots.clear()

    def is_circuit_open(self, path: str) -> bool:
        if not path:
            return False
        norm = _normalize_path(path)
        now_m = time.monotonic()
        with self._lock:
            slot = self._slots.get(norm)
            if not slot:
                return False
            return bool(slot.in_flight or now_m < slot.circuit_open_until_mono)

    def _fast_path_locked(
        self,
        norm: str,
        use_cache: bool,
        now_m: float,
    ) -> tuple[_ProbeSlot, Optional[StorageProbeResult]]:
        slot = self._slots.get(norm)
        if slot is None:
            slot = _ProbeSlot()
            self._slots[norm] = slot
            return slot, None

        if slot.in_flight:
            return slot, StorageProbeResult(
                path=norm,
                exists=False,
                is_dir=False,
                is_writable=False,
                write_error="Storage mount unresponsive (I/O in progress / timed out)",
                timed_out=True,
                circuit_open=True,
                ok=False,
            )

        if now_m < slot.circuit_open_until_mono:
            return slot, StorageProbeResult(
                path=norm,
                exists=False,
                is_dir=False,
                is_writable=False,
                write_error="Storage mount circuit open (temporarily bypassed after timeout)",
                timed_out=True,
                circuit_open=True,
                ok=False,
            )

        if (
            use_cache
            and slot.last_result is not None
            and slot.last_result.ok
            and (now_m - slot.last_ok_mono) < self.cache_ttl
        ):
            return slot, slot.last_result

        return slot, None

    def _record_completion(self, slot: _ProbeSlot, norm: str, res: StorageProbeResult) -> None:
        with self._lock:
            was_open = slot.consecutive_timeouts > 0
            slot.last_result = res
            slot.in_flight = False
            slot.done_event = None
            if res.ok:
                slot.consecutive_timeouts = 0
                slot.circuit_open_until_mono = 0.0
                slot.last_ok_mono = time.monotonic()
                if was_open:
                    logger.info("Storage probe circuit closed (mount recovered): %s", norm)
            else:
                slot.consecutive_timeouts = 0
                slot.circuit_open_until_mono = 0.0

    def _record_timeout(self, slot: _ProbeSlot, norm: str, eff_timeout: float) -> StorageProbeResult:
        with self._lock:
            slot.consecutive_timeouts += 1
            cooldown = min(self.max_cooldown, self.base_cooldown * slot.consecutive_timeouts)
            slot.circuit_open_until_mono = time.monotonic() + cooldown
            count = slot.consecutive_timeouts
        logger.warning(
            "Storage probe timed out after %.1fs for '%s' (consecutive=%d, circuit open %.0fs).",
            eff_timeout,
            norm,
            count,
            cooldown,
        )
        return StorageProbeResult(
            path=norm,
            exists=False,
            is_dir=False,
            is_writable=False,
            write_error=f"Storage mount unresponsive (timed out after {eff_timeout:.1f}s)",
            timed_out=True,
            circuit_open=True,
            ok=False,
        )

    def _run_worker(
        self,
        slot: _ProbeSlot,
        norm: str,
        ensure_dir: bool,
        ev: Optional[threading.Event] = None,
        loop: Optional[asyncio.AbstractEventLoop] = None,
        fut: Optional[asyncio.Future] = None,
    ) -> None:
        try:
            res = self._probe_fn(norm, ensure_dir)
        except Exception as exc:
            res = StorageProbeResult(
                path=norm,
                exists=False,
                is_dir=False,
                is_writable=False,
                write_error=str(exc),
                ok=False,
            )
        self._record_completion(slot, norm, res)
        if ev is not None:
            ev.set()
        if loop is not None and fut is not None and not loop.is_closed():
            def _resolve() -> None:
                if not fut.done():
                    fut.set_result(res)

            try:
                loop.call_soon_threadsafe(_resolve)
            except RuntimeError:
                pass

    def probe_sync(
        self,
        path: str,
        timeout: Optional[float] = None,
        ensure_dir: bool = False,
        use_cache: bool = True,
    ) -> StorageProbeResult:
        if not path:
            return StorageProbeResult(
                path="",
                exists=False,
                is_dir=False,
                is_writable=False,
                write_error="Storage path is empty",
                ok=False,
            )
        norm = _normalize_path(path)
        eff_timeout = self.default_timeout if timeout is None else max(0.05, float(timeout))
        now_m = time.monotonic()

        with self._lock:
            slot, cached_or_open = self._fast_path_locked(norm, use_cache, now_m)
            if cached_or_open is not None:
                return cached_or_open
            slot.in_flight = True
            ev = threading.Event()
            slot.done_event = ev

        worker = threading.Thread(
            target=self._run_worker,
            args=(slot, norm, ensure_dir, ev, None, None),
            name=f"storage-probe-{os.path.basename(norm) or 'root'}",
            daemon=True,
        )
        worker.start()

        if ev.wait(timeout=eff_timeout):
            with self._lock:
                if slot.last_result is not None:
                    return slot.last_result
        return self._record_timeout(slot, norm, eff_timeout)

    async def probe_async(
        self,
        path: str,
        timeout: Optional[float] = None,
        ensure_dir: bool = False,
        use_cache: bool = True,
    ) -> StorageProbeResult:
        if not path:
            return StorageProbeResult(
                path="",
                exists=False,
                is_dir=False,
                is_writable=False,
                write_error="Storage path is empty",
                ok=False,
            )
        norm = _normalize_path(path)
        eff_timeout = self.default_timeout if timeout is None else max(0.05, float(timeout))
        now_m = time.monotonic()
        loop = asyncio.get_running_loop()

        with self._lock:
            slot, cached_or_open = self._fast_path_locked(norm, use_cache, now_m)
            if cached_or_open is not None:
                return cached_or_open
            slot.in_flight = True
            ev = threading.Event()
            slot.done_event = ev
            fut = loop.create_future()

        worker = threading.Thread(
            target=self._run_worker,
            args=(slot, norm, ensure_dir, ev, loop, fut),
            name=f"storage-probe-{os.path.basename(norm) or 'root'}",
            daemon=True,
        )
        worker.start()

        try:
            return await asyncio.wait_for(fut, timeout=eff_timeout)
        except asyncio.TimeoutError:
            return self._record_timeout(slot, norm, eff_timeout)


storage_probe_manager = StorageProbeManager()


def probe_storage_sync(
    path: str,
    timeout: Optional[float] = None,
    ensure_dir: bool = False,
    use_cache: bool = True,
) -> StorageProbeResult:
    """Bounded synchronous filesystem probe using the shared circuit breaker."""
    return storage_probe_manager.probe_sync(
        path, timeout=timeout, ensure_dir=ensure_dir, use_cache=use_cache
    )


async def probe_storage_async(
    path: str,
    timeout: Optional[float] = None,
    ensure_dir: bool = False,
    use_cache: bool = True,
) -> StorageProbeResult:
    """Bounded async filesystem probe keeping the event loop completely unblocked."""
    return await storage_probe_manager.probe_async(
        path, timeout=timeout, ensure_dir=ensure_dir, use_cache=use_cache
    )


def is_storage_circuit_open(path: str) -> bool:
    """Return True if path currently has an active in-flight probe or open timeout circuit."""
    return storage_probe_manager.is_circuit_open(path)
