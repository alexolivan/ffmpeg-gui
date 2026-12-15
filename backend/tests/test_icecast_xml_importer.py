import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from core.icecast_helpers import get_icecast_telemetry_target
from core.icecast_xml_importer import parse_icecast_xml
from core.network_inspector import resolve_bind_address
from core.process_manager import ProcessManager
from database.models import Service
from main import app


SAMPLE_MULTISOCKET_XML = """<icecast>
    <location>ES</location>
    <admin>ops@example.com</admin>
    <limits>
        <clients>100</clients>
        <sources>35</sources>
        <queue-size>524288</queue-size>
        <client-timeout>30</client-timeout>
        <header-timeout>15</header-timeout>
        <source-timeout>10</source-timeout>
        <burst-size>65535</burst-size>
    </limits>
    <authentication>
        <source-password>SrcPass&amp;1</source-password>
        <relay-password>RelayPass1</relay-password>
        <admin-user>admin</admin-user>
        <admin-password>AdminPass1</admin-password>
    </authentication>
    <hostname>ingest.example.com</hostname>
    <listen-socket>
        <bind-address>127.0.0.1</bind-address>
        <port>6130</port>
    </listen-socket>
    <listen-socket>
        <bind-address>198.51.100.10</bind-address>
        <port>6130</port>
    </listen-socket>
    <listen-socket>
        <bind-address>203.0.113.10</bind-address>
        <ssl>1</ssl>
        <port>6130</port>
    </listen-socket>
    <http-headers>
        <header name="Access-Control-Allow-Origin" value="*" />
        <header name="X-Robots-Tag" value="index, noarchive" />
    </http-headers>
    <relay>
        <server>198.51.100.26</server>
        <port>7000</port>
        <username>relay</username>
        <password>secret1</password>
        <mount>/transport_256.mp3</mount>
        <local-mount>/station_a_transport.mp3</local-mount>
        <on-demand>0</on-demand>
        <retry-delay>30</retry-delay>
        <relay-shoutcast-metadata>0</relay-shoutcast-metadata>
    </relay>
    <mount>
        <mount-name>/station_a_transport.mp3</mount-name>
        <max-listeners>30</max-listeners>
        <fallback-override>1</fallback-override>
        <fallback-when-full>0</fallback-when-full>
        <public>0</public>
    </mount>
    <mount>
        <mount-name>/station_a.mp3</mount-name>
        <max-listeners>30</max-listeners>
        <fallback-override>1</fallback-override>
        <fallback-when-full>0</fallback-when-full>
        <fallback-mount>/station_a_transport.mp3</fallback-mount>
        <public>0</public>
    </mount>
    <fileserve>1</fileserve>
    <paths>
        <basedir>/usr/share/icecast2</basedir>
        <alias source="/" dest="/index.html"/>
        <ssl-certificate>/etc/icecast2/ssl/cert.pem</ssl-certificate>
    </paths>
    <logging>
        <accesslog>access6130.log</accesslog>
        <errorlog>error6130.log</errorlog>
    </logging>
    <security>
        <chroot>0</chroot>
    </security>
</icecast>"""

