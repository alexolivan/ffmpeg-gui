# Installation & Upgrade Guide

This guide details the installation, dependency setup, and upgrade workflow for **FFmpeg-GUI**.

---

## System Requirements

- **Operating System**: Linux (Ubuntu 20.04+ or Debian 11+ recommended).
- **Python**: Version 3.10 or higher (with `venv` support).
- **Node.js**: Version 20.19+ or 22.13+ with `npm` (automatically provisioned isolated in `.node/` by `install.sh` and `update.sh` on older distros such as Debian 12 Bookworm without modifying system `apt`/`dnf` repositories).
- **Compiler Tools & Libraries**: `gcc`, `make`, `meson`, `ninja-build`, `pkg-config`, `yasm`/`nasm`, and development headers (`libx264-dev`, `libx265-dev`, `libssl-dev`, `libfdk-aac-dev`, `libmp3lame-dev`, `libvorbis-dev`, `libopus-dev`, `libasound2-dev`, `libpulse-dev`, `libdbus-1-dev`, `libudev-dev`, `libsndfile1-dev`, `libxml2-dev`, `libxslt1-dev`, `libzmq3-dev`) required to compile custom FFmpeg (including `libzmq` for live input fallback switching), PipeWire, and Icecast2 binaries.
- **Audio & System Utilities**: `alsa-utils` (provides `amixer`, required for soundcard mixer controls and AudioScience matrix routing), `libasound2-plugins` (installed automatically by `install.sh --system`), `apulse` (PulseAudio emulation wrapper for ALSA), `ethtool` (NIC hardware timestamping and link capabilities inspection), and `linuxptp` (provides `ptp4l` for PTPv2 IEEE 1588-2008 / AES67 network synchronization and master clock orchestration).
- **ALSA Loopback Kernel Driver (`snd-aloop`)**: Required for capturing Virtual Desktop and Web Kiosk audio into FFmpeg pipelines without PulseAudio/PipeWire. Automatically loaded and persisted by `install.sh --system`.
- **Optional System Packages**: Standard `icecast2` package (`sudo apt install icecast2`) can be installed directly from Debian/Ubuntu repositories if source compilation via Forge is not desired.
- **Optional Hardware Tools**:
  - NVIDIA GPU with proprietary drivers & CUDA toolkit (optional for hardware acceleration; system compiles and runs on CPU-only hosts without NVIDIA drivers).
  - Intel graphics processors with QSV / VAAPI media drivers (e.g., `intel-media-driver` for low-overhead hardware transcoding) and `intel-gpu-tools` for real-time engine and VRAM telemetry.
  - Blackmagic DeckLink PCIe cards (requires `desktopvideo` Linux drivers and DeckLink SDK uploaded in the Forge).
  - Magewell capture devices (HDMI/SDI capture routed via V4L2).
  - AudioScience & ALSA professional soundcards (ALSA audio matrix, mixer topology, and hardware faders; requires `alsa-utils`, proprietary `hpklinux` driver, and optional `hpicontrol.py` Python bindings for live DSP core load and temperature telemetry).
  - CrystalFontz CFA635 USB LCD Display (hardware status LEDs and real-time telemetry LCD).

---

## 1. Installation

FFmpeg-GUI provides an interactive `install.sh` script supporting two execution contexts.

To run the installation:
```bash
chmod +x install.sh
./install.sh
```

### Option A: System-wide Service (Production Deployment)
- **Target Location**: `/etc/systemd/system/ffmpeg-gui.service`
- **Privilege & Telemetry Capabilities**: Grants `CAP_NET_BIND_SERVICE` to allow binding to privileged HTTP/HTTPS ports (80/443), and `CAP_PERFMON` / `CAP_SYS_ADMIN` to `intel_gpu_top` (from `intel-gpu-tools`) for non-root GPU hardware monitoring.
- **Dedicated User**: Spawns a dedicated system user/group `ffmpeg-gui:ffmpeg-gui` to run the daemon in isolation.
- **NVIDIA GPU Support**: The installer automatically detects if an NVIDIA GPU is present. If found, it installs `nvidia-uvm-init.service` to initialize Unified Memory device nodes at boot, resolving CUDA driver binding delays before the orchestrator launches. If no NVIDIA GPU is present, this unit is skipped, and the orchestrator runs on CPU.

