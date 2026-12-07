import importlib.util
import logging
import os
import re
import shutil
import subprocess
import time
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

_SHM_DIR = "/dev/shm"
_FALLBACK_SOCK_DIR = "/tmp"
_FILTER_LINE_RE = re.compile(r"^\s*[T.S.C.]+\s+(zmq|azmq|streamselect)\b")

# Cache keyed by (resolved_binary_path, mtime) -> probe result dict
_PROBE_CACHE: Dict[Tuple[str, Optional[float]], Dict[str, bool]] = {}


def _resolve_sock_dir() -> str:
    if os.path.exists(_SHM_DIR) and os.access(_SHM_DIR, os.W_OK):
        return _SHM_DIR
    return _FALLBACK_SOCK_DIR


def get_zmq_socket_path(service_id: int) -> str:
    """Return the per-service IPC Unix socket path used by FFmpeg zmq/azmq."""
    return os.path.join(_resolve_sock_dir(), f"ffmpeg_gui_zmq_{int(service_id)}.sock")


def get_zmq_filter_bind_address(service_id: int) -> str:
    """Return the double-escaped ipc bind address required inside -filter_complex."""
    sock_path = get_zmq_socket_path(service_id)
    return f"ipc\\\\://{sock_path}"


def cleanup_zmq_socket(service_id: int) -> None:
    """Remove any stale ZMQ IPC socket files for the service across shm/tmp."""
    sid = int(service_id)
    for base in (_SHM_DIR, _FALLBACK_SOCK_DIR):
        path = os.path.join(base, f"ffmpeg_gui_zmq_{sid}.sock")
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        except OSError as exc:
            logger.warning("Could not remove ZMQ socket %s: %s", path, exc)


def is_pyzmq_available() -> bool:
    """Return True if the pyzmq library is importable in the active Python env."""
    return importlib.util.find_spec("zmq") is not None


def _empty_probe_result() -> Dict[str, bool]:
    return {
        "zmq": False,
        "azmq": False,
        "streamselect": False,
        "supported": False,
    }


def probe_ffmpeg_zmq_support(binary_path: str) -> Dict[str, bool]:
    """
    Probe whether an FFmpeg binary includes zmq, azmq, and streamselect filters.
    Results are cached in memory by (resolved_path, file_mtime).
    """
    if not binary_path or not str(binary_path).strip():
        return _empty_probe_result()

    raw = str(binary_path).strip()
    resolved = raw if os.path.isabs(raw) else shutil.which(raw)
    if not resolved or not os.path.exists(resolved):
        return _empty_probe_result()

    try:
        mtime: Optional[float] = os.path.getmtime(resolved)
    except OSError:
        mtime = None

    cache_key = (resolved, mtime)
    cached = _PROBE_CACHE.get(cache_key)
    if cached is not None:
        return dict(cached)

    result = _empty_probe_result()
    try:
        proc = subprocess.run(
            [resolved, "-hide_banner", "-filters"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=3,
        )
        if proc.returncode == 0 and proc.stdout:
            for line in proc.stdout.splitlines():
                match = _FILTER_LINE_RE.match(line)
                if match:
                    result[match.group(1)] = True
            result["supported"] = bool(
                result["zmq"] and result["azmq"] and result["streamselect"]
            )
    except Exception as exc:
        logger.warning("Failed probing FFmpeg ZMQ support for %s: %s", resolved, exc)
        return _empty_probe_result()

    _PROBE_CACHE[cache_key] = dict(result)
    return result


class ZmqFilterController:
    """
    Isolated wrapper around pyzmq (Rule I: Dependency Agnosticism) to send
    atomic live-switching commands to FFmpeg's streamselect / volume filters.
    """

    @staticmethod
    def build_switch_commands(target: str, has_video: bool, has_audio: bool) -> List[str]:
        """Build exact FFmpeg ZMQ command sequence for target slot ('primary' | 'fallback')."""
        if target not in ("primary", "fallback"):
            raise ValueError(f"Invalid switch target '{target}'; expected 'primary' or 'fallback'")
        if not has_video and not has_audio:
            raise ValueError("Cannot build ZMQ switch commands when both has_video and has_audio are False")

        slot = "0" if target == "primary" else "1"
        vol_pri = "1" if target == "primary" else "0"
        vol_fb = "0" if target == "primary" else "1"

        commands: List[str] = []
        if has_video:
            commands.append(f"streamselect@vsw map {slot}")
        if has_audio:
            commands.append(f"volume@va0 volume {vol_pri}")
            commands.append(f"volume@va1 volume {vol_fb}")
        return commands

    @classmethod
    def switch_input(
        cls,
        service_id: int,
        target: str,
        has_video: bool = True,
        has_audio: bool = True,
        timeout_ms: int = 2000,
    ) -> Dict[str, object]:
        """Send live switch commands over the service's ZMQ IPC socket."""
        commands = cls.build_switch_commands(target, has_video=has_video, has_audio=has_audio)

        if not is_pyzmq_available():
            raise RuntimeError("pyzmq is not installed in the backend environment")

        sock_path = get_zmq_socket_path(service_id)
        if not os.path.exists(sock_path):
            raise FileNotFoundError(f"ZMQ IPC socket not found for service {service_id}: {sock_path}")

        import zmq  # Lazy isolated import

        ctx = zmq.Context.instance()
        sock = ctx.socket(zmq.REQ)
        responses: List[str] = []
        t0 = time.perf_counter()
        try:
            sock.setsockopt(zmq.RCVTIMEO, int(timeout_ms))
            sock.setsockopt(zmq.SNDTIMEO, int(timeout_ms))
            sock.setsockopt(zmq.LINGER, 0)
            sock.connect(f"ipc://{sock_path}")

            for cmd in commands:
                sock.send_string(cmd)
                reply = sock.recv_string().strip()
                responses.append(reply)
                if not reply.startswith("0 "):
                    raise RuntimeError(f"FFmpeg filter rejected command '{cmd}': {reply}")
        except RuntimeError:
            raise
        except Exception as exc:
            raise RuntimeError(f"ZMQ IPC communication error on service {service_id}: {exc}") from exc
        finally:
            try:
                sock.close(linger=0)
            except Exception:
                pass

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "ok": True,
            "target": target,
            "responses": responses,
            "latency_ms": latency_ms,
        }
