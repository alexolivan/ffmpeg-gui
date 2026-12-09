import asyncio
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from core.authz import AuthzContext, authorize_http_request
from core.process_manager import ConfirmSwitchRequiredError, ProcessManager
from database.db import Base, get_db


def _make_zmq_media_proc(proc_id=501, logic="or", enabled=True):
    proc = MagicMock()
    proc.id = proc_id
    proc.name = f"Broadcast {proc_id}"
    proc.service_type = "ffmpeg_stream"
    cfg = {
        "input_config": {
            "has_video": True,
            "has_audio": True,
            "input1": {"type": "decklink", "device": "81:696bd273:00000000", "format_code": "Hi50"},
        },
        "fallback_input": {
            "use_secondary_input": False,
            "input1": {"type": "file", "path": "/var/media/standby.mp4"},
        },
        "output_config": {"type": "rtmp", "host": "127.0.0.1", "port": "1935", "path": "live/out"},
        "codec_config": {"vcodec": "libx264", "acodec": "aac"},
        "signal_watchdog": {
            "enabled": enabled,
            "silence_enabled": True,
            "black_enabled": True,
            "black_duration": 5,
            "condition_logic": logic,
            "recovery_delay": 10,
            "reaction_mode": "switch_to_fallback",
        },
    }
    proc.config = cfg
    proc.input_config = cfg["input_config"]
    proc.output_config = cfg["output_config"]
    proc.codec_config = cfg["codec_config"]
    return proc


