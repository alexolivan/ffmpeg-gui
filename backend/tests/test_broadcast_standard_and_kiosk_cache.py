import importlib
import os
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from core.process_manager import ProcessManager
from database.models import Base, Service, Storage


class TestBroadcastStandardSettingsAPI(unittest.TestCase):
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
        self.conf_fd, self.conf_path = tempfile.mkstemp(suffix=".conf")
        with open(self.conf_path, "w", encoding="utf-8") as f:
            f.write("[server]\nport = 8000\n")
        self.old_config_env = os.environ.get("CONFIG_FILE_PATH")
        os.environ["CONFIG_FILE_PATH"] = self.conf_path

    def tearDown(self):
        self.db.close()
        self.db_module.Base.metadata.drop_all(bind=self.db_module.engine)
        os.close(self.conf_fd)
        if os.path.exists(self.conf_path):
            os.unlink(self.conf_path)
        if self.old_config_env is not None:
            os.environ["CONFIG_FILE_PATH"] = self.old_config_env
        else:
            os.environ.pop("CONFIG_FILE_PATH", None)

    def test_settings_defaults_persist_and_validate_broadcast_standard(self):
        res_get = self.client.get("/settings")
        self.assertEqual(res_get.status_code, 200)
        data = res_get.json()
        self.assertEqual(data["broadcast_standard"], "50hz")
        self.assertEqual(data["default_decklink_format"], "Hi50")

        res_upd = self.client.post(
            "/settings",
            json={"broadcast_standard": "60hz", "default_decklink_format": "Hi59"},
        )
        self.assertEqual(res_upd.status_code, 200)
        self.assertEqual(res_upd.json()["broadcast_standard"], "60hz")
        self.assertEqual(res_upd.json()["default_decklink_format"], "Hi59")

        res_refetch = self.client.get("/settings")
        self.assertEqual(res_refetch.status_code, 200)
        self.assertEqual(res_refetch.json()["broadcast_standard"], "60hz")
        self.assertEqual(res_refetch.json()["default_decklink_format"], "Hi59")

        # Explicit Auto ('') must be preserved rather than reset to Hi50
        res_auto = self.client.post(
            "/settings",
            json={"broadcast_standard": "50hz", "default_decklink_format": ""},
        )
        self.assertEqual(res_auto.status_code, 200)
        self.assertEqual(res_auto.json()["broadcast_standard"], "50hz")
        self.assertEqual(res_auto.json()["default_decklink_format"], "")

        res_bad = self.client.post(
            "/settings",
            json={"broadcast_standard": "24hz"},
        )
        self.assertEqual(res_bad.status_code, 400)


class TestKioskCacheHygiene(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()
        self.pm = ProcessManager(self.Session)
        self.tmpdir = tempfile.mkdtemp(prefix="kiosk_cache_test_")
        self.profile_dirs_to_clean = []

        self.desktop = Service(
            name="Virtual Desktop 50Hz",
            type="service",
            service_type="desktop",
            status="running",
            config={
                "desktop_config": {
                    "display_num": 99,
                    "resolution": "1920x1080",
                    "framerate": 25,
                    "vnc_port": 5999,
                }
            },
        )
        self.cache_storage = Storage(
            name="Test Kiosk Cache",
            type="cache",
            path=self.tmpdir,
            is_default=True,
        )
        self.db.add(self.desktop)
        self.db.add(self.cache_storage)
        self.db.commit()

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        for pdir in self.profile_dirs_to_clean:
            if pdir and os.path.exists(pdir):
                shutil.rmtree(pdir, ignore_errors=True)

    @patch("shutil.which")
    def test_firefox_user_js_caps_disk_and_media_cache(self, mock_which):
        mock_which.return_value = shutil.which("sh") or "/bin/sh"
        kiosk = Service(
            name="Firefox Kiosk",
            type="service",
            service_type="kiosk_browser",
            status="stopped",
            config={
                "kiosk_config": {
                    "engine_id": "firefox",
                    "desktop_service_id": self.desktop.id,
                    "target_source": "https://example.com",
                    "cache_storage_id": self.cache_storage.id,
                    "cache_mode": "custom",
                    "profile_mode": "ephemeral",
                    "gpu_acceleration": "auto",
                }
            },
        )
        self.db.add(kiosk)
        self.db.commit()

        cmd, display_num, profile_dir = self.pm._build_kiosk_cmds(kiosk, self.db)
        self.profile_dirs_to_clean.append(profile_dir)
        self.assertEqual(display_num, 99)
        self.assertTrue(len(cmd) > 0)

        user_js_path = os.path.join(profile_dir, "user.js")
        self.assertTrue(os.path.exists(user_js_path))
        with open(user_js_path, "r", encoding="utf-8") as f:
            user_js = f.read()

        self.assertIn('user_pref("browser.cache.disk.smart_size.enabled", false);', user_js)
        self.assertIn('user_pref("browser.cache.disk.capacity", 102400);', user_js)
        self.assertIn('user_pref("media.cache_size", 51200);', user_js)

    def test_cleanup_kiosk_caches_reclaims_sibling_engine_and_all_on_delete(self):
        kiosk = Service(
            name="Hybrid Engine Kiosk",
            type="service",
            service_type="kiosk_browser",
            status="stopped",
            config={
                "kiosk_config": {
                    "engine_id": "chromium",
                    "desktop_service_id": self.desktop.id,
                    "cache_storage_id": self.cache_storage.id,
                    "cache_mode": "custom",
                }
            },
        )
        self.db.add(kiosk)
        self.db.commit()

        cr_dir = os.path.join(self.tmpdir, f"cr_{kiosk.id}")
        ff_dir = os.path.join(self.tmpdir, f"ff_{kiosk.id}")
        os.makedirs(cr_dir, exist_ok=True)
        os.makedirs(ff_dir, exist_ok=True)

        cr_blob = os.path.join(cr_dir, "data.bin")
        ff_blob = os.path.join(ff_dir, "cache2.bin")
        with open(cr_blob, "wb") as f:
            f.write(b"a" * 1024)
        with open(ff_blob, "wb") as f:
            f.write(b"b" * 2048)

        freed_sibling = self.pm.cleanup_kiosk_caches(kiosk.id, keep_prefix="cr", session=self.db)
        self.assertGreaterEqual(freed_sibling, 2048)
        self.assertFalse(os.path.exists(ff_dir))
        self.assertTrue(os.path.exists(cr_blob))

        freed_clear = self.pm.clear_kiosk_cache(kiosk.id, session=self.db)
        self.assertGreaterEqual(freed_clear, 1024)
        self.assertFalse(os.path.exists(cr_blob))
        self.assertTrue(os.path.exists(cr_dir))

        self.pm.cleanup_kiosk_caches(kiosk.id, keep_prefix=None, session=self.db)
        self.assertFalse(os.path.exists(cr_dir))
        self.assertFalse(os.path.exists(ff_dir))
