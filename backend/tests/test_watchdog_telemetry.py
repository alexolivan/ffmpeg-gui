import datetime
import json
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

import main
from core.process_manager import ProcessManager
from core.watchdog_telemetry import (
    FLAPPING_THRESHOLD,
    FLAPPING_WINDOW_SECONDS,
    SIGNAL_RESTART_BACKOFF_STEPS,
    WatchdogTelemetryTracker,
)
from database.db import SessionLocal, init_db
from database.models import Service


class TestWatchdogTelemetryTrackerUnit(unittest.TestCase):
    def setUp(self):
        self.tracker = WatchdogTelemetryTracker()

    def test_per_sensor_counters_and_reset(self):
        t0 = 1_700_000_000.0
        self.tracker.record_process_restart(1, now_ts=t0)
        self.tracker.record_signal_trip(1, ["silence"], "restart_self", restarted=True, now_ts=t0 + 20)
        self.tracker.record_signal_trip(1, ["black", "freeze"], "alert_only", restarted=False, now_ts=t0 + 40)

        snap = self.tracker.get_snapshot(1, now_ts=t0 + 40)
        self.assertEqual(snap["counters"], {"process": 1, "silence": 1, "black": 1, "freeze": 1})
        self.assertEqual(snap["total_trips"], 4)
        self.assertEqual(snap["recent_restarts"], 2)
        self.assertFalse(snap["is_flapping"])
        self.assertEqual(snap["last_trip"]["sensors"], ["black", "freeze"])
        self.assertEqual(snap["last_trip"]["reaction"], "alert_only")

        zeroed = self.tracker.reset(1)
        self.assertEqual(zeroed["counters"], {"process": 0, "silence": 0, "black": 0, "freeze": 0})
        self.assertEqual(zeroed["total_trips"], 0)
        self.assertFalse(zeroed["is_flapping"])
        self.assertIsNone(zeroed["last_trip"])

    def test_sliding_window_flapping_prunes_old_restarts_but_keeps_counters(self):
        t0 = 1_700_000_000.0
        # Two restarts -> below FLAPPING_THRESHOLD (3)
        self.tracker.record_process_restart(7, now_ts=t0)
        self.tracker.record_process_restart(7, now_ts=t0 + 30)
        snap2 = self.tracker.get_snapshot(7, now_ts=t0 + 35)
        self.assertEqual(snap2["recent_restarts"], 2)
        self.assertFalse(snap2["is_flapping"])

        # Third restart within 10 minutes -> FLAPPING!
        self.tracker.record_signal_trip(7, ["silence"], "restart_self", restarted=True, now_ts=t0 + 60)
        snap3 = self.tracker.get_snapshot(7, now_ts=t0 + 65)
        self.assertEqual(snap3["recent_restarts"], FLAPPING_THRESHOLD)
        self.assertTrue(snap3["is_flapping"])

        # After sliding window elapses for old events, is_flapping clears while session counters stay
        after_window = t0 + FLAPPING_WINDOW_SECONDS + 70
        snap_expired = self.tracker.get_snapshot(7, now_ts=after_window)
        self.assertEqual(snap_expired["recent_restarts"], 0)
        self.assertFalse(snap_expired["is_flapping"])
        self.assertEqual(snap_expired["total_trips"], 3)

    def test_signal_restart_progressive_backoff_and_healthy_reset(self):
        t0 = 1_700_000_000.0
        # First signal restart allowed immediately (0s delay)
        allowed, wait = self.tracker.can_trigger_signal_restart(9, now_ts=t0)
        self.assertTrue(allowed)
        self.assertEqual(wait, 0)

        # Verify steps: 15s -> 30s -> 60s -> 120s
        cursor = t0
        for expected_step in SIGNAL_RESTART_BACKOFF_STEPS:
            self.tracker.record_signal_trip(9, ["silence"], "restart_self", restarted=True, now_ts=cursor)
            allowed_early, wait_early = self.tracker.can_trigger_signal_restart(9, now_ts=cursor + 1)
            self.assertFalse(allowed_early)
            self.assertEqual(wait_early, expected_step - 1)
            cursor += expected_step
            allowed_ready, wait_ready = self.tracker.can_trigger_signal_restart(9, now_ts=cursor)
            self.assertTrue(allowed_ready)
            self.assertEqual(wait_ready, 0)

        # Healthy recovery resets backoff delay without clearing total counters
        self.tracker.record_signal_trip(9, ["silence"], "restart_self", restarted=True, now_ts=cursor)
        self.assertFalse(self.tracker.can_trigger_signal_restart(9, now_ts=cursor + 5)[0])
        self.tracker.mark_signal_healthy(9, now_ts=cursor + 10)
        self.assertTrue(self.tracker.can_trigger_signal_restart(9, now_ts=cursor + 11)[0])
        snap = self.tracker.get_snapshot(9, now_ts=cursor + 11)
        self.assertEqual(snap["counters"]["silence"], 5)
        self.assertEqual(snap["consecutive_signal_restarts"], 0)


