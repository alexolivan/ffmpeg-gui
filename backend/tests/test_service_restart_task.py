import unittest
import asyncio
from unittest.mock import AsyncMock, MagicMock
from database.db import SessionLocal, init_db
from database.models import ScheduledTask, TaskExecution, TaskExecutionLog, Service
from core.task_manager import TaskManager


class TestServiceRestartTask(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        init_db()
        self.db = SessionLocal()
        self.mock_pm = MagicMock()
        self.mock_pm.stop_process = AsyncMock(return_value=True)
        self.mock_pm.start_process = AsyncMock(return_value=True)
        self.mock_pm.processes = {}
        self.manager = TaskManager(lambda: SessionLocal(), process_manager=self.mock_pm)

        # Create test services
        self.svc1 = Service(
            name="Playout DeckLink 1",
            service_type="ffmpeg_stream",
            status="running",
            config={"input_config": {}, "output_config": {}}
        )
        self.svc2 = Service(
            name="Playout DeckLink 2",
            service_type="ffmpeg_stream",
            status="stopped",
            config={"input_config": {}, "output_config": {}}
        )
        self.svc3 = Service(
            name="SRT Gateway",
            service_type="ffmpeg_stream",
            status="running",
            config={"input_config": {}, "output_config": {}}
        )
        self.db.add_all([self.svc1, self.svc2, self.svc3])
        self.db.commit()
        self.db.refresh(self.svc1)
        self.db.refresh(self.svc2)
        self.db.refresh(self.svc3)

    async def asyncTearDown(self):
        self.db.query(TaskExecutionLog).delete()
        self.db.query(TaskExecution).delete()
        self.db.query(ScheduledTask).delete()
        self.db.query(Service).filter(Service.id.in_([self.svc1.id, self.svc2.id, self.svc3.id])).delete()
        self.db.commit()
        self.db.close()

    async def test_service_restart_only_if_running_skips_stopped_service(self):
        task = ScheduledTask(
            name="Nightly Playout Maintenance",
            command="system://service_restart",
            is_system=False,
            schedule_type="recurring",
            schedule_cron="0 4 * * *",
            input_config={
                "type": "service_restart",
                "service_ids": [self.svc1.id, self.svc2.id, self.svc3.id],
                "stagger_delay_seconds": 0,
                "only_if_running": True
            },
            output_config={},
            codec_config={}
        )
        self.db.add(task)
        self.db.commit()

        execution = TaskExecution(task_id=task.id, status="pending")
        self.db.add(execution)
        self.db.commit()

        await self.manager._run_system_task(execution.id, task.command)

        # Refresh execution from DB
        self.db.expire_all()
        ex = self.db.query(TaskExecution).get(execution.id)
        self.assertEqual(ex.status, "finished")

        # Verify calls: svc1 and svc3 restarted, svc2 skipped
        called_ids = [call.args[0] for call in self.mock_pm.stop_process.call_args_list]
        self.assertIn(self.svc1.id, called_ids)
        self.assertIn(self.svc3.id, called_ids)
        self.assertNotIn(self.svc2.id, called_ids)

        logs = self.db.query(TaskExecutionLog).filter(TaskExecutionLog.execution_id == execution.id).all()
        log_texts = [l.message for l in logs]
        self.assertTrue(any("Playout DeckLink 2" in t and "skipped" in t.lower() for t in log_texts))

    async def test_service_restart_missing_service_warns_and_continues(self):
        task = ScheduledTask(
            name="Tolerant Maintenance",
            command="system://service_restart",
            is_system=False,
            schedule_type="manual",
            input_config={
                "type": "service_restart",
                "service_ids": [999999, self.svc1.id],
                "stagger_delay_seconds": 0,
                "only_if_running": True
            },
            output_config={},
            codec_config={}
        )
        self.db.add(task)
        self.db.commit()

        execution = TaskExecution(task_id=task.id, status="pending")
        self.db.add(execution)
        self.db.commit()

        await self.manager._run_system_task(execution.id, task.command)

        self.db.expire_all()
        ex = self.db.query(TaskExecution).get(execution.id)
        self.assertEqual(ex.status, "finished")

        # Svc1 restarted
        called_ids = [call.args[0] for call in self.mock_pm.stop_process.call_args_list]
        self.assertEqual(called_ids, [self.svc1.id])

        logs = self.db.query(TaskExecutionLog).filter(TaskExecutionLog.execution_id == execution.id).all()
        log_texts = [l.message for l in logs]
        self.assertTrue(any("999999" in t and ("not found" in t.lower() or "missing" in t.lower()) for t in log_texts))

    async def test_service_restart_abort_mid_cascade(self):
        task = ScheduledTask(
            name="Abortable Maintenance",
            command="system://service_restart",
            is_system=False,
            schedule_type="manual",
            input_config={
                "type": "service_restart",
                "service_ids": [self.svc1.id, self.svc3.id],
                "stagger_delay_seconds": 1,
                "only_if_running": True
            },
            output_config={},
            codec_config={}
        )
        self.db.add(task)
        self.db.commit()

        execution = TaskExecution(task_id=task.id, status="pending")
        self.db.add(execution)
        self.db.commit()

        # Abort during stagger delay after svc1
        original_start = self.mock_pm.start_process
        async def stop_after_svc1(*args, **kwargs):
            res = await original_start(*args, **kwargs)
            if args and args[0] == self.svc1.id:
                await self.manager.stop_execution(execution.id)
            return res
        self.mock_pm.start_process = AsyncMock(side_effect=stop_after_svc1)

        await self.manager._run_system_task(execution.id, task.command)

        self.db.expire_all()
        ex = self.db.query(TaskExecution).get(execution.id)
        self.assertEqual(ex.status, "stopped")

        # Svc3 must not have been restarted
        called_ids = [call.args[0] for call in self.mock_pm.stop_process.call_args_list]
        self.assertEqual(called_ids, [self.svc1.id])

    async def test_service_restart_partial_failure_continues_and_marks_error(self):
        task = ScheduledTask(
            name="Failing Playout Maintenance",
            command="system://service_restart",
            is_system=False,
            schedule_type="manual",
            input_config={
                "type": "service_restart",
                "service_ids": [self.svc1.id, self.svc3.id],
                "stagger_delay_seconds": 0,
                "only_if_running": True
            },
            output_config={},
            codec_config={}
        )
        self.db.add(task)
        self.db.commit()

        execution = TaskExecution(task_id=task.id, status="pending")
        self.db.add(execution)
        self.db.commit()

        async def start_with_fail(svc_id, *args, **kwargs):
            if svc_id == self.svc1.id:
                return False
            return True
        self.mock_pm.start_process = AsyncMock(side_effect=start_with_fail)

        await self.manager._run_system_task(execution.id, task.command)

        self.db.expire_all()
        ex = self.db.query(TaskExecution).get(execution.id)
        self.assertEqual(ex.status, "error")

        # Verify both svc1 and svc3 were attempted
        called_ids = [call.args[0] for call in self.mock_pm.stop_process.call_args_list]
        self.assertIn(self.svc1.id, called_ids)
        self.assertIn(self.svc3.id, called_ids)

    async def test_service_restart_all_pending_restart_orders_by_startup_order(self):
        svc_clean = Service(
            name="Clean Running Service",
            service_type="ffmpeg_stream",
            status="running",
            config={"startup_order": 1, "input_config": {"type": "testsrc"}, "output_config": {}},
            last_started_config={"input_config": {"type": "testsrc"}, "output_config": {}},
        )
        svc_dirty_later = Service(
            name="Dirty Running Order 20",
            service_type="ffmpeg_stream",
            status="running",
            config={"startup_order": 20, "input_config": {"type": "testsrc", "fps": 50}, "output_config": {}},
            last_started_config={"input_config": {"type": "testsrc", "fps": 25}, "output_config": {}},
        )
        svc_dirty_first = Service(
            name="Dirty Running Order 5",
            service_type="ffmpeg_stream",
            status="running",
            config={"startup_order": 5, "input_config": {"type": "testsrc", "fps": 60}, "output_config": {}},
            last_started_config={"input_config": {"type": "testsrc", "fps": 30}, "output_config": {}},
        )
        self.db.add_all([svc_clean, svc_dirty_later, svc_dirty_first])
        self.db.commit()
        self.db.refresh(svc_clean)
        self.db.refresh(svc_dirty_later)
        self.db.refresh(svc_dirty_first)

        try:
            task = ScheduledTask(
                name="Nightly All Pending Restarter",
                command="system://service_restart",
                is_system=False,
                schedule_type="recurring",
                schedule_cron="0 4 * * *",
                input_config={
                    "type": "service_restart",
                    "target_mode": "all_pending_restart",
                    "service_ids": [],
                    "stagger_delay_seconds": 0,
                    "only_if_running": True,
                },
                output_config={},
                codec_config={},
            )
            self.db.add(task)
            self.db.commit()

            execution = TaskExecution(task_id=task.id, status="pending")
            self.db.add(execution)
            self.db.commit()

            await self.manager._run_system_task(execution.id, task.command)

            self.db.expire_all()
            ex = self.db.query(TaskExecution).get(execution.id)
            self.assertEqual(ex.status, "finished")

            called_ids = [call.args[0] for call in self.mock_pm.stop_process.call_args_list]
            self.assertEqual(called_ids, [svc_dirty_first.id, svc_dirty_later.id])
            self.assertNotIn(svc_clean.id, called_ids)
        finally:
            self.db.query(TaskExecutionLog).delete()
            self.db.query(TaskExecution).delete()
            self.db.query(ScheduledTask).delete()
            self.db.query(Service).filter(
                Service.id.in_([svc_clean.id, svc_dirty_later.id, svc_dirty_first.id])
            ).delete(synchronize_session=False)
            self.db.commit()

    async def test_service_restart_all_pending_none_pending_finishes_cleanly(self):
        # Ensure our fixture services have matching last_started_config (clean)
        task = ScheduledTask(
            name="Empty Pending Restarter",
            command="system://service_restart",
            is_system=False,
            schedule_type="manual",
            input_config={
                "type": "service_restart",
                "target_mode": "all_pending_restart",
                "service_ids": [],
                "stagger_delay_seconds": 0,
                "only_if_running": True,
            },
            output_config={},
            codec_config={},
        )
        self.db.add(task)
        self.db.commit()

        execution = TaskExecution(task_id=task.id, status="pending")
        self.db.add(execution)
        self.db.commit()

        await self.manager._run_system_task(execution.id, task.command)

        self.db.expire_all()
        ex = self.db.query(TaskExecution).get(execution.id)
        self.assertEqual(ex.status, "finished")
        self.assertEqual(self.mock_pm.stop_process.call_count, 0)

    async def test_service_restart_selected_only_if_pending_skips_clean(self):
        svc_clean = Service(
            name="Selected Clean Svc",
            service_type="ffmpeg_stream",
            status="running",
            config={"input_config": {"a": 1}, "output_config": {}},
            last_started_config={"input_config": {"a": 1}, "output_config": {}},
        )
        svc_dirty = Service(
            name="Selected Dirty Svc",
            service_type="ffmpeg_stream",
            status="running",
            config={"input_config": {"a": 2}, "output_config": {}},
            last_started_config={"input_config": {"a": 1}, "output_config": {}},
        )
        self.db.add_all([svc_clean, svc_dirty])
        self.db.commit()
        self.db.refresh(svc_clean)
        self.db.refresh(svc_dirty)

        try:
            task = ScheduledTask(
                name="Selected Conditional Pending",
                command="system://service_restart",
                is_system=False,
                schedule_type="manual",
                input_config={
                    "type": "service_restart",
                    "target_mode": "selected",
                    "service_ids": [svc_clean.id, svc_dirty.id],
                    "only_if_pending_restart": True,
                    "stagger_delay_seconds": 0,
                    "only_if_running": True,
                },
                output_config={},
                codec_config={},
            )
            self.db.add(task)
            self.db.commit()

            execution = TaskExecution(task_id=task.id, status="pending")
            self.db.add(execution)
            self.db.commit()

            await self.manager._run_system_task(execution.id, task.command)

            self.db.expire_all()
            ex = self.db.query(TaskExecution).get(execution.id)
            self.assertEqual(ex.status, "finished")

            called_ids = [call.args[0] for call in self.mock_pm.stop_process.call_args_list]
            self.assertEqual(called_ids, [svc_dirty.id])
            logs = self.db.query(TaskExecutionLog).filter(TaskExecutionLog.execution_id == execution.id).all()
            self.assertTrue(any("Selected Clean Svc" in l.message and "skipped" in l.message.lower() for l in logs))
        finally:
            self.db.query(TaskExecutionLog).delete()
            self.db.query(TaskExecution).delete()
            self.db.query(ScheduledTask).delete()
            self.db.query(Service).filter(Service.id.in_([svc_clean.id, svc_dirty.id])).delete(synchronize_session=False)
            self.db.commit()


class TestServiceRestartAPI(unittest.TestCase):
    def setUp(self):
        init_db()
        self.db = SessionLocal()
        from fastapi.testclient import TestClient
        from main import app
        self.client = TestClient(app)

    def tearDown(self):
        self.db.query(ScheduledTask).filter(ScheduledTask.name.like("API Test %")).delete(synchronize_session=False)
        self.db.commit()
        self.db.close()

    def test_create_update_and_serialize_service_restart_task(self):
        payload = {
            "name": "API Test Nightly Restart",
            "command": "system://service_restart",
            "is_active": True,
            "schedule_type": "recurring",
            "schedule_cron": "0 4 * * *",
            "input_config": {
                "type": "service_restart",
                "service_ids": [101, 102],
                "stagger_delay_seconds": 5,
                "only_if_running": True
            },
            "output_config": {},
            "codec_config": {}
        }
        res = self.client.post("/tasks", json=payload)
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["command"], "system://service_restart")
        self.assertEqual(data["name"], "API Test Nightly Restart")
        self.assertEqual(data["input_config"]["service_ids"], [101, 102])
        task_id = data["id"]

        # PUT update
        update_payload = {
            "input_config": {
                "type": "service_restart",
                "service_ids": [102, 103],
                "stagger_delay_seconds": 10,
                "only_if_running": False
            }
        }
        put_res = self.client.put(f"/tasks/{task_id}", json=update_payload)
        self.assertEqual(put_res.status_code, 200)
        updated_data = put_res.json()
        self.assertEqual(updated_data["input_config"]["service_ids"], [102, 103])
        self.assertEqual(updated_data["input_config"]["stagger_delay_seconds"], 10)
        self.assertEqual(updated_data["command"], "system://service_restart")

    def test_clone_service_restart_task_as_service_rejected(self):
        task = ScheduledTask(
            name="API Test Service Restarter",
            command="system://service_restart",
            is_system=False,
            schedule_type="manual",
            input_config={"type": "service_restart", "service_ids": [1]},
            output_config={},
            codec_config={}
        )
        self.db.add(task)
        self.db.commit()

        res = self.client.post(f"/tasks/{task.id}/clone-as-service")
        self.assertEqual(res.status_code, 400)
        self.assertIn("cannot be cloned", res.json()["detail"].lower())

    def test_export_and_import_service_restart_task(self):
        task = ScheduledTask(
            name="API Test Export Restart",
            command="system://service_restart",
            is_system=False,
            schedule_type="recurring",
            schedule_cron="30 3 * * *",
            input_config={
                "type": "service_restart",
                "service_ids": [10, 20],
                "stagger_delay_seconds": 7,
                "only_if_running": True
            },
            output_config={},
            codec_config={}
        )
        self.db.add(task)
        self.db.commit()

        # Export single
        exp_res = self.client.get(f"/tasks/{task.id}/export")
        self.assertEqual(exp_res.status_code, 200)
        exp_data = exp_res.json()["task"]
        self.assertEqual(exp_data.get("command"), "system://service_restart")
        self.assertEqual(exp_data["input_config"]["service_ids"], [10, 20])

        # Import
        imp_payload = {
            "version": 2,
            "tasks": [exp_data]
        }
        imp_res = self.client.post("/tasks/import", json=imp_payload)
        self.assertEqual(imp_res.status_code, 200)

        imported = self.db.query(ScheduledTask).filter(ScheduledTask.name.like("%Export Restart%")).all()
        self.assertTrue(any(t.command == "system://service_restart" for t in imported))

    def test_create_all_pending_restart_task_and_reject_invalid_target_mode(self):
        payload = {
            "name": "API Test All Pending Restart",
            "command": "system://service_restart",
            "is_active": True,
            "schedule_type": "recurring",
            "schedule_cron": "0 4 * * *",
            "input_config": {
                "type": "service_restart",
                "target_mode": "all_pending_restart",
                "service_ids": [],
                "stagger_delay_seconds": 5,
                "only_if_running": True,
                "only_if_pending_restart": True,
            },
            "output_config": {},
            "codec_config": {},
        }
        res = self.client.post("/tasks", json=payload)
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["command"], "system://service_restart")
        self.assertEqual(data["input_config"]["target_mode"], "all_pending_restart")
        self.assertEqual(data["input_config"]["service_ids"], [])
        task_id = data["id"]

        bad_put = self.client.put(
            f"/tasks/{task_id}",
            json={
                "input_config": {
                    "type": "service_restart",
                    "target_mode": "bogus_mode",
                    "service_ids": [],
                }
            },
        )
        self.assertEqual(bad_put.status_code, 400)

    def test_create_start_and_stop_orchestrator_validation(self):
        start_res = self.client.post(
            "/tasks",
            json={
                "name": "Morning Encoder Start",
                "command": "system://service_restart",
                "is_active": True,
                "schedule_type": "recurring",
                "schedule_cron": "55 7 * * *",
                "input_config": {
                    "type": "service_restart",
                    "action": "start",
                    "target_mode": "selected",
                    "service_ids": [101, 102],
                    "stagger_delay_seconds": 3,
                },
            },
        )
        self.assertEqual(start_res.status_code, 200)
        self.assertEqual(start_res.json()["input_config"]["action"], "start")

        stop_res = self.client.post(
            "/tasks",
            json={
                "name": "Night Encoder Stop",
                "command": "system://service_restart",
                "is_active": True,
                "schedule_type": "recurring",
                "schedule_cron": "5 22 * * *",
                "input_config": {
                    "type": "service_restart",
                    "action": "stop",
                    "target_mode": "selected",
                    "service_ids": [101],
                    "stagger_delay_seconds": 0,
                },
            },
        )
        self.assertEqual(stop_res.status_code, 200)
        self.assertEqual(stop_res.json()["input_config"]["action"], "stop")

        bad_action = self.client.post(
            "/tasks",
            json={
                "name": "Bad Orchestrator Action",
                "command": "system://service_restart",
                "schedule_type": "manual",
                "input_config": {
                    "type": "service_restart",
                    "action": "destroy",
                    "service_ids": [101],
                },
            },
        )
        self.assertEqual(bad_action.status_code, 400)

        bad_mode = self.client.post(
            "/tasks",
            json={
                "name": "Bad Start Mode",
                "command": "system://service_restart",
                "schedule_type": "manual",
                "input_config": {
                    "type": "service_restart",
                    "action": "start",
                    "target_mode": "all_pending_restart",
                    "service_ids": [101],
                },
            },
        )
        self.assertEqual(bad_mode.status_code, 400)


