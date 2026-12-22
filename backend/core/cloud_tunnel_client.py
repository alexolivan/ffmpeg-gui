"""CloudHub outbound reverse tunnel client and in-memory ASGI bridge."""

import os
import sys
import time
import json
import uuid
import hmac
import base64
import hashlib
import asyncio
import logging
from typing import Dict, Any, Optional, List, Tuple
from urllib.parse import urlparse
import urllib.request
import websockets

try:
    from version import __version__
    from database.models import SystemSettings
except ImportError:
    from backend.version import __version__
    from backend.database.models import SystemSettings
try:
    from core.auth_manager import auth_manager
except ImportError:
    from backend.core.auth_manager import auth_manager


logger = logging.getLogger("ffmpeg_gui.cloud_tunnel")
MAX_TUNNEL_FRAME_BYTES = 15_500_000
MAX_TUNNEL_WS_MESSAGE_BYTES = 16 * 1024 * 1024  # Match server --ws-max-size (16 MiB > 1 MiB websockets default)


def encode_body(data: Optional[bytes]) -> Optional[str]:
    if data is None:
        return None
    return base64.b64encode(data).decode("ascii")


def decode_body(data_b64: Optional[str]) -> Optional[bytes]:
    if data_b64 is None:
        return None
    return base64.b64decode(data_b64.encode("ascii"))


def get_loopback_ssl_context(parsed_url: Any) -> Optional[Any]:
    """Provide unverified SSL context for loopback/localhost or when CLOUDHUB_INSECURE_SSL=1."""
    if parsed_url.scheme in ("https", "wss"):
        hostname = (parsed_url.hostname or "").lower()
        if hostname in ("127.0.0.1", "localhost", "::1") or os.environ.get("CLOUDHUB_INSECURE_SSL") == "1":
            import ssl
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            return ctx
    return None


