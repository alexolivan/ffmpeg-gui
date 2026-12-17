import datetime
import json
from sqlalchemy import Column, Integer, BigInteger, String, Text, DateTime, JSON, ForeignKey, Boolean, Float, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, relationship

class Base(DeclarativeBase):
    pass


class SchemaInfo(Base):
    __tablename__ = 'schema_info'

    id = Column(Integer, primary_key=True)
    version = Column(String, nullable=False)
    applied_at = Column(DateTime, default=datetime.datetime.utcnow)


class SoftwareBuild(Base):
    """Represents a named, versioned compilation profile of a service binary.

    Each build lives in an isolated directory and can coexist with others,
    allowing users to maintain multiple versions and options of different engines.
    """
    __tablename__ = 'software_builds'
    __table_args__ = (
        UniqueConstraint('name', 'software_type', name='uq_software_build_name_type'),
    )

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    software_type = Column(String, nullable=False, default='ffmpeg')  # 'ffmpeg', 'icecast2', 'kiosk_cog', 'mediamtx'
    source_type = Column(String, nullable=False, default='compiled')  # 'compiled', 'installed', 'precompiled'
    version_tag = Column(String, nullable=False)  # main version (e.g. n7.1, v1.9.3 or system)
    binary_path = Column(String, nullable=True)   # executable binary location
    system_path = Column(String, nullable=True)   # host system path if source_type='installed' (e.g. /usr/bin/ffmpeg)
    is_managed = Column(Boolean, default=True, nullable=False)  # True if files live in ffmpeg-gui storage; False if external system binary

    # Build configuration
    build_options = Column(JSON, nullable=True, default=dict)
    sdk_paths = Column(JSON, nullable=True)

    # Filesystem paths
    install_path = Column(String, nullable=True)

    # Build lifecycle state
    status = Column(String, default='pending')
    is_default = Column(Boolean, default=False)
    sources_cleaned = Column(Boolean, default=False)
    auto_clean = Column(Boolean, default=False)

    # Auto-generated metadata
    disk_usage_mb = Column(Float, nullable=True)
    build_log_summary = Column(String, nullable=True)
    version_output = Column(String, nullable=True)
    compiled_snapshot = Column(JSON, nullable=True)
    previous_revision = Column(JSON, nullable=True)
    last_compile_error = Column(Text, nullable=True)

    # High Availability (HA-2A) Forge recipe fields
    ha_enabled = Column(Boolean, default=False)
    ha_build_uuid = Column(String, nullable=True, index=True)
    ha_revision = Column(Integer, default=0)
    ha_sync_state = Column(String, default='synced')  # 'synced', 'not_ready', 'build_drift', 'sync_conflict'
    ha_sync_error = Column(Text, nullable=True)

    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    built_at = Column(DateTime, nullable=True)

    storage_id = Column(Integer, ForeignKey('storages.id'), nullable=True)
    storage = relationship("Storage", back_populates="builds")

    # ── Legacy/FFmpeg Compatibility Properties ────────────────────
    @property
    def ffmpeg_version(self):
        return self.version_tag

    @ffmpeg_version.setter
    def ffmpeg_version(self, val):
        self.version_tag = val

    @property
    def ffmpeg_binary(self):
        if self.software_type in (None, "ffmpeg") and self.binary_path:
            import os
            base = os.path.basename(self.binary_path)
            if base.startswith("ffmpeg"):
                return self.binary_path
        return None

    @ffmpeg_binary.setter
    def ffmpeg_binary(self, val):
        self.binary_path = val

    @property
    def ffprobe_binary(self):
        if self.software_type in (None, "ffmpeg") and self.binary_path:
            import os
            parent = os.path.dirname(self.binary_path)
            candidate = os.path.join(parent, "ffprobe")
            if os.path.exists(candidate):
                return candidate
        return None

    @ffprobe_binary.setter
    def ffprobe_binary(self, val):
        pass

    @property
    def ffmpeg_version_output(self):
        return self.version_output

    @ffmpeg_version_output.setter
    def ffmpeg_version_output(self, val):
        self.version_output = val

    @property
    def srt_version(self):
        if isinstance(self.build_options, dict):
            return self.build_options.get('srt_version')
        return None

    @srt_version.setter
    def srt_version(self, val):
        opts = dict(self.build_options or {})
        if val is None:
            opts.pop('srt_version', None)
        else:
            opts['srt_version'] = val
        self.build_options = opts
        try:
            from sqlalchemy.orm.attributes import flag_modified
            flag_modified(self, "build_options")
        except Exception:
            pass


FfmpegBuild = SoftwareBuild


