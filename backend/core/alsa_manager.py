import os
import re
import ctypes
import logging
import threading
from collections import Counter
from typing import Dict, List, Any, Optional

logger = logging.getLogger("FFMPEG-GUI.AlsaManager")

# ALSA C Constants
SND_CTL_ELEM_IFACE_MIXER = 2
SND_CTL_ELEM_TYPE_BOOLEAN = 1
SND_CTL_ELEM_TYPE_INTEGER = 2
SND_CTL_ELEM_TYPE_ENUMERATED = 3
SND_CTL_ELEM_TYPE_BYTES = 4
SND_CTL_ELEM_TYPE_IEC958 = 5

audio_hw_lock = threading.RLock()

class HardwareBusyGuard:
    """
    Context manager supporting both synchronous ('with') and asynchronous ('async with')
    syntax to guard against hardware telemetry polling during sensitive ALSA lifecycle events.
    """
    def __init__(self, manager: "AlsaManager", card_idx: Optional[int] = None):
        self.manager = manager
        self.card_idx = card_idx

    def __enter__(self):
        with self.manager._busy_lock:
            if self.card_idx is not None:
                self.manager._busy_card_counts[self.card_idx] = self.manager._busy_card_counts.get(self.card_idx, 0) + 1
            else:
                self.manager._global_busy_count += 1
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        with self.manager._busy_lock:
            if self.card_idx is not None:
                cnt = self.manager._busy_card_counts.get(self.card_idx, 1) - 1
                if cnt <= 0:
                    self.manager._busy_card_counts.pop(self.card_idx, None)
                else:
                    self.manager._busy_card_counts[self.card_idx] = cnt
            else:
                self.manager._global_busy_count = max(0, self.manager._global_busy_count - 1)

    async def __aenter__(self):
        return self.__enter__()

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        return self.__exit__(exc_type, exc_val, exc_tb)

