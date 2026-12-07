import os
from typing import Any, Dict, List, Optional, Tuple

ELIGIBLE_PRIMARY_TYPES = {"decklink", "v4l2", "desktop", "x11grab", "alsa", "pipewire"}
ELIGIBLE_FALLBACK_TYPES = {
    "file",
    "desktop",
    "x11grab",
    "pipewire",
    "decklink",
    "v4l2",
    "alsa",
    "lavfi",
    "lavfi_video",
    "lavfi_audio",
}
AUDIO_ONLY_TYPES = {"alsa", "pipewire", "lavfi_audio", "http_audio"}
VIDEO_ONLY_SOURCE_TYPES = {"desktop", "x11grab", "v4l2", "lavfi_video"}
STILL_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
AUDIO_FILE_EXTS = {".mp3", ".wav", ".aac", ".m4a", ".ogg", ".opus", ".flac", ".wma"}

# Minimal local lookup mirrored from FFmpegCommandBuilder.DECKLINK_OUTPUT_FORMAT_SPECS
# to keep resolution discovery independent of heavy builder imports.
_DECKLINK_SPECS: Dict[str, Tuple[str, str]] = {
    "ntsc": ("720x486", "30000/1001"),
    "nt23": ("720x486", "24000/1001"),
    "pal": ("720x576", "25000/1000"),
    "ntsp": ("720x486", "60000/1001"),
    "palp": ("720x576", "50000/1000"),
    "23ps": ("1920x1080", "24000/1001"),
    "24ps": ("1920x1080", "24000/1000"),
    "Hp23": ("1920x1080", "24000/1001"),
    "Hp24": ("1920x1080", "24000/1000"),
    "Hp25": ("1920x1080", "25000/1000"),
    "Hp29": ("1920x1080", "30000/1001"),
    "Hp30": ("1920x1080", "30000/1000"),
    "Hi50": ("1920x1080", "25000/1000"),
    "Hi59": ("1920x1080", "30000/1001"),
    "Hi60": ("1920x1080", "30000/1000"),
    "Hp50": ("1920x1080", "50000/1000"),
    "Hp59": ("1920x1080", "60000/1001"),
    "Hp60": ("1920x1080", "60000/1000"),
    "hp50": ("1280x720", "50000/1000"),
    "hp59": ("1280x720", "60000/1001"),
    "hp60": ("1280x720", "60000/1000"),
    "4k23": ("3840x2160", "24000/1001"),
    "4k24": ("3840x2160", "24000/1000"),
    "4k25": ("3840x2160", "25000/1000"),
    "4k29": ("3840x2160", "30000/1001"),
    "4k30": ("3840x2160", "30000/1000"),
    "4k50": ("3840x2160", "50000/1000"),
    "4k59": ("3840x2160", "60000/1001"),
    "4k60": ("3840x2160", "60000/1000"),
    "4d23": ("4096x2160", "24000/1001"),
    "4d24": ("4096x2160", "24000/1000"),
    "4d25": ("4096x2160", "25000/1000"),
    "4d29": ("4096x2160", "30000/1001"),
    "4d30": ("4096x2160", "30000/1000"),
    "4d50": ("4096x2160", "50000/1000"),
    "4d59": ("4096x2160", "60000/1001"),
    "4d60": ("4096x2160", "60000/1000"),
}


def _not_mock(val: Any) -> bool:
    return "Mock" not in type(val).__name__


def is_still_image_path(path: Optional[str]) -> bool:
    """Return True if path points to a static image file supported with -loop 1."""
    if not path or not isinstance(path, str):
        return False
    _, ext = os.path.splitext(path.strip().lower())
    return ext in STILL_IMAGE_EXTS


def is_audio_only_file_path(path: Optional[str]) -> bool:
    """Return True if path has a known audio-only file extension."""
    if not path or not isinstance(path, str):
        return False
    _, ext = os.path.splitext(path.strip().lower())
    return ext in AUDIO_FILE_EXTS


def get_primary_input1(input_cfg: Optional[dict]) -> dict:
    """Extract primary input1 dict supporting both new (input1/input2) and legacy flat shapes."""
    if not isinstance(input_cfg, dict):
        return {}
    if isinstance(input_cfg.get("input1"), dict):
        return input_cfg["input1"]
    return input_cfg


