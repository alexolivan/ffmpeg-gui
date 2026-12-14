import os
import configparser
import socket
from typing import Dict, List, Optional, Set, Tuple
from fastapi import HTTPException
from sqlalchemy.orm import Session
from database.models import Service

def get_gui_reserved_ports() -> Set[int]:
    gui_ports = {int(os.environ.get("ACTIVE_PORT", 8000))}
    config_path = os.environ.get("CONFIG_FILE_PATH")
    if config_path and os.path.exists(config_path):
        try:
            config = configparser.ConfigParser()
            config.read(config_path)
            if "server" in config and "port" in config["server"]:
                gui_ports.add(int(config["server"]["port"]))
        except Exception:
            pass
    return gui_ports

def extract_ports_from_service(
    service_id: Optional[int],
    service_name: str,
    service_type: str,
    config: Optional[dict],
    input_config: Optional[dict],
    output_config: Optional[dict]
) -> List[Tuple[int, str, str, Optional[int], str]]:
    """
    Extracts all active listening ports from a service configuration.
    Returns tuples of (port_number, port_label, service_name, service_id, protocol).
    Protocol is 'tcp' or 'udp'.
    """
    ports = []
    cfg = config or {}
    s_type = service_type or "ffmpeg_stream"

    if s_type == "mediamtx_hub":
        mtx = cfg.get("mediamtx_config", cfg)
        if mtx.get("rtmp_enabled", True) and mtx.get("rtmp_port"):
            try: ports.append((int(mtx["rtmp_port"]), "RTMP", service_name, service_id, "tcp"))
            except (ValueError, TypeError): pass

        if mtx.get("rtmps_enabled", False):
            if mtx.get("rtmps_port"):
                try: ports.append((int(mtx["rtmps_port"]), "RTMPS", service_name, service_id, "tcp"))
                except (ValueError, TypeError): pass
            else:
                ports.append((1936, "RTMPS (Default)", service_name, service_id, "tcp"))
        elif mtx.get("rtmps_port") and mtx.get("rtmps_enabled") is not False:
            try: ports.append((int(mtx["rtmps_port"]), "RTMPS", service_name, service_id, "tcp"))
            except (ValueError, TypeError): pass

        if mtx.get("rtsp_enabled", True):
            if mtx.get("rtsp_port"):
                try: ports.append((int(mtx["rtsp_port"]), "RTSP", service_name, service_id, "tcp"))
                except (ValueError, TypeError): pass
            if mtx.get("rtp_port"):
                try: ports.append((int(mtx["rtp_port"]), "RTP (RTSP UDP)", service_name, service_id, "udp"))
                except (ValueError, TypeError): pass
            else:
                ports.append((8000, "RTP (RTSP UDP Default)", service_name, service_id, "udp"))
            if mtx.get("rtcp_port"):
                try: ports.append((int(mtx["rtcp_port"]), "RTCP (RTSP UDP)", service_name, service_id, "udp"))
                except (ValueError, TypeError): pass
            else:
                ports.append((8001, "RTCP (RTSP UDP Default)", service_name, service_id, "udp"))

        if mtx.get("rtsps_enabled", False):
            if mtx.get("rtsps_port"):
                try: ports.append((int(mtx["rtsps_port"]), "RTSPS", service_name, service_id, "tcp"))
                except (ValueError, TypeError): pass
            else:
                ports.append((8322, "RTSPS (Default)", service_name, service_id, "tcp"))
        elif mtx.get("rtsps_port") and mtx.get("rtsps_enabled") is not False:
            try: ports.append((int(mtx["rtsps_port"]), "RTSPS", service_name, service_id, "tcp"))
            except (ValueError, TypeError): pass

        if mtx.get("hls_enabled", True) and mtx.get("hls_port"):
            try: ports.append((int(mtx["hls_port"]), "HLS", service_name, service_id, "tcp"))
            except (ValueError, TypeError): pass

        if mtx.get("webrtc_enabled", False):
            if mtx.get("webrtc_port"):
                try: ports.append((int(mtx["webrtc_port"]), "WebRTC Signaling (HTTP/WHEP)", service_name, service_id, "tcp"))
                except (ValueError, TypeError): pass
            else:
                ports.append((8889, "WebRTC Signaling (HTTP Default)", service_name, service_id, "tcp"))

            if mtx.get("webrtc_udp_port"):
                try: ports.append((int(mtx["webrtc_udp_port"]), "WebRTC Media (UDP ICE)", service_name, service_id, "udp"))
                except (ValueError, TypeError): pass
            else:
                ports.append((8189, "WebRTC Media (UDP ICE Default)", service_name, service_id, "udp"))

        if mtx.get("srt_enabled", False) and mtx.get("srt_port"):
            try: ports.append((int(mtx["srt_port"]), "SRT", service_name, service_id, "udp"))
            except (ValueError, TypeError): pass

        if mtx.get("api_enabled", True):
            api_p = mtx.get("api_port", 9997)
            try: ports.append((int(api_p), "MediaMTX Control API", service_name, service_id, "tcp"))
            except (ValueError, TypeError): pass

    elif s_type == "icecast_server":
        ice = cfg.get("icecast_config", cfg)
        try:
            from core.icecast_helpers import get_effective_icecast_sockets, normalize_listen_sockets
        except ImportError:
            from backend.core.icecast_helpers import get_effective_icecast_sockets, normalize_listen_sockets

        explicit_socks = normalize_listen_sockets(ice.get("listen_sockets"))
        if explicit_socks:
            for s in explicit_socks:
                label = f"Icecast {'HTTPS/TLS' if s['ssl'] else 'HTTP'} ({s['bind_address']})"
                ports.append((s["port"], label, service_name, service_id, "tcp"))
        else:
            if ice.get("http_enabled", True) and ice.get("port"):
                try: ports.append((int(ice["port"]), "Icecast HTTP", service_name, service_id, "tcp"))
                except (ValueError, TypeError): pass
            elif ice.get("port") and ice.get("http_enabled") is not False:
                try: ports.append((int(ice["port"]), "Icecast HTTP", service_name, service_id, "tcp"))
                except (ValueError, TypeError): pass

            if ice.get("ssl_enabled", False):
                if ice.get("ssl_port"):
                    try: ports.append((int(ice["ssl_port"]), "Icecast HTTPS/TLS", service_name, service_id, "tcp"))
                    except (ValueError, TypeError): pass
                else:
                    ports.append((7443, "Icecast HTTPS/TLS (Default)", service_name, service_id, "tcp"))
            elif ice.get("ssl_port") and ice.get("ssl_enabled") is not False:
                try: ports.append((int(ice["ssl_port"]), "Icecast HTTPS/TLS", service_name, service_id, "tcp"))
                except (ValueError, TypeError): pass

    elif s_type == "ffmpeg_stream":
        # Check inputs that ACTUALLY bind a local listening port:
        # - SRT in listener mode (binds local UDP socket)
        # - UDP / RTP inputs (binds local UDP socket to receive datagrams)
        # - TCP in listener mode (binds local TCP socket)
        # Client protocols (HTTP, HTTPS, HTTP_AUDIO, RTMP, RTSP, HLS, ALSA, DeckLink, NDI, File, etc.)
        # connect outwards to an external or local server; they NEVER bind a listening port!
        inputs = []
        if isinstance(input_config, dict):
            for k in ["input1", "input2"]:
                if k in input_config and isinstance(input_config[k], dict):
                    inputs.append(input_config[k])
            if not inputs and "type" in input_config:
                inputs.append(input_config)

        for inp in inputs:
            mode = str(inp.get("mode", "")).lower()
            inp_type = str(inp.get("type", "")).lower()
            port = inp.get("port")
            if port:
                try:
                    p_num = int(port)
                    if inp_type == "srt" and not inp.get("is_mediamtx") and mode not in ["caller"]:
                        ports.append((p_num, "FFmpeg In Listener (SRT)", service_name, service_id, "udp"))
                    elif inp_type in ["udp", "rtp"]:
                        ports.append((p_num, f"FFmpeg In ({inp_type.upper()})", service_name, service_id, "udp"))
                    elif inp_type == "tcp" and mode in ["listener", "listen"]:
                        ports.append((p_num, "FFmpeg In Listener (TCP)", service_name, service_id, "tcp"))
                except (ValueError, TypeError):
                    pass

        # Check outputs that ACTUALLY bind a local listening port:
        # - SRT in listener mode (binds local UDP socket)
        # - TCP in listener mode (binds local TCP socket)
        # All other outputs (UDP egress, RTMP push, Icecast push, HLS/file write, WHIP push)
        # push outwards or write to storage; they NEVER bind a listening port!
        outputs = []
        if isinstance(output_config, list):
            outputs.extend(output_config)
        elif isinstance(output_config, dict):
            outputs.append(output_config)

        for out in outputs:
            if isinstance(out, dict) and out.get("port"):
                out_type = str(out.get("type", "")).lower()
                mode = str(out.get("mode", "")).lower()
                try:
                    p_num = int(out["port"])
                    if out_type == "srt" and not out.get("is_mediamtx") and mode in ["listener", "listen"]:
                        ports.append((p_num, "FFmpeg Out Listener (SRT)", service_name, service_id, "udp"))
                    elif out_type == "tcp" and mode in ["listener", "listen"]:
                        ports.append((p_num, "FFmpeg Out Listener (TCP)", service_name, service_id, "tcp"))
                except (ValueError, TypeError):
                    pass

    elif s_type == "desktop":
        desk = cfg.get("desktop_config", cfg)
        vnc_p = desk.get("vnc_port")
        disp_num = desk.get("display_num")
        if vnc_p is not None:
            try:
                ports.append((int(vnc_p), "VNC (Desktop)", service_name, service_id, "tcp"))
            except (ValueError, TypeError):
                pass
        elif disp_num is not None:
            try:
                ports.append((5900 + int(disp_num), "VNC (Desktop)", service_name, service_id, "tcp"))
            except (ValueError, TypeError):
                pass
        else:
            ports.append((5999, "VNC (Desktop Default)", service_name, service_id, "tcp"))

    elif s_type == "pipewire_hub":
        pw = cfg.get("pipewire_config", cfg)
        aes67_net = pw.get("aes67_network", {})
        aes67_enabled = bool(aes67_net.get("enabled", False))

        # Check virtual sinks with AES67 Tx enabled
        for vs in pw.get("virtual_sinks", []):
            if vs.get("aes67_enabled", False):
                rtp_p = vs.get("rtp_port")
                if rtp_p:
                    try:
                        p_num = int(rtp_p)
                        sink_name = vs.get("name") or vs.get("id") or "Virtual Sink"
                        m_ip = vs.get("multicast_ip") or ""
                        label = f"PipeWire AES67 Tx ({sink_name}{f' - {m_ip}' if m_ip else ''})"
                        ports.append((p_num, label, service_name, service_id, "udp"))
                    except (ValueError, TypeError):
                        pass

        # Check remote sinks (AoIP Rx)
        for rs in pw.get("remote_sinks", []):
            rtp_p = rs.get("rtp_port") or rs.get("port")
            if rtp_p:
                try:
                    p_num = int(rtp_p)
                    rs_name = rs.get("name") or rs.get("id") or rs.get("stream_name") or "Remote Sink"
                    m_ip = rs.get("multicast_ip") or ""
                    label = f"PipeWire AoIP Rx ({rs_name}{f' - {m_ip}' if m_ip else ''})"
                    ports.append((p_num, label, service_name, service_id, "udp"))
                except (ValueError, TypeError):
                    pass

        # Check SAP announcement & discovery (RFC 2974 on 224.0.0.56:9875 UDP)
        if aes67_enabled:
            ports.append((9875, "PipeWire AES67 SAP Discovery", service_name, service_id, "udp"))

    return ports

