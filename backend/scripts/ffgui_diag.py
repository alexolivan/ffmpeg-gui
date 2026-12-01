#!/usr/bin/env python3
"""Read-only diagnostics CLI for ffmpeg-gui hosts (pure Python stdlib, zero sqlite3-bin/venv deps).

Usage examples (from project root):
  python3 backend/scripts/ffgui_diag.py summary
  python3 backend/scripts/ffgui_diag.py media --service-id 17
  python3 backend/scripts/ffgui_diag.py media --status recording
  python3 backend/scripts/ffgui_diag.py services
  python3 backend/scripts/ffgui_diag.py storages
  python3 backend/scripts/ffgui_diag.py segments
"""

import argparse
import configparser
import json
import os
import shutil
import sqlite3
import sys
from typing import Any, List, Optional, Sequence
from urllib.parse import quote


def resolve_db_path(explicit_db: Optional[str] = None) -> str:
    """Resolve the active SQLite database path mirroring backend/database/db.py."""
    if explicit_db:
        return os.path.abspath(os.path.expanduser(explicit_db))
    if os.environ.get("DATABASE_PATH"):
        return os.path.abspath(os.environ["DATABASE_PATH"])

    script_dir = os.path.dirname(os.path.abspath(__file__))
    backend_dir = os.path.dirname(script_dir)
    project_root = os.path.dirname(backend_dir)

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
        os.path.join(project_root, "backend", "ffmpeg_gui.db"),
    ):
        if os.path.isfile(candidate):
            return os.path.abspath(candidate)
    return os.path.join(backend_dir, "ffmpeg_gui.db")


def open_ro_connection(db_path: str) -> sqlite3.Connection:
    if not os.path.isfile(db_path):
        raise FileNotFoundError(f"Database file not found: {db_path}")
    uri = f"file:{quote(db_path)}?mode=ro"
    con = sqlite3.connect(uri, uri=True, timeout=5.0)
    con.row_factory = sqlite3.Row
    return con


def _table_exists(con: sqlite3.Connection, table_name: str) -> bool:
    row = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone()
    return row is not None


def _print_table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> None:
    str_rows = [["" if v is None else str(v) for v in r] for r in rows]
    widths = [len(h) for h in headers]
    for r in str_rows:
        for i, cell in enumerate(r):
            if len(cell) > widths[i]:
                widths[i] = min(72, len(cell))

    def _fmt(vals: Sequence[str]) -> str:
        return " | ".join(
            (v[: widths[i] - 1] + "…" if len(v) > widths[i] else v).ljust(widths[i])
            for i, v in enumerate(vals)
        )

    print(_fmt(list(headers)))
    print("-+-".join("-" * w for w in widths))
    for r in str_rows:
        print(_fmt(r))


def _human_bytes(val: Any) -> str:
    if val is None:
        return "0 B"
    num = float(val)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(num) < 1024.0 or unit == "TiB":
            return f"{int(num)} {unit}" if unit == "B" else f"{num:.1f} {unit}"
        num /= 1024.0
    return f"{num:.1f} TiB"


def _read_app_version() -> str:
    ver_file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "version.py")
    if os.path.isfile(ver_file):
        try:
            with open(ver_file, "r", encoding="utf-8") as f:
                for line in f:
                    if "__version__" in line and "=" in line:
                        return line.split("=", 1)[1].strip().strip("\"'")
        except OSError:
            pass
    return "unknown"


def cmd_summary(con: sqlite3.Connection, db_path: str, _args: argparse.Namespace) -> int:
    schema_ver = "unknown"
    if _table_exists(con, "schema_info"):
        row = con.execute("SELECT version FROM schema_info ORDER BY id DESC LIMIT 1").fetchone()
        if row:
            schema_ver = str(row["version"])

    print(f"DB Path      : {db_path}")
    print(f"App Version  : {_read_app_version()}")
    print(f"Schema Ver   : {schema_ver}")

    counts = []
    for tbl in ("services", "scheduled_tasks", "storages", "media_folders", "media_assets"):
        if _table_exists(con, tbl):
            cnt = con.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
            counts.append(f"{tbl}={cnt}")
    print("Table Counts : " + (", ".join(counts) if counts else "none"))

    if _table_exists(con, "media_assets"):
        status_rows = con.execute(
            "SELECT status, COUNT(*) AS cnt FROM media_assets GROUP BY status ORDER BY status"
        ).fetchall()
        print("Media Status : " + (", ".join(f"{r['status']}={r['cnt']}" for r in status_rows) or "empty"))

        flagged = con.execute(
            "SELECT id, status, media_kind, size_bytes, source_service_id, filename, updated_at "
            "FROM media_assets WHERE status IN ('recording', 'ingesting', 'missing', 'error') ORDER BY id"
        ).fetchall()
        if flagged:
            print("\nActive / Flagged Media Assets:")
            _print_table(
                ("id", "status", "kind", "size", "svc_id", "filename", "updated_at"),
                [
                    (
                        r["id"],
                        r["status"],
                        r["media_kind"],
                        _human_bytes(r["size_bytes"]),
                        r["source_service_id"],
                        r["filename"],
                        r["updated_at"],
                    )
                    for r in flagged
                ],
            )
    return 0


