import asyncio
import os
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import database.db as db_module
from core.ha_manager import ha_manager
from core.ha_parity import (
    HA_PROBE_PREFIX,
    build_local_parity_snapshot,
    cleanup_stale_ha_probes,
    detect_mount_fs_type,
    handle_inbound_canary_verify,
    run_shared_canary_probe,
)
from core.notification_manager import notification_manager
from core.peer_crypto import PeerCrypto
from core.peer_manager import peer_manager
from database.models import (
    Base,
    HATrigger,
    InstalledSdk,
    MediaAsset,
    MediaFolder,
    PeerInboundKey,
    PeerRemoteNode,
    Service,
    SoftwareBuild,
    Storage,
    SystemSettings,
)


class TestHa2AParityAndCanary(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test_ha2a.db")
        self.test_engine = create_engine(
            f"sqlite:///{self.db_path}", connect_args={"check_same_thread": False}
        )
        self.TestSession = sessionmaker(autocommit=False, autoflush=False, bind=self.test_engine)

        self.orig_engine = db_module.engine
        self.orig_session = db_module.SessionLocal
        self.orig_notif_enabled = notification_manager.config.get("enabled", False)
        db_module.engine = self.test_engine
        db_module.SessionLocal = self.TestSession
        notification_manager.config["enabled"] = True

        def _restore_globals():
            notification_manager.config["enabled"] = self.orig_notif_enabled
            peer_manager._peer_parity_cache.clear()
            ha_manager.reset_runtime_state()
            ha_manager.configure(None, process_manager=None)
            db_module.engine = self.orig_engine
            db_module.SessionLocal = self.orig_session
            self.test_engine.dispose()
            self.tmp_dir.cleanup()

        self.addCleanup(_restore_globals)

        Base.metadata.create_all(bind=self.test_engine)
        ha_manager.reset_runtime_state()
        ha_manager.configure(self.TestSession, process_manager=None)
        peer_manager._peer_parity_cache.clear()

        self.build_root = os.path.join(self.tmp_dir.name, "builds")
        self.sdk_root = os.path.join(self.tmp_dir.name, "sdks")
        self.shared_nas = os.path.join(self.tmp_dir.name, "shared_nas")
        self.local_disk = os.path.join(self.tmp_dir.name, "local_disk")
        for d in (self.build_root, self.sdk_root, self.shared_nas, self.local_disk):
            os.makedirs(d, exist_ok=True)

        with self.TestSession() as db:
            db.add(
                SystemSettings(
                    node_name="ha2a-node",
                    ha_node_id="node-ha2a-uuid",
                    ha_weight=120,
                    broadcast_standard="50hz",
                )
            )
            db.add(Storage(id=1, name="BuildRoot", path=self.build_root, type="build", is_default=True))
            db.add(Storage(id=2, name="SdkRoot", path=self.sdk_root, type="sdk", is_default=True))
            db.add(
                Storage(
                    id=3,
                    name="SharedNAS",
                    path=self.shared_nas,
                    type="media",
                    is_default=False,
                    is_ha_shared=True,
                    ha_storage_key="nas_media",
                )
            )
            db.add(
                Storage(
                    id=4,
                    name="LocalMedia",
                    path=self.local_disk,
                    type="media",
                    is_default=True,
                    is_ha_shared=False,
                )
            )
            db.add(HATrigger(key="vip_main", name="Main VIP", trigger_type="external_signal", last_state="standby"))
            db.commit()

        import main as app_main

        self.app_main = app_main
        self.app_main.app.dependency_overrides[self.app_main.get_db] = self._override_db
        self.addCleanup(self.app_main.app.dependency_overrides.clear)
        self.client = TestClient(self.app_main.app)

    def _override_db(self):
        db = self.TestSession()
        try:
            yield db
        finally:
            db.close()

    def tearDown(self):
        pass

    def test_proc_mounts_parser_shared_vs_local(self):
        mounts_txt = os.path.join(self.tmp_dir.name, "mounts")
        with open(mounts_txt, "w", encoding="utf-8") as fh:
            fh.write("/dev/sda1 / ext4 rw,relatime 0 0\n")
            fh.write(f"198.51.100.50:/export/media {self.shared_nas} nfs4 rw,relatime 0 0\n")
            fh.write(f"/dev/nvme0n1 {self.local_disk} ext4 rw 0 0\n")

        fs_shared, is_sh = detect_mount_fs_type(os.path.join(self.shared_nas, "sub"), mounts_file=mounts_txt)
        self.assertEqual(fs_shared, "nfs4")
        self.assertTrue(is_sh)

        fs_local, is_loc = detect_mount_fs_type(self.local_disk, mounts_file=mounts_txt)
        self.assertEqual(fs_local, "ext4")
        self.assertFalse(is_loc)

    def test_shared_canary_probe_multi_peer_and_cleanup(self):
        # 1. No peers configured -> status='no_peers', zero lingering .tmp files
        with self.TestSession() as db:
            st = db.get(Storage, 3)
            res_none = run_shared_canary_probe(db, st, peer_sender=lambda *a: (True, {}, None), origin_node_id="n1")
        self.assertEqual(res_none["status"], "no_peers")

        # Register 2 HA peers (3 total nodes including self)
        with self.TestSession() as db:
            db.add(PeerRemoteNode(id=10, name="PeerB", base_url="http://192.0.2.2:8000", token_id="tb", secret_key="sb", allow_ha_replication=True))
            db.add(PeerRemoteNode(id=11, name="PeerC", base_url="http://192.0.2.3:8000", token_id="tc", secret_key="sc", allow_ha_replication=True))
            db.commit()

        # PeerB & PeerC share real NAS dir -> verified
        def _sender_all_ok(db_sess, pid, payload):
            with self.TestSession() as p_db:
                res = handle_inbound_canary_verify(
                    p_db,
                    ha_storage_key=payload["ha_storage_key"],
                    probe_id=payload["probe_id"],
                    require_write=True,
                    retries=1,
                    retry_delay=0.0,
                )
            return True, res, None

        with patch.object(peer_manager, "_send_rpc_to_node", side_effect=_sender_all_ok):
            r_ok = self.client.post("/api/ha/storages/3/verify-shared")
        self.assertEqual(r_ok.status_code, 200, r_ok.text)
        body_ok = r_ok.json()
        self.assertEqual(body_ok["status"], "verified")
        self.assertEqual(body_ok["verified_count"], 2)
        self.assertEqual(body_ok["failed_count"], 0)
        self.assertEqual([f for f in os.listdir(self.shared_nas) if f.startswith(HA_PROBE_PREFIX)], [])

        # PeerB sees it, PeerC is on a non-shared disk -> returns missing -> failed (STORAGE_NOT_TRULY_SHARED)
        def _sender_one_missing(db_sess, pid, payload):
            if pid == 10:
                return _sender_all_ok(db_sess, pid, payload)
            return True, {"status": "missing", "ha_storage_key": payload["ha_storage_key"], "fs_type": "ext4", "writable": True}, None

        with patch.object(peer_manager, "_send_rpc_to_node", side_effect=_sender_one_missing):
            r_fail = self.client.post("/api/ha/storages/3/verify-shared")
        self.assertEqual(r_fail.status_code, 200)
        self.assertEqual(r_fail.json()["status"], "failed")
        self.assertEqual(r_fail.json()["code"], "STORAGE_NOT_TRULY_SHARED")
        self.assertEqual([f for f in os.listdir(self.shared_nas) if f.startswith(HA_PROBE_PREFIX)], [])

        # PeerB verified, PeerC unreachable -> partial_offline
        def _sender_partial_offline(db_sess, pid, payload):
            if pid == 10:
                return _sender_all_ok(db_sess, pid, payload)
            return False, None, "Connection refused"

        with patch.object(peer_manager, "_send_rpc_to_node", side_effect=_sender_partial_offline):
            r_part = self.client.post("/api/ha/storages/3/verify-shared")
        self.assertEqual(r_part.status_code, 200)
        self.assertEqual(r_part.json()["status"], "partial_offline")

        # Stale probe cleanup (>300s) removes orphan file and preserves fresh file
        stale = os.path.join(self.shared_nas, f"{HA_PROBE_PREFIX}old.tmp")
        fresh = os.path.join(self.shared_nas, f"{HA_PROBE_PREFIX}fresh.tmp")
        for p in (stale, fresh):
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("{}")
        old_ts = time.time() - 600
        os.utime(stale, (old_ts, old_ts))
        removed = cleanup_stale_ha_probes(self.shared_nas, max_age_seconds=300)
        self.assertEqual(removed, 1)
        self.assertFalse(os.path.exists(stale))
        self.assertTrue(os.path.exists(fresh))
        os.unlink(fresh)

    def test_forge_ha_build_toggle_rpc_sync_and_inverse_service_validation(self):
        ndi_dir = os.path.join(self.sdk_root, "ndi_6_1_1")
        os.makedirs(ndi_dir, exist_ok=True)
        with self.TestSession() as db:
            db.add(
                InstalledSdk(
                    id=1,
                    target_app="ffmpeg",
                    sdk_type="ndi",
                    name="NDI SDK",
                    version="6.1.1",
                    storage_id=2,
                    relative_path="ndi_6_1_1",
                    status="ready",
                )
            )
            db.add(
                SoftwareBuild(
                    id=1,
                    name="System FFmpeg",
                    software_type="ffmpeg",
                    source_type="installed",
                    version_tag="system",
                    is_managed=False,
                    status="ready",
                )
            )
            db.add(
                SoftwareBuild(
                    id=2,
                    name="Broadcast FFmpeg HA",
                    software_type="ffmpeg",
                    source_type="compiled",
                    version_tag="n7.1.3",
                    is_managed=True,
                    status="ready",
                    build_options={"libsrt": True, "srt_version": "1.5.4", "ndi": True},
                    sdk_paths={"ndi": ndi_dir},
                    compiled_snapshot={
                        "software_type": "ffmpeg",
                        "version_tag": "n7.1.3",
                        "build_options": {"libsrt": True, "srt_version": "1.5.4", "ndi": True},
                        "sdk_paths": {"ndi": ndi_dir},
                    },
                )
            )
            db.add(
                SoftwareBuild(
                    id=3,
                    name="Plain Non-HA FFmpeg",
                    software_type="ffmpeg",
                    source_type="compiled",
                    version_tag="n7.1.3",
                    is_managed=True,
                    status="ready",
                )
            )
            db.add(
                MediaFolder(id=10, storage_id=4, name="LocalDir", relative_dir="local", is_system=False, is_owner_folder=True)
            )
            db.add(
                MediaFolder(id=11, storage_id=3, name="SharedDir", relative_dir="shared", is_system=False, is_owner_folder=True)
            )
            db.add(
                MediaAsset(
                    id=100,
                    storage_id=4,
                    folder_id=10,
                    filename="local_logo.png",
                    relative_path="local/local_logo.png",
                    media_kind="image",
                    status="ready",
                )
            )
            db.add(
                MediaAsset(
                    id=101,
                    storage_id=3,
                    folder_id=11,
                    filename="shared_clip.mp4",
                    relative_path="shared/shared_clip.mp4",
                    media_kind="video",
                    status="ready",
                )
            )
            db.commit()

        # 1. System ($PATH) build cannot be marked HA -> 400 HA_BUILD_UNMANAGED_FORBIDDEN
        r_sys = self.client.post("/api/ha/builds/1/toggle-ha", json={"ha_enabled": True})
        self.assertEqual(r_sys.status_code, 400)
        self.assertEqual(r_sys.json()["detail"]["code"], "HA_BUILD_UNMANAGED_FORBIDDEN")

        # 2. Managed compiled build toggles HA -> assigns ha_build_uuid & synced state
        r_tog = self.client.post("/api/ha/builds/2/toggle-ha", json={"ha_enabled": True})
        self.assertEqual(r_tog.status_code, 200, r_tog.text)
        b2 = r_tog.json()
        self.assertTrue(b2["ha_enabled"])
        self.assertTrue(bool(b2["ha_build_uuid"]))
        self.assertEqual(b2["ha_sync_state"], "synced")

        # 3. Strict service HA build enforcement (no default, no non-HA build; desktop exempt)
        r_no_build = self.client.post(
            "/processes",
            json={
                "name": "NoBuildHA",
                "service_type": "ffmpeg_stream",
                "ha_enabled": True,
                "ha_trigger_key": "vip_main",
                "ha_policy": "master_only",
            },
        )
        self.assertEqual(r_no_build.status_code, 400)
        self.assertEqual(r_no_build.json()["detail"]["code"], "HA_BUILD_REQUIRED")

        r_non_ha_build = self.client.post(
            "/processes",
            json={
                "name": "NonHaBuild",
                "service_type": "ffmpeg_stream",
                "ffmpeg_build_id": 3,
                "ha_enabled": True,
                "ha_trigger_key": "vip_main",
                "ha_policy": "master_only",
            },
        )
        self.assertEqual(r_non_ha_build.status_code, 400)
        self.assertEqual(r_non_ha_build.json()["detail"]["code"], "HA_BUILD_NOT_HA")

        # Desktop requires NO SoftwareBuild -> allowed
        r_desk = self.client.post(
            "/api/services",
            json={
                "name": "DesktopHA",
                "service_type": "desktop",
                "config": {"desktop_config": {"display_num": 99, "vnc_port": 5999}},
                "ha_enabled": True,
                "ha_trigger_key": "vip_main",
                "ha_policy": "always_on",
            },
        )
        self.assertEqual(r_desk.status_code, 200, r_desk.text)

        # 4. Strict media shared enforcement across slots (overlay asset on local storage -> 400 HA_MEDIA_NOT_SHARED)
        r_bad_ov = self.client.post(
            "/processes",
            json={
                "name": "BadOverlayHA",
                "service_type": "ffmpeg_stream",
                "ffmpeg_build_id": 2,
                "filter_config": {"overlays": [{"type": "image", "media_asset_id": 100}]},
                "ha_enabled": True,
                "ha_trigger_key": "vip_main",
                "ha_policy": "master_only",
            },
        )
        self.assertEqual(r_bad_ov.status_code, 400)
        self.assertEqual(r_bad_ov.json()["detail"]["code"], "HA_MEDIA_NOT_SHARED")

        # Valid HA stream with shared media input & HA build -> 200, and unmarking build -> 409 HA_BUILD_IN_USE
        r_good = self.client.post(
            "/processes",
            json={
                "name": "GoodStreamHA",
                "service_type": "ffmpeg_stream",
                "ffmpeg_build_id": 2,
                "input_config": {"has_video": True, "has_audio": True, "input1": {"type": "file", "media_asset_id": 101}},
                "ha_enabled": True,
                "ha_trigger_key": "vip_main",
                "ha_policy": "master_only",
            },
        )
        self.assertEqual(r_good.status_code, 200, r_good.text)

        r_in_use = self.client.post("/api/ha/builds/2/toggle-ha", json={"ha_enabled": False})
        self.assertEqual(r_in_use.status_code, 409)
        self.assertEqual(r_in_use.json()["detail"]["code"], "HA_BUILD_IN_USE")

    def test_inbound_ha_build_rpc_consent_sdk_missing_drift_conflict_and_parity(self):
        tok_no, sec_no = PeerCrypto.generate_keypair()
        tok_ok, sec_ok = PeerCrypto.generate_keypair()
        with self.TestSession() as db:
            db.add(PeerInboundKey(alias="NoConsent", token_id=tok_no, secret_key=sec_no, allow_ha_replication=False, status="active"))
            db.add(PeerInboundKey(alias="ClusterPeer", token_id=tok_ok, secret_key=sec_ok, allow_ha_replication=True, status="active"))
            db.add(SoftwareBuild(id=50, name="Existing Local", software_type="ffmpeg", source_type="compiled", version_tag="n7.1.3", status="ready", ha_enabled=False))
            db.commit()

        sample_sync = {
            "action": "HA_BUILD_SYNC",
            "ha_build_uuid": "uuid-remote-1",
            "ha_revision": 1,
            "name": "Remote HA Build",
            "software_type": "ffmpeg",
            "source_type": "compiled",
            "version_tag": "n7.1.3",
            "recipe_snapshot": {"software_type": "ffmpeg", "version_tag": "n7.1.3", "build_options": {"ndi": True}, "sdk_paths": {}},
            "required_sdks": [{"slot": "ndi", "sdk_type": "ndi", "version": "6.1.1", "name": "NDI SDK"}],
        }

        # 1. Without consent -> 403
        enc_no = PeerCrypto.encrypt_payload(sample_sync, sec_no)
        with self.TestSession() as db:
            code_403, _ = peer_manager.handle_inbound_rpc(token_id=tok_no, encrypted_pkg=enc_no, db_session=db)
        self.assertEqual(code_403, 403)

        # 2. With consent & missing NDI SDK -> created as status='pending', ha_sync_state='not_ready'
        enc_ok = PeerCrypto.encrypt_payload(sample_sync, sec_ok)
        with self.TestSession() as db:
            code_ok, res_enc = peer_manager.handle_inbound_rpc(token_id=tok_ok, encrypted_pkg=enc_ok, db_session=db)
        self.assertEqual(code_ok, 200)
        dec = PeerCrypto.decrypt_payload(res_enc, sec_ok)
        self.assertEqual(dec["ha_sync_state"], "not_ready")

        # 3. Colliding name with local non-HA build -> SYNC_CONFLICT without overwriting local build
        conflict_sync = dict(sample_sync, ha_build_uuid="uuid-conflict", name="Existing Local", required_sdks=[])
        enc_conf = PeerCrypto.encrypt_payload(conflict_sync, sec_ok)
        with self.TestSession() as db:
            c2, r2_enc = peer_manager.handle_inbound_rpc(token_id=tok_ok, encrypted_pkg=enc_conf, db_session=db)
            self.assertEqual(c2, 200)
            dec2 = PeerCrypto.decrypt_payload(r2_enc, sec_ok)
            self.assertEqual(dec2["status"], "SYNC_CONFLICT")
            self.assertFalse(bool(db.get(SoftwareBuild, 50).ha_enabled))

        # 4. Parity endpoint reports SMTP + Broadcast Standard mismatch warnings from peer
        with self.TestSession() as db:
            db.add(PeerRemoteNode(id=20, name="Peer60Hz", base_url="http://192.0.2.20:8000", token_id="t20", secret_key="s20", allow_ha_replication=True))
            db.commit()

        peer_snap = {
            "status": "OK",
            "ha_node_id": "remote-node-20",
            "ha_weight": 90,
            "smtp_enabled": False,
            "broadcast_standard": "60hz",
            "ha_builds": [],
            "ha_storages": [],
        }
        with patch.object(peer_manager, "_send_rpc_to_node", return_value=(True, peer_snap, None)):
            p_resp = self.client.get("/api/ha/parity")
        self.assertEqual(p_resp.status_code, 200, p_resp.text)
        pdata = p_resp.json()
        self.assertFalse(pdata["parity_ok"])
        codes = {w["code"] for w in pdata["warnings"]}
        self.assertIn("SMTP_PARITY_WARNING", codes)
        self.assertIn("BROADCAST_STD_MISMATCH_WARNING", codes)
        self.assertIn("HA_STORAGE_UNVERIFIED", codes)
        self.assertIn("HA_BUILD_NOT_READY", codes)

    def test_reconnect_pull_catchup_and_cli_subcommands(self):
        import importlib.util
        import json as _json
        from importlib.machinery import SourceFileLoader

        with self.TestSession() as db:
            db.add(
                PeerRemoteNode(
                    id=30,
                    name="CatchupPeer",
                    base_url="http://192.0.2.30:8000",
                    token_id="t30",
                    secret_key="s30",
                    allow_ha_replication=True,
                )
            )
            db.commit()

        # Reconnect catch-up pulls remote HA build recipes via HA_BUILD_PULL
        pull_response = {
            "status": "OK",
            "builds": [
                {
                    "action": "HA_BUILD_SYNC",
                    "ha_build_uuid": "uuid-catchup-1",
                    "ha_revision": 2,
                    "name": "Catchup HA FFmpeg",
                    "software_type": "ffmpeg",
                    "source_type": "compiled",
                    "version_tag": "n7.1.3",
                    "recipe_snapshot": {
                        "software_type": "ffmpeg",
                        "version_tag": "n7.1.3",
                        "build_options": {"libsrt": True},
                        "sdk_paths": {},
                    },
                    "required_sdks": [],
                }
            ],
        }
        with self.TestSession() as db:
            peer_node = db.get(PeerRemoteNode, 30)
            remote_parity = {
                "ha_builds": [
                    {
                        "ha_build_uuid": "uuid-catchup-1",
                        "ha_revision": 2,
                        "name": "Catchup HA FFmpeg",
                    }
                ]
            }
            with patch.object(peer_manager, "_send_rpc_to_node", return_value=(True, pull_response, None)):
                peer_manager._reconcile_ha_builds_on_peer_sync(db, peer_node, remote_parity)
            pulled = db.query(SoftwareBuild).filter(SoftwareBuild.ha_build_uuid == "uuid-catchup-1").first()
            self.assertIsNotNone(pulled)
            self.assertEqual(pulled.ha_revision, 2)
            self.assertEqual(pulled.ha_sync_state, "not_ready")

        # Smoke test CLI subcommands (builds, verify-storage, parity)
        cli_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "bin", "ffmpeg-gui-ha"))
        loader = SourceFileLoader("ffmpeg_gui_ha_cli", cli_path)
        spec = importlib.util.spec_from_loader(loader.name, loader)
        ha_cli = importlib.util.module_from_spec(spec)
        loader.exec_module(ha_cli)

        calls = []

        def _fake_request(base_url, path, method="GET", payload=None, token=None, timeout=5.0):
            calls.append((method, path))
            if path == "/builds":
                return 200, [{"id": 1, "name": "B1", "software_type": "ffmpeg", "ha_enabled": True, "ha_revision": 2, "ha_sync_state": "synced", "status": "ready"}]
            if path == "/api/settings/storages":
                return 200, [{"id": 3, "name": "SharedNAS", "type": "media", "is_ha_shared": True, "ha_storage_key": "nas_media"}]
            if path == "/api/ha/storages/3/verify-shared":
                return 200, {"status": "verified", "fs_type": "nfs4", "verified_count": 2, "peer_count": 2, "failed_count": 0, "peers": []}
            if path == "/api/ha/parity":
                return 200, {"parity_ok": True, "local": {"ha_node_id": "n1", "ha_weight": 100, "smtp_enabled": True, "broadcast_standard": "50hz"}, "warnings": [], "peers": []}
            return 404, {}

        with patch.object(ha_cli, "http_request_json", side_effect=_fake_request):
            self.assertEqual(ha_cli.main(["builds"]), 0)
            self.assertEqual(ha_cli.main(["verify-storage", "nas_media"]), 0)
            self.assertEqual(ha_cli.main(["parity"]), 0)

        self.assertEqual(
            calls,
            [
                ("GET", "/builds"),
                ("GET", "/api/settings/storages"),
                ("POST", "/api/ha/storages/3/verify-shared"),
                ("GET", "/api/ha/parity"),
            ],
        )

    def test_inbound_ha_build_sync_sets_non_null_install_path_for_migrated_dbs(self):
        from sqlalchemy import text
        from core.ha_parity import apply_inbound_ha_build_sync

        tok_ok, sec_ok = PeerCrypto.generate_keypair()
        with self.TestSession() as db:
            db.add(
                PeerInboundKey(
                    alias="MigratedPeer",
                    token_id=tok_ok,
                    secret_key=sec_ok,
                    allow_ha_replication=True,
                    status="active",
                )
            )
            db.commit()

        # Replicate strict NOT NULL constraint from legacy migrated SQLite DBs on software_builds.install_path
        mig_db_path = os.path.join(self.tmp_dir.name, "migrated_strict.db")
        mig_engine = create_engine(f"sqlite:///{mig_db_path}", connect_args={"check_same_thread": False})
        self.addCleanup(mig_engine.dispose)
        Base.metadata.create_all(bind=mig_engine)
        with mig_engine.begin() as conn:
            conn.execute(text("DROP TABLE software_builds"))
            conn.execute(
                text(
                    """
                    CREATE TABLE software_builds (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        name VARCHAR NOT NULL,
                        software_type VARCHAR NOT NULL DEFAULT 'ffmpeg',
                        source_type VARCHAR NOT NULL DEFAULT 'compiled',
                        version_tag VARCHAR NOT NULL,
                        binary_path VARCHAR,
                        system_path VARCHAR,
                        is_managed BOOLEAN NOT NULL DEFAULT 1,
                        build_options JSON,
                        sdk_paths JSON,
                        install_path VARCHAR NOT NULL,
                        status VARCHAR DEFAULT 'pending',
                        is_default BOOLEAN DEFAULT 0,
                        sources_cleaned BOOLEAN DEFAULT 0,
                        auto_clean BOOLEAN DEFAULT 0,
                        disk_usage_mb FLOAT,
                        build_log_summary VARCHAR,
                        version_output VARCHAR,
                        compiled_snapshot JSON,
                        previous_revision JSON,
                        last_compile_error TEXT,
                        ha_enabled BOOLEAN DEFAULT 0,
                        ha_build_uuid VARCHAR,
                        ha_revision INTEGER DEFAULT 0,
                        ha_sync_state VARCHAR DEFAULT 'synced',
                        ha_sync_error TEXT,
                        created_at DATETIME,
                        built_at DATETIME,
                        storage_id INTEGER
                    )
                    """
                )
            )
        MigSession = sessionmaker(autocommit=False, autoflush=False, bind=mig_engine)
        with MigSession() as mdb:
            mdb.add(Storage(id=1, name="BuildRoot", path=self.build_root, type="build", is_default=True))
            mdb.commit()
            res = apply_inbound_ha_build_sync(
                mdb,
                {
                    "action": "HA_BUILD_SYNC",
                    "ha_build_uuid": "uuid-migrated-icecast",
                    "ha_revision": 1,
                    "name": "HA Estable",
                    "software_type": "icecast2",
                    "source_type": "compiled",
                    "version_tag": "2.5.0",
                    "recipe_snapshot": {"software_type": "icecast2", "version_tag": "2.5.0", "build_options": {}, "sdk_paths": {}},
                    "required_sdks": [],
                },
                peer_label="test1",
            )
            self.assertEqual(res["status"], "INSTALLED")
            created = mdb.query(SoftwareBuild).filter(SoftwareBuild.ha_build_uuid == "uuid-migrated-icecast").first()
            self.assertIsNotNone(created)
            self.assertIsInstance(created.install_path, str)
            self.assertTrue(len(created.install_path) > 0)


if __name__ == "__main__":
    unittest.main()
