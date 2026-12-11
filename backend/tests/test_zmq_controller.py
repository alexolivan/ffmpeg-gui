import os
import sys
import types
from unittest.mock import MagicMock, patch

import pytest

from backend.core import zmq_controller as zc
from backend.core.zmq_controller import (
    ZmqFilterController,
    cleanup_zmq_socket,
    get_zmq_filter_bind_address,
    get_zmq_socket_path,
    probe_ffmpeg_zmq_support,
)


def test_build_switch_commands_variants():
    assert ZmqFilterController.build_switch_commands("fallback", has_video=True, has_audio=True) == [
        "streamselect@vsw map 1",
        "volume@va0 volume 0",
        "volume@va1 volume 1",
    ]
    assert ZmqFilterController.build_switch_commands("primary", has_video=True, has_audio=True) == [
        "streamselect@vsw map 0",
        "volume@va0 volume 1",
        "volume@va1 volume 0",
    ]
    assert ZmqFilterController.build_switch_commands("fallback", has_video=True, has_audio=False) == [
        "streamselect@vsw map 1",
    ]
    assert ZmqFilterController.build_switch_commands("fallback", has_video=False, has_audio=True) == [
        "volume@va0 volume 0",
        "volume@va1 volume 1",
    ]
    with pytest.raises(ValueError):
        ZmqFilterController.build_switch_commands("invalid", has_video=True, has_audio=True)
    with pytest.raises(ValueError):
        ZmqFilterController.build_switch_commands("primary", has_video=False, has_audio=False)


def test_socket_paths_and_cleanup(tmp_path, monkeypatch):
    fake_shm = tmp_path / "shm"
    fake_shm.mkdir()
    monkeypatch.setattr(zc, "_SHM_DIR", str(fake_shm))
    monkeypatch.setattr(zc, "_FALLBACK_SOCK_DIR", str(tmp_path))

    sock_path = get_zmq_socket_path(42)
    assert sock_path == os.path.join(str(fake_shm), "ffmpeg_gui_zmq_42.sock")
    assert get_zmq_filter_bind_address(42) == f"ipc\\\\://{sock_path}"

    open(sock_path, "w").close()
    assert os.path.exists(sock_path)
    cleanup_zmq_socket(42)
    assert not os.path.exists(sock_path)


def test_probe_ffmpeg_zmq_support_cached(tmp_path):
    zc._PROBE_CACHE.clear()
    fake_bin = tmp_path / "ffmpeg"
    fake_bin.write_text("#!/bin/sh\n")

    filters_ok = (
        "Filters:\n"
        " ..C astreamselect     N->N       Select audio streams\n"
        " ... azmq              A->A       Receive commands through ZMQ\n"
        " ..C streamselect      N->N       Select video streams\n"
        " ... zmq               V->V       Receive commands through ZMQ\n"
    )
    proc_ok = MagicMock(returncode=0, stdout=filters_ok)

    with patch("backend.core.zmq_controller.subprocess.run", return_value=proc_ok) as run_mock:
        res1 = probe_ffmpeg_zmq_support(str(fake_bin))
        res2 = probe_ffmpeg_zmq_support(str(fake_bin))
        assert run_mock.call_count == 1
        assert res1 == {"zmq": True, "azmq": True, "streamselect": True, "supported": True}
        assert res2 == res1

    zc._PROBE_CACHE.clear()
    proc_missing = MagicMock(returncode=0, stdout=" ..C streamselect      N->N       Select video streams\n")
    with patch("backend.core.zmq_controller.subprocess.run", return_value=proc_missing):
        res_no = probe_ffmpeg_zmq_support(str(fake_bin))
        assert res_no == {"zmq": False, "azmq": False, "streamselect": True, "supported": False}

    assert probe_ffmpeg_zmq_support(str(tmp_path / "missing_bin"))["supported"] is False


def test_switch_input_success_and_failures(tmp_path, monkeypatch):
    fake_shm = tmp_path / "shm"
    fake_shm.mkdir()
    monkeypatch.setattr(zc, "_SHM_DIR", str(fake_shm))
    monkeypatch.setattr(zc, "_FALLBACK_SOCK_DIR", str(tmp_path))

    # Missing socket
    with patch("backend.core.zmq_controller.is_pyzmq_available", return_value=True):
        with pytest.raises(FileNotFoundError):
            ZmqFilterController.switch_input(7, "fallback")

    sock_file = fake_shm / "ffmpeg_gui_zmq_7.sock"
    sock_file.write_text("")

    # Missing pyzmq
    with patch("backend.core.zmq_controller.is_pyzmq_available", return_value=False):
        with pytest.raises(RuntimeError, match="pyzmq"):
            ZmqFilterController.switch_input(7, "fallback")

    # Mock pyzmq module
    sent = []
    fake_sock = MagicMock()
    fake_sock.send_string.side_effect = lambda s: sent.append(s)
    fake_sock.recv_string.side_effect = ["0 Success", "0 Success", "0 Success"]
    fake_ctx = MagicMock()
    fake_ctx.socket.return_value = fake_sock
    fake_zmq = types.SimpleNamespace(
        REQ=3,
        RCVTIMEO=27,
        SNDTIMEO=28,
        LINGER=17,
        Context=types.SimpleNamespace(instance=lambda: fake_ctx),
    )

    with patch("backend.core.zmq_controller.is_pyzmq_available", return_value=True), patch.dict(
        sys.modules, {"zmq": fake_zmq}
    ):
        res = ZmqFilterController.switch_input(7, "fallback", has_video=True, has_audio=True)
        assert res["ok"] is True
        assert res["target"] == "fallback"
        assert sent == [
            "streamselect@vsw map 1",
            "volume@va0 volume 0",
            "volume@va1 volume 1",
        ]
        fake_sock.close.assert_called_once()

    # Non-zero filter reply raises RuntimeError
    fake_sock.reset_mock()
    fake_sock.recv_string.side_effect = ["0 Success", "-22 Invalid argument"]
    with patch("backend.core.zmq_controller.is_pyzmq_available", return_value=True), patch.dict(
        sys.modules, {"zmq": fake_zmq}
    ):
        with pytest.raises(RuntimeError, match="rejected"):
            ZmqFilterController.switch_input(7, "primary", has_video=True, has_audio=True)
        fake_sock.close.assert_called_once()
