import asyncio
import copy
import os
import signal
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import yaml
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from core.process_manager import ProcessManager
from core.authz import AuthzContext, authorize_http_request
from database.models import Base, Service


class TestServiceHotReload(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="ffmpeg_gui_reload_test_")
        self.engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=self.engine)
        self.pm = ProcessManager(self.SessionLocal)

    def tearDown(self):
        self.engine.dispose()
        for root, dirs, files in os.walk(self.test_dir, topdown=False):
            for name in files:
                try:
                    os.remove(os.path.join(root, name))
                except Exception:
                    pass
            for name in dirs:
                try:
                    os.rmdir(os.path.join(root, name))
                except Exception:
                    pass
        try:
            os.rmdir(self.test_dir)
        except Exception:
            pass

    def test_pending_change_mode_distinguishes_reload_vs_restart(self):
        mtx = Service(
            id=10,
            name="MediaMTX Hub",
            service_type="mediamtx_hub",
            status="running",
            config={"mediamtx_config": {"rtsp_port": 8554, "paths": {"live": {"mode": "open"}}}},
            last_started_config={"config": {"mediamtx_config": {"rtsp_port": 8554, "paths": {"live": {"mode": "open"}}}}},
        )
        self.assertFalse(mtx.pending_changes)
        self.assertEqual(mtx.pending_change_mode, "none")

        # Adding a path -> reloadable without restart
        mtx.config = {"mediamtx_config": {"rtsp_port": 8554, "paths": {"live": {"mode": "open"}, "radio": {"mode": "open"}}}}
        self.assertTrue(mtx.pending_changes)
        self.assertEqual(mtx.pending_change_mode, "reload")

        # Changing listener port -> requires restart
        mtx.config = {"mediamtx_config": {"rtsp_port": 8555, "paths": {"live": {"mode": "open"}}}}
        self.assertEqual(mtx.pending_change_mode, "restart")

        ice = Service(
            id=11,
            name="Icecast Hub",
            service_type="icecast_server",
            status="running",
            config={"icecast_config": {"port": 7000, "mounts": [{"mount_name": "/a.mp3"}]}},
            last_started_config={"config": {"icecast_config": {"port": 7000, "mounts": [{"mount_name": "/a.mp3"}]}}},
        )
        # Volatile has_status_json should not trigger false pending changes
        ice.config = {"icecast_config": {"port": 7000, "has_status_json": True, "mounts": [{"mount_name": "/a.mp3"}]}}
        self.assertEqual(ice.pending_change_mode, "none")

        # Adding a standard mount -> reloadable via SIGHUP
        ice.config = {"icecast_config": {"port": 7000, "mounts": [{"mount_name": "/a.mp3"}, {"mount_name": "/b.mp3"}]}}
        self.assertEqual(ice.pending_change_mode, "reload")

        # Enabling a remote relay -> requires restart for Icecast
        ice.config = {
            "icecast_config": {
                "port": 7000,
                "mounts": [
                    {"mount_name": "/a.mp3", "relay_enabled": True, "relay_url": "http://remote:8000/src.mp3"},
                ],
            }
        }
        self.assertEqual(ice.pending_change_mode, "restart")

        # Changing relay credentials on a relay mount -> also requires restart
        ice.last_started_config = {
            "config": {
                "icecast_config": {
                    "port": 7000,
                    "mounts": [
                        {
                            "mount_name": "/a.mp3",
                            "relay_enabled": True,
                            "relay_url": "http://remote:8000/src.mp3",
                            "relay_password": "old",
                        },
                    ],
                }
            }
        }
        ice.config = {
            "icecast_config": {
                "port": 7000,
                "mounts": [
                    {
                        "mount_name": "/a.mp3",
                        "relay_enabled": True,
                        "relay_url": "http://remote:8000/src.mp3",
                        "relay_password": "new",
                    },
                ],
            }
        }
        self.assertEqual(ice.pending_change_mode, "restart")

        # Legacy snapshot drift: software_build_id populated on start_process vs omitted on form save,
        # plus volatile has_status_json / equivalent bind_address ('0.0.0.0' vs None) must NOT trigger restart!
        mtx_equiv = Service(
            id=12,
            name="MediaMTX Legacy Snapshot",
            service_type="mediamtx_hub",
            status="running",
            config={"ffmpeg_build_id": 5, "mediamtx_config": {"bind_address": "0.0.0.0", "rtsp_port": 8554}},
            last_started_config={
                "config": {"software_build_id": 5, "ffmpeg_build_id": 5, "mediamtx_config": {"rtsp_port": 8554}}
            },
        )
        self.assertFalse(mtx_equiv.pending_changes)
        self.assertEqual(mtx_equiv.pending_change_mode, "none")

        ice_equiv = Service(
            id=13,
            name="Icecast Legacy Snapshot",
            service_type="icecast_server",
            status="running",
            config={
                "ffmpeg_build_id": 6,
                "icecast_config": {"port": 7000, "bind_address": "0.0.0.0", "mounts": [{"mount_name": "/a.mp3"}]},
            },
            last_started_config={
                "config": {
                    "software_build_id": 6,
                    "ffmpeg_build_id": 6,
                    "icecast_config": {"port": 7000, "has_status_json": True, "mounts": [{"mount_name": "/a.mp3"}]},
                }
            },
        )
        self.assertFalse(ice_equiv.pending_changes)
        self.assertEqual(ice_equiv.pending_change_mode, "none")

    def test_mediamtx_atomic_reload_in_place_updates_yaml_and_clears_pending(self):
        yaml_path = os.path.join(self.test_dir, "mediamtx.yml")
        with self.SessionLocal() as db:
            svc = Service(
                id=20,
                name="MediaMTX Live",
                service_type="mediamtx_hub",
                status="running",
                config={"mediamtx_config": {"rtsp_port": 8554, "paths": {"cam1": {"mode": "open"}}}},
                last_started_config={"config": {"mediamtx_config": {"rtsp_port": 8554, "paths": {"cam1": {"mode": "open"}}}}},
            )
            db.add(svc)
            db.commit()
            db.refresh(svc)

            self.pm._build_mediamtx_config_and_cmd(svc, "mediamtx", db, target_path=yaml_path)
            self.pm.ephemeral_configs[20] = yaml_path
            self.pm.processes[20] = SimpleNamespace(pid=424242, returncode=None)

            # Mutate paths in DB
            svc.config = {"mediamtx_config": {"rtsp_port": 8554, "paths": {"cam1": {"mode": "open"}, "cam2": {"mode": "open"}}}}
            db.commit()

        res = asyncio.run(self.pm.reload_process(20))
        self.assertEqual(res["status"], "reloaded")

        with open(yaml_path, "r", encoding="utf-8") as f:
            loaded = yaml.safe_load(f.read())
        self.assertIn("cam2", loaded["paths"])

        with self.SessionLocal() as db:
            refreshed = db.query(Service).get(20)
            self.assertFalse(refreshed.pending_changes)
            self.assertEqual(refreshed.pending_change_mode, "none")

    def test_icecast_reload_writes_xml_atomically_and_sends_sighup(self):
        xml_path = os.path.join(self.test_dir, "icecast.xml")
        with self.SessionLocal() as db:
            svc = Service(
                id=30,
                name="Icecast Live",
                service_type="icecast_server",
                status="running",
                config={"icecast_config": {"port": 7000, "mounts": [{"mount_name": "/main.mp3"}]}},
                last_started_config={"config": {"icecast_config": {"port": 7000, "mounts": [{"mount_name": "/main.mp3"}]}}},
            )
            db.add(svc)
            db.commit()
            db.refresh(svc)

            self.pm._build_icecast_config_and_cmd(svc, "icecast2", db, log_storage_path=self.test_dir, target_path=xml_path)
            self.pm.ephemeral_configs[30] = xml_path
            self.pm.processes[30] = SimpleNamespace(pid=515151, returncode=None)

            svc.config = {
                "icecast_config": {
                    "port": 7000,
                    "mounts": [{"mount_name": "/main.mp3"}, {"mount_name": "/studio2.mp3", "max_listeners": 50}],
                }
            }
            db.commit()

        with patch("core.process_manager.os.kill") as mock_kill:
            res = asyncio.run(self.pm.reload_process(30))
        mock_kill.assert_called_once_with(515151, signal.SIGHUP)
        self.assertEqual(res["status"], "reloaded")

        with open(xml_path, "r", encoding="utf-8") as f:
            xml_text = f.read()
        self.assertIn("/studio2.mp3", xml_text)

        with self.SessionLocal() as db:
            refreshed = db.query(Service).get(30)
            self.assertFalse(refreshed.pending_changes)

    def test_reload_rejects_unsupported_service_type(self):
        with self.SessionLocal() as db:
            svc = Service(id=40, name="PipeWire", service_type="pipewire_hub", status="running", config={})
            db.add(svc)
            db.commit()
            self.pm.processes[40] = SimpleNamespace(pid=616161, returncode=None)

        with self.assertRaises(ValueError):
            asyncio.run(self.pm.reload_process(40))

    def test_rbac_reload_requires_operate_permission(self):
        with self.SessionLocal() as db:
            svc = Service(id=50, name="Icecast Guarded", service_type="icecast_server", status="running", config={})
            db.add(svc)
            db.commit()

            op_ctx = AuthzContext(
                is_owner=False,
                scopes={"processes": {"default": "none", "services": {"50": "operate"}}},
            )
            mon_ctx = AuthzContext(
                is_owner=False,
                scopes={"processes": {"default": "none", "services": {"50": "monitor"}}},
            )
            req = SimpleNamespace(url=SimpleNamespace(path="/processes/50/reload"), method="POST")
            self.assertIsNone(authorize_http_request(req, op_ctx, db))
            self.assertIsNotNone(authorize_http_request(req, mon_ctx, db))

    def test_start_process_icecast_no_unbound_copy(self):
        with self.SessionLocal() as db:
            svc = Service(
                id=60,
                name="Icecast Relay Boot",
                service_type="icecast_server",
                status="stopped",
                config={
                    "log_storage_id": None,
                    "icecast_config": {
                        "port": 7000,
                        "mounts": [
                            {
                                "mount_name": "/remote.mp3",
                                "relay_enabled": True,
                                "relay_url": "http://10.0.0.3:7000/src.mp3",
                                "relay_username": "relay",
                                "relay_password": "secret",
                            }
                        ],
                    },
                },
            )
            db.add(svc)
            db.commit()

        async def _fake_exec(*args, **kwargs):
            return SimpleNamespace(
                pid=727272,
                returncode=None,
                stdout=None,
                stderr=None,
                stdin=None,
            )

        self.pm.get_process_log_storage_path = lambda **kwargs: self.test_dir
        try:
            with (
                patch("core.process_manager.shutil.which", side_effect=lambda name: "/usr/bin/icecast2" if name == "icecast2" else None),
                patch("core.process_manager.prepare_process_file_permissions"),
                patch("core.process_manager.asyncio.create_subprocess_exec", side_effect=_fake_exec),
                patch.object(self.pm, "_file_log_tailer", new_callable=AsyncMock),
                patch.object(self.pm, "_log_reader", new_callable=AsyncMock),
                patch.object(self.pm, "_watchdog", new_callable=AsyncMock),
            ):
                asyncio.run(self.pm.start_process(60))

            with self.SessionLocal() as db:
                refreshed = db.get(Service, 60)
                self.assertEqual(refreshed.status, "running", msg=f"start_process failed: {refreshed.last_error}")
                self.assertIsNone(refreshed.last_error)
                self.assertEqual(refreshed.pending_change_mode, "none")

            ephem_path = self.pm.ephemeral_configs.get(60)
            self.assertTrue(ephem_path and os.path.exists(ephem_path))
            with open(ephem_path, "r", encoding="utf-8") as f:
                xml_txt = f.read()
            self.assertIn("<relay>", xml_txt)
            self.assertIn("10.0.0.3", xml_txt)
        finally:
            ephem = self.pm.ephemeral_configs.pop(60, None)
            if ephem and os.path.exists(ephem):
                os.remove(ephem)

    def test_ffmpeg_signal_watchdog_pending_change_mode(self):
        base_cfg = {
            "input_config": {"has_video": True, "has_audio": True, "input1": {"type": "srt", "url": "srt://127.0.0.1:9000"}},
            "output_config": {"type": "udp", "url": "udp://127.0.0.1:5000"},
            "codec_config": {"vcodec": "libx264", "acodec": "aac"},
            "filter_config": {},
        }

        # Legacy snapshot without signal_watchdog vs disabled signal_watchdog -> no restart
        svc = Service(
            id=70,
            name="Watchdog Pending Check",
            service_type="ffmpeg_stream",
            status="running",
            config={
                **base_cfg,
                "signal_watchdog": {
                    "silence_enabled": False,
                    "black_enabled": False,
                    "freeze_enabled": False,
                    "reaction_mode": "alert_only",
                },
            },
            last_started_config={"config": {**base_cfg}},
        )
        self.assertFalse(svc.pending_changes)
        self.assertEqual(svc.pending_change_mode, "none")

        # Enabling any CLI filter detector -> requires restart
        for toggle_key in ("silence_enabled", "black_enabled", "freeze_enabled"):
            svc.config = {
                **base_cfg,
                "signal_watchdog": {toggle_key: True},
            }
            self.assertTrue(svc.pending_changes, msg=f"Expected pending_changes=True for {toggle_key}")
            self.assertEqual(svc.pending_change_mode, "restart", msg=f"Expected restart for {toggle_key}")

        # Disabling previously active black detector while freeze stays enabled -> requires restart
        svc.last_started_config = {
            "config": {
                **base_cfg,
                "signal_watchdog": {
                    "silence_enabled": False,
                    "black_enabled": True,
                    "black_duration": 5,
                    "black_picture_ratio": 0.98,
                    "black_threshold": 0.1,
                    "freeze_enabled": True,
                    "freeze_duration": 10,
                    "freeze_noise_db": -60,
                    "condition_logic": "or",
                    "recovery_delay": 15,
                    "reaction_mode": "alert_only",
                    "backup_service_id": None,
                },
            }
        }
        svc.config = {
            **base_cfg,
            "signal_watchdog": {
                "silence_enabled": False,
                "black_enabled": False,
                "black_duration": 5,
                "black_picture_ratio": 0.98,
                "black_threshold": 0.1,
                "freeze_enabled": True,
                "freeze_duration": 10,
                "freeze_noise_db": -60,
                "condition_logic": "or",
                "recovery_delay": 15,
                "reaction_mode": "alert_only",
                "backup_service_id": None,
            },
        }
        self.assertEqual(svc.pending_change_mode, "restart")

        # Changing active filter parameters -> requires restart
        started_all_active = {
            **base_cfg,
            "signal_watchdog": {
                "silence_enabled": True,
                "silence_threshold_db": -50,
                "silence_duration": 10,
                "black_enabled": True,
                "black_duration": 5,
                "black_picture_ratio": 0.98,
                "black_threshold": 0.1,
                "freeze_enabled": True,
                "freeze_duration": 10,
                "freeze_noise_db": -60,
                "condition_logic": "or",
                "recovery_delay": 15,
                "reaction_mode": "alert_only",
                "backup_service_id": None,
            },
        }
        svc.last_started_config = {"config": started_all_active}
        for key, new_val in (
            ("silence_threshold_db", -42),
            ("silence_duration", 20),
            ("black_duration", 8),
            ("black_picture_ratio", 0.92),
            ("black_threshold", 0.15),
            ("freeze_duration", 14),
            ("freeze_noise_db", -52),
        ):
            updated_sw = dict(started_all_active["signal_watchdog"])
            updated_sw[key] = new_val
            svc.config = {**base_cfg, "signal_watchdog": updated_sw}
            self.assertEqual(svc.pending_change_mode, "restart", msg=f"Expected restart when editing {key}")

        # Changing parameters of a disabled sensor -> no restart
        svc.last_started_config = {
            "config": {
                **base_cfg,
                "signal_watchdog": {
                    "silence_enabled": False,
                    "black_enabled": False,
                    "black_duration": 5,
                    "freeze_enabled": True,
                    "freeze_duration": 10,
                    "freeze_noise_db": -60,
                },
            }
        }
        svc.config = {
            **base_cfg,
            "signal_watchdog": {
                "silence_enabled": False,
                "black_enabled": False,
                "black_duration": 25,
                "freeze_enabled": True,
                "freeze_duration": 10,
                "freeze_noise_db": -60,
            },
        }
        self.assertEqual(svc.pending_change_mode, "none")

        # Live Python evaluator keys + numeric int/float & black_pic_th alias equivalence -> no restart
        svc.last_started_config = {
            "config": {
                **base_cfg,
                "signal_watchdog": {
                    "black_enabled": True,
                    "black_duration": 5,
                    "black_pic_th": 0.98,
                    "black_pix_th": 0.10,
                    "condition_logic": "or",
                    "recovery_delay": 15,
                    "reaction_mode": "alert_only",
                    "backup_service_id": None,
                },
            }
        }
        svc.config = {
            **base_cfg,
            "signal_watchdog": {
                "black_enabled": True,
                "black_duration": 5.0,
                "black_picture_ratio": 0.98,
                "black_threshold": 0.1,
                "condition_logic": "and",
                "recovery_delay": 30,
                "reaction_mode": "activate_backup",
                "backup_service_id": 99,
            },
        }
        self.assertFalse(svc.pending_changes)
        self.assertEqual(svc.pending_change_mode, "none")


if __name__ == "__main__":
    unittest.main()
