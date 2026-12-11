import asyncio
import datetime
import logging
import os
import posixpath
import time
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

logger = logging.getLogger("MediaRecording")

SEGMENTS_LIST_DIR = "/tmp/ffmpeg-gui/segments"

SEGMENT_CONTAINER_SPECS: Dict[str, Dict[str, Any]] = {
    # Crash-safe video-capable segment formats
    "mp4_frag": {
        "key": "mp4_frag",
        "ext": "mp4",
        "segment_format": "mp4",
        "segment_format_options": "movflags=+frag_keyframe+empty_moov+default_base_moof",
        "audio_only": False,
        "browser_playable": True,
    },
    "mkv": {
        "key": "mkv",
        "ext": "mkv",
        "segment_format": "matroska",
        "segment_format_options": None,
        "audio_only": False,
        "browser_playable": False,
    },
    "mpegts": {
        "key": "mpegts",
        "ext": "ts",
        "segment_format": "mpegts",
        "segment_format_options": None,
        "audio_only": False,
        "browser_playable": False,
    },
    # Crash-safe audio-only segment formats
    "mka": {
        "key": "mka",
        "ext": "mka",
        "segment_format": "matroska",
        "segment_format_options": None,
        "audio_only": True,
        "browser_playable": False,
    },
    "mp3": {
        "key": "mp3",
        "ext": "mp3",
        "segment_format": "mp3",
        "segment_format_options": None,
        "audio_only": True,
        "browser_playable": True,
    },
    "ogg": {
        "key": "ogg",
        "ext": "ogg",
        "segment_format": "ogg",
        "segment_format_options": None,
        "audio_only": True,
        "browser_playable": True,
    },
    "flac": {
        "key": "flac",
        "ext": "flac",
        "segment_format": "flac",
        "segment_format_options": None,
        "audio_only": True,
        "browser_playable": True,
    },
    "aac": {
        "key": "aac",
        "ext": "aac",
        "segment_format": "adts",
        "segment_format_options": None,
        "audio_only": True,
        "browser_playable": True,
    },
}

_KNOWN_MEDIA_EXTENSIONS = {
    ".mp4", ".m4v", ".mov", ".mkv", ".ts", ".m2ts", ".webm",
    ".mka", ".mp3", ".ogg", ".oga", ".opus", ".flac", ".aac", ".wav", ".flv", ".avi",
}


def resolve_segment_container_spec(container: Optional[str], has_video: bool) -> Dict[str, Any]:
    """Select a crash-safe segment container spec appropriate for video or audio-only streams."""
    raw = (container or "").strip().lower()
    if has_video:
        if raw in ("", "mp4", "mp4_frag", "mov", "fragmented_mp4"):
            return dict(SEGMENT_CONTAINER_SPECS["mp4_frag"])
        if raw in ("mkv", "matroska"):
            return dict(SEGMENT_CONTAINER_SPECS["mkv"])
        if raw in ("mpegts", "ts"):
            return dict(SEGMENT_CONTAINER_SPECS["mpegts"])
        return dict(SEGMENT_CONTAINER_SPECS["mkv"])

    # Audio-only streams
    if raw in ("mp3", "ogg", "flac", "aac", "mka", "mpegts"):
        return dict(SEGMENT_CONTAINER_SPECS[raw])
    if raw in ("mkv", "matroska"):
        return dict(SEGMENT_CONTAINER_SPECS["mka"])
    if raw in ("mp4", "mp4_frag", "mov"):
        return dict(SEGMENT_CONTAINER_SPECS["aac"])
    return dict(SEGMENT_CONTAINER_SPECS["mka"])


def sanitize_filename_prefix(raw: Optional[str], default: str = "recording") -> str:
    """Normalize a single filename stem (no slashes, traversal, control bytes, or extension)."""
    txt = str(raw or "").strip()
    txt = txt.replace("/", "_").replace("\\", "_").replace("\x00", "")
    txt = "".join(ch for ch in txt if ord(ch) >= 32)
    if txt in ("", ".", ".."):
        return default
    stem, ext = os.path.splitext(txt)
    if ext.lower() in _KNOWN_MEDIA_EXTENSIONS and stem:
        txt = stem
    txt = txt.lstrip(".").strip()
    return txt or default