class AlsaManager:
    _instance = None
    _lock = threading.Lock()

    def __new__(cls, *args, **kwargs):
        if not cls._instance:
            with cls._lock:
                if not cls._instance:
                    cls._instance = super(AlsaManager, cls).__new__(cls)
                    cls._instance._init_asound()
        return cls._instance

    def _init_asound(self):
        self.asound = None
        self.available = False
        self._card_locks: Dict[int, threading.Lock] = {}
        self.active_mixer_ws_count: int = 0
        self._busy_lock = threading.Lock()
        self._global_busy_count: int = 0
        self._busy_card_counts: Dict[int, int] = {}
        self._last_cached_meters: Dict[int, Dict[int, List[int]]] = {}
        self._last_cached_jacks: Dict[int, Dict[int, bool]] = {}

        lib_paths = [
            "/usr/lib/x86_64-linux-gnu/libasound.so.2",
            "/usr/lib/libasound.so.2",
            "/usr/lib64/libasound.so.2",
            "libasound.so.2"
        ]

        for path in lib_paths:
            try:
                self.asound = ctypes.CDLL(path)
                self.available = True
                logger.info(f"Loaded libasound from {path}")
                break
            except Exception:
                continue

        if not self.available:
            logger.warning("libasound.so.2 not found on host system.")

    def _get_card_lock(self, card_idx: int) -> threading.Lock:
        if card_idx not in self._card_locks:
            self._card_locks[card_idx] = threading.Lock()
        return self._card_locks[card_idx]

    def get_cards(self) -> List[Dict[str, Any]]:
        """List all detected physical sound cards in the system."""
        cards = []
        if not os.path.exists("/proc/asound/cards"):
            return cards

        try:
            with open("/proc/asound/cards", "r") as f:
                content = f.read()
            
            # Parse /proc/asound/cards
            # Example format:
            # 0 [PCH            ]: HDA-Intel - HDA Intel PCH
            # 1 [ASI58100       ]: ASI5810-0 - ASI5810-0
            modules_map = {}
            if os.path.exists("/proc/asound/modules"):
                try:
                    with open("/proc/asound/modules", "r") as mf:
                        for mline in mf:
                            m_match = re.match(r"^\s*(\d+)\s+([a-zA-Z0-9_\-]+)", mline)
                            if m_match:
                                modules_map[int(m_match.group(1))] = m_match.group(2).strip()
                except Exception as me:
                    logger.debug(f"Could not read /proc/asound/modules: {me}")

            lines = content.strip().split("\n")
            for i in range(0, len(lines), 2):
                line = lines[i]
                match = re.match(r"^\s*(\d+)\s*\[([^\]]+)\]:\s*(.+)$", line)
                if match:
                    card_idx = int(match.group(1))
                    card_id = match.group(2).strip()
                    card_desc = match.group(3).strip()
                    
                    driver = "Unknown"
                    if len(lines) > i + 1:
                        driver = lines[i + 1].strip()

                    module = modules_map.get(card_idx)
                    if not module:
                        sys_driver_link = f"/sys/class/sound/card{card_idx}/device/driver"
                        if os.path.islink(sys_driver_link):
                            try:
                                module = os.path.basename(os.readlink(sys_driver_link))
                            except Exception:
                                pass

                    cards.append({
                        "card_index": card_idx,
                        "card_id": card_id,
                        "name": card_desc,
                        "driver": driver,
                        "module": module or self._normalize_driver(driver, card_desc)
                    })
        except Exception as e:
            logger.error(f"Error parsing /proc/asound/cards: {e}")

        return cards

    def _classify_control(self, name: str, iface: int, elem_type: int, access_flags: str, items: List[str], index: int = 0, is_loopback: bool = False, device: int = 0, subdevice: int = 0) -> Dict[str, Any]:
        """Classify raw ALSA control into semantic type and category."""
        is_readonly = "r" in access_flags and "w" not in access_flags
        is_meter = is_readonly and ("meter" in name.lower() or "peak" in name.lower() or "level" in name.lower())

        elem_str = str(elem_type).upper()
        is_bool = elem_type == SND_CTL_ELEM_TYPE_BOOLEAN or elem_str == "BOOLEAN"
        is_int = elem_type == SND_CTL_ELEM_TYPE_INTEGER or elem_str == "INTEGER"
        is_enum = elem_type == SND_CTL_ELEM_TYPE_ENUMERATED or elem_str == "ENUMERATED"

        if is_loopback:
            # Dedicated classification for snd-aloop devices:
            # snd-aloop exposes internal kernel sync controls (Slave Active, Slave Rate, Notify, Rate Shift)
            # that are not audio controls or peak meters. Ignore them so Loopback strips remain clean.
            return {
                "type": "ignored",
                "group": "Ignored",
                "category": "ignored",
                "is_meter": False,
                "matrix_source": None
            }

        # Ignore redundant internal monitoring crossover mode enums (e.g. 'Line 0 Line 0 Monitor Playback Mode')
        if "monitor playback mode" in name.lower():
            return {
                "type": "ignored",
                "group": "Ignored",
                "category": "ignored",
                "is_meter": False,
                "matrix_source": None
            }

        # Detect Read-Only Jack Sensing / Hardware Presence Sensors
        is_jack_sensor = is_readonly and is_bool and ("jack" in name.lower() or "phantom" in name.lower() or "sense" in name.lower())

        # Detect IEC958 (S/PDIF / AES3) Digital Channel Status Metadata Controls
        is_iec958 = (elem_str == "IEC958" or "iec958" in name.lower())

        # Detect iface=PCM capabilities & HDMI EDID/ELD Metadata Controls
        iface_str = str(iface).upper()
        is_pcm_capability = (iface_str == "PCM" or iface_str == "1" or "channel map" in name.lower() or name.lower().startswith("eld"))

        # Determine type
        if is_meter:
            ctrl_type = "meter"
        elif is_jack_sensor:
            ctrl_type = "jack_sensor"
        elif is_iec958:
            ctrl_type = "iec958"
        elif is_pcm_capability:
            ctrl_type = "pcm_capability"
        elif is_bool:
            ctrl_type = "mute" if "switch" in name.lower() or "mute" in name.lower() else "switch"
        elif is_int:
            ctrl_type = "volume" if any(k in name.lower() for k in ["volume", "level", "gain", "playback", "capture", "master"]) else "integer"
        elif is_enum:
            ctrl_type = "route" if any(k in name.lower() for k in ["route", "source", "input", "enum", "select"]) else "enum"
        else:
            ctrl_type = "other"

        # Determine group prefix & matrix source
        # E.g. 'PCM 0 Line 0 Playback Volume' -> group: 'Line 0' (Dest), matrix_source: 'PCM 0' (Source)
        # 'Line 1 Line 0 Monitor Playback Volume' -> group: 'Line 0' (Dest), matrix_source: 'Line 1 (Monitor)'
        matrix_source = None
        
        # Regex matching double entity prefixes (Source -> Destination)
        prefix_pattern = r"(?:Front\s+Mic|Rear\s+Mic|Internal\s+Mic|Dock\s+Mic|Front\s+Headphone|Rear\s+Headphone|Line\s+Out|Line\s+In|PCM\s+\d+|Line\s+\d+|Digital\s+\d+|Mic\s+\d+|Aux\s+\d+|AES\s+\d+|Speaker|Headphone|Master)"
        matrix_match = re.match(
            rf"^({prefix_pattern})\s+({prefix_pattern})\s+(Monitor\s+)?(Playback|Capture)",
            name,
            re.IGNORECASE
        )

        if is_jack_sensor:
            group = name
            category = "jack_sensors"
        elif is_iec958:
            group = name
            category = "iec958_controls"
        elif is_pcm_capability:
            group = name
            category = "pcm_capabilities"
        elif matrix_match:
            source_name = matrix_match.group(1).strip()
            dest_name = matrix_match.group(2).strip()
            is_monitor = bool(matrix_match.group(3))
            
            group = dest_name
            category = "hardware_outputs"
            matrix_source = f"{source_name} (Monitor)" if is_monitor else source_name
        else:
            # Single entity prefix matching with support for compound names (Front Mic, Line Out, etc.)
            match = re.match(rf"^({prefix_pattern}|[A-Za-z0-9/\-_]+(?:\s+[A-Za-z0-9/\-_]+)?(?:\s+\d+)?)\s+", name, re.IGNORECASE)
            if match:
                group = match.group(1).strip()
            else:
                group = "General"

            # Determine quadrant category for single entity controls
            name_lower = name.lower()
            if any(k in name_lower for k in ["auto-mute", "automute", "loopback", "channel mode", "jack select", "power-save", "powersave"]):
                category = "global_controls"
            elif any(k in name_lower for k in ["clock", "localrate", "rate", "sync", "pll"]):
                category = "system_clock"
            elif "master" in name_lower and ("playback" in name_lower or name_lower == "master"):
                # Master Playback controls the physical hardware output mixer!
                category = "hardware_outputs"
                group = "Master"
            elif re.search(r'\b(line\s+\d+|line\s+out|speaker|headphone|front|surround|center|lfe)\b', name_lower) and "playback" in name_lower:
                # Direct physical output endpoint control (e.g. Line 0 Playback Volume, Line 1 Playback Switch)
                category = "hardware_outputs"
                matrix_source = None
            elif any(k in name_lower for k in ["mic", "line in", "aux", "cd", "input"]) and "playback" in name_lower:
                # Input monitoring controls on generic cards (e.g. Front Mic Playback Volume)
                # regulate input pass-through into the hardware output mixer!
                category = "hardware_outputs"
                input_src = "Mic" if "mic" in name_lower else "Line In" if "line in" in name_lower else "Aux" if "aux" in name_lower else "CD"
                matrix_source = f"{group} (Monitor)" if group != "General" else f"{input_src} (Monitor)"
            elif "pcm" in name_lower and "playback" in name_lower:
                category = "virtual_playout"
            elif "pcm" in name_lower and ("capture" in name_lower or "record" in name_lower):
                category = "virtual_capture"
            elif any(k in name_lower for k in ["line", "digital", "aux", "spdif", "aes"]):
                if re.search(r'\b(out|output|playback)\b', name_lower):
                    category = "hardware_outputs"
                else:
                    category = "hardware_inputs"
            elif "input source" in name_lower or "capture source" in name_lower or "mic select" in name_lower:
                category = "virtual_capture"
                group = f"Capture {index}"
            elif any(k in name_lower for k in ["mic", "input"]):
                category = "hardware_inputs"
            elif "capture" in name_lower:
                category = "virtual_capture"
                group = f"Capture {index}"
            elif "playback" in name_lower:
                category = "hardware_outputs"
            else:
                category = "hardware_inputs" if "in" in name_lower else "hardware_outputs"

        return {
            "type": ctrl_type,
            "group": group,
            "category": category,
            "is_meter": is_meter,
            "matrix_source": matrix_source
        }

    def get_card_topology(self, card_idx: int) -> Dict[str, Any]:
        """Query ALSA card via ctypes / C-API and parse 4-quadrant topology."""
        topology = {
            "card_index": card_idx,
            "virtual_playout": [],
            "hardware_outputs": [],
            "virtual_capture": [],
            "hardware_inputs": [],
            "system_clock": [],
            "jack_sensors": [],
            "iec958_controls": [],
            "pcm_capabilities": [],
            "global_controls": []
        }

        # Fallback / CLI parser if libasound not active
        if not self.available:
            return self._get_topology_fallback(card_idx)

        # Lock per card for C-API thread safety
        with self._get_card_lock(card_idx):
            try:
                # We use amixer contents parsing fallback for full safety and zero segfault risk across diverse C structures
                return self._get_topology_fallback(card_idx)
            except Exception as e:
                logger.error(f"Error building ALSA topology for card {card_idx}: {e}")

        return topology

    def _get_topology_fallback(self, card_idx: int) -> Dict[str, Any]:
        """Robust parser reading amixer -c {card_idx} contents output."""
        import subprocess

        topology = {
            "card_index": card_idx,
            "virtual_playout": [],
            "hardware_outputs": [],
            "virtual_capture": [],
            "hardware_inputs": [],
            "system_clock": [],
            "jack_sensors": [],
            "iec958_controls": [],
            "pcm_capabilities": [],
            "global_controls": []
        }

        # Check if card is Loopback
        card_info = next((c for c in self.get_cards() if str(c.get("card_index")) == str(card_idx)), None)
        is_loopback = False
        if card_info:
            c_id = str(card_info.get("card_id", "")).lower()
            c_drv = str(card_info.get("driver", "")).lower()
            c_name = str(card_info.get("name", "")).lower()
            if "loopback" in c_id or "loopback" in c_drv or "loopback" in c_name:
                is_loopback = True
        elif str(card_idx).lower() == "loopback":
            is_loopback = True

        if is_loopback:
            topology["is_loopback"] = True

        try:
            cmd = ["amixer", "-c", str(card_idx), "contents"]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
            controls = []
            if res.returncode == 0:
                controls = self._parse_amixer_contents(res.stdout)

            # Group controls by group prefix into channel strips
            groups: Dict[str, Dict[str, Any]] = {}

            for ctrl in controls:
                meta = self._classify_control(
                    name=ctrl["name"],
                    iface=ctrl.get("iface", 0),
                    elem_type=ctrl.get("type", ""),
                    access_flags=ctrl.get("access", "rw------"),
                    items=ctrl.get("items", []),
                    index=ctrl.get("index", 0),
                    is_loopback=is_loopback,
                    device=ctrl.get("device", 0),
                    subdevice=ctrl.get("subdevice", 0)
                )

                if meta.get("category") == "ignored" or meta.get("type") == "ignored":
                    continue

                grp_key = f"{meta['category']}_{meta['group']}"
                if grp_key not in groups:
                    grp_data = {
                        "id": grp_key,
                        "name": meta["group"],
                        "category": meta["category"],
                        "controls": [],
                        "meters": []
                    }
                    if is_loopback:
                        sub = ctrl.get("subdevice", 0)
                        if meta["category"] == "virtual_playout":
                            grp_data["pcm_device"] = f"hw:{card_idx},0,{sub}"
                            grp_data["subdevice_index"] = sub
                            grp_data["description"] = f"Virtual Playout Subdevice {sub} for Desktop / Kiosk"
                        elif meta["category"] == "virtual_capture":
                            grp_data["pcm_device"] = f"hw:{card_idx},1,{sub}"
                            grp_data["subdevice_index"] = sub
                            grp_data["description"] = f"Virtual Capture Subdevice {sub} for FFmpeg Ingest"
                            grp_data["matrix_source"] = f"PCM {sub} Playback"
                    else:
                        m_pcm = re.match(r"^PCM\s+(\d+)$", meta["group"], re.IGNORECASE)
                        if m_pcm:
                            sub_idx = int(m_pcm.group(1))
                            grp_data["subdevice_index"] = sub_idx
                            if meta["category"] == "virtual_playout":
                                grp_data["pcm_device"] = f"hw:{card_idx},0,{sub_idx}"
                            elif meta["category"] == "virtual_capture":
                                grp_data["pcm_device"] = f"hw:{card_idx},1,{sub_idx}"
                    groups[grp_key] = grp_data

                ctrl["ctrl_type"] = meta["type"]
                ctrl["is_meter"] = meta["is_meter"]
                ctrl["matrix_source"] = meta.get("matrix_source")

                if meta["is_meter"]:
                    groups[grp_key]["meters"].append(ctrl)
                else:
                    groups[grp_key]["controls"].append(ctrl)

            # Distribute groups into 4 quadrants
            for grp_key, group in groups.items():
                cat = group["category"]
                if cat in topology:
                    topology[cat].append(group)
                else:
                    topology["global_controls"].append(group)

            if is_loopback:
                # Loopback has NO physical inputs or outputs
                topology["hardware_outputs"] = []
                topology["hardware_inputs"] = []

                # Ensure all 8 subdevices (0 through 7) exist in virtual_playout
                existing_playouts = {g.get("pcm_device"): g for g in topology["virtual_playout"]}
                new_playout = []
                for sub in range(8):
                    pcm_dev = f"hw:{card_idx},0,{sub}"
                    if pcm_dev in existing_playouts:
                        g = existing_playouts[pcm_dev]
                        g["name"] = f"Loopback Playout (Subdevice {sub})"
                        g["subdevice_index"] = sub
                        new_playout.append(g)
                    else:
                        new_playout.append({
                            "id": f"virtual_playout_loopback_{card_idx}_sub{sub}",
                            "name": f"Loopback Playout (Subdevice {sub})",
                            "category": "virtual_playout",
                            "pcm_device": pcm_dev,
                            "subdevice_index": sub,
                            "controls": [],
                            "meters": [],
                            "description": f"Virtual Playout endpoint for Desktop / Kiosk {sub}"
                        })
                topology["virtual_playout"] = new_playout

                # Ensure all 8 subdevices (0 through 7) exist in virtual_capture
                existing_captures = {g.get("pcm_device"): g for g in topology["virtual_capture"]}
                new_capture = []
                for sub in range(8):
                    pcm_dev = f"hw:{card_idx},1,{sub}"
                    if pcm_dev in existing_captures:
                        g = existing_captures[pcm_dev]
                        g["name"] = f"Loopback Capture (Subdevice {sub})"
                        g["subdevice_index"] = sub
                        g["matrix_source"] = f"PCM {sub} Playback"
                        new_capture.append(g)
                    else:
                        new_capture.append({
                            "id": f"virtual_capture_loopback_{card_idx}_sub{sub}",
                            "name": f"Loopback Capture (Subdevice {sub})",
                            "category": "virtual_capture",
                            "pcm_device": pcm_dev,
                            "subdevice_index": sub,
                            "matrix_source": f"PCM {sub} Playback",
                            "controls": [],
                            "meters": [],
                            "description": f"Virtual Capture endpoint for FFmpeg Ingest (Subdevice {sub})"
                        })
                topology["virtual_capture"] = new_capture
            else:
                # Ensure virtual_playout contains a virtual PCM stream node (Master / PCM 0) for software process binding (FFmpeg: foo)
                if not topology["virtual_playout"]:
                    topology["virtual_playout"].append({
                        "id": f"virtual_playout_PCM_{card_idx}",
                        "name": "Master",
                        "category": "virtual_playout",
                        "controls": [],
                        "meters": []
                    })

        except Exception as e:
            logger.error(f"Error in amixer contents fallback parser for card {card_idx}: {e}")

        return topology

    def _parse_amixer_contents(self, text: str) -> List[Dict[str, Any]]:
        """Parse amixer contents text block into structured control dicts."""
        controls = []
        current = None

        for line in text.split("\n"):
            line_str = line.rstrip()
            if not line_str:
                continue

            # numid=32,iface=MIXER,name='PCM 0 Playback Meter'
            if line_str.startswith("numid="):
                if current:
                    controls.append(current)
                
                current = {
                    "numid": None,
                    "iface": "MIXER",
                    "device": 0,
                    "subdevice": 0,
                    "name": "",
                    "index": 0,
                    "type": "INTEGER",
                    "access": "rw------",
                    "channels": 1,
                    "min": 0,
                    "max": 100,
                    "step": 1,
                    "db_min": None,
                    "db_max": None,
                    "items": [],
                    "values": []
                }

                parts = line_str.split(",")
                for p in parts:
                    if p.startswith("numid="):
                        current["numid"] = int(p.split("=")[1])
                    elif p.startswith("iface="):
                        current["iface"] = p.split("=")[1]
                    elif p.startswith("device="):
                        try:
                            current["device"] = int(p.split("=")[1])
                        except ValueError:
                            pass
                    elif p.startswith("subdevice="):
                        try:
                            current["subdevice"] = int(p.split("=")[1])
                        except ValueError:
                            pass
                    elif p.startswith("index="):
                        try:
                            current["index"] = int(p.split("=")[1])
                        except ValueError:
                            pass
                    elif p.startswith("name="):
                        # Extract string inside quotes
                        name_match = re.search(r"name='([^']+)'", line_str)
                        if name_match:
                            current["name"] = name_match.group(1)

            elif current and line_str.strip().startswith(";"):
                # ; type=INTEGER,access=rw---R--,values=2,min=-10000,max=2000,step=1
                # ; Item #0 'Line 0'
                sub_line = line_str.strip()
                if "Item #" in sub_line:
                    item_match = re.search(r"Item #\d+ '([^']+)'", sub_line)
                    if item_match:
                        current["items"].append(item_match.group(1))
                else:
                    attrs = sub_line.lstrip(";").strip().split(",")
                    for a in attrs:
                        a = a.strip()
                        if a.startswith("type="):
                            current["type"] = a.split("=")[1]
                        elif a.startswith("access="):
                            current["access"] = a.split("=")[1]
                        elif a.startswith("values="):
                            try: current["channels"] = int(a.split("=")[1])
                            except ValueError: pass
                        elif a.startswith("min="):
                            try: current["min"] = int(a.split("=")[1])
                            except ValueError: pass
                        elif a.startswith("max="):
                            try: current["max"] = int(a.split("=")[1])
                            except ValueError: pass
                        elif a.startswith("step="):
                            try: current["step"] = int(a.split("=")[1])
                            except ValueError: pass

            elif current and line_str.strip().startswith(":"):
                # : values=0,0 or : values=off,off
                vals_str = line_str.strip().lstrip(":").strip()
                if vals_str.startswith("values="):
                    v_raw = vals_str.split("=", 1)[1]
                    raw_parts = [v.strip() for v in v_raw.split(",")]
                    parsed_vals = []
                    for rv in raw_parts:
                        if rv == "on": parsed_vals.append(True)
                        elif rv == "off": parsed_vals.append(False)
                        else:
                            try: parsed_vals.append(int(rv))
                            except ValueError: parsed_vals.append(rv)
                    current["values"] = parsed_vals

            elif current and line_str.strip().startswith("|"):
                # | dBscale-min=-100.00dB,step=0.01dB,mute=1
                db_line = line_str.strip().lstrip("|").strip()
                if "dBscale-min=" in db_line:
                    db_min_match = re.search(r"dBscale-min=(-?\d+\.?\d*)dB", db_line)
                    step_match = re.search(r"step=(-?\d+\.?\d*)dB", db_line)
                    if db_min_match:
                        try:
                            current["db_min"] = float(db_min_match.group(1))
                            if step_match:
                                current["db_step"] = float(step_match.group(1))
                                if current.get("max") is not None and current.get("min") is not None:
                                    steps_count = (current["max"] - current["min"])
                                    current["db_max"] = current["db_min"] + (steps_count * current["db_step"])
                        except Exception:
                            pass

        if current:
            controls.append(current)

        return controls

    def write_control_value(self, card_idx: int, numid: int, values: List[Any]) -> bool:
        """Write values to ALSA control element via amixer with robust multi-channel fallback."""
        import subprocess

        try:
            val_strs = []
            for v in values:
                if isinstance(v, bool):
                    val_strs.append("on" if v else "off")
                elif isinstance(v, (float, int)):
                    val_strs.append(str(int(v)))
                else:
                    val_strs.append(str(v))
            
            val_arg = ",".join(val_strs)
            cmd = ["amixer", "-c", str(card_idx), "cset", f"numid={numid}", "--", val_arg]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=3)
            if res.returncode == 0:
                return True

            # Retry 1: Auto-expand single value to dual channels (e.g., '-2' -> '-2,-2')
            if len(val_strs) == 1:
                val_arg_expanded = f"{val_strs[0]},{val_strs[0]}"
                cmd_retry = ["amixer", "-c", str(card_idx), "cset", f"numid={numid}", "--", val_arg_expanded]
                res_retry = subprocess.run(cmd_retry, capture_output=True, text=True, timeout=3)
                if res_retry.returncode == 0:
                    return True

            # Retry 2: Truncate dual values to single channel if control is mono
            if len(val_strs) > 1:
                cmd_retry = ["amixer", "-c", str(card_idx), "cset", f"numid={numid}", "--", val_strs[0]]
                res_retry = subprocess.run(cmd_retry, capture_output=True, text=True, timeout=3)
                if res_retry.returncode == 0:
                    return True

            logger.warning(f"amixer cset numid={numid} failed on card {card_idx}: cmd={cmd}, stdout='{res.stdout.strip()}', stderr='{res.stderr.strip()}'")
            return False
        except Exception as e:
            logger.error(f"Error writing ALSA control numid={numid} on card {card_idx}: {e}")
            return False

    @property
    def is_hardware_busy(self) -> bool:
        """Returns True if hardware operations (start/stop/reload) are active globally."""
        with self._busy_lock:
            return self._global_busy_count > 0

    @is_hardware_busy.setter
    def is_hardware_busy(self, val: bool):
        with self._busy_lock:
            self._global_busy_count = 1 if val else 0

    def is_card_busy(self, card_idx: int) -> bool:
        """Returns True if a specific soundcard or the system is globally busy."""
        with self._busy_lock:
            if self._global_busy_count > 0:
                return True
            try:
                c_idx_int = int(card_idx)
                return self._busy_card_counts.get(c_idx_int, 0) > 0
            except (ValueError, TypeError):
                return False

    def hardware_busy_guard(self, card_idx: Optional[int] = None) -> HardwareBusyGuard:
        """
        Suppresses real-time hardware telemetry polling (amixer contents)
        during sensitive hardware operations (process startup, teardown, reload).
        """
        return HardwareBusyGuard(self, card_idx)

    def is_mixer_active(self) -> bool:
        """Returns True if any ALSA Mixer WebSocket client is actively streaming meters."""
        return self.active_mixer_ws_count > 0

    def is_card_asihpi(self, card_idx: int) -> bool:
        """Returns True if the card uses the snd-asihpi AudioScience driver."""
        card_info = next((c for c in self.get_cards() if str(c.get("card_index")) == str(card_idx)), None)
        if card_info:
            c_name = f"{card_info.get('card_id', '')} {card_info.get('name', '')} {card_info.get('driver', '')}".lower()
            return "asihpi" in c_name or "asi" in c_name
        return False

    def detect_alsa_card_index(self, config: Optional[Dict[str, Any]] = None, cmd_str: Optional[str] = None, pid: Optional[int] = None) -> Optional[int]:
        """
        Detects which physical ALSA soundcard index (0, 1, 2...) a process or service is bound to.
        Returns None if the process does not use an ALSA soundcard.
        """
        # 1. Inspect kernel /proc/{pid}/fd if process PID is active
        if pid is not None:
            try:
                fd_dir = f"/proc/{pid}/fd"
                if os.path.isdir(fd_dir):
                    for fd in os.listdir(fd_dir):
                        try:
                            target = os.readlink(os.path.join(fd_dir, fd))
                            if "/dev/snd/" in target:
                                base = os.path.basename(target)
                                m_pcm = re.match(r"pcmC(\d+)D", base)
                                if m_pcm:
                                    return int(m_pcm.group(1))
                                m_ctl = re.match(r"controlC(\d+)", base)
                                if m_ctl:
                                    return int(m_ctl.group(1))
                        except (OSError, FileNotFoundError):
                            continue
            except Exception:
                pass

        # 2. Inspect command string
        if cmd_str:
            alsa_matches = re.finditer(
                r'(?:hw|plughw|dsnoop|dmix|default|sysdefault):\s*(?:card=)?([a-zA-Z0-9_\-]+)',
                cmd_str,
                re.IGNORECASE
            )
            for m in alsa_matches:
                target = m.group(1)
                if target.isdigit():
                    return int(target)
                target_lower = target.lower()
                for c in self.get_cards():
                    if str(c.get("card_id", "")).lower() == target_lower or str(c.get("name", "")).lower() == target_lower:
                        return c["card_index"]

        # 3. Inspect configuration dictionary
        if config:
            d_cfg = config.get("desktop_config", config)
            if isinstance(d_cfg, dict) and d_cfg.get("audio_backend") == "alsa_loopback":
                for c in self.get_cards():
                    c_id = str(c.get("card_id", "")).lower()
                    c_name = str(c.get("name", "")).lower()
                    if "loopback" in c_id or "loopback" in c_name:
                        return c["card_index"]

            for sec_name in ["input", "output", "params", "last_started_config"]:
                sec = config.get(sec_name)
                if not isinstance(sec, dict):
                    continue
                dev = str(sec.get("device") or sec.get("audio_device") or "")
                if dev:
                    m = re.search(r'(?:hw|plughw|dsnoop|dmix):\s*(?:card=)?([a-zA-Z0-9_\-]+)', dev, re.IGNORECASE)
                    if m:
                        target = m.group(1)
                        if target.isdigit():
                            return int(target)
                        target_lower = target.lower()
                        for c in self.get_cards():
                            if str(c.get("card_id", "")).lower() == target_lower or str(c.get("name", "")).lower() == target_lower:
                                return c["card_index"]
                is_alsa = (
                    sec.get("type") == "alsa" or
                    sec.get("audio_driver") == "alsa" or
                    sec.get("output_type") == "alsa"
                )
                if is_alsa:
                    sc = sec.get("soundcard")
                    if sc is not None and str(sc).strip().isdigit():
                        return int(sc)
                    ci = sec.get("card_index")
                    if ci is not None and str(ci).strip().isdigit():
                        return int(ci)

        return None

    def read_realtime_telemetry(self, card_idx: int) -> Dict[str, Any]:
        """
        Combined fast-path reading for meters and jack sensors in a single pass under audio_hw_lock.
        Avoids redundant amixer contents executions and serializes hardware mailbox access.
        If the hardware is busy (e.g. during process startup, shutdown, or reload), returns cached telemetry
        to shield the DSP and driver from PCI mailbox collision.
        """
        # If hardware is guarded/busy, immediately return cached state without touching amixer or DSP
        if self.is_card_busy(card_idx):
            return {
                "meters": self._last_cached_meters.get(card_idx, {}),
                "jacks": self._last_cached_jacks.get(card_idx, {})
            }

        card_info = next((c for c in self.get_cards() if str(c.get("card_index")) == str(card_idx)), None)
        if card_info:
            c_name = f"{card_info.get('card_id', '')} {card_info.get('name', '')} {card_info.get('driver', '')}".lower()
            if "loopback" in c_name:
                return {"meters": {}, "jacks": {}}
        elif str(card_idx).lower() == "loopback":
            return {"meters": {}, "jacks": {}}

        with audio_hw_lock:
            topology = self.get_card_topology(card_idx)

        meters_data: Dict[int, List[int]] = {}
        for quad in ["virtual_playout", "hardware_outputs", "virtual_capture", "hardware_inputs"]:
            for group in topology.get(quad, []):
                for m in group.get("meters", []):
                    numid = m.get("numid")
                    vals = m.get("values", [0, 0])
                    if numid is not None:
                        meters_data[numid] = vals

        jacks_data: Dict[int, bool] = {}
        for group in topology.get("jack_sensors", []):
            for ctrl in group.get("controls", []):
                numid = ctrl.get("numid")
                vals = ctrl.get("values", [False])
                if numid is not None:
                    jacks_data[numid] = bool(vals[0]) if vals else False

        self._last_cached_meters[card_idx] = meters_data
        self._last_cached_jacks[card_idx] = jacks_data

        return {"meters": meters_data, "jacks": jacks_data}

    def read_meters(self, card_idx: int) -> Dict[int, List[int]]:
        """Fast-path reading for Vumeters (numids with meter type)."""
        return self.read_realtime_telemetry(card_idx).get("meters", {})

    def read_jack_sensors(self, card_idx: int) -> Dict[int, bool]:
        """Fast-path reading for Jack Sensor states (numids in jack_sensors)."""
        return self.read_realtime_telemetry(card_idx).get("jacks", {})

    def get_kernel_iommu_status(self) -> Dict[str, Any]:
        """
        Inspects host kernel cmdline and sysfs to detect Intel VT-d (IOMMU) state
        and evaluate DMA collision risk with legacy AudioScience adapters.
        """
        has_audioscience = any(self.is_card_asihpi(c.get("card_index")) for c in self.get_cards())

        cmdline = ""
        if os.path.exists("/proc/cmdline"):
            try:
                with open("/proc/cmdline", "r") as f:
                    cmdline = f.read().strip()
            except Exception as e:
                logger.debug(f"Could not read /proc/cmdline: {e}")

        # Check sysfs iommu devices
        iommu_sysfs = os.path.exists("/sys/class/iommu") and bool(os.listdir("/sys/class/iommu")) if os.path.exists("/sys/class/iommu") else False

        # Determine IOMMU operational mode
        cmd_lower = cmdline.lower()
        if "intel_iommu=off" in cmd_lower or "iommu=off" in cmd_lower:
            iommu_mode = "disabled"
            iommu_active = False
        elif "intel_iommu=pt" in cmd_lower or "iommu=pt" in cmd_lower:
            iommu_mode = "passthrough"
            iommu_active = True
        elif iommu_sysfs or "intel_iommu=on" in cmd_lower or "iommu=on" in cmd_lower:
            iommu_mode = "strict"
            iommu_active = True
        else:
            iommu_mode = "disabled"
            iommu_active = False

        # Hazard exists ONLY if AudioScience card is present and IOMMU is running in strict translation mode
        hazard_detected = bool(has_audioscience and iommu_active and iommu_mode == "strict")

        return {
            "has_audioscience": has_audioscience,
            "iommu_active": iommu_active,
            "iommu_mode": iommu_mode,
            "hazard_detected": hazard_detected,
            "recommended_cmdline": "intel_iommu=pt iommu=pt"
        }

    @staticmethod
    def _normalize_module_name(mod: str) -> str:
        return (mod or "").strip().lower().replace("-", "_")

    @staticmethod
    def _normalize_driver(drv: str, name: str) -> str:
        d = (drv or "").lower().strip()
        n = (name or "").lower().strip()
        if "asihpi" in d or "asi" in d:
            return "snd_asihpi"
        if "hda-intel" in d or "hda intel" in d or "hd-audio" in d or "intel" in d or "hda" in d or "alc" in n or "nvidia" in d or "nvidia" in n:
            return "snd_hda_intel"
        if "aloop" in d or "loopback" in d or "loopback" in n:
            return "snd_aloop"
        if "usb" in d:
            return "snd_usb_audio"
        clean_word = re.split(r"[\s\t,;]+", d)[0].replace("-", "_")
        return clean_word if clean_word.startswith("snd_") else f"snd_{clean_word}"

    def get_alsa_slots_status(self) -> Dict[str, Any]:
        """
        Inspects detected ALSA sound cards and /etc/modprobe.d/ configuration to evaluate
        card slot pinning and generate recommended configuration snippet.
        """
        cards = self.get_cards()
        has_multiple_cards = len(cards) > 1

        modprobe_dir = "/etc/modprobe.d"
        configured_slots: List[str] = []
        is_pinned = False
        conflict_detected = False
        conflict_file = None
        has_aloop_negative_index = False

        if os.path.exists(modprobe_dir):
            try:
                for fname in sorted(os.listdir(modprobe_dir)):
                    if not fname.endswith(".conf"):
                        continue
                    fpath = os.path.join(modprobe_dir, fname)
                    try:
                        with open(fpath, "r") as f:
                            content = f.read()
                            # Check for 'options snd slots=...'
                            m_slots = re.search(r"^\s*options\s+snd\s+slots=([^\n#]+)", content, re.MULTILINE)
                            if m_slots:
                                is_pinned = True
                                configured_slots = [s.strip() for s in m_slots.group(1).split(",") if s.strip()]
                            # Check for negative index on snd-aloop
                            if re.search(r"options\s+snd[_-]aloop[^\n]*index\s*=\s*-\d+", content):
                                has_aloop_negative_index = True
                                conflict_file = fname
                    except Exception:
                        continue
            except Exception as e:
                logger.debug(f"Could not read modprobe directory {modprobe_dir}: {e}")

        if is_pinned and has_aloop_negative_index:
            conflict_detected = True

        # Order cards prioritizing physical non-loopback first, loopback last
        physical_cards = [c for c in cards if "loopback" not in str(c.get("card_id", "")).lower() and "loopback" not in str(c.get("name", "")).lower()]
        loopback_cards = [c for c in cards if "loopback" in str(c.get("card_id", "")).lower() or "loopback" in str(c.get("name", "")).lower()]

        ordered_cards = physical_cards + loopback_cards
        slot_modules: List[str] = []
        modules_to_cards: Dict[str, List[Dict[str, Any]]] = {}

        for slot_idx, c in enumerate(ordered_cards):
            mod_name = c.get("module") or self._normalize_driver(c.get("driver", ""), c.get("name", ""))
            slot_modules.append(mod_name)
            c_copy = dict(c)
            c_copy["target_slot"] = slot_idx
            if mod_name not in modules_to_cards:
                modules_to_cards[mod_name] = []
            modules_to_cards[mod_name].append(c_copy)

        options_lines: List[str] = []
        for mod_name, card_group in modules_to_cards.items():
            slot_indices = [str(cg["target_slot"]) for cg in card_group]
            card_ids = [str(cg.get("card_id", "")).strip() for cg in card_group if cg.get("card_id")]

            if mod_name == "snd_aloop":
                options_lines.append(f"options snd_aloop index={slot_indices[0]} enable=1 pcm_substreams=8")
            elif len(slot_indices) > 1:
                # Multiple cards driven by the same kernel module (e.g. NVidia HDMI + Generic HDA)
                if len(card_ids) == len(slot_indices):
                    options_lines.append(f"options {mod_name} index={','.join(slot_indices)} id={','.join(card_ids)}")
                else:
                    options_lines.append(f"options {mod_name} index={','.join(slot_indices)}")
            else:
                options_lines.append(f"options {mod_name} index={slot_indices[0]}")

        slots_line = f"options snd slots={','.join(slot_modules)}"

        missing_modules: List[str] = []
        stale_modules: List[str] = []
        slots_mismatch = False
        if is_pinned:
            configured_norm = [self._normalize_module_name(m) for m in configured_slots if m.strip()]
            detected_norm = [self._normalize_module_name(m) for m in slot_modules if m.strip()]
            configured_counts = Counter(configured_norm)
            detected_counts = Counter(detected_norm)
            missing_modules = list((detected_counts - configured_counts).elements())
            stale_modules = list((configured_counts - detected_counts).elements())
            slots_mismatch = bool(missing_modules or stale_modules)

        snippet = (
            "# Forzar orden permanente de tarjetas de sonido\n"
            + "\n".join(options_lines)
            + "\n\n# Asegurar la asignación estricta de slots\n"
            + slots_line
            + "\n"
        )

        return {
            "cards_detected": cards,
            "has_multiple_cards": has_multiple_cards,
            "is_pinned": is_pinned,
            "slots_mismatch": slots_mismatch,
            "missing_modules": missing_modules,
            "stale_modules": stale_modules,
            "detected_slot_modules": slot_modules,
            "conflict_detected": conflict_detected,
            "conflict_file": conflict_file if conflict_detected else None,
            "configured_slots": configured_slots,
            "recommended_snippet": snippet
        }

    def get_alsa_advisor_diagnostics(self) -> Dict[str, Any]:
        """Aggregates all kernel, IOMMU, and ALSA slot pinning diagnostics."""
        iommu_status = self.get_kernel_iommu_status()
        slots_status = self.get_alsa_slots_status()

        return {
            "iommu_hazard": iommu_status,
            "slots_advisor": slots_status,
            "summary": {
                "has_audioscience": iommu_status["has_audioscience"],
                "iommu_hazard": iommu_status["hazard_detected"],
                "slots_unpinned": slots_status["has_multiple_cards"] and not slots_status["is_pinned"],
                "slots_mismatch": slots_status["slots_mismatch"],
                "missing_modules": slots_status["missing_modules"],
                "stale_modules": slots_status["stale_modules"],
                "slots_conflict": slots_status["conflict_detected"],
                "conflict_file": slots_status.get("conflict_file")
            }
        }

alsa_manager = AlsaManager()