def validate_service_port_conflicts(
    db: Session,
    service_id: Optional[int],
    service_name: str,
    service_type: str,
    config: Optional[dict],
    input_config: Optional[dict],
    output_config: Optional[dict]
):
    """
    Validates that no port in the target service collides with:
    1. The GUI web panel port (TCP).
    2. Any port already allocated to another service with the same protocol in SQLite.
    Raises HTTPException(400) on conflict.
    """
    target_ports = extract_ports_from_service(
        service_id=service_id,
        service_name=service_name,
        service_type=service_type,
        config=config,
        input_config=input_config,
        output_config=output_config
    )

    if not target_ports:
        return

    gui_reserved_tcp = get_gui_reserved_ports()
    for port, label, _, _, proto in target_ports:
        if proto in ["tcp", "any"] and port in gui_reserved_tcp:
            raise HTTPException(
                status_code=400,
                detail=f"Port {port}/{proto.upper()} ({label}) is reserved for the ffmpeg-gui web panel."
            )

    # Check internal collisions within the same service payload
    if service_type == "pipewire_hub":
        pw = (config or {}).get("pipewire_config", config or {})
        seen_multicast_streams = {}
        # Sinks with multicast IPs can share ports (e.g. 5004 UDP) if IPs differ, but cannot duplicate (IP, port)
        all_sinks = []
        for vs in pw.get("virtual_sinks", []):
            if vs.get("aes67_enabled", False):
                all_sinks.append((vs, vs.get("name") or vs.get("id") or "Virtual Sink"))
        for rs in pw.get("remote_sinks", []):
            all_sinks.append((rs, rs.get("name") or rs.get("id") or rs.get("stream_name") or "Remote Sink"))

        for s_cfg, s_label in all_sinks:
            m_ip = (s_cfg.get("multicast_ip") or "").strip()
            p = s_cfg.get("rtp_port") or s_cfg.get("port")
            if m_ip and p:
                try:
                    p_int = int(p)
                    stream_key = (m_ip, p_int)
                    if stream_key in seen_multicast_streams:
                        raise HTTPException(
                            status_code=400,
                            detail=f"Internal port/IP collision: Multicast stream {m_ip}:{p_int} is defined multiple times ({seen_multicast_streams[stream_key]} and {s_label})."
                        )
                    seen_multicast_streams[stream_key] = s_label
                except (ValueError, TypeError):
                    pass
    elif service_type == "icecast_server":
        try:
            from core.icecast_helpers import get_effective_icecast_sockets, icecast_sockets_collide
        except ImportError:
            from backend.core.icecast_helpers import get_effective_icecast_sockets, icecast_sockets_collide

        ice = (config or {}).get("icecast_config", config or {})
        eff_socks = get_effective_icecast_sockets(ice, include_default_http=False)
        for i in range(len(eff_socks)):
            for j in range(i + 1, len(eff_socks)):
                if icecast_sockets_collide(eff_socks[i], eff_socks[j]):
                    sa, sb = eff_socks[i], eff_socks[j]
                    la = "Icecast HTTPS/TLS" if sa["ssl"] else "Icecast HTTP"
                    lb = "Icecast HTTPS/TLS" if sb["ssl"] else "Icecast HTTP"
                    raise HTTPException(
                        status_code=400,
                        detail=(
                            f"Port conflict within Icecast configuration: "
                            f"{sa['bind_address']}:{sa['port']} ({la}) collides with "
                            f"{sb['bind_address']}:{sb['port']} ({lb})."
                        )
                    )
    else:
        seen_in_payload = {}
        for port, label, _, _, proto in target_ports:
            key = (port, proto)
            if key in seen_in_payload:
                raise HTTPException(
                    status_code=400,
                    detail=f"Internal port conflict: Port {port}/{proto.upper()} is defined multiple times ({seen_in_payload[key]} and {label})."
                )
            seen_in_payload[key] = label

    # Check against other services in database
    other_services = db.query(Service).filter(Service.id != service_id).all() if service_id else db.query(Service).all()
    
    for other in other_services:
        other_type = getattr(other, "service_type", "ffmpeg_stream")
        if service_type == "icecast_server" and other_type == "icecast_server":
            try:
                from core.icecast_helpers import get_effective_icecast_sockets, icecast_sockets_collide
            except ImportError:
                from backend.core.icecast_helpers import get_effective_icecast_sockets, icecast_sockets_collide
            target_ice = (config or {}).get("icecast_config", config or {})
            other_ice = (other.config or {}).get("icecast_config", other.config or {})
            t_socks = get_effective_icecast_sockets(target_ice, include_default_http=False)
            o_socks = get_effective_icecast_sockets(other_ice, include_default_http=False)
            for ts in t_socks:
                for os_sock in o_socks:
                    if icecast_sockets_collide(ts, os_sock):
                        tlabel = f"Icecast {'HTTPS/TLS' if ts['ssl'] else 'HTTP'} ({ts['bind_address']})"
                        olabel = f"Icecast {'HTTPS/TLS' if os_sock['ssl'] else 'HTTP'} ({os_sock['bind_address']})"
                        raise HTTPException(
                            status_code=400,
                            detail=(
                                f"Port collision: Port {ts['port']}/TCP ({tlabel}) is already in use by "
                                f"service '{other.name}' (ID: {other.id}, {olabel} [TCP])."
                            )
                        )
            continue

        other_ports = extract_ports_from_service(
            service_id=other.id,
            service_name=other.name,
            service_type=other_type,
            config=other.config,
            input_config=other.input_config,
            output_config=other.output_config
        )
        for other_p, other_label, other_name, other_id, other_proto in other_ports:
            for port, label, _, _, proto in target_ports:
                if port == other_p and (proto == other_proto or proto == "any" or other_proto == "any"):
                    # Special handling between two PipeWire hubs:
                    if service_type == "pipewire_hub" and other_type == "pipewire_hub":
                        # 1. SAP 9875 is shared multicast discovery, so it does not collide
                        if port == 9875:
                            continue

                        # 2. Multicast RTP ports on different multicast IPs do not collide
                        other_pw = (other.config or {}).get("pipewire_config", other.config or {})
                        other_sinks = [s for s in other_pw.get("virtual_sinks", []) if s.get("aes67_enabled")] + other_pw.get("remote_sinks", [])
                        target_pw = (config or {}).get("pipewire_config", config or {})
                        target_sinks = [s for s in target_pw.get("virtual_sinks", []) if s.get("aes67_enabled")] + target_pw.get("remote_sinks", [])

                        colliding_stream = None
                        for ts in target_sinks:
                            ts_ip = (ts.get("multicast_ip") or "").strip()
                            ts_p = int(ts.get("rtp_port") or ts.get("port") or 5004)
                            if ts_p == port:
                                for os_sink in other_sinks:
                                    os_ip = (os_sink.get("multicast_ip") or "").strip()
                                    os_p = int(os_sink.get("rtp_port") or os_sink.get("port") or 5004)
                                    if os_p == port and ts_ip and os_ip and ts_ip == os_ip:
                                        colliding_stream = (ts_ip, port, os_sink.get("name") or os_sink.get("id"))
                                        break
                            if colliding_stream:
                                break

                        if colliding_stream:
                            c_ip, c_port, c_name = colliding_stream
                            raise HTTPException(
                                status_code=400,
                                detail=(
                                    f"Port collision: Multicast stream {c_ip}:{c_port} is already in use by "
                                    f"PipeWire Hub '{other_name}' (sink '{c_name}')."
                                )
                            )
                        # If different multicast IPs, allow sharing standard port (e.g. 5004)
                        continue

                    raise HTTPException(
                        status_code=400,
                        detail=(
                            f"Port collision: Port {port}/{proto.upper()} ({label}) is already in use by "
                            f"service '{other_name}' (ID: {other_id}, {other_label} [{other_proto.upper()}])."
                        )
                    )

    # Check against active Scheduled Tasks in database
    try:
        from database.models import ScheduledTask
        active_tasks = db.query(ScheduledTask).filter(ScheduledTask.is_active == True).all()
        for task in active_tasks:
            task_ports = extract_ports_from_service(
                service_id=task.id,
                service_name=task.name,
                service_type="ffmpeg_stream",
                config={},
                input_config=task.input_config,
                output_config=task.output_config
            )
            for tp, tlabel, tname, tid, tproto in task_ports:
                for port, label, _, _, proto in target_ports:
                    if port == tp and (proto == tproto or proto == "any" or tproto == "any"):
                        raise HTTPException(
                            status_code=400,
                            detail=(
                                f"Port collision: Port {port}/{proto.upper()} ({label}) is already reserved by "
                                f"active Scheduled Task '{tname}' (ID: {tid}, {tlabel} [{tproto.upper()}])."
                            )
                        )
    except Exception as e:
        if isinstance(e, HTTPException):
            raise

    # Check display collision for desktop services
    if service_type == "desktop":
        target_cfg = config or {}
        target_desk = target_cfg.get("desktop_config", target_cfg)
        target_disp = target_desk.get("display_num", 99)
        try:
            target_disp_int = int(target_disp)
            for other in other_services:
                if getattr(other, "service_type", None) == "desktop":
                    other_cfg = other.config or {}
                    other_desk = other_cfg.get("desktop_config", other_cfg)
                    other_disp = other_desk.get("display_num", 99)
                    if other_disp is not None and int(other_disp) == target_disp_int:
                        raise HTTPException(
                            status_code=400,
                            detail=(
                                f"Display collision: Display :{target_disp_int} is already assigned to "
                                f"service '{other.name}' (ID: {other.id})."
                            )
                        )
        except (ValueError, TypeError):
            pass