### Option B: User-space Service (Local/Development Deployment)
- **Target Location**: `$HOME/.config/systemd/user/ffmpeg-gui.service`
- **Permissions**: Runs under the current user's session without requiring root privileges.
- **Port Limitation**: Must bind to ports above 1024 (defaults to port `8000`).

---

## 2. Capability Configuration (Privileged Ports & Hardware Telemetry)

To allow the Python application to bind to port 80/443 and monitor Intel GPU metrics without running as root:
1. The installer sets capabilities on the Python binary and `intel_gpu_top`:
   ```bash
   sudo setcap cap_net_bind_service=+ep $(readlink -f venv/bin/python3)
   sudo setcap cap_perfmon,cap_sys_admin=+ep $(which intel_gpu_top)
   ```
2. The systemd service unit includes capabilities and realtime scheduling limits (used by PipeWire AoIP/AES67 hubs and PTP sidecars):
   ```ini
   CapabilityBoundingSet=CAP_NET_BIND_SERVICE CAP_NET_ADMIN CAP_NET_RAW CAP_SYS_TIME CAP_SYS_NICE CAP_IPC_LOCK CAP_PERFMON CAP_SYS_ADMIN
   AmbientCapabilities=CAP_NET_BIND_SERVICE CAP_NET_ADMIN CAP_NET_RAW CAP_SYS_TIME CAP_SYS_NICE CAP_IPC_LOCK
   LimitRTPRIO=95
   LimitNICE=-19
   LimitMEMLOCK=infinity
   ```
3. If capabilities are modified or python packages are updated, capabilities and PTP hardware clock device permissions (`/etc/udev/rules.d/99-ffmpeg-gui-ptp.rules` for `/dev/ptp*`) can be verified and re-applied using:
   ```bash
   sudo bash scripts/setup-system-capabilities.sh
   ```

---

## 3. Virtual Audio Routing: ALSA Loopback (`snd-aloop`) & PipeWire Audio Hub

Virtual Desktops and Kiosk browsers can route audio into FFmpeg pipelines via two backends:
1. **ALSA Loopback (`snd-aloop`)**: Zero-daemon kernel virtual soundcard utilizing `apulse` emulation wrappers for Firefox and Chromium.
2. **PipeWire Audio Hub**: Dedicated daemon-orchestrated virtual audio buses running in ephemeral RAM (`/tmp/ffmpeg-gui/pipewire-{id}`) with native PulseAudio socket emulation, per-sink channel configuration, and optional AES67 multicast network broadcasting.

When using ALSA Loopback, the Linux kernel's `snd-aloop` virtual soundcard driver is utilized.

### Verification
Check if the module and virtual card are registered:
```bash
lsmod | grep snd_aloop
cat /proc/asound/cards
arecord -l
```
When active, `/proc/asound/cards` will display:
```
Card [Loopback]: Loopback - Loopback
```

### Manual Configuration & Persistence
If running in user-space or configuring manually:
1. Load the module in kernel:
   ```bash
   sudo modprobe snd-aloop
   ```
2. Enable persistence across reboots:
   ```bash
   echo "snd-aloop" | sudo tee /etc/modules-load.d/snd-aloop.conf
   ```
3. Set non-conflicting card index and substream allocation (default 8 substreams):
   ```bash
   echo "options snd-aloop index=-2 enable=1 pcm_substreams=8" | sudo tee /etc/modprobe.d/snd-aloop.conf
   ```

> [!TIP]
> If your system requires running more than 8 concurrent Virtual Desktops with isolated audio, increase `pcm_substreams=16` or `32` in `/etc/modprobe.d/snd-aloop.conf`.

### Sound Card Slot Ordering Advisor