class Service(Base):
    __tablename__ = 'services'

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    service_type = Column(String, nullable=False)  # 'ffmpeg_stream', 'desktop', 'kiosk_browser', 'icecast_server', 'mediamtx_hub'
    config = Column(JSON, nullable=False)
    is_active = Column(Boolean, default=True)

    status = Column(String, default='stopped')  # 'running', 'stopped', 'error', 'finished'
    pid = Column(Integer, nullable=True)
    last_start = Column(DateTime, nullable=True)
    last_stop = Column(DateTime, nullable=True)

    # Watchdog & stats info
    cpu_usage = Column(Integer, default=0)
    ram_usage = Column(Integer, default=0)
    restart_count = Column(Integer, default=0)
    last_started_config = Column(JSON, nullable=True)

    # Real-time Stats
    bitrate = Column(String, nullable=True)  # e.g. "4500 kb/s"
    fps = Column(String, nullable=True)      # e.g. "25.0"
    speed = Column(String, nullable=True)    # e.g. "1.02x"

    alias = Column(String, nullable=True)
    is_shared_with_peers = Column(Boolean, default=False)
    allow_peer_lease = Column(Boolean, default=False)
    ha_enabled = Column(Boolean, default=False)
    ha_uuid = Column(String, unique=True, nullable=True)
    ha_trigger_key = Column(String, index=True, nullable=True)
    ha_policy = Column(String, default='master_only')  # 'master_only' | 'always_on'
    ha_critical_for_health = Column(Boolean, default=False)
    ha_desired_running = Column(Boolean, default=True)
    ha_revision = Column(Integer, default=0)
    ha_origin_node = Column(String, nullable=True)
    ha_sync_state = Column(String, default='synced')  # 'synced' | 'sync_conflict' | 'pending_pull'
    ha_sync_error = Column(Text, nullable=True)
    ha_config_hash = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    def _set_config_key(self, key, val):
        if not self.config:
            self.config = {}
        new_cfg = dict(self.config)
        new_cfg[key] = val
        self.config = new_cfg
        from sqlalchemy.orm.attributes import flag_modified
        flag_modified(self, 'config')

    @property
    def type(self):
        return 'service'

    @type.setter
    def type(self, val):
        if val == 'service' and not self.service_type:
            self.service_type = 'ffmpeg_stream'
        elif val == 'batch' and not self.service_type:
            self.service_type = 'ffmpeg_stream'

    @property
    def input_config(self):
        return self.config.get('input_config', {}) if self.config else {}

    @input_config.setter
    def input_config(self, val):
        self._set_config_key('input_config', val)

    @property
    def output_config(self):
        return self.config.get('output_config', {}) if self.config else {}

    @output_config.setter
    def output_config(self, val):
        self._set_config_key('output_config', val)

    @property
    def codec_config(self):
        return self.config.get('codec_config', {}) if self.config else {}

    @codec_config.setter
    def codec_config(self, val):
        self._set_config_key('codec_config', val)

    @property
    def filter_config(self):
        return self.config.get('filter_config', {}) if self.config else {}

    @filter_config.setter
    def filter_config(self, val):
        self._set_config_key('filter_config', val)

    @property
    def auto_start(self):
        return self.config.get('auto_start', False) if self.config else False

    @auto_start.setter
    def auto_start(self, val):
        self._set_config_key('auto_start', val)

    @property
    def startup_order(self):
        return self.config.get('startup_order', 1) if self.config else 1

    @startup_order.setter
    def startup_order(self, val):
        self._set_config_key('startup_order', val)

    @property
    def startup_delay(self):
        return self.config.get('startup_delay', 0) if self.config else 0

    @startup_delay.setter
    def startup_delay(self, val):
        self._set_config_key('startup_delay', val)

    @property
    def watchdog_enabled(self):
        return self.config.get('watchdog_enabled', False) if self.config else False

    @watchdog_enabled.setter
    def watchdog_enabled(self, val):
        self._set_config_key('watchdog_enabled', val)

    @property
    def watchdog_retries(self):
        return self.config.get('watchdog_retries', 5) if self.config else 5

    @watchdog_retries.setter
    def watchdog_retries(self, val):
        self._set_config_key('watchdog_retries', val)

    @property
    def watchdog_min_speed(self):
        return self.config.get('watchdog_min_speed') if self.config else None

    @watchdog_min_speed.setter
    def watchdog_min_speed(self, val):
        self._set_config_key('watchdog_min_speed', val)

    @property
    def watchdog_min_speed_duration(self):
        return self.config.get('watchdog_min_speed_duration', 30) if self.config else 30

    @watchdog_min_speed_duration.setter
    def watchdog_min_speed_duration(self, val):
        self._set_config_key('watchdog_min_speed_duration', val)

    @property
    def watchdog_max_memory_mb(self):
        return self.config.get('watchdog_max_memory_mb') if self.config else None

    @watchdog_max_memory_mb.setter
    def watchdog_max_memory_mb(self, val):
        self._set_config_key('watchdog_max_memory_mb', val)

    @property
    def watchdog_max_memory_duration(self):
        return self.config.get('watchdog_max_memory_duration', 30) if self.config else 30

    @watchdog_max_memory_duration.setter
    def watchdog_max_memory_duration(self, val):
        self._set_config_key('watchdog_max_memory_duration', val)

    @property
    def log_storage_id(self):
        return self.config.get('log_storage_id') if self.config else None

    @log_storage_id.setter
    def log_storage_id(self, val):
        self._set_config_key('log_storage_id', val)

    @property
    def ffmpeg_build_id(self):
        return self.config.get('ffmpeg_build_id') if self.config else None

    @ffmpeg_build_id.setter
    def ffmpeg_build_id(self, val):
        self._set_config_key('ffmpeg_build_id', val)

    @property
    def debug_mode(self):
        return self.config.get('debug_mode', False) if self.config else False

    @debug_mode.setter
    def debug_mode(self, val):
        self._set_config_key('debug_mode', val)

    @property
    def network_timeout(self):
        return self.config.get('network_timeout', 15) if self.config else 15

    @network_timeout.setter
    def network_timeout(self, val):
        self._set_config_key('network_timeout', val)

    @property
    def allow_auto_start_deps(self):
        return self.config.get('allow_auto_start_deps', True) if self.config else True

    @allow_auto_start_deps.setter
    def allow_auto_start_deps(self, val):
        self._set_config_key('allow_auto_start_deps', bool(val))

    @property
    def allow_auto_stop_deps(self):
        return self.config.get('allow_auto_stop_deps', True) if self.config else True

    @allow_auto_stop_deps.setter
    def allow_auto_stop_deps(self, val):
        self._set_config_key('allow_auto_stop_deps', bool(val))

    @property
    def watchdog_circuit_breaker(self):
        return self.config.get('watchdog_circuit_breaker', True) if self.config else True

    @watchdog_circuit_breaker.setter
    def watchdog_circuit_breaker(self, val):
        self._set_config_key('watchdog_circuit_breaker', bool(val))

    @property
    def signal_watchdog(self):
        return self.config.get('signal_watchdog', {}) if self.config else {}

    @signal_watchdog.setter
    def signal_watchdog(self, val):
        self._set_config_key('signal_watchdog', val or {})

    @property
    def fallback_input(self):
        return self.config.get('fallback_input', {}) if self.config else {}

    @fallback_input.setter
    def fallback_input(self, val):
        self._set_config_key('fallback_input', val or {})

    @property
    def mediamtx_config(self):
        return self.config.get('mediamtx_config', {}) if self.config else {}

    @mediamtx_config.setter
    def mediamtx_config(self, val):
        self._set_config_key('mediamtx_config', val)

    @property
    def icecast_config(self):
        return self.config.get('icecast_config', {}) if self.config else {}

    @icecast_config.setter
    def icecast_config(self, val):
        self._set_config_key('icecast_config', val)

    @property
    def pipewire_config(self):
        return self.config.get('pipewire_config', {}) if self.config else {}

    @pipewire_config.setter
    def pipewire_config(self, val):
        self._set_config_key('pipewire_config', val)

    @property
    def desktop_config(self):
        return self.config.get('desktop_config', {}) if self.config else {}

    @desktop_config.setter
    def desktop_config(self, val):
        self._set_config_key('desktop_config', val)

    @property
    def kiosk_config(self):
        return self.config.get('kiosk_config', {}) if self.config else {}

    @kiosk_config.setter
    def kiosk_config(self, val):
        self._set_config_key('kiosk_config', val)

    @property
    def software_type(self):
        return self.config.get('software_type') if self.config else None

    @software_type.setter
    def software_type(self, val):
        self._set_config_key('software_type', val)

    @property
    def software_version(self):
        return self.config.get('software_version') if self.config else None

    @software_version.setter
    def software_version(self, val):
        self._set_config_key('software_version', val)

    @property
    def software_build_id(self):
        return self.config.get('software_build_id') if self.config else None

    @software_build_id.setter
    def software_build_id(self, val):
        self._set_config_key('software_build_id', val)

    @property
    def last_error(self):
        return self.config.get('last_error') if self.config else None

    @last_error.setter
    def last_error(self, val):
        self._set_config_key('last_error', val)

    @property
    def error_message(self):
        return self.last_error

    @error_message.setter
    def error_message(self, val):
        self.last_error = val

    _MEDIAMTX_RELOADABLE_KEYS = frozenset({
        "paths", "security",
        "publish_user", "publishUser", "publish_pass", "publishPass",
        "read_user", "readUser", "read_pass", "readPass",
        "log_level", "hls_segment_count", "hls_segment_duration", "hls_storage_id",
    })
    _ICECAST_RELOADABLE_KEYS = frozenset({
        "mounts", "clients_limit", "sources_limit", "burst_size",
        "hostname", "location", "admin_email",
        "source_password", "admin_user", "admin_password", "relay_password",
        "http_headers", "fileserve", "root_alias", "yp_directory_enabled",
        "queue_size", "client_timeout", "header_timeout", "source_timeout",
    })

    @staticmethod
    def _effective_build_id(cfg: dict):
        if not isinstance(cfg, dict):
            return None
        return cfg.get("software_build_id") or cfg.get("ffmpeg_build_id") or cfg.get("build_id")

    @staticmethod
    def _norm_bind_addr(val) -> str:
        s = str(val or "").strip()
        return "" if s in ("", "0.0.0.0", "::") else s

    @classmethod
    def _normalize_icecast_mounts(cls, mounts) -> list:
        if not isinstance(mounts, list):
            return []
        norm = []
        for m in mounts:
            if not isinstance(m, dict):
                continue
            m_name = str(m.get("mount_name") or "").strip()
            if m_name and not m_name.startswith("/"):
                m_name = "/" + m_name
            fb = str(m.get("fallback_mount") or "").strip()
            if fb and not fb.startswith("/"):
                fb = "/" + fb
            relay_en = bool(m.get("relay_enabled", False))
            norm.append({
                "mount_name": m_name,
                "max_listeners": m.get("max_listeners") or None,
                "fallback_mount": fb,
                "fallback_override": bool(m.get("fallback_override", True)) if fb else m.get("fallback_override", True),
                "fallback_when_full": m.get("fallback_when_full"),
                "public": m.get("public"),
                "intro": str(m.get("intro") or "").strip(),
                "burst_size": m.get("burst_size") or None,
                "source_password": str(m.get("source_password") or "").strip(),
                "relay_enabled": relay_en,
                "relay_url": str(m.get("relay_url") or "").strip() if relay_en else "",
                "relay_on_demand": bool(m.get("relay_on_demand", False)) if relay_en else False,
                "relay_username": str(m.get("relay_username") or "").strip() if relay_en else "",
                "relay_password": str(m.get("relay_password") or "").strip() if relay_en else "",
                "relay_shoutcast_metadata": bool(m.get("relay_shoutcast_metadata", True)) if relay_en else True,
                "relay_retry_delay": m.get("relay_retry_delay") if relay_en else None,
            })
        return norm

    @staticmethod
    def _icecast_relay_signature(ice_cfg: dict) -> list:
        mounts = ice_cfg.get("mounts") if isinstance(ice_cfg, dict) else None
        if not isinstance(mounts, list):
            return []
        relays = []
        for m in mounts:
            if not isinstance(m, dict) or not m.get("relay_enabled"):
                continue
            relays.append((
                str(m.get("mount_name") or "").strip(),
                str(m.get("relay_url") or "").strip(),
                bool(m.get("relay_on_demand", False)),
                str(m.get("relay_username") or "").strip(),
                str(m.get("relay_password") or "").strip(),
                bool(m.get("relay_shoutcast_metadata", True)),
                m.get("relay_retry_delay"),
            ))
        return sorted(relays)

    @staticmethod
    def _coerce_float(val, default: float) -> float:
        """Convert optional numeric config value to float, falling back to default."""
        if val is None or val == "":
            return float(default)
        try:
            return float(val)
        except (TypeError, ValueError):
            return float(default)

    @classmethod
    def _signal_watchdog_cli_signature(cls, cfg: dict) -> tuple:
        """
        Normalize only the signal_watchdog fields injected into FFmpeg filter graphs.
        Live Python evaluator fields (condition_logic, recovery_delay, reaction_mode,
        backup_service_id) are intentionally excluded so they apply without restart.
        """
        sw = cfg.get('signal_watchdog') if isinstance(cfg, dict) else None
        if not isinstance(sw, dict):
            return (None, None, None)

        silence_sig = None
        if bool(sw.get('silence_enabled')):
            silence_sig = (
                cls._coerce_float(sw.get('silence_threshold_db'), -50),
                cls._coerce_float(sw.get('silence_duration'), 15),
            )

        black_sig = None
        if bool(sw.get('black_enabled')):
            raw_pic = sw.get('black_picture_ratio')
            if raw_pic is None:
                raw_pic = sw.get('black_pic_th')
            raw_pix = sw.get('black_threshold')
            if raw_pix is None:
                raw_pix = sw.get('black_pix_th')
            black_sig = (
                cls._coerce_float(sw.get('black_duration'), 5),
                cls._coerce_float(raw_pic, 0.98),
                cls._coerce_float(raw_pix, 0.10),
            )

        freeze_sig = None
        if bool(sw.get('freeze_enabled')):
            freeze_sig = (
                cls._coerce_float(sw.get('freeze_duration'), 5),
                cls._coerce_float(sw.get('freeze_noise_db'), -60),
            )

        try:
            from core.zmq_fallback import is_zmq_fallback_enabled
        except ImportError:
            from backend.core.zmq_fallback import is_zmq_fallback_enabled

        fallback_sig = None
        if isinstance(cfg, dict) and is_zmq_fallback_enabled(cfg):
            fallback_sig = (
                "switch_to_fallback",
                bool(sw.get("apply_overlays_to_fallback", False)),
                json.dumps(cfg.get("fallback_input") or {}, sort_keys=True),
            )

        return (silence_sig, black_sig, freeze_sig, fallback_sig)

    @property
    def pending_change_mode(self) -> str:
        """
        Return 'none', 'reload' (apply live without restart), or 'restart'
        based on the delta between saved config and last_started_config.
        """
        if self.status != 'running' or not self.last_started_config:
            return 'none'

        current_cfg = self.config or {}
        last_started = self.last_started_config
        started_cfg = last_started.get('config') if isinstance(last_started, dict) and 'config' in last_started else last_started
        if not isinstance(started_cfg, dict):
            return 'none'

        svc_type = getattr(self, 'service_type', None) or 'ffmpeg_stream'

        if svc_type == 'mediamtx_hub':
            if self._effective_build_id(current_cfg) != self._effective_build_id(started_cfg):
                return 'restart'
            cur_m = current_cfg.get('mediamtx_config') or {}
            old_m = started_cfg.get('mediamtx_config') or {}
            changed_keys = set()
            for k in set(cur_m) | set(old_m):
                cv, ov = cur_m.get(k), old_m.get(k)
                if k == 'bind_address':
                    if self._norm_bind_addr(cv) != self._norm_bind_addr(ov):
                        changed_keys.add(k)
                elif cv != ov:
                    changed_keys.add(k)
            if not changed_keys:
                return 'none'
            return 'reload' if changed_keys.issubset(self._MEDIAMTX_RELOADABLE_KEYS) else 'restart'

        if svc_type == 'icecast_server':
            if (
                self._effective_build_id(current_cfg) != self._effective_build_id(started_cfg)
                or current_cfg.get('log_storage_id') != started_cfg.get('log_storage_id')
            ):
                return 'restart'
            cur_i = current_cfg.get('icecast_config') or {}
            old_i = started_cfg.get('icecast_config') or {}
            changed_keys = set()
            for k in set(cur_i) | set(old_i):
                if k == 'has_status_json':
                    continue
                cv, ov = cur_i.get(k), old_i.get(k)
                if k == 'bind_address':
                    if self._norm_bind_addr(cv) != self._norm_bind_addr(ov):
                        changed_keys.add(k)
                elif k == 'listen_sockets':
                    try:
                        from core.icecast_helpers import normalize_listen_sockets
                    except ImportError:
                        from backend.core.icecast_helpers import normalize_listen_sockets
                    if normalize_listen_sockets(cv) != normalize_listen_sockets(ov):
                        changed_keys.add(k)
                elif k == 'mounts':
                    if self._normalize_icecast_mounts(cv) != self._normalize_icecast_mounts(ov):
                        changed_keys.add(k)
                elif cv != ov:
                    changed_keys.add(k)
            if not changed_keys:
                return 'none'
            if not changed_keys.issubset(self._ICECAST_RELOADABLE_KEYS):
                return 'restart'
            if self._icecast_relay_signature(cur_i) != self._icecast_relay_signature(old_i):
                return 'restart'
            return 'reload'

        if svc_type == 'pipewire_hub':
            changed = (
                current_cfg.get('pipewire_config') != started_cfg.get('pipewire_config')
                or self._effective_build_id(current_cfg) != self._effective_build_id(started_cfg)
            )
            return 'restart' if changed else 'none'

        if svc_type == 'desktop':
            return 'restart' if current_cfg.get('desktop_config') != started_cfg.get('desktop_config') else 'none'

        if svc_type == 'kiosk_browser':
            return 'restart' if current_cfg.get('kiosk_config') != started_cfg.get('kiosk_config') else 'none'

        c_in, s_in = current_cfg.get('input_config'), started_cfg.get('input_config')
        c_out, s_out = current_cfg.get('output_config'), started_cfg.get('output_config')
        c_codec, s_codec = current_cfg.get('codec_config'), started_cfg.get('codec_config')
        c_filter, s_filter = current_cfg.get('filter_config'), started_cfg.get('filter_config')
        c_sw = self._signal_watchdog_cli_signature(current_cfg)
        s_sw = self._signal_watchdog_cli_signature(started_cfg)
        changed = (
            (c_in != s_in)
            or (c_out != s_out)
            or (c_codec != s_codec)
            or (c_filter != s_filter)
            or (c_sw != s_sw)
        )
        return 'restart' if changed else 'none'

    @property
    def pending_changes(self) -> bool:
        return self.pending_change_mode != 'none'


