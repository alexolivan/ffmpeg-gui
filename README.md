# FFmpeg-GUI Orchestrator

FFmpeg-GUI is a feature-rich orchestrator and management panel designed to compile, automate, monitor, and configure persistent stream pipelines and custom FFmpeg binaries. 

Inspired by high-reliability systems and developer utility, it provides an intuitive wrapper around the FFmpeg CLI, turning complex console commands into visual, resilient, and manageable services.

![Dashboard Overview](docs/assets/screenshot1.png)

![Active Services](docs/assets/screenshot2.png)

---

## Core Features

### 🛠️ 1. Multi-Engine Forge & Toolchain Builder
- **In-App Compilation**: Compile custom binaries from source directly from the panel. Select specific repository tags and configure compiler options for multiple software engines:
  - **FFmpeg**: Video/audio transcoding and muxing with full hardware codec bindings.
  - **DeckLink Tools (`decklink-ctl`)**: Headless hardware control and telemetry helper for Blackmagic PCIe devices.
  - **PipeWire Audio**: Isolated daemon-managed audio router and AES67/RTP hub binaries.
  - **Icecast2**: High-performance audio streaming broadcast server.
  - **MediaMTX**: Multi-protocol zero-dependency media hub (SRT, WebRTC, RTSP).
  - **Web Kiosks (Chromium & Firefox ESR)**: Managed headless browser binaries for virtual display capture.
- **External SDK Management**: Automated uploading, extraction, and compilation binding for proprietary SDKs:
  - **Blackmagic DeckLink SDK**: Capture and playback support from professional PCIe hardware.
  - **NewTek NDI SDK**: High-quality IP video routing support.
  - **NVIDIA CUDA & NVENC/NVDEC**: Optional hardware-accelerated decoding/encoding integration (compiles cleanly on CPU-only hosts without NVIDIA hardware).
  - **Intel QuickSync (QSV) & VAAPI**: Hardware-accelerated transcoding support for Intel graphics processors.
  - **SRT (Secure Reliable Transport)**: Compiles with `libsrt` support.
  - **ZeroMQ (`libzmq`)**: Optional filtergraph control binding (`--enable-libzmq`) used for live in-process input switching.
- **Generic Recipe & Flag Drift Detection**: Compares compiled build snapshots and active configure flags against host libraries (surfacing `+Flags` or `Recipe` revision diffs) so existing profiles flag cleanly for recompilation and scheduled `system://forge_build` nightly tasks keep binaries aligned across updates.
- **Atomic Revision Swaps & 1-Click Rollback**: Builds compile into isolated revision directories with preserved previous working binaries for instant rollback if needed.

![FFmpeg Forge Builder](docs/assets/screenshot5.png)

![Icecast2 Forge Recipes & Build Profiles](docs/assets/screenshot17.png)

### 📺 2. Media Services & Daemon Streams
- **Persistent Pipelines**: Run RTMP, SRT (listener/caller), HLS, NDI, UDP, X11 Virtual Desktop (`x11grab`), or ALSA audio streams as persistent background daemons.
- **Virtual Desktop Ingest & Intelligent Audio/FPS Sync**: Ingest uncompressed video from X11 Virtual Desktops with automatic geometry adoption, 1-click framerate alignment, and 1-click ALSA loopback audio pairing (`hw:Loopback,1,X`) to prevent audio desync or FFmpeg stream mapping crashes.
- **Boot Sequence Hierarchies**: Configure specific startup ordering and delay gaps to synchronize cross-dependent streams (e.g., waiting for an input stream to initialize before starting a transcoder).
- **GPU/CPU Pipeline Diagramming**: An interactive resource pipeline diagram in the GUI that visually tracks GPU decoding, filtering, encoding, and CPU multiplexing flow.
- **Services Search & Protocol Filtering**: Filter active and stopped pipelines by engine type (`FFmpeg`, `MediaMTX`, `Icecast`, `Desktop`, `Kiosk`, `PipeWire`), input/output protocol, and free-text query.
- **Regional Broadcast Video Standard (`50Hz` PAL / `60Hz` NTSC)**: Node-wide video standard setting providing region-aligned DeckLink default formats (`Hi50`/`Hi59`), `25`/`50` fps Virtual Desktop presets, and live host clock/timezone telemetry in the Dashboard `System Info` card.
- **Optimistic Concurrency Guard (`config_revision` / `HTTP 409`)**: Versioned configuration hashes detect stale concurrent edits across browsers or CloudHub operators before overwriting newer service or task settings.
- **Unified WebSocket Telemetry**: Live system metrics, service statuses, resource locks, and on-demand process/task logs stream over `/ws/telemetry`, eliminating periodic HTTP polling in views and preview modals.
- **Live Stream Previews**: Embedded native HLS live video & audio player for HLS broadcast services, plus configurable periodic frame snapshots (MJPEG) with performance toggles for other streaming outputs.

