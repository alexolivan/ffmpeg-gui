"""Automated test suite for HA-3A: cluster_election, voter_only isolation, and step-down."""

import asyncio
import datetime
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import database.db as db_module
from core.ha_election import HAElectionCoordinator, compute_quorum_meta, ha_election_coordinator
from core.ha_manager import ha_manager
from core.ha_parity import compute_cluster_parity, handle_inbound_canary_verify
from core.peer_crypto import PeerCrypto
from core.peer_manager import is_election_voter_peer, is_ha_member_peer, peer_manager
from database.models import (
    Base,
    HATrigger,
    PeerInboundKey,
    PeerRemoteNode,
    SchemaInfo,
    Service,
    Storage,
    SystemSettings,
)


class Ha3aElectionSuite(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test_ha3a.db")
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

        with self.TestSession() as db:
            db.add(
                SystemSettings(
                    id=1,
                    node_name="node-a",
                    ha_node_id="node-uuid-100",
                    ha_weight=100,
                )
            )
            db.commit()

        self.orig_pm = ha_manager.process_manager
        ha_manager.configure(
            db_session_factory=self.TestSession,
            process_manager=None,
            election_coordinator=ha_election_coordinator,
        )
        ha_manager.reset_runtime_state()

    def tearDown(self):
        ha_manager.configure(
            db_session_factory=self.orig_session,
            process_manager=self.orig_pm,
            election_coordinator=ha_election_coordinator,
        )
        ha_manager.reset_runtime_state()
        ha_election_coordinator._voter_leases.clear()
        ha_election_coordinator._elections.clear()
        ha_election_coordinator._voter_events.clear()
        ha_election_coordinator._known_peer_node_ids.clear()
        db_module.engine = self.orig_engine
        db_module.SessionLocal = self.orig_session
        self.test_engine.dispose()
        self.tmp_dir.cleanup()

    def test_01_schema_2_14_0_columns_present(self):
        with self.test_engine.connect() as conn:
            ver = conn.execute(text("SELECT version FROM schema_info ORDER BY id DESC LIMIT 1")).fetchone()
            self.assertEqual(ver[0], "2.14.0")

            trig_cols = [r[1] for r in conn.execute(text("PRAGMA table_info(ha_triggers)")).fetchall()]
            for col in (
                "election_heartbeat_interval_seconds",
                "election_lease_ttl_seconds",
                "election_preempt",
                "election_peer_ids",
            ):
                self.assertIn(col, trig_cols)

            for tbl in ("peer_inbound_keys", "peer_remote_nodes"):
                cols = [r[1] for r in conn.execute(text(f"PRAGMA table_info({tbl})")).fetchall()]
                self.assertIn("node_role", cols)

    def test_02_quorum_meta_warnings_and_validation_invariants(self):
        import main as app_main

        self.assertEqual(compute_quorum_meta(1), (1, "SOLO_ELECTION_NODE"))
        self.assertEqual(compute_quorum_meta(2), (2, "EVEN_QUORUM_NO_FAULT_TOLERANCE"))
        self.assertEqual(compute_quorum_meta(3), (2, None))
        self.assertEqual(compute_quorum_meta(4), (3, "EVEN_QUORUM_NO_FAULT_TOLERANCE"))
        self.assertEqual(compute_quorum_meta(5), (3, None))

        cleaned = app_main._validate_ha_trigger_payload(
            key="studio_el",
            name="Studio Election",
            trigger_type="cluster_election",
            target_ip=None,
            interface_name=None,
            hold_off_seconds=3,
            demote_grace_seconds=1,
            flap_window_seconds=300,
            flap_threshold=4,
            election_heartbeat_interval_seconds=2,
            election_lease_ttl_seconds=10,
            election_preempt=False,
            election_peer_ids=[2, 3, 2],
        )
        self.assertEqual(cleaned["trigger_type"], "cluster_election")
        self.assertEqual(cleaned["election_peer_ids"], [2, 3])
        self.assertFalse(cleaned["election_preempt"])

        # Reject lease_ttl < 3 * heartbeat
        with self.assertRaises(HTTPException) as ctx1:
            app_main._validate_ha_trigger_payload(
                key="bad1",
                name="Bad",
                trigger_type="cluster_election",
                target_ip=None,
                interface_name=None,
                hold_off_seconds=3,
                demote_grace_seconds=1,
                flap_window_seconds=300,
                flap_threshold=4,
                election_heartbeat_interval_seconds=4,
                election_lease_ttl_seconds=10,
            )
        self.assertEqual(ctx1.exception.status_code, 400)

        # Reject lease_ttl <= demote_grace_seconds
        with self.assertRaises(HTTPException) as ctx2:
            app_main._validate_ha_trigger_payload(
                key="bad2",
                name="Bad2",
                trigger_type="cluster_election",
                target_ip=None,
                interface_name=None,
                hold_off_seconds=10,
                demote_grace_seconds=10,
                flap_window_seconds=300,
                flap_threshold=4,
                election_heartbeat_interval_seconds=2,
                election_lease_ttl_seconds=10,
            )
        self.assertEqual(ctx2.exception.status_code, 400)

    def test_03_voter_exclusive_lease_monotonic_ttl_and_stepdown(self):
        coord = HAElectionCoordinator()

        r1 = coord.handle_vote_request(
            {
                "trigger_key": "tx1",
                "candidate_node_id": "node-b",
                "candidate_weight": 100,
                "epoch": 1,
                "lease_ttl_seconds": 10,
                "preempt": False,
            },
            local_node_id="witness-1",
            local_role="voter_only",
            now_mono=100.0,
        )
        self.assertTrue(r1["vote_granted"])
        self.assertEqual(r1["reason"], "LEASE_ACQUIRED")

        # Competing higher-weight node MUST NOT split-brain while lease is active
        r2 = coord.handle_vote_request(
            {
                "trigger_key": "tx1",
                "candidate_node_id": "node-a",
                "candidate_weight": 200,
                "epoch": 1,
                "lease_ttl_seconds": 10,
                "preempt": False,
            },
            local_node_id="witness-1",
            local_role="voter_only",
            now_mono=102.0,
        )
        self.assertFalse(r2["vote_granted"])
        self.assertEqual(r2["reason"], "LEASE_HELD_BY_OTHER")
        self.assertEqual(r2["leader_node_id"], "node-b")

        # Renew by current holder with preempt=False keeps step_down_recommended=False
        r3 = coord.handle_vote_request(
            {
                "trigger_key": "tx1",
                "candidate_node_id": "node-b",
                "candidate_weight": 100,
                "epoch": 1,
                "lease_ttl_seconds": 10,
                "preempt": False,
            },
            local_node_id="witness-1",
            local_role="voter_only",
            now_mono=103.0,
        )
        self.assertTrue(r3["vote_granted"])
        self.assertEqual(r3["reason"], "LEASE_RENEWED")
        self.assertFalse(r3["step_down_recommended"])

        # Renew with preempt=True recommends graceful step-down after superior contender was seen
        r4 = coord.handle_vote_request(
            {
                "trigger_key": "tx1",
                "candidate_node_id": "node-b",
                "candidate_weight": 100,
                "epoch": 1,
                "lease_ttl_seconds": 10,
                "preempt": True,
            },
            local_node_id="witness-1",
            local_role="voter_only",
            now_mono=104.0,
        )
        self.assertTrue(r4["vote_granted"])
        self.assertTrue(r4["step_down_recommended"])

        # Step-down from wrong node is ignored; step-down from leader immediately releases lease
        sd_wrong = coord.handle_stepdown_request({"trigger_key": "tx1", "node_id": "node-a"}, now_mono=104.5)
        self.assertFalse(sd_wrong["released"])

        sd_ok = coord.handle_stepdown_request({"trigger_key": "tx1", "node_id": "node-b"}, now_mono=104.6)
        self.assertTrue(sd_ok["released"])

        # After step-down, node-a immediately acquires without waiting full TTL
        r5 = coord.handle_vote_request(
            {
                "trigger_key": "tx1",
                "candidate_node_id": "node-a",
                "candidate_weight": 200,
                "epoch": 2,
                "lease_ttl_seconds": 10,
            },
            local_node_id="witness-1",
            local_role="voter_only",
            now_mono=105.0,
        )
        self.assertTrue(r5["vote_granted"])
        self.assertEqual(r5["reason"], "LEASE_ACQUIRED")

        # Monotonic TTL expiry allows acquisition once >= 10s elapsed
        r6 = coord.handle_vote_request(
            {
                "trigger_key": "tx1",
                "candidate_node_id": "node-b",
                "candidate_weight": 100,
                "epoch": 3,
                "lease_ttl_seconds": 10,
            },
            local_node_id="witness-1",
            local_role="voter_only",
            now_mono=116.0,
        )
        self.assertTrue(r6["vote_granted"])
        self.assertEqual(r6["reason"], "LEASE_ACQUIRED")

    def test_04_three_voters_cold_start_yield_sticky_master_and_self_fencing(self):
        coord = HAElectionCoordinator()
        v1 = HAElectionCoordinator()
        v2 = HAElectionCoordinator()

        with self.TestSession() as db:
            db.add_all(
                [
                    PeerRemoteNode(
                        id=10,
                        name="Member-High",
                        base_url="http://10.0.0.2:8000",
                        token_id="tok_high",
                        secret_key="sec_high",
                        allow_ha_replication=True,
                        node_role="member",
                        ha_weight=200,
                        status="online",
                        last_seen=datetime.datetime.utcnow(),
                    ),
                    PeerRemoteNode(
                        id=11,
                        name="Quorator-Witness",
                        base_url="http://10.0.0.3:9443",
                        token_id="tok_q",
                        secret_key="sec_q",
                        allow_ha_replication=False,
                        node_role="voter_only",
                        ha_weight=1,
                        status="online",
                        last_seen=datetime.datetime.utcnow(),
                    ),
                ]
            )
            trig = HATrigger(
                key="el_3nodes",
                name="3-Node Election",
                trigger_type="cluster_election",
                hold_off_seconds=3,
                demote_grace_seconds=1,
                election_heartbeat_interval_seconds=2,
                election_lease_ttl_seconds=10,
                election_preempt=False,
            )
            db.add(trig)
            db.commit()

            def _rpc(ps, payload, _timeout):
                target = v1 if ps["id"] == 10 else v2
                role = "member" if ps["id"] == 10 else "voter_only"
                return True, target.handle_vote_request(payload, local_node_id=f"peer-{ps['id']}", local_role=role, now_mono=200.0), None

            # Round 1 cold start: local (weight 100) yields 1 cycle because online member (weight 200) exists
            raw1, preempt1 = coord.evaluate_trigger_election(
                db, trig, "node-uuid-100", 100, "standby", peer_manager, rpc_sender=_rpc, now_mono=200.0
            )
            self.assertFalse(raw1)
            self.assertFalse(preempt1)

            # Suppose high-weight node actually stayed absent after 1 heartbeat cycle -> local wins quorum 3/3!
            raw2, _ = coord.evaluate_trigger_election(
                db, trig, "node-uuid-100", 100, "standby", peer_manager, rpc_sender=_rpc, now_mono=203.0
            )
            self.assertTrue(raw2)
            snap = coord.get_election_snapshot("el_3nodes")
            self.assertEqual(snap["votes_granted"], 3)
            self.assertEqual(snap["quorum_required"], 2)
            self.assertEqual(snap["voters_total"], 3)
            self.assertIsNone(snap["quorum_warning"])

            # Now Member-High comes back and asks v1/v2 for votes -> sticky master retains leases!
            v1_high = v1.handle_vote_request(
                {"trigger_key": "el_3nodes", "candidate_node_id": "peer-10", "candidate_weight": 200, "lease_ttl_seconds": 10},
                local_node_id="peer-10",
                now_mono=204.0,
            )
            v2_high = v2.handle_vote_request(
                {"trigger_key": "el_3nodes", "candidate_node_id": "peer-10", "candidate_weight": 200, "lease_ttl_seconds": 10},
                local_node_id="peer-11",
                local_role="voter_only",
                now_mono=204.0,
            )
            self.assertFalse(v1_high["vote_granted"])
            self.assertFalse(v2_high["vote_granted"])

            # Partition: local loses BOTH peers -> only 1/3 votes (< quorum 2) -> self-fencing!
            def _offline(_ps, _payload, _tout):
                return False, None, "Connection timed out"

            raw3, _ = coord.evaluate_trigger_election(
                db, trig, "node-uuid-100", 100, "active", peer_manager, rpc_sender=_offline, now_mono=206.0
            )
            self.assertFalse(raw3)
            self.assertEqual(coord.get_election_snapshot("el_3nodes")["votes_granted"], 1)

    def test_05_even_two_node_strict_quorum_self_fences_without_witness(self):
        coord = HAElectionCoordinator()
        with self.TestSession() as db:
            db.add(
                PeerRemoteNode(
                    id=20,
                    name="Only-Peer",
                    base_url="http://10.0.0.9:8000",
                    token_id="tok_p",
                    secret_key="sec_p",
                    allow_ha_replication=True,
                    node_role="member",
                    ha_weight=50,
                    status="offline",
                )
            )
            trig = HATrigger(
                key="even_el",
                name="Even Election",
                trigger_type="cluster_election",
                hold_off_seconds=3,
                demote_grace_seconds=1,
                election_heartbeat_interval_seconds=2,
                election_lease_ttl_seconds=10,
                election_preempt=False,
            )
            db.add(trig)
            db.commit()

            def _offline(_ps, _payload, _tout):
                return False, None, "Unreachable"

            raw, _ = coord.evaluate_trigger_election(
                db, trig, "node-uuid-100", 100, "active", peer_manager, rpc_sender=_offline, now_mono=300.0
            )
            self.assertFalse(raw)
            snap = coord.get_election_snapshot("even_el")
            self.assertEqual(snap["voters_total"], 2)
            self.assertEqual(snap["quorum_required"], 2)
            self.assertEqual(snap["quorum_warning"], "EVEN_QUORUM_NO_FAULT_TOLERANCE")

    def test_06_voter_only_complete_isolation_across_token_rpc_and_parity(self):
        token_id, secret_key = PeerCrypto.generate_keypair()
        token = PeerCrypto.create_join_token(
            node_name="Quorator-Desktop",
            endpoint="https://10.0.0.99:9443",
            token_id=token_id,
            secret_key_b64=secret_key,
            role="voter_only",
        )
        parsed = PeerCrypto.parse_join_token(token)
        self.assertEqual(parsed["role"], "voter_only")

        with self.TestSession() as db:
            db.add(
                PeerInboundKey(
                    alias="Witness-Inbound",
                    token_id=token_id,
                    secret_key=secret_key,
                    allow_ha_replication=False,
                    ha_ssl_sync_enabled=False,
                    node_role="voter_only",
                    status="active",
                )
            )
            db.add(
                PeerRemoteNode(
                    name="Witness-Outbound",
                    base_url="https://10.0.0.99:9443",
                    token_id=token_id,
                    secret_key=secret_key,
                    allow_ha_replication=False,
                    ha_ssl_sync_enabled=False,
                    node_role="voter_only",
                    status="online",
                )
            )
            db.commit()

            voter_node = db.query(PeerRemoteNode).filter(PeerRemoteNode.token_id == token_id).first()
            self.assertFalse(is_ha_member_peer(voter_node))
            self.assertTrue(is_election_voter_peer(voter_node))

            # Cluster parity via peer_manager ignores voter_only peers completely (zero warnings even with local HA build)
            from database.models import SoftwareBuild
            db.add(
                SoftwareBuild(
                    name="FFmpeg HA",
                    software_type="ffmpeg",
                    source_type="compiled",
                    version_tag="n7.1.3",
                    is_managed=True,
                    status="ready",
                    ha_enabled=True,
                    ha_build_uuid="b1",
                    ha_revision=1,
                )
            )
            db.commit()
            parity = peer_manager.get_cluster_parity(db, refresh_live=False)
            self.assertEqual(parity["peers"], [])
            self.assertTrue(parity["parity_ok"])
            self.assertEqual(parity["warnings"], [])

            # Shared Canary Probe ignores voter_only peers -> returns no_peers rather than failing against witness
            shared_dir = os.path.join(self.tmp_dir.name, "shared_media")
            os.makedirs(shared_dir, exist_ok=True)
            st = Storage(name="Shared", path=shared_dir, type="media", is_ha_shared=True, ha_storage_key="nfs_main")
            db.add(st)
            db.commit()
            res_canary = handle_inbound_canary_verify  # sanity import
            self.assertTrue(callable(res_canary))
            from core.ha_parity import run_shared_canary_probe
            canary_out = run_shared_canary_probe(
                db,
                st,
                peer_sender=lambda *_a, **_kw: (False, None, "must not be called"),
                origin_node_id="node-uuid-100",
            )
            self.assertEqual(canary_out["status"], "no_peers")

            # Inbound RPC isolation for voter_only token
            def _rpc_call(action: str, extra: dict = None):
                pkg = PeerCrypto.encrypt_payload({"action": action, **(extra or {})}, secret_key)
                c, body = peer_manager.handle_inbound_rpc(db, token_id, pkg)
                if c == 200 and isinstance(body, dict) and "ciphertext" in body:
                    body = PeerCrypto.decrypt_payload(body, secret_key)
                return c, body

            code_ping, res_ping = _rpc_call("PING")
            self.assertEqual(code_ping, 200)
            self.assertEqual(res_ping["protocol_version"], 2)
            self.assertEqual(res_ping["ha_node_id"], "node-uuid-100")

            code_vote, res_vote = _rpc_call(
                "HA_ELECTION_VOTE",
                {"trigger_key": "t1", "candidate_node_id": "remote-w", "candidate_weight": 90, "lease_ttl_seconds": 10},
            )
            self.assertEqual(code_vote, 200)
            self.assertTrue(res_vote["vote_granted"])

            for forbidden in (
                "DISCOVER_SERVICES",
                "HA_SYNC_PUSH",
                "HA_STORAGE_CANARY_VERIFY",
                "HA_SSL_SYNC",
                "HA_BUILD_SYNC",
            ):
                c_forb, _ = _rpc_call(forbidden)
                self.assertEqual(c_forb, 403, f"Expected 403 for voter_only action {forbidden}")

    def test_07_step_down_stops_master_only_service_before_releasing_leases(self):
        with self.TestSession() as db:
            db.add(
                PeerRemoteNode(
                    id=30,
                    name="Witness-Q",
                    base_url="http://10.0.0.50:9443",
                    token_id="tok_w",
                    secret_key="sec_w",
                    node_role="voter_only",
                    status="online",
                )
            )
            db.add(
                HATrigger(
                    key="el_sd",
                    name="StepDown Election",
                    trigger_type="cluster_election",
                    hold_off_seconds=0,
                    demote_grace_seconds=0,
                    election_heartbeat_interval_seconds=2,
                    election_lease_ttl_seconds=10,
                    last_state="active",
                )
            )
            svc = Service(
                name="HA Encoder",
                service_type="ffmpeg_stream",
                config={},
                status="running",
                ha_enabled=True,
                ha_trigger_key="el_sd",
                ha_policy="master_only",
                ha_desired_running=True,
            )
            db.add(svc)
            db.commit()

        call_order = []

        class _FakePm:
            async def stop_process(self, service_id, db=None, **_kw):
                call_order.append(("stop_service", service_id))
                with self.TestSession() as sdb:
                    row = sdb.get(Service, service_id)
                    row.status = "stopped"
                    sdb.commit()

        ha_manager.process_manager = _FakePm()
        ha_manager.initialize_triggers_sync()
        # Simulate that el_sd was active locally
        rt = ha_manager.get_trigger_runtime("el_sd")
        rt.committed_state = "active"
        rt.runtime_state = "active"
        with self.TestSession() as db:
            row = db.query(HATrigger).filter(HATrigger.key == "el_sd").first()
            row.last_state = "active"
            db.commit()

        with patch.object(
            peer_manager,
            "_send_encrypted_rpc_direct",
            side_effect=lambda *_a, **_kw: (call_order.append(("rpc_stepdown", True)), (True, {"status": "OK", "released": True}, None))[1],
        ):
            res = asyncio.run(ha_manager.step_down_trigger("el_sd", actor="admin", reason="manual"))

        self.assertEqual(res["status"], "OK")
        self.assertEqual(res["committed_state"], "standby")
        # Invariant: master_only service MUST stop BEFORE remote HA_ELECTION_STEPDOWN releases witness lease
        self.assertEqual(call_order[0][0], "stop_service")
        self.assertEqual(call_order[1][0], "rpc_stepdown")

    def test_08_rest_endpoints_cluster_election_step_down_and_voter_role(self):
        import main as app_main

        with patch("core.ha_manager.ha_manager.start_monitor_loop", return_value=None), patch(
            "core.ha_manager.ha_manager.stop_monitor_loop", return_value=None
        ):
            client = TestClient(app_main.app)

            # Create voter_only inbound key -> token carries role='voter_only'
            k_res = client.post(
                "/api/peers/inbound-keys",
                json={"alias": "Quorator", "endpoint": "http://10.0.0.80:8000", "node_role": "voter_only", "allow_ha_replication": True},
            )
            self.assertEqual(k_res.status_code, 200, k_res.text)
            k_body = k_res.json()
            self.assertEqual(k_body["node_role"], "voter_only")
            self.assertFalse(k_body["allow_ha_replication"])
            self.assertEqual(PeerCrypto.parse_join_token(k_body["join_token"]).get("role"), "voter_only")

            # Create cluster_election trigger
            t_res = client.post(
                "/api/ha/triggers",
                json={
                    "key": "studio_el",
                    "name": "Studio Election",
                    "trigger_type": "cluster_election",
                    "hold_off_seconds": 3,
                    "demote_grace_seconds": 1,
                    "election_heartbeat_interval_seconds": 2,
                    "election_lease_ttl_seconds": 10,
                    "election_preempt": False,
                },
            )
            self.assertEqual(t_res.status_code, 200, t_res.text)
            t_body = t_res.json()
            self.assertEqual(t_body["trigger_type"], "cluster_election")
            self.assertEqual(t_body["election_lease_ttl_seconds"], 10)
            self.assertFalse(t_body["election_preempt"])

            # Election status endpoint
            s_res = client.get("/api/ha/election/status")
            self.assertEqual(s_res.status_code, 200, s_res.text)
            self.assertEqual(len(s_res.json()["triggers"]), 1)

            # Step-down endpoint
            sd_res = client.post("/api/ha/triggers/studio_el/step-down", json={"reason": "test_api"})
            self.assertEqual(sd_res.status_code, 200, sd_res.text)
            self.assertEqual(sd_res.json()["committed_state"], "standby")

            # RBAC verification: monitor can read /api/ha/election/status, blocked on step-down
            from core.authz import authorize_http_request, AuthzContext
            mon_ctx = AuthzContext(
                is_owner=False,
                username="viewer",
                scopes={"settings": "monitor"},
            )
            with self.TestSession() as rdb:
                req_get = SimpleNamespace(url=SimpleNamespace(path="/api/ha/election/status"), method="GET")
                req_post = SimpleNamespace(url=SimpleNamespace(path="/api/ha/triggers/studio_el/step-down"), method="POST")
                self.assertIsNone(authorize_http_request(req_get, mon_ctx, rdb))
                self.assertIsNotNone(authorize_http_request(req_post, mon_ctx, rdb))

    def test_09_cli_election_status_and_step_down(self):
        import contextlib
        import importlib.machinery
        import importlib.util
        import io

        cli_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "bin", "ffmpeg-gui-ha"))
        loader = importlib.machinery.SourceFileLoader("ffmpeg_gui_ha_cli_3a", cli_path)
        spec = importlib.util.spec_from_loader(loader.name, loader)
        cli = importlib.util.module_from_spec(spec)
        loader.exec_module(cli)

        calls = []

        def _fake_http(base_url, path, method="GET", payload=None, token=None, timeout=5.0):
            calls.append((method, path, payload))
            if path == "/api/ha/election/status":
                return 200, {
                    "ha_node_id": "node-uuid-100",
                    "ha_weight": 100,
                    "triggers": [
                        {
                            "key": "studio_el",
                            "last_state": "active",
                            "election_preempt": False,
                            "election": {
                                "votes_granted": 2,
                                "voters_total": 3,
                                "quorum_required": 2,
                                "leader_node_id": "node-uuid-100",
                            },
                        }
                    ],
                    "voter": {"leases": {}},
                }
            if path == "/api/ha/triggers/studio_el/step-down":
                return 200, {
                    "status": "OK",
                    "committed_state": "standby",
                    "peers": [{"peer_name": "test3", "released": True, "ok": True}],
                }
            return 404, {"detail": "unexpected"}

        with patch.object(cli, "http_request_json", side_effect=_fake_http), patch.object(
            cli, "resolve_gui_token", return_value="tok_test"
        ):
            out_buf = io.StringIO()
            with contextlib.redirect_stdout(out_buf):
                rc1 = cli.main(["--url", "http://127.0.0.1:8000", "election", "status"])
            self.assertEqual(rc1, 0)
            self.assertIn("studio_el", out_buf.getvalue())
            self.assertIn("votes=2/3", out_buf.getvalue())

            sd_buf = io.StringIO()
            with contextlib.redirect_stdout(sd_buf):
                rc2 = cli.main(["--url", "http://127.0.0.1:8000", "election", "step-down", "studio_el"])
            self.assertEqual(rc2, 0)
            self.assertIn("stepped down", sd_buf.getvalue())

        self.assertEqual(calls[0][1], "/api/ha/election/status")
        self.assertEqual(calls[1][:2], ("POST", "/api/ha/triggers/studio_el/step-down"))

    def test_10_poll_once_uses_numeric_ha_weight_and_populates_quorum_meta(self):
        import main as app_main

        _, tok_sec_1 = PeerCrypto.generate_keypair()
        _, tok_sec_2 = PeerCrypto.generate_keypair()

        with self.TestSession() as db:
            settings = db.query(SystemSettings).first()
            settings.node_name = "Test1 (Nvidia-Decklnk)"
            settings.ha_weight = 150
            db.add(
                PeerRemoteNode(
                    id=20,
                    name="Test3 (DeckLnk ASI)",
                    base_url="http://10.0.0.2:8000",
                    token_id="tok_test3",
                    secret_key=tok_sec_1,
                    allow_ha_replication=True,
                    node_role="member",
                    ha_weight=100,
                    status="online",
                    last_seen=datetime.datetime.utcnow(),
                )
            )
            db.add(
                PeerInboundKey(
                    alias="test3_in",
                    token_id="tok_ping_in",
                    secret_key=tok_sec_2,
                    status="active",
                    node_role="member",
                    allow_ha_replication=True,
                )
            )
            db.add(
                HATrigger(
                    key="lab_election",
                    name="Lab Election",
                    trigger_type="cluster_election",
                    hold_off_seconds=0,
                    demote_grace_seconds=0,
                    election_heartbeat_interval_seconds=2,
                    election_lease_ttl_seconds=10,
                    election_preempt=False,
                    last_state="standby",
                )
            )
            db.commit()
            in_key = db.query(PeerInboundKey).filter(PeerInboundKey.token_id == "tok_ping_in").first()
            in_secret = in_key.secret_key

        ha_manager.initialize_triggers_sync()
        sent_vote_payloads = []

        def _fake_rpc(base_url, token_id, secret_key, payload, timeout=2.0):
            sent_vote_payloads.append((payload.get("action"), dict(payload)))
            return (
                True,
                {
                    "status": "OK",
                    "vote_granted": True,
                    "reason": "LEASE_ACQUIRED",
                    "leader_node_id": "node-uuid-100",
                    "epoch": payload.get("epoch", 1),
                    "lease_remaining_seconds": 10.0,
                },
                None,
            )

        with patch.object(peer_manager, "_send_encrypted_rpc_direct", side_effect=_fake_rpc):
            transitions = asyncio.run(ha_manager.poll_once())

        self.assertEqual(len(sent_vote_payloads), 1)
        self.assertEqual(sent_vote_payloads[0][0], "HA_ELECTION_VOTE")
        self.assertEqual(sent_vote_payloads[0][1]["candidate_weight"], 150)
        self.assertIsInstance(sent_vote_payloads[0][1]["candidate_weight"], int)
        self.assertEqual(transitions, [("lab_election", "standby", "active")])

        with patch("core.ha_manager.ha_manager.start_monitor_loop", return_value=None), patch(
            "core.ha_manager.ha_manager.stop_monitor_loop", return_value=None
        ):
            client = TestClient(app_main.app)
            s_res = client.get("/api/ha/election/status")
            self.assertEqual(s_res.status_code, 200, s_res.text)
            body = s_res.json()
            self.assertEqual(body["ha_weight"], 150)
            self.assertIsInstance(body["ha_weight"], int)
            self.assertEqual(len(body["triggers"]), 1)
            el = body["triggers"][0]["election"]
            self.assertEqual(el["votes_granted"], 2)
            self.assertEqual(el["voters_total"], 2)
            self.assertEqual(el["quorum_required"], 2)
            self.assertEqual(el["quorum_warning"], "EVEN_QUORUM_NO_FAULT_TOLERANCE")
            self.assertEqual(el["leader_node_id"], "node-uuid-100")

        # Verify PING RPC also returns numeric ha_weight instead of node_name
        with self.TestSession() as db:
            enc_ping = PeerCrypto.encrypt_payload({"action": "PING"}, in_secret)
            code, resp_enc = peer_manager.handle_inbound_rpc("tok_ping_in", enc_ping, db)
            self.assertEqual(code, 200)
            ping_data = PeerCrypto.decrypt_payload(resp_enc, in_secret)
            self.assertEqual(ping_data["ha_weight"], 150)
            self.assertIsInstance(ping_data["ha_weight"], int)

    def test_11_two_node_simultaneous_split_vote_converges_cleanly(self):
        coord_high = HAElectionCoordinator()
        coord_low = HAElectionCoordinator()
        id_high = "e7860556-5b25-4baa-9f3d-86dd2f997ac0"
        id_low = "cbe15fa0-a3f2-471e-a22c-0b1a3ede9dc5"
        _, sec_a = PeerCrypto.generate_keypair()
        _, sec_b = PeerCrypto.generate_keypair()

        with self.TestSession() as db:
            db.add_all(
                [
                    PeerRemoteNode(
                        id=31,
                        name="test1",
                        base_url="http://10.0.0.1:8000",
                        token_id="tok_high_31",
                        secret_key=sec_a,
                        allow_ha_replication=True,
                        node_role="member",
                        ha_weight=100,
                        status="online",
                        last_seen=datetime.datetime.utcnow(),
                    ),
                    PeerRemoteNode(
                        id=32,
                        name="test3",
                        base_url="http://10.0.0.2:8000",
                        token_id="tok_low_32",
                        secret_key=sec_b,
                        allow_ha_replication=True,
                        node_role="member",
                        ha_weight=100,
                        status="online",
                        last_seen=datetime.datetime.utcnow(),
                    ),
                ]
            )
            trig_high = HATrigger(
                key="lab_election",
                name="Lab Election",
                trigger_type="cluster_election",
                hold_off_seconds=0,
                demote_grace_seconds=0,
                election_heartbeat_interval_seconds=2,
                election_lease_ttl_seconds=10,
                election_preempt=False,
                election_peer_ids=[32],
                last_state="standby",
            )
            db.add(trig_high)
            db.commit()

            trig_low = SimpleNamespace(
                key="lab_election",
                name="Lab Election",
                trigger_type="cluster_election",
                election_heartbeat_interval_seconds=2,
                election_lease_ttl_seconds=10,
                election_preempt=False,
                election_peer_ids=[31],
            )

            # Round 1 (t=100.0): simultaneous start -> both nodes lock themselves first and reject each other
            coord_high.handle_vote_request(
                {"trigger_key": "lab_election", "candidate_node_id": id_high, "candidate_weight": 100, "epoch": 1, "lease_ttl_seconds": 10},
                local_node_id=id_high,
                now_mono=100.0,
            )
            coord_low.handle_vote_request(
                {"trigger_key": "lab_election", "candidate_node_id": id_low, "candidate_weight": 100, "epoch": 1, "lease_ttl_seconds": 10},
                local_node_id=id_low,
                now_mono=100.0,
            )
            denial_from_low = coord_low.handle_vote_request(
                {"trigger_key": "lab_election", "candidate_node_id": id_high, "candidate_weight": 100, "epoch": 1, "lease_ttl_seconds": 10},
                local_node_id=id_low,
                now_mono=100.0,
            )
            denial_from_high = coord_high.handle_vote_request(
                {"trigger_key": "lab_election", "candidate_node_id": id_low, "candidate_weight": 100, "epoch": 1, "lease_ttl_seconds": 10},
                local_node_id=id_high,
                now_mono=100.0,
            )

            raw_h1, _ = coord_high.evaluate_trigger_election(
                db, trig_high, id_high, 100, "standby", peer_manager,
                rpc_sender=lambda *_a: (True, denial_from_low, None), now_mono=100.0,
            )
            raw_l1, _ = coord_low.evaluate_trigger_election(
                db, trig_low, id_low, 100, "standby", peer_manager,
                rpc_sender=lambda *_a: (True, denial_from_high, None), now_mono=100.0,
            )
            self.assertFalse(raw_h1)
            self.assertFalse(raw_l1)
            self.assertEqual(coord_high.get_voter_status(local_node_id=id_high, now_mono=100.0)["leases"], {})
            self.assertEqual(coord_low.get_voter_status(local_node_id=id_low, now_mono=100.0)["leases"], {})
            self.assertNotEqual(coord_high.get_election_snapshot("lab_election")["leader_node_id"], id_high)
            self.assertNotEqual(coord_low.get_election_snapshot("lab_election")["leader_node_id"], id_low)

            # Round 2 (t=102.5): lower-ranked node backs off cleanly; higher-ranked node wins 2/2 quorum
            raw_l2, _ = coord_low.evaluate_trigger_election(
                db, trig_low, id_low, 100, "standby", peer_manager,
                rpc_sender=lambda _ps, p, _t: (True, coord_high.handle_vote_request(p, local_node_id=id_high, now_mono=102.5), None),
                now_mono=102.5,
            )
            self.assertFalse(raw_l2)
            self.assertEqual(coord_low.get_voter_status(local_node_id=id_low, now_mono=102.5)["leases"], {})

            raw_h2, _ = coord_high.evaluate_trigger_election(
                db, trig_high, id_high, 100, "standby", peer_manager,
                rpc_sender=lambda _ps, p, _t: (True, coord_low.handle_vote_request(p, local_node_id=id_low, now_mono=102.5), None),
                now_mono=102.5,
            )
            self.assertTrue(raw_h2)
            snap_h2 = coord_high.get_election_snapshot("lab_election")
            self.assertEqual(snap_h2["votes_granted"], 2)
            self.assertEqual(snap_h2["leader_node_id"], id_high)
            self.assertEqual(
                coord_low.get_voter_status(local_node_id=id_low, now_mono=102.5)["leases"]["lab_election"]["leader_node_id"],
                id_high,
            )

            # Round 3 (t=106.5): after backoff expires, lower node stays STANDBY observing high leader
            raw_l3, _ = coord_low.evaluate_trigger_election(
                db, trig_low, id_low, 100, "standby", peer_manager,
                rpc_sender=lambda _ps, p, _t: (True, coord_high.handle_vote_request(p, local_node_id=id_high, now_mono=106.5), None),
                now_mono=106.5,
            )
            self.assertFalse(raw_l3)
            self.assertEqual(coord_low.get_election_snapshot("lab_election")["leader_node_id"], id_high)

            # Step-down from high node (t=107.0) -> low node cleanly wins quorum at t=109.0
            sd_res = coord_high.initiate_step_down(
                db, trig_high, id_high, peer_manager,
                rpc_sender=lambda _ps, p, _t: (True, coord_low.handle_stepdown_request(p, now_mono=107.0), None),
                now_mono=107.0,
            )
            self.assertEqual(sd_res["status"], "OK")

            raw_l4, _ = coord_low.evaluate_trigger_election(
                db, trig_low, id_low, 100, "standby", peer_manager,
                rpc_sender=lambda _ps, p, _t: (True, coord_high.handle_vote_request(p, local_node_id=id_high, now_mono=109.0), None),
                now_mono=109.0,
            )
            self.assertTrue(raw_l4)
            self.assertEqual(coord_low.get_election_snapshot("lab_election")["votes_granted"], 2)
            self.assertEqual(coord_low.get_election_snapshot("lab_election")["leader_node_id"], id_low)

    def test_readiness_gate_blocks_unready_build_candidacy_but_still_votes(self):
        from database.models import SoftwareBuild

        coord = HAElectionCoordinator()
        with self.TestSession() as db:
            trig = HATrigger(
                key="ready_el",
                name="Readiness Election",
                trigger_type="cluster_election",
                election_heartbeat_interval_seconds=1,
                election_lease_ttl_seconds=10,
            )
            db.add(trig)
            db.flush()

            # Trigger with 0 linked services remains eligible
            raw_empty, preempt_empty = coord.evaluate_trigger_election(
                db, trig, "node-unready", 100, "standby", peer_manager, now_mono=10.0, local_node_name="test5"
            )
            self.assertTrue(raw_empty)
            self.assertFalse(preempt_empty)

            # Link a master_only service pointing to an unready SoftwareBuild
            build = SoftwareBuild(
                name="HA-Pending",
                software_type="icecast2",
                version_tag="2.4.4",
                binary_path="",
                status="pending",
                ha_enabled=True,
                ha_build_uuid="build-pending-uuid",
                ha_revision=1,
                ha_sync_state="not_ready",
            )
            db.add(build)
            db.flush()
            svc = Service(
                name="Icecast-Unready",
                service_type="icecast_server",
                status="stopped",
                config={"icecast_config": {"software_build_id": build.id}},
                ha_enabled=True,
                ha_policy="master_only",
                ha_trigger_key="ready_el",
                ha_uuid="icecast-unready-uuid",
            )
            db.add(svc)
            db.commit()

            audit_events = []
            raw_blocked, want_sd = coord.evaluate_trigger_election(
                db,
                trig,
                "node-unready",
                100,
                "active",
                peer_manager,
                audit_fn=lambda **kw: audit_events.append(kw),
                now_mono=12.0,
                local_node_name="test5",
            )
            self.assertFalse(raw_blocked)
            self.assertTrue(want_sd)
            self.assertEqual(len(audit_events), 1)
            self.assertEqual(audit_events[0]["action"], "HA_ELECTION_CANDIDACY_BLOCKED")
            self.assertIn("not ready", coord.get_election_snapshot("ready_el")["readiness_blocked_reason"])

            # Still grants votes to a healthy peer
            vote_resp = coord.handle_vote_request(
                {
                    "trigger_key": "ready_el",
                    "candidate_node_id": "node-healthy",
                    "candidate_weight": 100,
                    "epoch": 2,
                    "lease_ttl_seconds": 10,
                },
                local_node_id="node-unready",
                now_mono=12.5,
            )
            self.assertTrue(vote_resp["vote_granted"])


if __name__ == "__main__":
    unittest.main()
