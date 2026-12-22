import unittest
import os
import shutil
import tempfile
import json
import asyncio
from unittest.mock import patch, MagicMock, AsyncMock
from backend.core.decklink_manager import DecklinkManager


class TestDecklinkManager(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        self.mgr = DecklinkManager()
        self.mgr.clear_cache()

    @patch("subprocess.run")
    def test_get_desktopvideo_version(self, mock_subproc):
        mock_subproc.return_value = MagicMock(returncode=0, stdout="14.2.1-1\n")
        ver = self.mgr.get_desktopvideo_version()
        self.assertEqual(ver, "14.2.1-1")

    @patch("shutil.which", return_value="/usr/bin/BlackmagicFirmwareUpdater")
    @patch("os.path.exists", return_value=True)
    @patch("subprocess.run")
    def test_get_firmware_status_ok(self, mock_subproc, mock_exists, mock_which):
        mock_subproc.return_value = MagicMock(
            returncode=0,
            stdout="[0] DeckLink Duo 2: Firmware is up to date\n[1] DeckLink Duo 2: Firmware is up to date\n",
            stderr="",
        )
        status = self.mgr.get_firmware_status()
        self.assertTrue(status["available"])
        self.assertFalse(status["needs_update"])
        self.assertEqual(len(status["devices"]), 2)

    @patch("shutil.which", return_value="/usr/bin/BlackmagicFirmwareUpdater")
    @patch("os.path.exists", return_value=True)
    @patch("subprocess.run")
    def test_get_firmware_status_needs_update(self, mock_subproc, mock_exists, mock_which):
        mock_subproc.return_value = MagicMock(
            returncode=0,
            stdout="[0] DeckLink Duo 2: Firmware update required\n",
            stderr="",
        )
        status = self.mgr.get_firmware_status()
        self.assertTrue(status["available"])
        self.assertTrue(status["needs_update"])

    @patch.object(DecklinkManager, "get_active_helper_path", return_value="/fake/decklink-ctl")
    async def test_get_devices_mocked(self, mock_path):
        fake_json = {
            "success": True,
            "devices": [
                {
                    "index": 0,
                    "display_name": "DeckLink Duo 2 (1)",
                    "model_name": "DeckLink Duo 2",
                    "persistent_id": 1234567,
                    "topological_id": 1001,
                    "sub_device_index": 0,
                    "num_sub_devices": 4,
                    "duplex_mode": "half",
                    "supports_full_duplex": True,
                    "signal_locked": True,
                    "detected_mode": "1080p50",
                    "detected_pixel_format": "8-bit YUV"
                }
            ]
        }
        
        async def fake_proc(*args, **kwargs):
            mock_p = AsyncMock()
            mock_p.communicate.return_value = (json.dumps(fake_json).encode("utf-8"), b"")
            mock_p.returncode = 0
            return mock_p

        with patch("asyncio.create_subprocess_exec", side_effect=fake_proc):
            devices = await self.mgr.get_devices()
            self.assertEqual(len(devices), 1)
            self.assertEqual(devices[0]["model_name"], "DeckLink Duo 2")
            self.assertTrue(devices[0]["signal_locked"])

    @patch.object(DecklinkManager, "get_active_helper_path", return_value="/fake/decklink-ctl")
    async def test_configure_device_conflict_detection(self, mock_path):
        mock_proc_manager = MagicMock()
        mock_active_proc = MagicMock()
        mock_active_proc.config = {"input_url": "decklink:DeckLink Duo 2 (1)"}
        mock_active_proc.name = "My SDI Stream"
        mock_proc_manager.get_active_processes.return_value = [mock_active_proc]

        res = await self.mgr.configure_device(
            "DeckLink Duo 2 (1)",
            {"duplex": "full"},
            process_manager=mock_proc_manager
        )
        self.assertFalse(res["success"])
        self.assertTrue(res.get("conflict"))
        self.assertIn("My SDI Stream", res["error"])

    def test_enrich_device_metadata_duo2_full_duplex_grouping(self):
        raw_duo2 = [
            {
                "index": 0, "display_name": "DeckLink Duo (1)", "model_name": "DeckLink Duo 2",
                "persistent_id": 1768673904, "topological_id": 5334272, "sub_device_index": 0,
                "num_sub_devices": 4, "profile_id": 828663396, "duplex_mode": "full",
                "video_input_connections": 1, "video_output_connections": 1
            },
            {
                "index": 1, "display_name": "DeckLink Duo (2)", "model_name": "DeckLink Duo 2",
                "persistent_id": 1768673905, "topological_id": 5334274, "sub_device_index": 1,
                "num_sub_devices": 4, "profile_id": 828663396, "duplex_mode": "full",
                "video_input_connections": 1, "video_output_connections": 1
            },
            {
                "index": 2, "display_name": "DeckLink Duo (3)", "model_name": "DeckLink Duo 2",
                "persistent_id": 1768673906, "topological_id": 5334273, "sub_device_index": 2,
                "num_sub_devices": 4, "profile_id": 828663396, "duplex_mode": "inactive",
                "video_input_connections": 1, "video_output_connections": 1
            },
            {
                "index": 3, "display_name": "DeckLink Duo (4)", "model_name": "DeckLink Duo 2",
                "persistent_id": 1768673907, "topological_id": 5334275, "sub_device_index": 3,
                "num_sub_devices": 4, "profile_id": 828663396, "duplex_mode": "inactive",
                "video_input_connections": 1, "video_output_connections": 1
            },
        ]
        enriched = DecklinkManager.enrich_device_metadata(raw_duo2)
        group_ids = {d["card_group_id"] for d in enriched}
        self.assertEqual(group_ids, {"topo_20837"})  # 0x516500 >> 8 == 0x5165 == 20837
        self.assertEqual(enriched[0]["profile_code"], "1dfd")
        self.assertEqual(enriched[0]["connector_mapping"], "SDI 1 + 3 (RX + TX)")
        self.assertEqual(enriched[1]["connector_mapping"], "SDI 2 + 4 (RX + TX)")
        self.assertFalse(enriched[0]["is_inactive"])
        self.assertTrue(enriched[0]["supports_capture"])
        self.assertTrue(enriched[0]["supports_playback"])
        self.assertTrue(enriched[2]["is_inactive"])
        self.assertFalse(enriched[2]["supports_capture"])
        self.assertFalse(enriched[2]["supports_playback"])
        self.assertEqual(enriched[2]["connector_mapping"], "Unmapped (paired with Ch #1)")
        self.assertEqual(enriched[3]["connector_mapping"], "Unmapped (paired with Ch #2)")

    @patch.object(DecklinkManager, "get_active_helper_path", return_value="/fake/decklink-ctl")
    async def test_configure_device_passes_profile_and_video_conn_and_surfaces_errors(self, mock_path):
        captured_cmds = []

        async def fake_proc(*args, **kwargs):
            captured_cmds.append(list(args))
            mock_p = AsyncMock()
            mock_p.communicate.return_value = (
                json.dumps({"success": False, "error": "SetActive failed (HRESULT 0x80004005)"}).encode("utf-8"),
                b""
            )
            mock_p.returncode = 1
            return mock_p

        with patch("asyncio.create_subprocess_exec", side_effect=fake_proc):
            res = await self.mgr.configure_device(
                "1768673904",
                {"profile": "2dhd", "video_input_connection": "sdi"},
            )

        self.assertFalse(res["success"])
        self.assertIn("SetActive failed", res["error"])
        self.assertIn("--profile=2dhd", captured_cmds[0])
        self.assertIn("--video-input-connection=sdi", captured_cmds[0])

    @staticmethod
    def _sample_dual_duo2_devices():
        return [
            {
                "index": 0, "display_name": "DeckLink Duo (1)", "model_name": "DeckLink Duo 2",
                "persistent_id": 1768673904, "topological_id": 0x516500, "device_group_id": 1768673904,
                "sub_device_index": 0, "num_sub_devices": 4, "duplex_mode": "half",
                "video_input_connections": 1, "video_output_connections": 1,
            },
            {
                "index": 1, "display_name": "DeckLink Duo (2)", "model_name": "DeckLink Duo 2",
                "persistent_id": 1768673905, "topological_id": 0x516502, "device_group_id": 1768673904,
                "sub_device_index": 1, "num_sub_devices": 4, "duplex_mode": "half",
                "video_input_connections": 1, "video_output_connections": 1,
            },
            {
                "index": 4, "display_name": "DeckLink Duo (1)", "model_name": "DeckLink Duo 2",
                "persistent_id": 1027980144, "topological_id": 0x51b300, "device_group_id": 1027980144,
                "sub_device_index": 0, "num_sub_devices": 4, "duplex_mode": "full",
                "video_input_connections": 1, "video_output_connections": 1,
            },
            {
                "index": 5, "display_name": "DeckLink Duo (2)", "model_name": "DeckLink Duo 2",
                "persistent_id": 1027980145, "topological_id": 0x51b302, "device_group_id": 1027980144,
                "sub_device_index": 1, "num_sub_devices": 4, "duplex_mode": "full",
                "video_input_connections": 1, "video_output_connections": 1,
            },
            {
                "index": 6, "display_name": "DeckLink Duo (3)", "model_name": "DeckLink Duo 2",
                "persistent_id": 1027980146, "topological_id": 0x51b301, "device_group_id": 1027980144,
                "sub_device_index": 2, "num_sub_devices": 4, "duplex_mode": "inactive",
                "video_input_connections": 1, "video_output_connections": 1,
            },
        ]

    @patch.object(DecklinkManager, "get_active_helper_path", return_value="/fake/decklink-ctl")
    async def test_dual_duo2_grouping_labels_and_active_service_isolation(self, mock_path):
        dual_raw = self._sample_dual_duo2_devices()
        enriched = DecklinkManager.enrich_device_metadata(dual_raw)
        cards = DecklinkManager.group_physical_cards(dual_raw)

        self.assertEqual([c["card_label"] for c in cards], ["DeckLink Duo 2 #1", "DeckLink Duo 2 #2"])
        self.assertEqual([c["physical_index"] for c in cards], [0, 1])
        self.assertTrue(enriched[0]["has_duplicate_name"])
        self.assertTrue(enriched[0]["legacy_display_owner"])
        self.assertFalse(enriched[2]["legacy_display_owner"])

        svc_legacy = MagicMock()
        svc_legacy.id = 1
        svc_legacy.name = "Tac12"
        svc_legacy.alias = None
        svc_legacy.status = "running"
        svc_legacy.config = {"output_config": {"type": "decklink", "device": "DeckLink Duo (1)"}}

        svc_card2 = MagicMock()
        svc_card2.id = 20
        svc_card2.name = "Card2 Feed"
        svc_card2.alias = None
        svc_card2.status = "running"
        svc_card2.config = {"input_config": {"input1": {"type": "decklink", "device": "81:3d45bb70:00000000"}}}

        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.all.return_value = [svc_legacy, svc_card2]

        with patch.object(self.mgr, "get_devices", AsyncMock(return_value=dual_raw)), \
             patch.object(self.mgr, "get_desktopvideo_version", return_value="14.2.1"), \
             patch.object(self.mgr, "get_helper_version", return_value="v1.1.0"), \
             patch.object(self.mgr, "get_firmware_status", return_value={"available": True, "needs_update": False}):
            status = await self.mgr.get_system_status(db=mock_db)

        devs = status["devices"]
        # Card #1 Ch1 gets ONLY legacy Tac12; Card #2 Ch1 gets ONLY handle-pinned Card2 Feed; others empty
        self.assertEqual([p["name"] for p in devs[0]["active_processes"]], ["Tac12"])
        self.assertEqual(devs[1]["active_processes"], [])
        self.assertEqual([p["name"] for p in devs[2]["active_processes"]], ["Card2 Feed"])
        self.assertEqual(devs[3]["active_processes"], [])
        self.assertEqual(devs[4]["active_processes"], [])

    @patch.object(DecklinkManager, "get_active_helper_path", return_value="/fake/decklink-ctl")
    async def test_dual_duo2_configure_device_conflict_scoped_per_card(self, mock_path):
        self.mgr._cache_devices = self._sample_dual_duo2_devices()

        svc_card1 = MagicMock()
        svc_card1.id = 1
        svc_card1.name = "Tac12"
        svc_card1.alias = None
        svc_card1.status = "running"
        svc_card1.config = {"output_config": {"type": "decklink", "device": "DeckLink Duo (1)"}}

        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.all.return_value = [svc_card1]

        async def fake_ok_exec(*args, **kwargs):
            mock_p = AsyncMock()
            mock_p.communicate.return_value = (json.dumps({"success": True}).encode("utf-8"), b"")
            mock_p.returncode = 0
            return mock_p

        # Configuring Card #2 (1027980144) must NOT conflict with Tac12 running on Card #1
        with patch("asyncio.create_subprocess_exec", side_effect=fake_ok_exec):
            res_card2 = await self.mgr.configure_device("1027980144", {"profile": "2dhd"}, db=mock_db)
        self.assertTrue(res_card2["success"])

        # Configuring Card #1 (1768673904) profile MUST conflict with Tac12 on Card #1
        res_card1 = await self.mgr.configure_device("1768673904", {"profile": "1dfd"}, db=mock_db)
        self.assertFalse(res_card1["success"])
        self.assertTrue(res_card1.get("conflict"))
        self.assertIn("Tac12", res_card1["error"])

    @patch("subprocess.run")
    def test_get_firmware_status_desktopvideoupdatetool_out_of_date(self, mock_subproc):
        def fake_which(name):
            if name == "BlackmagicFirmwareUpdater":
                return "/usr/bin/BlackmagicFirmwareUpdater"
            if name == "DesktopVideoUpdateTool":
                return "/usr/bin/DesktopVideoUpdateTool"
            return None

        def fake_run(cmd, **kwargs):
            if "BlackmagicFirmwareUpdater" in cmd[0]:
                return MagicMock(
                    returncode=0,
                    stdout="0:\t/dev/blackmagic/dv0 [Intensity Pro]\t0x25\tOK\n",
                    stderr="",
                )
            return MagicMock(
                returncode=0,
                stdout="Available Devices:\n * DeckLink Mini Recorder (T1e0001)\n     Firmware is out of date\n",
                stderr="",
            )

        mock_subproc.side_effect = fake_run
        with patch("shutil.which", side_effect=fake_which), \
             patch("os.path.exists", return_value=True):
            status = self.mgr.get_firmware_status()

        self.assertTrue(status["available"])
        self.assertTrue(status["needs_update"])
        self.assertIn("Intensity Pro", status["raw_output"])
        self.assertIn("DeckLink Mini Recorder", status["raw_output"])
        self.assertIn("Firmware is out of date", status["devices"])

    @patch.object(DecklinkManager, "get_active_helper_path", return_value="/fake/decklink-ctl")
    async def test_get_system_status_detects_unenumerated_kernel_nodes(self, mock_path):
        intensity = [
            {
                "index": 0,
                "display_name": "Intensity Pro",
                "model_name": "Intensity Pro",
                "persistent_id": 0,
                "topological_id": 1971968,
                "sub_device_index": 0,
                "num_sub_devices": 1,
                "duplex_mode": "half",
                "supports_full_duplex": False,
                "video_input_connections": 58,
                "video_output_connections": 58,
            }
        ]
        with patch.object(self.mgr, "get_devices", AsyncMock(return_value=intensity)), \
             patch.object(self.mgr, "get_desktopvideo_version", return_value="16.0a14"), \
             patch.object(self.mgr, "get_helper_version", return_value="v1.1.1"), \
             patch.object(self.mgr, "get_firmware_status", return_value={"available": True, "needs_update": False}), \
             patch.object(self.mgr, "list_kernel_device_nodes", return_value=["/dev/blackmagic/dv0", "/dev/blackmagic/io0"]):
            status = await self.mgr.get_system_status()

        self.assertEqual(status["kernel_device_nodes"], ["/dev/blackmagic/dv0", "/dev/blackmagic/io0"])
        self.assertEqual(status["unenumerated_kernel_nodes_count"], 1)
        self.assertEqual(status["system_status"], "WARNING")

    @patch.object(DecklinkManager, "get_active_helper_path", return_value="/fake/decklink-ctl")
    async def test_get_system_status_duo2_four_kernel_nodes_no_false_positive(self, mock_path):
        duo2_four = [
            {
                "index": i,
                "display_name": f"DeckLink Duo ({i + 1})",
                "model_name": "DeckLink Duo 2",
                "persistent_id": 1768673904 + i,
                "topological_id": 0x516500 + i,
                "device_group_id": 1768673904,
                "sub_device_index": i,
                "num_sub_devices": 4,
                "duplex_mode": "half",
                "video_input_connections": 1,
                "video_output_connections": 1,
            }
            for i in range(4)
        ]
        nodes = [f"/dev/blackmagic/io{i}" for i in range(4)]
        with patch.object(self.mgr, "get_devices", AsyncMock(return_value=duo2_four)), \
             patch.object(self.mgr, "get_desktopvideo_version", return_value="16.0a14"), \
             patch.object(self.mgr, "get_helper_version", return_value="v1.1.1"), \
             patch.object(self.mgr, "get_firmware_status", return_value={"available": True, "needs_update": False}), \
             patch.object(self.mgr, "list_kernel_device_nodes", return_value=nodes):
            status = await self.mgr.get_system_status()

        self.assertEqual(status["unenumerated_kernel_nodes_count"], 0)
        self.assertEqual(status["system_status"], "READY")

    @patch.object(DecklinkManager, "get_active_helper_path", return_value=None)
    async def test_get_system_status_no_helper_skips_unenumerated_warning(self, mock_path):
        intensity = [
            {
                "index": 0,
                "display_name": "Intensity Pro",
                "model_name": "Intensity Pro",
            }
        ]
        with patch.object(self.mgr, "get_devices", AsyncMock(return_value=intensity)), \
             patch.object(self.mgr, "get_desktopvideo_version", return_value="16.0a14"), \
             patch.object(self.mgr, "get_firmware_status", return_value={"available": True, "needs_update": False}), \
             patch.object(self.mgr, "list_kernel_device_nodes", return_value=["/dev/blackmagic/dv0", "/dev/blackmagic/io0"]):
            status = await self.mgr.get_system_status()

        self.assertEqual(status["unenumerated_kernel_nodes_count"], 0)
        self.assertEqual(status["system_status"], "SETUP_REQUIRED")


if __name__ == "__main__":
    unittest.main()