def is_signal_watchdog_active(sw: Any) -> bool:
    """
    Return True when Signal Watchdog is active: enabled is not False AND
    either an in-band sensor is enabled or enabled is explicitly True.
    """
    if not isinstance(sw, dict) or not _not_mock(sw):
        return False
    enabled = sw.get("enabled")
    if not _not_mock(enabled) or enabled is False:
        return False
    return bool(
        sw.get("silence_enabled")
        or sw.get("black_enabled")
        or sw.get("freeze_enabled")
        or (enabled is True)
    )


def is_zmq_fallback_enabled(cfg: Any) -> bool:
    """
    Return True only when signal_watchdog is active, reaction_mode is
    'switch_to_fallback', and fallback_input.input1 defines a valid input type.
    When signal_watchdog is disabled, saved fallback_input stays inert.
    """
    if not isinstance(cfg, dict) or not _not_mock(cfg):
        return False
    sw = cfg.get("signal_watchdog")
    if not is_signal_watchdog_active(sw):
        return False
    if sw.get("reaction_mode") != "switch_to_fallback":
        return False
    fb = cfg.get("fallback_input")
    if not isinstance(fb, dict) or not _not_mock(fb):
        return False
    in1 = fb.get("input1")
    if not isinstance(in1, dict) or not _not_mock(in1):
        return False
    return bool(str(in1.get("type") or "").strip())


def _lookup_decklink_spec(format_code: Any) -> Tuple[Optional[str], Optional[str]]:
    raw = str(format_code or "").strip()
    if not raw or raw.lower() == "unset":
        return None, None
    if raw in _DECKLINK_SPECS:
        return _DECKLINK_SPECS[raw]
    raw_l = raw.lower()
    matches = [v for k, v in _DECKLINK_SPECS.items() if k.lower() == raw_l]
    if len(matches) == 1:
        return matches[0]
    return None, None


def _parse_dimensions(raw_size: Any) -> Tuple[Optional[int], Optional[int]]:
    txt = str(raw_size or "").strip().lower()
    if not txt:
        return None, None
    sep = "x" if "x" in txt else (":" if ":" in txt else None)
    if not sep:
        return None, None
    parts = txt.split(sep, 1)
    try:
        w = int(parts[0].strip())
        h = int(parts[1].strip())
        if w > 0 and h > 0:
            return w, h
    except (ValueError, TypeError):
        pass
    return None, None


