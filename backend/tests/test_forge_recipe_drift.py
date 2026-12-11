import os
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from core.build_manager import BuildManager
from core.forge_executor import (
    build_needs_recompile,
    invalidate_host_deps_cache,
)
from core.forge_revisions import (
    build_recipe_snapshot,
    compute_ffmpeg_flag_drift,
    compute_recipe_revision_drift,
    parse_ffmpeg_configure_flags,
)
from core.task_manager import TaskManager
from database.models import Base, ScheduledTask, SoftwareBuild, TaskExecution
from forge.recipes.ffmpeg import FfmpegRecipe


SAMPLE_VERSION_OUTPUT_NO_ZMQ = """ffmpeg version n7.1.5 Copyright (c) 2000-2025 the FFmpeg developers
built with gcc 14 (Debian 14.2.0-19)
configuration: --prefix=/opt/ff --enable-gpl --enable-nonfree --enable-libx264 --enable-libx265 --enable-openssl --enable-libmp3lame --enable-libpulse --extra-cflags='-I/tmp/decklink/include'
libavutil      59. 39.100 / 59. 39.100
"""

SAMPLE_VERSION_OUTPUT_WITH_ZMQ = (
    SAMPLE_VERSION_OUTPUT_NO_ZMQ.replace(
        "--enable-libpulse",
        "--enable-libpulse --enable-libzmq",
    )
)