class ServiceDependency(Base):
    __tablename__ = 'service_dependencies'

    id = Column(Integer, primary_key=True)
    consumer_type = Column(String, nullable=False)  # 'service' or 'task'
    consumer_id = Column(Integer, nullable=False)   # FK to services.id or scheduled_tasks.id
    provider_service_id = Column(Integer, ForeignKey('services.id'), nullable=False)
    is_auto_managed = Column(Boolean, default=True)

    provider_service = relationship("Service", foreign_keys=[provider_service_id])


class ServiceLog(Base):
    __tablename__ = 'service_logs'

    id = Column(Integer, primary_key=True)
    service_id = Column(Integer, ForeignKey('services.id'))
    timestamp = Column(DateTime, default=datetime.datetime.utcnow)
    level = Column(String)  # 'INFO', 'ERROR', 'DEBUG'
    message = Column(String)

    service = relationship("Service", back_populates="logs")

    def __init__(self, **kwargs):
        if 'process_id' in kwargs:
            kwargs['service_id'] = kwargs.pop('process_id')
        super().__init__(**kwargs)

    @property
    def process_id(self):
        return self.service_id

    @process_id.setter
    def process_id(self, val):
        self.service_id = val


Service.logs = relationship("ServiceLog", order_by=ServiceLog.id, back_populates="service", cascade="all, delete-orphan")

