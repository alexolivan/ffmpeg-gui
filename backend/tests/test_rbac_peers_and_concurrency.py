import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient

from core.authz import AuthzContext
from database.db import SessionLocal, init_db
from database.models import MediaProcess, ScheduledTask
from main import app, compute_service_revision, compute_task_revision


class TestRbacPeersAndConcurrency(unittest.TestCase):
    def setUp(self):
        init_db()
        self.db = SessionLocal()
        self.client = TestClient(app)

    def tearDown(self):
        self.db.query(MediaProcess).filter(MediaProcess.name.like("Test Concurrency%")).delete(
            synchronize_session=False
        )
        self.db.query(ScheduledTask).filter(ScheduledTask.name.like("Test Concurrency Task%")).delete(
            synchronize_session=False
        )
        self.db.commit()
        self.db.close()

    def test_operator_can_read_remote_peers_catalog_without_settings_domain(self):
        op_ctx = AuthzContext(
            is_owner=False,
            channel="cloudhub",
            username="op_peer_reader",
            scopes={
                "dashboard": "monitor",
                "settings": "none",
                "processes": {"default": "manage"},
            },
        )
        with patch("core.authz.AuthzContext.from_request", return_value=op_ctx):
            res_nodes = self.client.get("/api/peers/remote-nodes")
            self.assertEqual(res_nodes.status_code, 200, res_nodes.text)

            # Sensitive inbound-keys & mutations stay locked behind settings domain
            res_keys = self.client.get("/api/peers/inbound-keys")
            self.assertEqual(res_keys.status_code, 403)

            res_create = self.client.post(
                "/api/peers/remote-nodes",
                json={"name": "BadPeer", "join_token": "invalid"},
            )
            self.assertEqual(res_create.status_code, 403)

        # Operator with dashboard=none but one service=monitor can also read remote peer dropdowns
        scoped_op = AuthzContext(
            is_owner=False,
            channel="cloudhub",
            username="op_scoped",
            scopes={
                "dashboard": "none",
                "settings": "none",
                "processes": {"default": "none", "by_type": {"ffmpeg_stream": "monitor"}},
            },
        )
        with patch("core.authz.AuthzContext.from_request", return_value=scoped_op):
            self.assertEqual(self.client.get("/api/peers/remote-nodes").status_code, 200)

        # Operator with zero permissions anywhere is still denied
        no_access_ctx = AuthzContext(
            is_owner=False,
            channel="cloudhub",
            username="op_empty",
            scopes={"dashboard": "none", "settings": "none", "processes": {"default": "none"}},
        )
        with patch("core.authz.AuthzContext.from_request", return_value=no_access_ctx):
            self.assertEqual(self.client.get("/api/peers/remote-nodes").status_code, 403)

    def test_optimistic_concurrency_guard_on_process_and_task_updates(self):
        proc = MediaProcess(
            name="Test Concurrency Service",
            service_type="mediamtx_hub",
            status="stopped",
            config={
                "mediamtx_config": {
                    "rtmp_enabled": True,
                    "rtmp_port": 1935,
                    "rtsp_enabled": False,
                    "rtsp_port": 8554,
                    "rtp_port": 8000,
                    "rtcp_port": 8001,
                    "hls_enabled": False,
                    "hls_port": 8888,
                    "webrtc_enabled": False,
                    "webrtc_port": 8889,
                    "webrtc_udp_port": 8189,
                    "srt_enabled": False,
                    "srt_port": 8890,
                    "api_enabled": True,
                    "api_port": 9997,
                }
            },
        )
        self.db.add(proc)
        self.db.commit()
        self.db.refresh(proc)

        initial_rev = compute_service_revision(proc)
        self.assertTrue(initial_rev)

        # Matching expected_revision succeeds and advances revision
        res_ok = self.client.put(
            f"/processes/{proc.id}",
            json={"name": "Test Concurrency Service v2", "expected_revision": initial_rev},
        )
        self.assertEqual(res_ok.status_code, 200, res_ok.text)

        # Stale expected_revision triggers 409 Conflict
        res_stale = self.client.put(
            f"/processes/{proc.id}",
            json={"name": "Test Concurrency Service v3", "expected_revision": initial_rev},
        )
        self.assertEqual(res_stale.status_code, 409, res_stale.text)

        # Omitted expected_revision remains backwards-compatible (200)
        res_compat = self.client.put(
            f"/processes/{proc.id}",
            json={"name": "Test Concurrency Service Compat"},
        )
        self.assertEqual(res_compat.status_code, 200, res_compat.text)

        # Scheduled task optimistic revision check
        task = ScheduledTask(
            name="Test Concurrency Task",
            schedule_type="manual",
            is_active=True,
            input_config={"type": "service_restart", "action": "restart", "target_mode": "all_pending_restart"},
            output_config={},
            codec_config={},
            filter_config={},
        )
        self.db.add(task)
        self.db.commit()
        self.db.refresh(task)
        task_rev = compute_task_revision(task)

        res_t_ok = self.client.put(
            f"/tasks/{task.id}",
            json={"name": "Test Concurrency Task v2", "expected_revision": task_rev},
        )
        self.assertEqual(res_t_ok.status_code, 200, res_t_ok.text)

        res_t_stale = self.client.put(
            f"/tasks/{task.id}",
            json={"name": "Test Concurrency Task v3", "expected_revision": task_rev},
        )
        self.assertEqual(res_t_stale.status_code, 409, res_t_stale.text)


if __name__ == "__main__":
    unittest.main()
