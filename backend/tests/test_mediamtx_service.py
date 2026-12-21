import os
import unittest
import yaml
from unittest.mock import MagicMock
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database.models import Base, Service, Storage
from core.process_manager import ProcessManager


class TestMediaMtxService(unittest.TestCase):

    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()
        self.pm = ProcessManager(db_session_factory=self.Session)

        # Create dummy storage
        self.storage = Storage(name="Default HLS", path="/tmp/test_hls", type="hls", is_default=True)
        self.db.add(self.storage)
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def test_build_mediamtx_config_and_cmd(self):
        service = Service(
            name="MediaMTX Test Hub",
            service_type="mediamtx_hub",
            config={
                "mediamtx_config": {
                    "rtsp_enabled": True,
                    "rtsp_port": 8554,
                    "rtmp_enabled": True,
                    "rtmp_port": 1935,
                    "hls_enabled": True,
                    "hls_port": 8888,
                    "hls_storage_id": self.storage.id,
                    "webrtc_enabled": False,
                    "srt_enabled": False,
                    "log_level": "debug"
                }
            }
        )
        self.db.add(service)
        self.db.commit()
        self.db.refresh(service)

        cmd, ephem_path = self.pm._build_mediamtx_config_and_cmd(service, "/usr/local/bin/mediamtx", self.db)
        
        self.assertEqual(cmd[0], "/usr/local/bin/mediamtx")
        self.assertEqual(cmd[1], ephem_path)
        self.assertTrue(os.path.exists(ephem_path))

        # Inspect generated YAML content
        with open(ephem_path, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f)

        self.assertEqual(cfg.get("logLevel"), "debug")
        self.assertTrue(cfg.get("rtsp"))
        self.assertEqual(cfg.get("rtspAddress"), ":8554")
        self.assertTrue(cfg.get("rtmp"))
        self.assertEqual(cfg.get("rtmpAddress"), ":1935")
        self.assertTrue(cfg.get("hls"))
        self.assertEqual(cfg.get("hlsAddress"), ":8888")
        self.assertEqual(cfg.get("hlsSegmentCount"), 7)
        self.assertEqual(cfg.get("hlsSegmentDuration"), "2s")

        # Clean up ephemeral file
        if os.path.exists(ephem_path):
            os.remove(ephem_path)


class TestCreateNonFfmpegServicesAPI(unittest.TestCase):
    def setUp(self):
        os.environ.setdefault("ENV", "test")
        from fastapi.testclient import TestClient
        from sqlalchemy.pool import StaticPool
        import backend.main as app_main

        self.app_main = app_main
        self.engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)

        def _override_get_db():
            db = self.Session()
            try:
                yield db
            finally:
                db.close()

        self.orig_get_db = app_main.app.dependency_overrides.get(app_main.get_db)
        app_main.app.dependency_overrides[app_main.get_db] = _override_get_db
        self.client = TestClient(app_main.app)

    def tearDown(self):
        if self.orig_get_db is not None:
            self.app_main.app.dependency_overrides[self.app_main.get_db] = self.orig_get_db
        else:
            self.app_main.app.dependency_overrides.pop(self.app_main.get_db, None)
        self.engine.dispose()

    def test_create_mediamtx_and_icecast_services_no_unbound_fb_cfg(self):
        res_mtx = self.client.post(
            "/processes",
            json={
                "name": "Test MediaMTX Hub",
                "service_type": "mediamtx_hub",
                "config": {
                    "mediamtx_config": {
                        "rtsp_enabled": True,
                        "rtsp_port": 8554,
                        "rtmp_enabled": True,
                        "rtmp_port": 1935,
                    }
                },
            },
        )
        self.assertEqual(res_mtx.status_code, 200, res_mtx.text)
        self.assertEqual(res_mtx.json()["service_type"], "mediamtx_hub")

        res_ice = self.client.post(
            "/processes",
            json={
                "name": "Test Icecast Hub",
                "service_type": "icecast_server",
                "config": {
                    "icecast_config": {
                        "port": 8001,
                        "hostname": "localhost",
                    }
                },
            },
        )
        self.assertEqual(res_ice.status_code, 200, res_ice.text)
        self.assertEqual(res_ice.json()["service_type"], "icecast_server")


if __name__ == "__main__":
    unittest.main()
