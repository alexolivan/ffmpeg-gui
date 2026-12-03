import os
import tempfile
import unittest
from unittest.mock import patch
from utils.alsa_v4l2_helper import (
    parse_magewell_devices,
    parse_v4l2_formats,
    parse_arecord_output,
    _read_alsa_subdevice_status,
    _get_alsa_devices_from_proc,
)

class TestAlsaV4l2Helper(unittest.TestCase):
    def test_parse_magewell_devices(self):
        stdout = (
            "#DevicePath\tVersion\tLetter\tDriverVersion\tAlsaDevice\tName\n"
            "/dev/video0\t1.34\tB\t1.3.4429\thw:1,0\t00:00 Pro Capture SDI\n"
            "/dev/video1\t1.34\tB\t1.3.4429\thw:1,1\t00:01 Pro Capture HDMI\n"
        )
        res = parse_magewell_devices(stdout)
        self.assertEqual(len(res), 2)
        self.assertIn("/dev/video0", res)
        self.assertEqual(res["/dev/video0"]["alsa_device"], "hw:1,0")
        self.assertEqual(res["/dev/video0"]["name"], "00:00 Pro Capture SDI")
        self.assertTrue(res["/dev/video0"]["is_magewell"])

        self.assertIn("/dev/video1", res)
        self.assertEqual(res["/dev/video1"]["alsa_device"], "hw:1,1")
        self.assertEqual(res["/dev/video1"]["name"], "00:01 Pro Capture HDMI")

    def test_parse_v4l2_formats(self):
        stderr = (
            "[video4linux2,v4l2 @ 0x55cae5fcf7c0] Raw       :     yuyv422 :           YUYV 4:2:2 : 640x480 320x240\n"
            "[video4linux2,v4l2 @ 0x55cae5fcf7c0] Compressed:       mjpeg :          Motion-JPEG : 640x480\n"
        )
        res = parse_v4l2_formats(stderr)
        self.assertEqual(len(res), 2)
        self.assertEqual(res[0]["type"], "Raw")
        self.assertEqual(res[0]["pixel_format"], "yuyv422")
        self.assertEqual(res[0]["description"], "YUYV 4:2:2")
        self.assertEqual(res[0]["resolutions"], ["640x480", "320x240"])

        self.assertEqual(res[1]["type"], "Compressed")
        self.assertEqual(res[1]["pixel_format"], "mjpeg")
        self.assertEqual(res[1]["description"], "Motion-JPEG")
        self.assertEqual(res[1]["resolutions"], ["640x480"])

    def test_parse_arecord_output_single_subdevice(self):
        stdout = (
            "**** List of CAPTURE Hardware Devices ****\n"
            "card 0: PCH [HDA Intel PCH], device 0: ALC892 Analog [ALC892 Analog]\n"
            "  Subdevices: 1/1\n"
            "  Subdevice #0: subdevice #0\n"
            "card 1: Pro [Pro Capture SDI], device 0: Pro Capture PCM [Pro Capture PCM]\n"
            "  Subdevices: 1/1\n"
            "  Subdevice #0: subdevice #0\n"
        )
        res = parse_arecord_output(stdout)
        self.assertEqual(len(res), 2)
        self.assertEqual(res[0]["device"], "hw:0,0")
        self.assertEqual(res[0]["name"], "PCH - ALC892 Analog")
        self.assertEqual(res[1]["device"], "hw:1,0")
        self.assertEqual(res[1]["name"], "Pro - Pro Capture PCM")

    def test_parse_arecord_output_multiple_subdevices(self):
        stdout = (
            "card 2: ASI5810 [ASI5810], device 0: Asihpi PCM [Asihpi PCM]\n"
            "  Subdevices: 2/2\n"
            "  Subdevice #0: subdevice #0\n"
            "  Subdevice #1: subdevice #1\n"
        )
        res = parse_arecord_output(stdout)
        self.assertEqual(len(res), 2)
        self.assertEqual(res[0]["device"], "hw:2,0,0")
        self.assertEqual(res[0]["name"], "ASI5810 - Asihpi PCM (Subdevice #0)")
        self.assertEqual(res[1]["device"], "hw:2,0,1")
        self.assertEqual(res[1]["name"], "ASI5810 - Asihpi PCM (Subdevice #1)")

    def test_parse_arecord_output_loopback(self):
        stdout = (
            "card 3: Loopback [Loopback], device 0: Loopback PCM [Loopback PCM]\n"
            "  Subdevices: 2/2\n"
            "  Subdevice #0: subdevice #0\n"
            "  Subdevice #1: subdevice #1\n"
            "card 3: Loopback [Loopback], device 1: Loopback PCM [Loopback PCM]\n"
            "  Subdevices: 2/2\n"
            "  Subdevice #0: subdevice #0\n"
            "  Subdevice #1: subdevice #1\n"
        )
        res = parse_arecord_output(stdout)
        self.assertEqual(len(res), 4)
        self.assertEqual(res[0]["device"], "hw:3,0,0")
        self.assertEqual(res[0]["name"], "ALSA Loopback - Playback Subdevice 0 (hw:3,0,0)")
        self.assertEqual(res[1]["device"], "hw:3,0,1")
        self.assertEqual(res[1]["name"], "ALSA Loopback - Playback Subdevice 1 (hw:3,0,1)")
        self.assertEqual(res[2]["device"], "hw:3,1,0")
        self.assertEqual(res[2]["name"], "ALSA Loopback - Capture Subdevice 0 (hw:3,1,0)")
        self.assertEqual(res[3]["device"], "hw:3,1,1")
        self.assertEqual(res[3]["name"], "ALSA Loopback - Capture Subdevice 1 (hw:3,1,1)")

    def test_read_alsa_subdevice_status_states(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            # Missing status file -> free
            missing = _read_alsa_subdevice_status(tmpdir)
            self.assertFalse(missing["busy"])
            self.assertEqual(missing["state"], "closed")

            status_path = os.path.join(tmpdir, "status")
            with open(status_path, "w") as f:
                f.write("closed\n")
            closed = _read_alsa_subdevice_status(tmpdir)
            self.assertFalse(closed["busy"])
            self.assertIsNone(closed["owner_pid"])

            with open(status_path, "w") as f:
                f.write(
                    "state: RUNNING\n"
                    "owner_pid   : 43210\n"
                    "trigger_time: 1234.5678\n"
                )
            real_exists = os.path.exists
            real_open = open

            def fake_exists(path):
                if path == "/proc/43210/comm":
                    return True
                return real_exists(path)

            def fake_open(path, *args, **kwargs):
                if path == "/proc/43210/comm":
                    from io import StringIO
                    return StringIO("arecord\n")
                return real_open(path, *args, **kwargs)

            with patch("os.path.exists", side_effect=fake_exists), \
                 patch("builtins.open", side_effect=fake_open):
                running = _read_alsa_subdevice_status(tmpdir)

            self.assertTrue(running["busy"])
            self.assertEqual(running["state"], "RUNNING")
            self.assertEqual(running["owner_pid"], 43210)
            self.assertEqual(running["owner_comm"], "arecord")

    def test_get_alsa_devices_from_proc_includes_card_alias_and_busy_status(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cards_file = os.path.join(tmpdir, "cards")
            with open(cards_file, "w") as f:
                f.write(
                    " 3 [Loopback       ]: Loopback - Loopback\n"
                    "                      Loopback 1\n"
                )

            sub0_dir = os.path.join(tmpdir, "card3", "pcm1c", "sub0")
            sub1_dir = os.path.join(tmpdir, "card3", "pcm1c", "sub1")
            os.makedirs(sub0_dir, exist_ok=True)
            os.makedirs(sub1_dir, exist_ok=True)
            with open(os.path.join(tmpdir, "card3", "pcm1c", "info"), "w") as f:
                f.write("name: Loopback PCM\n")
            with open(os.path.join(sub0_dir, "status"), "w") as f:
                f.write("state: RUNNING\nowner_pid   : 9876\n")
            with open(os.path.join(sub1_dir, "status"), "w") as f:
                f.write("closed\n")

            real_exists = os.path.exists
            real_glob = __import__("glob").glob
            real_open = open

            def remap_path(path):
                if path == "/proc/asound/cards":
                    return cards_file
                if path.startswith("/proc/asound/"):
                    return os.path.join(tmpdir, path[len("/proc/asound/"):])
                return path

            def fake_exists(path):
                if path == "/proc/9876/comm":
                    return True
                return real_exists(remap_path(path))

            def fake_glob(pattern):
                return real_glob(remap_path(pattern))

            def fake_open(path, *args, **kwargs):
                if path == "/proc/9876/comm":
                    from io import StringIO
                    return StringIO("liquidsoap\n")
                return real_open(remap_path(path), *args, **kwargs)

            with patch("os.path.exists", side_effect=fake_exists), \
                 patch("glob.glob", side_effect=fake_glob), \
                 patch("builtins.open", side_effect=fake_open):
                cards = _get_alsa_devices_from_proc(stream_type="capture")

            self.assertEqual(len(cards), 1)
            self.assertEqual(cards[0]["card_index"], 3)
            self.assertEqual(cards[0]["card_id"], "Loopback")
            devs = cards[0]["devices"]
            self.assertEqual(len(devs), 2)
            self.assertEqual(devs[0]["device"], "hw:3,1,0")
            self.assertEqual(devs[0]["card_alsa_id"], "Loopback")
            self.assertTrue(devs[0]["busy"])
            self.assertEqual(devs[0]["owner_pid"], 9876)
            self.assertEqual(devs[0]["owner_comm"], "liquidsoap")
            self.assertFalse(devs[1]["busy"])
            self.assertIsNone(devs[1]["owner_pid"])
