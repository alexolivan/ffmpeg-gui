import asyncio
import json
import logging
import mimetypes
import os
import shutil
from typing import Any, Callable, Dict, Optional

logger = logging.getLogger("MediaIngestor")

IMAGE_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".gif",
    ".bmp",
    ".svg",
    ".tiff",
    ".tif",
}
BROWSER_PLAYABLE_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}
BROWSER_PLAYABLE_VIDEO_CODECS = {"h264", "avc1"}
BROWSER_PLAYABLE_MP4_AUDIO_CODECS = {None, "aac", "mp3", "opus"}
BROWSER_PLAYABLE_WEBM_VIDEO_CODECS = {"vp8", "vp9", "av1"}
BROWSER_PLAYABLE_WEBM_AUDIO_CODECS = {None, "opus", "vorbis"}
BROWSER_PLAYABLE_AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".ogg", ".opus", ".wav", ".flac"}
BROWSER_PLAYABLE_AUDIO_CODECS = {"mp3", "aac", "opus", "vorbis", "flac", "pcm_s16le", "pcm_u8"}

ALPHA_PIX_FMTS = frozenset({
    "rgba",
    "bgra",
    "argb",
    "abgr",
    "yuva420p",
    "yuva422p",
    "yuva444p",
    "yuva420p10le",
    "yuva422p10le",
    "yuva444p10le",
    "pal8",
    "ya8",
    "ya16le",
    "ya16be",
    "gbrap",
    "gbrap10le",
    "gbrap12le",
    "rgba64le",
    "rgba64be",
})


def _parse_fps(raw_rate: Optional[str]) -> Optional[float]:
    """Parse an ffprobe rational frame rate like '30000/1001' into rounded float FPS."""
    if not raw_rate or not isinstance(raw_rate, str):
        return None
    raw = raw_rate.strip()
    if "/" in raw:
        num_s, den_s = raw.split("/", 1)
        try:
            num = float(num_s)
            den = float(den_s)
            if den <= 0 or num <= 0:
                return None
            return round(num / den, 3)
        except ValueError:
            return None
    try:
        val = float(raw)
        return round(val, 3) if val > 0 else None
    except ValueError:
        return None


def _guess_mime_type(filename: str, media_kind: str, container_format: Optional[str] = None) -> str:
    ext = os.path.splitext(filename or "")[1].lower()
    if ext == ".svg":
        return "image/svg+xml"
    if ext == ".m4a":
        return "audio/mp4"
    if ext == ".opus":
        return "audio/opus"
    if ext in (".ts", ".m2ts"):
        return "video/mp2t"
    if ext == ".mkv":
        return "video/x-matroska"
    if ext == ".mka":
        return "audio/x-matroska"
    guessed, _ = mimetypes.guess_type(filename or "")
    if guessed:
        return guessed
    if container_format:
        cf = container_format.lower()
        if "mp4" in cf or "mov" in cf:
            return "audio/mp4" if media_kind == "audio" else "video/mp4"
        if "webm" in cf:
            return "audio/webm" if media_kind == "audio" else "video/webm"
        if "matroska" in cf:
            return "audio/x-matroska" if media_kind == "audio" else "video/x-matroska"
        if "mpegts" in cf:
            return "video/mp2t"
    if media_kind == "audio":
        return "audio/mpeg"
    if media_kind == "video":
        return "video/mp4"
    if media_kind == "image":
        return "image/png"
    return "application/octet-stream"