class TestSignalWatchdogZmqStateMachine(unittest.TestCase):
    def setUp(self):
        self.mock_session_factory = MagicMock()
        self.pm = ProcessManager(self.mock_session_factory)

    def test_auto_failover_and_failback_respects_or_and_logic(self):
        async def _run():
            proc_id = 501
            media_proc = _make_zmq_media_proc(proc_id, logic="or")
            session = MagicMock()
            session.query.return_value.get.return_value = media_proc
            proc_mock = MagicMock()
            proc_mock.pid = 999999
            proc_mock.returncode = 0
            self.pm.processes[proc_id] = proc_mock
            start_time = datetime.utcnow() - timedelta(seconds=60)

            with patch("core.zmq_controller.ZmqFilterController.switch_input") as sw_mock:
                sw_mock.return_value = {"ok": True, "latency_ms": 42.1}

                # 1. Alarm triggers -> switches to fallback
                self.pm._handle_log_msg(proc_id, "silence_start: 100.0", None)
                await self.pm._evaluate_signal_watchdog(proc_id, media_proc, None, 1234, start_time, session)
                st = self.pm.get_signal_watchdog_state_json(proc_id)
                self.assertEqual(st["state"], "alarm")
                self.assertEqual(st["active_input_slot"], "fallback")
                self.assertEqual(st["switch_reason"], "watchdog_alarm")
                self.assertIsNotNone(st["last_switch_at"])
                sw_mock.assert_called_once_with(proc_id, "fallback", True, True)

                # 2. Signal recovers + recovery_delay elapses -> automatic failback to primary
                sw_mock.reset_mock()
                self.pm._handle_log_msg(proc_id, "silence_end: 112.0 | silence_duration: 12.0", None)
                await self.pm._evaluate_signal_watchdog(proc_id, media_proc, None, 1234, start_time, session)
                self.assertEqual(self.pm.get_signal_watchdog_state(proc_id)["state"], "recovering")
                self.assertEqual(sw_mock.call_count, 0)

                self.pm.signal_watchdog_states[proc_id]["recovering_since"] = datetime.utcnow() - timedelta(seconds=15)
                await self.pm._evaluate_signal_watchdog(proc_id, media_proc, None, 1234, start_time, session)
                st_rec = self.pm.get_signal_watchdog_state(proc_id)
                self.assertEqual(st_rec["state"], "normal")
                self.assertEqual(st_rec["active_input_slot"], "primary")
                self.assertEqual(st_rec["switch_reason"], "normal")
                sw_mock.assert_called_once_with(proc_id, "primary", True, True)

                # 3. AND mode: only silence does not trip; black + silence trips and recovers cleanly
                sw_mock.reset_mock()
                media_proc.config["signal_watchdog"]["condition_logic"] = "and"
                self.pm._handle_log_msg(proc_id, "silence_start: 200.0", None)
                await self.pm._evaluate_signal_watchdog(proc_id, media_proc, None, 1234, start_time, session)
                self.assertEqual(self.pm.get_signal_watchdog_state(proc_id)["active_input_slot"], "primary")
                self.assertEqual(sw_mock.call_count, 0)

                self.pm.signal_watchdog_states[proc_id]["black_since"] = datetime.utcnow() - timedelta(seconds=8)
                await self.pm._evaluate_signal_watchdog(proc_id, media_proc, None, 1234, start_time, session)
                self.assertEqual(self.pm.get_signal_watchdog_state(proc_id)["active_input_slot"], "fallback")
                sw_mock.assert_called_once_with(proc_id, "fallback", True, True)

        asyncio.run(_run())

    def test_manual_override_blocks_autofailback_and_primary_confirm_prevents_bounce(self):
        async def _run():
            proc_id = 502
            media_proc = _make_zmq_media_proc(proc_id, logic="or")
            session = MagicMock()
            session.query.return_value.get.return_value = media_proc
            proc_mock = MagicMock()
            proc_mock.pid = 999999
            proc_mock.returncode = 0
            self.pm.processes[proc_id] = proc_mock
            start_time = datetime.utcnow() - timedelta(seconds=60)

            with patch("core.zmq_controller.ZmqFilterController.switch_input") as sw_mock:
                sw_mock.return_value = {"ok": True, "latency_ms": 30.0}

                # Manual force fallback
                res = await self.pm.switch_service_input(
                    proc_id, "fallback", reason="manual_override", db_session=session
                )
                self.assertEqual(res["active_input_slot"], "fallback")
                self.assertEqual(res["switch_reason"], "manual_override")

                # Primary trips alarm then clears -> manual_override MUST stay on fallback
                self.pm._handle_log_msg(proc_id, "silence_start: 10", None)
                await self.pm._evaluate_signal_watchdog(proc_id, media_proc, None, 1234, start_time, session)
                self.pm._handle_log_msg(proc_id, "silence_end: 20 | silence_duration: 10", None)
                await self.pm._evaluate_signal_watchdog(proc_id, media_proc, None, 1234, start_time, session)
                self.pm.signal_watchdog_states[proc_id]["recovering_since"] = datetime.utcnow() - timedelta(seconds=15)
                await self.pm._evaluate_signal_watchdog(proc_id, media_proc, None, 1234, start_time, session)

                st = self.pm.get_signal_watchdog_state(proc_id)
                self.assertEqual(st["active_input_slot"], "fallback")
                self.assertEqual(st["switch_reason"], "manual_override")
                # ZMQ switch called only once (the manual switch to fallback)
                self.assertEqual(sw_mock.call_count, 1)

                # Primary enters alarm again -> manual return without confirmation raises ConfirmSwitchRequiredError
                self.pm._handle_log_msg(proc_id, "silence_start: 50", None)
                await self.pm._evaluate_signal_watchdog(proc_id, media_proc, None, 1234, start_time, session)
                with self.assertRaises(ConfirmSwitchRequiredError):
                    await self.pm.switch_service_input(
                        proc_id, "primary", reason="manual_override", confirm_while_alarm=False, db_session=session
                    )

                # Confirmed return sets manual_primary_ack and blocks auto bounce while alarm stays active
                res2 = await self.pm.switch_service_input(
                    proc_id, "primary", reason="manual_override", confirm_while_alarm=True, db_session=session
                )
                self.assertEqual(res2["active_input_slot"], "primary")
                self.assertEqual(res2["switch_reason"], "normal")
                self.assertTrue(self.pm.get_signal_watchdog_state(proc_id)["manual_primary_ack"])

                sw_mock.reset_mock()
                await self.pm._evaluate_signal_watchdog(proc_id, media_proc, None, 1234, start_time, session)
                self.assertEqual(self.pm.get_signal_watchdog_state(proc_id)["active_input_slot"], "primary")
                self.assertEqual(sw_mock.call_count, 0)

                # Recovery clears manual_primary_ack, so subsequent alarm CAN auto-switch again
                self.pm._handle_log_msg(proc_id, "silence_end: 60 | silence_duration: 10", None)
                await self.pm._evaluate_signal_watchdog(proc_id, media_proc, None, 1234, start_time, session)
                self.pm.signal_watchdog_states[proc_id]["recovering_since"] = datetime.utcnow() - timedelta(seconds=15)
                await self.pm._evaluate_signal_watchdog(proc_id, media_proc, None, 1234, start_time, session)
                self.assertFalse(self.pm.get_signal_watchdog_state(proc_id)["manual_primary_ack"])

                self.pm._handle_log_msg(proc_id, "silence_start: 80", None)
                await self.pm._evaluate_signal_watchdog(proc_id, media_proc, None, 1234, start_time, session)
                self.assertEqual(self.pm.get_signal_watchdog_state(proc_id)["active_input_slot"], "fallback")

        asyncio.run(_run())

    def test_zmq_ipc_failure_preserves_state_and_stop_cleans_socket(self):
        async def _run():
            proc_id = 503
            media_proc = _make_zmq_media_proc(proc_id)
            session = MagicMock()
            session.query.return_value.get.return_value = media_proc
            proc_mock = MagicMock()
            proc_mock.pid = 999999
            proc_mock.returncode = 0
            self.pm.processes[proc_id] = proc_mock

            with patch("core.zmq_controller.ZmqFilterController.switch_input", side_effect=RuntimeError("ZMQ timeout")):
                with self.assertRaises(RuntimeError):
                    await self.pm.switch_service_input(proc_id, "fallback", reason="manual_override", db_session=session)
                st = self.pm.get_signal_watchdog_state(proc_id)
                self.assertEqual(st["active_input_slot"], "primary")
                self.assertEqual(st["switch_reason"], "normal")

            with patch("core.zmq_controller.cleanup_zmq_socket") as cleanup_mock:
                await self.pm.stop_process(proc_id, graceful=False)
                cleanup_mock.assert_called_once_with(proc_id)
                self.assertNotIn(proc_id, self.pm.signal_watchdog_states)

        asyncio.run(_run())

    def test_rbac_and_http_handler_error_mapping_and_audit(self):
        # RBAC check
        db = MagicMock()
        ctx_mon = AuthzContext(is_owner=False, scopes={"processes": {"default": "monitor"}})
        ctx_op = AuthzContext(is_owner=False, scopes={"processes": {"default": "operate"}})

        for path in ("/processes/42/switch-input", "/api/services/42/switch-input"):
            mock_req = MagicMock()
            mock_req.method = "POST"
            mock_req.url.path = path
            denied = authorize_http_request(mock_req, ctx_mon, db)
            self.assertIsNotNone(denied)
            self.assertIn("operate", denied)
            self.assertIsNone(authorize_http_request(mock_req, ctx_op, db))

        # Handler error mapping + audit
        import main as app_main

        async def _run():
            req = MagicMock()
            db = MagicMock()
            svc = _make_zmq_media_proc(601)
            db.query.return_value.get.return_value = svc
            payload = app_main.SwitchInputRequest(target="fallback", confirm_while_alarm=False)

            with patch.object(app_main.process_manager, "switch_service_input", side_effect=ConfirmSwitchRequiredError(["silence"])):
                with self.assertRaises(HTTPException) as ctx409:
                    await app_main._handle_switch_input(601, payload, req, db)
                self.assertEqual(ctx409.exception.status_code, 409)
                self.assertTrue(ctx409.exception.detail["requires_confirmation"])

            with patch.object(app_main.process_manager, "switch_service_input", side_effect=FileNotFoundError("no sock")):
                with self.assertRaises(HTTPException) as ctx502:
                    await app_main._handle_switch_input(601, payload, req, db)
                self.assertEqual(ctx502.exception.status_code, 502)

            with patch.object(
                app_main.process_manager,
                "switch_service_input",
                return_value={"status": "switched", "active_input_slot": "fallback", "switch_reason": "manual_override", "latency_ms": 55.2},
            ), patch.object(app_main, "audit_service_action") as audit_mock:
                res = await app_main._handle_switch_input(601, payload, req, db)
                self.assertEqual(res["active_input_slot"], "fallback")
                audit_mock.assert_called_once()
                self.assertEqual(audit_mock.call_args[0][0], "SERVICE_SWITCH_INPUT")

        asyncio.run(_run())

    def test_http_create_and_update_alsa_lavfi_fallback_persistence_and_clear(self):
        import main as app_main

        engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
        Base.metadata.create_all(bind=engine)

        def override_get_db():
            db = TestingSessionLocal()
            try:
                yield db
            finally:
                db.close()

        app_main.app.dependency_overrides[get_db] = override_get_db
        try:
            client = TestClient(app_main.app)
            base_payload = {
                "name": "ALSA ZMQ Tone Test",
                "service_type": "ffmpeg_stream",
                "input_config": {
                    "has_video": False,
                    "has_audio": True,
                    "use_secondary_input": False,
                    "input1": {"type": "alsa", "device": "hw:1,0,0"},
                },
                "output_config": {
                    "type": "srt",
                    "host": "127.0.0.1",
                    "port": "9101",
                    "mode": "listener",
                },
                "codec_config": {"acodec": "libopus", "audio_params": {"bitrate": "128k"}},
                "filter_config": {},
                "signal_watchdog": {
                    "enabled": True,
                    "silence_enabled": True,
                    "silence_threshold_db": -50,
                    "silence_duration": 5,
                    "condition_logic": "or",
                    "recovery_delay": 10,
                    "reaction_mode": "alert_only",
                },
            }

            with patch("core.authz.AuthzContext.from_request", return_value=AuthzContext.owner()), \
                 patch("core.zmq_controller.is_pyzmq_available", return_value=True), \
                 patch("core.zmq_controller.probe_ffmpeg_zmq_support", return_value={"supported": True, "filters": ["zmq", "azmq", "streamselect"]}):
                res_create = client.post("/processes", json=base_payload)
                self.assertEqual(res_create.status_code, 200, res_create.text)
                created = res_create.json()
                proc_id = created["id"]

                # Enable switch_to_fallback + 1kHz sine lavfi_audio fallback via PUT /processes/{id}
                fb_payload = {
                    **base_payload,
                    "signal_watchdog": {
                        **base_payload["signal_watchdog"],
                        "reaction_mode": "switch_to_fallback",
                    },
                    "fallback_input": {
                        "use_secondary_input": False,
                        "input1": {"type": "lavfi_audio", "pattern": "sine=f=1000:r=48000"},
                    },
                }
                res_put = client.put(f"/processes/{proc_id}", json=fb_payload)
                self.assertEqual(res_put.status_code, 200, res_put.text)
                updated = res_put.json()
                self.assertEqual(
                    updated["config"]["fallback_input"]["input1"]["type"],
                    "lavfi_audio",
                )
                self.assertEqual(
                    updated["config"]["fallback_input"]["input1"]["pattern"],
                    "sine=f=1000:r=48000",
                )

                # Clear fallback_input explicitly when switching away from switch_to_fallback
                clear_payload = {
                    **base_payload,
                    "signal_watchdog": {
                        **base_payload["signal_watchdog"],
                        "reaction_mode": "alert_only",
                    },
                    "fallback_input": None,
                }
                res_clear = client.put(f"/processes/{proc_id}", json=clear_payload)
                self.assertEqual(res_clear.status_code, 200, res_clear.text)
                cleared = res_clear.json()
                self.assertNotIn("fallback_input", cleared.get("config") or {})
        finally:
            app_main.app.dependency_overrides.pop(get_db, None)
