"""Regression tests for timeout-bounded, circuit-breaker storage probes."""

import asyncio
import os
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

try:
    from core.ha_parity import detect_mount_fs_type
    from core.storage_probe import (
        StorageProbeManager,
        StorageProbeResult,
        storage_probe_manager,
    )
    from database.models import Base, Storage
except ImportError:
    from backend.core.ha_parity import detect_mount_fs_type
    from backend.core.storage_probe import (
        StorageProbeManager,
        StorageProbeResult,
        storage_probe_manager,
    )
    from backend.database.models import Base, Storage


class TestStorageProbeManager(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        storage_probe_manager.reset()

    def test_healthy_local_directory_sync(self):
        with tempfile.TemporaryDirectory() as tmp:
            mgr = StorageProbeManager(default_timeout=2.0, cache_ttl=1.5)
            res = mgr.probe_sync(tmp, ensure_dir=False)
            self.assertTrue(res.ok)
            self.assertTrue(res.exists)
            self.assertTrue(res.is_dir)
            self.assertTrue(res.is_writable)
            self.assertFalse(res.timed_out)
            self.assertFalse(res.circuit_open)
            self.assertGreater(res.total, 0)
            stats = res.to_disk_stats()
            self.assertEqual(stats["total"], res.total)
            self.assertEqual(stats["percent"], res.percent)

    async def test_healthy_local_directory_async(self):
        with tempfile.TemporaryDirectory() as tmp:
            mgr = StorageProbeManager(default_timeout=2.0, cache_ttl=1.5)
            res = await mgr.probe_async(tmp, ensure_dir=False)
            self.assertTrue(res.ok)
            self.assertTrue(res.exists)
            self.assertTrue(res.is_writable)
            self.assertFalse(res.timed_out)

    async def test_hung_mount_never_blocks_event_loop_spawns_one_thread_and_recovers(self):
        unblock = threading.Event()
        entered = threading.Event()
        calls = 0
        calls_lock = threading.Lock()

        def _slow_then_healthy(norm_path: str, _ensure_dir: bool) -> StorageProbeResult:
            nonlocal calls
            with calls_lock:
                calls += 1
                attempt = calls
            if attempt == 1:
                entered.set()
                unblock.wait(timeout=5.0)
            return StorageProbeResult(
                path=norm_path,
                exists=True,
                is_dir=True,
                total=1000,
                used=250,
                free=750,
                percent=25.0,
                is_writable=True,
                ok=True,
            )

        mgr = StorageProbeManager(
            default_timeout=0.15,
            base_cooldown=10.0,
            cache_ttl=0.0,
            probe_fn=_slow_then_healthy,
        )
        fake_nfs = "/mnt/fake_hung_nfs_test"
        ticks = 0
        stop_ticker = False

        async def _heartbeat():
            nonlocal ticks
            while not stop_ticker:
                ticks += 1
                await asyncio.sleep(0.02)

        ticker = asyncio.create_task(_heartbeat())
        try:
            t0 = time.monotonic()
            r1 = await mgr.probe_async(fake_nfs, timeout=0.15, use_cache=False)
            elapsed = time.monotonic() - t0
            self.assertTrue(entered.is_set())
            self.assertTrue(r1.timed_out)
            self.assertTrue(r1.circuit_open)
            self.assertFalse(r1.ok)
            self.assertFalse(r1.is_writable)
            self.assertLess(elapsed, 0.6)
            self.assertGreaterEqual(ticks, 3)

            # Subsequent sync + async probes return immediately without spawning extra threads
            t1 = time.monotonic()
            r2 = await mgr.probe_async(fake_nfs, timeout=0.15)
            r3 = mgr.probe_sync(fake_nfs, timeout=0.15)
            self.assertLess(time.monotonic() - t1, 0.05)
            self.assertTrue(r2.timed_out and r2.circuit_open)
            self.assertTrue(r3.timed_out and r3.circuit_open)
            self.assertEqual(calls, 1)
            self.assertTrue(mgr.is_circuit_open(fake_nfs))

            # Unblock simulated NFS hang -> worker completes and closes circuit automatically
            unblock.set()
            deadline = time.monotonic() + 2.0
            while mgr.is_circuit_open(fake_nfs) and time.monotonic() < deadline:
                await asyncio.sleep(0.02)
            self.assertFalse(mgr.is_circuit_open(fake_nfs))

            r4 = await mgr.probe_async(fake_nfs, timeout=0.5, use_cache=False)
            self.assertTrue(r4.ok)
            self.assertEqual(r4.percent, 25.0)
            self.assertEqual(calls, 2)
        finally:
            unblock.set()
            stop_ticker = True
            await ticker

    def test_detect_mount_fs_type_skips_realpath_when_circuit_open(self):
        fake_path = "/mnt/dead_nfs_share"
        with patch("core.storage_probe.is_storage_circuit_open", return_value=True), patch(
            "os.path.realpath", side_effect=AssertionError("realpath must not run when circuit is open")
        ):
            with tempfile.NamedTemporaryFile("w", delete=False) as mf:
                mf.write("10.0.0.1:/export /mnt/dead_nfs_share nfs4 rw,hard 0 0\n")
                mounts_path = mf.name
            try:
                fs_type, is_shared = detect_mount_fs_type(fake_path, mounts_file=mounts_path)
            finally:
                os.unlink(mounts_path)

        self.assertEqual(fs_type, "nfs4")
        self.assertTrue(is_shared)


class TestStorageEndpointsWithHungMount(unittest.TestCase):
    def setUp(self):
        os.environ.setdefault("ENV", "test")
        from fastapi.testclient import TestClient
        import backend.main as app_main

        self.app_main = app_main
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.healthy_dir = os.path.join(self.tmp_dir.name, "healthy_media")
        os.makedirs(self.healthy_dir, exist_ok=True)
        self.hung_dir = os.path.join(self.tmp_dir.name, "hung_nfs_media")

        self.engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        with self.Session() as db:
            db.add(Storage(name="Healthy", path=self.healthy_dir, type="media", is_default=True))
            db.add(Storage(name="HungNFS", path=self.hung_dir, type="media", is_default=False))
            db.commit()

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
        storage_probe_manager.reset()
        if self.orig_get_db is not None:
            self.app_main.app.dependency_overrides[self.app_main.get_db] = self.orig_get_db
        else:
            self.app_main.app.dependency_overrides.pop(self.app_main.get_db, None)
        self.engine.dispose()
        self.tmp_dir.cleanup()

    def test_storages_endpoints_degrade_gracefully_on_timed_out_mount(self):
        orig_probe = storage_probe_manager.probe_sync

        def _patched_probe(path, timeout=None, ensure_dir=False, use_cache=True):
            if os.path.abspath(path) == os.path.abspath(self.hung_dir):
                return StorageProbeResult(
                    path=os.path.abspath(path),
                    exists=False,
                    is_dir=False,
                    is_writable=False,
                    write_error="Storage mount unresponsive (timed out after 2.0s)",
                    timed_out=True,
                    circuit_open=True,
                    ok=False,
                )
            return orig_probe(path, timeout=timeout, ensure_dir=ensure_dir, use_cache=use_cache)

        with patch.object(storage_probe_manager, "probe_sync", side_effect=_patched_probe):
            r_settings = self.client.get("/api/settings/storages")
            self.assertEqual(r_settings.status_code, 200, r_settings.text)
            items = {i["name"]: i for i in r_settings.json()}
            self.assertTrue(items["Healthy"]["is_writable"])
            self.assertFalse(items["HungNFS"]["is_writable"])
            self.assertEqual(items["HungNFS"]["total"], 0)

            r_media = self.client.get("/api/media/storages")
            self.assertEqual(r_media.status_code, 200, r_media.text)
            media_items = {i["name"]: i for i in r_media.json()}
            self.assertIn("Healthy", media_items)
            self.assertIn("HungNFS", media_items)
            self.assertEqual(media_items["HungNFS"]["stats"]["total"], 0)


if __name__ == "__main__":
    unittest.main()
