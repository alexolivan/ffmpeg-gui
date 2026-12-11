import unittest
from unittest.mock import patch, MagicMock
import sys
import os
import asyncio

# Add backend directory to path
sys.path.append(os.path.join(os.path.dirname(__file__), '..'))

from utils.process_utils import get_ffmpeg_version
from main import get_ndi_sources

class TestNDIScan(unittest.TestCase):
    @patch('subprocess.run')
    def test_ffmpeg_version_parsing(self, mock_run):
        # Test modern version
        mock_res = MagicMock()
        mock_res.stdout = "ffmpeg version 5.1-css Copyright (c) 2000-2022 the FFmpeg developers"
        mock_res.stderr = ""
        mock_run.return_value = mock_res
        
        version = get_ffmpeg_version("mock_ffmpeg")
        self.assertEqual(version, 5.1)

        # Test n-prefixed git tag version (e.g., n7.1, n9.0.2)
        mock_res.stdout = "ffmpeg version n7.1 Copyright (c) 2000-2024 the FFmpeg developers"
        version = get_ffmpeg_version("mock_ffmpeg")
        self.assertEqual(version, 7.1)

        mock_res.stdout = "ffmpeg version n9.0.2 Copyright (c) 2000-2026 the FFmpeg developers"
        version = get_ffmpeg_version("mock_ffmpeg")
        self.assertEqual(version, 9.0)

        # Test git trunk snapshot (e.g., N-118000)
        mock_res.stdout = "ffmpeg version N-118000-gabcdef Copyright (c) 2000-2026 the FFmpeg developers"
        version = get_ffmpeg_version("mock_ffmpeg")
        self.assertEqual(version, 7.0)

        # Test legacy version
        mock_res.stdout = "ffmpeg version 4.4 Copyright (c) 2000-2021 the FFmpeg developers"
        version = get_ffmpeg_version("mock_ffmpeg")
        self.assertEqual(version, 4.4)

        # Test error fallback (modern default 7.0)
        mock_run.side_effect = Exception("failed to run")
        version = get_ffmpeg_version("mock_ffmpeg")
        self.assertEqual(version, 7.0)

    @patch('asyncio.create_subprocess_exec')
    def test_ndi_sources_route(self, mock_exec):
        # Create a mock process
        mock_proc = MagicMock()
        
        # Define mock communicate coroutine returning both formats and duplicates
        async def mock_communicate():
            return b"", (
                b"[libndi_newtek @ 0x560] Found NDI source: 'DESKTOP-1234 (Stream 1)'\n"
                b"[libndi_newtek] Found NDI source: 'LAPTOP-ABCD (OBS)'\n"
                b"[libndi_newtek @ 0x5629402] \t'TEST1 (LA-XARXA-TX3)'\t'192.168.99.11:5961'\n"
                b"[libndi_newtek @ 0x5629402] \t'TEST1 (LA-XARXA-TX3)'\t'192.168.99.11:5961'\n"
            )
            
        mock_proc.communicate = mock_communicate
        
        # Mock create_subprocess_exec return value
        async def mock_create(*args, **kwargs):
            return mock_proc
            
        mock_exec.side_effect = mock_create
        
        # Run async function using asyncio
        res = asyncio.run(get_ndi_sources())
        
        self.assertEqual(res["sources"], ["DESKTOP-1234 (Stream 1)", "LAPTOP-ABCD (OBS)", "TEST1 (LA-XARXA-TX3)"])

    @patch('database.db.SessionLocal')
    @patch('asyncio.create_subprocess_exec')
    @patch('os.path.exists')
    def test_ndi_sources_route_with_build_id(self, mock_exists, mock_exec, mock_session_local):
        # Mock database session and query
        mock_db = MagicMock()
        mock_session_local.return_value = mock_db
        
        mock_build = MagicMock()
        mock_build.ffmpeg_binary = "/mock/build/bin/ffmpeg"
        
        # Configure query mock chain
        mock_query = mock_db.query.return_value
        mock_filter = mock_query.filter.return_value
        mock_filter.first.return_value = mock_build
        
        # Mock os.path.exists to return True for the binary
        mock_exists.return_value = True
        
        # Create a mock process
        mock_proc = MagicMock()
        async def mock_communicate():
            return b"", b"[libndi_newtek] Found NDI source: 'TEST-BUILD-ID (Stream)'"
        mock_proc.communicate = mock_communicate
        
        async def mock_create(*args, **kwargs):
            # Assert that the first argument is indeed our custom binary path
            self.assertEqual(args[0], "/mock/build/bin/ffmpeg")
            return mock_proc
            
        mock_exec.side_effect = mock_create
        
        # Run async function with build_id parameter
        res = asyncio.run(get_ndi_sources(build_id=42))
        
        self.assertEqual(res["sources"], ["TEST-BUILD-ID (Stream)"])
        mock_db.query.assert_called_once()
        mock_db.close.assert_called_once()

    @patch('main._find_ndi_capable_ffmpeg_build')
    @patch('main.get_effective_ffmpeg_path', return_value="/builds/1/bin/ffmpeg")
    @patch('asyncio.create_subprocess_exec')
    def test_ndi_sources_fallback_build_when_default_lacks_ndi(self, mock_exec, _mock_eff, mock_find_fb):
        calls = []

        async def mock_create(*args, **kwargs):
            calls.append(args)
            proc = MagicMock()
            if len(calls) == 1:
                async def comm1():
                    return b"", b"Unknown input format: 'libndi_newtek'\n"
                proc.communicate = comm1
                proc.returncode = 1
            else:
                async def comm2():
                    return b"", b"[libndi_newtek @ 0x55a] \t'TEST3 (NIMES Archery stream1)'\t'10.21.11.143:5961'\n"
                proc.communicate = comm2
                proc.returncode = 0
            return proc

        mock_exec.side_effect = mock_create
        mock_find_fb.return_value = (2, "Estable con soporte NDI.", "/builds/2/bin/ffmpeg")

        res = asyncio.run(get_ndi_sources())
        self.assertEqual(len(calls), 2)
        self.assertIn("-wait_sources", calls[0])
        self.assertEqual(calls[0][calls[0].index("-wait_sources") + 1], "3")
        self.assertEqual(calls[1][0], "/builds/2/bin/ffmpeg")
        self.assertEqual(res["sources"], ["TEST3 (NIMES Archery stream1)"])
        self.assertEqual(res["warning"], "fallback_ndi_build")
        self.assertEqual(res["fallback_build_id"], 2)
        self.assertEqual(res["fallback_build_name"], "Estable con soporte NDI.")

    @patch('main._find_ndi_capable_ffmpeg_build', return_value=None)
    @patch('main.get_effective_ffmpeg_path', return_value="/builds/1/bin/ffmpeg")
    @patch('asyncio.create_subprocess_exec')
    def test_ndi_sources_warns_when_no_ndi_build_installed(self, mock_exec, _mock_eff, _mock_find_fb):
        proc = MagicMock()
        async def comm():
            return b"", b"Requested input format 'libndi_newtek' is not a suitable input format\n"
        proc.communicate = comm
        proc.returncode = 1

        async def mock_create(*args, **kwargs):
            return proc
        mock_exec.side_effect = mock_create

        res = asyncio.run(get_ndi_sources())
        self.assertEqual(res["sources"], [])
        self.assertEqual(res["warning"], "no_ndi_build")


if __name__ == '__main__':
    unittest.main()
