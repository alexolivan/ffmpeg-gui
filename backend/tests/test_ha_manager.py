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


if __name__ == "__main__":
    unittest.main()