def classify_by_extension(filename: str) -> Dict[str, Any]:
    """Fallback classifier when ffprobe binary is missing or file is SVG."""
    ext = os.path.splitext(filename or "")[1].lower()
    if ext in IMAGE_EXTENSIONS:
        kind = "image"
        playable = ext in BROWSER_PLAYABLE_IMAGE_EXTS
        has_alpha = ext in {".png", ".webp", ".gif", ".svg"}
    elif ext in BROWSER_PLAYABLE_AUDIO_EXTS:
        kind = "audio"
        playable = True
        has_alpha = False
    elif ext in {".mp4", ".m4v", ".mov", ".webm"}:
        kind = "video"
        playable = True
        has_alpha = False
    elif ext in {".mkv", ".ts", ".m2ts", ".avi", ".flv", ".mxf"}:
        kind = "video"
        playable = False
        has_alpha = False
    else:
        kind = "other"
        playable = False
        has_alpha = False

    return {
        "media_kind": kind,
        "mime_type": _guess_mime_type(filename, kind),
        "container_format": None,
        "duration_sec": None,
        "width": None,
        "height": None,
        "fps": None,
        "video_codec": None,
        "audio_codec": None,
        "audio_channels": None,
        "sample_rate": None,
        "bitrate_kbps": None,
        "has_alpha": has_alpha,
        "browser_playable": playable,
    }


def parse_ffprobe_output(probe_json: Dict[str, Any], filename: str) -> Dict[str, Any]:
    """Extract normalized MediaAsset technical metadata from ffprobe JSON output."""
    fmt = probe_json.get("format") or {}
    streams = probe_json.get("streams") or []
    ext = os.path.splitext(filename or "")[1].lower()

    container_format = fmt.get("format_name")
    container_lower = (container_format or "").lower()

    duration_sec: Optional[float] = None
    if fmt.get("duration") is not None:
        try:
            d_val = float(fmt["duration"])
            if d_val > 0:
                duration_sec = round(d_val, 3)
        except (TypeError, ValueError):
            pass

    bitrate_kbps: Optional[int] = None
    if fmt.get("bit_rate") is not None:
        try:
            br = int(float(fmt["bit_rate"]) / 1000)
            if br > 0:
                bitrate_kbps = br
        except (TypeError, ValueError):
            pass

    video_streams = []
    audio_streams = []
    for st in streams:
        if not isinstance(st, dict):
            continue
        ctype = st.get("codec_type")
        disp = st.get("disposition") or {}
        if ctype == "video":
            # Attached cover art inside audio files is not a playable video stream
            if disp.get("attached_pic") == 1:
                continue
            video_streams.append(st)
        elif ctype == "audio":
            audio_streams.append(st)

    primary_v = video_streams[0] if video_streams else None
    primary_a = audio_streams[0] if audio_streams else None

    width = int(primary_v["width"]) if primary_v and primary_v.get("width") else None
    height = int(primary_v["height"]) if primary_v and primary_v.get("height") else None
    video_codec = (primary_v.get("codec_name") or "").lower() or None if primary_v else None
    pix_fmt = (primary_v.get("pix_fmt") or "").lower() if primary_v else ""
    has_alpha = pix_fmt in ALPHA_PIX_FMTS

    fps = None
    if primary_v:
        fps = _parse_fps(primary_v.get("avg_frame_rate")) or _parse_fps(primary_v.get("r_frame_rate"))

    audio_codec = (primary_a.get("codec_name") or "").lower() or None if primary_a else None
    audio_channels = int(primary_a["channels"]) if primary_a and primary_a.get("channels") else None
    sample_rate = None
    if primary_a and primary_a.get("sample_rate"):
        try:
            sample_rate = int(primary_a["sample_rate"])
        except (TypeError, ValueError):
            pass

    if not video_streams and not audio_streams:
        media_kind = "image" if ext in IMAGE_EXTENSIONS else "other"
    elif video_streams and not audio_streams:
        is_image_format = any(
            tok in container_lower
            for tok in ("image2", "png_pipe", "mjpeg", "webp_pipe", "bmp_pipe", "tiff_pipe", "svg")
        )
        nb_frames = primary_v.get("nb_frames") if primary_v else None
        is_single_frame = ext in IMAGE_EXTENSIONS or (
            nb_frames is not None and str(nb_frames) == "1" and (duration_sec is None or duration_sec < 0.2)
        )
        if ext in IMAGE_EXTENSIONS or is_image_format or is_single_frame:
            media_kind = "image"
            duration_sec = None
            fps = None
        else:
            media_kind = "video"
    elif video_streams:
        media_kind = "video"
    else:
        media_kind = "audio"

    browser_playable = False
    if media_kind == "image":
        browser_playable = ext in BROWSER_PLAYABLE_IMAGE_EXTS
    elif media_kind == "video":
        is_mp4_family = any(tok in container_lower for tok in ("mp4", "mov", "m4v", "3gp")) or ext in (
            ".mp4",
            ".m4v",
            ".mov",
        )
        is_webm = "webm" in container_lower or ext == ".webm"
        if is_mp4_family:
            browser_playable = (
                video_codec in BROWSER_PLAYABLE_VIDEO_CODECS
                and audio_codec in BROWSER_PLAYABLE_MP4_AUDIO_CODECS
            )
        elif is_webm:
            browser_playable = (
                video_codec in BROWSER_PLAYABLE_WEBM_VIDEO_CODECS
                and audio_codec in BROWSER_PLAYABLE_WEBM_AUDIO_CODECS
            )
    elif media_kind == "audio":
        if "matroska" in container_lower and ext not in (".weba",):
            browser_playable = False
        else:
            browser_playable = (
                audio_codec in BROWSER_PLAYABLE_AUDIO_CODECS
                or ext in BROWSER_PLAYABLE_AUDIO_EXTS
            )

    return {
        "media_kind": media_kind,
        "mime_type": _guess_mime_type(filename, media_kind, container_format),
        "container_format": container_format,
        "duration_sec": duration_sec,
        "width": width,
        "height": height,
        "fps": fps,
        "video_codec": video_codec,
        "audio_codec": audio_codec,
        "audio_channels": audio_channels,
        "sample_rate": sample_rate,
        "bitrate_kbps": bitrate_kbps,
        "has_alpha": has_alpha,
        "browser_playable": browser_playable,
    }


