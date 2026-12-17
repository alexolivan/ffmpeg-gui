import logging
import os

from sqlalchemy import create_engine, text, event
from sqlalchemy.orm import sessionmaker

from .models import Base
from .version import __schema_version__

logger = logging.getLogger("database")

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT_ROOT = os.path.dirname(BASE_DIR)


def resolve_db_path() -> str:
    """Resolves the SQLite database path by checking environment, config files, and standard paths."""
    if os.environ.get("DATABASE_PATH"):
        return os.path.abspath(os.environ["DATABASE_PATH"])

    # Check known configuration files
    config_candidates = [
        os.environ.get("CONFIG_FILE_PATH"),
        "/etc/ffmpeg-gui/ffmpeg-gui.conf",
        os.path.expanduser("~/.config/ffmpeg-gui/ffmpeg-gui.conf"),
        os.path.join(PROJECT_ROOT, "ffmpeg-gui.conf"),
        os.path.join(BASE_DIR, "ffmpeg-gui.conf"),
        "ffmpeg-gui.conf",
    ]

    for conf in config_candidates:
        if conf and os.path.exists(conf):
            try:
                import configparser
                cp = configparser.ConfigParser()
                cp.read(conf)
                if cp.has_section("server") and cp.has_option("server", "database"):
                    db_val = cp.get("server", "database").strip()
                    if db_val:
                        return os.path.abspath(os.path.expanduser(db_val))
            except Exception:
                pass

    # Check standard filesystem paths if they exist
    for p in [
        "/var/lib/ffmpeg-gui/ffmpeg_gui.db",
        os.path.expanduser("~/.local/share/ffmpeg-gui/ffmpeg_gui.db"),
    ]:
        if os.path.exists(p):
            return os.path.abspath(p)

    return os.path.join(BASE_DIR, "ffmpeg_gui.db")


DB_PATH = resolve_db_path()
DATABASE_URL = f"sqlite:///{DB_PATH}"
PREVIEWS_DIR = os.environ.get("PREVIEWS_DIR", "/tmp/ffmpeg-gui-previews")

engine = create_engine(
    DATABASE_URL, connect_args={"check_same_thread": False, "timeout": 10}
)

