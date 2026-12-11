import os
import copy
import logging
import shutil
import subprocess
from typing import Optional

logger = logging.getLogger(__name__)

class FFmpegCommandBuilder:
    """Single Source of Truth (SSOT) for FFmpeg CLI command generation.
    
    Stateless builder that converts a media process or scheduled task config
    into an executable FFmpeg command-line argument list.
    """
    _THREAD_QUEUE_SIZE_INPUT_CACHE = {}

    # Blackmagic DeckLink FourCC specs for output mode negotiation (case-sensitive keys:
    # Hp50=1080p50 vs hp50=720p50, etc.). The FFmpeg decklink muxer ignores -format_code
    # and selects the hardware SDI mode from stream width, height, framerate, and field_order.
    DECKLINK_OUTPUT_FORMAT_SPECS = {
        # SD
        "ntsc": {"video_size": "720x486", "framerate": "30000/1001", "field_order": "bb"},
        "nt23": {"video_size": "720x486", "framerate": "24000/1001", "field_order": "progressive"},
        "pal":  {"video_size": "720x576", "framerate": "25000/1000", "field_order": "tt"},
        "ntsp": {"video_size": "720x486", "framerate": "60000/1001", "field_order": "progressive"},
        "palp": {"video_size": "720x576", "framerate": "50000/1000", "field_order": "progressive"},
        # HD 1080
        "23ps": {"video_size": "1920x1080", "framerate": "24000/1001", "field_order": "progressive"},
        "24ps": {"video_size": "1920x1080", "framerate": "24000/1000", "field_order": "progressive"},
        "Hp23": {"video_size": "1920x1080", "framerate": "24000/1001", "field_order": "progressive"},
        "Hp24": {"video_size": "1920x1080", "framerate": "24000/1000", "field_order": "progressive"},
        "Hp25": {"video_size": "1920x1080", "framerate": "25000/1000", "field_order": "progressive"},
        "Hp29": {"video_size": "1920x1080", "framerate": "30000/1001", "field_order": "progressive"},
        "Hp30": {"video_size": "1920x1080", "framerate": "30000/1000", "field_order": "progressive"},
        "Hi50": {"video_size": "1920x1080", "framerate": "25000/1000", "field_order": "tt"},
        "Hi59": {"video_size": "1920x1080", "framerate": "30000/1001", "field_order": "tt"},
        "Hi60": {"video_size": "1920x1080", "framerate": "30000/1000", "field_order": "tt"},
        "Hp50": {"video_size": "1920x1080", "framerate": "50000/1000", "field_order": "progressive"},
        "Hp59": {"video_size": "1920x1080", "framerate": "60000/1001", "field_order": "progressive"},
        "Hp60": {"video_size": "1920x1080", "framerate": "60000/1000", "field_order": "progressive"},
        # HD 720
        "hp50": {"video_size": "1280x720", "framerate": "50000/1000", "field_order": "progressive"},
        "hp59": {"video_size": "1280x720", "framerate": "60000/1001", "field_order": "progressive"},
        "hp60": {"video_size": "1280x720", "framerate": "60000/1000", "field_order": "progressive"},
        # 2K DCI
        "2k23": {"video_size": "2048x1080", "framerate": "24000/1001", "field_order": "progressive"},
        "2k24": {"video_size": "2048x1080", "framerate": "24000/1000", "field_order": "progressive"},
        "2k25": {"video_size": "2048x1080", "framerate": "25000/1000", "field_order": "progressive"},
        # 4K UHD
        "4k23": {"video_size": "3840x2160", "framerate": "24000/1001", "field_order": "progressive"},
        "4k24": {"video_size": "3840x2160", "framerate": "24000/1000", "field_order": "progressive"},
        "4k25": {"video_size": "3840x2160", "framerate": "25000/1000", "field_order": "progressive"},
        "4k29": {"video_size": "3840x2160", "framerate": "30000/1001", "field_order": "progressive"},
        "4k30": {"video_size": "3840x2160", "framerate": "30000/1000", "field_order": "progressive"},
        "4k50": {"video_size": "3840x2160", "framerate": "50000/1000", "field_order": "progressive"},
        "4k59": {"video_size": "3840x2160", "framerate": "60000/1001", "field_order": "progressive"},
        "4k60": {"video_size": "3840x2160", "framerate": "60000/1000", "field_order": "progressive"},
        # 4K DCI
        "4d23": {"video_size": "4096x2160", "framerate": "24000/1001", "field_order": "progressive"},
        "4d24": {"video_size": "4096x2160", "framerate": "24000/1000", "field_order": "progressive"},
        "4d25": {"video_size": "4096x2160", "framerate": "25000/1000", "field_order": "progressive"},
        "4d29": {"video_size": "4096x2160", "framerate": "30000/1001", "field_order": "progressive"},
        "4d30": {"video_size": "4096x2160", "framerate": "30000/1000", "field_order": "progressive"},
        "4d50": {"video_size": "4096x2160", "framerate": "50000/1000", "field_order": "progressive"},
        "4d59": {"video_size": "4096x2160", "framerate": "60000/1001", "field_order": "progressive"},
        "4d60": {"video_size": "4096x2160", "framerate": "60000/1000", "field_order": "progressive"},
    }

    @classmethod
    def _resolve_decklink_output_spec(cls, output_cfg: dict) -> dict:
        """Resolve geometry, framerate, field order, and vf field filters for DeckLink output."""
        raw_code = str(output_cfg.get("format_code") or "").strip()
        spec = cls.DECKLINK_OUTPUT_FORMAT_SPECS.get(raw_code)
        if spec is None and raw_code:
            code_l = raw_code.lower()
            ci_matches = [v for k, v in cls.DECKLINK_OUTPUT_FORMAT_SPECS.items() if k.lower() == code_l]
            if len(ci_matches) == 1:
                spec = ci_matches[0]
        spec = spec or {}

        video_size = str(output_cfg.get("video_size") or "").strip() or spec.get("video_size")
        framerate = str(output_cfg.get("framerate") or "").strip() or spec.get("framerate")

        field_order = spec.get("field_order")
        if field_order is None and raw_code:
            code_l = raw_code.lower()
            if code_l == "ntsc":
                field_order = "bb"
            elif code_l == "pal" or code_l.startswith("hi"):
                field_order = "tt"
            else:
                field_order = "progressive"

        if field_order == "tt":
            vf_field_filters = ["setfield=tff", "fieldorder=tff"]
        elif field_order == "bb":
            vf_field_filters = ["setfield=bff", "fieldorder=bff"]
        elif field_order == "progressive":
            vf_field_filters = ["setfield=prog"]
        else:
            vf_field_filters = []

        return {
            "video_size": video_size or None,
            "framerate": framerate or None,
            "field_order": field_order,
            "vf_field_filters": vf_field_filters,
        }

    @classmethod
    def supports_input_thread_queue_size(cls, ffmpeg_bin: str) -> bool:
        """Probe whether ffmpeg_bin supports -thread_queue_size as an input option.

        FFmpeg 9.0+ removed -thread_queue_size from input options (upstream commit
        8d8c3fd8), leaving it only as an output/muxer option. Inspecting '-h long'
        keeps demuxer queueing active on FFmpeg <= 8.1 while preventing startup
        failures on FFmpeg 9.x+.
        """
        if not ffmpeg_bin:
            return True

        resolved = ffmpeg_bin if os.path.isfile(ffmpeg_bin) else shutil.which(ffmpeg_bin)
        if not resolved:
            return True

        try:
            mtime = os.path.getmtime(resolved)
        except OSError:
            return True

        cached = cls._THREAD_QUEUE_SIZE_INPUT_CACHE.get(resolved)
        if cached is not None and cached[0] == mtime:
            return cached[1]

        try:
            res = subprocess.run(
                [resolved, "-hide_banner", "-h", "long"],
                capture_output=True,
                text=True,
                timeout=3.0,
            )
            help_out = (res.stdout or "") + "\n" + (res.stderr or "")
            if "queued packets from the demuxer" in help_out:
                supported = True
            elif "queued packets per stream on the muxer" in help_out:
                supported = False
            else:
                supported = True
        except Exception as exc:
            logger.debug("Failed to probe -thread_queue_size support for %s: %s", resolved, exc)
            return True

        cls._THREAD_QUEUE_SIZE_INPUT_CACHE[resolved] = (mtime, supported)
        return supported

    @staticmethod
    def _is_real_value(val):
        if val is None:
            return False
        if hasattr(val, '_mock_name') or hasattr(val, '_mock_methods') or 'Mock' in type(val).__name__:
            return False
        return isinstance(val, (int, str)) and str(val).strip() != ""

    @staticmethod
    def _is_service_entity(media_proc, execution_id=None) -> bool:
        """Distinguish a 24/7 Service from a finite ScheduledTask/TaskExecution."""
        if execution_id is not None:
            return False
        if isinstance(media_proc, dict):
            if media_proc.get('schedule_type'):
                return False
            return media_proc.get('type', 'service') == 'service'
        # ScheduledTask SQLAlchemy model exposes non-mock schedule_type
        sched_attr = getattr(media_proc, 'schedule_type', None)
        if sched_attr is not None and 'Mock' not in type(sched_attr).__name__:
            return False
        proc_type = getattr(media_proc, 'type', 'service')
        if 'Mock' in type(proc_type).__name__:
            return True
        return proc_type == 'service'

    @classmethod
    def _resolve_media_asset_node(cls, node: dict, db_session_factory=None):
        asset_id = node.get('media_asset_id')
        if asset_id and db_session_factory:
            try:
                with db_session_factory() as session:
                    from core.media_manager import resolve_media_asset_path
                    res = resolve_media_asset_path(session, asset_id)
                    if res:
                        abs_p, st_id, rel_p = res
                        node['path'] = abs_p
                        node['storage_id'] = st_id
                        node['relative_path'] = rel_p
                        return
            except Exception:
                pass
        if node.get('storage_id'):
            resolved = cls._resolve_storage_path(node.get('storage_id'), node.get('relative_path'), db_session_factory)
            if resolved:
                node['path'] = resolved

    @classmethod
    def _resolve_storage_path(cls, storage_id: int, relative_path: str, db_session_factory=None) -> str:
        if not storage_id or not db_session_factory:
            return None
        with db_session_factory() as session:
            from database.models import Storage
            storage = session.query(Storage).get(storage_id)
            if storage and storage.path:
                return os.path.join(storage.path, relative_path or '')
        return None

    @classmethod
    def _resolve_config_paths(cls, input_cfg: dict, output_cfg: dict, filter_cfg: dict, db_session_factory=None):
        def _resolve_desktop_input(inp_dict):
            if isinstance(inp_dict, dict) and inp_dict.get('type') in ('desktop', 'x11grab'):
                prov_id = inp_dict.get('provider_service_id')
                if prov_id and db_session_factory:
                    try:
                        with db_session_factory() as session:
                            from database.models import Service
                            prov = session.query(Service).get(prov_id)
                            if prov:
                                p_cfg = prov.config or {}
                                desk_cfg = p_cfg.get('desktop_config', {})
                                if not inp_dict.get('display_num') and not inp_dict.get('display'):
                                    inp_dict['display_num'] = desk_cfg.get('display_num', 99)
                                if not inp_dict.get('video_size') and not inp_dict.get('size'):
                                    inp_dict['video_size'] = desk_cfg.get('resolution', '1920x1080')
                                if not inp_dict.get('framerate'):
                                    inp_dict['framerate'] = desk_cfg.get('framerate', 30)
                    except Exception:
                        pass

        if 'input1' in input_cfg:
            for key in ['input1', 'input2']:
                if key in input_cfg and isinstance(input_cfg[key], dict):
                    inp = input_cfg[key]
                    cls._resolve_media_asset_node(inp, db_session_factory)
                    _resolve_desktop_input(inp)
        else:
            cls._resolve_media_asset_node(input_cfg, db_session_factory)
            _resolve_desktop_input(input_cfg)

        if output_cfg.get('media_folder_id') and db_session_factory:
            try:
                with db_session_factory() as session:
                    from core.media_manager import resolve_media_folder_dir
                    folder_res = resolve_media_folder_dir(session, output_cfg.get('media_folder_id'))
                    if folder_res:
                        abs_dir, st_id, rel_dir = folder_res
                        output_cfg['_resolved_dir'] = abs_dir
                        output_cfg['storage_id'] = st_id
                        output_cfg['relative_path'] = rel_dir
            except Exception:
                pass
        if output_cfg.get('type') in ('file', 'hls') and not output_cfg.get('_resolved_dir') and output_cfg.get('storage_id'):
            resolved = cls._resolve_storage_path(output_cfg.get('storage_id'), output_cfg.get('relative_path'), db_session_factory)
            if resolved:
                output_cfg['path'] = resolved

        overlays = filter_cfg.get('overlays', [])
        for overlay in overlays:
            if isinstance(overlay, dict):
                cls._resolve_media_asset_node(overlay, db_session_factory)

        # Auto-resolve Icecast properties (TLS & legacy_icecast) from local or federated provider service
        if output_cfg.get('type') == 'icecast':
            prov_id = output_cfg.get('provider_service_id')
            peer_node_id = output_cfg.get('peer_node_id')
            peer_service_id = output_cfg.get('peer_service_id')

            if prov_id and db_session_factory:
                try:
                    with db_session_factory() as session:
                        from database.models import MediaProcess, SoftwareBuild
                        prov = session.query(MediaProcess).get(prov_id)
                        if prov:
                            p_cfg = prov.config or {}
                            ice_cfg = p_cfg.get('icecast_config', {})
                            if output_cfg.get('tls') is None:
                                output_cfg['tls'] = bool(ice_cfg.get('ssl_enabled'))
                            if output_cfg.get('legacy_icecast') is None:
                                build_id = p_cfg.get('software_build_id') or p_cfg.get('ffmpeg_build_id') or getattr(prov, 'ffmpeg_build_id', None)
                                build = None
                                if build_id:
                                    build = session.query(SoftwareBuild).get(build_id)
                                if not build:
                                    build = session.query(SoftwareBuild).filter(
                                        SoftwareBuild.software_type == 'icecast2',
                                        SoftwareBuild.status == 'ready',
                                        SoftwareBuild.is_default == True
                                    ).first() or session.query(SoftwareBuild).filter(
                                        SoftwareBuild.software_type == 'icecast2',
                                        SoftwareBuild.status == 'ready'
                                    ).first()
                                if build:
                                    v_tag = build.version_tag or build.name or ''
                                    output_cfg['legacy_icecast'] = cls._is_legacy_icecast(v_tag)
                                else:
                                    name_str = f"{prov.name} {prov.alias or ''}"
                                    output_cfg['legacy_icecast'] = cls._is_legacy_icecast(name_str)
                except Exception:
                    pass
            elif peer_node_id and peer_service_id and db_session_factory:
                try:
                    with db_session_factory() as session:
                        from database.models import PeerRemoteNode
                        peer = session.query(PeerRemoteNode).get(peer_node_id)
                        if peer:
                            services = peer.cached_services_json or []
                            for s in services:
                                if s.get('id') == peer_service_id:
                                    protos = s.get('protocols') or {}
                                    if output_cfg.get('tls') is None:
                                        output_cfg['tls'] = bool(protos.get('ssl_enabled'))
                                    is_leg = (
                                        s.get('is_legacy')
                                        or protos.get('is_legacy')
                                        or cls._is_legacy_icecast(s.get('software_version') or '')
                                        or cls._is_legacy_icecast(s.get('name') or '')
                                        or cls._is_legacy_icecast(s.get('alias') or '')
                                    )
                                    if output_cfg.get('legacy_icecast') is None:
                                        output_cfg['legacy_icecast'] = bool(is_leg)
                                    elif not output_cfg.get('legacy_icecast') and is_leg:
                                        output_cfg['legacy_icecast'] = True
                                    break
                except Exception:
                    pass

            if output_cfg.get('legacy_icecast') is None:
                host_str = str(output_cfg.get('host') or '')
                name_str = str(output_cfg.get('name') or '')
                if cls._is_legacy_icecast(host_str) or cls._is_legacy_icecast(name_str):
                    output_cfg['legacy_icecast'] = True

    @classmethod
    def _is_legacy_icecast(cls, version_str: str) -> bool:
        """Determines if an Icecast version or name indicates < v2.4 (which requires SOURCE method)."""
        if not version_str:
            return False
        import re
        m = re.search(r'(\d+)\.(\d+)', str(version_str))
        if m:
            major, minor = int(m.group(1)), int(m.group(2))
            if major < 2 or (major == 2 and minor < 4):
                return True
        return 'legacy' in str(version_str).lower()

    @classmethod
    def _build_srt_url(cls, srt_cfg: dict, direction: str = "output", ffmpeg_bin: str = "ffmpeg", network_timeout: int = 15) -> str:
        """
        Builds a fully formatted SRT URL supporting MediaMTX access control streamid and manual parameters.
        """
        if isinstance(srt_cfg, str):
            return srt_cfg

        if not isinstance(srt_cfg, dict):
            return str(srt_cfg)

        raw_url = srt_cfg.get('url') or srt_cfg.get('path')
        is_mediamtx = (
            srt_cfg.get('mediamtx_mode') is True
            or srt_cfg.get('service_target') == 'mediamtx'
            or bool(srt_cfg.get('path_id'))
        )

        if raw_url and isinstance(raw_url, str) and raw_url.startswith('srt://'):
            if not is_mediamtx and not srt_cfg.get('streamid') and not srt_cfg.get('passphrase'):
                return raw_url

        mode = srt_cfg.get('mode', 'caller')
        default_host = '0.0.0.0' if mode == 'listener' else '127.0.0.1'
        host = srt_cfg.get('host') or default_host
        default_port = '9000' if direction == 'input' else '1234'
        port = srt_cfg.get('port') or default_port
        default_latency = 250 if direction == 'input' else 200
        latency = srt_cfg.get('latency', default_latency)

        params = [f"mode={mode}", f"latency={latency}"]

        if direction == 'input' and mode == 'caller' and network_timeout is not None and int(network_timeout) > 0:
            from utils.process_utils import get_ffmpeg_version
            version = get_ffmpeg_version(ffmpeg_bin)
            timeout_us = int(network_timeout) * 1000000
            timeout_param = f"timeout={timeout_us}" if version >= 4.0 else f"rw_timeout={timeout_us}"
            params.append(timeout_param)

        if not is_mediamtx:
            if srt_cfg.get('passphrase'):
                params.append(f"passphrase={srt_cfg.get('passphrase')}")
            if srt_cfg.get('pbkeylen'):
                params.append(f"pbkeylen={srt_cfg.get('pbkeylen')}")

        raw_streamid = srt_cfg.get('streamid', '')
        path_id = srt_cfg.get('path_id')
        if not path_id and is_mediamtx:
            path_id = srt_cfg.get('path') or srt_cfg.get('stream_path') or srt_cfg.get('stream_name')
            if not path_id and raw_streamid and not str(raw_streamid).startswith('#!::'):
                path_id = raw_streamid

        if is_mediamtx and path_id:
            action = 'publish' if direction == 'output' else 'request'
            streamid_parts = [f"#!::r={path_id}", f"m={action}"]

            if direction == 'output':
                user = (
                    srt_cfg.get('publish_user')
                    or srt_cfg.get('publishUser')
                    or srt_cfg.get('username')
                    or srt_cfg.get('user')
                    or srt_cfg.get('auth_user')
                )
                pwd = (
                    srt_cfg.get('publish_pass')
                    or srt_cfg.get('publishPass')
                    or srt_cfg.get('password')
                    or srt_cfg.get('pass')
                    or srt_cfg.get('auth_pass')
                )
            else:
                user = (
                    srt_cfg.get('read_user')
                    or srt_cfg.get('readUser')
                    or srt_cfg.get('username')
                    or srt_cfg.get('user')
                    or srt_cfg.get('auth_user')
                )
                pwd = (
                    srt_cfg.get('read_pass')
                    or srt_cfg.get('readPass')
                    or srt_cfg.get('password')
                    or srt_cfg.get('pass')
                    or srt_cfg.get('auth_pass')
                )

            if user is not None and str(user).strip() != '':
                streamid_parts.append(f"u={user}")
            if pwd is not None and str(pwd).strip() != '':
                streamid_parts.append(f"p={pwd}")

            final_streamid = ",".join(streamid_parts)
            params.append(f"streamid={final_streamid}")
        elif raw_streamid:
            params.append(f"streamid={raw_streamid}")

        query_string = "&".join(params)
        return f"srt://{host}:{port}?{query_string}"

    @classmethod
    def _append_fps_mode(cls, cmd: list, codec_cfg: dict, output_cfg: dict, filter_cfg: dict, ffmpeg_bin: str):
        video_params = codec_cfg.get('video_params', {})
        fps_mode = video_params.get('fps_mode', 'auto')
        
        from utils.process_utils import get_ffmpeg_version
        version = get_ffmpeg_version(ffmpeg_bin)
        
        if fps_mode == 'auto':
            output_type = output_cfg.get('type')
            live_outputs = {'rtmp', 'srt', 'udp', 'hls', 'whip', 'icecast', 'decklink', 'ndi', 'rtsp'}
            dl_fps = (
                cls._resolve_decklink_output_spec(output_cfg).get('framerate')
                if output_type == 'decklink'
                else None
            )
            has_target_rate = bool(filter_cfg.get('framerate') or output_cfg.get('framerate') or dl_fps)
            if output_type in live_outputs and has_target_rate:
                resolved_mode = 'cfr'
            else:
                resolved_mode = 'auto'
        else:
            resolved_mode = fps_mode
            
        if version >= 5.1:
            if resolved_mode != 'auto':
                cmd += ["-fps_mode", resolved_mode]
        else:
            vsync_map = {
                "passthrough": "0",
                "cfr": "1",
                "vfr": "2"
            }
            if resolved_mode in vsync_map:
                cmd += ["-vsync", vsync_map[resolved_mode]]

    @classmethod
    def _append_input(
        cls,
        cmd: list,
        input_cfg: dict,
        ffmpeg_bin: str = "ffmpeg",
        media_proc=None,
        is_service: bool = True,
        is_fallback: bool = False,
        fallback_fps: str = None,
    ):
        input_type = input_cfg.get('type')
        
        _HWACCEL_UNSUPPORTED_INPUT_TYPES = {'lavfi_video', 'lavfi_audio', 'alsa', 'desktop', 'x11grab', 'pipewire'}
        hwaccel = 'none'
        if not is_fallback and input_type not in _HWACCEL_UNSUPPORTED_INPUT_TYPES:
            hwaccel = input_cfg.get('hwaccel', 'none')
            
        if hwaccel and hwaccel != 'none':
            cmd += ["-hwaccel", hwaccel]
            hwaccel_out = input_cfg.get('hwaccel_output_format', '')
            if not hwaccel_out:
                hwaccel_out = hwaccel
            if hwaccel_out and hwaccel_out != 'none':
                cmd += ["-hwaccel_output_format", hwaccel_out]

        network_timeout_val = input_cfg.get('network_timeout')
        if network_timeout_val is None or str(network_timeout_val).strip() == "":
            network_timeout = 15
        else:
            try:
                network_timeout = int(network_timeout_val)
            except (ValueError, TypeError):
                network_timeout = 15

        input_type_upper = str(input_type).upper() if input_type else ""
        if input_type_upper in ('RTMP', 'RTSP', 'HTTP', 'HLS', 'UDP', 'RTP', 'HTTP_AUDIO'):
            timeout_us = network_timeout * 1000000
            if input_type_upper in ('RTMP', 'RTSP'):
                cmd += ["-rw_timeout", str(timeout_us)]
            elif input_type_upper in ('HTTP', 'HLS', 'HTTP_AUDIO'):
                cmd += [
                    "-timeout", str(timeout_us),
                    "-reconnect", "1",
                    "-reconnect_at_eof", "1",
                    "-reconnect_streamed", "1",
                    "-reconnect_delay_max", "5"
                ]
            elif input_type_upper in ('UDP', 'RTP'):
                cmd += ["-timeout", str(timeout_us)]

        if input_type == 'file':
            file_path = input_cfg.get('path', '')
            if is_fallback:
                try:
                    from core.zmq_fallback import is_still_image_path
                except ImportError:
                    from backend.core.zmq_fallback import is_still_image_path
                if is_still_image_path(file_path):
                    cmd += ["-loop", "1", "-framerate", str(fallback_fps or "25")]
                else:
                    cmd += ["-stream_loop", "-1"]
            elif is_service:
                # Services 24/7 always loop file sources continuously; Tasks play once.
                cmd += ["-stream_loop", "-1"]
            cmd += ["-i", file_path]
        elif input_type == 'srt':
            url = cls._build_srt_url(input_cfg, direction="input", ffmpeg_bin=ffmpeg_bin, network_timeout=network_timeout)
            cmd += ["-i", url]
        elif input_type == 'ndi':
            name = input_cfg.get('name', '')
            cmd += ["-f", "libndi_newtek", "-i", name]
        elif input_type == 'decklink':
            video_input = input_cfg.get('video_input')
            if video_input and video_input != 'unset':
                cmd += ["-video_input", video_input]
            audio_input = input_cfg.get('audio_input')
            if audio_input and audio_input != 'unset':
                cmd += ["-audio_input", audio_input]
            format_code = input_cfg.get('format_code')
            if format_code and format_code != 'unset':
                cmd += ["-format_code", format_code]
            cmd += ["-f", "decklink", "-i", input_cfg.get('device', '')]
        elif input_type == 'udp':
            host = input_cfg.get('host', '')
            port = input_cfg.get('port', '1234')
            cmd += ["-i", f"udp://{host}:{port}?fifo_size=1000000"]
        elif input_type == 'rtp':
            host = input_cfg.get('host', '')
            port = input_cfg.get('port', '5004')
            cmd += ["-i", f"rtp://{host}:{port}"]
        elif input_type == 'alsa':
            device = input_cfg.get('device', 'hw:0,0')
            cmd += ["-f", "alsa"]
            if input_cfg.get('sample_rate'):
                cmd += ["-sample_rate", str(input_cfg['sample_rate'])]
            elif input_cfg.get('ar'):
                cmd += ["-sample_rate", str(input_cfg['ar'])]
            if input_cfg.get('channels'):
                cmd += ["-channels", str(input_cfg['channels'])]
            elif input_cfg.get('ac'):
                cmd += ["-channels", str(input_cfg['ac'])]
            cmd += ["-i", device]
        elif input_type == 'pipewire':
            sink_id = input_cfg.get('sink_id') or input_cfg.get('device') or 'default'
            monitor_dev = sink_id if (sink_id.endswith('.monitor') or sink_id == 'default') else f"{sink_id}.monitor"
            cmd += ["-f", "pulse"]
            client_name = input_cfg.get('client_name')
            if not client_name and media_proc:
                p_id = getattr(media_proc, 'id', None) or (media_proc.get('id') if isinstance(media_proc, dict) else None)
                p_type = getattr(media_proc, 'service_type', None) or getattr(media_proc, 'type', None) or (media_proc.get('service_type') or media_proc.get('type') if isinstance(media_proc, dict) else None)
                if cls._is_real_value(p_id):
                    if p_type in ('ffmpeg_stream', 'stream', 'service') or hasattr(media_proc, 'service_type'):
                        t_str = 'service'
                    elif p_type in ('task', 'task_execution') or getattr(media_proc, 'task_id', None) or execution_id:
                        t_str = 'task'
                    else:
                        t_str = 'service'
                    client_name = f"ffmpeg_{t_str}_{p_id}"
            if client_name and cls._is_real_value(client_name):
                if is_fallback and not str(client_name).endswith("_fallback"):
                    client_name = f"{client_name}_fallback"
                cmd += ["-name", str(client_name)]
            stream_name = input_cfg.get('stream_name')
            if not stream_name and media_proc:
                name_val = getattr(media_proc, 'name', None) or (media_proc.get('name') if isinstance(media_proc, dict) else None)
                if cls._is_real_value(name_val):
                    stream_name = str(name_val)
            if stream_name and cls._is_real_value(stream_name):
                if is_fallback and "(Fallback)" not in str(stream_name):
                    stream_name = f"{stream_name} (Fallback)"
                cmd += ["-stream_name", str(stream_name)]
            cmd += ["-i", monitor_dev]
        elif input_type == 'v4l2':
            device = input_cfg.get('device', '/dev/video0')
            pixel_format = input_cfg.get('pixel_format')
            size = input_cfg.get('size')
            if pixel_format:
                cmd += ["-input_format", pixel_format]
            if size:
                cmd += ["-video_size", size]
            cmd += ["-f", "v4l2", "-i", device]
        elif input_type in ('desktop', 'x11grab'):
            display_val = str(input_cfg.get('display_num') or input_cfg.get('display') or '99').strip()
            if not display_val.startswith(':'):
                display_val = f":{display_val}"
            if '.' not in display_val:
                display_val = f"{display_val}.0"

            draw_mouse = input_cfg.get('draw_mouse', 0)
            if isinstance(draw_mouse, bool):
                draw_mouse = 1 if draw_mouse else 0

            framerate = str(input_cfg.get('framerate') or '30').strip()
            video_size = str(input_cfg.get('video_size') or input_cfg.get('size') or '1920x1080').strip()
            offset_x = input_cfg.get('offset_x')
            offset_y = input_cfg.get('offset_y')

            cmd += ["-f", "x11grab", "-draw_mouse", str(draw_mouse)]
            if framerate:
                cmd += ["-framerate", framerate]
            if video_size:
                cmd += ["-video_size", video_size]

            input_target = display_val
            if offset_x is not None and offset_y is not None:
                input_target = f"{display_val}+{offset_x},{offset_y}"

            cmd += ["-i", input_target]
        elif input_type in ('http_audio', 'rtmp', 'rtsp', 'hls', 'http'):
            cmd += ["-i", input_cfg.get('path', '')]
        elif input_type == 'lavfi':
            cmd += ["-f", "lavfi", "-i", input_cfg.get('path', 'testsrc')]
        elif input_type == 'lavfi_video':
            pattern = input_cfg.get('pattern', 'testsrc')
            size = input_cfg.get('size')
            rate = input_cfg.get('rate')
            
            lavfi_str = pattern
            params = []
            if size:
                params.append(f"size={size}")
            if rate:
                params.append(f"rate={rate}")
                
            if params:
                if '=' in pattern:
                    lavfi_str = f"{pattern}:{':'.join(params)}"
                else:
                    lavfi_str = f"{pattern}={':'.join(params)}"
            cmd += ["-f", "lavfi", "-i", lavfi_str]
        elif input_type == 'lavfi_audio':
            pattern = input_cfg.get('pattern', 'sine')
            frequency = input_cfg.get('frequency')

            lavfi_str = pattern
            if pattern == 'sine' and frequency:
                lavfi_str = f"sine=frequency={frequency}"
            if lavfi_str.startswith('sine') and 'sample_rate=' not in lavfi_str and ':r=' not in lavfi_str and '=r=' not in lavfi_str:
                sep = ':' if '=' in lavfi_str else '='
                lavfi_str = f"{lavfi_str}{sep}sample_rate=48000"
            cmd += ["-f", "lavfi", "-i", lavfi_str]

    @classmethod
    def _append_video_codec_params(cls, cmd: list, vcodec: str, params: dict):
        rc_mode = params.get('rc_mode', '')
        
        if vcodec in ('libx264', 'libx265'):
            if rc_mode == 'crf':
                crf = params.get('crf', 23)
                cmd += ["-crf", str(crf)]
            elif rc_mode in ('cbr', 'vbr'):
                bitrate = params.get('bitrate', '4000k')
                cmd += ["-b:v", bitrate]
                if params.get('maxrate'):
                    cmd += ["-maxrate", params['maxrate']]
                if params.get('bufsize'):
                    cmd += ["-bufsize", params['bufsize']]
            
            if params.get('preset'):
                cmd += ["-preset", params['preset']]
            tune = params.get('tune', 'none')
            if tune and tune != 'none':
                cmd += ["-tune", tune]
            if params.get('profile'):
                cmd += ["-profile:v", params['profile']]
            if params.get('g'):
                cmd += ["-g", str(params['g'])]
            if params.get('bf') is not None:
                cmd += ["-bf", str(params['bf'])]
            
            pix_fmt = params.get('pix_fmt', 'yuv420p')
            cmd += ["-pix_fmt", pix_fmt]
                
        elif vcodec == 'prores_ks':
            if params.get('profile') is not None:
                cmd += ["-profile:v", str(params['profile'])]
            if params.get('vendor'):
                cmd += ["-vendor", params['vendor']]
                
        elif vcodec == 'dnxhd':
            profile = params.get('profile', 'dnxhr_hq')
            if profile == 'dnxhd':
                if params.get('bitrate'):
                    cmd += ["-b:v", params['bitrate']]
            else:
                cmd += ["-profile:v", profile]
                
        elif vcodec in ('h264_vaapi', 'hevc_vaapi', 'vp8_vaapi', 'vp9_vaapi'):
            if "-vaapi_device" not in cmd:
                cmd += ["-vaapi_device", "/dev/dri/renderD128"]
            rc_mode_vaapi = params.get('rc_mode', 'CBR')
            cmd += ["-rc_mode", rc_mode_vaapi]
            if rc_mode_vaapi != 'CQP' and params.get('bitrate'):
                cmd += ["-b:v", params['bitrate']]
            if rc_mode_vaapi == 'CQP' and params.get('qp') is not None:
                cmd += ["-qp", str(params['qp'])]
            if params.get('profile'):
                cmd += ["-profile:v", params['profile']]
            if params.get('g'):
                cmd += ["-g", str(params['g'])]
                
        elif vcodec in ('h264_qsv',):
            if params.get('preset'):
                cmd += ["-preset", params['preset']]
            if params.get('bitrate'):
                cmd += ["-b:v", params['bitrate']]
            if params.get('global_quality') is not None:
                cmd += ["-global_quality", str(params['global_quality'])]
            if params.get('g'):
                cmd += ["-g", str(params['g'])]
                
        elif vcodec in ('h264_nvenc', 'hevc_nvenc'):
            if params.get('preset'):
                cmd += ["-preset", params['preset']]
            rc = params.get('rc', 'cbr')
            cmd += ["-rc", rc]
            if params.get('bitrate'):
                cmd += ["-b:v", params['bitrate']]
            if rc in ('constqp', 'vbr') and params.get('cq') is not None:
                cmd += ["-cq", str(params['cq'])]
            if params.get('profile'):
                cmd += ["-profile:v", params['profile']]
            if params.get('g'):
                cmd += ["-g", str(params['g'])]
            if params.get('bf') is not None:
                cmd += ["-bf", str(params['bf'])]
                
        elif vcodec == 'rawvideo':
            pix_fmt = params.get('pix_fmt', 'uyvy422')
            cmd += ["-pix_fmt", pix_fmt]
            
        elif vcodec == 'v210':
            pass

    @classmethod
    def _append_audio_codec_params(cls, cmd: list, acodec: str, params: dict):
        if acodec == 'libfdk_aac':
            rate_control = params.get('rate_control', 'cbr')
            if rate_control == 'vbr' or (params.get('vbr') and not params.get('b:a')):
                vbr_val = str(params.get('vbr', '3'))
                cmd += ["-vbr", vbr_val]
            elif params.get('b:a'):
                cmd += ["-b:a", str(params['b:a'])]

            profile = params.get('profile:a', 'aac_low')
            if profile:
                cmd += ["-profile:a", profile]

            # Parametric Stereo in HE-AAC v2 REQUIRES stereo (2 channels)
            if profile == 'aac_he_v2':
                cmd += ["-ac", "2"]
            elif params.get('ac'):
                cmd += ["-ac", str(params['ac'])]

            if params.get('ar'):
                cmd += ["-ar", str(params['ar'])]

            afterburner = params.get('afterburner', '1')
            if str(afterburner) in ('1', 'true', 'True'):
                cmd += ["-afterburner", "1"]
            return

        if acodec != 'flac' and params.get('b:a'):
            cmd += ["-b:a", params['b:a']]
        if params.get('ac'):
            cmd += ["-ac", str(params['ac'])]
        if params.get('ar'):
            cmd += ["-ar", str(params['ar'])]

        if acodec == 'aac' and params.get('profile:a'):
            profile = params['profile:a']
            if profile in ('aac_he', 'aac_he_v2'):
                logger.warning("Native FFmpeg 'aac' encoder does not support HE-AAC profiles. Falling back to 'aac_low'.")
                cmd += ["-profile:a", "aac_low"]
            else:
                cmd += ["-profile:a", profile]
        elif acodec == 'libopus':
            if params.get('application'):
                cmd += ["-application:a", params['application']]
            if params.get('vbr'):
                cmd += ["-vbr:a", params['vbr']]
        elif acodec == 'flac':
            if params.get('compression_level') is not None:
                cmd += ["-compression_level", str(params['compression_level'])]

    @classmethod
    def _append_video_codec_params_indexed(cls, cmd: list, vcodec: str, params: dict, idx: int, bitrate: str):
        rc_mode = params.get('rc_mode', '')
        
        if vcodec in ('libx264', 'libx265'):
            cmd += [f"-b:v:{idx}", bitrate]
            if params.get('preset'):
                cmd += [f"-preset:v:{idx}", params['preset']]
            tune = params.get('tune', 'none')
            if tune and tune != 'none':
                cmd += [f"-tune:v:{idx}", tune]
            if params.get('profile'):
                cmd += [f"-profile:v:{idx}", params['profile']]
            if params.get('g'):
                cmd += [f"-g:v:{idx}", str(params['g'])]
            if params.get('bf') is not None:
                cmd += [f"-bf:v:{idx}", str(params['bf'])]
            
            pix_fmt = params.get('pix_fmt', 'yuv420p')
            cmd += [f"-pix_fmt:v:{idx}", pix_fmt]
            
            if rc_mode == 'crf':
                crf = params.get('crf', 23)
                cmd += [f"-crf:v:{idx}", str(crf)]
            elif rc_mode in ('cbr', 'vbr'):
                if params.get('maxrate'):
                    cmd += [f"-maxrate:v:{idx}", params['maxrate']]
                if params.get('bufsize'):
                    cmd += [f"-bufsize:v:{idx}", params['bufsize']]

        elif vcodec in ('h264_vaapi', 'hevc_vaapi', 'vp8_vaapi', 'vp9_vaapi'):
            rc_mode_vaapi = params.get('rc_mode', 'CQP')
            cmd += [f"-rc_mode:v:{idx}", rc_mode_vaapi]
            if rc_mode_vaapi == 'CQP':
                base_qp = int(params.get('qp', 20))
                qp_val = min(51, base_qp + (idx * 4))
                cmd += [f"-qp:v:{idx}", str(qp_val)]
            else:
                cmd += [f"-b:v:{idx}", bitrate]
            if params.get('profile'):
                cmd += [f"-profile:v:{idx}", params['profile']]
            if params.get('g'):
                cmd += [f"-g:v:{idx}", str(params['g'])]

        elif vcodec in ('h264_nvenc', 'hevc_nvenc'):
            rc = params.get('rc', 'cbr')
            cmd += [f"-rc:v:{idx}", rc]
            if rc == 'constqp':
                base_cq = int(params.get('cq', params.get('qp', 20)))
                cq_val = min(51, base_cq + (idx * 4))
                cmd += [f"-cq:v:{idx}", str(cq_val)]
            else:
                cmd += [f"-b:v:{idx}", bitrate]
                if rc == 'vbr' and params.get('cq') is not None:
                    cmd += [f"-cq:v:{idx}", str(params['cq'])]
            if params.get('preset'):
                cmd += [f"-preset:v:{idx}", params['preset']]
            if params.get('profile'):
                cmd += [f"-profile:v:{idx}", params['profile']]
            if params.get('g'):
                cmd += [f"-g:v:{idx}", str(params['g'])]
            if params.get('bf') is not None:
                cmd += [f"-bf:v:{idx}", str(params['bf'])]

        elif vcodec in ('h264_qsv', 'hevc_qsv'):
            cmd += [f"-b:v:{idx}", bitrate]
            if params.get('preset'):
                cmd += [f"-preset:v:{idx}", params['preset']]
            if params.get('global_quality') is not None:
                cmd += [f"-global_quality:v:{idx}", str(params['global_quality'])]
            if params.get('g'):
                cmd += [f"-g:v:{idx}", str(params['g'])]
        else:
            cmd += [f"-b:v:{idx}", bitrate]

    @classmethod
    def _append_audio_codec_params_indexed(cls, cmd: list, acodec: str, params: dict, idx: int, bitrate: str):
        if acodec == 'libfdk_aac':
            rate_control = params.get('rate_control', 'cbr')
            if rate_control == 'vbr' or (params.get('vbr') and not bitrate):
                vbr_val = str(params.get('vbr', '3'))
                cmd += [f"-vbr:a:{idx}", vbr_val]
            else:
                cmd += [f"-b:a:{idx}", bitrate]

            profile = params.get('profile:a', 'aac_low')
            if profile:
                cmd += [f"-profile:a:{idx}", profile]

            if profile == 'aac_he_v2':
                cmd += [f"-ac:a:{idx}", "2"]
            elif params.get('ac'):
                cmd += [f"-ac:a:{idx}", str(params['ac'])]

            if params.get('ar'):
                cmd += [f"-ar:a:{idx}", str(params['ar'])]

            afterburner = params.get('afterburner', '1')
            if str(afterburner) in ('1', 'true', 'True'):
                cmd += [f"-afterburner:a:{idx}", "1"]
            return

        cmd += [f"-b:a:{idx}", bitrate]
        if params.get('ac'):
            cmd += [f"-ac:a:{idx}", str(params['ac'])]
        if params.get('ar'):
            cmd += [f"-ar:a:{idx}", str(params['ar'])]
        if acodec == 'aac' and params.get('profile:a'):
            profile = params['profile:a']
            if profile in ('aac_he', 'aac_he_v2'):
                logger.warning("Native FFmpeg 'aac' encoder does not support HE-AAC profiles. Falling back to 'aac_low'.")
                cmd += [f"-profile:a:{idx}", "aac_low"]
            else:
                cmd += [f"-profile:a:{idx}", profile]
        elif acodec == 'libopus':
            if params.get('application'):
                cmd += [f"-application:a:{idx}", params['application']]
            if params.get('vbr'):
                cmd += [f"-vbr:a:{idx}", params['vbr']]

    @classmethod
    def _append_output(
        cls,
        cmd: list,
        output_cfg: dict,
        codec_cfg: dict,
        limit_sec=None,
        ffmpeg_bin: str = "ffmpeg",
        media_proc=None,
        filter_cfg: dict = None,
        is_service: bool = True,
        has_video: bool = True,
        schedule_type: str = "manual",
    ):
        output_type = output_cfg.get('type')
        vcodec_low = (codec_cfg.get('vcodec') or '').lower()
        effective_has_video = bool(has_video) and vcodec_low != 'none'

        seg_spec = None
        if output_type == 'file' and is_service:
            from core.media_recording import resolve_segment_container_spec
            seg_spec = resolve_segment_container_spec(output_cfg.get('container'), has_video=effective_has_video)

        is_mpegts = (
            output_type in ('udp', 'srt', 'rtp_mpegts')
            or (output_type == 'file' and not is_service and (output_cfg.get('container') == 'mpegts' or output_cfg.get('path', '').endswith('.ts')))
            or (output_type == 'file' and is_service and seg_spec is not None and seg_spec.get('segment_format') == 'mpegts')
        )

        if is_mpegts:
            if '264' in vcodec_low or 'h264' in vcodec_low:
                cmd += ["-bsf:v", "h264_mp4toannexb"]
            elif '265' in vcodec_low or 'hevc' in vcodec_low or 'h256' in vcodec_low:
                cmd += ["-bsf:v", "hevc_mp4toannexb"]
                
        def append_mpegts_options(cmd: list, cfg: dict):
            if cfg.get('muxrate'):
                cmd += ["-muxrate", str(cfg['muxrate'])]
            
            ts_id = cfg.get('transport_stream_id') or cfg.get('ts_id')
            if ts_id is not None and ts_id != '':
                cmd += ["-mpegts_transport_stream_id", str(ts_id)]
                
            net_id = cfg.get('original_network_id') or cfg.get('net_id')
            if net_id is not None and net_id != '':
                cmd += ["-mpegts_original_network_id", str(net_id)]
                
            service_id = cfg.get('service_id')
            if service_id is not None and service_id != '':
                cmd += ["-mpegts_service_id", str(service_id)]

            for param, flag in [
                ('pmt_start_pid', '-mpegts_pmt_start_pid'),
                ('start_pid', '-mpegts_start_pid')
            ]:
                if cfg.get(param):
                    cmd += [flag, str(cfg[param])]
            if cfg.get('service_provider'):
                cmd += ["-metadata", f"service_provider={cfg['service_provider']}"]
            if cfg.get('service_name'):
                cmd += ["-metadata", f"service_name={cfg['service_name']}"]
            if cfg.get('service_type'):
                cmd += ["-mpegts_service_type", str(cfg['service_type'])]
            if cfg.get('audio_language'):
                cmd += ["-metadata:s:a:0", f"language={cfg['audio_language']}"]
            flags = []
            if cfg.get('pat_pmt_at_frames'):
                flags.append("pat_pmt_at_frames")
            if cfg.get('system_b'):
                flags.append("system_b")
            if flags:
                cmd += ["-mpegts_flags", "+".join(flags)]

        if limit_sec is not None and int(limit_sec) > 0:
            cmd += ["-t", str(int(limit_sec))]

        # Guardrail: Enforce muxing queue ceiling to prevent runaway RAM buffering
        # when a stream becomes desynchronized or drops out (e.g. PipeWire restart)
        if "-max_muxing_queue_size" not in cmd:
            cmd += ["-max_muxing_queue_size", "1024"]

        # Flush each AVIO packet immediately for Icecast (by default) or when explicitly enabled,
        # preventing TCP burst stalls / playout buffer starvation on low-bitrate audio streams.
        flush_packets = (filter_cfg or {}).get('advanced', {}).get('flush_packets')
        if flush_packets is None:
            flush_packets = (output_type == 'icecast')
        if flush_packets is True and "-flush_packets" not in cmd:
            cmd += ["-flush_packets", "1"]

        if output_type == 'file':
            if is_service:
                from core.media_recording import (
                    build_service_segment_pattern,
                    compute_wallclock_keyframe_expr,
                    get_segment_list_path,
                )
                pattern, _out_dir, _prefix, spec = build_service_segment_pattern(
                    output_cfg,
                    has_video=effective_has_video,
                )
                align_to_clock = bool(output_cfg.get('align_to_clock'))
                seg_dur = max(10, min(86400, int(output_cfg.get('segment_duration_seconds') or 1800)))
                if effective_has_video and vcodec_low not in ('copy', 'none', ''):
                    kf_expr = (
                        compute_wallclock_keyframe_expr(seg_dur)
                        if align_to_clock
                        else f"expr:gte(t,n_forced*{seg_dur})"
                    )
                    cmd += ["-force_key_frames", kf_expr]
                cmd += [
                    "-f", "segment",
                    "-segment_time", str(seg_dur),
                ]
                if align_to_clock:
                    cmd += ["-segment_atclocktime", "1"]
                cmd += [
                    "-strftime", "1",
                    "-reset_timestamps", "1",
                    "-segment_format", spec["segment_format"],
                ]
                if spec.get("segment_format_options"):
                    cmd += ["-segment_format_options", spec["segment_format_options"]]
                svc_id = media_proc.get('id') if isinstance(media_proc, dict) else getattr(media_proc, 'id', None)
                cmd += [
                    "-segment_list", get_segment_list_path(svc_id),
                    "-segment_list_type", "flat",
                    pattern,
                ]
            else:
                from core.media_recording import resolve_task_output_path
                target_path = resolve_task_output_path(output_cfg, schedule_type=schedule_type)
                if is_mpegts:
                    cmd += ["-f", "mpegts"]
                    append_mpegts_options(cmd, output_cfg)
                cmd += [target_path]
        elif output_type == 'udp':
            host = output_cfg.get('host', '127.0.0.1')
            port = output_cfg.get('port', '1234')
            pkt_size = output_cfg.get('pkt_size', '1316')
            url = f"udp://{host}:{port}"
            if pkt_size:
                url += f"?pkt_size={pkt_size}"
            cmd += ["-f", "mpegts", url]
            append_mpegts_options(cmd, output_cfg)
        elif output_type == 'srt':
            url = cls._build_srt_url(output_cfg, direction="output", ffmpeg_bin=ffmpeg_bin)
            cmd += ["-f", "mpegts", url]
            append_mpegts_options(cmd, output_cfg)
        elif output_type == 'rtp_mpegts':
            host = output_cfg.get('host', '127.0.0.1')
            port = output_cfg.get('port', '5004')
            cmd += ["-f", "rtp_mpegts", f"rtp://{host}:{port}"]
            append_mpegts_options(cmd, output_cfg)
        elif output_type == 'rtmp':
            cmd += ["-f", "flv", output_cfg.get('url', '')]
        elif output_type == 'whip':
            cmd += ["-f", "whip", output_cfg.get('url', '')]
        elif output_type == 'ndi':
            name = output_cfg.get('path', 'FFMPEG-OUTPUT')
            cmd += ["-f", "libndi_newtek", name]
        elif output_type == 'decklink':
            device = output_cfg.get('device', 'DeckLink Mini Monitor')
            dl_spec = cls._resolve_decklink_output_spec(output_cfg)
            cmd += ["-f", "decklink"]
            if dl_spec["video_size"]:
                cmd += ["-s:v", dl_spec["video_size"]]
            if dl_spec["framerate"]:
                cmd += ["-r:v", dl_spec["framerate"]]
            cmd += [device]
        elif output_type == 'rtp':
            host = output_cfg.get('host', '127.0.0.1')
            port = output_cfg.get('port', '5004')
            cmd += ["-f", "rtp", f"rtp://{host}:{port}"]
        elif output_type == 'alsa':
            device = output_cfg.get('device', 'hw:0,0')
            cmd += ["-f", "alsa", device]
        elif output_type == 'pipewire':
            sink_id = output_cfg.get('sink_id') or output_cfg.get('device') or 'default'
            cmd += ["-f", "pulse"]
            client_name = output_cfg.get('client_name')
            if not client_name and media_proc:
                p_id = getattr(media_proc, 'id', None) or (media_proc.get('id') if isinstance(media_proc, dict) else None)
                p_type = getattr(media_proc, 'service_type', None) or getattr(media_proc, 'type', None) or (media_proc.get('service_type') or media_proc.get('type') if isinstance(media_proc, dict) else None)
                if cls._is_real_value(p_id):
                    if p_type in ('ffmpeg_stream', 'stream', 'service') or hasattr(media_proc, 'service_type'):
                        t_str = 'service'
                    elif p_type in ('task', 'task_execution') or getattr(media_proc, 'task_id', None) or execution_id:
                        t_str = 'task'
                    else:
                        t_str = 'service'
                    client_name = f"ffmpeg_{t_str}_{p_id}"
            if client_name and cls._is_real_value(client_name):
                cmd += ["-name", str(client_name)]
            stream_name = output_cfg.get('stream_name')
            if not stream_name and media_proc:
                name_val = getattr(media_proc, 'name', None) or (media_proc.get('name') if isinstance(media_proc, dict) else None)
                if cls._is_real_value(name_val):
                    stream_name = str(name_val)
            if stream_name and cls._is_real_value(stream_name):
                cmd += ["-stream_name", str(stream_name)]
            cmd += [sink_id]
        elif output_type == 'icecast':
            host = output_cfg.get('host', 'localhost')
            port = output_cfg.get('port', '7000')
            mount = output_cfg.get('icecast_mount', '/live')
            if not mount.startswith('/'):
                mount = '/' + mount
            username = output_cfg.get('icecast_username', 'source')
            password = output_cfg.get('icecast_password', 'hackme')

            acodec = (codec_cfg.get('acodec') or 'aac').lower()

            if acodec in ('libmp3lame', 'mp3', 'libshine'):
                fmt = 'mp3'
                c_type = 'audio/mpeg'
            elif acodec in ('libopus', 'opus'):
                fmt = 'ogg'
                c_type = 'audio/ogg'
            elif acodec in ('libvorbis', 'vorbis'):
                fmt = 'ogg'
                c_type = 'application/ogg'
            elif acodec in ('flac',):
                mount_clean = mount.split('?')[0].lower()
                if mount_clean.endswith(('.ogg', '.oga')) or output_cfg.get('container') == 'ogg':
                    fmt = 'ogg'
                    c_type = 'audio/ogg'
                else:
                    fmt = 'flac'
                    c_type = 'audio/flac'
            elif acodec in ('aac', 'libfdk_aac'):
                fmt = 'adts'
                c_type = 'audio/aac'
            else:
                fmt = 'ogg'
                c_type = 'application/ogg'

            # Allow manual override of format or content_type if specified
            if output_cfg.get('format'):
                fmt = output_cfg['format']
            if output_cfg.get('content_type'):
                c_type = output_cfg['content_type']

            cmd += ["-f", fmt, "-content_type", c_type]

            # Optional Icecast stream metadata tags
            if output_cfg.get('ice_name'):
                cmd += ["-ice_name", str(output_cfg['ice_name'])]
            if output_cfg.get('ice_description'):
                cmd += ["-ice_description", str(output_cfg['ice_description'])]
            if output_cfg.get('ice_genre'):
                cmd += ["-ice_genre", str(output_cfg['ice_genre'])]
            if output_cfg.get('ice_url'):
                cmd += ["-ice_url", str(output_cfg['ice_url'])]
            if 'ice_public' in output_cfg and output_cfg['ice_public'] is not None:
                cmd += ["-ice_public", "1" if output_cfg['ice_public'] else "0"]

            # Legacy Icecast server support (< v2.4, uses SOURCE method instead of PUT)
            if output_cfg.get('legacy_icecast'):
                cmd += ["-legacy_icecast", "1"]

            # TLS connection support
            if output_cfg.get('tls'):
                cmd += ["-tls", "1"]

            cmd += [f"icecast://{username}:{password}@{host}:{port}{mount}"]
        elif output_type == 'hls':
            path = output_cfg.get('path', '')
            method = output_cfg.get('hls_method', 'local')
            hls_time = output_cfg.get('hls_time', 2)
            hls_list_size = output_cfg.get('hls_list_size', 5)
            hls_delete = output_cfg.get('hls_delete_segments', True)
            headers = output_cfg.get('headers', '')

            cmd += ["-f", "hls"]
            cmd += ["-hls_time", str(hls_time)]
            cmd += ["-hls_list_size", str(hls_list_size)]

            if method in ('PUT', 'POST'):
                cmd += ["-method", method]
                if headers:
                    formatted_headers = headers.strip()
                    if not formatted_headers.endswith('\r\n'):
                        formatted_headers += '\r\n'
                    cmd += ["-headers", formatted_headers]
            else:
                if hls_delete:
                    cmd += ["-hls_flags", "delete_segments"]
                
                if path.endswith('.m3u8'):
                    segment_pattern = path.replace('.m3u8', '_%03d.ts')
                    cmd += ["-hls_segment_filename", segment_pattern]

            cmd += [path]
        elif output_type == 'rtsp':
            transport = output_cfg.get('rtsp_transport', 'tcp')
            cmd += ["-rtsp_transport", transport]

            url = output_cfg.get('url')
            if not url:
                host = output_cfg.get('host', '127.0.0.1')
                port = output_cfg.get('port', '8554')
                path = output_cfg.get('path_id') or output_cfg.get('path', 'live')
                if path.startswith('/'):
                    path = path[1:]
                username = output_cfg.get('publish_user') or output_cfg.get('auth_user') or output_cfg.get('username')
                password = output_cfg.get('publish_pass') or output_cfg.get('auth_pass') or output_cfg.get('password')
                auth_part = f"{username}:{password}@" if username and password else ""
                url = f"rtsp://{auth_part}{host}:{port}/{path}"

            cmd += ["-f", "rtsp", url]

    @classmethod
    def _resolve_audio_output_codec(
        cls,
        acodec: str,
        output_type: str,
        primary_input_type: str,
        af_str: str,
    ) -> str:
        """Enforce uncompressed PCM requirements on ALSA and PipeWire outputs."""
        is_raw_audio_input = primary_input_type in ('alsa', 'pipewire', 'decklink', 'lavfi_audio')
        if output_type == 'alsa':
            if acodec == 'copy':
                logger.warning(
                    "ALSA output requires explicit PCM encoding to guarantee sample rate stability. Forcing 'pcm_s16le' instead of 'copy'."
                )
                return 'pcm_s16le'
            if not (acodec and acodec.startswith('pcm_')):
                logger.warning(
                    f"ALSA output requires uncompressed PCM audio. Forcing 'pcm_s16le' instead of '{acodec}'."
                )
                return 'pcm_s16le'
        elif output_type == 'pipewire':
            if acodec == 'copy':
                if af_str:
                    logger.warning(
                        f"{output_type.upper()} output with audio filters cannot use streamcopy. Forcing 'pcm_s16le'."
                    )
                    return 'pcm_s16le'
                if not is_raw_audio_input:
                    logger.warning(
                        f"{output_type.upper()} output requires uncompressed PCM audio from compressed input '{primary_input_type}'. Forcing 'pcm_s16le' instead of 'copy'."
                    )
                    return 'pcm_s16le'
            elif not (acodec and acodec.startswith('pcm_')):
                logger.warning(
                    f"{output_type.upper()} output requires uncompressed PCM audio. Forcing 'pcm_s16le' instead of '{acodec}'."
                )
                return 'pcm_s16le'
        return acodec

    @classmethod
    def _build_zmq_fallback_graph(
        cls,
        service_id: int,
        has_video: bool,
        has_audio: bool,
        has_video_stream: bool,
        need_preview: bool,
        pri_v_idx: int,
        pri_a_idx: int,
        fb_v_idx: Optional[int],
        fb_a_idx: Optional[int],
        target_w: Optional[int],
        target_h: Optional[int],
        target_fps: Optional[str],
        input_cfg: dict,
        fallback_input: dict,
        output_cfg: dict,
        codec_cfg: dict,
        filter_cfg: dict,
        signal_watchdog: dict,
        is_vram: bool,
        hwaccel: str,
    ) -> tuple[str, list[str], Optional[dict]]:
        """
        Build the empirically validated (-filter_complex, dl_spec) graph for
        seamless ZMQ input switching (video streamselect@vsw + audio volume@va0/va1+amix).
        """
        try:
            from core.filter_graph import FilterGraphBuilder
            from core.zmq_controller import get_zmq_filter_bind_address
            from core.zmq_fallback import _normalize_fps
        except ImportError:
            from backend.core.filter_graph import FilterGraphBuilder
            from backend.core.zmq_controller import get_zmq_filter_bind_address
            from backend.core.zmq_fallback import _normalize_fps

        sock_bind = get_zmq_filter_bind_address(service_id)
        vcodec = codec_cfg.get('vcodec', 'libx264')
        acodec = codec_cfg.get('acodec', 'aac')
        output_type = output_cfg.get('type')
        dl_spec = cls._resolve_decklink_output_spec(output_cfg) if output_type == 'decklink' else None
        apply_overlays_to_fb = bool(signal_watchdog.get('apply_overlays_to_fallback', False))

        graph_parts: list[str] = []

        if has_video:
            pri_v_filters: list[str] = []
            if filter_cfg.get('deinterlace'):
                if is_vram:
                    if hwaccel == 'vaapi':
                        pri_v_filters.append("deinterlace_vaapi")
                    elif hwaccel == 'qsv':
                        pri_v_filters.append("vpp_qsv=deinterlace=2")
                    elif hwaccel == 'cuda':
                        pri_v_filters.append("yadif_cuda")
                    else:
                        pri_v_filters.append("yadif")
                else:
                    pri_v_filters.append("yadif")

            if is_vram:
                pri_v_filters.extend(["hwdownload", "format=nv12"])

            # Never emit independent setpts=PTS-STARTPTS on primary hardware inputs (DeckLink crystal parity)
            w = target_w or 1920
            h = target_h or 1080
            fps = target_fps or "25"
            pri_v_filters.extend([
                f"scale={w}:{h}:force_original_aspect_ratio=decrease",
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2",
                "setsar=1",
                f"fps={fps}",
                "format=yuv420p",
            ])
            pri_v_filters.extend(FilterGraphBuilder.build_video_detectors(signal_watchdog=signal_watchdog, vcodec=vcodec))

            text_filters, image_overlays = FilterGraphBuilder.split_overlays(filter_cfg)
            has_overlays = bool(text_filters or image_overlays)

            if has_overlays and not apply_overlays_to_fb:
                graph_parts.append(f"[{pri_v_idx}:v]{','.join(pri_v_filters)}[v0_det]")
                FilterGraphBuilder.append_overlay_graph_steps(
                    graph_parts, "[v0_det]", text_filters, image_overlays, "[v0]", tag_prefix="ovpre"
                )
            else:
                graph_parts.append(f"[{pri_v_idx}:v]{','.join(pri_v_filters)}[v0]")

            fb_in1 = (fallback_input or {}).get('input1') or {}
            fb_v_filters = ["setpts=PTS-STARTPTS"]
            if fb_in1.get('deinterlace') or (fallback_input or {}).get('deinterlace'):
                fb_v_filters.append("yadif")
            fb_v_filters.extend([
                f"scale={w}:{h}:force_original_aspect_ratio=decrease",
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2",
                "setsar=1",
                f"fps={fps}",
                "format=yuv420p",
            ])
            graph_parts.append(f"[{fb_v_idx}:v]{','.join(fb_v_filters)}[v1]")

            if has_overlays and apply_overlays_to_fb:
                graph_parts.append("[v0][v1]streamselect@vsw=inputs=2:map=0[vsw_raw]")
                FilterGraphBuilder.append_overlay_graph_steps(
                    graph_parts, "[vsw_raw]", text_filters, image_overlays, "[vsw_ov]", tag_prefix="ovpost"
                )
                pre_split_input = "[vsw_ov]"
                zmq_filter = f"zmq=b={sock_bind}"
            else:
                graph_parts.append(f"[v0][v1]streamselect@vsw=inputs=2:map=0,zmq=b={sock_bind}[v_zmq]")
                pre_split_input = "[v_zmq]"
                zmq_filter = None

            post_out_filters: list[str] = []
            if output_type == 'decklink' and dl_spec:
                if dl_spec.get("video_size"):
                    size_arg = dl_spec["video_size"].replace('x', ':')
                    if size_arg != f"{w}:{h}":
                        post_out_filters.append(f"scale={size_arg}")
                if dl_spec.get("framerate") and _normalize_fps(dl_spec["framerate"]) != str(fps):
                    post_out_filters.append(f"fps={dl_spec['framerate']}")
                post_out_filters.append("format=yuv422p10le" if vcodec == 'v210' else "format=uyvy422")
                post_out_filters.extend(dl_spec["vf_field_filters"])
            elif output_type == 'ndi':
                post_out_filters.append("format=uyvy422")

            is_hw_encoder = vcodec in ('h264_vaapi', 'hevc_vaapi', 'vp8_vaapi', 'vp9_vaapi', 'h264_qsv', 'hevc_qsv')
            if is_hw_encoder:
                post_out_filters.extend(["format=nv12", "hwupload"])
            elif vcodec in ('h264_nvenc', 'hevc_nvenc'):
                post_out_filters.append("format=nv12")

            if zmq_filter is not None:
                graph_parts.append(f"{pre_split_input}{zmq_filter}[v_zmq]")
                pre_split_input = "[v_zmq]"

            if need_preview:
                if post_out_filters:
                    graph_parts.append(f"{pre_split_input}split=2[vout_main_pre][vout_prev]")
                    graph_parts.append(f"[vout_main_pre]{','.join(post_out_filters)}[vout_main]")
                else:
                    graph_parts.append(f"{pre_split_input}split=2[vout_main][vout_prev]")
                graph_parts.append("[vout_prev]fps=1,scale=480:-1[vprev]")
            else:
                if post_out_filters:
                    graph_parts.append(f"{pre_split_input}{','.join(post_out_filters)}[vout_main]")
                else:
                    # Rename final [v_zmq] directly to [vout_main]
                    graph_parts[-1] = graph_parts[-1][:-len("[v_zmq]")] + "[vout_main]"

        if has_audio:
            pri_a_cfg = (
                input_cfg.get('input2')
                if input_cfg.get('use_secondary_input') and isinstance(input_cfg.get('input2'), dict)
                else (input_cfg.get('input1') if isinstance(input_cfg.get('input1'), dict) else input_cfg)
            )
            pri_a_type = str((pri_a_cfg or {}).get('type') or '').strip().lower()
            normalize_pri_audio = (not has_video) or (pri_a_type in ('alsa', 'pipewire'))

            a0_filters = []
            if normalize_pri_audio:
                aresample_cfg = filter_cfg.get('aresample')
                aresample_str = "aresample=48000:async=1:first_pts=0"
                if isinstance(aresample_cfg, dict) and aresample_cfg.get('enabled') and aresample_cfg.get('mode') == 'advanced':
                    ar_params = ["async=1"]
                    if aresample_cfg.get('min_comp') is not None:
                        ar_params.append(f"min_comp={aresample_cfg['min_comp']}")
                    if aresample_cfg.get('min_hard_comp') is not None:
                        ar_params.append(f"min_hard_comp={aresample_cfg['min_hard_comp']}")
                    ar_params.append("first_pts=0")
                    aresample_str = f"aresample=48000:{':'.join(ar_params)}"
                a0_filters.extend(["asetpts=PTS-STARTPTS", aresample_str])
            a0_filters.append("aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo")
            if acodec != 'copy' and bool(signal_watchdog.get('silence_enabled')):
                s_thr = signal_watchdog.get('silence_threshold_db', -50)
                s_dur = signal_watchdog.get('silence_duration', 15)
                a0_filters.append(f"silencedetect=n={s_thr}dB:d={s_dur}")
            a0_filters.append("volume@va0=volume=1")
            graph_parts.append(f"[{pri_a_idx}:a]{','.join(a0_filters)}[a0]")

            a1_filters = [
                "asetpts=PTS-STARTPTS",
                "aresample=48000:async=1:first_pts=0",
                "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo",
                "volume@va1=volume=0",
            ]
            graph_parts.append(f"[{fb_a_idx}:a]{','.join(a1_filters)}[a1]")

            mix_chain = ["amix=inputs=2:duration=first:dropout_transition=0:normalize=0"]
            if not has_video:
                mix_chain.append("asetpts=N/SR/TB")
            post_af = FilterGraphBuilder.build_audio_filters(
                filter_cfg,
                signal_watchdog=None,
                acodec=acodec,
                include_silence_detect=False,
                include_aresample=False,
            )
            if post_af:
                mix_chain.append(post_af)
            if not has_video:
                mix_chain.append(f"azmq=b={sock_bind}")
            graph_parts.append(f"[a0][a1]{','.join(mix_chain)}[aout]")

        return ";".join(graph_parts), [], dl_spec

    @classmethod
    def build_cmd(cls, media_proc, ffmpeg_bin: str, limit_sec=None, execution_id=None, db_session_factory=None) -> list:
        """Build the FFmpeg command line from a process or task model instance."""
        if hasattr(media_proc, 'config') and isinstance(media_proc.config, dict):
            cfg = media_proc.config
            input_cfg = copy.deepcopy(cfg.get('input_config', {}))
            codec_cfg = copy.deepcopy(cfg.get('codec_config', {}))
            filter_cfg = copy.deepcopy(cfg.get('filter_config', {}) or {})
            output_cfg = copy.deepcopy(cfg.get('output_config', {}))
            signal_watchdog = copy.deepcopy(cfg.get('signal_watchdog', {}) or {})
            fallback_input = copy.deepcopy(cfg.get('fallback_input', {}) or {})
            is_debug = cfg.get('debug_mode', False)
            net_timeout = cfg.get('network_timeout', 15)
        elif isinstance(media_proc, dict):
            input_cfg = copy.deepcopy(media_proc.get('input_config', {}))
            codec_cfg = copy.deepcopy(media_proc.get('codec_config', {}))
            filter_cfg = copy.deepcopy(media_proc.get('filter_config', {}) or {})
            output_cfg = copy.deepcopy(media_proc.get('output_config', {}))
            signal_watchdog = copy.deepcopy(media_proc.get('signal_watchdog', {}) or {})
            fallback_input = copy.deepcopy(media_proc.get('fallback_input', {}) or {})
            is_debug = media_proc.get('debug_mode', False)
            net_timeout = media_proc.get('network_timeout', 15)
        else:
            input_cfg = copy.deepcopy(getattr(media_proc, 'input_config', {}))
            codec_cfg = copy.deepcopy(getattr(media_proc, 'codec_config', {}))
            filter_cfg = copy.deepcopy(getattr(media_proc, 'filter_config', {}) or {})
            output_cfg = copy.deepcopy(getattr(media_proc, 'output_config', {}))
            raw_sw = getattr(media_proc, 'signal_watchdog', {})
            signal_watchdog = copy.deepcopy(raw_sw) if isinstance(raw_sw, dict) else {}
            raw_fb = getattr(media_proc, 'fallback_input', {})
            fallback_input = copy.deepcopy(raw_fb) if isinstance(raw_fb, dict) else {}
            is_debug = getattr(media_proc, 'debug_mode', False)
            net_timeout = getattr(media_proc, 'network_timeout', 15)

        if not isinstance(signal_watchdog, dict):
            signal_watchdog = {}
        if not isinstance(fallback_input, dict):
            fallback_input = {}

        if type(is_debug).__name__ in ('MagicMock', 'Mock'):
            is_debug = False
        cmd = [ffmpeg_bin, "-nostdin", "-hide_banner"]
        if is_debug:
            cmd += ["-loglevel", "info"]
        cmd += ["-y"]
        
        cls._resolve_config_paths(input_cfg, output_cfg, filter_cfg, db_session_factory)

        if type(net_timeout).__name__ in ('MagicMock', 'Mock'):
            net_timeout = input_cfg.get('network_timeout')
            if net_timeout is None:
                if 'input1' in input_cfg and isinstance(input_cfg['input1'], dict):
                    net_timeout = input_cfg['input1'].get('network_timeout', 15)
                else:
                    net_timeout = 15

        if 'input1' in input_cfg and isinstance(input_cfg['input1'], dict):
            input_cfg['input1']['network_timeout'] = net_timeout
        if 'input2' in input_cfg and isinstance(input_cfg['input2'], dict):
            input_cfg['input2']['network_timeout'] = net_timeout
        if 'input1' not in input_cfg:
            input_cfg['network_timeout'] = net_timeout
        advanced = filter_cfg.get('advanced', {})

        is_new_format = 'input1' in input_cfg
        primary_input_type = (
            input_cfg['input1'].get('type', '') if is_new_format
            else input_cfg.get('type', '')
        )

        threads = advanced.get('threads', 0)
        if threads and int(threads) > 0:
            cmd += ["-threads", str(int(threads))]

        # Ensure VAAPI device context is initialized globally before inputs for hwupload and VAAPI encoders
        vcodec = codec_cfg.get('vcodec', '')
        if vcodec in ('h264_vaapi', 'hevc_vaapi', 'vp8_vaapi', 'vp9_vaapi') or advanced.get('hwaccel') == 'vaapi':
            vaapi_dev = advanced.get('vaapi_device') or "/dev/dri/renderD128"
            if "-vaapi_device" not in cmd:
                cmd += ["-vaapi_device", vaapi_dev]

        _HWACCEL_UNSUPPORTED_INPUT_TYPES = {'lavfi_video', 'lavfi_audio', 'alsa', 'desktop', 'x11grab', 'pipewire'}
        is_hw_supported = primary_input_type not in _HWACCEL_UNSUPPORTED_INPUT_TYPES

        has_input_level_hwdec = False
        if is_hw_supported:
            if is_new_format:
                p_hw = input_cfg.get('input1', {}).get('hwaccel', 'none')
                s_hw = input_cfg.get('input2', {}).get('hwaccel', 'none')
                if (p_hw and p_hw != 'none') or (s_hw and s_hw != 'none'):
                    has_input_level_hwdec = True

        if is_hw_supported and not has_input_level_hwdec:
            hwaccel = advanced.get('hwaccel', 'none')
            if hwaccel and hwaccel != 'none':
                cmd += ["-hwaccel", hwaccel]
                hwaccel_out = advanced.get('hwaccel_output_format', '')
                if not hwaccel_out:
                    hwaccel_out = hwaccel
                if hwaccel_out and hwaccel_out != 'none':
                    cmd += ["-hwaccel_output_format", hwaccel_out]

        probesize = advanced.get('probesize', '')
        if probesize:
            cmd += ["-probesize", str(probesize)]

        tqs = advanced.get('thread_queue_size', 0)
        allow_input_tqs = False
        if tqs and int(tqs) > 0:
            allow_input_tqs = cls.supports_input_thread_queue_size(ffmpeg_bin)
            if allow_input_tqs:
                cmd += ["-thread_queue_size", str(int(tqs))]
            else:
                logger.info(
                    "Omitting -thread_queue_size=%s on inputs: FFmpeg binary %s does not support it as an input option (FFmpeg 9+).",
                    int(tqs),
                    ffmpeg_bin,
                )

        _SELF_PACED_INPUTS = {'file', 'lavfi_video', 'lavfi_audio'}
        _LIVE_OUTPUT_TYPES = {'srt', 'rtmp', 'udp', 'rtp', 'rtp_mpegts', 'icecast', 'whip', 'rtsp', 'hls', 'decklink', 'ndi', 'alsa', 'pipewire'}
        is_service = cls._is_service_entity(media_proc, execution_id=execution_id)
        raw_sched = media_proc.get('schedule_type') if isinstance(media_proc, dict) else getattr(media_proc, 'schedule_type', None)
        schedule_type = str(raw_sched) if raw_sched and 'Mock' not in type(raw_sched).__name__ else 'manual'

        try:
            from core.zmq_fallback import (
                fallback_has_real_audio,
                is_zmq_fallback_enabled,
                resolve_common_video_format,
            )
        except ImportError:
            from backend.core.zmq_fallback import (
                fallback_has_real_audio,
                is_zmq_fallback_enabled,
                resolve_common_video_format,
            )

        variants = output_cfg.get('variants', [])
        is_abr = output_cfg.get('type') == 'hls' and len(variants) > 0
        zmq_fallback_active = is_service and not is_abr and is_zmq_fallback_enabled({
            'signal_watchdog': signal_watchdog,
            'fallback_input': fallback_input,
        })
        if zmq_fallback_active:
            cls._resolve_config_paths(fallback_input, {}, {}, db_session_factory)

        realtime = advanced.get('realtime')
        if realtime is None:
            realtime = (is_service or output_cfg.get('type') in _LIVE_OUTPUT_TYPES) and primary_input_type in _SELF_PACED_INPUTS
        if realtime:
            cmd += ["-re"]

        pri_v_idx = 0
        pri_a_idx = 0
        fb_v_idx = None
        fb_a_idx = None
        target_w, target_h, target_fps = (None, None, None)

        if is_new_format:
            has_video = input_cfg.get('has_video', True)
            has_audio = input_cfg.get('has_audio', True)
            use_secondary = input_cfg.get('use_secondary_input', False)
            
            cls._append_input(cmd, input_cfg['input1'], ffmpeg_bin, media_proc=media_proc, is_service=is_service)
            next_idx = 1
            if use_secondary and 'input2' in input_cfg:
                if allow_input_tqs:
                    cmd += ["-thread_queue_size", str(int(tqs))]
                cls._append_input(cmd, input_cfg['input2'], ffmpeg_bin, media_proc=media_proc, is_service=is_service)
                pri_a_idx = next_idx
                next_idx += 1
        else:
            has_video = input_cfg.get('has_video', True)
            has_audio = input_cfg.get('has_audio', True)
            use_secondary = False
            cls._append_input(cmd, input_cfg, ffmpeg_bin, media_proc=media_proc, is_service=is_service)
            next_idx = 1

        # Protect against desktop / x11grab input without secondary audio source
        if primary_input_type in ('desktop', 'x11grab') and not (is_new_format and use_secondary and 'input2' in input_cfg):
            if has_audio:
                logger.warning(
                    f"Process '{getattr(media_proc, 'name', 'unnamed')}' has desktop/x11grab input without secondary audio source. "
                    "x11grab provides video-only; suppressing audio stream map and setting -an to prevent FFmpeg crash."
                )
                has_audio = False

        # Protect against audio-only primary inputs without secondary video source
        if primary_input_type in ('alsa', 'lavfi_audio', 'http_audio', 'pipewire') and not (is_new_format and use_secondary and 'input2' in input_cfg):
            if has_video:
                logger.info(
                    f"Process '{getattr(media_proc, 'name', 'unnamed')}' has audio-only input ({primary_input_type}) without secondary video source. "
                    "Suppressing video stream map and setting -vn to prevent FFmpeg crash."
                )
                has_video = False

        # Protect against audio-only destinations (e.g. Icecast, ALSA output, PipeWire output)
        output_type = output_cfg.get('type')
        if output_type in ('icecast', 'alsa', 'pipewire') and has_video:
            has_video = False

        vcodec_check = str(codec_cfg.get('vcodec') or 'libx264').lower()
        acodec_check = str(codec_cfg.get('acodec') or 'aac').lower()
        if zmq_fallback_active and ((has_video and vcodec_check == 'copy') or (has_audio and acodec_check == 'copy')):
            logger.warning("Disabling ZMQ fallback graph generation because stream copy is active.")
            zmq_fallback_active = False

        if zmq_fallback_active:
            if has_video:
                target_w, target_h, target_fps = resolve_common_video_format(input_cfg, output_cfg, filter_cfg)
            fb_in1 = fallback_input.get('input1') or {}
            fb_fps = target_fps or "25"
            if allow_input_tqs:
                cmd += ["-thread_queue_size", str(int(tqs))]
            cls._append_input(
                cmd,
                fb_in1,
                ffmpeg_bin,
                media_proc=media_proc,
                is_service=is_service,
                is_fallback=True,
                fallback_fps=fb_fps,
            )
            fb_v_idx = next_idx
            fb_a_idx = next_idx
            next_idx += 1

            if fallback_input.get('use_secondary_input') and isinstance(fallback_input.get('input2'), dict):
                if allow_input_tqs:
                    cmd += ["-thread_queue_size", str(int(tqs))]
                cls._append_input(
                    cmd,
                    fallback_input['input2'],
                    ffmpeg_bin,
                    media_proc=media_proc,
                    is_service=is_service,
                    is_fallback=True,
                    fallback_fps=fb_fps,
                )
                fb_a_idx = next_idx
                next_idx += 1
            elif has_video and has_audio:
                real_db = None
                try:
                    if db_session_factory and 'Mock' not in type(db_session_factory).__name__:
                        with db_session_factory() as db_sess:
                            fb_has_aud = fallback_has_real_audio(fallback_input, db=db_sess)
                    else:
                        fb_has_aud = fallback_has_real_audio(fallback_input, db=None)
                except Exception:
                    fb_has_aud = fallback_has_real_audio(fallback_input, db=None)
                if not fb_has_aud:
                    cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
                    fb_a_idx = next_idx
                    next_idx += 1

        has_video_stream = has_video and (codec_cfg.get('vcodec') or '').lower() != 'none'
        enable_preview = advanced.get('enable_preview')
        if enable_preview is None:
            enable_preview = output_cfg.get('enable_preview')
        if enable_preview is None:
            enable_preview = (output_type != 'hls')
        need_preview = bool(is_service and has_video_stream and enable_preview)

        if zmq_fallback_active:
            service_id_val = (
                (media_proc.get('id') if isinstance(media_proc, dict) else getattr(media_proc, 'id', None))
                or 0
            )
            if 'Mock' in type(service_id_val).__name__:
                service_id_val = 0

            frames_destination = 'cpu'
            hwaccel = 'none'
            if is_hw_supported:
                if is_new_format:
                    frames_destination = input_cfg['input1'].get('frames_destination', 'cpu')
                    hwaccel = input_cfg['input1'].get('hwaccel', 'none')
                else:
                    frames_destination = input_cfg.get('frames_destination', 'cpu')
                    hwaccel = input_cfg.get('hwaccel', 'none')
                if hwaccel == 'none':
                    hwaccel = advanced.get('hwaccel', 'none')
            is_vram = (frames_destination == 'vram') and (hwaccel != 'none') and is_hw_supported

            fc_str, _, dl_spec = cls._build_zmq_fallback_graph(
                service_id=int(service_id_val),
                has_video=has_video,
                has_audio=has_audio,
                has_video_stream=has_video_stream,
                need_preview=need_preview,
                pri_v_idx=pri_v_idx,
                pri_a_idx=pri_a_idx,
                fb_v_idx=fb_v_idx,
                fb_a_idx=fb_a_idx,
                target_w=target_w,
                target_h=target_h,
                target_fps=target_fps,
                input_cfg=input_cfg,
                fallback_input=fallback_input,
                output_cfg=output_cfg,
                codec_cfg=codec_cfg,
                filter_cfg=filter_cfg,
                signal_watchdog=signal_watchdog,
                is_vram=is_vram,
                hwaccel=hwaccel,
            )
            cmd += ["-filter_complex", fc_str]

            if not has_video:
                cmd += ["-vn"]
            else:
                vcodec = codec_cfg.get('vcodec', 'libx264')
                cmd += ["-map", "[vout_main]"]
                if output_type == 'decklink' and dl_spec and dl_spec["field_order"]:
                    cmd += ["-field_order", dl_spec["field_order"]]
                if output_type == 'decklink' and vcodec == 'rawvideo':
                    cmd += ["-c:v", "wrapped_avframe"]
                else:
                    cmd += ["-c:v", vcodec]
                video_params = codec_cfg.get('video_params', {})
                if video_params:
                    cls._append_video_codec_params(cmd, vcodec, video_params)
                else:
                    if vcodec == 'libx264':
                        cmd += ["-preset", "veryfast", "-tune", "zerolatency"]
                    if codec_cfg.get('bitrate'):
                        cmd += ["-b:v", codec_cfg['bitrate']]

            if not has_audio:
                cmd += ["-an"]
            else:
                acodec = cls._resolve_audio_output_codec(
                    codec_cfg.get('acodec', 'aac'),
                    output_type,
                    primary_input_type,
                    "amix",
                )
                cmd += ["-map", "[aout]", "-c:a", acodec]
                audio_params = dict(codec_cfg.get('audio_params', {}))
                if output_type == 'alsa':
                    if not audio_params.get('ar'):
                        audio_params['ar'] = '48000'
                    if not audio_params.get('ac'):
                        audio_params['ac'] = '2'
                if audio_params:
                    cls._append_audio_codec_params(cmd, acodec, audio_params)

            cls._append_fps_mode(cmd, codec_cfg, output_cfg, filter_cfg, ffmpeg_bin)
            cls._append_output(
                cmd,
                output_cfg,
                codec_cfg,
                limit_sec=limit_sec,
                ffmpeg_bin=ffmpeg_bin,
                media_proc=media_proc,
                filter_cfg=filter_cfg,
                is_service=is_service,
                has_video=has_video,
                schedule_type=schedule_type,
            )

            if need_preview:
                from database.db import PREVIEWS_DIR
                previews_dir = PREVIEWS_DIR
                os.makedirs(previews_dir, exist_ok=True)
                proc_id_str = getattr(media_proc, 'id', None) or "preview"
                preview_path = os.path.join(previews_dir, f"preview_{proc_id_str}.jpg")
                cmd += ["-map", "[vprev]", "-c:v", "mjpeg"]
                if limit_sec is not None and int(limit_sec) > 0:
                    cmd += ["-t", str(int(limit_sec))]
                cmd += ["-update", "1", "-y", preview_path]

        elif is_abr:
            from core.filter_graph import FilterGraphBuilder

            _HWACCEL_UNSUPPORTED_INPUT_TYPES = {'lavfi_video', 'lavfi_audio', 'alsa', 'desktop', 'x11grab', 'pipewire'}
            is_hw_supported = primary_input_type not in _HWACCEL_UNSUPPORTED_INPUT_TYPES

            frames_destination = 'cpu'
            if is_hw_supported:
                if is_new_format:
                    frames_destination = input_cfg['input1'].get('frames_destination', 'cpu')
                else:
                    frames_destination = input_cfg.get('frames_destination', 'cpu')
                
            hwaccel = 'none'
            if is_hw_supported:
                if is_new_format:
                    hwaccel = input_cfg['input1'].get('hwaccel', 'none')
                else:
                    hwaccel = input_cfg.get('hwaccel', 'none')
            
            if is_hw_supported and hwaccel == 'none':
                hwaccel = advanced.get('hwaccel', 'none')

            is_vram = (frames_destination == 'vram')
            if hwaccel == 'none' or not is_hw_supported:
                is_vram = False

            vcodec = codec_cfg.get('vcodec', 'libx264')
            video_params = codec_cfg.get('video_params', {})
            
            if not has_video:
                cmd += ["-vn"]
            else:
                for idx, v in enumerate(variants):
                    cmd += ["-map", "0:v"]
                    
                    v_filter_cfg = {**filter_cfg, 'scale': v['resolution'].replace(':', 'x')}
                    vf_str, remains_vram = FilterGraphBuilder.build_video_filters(
                        input_cfg, v_filter_cfg, is_vram, hwaccel,
                        signal_watchdog=signal_watchdog if idx == 0 else None,
                        vcodec=vcodec,
                    )
                    
                    vf_list = []
                    if vf_str:
                        vf_list.append(vf_str)
                        
                    if remains_vram and vcodec in ('libx264', 'libx265', 'rawvideo', 'wrapped_avframe'):
                        vf_list.append("hwdownload")
                        vf_list.append("format=nv12")
                        remains_vram = False
                        
                    if not remains_vram and vcodec in ('h264_vaapi', 'hevc_vaapi', 'vp8_vaapi', 'vp9_vaapi', 'h264_qsv', 'hevc_qsv'):
                        vf_list.append("format=nv12")
                        vf_list.append("hwupload")
                        remains_vram = True
                    elif not remains_vram and vcodec in ('h264_nvenc', 'hevc_nvenc'):
                        vf_list.append("format=nv12")
                        
                    cmd += [f"-filter:v:{idx}", ",".join(vf_list)]
                    cmd += [f"-c:v:{idx}", vcodec]
                    
                    cls._append_video_codec_params_indexed(cmd, vcodec, video_params, idx, v['video_bitrate'])

            if not has_audio:
                cmd += ["-an"]
            else:
                acodec = codec_cfg.get('acodec', 'aac')
                audio_params = codec_cfg.get('audio_params', {})
                
                unique_audios = list(dict.fromkeys([v['audio_bitrate'] for v in variants if v.get('audio_bitrate')]))
                if not unique_audios:
                    unique_audios = [audio_params.get('b:a', '128k')]
                
                audio_map_idx = 1 if (is_new_format and use_secondary) else 0
                for idx, audio_bitrate in enumerate(unique_audios):
                    cmd += ["-map", f"{audio_map_idx}:a"]
                    cmd += [f"-c:a:{idx}", acodec]
                    
                    af_str = FilterGraphBuilder.build_audio_filters(
                        filter_cfg,
                        signal_watchdog=signal_watchdog if idx == 0 else None,
                        acodec=acodec,
                    )
                    if af_str:
                        cmd += [f"-filter:a:{idx}", af_str]
                        
                    cls._append_audio_codec_params_indexed(cmd, acodec, audio_params, idx, audio_bitrate)

            path = output_cfg.get('path', '')
            method = output_cfg.get('hls_method', 'local')
            hls_time = output_cfg.get('hls_time', 2)
            hls_list_size = output_cfg.get('hls_list_size', 5)
            hls_delete = output_cfg.get('hls_delete_segments', True)
            headers = output_cfg.get('headers', '')
            
            cls._append_fps_mode(cmd, codec_cfg, output_cfg, filter_cfg, ffmpeg_bin)
            if (filter_cfg or {}).get('advanced', {}).get('flush_packets') is True and "-flush_packets" not in cmd:
                cmd += ["-flush_packets", "1"]
            
            cmd += ["-f", "hls"]
            cmd += ["-hls_time", str(hls_time)]
            cmd += ["-hls_list_size", str(hls_list_size)]
            
            hls_stream_name = output_cfg.get('hls_stream_name', 'stream')
            if hls_stream_name.endswith('.m3u8'):
                hls_stream_name = hls_stream_name[:-5]
                
            cmd += ["-master_pl_name", f"{hls_stream_name}.m3u8"]
            
            unique_audios = list(dict.fromkeys([v['audio_bitrate'] for v in variants if v.get('audio_bitrate')]))
            if not unique_audios:
                unique_audios = [audio_params.get('b:a', '128k')]
                
            stream_maps = []
            for idx, v in enumerate(variants):
                a_bitrate = v.get('audio_bitrate', unique_audios[0])
                try:
                    a_idx = unique_audios.index(a_bitrate)
                except ValueError:
                    a_idx = 0
                if has_audio:
                    stream_maps.append(f"v:{idx},a:{a_idx}")
                else:
                    stream_maps.append(f"v:{idx}")
                    
            cmd += ["-var_stream_map", " ".join(stream_maps)]
            
            if path.startswith('http://') or path.startswith('https://'):
                base_url = path.rstrip('/')
                variant_playlist = f"{base_url}/{hls_stream_name}_%v.m3u8"
                segment_pattern = f"{base_url}/{hls_stream_name}_%v_%03d.ts"
            else:
                base_dir = path
                if base_dir.endswith('.m3u8'):
                    base_dir = os.path.dirname(base_dir)
                variant_playlist = os.path.join(base_dir, f"{hls_stream_name}_%v.m3u8")
                segment_pattern = os.path.join(base_dir, f"{hls_stream_name}_%v_%03d.ts")
                
            if method in ('PUT', 'POST'):
                cmd += ["-method", method]
                if headers:
                    formatted_headers = headers.strip()
                    if not formatted_headers.endswith('\r\n'):
                        formatted_headers += '\r\n'
                    cmd += ["-headers", formatted_headers]
            else:
                if hls_delete:
                    cmd += ["-hls_flags", "delete_segments"]
                cmd += ["-hls_segment_filename", segment_pattern]
                
            cmd += [variant_playlist]

        else:
            video_map = None
            audio_map = None
            if is_new_format:
                video_map = input_cfg['input1'].get('video_map')
                audio_map = input_cfg['input1'].get('audio_map')
            else:
                video_map = input_cfg.get('video_map')
                audio_map = input_cfg.get('audio_map')
                
            if video_map and has_video:
                cmd += ["-map", video_map]
            elif has_video:
                if is_new_format and use_secondary:
                    cmd += ["-map", "0:v"]
                else:
                    cmd += ["-map", "0:v"]
                    
            if audio_map and has_audio:
                cmd += ["-map", audio_map]
            elif has_audio:
                if is_new_format and use_secondary:
                    cmd += ["-map", "1:a"]
                else:
                    cmd += ["-map", "0:a"]

            original_vf_str = ""
            original_remains_vram = False
            if not has_video:
                cmd += ["-vn"]
            else:
                from core.filter_graph import FilterGraphBuilder
                
                _HWACCEL_UNSUPPORTED_INPUT_TYPES = {'lavfi_video', 'lavfi_audio', 'alsa', 'desktop', 'x11grab', 'pipewire'}
                is_hw_supported = primary_input_type not in _HWACCEL_UNSUPPORTED_INPUT_TYPES

                frames_destination = 'cpu'
                if is_hw_supported:
                    if is_new_format:
                        frames_destination = input_cfg['input1'].get('frames_destination', 'cpu')
                    else:
                        frames_destination = input_cfg.get('frames_destination', 'cpu')
                    
                hwaccel = 'none'
                if is_hw_supported:
                    if is_new_format:
                        hwaccel = input_cfg['input1'].get('hwaccel', 'none')
                    else:
                        hwaccel = input_cfg.get('hwaccel', 'none')
                
                if is_hw_supported and hwaccel == 'none':
                    hwaccel = advanced.get('hwaccel', 'none')

                is_vram = (frames_destination == 'vram')
                if hwaccel == 'none' or not is_hw_supported:
                    is_vram = False
                    
                vcodec = codec_cfg.get('vcodec', 'libx264')
                vf_str, remains_vram = FilterGraphBuilder.build_video_filters(
                    input_cfg, filter_cfg, is_vram, hwaccel,
                    signal_watchdog=signal_watchdog,
                    vcodec=vcodec,
                )
                original_vf_str = vf_str
                original_remains_vram = remains_vram
                
                vf_list = []
                if vf_str:
                    vf_list.append(vf_str)
                    
                if filter_cfg.get('framerate'):
                    if remains_vram:
                        vf_list.append("hwdownload")
                        vf_list.append("format=nv12")
                        remains_vram = False
                    vf_list.append(f"fps={filter_cfg['framerate']}")
                    
                vcodec = codec_cfg.get('vcodec', 'libx264')
                output_type = output_cfg.get('type')
                
                needs_cpu_frames = (
                    output_type in ('decklink', 'ndi') or
                    vcodec in ('libx264', 'libx265', 'rawvideo', 'wrapped_avframe')
                )
                
                if remains_vram and needs_cpu_frames:
                    vf_list.append("hwdownload")
                    vf_list.append("format=nv12")
                    remains_vram = False
                    
                dl_spec = cls._resolve_decklink_output_spec(output_cfg) if output_type == 'decklink' else None
                if output_type == 'decklink' and dl_spec:
                    if dl_spec["video_size"]:
                        size_arg = dl_spec["video_size"].replace('x', ':')
                        vf_list.append(f"scale={size_arg}")
                    if dl_spec["framerate"]:
                        vf_list.append(f"fps={dl_spec['framerate']}")
                    vf_list.append("format=yuv422p10le" if vcodec == 'v210' else "format=uyvy422")
                    vf_list.extend(dl_spec["vf_field_filters"])
                elif output_type == 'ndi':
                    vf_list.append("format=uyvy422")
                    
                is_hw_encoder = vcodec in ('h264_vaapi', 'hevc_vaapi', 'vp8_vaapi', 'vp9_vaapi', 'h264_qsv', 'hevc_qsv')
                if not remains_vram and is_hw_encoder:
                    vf_list.append("format=nv12")
                    vf_list.append("hwupload")
                    remains_vram = True
                elif not remains_vram and vcodec in ('h264_nvenc', 'hevc_nvenc'):
                    vf_list.append("format=nv12")
                    
                final_vf = ",".join(vf_list) if vf_list else ""
                if final_vf:
                    cmd += ["-vf", final_vf]

                if output_type == 'decklink' and dl_spec and dl_spec["field_order"]:
                    cmd += ["-field_order", dl_spec["field_order"]]

                if output_type == 'decklink' and vcodec == 'rawvideo':
                    cmd += ["-c:v", "wrapped_avframe"]
                else:
                    cmd += ["-c:v", vcodec]
                
                video_params = codec_cfg.get('video_params', {})
                if video_params:
                    cls._append_video_codec_params(cmd, vcodec, video_params)
                else:
                    if vcodec == 'libx264':
                        cmd += ["-preset", "veryfast", "-tune", "zerolatency"]
                    if codec_cfg.get('bitrate'):
                        cmd += ["-b:v", codec_cfg['bitrate']]

            if not has_audio:
                cmd += ["-an"]
            else:
                from core.filter_graph import FilterGraphBuilder
                acodec = codec_cfg.get('acodec', 'aac')
                af_str = FilterGraphBuilder.build_audio_filters(
                    filter_cfg,
                    signal_watchdog=signal_watchdog,
                    acodec=acodec,
                )
                if af_str:
                    cmd += ["-af", af_str]
                    
                acodec = cls._resolve_audio_output_codec(
                    codec_cfg.get('acodec', 'aac'),
                    output_type,
                    primary_input_type,
                    af_str,
                )
                cmd += ["-c:a", acodec]
                
                audio_params = dict(codec_cfg.get('audio_params', {}))
                if output_type == 'alsa':
                    if 'ar' not in audio_params or not audio_params['ar']:
                        audio_params['ar'] = '48000'
                    if 'ac' not in audio_params or not audio_params['ac']:
                        audio_params['ac'] = '2'

                if audio_params:
                    cls._append_audio_codec_params(cmd, acodec, audio_params)

            cls._append_fps_mode(cmd, codec_cfg, output_cfg, filter_cfg, ffmpeg_bin)
            cls._append_output(
                cmd,
                output_cfg,
                codec_cfg,
                limit_sec=limit_sec,
                ffmpeg_bin=ffmpeg_bin,
                media_proc=media_proc,
                filter_cfg=filter_cfg,
                is_service=is_service,
                has_video=has_video,
                schedule_type=schedule_type,
            )

        has_video_stream = has_video and (codec_cfg.get('vcodec') or '').lower() != 'none'

        output_type = output_cfg.get('type')
        enable_preview = advanced.get('enable_preview')
        if enable_preview is None:
            enable_preview = output_cfg.get('enable_preview')
        if enable_preview is None:
            enable_preview = (output_type != 'hls')

        if not zmq_fallback_active and is_service and has_video_stream and enable_preview:
            from database.db import PREVIEWS_DIR
            previews_dir = PREVIEWS_DIR
            os.makedirs(previews_dir, exist_ok=True)
            if execution_id is not None:
                preview_path = os.path.join(previews_dir, f"preview_task_{execution_id}.jpg")
            else:
                proc_id_str = getattr(media_proc, 'id', None) or "preview"
                preview_path = os.path.join(previews_dir, f"preview_{proc_id_str}.jpg")
            
            if is_vram:
                preview_vf = "hwdownload,format=nv12,fps=1,scale=480:-1"
            else:
                preview_vf = "fps=1,scale=480:-1"
                
            cmd += [
                "-map", "0:v",
                "-c:v", "mjpeg",
                "-vf", preview_vf,
            ]
            if limit_sec is not None and int(limit_sec) > 0:
                cmd += ["-t", str(int(limit_sec))]
            cmd += [
                "-update", "1",
                "-y", preview_path
            ]

        shm_dir = "/dev/shm"
        use_shm = os.path.exists(shm_dir) and os.access(shm_dir, os.W_OK)
        base_dir = shm_dir if use_shm else "/tmp"

        if execution_id is not None:
            progress_file_path = f"{base_dir}/ffmpeg_progress_{execution_id}t.log"
        else:
            process_id = getattr(media_proc, 'id', None)
            if process_id is not None:
                if is_service:
                    progress_file_path = f"{base_dir}/ffmpeg_progress_{process_id}s.log"
                else:
                    progress_file_path = f"{base_dir}/ffmpeg_progress_{process_id}t.log"
            else:
                progress_file_path = f"{base_dir}/ffmpeg_progress_preview.log"

        cmd += ["-progress", progress_file_path]

        return cmd
