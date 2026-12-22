import asyncio
import os
import subprocess
import logging
import shutil
import datetime
import shlex
import re
from typing import Optional, Dict, Any, List


class BuildManager:
    """Manages isolated FFmpeg compilation profiles.

    Each build lives in its own directory under `builds_root/<build_id>/`
    with separate `src/` (source code) and `install/` (compiled binaries)
    subdirectories. This isolation allows multiple FFmpeg+SDK combinations
    to coexist without interference.
    """

    FFMPEG_GIT_URL = "https://git.ffmpeg.org/ffmpeg.git"
    SRT_GIT_URL = "https://github.com/Haivision/srt.git"

    def __init__(self, builds_root: str):
        self.builds_root = os.path.abspath(builds_root)
        self.workspace_root = os.path.abspath(os.path.join(self.builds_root, ".."))
        self.is_building = False
        self.active_build_id = None
        self.logger = logging.getLogger("BuildManager")
        self.current_process = None
        self.current_task = None
        self._active_max_jobs = 4
        self._active_low_priority = False
        self._active_staging_path: Optional[str] = None

    # ── Path helpers ──────────────────────────────────────────────

    def get_build_path(self, build_id: int, builds_root: str = None) -> str:
        root = os.path.abspath(builds_root) if builds_root else self.builds_root
        return os.path.join(root, str(build_id))

    def get_src_path(self, build_id: int, builds_root: str = None) -> str:
        return os.path.join(self.get_build_path(build_id, builds_root), "src")

    def get_install_path(self, build_id: int, builds_root: str = None) -> str:
        return os.path.join(self.get_build_path(build_id, builds_root), "install")

    def get_revisions_root(self, build_id: int, builds_root: str = None) -> str:
        return os.path.join(self.get_build_path(build_id, builds_root), "revisions")

    def get_revision_install_path(
        self, build_id: int, rev_id: Optional[str] = None, builds_root: str = None
    ) -> str:
        if not rev_id:
            rev_id = f"rev_{datetime.datetime.utcnow().strftime('%Y%m%d_%H%M%S_%f')}"
        return os.path.join(self.get_revisions_root(build_id, builds_root), rev_id)

    def sanitize_max_jobs(self, max_jobs: Optional[int]) -> int:
        host_cores = os.cpu_count() or 4
        if max_jobs is None:
            return min(4, max(1, host_cores))
        try:
            jobs = int(max_jobs)
        except (TypeError, ValueError):
            return min(4, max(1, host_cores))
        return max(1, min(host_cores, jobs))

    def get_max_jobs(self) -> int:
        return max(1, int(getattr(self, "_active_max_jobs", 4) or 4))

    def cleanup_old_revisions(
        self, build_id: int, keep_paths: list[Optional[str]], builds_root: str = None
    ):
        """Remove unreferenced staging/superseded revision directories and stale legacy install dir."""
        keep = {os.path.abspath(p) for p in (keep_paths or []) if p}
        revs_root = self.get_revisions_root(build_id, builds_root)
        if os.path.isdir(revs_root):
            for entry in os.listdir(revs_root):
                candidate = os.path.abspath(os.path.join(revs_root, entry))
                if os.path.isdir(candidate) and candidate not in keep:
                    shutil.rmtree(candidate, ignore_errors=True)

        legacy_install = os.path.abspath(self.get_install_path(build_id, builds_root))
        if os.path.exists(legacy_install) and legacy_install not in keep:
            shutil.rmtree(legacy_install, ignore_errors=True)

    # ── System dependency pre-flight ──────────────────────────────

    def check_dependencies(self, software_type: Optional[str] = None) -> dict:
        """Check that required system build tools are available for a given software engine."""
        self.logger.info(f"Starting dependency check for software_type={software_type or 'all'}...")
        
        # Define tools per engine
        core_deps = {
            "cmake": {"type": "required", "description": "Sistema de generación de builds (CMake)", "engines": ["ffmpeg"]},
            "git": {"type": "required" if software_type in ["ffmpeg", "pipewire"] else "optional", "description": "Control de versiones para descargar código fuente", "engines": ["ffmpeg", "icecast2", "pipewire"]},
            "make": {"type": "required", "description": "Herramienta de automatización de compilación", "engines": ["ffmpeg", "icecast2", "decklink_tools"]},
            "gcc": {"type": "required", "description": "Compilador de código C/C++" if software_type != "decklink_tools" else "Compilador de código C++ (g++)", "engines": ["ffmpeg", "icecast2", "decklink_tools", "pipewire"]},
            "pkg-config": {"type": "required", "description": "Gestor de metadatos de bibliotecas de desarrollo", "engines": ["ffmpeg", "icecast2", "pipewire"]},
            "meson": {"type": "required", "description": "Sistema de generación de compilación Meson", "engines": ["pipewire"]},
            "ninja": {"type": "required", "description": "Sistema de ejecución de compilación Ninja", "engines": ["pipewire"]},
            "curl": {"type": "required", "description": "Descarga de archivos fuente vía HTTP/HTTPS", "engines": ["icecast2"]},
            "clang": {"type": "optional", "description": "Compilador LLVM/Clang (requerido para filtros CUDA)", "engines": ["ffmpeg"]},
            "avahi-daemon": {"type": "optional", "description": "Servicio de descubrimiento mDNS/DNS-SD (requerido para runtime de NDI)", "engines": ["ffmpeg"]},
            "vainfo": {"type": "optional", "description": "Herramienta de diagnóstico para aceleración de vídeo VA-API (vainfo)", "engines": ["ffmpeg"]},
        }
        
        results = {}
        for name, info in core_deps.items():
            if software_type and software_type in ["ffmpeg", "icecast2", "decklink_tools", "pipewire"]:
                if software_type not in info["engines"]:
                    continue

            if name == "ninja":
                installed = shutil.which("ninja") is not None or shutil.which("ninja-build") is not None
            elif name == "avahi-daemon":
                installed = shutil.which(name) is not None or os.path.exists("/usr/sbin/avahi-daemon")
            else:
                installed = shutil.which(name) is not None

            results[name] = {
                "installed": installed,
                "type": info["type"],
                "description": info["description"]
            }

        # Check yasm/nasm assembler (required only for FFmpeg)
        if not software_type or software_type == "ffmpeg":
            yasm_nasm_installed = (
                shutil.which("yasm") is not None
                or shutil.which("nasm") is not None
            )
            results["yasm/nasm"] = {
                "installed": yasm_nasm_installed,
                "type": "required",
                "description": "Ensamblador para optimizaciones de rendimiento x86 (yasm o nasm)"
            }

        # Libraries checked via pkg-config
        libs = {
            "libx264": {"pkg": "x264", "type": "required", "description": "Biblioteca para codificación H.264/AVC (libx264)", "engines": ["ffmpeg"]},
            "libx265": {"pkg": "x265", "type": "required", "description": "Biblioteca para codificación H.265/HEVC (libx265)", "engines": ["ffmpeg"]},
            "libssl": {"pkg": "openssl", "type": "required", "description": "Biblioteca criptográfica OpenSSL (libssl-dev)", "engines": ["ffmpeg", "icecast2"]},
            "libxml2": {"pkg": "libxml-2.0", "type": "required" if software_type == "icecast2" else "optional", "description": "Biblioteca XML para Icecast2 y streaming (libxml2-dev)", "engines": ["ffmpeg", "icecast2"]},
            "libxslt": {"pkg": "libxslt", "type": "required" if software_type == "icecast2" else "optional", "description": "Motor de plantillas XSLT para consola web de Icecast2 (libxslt1-dev)", "engines": ["ffmpeg", "icecast2"]},
            "libva": {"pkg": "libva", "type": "optional", "description": "Biblioteca de aceleración de vídeo VA-API (libva-dev)", "engines": ["ffmpeg"]},
            "libdrm": {"pkg": "libdrm", "type": "optional", "description": "Acceso directo al subsistema de renderizado GPU (DRI)", "engines": ["ffmpeg"]},
            "libmp3lame": {"pkg": "mp3lame", "type": "optional", "description": "Biblioteca LAME para codificación de audio MP3 (libmp3lame-dev)", "engines": ["ffmpeg"]},
            "libvorbis": {"pkg": "vorbis", "type": "required" if software_type == "icecast2" else "optional", "description": "Biblioteca Ogg Vorbis para codificación de audio (libvorbis-dev)", "engines": ["ffmpeg", "icecast2"]},
            "libogg": {"pkg": "ogg", "type": "optional", "description": "Biblioteca contenedor de audio Ogg (libogg-dev)", "engines": ["icecast2"]},
            "libcurl": {"pkg": "libcurl", "type": "optional", "description": "Biblioteca cliente HTTP/URL auth (libcurl4-openssl-dev)", "engines": ["icecast2"]},
            "librhash": {"pkg": "librhash", "type": "required" if software_type == "icecast2" else "optional", "description": "Biblioteca para funciones hash criptográficas (librhash-dev, requerida por libigloo/Icecast 2.5)", "engines": ["icecast2"]},
            "libigloo": {"pkg": "igloo >= 0.9.4", "type": "optional", "description": "Framework C de base para Icecast 2.5+ (libigloo-dev, auto-compilado en la receta si falta)", "engines": ["icecast2"]},
            "libasound2": {"pkg": "alsa", "type": "required", "description": "Biblioteca cliente ALSA para audio nativo (libasound2-dev)", "engines": ["ffmpeg", "pipewire"]},
            "libpulse": {"pkg": "libpulse", "type": "required", "description": "Biblioteca cliente PulseAudio/PipeWire para captura y salida de audio (-f pulse)", "engines": ["ffmpeg"]},
            "libdbus-1": {"pkg": "dbus-1", "type": "required", "description": "Biblioteca de bus de mensajes del sistema D-Bus (libdbus-1-dev)", "engines": ["pipewire"]},
            "libudev": {"pkg": "libudev", "type": "required", "description": "Biblioteca de gestión de dispositivos hardware udev (libudev-dev)", "engines": ["pipewire"]},
            "libsndfile": {"pkg": "sndfile", "type": "required", "description": "Biblioteca libsndfile para captura y monitorización de audio en PipeWire (libsndfile1-dev, pw-record/pw-cat)", "engines": ["pipewire"]},
            "libopus": {"pkg": "opus", "type": "optional", "description": "Biblioteca Opus para codificación de audio (libopus)", "engines": ["ffmpeg"]},
            "libvpx": {"pkg": "vpx", "type": "optional", "description": "Biblioteca VP8/VP9 (libvpx)", "engines": ["ffmpeg"]},
            "libfreetype": {"pkg": "freetype2", "type": "optional", "description": "Biblioteca para renderizado de fuentes de texto (libfreetype6-dev)", "engines": ["ffmpeg"]},
            "libharfbuzz": {"pkg": "harfbuzz", "type": "optional", "description": "Motor de formateo y modelado de texto (libharfbuzz-dev, requerido por drawtext en FFmpeg 6.1+)", "engines": ["ffmpeg"]},
            "libfontconfig": {"pkg": "fontconfig", "type": "optional", "description": "Gestión y selección de fuentes del sistema (libfontconfig1-dev)", "engines": ["ffmpeg"]},
            "libfribidi": {"pkg": "fribidi", "type": "optional", "description": "Biblioteca para algoritmos bidireccionales de texto (libfribidi-dev)", "engines": ["ffmpeg"]},
            "libfdk_aac": {"pkg": "fdk-aac", "type": "optional", "description": "Biblioteca Fraunhofer FDK AAC para HE-AAC v1/v2 (libfdk-aac-dev)", "engines": ["ffmpeg"]},
            "libzmq": {"pkg": "libzmq", "type": "optional", "description": "Biblioteca ZeroMQ para conmutación dinámica de filtros en vivo (libzmq3-dev)", "engines": ["ffmpeg"]}
        }

        has_pkg_config = results.get("pkg-config", {}).get("installed", False) or (shutil.which("pkg-config") is not None)

        for name, info in libs.items():
            if software_type and software_type in ["ffmpeg", "icecast2", "decklink_tools", "pipewire"]:
                if software_type not in info["engines"]:
                    continue

            installed = False
            if has_pkg_config:
                try:
                    cmd = ["pkg-config", "--exists", info["pkg"]]
                    subprocess.run(cmd, capture_output=True, check=True)
                    installed = True
                except Exception:
                    installed = False

            # Fallback header checks for packages without .pc files on Debian/Ubuntu
            if not installed and name == "libmp3lame":
                for h_path in ["/usr/include/lame/lame.h", "/usr/include/lame.h", "/usr/local/include/lame/lame.h"]:
                    if os.path.exists(h_path):
                        installed = True
                        break
            elif not installed and name == "libvorbis":
                for h_path in ["/usr/include/vorbis/codec.h", "/usr/local/include/vorbis/codec.h"]:
                    if os.path.exists(h_path):
                        installed = True
                        break
            elif not installed and name == "libpulse":
                for h_path in ["/usr/include/pulse/pulseaudio.h", "/usr/local/include/pulse/pulseaudio.h"]:
                    if os.path.exists(h_path):
                        installed = True
                        break
            elif not installed and name == "libogg":
                for h_path in ["/usr/include/ogg/ogg.h", "/usr/local/include/ogg/ogg.h"]:
                    if os.path.exists(h_path):
                        installed = True
                        break
            elif not installed and name == "libcurl":
                for h_path in ["/usr/include/curl/curl.h", "/usr/local/include/curl/curl.h"]:
                    if os.path.exists(h_path):
                        installed = True
                        break
            elif not installed and name == "libxml2":
                for h_path in ["/usr/include/libxml2/libxml/parser.h", "/usr/local/include/libxml2/libxml/parser.h"]:
                    if os.path.exists(h_path):
                        installed = True
                        break
            elif not installed and name == "libxslt":
                for h_path in ["/usr/include/libxslt/xslt.h", "/usr/local/include/libxslt/xslt.h"]:
                    if os.path.exists(h_path):
                        installed = True
                        break
            elif not installed and name == "librhash":
                for h_path in ["/usr/include/rhash.h", "/usr/local/include/rhash.h"]:
                    if os.path.exists(h_path):
                        installed = True
                        break
            elif not installed and name == "libva":
                for h_path in ["/usr/include/va/va.h", "/usr/local/include/va/va.h"]:
                    if os.path.exists(h_path):
                        installed = True
                        break
            elif not installed and name == "libdrm":
                for h_path in ["/usr/include/xf86drm.h", "/usr/include/libdrm/drm.h", "/usr/local/include/xf86drm.h"]:
                    if os.path.exists(h_path):
                        installed = True
                        break
            elif not installed and name == "libzmq":
                for h_path in ["/usr/include/zmq.h", "/usr/local/include/zmq.h"]:
                    if os.path.exists(h_path):
                        installed = True
                        break
            
            results[name] = {
                "installed": installed,
                "type": info["type"],
                "description": info["description"],
                "pkg_config_name": info["pkg"]
            }

        # Check libnpp (Nvidia CUDA Toolkit) via npp.h headers and NVIDIA runtime libs (Only for FFmpeg)
        if not software_type or software_type == "ffmpeg":
            npp_installed = False
            for path in ["/usr/include/npp.h", "/usr/local/cuda/include/npp.h", "/usr/include/x86_64-linux-gnu/npp.h"]:
                if os.path.exists(path):
                    npp_installed = True
                    break
            
            results["nvidia-cuda-dev"] = {
                "installed": npp_installed,
                "type": "optional",
                "description": "Cabeceras de desarrollo de NVIDIA CUDA / NPP (nvidia-cuda-dev)"
            }

            import ctypes
            libcuda_installed = False
            try:
                ctypes.CDLL("libcuda.so.1")
                libcuda_installed = True
            except Exception:
                pass
            results["libcuda1"] = {
                "installed": libcuda_installed,
                "type": "optional",
                "description": "Biblioteca runtime NVIDIA CUDA (libcuda.so.1 / libcuda1)"
            }

            libnvenc_installed = False
            try:
                ctypes.CDLL("libnvidia-encode.so.1")
                libnvenc_installed = True
            except Exception:
                pass
            results["libnvidia-encode1"] = {
                "installed": libnvenc_installed,
                "type": "optional",
                "description": "Biblioteca runtime NVIDIA NVENC (libnvidia-encode.so.1 / libnvidia-encode1)"
            }

        try:
            from core.hw_probe import detect_host_vaapi_render_node
        except ImportError:
            from backend.core.hw_probe import detect_host_vaapi_render_node

        has_nvidia_hardware = shutil.which("nvidia-smi") is not None or os.path.exists("/dev/nvidia0")
        has_vaapi_hardware = detect_host_vaapi_render_node() is not None

        # Calculate all_required_met
        all_required_met = all(
            item["installed"]
            for item in results.values()
            if item["type"] == "required"
        )

        payload = {
            "software_type": software_type or "all",
            "dependencies": results,
            "all_required_met": all_required_met,
            "host_gpu": {
                "nvidia": has_nvidia_hardware,
                "vaapi": has_vaapi_hardware,
            },
        }
        self.logger.info(f"Check results payload for {software_type or 'all'}: {payload}")
        return payload

    # ── Tag discovery ─────────────────────────────────────────────

    async def fetch_available_tags(self, repo: str = "ffmpeg") -> list[str]:
        """Fetch available git tags from the remote repository.

        Returns a sorted list of tag names (most recent first).
        Uses `git ls-remote --tags` to avoid cloning.
        """
        if repo == "ffmpeg":
            url = self.FFMPEG_GIT_URL
        elif repo == "srt":
            url = self.SRT_GIT_URL
        elif repo in ["nvenc", "nvenc_headers"]:
            url = "https://github.com/FFmpeg/nv-codec-headers.git"
        else:
            url = repo

        try:
            proc = await asyncio.create_subprocess_exec(
                "git", "ls-remote", "--tags", "--sort=-v:refname", url,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, _ = await proc.communicate()

            tags = []
            for line in stdout.decode().strip().splitlines():
                ref = line.split("\t")[-1]
                # Skip dereferenced tag objects (^{})
                if ref.endswith("^{}"):
                    continue
                tag_name = ref.replace("refs/tags/", "")
                if "icecast" in url.lower():
                    # Strip 'icecast-' or 'v' prefix for user-friendly version presentation
                    clean_tag = re.sub(r'^(?:icecast[-_]|v)', '', tag_name, flags=re.IGNORECASE)
                    if clean_tag and clean_tag not in tags:
                        tags.append(clean_tag)
                else:
                    tags.append(tag_name)
            return tags
        except Exception as exc:
            self.logger.error(f"Failed to fetch tags for {repo}: {exc}")
            return []

    def get_ffnvcodec_tag(self, ffmpeg_version: str, host_nvenc_api: Optional[str] = None) -> str | None:
        """Determine correct ffnvcodec tag based on FFmpeg version and host NVENC API ceiling."""
        if not ffmpeg_version or any(dev in ffmpeg_version.lower() for dev in ["master", "dev", "git"]):
            return None
        try:
            from core.hw_probe import detect_host_nvenc_api_version, parse_nvenc_api_tuple
        except ImportError:
            from backend.core.hw_probe import detect_host_nvenc_api_version, parse_nvenc_api_tuple

        baseline_tag = "n13.0.19.0"
        try:
            # Strip leading alphabetic characters (like 'n' or 'v') to support git tags (e.g. 'n6.0')
            cleaned_version = ffmpeg_version.lstrip("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")
            parts = cleaned_version.split('.')
            major = int(parts[0])
            if major >= 7:
                baseline_tag = "n13.0.19.0"
            elif major == 6:
                baseline_tag = "n12.1.14.0"
            elif major == 5:
                baseline_tag = "n11.1.5.3"
            elif major <= 4:
                baseline_tag = "n9.1.23.2"
        except Exception:
            pass

        resolved_api = host_nvenc_api if host_nvenc_api is not None else detect_host_nvenc_api_version()
        host_tuple = parse_nvenc_api_tuple(resolved_api)
        base_tuple = parse_nvenc_api_tuple(baseline_tag)
        if host_tuple and base_tuple and base_tuple > host_tuple:
            # Clamp downward cleanly to a known tag compatible with the host's NVENC API ceiling
            fallback_ladder = [
                ((13, 1), "n13.1.15.0"),
                ((13, 0), "n13.0.19.0"),
                ((12, 2), "n12.2.72.0"),
                ((12, 1), "n12.1.14.0"),
                ((12, 0), "n12.0.16.1"),
                ((11, 1), "n11.1.5.3"),
                ((9, 1), "n9.1.23.2"),
            ]
            for api_ver, tag in fallback_ladder:
                if api_ver <= host_tuple:
                    return tag
            return "n9.1.23.2"

        return baseline_tag


    # ── Disk information ──────────────────────────────────────────

    def get_partition_free_space(self) -> dict:
        """Return free space (in MB and GB) on the partition hosting builds plus host CPU core count."""
        os.makedirs(self.builds_root, exist_ok=True)
        stat = os.statvfs(self.builds_root)
        free_bytes = stat.f_bavail * stat.f_frsize
        return {
            "free_mb": round(free_bytes / (1024 * 1024)),
            "free_gb": round(free_bytes / (1024 * 1024 * 1024), 1),
            "path": self.builds_root,
            "cpu_cores": os.cpu_count() or 4,
        }

    def get_disk_usage(self, build_id: int, builds_root: str = None) -> float:
        """Calculate disk usage in MB for a specific build."""
        build_path = self.get_build_path(build_id, builds_root)
        if not os.path.exists(build_path):
            return 0.0

        total_size = 0
        for dirpath, _dirnames, filenames in os.walk(build_path):
            for filename in filenames:
                filepath = os.path.join(dirpath, filename)
                if os.path.isfile(filepath):
                    total_size += os.path.getsize(filepath)
        total_mb = total_size / (1024 * 1024)
        if total_mb < 1 and total_size > 0:
            return round(total_mb, 2)
        return round(total_mb, 1)

    # ── Build execution ───────────────────────────────────────────

    async def run_build(self, build_id: int, ffmpeg_version: str,
                        srt_version: str | None, options: dict,
                        sdk_paths: dict | None, sources_cleaned: bool,
                        log_callback, auto_clean: bool = False, builds_root: str = None,
                        software_type: str = "ffmpeg",
                        max_jobs: Optional[int] = None,
                        low_priority: bool = True,
                        clean_sources_first: bool = False) -> dict:
        """Execute the build pipeline in an isolated staging revision directory."""
        if self.is_building:
            await log_callback("ERROR: Build already in progress\n")
            return {"success": False, "error": "Build already in progress"}

        # Check active thermal protection gate
        try:
            from core.hardware_health import hardware_health_manager
            if hardware_health_manager.active_protection_enabled:
                snap = hardware_health_manager.get_health_snapshot()
                if snap.get("status") == "critical":
                    err_msg = (
                        f"Thermal protection active: build halted due to critical hardware "
                        f"temperature ({snap.get('max_temp_c')}°C >= {hardware_health_manager.critical_threshold_c}°C)"
                    )
                    await log_callback(f"ERROR: {err_msg}\n")
                    return {"success": False, "error": err_msg}
        except Exception as e:
            logger.debug(f"Thermal protection check error: {e}")

        # WHIP requirement validation for FFmpeg 8.0+

        if software_type == "ffmpeg" and options.get("whip"):
            ver_str = ffmpeg_version.lstrip("n")
            if ver_str and ver_str[0].isdigit():
                try:
                    major_ver = int(ver_str.split(".")[0])
                    if major_ver < 8:
                        await log_callback(f"ERROR: WHIP requires FFmpeg 8.0 or newer (selected: {ffmpeg_version})\n")
                        return {"success": False, "error": f"WHIP requires FFmpeg 8.0 or newer (selected: {ffmpeg_version})"}
                except ValueError:
                    pass

        self.is_building = True
        self.active_build_id = build_id
        self._active_max_jobs = self.sanitize_max_jobs(max_jobs)
        self._active_low_priority = bool(low_priority)
        staging_install_path = self.get_revision_install_path(build_id, builds_root=builds_root)
        self._active_staging_path = staging_install_path
        result = {"success": False}

        try:
            src_path = self.get_src_path(build_id, builds_root)
            if clean_sources_first and os.path.exists(src_path):
                await log_callback("━━━ CLEAN COMPILE ENABLED: Removing existing sources ━━━\n")
                shutil.rmtree(src_path, ignore_errors=True)
            os.makedirs(src_path, exist_ok=True)
            os.makedirs(staging_install_path, exist_ok=True)

            await log_callback(
                f"━━━ BUILD RESOURCES: max_jobs={self._active_max_jobs} | "
                f"low_priority={self._active_low_priority} | staging={staging_install_path} ━━━\n"
            )

            # Instanciar la receta modular correspondiente
            from forge.recipes import get_recipe
            recipe = get_recipe(software_type, builds_root or self.workspace_root, runner=self)
            
            # Incorporar srt_version a las opciones si es ffmpeg para la receta
            if software_type == "ffmpeg" and srt_version:
                options["srt_version"] = srt_version

            res = await recipe.compile(
                build_id=build_id,
                version_tag=ffmpeg_version,
                options=options,
                sdk_paths=sdk_paths,
                install_path=staging_install_path,
                log_callback=log_callback
            )

            binary_path = res.get("binary_path") if isinstance(res, dict) else None
            if res.get("success") and binary_path and os.path.isfile(binary_path):
                # ── Auto-limpieza de fuentes si está activado ────────
                if auto_clean and os.path.exists(src_path):
                    await log_callback("\n━━━ AUTO-CLEAN ENABLED ━━━\n")
                    await log_callback("Cleaning temporary build sources to save space...\n")
                    self.clean_sources(build_id, builds_root)
                    await log_callback("Sources cleaned successfully.\n")

                ffprobe_candidate = os.path.join(staging_install_path, "bin", "ffprobe")
                result = {
                    "success": True,
                    "install_path": staging_install_path,
                    "ffmpeg_binary": binary_path if software_type == "ffmpeg" else None,
                    "ffprobe_binary": ffprobe_candidate if software_type == "ffmpeg" and os.path.isfile(ffprobe_candidate) else None,
                    "binary_path": binary_path,
                    "version_output": res.get("version_output"),
                    "disk_usage_mb": self.get_disk_usage(build_id, builds_root),
                    "sdk_paths": res.get("sdk_paths", sdk_paths),
                    "version_tag": res.get("version_tag"),
                    "build_options": res.get("build_options", options),
                    "hw_checks": res.get("hw_checks", []),
                }
            else:
                shutil.rmtree(staging_install_path, ignore_errors=True)
                err_detail = res.get("error") if isinstance(res, dict) else None
                if res.get("success") and not (binary_path and os.path.isfile(binary_path)):
                    err_detail = f"Compiled binary missing at {binary_path}"
                result = {"success": False, "error": err_detail or "Unknown build error"}

        except Exception as exc:
            shutil.rmtree(staging_install_path, ignore_errors=True)
            error_msg = str(exc)
            await log_callback(f"\nERROR DURING BUILD: {error_msg}\n")
            result = {"success": False, "error": error_msg, "disk_usage_mb": self.get_disk_usage(build_id, builds_root)}
        finally:
            self.is_building = False
            self.active_build_id = None
            self._active_max_jobs = 4
            self._active_low_priority = False
            self._active_staging_path = None

        return result

    # ── Build validation ──────────────────────────────────────────

    async def validate_build(self, binary_path: str, software_type: str = "ffmpeg", build_options: Optional[dict] = None) -> dict:
        """Validate the compiled binary using its recipe."""
        if not binary_path or not os.path.isfile(binary_path):
            return {"valid": False, "error": f"Binary not found: {binary_path}"}

        try:
            import inspect
            from forge.recipes import get_recipe
            recipe = get_recipe(software_type, self.workspace_root, runner=self)
            sig = inspect.signature(recipe.validate)
            if "build_options" in sig.parameters or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
            ):
                return await recipe.validate(binary_path, build_options=build_options)
            return await recipe.validate(binary_path)
        except Exception:
            try:
                if software_type == "decklink_tools":
                    cmd_flag = "--version"
                elif software_type == "icecast2":
                    cmd_flag = "-v"
                else:
                    cmd_flag = "-version"
                output = await self._get_command_output([binary_path, cmd_flag])
                return {"valid": True, "output": output}
            except Exception as exc:
                return {"valid": False, "error": str(exc)}

    # ── Source cleanup ────────────────────────────────────────────

    def clean_sources(self, build_id: int, builds_root: str = None) -> dict:
        """Remove source directories, keeping only compiled binaries+libs."""
        src_path = self.get_src_path(build_id, builds_root)
        if not os.path.exists(src_path):
            return {"cleaned": False, "reason": "Sources already removed"}

        shutil.rmtree(src_path)
        disk_usage = self.get_disk_usage(build_id, builds_root)
        return {"cleaned": True, "disk_usage_mb": disk_usage}

    # ── Build deletion ────────────────────────────────────────────

    def delete_build(self, build_id: int, builds_root: str = None) -> bool:
        """Remove the entire build directory from disk."""
        build_path = self.get_build_path(build_id, builds_root)
        if os.path.exists(build_path):
            shutil.rmtree(build_path)
            return True
        return False

    # ── Stop running build ────────────────────────────────────────

    async def stop_build(self) -> bool:
        """Kill the currently running build subprocess and its process group."""
        if self.current_process:
            import signal
            try:
                pgid = os.getpgid(self.current_process.pid)
                os.killpg(pgid, signal.SIGKILL)
            except Exception as e:
                self.logger.error(f"Failed to killpg process group: {e}")
                try:
                    self.current_process.kill()
                except Exception:
                    pass

            if self.current_task:
                try:
                    await self.current_task
                except Exception:
                    pass
            return True
        return False

    # ── Internal helpers ──────────────────────────────────────────

    def _clear_stale_git_locks(self, repo_path: str):
        """Remove any stale git lock files from a repository directory."""
        if not os.path.exists(repo_path):
            return
        lock_file = os.path.join(repo_path, ".git", "index.lock")
        if os.path.exists(lock_file):
            self.logger.warning(f"Found stale git index lock at {lock_file}, removing it.")
            try:
                os.remove(lock_file)
            except Exception as e:
                self.logger.error(f"Failed to remove stale git lock {lock_file}: {e}")

    async def _run_logged_cmd(self, cmd, log_callback, cwd=None, env=None,
                              ignore_errors=False):
        """Execute a command, streaming stdout lines to the log callback."""
        await log_callback(f"▶ {shlex.join(cmd)}\n")
        custom_env = os.environ.copy()
        if env:
            custom_env.update(env)
        custom_env["GIT_TERMINAL_PROMPT"] = "0"
        custom_env["GIT_ASKPASS"] = "true"
        custom_env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new"

        low_prio = bool(getattr(self, "_active_low_priority", False))

        def _preexec():
            os.setsid()
            if low_prio:
                try:
                    os.nice(15)
                except OSError:
                    pass

        self.current_process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            cwd=cwd,
            env=custom_env,
            preexec_fn=_preexec,
        )

        if low_prio:
            try:
                import psutil
                psutil.Process(self.current_process.pid).ionice(psutil.IOPRIO_CLASS_IDLE)
            except Exception:
                pass

        while True:
            line = await self.current_process.stdout.readline()
            if not line:
                break
            await log_callback(line.decode())

        await self.current_process.wait()
        return_code = self.current_process.returncode
        self.current_process = None
        if return_code != 0 and not ignore_errors:
            raise Exception(f"Command failed with exit code {return_code}")
        return return_code

    async def _get_command_output(self, cmd, env: dict | None = None) -> str:
        """Run a command and return its full stdout as a string."""
        custom_env = os.environ.copy()
        if env:
            custom_env.update(env)
        custom_env["GIT_TERMINAL_PROMPT"] = "0"
        custom_env["GIT_ASKPASS"] = "true"
        custom_env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new"

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=custom_env,
        )
        stdout, _ = await proc.communicate()
        return stdout.decode().strip()