class CloudTunnelClient:
    """Outbound WebSocket client connecting to CloudHub with in-memory ASGI dispatch."""

    def __init__(self, asgi_app: Any, db_session_factory: Any):
        self.app = asgi_app
        self.db_session_factory = db_session_factory
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._ws: Optional[Any] = None
        self._connected = False
        self._revoked = False
        self._last_connected_at: Optional[float] = None
        self._last_error: Optional[str] = None
        self._active_ws_streams: Dict[str, asyncio.Queue] = {}
        self._active_http_streams: Dict[str, asyncio.Event] = {}

    def get_status(self) -> Dict[str, Any]:
        """Return real-time connection status for Web UI settings card."""
        with self.db_session_factory() as session:
            settings = session.query(SystemSettings).first()
            enabled = bool(settings.cloudhub_enabled) if settings else False
            hub_url = settings.cloudhub_url if settings else None
            node_id = settings.cloudhub_node_id if settings else None
            sso_enabled = bool(settings.cloudhub_sso_enabled) if settings else True
            org_name = settings.cloudhub_org_name if settings else None
            group_name = settings.cloudhub_group_name if settings else None

        return {
            "enabled": enabled,
            "connected": self._connected,
            "hub_url": hub_url,
            "node_id": node_id,
            "sso_enabled": sso_enabled,
            "org_name": org_name,
            "group_name": group_name,
            "last_connected_at": self._last_connected_at,
            "last_error": self._last_error,
            "version": __version__,
        }

    async def start(self) -> None:
        """Start the background tunnel daemon if enabled in settings."""
        self._loop = asyncio.get_running_loop()
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._connection_loop())
        logger.info("CloudTunnelClient daemon started")

    async def stop(self) -> None:
        """Stop tunnel connection and clean up."""
        self._running = False
        if self._ws:
            try:
                await self._ws.close()
            except Exception:
                pass
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        self._connected = False
        logger.info("CloudTunnelClient daemon stopped")

    def enroll(self, hub_url: str, enrollment_token: str) -> Dict[str, Any]:
        """
        Synchronously exchange an enrollment token with CloudHub and configure settings.
        """
        hub_url_clean = hub_url.strip().rstrip("/")
        enroll_endpoint = f"{hub_url_clean}/api/edge/enroll"

        with self.db_session_factory() as session:
            settings = session.query(SystemSettings).first()
            node_name = (settings.node_name if settings else None) or "FFmpeg Appliance"
            icon_data = None
            logo_path = settings.logo_path if settings else None
            logo_text = settings.logo_text if settings else None
            if logo_path and os.path.isfile(logo_path):
                try:
                    with open(logo_path, "rb") as f:
                        b64_logo = base64.b64encode(f.read()).decode("ascii")
                        icon_data = f"data:image/png;base64,{b64_logo}"
                except Exception:
                    pass
            if not icon_data and logo_text:
                icon_data = logo_text.strip().upper()

        payload = {
            "token": enrollment_token.strip(),
            "name": node_name,
            "icon_data": icon_data,
            "current_version": __version__,
        }

        req = urllib.request.Request(
            enroll_endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        ssl_ctx = get_loopback_ssl_context(urlparse(hub_url_clean))
        try:
            with urllib.request.urlopen(req, timeout=10.0, context=ssl_ctx) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8")
            try:
                err_json = json.loads(err_body)
                msg = err_json.get("detail", str(e))
            except Exception:
                msg = f"HTTP {e.code}: {e.reason}"
            raise ConnectionError(f"CloudHub enrollment failed: {msg}")
        except Exception as e:
            raise ConnectionError(f"Cannot reach CloudHub at {hub_url_clean}: {e}")

        # Save credentials to database
        with self.db_session_factory() as session:
            settings = session.query(SystemSettings).first()
            if not settings:
                settings = SystemSettings()
                session.add(settings)
            settings.cloudhub_url = hub_url_clean
            settings.cloudhub_node_id = data["node_id"]
            settings.cloudhub_tunnel_secret = data["tunnel_secret"]
            settings.cloudhub_enabled = True
            settings.cloudhub_org_name = str(data.get("org_id", ""))
            settings.cloudhub_group_name = str(data.get("group_id", "")) if data.get("group_id") else None
            session.commit()

        logger.info(
            "Successfully enrolled to CloudHub '%s' as node ID: %s",
            hub_url_clean,
            data["node_id"],
        )
        return data

    async def send_unlink_notify(self) -> None:
        """Send voluntary unlink notification frame to CloudHub before closing."""
        if self._ws and self._connected:
            try:
                frame = {
                    "type": "unlink_notify",
                    "reason": "unlinked_by_owner",
                }
                await self._ws.send(json.dumps(frame))
                await asyncio.sleep(0.05)
            except Exception as e:
                logger.debug("Failed to send unlink_notify frame: %s", e)

    def _record_revocation_audit(self, reason: str) -> None:
        """Record audit event when CloudHub revokes node enrollment."""
        try:
            try:
                from core.audit_logger import audit_logger
            except ImportError:
                from backend.core.audit_logger import audit_logger
            audit_logger.log(
                action="CLOUDHUB_REVOKED",
                target_type="settings",
                target_id="cloudhub",
                target_name="CloudHub",
                channel="cloudhub",
                username="cloudhub_admin",
                details=f"Appliance enrollment revoked by CloudHub: {reason}",
            )
        except Exception as exc:
            logger.debug("Failed to write audit log for cloudhub revocation: %s", exc)

    def disconnect_hub(self) -> None:
        """Clear enrollment credentials and disable tunnel."""
        with self.db_session_factory() as session:
            settings = session.query(SystemSettings).first()
            if settings:
                settings.cloudhub_enabled = False
                settings.cloudhub_node_id = None
                settings.cloudhub_tunnel_secret = None
                settings.cloudhub_org_name = None
                settings.cloudhub_group_name = None
                session.commit()
        self._connected = False
        logger.info("Unlinked and disconnected from CloudHub")

    def _verify_sso_assertion(
        self, assertion: Optional[str], tunnel_secret: str, sso_enabled: bool
    ) -> bool:
        """
        Validate HMAC-SHA256 assertion signature and timestamp window (60s).
        Format: {node_id}:{username}:{timestamp}:{expiry}:{sig}
        """
        if not assertion or not sso_enabled or not tunnel_secret:
            return False

        try:
            parts = assertion.split(":")
            if len(parts) != 5:
                return False

            node_id, username, ts_str, exp_str, signature = parts
            now = int(time.time())
            exp = int(exp_str)
            ts = int(ts_str)

            # Check expiration and timestamp freshness
            if now > exp or (now - ts) > 60:
                return False

            payload = f"{node_id}:{username}:{ts_str}:{exp_str}"
            expected_sig = hmac.new(
                tunnel_secret.encode("utf-8"),
                payload.encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()

            return hmac.compare_digest(expected_sig, signature)
        except Exception as err:
            logger.debug("SSO assertion validation error: %s", err)
            return False

    def _verify_authz_assertion(
        self, assertion: Optional[str], tunnel_secret: str
    ) -> Optional[Dict[str, Any]]:
        """
        Validate HMAC-SHA256 capability claims assertion and return decoded claims.
        Format: {node_id}:{username}:{claims_b64}:{timestamp}:{expiry}:{sig}
        """
        if not assertion or not tunnel_secret:
            return None

        try:
            parts = assertion.split(":")
            if len(parts) != 6:
                return None

            node_id, username, claims_b64, ts_str, exp_str, signature = parts
            now = int(time.time())
            ts = int(ts_str)
            exp = int(exp_str)

            if now > exp or abs(now - ts) > 60:
                return None

            payload = f"{node_id}:{username}:{claims_b64}:{ts_str}:{exp_str}"
            expected_sig = hmac.new(
                tunnel_secret.encode("utf-8"),
                payload.encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()

            if not hmac.compare_digest(expected_sig, signature):
                return None

            padded = claims_b64 + "=" * (-len(claims_b64) % 4)
            claims = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
            if not isinstance(claims, dict):
                return None
            return claims
        except Exception as err:
            logger.debug("Authz assertion validation error: %s", err)
            return None

    def _prepare_asgi_headers_and_state(
        self,
        headers_dict: Dict[str, str],
        frame: Dict[str, Any],
        tunnel_secret: str,
        sso_enabled: bool,
    ) -> Tuple[List[Tuple[bytes, bytes]], Dict[str, Any]]:
        """Strip untrusted identity/claim headers and populate trusted ASGI state after HMAC check."""
        untrusted = {
            "x-authenticated-user",
            "x-authenticated-channel",
            "x-cloudhub-claims",
            "x-cloudhub-stream",
        }
        asgi_headers: List[Tuple[bytes, bytes]] = []
        for k, v in headers_dict.items():
            if k.lower() in untrusted:
                continue
            asgi_headers.append((k.lower().encode("latin1"), v.encode("latin1")))

        scope_state: Dict[str, Any] = {}
        sso_assertion = frame.get("sso_assertion")
        authz_assertion = frame.get("authz_assertion")

        if self._verify_sso_assertion(sso_assertion, tunnel_secret, sso_enabled):
            username = sso_assertion.split(":")[1] if sso_assertion else "cloudhub_operator"
            with self.db_session_factory() as session:
                settings = session.query(SystemSettings).first()
                gui_password = settings.gui_password if settings else None

            current_pw = gui_password or ""
            ephemeral_token = auth_manager.create_session(
                current_password=current_pw, expiry_seconds=60
            )

            cookie_header = f"gui_session={ephemeral_token}"
            asgi_headers.append((b"cookie", cookie_header.encode("latin1")))
            asgi_headers.append(
                (b"authorization", f"Bearer {ephemeral_token}".encode("latin1"))
            )
            asgi_headers.append((b"x-authenticated-user", username.encode("latin1")))
            asgi_headers.append((b"x-authenticated-channel", b"cloudhub"))

            scope_state["authenticated_channel"] = "cloudhub"
            scope_state["authenticated_user"] = username

            if authz_assertion is not None:
                verified_claims = self._verify_authz_assertion(authz_assertion, tunnel_secret)
                if verified_claims is not None:
                    scope_state["authz_claims"] = verified_claims
                else:
                    # Fail closed on tampered/expired authz assertion
                    scope_state["authz_claims"] = {
                        "user": username,
                        "channel": "cloudhub",
                        "scopes": {"dashboard": "none", "hardware": "none", "media": "none", "settings": "none", "forge": "none", "processes": {"default": "none"}},
                    }

        if bool(frame.get("supports_stream", False)):
            asgi_headers.append((b"x-cloudhub-stream", b"1"))

        return asgi_headers, scope_state

    async def _connection_loop(self) -> None:
        """Main outbound connection loop with exponential backoff."""
        backoff = 1.0
        while self._running:
            with self.db_session_factory() as session:
                settings = session.query(SystemSettings).first()
                if not settings or not settings.cloudhub_enabled:
                    await asyncio.sleep(2.0)
                    continue

                hub_url = settings.cloudhub_url
                node_id = settings.cloudhub_node_id
                tunnel_secret = settings.cloudhub_tunnel_secret
                sso_enabled = bool(settings.cloudhub_sso_enabled)

            if not hub_url or not node_id or not tunnel_secret:
                await asyncio.sleep(2.0)
                continue

            # Convert http/https URL to ws/wss URL
            parsed = urlparse(hub_url)
            ws_scheme = "wss" if parsed.scheme == "https" else "ws"
            netloc = parsed.netloc or parsed.path
            ws_url = f"{ws_scheme}://{netloc}/api/edge/tunnel"

            now_ts = str(int(time.time()))
            sig = hmac.new(
                tunnel_secret.encode("utf-8"),
                f"{node_id}:{now_ts}".encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()

            headers = {
                "X-Node-ID": node_id,
                "X-Tunnel-Timestamp": now_ts,
                "X-Tunnel-Signature": sig,
            }

            # Fallback credentials in query parameters in case proxy/CDN strips X- headers
            ws_url = f"{ws_scheme}://{netloc}/api/edge/tunnel?node_id={node_id}&timestamp={now_ts}&signature={sig}"

            connect_kwargs: Dict[str, Any] = {
                "ping_interval": 20,
                "ping_timeout": 10,
                "max_size": MAX_TUNNEL_WS_MESSAGE_BYTES,
            }
            ws_ssl = get_loopback_ssl_context(parsed)
            if ws_ssl is not None:
                connect_kwargs["ssl"] = ws_ssl

            # Support both websockets >= 14 (additional_headers) and websockets < 14 (extra_headers)
            try:
                import inspect
                sig_params = inspect.signature(websockets.connect).parameters
                if "additional_headers" in sig_params:
                    connect_kwargs["additional_headers"] = headers
                elif "extra_headers" in sig_params:
                    connect_kwargs["extra_headers"] = headers
                else:
                    connect_kwargs["additional_headers"] = headers
            except Exception:
                connect_kwargs["additional_headers"] = headers

            try:
                logger.info("Connecting reverse tunnel to CloudHub: %s", ws_url)
                async with websockets.connect(
                    ws_url,
                    **connect_kwargs,
                ) as ws:
                    self._ws = ws
                    self._connected = True
                    self._last_connected_at = time.time()
                    self._last_error = None
                    backoff = 1.0
                    logger.info("Reverse tunnel established to CloudHub as '%s'", node_id)

                    # Start telemetry heartbeat worker
                    heartbeat_task = asyncio.create_task(
                        self._heartbeat_worker(ws, node_id, tunnel_secret)
                    )

                    try:
                        async for message in ws:
                            if self._revoked:
                                break
                            asyncio.create_task(
                                self._dispatch_tunnel_frame(
                                    ws, message, tunnel_secret, sso_enabled
                                )
                            )
                    finally:
                        heartbeat_task.cancel()
                        try:
                            await heartbeat_task
                        except asyncio.CancelledError:
                            pass

            except Exception as err:
                self._connected = False
                self._last_error = str(err)
                err_code = getattr(err, "code", None)
                is_revoked = self._revoked or err_code == 4004 or "4004" in str(err)
                if is_revoked:
                    logger.warning(
                        "[!] CloudHub node enrollment is revoked or rejected (4004). Stopping tunnel permanently."
                    )
                    self.disconnect_hub()
                    self._record_revocation_audit("Enrollment revoked or not found in CloudHub (4004)")
                    break

                logger.warning(
                    "CloudHub tunnel disconnected (%s). Reconnecting in %.1fs...",
                    err,
                    backoff,
                )
                await asyncio.sleep(backoff)
                backoff = min(backoff * 1.5, 30.0)

    async def _heartbeat_worker(self, ws: Any, node_id: str, tunnel_secret: str) -> None:
        """Periodically stream system vitality metrics to CloudHub."""
        while True:
            await asyncio.sleep(5.0)
            try:
                # Gather system metrics without blocking
                import psutil

                cpu = psutil.cpu_percent(interval=None)
                ram = psutil.virtual_memory().percent
                disk = psutil.disk_usage("/").percent
                boot_time = psutil.boot_time()
                uptime_sec = int(time.time() - boot_time)

                # Query services workload
                with self.db_session_factory() as session:
                    from backend.database.models import Service, ScheduledTask, SystemSettings

                    total_services = session.query(Service).count()
                    running_services = (
                        session.query(Service).filter(Service.status == "running").count()
                    )
                    error_services = (
                        session.query(Service).filter(Service.status == "error").count()
                    )
                    total_tasks = session.query(ScheduledTask).count()

                    sys_settings = session.query(SystemSettings).first()
                    node_name = sys_settings.node_name if sys_settings else None
                    logo_text = sys_settings.logo_text if sys_settings else None
                    logo_path = sys_settings.logo_path if sys_settings else None
                    lcd_enabled = bool(sys_settings.lcd_enabled) if sys_settings else False
                    lcd_alias = (sys_settings.lcd_alias or "").strip() if sys_settings else ""
                    lcd_model = (sys_settings.lcd_model or "cfa635").strip() if sys_settings else "cfa635"

                import sys
                main_mod = sys.modules.get("main") or sys.modules.get("backend.main")
                lcd_mgr = getattr(main_mod, "lcd_manager", None) if main_mod else None
                if lcd_mgr and hasattr(lcd_mgr, "is_connected"):
                    lcd_connected = bool(lcd_mgr.is_connected)
                else:
                    lcd_connected = bool(lcd_mgr and getattr(lcd_mgr, "_running", False))
                locator_active = bool(getattr(lcd_mgr, "locator_active", False)) if lcd_connected else False
                if lcd_connected and hasattr(lcd_mgr, "get_led_states_snapshot"):
                    lcd_leds = lcd_mgr.get_led_states_snapshot()
                elif lcd_enabled:
                    lcd_leds = [
                        "blink_green",
                        "red" if error_services > 0 else ("green" if running_services > 0 else "off"),
                        "off",
                        "red" if (cpu > 90 or ram > 90) else "green",
                    ]
                else:
                    lcd_leds = ["off", "off", "off", "off"]

                payload = {
                    "type": "heartbeat",
                    "current_version": __version__,
                    "node_name": node_name,
                    "logo_text": logo_text,
                    "logo_path": logo_path,
                    "capabilities": {
                        "http_stream": True,
                        "authz_claims": True,
                    },
                    "lcd": {
                        "enabled": lcd_enabled,
                        "connected": lcd_connected,
                        "alias": lcd_alias or None,
                        "model": lcd_model,
                        "locator_active": locator_active,
                        "leds": lcd_leds,
                    },
                    "system": {
                        "cpu_percent": cpu,
                        "memory_percent": ram,
                        "disk_percent": disk,
                        "uptime_seconds": uptime_sec,
                    },
                    "workload": {
                        "total_services": total_services,
                        "services_running": running_services,
                        "services_error": error_services,
                        "total_tasks": total_tasks,
                        "tasks_running": 0,
                    },
                }

                await ws.send(json.dumps(payload))
            except asyncio.CancelledError:
                break
            except Exception as err:
                logger.debug("Heartbeat error: %s", err)

    async def _dispatch_tunnel_frame(
        self, ws: Any, raw_msg: str, tunnel_secret: str, sso_enabled: bool
    ) -> None:
        """Route multiplexed tunnel frames into local in-memory ASGI app."""
        try:
            msg = json.loads(raw_msg)
            msg_type = msg.get("type")
            stream_id = msg.get("stream_id")

            if msg_type == "revoke":
                reason = msg.get("reason", "Revoked by CloudHub administrator")
                logger.warning(
                    "[!] CloudHub revoked this appliance enrollment (%s). Clearing local credentials and stopping tunnel.",
                    reason,
                )
                self._revoked = True
                self.disconnect_hub()
                self._record_revocation_audit(reason)
                try:
                    await ws.close(code=1000, reason="Acknowledged Revocation")
                except Exception:
                    pass
                return

            elif msg_type == "http_req":
                await self._handle_asgi_http(ws, msg, tunnel_secret, sso_enabled)

            elif msg_type == "http_req_cancel":
                ev = self._active_http_streams.pop(stream_id, None)
                if ev:
                    ev.set()

            elif msg_type == "ws_open":
                await self._handle_asgi_ws_open(ws, msg, tunnel_secret, sso_enabled)

            elif msg_type == "ws_frame":
                queue = self._active_ws_streams.get(stream_id)
                if queue:
                    await queue.put(msg)

            elif msg_type == "ws_close":
                queue = self._active_ws_streams.pop(stream_id, None)
                if queue:
                    await queue.put(None)  # Sentinel to close stream

        except Exception as err:
            logger.error("Error dispatching tunnel frame: %s", err)

    async def _handle_asgi_http(
        self, ws: Any, frame: Dict[str, Any], tunnel_secret: str, sso_enabled: bool
    ) -> None:
        """Execute HTTP call in-memory via ASGI 3.0 interface."""
        stream_id = frame["stream_id"]
        method = frame.get("method", "GET").upper()
        path = frame.get("path", "/")
        query = frame.get("query", "")
        headers_dict = frame.get("headers", {})
        body_bytes = decode_body(frame.get("body")) or b""

        asgi_headers, scope_state = self._prepare_asgi_headers_and_state(
            headers_dict, frame, tunnel_secret, sso_enabled
        )

        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": method,
            "path": path,
            "raw_path": path.encode("utf-8"),
            "query_string": query.encode("utf-8"),
            "headers": asgi_headers,
            "state": scope_state,
            "client": ("127.0.0.1", 0),
            "server": ("cloudhub-tunnel", 0),
        }

        # Body stream
        supports_stream = bool(frame.get("supports_stream", False))
        body_sent = False
        disconnect_event = asyncio.Event()
        self._active_http_streams[stream_id] = disconnect_event

        async def receive():
            nonlocal body_sent
            if not body_sent:
                body_sent = True
                return {
                    "type": "http.request",
                    "body": body_bytes,
                    "more_body": False,
                }
            # Per ASGI 3.0 spec, wait for disconnect once request body has finished
            await disconnect_event.wait()
            return {"type": "http.disconnect"}

        resp_status = 500
        resp_headers = []
        resp_body_chunks = []
        streaming_started = False
        stream_end_sent = False
        is_streaming_headers = False
        has_content_length = False

        async def send(message):
            nonlocal resp_status, resp_headers, streaming_started, stream_end_sent, is_streaming_headers, has_content_length
            msg_type = message.get("type")
            if msg_type == "http.response.start":
                resp_status = message.get("status", 200)
                for hk, hv in message.get("headers", []):
                    k_str = hk.decode("latin1")
                    v_str = hv.decode("latin1")
                    resp_headers.append([k_str, v_str])
                    k_low = k_str.lower()
                    v_low = v_str.lower()
                    if k_low == "content-length":
                        has_content_length = True
                    elif k_low == "transfer-encoding" and "chunked" in v_low:
                        is_streaming_headers = True
                    elif k_low == "content-disposition" and "attachment" in v_low:
                        is_streaming_headers = True
                    elif k_low == "content-type" and (
                        v_low.startswith("audio/")
                        or v_low.startswith("video/")
                        or "multipart/x-mixed-replace" in v_low
                        or "application/ogg" in v_low
                        or "application/octet-stream" in v_low
                    ):
                        is_streaming_headers = True

            elif msg_type == "http.response.body":
                chunk = message.get("body", b"")
                more_body = bool(message.get("more_body", False))

                if (
                    not streaming_started
                    and supports_stream
                    and (is_streaming_headers or (not has_content_length and more_body))
                ):
                    streaming_started = True
                    await ws.send(json.dumps({
                        "type": "http_resp_start",
                        "stream_id": stream_id,
                        "status_code": resp_status,
                        "headers": resp_headers,
                    }))

                if streaming_started:
                    if chunk and not disconnect_event.is_set():
                        # Keep each base64 chunk well below MAX_TUNNEL_FRAME_BYTES
                        max_raw_chunk = 8_000_000
                        for offset in range(0, len(chunk), max_raw_chunk):
                            sub = chunk[offset : offset + max_raw_chunk]
                            await ws.send(json.dumps({
                                "type": "http_resp_chunk",
                                "stream_id": stream_id,
                                "data_b64": encode_body(sub),
                            }))
                    if (not more_body or disconnect_event.is_set()) and not stream_end_sent:
                        stream_end_sent = True
                        await ws.send(json.dumps({
                            "type": "http_resp_end",
                            "stream_id": stream_id,
                        }))
                else:
                    if chunk:
                        resp_body_chunks.append(chunk)
                    # Legacy fallback when CloudHub does not support chunked streaming
                    for hk, hv in resp_headers:
                        if hk.lower() == "content-type" and "multipart/x-mixed-replace" in hv.lower():
                            disconnect_event.set()
                            break

        try:
            await self.app(scope, receive, send)
            if streaming_started:
                if not stream_end_sent:
                    stream_end_sent = True
                    await ws.send(json.dumps({
                        "type": "http_resp_end",
                        "stream_id": stream_id,
                    }))
            else:
                full_body = b"".join(resp_body_chunks)
                resp_frame = {
                    "type": "http_resp",
                    "stream_id": stream_id,
                    "status_code": resp_status,
                    "headers": resp_headers,
                    "body": encode_body(full_body),
                }
                payload_str = json.dumps(resp_frame)
                if len(payload_str.encode("utf-8")) > MAX_TUNNEL_FRAME_BYTES:
                    logger.warning(
                        "CloudHub tunnel HTTP response too large (%d bytes > %d) for %s %s; returning 413",
                        len(payload_str),
                        MAX_TUNNEL_FRAME_BYTES,
                        scope.get("method", "?"),
                        scope.get("path", "?"),
                    )
                    err_body = json.dumps({
                        "detail": "Response payload exceeds CloudHub tunnel frame limit",
                        "max_frame_bytes": MAX_TUNNEL_FRAME_BYTES,
                        "original_status": resp_status,
                    }).encode("utf-8")
                    resp_frame = {
                        "type": "http_resp",
                        "stream_id": stream_id,
                        "status_code": 413,
                        "headers": [["content-type", "application/json"]],
                        "body": encode_body(err_body),
                    }
                    payload_str = json.dumps(resp_frame)
                await ws.send(payload_str)
        except Exception as err:
            logger.error("In-memory ASGI HTTP dispatch error: %s", err)
            if streaming_started:
                if not stream_end_sent:
                    stream_end_sent = True
                    try:
                        await ws.send(json.dumps({
                            "type": "http_resp_end",
                            "stream_id": stream_id,
                            "error": str(err),
                        }))
                    except Exception:
                        pass
            else:
                err_frame = {
                    "type": "http_resp",
                    "stream_id": stream_id,
                    "status_code": 500,
                    "headers": [["content-type", "application/json"]],
                    "body": encode_body(json.dumps({"detail": str(err)}).encode("utf-8")),
                }
                await ws.send(json.dumps(err_frame))
        finally:
            self._active_http_streams.pop(stream_id, None)
            disconnect_event.set()

    async def _handle_asgi_ws_open(
        self, ws: Any, frame: Dict[str, Any], tunnel_secret: str, sso_enabled: bool
    ) -> None:
        """Handle incoming WebSocket stream via in-memory ASGI 3.0 bridge."""
        stream_id = frame["stream_id"]
        path = frame.get("path", "/")
        query = frame.get("query", "")
        headers_dict = frame.get("headers", {})

        asgi_headers, scope_state = self._prepare_asgi_headers_and_state(
            headers_dict, frame, tunnel_secret, sso_enabled
        )

        sec_subprotocols = []
        raw_subprotocols = headers_dict.get("sec-websocket-protocol") or headers_dict.get("Sec-WebSocket-Protocol", "")
        if raw_subprotocols:
            sec_subprotocols = [p.strip() for p in raw_subprotocols.split(",") if p.strip()]

        scope = {
            "type": "websocket",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "scheme": "ws",
            "path": path,
            "raw_path": path.encode("utf-8"),
            "query_string": query.encode("utf-8"),
            "headers": asgi_headers,
            "state": scope_state,
            "client": ("127.0.0.1", 0),
            "server": ("cloudhub-tunnel", 0),
            "subprotocols": sec_subprotocols,
        }

        queue: asyncio.Queue = asyncio.Queue()
        self._active_ws_streams[stream_id] = queue

        # First receive event for ASGI WebSocket must be websocket.connect
        connect_sent = False

        async def receive():
            nonlocal connect_sent
            if not connect_sent:
                connect_sent = True
                return {"type": "websocket.connect"}

            msg = await queue.get()
            if msg is None:
                return {"type": "websocket.disconnect", "code": 1000}

            is_binary = msg.get("is_binary", False)
            data = msg.get("data")
            if is_binary:
                bin_data = decode_body(data)
                return {"type": "websocket.receive", "bytes": bin_data}
            else:
                return {"type": "websocket.receive", "text": str(data)}

        async def send(message):
            msg_type = message.get("type")
            if msg_type == "websocket.accept":
                pass  # Accepted locally
            elif msg_type == "websocket.send":
                text = message.get("text")
                bytes_data = message.get("bytes")
                if text is not None or bytes_data is not None:
                    is_binary = bytes_data is not None
                    out = {
                        "type": "ws_frame",
                        "stream_id": stream_id,
                        "is_binary": is_binary,
                        "data": encode_body(bytes_data) if is_binary else text,
                    }
                    payload_str = json.dumps(out)
                    if len(payload_str.encode("utf-8")) > MAX_TUNNEL_FRAME_BYTES:
                        logger.warning(
                            "CloudHub tunnel WS frame too large (%d bytes > %d) for stream %s; closing stream",
                            len(payload_str),
                            MAX_TUNNEL_FRAME_BYTES,
                            stream_id,
                        )
                        try:
                            await ws.send(json.dumps({
                                "type": "ws_close",
                                "stream_id": stream_id,
                                "code": 1009,
                            }))
                        except Exception:
                            pass
                        await queue.put(None)
                        return
                    try:
                        await ws.send(payload_str)
                    except Exception:
                        # Reverse tunnel socket closed or restarting; disconnect in-memory queue
                        await queue.put(None)
                        raise
            elif msg_type == "websocket.close":
                out = {
                    "type": "ws_close",
                    "stream_id": stream_id,
                    "code": message.get("code", 1000),
                }
                try:
                    await ws.send(json.dumps(out))
                except Exception:
                    pass

        try:
            await self.app(scope, receive, send)
        except Exception as err:
            logger.debug("In-memory ASGI WS error: %s", err)
        finally:
            self._active_ws_streams.pop(stream_id, None)

    def schedule_audit_event(self, event_data: Dict[str, Any]) -> None:
        """Schedule sending an audit event frame over the reverse tunnel."""
        if not self._connected or not self._ws:
            return
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self.send_audit_event(event_data))
        except RuntimeError:
            pass

    async def send_audit_event(self, event_data: Dict[str, Any]) -> None:
        """Stream an audit event frame to CloudHub over the active WebSocket."""
        if not self._connected or not self._ws:
            return
        frame = {
            "type": "audit_event",
            "event": event_data,
        }
        try:
            await self._ws.send(json.dumps(frame))
        except Exception as e:
            logger.debug("Failed to send audit frame over CloudHub tunnel: %s", e)