When multiple sound cards are present or when using AudioScience DSP adapters (`snd-asihpi`):
1. **Sound Card Index Pinning**: ALSA loads sound drivers asynchronously by default, which can cause card numbers (`hw:0`, `hw:1`) to alternate across boots or drift after hardware swaps. The panel includes an integrated **ALSA Advisor** in *Hardware & I/O > ALSA Audio* that detects unpinned or out-of-sync slot configs and generates the recommended `/etc/modprobe.d/alsa-base.conf` snippet (`options snd slots=...`) to ensure deterministic card ordering.

---

## 4. Custom FFmpeg SDK Setup (NDI & DeckLink)

The in-app compiler supports linking external SDKs for NDI and Blackmagic DeckLink:
- **Automatic Retrieval**: When triggering a compilation in the panel, `SdkManager` handles downloading, extracting, and configuring the required files.
- **Local Workspace**: SDK components are stored in the local workspace directory under:
  - `data/sdks/decklink/<version>`
  - `data/sdks/ndi/<version>`
- **Compiler Flags**: The build manager automatically resolves cflags, libraries, and rpath dependencies for these directories during the FFmpeg compilation phase.

---

## 5. Upgrading (Zero-Downtime Updater)

The `update.sh` script pulls the latest dependencies, builds the frontend, verifies systemd configurations, and restarts the service. 

Because `ffmpeg-gui` uses **`KillMode=process`** in its systemd units, **restarting the service does not terminate active FFmpeg streams**. The orchestrator will re-attach to the surviving processes on startup and restore telemetry without interruption.

To run the update:
```bash
# Interactive mode
./update.sh

# Non-interactive mode (assumes yes to prompts)
./update.sh -y

# Audit and reconcile OS system dependencies only (via install.sh)
./install.sh --dependencies-only -y
```

### What `update.sh` does:
1. **`[PHASE 0.5/3]` OS Dependency Reconciliation**: Invokes `install.sh --dependencies-only -y` to install newly required system packages (such as `libzmq3-dev`) while skipping redundant checks.
2. **`[PHASE 1/3]` Python Virtual Environment**: Verifies network connectivity with air-gap timeouts and installs updated `backend/requirements.txt` dependencies (including `pyzmq`).
3. **`[PHASE 1.2/3]` Database Schema Migrations**: Runs idempotent SQLite schema migrations safely before booting the daemon.
4. **`[PHASE 1.5/3]` Systemd & Rescue CLI**: Re-generates systemd capabilities/units if missing and installs/updates CLI helpers (`./bin/ffmpeg-gui-admin`, `./bin/ffmpeg-gui-diagnose`, `./bin/ffmpeg-gui-dbquery`, `./bin/ffmpeg-gui-ha`).
5. **`[PHASE 2/3]` Frontend Build**: Uses package-lock hash caching to avoid unnecessary `npm install` runs and builds minified Vite assets.
6. **`[PHASE 3/3]` Warm Reload**: Gracefully restarts the `ffmpeg-gui` orchestrator process without interrupting active FFmpeg pipelines. Existing Forge builds that lack newly available flags (e.g. `+Flags libzmq`) are automatically flagged as pending recompilation.

---

## 6. Emergency Rescue & Administration CLI (`ffmpeg-gui-admin`)

If you are locked out of the web interface (due to forgotten passwords, brute-force IP lockout, or misconfigured listen ports), the administration CLI allows out-of-band recovery:

```bash
# View active service state, ports, and listening interfaces
./bin/ffmpeg-gui-admin status

# Clear in-memory IP bans (brute-force lockouts)
./bin/ffmpeg-gui-admin reset-lockout

# Reset administrator password
./bin/ffmpeg-gui-admin reset-admin

# Reset all security guards and password in one step
./bin/ffmpeg-gui-admin reset-all
```

For read-only host & database inspection over SSH (pure Python stdlib — no `sqlite3` package or virtualenv required, auto-resolves the active database path from `/etc/ffmpeg-gui/ffmpeg-gui.conf` or `/var/lib/ffmpeg-gui/ffmpeg_gui.db`):