SAMPLE_MULTI_SSL_UTF8_AND_YP_XML = """<?xml version="1.0" encoding="utf-8"?>
<icecast>
    <location>ES</location>
    <admin>ops@example.com</admin>
    <authentication>
        <source-password>Src7000</source-password>
        <relay-password>gÑkR4ldfñ</relay-password>
        <admin-user>admin</admin-user>
        <admin-password>Adm7000</admin-password>
    </authentication>
    <hostname>ingest.example.com</hostname>
    <listen-socket>
        <bind-address>127.0.0.1</bind-address>
        <port>7000</port>
    </listen-socket>
    <listen-socket>
        <bind-address>203.0.113.10</bind-address>
        <ssl>1</ssl>
        <port>7000</port>
    </listen-socket>
    <listen-socket>
        <bind-address>203.0.113.10</bind-address>
        <ssl>1</ssl>
        <port>7001</port>
    </listen-socket>
    <directory>
        <yp-url-timeout>15</yp-url-timeout>
        <yp-url>http://dir.xiph.org/cgi-bin/yp-cgi</yp-url>
    </directory>
    <relay>
        <server>198.51.100.28</server>
        <port>8050</port>
        <mount>/</mount>
        <local-mount>/legacy_backup.aacp</local-mount>
        <on-demand>0</on-demand>
        <retry-delay>30</retry-delay>
        <relay-shoutcast-metadata>0</relay-shoutcast-metadata>
    </relay>
    <mount>
        <mount-name>/live.mp3</mount-name>
        <intro>/intro-live.mp3</intro>
        <public>0</public>
        <hidden>1</hidden>
    </mount>
</icecast>"""