def get_next_available_mediamtx_ports(db: Session, exclude_service_id: Optional[int] = None) -> Dict[str, int]:
    """
    Computes a clean, non-conflicting set of ports for a new or cloned MediaMTX hub.
    Scans existing services and increments offsets until all ports are conflict-free.
    """
    gui_reserved_tcp = get_gui_reserved_ports()
    other_services = db.query(Service).filter(Service.id != exclude_service_id).all() if exclude_service_id else db.query(Service).all()
    
    occupied_ports = set((p, "tcp") for p in gui_reserved_tcp)
    for other in other_services:
        for p, _, _, _, proto in extract_ports_from_service(
            service_id=other.id,
            service_name=other.name,
            service_type=getattr(other, "service_type", "ffmpeg_stream"),
            config=other.config,
            input_config=other.input_config,
            output_config=other.output_config
        ):
            occupied_ports.add((p, proto))

    # Base port definitions
    base_rtmp = 1935
    base_rtmps = 1936
    base_rtsp = 8554
    base_rtsps = 8322
    base_rtp = 8000
    base_rtcp = 8001
    base_hls = 8888
    base_webrtc = 8889
    base_webrtc_udp = 8189
    base_srt = 8890
    base_api = 9997

    # Try offset 0, 1, 2, 3...
    for offset in range(50):
        cand_rtmp = base_rtmp + (offset * 10)
        cand_rtmps = base_rtmps + (offset * 10)
        cand_rtsp = base_rtsp + (offset * 10)
        cand_rtsps = base_rtsps + (offset * 10)
        cand_rtp = base_rtp + (offset * 2)
        cand_rtcp = base_rtcp + (offset * 2)
        cand_hls = base_hls + (offset * 10)
        cand_webrtc = base_webrtc + (offset * 10)
        cand_webrtc_udp = base_webrtc_udp + (offset * 10)
        cand_srt = base_srt + (offset * 10)
        cand_api = base_api + offset

        cand_specs = [
            (cand_rtmp, "tcp"),
            (cand_rtmps, "tcp"),
            (cand_rtsp, "tcp"),
            (cand_rtsps, "tcp"),
            (cand_rtp, "udp"),
            (cand_rtcp, "udp"),
            (cand_hls, "tcp"),
            (cand_webrtc, "tcp"),
            (cand_webrtc_udp, "udp"),
            (cand_srt, "udp"),
            (cand_api, "tcp"),
        ]

        if not any(spec in occupied_ports for spec in cand_specs):
            return {
                "rtmp_port": cand_rtmp,
                "rtmps_port": cand_rtmps,
                "rtsp_port": cand_rtsp,
                "rtsps_port": cand_rtsps,
                "rtp_port": cand_rtp,
                "rtcp_port": cand_rtcp,
                "hls_port": cand_hls,
                "webrtc_port": cand_webrtc,
                "webrtc_udp_port": cand_webrtc_udp,
                "srt_port": cand_srt,
                "api_port": cand_api,
            }

    # Fallback to high random/offset if 50 slots exhausted
    return {
        "rtmp_port": 11935,
        "rtmps_port": 11936,
        "rtsp_port": 18554,
        "rtsps_port": 18322,
        "rtp_port": 18000,
        "rtcp_port": 18001,
        "hls_port": 18888,
        "webrtc_port": 18889,
        "webrtc_udp_port": 18189,
        "srt_port": 18890,
        "api_port": 19997,
    }


