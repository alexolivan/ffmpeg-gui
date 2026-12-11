import datetime
import os
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

import main
from core.process_manager import ProcessManager
from core.schedule_reconciler import (
    clear_boot_reconciled_marker,
    consume_warm_reload_marker,
    evaluate_boot_schedule_window,
    is_boot_reconciled,
    mark_boot_reconciled,
    preview_schedule_window,
    reconcile_boot_schedules,
    write_warm_reload_marker,
)
from database.db import SessionLocal, init_db
from database.models import ScheduledTask, Service


def _make_task(
    task_id: int,
    name: str,
    action: str,
    service_ids,
    cron_expr: str,
    reconcile_on_boot: bool = False,
    is_active: bool = True,
    schedule_type: str = "recurring",
    stagger_delay_seconds: int = 0,
):
    return SimpleNamespace(
        id=task_id,
        name=name,
        command="system://service_restart",
        is_active=is_active,
        schedule_type=schedule_type,
        schedule_cron=cron_expr,
        input_config={
            "type": "service_restart",
            "action": action,
            "target_mode": "selected",
            "service_ids": list(service_ids),
            "stagger_delay_seconds": stagger_delay_seconds,
            "reconcile_on_boot": reconcile_on_boot,
        },
    )


def _make_service(service_id: int, name: str, status: str = "stopped", last_manual_stop_at: str = None):
    cfg = {}
    if last_manual_stop_at is not None:
        cfg["last_manual_stop_at"] = last_manual_stop_at
    return SimpleNamespace(
        id=service_id,
        name=name,
        status=status,
        config=cfg,
    )