![Hybrid GPU/CPU Transcode Pipeline](docs/assets/screenshot6.png)

![Live Stream Preview & Logs](docs/assets/screenshot3.png)

### ⚡ 3. MediaMTX Hub, Stream Paths & SSL/TLS Integration
- **Multi-Protocol Zero-Dependency Hub**: Deploy standalone MediaMTX daemon instances orchestrated through ephemeral YAML configs written to RAM (`/dev/shm`), with live atomic config hot-reload (`POST /processes/{id}/reload`) for path changes without dropping active streams.
- **Universal Stream Paths & Granular Security**: Configure routing rules (`inherit`, `custom`, `open` LAN modes) with decoupled Publish (Push) and Read (Pull) credentials per path.
- **In-RAM HLS Live Distribution & Storage Persistence**: Serves live HLS ultra-fast from RAM ring buffers without disk wear, with optional continuous stream recording to dedicated HLS storage volumes.
- **Bidirectional SRT Access Control**: Formats and parses SRT stream IDs (`#!::r=<path_id>,m=<publish|request>[,u=...,p=...]`) with interactive Hub connection assistants across FFmpeg sources and destinations.
- **SSL/TLS Security & Collision Protection**: Local Let's Encrypt / custom certificate binding for RTMPS and RTSPS with automatic $+10$ port offset safety allocation.
- **Live Stream Connection Matrix**: 1-click clipboard copy matrix for RTMP/S, RTSP/S, SRT, WebRTC (WHEP/WHIP), and HLS playback/ingest strings.

![MediaMTX Hub Service Configuration](docs/assets/screenshot14.png)

![MediaMTX Stream Connection Matrix & Live URI Generator](docs/assets/screenshot13.png)

### 📻 4. Icecast2 Audio Broadcasting & Radio Hub
- **Native Service Orchestration**: Manage dedicated Icecast2 server daemons directly alongside FFmpeg and MediaMTX pipelines.
- **Dual HTTP & HTTPS/TLS Sockets**: Run unencrypted listener sockets (TCP 7000) and encrypted TLS streams (TCP 7443) simultaneously with automated concatenated PEM certificate bundles.
- **Interactive Server Preview & Live Player**: Monitor stream status with an embedded live web iframe preview, HTML5 in-browser audio player for active mountpoints, listener counters, and real-time logs—routed through the internal reverse proxy so previews and audio work seamlessly over CloudHub tunnels as well.
- **Static, Fallback & Remote Relay Mountpoint Management**: Configure mountpoints with max audience limits, selectable sibling fallback drop protection (`fallback-mount` / `fallback-override`), burst buffers, and live `SIGHUP` configuration reload (`POST /processes/{id}/reload`) without disconnecting active listeners.
- **Remote Mountpoint Relaying (`<relay>`) & Federated Peer Pull**: Feed local mountpoints directly from remote Icecast/HTTP streams (`<relay>` for Icecast 2.3/2.4 and `<upstream>` for Icecast 2.5+) with optional HTTP Basic Auth credentials, on-demand pulling, and 1-click Federated Peer mountpoint selection.
- **Audience & Telemetry Monitoring**: Real-time `/status-json.xsl` and `/admin/stats.xml` telemetry polling directly into service cards and preview modal.
- **Automated Native Log Rotation & Lifecycle**: Configurable `<logsize>` and `<logarchive>` native rotation coupled with system scheduled tasks (`system://log_rotate`) for automated `.gz` compression, retention purging, and orphan cleanup.
- **FFmpeg Output Hub Integration**: 1-click Icecast destination assistant auto-negotiating container format and MIME types according to audio codecs (MP3, AAC, Opus, FLAC) with broadcast metadata tags (`-ice_name`, `-ice_genre`, `-ice_description`).
- **Recipe Management & Conflict-Free Cloning**: Universal recipe export/import (`software_build_recipe` v2) and dedicated 1-click service cloning with collision-free port allocation.

![Icecast2 Server Configuration & Mountpoints](docs/assets/screenshot16.png)

![Icecast2 Server Preview, Mountpoint Telemetry & Live Player](docs/assets/screenshot15.png)