MediaProcess = Service
ProcessLog = ServiceLog


class SystemSettings(Base):
    __tablename__ = 'system_settings'

    id = Column(Integer, primary_key=True)
    node_name = Column(String, default="FFMPEG-GUI Standalone")
    lcd_alias = Column(String, default="NODE-01")
    gui_password = Column(String, nullable=True)  # Null means open access
    logo_text = Column(String, default="FF")
    logo_path = Column(String, nullable=True)     # Path to custom uploaded logo
    accent_color = Column(String, default="#FF6B00")  # Default Brand Orange
    auto_reload_ssl_services = Column(Boolean, default=True)
    broadcast_standard = Column(String, default="50hz")
    default_decklink_format = Column(String, nullable=True, default="Hi50")

    # LCD Settings
    lcd_enabled = Column(Boolean, default=False)
    lcd_port = Column(String, default="/dev/ttyACM0")
    lcd_model = Column(String, default="cfa635")
    lcd_brightness = Column(Integer, default=100)
    lcd_dim_brightness = Column(Integer, default=20)
    lcd_dim_timeout = Column(Integer, default=30)
    lcd_led0_profile = Column(String, default="heartbeat")
    lcd_led1_profile = Column(String, default="streams")
    lcd_led2_profile = Column(String, default="tasks")
    lcd_led3_profile = Column(String, default="alert")

    # Brute-force & Security Settings
    brute_force_enabled = Column(Boolean, default=True)
    brute_force_max_attempts = Column(Integer, default=5)
    brute_force_window_seconds = Column(Integer, default=300)
    brute_force_lockout_seconds = Column(Integer, default=900)
    brute_force_whitelist = Column(Text, nullable=True)

    # Thermal & Hardware Health Settings
    thermal_warning_threshold = Column(Integer, default=75)
    thermal_critical_threshold = Column(Integer, default=85)
    thermal_active_protection = Column(Boolean, default=False)

    # LAN Discovery Beacon Settings
    discovery_beacon_enabled = Column(Boolean, default=True)

    # CloudHub Reverse Tunnel & Bastion Settings
    cloudhub_enabled = Column(Boolean, default=False)
    cloudhub_url = Column(String, nullable=True)
    cloudhub_node_id = Column(String, nullable=True)
    cloudhub_tunnel_secret = Column(String, nullable=True)
    cloudhub_sso_enabled = Column(Boolean, default=True)
    cloudhub_org_name = Column(String, nullable=True)
    cloudhub_group_name = Column(String, nullable=True)

    # Metrics Exporter (Prometheus / OpenMetrics) Settings
    metrics_exporter_enabled = Column(Boolean, default=False)
    metrics_exporter_token = Column(String, nullable=True)
    metrics_exporter_allowed_ips = Column(Text, nullable=True)

    # High Availability (HA-1) Node Identity & SSL Trigger
    ha_node_id = Column(String, nullable=True)
    ha_weight = Column(Integer, default=100)
    ha_ssl_trigger_key = Column(String, nullable=True)

    last_updated = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)