def _clean_entity_id(entity_id: Any) -> str:
    if entity_id is None:
        return "preview"
    if hasattr(entity_id, "_mock_name") or "Mock" in type(entity_id).__name__:
        return "preview"
    s = str(entity_id).strip()
    return s if s else "preview"


def get_segment_list_path(service_id: Any) -> str:
    """Return the path to FFmpeg's flat -segment_list file for a service."""
    os.makedirs(SEGMENTS_LIST_DIR, exist_ok=True)
    return os.path.join(SEGMENTS_LIST_DIR, f"svc_{_clean_entity_id(service_id)}_segments.txt")


def is_valid_wallclock_segment_duration(seconds: Any) -> bool:
    """Return True iff seconds cleanly divides 3600s (1h) within [60, 3600]."""
    try:
        dur = int(seconds)
    except (TypeError, ValueError):
        return False
    if dur < 60 or dur > 3600:
        return False
    return (3600 % dur) == 0


def compute_wallclock_keyframe_expr(
    seg_dur: int,
    now: Optional[datetime.datetime] = None,
) -> str:
    """Return an FFmpeg -force_key_frames expr aligned to the next wallclock boundary."""
    cur = now or datetime.datetime.now()
    secs_since_midnight = cur.hour * 3600 + cur.minute * 60 + cur.second
    rem = seg_dur - (secs_since_midnight % seg_dur)
    if rem == seg_dur:
        rem = 0
    if rem > 0:
        return f"expr:gte(t,{rem}+n_forced*{seg_dur})"
    return f"expr:gte(t,n_forced*{seg_dur})"


def build_service_segment_pattern(
    output_cfg: dict,
    has_video: bool = True,
) -> Tuple[str, str, str, Dict[str, Any]]:
    """Build strftime segmented output path, target directory, clean prefix, and format spec."""
    spec = resolve_segment_container_spec(output_cfg.get("container"), has_video=has_video)
    resolved_dir = (output_cfg.get("_resolved_dir") or "").strip()

    if resolved_dir:
        out_dir = resolved_dir
        prefix = sanitize_filename_prefix(
            output_cfg.get("filename_prefix") or output_cfg.get("name"),
            default="recording",
        )
    else:
        raw_path = (output_cfg.get("path") or "").strip()
        if not raw_path:
            out_dir = "."
            prefix = sanitize_filename_prefix(output_cfg.get("filename_prefix"), default="recording")
        elif raw_path.endswith(("/", "\\")) or os.path.isdir(raw_path):
            out_dir = raw_path.rstrip("/\\") or "."
            prefix = sanitize_filename_prefix(output_cfg.get("filename_prefix"), default="recording")
        else:
            out_dir = os.path.dirname(raw_path) or "."
            base_stem = os.path.splitext(os.path.basename(raw_path))[0]
            prefix = sanitize_filename_prefix(
                output_cfg.get("filename_prefix") or base_stem,
                default="recording",
            )

    tz_suffix = "_%Z" if bool(output_cfg.get("align_to_clock")) else ""
    pattern = os.path.join(out_dir, f"{prefix}_%Y-%m-%d_%H-%M-%S{tz_suffix}.{spec['ext']}")
    return pattern, out_dir, prefix, spec


def _container_extension(container: Optional[str], fallback: str = "mp4") -> str:
    c = (container or "").strip().lower()
    if c in ("mp4", "mp4_frag", "fragmented_mp4"):
        return "mp4"
    if c in ("mpegts", "ts"):
        return "ts"
    if c in ("matroska", "mkv"):
        return "mkv"
    if c in ("mka", "mp3", "ogg", "flac", "aac", "mov", "webm", "wav"):
        return c
    return fallback


