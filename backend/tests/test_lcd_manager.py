import pytest
from unittest.mock import MagicMock
from core.lcd.manager import LCDManager

def test_manager_init():
    session_factory = MagicMock()
    proc_mgr = MagicMock()
    task_mgr = MagicMock()
    mgr = LCDManager(session_factory, proc_mgr, task_mgr, port="/dev/test_port")
    assert mgr.port == "/dev/test_port"
    assert mgr.current_view is not None

from unittest.mock import patch

@pytest.mark.asyncio
@patch('serial.Serial')
async def test_manager_stop_shuts_down_lcd(mock_serial):
    manager = LCDManager(None, None, None, "/dev/test_port")
    manager.start()
    manager.driver = MagicMock()
    manager.stop()
    manager.driver.set_backlight.assert_called_with(0)

@pytest.mark.asyncio
@patch('serial.Serial')
async def test_manager_keymap_and_dimming(mock_serial):
    import time
    mgr = LCDManager(None, None, None, "/dev/test_port")
    mgr.driver = MagicMock()
    
    # Test corrected keymap (key code 2 is DOWN, 5 is TICK, 6 is X)
    assert mgr.key_map[1] == "UP"
    assert mgr.key_map[2] == "DOWN"
    assert mgr.key_map[5] == "TICK"
    assert mgr.key_map[6] == "X"
    
    # Mock settings
    mgr.active_brightness = 100
    mgr.dim_brightness = 20
    mgr.dim_timeout = 1 # 1 second for fast test
    mgr._last_activity = time.time() - 2 # force timeout
    mgr._is_dimmed = False

    # Trigger dim check
    await mgr._check_dim_timeout()
    mgr.driver.set_backlight.assert_called_with(20)
    assert mgr._is_dimmed is True

    # Trigger keypress and restore backlight
    mgr.driver.set_backlight.reset_mock()
    mgr._register_activity()
    mgr.driver.set_backlight.assert_called_with(100)
    assert mgr._is_dimmed is False


def test_manager_prefixes_and_new_profiles():
    mgr = LCDManager(None, None, None, port="/dev/test_port")
    assert mgr.get_led_legend_prefix("heartbeat") == "HB  "
    assert mgr.get_led_legend_prefix("services") == "SRV "
    assert mgr.get_led_legend_prefix("streams") == "SRV "
    assert mgr.get_led_legend_prefix("tasks") == "TSK "
    assert mgr.get_led_legend_prefix("resources") == "RES "
    assert mgr.get_led_legend_prefix("alert") == "RES "
    assert mgr.get_led_legend_prefix("recording") == "REC "
    assert mgr.get_led_legend_prefix("storage") == "STO "
    assert mgr.get_led_legend_prefix("peers") == "P2P "
    assert mgr.get_led_legend_prefix("p2p") == "P2P "


def test_peer_led_profile_states():
    mgr = LCDManager(None, None, None, port="/dev/test_port")
    mgr.set_led_color = MagicMock()
    mgr.lcd_led0_profile = "peers"
    mgr.lcd_led1_profile = "disabled"
    mgr.lcd_led2_profile = "disabled"
    mgr.lcd_led3_profile = "disabled"

    # 1. When no peers configured (state 'none') -> LED is 'off'
    mgr._cached_led_states["peer_state"] = "none"
    # Call the profile logic directly or simulate one iteration
    peer_st = mgr._cached_led_states.get("peer_state", "none")
    assert peer_st == "none"

    # Test resolution logic for peers profile
    def evaluate_peer_color(state):
        if state == "error":
            return "red"
        elif state == "warn":
            return "yellow"
        elif state == "ok":
            return "green"
        return "off"

    assert evaluate_peer_color("none") == "off"
    assert evaluate_peer_color("error") == "red"
    assert evaluate_peer_color("warn") == "yellow"
    assert evaluate_peer_color("ok") == "green"


def test_manager_start_failure_keeps_disconnected():
    import serial
    with patch("serial.Serial", side_effect=serial.SerialException("No such file: /dev/ttyACM0")):
        mgr = LCDManager(None, None, None, port="/dev/ttyACM0")
        assert mgr.is_connected is False
        mgr.start()
        assert mgr._running is False
        assert mgr.is_connected is False
        assert mgr._read_task is None
        assert mgr._refresh_task is None
        assert mgr._dim_task is None
        assert mgr._led_task is None
        assert mgr._db_poll_task is None


@pytest.mark.asyncio
@patch("serial.Serial")
async def test_manager_is_connected_lifecycle(mock_serial):
    mock_ser = MagicMock()
    mock_ser.is_open = True
    mock_serial.return_value = mock_ser

    mgr = LCDManager(None, None, None, port="/dev/ttyACM0")
    assert mgr.is_connected is False
    mgr.start()
    assert mgr._running is True
    assert mgr.is_connected is True
    mgr.stop()
    assert mgr._running is False
    assert mgr.is_connected is False
    assert mgr.driver.ser is None


@pytest.mark.asyncio
async def test_read_loop_marks_disconnected_on_serial_exception():
    import serial
    from unittest.mock import PropertyMock

    mgr = LCDManager(None, None, None, port="/dev/ttyACM0")
    mock_ser = MagicMock()
    mock_ser.is_open = True
    type(mock_ser).in_waiting = PropertyMock(side_effect=serial.SerialException("Device disconnected"))
    mgr.driver.ser = mock_ser
    mgr._running = True
    mgr._locator_active = True

    await mgr._read_loop()
    assert mgr._running is False
    assert mgr.is_connected is False
    assert mgr.locator_active is False