### 🌐 5. Multi-Peer Federation & Auxiliary Service Sharing
- **Cluster Pairing & Cryptographic Inbound Keys**: Securely connect distributed `ffmpeg-gui` instances (e.g., edge transcoders and cloud relays). Generate signed pairing tokens (`FGPEER-...`) backed by AES-256-GCM pre-shared encryption keys and token identifiers (`fgp_k_...`).
- **Encrypted RPC & Service Catalog Exchange**: Remote nodes periodically synchronize catalogs of shared auxiliary services (MediaMTX Hubs, Icecast2 mountpoints) over encrypted zero-trust RPC endpoints without exposing administrative UI access.
- **Transparent Remote Leasing**: FFmpeg processes and automated scheduled tasks can bind to remote services as sources or destinations. The orchestrator automatically leases the remote service, provides real-time keep-alive heartbeats, and releases the lease upon process termination.
- **Latency & Cluster Health Monitoring**: Real-time round-trip latency tracking displayed in the Dashboard and Network settings. Supported on physical front-panel LCD displays via the dedicated `P2P` bi-color LED health profile.
- **High Availability Triggers & Lifecycles (HA-1)**: Bind any service to `ip_presence` (local VIP interface polling) or `external_signal` triggers with asymmetric anti-flapping hysteresis (`hold_off_seconds`, immediate `demote_grace_seconds`, and sliding-window dampening). Choose `master_only` (runs only on `ACTIVE`, with `Arm`/`Disarm` control and automatic shared-storage rescan) or `always_on` (hot-standby on secondary nodes with suppressed Signal Watchdog emails while `STANDBY`), plus optional passive `/api/ha/health/<key>` VRRP probes, `net.ipv4.ip_nonlocal_bind` Kernel Advisor, read-only `keepalived.conf` snippets, and `./bin/ffmpeg-gui-ha`.
- **Encrypted `ACTIVE -> STANDBY` SSL Replication**: When peered with mutual HA replication consent, the `ACTIVE` owner renews ACME/custom TLS certificates and pushes validated RSA/ECDSA bundles (`HA_SSL_SYNC`) over encrypted P2P RPCs with automatic reconnect catch-up and selective TLS reload without waking `STANDBY` `master_only` services.
- **Portable HA Profiles, Shared Storages & Service Replication (HA-2A / HA-2B)**: Mark Forge build recipes as HA cluster profiles, verify shared NFS/CIFS media storages across peers via ephemeral multi-peer Canary Probes, and automatically replicate HA service definitions using distributed edit locks (`HAEditLock`), deletion tombstones (`HADeletedTombstone`), live runtime sync (arm/mute/manual fallback), and canary-checked HA Rolling Restarts (`STANDBY` first, `ACTIVE` last).

![Peer Pairing Keys Management](docs/assets/screenshot18.png)

![Remote Federated Peer Nodes](docs/assets/screenshot19.png)

### 🖥️ 6. Virtual Desktops, Web Kiosks & Ingest
- **X11 Headless Virtual Desktops**: Spawn managed `Xvfb` and `x11vnc` virtual display sessions with configurable resolution, framerate, client-side cursor, and automatic watchdog self-healing.
- **Embedded noVNC Remote Display**: Full interactive remote control directly within the browser interface, with live connection status, display scaling, and fullscreen view.
- **Unattended Web Kiosks (Chromium & Firefox ESR)**: Deploy automated browser kiosks targeting specific virtual desktops with popup/first-run suppression, auto-fullscreen via `xdotool`, and GPU acceleration.
- **Persistent Profiles & Flash Storage Protection**: Decoupled profile architecture preserving cookies and logins across reboots while running cache on fast memory disks (`/dev/shm`) or disabled to protect SATADOM/SD storage.
- **Direct FFmpeg Desktop Ingest (`x11grab`)**: Capture live video feeds from virtual desktops into FFmpeg pipelines with 1-click 1:1 geometry/framerate alignment and secondary ALSA loopback audio pairing.

![Virtual Desktop Interactive Remote Display](docs/assets/screenshot20.png)

![Web Kiosk Diagnostics & Headless Browser Isolation](docs/assets/screenshot21.png)

![FFmpeg Desktop Ingest & Audio Pairing](docs/assets/screenshot22.png)

