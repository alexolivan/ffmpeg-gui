import os
import sys
from unittest.mock import MagicMock

import pytest

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from core.decklink_manager import DecklinkManager
from core.magewell_manager import MagewellManager
from core.process_manager import ProcessManager
from core.zmq_fallback import (
    fallback_has_real_audio,
    is_zmq_fallback_enabled,
    resolve_common_video_format,
    validate_zmq_fallback_config,
)
from database.models import Service


def _make_service(proc_id=42, config=None):
    svc = MagicMock()
    svc.id = proc_id
    svc.name = f"Svc {proc_id}"
    svc.type = "service"
    svc.service_type = "ffmpeg_stream"
    svc.config = config or {}
    return svc


def _base_decklink_av_config(fb_input=None, sw_overrides=None, output_cfg=None, filter_cfg=None, codec_cfg=None):
    sw = {
        "enabled": True,
        "condition_logic": "or",
        "recovery_delay": 15,
        "reaction_mode": "switch_to_fallback",
        "apply_overlays_to_fallback": False,
        "black_enabled": True,
        "black_duration": 5,
        "freeze_enabled": True,
        "freeze_duration": 5,
        "silence_enabled": True,
        "silence_duration": 10,
    }
    if sw_overrides:
        sw.update(sw_overrides)

    if fb_input is None:
        fb_input = {
            "use_secondary_input": False,
            "input1": {"type": "file", "path": "/var/media/fallback.mp4"},
        }

    return {
        "input_config": {
            "has_video": True,
            "has_audio": True,
            "use_secondary_input": False,
            "input1": {
                "type": "decklink",
                "device": "81:696bd273:00000000",
                "video_input": "sdi",
                "audio_input": "embedded",
                "format_code": "Hi50",
            },
        },
        "fallback_input": fb_input,
        "output_config": output_cfg
        or {"type": "rtmp", "host": "127.0.0.1", "port": "1935", "path": "live/stream1"},
        "codec_config": codec_cfg
        or {"vcodec": "libx264", "acodec": "aac", "video_params": {}, "audio_params": {}},
        "filter_config": filter_cfg or {"deinterlace": True},
        "signal_watchdog": sw,
    }


def _extract_filter_complex(cmd: list[str]) -> str:
    idx = cmd.index("-filter_complex")
    return cmd[idx + 1]


def test_decklink_hi50_av_mp4_fallback_cli_and_filtergraph():
    pm = ProcessManager(MagicMock())
    cfg = _base_decklink_av_config()
    cmd = pm._build_ffmpeg_cmd(_make_service(42, cfg), "ffmpeg")
    cmd_str = " ".join(cmd)
    fc = _extract_filter_complex(cmd)

    # No -re anywhere (neither primary hardware nor fallback file)
    assert "-re" not in cmd
    # Fallback file uses -stream_loop -1
    assert "-stream_loop -1 -i /var/media/fallback.mp4" in cmd_str

    # Primary DeckLink NEVER gets independent setpts/asetpts
    pri_v_branch = fc.split("[v0]")[0]
    assert "setpts=PTS-STARTPTS" not in pri_v_branch
    assert "blackdetect=d=5" in pri_v_branch
    assert "metadata=mode=print:key=lavfi.black_start" in pri_v_branch
    assert "freezedetect=" in pri_v_branch

    # Fallback video gets setpts + aspect-safe scale/pad + matching 1920x1080 @ 25fps
    fb_v_section = fc.split("[v0];")[1].split("[v1]")[0]
    assert "setpts=PTS-STARTPTS" in fb_v_section
    assert "scale=1920:1080:force_original_aspect_ratio=decrease" in fb_v_section
    assert "pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=25,format=yuv420p" in fb_v_section

    # Single zmq broker with double-escaped ipc bind address + preview split post-switch
    assert "streamselect@vsw=inputs=2:map=0,zmq=b=ipc\\\\:///dev/shm/ffmpeg_gui_zmq_42.sock" in fc
    assert "split=2[vout_main][vout_prev];[vout_prev]fps=1,scale=480:-1[vprev]" in fc

    # Audio branch: silencedetect BEFORE volume@va0, fallback isolated aresample, amix, NO asetpts on primary
    a0_branch = fc.split("[a0]")[0].split("[0:a]")[1]
    assert "asetpts" not in a0_branch
    assert a0_branch.index("silencedetect") < a0_branch.index("volume@va0=volume=1")
    a1_branch = fc.split("[a1]")[0].split("[1:a]")[1]
    assert "asetpts=PTS-STARTPTS,aresample=48000:async=1" in a1_branch
    assert "volume@va1=volume=0" in a1_branch
    assert "[a0][a1]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[aout]" in fc

    # Output + preview mappings
    assert "-map [vout_main]" in cmd_str
    assert "-map [aout]" in cmd_str
    assert "-map [vprev] -c:v mjpeg" in cmd_str
    assert "-map 0:v" not in cmd_str