def resolve_task_output_path(
    output_cfg: dict,
    schedule_type: str = "manual",
    now: Optional[datetime.datetime] = None,
) -> str:
    """Resolve concrete output path for a Task execution honoring collision mode (timestamp vs overwrite)."""
    pre_resolved = output_cfg.get("_resolved_execution_path")
    if isinstance(pre_resolved, str) and pre_resolved.strip():
        return pre_resolved.strip()

    collision_mode = (
        output_cfg.get("output_collision_mode")
        or ("timestamp" if schedule_type == "recurring" else "overwrite")
    )
    ext = _container_extension(output_cfg.get("container"), fallback="mp4")
    resolved_dir = (output_cfg.get("_resolved_dir") or "").strip()

    if resolved_dir:
        prefix = sanitize_filename_prefix(output_cfg.get("filename_prefix"), default="task_output")
        base_path = os.path.join(resolved_dir, f"{prefix}.{ext}")
    else:
        raw_path = (output_cfg.get("path") or "").strip() or f"output.{ext}"
        stem, orig_ext = os.path.splitext(raw_path)
        if not orig_ext:
            base_path = f"{raw_path}.{ext}"
        else:
            base_path = raw_path

    if collision_mode == "timestamp":
        ts = (now or datetime.datetime.utcnow()).strftime("%Y-%m-%d_%H-%M-%S")
        stem, ext_dot = os.path.splitext(base_path)
        return f"{stem}_{ts}{ext_dot or f'.{ext}'}"

    return base_path


def _ensure_folder_for_rel_dir(db, storage, rel_dir: str):
    """Ensure MediaFolder rows exist down to rel_dir inside storage and return the leaf folder."""
    from database.models import MediaFolder
    from core.media_manager import CLOUDHUB_ROOT_DIR, ensure_storage_system_folders

    owner_root, cloudhub_root = ensure_storage_system_folders(db, storage)
    clean_rel = (rel_dir or "").strip("/")
    if not clean_rel:
        return owner_root

    existing = (
        db.query(MediaFolder)
        .filter(MediaFolder.storage_id == storage.id, MediaFolder.relative_dir == clean_rel)
        .first()
    )
    if existing:
        return existing

    # Walk segments progressively so parent_id stays valid
    parts = clean_rel.split("/")
    in_cloudhub = parts[0] == CLOUDHUB_ROOT_DIR
    parent = cloudhub_root if in_cloudhub else owner_root
    start_idx = 1 if in_cloudhub else 0

    current_rel = CLOUDHUB_ROOT_DIR if in_cloudhub else ""
    for part in parts[start_idx:]:
        current_rel = f"{current_rel}/{part}" if current_rel else part
        folder = (
            db.query(MediaFolder)
            .filter(MediaFolder.storage_id == storage.id, MediaFolder.relative_dir == current_rel)
            .first()
        )
        if not folder:
            folder = MediaFolder(
                storage_id=storage.id,
                parent_id=parent.id,
                name=part,
                relative_dir=current_rel,
                is_system=False,
                is_owner_folder=not in_cloudhub,
                owner_username=None,
                visibility="shared_write" if in_cloudhub else "private",
                created_by="system",
            )
            db.add(folder)
            db.commit()
            db.refresh(folder)
        parent = folder
    return parent


def _find_storage_and_relpath(db, abs_path: str) -> Optional[Tuple[Any, str]]:
    """Return (Storage, rel_posix) if abs_path resides inside a Storage(type='media'), else None."""
    from database.models import Storage
    from core.media_manager import UPLOADS_STAGING_DIR

    if not abs_path:
        return None
    try:
        abs_real = os.path.realpath(os.path.abspath(abs_path))
    except OSError:
        return None

    storages = db.query(Storage).filter(Storage.type == "media").all()
    # Prefer deepest matching storage root in case of nested paths
    best: Optional[Tuple[Any, str, int]] = None
    for st in storages:
        if not st.path:
            continue
        try:
            st_real = os.path.realpath(os.path.abspath(st.path))
            if os.path.commonpath([st_real, abs_real]) == st_real and abs_real != st_real:
                rel_raw = os.path.relpath(abs_real, st_real).replace(os.sep, "/").strip("/")
                if rel_raw.startswith(UPLOADS_STAGING_DIR):
                    continue
                if best is None or len(st_real) > best[2]:
                    best = (st, rel_raw, len(st_real))
        except Exception:
            continue

    if best is None:
        return None
    return best[0], best[1]