class ScheduledTask(Base):
    __tablename__ = 'scheduled_tasks'

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    is_active = Column(Boolean, default=True)
    is_system = Column(Boolean, default=False)
    command = Column(String, nullable=True)

    input_config = Column(JSON, nullable=False)
    output_config = Column(JSON, nullable=False)
    codec_config = Column(JSON, nullable=False)
    filter_config = Column(JSON, nullable=True)
    ffmpeg_build_id = Column(Integer, ForeignKey('software_builds.id'), nullable=True)

    schedule_type = Column(String, nullable=False)  # 'manual', 'one_shot', 'recurring'
    schedule_cron = Column(String, nullable=True)
    schedule_datetime = Column(DateTime, nullable=True)
    next_run = Column(DateTime, nullable=True)

    duration_type = Column(String, default='input_dependent')  # 'timer', 'end_time', 'input_dependent'
    duration_seconds = Column(Integer, nullable=True)
    duration_end_time = Column(DateTime, nullable=True)

    retry_policy = Column(JSON, nullable=True)

    allow_auto_start_deps = Column(Boolean, default=True)
    allow_auto_stop_deps = Column(Boolean, default=True)

    alias = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)

    executions = relationship("TaskExecution", back_populates="task", cascade="all, delete-orphan")


class TaskExecution(Base):
    __tablename__ = 'task_executions'

    id = Column(Integer, primary_key=True)
    task_id = Column(Integer, ForeignKey('scheduled_tasks.id'), nullable=False)
    
    status = Column(String, default='pending')  # 'pending', 'running', 'finished', 'error', 'stopped', 'interrupted'
    pid = Column(Integer, nullable=True)
    started_at = Column(DateTime, nullable=True)
    stopped_at = Column(DateTime, nullable=True)
    
    duration_limit_seconds = Column(Integer, nullable=True)
    retry_count = Column(Integer, default=0)

    cpu_usage = Column(Integer, default=0)
    ram_usage = Column(Integer, default=0)
    bitrate = Column(String, default="0 kb/s")
    fps = Column(String, default="0")
    speed = Column(String, default="0x")

    exit_code = Column(Integer, nullable=True)
    error_message = Column(String, nullable=True)

    task = relationship("ScheduledTask", back_populates="executions")
    logs = relationship("TaskExecutionLog", back_populates="execution", cascade="all, delete-orphan")


