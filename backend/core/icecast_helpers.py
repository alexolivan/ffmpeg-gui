from typing import Any, Dict, List, Optional, Tuple


_WILDCARD_BINDS = frozenset({"", "0.0.0.0", "::", "*"})
_LOOPBACK_BINDS = frozenset({"127.0.0.1", "localhost", "::1"})


def normalize_icecast_bind(val: Any) -> str:
    """Normalize a bind address string for Icecast listen sockets."""
    clean = str(val or "").strip()
    return clean if clean else "0.0.0.0"


def normalize_listen_sockets(raw_sockets: Any) -> List[Dict[str, Any]]:
    """Normalize an explicit list of Icecast listen_sockets dicts."""
    if not isinstance(raw_sockets, list):
        return []
    result: List[Dict[str, Any]] = []
    for item in raw_sockets:
        if not isinstance(item, dict):
            continue
        raw_port = item.get("port")
        if raw_port is None or raw_port == "":
            continue
        try:
            port_num = int(raw_port)
        except (TypeError, ValueError):
            continue
        if port_num <= 0 or port_num > 65535:
            continue
        result.append({
            "bind_address": normalize_icecast_bind(item.get("bind_address")),
            "port": port_num,
            "ssl": bool(item.get("ssl", False)),
        })
    return result


def get_effective_icecast_sockets(
    ice_cfg: Optional[Dict[str, Any]],
    include_default_http: bool = True,
) -> List[Dict[str, Any]]:
    """
    Resolve effective Icecast listen sockets.
    Prefers explicit `listen_sockets` when non-empty; otherwise synthesizes from
    legacy `bind_address`, `http_enabled`/`port`, and `ssl_enabled`/`ssl_port`.
    """
    cfg = ice_cfg if isinstance(ice_cfg, dict) else {}
    explicit = normalize_listen_sockets(cfg.get("listen_sockets"))
    if explicit:
        return explicit

    bind_addr = normalize_icecast_bind(cfg.get("bind_address"))
    sockets: List[Dict[str, Any]] = []

    http_enabled = cfg.get("http_enabled", True)
    raw_port = cfg.get("port")
    if http_enabled is not False and (raw_port is not None and raw_port != "" or include_default_http):
        try:
            sockets.append({
                "bind_address": bind_addr,
                "port": int(raw_port or 7000),
                "ssl": False,
            })
        except (TypeError, ValueError):
            pass

    if bool(cfg.get("ssl_enabled", False)):
        raw_ssl_port = cfg.get("ssl_port")
        try:
            sockets.append({
                "bind_address": bind_addr,
                "port": int(raw_ssl_port or 7443),
                "ssl": True,
            })
        except (TypeError, ValueError):
            pass

    return sockets


def icecast_sockets_collide(sock_a: Dict[str, Any], sock_b: Dict[str, Any]) -> bool:
    """Return True if two Icecast listen sockets collide on the same host interface & port."""
    try:
        if int(sock_a["port"]) != int(sock_b["port"]):
            return False
    except (KeyError, TypeError, ValueError):
        return False

    bind_a = normalize_icecast_bind(sock_a.get("bind_address"))
    bind_b = normalize_icecast_bind(sock_b.get("bind_address"))

    if bind_a in _WILDCARD_BINDS or bind_b in _WILDCARD_BINDS:
        return True
    if bind_a == "localhost":
        bind_a = "127.0.0.1"
    if bind_b == "localhost":
        bind_b = "127.0.0.1"
    return bind_a == bind_b


def get_icecast_telemetry_target(ice_cfg: Optional[Dict[str, Any]]) -> Tuple[str, int, bool]:
    """
    Choose the best local (host, port, use_ssl) endpoint for Icecast telemetry and proxy calls.
    Prioritizes HTTP loopback/wildcard -> HTTP any IP -> SSL loopback/wildcard -> SSL any IP.
    """
    cfg = ice_cfg if isinstance(ice_cfg, dict) else {}
    sockets = get_effective_icecast_sockets(cfg, include_default_http=True)

    def _is_local_or_wild(bind_addr: str) -> bool:
        return bind_addr in _LOOPBACK_BINDS or bind_addr in _WILDCARD_BINDS

    http_socks = [s for s in sockets if not s.get("ssl")]
    ssl_socks = [s for s in sockets if s.get("ssl")]

    for s in http_socks:
        if _is_local_or_wild(s["bind_address"]):
            return ("127.0.0.1", int(s["port"]), False)
    if http_socks:
        return (http_socks[0]["bind_address"], int(http_socks[0]["port"]), False)

    for s in ssl_socks:
        if _is_local_or_wild(s["bind_address"]):
            return ("127.0.0.1", int(s["port"]), True)
    if ssl_socks:
        return (ssl_socks[0]["bind_address"], int(ssl_socks[0]["port"]), True)

    try:
        fallback_port = int(cfg.get("port") or 7000)
    except (TypeError, ValueError):
        fallback_port = 7000
    return ("127.0.0.1", fallback_port, False)


def sync_legacy_icecast_port_fields(ice_cfg: Dict[str, Any]) -> Dict[str, Any]:
    """
    Keep legacy summary fields (`http_enabled`, `port`, `ssl_enabled`, `ssl_port`, `bind_address`)
    aligned when explicit `listen_sockets` are present.
    """
    if not isinstance(ice_cfg, dict):
        return ice_cfg
    explicit = normalize_listen_sockets(ice_cfg.get("listen_sockets"))
    if not explicit:
        return ice_cfg

    ice_cfg["listen_sockets"] = explicit
    http_socks = [s for s in explicit if not s["ssl"]]
    ssl_socks = [s for s in explicit if s["ssl"]]

    ice_cfg["http_enabled"] = len(http_socks) > 0
    if http_socks:
        local_http = next(
            (s for s in http_socks if s["bind_address"] in _LOOPBACK_BINDS or s["bind_address"] in _WILDCARD_BINDS),
            http_socks[0],
        )
        ice_cfg["port"] = int(local_http["port"])
    elif "port" not in ice_cfg or not ice_cfg.get("port"):
        ice_cfg["port"] = int(explicit[0]["port"])

    ice_cfg["ssl_enabled"] = len(ssl_socks) > 0
    if ssl_socks:
        ice_cfg["ssl_port"] = int(ssl_socks[0]["port"])
    elif "ssl_port" not in ice_cfg or not ice_cfg.get("ssl_port"):
        ice_cfg["ssl_port"] = 7443

    unique_binds = {s["bind_address"] for s in explicit}
    ice_cfg["bind_address"] = next(iter(unique_binds)) if len(unique_binds) == 1 else "0.0.0.0"
    return ice_cfg