class TestIcecastXmlImporterAndParity(unittest.TestCase):
    def test_parse_multisocket_xml_and_roundtrip_generation(self):
        parsed = parse_icecast_xml(SAMPLE_MULTISOCKET_XML)
        cfg = parsed["icecast_config"]

        self.assertEqual(parsed["summary"]["sockets"], 3)
        self.assertEqual(parsed["summary"]["mounts"], 2)
        self.assertEqual(parsed["summary"]["relays"], 1)
        self.assertEqual(parsed["summary"]["headers"], 2)
        self.assertTrue(parsed["summary"]["is_multisocket"])

        self.assertEqual(cfg["port"], 6130)
        self.assertEqual(cfg["ssl_port"], 6130)
        self.assertEqual(cfg["source_password"], "SrcPass&1")
        self.assertEqual(cfg["root_alias"], "/index.html")
        self.assertTrue(cfg["fileserve"])
        self.assertFalse(cfg["yp_directory_enabled"])
        self.assertEqual(len(cfg["listen_sockets"]), 3)
        self.assertEqual(cfg["mounts"][0]["public"], 0)
        self.assertFalse(cfg["mounts"][0]["fallback_when_full"])
        self.assertFalse(cfg["mounts"][0]["relay_shoutcast_metadata"])
        self.assertEqual(cfg["mounts"][0]["relay_retry_delay"], 30)

        # Round-trip through ProcessManager XML generator with ip_nonlocal_bind enabled
        with tempfile.TemporaryDirectory() as tmp:
            cert_path = os.path.join(tmp, "cert.pem")
            key_path = os.path.join(tmp, "key.pem")
            with open(cert_path, "w", encoding="utf-8") as f:
                f.write("-----BEGIN CERTIFICATE-----\nTEST\n-----END CERTIFICATE-----\n")
            with open(key_path, "w", encoding="utf-8") as f:
                f.write("-----BEGIN PRIVATE KEY-----\nTEST\n-----END PRIVATE KEY-----\n")

            cfg["server_cert"] = cert_path
            cfg["server_key"] = key_path

            svc = Service(
                id=42,
                name="Ingest 6130",
                service_type="icecast_server",
                config={"icecast_config": cfg},
            )
            pm = ProcessManager(MagicMock())

            with patch("core.network_inspector.is_ip_nonlocal_bind_enabled", return_value=True):
                _, xml_out = pm._build_icecast_config_and_cmd(svc, "/usr/bin/icecast2", MagicMock())

            try:
                with open(xml_out, "r", encoding="utf-8") as f:
                    gen_xml = f.read()
                root = ET.fromstring(gen_xml)

                socks = root.findall("listen-socket")
                self.assertEqual(len(socks), 3)
                self.assertEqual(socks[0].findtext("bind-address"), "127.0.0.1")
                self.assertEqual(socks[0].findtext("port"), "6130")
                self.assertIsNone(socks[0].find("ssl"))
                self.assertEqual(socks[1].findtext("bind-address"), "198.51.100.10")
                self.assertEqual(socks[1].findtext("port"), "6130")
                self.assertEqual(socks[2].findtext("bind-address"), "203.0.113.10")
                self.assertEqual(socks[2].findtext("port"), "6130")
                self.assertEqual(socks[2].findtext("ssl"), "1")

                headers = root.find("http-headers").findall("header")
                self.assertEqual(len(headers), 2)
                self.assertEqual(headers[0].get("name"), "Access-Control-Allow-Origin")
                self.assertEqual(headers[0].get("value"), "*")

                self.assertIsNone(root.find("directory"))
                self.assertEqual(root.findtext("fileserve"), "1")
                alias = root.find("paths").find("alias")
                self.assertIsNotNone(alias)
                self.assertEqual(alias.get("source"), "/")
                self.assertEqual(alias.get("dest"), "/index.html")

                mounts = root.findall("mount")
                self.assertEqual(mounts[0].findtext("public"), "0")
                self.assertIsNone(mounts[0].find("fallback-override"))
                self.assertIsNone(mounts[0].find("fallback-when-full"))
                self.assertEqual(mounts[1].findtext("fallback-mount"), "/station_a_transport.mp3")
                self.assertEqual(mounts[1].findtext("fallback-override"), "1")
                self.assertEqual(mounts[1].findtext("fallback-when-full"), "0")

                relays = root.findall("relay")
                self.assertEqual(len(relays), 1)
                self.assertEqual(relays[0].findtext("relay-shoutcast-metadata"), "0")
                self.assertEqual(relays[0].findtext("retry-delay"), "30")
            finally:
                if os.path.exists(xml_out):
                    os.remove(xml_out)
                bundle = f"{xml_out}.ssl.pem"
                if os.path.exists(bundle):
                    os.remove(bundle)

    def test_utf8_password_orphan_relay_yp_warning_and_unsupported_tags(self):
        parsed = parse_icecast_xml(SAMPLE_MULTI_SSL_UTF8_AND_YP_XML)
        cfg = parsed["icecast_config"]

        self.assertEqual(cfg["relay_password"], "gÑkR4ldfñ")
        self.assertTrue(cfg["yp_directory_enabled"])
        self.assertEqual(len(cfg["listen_sockets"]), 3)
        self.assertEqual(len(cfg["mounts"]), 2)

        mount_names = [m["mount_name"] for m in cfg["mounts"]]
        self.assertIn("/legacy_backup.aacp", mount_names)
        orphan = next(m for m in cfg["mounts"] if m["mount_name"] == "/legacy_backup.aacp")
        self.assertTrue(orphan["relay_enabled"])
        self.assertEqual(orphan["relay_url"], "http://198.51.100.28:8050/")
        self.assertEqual(orphan["relay_username"], "")
        self.assertEqual(orphan["relay_password"], "")

        live = next(m for m in cfg["mounts"] if m["mount_name"] == "/live.mp3")
        self.assertEqual(live["intro"], "/intro-live.mp3")

        warnings_joined = "\n".join(parsed["warnings"])
        self.assertIn("<directory>", warnings_joined)
        self.assertIn("<mount><hidden>", warnings_joined)

    def test_malformed_or_non_icecast_xml_raises_value_error(self):
        with self.assertRaises(ValueError):
            parse_icecast_xml("")
        with self.assertRaises(ValueError):
            parse_icecast_xml("<not-icecast><foo/></not-icecast>")
        with self.assertRaises(ValueError):
            parse_icecast_xml("<icecast><unclosed></icecast>")

    def test_resolve_bind_address_respects_ip_nonlocal_bind(self):
        with patch("core.network_inspector.is_ip_nonlocal_bind_enabled", return_value=True):
            host, fell_back, reason = resolve_bind_address("203.0.113.10")
            self.assertEqual(host, "203.0.113.10")
            self.assertFalse(fell_back)
            self.assertIsNone(reason)

        with patch("core.network_inspector.is_ip_nonlocal_bind_enabled", return_value=False):
            host, fell_back, reason = resolve_bind_address("203.0.113.10")
            self.assertEqual(host, "0.0.0.0")
            self.assertTrue(fell_back)
            self.assertIsNotNone(reason)

    def test_get_icecast_telemetry_target_prefers_loopback_http(self):
        parsed = parse_icecast_xml(SAMPLE_MULTISOCKET_XML)
        t_host, t_port, use_ssl = get_icecast_telemetry_target(parsed["icecast_config"])
        self.assertEqual((t_host, t_port, use_ssl), ("127.0.0.1", 6130, False))

        ssl_only_cfg = {
            "listen_sockets": [
                {"bind_address": "203.0.113.10", "port": 6130, "ssl": True},
            ]
        }
        self.assertEqual(
            get_icecast_telemetry_target(ssl_only_cfg),
            ("203.0.113.10", 6130, True),
        )

    def test_parse_xml_api_endpoint(self):
        client = TestClient(app)
        resp = client.post("/api/icecast/parse-xml", json={"xml_content": SAMPLE_MULTISOCKET_XML})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["summary"]["sockets"], 3)
        self.assertEqual(body["icecast_config"]["port"], 6130)

        bad_resp = client.post("/api/icecast/parse-xml", json={"xml_content": "<bad"})
        self.assertEqual(bad_resp.status_code, 400)


    def test_icecast_v25_fallback_override_and_missing_root_alias_remap(self):
        v25_xml = """<icecast>
    <authentication>
        <source-password>src</source-password>
        <admin-user>admin</admin-user>
        <admin-password>adm</admin-password>
    </authentication>
    <listen-socket>
        <bind-address>127.0.0.1</bind-address>
        <port>7000</port>
    </listen-socket>
    <mount>
        <mount-name>/no_fb.mp3</mount-name>
        <fallback-override>all</fallback-override>
        <fallback-when-full>0</fallback-when-full>
    </mount>
    <mount>
        <mount-name>/with_fb_all.mp3</mount-name>
        <fallback-mount>/no_fb.mp3</fallback-mount>
        <fallback-override>all</fallback-override>
    </mount>
    <mount>
        <mount-name>/with_fb_none.mp3</mount-name>
        <fallback-mount>/no_fb.mp3</fallback-mount>
        <fallback-override>none</fallback-override>
    </mount>
    <paths>
        <alias source="/" dest="/index.html"/>
    </paths>
</icecast>"""
        parsed = parse_icecast_xml(v25_xml)
        cfg = parsed["icecast_config"]
        self.assertTrue(cfg["mounts"][0]["fallback_override"])
        self.assertTrue(cfg["mounts"][1]["fallback_override"])
        self.assertFalse(cfg["mounts"][2]["fallback_override"])

        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = os.path.join(tmp, "bin")
            web_dir = os.path.join(tmp, "share", "icecast", "web")
            admin_dir = os.path.join(tmp, "share", "icecast", "admin")
            os.makedirs(bin_dir, exist_ok=True)
            os.makedirs(web_dir, exist_ok=True)
            os.makedirs(admin_dir, exist_ok=True)
            fake_bin = os.path.join(bin_dir, "icecast")
            with open(fake_bin, "w", encoding="utf-8") as f:
                f.write("#!/bin/sh\n")
            with open(os.path.join(web_dir, "status.xsl"), "w", encoding="utf-8") as f:
                f.write("<xsl/>")

            pm = ProcessManager(MagicMock())

            # Icecast 2.5.0: /index.html missing -> remaps to /status.xsl; all/none emitted only when fallback_mount exists
            svc_v25 = Service(
                id=43,
                name="Icecast 2.5",
                service_type="icecast_server",
                config={"software_version": "2.5.0", "icecast_config": cfg},
            )
            _, xml_v25 = pm._build_icecast_config_and_cmd(svc_v25, fake_bin, MagicMock())
            try:
                with open(xml_v25, "r", encoding="utf-8") as f:
                    root_v25 = ET.fromstring(f.read())
                alias = root_v25.find("paths").find("alias")
                self.assertIsNotNone(alias)
                self.assertEqual(alias.get("dest"), "/status.xsl")

                mounts_v25 = root_v25.findall("mount")
                self.assertIsNone(mounts_v25[0].find("fallback-override"))
                self.assertIsNone(mounts_v25[0].find("fallback-when-full"))
                self.assertEqual(mounts_v25[1].findtext("fallback-override"), "all")
                self.assertEqual(mounts_v25[2].findtext("fallback-override"), "none")
            finally:
                if os.path.exists(xml_v25):
                    os.remove(xml_v25)

            # Icecast 2.4.4 with existing index.html: keeps /index.html and emits 1/0
            with open(os.path.join(web_dir, "index.html"), "w", encoding="utf-8") as f:
                f.write("<html></html>")
            svc_v24 = Service(
                id=44,
                name="Icecast 2.4",
                service_type="icecast_server",
                config={"software_version": "2.4.4", "icecast_config": cfg},
            )
            _, xml_v24 = pm._build_icecast_config_and_cmd(svc_v24, fake_bin, MagicMock())
            try:
                with open(xml_v24, "r", encoding="utf-8") as f:
                    root_v24 = ET.fromstring(f.read())
                alias = root_v24.find("paths").find("alias")
                self.assertIsNotNone(alias)
                self.assertEqual(alias.get("dest"), "/index.html")

                mounts_v24 = root_v24.findall("mount")
                self.assertIsNone(mounts_v24[0].find("fallback-override"))
                self.assertEqual(mounts_v24[1].findtext("fallback-override"), "1")
                self.assertEqual(mounts_v24[2].findtext("fallback-override"), "0")
            finally:
                if os.path.exists(xml_v24):
                    os.remove(xml_v24)

    def test_icecast_v25_relay_upstream_shoutcast_metadata_and_no_retry_delay(self):
        v25_relay_xml = """<icecast>
    <authentication>
        <source-password>src</source-password>
        <admin-user>admin</admin-user>
        <admin-password>adm</admin-password>
    </authentication>
    <relay>
        <local-mount>/upstream_v25.mp3</local-mount>
        <on-demand>0</on-demand>
        <upstream type="normal">
            <uri>http://198.51.100.28:8050/</uri>
            <username>relay</username>
            <password>secret</password>
            <relay-shoutcast-metadata>0</relay-shoutcast-metadata>
        </upstream>
    </relay>
</icecast>"""
        parsed = parse_icecast_xml(v25_relay_xml)
        cfg = parsed["icecast_config"]
        self.assertEqual(len(cfg["mounts"]), 1)
        m = cfg["mounts"][0]
        self.assertFalse(m["relay_shoutcast_metadata"])
        m["relay_retry_delay"] = 30

        pm = ProcessManager(MagicMock())
        svc_v25 = Service(
            id=45,
            name="Icecast 2.5 Relay Tags",
            service_type="icecast_server",
            config={"software_version": "2.5.0", "icecast_config": cfg},
        )
        _, xml_v25 = pm._build_icecast_config_and_cmd(svc_v25, "/usr/bin/icecast", MagicMock())
        try:
            with open(xml_v25, "r", encoding="utf-8") as f:
                root_v25 = ET.fromstring(f.read())
            relay = root_v25.find("relay")
            self.assertIsNotNone(relay)
            self.assertIsNone(relay.find("relay-shoutcast-metadata"))
            self.assertIsNone(relay.find("retry-delay"))
            upstream = relay.find("upstream")
            self.assertIsNotNone(upstream)
            self.assertEqual(upstream.findtext("relay-shoutcast-metadata"), "0")
        finally:
            if os.path.exists(xml_v25):
                os.remove(xml_v25)


if __name__ == "__main__":
    unittest.main()
