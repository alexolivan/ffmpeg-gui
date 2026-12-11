import pytest
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)

def test_lcd_probe_endpoint():
    response = client.post("/settings/lcd/probe")
    assert response.status_code == 200
    assert "ports" in response.json()

from unittest.mock import MagicMock, patch

def test_lcd_probe_active_port_no_conflict():
    from main import app
    import main
    
    # Mock global lcd_manager as running on /dev/ttyACM0
    mock_lcd = MagicMock()
    mock_lcd._running = True
    mock_lcd.port = "/dev/ttyACM0"
    
    with patch("main.lcd_manager", mock_lcd), \
         patch("serial.tools.list_ports.comports") as mock_comports:
         
        # Mock comports list
        mock_port = MagicMock()
        mock_port.device = "/dev/ttyACM0"
        mock_port.description = "Crystalfontz USB LCD"
        mock_comports.return_value = [mock_port]
        
        response = client.post("/settings/lcd/probe")
        assert response.status_code == 200
        data = response.json()
        assert len(data["ports"]) == 1
        assert data["ports"][0]["port"] == "/dev/ttyACM0"
        assert "(Active)" in data["ports"][0]["description"]


def test_capabilities_detects_crystalfontz_usb():
    from main import get_system_capabilities
    
    mock_port = MagicMock()
    mock_port.device = "/dev/ttyACM0"
    mock_port.vid = 0x223B
    mock_port.description = "Crystalfontz CFA735-USB"
    mock_port.manufacturer = "Crystalfontz America, Inc."
    
    with patch("serial.tools.list_ports.comports", return_value=[mock_port]):
        caps = get_system_capabilities()
        assert caps["lcd"]["available"] is True
        assert "/dev/ttyACM0" in caps["lcd"]["details"]
        assert "/dev/ttyACM0" in caps["lcd"]["ports"]


def test_capabilities_no_lcd_when_no_devices():
    from main import get_system_capabilities
    
    with patch("serial.tools.list_ports.comports", return_value=[]):
        caps = get_system_capabilities()
        assert caps["lcd"]["available"] is False


def test_capabilities_lcd_unavailable_when_enabled_but_missing_hardware():
    from main import get_system_capabilities

    fake_settings = MagicMock()
    fake_settings.lcd_enabled = True
    fake_settings.lcd_port = "/dev/ttyACM0"

    fake_db = MagicMock()
    fake_db.query.return_value.first.return_value = fake_settings
    fake_ctx = MagicMock()
    fake_ctx.__enter__.return_value = fake_db
    fake_ctx.__exit__.return_value = False

    with patch("serial.tools.list_ports.comports", return_value=[]), \
         patch("main.SessionLocal", return_value=fake_ctx):
        caps = get_system_capabilities()
        assert caps["lcd"]["available"] is False
        assert "/dev/ttyACM0" in caps["lcd"]["details"]


def test_status_and_locator_report_disconnected_when_is_connected_false():
    from core.lcd.manager import LCDManager
    import serial

    with patch("serial.Serial", side_effect=serial.SerialException("No such file: /dev/ttyACM0")):
        mgr = LCDManager(None, None, None, port="/dev/ttyACM0")
        mgr.start()

    assert mgr.is_connected is False

    with patch("main.lcd_manager", mgr):
        status_resp = client.get("/api/status")
        assert status_resp.status_code == 200
        status_data = status_resp.json()
        assert status_data["lcd"]["connected"] is False
        assert status_data["lcd"]["port"] is None

        locator_resp = client.post("/api/lcd/locator", json={"active": True})
        assert locator_resp.status_code == 400


def test_reconcile_lcd_on_startup_disables_missing_hardware_non_destructively():
    import serial
    from main import _reconcile_lcd_on_startup

    fake_settings = MagicMock()
    fake_settings.lcd_enabled = True
    fake_settings.lcd_port = "/dev/ttyACM0"
    fake_settings.lcd_alias = "STUDIO-01"
    fake_settings.lcd_brightness = 80
    fake_settings.lcd_led0_profile = "heartbeat"

    fake_db = MagicMock()
    fake_db.query.return_value.first.return_value = fake_settings
    fake_ctx = MagicMock()
    fake_ctx.__enter__.return_value = fake_db
    fake_ctx.__exit__.return_value = False
    session_factory = MagicMock(return_value=fake_ctx)

    with patch("serial.Serial", side_effect=serial.SerialException("No such file")), \
         patch("serial.tools.list_ports.comports", return_value=[]):
        result = _reconcile_lcd_on_startup(session_factory, MagicMock(), MagicMock())

    assert result is None
    assert fake_settings.lcd_enabled is False
    fake_db.commit.assert_called_once()
    assert fake_settings.lcd_port == "/dev/ttyACM0"
    assert fake_settings.lcd_alias == "STUDIO-01"
    assert fake_settings.lcd_brightness == 80
    assert fake_settings.lcd_led0_profile == "heartbeat"


def test_reconcile_lcd_on_startup_keeps_enabled_when_crystalfontz_usb_present():
    import serial
    from main import _reconcile_lcd_on_startup

    fake_settings = MagicMock()
    fake_settings.lcd_enabled = True
    fake_settings.lcd_port = "/dev/ttyACM0"

    fake_db = MagicMock()
    fake_db.query.return_value.first.return_value = fake_settings
    fake_ctx = MagicMock()
    fake_ctx.__enter__.return_value = fake_db
    fake_ctx.__exit__.return_value = False
    session_factory = MagicMock(return_value=fake_ctx)

    mock_port = MagicMock()
    mock_port.device = "/dev/ttyACM1"
    mock_port.vid = 0x223B
    mock_port.description = "Crystalfontz CFA635-USB"

    with patch("serial.Serial", side_effect=serial.SerialException("Busy")), \
         patch("serial.tools.list_ports.comports", return_value=[mock_port]):
        result = _reconcile_lcd_on_startup(session_factory, MagicMock(), MagicMock())

    assert result is not None
    assert result.is_connected is False
    assert fake_settings.lcd_enabled is True
    fake_db.commit.assert_not_called()