class TaskExecutionLog(Base):
    __tablename__ = 'task_execution_logs'

    id = Column(Integer, primary_key=True)
    execution_id = Column(Integer, ForeignKey('task_executions.id'), nullable=False)
    timestamp = Column(DateTime, default=datetime.datetime.utcnow)
    level = Column(String)  # 'INFO', 'WARNING', 'ERROR'
    message = Column(String)

    execution = relationship("TaskExecution", back_populates="logs")


class Storage(Base):
    __tablename__ = 'storages'

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    path = Column(String, nullable=False)
    type = Column(String, nullable=False)  # 'build', 'media', 'hls', 'logs', 'sdk', 'preview', 'cache'
    is_default = Column(Boolean, default=False)
    route_path = Column(String, nullable=True)  # Optional HTTP route path for HLS serving
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    # High Availability (HA-2A) Shared Media Storage fields
    is_ha_shared = Column(Boolean, default=False)
    ha_storage_key = Column(String, nullable=True, index=True)
    ha_storage_fs_type = Column(String, nullable=True)
    ha_storage_verified_at = Column(DateTime, nullable=True)
    ha_storage_verify_status = Column(String, default='unverified')  # 'verified', 'unverified', 'failed', 'partial_offline'
    ha_storage_verify_detail = Column(Text, nullable=True)

    builds = relationship("SoftwareBuild", back_populates="storage")


