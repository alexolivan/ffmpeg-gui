"""Tests for DHCP-resilient Quorator witness UDP beacon discovery and encrypted witness-announce."""

import os
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import database.db as db_module
from core.peer_crypto import PeerCrypto
from core.peer_manager import peer_manager
from database.models import Base, PeerRemoteNode, SystemSettings


class Ha3bQuoratorDiscoverySuite(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test_ha3b.db")
        self.test_engine = create_engine(
            f"sqlite:///{self.db_path}", connect_args={"check_same_thread": False}
        )
        self.TestSession = sessionmaker(autocommit=False, autoflush=False, bind=self.test_engine)

        self.orig_engine = db_module.engine
        self.orig_session = db_module.SessionLocal
        db_module.engine = self.test_engine
        db_module.SessionLocal = self.TestSession

        Base.metadata.create_all(bind=self.test_engine)
        db_module.init_db()

        self.token_id, self.secret_key = PeerCrypto.generate_keypair()
        with self.TestSession() as db:
            db.add(SystemSettings(id=1, node_name="node-a", ha_node_id="node-uuid-a", ha_weight=100))
            db.add(
                PeerRemoteNode(
                    id=1,
                    name="Quorator-Desktop",
                    base_url="https://192.168.100.10:9443",
                    token_id=self.token_id,
                    secret_key=self.secret_key,
                    node_role="voter_only",
                    status="offline",
                )
            )
            db.commit()

        peer_manager._witness_beacon_last_probe.clear()

    def tearDown(self):
        peer_manager._witness_beacon_last_probe.clear()
        db_module.engine = self.orig_engine
        db_module.SessionLocal = self.orig_session
        self.test_engine.dispose()
        self.tmp_dir.cleanup()

    def test_01_udp_beacon_verifies_via_encrypted_ping_and_updates_base_url(self):
        payload = {
            "app": "ffmpeg-gui-quorator",
            "protocol_version": 1,
            "node_id": "witness-uuid-1",
            "name": "Quorator-Desktop",
            "scheme": "https",
            "port": 9443,
            "ips": ["192.168.100.185"],
            "token_ids": [self.token_id],
        }
        calls = []

        def _fake_ping(base_url, token_id, secret_key, body, timeout=3):
            calls.append((base_url, token_id, body))
            return True, {
                "status": "OK",
                "protocol_version": 2,
                "ha_node_id": "witness-uuid-1",
                "node_role": "voter_only",
            }, None

        with self.TestSession() as db, patch.object(
            peer_manager, "_send_encrypted_rpc_direct", side_effect=_fake_ping
        ), patch("core.audit_logger.audit_logger.log") as mock_audit:
            res = peer_manager.handle_quorator_beacon(db, payload, "192.168.100.185")
            self.assertEqual(len(res), 1)
            self.assertTrue(res[0]["updated"])
            self.assertEqual(res[0]["base_url"], "https://192.168.100.185:9443")

            node = db.get(PeerRemoteNode, 1)
            self.assertEqual(node.base_url, "https://192.168.100.185:9443")
            self.assertEqual(node.status, "online")
            self.assertEqual(calls[0][2], {"action": "PING"})
            mock_audit.assert_called_once()
            self.assertEqual(mock_audit.call_args.kwargs["action"], "HA_WITNESS_ENDPOINT_UPDATED")
            self.assertEqual(mock_audit.call_args.kwargs["channel"], "system")

    def test_02_spoofed_beacon_rejected_when_ping_fails_or_role_wrong(self):
        payload = {
            "app": "ffmpeg-gui-quorator",
            "protocol_version": 1,
            "node_id": "witness-uuid-1",
            "scheme": "https",
            "port": 9443,
            "ips": ["10.99.99.99"],
            "token_ids": [self.token_id],
        }
        with self.TestSession() as db, patch.object(
            peer_manager,
            "_send_encrypted_rpc_direct",
            return_value=(True, {"status": "OK", "node_role": "member", "ha_node_id": "evil"}, None),
        ):
            res = peer_manager.handle_quorator_beacon(db, payload, "10.99.99.99")
            self.assertEqual(res, [])
            node = db.get(PeerRemoteNode, 1)
            self.assertEqual(node.base_url, "https://192.168.100.10:9443")
            self.assertEqual(node.status, "offline")

    def test_03_encrypted_witness_announce_endpoint_and_auth_errors(self):
        import main as app_main

        with patch("core.ha_manager.ha_manager.start_monitor_loop", return_value=None), patch(
            "core.ha_manager.ha_manager.stop_monitor_loop", return_value=None
        ):
            client = TestClient(app_main.app)

            # Wrong token -> 401
            bad_pkg = PeerCrypto.encrypt_payload({"action": "HA_WITNESS_ANNOUNCE"}, self.secret_key)
            r_bad_tok = client.post(
                "/api/peer-federation/v1/witness-announce",
                json=bad_pkg,
                headers={"X-Peer-Key-ID": "fgp_k_unknown"},
            )
            self.assertEqual(r_bad_tok.status_code, 401)

            # Wrong action -> 403
            wrong_act_pkg = PeerCrypto.encrypt_payload({"action": "PING"}, self.secret_key)
            r_bad_act = client.post(
                "/api/peer-federation/v1/witness-announce",
                json=wrong_act_pkg,
                headers={"X-Peer-Key-ID": self.token_id},
            )
            self.assertEqual(r_bad_act.status_code, 403)

            # Valid encrypted announce -> verifies via PING -> updates base_url -> encrypted 200
            ok_pkg = PeerCrypto.encrypt_payload(
                {
                    "action": "HA_WITNESS_ANNOUNCE",
                    "node_id": "witness-uuid-1",
                    "scheme": "https",
                    "port": 9443,
                    "ips": ["192.168.100.200"],
                },
                self.secret_key,
            )
            with patch.object(
                peer_manager,
                "_send_encrypted_rpc_direct",
                return_value=(
                    True,
                    {"status": "OK", "node_role": "voter_only", "ha_node_id": "witness-uuid-1"},
                    None,
                ),
            ):
                r_ok = client.post(
                    "/api/peer-federation/v1/witness-announce",
                    json=ok_pkg,
                    headers={"X-Peer-Key-ID": self.token_id},
                )
            self.assertEqual(r_ok.status_code, 200, r_ok.text)
            dec = PeerCrypto.decrypt_payload(r_ok.json(), self.secret_key)
            self.assertEqual(dec["status"], "OK")
            self.assertTrue(dec["updated"])
            self.assertEqual(dec["base_url"], "https://192.168.100.200:9443")

            # PUT /api/peers/remote-nodes/{id} allows updating base_url
            r_put = client.put(
                "/api/peers/remote-nodes/1",
                json={"base_url": "https://quorator.local:9443/"},
            )
            self.assertEqual(r_put.status_code, 200, r_put.text)
            self.assertEqual(r_put.json()["base_url"], "https://quorator.local:9443")

    def test_04_witness_online_offline_audit_transitions_only(self):
        class _FakeResp:
            def __init__(self, status_code, body):
                self.status_code = status_code
                self._body = body
                self.text = str(body)

            def json(self):
                return self._body

        ok_resp = _FakeResp(
            200,
            PeerCrypto.encrypt_payload({"status": "OK", "node_role": "voter_only"}, self.secret_key),
        )
        fail_resp = _FakeResp(503, {"detail": "down"})

        with self.TestSession() as db, patch("core.audit_logger.audit_logger.log") as mock_audit:
            # offline -> online logs HA_WITNESS_ONLINE
            with patch("core.peer_manager.requests.post", return_value=ok_resp):
                ok, _ = peer_manager.sync_remote_node(db, 1)
                self.assertTrue(ok)
                # online -> online does NOT emit duplicate log
                ok, _ = peer_manager.sync_remote_node(db, 1)
                self.assertTrue(ok)

            # online -> offline logs HA_WITNESS_OFFLINE
            with patch("core.peer_manager.requests.post", return_value=fail_resp):
                ok, _ = peer_manager.sync_remote_node(db, 1)
                self.assertFalse(ok)
                # offline -> offline does NOT emit duplicate log
                ok, _ = peer_manager.sync_remote_node(db, 1)
                self.assertFalse(ok)

            actions = [c.kwargs["action"] for c in mock_audit.call_args_list]
            self.assertEqual(actions, ["HA_WITNESS_ONLINE", "HA_WITNESS_OFFLINE"])

    def test_05_self_signed_tls_endpoint_cached_after_first_ssl_error(self):
        import requests
        from core import peer_manager as pm_mod

        class _OkResp:
            status_code = 200
            text = "OK"

            def __init__(self, secret_key):
                self._body = PeerCrypto.encrypt_payload({"status": "OK"}, secret_key)

            def json(self):
                return self._body

        base_url = "https://192.168.100.131:9443"
        with pm_mod._SELF_SIGNED_LOCK:
            pm_mod._SELF_SIGNED_ENDPOINTS.discard(base_url)

        calls = []

        def _fake_post(url, json=None, headers=None, timeout=None, verify=True):
            calls.append(verify)
            if verify:
                raise requests.exceptions.SSLError("self-signed cert")
            return _OkResp(self.secret_key)

        with patch("core.peer_manager.requests.post", side_effect=_fake_post):
            ok1, _, _ = peer_manager._send_encrypted_rpc_direct(base_url, self.token_id, self.secret_key, {"action": "PING"})
            ok2, _, _ = peer_manager._send_encrypted_rpc_direct(base_url, self.token_id, self.secret_key, {"action": "PING"})

        self.assertTrue(ok1)
        self.assertTrue(ok2)
        # First call tried verify=True then verify=False; second call went straight to verify=False
        self.assertEqual(calls, [True, False, False])


if __name__ == "__main__":
    unittest.main()