class MediaIngestor:
    """Runs concurrency-limited ffprobe inspection and updates MediaAsset catalog records."""

    def __init__(self, max_concurrent_probes: int = 2):
        self._semaphore = asyncio.Semaphore(max(1, int(max_concurrent_probes)))

    @staticmethod
    def resolve_ffprobe_binary(db_session_factory: Optional[Callable] = None) -> Optional[str]:
        if db_session_factory is not None:
            try:
                from database.models import SoftwareBuild

                with db_session_factory() as db:
                    builds = (
                        db.query(SoftwareBuild)
                        .filter(
                            SoftwareBuild.software_type == "ffmpeg",
                            SoftwareBuild.status == "ready",
                        )
                        .order_by(SoftwareBuild.is_default.desc(), SoftwareBuild.id.desc())
                        .all()
                    )
                    for b in builds:
                        if b.ffprobe_binary and os.path.isfile(b.ffprobe_binary):
                            return b.ffprobe_binary
                        bin_ref = b.ffmpeg_binary or b.binary_path
                        if bin_ref:
                            sibling = os.path.join(os.path.dirname(bin_ref), "ffprobe")
                            if os.path.isfile(sibling):
                                return sibling
            except Exception as err:
                logger.debug(f"Could not inspect SoftwareBuild for ffprobe_binary: {err}")
        return shutil.which("ffprobe")

    @staticmethod
    def resolve_ffmpeg_binary(db_session_factory: Optional[Callable] = None) -> Optional[str]:
        if db_session_factory is not None:
            try:
                from database.models import SoftwareBuild

                with db_session_factory() as db:
                    builds = (
                        db.query(SoftwareBuild)
                        .filter(
                            SoftwareBuild.software_type == "ffmpeg",
                            SoftwareBuild.status == "ready",
                        )
                        .order_by(SoftwareBuild.is_default.desc(), SoftwareBuild.id.desc())
                        .all()
                    )
                    for b in builds:
                        for candidate in (b.ffmpeg_binary, b.binary_path):
                            if candidate and os.path.isfile(candidate):
                                return candidate
                        if b.ffprobe_binary:
                            sibling = os.path.join(os.path.dirname(b.ffprobe_binary), "ffmpeg")
                            if os.path.isfile(sibling):
                                return sibling
            except Exception as err:
                logger.debug(f"Could not inspect SoftwareBuild for ffmpeg_binary: {err}")
        local_bin = os.path.abspath("./ffmpeg_bin/bin/ffmpeg")
        if os.path.isfile(local_bin):
            return local_bin
        return shutil.which("ffmpeg")

    @staticmethod
    def _generate_image_thumbnail_sync(abs_path: str, thumb_path: str) -> bool:
        from PIL import Image, ImageOps

        tmp_path = f"{thumb_path}.tmp"
        try:
            os.makedirs(os.path.dirname(thumb_path), exist_ok=True)
            with Image.open(abs_path) as im:
                im = ImageOps.exif_transpose(im)
                if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                    rgba = im.convert("RGBA")
                    bg = Image.new("RGB", rgba.size, (31, 36, 45))
                    bg.paste(rgba, mask=rgba.split()[-1])
                    rgb = bg
                else:
                    rgb = im.convert("RGB")
                rgb.thumbnail((160, 160), Image.Resampling.LANCZOS)
                rgb.save(tmp_path, format="JPEG", quality=82, optimize=True)
            os.replace(tmp_path, thumb_path)
            return True
        except Exception as err:
            logger.debug(f"Image thumbnail skipped for {abs_path}: {err}")
            try:
                if os.path.isfile(tmp_path):
                    os.unlink(tmp_path)
            except OSError:
                pass
            return False

    async def generate_thumbnail(
        self,
        abs_path: str,
        thumb_path: str,
        media_kind: str,
        duration_sec: Optional[float] = None,
        db_session_factory: Optional[Callable] = None,
    ) -> bool:
        if media_kind not in ("image", "video") or not os.path.isfile(abs_path):
            return False
        ext = os.path.splitext(abs_path)[1].lower()
        if media_kind == "image":
            if ext == ".svg":
                return False
            return await asyncio.to_thread(self._generate_image_thumbnail_sync, abs_path, thumb_path)

        ffmpeg_bin = self.resolve_ffmpeg_binary(db_session_factory)
        if not ffmpeg_bin:
            return False

        os.makedirs(os.path.dirname(thumb_path), exist_ok=True)
        tmp_path = f"{thumb_path}.tmp"
        seek_candidates = ["1"] if (duration_sec is None or duration_sec >= 2.0) else ["0"]
        if seek_candidates[0] != "0":
            seek_candidates.append("0")

        try:
            async with self._semaphore:
                for seek_s in seek_candidates:
                    proc = await asyncio.create_subprocess_exec(
                        ffmpeg_bin,
                        "-v",
                        "error",
                        "-ss",
                        seek_s,
                        "-i",
                        abs_path,
                        "-frames:v",
                        "1",
                        "-vf",
                        "scale=160:160:force_original_aspect_ratio=decrease",
                        "-q:v",
                        "6",
                        "-f",
                        "image2",
                        "-y",
                        tmp_path,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                    )
                    try:
                        await asyncio.wait_for(proc.communicate(), timeout=10.0)
                    except asyncio.TimeoutError:
                        proc.kill()
                        await proc.wait()
                        continue
                    if proc.returncode == 0 and os.path.isfile(tmp_path) and os.path.getsize(tmp_path) > 0:
                        os.replace(tmp_path, thumb_path)
                        return True
        except Exception as err:
            logger.debug(f"Video thumbnail generation failed for {abs_path}: {err}")
        try:
            if os.path.isfile(tmp_path):
                os.unlink(tmp_path)
        except OSError:
            pass
        return False

    async def probe_file(self, abs_path: str, db_session_factory: Optional[Callable] = None) -> Dict[str, Any]:
        filename = os.path.basename(abs_path)
        ext = os.path.splitext(filename)[1].lower()
        if ext == ".svg":
            return classify_by_extension(filename)

        ffprobe_bin = self.resolve_ffprobe_binary(db_session_factory)
        if not ffprobe_bin:
            return classify_by_extension(filename)

        async with self._semaphore:
            proc = await asyncio.create_subprocess_exec(
                ffprobe_bin,
                "-v",
                "error",
                "-show_format",
                "-show_streams",
                "-of",
                "json",
                abs_path,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=10.0)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
                raise RuntimeError("ffprobe timed out after 10s")

            if proc.returncode != 0:
                err_txt = (stderr_b or b"").decode("utf-8", errors="replace").strip()
                # Non-media arbitrary files return error from ffprobe; classify gracefully if not recognized
                fallback = classify_by_extension(filename)
                if fallback["media_kind"] == "other":
                    return fallback
                raise RuntimeError(err_txt or f"ffprobe exited with code {proc.returncode}")

            raw_json = json.loads((stdout_b or b"{}").decode("utf-8", errors="replace"))
            return parse_ffprobe_output(raw_json, filename)

    async def ingest_asset(self, asset_id: int, db_session_factory: Callable) -> Optional[Dict[str, Any]]:
        from database.models import MediaAsset, Storage

        with db_session_factory() as db:
            asset = db.query(MediaAsset).filter(MediaAsset.id == asset_id).first()
            if not asset:
                return None
            storage = db.query(Storage).filter(Storage.id == asset.storage_id).first()
            if not storage:
                asset.status = "error"
                asset.probe_error = "Parent storage not found"
                db.commit()
                return None
            abs_path = os.path.realpath(os.path.join(storage.path, asset.relative_path))
            root_path = os.path.realpath(storage.path)
            if os.path.commonpath([root_path, abs_path]) != root_path:
                asset.status = "error"
                asset.probe_error = "Asset path escapes storage root"
                db.commit()
                return None
            if not os.path.isfile(abs_path):
                asset.status = "missing"
                db.commit()
                return None
            stat = os.stat(abs_path)

        try:
            meta = await self.probe_file(abs_path, db_session_factory=db_session_factory)
            with db_session_factory() as db:
                asset = db.query(MediaAsset).filter(MediaAsset.id == asset_id).first()
                if not asset:
                    return None
                asset.size_bytes = stat.st_size
                asset.mtime_ns = stat.st_mtime_ns
                asset.media_kind = meta["media_kind"]
                asset.mime_type = meta["mime_type"]
                asset.container_format = meta["container_format"]
                asset.duration_sec = meta["duration_sec"]
                asset.width = meta["width"]
                asset.height = meta["height"]
                asset.fps = meta["fps"]
                asset.video_codec = meta["video_codec"]
                asset.audio_codec = meta["audio_codec"]
                asset.audio_channels = meta["audio_channels"]
                asset.sample_rate = meta["sample_rate"]
                asset.bitrate_kbps = meta["bitrate_kbps"]
                asset.has_alpha = bool(meta["has_alpha"])
                asset.browser_playable = bool(meta["browser_playable"])
                asset.probe_error = None
                asset.status = "ready"
                db.commit()
                db.refresh(asset)
                out_meta = {
                    "id": asset.id,
                    "status": asset.status,
                    "media_kind": asset.media_kind,
                    "size_bytes": asset.size_bytes,
                    "browser_playable": asset.browser_playable,
                }
                asset_kind = asset.media_kind
                asset_dur = asset.duration_sec

            if asset_kind in ("video", "image"):
                thumb_path = os.path.join(root_path, ".ffmpeg_gui_thumbs", f"{asset_id}.jpg")
                await self.generate_thumbnail(
                    abs_path,
                    thumb_path,
                    asset_kind,
                    duration_sec=asset_dur,
                    db_session_factory=db_session_factory,
                )
            return out_meta
        except Exception as err:
            logger.warning(f"MediaIngestor failed for asset #{asset_id} ({abs_path}): {err}")
            with db_session_factory() as db:
                asset = db.query(MediaAsset).filter(MediaAsset.id == asset_id).first()
                if not asset:
                    return None
                asset.size_bytes = stat.st_size
                asset.mtime_ns = stat.st_mtime_ns
                asset.status = "error"
                asset.probe_error = str(err)[:500]
                db.commit()
                return {
                    "id": asset.id,
                    "status": asset.status,
                    "probe_error": asset.probe_error,
                }


media_ingestor = MediaIngestor()