def test_decklink_interlaced_output_filters_only_on_main_branch():
    pm = ProcessManager(MagicMock())
    cfg = _base_decklink_av_config(
        output_cfg={"type": "decklink", "device": "81:3d45bb71:00000000", "format_code": "Hi50"},
        codec_cfg={"vcodec": "rawvideo", "acodec": "pcm_s16le", "video_params": {}, "audio_params": {}},
    )
    cmd = pm._build_ffmpeg_cmd(_make_service(7, cfg), "ffmpeg")
    fc = _extract_filter_complex(cmd)

    assert "split=2[vout_main_pre][vout_prev]" in fc
    assert "[vout_main_pre]format=uyvy422,setfield=tff,fieldorder=tff[vout_main]" in fc
    assert "[vout_prev]fps=1,scale=480:-1[vprev]" in fc
    assert "-field_order tt" in " ".join(cmd)


def test_overlay_placement_before_vs_after_switch():
    pm = ProcessManager(MagicMock())
    f_cfg = {
        "deinterlace": True,
        "overlays": [{"type": "text", "text": "BUG", "x": "20", "y": "20", "order": 1}],
    }
    cfg_pre = _base_decklink_av_config(filter_cfg=f_cfg, sw_overrides={"apply_overlays_to_fallback": False})
    fc_pre = _extract_filter_complex(pm._build_ffmpeg_cmd(_make_service(8, cfg_pre), "ffmpeg"))
    # Detector precedes overlay in primary [v0], and streamselect appears AFTER overlay
    assert fc_pre.index("freezedetect") < fc_pre.index("drawtext=text='BUG'") < fc_pre.index("streamselect@vsw")

    cfg_post = _base_decklink_av_config(filter_cfg=f_cfg, sw_overrides={"apply_overlays_to_fallback": True})
    fc_post = _extract_filter_complex(pm._build_ffmpeg_cmd(_make_service(8, cfg_post), "ffmpeg"))
    assert fc_post.index("streamselect@vsw") < fc_post.index("drawtext=text='BUG'") < fc_post.index("zmq=b=ipc\\\\://")