### 🎛️ 7. Professional AV Hardware & Control
- **Dedicated `Hardware & I/O` View**: Isolated hardware management section keeping Blackmagic DeckLink, Magewell Capture, and ALSA Mixer / Loopback routing controls separate from system-wide Settings and cleanly scoped for delegated operator access.
- **Blackmagic DeckLink Hardware Control**: Headless SDI/HDMI connector mapping (half/full duplex), real-time signal lock and format telemetry, and card firmware verification/flashing (`BlackmagicFirmwareUpdater`).
- **Magewell Capture Cards**: Hardware telemetry and routing for Pro Capture / Eco Capture / USB Capture devices (`mwcap-info` / `mwcap-control`), live FPGA temperature monitoring, connector switching, and V4L2/ALSA stream integration.
- **AudioScience Soundcards**: Advanced ALSA hardware support, resolving topology mapping, crosspoint volume matrix routing, and real-time DSP core load (%) and hardware temperature (°C) telemetry via `hpicontrol.py`.
- **ALSA Slot Persistence Advisor**: Real-time diagnostics detecting unpinned ALSA cards, conflicting modprobe rules, and hardware-drift mismatches after card additions/removals, generating ready-to-copy `/etc/modprobe.d/alsa-base.conf` slot configurations.
- **ALSA Loopback (`snd-aloop`) Routing**: Clean 8-subdevice virtual topology in the ALSA mixer with browser audio sandboxing (`asound.conf`), 1-click secondary audio pairing for virtual desktops, and fixed routing indicators (`◄ PCM X Playback`) between playout (`hw:Loopback,0,X`) and broadcast ingest (`hw:Loopback,1,X`).
- **Graphical Overlay Studio**: Fully graphical editor to place, scale, and preview graphic overlays on top of video streams.
- **Audio Dynamics & Filters**: Dynamic range compressors, multi-band graphic equalizers, and ALSA loopback routing.

![Blackmagic DeckLink Hardware Control](docs/assets/screenshot10.png)

![Magewell Pro Capture Control & Live Telemetry](docs/assets/screenshot11.png)

![ALSA Audio Routing Matrix](docs/assets/screenshot8.png)

![ALSA Loopback Virtual Audio Routing & Process Bindings](docs/assets/screenshot23.png)

![Graphic EQ & Dynamics Compressor](docs/assets/screenshot7.png)

### 🎚️ 8. PipeWire Audio Hub & Universal Audio Matrix
![PipeWire Audio Hub Service Configuration & Virtual Sinks](docs/assets/screenshot24.png)

![PipeWire Real-Time Audio Graph & Nodes Telemetry Inspector](docs/assets/screenshot25.png)

- **Isolated Daemon Orchestration**: Deploy dedicated PipeWire server daemons running entirely in ephemeral RAM directories (`/tmp/ffmpeg-gui/pipewire-{id}`) with custom quantum and sample rate (48000 Hz) isolation.
- **AoIP Operating Profiles & Virtual Sinks**: Configure multi-channel virtual audio sinks (`mix_bus`, `kiosk_audio`, etc.) with three AoIP operating profiles (`ffmpeg-gui Mesh (Flexible)`, `Audinate Dante / AES67 (Strict)` enforcing port `5004`, RTP payload `96`, 1 ms ptime and hardware PTP gating, and `Broadcast / AES67 (Standard)`).
- **PTPv2 Sync, BMCA & Non-Root Hardware Clocks**: IEEE 1588-2008 PTPv2 synchronization with BMCA Backup Master support, host OS `CLOCK_REALTIME` protection, non-root `/dev/ptp*` hardware clock access via udev rules, live `ptp4l`/`phc2sys` sidecar log tabs, and hitless sidecar reattachment across daemon restarts.
- **Desktop & Web Kiosk Native Audio Routing**: Route Virtual Desktop and Kiosk audio directly to PipeWire sinks via native PulseAudio emulation sockets (`PULSE_SERVER`), completely bypassing legacy `apulse` or `snd-aloop` constraints.
- **Universal FFmpeg Audio Matrix**:
  - Ingest directly from virtual bus monitors (`-f pulse -i <sink>.monitor`).
  - Playout directly into virtual sinks (`-f pulse <sink>`).
  - Bit-perfect 0% CPU Stream Copy (`-c:a copy`) passthrough between raw sources/destinations (ALSA, PipeWire, RTSP, RTP, file recording).
  - Automated lease management keeping the PipeWire daemon alive while active consumers stream and stopping cleanly on idle.
- **Reactive WebSocket Graph & SAP Radar Inspector**: Real-time WebSocket audio graph visualization (`pw-dump`), live node/port/link states, and SAP Radar stream discovery with dedicated `Online / Linked`, `Waiting`, and `Offline` indicators.

