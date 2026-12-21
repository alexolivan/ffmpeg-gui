import os
import sys
import unittest
from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from main import app

class TestDecklinkEndpoints(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    @patch("asyncio.create_subprocess_exec")
    def test_get_decklink_devices(self, mock_exec):
        mock_proc_sources = AsyncMock()
        mock_proc_sources.communicate.return_value = (
            b"Auto-detected sources for decklink:\n  [DeckLink Mini Recorder 4K]\n",
            b""
        )
        
        mock_proc_sinks = AsyncMock()
        mock_proc_sinks.communicate.return_value = (
            b"Auto-detected sinks for decklink:\n  [DeckLink Mini Monitor 4K]\n",
            b""
        )
        
        mock_exec.side_effect = [mock_proc_sources, mock_proc_sinks]
        
        response = self.client.get("/decklink/devices")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn("inputs", data)
        self.assertIn("outputs", data)
        self.assertEqual(data["inputs"], ["DeckLink Mini Recorder 4K"])
        self.assertEqual(data["outputs"], ["DeckLink Mini Monitor 4K"])

    @patch("asyncio.create_subprocess_exec")
    def test_get_decklink_formats(self, mock_exec):
        mock_proc = AsyncMock()
        mock_proc.communicate.return_value = (
            b"",
            b"[decklink @ 0x55aaee] format_code   description\n[decklink @ 0x55aaee] hp50          1080p50\n"
        )
        mock_exec.return_value = mock_proc
        
        response = self.client.get("/decklink/formats?device=DeckLink%20Mini%20Recorder%204K")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["code"], "hp50")
        self.assertEqual(data[0]["description"], "1080p50")

    @patch("asyncio.create_subprocess_exec")
    def test_get_decklink_devices_modern_format(self, mock_exec):
        mock_proc_sources = AsyncMock()
        mock_proc_sources.communicate.return_value = (
            b"Auto-detected sources for decklink:\n  30:00000000:001e0300 [Intensity Pro] (none)\n",
            b""
        )
        
        mock_proc_sinks = AsyncMock()
        mock_proc_sinks.communicate.return_value = (
            b"Auto-detected sinks for decklink:\n  30:00000000:001e0300 [Intensity Pro] (none)\n",
            b""
        )
        
        mock_exec.side_effect = [mock_proc_sources, mock_proc_sinks]
        
        response = self.client.get("/decklink/devices")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["inputs"], ["Intensity Pro"])
        self.assertEqual(data["outputs"], ["Intensity Pro"])
        self.assertIn("device_details", data)

    @patch("asyncio.create_subprocess_exec")
    def test_get_decklink_formats_modern_format(self, mock_exec):
        mock_proc = AsyncMock()
        mock_proc.communicate.return_value = (
            b"",
            b"[in#0 @ 0x55ec4b562b80] Supported formats for 'Intensity Pro':\n"
            b"\tformat_code\tdescription\n"
            b"\tntsc\t\t720x486 at 30000/1001 fps (interlaced, lower field first)\n"
            b"\tpal \t\t720x576 at 25000/1000 fps (interlaced, upper field first)\n"
            b"Error opening input file Intensity Pro.\n"
        )
        mock_exec.return_value = mock_proc
        
        response = self.client.get("/decklink/formats?device=Intensity%20Pro")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data), 2)
        self.assertEqual(data[0]["code"], "ntsc")
        self.assertEqual(data[1]["code"], "pal")

    @patch("asyncio.create_subprocess_exec")
    def test_get_decklink_devices_dual_identical_duo2(self, mock_exec):
        sources_out = (
            b"Auto-detected sources for decklink:\n"
            b"  81:696bd270:00000000 [DeckLink Duo (1)] (none)\n"
            b"  81:696bd271:00000000 [DeckLink Duo (2)] (none)\n"
            b"  81:696bd272:00000000 [DeckLink Duo (3)] (none)\n"
            b"  81:696bd273:00000000 [DeckLink Duo (4)] (none)\n"
            b"  81:3d45bb70:00000000 [DeckLink Duo (1)] (none)\n"
            b"  81:3d45bb71:00000000 [DeckLink Duo (2)] (none)\n"
            b"  81:3d45bb72:00000000 [DeckLink Duo (3)] (none)\n"
            b"  81:3d45bb73:00000000 [DeckLink Duo (4)] (none)\n"
        )
        mock_proc_sources = AsyncMock()
        mock_proc_sources.communicate.return_value = (sources_out, b"")
        mock_proc_sinks = AsyncMock()
        mock_proc_sinks.communicate.return_value = (sources_out, b"")
        mock_exec.side_effect = [mock_proc_sources, mock_proc_sinks]

        dl_devices = [
            {"index": 0, "display_name": "DeckLink Duo (1)", "model_name": "DeckLink Duo 2", "persistent_id": 0x696bd270, "device_group_id": 0x696bd270, "sub_device_index": 0, "num_sub_devices": 4, "duplex_mode": "half", "video_input_connections": 1, "video_output_connections": 1},
            {"index": 1, "display_name": "DeckLink Duo (2)", "model_name": "DeckLink Duo 2", "persistent_id": 0x696bd271, "device_group_id": 0x696bd270, "sub_device_index": 1, "num_sub_devices": 4, "duplex_mode": "half", "video_input_connections": 1, "video_output_connections": 1},
            {"index": 2, "display_name": "DeckLink Duo (3)", "model_name": "DeckLink Duo 2", "persistent_id": 0x696bd272, "device_group_id": 0x696bd270, "sub_device_index": 2, "num_sub_devices": 4, "duplex_mode": "half", "video_input_connections": 1, "video_output_connections": 1},
            {"index": 3, "display_name": "DeckLink Duo (4)", "model_name": "DeckLink Duo 2", "persistent_id": 0x696bd273, "device_group_id": 0x696bd270, "sub_device_index": 3, "num_sub_devices": 4, "duplex_mode": "half", "video_input_connections": 1, "video_output_connections": 1},
            {"index": 4, "display_name": "DeckLink Duo (1)", "model_name": "DeckLink Duo 2", "persistent_id": 0x3d45bb70, "device_group_id": 0x3d45bb70, "sub_device_index": 0, "num_sub_devices": 4, "duplex_mode": "full", "video_input_connections": 1, "video_output_connections": 1},
            {"index": 5, "display_name": "DeckLink Duo (2)", "model_name": "DeckLink Duo 2", "persistent_id": 0x3d45bb71, "device_group_id": 0x3d45bb70, "sub_device_index": 1, "num_sub_devices": 4, "duplex_mode": "full", "video_input_connections": 1, "video_output_connections": 1},
            {"index": 6, "display_name": "DeckLink Duo (3)", "model_name": "DeckLink Duo 2", "persistent_id": 0x3d45bb72, "device_group_id": 0x3d45bb70, "sub_device_index": 2, "num_sub_devices": 4, "duplex_mode": "inactive", "video_input_connections": 1, "video_output_connections": 1},
            {"index": 7, "display_name": "DeckLink Duo (4)", "model_name": "DeckLink Duo 2", "persistent_id": 0x3d45bb73, "device_group_id": 0x3d45bb70, "sub_device_index": 3, "num_sub_devices": 4, "duplex_mode": "inactive", "video_input_connections": 1, "video_output_connections": 1},
        ]

        with patch("main.decklink_manager.get_devices", AsyncMock(return_value=dl_devices)):
            response = self.client.get("/decklink/devices")

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data["inputs"]), 8)
        self.assertEqual(len(data["outputs"]), 8)
        self.assertEqual(data["inputs"][0], "81:696bd270:00000000")
        self.assertEqual(data["inputs"][4], "81:3d45bb70:00000000")

        d_card1 = data["device_details"]["81:696bd270:00000000"]
        d_card2_ch3 = data["device_details"]["81:3d45bb72:00000000"]
        d_card1_ch3 = data["device_details"]["81:696bd272:00000000"]

        self.assertEqual(d_card1["display_name"], "DeckLink Duo (1)")
        self.assertEqual(d_card1["card_index"], 1)
        self.assertEqual(d_card1["legacy_alias"], "DeckLink Duo (1)")
        self.assertTrue(d_card1["is_duplicate_name"])
        self.assertEqual(data["device_details"]["81:3d45bb70:00000000"]["card_index"], 2)
        self.assertIsNone(data["device_details"]["81:3d45bb70:00000000"]["legacy_alias"])
        # Distinct duplex states preserved per physical card without overwriting
        self.assertFalse(d_card1_ch3["is_inactive"])
        self.assertTrue(d_card2_ch3["is_inactive"])

    def test_get_effective_ffmpeg_path_filters_software_type_and_feature(self):
        import tempfile
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from sqlalchemy.pool import StaticPool
        import database.db as db_module
        from database.models import Base, SoftwareBuild
        from main import get_effective_ffmpeg_path

        with tempfile.TemporaryDirectory() as tmp:
            ctl_bin = os.path.join(tmp, "decklink-ctl")
            pw_bin = os.path.join(tmp, "pipewire")
            ff_plain = os.path.join(tmp, "ffmpeg_plain")
            ff_dl = os.path.join(tmp, "ffmpeg_dl")
            for p in (ctl_bin, pw_bin, ff_plain, ff_dl):
                with open(p, "w") as fh:
                    fh.write("#!/bin/sh\n")
                os.chmod(p, 0o755)

            engine = create_engine(
                "sqlite:///:memory:",
                connect_args={"check_same_thread": False},
                poolclass=StaticPool,
            )
            Base.metadata.create_all(engine)
            Session = sessionmaker(bind=engine)
            with Session() as db:
                db.add_all([
                    SoftwareBuild(id=2, name="Helper", software_type="decklink_tools", version_tag="1.0", is_default=True, status="ready", binary_path=ctl_bin),
                    SoftwareBuild(id=4, name="PipeWire", software_type="pipewire", version_tag="1.0", is_default=True, status="ready", binary_path=pw_bin),
                    SoftwareBuild(id=6, name="FFmpeg Plain", software_type="ffmpeg", version_tag="n7.1.3", is_default=True, status="ready", binary_path=ff_plain, build_options={}),
                    SoftwareBuild(id=9, name="FFmpeg DeckLink", software_type="ffmpeg", version_tag="n7.1.3", is_default=False, status="ready", binary_path=ff_dl, build_options={"decklink": True}),
                ])
                db.commit()

            with patch.object(db_module, "SessionLocal", Session):
                self.assertEqual(get_effective_ffmpeg_path(), ff_plain)
                self.assertEqual(get_effective_ffmpeg_path(require_feature="decklink"), ff_dl)
            engine.dispose()

    @patch("asyncio.create_subprocess_exec")
    def test_get_decklink_devices_mini_monitor_playback_only_and_ctl_fallback(self, mock_exec):
        empty_proc = AsyncMock()
        empty_proc.communicate.return_value = (b"", b"")
        sinks_proc = AsyncMock()
        sinks_proc.communicate.return_value = (
            b"Auto-detected sinks for decklink:\n  66:00000000:00420400 [DeckLink Mini Monitor] (none)\n",
            b"",
        )
        # 1: -sources empty, 2: fallback -i dummy empty, 3: -sinks Mini Monitor
        mock_exec.side_effect = [empty_proc, empty_proc, sinks_proc]

        dl_mini = [
            {
                "index": 0,
                "display_name": "DeckLink Mini Monitor",
                "model_name": "DeckLink Mini Monitor",
                "persistent_id": 0,
                "topological_id": 4326400,
                "sub_device_index": 0,
                "num_sub_devices": 1,
                "duplex_mode": "simplex",
                "supports_capture": False,
                "supports_playback": True,
                "video_input_connections": 0,
                "video_output_connections": 3,
            }
        ]
        with patch("main.decklink_manager.get_devices", AsyncMock(return_value=dl_mini)):
            res = self.client.get("/decklink/devices")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["inputs"], [])
        self.assertEqual(body["outputs"], ["DeckLink Mini Monitor"])
        self.assertFalse(body["device_details"]["DeckLink Mini Monitor"]["supports_capture"])
        self.assertTrue(body["device_details"]["DeckLink Mini Monitor"]["supports_playback"])

        # Fallback when FFmpeg returns zero entries for both directions
        mock_exec.side_effect = [empty_proc, empty_proc, empty_proc, empty_proc]
        with patch("main.decklink_manager.get_devices", AsyncMock(return_value=dl_mini)):
            res_fb = self.client.get("/decklink/devices")
        self.assertEqual(res_fb.status_code, 200)
        fb_body = res_fb.json()
        self.assertEqual(fb_body["inputs"], [])
        self.assertEqual(fb_body["outputs"], ["DeckLink Mini Monitor"])

    @patch("asyncio.create_subprocess_exec")
    def test_get_decklink_formats_output_direction_uses_nullsrc_probe(self, mock_exec):
        mock_proc = AsyncMock()
        mock_proc.communicate.return_value = (
            b"",
            b"[decklink @ 0x55] format_code   description\n"
            b"[decklink @ 0x55] Hi50          1080i50\n"
            b"[decklink @ 0x55] hp50          1080p50\n",
        )
        mock_exec.return_value = mock_proc

        res = self.client.get("/decklink/formats?device=DeckLink%20Mini%20Monitor&direction=output")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual([f["code"] for f in data], ["Hi50", "hp50"])

        called_args = mock_exec.call_args[0]
        self.assertIn("-f", called_args)
        self.assertIn("lavfi", called_args)
        self.assertIn("nullsrc", called_args)
        self.assertEqual(called_args[-1], "DeckLink Mini Monitor")


if __name__ == "__main__":
    unittest.main()