def test_audio_only_uses_azmq_and_no_preview_stream():
    pm = ProcessManager(MagicMock())
    cfg = {
        "input_config": {
            "has_video": False,
            "has_audio": True,
            "use_secondary_input": False,
            "input1": {"type": "alsa", "device": "hw:1,0"},
        },
        "fallback_input": {
            "use_secondary_input": False,
            "input1": {"type": "pipewire", "sink_id": "emergency_bus", "client_name": "pw_emg"},
        },
        "output_config": {"type": "icecast", "icecast_mount": "/live.mp3"},
        "codec_config": {"vcodec": "none", "acodec": "libmp3lame", "audio_params": {}},
        "filter_config": {"highpass": "40", "limiter": {"enabled": True}},
        "signal_watchdog": {
            "enabled": True,
            "reaction_mode": "switch_to_fallback",
            "silence_enabled": True,
            "silence_threshold_db": -45,
            "silence_duration": 10,
        },
    }
    cmd = pm._build_ffmpeg_cmd(_make_service(15, cfg), "ffmpeg")
    cmd_str = " ".join(cmd)
    fc = _extract_filter_complex(cmd)

    assert "-vn" in cmd
    assert "streamselect" not in fc
    assert "azmq=b=ipc\\\\:///dev/shm/ffmpeg_gui_zmq_15.sock[aout]" in fc
    assert "[0:a]asetpts=PTS-STARTPTS,aresample=48000:async=1:first_pts=0,aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,silencedetect=n=-45dB:d=10,volume@va0=volume=1[a0]" in fc
    assert "amix=inputs=2:duration=first:dropout_transition=0:normalize=0,asetpts=N/SR/TB,highpass=f=40,alimiter=limit=-0.1dB:release=50,azmq=" in fc
    # Rule XIII: audio-only never creates -map 0:v or preview jpeg
    assert "-map 0:v" not in cmd_str
    assert "preview_15.jpg" not in cmd_str
    # PipeWire fallback client suffix
    assert "pw_emg_fallback" in cmd_str


def test_still_image_fallback_without_silence_injects_anullsrc_and_loop1():
    pm = ProcessManager(MagicMock())
    cfg = _base_decklink_av_config(
        fb_input={"use_secondary_input": False, "input1": {"type": "file", "path": "/var/media/standby.png"}},
        sw_overrides={"silence_enabled": False},
    )
    cmd = pm._build_ffmpeg_cmd(_make_service(21, cfg), "ffmpeg")
    cmd_str = " ".join(cmd)
    fc = _extract_filter_complex(cmd)

    assert "-loop 1 -framerate 25 -i /var/media/standby.png" in cmd_str
    assert "-f lavfi -i anullsrc=r=48000:cl=stereo" in cmd_str
    assert "-re" not in cmd
    assert "[2:a]asetpts=PTS-STARTPTS" in fc