### 🛡️ 9. Process Watchdog & In-Band Signal Failover
- **Automatic Auto-Start & Circuit Breaker**: Recovers crashed or disconnected streams automatically, while a crash-loop circuit breaker aborts retries on unrecoverable fatal errors (missing binary protocol, format, or codec).
- **Freeze & Speed Protection**: Actively monitors process FPS, bitrate, and encoding speed, force-restarting streams if frames stall or speed drops below thresholds.
- **Two-Tier RAM Guardrail & Muxing Queue Ceiling**: Enforces per-service soft RAM limits and a global hard RAM limit (`watchdog_hard_memory_limit_mb`), paired with `-max_muxing_queue_size 1024` on live outputs to prevent unbounded memory growth during asymmetric A/V desync.
- **In-Band Signal Watchdog & Continuity Failover**: Dedicated `Watchdog` configuration tab injecting pass-through FFmpeg detectors (`silencedetect`, real-time `blackdetect` via metadata print, and `freezedetect`), with automatic VRAM bridge (`hwdownload`/`hwupload`) on hardware pipelines, `OR`/`AND` condition evaluation with recovery hold-off hysteresis, per-sensor trip counters inside the card `WATCHDOG` badge, 10-minute sliding-window flapping detection (surfaced on service cards, Dashboard `Flapping` counter, and Preview modal diagnostics), progressive signal self-restart backoff (`15s–120s`), selectable reactions (`Alert Only`, `Restart Self`, `Activate Backup` failover leases with 1-hop anti-cascade protection, or seamless in-process `Switch to Fallback` via `libzmq`/`streamselect` for continuous local inputs), and live manual/auto input switching controls in the service preview modal.
- **Jittered Backoff**: Uses exponential backoff delays combined with randomized jitter to break lockstep recovery loops and reduce server resource peaks during network outages.

![Watchdog & In-Band Signal Failover Configuration](docs/assets/screenshot27.png)

### ⏰ 10. Task Scheduler & Service Maintenance Orchestration
- **Automation Jobs**: Schedule recurring (cron-like) or one-shot encoding tasks (e.g., recording daily broadcasts, scheduled stream dumps) with an overlap guard that prevents parallel runs when a long media job is still active.
- **Service Orchestrator (`Start` / `Stop` / `Restart`)**: Scheduled startup (with optional **Reconcile Window on Boot** catch-up for cold reboots inside active Start/Stop windows while respecting operator manual stops), graceful shutdown (closing active recordings cleanly without triggering Watchdog recovery), or staggered restart tasks (`system://service_restart`) for 24/7 services with configurable inter-service delays.
- **Media Retention & Cleanup (`system://media_cleanup`)**: Scheduled cleanup tasks by maximum retention age (hours) and/or FIFO disk usage threshold (`%`), with optional subfolder recursion, optional pruning of orphaned catalog rows for externally deleted files, dry-run simulation mode, and safeguards protecting active recordings and assets referenced by services or tasks.
- **Safety Runtime Limits**: Define max duration timers to automatically clean up active tasks.
- **Bilateral Cloning**: Convert active or stopped media services into scheduled task templates, or duplicate an FFmpeg task config into a daemon service.

![Scheduled Tasks & Cron Automation](docs/assets/screenshot4.png)

![Service Maintenance Restart Task Configuration](docs/assets/screenshot26.png)

### 🔒 11. HTTPS & Let's Encrypt SSL Manager
- **Automated SSL/TLS Certificates**: Request and renew Let's Encrypt certificates directly from the GUI panel.
- **ACME Challenge Handler**: Integrated HTTP-01 challenge router (`/.well-known/acme-challenge/*`) for automated domain verification.
- **Status & Monitoring**: Real-time display of certificate validity, domain bindings, and automated expiration warnings.

### 💾 12. Granular Backup & Restore
- **Selective Section Toggles**: Export and import specific configuration parts (e.g., backing up media services, PipeWire Audio Hubs & AES67 AoIP profiles, virtual desktops, web kiosks, scheduled tasks, storage volumes, software engines, and peer federation credentials while leaving SMTP credentials or network port configs unchanged).
- **Format Verification & SSOT Synchronization**: Validates file integrity, application signature, and version compatibility before performing atomic SQLite database insertions (`SystemSettings`) and configuration file updates. Dynamic name re-resolution ensures web kiosks bind correctly to restored parent virtual desktops and virtual desktops re-link to designated PipeWire audio hubs.

