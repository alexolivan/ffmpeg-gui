"""Shared stdlib-only SQLite/formatting helpers for bin/ CLI utilities."""

import configparser
import os
import sqlite3
from typing import Any, Optional, Sequence
from urllib.parse import quote


def resolve_db_path(
    explicit_db: Optional[str] = None,
    project_root: Optional[str] = None,
) -> str:
    """Resolve the active SQLite database path mirroring backend/database/db.py."""
    if explicit_db:
        return os.path.abspath(os.path.expanduser(explicit_db))
    if os.environ.get("DATABASE_PATH"):
        return os.path.abspath(os.environ["DATABASE_PATH"])

    if project_root is None:
        backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        project_root = os.path.dirname(backend_dir)
    else:
        backend_dir = os.path.join(project_root, "backend")

    config_candidates = [
        os.environ.get("CONFIG_FILE_PATH"),
        "/etc/ffmpeg-gui/ffmpeg-gui.conf",
        os.path.expanduser("~/.config/ffmpeg-gui/ffmpeg-gui.conf"),
        os.path.join(project_root, "ffmpeg-gui.conf"),
        os.path.join(backend_dir, "ffmpeg-gui.conf"),
        "ffmpeg-gui.conf",
    ]
    for conf in config_candidates:
        if conf and os.path.isfile(conf):
            try:
                cp = configparser.ConfigParser()
                cp.read(conf)
                if cp.has_section("server") and cp.has_option("server", "database"):
                    db_val = cp.get("server", "database").strip()
                    if db_val:
                        return os.path.abspath(os.path.expanduser(db_val))
            except Exception:
                pass

    for candidate in (
        "/var/lib/ffmpeg-gui/ffmpeg_gui.db",
        os.path.expanduser("~/.local/share/ffmpeg-gui/ffmpeg_gui.db"),
        os.path.join(backend_dir, "ffmpeg_gui.db"),
    ):
        if os.path.isfile(candidate):
            return os.path.abspath(candidate)
    return os.path.join(backend_dir, "ffmpeg_gui.db")


def open_db_connection(db_path: str, *, read_only: bool = True) -> sqlite3.Connection:
    if not os.path.isfile(db_path):
        raise FileNotFoundError(f"Database file not found: {db_path}")
    if read_only:
        uri = f"file:{quote(db_path)}?mode=ro"
        con = sqlite3.connect(uri, uri=True, timeout=5.0)
    else:
        con = sqlite3.connect(db_path, timeout=10.0)
        con.execute("PRAGMA busy_timeout=5000")
    con.row_factory = sqlite3.Row
    return con


def table_exists(con: sqlite3.Connection, table_name: str) -> bool:
    row = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone()
    return row is not None


def human_bytes(val: Any) -> str:
    if val is None:
        return "0 B"
    num = float(val)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(num) < 1024.0 or unit == "TiB":
            return f"{int(num)} {unit}" if unit == "B" else f"{num:.1f} {unit}"
        num /= 1024.0
    return f"{num:.1f} TiB"


def read_app_version(project_root: str) -> str:
    ver_file = os.path.join(project_root, "backend", "version.py")
    if os.path.isfile(ver_file):
        try:
            with open(ver_file, "r", encoding="utf-8") as f:
                for line in f:
                    if "__version__" in line and "=" in line:
                        return line.split("=", 1)[1].strip().strip("\"'")
        except OSError:
            pass
    return "unknown"


def print_table(
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    *,
    max_col_width: int = 72,
) -> None:
    str_rows = [["" if v is None else str(v) for v in r] for r in rows]
    widths = [len(h) for h in headers]
    for r in str_rows:
        for i, cell in enumerate(r):
            if len(cell) > widths[i]:
                widths[i] = min(max_col_width, len(cell)) if max_col_width > 0 else len(cell)

    def _fmt(vals: Sequence[str]) -> str:
        parts = []
        for i, v in enumerate(vals):
            cell = v[: widths[i] - 1] + "…" if (max_col_width > 0 and len(v) > widths[i]) else v
            parts.append(cell.ljust(widths[i]))
        return " | ".join(parts)

    print(_fmt(list(headers)))
    print("-+-".join("-" * w for w in widths))
    for r in str_rows:
        print(_fmt(r))
