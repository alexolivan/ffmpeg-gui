import datetime
import importlib
import logging
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

os.environ.setdefault("ENV", "test")

from core.audit_logger import audit_logger
from core.authz import AuthzContext, authorize_http_request
from core.daemon_log_reader import (
    daemon_ring_handler,
    get_daemon_log_export,
    install_daemon_ring_handler,
    read_daemon_logs,
)
from core.process_manager import ProcessManager
from database.models import AuditLog, Service, SystemSettings


class TestDaemonLogReader(unittest.TestCase):
    def setUp(self):
        self._orig_target = os.environ.pop("LOGGING_TARGET_FILE", None)
        self._orig_fallback = os.environ.pop("LOGGING_FALLBACK_ACTIVE", None)
        daemon_ring_handler.clear()

    def tearDown(self):
        daemon_ring_handler.clear()
        if self._orig_target is not None:
            os.environ["LOGGING_TARGET_FILE"] = self._orig_target
        else:
            os.environ.pop("LOGGING_TARGET_FILE", None)
        if self._orig_fallback is not None:
            os.environ["LOGGING_FALLBACK_ACTIVE"] = self._orig_fallback
        else:
            os.environ.pop("LOGGING_FALLBACK_ACTIVE", None)

    def test_memory_ring_handler_captures_filters_and_exports(self):
        install_daemon_ring_handler()
        app_logger = logging.getLogger("FFMPEG-GUI")
        orig_level = app_logger.level
        app_logger.setLevel(logging.INFO)
        try:
            app_logger.info("Daemon ring startup ok")
            app_logger.warning("SRT jitter buffer warning")
            app_logger.error("Encoder pipeline crashed on timeout")
        finally:
            app_logger.setLevel(orig_level)

        with patch("core.daemon_log_reader.resolve_active_daemon_log_file", return_value=None):
            res_all = read_daemon_logs(tail=100)
            self.assertEqual(res_all["source"], "memory_ring")
            self.assertIsNone(res_all["file_path"])
            self.assertGreaterEqual(res_all["total_matched"], 3)

            res_warn = read_daemon_logs(tail=100, level="WARN")
            self.assertTrue(all(item["level"] == "WARNING" for item in res_warn["lines"]))
            self.assertTrue(any("jitter buffer" in item["message"] for item in res_warn["lines"]))

            res_search = read_daemon_logs(tail=1, search="crashed")
            self.assertEqual(res_search["total_matched"], 1)
            self.assertEqual(res_search["lines"][0]["level"], "ERROR")

            file_path, ring_text = get_daemon_log_export()
            self.assertIsNone(file_path)
            self.assertIn("Daemon ring startup ok", ring_text or "")

    def test_disk_file_mode_reads_filters_and_exports_file(self):
        fd, tmp_path = tempfile.mkstemp(suffix=".log")
        os.close(fd)
        try:
            with open(tmp_path, "w", encoding="utf-8") as fh:
                fh.write("2026-12-11 10:00:00,100 [INFO] FFMPEG-GUI: Boot complete\n")
                fh.write("2026-12-11 10:00:01,200 [WARN] uvicorn.error: Slow client response\n")
                fh.write("2026-12-11 10:00:02,300 [ERROR] FFMPEG-GUI: DeckLink open failed\n")

            os.environ["LOGGING_TARGET_FILE"] = tmp_path
            os.environ["LOGGING_FALLBACK_ACTIVE"] = "false"

            res = read_daemon_logs(tail=10, level="ERROR")
            self.assertEqual(res["source"], "file")
            self.assertEqual(res["file_path"], os.path.abspath(tmp_path))
            self.assertEqual(res["total_matched"], 1)
            self.assertEqual(res["lines"][0]["message"], "DeckLink open failed")

            res_tail = read_daemon_logs(tail=2)
            self.assertEqual(len(res_tail["lines"]), 2)
            self.assertEqual(res_tail["lines"][0]["level"], "WARNING")

            exp_path, ring_text = get_daemon_log_export()
            self.assertEqual(exp_path, os.path.abspath(tmp_path))
            self.assertIsNone(ring_text)
        finally:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)


class TestLogsViewerAndAuditAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db_fd, cls.db_path = tempfile.mkstemp()
        cls.audit_fd, cls.audit_path = tempfile.mkstemp(suffix=".log")
        os.close(cls.audit_fd)

        cls.orig_db_env = os.environ.get("DATABASE_PATH")
        cls.orig_audit_env = os.environ.get("AUDIT_LOG_PATH")
        os.environ["DATABASE_PATH"] = cls.db_path
        os.environ["AUDIT_LOG_PATH"] = cls.audit_path

        import database.db
        importlib.reload(database.db)
        cls.db_module = database.db

        import core.audit_logger
        importlib.reload(core.audit_logger)

        import main
        importlib.reload(main)
        cls.main_module = main
        cls.main_module.audit_logger._audit_log_path = cls.audit_path
        cls.client = TestClient(main.app)

    @classmethod
    def tearDownClass(cls):
        os.close(cls.db_fd)
        for p in (cls.db_path, cls.audit_path):
            if os.path.exists(p):
                os.unlink(p)
        if cls.orig_db_env is not None:
            os.environ["DATABASE_PATH"] = cls.orig_db_env
        else:
            os.environ.pop("DATABASE_PATH", None)
        if cls.orig_audit_env is not None:
            os.environ["AUDIT_LOG_PATH"] = cls.orig_audit_env
        else:
            os.environ.pop("AUDIT_LOG_PATH", None)

        import database.db
        importlib.reload(database.db)
        import core.audit_logger
        importlib.reload(core.audit_logger)
        import main
        importlib.reload(main)

    def setUp(self):
        self.db_module.init_db()
        self.db = self.db_module.SessionLocal()

    def tearDown(self):
        self.db.close()
        self.db_module.Base.metadata.drop_all(bind=self.db_module.engine)

    def test_daemon_log_endpoints_strict_local_owner_only(self):
        local_owner = AuthzContext.owner(username="admin", channel="local_gui")
        cloudhub_owner = AuthzContext.owner(username="owner_ch", channel="cloudhub")
        cloudhub_admin = AuthzContext(
            is_owner=False,
            channel="cloudhub",
            username="tenant_admin",
            scopes={"settings": "admin", "processes": {"default": "admin"}},
        )
        cloudhub_operator = AuthzContext(
            is_owner=False,
            channel="cloudhub",
            username="op_1",
            scopes={"processes": {"default": "operate"}},
        )

        # Route guard checks directly (before AuthBarrierMiddleware)
        for path in ("/api/system/daemon-logs", "/api/system/daemon-logs/download"):
            req = type("Req", (), {"url": type("Url", (), {"path": path})(), "method": "GET"})()
            self.assertIsNone(authorize_http_request(req, local_owner, self.db))
            self.assertIsNotNone(authorize_http_request(req, cloudhub_owner, self.db))
            self.assertIsNotNone(authorize_http_request(req, cloudhub_admin, self.db))
            self.assertIsNotNone(authorize_http_request(req, cloudhub_operator, self.db))

        # HTTP TestClient: local owner succeeds (200)
        with patch.object(self.main_module.AuthzContext, "from_request", return_value=local_owner):
            res_ok = self.client.get("/api/system/daemon-logs")
            self.assertEqual(res_ok.status_code, 200)
            res_dl = self.client.get("/api/system/daemon-logs/download")
            self.assertEqual(res_dl.status_code, 200)

        # CloudHub owner / tenant admin / operator all denied (403)
        for denied_ctx in (cloudhub_owner, cloudhub_admin, cloudhub_operator):
            with patch.object(self.main_module.AuthzContext, "from_request", return_value=denied_ctx):
                self.assertEqual(self.client.get("/api/system/daemon-logs").status_code, 403)
                self.assertEqual(self.client.get("/api/system/daemon-logs/download").status_code, 403)

    def test_audit_logs_row_level_scoping_and_filters(self):
        svc5 = Service(id=5, name="Studio A", type="service", service_type="ffmpeg_stream", config={})
        svc9 = Service(id=9, name="Secret B", type="service", service_type="ffmpeg_stream", config={})
        self.db.add_all([svc5, svc9])
        self.db.commit()

        now = datetime.datetime(2026, 12, 11, 10, 0, 0)
        rows = [
            AuditLog(
                timestamp=now - datetime.timedelta(hours=2),
                channel="local_gui",
                username="admin",
                ip_address="192.168.1.50",
                action="SERVICE_START",
                target_type="service",
                target_id="5",
                target_name="Studio A",
                details="push rtmp://user:secretpass@10.0.0.2/live",
            ),
            AuditLog(
                timestamp=now - datetime.timedelta(hours=1),
                channel="watchdog",
                username="watchdog",
                ip_address="127.0.0.1",
                action="FALLBACK_SWITCH",
                target_type="service",
                target_id="5",
                target_name="Studio A",
                details="Switched to fallback (passphrase=topsecret123)",
            ),
            AuditLog(
                timestamp=now - datetime.timedelta(minutes=30),
                channel="watchdog",
                username="watchdog",
                ip_address="127.0.0.1",
                action="SERVICE_CRASH",
                target_type="service",
                target_id="9",
                target_name="Secret B",
                details="Unexpected exit",
            ),
            AuditLog(
                timestamp=now - datetime.timedelta(minutes=20),
                channel="SYSTEM_TASK",
                username="scheduler",
                ip_address="127.0.0.1",
                action="SERVICE_RESTART",
                target_type="service",
                target_id="5",
                target_name="Studio A",
                details="Nightly restart",
            ),
            AuditLog(
                timestamp=now - datetime.timedelta(minutes=10),
                channel="local_gui",
                username="admin",
                ip_address="192.168.1.50",
                action="AUTH_LOGIN",
                target_type="auth",
                target_id="local_gui",
                target_name="Local Admin",
                details="Local GUI login succeeded",
            ),
            AuditLog(
                timestamp=now - datetime.timedelta(minutes=5),
                channel="system",
                username="system",
                ip_address="127.0.0.1",
                action="SYSTEM_STARTUP",
                target_type="system",
                target_id="daemon",
                target_name="ffmpeg-gui",
                details="Cold boot",
            ),
        ]
        self.db.add_all(rows)
        self.db.commit()

        # 1. Scoped CloudHub operator (monitor only on Service #5)
        scoped_op = AuthzContext(
            is_owner=False,
            channel="cloudhub",
            username="op_studio_a",
            scopes={
                "dashboard": "monitor",
                "settings": "none",
                "media": "none",
                "forge": "none",
                "processes": {"default": "none", "services": {"5": "monitor"}},
            },
        )
        with patch.object(self.main_module.AuthzContext, "from_request", return_value=scoped_op):
            res = self.client.get("/api/audit-logs")
            self.assertEqual(res.status_code, 200)
            body = res.json()
            self.assertEqual(body["total"], 3)
            self.assertFalse(body["can_download"])
            target_ids = {item["target_id"] for item in body["logs"]}
            target_types = {item["target_type"] for item in body["logs"]}
            self.assertEqual(target_ids, {"5"})
            self.assertEqual(target_types, {"service"})
            # IP must be stripped and URL secrets redacted for < manage
            for item in body["logs"]:
                self.assertIsNone(item["ip_address"])
            combined_details = " ".join(item["details"] or "" for item in body["logs"])
            self.assertNotIn("secretpass", combined_details)
            self.assertNotIn("topsecret123", combined_details)

            # Scheduler filter matches both scheduler & legacy SYSTEM_TASK
            res_sched = self.client.get("/api/audit-logs?channel=scheduler")
            self.assertEqual(res_sched.status_code, 200)
            self.assertEqual(res_sched.json()["total"], 1)
            self.assertEqual(res_sched.json()["logs"][0]["action"], "SERVICE_RESTART")

            # Download forbidden for non-settings:manage
            self.assertEqual(self.client.get("/api/audit-logs/download").status_code, 403)

        # 2. Local Owner sees all 6 rows + IP addresses + date filtering + download
        local_owner = AuthzContext.owner(username="admin", channel="local_gui")
        with patch.object(self.main_module.AuthzContext, "from_request", return_value=local_owner):
            res_owner = self.client.get("/api/audit-logs")
            self.assertEqual(res_owner.status_code, 200)
            owner_body = res_owner.json()
            self.assertEqual(owner_body["total"], 6)
            self.assertTrue(owner_body["can_download"])
            self.assertTrue(any(item["ip_address"] == "192.168.1.50" for item in owner_body["logs"]))

            # Date filter only catches AUTH_LOGIN and SYSTEM_STARTUP
            date_from = (now - datetime.timedelta(minutes=12)).isoformat() + "Z"
            res_recent = self.client.get(f"/api/audit-logs?date_from={date_from}")
            self.assertEqual(res_recent.status_code, 200)
            self.assertEqual(res_recent.json()["total"], 2)

            self.assertEqual(self.client.get("/api/audit-logs/download").status_code, 200)

    def test_relay_to_cloudhub_flag_and_event_hooks(self):
        with patch("core.cloud_tunnel_client.cloud_tunnel_client", create=True) as mock_client:
            self.main_module.audit_logger.log(
                action="SYSTEM_STARTUP",
                target_type="system",
                target_id="daemon",
                target_name="ffmpeg-gui",
                channel="system",
                username="system",
                details="Local only startup",
                relay_to_cloudhub=False,
            )
            mock_client.schedule_audit_event.assert_not_called()

            pm = ProcessManager(None)
            pm._log_watchdog_audit("SIGNAL_ALARM", 77, "Studio Main", "silence")
            mock_client.schedule_audit_event.assert_called_once()

        # Auth login failure & success emit AUTH_LOGIN_FAILED / AUTH_LOGIN without relaying to CloudHub
        settings = SystemSettings(gui_password="correct-password")
        self.db.add(settings)
        self.db.commit()

        with patch("core.cloud_tunnel_client.cloud_tunnel_client", create=True) as mock_client:
            res_bad = self.client.post("/api/auth/login", json={"password": "wrong"})
            self.assertEqual(res_bad.status_code, 401)
            res_ok = self.client.post("/api/auth/login", json={"password": "correct-password"})
            self.assertEqual(res_ok.status_code, 200)
            mock_client.schedule_audit_event.assert_not_called()

        actions = [r.action for r in self.db.query(AuditLog).order_by(AuditLog.id.asc()).all()]
        self.assertIn("AUTH_LOGIN_FAILED", actions)
        self.assertIn("AUTH_LOGIN", actions)


if __name__ == "__main__":
    unittest.main()