### 🗄️ 13. Media Manager, Storage, HTTP HLS Routes, Log Retention & Branding
- **Integrated Media Manager & Continuous Recording**: Folder-scoped media browser over `media` storage volumes with chunked CloudHub-safe uploads, HTTP `Range` (`206`) browser preview, persistent per-storage thumbnails, and 24/7 segmented `file` recording (`mp4_frag`/`mkv`/`mpegts`/`mp3`) with optional wallclock alignment (`-segment_atclocktime 1` on exact 1-hour divisors) and `max_segments` FIFO pruning.

![Integrated Media Manager & Asset Browser](docs/assets/screenshot29.png)

- **Storage Management & HTTP HLS Delivery**: Configure local or mounted storage volumes, monitor disk space usage in real time, and map custom HTTP route paths (`/route_path -> HLS Storage`) with CORS and video caching headers to serve live and archived HLS manifests (`.m3u8`) and segments (`.ts`) directly through the web engine.
- **Decoupled Logging & Automated Rotation**: Decouples application server logs (`ffmpeg-gui.log`) from HTTP access logs (`access.log`), with noise suppression for media chunks and copytruncate rotation with configurable retention periods.
- **Branding Customization**: Customize the application name, panel headers, and console branding directly from the interface settings.

### 🔔 14. State-Based SMTP Notifications
- **Alert Fatigue Prevention**: Stateful notification queue that filters redundant alerts. Emails are dispatched exclusively on initial stream crashes, recovery success, and final retry exhaustion.
- **Per-Service Email Mute & Timed Snooze**: Silence outgoing email alerts per service for timed windows (`1h`, `4h`, `24h`) or indefinitely from the service card or preview modal without disabling Watchdogs, logs, or UI telemetry.
- **In-Band Signal Alarms & Recovery**: Coalesced email alerts when signal watchdog sensors (`silence`, `black`, `freeze`) trip or recover after hold-off hysteresis.
- **System Health Checks**: Active warnings for pending SSL/TLS certificate expirations, disk space utilization exceeding 90%, and debounced hardware thermal overheating and throttling events.

### 📟 15. CFA635 LCD Display Driver
- **Serial LCD Integration**: Direct driver control for CrystalFontz CFA635 USB/Serial displays. Renders live CPU, RAM, active stream counts, locator beacons, and handles backlight dimming timeouts.
- **Bicolor Status LEDs**: Maps physical LEDs to profile monitors:
  - Heartbeat status indicator.
  - Active stream/service health.
  - Task execution monitor (reflects latest execution results).
  - High-resource alerts.
  - Storage usage alerts.
  - Recording indicator (active REC pilot).
  - Federated peer status monitor (`P2P` profile with worst-state aggregation).
  - Thermal overheat and throttling alert (`THERM` profile).

### 🌐 16. Styling & Localization
- **Multi-Theme Engine**: 5 visual styles (Studio Dark, Cyberpunk Neon, Nordic Frost, Broadcast Light, Warm Paper) loaded instantly without page flash.
- **Full Translations**: English, Spanish, and Catalan interfaces with 100% i18n parity.
- **Modern 4-Column 1080p Layout**: Responsive 4-column dashboard grid layout maximizing space utilization on high-resolution broadcast control monitors.

### 🌡️ 17. Industrial Hardware Telemetry & Thermal Shielding
- **Kernel-Level Health Extraction**: Direct `/sys/class/hwmon` and `/sys/devices/system/cpu` reading with package/core temperatures, cooling fan RPM tachometers, and CPU throttling detection (`throttle_active`, `package_throttled`, `core_throttled`).
- **Host System & Service Uptimes**: Live side-by-side telemetry comparison of host OS uptime versus `ffmpeg-gui` systemd unit runtime directly in the Dashboard.
- **Specialized Card Telemetry**: AudioScience DSP load and temperature tracking via `hpicontrol.py`, Magewell Pro Capture FPGA core temperatures, and Blackmagic DeckLink PCIe link generation/bus width.
- **Debounced Multi-Tier Thermal Alerting**: SMTP email alerts with 15-minute hysteresis cooldowns, Crystalfontz CFA635 USB LCD red LED `THERM` alerts, and dashboard alarms.
- **Active Thermal Protection Shielding**: Optional toggle (`thermal_active_protection`) that automatically blocks starting new scheduled tasks or FFmpeg Forge compilation jobs when critical temperature limits are reached, protecting broadcast transcoders from thermal damage.

![Theme Switcher & Localization Settings](docs/assets/screenshot9.png)

![Warm Paper Theme in Task Scheduling](docs/assets/screenshot12.png)

