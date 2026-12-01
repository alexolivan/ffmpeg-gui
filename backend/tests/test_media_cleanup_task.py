import asyncio
import base64
import hashlib
import hmac
import json
import os
import shutil
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from core.cloud_tunnel_client import CloudTunnelClient
from core.media_manager import (
    ensure_storage_system_folders,
    get_asset_thumb_path,
)
from core.task_manager import TaskManager
from database.db import SessionLocal, init_db
from database.models import (
    MediaAsset,
    MediaFolder,
    ScheduledTask,
    Service,
    Storage,
    SystemSettings,
    TaskExecution,
    TaskExecutionLog,
)
from main import app


class _MockWS:
    def __init__(self):
        self.sent = []

    async def send(self, text: str):
        self.sent.append(json.loads(text))


def _sign_sso(node_id: str, username: str, secret: str) -> str:
    now = int(time.time())
    exp = now + 120
    payload = f"{node_id}:{username}:{now}:{exp}"
    sig = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}:{sig}"


def _sign_authz(node_id: str, username: str, secret: str, scopes: dict) -> str:
    now = int(time.time())
    exp = now + 120
    claims = {"user": username, "channel": "cloudhub", "scopes": scopes}
    b64 = base64.urlsafe_b64encode(
        json.dumps(claims, separators=(",", ":"), sort_keys=True).encode("utf-8")
    ).decode("ascii")
    payload = f"{node_id}:{username}:{b64}:{now}:{exp}"
    sig = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}:{sig}"


