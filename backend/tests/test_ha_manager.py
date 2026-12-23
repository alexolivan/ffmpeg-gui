import os
import sys
import tempfile
import unittest

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import database.db as db_module
from database.models import (
    Base,
    HATrigger,
    PeerInboundKey,
    PeerRemoteNode,
    SchemaInfo,
    Service,
    SoftwareBuild,
    Storage,
    SystemSettings,
)
from database.version import __schema_version__


class TestHaSchemaMigration(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test_ha_schema.db")
        self.test_engine = create_engine(
            f"sqlite:///{self.db_path}", connect_args={"check_same_thread": False}
        )
        self.TestSession = sessionmaker(autocommit=False, autoflush=False, bind=self.test_engine)

        self.orig_engine = db_module.engine
        self.orig_session = db_module.SessionLocal
        db_module.engine = self.test_engine
        db_module.SessionLocal = self.TestSession

    def tearDown(self):
        db_module.engine = self.orig_engine
        db_module.SessionLocal = self.orig_session
        self.test_engine.dispose()
        self.tmp_dir.cleanup()

    def test_schema_version_2_14_0_and_idempotent_migration_from_2_10_0(self):
        self.assertEqual(__schema_version__, "2.14.0")

        # Build an exact 2.10.0 schema by cloning all ORM tables except HA tables & HA-1/HA-2 columns
        from sqlalchemy import MetaData, Table, Column as SAColumn
        ha_service_cols = {
            "ha_enabled", "ha_uuid", "ha_trigger_key", "ha_policy",
            "ha_critical_for_health", "ha_desired_running",
            "ha_revision", "ha_origin_node", "ha_sync_state", "ha_sync_error", "ha_config_hash",
        }
        ha_settings_cols = {"ha_node_id", "ha_weight", "ha_ssl_trigger_key"}
        ha_peer_cols = {"allow_ha_replication", "ha_ssl_sync_enabled", "ha_group", "ha_weight", "node_role"}
        ha_build_cols = {"ha_enabled", "ha_build_uuid", "ha_revision", "ha_sync_state", "ha_sync_error"}
        ha_storage_cols = {"is_ha_shared", "ha_storage_key", "ha_storage_fs_type", "ha_storage_verified_at", "ha_storage_verify_status", "ha_storage_verify_detail"}

        legacy_meta = MetaData()
        for tbl_name, tbl in Base.metadata.tables.items():
            if tbl_name in ("ha_triggers", "ha_edit_locks", "ha_deleted_tombstones"):
                continue
            skip_cols = set()
            if tbl_name == "services":
                skip_cols = ha_service_cols
            elif tbl_name == "system_settings":
                skip_cols = ha_settings_cols
            elif tbl_name in ("peer_inbound_keys", "peer_remote_nodes"):
                skip_cols = ha_peer_cols
            elif tbl_name == "software_builds":
                skip_cols = ha_build_cols
            elif tbl_name == "storages":
                skip_cols = ha_storage_cols
            cols = [
                SAColumn(c.name, c.type, primary_key=c.primary_key, nullable=c.nullable)
                for c in tbl.columns
                if c.name not in skip_cols
            ]
            Table(tbl_name, legacy_meta, *cols)

        legacy_meta.create_all(bind=self.test_engine)
        with self.test_engine.begin() as conn:
            conn.execute(text("INSERT INTO schema_info (version, applied_at) VALUES ('2.10.0', datetime('now'))"))
            conn.execute(text("INSERT INTO system_settings (id, node_name) VALUES (1, 'Legacy Node')"))
            conn.execute(text("INSERT INTO services (id, name, service_type, config, status) VALUES (1, 'LegacySvc', 'ffmpeg_stream', '{}', 'stopped')"))
            conn.execute(text("INSERT INTO peer_inbound_keys (id, alias, token_id, secret_key, status) VALUES (1, 'K1', 't1', 's1', 'active')"))
            conn.execute(text("INSERT INTO peer_remote_nodes (id, name, base_url, token_id, secret_key, status) VALUES (1, 'R1', 'http://10.0.0.2:8000', 't1', 's1', 'offline')"))
            conn.execute(text("INSERT INTO software_builds (id, name, software_type, source_type, version_tag, is_managed, status) VALUES (1, 'Build1', 'ffmpeg', 'compiled', 'n7.1.3', 1, 'ready')"))
            conn.execute(text("INSERT INTO storages (id, name, path, type, is_default) VALUES (1, 'Media1', '/tmp/legacy_media', 'media', 1)"))

        # Run init_db twice to verify idempotency
        db_module.init_db()
        db_module.init_db()

        with self.TestSession() as db:
            latest_ver = db.query(SchemaInfo).order_by(SchemaInfo.id.desc()).first()
            self.assertIsNotNone(latest_ver)
            self.assertEqual(latest_ver.version, "2.14.0")

            bld = db.query(SoftwareBuild).filter(SoftwareBuild.id == 1).first()
            self.assertIsNotNone(bld)
            self.assertFalse(bool(bld.ha_enabled))
            self.assertIsNone(bld.ha_build_uuid)
            self.assertEqual(bld.ha_revision, 0)
            self.assertEqual(bld.ha_sync_state, "synced")

            st_row = db.query(Storage).filter(Storage.id == 1).first()
            self.assertIsNotNone(st_row)
            self.assertFalse(bool(st_row.is_ha_shared))
            self.assertIsNone(st_row.ha_storage_key)
            self.assertEqual(st_row.ha_storage_verify_status, "unverified")

            settings = db.query(SystemSettings).first()
            self.assertIsNotNone(settings)
            self.assertIsNotNone(settings.ha_node_id)
            self.assertGreater(len(settings.ha_node_id), 16)
            self.assertEqual(settings.ha_weight, 100)
            self.assertIsNone(settings.ha_ssl_trigger_key)

            svc = db.query(Service).first()
            self.assertFalse(bool(svc.ha_enabled))
            self.assertIsNone(svc.ha_uuid)
            self.assertIsNone(svc.ha_trigger_key)
            self.assertEqual(svc.ha_policy, "master_only")
            self.assertFalse(bool(svc.ha_critical_for_health))
            self.assertTrue(bool(svc.ha_desired_running))
            self.assertEqual(svc.ha_revision, 0)
            self.assertEqual(svc.ha_sync_state, "synced")

            in_key = db.query(PeerInboundKey).first()
            self.assertFalse(bool(in_key.allow_ha_replication))
            self.assertFalse(bool(in_key.ha_ssl_sync_enabled))
            self.assertEqual(in_key.ha_weight, 100)

            rem = db.query(PeerRemoteNode).first()
            self.assertFalse(bool(rem.allow_ha_replication))
            self.assertFalse(bool(rem.ha_ssl_sync_enabled))
            self.assertEqual(rem.ha_weight, 100)

            # Create HATrigger row cleanly with defaults
            trig = HATrigger(
                key="vip-ingest-public",
                name="Public VIP",
                trigger_type="ip_presence",
                target_ip="203.0.113.10",
                interface_name="ens18",
            )
            db.add(trig)
            db.commit()
            db.refresh(trig)
            self.assertEqual(trig.hold_off_seconds, 3)
            self.assertEqual(trig.demote_grace_seconds, 1)
            self.assertEqual(trig.flap_window_seconds, 300)
            self.assertEqual(trig.flap_threshold, 4)
            self.assertFalse(bool(trig.health_enabled))
            self.assertEqual(trig.last_state, "standby")


class TestHaManagerFsmAndAdvisor(unittest.TestCase):
    def setUp(self):
        from unittest.mock import MagicMock, patch
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test_ha_fsm.db")
        self.test_engine = create_engine(
            f"sqlite:///{self.db_path}", connect_args={"check_same_thread": False}
        )
        self.TestSession = sessionmaker(autocommit=False, autoflush=False, bind=self.test_engine)
        Base.metadata.create_all(bind=self.test_engine)

        from core.ha_manager import HAManager
        self.pm = MagicMock()
        self.pm.pending_restarts = {}
        self.pm.terminal_failures = set()
        self.ha = HAManager()
        self.ha.configure(self.TestSession, self.pm)

    def tearDown(self):
        self.test_engine.dispose()
        self.tmp_dir.cleanup()

    def test_fsm_asymmetric_hysteresis_glitch_absorption_and_flap_dampening(self):
        trig = HATrigger(
            key="vip-lan",
            name="LAN VIP",
            trigger_type="ip_presence",
            target_ip="198.51.100.10",
            hold_off_seconds=3,
            demote_grace_seconds=1,
            flap_window_seconds=300,
            flap_threshold=4,
            last_state="standby",
        )

        # 1. Partial promotion dropped before hold_off=3s -> resets cleanly to standby
        self.assertIsNone(self.ha.evaluate_trigger_tick(trig, True, now_mono=10.0))
        self.assertEqual(self.ha.get_trigger_runtime("vip-lan").runtime_state, "promoting")
        self.assertIsNone(self.ha.evaluate_trigger_tick(trig, False, now_mono=11.5))
        self.assertEqual(self.ha.get_trigger_runtime("vip-lan").runtime_state, "standby")
        self.assertEqual(self.ha.get_trigger_state("vip-lan"), "standby")

        # 2. Full hold_off (3s continuous) promotes STANDBY -> ACTIVE
        self.assertIsNone(self.ha.evaluate_trigger_tick(trig, True, now_mono=20.0))
        self.assertEqual(self.ha.evaluate_trigger_tick(trig, True, now_mono=23.0), ("standby", "active"))
        self.assertEqual(self.ha.get_trigger_state("vip-lan"), "active")

        # 3. Transient loss < demote_grace=1s is absorbed silently
        self.assertIsNone(self.ha.evaluate_trigger_tick(trig, False, now_mono=25.0))
        self.assertEqual(self.ha.get_trigger_runtime("vip-lan").runtime_state, "demoting")
        self.assertIsNone(self.ha.evaluate_trigger_tick(trig, True, now_mono=25.5))
        self.assertEqual(self.ha.get_trigger_runtime("vip-lan").runtime_state, "active")

        # 4. Sustained loss >= 1s demotes cleanly ACTIVE -> STANDBY
        self.assertIsNone(self.ha.evaluate_trigger_tick(trig, False, now_mono=30.0))
        self.assertEqual(self.ha.evaluate_trigger_tick(trig, False, now_mono=31.0), ("active", "standby"))

        # 5. Trigger flap_threshold=4 (currently 2 transitions recorded: 23.0, 31.0)
        self.ha.evaluate_trigger_tick(trig, True, now_mono=40.0)
        self.assertEqual(self.ha.evaluate_trigger_tick(trig, True, now_mono=43.0), ("standby", "active"))  # #3
        self.ha.evaluate_trigger_tick(trig, False, now_mono=50.0)
        self.assertEqual(self.ha.evaluate_trigger_tick(trig, False, now_mono=51.0), ("active", "standby"))  # #4 -> FLAPPING

        rt = self.ha.get_trigger_runtime("vip-lan")
        self.assertTrue(rt.is_flapping)
        # Dampened hold_off = min(max(3*2, 10), 30) = 10s
        self.assertEqual(rt.effective_hold_off, 10)

        # Re-promotion at +3s must NOT promote yet while flapping
        self.ha.evaluate_trigger_tick(trig, True, now_mono=60.0)
        self.assertIsNone(self.ha.evaluate_trigger_tick(trig, True, now_mono=63.0))
        self.assertEqual(self.ha.evaluate_trigger_tick(trig, True, now_mono=70.0), ("standby", "active"))

        # CRITICAL: Demotion is NEVER delayed by dampening (still 1s)
        self.assertIsNone(self.ha.evaluate_trigger_tick(trig, False, now_mono=80.0))
        self.assertEqual(self.ha.evaluate_trigger_tick(trig, False, now_mono=81.0), ("active", "standby"))

        # 6. After flap_window=300s passes with no transitions, flapping clears
        self.assertIsNone(self.ha.evaluate_trigger_tick(trig, False, now_mono=400.0))
        self.assertFalse(rt.is_flapping)
        self.assertEqual(rt.effective_hold_off, 3)

    def test_healthcheck_disabled_transient_terminal_and_critical_flags(self):
        with self.TestSession() as db:
            trig = HATrigger(key="vip-pub", name="Pub", trigger_type="ip_presence", target_ip="203.0.113.10", health_enabled=False)
            crit = Service(id=10, name="Icecast Core", service_type="icecast_server", config={}, status="running", ha_enabled=True, ha_trigger_key="vip-pub", ha_policy="always_on", ha_critical_for_health=True, ha_desired_running=True)
            non_crit = Service(id=11, name="Aux Encoder", service_type="ffmpeg_stream", config={}, status="error", ha_enabled=True, ha_trigger_key="vip-pub", ha_policy="master_only", ha_critical_for_health=False, ha_desired_running=True)
            db.add_all([trig, crit, non_crit])
            db.commit()

            code, _ = self.ha.evaluate_trigger_health(db, "vip-pub")
            self.assertEqual(code, 404)

            trig.health_enabled = True
            db.commit()
            # Non-critical service in error must NOT cause 503
            code, payload = self.ha.evaluate_trigger_health(db, "vip-pub")
            self.assertEqual(code, 200)
            self.assertEqual(payload["status"], "ok")

            # Critical service in transient Watchdog retry -> still 200
            crit.status = "error"
            db.commit()
            self.pm.pending_restarts = {10: object()}
            code, _ = self.ha.evaluate_trigger_health(db, "vip-pub")
            self.assertEqual(code, 200)

            # Critical service terminal failure (no pending restart) -> 503
            self.pm.pending_restarts = {}
            self.pm.terminal_failures = {10}
            code, payload = self.ha.evaluate_trigger_health(db, "vip-pub")
            self.assertEqual(code, 503)
            self.assertEqual(payload["failed_services"][0]["id"], 10)

            # Manually paused critical service (ha_desired_running=False) -> 200
            crit.ha_desired_running = False
            db.commit()
            code, _ = self.ha.evaluate_trigger_health(db, "vip-pub")
            self.assertEqual(code, 200)

    def test_kernel_advisor_detects_multisocket_icecast_always_on_vip_bind(self):
        from unittest.mock import patch
        with self.TestSession() as db:
            trig = HATrigger(key="vip-pub", name="Pub", trigger_type="ip_presence", target_ip="203.0.113.10")
            ice = Service(
                id=20,
                name="Icecast 7000",
                service_type="icecast_server",
                ha_enabled=True,
                ha_trigger_key="vip-pub",
                ha_policy="always_on",
                config={
                    "icecast_config": {
                        "listen_sockets": [
                            {"bind_address": "127.0.0.1", "port": 7000, "ssl": False},
                            {"bind_address": "203.0.113.10", "port": 7000, "ssl": True},
                        ]
                    }
                },
            )
            db.add_all([trig, ice])
            db.commit()

            with patch("core.ha_manager.is_ip_nonlocal_bind_enabled", return_value=False):
                adv = self.ha.get_kernel_advisor(db)
            self.assertEqual(adv["level"], "warning")
            self.assertFalse(adv["ip_nonlocal_bind"])
            self.assertTrue(adv["needs_nonlocal_bind"])
            self.assertEqual(adv["always_on_vip_services"][0]["vip_binds"], ["203.0.113.10"])

            with patch("core.ha_manager.is_ip_nonlocal_bind_enabled", return_value=True):
                adv_ok = self.ha.get_kernel_advisor(db)
            self.assertEqual(adv_ok["level"], "ok")

    def test_render_keepalived_template_respects_health_enabled(self):
        trig = HATrigger(
            key="vip-pub",
            name="Public VIP",
            trigger_type="ip_presence",
            target_ip="203.0.113.10",
            interface_name="ens18",
            health_enabled=False,
        )
        tpl_no_hp = self.ha.render_keepalived_template(trig, priority=120, state="MASTER", gui_port=8000)
        self.assertIn("vrrp_instance VI_VIP_PUB", tpl_no_hp)
        self.assertNotIn("track_script", tpl_no_hp)

        trig.health_enabled = True
        tpl_hp = self.ha.render_keepalived_template(trig, priority=120, state="MASTER", gui_port=8000)
        self.assertIn("vrrp_script chk_ffmpeg_gui_vip_pub", tpl_hp)
        self.assertIn("http://127.0.0.1:8000/api/ha/health/vip-pub", tpl_hp)
        self.assertIn("track_script", tpl_hp)


class TestHaLifecycleGates(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from unittest.mock import patch
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test_ha_lifecycle.db")
        self.test_engine = create_engine(
            f"sqlite:///{self.db_path}", connect_args={"check_same_thread": False}
        )
        self.TestSession = sessionmaker(autocommit=False, autoflush=False, bind=self.test_engine)
        Base.metadata.create_all(bind=self.test_engine)

        self.orig_engine = db_module.engine
        self.orig_session = db_module.SessionLocal
        db_module.engine = self.test_engine
        db_module.SessionLocal = self.TestSession

        import main as app_main
        self.orig_main_session = app_main.SessionLocal
        app_main.SessionLocal = self.TestSession

        from core.ha_manager import ha_manager
        from core.process_manager import ProcessManager
        self.ha = ha_manager
        self.ha.reset_runtime_state()
        self.pm = ProcessManager(self.TestSession)
        self.ha.configure(self.TestSession, self.pm)
        self.app_main = app_main
        self.orig_pm = app_main.process_manager
        app_main.process_manager = self.pm
        app_main.dependency_manager.db_session_factory = self.TestSession
        app_main.dependency_manager.process_manager = self.pm

    def tearDown(self):
        self.app_main.process_manager = self.orig_pm
        self.app_main.SessionLocal = self.orig_main_session
        db_module.engine = self.orig_engine
        db_module.SessionLocal = self.orig_session
        self.ha.reset_runtime_state()
        self.test_engine.dispose()
        self.tmp_dir.cleanup()

    async def test_boot_autostart_and_manual_pause_and_failover_transition(self):
        from unittest.mock import AsyncMock, patch
        from database.models import Storage

        with self.TestSession() as db:
            st = Storage(id=1, name="NAS", path=self.tmp_dir.name, type="media", is_default=True)
            trig = HATrigger(key="vip-rec", name="Rec VIP", trigger_type="external_signal", last_state="standby", hold_off_seconds=0, demote_grace_seconds=0)
            s_armed = Service(
                id=101, name="ArmedMasterOnly", service_type="ffmpeg_stream",
                config={"auto_start": True, "output_config": {"type": "file", "storage_id": 1}},
                ha_enabled=True, ha_trigger_key="vip-rec", ha_policy="master_only", ha_desired_running=True,
            )
            s_paused = Service(
                id=102, name="PausedMasterOnly", service_type="ffmpeg_stream",
                config={"auto_start": True},
                ha_enabled=True, ha_trigger_key="vip-rec", ha_policy="master_only", ha_desired_running=False,
            )
            s_always = Service(
                id=103, name="AlwaysOnSvc", service_type="icecast_server",
                config={"auto_start": True},
                ha_enabled=True, ha_trigger_key="vip-rec", ha_policy="always_on", ha_desired_running=True,
            )
            db.add_all([st, trig, s_armed, s_paused, s_always])
            db.commit()

        self.ha.initialize_triggers_sync()

        # Boot autostart: s_always eligible; s_armed & s_paused skipped on STANDBY
        with self.TestSession() as db:
            self.assertFalse(self.ha.should_service_run_on_boot(db.get(Service, 101))[0])
            self.assertFalse(self.ha.should_service_run_on_boot(db.get(Service, 102))[0])
            self.assertTrue(self.ha.should_service_run_on_boot(db.get(Service, 103))[0])

        # Failover STANDBY -> ACTIVE: starts s_armed (calling media_manager.rescan_storage), leaves s_paused stopped
        self.pm.start_process = AsyncMock()
        self.pm.stop_process = AsyncMock()
        with patch("core.media_manager.rescan_storage", new_callable=AsyncMock) as mock_rescan:
            await self.ha.set_external_signal("vip-rec", "active", force=True)

        self.pm.start_process.assert_awaited_once_with(101, is_restart=False)
        mock_rescan.assert_awaited_once()

        # Return ACTIVE -> STANDBY: stops running s_armed via ha_demotion=True, keeps ha_desired_running=True
        self.pm.processes[101] = object()
        await self.ha.set_external_signal("vip-rec", "standby", force=True)
        self.pm.stop_process.assert_awaited_once_with(101, ha_demotion=True)
        with self.TestSession() as db:
            self.assertTrue(db.get(Service, 101).ha_desired_running)

        # Even if auto_start=False, an armed master_only service MUST start on boot when ACTIVE (and skip when STANDBY)
        with self.TestSession() as db:
            s101 = db.get(Service, 101)
            s101.config = {"auto_start": False, "output_config": {"type": "file", "storage_id": 1}}
            db.commit()
        self.pm.processes.clear()
        self.pm.start_process = AsyncMock()
        with patch("asyncio.sleep", new_callable=AsyncMock):
            # Trigger STANDBY -> only s_always (103) boots
            await self.app_main.auto_start_services()
            called_ids = [c.args[0] for c in self.pm.start_process.await_args_list]
            self.assertEqual(called_ids, [103])

            # Trigger ACTIVE -> both armed master_only (101, even with auto_start=False) and always_on (103) boot; disarmed 102 skips
            await self.ha.set_external_signal("vip-rec", "active", force=True)
            self.pm.start_process.reset_mock()
            await self.app_main.auto_start_services()
            called_ids_active = sorted(c.args[0] for c in self.pm.start_process.await_args_list)
            self.assertEqual(called_ids_active, [101, 103])

    async def test_manual_start_409_stop_pauses_and_peer_lease_and_dep_blocked(self):
        from fastapi.testclient import TestClient
        from core.dependency_manager import dependency_manager
        from core.ha_manager import HaStandbyBlockedError
        from core.peer_crypto import PeerCrypto
        from core.peer_manager import peer_manager

        tok_id, sec_key = PeerCrypto.generate_keypair()
        with self.TestSession() as db:
            db.add(HATrigger(key="vip-1", name="VIP1", trigger_type="external_signal", last_state="standby"))
            db.add(PeerInboundKey(id=1, alias="PeerA", token_id=tok_id, secret_key=sec_key, status="active"))
            db.add(SoftwareBuild(
                id=91, name="HA FFmpeg", software_type="ffmpeg", source_type="compiled",
                version_tag="n7.1.3", status="ready", is_managed=True,
                ha_enabled=True, ha_build_uuid="ha-bld-91", ha_revision=1, ha_sync_state="synced",
            ))
            db.add(Service(
                id=201, name="VIP1 Master", service_type="icecast_server",
                config={}, status="stopped",
                is_shared_with_peers=True, allow_peer_lease=False,
                ha_enabled=True, ha_trigger_key="vip-1", ha_policy="master_only", ha_desired_running=True,
            ))
            db.commit()

        self.ha.initialize_triggers_sync()

        # Override FastAPI get_db dependency for this test
        def _override_db():
            s = self.TestSession()
            try:
                yield s
            finally:
                s.close()

        self.app_main.app.dependency_overrides[self.app_main.get_db] = _override_db
        try:
            client = TestClient(self.app_main.app)

            # 1. File output with always_on must return 400
            bad_resp = client.post(
                "/processes",
                json={
                    "name": "BadRec",
                    "service_type": "ffmpeg_stream",
                    "output_config": {"type": "file"},
                    "ha_enabled": True,
                    "ha_trigger_key": "vip-1",
                    "ha_policy": "always_on",
                },
            )
            self.assertEqual(bad_resp.status_code, 400)

            # 2. Valid HA service forces allow_peer_lease=False and assigns ha_uuid
            ok_resp = client.post(
                "/processes",
                json={
                    "name": "GoodPush",
                    "service_type": "ffmpeg_stream",
                    "ffmpeg_build_id": 91,
                    "allow_peer_lease": True,
                    "ha_enabled": True,
                    "ha_trigger_key": "vip-1",
                    "ha_policy": "master_only",
                },
            )
            self.assertEqual(ok_resp.status_code, 200)
            body = ok_resp.json()
            self.assertFalse(body["allow_peer_lease"])
            self.assertTrue(bool(body["ha_uuid"]))

            # 3. Direct start while STANDBY -> 409 HA_STANDBY_BLOCKED
            start_resp = client.post("/processes/201/start")
            self.assertEqual(start_resp.status_code, 409)
            self.assertEqual(start_resp.json()["detail"]["code"], "HA_STANDBY_BLOCKED")

            # 4. Manual stop sets ha_desired_running=False
            stop_resp = client.post("/processes/201/stop")
            self.assertEqual(stop_resp.status_code, 200)
            with self.TestSession() as db:
                self.assertFalse(db.get(Service, 201).ha_desired_running)

            # 5. Peer ACQUIRE_LEASE RPC rejected on HA STANDBY service
            with self.TestSession() as db:
                in_key = db.query(PeerInboundKey).filter(PeerInboundKey.token_id == tok_id).first()
                enc = PeerCrypto.encrypt_payload({"action": "ACQUIRE_LEASE", "service_id": 201}, in_key.secret_key)
                code, enc_res = peer_manager.handle_inbound_rpc(tok_id, enc, db_session=db, process_manager=self.pm)
                rpc_res = PeerCrypto.decrypt_payload(enc_res, in_key.secret_key)
            self.assertEqual(code, 200)
            self.assertEqual(rpc_res["status"], "ERROR")
            self.assertIn("STANDBY", rpc_res["detail"])

            # 6. DependencyManager refuses auto-starting stopped HA provider
            with self.TestSession() as db:
                db.add(Service(id=299, name="Consumer", service_type="ffmpeg_stream", config={"input_config": {"type": "icecast", "icecast_mode": "local", "provider_service_id": 201}}))
                db.commit()
            with self.assertRaises(HaStandbyBlockedError):
                await dependency_manager.acquire_dependencies("service", 299, allow_auto_start=True)
        finally:
            self.app_main.app.dependency_overrides.clear()

    def test_always_on_signal_email_only_sent_on_active_node(self):
        with self.TestSession() as db:
            db.add(HATrigger(key="vip-sig", name="Sig", trigger_type="external_signal", last_state="standby"))
            db.add(Service(id=301, name="AlwaysOn", service_type="ffmpeg_stream", config={}, ha_enabled=True, ha_trigger_key="vip-sig", ha_policy="always_on"))
            db.add(Service(id=302, name="LocalOnly", service_type="ffmpeg_stream", config={}, ha_enabled=False))
            db.commit()

            self.ha.initialize_triggers_sync()
            s_always = db.get(Service, 301)
            s_local = db.get(Service, 302)
            self.assertFalse(self.ha.should_send_signal_email(s_always))
            self.assertTrue(self.ha.should_send_signal_email(s_local))

            self.ha._runtime["vip-sig"].committed_state = "active"
            self.assertTrue(self.ha.should_send_signal_email(s_always))


class TestHaRestApiRbacAndCli(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test_ha_api.db")
        self.test_engine = create_engine(
            f"sqlite:///{self.db_path}", connect_args={"check_same_thread": False}
        )
        self.TestSession = sessionmaker(autocommit=False, autoflush=False, bind=self.test_engine)

        self.orig_engine = db_module.engine
        self.orig_session = db_module.SessionLocal
        db_module.engine = self.test_engine
        db_module.SessionLocal = self.TestSession
        Base.metadata.create_all(bind=self.test_engine)

        with self.TestSession() as db:
            db.add(SystemSettings(node_name="ha-api-node", ha_node_id="node-uuid-1", ha_weight=150))
            db.commit()

        import main as app_main
        from core.ha_manager import ha_manager as _ha
        self.app_main = app_main
        self.ha = _ha
        self.orig_pm = app_main.process_manager

        class _FakePM:
            def __init__(self, sf):
                self.db_session_factory = sf
                self.processes = {}
                self.terminal_failures = set()
                self.pending_restarts = {}

            async def start_process(self, sid, is_restart=False):
                allowed, reason = _ha.can_service_start(sid)
                if not allowed:
                    from core.ha_manager import HaStandbyBlockedError
                    raise HaStandbyBlockedError(reason)
                with self.db_session_factory() as db:
                    s = db.get(Service, sid)
                    if s:
                        s.status = "running"
                        db.commit()
                self.processes[sid] = object()
                return True

            async def stop_process(self, sid, is_restart=False, stop_origin="manual", ha_demotion=False):
                self.processes.pop(sid, None)
                with self.db_session_factory() as db:
                    s = db.get(Service, sid)
                    if s:
                        s.status = "stopped"
                        db.commit()
                return True

        self.pm = _FakePM(self.TestSession)
        app_main.process_manager = self.pm
        self.ha.reset_runtime_state()
        self.ha.configure(self.TestSession, self.pm)

    def tearDown(self):
        self.app_main.app.dependency_overrides.clear()
        self.app_main.process_manager = self.orig_pm
        self.ha.reset_runtime_state()
        self.ha.configure(None, None)
        db_module.engine = self.orig_engine
        db_module.SessionLocal = self.orig_session
        self.test_engine.dispose()
        self.tmp_dir.cleanup()

    def _get_client(self):
        from fastapi.testclient import TestClient

        def _override_db():
            db = self.TestSession()
            try:
                yield db
            finally:
                db.close()

        self.app_main.app.dependency_overrides[self.app_main.get_db] = _override_db
        return TestClient(self.app_main.app)

    def test_triggers_crud_delete_409_signal_template_health_and_ha_arm(self):
        client = self._get_client()

        # Create external_signal trigger
        c_resp = client.post(
            "/api/ha/triggers",
            json={
                "key": "vip_primary",
                "name": "VIP Ingest",
                "trigger_type": "external_signal",
                "hold_off_seconds": 5,
                "demote_grace_seconds": 1,
                "health_enabled": True,
            },
        )
        self.assertEqual(c_resp.status_code, 200, c_resp.text)
        self.assertEqual(c_resp.json()["last_state"], "standby")

        # Update trigger
        u_resp = client.put("/api/ha/triggers/vip_primary", json={"hold_off_seconds": 3, "demote_grace_seconds": 1})
        self.assertEqual(u_resp.status_code, 200)
        self.assertEqual(u_resp.json()["hold_off_seconds"], 3)

        # Attach service and verify delete -> 409 HA_TRIGGER_IN_USE
        with self.TestSession() as db:
            db.add(
                Service(
                    id=701,
                    name="Critical Icecast",
                    service_type="icecast_server",
                    status="stopped",
                    ha_enabled=True,
                    ha_trigger_key="vip_primary",
                    ha_policy="master_only",
                    ha_critical_for_health=True,
                    ha_desired_running=True,
                    config={},
                )
            )
            db.commit()

        d_409 = client.delete("/api/ha/triggers/vip_primary")
        self.assertEqual(d_409.status_code, 409)
        self.assertEqual(d_409.json()["detail"]["code"], "HA_TRIGGER_IN_USE")

        # Keepalived template + Kernel advisor + HA status
        tpl = client.get("/api/ha/triggers/vip_primary/keepalived-template?virtual_router_id=77&state=MASTER")
        self.assertEqual(tpl.status_code, 200)
        self.assertIn("virtual_router_id 77", tpl.json()["template"])
        self.assertIn("/api/ha/health/vip_primary", tpl.json()["template"])

        adv = client.get("/api/ha/kernel-advisor")
        self.assertEqual(adv.status_code, 200)
        self.assertIn("ip_nonlocal_bind", adv.json())
        self.assertIn("remediation_command", adv.json())

        st_resp = client.get("/api/ha/status")
        self.assertEqual(st_resp.status_code, 200)
        self.assertEqual(st_resp.json()["ha_node_id"], "node-uuid-1")
        self.assertEqual(len(st_resp.json()["triggers"]), 1)

        # Disarm on STANDBY -> stays stopped, ha_desired_running=False; Arm again -> True
        disarm = client.post("/api/processes/701/ha-arm", json={"armed": False})
        self.assertEqual(disarm.status_code, 200)
        self.assertFalse(disarm.json()["ha_desired_running"])
        arm = client.post("/processes/701/ha-arm", json={"armed": True})
        self.assertEqual(arm.status_code, 200)
        self.assertTrue(arm.json()["ha_desired_running"])

        # Signal ACTIVE with force=True
        sig_ok = client.post("/api/ha/triggers/vip_primary/signal", json={"state": "active", "force": True})
        self.assertEqual(sig_ok.status_code, 200)
        self.assertEqual(sig_ok.json()["state"], "active")

        # Health endpoint unauthenticated (whitelist): terminal failure on critical service -> 503
        self.pm.terminal_failures.add(701)
        h_503 = client.get("/api/ha/health/vip_primary")
        self.assertEqual(h_503.status_code, 503)
        self.pm.terminal_failures.clear()
        with self.TestSession() as db:
            db.get(Service, 701).status = "running"
            db.commit()
        h_200 = client.get("/api/ha/health/vip_primary")
        self.assertEqual(h_200.status_code, 200)

        # Detach service -> DELETE succeeds
        with self.TestSession() as db:
            db.delete(db.get(Service, 701))
            db.commit()
        d_ok = client.delete("/api/ha/triggers/vip_primary")
        self.assertEqual(d_ok.status_code, 200)

    def test_disabling_ha_clears_trigger_key_and_allows_trigger_delete(self):
        client = self._get_client()

        c_resp = client.post(
            "/api/ha/triggers",
            json={
                "key": "temp_ext",
                "name": "Temp Trigger",
                "trigger_type": "external_signal",
                "hold_off_seconds": 3,
                "demote_grace_seconds": 1,
            },
        )
        self.assertEqual(c_resp.status_code, 200, c_resp.text)

        with self.TestSession() as db:
            db.add(
                Service(
                    id=702,
                    name="Icecast Temp HA",
                    service_type="icecast_server",
                    status="stopped",
                    ha_enabled=True,
                    ha_trigger_key="temp_ext",
                    ha_policy="master_only",
                    ha_critical_for_health=True,
                    config={},
                )
            )
            db.add(
                Service(
                    id=703,
                    name="Legacy Stale Disabled HA",
                    service_type="icecast_server",
                    status="stopped",
                    ha_enabled=False,
                    ha_trigger_key="temp_ext",
                    ha_policy="master_only",
                    config={},
                )
            )
            db.commit()

        # While active service 702 has ha_enabled=True, delete is blocked (services_count=1, ignores disabled 703)
        blocked = client.delete("/api/ha/triggers/temp_ext")
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(blocked.json()["detail"]["services_count"], 1)

        # Disabling HA on 702 via PUT /api/services/702 clears ha_trigger_key & ha_critical_for_health
        upd = client.put(
            "/api/services/702",
            json={"ha_enabled": False, "ha_trigger_key": None},
        )
        self.assertEqual(upd.status_code, 200, upd.text)
        with self.TestSession() as db:
            svc702 = db.get(Service, 702)
            self.assertFalse(bool(svc702.ha_enabled))
            self.assertIsNone(svc702.ha_trigger_key)
            self.assertFalse(bool(svc702.ha_critical_for_health))

        # Deleting temp_ext now succeeds and scrubs legacy disabled row 703
        d_ok = client.delete("/api/ha/triggers/temp_ext")
        self.assertEqual(d_ok.status_code, 200, d_ok.text)
        with self.TestSession() as db:
            self.assertIsNone(db.get(Service, 703).ha_trigger_key)

    def test_ha_rbac_policy_operator_vs_admin(self):
        from types import SimpleNamespace
        from core.authz import AuthzContext, authorize_http_request

        op_ctx = AuthzContext(
            is_owner=False,
            channel="cloudhub",
            username="tv_op",
            scopes={"dashboard": "monitor", "settings": "none", "processes": {"default": "operate", "services": {"701": "operate"}}},
        )
        admin_ctx = AuthzContext(
            is_owner=False,
            channel="cloudhub",
            username="tv_admin",
            scopes={"dashboard": "admin", "settings": "admin", "processes": {"default": "admin"}},
        )

        def _req(method: str, path: str):
            return SimpleNamespace(method=method, url=SimpleNamespace(path=path))

        with self.TestSession() as db:
            self.assertIsNone(authorize_http_request(_req("GET", "/api/ha/health/vip_primary"), op_ctx, db))
            self.assertIsNone(authorize_http_request(_req("GET", "/api/ha/status"), op_ctx, db))
            self.assertIsNone(authorize_http_request(_req("POST", "/api/processes/701/ha-arm"), op_ctx, db))
            self.assertIsNotNone(authorize_http_request(_req("POST", "/api/ha/triggers"), op_ctx, db))
            self.assertIsNotNone(authorize_http_request(_req("POST", "/api/ha/ssl/sync-now"), op_ctx, db))

            self.assertIsNone(authorize_http_request(_req("POST", "/api/ha/triggers"), admin_ctx, db))
            self.assertIsNone(authorize_http_request(_req("POST", "/api/ha/ssl/sync-now"), admin_ctx, db))

    def test_ffmpeg_gui_ha_cli_stdlib(self):
        import importlib.machinery
        import importlib.util
        import json
        from unittest.mock import patch

        cli_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "bin", "ffmpeg-gui-ha"))
        loader = importlib.machinery.SourceFileLoader("ffmpeg_gui_ha_cli", cli_path)
        spec = importlib.util.spec_from_loader("ffmpeg_gui_ha_cli", loader)
        cli_mod = importlib.util.module_from_spec(spec)
        loader.exec_module(cli_mod)

        # Token resolution from local SQLite
        with self.TestSession() as db:
            st = db.query(SystemSettings).first()
            st.gui_password = "cli-secret-token"
            db.commit()
        self.assertEqual(cli_mod.resolve_gui_token(explicit_db=self.db_path), "cli-secret-token")

        # health -> exit 0 (200), 1 (503), 2 (404)
        with patch.object(cli_mod, "http_request_json", return_value=(200, {"healthy": True})):
            self.assertEqual(cli_mod.main(["--url", "http://127.0.0.1:8000", "health", "vip1"]), 0)
        with patch.object(cli_mod, "http_request_json", return_value=(503, {"healthy": False, "reason": "degraded"})):
            self.assertEqual(cli_mod.main(["--url", "http://127.0.0.1:8000", "health", "vip1"]), 1)
        with patch.object(cli_mod, "http_request_json", return_value=(404, {"reason": "missing"})):
            self.assertEqual(cli_mod.main(["--url", "http://127.0.0.1:8000", "health", "vip1"]), 2)

        # trigger signal + status
        with patch.object(cli_mod, "http_request_json", return_value=(200, {"state": "active", "runtime_state": "active", "transitioned": True})) as m_req:
            rc = cli_mod.main(["--url", "http://127.0.0.1:8000", "--db", self.db_path, "trigger", "vip1", "active", "--force"])
            self.assertEqual(rc, 0)
            self.assertEqual(m_req.call_args[0][1], "/api/ha/triggers/vip1/signal")

        with patch.object(cli_mod, "http_request_json", return_value=(200, {"ha_node_id": "n1", "triggers": []})):
            rc = cli_mod.main(["--url", "http://127.0.0.1:8000", "--db", self.db_path, "--json", "status"])
            self.assertEqual(rc, 0)

    def test_reconcile_service_lifecycle_starts_on_active_and_stops_on_standby(self):
        import asyncio
        from core.ha_manager import TriggerRuntimeState

        with self.TestSession() as db:
            db.add(HATrigger(key="t_act", name="Active", trigger_type="cluster_election", last_state="active"))
            db.add(HATrigger(key="t_stb", name="Standby", trigger_type="cluster_election", last_state="standby"))
            db.add(
                Service(
                    id=401,
                    name="ArmedOnActive",
                    service_type="icecast_server",
                    config={},
                    status="stopped",
                    ha_enabled=True,
                    ha_trigger_key="t_act",
                    ha_policy="master_only",
                    ha_desired_running=True,
                )
            )
            db.add(
                Service(
                    id=402,
                    name="DisarmedOnActive",
                    service_type="icecast_server",
                    config={},
                    status="stopped",
                    ha_enabled=True,
                    ha_trigger_key="t_act",
                    ha_policy="master_only",
                    ha_desired_running=False,
                )
            )
            db.commit()

        self.ha._runtime["t_act"] = TriggerRuntimeState(key="t_act", committed_state="active", runtime_state="active")
        self.ha._runtime["t_stb"] = TriggerRuntimeState(key="t_stb", committed_state="standby", runtime_state="standby")

        async def _run():
            r_start = await self.ha.reconcile_service_lifecycle(401)
            self.assertEqual(r_start, "started")
            with self.TestSession() as db:
                self.assertEqual(db.get(Service, 401).status, "running")

            # Disarmed service MUST NOT start even on ACTIVE trigger
            r_disarmed = await self.ha.reconcile_service_lifecycle(402)
            self.assertEqual(r_disarmed, "noop")
            with self.TestSession() as db:
                self.assertEqual(db.get(Service, 402).status, "stopped")

            # Moving running service to STANDBY trigger stops it with ha_demotion
            with self.TestSession() as db:
                s = db.get(Service, 401)
                s.ha_trigger_key = "t_stb"
                db.commit()
            r_stop = await self.ha.reconcile_service_lifecycle(401)
            self.assertEqual(r_stop, "stopped")
            with self.TestSession() as db:
                s = db.get(Service, 401)
                self.assertEqual(s.status, "stopped")
                self.assertTrue(s.ha_desired_running)

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