class TestWatchdogTelemetryIntegration(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        init_db()
        self.db = SessionLocal()
        self.svc = Service(
            name="Watchdog Telemetry Test Svc",
            service_type="ffmpeg_stream",
            status="stopped",
            config={
                "input_config": {"has_video": True, "has_audio": True},
                "output_config": {"type": "srt", "host": "127.0.0.1", "port": 9999},
                "codec_config": {"vcodec": "libx264", "acodec": "aac"},
                "signal_watchdog": {
                    "silence_enabled": True,
                    "silence_duration": 5,
                    "condition_logic": "or",
                    "recovery_delay": 10,
                    "reaction_mode": "restart_self",
                },
            },
        )
        self.db.add(self.svc)
        self.db.commit()
        self.db.refresh(self.svc)
        self.pm = ProcessManager(SessionLocal)

    async def asyncTearDown(self):
        self.db.query(Service).filter(Service.id == self.svc.id).delete(synchronize_session=False)
        self.db.commit()
        self.db.close()

    async def test_counters_survive_is_restart_true_and_clear_on_manual_stop_start(self):
        sid = self.svc.id
        self.pm.watchdog_telemetry.record_process_restart(sid)
        self.pm.watchdog_telemetry.record_signal_trip(sid, ["silence"], "restart_self", restarted=True)
        self.assertEqual(self.pm.get_watchdog_telemetry(sid)["total_trips"], 2)

        # stop_process(..., is_restart=True) preserves counters
        await self.pm.stop_process(sid, graceful=False, is_restart=True)
        self.assertEqual(self.pm.get_watchdog_telemetry(sid)["total_trips"], 2)

        # start_process(..., is_restart=True) preserves counters
        mock_proc = MagicMock()
        mock_proc.pid = 888881
        mock_proc.returncode = None
        mock_proc.stdout = MagicMock()
        mock_proc.stdout.read = AsyncMock(return_value=b"")
        with patch("core.process_manager.cleanup_rogue_processes"), \
             patch("core.process_manager.prepare_process_file_permissions"), \
             patch.object(self.pm, "_build_ffmpeg_cmd", return_value=["ffmpeg", "-version"]), \
             patch.object(self.pm, "_validate_paths"), \
             patch.object(self.pm, "_resolve_config_paths"), \
             patch.object(self.pm, "start_dependencies", new_callable=AsyncMock), \
             patch("core.resource_lock_manager.resource_lock_manager.acquire_lock", return_value=(True, None, None)), \
             patch("asyncio.create_subprocess_exec", new_callable=AsyncMock, return_value=mock_proc), \
             patch("asyncio.create_task", return_value=MagicMock()), \
             patch("asyncio.sleep", new_callable=AsyncMock):
            await self.pm.start_process(sid, is_restart=True)
            self.assertEqual(self.pm.get_watchdog_telemetry(sid)["total_trips"], 2)

            # Manual stop (is_restart=False) resets counters
            await self.pm.stop_process(sid, graceful=False, is_restart=False, stop_origin="manual")
            self.assertEqual(self.pm.get_watchdog_telemetry(sid)["total_trips"], 0)

            # Re-populate then manual start (is_restart=False) resets counters
            self.pm.watchdog_telemetry.record_process_restart(sid)
            self.assertEqual(self.pm.get_watchdog_telemetry(sid)["total_trips"], 1)
            await self.pm.start_process(sid, is_restart=False)
            self.assertEqual(self.pm.get_watchdog_telemetry(sid)["total_trips"], 0)

    async def test_signal_watchdog_restart_self_backoff_and_no_double_count(self):
        sid = self.svc.id
        media_proc = self.db.get(Service, sid)
        start_time = datetime.datetime.utcnow() - datetime.timedelta(seconds=30)

        with patch.object(self.pm, "_trigger_signal_self_restart") as mock_restart:
            # 1st silence trip triggers restart immediately and increments silence counter to 1
            self.pm.signal_watchdog_states[sid] = {
                "state": "normal",
                "silence": True,
                "black": False,
                "freeze": False,
                "black_since": None,
                "recovering_since": None,
                "alarm_since": None,
                "tripped_sensors": [],
                "active_backup_id": None,
            }
            await self.pm._evaluate_signal_watchdog(sid, media_proc, None, 1234, start_time, self.db)
            self.assertEqual(mock_restart.call_count, 1)
            self.assertEqual(self.pm.get_watchdog_telemetry(sid)["counters"]["silence"], 1)

            # Simulate restart having completed 3s later with silence STILL active -> alarm persists, restart suppressed by 15s backoff
            self.pm.signal_watchdog_states[sid] = {
                "state": "normal",
                "silence": True,
                "black": False,
                "freeze": False,
                "black_since": None,
                "recovering_since": None,
                "alarm_since": None,
                "tripped_sensors": [],
                "active_backup_id": None,
            }
            await self.pm._evaluate_signal_watchdog(sid, media_proc, None, 1235, start_time, self.db)
            self.assertEqual(mock_restart.call_count, 1)
            self.assertEqual(self.pm.get_signal_watchdog_state(sid)["state"], "alarm")
            self.assertEqual(self.pm.get_watchdog_telemetry(sid)["counters"]["silence"], 2)
            self.assertEqual(self.pm.get_watchdog_telemetry(sid)["last_trip"]["reaction"], "restart_cooldown")

            # Fast-forward past 15s backoff while still in alarm -> delayed restart fires ONCE without double-counting sensor
            self.pm.watchdog_telemetry._states[sid]["last_signal_restart_at"] -= 20.0
            await self.pm._evaluate_signal_watchdog(sid, media_proc, None, 1235, start_time, self.db)
            self.assertEqual(mock_restart.call_count, 2)
            self.assertEqual(self.pm.get_watchdog_telemetry(sid)["counters"]["silence"], 2)
            self.assertEqual(self.pm.get_watchdog_telemetry(sid)["last_trip"]["reaction"], "restart_self")

    def test_signal_watchdog_state_json_is_strictly_serializable(self):
        sid = self.svc.id
        now = datetime.datetime.utcnow()
        self.pm.signal_watchdog_states[sid] = {
            "state": "alarm",
            "silence": True,
            "black": True,
            "freeze": False,
            "black_since": now,
            "recovering_since": now,
            "alarm_since": now,
            "tripped_sensors": ["silence", "black"],
            "active_backup_id": None,
        }
        payload = self.pm.get_signal_watchdog_state_json(sid)
        encoded = json.dumps(payload)
        decoded = json.loads(encoded)
        self.assertTrue(decoded["alarm_since"].endswith("Z"))
        self.assertTrue(decoded["black_since"].endswith("Z"))

    def test_watchdog_reset_api_endpoints(self):
        sid = self.svc.id
        main.process_manager.watchdog_telemetry.record_process_restart(sid)
        self.assertEqual(main.process_manager.get_watchdog_telemetry(sid)["total_trips"], 1)

        client = TestClient(main.app)
        resp = client.post(f"/processes/{sid}/watchdog-reset")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["status"], "reset")
        self.assertEqual(data["watchdog_telemetry"]["total_trips"], 0)
        self.assertEqual(main.process_manager.get_watchdog_telemetry(sid)["total_trips"], 0)

        main.process_manager.watchdog_telemetry.record_signal_trip(sid, ["black"], "alert_only", restarted=False)
        resp2 = client.post(f"/api/services/{sid}/watchdog-reset")
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(resp2.json()["watchdog_telemetry"]["total_trips"], 0)

        resp_missing = client.post("/processes/9999999/watchdog-reset")
        self.assertEqual(resp_missing.status_code, 404)
