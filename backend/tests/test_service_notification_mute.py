import datetime
import importlib
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

os.environ.setdefault("ENV", "test")

from core.authz import AuthzContext, authorize_http_request
from core.notification_manager import NotificationManager, parse_service_notification_mute
from core.process_manager import ProcessManager
from database.models import Service


class TestNotificationMuteHelpers(unittest.TestCase):
    def setUp(self):
        self.nm = NotificationManager()
        self.nm._muted_services.clear()
        self.nm._failed_services.clear()
        self.nm._signal_alarm_services.clear()
        self.nm.load_config({
            "enabled": True,
            "notify_service_failures": True,
            "recipient_emails": ["noc@example.com"],
        })

    def tearDown(self):
        self.nm._muted_services.clear()
        self.nm._failed_services.clear()
        self.nm._signal_alarm_services.clear()
        self.nm.load_config({"enabled": False})

    def test_parse_service_notification_mute(self):
        now = datetime.datetime(2026, 12, 11, 10, 0, 0, tzinfo=datetime.timezone.utc)
        self.assertEqual(parse_service_notification_mute(None, now_utc=now)["active"], False)
        self.assertEqual(
            parse_service_notification_mute({"notification_mute_mode": "indefinite"}, now_utc=now),
            {"mode": "indefinite", "until": None, "active": True, "remaining_seconds": None},
        )
        snoozed = parse_service_notification_mute(
            {"notification_mute_mode": "until", "notification_mute_until": "2026-12-11T11:30:00Z"},
            now_utc=now,
        )
        self.assertEqual(snoozed, {"mode": "until", "until": "2026-12-11T11:30:00Z", "active": True, "remaining_seconds": 5400})

        expired = parse_service_notification_mute(
            {"notification_mute_mode": "until", "notification_mute_until": "2026-12-11T09:59:59Z"},
            now_utc=now,
        )
        self.assertFalse(expired["active"])
        self.assertEqual(expired["mode"], "none")

        malformed = parse_service_notification_mute(
            {"notification_mute_mode": "until", "notification_mute_until": "not-a-timestamp"},
            now_utc=now,
        )
        self.assertFalse(malformed["active"])

    def test_muted_service_suppresses_process_and_signal_emails_without_affecting_siblings(self):
        pm = ProcessManager(None)
        self.nm.set_service_mute(101, "indefinite")

        sent = []
        with patch.object(self.nm, "enqueue_notification", side_effect=sent.append):
            pm.notify_service_crash(101, "Muted TX", exit_code=1, is_initial_crash=True)
            pm.notify_service_recovery(101, "Muted TX")
            pm.notify_service_exhausted(101, "Muted TX", retries=5)
            self.assertFalse(self.nm.notify_signal_alarm(101, "Muted TX", ["silence"], "restart_process"))
            self.assertFalse(self.nm.notify_signal_recovery(101, "Muted TX", "restart_process"))
            self.assertEqual(len(sent), 0)

            # Unmuted sibling service continues notifying normally
            pm.notify_service_crash(102, "Healthy TX", exit_code=1, is_initial_crash=True)
            self.assertTrue(self.nm.notify_signal_alarm(102, "Healthy TX", ["black"], "activate_backup"))
            self.assertEqual(len(sent), 2)
            self.assertIn("Healthy TX", sent[0]["subject"])
            self.assertIn("Healthy TX", sent[1]["subject"])

    def test_timed_snooze_expires_automatically(self):
        future = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=60)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.nm.set_service_mute(201, "until", until=future)
        now = datetime.datetime.now(datetime.timezone.utc)
        self.assertTrue(self.nm.is_service_muted(201, now_utc=now))

        after_expiry = now + datetime.timedelta(seconds=120)
        self.assertFalse(self.nm.is_service_muted(201, now_utc=after_expiry))
        self.assertNotIn("201", self.nm._muted_services)


class TestServiceNotificationMuteAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db_fd, cls.db_path = tempfile.mkstemp()
        cls.original_db_path_env = os.environ.get("DATABASE_PATH")
        os.environ["DATABASE_PATH"] = cls.db_path

        import database.db
        importlib.reload(database.db)
        cls.db_module = database.db

        import main
        importlib.reload(main)
        cls.main_module = main
        cls.client = TestClient(main.app)

    @classmethod
    def tearDownClass(cls):
        os.close(cls.db_fd)
        if os.path.exists(cls.db_path):
            os.unlink(cls.db_path)
        if cls.original_db_path_env is not None:
            os.environ["DATABASE_PATH"] = cls.original_db_path_env
        else:
            os.environ.pop("DATABASE_PATH", None)

        import database.db
        importlib.reload(database.db)
        import main
        importlib.reload(main)

    def setUp(self):
        self.db_module.init_db()
        self.db = self.db_module.SessionLocal()
        self.main_module.notification_manager._muted_services.clear()

    def tearDown(self):
        self.main_module.notification_manager._muted_services.clear()
        self.db.close()
        self.db_module.Base.metadata.drop_all(bind=self.db_module.engine)

    def test_endpoint_persists_mute_avoids_pending_changes_and_survives_service_edit(self):
        cfg = {
            "ffmpeg_build_id": None,
            "input_config": {"type": "lavfi_video", "pattern": "testsrc"},
            "output_config": {"type": "udp", "host": "239.0.0.1", "port": 5000},
            "codec_config": {"video_codec_id": "libx264", "audio_codec_id": "aac"},
            "filter_config": {},
        }
        svc = Service(
            name="Monitor Stream",
            type="service",
            service_type="ffmpeg_stream",
            status="running",
            input_config=cfg["input_config"],
            output_config=cfg["output_config"],
            codec_config=cfg["codec_config"],
            filter_config=cfg["filter_config"],
            config=cfg,
            last_started_config={"name": "Monitor Stream", "config": cfg},
        )
        self.db.add(svc)
        self.db.commit()
        self.db.refresh(svc)
        self.assertFalse(svc.pending_changes)

        # 1. Snooze 1h
        res_snooze = self.client.post(
            f"/processes/{svc.id}/notification-mute",
            json={"mode": "until", "duration_minutes": 60},
        )
        self.assertEqual(res_snooze.status_code, 200)
        body = res_snooze.json()
        self.assertTrue(body["notification_mute"]["active"])
        self.assertEqual(body["notification_mute"]["mode"], "until")
        self.assertTrue(self.main_module.notification_manager.is_service_muted(svc.id))

        self.db.expire_all()
        db_svc = self.db.query(Service).get(svc.id)
        self.assertEqual(db_svc.config.get("notification_mute_mode"), "until")
        self.assertFalse(db_svc.pending_changes)

        # 2. Editing service config without resending mute keys must preserve mute state
        res_upd = self.client.put(
            f"/processes/{svc.id}",
            json={"name": "Monitor Stream Renamed", "config": dict(cfg)},
        )
        self.assertEqual(res_upd.status_code, 200)
        self.db.expire_all()
        db_svc2 = self.db.query(Service).get(svc.id)
        self.assertEqual(db_svc2.config.get("notification_mute_mode"), "until")

        # 3. Indefinite mute and startup sync
        res_indef = self.client.post(
            f"/processes/{svc.id}/notification-mute",
            json={"mode": "indefinite"},
        )
        self.assertEqual(res_indef.status_code, 200)
        self.assertEqual(res_indef.json()["notification_mute"]["mode"], "indefinite")

        self.main_module.notification_manager._muted_services.clear()
        self.assertEqual(self.main_module.notification_manager.sync_service_mutes_from_db(self.db), 1)
        self.assertTrue(self.main_module.notification_manager.is_service_muted(svc.id))

        # 4. Resume alerts
        res_resume = self.client.post(
            f"/processes/{svc.id}/notification-mute",
            json={"mode": "none"},
        )
        self.assertEqual(res_resume.status_code, 200)
        self.assertFalse(res_resume.json()["notification_mute"]["active"])
        self.assertFalse(self.main_module.notification_manager.is_service_muted(svc.id))

        # 5. Validation guards
        self.assertEqual(
            self.client.post(f"/processes/{svc.id}/notification-mute", json={"mode": "invalid"}).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(f"/processes/{svc.id}/notification-mute", json={"mode": "until"}).status_code,
            400,
        )
        self.assertEqual(
            self.client.post("/processes/99999/notification-mute", json={"mode": "indefinite"}).status_code,
            404,
        )

    def test_rbac_gates_notification_mute_under_operate_permission(self):
        svc = Service(name="RBAC Svc", type="service", service_type="ffmpeg_stream", config={})
        self.db.add(svc)
        self.db.commit()
        self.db.refresh(svc)

        req = SimpleNamespace(url=SimpleNamespace(path=f"/processes/{svc.id}/notification-mute"), method="POST")

        ctx_monitor = AuthzContext(
            is_owner=False,
            channel="cloudhub",
            username="viewer",
            scopes={"processes": {"default": "none", "by_type": {}, "services": {str(svc.id): "monitor"}, "tasks": {}}},
        )
        ctx_operate = AuthzContext(
            is_owner=False,
            channel="cloudhub",
            username="operator",
            scopes={"processes": {"default": "none", "by_type": {}, "services": {str(svc.id): "operate"}, "tasks": {}}},
        )
        self.assertIsNotNone(authorize_http_request(req, ctx_monitor, self.db))
        self.assertIsNone(authorize_http_request(req, ctx_operate, self.db))
