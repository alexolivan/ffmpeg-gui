import asyncio
import datetime
import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import database.db as db_module
from core.ha_manager import ha_manager
from core.ha_parity import build_local_parity_snapshot
from core.ha_replication import (
    LOCK_TTL_SECONDS,
    apply_inbound_ha_service_delete,
    apply_inbound_ha_service_sync,
    apply_inbound_runtime_state_sync,
    compute_ha_service_config_hash,
    evaluate_lock_consensus,
    handle_inbound_ha_lock_acquire,
    handle_inbound_ha_lock_release,
    handle_inbound_ha_lock_renew,
    handle_inbound_preflight,
    resolve_portable_ha_service_locally,
    serialize_ha_service_payload,
)
from core.notification_manager import notification_manager
from core.peer_crypto import PeerCrypto
from core.peer_manager import peer_manager
from database.models import (
    Base,
    HADeletedTombstone,
    HAEditLock,
    HATrigger,
    MediaAsset,
    MediaFolder,
    PeerInboundKey,
    PeerRemoteNode,
    Service,
    ServiceDependency,
    SoftwareBuild,
    Storage,
    SystemSettings,
)


def _load_cli_module():
    import importlib.machinery
    import importlib.util

    cli_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "bin", "ffmpeg-gui-ha"))
    loader = importlib.machinery.SourceFileLoader("ffmpeg_gui_ha_cli_2b", cli_path)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class TestHa2BReplication(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test_ha2b.db")
        self.test_engine = create_engine(
            f"sqlite:///{self.db_path}", connect_args={"check_same_thread": False}
        )
        self.TestSession = sessionmaker(autocommit=False, autoflush=False, bind=self.test_engine)

        self.orig_engine = db_module.engine
        self.orig_session = db_module.SessionLocal
        db_module.engine = self.test_engine
        db_module.SessionLocal = self.TestSession

        def _restore():
            peer_manager._peer_parity_cache.clear()
            ha_manager.reset_runtime_state()
            ha_manager.configure(None, process_manager=None)
            db_module.engine = self.orig_engine
            db_module.SessionLocal = self.orig_session
            self.test_engine.dispose()
            self.tmp_dir.cleanup()

        self.addCleanup(_restore)
        Base.metadata.create_all(bind=self.test_engine)
        ha_manager.configure(self.TestSession, process_manager=None)

        self.media_dir = os.path.join(self.tmp_dir.name, "shared_media")
        os.makedirs(os.path.join(self.media_dir, "clips"), exist_ok=True)
        with self.TestSession() as db:
            db.add(SystemSettings(node_name="node-a", ha_node_id="node-a-uuid", broadcast_standard="50hz"))
            st = Storage(
                name="Shared Media",
                path=self.media_dir,
                type="media",
                is_ha_shared=True,
                ha_storage_key="shared_nfs_media",
                ha_storage_verify_status="verified",
            )
            db.add(st)
            db.flush()
            folder = MediaFolder(storage_id=st.id, name="clips", relative_dir="clips")
            db.add(folder)
            db.flush()
            asset = MediaAsset(
                storage_id=st.id,
                folder_id=folder.id,
                relative_path="clips/bumper.mp4",
                filename="bumper.mp4",
                media_kind="video",
                status="ready",
            )
            overlay_asset = MediaAsset(
                storage_id=st.id,
                folder_id=folder.id,
                relative_path="clips/logo.png",
                filename="logo.png",
                media_kind="image",
                status="ready",
            )
            db.add_all([asset, overlay_asset])

            ff_build = SoftwareBuild(
                name="HA FFmpeg 7",
                software_type="ffmpeg",
                source_type="compiled",
                version_tag="n7.0",
                install_path="/opt/ffmpeg-ha",
                status="ready",
                ha_enabled=True,
                ha_build_uuid="build-ff-ha-uuid",
                ha_revision=1,
                ha_sync_state="synced",
            )
            ice_build = SoftwareBuild(
                name="HA Icecast 2.5",
                software_type="icecast2",
                source_type="compiled",
                version_tag="2.5.0",
                install_path="/opt/icecast-ha",
                status="ready",
                ha_enabled=True,
                ha_build_uuid="build-ice-ha-uuid",
                ha_revision=1,
                ha_sync_state="synced",
            )
            db.add_all([ff_build, ice_build])
            db.add(HATrigger(key="vip_master", name="VIP Master", trigger_type="external_signal", last_state="active"))
            db.commit()

    def test_01_portable_serialization_and_provider_ha_requirement(self):
        with self.TestSession() as db:
            st = db.query(Storage).first()
            bumper = db.query(MediaAsset).filter(MediaAsset.filename == "bumper.mp4").first()
            logo = db.query(MediaAsset).filter(MediaAsset.filename == "logo.png").first()
            folder = db.query(MediaFolder).first()
            ff_b = db.query(SoftwareBuild).filter(SoftwareBuild.ha_build_uuid == "build-ff-ha-uuid").first()
            ice_b = db.query(SoftwareBuild).filter(SoftwareBuild.ha_build_uuid == "build-ice-ha-uuid").first()

            local_provider = Service(
                name="Local Icecast Non-HA",
                service_type="icecast_server",
                ha_enabled=False,
                config={"icecast_config": {"listen_sockets": [{"bind_address": "0.0.0.0", "port": 8005}]}},
            )
            ha_provider = Service(
                name="HA Icecast Provider",
                service_type="icecast_server",
                ha_enabled=True,
                ha_uuid="ice-prov-uuid-1",
                ha_revision=1,
                ha_trigger_key="vip_master",
                config={
                    "ffmpeg_build_id": ice_b.id,
                    "icecast_config": {"listen_sockets": [{"bind_address": "127.0.0.1", "port": 7000}]},
                },
            )
            db.add_all([local_provider, ha_provider])
            db.flush()

            consumer = Service(
                name="HA Stream Consumer",
                service_type="ffmpeg_stream",
                ha_enabled=True,
                ha_uuid="ff-cons-uuid-1",
                ha_revision=1,
                ha_policy="master_only",
                ha_trigger_key="vip_master",
                config={
                    "ffmpeg_build_id": ff_b.id,
                    "input_config": {"type": "file", "media_asset_id": bumper.id, "storage_id": st.id},
                    "fallback_input": {"type": "file", "media_asset_id": bumper.id},
                    "filter_config": {"overlays": [{"type": "image", "media_asset_id": logo.id}]},
                    "output_config": {
                        "type": "tee",
                        "tee_targets": [
                            {"type": "hls", "media_folder_id": folder.id, "storage_id": st.id},
                            {"type": "icecast", "provider_service_id": local_provider.id},
                        ],
                    },
                },
            )
            db.add(consumer)
            db.commit()

            # Consumer pointing to non-HA provider must raise 400 HA_PROVIDER_NOT_HA
            with self.assertRaises(HTTPException) as ctx:
                serialize_ha_service_payload(db, consumer, strict=True)
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertEqual(ctx.exception.detail["code"], "HA_PROVIDER_NOT_HA")

            # Point to HA provider -> serializes cleanly with portable slugs & UUIDs
            import copy
            cfg = copy.deepcopy(consumer.config)
            cfg["output_config"]["tee_targets"][1]["provider_service_id"] = ha_provider.id
            consumer.config = cfg
            db.commit()

            payload = serialize_ha_service_payload(db, consumer, strict=True)
            self.assertEqual(payload["ha_build_uuid"], "build-ff-ha-uuid")
            p_cfg = payload["config"]
            self.assertNotIn("ffmpeg_build_id", p_cfg)
            self.assertEqual(p_cfg["input_config"]["ha_storage_key"], "shared_nfs_media")
            self.assertEqual(p_cfg["input_config"]["ha_relative_path"], "clips/bumper.mp4")
            self.assertNotIn("media_asset_id", p_cfg["input_config"])
            self.assertEqual(p_cfg["filter_config"]["overlays"][0]["ha_relative_path"], "clips/logo.png")
            self.assertEqual(p_cfg["output_config"]["tee_targets"][1]["ha_provider_service_id_uuid"], "ice-prov-uuid-1")
            self.assertNotIn("provider_service_id", p_cfg["output_config"]["tee_targets"][1])

            # Deterministic hash must match recomputation
            self.assertEqual(payload["ha_config_hash"], compute_ha_service_config_hash(payload))

    def test_02_preflight_checks_port_collision_build_storage_and_hw_alsa(self):
        with self.TestSession() as db:
            ice_b = db.query(SoftwareBuild).filter(SoftwareBuild.ha_build_uuid == "build-ice-ha-uuid").first()
            db.add(
                Service(
                    name="Local Icecast 8000",
                    service_type="icecast_server",
                    ha_enabled=False,
                    config={"icecast_config": {"listen_sockets": [{"bind_address": "0.0.0.0", "port": 8000}]}},
                )
            )
            db.commit()

            # Collision on port 8000 + ALSA numeric index warning + DeckLink HW mismatch warning
            payload = {
                "ha_uuid": "new-ice-uuid",
                "ha_revision": 1,
                "name": "HA Icecast",
                "service_type": "icecast_server",
                "ha_build_uuid": ice_b.ha_build_uuid,
                "ha_trigger_key": "missing_trig",
                "config": {
                    "icecast_config": {"listen_sockets": [{"bind_address": "127.0.0.1", "port": 8000}]},
                    "input_config": {"type": "alsa", "device": "hw:0,0"},
                    "fallback_input": {"type": "decklink", "device": "DeckLink Duo (1)"},
                },
            }
            resolved, blockers, warnings = resolve_portable_ha_service_locally(db, payload)
            self.assertIsNone(resolved)
            b_codes = {b["code"] for b in blockers}
            w_codes = {w["code"] for w in warnings}
            self.assertIn("PORT_COLLISION", b_codes)
            self.assertIn("ALSA_NUMERIC_INDEX_WARNING", w_codes)
            self.assertIn("HW_MISMATCH_WARNING", w_codes)
            self.assertIn("HA_TRIGGER_MISSING_ON_PEER", w_codes)

            # Missing build & missing storage blockers
            bad_payload = {
                "ha_uuid": "bad-ff-uuid",
                "service_type": "ffmpeg_stream",
                "ha_build_uuid": "nonexistent-build",
                "config": {
                    "input_config": {"type": "file", "ha_storage_key": "missing_storage_key", "ha_relative_path": "a.mp4"}
                },
            }
            resolved2, blockers2, _ = resolve_portable_ha_service_locally(db, bad_payload)
            self.assertIsNone(resolved2)
            self.assertEqual({b["code"] for b in blockers2}, {"HA_BUILD_MISSING", "HA_STORAGE_MISSING"})

    def test_03_distributed_edit_lock_consensus_ttl_and_api_423(self):
        peer_a = SimpleNamespace(id=1, name="Peer1")
        peer_b = SimpleNamespace(id=2, name="Peer2")

        # 0-peer bypass
        res0 = evaluate_lock_consensus([], [])
        self.assertTrue(res0["allowed"])
        self.assertTrue(res0["zero_peer_bypass"])
        self.assertFalse(res0["degraded_mode"])

        # 2-node cluster with unreachable peer -> allowed in degraded_mode
        res2_deg = evaluate_lock_consensus([peer_a], [{"peer_id": 1, "peer_name": "Peer1", "granted": False, "error": "timeout"}])
        self.assertTrue(res2_deg["allowed"])
        self.assertTrue(res2_deg["degraded_mode"])

        # 2-node cluster with explicit lock held by another user -> rejected
        res2_conflict = evaluate_lock_consensus([peer_a], [{"peer_id": 1, "peer_name": "Peer1", "granted": False, "code": "HA_EDIT_LOCKED"}])
        self.assertFalse(res2_conflict["allowed"])

        # 3-node cluster majority quorum (local + 1 peer = 2/3 -> allowed)
        res3_ok = evaluate_lock_consensus(
            [peer_a, peer_b],
            [
                {"peer_id": 1, "peer_name": "Peer1", "granted": True},
                {"peer_id": 2, "peer_name": "Peer2", "granted": False, "error": "offline"},
            ],
        )
        self.assertTrue(res3_ok["allowed"])
        self.assertTrue(res3_ok["degraded_mode"])
        self.assertEqual(res3_ok["votes"], 2)

        # 3-node cluster only local vote (1/3 < quorum 2 -> rejected)
        res3_fail = evaluate_lock_consensus(
            [peer_a, peer_b],
            [
                {"peer_id": 1, "peer_name": "Peer1", "granted": False, "error": "offline"},
                {"peer_id": 2, "peer_name": "Peer2", "granted": False, "error": "offline"},
            ],
        )
        self.assertFalse(res3_fail["allowed"])
        self.assertEqual(res3_fail["conflict"]["code"], "HA_QUORUM_UNREACHABLE")

        # Local lock TTL expiry, acquire, renew, release + REST API 423 enforcement
        with self.TestSession() as db:
            ice_b = db.query(SoftwareBuild).filter(SoftwareBuild.ha_build_uuid == "build-ice-ha-uuid").first()
            svc = Service(
                name="HA Locked Icecast",
                service_type="icecast_server",
                ha_enabled=True,
                ha_uuid="locked-uuid-1",
                ha_revision=1,
                ha_trigger_key="vip_master",
                config={
                    "ffmpeg_build_id": ice_b.id,
                    "icecast_config": {"listen_sockets": [{"bind_address": "127.0.0.1", "port": 7010}]},
                },
            )
            db.add(svc)
            # Register an HA peer so update enforces distributed edit lock
            db.add(
                PeerRemoteNode(
                    name="Peer3",
                    base_url="http://127.0.0.1:9999",
                    token_id="tok1",
                    secret_key="test-ha2b-secret-key-01",
                    allow_ha_replication=True,
                )
            )
            db.commit()
            svc_id = svc.id

            # Acquire lock directly by another operator
            other = handle_inbound_ha_lock_acquire(
                db,
                {
                    "ha_uuid": "locked-uuid-1",
                    "holder_node_id": "node-b",
                    "holder_node_name": "Node-B",
                    "holder_actor": "bob",
                    "lock_token": "bob-tok",
                    "base_revision": 1,
                },
            )
            self.assertTrue(other["granted"])

            # Alice rejected with HA_EDIT_LOCKED
            alice = handle_inbound_ha_lock_acquire(
                db,
                {
                    "ha_uuid": "locked-uuid-1",
                    "holder_node_id": "node-a-uuid",
                    "holder_node_name": "node-a",
                    "holder_actor": "alice",
                    "lock_token": "alice-tok",
                    "base_revision": 1,
                },
            )
            self.assertFalse(alice["granted"])
            self.assertEqual(alice["code"], "HA_EDIT_LOCKED")

            # Simulate expired lock -> alice acquires cleanly
            row = db.query(HAEditLock).filter(HAEditLock.ha_uuid == "locked-uuid-1").first()
            row.expires_at = datetime.datetime.utcnow() - datetime.timedelta(seconds=5)
            db.commit()
            alice2 = handle_inbound_ha_lock_acquire(
                db,
                {
                    "ha_uuid": "locked-uuid-1",
                    "holder_node_id": "node-a-uuid",
                    "holder_node_name": "node-a",
                    "holder_actor": "alice",
                    "lock_token": "alice-tok",
                    "base_revision": 1,
                },
            )
            self.assertTrue(alice2["granted"])
            self.assertTrue(handle_inbound_ha_lock_renew(db, {"ha_uuid": "locked-uuid-1", "lock_token": "alice-tok"})["granted"])
            self.assertGreater(LOCK_TTL_SECONDS, 60)

        import main as main_mod
        with patch.object(main_mod.peer_manager, "_send_rpc_to_node", return_value=(False, None, "offline")):
            with TestClient(main_mod.app) as client:
                # Wrong token -> 423
                r_423 = client.put(
                    f"/processes/{svc_id}",
                    json={"name": "HA Locked Icecast Updated", "ha_lock_token": "wrong-tok"},
                )
                self.assertEqual(r_423.status_code, 423)

                # Right token -> 200 and bumps ha_revision to 2 + auto-releases lock
                r_200 = client.put(
                    f"/processes/{svc_id}",
                    json={"name": "HA Locked Icecast Updated", "ha_lock_token": "alice-tok"},
                )
                self.assertEqual(r_200.status_code, 200)
                with self.TestSession() as db:
                    updated = db.query(Service).get(svc_id)
                    self.assertEqual(updated.ha_revision, 2)
                    self.assertIsNone(db.query(HAEditLock).filter(HAEditLock.ha_uuid == "locked-uuid-1").first())

    def test_04_inbound_sync_lww_split_brain_conflict_and_pull_reconcile(self):
        with self.TestSession() as db:
            ice_b = db.query(SoftwareBuild).filter(SoftwareBuild.ha_build_uuid == "build-ice-ha-uuid").first()
            base_payload = {
                "ha_uuid": "sync-ice-uuid",
                "ha_revision": 1,
                "ha_origin_node": "node-b",
                "name": "HA Synced Icecast",
                "alias": "SYNCICE",
                "service_type": "icecast_server",
                "ha_policy": "master_only",
                "ha_trigger_key": "vip_master",
                "ha_critical_for_health": True,
                "ha_build_uuid": ice_b.ha_build_uuid,
                "config": {"icecast_config": {"listen_sockets": [{"bind_address": "127.0.0.1", "port": 7020}]}},
                "runtime": {"ha_desired_running": True, "notification_mute_mode": "indefinite"},
            }
            base_payload["ha_config_hash"] = compute_ha_service_config_hash(base_payload)

            r1 = apply_inbound_ha_service_sync(db, base_payload, source_peer_name="PeerB")
            self.assertEqual(r1["status"], "CREATED")

            # Same rev & same hash -> ALREADY_SYNCED
            r2 = apply_inbound_ha_service_sync(db, base_payload, source_peer_name="PeerB")
            self.assertEqual(r2["status"], "ALREADY_SYNCED")

            # Same rev & DIFFERENT hash -> SYNC_CONFLICT
            conflicting = dict(base_payload, name="HA Split Brain Icecast")
            conflicting["ha_config_hash"] = compute_ha_service_config_hash(conflicting)
            r3 = apply_inbound_ha_service_sync(db, conflicting, source_peer_name="PeerB")
            self.assertEqual(r3["status"], "SYNC_CONFLICT")
            svc = db.query(Service).filter(Service.ha_uuid == "sync-ice-uuid").first()
            self.assertEqual(svc.ha_sync_state, "sync_conflict")

            # Resolve conflict choosing local winner -> bumps revision & clears sync_conflict
            with patch.object(peer_manager, "_send_rpc_to_node", return_value=(True, {"status": "UPDATED"}, None)):
                res_res = peer_manager.resolve_ha_service_conflict(db, svc.id, winner="local", actor="admin")
            self.assertEqual(res_res["status"], "RESOLVED")
            db.refresh(svc)
            self.assertEqual(svc.ha_sync_state, "synced")
            self.assertEqual(svc.ha_revision, 2)

            # Older rev -> IGNORED_STALE
            r_stale = apply_inbound_ha_service_sync(db, base_payload, source_peer_name="PeerB")
            self.assertEqual(r_stale["status"], "IGNORED_STALE")

            # Catch-up reconciliation pulls remote missing service via HA_SYNC_PULL
            new_remote_payload = dict(base_payload, ha_uuid="pull-uuid-9", name="Remote Only Ice", ha_revision=1)
            new_remote_payload["config"] = {"icecast_config": {"listen_sockets": [{"bind_address": "127.0.0.1", "port": 7025}]}}
            new_remote_payload["ha_config_hash"] = compute_ha_service_config_hash(new_remote_payload)
            node = PeerRemoteNode(
                name="PeerPull",
                base_url="http://127.0.0.1:9998",
                token_id="tokp",
                secret_key="test-ha2b-secret-key-02",
                allow_ha_replication=True,
            )
            db.add(node)
            db.commit()

            def _mock_rpc(_db, _nid, req_p):
                if req_p.get("action") == "HA_SYNC_PULL":
                    return True, {"status": "OK", "service": new_remote_payload}, None
                return True, {"status": "OK"}, None

            with patch.object(peer_manager, "_send_rpc_to_node", side_effect=_mock_rpc):
                peer_manager._reconcile_ha_services_on_peer_sync(
                    db,
                    node,
                    {"ha_services": [{"ha_uuid": "pull-uuid-9", "ha_revision": 1, "ha_config_hash": new_remote_payload["ha_config_hash"]}], "ha_tombstones": []},
                )
            pulled = db.query(Service).filter(Service.ha_uuid == "pull-uuid-9").first()
            self.assertIsNotNone(pulled)
            self.assertEqual(pulled.ha_sync_state, "synced")

    def test_05_delete_guard_409_detach_local_and_cluster_tombstone_prevents_resurrection(self):
        with self.TestSession() as db:
            ice_b = db.query(SoftwareBuild).filter(SoftwareBuild.ha_build_uuid == "build-ice-ha-uuid").first()
            s1 = Service(
                name="Delete Guarded HA",
                service_type="icecast_server",
                ha_enabled=True,
                ha_uuid="del-guard-uuid-1",
                ha_revision=3,
                ha_trigger_key="vip_master",
                config={
                    "ffmpeg_build_id": ice_b.id,
                    "icecast_config": {"listen_sockets": [{"bind_address": "127.0.0.1", "port": 7030}]},
                },
            )
            s2 = Service(
                name="Detachable HA",
                service_type="icecast_server",
                ha_enabled=True,
                ha_uuid="detach-uuid-2",
                ha_revision=2,
                ha_trigger_key="vip_master",
                config={
                    "ffmpeg_build_id": ice_b.id,
                    "icecast_config": {"listen_sockets": [{"bind_address": "127.0.0.1", "port": 7031}]},
                },
            )
            db.add_all([s1, s2])
            db.commit()
            s1_id, s2_id = s1.id, s2.id

        import main as main_mod
        with patch.object(main_mod.peer_manager, "_send_rpc_to_node", return_value=(True, {"status": "DELETED"}, None)):
            with TestClient(main_mod.app) as client:
                # Direct DELETE blocked with 409 HA_DELETE_REQUIRES_SCOPE
                r_409 = client.delete(f"/processes/{s1_id}")
                self.assertEqual(r_409.status_code, 409)
                self.assertEqual(r_409.json()["detail"]["code"], "HA_DELETE_REQUIRES_SCOPE")

                # Detach Local HA converts to local without tombstone
                r_det = client.put(f"/processes/{s2_id}", json={"ha_enabled": False})
                self.assertEqual(r_det.status_code, 200)
                with self.TestSession() as db:
                    s2_db = db.query(Service).get(s2_id)
                    self.assertFalse(s2_db.ha_enabled)
                    self.assertIsNone(s2_db.ha_uuid)
                    self.assertIsNone(db.query(HADeletedTombstone).filter(HADeletedTombstone.ha_uuid == "detach-uuid-2").first())
                # Now standalone local service deletes normally
                self.assertEqual(client.delete(f"/processes/{s2_id}").status_code, 200)

                # Cluster delete writes tombstone & prevents resurrection from stale peer push
                r_cdel = client.delete(f"/processes/{s1_id}?ha_cluster_delete=true")
                self.assertEqual(r_cdel.status_code, 200)

        with self.TestSession() as db:
            tomb = db.query(HADeletedTombstone).filter(HADeletedTombstone.ha_uuid == "del-guard-uuid-1").first()
            self.assertIsNotNone(tomb)
            self.assertEqual(tomb.deleted_revision, 4)

            stale_resurrect = apply_inbound_ha_service_sync(
                db,
                {
                    "ha_uuid": "del-guard-uuid-1",
                    "ha_revision": 3,
                    "name": "Ghost Service",
                    "service_type": "icecast_server",
                    "ha_build_uuid": "build-ice-ha-uuid",
                    "config": {},
                },
            )
            self.assertEqual(stale_resurrect["status"], "IGNORED_TOMBSTONE")
            self.assertIsNone(db.query(Service).filter(Service.ha_uuid == "del-guard-uuid-1").first())

    def test_06_runtime_state_sync_mute_arm_and_manual_fallback(self):
        with self.TestSession() as db:
            ice_b = db.query(SoftwareBuild).filter(SoftwareBuild.ha_build_uuid == "build-ice-ha-uuid").first()
            svc = Service(
                name="Runtime Synced HA",
                service_type="ffmpeg_stream",
                ha_enabled=True,
                ha_uuid="rt-sync-uuid-1",
                ha_revision=1,
                ha_desired_running=True,
                ha_trigger_key="vip_master",
                config={"ffmpeg_build_id": ice_b.id},
            )
            db.add(svc)
            db.commit()

            res = apply_inbound_runtime_state_sync(
                db,
                {
                    "ha_uuid": "rt-sync-uuid-1",
                    "ha_desired_running": False,
                    "notification_mute_mode": "indefinite",
                    "manual_fallback_active": True,
                },
                source_peer_name="PeerPrimary",
            )
            self.assertEqual(res["status"], "UPDATED")
            self.assertTrue(res["ha_desired_running_changed"])
            self.assertEqual(res["fallback_target"], "fallback")
            db.refresh(svc)
            self.assertFalse(svc.ha_desired_running)
            self.assertEqual(svc.config["notification_mute_mode"], "indefinite")
            self.assertTrue(svc.config["manual_fallback_active"])
            self.assertEqual(svc.ha_revision, 1)  # Runtime sync never bumps config revision

    def test_07_rolling_restart_canary_abort_and_happy_path(self):
        with self.TestSession() as db:
            ice_b = db.query(SoftwareBuild).filter(SoftwareBuild.ha_build_uuid == "build-ice-ha-uuid").first()
            svc = Service(
                name="HA Rolling Icecast",
                service_type="icecast_server",
                status="running",
                ha_enabled=True,
                ha_uuid="rr-uuid-1",
                ha_revision=1,
                ha_policy="master_only",
                ha_trigger_key="vip_master",
                config={
                    "ffmpeg_build_id": ice_b.id,
                    "icecast_config": {"listen_sockets": [{"bind_address": "127.0.0.1", "port": 7040}]},
                },
            )
            peer = PeerRemoteNode(
                name="StandbyPeer",
                base_url="http://127.0.0.1:9997",
                token_id="tok-rr",
                secret_key="test-ha2b-secret-key-03",
                allow_ha_replication=True,
            )
            db.add_all([svc, peer])
            db.commit()
            svc_id = svc.id

            mock_pm = MagicMock()
            mock_pm.restart_process = AsyncMock()
            mock_pm.reload_process = AsyncMock()
            mock_ha = MagicMock()
            mock_ha.get_trigger_state.return_value = "active"

            # 1. Standby canary fails -> ABORTED_CANARY_FAILED and local ACTIVE restart_process is NEVER called
            def _rpc_fail_canary(_url, _tok, _sec, req, timeout=8):
                if req.get("action") == "HA_PARITY_SNAPSHOT":
                    return True, {"status": "OK", "ha_services": [{"ha_uuid": "rr-uuid-1", "status": "stopped"}]}, None
                if req.get("action") == "HA_SERVICE_RESTART":
                    return True, {"status": "FAILED", "ok": False, "detail": "Port bind error on standby"}, None
                return False, None, "unexpected"

            with patch.object(peer_manager, "_send_encrypted_rpc_direct", side_effect=_rpc_fail_canary):
                abort_res = asyncio.run(
                    peer_manager.execute_ha_rolling_restart(db, svc_id, mock_pm, mock_ha, actor="admin")
                )
            self.assertEqual(abort_res["status"], "ABORTED_CANARY_FAILED")
            mock_pm.restart_process.assert_not_called()

            # 2. Standby canary succeeds -> ACTIVE local restarts cleanly
            def _rpc_pass_canary(_url, _tok, _sec, req, timeout=8):
                if req.get("action") == "HA_PARITY_SNAPSHOT":
                    return True, {"status": "OK", "ha_services": [{"ha_uuid": "rr-uuid-1", "status": "stopped"}]}, None
                if req.get("action") == "HA_SERVICE_RESTART":
                    return True, {"status": "SKIPPED_STANDBY", "ok": True}, None
                return False, None, "unexpected"

            with patch.object(peer_manager, "_send_encrypted_rpc_direct", side_effect=_rpc_pass_canary):
                ok_res = asyncio.run(
                    peer_manager.execute_ha_rolling_restart(db, svc_id, mock_pm, mock_ha, actor="admin")
                )
            self.assertEqual(ok_res["status"], "COMPLETED")
            mock_pm.restart_process.assert_called_once_with(svc_id)
            self.assertEqual([s["role"] for s in ok_res["steps"]], ["standby", "active"])

    def test_08_cli_subcommands_services_sync_services_and_rolling_restart(self):
        cli = _load_cli_module()
        with patch.object(
            cli,
            "http_request_json",
            return_value=(200, {"local_node_id": "n1", "services": [{"service_id": 1, "name": "S1"}], "warnings": []}),
        ):
            self.assertEqual(cli.main(["--json", "services"]), 0)

        with patch.object(cli, "http_request_json", return_value=(200, {"status": "OK", "pushed_count": 1, "services": []})):
            self.assertEqual(cli.main(["--json", "sync-services"]), 0)

        with patch.object(cli, "http_request_json", return_value=(200, {"status": "COMPLETED", "steps": []})):
            self.assertEqual(cli.main(["--json", "rolling-restart", "1"]), 0)

        with patch.object(cli, "http_request_json", return_value=(200, {"status": "ABORTED_CANARY_FAILED", "steps": []})):
            self.assertEqual(cli.main(["--json", "rolling-restart", "1"]), 1)

    def test_09_snapshot_includes_ha_services_and_tombstones(self):
        with self.TestSession() as db:
            ice_b = db.query(SoftwareBuild).filter(SoftwareBuild.ha_build_uuid == "build-ice-ha-uuid").first()
            db.add(
                Service(
                    name="Snap Ice",
                    service_type="icecast_server",
                    ha_enabled=True,
                    ha_uuid="snap-uuid-1",
                    ha_revision=2,
                    ha_config_hash="abc123",
                    config={"ffmpeg_build_id": ice_b.id},
                )
            )
            db.add(HADeletedTombstone(ha_uuid="tomb-uuid-1", deleted_revision=5, deleted_by_node="node-a-uuid"))
            db.commit()

            snap = build_local_parity_snapshot(db)
            self.assertEqual(len(snap["ha_services"]), 1)
            self.assertEqual(snap["ha_services"][0]["ha_uuid"], "snap-uuid-1")
            self.assertEqual(len(snap["ha_tombstones"]), 1)
            self.assertEqual(snap["ha_tombstones"][0]["ha_uuid"], "tomb-uuid-1")

    def test_10_lock_rest_endpoints_acquire_renew_release(self):
        with self.TestSession() as db:
            ice_b = db.query(SoftwareBuild).filter(SoftwareBuild.ha_build_uuid == "build-ice-ha-uuid").first()
            svc = Service(
                name="REST Lock Icecast",
                service_type="icecast_server",
                ha_enabled=True,
                ha_uuid="rest-lock-uuid-1",
                ha_revision=1,
                ha_trigger_key="vip_master",
                config={
                    "ffmpeg_build_id": ice_b.id,
                    "icecast_config": {"listen_sockets": [{"bind_address": "127.0.0.1", "port": 7050}]},
                },
            )
            db.add(svc)
            db.add(
                PeerRemoteNode(
                    name="PeerLockTest",
                    base_url="http://127.0.0.1:9996",
                    token_id="tok-lock",
                    secret_key="test-ha2b-secret-key-04",
                    allow_ha_replication=True,
                )
            )
            db.commit()
            svc_id = svc.id

        import main as main_mod
        with patch.object(main_mod.peer_manager, "_send_rpc_to_node", return_value=(True, {"granted": True}, None)):
            with TestClient(main_mod.app) as client:
                r_acq = client.post(f"/api/ha/services/{svc_id}/lock/acquire", json={"allow_degraded": True})
                self.assertEqual(r_acq.status_code, 200)
                acq_data = r_acq.json()
                self.assertTrue(acq_data["granted"])
                tok = acq_data["lock"]["lock_token"]
                self.assertTrue(tok)

                r_ren = client.post(f"/api/ha/services/{svc_id}/lock/renew", json={"lock_token": tok})
                self.assertEqual(r_ren.status_code, 200)
                self.assertTrue(r_ren.json()["granted"])

                r_rel = client.post(f"/api/ha/services/{svc_id}/lock/release", json={"lock_token": tok})
                self.assertEqual(r_rel.status_code, 200)
                self.assertTrue(r_rel.json()["released"])

    def test_11_start_stop_sync_and_rolling_restart_modes(self):
        with self.TestSession() as db:
            ice_b = db.query(SoftwareBuild).filter(SoftwareBuild.ha_build_uuid == "build-ice-ha-uuid").first()
            svc = Service(
                name="Mode Sync Icecast",
                service_type="icecast_server",
                status="running",
                ha_enabled=True,
                ha_uuid="mode-sync-uuid-1",
                ha_revision=1,
                ha_desired_running=True,
                ha_trigger_key="vip_master",
                config={
                    "ffmpeg_build_id": ice_b.id,
                    "icecast_config": {"listen_sockets": [{"bind_address": "127.0.0.1", "port": 7060}]},
                },
            )
            db.add(svc)
            db.add(
                PeerRemoteNode(
                    name="PeerMode",
                    base_url="http://127.0.0.1:9995",
                    token_id="tok-mode",
                    secret_key="test-ha2b-secret-key-05",
                    allow_ha_replication=True,
                )
            )
            db.commit()
            svc_id = svc.id

        import main as main_mod
        pushed_runtime = []

        def _capture_rpc(_db, _nid, req_p):
            if req_p.get("action") == "HA_RUNTIME_STATE_SYNC":
                pushed_runtime.append(req_p)
            return True, {"status": "UPDATED"}, None

        with patch.object(main_mod.peer_manager, "_send_rpc_to_node", side_effect=_capture_rpc):
            with patch.object(main_mod.process_manager, "stop_process", new=AsyncMock()), \
                 patch.object(main_mod.process_manager, "start_process", new=AsyncMock()), \
                 patch.object(main_mod.process_manager, "reload_process", new=AsyncMock()) as mock_rel, \
                 patch.object(main_mod.process_manager, "restart_process", new=AsyncMock()) as mock_rst, \
                 patch.object(main_mod.peer_manager, "_send_encrypted_rpc_direct", return_value=(True, {"status": "SKIPPED_STANDBY", "ok": True}, None)):
                with TestClient(main_mod.app) as client:
                    # Manual stop propagates ha_desired_running=False
                    self.assertEqual(client.post(f"/processes/{svc_id}/stop").status_code, 200)
                    self.assertTrue(any(p.get("ha_desired_running") is False for p in pushed_runtime))

                    # Manual start propagates ha_desired_running=True
                    pushed_runtime.clear()
                    self.assertEqual(client.post(f"/processes/{svc_id}/start").status_code, 200)
                    self.assertTrue(any(p.get("ha_desired_running") is True for p in pushed_runtime))

                    # Rolling restart mode=reload calls reload_process, mode=restart forces restart_process
                    r_rel = client.post(f"/api/ha/services/{svc_id}/rolling-restart?mode=reload")
                    self.assertEqual(r_rel.status_code, 200)
                    self.assertEqual(r_rel.json()["status"], "COMPLETED")
                    mock_rel.assert_awaited_once_with(svc_id)
                    mock_rst.assert_not_awaited()

                    r_rst = client.post(f"/api/ha/services/{svc_id}/rolling-restart?mode=restart")
                    self.assertEqual(r_rst.status_code, 200)
                    self.assertEqual(r_rst.json()["status"], "COMPLETED")
                    mock_rst.assert_awaited_once_with(svc_id)

    def test_stale_hash_self_heals_and_genuine_conflict_logs_once(self):
        with self.TestSession() as db:
            build = db.query(SoftwareBuild).filter(SoftwareBuild.ha_enabled == True).first()
            if not build:
                build = SoftwareBuild(
                    name="HA-Test-Build",
                    software_type="ffmpeg",
                    version_tag="7.0",
                    binary_path="/bin/true",
                    status="ready",
                    ha_enabled=True,
                    ha_build_uuid="build-heal-uuid",
                    ha_revision=1,
                    ha_sync_state="synced",
                )
                db.add(build)
                db.flush()

            svc = Service(
                name="Heal-Svc",
                service_type="ffmpeg_stream",
                status="stopped",
                config={"ffmpeg_build_id": build.id, "input_config": {"type": "testsrc"}, "output_config": {"type": "null"}},
                ha_enabled=True,
                ha_policy="master_only",
                ha_uuid="heal-svc-uuid",
                ha_revision=3,
                ha_sync_state="sync_conflict",
                ha_sync_error="stale error",
                ha_config_hash="0000stalehash",
            )
            db.add(svc)
            db.commit()

            canonical_payload = serialize_ha_service_payload(db, svc, strict=False)
            res = apply_inbound_ha_service_sync(db, canonical_payload, source_peer_name="test5")
            self.assertEqual(res["status"], "ALREADY_SYNCED")
            self.assertTrue(res.get("healed_hash"))

            db.refresh(svc)
            self.assertEqual(svc.ha_sync_state, "synced")
            self.assertIsNone(svc.ha_sync_error)
            self.assertEqual(svc.ha_config_hash, canonical_payload["ha_config_hash"])

            # Genuine conflict logs HA_SERVICE_SYNC_CONFLICT only once across repeated polls
            conflicting = dict(canonical_payload)
            conflicting["name"] = "Heal-Svc-Diverged"
            conflicting["ha_config_hash"] = compute_ha_service_config_hash(conflicting)
            with patch("core.ha_replication.audit_logger.log") as mock_log:
                r1 = apply_inbound_ha_service_sync(db, conflicting, source_peer_name="test5")
                r2 = apply_inbound_ha_service_sync(db, conflicting, source_peer_name="test5")
                self.assertEqual(r1["status"], "SYNC_CONFLICT")
                self.assertEqual(r2["status"], "SYNC_CONFLICT")
                self.assertEqual(mock_log.call_count, 1)
