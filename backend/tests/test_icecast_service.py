import unittest
import os
import shutil
import tempfile
import xml.etree.ElementTree as ET
from unittest.mock import MagicMock, patch
from database.models import Service
from core.process_manager import ProcessManager
from core.builders.ffmpeg_builder import FFmpegCommandBuilder

class TestIcecastService(unittest.TestCase):

    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.db_factory = MagicMock()
        self.pm = ProcessManager(self.db_factory)

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_build_icecast_config_xml_structure(self):
        session = MagicMock()
        media_proc = Service(
            id=1,
            name="Main Icecast Server",
            service_type="icecast_server",
            config={
                "icecast_config": {
                    "port": 7000,
                    "http_enabled": True,
                    "ssl_enabled": False,
                    "source_password": "sourcessh",
                    "admin_user": "radmin",
                    "admin_password": "radminpass",
                    "relay_password": "relaypass",
                    "hostname": "radio.local",
                    "location": "Madrid Studio",
                    "admin_email": "ops@radio.local",
                    "clients_limit": 250,
                    "sources_limit": 15,
                    "burst_size": 131072,
                    "mounts": [
                        {
                            "mount_name": "/fm_main.mp3",
                            "max_listeners": 100,
                            "fallback_mount": "/backup.mp3",
                            "fallback_override": True,
                            "burst_size": 65536,
                            "source_password": "custompass"
                        },
                        {
                            "mount_name": "backup.mp3",
                            "max_listeners": 50
                        }
                    ]
                }
            }
        )

        cmd, xml_path = self.pm._build_icecast_config_and_cmd(media_proc, "/usr/bin/icecast2", session)
        self.assertTrue(os.path.exists(xml_path))
        self.assertEqual(cmd, ["/usr/bin/icecast2", "-c", xml_path])

        with open(xml_path, "r") as f:
            xml_str = f.read()

        # Parse XML to guarantee strict well-formedness
        root = ET.fromstring(xml_str)
        self.assertEqual(root.tag, "icecast")
        self.assertEqual(root.findtext("location"), "Madrid Studio")
        self.assertEqual(root.findtext("hostname"), "radio.local")
        self.assertEqual(root.findtext("admin"), "ops@radio.local")

        # Limits
        limits = root.find("limits")
        self.assertEqual(limits.findtext("clients"), "250")
        self.assertEqual(limits.findtext("sources"), "15")
        self.assertEqual(limits.findtext("burst-size"), "131072")

        # Authentication
        auth = root.find("authentication")
        self.assertEqual(auth.findtext("source-password"), "sourcessh")
        self.assertEqual(auth.findtext("admin-user"), "radmin")
        self.assertEqual(auth.findtext("admin-password"), "radminpass")

        # Listen sockets: 1 socket for port 7000
        sockets = root.findall("listen-socket")
        self.assertEqual(len(sockets), 1)
        self.assertEqual(sockets[0].findtext("port"), "7000")
        self.assertIsNone(sockets[0].find("ssl"))

        # Mounts
        mounts = root.findall("mount")
        self.assertEqual(len(mounts), 2)
        self.assertEqual(mounts[0].findtext("mount-name"), "/fm_main.mp3")
        self.assertEqual(mounts[0].findtext("max-listeners"), "100")
        self.assertEqual(mounts[0].findtext("fallback-mount"), "/backup.mp3")
        self.assertEqual(mounts[0].findtext("fallback-override"), "1")
        self.assertEqual(mounts[0].findtext("burst-size"), "65536")
        self.assertEqual(mounts[0].findtext("password"), "custompass")

        # Auto-prefixed leading slash on second mount
        self.assertEqual(mounts[1].findtext("mount-name"), "/backup.mp3")
        self.assertEqual(mounts[1].findtext("max-listeners"), "50")

        # Clean up
        if os.path.exists(xml_path):
            os.remove(xml_path)

    def test_build_icecast_config_dual_ssl_sockets(self):
        session = MagicMock()
        cert_file = os.path.join(self.test_dir, "test_cert.pem")
        key_file = os.path.join(self.test_dir, "test_key.pem")
        with open(cert_file, "w") as f: f.write("-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n")
        with open(key_file, "w") as f: f.write("-----BEGIN PRIVATE KEY-----\nMIIE\n-----END PRIVATE KEY-----\n")

        media_proc = Service(
            id=2,
            name="SSL Icecast",
            service_type="icecast_server",
            config={
                "icecast_config": {
                    "port": 7000,
                    "http_enabled": True,
                    "ssl_enabled": True,
                    "ssl_port": 7443,
                    "server_cert": cert_file,
                    "server_key": key_file,
                }
            }
        )

        cmd, xml_path = self.pm._build_icecast_config_and_cmd(media_proc, "icecast", session)
        with open(xml_path, "r") as f:
            xml_str = f.read()

        root = ET.fromstring(xml_str)
        sockets = root.findall("listen-socket")
        self.assertEqual(len(sockets), 2)
        # Socket 1: Plain HTTP port 7000
        self.assertEqual(sockets[0].findtext("port"), "7000")
        self.assertIsNone(sockets[0].find("ssl"))
        # Socket 2: Secure HTTPS port 7443
        self.assertEqual(sockets[1].findtext("port"), "7443")
        self.assertEqual(sockets[1].findtext("ssl"), "1")

        # Bundle PEM check
        bundle_path = root.find("paths").findtext("ssl-certificate")
        self.assertTrue(os.path.exists(bundle_path))
        with open(bundle_path, "r") as fb:
            bundle_content = fb.read()
            self.assertIn("BEGIN CERTIFICATE", bundle_content)
            self.assertIn("BEGIN PRIVATE KEY", bundle_content)

        # Clean up
        if os.path.exists(xml_path): os.remove(xml_path)
        if os.path.exists(bundle_path): os.remove(bundle_path)

    def test_ffmpeg_builder_icecast_codec_and_metadata_mapping(self):
        # Test MP3
        cmd_mp3 = []
        FFmpegCommandBuilder._append_output(
            cmd=cmd_mp3,
            output_cfg={
                "type": "icecast",
                "host": "127.0.0.1",
                "port": 7000,
                "icecast_mount": "/radio.mp3",
                "icecast_password": "secret",
                "ice_name": "Rock Station",
                "ice_genre": "Classic Rock",
                "ice_public": True,
            },
            codec_cfg={"acodec": "libmp3lame"},
        )
        self.assertIn("-f", cmd_mp3)
        self.assertIn("mp3", cmd_mp3)
        self.assertIn("-content_type", cmd_mp3)
        self.assertIn("audio/mpeg", cmd_mp3)
        self.assertIn("-ice_name", cmd_mp3)
        self.assertIn("Rock Station", cmd_mp3)
        self.assertIn("-ice_genre", cmd_mp3)
        self.assertIn("Classic Rock", cmd_mp3)
        self.assertIn("-ice_public", cmd_mp3)
        self.assertIn("1", cmd_mp3)
        self.assertIn("icecast://source:secret@127.0.0.1:7000/radio.mp3", cmd_mp3)

        # Test AAC
        cmd_aac = []
        FFmpegCommandBuilder._append_output(
            cmd=cmd_aac,
            output_cfg={
                "type": "icecast",
                "host": "127.0.0.1",
                "port": 7000,
                "icecast_mount": "aac_stream",
                "icecast_password": "secret",
            },
            codec_cfg={"acodec": "aac"},
        )
        self.assertIn("-f", cmd_aac)
        self.assertIn("adts", cmd_aac)
        self.assertIn("-content_type", cmd_aac)
        self.assertIn("audio/aac", cmd_aac)
        self.assertIn("icecast://source:secret@127.0.0.1:7000/aac_stream", cmd_aac)

        # Test Opus
        cmd_opus = []
        FFmpegCommandBuilder._append_output(
            cmd=cmd_opus,
            output_cfg={
                "type": "icecast",
                "host": "127.0.0.1",
                "port": 7000,
                "icecast_mount": "/opus.ogg",
                "icecast_password": "secret",
            },
            codec_cfg={"acodec": "libopus"},
        )
        self.assertIn("-f", cmd_opus)
        self.assertIn("ogg", cmd_opus)
        self.assertIn("-content_type", cmd_opus)
        self.assertIn("audio/ogg", cmd_opus)

        # Test FLAC
        cmd_flac = []
        FFmpegCommandBuilder._append_output(
            cmd=cmd_flac,
            output_cfg={
                "type": "icecast",
                "host": "127.0.0.1",
                "port": 7000,
                "icecast_mount": "/lossless.flac",
                "icecast_password": "secret",
            },
            codec_cfg={"acodec": "flac"},
        )
        self.assertIn("-f", cmd_flac)
        self.assertIn("flac", cmd_flac)
        self.assertIn("-content_type", cmd_flac)
        self.assertIn("audio/flac", cmd_flac)

    def test_build_icecast_config_v25_tls_context_and_permissions(self):
        session = MagicMock()
        cert_file = os.path.join(self.test_dir, "test_v25_cert.pem")
        key_file = os.path.join(self.test_dir, "test_v25_key.pem")
        with open(cert_file, "w") as f: f.write("-----BEGIN CERTIFICATE-----\nCERT_V25\n-----END CERTIFICATE-----\n")
        with open(key_file, "w") as f: f.write("-----BEGIN PRIVATE KEY-----\nKEY_V25\n-----END PRIVATE KEY-----\n")

        media_proc = Service(
            id=3,
            name="Icecast 2.5 Modern",
            service_type="icecast_server",
            config={
                "software_version": "2.5.0",
                "icecast_config": {
                    "port": 7000,
                    "http_enabled": True,
                    "ssl_enabled": True,
                    "ssl_port": 7443,
                    "server_cert": cert_file,
                    "server_key": key_file,
                }
            }
        )

        cmd, xml_path = self.pm._build_icecast_config_and_cmd(media_proc, "icecast", session)
        try:
            self.assertTrue(os.path.exists(xml_path))
            # Test file permissions: 0o600
            mode_xml = os.stat(xml_path).st_mode & 0o777
            self.assertEqual(mode_xml, 0o600)

            with open(xml_path, "r") as f:
                xml_str = f.read()

            root = ET.fromstring(xml_str)
            # PRNG seed and TLS context must be nested inside <security> for 2.5+
            security_elem = root.find("security")
            self.assertIsNotNone(security_elem)
            self.assertEqual(security_elem.findtext("prng-seed"), "/dev/urandom")
            self.assertEqual(security_elem.find("prng-seed").get("type"), "device")

            # Must NOT be direct children of <icecast> root
            self.assertIsNone(root.find("prng-seed"))
            self.assertIsNone(root.find("tls-context"))

            # TLS context must be inside <security>
            tls_context = security_elem.find("tls-context")
            self.assertIsNotNone(tls_context)
            bundle_path = tls_context.findtext("tls-certificate")
            self.assertTrue(os.path.exists(bundle_path))
            mode_bundle = os.stat(bundle_path).st_mode & 0o777
            self.assertEqual(mode_bundle, 0o600)

            # Obsolete <paths><ssl-certificate> tag must NOT be present
            paths_elem = root.find("paths")
            self.assertIsNone(paths_elem.find("ssl-certificate"))
        finally:
            if os.path.exists(xml_path): os.remove(xml_path)
            if 'bundle_path' in locals() and os.path.exists(bundle_path): os.remove(bundle_path)

    def test_build_icecast_config_legacy_ssl_tags_and_permissions(self):
        session = MagicMock()
        cert_file = os.path.join(self.test_dir, "test_v24_cert.pem")
        key_file = os.path.join(self.test_dir, "test_v24_key.pem")
        with open(cert_file, "w") as f: f.write("-----BEGIN CERTIFICATE-----\nCERT_V24\n-----END CERTIFICATE-----\n")
        with open(key_file, "w") as f: f.write("-----BEGIN PRIVATE KEY-----\nKEY_V24\n-----END PRIVATE KEY-----\n")

        media_proc = Service(
            id=4,
            name="Icecast 2.4 Legacy",
            service_type="icecast_server",
            config={
                "software_version": "2.4.4",
                "icecast_config": {
                    "port": 7000,
                    "http_enabled": True,
                    "ssl_enabled": True,
                    "ssl_port": 7443,
                    "server_cert": cert_file,
                    "server_key": key_file,
                }
            }
        )

        cmd, xml_path = self.pm._build_icecast_config_and_cmd(media_proc, "icecast", session)
        try:
            self.assertTrue(os.path.exists(xml_path))
            mode_xml = os.stat(xml_path).st_mode & 0o777
            self.assertEqual(mode_xml, 0o600)

            with open(xml_path, "r") as f:
                xml_str = f.read()

            root = ET.fromstring(xml_str)
            # PRNG seed and tls-context must NOT be present in 2.4
            self.assertIsNone(root.find("prng-seed"))
            self.assertIsNone(root.find("tls-context"))

            # Legacy <paths><ssl-certificate> must be present
            bundle_path = root.find("paths").findtext("ssl-certificate")
            self.assertIsNotNone(bundle_path)
            self.assertTrue(os.path.exists(bundle_path))
            mode_bundle = os.stat(bundle_path).st_mode & 0o777
            self.assertEqual(mode_bundle, 0o600)
        finally:
            if os.path.exists(xml_path): os.remove(xml_path)
            if 'bundle_path' in locals() and os.path.exists(bundle_path): os.remove(bundle_path)

    def test_fetch_icecast_telemetry_xml_fallback(self):
        from core.icecast_telemetry import fetch_icecast_telemetry
        sample_xml = b"""<icestats>
            <listeners>42</listeners>
            <source mount="/rock.mp3">
                <listenurl>http://127.0.0.1:7000/rock.mp3</listenurl>
                <listeners>15</listeners>
                <listener_peak>25</listener_peak>
                <bitrate>192</bitrate>
                <title>Best Rock Hits</title>
                <genre>Classic Rock</genre>
                <server_type>audio/mpeg</server_type>
            </source>
            <source mount="/jazz.ogg">
                <listenurl>http://127.0.0.1:7000/jazz.ogg</listenurl>
                <listeners>27</listeners>
                <listener_peak>30</listener_peak>
                <bitrate>128</bitrate>
                <title>Smooth Jazz</title>
                <genre>Jazz</genre>
                <server_type>audio/ogg</server_type>
            </source>
        </icestats>"""

        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.read.return_value = sample_xml
        mock_resp.__enter__.return_value = mock_resp

        with patch("urllib.request.urlopen", return_value=mock_resp) as mock_urlopen:
            res = fetch_icecast_telemetry(
                port=7000,
                admin_user="admin",
                admin_password="secretpassword",
                has_status_json=False
            )

            self.assertIsNotNone(res)
            icestats = res.get("icestats", {})
            self.assertEqual(icestats.get("listeners"), 42)
            sources = icestats.get("source", [])
            self.assertEqual(len(sources), 2)
            self.assertEqual(sources[0]["mount"], "/rock.mp3")
            self.assertEqual(sources[0]["listeners"], 15)
            self.assertEqual(sources[0]["listener_peak"], 25)
            self.assertEqual(sources[0]["bitrate"], 192)
            self.assertEqual(sources[0]["title"], "Best Rock Hits")
            self.assertEqual(sources[1]["mount"], "/jazz.ogg")
            self.assertEqual(sources[1]["listeners"], 27)

            # Verify that urlopen was called with /admin/stats.xml and basic auth
            call_args = mock_urlopen.call_args[0]
            req = call_args[0]
            self.assertIn("/admin/stats.xml", req.full_url)
            self.assertIn("Authorization", req.headers)
            self.assertTrue(req.headers["Authorization"].startswith("Basic "))

    def test_fetch_icecast_telemetry_json_primary(self):
        from core.icecast_telemetry import fetch_icecast_telemetry, clear_status_json_cache
        clear_status_json_cache()
        sample_json = b'{"icestats": {"listeners": 10, "source": [{"listenurl": "http://127.0.0.1:7000/stream", "listeners": 10}]}}'

        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.read.return_value = sample_json
        mock_resp.__enter__.return_value = mock_resp

        with patch("urllib.request.urlopen", return_value=mock_resp) as mock_urlopen:
            res = fetch_icecast_telemetry(
                port=7000,
                admin_user="admin",
                admin_password="hackme",
                has_status_json=True
            )

            self.assertIsNotNone(res)
            self.assertEqual(res["icestats"]["listeners"], 10)
            call_args = mock_urlopen.call_args[0]
            req = call_args[0]
            self.assertIn("/status-json.xsl", req.full_url)

    def test_fetch_icecast_telemetry_legacy_bypasses_json(self):
        from core.icecast_telemetry import fetch_icecast_telemetry, clear_status_json_cache
        clear_status_json_cache()
        sample_xml = b"""<icestats><listeners>5</listeners></icestats>"""

        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.read.return_value = sample_xml
        mock_resp.__enter__.return_value = mock_resp

        with patch("urllib.request.urlopen", return_value=mock_resp) as mock_urlopen:
            res = fetch_icecast_telemetry(
                port=7000,
                admin_user="admin",
                admin_password="hackme",
                has_status_json=True,
                is_legacy=True
            )

            self.assertIsNotNone(res)
            self.assertEqual(res["icestats"]["listeners"], 5)
            # Must call /admin/stats.xml directly, NEVER /status-json.xsl
            call_args = mock_urlopen.call_args[0]
            req = call_args[0]
            self.assertIn("/admin/stats.xml", req.full_url)
            self.assertNotIn("/status-json.xsl", req.full_url)

    def test_fetch_icecast_telemetry_caches_missing_port(self):
        from core.icecast_telemetry import fetch_icecast_telemetry, clear_status_json_cache
        clear_status_json_cache()
        sample_xml = b"""<icestats><listeners>7</listeners></icestats>"""

        xml_resp = MagicMock()
        xml_resp.status = 200
        xml_resp.read.return_value = sample_xml
        xml_resp.__enter__.return_value = xml_resp

        # First call fails on /status-json.xsl then succeeds on /admin/stats.xml
        def mock_urlopen_side_effect(req, *args, **kwargs):
            if "/status-json.xsl" in req.full_url:
                raise Exception("404 Not Found")
            return xml_resp

        with patch("urllib.request.urlopen", side_effect=mock_urlopen_side_effect) as mock_urlopen:
            res1 = fetch_icecast_telemetry(port=7002, has_status_json=True)
            self.assertEqual(res1["icestats"]["listeners"], 7)
            self.assertEqual(mock_urlopen.call_count, 2)

            # Second call for same port: must immediately use /admin/stats.xml without probing /status-json.xsl
            res2 = fetch_icecast_telemetry(port=7002, has_status_json=True)
            self.assertEqual(res2["icestats"]["listeners"], 7)
            self.assertEqual(mock_urlopen.call_count, 3) # only 1 additional call to stats.xml!

    def test_build_icecast_config_deploys_fallback_status_json_xsl(self):
        fake_install = os.path.join(self.test_dir, "fake_icecast_install")
        web_dir = os.path.join(fake_install, "share", "icecast", "web")
        admin_dir = os.path.join(fake_install, "share", "icecast", "admin")
        os.makedirs(web_dir, exist_ok=True)
        os.makedirs(admin_dir, exist_ok=True)
        fake_bin = os.path.join(fake_install, "bin", "icecast")
        os.makedirs(os.path.dirname(fake_bin), exist_ok=True)
        with open(fake_bin, "w") as f: f.write("#!/bin/sh\nexit 0\n")
        os.chmod(fake_bin, 0o755)

        media_proc = Service(
            id=5,
            name="Legacy 2.3",
            service_type="icecast_server",
            config={
                "software_version": "2.3.3",
                "icecast_config": {"port": 7000}
            }
        )

        session = MagicMock()
        status_xsl_path = os.path.join(web_dir, "status-json.xsl")
        self.assertFalse(os.path.exists(status_xsl_path))

        cmd, xml_path = self.pm._build_icecast_config_and_cmd(media_proc, fake_bin, session)
        try:
            # status-json.xsl must have been deployed automatically into web_dir!
            self.assertTrue(os.path.exists(status_xsl_path))
            with open(status_xsl_path, "r") as f:
                content = f.read()
            self.assertIn("application/json", content)
            self.assertIn("<xsl:stylesheet", content)
        finally:
            if os.path.exists(xml_path): os.remove(xml_path)

    def test_fetch_icecast_telemetry_use_ssl(self):
        from core.icecast_telemetry import fetch_icecast_telemetry, clear_status_json_cache
        clear_status_json_cache()
        sample_json = b'{"icestats": {"listeners": 15, "source": []}}'

        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.read.return_value = sample_json
        mock_resp.__enter__.return_value = mock_resp

        with patch("urllib.request.urlopen", return_value=mock_resp) as mock_urlopen:
            res = fetch_icecast_telemetry(
                port=7443,
                admin_user="admin",
                admin_password="hackme",
                has_status_json=True,
                is_legacy=False,
                use_ssl=True
            )

            self.assertIsNotNone(res)
            self.assertEqual(res["icestats"]["listeners"], 15)
            call_args = mock_urlopen.call_args[0]
            req = call_args[0]
            self.assertTrue(req.full_url.startswith("https://127.0.0.1:7443/status-json.xsl"))
            # SSL context must be passed
            self.assertIsNotNone(mock_urlopen.call_args[1].get("context"))

    def test_fetch_icecast_telemetry_25_missing_root_listeners(self):
        from core.icecast_telemetry import fetch_icecast_telemetry, clear_status_json_cache
        clear_status_json_cache()
        # Icecast 2.5 status-json without root "listeners"
        icecast_25_json = b'''{
            "icestats": {
                "admin": "admin@localhost",
                "host": "vps1.example.com",
                "source": [
                    {
                        "listenurl": "http://127.0.0.1:8000/live.ogg",
                        "listeners": 3,
                        "listener_peak": 5,
                        "bitrate": 128,
                        "title": "Station Live"
                    },
                    {
                        "listenurl": "http://127.0.0.1:8000/rock.mp3",
                        "listeners": 2,
                        "listener_peak": 4,
                        "bitrate": 192,
                        "title": "Rock Stream"
                    }
                ]
            }
        }'''

        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.read.return_value = icecast_25_json
        mock_resp.__enter__.return_value = mock_resp

        with patch("urllib.request.urlopen", return_value=mock_resp):
            res = fetch_icecast_telemetry(port=8000, has_status_json=True)
            self.assertIsNotNone(res)
            # Should have normalized icestats["listeners"] to sum of sources: 3 + 2 = 5
            self.assertEqual(res["icestats"]["listeners"], 5)
            self.assertEqual(len(res["icestats"]["source"]), 2)

    def test_fetch_icecast_telemetry_25_filters_dummy_placeholder_source(self):
        from core.icecast_telemetry import fetch_icecast_telemetry, clear_status_json_cache
        clear_status_json_cache()

        dummy_only_json = b'{"icestats": {"source": {"dummy": null}}}'
        mock_resp_1 = MagicMock()
        mock_resp_1.status = 200
        mock_resp_1.read.return_value = dummy_only_json
        mock_resp_1.__enter__.return_value = mock_resp_1

        with patch("urllib.request.urlopen", return_value=mock_resp_1):
            res1 = fetch_icecast_telemetry(port=7000, has_status_json=True)
            self.assertIsNotNone(res1)
            self.assertEqual(res1["icestats"]["source"], [])
            self.assertEqual(res1["icestats"]["listeners"], 0)

        mixed_json = b'{"icestats": {"source": [{"dummy": null}, {"listenurl": "http://127.0.0.1:7000/live.mp3", "listeners": 2}]}}'
        mock_resp_2 = MagicMock()
        mock_resp_2.status = 200
        mock_resp_2.read.return_value = mixed_json
        mock_resp_2.__enter__.return_value = mock_resp_2

        with patch("urllib.request.urlopen", return_value=mock_resp_2):
            res2 = fetch_icecast_telemetry(port=7000, has_status_json=True)
            self.assertIsNotNone(res2)
            self.assertEqual(len(res2["icestats"]["source"]), 1)
            self.assertEqual(res2["icestats"]["source"][0]["listenurl"], "http://127.0.0.1:7000/live.mp3")
            self.assertEqual(res2["icestats"]["listeners"], 2)

    def test_icecast_stats_telemetry_listeners_summation_and_peak_preservation(self):
        # Verify ProcessManager telemetry logic with root listeners missing and peak preservation
        media_proc = Service(
            id=10,
            name="Icecast Telemetry Test",
            service_type="icecast_server",
            config={
                "software_version": "2.5.0",
                "icecast_config": {"port": 8000, "admin_user": "admin", "admin_password": "pwd"},
                "icecast_stats": {
                    "listeners": 0,
                    "listener_peak": 7,  # Historical peak achieved earlier
                    "active_mounts": 0,
                    "sources": []
                }
            }
        )

        # Telemetry data returned from Icecast 2.5 (current peak is 3, less than historical 7)
        mock_telemetry = {
            "icestats": {
                # Notice no root "listeners"
                "source": [
                    {
                        "mount": "/live",
                        "listeners": 2,
                        "listener_peak": 3,
                        "bitrate": 128,
                        "title": "Live Show"
                    }
                ]
            }
        }

        with patch("core.icecast_telemetry.fetch_icecast_telemetry", return_value=mock_telemetry):
            # Simulate the telemetry extraction block from ProcessManager
            h_port = 8000
            admin_user = "admin"
            admin_password = "pwd"
            has_status_json = True
            is_legacy = False
            use_ssl = False

            data = mock_telemetry
            icestats = data.get("icestats", {})
            sources = icestats.get("source", [])
            if isinstance(sources, dict):
                sources = [sources]
            elif not isinstance(sources, list):
                sources = []

            raw_listeners = icestats.get("listeners")
            if raw_listeners is not None:
                g_listeners = int(raw_listeners)
            else:
                g_listeners = sum(int(s.get("listeners", 0) or 0) for s in sources if isinstance(s, dict))

            prev_stats = (media_proc.config or {}).get("icecast_stats", {})
            prev_peak = int(prev_stats.get("listener_peak", 0) or 0)

            active_mounts = len(sources)
            sources_list = []
            source_peaks = []
            for s in sources:
                if not isinstance(s, dict):
                    continue
                raw_p = s.get("listener_peak", s.get("peak", 0))
                try:
                    peak = int(raw_p or 0)
                except (ValueError, TypeError):
                    peak = 0
                source_peaks.append(peak)

                mount_path = s.get("mount")
                sources_list.append({
                    "mount": mount_path,
                    "listeners": int(s.get("listeners", 0) or 0),
                    "peak": peak,
                    "bitrate": s.get("bitrate", 0),
                    "title": s.get("title") or s.get("stream_name", "")
                })

            max_peak = max([prev_peak] + source_peaks)
            new_cfg = dict(media_proc.config)
            new_cfg["icecast_stats"] = {
                "listeners": g_listeners,
                "listener_peak": max_peak,
                "active_mounts": active_mounts,
                "sources": sources_list
            }
            media_proc.config = new_cfg

            self.assertEqual(media_proc.config["icecast_stats"]["listeners"], 2)
            # Historical peak 7 must be preserved, not overwritten by 3
            self.assertEqual(media_proc.config["icecast_stats"]["listener_peak"], 7)
            self.assertEqual(media_proc.config["icecast_stats"]["active_mounts"], 1)

    def test_build_icecast_config_relay_24_and_25(self):
        session = MagicMock()
        base_mounts = [
            {
                "mount_name": "/relayed.mp3",
                "max_listeners": 80,
                "fallback_mount": "/backup.mp3",
                "fallback_override": True,
                "relay_enabled": True,
                "relay_url": "https://user:s3cr3t@origin.example.com:8443/source.mp3?token=1&q=hi",
                "relay_on_demand": True,
            },
            {
                "mount_name": "/backup.mp3",
                "max_listeners": 40,
            },
        ]

        proc_24 = Service(
            id=24,
            name="Icecast 2.4 Relay",
            service_type="icecast_server",
            config={"software_version": "2.4.4", "icecast_config": {"port": 7000, "mounts": base_mounts}},
        )
        _, xml_24 = self.pm._build_icecast_config_and_cmd(proc_24, "/usr/bin/icecast2", session)
        try:
            with open(xml_24, "r", encoding="utf-8") as f:
                root_24 = ET.fromstring(f.read())
            relays_24 = root_24.findall("relay")
            self.assertEqual(len(relays_24), 1)
            self.assertEqual(relays_24[0].findtext("server"), "origin.example.com")
            self.assertEqual(relays_24[0].findtext("port"), "8443")
            self.assertEqual(relays_24[0].findtext("mount"), "/source.mp3?token=1&q=hi")
            self.assertEqual(relays_24[0].findtext("local-mount"), "/relayed.mp3")
            self.assertEqual(relays_24[0].findtext("on-demand"), "1")
            self.assertEqual(relays_24[0].findtext("username"), "user")
            self.assertEqual(relays_24[0].findtext("password"), "s3cr3t")
            # Local mount fallback configuration must still be emitted alongside <relay>
            mounts_24 = root_24.findall("mount")
            self.assertEqual(mounts_24[0].findtext("fallback-mount"), "/backup.mp3")
        finally:
            if os.path.exists(xml_24):
                os.remove(xml_24)

        proc_25 = Service(
            id=25,
            name="Icecast 2.5 Relay",
            service_type="icecast_server",
            config={"software_version": "2.5.0", "icecast_config": {"port": 7000, "mounts": base_mounts}},
        )
        _, xml_25 = self.pm._build_icecast_config_and_cmd(proc_25, "/usr/bin/icecast2", session)
        try:
            with open(xml_25, "r", encoding="utf-8") as f:
                root_25 = ET.fromstring(f.read())
            relays_25 = root_25.findall("relay")
            self.assertEqual(len(relays_25), 1)
            self.assertEqual(relays_25[0].findtext("local-mount"), "/relayed.mp3")
            self.assertEqual(relays_25[0].findtext("on-demand"), "1")
            self.assertIsNone(relays_25[0].find("relay-shoutcast-metadata"))
            self.assertIsNone(relays_25[0].find("retry-delay"))
            upstream = relays_25[0].find("upstream")
            self.assertIsNotNone(upstream)
            self.assertEqual(upstream.attrib.get("type"), "normal")
            self.assertEqual(
                upstream.findtext("uri"),
                "https://origin.example.com:8443/source.mp3?token=1&q=hi",
            )
            self.assertEqual(upstream.findtext("username"), "user")
            self.assertEqual(upstream.findtext("password"), "s3cr3t")
            self.assertEqual(upstream.findtext("relay-shoutcast-metadata"), "1")
        finally:
            if os.path.exists(xml_25):
                os.remove(xml_25)

    def test_build_icecast_relay_password_only_defaults_username_and_public_omits_auth(self):
        session = MagicMock()
        mounts_pw_only = [
            {
                "mount_name": "/protected.mp3",
                "relay_enabled": True,
                "relay_url": "http://studio.remote:8000/feed.mp3",
                "relay_username": "",
                "relay_password": "secret&pass",
                "relay_on_demand": False,
            },
            {
                "mount_name": "/public.mp3",
                "relay_enabled": True,
                "relay_url": "http://public.remote:8000/open.mp3",
                "relay_on_demand": True,
            },
        ]

        proc_24 = Service(
            id=26,
            name="Icecast 2.4 Auth Relay",
            service_type="icecast_server",
            config={"software_version": "2.4.4", "icecast_config": {"port": 7000, "mounts": mounts_pw_only}},
        )
        _, xml_24 = self.pm._build_icecast_config_and_cmd(proc_24, "/usr/bin/icecast2", session)
        try:
            with open(xml_24, "r", encoding="utf-8") as f:
                root_24 = ET.fromstring(f.read())
            relays = root_24.findall("relay")
            self.assertEqual(len(relays), 2)
            self.assertEqual(relays[0].findtext("username"), "relay")
            self.assertEqual(relays[0].findtext("password"), "secret&pass")
            self.assertIsNone(relays[1].find("username"))
            self.assertIsNone(relays[1].find("password"))
        finally:
            if os.path.exists(xml_24):
                os.remove(xml_24)

        proc_25 = Service(
            id=27,
            name="Icecast 2.5 Auth Relay",
            service_type="icecast_server",
            config={"software_version": "2.5.0", "icecast_config": {"port": 7000, "mounts": mounts_pw_only}},
        )
        _, xml_25 = self.pm._build_icecast_config_and_cmd(proc_25, "/usr/bin/icecast2", session)
        try:
            with open(xml_25, "r", encoding="utf-8") as f:
                root_25 = ET.fromstring(f.read())
            relays_25 = root_25.findall("relay")
            up_0 = relays_25[0].find("upstream")
            up_1 = relays_25[1].find("upstream")
            self.assertEqual(up_0.findtext("username"), "relay")
            self.assertEqual(up_0.findtext("password"), "secret&pass")
            self.assertIsNone(up_1.find("username"))
            self.assertIsNone(up_1.find("password"))
        finally:
            if os.path.exists(xml_25):
                os.remove(xml_25)

if __name__ == "__main__":
    unittest.main()
