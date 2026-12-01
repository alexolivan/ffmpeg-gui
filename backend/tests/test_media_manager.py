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
from fastapi.testclient import TestClient

from core.cloud_tunnel_client import CloudTunnelClient
from core.media_ingestor import parse_ffprobe_output
from core.media_manager import (
    CLOUDHUB_ROOT_DIR,
    CLOUDHUB_SAFE_CHUNK_SIZE,
    ensure_storage_system_folders,
    resolve_safe_path,
    sanitize_name,
)
from database.db import SessionLocal, init_db
from database.models import MediaAsset, MediaFolder, Service, Storage, SystemSettings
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
    b64 = base64.urlsafe_b64encode(
        json.dumps(claims, separators=(",", ":"), sort_keys=True).encode("utf-8")
    ).decode("ascii")
    payload = f"{node_id}:{username}:{b64}:{now}:{exp}"
    sig = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}:{sig}"


class _MockWS:
    def __init__(self):
        self.sent = []

    async def send(self, text: str):
        self.sent.append(json.loads(text))


class TestMediaIngestorParser(unittest.TestCase):
    def test_classify_mp4_h264_aac_browser_playable(self):
        probe = {
            "format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2", "duration": "120.5", "bit_rate": "4500000"},
            "streams": [
                {"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080, "pix_fmt": "yuv420p", "avg_frame_rate": "25/1"},
                {"codec_type": "audio", "codec_name": "aac", "channels": 2, "sample_rate": "48000"},
            ],
        }
        res = parse_ffprobe_output(probe, "promo.mp4")
        self.assertEqual(res["media_kind"], "video")
        self.assertTrue(res["browser_playable"])
        self.assertFalse(res["has_alpha"])
        self.assertEqual(res["width"], 1920)
        self.assertEqual(res["fps"], 25.0)
        self.assertEqual(res["bitrate_kbps"], 4500)

    def test_classify_mpegts_hevc_not_browser_playable(self):
        probe = {
            "format": {"format_name": "mpegts", "duration": "600.0"},
            "streams": [
                {"codec_type": "video", "codec_name": "hevc", "width": 3840, "height": 2160, "pix_fmt": "yuv420p10le", "r_frame_rate": "50/1"},
            ],
        }
        res = parse_ffprobe_output(probe, "feed.ts")
        self.assertEqual(res["media_kind"], "video")
        self.assertFalse(res["browser_playable"])

    def test_classify_mp3_with_cover_art_as_audio(self):
        probe = {
            "format": {"format_name": "mp3", "duration": "185.0", "bit_rate": "320000"},
            "streams": [
                {"codec_type": "audio", "codec_name": "mp3", "channels": 2, "sample_rate": "44100"},
                {"codec_type": "video", "codec_name": "mjpeg", "width": 500, "height": 500, "disposition": {"attached_pic": 1}},
            ],
        }
        res = parse_ffprobe_output(probe, "song.mp3")
        self.assertEqual(res["media_kind"], "audio")
        self.assertTrue(res["browser_playable"])
        self.assertEqual(res["audio_codec"], "mp3")

    def test_classify_rgba_png_with_alpha(self):
        probe = {
            "format": {"format_name": "png_pipe"},
            "streams": [
                {"codec_type": "video", "codec_name": "png", "width": 400, "height": 120, "pix_fmt": "rgba", "nb_frames": "1"},
            ],
        }
        res = parse_ffprobe_output(probe, "logo.png")
        self.assertEqual(res["media_kind"], "image")
        self.assertTrue(res["has_alpha"])
        self.assertTrue(res["browser_playable"])