### 🛡️ 18. Brute-Force Protection & Security Logging (Fail2ban Ready)
- **In-Memory IP Lockout**: Built-in guard tracks failed login attempts in RAM and temporarily bans abusive clients (`HTTP 429 Too Many Requests` / `Retry-After`) with zero SQLite overhead during attacks.
- **Permanent Loopback Immunity**: Localhost and loopback interfaces (`127.0.0.1`, `::1`) are hardcoded as immune to prevent locking out local SSH tunnels or reverse proxies, alongside custom CIDR/IP whitelisting.
- **Standardized Logs for External IDS/IPS**: Standardized warning events emitted in `ffmpeg-gui.log` and Nginx-format HTTP lines in `access.log` with real client IP resolution via `X-Forwarded-For` and `X-Real-IP`.
- **Ready-to-use Fail2ban Rules**: Pre-configured filter and jail definitions are included in the repository under [`packaging/fail2ban/`](packaging/fail2ban/):
  - `packaging/fail2ban/filter.d/ffmpeg-gui.conf` $\rightarrow$ copy to `/etc/fail2ban/filter.d/`
  - `packaging/fail2ban/jail.d/ffmpeg-gui.local` $\rightarrow$ copy to `/etc/fail2ban/jail.d/`

```bash
# 1-step installation
sudo cp packaging/fail2ban/filter.d/ffmpeg-gui.conf /etc/fail2ban/filter.d/
sudo cp packaging/fail2ban/jail.d/ffmpeg-gui.local /etc/fail2ban/jail.d/
sudo fail2ban-client reload
```

### 🧰 19. Administrative Rescue CLI (`ffmpeg-gui-admin`)
- **Out-of-Band Recovery**: Command-line utility to diagnose and recover instances without browser access.
- **Admin Password Reset**: Reset administrative passwords directly from the terminal (`reset-admin`).
- **IP Ban & Lockout Clearing**: Clear active in-memory brute-force lockouts (`reset-lockout` / `reset-all`) in case an administrator gets locked out.
- **Instance Diagnostics**: Inspect active ports, database status, systemd service health, and current listening interfaces (`status`).

```bash
# Quick CLI usage
./bin/ffmpeg-gui-admin status
./bin/ffmpeg-gui-admin reset-lockout
./bin/ffmpeg-gui-admin reset-admin
```

### 🌐 20. Dynamic Interface Binding & Live Firewall Matrix
- **Dynamic Interface Enumeration**: Detects all physical, virtual, and loopback interfaces (IP, netmask, MAC, speed, and link state).
- **Fail-Safe Bind Resolver**: Prevents administrative lock-out if network interfaces change, drop, or migrate; automatically falls back to `0.0.0.0` with clear diagnostic warnings.
- **Daemon Integration**: Bind FFmpeg-GUI core, MediaMTX, Icecast2, and PipeWire Audio Hubs (AES67 AoIP, SAP discovery, PTPv2) to specific interfaces or individual IP addresses.
- **Live Firewall Matrix & Rule Generator**: Real-time socket scanner reporting live listening ports across all daemons, stream pipelines, and AoIP receivers with 1-click copyable UFW and iptables rule sets.

