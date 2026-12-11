"""
Daemon Log Reader & In-Memory Ring Buffer:
Captures structured Python daemon logs (`FFMPEG-GUI`, `uvicorn`, root) in RAM when running
under journalctl/stdout mode and reads active on-disk log files when file logging is enabled.
"""

import logging
import os
import re
import threading
from collections import deque
from typing import Any, Deque, Dict, List, Optional, Tuple

_MAX_RING_ENTRIES = 2500
_MAX_DISK_TAIL_BYTES = 2 * 1024 * 1024  # 2 MiB bounded tail read

_LOG_LINE_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?)\s+"
    r"\[(?P<level>[A-Za-z]+)\]\s+(?P<logger>[^:\s][^:]*?):\s*(?P<msg>.*)$"
)
_UVICORN_PREFIX_RE = re.compile(r"^(?P<level>INFO|WARNING|WARN|ERROR|CRITICAL|DEBUG):\s*(?P<msg>.*)$")

_TARGET_LOGGER_NAMES = ("", "FFMPEG-GUI", "uvicorn", "uvicorn.error")


def normalize_log_level(level: Optional[str]) -> str:
    """Normalize log level labels (e.g., WARN -> WARNING)."""
    if not level:
        return "INFO"
    upper = str(level).strip().upper()
    if upper == "WARN":
        return "WARNING"
    if upper in ("CRITICAL", "FATAL"):
        return "CRITICAL"
    if upper in ("ERROR", "ERR"):
        return "ERROR"
    if upper in ("WARNING", "INFO", "DEBUG"):
        return upper
    return "INFO"


def parse_daemon_log_line(raw_line: str) -> Dict[str, str]:
    """Parse a raw daemon log line into structured display fields."""
    line = raw_line.rstrip("\r\n")
    m = _LOG_LINE_RE.match(line)
    if m:
        return {
            "timestamp": m.group("ts").strip(),
            "level": normalize_log_level(m.group("level")),
            "logger": m.group("logger").strip(),
            "message": m.group("msg"),
            "raw": line,
        }

    u = _UVICORN_PREFIX_RE.match(line)
    if u:
        return {
            "timestamp": "",
            "level": normalize_log_level(u.group("level")),
            "logger": "uvicorn",
            "message": u.group("msg"),
            "raw": line,
        }

    return {
        "timestamp": "",
        "level": "INFO",
        "logger": "",
        "message": line,
        "raw": line,
    }


class DaemonRingLogHandler(logging.Handler):
    """Thread-safe in-memory ring buffer handler for daemon logs."""

    def __init__(self, maxlen: int = _MAX_RING_ENTRIES):
        super().__init__()
        self._lock = threading.Lock()
        self._entries: Deque[Dict[str, str]] = deque(maxlen=maxlen)
        self._last_record_sig: Optional[Tuple[Any, ...]] = None
        self.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            raw = self.format(record)
            parsed = parse_daemon_log_line(raw)
            sig = (
                getattr(record, "thread", None),
                getattr(record, "created", None),
                getattr(record, "levelname", None),
                getattr(record, "name", None),
                raw,
            )
            with self._lock:
                if sig == self._last_record_sig:
                    return
                self._last_record_sig = sig
                self._entries.append(parsed)
        except Exception:
            # Never raise from inside logging handlers
            pass

    def get_entries(self) -> List[Dict[str, str]]:
        """Return a thread-safe shallow snapshot of buffered log entries."""
        with self._lock:
            return list(self._entries)

    def clear(self) -> None:
        """Clear buffered entries (primarily for tests)."""
        with self._lock:
            self._entries.clear()
            self._last_record_sig = None


daemon_ring_handler = DaemonRingLogHandler()


def install_daemon_ring_handler() -> None:
    """Attach the singleton ring handler idempotently to root, FFMPEG-GUI, and uvicorn loggers."""
    for logger_name in _TARGET_LOGGER_NAMES:
        target_logger = logging.getLogger(logger_name) if logger_name else logging.getLogger()
        if daemon_ring_handler not in target_logger.handlers:
            target_logger.addHandler(daemon_ring_handler)