class TestForgeRecipeDrift(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        invalidate_host_deps_cache()
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.db_engine)
        self.Session = sessionmaker(bind=self.db_engine)
        self.bm = BuildManager(self.tmp_dir.name)

    def tearDown(self):
        invalidate_host_deps_cache()
        self.tmp_dir.cleanup()

    def test_parse_ffmpeg_configure_flags(self):
        flags = parse_ffmpeg_configure_flags(SAMPLE_VERSION_OUTPUT_NO_ZMQ)
        self.assertIsNotNone(flags)
        self.assertIn("--enable-libx264", flags)
        self.assertIn("--enable-libpulse", flags)
        self.assertNotIn("--enable-libzmq", flags)

        self.assertIsNone(parse_ffmpeg_configure_flags(None))
        self.assertIsNone(parse_ffmpeg_configure_flags("ffmpeg n7.1.5 (no configuration line)"))

    def test_compute_ffmpeg_flag_drift_respects_installed_host_deps(self):
        installed_with_zmq = {"libmp3lame", "libpulse", "libzmq"}
        drift = compute_ffmpeg_flag_drift(
            SAMPLE_VERSION_OUTPUT_NO_ZMQ,
            installed_with_zmq,
            FfmpegRecipe.CORE_CONFIGURE_FLAGS,
            FfmpegRecipe.AUTO_CONFIGURE_FLAGS,
        )
        self.assertEqual(drift, [{"field": "configure_flags", "from": None, "to": "libzmq"}])

        # Uninstalled optional libraries (e.g. libvorbis, libopus) must NEVER trigger false-positive drift
        synced = compute_ffmpeg_flag_drift(
            SAMPLE_VERSION_OUTPUT_WITH_ZMQ,
            installed_with_zmq,
            FfmpegRecipe.CORE_CONFIGURE_FLAGS,
            FfmpegRecipe.AUTO_CONFIGURE_FLAGS,
        )
        self.assertEqual(synced, [])

    def test_build_needs_recompile_detects_flag_and_revision_drift(self):
        snap = build_recipe_snapshot("n7.1.5", {"libsrt": False}, None, "ffmpeg")
        b_old = SoftwareBuild(
            name="Old FFmpeg No ZMQ",
            software_type="ffmpeg",
            source_type="compiled",
            version_tag="n7.1.5",
            ffmpeg_version="n7.1.5",
            build_options={"libsrt": False},
            compiled_snapshot=snap,
            version_output=SAMPLE_VERSION_OUTPUT_NO_ZMQ,
            status="ready",
        )
        needs, changes, _ = build_needs_recompile(b_old, installed_deps={"libmp3lame", "libpulse", "libzmq"})
        self.assertTrue(needs)
        self.assertEqual(changes, [{"field": "configure_flags", "from": None, "to": "libzmq"}])

        # Once recompiled with libzmq, drift disappears
        b_new = SoftwareBuild(
            name="Synced FFmpeg ZMQ",
            software_type="ffmpeg",
            source_type="compiled",
            version_tag="n7.1.5",
            ffmpeg_version="n7.1.5",
            build_options={"libsrt": False},
            compiled_snapshot=build_recipe_snapshot("n7.1.5", {"libsrt": False}, None, "ffmpeg", recipe_revision=1),
            version_output=SAMPLE_VERSION_OUTPUT_WITH_ZMQ,
            status="ready",
        )
        needs_new, changes_new, _ = build_needs_recompile(b_new, installed_deps={"libmp3lame", "libpulse", "libzmq"})
        self.assertFalse(needs_new)
        self.assertEqual(changes_new, [])

        # Non-FFmpeg legacy snapshot (no recipe_revision field) stays synced at r1 and detects r1 -> r2
        ice_snap = build_recipe_snapshot("v2.5.0", {}, None, "icecast2")
        self.assertEqual(compute_recipe_revision_drift(ice_snap, 1), [])
        self.assertEqual(
            compute_recipe_revision_drift(ice_snap, 2),
            [{"field": "recipe_revision", "from": "r1", "to": "r2"}],
        )

    async def test_ffmpeg_recipe_compile_uses_ssot_auto_flags(self):
        runner = MagicMock()
        runner.workspace_root = self.tmp_dir.name
        runner.FFMPEG_GIT_URL = "https://example.invalid/ffmpeg.git"
        runner.get_src_path.return_value = os.path.join(self.tmp_dir.name, "src")
        runner.get_max_jobs.return_value = 2
        runner.check_dependencies.return_value = {
            "dependencies": {
                "libmp3lame": {"installed": True},
                "libzmq": {"installed": True},
                "libpulse": {"installed": False},
            }
        }
        seen_cmds = []

        async def _fake_run(cmd, log_cb, cwd=None, env=None):
            seen_cmds.append(list(cmd))

        runner._run_logged_cmd = AsyncMock(side_effect=_fake_run)
        runner._get_command_output = AsyncMock(return_value="ffmpeg version n7.1.5\nconfiguration: --enable-libzmq\n")
        install_path = os.path.join(self.tmp_dir.name, "install")
        recipe = FfmpegRecipe(self.tmp_dir.name, runner=runner)
        opts = {}
        logs = []

        async def _log(m):
            logs.append(m)

        with patch.object(recipe, "validate", AsyncMock(return_value={"valid": True, "output": "ok", "hw_checks": []})):
            await recipe.compile(1, "n7.1.5", opts, None, install_path, _log)

        configure_cmds = [c for c in seen_cmds if c and "./configure" in c[0]]
        self.assertEqual(len(configure_cmds), 1)
        self.assertIn("--enable-libzmq", configure_cmds[0])
        self.assertIn("--enable-libmp3lame", configure_cmds[0])
        self.assertNotIn("--enable-libpulse", configure_cmds[0])
        self.assertTrue(opts.get("libzmq"))

    async def test_nightly_forge_task_picks_up_drift_build_in_all_pending_and_selected_modes(self):
        with self.Session() as db:
            b_drift = SoftwareBuild(
                name="Legacy Missing ZMQ",
                software_type="ffmpeg",
                source_type="compiled",
                version_tag="n7.1.5",
                ffmpeg_version="n7.1.5",
                build_options={},
                compiled_snapshot=build_recipe_snapshot("n7.1.5", {}, None, "ffmpeg", recipe_revision=1),
                version_output=SAMPLE_VERSION_OUTPUT_NO_ZMQ,
                status="ready",
            )
            b_synced = SoftwareBuild(
                name="UpToDate With ZMQ",
                software_type="ffmpeg",
                source_type="compiled",
                version_tag="n7.1.5",
                ffmpeg_version="n7.1.5",
                build_options={},
                compiled_snapshot=build_recipe_snapshot("n7.1.5", {}, None, "ffmpeg", recipe_revision=1),
                version_output=SAMPLE_VERSION_OUTPUT_WITH_ZMQ,
                status="ready",
            )
            db.add_all([b_drift, b_synced])
            db.commit()
            db.refresh(b_drift)
            db.refresh(b_synced)

            task = ScheduledTask(
                name="Nightly Build",
                command="system://forge_build",
                input_config={"type": "forge_build", "target_mode": "all_pending"},
                output_config={},
                codec_config={},
                schedule_type="recurring",
                schedule_cron="0 3 * * *",
            )
            db.add(task)
            db.commit()
            db.refresh(task)
            ex = TaskExecution(task_id=task.id, status="running")
            db.add(ex)
            db.commit()
            db.refresh(ex)

            drift_id = b_drift.id
            synced_id = b_synced.id
            exec_id = ex.id

        tm = TaskManager(db_session_factory=self.Session, build_manager=self.bm)
        compiled_ids = []

        async def _fake_pipeline(bid, db_factory, bm, **kwargs):
            compiled_ids.append(bid)
            return {"success": True, "build_id": bid, "build_name": f"#{bid}", "error": None, "hw_checks": []}

        logs = []
        with patch("core.forge_executor.get_cached_installed_ffmpeg_deps", return_value={"libmp3lame", "libpulse", "libzmq"}), \
             patch("core.forge_executor.execute_forge_build_pipeline", side_effect=_fake_pipeline):
            ok_all = await tm._execute_forge_build(
                exec_id,
                {"target_mode": "all_pending", "max_jobs": 2},
                logs.append,
                logs.append,
                logs.append,
            )
        self.assertTrue(ok_all)
        self.assertEqual(compiled_ids, [drift_id])
        self.assertTrue(any("libzmq" in ln for ln in logs))

        compiled_ids.clear()
        with patch("core.forge_executor.get_cached_installed_ffmpeg_deps", return_value={"libmp3lame", "libpulse", "libzmq"}), \
             patch("core.forge_executor.execute_forge_build_pipeline", side_effect=_fake_pipeline):
            ok_sel = await tm._execute_forge_build(
                exec_id,
                {"target_mode": "selected", "build_ids": [synced_id, drift_id], "only_if_pending": True},
                logs.append,
                logs.append,
                logs.append,
            )
        self.assertTrue(ok_sel)
        self.assertEqual(compiled_ids, [drift_id])