class TestScheduleReconcilerUnit(unittest.TestCase):
    def setUp(self):
        self.madrid = ZoneInfo("Europe/Madrid")
        self.tasks = [
            _make_task(1, "Start IBGR", "start", [17, 15], "0 8 * * 1-5", reconcile_on_boot=True),
            _make_task(2, "Stop IBGR", "stop", [15, 17], "0 19 * * 1-5"),
        ]
        self.services = {
            15: _make_service(15, "Decode IBGR"),
            17: _make_service(17, "Record IBGR"),
        }

    def test_reboot_mid_window_starts_in_exact_order(self):
        # Tue 2026-12-01 14:30 CET = 13:30 UTC (inside 08:00-19:00 window)
        boot_utc = datetime.datetime(2026, 12, 1, 13, 30, 0)
        decisions = evaluate_boot_schedule_window(
            self.tasks, self.services, now_utc=boot_utc, tz=self.madrid
        )
        self.assertEqual([d["service_id"] for d in decisions], [17, 15])
        self.assertTrue(all(d["should_start"] for d in decisions))
        self.assertTrue(all(d["reason"] == "inside_schedule_window" for d in decisions))

    def test_reboot_outside_window_evening_and_weekend_stays_stopped(self):
        # Tue 2026-12-01 21:00 CET = 20:00 UTC (after 19:00 stop)
        evening_utc = datetime.datetime(2026, 12, 1, 20, 0, 0)
        evening_decisions = evaluate_boot_schedule_window(
            self.tasks, self.services, now_utc=evening_utc, tz=self.madrid
        )
        self.assertTrue(all(not d["should_start"] for d in evening_decisions))
        self.assertTrue(all(d["reason"] == "outside_schedule_window" for d in evening_decisions))

        # Sat 2026-12-05 10:00 CET = 09:00 UTC (last event was Fri 19:00 stop)
        saturday_utc = datetime.datetime(2026, 12, 5, 9, 0, 0)
        sat_decisions = evaluate_boot_schedule_window(
            self.tasks, self.services, now_utc=saturday_utc, tz=self.madrid
        )
        self.assertTrue(all(not d["should_start"] for d in sat_decisions))
        self.assertTrue(all(d["reason"] == "outside_schedule_window" for d in sat_decisions))

    def test_manual_stop_inside_window_is_respected(self):
        # Window started Tue 08:00 CET (07:00 UTC); operator stopped #17 manually at 11:00 CET (10:00 UTC)
        services = {
            15: _make_service(15, "Decode IBGR"),
            17: _make_service(17, "Record IBGR", last_manual_stop_at="2026-12-01T10:00:00Z"),
        }
        boot_utc = datetime.datetime(2026, 12, 1, 13, 30, 0)
        decisions = {
            d["service_id"]: d
            for d in evaluate_boot_schedule_window(self.tasks, services, now_utc=boot_utc, tz=self.madrid)
        }
        self.assertFalse(decisions[17]["should_start"])
        self.assertEqual(decisions[17]["reason"], "manual_stop_in_window")
        self.assertTrue(decisions[15]["should_start"])

    def test_manual_stop_from_previous_day_resets_at_new_window(self):
        # Stopped Monday 11:00 CET (10:00 UTC); Tuesday 08:00 CET opens a fresh window -> Tuesday 14:30 boot starts
        services = {
            15: _make_service(15, "Decode IBGR"),
            17: _make_service(17, "Record IBGR", last_manual_stop_at="2026-11-30T10:00:00Z"),
        }
        boot_utc = datetime.datetime(2026, 12, 1, 13, 30, 0)
        decisions = evaluate_boot_schedule_window(
            self.tasks, services, now_utc=boot_utc, tz=self.madrid
        )
        self.assertTrue(all(d["should_start"] for d in decisions))

    def test_skips_already_active_and_ignores_reconcile_false(self):
        tasks = [
            _make_task(1, "Start IBGR", "start", [17, 15], "0 8 * * 1-5", reconcile_on_boot=True),
            _make_task(2, "Start Non-Reconcile", "start", [18], "0 8 * * 1-5", reconcile_on_boot=False),
            _make_task(3, "Stop IBGR", "stop", [15, 17], "0 19 * * 1-5"),
        ]
        services = {
            15: _make_service(15, "Decode IBGR", status="running"),
            17: _make_service(17, "Record IBGR", status="stopped"),
            18: _make_service(18, "Other", status="stopped"),
        }
        boot_utc = datetime.datetime(2026, 12, 1, 13, 30, 0)
        decisions = {
            d["service_id"]: d
            for d in evaluate_boot_schedule_window(tasks, services, active_service_ids={15}, now_utc=boot_utc, tz=self.madrid)
        }
        self.assertNotIn(18, decisions)
        self.assertFalse(decisions[15]["should_start"])
        self.assertEqual(decisions[15]["reason"], "already_active")
        self.assertTrue(decisions[17]["should_start"])

    def test_multiple_windows_per_day_pick_latest_event(self):
        # Morning 08:00-12:00, Afternoon 15:00-19:00 Mon-Fri
        tasks = [
            _make_task(1, "Start Morning", "start", [17], "0 8 * * 1-5", reconcile_on_boot=True),
            _make_task(2, "Stop Midday", "stop", [17], "0 12 * * 1-5"),
            _make_task(3, "Start Afternoon", "start", [17], "0 15 * * 1-5", reconcile_on_boot=True),
            _make_task(4, "Stop Night", "stop", [17], "0 19 * * 1-5"),
        ]
        # 13:30 CET (12:30 UTC): latest event = Stop Midday 12:00 -> outside window
        lunch_utc = datetime.datetime(2026, 12, 1, 12, 30, 0)
        d_lunch = evaluate_boot_schedule_window(tasks, {17: self.services[17]}, now_utc=lunch_utc, tz=self.madrid)
        self.assertFalse(d_lunch[0]["should_start"])
        self.assertEqual(d_lunch[0]["reason"], "outside_schedule_window")

        # 16:30 CET (15:30 UTC): latest event = Start Afternoon 15:00 -> inside window
        aft_utc = datetime.datetime(2026, 12, 1, 15, 30, 0)
        d_aft = evaluate_boot_schedule_window(tasks, {17: self.services[17]}, now_utc=aft_utc, tz=self.madrid)
        self.assertTrue(d_aft[0]["should_start"])
        self.assertEqual(d_aft[0]["start_task_id"], 3)

    def test_warm_reload_marker_fresh_vs_expired(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            marker_path = os.path.join(tmpdir, "warm_reload.flag")
            write_warm_reload_marker(marker_path)
            self.assertTrue(os.path.exists(marker_path))
            self.assertTrue(consume_warm_reload_marker(marker_path, max_age_seconds=120))
            self.assertFalse(os.path.exists(marker_path))
            self.assertFalse(consume_warm_reload_marker(marker_path, max_age_seconds=120))

            # Expired marker (> max_age_seconds) returns False and deletes stale file
            with open(marker_path, "w", encoding="utf-8") as fh:
                fh.write(f"{time.time() - 500:.6f}")
            self.assertFalse(consume_warm_reload_marker(marker_path, max_age_seconds=60))
            self.assertFalse(os.path.exists(marker_path))

    def test_preview_schedule_window_pairs_and_flags_unpaired(self):
        stop_tasks = [
            _make_task(2, "Stop IBGR", "stop", [17], "0 19 * * 1-5"),
        ]
        # Tue 14:30 CET (13:30 UTC)
        now_utc = datetime.datetime(2026, 12, 1, 13, 30, 0)
        preview = preview_schedule_window("0 8 * * 1-5", [17, 15], stop_tasks, now_utc=now_utc, tz=self.madrid)
        self.assertTrue(preview["valid"])
        self.assertTrue(preview["has_matching_stop_task"])
        self.assertEqual(len(preview["matched_stop_tasks"]), 1)
        self.assertEqual(preview["matched_stop_tasks"][0]["name"], "Stop IBGR")
        self.assertEqual(preview["unpaired_service_ids"], [15])
        self.assertTrue(preview["currently_in_window"])
        self.assertEqual(preview["tz_abbr"], "CET")


class TestScheduleReconcilerIntegration(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        init_db()
        self.db = SessionLocal()
        self.svc1 = Service(
            name="Reconcile Target 1",
            service_type="ffmpeg_stream",
            status="stopped",
            config={"input_config": {}, "output_config": {}},
        )
        self.svc2 = Service(
            name="Reconcile Target 2",
            service_type="ffmpeg_stream",
            status="stopped",
            config={"input_config": {}, "output_config": {}},
        )
        self.db.add_all([self.svc1, self.svc2])
        self.db.commit()
        self.db.refresh(self.svc1)
        self.db.refresh(self.svc2)

        self.start_task = ScheduledTask(
            name="Iniciador Test",
            command="system://service_restart",
            is_active=True,
            schedule_type="recurring",
            schedule_cron="0 8 * * 1-5",
            input_config={
                "type": "service_restart",
                "action": "start",
                "target_mode": "selected",
                "service_ids": [self.svc1.id, self.svc2.id],
                "stagger_delay_seconds": 0,
                "reconcile_on_boot": True,
            },
            output_config={},
            codec_config={},
        )
        self.stop_task = ScheduledTask(
            name="Detener Test",
            command="system://service_restart",
            is_active=True,
            schedule_type="recurring",
            schedule_cron="0 19 * * 1-5",
            input_config={
                "type": "service_restart",
                "action": "stop",
                "target_mode": "selected",
                "service_ids": [self.svc1.id, self.svc2.id],
                "stagger_delay_seconds": 0,
            },
            output_config={},
            codec_config={},
        )
        self.db.add_all([self.start_task, self.stop_task])
        self.db.commit()
        self.db.refresh(self.start_task)
        self.db.refresh(self.stop_task)

    async def asyncTearDown(self):
        self.db.query(ScheduledTask).filter(
            ScheduledTask.id.in_([self.start_task.id, self.stop_task.id])
        ).delete(synchronize_session=False)
        self.db.query(Service).filter(
            Service.id.in_([self.svc1.id, self.svc2.id])
        ).delete(synchronize_session=False)
        self.db.commit()
        self.db.close()

    async def test_manual_vs_system_stop_origin_and_start_clears_timestamp(self):
        pm = ProcessManager(SessionLocal)

        # Manual stop sets last_manual_stop_at
        await pm.stop_process(self.svc1.id, graceful=False, is_restart=False, stop_origin="manual")
        self.db.expire_all()
        s1 = self.db.get(Service, self.svc1.id)
        self.assertIn("last_manual_stop_at", s1.config)

        # System stop does NOT set last_manual_stop_at
        await pm.stop_process(self.svc2.id, graceful=False, is_restart=False, stop_origin="system")
        self.db.expire_all()
        s2 = self.db.get(Service, self.svc2.id)
        self.assertNotIn("last_manual_stop_at", s2.config or {})

        # Starting the manually stopped service clears last_manual_stop_at
        mock_proc = MagicMock()
        mock_proc.pid = 999999
        mock_proc.returncode = None
        mock_proc.stdout = MagicMock()
        mock_proc.stdout.read = AsyncMock(return_value=b"")
        with patch("core.process_manager.cleanup_rogue_processes"), \
             patch("core.process_manager.prepare_process_file_permissions"), \
             patch.object(pm, "_build_ffmpeg_cmd", return_value=["ffmpeg", "-version"]), \
             patch.object(pm, "_validate_paths"), \
             patch.object(pm, "_resolve_config_paths"), \
             patch.object(pm, "start_dependencies", new_callable=AsyncMock), \
             patch("core.resource_lock_manager.resource_lock_manager.acquire_lock", return_value=(True, None, None)), \
             patch("asyncio.create_subprocess_exec", new_callable=AsyncMock, return_value=mock_proc), \
             patch("asyncio.create_task", return_value=MagicMock()), \
             patch("asyncio.sleep", new_callable=AsyncMock):
            await pm.start_process(self.svc1.id, is_restart=False)

        self.db.expire_all()
        s1_after = self.db.get(Service, self.svc1.id)
        self.assertEqual(s1_after.status, "running")
        self.assertNotIn("last_manual_stop_at", s1_after.config or {})

    async def test_reconcile_boot_schedules_starts_and_audits(self):
        pm = MagicMock()
        pm.processes = {}
        pm.reattached_pids = {}
        pm.start_process = AsyncMock(return_value=True)

        # Tue 2026-12-01 14:30 CET = 13:30 UTC -> both services inside window
        boot_utc = datetime.datetime(2026, 12, 1, 13, 30, 0)
        with patch("core.audit_logger.audit_logger.log") as mock_audit:
            res = await reconcile_boot_schedules(
                SessionLocal, pm, now_utc=boot_utc, tz=ZoneInfo("Europe/Madrid")
            )

        self.assertEqual(len(res["started"]), 2)
        started_ids = [call.args[0] for call in pm.start_process.call_args_list]
        self.assertEqual(started_ids, [self.svc1.id, self.svc2.id])
        self.assertEqual(mock_audit.call_count, 2)

    async def test_boot_reconciled_marker_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            marker_path = os.path.join(tmpdir, "boot_reconciled.flag")
            self.assertFalse(is_boot_reconciled(marker_path))
            mark_boot_reconciled(marker_path)
            self.assertTrue(is_boot_reconciled(marker_path))
            clear_boot_reconciled_marker(marker_path)
            self.assertFalse(is_boot_reconciled(marker_path))

    async def test_run_boot_schedule_reconciliation_cold_boot_warm_reload_and_clean_stop(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            marker_path = os.path.join(tmpdir, "boot_reconciled.flag")
            with patch("core.schedule_reconciler.get_boot_reconciled_flag_path", return_value=marker_path), \
                 patch("core.schedule_reconciler.reconcile_boot_schedules", new_callable=AsyncMock, return_value={"started": [], "skipped": []}) as mock_rec:
                # 1. Cold boot runs reconciliation immediately after grace_delay + 2 without waiting for auto_start delays
                await main.run_boot_schedule_reconciliation(was_warm_reload=False, grace_delay_override=0)
                mock_rec.assert_awaited_once()
                self.assertTrue(is_boot_reconciled(marker_path))

                # 2. Warm reload skips ONLY if boot reconciliation already completed on this boot
                mock_rec.reset_mock()
                await main.run_boot_schedule_reconciliation(was_warm_reload=True, grace_delay_override=0)
                mock_rec.assert_not_awaited()

                # 3. Warm reload STILL reconciles if previous boot reconciliation was interrupted before completing
                clear_boot_reconciled_marker(marker_path)
                await main.run_boot_schedule_reconciliation(was_warm_reload=True, grace_delay_override=0)
                mock_rec.assert_awaited_once()
                self.assertTrue(is_boot_reconciled(marker_path))

                # 4. Clean stop clears the boot reconciled marker so next startup reconciles
                prev_shutdown_flag = main._shutdown_initialized
                main._shutdown_initialized = False
                main.set_reload_mode(False)
                try:
                    with patch.object(main.scheduler, "stop", new_callable=AsyncMock), \
                         patch.object(main.task_manager, "stop_log_monitor", new_callable=AsyncMock), \
                         patch.object(main.process_manager, "stop_all_processes", new_callable=AsyncMock), \
                         patch("core.hardware_health.hardware_health_manager.stop_worker"), \
                         patch.object(main.notification_manager, "stop_worker"):
                        await main.shutdown_event()
                finally:
                    main._shutdown_initialized = prev_shutdown_flag
                self.assertFalse(is_boot_reconciled(marker_path))

    def test_window_preview_api_endpoint(self):
        client = TestClient(main.app)
        resp = client.post(
            "/tasks/service-orchestrator/window-preview",
            json={
                "schedule_cron": "0 8 * * 1-5",
                "service_ids": [self.svc1.id, self.svc2.id],
                "exclude_task_id": self.start_task.id,
            },
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["valid"])
        self.assertTrue(data["has_matching_stop_task"])
        self.assertTrue(any(t["id"] == self.stop_task.id for t in data["matched_stop_tasks"]))
        self.assertEqual(data["unpaired_service_ids"], [])