class TestMediaPathSafety(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="media_safe_")
        self.outside = tempfile.mkdtemp(prefix="media_out_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        shutil.rmtree(self.outside, ignore_errors=True)

    def test_rejects_traversal_and_symlink_escape(self):
        with self.assertRaises(ValueError):
            resolve_safe_path(self.tmp, "../etc/passwd")
        with self.assertRaises(ValueError):
            resolve_safe_path(self.tmp, "_cloudhub/../../secret")
        with self.assertRaises(ValueError):
            sanitize_name("foo/bar")
        with self.assertRaises(ValueError):
            sanitize_name("_cloudhub")

        # Symlink pointing outside root must be rejected
        sym_link = os.path.join(self.tmp, "escape_dir")
        os.symlink(self.outside, sym_link)
        with self.assertRaises(ValueError):
            resolve_safe_path(self.tmp, "escape_dir/payload.mp4")


class TestMediaManagerAPIAndRBAC(unittest.TestCase):
    def setUp(self):
        init_db()
        self.db = SessionLocal()
        self.client = TestClient(app)
        self.tmp_dir = tempfile.mkdtemp(prefix="media_store_")
        self.secret = "media_test_secret_xyz"
        self.node_id = "ch_media_node"

        self.settings = self.db.query(SystemSettings).first()
        if not self.settings:
            self.settings = SystemSettings()
            self.db.add(self.settings)
            self.db.commit()
            self.db.refresh(self.settings)
        self._orig_pw = self.settings.gui_password
        self._orig_secret = self.settings.cloudhub_tunnel_secret
        self._orig_node_id = self.settings.cloudhub_node_id
        self._orig_sso = self.settings.cloudhub_sso_enabled
        self.settings.gui_password = None
        self.settings.cloudhub_tunnel_secret = self.secret
        self.settings.cloudhub_node_id = self.node_id
        self.settings.cloudhub_sso_enabled = True
        self.db.commit()

        self.storage = Storage(
            name="Test Media Volume",
            path=self.tmp_dir,
            type="media",
            is_default=False,
        )
        self.db.add(self.storage)
        self.db.commit()
        self.db.refresh(self.storage)
        self.owner_root, self.cloudhub_root = ensure_storage_system_folders(self.db, self.storage)
        self.tunnel_client = CloudTunnelClient(app, SessionLocal)

    def tearDown(self):
        self.db.query(Service).filter(Service.name.like("MediaTest %")).delete(synchronize_session=False)
        self.db.query(MediaAsset).filter(MediaAsset.storage_id == self.storage.id).delete(synchronize_session=False)
        self.db.query(MediaFolder).filter(MediaFolder.storage_id == self.storage.id).delete(synchronize_session=False)
        self.db.query(Storage).filter(Storage.id == self.storage.id).delete(synchronize_session=False)

        s = self.db.query(SystemSettings).first()
        if s:
            s.gui_password = self._orig_pw
            s.cloudhub_tunnel_secret = self._orig_secret
            s.cloudhub_node_id = self._orig_node_id
            s.cloudhub_sso_enabled = self._orig_sso
        self.db.commit()
        self.db.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _tunnel_http(self, method: str, path: str, username: str, media_level: str, body: bytes = b"", query: str = "", extra_headers=None):
        ws = _MockWS()
        token = _sign_authz(self.node_id, username, self.secret, {"media": media_level, "dashboard": "monitor"})
        headers = dict(extra_headers or {})
        if body and "content-type" not in {k.lower() for k in headers}:
            headers["content-type"] = "application/json"
        frame = {
            "type": "http_req",
            "stream_id": "m1",
            "method": method,
            "path": path,
            "query": query,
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
        return resp["status_code"], parsed, resp.get("headers", {})

    def test_chunked_upload_range_stream_and_download(self):
        payload_bytes = b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        init_res = self.client.post(
            "/api/media/uploads/init",
            json={
                "storage_id": self.storage.id,
                "folder_id": self.cloudhub_root.id,
                "filename": "sample_clip.bin",
                "total_size_bytes": len(payload_bytes),
                "chunk_size_bytes": 65536,
            },
        )
        self.assertEqual(init_res.status_code, 200)
        upload_id = init_res.json()["upload_id"]

        mid = 16
        c0 = self.client.put(f"/api/media/uploads/{upload_id}/chunk?index=0", content=payload_bytes[:mid])
        self.assertEqual(c0.status_code, 200)
        self.assertEqual(c0.json()["received_bytes"], mid)

        # Out-of-order index must reject cleanly with 409
        bad = self.client.put(f"/api/media/uploads/{upload_id}/chunk?index=5", content=b"bad")
        self.assertEqual(bad.status_code, 409)

        c1 = self.client.put(f"/api/media/uploads/{upload_id}/chunk?index=1", content=payload_bytes[mid:])
        self.assertEqual(c1.status_code, 200)

        done = self.client.post(f"/api/media/uploads/{upload_id}/complete")
        self.assertEqual(done.status_code, 200)
        asset = done.json()
        self.assertEqual(asset["status"], "ready")
        self.assertEqual(asset["size_bytes"], len(payload_bytes))
        asset_id = asset["id"]

        # Range 206 stream
        stream_res = self.client.get(
            f"/api/media/assets/{asset_id}/stream",
            headers={"Range": "bytes=10-19"},
        )
        self.assertEqual(stream_res.status_code, 206)
        self.assertEqual(stream_res.content, payload_bytes[10:20])
        self.assertEqual(stream_res.headers.get("content-range"), f"bytes 10-19/{len(payload_bytes)}")

        # Invalid Range -> 416
        bad_range = self.client.get(
            f"/api/media/assets/{asset_id}/stream",
            headers={"Range": "bytes=9999-10005"},
        )
        self.assertEqual(bad_range.status_code, 416)

        # Download attachment
        dl_res = self.client.get(f"/api/media/assets/{asset_id}/download")
        self.assertEqual(dl_res.status_code, 200)
        self.assertEqual(dl_res.content, payload_bytes)
        self.assertIn("attachment", dl_res.headers.get("content-disposition", ""))

    def test_rescan_discovers_local_and_cloudhub_and_marks_missing(self):
        local_file = os.path.join(self.tmp_dir, "host_logo.svg")
        with open(local_file, "w", encoding="utf-8") as f:
            f.write("<svg></svg>")

        ch_sub = os.path.join(self.tmp_dir, CLOUDHUB_ROOT_DIR, "broadcast_cards")
        os.makedirs(ch_sub, exist_ok=True)
        ch_file = os.path.join(ch_sub, "card.svg")
        with open(ch_file, "w", encoding="utf-8") as f:
            f.write("<svg></svg>")

        res = self.client.post("/api/media/rescan", json={"storage_id": self.storage.id})
        self.assertEqual(res.status_code, 200)
        summary = res.json()
        self.assertEqual(summary["added"], 2)
        self.assertEqual(summary["missing"], 0)

        local_asset = self.db.query(MediaAsset).filter(
            MediaAsset.storage_id == self.storage.id,
            MediaAsset.relative_path == "host_logo.svg",
        ).first()
        self.assertIsNotNone(local_asset)
        self.assertEqual(local_asset.folder_id, self.owner_root.id)
        self.assertEqual(local_asset.media_kind, "image")
        self.assertTrue(local_asset.has_alpha)

        ch_asset = self.db.query(MediaAsset).filter(
            MediaAsset.storage_id == self.storage.id,
            MediaAsset.relative_path == f"{CLOUDHUB_ROOT_DIR}/broadcast_cards/card.svg",
        ).first()
        self.assertIsNotNone(ch_asset)
        ch_folder = self.db.query(MediaFolder).get(ch_asset.folder_id)
        self.assertFalse(ch_folder.is_owner_folder)

        # Remove local file externally and rescan -> marked missing
        os.unlink(local_file)
        res2 = self.client.post("/api/media/rescan", json={"storage_id": self.storage.id})
        self.assertEqual(res2.status_code, 200)
        self.assertEqual(res2.json()["missing"], 1)

        self.db.expire_all()
        self.assertEqual(self.db.query(MediaAsset).get(local_asset.id).status, "missing")

        purge = self.client.post("/api/media/assets/purge-missing", json={"storage_id": self.storage.id})
        self.assertEqual(purge.status_code, 200)
        self.assertEqual(purge.json()["purged"], 1)

    def test_rbac_and_folder_ownership_hierarchy(self):
        # Owner drops a file in Local/Owner (private by default)
        owner_file = os.path.join(self.tmp_dir, "owner_master.svg")
        with open(owner_file, "w", encoding="utf-8") as f:
            f.write("<svg/>")
        self.client.post("/api/media/rescan", json={"storage_id": self.storage.id})
        owner_asset = self.db.query(MediaAsset).filter(
            MediaAsset.storage_id == self.storage.id,
            MediaAsset.relative_path == "owner_master.svg",
        ).first()
        self.assertIsNotNone(owner_asset)

        # 1. Monitor via CloudHub sees Shared/CloudHub ONLY (not Local/Owner while private), cannot upload
        sc, folders, _ = self._tunnel_http("GET", "/api/media/folders", "ana", "monitor", query=f"storage_id={self.storage.id}")
        self.assertEqual(sc, 200)
        folder_ids = [f["id"] for f in folders]
        self.assertIn(self.cloudhub_root.id, folder_ids)
        self.assertNotIn(self.owner_root.id, folder_ids)

        sc_ow, _, _ = self._tunnel_http("GET", f"/api/media/assets/{owner_asset.id}", "ana", "monitor")
        self.assertEqual(sc_ow, 403)

        sc_up, _, _ = self._tunnel_http(
            "POST",
            "/api/media/folders",
            "ana",
            "monitor",
            body=json.dumps({"storage_id": self.storage.id, "parent_id": self.cloudhub_root.id, "name": "blocked"}).encode(),
        )
        self.assertEqual(sc_up, 403)

        # 2. Operate via CloudHub (ana) creates a PRIVATE subfolder in _cloudhub/
        sc_mk, ana_folder, _ = self._tunnel_http(
            "POST",
            "/api/media/folders",
            "ana",
            "operate",
            body=json.dumps({
                "storage_id": self.storage.id,
                "parent_id": self.cloudhub_root.id,
                "name": "ana_private",
                "visibility": "private",
            }).encode(),
        )
        self.assertEqual(sc_mk, 200)
        ana_fid = ana_folder["id"]

        # Operate CANNOT rename (PATCH requires manage) or delete (requires admin)
        sc_ren, _, _ = self._tunnel_http(
            "PATCH",
            f"/api/media/folders/{ana_fid}",
            "ana",
            "operate",
            body=json.dumps({"name": "renamed"}).encode(),
        )
        self.assertEqual(sc_ren, 403)

        # 3. Manage via CloudHub (bruno) CANNOT see or touch ana's private folder, CANNOT delete Shared folders
        sc_b_folders, b_folders, _ = self._tunnel_http("GET", "/api/media/folders", "bruno", "manage", query=f"storage_id={self.storage.id}")
        self.assertEqual(sc_b_folders, 200)
        self.assertNotIn(ana_fid, [f["id"] for f in b_folders])

        sc_b_del, _, _ = self._tunnel_http("DELETE", f"/api/media/folders/{ana_fid}", "bruno", "manage")
        self.assertEqual(sc_b_del, 403)

        # 4. Tenant Admin via CloudHub (carlos: media=admin) CAN inspect & delete ana's private folder (iron hierarchy rule)
        sc_c_folders, c_folders, _ = self._tunnel_http("GET", "/api/media/folders", "carlos", "admin", query=f"storage_id={self.storage.id}")
        self.assertEqual(sc_c_folders, 200)
        self.assertIn(ana_fid, [f["id"] for f in c_folders])
        # Carlos still cannot mutate Local/Owner folder even with media:admin
        sc_c_owner_mut, _, _ = self._tunnel_http(
            "POST",
            "/api/media/folders",
            "carlos",
            "admin",
            body=json.dumps({"storage_id": self.storage.id, "parent_id": self.owner_root.id, "name": "illegal"}).encode(),
        )
        self.assertEqual(sc_c_owner_mut, 403)

        # Owner shares Local/Owner as shared_read -> CloudHub monitor CAN now read owner_asset, still cannot delete it
        share_res = self.client.patch(
            f"/api/media/folders/{self.owner_root.id}",
            json={"visibility": "shared_read"},
        )
        self.assertEqual(share_res.status_code, 200)
        sc_ow2, _, _ = self._tunnel_http("GET", f"/api/media/assets/{owner_asset.id}", "ana", "monitor")
        self.assertEqual(sc_ow2, 200)
        sc_c_del_ow, _, _ = self._tunnel_http("DELETE", f"/api/media/assets/{owner_asset.id}", "carlos", "admin")
        self.assertEqual(sc_c_del_ow, 403)

        # Carlos deletes ana's abandoned private folder cleanly
        sc_c_del_ana, _, _ = self._tunnel_http("DELETE", f"/api/media/folders/{ana_fid}", "carlos", "admin", query="recursive=true")
        self.assertEqual(sc_c_del_ana, 200)

    def test_recording_and_running_service_locks(self):
        rec_asset = MediaAsset(
            storage_id=self.storage.id,
            folder_id=self.cloudhub_root.id,
            relative_path=f"{CLOUDHUB_ROOT_DIR}/live_seg.mkv",
            filename="live_seg.mkv",
            media_kind="video",
            status="recording",
            origin="ffmpeg_output",
            created_by="system",
            created_channel="ffmpeg",
        )
        ready_asset = MediaAsset(
            storage_id=self.storage.id,
            folder_id=self.cloudhub_root.id,
            relative_path=f"{CLOUDHUB_ROOT_DIR}/in_use.svg",
            filename="in_use.svg",
            media_kind="image",
            status="ready",
            origin="upload",
            created_by="admin",
            created_channel="local_gui",
        )
        self.db.add_all([rec_asset, ready_asset])
        self.db.commit()
        self.db.refresh(rec_asset)
        self.db.refresh(ready_asset)

        svc = Service(
            name="MediaTest Running Consumer",
            service_type="ffmpeg_stream",
            status="running",
            config={
                "input_config": {"type": "file", "media_asset_id": ready_asset.id},
                "output_config": {},
                "filter_config": {},
            },
        )
        self.db.add(svc)
        self.db.commit()

        del_rec = self.client.delete(f"/api/media/assets/{rec_asset.id}")
        self.assertEqual(del_rec.status_code, 409)

        del_used = self.client.delete(f"/api/media/assets/{ready_asset.id}?force=true")
        self.assertEqual(del_used.status_code, 409)

    def test_cloudhub_tunnel_clamps_upload_chunk_size_and_reassembles_900kb(self):
        """Regression test for CloudHub 502/1009 on ~900 KB upload: init clamps chunks to 512 KiB."""
        payload_bytes = (b"FLAC_AUDIO_FRAME_SAMPLE_" * 40000)[:900 * 1024]  # 900 KiB > 512 KiB
        sc_init, init_data, _ = self._tunnel_http(
            "POST",
            "/api/media/uploads/init",
            "ana",
            "operate",
            body=json.dumps({
                "storage_id": self.storage.id,
                "folder_id": self.cloudhub_root.id,
                "filename": "intro1.flac",
                "total_size_bytes": len(payload_bytes),
                "chunk_size_bytes": 2 * 1024 * 1024,
            }).encode(),
        )
        self.assertEqual(sc_init, 200)
        self.assertEqual(init_data["chunk_size_bytes"], CLOUDHUB_SAFE_CHUNK_SIZE)

        upload_id = init_data["upload_id"]
        chunk_size = init_data["chunk_size_bytes"]
        idx = 0
        offset = 0
        while offset < len(payload_bytes):
            end = min(len(payload_bytes), offset + chunk_size)
            sc_c, chunk_resp, _ = self._tunnel_http(
                "PUT",
                f"/api/media/uploads/{upload_id}/chunk",
                "ana",
                "operate",
                query=f"index={idx}",
                body=payload_bytes[offset:end],
            )
            self.assertEqual(sc_c, 200)
            self.assertEqual(chunk_resp["received_bytes"], end)
            offset = end
            idx += 1

        self.assertEqual(idx, 2)  # 900 KiB = 512 KiB + 388 KiB
        sc_done, asset_data, _ = self._tunnel_http(
            "POST",
            f"/api/media/uploads/{upload_id}/complete",
            "ana",
            "operate",
        )
        self.assertEqual(sc_done, 200)
        self.assertEqual(asset_data["status"], "ready")
        self.assertEqual(asset_data["size_bytes"], len(payload_bytes))

        stored_path = resolve_safe_path(self.tmp_dir, asset_data["relative_path"])
        with open(stored_path, "rb") as f:
            self.assertEqual(f.read(), payload_bytes)

    def test_list_assets_sorting_and_pagination(self):
        assets_data = [
            ("zeta.mp3", "audio", 300),
            ("alpha.mp4", "video", 900),
            ("beta.png", "image", 100),
        ]
        for fname, kind, size_val in assets_data:
            abs_p = resolve_safe_path(self.tmp_dir, fname)
            with open(abs_p, "wb") as f:
                f.write(b"x" * size_val)
            self.db.add(
                MediaAsset(
                    storage_id=self.storage.id,
                    folder_id=self.owner_root.id,
                    relative_path=fname,
                    filename=fname,
                    media_kind=kind,
                    status="ready",
                    origin="upload",
                    size_bytes=size_val,
                )
            )
        self.db.commit()

        # Default order: filename ASC (case-insensitive)
        r_def = self.client.get(
            f"/api/media/assets?storage_id={self.storage.id}&folder_id={self.owner_root.id}"
        )
        self.assertEqual(r_def.status_code, 200)
        self.assertEqual(r_def.json()["total"], 3)
        self.assertEqual([i["filename"] for i in r_def.json()["items"]], ["alpha.mp4", "beta.png", "zeta.mp3"])

        # Size DESC + pagination limit=2 offset=1
        r_sz = self.client.get(
            f"/api/media/assets?storage_id={self.storage.id}&folder_id={self.owner_root.id}&sort_by=size&sort_dir=desc&limit=2&offset=1"
        )
        self.assertEqual(r_sz.status_code, 200)
        self.assertEqual(r_sz.json()["total"], 3)
        self.assertEqual([i["filename"] for i in r_sz.json()["items"]], ["zeta.mp3", "beta.png"])

    def test_thumbnail_generation_serving_delete_and_orphan_prune(self):
        from PIL import Image
        from core.media_manager import THUMBS_CACHE_DIR, get_asset_thumb_path, get_thumbs_dir

        png_path = os.path.join(self.tmp_dir, "overlay_alpha.png")
        img = Image.new("RGBA", (320, 240), (0, 255, 128, 180))
        img.save(png_path, format="PNG")

        rescan_res = self.client.post("/api/media/rescan", json={"storage_id": self.storage.id})
        self.assertEqual(rescan_res.status_code, 200)

        asset = self.db.query(MediaAsset).filter(
            MediaAsset.storage_id == self.storage.id,
            MediaAsset.relative_path == "overlay_alpha.png",
        ).first()
        self.assertIsNotNone(asset)

        thumb_file = get_asset_thumb_path(self.tmp_dir, asset.id)
        self.assertTrue(os.path.isfile(thumb_file))
        self.assertIn(THUMBS_CACHE_DIR, thumb_file)

        # Serve cached thumbnail via API
        resp_thumb = self.client.get(f"/api/media/assets/{asset.id}/thumb")
        self.assertEqual(resp_thumb.status_code, 200)
        self.assertEqual(resp_thumb.headers.get("content-type"), "image/jpeg")

        # Stray orphan thumbnail in .ffmpeg_gui_thumbs gets pruned on rescan without indexing it as a media asset
        stray_thumb = os.path.join(get_thumbs_dir(self.tmp_dir, create=True), "999999.jpg")
        with open(stray_thumb, "wb") as sf:
            sf.write(b"fake-orphan-thumb")
        rescan2 = self.client.post("/api/media/rescan", json={"storage_id": self.storage.id})
        self.assertEqual(rescan2.status_code, 200)
        self.assertGreaterEqual(rescan2.json()["pruned_thumbs"], 1)
        self.assertFalse(os.path.exists(stray_thumb))
        self.assertIsNone(
            self.db.query(MediaAsset).filter(MediaAsset.relative_path.like(f"%{THUMBS_CACHE_DIR}%")).first()
        )

        # Deleting asset immediately unlinks its cached thumbnail
        del_res = self.client.delete(f"/api/media/assets/{asset.id}")
        self.assertEqual(del_res.status_code, 200)
        self.assertFalse(os.path.exists(thumb_file))
