import asyncio
import os
import sys
import time
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

os.environ.setdefault("ENV", "test")

from core.peer_crypto import PeerCrypto
from core.peer_manager import PeerManager
from core.process_manager import ProcessManager
from core.resource_lock_manager import resource_lock_manager
from database.models import Base, PeerInboundKey, Service
from main import sanitize_output_config_data, sanitize_process_config_data


class TestRemotePeerLockLifecycle(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()
        resource_lock_manager.clear_all()

        self.pm = ProcessManager(self.Session)
        self.peer_mgr = PeerManager()
        self.peer_mgr._active_remote_leases.clear()

        self.token_id, self.secret_key = PeerCrypto.generate_keypair()
        self.inbound_key = PeerInboundKey(
            token_id=self.token_id,
            secret_key=self.secret_key,
            alias="Encoder-1",
            status="active",
        )
        self.db.add(self.inbound_key)
        self.db.commit()

    def tearDown(self):
        resource_lock_manager.clear_all()
        self.peer_mgr._active_remote_leases.clear()
        self.db.close()

    def _rpc(self, action_payload):
        enc = PeerCrypto.encrypt_payload(action_payload, self.secret_key)
        code, resp = self.peer_mgr.handle_inbound_rpc(self.token_id, enc, self.db)
        self.assertEqual(code, 200)
        return PeerCrypto.decrypt_payload(resp, self.secret_key)

    def test_restart_process_releases_stale_local_lock_and_remote_path_lease(self):
        old_out = {
            "type": "srt",
            "peer_node_id": 2,
            "peer_service_id": 8,
            "mediamtx_mode": True,
            "mediamtx_target_type": "remote",
            "stream_action": "publish",
            "path_id": "canal1",
        }
        svc = Service(
            name="TX Encoder",
            type="service",
            service_type="ffmpeg_stream",
            status="running",
            input_config={"type": "lavfi_video"},
            output_config=old_out,
            config={
                "input_config": {"type": "lavfi_video"},
                "output_config": dict(old_out),
            },
            last_started_config={
                "name": "TX Encoder",
                "config": {
                    "input_config": {"type": "lavfi_video"},
                    "output_config": dict(old_out),
                },
            },
        )
        self.db.add(svc)
        self.db.commit()

        ok, _, _ = resource_lock_manager.acquire_lock("service", svc.id, old_out, owner_name=svc.name)
        self.assertTrue(ok)
        self.pm.active_remote_leases[svc.id] = [(2, 8, "canal1")]

        # Operator edits output to UDP and clicks Restart
        new_out = {"type": "udp", "host": "239.0.0.1", "port": 5000}
        svc.output_config = new_out
        svc.config = {"input_config": {"type": "lavfi_video"}, "output_config": dict(new_out)}
        self.db.commit()

        with patch.object(self.pm, "stop_unused_dependencies", new=AsyncMock()), \
             patch("core.peer_manager.peer_manager.release_remote_lease", return_value=(True, None)) as mock_rel:
            asyncio.run(self.pm.stop_process(svc.id, is_restart=True))

        self.assertEqual(resource_lock_manager.get_active_locks(), [])
        self.assertNotIn(svc.id, self.pm.active_remote_leases)
        mock_rel.assert_called_once()
        _, args, kwargs = ("", mock_rel.call_args.args, mock_rel.call_args.kwargs)
        self.assertEqual(args[1], 2)
        self.assertEqual(args[2], 8)
        self.assertEqual(kwargs.get("resource_path"), "canal1")

    def test_stop_process_uses_tracked_lease_after_db_edit_to_file(self):
        old_out = {
            "type": "rtmp",
            "peer_node_id": 2,
            "peer_service_id": 8,
            "mediamtx_mode": True,
            "path_id": "canal_rtmp",
        }
        svc = Service(
            name="RTMP Push",
            type="service",
            service_type="ffmpeg_stream",
            status="running",
            input_config={"type": "lavfi_video"},
            output_config={"type": "file", "path": "/tmp/rec.mp4"},
            config={
                "input_config": {"type": "lavfi_video"},
                "output_config": {"type": "file", "path": "/tmp/rec.mp4"},
            },
            last_started_config={
                "name": "RTMP Push",
                "config": {
                    "input_config": {"type": "lavfi_video"},
                    "output_config": dict(old_out),
                },
            },
        )
        self.db.add(svc)
        self.db.commit()

        with patch.object(self.pm, "stop_unused_dependencies", new=AsyncMock()), \
             patch("core.peer_manager.peer_manager.release_remote_lease", return_value=(True, None)) as mock_rel:
            asyncio.run(self.pm.stop_process(svc.id, is_restart=False))

        mock_rel.assert_called_once()
        self.assertEqual(mock_rel.call_args.kwargs.get("resource_path"), "canal_rtmp")

    def test_remote_per_path_ttl_and_scoped_release(self):
        hub = Service(
            name="Remote MediaMTX Hub",
            type="service",
            service_type="mediamtx_hub",
            status="running",
            is_shared_with_peers=True,
            allow_peer_lease=True,
            config={"mediamtx_config": {"paths": []}},
        )
        self.db.add(hub)
        self.db.commit()

        res1 = self._rpc({"action": "ACQUIRE_LEASE", "service_id": hub.id, "resource_path": "canal1"})
        res2 = self._rpc({"action": "ACQUIRE_LEASE", "service_id": hub.id, "resource_path": "canal2"})
        self.assertEqual(res1["status"], "LEASE_ACQUIRED")
        self.assertEqual(res2["status"], "LEASE_ACQUIRED")
        self.assertEqual(len(resource_lock_manager.get_active_locks()), 2)

        # Age canal1 while canal2 receives a fresh heartbeat
        with resource_lock_manager._lock:
            for k, v in resource_lock_manager._locks.items():
                if v.get("resource_path") == "canal1":
                    v["last_heartbeat_ts"] = time.time() - 120.0

        hb = self._rpc({"action": "HEARTBEAT", "service_id": hub.id, "resource_path": "canal2"})
        self.assertEqual(hb["status"], "HEARTBEAT_ACK")

        # GET_RESOURCE_LOCKS purges expired canal1 while preserving canal2
        locks_res = self._rpc({"action": "GET_RESOURCE_LOCKS", "service_id": hub.id})
        remaining_paths = [l["resource_path"] for l in locks_res["locks"]]
        self.assertEqual(remaining_paths, ["canal2"])
        self.assertEqual(self.peer_mgr.get_active_remote_lease_count(hub.id), 1)

        # Re-acquire canal1 and verify scoped RELEASE_LEASE drops only canal1
        self._rpc({"action": "ACQUIRE_LEASE", "service_id": hub.id, "resource_path": "canal1"})
        self.peer_mgr.handle_inbound_rpc(
            self.token_id,
            PeerCrypto.encrypt_payload(
                {"action": "RELEASE_LEASE", "service_id": hub.id, "resource_path": "canal1"},
                self.secret_key,
            ),
            self.db,
        )
        locks_after = [l["resource_path"] for l in resource_lock_manager.get_active_locks()]
        self.assertEqual(locks_after, ["canal2"])
        self.assertEqual(self.peer_mgr.get_active_remote_lease_count(hub.id), 1)

        # Releasing canal2 drops remaining lease completely
        self._rpc({"action": "RELEASE_LEASE", "service_id": hub.id, "resource_path": "canal2"})
        self.assertEqual(resource_lock_manager.get_active_locks(), [])
        self.assertEqual(self.peer_mgr.get_active_remote_lease_count(hub.id), 0)

    def test_sanitize_strips_zombie_peer_fields_on_non_peer_or_manual_configs(self):
        udp_out = {
            "type": "udp",
            "host": "239.1.1.1",
            "port": 5000,
            "peer_node_id": 2,
            "peer_service_id": 8,
            "path_id": "canal1",
            "mediamtx_mode": True,
        }
        self.assertTrue(sanitize_output_config_data(udp_out))
        self.assertNotIn("peer_node_id", udp_out)
        self.assertNotIn("peer_service_id", udp_out)
        self.assertNotIn("path_id", udp_out)

        manual_srt = {
            "type": "srt",
            "service_target": "manual",
            "mediamtx_mode": False,
            "peer_node_id": 2,
            "peer_service_id": 8,
            "host": "10.0.0.5",
            "port": 9000,
        }
        self.assertTrue(sanitize_output_config_data(manual_srt))
        self.assertNotIn("peer_node_id", manual_srt)
        self.assertNotIn("peer_service_id", manual_srt)

        in_cfg = {
            "input1": {
                "type": "alsa",
                "device": "hw:0,0",
                "peer_node_id": 2,
                "peer_service_id": 8,
                "path_id": "old_path",
            }
        }
        self.assertTrue(sanitize_process_config_data(in_cfg, {}))
        self.assertNotIn("peer_node_id", in_cfg["input1"])
        self.assertNotIn("peer_service_id", in_cfg["input1"])
        self.assertNotIn("path_id", in_cfg["input1"])
