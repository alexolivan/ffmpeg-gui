import asyncio
import base64
import datetime
import hashlib
import hmac
import json
import os
import shutil
import tempfile
import time
import unittest
from unittest.mock import patch

from core.cloud_tunnel_client import CloudTunnelClient
from core.media_manager import (
    CLOUDHUB_ROOT_DIR,
    ensure_storage_system_folders,
)
from core.media_recording import (
    ServiceSegmentWatcher,
    enforce_service_max_segments,
    upsert_and_ingest_media_file,
)
from core.scheduler import Scheduler
from database.db import SessionLocal, init_db
from database.models import (
    MediaAsset,
    MediaFolder,
    ScheduledTask,
    Service,
    Storage,
    SystemSettings,
    TaskExecution,
)
from main import app


def _sign_sso(node_id: str, username: str, secret: str) -> str:
    now = int(time.time())
    exp = now + 60
    payload = f"{node_id}:{username}:{now}:{exp}"
    sig = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}:{sig}"


def _sign_authz(node_id: str, username: str, secret: str, scopes: dict) -> str:
    now = int(time.time())
    exp = now + 60
    claims = {"user": username, "channel": "cloudhub", "scopes": scopes}
    b64 = base64.urlsafe_b64encode(json.dumps(claims).encode("utf-8")).decode("ascii").rstrip("=")
    payload = f"{node_id}:{username}:{b64}:{now}:{exp}"
    sig = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}:{sig}"


class _MockWS:
    def __init__(self):
        self.sent = []

    async def send(self, payload: str):
        self.sent.append(json.loads(payload))