def test_validation_rules_case1_case2_case3_and_hw_occupancy():
    # Caso 1: silence_enabled + silent still image -> blocked
    cfg_absurd = _base_decklink_av_config(
        fb_input={"use_secondary_input": False, "input1": {"type": "file", "path": "/var/media/standby.png"}},
        sw_overrides={"silence_enabled": True},
    )
    errs1 = validate_zmq_fallback_config(None, cfg_absurd)
    assert errs1 and "silence" in errs1[0].lower()

    # Caso 1 with secondary audio -> allowed
    cfg_with_audio2 = _base_decklink_av_config(
        fb_input={
            "use_secondary_input": True,
            "input1": {"type": "file", "path": "/var/media/standby.png"},
            "input2": {"type": "pipewire", "sink_id": "music_bus"},
        },
        sw_overrides={"silence_enabled": True},
    )
    assert validate_zmq_fallback_config(None, cfg_with_audio2) == []

    # Caso 1: audio-only file rejected in video service
    cfg_aud_file = _base_decklink_av_config(
        fb_input={"use_secondary_input": False, "input1": {"type": "file", "path": "/var/media/music.mp3"}},
    )
    errs_aud = validate_zmq_fallback_config(None, cfg_aud_file)
    assert errs_aud and "audio-only" in errs_aud[0].lower()

    # Caso 2: DeckLink format_code=unset without filter/output size/fps -> explanatory error
    cfg_auto = _base_decklink_av_config(filter_cfg={})
    cfg_auto["input_config"]["input1"]["format_code"] = "unset"
    errs2 = validate_zmq_fallback_config(None, cfg_auto)
    assert errs2 and "automatic detection" in errs2[0].lower()

    # Self-collision: same DeckLink device on primary and fallback -> blocked
    cfg_self_col = _base_decklink_av_config(
        fb_input={
            "use_secondary_input": False,
            "input1": {"type": "decklink", "device": "81:696bd273:00000000", "format_code": "Hi50"},
        },
    )
    errs_col = validate_zmq_fallback_config(None, cfg_self_col)
    assert errs_col and "same physical decklink" in errs_col[0].lower()

    # Caso 3: signal_watchdog.enabled = False -> inert fallback, 1-input CLI, zero extra collision
    cfg_disabled = _base_decklink_av_config(
        fb_input={
            "use_secondary_input": False,
            "input1": {"type": "decklink", "device": "81:99999999:00000000", "format_code": "Hi50"},
        },
        sw_overrides={"enabled": False},
    )
    assert is_zmq_fallback_enabled(cfg_disabled) is False
    assert validate_zmq_fallback_config(None, cfg_disabled) == []
    cmd_disabled = ProcessManager(MagicMock())._build_ffmpeg_cmd(_make_service(30, cfg_disabled), "ffmpeg")
    assert "-filter_complex" not in cmd_disabled
    assert "81:99999999:00000000" not in " ".join(cmd_disabled)
    specs_disabled = DecklinkManager.extract_service_decklink_specs({"config": cfg_disabled})
    assert specs_disabled == [("input", "81:696bd273:00000000")]

    # Zero sensors enabled (even with enabled=True) -> inert fallback, no validation error
    cfg_zero_sensors = _base_decklink_av_config(
        fb_input=None,
        sw_overrides={
            "enabled": True,
            "silence_enabled": False,
            "black_enabled": False,
            "freeze_enabled": False,
            "reaction_mode": "switch_to_fallback",
        },
    )
    assert is_zmq_fallback_enabled(cfg_zero_sensors) is False
    assert validate_zmq_fallback_config(None, cfg_zero_sensors) == []

    # When enabled, DecklinkManager sees both connectors
    cfg_enabled = dict(cfg_disabled, signal_watchdog=dict(cfg_disabled["signal_watchdog"], enabled=True))
    specs_enabled = DecklinkManager.extract_service_decklink_specs({"config": cfg_enabled})
    assert ("input", "81:696bd273:00000000") in specs_enabled
    assert ("input", "81:99999999:00000000") in specs_enabled

    # Pending restart signature detects fallback changes only when active
    svc = Service(
        id=99,
        name="S99",
        service_type="ffmpeg_stream",
        status="running",
        config=cfg_enabled,
        last_started_config={"config": _base_decklink_av_config()},
    )
    assert svc.pending_change_mode == "restart"


def test_magewell_active_services_tracks_fallback_only_when_enabled():
    svc = MagicMock()
    svc.id = 5
    svc.name = "Ingest 1"
    svc.config = {
        "input_config": {"input1": {"type": "decklink", "device": "dl0"}},
        "fallback_input": {"input1": {"type": "v4l2", "device": "/dev/video2"}},
        "signal_watchdog": {"enabled": True, "black_enabled": True, "reaction_mode": "switch_to_fallback"},
    }
    db = MagicMock()
    db.query.return_value.filter.return_value.all.return_value = [svc]

    mgr = MagewellManager()
    assert mgr._find_active_services("/dev/video2", "", db) == ["Ingest 1 (ID: 5) [FALLBACK]"]

    svc.config["signal_watchdog"]["enabled"] = False
    assert mgr._find_active_services("/dev/video2", "", db) == []

    svc.config["signal_watchdog"]["enabled"] = True
    svc.config["signal_watchdog"]["black_enabled"] = False
    assert mgr._find_active_services("/dev/video2", "", db) == []


def test_common_video_format_priority():
    assert resolve_common_video_format(
        {"input1": {"type": "decklink", "format_code": "Hi50"}},
        {"type": "decklink", "format_code": "hp50"},
        {"scale": "854x480", "framerate": "30"},
    ) == (854, 480, "30")
    assert resolve_common_video_format(
        {"input1": {"type": "decklink", "format_code": "Hi50"}},
        {"type": "rtmp"},
        {},
    ) == (1920, 1080, "25")
    assert fallback_has_real_audio({"input1": {"type": "desktop"}}) is False