class TestServiceOrchestratorStartStopExecution(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        init_db()
        self.db = SessionLocal()
        self.mock_pm = MagicMock()
        self.mock_pm.stop_process = AsyncMock(return_value=True)
        self.mock_pm.start_process = AsyncMock(return_value=True)
        self.mock_pm.processes = {}
        self.manager = TaskManager(lambda: SessionLocal(), process_manager=self.mock_pm)

        self.svc_stopped = Service(
            name="Morning Encoder",
            service_type="ffmpeg_stream",
            status="stopped",
            config={"input_config": {}, "output_config": {}},
        )
        self.svc_running = Service(
            name="24x7 Encoder",
            service_type="ffmpeg_stream",
            status="running",
            config={"input_config": {}, "output_config": {}},
        )
        self.db.add_all([self.svc_stopped, self.svc_running])
        self.db.commit()
        self.db.refresh(self.svc_stopped)
        self.db.refresh(self.svc_running)

    async def asyncTearDown(self):
        self.db.query(TaskExecutionLog).delete()
        self.db.query(TaskExecution).delete()
        self.db.query(ScheduledTask).delete()
        self.db.query(Service).filter(Service.id.in_([self.svc_stopped.id, self.svc_running.id])).delete()
        self.db.commit()
        self.db.close()

    async def test_action_start_starts_stopped_and_skips_running_idempotently(self):
        task = ScheduledTask(
            name="Scheduled Start",
            command="system://service_restart",
            schedule_type="manual",
            input_config={
                "type": "service_restart",
                "action": "start",
                "target_mode": "selected",
                "service_ids": [self.svc_stopped.id, self.svc_running.id],
                "stagger_delay_seconds": 0,
            },
            output_config={},
            codec_config={},
        )
        self.db.add(task)
        self.db.commit()
        ex = TaskExecution(task_id=task.id, status="pending")
        self.db.add(ex)
        self.db.commit()

        await self.manager._run_system_task(ex.id, task.command)
        self.db.expire_all()
        ex = self.db.query(TaskExecution).get(ex.id)
        self.assertEqual(ex.status, "finished")

        self.mock_pm.start_process.assert_awaited_once_with(self.svc_stopped.id, is_restart=False)
        self.mock_pm.stop_process.assert_not_called()

    async def test_action_stop_stops_running_gracefully_and_skips_stopped(self):
        task = ScheduledTask(
            name="Scheduled Stop",
            command="system://service_restart",
            schedule_type="manual",
            input_config={
                "type": "service_restart",
                "action": "stop",
                "target_mode": "selected",
                "service_ids": [self.svc_stopped.id, self.svc_running.id],
                "stagger_delay_seconds": 0,
            },
            output_config={},
            codec_config={},
        )
        self.db.add(task)
        self.db.commit()
        ex = TaskExecution(task_id=task.id, status="pending")
        self.db.add(ex)
        self.db.commit()

        await self.manager._run_system_task(ex.id, task.command)
        self.db.expire_all()
        ex = self.db.query(TaskExecution).get(ex.id)
        self.assertEqual(ex.status, "finished")

        self.mock_pm.stop_process.assert_awaited_once_with(self.svc_running.id, graceful=True, is_restart=False)
        self.mock_pm.start_process.assert_not_called()

    async def test_action_start_ignores_stale_none_entry_in_processes_map(self):
        # Simulate stale self.processes[sid] = None left after stop_process of a reattached process
        self.mock_pm.processes = {self.svc_stopped.id: None}
        self.mock_pm.reattached_pids = {}

        task = ScheduledTask(
            name="Start With Stale None Marker",
            command="system://service_restart",
            schedule_type="manual",
            input_config={
                "type": "service_restart",
                "action": "start",
                "target_mode": "selected",
                "service_ids": [self.svc_stopped.id],
                "stagger_delay_seconds": 0,
            },
            output_config={},
            codec_config={},
        )
        self.db.add(task)
        self.db.commit()
        ex = TaskExecution(task_id=task.id, status="pending")
        self.db.add(ex)
        self.db.commit()

        await self.manager._run_system_task(ex.id, task.command)
        self.db.expire_all()
        ex = self.db.query(TaskExecution).get(ex.id)
        self.assertEqual(ex.status, "finished")
        self.mock_pm.start_process.assert_awaited_once_with(self.svc_stopped.id, is_restart=False)