class TestMediaPhase2Integration(unittest.TestCase):
    def setUp(self):
        init_db()
        self.db = SessionLocal()
        self.tmp_dir = tempfile.mkdtemp(prefix="ffmpeg_media_p2_")

        # Clean tables touched in isolation
        self.db.query(TaskExecution).delete()
        self.db.query(ScheduledTask).delete()
        self.db.query(Service).delete()
        self.db.query(MediaAsset).delete()
        self.db.query(MediaFolder).delete()
        self.db.query(Storage).filter(Storage.type == "media").delete()
        self.db.commit()

        self.storage = Storage(name="Phase2 Media Vol", path=self.tmp_dir, type="media")
        self.db.add(self.storage)
        self.db.commit()
        self.db.refresh(self.storage)

        self.owner_root, self.cloudhub_root = ensure_storage_system_folders(self.db, self.storage)

        self.secret = "phase2_tunnel_secret_987654"
        self.node_id = "ch_phase2_edge"
        sys_cfg = self.db.query(SystemSettings).first()
        if not sys_cfg:
            sys_cfg = SystemSettings(node_name="Phase2 Edge")
            self.db.add(sys_cfg)
        sys_cfg.cloudhub_enabled = True
        sys_cfg.cloudhub_sso_enabled = True
        sys_cfg.cloudhub_node_id = self.node_id
        sys_cfg.cloudhub_tunnel_secret = self.secret
        self.db.commit()

        self.tunnel_client = CloudTunnelClient(asgi_app=app, db_session_factory=SessionLocal)

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _tunnel_http(
        self,
        method: str,
        path: str,
        username: str,
        scopes: dict,
        body: bytes = b"",
    ):
        ws = _MockWS()
        token = _sign_authz(self.node_id, username, self.secret, scopes)
        frame = {
            "type": "http_req",
            "stream_id": f"s_{method}_{path}_{username}",
            "method": method,
            "path": path,
            "query": "",
            "headers": {"content-type": "application/json"},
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

    def test_segment_watcher_tracks_recording_ready_and_fifo_prunes_max_segments(self):
        rec_dir = os.path.join(self.tmp_dir, CLOUDHUB_ROOT_DIR, "rec_svc")
        os.makedirs(rec_dir, exist_ok=True)
        seg_list_path = os.path.join(self.tmp_dir, "segments.txt")

        svc = Service(
            name="24x7 Segment Recorder",
            service_type="ffmpeg_stream",
            status="running",
            config={"input_config": {}, "output_config": {"type": "file"}, "filter_config": {}},
        )
        self.db.add(svc)
        self.db.commit()
        self.db.refresh(svc)

        watcher = ServiceSegmentWatcher(
            service_id=svc.id,
            db_session_factory=SessionLocal,
            out_dir=rec_dir,
            prefix="cam1",
            ext="mp4",
            segment_list_path=seg_list_path,
            max_segments=2,
            poll_interval=0.2,
        )
        watcher.prepare()

        seg1 = os.path.join(rec_dir, "cam1_2026-11-30_10-00-00.mp4")
        seg2 = os.path.join(rec_dir, "cam1_2026-11-30_10-15-00.mp4")
        seg3 = os.path.join(rec_dir, "cam1_2026-11-30_10-30-00.mp4")
        seg4_open = os.path.join(rec_dir, "cam1_2026-11-30_10-45-00.mp4")
        for p in (seg1, seg2, seg3, seg4_open):
            with open(p, "wb") as f:
                f.write(b"MP4_SEGMENT_BYTES_" + os.path.basename(p).encode("utf-8"))

        # Wait slightly so mtimes order seg4_open newest, and mark seg1..seg3 closed
        with open(seg_list_path, "w", encoding="utf-8") as sf:
            sf.write(f"{os.path.basename(seg1)}\n{os.path.basename(seg2)}\n{os.path.basename(seg3)}\n")

        async def _run_poll_and_finalize():
            with patch("core.media_ingestor.MediaIngestor.resolve_ffprobe_binary", return_value=None):
                await watcher.poll_once()

                # Before finalize: seg4_open is marked recording; seg2 and seg3 kept ready, seg1 pruned by max_segments=2
                self.db.expire_all()
                assets_mid = (
                    self.db.query(MediaAsset)
                    .filter(MediaAsset.source_service_id == svc.id)
                    .order_by(MediaAsset.id.asc())
                    .all()
                )
                statuses_mid = {a.filename: a.status for a in assets_mid}
                self.assertNotIn("cam1_2026-11-30_10-00-00.mp4", statuses_mid)
                self.assertEqual(statuses_mid.get("cam1_2026-11-30_10-15-00.mp4"), "ready")
                self.assertEqual(statuses_mid.get("cam1_2026-11-30_10-30-00.mp4"), "ready")
                self.assertEqual(statuses_mid.get("cam1_2026-11-30_10-45-00.mp4"), "recording")
                self.assertFalse(os.path.exists(seg1))

                # Finalize service stop -> promotes seg4_open to ready and prunes seg2 so 2 newest remain
                await watcher.finalize()

        asyncio.run(_run_poll_and_finalize())

        self.db.expire_all()
        assets_end = (
            self.db.query(MediaAsset)
            .filter(MediaAsset.source_service_id == svc.id)
            .all()
        )
        filenames_end = sorted(a.filename for a in assets_end)
        self.assertEqual(
            filenames_end,
            ["cam1_2026-11-30_10-30-00.mp4", "cam1_2026-11-30_10-45-00.mp4"],
        )
        self.assertTrue(all(a.status == "ready" for a in assets_end))
        self.assertFalse(os.path.exists(seg2))
        self.assertTrue(os.path.exists(seg4_open))

    def test_scheduler_overlap_guard_blocks_parallel_execution(self):
        class _DummyTM:
            def __init__(self):
                self.started = []

            async def start_execution(self, exec_id: int):
                self.started.append(exec_id)

        past = datetime.datetime.utcnow() - datetime.timedelta(minutes=2)
        task = ScheduledTask(
            name="Long VOD Transcode",
            is_active=True,
            input_config={"type": "file", "path": "/tmp/in.mp4"},
            output_config={"type": "file", "path": "/tmp/out.mp4"},
            codec_config={"vcodec": "libx264", "acodec": "aac"},
            schedule_type="recurring",
            schedule_cron="* * * * *",
            next_run=past,
            duration_type="infinite",
        )
        self.db.add(task)
        self.db.commit()
        self.db.refresh(task)

        active_exec = TaskExecution(
            task_id=task.id,
            status="running",
            retry_count=0,
        )
        self.db.add(active_exec)
        self.db.commit()

        tm = _DummyTM()
        scheduler = Scheduler(db_session_factory=SessionLocal, task_manager=tm, poll_interval=5.0)
        asyncio.run(scheduler.poll_due_tasks())

        self.db.expire_all()
        execs = self.db.query(TaskExecution).filter(TaskExecution.task_id == task.id).all()
        self.assertEqual(len(execs), 1)
        self.assertEqual(tm.started, [])
        refreshed_task = self.db.query(ScheduledTask).get(task.id)
        self.assertGreater(refreshed_task.next_run, past)

    def test_cloudhub_manual_path_confinement_and_cross_reference_summary(self):
        # Create Ana's private folder + asset inside it
        ana_dir = os.path.join(self.tmp_dir, CLOUDHUB_ROOT_DIR, "ana_priv")
        os.makedirs(ana_dir, exist_ok=True)
        ana_file = os.path.join(ana_dir, "intro.png")
        with open(ana_file, "wb") as f:
            f.write(b"PNG_DATA")

        ana_folder = MediaFolder(
            storage_id=self.storage.id,
            parent_id=self.cloudhub_root.id,
            name="ana_priv",
            relative_dir=f"{CLOUDHUB_ROOT_DIR}/ana_priv",
            is_system=False,
            is_owner_folder=False,
            owner_username="ana",
            visibility="private",
            created_by="ana",
        )
        self.db.add(ana_folder)
        self.db.commit()
        self.db.refresh(ana_folder)

        ana_asset = MediaAsset(
            storage_id=self.storage.id,
            folder_id=ana_folder.id,
            relative_path=f"{CLOUDHUB_ROOT_DIR}/ana_priv/intro.png",
            filename="intro.png",
            media_kind="image",
            status="ready",
            origin="upload",
            size_bytes=8,
            has_alpha=True,
            browser_playable=True,
            created_by="ana",
            created_channel="cloudhub",
        )
        self.db.add(ana_asset)
        self.db.commit()
        self.db.refresh(ana_asset)

        # Service references Ana's private asset via media_asset_id
        svc = Service(
            name="Ana Graphic Overlay Channel",
            service_type="ffmpeg_stream",
            status="stopped",
            config={
                "input_config": {"has_video": True, "has_audio": True, "input1": {"type": "lavfi_video", "pattern": "testsrc"}},
                "output_config": {"type": "udp", "host": "127.0.0.1", "port": "5555"},
                "codec_config": {"vcodec": "libx264", "acodec": "aac"},
                "filter_config": {
                    "overlays": [{"type": "image", "media_source_mode": "managed", "media_asset_id": ana_asset.id, "x": "10", "y": "10"}]
                },
            },
        )
        self.db.add(svc)
        self.db.commit()
        self.db.refresh(svc)

        # Bruno has media=none globally, but monitor permission on svc -> can fetch /summary (with can_preview=False) but NOT /assets/{id} or /stream
        bruno_scopes = {
            "dashboard": "monitor",
            "hardware": "none",
            "media": "none",
            "settings": "none",
            "forge": "none",
            "processes": {"default": "none", "services": {str(svc.id): "admin"}, "tasks": {}},
        }
        sc_sum, sum_data = self._tunnel_http("GET", f"/api/media/assets/{ana_asset.id}/summary", "bruno", bruno_scopes)
        self.assertEqual(sc_sum, 200)
        self.assertEqual(sum_data["filename"], "intro.png")
        self.assertFalse(sum_data["can_preview"])

        sc_stream, _ = self._tunnel_http("GET", f"/api/media/assets/{ana_asset.id}/stream", "bruno", bruno_scopes)
        self.assertEqual(sc_stream, 403)

        # CloudHub manage user CANNOT configure a service with arbitrary host path (/etc/passwd) or Local/Owner manual output
        ch_mgr_scopes = {
            "dashboard": "admin",
            "hardware": "admin",
            "media": "manage",
            "settings": "none",
            "forge": "none",
            "processes": {"default": "admin", "by_type": {"ffmpeg_stream": "admin"}, "services": {}, "tasks": {}},
        }
        bad_payload = json.dumps({
            "name": "Escape Test",
            "alias": "ESCAPE",
            "service_type": "ffmpeg_stream",
            "input_config": {"has_video": True, "has_audio": False, "input1": {"type": "file", "path": "/etc/passwd"}},
            "output_config": {"type": "file", "path": os.path.join(self.tmp_dir, "_cloudhub", "out.mp4")},
            "codec_config": {"vcodec": "libx264", "acodec": "none"},
            "filter_config": {},
        }).encode()
        sc_bad_in, _ = self._tunnel_http("POST", "/processes", "bruno", ch_mgr_scopes, body=bad_payload)
        self.assertEqual(sc_bad_in, 403)

        bad_owner_out = json.dumps({
            "name": "Owner Root Write Test",
            "alias": "OWNW",
            "service_type": "ffmpeg_stream",
            "input_config": {"has_video": True, "has_audio": False, "input1": {"type": "lavfi_video", "pattern": "testsrc"}},
            "output_config": {"type": "file", "storage_id": self.storage.id, "relative_path": "owner_escape.mp4"},
            "codec_config": {"vcodec": "libx264", "acodec": "none"},
            "filter_config": {},
        }).encode()
        sc_bad_out, _ = self._tunnel_http("POST", "/processes", "bruno", ch_mgr_scopes, body=bad_owner_out)
        self.assertEqual(sc_bad_out, 403)

        # Valid CloudHub creation using managed output folder in _cloudhub/
        good_payload = json.dumps({
            "name": "Valid CloudHub Managed Record",
            "alias": "CHREC",
            "service_type": "ffmpeg_stream",
            "input_config": {"has_video": True, "has_audio": False, "input1": {"type": "lavfi_video", "pattern": "testsrc"}},
            "output_config": {
                "type": "file",
                "media_source_mode": "managed",
                "media_folder_id": self.cloudhub_root.id,
                "filename_prefix": "ch_feed",
                "container": "mp4_frag",
                "segment_duration_seconds": 600,
                "max_segments": 5,
            },
            "codec_config": {"vcodec": "libx264", "acodec": "none"},
            "filter_config": {},
        }).encode()
        sc_ok, ok_data = self._tunnel_http("POST", "/processes", "bruno", ch_mgr_scopes, body=good_payload)
        self.assertEqual(sc_ok, 200)
        saved_out = ok_data.get("output_config") or ok_data["config"]["output_config"]
        self.assertEqual(saved_out["storage_id"], self.storage.id)
        self.assertEqual(saved_out["media_folder_id"], self.cloudhub_root.id)
