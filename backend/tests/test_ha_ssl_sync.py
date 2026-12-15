import asyncio
import datetime
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import NameOID
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import database.db as db_module
import services.cert_manager as cert_manager_module
from core.ha_manager import ha_manager
from core.peer_crypto import PeerCrypto
from core.peer_manager import peer_manager
from core.process_manager import ProcessManager
from core.task_manager import TaskManager
from database.models import (
    Base,
    HATrigger,
    PeerInboundKey,
    PeerRemoteNode,
    Service,
    SystemSettings,
)
from services.cert_manager import CertificateManager


def _generate_self_signed_pair(key_type: str = "rsa", cn: str = "ingest.example.com") -> tuple[bytes, bytes]:
    if key_type == "ecdsa":
        key = ec.generate_private_key(ec.SECP256R1())
    else:
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=60))
        .sign(key, hashes.SHA256())
    )
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    key_pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return cert_pem, key_pem


class _DummyProc:
    def __init__(self, returncode=None):
        self.returncode = returncode


class TestHaSslSync(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test_ha_ssl.db")
        self.certs_dir = os.path.join(self.tmp_dir.name, "certs")
        os.makedirs(self.certs_dir, exist_ok=True)

        self.orig_default_certs = cert_manager_module.DEFAULT_CERTS_DIR
        cert_manager_module.DEFAULT_CERTS_DIR = self.certs_dir

        self.test_engine = create_engine(
            f"sqlite:///{self.db_path}", connect_args={"check_same_thread": False}
        )
        self.TestSession = sessionmaker(autocommit=False, autoflush=False, bind=self.test_engine)

        self.orig_engine = db_module.engine
        self.orig_session = db_module.SessionLocal
        db_module.engine = self.test_engine
        db_module.SessionLocal = self.TestSession

        Base.metadata.create_all(bind=self.test_engine)
        ha_manager.reset_runtime_state()
        ha_manager.configure(self.TestSession, process_manager=None)

        with self.TestSession() as db:
            db.add(SystemSettings(node_name="ha-test-node", ha_node_id="node-1", ha_weight=100))
            db.commit()

    def tearDown(self):
        ha_manager.reset_runtime_state()
        ha_manager.configure(None, process_manager=None)
        cert_manager_module.DEFAULT_CERTS_DIR = self.orig_default_certs
        db_module.engine = self.orig_engine
        db_module.SessionLocal = self.orig_session
        self.test_engine.dispose()
        self.tmp_dir.cleanup()

    def test_validate_keypair_supports_rsa_ecdsa_and_rejects_mismatch(self):
        mgr = CertificateManager(certs_dir=self.certs_dir)
        rsa_cert, rsa_key = _generate_self_signed_pair("rsa", "rsa.example.com")
        ec_cert, ec_key = _generate_self_signed_pair("ecdsa", "ec.example.com")

        self.assertEqual(mgr.validate_keypair(rsa_cert, rsa_key), (True, None))
        self.assertEqual(mgr.validate_keypair(ec_cert, ec_key), (True, None))

        ok_mismatch, err = mgr.validate_keypair(rsa_cert, ec_key)
        self.assertFalse(ok_mismatch)
        self.assertIn("do not match", err or "")

    def test_ssl_renew_skips_cleanly_when_ha_ssl_trigger_is_standby(self):
        with self.TestSession() as db:
            db.add(
                HATrigger(
                    key="vip_primary",
                    name="VIP Ingest",
                    trigger_type="external_signal",
                    hold_off_seconds=0,
                    demote_grace_seconds=0,
                    last_state="standby",
                )
            )
            st = db.query(SystemSettings).first()
            st.ha_ssl_trigger_key = "vip_primary"
            db.commit()
        ha_manager.initialize_triggers_sync()

        tm = TaskManager(db_session_factory=self.TestSession, process_manager=None)
        info_logs = []
        err_logs = []

        with patch.object(CertificateManager, "renew_acme_certificate") as mock_renew:
            asyncio.run(tm._execute_ssl_renew(info_logs.append, err_logs.append))
            mock_renew.assert_not_called()

        self.assertEqual(err_logs, [])
        self.assertTrue(any("STANDBY" in line for line in info_logs))

    def test_inbound_ssl_rpcs_require_ha_consent_403(self):
        token_id, secret_key = PeerCrypto.generate_keypair()
        with self.TestSession() as db:
            db.add(
                PeerInboundKey(
                    alias="peer-no-consent",
                    token_id=token_id,
                    secret_key=secret_key,
                    allow_ha_replication=False,
                    ha_ssl_sync_enabled=True,
                    status="active",
                )
            )
            db.commit()

        cert_pem, key_pem = _generate_self_signed_pair("ecdsa")
        for req_payload in (
            {"action": "HA_SSL_STATUS"},
            {"action": "HA_SSL_PULL"},
            {"action": "HA_SSL_SYNC", "fullchain_pem": cert_pem.decode(), "privkey_pem": key_pem.decode()},
        ):
            enc = PeerCrypto.encrypt_payload(req_payload, secret_key)
            with self.TestSession() as db:
                code, res = peer_manager.handle_inbound_rpc(token_id=token_id, encrypted_pkg=enc, db_session=db)
            self.assertEqual(code, 403)
            self.assertIn("consent", res.get("detail", "").lower())

    def test_inbound_ssl_sync_validates_dedups_installs_and_reloads_only_active_tls_icecast(self):
        token_id, secret_key = PeerCrypto.generate_keypair()
        with self.TestSession() as db:
            db.add(
                HATrigger(
                    key="vip_primary",
                    name="VIP Ingest",
                    trigger_type="external_signal",
                    hold_off_seconds=0,
                    demote_grace_seconds=0,
                    last_state="standby",
                )
            )
            db.add(
                PeerInboundKey(
                    alias="active-master",
                    token_id=token_id,
                    secret_key=secret_key,
                    allow_ha_replication=True,
                    ha_ssl_sync_enabled=True,
                    status="active",
                )
            )
            # Active always_on TLS Icecast service (running) -> SHOULD reload
            tls_active_ice = Service(
                id=501,
                name="Icecast TLS AlwaysOn",
                service_type="icecast_server",
                status="running",
                ha_enabled=True,
                ha_trigger_key="vip_primary",
                ha_policy="always_on",
                config={
                    "icecast_config": {
                        "listen_sockets": [{"bind_address": "0.0.0.0", "port": 8443, "ssl": True}]
                    }
                },
            )
            # Standby master_only TLS Icecast service (stopped) -> MUST NOT be woken up
            tls_standby_ice = Service(
                id=502,
                name="Icecast TLS Standby MasterOnly",
                service_type="icecast_server",
                status="stopped",
                ha_enabled=True,
                ha_trigger_key="vip_primary",
                ha_policy="master_only",
                config={
                    "icecast_config": {
                        "listen_sockets": [{"bind_address": "198.51.100.10", "port": 7001, "ssl": True}]
                    }
                },
            )
            db.add(tls_active_ice)
            db.add(tls_standby_ice)
            db.commit()

        ha_manager.initialize_triggers_sync()

        class _MockProcMgr:
            def __init__(self, session_factory):
                self.session_factory = session_factory
                self.processes = {501: _DummyProc()}
                self.reloaded_ids = []

            async def reload_ssl_services(self, log_fn=None, db_session=None):
                # Mirror real ProcessManager.reload_ssl_services contract using our test DB
                pm = ProcessManager(db_session_factory=self.session_factory)
                pm.processes = dict(self.processes)

                async def _fake_stop(sid, is_restart=False, **kwargs):
                    return True

                async def _fake_start(sid, is_restart=False, **kwargs):
                    self.reloaded_ids.append(sid)
                    return True

                pm.stop_process = _fake_stop
                pm.start_process = _fake_start
                return await pm.reload_ssl_services(log_fn=log_fn, db_session=db_session)

        proc_mgr = _MockProcMgr(self.TestSession)

        # 1) Invalid mismatched keypair -> ERROR, nothing written
        bad_cert, _ = _generate_self_signed_pair("rsa")
        _, bad_key = _generate_self_signed_pair("ecdsa")
        enc_bad = PeerCrypto.encrypt_payload(
            {"action": "HA_SSL_SYNC", "fullchain_pem": bad_cert.decode(), "privkey_pem": bad_key.decode()},
            secret_key,
        )
        with self.TestSession() as db:
            code, res_enc = peer_manager.handle_inbound_rpc(
                token_id=token_id, encrypted_pkg=enc_bad, db_session=db, process_manager=proc_mgr
            )
        self.assertEqual(code, 200)
        res_bad = PeerCrypto.decrypt_payload(res_enc, secret_key)
        self.assertEqual(res_bad["status"], "ERROR")
        self.assertIsNone(CertificateManager(certs_dir=self.certs_dir).get_cert_fingerprint_sha256())

        # 2) Valid keypair -> INSTALLED as acme_replica + reloads ONLY active TLS Icecast 501
        cert_pem, key_pem = _generate_self_signed_pair("ecdsa", "stream.example.com")
        enc_good = PeerCrypto.encrypt_payload(
            {
                "action": "HA_SSL_SYNC",
                "fullchain_pem": cert_pem.decode(),
                "privkey_pem": key_pem.decode(),
                "domain": "stream.example.com",
            },
            secret_key,
        )
        with self.TestSession() as db:
            code, res_enc = peer_manager.handle_inbound_rpc(
                token_id=token_id, encrypted_pkg=enc_good, db_session=db, process_manager=proc_mgr
            )
        self.assertEqual(code, 200)
        res_good = PeerCrypto.decrypt_payload(res_enc, secret_key)
        self.assertEqual(res_good["status"], "INSTALLED")
        self.assertEqual(res_good["mode"], "acme_replica")
        self.assertEqual(CertificateManager(certs_dir=self.certs_dir).get_cert_status()["mode"], "acme_replica")
        self.assertEqual(proc_mgr.reloaded_ids, [501])

        # 3) Identical cert sent again -> UNCHANGED dedup, no duplicate reload
        proc_mgr.reloaded_ids.clear()
        with self.TestSession() as db:
            code, res_enc2 = peer_manager.handle_inbound_rpc(
                token_id=token_id, encrypted_pkg=enc_good, db_session=db, process_manager=proc_mgr
            )
        self.assertEqual(code, 200)
        res_dup = PeerCrypto.decrypt_payload(res_enc2, secret_key)
        self.assertEqual(res_dup["status"], "UNCHANGED")
        self.assertEqual(proc_mgr.reloaded_ids, [])

    def test_push_ssl_to_ha_peers_and_reconnect_pull_catchup(self):
        cert_pem, key_pem = _generate_self_signed_pair("rsa", "cluster.example.com")
        mgr = CertificateManager(certs_dir=self.certs_dir)
        ok, err = mgr.save_custom_cert(cert_pem, key_pem, mode="acme")
        self.assertTrue(ok, err)
        local_sha = mgr.get_cert_fingerprint_sha256()

        tok_ha, sec_ha = PeerCrypto.generate_keypair()
        tok_plain, sec_plain = PeerCrypto.generate_keypair()
        with self.TestSession() as db:
            db.add(
                PeerRemoteNode(
                    name="standby-ha",
                    base_url="http://192.0.2.12:8000",
                    token_id=tok_ha,
                    secret_key=sec_ha,
                    allow_ha_replication=True,
                    ha_ssl_sync_enabled=True,
                )
            )
            db.add(
                PeerRemoteNode(
                    name="plain-peer",
                    base_url="http://192.0.2.99:8000",
                    token_id=tok_plain,
                    secret_key=sec_plain,
                    allow_ha_replication=False,
                    ha_ssl_sync_enabled=False,
                )
            )
            db.commit()

        sent_calls = []

        def _fake_send(db_sess, node_id, payload):
            sent_calls.append((node_id, payload["action"], payload.get("sha256")))
            return True, {"status": "INSTALLED", "sha256": payload.get("sha256")}, None

        with patch.object(peer_manager, "_send_rpc_to_node", side_effect=_fake_send):
            summary = asyncio.run(ha_manager.push_ssl_to_ha_peers())

        self.assertEqual(summary["pushed"], 1)
        self.assertEqual(summary["failed"], 0)
        self.assertEqual(len(sent_calls), 1)
        self.assertEqual(sent_calls[0][1], "HA_SSL_SYNC")
        self.assertEqual(sent_calls[0][2], local_sha)

        # Now test STANDBY reconnect catch-up via DISCOVER_SERVICES -> HA_SSL_PULL
        # Remove local cert so STANDBY lacks the cert
        os.remove(mgr.fullchain_path)
        os.remove(mgr.privkey_path)
        with self.TestSession() as db:
            db.add(
                HATrigger(
                    key="vip_primary",
                    name="VIP Ingest",
                    trigger_type="external_signal",
                    hold_off_seconds=0,
                    demote_grace_seconds=0,
                    last_state="standby",
                )
            )
            st = db.query(SystemSettings).first()
            st.ha_ssl_trigger_key = "vip_primary"
            db.commit()
            standby_peer = db.query(PeerRemoteNode).filter(PeerRemoteNode.name == "standby-ha").first()
            standby_id = standby_peer.id
        ha_manager.initialize_triggers_sync()

        discover_resp = SimpleNamespace(
            status_code=200,
            text="ok",
            json=lambda: PeerCrypto.encrypt_payload(
                {
                    "status": "UNCHANGED",
                    "version": 1,
                    "hash": "abc",
                    "ssl_cert_sha256": "remote_new_sha",
                    "ssl_not_after": None,
                    "ssl_trigger_state": "active",
                },
                sec_ha,
            ),
        )
        pull_payload = {
            "status": "OK",
            "fullchain_pem": cert_pem.decode(),
            "privkey_pem": key_pem.decode(),
            "sha256": local_sha,
            "domain": "cluster.example.com",
        }

        with (
            patch("core.peer_manager.requests.post", return_value=discover_resp),
            patch.object(peer_manager, "_send_rpc_to_node", return_value=(True, pull_payload, None)) as mock_rpc,
            self.TestSession() as db,
        ):
            ok_sync, err_sync = peer_manager.sync_remote_node(standby_id, db)

        self.assertTrue(ok_sync, err_sync)
        mock_rpc.assert_called_once()
        self.assertEqual(mock_rpc.call_args[0][2]["action"], "HA_SSL_PULL")
        self.assertEqual(CertificateManager(certs_dir=self.certs_dir).get_cert_fingerprint_sha256(), local_sha)
        self.assertEqual(CertificateManager(certs_dir=self.certs_dir).get_cert_status()["mode"], "acme_replica")

    def test_manual_ssl_renew_and_sync_now_blocked_on_standby_and_allowed_on_active(self):
        from fastapi.testclient import TestClient
        import main as app_main

        with self.TestSession() as db:
            db.add(
                HATrigger(
                    key="vip_primary",
                    name="Primary VIP",
                    trigger_type="external_signal",
                    hold_off_seconds=0,
                    demote_grace_seconds=0,
                    last_state="standby",
                )
            )
            st = db.query(SystemSettings).first()
            st.ha_ssl_trigger_key = "vip_primary"
            db.commit()
        ha_manager.initialize_triggers_sync()

        def _override_db():
            db = self.TestSession()
            try:
                yield db
            finally:
                db.close()

        app_main.app.dependency_overrides[app_main.get_db] = _override_db
        client = TestClient(app_main.app)
        try:
            with patch.object(CertificateManager, "renew_acme_certificate") as mock_renew:
                r_renew = client.post(
                    "/api/settings/ssl/renew",
                    json={"domain": "stream.example.com", "email": "ops@example.com"},
                )
                mock_renew.assert_not_called()
            self.assertEqual(r_renew.status_code, 409, r_renew.text)
            self.assertEqual(r_renew.json()["detail"]["code"], "HA_STANDBY_BLOCKED")

            with patch.object(ha_manager, "push_ssl_to_ha_peers") as mock_push:
                r_sync_blocked = client.post("/api/ha/ssl/sync-now")
                mock_push.assert_not_called()
            self.assertEqual(r_sync_blocked.status_code, 409, r_sync_blocked.text)
            self.assertEqual(r_sync_blocked.json()["detail"]["code"], "HA_STANDBY_BLOCKED")

            # Promote trigger to ACTIVE -> manual sync-now succeeds (200)
            sig = client.post("/api/ha/triggers/vip_primary/signal", json={"state": "active", "force": True})
            self.assertEqual(sig.status_code, 200, sig.text)
            r_sync_ok = client.post("/api/ha/ssl/sync-now")
            self.assertEqual(r_sync_ok.status_code, 200, r_sync_ok.text)
            self.assertIn("pushed", r_sync_ok.json())
        finally:
            app_main.app.dependency_overrides.clear()


if __name__ == "__main__":
    unittest.main()