def get_next_available_icecast_ports(db: Session) -> Dict[str, int]:
    """
    Calculates conflict-free candidate ports for a new Icecast2 service.
    Allocates in the dedicated TCP 7XXX range:
      - HTTP Port: 7000 (step +10 -> 7010, 7020...)
      - HTTPS/TLS Port: 7443 (step +10 -> 7453, 7463...)
    """
    occupied_ports: Set[Tuple[int, str]] = set()
    services = db.query(Service).all()
    for svc in services:
        for p, _, _, _, proto in extract_ports_from_service(
            svc.id, svc.name, svc.service_type, svc.config, svc.input_config, svc.output_config
        ):
            occupied_ports.add((p, proto))

    base_http = 7000
    base_https = 7443

    for offset in range(50):
        cand_http = base_http + (offset * 10)
        cand_https = base_https + (offset * 10)

        cand_specs = [
            (cand_http, "tcp"),
            (cand_https, "tcp"),
        ]

        if not any(spec in occupied_ports for spec in cand_specs):
            return {
                "port": cand_http,
                "ssl_port": cand_https,
            }

    return {
        "port": 17000,
        "ssl_port": 17443,
    }


def validate_icecast_ports(
    service_id: Optional[int],
    service_name: str,
    icecast_config: dict,
    db: Session
) -> None:
    """
    Validates that proposed Icecast ports do not collide internally or with active services,
    respecting distinct bind_address pairs in multi-socket listen_sockets configurations.
    Raises HTTPException(status_code=400) on collision.
    """
    try:
        from core.icecast_helpers import get_effective_icecast_sockets, icecast_sockets_collide
    except ImportError:
        from backend.core.icecast_helpers import get_effective_icecast_sockets, icecast_sockets_collide

    proposed_socks = get_effective_icecast_sockets(icecast_config, include_default_http=False)
    for i in range(len(proposed_socks)):
        for j in range(i + 1, len(proposed_socks)):
            if icecast_sockets_collide(proposed_socks[i], proposed_socks[j]):
                sa, sb = proposed_socks[i], proposed_socks[j]
                la = "Icecast HTTPS/TLS" if sa["ssl"] else "Icecast HTTP"
                lb = "Icecast HTTPS/TLS" if sb["ssl"] else "Icecast HTTP"
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Port conflict within Icecast configuration: Port {sa['port']}/TCP "
                        f"({sa['bind_address']} '{la}' vs {sb['bind_address']} '{lb}')."
                    )
                )

    services = db.query(Service).all()
    for svc in services:
        if service_id and svc.id == service_id:
            continue
        other_type = getattr(svc, "service_type", "ffmpeg_stream")
        if other_type == "icecast_server":
            other_ice = (svc.config or {}).get("icecast_config", svc.config or {})
            for ps in proposed_socks:
                for os_sock in get_effective_icecast_sockets(other_ice, include_default_http=False):
                    if icecast_sockets_collide(ps, os_sock):
                        plabel = f"Icecast {'HTTPS/TLS' if ps['ssl'] else 'HTTP'} ({ps['bind_address']})"
                        olabel = f"Icecast {'HTTPS/TLS' if os_sock['ssl'] else 'HTTP'} ({os_sock['bind_address']})"
                        raise HTTPException(
                            status_code=400,
                            detail=f"Port collision on {ps['port']}/TCP ({plabel}): already in use by service '{svc.name}' ({olabel})."
                        )
            continue

        existing_ports = extract_ports_from_service(
            svc.id, svc.name, svc.service_type, svc.config, svc.input_config, svc.output_config
        )
        for ep, elabel, esvc_name, _, eproto in existing_ports:
            for ps in proposed_socks:
                plabel = "Icecast HTTPS/TLS" if ps["ssl"] else "Icecast HTTP"
                if ps["port"] == ep and eproto in ("tcp", "any"):
                    raise HTTPException(
                        status_code=400,
                        detail=f"Port collision on {ps['port']}/TCP ({plabel}): already in use by service '{esvc_name}' ({elabel})."
                    )