def cmd_media(con: sqlite3.Connection, _db_path: str, args: argparse.Namespace) -> int:
    if not _table_exists(con, "media_assets"):
        print("Table media_assets not found in this DB.")
        return 1
    clauses: List[str] = []
    params: List[Any] = []
    if args.service_id is not None:
        clauses.append("source_service_id = ?")
        params.append(args.service_id)
    if args.status:
        clauses.append("status = ?")
        params.append(args.status)
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = (
        f"SELECT id, folder_id, status, media_kind, size_bytes, source_service_id, filename, updated_at "
        f"FROM media_assets {where_sql} ORDER BY id DESC LIMIT ?"
    )
    params.append(args.limit)
    rows = con.execute(sql, params).fetchall()
    _print_table(
        ("id", "folder", "status", "kind", "size", "svc_id", "filename", "updated_at"),
        [
            (
                r["id"],
                r["folder_id"],
                r["status"],
                r["media_kind"],
                _human_bytes(r["size_bytes"]),
                r["source_service_id"],
                r["filename"],
                r["updated_at"],
            )
            for r in rows
        ],
    )
    return 0


def cmd_services(con: sqlite3.Connection, _db_path: str, args: argparse.Namespace) -> int:
    if not _table_exists(con, "services"):
        print("Table services not found in this DB.")
        return 1
    sql = "SELECT id, name, service_type, status, pid, config FROM services"
    params: List[Any] = []
    if args.id is not None:
        sql += " WHERE id = ?"
        params.append(args.id)
    sql += " ORDER BY id ASC"
    rows = con.execute(sql, params).fetchall()
    formatted = []
    for r in rows:
        out_desc = ""
        try:
            cfg = json.loads(r["config"]) if isinstance(r["config"], str) else (r["config"] or {})
            out_cfg = cfg.get("output_config") or {}
            out_type = out_cfg.get("type", "")
            out_extra = out_cfg.get("container") or out_cfg.get("host") or out_cfg.get("device") or ""
            out_desc = f"{out_type} ({out_extra})" if out_extra else out_type
        except Exception:
            out_desc = "?"
        formatted.append((r["id"], r["name"], r["service_type"], r["status"], r["pid"], out_desc))
    _print_table(("id", "name", "type", "status", "pid", "output"), formatted)
    return 0


def cmd_storages(con: sqlite3.Connection, _db_path: str, _args: argparse.Namespace) -> int:
    if not _table_exists(con, "storages"):
        print("Table storages not found in this DB.")
        return 1
    rows = con.execute("SELECT id, name, type, is_default, path FROM storages ORDER BY id ASC").fetchall()
    formatted = []
    for r in rows:
        path = r["path"] or ""
        exists = os.path.isdir(path)
        free_str = "-"
        if exists:
            try:
                free_str = _human_bytes(shutil.disk_usage(path).free)
            except OSError:
                free_str = "err"
        formatted.append((r["id"], r["name"], r["type"], "yes" if r["is_default"] else "no", "yes" if exists else "NO", free_str, path))
    _print_table(("id", "name", "type", "default", "exists", "free", "path"), formatted)
    return 0


def cmd_segments(_con: Optional[sqlite3.Connection], _db_path: str, _args: argparse.Namespace) -> int:
    seg_dir = "/tmp/ffmpeg-gui/segments"
    if not os.path.isdir(seg_dir):
        print(f"No segments directory at {seg_dir}")
        return 0
    files = sorted(f for f in os.listdir(seg_dir) if os.path.isfile(os.path.join(seg_dir, f)))
    if not files:
        print(f"Segments directory {seg_dir} is empty.")
        return 0
    for fname in files:
        fpath = os.path.join(seg_dir, fname)
        print(f"=== {fpath} ===")
        try:
            with open(fpath, "r", encoding="utf-8", errors="replace") as f:
                lines = [ln.strip() for ln in f if ln.strip()]
            for ln in lines[-30:]:
                print(f"  {ln}")
            print(f"  (total lines: {len(lines)})")
        except OSError as err:
            print(f"  Error reading file: {err}")
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only diagnostics CLI for ffmpeg-gui")
    parser.add_argument("--db", help="Explicit path to SQLite DB (defaults to active ffmpeg-gui DB)")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("summary", help="Show active DB summary and flagged media assets")

    p_media = sub.add_parser("media", help="List media_assets rows")
    p_media.add_argument("--service-id", type=int, default=None)
    p_media.add_argument("--status", type=str, default=None)
    p_media.add_argument("--limit", type=int, default=100)

    p_svc = sub.add_parser("services", help="List services and output types")
    p_svc.add_argument("--id", type=int, default=None)

    sub.add_parser("storages", help="List configured storages and disk availability")
    sub.add_parser("segments", help="Inspect /tmp/ffmpeg-gui/segments lists")

    args = parser.parse_args(argv)
    cmd = args.command or "summary"

    if cmd == "segments":
        return cmd_segments(None, "", args)

    db_path = resolve_db_path(args.db)
    try:
        con = open_ro_connection(db_path)
    except Exception as err:
        print(f"Error opening DB '{db_path}': {err}", file=sys.stderr)
        return 1

    try:
        handlers = {
            "summary": cmd_summary,
            "media": cmd_media,
            "services": cmd_services,
            "storages": cmd_storages,
        }
        return handlers[cmd](con, db_path, args)
    finally:
        con.close()


if __name__ == "__main__":
    raise SystemExit(main())
