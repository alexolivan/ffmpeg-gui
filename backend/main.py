from fastapi import FastAPI, Depends, HTTPException, WebSocket, WebSocketDisconnect, UploadFile, File, Form, Request, Query, Body, Header, status
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
import os
import hashlib
import secrets
import re
import json
import copy
import shutil
import subprocess
import uuid
import socket
import shlex
import platform
import configparser
import datetime
import threading
from PIL import Image
from fastapi.responses import StreamingResponse, FileResponse, HTMLResponse, Response, PlainTextResponse
from sqlalchemy import func, or_, and_
from sqlalchemy.orm import Session
from pydantic import BaseModel, validator
from typing import List, Optional, Dict, Any, Tuple, Literal
from database.db import init_db, get_db, SessionLocal
from database.models import FfmpegBuild, SoftwareBuild, Service as MediaProcess, ServiceLog as ProcessLog, ScheduledTask, TaskExecution, TaskExecutionLog, Storage, PeerInboundKey, PeerRemoteNode, SystemSettings, AuditLog, HATrigger
from core.audit_logger import audit_logger, calculate_dict_delta
from core.peer_manager import peer_manager
from core.peer_crypto import PeerCrypto
from core.process_manager import ProcessManager, ConfirmSwitchRequiredError
from core.preview_manager import PreviewManager
from core.build_manager import BuildManager
from core.sdk_manager import SdkManager
from core.patch_manager import PatchManager
from core.notification_manager import NotificationManager, parse_service_notification_mute
notification_manager = NotificationManager()
from core.auth_manager import auth_manager
from utils.datetime_utils import (
    normalize_to_naive_utc,
    parse_iso_to_naive_utc,
    validate_schedule_year,
    format_utc_iso,
)
try:
    from core.authz import (
        AuthzContext,
        authorize_http_request,
        has_min_level,
        is_video_stream_enabled,
        is_audio_stream_enabled,
        redact_service_dict,
        redact_task_dict,
        redact_settings_dict,
        sanitize_audit_entry_dict,
        _extract_kiosk_desktop_id,
        _extract_desktop_pipewire_id,
    )
except ImportError:
    from backend.core.authz import (
        AuthzContext,
        authorize_http_request,
        has_min_level,
        is_video_stream_enabled,
        is_audio_stream_enabled,
        redact_service_dict,
        redact_task_dict,
        redact_settings_dict,
        sanitize_audit_entry_dict,
        _extract_kiosk_desktop_id,
        _extract_desktop_pipewire_id,
    )
from core.alsa_manager import alsa_manager
try:
    from core.decklink_manager import DecklinkManager
except ImportError:
    from backend.core.decklink_manager import DecklinkManager
decklink_manager = DecklinkManager()
try:
    from core.magewell_manager import MagewellManager
except ImportError:
    from backend.core.magewell_manager import MagewellManager
magewell_manager = MagewellManager()
try:
    from core.software_manager import software_manager
except ImportError:
    from backend.core.software_manager import software_manager
try:
    from core.security_guard import security_guard
except ImportError:
    from backend.core.security_guard import security_guard
try:
    from core.hardware_health import hardware_health_manager
except ImportError:
    from backend.core.hardware_health import hardware_health_manager
try:
    from core.update_checker import get_git_metadata, check_latest_release

except ImportError:
    from backend.core.update_checker import get_git_metadata, check_latest_release
from utils.gpu_sensor import GPUSensor
from utils.alsa_v4l2_helper import get_v4l2_devices, get_alsa_devices, get_v4l2_formats, get_alsa_playback_devices, get_alsa_devices_hierarchical
import psutil
import logging
import asyncio
import datetime
from fastapi import BackgroundTasks
from utils.process_utils import cleanup_rogue_processes, prepare_process_file_permissions
from version import __version__ as backend_version
from database.version import __schema_version__ as schema_version

SUPPORTED_LANGUAGES = ['en', 'es', 'ca']

import time
SERVICE_START_TIME = time.time()

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("FFMPEG-GUI")

# Disable uvicorn's raw access logger to prevent duplicate access logs (handled by NginxAccessLogMiddleware)
uv_access = logging.getLogger("uvicorn.access")
uv_access.handlers.clear()
uv_access.addHandler(logging.NullHandler())
uv_access.propagate = False
uv_access.disabled = True

class NginxAccessLogMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        status_code = [200]
        content_length = ["-"]

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status_code[0] = message["status"]
                headers = message.get("headers", [])
                for key, val in headers:
                    if key.lower() == b"content-length":
                        content_length[0] = val.decode("utf-8")
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            path = scope.get("path", "-")
            status = status_code[0]

            # Suppress high-frequency static noise and media chunks from access log for successful requests
            ignore_media = os.getenv("ACCESS_LOG_IGNORE_MEDIA", "true").lower() == "true"
            if ignore_media and status < 400:
                clean_path = path.split("?")[0].lower()
                if clean_path.startswith("/assets/") or clean_path in ("/favicon.ico", "/favicon.svg"):
                    return
                if "/software/" in clean_path and clean_path.endswith("/icon"):
                    return
                if clean_path.startswith("/previews/") or clean_path.endswith(".jpg"):
                    return
                if clean_path.endswith((".ts", ".m4s", ".m3u8", ".aac", ".mp3")):
                    return

            client = scope.get("client")
            client_host = client[0] if client else "-"
            remote_user = "-"
            
            headers = scope.get("headers", [])
            referer = "-"
            user_agent = "-"
            for key, val in headers:
                key_lower = key.lower()
                if key_lower == b"referer":
                    referer = val.decode("utf-8", errors="ignore")
                elif key_lower == b"user-agent":
                    user_agent = val.decode("utf-8", errors="ignore")
                elif key_lower == b"x-forwarded-for":
                    xff_val = val.decode("utf-8", errors="ignore").strip()
                    if xff_val:
                        client_host = xff_val.split(",")[0].strip()
                elif key_lower == b"x-real-ip" and client_host in ("-", "127.0.0.1", "::1", "localhost"):
                    x_real_val = val.decode("utf-8", errors="ignore").strip()
                    if x_real_val:
                        client_host = x_real_val

            now = datetime.datetime.now(datetime.timezone.utc)
            time_local = now.strftime("%d/%b/%Y:%H:%M:%S +0000")
            
            method = scope.get("method", "-")
            query_string = scope.get("query_string", b"").decode("utf-8")
            if query_string:
                full_path = f"{path}?{query_string}"
            else:
                full_path = path
                
            http_version = scope.get("http_version", "1.1")
            request_line = f"{method} {full_path} HTTP/{http_version}"
            
            access_log_path = os.getenv("ACCESS_LOG_PATH")
            if access_log_path:
                try:
                    nginx_line = f'{client_host} - {remote_user} [{time_local}] "{request_line}" {status_code[0]} {content_length[0]} "{referer}" "{user_agent}"'
                    with open(access_log_path, "a", encoding="utf-8") as f:
                        f.write(nginx_line + "\n")
                except Exception:
                    pass
            else:
                console_msg = f'HTTP {request_line} -> {status_code[0]} ({client_host})'
                logger.info(console_msg)


def get_real_client_ip(request: Request) -> str:
    """
    Extracts the client IP from FastAPI Request, taking into account
    X-Forwarded-For and X-Real-IP headers when deployed behind reverse proxies.
    """
    xff = request.headers.get("x-forwarded-for")
    if xff:
        first_ip = xff.split(",")[0].strip()
        if first_ip:
            return first_ip
    x_real = request.headers.get("x-real-ip")
    if x_real:
        ip = x_real.strip()
        if ip:
            return ip
    if request.client and request.client.host:
        return request.client.host
    return "127.0.0.1"


app = FastAPI(title="FFMPEG Orchestrator API")

from api.media_routes import router as media_router
app.include_router(media_router)

is_reload_mode: bool = False
_startup_lock = threading.Lock()
_startup_initialized = False
_shutdown_lock = threading.Lock()
_shutdown_initialized = False

def set_reload_mode(val: bool = True):
    global is_reload_mode
    is_reload_mode = val


def _get_runtime_watchdog_payload(process_id: int) -> dict:
    """Return JSON-safe signal watchdog state and accumulated session watchdog telemetry."""
    if hasattr(process_manager, "get_signal_watchdog_state_json"):
        sig_state = process_manager.get_signal_watchdog_state_json(process_id)
    elif hasattr(process_manager, "get_signal_watchdog_state"):
        sig_state = process_manager.get_signal_watchdog_state(process_id)
    else:
        sig_state = {"state": "normal"}

    if hasattr(process_manager, "get_watchdog_telemetry"):
        wd_tel = process_manager.get_watchdog_telemetry(process_id)
    else:
        wd_tel = {
            "counters": {"process": 0, "silence": 0, "black": 0, "freeze": 0},
            "total_trips": 0,
            "recent_restarts": 0,
            "window_minutes": 10,
            "is_flapping": False,
            "flapping_threshold": 3,
            "consecutive_signal_restarts": 0,
            "signal_restart_backoff_seconds": 0,
            "last_trip": None,
        }
    return {
        "signal_watchdog_state": sig_state,
        "watchdog_telemetry": wd_tel,
    }

app.add_middleware(NginxAccessLogMiddleware)

_AUTH_PW_CACHE = {
    "password": None,
    "timestamp": 0.0
}

def get_cached_gui_password():
    global _AUTH_PW_CACHE
    now = time.time()
    if now - _AUTH_PW_CACHE["timestamp"] < 5.0:
        return _AUTH_PW_CACHE["password"]
    try:
        with SessionLocal() as db:
            from database.models import SystemSettings
            settings = db.query(SystemSettings).first()
            _AUTH_PW_CACHE["password"] = settings.gui_password if settings else None
            _AUTH_PW_CACHE["timestamp"] = now
    except Exception:
        pass
    return _AUTH_PW_CACHE["password"]

def invalidate_gui_password_cache():
    global _AUTH_PW_CACHE
    _AUTH_PW_CACHE["timestamp"] = 0.0

class AuthBarrierMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        # 1. Allow OPTIONS preflight for CORS
        if request.method == "OPTIONS":
            return await call_next(request)
            
        path = request.url.path
        
        # 2. Public Whitelist (no credentials required)
        if (
            path == "/"
            or path.startswith("/assets/")
            or path.startswith("/uploads/")
            or path.startswith("/favicon")
            or path in ("/vite.svg", "/manifest.json", "/robots.txt")
            or path in ("/api/auth/status", "/auth/status")
            or path in ("/login", "/api/auth/login")
            or path in ("/logout", "/api/auth/logout")
            or path in ("/api/peers/rpc", "/api/peer-federation/v1/rpc", "/api/peer-federation/v1/witness-announce")
            or path in ("/docs", "/openapi.json", "/redoc")
            or path in ("/metrics", "/api/metrics")
            or path.startswith("/api/ha/health/")
        ):
            return await call_next(request)
            
        # 3. Check if GUI password is set (cached with 5s TTL to eliminate DB locking)
        gui_password = get_cached_gui_password()

        authenticated_ok = False
        if not gui_password:
            authenticated_ok = True
        else:
            # 4. Check session cookie or Authorization header or token query param
            token = request.cookies.get(auth_manager.COOKIE_NAME)
            if not token:
                auth_hdr = request.headers.get("Authorization")
                if auth_hdr:
                    token = auth_hdr.replace("Bearer ", "").strip()
            if not token:
                token = request.query_params.get("token")

            if token and (auth_manager.validate_session(token, gui_password) or secrets.compare_digest(token, gui_password)):
                authenticated_ok = True

        if not authenticated_ok:
            return JSONResponse(status_code=401, content={"detail": "Unauthorized"})

        # 5. Enforce CloudHub capability claims and local-owner restrictions
        ctx = AuthzContext.from_request(request)
        if not ctx.is_local_owner:
            with SessionLocal() as db_authz:
                deny_reason = authorize_http_request(request, ctx, db_authz)
            if deny_reason:
                return JSONResponse(status_code=403, content={"detail": deny_reason})

        return await call_next(request)

app.add_middleware(AuthBarrierMiddleware)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Initialize DB
init_db()

try:
    with SessionLocal() as _db_init:
        from database.models import SystemSettings
        _s = _db_init.query(SystemSettings).first()
        if _s:
            security_guard.configure(
                enabled=_s.brute_force_enabled,
                max_attempts=_s.brute_force_max_attempts,
                window_seconds=_s.brute_force_window_seconds,
                lockout_seconds=_s.brute_force_lockout_seconds,
                whitelist=_s.brute_force_whitelist or ""
            )
except Exception as _e:
    logger.warning(f"Initial SecurityGuard configuration skipped: {_e}")

UPLOAD_DIR = "data/uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")

# Initialize Managers
process_manager = ProcessManager(db_session_factory=SessionLocal)
from core.ha_manager import ha_manager, HaStandbyBlockedError, has_file_recording_output
from core.ha_election import ha_election_coordinator
ha_manager.configure(db_session_factory=SessionLocal, process_manager=process_manager, election_coordinator=ha_election_coordinator)
peer_manager.set_election_coordinator(ha_election_coordinator)
preview_manager = PreviewManager()
build_manager = BuildManager(builds_root="./ffmpeg_builds")
sdk_manager = SdkManager(workspace_root=".")
patch_manager = PatchManager(workspace_root=".")

from core.dependency_manager import dependency_manager
dependency_manager.db_session_factory = SessionLocal
dependency_manager.process_manager = process_manager

from core.task_manager import TaskManager
from core.scheduler import Scheduler
from utils.cron_helper import CronHelper

task_manager = TaskManager(db_session_factory=SessionLocal, process_manager=process_manager, build_manager=build_manager)
scheduler = Scheduler(db_session_factory=SessionLocal, task_manager=task_manager)


# ── Pydantic Schemas ──────────────────────────────────────────────

class BuildCreate(BaseModel):
    name: str
    ffmpeg_version: str
    srt_version: Optional[str] = None
    build_options: dict
    sdk_paths: Optional[dict] = None
    auto_clean: Optional[bool] = False
    storage_id: Optional[int] = None
    software_type: Optional[str] = "ffmpeg"

class BuildUpdate(BaseModel):
    name: Optional[str] = None
    ffmpeg_version: Optional[str] = None
    srt_version: Optional[str] = None
    build_options: Optional[dict] = None
    sdk_paths: Optional[dict] = None
    auto_clean: Optional[bool] = None
    storage_id: Optional[int] = None
    software_type: Optional[str] = None

class ProcessCreate(BaseModel):
    name: str
    type: str = "service"
    service_type: Optional[str] = "ffmpeg_stream"
    config: Optional[dict] = None
    input_config: Optional[dict] = None
    output_config: Optional[dict] = None
    codec_config: Optional[dict] = None
    filter_config: Optional[dict] = None
    ffmpeg_build_id: Optional[int] = None
    auto_start: Optional[bool] = False
    startup_order: Optional[int] = 1
    startup_delay: Optional[int] = 0
    watchdog_enabled: Optional[bool] = False
    watchdog_retries: Optional[int] = 5
    watchdog_circuit_breaker: Optional[bool] = True
    watchdog_min_speed: Optional[float] = None
    watchdog_min_speed_duration: Optional[int] = 30
    watchdog_max_memory_mb: Optional[int] = None
    watchdog_max_memory_duration: Optional[int] = 30
    alias: Optional[str] = None
    network_timeout: Optional[int] = 15
    debug_mode: Optional[bool] = False
    log_storage_id: Optional[int] = None
    is_shared_with_peers: Optional[bool] = False
    allow_peer_lease: Optional[bool] = False
    ha_enabled: Optional[bool] = False
    ha_trigger_key: Optional[str] = None
    ha_policy: Optional[str] = "master_only"
    ha_critical_for_health: Optional[bool] = False
    signal_watchdog: Optional[dict] = None
    fallback_input: Optional[dict] = None
    expected_revision: Optional[str] = None
    ha_lock_token: Optional[str] = None

    @validator('alias')
    def validate_alias(cls, v):
        if v is None:
            return v
        v = v.strip()
        if not v:
            return None
        if len(v) > 12:
            raise ValueError("Alias must be 12 characters or less")
        import re
        if not re.match(r"^[a-zA-Z0-9\s\-_]+$", v):
            raise ValueError("Alias must contain only alphanumeric characters, spaces, dashes, or underscores")
        return v

def compute_service_revision(proc: MediaProcess) -> str:
    """Compute a deterministic config revision hash for optimistic concurrency control."""
    payload = {
        "name": proc.name,
        "service_type": getattr(proc, "service_type", "ffmpeg_stream") or "ffmpeg_stream",
        "alias": proc.alias,
        "is_shared_with_peers": bool(getattr(proc, "is_shared_with_peers", False)),
        "allow_peer_lease": bool(getattr(proc, "allow_peer_lease", False)),
        "ha_enabled": bool(getattr(proc, "ha_enabled", False)),
        "ha_trigger_key": getattr(proc, "ha_trigger_key", None),
        "ha_policy": getattr(proc, "ha_policy", "master_only") or "master_only",
        "ha_critical_for_health": bool(getattr(proc, "ha_critical_for_health", False)),
        "config": proc.config or {},
    }
    raw = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def compute_task_revision(task: ScheduledTask) -> str:
    """Compute a deterministic config revision hash for ScheduledTask optimistic updates."""
    payload = {
        "name": task.name,
        "alias": task.alias,
        "is_active": bool(task.is_active),
        "command": task.command,
        "input_config": task.input_config or {},
        "output_config": task.output_config or {},
        "codec_config": task.codec_config or {},
        "filter_config": task.filter_config or {},
        "ffmpeg_build_id": task.ffmpeg_build_id,
        "schedule_type": task.schedule_type,
        "schedule_cron": task.schedule_cron,
        "schedule_datetime": format_utc_iso(task.schedule_datetime),
        "duration_type": task.duration_type,
        "duration_seconds": task.duration_seconds,
        "duration_end_time": format_utc_iso(task.duration_end_time),
        "retry_policy": task.retry_policy,
    }
    raw = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


class ProcessUpdate(BaseModel):
    name: Optional[str] = None
    service_type: Optional[str] = None
    config: Optional[dict] = None
    input_config: Optional[dict] = None
    output_config: Optional[dict] = None
    codec_config: Optional[dict] = None
    filter_config: Optional[dict] = None
    ffmpeg_build_id: Optional[int] = None
    auto_start: Optional[bool] = None
    startup_order: Optional[int] = None
    startup_delay: Optional[int] = None
    watchdog_enabled: Optional[bool] = None
    watchdog_retries: Optional[int] = None
    watchdog_circuit_breaker: Optional[bool] = None
    watchdog_min_speed: Optional[float] = None
    watchdog_min_speed_duration: Optional[int] = None
    watchdog_max_memory_mb: Optional[int] = None
    watchdog_max_memory_duration: Optional[int] = None
    alias: Optional[str] = None
    network_timeout: Optional[int] = None
    debug_mode: Optional[bool] = None
    log_storage_id: Optional[int] = None
    is_shared_with_peers: Optional[bool] = None
    allow_peer_lease: Optional[bool] = None
    ha_enabled: Optional[bool] = None
    ha_trigger_key: Optional[str] = None
    ha_policy: Optional[str] = None
    ha_critical_for_health: Optional[bool] = None
    ha_lock_token: Optional[str] = None
    signal_watchdog: Optional[dict] = None
    fallback_input: Optional[dict] = None
    expected_revision: Optional[str] = None
    ha_lock_token: Optional[str] = None

    @validator('alias')
    def validate_alias(cls, v):
        if v is None:
            return v
        v = v.strip()
        if not v:
            return None
        if len(v) > 12:
            raise ValueError("Alias must be 12 characters or less")
        import re
        if not re.match(r"^[a-zA-Z0-9\s\-_]+$", v):
            raise ValueError("Alias must contain only alphanumeric characters, spaces, dashes, or underscores")
        return v

class ServiceCreate(BaseModel):
    name: str
    service_type: str
    config: dict
    is_active: Optional[bool] = True
    alias: Optional[str] = None
    is_shared_with_peers: Optional[bool] = False
    allow_peer_lease: Optional[bool] = False
    ha_enabled: Optional[bool] = False
    ha_trigger_key: Optional[str] = None
    ha_policy: Optional[str] = "master_only"
    ha_critical_for_health: Optional[bool] = False

    @validator('alias')
    def validate_alias(cls, v):
        if v is None:
            return v
        v = v.strip()
        if not v:
            return None
        if len(v) > 12:
            raise ValueError("Alias must be 12 characters or less")
        import re
        if not re.match(r"^[a-zA-Z0-9\s\-_]+$", v):
            raise ValueError("Alias must contain only alphanumeric characters, spaces, dashes, or underscores")
        return v

class ServiceUpdate(BaseModel):
    name: Optional[str] = None
    service_type: Optional[str] = None
    config: Optional[dict] = None
    is_active: Optional[bool] = None
    alias: Optional[str] = None
    is_shared_with_peers: Optional[bool] = None
    allow_peer_lease: Optional[bool] = None
    ha_enabled: Optional[bool] = None
    ha_trigger_key: Optional[str] = None
    ha_policy: Optional[str] = None
    ha_critical_for_health: Optional[bool] = None
    ha_lock_token: Optional[str] = None

    @validator('alias')
    def validate_alias(cls, v):
        if v is None:
            return v
        v = v.strip()
        if not v:
            return None
        if len(v) > 12:
            raise ValueError("Alias must be 12 characters or less")
        import re
        if not re.match(r"^[a-zA-Z0-9\s\-_]+$", v):
            raise ValueError("Alias must contain only alphanumeric characters, spaces, dashes, or underscores")
        return v

class NotificationSettings(BaseModel):
    enabled: bool = False
    smtp_host: str = "localhost"
    smtp_port: int = 587
    smtp_encryption: str = "tls"
    smtp_user: str = ""
    smtp_password: Optional[str] = ""
    sender_email: str = ""
    recipient_email: str = ""
    notify_service_failures: bool = True
    notify_build_results: bool = True
    notify_task_failures: bool = True
    notify_ssl_alerts: bool = True
    notify_storage_alerts: bool = True
    notify_thermal_alerts: bool = True

class BackupExportRequest(BaseModel):
    gui_general: bool = True
    gui_network_ssl: bool = True
    lcd_display: bool = True
    logging_retention: bool = True
    watchdog_grace: bool = True
    services: bool = True
    tasks: bool = True
    storage_volumes: bool = True
    notifications: bool = True
    software_engines: bool = True
    peer_federation: bool = True
    virtual_desktops: bool = True
    web_kiosks: bool = True
    pipewire_hubs: bool = True

class BackupImportPayload(BaseModel):
    app: str
    version: str
    exported_at: Optional[str] = None
    sections: dict

class NotificationSettingsUpdate(BaseModel):
    enabled: Optional[bool] = None
    smtp_host: Optional[str] = None
    smtp_port: Optional[int] = None
    smtp_encryption: Optional[str] = None
    smtp_user: Optional[str] = None
    smtp_password: Optional[str] = None
    sender_email: Optional[str] = None
    recipient_email: Optional[str] = None
    notify_service_failures: Optional[bool] = None
    notify_build_results: Optional[bool] = None
    notify_task_failures: Optional[bool] = None
    notify_ssl_alerts: Optional[bool] = None
    notify_storage_alerts: Optional[bool] = None
    notify_thermal_alerts: Optional[bool] = None


class WatchdogSettings(BaseModel):
    startup_grace_delay: int = 10
    network_wait_timeout: int = 60
    watchdog_max_backoff: int = 30
    watchdog_hard_memory_limit_mb: int = 4096

class WatchdogSettingsUpdate(BaseModel):
    startup_grace_delay: Optional[int] = None
    network_wait_timeout: Optional[int] = None
    watchdog_max_backoff: Optional[int] = None
    watchdog_hard_memory_limit_mb: Optional[int] = None

class SettingsResponse(BaseModel):
    id: Optional[int] = None
    node_name: Optional[str] = None
    has_gui_password: bool = False
    gui_password: Optional[str] = None
    logo_text: Optional[str] = None
    logo_path: Optional[str] = None
    accent_color: Optional[str] = None
    lcd_enabled: Optional[bool] = None
    lcd_alias: Optional[str] = None
    lcd_port: Optional[str] = None
    lcd_model: Optional[str] = None
    lcd_brightness: Optional[int] = None
    lcd_dim_brightness: Optional[int] = None
    lcd_dim_timeout: Optional[int] = None
    lcd_led0_profile: Optional[str] = None
    lcd_led1_profile: Optional[str] = None
    lcd_led2_profile: Optional[str] = None
    lcd_led3_profile: Optional[str] = None
    gui_port: Optional[int] = None
    restart_required: Optional[bool] = False
    restart_reasons: List[str] = []
    logging_mode: Optional[str] = None
    logging_storage_id: Optional[int] = None
    logging_relative_path: Optional[str] = None
    logging_rotation_enabled: Optional[bool] = None
    logging_rotation_max_bytes: Optional[int] = None
    logging_rotation_backup_count: Optional[int] = None
    logging_compression_enabled: Optional[bool] = None
    logging_retention_days: Optional[int] = None
    logging_timestamp_tz: Optional[str] = "utc"
    access_log_path: Optional[str] = None
    access_log_enabled: Optional[bool] = True
    access_log_ignore_media: Optional[bool] = True
    language: str = "en"
    theme: str = "studio-dark"
    bind_address: Optional[str] = "0.0.0.0"
    http_port: Optional[int] = 8080
    https_port: Optional[int] = 8443
    ssl_enabled: Optional[bool] = False
    force_https_redirect: Optional[bool] = False
    ssl_mode: Optional[str] = "disabled"
    ssl_domain: Optional[str] = None
    ssl_email: Optional[str] = None
    ssl_challenge_type: Optional[str] = "http-01"
    ssl_auto_renew: Optional[bool] = True
    auto_reload_ssl_services: Optional[bool] = True
    notifications: NotificationSettings = NotificationSettings()
    watchdog: WatchdogSettings = WatchdogSettings()
    brute_force_enabled: Optional[bool] = True
    brute_force_max_attempts: Optional[int] = 5
    brute_force_window_seconds: Optional[int] = 300
    brute_force_lockout_seconds: Optional[int] = 900
    brute_force_whitelist: Optional[str] = None
    thermal_warning_threshold: Optional[int] = 75
    thermal_critical_threshold: Optional[int] = 85
    thermal_active_protection: Optional[bool] = False
    discovery_beacon_enabled: Optional[bool] = True
    cloudhub_enabled: Optional[bool] = False
    cloudhub_url: Optional[str] = None
    cloudhub_node_id: Optional[str] = None
    cloudhub_sso_enabled: Optional[bool] = True
    cloudhub_org_name: Optional[str] = None
    cloudhub_group_name: Optional[str] = None
    metrics_exporter_enabled: Optional[bool] = False
    metrics_exporter_token: Optional[str] = None
    metrics_exporter_allowed_ips: Optional[str] = None
    primary_ip: Optional[str] = None
    broadcast_standard: str = "50hz"
    default_decklink_format: Optional[str] = "Hi50"
    ha_node_id: Optional[str] = None
    ha_weight: Optional[int] = 100
    ha_ssl_trigger_key: Optional[str] = None

class SettingsUpdate(BaseModel):
    node_name: Optional[str] = None
    lcd_alias: Optional[str] = None
    gui_password: Optional[str] = None
    logo_text: Optional[str] = None
    logo_path: Optional[str] = None
    accent_color: Optional[str] = None
    auto_reload_ssl_services: Optional[bool] = None
    broadcast_standard: Optional[str] = None
    default_decklink_format: Optional[str] = None
    lcd_enabled: Optional[bool] = None
    language: Optional[str] = None
    theme: Optional[str] = None

    bind_address: Optional[str] = None
    http_port: Optional[int] = None
    https_port: Optional[int] = None
    ssl_enabled: Optional[bool] = None
    force_https_redirect: Optional[bool] = None
    ssl_mode: Optional[str] = None
    ssl_domain: Optional[str] = None
    ssl_email: Optional[str] = None
    ssl_challenge_type: Optional[str] = None
    ssl_auto_renew: Optional[bool] = None

    logging_mode: Optional[str] = None
    logging_storage_id: Optional[int] = None
    logging_relative_path: Optional[str] = None
    logging_rotation_enabled: Optional[bool] = None
    logging_rotation_max_bytes: Optional[int] = None
    logging_rotation_backup_count: Optional[int] = None
    logging_compression_enabled: Optional[bool] = None
    logging_retention_days: Optional[int] = None
    logging_timestamp_tz: Optional[str] = None
    access_log_path: Optional[str] = None
    access_log_enabled: Optional[bool] = None
    access_log_ignore_media: Optional[bool] = None
    notifications: Optional[NotificationSettingsUpdate] = None
    watchdog: Optional[WatchdogSettingsUpdate] = None
    brute_force_enabled: Optional[bool] = None
    brute_force_max_attempts: Optional[int] = None
    brute_force_window_seconds: Optional[int] = None
    brute_force_lockout_seconds: Optional[int] = None
    brute_force_whitelist: Optional[str] = None
    thermal_warning_threshold: Optional[int] = None
    thermal_critical_threshold: Optional[int] = None
    thermal_active_protection: Optional[bool] = None
    discovery_beacon_enabled: Optional[bool] = None
    cloudhub_enabled: Optional[bool] = None
    cloudhub_url: Optional[str] = None
    cloudhub_sso_enabled: Optional[bool] = None
    metrics_exporter_enabled: Optional[bool] = None
    metrics_exporter_token: Optional[str] = None
    metrics_exporter_allowed_ips: Optional[str] = None
    primary_ip: Optional[str] = None
    ha_weight: Optional[int] = None
    ha_ssl_trigger_key: Optional[str] = None

    @validator('brute_force_whitelist')
    def validate_brute_force_whitelist(cls, v):
        if v is None:
            return v
        try:
            from core.security_guard import validate_whitelist_entries
        except ImportError:
            from backend.core.security_guard import validate_whitelist_entries
        invalid = validate_whitelist_entries(v)
        if invalid:
            raise ValueError(f"Invalid IP address or CIDR network in whitelist: {', '.join(invalid)}")
        return v

    @validator('lcd_alias')
    def validate_lcd_alias(cls, v):
        if v is None:
            return v
        v = v.strip()
        if not v:
            raise ValueError("LCD Alias cannot be empty")
        if len(v) > 12:
            raise ValueError("LCD Alias must be 12 characters or less")
        import re
        if not re.match(r"^[a-zA-Z0-9\s\-_]+$", v):
            raise ValueError("LCD Alias must contain only alphanumeric characters, spaces, dashes, or underscores")
        return v
    lcd_port: Optional[str] = None
    lcd_model: Optional[str] = None
    lcd_brightness: Optional[int] = None
    lcd_dim_brightness: Optional[int] = None
    lcd_dim_timeout: Optional[int] = None
    lcd_led0_profile: Optional[str] = None
    lcd_led1_profile: Optional[str] = None
    lcd_led2_profile: Optional[str] = None
    lcd_led3_profile: Optional[str] = None
    gui_port: Optional[int] = None

class LoginRequest(BaseModel):
    password: str

class StorageCreate(BaseModel):
    name: str
    path: str
    type: str  # 'build', 'media', 'hls', 'logs', 'sdk', 'preview'
    route_path: Optional[str] = None
    is_ha_shared: Optional[bool] = False
    ha_storage_key: Optional[str] = None

class StorageUpdate(BaseModel):
    name: str
    path: str
    route_path: Optional[str] = None
    is_ha_shared: Optional[bool] = None
    ha_storage_key: Optional[str] = None

class StorageTest(BaseModel):
    path: str

class SdkMigrateRequest(BaseModel):
    target_storage_id: int

class PeerInboundKeyCreate(BaseModel):
    alias: str
    endpoint: str
    allowed_services: Optional[List[Any]] = None
    allow_ha_replication: bool = False
    ha_ssl_sync_enabled: bool = False
    ha_group: Optional[str] = None
    ha_weight: int = 100
    node_role: str = "member"

class PeerInboundKeyUpdate(BaseModel):
    alias: Optional[str] = None
    status: Optional[str] = None
    allowed_services: Optional[List[Any]] = None
    allow_ha_replication: Optional[bool] = None
    ha_ssl_sync_enabled: Optional[bool] = None
    ha_group: Optional[str] = None
    ha_weight: Optional[int] = None
    node_role: Optional[str] = None

class PeerRemoteNodeCreate(BaseModel):
    join_token: str
    name: Optional[str] = None
    allow_ha_replication: bool = False
    ha_ssl_sync_enabled: bool = False
    ha_group: Optional[str] = None
    ha_weight: int = 100
    node_role: Optional[str] = None

class PeerRemoteNodeUpdate(BaseModel):
    name: Optional[str] = None
    base_url: Optional[str] = None
    allow_ha_replication: Optional[bool] = None
    ha_ssl_sync_enabled: Optional[bool] = None
    ha_group: Optional[str] = None
    ha_weight: Optional[int] = None
    node_role: Optional[str] = None

def verify_token(request: Request = None, db: Session = Depends(get_db)) -> str:
    import secrets
    settings = db.query(SystemSettings).first()
    if not settings or not settings.gui_password:
        return "admin"
    if request:
        token = request.cookies.get(auth_manager.COOKIE_NAME)
        if not token:
            auth_header = request.headers.get("Authorization")
            if auth_header:
                token = auth_header.replace("Bearer ", "").strip()
        if not token:
            token = request.query_params.get("token")

        if token and (auth_manager.validate_session(token, settings.gui_password) or secrets.compare_digest(token, settings.gui_password)):
            return "admin"
    raise HTTPException(status_code=401, detail="Unauthorized")


# ── System Settings & Auth ────────────────────────────────────────

def make_settings_response(settings, current_request_port: Optional[int] = None):
    config_path = os.environ.get("CONFIG_FILE_PATH")
    if not config_path:
        config_path = "ffmpeg-gui.conf"
    
    env_active_port = os.environ.get("ACTIVE_PORT")
    if env_active_port:
        active_port = int(env_active_port)
    elif current_request_port:
        active_port = current_request_port
    else:
        active_port = 8000

    gui_port = active_port
    restart_required = False
    restart_reasons = []
    language = "en"
    theme = "studio-dark"

    # Default logging values
    logging_mode = "journalctl"
    logging_storage_id = None
    logging_relative_path = "ffmpeg-gui.log"
    logging_rotation_enabled = False
    logging_rotation_max_bytes = 10485760
    logging_rotation_backup_count = 5
    logging_compression_enabled = False
    logging_retention_days = 30
    logging_timestamp_tz = "utc"
    access_log_path = None
    access_log_enabled = True
    access_log_ignore_media = True

    # Default network & SSL values
    bind_address = "0.0.0.0"
    http_port = 8080
    https_port = 8443
    ssl_enabled = False
    force_https_redirect = False
    ssl_mode = "disabled"
    ssl_domain = None
    ssl_email = None
    ssl_challenge_type = "http-01"
    ssl_auto_renew = True
    auto_reload_ssl_services = getattr(settings, "auto_reload_ssl_services", True) if settings else True
    if auto_reload_ssl_services is None:
        auto_reload_ssl_services = True

    # Default notifications values
    notifications_data = {
        "enabled": False,
        "smtp_host": "localhost",
        "smtp_port": 587,
        "smtp_encryption": "tls",
        "smtp_user": "",
        "smtp_password": "",
        "sender_email": "",
        "recipient_email": "",
        "notify_service_failures": True,
        "notify_build_results": True,
        "notify_task_failures": True,
        "notify_ssl_alerts": True,
        "notify_storage_alerts": True,
        "notify_thermal_alerts": True,
    }

    # Default watchdog values
    watchdog_data = {
        "startup_grace_delay": 10,
        "network_wait_timeout": 60,
        "watchdog_max_backoff": 30,
        "watchdog_hard_memory_limit_mb": 4096,
    }

    if config_path and os.path.exists(config_path):
        try:
            import configparser
            config = configparser.ConfigParser()
            config.read(config_path)
            if "general" in config:
                language = config.get("general", "language", fallback="en")
                theme = config.get("general", "theme", fallback="studio-dark")
            if "network" in config:
                net_cfg = config["network"]
                bind_address = net_cfg.get("bind_address", fallback=bind_address)
                try: http_port = net_cfg.getint("http_port", fallback=http_port)
                except ValueError: pass
                try: https_port = net_cfg.getint("https_port", fallback=https_port)
                except ValueError: pass
                try: ssl_enabled = net_cfg.getboolean("ssl_enabled", fallback=ssl_enabled)
                except ValueError: pass
                try: force_https_redirect = net_cfg.getboolean("force_https_redirect", fallback=force_https_redirect)
                except ValueError: pass
            if "ssl" in config:
                ssl_cfg = config["ssl"]
                ssl_mode = ssl_cfg.get("mode", fallback=ssl_mode)
                ssl_domain = ssl_cfg.get("domain", fallback=ssl_domain)
                ssl_email = ssl_cfg.get("email", fallback=ssl_email)
                ssl_challenge_type = ssl_cfg.get("challenge_type", fallback=ssl_challenge_type)
                try: ssl_auto_renew = ssl_cfg.getboolean("auto_renew", fallback=ssl_auto_renew)
                except ValueError: pass
                try: auto_reload_ssl_services = ssl_cfg.getboolean("auto_reload_ssl_services", fallback=auto_reload_ssl_services)
                except ValueError: pass
            if "notifications" in config:
                notif_cfg = config["notifications"]
                try: notifications_data["enabled"] = notif_cfg.getboolean("enabled", fallback=notifications_data["enabled"])
                except ValueError: pass
                notifications_data["smtp_host"] = notif_cfg.get("smtp_host", fallback=notifications_data["smtp_host"])
                try: notifications_data["smtp_port"] = notif_cfg.getint("smtp_port", fallback=notifications_data["smtp_port"])
                except ValueError: pass
                notifications_data["smtp_encryption"] = notif_cfg.get("smtp_encryption", fallback=notifications_data["smtp_encryption"])
                notifications_data["smtp_user"] = notif_cfg.get("smtp_user", fallback=notifications_data["smtp_user"])
                raw_pwd = notif_cfg.get("smtp_password", fallback="")
                notifications_data["smtp_password"] = "*****" if raw_pwd else ""
                notifications_data["sender_email"] = notif_cfg.get("sender_email", fallback=notifications_data["sender_email"])
                notifications_data["recipient_email"] = notif_cfg.get("recipient_email", fallback=notifications_data["recipient_email"])
                try: notifications_data["notify_service_failures"] = notif_cfg.getboolean("notify_service_failures", fallback=notifications_data["notify_service_failures"])
                except ValueError: pass
                try: notifications_data["notify_build_results"] = notif_cfg.getboolean("notify_build_results", fallback=notifications_data["notify_build_results"])
                except ValueError: pass
                try: notifications_data["notify_task_failures"] = notif_cfg.getboolean("notify_task_failures", fallback=notifications_data["notify_task_failures"])
                except ValueError: pass
                try: notifications_data["notify_ssl_alerts"] = notif_cfg.getboolean("notify_ssl_alerts", fallback=notifications_data["notify_ssl_alerts"])
                except ValueError: pass
                try: notifications_data["notify_storage_alerts"] = notif_cfg.getboolean("notify_storage_alerts", fallback=notifications_data["notify_storage_alerts"])
                except ValueError: pass
                try: notifications_data["notify_thermal_alerts"] = notif_cfg.getboolean("notify_thermal_alerts", fallback=notifications_data["notify_thermal_alerts"])
                except ValueError: pass

            if "software_engines" in config:
                software_manager.load_config(dict(config["software_engines"]))
            if "server" in config and "port" in config["server"]:
                gui_port = int(config["server"]["port"])
                if gui_port != active_port:
                    restart_required = True
                    restart_reasons.append("port")
            
            if "logging" in config:
                logging_cfg = config["logging"]
                logging_mode = logging_cfg.get("mode", logging_mode)
                
                storage_id_str = logging_cfg.get("storage_id", "")
                if storage_id_str.strip():
                    try:
                        logging_storage_id = int(storage_id_str)
                    except ValueError:
                        pass
                
                logging_relative_path = logging_cfg.get("relative_path", logging_relative_path)
                
                try:
                    logging_rotation_enabled = logging_cfg.getboolean("rotation_enabled", logging_rotation_enabled)
                except ValueError:
                    pass
                
                try:
                    logging_rotation_max_bytes = logging_cfg.getint("rotation_max_bytes", logging_rotation_max_bytes)
                except ValueError:
                    pass
                    
                try:
                    logging_rotation_backup_count = logging_cfg.getint("rotation_backup_count", logging_rotation_backup_count)
                except ValueError:
                    pass
                    
                try:
                    logging_compression_enabled = logging_cfg.getboolean("compression_enabled", logging_compression_enabled)
                except ValueError:
                    pass
                    
                try:
                    logging_retention_days = logging_cfg.getint("retention_days", logging_retention_days)
                except ValueError:
                    pass
                logging_timestamp_tz = logging_cfg.get("timestamp_tz", logging_timestamp_tz)
                access_log_path = logging_cfg.get("access_log_path", None)
                try:
                    access_log_enabled = logging_cfg.getboolean("access_log_enabled", access_log_enabled)
                except ValueError:
                    pass
                try:
                    access_log_ignore_media = logging_cfg.getboolean("access_log_ignore_media", access_log_ignore_media)
                except ValueError:
                    pass
            if "watchdog" in config:
                wd_cfg = config["watchdog"]
                try: watchdog_data["startup_grace_delay"] = wd_cfg.getint("startup_grace_delay", fallback=10)
                except ValueError: pass
                try: watchdog_data["network_wait_timeout"] = wd_cfg.getint("network_wait_timeout", fallback=60)
                except ValueError: pass
                try: watchdog_data["watchdog_max_backoff"] = wd_cfg.getint("watchdog_max_backoff", fallback=30)
                except ValueError: pass
                try: watchdog_data["watchdog_hard_memory_limit_mb"] = wd_cfg.getint("watchdog_hard_memory_limit_mb", fallback=4096)
                except ValueError: pass
        except Exception as e:
            logger.error(f"Error reading settings from config file: {e}")

    # Check if active settings differ from .conf settings
    try:
        import logging.handlers
        
        # 1. Locate active file handler and console handler
        active_fh = None
        has_console = False
        
        logger_inst = logging.getLogger("FFMPEG-GUI")
        all_handlers = []
        if logger_inst.handlers:
            all_handlers.extend(logger_inst.handlers)
        root_handlers = logging.getLogger().handlers
        for h in root_handlers:
            if h not in all_handlers:
                all_handlers.append(h)
                
        for h in all_handlers:
            if isinstance(h, logging.FileHandler):
                active_fh = h
            elif isinstance(h, logging.StreamHandler):
                has_console = True
                
        has_file = active_fh is not None
        
        if has_console and has_file:
            active_mode = "both"
        elif has_file:
            active_mode = "file"
        else:
            active_mode = "journalctl"
            
        active_file_path = os.path.abspath(active_fh.baseFilename) if active_fh else None
        
        active_rotation_enabled = False
        active_max_bytes = None
        active_backup_count = None
        active_compression_enabled = False
        
        if active_fh:
            if isinstance(active_fh, logging.handlers.RotatingFileHandler):
                active_rotation_enabled = True
                active_max_bytes = getattr(active_fh, "maxBytes", 10485760)
                active_backup_count = getattr(active_fh, "backupCount", 5)
                active_compression_enabled = "Gzipped" in active_fh.__class__.__name__
                
        # Get expected file path from config
        expected_file_path = None
        if config_path and os.path.exists(config_path):
            try:
                import configparser
                config = configparser.ConfigParser()
                config.read(config_path)
                if "logging" in config:
                    expected_file_path = config["logging"].get("file_path", None)
                if not expected_file_path and "server" in config:
                    expected_file_path = config["server"].get("log_file", None)
            except Exception:
                pass
                
        if logging_mode in ("both", "file"):
            if not expected_file_path:
                expected_file_path = logging_relative_path
            if expected_file_path:
                expected_file_path = os.path.abspath(expected_file_path)
        else:
            expected_file_path = None
            
        # Compare
        logging_diff = False
        if logging_mode != active_mode:
            logging_diff = True
        elif expected_file_path and active_file_path and os.path.normpath(expected_file_path) != os.path.normpath(active_file_path):
            logging_diff = True
        elif (expected_file_path is None) != (active_file_path is None):
            logging_diff = True
        elif logging_rotation_enabled != active_rotation_enabled:
            logging_diff = True
        elif logging_rotation_enabled and (logging_rotation_max_bytes != active_max_bytes):
            logging_diff = True
        elif logging_rotation_enabled and (logging_rotation_backup_count != active_backup_count):
            logging_diff = True
        elif logging_rotation_enabled and (logging_compression_enabled != active_compression_enabled):
            logging_diff = True
            
        if logging_diff:
            restart_required = True
            restart_reasons.append("logging")
            
    except Exception as e:
        logger.error(f"Error checking active logging diff: {e}")

    res = {c.name: getattr(settings, c.name) for c in settings.__table__.columns}
    res["has_gui_password"] = bool(settings.gui_password)
    res["gui_password"] = None
    res["cloudhub_tunnel_secret"] = None
    res["gui_port"] = gui_port
    res["restart_required"] = restart_required
    res["restart_reasons"] = restart_reasons
    
    # Populate logging configuration fields
    res["logging_mode"] = logging_mode
    res["logging_storage_id"] = logging_storage_id
    res["logging_relative_path"] = logging_relative_path
    res["logging_rotation_enabled"] = logging_rotation_enabled
    res["logging_rotation_max_bytes"] = logging_rotation_max_bytes
    res["logging_rotation_backup_count"] = logging_rotation_backup_count
    res["logging_compression_enabled"] = logging_compression_enabled
    res["logging_retention_days"] = logging_retention_days
    res["logging_timestamp_tz"] = logging_timestamp_tz
    res["access_log_path"] = access_log_path
    res["access_log_enabled"] = access_log_enabled
    res["access_log_ignore_media"] = access_log_ignore_media
    res["language"] = language
    res["theme"] = theme
    res["bind_address"] = bind_address
    res["http_port"] = http_port
    res["https_port"] = https_port
    res["ssl_enabled"] = ssl_enabled
    res["force_https_redirect"] = force_https_redirect
    res["ssl_mode"] = ssl_mode
    res["ssl_domain"] = ssl_domain
    res["ssl_email"] = ssl_email
    res["ssl_challenge_type"] = ssl_challenge_type
    res["ssl_auto_renew"] = ssl_auto_renew
    res["auto_reload_ssl_services"] = auto_reload_ssl_services
    res["notifications"] = notifications_data
    res["watchdog"] = watchdog_data
    
    discovery_beacon_enabled = getattr(settings, "discovery_beacon_enabled", None)
    if discovery_beacon_enabled is None:
        if config_path and os.path.exists(config_path):
            try:
                import configparser
                cp = configparser.ConfigParser()
                cp.read(config_path)
                if "network" in cp and "discovery_beacon_enabled" in cp["network"]:
                    discovery_beacon_enabled = cp["network"].getboolean("discovery_beacon_enabled", fallback=True)
            except Exception:
                pass
    if discovery_beacon_enabled is None:
        discovery_beacon_enabled = True
    res["discovery_beacon_enabled"] = bool(discovery_beacon_enabled)
    b_std = str(getattr(settings, "broadcast_standard", None) or "50hz").strip().lower()
    if b_std not in ("50hz", "60hz"):
        b_std = "50hz"
    res["broadcast_standard"] = b_std
    dl_fmt = getattr(settings, "default_decklink_format", None)
    if dl_fmt is None:
        res["default_decklink_format"] = "Hi59" if b_std == "60hz" else "Hi50"
    else:
        res["default_decklink_format"] = str(dl_fmt).strip()
    res["ha_node_id"] = getattr(settings, "ha_node_id", None)
    res["ha_weight"] = int(getattr(settings, "ha_weight", 100) or 100)
    res["ha_ssl_trigger_key"] = getattr(settings, "ha_ssl_trigger_key", None)

    # Resolve primary LAN IP for node identification & scraper targets
    primary_ip = None
    try:
        from core.network_inspector import get_network_interfaces
        ifaces = get_network_interfaces()
        for iface in ifaces:
            if iface.get("is_default_gateway") and iface.get("ipv4_addresses"):
                primary_ip = iface["ipv4_addresses"][0]["address"]
                break
        if not primary_ip:
            for iface in ifaces:
                if not iface.get("is_loopback") and iface.get("is_up") and iface.get("ipv4_addresses"):
                    primary_ip = iface["ipv4_addresses"][0]["address"]
                    break
    except Exception as e:
        logger.debug(f"Could not determine primary IP: {e}")
    res["primary_ip"] = primary_ip
    
    return SettingsResponse(**res).model_dump()


@app.get("/settings")
@app.get("/api/settings")
def get_settings(request: Request, db: Session = Depends(get_db)):
    from database.models import SystemSettings
    settings = db.query(SystemSettings).first()
    if not settings:
        settings = SystemSettings()
        db.add(settings)
        db.commit()
        db.refresh(settings)
    
    current_port = request.url.port if request else None
    payload = make_settings_response(settings, current_request_port=current_port)
    ctx = AuthzContext.from_request(request) if request else AuthzContext.owner()
    return redact_settings_dict(payload, ctx.domain_level("settings"))
    
    # Backwards compatibility auto-normalization for pre-existing rows
    dirty = False
    if settings.lcd_alias is None:
        settings.lcd_alias = "NODE-01"
        dirty = True
    if settings.lcd_brightness is None:
        settings.lcd_brightness = 100
        dirty = True
    if settings.lcd_dim_brightness is None:
        settings.lcd_dim_brightness = 20
        dirty = True
    if settings.lcd_dim_timeout is None:
        settings.lcd_dim_timeout = 30
        dirty = True
    if settings.lcd_led0_profile is None:
        settings.lcd_led0_profile = "heartbeat"
        dirty = True
    if settings.lcd_led1_profile is None:
        settings.lcd_led1_profile = "streams"
        dirty = True
    if settings.lcd_led2_profile is None:
        settings.lcd_led2_profile = "tasks"
        dirty = True
    if settings.lcd_led3_profile is None:
        settings.lcd_led3_profile = "alert"
        dirty = True
        
    if dirty:
        db.commit()
        db.refresh(settings)
        
    return make_settings_response(settings)




def is_port_in_use_by_os(port: int, host: str = "0.0.0.0") -> bool:
    import socket
    active_port = int(os.environ.get("ACTIVE_PORT", 8000))
    if port == active_port:
        return False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((host, port))
            return False
        except socket.error:
            return True


def is_port_allocated_in_db(port: int, db: Session) -> bool:
    from database.models import MediaProcess
    processes = db.query(MediaProcess).all()
    port_str = str(port)

    def extract_ports(cfg):
        ports = []
        if not cfg:
            return ports
        if isinstance(cfg, list):
            for item in cfg:
                if isinstance(item, dict) and "port" in item:
                    try:
                        ports.append(str(item["port"]))
                    except (ValueError, TypeError):
                        pass
        elif isinstance(cfg, dict):
            if "port" in cfg:
                try:
                    ports.append(str(cfg["port"]))
                except (ValueError, TypeError):
                    pass
            for key in ["input1", "input2"]:
                if key in cfg and isinstance(cfg[key], dict) and "port" in cfg[key]:
                    try:
                        ports.append(str(cfg[key]["port"]))
                    except (ValueError, TypeError):
                        pass
        return ports

    for p in processes:
        if port_str in extract_ports(p.input_config) or port_str in extract_ports(p.output_config):
            return True
    return False


def check_media_process_port_conflicts(input_config: dict, output_config: list, db: Optional[Session] = None, service_id: Optional[int] = None):
    from utils.port_validator import validate_service_port_conflicts, get_gui_reserved_ports
    gui_ports = get_gui_reserved_ports()
    if db is not None:
        validate_service_port_conflicts(
            db=db,
            service_id=service_id,
            service_name="Service",
            service_type="ffmpeg_stream",
            config={},
            input_config=input_config,
            output_config=output_config
        )
    else:
        # Fallback basic GUI port check
        def extract_ports(cfg):
            ports = []
            if not cfg: return ports
            if isinstance(cfg, list):
                for item in cfg:
                    if isinstance(item, dict) and "port" in item:
                        try: ports.append(int(item["port"]))
                        except (ValueError, TypeError): pass
            elif isinstance(cfg, dict):
                if "port" in cfg:
                    try: ports.append(int(cfg["port"]))
                    except (ValueError, TypeError): pass
                for key in ["input1", "input2"]:
                    if key in cfg and isinstance(cfg[key], dict) and "port" in cfg[key]:
                        try: ports.append(int(cfg[key]["port"]))
                        except (ValueError, TypeError): pass
            return ports

        for p in extract_ports(input_config) + extract_ports(output_config):
            if p in gui_ports:
                raise HTTPException(
                    status_code=400,
                    detail=f"Port {p} is reserved for the GUI web panel."
                )


@app.post("/settings")
@app.post("/api/settings")
def update_settings(settings_in: SettingsUpdate, request: Request, db: Session = Depends(get_db)):
    if settings_in.language is not None:
        if settings_in.language not in SUPPORTED_LANGUAGES:
            raise HTTPException(status_code=400, detail="Invalid language code")
        
        config_path = os.environ.get("CONFIG_FILE_PATH")
        if not config_path:
            config_path = "ffmpeg-gui.conf"
            
        import configparser
        config = configparser.ConfigParser()
        if os.path.exists(config_path):
            config.read(config_path)
            
        if "general" not in config:
            config["general"] = {}
        config["general"]["language"] = settings_in.language
        
        with open(config_path, "w") as f:
            config.write(f)
    if settings_in.theme is not None:
        if settings_in.theme not in ['studio-dark', 'cyberpunk', 'nordic-frost', 'broadcast-light', 'warm-paper']:
            raise HTTPException(status_code=400, detail="Invalid theme name")
        
        config_path = os.environ.get("CONFIG_FILE_PATH")
        if not config_path:
            config_path = "ffmpeg-gui.conf"
            
        import configparser
        config = configparser.ConfigParser()
        if os.path.exists(config_path):
            config.read(config_path)
            
        if "general" not in config:
            config["general"] = {}
        config.set('general', 'theme', settings_in.theme)
        
        with open(config_path, "w") as f:
            config.write(f)
    if settings_in.gui_port is not None:
        if settings_in.gui_port < 1 or settings_in.gui_port > 65535:
            raise HTTPException(status_code=400, detail="Port must be between 1 and 65535.")
        if is_port_allocated_in_db(settings_in.gui_port, db):
            raise HTTPException(status_code=400, detail=f"Port {settings_in.gui_port} is already configured in one of the media processes.")
        if is_port_in_use_by_os(settings_in.gui_port):
            raise HTTPException(status_code=400, detail=f"Port {settings_in.gui_port} is already in use on the system.")
            
        config_path = os.environ.get("CONFIG_FILE_PATH")
        if config_path and os.path.exists(config_path):
            import configparser
            config = configparser.ConfigParser()
            config.read(config_path)
            if "server" not in config:
                config["server"] = {}
            config["server"]["port"] = str(settings_in.gui_port)
            with open(config_path, "w") as f:
                config.write(f)

    # ── Handle Logging Settings update ──
    logging_fields = [
        "logging_mode",
        "logging_storage_id",
        "logging_relative_path",
        "logging_rotation_enabled",
        "logging_rotation_max_bytes",
        "logging_rotation_backup_count",
        "logging_compression_enabled",
        "logging_retention_days",
        "access_log_path",
        "access_log_enabled",
        "access_log_ignore_media",
    ]
    
    has_logging_updates = any(getattr(settings_in, field) is not None for field in logging_fields)
    
    if has_logging_updates:
        config_path = os.environ.get("CONFIG_FILE_PATH")
        if not config_path:
            config_path = "ffmpeg-gui.conf"
            
        import configparser
        config = configparser.ConfigParser()
        if os.path.exists(config_path):
            config.read(config_path)
            
        if "logging" not in config:
            config["logging"] = {}
            
        if settings_in.logging_mode is not None:
            config["logging"]["mode"] = settings_in.logging_mode
            # Synchronize system task active state
            from database.models import ScheduledTask
            from utils.cron_helper import CronHelper
            sys_task = db.query(ScheduledTask).filter(ScheduledTask.command == "system://log_rotate").first()
            if sys_task:
                is_active = settings_in.logging_mode in ("file", "both")
                sys_task.is_active = is_active
                sys_task.next_run = CronHelper.get_next_run("0 0 * * *") if is_active else None
            
            
        existing_rel_path = config["logging"].get("relative_path", "ffmpeg-gui.log")
        rel_path = settings_in.logging_relative_path if settings_in.logging_relative_path is not None else existing_rel_path
        if settings_in.logging_relative_path is not None:
            config["logging"]["relative_path"] = settings_in.logging_relative_path
            
        # Check if we have storage_id (either from input or from config file) to resolve absolute file_path
        storage_id_to_use = settings_in.logging_storage_id
        if storage_id_to_use is None:
            conf_storage_id = config["logging"].get("storage_id", "")
            if conf_storage_id.strip():
                try:
                    storage_id_to_use = int(conf_storage_id)
                except ValueError:
                    pass
                    
        if storage_id_to_use is not None:
            storage = db.query(Storage).filter(Storage.id == storage_id_to_use).first()
            if not storage or storage.type != "logs":
                raise HTTPException(status_code=400, detail="Invalid storage type selected for logging. Must be of type 'logs'.")
            if settings_in.logging_storage_id is not None:
                config["logging"]["storage_id"] = str(settings_in.logging_storage_id)
            if settings_in.logging_storage_id is not None or settings_in.logging_relative_path is not None:
                resolved_file_path = os.path.abspath(os.path.join(storage.path, rel_path))
                config["logging"]["file_path"] = resolved_file_path
                
        if settings_in.logging_rotation_enabled is not None:
            config["logging"]["rotation_enabled"] = str(settings_in.logging_rotation_enabled).lower()
        if settings_in.logging_rotation_max_bytes is not None:
            config["logging"]["rotation_max_bytes"] = str(settings_in.logging_rotation_max_bytes)
        if settings_in.logging_rotation_backup_count is not None:
            config["logging"]["rotation_backup_count"] = str(settings_in.logging_rotation_backup_count)
        if settings_in.logging_compression_enabled is not None:
            config["logging"]["compression_enabled"] = str(settings_in.logging_compression_enabled).lower()
        if settings_in.logging_retention_days is not None:
            config["logging"]["retention_days"] = str(settings_in.logging_retention_days)
        if settings_in.logging_timestamp_tz is not None:
            config["logging"]["timestamp_tz"] = settings_in.logging_timestamp_tz
        if settings_in.access_log_path is not None:
            config["logging"]["access_log_path"] = str(settings_in.access_log_path)
        if settings_in.access_log_enabled is not None:
            config["logging"]["access_log_enabled"] = str(settings_in.access_log_enabled).lower()
        if settings_in.access_log_ignore_media is not None:
            config["logging"]["access_log_ignore_media"] = str(settings_in.access_log_ignore_media).lower()
            
        with open(config_path, "w") as f:
            config.write(f)

    # ── Handle Notification Settings update ──
    if settings_in.notifications is not None:
        config_path = os.environ.get("CONFIG_FILE_PATH")
        if not config_path:
            config_path = "ffmpeg-gui.conf"

        import configparser
        config = configparser.ConfigParser()
        if os.path.exists(config_path):
            config.read(config_path)

        if "notifications" not in config:
            config["notifications"] = {}

        notif_update = settings_in.notifications
        for field, val in notif_update.model_dump(exclude_unset=True).items():
            if val is not None:
                if field == "smtp_password":
                    if val != "*****":
                        config["notifications"]["smtp_password"] = str(val)
                elif isinstance(val, bool):
                    config["notifications"][field] = str(val).lower()
                else:
                    config["notifications"][field] = str(val)

        with open(config_path, "w") as f:
            config.write(f)

        notification_manager.load_config(dict(config["notifications"]))

    # ── Handle Watchdog Settings update ──
    if settings_in.watchdog is not None:
        config_path = os.environ.get("CONFIG_FILE_PATH")
        if not config_path:
            config_path = "ffmpeg-gui.conf"

        import configparser
        config = configparser.ConfigParser()
        if os.path.exists(config_path):
            config.read(config_path)

        if "watchdog" not in config:
            config["watchdog"] = {}

        wd_update = settings_in.watchdog
        for field, val in wd_update.model_dump(exclude_unset=True).items():
            if val is not None:
                config["watchdog"][field] = str(val)

        with open(config_path, "w") as f:
            config.write(f)

    # ── Handle Network & SSL Settings update ──
    network_ssl_fields = [
        "bind_address", "http_port", "https_port", "ssl_enabled",
        "force_https_redirect", "ssl_mode", "ssl_domain", "ssl_email",
        "ssl_challenge_type", "ssl_auto_renew", "discovery_beacon_enabled"
    ]
    has_net_ssl_updates = any(getattr(settings_in, field) is not None for field in network_ssl_fields)

    if has_net_ssl_updates:
        from services.cert_manager import CertificateManager
        cert_mgr = CertificateManager()

        if settings_in.ssl_enabled is True:
            cert_status = cert_mgr.get_cert_status()
            if not cert_status["valid"]:
                raise HTTPException(
                    status_code=400,
                    detail="Cannot enable HTTPS encryption without a valid active SSL certificate and keypair."
                )

        config_path = os.environ.get("CONFIG_FILE_PATH")
        if not config_path:
            config_path = "ffmpeg-gui.conf"

        import configparser
        config = configparser.ConfigParser()
        if os.path.exists(config_path):
            config.read(config_path)

        if "network" not in config:
            config["network"] = {}
        if "ssl" not in config:
            config["ssl"] = {}

        if settings_in.bind_address is not None:
            config["network"]["bind_address"] = settings_in.bind_address
        if settings_in.http_port is not None:
            config["network"]["http_port"] = str(settings_in.http_port)
            if "server" not in config: config["server"] = {}
            config["server"]["port"] = str(settings_in.http_port)
        if settings_in.https_port is not None:
            config["network"]["https_port"] = str(settings_in.https_port)
        if settings_in.ssl_enabled is not None:
            config["network"]["ssl_enabled"] = str(settings_in.ssl_enabled).lower()
        if settings_in.force_https_redirect is not None:
            config["network"]["force_https_redirect"] = str(settings_in.force_https_redirect).lower()
        if settings_in.discovery_beacon_enabled is not None:
            config["network"]["discovery_beacon_enabled"] = str(settings_in.discovery_beacon_enabled).lower()

        if settings_in.ssl_mode is not None:
            config["ssl"]["mode"] = settings_in.ssl_mode
        if settings_in.ssl_domain is not None:
            config["ssl"]["domain"] = settings_in.ssl_domain
        if settings_in.ssl_email is not None:
            config["ssl"]["email"] = settings_in.ssl_email
        if settings_in.ssl_challenge_type is not None:
            config["ssl"]["challenge_type"] = settings_in.ssl_challenge_type
        if settings_in.ssl_auto_renew is not None:
            config["ssl"]["auto_renew"] = str(settings_in.ssl_auto_renew).lower()
        if settings_in.auto_reload_ssl_services is not None:
            config["ssl"]["auto_reload_ssl_services"] = str(settings_in.auto_reload_ssl_services).lower()

        with open(config_path, "w") as f:
            config.write(f)

        # Synchronize System Task #2 (SSL Auto-Renewal Routine) active status
        from database.models import ScheduledTask
        from utils.cron_helper import CronHelper
        from services.cert_manager import CertificateManager
        cert_mgr = CertificateManager()
        cert_status = cert_mgr.get_cert_status()

        ssl_sys_task = db.query(ScheduledTask).filter(ScheduledTask.command == "system://ssl_renew").first()
        if ssl_sys_task:
            mode = config["ssl"].get("mode", "disabled")
            auto_renew_str = config["ssl"].get("auto_renew", "true").lower()
            auto_renew = auto_renew_str in ("true", "1", "yes")
            is_active = (mode == "acme" and auto_renew and cert_status.get("valid", False) and cert_status.get("mode") == "acme")
            ssl_sys_task.is_active = is_active
            ssl_sys_task.next_run = CronHelper.get_next_run("0 3 * * *") if is_active else None
            db.commit()

    from database.models import SystemSettings
    settings = db.query(SystemSettings).first()
    if not settings:
        settings = SystemSettings()
        db.add(settings)
    
    if settings_in.node_name is not None: settings.node_name = settings_in.node_name
    if settings_in.lcd_alias is not None: settings.lcd_alias = settings_in.lcd_alias
    if settings_in.gui_password is not None:
        if settings_in.gui_password.strip() == "":
            settings.gui_password = None
        else:
            settings.gui_password = settings_in.gui_password
    if settings_in.logo_text is not None: settings.logo_text = settings_in.logo_text
    if settings_in.logo_path is not None:
        if settings_in.logo_path.strip() == "":
            settings.logo_path = None
        else:
            settings.logo_path = settings_in.logo_path
    if settings_in.accent_color is not None: settings.accent_color = settings_in.accent_color
    if settings_in.auto_reload_ssl_services is not None: settings.auto_reload_ssl_services = settings_in.auto_reload_ssl_services
    if settings_in.broadcast_standard is not None:
        b_std_clean = str(settings_in.broadcast_standard).strip().lower()
        if b_std_clean not in ("50hz", "60hz"):
            raise HTTPException(status_code=400, detail="broadcast_standard must be '50hz' or '60hz'")
        settings.broadcast_standard = b_std_clean
    if settings_in.default_decklink_format is not None:
        settings.default_decklink_format = str(settings_in.default_decklink_format).strip()
    
    lcd_core_changed = (
        (settings_in.lcd_enabled is not None and settings_in.lcd_enabled != settings.lcd_enabled) or
        (settings_in.lcd_port is not None and settings_in.lcd_port != settings.lcd_port) or
        (settings_in.lcd_model is not None and settings_in.lcd_model != settings.lcd_model)
    )

    if settings_in.lcd_enabled is not None: settings.lcd_enabled = settings_in.lcd_enabled
    if settings_in.lcd_port is not None: settings.lcd_port = settings_in.lcd_port
    if settings_in.lcd_model is not None: settings.lcd_model = settings_in.lcd_model
    if settings_in.lcd_brightness is not None: settings.lcd_brightness = settings_in.lcd_brightness
    if settings_in.lcd_dim_brightness is not None: settings.lcd_dim_brightness = settings_in.lcd_dim_brightness
    if settings_in.lcd_dim_timeout is not None: settings.lcd_dim_timeout = settings_in.lcd_dim_timeout
    if settings_in.lcd_led0_profile is not None: settings.lcd_led0_profile = settings_in.lcd_led0_profile
    if settings_in.lcd_led1_profile is not None: settings.lcd_led1_profile = settings_in.lcd_led1_profile
    if settings_in.lcd_led2_profile is not None: settings.lcd_led2_profile = settings_in.lcd_led2_profile
    if settings_in.lcd_led3_profile is not None: settings.lcd_led3_profile = settings_in.lcd_led3_profile

    if settings_in.brute_force_enabled is not None: settings.brute_force_enabled = settings_in.brute_force_enabled
    if settings_in.brute_force_max_attempts is not None: settings.brute_force_max_attempts = settings_in.brute_force_max_attempts
    if settings_in.brute_force_window_seconds is not None: settings.brute_force_window_seconds = settings_in.brute_force_window_seconds
    if settings_in.brute_force_lockout_seconds is not None: settings.brute_force_lockout_seconds = settings_in.brute_force_lockout_seconds
    if settings_in.brute_force_whitelist is not None: settings.brute_force_whitelist = settings_in.brute_force_whitelist

    if settings_in.thermal_warning_threshold is not None: settings.thermal_warning_threshold = settings_in.thermal_warning_threshold
    if settings_in.thermal_critical_threshold is not None: settings.thermal_critical_threshold = settings_in.thermal_critical_threshold
    if settings_in.thermal_active_protection is not None: settings.thermal_active_protection = settings_in.thermal_active_protection
    if settings_in.discovery_beacon_enabled is not None: settings.discovery_beacon_enabled = settings_in.discovery_beacon_enabled
    if settings_in.cloudhub_enabled is not None: settings.cloudhub_enabled = settings_in.cloudhub_enabled
    if settings_in.cloudhub_url is not None:
        settings.cloudhub_url = settings_in.cloudhub_url.strip().rstrip("/") if settings_in.cloudhub_url else None
    if settings_in.cloudhub_sso_enabled is not None: settings.cloudhub_sso_enabled = settings_in.cloudhub_sso_enabled
    if settings_in.metrics_exporter_enabled is not None: settings.metrics_exporter_enabled = settings_in.metrics_exporter_enabled
    if settings_in.metrics_exporter_token is not None:
        settings.metrics_exporter_token = settings_in.metrics_exporter_token.strip() if settings_in.metrics_exporter_token else None
    if settings_in.metrics_exporter_allowed_ips is not None:
        settings.metrics_exporter_allowed_ips = settings_in.metrics_exporter_allowed_ips.strip() if settings_in.metrics_exporter_allowed_ips else None
    if settings_in.ha_weight is not None:
        settings.ha_weight = max(1, min(10000, int(settings_in.ha_weight)))
    if settings_in.ha_ssl_trigger_key is not None:
        clean_ssl_key = settings_in.ha_ssl_trigger_key.strip()
        if not clean_ssl_key:
            settings.ha_ssl_trigger_key = None
        else:
            from database.models import HATrigger
            trig_exists = db.query(HATrigger).filter(HATrigger.key == clean_ssl_key).first()
            if not trig_exists:
                raise HTTPException(status_code=400, detail=f"Unknown HA trigger key for SSL ownership: '{clean_ssl_key}'")
            settings.ha_ssl_trigger_key = clean_ssl_key

    db.commit()
    db.refresh(settings)
    invalidate_gui_password_cache()

    global cloud_tunnel_client
    if settings_in.cloudhub_enabled is not None:
        if settings.cloudhub_enabled and cloud_tunnel_client is None:
            from core.cloud_tunnel_client import CloudTunnelClient
            cloud_tunnel_client = CloudTunnelClient(asgi_app=app, db_session_factory=SessionLocal)
        if cloud_tunnel_client:
            _schedule_cloudhub_tunnel_transition(cloud_tunnel_client, bool(settings.cloudhub_enabled))

    global discovery_beacon_service
    if settings.discovery_beacon_enabled:
        if discovery_beacon_service is None or not discovery_beacon_service.is_running():
            try:
                discovery_beacon_service = _create_discovery_beacon_service()
                discovery_beacon_service.start()
            except Exception as e:
                logger.warning(f"Failed to start discovery beacon: {e}")
    else:
        if discovery_beacon_service:
            try:
                discovery_beacon_service.stop()
            except Exception:
                pass
            discovery_beacon_service = None

    from core.hardware_health import hardware_health_manager
    hardware_health_manager.configure(
        warning_threshold_c=settings.thermal_warning_threshold,
        critical_threshold_c=settings.thermal_critical_threshold,
        active_protection=settings.thermal_active_protection
    )


    security_guard.configure(
        enabled=settings.brute_force_enabled,
        max_attempts=settings.brute_force_max_attempts,
        window_seconds=settings.brute_force_window_seconds,
        lockout_seconds=settings.brute_force_lockout_seconds,
        whitelist=settings.brute_force_whitelist or ""
    )

    global lcd_manager
    if lcd_core_changed:
        if lcd_manager:
            try:
                lcd_manager.stop()
            except Exception:
                pass
            lcd_manager = None
        
        if settings.lcd_enabled:
            try:
                from core.lcd.manager import LCDManager
                lcd_manager = LCDManager(
                    db_session_factory=SessionLocal,
                    process_manager=process_manager,
                    task_manager=task_manager,
                    port=settings.lcd_port
                )
                lcd_manager.start()
            except Exception:
                pass
    else:
        if _is_lcd_connected(lcd_manager):
            if settings_in.lcd_brightness is not None:
                lcd_manager.active_brightness = settings_in.lcd_brightness
                try:
                    lcd_manager._register_activity()
                except Exception:
                    pass
            if settings_in.lcd_dim_brightness is not None:
                lcd_manager.dim_brightness = settings_in.lcd_dim_brightness
            if settings_in.lcd_dim_timeout is not None:
                lcd_manager.dim_timeout = settings_in.lcd_dim_timeout
            if settings_in.lcd_led0_profile is not None:
                lcd_manager.lcd_led0_profile = settings_in.lcd_led0_profile
            if settings_in.lcd_led1_profile is not None:
                lcd_manager.lcd_led1_profile = settings_in.lcd_led1_profile
            if settings_in.lcd_led2_profile is not None:
                lcd_manager.lcd_led2_profile = settings_in.lcd_led2_profile
            if settings_in.lcd_led3_profile is not None:
                lcd_manager.lcd_led3_profile = settings_in.lcd_led3_profile

    actor_info = audit_logger.extract_actor_info(request)
    updated_fields = [k for k, v in settings_in.dict(exclude_unset=True).items() if v is not None]
    audit_logger.log(
        action="SETTINGS_UPDATE",
        target_type="settings",
        target_id="system",
        target_name="System Settings",
        channel=actor_info["channel"],
        username=actor_info["username"],
        ip_address=actor_info["ip_address"],
        changes=f"Updated keys: {', '.join(updated_fields)}" if updated_fields else "no changes",
    )

    return make_settings_response(settings)



def execute_system_restart():
    import time
    import os
    set_reload_mode(True)
    time.sleep(2.5) # Wait 2.5s to let the API response flush completely
    logger.warning("Restart triggered from Web UI (Warm Reload). Terminating process now...")
    os._exit(0)


@app.post("/settings/restart")
def restart_panel(request: Request, background_tasks: BackgroundTasks):
    actor_info = audit_logger.extract_actor_info(request)
    try:
        audit_logger.log(
            action="SYSTEM_RESTART_REQUESTED",
            target_type="system",
            target_id="daemon",
            target_name="ffmpeg-gui",
            channel=actor_info["channel"],
            username=actor_info["username"],
            ip_address=actor_info["ip_address"],
            details="Panel warm restart requested via API",
            relay_to_cloudhub=False,
        )
    except Exception as audit_err:
        logger.debug(f"Audit log failed for restart_panel: {audit_err}")
    background_tasks.add_task(execute_system_restart)
    return {"status": "ok", "message": "Panel is restarting"}


@app.post("/notifications/test")
@app.post("/api/notifications/test")
def send_test_notification(payload: Optional[Dict[str, Any]] = Body(None)):
    success, msg = notification_manager.send_test_email(override_config=payload)
    if not success:
        raise HTTPException(status_code=400, detail=msg)
    return {"success": success, "message": msg}

@app.post("/api/backup/export")
def export_backup_json(req: BackupExportRequest, db: Session = Depends(get_db)):
    sections = {}
    config_path = os.environ.get("CONFIG_FILE_PATH") or "ffmpeg-gui.conf"
    import configparser
    config = configparser.ConfigParser()
    if os.path.exists(config_path):
        config.read(config_path)

    from database.models import SystemSettings
    sys_settings = db.query(SystemSettings).first()

    # 1. General Panel
    if req.gui_general:
        gen_dict = {}
        if "general" in config:
            for k in ["language", "theme", "node_name", "logo_text", "lcd_alias", "gui_password", "auto_restart_panel"]:
                if k in config["general"]:
                    gen_dict[k] = config["general"][k]
        if sys_settings:
            if sys_settings.node_name: gen_dict["node_name"] = sys_settings.node_name
            if sys_settings.logo_text: gen_dict["logo_text"] = sys_settings.logo_text
            if sys_settings.lcd_alias: gen_dict["lcd_alias"] = sys_settings.lcd_alias
            if sys_settings.gui_password: gen_dict["gui_password"] = sys_settings.gui_password
            if sys_settings.accent_color: gen_dict["accent_color"] = sys_settings.accent_color
            if sys_settings.logo_path: gen_dict["logo_path"] = sys_settings.logo_path
            if getattr(sys_settings, "broadcast_standard", None):
                gen_dict["broadcast_standard"] = sys_settings.broadcast_standard
            if getattr(sys_settings, "default_decklink_format", None) is not None:
                gen_dict["default_decklink_format"] = sys_settings.default_decklink_format
        sections["gui_general"] = gen_dict

    # 2. Network & SSL
    if req.gui_network_ssl:
        net_dict = {}
        if "general" in config:
            for k in ["bind_address", "gui_port", "http_port", "https_port", "ssl_enabled", "force_https_redirect", "ssl_mode", "ssl_domain", "ssl_email", "ssl_challenge_type", "auto_reload_ssl_services"]:
                if k in config["general"]:
                    net_dict[k] = config["general"][k]
        if "network" in config and "discovery_beacon_enabled" in config["network"]:
            net_dict["discovery_beacon_enabled"] = config["network"]["discovery_beacon_enabled"]
        if sys_settings and sys_settings.auto_reload_ssl_services is not None:
            net_dict["auto_reload_ssl_services"] = str(sys_settings.auto_reload_ssl_services).lower()
        if sys_settings and sys_settings.discovery_beacon_enabled is not None:
            net_dict["discovery_beacon_enabled"] = str(sys_settings.discovery_beacon_enabled).lower()
        if sys_settings:
            if sys_settings.cloudhub_url: net_dict["cloudhub_url"] = sys_settings.cloudhub_url
            if sys_settings.cloudhub_enabled is not None: net_dict["cloudhub_enabled"] = str(sys_settings.cloudhub_enabled).lower()
            if sys_settings.cloudhub_sso_enabled is not None: net_dict["cloudhub_sso_enabled"] = str(sys_settings.cloudhub_sso_enabled).lower()
            if sys_settings.cloudhub_node_id: net_dict["cloudhub_node_id"] = sys_settings.cloudhub_node_id
            if sys_settings.cloudhub_org_name: net_dict["cloudhub_org_name"] = sys_settings.cloudhub_org_name
            if sys_settings.cloudhub_group_name: net_dict["cloudhub_group_name"] = sys_settings.cloudhub_group_name
        sections["gui_network_ssl"] = net_dict

    # 3. LCD Display
    if req.lcd_display:
        lcd_dict = {}
        if sys_settings:
            lcd_dict = {
                "lcd_enabled": str(sys_settings.lcd_enabled).lower() if sys_settings.lcd_enabled is not None else "false",
                "lcd_port": sys_settings.lcd_port or "/dev/ttyACM0",
                "lcd_model": sys_settings.lcd_model or "cfa635",
                "lcd_brightness": str(sys_settings.lcd_brightness) if sys_settings.lcd_brightness is not None else "100",
                "lcd_dim_brightness": str(sys_settings.lcd_dim_brightness) if sys_settings.lcd_dim_brightness is not None else "20",
                "lcd_dim_timeout": str(sys_settings.lcd_dim_timeout) if sys_settings.lcd_dim_timeout is not None else "30",
                "lcd_led0_profile": sys_settings.lcd_led0_profile or "heartbeat",
                "lcd_led1_profile": sys_settings.lcd_led1_profile or "streams",
                "lcd_led2_profile": sys_settings.lcd_led2_profile or "tasks",
                "lcd_led3_profile": sys_settings.lcd_led3_profile or "alert"
            }
        elif "lcd" in config:
            lcd_dict = dict(config["lcd"])
        elif "general" in config:
            for k in ["lcd_enabled", "lcd_port", "lcd_model", "lcd_brightness", "lcd_dim_brightness", "lcd_dim_timeout", "lcd_led0_profile", "lcd_led1_profile", "lcd_led2_profile", "lcd_led3_profile"]:
                if k in config["general"]:
                    lcd_dict[k] = config["general"][k]
        sections["lcd_display"] = lcd_dict

    # 4. Logging & Retention
    if req.logging_retention:
        log_dict = {}
        if "general" in config:
            for k in ["logging_mode", "logging_storage_id", "logging_relative_path", "logging_rotation_enabled", "logging_rotation_max_bytes", "logging_rotation_backup_count", "logging_compression_enabled", "logging_retention_days", "logging_timestamp_tz"]:
                if k in config["general"]:
                    log_dict[k] = config["general"][k]
        sections["logging_retention"] = log_dict

    # 5. Watchdog & Grace Delay
    if req.watchdog_grace:
        wd_dict = {}
        if "watchdog" in config:
            wd_dict = dict(config["watchdog"])
        sections["watchdog_grace"] = wd_dict

    # 6. Notifications
    if req.notifications:
        notif_dict = {}
        if "notifications" in config:
            notif_dict = dict(config["notifications"])
            if "smtp_password" in notif_dict and notif_dict["smtp_password"]:
                notif_dict["smtp_password"] = "*****"
        sections["notifications"] = notif_dict

    # 7. Services (Universal: FFmpeg, MediaMTX Hubs, Icecast)
    if req.services:
        from database.models import Service
        procs = db.query(Service).filter(Service.service_type.notin_(["desktop", "kiosk_browser", "pipewire_hub"])).all()
        id_to_name = {svc.id: svc.name for svc in procs}
        serialized_services = []
        for p in procs:
            p_cfg = copy.deepcopy(p.config or {})
            sw_cfg = p_cfg.get("signal_watchdog")
            if isinstance(sw_cfg, dict) and sw_cfg.get("backup_service_id"):
                try:
                    b_name = id_to_name.get(int(sw_cfg["backup_service_id"]))
                    if not b_name:
                        b_svc = db.query(Service).get(int(sw_cfg["backup_service_id"]))
                        b_name = b_svc.name if b_svc else None
                    if b_name:
                        sw_cfg["backup_service_name"] = b_name
                except Exception:
                    pass
            serialized_services.append({
                "name": p.name,
                "service_type": p.service_type or "ffmpeg_stream",
                "config": p_cfg,
                "input_config": p.input_config,
                "output_config": p.output_config,
                "codec_config": p.codec_config,
                "filter_config": p.filter_config,
                "mediamtx_config": p.mediamtx_config,
                "icecast_config": p.icecast_config,
                "pipewire_config": p.pipewire_config,
                "auto_start": p.auto_start,
                "startup_order": p.startup_order,
                "startup_delay": p.startup_delay,
                "watchdog_enabled": p.watchdog_enabled,
                "watchdog_retries": p.watchdog_retries,
                "watchdog_circuit_breaker": getattr(p, "watchdog_circuit_breaker", True),
                "watchdog_min_speed": p.watchdog_min_speed,
                "watchdog_min_speed_duration": p.watchdog_min_speed_duration,
                "watchdog_max_memory_mb": p.watchdog_max_memory_mb,
                "watchdog_max_memory_duration": p.watchdog_max_memory_duration,
                "alias": p.alias,
                "network_timeout": p.network_timeout,
                "debug_mode": p.debug_mode,
                "allow_auto_start_deps": p.allow_auto_start_deps,
                "allow_auto_stop_deps": p.allow_auto_stop_deps,
                "software_type": p.software_type,
                "software_version": p.software_version,
                "ffmpeg_build_id": p.ffmpeg_build_id,
                "software_build_id": p.software_build_id,
                "is_shared_with_peers": getattr(p, "is_shared_with_peers", False),
                "allow_peer_lease": getattr(p, "allow_peer_lease", False),
                "log_storage_id": getattr(p, "log_storage_id", None),
            })
        sections["services"] = serialized_services

    # 7b. PipeWire Audio Hubs
    if getattr(req, "pipewire_hubs", True):
        from database.models import Service
        pw_hubs = db.query(Service).filter(Service.service_type == "pipewire_hub").all()
        sections["pipewire_hubs"] = [
            {
                "name": h.name,
                "service_type": "pipewire_hub",
                "config": h.config or {},
                "pipewire_config": (h.config or {}).get("pipewire_config", {}),
                "auto_start": h.auto_start,
                "startup_order": h.startup_order,
                "startup_delay": h.startup_delay,
                "watchdog_enabled": h.watchdog_enabled,
                "watchdog_retries": h.watchdog_retries,
                "alias": h.alias,
                "software_type": getattr(h, "software_type", "pipewire"),
                "software_version": getattr(h, "software_version", None),
                "software_build_id": getattr(h, "software_build_id", None),
                "is_shared_with_peers": getattr(h, "is_shared_with_peers", False),
                "allow_peer_lease": getattr(h, "allow_peer_lease", False),
                "log_storage_id": getattr(h, "log_storage_id", None),
            }
            for h in pw_hubs
        ]

    # 7c. Virtual Desktops
    if getattr(req, "virtual_desktops", True):
        from database.models import Service
        desktops = db.query(Service).filter(Service.service_type == "desktop").all()
        desktop_list = []
        for d in desktops:
            d_cfg = (d.config or {}).get("desktop_config", {})
            pw_svc_id = d_cfg.get("pipewire_service_id")
            pw_hub_name = None
            if pw_svc_id:
                try:
                    pw_svc = db.get(Service, int(pw_svc_id)) if hasattr(db, "get") else db.query(Service).get(int(pw_svc_id))
                    if pw_svc:
                        pw_hub_name = pw_svc.name
                except Exception:
                    pass
            desktop_list.append({
                "name": d.name,
                "service_type": "desktop",
                "config": d.config or {},
                "desktop_config": d_cfg,
                "pipewire_hub_name": pw_hub_name,
                "auto_start": d.auto_start,
                "startup_order": d.startup_order,
                "startup_delay": d.startup_delay,
                "watchdog_enabled": d.watchdog_enabled,
                "watchdog_retries": d.watchdog_retries,
                "alias": d.alias,
                "is_shared_with_peers": getattr(d, "is_shared_with_peers", False),
                "allow_peer_lease": getattr(d, "allow_peer_lease", False),
            })
        sections["virtual_desktops"] = desktop_list

    # 7c. Web Kiosks
    if getattr(req, "web_kiosks", True):
        from database.models import Service
        kiosks = db.query(Service).filter(Service.service_type == "kiosk_browser").all()
        kiosk_list = []
        for k in kiosks:
            k_cfg = (k.config or {}).get("kiosk_config", {})
            desk_id = k_cfg.get("desktop_service_id")
            desktop_name = None
            if desk_id:
                try:
                    desk_svc = db.get(Service, int(desk_id)) if hasattr(db, "get") else db.query(Service).get(int(desk_id))
                    if desk_svc:
                        desktop_name = desk_svc.name
                except Exception:
                    pass
            kiosk_list.append({
                "name": k.name,
                "service_type": "kiosk_browser",
                "config": k.config or {},
                "kiosk_config": k_cfg,
                "desktop_name": desktop_name,
                "auto_start": k.auto_start,
                "startup_order": k.startup_order,
                "startup_delay": k.startup_delay,
                "watchdog_enabled": k.watchdog_enabled,
                "watchdog_retries": k.watchdog_retries,
                "alias": k.alias,
                "is_shared_with_peers": getattr(k, "is_shared_with_peers", False),
                "allow_peer_lease": getattr(k, "allow_peer_lease", False),
            })
        sections["web_kiosks"] = kiosk_list

    # 8. Scheduled Tasks
    if req.tasks:
        tasks = db.query(ScheduledTask).filter(ScheduledTask.is_system == False).all()
        sections["tasks"] = [
            {
                "name": t.name,
                "input_config": t.input_config,
                "output_config": t.output_config,
                "codec_config": t.codec_config,
                "filter_config": t.filter_config,
                "ffmpeg_build_id": t.ffmpeg_build_id,
                "schedule_type": t.schedule_type,
                "schedule_cron": t.schedule_cron,
                "schedule_datetime": format_utc_iso(t.schedule_datetime),
                "duration_type": t.duration_type,
                "duration_seconds": t.duration_seconds,
                "duration_end_time": format_utc_iso(t.duration_end_time),
                "is_active": t.is_active,
                "retry_policy": t.retry_policy,
                "allow_auto_start_deps": getattr(t, "allow_auto_start_deps", True),
                "allow_auto_stop_deps": getattr(t, "allow_auto_stop_deps", True),
                "alias": t.alias,
            }
            for t in tasks
        ]

    # 9. Storage Volumes
    if req.storage_volumes:
        storages = db.query(Storage).all()
        sections["storage_volumes"] = [
            {
                "name": s.name,
                "path": s.path,
                "type": s.type,
                "is_default": s.is_default
            }
            for s in storages
        ]

    # 10. Software Engines & Compilations
    if req.software_engines:
        from database.models import FfmpegBuild
        builds = db.query(FfmpegBuild).all()
        sections["software_engines"] = [
            {
                "name": b.name,
                "software_type": b.software_type,
                "source_type": b.source_type,
                "version_tag": b.version_tag,
                "binary_path": b.binary_path,
                "system_path": b.system_path,
                "is_managed": b.is_managed,
                "build_options": b.build_options,
                "sdk_paths": b.sdk_paths,
                "is_default": b.is_default,
                "status": b.status,
            }
            for b in builds
        ]

    # 11. Peer Federation & Enlaces
    if getattr(req, "peer_federation", True):
        from database.models import PeerInboundKey, PeerRemoteNode
        inbound_keys = db.query(PeerInboundKey).all()
        remote_nodes = db.query(PeerRemoteNode).all()
        sections["peer_federation"] = {
            "inbound_keys": [
                {
                    "alias": k.alias,
                    "token_id": k.token_id,
                    "secret_key": k.secret_key,
                    "allowed_services": k.allowed_services,
                    "status": k.status,
                    "allow_ha_replication": bool(getattr(k, "allow_ha_replication", False)),
                    "ha_ssl_sync_enabled": bool(getattr(k, "ha_ssl_sync_enabled", False)),
                    "ha_group": getattr(k, "ha_group", None),
                    "ha_weight": getattr(k, "ha_weight", 100),
                    "node_role": getattr(k, "node_role", "member") or "member",
                }
                for k in inbound_keys
            ],
            "remote_nodes": [
                {
                    "name": n.name,
                    "base_url": n.base_url,
                    "token_id": n.token_id,
                    "secret_key": n.secret_key,
                    "allow_ha_replication": bool(getattr(n, "allow_ha_replication", False)),
                    "ha_ssl_sync_enabled": bool(getattr(n, "ha_ssl_sync_enabled", False)),
                    "ha_group": getattr(n, "ha_group", None),
                    "ha_weight": getattr(n, "ha_weight", 100),
                    "node_role": getattr(n, "node_role", "member") or "member",
                }
                for n in remote_nodes
            ]
        }

    # 12. High Availability (HA-1 / HA-3A) Triggers
    triggers = db.query(HATrigger).all()
    if triggers:
        sections["ha_triggers"] = [
            {
                "key": t.key,
                "name": t.name,
                "trigger_type": t.trigger_type,
                "target_ip": t.target_ip,
                "interface_name": t.interface_name,
                "hold_off_seconds": t.hold_off_seconds,
                "demote_grace_seconds": t.demote_grace_seconds,
                "flap_window_seconds": t.flap_window_seconds,
                "flap_threshold": t.flap_threshold,
                "health_enabled": bool(t.health_enabled),
                "election_heartbeat_interval_seconds": int(getattr(t, "election_heartbeat_interval_seconds", 2) or 2),
                "election_lease_ttl_seconds": int(getattr(t, "election_lease_ttl_seconds", 10) or 10),
                "election_preempt": bool(getattr(t, "election_preempt", False)),
                "election_peer_ids": getattr(t, "election_peer_ids", None),
            }
            for t in triggers
        ]

    return {
        "app": "ffmpeg-gui",
        "version": backend_version,
        "exported_at": datetime.datetime.utcnow().isoformat() + "Z",
        "sections": sections
    }


@app.post("/api/backup/import")
def import_backup_json(payload: BackupImportPayload, db: Session = Depends(get_db)):
    if payload.app != "ffmpeg-gui":
        raise HTTPException(status_code=400, detail="Invalid backup file app identifier")

    imported_summary = {
        "gui_general": False,
        "gui_network_ssl": False,
        "lcd_display": False,
        "logging_retention": False,
        "watchdog_grace": False,
        "services": 0,
        "pipewire_hubs": 0,
        "virtual_desktops": 0,
        "web_kiosks": 0,
        "tasks": 0,
        "storage_volumes": 0,
        "software_engines": 0,
        "peer_federation": {"inbound_keys": 0, "remote_nodes": 0},
        "notifications": False
    }
    sections = payload.sections or {}
    config_path = os.environ.get("CONFIG_FILE_PATH") or "ffmpeg-gui.conf"

    import configparser
    config = configparser.ConfigParser()
    if os.path.exists(config_path):
        config.read(config_path)

    if "general" not in config:
        config["general"] = {}
    if "lcd" not in config:
        config["lcd"] = {}
    if "watchdog" not in config:
        config["watchdog"] = {}
    if "notifications" not in config:
        config["notifications"] = {}

    # Legacy system_settings
    if "system_settings" in sections and isinstance(sections["system_settings"], dict):
        for sec_name, sec_vals in sections["system_settings"].items():
            if isinstance(sec_vals, dict):
                if sec_name not in config:
                    config[sec_name] = {}
                for k, v in sec_vals.items():
                    config.set(sec_name, k, str(v))
        imported_summary["gui_general"] = True

    from database.models import SystemSettings
    sys_settings = db.query(SystemSettings).first()
    if not sys_settings:
        sys_settings = SystemSettings()
        db.add(sys_settings)

    # Granular subsections
    if "gui_general" in sections and isinstance(sections["gui_general"], dict):
        for k, v in sections["gui_general"].items():
            config.set("general", k, str(v))
        gen_sec = sections["gui_general"]
        if "node_name" in gen_sec and gen_sec["node_name"] is not None:
            sys_settings.node_name = str(gen_sec["node_name"])
        if "logo_text" in gen_sec and gen_sec["logo_text"] is not None:
            sys_settings.logo_text = str(gen_sec["logo_text"])
        if "lcd_alias" in gen_sec and gen_sec["lcd_alias"] is not None:
            sys_settings.lcd_alias = str(gen_sec["lcd_alias"])
        if "gui_password" in gen_sec:
            sys_settings.gui_password = str(gen_sec["gui_password"]) if gen_sec["gui_password"] else None
        if "accent_color" in gen_sec and gen_sec["accent_color"] is not None:
            sys_settings.accent_color = str(gen_sec["accent_color"])
        if "logo_path" in gen_sec and gen_sec["logo_path"] is not None:
            sys_settings.logo_path = str(gen_sec["logo_path"])
        if "broadcast_standard" in gen_sec and gen_sec["broadcast_standard"] in ("50hz", "60hz"):
            sys_settings.broadcast_standard = str(gen_sec["broadcast_standard"])
        if "default_decklink_format" in gen_sec and gen_sec["default_decklink_format"] is not None:
            sys_settings.default_decklink_format = str(gen_sec["default_decklink_format"]).strip()
        imported_summary["gui_general"] = True

    if "gui_network_ssl" in sections and isinstance(sections["gui_network_ssl"], dict):
        for k, v in sections["gui_network_ssl"].items():
            if k == "discovery_beacon_enabled":
                if "network" not in config:
                    config["network"] = {}
                config.set("network", k, str(v).lower())
            else:
                config.set("general", k, str(v))
        net_sec = sections["gui_network_ssl"]
        if "auto_reload_ssl_services" in net_sec and net_sec["auto_reload_ssl_services"] is not None:
            val = net_sec["auto_reload_ssl_services"]
            sys_settings.auto_reload_ssl_services = (str(val).lower() in ("true", "1", "yes")) if not isinstance(val, bool) else val
        if "discovery_beacon_enabled" in net_sec and net_sec["discovery_beacon_enabled"] is not None:
            val = net_sec["discovery_beacon_enabled"]
            beacon_enabled = (str(val).lower() in ("true", "1", "yes")) if not isinstance(val, bool) else val
            sys_settings.discovery_beacon_enabled = beacon_enabled
            global discovery_beacon_service
            if beacon_enabled:
                if discovery_beacon_service is None or not discovery_beacon_service.is_running():
                    try:
                        discovery_beacon_service = _create_discovery_beacon_service()
                        discovery_beacon_service.start()
                    except Exception as e:
                        logger.warning(f"Failed to start discovery beacon on backup import: {e}")
            else:
                if discovery_beacon_service:
                    try:
                        discovery_beacon_service.stop()
                    except Exception:
                        pass
                    discovery_beacon_service = None
        if "cloudhub_url" in net_sec:
            sys_settings.cloudhub_url = str(net_sec["cloudhub_url"]) if net_sec["cloudhub_url"] else None
        if "cloudhub_enabled" in net_sec:
            val = net_sec["cloudhub_enabled"]
            sys_settings.cloudhub_enabled = (str(val).lower() in ("true", "1", "yes")) if not isinstance(val, bool) else val
        if "cloudhub_sso_enabled" in net_sec:
            val = net_sec["cloudhub_sso_enabled"]
            sys_settings.cloudhub_sso_enabled = (str(val).lower() in ("true", "1", "yes")) if not isinstance(val, bool) else val
        if "cloudhub_node_id" in net_sec:
            sys_settings.cloudhub_node_id = str(net_sec["cloudhub_node_id"]) if net_sec["cloudhub_node_id"] else None
        if "cloudhub_org_name" in net_sec:
            sys_settings.cloudhub_org_name = str(net_sec["cloudhub_org_name"]) if net_sec["cloudhub_org_name"] else None
        if "cloudhub_group_name" in net_sec:
            sys_settings.cloudhub_group_name = str(net_sec["cloudhub_group_name"]) if net_sec["cloudhub_group_name"] else None
        imported_summary["gui_network_ssl"] = True

    if "lcd_display" in sections and isinstance(sections["lcd_display"], dict):
        for k, v in sections["lcd_display"].items():
            config.set("lcd", k, str(v))
        lcd_sec = sections["lcd_display"]
        if "lcd_enabled" in lcd_sec and lcd_sec["lcd_enabled"] is not None:
            val = lcd_sec["lcd_enabled"]
            sys_settings.lcd_enabled = (str(val).lower() in ("true", "1", "yes")) if not isinstance(val, bool) else val
        if "lcd_port" in lcd_sec and lcd_sec["lcd_port"] is not None:
            sys_settings.lcd_port = str(lcd_sec["lcd_port"])
        if "lcd_model" in lcd_sec and lcd_sec["lcd_model"] is not None:
            sys_settings.lcd_model = str(lcd_sec["lcd_model"])
        if "lcd_brightness" in lcd_sec and lcd_sec["lcd_brightness"] is not None:
            try: sys_settings.lcd_brightness = int(lcd_sec["lcd_brightness"])
            except (ValueError, TypeError): pass
        if "lcd_dim_brightness" in lcd_sec and lcd_sec["lcd_dim_brightness"] is not None:
            try: sys_settings.lcd_dim_brightness = int(lcd_sec["lcd_dim_brightness"])
            except (ValueError, TypeError): pass
        if "lcd_dim_timeout" in lcd_sec and lcd_sec["lcd_dim_timeout"] is not None:
            try: sys_settings.lcd_dim_timeout = int(lcd_sec["lcd_dim_timeout"])
            except (ValueError, TypeError): pass
        if "lcd_led0_profile" in lcd_sec and lcd_sec["lcd_led0_profile"] is not None:
            sys_settings.lcd_led0_profile = str(lcd_sec["lcd_led0_profile"])
        if "lcd_led1_profile" in lcd_sec and lcd_sec["lcd_led1_profile"] is not None:
            sys_settings.lcd_led1_profile = str(lcd_sec["lcd_led1_profile"])
        if "lcd_led2_profile" in lcd_sec and lcd_sec["lcd_led2_profile"] is not None:
            sys_settings.lcd_led2_profile = str(lcd_sec["lcd_led2_profile"])
        if "lcd_led3_profile" in lcd_sec and lcd_sec["lcd_led3_profile"] is not None:
            sys_settings.lcd_led3_profile = str(lcd_sec["lcd_led3_profile"])

        # Update active lcd_manager if running
        global lcd_manager
        if _is_lcd_connected(lcd_manager):
            if sys_settings.lcd_brightness is not None:
                lcd_manager.active_brightness = sys_settings.lcd_brightness
            if sys_settings.lcd_dim_brightness is not None:
                lcd_manager.dim_brightness = sys_settings.lcd_dim_brightness
            if sys_settings.lcd_dim_timeout is not None:
                lcd_manager.dim_timeout = sys_settings.lcd_dim_timeout
            if sys_settings.lcd_led0_profile is not None:
                lcd_manager.lcd_led0_profile = sys_settings.lcd_led0_profile
            if sys_settings.lcd_led1_profile is not None:
                lcd_manager.lcd_led1_profile = sys_settings.lcd_led1_profile
            if sys_settings.lcd_led2_profile is not None:
                lcd_manager.lcd_led2_profile = sys_settings.lcd_led2_profile
            if sys_settings.lcd_led3_profile is not None:
                lcd_manager.lcd_led3_profile = sys_settings.lcd_led3_profile
            try:
                lcd_manager.refresh_display()
            except Exception:
                pass

        imported_summary["lcd_display"] = True

    db.commit()

    if "logging_retention" in sections and isinstance(sections["logging_retention"], dict):
        for k, v in sections["logging_retention"].items():
            config.set("general", k, str(v))
        imported_summary["logging_retention"] = True

    if "watchdog_grace" in sections and isinstance(sections["watchdog_grace"], dict):
        for k, v in sections["watchdog_grace"].items():
            config.set("watchdog", k, str(v))
        imported_summary["watchdog_grace"] = True

    if "notifications" in sections and isinstance(sections["notifications"], dict):
        for k, v in sections["notifications"].items():
            if k == "smtp_password" and v == "*****":
                continue
            config.set("notifications", k, str(v))
        notification_manager.load_config(dict(config["notifications"]))
        imported_summary["notifications"] = True

    with open(config_path, "w") as f:
        config.write(f)

    # Restore Storage Volumes
    if "storage_volumes" in sections and isinstance(sections["storage_volumes"], list):
        for s_data in sections["storage_volumes"]:
            existing = db.query(Storage).filter(Storage.path == s_data.get("path")).first()
            if not existing:
                st = Storage(
                    name=s_data.get("name"),
                    path=s_data.get("path"),
                    type=s_data.get("type", "generic"),
                    is_default=s_data.get("is_default", False)
                )
                db.add(st)
                imported_summary["storage_volumes"] += 1

    # Restore Services (Universal: FFmpeg, MediaMTX Hubs, Icecast)
    if "services" in sections and isinstance(sections["services"], list):
        from database.models import Service
        for p_data in sections["services"]:
            existing = db.query(Service).filter(Service.name == p_data.get("name")).first()
            if not existing:
                cfg = dict(p_data.get("config") or {})
                if "mediamtx_config" in p_data and p_data["mediamtx_config"] and "mediamtx_config" not in cfg:
                    cfg["mediamtx_config"] = p_data["mediamtx_config"]
                if "icecast_config" in p_data and p_data["icecast_config"] and "icecast_config" not in cfg:
                    cfg["icecast_config"] = p_data["icecast_config"]
                if "kiosk_config" in p_data and p_data["kiosk_config"] and "kiosk_config" not in cfg:
                    cfg["kiosk_config"] = p_data["kiosk_config"]
                for k in ["software_type", "software_version", "allow_auto_start_deps", "allow_auto_stop_deps", "debug_mode", "network_timeout", "log_storage_id"]:
                    if k in p_data and p_data[k] is not None and k not in cfg:
                        cfg[k] = p_data[k]

                proc = Service(
                    name=p_data.get("name"),
                    service_type=p_data.get("service_type", "ffmpeg_stream"),
                    status="stopped",
                    config=cfg,
                    input_config=p_data.get("input_config") or {},
                    output_config=p_data.get("output_config") or {},
                    codec_config=p_data.get("codec_config") or {},
                    filter_config=p_data.get("filter_config") or {},
                    auto_start=p_data.get("auto_start", False),
                    startup_order=p_data.get("startup_order", 1),
                    startup_delay=p_data.get("startup_delay", 0),
                    watchdog_enabled=p_data.get("watchdog_enabled", True),
                    watchdog_retries=p_data.get("watchdog_retries", 3),
                    watchdog_circuit_breaker=p_data.get("watchdog_circuit_breaker", True),
                    watchdog_min_speed=p_data.get("watchdog_min_speed", 0.85),
                    watchdog_min_speed_duration=p_data.get("watchdog_min_speed_duration", 30),
                    watchdog_max_memory_mb=p_data.get("watchdog_max_memory_mb"),
                    watchdog_max_memory_duration=p_data.get("watchdog_max_memory_duration", 30),
                    alias=p_data.get("alias"),
                    network_timeout=p_data.get("network_timeout", 30),
                    debug_mode=p_data.get("debug_mode", False),
                    log_storage_id=p_data.get("log_storage_id"),
                    is_shared_with_peers=bool(p_data.get("is_shared_with_peers", False)),
                    allow_peer_lease=bool(p_data.get("allow_peer_lease", False)),
                    allow_auto_start_deps=p_data.get("allow_auto_start_deps", True),
                    allow_auto_stop_deps=p_data.get("allow_auto_stop_deps", True),
                    software_type=p_data.get("software_type"),
                    ffmpeg_build_id=p_data.get("ffmpeg_build_id"),
                )
                if "mediamtx_config" in p_data and p_data["mediamtx_config"]:
                    proc.mediamtx_config = p_data["mediamtx_config"]
                if "icecast_config" in p_data and p_data["icecast_config"]:
                    proc.icecast_config = p_data["icecast_config"]
                if "pipewire_config" in p_data and p_data["pipewire_config"]:
                    proc.pipewire_config = p_data["pipewire_config"]
                db.add(proc)
                if p_data.get("service_type") == "desktop":
                    imported_summary["virtual_desktops"] += 1
                elif p_data.get("service_type") == "kiosk_browser":
                    imported_summary["web_kiosks"] += 1
                elif p_data.get("service_type") == "pipewire_hub":
                    imported_summary["pipewire_hubs"] += 1
                else:
                    imported_summary["services"] += 1

        # Second pass: re-link signal_watchdog.backup_service_name -> backup_service_id
        db.flush()
        from sqlalchemy.orm.attributes import flag_modified
        for p_data in sections["services"]:
            svc_obj = db.query(Service).filter(Service.name == p_data.get("name")).first()
            if not svc_obj or not isinstance(svc_obj.config, dict):
                continue
            sw_cfg = svc_obj.config.get("signal_watchdog")
            if not isinstance(sw_cfg, dict):
                continue
            b_name = sw_cfg.get("backup_service_name")
            if b_name:
                target_svc = db.query(Service).filter(Service.name == b_name).first()
                if target_svc and target_svc.id != svc_obj.id:
                    sw_cfg["backup_service_id"] = target_svc.id
                else:
                    sw_cfg["backup_service_id"] = None
                    if sw_cfg.get("reaction_mode") == "activate_backup":
                        sw_cfg["reaction_mode"] = "alert_only"
                flag_modified(svc_obj, "config")
            elif sw_cfg.get("backup_service_id") is not None:
                target_svc = db.query(Service).filter(Service.id == sw_cfg.get("backup_service_id")).first()
                if not target_svc or target_svc.id == svc_obj.id:
                    sw_cfg["backup_service_id"] = None
                    if sw_cfg.get("reaction_mode") == "activate_backup":
                        sw_cfg["reaction_mode"] = "alert_only"
                    flag_modified(svc_obj, "config")

    # Restore PipeWire Audio Hubs
    if "pipewire_hubs" in sections and isinstance(sections["pipewire_hubs"], list):
        from database.models import Service
        for pw_data in sections["pipewire_hubs"]:
            existing = db.query(Service).filter(Service.name == pw_data.get("name")).first()
            if not existing:
                cfg = dict(pw_data.get("config") or {})
                if "pipewire_config" in pw_data and pw_data["pipewire_config"]:
                    cfg["pipewire_config"] = pw_data["pipewire_config"]

                # Run migration to sanitize PTP and canonical multicast IPs on destination host
                temp_profile = {"service_type": "pipewire_hub", "config": cfg}
                try:
                    temp_profile = migrate_and_validate_profile(temp_profile, db)
                    cfg = temp_profile.get("config", cfg)
                except Exception:
                    pass

                hub = Service(
                    name=pw_data.get("name"),
                    service_type="pipewire_hub",
                    status="stopped",
                    config=cfg,
                    auto_start=pw_data.get("auto_start", False),
                    startup_order=pw_data.get("startup_order", 1),
                    startup_delay=pw_data.get("startup_delay", 0),
                    watchdog_enabled=pw_data.get("watchdog_enabled", False),
                    watchdog_retries=pw_data.get("watchdog_retries", 3),
                    alias=pw_data.get("alias"),
                    software_type=pw_data.get("software_type", "pipewire"),
                    software_version=pw_data.get("software_version"),
                    software_build_id=pw_data.get("software_build_id"),
                    is_shared_with_peers=bool(pw_data.get("is_shared_with_peers", False)),
                    allow_peer_lease=bool(pw_data.get("allow_peer_lease", False)),
                    log_storage_id=pw_data.get("log_storage_id"),
                )
                db.add(hub)
                imported_summary["pipewire_hubs"] += 1
        db.flush()

    # Restore Virtual Desktops
    if "virtual_desktops" in sections and isinstance(sections["virtual_desktops"], list):
        from database.models import Service
        for d_data in sections["virtual_desktops"]:
            existing = db.query(Service).filter(Service.name == d_data.get("name")).first()
            if not existing:
                cfg = dict(d_data.get("config") or {})
                d_cfg = dict(d_data.get("desktop_config") or cfg.get("desktop_config") or {})

                # Re-link PipeWire Hub dependency by name if present
                pw_hub_name = d_data.get("pipewire_hub_name")
                if pw_hub_name:
                    pw_svc = db.query(Service).filter(Service.name == pw_hub_name, Service.service_type == "pipewire_hub").first()
                    if pw_svc:
                        d_cfg["pipewire_service_id"] = pw_svc.id

                cfg["desktop_config"] = d_cfg
                desk = Service(
                    name=d_data.get("name"),
                    service_type="desktop",
                    status="stopped",
                    config=cfg,
                    auto_start=d_data.get("auto_start", False),
                    startup_order=d_data.get("startup_order", 1),
                    startup_delay=d_data.get("startup_delay", 0),
                    watchdog_enabled=d_data.get("watchdog_enabled", False),
                    watchdog_retries=d_data.get("watchdog_retries", 3),
                    alias=d_data.get("alias"),
                    is_shared_with_peers=bool(d_data.get("is_shared_with_peers", False)),
                    allow_peer_lease=bool(d_data.get("allow_peer_lease", False)),
                )
                db.add(desk)
                imported_summary["virtual_desktops"] += 1
        db.flush()

    # Restore Web Kiosks
    if "web_kiosks" in sections and isinstance(sections["web_kiosks"], list):
        from database.models import Service
        for k_data in sections["web_kiosks"]:
            existing = db.query(Service).filter(Service.name == k_data.get("name")).first()
            if not existing:
                cfg = dict(k_data.get("config") or {})
                k_cfg = dict(k_data.get("kiosk_config") or cfg.get("kiosk_config") or {})
                desktop_name = k_data.get("desktop_name")
                if desktop_name:
                    desk_svc = db.query(Service).filter(Service.name == desktop_name, Service.service_type == "desktop").first()
                    if desk_svc:
                        k_cfg["desktop_service_id"] = desk_svc.id
                cfg["kiosk_config"] = k_cfg

                kiosk = Service(
                    name=k_data.get("name"),
                    service_type="kiosk_browser",
                    status="stopped",
                    config=cfg,
                    auto_start=k_data.get("auto_start", False),
                    startup_order=k_data.get("startup_order", 1),
                    startup_delay=k_data.get("startup_delay", 0),
                    watchdog_enabled=k_data.get("watchdog_enabled", False),
                    watchdog_retries=k_data.get("watchdog_retries", 3),
                    alias=k_data.get("alias"),
                    is_shared_with_peers=bool(k_data.get("is_shared_with_peers", False)),
                    allow_peer_lease=bool(k_data.get("allow_peer_lease", False)),
                )
                db.add(kiosk)
                imported_summary["web_kiosks"] += 1

    # Restore Scheduled Tasks
    if "tasks" in sections and isinstance(sections["tasks"], list):
        for t_data in sections["tasks"]:
            existing = db.query(ScheduledTask).filter(ScheduledTask.name == t_data.get("name")).first()
            if not existing:
                sched_dt = None
                if t_data.get("schedule_datetime"):
                    try:
                        sched_dt = parse_iso_to_naive_utc(t_data["schedule_datetime"])
                    except Exception:
                        pass
                dur_end = None
                if t_data.get("duration_end_time"):
                    try:
                        dur_end = parse_iso_to_naive_utc(t_data["duration_end_time"])
                    except Exception:
                        pass

                build_id = t_data.get("ffmpeg_build_id")
                if build_id:
                    from database.models import SoftwareBuild
                    b_exists = db.query(SoftwareBuild).filter(SoftwareBuild.id == build_id, SoftwareBuild.software_type == "ffmpeg").first()
                    if not b_exists:
                        def_b = db.query(SoftwareBuild).filter(SoftwareBuild.software_type == "ffmpeg", SoftwareBuild.status == "ready", SoftwareBuild.is_default == True).first() or db.query(SoftwareBuild).filter(SoftwareBuild.software_type == "ffmpeg", SoftwareBuild.status == "ready").first()
                        build_id = def_b.id if def_b else None

                task = ScheduledTask(
                    name=t_data.get("name"),
                    command="ffmpeg",
                    input_config=t_data.get("input_config") or {},
                    output_config=t_data.get("output_config") or {},
                    codec_config=t_data.get("codec_config") or {},
                    filter_config=t_data.get("filter_config") or {},
                    ffmpeg_build_id=build_id,
                    schedule_type=t_data.get("schedule_type", "manual"),
                    schedule_cron=t_data.get("schedule_cron"),
                    schedule_datetime=sched_dt,
                    duration_type=t_data.get("duration_type", "timer"),
                    duration_seconds=t_data.get("duration_seconds", 3600),
                    duration_end_time=dur_end,
                    is_active=t_data.get("is_active", False),
                    retry_policy=t_data.get("retry_policy", {"max_retries": 3, "retry_delay": 5}),
                    allow_auto_start_deps=t_data.get("allow_auto_start_deps", True),
                    allow_auto_stop_deps=t_data.get("allow_auto_stop_deps", True),
                    alias=t_data.get("alias"),
                )
                db.add(task)
                imported_summary["tasks"] += 1

    # Restore Software Engines & Builds
    if "software_engines" in sections and isinstance(sections["software_engines"], list):
        from database.models import FfmpegBuild
        for b_data in sections["software_engines"]:
            existing = db.query(FfmpegBuild).filter(
                FfmpegBuild.name == b_data.get("name"),
                FfmpegBuild.software_type == b_data.get("software_type", "ffmpeg")
            ).first()
            if not existing:
                build = FfmpegBuild(
                    name=b_data.get("name"),
                    software_type=b_data.get("software_type", "ffmpeg"),
                    source_type=b_data.get("source_type", "installed"),
                    version_tag=b_data.get("version_tag", "system"),
                    binary_path=b_data.get("binary_path"),
                    system_path=b_data.get("system_path"),
                    is_managed=b_data.get("is_managed", False),
                    build_options=b_data.get("build_options") or {},
                    sdk_paths=b_data.get("sdk_paths"),
                    is_default=b_data.get("is_default", False),
                    status=b_data.get("status", "ready"),
                )
                db.add(build)
                imported_summary["software_engines"] += 1

    # Restore Peer Federation
    if "peer_federation" in sections and isinstance(sections["peer_federation"], dict):
        from database.models import PeerInboundKey, PeerRemoteNode
        fed_data = sections["peer_federation"]
        for k_data in fed_data.get("inbound_keys", []):
            tok = k_data.get("token_id")
            if tok and not db.query(PeerInboundKey).filter(PeerInboundKey.token_id == tok).first():
                new_key = PeerInboundKey(
                    alias=k_data.get("alias", "Imported Key"),
                    token_id=tok,
                    secret_key=k_data.get("secret_key", ""),
                    allowed_services=k_data.get("allowed_services"),
                    status=k_data.get("status", "active"),
                    allow_ha_replication=bool(k_data.get("allow_ha_replication", False)),
                    ha_ssl_sync_enabled=bool(k_data.get("ha_ssl_sync_enabled", False)),
                    ha_group=k_data.get("ha_group"),
                    ha_weight=int(k_data.get("ha_weight", 100) or 100),
                    node_role=k_data.get("node_role") or "member",
                )
                db.add(new_key)
                imported_summary["peer_federation"]["inbound_keys"] += 1

        for n_data in fed_data.get("remote_nodes", []):
            tok = n_data.get("token_id")
            if tok and not db.query(PeerRemoteNode).filter(PeerRemoteNode.token_id == tok).first():
                new_node = PeerRemoteNode(
                    name=n_data.get("name", "Imported Peer"),
                    base_url=n_data.get("base_url", ""),
                    token_id=tok,
                    secret_key=n_data.get("secret_key", ""),
                    status="offline",
                    allow_ha_replication=bool(n_data.get("allow_ha_replication", False)),
                    ha_ssl_sync_enabled=bool(n_data.get("ha_ssl_sync_enabled", False)),
                    ha_group=n_data.get("ha_group"),
                    ha_weight=int(n_data.get("ha_weight", 100) or 100),
                    node_role=n_data.get("node_role") or "member",
                )
                db.add(new_node)
                imported_summary["peer_federation"]["remote_nodes"] += 1

    if "ha_triggers" in sections and isinstance(sections["ha_triggers"], list):
        imported_summary["ha_triggers"] = 0
        for t_data in sections["ha_triggers"]:
            t_key = (t_data.get("key") or "").strip()
            if t_key and not db.query(HATrigger).filter(HATrigger.key == t_key).first():
                db.add(HATrigger(
                    key=t_key,
                    name=t_data.get("name") or t_key,
                    trigger_type=t_data.get("trigger_type") or "ip_presence",
                    target_ip=t_data.get("target_ip"),
                    interface_name=t_data.get("interface_name"),
                    hold_off_seconds=int(t_data.get("hold_off_seconds", 3) or 3),
                    demote_grace_seconds=int(t_data.get("demote_grace_seconds", 1) or 1),
                    flap_window_seconds=int(t_data.get("flap_window_seconds", 300) or 300),
                    flap_threshold=int(t_data.get("flap_threshold", 4) or 4),
                    health_enabled=bool(t_data.get("health_enabled", False)),
                    election_heartbeat_interval_seconds=int(t_data.get("election_heartbeat_interval_seconds", 2) or 2),
                    election_lease_ttl_seconds=int(t_data.get("election_lease_ttl_seconds", 10) or 10),
                    election_preempt=bool(t_data.get("election_preempt", False)),
                    election_peer_ids=t_data.get("election_peer_ids"),
                ))
                imported_summary["ha_triggers"] += 1


    db.commit()
    return {
        "status": "success",
        "message": "Backup configuration imported successfully",
        "imported": imported_summary
    }


@app.get("/api/auth/status")
@app.get("/auth/status")
def get_auth_status(request: Request, db: Session = Depends(get_db)):
    from database.models import SystemSettings, Storage
    from version import __version__ as ver
    settings = db.query(SystemSettings).first()

    # Dynamic storage & logging health check for pre-login alert
    from core.storage_probe import probe_storage_sync

    storage_warnings = []
    if os.environ.get("LOGGING_FALLBACK_ACTIVE") == "true":
        target = os.environ.get("LOGGING_TARGET_FILE", "/var/log/ffmpeg-gui/ffmpeg-gui.log")
        is_rec = False
        try:
            tdir = os.path.dirname(target)
            tdir_probe = probe_storage_sync(tdir, timeout=1.5, ensure_dir=False)
            if tdir_probe.exists and tdir_probe.is_writable:
                is_rec = True
        except Exception:
            pass
        storage_warnings.append({
            "type": "logging_fallback",
            "path": target,
            "recovered": is_rec,
            "message": f"Log target '{target}' is not writable. Running in journalctl fallback mode." if not is_rec else f"Permissions restored on '{target}'. Restart/reload service to resume file logging."
        })
    try:
        for s in db.query(Storage).all():
            probe = probe_storage_sync(s.path, timeout=1.5, ensure_dir=True)
            if probe.timed_out:
                storage_warnings.append({
                    "type": "storage_unresponsive",
                    "storage_id": s.id,
                    "storage_name": s.name,
                    "path": s.path,
                    "recovered": False,
                    "message": f"Storage '{s.name}' ({s.path}) is unresponsive (mount timed out)."
                })
            elif probe.exists:
                if not probe.is_writable:
                    storage_warnings.append({
                        "type": "storage_permission",
                        "storage_id": s.id,
                        "storage_name": s.name,
                        "path": s.path,
                        "recovered": False,
                        "message": f"Storage '{s.name}' ({s.path}) is not writable (permission denied)."
                    })
            else:
                storage_warnings.append({
                    "type": "storage_missing",
                    "storage_id": s.id,
                    "storage_name": s.name,
                    "path": s.path,
                    "recovered": False,
                    "message": f"Storage '{s.name}' ({s.path}) directory does not exist."
                })
    except Exception as e:
        logger.warning(f"Error checking storage health in get_auth_status: {e}")

    ctx = AuthzContext.from_request(request)
    if not settings:
        return {
            "password_required": False,
            "authenticated": True,
            "node_name": "FFMPEG-GUI Node",
            "logo_path": None,
            "logo_text": "FF",
            "accent_color": "#FF6B00",
            "version": ver,
            "storage_warnings": storage_warnings,
            "channel": ctx.channel,
            "permissions": ctx.to_summary_dict(db),
        }
    password_required = bool(settings.gui_password)
    is_authenticated = True
    if password_required:
        token = request.cookies.get(auth_manager.COOKIE_NAME)
        if not token:
            auth_hdr = request.headers.get("Authorization")
            if auth_hdr:
                token = auth_hdr.replace("Bearer ", "").strip()
        if not token:
            token = request.query_params.get("token")
        is_authenticated = bool(token and (auth_manager.validate_session(token, settings.gui_password) or secrets.compare_digest(token, settings.gui_password)))

    return {
        "password_required": password_required,
        "authenticated": is_authenticated,
        "node_name": settings.lcd_alias or settings.node_name or "FFMPEG-GUI Node",
        "logo_path": settings.logo_path,
        "logo_text": settings.logo_text or "FF",
        "accent_color": settings.accent_color or "#FF6B00",
        "version": ver,
        "storage_warnings": storage_warnings,
        "channel": ctx.channel,
        "permissions": ctx.to_summary_dict(db) if is_authenticated else None,
    }


@app.get("/api/cloudhub/catalog")
def get_cloudhub_catalog(request: Request, db: Session = Depends(get_db)):
    """Lightweight appliance catalog for CloudHub permission assignment UI."""
    ctx = AuthzContext.from_request(request)
    if not ctx.is_owner and not ctx.has_domain("settings", "monitor") and not ctx.has_any_process_level(db, "monitor"):
        raise HTTPException(status_code=403, detail="Insufficient permissions to read appliance catalog")

    from database.models import ServiceDependency
    services = db.query(MediaProcess).order_by(MediaProcess.id.asc()).all()
    all_deps = db.query(ServiceDependency).filter(ServiceDependency.consumer_type == "service").all()
    dep_map: Dict[int, List[int]] = {}
    for d in all_deps:
        dep_map.setdefault(d.consumer_id, []).append(d.provider_service_id)

    svc_items = []
    for s in services:
        deps = list(dep_map.get(s.id, []))
        desk_id = _extract_kiosk_desktop_id(s)
        if desk_id is not None and desk_id not in deps:
            deps.append(desk_id)
        pw_id = _extract_desktop_pipewire_id(s)
        if pw_id is not None and pw_id not in deps:
            deps.append(pw_id)
        svc_items.append({
            "id": s.id,
            "name": s.name,
            "alias": s.alias,
            "service_type": getattr(s, "service_type", "ffmpeg_stream") or "ffmpeg_stream",
            "status": s.status,
            "dependencies": deps,
        })

    tasks = db.query(ScheduledTask).order_by(ScheduledTask.id.asc()).all()
    task_items = [
        {
            "id": t.id,
            "name": t.name,
            "alias": t.alias,
            "command": t.command,
            "schedule_type": t.schedule_type,
        }
        for t in tasks
    ]
    return {"services": svc_items, "tasks": task_items}


@app.post("/login")
@app.post("/api/auth/login")
def login(req: LoginRequest, response: Response, request: Request, db: Session = Depends(get_db)):
    client_ip = get_real_client_ip(request)

    # 1. Fast in-memory check if IP is currently locked out
    blocked, remaining = security_guard.is_blocked(client_ip)
    if blocked:
        logger.warning(f"[security] Blocked login attempt from banned IP {client_ip} ({remaining}s remaining)")
        try:
            audit_logger.log(
                action="AUTH_LOGIN_FAILED",
                target_type="auth",
                target_id="local_gui",
                target_name="Local Admin",
                channel="local_gui",
                username="admin",
                ip_address=client_ip,
                details=f"Blocked login attempt from banned IP ({remaining}s remaining)",
                relay_to_cloudhub=False,
            )
        except Exception:
            pass
        raise HTTPException(
            status_code=429,
            detail=f"Too many failed login attempts. IP temporarily locked out for {remaining} seconds.",
            headers={"Retry-After": str(remaining)}
        )

    from database.models import SystemSettings
    settings = db.query(SystemSettings).first()
    if not settings or not settings.gui_password:
        return {"authenticated": True, "token": None}

    if req.password == settings.gui_password:
        security_guard.record_success(client_ip)
        token = auth_manager.create_session(settings.gui_password)
        is_https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
        auth_manager.set_session_cookie(response, token, is_https=is_https)
        try:
            audit_logger.log(
                action="AUTH_LOGIN",
                target_type="auth",
                target_id="local_gui",
                target_name="Local Admin",
                channel="local_gui",
                username="admin",
                ip_address=client_ip,
                details="Local GUI login succeeded",
                relay_to_cloudhub=False,
            )
        except Exception:
            pass
        return {"authenticated": True, "token": token}

    # Record failed attempt in RAM
    is_now_blocked, attempt_count, lockout_sec = security_guard.record_failure(client_ip)
    logger.warning(f"[security] Failed GUI login attempt from {client_ip} (attempt {attempt_count})")
    try:
        fail_detail = (
            f"Failed GUI login attempt #{attempt_count} (IP locked out for {lockout_sec}s)"
            if is_now_blocked
            else f"Failed GUI login attempt #{attempt_count}"
        )
        audit_logger.log(
            action="AUTH_LOGIN_FAILED",
            target_type="auth",
            target_id="local_gui",
            target_name="Local Admin",
            channel="local_gui",
            username="admin",
            ip_address=client_ip,
            details=fail_detail,
            relay_to_cloudhub=False,
        )
    except Exception:
        pass
    if is_now_blocked:
        logger.warning(f"[security] IP {client_ip} has been locked out for {lockout_sec}s due to repeated failed logins")
        raise HTTPException(
            status_code=429,
            detail=f"Too many failed login attempts. IP temporarily locked out for {lockout_sec} seconds.",
            headers={"Retry-After": str(lockout_sec)}
        )

    raise HTTPException(status_code=401, detail="Invalid password")


@app.post("/logout")
@app.post("/api/auth/logout")
def logout(response: Response, request: Request):
    auth_manager.clear_session_cookie(response)
    try:
        client_ip = get_real_client_ip(request)
        audit_logger.log(
            action="AUTH_LOGOUT",
            target_type="auth",
            target_id="local_gui",
            target_name="Local Admin",
            channel="local_gui",
            username="admin",
            ip_address=client_ip,
            details="Local GUI session ended",
            relay_to_cloudhub=False,
        )
    except Exception:
        pass
    return {"authenticated": False}


class UnblockIPRequest(BaseModel):
    ip: str


@app.get("/api/settings/security/status")
def get_security_status():
    """
    Returns active brute-force protection status, configuration, and list of locked-out IPs.
    Protected behind session authentication by AuthBarrierMiddleware.
    """
    return security_guard.get_status()


@app.post("/api/settings/security/unblock")
def unblock_security_ip(req: UnblockIPRequest):
    """
    Manually removes an IP from the active lockout list in RAM.
    Protected behind session authentication by AuthBarrierMiddleware.
    """
    cleaned_ip = req.ip.strip()
    unblocked = security_guard.unblock(cleaned_ip)
    logger.info(f"[security] IP {cleaned_ip} manually unblocked via settings GUI (was_locked={unblocked})")
    return {"success": True, "ip": cleaned_ip, "unblocked": unblocked}


class CloudHubEnrollRequest(BaseModel):
    hub_url: str
    token: str


@app.get("/api/settings/cloudhub/status")
async def get_cloudhub_status():
    """
    Returns outbound CloudHub reverse tunnel connection and enrollment status.
    Protected behind session authentication by AuthBarrierMiddleware.
    """
    global cloud_tunnel_client
    if not cloud_tunnel_client:
        from core.cloud_tunnel_client import CloudTunnelClient
        cloud_tunnel_client = CloudTunnelClient(asgi_app=app, db_session_factory=SessionLocal)
    return cloud_tunnel_client.get_status()


@app.post("/api/settings/cloudhub/enroll")
async def enroll_cloudhub(req: CloudHubEnrollRequest, request: Request):
    """
    Exchanges enrollment token with CloudHub orchestrator, stores credentials and starts tunnel.
    """
    global cloud_tunnel_client
    if not cloud_tunnel_client:
        from core.cloud_tunnel_client import CloudTunnelClient
        cloud_tunnel_client = CloudTunnelClient(asgi_app=app, db_session_factory=SessionLocal)
    try:
        hub_url = req.hub_url.strip()
        if not hub_url.startswith("http://") and not hub_url.startswith("https://"):
            hub_url = "https://" + hub_url
        hub_url = hub_url.rstrip("/")

        res = await asyncio.to_thread(cloud_tunnel_client.enroll, hub_url, req.token.strip())
        await cloud_tunnel_client.start()
        actor_info = audit_logger.extract_actor_info(request)
        audit_logger.log(
            action="CLOUDHUB_ENROLL",
            target_type="settings",
            target_id="cloudhub",
            target_name=req.hub_url,
            channel=actor_info["channel"],
            username=actor_info["username"],
            ip_address=actor_info["ip_address"],
            details=f"Enrolled node to CloudHub at {req.hub_url}",
        )
        return res
    except ConnectionError as ce:
        raise HTTPException(status_code=400, detail=str(ce))
    except Exception as e:
        logger.error(f"CloudHub enrollment failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/settings/cloudhub/disconnect")
async def disconnect_cloudhub(request: Request):
    """
    Unlinks appliance from CloudHub and terminates active outbound tunnel.
    """
    global cloud_tunnel_client
    if cloud_tunnel_client:
        await cloud_tunnel_client.send_unlink_notify()
        await cloud_tunnel_client.stop()
        cloud_tunnel_client.disconnect_hub()
    else:
        from core.cloud_tunnel_client import CloudTunnelClient
        temp_client = CloudTunnelClient(asgi_app=app, db_session_factory=SessionLocal)
        temp_client.disconnect_hub()
    actor_info = audit_logger.extract_actor_info(request)
    audit_logger.log(
        action="CLOUDHUB_UNLINK",
        target_type="settings",
        target_id="cloudhub",
        target_name="CloudHub",
        channel=actor_info["channel"],
        username=actor_info["username"],
        ip_address=actor_info["ip_address"],
        details="Disconnected and unlinked from CloudHub",
    )
    return {"status": "disconnected"}



@app.post("/settings/logo")
@app.post("/api/settings/logo")
async def upload_logo(file: UploadFile = File(...), db: Session = Depends(get_db)):
    from database.models import SystemSettings
    settings = db.query(SystemSettings).first()
    if not settings:
        settings = SystemSettings()
        db.add(settings)
    
    try:
        img = Image.open(file.file)
        img = img.convert("RGBA")
        img.thumbnail((256, 256), Image.Resampling.LANCZOS)
        
        filename = f"logo_{uuid.uuid4().hex[:8]}.png"
        url_path = f"/uploads/{filename}"
        disk_path = os.path.join(UPLOAD_DIR, filename)
        img.save(disk_path, format="PNG")
        
        # Remove old logo if exists
        if settings.logo_path and settings.logo_path.startswith("/uploads/"):
            old_disk_path = os.path.join(UPLOAD_DIR, settings.logo_path.split("/")[-1])
            if os.path.exists(old_disk_path):
                try:
                    os.remove(old_disk_path)
                except Exception:
                    pass
                
        settings.logo_path = url_path
        db.commit()
        db.refresh(settings)
        return {"logo_path": url_path}
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid image: {str(e)}")

def parse_vainfo_capabilities() -> dict:
    """Run vainfo and parse supported profiles and entrypoints for hardware acceleration capabilities."""
    import shutil
    import subprocess
    import re
    
    caps = {
        "decoders": [],
        "encoders": [],
        "vaapi_version": None,
        "libva_version": None,
        "driver_version": None
    }
    
    vainfo_bin = shutil.which("vainfo")
    if not vainfo_bin:
        return caps
        
    try:
        env = os.environ.copy()
        env["DISPLAY"] = ""
        env["XDG_RUNTIME_DIR"] = ""
        
        res = subprocess.run(
            [vainfo_bin],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=3,
            env=env
        )
        output = (res.stdout or "") + "\n" + (res.stderr or "")
        
        # Parse version info
        va_api_match = re.search(r"VA-API version\s*:\s*([0-9.]+)", output, re.IGNORECASE)
        if not va_api_match:
            # Fallback to search in lines like "libva info: VA-API version 1.22.0"
            va_api_match = re.search(r"VA-API version\s*([0-9.]+)", output, re.IGNORECASE)
        if va_api_match:
            caps["vaapi_version"] = va_api_match.group(1)

        libva_match = re.search(r"libva\s*([0-9.]+)", output, re.IGNORECASE)
        if libva_match:
            caps["libva_version"] = libva_match.group(1)

        driver_match = re.search(r"Driver version\s*:\s*([^\n]+)", output, re.IGNORECASE)
        if driver_match:
            caps["driver_version"] = driver_match.group(1).strip()
            
        pattern = re.compile(r"^\s*(VAProfile[a-zA-Z0-9_]+)\s*:\s*(VAEntrypoint[a-zA-Z0-9_]+)", re.MULTILINE)
        for match in pattern.finditer(output):
            profile = match.group(1)
            entrypoint = match.group(2)
            
            profile_lower = profile.lower()
            codec_name = None
            
            if "h264" in profile_lower or "avc" in profile_lower:
                codec_name = "h264"
            elif "hevc" in profile_lower or "h265" in profile_lower:
                codec_name = "hevc"
            elif "vp9" in profile_lower:
                codec_name = "vp9"
            elif "vp8" in profile_lower:
                codec_name = "vp8"
            elif "mpeg2" in profile_lower:
                codec_name = "mpeg2"
            elif "jpeg" in profile_lower:
                codec_name = "mjpeg"
            elif "av1" in profile_lower:
                codec_name = "av1"
                
            if codec_name:
                entry_lower = entrypoint.lower()
                if "enc" in entry_lower:
                    if codec_name not in caps["encoders"]:
                        caps["encoders"].append(codec_name)
                elif "vld" in entry_lower:
                    if codec_name not in caps["decoders"]:
                        caps["decoders"].append(codec_name)
    except Exception as e:
        logger.warning(f"Failed to parse vainfo: {e}")
        
    return caps


def parse_nvenc_capabilities() -> dict:
    """Run nvidia-smi -q -x and parse driver, CUDA, and GPU hardware generations."""
    import shutil
    import subprocess
    import xml.etree.ElementTree as ET
    
    caps = {
        "gpu_name": None,
        "gpu_arch": None,
        "driver_version": None,
        "cuda_version": None,
        "encoders": [],
        "decoders": []
    }
    
    nvsmi_bin = shutil.which("nvidia-smi")
    if not nvsmi_bin:
        return caps
        
    try:
        res = subprocess.run(
            [nvsmi_bin, "-q", "-x"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=2
        )
        if res.returncode == 0:
            root = ET.fromstring(res.stdout)
            
            driver_el = root.find("driver_version")
            if driver_el is not None:
                caps["driver_version"] = driver_el.text.strip()
                
            cuda_el = root.find("cuda_version")
            if cuda_el is not None:
                caps["cuda_version"] = cuda_el.text.strip()
                
            gpu_el = root.find("gpu")
            if gpu_el is not None:
                prod_el = gpu_el.find("product_name")
                if prod_el is not None:
                    caps["gpu_name"] = prod_el.text.strip()
                arch_el = gpu_el.find("product_architecture")
                if arch_el is not None:
                    caps["gpu_arch"] = arch_el.text.strip()
    except Exception as e:
        logger.warning(f"Failed to parse nvidia-smi XML: {e}")
        
    return caps


def get_nvidia_codec_caps(gpu_name: str, gpu_arch: str, ffmpeg_encoders: list, ffmpeg_decoders: list) -> tuple:
    encoders = []
    decoders = []
    
    if not gpu_name:
        return encoders, decoders
        
    name = gpu_name.lower()
    arch = (gpu_arch or "").lower()
    
    # Base H.264/HEVC support (Kepler/Maxwell onwards)
    if "h264_nvenc" in ffmpeg_encoders:
        encoders.append("h264")
    if "hevc_nvenc" in ffmpeg_encoders:
        encoders.append("hevc")
        
    if "h264_cuvid" in ffmpeg_decoders:
        decoders.append("h264")
    if "hevc_cuvid" in ffmpeg_decoders:
        decoders.append("hevc")
    if "mjpeg_cuvid" in ffmpeg_decoders:
        decoders.append("mjpeg")
        
    # VP9 Decode support (Pascal onwards)
    is_pascal_or_newer = "pascal" in arch or "volta" in arch or "turing" in arch or "ampere" in arch or "ada" in arch or "hopper" in arch or "blackwell" in arch
    if not gpu_arch:
        is_pascal_or_newer = any(x in name for x in ["gtx 10", "rtx", "quadro p", "quadro rtx", "tesla p", "tesla t", "tesla v", "volta", "turing", "ampere", "ada", "grace", "blackwell", "a10", "a16", "a2", "a30", "a40", "l4"])
    if is_pascal_or_newer:
        if "vp9_cuvid" in ffmpeg_decoders:
            decoders.append("vp9")
            
    # AV1 Decode support (Ampere onwards)
    is_ampere_or_newer = "ampere" in arch or "ada" in arch or "hopper" in arch or "blackwell" in arch
    if not gpu_arch:
        is_ampere_or_newer = any(x in name for x in ["rtx 30", "rtx 40", "rtx a", "rtx 6000", "tesla a", "ada", "l4", "l40", "blackwell", "grace", "a10", "a16", "a2", "a30", "a40"])
    if is_ampere_or_newer:
        if "av1_cuvid" in ffmpeg_decoders:
            decoders.append("av1")
            
    # AV1 Encode support (Ada Lovelace onwards)
    is_ada_or_newer = "ada" in arch or "blackwell" in arch
    if not gpu_arch:
        is_ada_or_newer = any(x in name for x in ["rtx 40", "rtx 6000 ada", "l4", "l40", "blackwell", "ada"])
    if is_ada_or_newer:
        if "av1_nvenc" in ffmpeg_encoders:
            encoders.append("av1")
            
    return encoders, decoders


@app.get("/system/capabilities")
def get_system_capabilities():
    """Detect host system hardware capabilities (VAAPI, NVENC, V4L2, ALSA, DeckLink)."""
    import glob
    import shutil

    # VAAPI (Intel: 0x8086, AMD: 0x1002)
    try:
        from core.hw_probe import detect_host_nvenc_api_version, detect_host_vaapi_render_node
    except ImportError:
        from backend.core.hw_probe import detect_host_nvenc_api_version, detect_host_vaapi_render_node

    vaapi_render_node = detect_host_vaapi_render_node()
    vaapi_available = vaapi_render_node is not None
    vaapi_details = (
        f"VAAPI compatible GPU detected (Intel/AMD) on node {os.path.basename(vaapi_render_node)}"
        if vaapi_render_node
        else "No VAAPI compatible render nodes (Intel/AMD) found"
    )

    if not vaapi_available:
        render_nodes = glob.glob("/sys/class/drm/renderD*")
        detected_vendors = []
        for node in render_nodes:
            vendor_path = os.path.join(node, "device/vendor")
            if os.path.exists(vendor_path):
                try:
                    with open(vendor_path, "r") as f:
                        detected_vendors.append(f.read().strip().lower())
                except Exception:
                    pass
        if detected_vendors:
            vaapi_details = f"Render nodes found but no compatible Intel/AMD GPU (vendors: {', '.join(detected_vendors)})"

    # NVENC
    has_nvidia_hardware = shutil.which("nvidia-smi") is not None or os.path.exists("/dev/nvidia0")
    libcuda_loadable = False
    libnvenc_loadable = False
    nvenc_api_version = None

    if has_nvidia_hardware:
        import ctypes
        try:
            ctypes.CDLL("libcuda.so.1")
            libcuda_loadable = True
        except Exception:
            pass

        try:
            ctypes.CDLL("libnvidia-encode.so.1")
            libnvenc_loadable = True
            nvenc_api_version = detect_host_nvenc_api_version()
        except Exception:
            pass

    nvenc_available = has_nvidia_hardware and libcuda_loadable and libnvenc_loadable

    if not has_nvidia_hardware:
        nvenc_details = "NVIDIA GPU not detected"
    elif not libcuda_loadable and not libnvenc_loadable:
        nvenc_details = "NVIDIA GPU detected, but libcuda.so.1 and libnvidia-encode.so.1 are missing. Install libcuda1 and libnvidia-encode1."
    elif not libcuda_loadable:
        nvenc_details = "NVIDIA GPU detected, but libcuda.so.1 is missing. Install libcuda1."
    elif not libnvenc_loadable:
        nvenc_details = "NVIDIA GPU detected, but libnvidia-encode.so.1 is missing. Install libnvidia-encode1."
    else:
        nvenc_details = "NVIDIA GPU and driver libraries detected"

    # Magewell Capture Hardware
    magewell_cards = []
    magewell_status = "NO_DEVICES"
    magewell_available = False
    magewell_details = "No Magewell capture hardware detected"
    magewell_driver_ver = None
    magewell_video_nodes = set()
    try:
        with SessionLocal() as db_session:
            mw_stat = magewell_manager.get_system_status(db_session)
        magewell_status = mw_stat.get("status", "NO_DEVICES")
        magewell_available = (magewell_status == "READY")
        magewell_driver_ver = mw_stat.get("driver_version")
        for card in mw_stat.get("cards", []):
            p_name = card.get("product_name", "Magewell Card")
            n_ch = card.get("num_channels", 1)
            if n_ch > 1:
                magewell_cards.append(f"{p_name} ({n_ch} channels)")
            else:
                magewell_cards.append(p_name)
            for ch in card.get("channels", []):
                if ch.get("device_path"):
                    magewell_video_nodes.add(ch.get("device_path"))
        
        if magewell_available:
            magewell_details = f"Detected {len(mw_stat.get('cards', []))} Magewell card(s) ({mw_stat.get('total_channels', 0)} channel(s))"
        elif magewell_status == "SETUP_REQUIRED":
            magewell_details = f"Magewell hardware detected on PCIe ({len(mw_stat.get('pcie_devices', []))} device(s)), but driver is not loaded"
            for dev in mw_stat.get("pcie_devices", []):
                magewell_cards.append(f"{dev.get('slot', 'PCIe')} (Driver Missing)")
    except Exception as e:
        logger.warning(f"Error querying Magewell devices for system_info: {e}")

    # V4L2
    v4l2_devices = glob.glob("/dev/video*")
    v4l2_available = len(v4l2_devices) > 0
    non_magewell_nodes = [d for d in v4l2_devices if d not in magewell_video_nodes]
    if non_magewell_nodes:
        v4l2_details = f"Detected generic video node(s): {', '.join(non_magewell_nodes)}"
    elif v4l2_devices and magewell_video_nodes:
        v4l2_details = f"Kernel V4L2 active ({len(v4l2_devices)} node(s) mapped to Magewell hardware)"
    elif v4l2_available:
        v4l2_details = f"Detected video nodes: {', '.join(v4l2_devices)}"
    else:
        v4l2_details = "No video nodes found in /dev/video*"

    # ALSA
    alsa_cards = []
    if os.path.exists("/proc/asound/cards"):
        try:
            import re
            with open("/proc/asound/cards", "r") as f:
                for line in f:
                    match = re.match(r"^\s*\d+\s*\[([^\]]+)\]", line)
                    if match:
                         card_name = match.group(1).strip()
                         if card_name not in alsa_cards:
                             alsa_cards.append(card_name)
            alsa_cards.sort()
        except Exception as e:
            logger.warning(f"Error parsing /proc/asound/cards: {e}")

    # DeckLink
    import glob
    decklink_cards = []
    decklink_driver_ver = None
    decklink_nodes = glob.glob("/dev/blackmagic/io*") + glob.glob("/dev/blackmagic/dv*") + glob.glob("/dev/bm*")
    try:
        from core.decklink_manager import decklink_manager, DecklinkManager
        decklink_driver_ver = decklink_manager.get_desktopvideo_version()
        with SessionLocal() as db_session:
            devices = decklink_manager.list_devices_sync(db_session)
        if devices:
            for card in DecklinkManager.group_physical_cards(devices):
                label = card.get("card_label") or "DeckLink Device"
                sub_count = int(card.get("sub_device_count") or 0)
                if sub_count > 1:
                    decklink_cards.append(f"{label} ({sub_count} sub-devices)")
                else:
                    decklink_cards.append(label)
    except Exception as e:
        logger.warning(f"Error querying DeckLink devices for system_info: {e}")

    decklink_available = len(decklink_cards) > 0 or len(decklink_nodes) > 0
    if decklink_cards:
        decklink_details = f"Detected {len(decklink_cards)} DeckLink / Intensity card(s)"
    elif decklink_available:
        decklink_details = f"DeckLink video driver active ({len(decklink_nodes)} device node(s) present)"
    else:
        decklink_details = "No physical DeckLink cards detected"

    # LCD Display Hardware
    lcd_available = False
    lcd_details = "No compatible Crystalfontz LCD detected"
    detected_lcd_ports = []
    try:
        import serial.tools.list_ports
        from core.lcd.drivers.cfa635 import Cfa635Driver

        for port_info in serial.tools.list_ports.comports():
            # Check by USB Vendor ID (Crystalfontz America: 0x223B) or manufacturer/description string
            vid = getattr(port_info, 'vid', None)
            is_cf_vid = (vid == 0x223B)
            desc = (port_info.description or "").lower()
            mfg = (getattr(port_info, 'manufacturer', '') or "").lower()
            is_cf_desc = "crystalfontz" in desc or "crystalfontz" in mfg or "cfa" in desc or "cfa" in mfg
            
            # If LCD manager is actively running on this port
            if _is_lcd_connected(lcd_manager) and lcd_manager.port == port_info.device:
                detected_lcd_ports.append(f"{port_info.device} (Active)")
            elif is_cf_vid or is_cf_desc or Cfa635Driver.probe(port_info.device):
                detected_lcd_ports.append(port_info.device)

        if detected_lcd_ports:
            lcd_available = True
            lcd_details = f"Detected LCD display device(s): {', '.join(detected_lcd_ports)}"
        else:
            with SessionLocal() as db_session:
                sys_settings = db_session.query(SystemSettings).first()
                if sys_settings and sys_settings.lcd_enabled:
                    lcd_available = False
                    lcd_details = f"Configured LCD port {sys_settings.lcd_port} not detected"
    except Exception as e:
        logger.debug(f"Error checking LCD hardware for capabilities: {e}")

    # Avahi
    avahi_installed = os.path.exists("/usr/sbin/avahi-daemon") or shutil.which("avahi-daemon") is not None
    avahi_running = os.path.exists("/var/run/avahi-daemon/socket")
    avahi_available = avahi_installed and avahi_running
    if not avahi_installed:
        avahi_details = "Avahi daemon is not installed. Install avahi-daemon."
    elif not avahi_running:
        avahi_details = "Avahi daemon is installed but not running. Start avahi-daemon service."
    else:
        avahi_details = "Avahi daemon is active and running."

    # Dynamic FFmpeg capability discovery
    ffmpeg_bin = get_effective_ffmpeg_path()
    supported_filters = []
    supported_encoders = []
    supported_decoders = []
    
    ffmpeg_exists = os.path.exists(ffmpeg_bin) if os.path.isabs(ffmpeg_bin) else shutil.which(ffmpeg_bin) is not None
    if ffmpeg_exists:
        import subprocess
        try:
            # Query filters
            res_filters = subprocess.run([ffmpeg_bin, "-filters"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=2)
            if res_filters.returncode == 0:
                for line in res_filters.stdout.split('\n'):
                    parts = line.split()
                    if len(parts) >= 2 and not parts[0].startswith('-') and not parts[0].startswith('F'):
                        supported_filters.append(parts[1])
            
            # Query encoders
            res_encoders = subprocess.run([ffmpeg_bin, "-encoders"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=2)
            if res_encoders.returncode == 0:
                for line in res_encoders.stdout.split('\n'):
                    parts = line.split()
                    if len(parts) >= 2 and not parts[0].startswith('-') and not parts[0].startswith('E'):
                        supported_encoders.append(parts[1])

            # Query decoders
            res_decoders = subprocess.run([ffmpeg_bin, "-decoders"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=2)
            if res_decoders.returncode == 0:
                for line in res_decoders.stdout.split('\n'):
                    parts = line.split()
                    if len(parts) >= 2 and not parts[0].startswith('-') and not parts[0].startswith('D'):
                        supported_decoders.append(parts[1])
        except Exception as e:
            logger.warning(f"Error querying active ffmpeg binary capabilities at {ffmpeg_bin}: {e}")

    # VA-API codecs dynamic discovery
    vaapi_caps = parse_vainfo_capabilities()
    vainfo_installed = shutil.which("vainfo") is not None

    # NVENC codecs dynamic discovery
    nvenc_caps = parse_nvenc_capabilities()
    if nvenc_available:
        gpu_name = nvenc_caps["gpu_name"] or "Generic NVIDIA GPU"
        nv_encs, nv_decs = get_nvidia_codec_caps(
            gpu_name,
            nvenc_caps["gpu_arch"],
            supported_encoders,
            supported_decoders
        )
        nvenc_caps["encoders"] = nv_encs
        nvenc_caps["decoders"] = nv_decs

    # ZMQ live input fallback capabilities
    try:
        from core.zmq_controller import is_pyzmq_available, probe_ffmpeg_zmq_support
    except ImportError:
        from backend.core.zmq_controller import is_pyzmq_available, probe_ffmpeg_zmq_support
    sys_ffmpeg_bin = shutil.which("ffmpeg") or "ffmpeg"
    sys_zmq_probe = probe_ffmpeg_zmq_support(sys_ffmpeg_bin)
    eff_zmq_probe = probe_ffmpeg_zmq_support(ffmpeg_bin) if ffmpeg_exists else sys_zmq_probe

    return {
        "vaapi": {
            "available": vaapi_available,
            "details": vaapi_details,
            "render_node": vaapi_render_node,
            "encoders": vaapi_caps["encoders"],
            "decoders": vaapi_caps["decoders"],
            "vainfo_installed": vainfo_installed,
            "vaapi_version": vaapi_caps["vaapi_version"],
            "libva_version": vaapi_caps["libva_version"],
            "driver_version": vaapi_caps["driver_version"]
        },
        "nvenc": {
            "available": nvenc_available,
            "hardware_detected": has_nvidia_hardware,
            "libcuda_available": libcuda_loadable,
            "libnvenc_available": libnvenc_loadable,
            "details": nvenc_details,
            "gpu_name": nvenc_caps["gpu_name"],
            "gpu_arch": nvenc_caps["gpu_arch"],
            "driver_version": nvenc_caps["driver_version"],
            "api_version": nvenc_api_version,
            "cuda_version": nvenc_caps["cuda_version"],
            "encoders": nvenc_caps["encoders"],
            "decoders": nvenc_caps["decoders"]
        },
        "v4l2": {"available": v4l2_available, "details": v4l2_details},
        "alsa": {
            "available": len(alsa_cards) > 0,
            "details": f"Detected {len(alsa_cards)} ALSA sound card(s)" if alsa_cards else "No physical or virtual ALSA sound cards detected",
            "cards": alsa_cards,
            "advisor": alsa_manager.get_alsa_advisor_diagnostics().get("summary", {})
        },
        "decklink": {
            "available": decklink_available,
            "details": decklink_details,
            "cards": decklink_cards,
            "driver_version": decklink_driver_ver,
        },
        "magewell": {
            "available": magewell_available,
            "status": magewell_status,
            "details": magewell_details,
            "cards": magewell_cards,
            "driver_version": magewell_driver_ver
        },
        "lcd": {"available": lcd_available, "details": lcd_details, "ports": detected_lcd_ports},
        "avahi": {"available": avahi_available, "details": avahi_details},
        "ffmpeg": {
            "filters": supported_filters,
            "encoders": supported_encoders,
            "decoders": supported_decoders
        },
        "zmq": {
            "pyzmq_available": is_pyzmq_available(),
            "system_ffmpeg_supported": bool(sys_zmq_probe.get("supported")),
            "effective_ffmpeg_supported": bool(eff_zmq_probe.get("supported")),
        }
    }


@app.get("/api/hardware/health")
async def get_hardware_health(user: str = Depends(verify_token)):
    """Returns real-time hardware health, thermal status, fan speeds, and card telemetry."""
    return hardware_health_manager.get_health_snapshot()



def get_effective_ffmpeg_path(require_feature: Optional[str] = None) -> str:
    from database.models import FfmpegBuild
    from database.db import SessionLocal
    import os

    db = SessionLocal()
    try:
        candidates = (
            db.query(FfmpegBuild)
            .filter(
                (FfmpegBuild.software_type == "ffmpeg") | (FfmpegBuild.software_type == None),
                FfmpegBuild.status == "ready",
            )
            .order_by(FfmpegBuild.is_default.desc(), FfmpegBuild.id.desc())
            .all()
        )
        valid_builds = [
            b for b in candidates
            if getattr(b, "ffmpeg_binary", None) and os.path.exists(b.ffmpeg_binary)
        ]
        if require_feature == "decklink":
            for b in valid_builds:
                opts = getattr(b, "build_options", None) or {}
                ver_out = (getattr(b, "version_output", None) or "").lower()
                if bool(opts.get("decklink")) or bool(opts.get("enable_decklink")) or "--enable-decklink" in ver_out:
                    return b.ffmpeg_binary
        if valid_builds:
            return valid_builds[0].ffmpeg_binary
    except Exception as e:
        logger.warning(f"Error querying active ffmpeg build from DB: {e}")
    finally:
        db.close()

    return process_manager.ffmpeg_path


@app.get("/v4l2/devices")
async def get_v4l2_devices_route():
    return await get_v4l2_devices()


@app.get("/v4l2/formats")
async def get_v4l2_formats_route(device: str):
    ffmpeg_bin = get_effective_ffmpeg_path()
    return await get_v4l2_formats(device, ffmpeg_binary=ffmpeg_bin)


@app.get("/alsa/devices")
async def get_alsa_devices_route():
    return await get_alsa_devices()


@app.get("/alsa/devices-hierarchical")
async def get_alsa_devices_hierarchical_route():
    return await get_alsa_devices_hierarchical(stream_type="capture")


@app.get("/alsa/playback-devices")
async def get_alsa_playback_devices_route():
    return await get_alsa_playback_devices()


@app.get("/alsa/playback-devices-hierarchical")
async def get_alsa_playback_devices_hierarchical_route():
    return await get_alsa_devices_hierarchical(stream_type="playback")



_DECKLINK_HANDLE_ENTRY_RE = re.compile(
    r"^\s*([0-9a-fA-F]+:[0-9a-fA-F]{1,8}:[0-9a-fA-F]{1,8})\s+\[([^\]]+)\]"
)


def _parse_ffmpeg_decklink_entries(output: str) -> List[tuple]:
    """Parse FFmpeg -sources/-sinks decklink output into (hardware_handle_or_None, display_name) tuples."""
    entries: List[tuple] = []
    for raw_line in (output or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        handle_match = _DECKLINK_HANDLE_ENTRY_RE.match(line)
        if handle_match:
            handle = handle_match.group(1).strip()
            item_clean = handle_match.group(2).strip()
            if item_clean and not any(p in item_clean for p in ("decklink", "in#", "out#", "@")):
                entries.append((handle, item_clean))
            continue

        brackets = re.findall(r"\[([^\]]+)\]", line)
        for item in brackets:
            item_clean = item.strip()
            if item_clean and not any(p in item_clean for p in ("decklink", "in#", "out#", "@")):
                entries.append((None, item_clean))
    return entries


@app.get("/decklink/devices")
async def get_decklink_devices():
    from collections import Counter
    from core.decklink_manager import DecklinkManager

    ffmpeg_bin = get_effective_ffmpeg_path(require_feature="decklink")
    raw_inputs: List[tuple] = []
    raw_outputs: List[tuple] = []

    # 1. Query inputs
    try:
        proc = await asyncio.create_subprocess_exec(
            ffmpeg_bin, "-sources", "decklink",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=5.0)
        output = stdout.decode('utf-8', errors='replace') + stderr.decode('utf-8', errors='replace')
        raw_inputs = _parse_ffmpeg_decklink_entries(output)
    except Exception as e:
        logger.warning(f"Error querying decklink sources: {e}")

    if not raw_inputs:
        try:
            proc = await asyncio.create_subprocess_exec(
                ffmpeg_bin, "-f", "decklink", "-list_devices", "1", "-i", "dummy",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=5.0)
            output = stderr.decode('utf-8', errors='replace')

            in_input_devices = False
            for line in output.splitlines():
                line = line.strip()
                if "Blackmagic DeckLink input devices:" in line:
                    in_input_devices = True
                    continue
                elif "devices:" in line:
                    in_input_devices = False
                    continue

                if in_input_devices and not any(k in line for k in ("Error", "opening", "Failed")):
                    match = re.search(r"'(.*?)'", line)
                    if match:
                        raw_inputs.append((None, match.group(1).strip()))
        except Exception as e:
            logger.warning(f"Error fallback querying decklink sources: {e}")

    # 2. Query outputs
    try:
        proc = await asyncio.create_subprocess_exec(
            ffmpeg_bin, "-sinks", "decklink",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=5.0)
        output = stdout.decode('utf-8', errors='replace') + stderr.decode('utf-8', errors='replace')
        raw_outputs = _parse_ffmpeg_decklink_entries(output)
    except Exception as e:
        logger.warning(f"Error querying decklink sinks: {e}")

    if not raw_outputs:
        try:
            proc = await asyncio.create_subprocess_exec(
                ffmpeg_bin, "-f", "lavfi", "-t", "1", "-i", "nullsrc", "-f", "decklink", "-list_devices", "1", "dummy",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=5.0)
            output = stderr.decode('utf-8', errors='replace')

            in_output_devices = False
            for line in output.splitlines():
                line = line.strip()
                if "Blackmagic DeckLink output devices:" in line:
                    in_output_devices = True
                    continue
                elif "devices:" in line:
                    in_output_devices = False
                    continue

                if in_output_devices and not any(k in line for k in ("Error", "opening", "Failed")):
                    match = re.search(r"'(.*?)'", line)
                    if match:
                        raw_outputs.append((None, match.group(1).strip()))
        except Exception as e:
            logger.warning(f"Error fallback querying decklink sinks: {e}")

    dl_devices: List[Dict[str, Any]] = []
    try:
        dl_devices = DecklinkManager.enrich_device_metadata(await decklink_manager.get_devices())
    except (Exception, StopIteration):
        dl_devices = []

    dl_by_name: Dict[str, List[Dict[str, Any]]] = {}
    for dev in dl_devices:
        dn_l = str(dev.get("display_name") or "").strip().lower()
        if dn_l:
            dl_by_name.setdefault(dn_l, []).append(dev)

    in_name_counts = Counter(dn.lower() for _, dn in raw_inputs if dn)
    out_name_counts = Counter(dn.lower() for _, dn in raw_outputs if dn)
    dup_names = {dn for dn, cnt in in_name_counts.items() if cnt > 1} | {
        dn for dn, cnt in out_name_counts.items() if cnt > 1
    } | {
        str(d.get("display_name") or "").strip().lower()
        for d in dl_devices
        if d.get("has_duplicate_name")
    }

    device_details: Dict[str, Dict[str, Any]] = {}

    def _build_option_list(raw_entries: List[tuple]) -> List[str]:
        options: List[str] = []
        seen_opts = set()
        occ_counts: Dict[str, int] = {}

        for handle, display_name in raw_entries:
            dn_l = display_name.lower()
            occ = occ_counts.get(dn_l, 0) + 1
            occ_counts[dn_l] = occ

            dl_dev = None
            if handle and dl_devices:
                dl_dev = DecklinkManager.resolve_device_for_spec(handle, dl_devices)
            if dl_dev is None and dl_by_name.get(dn_l):
                candidates = dl_by_name[dn_l]
                if occ - 1 < len(candidates):
                    dl_dev = candidates[occ - 1]

            is_dup = dn_l in dup_names
            option_value = handle if (is_dup and handle) else display_name
            if option_value not in seen_opts:
                seen_opts.add(option_value)
                options.append(option_value)

            card_idx = (dl_dev.get("card_index") if dl_dev else None) or (occ if is_dup else None)
            detail: Dict[str, Any] = dict(device_details.get(option_value) or {})
            detail.update({
                "display_name": display_name,
                "device_handle": handle,
                "card_index": card_idx,
                "card_label": (dl_dev.get("card_label") if dl_dev else None) or (f"Card #{occ}" if is_dup else None),
                "is_duplicate_name": is_dup,
                "legacy_alias": display_name if (option_value != display_name and occ == 1) else detail.get("legacy_alias"),
            })
            if dl_dev:
                detail.update({
                    "duplex_mode": dl_dev.get("duplex_mode"),
                    "profile_code": dl_dev.get("profile_code"),
                    "is_inactive": bool(dl_dev.get("is_inactive")),
                    "supports_capture": bool(dl_dev.get("supports_capture", True)),
                    "supports_playback": bool(dl_dev.get("supports_playback", True)),
                    "connector_mapping": dl_dev.get("connector_mapping"),
                    "sub_device_index": dl_dev.get("sub_device_index"),
                    "num_sub_devices": dl_dev.get("num_sub_devices"),
                })
            device_details[option_value] = detail

        return options

    inputs = _build_option_list(raw_inputs)
    outputs = _build_option_list(raw_outputs)

    # Fallback details and device lists when decklink-ctl succeeded without FFmpeg entries
    if dl_devices:
        fill_inputs = len(inputs) == 0
        fill_outputs = len(outputs) == 0
        seen_in = set(inputs)
        seen_out = set(outputs)
        for dev in dl_devices:
            d_name = str(dev.get("display_name") or "").strip()
            if not d_name:
                continue
            pers_id = DecklinkManager._safe_int(dev.get("persistent_id"))
            topo_id = DecklinkManager._safe_int(dev.get("topological_id")) or 0
            handle = f"81:{pers_id:08x}:{topo_id:08x}" if pers_id else None
            is_dup = bool(dev.get("has_duplicate_name"))
            detail_key = handle if (is_dup and handle) else d_name
            if detail_key not in device_details:
                device_details[detail_key] = {
                    "display_name": d_name,
                    "device_handle": handle,
                    "card_index": dev.get("card_index"),
                    "card_label": dev.get("card_label"),
                    "is_duplicate_name": is_dup,
                    "legacy_alias": d_name if (detail_key != d_name and dev.get("card_index") == 1) else None,
                    "duplex_mode": dev.get("duplex_mode"),
                    "profile_code": dev.get("profile_code"),
                    "is_inactive": bool(dev.get("is_inactive")),
                    "supports_capture": bool(dev.get("supports_capture", True)),
                    "supports_playback": bool(dev.get("supports_playback", True)),
                    "connector_mapping": dev.get("connector_mapping"),
                    "sub_device_index": dev.get("sub_device_index"),
                    "num_sub_devices": dev.get("num_sub_devices"),
                }
            if dev.get("is_inactive"):
                continue
            if fill_inputs and dev.get("supports_capture") and detail_key not in seen_in:
                seen_in.add(detail_key)
                inputs.append(detail_key)
            if fill_outputs and dev.get("supports_playback") and detail_key not in seen_out:
                seen_out.add(detail_key)
                outputs.append(detail_key)

    return {
        "inputs": inputs,
        "outputs": outputs,
        "device_details": device_details,
    }


def _parse_decklink_formats_output(output: str) -> List[Dict[str, str]]:
    """Parse FFmpeg DeckLink -list_formats 1 output into {code, description} entries."""
    formats: List[Dict[str, str]] = []
    start_parsing = False
    for raw_line in (output or "").splitlines():
        line = raw_line.strip()
        if "Error opening" in line or "Unsupported" in line:
            continue
        if "format_code" in line and "description" in line:
            start_parsing = True
            continue
        if start_parsing:
            line_clean = re.sub(r'^\[[^\]]+\]\s*', '', line).strip()
            if not line_clean:
                continue
            parts = line_clean.split(None, 1)
            if len(parts) == 2:
                code, desc = parts
                if re.match(r'^[a-zA-Z0-9]{3,6}$', code) and code != "format":
                    formats.append({"code": code, "description": desc.strip()})
    return formats


@app.get("/decklink/formats")
async def get_decklink_formats(device: str, direction: str = "input"):
    ffmpeg_bin = get_effective_ffmpeg_path(require_feature="decklink")
    in_cmd = [ffmpeg_bin, "-f", "decklink", "-list_formats", "1", "-i", device]
    out_cmd = [ffmpeg_bin, "-f", "lavfi", "-t", "1", "-i", "nullsrc", "-f", "decklink", "-list_formats", "1", device]
    probe_order = (out_cmd, in_cmd) if str(direction or "").strip().lower() == "output" else (in_cmd, out_cmd)

    formats: List[Dict[str, str]] = []
    for cmd in probe_order:
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=5.0)
            output = stderr.decode('utf-8', errors='replace') + "\n" + stdout.decode('utf-8', errors='replace')
            formats = _parse_decklink_formats_output(output)
            if formats:
                break
        except Exception as e:
            logger.warning(f"Error listing decklink formats: {e}")

    return formats


def _output_lacks_ndi_support(output: str) -> bool:
    """Detect whether FFmpeg scan output indicates the selected binary lacks libndi_newtek."""
    low = (output or "").lower()
    return (
        "unknown input format" in low
        or "unknown demuxer" in low
        or "requested input format" in low
        or "unrecognized option 'find_sources'" in low
    )


def _parse_ndi_sources_output(output: str) -> List[str]:
    """Extract unique NDI source names from FFmpeg libndi_newtek scan output."""
    sources: List[str] = []
    for line in (output or "").splitlines():
        if "[libndi_newtek" in line:
            quotes = re.findall(r"'([^']+)'", line)
            if quotes:
                name = quotes[0]
                if name not in sources:
                    sources.append(name)
                    logger.info(f"Detected NDI source: {name}")
    return sources


async def _run_ndi_scan_subprocess(ffmpeg_bin: str) -> Tuple[Optional[int], str]:
    """Execute FFmpeg NDI network discovery with a 3-second mDNS/NDI wait window."""
    proc = await asyncio.create_subprocess_exec(
        ffmpeg_bin, "-f", "libndi_newtek", "-find_sources", "1", "-wait_sources", "3", "-i", "dummy",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=12.0)
        output = stdout.decode("utf-8", errors="replace") + stderr.decode("utf-8", errors="replace")
    except asyncio.TimeoutExpired:
        logger.warning("NDI sources scan timed out. Killing subprocess.")
        proc.kill()
        stdout, stderr = await proc.communicate()
        output = stdout.decode("utf-8", errors="replace") + stderr.decode("utf-8", errors="replace")
    return proc.returncode, output


def _find_ndi_capable_ffmpeg_build(exclude_binary: Optional[str] = None) -> Optional[Tuple[int, str, str]]:
    """Find a ready FFmpeg build compiled with libndi_newtek as scan fallback."""
    from database.models import FfmpegBuild
    from database.db import SessionLocal

    db = SessionLocal()
    try:
        candidates = (
            db.query(FfmpegBuild)
            .filter(FfmpegBuild.status == "ready")
            .order_by(FfmpegBuild.is_default.desc(), FfmpegBuild.id.asc())
            .all()
        )
        excl_norm = os.path.normpath(exclude_binary) if exclude_binary else None
        for cand in candidates:
            if getattr(cand, "software_type", "ffmpeg") not in (None, "ffmpeg"):
                continue
            cand_bin = getattr(cand, "ffmpeg_binary", None)
            if not cand_bin or not os.path.exists(cand_bin):
                continue
            if excl_norm and os.path.normpath(cand_bin) == excl_norm:
                continue
            opts = getattr(cand, "build_options", None) or {}
            ver_out = (getattr(cand, "version_output", None) or "").lower()
            if bool(opts.get("ndi")) or "libndi_newtek" in ver_out:
                return int(cand.id), str(cand.name), cand_bin
    except Exception as e:
        logger.warning(f"Error looking up NDI-capable FFmpeg build: {e}")
    finally:
        db.close()
    return None


@app.get("/ndi/sources")
async def get_ndi_sources(build_id: Optional[int] = None):
    from database.models import FfmpegBuild
    from database.db import SessionLocal

    # 1. Resolve ffmpeg binary
    ffmpeg_bin = None
    if build_id is not None:
        db = SessionLocal()
        try:
            build = db.query(FfmpegBuild).filter(FfmpegBuild.id == build_id, FfmpegBuild.status == 'ready').first()
            if build and build.ffmpeg_binary and os.path.exists(build.ffmpeg_binary):
                ffmpeg_bin = build.ffmpeg_binary
        except Exception as e:
            logger.warning(f"Error querying ffmpeg build {build_id} from DB: {e}")
        finally:
            db.close()

    if not ffmpeg_bin:
        ffmpeg_bin = get_effective_ffmpeg_path()

    sources: List[str] = []
    output = ""
    logger.info(f"Scanning NDI sources using binary: {ffmpeg_bin} (build_id query param: {build_id})")
    try:
        rc, output = await _run_ndi_scan_subprocess(ffmpeg_bin)
        logger.info(f"NDI scan finished with return code {rc}")
        logger.info(f"NDI scan raw output:\n{output}")
        sources = _parse_ndi_sources_output(output)
    except Exception as e:
        logger.error(f"Error scanning NDI sources: {e}")

    if not sources and _output_lacks_ndi_support(output):
        fallback = _find_ndi_capable_ffmpeg_build(exclude_binary=ffmpeg_bin)
        if fallback is None:
            return {"sources": [], "warning": "no_ndi_build"}
        fb_id, fb_name, fb_bin = fallback
        logger.info(f"Primary build lacks NDI; retrying NDI scan with fallback build #{fb_id} ({fb_name}): {fb_bin}")
        try:
            fb_rc, fb_output = await _run_ndi_scan_subprocess(fb_bin)
            logger.info(f"Fallback NDI scan finished with return code {fb_rc}")
            sources = _parse_ndi_sources_output(fb_output)
        except Exception as fb_err:
            logger.error(f"Fallback NDI scan error: {fb_err}")
        return {
            "sources": sources,
            "warning": "fallback_ndi_build",
            "fallback_build_id": fb_id,
            "fallback_build_name": fb_name,
        }

    return {"sources": sources}





# ── WebSocket Connection Manager ──────────────────────────────────

class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []
        self.connection_contexts: Dict[WebSocket, AuthzContext] = {}

    async def connect(self, websocket: WebSocket, ctx: Optional[AuthzContext] = None):
        await websocket.accept()
        self.active_connections.append(websocket)
        self.connection_contexts[websocket] = ctx or AuthzContext.owner()

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
        self.connection_contexts.pop(websocket, None)

    @staticmethod
    def _filter_message_for_context(
        message: dict,
        ctx: AuthzContext,
        svc_levels: Dict[int, str],
        task_levels: Dict[int, str],
    ) -> dict:
        if ctx.is_owner:
            return message
        filtered = dict(message)
        if "data" in filtered and isinstance(filtered["data"], list):
            allowed_svcs = []
            for p in filtered["data"]:
                pid = p.get("id")
                lvl = svc_levels.get(pid, ctx.explicit_service_level(pid, p.get("service_type"))) if pid is not None else "none"
                if has_min_level(lvl, "monitor"):
                    allowed_svcs.append(redact_service_dict(p, lvl))
            filtered["data"] = allowed_svcs
        if "task_executions" in filtered and isinstance(filtered["task_executions"], list):
            filtered["task_executions"] = [
                ex for ex in filtered["task_executions"]
                if ex.get("task_id") is not None and has_min_level(task_levels.get(ex.get("task_id"), ctx.task_level(ex.get("task_id"))), "monitor")
            ]
        if "upcoming_tasks" in filtered and isinstance(filtered["upcoming_tasks"], list):
            filtered["upcoming_tasks"] = [
                ut for ut in filtered["upcoming_tasks"]
                if ut.get("id") is not None and has_min_level(task_levels.get(ut.get("id"), ctx.task_level(ut.get("id"))), "monitor")
            ]
        if "system" in filtered and not ctx.has_domain("dashboard", "monitor"):
            filtered["system"] = {}
        return filtered

    async def broadcast(self, message: dict):
        has_restricted = any(
            not (self.connection_contexts.get(ws) or AuthzContext.owner()).is_owner
            for ws in self.active_connections
        )
        restricted_maps: Dict[WebSocket, Tuple[Dict[int, str], Dict[int, str]]] = {}
        if has_restricted:
            with SessionLocal() as db:
                for ws in list(self.active_connections):
                    ctx = self.connection_contexts.get(ws)
                    if ctx and not ctx.is_owner:
                        restricted_maps[ws] = (
                            ctx.resolve_all_service_levels(db),
                            ctx.resolve_all_task_levels(db),
                        )

        dead_connections = []
        for connection in list(self.active_connections):
            ctx = self.connection_contexts.get(connection) or AuthzContext.owner()
            payload = message
            if not ctx.is_owner:
                svc_levels, task_levels = restricted_maps.get(connection, ({}, {}))
                payload = self._filter_message_for_context(message, ctx, svc_levels, task_levels)
            try:
                await connection.send_json(payload)
            except Exception:
                dead_connections.append(connection)

        if dead_connections:
            from core.websocket_subscription_hub import subscription_hub
            for dead in dead_connections:
                self.disconnect(dead)
                subscription_hub.unregister_client(dead)

manager = ConnectionManager()

# Per-build WebSocket connections for compile logs
build_ws_connections: dict[int, list[WebSocket]] = {}


def get_routed_hls_storages(db: Session) -> dict:
    storages = db.query(Storage).filter(Storage.route_path.isnot(None)).all()
    mapped = {}
    for s in storages:
        if s.route_path and s.route_path.strip():
            mapped[s.id] = s
            mapped[str(s.id)] = s
    return mapped

def resolve_service_public_hls_path(p, hls_storages_map: dict) -> Optional[str]:
    if isinstance(p, dict):
        cfg = p.get('config') or {}
        out_cfg = cfg.get('output_config') or p.get('output_config') or {}
    else:
        cfg = p.config if isinstance(p.config, dict) else {}
        out_cfg = cfg.get('output_config') or getattr(p, 'output_config', None) or {}
    if not isinstance(out_cfg, dict):
        return None
    if out_cfg.get('type') == 'hls' and out_cfg.get('hls_method', 'local') == 'local':
        s_id = out_cfg.get('storage_id')
        storage = hls_storages_map.get(s_id)
        if not storage and s_id is not None:
            try:
                storage = hls_storages_map.get(int(s_id)) or hls_storages_map.get(str(s_id))
            except (ValueError, TypeError):
                pass

        out_path = out_cfg.get('path')
        if not storage and out_path:
            for s in hls_storages_map.values():
                if s and s.path and out_path.startswith(s.path):
                    storage = s
                    break

        if storage and storage.route_path and storage.route_path.strip():
            norm_route = "/" + storage.route_path.strip().strip("/")
            rel_path = (out_cfg.get('relative_path') or '').strip().strip('/')

            if not rel_path and out_path and storage.path and out_path.startswith(storage.path):
                rel_from_storage = os.path.relpath(out_path, storage.path)
                rel_dir = os.path.dirname(rel_from_storage).strip().strip('/')
                rel_path = rel_dir if rel_dir and rel_dir != '.' else ''

            stream_name = out_cfg.get('hls_stream_name')
            if not stream_name and out_path and out_path.endswith('.m3u8'):
                stream_name = os.path.basename(out_path).replace('.m3u8', '')
            stream_name = (stream_name or 'stream').replace('.m3u8', '')

            parts = [norm_route]
            if rel_path:
                parts.append(rel_path)
            parts.append(f"{stream_name}.m3u8")
            return "/" + "/".join(part.strip("/") for part in parts if part.strip())
    return None

def get_federated_peer_dependency(conf_dict: dict, peer_nodes_map: dict) -> Optional[dict]:
    if not conf_dict or not isinstance(conf_dict, dict):
        return None
    out_cfg = conf_dict.get("output_config") or {}
    inp_cfg = conf_dict.get("input_config") or {}
    peer_node_id = out_cfg.get("peer_node_id") or inp_cfg.get("peer_node_id")
    peer_svc_id = out_cfg.get("peer_service_id") or inp_cfg.get("peer_service_id")
    if not (peer_node_id and peer_svc_id) and isinstance(inp_cfg, dict):
        for k in ("input1", "input2"):
            sub_inp = inp_cfg.get(k)
            if isinstance(sub_inp, dict) and sub_inp.get("peer_node_id") and sub_inp.get("peer_service_id"):
                peer_node_id = sub_inp.get("peer_node_id")
                peer_svc_id = sub_inp.get("peer_service_id")
                break
    if peer_node_id and peer_svc_id:
        try:
            p_node = peer_nodes_map.get(int(peer_node_id))
            name = p_node.name if p_node else f"Peer #{peer_node_id}"
            service_name = None
            service_type = None
            if p_node and p_node.cached_services_json:
                for s in p_node.cached_services_json:
                    if s.get("id") == int(peer_svc_id):
                        service_name = s.get("name")
                        service_type = s.get("service_type")
                        break
            return {
                "provider_service_id": int(peer_svc_id),
                "provider_name": name,
                "is_auto_managed": True,
                "is_remote_peer": True,
                "peer_name": name,
                "peer_node_id": int(peer_node_id),
                "service_name": service_name,
                "service_type": service_type
            }
        except (ValueError, TypeError):
            pass
    return None

# ── Telemetry WebSocket ──────────────────────────────────────────

@app.websocket("/ws/telemetry")
async def websocket_telemetry(websocket: WebSocket):
    token = websocket.cookies.get(auth_manager.COOKIE_NAME) or websocket.query_params.get("token")
    if not token:
        auth_hdr = websocket.headers.get("authorization")
        if auth_hdr:
            token = auth_hdr.replace("Bearer ", "").strip()
            
    with SessionLocal() as db:
        from database.models import SystemSettings
        settings = db.query(SystemSettings).first()
        gui_password = settings.gui_password if settings else None
        
    if gui_password:
        is_valid = bool(token and (auth_manager.validate_session(token, gui_password) or secrets.compare_digest(token, gui_password)))
        if not is_valid:
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
            return

    from core.websocket_subscription_hub import subscription_hub
    ctx = AuthzContext.from_websocket(websocket)
    await manager.connect(websocket, ctx=ctx)
    try:
        while True:
            raw_msg = await websocket.receive_text()
            await subscription_hub.handle_client_message(
                websocket, raw_msg, process_manager=process_manager, db_session_factory=SessionLocal
            )
    except WebSocketDisconnect:
        manager.disconnect(websocket)
        subscription_hub.unregister_client(websocket)
    except Exception:
        manager.disconnect(websocket)
        subscription_hub.unregister_client(websocket)

def resolve_lease_display_name(token: str, services_lookup: dict, tasks_lookup: dict) -> str:
    """
    Resolves an internal lease token ('service:1', 'desktop:10', 'kiosk:11', 'task:2', 'peer:xyz')
    to its human-readable alias or process name for UI display.
    """
    if not token or not isinstance(token, str):
        return str(token)
    if ":" in token:
        prefix, raw_id = token.split(":", 1)
        prefix_clean = prefix.strip().lower()
        if prefix_clean == "peer":
            return f"Peer: {raw_id.strip()}"
        try:
            item_id = int(raw_id)
            if prefix_clean in ("service", "desktop", "kiosk"):
                if item_id in services_lookup:
                    return services_lookup[item_id]
                return f"{prefix.capitalize()} #{item_id}"
            elif prefix_clean == "task":
                if item_id in tasks_lookup:
                    return tasks_lookup[item_id]
                return f"Task #{item_id}"
        except (ValueError, TypeError):
            pass
    return token

def is_ip_allowed_for_metrics(client_ip: str, allowed_ips_str: Optional[str]) -> bool:
    if not allowed_ips_str or not allowed_ips_str.strip():
        return True
    if client_ip in ("testclient", "localhost"):
        client_ip = "127.0.0.1"
    import ipaddress
    try:
        client_addr = ipaddress.ip_address(client_ip)
    except ValueError:
        return False

    for item in allowed_ips_str.split(","):
        token = item.strip()
        if not token:
            continue
        try:
            if "/" in token:
                net = ipaddress.ip_network(token, strict=False)
                if client_addr in net:
                    return True
            else:
                addr = ipaddress.ip_address(token)
                if client_addr == addr:
                    return True
        except ValueError:
            pass
    return False


_LAST_TELEMETRY_SNAPSHOT: dict = {}

@app.get("/api/metrics")
@app.get("/metrics")
def get_prometheus_metrics(request: Request, db: Session = Depends(get_db)):
    from database.models import SystemSettings, MediaProcess
    settings = db.query(SystemSettings).first()
    if not settings or not settings.metrics_exporter_enabled:
        raise HTTPException(status_code=404, detail="Metrics exporter is disabled")

    # Client IP validation
    client_ip = request.client.host if request.client else "127.0.0.1"
    if not is_ip_allowed_for_metrics(client_ip, settings.metrics_exporter_allowed_ips):
        raise HTTPException(status_code=403, detail="Forbidden: IP address not allowed to scrape metrics")

    # Authentication token validation
    auth_header = request.headers.get("authorization", "")
    token = None
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
    if not token:
        token = request.query_params.get("token")

    expected_token = settings.metrics_exporter_token or ""
    if not token or not expected_token or not secrets.compare_digest(token, expected_token):
        raise HTTPException(status_code=401, detail="Unauthorized metrics access: Invalid or missing token")

    from core.prometheus_exporter import build_openmetrics_payload
    from core.hardware_health import hardware_health_manager

    services = db.query(MediaProcess).all()
    payload = build_openmetrics_payload(
        services=services,
        telemetry_snapshot=_LAST_TELEMETRY_SNAPSHOT,
        hardware_health=hardware_health_manager.get_health_snapshot(),
        process_manager=process_manager,
    )

    return Response(
        content=payload,
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )


async def telemetry_broadcast_loop():
    gpu_sensor = GPUSensor()
    psutil.cpu_percent(interval=None)
    while True:
        try:
            processes_data = []
            exec_data = []
            task_stats = {}
            storages_data = []
            peers_data = []
            
            with SessionLocal() as db:
                from core.dependency_manager import dependency_manager
                from database.models import ServiceDependency, PeerRemoteNode
                all_deps = db.query(ServiceDependency).all()
                deps_by_proc = {}
                for d in all_deps:
                    if d.consumer_type == 'service':
                        if d.consumer_id not in deps_by_proc:
                            deps_by_proc[d.consumer_id] = []
                        deps_by_proc[d.consumer_id].append({
                            "provider_service_id": d.provider_service_id,
                            "provider_name": d.provider_service.name if d.provider_service else f"Service #{d.provider_service_id}",
                            "is_auto_managed": d.is_auto_managed
                        })

                hls_storages = get_routed_hls_storages(db)

                peer_nodes = db.query(PeerRemoteNode).all()
                peer_nodes_map = {p.id: p for p in peer_nodes}
                peers_data = [
                    {
                        "id": p.id,
                        "name": p.name,
                        "base_url": p.base_url,
                        "status": p.status,
                        "latency_ms": p.latency_ms,
                        "cached_services_count": len(p.cached_services_json) if p.cached_services_json else 0,
                        "last_seen": p.last_seen.isoformat() + "Z" if p.last_seen else None,
                        "last_error": p.last_error
                    } for p in peer_nodes
                ]

                processes = db.query(MediaProcess).all()
                services_lookup = {p.id: ((getattr(p, 'alias', None) or '').strip() or p.name) for p in processes}
                tasks_lookup = {t.id: ((getattr(t, 'alias', None) or '').strip() or t.name) for t in db.query(ScheduledTask).all()}
                processes_data = []
                for p in processes:
                    p_deps = list(deps_by_proc.get(p.id, []))
                    fed_dep = get_federated_peer_dependency(p.config or {"output_config": p.output_config, "input_config": p.input_config}, peer_nodes_map)
                    if fed_dep:
                        p_deps.append(fed_dep)
                    raw_leases = dependency_manager.get_active_leases(p.id) + peer_manager.get_active_remote_leases(p.id, db)
                    p_leases = [resolve_lease_display_name(l, services_lookup, tasks_lookup) for l in raw_leases]

                    # Feed volatile RRD store if service is running
                    sparkline = []
                    has_outlier = False
                    is_running = (p.status == 'running') or (p.id in process_manager.processes)
                    if is_running:
                        try:
                            from core.rrd_store import volatile_rrd_store
                            volatile_rrd_store.record_service_sample(
                                service_id=p.id,
                                cpu=p.cpu_usage,
                                ram=p.ram_usage,
                                fps=p.fps,
                                bitrate=p.bitrate,
                                speed=p.speed,
                            )
                            tracker = volatile_rrd_store.get(p.id)
                            if tracker:
                                # Fixed consistent CPU sparkline across all cards
                                sparkline = tracker.get_sparkline(metric="cpu", count=24)
                                series_info = tracker.get_series(metric="cpu", range="24h")
                                has_outlier = series_info.get("anomaly_summary", {}).get("has_outliers", False)
                        except Exception as rrd_err:
                            logger.warning(f"Error updating volatile RRD metrics for service {p.id}: {rrd_err}")

                    ptp_role = None
                    ptp_ts = None
                    if getattr(p, "service_type", None) == "pipewire_hub" and hasattr(process_manager, "aoip_discovery_supervisors"):
                        aoip_sup = process_manager.aoip_discovery_supervisors.get(p.id)
                        if aoip_sup and hasattr(aoip_sup, "_ptp_status"):
                            ptp_role = aoip_sup._ptp_status.get("local_ptp4l_role")
                            ptp_ts = aoip_sup._ptp_status.get("time_stamping")

                    processes_data.append({
                        "id": p.id,
                        "name": p.name,
                        "alias": p.alias,
                        "type": p.type,
                        "service_type": getattr(p, "service_type", "ffmpeg_stream") or "ffmpeg_stream",
                        "config": p.config or {},
                        "status": p.status,
                        "pid": p.pid,
                        "cpu": p.cpu_usage,
                        "ram": p.ram_usage,
                        "bitrate": p.bitrate,
                        "fps": p.fps,
                        "speed": p.speed,
                        "ffmpeg_build_id": p.ffmpeg_build_id,
                        "input_config": p.input_config,
                        "output_config": p.output_config,
                        "codec_config": p.codec_config,
                        "filter_config": p.filter_config,
                        "auto_start": p.auto_start,
                        "startup_order": getattr(p, 'startup_order', 1) or 1,
                        "startup_delay": getattr(p, 'startup_delay', 0) or 0,
                        "watchdog_enabled": p.watchdog_enabled,
                        "watchdog_retries": p.watchdog_retries,
                        "watchdog_circuit_breaker": getattr(p, 'watchdog_circuit_breaker', True),
                        "watchdog_min_speed": p.watchdog_min_speed,
                        "watchdog_min_speed_duration": p.watchdog_min_speed_duration,
                        "watchdog_max_memory_mb": p.watchdog_max_memory_mb,
                        "watchdog_max_memory_duration": p.watchdog_max_memory_duration,
                        "pending_changes": p.pending_changes,
                        "pending_change_mode": p.pending_change_mode,
                        "notification_mute": parse_service_notification_mute(p.config),
                        "allow_auto_start_deps": getattr(p, 'allow_auto_start_deps', True),
                        "allow_auto_stop_deps": getattr(p, 'allow_auto_stop_deps', True),
                        "active_leases": p_leases,
                        "active_leases_raw": raw_leases,
                        "is_pinned": dependency_manager.is_pinned(p.id),
                        "dependencies": p_deps,
                        "last_start": p.last_start.isoformat() + "Z" if p.last_start else None,
                        "last_stop": p.last_stop.isoformat() + "Z" if p.last_stop else None,
                        "restart_count": p.restart_count,
                        "network_timeout": p.network_timeout,
                        "debug_mode": p.debug_mode,
                        "log_storage_id": p.log_storage_id,
                        "log_file_path": process_manager.get_process_log_path(p.id),
                        "last_error": getattr(p, "last_error", None),
                        "is_shared_with_peers": bool(p.is_shared_with_peers),
                        "allow_peer_lease": bool(p.allow_peer_lease),
                        "ha_enabled": bool(getattr(p, "ha_enabled", False)),
                        "ha_uuid": getattr(p, "ha_uuid", None),
                        "ha_trigger_key": getattr(p, "ha_trigger_key", None),
                        "ha_policy": getattr(p, "ha_policy", "master_only") or "master_only",
                        "ha_critical_for_health": bool(getattr(p, "ha_critical_for_health", False)),
                        "ha_desired_running": bool(getattr(p, "ha_desired_running", True)),
                        "ha_trigger_state": ha_manager.get_trigger_state(getattr(p, "ha_trigger_key", None)) if getattr(p, "ha_enabled", False) else None,
                        **_build_service_ha2b_fields(db, p),
                        "public_hls_path": resolve_service_public_hls_path(p, hls_storages),
                        "sparkline": sparkline,
                        "sparkline_metric": "cpu",
                        "has_rrd_outlier": has_outlier,
                        "ptp_role": ptp_role,
                        "ptp_time_stamping": ptp_ts,
                        **_get_runtime_watchdog_payload(p.id),
                    })

                active_executions = db.query(TaskExecution).filter(TaskExecution.status.in_(["running", "pending"])).all()
                exec_data = [
                    {
                        "id": ex.id,
                        "task_id": ex.task_id,
                        "task_name": ex.task.name if ex.task else "Unknown",
                        "status": ex.status,
                        "pid": ex.pid,
                        "cpu": ex.cpu_usage,
                        "ram": ex.ram_usage,
                        "bitrate": ex.bitrate,
                        "fps": ex.fps,
                        "speed": ex.speed,
                        "started_at": ex.started_at.isoformat() if ex.started_at else None,
                    } for ex in active_executions
                ]
                
                # Task statistics
                scheduled_count = db.query(ScheduledTask).filter(
                    ScheduledTask.is_active == True,
                    ScheduledTask.schedule_type.in_(["recurring", "one_shot"])
                ).count()
                
                inactive_count = db.query(ScheduledTask).filter(
                    (ScheduledTask.is_active == False) | (ScheduledTask.schedule_type == "manual")
                ).count()
                
                active_exec_count = db.query(TaskExecution).filter(
                    TaskExecution.status == "running"
                ).count()
                
                task_stats = {
                    "active": active_exec_count,
                    "scheduled": scheduled_count,
                    "inactive": inactive_count
                }

                # Query upcoming scheduled tasks ordered by next_run
                upcoming_tasks = db.query(ScheduledTask).filter(
                    ScheduledTask.is_active == True,
                    ScheduledTask.schedule_type.in_(["recurring", "one_shot"]),
                    ScheduledTask.next_run != None
                ).order_by(ScheduledTask.next_run.asc()).limit(5).all()

                upcoming_data = [
                    {
                        "id": t.id,
                        "name": t.name,
                        "alias": t.alias,
                        "is_system": t.is_system,
                        "schedule_type": t.schedule_type,
                        "schedule_cron": t.schedule_cron,
                        "next_run": format_utc_iso(t.next_run),
                    } for t in upcoming_tasks
                ]

                # Query all configured storages (filesystem probing runs off the event loop below)
                storage_rows = [
                    (s.id, s.name, s.type, s.path, s.is_default)
                    for s in db.query(Storage).all()
                ]

                ha_triggers_data = ha_manager.get_all_trigger_statuses(db)

            from core.storage_probe import probe_storage_async

            if storage_rows:
                storage_probes = await asyncio.gather(
                    *(
                        probe_storage_async(s_path, timeout=2.0, ensure_dir=True)
                        for _, _, _, s_path, _ in storage_rows
                    )
                )
            else:
                storage_probes = []

            for (s_id, s_name, s_type, s_path, s_default), probe in zip(storage_rows, storage_probes):
                total = probe.total
                used = probe.used
                free = probe.free
                percent = probe.percent
                is_writable = probe.is_writable
                write_error = probe.write_error

                if percent > 90.0:
                    if s_id not in alerted_storages:
                        alerted_storages.add(s_id)
                        notify_storage_alert(storage_id=s_id, storage_name=s_name, storage_path=s_path, percent=percent)
                else:
                    alerted_storages.discard(s_id)

                storages_data.append({
                    "id": s_id,
                    "name": s_name,
                    "type": s_type,
                    "path": s_path,
                    "is_default": s_default,
                    "total_gb": round(total / (1024 ** 3), 2),
                    "used_gb": round(used / (1024 ** 3), 2),
                    "free_gb": round(free / (1024 ** 3), 2),
                    "percent": percent,
                    "is_writable": is_writable,
                    "write_error": write_error,
                    "timed_out": probe.timed_out,
                })
            
            # Gather global host system metrics (outside database session block)
            sys_cpu = psutil.cpu_percent(interval=None)
            sys_ram = psutil.virtual_memory()
            gpu_stats = await asyncio.to_thread(gpu_sensor.get_stats)
            
            global lcd_manager
            git_meta = get_git_metadata()
            updates = check_latest_release(backend_version)

            logging_fallback_active = os.environ.get("LOGGING_FALLBACK_ACTIVE") == "true"
            logging_target_file = os.environ.get("LOGGING_TARGET_FILE")
            logging_recovered = False
            if logging_fallback_active and logging_target_file:
                try:
                    tdir = os.path.dirname(logging_target_file)
                    tdir_probe = await probe_storage_async(tdir, timeout=1.5, ensure_dir=False)
                    if tdir_probe.exists and tdir_probe.is_writable:
                        logging_recovered = True
                except Exception:
                    logging_recovered = False

            local_tz, _ = CronHelper.get_server_timezone()
            now_local = datetime.datetime.now(local_tz)
            system_data = {
                "cpu": sys_cpu,
                "ram_used": int(sys_ram.used / (1024 * 1024)), # MB
                "ram_total": int(sys_ram.total / (1024 * 1024)), # MB
                "gpu": gpu_stats,
                "host_os_arch": f"{platform.system()} {platform.machine()}",
                "backend_version": backend_version,
                "schema_version": schema_version,
                "server_timezone": CronHelper.get_server_timezone_info(),
                "server_time_local": now_local.strftime("%H:%M:%S"),
                "server_time_iso": now_local.isoformat(timespec="seconds"),
                "git_branch": git_meta.get("branch"),
                "git_commit": git_meta.get("commit"),
                "is_release": git_meta.get("is_release"),
                "update_available": updates.get("update_available", False),
                "latest_release": updates.get("latest_release"),
                "release_url": updates.get("release_url"),
                "lcd": {
                    "connected": _is_lcd_connected(lcd_manager),
                    "port": lcd_manager.port if _is_lcd_connected(lcd_manager) else None,
                    "locator_active": bool(lcd_manager.locator_active if _is_lcd_connected(lcd_manager) else False)
                },
                "system_uptime_seconds": int(time.time() - psutil.boot_time()),
                "service_uptime_seconds": int(time.time() - SERVICE_START_TIME),
                "alsa_advisor": alsa_manager.get_alsa_advisor_diagnostics().get("summary", {}),
                "logging_status": {
                    "fallback_active": logging_fallback_active,
                    "target_file": logging_target_file,
                    "fallback_error": os.environ.get("LOGGING_FALLBACK_ERROR"),
                    "permissions_recovered": logging_recovered
                }
            }

            from core.resource_lock_manager import resource_lock_manager
            active_resource_locks = resource_lock_manager.get_active_locks()

            from core.hardware_health import hardware_health_manager
            hardware_health_data = hardware_health_manager.get_health_snapshot()
            try:
                notification_manager.notify_thermal_alerts(hardware_health_data)
            except Exception as e:
                logger.error(f"Error evaluating thermal notification alerts: {e}")

            global _LAST_TELEMETRY_SNAPSHOT
            _LAST_TELEMETRY_SNAPSHOT = {
                "system": system_data,
                "storages": storages_data,
                "task_stats": task_stats,
                "peers": peers_data,
            }

            await manager.broadcast({
                "type": "telemetry",
                "data": processes_data,
                "ha_triggers": ha_triggers_data,
                "task_executions": exec_data,
                "upcoming_tasks": upcoming_data,
                "system": system_data,
                "task_stats": task_stats,
                "storages": storages_data,
                "peers": peers_data,
                "resource_locks": active_resource_locks,
                "hardware_health": hardware_health_data,
            })

            from core.websocket_subscription_hub import subscription_hub
            await subscription_hub.broadcast_deltas(
                process_manager=process_manager, db_session_factory=SessionLocal
            )

        except Exception as e:
            logger.exception(f"Error in telemetry broadcast loop: {e}")
        await asyncio.sleep(1)

def _run_peer_sync_cycle():
    with SessionLocal() as db:
        peer_manager.sync_all_remote_nodes(db)
        peer_manager.purge_expired_leases(timeout_seconds=90, db_session=db)
        peer_manager.send_all_active_remote_heartbeats(db)

async def peer_federation_sync_loop():
    while True:
        await asyncio.sleep(30)
        try:
            await asyncio.to_thread(_run_peer_sync_cycle)
        except Exception as e:
            logger.error(f"Error in peer federation sync loop: {e}")

def _build_service_ha2b_fields(db: Session, svc: Any) -> Dict[str, Any]:
    """Assemble lightweight HA-2B replication, active lock, and pending-restart cluster counts."""
    if not getattr(svc, "ha_enabled", False):
        return {
            "ha_revision": 0,
            "ha_origin_node": None,
            "ha_sync_state": "synced",
            "ha_sync_error": None,
            "ha_config_hash": None,
            "ha_active_lock": None,
            "ha_cluster_pending_restarts": 0,
        }
    from core.ha_replication import get_local_active_lock

    suuid = getattr(svc, "ha_uuid", None)
    active_lock = get_local_active_lock(db, suuid) if suuid else None
    try:
        local_pending = 1 if (svc.status == "running" and svc.pending_change_mode != "none") else 0
    except Exception:
        local_pending = 0
    peer_pending = 0
    if suuid:
        for entry in (getattr(peer_manager, "_peer_parity_cache", None) or {}).values():
            snap = entry.get("snapshot") if isinstance(entry, dict) else None
            if not isinstance(snap, dict):
                continue
            for psvc in snap.get("ha_services") or []:
                if psvc.get("ha_uuid") == suuid and psvc.get("pending_restart"):
                    peer_pending += 1
                    break
    return {
        "ha_revision": int(getattr(svc, "ha_revision", 0) or 0),
        "ha_origin_node": getattr(svc, "ha_origin_node", None),
        "ha_sync_state": getattr(svc, "ha_sync_state", "synced") or "synced",
        "ha_sync_error": getattr(svc, "ha_sync_error", None),
        "ha_config_hash": getattr(svc, "ha_config_hash", None),
        "ha_active_lock": active_lock,
        "ha_cluster_pending_restarts": local_pending + peer_pending,
    }


def _enforce_ha_edit_lock_before_update(
    db: Session,
    svc: Any,
    request: Request,
    body_lock_token: Optional[str],
    next_ha_enabled: bool,
) -> Optional[str]:
    """Enforce active distributed HAEditLock before updating an HA-enabled service when HA peers exist."""
    if not bool(getattr(svc, "ha_enabled", False)) or not bool(next_ha_enabled):
        return None
    has_ha_peers = (
        db.query(PeerRemoteNode)
        .filter(
            PeerRemoteNode.allow_ha_replication == True,
            or_(PeerRemoteNode.node_role == None, PeerRemoteNode.node_role != "voter_only"),
        )
        .count()
        > 0
    )
    if not has_ha_peers or not getattr(svc, "ha_uuid", None):
        return None

    from core.ha_replication import _serialize_lock, cleanup_expired_locks
    from database.models import HAEditLock

    cleanup_expired_locks(db, svc.ha_uuid)
    token = (body_lock_token or request.headers.get("X-HA-Lock-Token") or "").strip()
    active_lock = db.query(HAEditLock).filter(HAEditLock.ha_uuid == svc.ha_uuid).first()
    if not active_lock:
        raise HTTPException(
            status_code=423,
            detail={
                "code": "HA_EDIT_LOCK_REQUIRED",
                "ha_uuid": svc.ha_uuid,
                "message": "Editing an HA service requires acquiring an HA cluster edit lock first.",
            },
        )
    if not token or active_lock.lock_token != token:
        raise HTTPException(
            status_code=423,
            detail={
                "code": "HA_EDIT_LOCKED",
                "lock": _serialize_lock(active_lock),
                "message": f"HA edit lock is currently held by '{active_lock.holder_actor}' on '{active_lock.holder_node_name}'.",
            },
        )
    return token


def _finalize_ha_service_create(db: Session, svc: Any) -> None:
    if not getattr(svc, "ha_enabled", False):
        return
    from core.ha_replication import get_local_ha_node_info, serialize_ha_service_payload

    local_node_id, _ = get_local_ha_node_info(db)
    svc.ha_revision = 1
    svc.ha_origin_node = local_node_id
    svc.ha_sync_state = "synced"
    svc.ha_sync_error = None
    payload = serialize_ha_service_payload(db, svc, strict=True)
    svc.ha_config_hash = payload["ha_config_hash"]


def _finalize_ha_service_update(
    db: Session,
    svc: Any,
    was_ha_enabled: bool,
    old_ha_uuid: Optional[str],
    lock_token_held: Optional[str],
) -> None:
    if was_ha_enabled and not getattr(svc, "ha_enabled", False):
        if old_ha_uuid:
            peer_manager.release_ha_edit_lock(db, ha_uuid=old_ha_uuid, force=True)
        svc.ha_uuid = None
        svc.ha_trigger_key = None
        svc.ha_revision = 0
        svc.ha_origin_node = None
        svc.ha_sync_state = "synced"
        svc.ha_sync_error = None
        svc.ha_config_hash = None
        return

    if not getattr(svc, "ha_enabled", False):
        return

    from core.ha_replication import get_local_ha_node_info, serialize_ha_service_payload

    local_node_id, _ = get_local_ha_node_info(db)
    if not was_ha_enabled:
        svc.ha_revision = 1
    else:
        svc.ha_revision = max(1, int(getattr(svc, "ha_revision", 0) or 0) + 1)
    svc.ha_origin_node = local_node_id
    svc.ha_sync_state = "synced"
    svc.ha_sync_error = None
    payload = serialize_ha_service_payload(db, svc, strict=True)
    svc.ha_config_hash = payload["ha_config_hash"]


def _post_commit_ha_sync_and_unlock(
    db: Session,
    svc: Any,
    lock_token_held: Optional[str] = None,
) -> None:
    if not getattr(svc, "ha_enabled", False):
        return
    try:
        peer_manager.push_ha_service_to_peers(db, service_id=svc.id)
    except Exception as push_err:
        logger.warning(f"Post-save HA service push error for service {svc.id}: {push_err}")
    try:
        ha_manager.schedule_service_reconcile(svc.id)
    except Exception as rec_err:
        logger.warning(f"Post-save HA lifecycle reconcile error for service {svc.id}: {rec_err}")
    if lock_token_held and svc.ha_uuid:
        try:
            peer_manager.release_ha_edit_lock(db, service_id=svc.id, lock_token=lock_token_held)
        except Exception as rel_err:
            logger.warning(f"Post-save HA lock release error for service {svc.id}: {rel_err}")


def _guard_and_prepare_ha_delete(svc: Any, ha_cluster_delete: bool) -> Tuple[Optional[str], int]:
    if not getattr(svc, "ha_enabled", False):
        return None, 0
    if not ha_cluster_delete:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "HA_DELETE_REQUIRES_SCOPE",
                "ha_uuid": getattr(svc, "ha_uuid", None),
                "service_id": svc.id,
                "service_name": svc.name,
                "message": (
                    "This service is managed by HA cluster replication. "
                    "Detach local HA first or confirm cluster-wide deletion (ha_cluster_delete=true)."
                ),
            },
        )
    return getattr(svc, "ha_uuid", None), max(1, int(getattr(svc, "ha_revision", 0) or 0) + 1)


def _finalize_ha_cluster_delete(db: Session, ha_uuid: Optional[str], del_rev: int) -> None:
    if not ha_uuid:
        return
    from core.ha_replication import ensure_ha_tombstone, get_local_ha_node_info
    from database.models import HAEditLock

    local_node_id, _ = get_local_ha_node_info(db)
    ensure_ha_tombstone(db, ha_uuid, del_rev, local_node_id)
    db.query(HAEditLock).filter(HAEditLock.ha_uuid == ha_uuid).delete(synchronize_session=False)
    db.commit()
    try:
        peer_manager.push_ha_service_delete_to_peers(db, ha_uuid, del_rev, local_node_id)
    except Exception as del_push_err:
        logger.warning(f"Cluster delete broadcast warning for {ha_uuid}: {del_push_err}")


def _get_startup_grace_delay() -> int:
    config_path = os.environ.get("CONFIG_FILE_PATH") or "ffmpeg-gui.conf"
    grace_delay = 10
    if os.path.exists(config_path):
        try:
            import configparser
            cfg = configparser.ConfigParser()
            cfg.read(config_path)
            if "watchdog" in cfg:
                grace_delay = cfg.getint("watchdog", "startup_grace_delay", fallback=10)
        except Exception:
            pass
    return grace_delay


async def auto_start_services(was_warm_reload: bool = False):
    grace_delay = _get_startup_grace_delay()

    logger.info(f"Watchdog / Auto-start: Waiting startup grace delay ({grace_delay}s)...")
    await asyncio.sleep(grace_delay)
    logger.info("Watchdog / Auto-start: Initializing service startup checks...")
    
    with SessionLocal() as db:
        all_services = db.query(MediaProcess).all()
        eligible_services = []
        for s in all_services:
            is_ha_master_only = (
                bool(getattr(s, 'ha_enabled', False))
                and (getattr(s, 'ha_policy', 'master_only') or 'master_only') == 'master_only'
            )
            if not is_ha_master_only and not getattr(s, 'auto_start', False):
                continue
            if getattr(s, 'ha_enabled', False):
                ok_boot, boot_reason = ha_manager.should_service_run_on_boot(s)
                if not ok_boot:
                    logger.info(f"Auto-start: Skipping HA service '{s.name}' (ID {s.id}) on boot — {boot_reason}")
                    continue
            eligible_services.append(s)

        sorted_services = sorted(
            eligible_services,
            key=lambda s: (
                s.startup_order if getattr(s, 'startup_order', None) is not None else 1,
                s.startup_delay if getattr(s, 'startup_delay', None) is not None else 0,
                s.id
            )
        )
        service_data = [
            {
                "id": s.id,
                "name": s.name,
                "order": getattr(s, 'startup_order', 1) or 1,
                "delay": getattr(s, 'startup_delay', 0) or 0
            }
            for s in sorted_services
        ]
        
    import random
    current_order = None
    for s_info in service_data:
        s_id = s_info["id"]
        s_name = s_info["name"]
        s_order = s_info["order"]
        s_delay = s_info["delay"]

        if s_id in process_manager.processes:
            logger.info(f"Auto-start: Service '{s_name}' (ID {s_id}) is already running/reattached. Skipping auto-start.")
            continue
            
        if current_order is not None and s_order != current_order:
            logger.info(f"Auto-start: Moving to Boot Order Tier #{s_order}...")
        current_order = s_order

        if s_delay > 0:
            logger.info(f"Auto-start [Order #{s_order}]: Service '{s_name}' (ID {s_id}) waiting configured startup delay ({s_delay}s)...")
            await asyncio.sleep(s_delay)

        jitter = random.uniform(0.05, 0.25)
        await asyncio.sleep(jitter)

        logger.info(f"Auto-starting service '{s_name}' (ID: {s_id}, Order #{s_order}, Delay: {s_delay}s)")
        try:
            await process_manager.start_process(s_id)
        except Exception as e:
            logger.error(f"Failed to auto-start service {s_id} ({s_name}): {e}")


async def run_boot_schedule_reconciliation(
    was_warm_reload: bool = False,
    grace_delay_override: Optional[int] = None,
):
    """
    Reconcile Start/Stop schedule windows independently of slow auto_start startup_delay tiers.
    Skipped on Warm Reload only if boot reconciliation already completed during this OS boot.
    """
    from core.schedule_reconciler import (
        is_boot_reconciled,
        mark_boot_reconciled,
        reconcile_boot_schedules,
    )

    if was_warm_reload and is_boot_reconciled():
        logger.info("Boot schedule reconciliation skipped (already completed on this boot before Warm Reload).")
        return

    wait_sec = grace_delay_override if grace_delay_override is not None else (_get_startup_grace_delay() + 2)
    if wait_sec > 0:
        logger.info(f"Boot schedule reconciliation: waiting {wait_sec}s for Order #1 infrastructure readiness...")
        await asyncio.sleep(wait_sec)

    try:
        summary = await reconcile_boot_schedules(SessionLocal, process_manager)
        mark_boot_reconciled()
        logger.info(
            f"Boot schedule reconciliation completed (started={len(summary.get('started', []))}, "
            f"skipped={len(summary.get('skipped', []))})."
        )
    except Exception as rec_err:
        logger.error(f"Boot schedule reconciliation failed: {rec_err}")

# Global LCD Manager instance
lcd_manager = None


def _is_lcd_connected(mgr) -> bool:
    """Return True only when lcd_manager has an active, open hardware connection."""
    if not mgr:
        return False
    if hasattr(mgr, "is_connected"):
        return bool(mgr.is_connected)
    return bool(getattr(mgr, "_running", False))


def _has_crystalfontz_hardware() -> bool:
    """Detect whether any Crystalfontz serial/USB hardware is attached to this host."""
    try:
        import serial.tools.list_ports

        for port_info in serial.tools.list_ports.comports():
            vid = getattr(port_info, "vid", None)
            desc = (getattr(port_info, "description", "") or "").lower()
            mfg = (getattr(port_info, "manufacturer", "") or "").lower()
            if vid == 0x223B or "crystalfontz" in desc or "crystalfontz" in mfg or "cfa" in desc or "cfa" in mfg:
                return True
    except Exception as e:
        logger.debug(f"Error scanning serial ports for Crystalfontz LCD: {e}")
    return False


def _reconcile_lcd_on_startup(db_session_factory, process_mgr, task_mgr):
    """
    Start LCDManager if enabled, or non-destructively disable lcd_enabled in DB when
    moving a disk onto a host without attached Crystalfontz LCD hardware.
    Preserves port, alias, model, brightness, and LED profile settings for future re-enable.
    """
    try:
        with db_session_factory() as db:
            from database.models import SystemSettings
            settings = db.query(SystemSettings).first()
            if not settings or not settings.lcd_enabled:
                return None

            from core.lcd.manager import LCDManager
            mgr = LCDManager(
                db_session_factory=db_session_factory,
                process_manager=process_mgr,
                task_manager=task_mgr,
                port=settings.lcd_port
            )
            mgr.start()
            if _is_lcd_connected(mgr):
                return mgr

            if not _has_crystalfontz_hardware():
                settings.lcd_enabled = False
                db.commit()
                logger.info(
                    f"LCD configured on {settings.lcd_port} was not detected and no Crystalfontz "
                    "device is attached; automatically disabled lcd_enabled while preserving config."
                )
                return None

            return mgr
    except Exception as e:
        logger.error(f"Failed to start LCD manager on startup: {e}")
        return None

# Global Discovery Beacon instance
discovery_beacon_service = None

# Global CloudHub Tunnel instance
cloud_tunnel_client = None
_main_event_loop: Optional[asyncio.AbstractEventLoop] = None


def _schedule_cloudhub_tunnel_transition(client: Any, enabled: bool) -> bool:
    """Schedule async CloudTunnelClient start/stop safely from sync threadpool endpoints."""
    if client is None:
        return False
    loop = _main_event_loop or getattr(client, "_loop", None)
    if loop is not None and loop.is_running():
        coro = client.start() if enabled else client.stop()
        asyncio.run_coroutine_threadsafe(coro, loop)
        return True
    try:
        running_loop = asyncio.get_running_loop()
    except RuntimeError:
        logger.warning("Skipping CloudTunnelClient transition: no running event loop available.")
        return False
    coro = client.start() if enabled else client.stop()
    running_loop.create_task(coro)
    return True

def sanitize_process_config_data(input_config: dict, filter_config: dict) -> bool:
    """
    Sanitize input_config and filter_config for non-decodable inputs and stale peer/provider metadata.
    Mutates dicts in-place. Returns True if any changes were made.
    """
    _HWACCEL_UNSUPPORTED_INPUT_TYPES = {'lavfi_video', 'lavfi_audio', 'alsa'}
    _PEER_AUX_INPUT_TYPES = {'srt', 'rtsp', 'rtmp', 'hls', 'whip', 'icecast', 'http_audio'}
    is_dirty = False

    def _sanitize_input_node(node: Any) -> bool:
        if not isinstance(node, dict):
            return False
        dirty = False
        node_type = (node.get('type') or '').lower()
        if node_type in _HWACCEL_UNSUPPORTED_INPUT_TYPES:
            if node.get('hwaccel') != 'none' or node.get('frames_destination') != 'cpu' or node.get('hwaccel_output_format') != '':
                node['hwaccel'] = 'none'
                node['frames_destination'] = 'cpu'
                node['hwaccel_output_format'] = ''
                dirty = True

        if node_type and node_type not in _PEER_AUX_INPUT_TYPES:
            for key in (
                'peer_node_id', 'peer_service_id', 'mediamtx_mode', 'service_target',
                'mediamtx_target_type', 'path_id', 'stream_action', 'icecast_mode', 'icecast_target_type'
            ):
                if key in node:
                    node.pop(key, None)
                    dirty = True
            if node_type not in ('desktop', 'pipewire', 'pipewire_hub', 'aes67') and 'provider_service_id' in node:
                node.pop('provider_service_id', None)
                dirty = True
        elif node_type in _PEER_AUX_INPUT_TYPES:
            if (
                node.get('service_target') == 'manual'
                or node.get('mediamtx_target_type') == 'external'
                or node.get('icecast_target_type') == 'external'
            ):
                for key in ('peer_node_id', 'peer_service_id'):
                    if key in node:
                        node.pop(key, None)
                        dirty = True
        return dirty

    if not input_config:
        return is_dirty

    if 'input1' in input_config:
        if _sanitize_input_node(input_config.get('input1')):
            is_dirty = True
        if input_config.get('use_secondary_input') and 'input2' in input_config:
            if _sanitize_input_node(input_config.get('input2')):
                is_dirty = True
    else:
        if _sanitize_input_node(input_config):
            is_dirty = True

    # Check global/advanced hwaccel if primary input is unsupported
    primary_input_type = (
        input_config['input1'].get('type', '') if 'input1' in input_config and isinstance(input_config.get('input1'), dict)
        else input_config.get('type', '')
    )
    if primary_input_type in _HWACCEL_UNSUPPORTED_INPUT_TYPES and filter_config:
        advanced = filter_config.get('advanced', {})
        if advanced.get('hwaccel') and advanced.get('hwaccel') != 'none':
            advanced['hwaccel'] = 'none'
            advanced['hwaccel_output_format'] = ''
            filter_config['advanced'] = advanced
            is_dirty = True

    return is_dirty

def sanitize_output_config_data(output_config: dict) -> bool:
    """
    Sanitize output_config to ensure auxiliary provider and remote peer fields
    (MediaMTX / Icecast) are strictly stripped when the output type is non-auxiliary
    (e.g. HLS, File, UDP, ALSA, DeckLink) or configured in manual/external mode.
    Mutates dict in-place. Returns True if any changes were made.
    """
    if not output_config or not isinstance(output_config, dict):
        return False

    is_dirty = False
    out_type = output_config.get("type")

    # Strip storage & HLS fields when destination does not write to disk storage
    if out_type not in ('file', 'hls'):
        for key in (
            'storage_id', 'relative_path', 'hls_method', 'hls_time', 'hls_list_size',
            'hls_delete_segments', 'hls_abr_enabled', 'hls_stream_name', 'variants'
        ):
            if key in output_config:
                output_config.pop(key, None)
                is_dirty = True
    elif out_type == 'file':
        for key in (
            'hls_method', 'hls_time', 'hls_list_size',
            'hls_delete_segments', 'hls_abr_enabled', 'hls_stream_name', 'variants'
        ):
            if key in output_config:
                output_config.pop(key, None)
                is_dirty = True

    # Only srt, rtsp, rtmp, whip, icecast, pipewire, pipewire_hub, aes67 can possibly connect to auxiliary providers
    if out_type not in ('srt', 'rtsp', 'rtmp', 'whip', 'icecast', 'pipewire', 'pipewire_hub', 'aes67'):
        for key in (
            'provider_service_id', 'mediamtx_mode', 'service_target', 'mediamtx_target_type',
            'path_id', 'stream_action', 'peer_node_id', 'peer_service_id', 'icecast_mode'
        ):
            if key in output_config:
                output_config.pop(key, None)
                is_dirty = True
    elif out_type in ('srt', 'rtsp', 'rtmp', 'whip'):
        if (
            output_config.get('mediamtx_mode') is False
            or output_config.get('service_target') == 'manual'
            or output_config.get('mediamtx_target_type') == 'external'
        ):
            for key in (
                'provider_service_id', 'mediamtx_mode', 'service_target', 'mediamtx_target_type',
                'path_id', 'stream_action', 'peer_node_id', 'peer_service_id'
            ):
                if key in output_config:
                    output_config.pop(key, None)
                    is_dirty = True
    elif out_type == 'icecast':
        if output_config.get('icecast_mode') == 'remote' or output_config.get('icecast_target_type') == 'external':
            for key in ('provider_service_id', 'peer_node_id', 'peer_service_id'):
                if key in output_config:
                    output_config.pop(key, None)
                    is_dirty = True
    elif out_type in ('pipewire', 'pipewire_hub', 'aes67'):
        for key in ('peer_node_id', 'peer_service_id'):
            if key in output_config:
                output_config.pop(key, None)
                is_dirty = True
        p_id = output_config.get('provider_service_id') or output_config.get('pipewire_service_id')
        if p_id is not None:
            try:
                p_id_int = int(p_id)
                if output_config.get('provider_service_id') != p_id_int:
                    output_config['provider_service_id'] = p_id_int
                    is_dirty = True
                if output_config.get('pipewire_service_id') != p_id_int:
                    output_config['pipewire_service_id'] = p_id_int
                    is_dirty = True
            except (ValueError, TypeError):
                pass

    return is_dirty

def sanitize_database_processes(db: Session):
    """Scan all processes and tasks in the database and fix invalid GPU/VRAM or stale provider configs."""
    from sqlalchemy.orm.attributes import flag_modified
    from database.models import ScheduledTask
    import copy
    processes = db.query(MediaProcess).all()
    updated_count = 0
    for p in processes:
        proc_changed = False
        input_cfg = copy.deepcopy(p.input_config) if p.input_config else {}
        filter_cfg = copy.deepcopy(p.filter_config) if p.filter_config else {}
        output_cfg = copy.deepcopy(p.output_config) if p.output_config else {}
        in_dirty = sanitize_process_config_data(input_cfg, filter_cfg)
        out_dirty = sanitize_output_config_data(output_cfg)
        if in_dirty or out_dirty:
            if in_dirty:
                p.input_config = input_cfg
                p.filter_config = filter_cfg
                try:
                    flag_modified(p, "input_config")
                    flag_modified(p, "filter_config")
                except Exception:
                    pass
            if out_dirty:
                p.output_config = output_cfg
                try:
                    flag_modified(p, "output_config")
                except Exception:
                    pass
            proc_changed = True

        # Keep last_started_config aligned with non-CLI sanitization so startup cleanup
        # never triggers false PENDING REBOOT badges on already-running services.
        if isinstance(p.last_started_config, dict):
            last_started = copy.deepcopy(p.last_started_config)
            started_cfg = (
                last_started["config"]
                if "config" in last_started and isinstance(last_started["config"], dict)
                else last_started
            )
            last_in = started_cfg.get("input_config")
            last_flt = started_cfg.get("filter_config")
            last_out = started_cfg.get("output_config")

            last_in_dirty = False
            if isinstance(last_in, dict):
                flt_arg = last_flt if isinstance(last_flt, dict) else {}
                last_in_dirty = sanitize_process_config_data(last_in, flt_arg)

            last_out_dirty = False
            if isinstance(last_out, dict):
                last_out_dirty = sanitize_output_config_data(last_out)

            if last_in_dirty or last_out_dirty:
                p.last_started_config = last_started
                try:
                    flag_modified(p, "last_started_config")
                except Exception:
                    pass
                proc_changed = True

        if proc_changed:
            updated_count += 1

    tasks = db.query(ScheduledTask).all()
    for t in tasks:
        output_cfg = copy.deepcopy(t.output_config) if t.output_config else {}
        if sanitize_output_config_data(output_cfg):
            t.output_config = output_cfg
            try:
                flag_modified(t, "output_config")
            except Exception:
                pass
            updated_count += 1

    if updated_count > 0:
        db.commit()
        logger.info(f"Sanitized {updated_count} process/task configurations in database (GPU / Stale provider metadata).")

@app.on_event("startup")
async def startup_event():
    global _startup_initialized
    with _startup_lock:
        if _startup_initialized:
            logger.debug("Startup: Background services already initialized for this process. Skipping duplicate startup invocation.")
            return
        _startup_initialized = True

    logger.info("Startup: Checking and cleaning up stale build profiles, processes and tasks...")
    try:
        from core.daemon_log_reader import install_daemon_ring_handler
        install_daemon_ring_handler()
    except Exception as ring_err:
        logger.warning(f"Failed installing daemon ring log handler: {ring_err}")

    was_warm_reload = False
    try:
        from core.schedule_reconciler import consume_warm_reload_marker
        was_warm_reload = consume_warm_reload_marker()
    except Exception as wr_err:
        logger.warning(f"Failed checking warm reload marker on startup: {wr_err}")

    try:
        audit_logger.log(
            action="SYSTEM_STARTUP",
            target_type="system",
            target_id="daemon",
            target_name="ffmpeg-gui",
            channel="system",
            username="system",
            ip_address="127.0.0.1",
            details=f"Daemon started (v{backend_version}, mode={'warm_reload' if was_warm_reload else 'cold_boot'})",
            relay_to_cloudhub=False,
        )
        if os.environ.get("LOGGING_FALLBACK_ACTIVE", "false").lower() == "true":
            fb_target = os.environ.get("LOGGING_TARGET_FILE") or "unknown"
            fb_err = os.environ.get("LOGGING_FALLBACK_ERROR") or "permission denied"
            audit_logger.log(
                action="LOGGING_FALLBACK",
                target_type="system",
                target_id="daemon",
                target_name="ffmpeg-gui",
                channel="system",
                username="system",
                ip_address="127.0.0.1",
                details=f"Log target '{fb_target}' not writable ({fb_err}); using journalctl/console fallback",
                relay_to_cloudhub=False,
            )
    except Exception as startup_audit_err:
        logger.debug(f"Startup audit log failed: {startup_audit_err}")
    active_pids = set()
    try:
        with SessionLocal() as db:
            # Clean up stale DB configurations on startup
            try:
                sanitize_database_processes(db)
            except Exception as e:
                logger.error(f"Failed to sanitize database processes on startup: {e}")

            try:
                refresh_hls_routes_cache(db)
            except Exception as e:
                logger.error(f"Failed to refresh HLS routes cache on startup: {e}")

            stale_builds = db.query(FfmpegBuild).filter(FfmpegBuild.status == "building").all()
            for build in stale_builds:
                build.status = "failed"
                build.build_log_summary = "Build aborted (server restarted)"
                logger.info(f"Cleaned up stale build profile ID {build.id} on startup.")
            
            non_stopped_processes = db.query(MediaProcess).filter(MediaProcess.status.in_(["running", "starting", "restarting", "error"])).all()
            for p in non_stopped_processes:
                if p.status == "running" and p.pid and psutil.pid_exists(p.pid):
                    if p.debug_mode:
                        logger.info(f"Startup: Process '{p.name}' (ID: {p.id}) is in debug mode. Cannot re-attach live pipes. Marking as stopped to force restart.")
                        p.status = "stopped"
                        p.restart_count = 0
                        p.pid = None
                        p.cpu_usage = 0
                        p.ram_usage = 0
                        p.fps = "0"
                        p.bitrate = "0 kb/s"
                        p.speed = "0x"
                    else:
                        logger.info(f"Startup: Process '{p.name}' (ID: {p.id}) is alive with PID {p.pid}. Re-attaching watchdog.")
                        reattached_pids = process_manager.reattach_process(p.id, p.pid)
                        if isinstance(reattached_pids, (list, set, tuple)):
                            for r_pid in reattached_pids:
                                active_pids.add(r_pid)
                        else:
                            active_pids.add(p.pid)
                else:
                    logger.info(f"Startup: Process '{p.name}' (ID: {p.id}) is NOT alive in OS (status was {p.status}). Cleaning up.")
                    p.status = "stopped"
                    p.restart_count = 0
                    p.pid = None
                    p.cpu_usage = 0
                    p.ram_usage = 0
                    p.fps = "0"
                    p.bitrate = "0 kb/s"
                    p.speed = "0x"
            
            all_processes = db.query(MediaProcess).all()
            for p in all_processes:
                if p.id in process_manager.processes or (p.status == "running" and p.pid and psutil.pid_exists(p.pid)):
                    logger.info(f"Startup: Skipping file permissions reset for running process '{p.name}' (ID: {p.id}) to preserve active progress logs.")
                    continue
                try:
                    prepare_process_file_permissions(process_id=p.id, logger=logger)
                except Exception as p_err:
                    logger.debug(f"Failed to prepare file permissions for process {p.id}: {p_err}")

            stale_executions = db.query(TaskExecution).filter(TaskExecution.status == "running").all()
            for ex in stale_executions:
                ex.status = "interrupted"
                ex.error_message = "Server restarted during execution"
                ex.stopped_at = datetime.datetime.utcnow()
                ex.pid = None
                ex.cpu_usage = 0
                ex.ram_usage = 0
                logger.info(f"Cleaned up stale running task execution ID {ex.id} on startup.")
            db.commit()
    except Exception as e:
        logger.error(f"Failed to clean up stale builds/processes/tasks on startup: {e}")

    try:
        # Protect all active processes and their direct OS child processes from cleanup sweep
        for active_pid in list(active_pids):
            try:
                proc = psutil.Process(active_pid)
                for child in proc.children(recursive=True):
                    active_pids.add(child.pid)
            except Exception:
                pass
        cleanup_rogue_processes(active_pids=active_pids)
    except Exception as e:
        logger.error(f"Failed to clean up rogue processes on startup: {e}")

    try:
        from core.media_recording import reconcile_orphaned_recordings
        active_svc_ids = set(process_manager.processes.keys()) | set(process_manager.reattached_pids.keys())
        asyncio.create_task(reconcile_orphaned_recordings(SessionLocal, active_svc_ids))
    except Exception as e:
        logger.warning(f"Failed scheduling orphaned media recording reconciliation: {e}")

    # Start LCD Manager if enabled (or non-destructively auto-disable if hardware is absent)
    global lcd_manager
    lcd_manager = _reconcile_lcd_on_startup(SessionLocal, process_manager, task_manager)

    # Synchronize dependencies and reconcile active leases for all running services
    try:
        with SessionLocal() as db:
            from core.dependency_manager import dependency_manager
            from database.models import ScheduledTask
            for t in db.query(ScheduledTask).all():
                dependency_manager.sync_auto_dependencies('task', t.id, t.input_config, t.output_config, db)
            dependency_manager.reconcile_active_leases(db)
            logger.info("Auto-synchronized service/task dependencies and reconciled active leases on startup.")
    except Exception as e:
        logger.error(f"Failed to reconcile dependencies/leases on startup: {e}")

    # Reconcile PipeWire matrix connections for any surviving or reattached hubs
    try:
        process_manager.notify_pipewire_matrix_change()
    except Exception as e:
        logger.warning(f"Failed to reconcile PipeWire patchbay on startup: {e}")

    try:
        ha_manager.initialize_triggers_sync()
        await ha_manager.start_monitor_loop()
    except Exception as ha_err:
        logger.error(f"Failed initializing HA triggers on startup: {ha_err}")

    asyncio.create_task(telemetry_broadcast_loop())
    asyncio.create_task(auto_start_services(was_warm_reload=was_warm_reload))
    asyncio.create_task(run_boot_schedule_reconciliation(was_warm_reload=was_warm_reload))
    asyncio.create_task(peer_federation_sync_loop())
    asyncio.create_task(task_manager.execute_on_boot_cleanup())
    await task_manager.start_log_monitor()
    await scheduler.start()

    try:
        config_path = os.environ.get("CONFIG_FILE_PATH") or "ffmpeg-gui.conf"
        if os.path.exists(config_path):
            import configparser
            config = configparser.ConfigParser()
            config.read(config_path)
            if "notifications" in config:
                notification_manager.load_config(dict(config["notifications"]))
    except Exception as e:
        logger.error(f"Failed to load notification config on startup: {e}")

    try:
        notification_manager.start_worker()
    except Exception as e:
        logger.error(f"Failed to start notification worker on startup: {e}")

    try:
        with SessionLocal() as mute_db:
            notification_manager.sync_service_mutes_from_db(mute_db)
    except Exception as e:
        logger.error(f"Failed to hydrate service notification mutes on startup: {e}")

    try:
        with SessionLocal() as db:
            from database.models import SystemSettings
            settings = db.query(SystemSettings).first()
            if settings:
                from core.hardware_health import hardware_health_manager
                hardware_health_manager.configure(
                    warning_threshold_c=settings.thermal_warning_threshold,
                    critical_threshold_c=settings.thermal_critical_threshold,
                    active_protection=settings.thermal_active_protection
                )
        from core.hardware_health import hardware_health_manager
        hardware_health_manager.start_worker()
    except Exception as e:
        logger.error(f"Failed to start hardware health manager on startup: {e}")

    global discovery_beacon_service
    try:
        from core.discovery_beacon import DiscoveryBeaconService
        beacon_enabled = True
        beacon_port = 59990
        config_path = os.environ.get("CONFIG_FILE_PATH") or "ffmpeg-gui.conf"
        if not os.path.exists(config_path) and os.path.exists("/etc/ffmpeg-gui/ffmpeg-gui.conf"):
            config_path = "/etc/ffmpeg-gui/ffmpeg-gui.conf"
        if os.path.exists(config_path):
            import configparser
            cp = configparser.ConfigParser()
            cp.read(config_path)
            if "network" in cp:
                beacon_enabled = cp["network"].getboolean("discovery_beacon_enabled", fallback=True)
                beacon_port = cp["network"].getint("discovery_beacon_port", fallback=59990)
        
        with SessionLocal() as db_start:
            from database.models import SystemSettings
            sys_set = db_start.query(SystemSettings).first()
            if sys_set and sys_set.discovery_beacon_enabled is not None:
                beacon_enabled = bool(sys_set.discovery_beacon_enabled)
                
        if beacon_enabled:
            discovery_beacon_service = _create_discovery_beacon_service(port=beacon_port)
            discovery_beacon_service.start()
    except Exception as e:
        logger.warning(f"Failed to start discovery beacon on startup: {e}")

    global cloud_tunnel_client, _main_event_loop
    try:
        _main_event_loop = asyncio.get_running_loop()
        from core.cloud_tunnel_client import CloudTunnelClient
        cloud_tunnel_client = CloudTunnelClient(asgi_app=app, db_session_factory=SessionLocal)
        with SessionLocal() as db_start:
            from database.models import SystemSettings
            sys_set = db_start.query(SystemSettings).first()
            if sys_set and sys_set.cloudhub_enabled:
                await cloud_tunnel_client.start()
    except Exception as e:
        logger.warning(f"Failed to initialize cloud tunnel client on startup: {e}")

    def _init_media_storages_bg():
        try:
            from core.media_manager import ensure_all_media_storage_folders, cleanup_stale_uploads
            with SessionLocal() as db_media:
                ensure_all_media_storage_folders(db_media)
                removed_parts = cleanup_stale_uploads(db_media)
                if removed_parts:
                    logger.info(f"Startup: Cleaned {removed_parts} stale chunked upload file(s).")
        except Exception as e:
            logger.warning(f"Failed initializing Media Manager storage folders on startup: {e}")

    # Run media storage initialization off the startup critical path so offline NFS mounts cannot stall boot or CloudHub
    asyncio.create_task(asyncio.to_thread(_init_media_storages_bg))

@app.on_event("shutdown")
async def shutdown_event():
    global _shutdown_initialized
    with _shutdown_lock:
        if _shutdown_initialized:
            logger.debug("Shutdown: Orchestrator teardown already executed for this process. Skipping duplicate shutdown call.")
            return
        _shutdown_initialized = True

    logger.info("Shutdown: Stopping scheduler...")
    await scheduler.stop()
    await task_manager.stop_log_monitor()
    try:
        await ha_manager.stop_monitor_loop()
    except Exception as ha_err:
        logger.warning(f"Failed stopping HA trigger monitor cleanly: {ha_err}")
    
    try:
        from core.hardware_health import hardware_health_manager
        hardware_health_manager.stop_worker()
    except Exception as e:
        logger.error(f"Failed to stop hardware health manager on shutdown: {e}")

    try:
        notification_manager.stop_worker()
    except Exception as e:
        logger.error(f"Failed to stop notification worker on shutdown: {e}")


    global lcd_manager
    if lcd_manager:
        logger.info("Shutdown: Stopping LCD manager...")
        lcd_manager.stop()

    global discovery_beacon_service
    if discovery_beacon_service:
        logger.info("Shutdown: Stopping discovery beacon...")
        try:
            discovery_beacon_service.stop()
        except Exception:
            pass
        discovery_beacon_service = None

    global cloud_tunnel_client
    if cloud_tunnel_client:
        logger.info("Shutdown: Stopping cloud tunnel client...")
        try:
            await cloud_tunnel_client.stop()
        except Exception:
            pass
        cloud_tunnel_client = None

    if is_reload_mode:
        logger.info("Shutdown: Warm Reload mode active. Preserving child stream processes for re-attach on reload.")
        try:
            from core.schedule_reconciler import write_warm_reload_marker
            write_warm_reload_marker()
        except Exception as wr_err:
            logger.warning(f"Failed writing warm reload marker on shutdown: {wr_err}")
    else:
        logger.info("Shutdown: Clean Stop mode active. Stopping all managed child stream processes...")
        try:
            from core.schedule_reconciler import clear_boot_reconciled_marker
            clear_boot_reconciled_marker()
        except Exception as br_err:
            logger.warning(f"Failed clearing boot reconciled marker on shutdown: {br_err}")
        try:
            await process_manager.stop_all_processes(graceful=True)
        except Exception as e:
            logger.error(f"Failed to stop all processes on shutdown: {e}")


alerted_storages = set()

def notify_build_result(build_id: int, build_name: str, success: bool, version_output: Optional[str] = None, disk_usage_mb: Optional[float] = None, auto_clean: bool = False, error_msg: Optional[str] = None):
    nm = NotificationManager()
    if nm.is_enabled() and nm.config.get("notify_build_results", True):
        if success:
            subject = f"[FFmpeg-GUI Alert] FFmpeg Build Successful: {build_name}"
            body_parts = [
                f"FFmpeg compilation for profile '{build_name}' (ID: {build_id}) completed successfully.\n",
                "━━━ FFMPEG BUILD SUCCESSFUL ━━━\n"
            ]
            if version_output:
                body_parts.append(version_output.strip())
            else:
                body_parts.append("FFmpeg binary created and verified.")

            if disk_usage_mb is not None:
                body_parts.append(f"\nDisk Usage: {disk_usage_mb} MB")

            if auto_clean:
                body_parts.append("\n━━━ AUTO-CLEAN ENABLED ━━━\nCleaning temporary build sources to save space...\nSources cleaned successfully.")

            body = "\n".join(body_parts)
        else:
            subject = f"[FFmpeg-GUI Alert] FFmpeg Build Failed: {build_name}"
            body = f"FFmpeg compilation for profile '{build_name}' (ID: {build_id}) failed.\n\n━━━ FFMPEG BUILD FAILED ━━━\n\nError details / Log summary:\n{error_msg or 'Unknown compilation error.'}"

        nm.enqueue_notification({
            "subject": subject,
            "body": body
        })

def notify_ssl_warning(domain: str, days_remaining: int, error_msg: Optional[str] = None):
    nm = NotificationManager()
    if nm.is_enabled() and nm.config.get("notify_ssl_alerts", True):
        body = f"SSL Certificate for domain '{domain}' expires in {days_remaining} days."
        if error_msg:
            body += f"\nDetails: {error_msg}"
        nm.enqueue_notification({
            "subject": f"[FFmpeg-GUI Alert] SSL Certificate Warning: {domain}",
            "body": body
        })

def notify_storage_alert(storage_id: int, storage_name: str, storage_path: str, percent: float):
    nm = NotificationManager()
    if nm.is_enabled() and nm.config.get("notify_storage_alerts", True):
        nm.enqueue_notification({
            "subject": f"[FFmpeg-GUI Alert] Storage Space Warning: {storage_name}",
            "body": f"Storage '{storage_name}' ({storage_path}) space usage is at {percent}%, exceeding the 90% threshold."
        })


# ── Build WebSocket (per-build log streaming) ────────────────────

@app.websocket("/ws/build/{build_id}")
async def websocket_build(websocket: WebSocket, build_id: int):
    ctx = AuthzContext.from_websocket(websocket)
    if not ctx.has_domain("forge", "operate"):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    token = websocket.cookies.get(auth_manager.COOKIE_NAME) or websocket.query_params.get("token")
    if not token:
        auth_hdr = websocket.headers.get("authorization")
        if auth_hdr:
            token = auth_hdr.replace("Bearer ", "").strip()
            
    with SessionLocal() as db:
        from database.models import SystemSettings
        settings = db.query(SystemSettings).first()
        gui_password = settings.gui_password if settings else None
        
    if gui_password:
        is_valid = bool(token and (auth_manager.validate_session(token, gui_password) or secrets.compare_digest(token, gui_password)))
        if not is_valid:
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
            return

    await websocket.accept()
    
    # Send existing logs from file if it exists
    with SessionLocal() as db_session:
        build = db_session.query(FfmpegBuild).get(build_id)
        storage_path = build.storage.path if build and build.storage else None
    log_file_path = os.path.join(build_manager.get_build_path(build_id, builds_root=storage_path), "build.log")
    if os.path.exists(log_file_path):
        try:
            with open(log_file_path, "r", errors="replace") as f:
                content = f.read()
                if content:
                    # Send split lines to match line-by-line format expected by frontend
                    for line in content.splitlines(keepends=True):
                        await websocket.send_text(line)
        except Exception as e:
            logger.error(f"Error sending initial build logs: {e}")

    if build_id not in build_ws_connections:
        build_ws_connections[build_id] = []
    build_ws_connections[build_id].append(websocket)
    try:
        while True:
            await websocket.receive_text()
    except (WebSocketDisconnect, Exception):
        build_ws_connections[build_id].remove(websocket)
        if not build_ws_connections[build_id]:
            del build_ws_connections[build_id]


# ── Root ──────────────────────────────────────────────────────────

@app.get("/api/status")
def read_root() -> dict:
    global lcd_manager
    git_meta = get_git_metadata()
    updates = check_latest_release(backend_version)
    return {
        "status": "online", 
        "message": "FFMPEG Orchestrator API is running",
        "version": backend_version,
        "schema_version": schema_version,
        "git_branch": git_meta.get("branch"),
        "git_commit": git_meta.get("commit"),
        "is_release": git_meta.get("is_release"),
        "update_available": updates.get("update_available", False),
        "latest_release": updates.get("latest_release"),
        "release_url": updates.get("release_url"),
        "lcd": {
            "connected": _is_lcd_connected(lcd_manager),
            "port": lcd_manager.port if _is_lcd_connected(lcd_manager) else None
        },
        "system_uptime_seconds": int(time.time() - psutil.boot_time()),
        "service_uptime_seconds": int(time.time() - SERVICE_START_TIME)
    }

@app.post("/api/system/check-updates")
def manual_check_updates() -> dict:
    return check_latest_release(backend_version, force=True)

@app.get("/api/system/network/interfaces")
def get_system_network_interfaces() -> dict:
    try:
        from core.network_inspector import get_network_interfaces
    except ImportError:
        from backend.core.network_inspector import get_network_interfaces
    return {"interfaces": get_network_interfaces()}

@app.get("/api/system/network/port-matrix")
def get_system_port_matrix(db: Session = Depends(get_db)) -> dict:
    try:
        from core.network_inspector import get_active_port_matrix, generate_firewall_rules
    except ImportError:
        from backend.core.network_inspector import get_active_port_matrix, generate_firewall_rules

    settings_dict = {
        "bind_address": os.environ.get("BIND_ADDRESS", "0.0.0.0"),
        "gui_port": int(os.environ.get("ACTIVE_PORT", 8000)),
        "https_port": 8443,
        "ssl_enabled": False
    }
    config_path = os.environ.get("CONFIG_FILE_PATH")
    if config_path and os.path.exists(config_path):
        import configparser
        cp = configparser.ConfigParser()
        cp.read(config_path)
        if "network" in cp:
            net = cp["network"]
            settings_dict["bind_address"] = net.get("bind_address", fallback=settings_dict["bind_address"])
            settings_dict["gui_port"] = net.getint("http_port", fallback=net.getint("gui_port", fallback=settings_dict["gui_port"]))
            settings_dict["https_port"] = net.getint("https_port", fallback=settings_dict["https_port"])
            settings_dict["ssl_enabled"] = net.getboolean("ssl_enabled", fallback=settings_dict["ssl_enabled"])

    matrix = get_active_port_matrix(db, settings=settings_dict)
    firewall_rules = generate_firewall_rules(matrix)
    return {
        "matrix": matrix,
        "firewall_rules": firewall_rules
    }

@app.post("/settings/lcd/probe")
def probe_lcd_ports():
    import serial.tools.list_ports
    from core.lcd.drivers.cfa635 import Cfa635Driver
    
    ports = serial.tools.list_ports.comports()
    detected_ports = []
    
    global lcd_manager
    
    # List of registered drivers to try
    drivers = [Cfa635Driver]
    
    for port_info in ports:
        port_device = port_info.device
        
        # If the port is currently used by our active manager, skip serial open probe
        if _is_lcd_connected(lcd_manager) and lcd_manager.port == port_device:
            detected_ports.append({
                "port": port_device,
                "driver": "Cfa635Driver",
                "description": f"{port_info.description} (Active)"
            })
            continue
            
        is_cf_vid = (getattr(port_info, 'vid', None) == 0x223B)
        desc = (port_info.description or "").lower()
        mfg = (getattr(port_info, 'manufacturer', '') or "").lower()
        is_cf_desc = "crystalfontz" in desc or "crystalfontz" in mfg or "cfa" in desc or "cfa" in mfg

        for driver in drivers:
            if is_cf_vid or is_cf_desc or driver.probe(port_device):
                detected_ports.append({
                    "port": port_device,
                    "driver": driver.__name__,
                    "description": port_info.description
                })
                break
                
    return {"ports": detected_ports}

class LocatorRequest(BaseModel):
    active: bool

@app.post("/api/lcd/locator")
def toggle_lcd_locator(req: LocatorRequest):
    global lcd_manager
    if not _is_lcd_connected(lcd_manager):
        raise HTTPException(status_code=400, detail="LCD subsystem not connected")
    lcd_manager.locator_active = req.active
    return {"status": "ok", "active": req.active}

@app.get("/api/lcd/locator")
def get_lcd_locator_status():
    global lcd_manager
    active = lcd_manager.locator_active if _is_lcd_connected(lcd_manager) else False
    return {"active": active}


# ══════════════════════════════════════════════════════════════════
# BUILD PROFILES CRUD
# ══════════════════════════════════════════════════════════════════

@app.get("/builds")
def list_builds(request: Request = None, db: Session = Depends(get_db)):
    """List all build profiles."""
    if request is not None:
        ctx = AuthzContext.from_request(request)
        if not ctx.is_owner and not (ctx.has_domain("forge", "monitor") or ctx.has_any_process_level(db, "monitor")):
            return []
    builds = db.query(FfmpegBuild).order_by(FfmpegBuild.created_at.desc()).all()
    sched_map = _get_active_forge_schedule_map(db, builds=builds)
    return [_serialize_build(b, scheduled_forge_tasks=sched_map) for b in builds]


# ── Static /builds/* routes (must be declared BEFORE /builds/{build_id}) ──

@app.get("/builds/tags/ffmpeg")
async def get_ffmpeg_tags():
    """List available FFmpeg git tags from the remote repository."""
    tags = await build_manager.fetch_available_tags("ffmpeg")
    return {"tags": tags}

@app.get("/builds/tags/srt")
async def get_srt_tags():
    """List available LibSRT git tags from the remote repository."""
    tags = await build_manager.fetch_available_tags("srt")
    return {"tags": tags}

@app.get("/builds/tags/nvenc")
async def get_nvenc_tags():
    """List available nv-codec-headers git tags from the remote repository."""
    tags = await build_manager.fetch_available_tags("nvenc")
    return {"tags": tags}

@app.get("/builds/tags/pipewire")
async def get_pipewire_tags():
    """List available PipeWire git tags from the remote repository."""
    return await get_software_tags("pipewire")

@app.get("/builds/tags/{software_type}")
async def get_software_tags(software_type: str):
    """List available tags for the specified software type."""
    if software_type == "icecast2":
        tags = await build_manager.fetch_available_tags("https://gitlab.xiph.org/xiph/icecast-server.git")
    elif software_type == "mediamtx":
        tags = await build_manager.fetch_available_tags("https://github.com/bluenviron/mediamtx.git")
    elif software_type == "kiosk_cog":
        tags = await build_manager.fetch_available_tags("https://github.com/Igalia/cog.git")
    elif software_type == "pipewire":
        tags = await build_manager.fetch_available_tags("https://gitlab.freedesktop.org/pipewire/pipewire.git")
    elif software_type == "decklink_tools":
        tags = ["1.0.1", "1.0.0"]
    else:
        tags = await build_manager.fetch_available_tags(software_type)
    
    # Si por algún motivo no hay tags o falla, retornar un fallback básico
    if not tags:
        if software_type == "icecast2":
            tags = ["2.5.0", "2.4.4", "2.4.3", "2.4.2"]
        elif software_type == "mediamtx":
            tags = ["v1.9.0", "v1.8.0", "v1.7.0"]
        elif software_type == "kiosk_cog":
            tags = ["v0.18.0", "v0.16.0"]
        elif software_type == "pipewire":
            tags = ["1.6.9", "1.6.8", "1.4.2", "1.4.0", "1.2.7", "1.0.5"]
        elif software_type == "decklink_tools":
            tags = ["1.0.1", "1.0.0"]
    elif software_type == "pipewire":
        # Ensure only modern PipeWire versions (>= 1.0.0) with modular rtp-sap/rtp-sink are offered
        filtered_pw = []
        for t in tags:
            m = re.search(r"^v?(\d+)\.(\d+)(?:\.(\d+))?", str(t).strip())
            if m and int(m.group(1)) >= 1:
                filtered_pw.append(t)
        tags = filtered_pw or ["1.6.9", "1.6.8", "1.4.2", "1.4.0", "1.2.7", "1.0.5"]
            
    return {"tags": tags}

@app.get("/builds/disk-info")
def get_disk_info(request: Request = None, db: Session = Depends(get_db)):
    """Get free space on the partition where builds are stored."""
    if request is not None:
        ctx = AuthzContext.from_request(request)
        if not ctx.is_owner and not (ctx.has_domain("forge", "monitor") or ctx.has_any_process_level(db, "monitor")):
            return {"free_gb": 0, "free_mb": 0}
    return build_manager.get_partition_free_space()

@app.get("/builds/check")
def check_build_deps(software_type: Optional[str] = Query(None)):
    """Pre-flight check of required system build dependencies."""
    logger.info(f"GET /builds/check received for software_type={software_type}")
    try:
        from core.forge_executor import invalidate_host_deps_cache
        invalidate_host_deps_cache()
    except Exception:
        pass
    return build_manager.check_dependencies(software_type=software_type)


@app.get("/sdks")
def list_sdks(
    sdk_type: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """List installed SDKs with build dependency references."""
    return sdk_manager.list_installed_sdks(sdk_type=sdk_type, db=db)


@app.get("/sdks/{sdk_type}")
def get_sdks_by_type(sdk_type: str, db: Session = Depends(get_db)):
    """List installed versions of the specified SDK type (decklink or ndi)."""
    return sdk_manager.list_installed_sdks(sdk_type=sdk_type, db=db)


@app.post("/sdks/upload")
async def upload_sdk(
    file: UploadFile = File(...),
    sdk_type: str = Form(...),
    storage_id: Optional[int] = Form(None),
    db: Session = Depends(get_db)
):
    """Upload and process a DeckLink or NDI SDK archive."""
    temp_dir = os.path.join(sdk_manager.workspace_root, "data", "temp_uploads")
    os.makedirs(temp_dir, exist_ok=True)

    temp_file_path = os.path.join(temp_dir, f"upload_{uuid.uuid4().hex}_{file.filename}")
    try:
        with open(temp_file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        result = sdk_manager.process_sdk_upload(
            file_path=temp_file_path,
            original_filename=file.filename,
            sdk_type=sdk_type,
            storage_id=storage_id,
            db=db
        )
        if not result.get("success"):
            raise HTTPException(status_code=400, detail=result.get("error", "SDK upload failed"))
        return result
    except HTTPException:
        raise
    except Exception as e:
        if os.path.exists(temp_file_path):
            try:
                os.remove(temp_file_path)
            except OSError:
                pass
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/sdks/{sdk_id}")
def delete_sdk_endpoint(
    sdk_id: int,
    force: bool = Query(False),
    db: Session = Depends(get_db)
):
    """Delete installed SDK record and files or soft delete if force flag is set when referenced."""
    result = sdk_manager.delete_sdk(sdk_id=sdk_id, force=force, db=db)
    if not result.get("success"):
        if result.get("in_use") and not force:
            raise HTTPException(
                status_code=409,
                detail=result.get("error", "SDK is currently in use by build profiles")
            )
        if "not found" in result.get("error", "").lower():
            raise HTTPException(status_code=404, detail=result.get("error"))
        raise HTTPException(status_code=400, detail=result.get("error", "Failed to delete SDK"))
    return result


@app.post("/sdks/{sdk_id}/migrate")
def migrate_sdk_endpoint(
    sdk_id: int,
    request: SdkMigrateRequest,
    db: Session = Depends(get_db)
):
    """Migrate installed SDK files to target storage drive."""
    result = sdk_manager.migrate_sdk_storage(
        sdk_id=sdk_id,
        target_storage_id=request.target_storage_id,
        db=db
    )
    if not result.get("success"):
        if "not found" in result.get("error", "").lower():
            raise HTTPException(status_code=404, detail=result.get("error"))
        raise HTTPException(status_code=400, detail=result.get("error", "SDK migration failed"))
    return result


@app.get("/system/patches")
def get_patches():
    """List all NDI/compilation patches available in the system."""
    return patch_manager.list_patches()

@app.post("/system/patches/upload")
async def upload_patch(
    file: UploadFile = File(...),
    display_name: str = Form(...),
    ffmpeg_version_major: str = Form(...)
):
    """Upload a custom compilation patch with metadata."""
    content = await file.read()
    result = patch_manager.upload_patch(
        file_content=content,
        original_filename=file.filename,
        display_name=display_name,
        ffmpeg_version_major=ffmpeg_version_major
    )
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("error"))
    return result

@app.delete("/system/patches/{filename}")
def delete_patch(filename: str):
    """Delete a custom patch."""
    result = patch_manager.delete_patch(filename)
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("error"))
    return result


@app.get("/builds/{build_id}")
def get_build(build_id: int, db: Session = Depends(get_db)):
    """Get details of a specific build profile."""
    build = db.query(FfmpegBuild).get(build_id)
    if not build:
        raise HTTPException(status_code=404, detail="Build profile not found")
    return _serialize_build(build)

@app.post("/builds")
def create_build(data: BuildCreate, db: Session = Depends(get_db)):
    """Create a new build profile."""
    software_type = data.software_type or "ffmpeg"
    # Check for duplicate name within the same software engine
    existing = db.query(FfmpegBuild).filter(
        FfmpegBuild.name == data.name,
        FfmpegBuild.software_type == software_type
    ).first()
    if existing:
        raise HTTPException(status_code=409, detail="A build with this name already exists for this engine")

    if data.storage_id is not None:
        storage = db.query(Storage).get(data.storage_id)
        if not storage or storage.type != "build":
            raise HTTPException(status_code=400, detail="Invalid storage selected for build")

    opts = dict(data.build_options or {})
    if software_type == "ffmpeg":
        if data.srt_version:
            opts["srt_version"] = data.srt_version
        elif not opts.get("libsrt"):
            opts.pop("srt_version", None)

    build = FfmpegBuild(
        name=data.name,
        ffmpeg_version=data.ffmpeg_version,
        build_options=opts,
        sdk_paths=data.sdk_paths,
        auto_clean=data.auto_clean or False,
        install_path="",  # Will be set after we have the ID
        status="pending",
        storage_id=data.storage_id,
        software_type=software_type,
    )
    db.add(build)
    db.commit()
    db.refresh(build)

    # Set install_path now that we have the ID
    storage_path = build.storage.path if build.storage else None
    build.install_path = build_manager.get_install_path(build.id, builds_root=storage_path)
    build.is_default = False
    db.commit()
    db.refresh(build)

    return _serialize_build(build)

@app.put("/builds/{build_id}")
def update_build(build_id: int, data: BuildUpdate, db: Session = Depends(get_db)):
    """Update a build profile (only if not currently building)."""
    build = db.query(FfmpegBuild).get(build_id)
    if not build:
        raise HTTPException(status_code=404, detail="Build profile not found")
    if build.status == "building":
        raise HTTPException(status_code=409, detail="Cannot modify a build in progress")

    if data.storage_id is not None and data.storage_id != build.storage_id:
        if build.status == "building":
            raise HTTPException(status_code=409, detail="Cannot modify a build in progress")
        new_storage = db.query(Storage).get(data.storage_id)
        if not new_storage or new_storage.type != "build":
            raise HTTPException(status_code=400, detail="Invalid storage selected for build")
        old_storage_path = build.storage.path if build.storage else build_manager.builds_root
        new_storage_path = new_storage.path
        old_build_dir = os.path.join(old_storage_path, str(build_id))
        new_build_dir = os.path.join(new_storage_path, str(build_id))
        if os.path.exists(old_build_dir):
            try:
                os.makedirs(new_storage_path, exist_ok=True)
                shutil.move(old_build_dir, new_build_dir)
            except Exception as e:
                raise HTTPException(status_code=500, detail=f"Failed to move build directory: {str(e)}")

        def _rebase_build_path(p: Optional[str]) -> Optional[str]:
            if not p:
                return p
            abs_p = os.path.abspath(p)
            abs_old = os.path.abspath(old_build_dir)
            abs_new = os.path.abspath(new_build_dir)
            if abs_p == abs_old or abs_p.startswith(abs_old + os.sep):
                return abs_new + abs_p[len(abs_old):]
            return p

        build.storage_id = data.storage_id
        build.install_path = _rebase_build_path(build.install_path) or build_manager.get_install_path(build_id, builds_root=new_storage_path)
        if build.binary_path:
            build.binary_path = _rebase_build_path(build.binary_path)
        if isinstance(getattr(build, "previous_revision", None), dict):
            from sqlalchemy.orm.attributes import flag_modified
            rev_copy = dict(build.previous_revision)
            for k in ("install_path", "binary_path", "ffprobe_binary"):
                if rev_copy.get(k):
                    rev_copy[k] = _rebase_build_path(rev_copy[k])
            build.previous_revision = rev_copy
            flag_modified(build, "previous_revision")

    if data.name is not None:
        # Check uniqueness per software_type
        dup = db.query(FfmpegBuild).filter(
            FfmpegBuild.name == data.name,
            FfmpegBuild.software_type == build.software_type,
            FfmpegBuild.id != build_id
        ).first()
        if dup:
            raise HTTPException(status_code=409, detail="A build with this name already exists for this engine")
        build.name = data.name
    if data.ffmpeg_version is not None:
        build.ffmpeg_version = data.ffmpeg_version
    fields_set = getattr(data, "model_fields_set", getattr(data, "__fields_set__", set()))

    if data.build_options is not None:
        opts = dict(data.build_options)
        if "srt_version" in fields_set:
            if data.srt_version:
                opts["srt_version"] = data.srt_version
            else:
                opts.pop("srt_version", None)
        elif not opts.get("libsrt"):
            opts.pop("srt_version", None)
        build.build_options = opts
        try:
            from sqlalchemy.orm.attributes import flag_modified
            flag_modified(build, "build_options")
        except Exception:
            pass
    elif "srt_version" in fields_set:
        build.srt_version = data.srt_version
        try:
            from sqlalchemy.orm.attributes import flag_modified
            flag_modified(build, "build_options")
        except Exception:
            pass
    if data.sdk_paths is not None:
        build.sdk_paths = data.sdk_paths
    if data.auto_clean is not None:
        build.auto_clean = data.auto_clean
    if data.software_type is not None:
        build.software_type = data.software_type

    if getattr(build, "ha_enabled", False) and any(
        k in fields_set for k in ("name", "ffmpeg_version", "build_options", "srt_version", "sdk_paths")
    ):
        from core.ha_parity import compute_local_build_ha_state
        build.ha_revision = int(getattr(build, "ha_revision", 0) or 0) + 1
        st, st_err = compute_local_build_ha_state(build)
        build.ha_sync_state = st
        build.ha_sync_error = st_err

    db.commit()
    db.refresh(build)
    if getattr(build, "ha_enabled", False) and any(
        k in fields_set for k in ("name", "ffmpeg_version", "build_options", "srt_version", "sdk_paths")
    ):
        try:
            peer_manager.push_ha_builds_to_peers(db, build_id=build.id)
        except Exception as sync_err:
            logger.warning(f"Best-effort HA build push failed after update: {sync_err}")
    return _serialize_build(build)

@app.delete("/builds/{build_id}")
def delete_build(build_id: int, db: Session = Depends(get_db)):
    """Delete a build profile and its files from disk."""
    build = db.query(FfmpegBuild).get(build_id)
    if not build:
        raise HTTPException(status_code=404, detail="Build profile not found")
    if build.status == "building":
        raise HTTPException(status_code=409, detail="Cannot delete a build in progress")

    # Check if any processes reference this build
    referencing = db.query(MediaProcess).filter(
        MediaProcess.ffmpeg_build_id == build_id
    ).count()
    if referencing > 0:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot delete: {referencing} process(es) are using this build"
        )

    # Remove from filesystem
    storage_path = build.storage.path if build.storage else None
    build_manager.delete_build(build_id, builds_root=storage_path)
    # Remove from DB
    db.delete(build)
    db.commit()
    return {"status": "ok", "message": f"Build '{build.name}' deleted"}


# ── Build Actions ─────────────────────────────────────────────────

@app.post("/builds/{build_id}/compile")
async def compile_build(build_id: int, background_tasks: BackgroundTasks,
                        clean: bool = False,
                        max_jobs: Optional[int] = None,
                        low_priority: bool = True,
                        db: Session = Depends(get_db)):
    """Start compilation of a build profile in an isolated staging revision."""
    from core.forge_executor import execute_forge_build_pipeline

    build = db.query(FfmpegBuild).get(build_id)
    if not build:
        raise HTTPException(status_code=404, detail="Build profile not found")
    if build_manager.is_building:
        raise HTTPException(status_code=409, detail="Another build is already in progress")

    if hardware_health_manager.active_protection_enabled:
        snap = hardware_health_manager.get_health_snapshot()
        if snap.get("status") == "critical":
            raise HTTPException(
                status_code=503,
                detail=f"Thermal protection active: build halted due to critical hardware temperature ({snap.get('max_temp_c')}°C >= {hardware_health_manager.critical_threshold_c}°C)"
            )

    async def _run_compile():
        try:
            await execute_forge_build_pipeline(
                build_id,
                SessionLocal,
                build_manager,
                clean=clean,
                max_jobs=max_jobs,
                low_priority=low_priority,
                ws_connections=build_ws_connections,
                notify_callback=notify_build_result,
            )
        finally:
            if build_manager.current_task == asyncio.current_task():
                build_manager.current_task = None

    task = asyncio.create_task(_run_compile())
    build_manager.current_task = task
    return {"status": "ok", "message": "Compilation started"}

@app.post("/builds/{build_id}/stop")
async def stop_build(build_id: int, db: Session = Depends(get_db)):
    """Stop a running compilation, preserving existing working binaries if present."""
    build = db.query(FfmpegBuild).get(build_id)
    if not build:
        raise HTTPException(status_code=404, detail="Build profile not found")

    has_active_bin = bool(build.binary_path and os.path.isfile(build.binary_path))

    # Case A: Build is active in build manager memory
    if build_manager.active_build_id == build_id:
        success = await build_manager.stop_build()
        if success:
            db.refresh(build)
            has_active_bin = bool(build.binary_path and os.path.isfile(build.binary_path))
            build.status = "ready" if has_active_bin else "failed"
            build.last_compile_error = "Build aborted by user"
            build.build_log_summary = "Build aborted by user"
            db.commit()
            return {"status": "ok"}
        else:
            return {"status": "error", "detail": "Failed to kill compile process"}

    # Case B: Build is not active in memory, but database status is 'building' (stale state)
    if build.status == "building":
        build.status = "ready" if has_active_bin else "failed"
        build.last_compile_error = "Build aborted by user (stale status reset)"
        build.build_log_summary = "Build aborted by user (stale status reset)"
        db.commit()
        return {"status": "ok", "message": "Stale build state reset"}

    # Case C: Build is neither active nor in building status in database
    raise HTTPException(status_code=409, detail="This build is not currently compiling")


@app.post("/builds/{build_id}/rollback")
def rollback_build(build_id: int, db: Session = Depends(get_db)):
    """Restore the immediately preceding compiled revision and clean sources."""
    from core.forge_revisions import build_recipe_snapshot, is_revision_path_valid
    from sqlalchemy.orm.attributes import flag_modified

    build = db.query(FfmpegBuild).get(build_id)
    if not build:
        raise HTTPException(status_code=404, detail="Build profile not found")
    if build.status == "building":
        raise HTTPException(status_code=409, detail="Cannot rollback while build is compiling")

    prev = getattr(build, "previous_revision", None)
    if not is_revision_path_valid(prev):
        raise HTTPException(status_code=409, detail="No valid previous revision available for rollback")

    storage_path = build.storage.path if build.storage else None
    restored_install = prev["install_path"]
    restored_binary = prev["binary_path"]
    restored_tag = prev.get("version_tag") or build.version_tag
    restored_opts = prev.get("raw_build_options") if isinstance(prev.get("raw_build_options"), dict) else {}
    restored_sdks = prev.get("raw_sdk_paths") if isinstance(prev.get("raw_sdk_paths"), dict) else None
    restored_snap = prev.get("snapshot") or build_recipe_snapshot(
        restored_tag, restored_opts, restored_sdks, build.software_type or "ffmpeg"
    )
    restored_built_at = None
    if prev.get("built_at"):
        try:
            restored_built_at = datetime.datetime.fromisoformat(str(prev["built_at"]))
        except Exception:
            restored_built_at = datetime.datetime.utcnow()

    build.install_path = restored_install
    build.binary_path = restored_binary
    build.version_tag = restored_tag
    build.version_output = prev.get("version_output")
    build.built_at = restored_built_at or datetime.datetime.utcnow()
    build.build_options = restored_opts
    build.sdk_paths = restored_sdks
    build.compiled_snapshot = restored_snap
    build.previous_revision = None
    build.last_compile_error = None
    build.build_log_summary = None
    build.status = "ready"

    for json_col in ("build_options", "sdk_paths", "compiled_snapshot", "previous_revision"):
        try:
            flag_modified(build, json_col)
        except Exception:
            pass

    build_manager.clean_sources(build_id, builds_root=storage_path)
    build.sources_cleaned = True
    build_manager.cleanup_old_revisions(build_id, keep_paths=[restored_install], builds_root=storage_path)
    build.disk_usage_mb = build_manager.get_disk_usage(build_id, storage_path)

    db.commit()
    db.refresh(build)
    return {"status": "ok", "build": _serialize_build(build)}

@app.post("/builds/{build_id}/set-default")
def set_default_build(build_id: int, db: Session = Depends(get_db)):
    """Mark a build as the default for new processes."""
    build = db.query(FfmpegBuild).get(build_id)
    if not build:
        raise HTTPException(status_code=404, detail="Build profile not found")
    if build.status != "ready":
        raise HTTPException(status_code=409, detail="Only 'ready' builds can be set as default")

    stype = build.software_type or ("decklink_tools" if "decklink" in (build.name or "").lower() else "ffmpeg")
    build.software_type = stype

    # Unset any previous default for the SAME software_type
    db.query(FfmpegBuild).filter(
        FfmpegBuild.software_type == stype,
        FfmpegBuild.is_default == True,
        FfmpegBuild.id != build_id
    ).update(
        {"is_default": False},
        synchronize_session=False
    )
    build.is_default = True
    db.commit()
    db.refresh(build)
    return {"status": "ok", "message": f"'{build.name}' is now the default build"}

@app.post("/builds/{build_id}/clean-sources")
def clean_build_sources(build_id: int, db: Session = Depends(get_db)):
    """Remove source code, keeping only compiled binaries and libraries."""
    build = db.query(FfmpegBuild).get(build_id)
    if not build:
        raise HTTPException(status_code=404, detail="Build profile not found")
    if build.status == "building":
        raise HTTPException(status_code=409, detail="Cannot clean during compilation")

    storage_path = build.storage.path if build.storage else None
    result = build_manager.clean_sources(build_id, builds_root=storage_path)
    if result.get("cleaned"):
        build.sources_cleaned = True
        build.disk_usage_mb = result.get("disk_usage_mb")
        db.commit()
    return result

@app.get("/builds/{build_id}/validate")
async def validate_build(build_id: int, db: Session = Depends(get_db)):
    """Run validation command on the build's binary."""
    build = db.query(FfmpegBuild).get(build_id)
    if not build:
        raise HTTPException(status_code=404, detail="Build profile not found")

    stype = getattr(build, 'software_type', 'ffmpeg') or 'ffmpeg'
    binary_path = build.binary_path
    if not binary_path or not os.path.isfile(binary_path):
        # Fallback candidates based on install_path
        storage_path = build.storage.path if build.storage else None
        install_path = build.install_path or build_manager.get_install_path(build.id, builds_root=storage_path)
        if stype == "decklink_tools":
            candidate = os.path.join(install_path, "decklink-ctl")
        elif stype == "icecast2":
            candidate = os.path.join(install_path, "bin", "icecast")
            if not os.path.isfile(candidate):
                candidate = os.path.join(install_path, "bin", "icecast2")
        elif stype == "mediamtx":
            candidate = os.path.join(install_path, "mediamtx")
        else:
            candidate = os.path.join(install_path, "bin", "ffmpeg")
        if os.path.isfile(candidate):
            binary_path = candidate
            build.binary_path = candidate
            db.commit()

    result = await build_manager.validate_build(
        binary_path=binary_path,
        software_type=stype,
        build_options=getattr(build, "build_options", None),
    )
    if result.get("valid"):
        build.version_output = result["output"]
        db.commit()
    return result




# ══════════════════════════════════════════════════════════════════
# PROCESSES
# ══════════════════════════════════════════════════════════════════

@app.get("/processes")
def list_processes(request: Request = None, db: Session = Depends(get_db)):
    from database.models import ServiceDependency
    ctx = AuthzContext.from_request(request) if request is not None else AuthzContext.owner()
    svc_levels = ctx.resolve_all_service_levels(db)
    processes = db.query(MediaProcess).all()
    from core.dependency_manager import dependency_manager

    hls_storages = get_routed_hls_storages(db)
    
    peer_nodes = db.query(PeerRemoteNode).all()
    peer_nodes_map = {p.id: p for p in peer_nodes}

    all_deps = db.query(ServiceDependency).all()
    deps_by_consumer = {}
    for d in all_deps:
        key = (d.consumer_type, d.consumer_id)
        if key not in deps_by_consumer:
            deps_by_consumer[key] = []
        deps_by_consumer[key].append({
            "provider_service_id": d.provider_service_id,
            "provider_name": d.provider_service.name if d.provider_service else f"Service #{d.provider_service_id}",
            "is_auto_managed": d.is_auto_managed
        })

    from database.models import ScheduledTask
    services_lookup = {p.id: ((getattr(p, 'alias', None) or '').strip() or p.name) for p in processes}
    tasks_lookup = {t.id: ((getattr(t, 'alias', None) or '').strip() or t.name) for t in db.query(ScheduledTask).all()}
    processes_data = []
    for p in processes:
        svc_lvl = svc_levels.get(p.id, "monitor" if ctx.is_owner else "none")
        if not ctx.is_owner and not has_min_level(svc_lvl, "monitor"):
            continue
        p_deps = list(deps_by_consumer.get(('service', p.id), []))
        fed_dep = get_federated_peer_dependency(p.config or {"output_config": p.output_config, "input_config": p.input_config}, peer_nodes_map)
        if fed_dep:
            p_deps.append(fed_dep)
        raw_leases = dependency_manager.get_active_leases(p.id) + peer_manager.get_active_remote_leases(p.id, db)
        p_leases = [resolve_lease_display_name(l, services_lookup, tasks_lookup) for l in raw_leases]
        ptp_role = None
        ptp_ts = None
        if getattr(p, "service_type", None) == "pipewire_hub" and hasattr(process_manager, "aoip_discovery_supervisors"):
            aoip_sup = process_manager.aoip_discovery_supervisors.get(p.id)
            if aoip_sup and hasattr(aoip_sup, "_ptp_status"):
                ptp_role = aoip_sup._ptp_status.get("local_ptp4l_role")
                ptp_ts = aoip_sup._ptp_status.get("time_stamping")

        processes_data.append({
            "id": p.id,
            "name": p.name,
            "alias": p.alias,
            "type": p.type,
            "service_type": getattr(p, "service_type", "ffmpeg_stream") or "ffmpeg_stream",
            "config": p.config or {},
            "status": p.status,
            "pid": p.pid,
            "cpu": p.cpu_usage,
            "ram": p.ram_usage,
            "bitrate": p.bitrate,
            "fps": p.fps,
            "speed": p.speed,
            "ffmpeg_build_id": p.ffmpeg_build_id,
            "input_config": p.input_config,
            "output_config": p.output_config,
            "codec_config": p.codec_config,
            "filter_config": p.filter_config,
            "auto_start": p.auto_start,
            "startup_order": getattr(p, 'startup_order', 1) or 1,
            "startup_delay": getattr(p, 'startup_delay', 0) or 0,
            "watchdog_enabled": p.watchdog_enabled,
            "watchdog_retries": p.watchdog_retries,
            "watchdog_circuit_breaker": getattr(p, 'watchdog_circuit_breaker', True),
            "watchdog_min_speed": p.watchdog_min_speed,
            "watchdog_min_speed_duration": p.watchdog_min_speed_duration,
            "watchdog_max_memory_mb": p.watchdog_max_memory_mb,
            "watchdog_max_memory_duration": p.watchdog_max_memory_duration,
            "allow_auto_start_deps": getattr(p, 'allow_auto_start_deps', True),
            "allow_auto_stop_deps": getattr(p, 'allow_auto_stop_deps', True),
            "active_leases": p_leases,
            "active_leases_raw": raw_leases,
            "is_pinned": dependency_manager.is_pinned(p.id),
            "dependencies": p_deps,
            "pending_changes": p.pending_changes,
            "pending_change_mode": p.pending_change_mode,
            "notification_mute": parse_service_notification_mute(p.config),
            "last_start": p.last_start.isoformat() + "Z" if p.last_start else None,
            "last_stop": p.last_stop.isoformat() + "Z" if p.last_stop else None,
            "restart_count": p.restart_count,
            "network_timeout": p.network_timeout,
            "debug_mode": p.debug_mode,
            "log_storage_id": p.log_storage_id,
            "log_file_path": process_manager.get_process_log_path(p.id),
            "last_error": getattr(p, "last_error", None),
            "public_hls_path": resolve_service_public_hls_path(p, hls_storages),
            "is_shared_with_peers": bool(getattr(p, 'is_shared_with_peers', False)),
            "allow_peer_lease": bool(getattr(p, 'allow_peer_lease', False)),
            "ha_enabled": bool(getattr(p, 'ha_enabled', False)),
            "ha_uuid": getattr(p, 'ha_uuid', None),
            "ha_trigger_key": getattr(p, 'ha_trigger_key', None),
            "ha_policy": getattr(p, 'ha_policy', 'master_only') or 'master_only',
            "ha_critical_for_health": bool(getattr(p, 'ha_critical_for_health', False)),
            "ha_desired_running": bool(getattr(p, 'ha_desired_running', True)),
            "ha_trigger_state": ha_manager.get_trigger_state(getattr(p, 'ha_trigger_key', None)) if getattr(p, 'ha_enabled', False) else None,
            **_build_service_ha2b_fields(db, p),
            "ptp_role": ptp_role,
            "ptp_time_stamping": ptp_ts,
            "config_revision": compute_service_revision(p),
            **_get_runtime_watchdog_payload(p.id),
        })
        if not ctx.is_owner:
            processes_data[-1] = redact_service_dict(processes_data[-1], svc_lvl)
        else:
            processes_data[-1]["effective_level"] = "admin"

    return processes_data

def _validate_signal_watchdog_config(
    db: Session,
    service_id: Optional[int],
    sw: Optional[dict],
    full_cfg: Optional[dict] = None,
    ffmpeg_bin: Optional[str] = None,
):
    if not isinstance(sw, dict):
        return
    reaction = sw.get("reaction_mode")
    if reaction == "switch_to_fallback" and isinstance(full_cfg, dict):
        try:
            from core.zmq_fallback import is_signal_watchdog_active, validate_zmq_fallback_config
        except ImportError:
            from backend.core.zmq_fallback import is_signal_watchdog_active, validate_zmq_fallback_config
        if is_signal_watchdog_active(sw):
            zmq_errors = validate_zmq_fallback_config(db, full_cfg, ffmpeg_bin=ffmpeg_bin)
            if zmq_errors:
                raise HTTPException(status_code=400, detail=zmq_errors[0])
        return
    if reaction != "activate_backup":
        return
    backup_id = sw.get("backup_service_id")
    if backup_id is None or backup_id == "":
        return
    try:
        b_id = int(backup_id)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Invalid signal watchdog backup_service_id")

    if service_id is not None and b_id == int(service_id):
        raise HTTPException(status_code=400, detail="Service cannot reference itself as its own signal watchdog backup")

    backup_svc = db.query(MediaProcess).get(b_id)
    if not backup_svc:
        raise HTTPException(status_code=400, detail="Selected signal watchdog backup service does not exist")
    if getattr(backup_svc, "service_type", "ffmpeg_stream") not in (None, "", "ffmpeg_stream"):
        raise HTTPException(status_code=400, detail="Signal watchdog backup service must be an FFmpeg stream service")

    if service_id is not None:
        b_sw = (backup_svc.config or {}).get("signal_watchdog") or {}
        if isinstance(b_sw, dict) and b_sw.get("reaction_mode") == "activate_backup":
            b_target = b_sw.get("backup_service_id")
            if b_target is not None:
                try:
                    if int(b_target) == int(service_id):
                        raise HTTPException(status_code=400, detail="Circular signal watchdog failover dependency detected")
                except (ValueError, TypeError):
                    pass


def _validate_and_normalize_ha_fields(
    db: Session,
    ha_enabled: bool,
    ha_trigger_key: Optional[str],
    ha_policy: Optional[str],
    ha_critical_for_health: bool,
    allow_peer_lease: bool,
    output_cfg: Optional[dict],
    existing_uuid: Optional[str] = None,
    service_type: Optional[str] = "ffmpeg_stream",
    ffmpeg_build_id: Optional[int] = None,
    config: Optional[dict] = None,
    input_cfg: Optional[dict] = None,
    fallback_cfg: Optional[dict] = None,
    filter_cfg: Optional[dict] = None,
) -> Tuple[bool, Optional[str], str, bool, bool, Optional[str]]:
    """Validate and normalize HA-1/HA-2A service configuration fields (returns tuple)."""
    if not ha_enabled:
        return (
            False,
            None,
            str(ha_policy or "master_only").strip().lower() or "master_only",
            False,
            bool(allow_peer_lease),
            existing_uuid,
        )

    clean_key = (ha_trigger_key or "").strip()
    if not clean_key:
        raise HTTPException(status_code=400, detail="ha_trigger_key is required when ha_enabled is True.")
    trig = db.query(HATrigger).filter(HATrigger.key == clean_key).first()
    if not trig:
        raise HTTPException(status_code=400, detail=f"HA Trigger '{clean_key}' does not exist.")

    clean_policy = str(ha_policy or "master_only").strip().lower()
    if clean_policy not in ("master_only", "always_on"):
        raise HTTPException(status_code=400, detail="ha_policy must be 'master_only' or 'always_on'.")

    if has_file_recording_output(output_cfg) and clean_policy != "master_only":
        raise HTTPException(
            status_code=400,
            detail="Services recording to file outputs must use HA policy 'master_only' to prevent concurrent write corruption.",
        )

    from core.ha_parity import validate_service_ha_build, validate_service_ha_media
    validate_service_ha_build(db, service_type, ffmpeg_build_id, config)
    validate_service_ha_media(db, input_cfg, fallback_cfg, filter_cfg, output_cfg, config=config)

    eff_uuid = existing_uuid or str(uuid.uuid4())
    return True, clean_key, clean_policy, bool(ha_critical_for_health), False, eff_uuid


@app.post("/processes")
def create_process(proc_in: ProcessCreate, request: Request, db: Session = Depends(get_db)):
    svc_type = proc_in.service_type or "ffmpeg_stream"
    ctx = AuthzContext.from_request(request)
    if not ctx.can_create_service(svc_type):
        raise HTTPException(status_code=403, detail=f"Insufficient permissions to create '{svc_type}' services")
    
    # If no build specified and ffmpeg_stream, use default ffmpeg build
    build_id = proc_in.ffmpeg_build_id
    if build_id is None and svc_type == "ffmpeg_stream":
        default_build = db.query(FfmpegBuild).filter(
            FfmpegBuild.is_default == True,
            (FfmpegBuild.software_type == 'ffmpeg') | (FfmpegBuild.software_type == None)
        ).first()
        if default_build:
            build_id = default_build.id
    elif build_id is None and svc_type == "mediamtx_hub":
        mtx_build = db.query(FfmpegBuild).filter(
            FfmpegBuild.software_type == 'mediamtx',
            FfmpegBuild.status == 'ready'
        ).first()
        if mtx_build:
            build_id = mtx_build.id
    elif build_id is None and svc_type == "icecast_server":
        ice_build = db.query(FfmpegBuild).filter(
            FfmpegBuild.software_type == 'icecast2',
            FfmpegBuild.status == 'ready'
        ).first()
        if ice_build:
            build_id = ice_build.id
    elif build_id is None and svc_type == "kiosk_browser":
        k_cfg = (proc_in.config or {}).get("kiosk_config", {})
        eng_id = k_cfg.get("engine_id", "chromium")
        browser_build = db.query(FfmpegBuild).filter(
            FfmpegBuild.software_type == eng_id,
            FfmpegBuild.status == 'ready'
        ).first()
        if browser_build:
            build_id = browser_build.id

    input_cfg = dict(proc_in.input_config) if proc_in.input_config is not None else None
    filter_cfg = dict(proc_in.filter_config) if proc_in.filter_config is not None else None
    output_cfg = dict(proc_in.output_config) if proc_in.output_config is not None else None
    codec_cfg = dict(proc_in.codec_config) if proc_in.codec_config is not None else None

    proc_cfg = dict(proc_in.config) if proc_in.config is not None else {}
    if svc_type == "icecast_server" and isinstance(proc_cfg.get("icecast_config"), dict):
        from core.icecast_helpers import sync_legacy_icecast_port_fields
        ice_copy = dict(proc_cfg["icecast_config"])
        sync_legacy_icecast_port_fields(ice_copy)
        proc_cfg["icecast_config"] = ice_copy

    from utils.port_validator import validate_service_port_conflicts
    validate_service_port_conflicts(
        db=db,
        service_id=None,
        service_name=proc_in.name,
        service_type=svc_type,
        config=proc_cfg,
        input_config=input_cfg,
        output_config=output_cfg
    )
    if proc_in.signal_watchdog is not None:
        proc_cfg["signal_watchdog"] = proc_in.signal_watchdog
    if proc_in.fallback_input is not None:
        proc_cfg["fallback_input"] = proc_in.fallback_input
    fb_cfg = proc_cfg.get("fallback_input")

    if svc_type == "ffmpeg_stream":
        if input_cfg is not None:
            sanitize_process_config_data(input_cfg, filter_cfg or {})
        if output_cfg is not None:
            sanitize_output_config_data(output_cfg)
        from core.media_manager import validate_and_sync_media_io_config
        validate_and_sync_media_io_config(
            db,
            ctx,
            input_cfg,
            output_cfg,
            filter_cfg,
            fallback_cfg=fb_cfg if isinstance(fb_cfg, dict) else None,
        )

    eff_cfg = {
        "input_config": input_cfg or {},
        "output_config": output_cfg or {},
        "codec_config": codec_cfg or {},
        "filter_config": filter_cfg or {},
        "signal_watchdog": proc_cfg.get("signal_watchdog") or {},
        "fallback_input": proc_cfg.get("fallback_input") or {},
    }
    _validate_signal_watchdog_config(db, None, proc_cfg.get("signal_watchdog"), full_cfg=eff_cfg)

    ha_en, ha_key, ha_pol, ha_crit, eff_peer_lease, eff_ha_uuid = _validate_and_normalize_ha_fields(
        db=db,
        ha_enabled=bool(proc_in.ha_enabled),
        ha_trigger_key=proc_in.ha_trigger_key,
        ha_policy=proc_in.ha_policy,
        ha_critical_for_health=bool(proc_in.ha_critical_for_health),
        allow_peer_lease=bool(proc_in.allow_peer_lease),
        output_cfg=output_cfg,
        service_type=svc_type,
        ffmpeg_build_id=build_id,
        config=proc_cfg,
        input_cfg=input_cfg,
        fallback_cfg=fb_cfg if isinstance(fb_cfg, dict) else None,
        filter_cfg=filter_cfg,
    )

    db_proc = MediaProcess(
        name=proc_in.name,
        service_type=svc_type,
        config=proc_cfg,
        input_config=input_cfg,
        output_config=output_cfg,
        codec_config=codec_cfg,
        filter_config=filter_cfg,
        ffmpeg_build_id=build_id,
        auto_start=proc_in.auto_start,
        startup_order=proc_in.startup_order if proc_in.startup_order is not None else 1,
        startup_delay=proc_in.startup_delay if proc_in.startup_delay is not None else 0,
        watchdog_enabled=proc_in.watchdog_enabled,
        watchdog_retries=proc_in.watchdog_retries,
        watchdog_circuit_breaker=proc_in.watchdog_circuit_breaker if proc_in.watchdog_circuit_breaker is not None else True,
        watchdog_min_speed=proc_in.watchdog_min_speed,
        watchdog_min_speed_duration=proc_in.watchdog_min_speed_duration if proc_in.watchdog_min_speed_duration is not None else 30,
        watchdog_max_memory_mb=proc_in.watchdog_max_memory_mb,
        watchdog_max_memory_duration=proc_in.watchdog_max_memory_duration if proc_in.watchdog_max_memory_duration is not None else 30,
        alias=proc_in.alias,
        network_timeout=proc_in.network_timeout if proc_in.network_timeout is not None else 15,
        debug_mode=proc_in.debug_mode if proc_in.debug_mode is not None else False,
        log_storage_id=proc_in.log_storage_id,
        is_shared_with_peers=bool(proc_in.is_shared_with_peers),
        allow_peer_lease=eff_peer_lease,
        ha_enabled=ha_en,
        ha_uuid=eff_ha_uuid,
        ha_trigger_key=ha_key,
        ha_policy=ha_pol,
        ha_critical_for_health=ha_crit,
        ha_desired_running=True,
    )
    db.add(db_proc)
    db.flush()
    _finalize_ha_service_create(db, db_proc)
    db.commit()

    from core.dependency_manager import dependency_manager
    dependency_manager.sync_auto_dependencies('service', db_proc.id, db_proc.input_config, db_proc.output_config, db)
    db.refresh(db_proc)
    _post_commit_ha_sync_and_unlock(db, db_proc)

    actor_info = audit_logger.extract_actor_info(request)
    audit_logger.log(
        action="SERVICE_CREATE",
        target_type="service",
        target_id=db_proc.id,
        target_name=db_proc.name,
        channel=actor_info["channel"],
        username=actor_info["username"],
        ip_address=actor_info["ip_address"],
        details=f"Service '{db_proc.name}' created (engine: {db_proc.service_type})",
    )
    return db_proc


@app.get("/api/services/mediamtx/next-available-ports")
@app.get("/services/mediamtx/next-available-ports")
def get_mediamtx_next_available_ports(exclude_service_id: Optional[int] = Query(None), db: Session = Depends(get_db)):
    from utils.port_validator import get_next_available_mediamtx_ports
    return get_next_available_mediamtx_ports(db, exclude_service_id=exclude_service_id)

@app.get("/api/services/icecast/next-available-ports")
@app.get("/services/icecast/next-available-ports")
def get_icecast_next_available_ports_endpoint(db: Session = Depends(get_db)):
    from utils.port_validator import get_next_available_icecast_ports
    return get_next_available_icecast_ports(db)


class IcecastXmlParseRequest(BaseModel):
    xml_content: str


@app.post("/api/icecast/parse-xml")
@app.post("/icecast/parse-xml")
def parse_icecast_xml_endpoint(payload: IcecastXmlParseRequest, request: Request):
    ctx = AuthzContext.from_request(request)
    if not (
        ctx.is_owner
        or ctx.can_create_service("icecast_server")
        or ctx.has_domain("processes", "manage")
    ):
        raise HTTPException(status_code=403, detail="Insufficient permissions to parse Icecast XML configurations")

    raw_xml = payload.xml_content or ""
    if len(raw_xml.encode("utf-8", errors="ignore")) > 512 * 1024:
        raise HTTPException(status_code=400, detail="XML payload exceeds 512 KB maximum size limit")

    from core.icecast_xml_importer import parse_icecast_xml
    try:
        return parse_icecast_xml(raw_xml)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

@app.get("/api/services/desktop/next-available-ports")
@app.get("/services/desktop/next-available-ports")
@app.get("/api/services/next-desktop-ports")
def get_desktop_next_available_ports(exclude_service_id: Optional[int] = Query(None), db: Session = Depends(get_db)):
    from utils.port_validator import get_next_available_desktop_display_and_vnc_port
    return get_next_available_desktop_display_and_vnc_port(db, exclude_service_id=exclude_service_id)

@app.post("/processes/preview-cmd")
def preview_command(proc_in: ProcessCreate, process_id: Optional[int] = Query(None), db: Session = Depends(get_db)):
    # Sanitize configs for preview
    input_cfg = dict(proc_in.input_config or {})
    filter_cfg = dict(proc_in.filter_config) if proc_in.filter_config is not None else {}
    sanitize_process_config_data(input_cfg, filter_cfg)

    preview_cfg = dict(proc_in.config) if proc_in.config is not None else {}
    if proc_in.signal_watchdog is not None:
        preview_cfg["signal_watchdog"] = proc_in.signal_watchdog
    if proc_in.fallback_input is not None:
        preview_cfg["fallback_input"] = proc_in.fallback_input

    db_proc = MediaProcess(
        id=process_id,
        name=proc_in.name,
        type=proc_in.type,
        config=preview_cfg,
        input_config=input_cfg,
        output_config=proc_in.output_config,
        codec_config=proc_in.codec_config,
        filter_config=filter_cfg if proc_in.filter_config is not None else None,
        ffmpeg_build_id=proc_in.ffmpeg_build_id,
        network_timeout=proc_in.network_timeout if proc_in.network_timeout is not None else 15,
        debug_mode=proc_in.debug_mode if proc_in.debug_mode is not None else False,
        log_storage_id=proc_in.log_storage_id,
    )
    ffmpeg_bin = process_manager.ffmpeg_path
    if db_proc.ffmpeg_build_id:
        build = db.query(FfmpegBuild).get(db_proc.ffmpeg_build_id)
        if build and build.ffmpeg_binary and os.path.exists(build.ffmpeg_binary):
            ffmpeg_bin = build.ffmpeg_binary
            
    cmd = process_manager._build_ffmpeg_cmd(db_proc, ffmpeg_bin)
    return {"command": shlex.join(cmd)}

@app.put("/processes/{process_id}")
def update_process(process_id: int, proc_in: ProcessUpdate, request: Request, db: Session = Depends(get_db)):
    db_proc = db.query(MediaProcess).get(process_id)
    if not db_proc:
        raise HTTPException(status_code=404, detail="Process not found")

    ctx = AuthzContext.from_request(request)
    is_service_admin = ctx.is_owner or has_min_level(ctx.service_level(db, db_proc), "admin")
    if proc_in.expected_revision and proc_in.expected_revision != compute_service_revision(db_proc):
        raise HTTPException(
            status_code=409,
            detail="Conflict: this service was modified by another user or session. Close and reopen the form to load the latest version before saving.",
        )
    if not is_service_admin:
        if proc_in.service_type is not None and proc_in.service_type != db_proc.service_type:
            raise HTTPException(status_code=403, detail="Changing service_type requires 'admin' permission")
        if (db_proc.service_type or "ffmpeg_stream") == "ffmpeg_stream":
            old_has_video = is_video_stream_enabled(db_proc.input_config, db_proc.codec_config)
            old_has_audio = is_audio_stream_enabled(db_proc.input_config, db_proc.codec_config)
            eff_input_cfg = proc_in.input_config if proc_in.input_config is not None else db_proc.input_config
            eff_codec_cfg = proc_in.codec_config if proc_in.codec_config is not None else db_proc.codec_config
            if (
                is_video_stream_enabled(eff_input_cfg, eff_codec_cfg) != old_has_video
                or is_audio_stream_enabled(eff_input_cfg, eff_codec_cfg) != old_has_audio
            ):
                raise HTTPException(
                    status_code=403,
                    detail="Changing audio/video stream mode requires 'admin' permission",
                )

    import copy
    old_state = {
        "name": db_proc.name,
        "service_type": db_proc.service_type,
        "auto_start": db_proc.auto_start,
        "startup_order": db_proc.startup_order,
        "startup_delay": db_proc.startup_delay,
        "alias": db_proc.alias,
        "config": copy.deepcopy(db_proc.config) if db_proc.config else {},
        "input_config": copy.deepcopy(db_proc.input_config) if db_proc.input_config else {},
        "output_config": copy.deepcopy(db_proc.output_config) if db_proc.output_config else {},
        "codec_config": copy.deepcopy(db_proc.codec_config) if db_proc.codec_config else {},
        "filter_config": copy.deepcopy(db_proc.filter_config) if db_proc.filter_config else {},
    }

    if proc_in.name is not None: db_proc.name = proc_in.name
    if proc_in.service_type is not None: db_proc.service_type = proc_in.service_type

    
    import copy
    from sqlalchemy.orm.attributes import flag_modified
    if proc_in.config is not None:
        prev_cfg = old_state.get("config") or {}
        next_cfg = dict(proc_in.config)
        if "notification_mute_mode" not in next_cfg and "notification_mute_mode" in prev_cfg:
            next_cfg["notification_mute_mode"] = prev_cfg["notification_mute_mode"]
        if "notification_mute_until" not in next_cfg and "notification_mute_until" in prev_cfg:
            next_cfg["notification_mute_until"] = prev_cfg["notification_mute_until"]
        db_proc.config = next_cfg
        try:
            flag_modified(db_proc, "config")
        except Exception:
            pass
    if proc_in.signal_watchdog is not None:
        cfg_copy = dict(db_proc.config or {})
        cfg_copy["signal_watchdog"] = proc_in.signal_watchdog
        db_proc.config = cfg_copy
        try:
            flag_modified(db_proc, "config")
        except Exception:
            pass
    fb_field_set = "fallback_input" in getattr(proc_in, "model_fields_set", set())
    if proc_in.fallback_input is not None or fb_field_set:
        cfg_copy = dict(db_proc.config or {})
        if proc_in.fallback_input is not None:
            cfg_copy["fallback_input"] = proc_in.fallback_input
        else:
            cfg_copy.pop("fallback_input", None)
        db_proc.config = cfg_copy
        try:
            flag_modified(db_proc, "config")
        except Exception:
            pass

    sw_to_validate = (db_proc.config or {}).get("signal_watchdog")
    eff_validate_cfg = {
        "input_config": proc_in.input_config if proc_in.input_config is not None else (db_proc.input_config or {}),
        "output_config": proc_in.output_config if proc_in.output_config is not None else (db_proc.output_config or {}),
        "codec_config": proc_in.codec_config if proc_in.codec_config is not None else (db_proc.codec_config or {}),
        "filter_config": proc_in.filter_config if proc_in.filter_config is not None else (db_proc.filter_config or {}),
        "signal_watchdog": sw_to_validate or {},
        "fallback_input": (db_proc.config or {}).get("fallback_input") or {},
    }
    if proc_in.signal_watchdog is not None or proc_in.fallback_input is not None or fb_field_set or proc_in.config is not None:
        _validate_signal_watchdog_config(db, process_id, sw_to_validate, full_cfg=eff_validate_cfg)

    # Handle config sanitization on update for ffmpeg streams
    if db_proc.service_type == "ffmpeg_stream":
        input_cfg = copy.deepcopy(proc_in.input_config) if proc_in.input_config is not None else copy.deepcopy(db_proc.input_config)
        filter_cfg = copy.deepcopy(proc_in.filter_config) if proc_in.filter_config is not None else copy.deepcopy(db_proc.filter_config)
        
        if input_cfg:
            sanitize_process_config_data(input_cfg, filter_cfg or {})
            db_proc.input_config = input_cfg
            try:
                flag_modified(db_proc, "input_config")
            except Exception:
                pass
            
        if filter_cfg is not None:
            db_proc.filter_config = filter_cfg
            try:
                flag_modified(db_proc, "filter_config")
            except Exception:
                pass

        output_cfg = copy.deepcopy(proc_in.output_config) if proc_in.output_config is not None else copy.deepcopy(db_proc.output_config)
        if output_cfg:
            sanitize_output_config_data(output_cfg)
        from core.media_manager import validate_and_sync_media_io_config
        fb_cfg = (db_proc.config or {}).get("fallback_input")
        validate_and_sync_media_io_config(
            db,
            ctx,
            input_cfg,
            output_cfg,
            filter_cfg,
            fallback_cfg=fb_cfg if isinstance(fb_cfg, dict) else None,
        )
        if input_cfg is not None:
            db_proc.input_config = input_cfg
            try:
                flag_modified(db_proc, "input_config")
            except Exception:
                pass
        if filter_cfg is not None:
            db_proc.filter_config = filter_cfg
            try:
                flag_modified(db_proc, "filter_config")
            except Exception:
                pass
        check_media_process_port_conflicts(input_cfg, output_cfg)

        if proc_in.output_config is not None or (isinstance(output_cfg, dict) and output_cfg.get("type") == "file"):
            db_proc.output_config = output_cfg
            try:
                flag_modified(db_proc, "output_config")
            except Exception:
                pass

        if proc_in.codec_config is not None:
            db_proc.codec_config = proc_in.codec_config
            try:
                flag_modified(db_proc, "codec_config")
            except Exception:
                pass

    if proc_in.ffmpeg_build_id is not None: db_proc.ffmpeg_build_id = proc_in.ffmpeg_build_id
    if proc_in.auto_start is not None: db_proc.auto_start = proc_in.auto_start
    if proc_in.startup_order is not None: db_proc.startup_order = proc_in.startup_order
    if proc_in.startup_delay is not None: db_proc.startup_delay = proc_in.startup_delay
    if proc_in.watchdog_enabled is not None: db_proc.watchdog_enabled = proc_in.watchdog_enabled
    if proc_in.watchdog_retries is not None: db_proc.watchdog_retries = proc_in.watchdog_retries
    if proc_in.watchdog_circuit_breaker is not None: db_proc.watchdog_circuit_breaker = proc_in.watchdog_circuit_breaker
    if proc_in.watchdog_min_speed is not None: db_proc.watchdog_min_speed = proc_in.watchdog_min_speed
    if proc_in.watchdog_min_speed_duration is not None: db_proc.watchdog_min_speed_duration = proc_in.watchdog_min_speed_duration
    if proc_in.watchdog_max_memory_mb is not None: db_proc.watchdog_max_memory_mb = proc_in.watchdog_max_memory_mb
    if proc_in.watchdog_max_memory_duration is not None: db_proc.watchdog_max_memory_duration = proc_in.watchdog_max_memory_duration
    if proc_in.alias is not None: db_proc.alias = proc_in.alias
    if proc_in.network_timeout is not None: db_proc.network_timeout = proc_in.network_timeout
    if proc_in.debug_mode is not None: db_proc.debug_mode = proc_in.debug_mode
    if proc_in.log_storage_id is not None: db_proc.log_storage_id = proc_in.log_storage_id
    if proc_in.is_shared_with_peers is not None: db_proc.is_shared_with_peers = bool(proc_in.is_shared_with_peers)
    if proc_in.allow_peer_lease is not None: db_proc.allow_peer_lease = bool(proc_in.allow_peer_lease)

    next_ha_en = bool(proc_in.ha_enabled) if proc_in.ha_enabled is not None else bool(getattr(db_proc, "ha_enabled", False))
    next_ha_key = (
        proc_in.ha_trigger_key
        if "ha_trigger_key" in getattr(proc_in, "model_fields_set", set()) or proc_in.ha_trigger_key is not None
        else getattr(db_proc, "ha_trigger_key", None)
    )
    next_ha_pol = proc_in.ha_policy if proc_in.ha_policy is not None else (getattr(db_proc, "ha_policy", "master_only") or "master_only")
    next_ha_crit = bool(proc_in.ha_critical_for_health) if proc_in.ha_critical_for_health is not None else bool(getattr(db_proc, "ha_critical_for_health", False))
    was_ha_enabled = bool(getattr(db_proc, "ha_enabled", False))
    old_ha_uuid = getattr(db_proc, "ha_uuid", None)
    lock_token_held = _enforce_ha_edit_lock_before_update(
        db,
        db_proc,
        request,
        getattr(proc_in, "ha_lock_token", None),
        next_ha_en,
    )
    eff_out_for_ha = (db_proc.config or {}).get("output_config") or db_proc.output_config
    eff_in_for_ha = (db_proc.config or {}).get("input_config") or db_proc.input_config
    eff_fb_for_ha = (db_proc.config or {}).get("fallback_input")
    eff_flt_for_ha = (db_proc.config or {}).get("filter_config") or db_proc.filter_config

    ha_en, ha_key, ha_pol, ha_crit, eff_peer_lease, eff_ha_uuid = _validate_and_normalize_ha_fields(
        db=db,
        ha_enabled=next_ha_en,
        ha_trigger_key=next_ha_key,
        ha_policy=next_ha_pol,
        ha_critical_for_health=next_ha_crit,
        allow_peer_lease=bool(getattr(db_proc, "allow_peer_lease", False)),
        output_cfg=eff_out_for_ha,
        existing_uuid=getattr(db_proc, "ha_uuid", None),
        service_type=db_proc.service_type,
        ffmpeg_build_id=db_proc.ffmpeg_build_id,
        config=db_proc.config,
        input_cfg=eff_in_for_ha,
        fallback_cfg=eff_fb_for_ha,
        filter_cfg=eff_flt_for_ha,
    )
    db_proc.ha_enabled = ha_en
    db_proc.ha_trigger_key = ha_key
    db_proc.ha_policy = ha_pol
    db_proc.ha_critical_for_health = ha_crit
    db_proc.allow_peer_lease = eff_peer_lease
    db_proc.ha_uuid = eff_ha_uuid
    _finalize_ha_service_update(db, db_proc, was_ha_enabled, old_ha_uuid, lock_token_held)

    if db_proc.service_type == "icecast_server" and isinstance((db_proc.config or {}).get("icecast_config"), dict):
        from core.icecast_helpers import sync_legacy_icecast_port_fields
        cfg_copy = dict(db_proc.config)
        ice_copy = dict(cfg_copy["icecast_config"])
        sync_legacy_icecast_port_fields(ice_copy)
        cfg_copy["icecast_config"] = ice_copy
        db_proc.config = cfg_copy
        try:
            flag_modified(db_proc, "config")
        except Exception:
            pass

    from utils.port_validator import validate_service_port_conflicts
    validate_service_port_conflicts(
        db=db,
        service_id=db_proc.id,
        service_name=db_proc.name,
        service_type=db_proc.service_type,
        config=db_proc.config,
        input_config=db_proc.input_config,
        output_config=db_proc.output_config
    )

    db.commit()

    from core.dependency_manager import dependency_manager
    dependency_manager.sync_auto_dependencies('service', db_proc.id, db_proc.input_config, db_proc.output_config, db)
    db.refresh(db_proc)
    _post_commit_ha_sync_and_unlock(db, db_proc, lock_token_held=lock_token_held)

    new_state = {
        "name": db_proc.name,
        "service_type": db_proc.service_type,
        "auto_start": db_proc.auto_start,
        "startup_order": db_proc.startup_order,
        "startup_delay": db_proc.startup_delay,
        "alias": db_proc.alias,
        "config": copy.deepcopy(db_proc.config) if db_proc.config else {},
        "input_config": copy.deepcopy(db_proc.input_config) if db_proc.input_config else {},
        "output_config": copy.deepcopy(db_proc.output_config) if db_proc.output_config else {},
        "codec_config": copy.deepcopy(db_proc.codec_config) if db_proc.codec_config else {},
        "filter_config": copy.deepcopy(db_proc.filter_config) if db_proc.filter_config else {},
    }
    summary, delta = calculate_dict_delta(old_state, new_state)
    audit_service_action("SERVICE_UPDATE", db_proc.id, request, db, changes=summary, diff=delta)
    return db_proc


@app.delete("/processes/{process_id}")
async def delete_process(
    process_id: int,
    request: Request,
    ha_cluster_delete: bool = Query(False),
    db: Session = Depends(get_db),
):
    db_proc = db.query(MediaProcess).get(process_id)
    if not db_proc:
        raise HTTPException(status_code=404, detail="Process not found")

    cluster_del_uuid, cluster_del_rev = _guard_and_prepare_ha_delete(db_proc, ha_cluster_delete)

    proc_name = db_proc.name
    proc_type = db_proc.service_type


    # Resolve logs storage directory for this process
    log_storage_path = None
    if db_proc.log_storage_id:
        storage = db.query(Storage).get(db_proc.log_storage_id)
        if storage:
            log_storage_path = storage.path
    
    if not log_storage_path:
        default_storage = db.query(Storage).filter(Storage.type == "logs", Storage.is_default == True).first()
        if not default_storage:
            default_storage = db.query(Storage).filter(Storage.type == "logs").first()
        if default_storage:
            log_storage_path = default_storage.path
    
    if not log_storage_path:
        log_storage_path = os.path.abspath("data/logs")

    try:
        await process_manager.stop_process(process_id)
    except Exception as e:
        logger.warning(f"Error stopping process {process_id} before delete: {e}")
    notification_manager.set_service_mute(process_id, "none", None)

    # Physically delete process_{process_id}.log and any rotated archives if they exist
    import glob
    for p_log in glob.glob(os.path.join(log_storage_path, f"process_{process_id}.log*")):
        try:
            os.remove(p_log)
        except Exception as e:
            logger.error(f"Error deleting log file {p_log} for process {process_id}: {e}")

    # Delete icecast_{process_id} directory if it exists
    icecast_log_dir = os.path.join(log_storage_path, f"icecast_{process_id}")
    if os.path.exists(icecast_log_dir):
        try:
            import shutil
            shutil.rmtree(icecast_log_dir)
        except Exception as e:
            logger.error(f"Error deleting icecast log dir {icecast_log_dir} for process {process_id}: {e}")

    # Clean up any ephemeral log dir in /dev/shm or /tmp
    for shm_candidate in ["/dev/shm", "/tmp"]:
        eph_ice_dir = os.path.join(shm_candidate, f"ffmpeg_gui_icecast_logs_{process_id}")
        if os.path.exists(eph_ice_dir):
            try:
                import shutil
                shutil.rmtree(eph_ice_dir)
            except Exception:
                pass

    if proc_type == "kiosk_browser":
        try:
            process_manager.cleanup_kiosk_caches(process_id, keep_prefix=None, session=db)
        except Exception as cache_err:
            logger.warning(f"Error cleaning kiosk caches for deleted service {process_id}: {cache_err}")

    actor_info = audit_logger.extract_actor_info(request)
    audit_logger.log(
        action="SERVICE_DELETE",
        target_type="service",
        target_id=process_id,
        target_name=proc_name,
        channel=actor_info["channel"],
        username=actor_info["username"],
        ip_address=actor_info["ip_address"],
        details=f"Service '{proc_name}' ({proc_type}) permanently deleted",
    )

    # Clear any dangling signal_watchdog backup_service_id references to this service
    from sqlalchemy.orm.attributes import flag_modified
    for other_svc in db.query(MediaProcess).filter(MediaProcess.id != process_id).all():
        o_cfg = other_svc.config
        if isinstance(o_cfg, dict) and isinstance(o_cfg.get("signal_watchdog"), dict):
            o_sw = o_cfg["signal_watchdog"]
            if o_sw.get("backup_service_id") == process_id:
                o_sw["backup_service_id"] = None
                if o_sw.get("reaction_mode") == "activate_backup":
                    o_sw["reaction_mode"] = "alert_only"
                flag_modified(other_svc, "config")

    db.delete(db_proc)
    db.commit()
    _finalize_ha_cluster_delete(db, cluster_del_uuid, cluster_del_rev)

    from core.rrd_store import volatile_rrd_store
    volatile_rrd_store.remove(process_id)

    return {"status": "deleted", "process_id": process_id}

@app.post("/processes/{process_id}/clone")
def clone_process(process_id: int, db: Session = Depends(get_db)):
    db_proc = db.query(MediaProcess).get(process_id)
    if not db_proc:
        raise HTTPException(status_code=404, detail="Process not found")

    svc_type = getattr(db_proc, "service_type", "ffmpeg_stream") or "ffmpeg_stream"

    # 1. Resolve unique name
    base_name = f"{db_proc.name} (Copy)"
    new_name = base_name
    counter = 2
    while db.query(MediaProcess).filter(MediaProcess.name == new_name).first():
        new_name = f"{db_proc.name} (Copy {counter})"
        counter += 1

    # 2. Resolve unique alias if original had one
    new_alias = None
    if db_proc.alias:
        raw_alias = re.sub(r'[^a-zA-Z0-9_\-]', '', db_proc.alias.strip())[:7]
        cand_alias = f"{raw_alias}_copy"[:12]
        alias_cnt = 2
        while db.query(MediaProcess).filter(MediaProcess.alias == cand_alias).first():
            cand_alias = f"{raw_alias}_cp{alias_cnt}"[:12]
            alias_cnt += 1
        new_alias = cand_alias

    # 3. Deep copy configs
    new_config = copy.deepcopy(db_proc.config or {})
    input_cfg = copy.deepcopy(db_proc.input_config or {})
    output_cfg = copy.deepcopy(db_proc.output_config or {})
    codec_cfg = copy.deepcopy(db_proc.codec_config or {})
    filter_cfg = copy.deepcopy(db_proc.filter_config or {})

    from utils.port_validator import (
        get_next_available_mediamtx_ports,
        get_next_available_icecast_ports,
        validate_service_port_conflicts,
        extract_ports_from_service,
        get_gui_reserved_ports,
    )

    # 4. Resolve conflict-free ports according to service type
    if svc_type == "mediamtx_hub":
        next_ports = get_next_available_mediamtx_ports(db)
        if "mediamtx_config" not in new_config:
            new_config["mediamtx_config"] = {}
        new_config["mediamtx_config"].update(next_ports)
        # Purge any shadowed root-level ports to avoid collisions
        for k in next_ports.keys():
            if k in new_config:
                new_config.pop(k, None)

    elif svc_type == "icecast_server":
        next_ports = get_next_available_icecast_ports(db)
        if "icecast_config" not in new_config:
            new_config["icecast_config"] = {}
        new_config["icecast_config"]["port"] = next_ports["port"]
        new_config["icecast_config"]["ssl_port"] = next_ports["ssl_port"]
        # Also sync/update root if present
        if "port" in new_config:
            new_config["port"] = next_ports["port"]
        if "ssl_port" in new_config:
            new_config["ssl_port"] = next_ports["ssl_port"]

    elif svc_type == "ffmpeg_stream":
        # Handle listener ports in input / output
        gui_reserved = get_gui_reserved_ports()
        occupied = set((p, "tcp") for p in gui_reserved)
        for other in db.query(MediaProcess).all():
            for p, _, _, _, proto in extract_ports_from_service(
                other.id, other.name, getattr(other, "service_type", "ffmpeg_stream"),
                other.config, other.input_config, other.output_config
            ):
                occupied.add((p, proto))

        inputs = []
        if isinstance(input_cfg, dict):
            for k in ["input1", "input2"]:
                if k in input_cfg and isinstance(input_cfg[k], dict):
                    inputs.append(input_cfg[k])
            if not inputs and "type" in input_cfg:
                inputs.append(input_cfg)
        for inp in inputs:
            if inp.get("mode") == "listener" and inp.get("port"):
                try:
                    p_num = int(inp["port"])
                    proto = "udp" if str(inp.get("type", "")).lower() in ["udp", "rtp", "srt"] else "tcp"
                    cand = p_num
                    while (cand, proto) in occupied or (cand, "any") in occupied:
                        cand += 1
                    inp["port"] = str(cand) if isinstance(inp["port"], str) else cand
                    occupied.add((cand, proto))
                except (ValueError, TypeError):
                    pass

        outputs = []
        if isinstance(output_cfg, list):
            outputs.extend(output_cfg)
        elif isinstance(output_cfg, dict):
            outputs.append(output_cfg)
        for out in outputs:
            if isinstance(out, dict) and out.get("mode") == "listener" and out.get("port"):
                try:
                    p_num = int(out["port"])
                    proto = "udp" if str(out.get("type", "")).lower() in ["udp", "rtp", "srt"] else "tcp"
                    cand = p_num
                    while (cand, proto) in occupied or (cand, "any") in occupied:
                        cand += 1
                    out["port"] = str(cand) if isinstance(out["port"], str) else cand
                    occupied.add((cand, proto))
                except (ValueError, TypeError):
                    pass

    # 5. Resolve software build ID if not set
    build_id = db_proc.ffmpeg_build_id
    if build_id is None:
        if svc_type == "ffmpeg_stream":
            default_build = db.query(FfmpegBuild).filter(
                FfmpegBuild.is_default == True,
                (FfmpegBuild.software_type == 'ffmpeg') | (FfmpegBuild.software_type == None)
            ).first()
            if default_build:
                build_id = default_build.id
        elif svc_type == "mediamtx_hub":
            mtx_build = db.query(FfmpegBuild).filter(
                FfmpegBuild.software_type == 'mediamtx',
                FfmpegBuild.status == 'ready'
            ).first()
            if mtx_build:
                build_id = mtx_build.id
        elif svc_type == "icecast_server":
            ice_build = db.query(FfmpegBuild).filter(
                FfmpegBuild.software_type == 'icecast2',
                FfmpegBuild.status == 'ready'
            ).first()
            if ice_build:
                build_id = ice_build.id
        elif svc_type == "kiosk_browser":
            k_cfg = (new_config or {}).get("kiosk_config", {})
            eng_id = k_cfg.get("engine_id", "chromium")
            browser_build = db.query(FfmpegBuild).filter(
                FfmpegBuild.software_type == eng_id,
                FfmpegBuild.status == 'ready'
            ).first()
            if browser_build:
                build_id = browser_build.id

    # 6. Validate ports
    validate_service_port_conflicts(
        db=db,
        service_id=None,
        service_name=new_name,
        service_type=svc_type,
        config=new_config,
        input_config=input_cfg,
        output_config=output_cfg
    )

    # 7. Create cloned process
    cloned_proc = MediaProcess(
        name=new_name,
        service_type=svc_type,
        alias=new_alias,
        type="service",
        config=new_config,
        input_config=input_cfg if svc_type == "ffmpeg_stream" else None,
        output_config=output_cfg if svc_type == "ffmpeg_stream" else None,
        codec_config=codec_cfg if svc_type == "ffmpeg_stream" else None,
        filter_config=filter_cfg if svc_type == "ffmpeg_stream" else None,
        ffmpeg_build_id=build_id,
        auto_start=False,
        status="stopped",
        startup_order=getattr(db_proc, 'startup_order', 1) or 1,
        startup_delay=getattr(db_proc, 'startup_delay', 0) or 0,
        watchdog_enabled=db_proc.watchdog_enabled,
        watchdog_retries=db_proc.watchdog_retries,
        watchdog_circuit_breaker=getattr(db_proc, 'watchdog_circuit_breaker', True),
        watchdog_min_speed=db_proc.watchdog_min_speed,
        watchdog_min_speed_duration=db_proc.watchdog_min_speed_duration,
        watchdog_max_memory_mb=db_proc.watchdog_max_memory_mb,
        watchdog_max_memory_duration=db_proc.watchdog_max_memory_duration,
        network_timeout=db_proc.network_timeout,
        debug_mode=db_proc.debug_mode,
        log_storage_id=db_proc.log_storage_id,
        restart_count=0
    )
    db.add(cloned_proc)
    db.commit()

    from core.dependency_manager import dependency_manager
    dependency_manager.sync_auto_dependencies('service', cloned_proc.id, cloned_proc.input_config, cloned_proc.output_config, db)
    db.refresh(cloned_proc)
    return _serialize_service(cloned_proc)

@app.post("/processes/{process_id}/clone-as-task")
def clone_process_as_task(process_id: int, db: Session = Depends(get_db)):
    db_proc = db.query(MediaProcess).get(process_id)
    if not db_proc:
        raise HTTPException(status_code=404, detail="Process not found")

    new_task_name = f"Copy of {db_proc.name}"
    
    input_cfg = copy.deepcopy(db_proc.input_config or {})
    output_cfg = copy.deepcopy(db_proc.output_config or {})
    codec_cfg = copy.deepcopy(db_proc.codec_config or {})
    filter_cfg = copy.deepcopy(db_proc.filter_config or {})

    new_task = ScheduledTask(
        name=new_task_name,
        command="ffmpeg",
        schedule_type="manual",
        schedule_cron=None,
        is_active=False,
        is_system=False,
        duration_type="timer",
        duration_seconds=3600,
        input_config=input_cfg,
        output_config=output_cfg,
        codec_config=codec_cfg,
        filter_config=filter_cfg,
        retry_policy={"max_retries": 3, "retry_delay": 5}
    )
    db.add(new_task)
    db.commit()
    db.refresh(new_task)
    return new_task

@app.get("/api/processes/{process_id}/log-exists")
def get_process_log_exists(process_id: int, db: Session = Depends(get_db)):
    db_proc = db.query(MediaProcess).get(process_id)
    if not db_proc:
        raise HTTPException(status_code=404, detail="Process not found")
        
    log_storage_path = None
    if db_proc.log_storage_id:
        storage = db.query(Storage).get(db_proc.log_storage_id)
        if storage:
            log_storage_path = storage.path
            
    if not log_storage_path:
        default_storage = db.query(Storage).filter(Storage.type == "logs", Storage.is_default == True).first()
        if not default_storage:
            default_storage = db.query(Storage).filter(Storage.type == "logs").first()
        if default_storage:
            log_storage_path = default_storage.path
            
    if not log_storage_path:
        log_storage_path = os.path.abspath("data/logs")
        
    log_file = os.path.join(log_storage_path, f"process_{process_id}.log")
    exists = False
    if os.path.exists(log_file):
        try:
            exists = os.path.getsize(log_file) > 0
        except OSError:
            pass
    return {"exists": exists}

@app.get("/api/processes/{process_id}/download-log")
def download_process_log(process_id: int, db: Session = Depends(get_db)):
    db_proc = db.query(MediaProcess).get(process_id)
    if not db_proc:
        raise HTTPException(status_code=404, detail="Process not found")
        
    log_storage_path = None
    if db_proc.log_storage_id:
        storage = db.query(Storage).get(db_proc.log_storage_id)
        if storage:
            log_storage_path = storage.path
            
    if not log_storage_path:
        default_storage = db.query(Storage).filter(Storage.type == "logs", Storage.is_default == True).first()
        if not default_storage:
            default_storage = db.query(Storage).filter(Storage.type == "logs").first()
        if default_storage:
            log_storage_path = default_storage.path
            
    if not log_storage_path:
        log_storage_path = os.path.abspath("data/logs")
        
    log_file = os.path.join(log_storage_path, f"process_{process_id}.log")
    if not os.path.exists(log_file):
        raise HTTPException(status_code=404, detail="Log file not found")
        
    return FileResponse(log_file, media_type="text/plain", filename=f"process_{process_id}.log")

@app.get("/api/processes/{process_id}/progress")
def get_process_progress(process_id: int):
    # Path fallbacks
    paths = [
        f"/dev/shm/ffmpeg_progress_{process_id}s.log",
        f"/tmp/ffmpeg_progress_{process_id}s.log"
    ]
    
    # Default values
    result = {
        "frame": 0,
        "fps": 0.0,
        "bitrate": "N/A",
        "speed": "N/A",
        "out_time": "N/A",
        "dup_frames": 0,
        "drop_frames": 0,
        "progress": "N/A"
    }
    
    found_file = None
    for p in paths:
        if os.path.exists(p):
            found_file = p
            break
            
    if not found_file:
        return result
        
    from utils.process_utils import read_tail_progress
    tail = read_tail_progress(found_file)
    result["frame"] = tail["frame"] if tail["frame"] is not None else 0
    try:
        result["fps"] = float(tail["fps"]) if tail["fps"] is not None else 0.0
    except (ValueError, TypeError):
        result["fps"] = 0.0
    result["bitrate"] = tail["bitrate"] or "N/A"
    result["speed"] = tail["speed"] or "N/A"
    result["out_time"] = tail["out_time"] or "N/A"
    result["dup_frames"] = tail["dup_frames"] if tail["dup_frames"] is not None else 0
    result["drop_frames"] = tail["drop_frames"] if tail["drop_frames"] is not None else 0
    result["progress"] = tail["progress"] or "N/A"
    return result


@app.get("/processes/{process_id}/logs")
@app.get("/api/processes/{process_id}/logs")
def get_process_logs(process_id: int, db: Session = Depends(get_db)):
    # 1. If process is actively running and has an in-memory buffer, return it
    if process_id in process_manager.log_buffers and len(process_manager.log_buffers[process_id]) > 0:
        return list(process_manager.log_buffers[process_id])

    # 2. Read log file from disk (process_{process_id}.log) if process has completed / stopped
    db_proc = db.query(MediaProcess).get(process_id)
    if db_proc:
        log_file = process_manager.get_process_log_path(process_id, db_proc.log_storage_id, session=db)
        log_storage_path = os.path.dirname(log_file)
        lines = []
        if os.path.exists(log_file):
            try:
                f_size = os.path.getsize(log_file)
                with open(log_file, "rb") as f:
                    if f_size > 65536:
                        f.seek(f_size - 65536)
                    chunk = f.read().decode("utf-8", errors="replace")
                lines.extend(chunk.splitlines())
            except Exception as e:
                logger.error(f"Error reading log file {log_file} for process {process_id}: {e}")

        # Also inspect icecast error.log if it's an Icecast server
        if getattr(db_proc, 'service_type', '') == 'icecast_server':
            ice_err = os.path.join(log_storage_path, f"icecast_{process_id}", "error.log")
            if os.path.exists(ice_err):
                try:
                    i_size = os.path.getsize(ice_err)
                    with open(ice_err, "rb") as f:
                        if i_size > 65536:
                            f.seek(i_size - 65536)
                        chunk = f.read().decode("utf-8", errors="replace")
                    lines.extend(chunk.splitlines())
                except Exception:
                    pass

        if lines:
            parsed_logs = []
            for line in lines[-100:]:
                line_str = line.strip()
                if not line_str:
                    continue
                lower = line_str.lower()
                level = "ERROR" if any(kw in lower for kw in ["error", "failed", "invalid", "could not", "cannot", "fatal"]) else "INFO"
                parsed_logs.append({
                    "timestamp": datetime.datetime.utcnow().isoformat() + "Z",
                    "level": level,
                    "message": line_str
                })
            return parsed_logs

    # 3. Fall back to database query
    return db.query(ProcessLog).filter(
        ProcessLog.process_id == process_id
    ).order_by(ProcessLog.id.asc()).limit(100).all()


@app.get("/processes/{process_id}/icecast-status")
@app.get("/api/processes/{process_id}/icecast-status")
def get_icecast_process_status(process_id: int, db: Session = Depends(get_db)):
    db_proc = db.query(MediaProcess).get(process_id)
    if not db_proc:
        raise HTTPException(status_code=404, detail="Service not found")
    
    cfg = db_proc.config or {}
    ice_cfg = cfg.get("icecast_config") or {}
    from core.icecast_helpers import get_icecast_telemetry_target
    t_host, port, use_ssl = get_icecast_telemetry_target(ice_cfg)
    admin_user = ice_cfg.get("admin_user", "admin")
    admin_password = ice_cfg.get("admin_password", "hackme")
    v_tag = getattr(db_proc, 'software_version', None) or (cfg.get('software_version') if isinstance(cfg, dict) else None)
    build_id = getattr(db_proc, 'software_build_id', None) or getattr(db_proc, 'ffmpeg_build_id', None)
    if not v_tag and build_id:
        try:
            from database.models import SoftwareBuild
            sb = db.query(SoftwareBuild).get(build_id)
            if sb and sb.version_tag:
                v_tag = sb.version_tag
        except Exception:
            pass
    from core.builders.ffmpeg_builder import FFmpegCommandBuilder
    is_legacy = FFmpegCommandBuilder._is_legacy_icecast(v_tag or db_proc.name or "")
    has_status_json = not is_legacy
    
    try:
        from core.icecast_telemetry import fetch_icecast_telemetry
        telemetry = fetch_icecast_telemetry(port, admin_user, admin_password, has_status_json=has_status_json, is_legacy=is_legacy, use_ssl=use_ssl, host=t_host)
        if telemetry:
            return telemetry
    except Exception:
        pass
    
    cached_stats = cfg.get("icecast_stats")
    if cached_stats:
        return {"icestats": cached_stats}
    return {"icestats": {"listeners": 0, "source": []}}


def _rewrite_icecast_paths(text: str, proxy_base: str) -> str:
    """Rewrite root-relative Icecast HTML/XSL/CSS links so they stay under the internal proxy prefix."""
    text = re.sub(r'(href|src|action)=(["\'])/(?!/|api/processes/)', rf'\1=\2{proxy_base}/', text, flags=re.IGNORECASE)
    text = re.sub(r"url\(\s*(['\"]?)/(?!/|api/processes/)", rf"url(\1{proxy_base}/", text, flags=re.IGNORECASE)
    return text


@app.api_route("/processes/{process_id}/icecast-proxy/{subpath:path}", methods=["GET", "POST", "HEAD"])
@app.api_route("/api/processes/{process_id}/icecast-proxy/{subpath:path}", methods=["GET", "POST", "HEAD"])
async def proxy_icecast_service(
    process_id: int,
    subpath: str,
    request: Request,
    db: Session = Depends(get_db),
):
    """Internal reverse proxy to a managed Icecast2 service (status, admin with Basic Auth, and live audio)."""
    db_proc = db.query(MediaProcess).get(process_id)
    if not db_proc:
        raise HTTPException(status_code=404, detail="Service not found")
    if getattr(db_proc, "service_type", None) != "icecast_server":
        raise HTTPException(status_code=400, detail="Service is not an Icecast2 server")

    cfg = db_proc.config or {}
    ice_cfg = cfg.get("icecast_config") or {}
    from core.icecast_helpers import get_icecast_telemetry_target
    t_host, port, use_ssl = get_icecast_telemetry_target(ice_cfg)
    scheme = "https" if use_ssl else "http"
    url_host = f"[{t_host}]" if ":" in t_host and not t_host.startswith("[") else t_host

    subpath_clean = subpath.lstrip("/")
    raw_query = request.url.query
    if raw_query:
        from urllib.parse import parse_qsl, urlencode
        filtered_pairs = [
            (k, v)
            for k, v in parse_qsl(raw_query, keep_blank_values=True)
            if k != "_preview_t"
        ]
        query = urlencode(filtered_pairs, safe="/")
    else:
        query = ""
    target_url = f"{scheme}://{url_host}:{port}/{subpath_clean}" + (f"?{query}" if query else "")

    fwd_headers: Dict[str, str] = {}
    for h_name in ("accept", "range", "icy-metadata", "user-agent", "content-type"):
        if h_name in request.headers:
            fwd_headers[h_name] = request.headers[h_name]

    admin_user = ice_cfg.get("admin_user", "admin")
    admin_password = ice_cfg.get("admin_password", "")
    if subpath_clean.startswith("admin") and admin_password:
        import base64 as _b64
        creds = _b64.b64encode(f"{admin_user}:{admin_password}".encode("utf-8")).decode("ascii")
        fwd_headers["authorization"] = f"Basic {creds}"

    req_body = await request.body() if request.method == "POST" else None

    import httpx
    client = httpx.AsyncClient(verify=False, timeout=httpx.Timeout(10.0, read=None))
    try:
        upstream_req = client.build_request(
            request.method,
            target_url,
            headers=fwd_headers,
            content=req_body,
        )
        upstream_resp = await client.send(upstream_req, stream=True)
    except Exception as exc:
        await client.aclose()
        raise HTTPException(status_code=502, detail=f"Failed to connect to Icecast on port {port}: {exc}")

    ctype = upstream_resp.headers.get("content-type", "")
    resp_headers: Dict[str, str] = {}
    for hk, hv in upstream_resp.headers.items():
        if hk.lower() not in ("content-length", "transfer-encoding", "content-encoding", "connection", "www-authenticate"):
            resp_headers[hk] = hv

    is_rewritable = any(
        t in ctype.lower() for t in ("text/html", "application/xhtml+xml", "text/xml", "text/css")
    )

    if is_rewritable:
        try:
            raw_bytes = await upstream_resp.aread()
        finally:
            await upstream_resp.aclose()
            await client.aclose()

        proxy_base = f"/api/processes/{process_id}/icecast-proxy"
        text_body = _rewrite_icecast_paths(raw_bytes.decode("utf-8", errors="replace"), proxy_base)
        return Response(
            content=text_body.encode("utf-8"),
            status_code=upstream_resp.status_code,
            headers=resp_headers,
            media_type=ctype or None,
        )

    async def _stream_audio():
        try:
            async for chunk in upstream_resp.aiter_bytes(16384):
                if chunk:
                    yield chunk
        finally:
            await upstream_resp.aclose()
            await client.aclose()

    return StreamingResponse(
        _stream_audio(),
        status_code=upstream_resp.status_code,
        headers=resp_headers,
        media_type=ctype or None,
    )


@app.get("/processes/{process_id}/mediamtx/paths")
@app.get("/api/processes/{process_id}/mediamtx/paths")
def get_mediamtx_live_paths(process_id: int, db: Session = Depends(get_db)):
    db_proc = db.query(MediaProcess).get(process_id)
    if not db_proc:
        raise HTTPException(status_code=404, detail="Service not found")
    cfg = db_proc.config or {}
    mtx_cfg = cfg.get("mediamtx_config") or {}
    api_port = mtx_cfg.get("api_port", 9997)
    api_enabled = mtx_cfg.get("api_enabled", True)
    if not api_enabled:
        return {"items": []}
    try:
        import requests
        resp = requests.get(f"http://127.0.0.1:{api_port}/v3/paths/list", timeout=2)
        if resp.status_code == 200:
            return resp.json()
    except Exception:
        pass
    return {"items": []}


@app.post("/processes/{process_id}/kiosk/clear-cache")
@app.post("/api/processes/{process_id}/kiosk/clear-cache")
def clear_kiosk_cache_endpoint(process_id: int, db: Session = Depends(get_db)):
    db_proc = db.query(MediaProcess).get(process_id)
    if not db_proc:
        raise HTTPException(status_code=404, detail="Service not found")
    if getattr(db_proc, "service_type", "") != "kiosk_browser":
        raise HTTPException(status_code=400, detail="Service is not a Web Kiosk")
    if db_proc.status == "running" or process_id in process_manager.processes:
        raise HTTPException(
            status_code=409,
            detail="Cannot clear cache while service is running. Stop the service first."
        )
    freed = process_manager.clear_kiosk_cache(process_id, session=db)
    return {"success": True, "freed_bytes": freed, "service_id": process_id}


def audit_service_action(
    action: str,
    service_id: int,
    request: Request,
    db: Session,
    details: Optional[str] = None,
    changes: Optional[str] = None,
    diff: Optional[dict] = None
):
    try:
        svc = db.query(MediaProcess).get(service_id)
        svc_name = svc.name if svc else f"Service #{service_id}"
        actor_info = audit_logger.extract_actor_info(request)
        audit_logger.log(
            action=action,
            target_type="service",
            target_id=service_id,
            target_name=svc_name,
            channel=actor_info["channel"],
            username=actor_info["username"],
            ip_address=actor_info["ip_address"],
            changes=changes,
            details=details,
            structured_diff=diff,
        )
    except Exception as e:
        logger.warning(f"Error logging audit action {action} for service {service_id}: {e}")


async def _start_service_with_ha_gate(process_id: int, db: Session, is_restart: bool = False) -> None:
    svc = db.query(MediaProcess).get(process_id)
    try:
        await process_manager.start_process(process_id, is_restart=is_restart)
    except HaStandbyBlockedError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "HA_STANDBY_BLOCKED",
                "message": str(exc),
                "trigger_key": getattr(svc, "ha_trigger_key", None) if svc else None,
            },
        )
    if svc and getattr(svc, "ha_enabled", False) and not getattr(svc, "ha_desired_running", True):
        svc.ha_desired_running = True
        db.commit()
        peer_manager.push_ha_runtime_state_to_peers(db, svc, {"ha_desired_running": True})


async def _stop_service_with_ha_state(process_id: int, db: Session, stop_origin: str = "manual") -> None:
    svc = db.query(MediaProcess).get(process_id)
    if svc and getattr(svc, "ha_enabled", False) and stop_origin == "manual":
        svc.ha_desired_running = False
        db.commit()
        peer_manager.push_ha_runtime_state_to_peers(db, svc, {"ha_desired_running": False})
    await process_manager.stop_process(process_id, stop_origin=stop_origin)


class ServiceHaArmRequest(BaseModel):
    armed: bool


@app.post("/processes/{process_id}/ha-arm")
@app.post("/api/processes/{process_id}/ha-arm")
async def arm_ha_service(process_id: int, req: ServiceHaArmRequest, request: Request, db: Session = Depends(get_db)):
    svc = db.query(MediaProcess).get(process_id)
    if not svc:
        raise HTTPException(status_code=404, detail="Service not found")
    if not getattr(svc, "ha_enabled", False):
        raise HTTPException(status_code=400, detail="Service is not configured for HA")

    armed = bool(req.armed)
    svc.ha_desired_running = armed
    db.commit()

    if armed:
        audit_service_action("HA_SERVICE_ARMED", process_id, request, db, details="HA failover armed (desired_running=True)")
        allowed_ha, _ = ha_manager.can_service_start(svc)
        if allowed_ha and svc.status not in ("running", "restarting", "starting"):
            await process_manager.start_process(process_id, is_restart=False)
    else:
        audit_service_action("HA_SERVICE_DISARMED", process_id, request, db, details="HA failover disarmed (desired_running=False)")
        if svc.status in ("running", "restarting", "starting") or process_id in process_manager.processes:
            await process_manager.stop_process(process_id, stop_origin="manual")

    db.refresh(svc)
    if getattr(svc, "ha_enabled", False):
        peer_manager.push_ha_runtime_state_to_peers(db, svc, {"ha_desired_running": armed})
    return {
        "status": "ok",
        "process_id": process_id,
        "ha_desired_running": bool(svc.ha_desired_running),
        "service_status": svc.status,
    }


@app.post("/processes/{process_id}/start")
async def start_process(process_id: int, request: Request, db: Session = Depends(get_db)):
    await _start_service_with_ha_gate(process_id, db, is_restart=False)
    audit_service_action("SERVICE_START", process_id, request, db, details="Service started")
    return {"status": "starting", "process_id": process_id}

@app.post("/processes/{process_id}/stop")
async def stop_process(process_id: int, request: Request, db: Session = Depends(get_db)):
    await _stop_service_with_ha_state(process_id, db, stop_origin="manual")
    audit_service_action("SERVICE_STOP", process_id, request, db, details="Service stopped")
    return {"status": "stopping", "process_id": process_id}

@app.post("/processes/{process_id}/restart")
async def restart_process(process_id: int, request: Request, db: Session = Depends(get_db)):
    svc = db.query(MediaProcess).get(process_id)
    if svc and getattr(svc, "ha_enabled", False):
        allowed_ha, ha_reason = ha_manager.can_service_start(svc)
        if not allowed_ha:
            raise HTTPException(
                status_code=409,
                detail={"code": "HA_STANDBY_BLOCKED", "message": ha_reason, "trigger_key": svc.ha_trigger_key},
            )
    await process_manager.stop_process(process_id, is_restart=True)
    # Short grace gap to allow hardware (ALSA/DeckLink) and network sockets to unbind cleanly
    await asyncio.sleep(0.5)
    await _start_service_with_ha_gate(process_id, db, is_restart=True)
    audit_service_action("SERVICE_RESTART", process_id, request, db, details="Service restarted")
    return {"status": "restarting", "process_id": process_id}


class ServiceNotificationMuteRequest(BaseModel):
    mode: str = "none"
    duration_minutes: Optional[int] = None
    until: Optional[str] = None


@app.post("/processes/{process_id}/notification-mute")
def set_service_notification_mute(
    process_id: int,
    payload: ServiceNotificationMuteRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    from sqlalchemy.orm.attributes import flag_modified
    mode = str(payload.mode or "none").strip().lower()
    if mode not in ("none", "indefinite", "until"):
        raise HTTPException(
            status_code=400,
            detail="Invalid notification mute mode. Expected 'none', 'indefinite', or 'until'.",
        )

    until_iso: Optional[str] = None
    if mode == "until":
        now_utc = datetime.datetime.now(datetime.timezone.utc)
        if payload.until:
            try:
                raw_s = str(payload.until).strip()
                if raw_s.endswith("Z"):
                    raw_s = raw_s[:-1] + "+00:00"
                until_dt = datetime.datetime.fromisoformat(raw_s)
                if until_dt.tzinfo is None:
                    until_dt = until_dt.replace(tzinfo=datetime.timezone.utc)
                else:
                    until_dt = until_dt.astimezone(datetime.timezone.utc)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="Invalid 'until' ISO-8601 timestamp.")
            if until_dt <= now_utc:
                raise HTTPException(status_code=400, detail="'until' timestamp must be in the future.")
            until_iso = until_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        elif payload.duration_minutes is not None:
            if payload.duration_minutes < 1 or payload.duration_minutes > 43200:
                raise HTTPException(status_code=400, detail="duration_minutes must be between 1 and 43200.")
            until_dt = now_utc + datetime.timedelta(minutes=payload.duration_minutes)
            until_iso = until_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        else:
            raise HTTPException(
                status_code=400,
                detail="Either duration_minutes or until is required when mode is 'until'.",
            )

    svc = db.query(MediaProcess).get(process_id)
    if not svc:
        raise HTTPException(status_code=404, detail="Process not found")

    cfg = copy.deepcopy(svc.config) if isinstance(svc.config, dict) else {}
    if mode == "none":
        cfg.pop("notification_mute_mode", None)
        cfg.pop("notification_mute_until", None)
    else:
        cfg["notification_mute_mode"] = mode
        if until_iso:
            cfg["notification_mute_until"] = until_iso
        else:
            cfg.pop("notification_mute_until", None)

    svc.config = cfg
    try:
        flag_modified(svc, "config")
    except Exception:
        pass
    db.commit()

    mute_state = notification_manager.set_service_mute(process_id, mode, until_iso)
    if getattr(svc, "ha_enabled", False):
        peer_manager.push_ha_runtime_state_to_peers(
            db,
            svc,
            {"notification_mute_mode": mode, "notification_mute_until": until_iso},
        )
    detail_msg = (
        "Email alerts resumed" if mode == "none"
        else ("Email alerts muted indefinitely" if mode == "indefinite" else f"Email alerts snoozed until {until_iso}")
    )
    audit_service_action("SERVICE_NOTIFICATION_MUTE", process_id, request, db, details=detail_msg)
    return {"process_id": process_id, "notification_mute": mute_state}


@app.post("/processes/{process_id}/reload")
async def reload_process_endpoint(process_id: int, request: Request, db: Session = Depends(get_db)):
    try:
        res = await process_manager.reload_process(process_id)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))
    except RuntimeError as err:
        raise HTTPException(status_code=409, detail=str(err))
    audit_service_action("SERVICE_RELOAD", process_id, request, db, details=res.get("detail", "Service reloaded"))
    return res


class SwitchInputRequest(BaseModel):
    target: Literal["primary", "fallback"]
    confirm_while_alarm: bool = False


@app.post("/processes/{process_id}/watchdog-reset")
async def reset_process_watchdog_endpoint(process_id: int, request: Request, db: Session = Depends(get_db)):
    svc = db.query(MediaProcess).get(process_id)
    if not svc:
        raise HTTPException(status_code=404, detail="Service not found")
    telemetry = process_manager.reset_watchdog_telemetry(process_id)
    audit_service_action("SERVICE_WATCHDOG_RESET", process_id, request, db, details="Watchdog counters reset")
    return {"status": "reset", "process_id": process_id, "watchdog_telemetry": telemetry}


async def _handle_switch_input(
    service_id: int,
    payload: SwitchInputRequest,
    request: Request,
    db: Session,
):
    svc = db.query(MediaProcess).get(service_id)
    if not svc:
        raise HTTPException(status_code=404, detail="Service not found")
    try:
        res = await process_manager.switch_service_input(
            service_id,
            payload.target,
            reason="manual_override",
            confirm_while_alarm=payload.confirm_while_alarm,
            db_session=db,
        )
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))
    except ConfirmSwitchRequiredError as err:
        raise HTTPException(
            status_code=409,
            detail={
                "message": str(err),
                "requires_confirmation": True,
                "tripped_sensors": err.tripped_sensors,
            },
        )
    except FileNotFoundError as err:
        raise HTTPException(status_code=502, detail=str(err))
    except RuntimeError as err:
        msg = str(err)
        if "not running" in msg.lower():
            raise HTTPException(status_code=409, detail=msg)
        raise HTTPException(status_code=502, detail=msg)

    audit_service_action(
        "SERVICE_SWITCH_INPUT",
        service_id,
        request,
        db,
        details=f"Manual switch to {payload.target} (latency {res.get('latency_ms')} ms)",
    )
    if getattr(svc, "ha_enabled", False):
        from sqlalchemy.orm.attributes import flag_modified
        cfg_copy = copy.deepcopy(svc.config if isinstance(svc.config, dict) else {})
        is_fb = payload.target == "fallback"
        if bool(cfg_copy.get("manual_fallback_active", False)) != is_fb:
            cfg_copy["manual_fallback_active"] = is_fb
            svc.config = cfg_copy
            try:
                flag_modified(svc, "config")
            except Exception:
                pass
            db.commit()
        peer_manager.push_ha_runtime_state_to_peers(db, svc, {"manual_fallback_active": is_fb})
    return res


@app.post("/processes/{process_id}/switch-input")
async def switch_process_input_endpoint(
    process_id: int,
    payload: SwitchInputRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    return await _handle_switch_input(process_id, payload, request, db)


def migrate_and_validate_profile(payload: dict, db: Session) -> dict:
    if "profile" in payload and isinstance(payload["profile"], dict):
        profile = dict(payload["profile"])
    else:
        profile = dict(payload)
        
    service_type = profile.get("service_type")
    cfg = profile.get("config") or {}
    if not isinstance(cfg, dict):
        cfg = {}
    else:
        cfg = dict(cfg)

    # 1. Determine service_type
    if not service_type:
        if "mediamtx_config" in profile or "mediamtx_config" in cfg:
            service_type = "mediamtx_hub"
        elif "icecast_config" in profile or "icecast_config" in cfg:
            service_type = "icecast_server"
        elif "kiosk_config" in profile or "kiosk_config" in cfg:
            service_type = "kiosk_browser"
        elif "desktop_config" in profile or "desktop_config" in cfg:
            service_type = "desktop"
        elif "virtual_sinks" in cfg or "pipewire_config" in cfg or "virtual_sinks" in profile:
            service_type = "pipewire_hub"
        else:
            service_type = "ffmpeg_stream"
    profile["service_type"] = service_type

    # 2. Extract engine-specific configs into cfg
    if service_type == "mediamtx_hub":
        if "mediamtx_config" in profile and "mediamtx_config" not in cfg:
            cfg["mediamtx_config"] = profile["mediamtx_config"]
    elif service_type == "icecast_server":
        if "icecast_config" in profile and "icecast_config" not in cfg:
            cfg["icecast_config"] = profile["icecast_config"]
    elif service_type in ["kiosk_browser", "kiosk_cog"]:
        if "kiosk_config" in profile and "kiosk_config" not in cfg:
            cfg["kiosk_config"] = profile["kiosk_config"]
    elif service_type == "desktop":
        if "desktop_config" in profile and "desktop_config" not in cfg:
            cfg["desktop_config"] = profile["desktop_config"]
    elif service_type == "pipewire_hub":
        if "pipewire_config" in profile and "pipewire_config" not in cfg:
            cfg["pipewire_config"] = profile["pipewire_config"]
        for pw_key in ["virtual_sinks", "aes67_network", "sample_rate", "quantum", "min_quantum", "max_quantum"]:
            if pw_key in profile and pw_key not in cfg:
                cfg[pw_key] = profile[pw_key]
    else:
        # ffmpeg_stream
        input_cfg = profile.get("input_config", {})
        if "type" in input_cfg and "input1" not in input_cfg:
            old_type = input_cfg.get("type")
            input1 = {"type": old_type}
            for key in ["host", "port", "mode", "path", "url", "interface", "stream_key", "channel", "device"]:
                if key in input_cfg:
                    input1[key] = input_cfg.pop(key)
            
            input_cfg["input1"] = input1
            input_cfg["use_secondary_input"] = False
            input_cfg["has_video"] = input_cfg.get("has_video", True)
            input_cfg["has_audio"] = input_cfg.get("has_audio", True)
            
        profile["input_config"] = input_cfg
        if "output_config" not in profile:
            profile["output_config"] = {"type": "udp", "host": "239.0.0.1", "port": "1234"}
        if "codec_config" not in profile:
            profile["codec_config"] = {}
        if "filter_config" not in profile:
            profile["filter_config"] = {}

        if "input_config" not in cfg: cfg["input_config"] = profile["input_config"]
        if "output_config" not in cfg: cfg["output_config"] = profile["output_config"]
        if "codec_config" not in cfg: cfg["codec_config"] = profile["codec_config"]
        if "filter_config" not in cfg: cfg["filter_config"] = profile["filter_config"]

    # 3. Synchronize common properties into cfg
    for key in [
        "auto_start", "startup_order", "startup_delay", "watchdog_enabled", "watchdog_retries",
        "watchdog_min_speed", "watchdog_min_speed_duration", "watchdog_max_memory_mb", "watchdog_max_memory_duration", "network_timeout", "debug_mode",
        "log_storage_id", "software_type", "software_version", "software_build_id", "ffmpeg_build_id",
        "allow_auto_start_deps", "allow_auto_stop_deps"
    ]:
        if key in profile and key not in cfg:
            cfg[key] = profile[key]

    profile["config"] = cfg

    # 4. Gracefully resolve missing or invalid Software / Build IDs
    from database.models import SoftwareBuild
    expected_sw_type = profile.get("software_type") or (
        "ffmpeg" if service_type == "ffmpeg_stream" else
        "mediamtx" if service_type == "mediamtx_hub" else
        "icecast2" if service_type == "icecast_server" else
        "pipewire" if service_type == "pipewire_hub" else
        None
    )
    build_id = profile.get("ffmpeg_build_id") or profile.get("software_build_id")
    if build_id:
        build_exists = db.query(SoftwareBuild).filter(SoftwareBuild.id == build_id).first()
        is_valid_engine = False
        if build_exists and build_exists.status == "ready":
            b_type = getattr(build_exists, "software_type", None) or "ffmpeg"
            if expected_sw_type is None or b_type == expected_sw_type:
                if expected_sw_type == "ffmpeg":
                    cand = getattr(build_exists, "ffmpeg_binary", None)
                    if cand and os.path.exists(cand):
                        is_valid_engine = True
                else:
                    cand = getattr(build_exists, "binary_path", None)
                    if cand and os.path.exists(cand):
                        is_valid_engine = True

        if not is_valid_engine:
            fallback_query = db.query(SoftwareBuild).filter(SoftwareBuild.status == 'ready')
            if expected_sw_type:
                fallback_query = fallback_query.filter(SoftwareBuild.software_type == expected_sw_type)
            default_build = fallback_query.filter(SoftwareBuild.is_default == True).first() or fallback_query.first()
            if default_build:
                profile["ffmpeg_build_id"] = default_build.id
                profile["software_build_id"] = default_build.id
                cfg["ffmpeg_build_id"] = default_build.id
                cfg["software_build_id"] = default_build.id
            else:
                profile["ffmpeg_build_id"] = None
                profile["software_build_id"] = None
                cfg.pop("ffmpeg_build_id", None)
                cfg.pop("software_build_id", None)

    # 5. Validate alias if present
    alias = profile.get("alias")
    if alias:
        import re
        alias = str(alias).strip()
        if len(alias) > 12:
            alias = alias[:12]
        alias = re.sub(r"[^a-zA-Z0-9\s\-_]", "", alias)
        profile["alias"] = alias
    else:
        profile["alias"] = None

    # 6. Sanitize peer federation & local provider references
    from database.models import PeerRemoteNode, Service
    for cfg_dict in [profile.get("input_config"), profile.get("output_config"), profile.get("config", {}).get("output_config"), profile.get("config", {}).get("input_config")]:
        if isinstance(cfg_dict, dict):
            p_node = cfg_dict.get("peer_node_id")
            if p_node:
                try:
                    exists = db.query(PeerRemoteNode).filter(PeerRemoteNode.id == int(p_node)).first()
                    if not exists:
                        cfg_dict.pop("peer_node_id", None)
                        cfg_dict.pop("peer_service_id", None)
                except Exception:
                    cfg_dict.pop("peer_node_id", None)
                    cfg_dict.pop("peer_service_id", None)
            prov_id = cfg_dict.get("provider_service_id")
            if prov_id:
                try:
                    p_exists = db.query(Service).filter(Service.id == int(prov_id)).first()
                    if not p_exists:
                        cfg_dict.pop("provider_service_id", None)
                    else:
                        # Auto-sync credentials for local managed Icecast provider to prevent 401 Unauthorized
                        if p_exists.service_type == "icecast_server":
                            p_cfg = (p_exists.config or {}).get("icecast_config", p_exists.config or {})
                            real_source_pass = p_cfg.get("source_password")
                            if real_source_pass and cfg_dict.get("icecast_password") != real_source_pass:
                                cfg_dict["icecast_password"] = real_source_pass
                except Exception:
                    cfg_dict.pop("provider_service_id", None)

    if isinstance(cfg.get("signal_watchdog"), dict):
        sw_p = cfg["signal_watchdog"]
        b_id = sw_p.get("backup_service_id")
        if b_id is not None:
            try:
                b_exists = db.query(Service).filter(Service.id == int(b_id)).first()
                if not b_exists:
                    sw_p["backup_service_id"] = None
                    if sw_p.get("reaction_mode") == "activate_backup":
                        sw_p["reaction_mode"] = "alert_only"
            except Exception:
                sw_p["backup_service_id"] = None
                if sw_p.get("reaction_mode") == "activate_backup":
                    sw_p["reaction_mode"] = "alert_only"

    # 7. PipeWire Hub AoIP Network, Multicast & SAP Sanitization
    if service_type == "pipewire_hub":
        try:
            from core.pipewire_config import PipeWireConfigGenerator
            from core.network_inspector import get_network_interfaces
        except ImportError:
            from backend.core.pipewire_config import PipeWireConfigGenerator
            from backend.core.network_inspector import get_network_interfaces

        pw_cfg = cfg.get("pipewire_config") if isinstance(cfg.get("pipewire_config"), dict) else cfg
        aes67_net = pw_cfg.get("aes67_network")
        if not isinstance(aes67_net, dict) and "aes67_network" in cfg and isinstance(cfg["aes67_network"], dict):
            aes67_net = cfg["aes67_network"]

        if isinstance(aes67_net, dict) and aes67_net.get("enabled"):
            try:
                available_ifaces = get_network_interfaces()
            except Exception:
                available_ifaces = []

            active_ipv4_ifaces = [
                i for i in available_ifaces
                if i.get("is_up") and not i.get("is_loopback") and i.get("ipv4_addresses")
            ]
            current_iface_name = aes67_net.get("interface")
            matching_iface = next((i for i in active_ipv4_ifaces if i["name"] == current_iface_name), None)

            if not matching_iface:
                if active_ipv4_ifaces:
                    best_iface = active_ipv4_ifaces[0]
                    aes67_net["interface"] = best_iface["name"]
                    aes67_net["ip"] = best_iface["ipv4_addresses"][0]["address"]
            else:
                # Update IP to actual local interface address
                local_ip = matching_iface["ipv4_addresses"][0]["address"]
                aes67_net["ip"] = local_ip

            local_ip = aes67_net.get("ip", "0.0.0.0")
            local_canonical_prefix = PipeWireConfigGenerator.get_canonical_base_multicast_prefix(local_ip)
            imported_base_prefix = aes67_net.get("base_multicast_prefix")

            # Check if imported base prefix should be updated to local canonical
            old_prefix = imported_base_prefix
            if not imported_base_prefix or imported_base_prefix != local_canonical_prefix:
                aes67_net["base_multicast_prefix"] = local_canonical_prefix

            # Sanitize PTP Master Clock settings on imported profiles
            ptp_cfg = aes67_net.get("ptp")
            if isinstance(ptp_cfg, dict) and ptp_cfg.get("enabled"):
                # Avoid Grandmaster conflict when importing profiles between machines:
                # Ensure auto_inhibit is active and set priority1 to at least 200 (Secondary/Backup Master)
                ptp_cfg["auto_inhibit"] = True
                try:
                    cur_prio = int(ptp_cfg.get("priority1", 128))
                except Exception:
                    cur_prio = 128
                if cur_prio < 200:
                    ptp_cfg["priority1"] = 200
                aes67_net["ptp"] = ptp_cfg

            pw_cfg["aes67_network"] = aes67_net
            cfg["aes67_network"] = aes67_net
            if "pipewire_config" in cfg and isinstance(cfg["pipewire_config"], dict):
                cfg["pipewire_config"]["aes67_network"] = aes67_net

            try:
                local_hostname = socket.gethostname().split(".")[0]
            except Exception:
                local_hostname = "host"

            virtual_sinks = pw_cfg.get("virtual_sinks")
            if not isinstance(virtual_sinks, list) and "virtual_sinks" in cfg and isinstance(cfg["virtual_sinks"], list):
                virtual_sinks = cfg["virtual_sinks"]
            if not isinstance(virtual_sinks, list):
                virtual_sinks = []

            for idx, sink in enumerate(virtual_sinks, start=1):
                if sink.get("aes67_enabled"):
                    sink_ip = sink.get("multicast_ip")
                    # Re-seed if empty, matching old prefix, or starting with foreign 239.69.X
                    is_foreign_ip = (
                        not sink_ip
                        or (old_prefix and sink_ip.startswith(f"{old_prefix}."))
                        or (sink_ip.startswith("239.69.") and not sink_ip.startswith(f"{local_canonical_prefix}."))
                    )
                    if is_foreign_ip:
                        sink["multicast_ip"] = PipeWireConfigGenerator.get_canonical_sink_multicast_ip(local_canonical_prefix, idx)

                    raw_sap = sink.get("sap_name") or sink.get("name") or sink.get("id") or "sink"
                    parts = raw_sap.split(" ", 1)
                    if len(parts) == 2 and parts[0] != local_hostname:
                        sink["sap_name"] = f"{local_hostname} {parts[1]}"
                    else:
                        sink["sap_name"] = PipeWireConfigGenerator.format_sap_name(raw_sap, local_hostname)

            pw_cfg["virtual_sinks"] = virtual_sinks
            cfg["virtual_sinks"] = virtual_sinks
            if "pipewire_config" in cfg and isinstance(cfg["pipewire_config"], dict):
                cfg["pipewire_config"]["virtual_sinks"] = virtual_sinks

            remote_sinks = pw_cfg.get("remote_sinks")
            if not isinstance(remote_sinks, list) and "remote_sinks" in cfg and isinstance(cfg["remote_sinks"], list):
                remote_sinks = cfg["remote_sinks"]
            if not isinstance(remote_sinks, list):
                remote_sinks = []

            pw_cfg["remote_sinks"] = remote_sinks
            cfg["remote_sinks"] = remote_sinks
            if "pipewire_config" in cfg and isinstance(cfg["pipewire_config"], dict):
                cfg["pipewire_config"]["remote_sinks"] = remote_sinks
                    
    return profile

@app.get("/processes/{process_id}/export")
def export_process(process_id: int, db: Session = Depends(get_db)):
    proc = db.query(MediaProcess).get(process_id)
    if not proc:
        raise HTTPException(status_code=404, detail="Process not found")

    return {
        "version": 2,
        "exported_at": datetime.datetime.utcnow().isoformat(),
        "profile": {
            "name": proc.name,
            "alias": proc.alias,
            "type": proc.type,
            "service_type": getattr(proc, 'service_type', 'ffmpeg_stream') or 'ffmpeg_stream',
            "config": proc.config or {},
            "software_type": getattr(proc, 'software_type', None),
            "software_version": getattr(proc, 'software_version', None),
            "software_build_id": getattr(proc, 'software_build_id', None),
            "allow_auto_start_deps": getattr(proc, 'allow_auto_start_deps', True),
            "allow_auto_stop_deps": getattr(proc, 'allow_auto_stop_deps', True),
            "input_config": proc.input_config,
            "output_config": proc.output_config,
            "codec_config": proc.codec_config,
            "filter_config": proc.filter_config,
            "ffmpeg_build_id": proc.ffmpeg_build_id,
            "auto_start": proc.auto_start,
            "startup_order": getattr(proc, 'startup_order', 1) or 1,
            "startup_delay": getattr(proc, 'startup_delay', 0) or 0,
            "watchdog_enabled": proc.watchdog_enabled,
            "watchdog_retries": proc.watchdog_retries,
            "watchdog_circuit_breaker": getattr(proc, 'watchdog_circuit_breaker', True),
            "watchdog_min_speed": proc.watchdog_min_speed,
            "watchdog_min_speed_duration": proc.watchdog_min_speed_duration,
            "watchdog_max_memory_mb": proc.watchdog_max_memory_mb,
            "watchdog_max_memory_duration": proc.watchdog_max_memory_duration,
            "network_timeout": getattr(proc, 'network_timeout', 15),
            "debug_mode": getattr(proc, 'debug_mode', False),
            "log_storage_id": getattr(proc, 'log_storage_id', None),
            "is_shared_with_peers": getattr(proc, 'is_shared_with_peers', False),
            "allow_peer_lease": getattr(proc, 'allow_peer_lease', False),
        }
    }

@app.post("/processes/import")
def import_process(payload: dict, request: Request = None, db: Session = Depends(get_db)):
    try:
        profile = migrate_and_validate_profile(payload, db)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid configuration format: {str(e)}")
    svc_type = profile.get('service_type', 'ffmpeg_stream') or 'ffmpeg_stream'
    if request is not None:
        ctx = AuthzContext.from_request(request)
        if not ctx.can_create_service(svc_type):
            raise HTTPException(status_code=403, detail=f"Insufficient permissions to import '{svc_type}' services")
        
    db_proc = MediaProcess(
        name=f"Imported: {profile.get('name', 'Untitled')}",
        alias=profile.get('alias'),
        type=profile.get('type', 'service'),
        service_type=profile.get('service_type', 'ffmpeg_stream') or 'ffmpeg_stream',
        config=profile.get('config', {}),
        software_type=profile.get('software_type'),
        software_version=profile.get('software_version'),
        software_build_id=profile.get('software_build_id') or profile.get('ffmpeg_build_id'),
        allow_auto_start_deps=profile.get('allow_auto_start_deps', True),
        allow_auto_stop_deps=profile.get('allow_auto_stop_deps', True),
        input_config=profile.get('input_config', {}),
        output_config=profile.get('output_config', {}),
        codec_config=profile.get('codec_config', {}),
        filter_config=profile.get('filter_config', {}),
        ffmpeg_build_id=profile.get('ffmpeg_build_id'),
        auto_start=profile.get('auto_start', False),
        startup_order=profile.get('startup_order', 1),
        startup_delay=profile.get('startup_delay', 0),
        watchdog_enabled=profile.get('watchdog_enabled', False),
        watchdog_retries=profile.get('watchdog_retries', 5),
        watchdog_circuit_breaker=profile.get('watchdog_circuit_breaker', True),
        watchdog_min_speed=profile.get('watchdog_min_speed'),
        watchdog_min_speed_duration=profile.get('watchdog_min_speed_duration', 30),
        watchdog_max_memory_mb=profile.get('watchdog_max_memory_mb'),
        watchdog_max_memory_duration=profile.get('watchdog_max_memory_duration', 30),
        network_timeout=profile.get('network_timeout', 15),
        debug_mode=profile.get('debug_mode', False),
        log_storage_id=profile.get('log_storage_id'),
        is_shared_with_peers=bool(profile.get('is_shared_with_peers', False)),
        allow_peer_lease=bool(profile.get('allow_peer_lease', False)),
    )
    db.add(db_proc)
    db.flush()
    _finalize_ha_service_create(db, db_proc)
    db.commit()

    from core.dependency_manager import dependency_manager
    dependency_manager.sync_auto_dependencies('service', db_proc.id, db_proc.input_config, db_proc.output_config, db)
    db.refresh(db_proc)
    _post_commit_ha_sync_and_unlock(db, db_proc)
    return _serialize_service(db_proc)

@app.get("/builds/{build_id}/export")
def export_build_recipe(build_id: int, db: Session = Depends(get_db)):
    build = db.query(FfmpegBuild).get(build_id)
    if not build:
        raise HTTPException(status_code=404, detail="Build profile not found")
    stype = build.software_type or "ffmpeg"
    ver = build.version_tag or build.ffmpeg_version or "latest"
    return {
        "type": "software_build_recipe",
        "version": 2,
        "software_type": stype,
        "recipe": {
            "name": build.name,
            "software_type": stype,
            "version_tag": ver,
            "version": ver,
            "ffmpeg_version": ver,  # Backwards compatibility alias
            "srt_version": build.srt_version if stype == "ffmpeg" else None,
            "build_options": build.build_options or {},
            "sdk_paths": build.sdk_paths or {},
            "auto_clean": build.auto_clean,
            "storage_id": build.storage_id,
        }
    }

@app.post("/builds/import")
def import_build_recipe(payload: dict, db: Session = Depends(get_db)):
    valid_types = ["software_build_recipe", "ffmpeg_build_recipe", "build_recipe", "engine_build_recipe"]
    if payload.get("type") not in valid_types:
        raise HTTPException(status_code=400, detail="Invalid file format. Not a compilation recipe.")
    
    recipe = payload.get("recipe", {})
    if not recipe:
        raise HTTPException(status_code=400, detail="Missing recipe payload.")
        
    software_type = recipe.get("software_type") or payload.get("software_type") or "ffmpeg"
    build_options = recipe.get("build_options", {}) or {}
    sdk_paths = recipe.get("sdk_paths", {}) or {}
    
    # 1. SDK Dependency checking (only applicable to ffmpeg builds that use external SDKs)
    if software_type == "ffmpeg":
        if build_options.get("enable_ndi"):
            ndi_ver = sdk_paths.get("ndi")
            if not ndi_ver:
                raise HTTPException(status_code=400, detail="NDI enabled but no version specified in recipe")
            installed_ndis = sdk_manager.list_installed_sdks("ndi")
            installed_versions = [s["version"] for s in installed_ndis]
            if ndi_ver not in installed_versions:
                raise HTTPException(
                    status_code=400, 
                    detail=f"Missing required NDI SDK Version '{ndi_ver}'. Please install/upload it first, or edit the compilation options."
                )
                
        if build_options.get("enable_decklink"):
            dl_ver = sdk_paths.get("decklink")
            if not dl_ver:
                raise HTTPException(status_code=400, detail="DeckLink enabled but no version specified in recipe")
            installed_dls = sdk_manager.list_installed_sdks("decklink")
            installed_versions = [s["version"] for s in installed_dls]
            if dl_ver not in installed_versions:
                raise HTTPException(
                    status_code=400, 
                    detail=f"Missing required DeckLink SDK Version '{dl_ver}'. Please install/upload it first, or edit the compilation options."
                )
    
    # 2. Check name duplication and rename per software engine
    base_name = recipe.get("name", f"Imported-{software_type}")
    name = base_name
    counter = 1
    while db.query(FfmpegBuild).filter(FfmpegBuild.name == name, FfmpegBuild.software_type == software_type).first():
        name = f"{base_name}-Imported-{counter}"
        counter += 1
        
    recipe_storage_id = recipe.get("storage_id")
    if recipe_storage_id is not None:
        storage = db.query(Storage).get(recipe_storage_id)
        if not storage or storage.type != "build":
            raise HTTPException(status_code=400, detail="Invalid storage selected for build")

    version_tag = (
        recipe.get("version_tag")
        or recipe.get("version")
        or recipe.get("ffmpeg_version")
        or ("6.0" if software_type == "ffmpeg" else "latest")
    )

    recipe_srt_version = recipe.get("srt_version") if software_type == "ffmpeg" else None
    opts = dict(build_options)
    if software_type == "ffmpeg":
        if recipe_srt_version:
            opts["srt_version"] = recipe_srt_version
        elif not opts.get("libsrt"):
            opts.pop("srt_version", None)

    db_build = FfmpegBuild(
        name=name,
        software_type=software_type,
        version_tag=version_tag,
        build_options=opts,
        sdk_paths=sdk_paths,
        auto_clean=recipe.get("auto_clean", False),
        status="pending",
        install_path="",
        storage_id=recipe_storage_id,
    )
    db.add(db_build)
    db.commit()
    db.refresh(db_build)
    
    storage_path = db_build.storage.path if db_build.storage else None
    db_build.install_path = build_manager.get_install_path(db_build.id, builds_root=storage_path)
    db.commit()
    db.refresh(db_build)
    
    return _serialize_build(db_build)


@app.get("/processes/{process_id}/preview")
async def get_preview(process_id: int, request: Request, db: Session = Depends(get_db)):
    media_proc = db.query(MediaProcess).get(process_id)
    if not media_proc:
        raise HTTPException(status_code=404, detail="Process not found")

    is_running = media_proc.status == 'running'

    # Single snapshot fallback for legacy CloudHub proxies (without http_stream) or explicit snapshot queries
    is_legacy_cloudhub = (
        request.headers.get("x-authenticated-channel") == "cloudhub"
        and request.headers.get("x-cloudhub-stream") != "1"
    )
    if is_legacy_cloudhub or request.query_params.get("snapshot"):
        img = preview_manager.get_snapshot(media_proc.id, is_task=False)
        if img:
            return Response(content=img, media_type="image/jpeg", headers={"Cache-Control": "no-cache, no-store, must-revalidate"})
        return Response(status_code=204)

    return StreamingResponse(
        preview_manager.get_mjpeg_stream(media_proc.id, media_proc.input_config, is_running),
        media_type="multipart/x-mixed-replace; boundary=ffmpeg"
    )


@app.options("/processes/{process_id}/hls/{filename:path}")
def options_process_hls(process_id: int, filename: str):
    return Response(
        status_code=204,
        headers={
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
            "Access-Control-Allow-Headers": "*",
            "Access-Control-Max-Age": "86400"
        }
    )


@app.get("/processes/{process_id}/hls/{filename:path}")
def get_process_hls(process_id: int, filename: str, db: Session = Depends(get_db)):
    media_proc = db.query(MediaProcess).get(process_id)
    if not media_proc:
        raise HTTPException(status_code=404, detail="Process not found")

    cfg = media_proc.config if isinstance(media_proc.config, dict) else {}
    output_cfg = cfg.get('output_config') or media_proc.output_config or {}
    if output_cfg.get('type') != 'hls':
        raise HTTPException(status_code=400, detail="Service output is not HLS")

    if output_cfg.get('hls_method') in ('PUT', 'POST'):
        raise HTTPException(status_code=400, detail="HLS stream is pushed to a remote destination")

    path = output_cfg.get('path', '')
    if not path:
        raise HTTPException(status_code=404, detail="HLS path not configured")

    if path.endswith('.m3u8'):
        base_dir = os.path.dirname(path)
    else:
        base_dir = path

    abs_base = os.path.abspath(base_dir)
    rel_file = filename.lstrip("/")
    target_file = os.path.normpath(os.path.join(abs_base, rel_file))

    try:
        if os.path.commonpath([target_file, abs_base]) != abs_base:
            raise HTTPException(status_code=403, detail="Forbidden")
    except ValueError:
        raise HTTPException(status_code=403, detail="Forbidden")

    if not os.path.isfile(target_file):
        raise HTTPException(status_code=404, detail="HLS file not found")

    ext = os.path.splitext(target_file)[1].lower()
    if ext == ".m3u8":
        media_type = "application/vnd.apple.mpegurl"
        cache_control = "no-cache, no-store, must-revalidate"
    elif ext == ".ts":
        media_type = "video/MP2T"
        cache_control = "public, max-age=60"
    elif ext == ".m4s":
        media_type = "video/iso.segment"
        cache_control = "public, max-age=60"
    else:
        media_type = "application/octet-stream"
        cache_control = "public, max-age=60"

    return FileResponse(
        target_file,
        media_type=media_type,
        headers={
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
            "Access-Control-Allow-Headers": "*",
            "Cache-Control": cache_control
        }
    )





# ══════════════════════════════════════════════════════════════════
# SERVICES (v2.0)
# ══════════════════════════════════════════════════════════════════

@app.get("/api/services")
def list_services(request: Request = None, db: Session = Depends(get_db)):
    ctx = AuthzContext.from_request(request) if request is not None else AuthzContext.owner()
    svc_levels = ctx.resolve_all_service_levels(db)
    services = db.query(MediaProcess).all()
    hls_storages = get_routed_hls_storages(db)
    items = []
    for s in services:
        lvl = svc_levels.get(s.id, "admin" if ctx.is_owner else "none")
        if not ctx.is_owner and not has_min_level(lvl, "monitor"):
            continue
        item = {
            "id": s.id,
            "name": s.name,
            "service_type": s.service_type,
            "config": s.config,
            "is_active": s.is_active,
            "status": s.status,
            "pid": s.pid,
            "cpu": s.cpu_usage,
            "ram": s.ram_usage,
            "bitrate": s.bitrate,
            "fps": s.fps,
            "speed": s.speed,
            "last_start": s.last_start.isoformat() + "Z" if s.last_start else None,
            "last_stop": s.last_stop.isoformat() + "Z" if s.last_stop else None,
            "restart_count": s.restart_count,
            "pending_changes": s.pending_changes,
            "pending_change_mode": s.pending_change_mode,
            "notification_mute": parse_service_notification_mute(s.config),
            "last_error": getattr(s, "last_error", None),
            "is_shared_with_peers": bool(s.is_shared_with_peers),
            "allow_peer_lease": bool(s.allow_peer_lease),
            "ha_enabled": bool(getattr(s, "ha_enabled", False)),
            "ha_uuid": getattr(s, "ha_uuid", None),
            "ha_trigger_key": getattr(s, "ha_trigger_key", None),
            "ha_policy": getattr(s, "ha_policy", "master_only") or "master_only",
            "ha_critical_for_health": bool(getattr(s, "ha_critical_for_health", False)),
            "ha_desired_running": bool(getattr(s, "ha_desired_running", True)),
            "ha_trigger_state": ha_manager.get_trigger_state(getattr(s, "ha_trigger_key", None)) if getattr(s, "ha_enabled", False) else None,
            **_build_service_ha2b_fields(db, s),
            "public_hls_path": resolve_service_public_hls_path(s, hls_storages),
            **_get_runtime_watchdog_payload(s.id),
        }
        items.append(redact_service_dict(item, lvl) if not ctx.is_owner else {**item, "effective_level": "admin"})
    return items

@app.post("/api/services")
def create_service(svc_in: ServiceCreate, request: Request, db: Session = Depends(get_db)):
    ctx = AuthzContext.from_request(request)
    if not ctx.can_create_service(svc_in.service_type):
        raise HTTPException(status_code=403, detail=f"Insufficient permissions to create '{svc_in.service_type}' services")
    svc_cfg = copy.deepcopy(svc_in.config) if isinstance(svc_in.config, dict) else svc_in.config
    if svc_in.service_type == "ffmpeg_stream" and isinstance(svc_cfg, dict):
        from core.media_manager import validate_and_sync_media_io_config
        validate_and_sync_media_io_config(
            db,
            ctx,
            svc_cfg.get("input_config"),
            svc_cfg.get("output_config"),
            svc_cfg.get("filter_config"),
        )
    ha_en, ha_key, ha_pol, ha_crit, eff_peer_lease, eff_ha_uuid = _validate_and_normalize_ha_fields(
        db=db,
        ha_enabled=bool(svc_in.ha_enabled),
        ha_trigger_key=svc_in.ha_trigger_key,
        ha_policy=svc_in.ha_policy,
        ha_critical_for_health=bool(svc_in.ha_critical_for_health),
        allow_peer_lease=bool(svc_in.allow_peer_lease) if svc_in.allow_peer_lease is not None else False,
        output_cfg=svc_cfg.get("output_config") if isinstance(svc_cfg, dict) else None,
        service_type=svc_in.service_type,
        config=svc_cfg if isinstance(svc_cfg, dict) else None,
        input_cfg=svc_cfg.get("input_config") if isinstance(svc_cfg, dict) else None,
        fallback_cfg=svc_cfg.get("fallback_input") if isinstance(svc_cfg, dict) else None,
        filter_cfg=svc_cfg.get("filter_config") if isinstance(svc_cfg, dict) else None,
    )
    svc = MediaProcess(
        name=svc_in.name,
        service_type=svc_in.service_type,
        config=svc_cfg,
        is_active=svc_in.is_active,
        alias=svc_in.alias,
        is_shared_with_peers=bool(svc_in.is_shared_with_peers) if svc_in.is_shared_with_peers is not None else False,
        allow_peer_lease=eff_peer_lease,
        ha_enabled=ha_en,
        ha_uuid=eff_ha_uuid,
        ha_trigger_key=ha_key,
        ha_policy=ha_pol,
        ha_critical_for_health=ha_crit,
        ha_desired_running=True,
    )
    db.add(svc)
    db.flush()
    _finalize_ha_service_create(db, svc)
    db.commit()
    db.refresh(svc)
    _post_commit_ha_sync_and_unlock(db, svc)
    try:
        process_manager.notify_pipewire_matrix_change()
    except Exception:
        pass

    actor_info = audit_logger.extract_actor_info(request)
    audit_logger.log(
        action="SERVICE_CREATE",
        target_type="service",
        target_id=svc.id,
        target_name=svc.name,
        channel=actor_info["channel"],
        username=actor_info["username"],
        ip_address=actor_info["ip_address"],
        details=f"Service '{svc.name}' created (engine: {svc.service_type})",
    )
    return svc

@app.get("/api/services/{service_id}")
def get_service(service_id: int, request: Request = None, db: Session = Depends(get_db)):
    svc = db.query(MediaProcess).get(service_id)
    if not svc:
        raise HTTPException(status_code=404, detail="Service not found")
    ctx = AuthzContext.from_request(request) if request is not None else AuthzContext.owner()
    if not ctx.is_owner:
        lvl = ctx.service_level(db, svc)
        if not has_min_level(lvl, "monitor"):
            raise HTTPException(status_code=403, detail=f"Service #{service_id} requires 'monitor'")
        if not has_min_level(lvl, "manage"):
            return redact_service_dict({
                "id": svc.id,
                "name": svc.name,
                "alias": svc.alias,
                "service_type": svc.service_type,
                "config": svc.config or {},
                "is_active": svc.is_active,
                "status": svc.status,
                "pid": svc.pid,
            }, lvl)
    return svc

@app.put("/api/services/{service_id}")
def update_service(service_id: int, svc_in: ServiceUpdate, request: Request, db: Session = Depends(get_db)):
    svc = db.query(MediaProcess).get(service_id)
    if not svc:
        raise HTTPException(status_code=404, detail="Service not found")

    ctx = AuthzContext.from_request(request)
    if not ctx.is_owner and not has_min_level(ctx.service_level(db, svc), "admin"):
        if svc_in.service_type is not None and svc_in.service_type != svc.service_type:
            raise HTTPException(status_code=403, detail="Changing service_type requires 'admin' permission")

    old_state = {
        "name": svc.name,
        "service_type": svc.service_type,
        "is_active": svc.is_active,
        "alias": svc.alias,
        "config": copy.deepcopy(svc.config) if svc.config else {},
    }

    if svc_in.name is not None:
        svc.name = svc_in.name
    if svc_in.service_type is not None:
        svc.service_type = svc_in.service_type
    if svc_in.config is not None:
        svc_cfg = copy.deepcopy(svc_in.config) if isinstance(svc_in.config, dict) else svc_in.config
        if svc.service_type == "ffmpeg_stream" and isinstance(svc_cfg, dict):
            from core.media_manager import validate_and_sync_media_io_config
            validate_and_sync_media_io_config(
                db,
                ctx,
                svc_cfg.get("input_config"),
                svc_cfg.get("output_config"),
                svc_cfg.get("filter_config"),
                fallback_cfg=svc_cfg.get("fallback_input") if isinstance(svc_cfg.get("fallback_input"), dict) else None,
            )
            _validate_signal_watchdog_config(
                db,
                service_id,
                svc_cfg.get("signal_watchdog"),
                full_cfg=svc_cfg,
            )
        svc.config = svc_cfg
        from sqlalchemy.orm.attributes import flag_modified
        flag_modified(svc, 'config')
    if svc_in.is_active is not None:
        svc.is_active = svc_in.is_active
    if svc_in.alias is not None:
        svc.alias = svc_in.alias
    if svc_in.is_shared_with_peers is not None:
        svc.is_shared_with_peers = svc_in.is_shared_with_peers
    if svc_in.allow_peer_lease is not None:
        svc.allow_peer_lease = svc_in.allow_peer_lease

    next_ha_en = bool(svc_in.ha_enabled) if svc_in.ha_enabled is not None else bool(getattr(svc, "ha_enabled", False))
    next_ha_key = (
        svc_in.ha_trigger_key
        if "ha_trigger_key" in getattr(svc_in, "model_fields_set", set()) or svc_in.ha_trigger_key is not None
        else getattr(svc, "ha_trigger_key", None)
    )
    next_ha_pol = svc_in.ha_policy if svc_in.ha_policy is not None else (getattr(svc, "ha_policy", "master_only") or "master_only")
    next_ha_crit = bool(svc_in.ha_critical_for_health) if svc_in.ha_critical_for_health is not None else bool(getattr(svc, "ha_critical_for_health", False))
    was_ha_enabled = bool(getattr(svc, "ha_enabled", False))
    old_ha_uuid = getattr(svc, "ha_uuid", None)
    lock_token_held = _enforce_ha_edit_lock_before_update(
        db,
        svc,
        request,
        getattr(svc_in, "ha_lock_token", None),
        next_ha_en,
    )
    eff_svc_cfg = svc.config if isinstance(svc.config, dict) else {}
    eff_svc_out = eff_svc_cfg.get("output_config")
    ha_en, ha_key, ha_pol, ha_crit, eff_peer_lease, eff_ha_uuid = _validate_and_normalize_ha_fields(
        db=db,
        ha_enabled=next_ha_en,
        ha_trigger_key=next_ha_key,
        ha_policy=next_ha_pol,
        ha_critical_for_health=next_ha_crit,
        allow_peer_lease=bool(getattr(svc, "allow_peer_lease", False)),
        output_cfg=eff_svc_out,
        existing_uuid=getattr(svc, "ha_uuid", None),
        service_type=svc.service_type,
        ffmpeg_build_id=svc.ffmpeg_build_id,
        config=eff_svc_cfg,
        input_cfg=eff_svc_cfg.get("input_config"),
        fallback_cfg=eff_svc_cfg.get("fallback_input"),
        filter_cfg=eff_svc_cfg.get("filter_config"),
    )
    svc.ha_enabled = ha_en
    svc.ha_trigger_key = ha_key
    svc.ha_policy = ha_pol
    svc.ha_critical_for_health = ha_crit
    svc.allow_peer_lease = eff_peer_lease
    svc.ha_uuid = eff_ha_uuid
    _finalize_ha_service_update(db, svc, was_ha_enabled, old_ha_uuid, lock_token_held)
    db.commit()
    db.refresh(svc)
    _post_commit_ha_sync_and_unlock(db, svc, lock_token_held=lock_token_held)
    try:
        process_manager.notify_pipewire_matrix_change()
    except Exception:
        pass

    new_state = {
        "name": svc.name,
        "service_type": svc.service_type,
        "is_active": svc.is_active,
        "alias": svc.alias,
        "config": copy.deepcopy(svc.config) if svc.config else {},
    }
    summary, delta = calculate_dict_delta(old_state, new_state)
    audit_service_action("SERVICE_UPDATE", svc.id, request, db, changes=summary, diff=delta)
    return svc

@app.delete("/api/services/{service_id}")
@app.delete("/api/services/{service_id}")
async def delete_service(
    service_id: int,
    request: Request,
    ha_cluster_delete: bool = Query(False),
    db: Session = Depends(get_db),
):
    svc = db.query(MediaProcess).get(service_id)
    if not svc:
        raise HTTPException(status_code=404, detail="Service not found")
    cluster_del_uuid, cluster_del_rev = _guard_and_prepare_ha_delete(svc, ha_cluster_delete)
    if svc.status == 'running':
        if ha_cluster_delete:
            await process_manager.stop_process(service_id, stop_origin="manual")
        else:
            raise HTTPException(status_code=400, detail="Cannot delete a running service")
    svc_name = svc.name
    svc_type = svc.service_type
    db.delete(svc)
    db.commit()
    _finalize_ha_cluster_delete(db, cluster_del_uuid, cluster_del_rev)
    try:
        process_manager.notify_pipewire_matrix_change()
    except Exception:
        pass

    actor_info = audit_logger.extract_actor_info(request)
    audit_logger.log(
        action="SERVICE_DELETE",
        target_type="service",
        target_id=service_id,
        target_name=svc_name,
        channel=actor_info["channel"],
        username=actor_info["username"],
        ip_address=actor_info["ip_address"],
        details=f"Service '{svc_name}' ({svc_type}) deleted",
    )
    return {"detail": "Service deleted"}

@app.post("/api/services/{service_id}/start")
async def start_service_endpoint(service_id: int, request: Request, db: Session = Depends(get_db)):
    await _start_service_with_ha_gate(service_id, db, is_restart=False)
    audit_service_action("SERVICE_START", service_id, request, db, details="Service started")
    return {"status": "starting"}

@app.post("/api/services/{service_id}/stop")
async def stop_service_endpoint(service_id: int, request: Request, db: Session = Depends(get_db)):
    await _stop_service_with_ha_state(service_id, db, stop_origin="manual")
    audit_service_action("SERVICE_STOP", service_id, request, db, details="Service stopped")
    return {"status": "stopping"}

@app.post("/api/services/{service_id}/restart")
async def restart_service_endpoint(service_id: int, request: Request, db: Session = Depends(get_db)):
    svc = db.query(MediaProcess).get(service_id)
    if svc and getattr(svc, "ha_enabled", False):
        allowed_ha, ha_reason = ha_manager.can_service_start(svc)
        if not allowed_ha:
            raise HTTPException(
                status_code=409,
                detail={"code": "HA_STANDBY_BLOCKED", "message": ha_reason, "trigger_key": svc.ha_trigger_key},
            )
    await process_manager.stop_process(service_id, is_restart=True)
    await asyncio.sleep(0.5)
    await _start_service_with_ha_gate(service_id, db, is_restart=True)
    audit_service_action("SERVICE_RESTART", service_id, request, db, details="Service restarted")
    return {"status": "restarting"}


@app.post("/api/services/{service_id}/reload")
async def reload_service_endpoint(service_id: int, request: Request, db: Session = Depends(get_db)):
    try:
        res = await process_manager.reload_process(service_id)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))
    except RuntimeError as err:
        raise HTTPException(status_code=409, detail=str(err))
    audit_service_action("SERVICE_RELOAD", service_id, request, db, details=res.get("detail", "Service reloaded"))
    return res


@app.post("/api/services/{service_id}/watchdog-reset")
async def reset_service_watchdog_endpoint(service_id: int, request: Request, db: Session = Depends(get_db)):
    svc = db.query(MediaProcess).get(service_id)
    if not svc:
        raise HTTPException(status_code=404, detail="Service not found")
    telemetry = process_manager.reset_watchdog_telemetry(service_id)
    audit_service_action("SERVICE_WATCHDOG_RESET", service_id, request, db, details="Watchdog counters reset")
    return {"status": "reset", "watchdog_telemetry": telemetry}


@app.post("/api/services/{service_id}/switch-input")
async def switch_service_input_endpoint(
    service_id: int,
    payload: SwitchInputRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    return await _handle_switch_input(service_id, payload, request, db)


@app.get("/api/services/{service_id}/logs")
def get_service_logs(service_id: int, limit: int = 100, db: Session = Depends(get_db)):
    svc = db.query(MediaProcess).get(service_id)
    if not svc:
        raise HTTPException(status_code=404, detail="Service not found")

    # 1. If actively running and in memory buffer, return it
    if service_id in process_manager.log_buffers and len(process_manager.log_buffers[service_id]) > 0:
        valid_buffered = [
            entry for entry in process_manager.log_buffers[service_id]
            if "missing timeout" not in entry.get("message", "").lower()
        ]
        return valid_buffered[-limit:]

    # 2. Read physical log file from disk (process_{service_id}.log) if present
    log_file = process_manager.get_process_log_path(service_id, svc.log_storage_id, session=db)
    lines = []
    if os.path.exists(log_file):
        try:
            f_size = os.path.getsize(log_file)
            with open(log_file, "rb") as f:
                if f_size > 65536:
                    f.seek(f_size - 65536)
                chunk = f.read().decode("utf-8", errors="replace")
            lines.extend(chunk.splitlines())
        except Exception as e:
            logger.error(f"Error reading log file {log_file} for service {service_id}: {e}")

    if lines:
        parsed = []
        for line in lines[-(limit * 2):]:
            line_str = line.strip()
            if not line_str or "missing timeout" in line_str.lower():
                continue
            lower = line_str.lower()
            level = "ERROR" if any(kw in lower for kw in ["error", "failed", "invalid", "could not", "cannot", "fatal"]) else "INFO"
            parsed.append({
                "timestamp": datetime.datetime.utcnow().isoformat() + "Z",
                "level": level,
                "message": line_str
            })
            if len(parsed) >= limit:
                break
        return parsed

    # 3. Fallback to ServiceLog table in database
    from database.models import ServiceLog
    logs = db.query(ServiceLog).filter(ServiceLog.service_id == service_id).order_by(ServiceLog.id.desc()).limit(limit).all()
    return [{"timestamp": l.timestamp.isoformat() + "Z", "level": l.level, "message": l.message} for l in reversed(logs)]


@app.get("/api/services/{service_id}/sidecar-logs/{sidecar_name}")
def get_service_sidecar_logs(service_id: int, sidecar_name: str, limit: int = 100, db: Session = Depends(get_db)):
    if sidecar_name not in ("ptp4l", "phc2sys"):
        raise HTTPException(status_code=400, detail="Invalid sidecar name. Allowed: ptp4l, phc2sys")
    svc = db.query(MediaProcess).get(service_id)
    if not svc:
        raise HTTPException(status_code=404, detail="Service not found")

    key = f"{service_id}:{sidecar_name}"
    if key in process_manager.sidecar_log_buffers and len(process_manager.sidecar_log_buffers[key]) > 0:
        return list(process_manager.sidecar_log_buffers[key])

    log_storage_id = (svc.config or {}).get("log_storage_id")
    logs_dir = process_manager.get_process_log_storage_path(process_id=service_id, log_storage_id=log_storage_id, session=db)
    sidecar_log_file = os.path.join(logs_dir, f"{sidecar_name}_{service_id}.log")

    lines = []
    if os.path.exists(sidecar_log_file):
        try:
            f_size = os.path.getsize(sidecar_log_file)
            with open(sidecar_log_file, "rb") as f:
                if f_size > 65536:
                    f.seek(f_size - 65536)
                chunk = f.read().decode("utf-8", errors="replace")
            lines.extend(chunk.splitlines())
        except Exception as e:
            logger.error(f"Error reading sidecar log file {sidecar_log_file}: {e}")

    parsed_logs = []
    for line in lines[-limit:]:
        line_str = line.strip()
        if not line_str:
            continue
        lower = line_str.lower()
        level = "ERROR" if any(kw in lower for kw in ["error", "failed", "invalid", "could not", "cannot", "fatal"]) else ("WARN" if "warn" in lower else "INFO")
        parsed_logs.append({
            "timestamp": datetime.datetime.utcnow().isoformat() + "Z",
            "level": level,
            "message": line_str
        })
    return parsed_logs


def _resolve_audit_entry_level(entry: AuditLog, scope: Dict[str, Any]) -> str:
    """Resolve caller's effective capability level for an individual AuditLog row."""
    if scope.get("unrestricted"):
        return "admin"
    ttype = (entry.target_type or "").lower()
    tid_raw = str(entry.target_id or "")
    if ttype == "service" and tid_raw.isdigit():
        return scope.get("service_levels", {}).get(int(tid_raw), "monitor")
    if ttype == "task" and tid_raw.isdigit():
        return scope.get("task_levels", {}).get(int(tid_raw), "monitor")
    if ttype in ("media", "storage"):
        return scope.get("media_level", "monitor")
    if ttype == "forge":
        return scope.get("forge_level", "monitor")
    return "monitor"


@app.get("/api/audit-logs")
def get_audit_logs_endpoint(
    request: Request,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    action: Optional[str] = Query(None),
    target_type: Optional[str] = Query(None),
    channel: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    ctx = AuthzContext.from_request(request)
    if not ctx.can_access_audit_logs(db):
        raise HTTPException(status_code=403, detail="Monitor permission required for audit logs")

    scope = ctx.permitted_audit_scope(db)
    query = db.query(AuditLog)

    if not scope["unrestricted"]:
        clauses = []
        allowed_service_ids = [
            str(sid) for sid, lvl in scope["service_levels"].items() if has_min_level(lvl, "monitor")
        ]
        if allowed_service_ids:
            clauses.append(
                and_(
                    func.lower(AuditLog.target_type) == "service",
                    AuditLog.target_id.in_(allowed_service_ids),
                )
            )
        allowed_task_ids = [
            str(tid) for tid, lvl in scope["task_levels"].items() if has_min_level(lvl, "monitor")
        ]
        if allowed_task_ids:
            clauses.append(
                and_(
                    func.lower(AuditLog.target_type) == "task",
                    AuditLog.target_id.in_(allowed_task_ids),
                )
            )
        if has_min_level(scope["media_level"], "monitor"):
            clauses.append(func.lower(AuditLog.target_type).in_(["media", "storage"]))
        if has_min_level(scope["forge_level"], "monitor"):
            clauses.append(func.lower(AuditLog.target_type) == "forge")

        if not clauses:
            return {"total": 0, "logs": [], "available_actions": [], "can_download": False}
        query = query.filter(or_(*clauses))

    # Distinct actions available within caller's permitted scope
    action_rows = (
        query.with_entities(AuditLog.action)
        .filter(AuditLog.action.isnot(None))
        .distinct()
        .all()
    )
    available_actions = sorted({str(r[0]).upper() for r in action_rows if r and r[0]})

    if action:
        query = query.filter(func.upper(AuditLog.action) == action.strip().upper())
    if target_type:
        ttype_norm = target_type.strip().lower()
        if ttype_norm == "media":
            query = query.filter(func.lower(AuditLog.target_type).in_(["media", "storage"]))
        else:
            query = query.filter(func.lower(AuditLog.target_type) == ttype_norm)
    if channel:
        ch_norm = channel.strip().lower()
        if ch_norm == "scheduler":
            query = query.filter(func.lower(AuditLog.channel).in_(["scheduler", "system_task"]))
        else:
            query = query.filter(func.lower(AuditLog.channel) == ch_norm)
    if date_from:
        try:
            dt_from = parse_iso_to_naive_utc(date_from)
            if dt_from is not None:
                query = query.filter(AuditLog.timestamp >= dt_from)
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid date_from ISO timestamp")
    if date_to:
        try:
            dt_to = parse_iso_to_naive_utc(date_to)
            if dt_to is not None:
                query = query.filter(AuditLog.timestamp <= dt_to)
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid date_to ISO timestamp")
    if search:
        search_filter = f"%{search.strip()}%"
        query = query.filter(
            (AuditLog.target_name.ilike(search_filter))
            | (AuditLog.username.ilike(search_filter))
            | (AuditLog.changes.ilike(search_filter))
            | (AuditLog.details.ilike(search_filter))
            | (AuditLog.action.ilike(search_filter))
        )

    total = query.count()
    entries = query.order_by(AuditLog.id.desc()).offset(offset).limit(limit).all()

    serialized = []
    for e in entries:
        raw_dict = {
            "id": e.id,
            "timestamp": e.timestamp.isoformat() + "Z" if e.timestamp else None,
            "channel": e.channel,
            "username": e.username,
            "ip_address": e.ip_address,
            "action": e.action,
            "target_type": e.target_type,
            "target_id": e.target_id,
            "target_name": e.target_name,
            "changes": e.changes,
            "details": e.details,
        }
        eff_lvl = _resolve_audit_entry_level(e, scope)
        serialized.append(sanitize_audit_entry_dict(raw_dict, ctx, effective_level=eff_lvl))

    return {
        "total": total,
        "logs": serialized,
        "available_actions": available_actions,
        "can_download": bool(ctx.is_owner or ctx.has_domain("settings", "manage")),
    }


@app.get("/api/audit-logs/download")
def download_audit_logs(request: Request):
    ctx = AuthzContext.from_request(request)
    if not (ctx.is_owner or ctx.has_domain("settings", "manage")):
        raise HTTPException(status_code=403, detail="Settings 'manage' permission required")
    log_path = audit_logger.get_log_path()
    if not os.path.exists(log_path):
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        with open(log_path, "w", encoding="utf-8") as f:
            f.write("")
    return FileResponse(
        log_path,
        media_type="text/plain; charset=utf-8",
        filename="audit.log",
    )


@app.get("/api/system/daemon-logs")
def get_system_daemon_logs(
    request: Request,
    tail: int = Query(400, ge=10, le=2000),
    level: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
):
    ctx = AuthzContext.from_request(request)
    if not ctx.is_local_owner:
        raise HTTPException(status_code=403, detail="Local owner session required to access raw daemon logs")
    try:
        from core.daemon_log_reader import read_daemon_logs
    except ImportError:
        from backend.core.daemon_log_reader import read_daemon_logs
    return read_daemon_logs(tail=tail, level=level, search=search)


@app.get("/api/system/daemon-logs/download")
def download_system_daemon_logs(request: Request):
    ctx = AuthzContext.from_request(request)
    if not ctx.is_local_owner:
        raise HTTPException(status_code=403, detail="Local owner session required to access raw daemon logs")
    try:
        from core.daemon_log_reader import get_daemon_log_export
    except ImportError:
        from backend.core.daemon_log_reader import get_daemon_log_export
    file_path, ring_text = get_daemon_log_export()
    if file_path and os.path.isfile(file_path):
        return FileResponse(
            file_path,
            media_type="text/plain; charset=utf-8",
            filename=os.path.basename(file_path) or "ffmpeg-gui-daemon.log",
        )
    return PlainTextResponse(
        ring_text or "",
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="ffmpeg-gui-daemon.log"'},
    )


@app.get("/api/services/{service_id}/preview")
async def get_service_preview(service_id: int, request: Request, db: Session = Depends(get_db)):
    media_proc = db.query(MediaProcess).get(service_id)
    if not media_proc:
        raise HTTPException(status_code=404, detail="Service not found")
    is_running = media_proc.status == 'running'
    input_config = media_proc.config.get("input_config", {}) if media_proc.config else {}

    # Single snapshot fallback for legacy CloudHub proxies (without http_stream) or explicit snapshot queries
    is_legacy_cloudhub = (
        request.headers.get("x-authenticated-channel") == "cloudhub"
        and request.headers.get("x-cloudhub-stream") != "1"
    )
    if is_legacy_cloudhub or request.query_params.get("snapshot"):
        img = preview_manager.get_snapshot(media_proc.id, is_task=False)
        if img:
            return Response(content=img, media_type="image/jpeg", headers={"Cache-Control": "no-cache, no-store, must-revalidate"})
        return Response(status_code=204)

    return StreamingResponse(
        preview_manager.get_mjpeg_stream(media_proc.id, input_config, is_running),
        media_type="multipart/x-mixed-replace; boundary=ffmpeg"
    )

@app.get("/api/services/{service_id}/pipewire/nodes")
async def get_pipewire_service_nodes(
    service_id: int,
    user: str = Depends(verify_token),
    db: Session = Depends(get_db)
):
    svc = db.get(MediaProcess, service_id)
    if not svc:
        raise HTTPException(status_code=404, detail="Service not found")
    if svc.service_type != "pipewire_hub":
        raise HTTPException(status_code=400, detail="Service is not a PipeWire Hub")
    return await process_manager.get_pipewire_telemetry(service_id)

@app.get("/api/services/{service_id}/pipewire/matrix")
async def get_pipewire_service_matrix(
    service_id: int,
    user: str = Depends(verify_token),
    db: Session = Depends(get_db)
):
    svc = db.get(MediaProcess, service_id)
    if not svc:
        raise HTTPException(status_code=404, detail="Service not found")
    if svc.service_type != "pipewire_hub":
        raise HTTPException(status_code=400, detail="Service is not a PipeWire Hub")
    sup = process_manager.get_or_create_pipewire_supervisor(service_id)
    if not sup:
        return {
            "hub_id": service_id,
            "running": False,
            "desired_links_count": 0,
            "active_links_count": 0,
            "pending_links_count": 0,
            "routes": []
        }
    return sup.get_matrix_status()

@app.post("/api/services/{service_id}/pipewire/matrix/reconcile")
async def trigger_pipewire_service_matrix_reconcile(
    service_id: int,
    user: str = Depends(verify_token),
    db: Session = Depends(get_db)
):
    svc = db.get(MediaProcess, service_id)
    if not svc:
        raise HTTPException(status_code=404, detail="Service not found")
    if svc.service_type != "pipewire_hub":
        raise HTTPException(status_code=400, detail="Service is not a PipeWire Hub")
    process_manager.notify_pipewire_matrix_change(service_id)
    return {"status": "reconciling", "hub_id": service_id}

@app.get("/api/services/{service_id}/dependencies")
def list_service_dependencies(service_id: int, db: Session = Depends(get_db)):
    from database.models import ServiceDependency
    deps = db.query(ServiceDependency).filter(
        ServiceDependency.consumer_type == 'service',
        ServiceDependency.consumer_id == service_id
    ).all()
    return [
        {
            "id": d.id,
            "provider_service_id": d.provider_service_id,
            "is_auto_managed": d.is_auto_managed,
            "provider_name": d.provider_service.name if d.provider_service else "Unknown"
        } for d in deps
    ]

@app.post("/api/services/{service_id}/dependencies")
def add_service_dependency(
    service_id: int, 
    provider_service_id: int = Body(..., embed=True),
    is_auto_managed: bool = Body(True, embed=True),
    db: Session = Depends(get_db)
):
    from database.models import ServiceDependency
    consumer = db.query(MediaProcess).get(service_id)
    provider = db.query(MediaProcess).get(provider_service_id)
    if not consumer or not provider:
        raise HTTPException(status_code=404, detail="Consumer or provider service not found")
        
    exists = db.query(ServiceDependency).filter(
        ServiceDependency.consumer_type == 'service',
        ServiceDependency.consumer_id == service_id,
        ServiceDependency.provider_service_id == provider_service_id
    ).first()
    if exists:
        return exists

    dep = ServiceDependency(
        consumer_type='service',
        consumer_id=service_id,
        provider_service_id=provider_service_id,
        is_auto_managed=is_auto_managed
    )
    db.add(dep)
    db.commit()
    db.refresh(dep)
    return dep

@app.delete("/api/services/{service_id}/dependencies/{provider_service_id}")
def remove_service_dependency(service_id: int, provider_service_id: int, db: Session = Depends(get_db)):
    from database.models import ServiceDependency
    dep = db.query(ServiceDependency).filter(
        ServiceDependency.consumer_type == 'service',
        ServiceDependency.consumer_id == service_id,
        ServiceDependency.provider_service_id == provider_service_id
    ).first()
    if not dep:
        raise HTTPException(status_code=404, detail="Dependency not found")
    db.delete(dep)
    db.commit()
    return {"detail": "Dependency removed"}


@app.get("/api/dependencies/providers")
def list_available_dependency_providers(db: Session = Depends(get_db)):
    """List auxiliary services that can act as stream routing or protocol hubs (MediaMTX, Icecast) or virtual desktops."""
    providers = db.query(MediaProcess).filter(
        MediaProcess.service_type.in_(["mediamtx_hub", "icecast_server", "desktop", "pipewire_hub"])
    ).all()
    
    result = []
    from database.models import SoftwareBuild
    from core.builders.ffmpeg_builder import FFmpegCommandBuilder
    for p in providers:
        cfg = p.config or {}
        prov_cfg = dict(cfg.get("icecast_config") or cfg.get("mediamtx_config") or cfg.get("desktop_config") or cfg.get("pipewire_config") or cfg)
        is_legacy = False
        software_version = None
        if p.service_type == "icecast_server":
            build_id = cfg.get("software_build_id") or cfg.get("ffmpeg_build_id") or getattr(p, 'ffmpeg_build_id', None)
            build = None
            if build_id:
                build = db.query(SoftwareBuild).get(build_id)
            if not build:
                build = db.query(SoftwareBuild).filter(
                    SoftwareBuild.software_type == 'icecast2',
                    SoftwareBuild.status == 'ready',
                    SoftwareBuild.is_default == True
                ).first() or db.query(SoftwareBuild).filter(
                    SoftwareBuild.software_type == 'icecast2',
                    SoftwareBuild.status == 'ready'
                ).first()
            if build:
                software_version = build.version_tag or build.name
                is_legacy = FFmpegCommandBuilder._is_legacy_icecast(software_version)
            if not is_legacy:
                is_legacy = FFmpegCommandBuilder._is_legacy_icecast(p.name or '') or FFmpegCommandBuilder._is_legacy_icecast(p.alias or '')
            prov_cfg["is_legacy"] = is_legacy
            prov_cfg["software_version"] = software_version

        result.append({
            "id": p.id,
            "name": p.name,
            "alias": p.alias,
            "service_type": p.service_type,
            "status": p.status,
            "config": prov_cfg,
            "is_legacy": is_legacy,
            "software_version": software_version
        })
    return result


@app.get("/tasks/executions/{execution_id}/preview")
async def get_task_preview(execution_id: int, request: Request, db: Session = Depends(get_db)):
    execution = db.query(TaskExecution).get(execution_id)
    if not execution:
        raise HTTPException(status_code=404, detail="Execution not found")

    is_running = execution.status == 'running'
    input_config = execution.task.input_config if execution.task else {}

    # Single snapshot fallback for legacy CloudHub proxies (without http_stream) or explicit snapshot queries
    is_legacy_cloudhub = (
        request.headers.get("x-authenticated-channel") == "cloudhub"
        and request.headers.get("x-cloudhub-stream") != "1"
    )
    if is_legacy_cloudhub or request.query_params.get("snapshot"):
        img = preview_manager.get_snapshot(execution.id, is_task=True)
        if img:
            return Response(content=img, media_type="image/jpeg", headers={"Cache-Control": "no-cache, no-store, must-revalidate"})
        return Response(status_code=204)

    return StreamingResponse(
        preview_manager.get_mjpeg_stream(execution.id, input_config, is_running, is_task=True),
        media_type="multipart/x-mixed-replace; boundary=ffmpeg"
    )


# ── Serialization helpers ─────────────────────────────────────────

def _get_active_forge_schedule_map(db: Session, builds: Optional[list] = None) -> dict[int, dict]:
    """Map build_id -> earliest active scheduled forge_build task summary."""
    from core.forge_executor import build_needs_recompile

    tasks = (
        db.query(ScheduledTask)
        .filter(
            ScheduledTask.is_active == True,
            ScheduledTask.schedule_type.in_(["one_shot", "recurring"]),
            ScheduledTask.command == "system://forge_build",
        )
        .order_by(ScheduledTask.next_run.asc())
        .all()
    )
    if not tasks:
        return {}

    target_builds = builds if builds is not None else db.query(FfmpegBuild).all()
    schedule_map: dict[int, dict] = {}
    for task in tasks:
        in_cfg = task.input_config or {}
        t_mode = in_cfg.get("target_mode") or ("all_pending" if not in_cfg.get("build_ids") else "selected")
        entry = {
            "task_id": task.id,
            "task_name": task.name,
            "next_run": format_utc_iso(task.next_run),
            "schedule_type": task.schedule_type,
            "max_jobs": in_cfg.get("max_jobs"),
        }
        if t_mode == "all_pending":
            for b in target_builds:
                if (getattr(b, "source_type", "compiled") or "compiled") != "compiled":
                    continue
                needs, _, _ = build_needs_recompile(b)
                if needs and b.id not in schedule_map:
                    schedule_map[b.id] = entry
        else:
            for raw_bid in (in_cfg.get("build_ids") or []):
                try:
                    bid = int(raw_bid)
                except (TypeError, ValueError):
                    continue
                if bid not in schedule_map:
                    schedule_map[bid] = entry
    return schedule_map


def _serialize_build(build: FfmpegBuild, scheduled_forge_tasks: Optional[dict[int, dict]] = None) -> dict:
    """Convert a FfmpegBuild ORM object to a JSON-safe dict."""
    from core.forge_executor import build_needs_recompile, compute_is_outdated
    from core.forge_revisions import build_recipe_snapshot, compute_recipe_diff, is_revision_path_valid

    disk_mb = build.disk_usage_mb
    if (disk_mb is None or disk_mb == 0) and build.status == 'ready':
        storage_path = build.storage.path if build.storage else None
        disk_mb = build_manager.get_disk_usage(build.id, builds_root=storage_path)

    stype = build.software_type or "ffmpeg"
    is_outdated, recipe_version = compute_is_outdated(build, stype)
    source_type = getattr(build, "source_type", "compiled") or "compiled"
    needs_recompile, pending_changes, compiled_snapshot = build_needs_recompile(build, stype=stype)
    current_snapshot = build_recipe_snapshot(
        build.version_tag,
        build.build_options,
        build.sdk_paths,
        stype,
    )

    prev_rev = getattr(build, "previous_revision", None)
    can_rollback = is_revision_path_valid(prev_rev)
    supports_zmq = False
    if stype in ("", "ffmpeg") and build.status == "ready":
        try:
            from core.zmq_controller import probe_ffmpeg_zmq_support
        except ImportError:
            from backend.core.zmq_controller import probe_ffmpeg_zmq_support
        cand_bin = (
            getattr(build, "binary_path", None)
            or getattr(build, "ffmpeg_binary", None)
            or getattr(build, "system_path", None)
        )
        if cand_bin:
            supports_zmq = bool(probe_ffmpeg_zmq_support(cand_bin).get("supported"))
    rollback_info = None
    if can_rollback:
        prev_snap = prev_rev.get("snapshot") or build_recipe_snapshot(
            prev_rev.get("version_tag"),
            prev_rev.get("raw_build_options"),
            prev_rev.get("raw_sdk_paths"),
            stype,
        )
        rollback_info = {
            "version_tag": prev_rev.get("version_tag"),
            "built_at": prev_rev.get("built_at"),
            "snapshot": prev_snap,
            "diff_from_current": compute_recipe_diff(
                compiled_snapshot or current_snapshot,
                prev_snap,
                stype,
            ),
        }

    return {
        "id": build.id,
        "name": build.name,
        "ffmpeg_version": build.ffmpeg_version,
        "srt_version": build.srt_version,
        "build_options": build.build_options,
        "sdk_paths": build.sdk_paths,
        "install_path": build.install_path,
        "ffmpeg_binary": build.ffmpeg_binary,
        "ffprobe_binary": build.ffprobe_binary,
        "status": build.status,
        "is_default": build.is_default,
        "sources_cleaned": build.sources_cleaned,
        "auto_clean": build.auto_clean,
        "disk_usage_mb": disk_mb,
        "build_log_summary": build.build_log_summary,
        "ffmpeg_version_output": build.ffmpeg_version_output,
        "created_at": build.created_at.isoformat() if build.created_at else None,
        "built_at": build.built_at.isoformat() if build.built_at else None,
        "storage_id": build.storage_id,
        "software_type": stype,
        "source_type": source_type,
        "system_path": getattr(build, "system_path", None),
        "is_managed": getattr(build, "is_managed", True),
        "version_tag": build.version_tag,
        "binary_path": build.binary_path,
        "version_output": build.version_output,
        "recipe_version": recipe_version,
        "is_outdated": is_outdated,
        "compiled_snapshot": compiled_snapshot,
        "pending_changes": pending_changes,
        "needs_recompile": needs_recompile,
        "can_rollback": can_rollback,
        "rollback_info": rollback_info,
        "last_compile_error": getattr(build, "last_compile_error", None),
        "scheduled_build": (scheduled_forge_tasks or {}).get(build.id),
        "supports_zmq": supports_zmq,
        "ha_enabled": bool(getattr(build, "ha_enabled", False)),
        "ha_build_uuid": getattr(build, "ha_build_uuid", None),
        "ha_revision": int(getattr(build, "ha_revision", 0) or 0),
        "ha_sync_state": getattr(build, "ha_sync_state", "synced") or "synced",
        "ha_sync_error": getattr(build, "ha_sync_error", None),
    }


# ── Scheduled Tasks Pydantic Schemas ──────────────────────────────

class ScheduledTaskCreate(BaseModel):
    name: str
    is_active: Optional[bool] = True
    command: Optional[str] = None
    input_config: dict
    output_config: Optional[dict] = {}
    codec_config: Optional[dict] = {}
    filter_config: Optional[dict] = None
    ffmpeg_build_id: Optional[int] = None
    schedule_type: str
    schedule_cron: Optional[str] = None
    schedule_datetime: Optional[datetime.datetime] = None
    duration_type: Optional[str] = 'input_dependent'
    duration_seconds: Optional[int] = None
    duration_end_time: Optional[datetime.datetime] = None
    retry_policy: Optional[dict] = None
    alias: Optional[str] = None
    expected_revision: Optional[str] = None

    @validator('alias')
    def validate_alias(cls, v):
        if v is None:
            return v
        v = v.strip()
        if not v:
            return None
        if len(v) > 12:
            raise ValueError("Alias must be 12 characters or less")
        import re
        if not re.match(r"^[a-zA-Z0-9\s\-_]+$", v):
            raise ValueError("Alias must contain only alphanumeric characters, spaces, dashes, or underscores")
        return v

class ScheduledTaskUpdate(BaseModel):
    name: Optional[str] = None
    is_active: Optional[bool] = None
    command: Optional[str] = None
    input_config: Optional[dict] = None
    output_config: Optional[dict] = None
    codec_config: Optional[dict] = None
    filter_config: Optional[dict] = None
    ffmpeg_build_id: Optional[int] = None
    schedule_type: Optional[str] = None
    schedule_cron: Optional[str] = None
    schedule_datetime: Optional[datetime.datetime] = None
    duration_type: Optional[str] = None
    duration_seconds: Optional[int] = None
    duration_end_time: Optional[datetime.datetime] = None
    retry_policy: Optional[dict] = None
    alias: Optional[str] = None
    expected_revision: Optional[str] = None

    @validator('alias')
    def validate_alias(cls, v):
        if v is None:
            return v
        v = v.strip()
        if not v:
            return None
        if len(v) > 12:
            raise ValueError("Alias must be 12 characters or less")
        import re
        if not re.match(r"^[a-zA-Z0-9\s\-_]+$", v):
            raise ValueError("Alias must contain only alphanumeric characters, spaces, dashes, or underscores")
        return v


# ── Scheduled Tasks API Endpoints ─────────────────────────────────

def serialize_task_item(t: ScheduledTask, db: Session, deps_list: Optional[list] = None) -> dict:
    from database.models import ServiceDependency
    if deps_list is None:
        deps = db.query(ServiceDependency).filter(
            ServiceDependency.consumer_type == 'task',
            ServiceDependency.consumer_id == t.id
        ).all()
        deps_list = [{
            "provider_service_id": d.provider_service_id,
            "provider_name": d.provider_service.name if d.provider_service else f"Service #{d.provider_service_id}",
            "is_auto_managed": d.is_auto_managed
        } for d in deps]

    peer_nodes = db.query(PeerRemoteNode).all()
    peer_nodes_map = {p.id: p for p in peer_nodes}
    fed_dep = get_federated_peer_dependency({"output_config": t.output_config, "input_config": t.input_config}, peer_nodes_map)
    if fed_dep:
        deps_list = list(deps_list) + [fed_dep]

    last_exec = db.query(TaskExecution).filter(TaskExecution.task_id == t.id).order_by(TaskExecution.id.desc()).first()
    return {
        "id": t.id,
        "name": t.name,
        "command": t.command,
        "is_active": t.is_active,
        "input_config": t.input_config,
        "output_config": t.output_config,
        "codec_config": t.codec_config,
        "filter_config": t.filter_config,
        "ffmpeg_build_id": t.ffmpeg_build_id,
        "schedule_type": t.schedule_type,
        "schedule_cron": t.schedule_cron,
        "schedule_datetime": format_utc_iso(t.schedule_datetime),
        "next_run": format_utc_iso(t.next_run),
        "duration_type": t.duration_type,
        "duration_seconds": t.duration_seconds,
        "duration_end_time": format_utc_iso(t.duration_end_time),
        "retry_policy": t.retry_policy,
        "allow_auto_start_deps": getattr(t, 'allow_auto_start_deps', True),
        "allow_auto_stop_deps": getattr(t, 'allow_auto_stop_deps', True),
        "dependencies": deps_list,
        "alias": t.alias,
        "is_system": t.is_system,
        "config_revision": compute_task_revision(t),
        "created_at": format_utc_iso(t.created_at),
        "updated_at": format_utc_iso(t.updated_at),
        "last_execution": {
            "id": last_exec.id,
            "status": last_exec.status,
            "pid": last_exec.pid,
            "started_at": format_utc_iso(last_exec.started_at),
            "stopped_at": format_utc_iso(last_exec.stopped_at),
            "exit_code": last_exec.exit_code,
            "error_message": last_exec.error_message,
            "cpu": last_exec.cpu_usage,
            "ram": last_exec.ram_usage,
            "fps": last_exec.fps,
            "bitrate": last_exec.bitrate,
            "speed": last_exec.speed,
            "retry_count": getattr(last_exec, 'retry_count', 0),
        } if last_exec else None
    }

@app.get("/tasks")
def list_tasks(request: Request = None, db: Session = Depends(get_db)):
    from database.models import ServiceDependency
    ctx = AuthzContext.from_request(request) if request is not None else AuthzContext.owner()
    tasks = db.query(ScheduledTask).all()

    all_deps = db.query(ServiceDependency).filter(ServiceDependency.consumer_type == 'task').all()
    deps_by_task = {}
    for d in all_deps:
        if d.consumer_id not in deps_by_task:
            deps_by_task[d.consumer_id] = []
        deps_by_task[d.consumer_id].append({
            "provider_service_id": d.provider_service_id,
            "provider_name": d.provider_service.name if d.provider_service else f"Service #{d.provider_service_id}",
            "is_auto_managed": d.is_auto_managed
        })

    items = []
    for t in tasks:
        t_lvl = ctx.task_level(t.id)
        if not ctx.is_owner and not has_min_level(t_lvl, "monitor"):
            continue
        item = serialize_task_item(t, db, deps_by_task.get(t.id, []))
        items.append(redact_task_dict(item, t_lvl) if not ctx.is_owner else {**item, "effective_level": "admin"})
    return items

def _validate_service_orchestrator_config(
    db: Session,
    ctx: AuthzContext,
    in_cfg: Dict[str, Any],
    *,
    require_selected_ids: bool = True,
) -> None:
    """Validate and normalize Service Orchestrator (start/stop/restart) config and RBAC."""
    action = str(in_cfg.get("action") or "restart").strip().lower()
    if action not in ("restart", "start", "stop"):
        raise HTTPException(status_code=400, detail="action must be 'start', 'stop', or 'restart'")
    in_cfg["action"] = action

    raw_tmode = in_cfg.get("target_mode")
    if action in ("start", "stop"):
        if raw_tmode and raw_tmode != "selected":
            raise HTTPException(status_code=400, detail=f"target_mode must be 'selected' when action is '{action}'")
        t_mode = "selected"
        in_cfg["target_mode"] = "selected"
    else:
        t_mode = raw_tmode or "selected"
        if t_mode not in ("selected", "all_pending_restart"):
            raise HTTPException(status_code=400, detail="target_mode must be 'selected' or 'all_pending_restart'")

    sids = in_cfg.get("service_ids")
    if t_mode == "selected":
        if require_selected_ids and (not sids or not isinstance(sids, list)):
            raise HTTPException(status_code=400, detail="service_ids must be a non-empty list of service IDs")
        if not ctx.is_owner and isinstance(sids, list):
            for raw_sid in sids:
                if not str(raw_sid).isdigit() or not has_min_level(ctx.service_level(db, int(raw_sid)), "operate"):
                    raise HTTPException(
                        status_code=403,
                        detail=f"Insufficient permissions to target service #{raw_sid} in service orchestrator task",
                    )
    elif not ctx.is_owner and not ctx.has_any_process_level(db, "operate"):
        raise HTTPException(
            status_code=403,
            detail="Insufficient permissions to schedule global service restarts",
        )


def _require_media_cleanup_task_access(db: Session, ctx: AuthzContext, task: ScheduledTask) -> None:
    """Enforce media:admin + _cloudhub confinement when CloudHub operators touch media_cleanup tasks."""
    if ctx.is_owner:
        return
    if not ctx.has_domain("media", "admin"):
        raise HTTPException(
            status_code=403,
            detail="Media 'admin' permission required to manage or trigger media cleanup tasks",
        )
    from core.media_manager import is_cloudhub_scoped_cleanup_task

    if not is_cloudhub_scoped_cleanup_task(db, task.input_config):
        raise HTTPException(
            status_code=403,
            detail="CloudHub operators cannot modify or trigger Owner-scoped media cleanup tasks",
        )


@app.post("/tasks")
def create_task(payload: ScheduledTaskCreate, request: Request, db: Session = Depends(get_db)):
    try:
        sched_dt = validate_schedule_year(
            normalize_to_naive_utc(payload.schedule_datetime),
            "schedule_datetime",
        )
        dur_end = validate_schedule_year(
            normalize_to_naive_utc(payload.duration_end_time),
            "duration_end_time",
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

    is_active_val = True if payload.schedule_type == 'manual' else (payload.is_active if payload.is_active is not None else True)

    # Validate cron / one_shot schedule and compute UTC next_run
    next_run = None
    if payload.schedule_type == 'recurring':
        if not payload.schedule_cron or not CronHelper.validate_cron(payload.schedule_cron):
            raise HTTPException(status_code=400, detail="A valid cron expression is required for recurring tasks")
        if is_active_val:
            next_run = CronHelper.get_next_run(payload.schedule_cron)
    elif payload.schedule_type == 'one_shot':
        if not sched_dt:
            raise HTTPException(status_code=400, detail="schedule_datetime is required for one_shot tasks")
        if is_active_val:
            next_run = sched_dt

    output_cfg = dict(payload.output_config) if payload.output_config else {}
    if output_cfg:
        sanitize_output_config_data(output_cfg)

    cmd_val = payload.command
    in_cfg = copy.deepcopy(payload.input_config) if payload.input_config is not None else {}
    filter_cfg_task = copy.deepcopy(payload.filter_config) if payload.filter_config is not None else None
    if cmd_val == "system://service_restart" or in_cfg.get("type") == "service_restart":
        cmd_val = "system://service_restart"
        ctx = AuthzContext.from_request(request)
        _validate_service_orchestrator_config(db, ctx, in_cfg, require_selected_ids=True)
    elif cmd_val == "system://media_cleanup" or in_cfg.get("type") == "media_cleanup":
        cmd_val = "system://media_cleanup"
        ctx = AuthzContext.from_request(request)
        from core.media_manager import validate_media_cleanup_config
        in_cfg = validate_media_cleanup_config(db, ctx, in_cfg)
    elif cmd_val == "system://forge_build" or in_cfg.get("type") == "forge_build":
        cmd_val = "system://forge_build"
        t_mode = in_cfg.get("target_mode") or ("all_pending" if not in_cfg.get("build_ids") else "selected")
        if t_mode not in ("selected", "all_pending"):
            raise HTTPException(status_code=400, detail="target_mode must be 'selected' or 'all_pending'")
        if t_mode == "selected":
            bids = in_cfg.get("build_ids")
            if not bids or not isinstance(bids, list):
                raise HTTPException(status_code=400, detail="build_ids must be a non-empty list when target_mode is 'selected'")
        ctx = AuthzContext.from_request(request)
        if not ctx.is_owner and not ctx.has_domain("forge", "operate"):
            raise HTTPException(
                status_code=403,
                detail="Insufficient permissions to schedule Forge builds",
            )
    else:
        ctx = AuthzContext.from_request(request)
        from core.media_manager import validate_and_sync_media_io_config
        validate_and_sync_media_io_config(db, ctx, in_cfg, output_cfg, filter_cfg_task)

    db_task = ScheduledTask(
        name=payload.name,
        command=cmd_val,
        is_active=is_active_val,
        input_config=in_cfg if payload.input_config is not None else None,
        output_config=output_cfg,
        codec_config=payload.codec_config or {},
        filter_config=filter_cfg_task,
        ffmpeg_build_id=payload.ffmpeg_build_id,
        schedule_type=payload.schedule_type,
        schedule_cron=payload.schedule_cron,
        schedule_datetime=sched_dt,
        next_run=next_run,
        duration_type=payload.duration_type,
        duration_seconds=payload.duration_seconds,
        duration_end_time=dur_end,
        retry_policy=payload.retry_policy,
        allow_auto_start_deps=payload.allow_auto_start_deps if hasattr(payload, 'allow_auto_start_deps') and payload.allow_auto_start_deps is not None else True,
        allow_auto_stop_deps=payload.allow_auto_stop_deps if hasattr(payload, 'allow_auto_stop_deps') and payload.allow_auto_stop_deps is not None else True,
        alias=payload.alias,
    )
    db.add(db_task)
    db.commit()

    if not db_task.command:
        from core.dependency_manager import dependency_manager
        dependency_manager.sync_auto_dependencies('task', db_task.id, db_task.input_config, db_task.output_config, db)
    db.refresh(db_task)
    actor_info = audit_logger.extract_actor_info(request)
    audit_logger.log(
        action="TASK_CREATE",
        target_type="task",
        target_id=db_task.id,
        target_name=db_task.name,
        channel=actor_info["channel"],
        username=actor_info["username"],
        ip_address=actor_info["ip_address"],
        details=f"Scheduled task '{db_task.name}' created (type: {db_task.schedule_type})",
    )
    return serialize_task_item(db_task, db)


@app.get("/tasks/export")
def export_tasks(db: Session = Depends(get_db)):
    tasks = db.query(ScheduledTask).all()
    exported = []
    for t in tasks:
        exported.append({
            "name": t.name,
            "command": t.command,
            "is_active": t.is_active,
            "input_config": t.input_config,
            "output_config": t.output_config,
            "codec_config": t.codec_config,
            "filter_config": t.filter_config,
            "ffmpeg_build_id": t.ffmpeg_build_id,
            "schedule_type": t.schedule_type,
            "schedule_cron": t.schedule_cron,
            "schedule_datetime": format_utc_iso(t.schedule_datetime),
            "duration_type": t.duration_type,
            "duration_seconds": t.duration_seconds,
            "duration_end_time": format_utc_iso(t.duration_end_time),
            "retry_policy": t.retry_policy,
            "alias": t.alias,
            "allow_auto_start_deps": getattr(t, "allow_auto_start_deps", True),
            "allow_auto_stop_deps": getattr(t, "allow_auto_stop_deps", True),
        })
    return {
        "version": 2,
        "exported_at": format_utc_iso(datetime.datetime.utcnow()),
        "tasks": exported
    }

@app.get("/tasks/{task_id}/export")
def export_single_task(task_id: int, db: Session = Depends(get_db)):
    t = db.query(ScheduledTask).get(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="Task not found")
        
    return {
        "version": 2,
        "exported_at": format_utc_iso(datetime.datetime.utcnow()),
        "task": {
            "name": t.name,
            "command": t.command,
            "is_active": t.is_active,
            "input_config": t.input_config,
            "output_config": t.output_config,
            "codec_config": t.codec_config,
            "filter_config": t.filter_config,
            "ffmpeg_build_id": t.ffmpeg_build_id,
            "schedule_type": t.schedule_type,
            "schedule_cron": t.schedule_cron,
            "schedule_datetime": format_utc_iso(t.schedule_datetime),
            "duration_type": t.duration_type,
            "duration_seconds": t.duration_seconds,
            "duration_end_time": format_utc_iso(t.duration_end_time),
            "retry_policy": t.retry_policy,
            "alias": t.alias,
            "allow_auto_start_deps": getattr(t, "allow_auto_start_deps", True),
            "allow_auto_stop_deps": getattr(t, "allow_auto_stop_deps", True),
        }
    }

def _serialize_service(p) -> dict:
    return {
        "id": p.id,
        "name": p.name,
        "alias": p.alias,
        "type": p.type,
        "service_type": getattr(p, "service_type", "ffmpeg_stream") or "ffmpeg_stream",
        "config": p.config or {},
        "status": p.status,
        "pid": p.pid,
        "cpu": p.cpu_usage,
        "ram": p.ram_usage,
        "bitrate": p.bitrate,
        "fps": p.fps,
        "speed": p.speed,
        "ffmpeg_build_id": p.ffmpeg_build_id,
        "input_config": p.input_config,
        "output_config": p.output_config,
        "codec_config": p.codec_config,
        "filter_config": p.filter_config,
        "auto_start": p.auto_start,
        "startup_order": getattr(p, 'startup_order', 1) or 1,
        "startup_delay": getattr(p, 'startup_delay', 0) or 0,
        "watchdog_enabled": p.watchdog_enabled,
        "watchdog_retries": p.watchdog_retries,
        "watchdog_circuit_breaker": getattr(p, 'watchdog_circuit_breaker', True),
        "watchdog_min_speed": p.watchdog_min_speed,
        "watchdog_min_speed_duration": p.watchdog_min_speed_duration,
        "watchdog_max_memory_mb": p.watchdog_max_memory_mb,
        "watchdog_max_memory_duration": p.watchdog_max_memory_duration,
        "pending_changes": p.pending_changes,
        "pending_change_mode": p.pending_change_mode,
        "notification_mute": parse_service_notification_mute(p.config),
        "last_start": p.last_start.isoformat() + "Z" if p.last_start else None,
        "last_stop": p.last_stop.isoformat() + "Z" if p.last_stop else None,
        "restart_count": p.restart_count,
        "network_timeout": p.network_timeout,
        "debug_mode": p.debug_mode,
        "log_storage_id": p.log_storage_id,
        "is_shared_with_peers": getattr(p, 'is_shared_with_peers', False),
        "allow_peer_lease": getattr(p, 'allow_peer_lease', False),
        "signal_watchdog": (p.config or {}).get("signal_watchdog") or {},
        "fallback_input": (p.config or {}).get("fallback_input"),
        **_get_runtime_watchdog_payload(p.id),
        "log_file_path": process_manager.get_process_log_path(p.id),
    }

@app.post("/tasks/{task_id}/clone-as-service")
def clone_task_as_service(task_id: int, db: Session = Depends(get_db)):
    db_task = db.query(ScheduledTask).get(task_id)
    if not db_task:
        raise HTTPException(status_code=404, detail="Task not found")
    if db_task.command == "system://service_restart" or (db_task.input_config and db_task.input_config.get("type") == "service_restart"):
        raise HTTPException(status_code=400, detail="Service maintenance tasks cannot be cloned as an FFmpeg service")
    if db_task.command == "system://media_cleanup" or (db_task.input_config and db_task.input_config.get("type") == "media_cleanup"):
        raise HTTPException(status_code=400, detail="Media cleanup tasks cannot be cloned as an FFmpeg service")
    if db_task.command == "system://forge_build" or (db_task.input_config and db_task.input_config.get("type") == "forge_build"):
        raise HTTPException(status_code=400, detail="Forge scheduled build tasks cannot be cloned as an FFmpeg service")

    new_proc_name = f"Copy of {db_task.name}"
    
    input_cfg = copy.deepcopy(db_task.input_config or {})
    output_cfg = copy.deepcopy(db_task.output_config or {})
    codec_cfg = copy.deepcopy(db_task.codec_config or {})
    filter_cfg = copy.deepcopy(db_task.filter_config or {})

    # Ensure realtime flag for file inputs when cloned as a service
    for input_key, input_val in input_cfg.items():
        if isinstance(input_val, dict) and input_val.get('type') == 'file':
            input_val['re'] = True

    new_proc = MediaProcess(
        name=new_proc_name,
        type="service",
        status="stopped",
        auto_start=False,
        restart_count=0,
        ffmpeg_build_id=db_task.ffmpeg_build_id,
        input_config=input_cfg,
        output_config=output_cfg,
        codec_config=codec_cfg,
        filter_config=filter_cfg,
        watchdog_enabled=True,
        watchdog_retries=3,
        watchdog_min_speed=0.85,
        watchdog_min_speed_duration=30,
        watchdog_max_memory_mb=None,
        watchdog_max_memory_duration=30
    )
    db.add(new_proc)
    db.commit()
    db.refresh(new_proc)
    return _serialize_service(new_proc)

@app.post("/tasks/preview-cmd")
def preview_task_command(payload: ScheduledTaskCreate, db: Session = Depends(get_db)):
    db_task = ScheduledTask(
        name=payload.name,
        input_config=payload.input_config,
        output_config=payload.output_config,
        codec_config=payload.codec_config,
        filter_config=payload.filter_config,
        ffmpeg_build_id=payload.ffmpeg_build_id,
        duration_type=payload.duration_type,
        duration_seconds=payload.duration_seconds,
        duration_end_time=normalize_to_naive_utc(payload.duration_end_time),
    )
    limit_sec = None
    if db_task.duration_type == 'timer':
        limit_sec = db_task.duration_seconds
    elif db_task.duration_type == 'end_time' and db_task.duration_end_time:
        now = datetime.datetime.utcnow()
        diff = (db_task.duration_end_time - now).total_seconds()
        limit_sec = max(1, int(diff))

    ffmpeg_bin = task_manager._detect_ffmpeg()
    if db_task.ffmpeg_build_id:
        build = db.query(FfmpegBuild).get(db_task.ffmpeg_build_id)
        if build and build.ffmpeg_binary and os.path.exists(build.ffmpeg_binary):
            ffmpeg_bin = build.ffmpeg_binary
            
    cmd = task_manager._build_ffmpeg_cmd(db_task, ffmpeg_bin, limit_sec)
    return {"command": shlex.join(cmd)}

@app.post("/tasks/import")
def import_tasks(payload: dict, request: Request = None, db: Session = Depends(get_db)):
    version = payload.get("version", 2)
    tasks_data = payload.get("tasks", [])
    if not tasks_data:
        if "task" in payload:
            tasks_data = [payload["task"]]
        elif "profile" in payload:
            tasks_data = [payload["profile"]]
            
    imported = []
    for td in tasks_data:
        try:
            sched_dt = validate_schedule_year(
                parse_iso_to_naive_utc(td.get("schedule_datetime")),
                "schedule_datetime",
            )
            dur_end = validate_schedule_year(
                parse_iso_to_naive_utc(td.get("duration_end_time")),
                "duration_end_time",
            )
        except ValueError as ve:
            raise HTTPException(status_code=400, detail=str(ve))

        next_run = None
        stype = td.get("schedule_type", "manual")
        if stype == "recurring" and td.get("schedule_cron"):
            next_run = CronHelper.get_next_run(td["schedule_cron"])
        elif stype == "one_shot" and sched_dt:
            next_run = sched_dt

        build_id = td.get("ffmpeg_build_id")
        if build_id:
            from database.models import SoftwareBuild
            b_exists = db.query(SoftwareBuild).filter(SoftwareBuild.id == build_id, SoftwareBuild.software_type == "ffmpeg").first()
            if not b_exists:
                def_b = db.query(SoftwareBuild).filter(SoftwareBuild.software_type == "ffmpeg", SoftwareBuild.status == "ready", SoftwareBuild.is_default == True).first() or db.query(SoftwareBuild).filter(SoftwareBuild.software_type == "ffmpeg", SoftwareBuild.status == "ready").first()
                build_id = def_b.id if def_b else None

        cmd = td.get("command")
        if cmd == "system://service_restart" or (td.get("input_config") and td.get("input_config").get("type") == "service_restart"):
            cmd = "system://service_restart"
            sanitized_input = copy.deepcopy(td.get("input_config", {}))
            ctx = AuthzContext.from_request(request) if request is not None else AuthzContext.owner()
            _validate_service_orchestrator_config(db, ctx, sanitized_input, require_selected_ids=True)
            sanitized_output = td.get("output_config", {})
        elif cmd == "system://media_cleanup" or (td.get("input_config") and td.get("input_config").get("type") == "media_cleanup"):
            cmd = "system://media_cleanup"
            ctx = AuthzContext.from_request(request) if request is not None else AuthzContext.owner()
            from core.media_manager import validate_media_cleanup_config
            sanitized_input = validate_media_cleanup_config(db, ctx, td.get("input_config", {}))
            sanitized_output = td.get("output_config", {})
        elif cmd == "system://forge_build" or (td.get("input_config") and td.get("input_config").get("type") == "forge_build"):
            cmd = "system://forge_build"
            sanitized_input = td.get("input_config", {})
            sanitized_output = td.get("output_config", {})
        else:
            sanitized_cfg = migrate_and_validate_profile({
                "input_config": td.get("input_config", {}),
                "output_config": td.get("output_config", {})
            }, db)
            sanitized_input = sanitized_cfg.get("input_config", {})
            sanitized_output = sanitized_cfg.get("output_config", {})

        db_task = ScheduledTask(
            name=f"Imported: {td.get('name', 'Untitled')}",
            is_system=False,
            command=cmd,
            is_active=td.get("is_active", False),
            input_config=sanitized_input,
            output_config=sanitized_output,
            codec_config=td.get("codec_config", {}),
            filter_config=td.get("filter_config"),
            ffmpeg_build_id=build_id,
            schedule_type=stype,
            schedule_cron=td.get("schedule_cron"),
            schedule_datetime=sched_dt,
            next_run=next_run,
            duration_type=td.get("duration_type", "input_dependent"),
            duration_seconds=td.get("duration_seconds"),
            duration_end_time=dur_end,
            retry_policy=td.get("retry_policy"),
            alias=td.get("alias"),
            allow_auto_start_deps=td.get("allow_auto_start_deps", True),
            allow_auto_stop_deps=td.get("allow_auto_stop_deps", True)
        )
        db.add(db_task)
        imported.append(db_task)
        
    db.commit()

    from core.dependency_manager import dependency_manager
    for db_task in imported:
        if not db_task.command:
            try:
                dependency_manager.sync_auto_dependencies('task', db_task.id, db_task.input_config, db_task.output_config, db)
            except Exception as e:
                logger.warning(f"Error syncing auto dependencies for imported task {db_task.id}: {e}")

    return {"status": "success", "count": len(imported)}

class ScheduleWindowPreviewRequest(BaseModel):
    schedule_cron: str
    service_ids: List[int] = []
    exclude_task_id: Optional[int] = None


@app.get("/tasks/cron-preview")
def preview_cron_schedule(expr: str = Query(..., description="Cron expression to evaluate in server local timezone")):
    return CronHelper.preview_next_run(expr)


@app.post("/tasks/service-orchestrator/window-preview")
def preview_service_orchestrator_window(req: ScheduleWindowPreviewRequest, db: Session = Depends(get_db)):
    from core.schedule_reconciler import preview_schedule_window

    query = db.query(ScheduledTask).filter(
        ScheduledTask.is_active == True,
        ScheduledTask.schedule_type == "recurring",
    )
    if req.exclude_task_id is not None:
        query = query.filter(ScheduledTask.id != req.exclude_task_id)
    candidate_tasks = query.all()
    return preview_schedule_window(req.schedule_cron, req.service_ids, candidate_tasks)

@app.get("/tasks/{task_id}")
def get_task(task_id: int, request: Request = None, db: Session = Depends(get_db)):
    task = db.query(ScheduledTask).get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    ctx = AuthzContext.from_request(request) if request is not None else AuthzContext.owner()
    t_lvl = ctx.task_level(task_id)

    executions = db.query(TaskExecution).filter(TaskExecution.task_id == task_id).order_by(TaskExecution.id.desc()).all()

    task_payload = {
        "id": task.id,
        "name": task.name,
        "command": task.command,
        "is_active": task.is_active,
        "input_config": task.input_config,
        "output_config": task.output_config,
        "codec_config": task.codec_config,
        "filter_config": task.filter_config,
        "ffmpeg_build_id": task.ffmpeg_build_id,
        "schedule_type": task.schedule_type,
        "schedule_cron": task.schedule_cron,
        "schedule_datetime": format_utc_iso(task.schedule_datetime),
        "next_run": format_utc_iso(task.next_run),
        "duration_type": task.duration_type,
        "duration_seconds": task.duration_seconds,
        "duration_end_time": format_utc_iso(task.duration_end_time),
        "retry_policy": task.retry_policy,
        "alias": task.alias,
        "created_at": format_utc_iso(task.created_at),
        "updated_at": format_utc_iso(task.updated_at),
    }
    if not ctx.is_owner:
        task_payload = redact_task_dict(task_payload, t_lvl)
    else:
        task_payload["effective_level"] = "admin"

    return {
        "task": task_payload,
        "executions": [
            {
                "id": ex.id,
                "status": ex.status,
                "pid": ex.pid,
                "started_at": format_utc_iso(ex.started_at),
                "stopped_at": format_utc_iso(ex.stopped_at),
                "cpu": ex.cpu_usage,
                "ram": ex.ram_usage,
                "bitrate": ex.bitrate,
                "fps": ex.fps,
                "speed": ex.speed,
                "exit_code": ex.exit_code,
                "error_message": ex.error_message,
                "retry_count": ex.retry_count
            } for ex in executions
        ]
    }

@app.put("/tasks/{task_id}")
def update_task(task_id: int, payload: ScheduledTaskUpdate, request: Request, db: Session = Depends(get_db)):
    task = db.query(ScheduledTask).get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.is_system:
        raise HTTPException(status_code=400, detail="Cannot edit system-defined tasks.")
    
    update_data = payload.dict(exclude_unset=True)
    expected_revision = update_data.pop("expected_revision", None)
    if expected_revision and expected_revision != compute_task_revision(task):
        raise HTTPException(
            status_code=409,
            detail="Conflict: this scheduled task was modified by another user or session. Close and reopen the form to load the latest version before saving.",
        )
    if 'output_config' in update_data and update_data['output_config']:
        sanitize_output_config_data(update_data['output_config'])

    # Validate service orchestrator / media cleanup / forge inputs if applicable
    effective_cmd = update_data.get('command', task.command)
    in_cfg = copy.deepcopy(update_data.get('input_config', task.input_config or {}))
    ctx = AuthzContext.from_request(request)
    is_task_admin = ctx.is_owner or has_min_level(ctx.task_level(task), "admin")
    old_is_restart = task.command == "system://service_restart" or (task.input_config or {}).get("type") == "service_restart"
    new_is_restart = effective_cmd == "system://service_restart" or (in_cfg or {}).get("type") == "service_restart"
    old_is_forge = task.command == "system://forge_build" or (task.input_config or {}).get("type") == "forge_build"
    new_is_forge = effective_cmd == "system://forge_build" or (in_cfg or {}).get("type") == "forge_build"
    old_is_media_cleanup = task.command == "system://media_cleanup" or (task.input_config or {}).get("type") == "media_cleanup"
    new_is_media_cleanup = effective_cmd == "system://media_cleanup" or (in_cfg or {}).get("type") == "media_cleanup"

    if old_is_media_cleanup:
        _require_media_cleanup_task_access(db, ctx, task)

    if not is_task_admin:
        if (
            old_is_restart != new_is_restart
            or old_is_forge != new_is_forge
            or old_is_media_cleanup != new_is_media_cleanup
        ):
            raise HTTPException(status_code=403, detail="Changing task type requires 'admin' permission")
        if not old_is_restart and not old_is_forge and not old_is_media_cleanup:
            eff_codec_cfg = update_data.get('codec_config', task.codec_config)
            if (
                is_video_stream_enabled(in_cfg, eff_codec_cfg) != is_video_stream_enabled(task.input_config, task.codec_config)
                or is_audio_stream_enabled(in_cfg, eff_codec_cfg) != is_audio_stream_enabled(task.input_config, task.codec_config)
            ):
                raise HTTPException(
                    status_code=403,
                    detail="Changing audio/video stream mode requires 'admin' permission",
                )
    if new_is_restart:
        _validate_service_orchestrator_config(
            db,
            ctx,
            in_cfg,
            require_selected_ids=('input_config' in update_data),
        )
        if 'input_config' in update_data:
            update_data['input_config'] = in_cfg
        if not task.command:
            task.command = "system://service_restart"
    elif new_is_media_cleanup:
        from core.media_manager import validate_media_cleanup_config
        normalized_cleanup_cfg = validate_media_cleanup_config(db, ctx, in_cfg)
        update_data['input_config'] = normalized_cleanup_cfg
        task.command = "system://media_cleanup"
    elif new_is_forge:
        t_mode = in_cfg.get("target_mode") or ("all_pending" if not in_cfg.get("build_ids") else "selected")
        if t_mode not in ("selected", "all_pending"):
            raise HTTPException(status_code=400, detail="target_mode must be 'selected' or 'all_pending'")
        if 'input_config' in update_data and t_mode == "selected":
            bids = in_cfg.get("build_ids")
            if not bids or not isinstance(bids, list):
                raise HTTPException(status_code=400, detail="build_ids must be a non-empty list when target_mode is 'selected'")
        if not ctx.is_owner and not ctx.has_domain("forge", "operate"):
            raise HTTPException(
                status_code=403,
                detail="Insufficient permissions to schedule Forge builds",
            )
        if not task.command:
            task.command = "system://forge_build"
    elif (not effective_cmd or not str(effective_cmd).startswith("system://")) and (
        'input_config' in update_data or 'output_config' in update_data or 'filter_config' in update_data
    ):
        eff_out_cfg = update_data.get('output_config', task.output_config)
        eff_flt_cfg = update_data.get('filter_config', task.filter_config)
        from core.media_manager import validate_and_sync_media_io_config
        validate_and_sync_media_io_config(db, ctx, in_cfg, eff_out_cfg, eff_flt_cfg)
        if 'input_config' in update_data:
            update_data['input_config'] = in_cfg
        if 'output_config' in update_data:
            update_data['output_config'] = eff_out_cfg
        if 'filter_config' in update_data:
            update_data['filter_config'] = eff_flt_cfg
    
    try:
        if 'schedule_datetime' in update_data:
            update_data['schedule_datetime'] = validate_schedule_year(
                normalize_to_naive_utc(update_data['schedule_datetime']),
                "schedule_datetime",
            )
        if 'duration_end_time' in update_data:
            update_data['duration_end_time'] = validate_schedule_year(
                normalize_to_naive_utc(update_data['duration_end_time']),
                "duration_end_time",
            )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

    sched_changed = ('schedule_type' in update_data or 
                     'schedule_cron' in update_data or 
                     'schedule_datetime' in update_data or
                     'is_active' in update_data)
    
    for k, v in update_data.items():
        setattr(task, k, v)
        
    if sched_changed:
        if task.schedule_type == 'manual':
            task.is_active = True
            task.next_run = None
        elif not task.is_active:
            task.next_run = None
        else:
            if task.schedule_type == 'recurring':
                if not task.schedule_cron or not CronHelper.validate_cron(task.schedule_cron):
                    raise HTTPException(status_code=400, detail="A valid cron expression is required for recurring tasks")
                task.next_run = CronHelper.get_next_run(task.schedule_cron)
            elif task.schedule_type == 'one_shot':
                if not task.schedule_datetime:
                    raise HTTPException(status_code=400, detail="schedule_datetime is required for one_shot tasks")
                task.next_run = task.schedule_datetime
            else:
                task.next_run = None

    db.commit()

    if not task.command:
        from core.dependency_manager import dependency_manager
        dependency_manager.sync_auto_dependencies('task', task.id, task.input_config, task.output_config, db)
    db.refresh(task)

    actor_info = audit_logger.extract_actor_info(request)
    audit_logger.log(
        action="TASK_UPDATE",
        target_type="task",
        target_id=task.id,
        target_name=task.name,
        channel=actor_info["channel"],
        username=actor_info["username"],
        ip_address=actor_info["ip_address"],
        changes=f"Updated keys: {', '.join(update_data.keys())}",
    )
    return serialize_task_item(task, db)

@app.delete("/tasks/{task_id}")
def delete_task(task_id: int, request: Request, db: Session = Depends(get_db)):
    task = db.query(ScheduledTask).get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.is_system:
        raise HTTPException(status_code=400, detail="Cannot delete system-defined tasks.")
    if task.command == "system://media_cleanup" or (task.input_config or {}).get("type") == "media_cleanup":
        _require_media_cleanup_task_access(db, AuthzContext.from_request(request), task)
    task_name = task.name
    db.delete(task)
    db.commit()

    actor_info = audit_logger.extract_actor_info(request)
    audit_logger.log(
        action="TASK_DELETE",
        target_type="task",
        target_id=task_id,
        target_name=task_name,
        channel=actor_info["channel"],
        username=actor_info["username"],
        ip_address=actor_info["ip_address"],
        details=f"Task '{task_name}' permanently deleted",
    )
    return {"status": "success", "message": f"Task {task_id} and its executions deleted."}

@app.delete("/tasks/{task_id}/executions")
def clear_task_executions(task_id: int, db: Session = Depends(get_db)):
    task = db.query(ScheduledTask).get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    
    executions = db.query(TaskExecution).filter(TaskExecution.task_id == task_id).all()
    count = len(executions)
    for exec_item in executions:
        db.delete(exec_item)
    db.commit()
    return {"status": "success", "message": f"Cleared {count} execution records for task {task_id}."}

@app.post("/tasks/{task_id}/trigger")
async def trigger_task(task_id: int, request: Request, db: Session = Depends(get_db)):
    task = db.query(ScheduledTask).get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.command == "system://media_cleanup" or (task.input_config or {}).get("type") == "media_cleanup":
        _require_media_cleanup_task_access(db, AuthzContext.from_request(request), task)
    
    execution = TaskExecution(
        task_id=task.id,
        status="pending",
        retry_count=0
    )
    db.add(execution)
    db.commit()
    db.refresh(execution)
    
    actor_info = audit_logger.extract_actor_info(request)
    audit_logger.log(
        action="TASK_TRIGGER",
        target_type="task",
        target_id=task.id,
        target_name=task.name,
        channel=actor_info["channel"],
        username=actor_info["username"],
        ip_address=actor_info["ip_address"],
        details=f"Task execution #{execution.id} triggered manually",
    )

    asyncio.create_task(task_manager.start_execution(execution.id))
    return {"status": "success", "execution_id": execution.id}

@app.post("/tasks/executions/{execution_id}/stop")
async def stop_task_execution(execution_id: int, request: Request, db: Session = Depends(get_db)):
    execution = db.query(TaskExecution).get(execution_id)
    if not execution:
        raise HTTPException(status_code=404, detail="Execution not found")
    
    await task_manager.stop_execution(execution_id, status="stopped", error_msg="Stopped manually by user")

    actor_info = audit_logger.extract_actor_info(request)
    audit_logger.log(
        action="TASK_STOP",
        target_type="task",
        target_id=execution.task_id,
        target_name=f"Execution #{execution_id}",
        channel=actor_info["channel"],
        username=actor_info["username"],
        ip_address=actor_info["ip_address"],
        details=f"Task execution #{execution_id} stopped manually",
    )
    return {"status": "success", "message": f"Execution {execution_id} stopped."}


@app.get("/tasks/executions/{execution_id}/logs")
def get_execution_logs(execution_id: int, db: Session = Depends(get_db)):
    logs = db.query(TaskExecutionLog).filter(TaskExecutionLog.execution_id == execution_id).order_by(TaskExecutionLog.id.asc()).all()
    return [
        {
            "id": l.id,
            "timestamp": format_utc_iso(l.timestamp),
            "level": l.level,
            "message": l.message
        } for l in logs
    ]

# ── Storage Settings API ──────────────────────────────────────────

def get_disk_stats(path: str) -> dict:
    from core.storage_probe import probe_storage_sync
    return probe_storage_sync(path, timeout=2.0, ensure_dir=False).to_disk_stats()

RESERVED_ROUTE_PREFIXES = {
    "api", "ws", "settings", "login", "builds", "processes", "tasks", 
    "sdks", "uploads", "system", "decklink", "magewell", "assets", 
    "previews", "docs", "redoc", "openapi.json"
}

_hls_routes_cache: Dict[str, str] = {}
_hls_routes_lock = threading.Lock()

def refresh_hls_routes_cache(db: Optional[Session] = None):
    """Refreshes in-memory cache of HLS route paths mapping to absolute directory paths."""
    global _hls_routes_cache
    close_db = False
    if db is None:
        db = SessionLocal()
        close_db = True
    try:
        storages = db.query(Storage).filter(Storage.type == "hls", Storage.route_path.isnot(None)).all()
        new_cache = {}
        for s in storages:
            if s.route_path and s.route_path.strip():
                norm_rp = "/" + s.route_path.strip().strip("/")
                new_cache[norm_rp] = os.path.abspath(s.path)
        with _hls_routes_lock:
            _hls_routes_cache = new_cache
        logger.debug(f"HLS routes cache refreshed: {list(_hls_routes_cache.keys())}")
    except Exception as e:
        logger.error(f"Error refreshing HLS routes cache: {e}")
    finally:
        if close_db:
            db.close()

def validate_and_normalize_route_path(
    route_path: Optional[str],
    storage_id: Optional[int] = None,
    db: Optional[Session] = None
) -> Optional[str]:
    """Validates and normalizes an HLS route path (/live -> /live)."""
    if not route_path or not route_path.strip():
        return None

    rp = route_path.strip()
    if not rp.startswith("/"):
        rp = "/" + rp
    rp = rp.rstrip("/")

    if not rp or rp == "/":
        raise HTTPException(status_code=400, detail="Route path cannot be root ('/').")

    if not re.match(r"^[a-zA-Z0-9_\-/]+$", rp):
        raise HTTPException(status_code=400, detail="Route path can only contain alphanumeric characters, slashes, dashes, and underscores.")

    first_segment = rp.lstrip("/").split("/")[0].lower()
    if first_segment in RESERVED_ROUTE_PREFIXES:
        raise HTTPException(status_code=400, detail=f"Route path prefix '/{first_segment}' is reserved for system routes.")

    if db:
        query = db.query(Storage).filter(Storage.route_path == rp)
        if storage_id is not None:
            query = query.filter(Storage.id != storage_id)
        existing = query.first()
        if existing:
            raise HTTPException(status_code=400, detail=f"Route path '{rp}' is already assigned to storage '{existing.name}'.")

    return rp

# Initialize HLS routes cache on module load
try:
    refresh_hls_routes_cache()
except Exception:
    pass

def _apply_storage_ha_fields(
    db: Session,
    storage_type: str,
    abs_path: str,
    is_ha_shared: bool,
    ha_storage_key: Optional[str],
    existing_id: Optional[int] = None,
) -> Tuple[bool, Optional[str], Optional[str]]:
    """Validate and resolve HA shared storage metadata + /proc/mounts fs_type."""
    from core.ha_parity import detect_mount_fs_type, validate_ha_storage_key

    fs_type, _ = detect_mount_fs_type(abs_path)
    if not is_ha_shared:
        return False, None, fs_type

    if storage_type != "media":
        raise HTTPException(
            status_code=400,
            detail="Only storages of type 'media' can be marked as HA shared.",
        )
    clean_key = validate_ha_storage_key(ha_storage_key)
    dup_q = db.query(Storage).filter(Storage.ha_storage_key == clean_key)
    if existing_id is not None:
        dup_q = dup_q.filter(Storage.id != existing_id)
    if dup_q.first():
        raise HTTPException(
            status_code=409,
            detail=f"HA storage key '{clean_key}' is already assigned to another storage.",
        )
    return True, clean_key, fs_type


@app.get("/settings/storages")
@app.get("/api/settings/storages")
def get_storages(db: Session = Depends(get_db)):
    from core.ha_parity import detect_mount_fs_type
    from core.storage_probe import probe_storage_sync

    storages = db.query(Storage).all()
    results = []
    for s in storages:
        probe = probe_storage_sync(s.path, timeout=2.0, ensure_dir=True)
        stats = probe.to_disk_stats()
        is_writable = probe.is_writable
        fs_type, is_shared_fs = detect_mount_fs_type(s.path)
        eff_fs_type = fs_type or getattr(s, "ha_storage_fs_type", None)
        verify_detail = None
        raw_detail = getattr(s, "ha_storage_verify_detail", None)
        if raw_detail:
            try:
                import json as _json
                verify_detail = _json.loads(raw_detail)
            except Exception:
                verify_detail = raw_detail
        results.append({
            "id": s.id,
            "name": s.name,
            "path": s.path,
            "type": s.type,
            "is_default": s.is_default,
            "route_path": s.route_path,
            "created_at": s.created_at.isoformat() if s.created_at else None,
            "total": stats["total"],
            "used": stats["used"],
            "free": stats["free"],
            "percent": stats["percent"],
            "stats": stats,
            "is_writable": is_writable,
            "is_ha_shared": bool(getattr(s, "is_ha_shared", False)),
            "ha_storage_key": getattr(s, "ha_storage_key", None),
            "ha_storage_fs_type": eff_fs_type,
            "is_shared_fs": is_shared_fs,
            "ha_storage_verified_at": s.ha_storage_verified_at.isoformat() + "Z" if getattr(s, "ha_storage_verified_at", None) else None,
            "ha_storage_verify_status": getattr(s, "ha_storage_verify_status", "unverified") or "unverified",
            "ha_storage_verify_detail": verify_detail,
        })
    return results

@app.post("/settings/storages")
@app.post("/api/settings/storages")
def create_storage(storage_in: StorageCreate, db: Session = Depends(get_db)):
    valid_types = {'build', 'media', 'hls', 'logs', 'sdk', 'preview'}
    if storage_in.type not in valid_types:
        raise HTTPException(status_code=400, detail="Invalid storage type. Must be one of build, media, hls, logs, sdk, preview.")
        
    abs_path = os.path.abspath(storage_in.path)
    
    if not os.path.exists(abs_path):
        try:
            os.makedirs(abs_path, exist_ok=True)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Failed to create storage path: {str(e)}")
            
    if not os.access(abs_path, os.R_OK | os.W_OK):
        raise HTTPException(status_code=400, detail="Storage path is not readable and writeable.")
        
    existing = db.query(Storage).filter(Storage.type == storage_in.type, Storage.path == abs_path).first()
    if existing:
        raise HTTPException(status_code=400, detail="A storage with the same type and path already exists.")

    norm_route_path = None
    if storage_in.route_path:
        if storage_in.type != "hls":
            raise HTTPException(status_code=400, detail="Route path is only supported for storages of type 'hls'.")
        norm_route_path = validate_and_normalize_route_path(storage_in.route_path, db=db)

    eff_ha_shared, eff_ha_key, eff_fs_type = _apply_storage_ha_fields(
        db,
        storage_in.type,
        abs_path,
        bool(storage_in.is_ha_shared),
        storage_in.ha_storage_key,
    )

    db_storage = Storage(
        name=storage_in.name,
        path=abs_path,
        type=storage_in.type,
        is_default=False,
        route_path=norm_route_path,
        is_ha_shared=eff_ha_shared,
        ha_storage_key=eff_ha_key,
        ha_storage_fs_type=eff_fs_type,
        ha_storage_verify_status="unverified",
    )
    db.add(db_storage)
    db.commit()
    db.refresh(db_storage)
    if db_storage.type == "media":
        try:
            from core.media_manager import ensure_storage_system_folders
            ensure_storage_system_folders(db, db_storage)
        except Exception as me:
            logger.warning(f"Could not provision media folders for new storage #{db_storage.id}: {me}")
    refresh_hls_routes_cache(db)
    db.refresh(db_storage)
    return db_storage

@app.put("/settings/storages/{id}")
@app.put("/api/settings/storages/{id}")
def update_storage(id: int, storage_in: StorageUpdate, db: Session = Depends(get_db)):
    db_storage = db.query(Storage).filter(Storage.id == id).first()
    if not db_storage:
        raise HTTPException(status_code=404, detail="Storage not found")

    new_abs_path = os.path.abspath(storage_in.path)
    path_changed = db_storage.path != new_abs_path

    # Allow toggling is_ha_shared / ha_storage_key even on default media storage, while blocking path/route edits on default storages
    if db_storage.is_default:
        if path_changed or (storage_in.name != db_storage.name) or (storage_in.route_path is not None and storage_in.route_path != db_storage.route_path):
            raise HTTPException(status_code=400, detail="Cannot edit a default storage")

    if path_changed:
        if not os.path.exists(new_abs_path):
            try:
                os.makedirs(new_abs_path, exist_ok=True)
            except Exception as e:
                raise HTTPException(status_code=400, detail=f"Failed to create storage path: {str(e)}")
                
        if not os.access(new_abs_path, os.R_OK | os.W_OK):
            raise HTTPException(status_code=400, detail="Storage path is not readable and writeable.")
            
        existing = db.query(Storage).filter(
            Storage.type == db_storage.type,
            Storage.path == new_abs_path,
            Storage.id != id
        ).first()
        if existing:
            raise HTTPException(status_code=400, detail="A storage with the same type and path already exists.")
            
        db_storage.path = new_abs_path

    if storage_in.route_path is not None:
        if db_storage.type != "hls" and storage_in.route_path.strip():
            raise HTTPException(status_code=400, detail="Route path is only supported for storages of type 'hls'.")
        db_storage.route_path = validate_and_normalize_route_path(storage_in.route_path, storage_id=id, db=db)

    next_ha_shared = (
        bool(storage_in.is_ha_shared)
        if storage_in.is_ha_shared is not None
        else bool(getattr(db_storage, "is_ha_shared", False))
    )
    next_ha_key = (
        storage_in.ha_storage_key
        if storage_in.ha_storage_key is not None
        else getattr(db_storage, "ha_storage_key", None)
    )
    prev_ha_shared = bool(getattr(db_storage, "is_ha_shared", False))
    prev_ha_key = getattr(db_storage, "ha_storage_key", None)
    eff_ha_shared, eff_ha_key, eff_fs_type = _apply_storage_ha_fields(
        db,
        db_storage.type,
        new_abs_path,
        next_ha_shared,
        next_ha_key,
        existing_id=id,
    )
    db_storage.is_ha_shared = eff_ha_shared
    db_storage.ha_storage_key = eff_ha_key
    db_storage.ha_storage_fs_type = eff_fs_type
    if path_changed or eff_ha_shared != prev_ha_shared or eff_ha_key != prev_ha_key:
        db_storage.ha_storage_verify_status = "unverified"
        db_storage.ha_storage_verified_at = None
        db_storage.ha_storage_verify_detail = None

    db_storage.name = storage_in.name
    db.commit()
    db.refresh(db_storage)
    if db_storage.type == "media":
        try:
            from core.media_manager import ensure_storage_system_folders
            ensure_storage_system_folders(db, db_storage)
        except Exception as me:
            logger.warning(f"Could not ensure media folders for storage #{db_storage.id}: {me}")
    refresh_hls_routes_cache(db)
    db.refresh(db_storage)
    return db_storage

@app.delete("/settings/storages/{id}")
@app.delete("/api/settings/storages/{id}")
def delete_storage(id: int, db: Session = Depends(get_db)):
    db_storage = db.query(Storage).filter(Storage.id == id).first()
    if not db_storage:
        raise HTTPException(status_code=404, detail="Storage not found")
        
    if db_storage.is_default:
        raise HTTPException(status_code=400, detail="Cannot delete default storages")
        
    in_use = db.query(FfmpegBuild).filter(FfmpegBuild.storage_id == id).first()
    if in_use:
        raise HTTPException(status_code=400, detail="Cannot delete storage: it is currently in use by build profile(s).")

    if db_storage.type == "media":
        from database.models import MediaAsset, MediaFolder
        recording_asset = (
            db.query(MediaAsset)
            .filter(MediaAsset.storage_id == id, MediaAsset.status.in_(("recording", "ingesting")))
            .first()
        )
        if recording_asset:
            raise HTTPException(status_code=409, detail="Cannot delete media storage while a file is recording or ingesting.")
        db.query(MediaAsset).filter(MediaAsset.storage_id == id).delete(synchronize_session=False)
        db.query(MediaFolder).filter(MediaFolder.storage_id == id).delete(synchronize_session=False)
        
    db.delete(db_storage)
    db.commit()
    refresh_hls_routes_cache(db)
    return {"status": "deleted", "id": id}

@app.post("/settings/storages/test")
@app.post("/api/settings/storages/test")
def test_storage_path(test_in: StorageTest, db: Session = Depends(get_db)):
    abs_path = os.path.abspath(test_in.path)
    
    if not os.path.exists(abs_path):
        try:
            os.makedirs(abs_path, exist_ok=True)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Failed to create storage path: {str(e)}")
            
    if not os.access(abs_path, os.R_OK | os.W_OK):
        raise HTTPException(status_code=400, detail="Storage path is not readable and writeable.")
        
    stats = get_disk_stats(abs_path)
    return {
        "path": abs_path,
        "valid": True,
        "total": stats["total"],
        "used": stats["used"],
        "free": stats["free"],
        "percent": stats["percent"],
        "stats": stats
    }

# ── SSL & Certificate Management API Endpoints ──
@app.get("/api/settings/ssl/status")
def get_ssl_status():
    from services.cert_manager import CertificateManager
    status_data = CertificateManager().get_cert_status()
    if status_data.get("valid") and status_data.get("days_remaining", 999) <= 30:
        notify_ssl_warning(domain=status_data.get("domain") or "localhost", days_remaining=status_data.get("days_remaining", 0))
    return status_data


async def _maybe_push_ha_ssl(db: Session) -> Optional[dict]:
    owner_info = ha_manager.get_ssl_owner_state(db)
    ssl_key = owner_info.get("ha_ssl_trigger_key")
    if ssl_key and owner_info.get("is_standby"):
        return {"skipped": True, "reason": f"standby_for_trigger:{ssl_key}"}
    try:
        return await ha_manager.push_ssl_to_ha_peers(db_session=db, force=False)
    except Exception as exc:
        logger.warning(f"Post-SSL update HA peer push failed softly: {exc}")
        return {"pushed": 0, "failed": 1, "errors": [str(exc)]}


@app.post("/api/settings/ssl/upload-custom")
async def upload_custom_ssl(cert_file: UploadFile = File(...), key_file: UploadFile = File(...), db: Session = Depends(get_db)):
    from services.cert_manager import CertificateManager
    cert_mgr = CertificateManager()
    cert_bytes = await cert_file.read()
    key_bytes = await key_file.read()

    success, err = cert_mgr.save_custom_cert(cert_bytes, key_bytes, mode="custom")
    if not success:
        raise HTTPException(status_code=400, detail=err or "Invalid SSL certificate or keypair.")
    
    reloaded = await process_manager.reload_ssl_services(db_session=db)
    ha_sync = await _maybe_push_ha_ssl(db)
    return {"success": True, "status": cert_mgr.get_cert_status(), "reloaded_services": reloaded, "ha_ssl_sync": ha_sync}


class AcmeRenewRequest(BaseModel):
    domain: Optional[str] = None
    email: Optional[str] = None
    challenge_type: Optional[str] = "http-01"


def _ensure_ha_ssl_owner_active(db: Session, action_label: str, guidance: str) -> None:
    """Block manual SSL renewal/sync when node is STANDBY for the configured HA SSL trigger."""
    owner_info = ha_manager.get_ssl_owner_state(db)
    ssl_trigger_key = owner_info.get("ha_ssl_trigger_key")
    if ssl_trigger_key and owner_info.get("is_standby"):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "HA_STANDBY_BLOCKED",
                "message": f"{action_label} is blocked on STANDBY node for HA trigger '{ssl_trigger_key}'. {guidance}",
                "trigger_key": ssl_trigger_key,
            },
        )


@app.post("/api/settings/ssl/renew")
async def renew_ssl_certificate(body: Optional[AcmeRenewRequest] = None, db: Session = Depends(get_db)):
    _ensure_ha_ssl_owner_active(db, "ACME renewal", "Run renewal on the ACTIVE node.")
    config_path = os.environ.get("CONFIG_FILE_PATH")
    if not config_path:
        config_path = "ffmpeg-gui.conf"
    import configparser
    config = configparser.ConfigParser()
    if os.path.exists(config_path):
        config.read(config_path)

    domain = (body and body.domain) or config.get("ssl", "domain", fallback="")
    email = (body and body.email) or config.get("ssl", "email", fallback="")
    challenge_type = (body and body.challenge_type) or config.get("ssl", "challenge_type", fallback="http-01")

    if not domain or domain == "localhost":
        raise HTTPException(status_code=400, detail="Please specify a valid public Domain Name (FQDN) in SSL Settings first (e.g. stream.example.com).")
    if not email:
        raise HTTPException(status_code=400, detail="Please specify an ACME Contact Email in SSL Settings first.")

    # Save updated domain & email to config
    if "ssl" not in config: config["ssl"] = {}
    config["ssl"]["domain"] = domain
    config["ssl"]["email"] = email
    config["ssl"]["challenge_type"] = challenge_type
    with open(config_path, "w") as f:
        config.write(f)

    from services.cert_manager import CertificateManager
    cert_mgr = CertificateManager()
    success, msg = cert_mgr.renew_acme_certificate(domain, email, challenge_type)
    if not success:
        notify_ssl_warning(domain=domain, days_remaining=0, error_msg=msg)
        raise HTTPException(status_code=400, detail=msg)

    # Activate System SSL Renewal task upon first successful ACME issuance
    from database.models import ScheduledTask
    from utils.cron_helper import CronHelper
    ssl_sys_task = db.query(ScheduledTask).filter(ScheduledTask.command == "system://ssl_renew").first()
    if ssl_sys_task:
        ssl_sys_task.is_active = True
        ssl_sys_task.next_run = CronHelper.get_next_run("0 3 * * *")
        db.commit()

    reloaded = await process_manager.reload_ssl_services(db_session=db)
    ha_sync = await _maybe_push_ha_ssl(db)
    return {"success": True, "message": msg, "status": cert_mgr.get_cert_status(), "reloaded_services": reloaded, "ha_ssl_sync": ha_sync}


ACME_CHALLENGES: dict[str, str] = {}


@app.get("/.well-known/acme-challenge/{token}")
def get_acme_challenge(token: str):
    if token in ACME_CHALLENGES:
        return PlainTextResponse(content=ACME_CHALLENGES[token])
    return PlainTextResponse(content=token)


class AlsaControlUpdate(BaseModel):
    card_index: int
    numid: int
    values: List[Any]


@app.get("/api/settings/alsa/cards")
def get_alsa_cards():
    return alsa_manager.get_cards()


def check_pid_using_alsa_card(pid: Optional[int], card_index: int) -> Optional[bool]:
    """Inspect /proc/{pid}/fd to see if the process actually has ALSA sound card file descriptors open."""
    if not pid or not isinstance(pid, int):
        return None
    try:
        fd_dir = f"/proc/{pid}/fd"
        if not os.path.isdir(fd_dir):
            return None

        card_pcm_prefix = f"pcmC{card_index}D"
        card_ctl_prefix = f"controlC{card_index}"
        has_target_card = False
        has_any_snd = False

        for fd in os.listdir(fd_dir):
            try:
                target = os.readlink(os.path.join(fd_dir, fd))
                if "/dev/snd/" in target:
                    has_any_snd = True
                    base = os.path.basename(target)
                    if base.startswith(card_pcm_prefix) or base.startswith(card_ctl_prefix):
                        has_target_card = True
                        break
            except (OSError, FileNotFoundError):
                continue

        if has_target_card:
            return True
        if has_any_snd:
            # Process is holding ALSA descriptors open, but for another card
            return False
        # If /proc/{pid}/fd is readable and has descriptors but none in /dev/snd/,
        # the process is running without ALSA soundcard bindings
        return False
    except Exception:
        pass
    return None


def analyze_alsa_process_info(cmd_str: str, config_json_str: str, pid: Optional[int] = None, card_index: Optional[int] = None) -> Dict[str, Any]:
    cmd_lower = (str(cmd_str or "") + " " + str(config_json_str or "")).lower()

    # Capture vs Playout detection
    has_input = bool(re.search(r'-f\s+alsa[^\n\r]*?-i\b', cmd_lower) or re.search(r'-i\s+(?:hw|plughw|dsnoop|dmix|alsa):', cmd_lower))
    has_output = bool(re.search(r'-f\s+alsa\s+(?:hw|plughw|dsnoop|dmix):', cmd_lower) or re.search(r'(?:hw|plughw|dsnoop|dmix):\d+[^\s]*\s*$', cmd_lower))

    direction = "both" if (has_input and has_output) else ("capture" if has_input else "playout")
    pcm_index: Optional[int] = None
    subdev_index: Optional[int] = None
    device_target = ""

    # 1. Check kernel /proc/{pid}/fd first if PID and card_index are provided
    if pid and card_index is not None:
        try:
            fd_dir = f"/proc/{pid}/fd"
            if os.path.isdir(fd_dir):
                for fd in os.listdir(fd_dir):
                    try:
                        target = os.readlink(os.path.join(fd_dir, fd))
                        if "/dev/snd/" in target:
                            base = os.path.basename(target)
                            m = re.match(r"pcmC(\d+)D(\d+)([pc])", base)
                            if m and int(m.group(1)) == card_index:
                                pcm_index = int(m.group(2))
                                dir_char = m.group(3)
                                direction = "playout" if dir_char == "p" else "capture"

                                # Check kernel /proc/asound for exact subdevice owned by this PID
                                pcm_proc_dir = f"/proc/asound/card{card_index}/pcm{pcm_index}{dir_char}"
                                if os.path.isdir(pcm_proc_dir):
                                    try:
                                        for sub_name in os.listdir(pcm_proc_dir):
                                            if sub_name.startswith("sub"):
                                                status_file = os.path.join(pcm_proc_dir, sub_name, "status")
                                                try:
                                                    with open(status_file, "r") as sf:
                                                        status_txt = sf.read()
                                                    if re.search(rf"\bowner_pid\s*:\s*{pid}\b", status_txt):
                                                        m_sub = re.match(r"sub(\d+)", sub_name)
                                                        if m_sub:
                                                            subdev_index = int(m_sub.group(1))
                                                            break
                                                except Exception:
                                                    pass
                                    except Exception:
                                        pass
                                break
                    except (OSError, FileNotFoundError):
                        continue
        except Exception:
            pass

    # 2. Extract or refine device target, pcm, and subdevice from command line & JSON config
    matches = list(re.finditer(r'(?:hw|plughw|dsnoop|dmix):(?:card=)?([a-zA-Z0-9_\-]+)(?:,(\d+))?(?:,(\d+))?', cmd_lower))
    for m in matches:
        card = m.group(1)
        pcm = int(m.group(2)) if m.group(2) is not None else 0
        subdev = int(m.group(3)) if m.group(3) is not None else None

        if card_index is None or card == str(card_index) or not device_target:
            if pcm_index is None:
                pcm_index = pcm
            if subdev_index is None and subdev is not None:
                subdev_index = subdev
            if card_index is not None and card == str(card_index):
                break

    # 3. Format authoritative device_target string
    if card_index is not None and pcm_index is not None:
        if subdev_index is not None:
            device_target = f"hw:{card_index},{pcm_index},{subdev_index}"
        else:
            device_target = f"hw:{card_index},{pcm_index}"
    elif matches:
        first_m = matches[0]
        c = first_m.group(1)
        p = first_m.group(2) or "0"
        s = first_m.group(3)
        device_target = f"hw:{c},{p},{s}" if s is not None else f"hw:{c},{p}"

    return {
        "direction": direction,
        "device_target": device_target,
        "pcm_index": pcm_index,
        "subdevice_index": subdev_index
    }


def is_cmd_using_alsa_card(cmd_str: str, config_json_str: str, card_index: int, card_id: str, pid: Optional[int] = None) -> bool:
    # 1. Inspect kernel /proc/{pid}/fd if process PID is known
    if pid is not None:
        fd_match = check_pid_using_alsa_card(pid, card_index)
        if fd_match is not None:
            return fd_match

    # 2. Strict ALSA CLI / config regex analysis (fallback)
    c_idx_str = str(card_index)
    c_id_lower = str(card_id).lower()

    # Search for ALSA device references: hw:X, plughw:X, dsnoop:X, dmix:X, default:X, sysdefault:X, or card=X
    alsa_dev_regex = re.compile(
        r'(?:hw|plughw|dsnoop|dmix|default|sysdefault):\s*(?:card=)?([a-zA-Z0-9_\-]+)',
        re.IGNORECASE
    )

    # 2a. Direct evaluation of CLI arguments (highest priority)
    found_in_cmd = set()
    if cmd_str:
        for match in alsa_dev_regex.finditer(cmd_str):
            found_in_cmd.add(match.group(1).lower())

    if found_in_cmd:
        return (c_idx_str in found_in_cmd or c_id_lower in found_in_cmd)

    # 2b. Direct evaluation of explicit device strings in config JSON
    found_in_json = set()
    if config_json_str:
        for match in alsa_dev_regex.finditer(config_json_str):
            found_in_json.add(match.group(1).lower())

    if found_in_json:
        return (c_idx_str in found_in_json or c_id_lower in found_in_json)

    # 2c. Check structured ALSA section in config JSON (only when audio driver is explicitly ALSA)
    try:
        cfg = json.loads(config_json_str) if config_json_str else {}
        for section in ["input", "output", "params"]:
            sec = cfg.get(section)
            if isinstance(sec, dict):
                is_alsa = (
                    sec.get("type") == "alsa" or
                    sec.get("audio_driver") == "alsa" or
                    sec.get("output_type") == "alsa"
                )
                if not is_alsa:
                    continue
                sc = str(sec.get("soundcard", "")).strip().lower()
                ci = str(sec.get("card_index", "")).strip().lower()
                if sc and (sc == c_idx_str or sc == c_id_lower):
                    return True
                if ci and ci == c_idx_str:
                    return True
    except Exception:
        pass

    # 2d. Fallback ONLY for card 0: only if explicitly using default/sysdefault ALSA device and no other card is referenced
    combined_str = (str(cmd_str or "") + " " + str(config_json_str or "")).lower()
    if card_index == 0:
        if any(d in combined_str for d in ["default:default", "sysdefault:default", "-i default", "-f alsa default"]):
            return True

    return False


@app.get("/api/settings/alsa/card/{card_index}/topology")
def get_alsa_topology(card_index: int, db: Session = Depends(get_db)):
    try:
        topology = alsa_manager.get_card_topology(card_index)

        cards = alsa_manager.get_cards()
        target_card = next((c for c in cards if c["card_index"] == card_index), None)
        card_id = target_card["card_id"] if target_card else f"hw:{card_index}"

        alsa_badges = []

        # 1. Active Services (MediaProcess)
        try:
            active_procs = db.query(MediaProcess).filter(MediaProcess.status.in_(["running", "active", "starting"])).all()
            for proc in active_procs:
                proc_entry = process_manager.processes.get(proc.id)
                pid = (getattr(proc_entry, "pid", None) if proc_entry else None) or process_manager.reattached_pids.get(proc.id) or getattr(proc, "pid", None)

                cmd_str = ""
                try:
                    ffmpeg_bin = process_manager.ffmpeg_path
                    if proc.ffmpeg_build_id:
                        build = db.query(FfmpegBuild).get(proc.ffmpeg_build_id)
                        if build and build.ffmpeg_binary and os.path.exists(build.ffmpeg_binary):
                            ffmpeg_bin = build.ffmpeg_binary
                    cmd_list = process_manager._build_ffmpeg_cmd(proc, ffmpeg_bin)
                    cmd_str = shlex.join(cmd_list)
                except Exception as build_err:
                    logger.debug(f"Could not build command for service {proc.id}: {build_err}")

                try:
                    from core.zmq_fallback import is_zmq_fallback_enabled
                except ImportError:
                    from backend.core.zmq_fallback import is_zmq_fallback_enabled
                fb_json = proc.fallback_input if is_zmq_fallback_enabled(proc.config) else None
                config_json_str = json.dumps({
                    "input": proc.input_config,
                    "fallback_input": fb_json,
                    "output": proc.output_config,
                    "codec": proc.codec_config,
                    "last_started": proc.last_started_config
                }, default=str)

                if is_cmd_using_alsa_card(cmd_str, config_json_str, card_index, card_id, pid=pid):
                    info = analyze_alsa_process_info(cmd_str, config_json_str, pid=pid, card_index=card_index)
                    alsa_badges.append({
                        "process_id": proc.id,
                        "alias": proc.alias or proc.name or f"Service #{proc.id}",
                        "status": proc.status,
                        "type": "service",
                        "direction": info["direction"],
                        "device_target": info["device_target"],
                        "pcm_index": info["pcm_index"],
                        "subdevice_index": info["subdevice_index"],
                        "cmd": cmd_str
                    })
        except Exception as proc_err:
            logger.warning(f"Error matching active services to ALSA card {card_index}: {proc_err}")

        # 2. Active Tasks (TaskExecution / ScheduledTask)
        try:
            active_execs = db.query(TaskExecution).filter(TaskExecution.status.in_(["running", "in_progress", "starting"])).all()
            for task_exec in active_execs:
                task_proc = task_manager.running_processes.get(task_exec.id)
                pid = (getattr(task_proc, "pid", None) if task_proc else None) or getattr(task_exec, "pid", None)

                task = task_exec.task
                cmd_str = ""
                config_json_str = ""
                if task:
                    try:
                        ffmpeg_bin = task_manager._detect_ffmpeg()
                        cmd_list = task_manager._build_ffmpeg_cmd(task, ffmpeg_bin, None)
                        cmd_str = shlex.join(cmd_list)
                    except Exception:
                        pass

                    config_json_str = json.dumps({
                        "input": getattr(task, "input_config", None),
                        "output": getattr(task, "output_config", None),
                        "params": getattr(task, "params_json", None)
                    }, default=str)

                task_alias = (task.alias if task else None) or (task.name if task else None) or f"Task #{task_exec.id}"

                if is_cmd_using_alsa_card(cmd_str, config_json_str, card_index, card_id, pid=pid):
                    info = analyze_alsa_process_info(cmd_str, config_json_str, pid=pid, card_index=card_index)
                    alsa_badges.append({
                        "process_id": task_exec.id,
                        "alias": task_alias,
                        "status": task_exec.status,
                        "type": "task",
                        "direction": info["direction"],
                        "device_target": info["device_target"],
                        "pcm_index": info["pcm_index"],
                        "subdevice_index": info["subdevice_index"],
                        "cmd": cmd_str
                    })
        except Exception as task_err:
            logger.warning(f"Error matching active tasks to ALSA card {card_index}: {task_err}")

        # 3. Active Kiosk Browser Services (targeting virtual_playout on ALSA Loopback)
        if topology.get("is_loopback"):
            try:
                active_kiosks = db.query(MediaProcess).filter(
                    MediaProcess.service_type == "kiosk_browser",
                    MediaProcess.status.in_(["running", "active", "starting"])
                ).all()
                for kp in active_kiosks:
                    k_cfg = (kp.config or {}).get("kiosk_config", kp.config or {})
                    desk_id = k_cfg.get("desktop_service_id")
                    if desk_id:
                        desk = db.query(MediaProcess).get(int(desk_id))
                        if desk:
                            d_cfg = (desk.config or {}).get("desktop_config", desk.config or {})
                            raw_sub = d_cfg.get("alsa_subdevice")
                            if raw_sub is not None:
                                try:
                                    k_sub = int(raw_sub)
                                except (ValueError, TypeError):
                                    k_sub = int(d_cfg.get("display_num", 99)) % 8
                            else:
                                k_sub = int(d_cfg.get("display_num", 99)) % 8

                            alsa_badges.append({
                                "process_id": kp.id,
                                "alias": kp.alias or kp.name or f"Kiosk #{kp.id}",
                                "status": kp.status,
                                "type": "kiosk_browser",
                                "direction": "playout",
                                "device_target": f"hw:Loopback,0,{k_sub}",
                                "pcm_index": 0,
                                "subdevice_index": k_sub,
                                "cmd": f"kiosk -> hw:Loopback,0,{k_sub}"
                            })
            except Exception as k_err:
                logger.warning(f"Error matching active kiosk browsers to loopback card: {k_err}")

        topology["active_processes"] = alsa_badges
        return topology
    except Exception as e:
        logger.error(f"Error generating ALSA topology for card {card_index}: {e}")
        return {
            "card_index": card_index,
            "virtual_playout": [],
            "hardware_outputs": [],
            "virtual_capture": [],
            "hardware_inputs": [],
            "global_controls": [],
            "active_processes": [],
            "error": str(e)
        }


@app.post("/api/settings/alsa/control")
def write_alsa_control(payload: AlsaControlUpdate):
    success = alsa_manager.write_control_value(
        card_idx=payload.card_index,
        numid=payload.numid,
        values=payload.values
    )
    if not success:
        raise HTTPException(status_code=400, detail="Failed to write ALSA control value")
    return {"status": "ok", "message": f"Control numid={payload.numid} updated successfully"}


@app.get("/api/settings/alsa/diagnostics")
def get_alsa_diagnostics():
    """Returns ALSA sound card slot persistence and recommended modprobe configuration."""
    return alsa_manager.get_alsa_advisor_diagnostics()


@app.websocket("/ws/alsa/meters/{card_index}")
async def websocket_alsa_meters(websocket: WebSocket, card_index: int):
    ctx = AuthzContext.from_websocket(websocket)
    if not ctx.has_domain("hardware", "monitor"):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    await websocket.accept()
    alsa_manager.active_mixer_ws_count += 1
    # Check if this card is an AudioScience adapter to throttle interval and protect the DSP mailbox
    is_asihpi = alsa_manager.is_card_asihpi(card_index)
    sleep_interval = 0.30 if is_asihpi else 0.05  # ~3.3 Hz for AudioScience (protects DSP mailbox), 20 Hz otherwise
    try:
        while True:
            telemetry = await asyncio.to_thread(alsa_manager.read_realtime_telemetry, card_index)
            await websocket.send_json(telemetry)
            await asyncio.sleep(sleep_interval)
    except WebSocketDisconnect:
        logger.info(f"WebSocket client disconnected from ALSA meters card {card_index}")
    except Exception as e:
        logger.error(f"WebSocket ALSA meters error: {e}")
    finally:
        alsa_manager.active_mixer_ws_count = max(0, alsa_manager.active_mixer_ws_count - 1)



@app.websocket("/ws/desktop/{service_id}/vnc")
async def websocket_desktop_vnc_proxy(websocket: WebSocket, service_id: int):
    ctx = AuthzContext.from_websocket(websocket)
    # 1. Authenticate WebSocket connection
    token = websocket.cookies.get(auth_manager.COOKIE_NAME) or websocket.query_params.get("token")
    if not token:
        auth_hdr = websocket.headers.get("authorization")
        if auth_hdr:
            token = auth_hdr.replace("Bearer ", "").strip()

    view_only = False
    with SessionLocal() as db:
        from database.models import SystemSettings, Service
        settings = db.query(SystemSettings).first()
        gui_password = settings.gui_password if settings else None

        if gui_password:
            is_valid = bool(token and (auth_manager.validate_session(token, gui_password) or secrets.compare_digest(token, gui_password)))
            if not is_valid:
                await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
                return

        svc = db.get(Service, service_id) if hasattr(db, "get") else db.query(Service).get(service_id)
        if not svc:
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
            return

        if not ctx.is_owner:
            requested_lvl = ctx.service_level(db, svc.id)
            if not has_min_level(requested_lvl, "monitor"):
                await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
                return

        # If a kiosk_browser service is referenced, transparently resolve its parent virtual desktop
        if svc.service_type == "kiosk_browser":
            k_cfg = (svc.config or {}).get("kiosk_config", svc.config or {})
            parent_desk_id = k_cfg.get("desktop_service_id") or k_cfg.get("target_desktop_service_id")
            if parent_desk_id:
                svc = db.get(Service, int(parent_desk_id)) if hasattr(db, "get") else db.query(Service).get(int(parent_desk_id))

        if not svc or svc.service_type != "desktop":
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
            return

        if not ctx.is_owner:
            # Explicit desktop operate permission is required for keyboard/mouse injection;
            # downward cascade from kiosk_browser grants at most monitor (view-only).
            desktop_explicit = ctx.explicit_service_level(svc.id, "desktop")
            desktop_eff = ctx.service_level(db, svc.id)
            effective_for_input = desktop_explicit if has_min_level(desktop_explicit, "monitor") else desktop_eff
            if not has_min_level(desktop_eff, "monitor"):
                await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
                return
            view_only = not has_min_level(effective_for_input, "operate")

        cfg = svc.config or {}
        desk_cfg = cfg.get("desktop_config", cfg)
        vnc_port = int(desk_cfg.get("vnc_port", 5900 + int(desk_cfg.get("display_num", 99))))

    # 2. Open TCP connection to local x11vnc server
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", vnc_port)
    except Exception as e:
        logger.error(f"[Desktop VNC Proxy] Failed to connect to 127.0.0.1:{vnc_port} for service {service_id}: {e}")
        await websocket.close(code=status.WS_1011_INTERNAL_ERROR)
        return

    # 3. Accept WebSocket (negotiate 'binary' subprotocol for noVNC)
    subprotocol = "binary" if "binary" in websocket.headers.get("sec-websocket-protocol", "") else None
    await websocket.accept(subprotocol=subprotocol)

    # 4. Bidirectional bridging (server-side input drop in view-only mode)
    async def ws_to_tcp():
        try:
            while True:
                msg = await websocket.receive()
                if msg.get("type") == "websocket.disconnect":
                    break
                raw_bytes = msg.get("bytes")
                if not raw_bytes and msg.get("text"):
                    raw_bytes = msg["text"].encode("utf-8")
                if raw_bytes:
                    if view_only and raw_bytes[0] in (4, 5, 6):
                        continue
                    writer.write(raw_bytes)
                    await writer.drain()
        except Exception:
            pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    async def tcp_to_ws():
        try:
            while True:
                chunk = await reader.read(65536)
                if not chunk:
                    break
                await websocket.send_bytes(chunk)
        except Exception:
            pass
        finally:
            try:
                await websocket.close()
            except Exception:
                pass

    t_ws = asyncio.create_task(ws_to_tcp())
    t_tcp = asyncio.create_task(tcp_to_ws())
    try:
        done, pending = await asyncio.wait([t_ws, t_tcp], return_when=asyncio.FIRST_COMPLETED)
        for t in pending:
            t.cancel()
    except Exception:
        pass
    finally:
        try:
            writer.close()
            await writer.wait_closed()
        except Exception:
            pass
        try:
            await websocket.close()
        except Exception:
            pass


# ── Blackmagic DeckLink Settings Endpoints ───────────────────────────
@app.get("/api/settings/decklink/status")
async def get_decklink_status(db: Session = Depends(get_db)):
    """Retorna el estado global del subsistema DeckLink, compatibilidad y lista de tarjetas."""
    return await decklink_manager.get_system_status(db, process_manager=process_manager)

@app.get("/api/settings/decklink/{device_id}/telemetry")
async def get_decklink_telemetry(device_id: str, db: Session = Depends(get_db)):
    """Retorna la telemetría y estado de señal en tiempo real de un dispositivo DeckLink."""
    res = await decklink_manager.get_device_telemetry(device_id, db)
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("error", "Error consultando telemetría"))
    return res

@app.post("/api/settings/decklink/{device_id}/configure")
async def configure_decklink_device(device_id: str, payload: dict = Body(...), db: Session = Depends(get_db)):
    """Aplica configuraciones en un subdispositivo DeckLink garantizando no interferir con procesos activos."""
    res = await decklink_manager.configure_device(device_id, payload, db, process_manager)
    if res.get("conflict"):
        raise HTTPException(status_code=409, detail=res.get("error"))
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("error", "Error aplicando configuración DeckLink"))
    return res

@app.post("/api/settings/decklink/{device_index}/firmware-update")
async def update_decklink_firmware(device_index: int):
    """Ejecuta la actualización de firmware de una tarjeta DeckLink mediante BlackmagicFirmwareUpdater."""
    res = await decklink_manager.update_firmware(device_index)
    if not res.get("success"):
        raise HTTPException(status_code=500, detail=res.get("error", "Fallo en la actualización de firmware"))
    return res


# ── Magewell Capture Settings Endpoints ────────────────────────────────
class MagewellChannelConfigureRequest(BaseModel):
    video_input: Optional[str] = None
    audio_input: Optional[str] = None
    low_latency: Optional[bool] = None
    deinterlace: Optional[str] = None
    led_mode: Optional[str] = None


@app.get("/api/settings/magewell/status")
def get_magewell_status(db: Session = Depends(get_db)):
    """Retorna el estado del driver mwcap, utilidades y telemetría en vivo de tarjetas Magewell."""
    return magewell_manager.get_system_status(db_session=db)


@app.post("/api/settings/magewell/{device_id:path}/configure")
async def configure_magewell_channel(
    device_id: str,
    payload: MagewellChannelConfigureRequest,
    db: Session = Depends(get_db)
):
    """Aplica configuraciones de hardware en un canal de captura Magewell vía mwcap-control."""
    target_dev = device_id
    if target_dev.startswith("dev-"):
        target_dev = "/" + target_dev.replace("-", "/")
    elif not target_dev.startswith("/") and ":" not in target_dev:
        target_dev = f"/dev/{target_dev}"

    res = await magewell_manager.configure_channel(
        device_id=target_dev,
        config_payload=payload.model_dump(exclude_unset=True),
        db_session=db
    )
    if not res.get("success"):
        err_msg = res.get("error", "Error configurando canal Magewell")
        status_code = 409 if "active service" in err_msg.lower() else 400
        raise HTTPException(status_code=status_code, detail=err_msg)
    return res


# ── Software Engine Registry Endpoints ──────────────────────────────────
class ToggleInstalledSoftwareRequest(BaseModel):
    enabled: bool
    alias: Optional[str] = None


class DownloadSoftwareReleaseRequest(BaseModel):
    version: str


DownloadMediaMtxReleaseRequest = DownloadSoftwareReleaseRequest


@app.get("/api/settings/software")
def get_software_settings(db: Session = Depends(get_db)):
    """Retorna el estado agregado de todos los motores de software soportados."""
    return software_manager.get_engines_status(db_session=db)


@app.post("/api/settings/software/config")
def update_software_config(payload: Dict[str, Any], db: Session = Depends(get_db)):
    """Actualiza la configuración de motores y valida los invariantes de seguridad."""
    # Validar invariantes en cada motor
    for s_type in ["ffmpeg", "mediamtx", "icecast2", "kiosk_cog"]:
        try:
            software_manager.validate_safety_invariants(s_type, payload)
        except ValueError as val_err:
            raise HTTPException(status_code=400, detail=str(val_err))

    # Persistir en archivo de configuración .conf
    config_path = os.environ.get("CONFIG_FILE_PATH", "ffmpeg-gui.conf")
    if not os.path.exists(config_path) and os.path.exists("/etc/ffmpeg-gui/ffmpeg-gui.conf"):
        config_path = "/etc/ffmpeg-gui/ffmpeg-gui.conf"

    import configparser
    c_parser = configparser.ConfigParser()
    if os.path.exists(config_path):
        c_parser.read(config_path)

    if not c_parser.has_section("software_engines"):
        c_parser.add_section("software_engines")

    for k, v in payload.items():
        c_parser.set("software_engines", str(k), str(v).lower())

    hard_mem = payload.get("ffmpeg_hard_memory_limit_mb") or payload.get("watchdog_hard_memory_limit_mb")
    if hard_mem is not None:
        if not c_parser.has_section("watchdog"):
            c_parser.add_section("watchdog")
        c_parser.set("watchdog", "watchdog_hard_memory_limit_mb", str(hard_mem))

    try:
        with open(config_path, "w", encoding="utf-8") as f:
            c_parser.write(f)
    except Exception as e:
        logger.warning(f"No se pudo escribir en {config_path}: {e}")

    software_manager.load_config(payload)
    return {"success": True, "config": software_manager.get_config()}


@app.post("/api/settings/software/{software_type}/installed/toggle")
def toggle_installed_software(
    software_type: str,
    payload: ToggleInstalledSoftwareRequest,
    db: Session = Depends(get_db)
):
    """Registra o desregistra un binario instalado en el sistema ($PATH)."""
    try:
        res = software_manager.toggle_installed_binary(
            software_type=software_type,
            enabled=payload.enabled,
            alias=payload.alias,
            db_session=db
        )
        return res
    except FileNotFoundError as fnf:
        raise HTTPException(status_code=404, detail=str(fnf))
    except RuntimeError as r_err:
        raise HTTPException(status_code=409, detail=str(r_err))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/settings/software/{software_type}/releases")
def get_software_engine_releases(software_type: str):
    """Retorna la lista de releases oficiales para un motor de software (mediamtx, chromium, firefox)."""
    try:
        return software_manager.get_engine_releases(software_type)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        logger.error(f"Error fetching releases for {software_type}: {e}")
        raise HTTPException(status_code=500, detail=f"Error obteniendo releases de {software_type}: {e}")


@app.post("/api/settings/software/{software_type}/download")
def download_software_engine_release(
    software_type: str,
    payload: DownloadSoftwareReleaseRequest,
    db: Session = Depends(get_db)
):
    """Descarga, valida y aprovisiona una release precompilada para un motor (mediamtx, chromium, firefox)."""
    from database.models import Storage
    build_storage = db.query(Storage).filter(Storage.type.in_(["build", "builds"])).first()
    storage_path = build_storage.path if build_storage else os.path.abspath("data/builds")

    try:
        res = software_manager.provision_engine_release(
            software_type=software_type,
            version_tag=payload.version,
            db_session=db,
            builds_storage_dir=storage_path
        )
        return res
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        logger.error(f"Error aprovisionando {software_type}: {e}")
        raise HTTPException(status_code=500, detail=f"Fallo al descargar o validar {software_type}: {e}")


@app.get("/api/settings/software/mediamtx/releases")
def get_mediamtx_releases():
    """Retorna la lista de releases oficiales de MediaMTX (alias retrocompatible)."""
    return get_software_engine_releases("mediamtx")


@app.post("/api/settings/software/mediamtx/download")
def download_mediamtx_release(
    payload: DownloadSoftwareReleaseRequest,
    db: Session = Depends(get_db)
):
    """Descarga, valida y aprovisiona una release precompilada de MediaMTX (alias retrocompatible)."""
    return download_software_engine_release("mediamtx", payload, db)


@app.post("/api/settings/software/{software_type}/icon")
async def upload_software_icon(
    software_type: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db)
):
    """Guarda un icono personalizado para un motor de software."""
    from database.models import Storage
    storage = db.query(Storage).first()
    base_dir = storage.path if storage else os.path.abspath("data")

    contents = await file.read()
    if len(contents) > 2 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="El archivo excede el tamaño máximo permitido (2MB)")

    try:
        saved_path = software_manager.save_engine_icon(
            software_type=software_type,
            image_bytes=contents,
            filename=file.filename or f"{software_type}.png",
            storage_base_dir=base_dir
        )
        return {"success": True, "icon_path": saved_path}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error guardando icono: {e}")


DEFAULT_ENGINE_SVGS = {
    "chromium": (
        '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none">'
        '<circle cx="12" cy="12" r="4.5" fill="#4285F4"/>'
        '<circle cx="12" cy="12" r="5" stroke="#FFFFFF" stroke-width="1"/>'
        '<path d="M12 2C8.5 2 5.5 3.8 3.8 6.5L7.7 13.2A5 5 0 0 1 12 7h9.5A10 10 0 0 0 12 2z" fill="#EA4335"/>'
        '<path d="M21.5 7H12a5 5 0 0 0-4.3 2.5L3.8 16A10 10 0 0 0 20.2 18.2L16.3 11.5A5 5 0 0 1 21.5 7z" fill="#34A853"/>'
        '<path d="M12 22a10 10 0 0 0 8.2-3.8l-3.9-6.7A5 5 0 0 1 12 17a5 5 0 0 1-4.3-2.5L3.8 16A10 10 0 0 0 12 22z" fill="#FBBC05"/>'
        '</svg>'
    ),
    "firefox": (
        '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none">'
        '<circle cx="12" cy="12" r="10" fill="#20123A"/>'
        '<circle cx="12" cy="12" r="7" fill="#00539F" opacity="0.8"/>'
        '<path d="M12 2C6.48 2 2 6.48 2 12c0 2.2.71 4.24 1.92 5.9C3.31 16.4 3 14.75 3 13c0-4.42 3.13-8.1 7.34-8.88C9.5 4.7 9 5.8 9 7c0 1.66 1.34 3 3 3 1.1 0 2.05-.6 2.57-1.48.55 1.1 1.43 2.03 2.53 2.63C16.4 12.1 16 13.5 16 15c0 2.21-1.79 4-4 4-.7 0-1.35-.18-1.92-.5 1.05.9 2.42 1.5 3.92 1.5 3.87 0 7-3.13 7-7 0-5.52-4.48-10-10-10z" fill="#FF7139"/>'
        '<path d="M19 12c0 3.87-3.13 7-7 7-1.5 0-2.87-.6-3.92-1.5C9.4 17.65 10.6 18 12 18c3.31 0 6-2.69 6-6 0-1.25-.38-2.41-1.03-3.38C18.23 9.68 19 10.76 19 12z" fill="#FF9400"/>'
        '</svg>'
    ),
    "ffmpeg": (
        '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none">'
        '<path d="M4 4h16v3H8v3h10v3H8v7H4V4z" fill="#00B00F"/>'
        '<path d="M9 10h11v3H9v-3z" fill="#007808"/>'
        '<path d="M4 4h4v7H4V4z" fill="#008000"/>'
        '<path d="M4 14h4v7H4v-7z" fill="#006400"/>'
        '</svg>'
    ),
    "mediamtx": (
        '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#00B00F" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
        '<rect x="2" y="2" width="20" height="8" rx="2" ry="2"/>'
        '<rect x="2" y="14" width="20" height="8" rx="2" ry="2"/>'
        '<line x1="6" y1="6" x2="6.01" y2="6"/>'
        '<line x1="6" y1="18" x2="6.01" y2="18"/>'
        '</svg>'
    ),
    "icecast2": (
        '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#38BDF8" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
        '<rect x="2" y="2" width="20" height="8" rx="2" ry="2"/>'
        '<rect x="2" y="14" width="20" height="8" rx="2" ry="2"/>'
        '<line x1="6" y1="6" x2="6.01" y2="6"/>'
        '<line x1="6" y1="18" x2="6.01" y2="18"/>'
        '</svg>'
    ),
    "pipewire": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" fill="none">'
        '<circle cx="50" cy="50" r="45" stroke="#2563EB" stroke-width="8" />'
        '<path d="M 28 50 C 28 35, 40 28, 50 28 C 60 28, 72 35, 72 50 C 72 65, 60 72, 50 72" stroke="#38BDF8" stroke-width="7" stroke-linecap="round" fill="none" />'
        '<circle cx="50" cy="50" r="10" fill="#38BDF8" />'
        '</svg>'
    ),
    "default": (
        '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#94A3B8" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
        '<rect x="2" y="2" width="20" height="8" rx="2" ry="2"/>'
        '<rect x="2" y="14" width="20" height="8" rx="2" ry="2"/>'
        '<line x1="6" y1="6" x2="6.01" y2="6"/>'
        '<line x1="6" y1="18" x2="6.01" y2="18"/>'
        '</svg>'
    ),
}


@app.get("/api/software/icon/{software_type}")
@app.get("/api/settings/software/{software_type}/icon")
def get_software_icon(software_type: str, db: Session = Depends(get_db)):
    """Sirve el icono personalizado o el SVG por defecto del motor."""
    from database.models import Storage
    storage = db.query(Storage).first()
    base_dir = storage.path if storage else os.path.abspath("data")
    icon_path = software_manager.get_engine_icon_path(software_type, base_dir)
    if icon_path and os.path.isfile(icon_path):
        return FileResponse(icon_path)
    norm = software_type.lower().strip()
    svg_content = DEFAULT_ENGINE_SVGS.get(norm, DEFAULT_ENGINE_SVGS["default"])
    return Response(content=svg_content, media_type="image/svg+xml")


@app.delete("/api/settings/software/{software_type}/icon")
def delete_software_icon(software_type: str, db: Session = Depends(get_db)):
    """Elimina el icono personalizado y vuelve al icono por defecto."""
    from database.models import Storage
    storage = db.query(Storage).first()
    base_dir = storage.path if storage else os.path.abspath("data")
    deleted = software_manager.delete_engine_icon(software_type, base_dir)
    return {"success": True, "deleted": deleted}


# ══════════════════════════════════════════════════════════════════
# PEER FEDERATION & AUXILIARY SERVICES (v2.0)
# ══════════════════════════════════════════════════════════════════

def _normalize_peer_node_role(raw_role: Optional[str]) -> str:
    role = str(raw_role or "member").strip().lower()
    if role not in ("member", "voter_only"):
        raise HTTPException(status_code=400, detail="node_role must be 'member' or 'voter_only'")
    return role


def serialize_peer_inbound_key(k: PeerInboundKey) -> dict:
    return {
        "id": k.id,
        "alias": k.alias,
        "token_id": k.token_id,
        "allowed_services": k.allowed_services,
        "allow_ha_replication": bool(getattr(k, "allow_ha_replication", False)),
        "ha_ssl_sync_enabled": bool(getattr(k, "ha_ssl_sync_enabled", False)),
        "ha_group": getattr(k, "ha_group", None),
        "ha_weight": int(getattr(k, "ha_weight", 100) or 100),
        "node_role": str(getattr(k, "node_role", "member") or "member").lower(),
        "status": k.status,
        "created_at": k.created_at.isoformat() + "Z" if k.created_at else None,
        "last_used_at": k.last_used_at.isoformat() + "Z" if k.last_used_at else None,
    }

def serialize_peer_remote_node(node: PeerRemoteNode) -> dict:
    return {
        "id": node.id,
        "name": node.name,
        "base_url": node.base_url,
        "token_id": node.token_id,
        "allow_ha_replication": bool(getattr(node, "allow_ha_replication", False)),
        "ha_ssl_sync_enabled": bool(getattr(node, "ha_ssl_sync_enabled", False)),
        "ha_group": getattr(node, "ha_group", None),
        "ha_weight": int(getattr(node, "ha_weight", 100) or 100),
        "node_role": str(getattr(node, "node_role", "member") or "member").lower(),
        "status": node.status,
        "latency_ms": node.latency_ms,
        "catalog_version": node.catalog_version,
        "cached_services": node.cached_services_json or [],
        "cached_services_json": node.cached_services_json or [],
        "last_seen": node.last_seen.isoformat() + "Z" if node.last_seen else None,
        "last_error": node.last_error,
        "created_at": node.created_at.isoformat() + "Z" if node.created_at else None,
    }

@app.post("/api/peer-federation/v1/rpc")
async def peer_federation_rpc(
    request: Request,
    db: Session = Depends(get_db),
    x_peer_key_id: Optional[str] = Header(None, alias="X-Peer-Key-ID")
):
    if not x_peer_key_id:
        raise HTTPException(status_code=400, detail="Missing X-Peer-Key-ID header")
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")

    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Body must be a JSON object")

    status_code, res = await peer_manager.handle_inbound_rpc_async(
        token_id=x_peer_key_id,
        encrypted_pkg=body,
        db_session=db,
        process_manager=process_manager,
        ha_manager=ha_manager,
        client_ip=request.client.host if request.client else None,
    )
    if status_code != 200:
        raise HTTPException(status_code=status_code, detail=res.get("detail", "Peer RPC error"))
    return res

def _handle_inbound_quorator_beacon(payload: dict, sender_ip: str) -> None:
    try:
        with SessionLocal() as bdb:
            peer_manager.handle_quorator_beacon(bdb, payload, sender_ip)
    except Exception as exc:
        logger.debug(f"Quorator beacon handling error: {exc}")


def _create_discovery_beacon_service(port: int = 59990):
    from core.discovery_beacon import DiscoveryBeaconService
    return DiscoveryBeaconService(
        db_session_factory=SessionLocal,
        port=port,
        on_quorator_beacon=_handle_inbound_quorator_beacon,
    )


@app.post("/api/peer-federation/v1/witness-announce")
async def peer_witness_announce(
    request: Request,
    db: Session = Depends(get_db),
    x_peer_key_id: Optional[str] = Header(None, alias="X-Peer-Key-ID"),
):
    if not x_peer_key_id:
        raise HTTPException(status_code=400, detail="Missing X-Peer-Key-ID header")
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Body must be a JSON object")

    status_code, res = await asyncio.to_thread(
        peer_manager.handle_witness_announce,
        db,
        x_peer_key_id,
        body,
        request.client.host if request.client else None,
    )
    if status_code != 200:
        raise HTTPException(status_code=status_code, detail=res.get("detail", "Witness announce error"))
    return res


@app.get("/api/peers/candidate-endpoints")
def get_peer_candidate_endpoints(
    request: Request,
    db: Session = Depends(get_db)
):
    settings = db.query(SystemSettings).first()
    node_name = settings.node_name if settings and settings.node_name else socket.gethostname()

    scheme = "http"
    if request.headers.get("x-forwarded-proto"):
        scheme = request.headers.get("x-forwarded-proto")
    elif request.url.scheme:
        scheme = request.url.scheme

    port = None
    if request.url.port:
        port = request.url.port
    elif os.environ.get("ACTIVE_PORT"):
        try:
            port = int(os.environ.get("ACTIVE_PORT"))
        except ValueError:
            pass
    if not port:
        port = 443 if scheme == "https" else 8000

    candidates = []
    try:
        addrs = psutil.net_if_addrs()
        for iface_name, iface_addrs in addrs.items():
            for addr in iface_addrs:
                if getattr(addr, "family", None) == socket.AF_INET:
                    ip = addr.address
                    if ip.startswith("127."):
                        continue
                    candidates.append({
                        "interface": iface_name,
                        "ip": ip,
                        "url": f"{scheme}://{ip}:{port}"
                    })
    except Exception as e:
        logger.warning(f"Failed to query network interfaces: {e}")

    if not candidates:
        candidates.append({
            "interface": "lo",
            "ip": "127.0.0.1",
            "url": f"{scheme}://127.0.0.1:{port}"
        })

    return {
        "node_name": node_name,
        "port": port,
        "scheme": scheme,
        "candidates": candidates
    }

# ── Inbound Keys ──────────────────────────────────────────────────

@app.get("/api/peers/inbound-keys")
def list_peer_inbound_keys(db: Session = Depends(get_db)):
    keys = db.query(PeerInboundKey).all()
    return [serialize_peer_inbound_key(k) for k in keys]

@app.post("/api/peers/inbound-keys")
def create_peer_inbound_key(req: PeerInboundKeyCreate, db: Session = Depends(get_db)):
    if not req.alias or not req.alias.strip():
        raise HTTPException(status_code=400, detail="Alias cannot be empty")
    if not req.endpoint or not req.endpoint.strip():
        raise HTTPException(status_code=400, detail="Endpoint cannot be empty")

    settings = db.query(SystemSettings).first()
    node_name = settings.node_name if settings and settings.node_name else socket.gethostname()
    node_role = _normalize_peer_node_role(req.node_role)
    is_voter = node_role == "voter_only"

    token_id, secret_key = PeerCrypto.generate_keypair()
    join_token = PeerCrypto.create_join_token(
        node_name=node_name,
        endpoint=req.endpoint.strip(),
        token_id=token_id,
        secret_key_b64=secret_key,
        allowed_services=None if is_voter else req.allowed_services,
        role=node_role if is_voter else None,
    )

    inbound_key = PeerInboundKey(
        alias=req.alias.strip(),
        token_id=token_id,
        secret_key=secret_key,
        allowed_services=None if is_voter else req.allowed_services,
        allow_ha_replication=False if is_voter else bool(req.allow_ha_replication),
        ha_ssl_sync_enabled=False if is_voter else bool(req.ha_ssl_sync_enabled),
        ha_group=req.ha_group.strip() if req.ha_group and req.ha_group.strip() else None,
        ha_weight=max(1, min(10000, int(req.ha_weight or 100))),
        node_role=node_role,
        status="active"
    )
    db.add(inbound_key)
    db.commit()
    db.refresh(inbound_key)

    return {
        "id": inbound_key.id,
        "alias": inbound_key.alias,
        "token_id": inbound_key.token_id,
        "join_token": join_token,
        "allow_ha_replication": bool(inbound_key.allow_ha_replication),
        "ha_ssl_sync_enabled": bool(inbound_key.ha_ssl_sync_enabled),
        "ha_group": inbound_key.ha_group,
        "ha_weight": inbound_key.ha_weight,
        "node_role": inbound_key.node_role,
        "status": inbound_key.status,
        "created_at": inbound_key.created_at.isoformat() + "Z" if inbound_key.created_at else None
    }

@app.put("/api/peers/inbound-keys/{key_id}")
def update_peer_inbound_key(key_id: int, req: PeerInboundKeyUpdate, db: Session = Depends(get_db)):
    key = db.query(PeerInboundKey).get(key_id)
    if not key:
        raise HTTPException(status_code=404, detail="Inbound key not found")
    if req.alias is not None:
        if not req.alias.strip():
            raise HTTPException(status_code=400, detail="Alias cannot be empty")
        key.alias = req.alias.strip()
    if req.status is not None:
        if req.status not in ["active", "suspended", "revoked"]:
            raise HTTPException(status_code=400, detail="Invalid status")
        key.status = req.status
    if req.node_role is not None:
        key.node_role = _normalize_peer_node_role(req.node_role)
    eff_role = str(getattr(key, "node_role", "member") or "member").lower()
    if eff_role == "voter_only":
        key.allow_ha_replication = False
        key.ha_ssl_sync_enabled = False
    else:
        if req.allowed_services is not None:
            key.allowed_services = req.allowed_services
        if req.allow_ha_replication is not None:
            key.allow_ha_replication = bool(req.allow_ha_replication)
        if req.ha_ssl_sync_enabled is not None:
            key.ha_ssl_sync_enabled = bool(req.ha_ssl_sync_enabled)
    if req.ha_group is not None:
        key.ha_group = req.ha_group.strip() if req.ha_group.strip() else None
    if req.ha_weight is not None:
        key.ha_weight = max(1, min(10000, int(req.ha_weight)))
    db.commit()
    db.refresh(key)
    return serialize_peer_inbound_key(key)

@app.delete("/api/peers/inbound-keys/{key_id}")
def delete_peer_inbound_key(key_id: int, db: Session = Depends(get_db)):
    key = db.query(PeerInboundKey).get(key_id)
    if not key:
        raise HTTPException(status_code=404, detail="Inbound key not found")
    db.delete(key)
    db.commit()
    return {"detail": "Inbound key deleted"}

# ── Remote Peer Nodes ─────────────────────────────────────────────

@app.get("/api/peers/remote-nodes")
def list_peer_remote_nodes(db: Session = Depends(get_db)):
    nodes = db.query(PeerRemoteNode).all()
    return [serialize_peer_remote_node(n) for n in nodes]

@app.post("/api/peers/remote-nodes")
def create_peer_remote_node(req: PeerRemoteNodeCreate, db: Session = Depends(get_db)):
    try:
        token_data = PeerCrypto.parse_join_token(req.join_token)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid join token: {str(e)}")

    existing = db.query(PeerRemoteNode).filter(PeerRemoteNode.token_id == token_data["token_id"]).first()
    if existing:
        raise HTTPException(status_code=400, detail=f"Remote peer node with token ID {token_data['token_id']} already exists")

    node_name = req.name.strip() if req.name and req.name.strip() else token_data["name"]
    resolved_role = _normalize_peer_node_role(req.node_role if req.node_role is not None else token_data.get("role"))
    is_voter = resolved_role == "voter_only"
    node = PeerRemoteNode(
        name=node_name,
        base_url=token_data["endpoint"],
        token_id=token_data["token_id"],
        secret_key=token_data["secret_key"],
        allow_ha_replication=False if is_voter else bool(req.allow_ha_replication),
        ha_ssl_sync_enabled=False if is_voter else bool(req.ha_ssl_sync_enabled),
        ha_group=req.ha_group.strip() if req.ha_group and req.ha_group.strip() else None,
        ha_weight=max(1, min(10000, int(req.ha_weight or 100))),
        node_role=resolved_role,
        status="offline"
    )
    db.add(node)
    db.commit()
    db.refresh(node)

    try:
        peer_manager.sync_remote_node(node.id, db)
        db.refresh(node)
    except Exception as e:
        logger.warning(f"Initial sync failed for peer node {node.id}: {e}")

    return serialize_peer_remote_node(node)

@app.put("/api/peers/remote-nodes/{node_id}")
def update_peer_remote_node(node_id: int, req: PeerRemoteNodeUpdate, db: Session = Depends(get_db)):
    node = db.query(PeerRemoteNode).get(node_id)
    if not node:
        raise HTTPException(status_code=404, detail="Remote node not found")
    if req.name is not None:
        if not req.name.strip():
            raise HTTPException(status_code=400, detail="Node name cannot be empty")
        node.name = req.name.strip()
    if req.base_url is not None:
        cleaned_url = req.base_url.strip().rstrip("/")
        if not cleaned_url.lower().startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail="base_url must start with http:// or https://")
        node.base_url = cleaned_url
    if req.node_role is not None:
        node.node_role = _normalize_peer_node_role(req.node_role)
    eff_role = str(getattr(node, "node_role", "member") or "member").lower()
    if eff_role == "voter_only":
        node.allow_ha_replication = False
        node.ha_ssl_sync_enabled = False
        node.cached_services_json = []
    else:
        if req.allow_ha_replication is not None:
            node.allow_ha_replication = bool(req.allow_ha_replication)
        if req.ha_ssl_sync_enabled is not None:
            node.ha_ssl_sync_enabled = bool(req.ha_ssl_sync_enabled)
    if req.ha_group is not None:
        node.ha_group = req.ha_group.strip() if req.ha_group.strip() else None
    if req.ha_weight is not None:
        node.ha_weight = max(1, min(10000, int(req.ha_weight)))
    db.commit()
    db.refresh(node)
    return serialize_peer_remote_node(node)

@app.post("/api/peers/remote-nodes/{node_id}/sync")
def sync_peer_remote_node_endpoint(node_id: int, db: Session = Depends(get_db)):
    node = db.query(PeerRemoteNode).get(node_id)
    if not node:
        raise HTTPException(status_code=404, detail="Remote node not found")
    peer_manager.sync_remote_node(node.id, db)
    db.refresh(node)
    return serialize_peer_remote_node(node)

@app.delete("/api/peers/remote-nodes/{node_id}")
def delete_peer_remote_node(node_id: int, db: Session = Depends(get_db)):
    node = db.query(PeerRemoteNode).get(node_id)
    if not node:
        raise HTTPException(status_code=404, detail="Remote node not found")
    db.delete(node)
    db.commit()
    return {"detail": "Remote node deleted"}
# --- Resource Locks Endpoints ---
@app.get("/api/resources/locks")
def get_resource_locks_endpoint(
    peer_node_id: Optional[int] = None,
    service_id: Optional[int] = None,
    db: Session = Depends(get_db)
):
    from core.resource_lock_manager import resource_lock_manager
    local_locks = resource_lock_manager.get_active_locks()
    if peer_node_id:
        from core.peer_manager import peer_manager
        remote_locks = peer_manager.get_remote_resource_locks(db, peer_node_id, service_id)
        return {"locks": remote_locks}
    return {"locks": local_locks}


# ── PipeWire Network Audit & Multicast Collision Guard ────────────────
class MulticastValidationRequest(BaseModel):
    service_id: Optional[int] = None
    sink_id: Optional[str] = None
    multicast_ip: str
    rtp_port: int = 5004


@app.get("/api/pipewire/network-audit")
def get_pipewire_network_audit(
    user: str = Depends(verify_token),
    db: Session = Depends(get_db)
) -> dict:
    """Audita interfaces de red del host, prefijos multicast canónicos, flujos activos y capacidades PTP."""
    try:
        from core.pipewire_config import PipeWireConfigGenerator
        from core.network_inspector import audit_pipewire_network_capabilities
    except ImportError:
        from backend.core.pipewire_config import PipeWireConfigGenerator
        from backend.core.network_inspector import audit_pipewire_network_capabilities

    audit_data = audit_pipewire_network_capabilities()

    # Enriquecer interfaces con prefijo base multicast canónico según su IPv4
    for iface in audit_data.get("interfaces", []):
        iface["canonical_base_multicast_prefix"] = PipeWireConfigGenerator.get_canonical_base_multicast_prefix(iface.get("ip"))

    try:
        audit_data["hostname"] = socket.gethostname().split(".")[0]
    except Exception:
        audit_data["hostname"] = "host"

    # Enumerar flujos activos multicast configurados en la BD
    active_streams = []
    try:
        from database.models import Service
        pw_services = db.query(Service).filter(Service.service_type == "pipewire_hub").all()
        for svc in pw_services:
            cfg = svc.config or {}
            for s in cfg.get("virtual_sinks", []):
                if s.get("aes67_enabled"):
                    active_streams.append({
                        "service_id": svc.id,
                        "service_name": svc.name,
                        "sink_id": s.get("id"),
                        "sink_name": s.get("name") or s.get("id"),
                        "multicast_ip": s.get("multicast_ip"),
                        "rtp_port": int(s.get("rtp_port", 5004)),
                        "sap_name": s.get("sap_name")
                    })
    except Exception as e:
        logger.warning(f"Error enumerating active pipewire streams: {e}")

    audit_data["active_streams"] = active_streams
    return audit_data


@app.get("/api/pipewire/aoip-discovery")
async def get_aoip_discovery(
    service_id: Optional[int] = None,
    user: str = Depends(verify_token),
    db: Session = Depends(get_db)
) -> dict:
    """
    Returns real-time discovered SAP streams and PTP status from active AoIpDiscoverySupervisor instances.
    """
    if service_id is not None:
        sup = process_manager.get_or_create_aoip_discovery_supervisor(int(service_id))
        if sup:
            return sup.get_discovery_status()

    active_sups = list(process_manager.aoip_discovery_supervisors.values())
    if active_sups:
        return active_sups[0].get_discovery_status()

    from database.models import Service
    pw_services = db.query(Service).filter(Service.service_type == "pipewire_hub").all()
    for svc in pw_services:
        if svc.id in process_manager.processes or svc.status == "running":
            sup = process_manager.get_or_create_aoip_discovery_supervisor(svc.id)
            if sup:
                return sup.get_discovery_status()

    return {
        "hub_id": service_id,
        "running": False,
        "interface": None,
        "ip": None,
        "ptp_status": {"detected": False, "source_ip": None, "local_ptp4l_role": "INACTIVE"},
        "discovered_streams": [],
        "remote_sinks_status": []
    }


@app.post("/api/pipewire/validate-multicast")
def validate_multicast_route(
    payload: MulticastValidationRequest,
    user: str = Depends(verify_token),
    db: Session = Depends(get_db)
) -> dict:
    """Valida sintaxis, rango estándar AoIP/AES67 y ausencia de colisiones en la red local."""
    ip = (payload.multicast_ip or "").strip()
    port = int(payload.rtp_port or 5004)

    # 1. Validación de formato IPv4
    parts = ip.split(".")
    if len(parts) != 4 or not all(p.isdigit() and 0 <= int(p) <= 255 for p in parts):
        return {
            "valid": False,
            "in_aes67_range": False,
            "is_reserved": False,
            "collision": False,
            "message": "Invalid IPv4 address format"
        }

    octets = [int(p) for p in parts]
    first = octets[0]

    # 2. Rango multicast general (224.0.0.0 - 239.255.255.255)
    if not (224 <= first <= 239):
        return {
            "valid": False,
            "in_aes67_range": False,
            "is_reserved": False,
            "collision": False,
            "message": "IP address is outside the multicast range (224.0.0.0 - 239.255.255.255)"
        }

    # 3. Rango de control reservado: 224.0.0.0/24 (SAP, PTP, IGMP, OSPF, etc.)
    is_reserved = (octets[0] == 224 and octets[1] == 0 and octets[2] == 0)

    # 4. Rango estándar AoIP / AES67 (RFC 2365 / AES67: 239.69.0.0/16)
    in_aes67_range = (octets[0] == 239 and octets[1] == 69)

    # 5. Detección de colisiones contra servicios de la base de datos
    collision = False
    collision_details = None
    advisory_same_ip = False

    from database.models import Service
    pw_services = db.query(Service).filter(Service.service_type == "pipewire_hub").all()
    for svc in pw_services:
        cfg = svc.config or {}
        for s in cfg.get("virtual_sinks", []):
            if not s.get("aes67_enabled"):
                continue

            # Omitir el mismo sink del mismo servicio si se está editando
            if payload.service_id and svc.id == payload.service_id and payload.sink_id and s.get("id") == payload.sink_id:
                continue

            s_ip = (s.get("multicast_ip") or "").strip()
            s_port = int(s.get("rtp_port", 5004))

            if s_ip == ip:
                if s_port == port:
                    collision = True
                    collision_details = f"Collides with service '{svc.name}' (sink '{s.get('name') or s.get('id')}') on {ip}:{port}"
                    break
                else:
                    advisory_same_ip = True

        if collision:
            break

    message = "OK"
    if is_reserved:
        message = "Warning: 224.0.0.0/24 is reserved for local network control protocols (SAP, PTP, IGMP). Do not stream audio here."
    elif collision:
        message = collision_details
    elif advisory_same_ip:
        message = f"Notice: IP {ip} is already used with a different port. L2 IGMP snooping switches cannot filter streams by UDP port."

    return {
        "valid": not is_reserved and not collision,
        "in_aes67_range": in_aes67_range,
        "is_reserved": is_reserved,
        "collision": collision,
        "collision_details": collision_details,
        "advisory_same_ip": advisory_same_ip,
        "message": message
    }


# ═══════════════════════════════════════════════════════════════════════════════
# HIGH AVAILABILITY (HA-1) ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════

class HATriggerCreate(BaseModel):
    key: str
    name: str
    trigger_type: str = "ip_presence"
    target_ip: Optional[str] = None
    interface_name: Optional[str] = None
    hold_off_seconds: int = 3
    demote_grace_seconds: int = 1
    flap_window_seconds: int = 300
    flap_threshold: int = 4
    health_enabled: bool = True
    election_heartbeat_interval_seconds: int = 2
    election_lease_ttl_seconds: int = 10
    election_preempt: bool = False
    election_peer_ids: Optional[List[int]] = None


class HATriggerUpdate(BaseModel):
    name: Optional[str] = None
    trigger_type: Optional[str] = None
    target_ip: Optional[str] = None
    interface_name: Optional[str] = None
    hold_off_seconds: Optional[int] = None
    demote_grace_seconds: Optional[int] = None
    flap_window_seconds: Optional[int] = None
    flap_threshold: Optional[int] = None
    health_enabled: Optional[bool] = None
    election_heartbeat_interval_seconds: Optional[int] = None
    election_lease_ttl_seconds: Optional[int] = None
    election_preempt: Optional[bool] = None
    election_peer_ids: Optional[List[int]] = None


class HATriggerSignalRequest(BaseModel):
    state: str
    force: bool = False


class HATriggerStepDownRequest(BaseModel):
    reason: str = "manual"


def _validate_ha_trigger_payload(
    key: str,
    name: str,
    trigger_type: str,
    target_ip: Optional[str],
    interface_name: Optional[str],
    hold_off_seconds: int,
    demote_grace_seconds: int,
    flap_window_seconds: int,
    flap_threshold: int,
    election_heartbeat_interval_seconds: int = 2,
    election_lease_ttl_seconds: int = 10,
    election_preempt: bool = False,
    election_peer_ids: Optional[List[int]] = None,
) -> dict:
    import ipaddress as _ipaddr
    import re as _re

    clean_key = str(key or "").strip().lower()
    if not _re.match(r"^[a-z0-9][a-z0-9_-]{0,62}$", clean_key):
        raise HTTPException(
            status_code=400,
            detail="Trigger key must match ^[a-z0-9][a-z0-9_-]{0,62}$ (lowercase alphanumeric, '-' or '_').",
        )
    clean_name = str(name or "").strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="Trigger name cannot be empty.")

    t_type = str(trigger_type or "").strip().lower()
    if t_type not in ("ip_presence", "external_signal", "cluster_election"):
        raise HTTPException(
            status_code=400,
            detail="trigger_type must be 'ip_presence', 'external_signal', or 'cluster_election'.",
        )

    norm_ip: Optional[str] = None
    if t_type == "ip_presence":
        raw_ip = str(target_ip or "").strip().split("/")[0]
        if not raw_ip:
            raise HTTPException(status_code=400, detail="target_ip is required for 'ip_presence' triggers.")
        try:
            norm_ip = str(_ipaddr.ip_address(raw_ip))
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid IP address for target_ip: '{raw_ip}'")

    hold = int(hold_off_seconds)
    demote = int(demote_grace_seconds)
    flap_win = int(flap_window_seconds)
    flap_thr = int(flap_threshold)
    if hold < 0 or hold > 300:
        raise HTTPException(status_code=400, detail="hold_off_seconds must be between 0 and 300.")
    if demote < 0 or demote > hold:
        raise HTTPException(status_code=400, detail="demote_grace_seconds must be between 0 and hold_off_seconds.")
    if flap_win < 10 or flap_win > 3600:
        raise HTTPException(status_code=400, detail="flap_window_seconds must be between 10 and 3600.")
    if flap_thr < 2 or flap_thr > 50:
        raise HTTPException(status_code=400, detail="flap_threshold must be between 2 and 50.")

    hb = int(election_heartbeat_interval_seconds)
    ttl = int(election_lease_ttl_seconds)
    if t_type == "cluster_election":
        if hb < 1 or hb > 10:
            raise HTTPException(status_code=400, detail="election_heartbeat_interval_seconds must be between 1 and 10.")
        if ttl < 6 or ttl > 60:
            raise HTTPException(status_code=400, detail="election_lease_ttl_seconds must be between 6 and 60.")
        if ttl < 3 * hb:
            raise HTTPException(
                status_code=400,
                detail="election_lease_ttl_seconds must be >= 3 * election_heartbeat_interval_seconds.",
            )
        if ttl <= demote:
            raise HTTPException(
                status_code=400,
                detail="election_lease_ttl_seconds must be strictly greater than demote_grace_seconds to guarantee zero overlap.",
            )

    clean_peer_ids: Optional[List[int]] = None
    if election_peer_ids is not None:
        if not isinstance(election_peer_ids, list):
            raise HTTPException(status_code=400, detail="election_peer_ids must be a list of peer IDs or null.")
        parsed_ids: List[int] = []
        for pid in election_peer_ids:
            try:
                ival = int(pid)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail=f"Invalid peer ID in election_peer_ids: {pid}")
            if ival <= 0:
                raise HTTPException(status_code=400, detail=f"Peer ID must be positive: {pid}")
            if ival not in parsed_ids:
                parsed_ids.append(ival)
        clean_peer_ids = parsed_ids if parsed_ids else None

    clean_iface = str(interface_name or "").strip() or None
    return {
        "key": clean_key,
        "name": clean_name,
        "trigger_type": t_type,
        "target_ip": norm_ip,
        "interface_name": clean_iface,
        "hold_off_seconds": hold,
        "demote_grace_seconds": demote,
        "flap_window_seconds": flap_win,
        "flap_threshold": flap_thr,
        "election_heartbeat_interval_seconds": hb,
        "election_lease_ttl_seconds": ttl,
        "election_preempt": bool(election_preempt),
        "election_peer_ids": clean_peer_ids,
    }


def _find_serialized_trigger(db: Session, key: str) -> dict:
    for item in ha_manager.get_all_trigger_statuses(db):
        if item["key"] == key:
            return item
    raise HTTPException(status_code=404, detail=f"HA trigger '{key}' not found")


@app.get("/api/ha/triggers")
def list_ha_triggers(db: Session = Depends(get_db)):
    return ha_manager.get_all_trigger_statuses(db)


@app.post("/api/ha/triggers")
def create_ha_trigger(req: HATriggerCreate, request: Request, db: Session = Depends(get_db)):
    from database.models import HATrigger

    cleaned = _validate_ha_trigger_payload(
        key=req.key,
        name=req.name,
        trigger_type=req.trigger_type,
        target_ip=req.target_ip,
        interface_name=req.interface_name,
        hold_off_seconds=req.hold_off_seconds,
        demote_grace_seconds=req.demote_grace_seconds,
        flap_window_seconds=req.flap_window_seconds,
        flap_threshold=req.flap_threshold,
        election_heartbeat_interval_seconds=req.election_heartbeat_interval_seconds,
        election_lease_ttl_seconds=req.election_lease_ttl_seconds,
        election_preempt=req.election_preempt,
        election_peer_ids=req.election_peer_ids,
    )
    if db.query(HATrigger).filter(HATrigger.key == cleaned["key"]).first():
        raise HTTPException(status_code=409, detail=f"HA trigger '{cleaned['key']}' already exists.")

    trig = HATrigger(
        **cleaned,
        health_enabled=bool(req.health_enabled),
        last_state="standby",
    )
    db.add(trig)
    db.commit()
    ha_manager.initialize_triggers_sync()

    actor_info = audit_logger.extract_actor_info(request)
    audit_logger.log(
        action="HA_TRIGGER_CREATE",
        target_type="system",
        target_id=cleaned["key"],
        target_name=cleaned["name"],
        channel=actor_info["channel"],
        username=actor_info["username"],
        ip_address=actor_info["ip_address"],
        details=f"Created HA trigger '{cleaned['key']}' ({cleaned['trigger_type']})",
    )
    return _find_serialized_trigger(db, cleaned["key"])


@app.put("/api/ha/triggers/{key}")
def update_ha_trigger(key: str, req: HATriggerUpdate, request: Request, db: Session = Depends(get_db)):
    from database.models import HATrigger

    trig = db.query(HATrigger).filter(HATrigger.key == key).first()
    if not trig:
        raise HTTPException(status_code=404, detail=f"HA trigger '{key}' not found")

    cleaned = _validate_ha_trigger_payload(
        key=trig.key,
        name=req.name if req.name is not None else trig.name,
        trigger_type=req.trigger_type if req.trigger_type is not None else trig.trigger_type,
        target_ip=req.target_ip if req.target_ip is not None else trig.target_ip,
        interface_name=req.interface_name if req.interface_name is not None else trig.interface_name,
        hold_off_seconds=req.hold_off_seconds if req.hold_off_seconds is not None else trig.hold_off_seconds,
        demote_grace_seconds=req.demote_grace_seconds if req.demote_grace_seconds is not None else trig.demote_grace_seconds,
        flap_window_seconds=req.flap_window_seconds if req.flap_window_seconds is not None else trig.flap_window_seconds,
        flap_threshold=req.flap_threshold if req.flap_threshold is not None else trig.flap_threshold,
        election_heartbeat_interval_seconds=(
            req.election_heartbeat_interval_seconds
            if req.election_heartbeat_interval_seconds is not None
            else getattr(trig, "election_heartbeat_interval_seconds", 2)
        ),
        election_lease_ttl_seconds=(
            req.election_lease_ttl_seconds
            if req.election_lease_ttl_seconds is not None
            else getattr(trig, "election_lease_ttl_seconds", 10)
        ),
        election_preempt=(
            req.election_preempt
            if req.election_preempt is not None
            else getattr(trig, "election_preempt", False)
        ),
        election_peer_ids=(
            req.election_peer_ids
            if "election_peer_ids" in req.model_fields_set
            else getattr(trig, "election_peer_ids", None)
        ),
    )
    trig.name = cleaned["name"]
    trig.trigger_type = cleaned["trigger_type"]
    trig.target_ip = cleaned["target_ip"]
    trig.interface_name = cleaned["interface_name"]
    trig.hold_off_seconds = cleaned["hold_off_seconds"]
    trig.demote_grace_seconds = cleaned["demote_grace_seconds"]
    trig.flap_window_seconds = cleaned["flap_window_seconds"]
    trig.flap_threshold = cleaned["flap_threshold"]
    trig.election_heartbeat_interval_seconds = cleaned["election_heartbeat_interval_seconds"]
    trig.election_lease_ttl_seconds = cleaned["election_lease_ttl_seconds"]
    trig.election_preempt = cleaned["election_preempt"]
    trig.election_peer_ids = cleaned["election_peer_ids"]
    if req.health_enabled is not None:
        trig.health_enabled = bool(req.health_enabled)

    db.commit()
    ha_manager.initialize_triggers_sync()

    actor_info = audit_logger.extract_actor_info(request)
    audit_logger.log(
        action="HA_TRIGGER_UPDATE",
        target_type="system",
        target_id=trig.key,
        target_name=trig.name,
        channel=actor_info["channel"],
        username=actor_info["username"],
        ip_address=actor_info["ip_address"],
        details=f"Updated HA trigger '{trig.key}'",
    )
    return _find_serialized_trigger(db, trig.key)


@app.delete("/api/ha/triggers/{key}")
def delete_ha_trigger(key: str, request: Request, db: Session = Depends(get_db)):
    from database.models import HATrigger

    trig = db.query(HATrigger).filter(HATrigger.key == key).first()
    if not trig:
        raise HTTPException(status_code=404, detail=f"HA trigger '{key}' not found")

    in_use_services = (
        db.query(MediaProcess)
        .filter(MediaProcess.ha_enabled == True, MediaProcess.ha_trigger_key == key)
        .count()
    )
    settings = db.query(SystemSettings).first()
    in_use_ssl = bool(settings and getattr(settings, "ha_ssl_trigger_key", None) == key)
    if in_use_services > 0 or in_use_ssl:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "HA_TRIGGER_IN_USE",
                "message": f"HA trigger '{key}' is currently referenced by {in_use_services} service(s)"
                + (" and SSL cluster ownership" if in_use_ssl else ""),
                "services_count": in_use_services,
                "ssl_owner": in_use_ssl,
            },
        )

    # Scrub any legacy stale ha_trigger_key references left on HA-disabled services
    db.query(MediaProcess).filter(
        MediaProcess.ha_enabled == False,
        MediaProcess.ha_trigger_key == key,
    ).update({"ha_trigger_key": None}, synchronize_session=False)

    trig_name = trig.name
    db.delete(trig)
    db.commit()
    ha_manager._runtime.pop(key, None)

    actor_info = audit_logger.extract_actor_info(request)
    audit_logger.log(
        action="HA_TRIGGER_DELETE",
        target_type="system",
        target_id=key,
        target_name=trig_name,
        channel=actor_info["channel"],
        username=actor_info["username"],
        ip_address=actor_info["ip_address"],
        details=f"Deleted HA trigger '{key}'",
    )
    return {"deleted": True, "key": key}


@app.post("/api/ha/triggers/{key}/signal")
async def signal_ha_trigger(key: str, req: HATriggerSignalRequest, db: Session = Depends(get_db)):
    from database.models import HATrigger

    trig = db.query(HATrigger).filter(HATrigger.key == key).first()
    if not trig:
        raise HTTPException(status_code=404, detail=f"HA trigger '{key}' not found")
    if trig.trigger_type != "external_signal":
        raise HTTPException(
            status_code=400,
            detail=f"Trigger '{key}' is of type '{trig.trigger_type}'; only 'external_signal' triggers accept signal overrides.",
        )

    target_state = str(req.state or "").strip().lower()
    if target_state not in ("active", "standby"):
        raise HTTPException(status_code=400, detail="state must be 'active' or 'standby'")

    res = await ha_manager.set_external_signal(
        key,
        target_state,
        force=bool(req.force),
        channel="local_gui",
        username="admin",
    )
    return {
        **res,
        "state": res.get("committed_state", target_state),
        "trigger": _find_serialized_trigger(db, key),
    }


@app.post("/api/ha/triggers/{key}/step-down")
async def step_down_ha_trigger(
    key: str,
    request: Request,
    req: Optional[HATriggerStepDownRequest] = None,
    db: Session = Depends(get_db),
):
    from database.models import HATrigger

    trig = db.query(HATrigger).filter(HATrigger.key == key).first()
    if not trig:
        raise HTTPException(status_code=404, detail=f"HA trigger '{key}' not found")
    if trig.trigger_type != "cluster_election":
        raise HTTPException(
            status_code=400,
            detail=f"Trigger '{key}' is of type '{trig.trigger_type}'; only 'cluster_election' triggers support step-down.",
        )

    actor_info = audit_logger.extract_actor_info(request)
    reason = str(req.reason if req else "manual").strip() or "manual"
    res = await ha_manager.step_down_trigger(
        key,
        actor=actor_info.get("username") or "admin",
        reason=reason,
    )
    if res.get("status") == "NOT_FOUND":
        raise HTTPException(status_code=404, detail=res.get("detail") or "Trigger not found")
    return {
        **res,
        "trigger": _find_serialized_trigger(db, key),
    }


@app.get("/api/ha/election/status")
def get_ha_election_status(db: Session = Depends(get_db)):
    try:
        from core.ha_replication import get_local_ha_node_info, get_local_ha_weight
    except ImportError:
        from backend.core.ha_replication import get_local_ha_node_info, get_local_ha_weight

    local_nid, _ = get_local_ha_node_info(db)
    local_w = get_local_ha_weight(db)
    all_triggers = [
        t for t in ha_manager.get_all_trigger_statuses(db)
        if t.get("trigger_type") == "cluster_election"
    ]
    voter_state = ha_election_coordinator.get_voter_status(local_node_id=local_nid, local_role="member")
    return {
        "ha_node_id": local_nid,
        "ha_weight": local_w,
        "triggers": all_triggers,
        "voter": voter_state,
    }


@app.get("/api/ha/triggers/{key}/keepalived-template")
def get_keepalived_template_endpoint(
    key: str,
    virtual_router_id: int = 51,
    priority: Optional[int] = None,
    state: str = "BACKUP",
    db: Session = Depends(get_db),
):
    from database.models import HATrigger

    trig = db.query(HATrigger).filter(HATrigger.key == key).first()
    if not trig:
        raise HTTPException(status_code=404, detail=f"HA trigger '{key}' not found")
    settings = db.query(SystemSettings).first()
    eff_priority = priority if priority is not None else int(getattr(settings, "ha_weight", 100) or 100)
    template = ha_manager.render_keepalived_template(
        trig,
        virtual_router_id=max(1, min(255, int(virtual_router_id))),
        priority=max(1, min(254, eff_priority)),
        state=state,
    )
    return {"trigger_key": key, "template": template}


@app.get("/api/ha/kernel-advisor")
def get_ha_kernel_advisor(db: Session = Depends(get_db)):
    return ha_manager.get_kernel_advisor(db)


@app.get("/api/ha/status")
def get_ha_status(db: Session = Depends(get_db)):
    settings = db.query(SystemSettings).first()
    ssl_peers = [
        {
            "id": n.id,
            "name": n.name,
            "status": n.status,
            "allow_ha_replication": bool(getattr(n, "allow_ha_replication", False)),
            "ha_ssl_sync_enabled": bool(getattr(n, "ha_ssl_sync_enabled", False)),
            "ha_group": getattr(n, "ha_group", None),
            "ha_weight": int(getattr(n, "ha_weight", 100) or 100),
            "last_seen": n.last_seen.isoformat() + "Z" if n.last_seen else None,
        }
        for n in db.query(PeerRemoteNode).order_by(PeerRemoteNode.id).all()
        if str(getattr(n, "node_role", "member") or "member").lower() != "voter_only"
        and (bool(getattr(n, "allow_ha_replication", False)) or bool(getattr(n, "ha_ssl_sync_enabled", False)))
    ]
    return {
        "ha_node_id": getattr(settings, "ha_node_id", None) if settings else None,
        "ha_weight": int(getattr(settings, "ha_weight", 100) or 100) if settings else 100,
        "ha_ssl_trigger_key": getattr(settings, "ha_ssl_trigger_key", None) if settings else None,
        "triggers": ha_manager.get_all_trigger_statuses(db),
        "kernel_advisor": ha_manager.get_kernel_advisor(db),
        "ssl_peers": ssl_peers,
    }


@app.post("/api/ha/ssl/sync-now")
async def sync_ha_ssl_now(db: Session = Depends(get_db)):
    _ensure_ha_ssl_owner_active(db, "SSL cluster push", "Push from the ACTIVE node.")
    summary = await ha_manager.push_ssl_to_ha_peers(db_session=db, force=True)
    return summary


@app.get("/api/ha/health/{trigger_key}")
def get_ha_trigger_health(trigger_key: str, db: Session = Depends(get_db)):
    status_code, payload = ha_manager.evaluate_trigger_health(db, trigger_key)
    return JSONResponse(status_code=int(status_code), content=payload)


class HaBuildToggleRequest(BaseModel):
    ha_enabled: bool


@app.post("/api/ha/builds/sync-now")
def sync_ha_builds_now(db: Session = Depends(get_db)):
    return peer_manager.push_ha_builds_to_peers(db_session=db, build_id=None)


@app.post("/api/ha/builds/{build_id}/toggle-ha")
def toggle_ha_build(build_id: int, body: HaBuildToggleRequest, request: Request, db: Session = Depends(get_db)):
    from core.ha_parity import compute_local_build_ha_state, resolve_service_build_id

    build = db.query(FfmpegBuild).filter(FfmpegBuild.id == build_id).first()
    if not build:
        raise HTTPException(status_code=404, detail="Build profile not found")

    want_ha = bool(body.ha_enabled)
    if want_ha:
        if (getattr(build, "source_type", "compiled") or "compiled") == "installed" or not bool(getattr(build, "is_managed", True)):
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "HA_BUILD_UNMANAGED_FORBIDDEN",
                    "message": "System ($PATH) installed binaries cannot be promoted to HA profiles. Use a managed Forge build.",
                },
            )
        if not getattr(build, "ha_build_uuid", None):
            build.ha_build_uuid = str(uuid.uuid4())
        build.ha_enabled = True
        build.ha_revision = max(1, int(getattr(build, "ha_revision", 0) or 0) + 1)
        st, st_err = compute_local_build_ha_state(build)
        build.ha_sync_state = st
        build.ha_sync_error = st_err
    else:
        blocking_svcs = []
        for svc in db.query(MediaProcess).filter(MediaProcess.ha_enabled == True).all():
            eff_bid = resolve_service_build_id(svc.service_type, svc.ffmpeg_build_id, svc.config)
            if eff_bid == build.id:
                blocking_svcs.append({"id": svc.id, "name": svc.name})
        if blocking_svcs:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "HA_BUILD_IN_USE",
                    "message": f"Build profile '{build.name}' is in use by {len(blocking_svcs)} HA service(s).",
                    "services": blocking_svcs,
                },
            )
        build.ha_enabled = False
        build.ha_sync_state = "synced"
        build.ha_sync_error = None

    db.commit()
    db.refresh(build)

    actor_info = audit_logger.extract_actor_info(request)
    audit_logger.log(
        action="HA_BUILD_SYNC",
        target_type="build",
        target_id=str(build.id),
        target_name=f"{build.name} ({build.software_type or 'ffmpeg'})",
        channel=actor_info["channel"],
        username=actor_info["username"],
        ip_address=actor_info["ip_address"],
        details=f"Set HA profile enabled={want_ha} (rev={build.ha_revision}, uuid={build.ha_build_uuid})",
    )

    sync_summary = None
    if want_ha:
        try:
            sync_summary = peer_manager.push_ha_builds_to_peers(db_session=db, build_id=build.id)
        except Exception as sync_err:
            logger.warning(f"Best-effort HA build push failed on toggle: {sync_err}")

    out = _serialize_build(build)
    if sync_summary is not None:
        out["sync_summary"] = sync_summary
    return out


@app.post("/api/ha/storages/{storage_id}/verify-shared")
def verify_ha_shared_storage(storage_id: int, db: Session = Depends(get_db)):
    from core.ha_parity import run_shared_canary_probe

    storage = db.query(Storage).filter(Storage.id == storage_id).first()
    if not storage:
        raise HTTPException(status_code=404, detail="Storage not found")

    settings = db.query(SystemSettings).first()
    origin_node_id = getattr(settings, "ha_node_id", None) if settings else None
    report = run_shared_canary_probe(
        db=db,
        storage=storage,
        peer_sender=peer_manager._send_rpc_to_node,
        origin_node_id=origin_node_id,
        require_write=True,
    )
    return report


@app.get("/api/ha/parity")
def get_ha_cluster_parity(refresh: bool = True, db: Session = Depends(get_db)):
    return peer_manager.get_cluster_parity(db_session=db, refresh_live=bool(refresh))


class HaLockTokenPayload(BaseModel):
    lock_token: Optional[str] = None
    force: bool = False
    allow_degraded: bool = True


class HaResolveConflictPayload(BaseModel):
    winner: Literal["local", "peer"] = "local"
    peer_id: Optional[int] = None


@app.get("/api/ha/services/status")
def get_ha_services_cluster_status(
    service_id: Optional[int] = Query(None),
    refresh: bool = Query(False),
    db: Session = Depends(get_db),
):
    return peer_manager.get_ha_service_cluster_status(
        db_session=db,
        service_id=service_id,
        refresh_live=bool(refresh),
    )


@app.post("/api/ha/services/sync-now")
def sync_ha_services_now(
    service_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
):
    return peer_manager.push_ha_service_to_peers(db_session=db, service_id=service_id)


@app.get("/api/ha/services/{service_id}/lock")
def get_ha_service_lock_status(service_id: int, db: Session = Depends(get_db)):
    svc = db.query(MediaProcess).get(service_id)
    if not svc:
        raise HTTPException(status_code=404, detail="Service not found")
    if not getattr(svc, "ha_enabled", False) or not getattr(svc, "ha_uuid", None):
        return {"ha_enabled": False, "lock": None}
    from core.ha_replication import get_local_active_lock

    return {
        "ha_enabled": True,
        "ha_uuid": svc.ha_uuid,
        "lock": get_local_active_lock(db, svc.ha_uuid),
    }


@app.post("/api/ha/services/{service_id}/lock/acquire")
def acquire_ha_service_lock_endpoint(
    service_id: int,
    request: Request,
    payload: Optional[HaLockTokenPayload] = None,
    db: Session = Depends(get_db),
):
    actor_info = audit_logger.extract_actor_info(request)
    res = peer_manager.acquire_ha_edit_lock(
        db_session=db,
        service_id=service_id,
        actor=actor_info.get("username") or "admin",
        allow_degraded=bool(payload.allow_degraded if payload else True),
    )
    if not res.get("granted", False):
        raise HTTPException(status_code=423, detail=res)
    return res


@app.post("/api/ha/services/{service_id}/lock/renew")
def renew_ha_service_lock_endpoint(
    service_id: int,
    payload: HaLockTokenPayload,
    db: Session = Depends(get_db),
):
    if not payload.lock_token:
        raise HTTPException(status_code=400, detail="lock_token is required")
    res = peer_manager.renew_ha_edit_lock(db_session=db, service_id=service_id, lock_token=payload.lock_token)
    if not res.get("granted", False):
        raise HTTPException(status_code=423, detail=res)
    return res


@app.post("/api/ha/services/{service_id}/lock/release")
def release_ha_service_lock_endpoint(
    service_id: int,
    payload: Optional[HaLockTokenPayload] = None,
    db: Session = Depends(get_db),
):
    res = peer_manager.release_ha_edit_lock(
        db_session=db,
        service_id=service_id,
        lock_token=payload.lock_token if payload else None,
        force=bool(payload.force if payload else False),
    )
    if not res.get("released", False):
        raise HTTPException(status_code=423, detail=res)
    return res


@app.post("/api/ha/services/{service_id}/preflight")
def run_ha_service_preflight_endpoint(service_id: int, db: Session = Depends(get_db)):
    svc = db.query(MediaProcess).get(service_id)
    if not svc:
        raise HTTPException(status_code=404, detail="Service not found")
    return peer_manager.run_ha_service_preflight(db_session=db, service_id=service_id)


@app.post("/api/ha/services/{service_id}/rolling-restart")
async def rolling_restart_ha_service_endpoint(
    service_id: int,
    request: Request,
    mode: Literal["auto", "reload", "restart"] = Query("auto"),
    db: Session = Depends(get_db),
):
    svc = db.query(MediaProcess).get(service_id)
    if not svc:
        raise HTTPException(status_code=404, detail="Service not found")
    actor_info = audit_logger.extract_actor_info(request)
    res = await peer_manager.execute_ha_rolling_restart(
        db_session=db,
        service_id=service_id,
        process_manager=process_manager,
        ha_manager=ha_manager,
        actor=actor_info.get("username") or "admin",
        mode=mode,
    )
    if res.get("status") == "ERROR":
        raise HTTPException(status_code=400, detail=res.get("detail", "Rolling restart error"))
    return res


@app.post("/api/ha/services/{service_id}/resolve-conflict")
def resolve_ha_service_conflict_endpoint(
    service_id: int,
    payload: HaResolveConflictPayload,
    request: Request,
    db: Session = Depends(get_db),
):
    actor_info = audit_logger.extract_actor_info(request)
    res = peer_manager.resolve_ha_service_conflict(
        db_session=db,
        service_id=service_id,
        winner=payload.winner,
        peer_id=payload.peer_id,
        actor=actor_info.get("username") or "admin",
    )
    if res.get("status") == "ERROR":
        raise HTTPException(status_code=400, detail=res.get("detail", "Failed to resolve HA conflict"))
    return res


# Mounting static files and SPA fallback
FRONTEND_DIST_DIR = os.getenv("FRONTEND_DIST_DIR")
if not FRONTEND_DIST_DIR:
    cand = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "frontend", "dist"))
    if os.path.exists(cand):
        FRONTEND_DIST_DIR = cand
    else:
        FRONTEND_DIST_DIR = os.path.abspath("../frontend/dist")

assets_dir = os.path.join(FRONTEND_DIST_DIR, "assets")
try:
    os.makedirs(assets_dir, exist_ok=True)
except Exception:
    pass

if os.path.exists(assets_dir):
    try:
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")
    except Exception as e:
        logger.warning(f"Could not mount static assets: {e}")

@app.get("/{catchall:path}")
@app.head("/{catchall:path}")
@app.options("/{catchall:path}")
def serve_spa(catchall: str, request: Request):
    req_path = "/" + catchall.lstrip("/")

    # Check HLS routes cache
    with _hls_routes_lock:
        active_hls_routes = list(_hls_routes_cache.items())

    # Sort descending by route prefix length for most specific prefix match
    active_hls_routes.sort(key=lambda item: len(item[0]), reverse=True)

    for route_prefix, storage_dir in active_hls_routes:
        if req_path == route_prefix or req_path.startswith(route_prefix + "/"):
            # Handle CORS preflight for HLS
            if request.method == "OPTIONS":
                return Response(
                    status_code=204,
                    headers={
                        "Access-Control-Allow-Origin": "*",
                        "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
                        "Access-Control-Allow-Headers": "*",
                        "Access-Control-Max-Age": "86400"
                    }
                )

            rel_file = req_path[len(route_prefix):].lstrip("/")
            if not rel_file:
                rel_file = "index.m3u8"

            target_file = os.path.normpath(os.path.join(storage_dir, rel_file))

            # Security: Prevent path traversal attacks outside storage directory
            try:
                if os.path.commonpath([target_file, storage_dir]) != storage_dir:
                    raise HTTPException(status_code=403, detail="Forbidden")
            except ValueError:
                raise HTTPException(status_code=403, detail="Forbidden")

            if not os.path.isfile(target_file):
                raise HTTPException(status_code=404, detail="HLS media not found")

            ext = os.path.splitext(target_file)[1].lower()
            if ext in [".m3u8"]:
                media_type = "application/vnd.apple.mpegurl"
                cache_control = "no-cache, no-store, must-revalidate"
            elif ext in [".ts"]:
                media_type = "video/MP2T"
                cache_control = "public, max-age=60"
            elif ext in [".m4s"]:
                media_type = "video/iso.segment"
                cache_control = "public, max-age=60"
            elif ext in [".mp4"]:
                media_type = "video/mp4"
                cache_control = "public, max-age=60"
            elif ext in [".key"]:
                media_type = "application/octet-stream"
                cache_control = "no-cache, no-store, must-revalidate"
            else:
                media_type = "application/octet-stream"
                cache_control = "public, max-age=60"

            hls_headers = {
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
                "Access-Control-Allow-Headers": "*",
                "Access-Control-Expose-Headers": "Content-Length, Content-Range",
                "Cache-Control": cache_control
            }

            if request.method == "HEAD":
                stat_res = os.stat(target_file)
                hls_headers["Content-Length"] = str(stat_res.st_size)
                return Response(status_code=200, media_type=media_type, headers=hls_headers)

            return FileResponse(
                target_file,
                media_type=media_type,
                headers=hls_headers
            )

    # Standard SPA / API handling
    api_prefixes = ["api", "ws", "settings", "login", "builds", "processes", "tasks", "sdks", "uploads", "system", "decklink", "magewell"]
    first_part = catchall.split("/")[0] if catchall else ""
    if first_part in api_prefixes:
        raise HTTPException(status_code=404, detail="Not Found")

    if request.method != "GET":
        raise HTTPException(status_code=405, detail="Method Not Allowed")

    index_path = os.path.join(FRONTEND_DIST_DIR, "index.html")
    if os.path.exists(index_path):
        return FileResponse(index_path)

    return HTMLResponse(
        content="<h1>FFmpeg-GUI Backend</h1><p>Frontend assets not found. Build the frontend or configure FRONTEND_DIST_DIR.</p>",
        status_code=200
    )