async def upsert_and_ingest_media_file(
    db_session_factory: Callable,
    abs_path: str,
    *,
    origin: str = "ffmpeg_output",
    status: str = "ingesting",
    source_service_id: Optional[int] = None,
    source_task_id: Optional[int] = None,
    created_by: str = "system",
    created_channel: str = "ffmpeg",
    run_probe: bool = True,
) -> Optional[int]:
    """Catalog an FFmpeg-produced file if inside a Media Storage and optionally probe via MediaIngestor."""
    from database.models import MediaAsset
    from core.media_ingestor import classify_by_extension, media_ingestor

    if not abs_path or not os.path.isfile(abs_path):
        return None

    try:
        stat = os.stat(abs_path)
    except OSError:
        return None

    asset_id: Optional[int] = None
    with db_session_factory() as db:
        found = _find_storage_and_relpath(db, abs_path)
        if not found:
            return None
        storage, rel_path = found
        rel_dir = posixpath.dirname(rel_path)
        if rel_dir == ".":
            rel_dir = ""
        folder = _ensure_folder_for_rel_dir(db, storage, rel_dir)
        filename = posixpath.basename(rel_path)
        inferred_kind = classify_by_extension(filename)["media_kind"]

        asset = (
            db.query(MediaAsset)
            .filter(MediaAsset.storage_id == storage.id, MediaAsset.relative_path == rel_path)
            .first()
        )
        if asset:
            # Never downgrade an already finalized recording back to 'recording'
            if asset.status == "ready" and status == "recording":
                return asset.id
            # Skip redundant re-probing when an existing closed segment is already ready with matching file stats
            if (
                run_probe
                and asset.status == "ready"
                and asset.size_bytes == stat.st_size
                and asset.mtime_ns == stat.st_mtime_ns
            ):
                return asset.id
            asset.folder_id = folder.id
            asset.filename = filename
            asset.size_bytes = stat.st_size
            asset.mtime_ns = stat.st_mtime_ns
            asset.origin = origin
            asset.status = status
            if (asset.media_kind or "other") == "other" and inferred_kind != "other":
                asset.media_kind = inferred_kind
            if source_service_id is not None:
                asset.source_service_id = source_service_id
            if source_task_id is not None:
                asset.source_task_id = source_task_id
        else:
            asset = MediaAsset(
                storage_id=storage.id,
                folder_id=folder.id,
                relative_path=rel_path,
                filename=filename,
                media_kind=inferred_kind,
                status=status,
                origin=origin,
                size_bytes=stat.st_size,
                mtime_ns=stat.st_mtime_ns,
                source_service_id=source_service_id,
                source_task_id=source_task_id,
                created_by=created_by,
                created_channel=created_channel,
            )
            db.add(asset)
        db.commit()
        db.refresh(asset)
        asset_id = asset.id

    if run_probe and asset_id is not None:
        await media_ingestor.ingest_asset(asset_id, db_session_factory)
    return asset_id


def enforce_service_max_segments(
    db_session_factory: Callable,
    service_id: int,
    max_segments: int,
) -> int:
    """FIFO prune closed segments belonging to service_id beyond max_segments."""
    if not max_segments or int(max_segments) <= 0:
        return 0
    max_keep = int(max_segments)

    from database.models import MediaAsset, Storage
    from core.media_manager import delete_asset_thumbnail, find_asset_references, resolve_safe_path

    removed = 0
    with db_session_factory() as db:
        candidates = (
            db.query(MediaAsset)
            .filter(
                MediaAsset.source_service_id == service_id,
                MediaAsset.status == "ready",
            )
            .order_by(MediaAsset.created_at.asc(), MediaAsset.id.asc())
            .all()
        )
        if len(candidates) <= max_keep:
            return 0

        storage_cache: Dict[int, str] = {}
        excess = len(candidates) - max_keep
        for asset in candidates:
            if removed >= excess:
                break
            st_path = storage_cache.get(asset.storage_id)
            if st_path is None:
                st = db.query(Storage).filter(Storage.id == asset.storage_id).first()
                st_path = st.path if st else ""
                storage_cache[asset.storage_id] = st_path

            # Never delete segments currently referenced by another service/task
            refs = find_asset_references(db, asset, storage_path=st_path)
            if refs:
                continue

            if st_path:
                try:
                    abs_file = resolve_safe_path(st_path, asset.relative_path)
                    if os.path.isfile(abs_file):
                        os.unlink(abs_file)
                except Exception as err:
                    logger.debug(f"Failed unlinking pruned segment {asset.relative_path}: {err}")
                delete_asset_thumbnail(st_path, asset.id)

            db.delete(asset)
            removed += 1

        if removed > 0:
            db.commit()

    return removed