class TestMediaCleanupExecution(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        init_db()
        self.db = SessionLocal()
        self.tmpdir = tempfile.mkdtemp(prefix="ffgui_cleanup_test_")
        self.storage = Storage(name="Test Cleanup Media", path=self.tmpdir, type="media")
        self.db.add(self.storage)
        self.db.commit()
        self.db.refresh(self.storage)

        self.owner_root, self.cloudhub_root = ensure_storage_system_folders(self.db, self.storage)

        self.owner_sub_dir = os.path.join(self.tmpdir, "owner_sub")
        os.makedirs(self.owner_sub_dir, exist_ok=True)
        self.owner_sub = MediaFolder(
            storage_id=self.storage.id,
            parent_id=self.owner_root.id,
            name="owner_sub",
            relative_dir="owner_sub",
            is_system=False,
            is_owner_folder=True,
            visibility="private",
            created_by="admin",
        )

        self.ch_rec_dir = os.path.join(self.tmpdir, "_cloudhub", "rec")
        self.ch_rec_nested_dir = os.path.join(self.ch_rec_dir, "nested")
        os.makedirs(self.ch_rec_nested_dir, exist_ok=True)
        self.ch_rec = MediaFolder(
            storage_id=self.storage.id,
            parent_id=self.cloudhub_root.id,
            name="rec",
            relative_dir="_cloudhub/rec",
            is_system=False,
            is_owner_folder=False,
            visibility="shared_write",
            created_by="op1",
        )
        self.db.add_all([self.owner_sub, self.ch_rec])
        self.db.commit()
        self.db.refresh(self.owner_sub)
        self.db.refresh(self.ch_rec)

        self.ch_rec_nested = MediaFolder(
            storage_id=self.storage.id,
            parent_id=self.ch_rec.id,
            name="nested",
            relative_dir="_cloudhub/rec/nested",
            is_system=False,
            is_owner_folder=False,
            visibility="shared_write",
            created_by="op1",
        )
        self.db.add(self.ch_rec_nested)
        self.db.commit()
        self.db.refresh(self.ch_rec_nested)

        self.manager = TaskManager(lambda: SessionLocal())
        self.created_service_ids = []
        self.created_task_ids = []

    async def asyncTearDown(self):
        self.db.query(TaskExecutionLog).delete()
        self.db.query(TaskExecution).delete()
        for tid in self.created_task_ids:
            self.db.query(ScheduledTask).filter(ScheduledTask.id == tid).delete()
        self.db.query(ScheduledTask).filter(ScheduledTask.command == "system://media_cleanup").delete()
        if self.created_service_ids:
            self.db.query(Service).filter(Service.id.in_(self.created_service_ids)).delete()
        self.db.query(MediaAsset).filter(MediaAsset.storage_id == self.storage.id).delete()
        self.db.query(MediaFolder).filter(MediaFolder.storage_id == self.storage.id).delete()
        self.db.query(Storage).filter(Storage.id == self.storage.id).delete()
        self.db.commit()
        self.db.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _create_asset(
        self,
        folder: MediaFolder,
        filename: str,
        *,
        size: int = 1024,
        age_hours: float = 0.0,
        status: str = "ready",
        origin: str = "ffmpeg_output",
        create_disk_file: bool = True,
        create_thumb: bool = True,
    ) -> MediaAsset:
        rel_path = f"{folder.relative_dir}/{filename}" if folder.relative_dir else filename
        abs_path = os.path.join(self.tmpdir, rel_path)
        if create_disk_file:
            os.makedirs(os.path.dirname(abs_path), exist_ok=True)
            with open(abs_path, "wb") as f:
                f.write(b"x" * size)
            mtime = time.time() - (age_hours * 3600.0)
            os.utime(abs_path, (mtime, mtime))

        asset = MediaAsset(
            storage_id=self.storage.id,
            folder_id=folder.id,
            relative_path=rel_path,
            filename=filename,
            media_kind="video",
            status=status,
            origin=origin,
            size_bytes=size,
            created_by="scheduler",
            created_channel="ffmpeg",
        )
        self.db.add(asset)
        self.db.commit()
        self.db.refresh(asset)

        if create_thumb:
            thumb_p = get_asset_thumb_path(self.tmpdir, asset.id)
            os.makedirs(os.path.dirname(thumb_p), exist_ok=True)
            with open(thumb_p, "wb") as tf:
                tf.write(b"thumb")
        return asset

    async def _run_cleanup(self, input_config: dict) -> tuple:
        task = ScheduledTask(
            name="Media Cleanup Unit Test",
            command="system://media_cleanup",
            is_system=False,
            schedule_type="manual",
            input_config={"type": "media_cleanup", "storage_id": self.storage.id, **input_config},
            output_config={},
            codec_config={},
        )
        self.db.add(task)
        self.db.commit()
        self.created_task_ids.append(task.id)

        ex = TaskExecution(task_id=task.id, status="pending")
        self.db.add(ex)
        self.db.commit()

        await self.manager._run_system_task(ex.id, task.command)
        self.db.expire_all()
        ex_row = self.db.query(TaskExecution).get(ex.id)
        logs = [
            l.message
            for l in self.db.query(TaskExecutionLog).filter(TaskExecutionLog.execution_id == ex.id).all()
        ]
        return ex_row, logs

    async def test_purge_missing_records_handles_unreferenced_and_preserves_referenced(self):
        a_gone_id = self._create_asset(self.ch_rec, "gone.mp4", create_disk_file=False, status="ready").id
        a_missing_id = self._create_asset(self.ch_rec, "marked_missing.mp4", create_disk_file=False, status="missing").id
        a_ref_gone_id = self._create_asset(self.ch_rec, "referenced_gone.mp4", create_disk_file=False, status="ready").id
        svc = Service(
            name="Ref Svc",
            service_type="ffmpeg_stream",
            status="stopped",
            config={"input_config": {"type": "file", "media_asset_id": a_ref_gone_id}, "output_config": {}},
        )
        self.db.add(svc)
        self.db.commit()
        self.created_service_ids.append(svc.id)

        ex, logs = await self._run_cleanup({"purge_missing_records": True})
        self.assertEqual(ex.status, "finished")

        self.db.expire_all()
        self.assertIsNone(self.db.query(MediaAsset).filter(MediaAsset.id == a_gone_id).first())
        self.assertIsNone(self.db.query(MediaAsset).filter(MediaAsset.id == a_missing_id).first())
        self.assertFalse(os.path.exists(get_asset_thumb_path(self.tmpdir, a_gone_id)))

        preserved = self.db.query(MediaAsset).filter(MediaAsset.id == a_ref_gone_id).first()
        self.assertIsNotNone(preserved)
        self.assertEqual(preserved.status, "missing")
        self.assertTrue(any("referenced missing" in m.lower() for m in logs))

    async def test_age_purge_origin_filter_and_inviolable_safeguards(self):
        old_out = self._create_asset(self.ch_rec, "old_out.mp4", age_hours=48, origin="ffmpeg_output")
        old_out_id, old_out_rel = old_out.id, old_out.relative_path
        fresh_out_id = self._create_asset(self.ch_rec, "fresh_out.mp4", age_hours=2, origin="ffmpeg_output").id
        old_upload_id = self._create_asset(self.ch_rec, "old_logo.png", age_hours=200, origin="upload").id
        old_rec_id = self._create_asset(self.ch_rec, "active_rec.mp4", age_hours=100, status="recording", origin="ffmpeg_output").id
        old_ov_id = self._create_asset(self.ch_rec, "old_overlay.png", age_hours=100, origin="ffmpeg_output").id

        svc = Service(
            name="Overlay Svc",
            service_type="ffmpeg_stream",
            status="stopped",
            config={
                "input_config": {},
                "output_config": {},
                "filter_config": {"overlays": [{"type": "image", "media_asset_id": old_ov_id}]},
            },
        )
        self.db.add(svc)
        self.db.commit()
        self.created_service_ids.append(svc.id)

        ex, _logs = await self._run_cleanup({
            "max_age_hours": 24,
            "origin_filter": "ffmpeg_output_only",
            "purge_missing_records": False,
        })
        self.assertEqual(ex.status, "finished")

        self.db.expire_all()
        self.assertIsNone(self.db.query(MediaAsset).filter(MediaAsset.id == old_out_id).first())
        self.assertFalse(os.path.exists(os.path.join(self.tmpdir, old_out_rel)))
        self.assertIsNotNone(self.db.query(MediaAsset).filter(MediaAsset.id == fresh_out_id).first())
        self.assertIsNotNone(self.db.query(MediaAsset).filter(MediaAsset.id == old_upload_id).first())
        self.assertIsNotNone(self.db.query(MediaAsset).filter(MediaAsset.id == old_rec_id).first())
        self.assertIsNotNone(self.db.query(MediaAsset).filter(MediaAsset.id == old_ov_id).first())

        ex2, _ = await self._run_cleanup({
            "max_age_hours": 24,
            "origin_filter": "all",
            "purge_missing_records": False,
        })
        self.assertEqual(ex2.status, "finished")
        self.db.expire_all()
        self.assertIsNone(self.db.query(MediaAsset).filter(MediaAsset.id == old_upload_id).first())

    async def test_include_subfolders_toggle_and_owner_root_boundary(self):
        top_old_id = self._create_asset(self.ch_rec, "top.mp4", age_hours=50).id
        nested_old_id = self._create_asset(self.ch_rec_nested, "nested.mp4", age_hours=50).id
        owner_sub_old_id = self._create_asset(self.owner_sub, "owner_sub.mp4", age_hours=50).id

        ex1, _ = await self._run_cleanup({
            "folder_id": self.ch_rec.id,
            "include_subfolders": False,
            "max_age_hours": 10,
            "purge_missing_records": False,
        })
        self.assertEqual(ex1.status, "finished")
        self.db.expire_all()
        self.assertIsNone(self.db.query(MediaAsset).filter(MediaAsset.id == top_old_id).first())
        self.assertIsNotNone(self.db.query(MediaAsset).filter(MediaAsset.id == nested_old_id).first())

        ex2, _ = await self._run_cleanup({
            "folder_id": self.owner_root.id,
            "include_subfolders": True,
            "max_age_hours": 10,
            "purge_missing_records": False,
        })
        self.assertEqual(ex2.status, "finished")
        self.db.expire_all()
        self.assertIsNone(self.db.query(MediaAsset).filter(MediaAsset.id == owner_sub_old_id).first())
        self.assertIsNotNone(self.db.query(MediaAsset).filter(MediaAsset.id == nested_old_id).first())

    async def test_max_usage_percent_fifo_and_dry_run(self):
        oldest_id = self._create_asset(self.ch_rec, "seg1.mp4", size=300, age_hours=30).id
        middle_id = self._create_asset(self.ch_rec, "seg2.mp4", size=300, age_hours=20).id
        newest_id = self._create_asset(self.ch_rec, "seg3.mp4", size=300, age_hours=10).id

        with patch("shutil.disk_usage", return_value=SimpleNamespace(total=1000, used=900, free=100)):
            ex_dry, logs_dry = await self._run_cleanup({
                "max_usage_percent": 50,
                "purge_missing_records": False,
                "dry_run": True,
            })
        self.assertEqual(ex_dry.status, "finished")
        self.assertTrue(any("[DRY-RUN]" in m for m in logs_dry))
        self.db.expire_all()
        self.assertIsNotNone(self.db.query(MediaAsset).filter(MediaAsset.id == oldest_id).first())
        self.assertIsNotNone(self.db.query(MediaAsset).filter(MediaAsset.id == middle_id).first())
        self.assertIsNotNone(self.db.query(MediaAsset).filter(MediaAsset.id == newest_id).first())

        usage_seq = iter([
            SimpleNamespace(total=1000, used=900, free=100),
            SimpleNamespace(total=1000, used=600, free=400),
            SimpleNamespace(total=1000, used=300, free=700),
        ])
        with patch("shutil.disk_usage", side_effect=lambda _p: next(usage_seq)):
            ex_real, _ = await self._run_cleanup({
                "max_usage_percent": 50,
                "purge_missing_records": False,
                "dry_run": False,
            })
        self.assertEqual(ex_real.status, "finished")
        self.db.expire_all()
        self.assertIsNone(self.db.query(MediaAsset).filter(MediaAsset.id == oldest_id).first())
        self.assertIsNone(self.db.query(MediaAsset).filter(MediaAsset.id == middle_id).first())
        self.assertIsNotNone(self.db.query(MediaAsset).filter(MediaAsset.id == newest_id).first())

    async def test_cloudhub_scope_confinement_protects_owner_files(self):
        owner_old_id = self._create_asset(self.owner_root, "owner_old.mp4", age_hours=50).id
        ch_old_id = self._create_asset(self.ch_rec, "ch_old.mp4", age_hours=50).id

        ex, _ = await self._run_cleanup({
            "folder_id": None,
            "scope_cloudhub_only": True,
            "max_age_hours": 10,
            "purge_missing_records": False,
        })
        self.assertEqual(ex.status, "finished")
        self.db.expire_all()
        self.assertIsNone(self.db.query(MediaAsset).filter(MediaAsset.id == ch_old_id).first())
        self.assertIsNotNone(self.db.query(MediaAsset).filter(MediaAsset.id == owner_old_id).first())


class TestMediaCleanupApiAndRbac(unittest.TestCase):
    def setUp(self):
        init_db()
        self.db = SessionLocal()
        self.client = TestClient(app)
        self.tmpdir = tempfile.mkdtemp(prefix="ffgui_cleanup_api_")
        self.storage = Storage(name="API Cleanup Storage", path=self.tmpdir, type="media")
        self.db.add(self.storage)
        self.db.commit()
        self.db.refresh(self.storage)
        self.owner_root, self.cloudhub_root = ensure_storage_system_folders(self.db, self.storage)

        self.node_id = "node-cleanup-test"
        self.secret = "secret-cleanup-test-key"
        self.settings = self.db.query(SystemSettings).first()
        if not self.settings:
            self.settings = SystemSettings()
            self.db.add(self.settings)
            self.db.commit()
            self.db.refresh(self.settings)
        self._orig_pw = self.settings.gui_password
        self._orig_node_id = self.settings.cloudhub_node_id
        self._orig_secret = self.settings.cloudhub_tunnel_secret
        self._orig_sso = self.settings.cloudhub_sso_enabled
        self.settings.gui_password = None
        self.settings.cloudhub_node_id = self.node_id
        self.settings.cloudhub_tunnel_secret = self.secret
        self.settings.cloudhub_sso_enabled = True
        self.db.commit()
        self.tunnel_client = CloudTunnelClient(app, SessionLocal)
        self.created_task_ids = []

    def tearDown(self):
        for tid in self.created_task_ids:
            self.db.query(ScheduledTask).filter(ScheduledTask.id == tid).delete()
        s = self.db.query(SystemSettings).first()
        if s:
            s.gui_password = self._orig_pw
            s.cloudhub_node_id = self._orig_node_id
            s.cloudhub_tunnel_secret = self._orig_secret
            s.cloudhub_sso_enabled = self._orig_sso
        self.db.query(MediaFolder).filter(MediaFolder.storage_id == self.storage.id).delete()
        self.db.query(Storage).filter(Storage.id == self.storage.id).delete()
        self.db.commit()
        self.db.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _tunnel_json(self, method: str, path: str, username: str, media_level: str, payload: dict = None):
        ws = _MockWS()
        token = _sign_authz(
            self.node_id,
            username,
            self.secret,
            {"media": media_level, "processes": {"by_type": {"task": "admin"}, "default": "admin"}},
        )
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"content-type": "application/json"} if body else {}
        frame = {
            "type": "http_req",
            "stream_id": "mc1",
            "method": method,
            "path": path,
            "query": "",
            "headers": headers,
            "body": base64.b64encode(body).decode("ascii") if body else None,
            "sso_assertion": _sign_sso(self.node_id, username, self.secret),
            "authz_assertion": token,
            "supports_stream": False,
        }
        asyncio.run(self.tunnel_client._handle_asgi_http(ws, frame, self.secret, True))
        resp = ws.sent[0]
        raw_body = base64.b64decode(resp["body"]) if resp.get("body") else b""
        parsed = json.loads(raw_body.decode("utf-8")) if raw_body.startswith((b"{", b"[")) else raw_body
        return resp["status_code"], parsed

    def test_rbac_validation_and_cloudhub_confinement_via_api(self):
        # 1. media:manage rejected (403)
        c403, _ = self._tunnel_json(
            "POST",
            "/tasks",
            "mgr",
            "manage",
            {
                "name": "CH Manage Cleanup",
                "command": "system://media_cleanup",
                "schedule_type": "manual",
                "input_config": {"type": "media_cleanup", "storage_id": self.storage.id, "max_age_hours": 24},
            },
        )
        self.assertEqual(c403, 403)

        # 2. CloudHub media:admin cannot target Local/Owner folder (403)
        c_owner_dir, _ = self._tunnel_json(
            "POST",
            "/tasks",
            "ch_admin",
            "admin",
            {
                "name": "CH Target Owner",
                "command": "system://media_cleanup",
                "schedule_type": "manual",
                "input_config": {
                    "type": "media_cleanup",
                    "storage_id": self.storage.id,
                    "folder_id": self.owner_root.id,
                    "max_age_hours": 24,
                },
            },
        )
        self.assertEqual(c_owner_dir, 403)

        # 3. CloudHub media:admin without folder_id succeeds and forces scope_cloudhub_only=True
        c_ok, data = self._tunnel_json(
            "POST",
            "/tasks",
            "ch_admin",
            "admin",
            {
                "name": "CH Valid Cleanup",
                "command": "system://media_cleanup",
                "schedule_type": "manual",
                "input_config": {
                    "type": "media_cleanup",
                    "storage_id": self.storage.id,
                    "scope_cloudhub_only": False,
                    "max_age_hours": 24,
                },
            },
        )
        self.assertEqual(c_ok, 200)
        self.created_task_ids.append(data["id"])
        self.assertTrue(data["input_config"]["scope_cloudhub_only"])

        # 4. Owner-scoped cleanup task cannot be modified/triggered/deleted by CloudHub admin
        res_owner_task = self.client.post(
            "/tasks",
            json={
                "name": "Owner Root Cleanup",
                "command": "system://media_cleanup",
                "schedule_type": "manual",
                "input_config": {
                    "type": "media_cleanup",
                    "storage_id": self.storage.id,
                    "folder_id": None,
                    "max_age_hours": 48,
                },
            },
        )
        self.assertEqual(res_owner_task.status_code, 200)
        owner_tid = res_owner_task.json()["id"]
        self.created_task_ids.append(owner_tid)
        self.assertFalse(res_owner_task.json()["input_config"]["scope_cloudhub_only"])

        self.assertEqual(self._tunnel_json("PUT", f"/tasks/{owner_tid}", "ch_admin", "admin", {"name": "Hijack"})[0], 403)
        self.assertEqual(self._tunnel_json("POST", f"/tasks/{owner_tid}/trigger", "ch_admin", "admin")[0], 403)
        self.assertEqual(self._tunnel_json("DELETE", f"/tasks/{owner_tid}", "ch_admin", "admin")[0], 403)

        # 5. Reject config with no active rules (400)
        res_empty = self.client.post(
            "/tasks",
            json={
                "name": "Invalid No Rules",
                "command": "system://media_cleanup",
                "schedule_type": "manual",
                "input_config": {
                    "type": "media_cleanup",
                    "storage_id": self.storage.id,
                    "purge_missing_records": False,
                },
            },
        )
        self.assertEqual(res_empty.status_code, 400)

        # 6. Cannot clone media_cleanup as FFmpeg service (400)
        res_clone = self.client.post(f"/tasks/{owner_tid}/clone-as-service")
        self.assertEqual(res_clone.status_code, 400)