def resolve_active_daemon_log_file() -> Optional[str]:
    """Return path to active readable daemon log file if file logging is active, else None."""
    fallback_active = os.environ.get("LOGGING_FALLBACK_ACTIVE", "false").lower() == "true"
    target_env = os.environ.get("LOGGING_TARGET_FILE")
    if not fallback_active and target_env:
        abs_target = os.path.abspath(target_env)
        if os.path.isfile(abs_target) and os.access(abs_target, os.R_OK):
            return abs_target

    for logger_name in _TARGET_LOGGER_NAMES:
        target_logger = logging.getLogger(logger_name) if logger_name else logging.getLogger()
        for handler in target_logger.handlers:
            if isinstance(handler, logging.FileHandler):
                base = getattr(handler, "baseFilename", None)
                if base:
                    abs_base = os.path.abspath(base)
                    if os.path.isfile(abs_base) and os.access(abs_base, os.R_OK):
                        return abs_base
    return None


def _read_bounded_file_lines(file_path: str, max_bytes: int = _MAX_DISK_TAIL_BYTES) -> List[Dict[str, str]]:
    """Read up to `max_bytes` from the end of `file_path` and parse lines safely."""
    file_size = os.path.getsize(file_path)
    truncated_head = False
    with open(file_path, "rb") as fh:
        if file_size > max_bytes:
            fh.seek(file_size - max_bytes)
            truncated_head = True
        raw_bytes = fh.read()

    text = raw_bytes.decode("utf-8", errors="replace")
    raw_lines = text.splitlines()
    if truncated_head and raw_lines:
        # Discard partial first line when seeking mid-file
        raw_lines = raw_lines[1:]
    return [parse_daemon_log_line(line) for line in raw_lines if line.strip()]


def _filter_entries(
    entries: List[Dict[str, str]],
    tail: int = 400,
    level: Optional[str] = None,
    search: Optional[str] = None,
) -> Tuple[int, List[Dict[str, str]]]:
    """Filter parsed entries by level/search and return (total_matched, tail_slice)."""
    normalized_filter = normalize_log_level(level) if level and level.strip().lower() != "all" else None
    search_lower = search.strip().lower() if search and search.strip() else None

    matched: List[Dict[str, str]] = []
    for entry in entries:
        if normalized_filter:
            entry_lvl = normalize_log_level(entry.get("level"))
            if entry_lvl != normalized_filter:
                continue
        if search_lower:
            haystack = (entry.get("raw") or entry.get("message") or "").lower()
            if search_lower not in haystack:
                continue
        matched.append(entry)

    total_matched = len(matched)
    bounded_tail = max(1, min(int(tail or 400), 2000))
    return total_matched, matched[-bounded_tail:]


def read_daemon_logs(
    tail: int = 400,
    level: Optional[str] = None,
    search: Optional[str] = None,
) -> Dict[str, Any]:
    """Read daemon logs from active disk file or in-memory ring buffer."""
    active_file = resolve_active_daemon_log_file()
    if active_file:
        source = "file"
        try:
            entries = _read_bounded_file_lines(active_file)
        except OSError:
            source = "memory_ring"
            active_file = None
            entries = daemon_ring_handler.get_entries()
    else:
        source = "memory_ring"
        entries = daemon_ring_handler.get_entries()

    total_matched, sliced = _filter_entries(entries, tail=tail, level=level, search=search)
    return {
        "source": source,
        "file_path": active_file,
        "can_download": True,
        "total_matched": total_matched,
        "lines": sliced,
    }


def get_daemon_log_export() -> Tuple[Optional[str], Optional[str]]:
    """Return `(file_path, None)` for disk logs or `(None, plain_text)` for memory ring logs."""
    active_file = resolve_active_daemon_log_file()
    if active_file:
        return active_file, None
    entries = daemon_ring_handler.get_entries()
    text = "\n".join(entry.get("raw", "") for entry in entries)
    if text:
        text += "\n"
    return None, text