class InstalledSdk(Base):
    __tablename__ = 'installed_sdks'

    id = Column(Integer, primary_key=True)
    target_app = Column(String, default="ffmpeg")
    sdk_type = Column(String, nullable=False)
    name = Column(String, nullable=False)
    version = Column(String, nullable=False)
    storage_id = Column(Integer, ForeignKey('storages.id'), nullable=True)
    relative_path = Column(String, nullable=False)
    size_bytes = Column(BigInteger, default=0)
    status = Column(String, default="ready")
    metadata_json = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    storage = relationship("Storage")


class PeerInboundKey(Base):
    __tablename__ = 'peer_inbound_keys'

    id = Column(Integer, primary_key=True)
    alias = Column(String, nullable=False)
    token_id = Column(String, unique=True, index=True, nullable=False)
    secret_key = Column(String, nullable=False)
    allowed_services = Column(JSON, nullable=True)  # None = all shared services, or list of IDs
    status = Column(String, default='active')  # 'active', 'suspended', 'revoked'
    allow_ha_replication = Column(Boolean, default=False)
    ha_ssl_sync_enabled = Column(Boolean, default=False)
    ha_group = Column(String, nullable=True)
    ha_weight = Column(Integer, default=100)
    node_role = Column(String, default='member', nullable=False)  # 'member' | 'voter_only'
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    last_used_at = Column(DateTime, nullable=True)


class PeerRemoteNode(Base):
    __tablename__ = 'peer_remote_nodes'

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    base_url = Column(String, nullable=False)
    token_id = Column(String, nullable=False)
    secret_key = Column(String, nullable=False)
    status = Column(String, default='offline')  # 'online', 'offline', 'error'
    latency_ms = Column(Integer, nullable=True)
    catalog_version = Column(Integer, default=0)
    cached_services_json = Column(JSON, default=list)
    last_seen = Column(DateTime, nullable=True)
    last_error = Column(String, nullable=True)
    allow_ha_replication = Column(Boolean, default=False)
    ha_ssl_sync_enabled = Column(Boolean, default=False)
    ha_group = Column(String, nullable=True)
    ha_weight = Column(Integer, default=100)
    node_role = Column(String, default='member', nullable=False)  # 'member' | 'voter_only'
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class HATrigger(Base):
    """Autonomous HA role trigger driven by local VIP presence or external signal."""
    __tablename__ = 'ha_triggers'

    id = Column(Integer, primary_key=True, autoincrement=True)
    key = Column(String, unique=True, index=True, nullable=False)
    name = Column(String, nullable=False)
    trigger_type = Column(String, default='ip_presence', nullable=False)  # 'ip_presence' | 'external_signal' | 'cluster_election'
    target_ip = Column(String, nullable=True)
    interface_name = Column(String, nullable=True)
    hold_off_seconds = Column(Integer, default=3, nullable=False)
    demote_grace_seconds = Column(Integer, default=1, nullable=False)
    flap_window_seconds = Column(Integer, default=300, nullable=False)
    flap_threshold = Column(Integer, default=4, nullable=False)
    health_enabled = Column(Boolean, default=False, nullable=False)
    election_heartbeat_interval_seconds = Column(Integer, default=2, nullable=False)
    election_lease_ttl_seconds = Column(Integer, default=10, nullable=False)
    election_preempt = Column(Boolean, default=False, nullable=False)
    election_peer_ids = Column(JSON, nullable=True)
    last_state = Column(String, default='standby', nullable=False)  # 'active' | 'standby' | 'unknown'
    last_changed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)


