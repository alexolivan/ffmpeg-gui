import os
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from core.build_manager import BuildManager


class TestBuildManagerDependencies(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.mgr = BuildManager(self.tmp_dir.name)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_nvidia_only_host_reports_gpu_deps_and_host_flags(self):
        def fake_cdll(name):
            if name == "libcuda.so.1":
                return MagicMock()
            raise OSError("missing libnvidia-encode.so.1")

        def fake_which(name):
            return "/usr/bin/nvidia-smi" if name == "nvidia-smi" else None

        with patch("core.build_manager.shutil.which", side_effect=fake_which), \
             patch("core.build_manager.os.path.exists", return_value=False), \
             patch("core.hw_probe.detect_host_vaapi_render_node", return_value=None), \
             patch("ctypes.CDLL", side_effect=fake_cdll):
            res = self.mgr.check_dependencies("ffmpeg")

        deps = res["dependencies"]
        for key in ("libva", "libdrm", "vainfo", "libcuda1", "libnvidia-encode1", "nvidia-cuda-dev", "clang"):
            self.assertIn(key, deps)

        self.assertTrue(deps["libcuda1"]["installed"])
        self.assertFalse(deps["libnvidia-encode1"]["installed"])
        self.assertEqual(res["host_gpu"], {"nvidia": True, "vaapi": False})

    def test_vaapi_only_host_reports_host_flags(self):
        def fake_cdll(name):
            raise OSError(f"missing {name}")

        with patch("core.build_manager.shutil.which", return_value=None), \
             patch("core.build_manager.os.path.exists", return_value=False), \
             patch("core.hw_probe.detect_host_vaapi_render_node", return_value="/dev/dri/renderD128"), \
             patch("ctypes.CDLL", side_effect=fake_cdll):
            res = self.mgr.check_dependencies("ffmpeg")

        self.assertEqual(res["host_gpu"], {"nvidia": False, "vaapi": True})
        self.assertFalse(res["dependencies"]["libcuda1"]["installed"])
        self.assertFalse(res["dependencies"]["libnvidia-encode1"]["installed"])


if __name__ == "__main__":
    unittest.main()
