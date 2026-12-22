import os
import re
import time
import json
import shutil
import asyncio
import logging
import subprocess
from typing import Dict, List, Any, Optional, Tuple
from sqlalchemy.orm import Session
try:
    from database.models import SoftwareBuild, Service
except ImportError:
    from backend.database.models import SoftwareBuild, Service

logger = logging.getLogger("DecklinkManager")


class DecklinkManager:
    """Singleton para orquestación, telemetría y configuración de hardware Blackmagic DeckLink."""

    _instance = None

    def __new__(cls, *args, **kwargs):
        if not cls._instance:
            cls._instance = super(DecklinkManager, cls).__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True
        self._lock = asyncio.Lock()
        self._cache_devices: List[Dict[str, Any]] = []
        self._last_scan_time = 0.0
        self._cached_driver_version = None
        self._cached_driver_time = 0.0
        self._cached_firmware: Optional[Dict[str, Any]] = None
        self._cached_firmware_time = 0.0
        self._cached_helper_ver: Dict[str, str] = {}

    def clear_cache(self):
        """Invalida todos los cachés internos de estado y versiones."""
        self._cached_driver_version = None
        self._cached_driver_time = 0.0
        self._cached_firmware = None
        self._cached_firmware_time = 0.0
        self._cached_helper_ver.clear()

    def get_desktopvideo_version(self) -> Optional[str]:
        """Consulta la versión del paquete desktopvideo instalado en el sistema operativo con caché TTL."""
        now = time.time()
        if self._cached_driver_version is not None and (now - self._cached_driver_time) < 60.0:
            return self._cached_driver_version

        ver = None
        try:
            res = subprocess.run(
                ["dpkg-query", "-W", "-f=${Version}", "desktopvideo"],
                capture_output=True,
                text=True,
                timeout=2,
            )
            if res.returncode == 0 and res.stdout.strip():
                ver = res.stdout.strip()
        except Exception:
            pass

        if not ver:
            try:
                res = subprocess.run(
                    ["rpm", "-q", "--qf", "%{VERSION}-%{RELEASE}", "desktopvideo"],
                    capture_output=True,
                    text=True,
                    timeout=2,
                )
                if res.returncode == 0 and res.stdout.strip():
                    ver = res.stdout.strip()
            except Exception:
                pass

        self._cached_driver_version = ver
        self._cached_driver_time = now
        return ver

    def get_firmware_status(self) -> Dict[str, Any]:
        """Ejecuta BlackmagicFirmwareUpdater status y DesktopVideoUpdateTool -l para comprobar el estado de firmware con caché TTL."""
        now = time.time()
        if self._cached_firmware is not None and (now - self._cached_firmware_time) < 30.0:
            return self._cached_firmware

        updater_bin = shutil.which("BlackmagicFirmwareUpdater") or "/usr/bin/BlackmagicFirmwareUpdater"
        has_updater = os.path.exists(updater_bin)

        dt_tool_bin = shutil.which("DesktopVideoUpdateTool")
        if not dt_tool_bin and os.path.exists("/usr/bin/DesktopVideoUpdateTool"):
            dt_tool_bin = "/usr/bin/DesktopVideoUpdateTool"
        if dt_tool_bin and os.path.basename(dt_tool_bin) != "DesktopVideoUpdateTool":
            dt_tool_bin = None
        has_dt_tool = bool(dt_tool_bin)

        if not has_updater and not has_dt_tool:
            res_dict = {
                "available": False,
                "needs_update": False,
                "raw_output": "BlackmagicFirmwareUpdater y DesktopVideoUpdateTool no encontrados en el sistema.",
                "devices": [],
            }
            self._cached_firmware = res_dict
            self._cached_firmware_time = now
            return res_dict

        raw_parts: List[str] = []
        devices_status: List[str] = []
        seen_lines = set()
        needs_update_tokens = (
            "update required",
            "requires update",
            "out of date",
            "needs update",
            "please_update",
        )
        errors: List[str] = []

        def _append_device_line(line: str) -> None:
            cleaned = line.strip()
            if cleaned and cleaned not in seen_lines:
                seen_lines.add(cleaned)
                devices_status.append(cleaned)

        if has_updater:
            try:
                res = subprocess.run(
                    [updater_bin, "status"],
                    capture_output=True,
                    text=True,
                    timeout=3,
                )
                raw = (res.stdout + res.stderr).strip()
                if raw:
                    raw_parts.append(raw)
                for line in raw.splitlines():
                    cleaned = line.strip()
                    low = cleaned.lower()
                    if cleaned and (
                        "/dev/blackmagic" in cleaned
                        or "OK" in cleaned
                        or "update" in low
                        or "intensity" in low
                        or "decklink" in low
                    ):
                        _append_device_line(cleaned)
            except Exception as e:
                errors.append(f"Error al consultar BlackmagicFirmwareUpdater: {e}")

        if has_dt_tool and dt_tool_bin:
            try:
                res_dt = subprocess.run(
                    [dt_tool_bin, "-l"],
                    capture_output=True,
                    text=True,
                    timeout=3,
                )
                raw_dt = (res_dt.stdout + res_dt.stderr).strip()
                if raw_dt:
                    raw_parts.append(raw_dt)
                for line in raw_dt.splitlines():
                    cleaned = line.strip()
                    low = cleaned.lower()
                    if cleaned and (
                        cleaned.startswith("* ")
                        or "firmware" in low
                        or any(tok in low for tok in needs_update_tokens)
                    ):
                        _append_device_line(cleaned)
            except Exception as e:
                errors.append(f"Error al consultar DesktopVideoUpdateTool: {e}")

        if not raw_parts and errors:
            return {
                "available": True,
                "needs_update": False,
                "raw_output": "\n".join(errors),
                "devices": [],
            }

        if errors:
            raw_parts.extend(errors)

        combined_raw = "\n".join(raw_parts).strip()
        combined_lower = combined_raw.lower()
        needs_update = any(tok in combined_lower for tok in needs_update_tokens)

        res_dict = {
            "available": True,
            "needs_update": needs_update,
            "raw_output": combined_raw,
            "devices": devices_status,
        }
        self._cached_firmware = res_dict
        self._cached_firmware_time = now
        return res_dict

    def list_kernel_device_nodes(self, dev_dir: str = "/dev/blackmagic") -> List[str]:
        """Lista los nodos de kernel Blackmagic (/dev/blackmagic/io* y dv*) presentes en el sistema."""
        if not os.path.isdir(dev_dir):
            return []
        try:
            entries = os.listdir(dev_dir)
        except OSError:
            return []
        node_re = re.compile(r"^(io|dv)\d+$")
        return sorted(os.path.join(dev_dir, name) for name in entries if node_re.match(name))

    def _resolve_build_binary_path(self, build: Optional[SoftwareBuild]) -> Optional[str]:
        """Resuelve de forma segura el binario ejecutable asociado a un SoftwareBuild."""
        if not build:
            return None
        if build.binary_path and os.path.exists(build.binary_path) and os.access(build.binary_path, os.X_OK):
            return build.binary_path

        # Check install_path
        if build.install_path:
            candidates = [
                os.path.join(build.install_path, "decklink-ctl"),
                os.path.join(build.install_path, "install", "decklink-ctl"),
                os.path.join(build.install_path, "bin", "decklink-ctl"),
            ]
            for cand in candidates:
                if os.path.exists(cand) and os.access(cand, os.X_OK):
                    return cand

        # Check storage or default ffmpeg_builds root
        base_dir = build.storage.path if (hasattr(build, "storage") and build.storage) else os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "ffmpeg_builds"))
        candidates = [
            os.path.join(base_dir, str(build.id), "install", "decklink-ctl"),
            os.path.join(base_dir, str(build.id), "decklink-ctl"),
        ]
        for cand in candidates:
            if os.path.exists(cand) and os.access(cand, os.X_OK):
                return cand

        return None

    def get_active_helper_path(self, db: Optional[Session] = None) -> Optional[str]:
        """Localiza el binario 'decklink-ctl' activo configurado en la Forja o en rutas del sistema."""
        if db is None:
            try:
                try:
                    from database.db import SessionLocal
                except ImportError:
                    from backend.database.db import SessionLocal
                with SessionLocal() as session:
                    return self.get_active_helper_path(session)
            except Exception as e:
                logger.warning(f"Error opening DB session in get_active_helper_path: {e}")

        if db is not None:
            try:
                # 1. Check default build for decklink_tools
                default_build = (
                    db.query(SoftwareBuild)
                    .filter(
                        (SoftwareBuild.software_type == "decklink_tools") | (SoftwareBuild.name.ilike("%decklink%")),
                        SoftwareBuild.is_default == True,
                    )
                    .order_by(SoftwareBuild.id.desc())
                    .first()
                )
                cand = self._resolve_build_binary_path(default_build)
                if cand:
                    return cand

                # 2. Check latest valid ready build for decklink_tools
                latest_build = (
                    db.query(SoftwareBuild)
                    .filter(
                        (SoftwareBuild.software_type == "decklink_tools") | (SoftwareBuild.name.ilike("%decklink%")),
                        SoftwareBuild.status == "ready",
                    )
                    .order_by(SoftwareBuild.id.desc())
                    .first()
                )
                cand = self._resolve_build_binary_path(latest_build)
                if cand:
                    return cand
            except Exception as e:
                logger.warning(f"Error querying SoftwareBuild for decklink_tools: {e}")

        # 3. Forge builds filesystem search fallback
        try:
            import glob
            build_candidates = sorted(
                glob.glob(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "ffmpeg_builds", "*", "install", "decklink-ctl"))),
                reverse=True,
            )
            for path in build_candidates:
                if os.path.exists(path) and os.access(path, os.X_OK):
                    return path
        except Exception:
            pass

        # 4. System / Local paths
        candidates = [
            "/usr/local/bin/decklink-ctl",
            "/usr/bin/decklink-ctl",
            os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "bin", "decklink-ctl")),
        ]
        for path in candidates:
            if os.path.exists(path) and os.access(path, os.X_OK):
                return path

        return None

    def get_helper_version(self, helper_path: str) -> Optional[str]:
        """Obtiene la versión reportada por el binario decklink-ctl con caché."""
        if not helper_path:
            return None
        if helper_path in self._cached_helper_ver:
            return self._cached_helper_ver[helper_path]

        try:
            res = subprocess.run(
                [helper_path, "--version"],
                capture_output=True,
                text=True,
                timeout=2,
            )
            if res.returncode == 0 and res.stdout.strip():
                lines = [l.strip() for l in res.stdout.strip().splitlines() if l.strip()]
                first_line = lines[0] if lines else "decklink-ctl"
                sdk_line = next((l for l in lines if "DeckLink API Version:" in l), "")
                if sdk_line:
                    sdk_ver = sdk_line.replace("DeckLink API Version:", "").strip()
                    first_line = f"{first_line.split('(')[0].strip()} (SDK {sdk_ver})"
                self._cached_helper_ver[helper_path] = first_line
                return first_line
        except Exception as e:
            logger.warning(f"Error checking helper version for {helper_path}: {e}")

        return "decklink-ctl (SDK Available)"

    @staticmethod
    def decode_profile_code(profile_id: Any) -> str:
        """Decode a 32-bit Blackmagic FourCC profile ID (e.g. 828663396 -> '1dfd')."""
        try:
            pid = int(profile_id or 0)
        except (TypeError, ValueError):
            return ""
        if pid <= 0:
            return ""
        chars = []
        for shift in (24, 16, 8, 0):
            ch = (pid >> shift) & 0xFF
            if ch < 0x20 or ch > 0x7E:
                return ""
            chars.append(chr(ch))
        return "".join(chars)

    @classmethod
    def _derive_connector_mapping(cls, dev: Dict[str, Any], is_inactive: bool, supports_capture: bool, supports_playback: bool) -> str:
        model_l = str(dev.get("model_name") or dev.get("display_name") or "").lower()
        duplex = str(dev.get("duplex_mode") or "").lower()
        try:
            sub_idx = int(dev.get("sub_device_index") or 0)
            num_subs = int(dev.get("num_sub_devices") or 1)
        except (TypeError, ValueError):
            sub_idx, num_subs = 0, 1

        if "duo" in model_l and num_subs == 4:
            if is_inactive:
                paired_ch = (sub_idx - 2) + 1 if sub_idx >= 2 else sub_idx + 1
                return f"Unmapped (paired with Ch #{paired_ch})"
            if duplex == "full" and sub_idx < 2:
                sdi_primary = sub_idx + 1
                sdi_paired = sub_idx + 3
                return f"SDI {sdi_primary} + {sdi_paired} (RX + TX)"
            return f"SDI {sub_idx + 1} (RX / TX)"

        if "quad" in model_l and num_subs == 8:
            if is_inactive:
                paired_ch = (sub_idx - 4) + 1 if sub_idx >= 4 else sub_idx + 1
                return f"Unmapped (paired with Ch #{paired_ch})"
            if duplex == "full" and sub_idx < 4:
                sdi_primary = sub_idx + 1
                sdi_paired = sub_idx + 5
                return f"SDI {sdi_primary} + {sdi_paired} (RX + TX)"
            return f"SDI {sub_idx + 1} (RX / TX)"

        if is_inactive:
            return "Inactive"
        if supports_capture and supports_playback:
            return "Capture / Playout"
        if supports_capture:
            return "Capture Only"
        if supports_playback:
            return "Playout Only"
        return "General SDI/HDMI"

    _DEVICE_HANDLE_RE = re.compile(r"^([0-9a-fA-F]+):([0-9a-fA-F]{1,8}):([0-9a-fA-F]{1,8})$")

    @classmethod
    def parse_device_handle(cls, handle: Optional[str]) -> Tuple[Optional[int], Optional[int]]:
        """Parse an FFmpeg DeckLink device handle ('81:3d45bb70:00000000') into (persistent_id, topological_id)."""
        text = str(handle or "").strip()
        m = cls._DEVICE_HANDLE_RE.match(text)
        if not m:
            return (None, None)
        pers_raw = int(m.group(2), 16)
        topo_raw = int(m.group(3), 16)
        return (pers_raw if pers_raw != 0 else None, topo_raw if topo_raw != 0 else None)

    @staticmethod
    def _safe_int(val: Any) -> Optional[int]:
        if val is None or val == "":
            return None
        try:
            return int(val)
        except (TypeError, ValueError):
            return None

    @classmethod
    def enrich_device_metadata(cls, devices: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Normalize card group IDs, human card numbering, duplicate-name flags, profile codes, and connector maps."""
        enriched: List[Dict[str, Any]] = []
        for raw in devices or []:
            dev = dict(raw)
            topo_id = cls._safe_int(dev.get("topological_id")) or 0
            dev_group = cls._safe_int(dev.get("device_group_id")) or 0

            if dev_group > 0:
                card_group_id: Any = f"grp_{dev_group}"
            elif topo_id > 255:
                card_group_id = f"topo_{topo_id >> 8}"
            elif "sub_device_index" not in dev and "index" in dev:
                card_group_id = f"pci_{dev.get('index', 0)}"
            else:
                card_group_id = str(dev.get("model_name") or dev.get("display_name") or f"idx_{dev.get('index', 0)}")

            duplex = str(dev.get("duplex_mode") or "").lower().strip()
            is_inactive = duplex == "inactive"

            profile_code = str(dev.get("profile_code") or "").strip() or cls.decode_profile_code(dev.get("profile_id"))

            v_in = int(dev.get("video_input_connections") or 0)
            v_out = int(dev.get("video_output_connections") or 0)
            if is_inactive:
                supports_capture = False
                supports_playback = False
            else:
                supports_capture = bool(dev["supports_capture"]) if "supports_capture" in dev else (v_in > 0)
                supports_playback = bool(dev["supports_playback"]) if "supports_playback" in dev else (v_out > 0)

            dev["card_group_id"] = card_group_id
            dev["profile_code"] = profile_code
            dev["is_inactive"] = is_inactive
            dev["supports_capture"] = supports_capture
            dev["supports_playback"] = supports_playback
            if not isinstance(dev.get("available_profiles"), list):
                dev["available_profiles"] = []
            dev["connector_mapping"] = dev.get("connector_mapping") or cls._derive_connector_mapping(
                dev, is_inactive, supports_capture, supports_playback
            )
            enriched.append(dev)

        # Compute card_index, physical_index, human card_label, and duplicate display_name ownership
        card_order: List[str] = []
        card_models: Dict[str, str] = {}
        for dev in enriched:
            cg = str(dev["card_group_id"])
            if cg not in card_models:
                card_order.append(cg)
                card_models[cg] = str(dev.get("model_name") or dev.get("display_name") or "Blackmagic DeckLink").strip()

        model_totals: Dict[str, int] = {}
        for cg in card_order:
            m_name = card_models[cg]
            model_totals[m_name] = model_totals.get(m_name, 0) + 1

        model_seen: Dict[str, int] = {}
        card_meta: Dict[str, Dict[str, Any]] = {}
        total_cards = len(card_order)
        for phys_idx, cg in enumerate(card_order):
            m_name = card_models[cg]
            model_seen[m_name] = model_seen.get(m_name, 0) + 1
            m_idx = model_seen[m_name]
            m_tot = model_totals[m_name]
            card_label = f"{m_name} #{m_idx}" if m_tot > 1 else m_name
            card_meta[cg] = {
                "physical_index": phys_idx,
                "card_index": phys_idx + 1,
                "card_count": total_cards,
                "model_card_index": m_idx,
                "model_card_count": m_tot,
                "card_label": card_label,
            }

        name_counts: Dict[str, int] = {}
        for dev in enriched:
            dn_l = str(dev.get("display_name") or "").strip().lower()
            if dn_l:
                name_counts[dn_l] = name_counts.get(dn_l, 0) + 1

        seen_names = set()
        for dev in enriched:
            cg = str(dev["card_group_id"])
            dev.update(card_meta[cg])
            dn_l = str(dev.get("display_name") or "").strip().lower()
            has_dup = bool(dn_l and name_counts.get(dn_l, 0) > 1)
            is_owner = bool(dn_l and dn_l not in seen_names)
            if dn_l:
                seen_names.add(dn_l)
            dev["has_duplicate_name"] = has_dup
            dev["legacy_display_owner"] = is_owner

        return enriched

    @classmethod
    def group_physical_cards(cls, devices: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Group sub-devices into physical DeckLink cards preserving discovery order."""
        enriched = cls.enrich_device_metadata(devices)
        cards: Dict[str, Dict[str, Any]] = {}
        for dev in enriched:
            cg = str(dev["card_group_id"])
            if cg not in cards:
                cards[cg] = {
                    "card_index": dev["card_index"],
                    "physical_index": dev["physical_index"],
                    "card_group_id": cg,
                    "model_name": str(dev.get("model_name") or dev.get("display_name") or "Blackmagic DeckLink").strip(),
                    "card_label": dev["card_label"],
                    "sub_device_count": 0,
                    "channels": [],
                }
            cards[cg]["channels"].append(dev)
            cards[cg]["sub_device_count"] = len(cards[cg]["channels"])
        return list(cards.values())

    @classmethod
    def resolve_device_for_spec(cls, device_spec: Optional[str], devices: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """
        Resolve a DeckLink device specification (FFmpeg handle '81:3d45bb70:00000000',
        numeric persistent_id/index, or legacy display_name) to at most ONE sub-device.
        Never performs fuzzy model_name or substring matching.
        """
        spec = str(device_spec or "").strip()
        if not spec or not devices:
            return None

        spec_lower = spec.lower()

        # 1. Exact device_handle match if pre-populated
        for dev in devices:
            dh = str(dev.get("device_handle") or "").strip().lower()
            if dh and dh == spec_lower:
                return dev

        # 2. FFmpeg hardware handle (A:persistent_hex:topo_hex)
        if cls._DEVICE_HANDLE_RE.match(spec):
            pers_id, topo_id = cls.parse_device_handle(spec)
            if pers_id is not None:
                for dev in devices:
                    if cls._safe_int(dev.get("persistent_id")) == pers_id:
                        return dev
            elif topo_id is not None:
                for dev in devices:
                    if cls._safe_int(dev.get("topological_id")) == topo_id:
                        return dev
            return None

        # 3. Exact numeric persistent_id or OS sub-device index
        if spec.isdigit():
            for dev in devices:
                if str(dev.get("persistent_id", "")).strip() == spec:
                    return dev
            for dev in devices:
                if str(dev.get("index", "")).strip() == spec:
                    return dev
            return None

        # 4. Legacy exact display_name match -> ONLY the first matching card/channel (matches FFmpeg behavior)
        for dev in devices:
            dn = str(dev.get("display_name") or "").strip().lower()
            if dn and dn == spec_lower:
                return dev

        return None

    @classmethod
    def extract_service_decklink_specs(cls, svc: Any) -> List[Tuple[str, str]]:
        """Extract unique (direction, device_spec) tuples used by a Service or runtime process."""
        cfg = (svc.get("config") if isinstance(svc, dict) else getattr(svc, "config", None)) or {}
        if not isinstance(cfg, dict):
            cfg = {}

        raw_in = svc.get("input_config") if isinstance(svc, dict) else getattr(svc, "input_config", None)
        raw_out = svc.get("output_config") if isinstance(svc, dict) else getattr(svc, "output_config", None)
        in_cfg = raw_in if (isinstance(raw_in, dict) and raw_in) else (cfg.get("input_config") or {})
        out_cfg = raw_out if (isinstance(raw_out, dict) and raw_out) else (cfg.get("output_config") or {})

        specs: List[Tuple[str, str]] = []
        seen = set()

        def _add(direction: str, raw_spec: Any):
            val = str(raw_spec or "").strip()
            if not val:
                return
            key = (direction, val.lower())
            if key not in seen:
                seen.add(key)
                specs.append((direction, val))

        if isinstance(in_cfg, dict):
            for candidate in (in_cfg, in_cfg.get("input1"), in_cfg.get("input2")):
                if not isinstance(candidate, dict):
                    continue
                c_type = str(candidate.get("type") or "").strip().lower()
                c_fmt = str(candidate.get("format") or "").strip().lower()
                if c_type == "decklink" or c_fmt == "decklink":
                    _add("input", candidate.get("device") or candidate.get("path") or candidate.get("url"))

        try:
            from core.zmq_fallback import is_zmq_fallback_enabled
        except ImportError:
            from backend.core.zmq_fallback import is_zmq_fallback_enabled

        if is_zmq_fallback_enabled(cfg):
            fb_cfg = cfg.get("fallback_input") or {}
            if isinstance(fb_cfg, dict):
                for candidate in (fb_cfg, fb_cfg.get("input1"), fb_cfg.get("input2")):
                    if not isinstance(candidate, dict):
                        continue
                    c_type = str(candidate.get("type") or "").strip().lower()
                    c_fmt = str(candidate.get("format") or "").strip().lower()
                    if c_type == "decklink" or c_fmt == "decklink":
                        _add("input", candidate.get("device") or candidate.get("path") or candidate.get("url"))

        in_url = str(cfg.get("input_url") or "").strip()
        if in_url.lower().startswith("decklink:"):
            _add("input", in_url.split(":", 1)[1])

        if isinstance(out_cfg, dict):
            o_type = str(out_cfg.get("type") or "").strip().lower()
            o_fmt = str(out_cfg.get("format") or "").strip().lower()
            if o_type == "decklink" or o_fmt == "decklink":
                _add("output", out_cfg.get("device") or out_cfg.get("path") or out_cfg.get("url"))

        out_url = str(cfg.get("output_url") or "").strip()
        if out_url.lower().startswith("decklink:"):
            _add("output", out_url.split(":", 1)[1])

        return specs

    async def get_devices(self, db: Optional[Session] = None) -> List[Dict[str, Any]]:
        """Invoca 'decklink-ctl list' para obtener la lista estructurada de tarjetas y subdispositivos."""
        helper_path = self.get_active_helper_path(db)
        if not helper_path:
            return []

        try:
            proc = await asyncio.create_subprocess_exec(
                helper_path,
                "list",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=5.0)
            if proc.returncode == 0 and stdout:
                data = json.loads(stdout.decode("utf-8"))
                if data.get("success"):
                    self._cache_devices = self.enrich_device_metadata(data.get("devices", []))
                    return self._cache_devices
                else:
                    logger.warning(f"decklink-ctl list returned error: {data.get('error')}")
        except Exception as e:
            logger.warning(f"Failed to execute decklink-ctl list: {e}")

        return self.enrich_device_metadata(self._cache_devices)

    def list_devices_sync(self, db: Optional[Session] = None) -> List[Dict[str, Any]]:
        """Invoca 'decklink-ctl list' o sondea PCI de forma síncrona para obtener las tarjetas DeckLink."""
        helper_path = self.get_active_helper_path(db)
        if helper_path:
            try:
                res = subprocess.run(
                    [helper_path, "list"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if res.returncode == 0 and res.stdout:
                    data = json.loads(res.stdout)
                    if data.get("success") and data.get("devices"):
                        self._cache_devices = self.enrich_device_metadata(data.get("devices", []))
                        return self._cache_devices
                    elif not data.get("success"):
                        logger.warning(f"Sync decklink-ctl list returned error: {data.get('error')}")
            except Exception as e:
                logger.debug(f"Error in sync decklink-ctl list: {e}")

        return self._probe_pci_cards_sync()

    def _probe_pci_cards_sync(self) -> List[Dict[str, Any]]:
        """Sondeo por hardware PCI/udev/firmware updater de tarjetas Blackmagic Design cuando el helper no está presente."""
        cards = []
        
        # Method 1: lspci (vendor 11b8 or keyword)
        try:
            res = subprocess.run(
                ["lspci"],
                capture_output=True,
                text=True,
                timeout=2,
            )
            if res.returncode == 0 and res.stdout:
                for line in res.stdout.splitlines():
                    if "Blackmagic" in line or "DeckLink" in line:
                        # e.g. "04:00.0 Multimedia video controller: Blackmagic Design Intensity Pro"
                        model = line.split(":")[-1].replace("Blackmagic Design", "").strip()
                        if model:
                            cards.append({
                                "model_name": model,
                                "display_name": model,
                                "index": len(cards),
                            })
                if cards:
                    return cards
        except Exception:
            pass

        # Method 2: BlackmagicFirmwareUpdater status (e.g. "0:\t/dev/blackmagic/dv0 [Intensity Pro]\t0x25\tOK")
        try:
            fw_status = self.get_firmware_status()
            raw = fw_status.get("raw_output", "")
            for line in raw.splitlines():
                matches = re.findall(r'\[(.*?)\]', line)
                if matches:
                    card_name = matches[0].strip()
                    if card_name and card_name.lower() not in ("ok", "failed", "error"):
                        cards.append({
                            "model_name": card_name,
                            "display_name": card_name,
                            "index": len(cards),
                        })
            if cards:
                return cards
        except Exception:
            pass

        # Method 3: Sysfs PCI vendor check (0x11b8)
        try:
            import glob
            for dev_path in glob.glob("/sys/bus/pci/devices/*"):
                vendor_file = os.path.join(dev_path, "vendor")
                if os.path.exists(vendor_file):
                    with open(vendor_file, "r") as f:
                        if f.read().strip().lower() == "0x11b8":
                            cards.append({
                                "model_name": "Blackmagic PCIe Device",
                                "display_name": "Blackmagic PCIe Device",
                                "index": len(cards),
                            })
            if cards:
                return cards
        except Exception:
            pass

        return cards

    async def get_device_telemetry(self, device_id: str, db: Optional[Session] = None) -> Dict[str, Any]:
        """Invoca 'decklink-ctl status --device=...' para obtener la telemetría en tiempo real."""
        helper_path = self.get_active_helper_path(db)
        if not helper_path:
            return {
                "success": False,
                "error": "decklink-ctl helper no disponible. Compile la receta 'DeckLink Tools' en la Forja.",
            }

        try:
            proc = await asyncio.create_subprocess_exec(
                helper_path,
                "status",
                f"--device={device_id}",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=4.0)
            if proc.returncode == 0 and stdout:
                return json.loads(stdout.decode("utf-8"))
            return {
                "success": False,
                "error": f"decklink-ctl status falló con código {proc.returncode}",
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def configure_device(
        self,
        device_id: str,
        payload: Dict[str, Any],
        db: Optional[Session] = None,
        process_manager: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Aplica la configuración de hardware asegurando mutua exclusión con servicios FFmpeg activos."""
        helper_path = self.get_active_helper_path(db)
        if not helper_path:
            return {
                "success": False,
                "error": "decklink-ctl helper no disponible. Compile la receta 'DeckLink Tools' en la Forja.",
            }

        # Safety Check: Inspect active services in ProcessManager / DB using strict device resolution
        dev_str = str(device_id).strip().lower()
        cached_enriched = self.enrich_device_metadata(self._cache_devices) if self._cache_devices else []
        target_dev = self.resolve_device_for_spec(str(device_id), cached_enriched) if cached_enriched else None

        affected_keys = set()
        if target_dev is not None:
            if payload.get("profile") or payload.get("duplex"):
                target_cg = str(target_dev.get("card_group_id"))
                affected_devs = [d for d in cached_enriched if str(d.get("card_group_id")) == target_cg]
            else:
                affected_devs = [target_dev]
            affected_keys = {(d.get("index"), d.get("persistent_id")) for d in affected_devs}

        def _has_conflict(entity: Any) -> bool:
            specs = self.extract_service_decklink_specs(entity)
            if not specs:
                return False
            if target_dev is not None:
                for _, spec in specs:
                    resolved = self.resolve_device_for_spec(spec, cached_enriched)
                    if resolved is not None and (resolved.get("index"), resolved.get("persistent_id")) in affected_keys:
                        return True
                return False
            return any(spec.strip().lower() == dev_str for _, spec in specs)

        if process_manager is not None and hasattr(process_manager, "get_active_processes"):
            try:
                active_procs = process_manager.get_active_processes()
                for p in active_procs:
                    if _has_conflict(p):
                        return {
                            "success": False,
                            "conflict": True,
                            "error": f"El dispositivo DeckLink '{device_id}' está siendo utilizado por el servicio activo '{getattr(p, 'name', getattr(p, 'id', ''))}'. Detenga el servicio antes de reconfigurar.",
                        }
            except Exception as e:
                logger.warning(f"Error checking active process conflicts: {e}")

        if db is not None:
            try:
                running_services = db.query(Service).filter(Service.status == "running").all()
                for svc in running_services:
                    if _has_conflict(svc):
                        return {
                            "success": False,
                            "conflict": True,
                            "error": f"El dispositivo DeckLink '{device_id}' está siendo utilizado por el servicio activo '{getattr(svc, 'alias', None) or getattr(svc, 'name', svc.id)}'. Detenga el servicio antes de reconfigurar.",
                        }
            except Exception as e:
                logger.warning(f"Error checking DB running services for DeckLink conflicts: {e}")

        # Build CLI arguments
        cmd_args = [helper_path, "configure", f"--device={device_id}"]

        if payload.get("profile"):
            cmd_args.append(f"--profile={payload['profile']}")
        elif payload.get("duplex"):
            cmd_args.append(f"--duplex={payload['duplex']}")
        if payload.get("default_mode"):
            cmd_args.append(f"--default-mode={payload['default_mode']}")
        video_in_conn = payload.get("video_input_connection") or payload.get("connection")
        if video_in_conn:
            cmd_args.append(f"--video-input-connection={video_in_conn}")
        if payload.get("video_output_connection"):
            cmd_args.append(f"--video-output-connection={payload['video_output_connection']}")

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd_args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=8.0)
            stdout_text = stdout.decode("utf-8").strip() if stdout else ""
            if stdout_text:
                try:
                    parsed = json.loads(stdout_text)
                    if proc.returncode == 0 or ("success" in parsed or "error" in parsed):
                        return parsed
                except json.JSONDecodeError:
                    pass

            err_msg = stderr.decode("utf-8").strip() if stderr else (stdout_text or f"Error code {proc.returncode}")
            return {"success": False, "error": err_msg}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def update_firmware(self, device_index: int) -> Dict[str, Any]:
        """Ejecuta BlackmagicFirmwareUpdater update <index> para flashear el firmware del dispositivo."""
        updater_bin = shutil.which("BlackmagicFirmwareUpdater") or "/usr/bin/BlackmagicFirmwareUpdater"
        if not os.path.exists(updater_bin):
            return {
                "success": False,
                "error": "BlackmagicFirmwareUpdater no encontrado en el sistema.",
            }

        try:
            proc = await asyncio.create_subprocess_exec(
                updater_bin,
                "update",
                str(device_index),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=60.0)
            raw = (stdout.decode("utf-8") + stderr.decode("utf-8")).strip()
            
            return {
                "success": proc.returncode == 0,
                "output": raw,
                "return_code": proc.returncode,
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def get_system_status(
        self,
        db: Optional[Session] = None,
        process_manager: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Compila el estado global de compatibilidad, drivers, firmware y tarjetas del sistema."""
        driver_ver = self.get_desktopvideo_version()
        firmware_info = self.get_firmware_status()
        helper_path = self.get_active_helper_path(db)
        helper_ver = self.get_helper_version(helper_path) if helper_path else None
        devices = self.enrich_device_metadata(await self.get_devices(db))

        # Inspect active processes using each DeckLink device via strict hardware/legacy resolution
        if db is not None and devices:
            try:
                active_procs = db.query(Service).filter(Service.status == "running").all()
                dev_pos_by_id = {id(dev): idx for idx, dev in enumerate(devices)}
                matched_by_pos: Dict[int, List[Dict[str, Any]]] = {idx: [] for idx in range(len(devices))}
                seen_by_pos: Dict[int, set] = {idx: set() for idx in range(len(devices))}

                for p in active_procs:
                    for direction, spec in self.extract_service_decklink_specs(p):
                        resolved = self.resolve_device_for_spec(spec, devices)
                        if resolved is None:
                            continue
                        pos = dev_pos_by_id[id(resolved)]
                        pair = (p.id, direction)
                        if pair in seen_by_pos[pos]:
                            continue
                        seen_by_pos[pos].add(pair)
                        matched_by_pos[pos].append({
                            "process_id": p.id,
                            "name": p.alias or p.name or f"Service #{p.id}",
                            "status": p.status,
                            "direction": direction,
                        })

                for idx, dev in enumerate(devices):
                    dev["active_processes"] = matched_by_pos[idx]
            except Exception as e:
                logger.warning(f"Error mapping active processes to DeckLink devices: {e}")

        # Compatibility Assessment
        kernel_device_nodes = self.list_kernel_device_nodes()
        unenumerated_kernel_nodes_count = (
            len(kernel_device_nodes) - len(devices)
            if helper_path and len(kernel_device_nodes) > len(devices)
            else 0
        )
        helper_supports_profiles = bool(
            helper_ver and not any(v in helper_ver for v in ("v1.0.0", "v1.0.1", "v1.0.2"))
        )
        is_ready = bool(
            driver_ver
            and helper_path
            and len(devices) > 0
            and not firmware_info.get("needs_update")
            and unenumerated_kernel_nodes_count == 0
        )
        status_code = "READY" if is_ready else "WARNING" if (driver_ver and helper_path) else "SETUP_REQUIRED"

        return {
            "driver_version": driver_ver,
            "driver_installed": bool(driver_ver),
            "helper_path": helper_path,
            "helper_version": helper_ver,
            "helper_available": bool(helper_path),
            "helper_supports_profiles": helper_supports_profiles,
            "firmware": firmware_info,
            "kernel_device_nodes": kernel_device_nodes,
            "unenumerated_kernel_nodes_count": unenumerated_kernel_nodes_count,
            "devices": devices,
            "device_count": len(devices),
            "system_status": status_code,
        }


# Singleton instance
decklink_manager = DecklinkManager()