def is_port_in_use_os(port: int, host: str = "127.0.0.1") -> bool:
    """Checks if a TCP port is currently open and accepting connections on the host OS."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.1)
            return s.connect_ex((host, port)) == 0
    except Exception:
        return False


def is_display_in_use_os(display_num: int) -> bool:
    """Checks if an X11 display socket or lock file already exists on the host OS."""
    x_socket = f"/tmp/.X11-unix/X{display_num}"
    x_lock = f"/tmp/.X{display_num}-lock"
    return os.path.exists(x_socket) or os.path.exists(x_lock)


def get_next_available_desktop_display_and_vnc_port(
    db: Session,
    exclude_service_id: Optional[int] = None,
    check_os: bool = True
) -> Dict[str, int]:
    """
    Computes a clean, non-conflicting display number and VNC port for a Desktop service.
    Scans existing services in DB, GUI reserved ports, and optionally host OS sockets/X11 locks.
    Starts search from Display 99 (VNC Port 5999), incrementing upwards (99, 100, 101, ...).
    Returns dict: {"display_num": int, "vnc_port": int}.
    """
    gui_reserved_tcp = get_gui_reserved_ports()
    other_services = (
        db.query(Service).filter(Service.id != exclude_service_id).all()
        if exclude_service_id
        else db.query(Service).all()
    )

    occupied_ports = set((p, "tcp") for p in gui_reserved_tcp)
    occupied_displays = set()
    occupied_subdevices: Dict[int, str] = {}

    for other in other_services:
        for p, _, _, _, proto in extract_ports_from_service(
            service_id=other.id,
            service_name=other.name,
            service_type=getattr(other, "service_type", "ffmpeg_stream"),
            config=other.config,
            input_config=other.input_config,
            output_config=other.output_config,
        ):
            occupied_ports.add((p, proto))

        if getattr(other, "service_type", None) == "desktop":
            cfg = other.config or {}
            desk = cfg.get("desktop_config", cfg)
            disp = desk.get("display_num")
            sub = desk.get("alsa_subdevice")
            desk_label = getattr(other, "alias", None) or getattr(other, "name", None) or f"Desktop #{other.id}"
            if disp is not None:
                try:
                    occupied_displays.add(int(disp))
                except (ValueError, TypeError):
                    pass
            if sub is not None:
                try:
                    sub_idx = int(sub)
                    if 0 <= sub_idx < 8:
                        occupied_subdevices[sub_idx] = desk_label
                except (ValueError, TypeError):
                    pass
            elif disp is not None:
                try:
                    disp_idx = int(disp) % 8
                    if disp_idx not in occupied_subdevices:
                        occupied_subdevices[disp_idx] = desk_label
                except (ValueError, TypeError):
                    pass

    # Find the first available ALSA subdevice (0 through 7)
    next_subdevice = 0
    for s in range(8):
        if s not in occupied_subdevices:
            next_subdevice = s
            break

    base_display = 99
    for offset in range(100):
        cand_display = base_display + offset
        cand_vnc_port = 5900 + cand_display

        if cand_display in occupied_displays:
            continue
        if (cand_vnc_port, "tcp") in occupied_ports or (cand_vnc_port, "any") in occupied_ports:
            continue

        if check_os:
            if is_display_in_use_os(cand_display):
                continue
            if is_port_in_use_os(cand_vnc_port):
                continue

        return {
            "display_num": cand_display,
            "vnc_port": cand_vnc_port,
            "next_available_subdevice": next_subdevice,
            "occupied_subdevices": occupied_subdevices,
        }

    # Fallback if 100 slots exhausted
    return {
        "display_num": 199,
        "vnc_port": 6099,
        "next_available_subdevice": next_subdevice,
        "occupied_subdevices": occupied_subdevices,
    }