### 📡 21. LAN Discovery Beacon & Desktop Companion
- **Multi-NIC / Multi-Subnet UDP Beacon**: Background presence service enumerating all active physical/VLAN/bridge LAN IPv4 interfaces (`"ips"`), broadcasting JSON appliance heartbeats on port `59990/udp` to both `255.255.255.255` and per-subnet directed broadcast addresses with a hardware-backed node identity.
- **HA-3 Quorator Auto-Recovery**: Port `59990/udp` also listens for `ffmpeg-gui-quorator` LAN witness beacons to track DHCP IP changes automatically; if a host firewall is enabled, allow `59990/udp` inbound (see [INSTALL.md](INSTALL.md#9-network--firewall-ports-discovery-ha-3--quorator)).
- **Web GUI Kill-Switch**: Fully configurable and toggleable from Web GUI Settings (`Network & SSL`) or REST API.
- **Desktop Companion App**: Pair with [ffmpeg-gui-scanner](https://github.com/alexolivan/ffmpeg-gui-scanner) on Windows, macOS, or Linux for zero-configuration LAN discovery, live vitality tracking, and 1-click dashboard access.

### ☁️ 22. CloudHub Central Directory & Reverse Tunnel Bastion
- **Zero-Port-Forwarding Remote Access**: Outbound WebSocket reverse tunnel connecting to a central [ffmpeg-gui-cloudhub](https://github.com/alexolivan/ffmpeg-gui-cloudhub) instance, bypassing firewalls and CGNAT without requiring VPN setups or open inbound router ports.
- **In-Memory ASGI Bridge & Chunked Streaming**: Proxied HTTP, chunked streaming responses (live MJPEG previews and internal Icecast reverse proxying), and WebSocket traffic execute directly within the local FastAPI application, with per-frame size guards against oversized payload disconnects.
- **Zero-Knowledge Single Sign-On (SSO)**: Ephemeral HMAC-SHA256 signed assertions grant instant operator access without sharing local passwords.
- **Fine-Grained RBAC Claims Enforcement**: Signed tunnel capability assertions (`authz_claims`) enforce module, service, and task level permissions (`monitor`, `operate`, `manage`, `admin`) across HTTP, WebSocket streams, VNC view-only mode, and redacted UI controls.
- **1-Click Token Enrollment**: Simple enrollment flow from the Network settings card with live vitality telemetry streaming.

### 📊 23. Volatile 24h RRD Metrics & Prometheus / OpenMetrics Exporter
- **Zero Disk Writes (Flash/SATADom Friendly)**: Pure in-memory multi-tier circular buffers (`30m` @ 5s, `6h` @ 60s, `24h` @ 300s) storing live telemetry (bitrate, fps, speed, cpu, ram) under 100 KB RAM per service with zero flash storage writes.
- **Min/Max Outlier Envelope Retention**: Brief drops (such as bitrate falling to 0 for a few seconds) remain visible over 24h via shaded corridor envelopes rather than disappearing into averaged lines.
- **In-Card Micro-Sparklines & Expandable Histograms**: Compact sparklines in service cards with anomaly indicators and expandable interactive SVG drawer histograms with hover tooltips and crosshairs across all 5 visual themes.
- **Authenticated Prometheus / OpenMetrics v2 Exporter**: Standard `/api/metrics` and `/metrics` scraper endpoints exposing host health, FFmpeg, Icecast2, MediaMTX, PipeWire, task, peer latency, and `ffmpeg_gui_service_signal_alarm` metrics, configurable in Settings with Bearer token authentication, IP/CIDR filtering, and copyable `prometheus.yml` scrape configs. Ready-to-import Prometheus and Grafana dashboard templates are available in [`packaging/prometheus/`](packaging/prometheus/).

![Prometheus & OpenMetrics Exporter Settings](docs/assets/screenshot28.png)

### 📋 24. Dedicated Logs View, Event Audit & Local-Owner Daemon Log Viewer
- **Top-Level Navigation View**: Dedicated `Logs` view at the bottom of the 3-zone grouped sidebar, unifying human operational history and automated runtime events in one place.
- **Operational & Event Audit Timeline (`Activity & Audit`)**: Records human configuration changes (with semantic field diffs and actor/channel attribution) alongside state transitions from Watchdogs (`SERVICE_CRASH`, `WATCHDOG_RESTART`, `WATCHDOG_EXHAUSTED`, `WATCHDOG_RECOVERY`), Signal Failover (`SIGNAL_ALARM`, `FALLBACK_SWITCH`, `FALLBACK_RECOVERY`, `SIGNAL_RECOVERY`), task failures (`TASK_FAILED`), Forge builds, and local login/system events, complete with category, dynamic action, origin, time-range, and search filters.
- **Row-Level RBAC Scoping**: CloudHub operators with partial permissions only see events linked to their permitted services, tasks, or domains (`media`, `forge`), with IP addresses removed and URL credentials masked below `manage` level.
- **Local-Owner-Only Daemon Log Viewer (`Daemon Log`)**: Exclusive tab restricted strictly to direct local owner sessions (never exposed over CloudHub tunnels), reading either active log files on disk (bounded EOF tail) or an in-memory ring buffer when running in `journalctl` mode.

![Operational & Event Audit Log](docs/assets/screenshot30.png)

![Local-Owner System Daemon Log Viewer](docs/assets/screenshot31.png)

---

## Architecture

- **Backend**: FastAPI (Python), SQLite (SQLAlchemy), and Uvicorn.
- **Frontend**: React 19, TypeScript, Vite, Tailwind CSS, and `react-i18next`.
- **System Wrapper**: Integrates with systemd service units running in user-space or system-wide space.

---

## Development Note

This project has been developed entirely in pair-programming using AI agent tools (collaborating with Google DeepMind's Antigravity coding assistant).
