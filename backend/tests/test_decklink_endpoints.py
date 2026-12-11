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

if __name__ == "__main__":
    unittest.main()