class ServiceSegmentWatcher:
    """Watches FFmpeg -segment_list flat output for a 24/7 recording service."""

    def __init__(
        self,
        service_id: int,
        db_session_factory: Callable,
        out_dir: str,
        prefix: str,
        ext: str,
        segment_list_path: str,
        max_segments: int = 0,
        poll_interval: float = 2.0,
    ):
        self.service_id = service_id
        self.db_session_factory = db_session_factory
        self.out_dir = out_dir
        self.prefix = prefix
        self.ext = ext
        self.segment_list_path = segment_list_path
        self.max_segments = int(max_segments or 0)
        self.poll_interval = float(poll_interval)
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._closed_paths: set = set()
        self._started_at_ns: Optional[int] = None
        self._finalized = False

    def prepare(self) -> None:
        """Create target dir and reset segment list file before FFmpeg spawns."""
        os.makedirs(self.out_dir, exist_ok=True)
        os.makedirs(os.path.dirname(self.segment_list_path), exist_ok=True)
        with open(self.segment_list_path, "w", encoding="utf-8"):
            pass
        self._closed_paths.clear()
        self._started_at_ns = time.time_ns()
        self._finalized = False

    def attach_existing(self, started_at_ts: Optional[float] = None) -> None:
        """Attach to an already-running FFmpeg service without truncating its segment list."""
        os.makedirs(self.out_dir, exist_ok=True)
        os.makedirs(os.path.dirname(self.segment_list_path), exist_ok=True)
        self._closed_paths.clear()
        self._started_at_ns = int(float(started_at_ts) * 1_000_000_000) if started_at_ts else None
        self._finalized = False

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._poll_loop())

    async def stop_and_finalize(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None
        if not self._finalized:
            await self.finalize()

    async def _poll_loop(self) -> None:
        try:
            while self._running:
                await self.poll_once()
                await asyncio.sleep(self.poll_interval)
        except asyncio.CancelledError:
            pass
        except Exception as err:
            logger.error(f"ServiceSegmentWatcher poll error for service {self.service_id}: {err}")

    def _read_new_segment_lines(self) -> List[str]:
        if not os.path.isfile(self.segment_list_path):
            return []
        lines: List[str] = []
        try:
            with open(self.segment_list_path, "r", encoding="utf-8", errors="replace") as f:
                raw = f.read()
            for line in raw.splitlines():
                entry = line.strip()
                if not entry:
                    continue
                abs_p = entry if os.path.isabs(entry) else os.path.join(self.out_dir, entry)
                resolved = os.path.realpath(os.path.abspath(abs_p))
                if resolved not in self._closed_paths:
                    lines.append(resolved)
        except Exception as err:
            logger.debug(f"Could not read segment_list '{self.segment_list_path}': {err}")
        return lines

    def _get_ready_paths_for_service(self) -> Set[str]:
        from database.models import MediaAsset, Storage
        from core.media_manager import resolve_safe_path

        ready_paths: Set[str] = set()
        try:
            with self.db_session_factory() as db:
                storage_map = {
                    s.id: s.path
                    for s in db.query(Storage).filter(Storage.type == "media").all()
                }
                rows = (
                    db.query(MediaAsset)
                    .filter(
                        MediaAsset.source_service_id == self.service_id,
                        MediaAsset.status == "ready",
                    )
                    .all()
                )
                for row in rows:
                    st_path = storage_map.get(row.storage_id)
                    if not st_path:
                        continue
                    try:
                        ready_paths.add(os.path.realpath(resolve_safe_path(st_path, row.relative_path)))
                    except Exception:
                        pass
        except Exception:
            pass
        return ready_paths

    def _find_active_recording_candidate(self, ready_paths: Optional[Set[str]] = None) -> Optional[str]:
        if not os.path.isdir(self.out_dir):
            return None
        match_prefix = f"{self.prefix}_"
        match_suffix = f".{self.ext}"
        known_ready = ready_paths if ready_paths is not None else self._get_ready_paths_for_service()
        cutoff_ns = (self._started_at_ns - 2_000_000_000) if self._started_at_ns else None
        newest_path: Optional[str] = None
        newest_mtime = -1
        try:
            for name in os.listdir(self.out_dir):
                if not (name.startswith(match_prefix) and name.endswith(match_suffix)):
                    continue
                abs_p = os.path.realpath(os.path.join(self.out_dir, name))
                if abs_p in self._closed_paths or abs_p in known_ready or not os.path.isfile(abs_p):
                    continue
                try:
                    st = os.stat(abs_p)
                except OSError:
                    continue
                if cutoff_ns is not None and st.st_mtime_ns < cutoff_ns:
                    continue
                if st.st_mtime_ns > newest_mtime:
                    newest_mtime = st.st_mtime_ns
                    newest_path = abs_p
        except OSError:
            return None
        return newest_path

    async def _heal_stale_recordings(self, active_path: Optional[str]) -> int:
        """Promote any stale DB 'recording' row for this service that is no longer the active file."""
        from database.models import MediaAsset, Storage
        from core.media_ingestor import media_ingestor
        from core.media_manager import delete_asset_thumbnail, resolve_safe_path

        stale_ids: List[int] = []
        missing_count = 0
        now_ns = time.time_ns()
        stale_idle_ns = 15_000_000_000

        with self.db_session_factory() as db:
            rows = (
                db.query(MediaAsset)
                .filter(
                    MediaAsset.source_service_id == self.service_id,
                    MediaAsset.status == "recording",
                )
                .all()
            )
            if not rows:
                return 0
            storage_map = {
                s.id: s.path
                for s in db.query(Storage).filter(Storage.type == "media").all()
            }
            changed = False
            for asset in rows:
                st_path = storage_map.get(asset.storage_id, "")
                abs_p = ""
                if st_path:
                    try:
                        abs_p = os.path.realpath(resolve_safe_path(st_path, asset.relative_path))
                    except Exception:
                        abs_p = ""
                if active_path and abs_p == active_path:
                    continue
                if not active_path and abs_p and os.path.isfile(abs_p):
                    try:
                        if (now_ns - os.stat(abs_p).st_mtime_ns) < stale_idle_ns:
                            continue
                    except OSError:
                        pass

                if abs_p and os.path.isfile(abs_p) and os.path.getsize(abs_p) > 0:
                    asset.status = "ingesting"
                    stale_ids.append(asset.id)
                    changed = True
                else:
                    asset.status = "missing"
                    if st_path:
                        delete_asset_thumbnail(st_path, asset.id)
                    missing_count += 1
                    changed = True
            if changed:
                db.commit()

        for aid in stale_ids:
            await media_ingestor.ingest_asset(aid, self.db_session_factory)

        return len(stale_ids) + missing_count

    async def poll_once(self) -> None:
        closed_candidates = self._read_new_segment_lines()
        for seg_path in closed_candidates:
            self._closed_paths.add(seg_path)
            await upsert_and_ingest_media_file(
                self.db_session_factory,
                seg_path,
                origin="ffmpeg_output",
                status="ingesting",
                source_service_id=self.service_id,
                created_by="system",
                created_channel="ffmpeg",
                run_probe=True,
            )

        ready_paths = self._get_ready_paths_for_service()
        active_path = self._find_active_recording_candidate(ready_paths=ready_paths)
        healed_count = await self._heal_stale_recordings(active_path)

        if active_path:
            await upsert_and_ingest_media_file(
                self.db_session_factory,
                active_path,
                origin="ffmpeg_output",
                status="recording",
                source_service_id=self.service_id,
                created_by="system",
                created_channel="ffmpeg",
                run_probe=False,
            )

        if (closed_candidates or healed_count > 0) and self.max_segments > 0:
            enforce_service_max_segments(self.db_session_factory, self.service_id, self.max_segments)

    async def finalize(self) -> None:
        """Recover and ingest any still-open segment when the recording service stops or crashes."""
        self._finalized = True
        for seg_path in self._read_new_segment_lines():
            self._closed_paths.add(seg_path)
            await upsert_and_ingest_media_file(
                self.db_session_factory,
                seg_path,
                origin="ffmpeg_output",
                status="ingesting",
                source_service_id=self.service_id,
                created_by="system",
                created_channel="ffmpeg",
                run_probe=True,
            )

        from database.models import MediaAsset, Storage
        from core.media_ingestor import media_ingestor
        from core.media_manager import resolve_safe_path

        # Recover active recording asset registered in DB or newly written tail file
        open_candidate = self._find_active_recording_candidate()
        if open_candidate and os.path.isfile(open_candidate) and os.path.getsize(open_candidate) > 0:
            await upsert_and_ingest_media_file(
                self.db_session_factory,
                open_candidate,
                origin="ffmpeg_output",
                status="ingesting",
                source_service_id=self.service_id,
                created_by="system",
                created_channel="ffmpeg",
                run_probe=True,
            )

        stray_ids: List[int] = []
        with self.db_session_factory() as db:
            strays = (
                db.query(MediaAsset)
                .filter(
                    MediaAsset.source_service_id == self.service_id,
                    MediaAsset.status == "recording",
                )
                .all()
            )
            for asset in strays:
                st = db.query(Storage).filter(Storage.id == asset.storage_id).first()
                abs_p = resolve_safe_path(st.path, asset.relative_path) if st else ""
                if abs_p and os.path.isfile(abs_p) and os.path.getsize(abs_p) > 0:
                    asset.status = "ingesting"
                    stray_ids.append(asset.id)
                else:
                    asset.status = "missing"
            if strays:
                db.commit()

        for aid in stray_ids:
            await media_ingestor.ingest_asset(aid, self.db_session_factory)

        if self.max_segments > 0:
            enforce_service_max_segments(self.db_session_factory, self.service_id, self.max_segments)


async def reconcile_orphaned_recordings(
    db_session_factory: Callable,
    active_service_ids: Optional[Set[int]] = None,
) -> int:
    """Reconcile any leftover 'recording' assets belonging to services no longer running."""
    from database.models import MediaAsset, Service, Storage
    from core.media_ingestor import media_ingestor
    from core.media_manager import delete_asset_thumbnail, resolve_safe_path

    active_ids = set(active_service_ids or set())
    to_ingest: List[int] = []
    affected_services: Set[int] = set()
    healed = 0

    with db_session_factory() as db:
        strays = db.query(MediaAsset).filter(MediaAsset.status == "recording").all()
        if not strays:
            return 0
        storage_map = {
            s.id: s.path
            for s in db.query(Storage).filter(Storage.type == "media").all()
        }
        changed = False
        for asset in strays:
            if asset.source_service_id in active_ids:
                continue
            st_path = storage_map.get(asset.storage_id, "")
            abs_p = ""
            if st_path:
                try:
                    abs_p = resolve_safe_path(st_path, asset.relative_path)
                except Exception:
                    abs_p = ""
            if abs_p and os.path.isfile(abs_p) and os.path.getsize(abs_p) > 0:
                asset.status = "ingesting"
                to_ingest.append(asset.id)
                if asset.source_service_id is not None:
                    affected_services.add(int(asset.source_service_id))
                healed += 1
                changed = True
            else:
                asset.status = "missing"
                if st_path:
                    delete_asset_thumbnail(st_path, asset.id)
                healed += 1
                changed = True
        if changed:
            db.commit()

    for aid in to_ingest:
        await media_ingestor.ingest_asset(aid, db_session_factory)

    if affected_services:
        svc_limits: Dict[int, int] = {}
        with db_session_factory() as db:
            for svc_id in affected_services:
                svc = db.query(Service).filter(Service.id == svc_id).first()
                if not svc:
                    continue
                cfg = getattr(svc, "output_config", None) or (getattr(svc, "config", None) or {}).get("output_config") or {}
                max_segs = int(cfg.get("max_segments") or 0)
                if max_segs > 0:
                    svc_limits[svc_id] = max_segs
        for svc_id, max_segs in svc_limits.items():
            enforce_service_max_segments(db_session_factory, svc_id, max_segs)

    return healed
