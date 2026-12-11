import os
import shutil
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock

from core.build_manager import BuildManager
from forge.recipes import get_recipe
from forge.recipes.ffmpeg import FfmpegRecipe


class TestFfmpegForgeZmq(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.builds_root = os.path.join(self.test_dir, "builds")
        self.runner = MagicMock()
        self.runner.get_src_path = lambda bid: os.path.join(self.builds_root, str(bid), "src")
        self.runner.get_install_path = lambda bid: os.path.join(self.builds_root, str(bid), "install")
        self.runner._run_logged_cmd = AsyncMock(return_value=0)
        self.runner._get_command_output = AsyncMock(return_value="ffmpeg version 7.1.3\n")
        self.runner.FFMPEG_GIT_URL = "https://git.ffmpeg.org/ffmpeg.git"

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_ffmpeg_recipe_dependencies_include_libzmq(self):
        recipe = get_recipe("ffmpeg", self.builds_root, self.runner)
        self.assertIsInstance(recipe, FfmpegRecipe)
        deps = recipe.get_dependencies()
        self.assertIn("libzmq", deps)

    def test_build_manager_ffmpeg_deps_include_optional_libzmq(self):
        bm = BuildManager(self.builds_root)
        results = bm.check_dependencies(software_type="ffmpeg")
        deps = results["dependencies"]
        self.assertIn("libzmq", deps)
        self.assertEqual(deps["libzmq"]["type"], "optional")

    async def _run_compile(self, libzmq_installed: bool):
        self.runner.check_dependencies = MagicMock(return_value={
            "dependencies": {
                "libpulse": {"installed": True, "type": "required"},
                "libasound2": {"installed": True, "type": "required"},
                "libzmq": {"installed": libzmq_installed, "type": "optional"},
            }
        })
        recipe = FfmpegRecipe(self.builds_root, self.runner)
        log_mock = AsyncMock()
        install_path = os.path.join(self.builds_root, "1", "install")

        async def fake_run_logged_cmd(cmd, callback, cwd=None, env=None):
            if any("make" in str(arg) for arg in cmd) and "install" in cmd:
                bin_dir = os.path.join(install_path, "bin")
                os.makedirs(bin_dir, exist_ok=True)
                fake_bin = os.path.join(bin_dir, "ffmpeg")
                with open(fake_bin, "w") as f:
                    f.write("#!/bin/sh\necho ffmpeg 7.1.3\n")
                os.chmod(fake_bin, 0o755)
            return 0

        self.runner._run_logged_cmd.side_effect = fake_run_logged_cmd

        options = {}
        res = await recipe.compile(
            build_id=1,
            version_tag="n7.1.3",
            options=options,
            sdk_paths=None,
            install_path=install_path,
            log_callback=log_mock,
        )
        configure_calls = [
            c[0][0]
            for c in self.runner._run_logged_cmd.call_args_list
            if len(c[0]) > 0 and isinstance(c[0][0], list) and any("./configure" in str(arg) for arg in c[0][0])
        ]
        return res, options, configure_calls[0]

    async def test_ffmpeg_recipe_compile_enables_libzmq_when_present(self):
        res, options, configure_cmd = await self._run_compile(libzmq_installed=True)
        self.assertTrue(res["success"])
        self.assertTrue(options.get("libzmq"))
        self.assertIn("--enable-libzmq", configure_cmd)

    async def test_ffmpeg_recipe_compile_skips_libzmq_when_missing(self):
        res, options, configure_cmd = await self._run_compile(libzmq_installed=False)
        self.assertTrue(res["success"])
        self.assertNotIn("libzmq", options)
        self.assertNotIn("--enable-libzmq", configure_cmd)


if __name__ == "__main__":
    unittest.main()