```bash
# High-level diagnostic summary, media assets, services, storages, and active FFmpeg segments
./bin/ffmpeg-gui-diagnose summary
./bin/ffmpeg-gui-diagnose media --service-id 17
./bin/ffmpeg-gui-diagnose services
./bin/ffmpeg-gui-diagnose storages
./bin/ffmpeg-gui-diagnose segments

# Direct SQLite queries (read-only by default; supports --tables, --schema, --format json|csv, --write)
./bin/ffmpeg-gui-dbquery --tables
./bin/ffmpeg-gui-dbquery "SELECT id, status, filename FROM media_assets ORDER BY id DESC LIMIT 20"

# High Availability status, external Keepalived trigger signal, VRRP health probe, HA-2A parity, and HA-2B replication tools
./bin/ffmpeg-gui-ha status
./bin/ffmpeg-gui-ha trigger vip_primary active
./bin/ffmpeg-gui-ha health vip_primary
./bin/ffmpeg-gui-ha builds
./bin/ffmpeg-gui-ha verify-storage shared_nas_media
./bin/ffmpeg-gui-ha parity
./bin/ffmpeg-gui-ha services
./bin/ffmpeg-gui-ha sync-services
./bin/ffmpeg-gui-ha rolling-restart 1
```

*HA Kernel Note*: When running `always_on` services bound explicitly to a floating Virtual IP (VIP) before failover, enable non-local binding in Linux (`sysctl -w net.ipv4.ip_nonlocal_bind=1`, or persistently in `/etc/sysctl.d/99-ffmpeg-gui-ha.conf`). Settings -> Network includes a live Kernel Advisor banner and read-only `keepalived.conf` template generator.

---

## 7. Uninstallation

To remove all configuration files, database data, systemd services, and dependencies:

```bash
chmod +x uninstall.sh
./uninstall.sh
```
*Note: This will stop any active systemd units and remove the local SQLite database. Ensure you have backed up any configurations via the Settings panel before running this.*

---

## 8. Prometheus & OpenMetrics Exporter

`ffmpeg-gui` includes a pass-through OpenMetrics scraper endpoint served on the main application port:
- **Endpoints**: `/api/metrics` and `/metrics`
- **Security**: Disabled by default. Can be enabled in Settings (`Network -> Prometheus & OpenMetrics Exporter`) with Bearer token authentication and CIDR IP whitelisting.
- **Storage Impact**: Zero disk writes. All metrics are collected dynamically from process execution state and volatile in-memory RRD buffers, making it suitable for SATADom or flash-memory installations.
- **Templates**: Example `prometheus.yml` scrape config and ready-to-import Grafana dashboard JSON are located under [`packaging/prometheus/`](packaging/prometheus/).

---

## 9. Network & Firewall Ports (Discovery, HA-3 & Quorator)

If a host firewall (`ufw`, `nftables`, `firewalld`) is active on `ffmpeg-gui` nodes, allow the required discovery and cluster ports:

| Port | Protocol | Direction | Purpose |
| :--- | :--- | :--- | :--- |
| `8000` / `8443` *(or configured port)* | `TCP` | Inbound on `ffmpeg-gui` | Web UI, REST API, Peer Federation RPC, and encrypted `witness-announce` from `ffmpeg-gui-quorator` (`contenders`) |
| `59990` *(configurable)* | `UDP` | Inbound broadcast on `ffmpeg-gui` | LAN discovery beacon for `ffmpeg-gui-scanner` and DHCP-resilient auto-recovery from `ffmpeg-gui-quorator` |
| `9443` *(default)* | `TCP` | Outbound to `ffmpeg-gui-quorator` | Encrypted `voter_only` quorum witness RPC for HA-3 `cluster_election` |

Example `ufw` rules on an `ffmpeg-gui` node:

```bash
# Allow LAN discovery beacon & Quorator witness auto-discovery
sudo ufw allow 59990/udp

# Allow Web UI / Peer RPC on the configured port (adjust if using 80/443 or custom port)
sudo ufw allow 8000/tcp
```