class HAEditLock(Base):
    """Distributed TTL edit lock lease for HA Config Unlock coordination across peers."""
    __tablename__ = 'ha_edit_locks'

    ha_uuid = Column(String, primary_key=True)
    holder_node_id = Column(String, nullable=False)
    holder_node_name = Column(String, nullable=False)
    holder_actor = Column(String, nullable=True)
    lock_token = Column(String, nullable=False)
    base_revision = Column(Integer, default=0, nullable=False)
    degraded_mode = Column(Boolean, default=False, nullable=False)
    acquired_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    expires_at = Column(DateTime, nullable=False, index=True)


class HADeletedTombstone(Base):
    """Delete tombstone preventing cluster-deleted HA services from resurrecting on reconnect."""
    __tablename__ = 'ha_deleted_tombstones'

    ha_uuid = Column(String, primary_key=True)
    deleted_revision = Column(Integer, default=1, nullable=False)
    deleted_by_node = Column(String, nullable=True)
    deleted_at = Column(DateTime, default=datetime.datetime.utcnow, index=True, nullable=False)


class AuditLog(Base):
    """Immutable audit trail of human-initiated actions and state modifications."""
    __tablename__ = 'audit_logs'

    id = Column(Integer, primary_key=True, autoincrement=True)
    timestamp = Column(DateTime, default=datetime.datetime.utcnow, index=True, nullable=False)
    channel = Column(String(50), default="local_gui", nullable=False)  # "cloudhub", "local_gui", "local_cli"
    username = Column(String(100), default="admin", nullable=False, index=True)
    ip_address = Column(String(64), nullable=True)
    action = Column(String(100), nullable=False, index=True)  # SERVICE_START, SERVICE_STOP, SERVICE_UPDATE, etc.
    target_type = Column(String(50), nullable=False)  # service, task, settings, forge, software
    target_id = Column(String(100), nullable=True)
    target_name = Column(String(200), nullable=True)
    changes = Column(Text, nullable=True)  # Concise semantic delta
    details = Column(Text, nullable=True)


class MediaFolder(Base):
    """Directory node inside a Media Storage carrying ownership and CloudHub visibility."""
    __tablename__ = 'media_folders'
    __table_args__ = (
        UniqueConstraint('storage_id', 'relative_dir', name='uq_media_folders_storage_dir'),
    )

    id = Column(Integer, primary_key=True)
    storage_id = Column(Integer, ForeignKey('storages.id'), nullable=False, index=True)
    parent_id = Column(Integer, ForeignKey('media_folders.id'), nullable=True, index=True)
    name = Column(String, nullable=False)
    relative_dir = Column(String, nullable=False, default="")
    is_system = Column(Boolean, default=False)
    is_owner_folder = Column(Boolean, default=False)
    owner_username = Column(String, nullable=True)
    visibility = Column(String, default='shared_write')  # 'private', 'shared_read', 'shared_write'
    created_by = Column(String, default='system', nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)

    storage = relationship("Storage")
    assets = relationship("MediaAsset", back_populates="folder", cascade="all, delete-orphan")


class MediaAsset(Base):
    """Catalogued media file inside a MediaFolder with ffprobe technical metadata."""
    __tablename__ = 'media_assets'
    __table_args__ = (
        UniqueConstraint('storage_id', 'relative_path', name='uq_media_assets_storage_path'),
    )

    id = Column(Integer, primary_key=True)
    storage_id = Column(Integer, ForeignKey('storages.id'), nullable=False, index=True)
    folder_id = Column(Integer, ForeignKey('media_folders.id'), nullable=False, index=True)
    relative_path = Column(String, nullable=False)
    filename = Column(String, nullable=False)
    media_kind = Column(String, default='other', nullable=False)  # 'video', 'audio', 'image', 'other'
    status = Column(String, default='ingesting', nullable=False)  # 'ingesting', 'recording', 'ready', 'missing', 'error'
    origin = Column(String, default='upload', nullable=False)     # 'upload', 'ffmpeg_output', 'discovered'
    size_bytes = Column(BigInteger, default=0)
    mtime_ns = Column(BigInteger, default=0)
    mime_type = Column(String, nullable=True)
    container_format = Column(String, nullable=True)
    duration_sec = Column(Float, nullable=True)
    width = Column(Integer, nullable=True)
    height = Column(Integer, nullable=True)
    fps = Column(Float, nullable=True)
    video_codec = Column(String, nullable=True)
    audio_codec = Column(String, nullable=True)
    audio_channels = Column(Integer, nullable=True)
    sample_rate = Column(Integer, nullable=True)
    bitrate_kbps = Column(Integer, nullable=True)
    has_alpha = Column(Boolean, default=False)
    browser_playable = Column(Boolean, default=False)
    probe_error = Column(Text, nullable=True)
    source_service_id = Column(Integer, nullable=True)
    source_task_id = Column(Integer, nullable=True)
    created_by = Column(String, default='system', nullable=False)
    created_channel = Column(String, default='local_gui', nullable=False)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)

    storage = relationship("Storage")
    folder = relationship("MediaFolder", back_populates="assets")


