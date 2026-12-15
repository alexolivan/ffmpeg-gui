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

    def test_schema_version_2_11_0_and_idempotent_migration_from_2_10_0(self):
        self.assertEqual(__schema_version__, "2.11.0")

        # Build an exact 2.10.0 schema by cloning all ORM tables except ha_triggers & HA-1 columns
        from sqlalchemy import MetaData, Table, Column as SAColumn
        ha_service_cols = {"ha_enabled", "ha_uuid", "ha_trigger_key", "ha_policy", "ha_critical_for_health", "ha_desired_running"}
        ha_settings_cols = {"ha_node_id", "ha_weight", "ha_ssl_trigger_key"}
        ha_peer_cols = {"allow_ha_replication", "ha_ssl_sync_enabled", "ha_group", "ha_weight"}

        legacy_meta = MetaData()
        for tbl_name, tbl in Base.metadata.tables.items():
            if tbl_name == "ha_triggers":
                continue
            skip_cols = set()
            if tbl_name == "services":
                skip_cols = ha_service_cols
            elif tbl_name == "system_settings":
                skip_cols = ha_settings_cols
            elif tbl_name in ("peer_inbound_keys", "peer_remote_nodes"):
                skip_cols = ha_peer_cols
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

        # Run init_db twice to verify idempotency
        db_module.init_db()
        db_module.init_db()

        with self.TestSession() as db:
            latest_ver = db.query(SchemaInfo).order_by(SchemaInfo.id.desc()).first()
            self.assertIsNotNone(latest_ver)
            self.assertEqual(latest_ver.version, "2.11.0")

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
                target_ip="51.210.205.152",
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
            target_ip="10.20.10.80",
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
            trig = HATrigger(key="vip-pub", name="Pub", trigger_type="ip_presence", target_ip="51.210.205.152", health_enabled=False)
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
            trig = HATrigger(key="vip-pub", name="Pub", trigger_type="ip_presence", target_ip="51.210.205.152")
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
                            {"bind_address": "51.210.205.152", "port": 7000, "ssl": True},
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
            self.assertEqual(adv["always_on_vip_services"][0]["vip_binds"], ["51.210.205.152"])

            with patch("core.ha_manager.is_ip_nonlocal_bind_enabled", return_value=True):
                adv_ok = self.ha.get_kernel_advisor(db)
            self.assertEqual(adv_ok["level"], "ok")

    def test_render_keepalived_template_respects_health_enabled(self):
        trig = HATrigger(
            key="vip-pub",
            name="Public VIP",
            trigger_type="ip_presence",
            target_ip="51.210.205.152",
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


if __name__ == "__main__":
    unittest.main()
