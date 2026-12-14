import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional

try:
    from core.icecast_helpers import normalize_icecast_bind, sync_legacy_icecast_port_fields
except ImportError:
    from backend.core.icecast_helpers import normalize_icecast_bind, sync_legacy_icecast_port_fields


_KNOWN_TOP_TAGS = frozenset({
    "location",
    "admin",
    "hostname",
    "limits",
    "authentication",
    "listen-socket",
    "http-headers",
    "relay",
    "mount",
    "fileserve",
    "directory",
    "paths",
    "logging",
    "security",
})

_KNOWN_MOUNT_TAGS = frozenset({
    "mount-name",
    "max-listeners",
    "fallback-mount",
    "fallback-override",
    "fallback-when-full",
    "burst-size",
    "password",
    "public",
    "intro",
})

_KNOWN_PATHS_TAGS = frozenset({
    "basedir",
    "logdir",
    "webroot",
    "adminroot",
    "pidfile",
    "alias",
    "ssl-certificate",
    "ssl-allowed-ciphers",
    "deny-ip",
    "allow-ip",
})


def _parse_int(text: Optional[str]) -> Optional[int]:
    if text is None:
        return None
    s = str(text).strip()
    if not s:
        return None
    try:
        return int(s)
    except ValueError:
        return None


def _parse_bool_flag(text: Optional[str], default: Optional[bool] = None) -> Optional[bool]:
    if text is None:
        return default
    s = str(text).strip().lower()
    if s in ("1", "true", "yes", "on"):
        return True
    if s in ("0", "false", "no", "off"):
        return False
    return default


def _normalize_mount(name: Optional[str]) -> str:
    clean = str(name or "").strip()
    if not clean:
        return ""
    return clean if clean.startswith("/") else f"/{clean}"


def _build_relay_url(server: str, port: int, remote_mount: str, scheme: str = "http") -> str:
    host = server.strip()
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    mount_path = remote_mount.strip() or "/"
    if not mount_path.startswith("/"):
        mount_path = f"/{mount_path}"
    return f"{scheme}://{host}:{int(port)}{mount_path}"