def _normalize_fps(raw_fps: Any) -> Optional[str]:
    if raw_fps is None or isinstance(raw_fps, bool):
        return None
    s = str(raw_fps).strip()
    if not s or s.lower() == "unset":
        return None
    if "/" in s:
        num_s, den_s = s.split("/", 1)
        try:
            num = int(float(num_s.strip()))
            den = int(float(den_s.strip()))
            if num > 0 and den > 0:
                if num % den == 0:
                    return str(num // den)
                return f"{num}/{den}"
        except (ValueError, ZeroDivisionError):
            return None
        return None
    try:
        val = float(s)
        if val <= 0:
            return None
        if val.is_integer():
            return str(int(val))
        return s
    except (ValueError, TypeError):
        return None


def resolve_common_video_format(
    input_cfg: Optional[dict],
    output_cfg: Optional[dict],
    filter_cfg: Optional[dict],
) -> Tuple[Optional[int], Optional[int], Optional[str]]:
    """
    Resolve target (width, height, fps_str) required for streamselect parity:
    1) Filters (scale / framerate)
    2) Output (DeckLink format_code or video_size / framerate)
    3) Primary Input (DeckLink format_code, V4L2/Desktop video_size / framerate)
    Returns None elements when format cannot be deterministically known pre-start.
    """
    f_cfg = filter_cfg if isinstance(filter_cfg, dict) else {}
    o_cfg = output_cfg if isinstance(output_cfg, dict) else {}
    in1 = get_primary_input1(input_cfg)
    in_type = str(in1.get("type") or "").strip().lower()
    out_type = str(o_cfg.get("type") or "").strip().lower()

    out_dl_size, out_dl_fps = (None, None)
    if out_type == "decklink":
        out_dl_size, out_dl_fps = _lookup_decklink_spec(o_cfg.get("format_code"))

    in_dl_size, in_dl_fps = (None, None)
    if in_type == "decklink":
        in_dl_size, in_dl_fps = _lookup_decklink_spec(in1.get("format_code"))

    # Resolution priority
    w, h = _parse_dimensions(f_cfg.get("scale"))
    if not (w and h):
        w, h = _parse_dimensions(o_cfg.get("video_size") or o_cfg.get("size") or out_dl_size)
    if not (w and h):
        in_size = in1.get("video_size") or in1.get("size") or in_dl_size
        if not in_size and in_type in ("desktop", "x11grab"):
            in_size = "1920x1080"
        w, h = _parse_dimensions(in_size)

    # Framerate priority
    fps = _normalize_fps(f_cfg.get("framerate"))
    if not fps:
        fps = _normalize_fps(o_cfg.get("framerate") or out_dl_fps)
    if not fps:
        in_fps = in1.get("framerate") or in1.get("rate") or in_dl_fps
        if not in_fps and in_type in ("desktop", "x11grab"):
            in_fps = "30"
        fps = _normalize_fps(in_fps)

    return w, h, fps


def _get_media_asset(db: Any, asset_id: Any) -> Any:
    if db is None or not asset_id:
        return None
    try:
        try:
            from database.models import MediaAsset
        except ImportError:
            from backend.database.models import MediaAsset
        return db.query(MediaAsset).filter(MediaAsset.id == int(asset_id)).first()
    except Exception:
        return None


def fallback_has_real_audio(fallback_input: Optional[dict], db: Any = None) -> bool:
    """
    Return True if fallback_input provides a genuine audio track (either on input1
    or via secondary input2), rather than video-only/still image/anullsrc silence.
    """
    if not isinstance(fallback_input, dict):
        return False

    if fallback_input.get("use_secondary_input") and isinstance(fallback_input.get("input2"), dict):
        in2 = fallback_input["input2"]
        t2 = str(in2.get("type") or "").strip().lower()
        if t2 in ("alsa", "pipewire", "decklink"):
            return True
        if t2 in ("lavfi", "lavfi_audio"):
            pat2 = str(in2.get("pattern") or in2.get("path") or "").lower()
            return "anullsrc" not in pat2
        if t2 == "file":
            p2 = str(in2.get("path") or "")
            if is_still_image_path(p2):
                return False
            asset2 = _get_media_asset(db, in2.get("media_asset_id"))
            if asset2 is not None:
                if asset2.media_kind == "image":
                    return False
                if asset2.media_kind == "audio":
                    return True
                return bool(asset2.audio_codec) or bool(asset2.audio_channels and asset2.audio_channels > 0)
            if in2.get("has_audio") is not None:
                return bool(in2.get("has_audio"))
            return bool(p2)

    in1 = fallback_input.get("input1")
    if not isinstance(in1, dict):
        return False
    t1 = str(in1.get("type") or "").strip().lower()
    if t1 in ("decklink", "alsa", "pipewire"):
        return True
    if t1 in ("lavfi", "lavfi_audio"):
        pat1 = str(in1.get("pattern") or in1.get("path") or "").lower()
        if "anullsrc" in pat1:
            return False
        if t1 == "lavfi_audio":
            return True
        if in1.get("has_audio") is not None:
            return bool(in1.get("has_audio"))
        return any(tok in pat1 for tok in ("sine", "anoisesrc", "amix"))
    if t1 in VIDEO_ONLY_SOURCE_TYPES:
        return False
    if t1 == "file":
        p1 = str(in1.get("path") or "")
        if is_still_image_path(p1):
            return False
        asset1 = _get_media_asset(db, in1.get("media_asset_id"))
        if asset1 is not None:
            if asset1.media_kind == "image":
                return False
            if asset1.media_kind == "audio":
                return True
            return bool(asset1.audio_codec) or bool(asset1.audio_channels and asset1.audio_channels > 0)
        if in1.get("has_audio") is not None:
            return bool(in1.get("has_audio"))
        return True

    return False


def _physical_device_token(node: Optional[dict]) -> Optional[Tuple[str, str]]:
    """Return canonical physical endpoint signature to block same-service self-collision."""
    if not isinstance(node, dict):
        return None
    t = str(node.get("type") or "").strip().lower()
    if t == "decklink":
        dev = str(node.get("device") or node.get("path") or "").strip().lower()
        return ("decklink", dev) if dev else None
    if t == "v4l2":
        dev = str(node.get("device") or node.get("path") or "").strip()
        return ("v4l2", dev) if dev else None
    if t == "alsa":
        dev = str(node.get("device") or "").strip().lower()
        return ("alsa", dev) if dev else None
    if t in ("desktop", "x11grab"):
        prov = str(node.get("provider_service_id") or "").strip()
        disp = str(node.get("display_num") or node.get("display") or "").strip()
        ident = f"svc:{prov}" if prov else f"disp:{disp}"
        return ("desktop", ident) if (prov or disp) else None
    if t == "pipewire":
        sink = str(node.get("sink_id") or node.get("device") or "").strip()
        return ("pipewire", sink) if sink else None
    return None


def compute_effective_av_flags(input_cfg: dict, output_cfg: dict) -> Tuple[bool, bool]:
    """Compute effective (has_video, has_audio) consistent with FFmpegCommandBuilder."""
    has_video = bool(input_cfg.get("has_video", True))
    has_audio = bool(input_cfg.get("has_audio", True))
    in1 = get_primary_input1(input_cfg)
    p_type = str(in1.get("type") or "").strip().lower()
    use_sec = bool(input_cfg.get("use_secondary_input") and isinstance(input_cfg.get("input2"), dict))

    if p_type in ("desktop", "x11grab") and not use_sec:
        has_audio = False
    if p_type in AUDIO_ONLY_TYPES and not use_sec:
        has_video = False
    out_type = str((output_cfg or {}).get("type") or "").strip().lower()
    if out_type in ("icecast", "alsa", "pipewire"):
        has_video = False
    return has_video, has_audio


def validate_zmq_fallback_config(
    db: Any,
    cfg: dict,
    ffmpeg_bin: Optional[str] = None,
) -> List[str]:
    """
    Validate all eligibility, stream parity, resolution, audio coherence, and
    self-collision rules for Signal Watchdog 'switch_to_fallback'.
    Returns a list of explanatory human-readable error strings (empty if valid).
    """
    errors: List[str] = []
    if not isinstance(cfg, dict):
        return errors

    sw = cfg.get("signal_watchdog") or {}
    if not is_signal_watchdog_active(sw) or sw.get("reaction_mode") != "switch_to_fallback":
        return errors

    input_cfg = cfg.get("input_config") or {}
    output_cfg = cfg.get("output_config") or {}
    codec_cfg = cfg.get("codec_config") or {}
    filter_cfg = cfg.get("filter_config") or {}
    fb = cfg.get("fallback_input") or {}

    has_video, has_audio = compute_effective_av_flags(input_cfg, output_cfg)
    vcodec = str(codec_cfg.get("vcodec") or "").strip().lower()
    acodec = str(codec_cfg.get("acodec") or "").strip().lower()

    if has_video and vcodec == "copy":
        errors.append(
            "Seamless ZMQ input switching requires video transcoding; it cannot be used when Video Codec is set to 'copy'."
        )
    if has_audio and acodec == "copy":
        errors.append(
            "Seamless ZMQ input switching requires audio transcoding; it cannot be used when Audio Codec is set to 'copy'."
        )

    out_type = str(output_cfg.get("type") or "").strip().lower()
    variants = output_cfg.get("variants") or []
    if out_type == "hls" and (output_cfg.get("hls_abr_enabled") or (isinstance(variants, list) and len(variants) > 0)):
        errors.append(
            "Seamless ZMQ input switching is not supported on multi-variant HLS ABR outputs in this version."
        )

    in1 = get_primary_input1(input_cfg)
    pri_type = str(in1.get("type") or "").strip().lower()
    if pri_type not in ELIGIBLE_PRIMARY_TYPES:
        errors.append(
            f"Primary input type '{pri_type or 'unknown'}' is not eligible for seamless ZMQ fallback. "
            "Only continuous local inputs (DeckLink, V4L2, Desktop, ALSA, PipeWire) are supported because network drops stall the filtergraph."
        )

    silence_active = bool(sw.get("silence_enabled")) and has_audio
    black_active = bool(sw.get("black_enabled")) and has_video
    freeze_active = bool(sw.get("freeze_enabled")) and has_video
    if not (silence_active or black_active or freeze_active):
        errors.append(
            "At least one compatible Signal Watchdog detector (Black/Freeze for video, Silence for audio) must be enabled for 'switch_to_fallback'."
        )

    if has_video:
        w, h, fps = resolve_common_video_format(input_cfg, output_cfg, filter_cfg)
        if not (w and h and fps):
            errors.append(
                "To switch seamlessly between two video signals without dropping the stream, FFmpeg needs a known resolution and framerate beforehand. "
                "Because the primary input is set to automatic detection, please choose an explicit format in Input or set a fixed Scale and Framerate in Filters."
            )

    fb_in1 = fb.get("input1") if isinstance(fb, dict) else None
    if not isinstance(fb_in1, dict) or not str(fb_in1.get("type") or "").strip():
        errors.append("A fallback input source must be configured when reaction mode is 'switch_to_fallback'.")
        return errors

    fb_type = str(fb_in1.get("type") or "").strip().lower()
    if fb_type not in ELIGIBLE_FALLBACK_TYPES:
        errors.append(
            f"Fallback input type '{fb_type}' is not allowed. Only guaranteed local sources (Media Library file, Desktop, PipeWire, DeckLink, V4L2, ALSA, Lavfi) are eligible."
        )

    # Video / Audio stream compatibility checks (Caso 1)
    if fb_type == "file":
        asset = _get_media_asset(db, fb_in1.get("media_asset_id"))
        path_val = str(fb_in1.get("path") or "").strip()
        if asset is not None and asset.status != "ready":
            errors.append(f"Selected fallback Media Library asset '{asset.filename}' is not ready (status: {asset.status}).")
        if has_video and ((asset is not None and asset.media_kind == "audio") or is_audio_only_file_path(path_val)):
            errors.append("This service outputs video, so the fallback cannot be an audio-only Media Library asset.")
        if not has_video and has_audio:
            if is_still_image_path(path_val) or (asset is not None and asset.media_kind == "image"):
                errors.append("This service is audio-only, so a still image cannot be used as fallback.")
            elif not fallback_has_real_audio(fb, db=db):
                errors.append("This service is audio-only, so the fallback file must contain an audio stream.")

    if has_video and fb_type in AUDIO_ONLY_TYPES:
        errors.append(f"Fallback source '{fb_type}' is audio-only and cannot feed a video service.")
    if not has_video and has_audio and fb_type in VIDEO_ONLY_SOURCE_TYPES:
        errors.append(f"Fallback source '{fb_type}' is video-only and cannot feed an audio-only service.")

    if silence_active and not fallback_has_real_audio(fb, db=db):
        errors.append(
            "Signal Watchdog is configured to trigger on audio silence, so the fallback cannot be silent. "
            "Choose a video/audio file with sound or add a secondary audio source (PipeWire, audio file, or ALSA)."
        )

    # Self-collision checks (primary vs fallback physical endpoints)
    pri_tokens = {
        tok
        for tok in (
            _physical_device_token(in1),
            _physical_device_token(input_cfg.get("input2")) if input_cfg.get("use_secondary_input") else None,
        )
        if tok is not None
    }
    fb_tokens = {
        tok
        for tok in (
            _physical_device_token(fb_in1),
            _physical_device_token(fb.get("input2")) if fb.get("use_secondary_input") else None,
        )
        if tok is not None
    }
    overlap = pri_tokens & fb_tokens
    if overlap:
        kind, ident = next(iter(overlap))
        errors.append(
            f"Primary input and fallback input cannot capture from the same physical {kind} resource ('{ident}')."
        )

    if ffmpeg_bin:
        try:
            from core.zmq_controller import is_pyzmq_available, probe_ffmpeg_zmq_support
        except ImportError:
            from backend.core.zmq_controller import is_pyzmq_available, probe_ffmpeg_zmq_support
        if not is_pyzmq_available():
            errors.append("Backend 'pyzmq' package is not installed; install dependencies via update.sh.")
        elif not probe_ffmpeg_zmq_support(ffmpeg_bin).get("supported"):
            errors.append(
                "Selected FFmpeg build does not support 'zmq'/'azmq'/'streamselect' filters. Recompile the build in Forge after installing libzmq."
            )

    return errors