@event.listens_for(engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.close()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def init_db():
    try:
        Base.metadata.create_all(bind=engine)
        with engine.begin() as conn:
            conn.execute(text("PRAGMA journal_mode=WAL;"))
            conn.execute(text("PRAGMA synchronous=NORMAL;"))
            # 1. Migrate media_processes to services if it exists
            result = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='media_processes'"))
            if result.fetchone():
                logger.info("Migrating media_processes table to services table...")
                
                # Fetch all columns info
                cols_result = conn.execute(text("PRAGMA table_info(media_processes)"))
                col_names = [r[1] for r in cols_result.fetchall()]
                
                # Fetch all processes
                procs = conn.execute(text("SELECT * FROM media_processes")).fetchall()
                
                import json
                for p in procs:
                    row_dict = dict(zip(col_names, p))
                    
                    def parse_json(val):
                        if isinstance(val, (dict, list)):
                            return val
                        if val:
                            try:
                                return json.loads(val)
                            except Exception:
                                pass
                        return {}
                        
                    config_data = {
                        "input_config": parse_json(row_dict.get("input_config")),
                        "output_config": parse_json(row_dict.get("output_config")),
                        "codec_config": parse_json(row_dict.get("codec_config")),
                        "filter_config": parse_json(row_dict.get("filter_config")),
                        "ffmpeg_build_id": row_dict.get("ffmpeg_build_id"),
                        "network_timeout": row_dict.get("network_timeout", 15),
                        "debug_mode": bool(row_dict.get("debug_mode", False)),
                        "log_storage_id": row_dict.get("log_storage_id"),
                        "auto_start": bool(row_dict.get("auto_start", False)),
                        "startup_order": row_dict.get("startup_order", 1),
                        "startup_delay": row_dict.get("startup_delay", 0),
                        "watchdog_enabled": bool(row_dict.get("watchdog_enabled", False)),
                        "watchdog_retries": row_dict.get("watchdog_retries", 5),
                        "watchdog_min_speed": row_dict.get("watchdog_min_speed"),
                        "watchdog_min_speed_duration": row_dict.get("watchdog_min_speed_duration", 30),
                        "watchdog_max_memory_mb": row_dict.get("watchdog_max_memory_mb"),
                        "watchdog_max_memory_duration": row_dict.get("watchdog_max_memory_duration", 30)
                    }
                    
                    conn.execute(
                        text("""
                            INSERT INTO services (
                                id, name, service_type, config, is_active, status, pid,
                                last_start, last_stop, cpu_usage, ram_usage, restart_count,
                                last_started_config, bitrate, fps, speed, alias, created_at
                            ) VALUES (
                                :id, :name, :service_type, :config, :is_active, :status, :pid,
                                :last_start, :last_stop, :cpu_usage, :ram_usage, :restart_count,
                                :last_started_config, :bitrate, :fps, :speed, :alias, :created_at
                            )
                        """),
                        {
                            "id": row_dict.get("id"),
                            "name": row_dict.get("name"),
                            "service_type": "ffmpeg_stream",
                            "config": json.dumps(config_data),
                            "is_active": True,
                            "status": row_dict.get("status", "stopped"),
                            "pid": row_dict.get("pid"),
                            "last_start": row_dict.get("last_start"),
                            "last_stop": row_dict.get("last_stop"),
                            "cpu_usage": row_dict.get("cpu_usage", 0),
                            "ram_usage": row_dict.get("ram_usage", 0),
                            "restart_count": row_dict.get("restart_count", 0),
                            "last_started_config": json.dumps(parse_json(row_dict.get("last_started_config"))) if row_dict.get("last_started_config") else None,
                            "bitrate": row_dict.get("bitrate"),
                            "fps": row_dict.get("fps"),
                            "speed": row_dict.get("speed"),
                            "alias": row_dict.get("alias"),
                            "created_at": row_dict.get("created_at")
                        }
                    )
                
                # Check and migrate process_logs to service_logs
                res_logs = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='process_logs'"))
                if res_logs.fetchone():
                    logger.info("Migrating process_logs to service_logs...")
                    conn.execute(text("""
                        INSERT INTO service_logs (id, service_id, timestamp, level, message)
                        SELECT id, process_id, timestamp, level, message FROM process_logs
                    """))
                    conn.execute(text("DROP TABLE process_logs"))
                
                # Drop media_processes table
                logger.info("Dropping media_processes table...")
                conn.execute(text("DROP TABLE media_processes"))
                
            # Migración para la tabla scheduled_tasks
            result = conn.execute(text("PRAGMA table_info(scheduled_tasks)"))
            task_columns = [row[1] for row in result.fetchall()]
            if "alias" not in task_columns:
                conn.execute(text("ALTER TABLE scheduled_tasks ADD COLUMN alias TEXT DEFAULT NULL"))
            if "is_system" not in task_columns:
                conn.execute(text("ALTER TABLE scheduled_tasks ADD COLUMN is_system BOOLEAN DEFAULT 0"))
            if "command" not in task_columns:
                conn.execute(text("ALTER TABLE scheduled_tasks ADD COLUMN command TEXT DEFAULT NULL"))
            if "allow_auto_start_deps" not in task_columns:
                conn.execute(text("ALTER TABLE scheduled_tasks ADD COLUMN allow_auto_start_deps BOOLEAN DEFAULT 1"))
            if "allow_auto_stop_deps" not in task_columns:
                conn.execute(text("ALTER TABLE scheduled_tasks ADD COLUMN allow_auto_stop_deps BOOLEAN DEFAULT 1"))
            
            # Migración para reemplazar UNIQUE(name) por UNIQUE(name, software_type) en software_builds
            result = conn.execute(text("SELECT sql FROM sqlite_master WHERE type='table' AND name='software_builds'"))
            table_sql_row = result.fetchone()
            if table_sql_row and table_sql_row[0]:
                table_sql = table_sql_row[0]
                if "UNIQUE (name)" in table_sql or "name VARCHAR NOT NULL UNIQUE" in table_sql or "name TEXT NOT NULL UNIQUE" in table_sql or "UNIQUE(name)" in table_sql:
                    logger.info("Migrating software_builds to remove single-column UNIQUE(name) constraint...")
                    conn.execute(text("""
                        CREATE TABLE software_builds_mig_tmp (
                            id INTEGER PRIMARY KEY,
                            name VARCHAR NOT NULL,
                            software_type VARCHAR DEFAULT 'ffmpeg' NOT NULL,
                            source_type VARCHAR(32) DEFAULT 'compiled' NOT NULL,
                            version_tag VARCHAR NOT NULL,
                            binary_path VARCHAR,
                            system_path VARCHAR(512) DEFAULT NULL,
                            is_managed BOOLEAN DEFAULT 1 NOT NULL,
                            build_options JSON NOT NULL,
                            sdk_paths JSON,
                            install_path VARCHAR NOT NULL,
                            status VARCHAR DEFAULT 'pending',
                            is_default BOOLEAN DEFAULT 0,
                            sources_cleaned BOOLEAN DEFAULT 0,
                            auto_clean BOOLEAN DEFAULT 0,
                            disk_usage_mb INTEGER,
                            build_log_summary VARCHAR,
                            version_output VARCHAR,
                            created_at DATETIME,
                            built_at DATETIME,
                            storage_id INTEGER REFERENCES storages(id)
                        )
                    """))
                    conn.execute(text("""
                        INSERT INTO software_builds_mig_tmp (
                            id, name, software_type, version_tag, binary_path,
                            build_options, sdk_paths, install_path, status,
                            is_default, sources_cleaned, auto_clean,
                            disk_usage_mb, build_log_summary, version_output,
                            created_at, built_at, storage_id
                        )
                        SELECT
                            id, name, software_type, version_tag, binary_path,
                            build_options, sdk_paths, install_path, status,
                            is_default, sources_cleaned, auto_clean,
                            disk_usage_mb, build_log_summary, version_output,
                            created_at, built_at, storage_id
                        FROM software_builds
                    """))
                    conn.execute(text("DROP TABLE software_builds"))
                    conn.execute(text("ALTER TABLE software_builds_mig_tmp RENAME TO software_builds"))
            
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_software_builds_name_type ON software_builds(name, software_type)"))

            # Migración para columnas de la tabla software_builds (ejecutada SIEMPRE tras la recreación)
            result = conn.execute(text("PRAGMA table_info(software_builds)"))
            build_columns = [row[1] for row in result.fetchall()]
            if "auto_clean" not in build_columns:
                conn.execute(text("ALTER TABLE software_builds ADD COLUMN auto_clean BOOLEAN DEFAULT 0"))
            if "storage_id" not in build_columns:
                conn.execute(text("ALTER TABLE software_builds ADD COLUMN storage_id INTEGER REFERENCES storages(id) NULL"))
            if "source_type" not in build_columns:
                conn.execute(text("ALTER TABLE software_builds ADD COLUMN source_type VARCHAR(32) DEFAULT 'compiled' NOT NULL"))
            if "system_path" not in build_columns:
                conn.execute(text("ALTER TABLE software_builds ADD COLUMN system_path VARCHAR(512) DEFAULT NULL"))
            if "is_managed" not in build_columns:
                conn.execute(text("ALTER TABLE software_builds ADD COLUMN is_managed BOOLEAN DEFAULT 1 NOT NULL"))
            if "compiled_snapshot" not in build_columns:
                conn.execute(text("ALTER TABLE software_builds ADD COLUMN compiled_snapshot JSON DEFAULT NULL"))
            if "previous_revision" not in build_columns:
                conn.execute(text("ALTER TABLE software_builds ADD COLUMN previous_revision JSON DEFAULT NULL"))
            if "last_compile_error" not in build_columns:
                conn.execute(text("ALTER TABLE software_builds ADD COLUMN last_compile_error TEXT DEFAULT NULL"))
            if "ha_enabled" not in build_columns:
                conn.execute(text("ALTER TABLE software_builds ADD COLUMN ha_enabled BOOLEAN DEFAULT 0"))
            if "ha_build_uuid" not in build_columns:
                conn.execute(text("ALTER TABLE software_builds ADD COLUMN ha_build_uuid TEXT DEFAULT NULL"))
            if "ha_revision" not in build_columns:
                conn.execute(text("ALTER TABLE software_builds ADD COLUMN ha_revision INTEGER DEFAULT 0"))
            if "ha_sync_state" not in build_columns:
                conn.execute(text("ALTER TABLE software_builds ADD COLUMN ha_sync_state TEXT DEFAULT 'synced'"))
            if "ha_sync_error" not in build_columns:
                conn.execute(text("ALTER TABLE software_builds ADD COLUMN ha_sync_error TEXT DEFAULT NULL"))
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_software_builds_ha_uuid ON software_builds(ha_build_uuid) WHERE ha_build_uuid IS NOT NULL"))
                
            # Migración para la tabla system_settings
            result = conn.execute(text("PRAGMA table_info(system_settings)"))
            settings_columns = [row[1] for row in result.fetchall()]
            if "lcd_alias" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN lcd_alias TEXT DEFAULT 'NODE-01'"))
            if "lcd_enabled" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN lcd_enabled BOOLEAN DEFAULT 0"))
            if "lcd_port" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN lcd_port TEXT DEFAULT '/dev/ttyACM0'"))
            if "lcd_model" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN lcd_model TEXT DEFAULT 'cfa635'"))
            if "lcd_brightness" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN lcd_brightness INTEGER DEFAULT 100"))
            if "lcd_dim_brightness" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN lcd_dim_brightness INTEGER DEFAULT 20"))
            if "lcd_dim_timeout" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN lcd_dim_timeout INTEGER DEFAULT 30"))
            if "lcd_led0_profile" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN lcd_led0_profile TEXT DEFAULT 'heartbeat'"))
            if "lcd_led1_profile" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN lcd_led1_profile TEXT DEFAULT 'streams'"))
            if "lcd_led2_profile" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN lcd_led2_profile TEXT DEFAULT 'tasks'"))
            if "lcd_led3_profile" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN lcd_led3_profile TEXT DEFAULT 'alert'"))
            if "auto_reload_ssl_services" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN auto_reload_ssl_services BOOLEAN DEFAULT 1"))
            if "brute_force_enabled" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN brute_force_enabled BOOLEAN DEFAULT 1"))
            if "brute_force_max_attempts" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN brute_force_max_attempts INTEGER DEFAULT 5"))
            if "brute_force_window_seconds" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN brute_force_window_seconds INTEGER DEFAULT 300"))
            if "brute_force_lockout_seconds" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN brute_force_lockout_seconds INTEGER DEFAULT 900"))
            if "brute_force_whitelist" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN brute_force_whitelist TEXT DEFAULT NULL"))
            if "thermal_warning_threshold" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN thermal_warning_threshold INTEGER DEFAULT 75"))
            if "thermal_critical_threshold" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN thermal_critical_threshold INTEGER DEFAULT 85"))
            if "thermal_active_protection" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN thermal_active_protection BOOLEAN DEFAULT 0"))
            if "discovery_beacon_enabled" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN discovery_beacon_enabled BOOLEAN DEFAULT 1"))
            if "cloudhub_enabled" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN cloudhub_enabled BOOLEAN DEFAULT 0"))
            if "cloudhub_url" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN cloudhub_url TEXT DEFAULT NULL"))
            if "cloudhub_node_id" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN cloudhub_node_id TEXT DEFAULT NULL"))
            if "cloudhub_tunnel_secret" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN cloudhub_tunnel_secret TEXT DEFAULT NULL"))
            if "cloudhub_sso_enabled" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN cloudhub_sso_enabled BOOLEAN DEFAULT 1"))
            if "cloudhub_org_name" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN cloudhub_org_name TEXT DEFAULT NULL"))
            if "cloudhub_group_name" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN cloudhub_group_name TEXT DEFAULT NULL"))
            if "metrics_exporter_enabled" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN metrics_exporter_enabled BOOLEAN DEFAULT 0"))
            if "metrics_exporter_token" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN metrics_exporter_token TEXT DEFAULT NULL"))
            if "metrics_exporter_allowed_ips" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN metrics_exporter_allowed_ips TEXT DEFAULT NULL"))
            if "broadcast_standard" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN broadcast_standard TEXT DEFAULT '50hz'"))
            if "default_decklink_format" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN default_decklink_format TEXT DEFAULT 'Hi50'"))
            if "ha_node_id" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN ha_node_id TEXT DEFAULT NULL"))
            if "ha_weight" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN ha_weight INTEGER DEFAULT 100"))
            if "ha_ssl_trigger_key" not in settings_columns:
                conn.execute(text("ALTER TABLE system_settings ADD COLUMN ha_ssl_trigger_key TEXT DEFAULT NULL"))

            # Storages table migrations

            res_storage = conn.execute(text("PRAGMA table_info(storages)"))
            storage_columns = [row[1] for row in res_storage.fetchall()]
            if "route_path" not in storage_columns:
                conn.execute(text("ALTER TABLE storages ADD COLUMN route_path TEXT"))
            if "is_ha_shared" not in storage_columns:
                conn.execute(text("ALTER TABLE storages ADD COLUMN is_ha_shared BOOLEAN DEFAULT 0"))
            if "ha_storage_key" not in storage_columns:
                conn.execute(text("ALTER TABLE storages ADD COLUMN ha_storage_key TEXT DEFAULT NULL"))
            if "ha_storage_fs_type" not in storage_columns:
                conn.execute(text("ALTER TABLE storages ADD COLUMN ha_storage_fs_type TEXT DEFAULT NULL"))
            if "ha_storage_verified_at" not in storage_columns:
                conn.execute(text("ALTER TABLE storages ADD COLUMN ha_storage_verified_at DATETIME DEFAULT NULL"))
            if "ha_storage_verify_status" not in storage_columns:
                conn.execute(text("ALTER TABLE storages ADD COLUMN ha_storage_verify_status TEXT DEFAULT 'unverified'"))
            if "ha_storage_verify_detail" not in storage_columns:
                conn.execute(text("ALTER TABLE storages ADD COLUMN ha_storage_verify_detail TEXT DEFAULT NULL"))
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_storages_ha_storage_key ON storages(ha_storage_key) WHERE ha_storage_key IS NOT NULL"))

            # Services table migrations (peer federation)
            res_services = conn.execute(text("PRAGMA table_info(services)"))
            services_columns = [row[1] for row in res_services.fetchall()]
            if "is_shared_with_peers" not in services_columns:
                conn.execute(text("ALTER TABLE services ADD COLUMN is_shared_with_peers BOOLEAN DEFAULT 0"))
            if "allow_peer_lease" not in services_columns:
                conn.execute(text("ALTER TABLE services ADD COLUMN allow_peer_lease BOOLEAN DEFAULT 0"))
            if "ha_enabled" not in services_columns:
                conn.execute(text("ALTER TABLE services ADD COLUMN ha_enabled BOOLEAN DEFAULT 0"))
            if "ha_uuid" not in services_columns:
                conn.execute(text("ALTER TABLE services ADD COLUMN ha_uuid TEXT DEFAULT NULL"))
            if "ha_trigger_key" not in services_columns:
                conn.execute(text("ALTER TABLE services ADD COLUMN ha_trigger_key TEXT DEFAULT NULL"))
            if "ha_policy" not in services_columns:
                conn.execute(text("ALTER TABLE services ADD COLUMN ha_policy TEXT DEFAULT 'master_only'"))
            if "ha_critical_for_health" not in services_columns:
                conn.execute(text("ALTER TABLE services ADD COLUMN ha_critical_for_health BOOLEAN DEFAULT 0"))
            if "ha_desired_running" not in services_columns:
                conn.execute(text("ALTER TABLE services ADD COLUMN ha_desired_running BOOLEAN DEFAULT 1"))
            if "ha_revision" not in services_columns:
                conn.execute(text("ALTER TABLE services ADD COLUMN ha_revision INTEGER DEFAULT 0"))
            if "ha_origin_node" not in services_columns:
                conn.execute(text("ALTER TABLE services ADD COLUMN ha_origin_node TEXT DEFAULT NULL"))
            if "ha_sync_state" not in services_columns:
                conn.execute(text("ALTER TABLE services ADD COLUMN ha_sync_state TEXT DEFAULT 'synced'"))
            if "ha_sync_error" not in services_columns:
                conn.execute(text("ALTER TABLE services ADD COLUMN ha_sync_error TEXT DEFAULT NULL"))
            if "ha_config_hash" not in services_columns:
                conn.execute(text("ALTER TABLE services ADD COLUMN ha_config_hash TEXT DEFAULT NULL"))
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_services_ha_uuid ON services(ha_uuid) WHERE ha_uuid IS NOT NULL"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_services_ha_trigger_key ON services(ha_trigger_key)"))
            conn.execute(text("UPDATE services SET ha_revision = 1 WHERE ha_enabled = 1 AND (ha_revision IS NULL OR ha_revision = 0)"))

            # Peer Inbound Keys HA migrations
            res_inbound = conn.execute(text("PRAGMA table_info(peer_inbound_keys)"))
            inbound_columns = [row[1] for row in res_inbound.fetchall()]
            if "allow_ha_replication" not in inbound_columns:
                conn.execute(text("ALTER TABLE peer_inbound_keys ADD COLUMN allow_ha_replication BOOLEAN DEFAULT 0"))
            if "ha_ssl_sync_enabled" not in inbound_columns:
                conn.execute(text("ALTER TABLE peer_inbound_keys ADD COLUMN ha_ssl_sync_enabled BOOLEAN DEFAULT 0"))
            if "ha_group" not in inbound_columns:
                conn.execute(text("ALTER TABLE peer_inbound_keys ADD COLUMN ha_group TEXT DEFAULT NULL"))
            if "ha_weight" not in inbound_columns:
                conn.execute(text("ALTER TABLE peer_inbound_keys ADD COLUMN ha_weight INTEGER DEFAULT 100"))
            if "node_role" not in inbound_columns:
                conn.execute(text("ALTER TABLE peer_inbound_keys ADD COLUMN node_role TEXT DEFAULT 'member'"))

            # Peer Remote Nodes HA migrations
            res_remote = conn.execute(text("PRAGMA table_info(peer_remote_nodes)"))
            remote_columns = [row[1] for row in res_remote.fetchall()]
            if "allow_ha_replication" not in remote_columns:
                conn.execute(text("ALTER TABLE peer_remote_nodes ADD COLUMN allow_ha_replication BOOLEAN DEFAULT 0"))
            if "ha_ssl_sync_enabled" not in remote_columns:
                conn.execute(text("ALTER TABLE peer_remote_nodes ADD COLUMN ha_ssl_sync_enabled BOOLEAN DEFAULT 0"))
            if "ha_group" not in remote_columns:
                conn.execute(text("ALTER TABLE peer_remote_nodes ADD COLUMN ha_group TEXT DEFAULT NULL"))
            if "ha_weight" not in remote_columns:
                conn.execute(text("ALTER TABLE peer_remote_nodes ADD COLUMN ha_weight INTEGER DEFAULT 100"))
            if "node_role" not in remote_columns:
                conn.execute(text("ALTER TABLE peer_remote_nodes ADD COLUMN node_role TEXT DEFAULT 'member'"))

            # HA Triggers HA-3A election migrations
            res_triggers = conn.execute(text("PRAGMA table_info(ha_triggers)"))
            trigger_columns = [row[1] for row in res_triggers.fetchall()]
            if trigger_columns:
                if "election_heartbeat_interval_seconds" not in trigger_columns:
                    conn.execute(text("ALTER TABLE ha_triggers ADD COLUMN election_heartbeat_interval_seconds INTEGER DEFAULT 2"))
                if "election_lease_ttl_seconds" not in trigger_columns:
                    conn.execute(text("ALTER TABLE ha_triggers ADD COLUMN election_lease_ttl_seconds INTEGER DEFAULT 10"))
                if "election_preempt" not in trigger_columns:
                    conn.execute(text("ALTER TABLE ha_triggers ADD COLUMN election_preempt BOOLEAN DEFAULT 0"))
                if "election_peer_ids" not in trigger_columns:
                    conn.execute(text("ALTER TABLE ha_triggers ADD COLUMN election_peer_ids JSON DEFAULT NULL"))

            # Verify/insert schema version
            result = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='schema_info'"))
            if result.fetchone():
                res_ver = conn.execute(text("SELECT version FROM schema_info ORDER BY id DESC LIMIT 1"))
                row = res_ver.fetchone()
                if not row:
                    conn.execute(
                        text("INSERT INTO schema_info (version, applied_at) VALUES (:version, datetime('now'))"),
                        {"version": __schema_version__}
                    )
                else:
                    db_version = row[0]
                    if db_version != __schema_version__:
                        conn.execute(
                            text("INSERT INTO schema_info (version, applied_at) VALUES (:version, datetime('now'))"),
                            {"version": __schema_version__}
                        )
        
        # Seed default storages if the table is empty
        from database.models import Storage
        db = SessionLocal()
        try:
            if db.query(Storage).count() == 0:
                default_storages = [
                    Storage(
                        name="Default Build Storage",
                        path=os.path.abspath("ffmpeg_builds"),
                        type="build",
                        is_default=True
                    ),
                    Storage(
                        name="Default Media Storage",
                        path=os.path.abspath("data/uploads"),
                        type="media",
                        is_default=True
                    ),
                    Storage(
                        name="Default SDK Storage",
                        path=os.path.abspath("data/sdks"),
                        type="sdk",
                        is_default=True
                    ),
                    Storage(
                        name="Default Preview Storage",
                        path=os.path.abspath("/tmp/ffmpeg-gui-previews"),
                        type="preview",
                        is_default=True
                    ),
                    Storage(
                        name="Default Logs Storage",
                        path=os.path.abspath("data/logs"),
                        type="logs",
                        is_default=True
                    ),
                    Storage(
                        name="Default Cache Storage",
                        path="/dev/shm/ffmpeg-gui-cache" if os.path.exists("/dev/shm") else os.path.abspath("data/cache"),
                        type="cache",
                        is_default=True
                    )
                ]
                for st in default_storages:
                    try:
                        os.makedirs(st.path, exist_ok=True)
                    except Exception:
                        pass
                db.add_all(default_storages)
                db.commit()
            else:
                # Ensure Default Logs Storage is seeded if logs type storages are missing
                if db.query(Storage).filter(Storage.type == "logs").count() == 0:
                    logs_dir = os.path.abspath("data/logs")
                    try:
                        os.makedirs(logs_dir, exist_ok=True)
                    except Exception:
                        pass
                    db.add(Storage(
                        name="Default Logs Storage",
                        path=logs_dir,
                        type="logs",
                        is_default=True
                    ))
                    db.commit()

                # Ensure Default Cache Storage is seeded if cache type storages are missing
                if db.query(Storage).filter(Storage.type == "cache").count() == 0:
                    cache_dir = "/dev/shm/ffmpeg-gui-cache" if os.path.exists("/dev/shm") else os.path.abspath("data/cache")
                    try:
                        os.makedirs(cache_dir, exist_ok=True)
                    except Exception:
                        pass
                    db.add(Storage(
                        name="Default Cache Storage",
                        path=cache_dir,
                        type="cache",
                        is_default=True
                    ))
                    db.commit()

            # Ensure essential data directories exist on disk regardless of DB state
            for dir_to_ensure in ["data/logs", "data/sdks", "data/cache", "data/uploads", "ffmpeg_builds"]:
                try:
                    os.makedirs(os.path.abspath(dir_to_ensure), exist_ok=True)
                except Exception:
                    pass

            # Ensure all configured storage directories exist on disk/RAM
            # (critical on reboots for volatile RAM mounts like /dev/shm/ffmpeg-gui-cache)
            for st in db.query(Storage).all():
                if st.path:
                    try:
                        os.makedirs(st.path, exist_ok=True)
                    except Exception:
                        pass

            # Seed system log rotation task if missing
            from database.models import ScheduledTask
            from utils.cron_helper import CronHelper
            log_rotate_task = db.query(ScheduledTask).filter(ScheduledTask.command == "system://log_rotate").first()
            if not log_rotate_task:
                is_active = False
                config_path = os.environ.get("CONFIG_FILE_PATH")
                if config_path and os.path.exists(config_path):
                    try:
                        import configparser
                        config = configparser.ConfigParser()
                        config.read(config_path)
                        if "logging" in config:
                            mode = config["logging"].get("mode", "journalctl")
                            is_active = (mode in ("file", "both"))
                    except Exception:
                        pass
                
                task = ScheduledTask(
                    name="System Log Rotation and Retention Cleanup",
                    command="system://log_rotate",
                    is_system=True,
                    is_active=is_active,
                    schedule_type="recurring",
                    schedule_cron="0 0 * * *",
                    next_run=CronHelper.get_next_run("0 0 * * *") if is_active else None,
                    input_config={},
                    output_config={},
                    codec_config={}
                )
                db.add(task)
                db.commit()

            # Seed & normalize System Task #2: SSL Auto-Renewal Routine
            ssl_renew_task = db.query(ScheduledTask).filter(ScheduledTask.command == "system://ssl_renew").first()
            is_ssl_acme = False
            config_path = os.environ.get("CONFIG_FILE_PATH")
            if config_path and os.path.exists(config_path):
                try:
                    import configparser
                    from services.cert_manager import CertificateManager
                    config = configparser.ConfigParser()
                    config.read(config_path)
                    cert_mgr = CertificateManager()
                    cert_status = cert_mgr.get_cert_status()
                    if "ssl" in config:
                        mode = config["ssl"].get("mode", "disabled")
                        is_ssl_acme = (mode == "acme" and cert_status.get("valid", False) and cert_status.get("mode") in ("acme", "acme_replica"))
                except Exception:
                    pass

            if not ssl_renew_task:
                ssl_task = ScheduledTask(
                    name="System SSL/TLS Certificate Auto-Renewal Routine",
                    command="system://ssl_renew",
                    is_system=True,
                    is_active=is_ssl_acme,
                    schedule_type="recurring",
                    schedule_cron="0 3 * * *",
                    next_run=CronHelper.get_next_run("0 3 * * *") if is_ssl_acme else None,
                    input_config={},
                    output_config={},
                    codec_config={}
                )
                db.add(ssl_task)
                db.commit()
            else:
                if ssl_renew_task.is_active != is_ssl_acme:
                    ssl_renew_task.is_active = is_ssl_acme
                    ssl_renew_task.next_run = CronHelper.get_next_run("0 3 * * *") if is_ssl_acme else None
                    db.commit()

            # Seed pre-existing SDKs on disk if not registered in InstalledSdk
            from database.models import InstalledSdk
            default_sdk_storage = db.query(Storage).filter(Storage.type == "sdk", Storage.is_default == True).first()
            sdk_base_path = default_sdk_storage.path if default_sdk_storage else os.path.abspath("data/sdks")
            if os.path.exists(sdk_base_path):
                for sdk_type in ["decklink", "ndi"]:
                    type_dir = os.path.join(sdk_base_path, sdk_type)
                    if os.path.exists(type_dir) and os.path.isdir(type_dir):
                        for version in os.listdir(type_dir):
                            version_path = os.path.join(type_dir, version)
                            if not os.path.isdir(version_path):
                                continue
                            existing = db.query(InstalledSdk).filter(
                                InstalledSdk.target_app == "ffmpeg",
                                InstalledSdk.sdk_type == sdk_type,
                                InstalledSdk.version == version
                            ).first()
                            if not existing:
                                total_bytes = 0
                                for root_d, _, files in os.walk(version_path):
                                    for f in files:
                                        try:
                                            total_bytes += os.path.getsize(os.path.join(root_d, f))
                                        except OSError:
                                            pass
                                name = f"Blackmagic DeckLink SDK v{version}" if sdk_type == "decklink" else f"NewTek NDI SDK v{version}"
                                new_sdk = InstalledSdk(
                                    target_app="ffmpeg",
                                    sdk_type=sdk_type,
                                    name=name,
                                    version=version,
                                    storage_id=default_sdk_storage.id if default_sdk_storage else None,
                                    relative_path=os.path.join(sdk_type, version),
                                    size_bytes=total_bytes,
                                    status="ready"
                                )
                                db.add(new_sdk)
                                logger.info(f"Seeded pre-existing disk SDK: {sdk_type} v{version}")
                db.commit()

            # Backfill compiled_snapshot for pre-existing ready compiled builds (schema 2.8.0)
            from database.models import SoftwareBuild
            from core.forge_revisions import build_recipe_snapshot
            ready_without_snapshot = db.query(SoftwareBuild).filter(
                SoftwareBuild.status == "ready",
                SoftwareBuild.compiled_snapshot.is_(None),
            ).all()
            updated_snapshots = 0
            for b in ready_without_snapshot:
                if (b.source_type or "compiled") != "compiled":
                    continue
                b.compiled_snapshot = build_recipe_snapshot(
                    b.version_tag,
                    b.build_options,
                    b.sdk_paths,
                    b.software_type or "ffmpeg",
                )
                updated_snapshots += 1
            if updated_snapshots > 0:
                db.commit()
                logger.info(f"Backfilled compiled_snapshot for {updated_snapshots} existing Forge build(s)")

            # Auto-seed ha_node_id on SystemSettings if missing (schema 2.11.0)
            from database.models import SystemSettings
            import uuid as _uuid_mod
            settings_row = db.query(SystemSettings).first()
            if settings_row and not settings_row.ha_node_id:
                settings_row.ha_node_id = str(_uuid_mod.uuid4())
                db.commit()
        finally:
            db.close()
    except Exception as e:
        logger.exception(f"Database initialization failed: {e}")
        raise e

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