def parse_icecast_xml(xml_text: str) -> Dict[str, Any]:
    """
    Parse an Icecast2 XML configuration document into an ffmpeg-gui `icecast_config` payload
    plus an explicit compatibility/warnings report.
    """
    if not isinstance(xml_text, str) or not xml_text.strip():
        raise ValueError("Empty XML content provided.")

    cleaned = xml_text.lstrip("\ufeff").strip()
    try:
        root = ET.fromstring(cleaned)
    except ET.ParseError as exc:
        raise ValueError(f"Malformed XML: {exc}") from exc

    if root.tag != "icecast":
        raise ValueError(f"Expected root tag <icecast>, found <{root.tag}>.")

    warnings: List[str] = []
    unsupported_tags: List[str] = []
    has_managed_sections = False

    for child in root:
        tag = child.tag
        if tag in ("logging", "security"):
            has_managed_sections = True
        elif tag not in _KNOWN_TOP_TAGS and tag not in unsupported_tags:
            unsupported_tags.append(f"<{tag}>")

    # Globals
    location = (root.findtext("location") or "").strip() or "Local Broadcast Studio"
    admin_email = (root.findtext("admin") or "").strip() or "admin@localhost"
    hostname = (root.findtext("hostname") or "").strip() or "127.0.0.1"

    fileserve_val: Optional[bool] = None
    fileserve_elem = root.find("fileserve")
    if fileserve_elem is not None:
        fileserve_val = _parse_bool_flag(fileserve_elem.text, default=True)

    yp_directory_enabled = False
    if root.find("directory") is not None:
        yp_directory_enabled = True
        warnings.append(
            "Public YP <directory> listing is enabled in this XML. Verify if you want mounts announced publicly."
        )

    # Limits
    limits_elem = root.find("limits")
    clients_limit = 100
    sources_limit = 10
    burst_size = 65536
    queue_size: Optional[int] = None
    client_timeout: Optional[int] = None
    header_timeout: Optional[int] = None
    source_timeout: Optional[int] = None
    if limits_elem is not None:
        if (v := _parse_int(limits_elem.findtext("clients"))) is not None:
            clients_limit = v
        if (v := _parse_int(limits_elem.findtext("sources"))) is not None:
            sources_limit = v
        if (v := _parse_int(limits_elem.findtext("burst-size"))) is not None:
            burst_size = v
        queue_size = _parse_int(limits_elem.findtext("queue-size"))
        client_timeout = _parse_int(limits_elem.findtext("client-timeout"))
        header_timeout = _parse_int(limits_elem.findtext("header-timeout"))
        source_timeout = _parse_int(limits_elem.findtext("source-timeout"))

    # Authentication
    source_password = "hackme"
    relay_password = "hackme"
    admin_user = "admin"
    admin_password = "hackme"
    auth_elem = root.find("authentication")
    if auth_elem is not None:
        auth_type = (auth_elem.get("type") or "").strip().lower()
        if auth_type and auth_type not in ("htpasswd", ""):
            warnings.append(f"Unsupported <authentication type=\"{auth_type}\"> is ignored.")
        if auth_elem.findtext("source-password") is not None:
            source_password = auth_elem.findtext("source-password") or ""
        if auth_elem.findtext("relay-password") is not None:
            relay_password = auth_elem.findtext("relay-password") or ""
        if auth_elem.findtext("admin-user") is not None:
            admin_user = auth_elem.findtext("admin-user") or "admin"
        if auth_elem.findtext("admin-password") is not None:
            admin_password = auth_elem.findtext("admin-password") or ""

    # Paths (root alias & managed system paths)
    root_alias: Optional[str] = None
    paths_elem = root.find("paths")
    if paths_elem is not None:
        has_managed_sections = True
        for p_child in paths_elem:
            if p_child.tag == "alias":
                src = (p_child.get("source") or "").strip()
                dest = (p_child.get("dest") or "").strip()
                if src == "/" and dest:
                    root_alias = dest
                elif src:
                    unsupported_tags.append(f'<alias source="{src}">')
            elif p_child.tag not in _KNOWN_PATHS_TAGS:
                unsupported_tags.append(f"<paths><{p_child.tag}>")

    # Listen sockets
    parsed_sockets: List[Dict[str, Any]] = []
    for sock_elem in root.findall("listen-socket"):
        port_num = _parse_int(sock_elem.findtext("port"))
        if port_num is None or port_num <= 0 or port_num > 65535:
            continue
        bind_addr = normalize_icecast_bind(sock_elem.findtext("bind-address"))
        is_ssl = bool(_parse_bool_flag(sock_elem.findtext("ssl"), default=False))
        parsed_sockets.append({
            "bind_address": bind_addr,
            "port": port_num,
            "ssl": is_ssl,
        })

    if not parsed_sockets:
        parsed_sockets.append({"bind_address": "0.0.0.0", "port": 7000, "ssl": False})

    # HTTP Headers
    http_headers: List[Dict[str, str]] = []
    headers_elem = root.find("http-headers")
    if headers_elem is not None:
        for h_elem in headers_elem.findall("header"):
            h_name = (h_elem.get("name") or "").strip()
            h_val = h_elem.get("value")
            if h_name and h_val is not None:
                http_headers.append({"name": h_name, "value": str(h_val)})

    # Relays indexed by normalized local-mount
    relays_by_mount: Dict[str, Dict[str, Any]] = {}
    relay_count = 0
    for r_elem in root.findall("relay"):
        local_mount = _normalize_mount(r_elem.findtext("local-mount"))
        if not local_mount:
            continue

        on_demand = bool(_parse_bool_flag(r_elem.findtext("on-demand"), default=False))
        retry_delay = _parse_int(r_elem.findtext("retry-delay"))
        upstream = r_elem.find("upstream")
        raw_shoutcast_meta = (
            upstream.findtext("relay-shoutcast-metadata")
            if upstream is not None and upstream.find("relay-shoutcast-metadata") is not None
            else r_elem.findtext("relay-shoutcast-metadata")
        )
        shoutcast_meta = _parse_bool_flag(raw_shoutcast_meta, default=True)

        if upstream is not None:
            relay_url = (upstream.findtext("uri") or "").strip()
            r_user = (upstream.findtext("username") or "").strip()
            r_pass = (upstream.findtext("password") or "").strip()
        else:
            r_server = (r_elem.findtext("server") or "").strip()
            r_port = _parse_int(r_elem.findtext("port")) or 8000
            r_mount = (r_elem.findtext("mount") or "/").strip() or "/"
            r_user = (r_elem.findtext("username") or "").strip()
            r_pass = (r_elem.findtext("password") or "").strip()
            if not r_server:
                continue
            relay_url = _build_relay_url(r_server, r_port, r_mount, scheme="http")

        if not relay_url:
            continue

        relay_count += 1
        relays_by_mount[local_mount] = {
            "relay_enabled": True,
            "relay_mode": "manual",
            "relay_url": relay_url,
            "relay_on_demand": on_demand,
            "relay_username": r_user,
            "relay_password": r_pass,
            "relay_shoutcast_metadata": bool(shoutcast_meta),
            **({"relay_retry_delay": retry_delay} if retry_delay is not None else {}),
        }

    # Mounts
    mounts: List[Dict[str, Any]] = []
    seen_mount_names = set()
    for m_elem in root.findall("mount"):
        m_type = (m_elem.get("type") or "").strip().lower()
        if m_type and m_type != "normal":
            warnings.append(f'Unsupported <mount type="{m_type}"> block was skipped.')
            continue

        m_name = _normalize_mount(m_elem.findtext("mount-name"))
        if not m_name or m_name in seen_mount_names:
            continue
        seen_mount_names.add(m_name)

        for m_child in m_elem:
            if m_child.tag not in _KNOWN_MOUNT_TAGS:
                tag_marker = f"<mount><{m_child.tag}>"
                if tag_marker not in unsupported_tags:
                    unsupported_tags.append(tag_marker)

        m_entry: Dict[str, Any] = {"mount_name": m_name}

        if (max_l := _parse_int(m_elem.findtext("max-listeners"))) is not None:
            m_entry["max_listeners"] = max_l
        if (m_burst := _parse_int(m_elem.findtext("burst-size"))) is not None:
            m_entry["burst_size"] = m_burst

        fb_mount = _normalize_mount(m_elem.findtext("fallback-mount"))
        if fb_mount:
            m_entry["fallback_mount"] = fb_mount

        if m_elem.find("fallback-override") is not None:
            fb_ovr_raw = (m_elem.findtext("fallback-override") or "").strip().lower()
            if fb_ovr_raw == "none":
                m_entry["fallback_override"] = False
            elif fb_ovr_raw in ("all", "mount"):
                m_entry["fallback_override"] = True
            else:
                m_entry["fallback_override"] = bool(_parse_bool_flag(fb_ovr_raw, default=True))
        elif fb_mount:
            m_entry["fallback_override"] = True

        if m_elem.find("fallback-when-full") is not None:
            m_entry["fallback_when_full"] = bool(_parse_bool_flag(m_elem.findtext("fallback-when-full"), default=False))

        if m_elem.find("public") is not None:
            pub_val = _parse_int(m_elem.findtext("public"))
            if pub_val is not None:
                m_entry["public"] = pub_val

        m_pass = (m_elem.findtext("password") or "").strip()
        if m_pass:
            m_entry["source_password"] = m_pass

        m_intro = (m_elem.findtext("intro") or "").strip()
        if m_intro:
            m_entry["intro"] = m_intro

        if m_name in relays_by_mount:
            m_entry.update(relays_by_mount[m_name])

        mounts.append(m_entry)

    # Create mount entries for orphan <relay> definitions without explicit <mount>
    for m_name, relay_cfg in relays_by_mount.items():
        if m_name not in seen_mount_names:
            seen_mount_names.add(m_name)
            mounts.append({
                "mount_name": m_name,
                "fallback_override": True,
                **relay_cfg,
            })

    if has_managed_sections:
        warnings.append(
            "System paths (<paths>), <logging>, <security>, and <ssl-certificate> are managed automatically by ffmpeg-gui."
        )
    if unsupported_tags:
        warnings.append(
            f"Unsupported XML directives ignored: {', '.join(sorted(set(unsupported_tags)))}."
        )

    # Decide between simple fields and multi-socket array
    http_socks = [s for s in parsed_sockets if not s["ssl"]]
    ssl_socks = [s for s in parsed_sockets if s["ssl"]]
    unique_binds = {s["bind_address"] for s in parsed_sockets}
    is_simple = (
        len(parsed_sockets) <= 2
        and len(unique_binds) == 1
        and len(http_socks) <= 1
        and len(ssl_socks) <= 1
        and not (http_socks and ssl_socks and http_socks[0]["port"] == ssl_socks[0]["port"])
    )

    ice_cfg: Dict[str, Any] = {
        "bind_address": next(iter(unique_binds)) if len(unique_binds) == 1 else "0.0.0.0",
        "http_enabled": len(http_socks) > 0,
        "port": http_socks[0]["port"] if http_socks else parsed_sockets[0]["port"],
        "ssl_enabled": len(ssl_socks) > 0,
        "ssl_port": ssl_socks[0]["port"] if ssl_socks else 7443,
        "listen_sockets": [] if is_simple else parsed_sockets,
        "source_password": source_password,
        "relay_password": relay_password,
        "admin_user": admin_user,
        "admin_password": admin_password,
        "hostname": hostname,
        "location": location,
        "admin_email": admin_email,
        "clients_limit": clients_limit,
        "sources_limit": sources_limit,
        "burst_size": burst_size,
        "mounts": mounts,
        "http_headers": http_headers,
        "yp_directory_enabled": yp_directory_enabled,
    }
    if fileserve_val is not None:
        ice_cfg["fileserve"] = fileserve_val
    if root_alias:
        ice_cfg["root_alias"] = root_alias
    if queue_size is not None:
        ice_cfg["queue_size"] = queue_size
    if client_timeout is not None:
        ice_cfg["client_timeout"] = client_timeout
    if header_timeout is not None:
        ice_cfg["header_timeout"] = header_timeout
    if source_timeout is not None:
        ice_cfg["source_timeout"] = source_timeout

    if not is_simple:
        sync_legacy_icecast_port_fields(ice_cfg)

    primary_port = ice_cfg["port"] if ice_cfg["http_enabled"] else ice_cfg["ssl_port"]
    return {
        "icecast_config": ice_cfg,
        "suggested_name": f"Icecast2 :{primary_port}",
        "summary": {
            "sockets": len(parsed_sockets),
            "mounts": len(mounts),
            "relays": relay_count,
            "headers": len(http_headers),
            "is_multisocket": not is_simple,
        },
        "warnings": warnings,
    }
