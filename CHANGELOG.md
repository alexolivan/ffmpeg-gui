# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [3.5.16] - 2026-12-23

### Added
- **Human-Readable HA Quorum Summaries & `leader_name` (`backend/core/ha_election.py`, `haHelpers.ts`, `HaStatusCard.tsx`, `HaTriggersCard.tsx`, `en`/`es`/`ca` locales)**: Exposed `leader_name` in election snapshots and replaced ambiguous `0/2 (3)` / `3/2 (3)` fractions with clear role-aware summaries across both the compact Dashboard HA Status card and the detailed HA Triggers view (plus a `Not ready` badge when candidacy is blocked).
- **Editable Remote Peer Endpoint URL (`RemotePeersCard.tsx`, `en`/`es`/`ca` locales)**: Added an inline `Endpoint URL` editor + Save & Sync button inside the expanded peer row (backed by existing `PUT /api/peers/remote-nodes/{id}`).

### Fixed
- **Self-Signed TLS Endpoint Caching (`backend/core/peer_manager.py`)**: Cached self-signed peer endpoints after the first `SSLError` so subsequent RPC heartbeats skip the failing `verify=True` handshake, cutting latency and eliminating repeated TLS handshake errors on witnesses.

## [3.5.15] - 2026-12-23

### Fixed
- **Immediate HA `master_only` Lifecycle Reconciliation (`backend/core/ha_manager.py`, `backend/main.py`, `backend/core/ha_replication.py`)**: Added `reconcile_service_lifecycle` / `schedule_service_reconcile` so saving or replicating a trigger reassignment immediately starts an armed `master_only` service if the target trigger is already `ACTIVE` (or stops it with `ha_demotion=True` if moved to `STANDBY`) without waiting for a future transition edge.
- **Missing Local Trigger Dropdown Trap (`frontend/src/components/forms/ServiceHaSection.tsx`, `en`/`es`/`ca` locales)**: Displayed a disabled warning `<option>` and explanatory banner whenever a service references an `ha_trigger_key` that does not exist on the local node, preventing the browser from silently showing the first local trigger while submitting the stale key.

## [3.5.14] - 2026-12-23

### Fixed
- **HA Service Hash Self-Healing & Conflict Deduplication (`backend/core/ha_replication.py`, `backend/core/peer_manager.py`)**: Recomputed the canonical `ha_config_hash` on equal-revision sync checks so stale DB hashes self-heal to `ALREADY_SYNCED` instead of triggering false-positive `sync_conflict` states, refreshed stale sender hashes on `HA_SYNC_PULL`/push catch-up, and stopped repeating `HA_SERVICE_SYNC_CONFLICT` audit entries on every 31s poll while an unresolved conflict persists.

### Added
- **Election Local Readiness Gate (`backend/core/ha_election.py`, `backend/core/ha_manager.py`)**: Blocked `cluster_election` candidacy (`HA_ELECTION_CANDIDACY_BLOCKED`) and surfaced `readiness_blocked_reason` when linked `master_only` services are in `sync_error` or require an HA Forge build that is missing/`not_ready`, while keeping the node voting for healthy peers; passed `candidate_name` / `node_name` in election RPC payloads so witnesses display human aliases.
- **Witness Availability Audit Transitions (`backend/core/peer_manager.py`)**: Recorded `HA_WITNESS_OFFLINE` and `HA_WITNESS_ONLINE` in `AuditLog` (`channel="system"`) strictly on `voter_only` status transitions.

## [3.5.13] - 2026-12-23

### Added
- **DHCP-Resilient Quorator Witness Discovery & Encrypted Announce (`discovery_beacon.py`, `peer_manager.py`, `main.py`)**:
  - Extended `DiscoveryBeaconService` with an `on_quorator_beacon` callback for `app == "ffmpeg-gui-quorator"` UDP beacons on port `59990`, dispatching non-blockingly to `PeerManager.handle_quorator_beacon`.
  - Added public encrypted endpoint `POST /api/peer-federation/v1/witness-announce` (`PeerManager.handle_witness_announce`) for routed VLAN/VPN witness announcements using existing `X-Peer-Key-ID` + `PeerCrypto` AES-256-GCM credentials.
  - Enforced anti-spoofing verification via encrypted `PING` (`node_role == "voter_only"`, matching `ha_node_id`) before updating `PeerRemoteNode.base_url` and recording `HA_WITNESS_ENDPOINT_UPDATED` in `AuditLog` (`channel="system"`).
  - Allowed updating `base_url` via `PUT /api/peers/remote-nodes/{node_id}`.

## [3.5.12] - 2026-12-22

### Fixed
- **Forge Recipe Import Cross-Engine & Duplicate-Name Guard (`forgeImportHelpers.ts`, `useBuilds.ts`, `ForgeView.tsx`, `en`/`es`/`ca` locales)**: Inspected imported recipe JSON before calling `POST /builds/import` to warn and ask confirmation when the recipe belongs to a different engine than the active tab or collides with an existing profile name (showing the predicted `-Imported-N` copy name), automatically switched to the imported recipe's engine tab on success, and reset the hidden file input inside `finally`/`onerror` so failed imports can be retried cleanly.

## [3.5.11] - 2026-12-22

### Added
- **GPU-Aware Forge Dependency Checks & 3-Distro Package Mapping (`backend/core/build_manager.py`, `frontend/src/utils/forgeDepsHelpers.ts`, `ForgeView.tsx`)**: Added `libva` (with header fallbacks for `libva`/`libdrm`), `libcuda1`, and `libnvidia-encode1` to Forge FFmpeg dependency checks alongside `host_gpu` (`nvidia`/`vaapi`) flags, extracted symmetric `debian`/`fedora`/`arch` package mappings with package-token deduplication (including `libva-utils`, `xorg-x11-drv-nvidia-cuda-libs`, and `nvidia-utils`), and automatically excluded irrelevant GPU deps with translated exclusion notes on single-GPU or CPU-only hosts.
- **Explicit NVIDIA Hardware vs Runtime Library Capability Flags (`backend/main.py`, `BuildFormModal.tsx`, `en`/`es`/`ca` locales)**: Exposed `nvenc.hardware_detected`, `libcuda_available`, and `libnvenc_available` from `/system/capabilities` and added `forge.hostNvencRuntimeMissing` so `BuildFormModal` clearly distinguishes between a missing GPU and a detected NVIDIA GPU lacking `libcuda1`/`libnvidia-encode1`.

## [3.5.10] - 2026-12-22

### Fixed
- **Intensity Pro Spurious SDI Duplex Selector (`decklink-ctl/main.cpp`, `decklinkCapabilities.ts`, `DecklinkSettingsCard.tsx`)**: Fixed `supportsFullDuplex` in `decklink-ctl v1.1.1` to report `true` only when hardware duplex is `bmdDuplexFull` (or a profile in `IDeckLinkProfileManager` supports full duplex), and extracted pure capability helpers in `decklinkCapabilities.ts` so single-channel cards without profiles (such as Intensity Pro and DeckLink Mini Recorder) never display the Duo 2 / Quad 2 SDI Duplex dropdown or submit `payload.duplex`.

### Added
- **DesktopVideoUpdateTool & Unenumerated Kernel Node Detection (`backend/core/decklink_manager.py`, `DecklinkSettingsCard.tsx`, `en`/`es`/`ca` locales)**: Extended `get_firmware_status()` to also query `DesktopVideoUpdateTool -l` (detecting `out of date` / `needs update` / `please_update` states), added `list_kernel_device_nodes()` to enumerate `/dev/blackmagic/io*` and `dv*` nodes, and surfaced a translated warning banner in *Hardware & I/O* (setting `system_status` to `WARNING`) whenever kernel nodes outnumber SDK-enumerated sub-devices (typical of a `BlackmagicIO` firmware version mismatch).

## [3.5.9] - 2026-12-22

### Fixed
- **CloudHub Enrollment on Pristine Installations (`backend/core/cloud_tunnel_client.py`)**: Removed the uncommitted `session.add`/`flush()` before the HTTP call in `CloudTunnelClient.enroll()` (reading `node_name`, `logo_path`, and `logo_text` safely when `system_settings` is empty) and ensured a `SystemSettings` row is created before saving CloudHub credentials so one-time enrollment tokens are never wasted on an `AttributeError`.

## [3.5.8] - 2026-12-21

### Fixed
- **Service Creation `UnboundLocalError` for Non-FFmpeg Services (`backend/main.py`)**: Initialized `fb_cfg = proc_cfg.get("fallback_input")` unconditionally in `create_process` before the `if svc_type == "ffmpeg_stream":` branch so creating `mediamtx_hub`, `icecast_server`, `pipewire_hub`, `kiosk_browser`, or `desktop` services succeeds cleanly.

## [3.5.7] - 2026-12-21

### Fixed
- **FFmpeg Binary Resolution for DeckLink Discovery (`backend/main.py`)**: Filtered `get_effective_ffmpeg_path()` strictly to `software_type == 'ffmpeg'` (preventing default `decklink_tools`, `pipewire`, or `icecast2` builds from shadowing FFmpeg and falling back to a non-DeckLink system binary) and added `require_feature='decklink'` preference so multi-build Forge hosts probe with a DeckLink-enabled FFmpeg binary.
- **Playback-Only DeckLink Discovery & Format Listing (`backend/main.py`, `DestinationPanel.tsx`)**: Added `decklink-ctl` fallback population in `GET /decklink/devices` when FFmpeg returns no entries for a direction, added `direction=output` (`nullsrc` output probe with automatic opposite-direction fallback) to `GET /decklink/formats`, and passed `direction=output` from `DestinationPanel.tsx`.
- **Simplex & Fixed-Port Hardware UI (`DecklinkSettingsCard.tsx`, `en`/`es`/`ca` locales)**: Displayed dedicated `simplex` subtitles instead of falling through to `Inactive mode`, replaced the empty `Configure Port` button/modal on non-configurable single-channel cards (such as DeckLink Mini Monitor) with a translated `Fixed Hardware Port` badge and informational hint.

## [3.5.6] - 2026-12-21

### Fixed
- **Timeout-Bounded Storage Probes & Circuit Breaker (`backend/core/storage_probe.py`)**: Added a centralized per-path storage probe with configurable timeout (`1.5s–2.0s`), at most one daemon worker thread per hung path, short warm cache, and automatic recovery once a mount responds again. Prevents offline or `hard` NFS/NAS mounts from stalling the asyncio event loop, CloudHub tunnel, scheduler, or thread pools.
- **Event Loop & Startup Isolation (`backend/main.py`, `backend/core/ha_parity.py`, `backend/api/media_routes.py`, `backend/core/media_manager.py`, `backend/core/task_manager.py`, `backend/core/lcd/manager.py`)**: Migrated telemetry storage polling to concurrent `probe_storage_async`, started `CloudTunnelClient` before backgrounding startup media folder provisioning, skipped `os.path.realpath` when a path circuit is open in `detect_mount_fs_type`, returned clean `storage_unresponsive` warnings / HTTP `503` on hung media storage operations, and routed `get_disk_stats`, `get_storages`, `list_media_storages`, cleanup quota checks, and LCD storage alerts through `probe_storage_sync`.

## [3.5.5] - 2026-12-18

### Fixed
- **CloudHub Stale Settings Overwrite (`SettingsView.tsx`, `settingsPayloadHelpers.ts`)**: Stripped `cloudhub_enabled`, `cloudhub_url`, `cloudhub_node_id`, `cloudhub_sso_enabled`, `cloudhub_org_name`, `cloudhub_group_name`, and `cloudhub_tunnel_secret` from general `SettingsView` save payloads so saving unrelated settings never overwrites active CloudHub tunnel enrollment/configuration with stale auth-context values.
- **CloudHub Tunnel Event-Loop Dispatch (`backend/main.py`, `backend/core/cloud_tunnel_client.py`)**: Guarded `CloudTunnelClient.start()`/`stop()` dispatch inside sync `update_settings` strictly behind `settings_in.cloudhub_enabled is not None` and scheduled transitions onto the main FastAPI event loop via `asyncio.run_coroutine_threadsafe` instead of calling `asyncio.create_task()` in an AnyIO worker thread (preventing `RuntimeError: no running event loop`).

## [3.5.4] - 2026-12-17

### Changed
- **HA Triggers Live Refresh (`HaTriggersCard.tsx`)**: Added silent 5-second background polling while mounted (and paused on hidden tabs) plus delayed post-action re-polls (`+2.5s`, `+6s`) after `Step-down` and manual signals so cluster leadership transitions appear automatically without manual F5 reloads.

## [3.5.3] - 2026-12-17

### Fixed
- **Cluster Election Split-Vote Livelock & Self-Lease Cleanup (`HAElectionCoordinator`)**: Released speculative local self-leases (and remote peer leases) immediately whenever a `cluster_election` round fails to reach strict majority quorum, preventing mutual `1/2` stalls on 2-node clusters. Added deterministic rank-aware split-vote backoff (`split_backoff_until_mono`) for lower-ranked standby contenders and prevented failed candidate rounds from reporting `self` as `leader_node_id`.

## [3.5.2] - 2026-12-17

### Fixed
- **Numeric `ha_weight` SSOT Helper (`get_local_ha_weight`)**: Added `get_local_ha_weight(db)` in `backend/core/ha_replication.py` and updated `HAManager.poll_once()`, `PeerManager` (`PING` RPC), and `GET /api/ha/election/status` to read the clamped integer `SystemSettings.ha_weight` instead of unpacking `get_local_ha_node_info(db)` (which returns `(ha_node_id, node_name)` and caused `int(node_name)` `ValueError` failures in HA-3A election rounds).
- **Election Quorum Metadata Initialization (`HAElectionCoordinator.evaluate_trigger_election`)**: Populated `voters_total`, `quorum_required`, and `quorum_warning` (`EVEN_QUORUM_NO_FAULT_TOLERANCE` / `SOLO_ELECTION_NODE`) inside `ElectionRuntimeState` immediately after `compute_quorum_meta`, and hardened `local_weight` parsing with fallback to `100`.

## [3.5.1] - 2026-12-17

### Fixed
- **HA CLI `election` Subcommand (`bin/ffmpeg-gui-ha`)**: Replaced leftover `_api_request` references inside `_cmd_election` with `resolve_base_url` + `resolve_gui_token` + `http_request_json` (resolving `NameError` on `./bin/ffmpeg-gui-ha election status` and `step-down`).
- **Localized Quorum Warning Badges (`HaTriggersCard.tsx`, `HaStatusCard.tsx`, `en`/`es`/`ca`)**: Rendered human-friendly translated warning badges/tooltips (`Quórum par — sin tolerancia a fallos` / `Nodo único — sin quórum`) instead of raw `EVEN_QUORUM_NO_FAULT_TOLERANCE` / `SOLO_ELECTION_NODE` enum identifiers.

## [3.5.0] - 2026-12-17

### Added
- **High Availability Phase HA-3A — Internal Cluster Election (`cluster_election`) & `voter_only` Role (DB Schema `2.14.0`)**:
  - **DB Schema `2.13.0 → 2.14.0` (`models.py`, `db.py`)**: Added `election_heartbeat_interval_seconds`, `election_lease_ttl_seconds`, `election_preempt`, and `election_peer_ids` to `HATrigger`, plus `node_role` (`'member' | 'voter_only'`) to `PeerRemoteNode` and `PeerInboundKey`.
  - **Distributed Consensus Engine (`ha_election.py`, `ha_manager.py`, `peer_manager.py`)**: Added `cluster_election` trigger type with encrypted P2P RPCs (`PING` v2, `HA_ELECTION_VOTE`, `HA_ELECTION_STEPDOWN`, `HA_ELECTION_STATUS`), monotonic-clock exclusive voter leases in RAM, strict majority quorum `⌊N / 2⌋ + 1` with `EVEN_QUORUM_NO_FAULT_TOLERANCE` / `SOLO_ELECTION_NODE` topology alerts, cold-start deterministic `(ha_weight, ha_node_id)` tie-breaker yield, sticky *non-preemptive* default leadership (`election_preempt=False`), automatic self-fencing on quorum loss (`demote_grace < lease_ttl`), and clean manual/preempt step-down ordering (`master_only` services stopped before witness leases are released).
  - **Strict `voter_only` Witness Isolation (`peer_crypto.py`, `peer_manager.py`, `ha_parity.py`, `ha_manager.py`, `main.py`)**: Extended Join Tokens (`FGPEER-...`) with optional `"role": "voter_only"`, restricted `voter_only` inbound keys to election/ping RPCs only, and excluded witness nodes from `HA_SYNC_*`, `HA_BUILD_*`, `HA_STORAGE_CANARY_VERIFY`, `HA_SSL_SYNC`, edit locks, and cluster parity alerts.
  - **REST API, CLI & UI (`main.py`, `authz.py`, `bin/ffmpeg-gui-ha`, `HaTriggersCard.tsx`, `RemotePeersCard.tsx`, `InboundKeysCard.tsx`, `HaStatusCard.tsx`, `haHelpers.ts`, `en`/`es`/`ca`)**: Added `POST /api/ha/triggers/{key}/step-down`, `GET /api/ha/election/status`, `./bin/ffmpeg-gui-ha election status|step-down`, `cluster_election` trigger configuration & `Step-down` button, `VOTER ONLY` role selector/badges, and quorum summaries in the dashboard.

## [3.4.4] - 2026-12-17

### Changed
- **Compact `RemotePeersCard` Table (`RemotePeersCard.tsx`, `en`/`es`/`ca`)**:
  - Refactored Linked Remote Peers from tall stacked per-node blocks into a compact 6-column table (`Peer / Endpoint`, `Status`, `HA Consent & SSL`, `Services`, `Last Seen`, `Actions`) mirroring `InboundKeysCard` inside `Settings → Cluster & Peers`.
  - Moved the dynamic discovered-services catalog pills, advanced `ha_group`/`ha_weight` inputs, and full `last_error` details into a collapsible per-peer sub-row toggled cleanly from the `Services` pill.

## [3.4.3] - 2026-12-17

### Changed
- **Unified `Settings → Cluster & Peers` Tab (`SettingsView.tsx`, `HaTriggersCard.tsx`, `en`/`es`/`ca`)**:
  - Consolidated `KernelAdvisorBanner`, `HaTriggersCard` (node `ha_weight`, UUID, triggers CRUD & Keepalived template generator), `RemotePeersCard`, `InboundKeysCard` (admin-gated), and the ACME `ha_ssl_trigger_key` cluster ownership selector into a dedicated **Cluster & Peers** tab.
  - Removed fragmented peer/HA cards from the **Network** and **Security** tabs while leaving core SSL certificate upload/ACME renewal in **Security** and `HA Shared` / Canary Probe controls in **Storage**.
- **Action-Aligned HA Shield Polarity (`ServiceHaBadge.tsx`, `en`/`es`/`ca`)**:
  - Aligned `ServiceHaArmButton` icon, color, and pill labels with `Play`/`Stop` action semantics: red slashed `ShieldOffIcon` (`Disarm HA`) when currently armed, and emerald `ShieldIcon` (`Arm HA`) when currently disarmed.

### Fixed
- **Mandatory Cluster Disarm Confirmation on Standby Nodes (`ServiceHaBadge.tsx`, `en`/`es`/`ca`)**:
  - Clicking **Disarm** on any HA-enabled service now always displays a `window.confirm` warning dialog even when the local node is `STANDBY` (`status !== 'running'`), explicitly alerting the operator that disarming is cluster-wide and will immediately stop the live service on the `ACTIVE` node.

## [3.4.2] - 2026-12-17

### Changed
- **Unified HA Service Controls & Native Rolling Reload/Restart Integration (`ServiceHaBadge.tsx`, `ServiceLifecycleButtons.tsx`, `useProcesses.ts`, all service cards & preview modals, `Icons.tsx`, `en`/`es`/`ca`)**:
  - Replaced asymmetric `Play`/`Stop` vs `Arm`/`Disarm` buttons on HA-enabled services with a unified **HA Shield control** across all nodes (`ACTIVE` and `STANDBY`, running or stopped): emerald `ShieldIcon` when HA-armed (`ha_desired_running=True`, with live-stop confirmation when running on `ACTIVE`) and red slashed `ShieldOffIcon` when HA-disarmed (`ha_desired_running=False`).
  - Removed the clickable `Rolling Restart` badge action inside `ServiceHaBadge` so badges remain strictly informational (`PENDING RELOAD (N)` / `PENDING RESTART (N)`); wired the standard lateral `Reload` and `Restart` buttons in `useProcesses.ts` to execute `POST /api/ha/services/{id}/rolling-restart?mode=reload|restart` on HA services.
- **Backend Mode Selection & Start/Stop Runtime Symmetry (`main.py`, `peer_manager.py`)**:
  - Propagates `ha_desired_running` runtime updates via `HA_RUNTIME_STATE_SYNC` when calling `/processes/{id}/start` or `/processes/{id}/stop` on HA services, and supports explicit `mode=auto|reload|restart` on `POST /api/ha/services/{id}/rolling-restart`.

## [3.4.1] - 2026-12-17

### Fixed
- **HA Distributed Edit Lock `uuid` Import (`peer_manager.py`)**: Added missing `import uuid` in `PeerManager.acquire_ha_edit_lock` (which threw `NameError: name 'uuid' is not defined` when opening HA service edit modals) and hardened `HAEditLock` fallback import path, verified via end-to-end REST API lock acquire/renew/release tests (`test_10_lock_rest_endpoints_acquire_renew_release`).
- **HA Replication Audit Origin (`ha_replication.py`)**: Switched `HA_SERVICE_REPLICATED`, `HA_SERVICE_SYNC_CONFLICT`, `HA_SERVICE_CLUSTER_DELETED`, and `HA_RUNTIME_STATE_SYNCED` audit log entries from `channel="peer"` to `channel="system"` so `Logs & Activity` shows the `System` origin badge instead of falling back to `CLI`.

## [3.4.0] - 2026-12-16

### Added
- **High Availability Phase HA-2B — Distributed Service Replication, Edit Locks, Tombstones & Rolling Restart (`ha_replication.py`, DB Schema `2.13.0`)**:
  - **DB Schema `2.12.0 → 2.13.0` (`models.py`, `db.py`)**: Added `HAEditLock` (`ha_edit_locks`), `HADeletedTombstone` (`ha_deleted_tombstones`), and `Service` replication metadata (`ha_revision`, `ha_origin_node`, `ha_sync_state`, `ha_sync_error`, `ha_config_hash`) with idempotent backfill (`ha_revision = 1`) for existing HA services.
  - **Portable Service Serializer & Local Preflight (`ha_replication.py`)**: Serializes HA services node-agnostically by rewriting DB primary keys (`ffmpeg_build_id`, all 4 media slots `input_config`/`fallback_input`/`filter_config.overlays[]`/`output_config`, shared `log_storage_id`, and upstream provider service dependencies `provider_service_id`/`target_desktop_service_id`/`desktop_service_id`/`pipewire_service_id`/`backup_service_id`) into portable `ha_build_uuid`, `ha_storage_key` + relative paths, and `ha_<key>_uuid` references (`400 HA_PROVIDER_NOT_HA` if dependency is not HA-enabled). Computes canonical SHA-256 `ha_config_hash` and executes pre-flight checks for missing builds/storages, `PORT_COLLISION` against non-HA local listeners, and non-blocking `ALSA_NUMERIC_INDEX_WARNING` / `HW_MISMATCH_WARNING` / `BROADCAST_STD_MISMATCH_WARNING`.
  - **Distributed Cluster Edit Locks (`peer_manager.py`, `main.py`, `HaEditLockBanner.tsx`)**: Added TTL-backed (300s, 60s heartbeat) consensus locking across HA peers (`evaluate_lock_consensus`: 0-peer bypass, 2-node degraded mode with amber banner when peer is unreachable, and majority quorum for 3+ nodes). Editing HA services with peers enforces `423 HA_EDIT_LOCK_REQUIRED`/`HA_EDIT_LOCKED` on save, auto-pushes new revisions, and releases locks automatically.
  - **P2P Sync, Conflict Resolution & Tombstone Delete (`peer_manager.py`, `main.py`, `HaDeleteServiceModal.tsx`)**: Added consent-gated RPCs (`HA_LOCK_ACQUIRE`/`RENEW`/`RELEASE`, `HA_PREFLIGHT_CHECK`, `HA_SYNC_PUSH`, `HA_SYNC_PULL`, `HA_SERVICE_DELETE`, `HA_RUNTIME_STATE_SYNC`, `HA_SERVICE_RESTART`) and automatic catch-up reconciliation in `sync_remote_node()`. Direct deletion of HA services is guarded (`409 HA_DELETE_REQUIRES_SCOPE`); `HaDeleteServiceModal` offers **Detach Local HA** vs **Delete from Entire HA Cluster** (`?ha_cluster_delete=true` writing `HADeletedTombstone`). Split-brain collisions flag `sync_conflict` with resolution endpoint `POST /api/ha/services/{id}/resolve-conflict`.
  - **Zero-Revision Runtime Sync & Canary Rolling Restart (`peer_manager.py`, `ServiceHaBadge.tsx`, `bin/ffmpeg-gui-ha`)**: Synchronizes `ha_desired_running` (`ha-arm`), `notification_mute_mode`/`until`, and manual ZMQ fallback toggles (`manual_fallback_active`) live without bumping `ha_revision`. Added `POST /api/ha/services/{id}/rolling-restart` restarting `STANDBY` peers first and aborting before touching `ACTIVE` if any standby fails health check (`ABORTED_CANARY_FAILED`), plus CLI subcommands `services`, `sync-services`, and `rolling-restart <id>`.

## [3.3.4] - 2026-12-16

### Changed
- **HA Form Mutual-Exclusion UX (`LifecycleFormSection.tsx`, `ServiceHaSection.tsx`, all 6 service config forms, `en`/`es`/`ca`)**:
  - Updated `ha.form.criticalForHealth` wording to `"Enable external health checking on this service (VRRP integrations, etc.)"` across English, Spanish, and Catalan.
  - Removed the redundant two-bullet warning box inside `ServiceHaSection` and instead disabled/greyed out mutually exclusive controls directly in their own sections: `allow_peer_lease` shows a `Disabled by HA` badge in Icecast/MediaMTX forms when HA is enabled, and `Auto-start on Boot` is disabled/greyed out with a `Managed by HA` badge across all 6 forms when HA policy is `master_only` (while keeping `Startup Order` and `Startup Delay` editable for failover ordering).
- **Boot Startup Alignment for `master_only` HA Services (`main.py::auto_start_services`)**: Armed `master_only` HA services (`ha_desired_running=True`) no longer depend on `auto_start=True` to launch on boot when the cluster trigger is `ACTIVE`, making HA persistence across reboots identical to live failover behavior.

## [3.3.3] - 2026-12-16

### Fixed
- **Structured API Error Alerts (`haHelpers.ts`, `AuthenticatedDashboard.tsx`, `useProcesses.ts`, `useBuilds.ts`)**: Hardened `formatApiErrorDetail()` (supporting `{ code, message }` objects, FastAPI 422 validation arrays, and JSON fallback) and replaced raw `errData.detail` alert interpolations so HA validation errors render readable messages (e.g. `[HA_BUILD_NOT_HA] ...`) instead of `[object Object]`.

## [3.3.2] - 2026-12-16

### Fixed
- **Inbound HA Build Sync on Migrated SQLite DBs (`ha_parity.py`, `peer_manager.py`)**: Set non-null `install_path` (computed via `build_manager.get_install_path()`) when inserting incoming `HA_BUILD_SYNC` / `HA_BUILD_PULL` profiles, resolving `IntegrityError: NOT NULL constraint failed: software_builds.install_path` on migrated nodes; added safe `db_session.rollback()` around `_reconcile_ha_builds_on_peer_sync()` so transient sync errors cannot poison the Peer Federation polling session, and included legacy `source_type IS NULL` rows in `push_ha_builds_to_peers()`.
- **Forge `SYNC HA RECIPES` Feedback Banner (`ForgeView.tsx`, `en`/`es`/`ca`)**: Displayed inline summary (`pushed`, `unchanged`, `conflicts`, `failed`, and first peer error/conflict detail) after manually triggering HA recipe sync.

## [3.3.1] - 2026-12-16

### Fixed
- **Shared Storage Canary UI Feedback (`haHelpers.ts`, `SettingsView.tsx`)**: Normalized per-peer Canary Probe chips (`normalizeHaVerifyPeerEntry`) to read the backend's `result`, `error`, and `reason` fields (instead of missing `status`/`detail` keys), displayed descriptive error reasons inline (such as `HTTP 403` missing inbound HA consent), and surfaced `no_peers` guidance messages when zero HA peers are enabled.

## [3.3.0] - 2026-12-16

### Added
- **High Availability Phase HA-2A — Forge HA Profiles, Shared Media Storages & Cluster Parity (`ha_parity.py`, DB Schema `2.12.0`)**:
  - **Forge HA Profiles (`SoftwareBuild`)**: Added `ha_enabled`, `ha_build_uuid`, `ha_revision`, `ha_sync_state` (`synced` | `not_ready` | `build_drift` | `sync_conflict`), and `ha_sync_error` with idempotent DB schema migration `2.11.0 → 2.12.0`. Unmanaged `installed` (`System $PATH`) builds are blocked (`400 HA_BUILD_UNMANAGED_FORBIDDEN`), and builds actively bound by HA services cannot be unmarked (`409 HA_BUILD_IN_USE`).
  - **Portable Recipe P2P Sync (`peer_manager.py`, `forge_executor.py`)**: Added consent-gated encrypted RPCs (`HA_BUILD_SYNC`, `HA_BUILD_PULL`) syncing canonical `build_recipe_snapshot()` metadata and logical `InstalledSdk` requirements without transmitting binaries or overwriting non-HA local profiles (`SYNC_CONFLICT`). Reconnecting peers automatically pull missing or newer HA recipes inside `sync_remote_node()`, while local compiles stay manual (`not_ready` until compiled, `synced` once compiled).
  - **Shared Media Storage & Multi-Peer Canary Probe (`Storage`, `media_manager.py`)**: Added `is_ha_shared`, `ha_storage_key`, `ha_storage_fs_type` (`/proc/mounts` detection), `ha_storage_verified_at`, `ha_storage_verify_status`, and `ha_storage_verify_detail`. Added `POST /api/ha/storages/{id}/verify-shared` which writes an ephemeral hidden probe (`.ffmpeg_gui_ha_probe_<id>.tmp`), fans out `HA_STORAGE_CANARY_VERIFY` concurrently across all consented HA peers (`N >= 2`), always deletes probes in `finally:`, and sweeps orphaned probe files older than 5 minutes during `rescan_storage()`.
  - **Strict Service HA Validators (`main.py`, `ha_parity.py`)**: Services with `ha_enabled=True` require an explicit HA-enabled `ready` (or `build_drift`) `SoftwareBuild` (`desktop` exempt) and enforce that all media references (`input_config`, `fallback_input`, `filter_config.overlays[]`, `output_config` `file`/`hls`) reside on an HA-shared `media` storage.
  - **Cluster Parity Telemetry, REST APIs & CLI (`GET /api/ha/parity`, `POST /api/ha/builds/*`, `bin/ffmpeg-gui-ha`)**: Added non-blocking cluster parity checks (`SMTP_PARITY_WARNING`, `BROADCAST_STD_MISMATCH_WARNING`, `HA_BUILD_DRIFT`, `HA_BUILD_NOT_READY`, `HA_BUILD_MISSING_ON_PEER`, `HA_STORAGE_UNVERIFIED`, `HA_STORAGE_MISSING_ON_PEER`) via encrypted `HA_PARITY_SNAPSHOT` piggybacked onto peer discovery, RBAC rules in `authz.py`, and stdlib CLI subcommands (`builds`, `verify-storage <key>`, `parity`).
- **HA-2A Frontend Controls & Synchronized i18n (`BuildProfileCard`, `ForgeView`, `SettingsView`, `ServiceHaSection`, `HaStatusCard`, `en`/`es`/`ca`)**: Added Forge HA profile toggle/sync-state badges and manual `SYNC HA RECIPES` trigger, Storage HA shared controls with `/proc/mounts` FS indicator and per-peer Canary verification breakdown, `[HA]` markers across all build dropdowns with inline guidance inside `ServiceHaSection`, and non-blocking Cluster Parity warning alerts inside Dashboard `HaStatusCard`.

### Fixed
- **SQLAlchemy Session Refresh in `create_storage` (`main.py`)**: Added `db.refresh(db_storage)` after `ensure_storage_system_folders()` commits in `POST /settings/storages` so newly created media storages serialize all fields cleanly instead of returning an expired ORM object.

## [3.2.4] - 2026-12-15

### Fixed
- **Stale `ha_trigger_key` Cleanup on HA Disable & Trigger Delete (`main.py`, `ServiceHaSection`)**: Normalized `ha_trigger_key` to `None` (and `ha_critical_for_health` to `False`) whenever `ha_enabled=False`, updated `update_process()` and `update_service()` to honor explicit `null` payloads, filtered `DELETE /api/ha/triggers/{key}` strictly on `ha_enabled == True` while scrubbing legacy stale rows, and updated `ServiceHaSection` so toggling HA off clears `ha_trigger_key` and disables the empty placeholder option once triggers exist.

## [3.2.3] - 2026-12-15

### Changed
- **Symmetric HA Arm/Disarm Control (`ServiceHaBadge`, service cards, preview modals)**: Exported `useIsHaStandbyBlocked()` and split `ServiceHaArmButton` into `variant="icon"` (exact `w-9 h-9` square button) and `variant="pill"`. For stopped `master_only` HA services while the trigger is `STANDBY`, the blocked `Play` / `Start Service` control is now replaced in-place by the Arm/Disarm toggle across `ServiceLifecycleButtons`, `FfmpegServiceCard`, `KioskServiceCard`, `UnifiedServiceCard`, and all six preview modals (`FfmpegPreviewModal`, `IcecastPreviewModal`, `MediaMtxPreviewModal`, `DesktopPreviewModal`, `KioskPreviewModal`, `PipeWirePreviewModal`), preserving card action symmetry and preventing futile `409 HA_STANDBY_BLOCKED` start clicks.

## [3.2.2] - 2026-12-15

### Added
- **Dashboard `HA STATUS` Card (`HaStatusCard.tsx`, `DashboardView.tsx`)**: Added an independent real-time HA status card (visible when one or more HA triggers are configured, fed via SSE `ha_triggers` + initial `/api/ha/status`) showing cluster summary state, local node weight, per-trigger FSM state (`ACTIVE`/`STANDBY`/`PROMOTING`/`DEMOTING`), bound service count, flapping indicators, and `Kernel Advisor` warnings.
- **Backend STANDBY SSL Guards (`main.py`)**: Enforced `409 HA_STANDBY_BLOCKED` on both `POST /api/settings/ssl/renew` and `POST /api/ha/ssl/sync-now` when the node is `STANDBY` for its configured `ha_ssl_trigger_key`.

### Changed
- **Unified Settings Save & Relocated HA SSL Controls (`SettingsView.tsx`, `HaTriggersCard.tsx`, `en`/`es`/`ca`)**: Lifted `ha_weight` and `ha_ssl_trigger_key` into `SettingsView` global dirty tracking (`Save Changes`), removed the standalone `Save HA Node` and SSL controls from `Settings -> Network -> HaTriggersCard`, and placed HA SSL coordination (`HA Renewal Owner Trigger` and `Sync SSL to HA Peers` with STANDBY lockouts) strictly inside `Settings -> Security -> SSL / TLS`.

## [3.2.1] - 2026-12-15

### Changed
- **HA SSL Owner Selector UX Clarity (`HaTriggersCard`, `en`/`es`/`ca`)**: Reworded `ha.ssl.standaloneOption` from the misleading `"Standalone (local ACME always runs)"` to `"None — follow local SSL settings"`, added `ha.ssl.ownerTriggerHint` clarifying that the selector only coordinates Let's Encrypt (ACME) renewals when ACME is active, and disabled the **Sync SSL Now** button with tooltip feedback when `ssl_mode` is `disabled`.

### Fixed
- **RFC 5737 / RFC 2606 Sanitization (`HaTriggersCard`, `INSTALL.md`, unit tests)**: Replaced real network IP addresses, hostnames, VLAN interface names, and deployment trigger keys in UI placeholders, installation documentation examples, and HA/Icecast/filter test fixtures with RFC 5737 / RFC 2606 documentation addresses (`192.0.2.x`, `198.51.100.x`, `203.0.113.x`, `stream.example.com`).

## [3.2.0] - 2026-12-15

### Added
- **High Availability Phase HA-1 — Cluster Triggers & Anti-Flapping FSM (`ha_manager.py`, DB Schema `2.11.0`)**: Added `HATrigger` (`ip_presence` local VIP interface polling and `external_signal` keepalived/API hook triggers), asymmetric anti-flapping state machine (`STANDBY` / `PROMOTING` / `ACTIVE` / `DEMOTING` with `hold_off_seconds`, zero-delay or minimal `demote_grace_seconds`, and sliding-window dampening when `flap_threshold` is exceeded within `flap_window_seconds`), passive unauthenticated `GET /api/ha/health/{trigger_key}` returning HTTP `503` only upon terminal crash/exhaustion of `ha_critical_for_health` armed services (immune to transient Watchdog retries, `STANDBY` stops, and Signal Watchdog / ZMQ fallbacks), `net.ipv4.ip_nonlocal_bind` Kernel Advisor, and read-only `keepalived.conf` snippet generator.
- **HA Lifecycle Policies (`master_only` vs `always_on`)**: Services bound to an HA trigger enforce `master_only` (auto-start on boot/schedules/dependencies only when `ACTIVE`, start blocked with `409 HA_STANDBY_BLOCKED` on `STANDBY`, `Arm`/`Disarm` toggle via `ha_desired_running`, automatic NAS storage `rescan_storage()` before `file` output failover start, enforced blocking of `always_on` for `file` outputs, and automatic `allow_peer_lease=False` lock) or `always_on` (hot-standby with Signal Watchdog email alerts suppressed on `STANDBY` nodes).
- **Encrypted `ACTIVE -> STANDBY` SSL Certificate Auto-Distribution (`cert_manager.py`, `peer_manager.py`, `task_manager.py`)**: Extended `validate_keypair()` to support both RSA and ECDSA certificates (`openssl x509 -pubkey` / `pkey -pubout`), SHA-256 fingerprint tracking, `acme_replica` storage mode, clean STANDBY skip of `system://ssl_renew` based on `ha_ssl_trigger_key`, encrypted P2P RPCs (`HA_SSL_SYNC`, `HA_SSL_STATUS`, `HA_SSL_PULL`) gated by bidirectional `allow_ha_replication` and `ha_ssl_sync_enabled` consent, selective `reload_ssl_services()` without waking stopped `master_only` services, and automatic reconnect catch-up inside `sync_remote_node()`.
- **HA REST API, RBAC & Stdlib CLI (`main.py`, `authz.py`, `bin/ffmpeg-gui-ha`)**: Added `/api/ha/triggers*`, `/api/ha/triggers/{key}/signal`, `/api/ha/triggers/{key}/keepalived-template`, `/api/ha/kernel-advisor`, `/api/ha/status`, `/api/ha/ssl/sync-now`, `/api/ha/health/{trigger_key}`, and `/api/processes/{id}/ha-arm`, scoped RBAC rules in `authz.py`, and pure-stdlib CLI `./bin/ffmpeg-gui-ha` (`status`, `trigger`, `health`).
- **HA Frontend Controls & Multi-Theme UI (`SettingsView`, `ServiceHaSection`, `ServiceHaBadge`, `en`/`es`/`ca`)**: Added Kernel Advisor banner, Keepalived snippet modal, HA trigger CRUD & SSL ownership controls in Network settings, peer HA consent toggles in `RemotePeersCard` and `InboundKeysCard`, reusable `ServiceHaSection` across all 6 service configuration forms, `ServiceHaBadge` + `Arm`/`Disarm` actions across service cards and preview modals, and synchronized translations across `en.json`, `es.json`, and `ca.json`.

### Changed
- **SSL Cascade Reload (`process_manager.py`)**: Updated `reload_ssl_services()` to inspect Icecast multi-socket `listen_sockets` TLS flags via `get_effective_icecast_sockets()` and skip any `master_only` service on `STANDBY`.
- **Database Schema Version (`2.11.0`)**: Added `ha_triggers` table and HA metadata columns across `services`, `peer_inbound_keys`, `peer_remote_nodes`, and `system_settings` via idempotent migrations.

## [3.1.5] - 2026-12-14

### Fixed
- **Phantom `/stream` Icecast2 Mountpoint Elimination (`icecast_telemetry.py`, `icecastHelpers.ts`, `IcecastPreviewModal`)**: Filtered out Icecast 2.5 dummy/empty source placeholders (such as `{"dummy": null}` when 0 streams are live) in `fetch_icecast_telemetry()` and replaced the fallback `'/stream'` mountpoint synthesis in `IcecastPreviewModal` with explicit `extractIcecastSourceMountName()` parsing so unconfigured phantom `/stream` mounts no longer appear.

## [3.1.4] - 2026-12-14

### Fixed
- **Icecast 2.5 `<relay>` XML Tag Placement (`process_manager.py`, `icecast_xml_importer.py`)**: Nested `<relay-shoutcast-metadata>` inside `<upstream type="normal">` and omitted the legacy KH `<retry-delay>` tag from `<relay>` blocks when generating configs for Icecast $\ge 2.5$ (preventing `WARN CONFIG/__found_bad_tag` and `EROR CONFIG/__found_bad_tag` on Icecast 2.5), and updated `parse_icecast_xml()` to read `<upstream><relay-shoutcast-metadata>` cleanly while preserving Icecast 2.4/KH `<relay>` tags verbatim.

## [3.1.3] - 2026-12-14

### Fixed
- **Daemon Live Log Replay & Header Duplication on Restart (`process_manager.py`)**: Tracked `tail_start_offset` right after writing the launch/restart header in `start_process()` and passed it into `_file_log_tailer(..., start_offset=...)`, so daemon restarts (`icecast_server`, `mediamtx_hub`, `pipewire_hub`, `desktop`, `kiosk_browser`) no longer re-read historical log entries or duplicate restart banners from byte `0` into the live console.

## [3.1.2] - 2026-12-14

### Fixed
- **Icecast2 Preview & Web Admin Reverse Proxy Routing (`IcecastPreviewModal`, `main.py`)**: Always routes the preview iframe (`status.xsl`), Status/Web Admin links (`/admin/stats.xsl`), and embedded stream player through `/api/processes/{id}/icecast-proxy/...` instead of direct connections to the GUI management IP, fixing broken previews on multi-socket/VIP-bound Icecast instances and removing embedded credentials from direct browser URLs. Strips internal `_preview_t` cache-buster query parameters before forwarding to upstream Icecast, and improves `externalHost` resolution for copyable external stream URLs using `hostname` or non-loopback VIP socket bindings.
- **Icecast 2.5+ Mount & Root Alias Compatibility (`process_manager.py`, `icecast_xml_importer.py`)**: Emits version-appropriate `<fallback-override>` values (`all`/`none` for Icecast >= 2.5 vs `1`/`0` for < 2.5), parses `all`/`mount`/`none` in XML imports, and omits orphan `<fallback-override>`/`<fallback-when-full>` tags when no `<fallback-mount>` is configured, eliminating Icecast 2.5 startup `WARN CONFIG` warnings. Validates `<alias source="/" dest="..."/>` against the active build's `webroot`, automatically remapping missing targets (such as `/index.html` imported from Debian 2.4 XMLs on Icecast 2.5 source builds) to `/status.xsl` while preserving `/index.html` when present.

## [3.1.1] - 2026-12-14

### Fixed
- **Isolated Node.js 22 LTS Bootstrap for Older Distros (`scripts/ensure_node.sh`, `install.sh`, `update.sh`)**: Automatically provisions an isolated Node.js 22 LTS runtime inside `$PROJ_DIR/.node/` when the host Node.js binary is missing or older than `20.19` / `22.13` (e.g. Debian 12 Bookworm with Node 18.20.4), preventing `vite build` failures without modifying host `apt`/`dnf` repositories. Ensures `npm ci` rebuilds `node_modules` cleanly upon Node upgrades.
- **Documentation (`INSTALL.md`)**: Updated documented Node.js requirement to `20.19+` / `22.13+` noting automatic isolated provisioning.

## [3.1.0] - 2026-12-14

### Added
- **Icecast2 `icecast.xml` Importer (`POST /api/icecast/parse-xml`, `IcecastXmlImportModal`)**: Upload or paste existing `icecast.xml` configurations to populate listen sockets, mounts, Icecast 2.4/2.5/Shoutcast DNAS relays, `<http-headers>`, limits, and credentials into the Icecast form with compatibility warnings for YP `<directory>` and unsupported directives.
- **Icecast2 Multi-Socket Listening (`listen_sockets`)**: Support multiple `<listen-socket>` bindings across distinct IPs (including HTTP + SSL on the same port across separate loopback/LAN/public VIP addresses and multiple SSL ports) across `ProcessManager`, `port_validator`, `network_inspector`, `peer_manager`, `IcecastConfigForm`, `IcecastServiceCard`, and `IcecastPreviewModal`.
- **Broadcast Icecast HTTP Headers, Privacy & Relay Parity**: Added global `<http-headers>` (with 1-click Broadcast CORS Preset), `<fileserve>`, root `<alias source="/" dest="..."/>`, optional `<directory>` listing flag (off by default), per-mount `<public>`, `<fallback-when-full>`, `<intro>`, configurable `<relay-shoutcast-metadata>` (`0`/`1`), `<retry-delay>`, and strict UTF-8 XML escaping/writing.

### Changed
- **Icecast Telemetry & Proxy Target Resolution (`icecast_helpers.get_icecast_telemetry_target`)**: Automatically selects the best local HTTP loopback/wildcard socket (falling back cleanly to specific IP or TLS) when polling `/admin/stats.xml` or proxying Web Admin/Status.
- **Reload vs Reboot Classification (`Service.pending_change_mode`)**: Added `http_headers`, `fileserve`, `root_alias`, `yp_directory_enabled`, and limits tuning to live-reloadable Icecast keys (`SIGHUP`), while keeping `listen_sockets` changes gated behind full restart.

### Fixed
- **Standby Non-Local VIP Bind Preservation (`network_inspector.resolve_bind_address`)**: When `net.ipv4.ip_nonlocal_bind = 1` is active on Linux, configured non-local IP literals (such as standby VRRP/Floating VIPs) are now preserved intact instead of falling back to `0.0.0.0`, preventing socket collisions on standby HA nodes.

## [3.0.0] - 2026-12-11

Milestone release consolidating all platform features, reliability improvements, and database migrations (`v2.8.0` -> `v2.10.0`) developed since `v2.79.1`. Detailed minor and patch notes remain preserved below.

### Release Highlights (since v2.79.1)
- **Media Manager & Continuous Recording**: Dedicated Media Library view (`Media`), chunked CloudHub-safe uploads, HTTP `Range` preview, persistent thumbnails, continuous segmented recording (wallclock alignment + FIFO `max_segments`), and scheduled `system://media_cleanup` retention tasks.
- **Seamless In-Process ZMQ Input Fallback & Signal Watchdog**: `libzmq`/`pyzmq`-backed `azmq` + `amix` / `zmq` + `streamselect` seamless hot-failover and recovery for continuous inputs, manual/auto preview input switching, signal health & flapping tracking, and Signal Watchdog CLI signature detection.
- **Generic Forge Recipe & Flag Drift Detection**: Unified SSOT configure flags (`+Flags`), `recipe_revision` tracking, automated `system://forge_build` nightly rebuild alignment, live Forge tab polling, and `nvcc` 16.0 CUDA probe hardening.
- **Dedicated Logs View, Event Audit & Local-Owner Daemon Log Viewer**: Top-level `Logs` view with 3-zone grouped sidebar, expanded zero-noise event audit (Watchdog/Signal/Fallback, task failures, Forge builds, local auth/daemon lifecycle), row-level CloudHub RBAC scoping, and strict local-owner-only raw Daemon Log inspection (`file` / in-memory ring buffer).
- **Broadcast Video Standard & Diagnostics**: Node-wide `50Hz` (PAL) / `60Hz` (NTSC) standard with default DeckLink presets (`Hi50`/`Hi59`), `25`/`50` fps Virtual Desktop presets, Firefox Kiosk cache hygiene, and Dashboard host clock/timezone telemetry.
- **Per-Service Email Mute & Timed Snooze**: Per-service SMTP alert silencing (`1h`, `4h`, `24h`, or indefinite) from service cards and preview modals without disabling Watchdogs, logs, or telemetry.
- **Services Search/Filter & Optimistic Concurrency**: Instant Services engine/protocol/text filtering, `config_revision` (`HTTP 409 Conflict`) concurrency guard on concurrent edits, and hardened remote peer lease cleanup & NDI output/scan behavior.
- **Public Documentation & Visual Refresh**: Updated `README.md`, `INSTALL.md`, and 7 refreshed/new screenshots in `docs/assets/`.

## [2.100.4] - 2026-12-11

### Changed
- **Uniform Startup Config Sanitization (`main.py`)**:
  - Removed the temporary `ndi` special case in `sanitize_database_processes()` so `last_started_config` always undergoes identical generic sanitization as active `config`.

## [2.100.3] - 2026-12-11

### Fixed
- **False `PENDING REBOOT` Indicators After Update/Startup Sanitization (`main.py`)**:
  - Updated `sanitize_database_processes()` so non-CLI-affecting config cleanup (e.g. stripping zombie `storage_id` / `hls_*` fields) is applied consistently to both live `config` and `last_started_config` snapshots, preventing false `PENDING REBOOT` alerts across running services after `update.sh` restarts while still preserving genuine restart flags for NDI processes that launched with zombie `storage_id`.

## [2.100.2] - 2026-12-11

### Fixed
- **Forge Live Status Polling (`useBuilds.ts`)**:
  - Triggered immediate `refreshBuilds()` and `refreshDiskInfo()` whenever opening the Forge tab (`activeView === 'tools'`), plus background polling (`10s` idle, `3s` while building) so scheduled `nightly-build` compilations immediately display their live `BUILDING` state and abort button without requiring a page reload.
- **NDI Output Name Clobbered by Zombie `storage_id` (`ffmpeg_builder.py`, `main.py`, `DestinationPanel.tsx`)**:
  - Restricted `storage_id` filesystem path resolution in `FFmpegBuilder._resolve_config_paths()` strictly to `file` and `hls` outputs so zombie `storage_id` metadata can never overwrite NDI output stream names (e.g. turning `"NIMES Archery stream1"` into `"/var/hls/"`).
  - Stripped stale `storage_id` and `hls_*` keys from non-file/non-HLS outputs in `sanitize_output_config_data()` (healing existing DB rows on startup/save) and stopped setting HLS `storage_id` defaults when switching destination type away from `hls` in `DestinationPanel`.
- **NDI Source Discovery Fallback & Wait Window (`main.py`, `InputSourcePanel.tsx`, `en/es/ca.json`)**:
  - Passed `-wait_sources 3` to `libndi_newtek` NDI discovery scans and added automatic fallback to a ready NDI-capable FFmpeg build when the selected/default FFmpeg build lacks `libndi_newtek`, surfacing actionable localized warnings (`fallback_ndi_build` / `no_ndi_build`) instead of silently returning zero sources.

## [2.100.1] - 2026-12-11

### Changed
- **Sidebar Visual Grouping & Compact Navigation (`Sidebar.tsx`)**:
  - Separated the Sidebar into three distinct visual zones (Brand/Node Identity header, scrollable primary navigation, and CloudHub session/Exit footer) using `var(--glass-border)` dividers.
  - Tightened vertical spacing (`gap-1.5`, `px-3 py-2.5`) across navigation buttons and unified active/hover styling with theme-safe CSS tokens across all 5 application themes.

## [2.100.0] - 2026-12-11

### Added
- **Dedicated Logs & Activity View, Expanded Zero-Noise Event Audit & Local-Owner Daemon Log Viewer (`daemon_log_reader.py`, `audit_logger.py`, `authz.py`, `process_manager.py`, `task_manager.py`, `forge_executor.py`, `main.py`, `LogsView.tsx`, `ActivityAuditPanel.tsx`, `DaemonLogPanel.tsx`, `logHelpers.ts`)**:
  - Promoted Operational & Event Audit from a Settings sub-tab into a dedicated top-level Sidebar navigation view (`Logs`), featuring CloudHub-inspired filter toolbars (Category, dynamic Action, Origin/Channel, Time Range presets, text search, auto-refresh, expandable semantic diff/details, and `audit.log` download for permitted roles).
  - Expanded zero-noise state-transition instrumentation in `audit_logs`:
    - Watchdog & Signal failover events (`SERVICE_CRASH`, `WATCHDOG_RESTART`, `WATCHDOG_EXHAUSTED`, `WATCHDOG_RECOVERY`, `SIGNAL_ALARM`, `SIGNAL_RECOVERY`, `FALLBACK_SWITCH`, `FALLBACK_RECOVERY`).
    - Task execution failures (`TASK_FAILED`), Forge build lifecycle (`FORGE_BUILD_START`, `FORGE_BUILD_SUCCESS`, `FORGE_BUILD_FAILED`), local authentication events (`AUTH_LOGIN`, `AUTH_LOGIN_FAILED`, `AUTH_LOGOUT`), and local daemon lifecycle (`SYSTEM_STARTUP`, `LOGGING_FALLBACK`, `SYSTEM_RESTART_REQUESTED`), with `relay_to_cloudhub=False` on strictly local system/auth events.
  - Enforced **row-level RBAC scoping** on `GET /api/audit-logs`: operators and scoped CloudHub users only see events targeting their permitted services, tasks, or domains (`media`, `forge`), never see `auth`/`system`/`settings` rows, have `ip_address` stripped, and have URL secrets redacted below `manage` privilege.
  - Added strict **Local-Owner-Only Daemon Log Viewer** (`GET /api/system/daemon-logs`, `GET /api/system/daemon-logs/download`, `DaemonLogPanel.tsx`) guarded on `ctx.is_local_owner` (local sessions only — never accessible over CloudHub tunnels), reading either active log files on disk (2 MiB bounded tail) or an in-memory `DaemonRingLogHandler` ring buffer in `journalctl` mode.

### Changed
- Removed the redundant `Audit` tab from `SettingsView` and deleted `AuditLogCard.tsx`.

## [2.99.0] - 2026-12-11

### Added
- **Per-Service Email Notification Mute & Timed Snooze (`notification_manager.py`, `process_manager.py`, `authz.py`, `main.py`, `notificationMuteHelpers.ts`, `ServiceNotificationMuteControl.tsx`)**:
  - Added per-service email silencing supporting indefinite mute (`mode: "indefinite"`) and timed snooze presets (`1h`, `4h`, `24h` stored as UTC ISO-8601 `notification_mute_until`), persisted in `services.config` (no schema change) and hydrated automatically on server startup.
  - Gated all per-service SMTP email hooks (`notify_service_crash`, `notify_service_recovery`, `notify_service_exhausted`, `notify_signal_alarm`, `notify_signal_recovery`) when muted without disabling process/signal Watchdogs, logs, UI telemetry, or metrics.
  - Added `POST /processes/{process_id}/notification-mute` under `operate` RBAC authorization with audit logging (`SERVICE_NOTIFICATION_MUTE`), automatic `PENDING REBOOT` immunity, and preservation of mute state across service config updates.
  - Added `ServiceNotificationMuteBadge` (`🔕 EMAIL MUTED` / `🔕 SNOOZE <remaining>`) and quick action popover `ServiceNotificationMuteButton` across all service cards and `FfmpegPreviewModal` header, with full `en`/`es`/`ca` i18n keys and unit test coverage.

## [2.98.0] - 2026-12-11

### Added
- **Generic Forge Recipe-Drift Detection (`ffmpeg.py`, `forge_revisions.py`, `forge_executor.py`, `task_manager.py`, `main.py`, `forgeBuildHelpers.ts`)**:
  - Consolidated FFmpeg core (`CORE_CONFIGURE_FLAGS`) and auto-enabled host dependency flags (`AUTO_CONFIGURE_FLAGS`, including `--enable-libzmq`) into a single source of truth shared between `FfmpegRecipe.compile()` and `build_needs_recompile()`.
  - Added `parse_ffmpeg_configure_flags()` and `compute_ffmpeg_flag_drift()` so compiled FFmpeg builds missing newly required host-satisfied configure flags (such as `--enable-libzmq` after upgrading nodes via `update.sh`) are automatically flagged as `needs_recompile = true` with structured `configure_flags` diffs, without false-positive loops from uninstalled optional packages.
  - Added `RECIPE_REVISION` tracking (`BaseRecipe`, `get_recipe_revision()`, `compute_recipe_revision_drift()`) into `compiled_snapshot` for all Forge engines.
  - Added a 60s cached host dependency probe (`get_cached_installed_ffmpeg_deps()` / `invalidate_host_deps_cache()` on `/builds/check`) and wired forced refresh into scheduled `system://forge_build` (`all_pending` and `only_if_pending`) nightly tasks so fleet-wide automatic rebuilds pick up recipe/dependency drift.
  - Updated frontend Forge diff labels (`configure_flags` -> `+Flags ...`, `recipe_revision` -> `Recipe r1 → r2`).

## [2.97.1] - 2026-12-10

### Fixed
- **Remote Peer & Publisher Resource Lock Release on Edit/Restart (`resource_lock_manager.py`, `peer_manager.py`, `process_manager.py`, `main.py`, `DestinationPanel.tsx`, `InputSourcePanel.tsx`, `resourceLockHelpers.ts`)**:
  - Tracked exact acquired `(peer_node_id, peer_service_id, resource_path)` leases inside `ProcessManager` (`active_remote_leases` + `last_started_config` fallback) and added `release_stale_locks()` so stopping after a DB edit, hitting Circuit Breaker/Watchdog retry exhaustion, or restarting with a different output/path immediately releases the old local lock and sends `RELEASE_LEASE` scoped to the exact prior `resource_path` (preserving sibling services sharing the same remote hub).
  - Enforced per-path heartbeat TTL (`last_heartbeat_ts` + `purge_expired_peer_locks`) in `ResourceLockManager` and `PeerManager` so orphaned paths expire after 90s even while sibling paths on the same client node continue heartbeating the same hub, and excluded RTSP non-MediaMTX or consumer paths while covering MediaMTX RTSP publisher locks cleanly.
  - Stripped zombie `peer_node_id` / `peer_service_id` fields across `DestinationPanel` (`dest-type` switches), `InputSourcePanel` (source type switches), `sanitize_output_config_data()`, `sanitize_process_config_data()`, and `PeerManager.extract_peer_lease_targets()` so reconfigured services never keep phantom heartbeats alive.
  - Added cross-check against `localResourceLocks` in `resolveEffectiveResourceLock()` so `En uso (este proceso)` vs `En uso por <servicio>` accurately distinguishes services running on the same node when a remote peer reports `is_own_lease`.

## [2.97.0] - 2026-12-10

### Added
- **Optimistic Concurrency Guard (`config_revision` / `HTTP 409 Conflict`) (`main.py`, `AuthenticatedDashboard.tsx`, `ScheduledTasks.tsx`, `en/es/ca.json`)**:
  - Added deterministic `config_revision` hashes to service and task payloads and optional `expected_revision` checking on `PUT /processes/{id}` and `PUT /tasks/{id}` so concurrent edits reject stale saves with `HTTP 409 Conflict` instead of silently overwriting newer changes.

### Fixed
- **Gate `Save as New` Behind Creation Permission (`AuthenticatedDashboard.tsx`)**:
  - Hides the `Save as New` button on the Service Edit modal (`ProcessConfigForm`) unless `canCreateService(permissions, serviceType)` permits creation (`admin`), preventing `manage`-only operators from hitting unexpected `403` errors.
- **Federated Remote Peer Catalog Visibility for Operators (`authz.py`, `PeerStatusCard.tsx`, `DashboardView.tsx`)**:
  - Allowed read-only `GET /api/peers/remote-nodes` access for operators with `dashboard` or any process `monitor` permission so federated remote MediaMTX/Icecast hubs appear cleanly in source/destination/dashboard selectors while keeping `inbound-keys`, mutations, and `sync` actions strictly gated under `settings`.

## [2.96.0] - 2026-12-10

### Added
- **Broadcast Video Standard & DeckLink Default Preferences (`models.py`, `db.py` `v2.10.0`, `main.py`, `broadcastStandard.ts`, `SettingsView.tsx`, `InputSourcePanel.tsx`, `DestinationPanel.tsx`)**:
  - Added global `broadcast_standard` (`50hz` Europe/PAL/EBU or `60hz` Americas/NTSC/ATSC, default `50hz`) and `default_decklink_format` (`Hi50` / `Hi59` / `''`) persisted in `system_settings` and exposed via `/settings` and backup export/import.
  - Added a dedicated Broadcast Video Standard card in *Settings -> General*; the Default DeckLink Format selector stays hidden when no DeckLink hardware is detected and pre-fills new DeckLink inputs and outputs (including output resolution/framerate) without modifying existing saved services.
  - Reordered all DeckLink format dropdowns (`SettingsView`, `InputSourcePanel`, `DestinationPanel`) so formats matching the active broadcast standard appear first and `Default / Auto (SDK)` is placed strictly last.
- **Dashboard Broadcast Standard & Host Time/Timezone Telemetry (`main.py`, `DashboardView.tsx`)**:
  - Added `Broadcast Standard` (plus active DeckLink default when present) and `Host Time / TZ` (live clock, timezone abbreviation, UTC offset, and `Logs: UTC|Local` badge) rows to the Dashboard *System Info* card using real-time WebSocket telemetry (`server_time_local`, `server_time_iso`).
- **Europe-Friendly Virtual Desktop & Generator Framerates (`DesktopConfigForm.tsx`, `InputSourcePanel.tsx`)**:
  - Added `25 fps` and `50 fps` options to Virtual Desktop creation alongside `30` and `60`, defaulting new desktops, `lavfi_video` generators, and `x11grab` fallbacks to the active broadcast standard (`25 fps` for `50hz`, `30 fps` for `60hz`).
- **Kiosk `/dev/shm` Cache Hygiene & Xvfb GPU Guidance (`process_manager.py`, `main.py`, `KioskConfigForm.tsx`)**:
  - Added `browser.cache.disk.smart_size.enabled = false` and `media.cache_size = 51200` (50 MiB) to Firefox Kiosk `user.js` generation to cap `/dev/shm` disk/media cache growth.
  - Added `cleanup_kiosk_caches()` so switching browser engines cleans up leftover `cr_<id>`/`ff_<id>` cache directories on launch, clearing cache cleans both engines, and deleting a `kiosk_browser` service removes its `/dev/shm/ffmpeg-gui-cache` directories.
  - Updated Kiosk GPU acceleration selector copy and added an explanatory warning when `Force Enabled` is selected under headless `Xvfb` (where forcing GPU rasterization without EGL/Vulkan drivers activates Chromium SwiftShader CPU 3D rendering).

## [2.95.0] - 2026-12-10

### Added
- **Reusable Search & Multi-Facet Filter Bar for Services & Tasks (`listFilters.ts`, `ResourceFilterBar.tsx`, `ServicesView.tsx`, `ScheduledTasks.tsx`)**:
  - Added a shared theme-safe filter bar above Services and Scheduled Tasks with text search (name, alias, ID, host/port, device, sink, mount, cron), service/task subtype pills with live counts, dynamic FFmpeg input/output type dropdowns (including secondary inputs and synonymous protocol normalization), and schedule-mode filtering for Tasks.
  - Filter selections persist per view in `sessionStorage` so navigating into edit modals preserves active filters, and zero-match filters show a clear reset state.

### Fixed
- **Watchdog Failover Reaction Cancel Confirmation (`WatchdogFormSection.tsx`, `en/es/ca.json`)**:
  - Clicking **Cancel** on the confirmation prompt when switching away from `switch_to_fallback` now aborts the dropdown change completely instead of still switching `reaction_mode` and hiding the Fallback tab.
- **Service Card Signal Watchdog Badges When Master Toggle Disabled (`FfmpegServiceCard.tsx`, `UnifiedServiceCard.tsx`, `ProcessConfigForm.tsx`)**:
  - Gated card Watchdog sensor badges (`Silence`, `Black`, `Freeze`), backup reaction indicator, and `hasCpuFilters` VRAM pipeline hint on `signal_watchdog.enabled !== false` so disabling the master Signal Watchdog switch accurately clears stale active-sensor indicators from service cards.
- **Browser Password-Manager Autofill on SRT & Icecast Credential Fields (`InputSourcePanel.tsx`, `DestinationPanel.tsx`)**:
  - Added `autoComplete="off"` / `autoComplete="new-password"`, `data-lpignore="true"`, and `data-1p-ignore="true"` to manual direct SRT, MediaMTX external SRT, and Icecast password/passphrase inputs so browsers stop injecting saved GUI login credentials into unauthenticated stream endpoints.

## [2.94.5] - 2026-12-09

### Fixed
- **PipeWire Runtime Environment & Matrix Link Reconciliation for ZMQ Fallback (`process_manager.py`, `pipewire_matrix_supervisor.py`)**:
  - Extended `ProcessManager` (`_iter_pipewire_targets`) so FFmpeg services with a PipeWire sink configured inside active ZMQ `fallback_input` (e.g. primary ALSA + fallback `master_bus.monitor`) receive `PULSE_SERVER`, `PIPEWIRE_RUNTIME_DIR`, and `PULSE_RUNTIME_PATH` (including single-hub implicit resolution) and reconnect cleanly on PipeWire Hub cascading restarts.
  - Updated `PipeWireMatrixSupervisor` (`_resolve_desired_links`, `reconcile`) to emit and reconcile `ffmpeg_service_{id}_fallback` `monitor_capture` links with isolated aliases and missing-node tracking so active fallback PipeWire inputs attach cleanly even alongside primary PipeWire inputs without colliding.

## [2.94.4] - 2026-12-09

### Fixed
- **Frozen / Theme-Safe Disabled UI for Master Signal Watchdog Toggle (`WatchdogFormSection.tsx`, `ProcessConfigForm.tsx`, `en/es/ca.json`)**:
  - Wrapped In-Band Signal Watchdog sensors, evaluation logic, and Fallback tab inputs in a disabled `<fieldset>` when the master toggle is turned off (`enabled === false`), visually graying out active child switches using `--track-bg` / `--text-secondary` tokens across all 5 themes while preserving their saved positions and values.
  - Replaced misleading `"temporarily paused"` / `"in JSON"` phrasing with clear wording noting that settings remain saved and restarting the service is required for FFmpeg changes to apply.

## [2.94.3] - 2026-12-09

### Fixed
- **Zero-Sensor Signal Watchdog + ZMQ Fallback Deactivation (`zmq_fallback.py`, `zmqFallback.ts`, `WatchdogFormSection.tsx`, `ProcessConfigForm.tsx`, `en/es/ca.json`)**:
  - Updated `is_signal_watchdog_active()` and `isSignalWatchdogEnabled()` so Signal Watchdog requires at least one enabled sensor (`silence`, `black`, or `freeze`); disabling all sensors leaves any saved `fallback_input` inert and avoids false `"At least one compatible Signal Watchdog detector..."` save blockers.
  - Added a confirmation prompt when disabling the last active signal sensor while `reaction_mode === 'switch_to_fallback'`, cleanly resetting `reaction_mode` to `alert_only`, clearing `fallback_input`, and hiding the `Fallback` tab upon confirmation.

## [2.94.2] - 2026-12-09

### Fixed
- **Audio-Only & ALSA ZMQ `amix` Non-Monotonic DTS / Icecast Playback Drops (`ffmpeg_builder.py`, `test_zmq_fallback_builder.py`)**:
  - Normalized primary ALSA / PipeWire and audio-only branches entering `amix` with `asetpts=PTS-STARTPTS,aresample=48000:async=1:first_pts=0` (eliminating wallclock UNIX-epoch timestamp mismatches against fallback `PTS=0` streams) while keeping A+V DeckLink primary branches untouched.
  - Appended `asetpts=N/SR/TB` immediately after `amix` on audio-only ZMQ graphs so sample timestamps reaching `libmp3lame` / `libopus` / `aac` and Icecast2/SRT muxers remain strictly monotonic (`Queue input is backward in time` / `non monotonically increasing dts to muxer` resolved).
  - Defaulted `lavfi_audio` `sine` sample rate to `48000` Hz when unspecified.

### Changed
- **Watchdog Reaction UI (`WatchdogFormSection.tsx`, `ProcessConfigForm.tsx`, `en/es/ca.json`)**:
  - Removed the redundant secondary box and `Configure Fallback Input →` button beside the reaction dropdown; replaced with a clean informational banner below the selector when `switch_to_fallback` is active without a configured fallback source.

## [2.94.1] - 2026-12-09

### Fixed
- **ZMQ Fallback Persistence on Service Create & Edit (`AuthenticatedDashboard.tsx`, `main.py`, `test_signal_watchdog_zmq.py`)**:
  - Included `fallback_input` (alongside `watchdog_circuit_breaker`, `allow_auto_start_deps`, and `allow_auto_stop_deps`) in `AuthenticatedDashboard.tsx` `POST /processes` and `PUT /processes/{id}` payloads so configuring a fallback source is persisted and validated instead of failing with `A fallback input source must be configured when reaction mode is 'switch_to_fallback'`.
  - Fixed `create_process` in `backend/main.py` referencing `db_proc` before ORM instantiation when checking `fallback_input`, supported explicitly clearing `fallback_input` when sent as `null` on `PUT /processes/{id}`, and exposed `fallback_input` in `_serialize_service`.

## [2.94.0] - 2026-12-07

### Added
- **Seamless In-Process Input Fallback via ZMQ (`zmq_controller.py`, `zmq_fallback.py`, `ffmpeg_builder.py`, `ProcessManager`, `ProcessConfigForm.tsx`, `WatchdogFormSection.tsx`, `UnifiedServiceCard.tsx`, `FfmpegServiceCard.tsx`, `FfmpegPreviewModal.tsx`)**:
  - Added `pyzmq` integration (`ZmqFilterController`) and IPC UNIX sockets (`ipc:///dev/shm/ffmpeg_gui_zmq_<id>.sock` or runtime socket dir fallback) to drive FFmpeg `zmq` / `azmq`, `streamselect@vsw`, and `volume@va0/va1` + `amix` filters live without restarting the encoding process or dropping downstream RTSP/SRT/HLS/DeckLink sessions.
  - Added Forge compilation support and capability probing for `libzmq` (`--enable-libzmq`, `libzmq3-dev` in `install.sh`, `build_manager.py`, `ffmpeg.py`, `ForgeView.tsx`, and `/system/capabilities`).
  - Added `fallback_input` configuration on services (`ProcessCreate`/`ProcessUpdate`, `Service.fallback_input`), `switch_to_fallback` Watchdog reaction mode with master pause toggle (`enabled: false` leaves fallback inert with zero FFmpeg overhead), hardware occupancy tracking (`physicalDeviceUsage`, `dependency_manager`, `decklink_manager`, `magewell_manager`, `media_manager`), and self-collision + silent-fallback-under-silence-sensor validation.
  - Added live Continuity Switcher panel in `FfmpegPreviewModal` (`POST /processes/{id}/switch-input` and `/api/services/{id}/switch-input` with `operate` RBAC, audit logging, and `409 requires_confirmation` guard when manually returning to an alarming primary input) plus differentiated `FALLBACK (AUTO)` vs `FALLBACK (MANUAL)` card badges.

### Changed
- **Filtergraph & Pipeline Alignment (`filter_graph.py`, `ffmpeg_builder.py`, `ResourcePipelineDiagram.tsx`)**:
  - Normalized fallback inputs to match resolved primary/output/filter geometry and framerate without `-re`, keeping DeckLink interlaced `uyvy422`/field filters isolated to `[vout_main]` after preview `split`, and omitting video streams for audio-only `azmq` pipelines.
  - Updated `ResourcePipelineDiagram` with `hasZmqFallback` CPU filter path detection and `2 inputs · ZMQ Switch` badge, plus complete `en/es/ca` translations.

## [2.93.1] - 2026-12-04

### Fixed
- **DeckLink Output SDI Mode Negotiation (`ffmpeg_builder.py`, `test_command_generator.py`)**:
  - Removed non-existent muxer option `-format_code` from DeckLink output generation (FFmpeg `decklink_enc` ignores `-format_code` and selects SDI mode from outgoing video dimensions, framerate, pixel format, and stream field order).
  - Added `DECKLINK_OUTPUT_FORMAT_SPECS` and `_resolve_decklink_output_spec()` (with case-sensitive FourCC lookup for `Hp50` vs `hp50`, etc.) to derive exact `scale`, `fps`, `-s:v`, `-r:v`, and `-fps_mode cfr` even when only `format_code` is configured.
  - Appended `setfield=tff,fieldorder=tff` / `setfield=bff,fieldorder=bff` / `setfield=prog` at the end of `-vf` after pixel-format conversion (`uyvy422` or `yuv422p10le` for `v210`), and placed `-field_order` before `-c:v` so interlaced modes like `Hi50`, `Hi59`, `Hi60`, `pal`, and `ntsc` negotiate faithfully in hardware.

## [2.93.0] - 2026-12-04

### Added
- **CloudHub Operator Identity Badge in Sidebar (`Sidebar.tsx`)**:
  - Displays the active CloudHub operator identity badge directly above the Disconnect button during CloudHub-authenticated sessions (`isCloudHubSession || permissions.channel === 'cloudhub'`). Direct local GUI logins do not render this badge.
  - Parses `<actor> (as <target>)` impersonation assertions to highlight the effective impersonated user and display a subtle `via <actor>` indicator with theme-safe dashed amber styling.

## [2.92.1] - 2026-12-04

### Fixed
- **Low-RAM VPS Frontend Build OOM in `update.sh` & `install.sh` (`frontend/package.json`, `update.sh`, `install.sh`)**:
  - Added `"build:prod": "vite build"` to `frontend/package.json` while keeping `"build": "tsc -b && vite build"` for development and CI typechecking, avoiding running full TypeScript compiler `noEmit` type-checking during runtime deployment updates (~529 MB peak RSS / ~4.7s instead of ~800 MB / ~60s).
  - Configured `NODE_OPTIONS` with `--max-old-space-size=1536` (when unset) in `update.sh` and `install.sh` and automatically selected `npm run build:prod` when available.

## [2.92.0] - 2026-12-03

### Improved
- **Human-Friendly Service & Task Card I/O Summaries (`formatters.ts`, `useIoDisplayContext.ts`, `UnifiedServiceCard.tsx`, `FfmpegServiceCard.tsx`, `ScheduledTasks.tsx`, `InputSourcePanel.tsx`, `DestinationPanel.tsx`, `backend/main.py`)**:
  - **NDI**: Read `input.name` and `output.path` / `output.name` accurately instead of displaying `NDI(default)`.
  - **DeckLink Multi-Card Symmetry**: Applied `DeckLink Duo (1) [Card #1]` / `[Card #2]` labels symmetrically on both Card #1 and Card #2 via shared `useIoDisplayContext()` hardware catalog resolution and updated `GET /decklink/devices` fallback disambiguation.
  - **ALSA & V4L2**: Resolved human sound-card and subdevice names (including normalized `hw:Loopback,1,0` aliases) across Service/Task cards and persisted `device_label` in ALSA/V4L2 selectors.
  - **SRT, Network & Virtual Protocols**: Displayed SRT mode (`listen :PORT` vs `caller HOST:PORT`) and MediaMTX `path_id` / safe `streamid` resource without exposing credentials (`passphrase`, `u=`, `p=`), plus richer `UDP`/`RTP` listener, `RTP_MPEGTS`, `RTSP`, `RTMP`, `WHIP`, `HLS`, `Desktop`, `PipeWire` hub, and `Lavfi` summaries with hover tooltips.

## [2.91.0] - 2026-12-03

### Added
- **ALSA Hardware Collision Assistance & Kernel Occupancy Telemetry (`alsa_v4l2_helper.py`, `physicalDeviceUsage.ts`, `PhysicalDeviceUsageBanner.tsx`, `InputSourcePanel.tsx`, `DestinationPanel.tsx`, `en/es/ca.json`)**:
  - Extended `/alsa/devices-hierarchical` and `/alsa/playback-devices-hierarchical` with `card_alsa_id`, `card_index`, and real-time kernel lock state (`busy`, `owner_pid`, `owner_comm`) parsed from `/proc/asound/cardX/pcmY{c,p}/subZ/status`.
  - Extended `physicalDeviceUsage` to normalize ALSA `hw:`/`plughw:` device strings (including textual card aliases such as `hw:Loopback,1,0` ↔ `hw:3,1,0`), keep capture and playback directions independent, track Desktop `alsa_loopback` output assignments, and distinguish external host locks (`external_busy`).
  - Updated ALSA Input and Destination selectors to display card-level availability summaries (`X/Y available`), subdevice status badges (`🟢 / 🔴 / 🟡`), automatic selection of the first available subdevice when switching cards, and non-blocking collision banners explaining exclusive ALSA access vs PipeWire Audio Hub.

## [2.90.1] - 2026-12-03

### Fixed
- **Missing DeckLink Support Warning for System / Non-DeckLink FFmpeg Builds (`ProcessConfigForm.tsx`, `PhysicalDeviceUsageBanner.tsx`, `physicalDeviceUsage.ts`, `en/es/ca.json`)**:
  - Updated `evaluateDecklinkSdkCompatibility()` and DeckLink Source/Destination banners to show a clear non-blocking warning whenever the selected FFmpeg build (such as the host system binary) lacks `--enable-decklink` compile-time support, even when no DeckLink device list is returned.
- **Active Transcode Pipeline CPU Encode Node & CPU Filter Routing (`ResourcePipelineDiagram.tsx`)**:
  - Fixed `ResourcePipelineDiagram` so DeckLink video outputs (`wrapped_avframe`/`rawvideo`) visibly route through the CPU `ENCODE` station (`[ 1 | 1 ]` with PCM audio) instead of skipping directly from `FILTER` to `OUTPUT`, and honored `hasCpuFilters` (CPU Signal Watchdog / overlay filters).

## [2.90.0] - 2026-12-03

### Added
- **Generic DeckLink SDK vs Host Driver Compatibility Warning (`main.py`, `ProcessConfigForm.tsx`, `PhysicalDeviceUsageBanner.tsx`, `physicalDeviceUsage.ts`, `en/es/ca.json`)**:
  - Exposed `decklink.driver_version` (`desktopvideo`) in `GET /system/capabilities` and added `evaluateDecklinkSdkCompatibility()` comparing the selected FFmpeg build's compile-time `sdk_paths.decklink` major version against the host Desktop Video driver major version.
  - Displays a non-blocking amber warning banner in DeckLink Source and Destination selectors whenever major versions diverge.

### Fixed
- **Live Preview Log Console Reset on Start & 100-Line Freeze (`process_manager.py`, `websocket_subscription_hub.py`, `FfmpegPreviewModal.tsx`, `useProcesses.ts`)**:
  - Added monotonic run generation counters (`log_generations`, `sidecar_log_generations`) and per-line sequence numbers (`log_seqs`, `sidecar_log_seqs`) across `ProcessManager` and `WebSocketSubscriptionHub` (`maxlen=200`).
  - Starting or restarting a service now reliably emits `reset: true` over WebSocket so the virtual console clears stale logs from previous runs, and delta streaming advances by sequence number so live logs never stall when the deque reaches capacity.
  - Updated `FfmpegPreviewModal` to honor empty `reset: true` snapshots via `hasWsLogs` rather than falling back to stale `externalLogs`, and capped client log state at 500 lines.

## [2.89.0] - 2026-12-03

### Added
- **Multi-Card Identical DeckLink Disambiguation (`decklink_manager.py`, `main.py`, `InputSourcePanel.tsx`, `DestinationPanel.tsx`, `physicalDeviceUsage.ts`)**:
  - Updated `GET /decklink/devices` to parse `BMDDeckLinkDeviceHandle` identifiers (`81:xxxxxxxx:00000000`) from `ffmpeg -sources/-sinks decklink` when multiple cards share identical display names (e.g. dual DeckLink Duo 2 setups), preserving all channels and per-card duplex/capability metadata while keeping single-card setups on classic display names.
  - Added human-friendly card numbering (`Card #1` / `Tarjeta #1`, `DeckLink Duo 2 #1` / `DeckLink Duo 2 #2`, and `device_label` persistence in service cards) so raw hardware handles stay hidden under the hood while legacy single-card configs resolve cleanly to Card #1 with an optional 1-click pin prompt.

### Fixed
- **Hardware → DeckLink Service Matching & Per-Card Conflict Isolation (`decklink_manager.py`)**:
  - Replaced substring-based `active_processes` and `configure_device()` matching with `resolve_device_for_spec()` so running services on Card #1 are no longer mirrored onto Card #2 and reconfiguring Card #2 is not blocked by Card #1 streams.
- **Dashboard Multi-Card Grouping & Firmware Card Index (`hardware_health.py`, `main.py`, `DecklinkSettingsCard.tsx`)**:
  - Grouped `/system/capabilities` DeckLink card counts and `HardwareHealthManager._probe_av_hardware()` telemetry badges by physical `card_group_id` with `#1`/`#2` human labels instead of collapsing cards by model name or emitting duplicated sub-device badges.
  - Fixed `DecklinkSettingsCard` firmware update action to pass the physical card index instead of the logical sub-device index.
- **Magewell Exact Device Matching (`magewell_manager.py`)**:
  - Replaced substring device path checks in `MagewellManager._find_active_services()` with exact trimmed equality so `/dev/video1` never matches `/dev/video10` or empty device fields.

## [2.88.2] - 2026-12-03

### Fixed
- **Pending Reboot Detection on Signal Watchdog Filter Edits (`models.py`)**:
  - Updated `Service.pending_change_mode` for `ffmpeg_stream` services via `_signal_watchdog_cli_signature` so enabling, disabling, or modifying FFmpeg-CLI-injected Signal Watchdog detectors (`silence`, `black`, `freeze` and their thresholds/durations) flags `PENDING REBOOT` while keeping live Python evaluator settings (`condition_logic`, `recovery_delay`, `reaction_mode`, `backup_service_id`) restart-free.
- **Blackdetect UI Key Resolution (`filter_graph.py`)**:
  - Updated `FilterGraphBuilder.build_video_filters` to honor frontend `black_picture_ratio` and `black_threshold` keys (falling back to `black_pic_th` / `black_pix_th`) so UI threshold changes take effect in FFmpeg's `blackdetect` filter.

## [2.88.1] - 2026-12-02

### Fixed
- **Dashboard 4-Counter Labels (`ServicesDashboardCard.tsx`, `en/es/ca.json`)**:
  - Replaced multi-word counter titles (`Active Services`, `Servicios Activos`, `Serveis Inactius`, etc.) with compact single-word counter labels (`Active` / `Running` / `Flapping` / `Inactive`, and localized equivalents `Activos` / `En curso` / `Flapping` / `Inactivos`) plus full descriptive hover tooltips so counter headers never truncate inside the 4-column grid.
- **Unblocked Boot Schedule Reconciliation (`schedule_reconciler.py`, `main.py`)**:
  - Moved `run_boot_schedule_reconciliation()` out of the tail of `auto_start_services()` into its own startup task (`startup_grace_delay + 2`s) so `reconcile_on_boot` is no longer blocked behind cumulative `startup_delay` tiers of slow `auto_start` services (e.g., 120s Order #2 streams).
  - Added per-boot completion markers (`mark_boot_reconciled`, `is_boot_reconciled`, `clear_boot_reconciled_marker`) so Warm Reloads (`./update.sh`) skip reconciliation only when boot catch-up has already completed during the current boot, while clearing the marker on clean shutdown.

## [2.88.0] - 2026-12-02

### Added
- **Watchdog Sensor Counters, Flapping Indicator & Signal Self-Restart Backoff (`watchdog_telemetry.py`, `process_manager.py`, `authz.py`, `main.py`)**:
  - Added `WatchdogTelemetryTracker` in `backend/core/watchdog_telemetry.py` tracking session trip counters per sensor (`process`, `silence`, `black`, `freeze`) that survive automatic restarts (`is_restart=True`) and clear on manual Start/Stop or explicit reset (`POST /processes/{id}/watchdog-reset` / `POST /api/services/{id}/watchdog-reset`, authorized under `_SERVICE_ACTION_OPERATE_RE`).
  - Added 10-minute sliding-window flapping detection (`FLAPPING_THRESHOLD = 3`) across process crashes and `signal_watchdog -> restart_self` restarts, plus progressive signal self-restart cooldown (`15s -> 30s -> 60s -> 120s`, reset after 180s healthy uptime) to stop sub-minute mute/black restart loops.
  - Added `get_signal_watchdog_state_json()` and propagated `signal_watchdog_state` + `watchdog_telemetry` across WebSocket `telemetry_broadcast_loop`, `GET /processes`, `GET /api/services`, and `_serialize_service`.
- **Compact Card Telemetry, 4-Counter Dashboard & Preview Modal Diagnostics (`UnifiedServiceCard.tsx`, `FfmpegServiceCard.tsx`, `ServicesDashboardCard.tsx`, `FfmpegPreviewModal.tsx`, `en/es/ca.json`)**:
  - Added inline trip counters per active sensor inside the service card `WATCHDOG` badge (turning amber when trips > 0), amber status dot when running while flapping, and a compact `FLAPPING` badge.
  - Upgraded `ServicesDashboardCard.tsx` to a 4-counter layout (`Active`, `Running`, `Flapping`, `Inactive`) with an amber `Flapping` counter digit.
  - Added a dedicated Watchdog & Flapping Diagnostics panel inside `FfmpegPreviewModal.tsx` with per-sensor counters, last trigger sensor/reaction/timestamp, restart backoff countdown, and an operator `Reset Counters` button.

## [2.87.0] - 2026-12-02

### Added
- **Boot Schedule Reconciliation for Service Orchestrator (`cron_helper.py`, `schedule_reconciler.py`, `process_manager.py`, `main.py`, `ServiceRestartTaskForm.tsx`, `ScheduledTasks.tsx`)**:
  - Added `CronHelper.get_prev_run()` (TZ/DST-aware inclusive backward cron evaluation) and the `backend/core/schedule_reconciler.py` engine with `evaluate_boot_schedule_window()`, `preview_schedule_window()`, and `reconcile_boot_schedules()`.
  - Added optional `reconcile_on_boot` toggle on recurring `system://service_restart` (`action: "start"`) tasks so stopped services whose active Start cron occurred more recently than any paired Stop cron automatically start on cold boot (e.g. after power loss or OS reboot mid-window) while remaining stopped outside window or on weekends.
  - Added `last_manual_stop_at` tracking on explicit user/API stop endpoints (`stop_origin="manual"` in `ProcessManager.stop_process()`, cleared automatically on next `start_process()`, and omitted on system `stop_all_processes()`) so boot reconciliation respects manual operator stops within the current window until the next scheduled start cycle.
  - Added volatile warm-reload marker helpers (`write_warm_reload_marker` / `consume_warm_reload_marker` in `shutdown_event` & `startup_event`) so `./update.sh` (`SIGHUP` Warm Reload) bypasses boot catch-up reconciliation cleanly.
  - Added `POST /tasks/service-orchestrator/window-preview` and live Start/Stop window pairing status + unpaired-service warning inside `ServiceRestartTaskForm.tsx`, plus badge/detail rows in `ScheduledTasks.tsx` and full `en`/`es`/`ca` translations.

## [2.86.0] - 2026-12-02

### Added
- **DeckLink Duo 2 / Quad 2 Profile Switching & BNC Connector Mapping (`decklink-ctl v1.1.0`, `decklink_manager.py`, `DecklinkSettingsCard.tsx`, `main.py`)**:
  - Upgraded `decklink-ctl` to `v1.1.0` (`backend/forge/sources/decklink-ctl/main.cpp` & `DecklinkToolsRecipe.VERSION = "1.1.0"`) with `IDeckLinkProfileManager` pair-profile switching (`1dfd`, `2dhd`, `2dfd`, `4dhd`, `1dhd`), `ProfileActivated` synchronization, `WriteConfigurationToPreferences()` persistence, `BMDDeckLinkDeviceGroupID` / `BMDDeckLinkVideoIOSupport` reporting, and real `HRESULT` error propagation.
  - Updated `DecklinkManager.enrich_device_metadata()` and `/decklink/devices` (`device_details`) to compute shared `card_group_id` (grouping Duo 2's 4 sub-devices into one physical card instead of 4 separate entries), `profile_code`, `is_inactive`, `supports_capture`/`supports_playback`, and SDI connector mappings (`SDI 1 + 3 (RX + TX)`, `Unmapped (paired with Ch #1)`, etc.).
  - Updated `DecklinkSettingsCard.tsx` with physical card grouping, inactive channel indicators/hints, SDI connector mapping telemetry, real `IDeckLinkProfileManager` profile selection, and Forge rebuild guidance when running legacy `decklink-ctl <= v1.0.2`.
- **Direction & Duplex-Aware DeckLink Selectors (`physicalDeviceUsage.ts`, `PhysicalDeviceUsageBanner.tsx`, `InputSourcePanel.tsx`, `DestinationPanel.tsx`)**:
  - Annotated DeckLink input/output dropdowns with SDI connector mapping and blocked/inactive indicators (`⛔ Inactive`, `⛔ Unsupported direction`), surfaced actionable non-blocking warning banners when an inactive sub-device or capture/playout mismatch is selected, and suppressed false half-duplex conflict warnings on sub-devices running in Full Duplex mode.

### Fixed
- **DeckLink Active Process Conflict Check & Config Error Bubbling (`decklink_manager.py`)**:
  - Fixed `configure_device()` calling missing `process_manager.get_active_processes()` by also inspecting running `Service` database rows for active DeckLink bindings, supporting `--profile` and `--video-input-connection`/`--video-output-connection` CLI flags, and surfacing non-zero `decklink-ctl` JSON errors cleanly.

## [2.85.6] - 2026-12-02

### Added
- **Persistent Sidebar Node Identity (`Sidebar.tsx`, `AuthenticatedDashboard.tsx`)**:
  - Displayed the active node identifiers (`lcd_alias` and optional `node_name` subtitle, with tooltip on hover and compact collapsed view) permanently beneath the brand logo in `Sidebar.tsx` so operators working across multiple browser tabs always see which host they are managing.
- **Physical Video I/O Usage Advisories (`physicalDeviceUsage.ts`, `usePhysicalDeviceBindings.ts`, `PhysicalDeviceUsageBanner.tsx`, `InputSourcePanel.tsx`, `DestinationPanel.tsx`, `ProcessConfigForm.tsx`)**:
  - Added non-blocking status indicators (`🟢 Available`, `🔴 In use`, `🟠 Active opposite direction`, `🟡 Assigned (stopped)`) in DeckLink (input & output) and V4L2 (`/dev/video*`) device selectors plus contextual warning banners listing the conflicting active/stopped services or scheduled tasks without preventing configuration edits or saves.

### Changed
- **Non-Destructive LCD Auto-Disable on Hardware Removal (`main.py`, `SettingsView.tsx`)**:
  - Updated startup reconciliation (`_reconcile_lcd_on_startup`) to automatically set `lcd_enabled = False` while preserving port, alias, model, brightness, dimming, and LED profiles whenever an enabled host boots without any Crystalfontz USB/serial device attached.
  - Updated `SettingsView.tsx` so the Settings -> LCD tab hides when no LCD hardware is detected/connected and reappears automatically if hardware is reattached.
- **ALSA Diagnostics Cleanup (`alsa_manager.py`, `AlsaAudioSettingsCard.tsx`, `DashboardView.tsx`, `README.md`, `INSTALL.md`, `en/es/ca` locales)**:
  - Removed the prescriptive Intel VT-d / `intel_iommu=pt iommu=pt` GRUB recommendation and badge from `AlsaManager.get_alsa_advisor_diagnostics()`, Dashboard, Settings, and documentation to avoid forcing DMAR behavior changes that can break legacy PCIe cards (e.g., Intensity Pro), keeping deterministic ALSA slot persistence and hardware-drift diagnostics intact.

## [2.85.5] - 2026-12-02

### Fixed
- **Live Crystalfontz LCD Connection Reporting (`cfa635.py`, `manager.py`, `main.py`, `cloud_tunnel_client.py`)**:
  - Fixed `LCDManager.start()` leaving `_running = True` when `driver.connect()` fails (e.g., when a disk image is moved to a server without `/dev/ttyACM0`), added `LCDManager.is_connected` checking an open serial handle, cleared `Cfa635Driver.ser` on disconnect, and handled hot-unplug serial exceptions in `_read_loop()`.
  - Updated WebSocket telemetry, `/api/status`, `/api/lcd/locator`, `/settings/lcd/probe`, `/system/capabilities`, and `CloudTunnelClient` heartbeats to report live LCD hardware connectivity instead of trusting `lcd_manager._running` or `settings.lcd_enabled`.
- **ALSA Slots Hardware-Drift Detection (`alsa_manager.py`, `AlsaAudioSettingsCard.tsx`, `DashboardView.tsx`, `en/es/ca` locales)**:
  - Updated `AlsaManager.get_alsa_slots_status()` and `get_alsa_advisor_diagnostics()` to cross-check `options snd slots=...` in `/etc/modprobe.d/` against currently detected sound card kernel modules (normalized for `-`/`_`), surfacing `slots_mismatch`, `missing_modules`, and `stale_modules` when hardware is added or removed (such as an AudioScience card after disk migration).
  - Updated Dashboard ALSA status badges, the Settings ALSA Kernel Advisor banner, and `en`/`es`/`ca` translations to surface hardware drift alongside the updated `/etc/modprobe.d/alsa-base.conf` snippet.

## [2.85.4] - 2026-12-02

### Fixed
- **DST-Safe Server Local Timezone Cron Evaluation & Live Preview (`cron_helper.py`, `scheduler.py`, `main.py`, `authz.py`, `CronPreviewHint.tsx`, `dateTimeFormat.ts`, `ScheduledTasks.tsx`)**:
  - Updated `CronHelper.get_next_run()` to evaluate cron expressions in the host's IANA timezone (`zoneinfo.ZoneInfo` via `TZ` / `/etc/timezone` / `/etc/localtime`) before normalizing `next_run` to naive UTC for SQLite/Scheduler, making recurring schedules immune to DST transitions (`CET ↔ CEST`) and matching local wallclock hours (`0 8 * * 1-5` runs at `08:00` local time year-round).
  - Updated `Scheduler.start()` startup recalibration to re-evaluate all active recurring tasks (migrating legacy UTC-computed `next_run` timestamps cleanly without spurious boot firing).
  - Added `GET /tasks/cron-preview` and `system_data.server_timezone`, created `CronPreviewHint.tsx` across all recurring task forms (`SchedulingFormSection`, `ServiceRestartTaskForm`, `ForgeBuildTaskForm`, `MediaCleanupTaskForm`), added explicit timezone abbreviations (`includeTz`) on scheduled task cards, and updated `en`/`es`/`ca` cron hint labels.

## [2.85.3] - 2026-12-02

### Fixed
- **Live Scheduled Task Card Synchronization on Completion (`ScheduledTasks.tsx`, `taskOrchestratorHelpers.ts`)**:
  - Resolved stale `"running"` badge/telemetry freeze on task cards after a task finishes: `resolveCardExecutionState()` now treats live WebSocket `taskExecutions` as the authoritative source of truth once telemetry is connected, instead of falling back to an outdated `task.last_execution.status === 'running'`.
  - Added reactive WebSocket delta reconciliation (`getActiveExecutionSignature` / `hasStaleRunningTaskSnapshot`) to silently refresh `GET /tasks` and open task execution history whenever active executions start or finish (zero HTTP polling), applied uniformly across Active, Paused, and Live Logger views.

## [2.85.2] - 2026-12-02

### Fixed
- **Reattached Service Stop Cleanup & Orchestrator Active Check (`process_manager.py`, `task_manager.py`)**:
  - Moved `self.processes.pop(process_id, None)` outside the `if proc:` branch inside `ProcessManager.stop_process()` so stopping a process reattached after a daemon restart (whose `self.processes[id]` placeholder is `None`) no longer leaves stale `{id: None}` entries behind.
  - Hardened `TaskManager._execute_service_restart()` active-state evaluation to require a live process handle (`returncode is None`) or active `reattached_pids` entry rather than raw key presence in `self.processes`, preventing subsequent `start` orchestrator runs from falsely skipping stopped services as `"already stopped (skipped)"`.

## [2.85.1] - 2026-12-01

### Fixed
- **Media Cleanup Task Card UI Consistency (`ScheduledTasks.tsx`)**:
  - Removed the inconsistent trash icon next to the title on `system://media_cleanup` task cards so card headers stay visually aligned with Service Orchestrator and System tasks.
  - Hid the "Copy as Service" (`clone-as-service`) button on `system://media_cleanup` task cards in both Active and Paused task lists.

## [2.85.0] - 2026-12-01

### Added
- **Scheduled Media Retention & Cleanup (`system://media_cleanup`) (`media_manager.py`, `task_manager.py`, `main.py`, `MediaCleanupTaskForm.tsx`, `TaskTypePickerModal.tsx`)**:
  - Added `system://media_cleanup` system task supporting retention by max age (`max_age_hours`), FIFO disk usage quota (`max_usage_percent` via `shutil.disk_usage`), optional subfolder recursion (`include_subfolders`), optional pruning of orphaned/`missing` catalog records (`purge_missing_records`), `origin_filter` (`ffmpeg_output_only` vs `all`), and `dry_run` simulation mode.
  - Enforced inviolable safeguards skipping `recording`/`ingesting` assets and any asset referenced by active or stopped Services/Tasks (`find_asset_references`), plus full RBAC (`is_owner` or CloudHub `media:admin` strictly confined to `_cloudhub/` via `scope_cloudhub_only`).
  - Added `MediaCleanupTaskForm.tsx`, 4th category card in `TaskTypePickerModal.tsx`, card/details/log integration in `ScheduledTasks.tsx`, symmetric `en`/`es`/`ca` translations, and backend/frontend unit tests (`test_media_cleanup_task.py`, `taskOrchestratorHelpers.test.ts`).

### Changed
- **Service Orchestrator Evolution (`start` / `stop` / `restart`) (`task_manager.py`, `main.py`, `ServiceRestartTaskForm.tsx`, `ScheduledTasks.tsx`)**:
  - Evolved `system://service_restart` backward-compatibly with `input_config.action` (`'start' | 'stop' | 'restart'`, defaulting to `'restart'`), enabling scheduled startup and graceful shutdown without Watchdog resurrection, idempotent skipping of already active/stopped services, staggered delays, and `SERVICE_START` / `SERVICE_STOP` / `SERVICE_RESTART` audit events.
  - Updated `TaskTypePickerModal.tsx`, `ServiceRestartTaskForm.tsx`, and `ScheduledTasks.tsx` with a 3-way action selector, focused target options, action-colored card badges, and `en`/`es`/`ca` i18n keys.
- **Public Documentation (`README.md`)**:
  - Updated Scheduler and Storage/Media sections covering Media Manager, wallclock-aligned continuous recording, `system://media_cleanup`, and Service Orchestrator actions.

## [2.84.0] - 2026-12-01

### Added
- **Optional Wallclock-Aligned Segmented Recording (`media_recording.py`, `media_manager.py`, `ffmpeg_builder.py`, `DestinationPanel.tsx`, `ProcessConfigForm.tsx`, `mediaHelpers.ts`)**:
  - Added `align_to_clock` option to 24/7 segmented `file` services: enables FFmpeg `-segment_atclocktime 1`, calculates clock-aligned initial `-force_key_frames expr:gte(t,<rem>+n_forced*<seg_dur>)` offsets when re-encoding video (`compute_wallclock_keyframe_expr`), and appends `_%Z` timezone suffix (`build_service_segment_pattern`) to prevent DST overlap collisions.
  - Enforced strict 1-hour divisor validation (`60s–3600s` with `3600 % seg_dur == 0`) both in the React form (`ProcessConfigForm.validateConfig`, `DestinationPanel`) and in backend CRUD validation (`validate_and_sync_media_io_config`, HTTP `400`), preventing invalid configurations from ever being saved.
  - Added `10m` (`600s`) preset alongside `5m`/`15m`/`30m`/`60m`, live clock-cut boundary preview (`00:00, 00:30, 01:00…`), and `en`/`es`/`ca` i18n keys.

## [2.83.2] - 2026-12-01

### Changed
- **Standardized SSH Diagnostics CLIs in `bin/` (`bin/ffmpeg-gui-diagnose`, `bin/ffmpeg-gui-dbquery`, `backend/utils/cli_db.py`, `INSTALL.md`)**:
  - Replaced `backend/scripts/ffgui_diag.py` with executable `./bin/ffmpeg-gui-diagnose` alongside `./bin/ffmpeg-gui-admin`, backed by pure-stdlib helper `backend/utils/cli_db.py`.
  - Added `./bin/ffmpeg-gui-dbquery`, a stdlib-only direct SQLite query CLI (defaulting to strict read-only `mode=ro` against the auto-resolved active DB, supporting `--tables`, `--schema [TABLE]`, `--format {table,json,csv,raw}`, stdin queries, and `--write`).

## [2.83.1] - 2026-12-01

### Fixed
- **24/7 Segment Watcher Reattachment & Single-`REC` Invariant (`media_recording.py`, `process_manager.py`, `main.py`)**:
  - Restored `ServiceSegmentWatcher` via `attach_existing(started_at_ts=...)` inside `ProcessManager.reattach_process()` so live segmented recording services keep ingesting closed segments and enforcing FIFO `max_segments` across `ffmpeg-gui` service restarts.
  - Prevented Watchdog restarts from hijacking older segments back into `status='recording'` (timestamp cutoff via `_started_at_ns`, ready-path filtering, idempotent `segment_list` reads, and preventing `ready -> recording` downgrades).
  - Enforced a single active `recording` asset per service in `ServiceSegmentWatcher.poll_once()` via `_heal_stale_recordings` and added startup `reconcile_orphaned_recordings()` in `main.py`.
  - Inferred initial `media_kind` from file extension in `upsert_and_ingest_media_file()` so active `.mp3`/`.mp4` recordings display semantic `audio`/`video` types instead of `other` prior to `ffprobe`.

### Added
- **Read-Only SSH Diagnostics CLI (`backend/scripts/ffgui_diag.py`)**:
  - Added pure-stdlib Python diagnostics tool (`summary`, `media`, `services`, `storages`, `segments`) opening the active SQLite database in read-only mode without requiring `sqlite3` CLI or venv activation.

## [2.83.0] - 2026-12-01

### Added
- **Media Explorer Thumbnails, Server-Side Sorting, Folder Rows & Pagination (`media_manager.py`, `media_ingestor.py`, `media_routes.py`, `authz.py`, `media_recording.py`, `MediaKindThumbnail.tsx`, `MediaPaginationBar.tsx`)**:
  - Added self-contained per-storage thumbnail cache (`.ffmpeg_gui_thumbs/{asset_id}.jpg`) generated during `MediaIngestor.ingest_asset` or on demand via `GET /api/media/assets/{asset_id}/thumb` (Pillow for images onto neutral slate background, FFmpeg frame capture at `1s`/`0s` fallback for video).
  - Enforced zero-orphan thumbnail cleanup on asset deletion, bulk `purge-missing`, recursive folder deletion, FIFO segment pruning (`enforce_service_max_segments`), missing transition in `rescan_storage`, plus full orphan sweep `prune_orphan_thumbnails` during disk rescan.
  - Added `sort_by` (`name`, `date`, `size`, `kind`) and `sort_dir` (`asc`, `desc`) SQL ordering to `GET /api/media/assets`, defaulting to `name ASC`.
  - Added semantic SVG kind icons (`MediaKindThumbnail`, `FolderKindIcon`), direct subfolder & `..` parent navigation rows, and `MediaPaginationBar` (`10 / 15 / 25 / 50 / 100` items/page, default `15`, preferences stored in `localStorage`).

### Changed
- **Homogenized `MediaManagerView` and `MediaPickerModal`**:
  - Disabled recursive flattening by default (`includeSubfolders = false`) so directory hierarchy partitions storage cleanly unless recursive search is toggled on.
  - Clicking an asset card opens `MediaPreviewModal` directly across both views (removing the redundant `Inspect` button) while keeping secondary actions (`Download`, `Edit`, `Delete`, `Select`) click-isolated, with full `en`/`es`/`ca` i18n parity.

## [2.82.2] - 2026-11-30

### Fixed
- **Card I/O Summary Symmetry & Formatters (`formatters.ts`, `mediaHelpers.ts`)**:
  - Updated `formatInputDesc` and `formatOutputDesc` so managed `file` outputs (`media_folder_id` / `relative_path` / `filename_prefix` / `container`) render as clean output patterns (e.g. `FILE(recordings/feed_*.mp3)`) instead of `FILE(no path)`, while managed `file` inputs prioritize `relative_path` instead of exposing raw host absolute paths.
  - Added/updated card summaries for `hls` (`hls_stream_name`), `ndi` (`name`), `http_audio`, `icecast`, `whip`, `pipewire`, `alsa`, and `rtp`, and stripped embedded URL credentials (`user:pass@`) from card labels.
  - Shared `CONTAINER_EXTENSION_MAP` between `mediaHelpers.ts` and `formatters.ts` and added unit tests in `frontend/src/utils/__tests__/formatters.test.ts`.

## [2.82.1] - 2026-11-30

### Fixed
- **Audio-Only File Recording UX, Broadcast Recipe & Codec Compatibility (`mediaHelpers.ts`, `codecRecipeEvaluator.ts`, `DestinationPanel.tsx`, `ProcessConfigForm.tsx`)**:
  - Switched the recommended audio-only recording container to **MP3 Audio** (web-previewable and crash-safe) and moved **MKA** to the end without the `Recommended` tag; replaced the redundant per-container `✓ Crash-Safe` pill badge with a subtle general note clarifying all selectable recording containers are crash-safe.
  - Made the Broadcast Recipe card for `file` outputs context-aware of `hasVideo`, `isTask`, and the active container (`Ninguno (Solo Audio)` + container-matching audio codecs when audio-only).
  - Added container-to-audio-codec policy validation (`evaluateCodecRecipeStatus` + `resolveCompatibleAudioCodecForFileContainer`), automatically adapting incompatible non-`copy` audio codecs (e.g., `pcm_s16le` when switching from PipeWire/ALSA to `mp3`/`ogg`/`flac`/`aac`) and showing a 1-click incompatibility banner if an incompatible codec is configured manually.

## [2.82.0] - 2026-11-30

### Added
- **Media Manager Phase 2 — File I/O Integration, Segmented 24/7 Recording & Overlays (`media_recording.py`, `media_manager.py`, `media_routes.py`, `authz.py`)**:
  - Added `backend/core/media_recording.py` with `SEGMENT_CONTAINER_SPECS`, crash-safe segmented Service recording (`mp4_frag`, `mkv`, `mpegts`, audio-only `mka`, `mp3`, `ogg`, `flac`, `aac`), `ServiceSegmentWatcher` polling FFmpeg's `segment_list` CSV to ingest closed segments in real time and enforce FIFO `max_segments` retention, plus `upsert_and_ingest_media_file` for Task outputs.
  - Added `GET /api/media/assets/{asset_id}/summary` and `validate_and_sync_media_io_config` in `media_manager.py` + CRUD endpoints in `main.py` (`create_process`, `update_process`, `create_service`, `update_service`, `create_task`, `update_task`) enforcing CloudHub manual-path confinement to `Storage(type='media')` and asset reference tracking.
- **Media Picker & Dual-Mode Config UI (`MediaPickerModal.tsx`, `InputSourcePanel.tsx`, `DestinationPanel.tsx`, `FiltersFormSection.tsx`, `AdvancedFlagsFormSection.tsx`, `ProcessConfigForm.tsx`, `mediaHelpers.ts`)**:
  - Added `MediaPickerModal` (`selectAsset` and `selectFolder` modes) and dual `Media Manager | Manual Path` selectors across File Inputs, File Outputs, and Image Overlay Filters (with checkerboard alpha preview and `kindFilter="image"`).
  - Added Service 24/7 segmented recording controls (video/audio crash-safe container selector, segment duration presets, `max_segments` retention, stream-copy keyframe note, live pattern preview) and Task `timestamp` / `overwrite` collision toggle, plus `en`/`es`/`ca` i18n keys (`2395` parity).

### Changed
- **Service vs Task File I/O Semantics & Scheduler Overlap Guard (`ffmpeg_builder.py`, `process_manager.py`, `task_manager.py`, `scheduler.py`)**:
  - 24/7 Services automatically loop file inputs (`-stream_loop -1 -re`) and write crash-safe `-f segment` outputs guarded by `ServiceSegmentWatcher` lifecycle hooks in `ProcessManager`.
  - Scheduled/One-off Tasks execute file inputs as single-pass (applying `-re` only when writing to live streaming outputs), generate timestamped or overwritten outputs ingested via `MediaIngestor` on completion, and skip overlapping runs while advancing `next_run` in `Scheduler.poll_due_tasks`.
  - Preserved Rule XIII protection ensuring audio-only processes/recordings never inject `-map 0:v` preview arguments.

## [2.81.4] - 2026-11-30

### Fixed
- **CloudHub Proxy Static HTML/JS/CSS 404 Regression (`cloud_tunnel_client.py`)**:
  - Removed the `accept-ranges: bytes` check from `is_streaming_headers` in `CloudTunnelClient._handle_asgi_http`: Starlette `FileResponse`/`StaticFiles` includes `Accept-Ranges: bytes` on `index.html`, JS, and CSS bundles, which caused `v2.81.3` to send `index.html` as chunked `http_resp_start`/`http_resp_chunk` and skip CloudHub's `/proxy/{node_id}/` asset URL rewriting.
  - Buffered static responses now return as `http_resp` again while preserving chunked streaming for `audio/*`, `video/*`, `application/octet-stream`, `multipart/x-mixed-replace`, and `Content-Disposition: attachment` downloads.

## [2.81.3] - 2026-11-30

### Fixed
- **CloudHub Tunnel Upload `502` / WebSocket `1009` Disconnect (`cloud_tunnel_client.py`, `media_manager.py`, `media_routes.py`, `mediaHelpers.ts`)**:
  - Raised the outbound CloudHub tunnel client `websockets.connect(..., max_size=...)` from the `1 MiB` library default to `16 MiB` (`MAX_TUNNEL_WS_MESSAGE_BYTES`), preventing `1009 (message too big)` tunnel drops when forwarding base64-encoded request frames larger than ~750 KB.
  - Added `CLOUDHUB_SAFE_CHUNK_SIZE` (`512 KiB` raw / ~`683 KiB` base64 JSON frame) when `uploads/init` originates over CloudHub (`ctx.channel == "cloudhub"` or `server == ("cloudhub-tunnel", 0)`), keeping every upload chunk safely below reverse-proxy `1 MiB` frame/body limits even when the UI requests `2 MiB`.
  - Enabled chunked tunnel streaming (`http_resp_start`/`http_resp_chunk`) for `Content-Disposition: attachment` and `Accept-Ranges: bytes` responses (e.g., large image downloads/streams), and added abort-aware `500ms`/`1000ms` retry backoff in `uploadFileChunked`.

## [2.81.2] - 2026-11-30

### Fixed
- **Media Manager Active Storage Card Visual Highlight (`index.css`, `MediaManagerView.tsx`)**:
  - Added theme-aware `.glass-card.glass-card-active` styling in `index.css` so unlayered `.glass-card` border/background rules no longer override active storage selection styling across Tailwind v4 themes.
  - Added an active indicator dot, highlighted item badge, `aria-pressed`, and inactive opacity dimming on storage selector cards in `MediaManagerView` for clear toggle feedback.

## [2.81.1] - 2026-11-30

### Fixed
- **Media Manager Folder Deletion Stale-Selection 404 (`mediaHelpers.ts`, `MediaManagerView.tsx`)**:
  - Fixed a stale-closure bug in `MediaManagerView` where deleting the currently selected folder (or an ancestor folder) updated `selectedFolderId` asynchronously while `fetchAssets()` still requested the deleted `folder_id`, triggering `Failed loading media assets (404)`.
  - Added `resolveNextSelectedFolderId` (preferring the folder's `parent_id` as fallback on deletion) and centralized post-mutation refreshes through `refreshView` with `AbortController` cancellation on superseded asset queries.

## [2.81.0] - 2026-11-30

### Added
- **Media Manager — Phase 1 Core, Hybrid Catalog, Chunked Upload & Range Preview (`media_ingestor.py`, `media_manager.py`, `media_routes.py`, `MediaManagerView.tsx`, Schema `2.9.0`)**:
  - Added `media_folders` and `media_assets` tables (schema `2.9.0`) pairing real `Storage(type='media')` directories with indexed `ffprobe` metadata (`media_kind`, resolution, fps, codecs, audio channels/sample rate, bitrate, `has_alpha`, `browser_playable`, origin/creator tracking, and recording/in-use locks).
  - Auto-provisioned two non-deletable system root folders per Media Storage (`Local / Owner` preserving existing files in place, and `Shared / CloudHub` under `_cloudhub/`), strictly confined via `realpath` + `commonpath` traversal protection.
  - Added CloudHub-safe chunked upload protocol (`POST /api/media/uploads/init`, `PUT /chunk`, `POST /complete`, `DELETE`) using 2 MB chunks with `.part` orphan cleanup, plus HTTP `Range 206` byte-range preview streaming (`/stream`), downloads (`/download`), and incremental disk reconciliation (`POST /api/media/rescan`).
  - Wired `media` RBAC domain enforcement into `authz.py` with folder-level ownership hierarchy: `owner` holds total control over the hardware (`Local / Owner` immutable from CloudHub unless explicitly shared as `shared_read`), while CloudHub `media:admin` acts as top tenant authority inside `_cloudhub/`.
  - Added **Media Manager** sidebar view (`MediaManagerView.tsx`) with storage disk bars, folder tree, drag-and-drop chunked uploader (`MediaUploadModal`), native HTML5 video/audio/image preview + `ffprobe` inspector (`MediaPreviewModal`), folder/asset editors, and full `en`/`es`/`ca` i18n parity.

## [2.80.1] - 2026-11-30

### Fixed
- **`DateTime24hPicker` Select Width & Scheduling Row Proportions (`index.css`, `DateTime24hPicker.tsx`, `ServiceRestartTaskForm.tsx`, `ForgeBuildTaskForm.tsx`, `SchedulingFormSection.tsx`)**:
  - Added a scoped `select.select-compact` utility overriding the global `padding-right: 2.5rem !important` chevron rule and widened the `HH`/`MM` `<select>` controls to `76px` (`w-[156px] sm:w-[168px]` fixed width on the date input) so 2-digit hour/minute numbers render clearly without clipping.
  - Upgraded the task Trigger / Scheduling grids from 50/50 (`md:grid-cols-2`) to a 5/7 split (`md:grid-cols-12`, `md:col-span-5` + `md:col-span-7`) so one-shot date and time controls have ample horizontal room.

## [2.80.0] - 2026-11-30

### Fixed
- **Scheduled Tasks UTC Timezone Drift & `12:00:00 AM` Bug (`datetime_utils.py`, `main.py`, `dateTimeFormat.ts`)**:
  - Normalized incoming aware/offset datetimes (`schedule_datetime`, `duration_end_time`) to naive UTC on task create, update, preview, import, and backup restore, and enforced 4-digit year bounds (`2024–2099`).
  - Serialized all task, execution, log, export, and Forge schedule UTC datetimes with an explicit trailing `"Z"` so browsers never misinterpret naive UTC ISO timestamps as local midnight (`12:00:00 AM`) or drift hours on edit/save cycles.

### Changed
- **Unified 24-Hour Date/Time Formatting & Bounded Picker (`DateTime24hPicker.tsx`, `dateTimeFormat.ts`, `ScheduledTasks.tsx`, `SchedulingFormSection.tsx`, `ForgeBuildTaskForm.tsx`, `CompileConfirmModal.tsx`, `TasksDashboardCard.tsx`, `BuildProfileCard.tsx`, `RollbackConfirmModal.tsx`)**:
  - Replaced `hh:mm:ss AM/PM` (`toLocaleString()` / `toLocaleTimeString()`) displays across Tasks, Dashboard, and Forge with strict 24-hour `DD/MM/YYYY HH:mm[:ss]` / `HH:mm[:ss]` formatting.
  - Replaced raw `<input type="datetime-local">` inputs (which exposed browser AM/PM pickers and allowed 5-digit years like `20026`) with a bounded `<DateTime24hPicker />` component (`2024–2099` date picker + `00..23` / `00..59` 24-hour selects).

### Added
- **Service Maintenance Restart Pending-State Symmetry (`task_manager.py`, `main.py`, `ServiceRestartTaskForm.tsx`)**:
  - Added `target_mode: 'all_pending_restart' | 'selected'` and `only_if_pending_restart` safeguard to `system://service_restart`, automatically detecting services with `pending_changes` sorted sequentially by `startup_order` at execution time.
  - Enhanced `ServiceRestartTaskForm` with target mode selector (`All Pending Restart Services` vs `Selected Services`), service-type filter pills, `Pending only` filter toggle, one-click `+ Add pending` batch action, and `⚡ Pending` indicators across selector/cards/details.

## [2.79.1] - 2026-11-27

### Fixed
- **False SRT Caller / MediaMTX Port Collision Blocking Multi-Stream Publishing (`outputPortCollision.ts`, `ProcessConfigForm.tsx`, `port_validator.py`)**:
  - Updated `ProcessConfigForm` via pure helper `findOutputPortCollision` / `findNextAvailableOutputPort` so SRT `mode=caller` and MediaMTX SRT outputs never falsely collide when targeting the same host/port (e.g., multiple FFmpeg feeds publishing distinct `streamid` paths to `srt://127.0.0.1:8890`), while preserving real port collision checks for SRT `mode=listener` and UDP/RTP outputs.
  - Hardened `extract_ports_from_service` in `port_validator.py` so SRT inputs/outputs with `is_mediamtx=True` are never misclassified as local UDP listeners when `mode` is omitted.

## [2.79.0] - 2026-11-27

### Changed
- **2-Step Task Creation Picker Modal (`TaskTypePickerModal.tsx`, `ScheduledTasks.tsx`)**:
  - Replaced the legacy v1.x inline category tab strip inside `ProcessConfigForm` with a dedicated `TaskTypePickerModal` matching `ServiceTypePickerModal` in visual layout, cards grid, theme tokens, RBAC filtering, and keyboard/double-click workflow (`FFmpeg Media Task`, `Service Maintenance Restart`, and `Forge Nightly Build`).
  - Editing existing tasks opens the target form directly, while creating new tasks adds a `Change Type` back button in the modal header.

## [2.78.0] - 2026-11-27

### Added
- **Nightly / Deferred Forge Build Tasks (`system://forge_build`) (`forge_executor.py`, `task_manager.py`, `main.py`, `ForgeBuildTaskForm.tsx`, `ScheduledTasks.tsx`)**:
  - Extracted `execute_forge_build_pipeline` and `build_needs_recompile` so both manual Forge triggers and scheduled background tasks share atomic revision staging, rollback preservation, and CPU/IO throttling (`max_jobs`, `low_priority`, `clean`).
  - Added `system://forge_build` system task support in `TaskManager` with `all_pending` and `selected` target modes, `only_if_pending` skip-if-synced guard, clean abort propagation, and concise stage logging.
  - Added a **Forge Nightly Build** category tab in Scheduled Tasks alongside a **Schedule Nightly / Later** shortcut directly inside Forge's `CompileConfirmModal` and scheduled build chips on `BuildProfileCard`.

## [2.77.0] - 2026-11-27

### Added
- **Forge Atomic Revision Staging & 1-Level Binary Rollback (`forge_revisions.py`, `build_manager.py`, `main.py`, `RollbackConfirmModal.tsx`)**:
  - Builds now compile and install into isolated per-revision prefixes (`builds/<id>/revisions/rev_<ts>/`) instead of overwriting active binaries in place; running services keep active binaries intact until compilation succeeds.
  - Failed or aborted recompilations automatically remove the failed staging directory and preserve the previous `ready` build state and working binaries while recording `last_compile_error`.
  - Added `POST /builds/{build_id}/rollback` plus a diff-aware **Rollback Confirm Modal** showing active vs. backup component versions before restoring the previous binary, wiping temporary `src/`, and syncing the profile recipe.
- **Profile Divergence Detection & CPU/IO Build Throttling (`db.py` schema `2.8.0`, `CompileConfirmModal.tsx`, `forgeBuildHelpers.ts`)**:
  - Added `compiled_snapshot`, `previous_revision`, and `last_compile_error` columns to `software_builds` (with automatic backfill for existing `ready` compiled profiles).
  - Replaced the broken `window.confirm` compile prompt with a themed **Compile Confirm Modal** offering clean cancelation, CPU core limit (`-j1..N`), low CPU/disk priority (`nice +15` / `ionice` idle), clean compile toggle, and pending diff summary.
  - Parameterized `-j<N>` across `ffmpeg`, `icecast2`, and `pipewire` recipes so host broadcast encoders are protected from build saturation.

### Changed
- **Forge Profile Card Hierarchy & Safe Button Ordering (`BuildProfileCard.tsx`)**:
  - Displayed operational binaries in primary badges when `ready`, adding a compact pending-delta strip and subtle `Play` button pulse only when uncompiled changes or failures exist, and reordered buttons to `Validate` → `Default` → `Compile/Recompile` → `Rollback` → secondary tools.

## [2.76.0] - 2026-11-27

### Added
- **Symmetrical NVENC & VAAPI Host Hardware Introspection & Forge Smoke Validation (`hw_probe.py`, `ffmpeg.py`, `build_manager.py`, `BuildFormModal.tsx`, `ForgeView.tsx`)**:
  - Added timeless host GPU probing (`detect_host_nvenc_api_version` via `NvEncodeAPIGetMaxSupportedVersion` in `libnvidia-encode.so.1`, and `detect_host_vaapi_render_node` for Intel/AMD `/dev/dri/renderD*` nodes), exposed in `GET /system/capabilities` (`nvenc.api_version`, `vaapi.render_node`).
  - Updated `BuildManager.get_ffnvcodec_tag` and Forge `BuildFormModal` defaults to clamp `nv-codec-headers` selections automatically against the host driver's NVENC API ceiling without hardcoded driver tables.
  - Added symmetrical non-blocking pre-compile advisories in `BuildFormModal` for both **VAAPI** and **NVENC** (plus a 1-click compatible SDK tag switcher when the chosen `nv-codec-headers` tag exceeds host NVENC API support).
  - Added 1-frame runtime smoke encodes (`h264_nvenc` and `h264_vaapi` → `-f null -`) at the end of FFmpeg compilation and inside `GET /builds/{build_id}/validate` / `ForgeView` validation modal (`hw_checks`, `has_warnings`).

## [2.75.6] - 2026-11-27

### Fixed
- **Stale SRT `passphrase` / `pbkeylen` / `streamid` Leaks in MediaMTX Mode (`ffmpeg_builder.py`, `DestinationPanel.tsx`, `InputSourcePanel.tsx`)**:
  - Updated `_build_srt_url` to omit `passphrase` and `pbkeylen` query parameters when `is_mediamtx` is active so leftover Manual Direct SRT keys never trigger `ERROR:BADSECRET` handshakes against MediaMTX hubs.
  - Cleared incompatible stale fields (`passphrase`, `pbkeylen`, `streamid` when switching into MediaMTX Hub; MediaMTX credentials/peer refs when switching back to Manual Direct SRT) in both `DestinationPanel.tsx` and `InputSourcePanel.tsx`.
- **Live Source `-re` Guardrail When Editing Services (`ProcessConfigForm.tsx`, `AdvancedFlagsFormSection.tsx`)**:
  - Automatically resets `filters.advanced.realtime` back to `Auto` (`null`) when changing an existing service's primary input from a self-paced source (`file`, `lavfi_*`) to a live stream (`ndi`, `srt`, `decklink`, `alsa`, etc.).
  - Localized the `-re` control with semantic theme tokens and added an inline warning with a 1-click **Reset to Auto** button when `Always ON` is active on a live source.

### Changed
- **Context-Aware Codec Recipe Card Tone (`codecRecipeEvaluator.ts`, `DestinationPanel.tsx`)**:
  - Added read-only `evaluateCodecRecipeStatus` classification so the Broadcast Recipe card shows a calm emerald `Compatible` badge when selected video/audio codecs fit the destination, blue `Tip` for auto-converted/suboptimal choices, and reserves orange `Check codecs` solely for actual destination codec mismatches.

## [2.75.5] - 2026-11-26

### Changed
- **Unified Service Card & Preview Modal Action Controls (`ServiceLifecycleButtons.tsx`, `serviceActionStyles.ts`, `useProcesses.ts`)**:
  - Extracted `<ServiceLifecycleButtons />` and `getRestartButtonState` / `getReloadButtonState` helpers matching `FfmpegServiceCard` aesthetics across `IcecastServiceCard`, `MediaMtxServiceCard`, `PipeWireServiceCard`, and `DesktopServiceCard`, as well as `IcecastPreviewModal` and `MediaMtxPreviewModal`.
  - Fixed state priority so active `restarting` and `reloading` phases strictly override pending-change pulse animations immediately upon click and display spinning `<RefreshIcon />` indicators with translucent tinted borders instead of solid blocks.
  - Added visible click feedback (450 ms minimum spinner window) and a 1.8 s `RELOADED` checkmark acknowledgement (`reloadedAckIds`) in `handleReloadService` after `POST /reload` succeeds.

## [2.75.4] - 2026-11-26

### Changed
- **Icecast2 Fallback Mountpoint Selector (`IcecastConfigForm.tsx`, `icecastHelpers.ts`)**:
  - Replaced the free-text `fallback_mount` input with a conditional `<SearchableSelect />` listing only the other distinct mountpoints configured on the same Icecast server (excluding self).
  - The fallback selector and `fallback_override` auto-recovery toggle now appear only when multiple mountpoints exist (or an existing legacy fallback needs management).
  - Automatically cascades sibling `fallback_mount` updates on mountpoint rename and clears dangling `fallback_mount` references on deletion.

### Fixed
- **Federated Icecast Relay HTTP-First Default (`peer_manager.py`, `IcecastConfigForm.tsx`)**:
  - Exported `http_enabled` inside `_extract_service_protocols` for federated `icecast_server` catalog entries.
  - Updated the federated peer relay selector to prefer plain HTTP by default whenever HTTP is enabled on the peer (avoiding TLS mismatch errors on Icecast 2.3/2.4 relays and self-signed certs), enabling TLS automatically only when HTTP is disabled.

## [2.75.3] - 2026-11-26

### Fixed
- **Non-FFmpeg `start_process` Crash (`UnboundLocalError: copy`) (`process_manager.py`)**:
  - Removed a shadowed local `import copy` inside the FFmpeg branch of `ProcessManager.start_process` (already imported at module scope) that raised `UnboundLocalError` for `icecast_server`, `mediamtx_hub`, `pipewire_hub`, `desktop`, and `kiosk_browser` services when persisting `last_started_config`.
  - Added regression test `test_start_process_icecast_no_unbound_copy` in `backend/tests/test_service_reload.py` verifying full `start_process` execution for an `icecast_server` configured with a remote relay.

## [2.75.2] - 2026-11-26

### Fixed
- **False-Positive `PENDING REBOOT` on Existing Icecast2 & MediaMTX Services (`models.py`, `process_manager.py`)**:
  - Resolved effective build IDs (`software_build_id or ffmpeg_build_id or build_id`) in `Service.pending_change_mode` so re-saving `IcecastConfigForm`/`MediaMtxConfigForm` (which sends `ffmpeg_build_id` without repeating `software_build_id`) no longer looks like a software build change when the ID matches.
  - Normalized wildcard `bind_address` values (`None`, `""`, `"0.0.0.0"`, `"::"`) and Icecast mount default fields (`fallback_override`, `relay_enabled`) during config diffing so unchanged production instances deployed prior to `v2.75.0` stay clean (`mode: none`).
  - Refreshed `last_started_config` with `copy.deepcopy(media_proc.config)` in `ProcessManager.start_process` so runtime build-resolution metadata is captured accurately in the launched snapshot.

## [2.75.1] - 2026-11-26

### Added
- **Icecast2 Relay Authentication & Federated Peer Source Picker**:
  - Added optional **Username** (`relay_username`) and **Password** (`relay_password`, masked toggle & RBAC-redacted) fields per relay mountpoint in `IcecastConfigForm`. When only a password is supplied, `_build_icecast_relay_xml` automatically defaults `<username>` to `relay` and emits proper `<username>`/`<password>` XML tags for both Icecast 2.3/2.4/KH and Icecast 2.5+ `<upstream>` blocks.
  - Added **`Manual URL` | `Federated Peer`** switcher inside the relay configuration modal so operators can pull any Icecast mountpoint from another federated node (`/api/peers/remote-nodes`) with 3 `<SearchableSelect />` clicks (Peer → Icecast server → Mountpoint + TLS option).

## [2.75.0] - 2026-11-26

### Added
- **Icecast2 Remote Mountpoint Relays (`<relay>` Pull Support)**:
  - Added per-mountpoint **Feed from Remote Relay** (`relay_enabled`), **Remote Icecast Stream URL** (`relay_url`), and **On-demand** (`relay_on_demand`) toggles in `IcecastConfigForm` with `RELAY` mount badges.
  - Emits version-aware `<relay>` XML blocks in `_build_icecast_config_and_cmd` (`<server>/<port>/<mount>/<local-mount>` + optional credentials for Icecast 2.3/2.4/KH, and `<upstream type="normal"><uri>...</uri></upstream>` for Icecast 2.5+) alongside local `<mount>` fallback settings.
  - Filtered relay-fed mountpoints out of FFmpeg output destination selectors (`DestinationPanel`) while keeping them selectable as HTTP audio sources (`InputSourcePanel`).
- **Live Service Hot-Reload (`MediaMTX` & `Icecast2`)**:
  - Added `POST /processes/{id}/reload` and `POST /api/services/{id}/reload` (`operate` RBAC level) backed by `ProcessManager.reload_process`: atomically rewrites the active RAM configuration via `os.replace` on `ephemeral_configs[id]` (`mediamtx.yml` hot-watch for MediaMTX; `icecast.xml` + `SIGHUP` for Icecast2) and refreshes `last_started_config` without dropping active listeners or streams.
  - Added `Service.pending_change_mode` (`'none' | 'reload' | 'restart'`) classifying config changes so `MediaMtxServiceCard`, `IcecastServiceCard`, `MediaMtxPreviewModal`, and `IcecastPreviewModal` highlight the **`Reload`** (`PENDING RELOAD`) action for live-reloadable path/mount updates and reserve **`Restart`** (`PENDING REBOOT`) highlights for ports/bind/TLS/relay structural changes.
  - Added EN/ES/CA translations and unit tests in `test_icecast_service.py` and `test_service_reload.py`.

## [2.74.2] - 2026-11-25

### Changed
- **Audio Sync Card Separation & Terminology (`FiltersFormSection.tsx`, EN/ES/CA locales)**:
  - Separated **Audio Sync (`aresample`)** into its own standalone card above **Audio DSP & Levels** inside the Audio sub-tab so sound operators keep DSP controls cleanly isolated from FFmpeg clock/resampling settings.
  - Simplified labels to avoid redundant wording (`Audio Sync` / `Sincronización de Audio`, `Mode`, `Sample Rate (osr)`, `Min Drift (s)`, `Hard Trim (s)`, `Initial PTS (samples)`).

## [2.74.1] - 2026-11-25

### Fixed
- **Audio / Video Sync (`aresample`) Hidden on Audio-Only Services (`FiltersFormSection.tsx`)**:
  - Moved the **Audio / Video Sync (`aresample`)** configuration card (`Sync Mode`, `osr`, `min_comp`, `min_hard_comp`, `first_pts`) from the `video` sub-tab (`activeSubTab === 'video' && hasVideo`) to the top of the `audio` sub-tab (`activeSubTab === 'audio' && hasAudio`), making it accessible and revertible for audio-only services (such as `ALSA / PipeWire -> Icecast`) as well as video+audio services.

## [2.74.0] - 2026-11-25

### Added
- **Live Audio Clock Sync & Icecast AVIO Packet Flushing (`-flush_packets 1`, `aresample` `first_pts`, Live Audio Sync Banner)**:
  - **Automatic & Configurable AVIO Packet Flushing (`ffmpeg_builder.py`, `AdvancedFlagsFormSection.tsx`)**: Emits `-flush_packets 1` automatically for `icecast` outputs (preventing TCP burst batching and playout buffer starvation on low-bitrate audio streams) while exposing a 3-state `Auto / ON / OFF` selector in `AdvancedFlagsFormSection` (`filter_config.advanced.flush_packets`) so operators can also enable packet flushing on other live outputs (`srt`, `rtmp`, `udp`, `rtsp`, `whip`, `hls`) or override Icecast defaults.
  - **`first_pts` Support in `aresample` (`filter_graph.py`, `FiltersFormSection.tsx`)**: Added optional `first_pts` parameter handling (`mode == 'advanced'`) in `FilterGraphBuilder.build_audio_filters` and exposed it alongside `osr`, `min_comp`, and `min_hard_comp` in `FiltersFormSection` (pre-filling `0` when switching to Advanced Sync on new configs without altering existing DB configs).
  - **One-Click Live Audio Sync Recommendation (`ProcessConfigForm.tsx`)**: Displays a non-destructive recommendation banner when a live capture input (`alsa`, `pipewire`, `decklink`) feeds a live network output (`icecast`, `rtmp`, `srt`, `rtsp`, `whip`, `udp`, `hls`) with re-encoding enabled but without full clock-drift/buffer protection, applying `aresample=async=1:min_comp=0.01:min_hard_comp=0.1:first_pts=0` and boosting `thread_queue_size` to `4096` (on FFmpeg `< 9` builds) in one click.
  - Added EN/ES/CA localization keys under `forge` and `filters` and unit tests in `test_filter_graph.py` and `test_command_generator.py`.

## [2.73.0] - 2026-11-25

### Changed
- **Portal `<SearchableSelect />` Rollout — Phase 3 (`DesktopConfigForm`, `KioskConfigForm`, `FiltersFormSection`, `SettingsView`, Hardware & ALSA Mixer Cards)**:
  - Migrated the remaining dynamic service/storage/hardware selectors across the GUI for uniform portal dropdown behavior:
    - `DesktopConfigForm` (ALSA loopback subdevice with occupancy badges, PipeWire hub and target sink) and `KioskConfigForm` (virtual desktop service, browser build/binary, cache storage).
    - `FiltersFormSection` (overlay media storage) and `SettingsView` (log storage).
    - `AlsaAudioSettingsCard` (sound card selector and enumerated mixer/routing controls), `DecklinkSettingsCard` (physical card selector), `MagewellSettingsCard` (physical card selector), and `InboundKeysCard` (endpoint candidate selector).
  - Raised `SearchableSelect` portal `zIndex` to `10050` so dropdowns inside nested portal popups stack cleanly above parent overlays.

## [2.72.0] - 2026-11-25

### Changed
- **Portal `<SearchableSelect />` Rollout — Phase 2 (`frontend/src/components/source/InputSourcePanel.tsx`, `frontend/src/components/destination/DestinationPanel.tsx`)**:
  - Migrated dynamic input/output selectors in `InputSourcePanel` and `DestinationPanel` to `<SearchableSelect />` with `wrapLabels`, `maxDropdownWidth`, and `brand-lime` focus accents:
    - MediaMTX (SRT, RTSP, RTMP, HLS, WebRTC/WHIP) and Icecast local/federated remote peer selectors and stream path / mountpoint selectors (preserving resource lock badges and custom slug/mountpoint fallbacks).
    - PipeWire hub selectors and grouped monitor/virtual/remote AoIP sink selectors.
    - ALSA card and subdevice selectors, DeckLink device and format selectors, V4L2 device and resolution selectors, NDI source selector, Virtual Desktop selector, and Media/HLS storage volume selectors.

## [2.71.0] - 2026-11-25

### Changed
- **Portal `<SearchableSelect />` Rollout — Phase 1 (`SearchableSelect.tsx`, `searchableSelectHelper.ts`, Service/Task Modals, Engine Forms & Network Selectors)**:
  - Extended `SearchableSelect` with `wrapLabels`, `maxDropdownWidth` (dynamic viewport-clamped expansion for long descriptions/badges), `accent` (`orange` / `lime`), and native hover `title` tooltips on options.
  - Migrated Phase 1 dynamic/modal selectors: `BuildSdksModal`, `ProcessConfigForm` (FFmpeg build), `IcecastConfigForm` (engine build & log storage), `MediaMtxConfigForm` (release, HLS/log storages), `PipeWireConfigForm` (engine build, AES67 NIC with disabled/PTP badges, log storage), `BatchJobForm`, `ServiceRestartTaskForm`, `WatchdogFormSection` (backup service with loop-disabled items), `LifecycleFormSection` (log storage), and `NetworkInterfaceSelector`.

## [2.70.1] - 2026-11-25

### Fixed
- **Forge Version & Tag Selectors Overflow/Collapse Fix (`frontend/src/components/common/SearchableSelect.tsx`, `frontend/src/utils/searchableSelectHelper.ts`, `frontend/src/components/BuildFormModal.tsx`, `frontend/src/components/views/settings/SoftwareEngineCard.tsx`, `frontend/src/index.css`)**:
  - Replaced native `<select>` dropdowns in Forge (`BuildFormModal`: FFmpeg/engine tags, LibSRT tags, `ffnvcodec` headers, SDKs, build storage, NDI patches) and Settings (`SoftwareEngineCard`: MediaMTX official release tags) with a new portal-rendered `<SearchableSelect />` component.
  - Added viewport-aware auto-flip and `maxHeight` clamping (`computeDropdownPlacement`) via `createPortal(..., document.body)` so long tag lists never clip inside blurred/scrolling modals or collapse prematurely when opening near viewport edges, while providing live substring search and full keyboard navigation.
  - Removed legacy hardcoded `select option` styling (`padding: 12px`, `#1a1a1a`) from `frontend/src/index.css` so native `<select>` elements respect theme variables cleanly.

## [2.70.0] - 2026-11-25

### Added
- **Forge Build Recipe Cloning (`frontend/src/components/BuildProfileCard.tsx`, `frontend/src/components/views/ForgeView.tsx`, `frontend/src/components/BuildFormModal.tsx`)**:
  - Added a **Clone Recipe** action button on compiled build profile cards (restricted to Forge `admin` permission, aligned with RBAC create/import/export controls).
  - Clicking **Clone Recipe** opens `BuildFormModal` pre-populated with all options, version tags, SDK selections, storage target, and auto-clean preferences from the source profile and a unique default name (`<name> (Copy)`), submitting via `POST /builds` to create a fresh `pending` profile without modifying or overwriting the source binary.
  - Preserved cloned non-FFmpeg engine version tags (`icecast2`, `pipewire`, `mediamtx`, `kiosk_cog`) when initializing `BuildFormModal`, and added `en`, `es`, and `ca` translations (`forge.cloneRecipe`, `forge.cloneProfile`).

## [2.69.1] - 2026-11-25

### Fixed
- **FFmpeg 9+ `-thread_queue_size` Input Option Compatibility (`backend/core/builders/ffmpeg_builder.py`, `frontend/src/components/form/AdvancedFlagsFormSection.tsx`, `frontend/src/components/ProcessConfigForm.tsx`)**:
  - Probed `ffmpeg -hide_banner -h long` per binary `(path, mtime)` in `FFmpegCommandBuilder.supports_input_thread_queue_size` to detect FFmpeg 9.0+ builds where `-thread_queue_size` was removed as an input option (upstream commit `8d8c3fd8`).
  - Automatically omitted `-thread_queue_size` before inputs when running FFmpeg 9+ while preserving the configured setting on FFmpeg `<= 8.1` and in the database.
  - Displayed a localized informational notice under Queue Size (`-thread_queue_size`) in `AdvancedFlagsFormSection` when an FFmpeg 9+ build is active.

## [2.69.0] - 2026-11-25

### Changed
- **RBAC `manage` vs `admin` Capability Separation (`backend/core/authz.py`, `backend/main.py`, `frontend/src/utils/permissions.ts`, cards, views & modals)**:
  - Separated **`manage`** (*tune and edit existing resources*) from **`admin`** (*full lifecycle and structural control*) across Services, Scheduled Tasks, and Forge:
    - **Services & Scheduled Tasks**: `manage` allows editing parameters on existing services/tasks (audio/video filters, EQ, compression, gain, bitrates, destinations, cron schedules, and command preview) while blocking lifecycle mutations (**create**, **clone**, **copy as task/service**, **import**, **export**, **delete**, **clear task history**) and structural changes (**changing `service_type`**, **changing task type**, or **toggling audio-only ↔ video mode** via `has_video`/`has_audio` or `vcodec: 'none'`). Those operations now require **`admin`**.
    - **Forge**: `manage` allows editing existing build profiles, validating builds, and cleaning build sources; creating/importing/exporting/deleting profiles, setting the default build, managing SDKs, and managing system patches/dependencies now require **`admin`**.
  - Updated `ProcessConfigForm` to lock audio/video stream mode toggles with a localized tooltip when editing an existing service or task without `admin` permission, and updated all service cards, preview modals, `ScheduledTasks`, `ForgeView`, and `BuildProfileCard` to hide lifecycle/destructive controls below `admin`.
  - Added comprehensive backend authorization tests in `backend/tests/test_edge_authz.py` covering `manage` vs `admin` lifecycle routes and structural guards.

## [2.68.1] - 2026-11-24

### Fixed
- **Log Rotation, Icecast Timestamped Archives & tmpfs Pressure Guardrail (`backend/core/task_manager.py`, `backend/core/process_manager.py`, `backend/main.py`)**:
  - Updated `_execute_log_rotate` to recognize Icecast `<logarchive>1</logarchive>` timestamped files (`access.log.YYYYMMDD_HHMMSS` / `error.log.YYYYMMDD_HHMMSS`), delete 0-byte `ENOSPC` leftovers, enforce `rotation_backup_count` per stream prefix, and compress archives automatically on small volumes (`<= 512 MB` tmpfs) or `>= 70%` disk usage.
  - Added safe atomic rotation (`_rotate_active_file`) with `.1 -> .2 -> ...` shifting for process/sidecar logs, `.rot_tmp` cleanup on `ENOSPC`, and emergency in-place truncation if rotation fails due to full disk.
  - Added real-time log size rotation and truncation (`_rotate_or_truncate_active_process_log`) to FFmpeg `ProcessManager._log_reader`, and fixed `_file_log_tailer` continuous line-flood detection.
  - Added `_enforce_log_storage_quota` (`>= 80%` high watermark pruning oldest archives down to `75%`; `>= 92%` emergency in-place active log truncation) plus a lightweight 15-minute `log_pressure_monitor_loop` started on server boot.

## [2.68.0] - 2026-11-19

### Added
- **Hardware & Signal I/O Extraction (`frontend/src/components/views/HardwareIOView.tsx`, `frontend/src/components/Sidebar.tsx`)**:
  - Extracted ALSA Mixer & Devices, Blackmagic DeckLink, and Magewell capture/driver controls out of `SettingsView.tsx` into a dedicated `Hardware & I/O` view with level-aware `monitor`/`operate`/`manage` controls.
- **Fine-Grained CloudHub Authorization Enforcement (`backend/core/authz.py`, `backend/core/cloud_tunnel_client.py`, `backend/main.py`, `backend/core/websocket_subscription_hub.py`)**:
  - Advertised `authz_claims` tunnel capability and verified HMAC-SHA256 `X-CloudHub-Authz-Claims` assertions over the reverse tunnel.
  - Added HTTP, WebSocket, telemetry filtering, configuration redaction, dependency-driven downward `monitor` cascades, and VNC `view_only` input blocking on `/ws/desktop/{service_id}/vnc`.
- **Authorization-Aware Edge UI (`frontend/src/utils/permissions.ts`, `frontend/src/components/common/PermissionLevelBadge.tsx`, views, service cards & preview modals)**:
  - Filtered sidebar navigation, dashboard API calls, service/task/forge/settings controls, `noVNC` `viewOnly` mode, Icecast `/admin/` link, MediaMTX publish credentials, Kiosk cache clear, and PipeWire matrix reconciliation based on `/api/auth/status` capability claims.
- **CloudHub Chunked Streaming & Internal Icecast Reverse Proxy (`backend/core/cloud_tunnel_client.py`, `backend/main.py`, `backend/requirements.txt`, `frontend/src/components/modals/`)**:
  - Added chunked HTTP streaming and cancellation over the CloudHub reverse tunnel, unlocked live MJPEG previews through tunnels, added async `httpx` internal Icecast reverse proxying for live status iframes and HTML5 audio playback, and resolved real `primary_ip` on copied modal URLs.

### Changed
- **Public Documentation & Release Screenshots (`README.md`, `INSTALL.md`, `docs/assets/`)**:
  - Refreshed screenshots (`screenshot1`, `2`, `4`, `6`, `8`, `10`, `24`, `25`), added new screenshots (`screenshot26` Maintenance Restart modal, `screenshot27` Watchdog & In-Band Signal tab, `screenshot28` Prometheus Exporter), fixed README section numbering, and updated feature/installation docs.

## [2.67.3] - 2026-11-16

### Fixed
- **PipeWire Sink & Remote Sink Selector Resolution (`frontend/src/components/source/InputSourcePanel.tsx`, `frontend/src/components/destination/DestinationPanel.tsx`, `frontend/src/components/forms/PipeWireConfigForm.tsx`)**:
  - Prioritized `config.pipewire_config.{virtual_sinks, remote_sinks}` over stale empty `[]` root arrays when resolving PipeWire Hub sinks in input/output selectors (preventing JavaScript's truthy `[] || [...]` from hiding newly imported `remote_sinks`).
  - Added numeric `Number(id)` matching with fallback to `pipewire_service_id` and `pipewireHubs[0]` when switching an existing service to PipeWire input/output.
  - Synchronized root `virtual_sinks` and `remote_sinks` alongside `pipewire_config` on `PipeWireConfigForm` submission.

## [2.67.2] - 2026-11-13

### Added
- **Watchdog Mode Indicators & Backup Badge (`frontend/src/components/cards/{FfmpegServiceCard,UnifiedServiceCard}.tsx`, `frontend/src/components/views/ServicesView.tsx`)**:
  - Updated the `WATCHDOG` card badge to render when either process watchdog or any in-band signal sensor is active, displaying compact mode icons (`ShieldIcon`, `🔇`, `⬛`, `❄️`) before the `WATCHDOG` label with a full tooltip breakdown.
  - Added a compact truncated `🔁 <BackupName>` badge on FFmpeg service cards configured with `activate_backup` failover.

## [2.67.1] - 2026-11-13

### Fixed
- **Watchdog UI & Failover Candidate Guardrails (`frontend/src/components/form/WatchdogFormSection.tsx`, `backend/main.py`, `frontend/src/locales/{en,es,ca}.json`)**:
  - Disabled the `AND / OR` trigger logic selector (defaulting to `OR`) when fewer than 2 signal sensors are active (including audio-only services).
  - Restricted signal-watchdog backup service candidates to `ffmpeg_stream` services in both UI and backend validation (`_validate_signal_watchdog_config`), excluding hubs, Icecast, MediaMTX, Desktop, and Kiosk services.
  - Marked any service that already uses the currently edited service as its backup as `disabled` in the backup selector dropdown to prevent circular failover loops at the UI level.

## [2.67.0] - 2026-11-13

### Added
- **In-Band Signal Watchdog & Continuity Failover (`backend/core/filter_graph.py`, `backend/core/process_manager.py`, `backend/core/notification_manager.py`, `backend/core/prometheus_exporter.py`, `backend/main.py`)**:
  - Added pass-through FFmpeg signal detectors (`silencedetect`, `blackdetect` with `metadata=mode=print` real-time events, and `freezedetect`), automatically bridging hardware-accelerated pipelines (VAAPI/NVENC/QSV) via `hwdownload,format=nv12` / `hwupload` and skipping sensors on `Stream Copy`.
  - Added real-time `stderr` event parsing and `OR`/`AND` anomaly evaluation with recovery hold-off hysteresis in `ProcessManager`, supporting `alert_only`, `restart_self`, and `activate_backup` reactions via `DependencyManager` `failover:<id>` leases with 1-hop anti-cascade protection.
  - Added coalesced email alerts (`notify_signal_alarm` / `notify_signal_recovery`) and Prometheus gauge `ffmpeg_gui_service_signal_alarm{id,name,type}`.
  - Added API cycle/self-reference validation, `backup_service_name` re-linking during JSON Backup/Restore, and dangling reference cleanup on service deletion.
- **Dedicated Watchdog Tab & Service Alarm Badges (`frontend/src/components/form/WatchdogFormSection.tsx`, `frontend/src/components/ProcessConfigForm.tsx`, `frontend/src/components/cards/{FfmpegServiceCard,UnifiedServiceCard}.tsx`, `frontend/src/locales/{en,es,ca}.json`)**:
  - Added a dedicated `Watchdog` tab between `General` and `Input` consolidating process crash-recovery controls (moved from `LifecycleFormSection`) and conditional in-band signal sensors.
  - Added pulsing `SIGNAL ALARM` badges on service cards with tripped sensor indicators.

## [2.66.0] - 2026-11-13

### Added
- **Multi-NIC / Multi-Subnet Discovery Beacon (`backend/core/discovery_beacon.py`)**:
  - Added `get_advertisable_interfaces()` and `_is_virtual_or_ignored_iface()` to enumerate all active physical/VLAN/LAN-bridge IPv4 interfaces with netmask, MAC address, and default-gateway flag while filtering loopback, container, hypervisor, and VPN virtual adapters (`lo`, `docker*`, `veth*`, `virbr*`, `br-<hex>`, `tun*`, `wg*`, `tailscale*`, etc.).
  - Extended beacon JSON payload with the backward-compatible `"ips"` list while preserving `"ip"` and `"web_url"` for legacy scanners.
  - Updated `DiscoveryBeaconService.send_beacon()` to emit passive broadcasts to every active subnet's directed broadcast address in addition to `255.255.255.255`, while keeping `DISCOVER_QUERY` replies unicast to the requesting scanner.

## [2.65.0] - 2026-11-13

### Changed
- **AoIP Profile Gating & Broadcast Standard Naming (`frontend/src/components/forms/PipeWireConfigForm.tsx`, `frontend/src/locales/{en,es,ca}.json`)**:
  - Disabled `Audinate Dante / AES67 (Strict)` when the selected NIC lacks a hardware PTP clock (`ptp_support !== 'hardware'`), automatically switching to `Broadcast / AES67 (Standard)` when changing to a non-PHC NIC.
  - Renamed the `ravenna` profile title to `Broadcast / AES67 (Standard)` with updated descriptions covering Ravenna, AES67 standard devices, and receiving (RX) Audinate Dante AES67 streams.

### Fixed
- **Dante / AES67 Hardware TX Silence & DSCP (`backend/core/pipewire_config.py`)**:
  - Set `sess.latency.msec = 3` (configurable via `tx_latency_ms`) on `libpipewire-module-rtp-sink` instead of inheriting the ~171 ms RX jitter buffer, eliminating excessive RTP timestamp presentation offsets rejected by Dante hardware receivers (e.g., AEQ).
  - Emitted `net.dscp = 46` (EF) on `libpipewire-module-rtp-sink` and clamped `default.clock.min-quantum = 32` when `1ms` AES67 packetization is active.
- **PTP `UNCALIBRATED` False Positive on Long-Running Nodes (`backend/core/aoip_discovery_supervisor.py`)**:
  - Expanded `_run_ptp_monitor` log tail window dynamically (up to 8 MB or until `--- PTP4L` boundary / role transition) when >64 KB of `rms` telemetry lines push the `UNCALIBRATED to SLAVE` line out of the initial 64 KB tail.
- **CloudHub Reverse Tunnel `1009` Disconnect Guard (`backend/core/cloud_tunnel_client.py`)**:
  - Added a `MAX_TUNNEL_FRAME_BYTES` (`15_500_000`) guard in `_handle_asgi_http` (returning `413 Payload Too Large`) and `_handle_asgi_ws_open` (closing only the oversized virtual stream with `ws_close` `1009`) to prevent crashing the multiplexed CloudHub WebSocket tunnel.

## [2.64.13] - 2026-11-12

### Fixed
- **Non-Root `/dev/ptp*` Hardware Clock Access (`scripts/setup-system-capabilities.sh`, `uninstall.sh`)**:
  - Installs `/etc/udev/rules.d/99-ffmpeg-gui-ptp.rules` (`SUBSYSTEM=="ptp", KERNEL=="ptp[0-9]*"`, `GROUP="ffmpeg-gui"` / `MODE="0660"`) and triggers `udevadm` so both `ptp4l` and PipeWire `PTP0-Driver` can open hardware `/dev/ptpX` clocks without running as `root` or requiring `CAP_DAC_OVERRIDE`.
  - Cleans up `/etc/udev/rules.d/99-ffmpeg-gui-ptp.rules` during system service uninstallation (`uninstall.sh`).

## [2.64.12] - 2026-11-12

### Fixed
- **Dante RTP Dynamic Payload Type Alignment (`backend/core/pipewire_config.py`)**:
  - Explicitly emits `rtp.payload = 96` (or `sink.rtp_payload` override) in `libpipewire-module-rtp-sink` `stream.props` for the `dante` profile, matching Dante Virtual Soundcard (`RTP/AVP 96`) instead of PipeWire's default `127`.
- **PTP4L Log Tail Session Boundary (`backend/core/aoip_discovery_supervisor.py`)**:
  - Extracted `_parse_ptp4l_log_lines` and stopped backward log scanning at `--- PTP4L` launch/restart markers so stale BMCA roles, `rms` reports, and master clock identities from previous runs never bleed into the freshly restarted session's discovery status.

## [2.64.11] - 2026-11-12

### Fixed
- **Unique AES67 SDP Session IDs (`o= <sess-id>`) Across Multi-Stream & Multi-Host Fleets (`backend/core/pipewire_config.py`)**:
  - Added deterministic, collision-guarded 31-bit positive `sess.id` derivation (`PipeWireConfigGenerator.get_rtp_session_id`) scoped by host identity (`EUI-64`, `source.ip`) and stream tuple (`service_id`, `sink_id`, `sink_index`, `dest_ip`, `dest_port`), along with positive 31-bit `sess.version` per generation.
  - Prevents PipeWire from assigning identical fallback `<sess-id>` values when multiple `libpipewire-module-rtp-sink` streams initialize in the same second with `rtp.ntp = 0`, which caused RFC 4566 `o=` collisions in Dante Controller (collapsing multiple buses down to only the last announced stream).

## [2.64.10] - 2026-11-12

### Fixed
- **AES67 / Dante SDP & PTPv2 Clock Compliance (`backend/core/pipewire_config.py`, `backend/core/process_manager.py`)**:
  - Replaced unrecognized `sess.mediaclk = "direct=0"` with PipeWire's actual `sess.ts-offset = 0`, `device.api = "aes67"`, and `rtp.ntp = 0` properties so SAP SDP announcements properly emit `a=mediaclk:direct=0` instead of random 32-bit offsets.
  - Enabled live PTP Grandmaster clock identity resolution in PipeWire via `ptp.management-socket` (`ptp4lro_{id}.uds`) on `libpipewire-module-rtp-sap` and `rtp.fetch-ts-refclk = true` on `libpipewire-module-rtp-sink`, ensuring `a=ts-refclk` dynamically advertises the active network Grandmaster (e.g., AEQ hardware) instead of a local fallback ID.
  - Fixed `PipeWireConfigGenerator.get_canonical_eui64` to reject IPv4 strings (preventing decimal IP octets like `192.168.100.154` from being formatted into bogus `19-21-68-FF-FE-10-01-54` MACs) and read the NIC hardware MAC from `/sys/class/net/<iface>/address`.
  - Pre-spawns managed `ptp4l` before PipeWire startup (waiting briefly for `ptp4lro_{id}.uds` socket readiness) and enables PipeWire `PTP0-Driver` (`clock.interface`) + `aes67.driver-group = "pipewire.ptp0"` automatically when hardware PTP timestamping (`/dev/ptpX`) is detected.

## [2.64.9] - 2026-11-11

### Fixed
- **Dante BMCA Backup Default Priority & Legacy UI State (`backend/core/pipewire_config.py`, `frontend/src/components/forms/PipeWireConfigForm.tsx`, `frontend/src/components/cards/PipeWireServiceCard.tsx`, `frontend/src/components/modals/PipeWirePreviewModal.tsx`)**:
  - Updated Dante BMCA backup master default `priority1` from `240` to `253` after wire verification against AEQ hardware (`priority1 = 249`), ensuring Linux backup nodes yield gracefully to standard Dante consoles (`247-252`) while assuming Grandmaster only when no hardware clock is active (outranking passive `254` clients).
  - Fixed `PipeWireConfigForm` state initialization and toggle logic so opening services with missing `priority1` or legacy DB values (`128` while backup mode was disabled) resolves cleanly to `254` / `253` without leaking `128` when enabling BMCA backup mode.
  - Localized Dante `priority1` helper strings in `en.json`, `es.json`, and `ca.json`.
- **SAP Radar Table Column Density & Badge Wrapping (`frontend/src/components/modals/PipeWirePreviewModal.tsx`)**:
  - Folded stream `Origin` IP as a compact subtitle beneath `Multicast Endpoint` and enforced `whitespace-nowrap inline-flex items-center` on all `Status` and `Action / State` pills/buttons so badges never wrap or clip across multiple lines.

## [2.64.8] - 2026-11-11

### Added
- **PTP4L Free-Running Calibration vs Uncalibrated State Semantics (`backend/core/aoip_discovery_supervisor.py`, `frontend/src/components/modals/PipeWirePreviewModal.tsx`)**:
  - Differentiated continuous calibration in software timestamping mode (`free_running 1`) as an active healthy state (`CALIBRATING` in emerald/green) rather than an alarming error condition (`UNCALIBRATED` in amber).
  - Added discreet clock operating mode badges (`SW · Free-Running` vs `HW · PHC`) on the local PTP status badge in `PipeWirePreviewModal`.
- **Dedicated Status Column in SAP Radar Stream Table (`frontend/src/components/modals/PipeWirePreviewModal.tsx`)**:
  - Extracted inline stream status badges (`Active` / `Waiting`) from the description/session name cell into a dedicated `Status` column, maintaining visual consistency with all other modal tables.
- **Dynamic Real-Time PTP Role Telemetry on Service Cards (`frontend/src/components/cards/PipeWireServiceCard.tsx`, `backend/main.py`)**:
  - Replaced static `PTP Master (prio ...)` badge on PipeWire service cards with a reactive, compact badge displaying real-time PTP status (`PTP: SLAVE`, `PTP: CALIBRATING`, `PTP: MASTER`, etc.) with semantic status colors.

### Changed
- **Dante Profile BMCA Backup Master Architecture (`backend/core/pipewire_config.py`, `frontend/src/components/forms/PipeWireConfigForm.tsx`, locales `en.json`, `es.json`, `ca.json`)**:
  - Reformed `force_local_master` in Dante profile: replaced restrictive `serverOnly 1` with `serverOnly 0` and `clientOnly 0`, transforming the node into a true IEEE 1588 BMCA Backup Master.
  - Unlocked `Priority 1 (BMCA)` input field when backup master is active, defaulting to lower-priority fallback `240` (instead of locked `128`), allowing the node to act as Grandmaster when hardware consoles are off and automatically yield back to SLAVE when a hardware console (AEQ/Yamaha) powers on.
  - Updated localized descriptions and warnings to clearly reflect BMCA backup behavior.

### Fixed
- **Host System Clock Protection Against Arbitrary PTP Epochs (`backend/core/pipewire_config.py`, `backend/core/process_manager.py`, `backend/tests/test_pipewire_process.py`)**:
  - Enforced `free_running 1` for software timestamping (`-S`), preventing `ptp4l` from attempting to step/slew the Linux host `CLOCK_REALTIME` and eliminating timescale collisions and `Invalid argument` errors with legacy 1970 ARB hardware clocks.
  - Completely stopped spawning `phc2sys -s <iface> -c CLOCK_REALTIME` in slave mode, ensuring host OS system time (NTP / `systemd-timesyncd`) is never disrupted by AoIP networks.

## [2.64.7] - 2026-11-10

### Fixed
- **ptp4l Servo Jump Hair-Trigger & Announce Timeout Flapping (`backend/core/pipewire_config.py`, `backend/tests/test_pipewire_config.py`)**:
  - Replaced runtime `step_threshold 1.0` with standard `step_threshold 0.0` and explicit `first_step_threshold 0.00002`: prevents `pi.c` from transitioning to `SERVO_JUMP` and dispatching `EV_SYNCHRONIZATION_FAULT` whenever transient network jitter spikes offset above 1 second during active sync.
  - Added `sanity_freq_limit 0` to disable false-positive `clockcheck` resets caused by software timestamping context switching.
  - Increased `announceReceiptTimeout` from default 3 to 6 to eliminate spurious `ANNOUNCE_RECEIPT_TIMEOUT_EXPIRES` resets on standard Linux networks.

## [2.64.6] - 2026-11-10

### Fixed
- **Persistent PTP4L Role Tracking & Active RMS Metric Calibration (`backend/core/aoip_discovery_supervisor.py`, `backend/tests/test_aoip_discovery_supervisor.py`)**:
  - Expanded `ptp4l` log inspection tail from 8 KB to 64 KB and implemented `self._last_ptp4l_role` state persistence across discovery loops.
  - Resolves UI getting permanently trapped in `INITIALIZING` on long-running nodes when initial transition messages (`to UNCALIBRATED`, `to SLAVE`) scroll beyond the tail buffer while continuous `rms ... max ... freq ... delay ...` lines are active.
  - Automatically identifies active servo tracking (`rms` metrics) as `UNCALIBRATED` (or preserved `SLAVE`) instead of defaulting to `INITIALIZING`.
- **Restoration of Default free_running 0 for Active Clock Steer & SLAVE Transition (`backend/core/pipewire_config.py`, `backend/tests/test_pipewire_config.py`)**:
  - Re-established `free_running 0` by default in `generate_ptp4l_config`: in `linuxptp`, setting `free_running 1` invokes `clock_no_adjust()` which perpetually reports `SERVO_UNLOCKED`, permanently barring `ptp4l` from ever firing `EV_MASTER_CLOCK_SELECTED` and locking to `SLAVE`.
  - When synchronizing to peer master nodes or AES67 Grandmasters on current epoch (such as `test3` with ~150 ms offset), `free_running 0` combined with `step_threshold 1.0` enables immediate locking into `SLAVE` without `Invalid argument` errors.

## [2.64.5] - 2026-11-10

### Fixed
- **Conditional free_running in Software Timestamping Client Nodes (`backend/core/pipewire_config.py`, `backend/tests/test_pipewire_config.py`)**:
  - Automatically activates `free_running 1` in `ptp4l.conf` specifically when running in software timestamping mode (`ts_mode == "software"`) as a client/slave node (`client_only == 1`).
  - Resolves `failed to step clock: Invalid argument` error caused by Linux kernel safety limits (`MAX_PAST_SECS / MAX_FUTURE_SECS = 1000 days`) when receiving PTP broadcasts from Grandmasters operating on arbitrary or 1970 relative epochs (e.g. legacy broadcast matrices / AEQ consoles).
  - Preserves host system clock (`CLOCK_REALTIME`) integrity at the current date (avoiding certificate and systemd corruption) while enabling `ptp4l` to achieve clean, stable `SLAVE` state via BMCA.
  - Leaves `free_running 0` intact for all hardware timestamping NICs (disciplining isolated `/dev/ptp0` hardware crystals) and for local PTP Masters.

## [2.64.4] - 2026-11-10

### Fixed
- **PipeWire ptp4l Slew-Rate Saturation & Synchronization Fault Oscillation (`backend/core/pipewire_config.py`, `backend/tests/test_pipewire_config.py`)**:
  - Added `step_threshold 1.0` to the global configuration template of `ptp4l` daemon.
  - Resolves infinite oscillation between `SLAVE` and `UNCALIBRATED` caused by `linuxptp`'s default `step_threshold 0.0`: when large initial epoch offsets exist (e.g. TAI epoch vs local clock), the servo maxed out frequency slew at `+100000000 ppb` (+10%), tripping internal sanity checks (`clockcheck: clock jumped forward or running faster than expected!`) and throwing `SYNCHRONIZATION_FAULT`.
  - Enables instantaneous one-shot clock step on cold start while preserving microsecond-accurate slewing during continuous sync.

## [2.64.3] - 2026-11-10

### Fixed
- **Strict PTP Grandmaster Detection & Slave Packet Discrimination (`backend/core/network_inspector.py`, `backend/core/aoip_discovery_supervisor.py`)**:
  - Excluded `Delay_Req` (`msg_type = 0x1`) from `probe_network_ptp_master`: client nodes in E2E delay mode (`clientOnly 1`) periodically transmit `Delay_Req` packets to multicast `224.0.1.129`, which were mistakenly being identified as Grandmasters by peering slave nodes (`test1` and `test3` seeing each other).
  - Restricted PTP master detection strictly to true Master broadcasts: `Announce` (`0xB` on port 320) and `Sync` (`0x0` on port 319).
  - Enhanced Grandmaster Identity resolution: parses `grandmasterIdentity` from body octets 53..60 of IEEE 1588 Announce frames.
  - Linked `ptp4l` log parser directly to BMCA selection (`selected best master clock <clock_id>` and `new foreign master`), binding the discovered Clock ID to the daemon's active clock choice.
  - Stabilized telemetry persistence: prevents aging out or clearing `source_ip` and `clock_identity` while `ptp4l` remains actively synchronized in `SLAVE` or `UNCALIBRATED` state, eliminating cyclical jumping to `Searching Grandmaster...`.

## [2.64.2] - 2026-11-10

### Fixed
- **PipeWire AoIP PTP Dynamic Status Synchronization & Contract Alignment (`frontend/src/components/modals/PipeWirePreviewModal.tsx`, `backend/core/aoip_discovery_supervisor.py`, `backend/core/network_inspector.py`)**:
  - Resolved contract mismatch where backend emitted `local_ptp4l_role` and `source_ip` while UI inspected `state` and `grandmaster_ip`, causing blind fallbacks to `MASTER` and `Local Node` when PTP was enabled.
  - Normalized telemetry keys in `AoIpDiscoverySupervisor.get_discovery_status()` (`state`, `local_ptp4l_role`, `grandmaster_ip`, `source_ip`).
  - Added extraction of Grandmaster `clock_identity` (EUI-64) directly from network PTPv2 announce/sync headers in `probe_network_ptp_master`.
  - Upgraded `_run_ptp_monitor` in `AoIpDiscoverySupervisor` to parse all linuxptp port states (`MASTER`, `SLAVE`, `UNCALIBRATED`, `PASSIVE`, `LISTENING`, `FAULTY`, `INITIALIZING`) and trigger immediate WebSocket graph invalidation on state changes.
  - Eliminated hardcoded `MASTER` fallback in UI: displays accurate real-time state with dynamic semantic colors (`MASTER` in purple, `SLAVE` in emerald green, `UNCALIBRATED` in amber, `LISTENING` in cyan, `FAULTY` in red, `INACTIVE` in zinc), resolving Dante slave mode (`clientOnly 1 · Priority 254`) confusion.
  - Added i18n localization keys (`ptpSearching`, `ptpLocalNode`, `ptpMasterDisabled`) across English, Spanish, and Catalan locales.

## [2.64.1] - 2026-11-10

### Changed
- **PipeWire Active Graph Links Table Cleanup (`frontend/src/components/modals/PipeWirePreviewModal.tsx`)**:
  - Removed internal numerical `Link ID` column from the *Active Graph Links (pw-dump)* table under the Links & Routes tab.
  - Aligned presentation with human-readable node and port names, source-to-target routing directions, and connection states.

## [2.64.0] - 2026-11-10

### Removed
- **PipeWire Meter Collector & Parasitic Subprocess Monitoring (`backend/core/pipewire_meter_collector.py`, `backend/main.py`, `backend/core/websocket_subscription_hub.py`, `backend/core/process_manager.py`)**:
  - Completely decommissioned `PipeWireMeterCollector` and its ephemeral WebSocket endpoint `/ws/pipewire/meters/{service_id}`.
  - Eliminated the risk of fork cascades and graph pollution from background `pw-record` capture clients, restoring clean, zero-overhead PipeWire operations.

### Changed
- **PipeWire Audio Nodes Table Optimization (`frontend/src/components/modals/PipeWirePreviewModal.tsx`)**:
  - Removed canvas VU meter and Level column from the Audio Nodes table.
  - Retained the removal of the redundant numeric `#ID` column, giving primary focus to `Node / Entity Name`, `Media Class`, `State`, `Format`, and `Description`.

## [2.63.1] - 2026-11-10

### Fixed
- **PipeWire Audio Node VU Meters Vertical ALSA-Style Realignment (`frontend/src/components/modals/PipeWirePreviewModal.tsx`)**:
  - Homogenized audio node VU meter visual design with the established vertical stereo LED meter design from the ALSA settings card (`AlsaAudioSettingsCard.tsx`).
  - Switched from horizontal bars to compact vertical stereo LED bars (`width={16} height={22}` inside `w-6 h-6 rounded bg-black/90` border box), displaying green-to-amber-to-red vertical gradients.
  - Eliminated dead black placeholder boxes: every node in the graph mounts an HTML5 `<canvas>` initialized with dimmed resting tracks, seamlessly lighting up when real-time peak audio telemetries arrive.
- **PipeWire Audio Capture Resolution & Target Fallbacks (`backend/core/pipewire_meter_collector.py`)**:
  - Resolved zero-activity / black meter issue where overly restrictive eligibility checks (`state == "running" and linked_node_ids > 0`) dropped landing sinks (`remote_sinks`), virtual buses (`aes_bus_1`), and audio streams in `idle` or internal routing states.
  - Relaxed collector eligibility to actual audio endpoints (`Audio/Sink`, `Audio/Source`, `Stream/Output/Audio`).
  - Implemented strict anti-recursion filtering (`_is_audio_node`): explicitly blocks `pw-record`, `pw-cat`, `pw-meter-collector`, and `Stream/Input/Audio` (capture consumers) to prevent infinite recursive fork cascades where meter processes spawned meters on themselves.
  - Added hard cap guardrail (`MAX_CONCURRENT_METERS = 12`) and immediate process kill on rejected candidate targets.
  - Implemented prioritized target resolution for `pw-record`: automatically applies `-P '{ stream.capture.sink = true }'` when capturing from `Audio/Sink` nodes, with fallback to `<node_name>.monitor` and numerical node IDs.
  - Replaced `stderr=DEVNULL` with pipe logging to capture and diagnose `pw-record` link negotiation errors.
- **PipeWire Forge Build Recipe & Dependency Alignment (`backend/forge/recipes/pipewire.py`, `backend/core/build_manager.py`, `install.sh`, `INSTALL.md`)**:
  - Incorporated `libsndfile1-dev` (and `meson`, `ninja-build`) into the system dependencies of PipeWire's Forge recipe and the pre-flight dependency checker (`build_manager.py`).
  - Added `-Dpw-cat=enabled` and `-Dsndfile=enabled` options to Meson setup: prevents PipeWire from silently skipping compilation of `pw-cat`, `pw-record`, and `pw-play` binaries due to missing libsndfile headers.
  - Updated `install.sh` and `INSTALL.md` across Debian, RHEL, and Arch distributions to ensure audio recording tools are built by default.

## [2.63.0] - 2026-11-09

### Added
- **PipeWire Audio Node Real-Time VU Meters (`backend/core/pipewire_meter_collector.py`, `backend/main.py`, `backend/core/websocket_subscription_hub.py`, `frontend/src/components/modals/PipeWirePreviewModal.tsx`, `frontend/src/locales/`)**:
  - Replaced the low-utility numeric `#ID` column in the **Audio Nodes** tab with a dedicated, compact visual **`Level`** column (`w-16`).
  - Implemented zero-react-rerender HTML5 `<canvas>` horizontal stereo LED meter bars (L/R) rendering real-time peaks with segmented green/amber/red coloration at ~10 Hz.
  - Nodes in `idle`, `suspended`, or unlinked state (`links == 0`) render a dimmed placeholder meter in rest state, reserving active VU meter monitoring strictly for nodes in `running` state with active graph links.
  - Built an on-demand, lightweight backend capture manager (`PipeWireMeterCollector`) utilizing native low-rate (8 kHz s16) `pw-record` sessions connected to the hub's local `pipewire-0` socket.
  - Created dedicated ephemeral WebSocket `/ws/pipewire/meters/{service_id}` and multiplexed `pipewire_meters` topic in `WebSocketSubscriptionHub`: capture workers run strictly while the `Audio Nodes` tab is visible, immediately halting all sub-processes upon tab switch or modal dismissal for zero standby CPU load.
  - Added unit test suite `test_pipewire_meter_collector.py` verifying active node filtering, level formatting, and process termination.

## [2.62.2] - 2026-11-09

### Fixed
- **AoIP Stream Lifecycle State Machine & Silence Recovery (`backend/core/aoip_discovery_supervisor.py`, `backend/core/websocket_subscription_hub.py`, `frontend/src/components/modals/PipeWirePreviewModal.tsx`)**:
  - Implemented dynamic detection of recovered streams (`is_new or was_inactive`) in `AoIpDiscoverySupervisor.handle_sap_packet`: when an announcement arrives for a stream previously silent or waiting, the supervisor immediately logs the recovery, transitions the stream back to `online`, and invalidates the PipeWire graph subscription to notify WebSocket clients without stalling.
  - Eliminated `SO_REUSEPORT` from SAP listener UDP socket setup, retaining exclusively `SO_REUSEADDR` to avoid Linux kernel 4-tuple hash packet balancing that blocked multicast SAP announcements from reaching Python when PipeWire or other services coexisted on UDP port 9875.
  - Hardened multicast group joins (`IP_ADD_MEMBERSHIP`) with `struct ip_mreqn` using `INADDR_ANY` as local IP to prevent interface binding exceptions when DHCP or interface aliases differ.
  - Added periodic silence and timeout detection (`_check_stream_timeouts_and_prune`) in background monitoring, transitioning silent streams to `waiting` at 60s and invalidating the WebSocket graph proactively without requiring user polling.
  - Exposed live `status` attribute on all discovered streams in `get_discovery_status()` (`online` vs `waiting`), ensuring the WebSocket graph hash signature accurately triggers diff broadcasts on state transitions.
  - Hardened frontend status calculation in `PipeWirePreviewModal.tsx`: requires affirmative `liveSink.status === 'online'` to show `Online / Linked`, preventing false-positive greens when telemetries are missing or silent. Added cache-busting timestamp `_t` on manual refreshes.
  - Added unit test `test_stream_recovery_after_silence_invalidates_pipewire_graph` in `test_aoip_discovery_supervisor.py`.

## [2.62.1] - 2026-11-09

### Fixed
- **AoIP Remote Sinks Live Status Accuracy (`frontend/src/components/modals/PipeWirePreviewModal.tsx`)**:
  - Fixed false-positive `Online / Linked` status on remote sinks when the source stream changes port or stops broadcasting.
  - Linked the status check to real-time network presence from `aoip_discovery.remote_sinks_status` in addition to PipeWire OS node availability: distinguishes between active streams (`Online / Linked`), silent/changed streams (`Waiting for Stream`), and unloaded receiver modules (`Offline / Unloaded`).
- **Dynamic SAP Radar Pruning & Instant Refresh (`backend/core/aoip_discovery_supervisor.py`, `frontend/src/components/modals/PipeWirePreviewModal.tsx`)**:
  - Reduced SAP stream expiration window from 120s to 45s (`SAP_STREAM_EXPIRATION_SEC = 45.0`, `SAP_ACTIVE_STREAM_WINDOW_SEC = 45.0`), allowing rapid discovery updates when streams migrate across ports.
  - Implemented on-demand active stream pruning inside `get_discovery_status()`, ensuring manual refreshes and API queries immediately discard dead streams without waiting for the background loop.
  - Added dedicated refresh button directly in the SAP Radar card header in the PipeWire preview modal.
  - Added automated unit test in `test_aoip_discovery_supervisor.py` verifying immediate cache pruning and remote sink transition to `waiting`.

## [2.62.0] - 2026-11-09

### Added
- **AoIP Profile-Based RTP Port Policy & Dante Standards Compliance (`backend/core/pipewire_config.py`, `frontend/src/components/forms/PipeWireConfigForm.tsx`, `frontend/src/locales/`)**:
  - Enforced strict destination port locking to `5004` (standard AES67/Dante RTP port) when using the `Audinate Dante / AES67 (Strict)` profile, preventing multi-sink port drift (e.g. 5006, 5008) that breaks compatibility with hardware receivers and Sound-Net Virtual Sound Card (VSC).
  - Automatically resets existing virtual sinks to port `5004` when switching to the Dante profile in the PipeWire Hub configuration form.
  - Implemented subtle non-standard port warning for `Ravenna / Broadcast AES67` profile (`services.pipewire.nonStandardPortNotice`) when a port other than 5004 is configured, while keeping the field editable.
  - Removed legacy generic RTP `+ idx * 2` multiplier from route recalculation (`handleRecalculateRoutes`), initializing all sinks to port `5004` while preserving independent canonical multicast IP allocation per sink (`239.69.X.1`, `239.69.X.2`, etc.).
  - Added backend defense-in-depth guardrail in `PipeWireConfigGenerator.generate_pipewire_conf` forcing `dest_port = 5004` under Dante profile regardless of raw payload values.
  - Added automated unit tests in `test_pipewire_config.py` verifying Dante port 5004 enforcement and custom port preservation in Ravenna/standalone profiles.

## [2.61.1] - 2026-11-09

### Fixed
- **Prometheus Fan Speed Metrics Duplicate Label Collision (`backend/core/prometheus_exporter.py`, `backend/tests/test_prometheus_exporter.py`)**:
  - Fixed duplicate OpenMetrics label sets on hosts with multiple cooling fans by enumerating fan indices (`idx + 1`) and reading the tachometer sensor name (`name` or `label`) rather than hardcoding identical IDs and label attributes.
  - Updated test suite `test_prometheus_exporter.py` with multi-fan scenario.

### Added
- **Packaging Templates for Prometheus & Grafana Integration (`packaging/prometheus/`)**:
  - Added [prometheus.yml.example](file:///home/alex/LocalRepositories/ffmpeg-gui/packaging/prometheus/prometheus.yml.example) providing an out-of-the-box Prometheus scrape configuration with bearer token authentication and target definitions.
  - Added [grafana-dashboard-ffmpeg-gui.json](file:///home/alex/LocalRepositories/ffmpeg-gui/packaging/prometheus/grafana-dashboard-ffmpeg-gui.json) featuring a ready-to-import Grafana dashboard model with Host & System Health, Broadcast Services, FFmpeg Live Stream Performance (FPS, Bitrate, Realtime Speed ratio), Subsystems (Icecast2, MediaMTX, PipeWire), and Federated Node latencies.
  - Added [README.md](file:///home/alex/LocalRepositories/ffmpeg-gui/packaging/prometheus/README.md) with quick start guide and scrape validation instructions.

## [2.61.0] - 2026-11-09

### Added
- **Prometheus & OpenMetrics Exporter v2 Taxonomy & Subsystems (`backend/core/prometheus_exporter.py`, `backend/core/process_manager.py`, `backend/main.py`)**:
  - Implemented modular OpenMetrics 0.0.4 exporter architecture with semantic capability filtering (`service_has_video`, `service_has_bitrate`), eliminating false zero metrics on incompatible services.
  - Corrected RAM metric nomenclature from `ffmpeg_gui_service_ram_percent` to `ffmpeg_gui_service_ram_mb` to match actual RSS usage in Megabytes.
  - Added service watchdog cumulative restart counters (`ffmpeg_gui_service_restarts_total{id, name, type}`).
  - Exported Icecast2 server and per-mountpoint telemetry: active listeners, peak listeners, active mount count, mount listeners, mount peak, and mount bitrate (`ffmpeg_gui_icecast_*`).
  - Exported MediaMTX live path telemetry from volatile cache: total paths, ready paths, per-path readiness, connected readers count, and cumulative received/sent bytes (`ffmpeg_gui_mediamtx_*`).
  - Exported PipeWire Hub telemetry: virtual sinks count, remote AoIP sinks count, and sidecar clock/discovery statuses (`ptp4l`, `phc2sys`, `sap`).
  - Exported comprehensive host and daemon health metrics directly from volatile in-memory snapshots with zero disk I/O: CPU/RAM percentages, RAM used/total in MB, host and daemon uptime, CPU package temperature, thermal throttling active state and cumulative events, cooling fan rotational speed (RPM), dedicated GPU utilization, VRAM usage and temperature, storage pool capacities and writability, scheduled tasks status counts, and federated peer statuses and round-trip latency.
  - Added comprehensive test suite in `test_prometheus_exporter.py` validating capability filters, label escaping, and OpenMetrics payload generation.

## [2.60.1] - 2026-11-09

### Fixed
- **Prometheus & OpenMetrics Exporter Authentication Barrier Bypass (`backend/main.py`, `backend/tests/test_prometheus_exporter.py`)**:
  - Whitelisted `/metrics` and `/api/metrics` in `AuthBarrierMiddleware` so scrape requests pass through to `get_prometheus_metrics` without being prematurely intercepted and rejected with `401 Unauthorized` when a GUI master password is configured on the appliance.
  - Metrics endpoints remain strictly protected by their own dedicated two-layer defense (`metrics_exporter_token` with constant-time `secrets.compare_digest` and `metrics_exporter_allowed_ips` CIDR whitelist).
  - Added unit test `test_prometheus_metrics_with_gui_password_configured` validating scrape authentication when GUI password protection is active.
- **Universal Clipboard Fallback in Exporter Card (`frontend/src/components/views/settings/MetricsExporterSettingsCard.tsx`)**:
  - Integrated `copyToClipboard` utility with hidden textarea `execCommand('copy')` fallback. Resolves failures in plain HTTP LAN environments (`http://<ip>:<port>`) where modern browsers restrict `navigator.clipboard.writeText` exclusively to secure HTTPS contexts.

### Changed
- **Metrics Exporter UI & Dynamic LAN IP Resolution (`backend/main.py`, `frontend/src/components/views/settings/MetricsExporterSettingsCard.tsx`, `frontend/src/locales/`)**:
  - Added dedicated "Copy Token" button alongside "Copy URL" so operators can directly copy the raw bearer authentication token with a single click.
  - Resolved dynamic `primary_ip` and `gui_port` from the backend settings API so scrape target URLs and Prometheus YAML configurations show the real host IP (e.g. `192.168.100.154:8011`) even when managed remotely through CloudHub reverse tunnels, avoiding generic `<node-ip>` placeholders.
  - Added localized strings for token copy and CloudHub notice in English, Spanish, and Catalan.

## [2.60.0] - 2026-11-09

### Added
- **Service Maintenance Restart Orchestrator Task (`backend/core/task_manager.py`, `backend/main.py`, `frontend/src/components/ScheduledTasks.tsx`)**:
  - Implemented scheduled system task type `system://service_restart` for clean, preventive maintenance of 24/7 continuous services (such as DeckLink playouts or long-running encoders).
  - Configurable ordered service sequence (`service_ids`), inter-service stagger delay (`stagger_delay_seconds`), and running-only safeguard (`only_if_running`) to avoid activating deliberately paused/stopped services.
  - Abort/cancellation support mid-cascade and live line-by-line task execution logging streamed to the UI and WebSocket.
  - Updated API task schemas, serialization, and import/export with validation and protection against cloning maintenance tasks as FFmpeg media services.
  - Added dedicated `ServiceRestartTaskForm` modal component, tabbed creation selector in `ScheduledTasks`, maintenance sequence card badges, and full multi-language translations (`en`, `es`, `ca`).
  - Refined task card typography and preview modal architecture: removed heterogeneous restart icon from task card titles, replaced lengthy service card chains with a compact single-line target counter (`Target Services: X services`), and overhauled the execution preview modal to display the wide, ordered restart sequence flow while eliminating irrelevant FFmpeg video encoding telemetry (bitrate, FPS, speed) for all system maintenance tasks and log rotators.

## [2.59.1] - 2026-11-06

### Fixed
- **Software Engines Hard RAM Limit Integer Preservation (`backend/core/software_manager.py`, `frontend/src/components/views/settings/SoftwareEngineCard.tsx`)**:
  - Fixed regression where `SoftwareManager.load_config` coerced all section keys into booleans, turning numeric integer memory caps (e.g. 4096 MB) into `True` (`1 MB`).
  - Added explicit numeric integer preservation in `load_config`, robust fallback in `get_hard_memory_limit`, and safe lower-bound checks in `SoftwareEngineCard.tsx`.

## [2.59.0] - 2026-11-06

### Added
- **Two-Tier Watchdog RAM Guardrail (`backend/core/process_manager.py`, `backend/database/models.py`, `backend/main.py`)**:
  - Implemented proactive memory runaway protection for streaming services. The watchdog continuously monitors real RSS against an effective threshold (`min(soft_limit, hard_limit)`). If RAM exceeds this ceiling for longer than the configured duration (default 30s), the watchdog terminates the process cleanly (`SIGTERM` -> `SIGKILL`) to protect host memory and schedules automatic backoff restart.
  - Added service-level soft limit parameters: `watchdog_max_memory_mb` and `watchdog_max_memory_duration` in service models, schemas, and lifecycle form.
  - Added global system hard RAM cap: `watchdog_hard_memory_limit_mb` (default 4096 MB) in `WatchdogSettings` and `config.ini`, editable both in Settings (General Watchdog) and in the Software Engines FFmpeg card.
- **FFmpeg Muxing Queue Ceiling Guardrail (`backend/core/builders/ffmpeg_builder.py`)**:
  - Injected `-max_muxing_queue_size 1024` on all live, network, and hardware outputs (DeckLink, NDI, RTMP, SRT, UDP, PipeWire, ALSA, etc.). This ensures that asymmetrical stream desynchronizations (e.g. PipeWire audio disconnect with continuous X11 video capture) quickly trigger clean FFmpeg aborts within 10-15 seconds rather than buffering gigabytes of uncompressed frames in memory.
- **UI & Multi-Language Support (`frontend/src/`)**:
  - Added `Max RAM (MB)` and `Tolerance (s)` inputs in `LifecycleFormSection.tsx` alongside minimum speed controls.
  - Added `Hard RAM Limit (MB)` in `SettingsView.tsx` (Watchdog & Startup Timing card) and in `SoftwareEngineCard.tsx` (FFmpeg engine card).
  - Complete i18n localization in `en.json`, `es.json`, and `ca.json`.

## [2.58.3] - 2026-11-05

### Changed
- **PTP Summary Log Cadence (`backend/core/pipewire_config.py`, `backend/tests/test_pipewire_config.py`)**:
  - Relaxed `summary_interval` in `ptp4l.conf` from `1` ($2^1 = 2$ seconds) to `3` ($2^3 = 8$ seconds), significantly cutting down stdout/stderr log spam without altering PTP synchronization or packet exchange intervals (`logSyncInterval`, `logMinDelayReqInterval`).

## [2.58.2] - 2026-11-05

### Fixed
- **WebSocket Broadcast Dead Connection Pruning (`backend/main.py`, `backend/core/cloud_tunnel_client.py`)**:
  - Implemented auto-pruning in `ConnectionManager.broadcast`: dead or terminated sockets (e.g. reverse CloudHub tunnels restarting with code `1012`) are caught, gracefully removed from `active_connections`, and unregistered from `subscription_hub` without crashing the global `telemetry_broadcast_loop`.
  - Added tunnel disconnect signaling (`queue.put(None)`) in `cloud_tunnel_client.py` when outbound frame transmissions fail during tunnel reconnections.

## [2.58.1] - 2026-11-05

### Fixed
- **PipeWire Sidecar Tab Visibility & Log Counts Cleanup (`frontend/src/components/modals/PipeWirePreviewModal.tsx`)**:
  - Enforced strict backend telemetry liveness for `ptp4l` and `phc2sys` tabs when service is in `RUNNING` state, preventing `phc2sys` from appearing on machines without hardware PTP support or inactive daemons.
  - Retained stopped-service fallback visibility strictly when historical log captures exist on disk.
  - Removed misleading line count badges from `Console & Logs`, `PTP Clock (ptp4l)`, and `HW Sync (phc2sys)` tabs, aligning with application-wide preview modal standards.

## [2.58.0] - 2026-11-05

### Added
- **Reactive WebSocket PipeWire Graph Telemetry (`backend/core/websocket_subscription_hub.py`, `frontend/src/components/modals/PipeWirePreviewModal.tsx`)**:
  - Implemented initial snapshots and throttled diff-based broadcasts (2.5s) for the `pipewire_graph` WebSocket topic, streaming audio nodes, links, and discovery state exclusively to open preview modals without client-side HTTP polling.
  - Added volatile field masking (`last_seen`, `timestamp`) to prevent spurious socket spam when network audio topology is unchanged.
  - Added `invalidate_pipewire_graph` hook in `AoIpDiscoverySupervisor` to push instant WebSocket updates upon discovery, deletion, or expiry of SAP/SDP streams.
- **AES67 Organization-Local Multicast Group Discovery (`backend/core/aoip_discovery_supervisor.py`)**:
  - Joined `239.192.255.255` alongside `239.255.255.255`, `224.0.0.56`, and `224.2.127.254` conforming to AES67-2018 §8.2 / RFC 2365 for broad compatibility with virtual soundcards and radio routing software.
- **Hitless PipeWire Sidecar Reattachment & Self-Healing Watchdog (`backend/core/process_manager.py`)**:
  - Extended `find_auxiliary_pids` to discover running `ptp4l` and `phc2sys` processes by service configuration tokens.
  - Implemented `_ensure_pipewire_sidecars` to reattach live PTP daemons and log tailers upon system restart (`update.sh` / `systemctl restart ffmpeg-gui`) without dropping clock mastership, and automatically respawn dead sidecars in `_watchdog`.
  - Exposed live `sidecars: { ptp4l_active, phc2sys_active }` flags in PipeWire telemetry.

### Fixed
- **Stopped Sidecar Log History AttributeError (`backend/main.py`, `backend/core/websocket_subscription_hub.py`)**:
  - Fixed `AttributeError: module 'datetime' has no attribute 'utcnow'` on `GET /api/services/{id}/sidecar-logs/{sidecar}` when in-memory buffers are empty and historical logs exist on disk.
  - Added disk-based log history fallback in `WebSocketSubscriptionHub` for `sidecar_logs` initial snapshots.
- **AoIP Radar UX & Multi-Theme Design Tokens (`frontend/src/components/modals/PipeWirePreviewModal.tsx`, `en.json`, `es.json`, `ca.json`)**:
  - Replaced confusing static single-IP text (`Listening on 224.2.127.254...`) with clear scanning states (`Scanning LAN for AoIP streams...`, `Escaneando red en busca de flujos AoIP...`) and interface badges.
  - Removed deprecated `autoRefresh` polling checkbox in favor of native WebSocket streaming.
  - Synchronized `ptp4l` and `phc2sys` tab visibility with backend sidecar telemetry and localized all table headers across English, Spanish, and Catalan.

## [2.57.1] - 2026-11-05

### Fixed
- **Service RRD Drawer Metric Filtering & Tab Ordering Consistency (`frontend/src/components/cards/ServiceRRDDrawer.tsx`, `FfmpegServiceCard.tsx`, `UnifiedServiceCard.tsx`)**:
  - Dynamically filtered histogram tabs based on real telemetry data (`hasBitrate`, `hasFps`), completely omitting `Bitrate` for uncompressed audio services (ALSA, raw RTP) and omitting `FPS` for audio-only streams.
  - Standardized tab ordering across all service cards to consistently begin with universal metrics (`CPU`, `RAM`), followed by active stream metrics (`Bitrate`, `FPS`, `Speed`).
  - Ensured drawer opens directly to `CPU` matching the clicked `[ CPU ∿∿∿ ▼ ]` micro-sparkline, preventing jarring reordering and blank initial charts.

## [2.57.0] - 2026-11-04

### Added
- **Volatile In-Memory RRD Engine (`backend/core/rrd_store.py`)**:
  - Implemented multi-tier circular ring buffer tracker (`30m` @ 5s, `6h` @ 60s, `24h` @ 300s) storing telemetry metrics (bitrate, fps, speed, cpu, ram) completely in volatile RAM (< 100 KB per service) with zero writes to disk, protecting SATADom and flash-based appliances against storage degradation.
  - Preserved brief anomalies (e.g. bitrate dropping to 0 for 5s) across 24h retention through continuous Min/Max/Avg bucket envelopes rather than lossy averaging.
- **WebSocket On-Demand RRD Subscription Protocol (`backend/core/websocket_subscription_hub.py`, `backend/main.py`)**:
  - Added `service_metrics_rrd` WebSocket topic support, pushing initial historical snapshots on demand and broadcasting live metric updates to open cards without polling HTTP endpoints.
- **Micro-Sparklines & Collapsible RRD Drawers (`frontend/src/components/common/MicroSparkline.tsx`, `frontend/src/components/cards/ServiceRRDDrawer.tsx`)**:
  - Designed lightweight SVG micro-sparklines (~84×20px) embedded in live telemetry strips with anomaly pulse indicator dots.
  - Implemented expandable card drawers rendering 24h interactive SVG histograms with shaded Min/Max corridors, continuous average lines, hover crosshairs, and time range toggles across all 5 UI themes.
  - Integrated across all service cards (`UnifiedServiceCard`, `FfmpegServiceCard`, `DesktopServiceCard`, `KioskServiceCard`, `IcecastServiceCard`, `MediaMtxServiceCard`, `PipeWireServiceCard`).
- **Authenticated Prometheus & OpenMetrics Exporter (`backend/main.py`, `frontend/src/components/views/settings/MetricsExporterSettingsCard.tsx`)**:
  - Added pass-through `/api/metrics` and `/metrics` OpenMetrics HTTP scraping endpoints exposing system and per-service gauges (uptime, cpu, ram, pid, bitrate, fps, speed, watchdog restarts).
  - Configurable in Settings with master toggle, secret Bearer token authentication, IP/CIDR whitelist restriction, and copyable `prometheus.yml` scrape target configuration.
- **Internationalization (i18n)**:
  - Added full localization for all RRD and Prometheus exporter strings across English (`en.json`), Spanish (`es.json`), and Catalan (`ca.json`).

## [2.56.5] - 2026-11-03

### Fixed
- **Virtual Desktop & Kiosk X11VNC WebSocket Proxy Dereferencing (`backend/main.py`)**:
  - Dereferenced parent Virtual Desktop service IDs (`desktop_service_id` or `target_desktop_service_id`) when `/ws/desktop/{service_id}/vnc` receives a `kiosk_browser` service identifier, preventing premature `1008 Policy Violation` closes and routing the socket to the active `x11vnc` port.
- **In-Memory ASGI WebSocket Subprotocol Negotiation (`backend/core/cloud_tunnel_client.py`)**:
  - Extracted and forwarded client-requested subprotocols (e.g. `binary` for noVNC) from `Sec-WebSocket-Protocol` headers into the in-memory ASGI scope, aligning edge subprotocol negotiation with CloudHub reverse proxies.
- **Desktop Preview Modal Fallback ID Resolution (`frontend/src/components/modals/DesktopPreviewModal.tsx`)**:
  - Added fallback check for `target_desktop_service_id` in addition to `desktop_service_id` to ensure correct virtual desktop binding for kiosk displays.

## [2.56.4] - 2026-11-03

### Fixed
- **PipeWire Core D-Bus Plugin Suppression (`backend/core/pipewire_config.py`)**:
  - Set `support.dbus = false` inside `context.properties` so `pw_context_new()` does not load `libspa-dbus.so` in headless server environments. This eliminates the residual `spa.dbus | Failed to connect to session bus` error from `libpipewire-module-protocol-pulse` and prevents `libpipewire-module-rt` from falling back to Portal/RTKit bus lookups.
- **POSIX Realtime Scheduling Capabilities for Systemd Daemon (`install.sh`, `scripts/setup-system-capabilities.sh`, `INSTALL.md`)**:
  - Added `CAP_SYS_NICE`, `CAP_IPC_LOCK`, `LimitRTPRIO=95`, `LimitNICE=-19`, and `LimitMEMLOCK=infinity` to `/etc/systemd/system/ffmpeg-gui.service` and the idempotent `setup-system-capabilities.sh` helper so unprivileged `User=ffmpeg-gui` PipeWire instances acquire deterministic `SCHED_FIFO` realtime priority `88` and `nice -11` natively via `rlimits`.

## [2.56.3] - 2026-11-03

### Fixed
- **PipeWire Headless Realtime Scheduling & D-Bus Warning Suppression (`backend/core/pipewire_config.py`)**:
  - Configured `libpipewire-module-rt` with `rtkit.enabled = false` and `rtportal.enabled = false` in daemon configuration, silencing benign headless system bus errors (`Failed to connect to session bus: Unable to autolaunch a dbus-daemon without a $DISPLAY for X11` and `RTKit error: org.freedesktop.DBus.Error.ServiceUnknown`), while enforcing direct Linux POSIX realtime limits via `rlimits.enabled = true` and `rt.prio = 88`.
- **RTP SAP Stream Properties for Built-in SDP Creation (`backend/core/pipewire_config.py`)**:
  - Populated stream node properties (`stream.props`) for AES67 transmitters (`libpipewire-module-rtp-sink`) with complete SDP metadata (`rtp.destination.ip`, `rtp.destination.port`, `sess.name`, `rtp.media`, `rtp.mime`, `rtp.rate`, `rtp.channels`, `rtp.ptime`, `rtp.ts-refclk`). This satisfies `libpipewire-module-rtp-sap`'s destination address resolution, completely eliminating startup error `mod.rtp-sap | Failed to create SDP: Invalid argument`.
- **RTP Source Packet Time & Jitter Latency Quantization (`backend/core/pipewire_config.py`)**:
  - Configured `sess.min-ptime` and `sess.max-ptime` on `libpipewire-module-rtp-source` receivers, matching the active profile (e.g. 1ms for Dante, 4ms or auto for AES67) rather than defaulting to generic MTU 1280.
  - Aligned `resolve_safe_jitter_latency_ms` to quantize buffer latency to integer multiples of the configured packet time, eliminating the startup warning `sess.latency.msec ... should be an integer multiple of rtp.ptime`.

## [2.56.2] - 2026-11-03

### Fixed
- **PipeWire Log Noise Reduction & RTP Jitter Warning Suppression (`backend/core/process_manager.py`, `backend/main.py`, `backend/core/websocket_subscription_hub.py`)**:
  - Scoped `PIPEWIRE_DEBUG` environment variable to `2,mod.rtp-sink:1,mod.rtp-source:1` (or `3,mod.rtp-sink:1,mod.rtp-source:1` in debug mode), instructing PipeWire's native logging engine to suppress repetitive timerfd micro-jitter warnings (`missing timeout`) while preserving all genuine errors and daemon warnings.
  - Added multi-layered filtering in `_file_log_tailer`, `get_service_logs`, and `WebSocketSubscriptionHub` to prevent any residual or historical `missing timeout` lines from flooding the virtual console buffer.

## [2.56.1] - 2026-11-03

### Fixed
- **PipeWire Daemon Console Logs Hydration & WebSocket Snapshots (`backend/main.py`, `backend/core/websocket_subscription_hub.py`, `frontend/src/components/modals/PipeWirePreviewModal.tsx`, `frontend/src/context/TelemetryContext.tsx`)**:
  - Upgraded `/api/services/{id}/logs` to check the running in-memory ring buffer and physical disk log file (`process_{id}.log`) before falling back to the `ServiceLog` table, ensuring active execution logs appear immediately when the console tab is opened.
  - Destructured and rendered `externalLogs` in `PipeWirePreviewModal`, ensuring logs buffered upon process selection are displayed instantly without waiting for new events.
  - Normalized `item_id` in `WebSocketSubscriptionHub` between integer and string formats and fixed the `database.models` import path during disk log fallback.
  - Updated `TelemetryContext` to send a subscription request whenever a subscriber mounts and fixed composite subscription key parsing (`sidecar_logs:id:sidecar`) on WebSocket reconnection.
- **Sidecar Log File Truncation & Stale Crash Wipe (`backend/core/process_manager.py`)**:
  - Truncated `ptp4l_{id}.log` and `phc2sys_{id}.log` with a clean launch banner on non-restart service startups, preventing historical crash artifacts from earlier failed runs from being replayed in the virtual terminal.

## [2.56.0] - 2026-11-03

### Added
- **PipeWire Sidecars Live Observability (`backend/core/process_manager.py`, `backend/core/websocket_subscription_hub.py`, `backend/main.py`, `frontend/src/components/modals/PipeWirePreviewModal.tsx`)**:
  - Added dedicated conditional tabs in `PipeWirePreviewModal` for `ptp4l` (PTP Clock) and `phc2sys` (Hardware PHC Sync).
  - Implemented REST endpoint `GET /api/services/{id}/sidecar-logs/{sidecar_name}` (`ptp4l`, `phc2sys`) with memory buffer streaming and disk log fallback.
  - Added WebSocket topic `sidecar_logs` (`<id>:<sidecar_name>`) for real-time live log deltas with zero HTTP polling.
  - Added full multi-language translations in `en.json`, `es.json`, `ca.json` and multi-theme terminal styling with copy-to-clipboard and log file downloads.

### Fixed
- **PipeWire Logging Redirection & Systemd Bypass (`backend/core/process_manager.py`)**:
  - Injected `PIPEWIRE_LOG_SYSTEMD="false"`, `PIPEWIRE_LOG=log_path`, and `PIPEWIRE_DEBUG=2/3` in PipeWire startup environment to prevent the daemon from silently bypassing stdout/stderr directly into journald when running under systemd.
- **ptp4l Section Scope Syntax Correction (`backend/core/pipewire_config.py`)**:
  - Removed `clientOnly` from port section (`[{clean_iface}]`) in `generate_ptp4l_config` to comply with `linuxptp` grammar where `clientOnly` is strictly a global option (`GLOB_ITEM_INT`), eliminating parser failure `unknown option clientOnly at line in section`.
- **Watchdog Auxiliary Process Resilience (`backend/core/process_manager.py`)**:
  - Prevented auxiliary sidecar termination (`ptp4l`/`phc2sys`) from breaking out of the PipeWire Hub watchdog loop, allowing continuous monitoring and health checks of the primary PipeWire process.

## [2.55.1] - 2026-11-03

### Fixed
- **PipeWire Restart Lockfile Collision & Rogue Process Reaping (`backend/core/process_manager.py`, `backend/utils/process_utils.py`)**:
  - Implemented `_reap_orphan_pipewire_for_service` in `ProcessManager` to terminate rogue/orphan PipeWire processes holding runtime directories and purge stale `pipewire-0.lock`, `pipewire-0`, and `pulse.sock` files, preventing exit code 245 (`Resource temporarily unavailable`).
  - Added early startup exit check in `start_process` to abort companion supervisor spawning if PipeWire fails to boot.
  - Registered `pipewire`, `ptp4l`, and `phc2sys` under `cleanup_rogue_processes` with regex matching for configuration files.
- **Virtual Console Early Crash Capture & Stopped Service Log Persistence (`backend/core/process_manager.py`, `frontend/src/components/modals/PipeWirePreviewModal.tsx`)**:
  - Fixed `_file_log_tailer` to read from byte 0 and drain log lines prior to exit detection, ensuring startup errors are captured into log buffers.
  - Updated `PipeWirePreviewModal` to retain console history when a daemon stops or crashes, and automatically fetch past execution logs via `/api/services/:id/logs` upon opening the console tab.
- **PTP Sidecar Interface-Level BMCA Override (`backend/core/pipewire_config.py`)**:
  - Explicitly declared `serverOnly` and `clientOnly` directives in both `[global]` and the interface section (`[{iface}]`) of `ptp4l.conf` to guarantee port-level Master/Slave compliance.

## [2.55.0] - 2026-11-03

### Added
- **AoIP Profiles & Audinate Dante / AES67 Interoperability (`backend/core/pipewire_config.py`, `frontend/src/components/forms/PipeWireConfigForm.tsx`)**:
  - Introduced AoIP Operating Profiles (`standalone` ffmpeg-gui mesh, `dante` strict AES67, `ravenna` broadcast).
  - Emitted SAP announcements to RFC 2974 administratively scoped multicast (`239.255.255.255:9875`) by default, enabling zero-configuration discovery by Audinate Dante Controller (appearing in blue as AES67 device with 2 channels) and standard broadcast AES67 receivers.
  - Injected RFC 7273 PTP clock headers (`sess.mediaclk = "direct=0"`, `sess.ts-refclk = "ptp=IEEE1588-2008:<EUI64>:0"`) into `libpipewire-module-rtp-sink` with canonical EUI-64 generation derived from network interfaces.
  - Added multi-group multicast SAP listener subscription (`239.255.255.255`, `224.0.0.56`, `224.2.127.254`) in `AoIpDiscoverySupervisor` for universal AoIP stream discovery.
  - Implemented automatic hardware PTP detection with `phc2sys -s <iface> -c CLOCK_REALTIME -w` companion daemon in `ProcessManager` for Dante profile slave synchronization.
  - Added UI mode selector in `PipeWireConfigForm` with reactive parameter enclavation (locking 48 kHz sample rate, 1 ms ptime, S24BE format, and domain 0 under Dante mode).
  - Provided safe passive PTP client configuration (`clientOnly 1`, `serverOnly 0`, `priority1 254`) to guarantee zero clock hierarchy collisions on production Dante networks, alongside a laboratory override checkbox.

### Fixed
- **ptp4l Sidecar Lifecycle & Orphan Process Elimination (`backend/core/process_manager.py`)**:
  - Bound auxiliary PIDs (`self.auxiliary_pids`) upon spawning `ptp4l` and `phc2sys` processes, ensuring graceful termination when the PipeWire Hub service stops.
  - Added pre-flight and teardown orphan process reaping (`_reap_orphan_ptp4l_for_service`) to kill any rogue background `ptp4l` processes holding UDP ports 319/320.

## [2.54.1] - 2026-11-02

### Fixed
- **CloudHub Reverse Tunnel ASGI Streaming Disconnect & MJPEG Previews (`cloud_tunnel_client.py`, `backend/main.py`)**:
  - Complied with ASGI 3.0 specification in `_handle_asgi_http` by awaiting disconnect rather than re-yielding unexpected `http.request` events after body completion, eliminating the Starlette `Unexpected message received: http.request` 500 error.
  - Implemented single-frame snapshot resolution via `PreviewManager.get_snapshot()` for CloudHub reverse bastion requests (`x-authenticated-channel: cloudhub`), preventing infinite stream buffering on HTTP request/response frames.
  - Added periodic snapshot key refresh in `FfmpegPreviewModal`, `ProcessPreviewModal`, and `ScheduledTasks` when running behind a CloudHub proxy.

## [2.54.0] - 2026-11-02

### Added
- **Centralized Bidirectional Telemetry Subscription Hub (`backend/core/websocket_subscription_hub.py`, `backend/main.py`)**:
  - Implemented `WebSocketSubscriptionHub` managing per-client subscriptions over the existing `/ws/telemetry` socket.
  - Supports on-demand subscriptions for `process_logs`, `task_logs`, and `resource_locks` with initial backlog snapshots and live delta broadcasts.
  - Integrated heartbeat ping/pong handling and automatic subscription cleanup on client disconnect.
- **Frontend Telemetry Context & Subscription Hook (`frontend/src/context/TelemetryContext.tsx`)**:
  - Created `<TelemetryProvider>` holding a single authenticated WebSocket connection with exponential backoff auto-reconnect.
  - Implemented `useTelemetrySubscription(topic, targetId)` hook that automatically subscribes on mount, buffers live log lines, and unsubscribes on unmount.
  - Added reactive system telemetry state sharing (`systemTelemetry`, `resourceLocks`, `processesData`, `taskExecutions`).

### Changed
- **Eradication of Client-Side HTTP Polling Cascades**:
  - Converted all preview modals (`FfmpegPreviewModal`, `ProcessPreviewModal`, `DesktopPreviewModal`, `KioskPreviewModal`, `IcecastPreviewModal`, `MediaMtxPreviewModal`, `PipeWirePreviewModal`, `MediaMtxServiceModal`) to use WebSocket telemetry subscriptions for logs and progress.
  - Converted task details and execution log tracking in `ScheduledTasks.tsx` to on-demand WebSocket subscriptions.
  - Replaced periodic lock polling in `DestinationPanel.tsx` with reactive `useTelemetry().resourceLocks`.
  - Replaced periodic LCD locator polling in `DashboardView.tsx` with reactive `system.lcd.locator_active` telemetry.
  - Removed blind interval polling in `CloudHubSettingsCard`, `BruteForceProtectionCard`, `DecklinkSettingsCard`, `MagewellSettingsCard`, and `useAuth`.

## [2.53.2] - 2026-11-02

### Fixed
- **WSS Reverse Tunnel Resilience (`backend/core/cloud_tunnel_client.py`)**:
  - Omitted explicit `ssl=None` on secure `wss://` WebSocket handshakes, allowing Python's default SSL context to authenticate certificates properly.
  - Added compatibility fallback for `extra_headers` vs `additional_headers` across older and modern `websockets` library versions.
- **CLI CloudHub Enrollment Non-Disruptive Flow (`backend/cli.py`)**:
  - Preserved existing network listener interface and local SSL settings during `enroll-cloudhub` without prompting or forcing loopback binding.
  - Ensured network and SSL configuration are read directly from and written to `config/config.json` rather than volatile runtime state.
- **Database Path Auto-Resolution in Admin CLI (`backend/cli.py`)**:
  - Automatically resolves database location and guarantees schema initialization in CLI operations before executing admin commands.
- **Symmetric Node Revocation & Voluntary Unlink Protocol (`cloud_tunnel_client.py`, `backend/main.py`)**:
  - Immediately halts the tunnel reconnection loop upon receiving a `revoke` frame or close code `4004` from CloudHub, clearing local credentials and persisting a `CLOUDHUB_REVOKED` audit log entry.
  - Actively emits an `unlink_notify` control frame to CloudHub when unlinked voluntarily by the appliance hardware owner before tearing down the outbound WebSocket.
- **CloudHub Connector Settings UI/UX Polishing (`CloudHubSettingsCard.tsx`, `backend/main.py`)**:
  - Removed internal CloudHub organizational hierarchy fields (tenant, group IDs) from the appliance settings card, keeping the edge UI clean and focused on local appliance identity.
  - Implemented interactive, non-blocking enrollment form with automatic `https://` protocol normalization, smart CLI command paste detection, and animated submission feedback.
  - Added dedicated CLI alternative snippet enabling seamless terminal-based enrollment.

## [2.53.1] - 2026-10-29

### Added
- **Node Branding & Identity Telemetry Sync (`backend/core/cloud_tunnel_client.py`)**:
  - Stream `node_name`, `logo_text` (monogram/abbreviation, e.g. "VS1"), and `logo_path` within periodic telemetry heartbeats to CloudHub.
  - Extended enrollment handshake to include `logo_text` fallback if image file is absent.

### Fixed
- **Settings Panel Restart Reconnection Behind Proxy (`frontend/src/components/views/SettingsView.tsx`)**:
  - Resolved browser reconnection failure and reload loop when triggering "Restart Panel" from within a CloudHub reverse proxy session (`/proxy/{node_id}/`).
  - Automatically detects proxied context and polls relative endpoints without attempting cross-host/cross-port connections to unreachable local ports, reloading the tab smoothly as soon as the appliance tunnel reconnects.
  - Replaced hardcoded port jump with intelligent relative polling when direct port has not changed.

## [2.53.0] - 2026-10-28

### Added
- **CloudHub Proxy Awareness & Clean Session Exit (`useAuth.ts`, `Sidebar.tsx`, `App.tsx`)**:
  - Implemented automatic CloudHub proxy detection (`window.location.pathname` containing `/proxy/` or SSO parameter).
  - Adapted Sidebar exit action to display dedicated "Disconnect" badge and tooltip (`nav.exitCloudHub`) when operating behind a CloudHub bastion.
  - Implemented clean session logout invoking `window.close()` upon disconnection, with graceful fallback to an interstitial card screen if the browser security sandbox blocks automatic tab termination.
  - Complete i18n parity in `en.json`, `es.json`, `ca.json`.

## [2.52.0] - 2026-10-27

### Added
- **Human-Only Operational Audit Log System (`backend/core/audit_logger.py`, `AuditLogCard.tsx`, `backend/main.py`)**:
  - Implemented dedicated, lightweight audit logging exclusively capturing deliberate human-initiated actions (lifecycle start/stop/restart, create, update, delete, system settings changes, and CloudHub enrollment).
  - Strict exclusion of high-frequency polling (`GET`), telemetry updates, and background worker loops to guarantee minimal disk/database consumption (~3 MB/year).
  - Semantic Field-Level Delta engine computing concise, human-readable differences between entity states (`bitrate: 2500k -> 4500k`) rather than raw JSON dumps, with automated credential masking (`gui_password`, `tunnel_secret`, etc.).
  - Dual-write persistence: single-line human-readable text file (`data/logs/audit.log`) for quick SSH inspection via `tail -f`, plus structured SQLite table (`AuditLog`).
  - Real-time WebSocket relay to central CloudHub bastions via `CloudTunnelClient.send_audit_event()`, ensuring unforgeable central audit retention even if local appliance logs are altered or nodes rebooted.
  - Actor and channel attribution differentiating between signed CloudHub SSO users (`cloudhub:{username}`) and direct web access (`local:admin` + client IP).
  - Dedicated `AuditLogCard` in Settings (`activeTab === 'audit'`) featuring action/channel filters, real-time search, expandable diff inspection, pagination, and direct `audit.log` disk file download.
  - Incremented database schema version to `2.7.0` adding `audit_logs` table.
  - 100% multilingual translation coverage across English, Spanish, and Catalan (`en.json`, `es.json`, `ca.json`).
  - Comprehensive unit test suite in `backend/tests/test_audit_logger.py`.

## [2.51.0] - 2026-10-27


### Added
- **CloudHub Outbound Reverse Tunnel Client & In-Memory ASGI Bridge (`cloud_tunnel_client.py`, `CloudHubSettingsCard.tsx`, `main.py`)**:
  - Implemented outbound persistent WebSocket reverse tunnel connecting to central CloudHub bastions (`/api/edge/tunnel`), overcoming NAT/CGNAT firewalls without inbound port forwards or VPNs.
  - Direct in-memory ASGI 3.0 dispatch (`app(scope, receive, send)`) for proxied HTTP calls and WebSocket streams, avoiding loopback TCP port allocation and SSL redirect conflicts.
  - Zero-knowledge ephemeral SSO assertion verification (HMAC-SHA256 with 60s timestamp window) issuing temporary local sessions without exposing appliance credentials.
  - Interactive one-click enrollment ceremony (`POST /api/settings/cloudhub/enroll`) and disconnect endpoint (`POST /api/settings/cloudhub/disconnect`).
  - Dedicated `CloudHubSettingsCard` in Web UI Settings under the Network tab, featuring real-time connection status badges, SSO toggles, and enrollment forms.
  - 100% multilingual translation coverage across English (SSOT), Spanish, and Catalan (`en.json`, `es.json`, `ca.json`).
  - GitHub `/tags` fallback in `update_checker.py` ensuring update discovery when `/releases/latest` is unpopulated.
  - Incremented database schema to `2.6.0` adding 7 `cloudhub_*` columns to `SystemSettings` with automated migrations.
  - Comprehensive unit and end-to-end integration tests (`test_cloud_tunnel_client.py`, `test_cloudhub_e2e_handshake.py`).

## [2.50.0] - 2026-10-26

### Added
- **LAN Discovery Beacon & Kill-Switch (`discovery_beacon.py`, `SettingsView.tsx`, `network_inspector.py`)**:
  - Implemented background UDP broadcast beacon service on port `59990/udp` broadcasting JSON node identity every 4 seconds.
  - Implemented immediate reactive response to `{"cmd": "DISCOVER_QUERY"}` sent by desktop companion scanners.
  - Generates immutable `node_id` derived from `/etc/machine-id` (falling back to persistent `data/node_id` UUID) ensuring robust node identification across DHCP IP changes and shared hostnames.
  - Added user-configurable `discovery_beacon_enabled` setting in `SystemSettings` (default: `true`), allowing sysadmins to completely disable network beacons via Web GUI Settings (`Network & SSL` card) or REST API (`PATCH /api/settings`).
  - Integrated port `59990/udp` into `NetworkInspector` live port matrix and automated 1-click UFW/iptables firewall rule generators.
  - Added full multilingual translations in English, Spanish, and Catalan (`en.json`, `es.json`, `ca.json`).
  - Integrated discovery beacon configuration into system backup export and import routines with reactive runtime listener synchronization.
  - Added comprehensive test suite `test_discovery_beacon.py`.
- **Dedicated NetInfoView & VersionInfoView LCD Screens (`core/lcd/views/info.py`, `core/lcd/views/menu.py`, `test_lcd_views.py`)**:
  - **`NetInfoView` ('5. Net Info')**: Displays full, untruncated IPv4 addresses on dedicated lines across 4-line and 2-line LCDs (preventing octet truncations). Accurately aligns and displays active HTTP and HTTPS (`-----` when disabled) listener ports. Implemented resilient network interface discovery via `psutil.net_if_addrs()` to guarantee accurate LAN IP reporting even in isolated broadcast environments without external internet connectivity.
  - **`VersionInfoView` ('6. Versions')**: Displays live, synchronized component versions dynamically fetched from their respective Single Sources of Truth (`backend.version`, `frontend/package.json`, and `database.version.schema_version`), replacing legacy hardcoded v1.x strings.
  - **Main Menu Navigation**: Added `5. Net Info` and `6. Versions` options to `MainMenuView` with smooth `X` key return navigation.
  - **Backward Compatibility**: Preserved `SystemInfoView = NetInfoView` alias for legacy integrations.

## [2.49.9] - 2026-10-21

### Fixed
- **Firefox Kiosk Notificationbox & Banner Shield (`process_manager.py`, `test_kiosk_browser.py`)**:
  - Automatically enabled `toolkit.legacyUserProfileCustomizations.stylesheets` and generated `chrome/userChrome.css` for all Firefox Kiosk profiles.
  - Suppressed all browser-level notification bars, infobars, warning decks, and prompt stacks (`notificationbox`, `notification-message-bar`, `.notificationbox-stack`, `#global-notificationbox`, `#tab-notification-deck`) via CSS `display: none !important;`.
  - Guarantees clean, uninterrupted broadcast output across unattended kiosk displays (OBS, NDI, VNC) regardless of any unexpected internal browser state alerts.

## [2.49.8] - 2026-10-21

### Fixed
- **Firefox Kiosk Unsupported Sandbox Warning Banner (`process_manager.py`, `test_kiosk_browser.py`)**:
  - Removed `user_pref("security.sandbox.content.level", 0);` from the auto-generated Firefox kiosk `user.js` profile configuration.
  - Allowing content process sandboxing to run at its standard default level eliminates the non-dismissible `"The security sandbox is disabled. Your configuration is unsupported and less secure"` warning banner while preserving `media.cubeb.sandbox: false` and `/dev/snd/` permissions for audio playback via ALSA loopback and PipeWire.

## [2.49.7] - 2026-10-21

### Changed
- **Manual Tasks On-Demand Workflow Alignment (`ScheduledTasks.tsx`, `main.py`, `en.json`, `es.json`, `ca.json`)**:
  - **Eliminated Ambiguous Active/Disabled Toggle for Manual Tasks**: Manual tasks (`schedule_type == 'manual'`) are on-demand workflows with no cron schedule or future execution timestamps. Replaced the confusing active/disabled toggle button on manual task rows with a dedicated `[⚡ On-Demand]` semantic badge.
  - **Reclassified Tasks Lists**:
    - **Active & On-Demand Tasks**: Houses active scheduled tasks along with on-demand manual workflows ready for manual execution.
    - **Paused Scheduled Tasks (Standby)**: Exclusively reserves the secondary list for scheduled tasks whose automated cron/one-shot timer has been paused.
  - **Cloning & Save Resilience**: Cloning or editing a manual task guarantees `is_active: true`, keeping the cloned preset immediately available in the on-demand stack while preserving safety locks (`is_active: false`) when cloning scheduled tasks.
  - **Backend Synchronization**: Updated `create_task` and `update_task` in `backend/main.py` to ensure manual tasks always default to `is_active: true` with `next_run: None`.

## [2.49.6] - 2026-10-21

### Fixed
- **Unified Alias Validation & Real-time Visual Feedback (`AliasField.tsx`, `ProcessConfigForm.tsx`, `DesktopConfigForm.tsx`, `KioskConfigForm.tsx`, `IcecastConfigForm.tsx`, `MediaMtxConfigForm.tsx`, `PipeWireConfigForm.tsx`, `SettingsView.tsx`)**:
  - **Reusable Atomic `AliasField` Component**: Extracted a dedicated, multi-theme compliant component (`frontend/src/components/common/AliasField.tsx`) enforcing `maxLength={12}` and strict character whitelist matching backend Pydantic validation (`^[a-zA-Z0-9\s-_]+$`).
  - **Live Dynamic Character Counter**: Added a real-time `{charCount}/12` counter that shifts to brand accent color when reaching the 12-character limit.
  - **Inline Real-time Validation Errors**: Added instant, accessible inline error text for required field violations, length overflows, and invalid characters, replacing silent input stripping or unexpected 422 HTTP alerts upon save.
  - **Normalized Realistic Placeholders**: Replaced legacy placeholders that exceeded 12 characters (e.g., `"e.g. Main Studio Screen"` or `"e.g. Studio TV Main Feed"`) with valid compact examples (`"e.g. STUDIO-DESK"`, `"e.g. KIOSK-MAIN"`, `"e.g. RADIO-LIVE"`, `"e.g. PW-HUB"`).
  - **Form Guardrails**: Synchronized `validateConfig` and form submit handlers across all service forms and scheduled tasks to disallow submission when alias validation criteria are violated.
  - **Full i18n Key Parity**: Registered new translation keys in `en.json`, `es.json`, and `ca.json` with 100% key parity.

## [2.49.5] - 2026-10-21

### Fixed
- **Volatile Storage Directory Auto-Creation (`backend/database/db.py`, `backend/main.py`, `backend/tests/test_storage_cache.py`)**:
  - **Reboot Resilience for RAM Mounts**: Fixed an issue where volatile RAM-backed storages (such as `Default Cache Storage` on `/dev/shm/ffmpeg-gui-cache`) disappeared across system reboots because `/dev/shm` is in `tmpfs`.
  - **Startup Re-Creation in `init_db()`**: Updated `init_db()` in `backend/database/db.py` to iterate through all registered storages and ensure their target directories exist on disk/RAM on every service startup.
  - **On-Demand Auto-Creation**: Enhanced `telemetry_broadcast_loop`, `get_storages`, and `get_auth_status` in `backend/main.py` to automatically attempt `os.makedirs(s.path, exist_ok=True)` if a registered storage directory does not exist, immediately restoring volatile RAM storages to healthy/writable status without requiring manual operator intervention.

## [2.49.4] - 2026-10-21

### Fixed
- **Storage Permission Health Introspection & Live UI Feedback (`backend/main.py`, `backend/run_server.py`, `DashboardView.tsx`, `SettingsView.tsx`, `App.tsx`, `useAuth.ts`, `en.json`, `es.json`, `ca.json`)**:
  - **Reverted Systemd Unit Directives**: Removed hardcoded `LogsDirectory`, `StateDirectory`, and `RuntimeDirectory` from `install.sh` and `update.sh` to preserve user-defined storages, custom `fstab` mount options, and non-root user-space deployments.
  - **Dynamic Storage Writability Evaluation**: Extended `telemetry_broadcast_loop` and `GET /settings/storages` to inspect `os.access(path, os.W_OK)` on every tick, adding `is_writable` and `write_error` fields to all storage objects.
  - **Live Permission Recovery Feedback**: The system detects when write permissions to the configured log path or storages are restored on the host (e.g. via `chown` or `chmod` in SSH). The UI transitions immediately in real time, notifying the operator that permissions are restored and prompting for a service reload/restart to resume file logging.
  - **Pre-Login Storage Warning Banner**: Updated `GET /api/auth/status` and `App.tsx` (Login page) with dynamic polling, rendering a clear alert banner if any storage is read-only or if logging is operating in fallback mode.
  - **Dashboard & Settings Visual Indicators**: In `DashboardView.tsx`, non-writable storages are highlighted with a prominent `⚠️ READ-ONLY (PERMISSION DENIED)` badge and pulsing red progress bar. In `SettingsView.tsx`, storages display `✓ WRITABLE` or `⚠️ READ-ONLY` badges, and a dedicated status banner appears under Logging Configuration.

## [2.49.3] - 2026-10-21

### Fixed
- **Systemd Service LogsDirectory & tmpfs Mount Resilience (`install.sh`, `update.sh`, `backend/run_server.py`, `backend/tests/test_logging_handler.py`)**:
  - **Native Systemd Directory Directives**: Added `LogsDirectory=ffmpeg-gui`, `StateDirectory=ffmpeg-gui`, and `RuntimeDirectory=ffmpeg-gui` to `/etc/systemd/system/ffmpeg-gui.service` in both `install.sh` and `update.sh`. On boot, systemd automatically creates these directories and guarantees correct `ffmpeg-gui:ffmpeg-gui` ownership (0755), eliminating permission denied failures on systems configured with `tmpfs` mounts on `/var/log/ffmpeg-gui` (e.g. industrial SATADOM flash storage setups).
  - **Graceful Logging Fallback Shield**: Hardened server startup in `backend/run_server.py` with pre-flight write probes for both main server log and access log. If log directory permissions or a read-only filesystem prevent writing to file handlers (`PermissionError` / `OSError`), the daemon prints a diagnostic warning to `stderr` (captured by `journalctl`) and automatically falls back to console/journalctl logging without crashing Python or aborting daemon startup.
  - **Automated Service Reconciliation in Update**: Updated `update.sh` to automatically detect missing `LogsDirectory=`, `StateDirectory=`, and `RuntimeDirectory=` directives in existing systemd units and append them on upgrade, avoiding manual `systemctl edit` or `ExecStartPre` workarounds.

## [2.49.2] - 2026-10-20

### Fixed
- **ALSA Modprobe Slot Generator & Conflict Resolution (`backend/core/alsa_manager.py`, `install.sh`, `AlsaAudioSettingsCard.tsx`, `en.json`, `es.json`, `ca.json`)**:
  - **Exact Kernel Module Introspection**: Enhanced `AlsaManager.get_cards()` to query `/proc/asound/modules` (and `/sys/class/sound/cardX/device/driver`), resolving exact kernel module names (`snd_hda_intel`, `snd_asihpi`, `snd_aloop`, etc.) rather than attempting to guess module names from verbose hardware address/IRQ lines in `/proc/asound/cards`.
  - **Multi-Instance Module Pinning**: Fixed slot configuration generator for systems where multiple soundcards share the exact same kernel module (e.g. NVidia GPU HDMI + motherboard HD-Audio Generic). Emits clean array options (`options snd_hda_intel index=0,1 id=NVidia,Generic` and `options snd slots=snd_hda_intel,snd_hda_intel,snd_aloop`), eliminating card index gaps and invalid duplicate option directives.
  - **Conflict Auto-Remediation in Installer**: Updated `install.sh` (`configure_alsa_loopback`) to check if any `/etc/modprobe.d/*.conf` file already configures `slots=` or `snd-aloop`. When pinned slots are detected, automatically removes obsolete fallback `/etc/modprobe.d/snd-aloop.conf` (`index=-2`) to prevent modprobe index collisions.
  - **Live Diagnostics Re-Check Button**: Added a dedicated `🔄 Re-check` action in the ALSA Advisor banner allowing sysadmins to re-evaluate kernel cmdline and `/etc/modprobe.d/` changes on the fly without refreshing the browser or restarting services.
  - **Explicit Conflict Remediation Notice**: Added clear warning badge with copyable `sudo rm -f /etc/modprobe.d/snd-aloop.conf` command whenever negative index fallback conflicts are detected alongside pinned slots.
  - **Reboot Notice**: Added informational footer explaining that kernel command-line and modprobe driver slot bindings take effect upon system reboot.

## [2.49.1] - 2026-10-20

### Fixed
- **ALSA Kernel Advisor UI/UX & Universal Clipboard (`AlsaAudioSettingsCard.tsx`, `en.json`, `es.json`, `ca.json`)**:
  - **Universal Clipboard Integration**: Replaced direct `navigator.clipboard` calls with `copyToClipboard` from `frontend/src/utils/clipboard.ts`. This ensures copy actions succeed on LAN test nodes accessed via unencrypted HTTP where `navigator.clipboard` is restricted by browser security policies.
  - **IOMMU Remediation Layout**: Relocated `intel_iommu=pt iommu=pt` and its Copy button immediately adjacent to `(GRUB_CMDLINE_LINUX_DEFAULT):`, eliminating wide whitespace gaps on desktop displays.
  - **BIOS VT-d Alternative Note**: Added an advisory note suggesting disabling Intel VT-d directly in the BIOS as a simpler alternative when the system is not hosting virtual machines with PCIe passthrough.
  - **Visible Modprobe Snippet**: Rendered the full `/etc/modprobe.d/alsa-base.conf` snippet in a preformatted monospace block with `select-all` styling and dedicated 1-click copy action, making the generated configuration visible and easily selectable.

## [2.49.0] - 2026-10-20

### Added
- **ALSA & Kernel Hardware Advisor (`backend/core/alsa_manager.py`, `backend/main.py`, `backend/tests/test_alsa_advisor.py`, `AlsaAudioSettingsCard.tsx`)**:
  - **Intel VT-d (IOMMU) DMA Hazard Detection**: Proactively inspects kernel command line (`/proc/cmdline`) and IOMMU sysfs status (`/sys/class/iommu`) when AudioScience cards are detected. Warns sysadmins of strict page-translation modes that cause 32-bit DMA timeouts (`DMAR: [DMA Read NO_PASID] ... PTE Read access is not set`, HPI error 207 / 105) and offers 1-click copyable GRUB remediation (`intel_iommu=pt iommu=pt`).
  - **ALSA Soundcard Modprobe Slot Persistence**: Analyzes installed soundcards against `/etc/modprobe.d/` configurations to prevent asynchronous driver loading and device index shuffling (`hw:0` vs `hw:1`) across reboots. Automatically generates a clean, non-conflicting `/etc/modprobe.d/alsa-base.conf` snippet with explicit slots and 8 loopback substreams.
  - **Diagnostics API Endpoint**: Exposes `GET /api/settings/alsa/diagnostics` and feeds summary diagnostic flags to system telemetry.
  - **Compact Settings Advisor Banner**: Displays a responsive, non-intrusive diagnostic card directly beneath the soundcard selector in *Settings > ALSA Audio*, remaining completely hidden when no hazards or unpinned slots are detected.
  - **Installer Configuration Guard**: Hardened `install.sh` (`configure_alsa_loopback`) to inspect existing `/etc/modprobe.d/` files and preserve custom configurations, preventing accidental overrides or conflicting `index=-2` directives when `snd-aloop` is already pinned.
- **Host System & Service Uptime Telemetry (`backend/main.py`, `DashboardView.tsx`, `en.json`, `es.json`, `ca.json`)**:
  - **Dual Uptime Tracking**: Added `system_uptime_seconds` (via `psutil.boot_time()`) and `service_uptime_seconds` (tracking `ffmpeg-gui` systemd process uptime since module initialization) to WebSocket telemetry and status APIs.
  - **Dashboard SYSTEM STATUS Display**: Rendered side-by-side uptime indicators directly below CPU/RAM/GPU load bars in `DashboardView.tsx` with formatted `Xd Xh Xm` durations.
  - **Dashboard Semantic Badges**: Added contextual warning pills in the ALSA section under *HARDWARE & PERIPHERALS* alerting sysadmins to VT-d DMA hazards on AudioScience hardware and unpinned slot orders.

## [2.48.2] - 2026-10-20

### Fixed
- **AudioScience DSP Stability Shield & Staggered ALSA Teardown (`backend/core/alsa_manager.py`, `backend/core/process_manager.py`, `backend/utils/process_utils.py`, `backend/main.py`)**:
  - **Zero-Interference Busy Guard**: Implemented `AlsaManager.hardware_busy_guard()` (supporting both sync and async contexts) and `detect_alsa_card_index()`. During service start, stop, or reload transitions, real-time hardware telemetry queries (`amixer contents`) are bypassed and cached metrics are returned, eliminating PCI mailbox contention and DMA lockup on DSP chips (e.g. `snd-asihpi` C6205).
  - **WebSocket Polling Cadence Throttling**: Throttled `/ws/alsa/meters/{card_index}` polling interval for AudioScience cards (`is_asihpi`) from 100ms (10 Hz) to 300ms (~3.3 Hz), decreasing HPI mailbox commands by over 70% while frontend CSS transition smoothing maintains fluid VU meter animation.
  - **Graceful Process Termination**: Replaced abrupt raw `SIGKILL` in `cleanup_rogue_processes` with a graceful `SIGTERM` followed by a 1.5-second timeout before escalating to `SIGKILL`, allowing ALSA drivers to cleanly execute `snd_pcm_close()` and release hardware DMA buffers.
  - **Staggered Multi-Stream Shutdown**: In `ProcessManager.stop_all_processes`, processes sharing the exact same physical ALSA sound card (`hw:<card_idx>`) are now stopped sequentially with a 300ms delay between each process (~3 procs/sec), preventing concurrent `snd_pcm_close()` DMA collisions on the DSP during updates and service restarts while non-ALSA services continue stopping concurrently.


## [2.48.1] - 2026-10-20

### Fixed
- **PipeWire AES67 Transmitter Channel Routing & Node Affinity (`backend/core/pipewire_matrix_supervisor.py`, `backend/tests/test_pipewire_matrix_supervisor.py`)**:
  - Aligned transmitter target ports with native `libpipewire-module-rtp-sink` port names (`send_FL` / `send_FR`, `send_0`) and receiver source ports with `libpipewire-module-rtp-source` (`receive_FL` / `receive_FR`, `receive_0`).
  - Removed source sink ID (`s_id`) from transmitter `target_aliases`, preventing the patchbay supervisor from selecting the null-sink's own playback ports as target ports.
  - Enforced strict same-node affinity in `PipeWireMatrixSupervisor._match_ports()`, guaranteeing that stereo channel pairs (`p0` and `p1`) always belong to the exact same audio node and never mix across disparate nodes.
  - Added proactive detection and teardown of illegal self-loopback links (`monitor_* -> playback_*` on the same sink node) during reconciliation via `pw-link -d`, permanently eliminating feedback loop harmonic buzzing and comb filter oscillations.

## [2.48.0] - 2026-10-20

### Added
- **Configurable AoIP Timing & Network Jitter Profiles (`backend/core/pipewire_config.py`, `PipeWireConfigForm.tsx`, `en.json`, `es.json`, `ca.json`)**:
  - Added user-configurable AoIP packet cadence (`rtp_ptime_mode`: Relaxed Auto `2–20ms`, Balanced `4ms`, Strict `1ms`) in `PipeWireConfigForm.tsx` and `PipeWireConfigGenerator`, optimizing timerfd cadence and interrupt load for non-RT kernels and standard hardware.
  - Added configurable network jitter buffer depth (`jitter_buffer_ms`: Auto safe `4×Quantum`, `20ms`, `50ms`, `100ms`, `200ms`) with mathematical guardrails enforcing `effective_latency_ms >= ceil(3 * quantum_ms)`.
  - Displayed dynamic minimum safe latency badge in UI and disabled choices below `3×Quantum` to prevent audio underruns and buffer truncation.
- **Real-Time RAM & Storage Protection Circuit Breaker (`backend/core/process_manager.py`, `backend/tests/test_log_flood_shield.py`)**:
  - Implemented an in-place truncation circuit breaker in `ProcessManager._file_log_tailer()` that truncates flooded daemon logs in-place (`os.truncate(log_path, 0)`) when exceeding `rotation_max_bytes` (default 10 MB), protecting RAM partitions (`tmpfs` / SATADOM protection) from exhaustion.

### Fixed
- **PipeWire AES67 SSRC Resynchronization & Error-Only Logging (`backend/core/pipewire_config.py`, `backend/core/process_manager.py`, `backend/tests/test_pipewire_config.py`)**:
  - Added `sess.ignore-ssrc = true` on `libpipewire-module-rtp-source` (Remote AoIP Sinks), allowing receivers to automatically resynchronize when remote transmitter hubs restart with a new random RTP SSRC instead of dropping 100% of packets with `unexpected SSRC`.
  - Defaulted daemon log level to `ERROR` (`log.level = 1` / `PIPEWIRE_DEBUG = 1`) unless `debug_mode` is enabled, preventing high-frequency real-time `[W]` warnings from flooding disk and RAM storage.

## [2.47.1] - 2026-10-20

### Fixed
- **PipeWire AES67 RTP/SAP Stream Clocking & Listener Isolation (`backend/core/pipewire_config.py`, `backend/tests/test_pipewire_config.py`)**:
  - Replaced `node.passive = true` with `node.always-process = true` on `libpipewire-module-rtp-sink` (Tx) and `libpipewire-module-rtp-source` (Rx), resolving infinite buffer repetition loops, frozen vumeters, and parallel harmonic comb-filter lines in spectral analysis.
  - Added `node.always-process = true` to `support.null-audio-sink` adapters for all virtual and remote sinks, ensuring `Dummy-Driver` continuously advances the audio graph at the designated sample rate.
  - Restricted `libpipewire-module-rtp-sap` rules strictly to `announce-stream` (`matches = [ { sess.sap.announce = true } ]`), completely suppressing the default `create-stream` behavior that auto-spawned duplicate unmanaged RTP receivers whenever SAP announcements were received on the network.
  - Suppressed generation of `libpipewire-module-rtp-sap` when hubs only declare reception endpoints (`remote_sinks`), preventing unnecessary multicast SAP broadcast sockets.
  - Aligned AES67 RTP packet framing with `sess.min-ptime = 1`, `sess.max-ptime = 1`, `sess.latency.msec = 3`, `net.ttl = 32`, and `net.loop = false` matching the official AES67 specification.

## [2.47.0] - 2026-10-19

### Added
- **PipeWire Port Collision Detection & Task Protection (`backend/utils/port_validator.py`, `backend/tests/test_pipewire_ports.py`)**:
  - Added full `service_type == "pipewire_hub"` port extraction into `extract_ports_from_service()`, tracking Remote Sinks (AoIP Rx RTP UDP), Virtual Sinks (AES67 Tx RTP UDP), and SAP Discovery/Announcements (9875 UDP).
  - Enforced internal collision validation preventing duplicate `(multicast_ip, rtp_port)` configurations within the same hub while allowing standard AES67 multi-stream port sharing across distinct multicast IPs.
  - Implemented cross-service collision protection against `ffmpeg_stream` unicast/SRT/UDP listeners, `mediamtx_hub` RTSP/SRT ports, `icecast_server`, and the GUI web panel.
  - Allowed shared multicast SAP 9875 UDP discovery across multiple concurrent PipeWire hubs on the same host without false collision errors.
  - Connected `ScheduledTask` validation into `validate_service_port_conflicts()`, preventing collisions between active scheduled FFmpeg pipelines and services.
  - Guaranteed that auxiliary port auto-allocators (`get_next_available_mediamtx_ports`, `get_next_available_icecast_ports`, `get_next_available_desktop_display_and_vnc_port`) automatically bypass ports reserved by PipeWire Hubs.
- **Firewall Rule Generator & Network Port Matrix (`backend/core/network_inspector.py`, `FirewallPortMatrixCard.tsx`, `backend/tests/test_port_matrix.py`)**:
  - Integrated `pipewire_hub` into `get_active_port_matrix()` in `Settings -> Network`, exposing Remote Sinks (AoIP Rx), Virtual Sinks (AES67 Tx), SAP Discovery (9875 UDP), and PTPv2 Clock Sync (319/320 UDP).
  - Integrated `ffmpeg_stream` listener ports (SRT listener, UDP/RTP input) into the active port matrix.
  - Filtered inbound firewall rule generation via `requires_inbound_firewall`, outputting precise, reproducible UFW and iptables rules for AoIP Rx, SAP, and PTP while excluding egress-only multicast and localhost loopback bindings.
  - Added dedicated visual badges (`PIPEWIRE / AOIP` and `STREAM PIPELINE`) and service icons in `FirewallPortMatrixCard.tsx`.

## [2.46.0] - 2026-10-19

### Added
- **PipeWire Audio Hubs in System Backup & Restore (`backend/main.py`, `backend/database/models.py`, `BackupRestoreCard.tsx`, `test_backup_restore_api.py`)**:
  - Added granular `pipewire_hubs` selection toggle in system backup export request (`BackupExportRequest`) and Settings UI.
  - Added dedicated `sections["pipewire_hubs"]` in backup JSON export containing PipeWire Hub daemons, virtual sinks, remote network sinks (AES67 AoIP Rx), watchdog settings, and software build metadata, cleanly segregated from standard media streaming pipelines.
  - Added robust import restoration handler calling `migrate_and_validate_profile` to sanitize PTP clock domains and multicast prefixes on foreign host imports, while maintaining backwards compatibility for legacy backups containing `pipewire_hub` inside `services`.
  - Implemented name-based relational re-linking (`pipewire_hub_name`) in Virtual Desktops (`desktop_config.pipewire_service_id`) upon import, ensuring restored desktops seamlessly connect to the correct local PipeWire Audio Hub ID across systems.
  - Added PipeWire Hubs to export options, import preview metadata grid, and restore summary alerts in `BackupRestoreCard.tsx`.
  - Added getter/setter properties for `pipewire_config`, `desktop_config`, and `kiosk_config` on `Service` model in `backend/database/models.py`.
  - Added comprehensive automated unit tests covering PipeWire Hub backup export, restoration, legacy payload migration, and desktop re-linking in `backend/tests/test_backup_restore_api.py`.
- **Internationalization (`frontend/src/locales/en.json`, `es.json`, `ca.json`)**:
  - Registered translation keys `settings.backup.sectionPipeWireTitle` and `settings.backup.sectionPipeWireDesc` across English (SSOT), Spanish, and Catalan with 100% key parity.


### Fixed
- **ALSA Process Subdevice Binding Regression (`backend/main.py`, `backend/core/alsa_manager.py`, `AlsaAudioSettingsCard.tsx`)**:
  - Fixed premature early return in `analyze_alsa_process_info()` that set `subdevice_index = None`, which previously caused all active FFmpeg playout services sharing `pcmC0D0p` (such as AudioScience `hw:0,0,0`, `hw:0,0,1`, `hw:0,0,2` or snd-aloop subdevices) to falsely clump together into `PCM 0`.
  - Added kernel `/proc/asound/card{c}/pcm{d}{dir}/sub*/status` inspection reading `owner_pid` to accurately detect the active subdevice directly from ALSA procfs, with fallback to CLI device parsing (`hw:card,dev,sub`).
  - Added `subdevice_index` and `pcm_device` metadata extraction for `PCM <index>` groups in `AlsaManager.get_card_topology()`.
  - Hardened frontend `getGroupProcesses()` to perform exact `pcm_device` and `subdevice_index` matching, preventing false keyword matches on generic terms (like `pcm` matching `pcm_s16le` codec names).
- **ALSA Vumeter Polling Frequency Compromise (`backend/main.py`)**:
  - Tuned `sleep_interval` in `/ws/alsa/meters/{card_index}` from 0.50s (2 Hz) to 0.10s (10 Hz) for AudioScience cards, providing fluid, responsive visual level animations while remaining safely protected under single bulk `amixer contents` execution and `audio_hw_lock`.

## [2.45.3] - 2026-10-19

### Fixed
- **AudioScience DSP & Driver Crash Shield (`backend/core/audioscience_health.py`)**:
  - Implemented one-time capability discovery inspecting `hpicontrol.py -a <idx> controls` for `CONTROL_UNIVERSAL` status telemetry controls.
  - Eliminated repetitive invalid `cget 9` invocations on adapters without universal status controls (e.g., ASI5640 where Control 9 is a matrix volume control and ASI5810), preventing the kernel driver error `hpicmn.c:75 Header object 0 invalid`.
  - Permanently caches `has_telemetry: False` for non-telemetry cards, enforcing zero subsequent driver queries (0 subprocesses, 0 HPI mailbox calls).
  - Increased telemetry cache TTL to 30s and automatically skips polling whenever the ALSA Mixer WebSocket is active.
- **ALSA Mixer WebSocket Throttling & Mailbox Protection (`backend/core/alsa_manager.py`, `backend/main.py`)**:
  - Combined meter levels and jack sensor queries into `read_realtime_telemetry()` under a shared `audio_hw_lock`, executing `amixer contents` only once per iteration instead of twice.
  - Throttled WebSocket stream interval to 2 Hz (0.50s) for AudioScience (`asihpi`) adapters and 4 Hz (0.25s) for standard cards, reducing PCI mailbox transactions from 60/sec to 2/sec to eliminate `hpi6205.c` timeout lockups (`HPI error 207`).
  - Added active WebSocket client tracking (`active_mixer_ws_count`) to coordinate with hardware health collector.
- **ALSA Hardware Clock Protection & Sample Rate Shield (`frontend/src/components/codec/codecRegistry.ts`, `backend/core/builders/ffmpeg_builder.py`)**:
  - Removed `copy` from `OUTPUT_COMPATIBLE_CODECS.alsa.audio` and excluded ALSA destinations from `isPcmPassthroughViable()`, preventing direct streamcopy into ALSA outputs.
  - Enforced `pcm_s16le` transcoding and guaranteed explicit `-ar 48000` and `-ac 2` parameters on all ALSA hardware outputs, ensuring incoming streams (including 44.1 kHz streams or synthetic sine tones) cannot alter master hardware sample clocks.
  - Added explicit `-sample_rate` and `-channels` propagation on ALSA inputs when configured.
- **Graceful Watchdog Process Teardown (`backend/core/process_manager.py`)**:
  - Replaced immediate `SIGKILL` invocations in Watchdog timeout/stall blocks with `_safe_terminate_process()`, which delivers `SIGTERM` and awaits up to 1.5s for clean `snd_pcm_close()` teardown by `libavdevice/alsa` before escalating to `SIGKILL`.

## [2.45.2] - 2026-10-19

### Changed
- **PipeWire Preview Modal Tab Structure (`PipeWirePreviewModal.tsx`)**:
  - Reordered modal tabs to place the `AoIP / Network` tab penultimate and `Raw Telemetry` last, reflecting operational utility.
  - Homogenized tab button styling: removed emoji prefix and badge pill, aligning with standard `({count})` notation used across all tabs.
- **PTP Grandmaster Hierarchy & Non-Alarmist Feedback (`PipeWireConfigForm.tsx`, locales)**:
  - Differentiated local node master broadcast from remote external clocks using network inspection `is_local` metadata and IP address matching.
  - Eliminated false warning alerts on the Grandmaster node itself when running with priority 128.
  - Refactored PTP status banners into calm, non-alarmist states:
    - Displaying healthy BMCA secondary/backup topology in calm blue (`BMCA Backup`) when priority >= 200 and auto-inhibit is enabled, without displaying warning indicators or action buttons.
    - Providing clear informative guidance and optional "Set Backup Priority (200)" adjustment only when a contention scenario occurs (remote master detected and local priority <= 128).
    - Preventing redundant auto-seeding of priority 200 on the master node itself.
  - Added full translation key parity across English, Spanish, and Catalan.

## [2.45.1] - 2026-10-19

### Fixed
- **AoIP SAP Multicast Listener & Cross-Platform Datagram Protocol (`backend/core/aoip_discovery_supervisor.py`)**:
  - Replaced Python 3.11-specific `loop.sock_recvfrom` with universal `asyncio.DatagramProtocol` via `loop.create_datagram_endpoint`, resolving silent listener stalls and exceptions on Python 3.8-3.10 systems.
  - Upgraded multicast membership joining on designated interfaces using `struct ip_mreqn` with `imr_ifindex` (`socket.if_nametoindex`), guaranteeing physical NIC packet ingress on multi-NIC hosts regardless of system multicast routing tables.
  - Joined both AES67 standard (`224.0.0.56:9875`) and global SAP standard (`224.2.127.254:9875`) multicast groups with `SO_REUSEADDR` and `SO_REUSEPORT`.
  - Added explicit `INFO` logs when streams are discovered or removed, replacing suppressed `DEBUG` logs.
- **Frontend Stream Property Parity & Authentication (`PipeWirePreviewModal.tsx`, `PipeWireConfigForm.tsx`)**:
  - Added property aliases (`session_name`, `session_id`, `sample_rate`) matching frontend expectations in both `parse_sap_packet()` and modal rendering.
  - Added `Authorization: Bearer <token>` headers to `fetchGraphTelemetry` and `fetchAoIpDiscovery` API calls.
  - Hardened stream field fallback resolution and table rendering in `PipeWirePreviewModal`.

## [2.45.0] - 2026-10-19

### Added
- **AoIP Discovery Supervisor & SAP Radar (`backend/core/aoip_discovery_supervisor.py`)**:
  - Implemented RFC 2974 (SAP) and RFC 4566 (SDP) multicast packet parser and background supervisor listening on `224.2.127.254:9875`.
  - Discovers remote AES67 / Dante multicast audio sessions, parsing origin IP, multicast group, RTP port, channel count, sampling rate, audio encoding format (`L24`/`S24BE`, `L16`/`S16BE`), and PTP clock identities (`a=ts-refclk:ptp=IEEE1588-2008`).
  - Added REST endpoint `GET /api/pipewire/aoip-discovery` returning active supervisor state and real-time discovered stream table.
- **Persistent Remote AoIP Sinks in PipeWire Hub (`backend/core/pipewire_config.py`, `pipewire_matrix_supervisor.py`)**:
  - Added `remote_sinks` configuration schema enabling deterministic on-boot instantiation of virtual audio sink endpoints (`support.null-audio-sink`) and network receivers (`libpipewire-module-rtp-source`).
  - Implemented automatic hot-linking in `PipeWireMatrixSupervisor` connecting discovered or incoming RTP receiver streams (`rtp_rx_{id}`) to target landing sinks.
- **Dual Sink Lists & Assisted Import in `PipeWireConfigForm.tsx`**:
  - Added Section 4 dedicated to Remote AoIP Sinks (Rx) alongside Section 3 Local Virtual Sinks.
  - Added SAP discovery assistant with dropdown selector allowing 1-click importing of active network streams into persistent hub configuration, with manual override support.
- **Real-Time AoIP Radar & 1-Click Config Shortcut (`PipeWirePreviewModal.tsx`)**:
  - Added dedicated "AoIP / Network" tab displaying live PTPv2 clock synchronization state (Grandmaster IP, Clock ID, ptp4l state, priority/domain), configured remote sinks status (`Online / Linked` vs `Waiting for Stream`), and real-time LAN SAP radar.
  - Added `[ ⚙️ Configure in Hub ]` shortcut on discovered streams, seamlessly cloning and routing the stream into the Hub configuration form for review and persistence.
- **FFmpeg AoIP Ingest Integration (`InputSourcePanel.tsx`)**:
  - Integrated `remote_sinks` into the PipeWire audio input selector, cleanly organizing local buses (`Tx`) and remote streams (`Rx`) under descriptive `optgroups`.
- **Internationalization (i18n)**:
  - Added translation keys with 100% key parity across `en.json`, `es.json`, and `ca.json`.

## [2.44.2] - 2026-10-16

### Added
- **PTP Backup Priority 1-Click Action & Auto-Seed (`PipeWireConfigForm.tsx`)**:
  - Automatically seeds `priority1 = 200` (Backup Master mode) when configuring a new PipeWire service on an interface where an external Grandmaster is already detected.
  - Added responsive 1-click action button `[ 🛡️ Set Backup Priority (200) ]` directly inside the amber status banner when another Grandmaster is detected and local priority is `< 200`.
  - Added visual badge `✓ Backup Node (Priority 200)` next to the Priority 1 input and in the status banner when priority is 200 or higher.
  - Decoupled clock priority adjustment completely from the multicast IP prefix `Recalc` button.
  - Added translation keys with 100% key parity across `en.json`, `es.json`, and `ca.json`.

## [2.44.1] - 2026-10-16

### Fixed
- **PipeWire `ptp4l` IPC UDS Sockets Permission Denied in `/var/run` (`PipeWireConfigGenerator`)**:
  - Explicitly configured `uds_address /dev/shm/ptp4l_{service_id}.uds` and `uds_ro_address /dev/shm/ptp4lro_{service_id}.uds` in `ptp4l.conf`.
  - Prevents `ptp4l` from attempting to create sockets in root-owned `/var/run/` (`uds: bind failed: Permission denied`), allowing unprivileged `ffmpeg-gui` execution without marking ports as `FAULTY`.
  - Added cleanup of lingering `.uds` socket files in `ProcessManager` upon service shutdown.
- **Modern IEEE 1588-2019 Server Directive**:
  - Replaced deprecated `masterOnly` directive with modern standard `serverOnly` in `ptp4l.conf`, resolving linuxptp deprecation warnings.
- **Linux Kernel Capabilities for Non-Root PTP Execution (`setup-system-capabilities.sh`, `install.sh`)**:
  - Added automatic capability assignment on `/usr/sbin/ptp4l`: `cap_net_bind_service,cap_net_admin,cap_net_raw,cap_sys_time=+ep`.
  - Extended systemd service unit `CapabilityBoundingSet` and `AmbientCapabilities` to include `CAP_NET_ADMIN`, `CAP_NET_RAW`, and `CAP_SYS_TIME`.
- **Fast Multicast PTP Detection Probe (`network_inspector.py`)**:
  - Enhanced `probe_network_ptp_master()` to probe both port 319 (Sync events, sent at 8 packets/sec in AES67) and port 320 (Announce).
  - Enables instant and reliable passive discovery of active Grandmasters across nodes without missing transmission windows.

## [2.44.0] - 2026-10-16

### Added
- **NIC PTP Capability Tri-State Audit (`ethtool -T`)**:
  - Implemented automatic network interface timestamping audit classifying adapters into three clear tiers:
    - 🟢 `hardware`: Hardware timestamping supported (`SOF_TIMESTAMPING_TX_HARDWARE` / `/dev/ptpX`).
    - ⚠️ `software`: Software timestamping supported (`SOF_TIMESTAMPING_TX_SOFTWARE`).
    - 🔴 `none`: No PTP timestamping support detected.
  - Added visual status badges directly in the PipeWire Hub network interface selector and card displays.
- **Active Network PTP Master Discovery**:
  - Added non-intrusive multicast probe listening on `224.0.1.129:320` to detect active PTP Announce packets from external Grandmasters on the local subnet.
  - Returns `active_ptp_master` with detected state and source IP in network capability audit.
- **Managed `ptp4l` Master Clock Sidecar with BMCA Auto-Inhibition**:
  - Integrated `ptp4l` as an auxiliary daemon tied directly to the PipeWire Hub lifecycle in `ProcessManager`.
  - Configured ephemeral configurations safely stored in `/dev/shm/ptp4l_{id}.conf` with strict file permissions (`0o600`).
  - Added BMCA auto-inhibition toggle (`ptp_auto_inhibit`, default: `true`):
    - When enabled, `ptp4l` runs in standard BMCA negotiation mode, yielding smoothly if an external Grandmaster is present.
    - When disabled, enforces `masterOnly=1` with visual collision alarms if another Grandmaster is active.
  - Added intercompatibility tuning parameters: `priority1` (0-255, default 128), `domain` (0-127, default 0), and profile selection (`aes67` [8 sync/s, DSCP 46/34] vs `ieee1588` [1 sync/s]).
- **Profile Import PTP Sanitization (`migrate_and_validate_profile`)**:
  - Automatically resets `auto_inhibit = True` and elevates `priority1 >= 200` (backup slave mode) on imported service configurations to guarantee newly cloned nodes do not disrupt existing broadcast Grandmasters.
- **System Dependencies**:
  - Added `ethtool` and `linuxptp` to Debian/Ubuntu, RHEL/Fedora, and Arch installation scripts (`install.sh`) and documentation (`INSTALL.md`).

## [2.43.1] - 2026-10-15

### Fixed
- **PipeWire Hub Nested Config Profile Import Sanitization (`migrate_and_validate_profile`)**:
  - Fixed profile import sanitization when `aes67_network` and `virtual_sinks` are nested under `config.pipewire_config` (standard payload structure from UI export).
  - Automatically resolves foreign physical network interfaces (`interface`) to local active IPv4 interfaces, re-seeding the IP address, base multicast prefix (`239.69.X`), and all virtual sink multicast destination IPs.
  - Detects foreign `239.69.X.Y` multicast destination IPs and re-seeds them to the local node's canonical prefix (`PipeWireConfigGenerator.get_canonical_sink_multicast_ip()`), preventing silent collisions when cloning configurations across nodes.
- **Frontend Multicast Recalculation & Missing Interface Auto-Adaptation (`PipeWireConfigForm.tsx`)**:
  - Fixed Recalc button behavior: now re-derives canonical base multicast prefix from the active local NIC and automatically re-seeds ALL virtual sinks' multicast IPs (`${newPrefix}.${index + 1}`) and sequential RTP ports (`5004 + index * 2`), updating SAP names with the local node identifier.
  - Added dedicated `[ ↻ Recalc Sinks ]` button in the Virtual Sinks Manager header.
  - Auto-adapts `selectedInterface` when loading imported configurations where the original NIC does not exist on the local host, preventing state/select desynchronization.
  - Added animated visual feedback badges (`✓ Synchronized (239.69.X.X)`) on route recalculation.
  - Reordered form sections so that **AES67 / Dante Broadcast Network Module** appears as Section 2 (immediately after General Info) and **Virtual Sinks Manager** as Section 3, ensuring network interface, PTP clock, and base multicast prefix are configured before declaring virtual sinks.

## [2.43.0] - 2026-10-15

### Added
- **Canonical AoIP (AES67 / Dante) Multicast Addressing (`239.69.<host_ip_last_octet>.<sink_index>`)**:
  - Implemented deterministic canonical multicast address calculation in `PipeWireConfigGenerator.get_canonical_base_multicast_prefix()` and `get_canonical_sink_multicast_ip()`, mapping each host's IPv4 last octet into the RFC 2365 / AES67 `239.69.X.X` administrative multicast range.
  - Automatically avoids multicast IP collisions across distinct nodes in the same broadcast domain (e.g. `test1` on `.11` streams on `239.69.11.1+`, while `test3` on `.13` streams on `239.69.13.1+`), ensuring Layer 2 IGMP Snooping switches isolate audio streams without flooding.
  - Retained full manual operator editability for custom multicast base prefixes and individual sink IP/port assignments.
- **Intelligent Service Profile Import Sanitizer (`migrate_and_validate_profile`)**:
  - Automatically sanitizes imported PipeWire Hub JSON profiles across environments (e.g. importing profiles from `test1` to `test3`).
  - Resolves foreign or missing physical network interface names (`interface`) to local host active IPv4 adapters, updating local IP addresses seamlessly.
  - Re-seeds canonical base multicast prefixes and sink multicast IPs if they originated from a foreign host IP, while preserving user-defined custom multicast routes.
  - Dynamically updates SAP session names (`sap_name`) to replace foreign hostnames with local host identifiers without duplicating strings (`test1 aes_bus` -> `test3 aes_bus`).
  - Validates PipeWire software builds (`software_build_id`), gracefully resolving to local ready PipeWire engines if the foreign build ID does not exist.
- **Multicast Validation & Active Collision Detection Endpoint (`/api/pipewire/validate-multicast`)**:
  - Added REST endpoint to validate multicast IPv4 syntax, standard AES67 range compliance (`239.69.0.0/16`), and reserved control protocol range warnings (`224.0.0.0/24` for SAP, PTP, IGMP).
  - Queries active database services to alert operators of route collisions against other local PipeWire Hubs, providing IGMP advisory warnings if duplicate multicast IPs share different UDP ports.
- **UI Collision Guard & Locked SAP Hostname Badging (`PipeWireConfigForm.tsx`)**:
  - Added Base Multicast Prefix input field with a one-click `[ ↻ Recalc ]` button to re-derive canonical prefixes directly from the selected NIC.
  - Locked the machine hostname prefix visually (`[ 🖥️ test1 ]`) next to the editable sink suffix with live SDP session preview (`s=test1 aes_bus`), preventing operator naming confusion.
  - Enforced zero-lag in-memory duplicate route validation and asynchronous `onBlur` network validation, displaying error banners and disabling submission when internal collisions exist.
- **Multi-Language Parity (i18n)**:
  - Added translation keys for canonical base prefixes, recalculation, SAP locked host badges, and collision alerts in `en.json`, `es.json`, and `ca.json` with 100% key parity.

## [2.42.1] - 2026-10-15

### Fixed
- **AES67 Virtual Sink Monitoring & PulseAudio Capture Parity**:
  - Maintained `support.null-audio-sink` instantiation in `context.objects` for all virtual sinks (including AES67 buses) with `adapter.auto-port-config = { mode = dsp, monitor = true, position = preserve }`. This ensures local consumers capturing from `<sink_id>.monitor` via `-f pulse` or ALSA bridge receive audio frames reliably without timing out.
  - Decoupled `libpipewire-module-rtp-sink` as a dedicated network transmitter stream (`node.name = rtp_tx_<sink_id>`) using `target.object = <sink_id>`, `sess.sap.announce = true`, `stream.dont-remix = true`, and `node.passive = true` without overriding `media.class = "Audio/Sink"`.
- **Multi-Architecture Library Path Resolution for PipeWire CLI Tools (`pw-link`)**:
  - Expanded `LD_LIBRARY_PATH` resolution in `PipeWireMatrixSupervisor` to check multi-arch library directories (`lib`, `lib64`, `lib/x86_64-linux-gnu`, `lib/aarch64-linux-gnu`) alongside `PIPEWIRE_NO_DBUS = 1` and `PIPEWIRE_NO_RT = 1`, preventing shared object loading errors (`libpipewire-0.3.so.0`) on Debian/Ubuntu systems during background matrix reconciliation.
- **Explicit AES67 Transmitter Desired Link & Matrix Telemetry**:
  - Added explicit routing reconciliation for `sink.monitor -> rtp_tx_<sink_id>` in `PipeWireMatrixSupervisor._resolve_desired_links()`, ensuring active patchbay verification and real-time visualization of network broadcast routes in the UI graph inspector modal.

## [2.42.0] - 2026-10-15

### Added
- **Native PipeWire 1.x Modular AES67 Architecture (`libpipewire-module-rtp-sap` & `libpipewire-module-rtp-sink`)**:
  - Refactored `PipeWireConfigGenerator` to generate decoupled modern PipeWire 1.x network audio modules.
  - Automatically loads `libpipewire-module-rtp-sap` with multicast announcement parameters (`224.0.0.56:9875` on `local.ifname`) whenever AES67 is enabled on any virtual bus.
  - Configures AES67 sinks directly via `libpipewire-module-rtp-sink` using `local.ifname`, `source.ip`, `destination.ip`, `destination.port`, `audio.format = "S24BE"`, and `stream.props = { media.class = "Audio/Sink", sess.sap.announce = true }`, bypassing redundant null-audio-sink collision.
- **Hardware NIC Conflict Prevention & Multi-Hub In-Use Detection**:
  - Extended `PipeWireConfigForm.tsx` to detect and audit active network interfaces currently held by other running PipeWire Hubs for AES67 broadcast.
  - Disabled and annotated occupied interfaces in the dedicated audio NIC dropdown (`[In use by: Hub #{id}]`), and introduced an informative conflict banner with submit button lock to prevent PTP clock and SAP port contention on single-NIC hosts.
- **PipeWire Version Guard in Software Forge (`>= 1.0.0`)**:
  - Filtered remote git tags in `GET /builds/tags/pipewire` to offer only supported modular versions (`>= 1.0.0`).
  - Added frontend compile validation in `BuildFormModal.tsx` that warns and blocks compilation of legacy `0.3.x` branches.
  - Enforced server-side validation in `PipeWireRecipe.compile()` to abort compilation early if sub-1.0 tags are requested.
- **Multi-Language Parity (i18n)**:
  - Added translation keys for Forge PipeWire minimum version requirements and NIC in-use conflict banners across `en.json`, `es.json`, and `ca.json` with 100% key parity.

## [2.41.4] - 2026-10-15

### Fixed
- **PipeWire Hub & Matrix Supervisor Resilience Across Warm Reloads (`update.sh`)**:
  - Automatically re-instantiates and launches `PipeWireMatrixSupervisor` during `reattach_process` when the backend restarts via `update.sh` or systemd service reload.
  - Implemented self-healing `get_or_create_pipewire_supervisor` across telemetries, REST matrix inspection, and startup reconciliation, ensuring surviving PipeWire hub daemons are never orphaned without an active patchbay supervisor.
  - Resolved missing node detection in `_resolve_desired_links` and `_check_and_trigger_ffmpeg_reconnect` by checking liveness across both active subprocess instances and `reattached_pids` via `psutil.pid_exists`.
- **Automatic Kiosk Browser Audio Recovery & Socket Refresh**:
  - Extended cascading consumer restart (`_restart_dependent_pipewire_consumers`) to detect both active and reattached Kiosk browser processes targeting a Virtual Desktop with PipeWire audio.
  - Ensures Chromium and Firefox automatically refresh their PulseAudio unix socket (`/tmp/ffmpeg-gui/pipewire-{id}/pulse.sock`) after PipeWire daemon restarts, preventing dead audio pipelines without disrupting the X11 display.

## [2.41.3] - 2026-10-15

### Added
- **Human-Friendly Aliases in PipeWire Preview Modal & Graph Inspector**:
  - Extended `PipeWireMatrixSupervisor` and `ProcessManager.get_pipewire_telemetry` with database entity lookup, resolving human-readable service aliases and task names for dynamic sinks, FFmpeg streams, and Kiosk browsers.
  - Updated `PipeWirePreviewModal.tsx` to prominently display human entity labels alongside `#{id}` badges across Audio Nodes, Dynamic Patchbay Matrix Routes, and Active Graph Links, demoting raw node IDs (`kiosk_13`, `ffmpeg_service_15`) to secondary monospace details.
- **Intelligent PCM-to-PCM Codec Copy Auto-Suggestion**:
  - Introduced `isPcmPassthroughViable` in `codecRegistry.ts` to identify lossless passthrough viability between uncompressed audio sources (`alsa`, `pipewire`, `decklink`, `lavfi_audio`) and sinks (`alsa`, `pipewire`).
  - Prioritized streamcopy (`-c:a copy`) at the top of available audio codecs for PCM routes to eliminate CPU transcoding overhead, prevent resampling artifacts, and minimize latency.
  - Added contextual recommendation and status banners in `AudioCodecPanel.tsx` and `ProcessConfigForm.tsx` with a 1-click action button (`[⚡ Use Stream Copy]`).
  - Automatically defaults audio codec to `copy` when configuring routes between uncompressed PCM endpoints.
- **Mandatory LCD Alias & Real-Time Auto-Suggestion**:
  - In `ProcessConfigForm.tsx`, typing a service or task name automatically suggests an LCD alias (sanitized to 12 alphanumeric characters, spaces, hyphens, and underscores).
  - Enforced mandatory alias validation in the Forge compiler form to ensure all processes have clean labels for hardware displays and PipeWire patchbay routing.
- **Multi-Language Parity (i18n)**:
  - Registered translation keys for node entity labels, alias validation, and PCM passthrough banners in `en.json`, `es.json`, and `ca.json` with 100% key parity.

### Fixed
- **PipeWire & AES67 Output Configuration Persistence**:
  - Whitelisted `'pipewire'`, `'pipewire_hub'`, and `'aes67'` output types in `sanitize_output_config_data` (`backend/main.py`) to prevent `provider_service_id` and `pipewire_service_id` from being stripped on save, service update, and database daemon boot sanitization.
  - Hardened `DependencyManager.sync_auto_dependencies` to protect PipeWire/AES67 outputs from having their provider keys purged during reconciliation.
- **Deterministic Service Naming in FFmpeg Command Builder**:
  - Updated `FFmpegCommandBuilder` (`_append_input` and `_append_output`) to inspect `.service_type` on SQLAlchemy `Service` models, resolving deterministic `-name ffmpeg_service_{id}` (instead of falling back to `ffmpeg_proc_{id}`).
- **Implicit PipeWire Hub Fallback & Multi-Alias Port Resolution**:
  - Added single-hub fallback in `PipeWireMatrixSupervisor._resolve_desired_links`, `ProcessManager.start_process`, and `TaskManager.start_task_process`: if only one PipeWire Hub exists in the system, services and tasks with PipeWire inputs/outputs automatically bind to that hub even if `provider_service_id` was omitted.
  - Expanded port resolution aliases in `PipeWireMatrixSupervisor` to match `ffmpeg_service_{id}`, `ffmpeg_proc_{id}`, `ffmpeg_{id}`, the service display name, and generic client tokens.
  - Added support for ScheduledTasks producing/publishing audio directly to PipeWire virtual sinks.


### Added
- **Human-Readable PipeWire Links & Dynamic Matrix Routes UI (`PipeWirePreviewModal.tsx`)**:
  - Enriched graph telemetry resolving node names and port names for all active links (`master_bus:monitor_FL → ffmpeg_service_1:input_FL`).
  - Added dedicated **Dynamic Patchbay Matrix Routes** section in the Links tab displaying high-level routing pairs (`Kiosk #13 -> master_bus`, `master_bus.monitor -> FFmpeg Service #1`) with real-time status pills (`Linked`, `Pending Source`, `Pending Target`, `Linking`).
  - Added manual **Reconcile Now** action button triggering immediate patchbay convergence.
  - Multi-language translation support (`en.json`, `es.json`, `ca.json`) with 100% key parity and strict CSS theme tokens.

- **FFmpeg Auto-Reconnect & Cascading Restart on PipeWire Hub Lifecycle**:
  - Implemented `ProcessManager._restart_dependent_ffmpeg_consumers` to automatically cascade a graceful restart to running FFmpeg services when their PipeWire Hub provider starts or restarts.
  - Added active connection watchdog in `PipeWireMatrixSupervisor` that monitors running FFmpeg transcode processes and triggers reconnection if their PulseAudio node disappears from the PipeWire graph for $\ge 6$ seconds (with 30-second cooldown protection).
  - Explicitly preserved Virtual Desktop and Kiosk processes without unnecessary restarts (kiosks reconnect to PulseAudio sockets automatically once unmuted).
  - Added unit test coverage in `test_pipewire_process.py` and `test_pipewire_matrix_supervisor.py`.

## [2.41.0] - 2026-10-14

### Added
- **Dedicated Companion PipeWire Matrix Supervisor (`PipeWireMatrixSupervisor`)**:
  - Independent 1:1 background companion worker bound to the lifecycle of each active `pipewire_hub` instance.
  - Automatically reconciles dynamic audio patchbay routing between browser outputs (Kiosk/Desktop), virtual null sinks, and FFmpeg recording/playout streams in real time.
  - Resilient port matching algorithm (`_match_ports`) with directional separation (outputs vs inputs) supporting exact names, client aliases (`Chromium`, `Firefox`, `cubeb`), and channel index tokens (`output_0`/`output_1`, `FL`/`FR`).
  - Hot routing without restarts: dynamically reconciles connections on service create, update, delete, start, and stop events without interrupting active PipeWire daemons.
  - REST API endpoints for matrix observability: `GET /api/services/{id}/pipewire/matrix` and `POST /api/services/{id}/pipewire/matrix/reconcile`.
  - Comprehensive unit test suite (`test_pipewire_matrix_supervisor.py`).

### Changed
- **Replaced Myopic 10-Second Linker**:
  - Replaced the previous 10-second bounded polling method (`_ensure_pipewire_links`) in `ProcessManager` with event-driven notifications (`notify_pipewire_matrix_change()`) dispatched to the active hub companion supervisor.
  - Browser audio ports appearing late (e.g. after user unmutes web players or finishes buffering) are now immediately captured and connected at any point during process execution.
  - Ingest from virtual sink monitors (`<sink>.monitor`) to FFmpeg playout and capture streams is automatically established and maintained.

### Added
- **Asynchronous Headless PipeWire Linker (`ProcessManager._ensure_pipewire_links`)**:
  - Automatically queries active audio ports via `pw-link -o` and dynamically links browser audio ports (`Chromium:output_FL/FR`, `Firefox:output_FL/FR`) directly to virtual sink playback ports (`<sink>:playback_FL/FR`).
  - Implements fast bounded polling loop (<100ms first check, 10s maximum duration) that prevents browser audio buffer stalls and stream suspensions without a standalone session manager daemon.
  - Zero log spam: emits clean structured telemetry logs (`[PipeWireLinker]`) and terminates gracefully without infinite loops upon successful link or client process exit.
  - Reusable CLI binary resolution helper (`_get_pipewire_tool_binary`) supporting both custom Forge build directories and host system PATH.

### Changed
- **Headless PipeWire Minimalist SPA Architecture**:
  - Removed redundant modules (`libpipewire-module-session-manager`, `libpipewire-module-client-device`, and `libpipewire-module-spa-device-factory`) from headless daemon configuration to ensure fast startup and clean socket initialization without D-Bus contention.
  - Added `stream.properties = { adapter.auto-port-config = { mode = dsp } }` and sink adapter monitor properties for native port mapping.
  - Injected deterministic client `-name` (`ffmpeg_<type>_<id>`) and `-stream_name` for all FFmpeg PulseAudio demuxers and muxers.

### Fixed
- **Chromium Kiosk Audio Isolation under PipeWire**:
  - Omitted `--alsa-output-device` and bypassed ALSA loopback `.asoundrc` generation when Virtual Desktop audio backend is set to `pipewire_hub`.
  - Added `AudioServiceSandbox` to `--disable-features` in Chromium launch arguments, allowing seamless native connection to headless PipeWire pulse socket without root D-Bus requirements.

## [2.39.1] - 2026-10-09

### Fixed
- **FFmpeg Version Detection & Deprecated `-vsync` Resolution**:
  - Fixed `get_ffmpeg_version` regex to support Git tag prefix `n` (e.g. `n7.1`, `n9.0.2`), version prefix `v`, and Git snapshots (`N-118000`).
  - Resolved `Unrecognized option 'vsync'` crash on FFmpeg 7+ by correctly detecting versions >= 5.1 and generating `-fps_mode` instead of the removed legacy `-vsync` flag.
  - Updated modern default fallback from legacy 4.4 to 7.0 for future-proof compatibility with modern FFmpeg releases.

## [2.39.0] - 2026-10-09

### Added
- **First-Class PulseAudio / PipeWire Client Integration (`-f pulse`)**:
  - Elevated PulseAudio / PipeWire client library (`libpulse`) to core system requirement alongside ALSA (`libasound2`).
  - Added `libpulse-dev` (Debian/Ubuntu), `pulseaudio-libs-devel` (Fedora), and `libpulse` (Arch) to `install.sh` system dependencies and `INSTALL.md`.
  - Added `libpulse` dependency verification (`pkg-config --exists libpulse` with `/usr/include/pulse/pulseaudio.h` fallback) in `BuildManager`.
  - Added `--enable-libpulse` compilation flag in `FfmpegRecipe` to build both `pulse` input device (`-f pulse -i <sink>.monitor`) and `pulse` output device (`-f pulse <sink>`) in custom Forge FFmpeg builds.
  - Added `libpulse` package mappings for Debian, Fedora, and Arch in `ForgeView.tsx`.


### Added
- **PipeWire Universal Audio Matrix (Inputs & Outputs)**:
  - Phase 4 of PipeWire roadmap: full input and output audio integration for FFmpeg streams and scheduled tasks.
  - **FFmpeg Command Generation**:
    - Input: captures uncompressed audio directly from PipeWire virtual monitors (`-f pulse -i <sink>.monitor`).
    - Output: injects uncompressed audio into PipeWire virtual sinks (`-f pulse <sink>`).
    - Pure audio protections: automatically suppresses video stream maps (`-vn`) and disables secondary video preview commands for audio-only PipeWire processes to prevent FFmpeg crashes.
  - **Direct Stream Copy (`-c:a copy`) Audio Matrix**:
    - Preserves bit-perfect 0% CPU PCM passthrough between raw audio sources and destinations (`pipewire` ↔ `alsa`, `pipewire` ↔ `pipewire`, `pipewire` ↔ `file`/`rtsp`/`rtp`).
    - Excludes `copy` when routing uncompressed raw sources to compressed destinations (`icecast`, `rtmp`, `whip`, `hls`).
    - Excludes `copy` when routing compressed inputs to raw PCM destinations (`alsa`, `pipewire`), forcing `pcm_s16le`.
  - **On-Demand Subprocess Leasing & Environment Variable Injection**:
    - Automatic lease acquisition (`acquire_lease(pw_id, lease_holder=f"service:{process_id}")`) on PipeWire Hub daemons when FFmpeg processes start.
    - Automatic lease release with auto-stop on process shutdown.
    - Subprocess environment injection: `PULSE_SERVER=unix:/tmp/ffmpeg-gui/pipewire-{pw_id}/pulse.sock` and `PIPEWIRE_RUNTIME_DIR=/tmp/ffmpeg-gui/pipewire-{pw_id}` into FFmpeg workers and scheduled task runners.
    - Dependency manager automatic stream linking via `extract_provider_id`.
  - **UI / Frontend Integration**:
    - `InputSourcePanel`: integrated PipeWire Audio Hub input source with Hub dropdown, Virtual Audio Bus monitor target selector (`.monitor`), and active status badges.
    - `DestinationPanel`: integrated PipeWire Audio Hub output destination with Hub dropdown, Target Virtual Audio Sink selector (displaying channels and AES67 multicast status), and broadcast recipe guide.
    - `ProcessConfigForm`: added `pipewire` to `AUDIO_ALLOWED_TYPES`, pure audio toggling rules, form validation, and secondary input migration.
    - Localized translations across English, Spanish, and Catalan with 100% key parity.

## [2.37.5] - 2026-10-08

### Fixed
- **ALSA Input and Playout Device Selector Mode Switching & Infinite Loop**:
  - Replaced ambiguous toggle link with an explicit segmented mode selector (`Detected Devices` vs `Manual Input`) across both `InputSourcePanel` and `DestinationPanel`.
  - Fixed infinite state reconciliation loop where clicking the list toggle repeatedly reverted back to manual mode and caused UI flicker when `config.device` held a non-hardware string (e.g. `default`).
  - Strict separation of concerns: in `Detected Devices` mode, only hierarchical Sound Card and Subdevice dropdown selectors (along with `System Default (default)`) are displayed with no redundant manual text field; in `Manual Input` mode, only the custom string input is shown.
  - Styled `Refresh` button with actionable background, border, and spinner, visible only in `Detected Devices` mode to avoid redundancy during manual typing.
  - Added synthesized card hierarchy fallback if hierarchical device queries fail, ensuring card selectors populate from flat device lists.

## [2.37.4] - 2026-10-08

### Added
- **Human-Readable Service & Task Aliases in Active Lease Badges**:
  - Implemented `resolve_lease_display_name()` in `backend/main.py` resolving raw lease identifiers (`service:<id>`, `desktop:<id>`, `kiosk:<id>`, `task:<id>`, and `peer:<name>`) to human-readable process aliases or names.
  - Exposed `active_leases_raw` alongside `active_leases` in both `/api/processes` and `/ws/telemetry` for backward compatibility.
  - Updated hover tooltips across `DesktopServiceCard`, `PipeWireServiceCard`, `MediaMtxServiceCard`, `IcecastServiceCard`, `MediaMtxPreviewModal`, and `IcecastPreviewModal` to display localized strings with process aliases (e.g., `Active connected consumers: Tac12 Kiosk, CTE Agenda Kiosk`).
  - Added localized translation keys `common.activeConnectedConsumers` and `common.activeConnectedBroadcasters` across English, Spanish, and Catalan.

## [2.37.3] - 2026-10-08

### Fixed
- **In-Memory Active Leases Loss on Backend Restart & Reattach**:
  - Implemented `reconcile_active_leases()` in `DependencyManager` executed on startup to rebuild in-memory lease tracking for all active/running services (Virtual Desktops, Kiosks, FFmpeg streams, and PipeWire Hubs) without requiring manual service restarts.
  - Re-registered active leases in `reattach_process()` so reattached services immediately restore their lease holder records on PipeWire Hub and Virtual Desktops.
  - Fixed Kiosk dependency auto-detection in `sync_auto_dependencies()` to support `target_desktop_service_id` alongside legacy `desktop_service_id`.

## [2.37.2] - 2026-10-08

### Fixed
- **Process Manager `spawn_lock` Deadlock on On-Demand PipeWire Hub Leases**:
  - Moved PipeWire Hub lease acquisition for Virtual Desktops and Kiosks to execute *before* acquiring `spawn_lock`. This prevents non-reentrant `asyncio.Lock` deadlocks when starting desktop/kiosk consumers with the PipeWire Hub initially stopped.
  - Removed duplicate lease acquisition blocks under `spawn_lock`.
- **Service Pinning Loss on Backend Restart / Reattach**:
  - Automatically marks alive reattached processes as pinned (`dependency_manager.mark_pinned(process_id)`) upon backend startup. This prevents provider daemons (such as PipeWire Hub) from being auto-stopped prematurely when an associated consumer desktop or kiosk is stopped.
  - Added PipeWire Hub to startup log tailing on reattachment.
- **Stale X11 Display Lock Recovery for Virtual Desktops**:
  - Added pre-launch detection and removal of dead `/tmp/.X{display_num}-lock` and `/tmp/.X11-unix/X{display_num}` sockets before spawning Xvfb, eliminating startup failures after unexpected service terminations.

## [2.37.1] - 2026-10-08

### Added
- **2-Level Hierarchical ALSA Audio Selector (Input & Playout)**:
  - Added card and subdevice level selection for both capture (`InputSourcePanel`) and playout (`DestinationPanel`).
  - Level 1: Sound Card / Host Hardware Selector (`HDA Intel`, `AudioScience ASI5810`, `ALSA Loopback`).
  - Level 2: Subdevice / Channel Selector (`Line In 1`, `hw:2,0,0`, etc.).
  - Added dedicated manual string input toggle (`✏️ Manual` / `📋 List`) with instant fallback to custom strings (`hw:...`, `plughw:...`, `default`).
  - Added on-demand refresh button (`🔄`) allowing re-probing devices without page reloading.
  - Hierarchical API endpoints `/alsa/devices-hierarchical` and `/alsa/playback-devices-hierarchical`.

### Fixed
- **PipeWire Graph & Node Inspector Preview Hang**:
  - Loaded `libpipewire-module-spa-node-factory` and `libpipewire-module-link-factory` in the PipeWire daemon configuration, enabling PipeWire client registry synchronization (`pw-dump`) to complete without timing out.
  - Hardened daemon telemetry queries with dedicated 5.0s timeouts and explicit process cleanup.
- **FFmpeg Engine Binary Resolution & Recipe Import Sanitization**:
  - Prevented non-FFmpeg engines (such as Icecast or MediaMTX) from being inadvertently executed with FFmpeg arguments when recipe build IDs mismatch target environments.
  - Recipe import now sanitizes engine build IDs and automatically resynchronizes local managed Icecast provider credentials, resolving the 401 Unauthorized regression.
- **ALSA Sound Card Disappearance with `snd-aloop`**:
  - Replaced slow subprocess `arecord -l` / `aplay -l` scanning with direct kernel parsing of `/proc/asound/cards` and `/proc/asound/pcm*`, eliminating timeouts when `snd-aloop` is loaded alongside multi-channel cards.

## [2.37.0] - 2026-10-07

### Added
- **Virtual Desktop Dual Audio Subsystem (ALSA Loopback vs PipeWire Audio Hub)**:
  - Added selectable audio backend in `DesktopConfigForm`: operators can toggle between traditional `ALSA Loopback (snd-aloop)` and `PipeWire Audio Hub`.
  - Automatic discovery and selection of configured PipeWire Hub daemons and their target Virtual Audio Sinks (`mix_bus`, `kiosk_bus`, etc.).
  - Visual badges indicating when target Virtual Sinks have active network AES67/Dante broadcast (Tx).
  - Preserved 100% backward compatibility for existing ALSA Loopback setups (Chesterton's Fence).
- **Automated PipeWire Hub On-Demand Lease Lifecycle for Desktops & Kiosks**:
  - Virtual Desktops automatically acquire leases (`desktop:{id}`) on the target PipeWire Hub at startup and release them at shutdown.
  - Kiosks automatically acquire dependent leases (`kiosk:{id}`) at startup and release them at shutdown.
  - Restart guard: `allow_auto_stop=(not is_restart)` prevents provider bouncing during desktop or kiosk reboots.
  - Lease operations execute safely outside database session contexts to eliminate SQLite lock contention.
- **Native Browser Audio Streaming & `apulse` Bypass**:
  - In PipeWire Hub mode, Firefox and Chromium connect natively to the isolated PulseAudio emulator socket (`PULSE_SERVER=unix:/tmp/ffmpeg-gui/pipewire-{id}/pulse.sock`) and `PULSE_SINK`.
  - Bypasses the `apulse` wrapper requirement and emulation libraries for Firefox on PipeWire desktops.
- **Audio Routing Telemetry & UI Indicators**:
  - Added dedicated audio backend badge to `DesktopServiceCard` specifications strip (`🌐 PW Hub #{id} • {sink}` or `🔊 ALSA hw:Loopback,0,{sub}`).
  - Added inherited audio output routing card to `KioskConfigForm`, providing instant visibility of browser audio destinations.


### Fixed
- **PipeWire Service Card Symmetry & Platform Tag Parity**:
  - Aligned `PipeWireServiceCard` with standard platform badge hierarchy (matching `MediaMtxServiceCard` and `IcecastServiceCard`).
  - Added process status indicator dot with dynamic pulsing animation and service Alias display (`Alias [Original Name]`).
  - Replaced arbitrary `AUTO` tag with standard `BOOT (#order | delay)` tag (`LightningIcon`).
  - Added daemon `WATCHDOG` supervision badge displaying restart counts, `PENDING REBOOT` tag, and active `LEASES` counter.
  - Removed redundant `RUNNING` text tag.
- **PipeWire Config Form Cleanup**:
  - Removed duplicate floating `Auto-Start Service` checkbox from Section 1 header, consolidating boot management exclusively in Section 5 (Boot Lifecycle, Order & Delay).

### Changed
- **PTP / AES67 Synchronization Guidance**:
  - Clarified UI guidance in `PipeWireConfigForm` for clock modes: explicitly presents System Monotonic Clock as the default, safe, non-interfering mode for general network and software receiver use.
  - Added dedicated amber technical warning for hardware PTP (`linuxptp`), warning that `ptp4l` should only be deployed by broadcast engineers in client-only mode (`slaveOnly=1`) to prevent accidental Grandmaster contention on production Dante/AES67 networks.

## [2.36.2] - 2026-10-07

### Fixed
- **PipeWire Process Spawn & ORM Session Isolation**:
  - Extracted scalar `pw_root` path within database session scope prior to commit, resolving `DetachedInstanceError` (`SoftwareBuild is not bound to a Session`) during environment preparation.
  - Added binary path prefix fallback to detect install roots from executable paths (`.../bin/pipewire`).
  - Modernized SQLAlchemy queries to `session.get(FfmpegBuild, build_id)` avoiding deprecated `Query.get()`.

### Changed
- **Dismantled PipeWire Peer Federation**:
  - Clarified architectural scope: PipeWire Hub is a host-local audio engine operating on Unix domain sockets (`AF_UNIX`) and local multicast AoIP (AES67/SAP), not a remote-routable streaming server.
  - Removed peer federation controls (`is_shared_with_peers`, `allow_peer_lease`) from `PipeWireConfigForm`.
  - Filtered out `pipewire_hub` from `PeerManager.get_shared_catalog` so local PipeWire instances are never exposed in the remote peer catalog.

## [2.36.1] - 2026-10-06

### Fixed
- **PipeWire Forge Execution & Environment Discovery**:
  - Fixed binary resolution to handle `SoftwareBuild.install_path` fallback alongside `install_dir`.
  - Added automatic detection and environment exports for `SPA_PLUGIN_DIR` (`lib/spa-0.2`, `lib/x86_64-linux-gnu/spa-0.2`) and `PIPEWIRE_MODULE_DIR` (`lib/pipewire-0.3`, `lib/x86_64-linux-gnu/pipewire-0.3`), ensuring null audio sinks and RTP modules load properly in isolated Forge builds.
- **Service Card Visual Symmetry**:
  - Removed redundant inspector button from `PipeWireServiceCard` action bar (retaining intuitive card-click modal trigger).
  - Replaced expansive virtual sinks list on the card with an aggregated count badge (`N Sinks [RTP]`) to prevent card height blowup.

### Added
- **PipeWire Configuration Form Parity**:
  - Added Binary Engine selector (`SoftwareBuild` vs system binary).
  - Added service Alias (`alias`), Log Storage volume selector (`log_storage_id`), Boot Lifecycle controls (`auto_start`, `startup_order`, `startup_delay`), Watchdog & Crash Protection (`watchdog_enabled`, `watchdog_retries`), and Peer Federation (`is_shared_with_peers`, `allow_peer_lease`).
- **Live Observability & Virtual Console**:
  - Added dedicated "Console & Logs" tab to `PipeWirePreviewModal` with real-time log streaming (`/api/processes/{id}/logs`), auto-scroll, log copy, and log download.

## [2.36.0] - 2026-10-06

### Added
- **PipeWire Hub Service Orchestration (`service_type: 'pipewire_hub'`)**:
  - Implemented dynamic configuration generator `PipeWireConfigGenerator` creating ephemeral PipeWire SPA/JSON configuration in RAM (`/dev/shm/pipewire_{id}.conf`) with virtual null-audio-sink adapters and PulseAudio emulator socket (`pulse.sock`).
  - Added runtime process isolation in `/tmp/ffmpeg-gui/pipewire-{id}` with strict permissions (`0o700`) preventing collisions with user-space PipeWire sessions.
  - Implemented full service lifecycle management, auto-start, watchdog supervision, and on-demand lease reference counting (`acquire_lease`, `release_lease`) in `ProcessManager`.
- **AES67 / Dante Audio-over-IP (Tx) Multicast & SAP Broadcast**:
  - Implemented RTP multicast audio streaming (`libpipewire-module-rtp-sink`) and automatic SAP/SDP announcements (`239.255.255.255:9875`) for virtual audio sinks.
  - Added dedicated physical network interface (NIC) reservation in `ResourceManager` to prevent network contention.
  - Added network inspection endpoint (`GET /api/pipewire/network-audit`) detecting active physical interfaces, hardware timestamping via `ethtool`, and non-intrusive host `ptp4l` (IEEE 1588-2008) detection.
- **Real-time Graph Nodes & Telemetry Inspection**:
  - Implemented `GET /api/services/{id}/pipewire/nodes` querying the isolated PipeWire instance via `pw-dump` with subprocess timeout reaping and standardized telemetry responses.
  - Added interactive `PipeWirePreviewModal` displaying live audio graph nodes, port routings, active links, and raw telemetry with auto-refresh.
- **Frontend Services UI Integration**:
  - Created `PipeWireConfigForm` with General Settings (Sample Rate, Quantum), Virtual Sinks Manager, and AES67 Network Module.
  - Created `PipeWireServiceCard` with engine badges, live status, virtual sinks pills, AES67 Tx status, and 1-click Graph Inspector action.
  - Maintained 100% key parity across English, Spanish, and Catalan locale files.

## [2.35.0] - 2026-10-06

### Added
- **PipeWire Audio Engine Registration & Host System Audit**:
  - Registered `pipewire` in `SUPPORTED_ENGINES` within `SoftwareManager` with automatic system binary auditing and `libpipewire <version>` parsing (`pipewire --version`).
  - Added vector SVG fallback for PipeWire in backend software icon endpoints and fallback branding in `EngineLogo` and `Icons.tsx` (`PipewireLogoIcon`).
- **PipeWire Forge Build Recipe (`PipeWireRecipe`) & Dependency Management**:
  - Implemented Meson and Ninja compilation workflow in Forge for compiling PipeWire from official GitLab releases with custom configuration options (`--libdir=lib`, `-Dpipewire-pulse=enabled`, `-Dpipewire-alsa=enabled`, `-Dudev=enabled`).
  - Added dependency detection for build tools (`meson`, `ninja` / `ninja-build`, `gcc`, `git`, `pkg-config`) and Linux system libraries (`libasound2`, `libdbus-1`, `libudev`).
  - Added upstream GitLab release tag discovery endpoint (`GET /builds/tags/pipewire`) with resilient offline fallback tags.
- **Frontend Forge UI Integration for PipeWire**:
  - Added dedicated PipeWire compilation tab in `ForgeView.tsx` with dynamic OS package resolution for Debian, Fedora, and Arch.
  - Added PipeWire configuration support to `BuildFormModal.tsx` with architecture details card, default profile name, and tag selector.
  - Maintained 100% key parity across English, Spanish, and Catalan locale files.

## [2.34.3] - 2026-10-05

### Fixed
- **ALSA Hardware Output Codec Compatibility & Enforcement**:
  - Excluded invalid `copy` (Audio Passthrough) option from ALSA destination compatible audio codecs in `codecRegistry.ts`, restricting choices strictly to uncompressed PCM (`pcm_s16le`, `pcm_s24le`).
  - Added backend defense in `FFmpegCommandBuilder`: if an ALSA destination is configured with `copy` or a compressed/non-PCM codec, the generator automatically forces safe fallback to `pcm_s16le` to prevent FFmpeg subprocess crashes against Linux sound drivers.

## [2.34.2] - 2026-10-05

### Fixed
- **Session Cookie Support in `verify_token` Dependency**:
  - Fixed `401 Unauthorized` response on `GET /api/hardware/health` when logged in using browser session cookies (`gui_session`), aligning the FastAPI `verify_token` dependency with `AuthBarrierMiddleware`.
- **Software Engine Built-in Vector SVG Icons & Elimination of 404s**:
  - Serves built-in high-quality vector SVGs (Chromium, Firefox, FFmpeg, MediaMTX, Icecast2) with HTTP 200 instead of returning HTTP 404 on `GET /api/settings/software/{type}/icon` when no custom icon has been uploaded on disk.
  - Added `has_custom_icon` boolean telemetry flag to `GET /api/settings/software` and synchronized `SoftwareEngineCard` state so the delete/reset icon button is only presented when a custom icon is actually stored.

## [2.34.1] - 2026-10-05

### Added
- **Tri-State Services Counter in Dashboard (`ServicesDashboardCard`)**:
  - Replaced 2-column card with a 3-column metrics grid: **Active**, **Running**, and **Inactive**.
  - Added visual degradation alert: if active services suffer an unexpected crash and are undergoing watchdog backoff (`runningCount < activeCount`), the card highlights with a red border (`border-red-500/30`), the **Running** counter glows in red with a pulse animation (`text-red-400 animate-pulse`), and the badge reflects the degradation instantly.

## [2.34.0] - 2026-10-05

### Added
- **Dual Service Retry and Deactivate Controls (`PowerIcon`)**:
  - Replaced ambiguous "Stop" and non-functional "Restart" buttons during `isRetrying` / crash-backoff states with explicit dual controls:
    - **Retry Now / Force Start (`PlayIcon`)**: Immediately restarts dead processes without waiting for the watchdog backoff sleep timer.
    - **Deactivate Service / Cancel Retries (`PowerIcon`)**: Formally deactivates the crashed service, aborts pending watchdog retries, resets restart counters, sets status to `stopped`, and moves the card to "Configured Services (Inactive)".
  - Updated `FfmpegServiceCard` and `UnifiedServiceCard` to cleanly decouple active running controls (`Restart` + `Stop`) from retrying/crashed controls (`Retry Now` + `Deactivate`).
  - Updated crash-loop banner in `FfmpegPreviewModal` with dual "Retry Now" and "Deactivate Service & Cancel Retries" action buttons.
  - Enhanced `ServicesView` Active Services header to provide honest, real-time counters: distinguishes running processes from services undergoing watchdog crash-recovery backoff (`ACTIVE SERVICES (X running · Y retrying)`).
  - Added new IEC 60417-5009 standard `PowerIcon` in `frontend/src/components/Icons.tsx`.

## [2.33.1] - 2026-10-05

### Fixed
- **MediaMTX Idle Path State Filtering**:
  - Filtered out registered but idle paths in `MediaMtxPreviewModal` by validating `ready: true` and `source !== null` from MediaMTX's `/v3/paths/list` API response.
  - Eliminated false-positive active stream status and external publisher misattribution for configured paths that have no active publisher.

## [2.33.0] - 2026-10-05

### Added
- **RTSP Push Output & MediaMTX Hub Integration**:
  - Added native `rtsp` output destination in `DestinationPanel` and FFmpeg command generator (`FFmpegCommandBuilder`).
  - Implemented TCP-interleaved transport support (`-rtsp_transport tcp`) for jitter-free, robust network delivery.
  - MediaMTX Hub integration supporting local and federated remote peer hubs, automated path selection, and TLS/RTSPS toggle.
  - Enabled uncompressed PCM audio distribution (`pcm_s16le`, `pcm_s24le`) over RTSP for lossless master distribution across local broadcast infrastructure.
- **Dynamic Codec Filtering & Auto-Healing**:
  - Filtered out `copy` codec option when input is an uncompressed raw hardware or generator source (`alsa`, `decklink`, `v4l2`, `desktop`, `lavfi_*`, future `pipewire`), preventing FFmpeg startup crashes.
  - Added reactive auto-healing in `ProcessConfigForm` and codec panels that automatically reverts invalid `copy` selection to standard default codecs (`libx264` / `aac`) when switching input sources.
- **MediaMTX Telemetry & Multi-Publisher Contention Detection**:
  - Enhanced path resolution for SRT URLs parsing `streamid=#!::r=<path>` parameters accurately.
  - Replaced the erroneous false-alarm warning with a unified status card: silent when inactive and uncontended, positive green status (`🟢 Emisión en Vivo Activa`) when streaming with publisher process attribution, and an amber warning banner (`⚠️ Concurrencia Detectada`) listing contending processes whenever 2 or more configured publishers target the same path.

## [2.32.1] - 2026-10-02

### Fixed
- **FFmpeg Progress Log Tail Bottleneck & Event Loop Starvation**:
  - Replaced catastrophic linear file reading (`readlines()`) of multi-megabyte FFmpeg progress logs (`/dev/shm/ffmpeg_progress_*.log`) with `read_tail_progress()`, which seeks to the last 4KB in $O(1)$ time.
  - Implemented automatic progress log truncation (`truncate_progress_log_if_large`) capping logs at 2MB with 32KB head retention to eliminate unbounded RAM disk growth.
  - Added cleanup of finished and orphaned task progress files in `/dev/shm` on task completion or stop.
- **SQLite Concurrency & WAL Mode**:
  - Configured SQLite Write-Ahead Logging (`PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; PRAGMA busy_timeout=5000;`) across all database connections via SQLAlchemy event listener to prevent database lock contention between background workers and the async API event loop.
- **Authentication Middleware In-Memory Password Caching**:
  - Added in-memory cached lookup (`get_cached_gui_password`) with 5-second TTL in `AuthBarrierMiddleware`, eliminating blocking synchronous SQLite queries on every incoming HTTP request.
- **Git Metadata & Release Check Subprocess Throttling**:
  - Added a 300-second TTL cache for git commit and branch metadata extraction in `get_git_metadata()`, preventing continuous `git` subprocess spawns every second from telemetry loops.
  - Moved background release checks off the main event loop into daemon threads.
- **Task Metric Write Throttling**:
  - Throttled high-frequency progress DB writes in `TaskManager`, persisting ephemeral status metrics at most once every 2 seconds and eliminating table bloat.
- **LCD Thermal LED Tag Alignment & Loop Resilience**:
  - Shortened thermal alarm profile prefix from `THRM` to `THM ` in `LCDManager.get_led_legend_prefix()`, preventing text truncation and legend overflow on 20-column CFA635 displays.
  - Hardened LCD reader event loop against non-yielding tight loops.

## [2.32.0] - 2026-10-02

### Added
- **Industrial Telemetry & Thermal Health Engine (`HardwareHealthManager`)**:
  - Direct Linux kernel `/sys/class/hwmon` and `/sys/devices/system/cpu` telemetry extraction with zero external CLI dependencies.
  - Granular hardware health snapshot: CPU package and core temperatures, active hardware thermal throttling flags (`throttle_active`, `package_throttled`, `core_throttled`, event counters), cooling fan RPM tachometers, and NVIDIA/AMD GPU telemetry.
  - Specialized AudioScience telemetry engine (`audioscience_health.py`) probing DSP core utilization (%) and card hardware temperatures (°C) via `hpicontrol.py` bindings.
  - Specialized capture card health integration: Magewell Pro Capture FPGA core temperatures (`mwcap-info`) and DeckLink PCIe bus generation/link width telemetry.
  - Embedded `/api/hardware/health` REST endpoint and 1Hz real-time snapshot broadcast through the existing WebSocket telemetry pipeline.
- **Hardware Thermal Shielding & Debounced Multi-Tier Alerting**:
  - Debounced SMTP notification trigger (`notify_thermal_alerts`) alerting on critical temperature thresholds and thermal throttling events with a 15-minute cooldown to prevent email floods.
  - Crystalfontz CFA635 USB LCD integration: dedicated `THERM` alarm profile activating solid/blinking red LED indicators on hardware overheat.
  - User-configurable Active Thermal Protection Shielding (`thermal_active_protection`, default disabled): automatically rejects starting new scheduled tasks or FFmpeg Forge compilation jobs when hardware temperatures exceed the critical threshold, protecting broadcast transcoders from thermal damage.
- **Modern 4-Column 1080p Dashboard Reorganization**:
  - Upgraded Dashboard responsive layout to 4 columns on desktop displays (`xl:grid-cols-4`), maximizing horizontal space utilization on broadcast studio monitors.
  - Decoupled System Status, Services, and Tasks: extracted `ServicesDashboardCard` and `TasksDashboardCard` into dedicated, self-contained widgets stacked cleanly in Column 2.
  - Integrated CPU thermal pills, core drawer, throttling status badges, and fan RPM tachometers into Column 1 (`SYSTEM STATUS`).
  - Added specialized hardware health badges in Column 3 (`HARDWARE & PERIPHERALS`) for AudioScience DSP load/temperature, Magewell FPGA temperature, and DeckLink PCIe links.
  - High-visibility red flashing thermal alert banner in `DashboardView` when critical temperatures or hardware throttling are detected.
- **Universal Configuration Backup & Restore Alignment**:
  - Synchronized Backup & Restore architecture (`backend/main.py` and `BackupRestoreCard.tsx`) to support Virtual Desktops (`service_type == "desktop"`) and Web Kiosks (`service_type == "kiosk_browser"`).
  - Multi-stage import with `db.flush()` and dynamic desktop-name binding re-resolution, ensuring web kiosks seamlessly bind to their restored parent virtual desktops.
  - Preserved 100% backward compatibility for legacy backup files lacking desktop and kiosk sections.
- **Hardware Protection Settings & 100% i18n Key Parity**:
  - Configurable Warning and Critical thermal thresholds (`thermal_warning_threshold`, `thermal_critical_threshold`) and Active Thermal Protection toggle in Settings.
  - Added thermal notification trigger in Email Notifications settings.
  - Maintained 100% key parity across English (`en.json`), Spanish (`es.json`), and Catalan (`ca.json`) (1607 keys in each).

## [2.31.0] - 2026-10-01

### Added
- **Administrative Rescue CLI (`bin/ffmpeg-gui-admin`)**:
  - Independent CLI tool with executable symlink for out-of-band server administration and lock-out recovery (`status`, `reset-admin`, `reset-lockout`, `reset-all`).
  - Added `SecurityGuard.reset_all()` to clear memory-locked brute-force IP bans directly from the command line.
  - Interactive prompts with non-interactive flags (`--yes` / `-y`, `--password <pass>`), and automated environment detection for systemd execution.
- **Intelligent Offline & Dependency Updates**:
  - Enhanced `update.sh` with `--dependencies-only` flag matching `install.sh --dependencies-only`.
  - Air-gapped pip network availability check with 3-second ping timeout, preventing update hangs in isolated LANs.
  - NPM noise and warning suppression (`--no-fund --no-audit --loglevel=error`) with MD5/SHA256 package-lock cache validation to skip redundant node module reinstallations.
- **Decoupled GitHub Release Checker**:
  - Background asynchronous check against GitHub Releases API (`backend/core/update_checker.py`) with persistent 6-hour disk caching and offline resilience.
  - Exposes `/api/status` release telemetry and manual on-demand `/api/system/check-updates` refresh endpoint.
  - Dashboard header zero-space environment pills (`🟢 Producción` / `🟣 devel`) with interactive update notification badge (`▲ vX.Y.Z`).
- **Dynamic Network Interface Binding & Fail-Safe Fallback**:
  - Linux `psutil`-powered interface enumeration (`backend/core/network_inspector.py`) detecting interface names, IPv4/IPv6 addresses, netmasks, MAC addresses, and link status.
  - Multi-tier `resolve_bind_address()` resolver with fail-safe fallback to `0.0.0.0` upon interface disconnections, IP migrations, or DHCP reassignments, eliminating server lock-outs.
  - Extended auxiliary service builders to support specific listen addresses for MediaMTX (`apiAddress`, `rtmpAddress`, `rtspAddress`, `hlsAddress`, `webrtcAddress`, `srtAddress`) and Icecast2 (`<bind-address>`).
- **Reusable `NetworkInterfaceSelector` & Live Safe-Bind Warnings**:
  - Modular UI selector component with color-coded IP chips, MAC telemetry, and interface state badges across Server Network Settings, MediaMTX, and Icecast forms.
  - Contextual modal dialog warning administrators before binding to specific network interfaces to prevent accidental remote disconnection.
- **Active Kernel Socket Inspector & Live Firewall Port Matrix**:
  - Kernel socket inspector (`get_active_port_matrix`) reading active listening sockets across FFmpeg-GUI core (8000/8443), MediaMTX (1935, 1936, 8554, 8322, 8888, 8889, 8189, 8890, 9997), Icecast2 (7000/7443), and noVNC (6080).
  - Built-in firewall rule compiler generating plug-and-play UFW and iptables rule sets with loopback-service exclusions.
  - Settings Network card `FirewallPortMatrixCard` featuring live socket status badges, inbound WAN/LAN policies, and 1-click clipboard copy for firewall rules.


### Fixed
- **ALSA Process Binding Resilience for Reattached Processes**:
  - Resolved process PIDs in `get_alsa_topology` for surviving and reattached background services (`ProcessManager.reattached_pids` and `proc.pid`), ensuring kernel `/proc/{pid}/fd` inspection is used even after application restarts with `KillMode=process`.
  - Prioritized explicit CLI device arguments (`hw:1,0`, `plughw:1,0`) and JSON device strings over stale or default numeric `soundcard` / `card_index` configuration values, preventing capture processes from falsely binding to Card 0 (NVIDIA HDMI).
  - Restricted structured JSON fallback evaluation to explicit ALSA sections (`type == 'alsa'` or `audio_driver == 'alsa'`).

## [2.29.7] - 2026-09-30

### Added
- **Dynamic Free Loopback Subdevice Allocation & Humanized UI**:
  - Replaced the obscure `:display % 8` formula with dynamic free subdevice calculation in `get_next_available_desktop_display_and_vnc_port`.
  - Added real-time tracking of occupied ALSA Loopback subdevices across active and configured Desktops (`occupied_subdevices`).
  - Humanized subdevice dropdown in `DesktopConfigForm.tsx` to explicitly indicate `[Disponible]` vs `[En uso por: <Desktop>]` and auto-select the first free subdevice.
  - Resolved target desktop ALSA subdevice directly in `ProcessManager.start_process` for Kiosk browser launches, passing the explicit subdevice to `apulse` environment variables and sandbox configs.

### Fixed
- **Kernel FD Ground Truth for ALSA Process Card Binding**:
  - Eliminated false bindings where FFmpeg processes utilizing NVIDIA NVENC (`h264_nvenc`) were incorrectly displayed as bound to NVIDIA HDMI Audio (Card 0).
  - Implemented `/proc/{pid}/fd` inspection to read active `/dev/snd/pcmC*` and `controlC*` device descriptors as the authoritative source of truth.
  - Refined fallback CLI and config parsing with strict ALSA device regexes (`(?:hw|plughw|dsnoop|dmix|default|sysdefault):...`), eliminating loose substring matching and improper Card 0 wildcard fallbacks.
- **Elimination of Fake Loopback VU Meters & WebSocket Polling**:
  - Classified read-only kernel synchronization controls (`PCM Slave Active`, `PCM Slave Rate`, etc.) as ignored internal state on ALSA Loopback cards, removing non-functional VU meter nodes and blank canvases from the UI.
  - Prevented opening `/ws/alsa/meters/{card_idx}` WebSockets from frontend when viewing Loopback cards, eliminating unnecessary 30Hz network and CPU polling.
  - Updated `AlsaManager.read_meters` to immediately return an empty dictionary for Loopback cards.

### Changed
- **System Installer & Upgrade Hardening**:
  - Added `apulse` package dependency to Debian/Ubuntu (`apt-get`) and Arch Linux (`pacman`) dependency lists in `install.sh`.
  - Updated `INSTALL.md` documentation detailing the `apulse` requirement for PulseAudio emulation without background daemons.

## [2.29.6] - 2026-09-30

### Fixed
- **Firefox Kiosk ALSA Loopback Audio Routing via `apulse` & Cubeb Configuration**:
  - Resolved `OpenCubeb() failed to init cubeb` and `OnMediaSinkAudioError` caused by official Mozilla Firefox ESR releases lacking native ALSA Cubeb backends on headless / PulseAudio-less hosts.
  - Automatically detect and prefix Firefox kiosk launches with `apulse` (`shutil.which("apulse")`) to intercept PulseAudio API calls and translate them into native ALSA PCM streams.
  - Explicitly configured `APULSE_PLAYBACK_DEVICE` and `APULSE_CAPTURE_DEVICE` to target the isolated ALSA Loopback device `plughw:Loopback,0,<subdevice>`, matching Chromium's audio isolation architecture.
  - Added multiarch detection for `/usr/lib/*/apulse` and exported `LD_LIBRARY_PATH` in `kiosk_sub_env` to ensure Firefox Cubeb threads locate `libpulse.so.0`.
  - Configured Firefox `user.js` preferences with `media.cubeb.backend: "pulse"`, `media.cubeb.sandbox: false`, `security.sandbox.content.level: 0`, and whitelisted `/dev/snd/` in content sandboxes to prevent permission denials accessing sound card devices.
  - Provided descriptive `FileNotFoundError` guidance (`sudo apt update && sudo apt install -y apulse`) logged directly to the virtual console and dashboard if `apulse` is missing on headless systems.

## [2.29.5] - 2026-09-30

### Fixed
- **shutil Variable Scoping in ProcessManager**:
  - Removed inner `import shutil` in `ProcessManager.start_process` that inadvertently shadowed module-level `shutil`, causing `UnboundLocalError: cannot access local variable 'shutil'` when launching Virtual Desktops and other services.
- **Immediate Startup Error Logging in Virtual Console & Telemetry**:
  - Resolved `log_path` and `logs_dir` at the entrypoint of `ProcessManager.start_process` to guarantee early diagnostics are immediately captured.
  - Formatted and persisted startup error banners (`--- PROCESS START ERROR AT ... ---`) to `process_{id}.log`, in-memory log buffers, and the database `ServiceLog` table whenever validation, binary resolution, or process spawning fails.
  - Added `last_error` property to `Service` model and populated `last_error` in WebSocket telemetry broadcast and API responses, eliminating stale log displays from previous days in virtual console modals.
  - Refined `is_alive` check in `stop_process` to evaluate both `proc.returncode is None` and OS PID tracking via `psutil`.

## [2.29.4] - 2026-09-29

### Fixed
- **Clean `.asoundrc` Structure & Elimination of Circular ALSA Inclusion**:
  - Removed recursive `<confdir:alsa.conf>` from `.asoundrc` template that triggered `ALSA lib conf.c:1245:(parse_value) default is not a string` when parsed by system ALSA hooks.
  - Eliminated overriding `ALSA_CONFIG_PATH` environment variable in kiosk launchers, allowing ALSA to naturally load system definitions followed by `$HOME/.asoundrc`.

## [2.29.3] - 2026-09-29

### Fixed
- **Kiosk Browser Audio Isolation via ALSA `plughw` & `<confdir:alsa.conf>` Include**:
  - Prefixed sandboxed `asound.conf` and `~/.asoundrc` with `<confdir:alsa.conf>` to ensure system ALSA plugin definitions (`type plug`) load correctly when `ALSA_CONFIG_PATH` is set.
  - Concurrently wrote `.asoundrc` inside the kiosk profile directory (`$HOME/.asoundrc`) to ensure Chromium child processes and zygotes inherit the ALSA configuration even if environment variables are dropped.
  - Updated Chromium launch parameters to `--alsa-output-device=plughw:Loopback,0,<subdevice>`, allowing ALSA's `plug` layer to convert Chromium's internal `float32` audio streams to hardware PCM formats without rejected opens.
  - Filtered out `PCM Rate Shift 100000` controls for Loopback cards in `AlsaManager._classify_control` to eliminate 16 redundant sliders and suppress the useless system clock panel on virtual loopback devices.

## [2.29.2] - 2026-09-29

### Fixed
- **ALSA Loopback Virtual Capture Quadrant Layout & Bus Exit Indicator**:
  - Enforced explicit `lg:col-start-1` and `lg:col-start-7` CSS Grid column coordinates in `AlsaAudioSettingsCard.tsx` across all four quadrants and row dividers.
  - Fixed an issue where the 8 Virtual Capture PCM lanes were pushed into the bottom-right hardware quadrant due to CSS Grid auto-placement after omitting the right divider for Loopback devices.
  - Added visual flow exit arrow (`◄`) at the right endpoint of virtual capture strips adjacent to the central Audio Bus to indicate audio emerging from the central bus into capture/ingest.

## [2.29.1] - 2026-09-29

### Fixed
- **Fraunhofer FDK AAC Visibility in Audio Codec Selector**:
  - Fixed an issue where `Fraunhofer FDK AAC` was filtered out from the audio codec dropdown even when compiled into the active/selected FFmpeg binary.
  - Removed restrictive `requiresBuildOption: 'libfdk_aac'` filter in `codecRegistry.ts` that evaluated to false for builds without static checkbox keys.
  - Implemented multi-tiered detection in `getAvailableAudioCodecs` checking explicit build options, binary `--version` configuration flags (`--enable-libfdk-aac`), and introspected active encoders (`/system/capabilities`).
  - Added `resolveBuildOptions` in `ProcessConfigForm.tsx` to automatically parse auto-detected Forge libraries (such as `libfdk_aac` and `libvpx`) from `version_output` or `build_log_summary`.
  - Updated `FfmpegRecipe` and `main.py` build completion handlers to persist auto-detected `libfdk_aac` in `build_options` in the database.

## [2.29.0] - 2026-09-29

### Added
- **Fraunhofer FDK AAC (`libfdk_aac`) Integration in Forge & Codec Registry**:
  - Registered `libfdk_aac` in `BuildManager.check_dependencies` with package mapping across Debian/Ubuntu (`libfdk-aac-dev`), Fedora (`fdk-aac-free-devel`), and Arch Linux (`libfdk-aac`).
  - Added auto-detection flag `--enable-libfdk-aac` in `FfmpegRecipe` when `libfdk-aac-dev` is installed on the host system.
  - Added `libfdk_aac` to `AUDIO_CODECS` with full profile support: `aac_low` (LC), `aac_he` (HE-AAC v1 SBR), `aac_he_v2` (HE-AAC v2 Parametric Stereo), `aac_ld` (Low Delay), and `aac_eld` (Enhanced Low Delay).
  - Added smart guidance for bitrate selection with recommended per-profile ranges and optional VBR mode (qualities 1-5).
  - Enabled dynamic introspective filtering in `getAvailableAudioCodecs` and `AudioCodecPanel` based on active build encoders from `/system/capabilities`, ensuring `libfdk_aac` only appears when supported by the active FFmpeg binary.
  - Added smart UI validation in `AudioCodecPanel` to disallow mono audio when using HE-AAC v2 (Parametric Stereo).
  - Added defensive safeguards in `FfmpegCommandBuilder` (`_append_audio_codec_params` and `_append_audio_codec_params_indexed`) to enforce `-ac 2` for `aac_he_v2` and gracefully fall back to `aac_low` when native `aac` is invoked with unsupported HE-AAC profiles.
  - Added unit test cases in `backend/tests/test_command_generator.py`.

## [2.28.1] - 2026-09-29

### Fixed
- **Icecast FLAC Container Format Auto-Detection (Ogg vs Raw FLAC)**:
  - Fixed downstream FFmpeg input failure (`cannot find sync word`, `Invalid data found when processing input`) when pulling from an Icecast stream with `.ogg` mountpoint delivering FLAC audio.
  - Added smart container and content-type detection in `FfmpegCommandBuilder` (`backend/core/builders/ffmpeg_builder.py`) for FLAC Icecast outputs:
    - If the mountpoint ends with `.ogg` or `.oga` (or `container` is explicitly configured as `ogg`), FFmpeg muxes as Ogg FLAC encapsulation (`-f ogg -content_type audio/ogg`).
    - If the mountpoint ends with `.flac` or other, FFmpeg muxes as Raw FLAC bitstream (`-f flac -content_type audio/flac`).
  - Added unit test coverage for both `.ogg` and `.flac` mountpoint extension muxing in `backend/tests/test_command_generator.py`.

## [2.28.0] - 2026-09-29

### Added
- **Icecast Stream URL & Public YP Directory Metadata**:
  - Added `-ice_url` parameter support in `FfmpegCommandBuilder` (`backend/core/builders/ffmpeg_builder.py`) to broadcast the radio station website URL directly to Icecast servers.
  - Added `ice_url` text input and `ice_public` toggle switch in `DestinationPanel.tsx` under stream metadata, with full i18n support across English, Spanish, and Catalan.
  - Verified end-to-end data persistence and lifecycle across UI state, JSON payloads, Pydantic endpoints, and database models.
- **Lossless FLAC Audio Codec & Audio-Only Ingest Safeguards**:
  - Registered `flac` (Free Lossless Audio Codec) in `AUDIO_CODECS` with customizable `compression_level` (0-12, default 5), sample rate, and channel options in `frontend/src/components/codec/codecRegistry.ts`.
  - Added `flac` to the compatibility whitelist for `icecast` and `file` destinations (`OUTPUT_COMPATIBLE_CODECS`).
  - Added audio codec parameter builder support for FLAC compression level while omitting meaningless target bitrates (`-b:a`).
  - Added automatic audio-only safeguards in `FfmpegCommandBuilder` to suppress video mapping (`-vn`) when capturing from audio-only hardware/generators (`alsa`, `lavfi_audio`, `http_audio`) or pushing to audio-only destinations (`icecast`, `alsa`), preventing FFmpeg aborts (`Stream map '0:v' matches no streams`).
  - Added unit test `test_alsa_to_icecast_flac_command_generation` in `backend/tests/test_command_generator.py`.

## [2.27.1] - 2026-09-29

### Fixed
- **Port Collision Validation for Client / Outbound FFmpeg Streams**:
  - Fixed false-positive port collision errors (`Port collision: Port X/ANY is already in use by service...`) when configuring FFmpeg streams to capture from or push to network services (such as pulling audio from a local Icecast server on port 7000 or pushing to remote Icecast / RTMP / HLS / UDP destinations).
  - Clarified port registration in `backend/utils/port_validator.py` (`extract_ports_from_service`) to only bind host listening ports for inputs that truly open a local server socket (`srt` in listener mode, `udp`/`rtp` inbound sockets, and `tcp` in listener mode) and outputs in listener mode.
  - Sanitized `InputSourcePanel.tsx` to avoid resetting `mode: 'listener'` indiscriminately for protocols that do not support listener sockets (e.g., `http_audio`, `icecast`, `hls`, `rtmp`).
  - Added regression test `test_ffmpeg_service_reading_from_icecast_does_not_collide` and `test_ffmpeg_srt_caller_input_does_not_collide` in `backend/tests/test_icecast_ports.py`.

## [2.27.0] - 2026-09-29

### Added
- **ALSA Loopback (`snd-aloop`) Subdevice Topology & Clean Audio Routing**:
  - Implemented clean 8-subdevice virtual topology in `AlsaManager` (`virtual_playout` on `hw:Loopback,0,0..7` and `virtual_capture` on `hw:Loopback,1,0..7`).
  - Filtered phantom analog mixer controls (`PCM Rate Shift 100000`, `PCM Slave Rate`, etc.) into system clock telemetry to eliminate spurious volume faders and phantom crossovers.
  - Kept right column quadrants (`hardware_outputs` and `hardware_inputs`) completely empty for Loopback cards in `AlsaAudioSettingsCard.tsx` to communicate a purely virtual closed loop between playout and capture through the audio bus.
  - Added fixed routing badge (`◄ PCM X Playback`) on capture lanes and live process badges for active Kiosk browsers (`Kiosk:`) and FFmpeg services (`FFmpeg:`).
- **Virtual Desktop & Kiosk Browser Audio Sandboxing**:
  - Sandboxed browser audio playback to dedicated ALSA loopback subdevices (`display_num % 8` or manual selection) via dynamic `asound.conf` generation (`ALSA_CONFIG_PATH`) and `--alsa-output-device=hw:Loopback,0,X` for Chromium in `process_manager.py`.
  - Added ALSA Loopback Subdevice selector in `DesktopConfigForm.tsx` with automatic detection of the `snd-aloop` kernel module and helper warning banners.
- **1-Click Desktop Virtual Audio Pairing & Crash Prevention**:
  - Enhanced `InputSourcePanel.tsx` with 1-click `[🔗 Vincular Audio de este Desktop]` assistant, automatically activating secondary input on `hw:Loopback,1,X`.
  - Sanitized CLI generator in `backend/core/builders/ffmpeg_builder.py` to prevent FFmpeg crashes (`Stream map '0:a' matches no streams`) when `x11grab` is captured without a secondary audio source by suppressing `-map 0:a` and applying `-an`.
- **System Installer & Kernel Module Persistence**:
  - Added `configure_alsa_loopback` in `install.sh` to load `snd-aloop`, write `/etc/modules-load.d/snd-aloop.conf`, and configure `options snd-aloop index=-2 enable=1 pcm_substreams=8` in `/etc/modprobe.d/snd-aloop.conf`.
  - Documented kernel module requirements, manual verification, and substream scaling in `INSTALL.md` and `README.md`.

## [2.26.2] - 2026-09-28

### Fixed
- **ProcessManager Cross-Loop Process Lifecycle & Termination**:
  - Fixed an unhandled `RuntimeError: Task got Future attached to a different loop` inside `ProcessManager.stop_process` and `_watchdog` that prevented stopping or restarting services (such as MediaMTX Hubs or streams) and flooded ASGI server logs.
  - Implemented event loop affinity detection (`proc._loop is asyncio.get_running_loop()`) before awaiting `proc.wait()` or draining `proc.stdin`.
  - Added non-blocking OS/psutil fallbacks (`psutil.Process(pid).wait` via `asyncio.to_thread` and direct `os.kill`) ensuring process termination and resource cleanup succeed even when an active process was spawned in a different event loop or thread.
  - Added unit test `test_stop_process_with_cross_loop_subprocess_does_not_crash` in `backend/tests/test_lifecycle_reload_stop.py`.
- **Unified Single-Loop Dual HTTP/HTTPS Server Runtime**:
  - Refactored `backend/run_server.py` to run dual-port HTTP and HTTPS Uvicorn instances concurrently on the **same asyncio event loop** using `asyncio.gather(*(s.serve() for s in active_servers))` instead of spawning a separate thread with an isolated event loop for HTTPS.
  - Unified signal handling for `SIGHUP`, `SIGUSR1`, `SIGTERM`, and `SIGINT` across all active servers.

## [2.26.1] - 2026-09-28

### Fixed
- **Forge Build Profile LibSRT Version Synchronization**:
  - Fixed an issue where editing an existing or imported build profile with LibSRT enabled would not update `srt_version` (or clear it when LibSRT was unchecked) due to state desynchronization between `srtVersion` and `build_options` in `BuildFormModal.tsx`.
  - Updated `update_build` and `create_build` endpoints in `backend/main.py` to synchronize `build_options['srt_version']` with `srt_version`, preventing stale options dictionaries from clobbering updated versions.
  - Updated `SoftwareBuild.srt_version` setter in `backend/database/models.py` to reassign the dictionary and mark `build_options` as modified for reliable SQLite persistence.
  - Added comprehensive automated test suite `backend/tests/test_forge_profile_updates.py`.
- **Default Storage Directories Provisioning**:
  - Fixed clean installations missing essential storage directories (`backend/data/logs`, `data/sdks`, `data/cache`, `data/uploads`, `ffmpeg_builds`) by provisioning them via `mkdir -p` in `install.sh`.
  - Added defensive directory creation in `backend/database/db.py` during `init_db()` and in `backend/core/process_manager.py` when resolving process log storage paths.

## [2.26.0] - 2026-09-28

### Added
- **FFmpeg Virtual Desktop Video Ingest (`x11grab`)**:
  - Implemented uncompressed video ingest from X11 Virtual Desktops (`type: 'desktop'` or `type: 'x11grab'`) into FFmpeg pipelines in `backend/core/builders/ffmpeg_builder.py`.
  - Added CLI generator support for `-f x11grab -draw_mouse {draw_mouse} -framerate {framerate} -video_size {video_size} -i :{display_num}.0[+{offset_x},{offset_y}]`.
  - Added hardware decoding sanitization in `_HWACCEL_UNSUPPORTED_INPUT_TYPES` ensuring raw X11 shared memory frames bypass input hardware decoders while maintaining downstream GPU encoding acceleration (NVENC, VAAPI).
- **Intelligent Framerate & Resolution Synchronization Assistant**:
  - Added dedicated Virtual Desktop Ingest configuration panel in `InputSourcePanel.tsx` with automatic desktop provider detection and auto-adoption of display geometry (`resolution`, `framerate`, `display_num`).
  - Added real-time Synchronization Assistant banner with 1:1 match indicator (`✓ Sincronizado`) and temporal judder warning when capturing at mismatched framerates or resolutions.
  - Added 1-click `[Alinear con Desktop]` quick action to auto-align capture framerate and geometry with the target Virtual Desktop.
  - Added mouse cursor capture toggle (`draw_mouse`, default disabled for clean broadcast feeds) and optional window coordinate offsets.
- **Process Dependency Auto-Linking for Virtual Desktops**:
  - Extended `DependencyManager` in `backend/core/dependency_manager.py` to recognize `desktop` / `x11grab` input sources and automatically register the parent Virtual Desktop service as a required dependency.
  - Included `desktop` services in `/api/dependencies/providers` and added `desktop` to `VIDEO_ALLOWED_TYPES` in `ProcessConfigForm.tsx`.
- **ALSA Loopback (`snd-aloop`) 4-Quadrant Topology & Labeling**:
  - Implemented 4-quadrant topology representation for `snd-aloop` virtual sound cards in `backend/core/alsa_manager.py`:
    - Top-Left (`virtual_playout`): Device 0 Playout for web browsers & desktop audio (`hw:Loopback,0,X`).
    - Bottom-Left (`virtual_capture`): Device 1 Capture for FFmpeg pipelines (`hw:Loopback,1,X`).
    - Top-Right (`hardware_outputs`): Digital loopback cable bridge (`Playback 0,X -> Capture 1,X`).
    - Bottom-Right (`hardware_inputs`): Bidirectional loopback route (`Capture 1,X <- Playback 0,X`).
  - Enhanced PCM device naming in `backend/utils/alsa_v4l2_helper.py` to clearly disambiguate direction: `ALSA Loopback - Playback Subdevice X` vs. `ALSA Loopback - Capture Subdevice X`.
  - Added comprehensive test coverage in `backend/tests/test_command_generator.py`, `backend/tests/test_alsa_manager.py`, and `backend/tests/test_alsa_v4l2.py`.

## [2.25.1] - 2026-09-25

### Fixed
- **System Installer ALSA Dependencies (`install.sh`)**:
  - Added `alsa-utils` and `libasound2-plugins` to Debian/Ubuntu system dependency installation.
  - Added `alsa-utils` to RHEL/Fedora and Arch Linux system dependency installation.
  - Ensures the `amixer` command is present on fresh/virgin Linux installations, allowing `AlsaManager` to properly discover hardware soundcard controls and apply volume matrix adjustments without missing binary errors.
  - Updated `INSTALL.md` with explicit ALSA system requirements and soundcard utility guidance.

## [2.25.0] - 2026-09-25

### Added
- **In-Memory Brute-Force Protection & Security Guard**:
  - Implemented thread-safe `SecurityGuard` in `backend/core/security_guard.py` tracking failed login attempts and temporary lockouts in RAM without SQLite queries during attacks.
  - Implemented RFC 6585 compliant HTTP 429 response (`Too Many Requests`) with `Retry-After` header and immediate rejection in RAM for locked-out IP addresses.
  - Hardcoded permanent loopback immunity (`127.0.0.1`, `::1`, `localhost`) to guarantee local administrative tunnels and services can never be locked out.
  - Added support for custom whitelist IPs and CIDR blocks (e.g. `192.168.1.0/24`) with strict Pydantic and regex validation in backend and frontend.
  - Added database persistence columns (`brute_force_enabled`, `brute_force_max_attempts`, `brute_force_window_seconds`, `brute_force_lockout_seconds`, `brute_force_whitelist`) in `SystemSettings` with automatic dynamic migrations in `backend/database/db.py` (schema v2.4.0).
  - Added administrative inspection endpoints `GET /api/settings/security/status` and `POST /api/settings/security/unblock` protected behind session authentication.
- **Fail2ban Packaging & Standardized Security Logging**:
  - Emitted structured `WARNING [security] Failed GUI login attempt from <client_ip> (attempt <n>)` in `ffmpeg-gui.log`.
  - Updated `NginxAccessLogMiddleware` to resolve real client IP addresses via `X-Forwarded-For` and `X-Real-IP` headers when deployed behind reverse proxies.
  - Packaged ready-to-copy configurations under `packaging/fail2ban/` (`filter.d/ffmpeg-gui.conf`, `jail.d/ffmpeg-gui.local`, `README.md`) for quick 1-line sysadmin deployment.
- **Frontend Security Management (Settings ➔ Security)**:
  - Added dedicated `BruteForceProtectionCard.tsx` in Settings integrated into global settings dirty-state tracking and save action.
  - Added real-time IP/CIDR syntax validation warning and dynamic duration formatting (`1d`, `2h`, `15m`, `45s`).
  - Added real-time Active IP Lockouts list displaying banned IPs, remaining lockout duration, and manual 1-click unblock action.
  - Added multilingual translation support in English, Spanish, and Catalan.
  - Updated `README.md` with Fail2ban installation commands referencing repository packaged rules.

## [2.24.0] - 2026-09-24

### Added
- **Kiosk Cache Storage Decoupling & Persistent User Profiles**:
  - Implemented dual-layer storage architecture for unattended Web Kiosk displays, separating user profile storage (cookies, sessions, site preferences, consent prompts) from browser web cache.
  - Added dedicated `'cache'` storage type in `backend/database/models.py` and auto-seeded a default fast cache storage pointing to `/dev/shm/ffmpeg-gui-cache` (RAM memory disk) with automatic fallback to `data/cache`.
  - Added support for ephemeral (`/tmp/kiosk_{prefix}_{id}`) vs. persistent (`data/kiosk_profiles/{id}`) profile modes in `ProcessManager`.
  - Added three cache modes for Chromium and Firefox: RAM Memory (`ram`, default, `/dev/shm`), Disabled (`disabled`, `/dev/null`), and Persistent Storage (`custom`, routed to configured `cache` storages).
  - Enforced deterministic cache size caps across browsers: `--disk-cache-size=104857600 --media-cache-size=52428800` (Chromium) and `browser.cache.disk.capacity = 102400` (Firefox).
  - Added cache purge endpoint `POST /api/processes/{id}/kiosk/clear-cache` with safety guard blocking execution when kiosk process is running (HTTP 409 Conflict).
  - Added storage type selector option `'cache'` in `SettingsView.tsx`.
  - Added Profile Mode (`ephemeral` vs `persistent`) and Cache Mode (`ram` vs `disabled` vs `custom`) selectors in `KioskConfigForm.tsx`, conditioning persistent cache selection on existing cache storages.
  - Added "Limpiar Caché" action in `KioskPreviewModal.tsx`, active only when the service is stopped, with real-time feedback of freed disk/memory space.
  - Added Profile Mode badge and Cache Mode indicators in `KioskServiceCard.tsx` and `KioskPreviewModal.tsx`.
  - Comprehensive automated test coverage in `backend/tests/test_storage_cache.py` and `backend/tests/test_kiosk_browser.py`.

### Fixed
- **Chromium Unattended Translation Banner Suppression**:
  - Completely suppressed the "Translate this page" banner in Chrome/Chromium by combining `--disable-features=Translate,TranslateUI` with injected user profile preferences (`"translate": {"enabled": false}, "translate_blocked_languages": ["all"]`).
- **Crystalfontz LCD Hardware Probing and Capabilities Detection**:
  - Corrected module import path and driver class reference in `get_system_capabilities()` (`core.lcd.drivers.cfa635.Cfa635Driver`).
  - Implemented dynamic COM port discovery in capabilities scanning using `serial.tools.list_ports.comports()`, verifying Crystalfontz USB Vendor ID (`0x223B`), descriptor strings, active manager port binding, and fallback packet ping probing.
  - Enhanced `/settings/lcd/probe` to auto-detect and populate USB Crystalfontz displays (e.g., CFA735-USB) even prior to ping response.
  - Made Settings LCD tab visibility resilient during capabilities load cycle in `SettingsView.tsx`.
  - Excluded `lcd` from generic capabilities iteration in `DashboardView.tsx` to prevent duplicate display cards alongside the dedicated active LCD panel card.

## [2.23.0] - 2026-09-23

### Added
- **Web Kiosk Display Subsystem (Chromium & Firefox Launcher Strategy)**:
  - Implemented `kiosk_browser` service orchestration in `ProcessManager` using the Launcher Strategy pattern with feature parity across Chromium and Mozilla Firefox.
  - Implemented ephemeral profile isolation (`/tmp/kiosk_cr_{id}` and `/tmp/kiosk_ff_{id}` with injected `user.js` and `userChrome.css` for clean scrollbar suppression).
  - Added SATADOM flash storage protection via `--disk-cache-dir=/dev/null` (Chromium) and `browser.cache.disk.enable = false` (Firefox).
  - Enforced unattended autoplay policy and suppressed first-run wizards, translation popups, and crash recovery bubbles.
  - Added auto-dependency management in `DependencyManager.sync_auto_dependencies` binding `kiosk_browser` to its parent `desktop` service (`desktop_service_id`).
  - Added `KioskConfigForm.tsx` supporting engine selection, desktop target binding, flash protection, GPU acceleration modes, and custom operator flags.
  - Updated `ServiceTypePickerModal.tsx` to enable Web Kiosk Display creation when browser engines are present.
  - Updated `UnifiedServiceCard.tsx` with dynamic browser engine branding (`EngineLogo`), target URL, desktop reference, and engine label while preserving unified design tokens.
  - Added dedicated `KioskServiceCard.tsx` with unified look & feel, displaying URL destination, parent desktop reference, engine identity badge, flash protection indicator, and telemetry.
  - Added dedicated `KioskPreviewModal.tsx` focusing on real-time stdout/stderr console diagnostics and hardware telemetry instead of duplicating the parent desktop VNC viewer.
  - Added dynamic browser engine reactivity to `EngineLogo.tsx` and synchronized `ffmpeg_build_id` selection in `KioskConfigForm.tsx`.
  - Added automated test coverage in `backend/tests/test_kiosk_browser.py`.

### Fixed
- **Browser Kiosk Runtime & Multi-Process Stability**:
  - Resolved Chromium crashpad `posix_spawn` Permission Denied (13) by ensuring all extracted helper binaries (`chrome_crashpad_handler`, `chrome-sandbox`, etc.) are granted `0o755` permissions during provisioning and runtime launch, and passing `--disable-crash-reporter`, `--no-crashpad`, and `--disable-breakpad`.
  - Resolved daemon environment permission denied errors (`.cache/dconf`, fontconfig cache, and dbus-launch warnings) by isolating `HOME`, `XDG_CACHE_HOME`, `XDG_CONFIG_HOME`, and `XDG_DATA_HOME` per kiosk instance, setting `NO_AT_BRIDGE=1`, and disabling accessibility subsystems in Firefox `user.js`.
  - Resolved Firefox "profile cannot be loaded or is in use" error by passing `--no-remote`, disabling crash resume prompts in `user.js`, and automatically purging stale `.parentlock`/`lock` files from ephemeral profile folders prior to launch.
  - Resolved Chromium missing shared libraries on headless Linux installations by adding browser runtime dependencies (`libnss3`, `libnspr4`, `libatk`, `libcups2`, `libdrm2`, `libxkbcommon`, `libgbm`, `libpango`, `libcairo`, `libasound2`) to `install.sh`.
  - Added `--no-sandbox` fallback and `--disable-dev-shm-usage` for Chromium processes running under root/containerized systemd environments.
  - Ensured automatic engine synchronization in `ProcessManager._build_kiosk_cmds` when a custom software build is selected.
  - Enforced exact full-screen geometry on bare X11 virtual desktops lacking a window manager by injecting target display resolution into browser launch flags (`--window-position=0,0`, `--window-size=W,H`, `--start-maximized` for Chromium, and `-width W`, `-height H`, `browser.window.width/height` for Firefox).
  - Suppressed Chrome for Testing "Google Chrome for Testing is only for automated testing" notification banner via `--disable-infobars`, `--test-type`, and `--disable-blink-features=AutomationControlled`.
  - Suppressed DBus connection and keyring errors by setting `DBUS_SESSION_BUS_ADDRESS="disabled:"`, `AT_SPI_BUS_ADDRESS="disabled:"`, adding `GTK_A11Y="none"`, and passing `--password-store=basic` and `--use-mock-keychain` to Chromium.
  - Silenced D-Bus autolaunch noise and Google Cloud Messaging endpoint warnings in Chromium by passing `--log-level=3`, `--disable-sync`, `--disable-background-networking`, and `--disable-component-update`.
  - Prevented Firefox AT-SPI `dbus-launch` missing warnings in console diagnostics by deploying an ephemeral `dbus-launch` stub executable in the profile `bin/` directory and adding `dbus-x11` to `install.sh`.
  - Implemented asynchronous window-snap enforcer (`ProcessManager._ensure_kiosk_fullscreen`) using `xdotool` to guarantee active browser windows cover 100% of the display coordinates, and added `xdotool` to `install.sh`.

## [2.22.0] - 2026-09-23

### Added
- **Virtual Desktop Root Cursor & Background Canvas Initialization**:
  - Automatically initialize distinct dark slate canvas (`#1e293b`, Slate-800) with explicit `-display` targeting via `xsetroot` on virtual desktop launch, providing immediate visual confirmation of an active session.
  - Enforced persistent client-side arrow cursor in `x11vnc` via `-cursor arrow`, eliminating fallback to legacy X11 'X' font cursor on minimal server hosts without desktop font packages.
  - Added `xfonts-base` to Debian/Ubuntu system packages in `install.sh`.

### Changed
- **Virtual Desktop UI/UX Card Homogenization**:
  - Homogenized `DesktopServiceCard` header row to match MediaMTX and Icecast2 cards, relocating display and VNC details into semantic engine badges (`Xvfb :99 1920x1080@30fps, 24bpp` and `x11vnc :5999 127.0.0.1 • WS RFB`).

### Fixed
- **Virtual Desktop Readiness Handshake & Canvas Retention**:
  - Added `-noreset` flag to `Xvfb` command to prevent X11 server generation reset and canvas erasure upon client disconnection.
  - Re-ordered desktop startup: spawned `x11vnc` first as persistent client listener, introduced a 1.5s settling window for industrial machine stability, and then applied root canvas via `xsetroot` directly while `x11vnc` is monitoring frame damage.
  - Implemented active polling retry loop for `xsetroot` to account for Xvfb initializing its internal event loop after socket inode creation.
  - Added `-nocursorshape` to `x11vnc` and `[&_canvas]:!cursor-default` to frontend `DesktopPreviewModal` to prevent the browser arrow cursor from reverting to legacy X11 'X' font cursor.
- **Multi-Process Desktop Lifecycle & Warm-Reload Resilience**:
  - Prevented premature termination of `x11vnc` during `systemctl reload ffmpeg-gui` by discovering and including all auxiliary child process PIDs in `active_pids` before executing `cleanup_rogue_processes`.
  - Added recursive child process protection in `backend/main.py` startup routine to prevent orphan cleanup sweeps from killing legitimate auxiliary processes.
  - Implemented automatic auxiliary process discovery in `ProcessManager.find_auxiliary_pids` and `ProcessManager.reattach_process`.
  - Added self-healing recovery in `ProcessManager._watchdog`: if `x11vnc` terminates unexpectedly while `Xvfb` remains healthy, the watchdog automatically respawns `x11vnc` on the target display without disrupting the virtual desktop session or terminating user applications.
  - Replaced static sleep timeout during `Xvfb` launch with active Unix socket readiness polling on `/tmp/.X11-unix/X{display_num}` (up to 5s) before binding `xset` and `x11vnc`.
  - Ensured `ProcessManager.stop_process` terminates both primary and auxiliary PIDs (`self.auxiliary_pids`).

## [2.21.1] - 2026-09-22

### Changed
- **Intel GPU Telemetry Stabilization & Smoothing**:
  - Filtered transient startup samples (`duration < 100ms`) in `_sample_intel_gpu_top` to capture a representative 500ms integration window across multiple video frames.
  - Implemented Exponential Moving Average (EMA) smoothing (`util = 0.7 * current + 0.3 * history`) in `GPUSensor` to eliminate erratic spikes and valleys caused by bursty hardware ring buffer flushes.

## [2.21.0] - 2026-09-22

### Added
- **Intel GPU Telemetry (VAAPI / QSV / i915)**:
  - Integrated real-time hardware engine utilization and GPU memory telemetry in `GPUSensor` using `intel_gpu_top` (`intel-gpu-tools`).
  - Added extraction of peak engine load across hardware blocks (`Video`, `Render/3D`, `VideoEnhance`, `Blitter`) to accurately reflect hardware transcoding activity in the Dashboard.
  - Implemented active GPU client memory aggregation (`resident` system and local VRAM) with dynamic shared aperture memory detection via `psutil`.
  - Added unit test coverage for Intel GPU metrics parsing and stream processing in `test_gpu_sensor.py`.
- **Centralized System Capabilities Configuration**:
  - Created `scripts/setup-system-capabilities.sh` to configure all unprivileged execution permissions in a single script:
    - Network port binding (`CAP_NET_BIND_SERVICE` for ports 80/443).
    - Hardware PMU performance monitoring (`CAP_PERFMON` and `CAP_SYS_ADMIN` for `intel_gpu_top`).
    - Extended `CapabilityBoundingSet` in `ffmpeg-gui.service` to preserve capabilities under systemd.
- **Multi-Distribution Installer Support**:
  - Added `intel-gpu-tools` across Debian/Ubuntu (`apt-get`), RHEL/Fedora/CentOS (`dnf`), and added native Arch Linux (`pacman`) dependency installation in `install.sh`.

### Changed
- **Capability Script Migration**:
  - Deprecated `scripts/setup-port-capabilities.sh` in favor of `scripts/setup-system-capabilities.sh`, preserving full backward compatibility via transparent script delegation.
  - Updated `update.sh` to automatically audit and apply system capabilities on upgrade.

## [2.20.0] - 2026-09-21

### Added
- **Session-Based Authentication Barrier & Zero Pre-Login Data Leakage**:
  - Implemented `AuthManager` with cryptographically signed, time-bound session tokens (`HttpOnly` cookie `gui_session` with `Authorization: Bearer <token>` fallback).
  - Added `AuthBarrierMiddleware` in FastAPI, systematically intercepting all private REST API endpoints and rejecting unauthenticated requests with `HTTP 401 Unauthorized` when `gui_password` is configured.
  - Enforced authentication on `/ws/telemetry` and `/ws/build/{build_id}` WebSockets, terminating unauthenticated connections with code `1008 Policy Violation`.
  - Added minimal public status endpoint `GET /api/auth/status` providing node branding (name, logo, theme) without exposing system capabilities, builds, disks, or credentials.
  - Refactored frontend architecture with an `<AuthenticatedDashboard />` boundary, ensuring background data hooks (`useBuilds`, `useProcesses`), telemetry WebSockets, and federated peer queries are never executed while unauthenticated.
  - Added explicit node lock/logout support in UI with server-side cookie clearance.
- **Auto-Healing & Resilient Resource Locks** (consolidated from 2.19.x):
  - Automatic local resource lock reconstruction in `ProcessManager.reattach_process`, ensuring that running processes re-attached during service reload or server boot immediately re-acquire their publisher locks in `ResourceLockManager`.
  - Extended federated inter-peer `HEARTBEAT` RPC to carry `resource_path`. When a host node restarts, incoming periodic heartbeats automatically restore remote peer leases and locks in memory without requiring remote emitters to restart.

### Changed
- **Sanitized System Settings API**:
  - Removed plain-text `gui_password` exposure from `SettingsResponse`, replacing it with boolean flag `has_gui_password`.

### Fixed
- **TypeError in Peer Federation Sync Loop** (consolidated from 2.19.x):
  - Fixed parameter type mismatch in `PeerManager.purge_expired_leases` where `db_session` was received as positional `timeout_seconds`, eliminating the unhandled `TypeError: '>' not supported between instances of 'float' and 'Session'` exception.
- **Federated Resource Locks Synchronization** (consolidated from 2.19.x):
  - Added inbound RPC handler `GET_RESOURCE_LOCKS` to `PeerManager` to return active locks held on remote peer services.
  - Implemented client proxying in `GET /api/resources/locks?peer_node_id=<id>&service_id=<id>` allowing local nodes to inspect remote peer locks via encrypted RPC.

## [2.19.3] - 2026-09-21

### Added
- **Auto-Healing & Resilient Resource Locks**:
  - Implemented automatic local resource lock reconstruction in `ProcessManager.reattach_process`, ensuring that running processes re-attached during service reload or server boot immediately re-acquire their publisher locks in `ResourceLockManager`.
  - Extended federated inter-peer `HEARTBEAT` RPC to carry `resource_path`. When a host node (such as VPS1) restarts, incoming periodic heartbeats automatically restore remote peer leases and locks in memory without requiring remote emitters to restart.

## [2.19.2] - 2026-09-21

### Fixed
- **TypeError in Peer Federation Background Sync Loop**:
  - Fixed parameter type mismatch in `PeerManager.purge_expired_leases` where `db_session` was received as positional `timeout_seconds`, eliminating the unhandled `TypeError: '>' not supported between instances of 'float' and 'Session'` exception.
  - Added enhanced logging for inbound and outbound `GET_RESOURCE_LOCKS` RPC calls to aid live cross-node diagnostics.

## [2.19.1] - 2026-09-21

### Fixed
- **401 Unauthorized on `/api/resources/locks`**:
  - Removed token authentication requirement from `GET /api/resources/locks`, aligning it with other unauthenticated status/telemetry inspection endpoints and eliminating continuous 401 polling errors in browser console.
- **Federated Resource Lock Synchronization Across Peer Nodes**:
  - Added inbound RPC handler `GET_RESOURCE_LOCKS` to `PeerManager` to return active locks held on remote peer services.
  - Implemented client proxying in `GET /api/resources/locks?peer_node_id=<id>&service_id=<id>` allowing local nodes to inspect remote peer locks via encrypted RPC.
  - Integrated `is_own_lease` identification so that leasing peer nodes mark their own remote locks as `🟢 [En uso (este proceso)]` while competing nodes recognize them as `🔴 [En uso por [Peer]]`.
  - Updated `DestinationPanel.tsx` to automatically re-fetch resource locks when switching remote peer nodes or services and unified `service_id` / `target_id` property resolution.

## [2.19.0] - 2026-09-10

### Added
- **Granular Resource Collision Prevention (Mountpoints & Stream Paths)**:
  - Implemented thread-safe `ResourceLockManager` singleton managing exclusive write/publish locks on Icecast mountpoints (`/live.mp3`) and MediaMTX stream paths (`cam1`).
  - Added publisher-only acquisition interlock in `ProcessManager.start_process` and `TaskManager.start_execution`, preventing conflicting FFmpeg processes from hijacking or colliding on identical broadcast paths.
  - Implemented first-wins startup arbitration: subsequent conflicting processes abort immediately with descriptive error messages before spawning the subprocess, cleanly releasing dependencies.
  - Extended Peer Federation RPC (`ACQUIRE_LEASE` & `RELEASE_LEASE`) to negotiate `resource_path`, returning `409 Conflict` if an auxiliary service mount or path is held by another local process or federated peer.
  - Added `resource_locks` to WebSocket telemetry broadcasts and implemented REST endpoint `GET /api/resources/locks`.
  - Added live collision awareness in `DestinationPanel.tsx`: status pills in path/mount selectors (🟢 Disponible / 🔴 En uso por [owner]) and informative alert banners warning operators before concurrent execution.
  - Added comprehensive automated unit and integration tests (`test_resource_locks.py`, `test_collision_interlock.py`, `test_peer_manager.py`).

## [2.18.0] - 2026-09-10

### Added
- **Ogg Vorbis (`libvorbis`) Codec Support for Icecast & File Outputs**:
  - Registered `libvorbis` in `codecRegistry.ts` under `OUTPUT_COMPATIBLE_CODECS` for `icecast` and `file` outputs.
  - Configured bitrate range options (64 kbps to 320 kbps, default 128 kbps) and channel modes (Mono / Stereo) for `libvorbis`.
  - Updated audio format hints across destination panels and verified automatic CLI argument generation (`-c:a libvorbis -f ogg -content_type application/ogg`).

### Fixed
- **Icecast 2.5 Telemetry & Listener Peak Preservation**:
  - Fixed `Listeners: 0` reporting on Icecast 2.5 service cards by adding source mount listener summation fallback in both `fetch_icecast_telemetry` and `ProcessManager` when root `listeners` is omitted by `/status-json.xsl`.
  - Fixed `listener_peak` resetting to 0 when streams reconnect or source counts change by preserving the historical session high-water mark.
  - Added automated unit tests covering Icecast 2.5 telemetry normalization, peak retention, and `libvorbis` FFmpeg CLI command generation.

## [2.17.4] - 2026-09-10

### Fixed
- **Legacy Icecast (< v2.4) & Input TLS Auto-Resolution in Federated Services**:
  - Enhanced `get_shared_catalog` and `_extract_service_protocols` in `backend/core/peer_manager.py` to inspect `SoftwareBuild`, service alias/name, and configuration to reliably detect and export `is_legacy` and `software_version` for shared Icecast servers.
  - Extended `FFmpegCommandBuilder` in `backend/core/builders/ffmpeg_builder.py` to auto-resolve `legacy_icecast` and `tls` for destinations referencing federated peers (`peer_node_id` & `peer_service_id`) using `PeerRemoteNode.cached_services_json`.
  - Added resilient regex-based version analysis helper (`isLegacyIcecastStr`) in `DestinationPanel.tsx` to automatically infer legacy Icecast versions from service name or version tag even against older host peers.
  - Made Protocol & Compatibility Options (Legacy Icecast & TLS) permanently visible in `DestinationPanel.tsx` across all modes, displaying auto-detection badges in managed/peer mode while preserving user manual override capabilities.
  - Fixed TLS auto-detection logic in `InputSourcePanel.tsx` for remote peer Icecast streams, preventing accidental plaintext fallback and standardizing default port fallbacks to 8000 / 8443.
  - Added unit test cases for federated peer Icecast command generation in `test_command_generator.py` and catalog export verification in `test_peer_manager.py`.

## [2.17.3] - 2026-09-10

### Fixed
- **SystemSettings Backup Export & Restore SSOT Harmonization**:
  - Unified `/api/backup/export` and `/api/backup/import` with the SQLite `SystemSettings` database table as the primary Single Source of Truth (SSOT).
  - Ensured all 10 LCD parameters (`lcd_enabled`, `lcd_port`, `lcd_model`, `lcd_brightness`, `lcd_dim_brightness`, `lcd_dim_timeout`, `lcd_led0_profile`..`lcd_led3_profile`) are faithfully exported from `SystemSettings` and re-injected on import.
  - Added live `lcd_manager` in-memory attribute reload and display refresh (`refresh_display()`) upon backup restoration.
  - Unified General Panel settings (`node_name`, `logo_text`, `lcd_alias`, `gui_password`, `accent_color`, `logo_path`) and `auto_reload_ssl_services` to persist directly into `SystemSettings` upon backup restoration.
  - Extended unit tests in `test_backup_restore_api.py` to assert full export and import fidelity of `SystemSettings` and LCD profiles.

## [2.17.2] - 2026-09-10

### Added
- **P2P LED Profile for Peer Federation in LCD Subsystem**:
  - Integrated `P2P` status LED profile into Crystalfontz CFA-635 (and compatible) front-panel LCD managers.
  - Implemented worst-state aggregation heuristic across all configured `PeerRemoteNode` records:
    - `Off`: 0 federated peer nodes configured.
    - `Solid Red`: Any configured peer node is unreachable (`status == 'offline'` / `'error'`) or reports an active communication error (`last_error`).
    - `Solid Amber/Yellow`: All peers reachable, but at least one peer node is in `pending` state or exceeds the WAN latency alert threshold (> 400 ms).
    - `Solid Green`: All configured peer nodes are online, healthy, and operating within nominal latency.
  - Added physical 4-character row prefix legend (`"P2P "`) for 20x4 LCD displays.
  - Added "Peer Federation (P2P)" LED profile selection options to all 4 LED selectors in `SettingsView.tsx`.
  - Added multi-language localization strings for `settings.lcd.ledOption.peers` across English, Spanish, and Catalan (`en.json`, `es.json`, `ca.json`) maintaining 100% key parity.

## [2.17.1] - 2026-09-10

### Changed
- **Dashboard Visual Consistency & Information Densification**:
  - Removed raw emojis (`🌐`, `📅`) from `PeerStatusCard` and `Upcoming Tasks` card headers to establish uniform broadcast typography across all 5 dashboard cards.
  - Densified padding, margins, and row heights in `PeerStatusCard` and `Upcoming Tasks` (`py-1.5 px-2.5`) and introduced a scrollable container (`max-h-56 overflow-y-auto`) to prevent vertical layout runaway when items grow.
  - Refactored `Hardware & Peripherals` card: partitioned capabilities to prioritize active hardware with full technical details while collapsing all non-detected devices into a sleek, compact summary row (`UNAVAILABLE: LCD · VA-API · V4L2 · ...`) with detailed hover tooltips, freeing up over 65% of the card's vertical footprint.
  - Synchronized localization strings (`dashboard.noActiveHardware`, `dashboard.lcdUnavailableDetails`) across English, Spanish, and Catalan (`en.json`, `es.json`, `ca.json`).

## [2.17.0] - 2026-09-10

### Added
- **Global Backup & Restore Modernization with Peer Federation**:
  - Full export and restore support for Peer Federation entities (`PeerInboundKey` and `PeerRemoteNode`), preserving cluster connectivity across nodes during migrations.
  - Export and restore coverage for modern service attributes: `is_shared_with_peers`, `allow_peer_lease`, `watchdog_circuit_breaker`, and `log_storage_id`.
  - Export and restore coverage for scheduled task auto-dependency flags (`allow_auto_start_deps`, `allow_auto_stop_deps`).
  - Added dedicated "Peer Federation & Links" export selector card in `BackupRestoreCard.tsx` and updated backup metadata preview grid with entry counters.
  - Multi-language localization for Peer Federation backup settings across English, Spanish, and Catalan (`en.json`, `es.json`, `ca.json`) maintaining 100% key parity.

### Changed
- **Individual Service & Scheduled Task Import/Export Resilience**:
  - Parity in single service export/import (`/processes/{id}/export` and `/processes/import`) with full retention of peer sharing flags (`is_shared_with_peers`, `allow_peer_lease`).
  - Automatic foreign reference sanitization in `migrate_and_validate_profile`: strips foreign or non-existent `peer_node_id`, `peer_service_id`, and `provider_service_id` keys to prevent broken references or foreign key violations when transferring services or tasks between different nodes.
  - Scheduled task export/import (`/tasks/export`, `/tasks/{id}/export`, `/tasks/import`) upgraded with dynamic `ffmpeg_build_id` fallback matching available ready builds in SQLite.
  - Automatic task dependency graph synchronization (`sync_auto_dependencies`) triggered upon scheduled task import.

## [2.16.2] - 2026-09-10

### Fixed
- **MediaMTX Paths Proxy Endpoint & Mixed Content Resolution**:
  - Replaced unencrypted browser HTTP fetch to port 9997 in `MediaMtxPreviewModal.tsx` with a backend proxy endpoint (`/processes/{id}/mediamtx/paths`), resolving browser Mixed Content blocking on HTTPS-secured nodes.
- **Server Remote Leases Auto-Reacquisition & SSL Resilience**:
  - Coerced incoming service IDs to integers across all lease RPC handlers (`ACQUIRE_LEASE`, `HEARTBEAT`, `RELEASE_LEASE`) ensuring reliable dictionary mapping.
  - Implemented automatic lease re-acquisition in `HEARTBEAT` handler when `allow_peer_lease` is subsequently enabled on the server without requiring manual client restarts.
  - Added SSL fallback (`verify=False`) in outbound node RPCs and synchronization to ensure peer communication succeeds even if self-signed or private TLS certificates are in use.
- **Enriched Federated Client Badges**:
  - Augmented federated remote peer dependency resolution (`get_federated_peer_dependency`) to resolve the target service name and type from cached peer catalog data.
  - Updated service and scheduled task cards to display `🌐 {peer_name} · {service_name}` with descriptive tooltips.

## [2.16.1] - 2026-09-10

### Fixed
- **Federated Service Discovery in Destination and Source Forms**:
  - Added dual support for `cached_services` and `cached_services_json` in `serialize_peer_remote_node` (`backend/main.py`), ensuring remote peer service catalogs are seamlessly discoverable by frontend clients.
  - Resolved auxiliary service selection and path/mountpoint introspection across SRT, RTMP, HLS, WHIP, and Icecast HTTP Audio forms for both local and peer instances.
  - Eliminated runtime reference errors and guarded null checks on remote peer TLS and mountpoint handlers.
- **Federated Auxiliary Service Leases Telemetry & Periodic Heartbeat**:
  - Unified remote peer leases from `PeerManager` with local consumer leases from `DependencyManager` in `/processes` and `/ws/telemetry`, accurately reflecting active peer leases on MediaMTX and Icecast server cards.
  - Implemented automatic periodic `HEARTBEAT` RPC dispatch for active processes streaming to or ingesting from remote peers to maintain lease liveness.

### Changed
- **Streamlined UI Terminology for Federated Service Integration**:
  - Replaced ambiguous "Local Hub (This Node) vs Remote Server (External Host)" labels with "⚡ Managed Service (Local & Peers)" and "🌐 Manual External Server (Unfederated Host)" across all destination and source forms.
  - Synchronized updated locale strings across English, Spanish, and Catalan (`en.json`, `es.json`, `ca.json`) maintaining 100% key parity.
- **Minimalist Card Badges & Extended Preview Modals**:
  - Standardized auxiliary service leases badge on cards to strictly numeric counters (`🔗 N LEASES`), moving verbose consumer lists to native hover tooltips.
  - Added discrete federated remote peer badges (`🌐 {peer_name}`) on client service and task cards.
  - Added dedicated "Active Connected Consumers & Leases" section in `MediaMtxPreviewModal` and `IcecastPreviewModal` with clear local and peer origin tags.

## [2.16.0] - 2026-09-09

### Added
- **Multi-Peer Auxiliary Service Federation & Sharing**:
  - Decentralized, sovereign peer-to-peer auxiliary service federation allowing `ffmpeg-gui` instances to discover, share, and lease MediaMTX hubs and Icecast2 audio servers across nodes.
  - Zero-friction encrypted communication using application-layer AES-256-GCM symmetric pre-shared keys generated inside portable Join Tokens (`FGPEER-...`).
  - Strict timestamp-based anti-replay verification (±60s window) and single-use salt tokens for all inter-peer RPC requests (`DISCOVER_SERVICES`, `ACQUIRE_LEASE`, `HEARTBEAT`, `RELEASE_LEASE`).
  - Remote service leasing integration in `ProcessManager`: acquiring remote leases on service start and cleanly releasing them on service stop.
  - Local owner architecture with granular per-service sharing toggles (`is_shared_with_peers` and `allow_peer_lease`) on MediaMTX and Icecast configuration forms.
  - Database models `PeerInboundKey` and `PeerRemoteNode` with automatic SQLite PRAGMA migrations to schema version `2.3.0`.
  - Background periodic peer synchronization loop (every 30s) running in a decoupled thread without blocking FastAPI's event loop.
  - Interactive Join Token generator with local IPv4 candidate endpoint introspection and one-click clipboard copying in Settings.
  - Remote peer management card in Settings supporting token connection, latency tracking, service catalog summary, and manual sync.
  - Form integration with grouped `<optgroup>` selectors in `DestinationPanel` and `InputSourcePanel` for both RTMP and SRT, facilitating direct selection of federated remote peer hubs.
  - Real-time `PeerStatusCard` on the Dashboard displaying peer link quality, latency in milliseconds, shared service count, and on-demand refresh trigger.

### Changed
- **Settings View Architectural Reorganization**:
  - Split the monolithic settings view into distinct `Network` and `Security` tabs.
  - `Network` tab now groups Listen Ports & Interfaces, Email Notifications & Alerting, and Remote Peers.
  - `Security` tab now groups Access Password, SSL/TLS Certificates, and Inbound Pairing Keys.

## [2.15.0] - 2026-09-09

### Consolidated Milestone Release
Consolidates all major features, performance decoupling, architectural resilience, and stability fixes from `v2.11.0` through `v2.14.2`:
- Native HLS decoupling & HlsPlayer integration (zero-overhead live 25/30fps preview without MJPEG transcode spikes).
- HLS Storage route paths with public web delivery and absolute URL generation.
- Watchdog Crash-Loop Circuit Breaker with non-transient error detection and pre-flight binary compatibility checks.
- Multi-protocol form parity (RTMP, WebRTC/WHIP, HLS, Icecast HTTP Audio) with reactive port & credentials sync.
- Decoupled disk logging for production services, access log rotation, and universal LAN clipboard utility.
- Autonomous dependency manager isolation preventing auxiliary leases on standalone destinations.

## [2.14.2] - 2026-09-09

### Fixed
- **HLS Public URL Display in Telemetry Broadcast & Storage Route Resolution**:
  - Added `public_hls_path` resolution in `telemetry_broadcast_loop` over WebSocket (`/ws/telemetry`), preventing live telemetry updates from wiping out the computed public HLS URL in `currentProcess`.
  - Added fallback to `selectedProcess?.public_hls_path` in `FfmpegPreviewModal.tsx` for immediate URL badge display.
  - Strengthened `resolve_service_public_hls_path` in `backend/main.py`:
    - Robust type coercion for `storage_id` (supporting integer, string, and type coercion).
    - Fallback storage detection by matching output file path prefix against configured storage paths.
    - Automatic relative path derivation if `relative_path` is not explicitly set in config.
    - Automatic stream name extraction from playlist filenames.

## [2.14.1] - 2026-09-09

### Fixed
- **Restricted HLS URL Display Strictly to Configured Storage Route Paths**:
  - Conditioned the copyable HLS URL badge in `FfmpegPreviewModal.tsx` strictly to instances where the service's target storage has an explicitly configured public `route_path` in Settings.
  - Automatically hid the HLS URL badge when no public `route_path` is configured, keeping internal preview endpoints discreet and unexposed.
  - Formatted the copyable public HLS URL with full absolute protocol, host, and port for external player compatibility (VLC, ffplay, OBS).
  - Added `public_hls_path` resolution in `list_processes` and `list_services` in `backend/main.py`.

## [2.14.0] - 2026-09-09

### Added
- **Decoupled Preview for HLS Services & Performance Control**:
  - Automatically omitted secondary MJPEG thumbnail generation (`-map 0:v -c:v mjpeg ...`) for all HLS services by default, eliminating periodic CPU spikes and preventing realtime hardware buffer overruns (`ALSA buffer xrun`).
  - Added user toggle `enable_preview` (Auto / ON / OFF) in `AdvancedFlagsFormSection.tsx` and backend command builder, allowing operators to disable secondary video previews on CPU-constrained machines.
  - Propagated `-thread_queue_size` to secondary inputs (`input2`, e.g. ALSA audio capture) to ensure high-capacity input buffering during multi-stream encoding.
  - Implemented dedicated backend endpoint `@app.get("/processes/{process_id}/hls/{filename:path}")` serving local HLS manifests (`.m3u8`) and segments (`.ts`, `.m4s`) with CORS and video caching headers.
  - Integrated native `HlsPlayer` component in `FfmpegPreviewModal.tsx` using `hls.js`, enabling smooth 25/30fps live video and audio preview for local HLS services with zero extra transcoding overhead in FFmpeg.
  - Added specialized modal status banners for remote HLS uploads (`PUT`/`POST`) and disabled video monitor states with live telemetry.

## [2.13.1] - 2026-09-07

### Fixed
- **Disentangled Non-Auxiliary Destinations from Stale MediaMTX Leases**:
  - Prohibited non-auxiliary outputs (`hls`, `file`, `udp`, `rtp`, `decklink`, `ndi`, `alsa`) from detecting or retaining `ServiceDependency` rows targeting MediaMTX Hub or Icecast in `DependencyManager`.
  - Added automatic sanitization of output configurations on process/task creation, update, and database startup scan in `backend/main.py` (`sanitize_output_config_data`).
  - Automatically pruned obsolete `provider_service_id`, `mediamtx_mode`, and `service_target` metadata when switching destination types or selecting manual direct mode in `DestinationPanel.tsx`.

## [2.13.0] - 2026-09-07

### Added
- **HLS Storage Route Paths (`/route_path -> HLS Storage`)**:
  - Implemented custom HTTP route mappings for storages of type `hls`, allowing FFmpeg-GUI's HTTP engine to directly serve live and VOD HLS manifests and chunks.
  - In-memory route dispatch cache with thread-safe atomic updates and O(1) prefix matching.
  - Configured CORS headers (`Access-Control-Allow-Origin: *`, `GET, HEAD, OPTIONS`), dedicated MIME types (`application/vnd.apple.mpegurl`, `video/MP2T`, `video/iso.segment`), and differential caching (`no-cache` for playlists, `max-age=60` for segments).
  - Built-in path traversal protection blocking directory escape attempts (`HTTP 403 Forbidden`) and explicit `HTTP 404 Not Found` for missing segments to prevent player corruption.
- **Storage Management Route Path UI**:
  - Added Route Path input to Add Storage Drive and Inline Edit forms in `SettingsView.tsx` for HLS storages.
  - Added route badge (`🌐 /route_path`) and clickable direct endpoint preview link for quick playback testing.
  - Added comprehensive localization strings across `en.json`, `es.json`, and `ca.json` with 100% key parity.
- **Decoupled HTTP Access Logging**:
  - Decoupled HTTP access logs (`access.log`) from internal system server logs (`ffmpeg-gui.log`) via `ACCESS_LOG_PATH` in `run_server.py`.
  - Added high-frequency noise suppression (`ACCESS_LOG_IGNORE_MEDIA=true`) filtering media asset polling (`/assets/*`, `/favicon.*`, `/previews/*`, `.ts`, `.m4s`, `.m3u8`, icons) for successful HTTP requests (< 400).
  - Added system settings fields `access_log_path`, `access_log_enabled`, and `access_log_ignore_media`.
- **Scheduled Access Log Rotation**:
  - Extended `TaskManager._execute_log_rotate` with size-based copytruncate rotation (`> rotation_max_bytes`) and expired backup purging (`> retention_days`) for `access.log`.

### Fixed
- **Process Logs Disk Read Hotfix**:
  - Fixed `NameError: name 'lines' is not defined` in `get_process_logs` (`backend/main.py`) when reading disk logs for stopped or failed processes.

## [2.12.0] - 2026-09-07

### Added
- **Watchdog Crash-Loop Circuit Breaker**:
  - Implemented encapsulated fatal error analyzer (`backend/core/circuit_breaker.py`) identifying non-transient binary or syntax faults (e.g., missing protocols like WHIP, unrecognized filters, codec failures, protocol errors).
  - Integrated circuit breaker into `ProcessManager._watchdog`: intercepts rapid failure loops (< 3s runtime), stops cascading infinite restarts, marks service status as error, and logs explanatory diagnostics to service history.
  - Added user toggle `watchdog_circuit_breaker` (default: enabled) in `LifecycleFormSection.tsx` and process models, allowing operators to maintain infinite restart loops if desired.
- **Persistent Crash-Loop Alert & Instant Abort**:
  - Added visual crash-loop warning banner in `FfmpegPreviewModal.tsx` displaying restart attempt counts and offering an instant, non-flickering `[ ⏹ Detener servicio y cancelar reintentos ]` button.
- **Diagnostic Execution Log Tail for Decoupled Production Services**:
  - Extended log viewer in `FfmpegPreviewModal.tsx` to support production services (`debug_mode: false`), allowing operators to passively tail the real disk log (`data/logs/process_{id}.log`) without coupling stdout/stderr to python websockets.
  - Provides disk path indicator, line count selector, auto-scroll, log copy, and download capabilities for all services.
- **Pre-Flight Binary Feature Compatibility Checks**:
  - Added pre-flight validation in `ProcessConfigForm.tsx` inspecting selected FFmpeg build capabilities against configured features.
  - Warns operators in real-time when selecting builds lacking WHIP (< 8.0), NDI (`libndi_newtek`), or DeckLink (`decklink`) before launching the service.

### Changed
- **Disambiguated Ephemeral Telemetry Snapshot from Process Logs**:
  - Replaced misleading `/dev/shm/ffmpeg_progress_{id}s.log` file indicator in `FfmpegPreviewModal` with an explicit `⚡ Buffer RAM` badge and direct toggle to the real execution log file.

## [2.11.0] - 2026-09-07

### Added
- **Multi-Protocol Form Integration Parity (RTMP, WebRTC/WHIP, HLS, Icecast HTTP Audio)**:
  - Elevated RTMP and WebRTC/WHIP destination forms and `http_audio`, `rtmp`, and `hls` input forms to full integration parity with SRT:
    - Mode Switcher toggling between Manual Direct endpoints and managed Local/Remote Hub integration.
    - Local Instance Picker for multi-instance deployments (selecting specific MediaMTX or Icecast2 services).
    - Stream Path and Mountpoint dropdowns populated from service configuration or custom slugs.
    - Automatic credential injection (`publish_user`/`publish_pass` for outputs, `read_user`/`read_pass` for inputs) with path-specific overrides and global fallbacks.
    - TLS/SSL toggles (RTMPS for RTMP, HTTPS for WHIP/HLS/Icecast) with automatic port adjustments and auto-computed URI previews.
    - Deterministic self-healing reconciliation effect ensuring ports and hosts stay synchronized with provider configurations on initial mount.
- **Universal LAN Clipboard Utility**:
  - Implemented `copyToClipboard` in `frontend/src/utils/clipboard.ts` with transparent fallback to `document.execCommand('copy')` via an ephemeral hidden textarea for non-secure HTTP LAN environments (`http://<ip>:<port>`).
  - Replaced native `navigator.clipboard` calls across all modals and views (`MediaMtxPreviewModal`, `IcecastPreviewModal`, `FfmpegPreviewModal`, `ProcessPreviewModal`, `PreviewCmdModal`, `ForgeView`, `MediaMtxServiceModal`).
- **Live Ingest Conflict Protection**:
  - Added real-time ingest conflict warnings in `MediaMtxPreviewModal` and `IcecastPreviewModal` detecting when a path or mountpoint is actively being published to by another FFmpeg service or external publisher.
- **FFmpeg Real-Time Debug Virtual Audit Console**:
  - Restored real-time virtual audit console in `FfmpegPreviewModal` for services running with `debug_mode: true`.
  - Features real-time log polling (`/processes/{id}/logs`), auto-scrolling terminal window with syntax/level coloring, 1-click log clipboard copy with fallback, and direct raw log download.

### Fixed
- **Icecast Exclusion for Video Protocols**:
  - Eliminated erroneous auxiliary Icecast presets when configuring video destinations (RTMP, WebRTC, SRT).
- **Destination Form Port Synchronization**:
  - Fixed destination form initial port state retaining stale defaults by binding reactive provider reconciliation on initial mount.

## [2.10.0] - 2026-09-04

### Added
- **Unified Log Lifecycle, Native Rotation & Automated Orphan Purging**:
  - Implemented Icecast2 native log rotation controls `<logsize>` and `<logarchive>1</logarchive>` in `icecast.xml` dynamically bound to `logging_rotation_max_bytes`.
  - Upgraded `TaskManager._execute_log_rotate` (and on-boot cleanup) to manage service logs across all engines (`FFmpeg`, `MediaMTX`, `Icecast2`):
    - Live active process logs exceeding `rotation_max_bytes` are safely rotated via copytruncate to `.1.gz` without interrupting process execution.
    - Icecast access/error logs exceeding `rotation_max_bytes` are rotated, and uncompressed `.old` archives are automatically compressed to `.gz`.
    - Archived logs and compressed copies older than `logging_retention_days` are purged automatically.
    - Automated orphan detection sweeps and purges any leftover `process_{id}.log*` files and `icecast_{id}/` directories whose services have been deleted from the database.
    - Service deletion endpoint (`DELETE /processes/{id}`) now immediately and physically purges all corresponding process logs, archives, and Icecast log directories.
- **Multi-Engine Software Build Recipe Export & Import Protocol (`software_build_recipe` v2)**:
  - Transitioned Forge build recipe export and import from FFmpeg-centric (`ffmpeg_build_recipe` v1) to a generic, engine-agnostic schema (`software_build_recipe` v2) supporting `ffmpeg`, `icecast2`, `mediamtx`, and future software engines.
  - Retained 100% backward compatibility for existing `ffmpeg_build_recipe` JSON files.
  - Isolated external SDK dependency checks (NDI, DeckLink) strictly to FFmpeg builds.
  - Added dynamic recipe export filenames scoped by software engine (`{software_type}_recipe_{name}.json`) and engine badge feedback during recipe import.
- **Dedicated Atomic Service Cloning Endpoint for Heterogeneous Services**:
  - Implemented `@app.post("/processes/{process_id}/clone")` with automatic conflict-free port re-allocation (`get_next_available_mediamtx_ports` for MediaMTX, `get_next_available_icecast_ports` for Icecast2, and port-offset listener collision resolution for FFmpeg).
  - Integrated Clone Service button directly into `IcecastPreviewModal`.
- **Icecast2 Preview, Profile Export & Legacy Protocol Support**:
  - Implemented live interactive iframe preview with periodic auto-refresh in `IcecastPreviewModal`.
  - Added 1-click Export Profile action button in `IcecastPreviewModal`.
  - Added automatic detection and configuration of legacy Icecast2 SOURCE protocol (`-legacy_icecast 1`) and TLS for managed Icecast endpoints.
  - Added active leases telemetry badge to Icecast2 cards and modals.

### Fixed
- **SoftwareBuild Import in Dependency Providers Endpoint**:
  - Fixed a `NameError: name 'SoftwareBuild' is not defined` regression in `GET /api/dependencies/providers` when auxiliary Icecast services exist in the database, which prevented the frontend from populating MediaMTX and Icecast Hub integration instances in input/output stream forms.
- **Icecast2 Multi-Version Compatibility & Log Warnings Resolution**:
  - Eliminated repetitive XSLT 404 error log spam in legacy Icecast 2.3.x instances by introducing a multi-tier resolution:
    - Bypassing `/status-json.xsl` queries entirely for instances identified as legacy (`< 2.4`) in favor of native `/admin/stats.xml` with HTTP Basic Auth.
    - Implementing in-memory port failure caching (`_MISSING_STATUS_JSON_PORTS`) to prevent repeated polling if a server returns 404 on `/status-json.xsl`.
    - Automatically deploying a standalone fallback `status-json.xsl` stylesheet into the instance's `webroot` on startup and during Forge build installs for Icecast versions that do not ship it.
  - Resolved Icecast 2.5+ configuration syntax and unknown tag errors by nesting `<prng-seed type="device" size="32">/dev/urandom</prng-seed>` and `<tls-context><tls-certificate>` strictly inside `<security>`, eliminating `/icecast/prng-seed` and `/icecast/tls-context` unknown tag errors and libigloo fallback warnings.
  - Fixed telemetry polling for modern non-legacy Icecast instances (2.4+, 2.5+) using native `/status-json.xsl` and added automatic TLS support (`use_ssl`) for HTTPS-only services.
  - Enforced strict `0600` (`-rw-------`) file permissions on generated ephemeral configuration files and concatenated SSL PEM bundles to satisfy Icecast 2.5 security permission checks.
- **System SSL Certificate Detection in Icecast Configuration**:
  - Corrected API status endpoint resolution to `/api/settings/ssl/status` and validated certificate payload using `valid` and `days_remaining`.
  - Added real-time active certificate confirmation badge displaying the detected domain in `IcecastConfigForm`.
- **Universal Settings Backup & Restore for Icecast2 Services**:
  - Fixed `/api/backup/export` and `/api/backup/import` to preserve full service `config`, `icecast_config`, `software_version`, and `software_build_id`.
  - Updated Backup & Restore UI copy and translation keys across English, Spanish, and Catalan to explicitly enumerate Icecast servers alongside MediaMTX hubs and FFmpeg broadcast pipelines.

## [2.9.0] - 2026-09-03

### Added
- **Native Icecast2 Server Service Integration**:
  - Full heterogeneous service lifecycle management for Icecast2 instances (`icecast_server`) alongside FFmpeg and MediaMTX.
  - Automated generation of isolated, well-formed `icecast.xml` configurations with runtime log isolation and webroot/adminroot discovery.
  - Dual listen socket architecture supporting plain HTTP and HTTPS/TLS with automatic concatenated PEM bundle creation (`<ssl-certificate>`).
  - Static and dynamic mountpoints management (CRUD) with `max-listeners`, `fallback-mount`, `fallback-override`, `burst-size`, and source password overrides.
  - Real-time `/status-json.xsl` telemetry poller monitoring connected listeners, peak audience, and active mountpoints.
- **Dedicated TCP 7XXX Port Allocator & Pre-Flight Collision Protection**:
  - Allocated Icecast2 in dedicated TCP 7XXX range (base HTTP 7000, base HTTPS 7443, step offset +10) avoiding collisions with MediaMTX (8XXX), web panel, or streaming outputs.
- **Forge Build Engine & Software Manager Enhancements**:
  - Added Xiph GitLab repository integration (`icecast-server.git`) with tag normalization and fallback source distribution mirrors.
  - Registered `libxml2`, `libxslt`, and `libssl-dev` in dependency auditor, with dual system binary detection (`/usr/bin/icecast2` and `icecast`).
- **FFmpeg Icecast Output Assistant & Automated Audio Codec/MIME Resolution**:
  - Interactive destination selector in `DestinationPanel.tsx` supporting 1-click Local Hub integration (auto-populating host, port, mount, and password from managed servers) vs Remote Server manual mode.
  - Automated CLI argument generation mapping audio codecs to proper containers and MIME types (`libmp3lame` → `-f mp3 -content_type audio/mpeg`, `aac` → `-f adts -content_type audio/aac`, `libopus` → `-f ogg -content_type audio/ogg`, `flac` → `-f flac -content_type audio/flac`).
  - Added broadcast stream metadata flags (`-ice_name`, `-ice_genre`, `-ice_description`, `-ice_public`).
- **Modern UI & Full 100% i18n Key Parity**:
  - Added `IcecastConfigForm.tsx` and compact `IcecastServiceCard.tsx` with 1-click access to web admin console (`/admin/`) and live audience telemetry.
  - Added 51 new translation keys with 100% key parity across English, Spanish, and Catalan.

## [2.8.0] - 2026-09-03

### Added
- **Heterogeneous Service Support & Warm Reload Restart Panel in LCD Driver**:
  - CrystalFontz CFA635 / CFA631 display menus now enumerate and manage all service types dynamically (`[FFM]` for FFmpeg, `[MTX]` for MediaMTX Hub, `[ICE]` for Icecast).
  - Dynamic metrics per service type in status detail view (`PATHS:{count} SRT:{port}` for MediaMTX).
  - Added interactive `Restart Panel` action in LCD Main Menu with two-step confirmation dialogue triggering zero-downtime warm reload (`SIGHUP` reload mode) while active streaming processes remain unaffected.
- **Modernized Settings Backup & Restore Facility (v2 Parity)**:
  - Updated `/api/backup/export` and `/api/backup/import` to support universal services, preserving `service_type`, `mediamtx_config`, dependencies leasing flags (`allow_auto_start_deps`, `allow_auto_stop_deps`), and compilation engine bindings.
  - Added dedicated Software Engines & Forge Builds backup section (`software_engines`) with granular export selector and import restoration.
  - Exported and restored modern system preferences: `auto_restart_panel` and `auto_reload_ssl_services`.
  - Modernized `BackupRestoreCard.tsx` UI with categorized selectors, refreshed descriptions, and import preview badge for Software Engines.

## [2.7.0] - 2026-09-01

### Added
- **Warm Reload & Clean Shutdown Lifecycle Architecture**:
  - Implemented standard Linux service lifecycle separation between warm daemon reloads (`systemctl reload` / `update.sh` / Web UI Restart) and full clean service shutdowns (`systemctl stop`).
  - Added `ExecReload=/bin/kill -HUP $MAINPID` and `KillMode=control-group` systemd unit directives with automatic migration in `update.sh` and `install.sh`.
  - Added `SIGHUP` and `SIGUSR1` signal handling in `run_server.py` and `main.py` allowing zero-downtime hot-reloads of orchestrator code without dropping active 24/7 video/audio streams.
  - Implemented `ProcessManager.stop_all_processes(graceful=True)` ensuring clean process termination and zero orphan processes on explicit systemd stops.

### Fixed
- **Settings Persistence & Password Preservation**:
  - Eliminated accidental database password wipes when saving settings without entering a new password.
  - Fixed `UnboundLocalError` on `auto_reload_ssl_services` in `make_settings_response` preventing HTTP 500 errors on `GET /settings`.
  - Added safe fallback branding values for `logo_text` and `node_name` on authentication lock screens and added a custom logo removal action.
  - Resolved `RuntimeError` on Scheduler task event loop discrepancy during Uvicorn shutdown.
- **AudioScience ALSA Matrix Monitoring & Channel Strips**:
  - Filtered out redundant internal monitoring crossover mode enums (`* Monitor Playback Mode`) from hardware output channel strips.
  - Propagated `matrix_source` from backend topology parser and normalized source naming fallback in UI (`Line 0 (Mon)`, `Line 1 (Mon)`).

## [2.6.0] - 2026-08-28

### Added
- **Universal MediaMTX Stream Paths Management & Granular Security**:
  - Implemented full CRUD interface supporting `inherit`, `custom`, and `open` LAN security modes.
  - Decoupled Publish (Push) and Read (Pull) credentials at both global service and individual stream path levels.
- **Bidirectional SRT Access Control Integration**:
  - Implemented SRT stream ID formatting and parsing (`#!::r=<path_id>,m=<publish|request>[,u=...,p=...]`).
  - Integrated interactive, streamlined MediaMTX Hub SRT connection assistant in FFmpeg input and destination forms with masked password previews.
- **In-RAM HLS Live Distribution & Optional Path Recording**:
  - Enabled native in-RAM HLS ring buffer distribution by default (zero disk wear) with configurable segment duration and count.
  - Added optional persistent fMP4/MP4 stream recording to dedicated HLS storage volumes on selected stream paths.
- **Local SSL/TLS Certificate Binding & Port Collision Protection**:
  - Added TLS certificate binding (`serverKey`, `serverCert`, `rtmpServerCert`, `rtspServerCert`) for MediaMTX with automatic RTMPS/RTSPS $+10$ port offset safety allocation.
- **Interactive Stream Connection Matrix & Live URI Generator**:
  - Added real-time connection string generator in `MediaMtxPreviewModal` across RTSP, RTSPS, RTMP, RTMPS, HLS, WebRTC (WHEP/WHIP), and SRT protocols with 1-click clipboard copying.

### Fixed
- **Universal Service Auto-Start & Stale Task Execution Prevention**:
  - Enabled universal service auto-start on boot across all service types (FFmpeg, MediaMTX, Icecast) and eliminated stale historical scheduled task executions on system boot.
- **SQLite Schema Migration Resilience**:
  - Corrected table recreation and column verification order in `software_builds` migrations.

## [2.5.0] - 2026-08-26

### Added
- **Software Engine Registry & Multi-Source Binary Lifecycle**:
  - Implemented centralized **SOFTWARE** management tab in Settings for `FFmpeg`, `MediaMTX`, `Icecast2`, and `Kiosk Cog`.
  - Added support for 3 binary source types: `COMPILED` (Forge), `INSTALLED` (automatic `$PATH` discovery via `which`), and `PRE-COMPILED` (standalone GitHub Release downloads).
  - Implemented strict safety invariant preventing active software engines from disabling all binary sources simultaneously.
  - Added custom engine logo/icon uploader with real-time thumbnail preview, propagating across Forge, Services, and Tasks.
- **Adaptive Process Watchdog by Engine Architecture**:
  - Decoupled transcode-specific checks (zero frames progress `/dev/shm/`, bitrate, speed) from daemon/hub monitoring in `ProcessManager`.
  - MediaMTX, Icecast2, and auxiliary servers are now monitored via a non-intrusive daemon liveness loop (`psutil` for PID liveness and CPU/RAM metrics) eliminating false-positive crash restarts.
- **Modular Frontend Architecture (Dedicated Cards & Modals)**:
  - Extracted `FfmpegServiceCard` preserving video/audio codec, FPS, bitrate, and ABR pipeline metrics.
  - Created `MediaMtxServiceCard` with active protocol matrix (*RTMP :1935, RTSP :8554, WebRTC :8889, SRT :8890, HLS :8888*) and streamlined actions.
  - Extracted `FfmpegPreviewModal` and `MediaMtxPreviewModal` with live terminal audit logs, active listener grid, and log download.
- **Reference-Counted Dependency Leasing Engine & Safety Interlocks**:
  - Implemented singleton `DependencyManager` managing provider leases (`active_leases`) and pinned manual/boot states (`pinned_services`).
  - Implemented *"No estás solo en el mundo"* (active consumers protect provider from premature shutdown) and *"El último que apague la luz"* (graceful shutdown when remaining leases reach 0 on on-demand providers).
  - Added operator capability toggles (`allow_auto_start_deps`, `allow_auto_stop_deps`) in `Service` and `ScheduledTask` configuration.
  - Added auxiliary Hub preset selector in `DestinationPanel` for quick 1-click routing (RTMP, SRT, WHIP).
- **MediaMTX Hub Service Orchestration & Ephemeral In-RAM Configuration**:
  - Implemented `mediamtx_hub` service daemon execution using ephemeral YAML configurations written dynamically to `/dev/shm/` (RAM) with `0600` permissions.
  - Added granular storage isolation for MediaMTX `hls` storage volume (with ring-buffer segment rotation) and dedicated `logs` volume.
  - Extended automated log rotation & retention routine to cover all multi-engine service logs across storage volumes.
  - Added pre-launch socket port validation preventing listening conflicts (RTSP `8554`, RTMP `1935`, HLS `8888`, WebRTC `8889`, SRT `8890`).

## [2.4.0] - 2026-08-24

### Added
- **Magewell Pro & Eco Capture Hardware Orchestration & Live Telemetry**:
  - Integrated native `mwcap-info` and `mwcap-control` driver utilities for deep FPGA telemetry and hardware control without requiring compilation recipes.
  - Implemented `MagewellManager` singleton with PCIe hardware audit (`lspci`/sysfs), driver status detection, live signal lock resolution, color space, and FPGA chipset temperature monitoring.
  - Added dedicated **MAGEWELL** hardware capability card to the Dashboard and management tab to Settings.
  - Added channel configuration modal with hardware video input switching, audio input routing, hardware deinterlacing, and low-latency mode controls.
  - Maintained zero-regression plug & play compatibility with ALSA and V4L2 subsystems (Approach C Hybrid).

## [2.3.0] - 2026-08-21

### Added
- **Desktop Video Carousel & Compact Sub-Device UI**:
  - Implemented carousel navigation for dense multi-channel cards (e.g. *DeckLink Duo 2*, *Quad 2*) with channel pills and lateral controls.
  - Automatically rendered single centered card cleanly without arrows when hardware has a single sub-device/connector (*Intensity Pro*, *DeckLink Mini Recorder*).
  - Maintained persistent physical card selector dropdown in all scenarios.
  - Streamlined spacing, paddings, and typography across the live telemetry and hardware matrix view.
- **Active FFmpeg Services Mapping for DeckLink Devices**:
  - Implemented bidirectional matching between DeckLink hardware channels and running FFmpeg services across `type`, `device`, `format`, and `url` parameters.
- **Strict Storage Type Filtering in Forge**:
  - Filtered storage selectors in `BuildFormModal` strictly by `build` and `builds` types to prevent accidental assignment of log/media storage paths.

### Fixed
- Fixed React hook execution order in `DecklinkSettingsCard` by ensuring `useMemo` hooks execute unconditionally before early loading returns.

## [2.2.0] - 2026-08-21

### Added
- **DeckLink Tools Helper SemVer & Active Default Build Auto-Resolution**:
  - Incremented `decklink-ctl` internal helper tool to `v1.0.1`.
  - Added robust database and filesystem resolution in `DecklinkManager.get_active_helper_path` dynamically locating the exact active default build from the Forge without manual intervention.
  - Added automatic persistence of `binary_path` and `version_output` to SQLite when non-FFmpeg recipes complete compilation in the Forge.
  - Refined DeckLink telemetry key: value rows in Settings UI with natural inline alignment.
  - Sanitized signal locked and video format detection to cleanly handle unconnected physical ports (`No Signal / Auto`).

## [2.1.0] - 2026-08-20

### Added
- **Blackmagic DeckLink Hardware Orchestration & Control (`decklink-ctl`)**:
  - Native C++11 headless helper binary (`backend/forge/sources/decklink-ctl/main.cpp`) utilizing the Blackmagic DeckLink SDK API (`IDeckLinkIterator`, `IDeckLinkProfileAttributes`, `IDeckLinkStatus`, `IDeckLinkConfiguration`).
  - Implemented subcommands for real-time JSON device listing (`list`), signal telemetry (`status`), and connector duplex mode mapping (`configure`).
  - Added compilation recipe `DecklinkToolsRecipe` (`backend/forge/recipes/decklink_tools.py`) in the unified compilation Forge.
- **DeckLink Management Backend & Safety REST API**:
  - Singleton `DecklinkManager` (`backend/core/decklink_manager.py`) orchestrating helper discovery, system package queries (`desktopvideo`), and firmware updater execution (`BlackmagicFirmwareUpdater`).
  - REST endpoints for system status (`GET /api/settings/decklink/status`), real-time signal telemetry (`GET /api/settings/decklink/{device_id}/telemetry`), hardware reconfiguration (`POST /api/settings/decklink/{device_id}/configure`), and card firmware flashing (`POST /api/settings/decklink/{device_index}/firmware-update`).
  - Safety mutual exclusion guard preventing hardware reconfiguration while a DeckLink input/output port is actively used by a running FFmpeg service (`409 Conflict`).
- **DeckLink Settings UI & Hardware Telemetry Rack**:
  - New dedicated `DECKLINK` tab in Settings (`DecklinkSettingsCard.tsx`) with 5-theme dynamic support and zero hardcoded colors.
  - Ecosystem diagnostic banner (OS kernel driver, helper tool availability, firmware integrity, and connected channel count).
  - Interactive connector matrix displaying per-port live signal status, detected video format (`1080p50`, `1080i50`, etc.), colorspace/pixel format, and duplex mode configuration modal.
- **Forge Multi-Engine Navigation & Filtered SDK Inventory**:
  - Expanded Forge navigation tabs supporting `FFmpeg`, `DeckLink Tools`, `Icecast2`, `MediaMTX`, and `Kiosk Cog`.
  - Filtered SDK upload modal (`BuildSdksModal.tsx`) dynamically displaying relevant SDKs when opened from specific compilation profiles.
- **Internationalization (i18n)**:
  - Full translation keys with 100% parity across English (`en.json`), Spanish (`es.json`), and Catalan (`ca.json`).

## [2.0.0] - 2026-08-18

### Added
- **Unified Multi-Type Compilation Forge**:
  - Replaced `FfmpegBuild` with a generic `SoftwareBuild` class and table `software_builds` storing clean, generic software compilation metadata.
  - Implemented modular recipe compilers: `FFmpeg`, `Icecast2`, `MediaMTX`, and `Kiosk Cog`.
  - Added software type dropdown selector in `BuildFormModal` with dynamic validation constraints and conditional tabs (GPU / SDK tabs only display for FFmpeg).
  - Added dynamic software version tag lookup endpoint `/builds/tags/{software_type}`.
  - Added `software_type` badge rendering on `BuildProfileCard` in the unified forge management panel.
- **Off-Repo Existing Database Migration Utility**:
  - Created a database schema migration script `scratch/migrate_builds.py` to upgrade test machines smoothly.

### Fixed & Enhanced
- **Dynamic Muxer & Audio Codec Support for Icecast**:
  - Implemented dynamic container format and content-type selection (`-f mp3`, `-f ogg`, `-f adts`) based on audio codec (`libmp3lame`, `libopus`, `libvorbis`, `aac`).
  - Added system dependency detection and configure flags for `libmp3lame-dev` and `libvorbis-dev` in Forge recipes and `install.sh`.
  - Added fallback header inspection (`lame/lame.h`, `vorbis/codec.h`) for Debian package managers without `.pc` pkg-config manifests.
- **Resilient Process Logging & Startup Error Tracking**:
  - Converted `_log_reader` to use non-blocking `proc.stderr.readline()` for line-by-line streaming without 4 KB chunking delays.
  - Implemented disk-backed log file reading (`process_{id}.log`) for stopped or single-run processes in `GET /processes/{id}/logs`.
  - Attached `_log_reader` immediately at subprocess spawn to capture early exit tracebacks and startup syntax errors.
  - Rendered `🐞 DEBUG` mode badge on service cards when debug logging is active.
- **ALSA Audio Mixer & Topology UI**:
  - Formatted volume readouts with high-precision 1-decimal dB levels and 0–100% normalized percentage indicators.
  - Fixed Mute toggle buttons with explicit `1`/`0` numeric state updates for instant visual UI feedback (Green `ON` / Red `MUTED`).
  - Bound sub-mixer matrix routing modal to a reactive `activeMatrixGroup` selector searching aggregated hardware nodes to preserve all Intel HDA controls in real-time.

## [2.0.0-beta] - 2026-08-11

### Added
- **Unified Multi-Type Service UI Card (`UnifiedServiceCard.tsx`)**:
  - Modular React card component with dynamic slot rendering according to service types (`ffmpeg_stream`, `icecast_server`, `kiosk_browser`, `mediamtx_hub`).
  - Preserved 100% of 1.X Services premium visual design (glassmorphic styling, hover glows, and rounded iconic control buttons: Play `▶`, Stop `⏹`, Restart `🔄`, Logs `📜`, Edit `✏`, Clone `📋`, Delete `🗑`).
  - Added conditional action rendering: "Clone as Task" (`📋`) button is displayed exclusively for `ffmpeg_stream` services.
  - Interactive card click triggers live inspection modal with big video snapshot, GPU/CPU pipeline diagram, and real-time streaming event logs.
  - Integrated read-only implicit dependency badge (`🔗 Linked: Service Name (Auto-managed)`) showing live linked services and consumer reference counts.
  - Added i18n keys for service types and implicit dependency labels across English (`en.json`), Spanish (`es.json`), and Catalan (`ca.json`) with strict key parity.

## [2.0.0-alpha] - 2026-08-11

### Added
- **Unified Services & Dependencies Engine (v2.0 Redesign)**:
  - Replaced legacy `MediaProcess` model with a generic `Service` class storing configuration in a single, schema-agnostic `config` JSON column.
  - Implemented automatic SQLite database migration converting historical `media_processes` records to `services` format on startup, bump schema version to `2.0.0`.
  - Added reference-counting dependency tracking (`ServiceDependency` table) inside `ProcessManager`.
  - Implemented `start_dependencies()` and `stop_unused_dependencies()` to auto-boot dependencies and auto-stop them when reference count falls to 0.
  - Created native REST API endpoints under `/api/services` and `/api/services/{id}/dependencies`.
  - Implemented backwards-compatible shims (Getter/Setter properties and module-level class aliases `MediaProcess = Service`, `ProcessLog = ServiceLog`) ensuring 100% functionality of legacy `/processes` endpoints and unit tests.

## [1.45.0] - 2026-08-07

### Added
- **Backup & Restore System - pfSense Style (`main.py`, `SettingsView.tsx`, `BackupRestoreCard.tsx`)**:
  - Implemented `POST /api/backup/export` endpoint with toggle selection for system settings, media services, scheduled tasks, storage volumes, and notifications.
  - Implemented `POST /api/backup/import` endpoint for atomic JSON backup restoration in SQLite and `.conf` configuration file.
  - Added dedicated **"BACKUP & RESTORE"** sub-tab in `SettingsView.tsx` with interactive export toggles, `.json` file dropzone/uploader, metadata preview box, warning banner, and confirmation modal.
  - Created unit test suite `test_backup_restore_api.py` (`1/1 test PASSED`).
  - Added full i18n key parity across English (`en.json`), Spanish (`es.json`), and Catalan (`ca.json`).

## [1.44.0] - 2026-08-07

### Added
- **Bilateral Service & Task Cloning (`main.py`, `ServicesView.tsx`, `ScheduledTasks.tsx`)**:
  - Implemented `POST /processes/{id}/clone-as-task` endpoint to duplicate a live or stopped `MediaProcess` into a `ScheduledTask` with safe default manual scheduling and safety execution runtime.
  - Implemented `POST /tasks/{id}/clone-as-service` endpoint to duplicate a `ScheduledTask` into a `MediaProcess` service with automatic realtime input handling (`-re` for file inputs) and watchdog auto-recovery defaults.
  - Added interactive **"Copy as Task"** (`services.cloneAsTask`) button on service cards in `ServicesView.tsx`.
  - Added interactive **"Copy as Service"** (`tasks.cloneAsService`) button on task cards in `ScheduledTasks.tsx`.

## [1.43.3] - 2026-08-07

### Fixed
- **i18n Missing Translations Completion (`en.json`, `es.json`, `ca.json`)**:
  - Registered 142 missing translation keys across `sources.*`, `destinations.*`, `forge.*`, `settings.*`, and `common.*` namespaces in English (`en.json`), Spanish (`es.json`), and Catalan (`ca.json`).
  - Restored 100% key parity (744 keys) across all supported languages per Rule X.
  - Eliminated raw un-translated i18n keys in FFmpeg command forge UI (`InputSourcePanel.tsx`, `DestinationPanel.tsx`, `ProcessConfigForm.tsx`, `SettingsView.tsx`, `AlsaAudioSettingsCard.tsx`).

## [1.43.2] - 2026-08-07

### Added
- **On-Boot Retention Cleanup & Maintenance Routine (`task_manager.py`, `main.py`)**:
  - Implemented `TaskManager.execute_on_boot_cleanup()` triggered asynchronously during backend server startup (`startup_event`).
  - Guarantees log rotation and database retention cleanup runs on every boot even if machines were powered off during scheduled midnight cron (`system://log_rotate`).
  - Extended retention cleanup to purge expired `ProcessLog` database records and orphaned `/dev/shm` / `/tmp` progress logs older than 1 day.

## [1.43.1] - 2026-08-07

### Fixed
- **Watchdog Startup Hang Detection (`process_manager.py`)**:
  - Fixed a critical watchdog deadlock where services hanging during startup (e.g. SRT caller socket connection or network stall before producing frames) resulted in an empty progress log file (`0 bytes`), causing `has_had_activity` to remain `False` and bypassing the watchdog stall check indefinitely.
  - Added startup stall timeout evaluation: if a service produces no frames/progress after `network_wait_timeout` (60s default), the watchdog logs an error and force kills the process to trigger automatic recovery.
- **Task Execution Telemetry Payload (`main.py`, `ScheduledTasks.tsx`)**:
  - Restored missing `pid`, `cpu`, `ram`, `fps`, `bitrate`, `speed`, and `retry_count` fields in `GET /tasks` HTTP API response payload (`last_execution`).
  - Bound WebSocket live telemetry stream (`taskExecutions`) to active task cards in `ScheduledTasks.tsx` for real-time rendering.

### Refactored
- **Standalone `FFmpegCommandBuilder` (`core/builders/ffmpeg_builder.py`)**:
  - Extracted FFmpeg CLI command building logic from `ProcessManager` into a dedicated, stateless `FFmpegCommandBuilder` class.
  - Decoupled `TaskManager` from `ProcessManager` instance creation, ensuring both managers call `FFmpegCommandBuilder.build_cmd` cleanly.

## [1.43.0] - 2026-08-06

### Changed
- **ProcessManager as SSOT for FFmpeg Command Generation (`task_manager.py`, `process_manager.py`)**:
  - `TaskManager._build_ffmpeg_cmd` now fully delegates to `ProcessManager._build_ffmpeg_cmd`, eliminating ~620 lines of duplicated command-generation logic that had diverged from the richer service command builder.
  - Tasks now benefit from all ProcessManager features: multi-input format, filter graph, hwaccel, fps_mode, MPEGTS metadata, SRT/UDP/ALSA/HLS outputs, and secondary MJPEG preview output.
  - Fixed `_append_output` to accept `limit_sec` parameter and propagate it correctly through the call chain.
  - Fixed preview file naming: tasks produce `preview_task_{execution_id}.jpg` (unique per execution run), services produce `preview_{proc.id}.jpg`.
  - Added generic `lavfi` input type to `ProcessManager._append_input` to support ScheduledTask input configs using full lavfi expressions in the `path` field.

## [1.42.0] - 2026-08-06

### Added
- **ALSA Audio Hardware Output Support in Task Manager (`task_manager.py`)**:
  - Fixed `_build_ffmpeg_cmd` in `backend/core/task_manager.py` to support `output_type == 'alsa'` (`-f alsa <device>`), matching `process_manager.py` so scheduled tasks configured to output to ALSA soundcards render complete FFmpeg commands.
- **Task Retry Policy & Automatic Watchdog Rescue Loop (`task_manager.py`)**:
  - Implemented automatic retry handling in `task_manager.py` reading `task.retry_policy` (`max_retries`, `retry_delay`). When a task execution fails or hangs, it automatically increments `retry_count`, logs progress, waits `retry_delay` seconds, and restarts execution until retries are exhausted.
- **Unified Task Card UX & Realtime Telemetry (`ScheduledTasks.tsx`)**:
  - Redesigned task cards in `ScheduledTasks.tsx` to display live telemetry (`PID`, `CPU`, `RAM`, `FPS`, `Bitrate`, `Speed`) directly on the card during execution, matching the service cards design.
  - Added live `ABORT` button and `RESCUED X/Y` / `🛡️ WATCHDOG (N)` badges directly on task cards.
  - Removed the redundant top "Realtime Execution Monitor" block, unifying the entire tasks view.

## [1.41.1] - 2026-08-06

### Fixed
- **Task Form Modal Activation Persistence (`ProcessConfigForm.tsx`)**:
  - Fixed `createPayload()` in `ProcessConfigForm.tsx` to explicitly include `is_active: config.is_active` in the JSON payload sent to `onSubmit` when `isTask === true`, ensuring changes to `is_active` persist when saving task edits in the modal form.
- **Toggle Switch UX Redesign (`SchedulingFormSection.tsx`)**:
  - Replaced button badge with the standard, intuitive `peer-checked` toggle switch component matching `LifecycleFormSection.tsx` with `Task Schedule Status: Enabled / Disabled` label for visual parity.

## [1.41.0] - 2026-08-06

### Added
- **Task Form Modal Activation Toggle (`ProcessConfigForm.tsx`, `SchedulingFormSection.tsx`)**:
  - Added `Enable Task Schedule` (`is_active`) toggle switch inside the Task Creation/Editing Modal General tab, allowing operators to set schedule activation state when creating or modifying tasks.
- **Manual Task Execution History Purge (`DELETE /tasks/{task_id}/executions`)**:
  - **Clear History Endpoint**: Added backend endpoint `@app.delete("/tasks/{task_id}/executions")` to delete all historical execution logs for a specific task.
  - **UI Purge Button**: Added **"CLEAR HISTORY"** button (with confirmation warning dialog) in the Task Run History modal (`ScheduledTasks.tsx`).
- **Automated Database Task Log Retention Cleanup (`_execute_log_rotate`)**:
  - Extended system task `system://log_rotate` in `task_manager.py` to automatically purge SQLite `TaskExecution` records older than `retention_days` (default 30 days).

## [1.40.0] - 2026-08-06

### Added
- **Scheduled Tasks Enable/Disable Toggle & 2-Stack UI Parity**:
  - **Enable/Disable State Toggle**: Added `is_active` toggle switch on scheduled task cards to enable or disable recurring cron triggers without deleting the task.
  - **2-Stack Visual Layout**: Restructured `ScheduledTasks.tsx` into two distinct card stacks matching `ServicesView.tsx`: **Active & Scheduled Tasks (Enabled)** vs **Configured Tasks (Disabled / Standby)**.
  - **On-Demand Testing from Disabled Stack**: Enabled the **RUN NOW** button on disabled tasks so operators can test transcode pipelines on-demand without enabling production cron schedules.
  - **Safe Cloning & Import Staging**: Set `is_active = False` by default when cloning or importing tasks, staging new tasks safely in the Disabled stack for audit prior to activation.

### Fixed
- **Audio-Only Telemetry Tag Scoping (`ServicesView.tsx`, `ProcessPreviewModal.tsx`)**:
  - Added `hasVideo` helper strictly hiding FPS tags for audio-only streams (e.g. Icecast playouts).
- **Telemetry Card Digit Length Flickering**:
  - Applied `font-mono tabular-nums` and fixed `min-w-[...]` width containers on telemetry numbers (`CPU`, `RAM`, `FPS`, `Bitrate`, `Speed`).
- **Process Restart Status Preservation (`process_manager.py`, `main.py`)**:
  - Preserved `status = 'restarting'` in DB during restart lifecycle to eliminate UI card flickering between Active and Inactive lists.

## [1.39.0] - 2026-08-05

### Added
- **Proxmox-Style Boot Startup Order & Startup Delay (`auto_start_services`)**:
  - **Startup Order Priority**: Added integer field `startup_order` (default `1`) to specify boot launch hierarchy (order 1 launches before order 2).
  - **Per-Service Startup Delay**: Added integer field `startup_delay` (seconds) to introduce a custom wait time prior to initiating process execution.
  - **Micro-Randomization Jitter**: Added jitter (50ms - 250ms) between process launches to prevent CUDA / DeckLink / NVENC hardware driver race conditions on concurrent starts.
  - **BOOT Card Badges**: Displayed `BOOT (#Order | Delay)` tags on service cards.
- **STOP Service Confirmation Warning Popup**:
  - **UX Parity & Live Stream Safeguard**: Added confirmation dialog on service STOP actions warning the user of immediate live stream signal interruption.
  - **Multi-Language i18n**: Added `stopConfirm` and `restartConfirm` translation keys across `en.json`, `es.json`, and `ca.json`.

### Fixed
- **Synchronous Watchdog Cancellation Protocol (`process_manager.py`)**:
  - **Synchronous Task Death**: Updated `stop_process()` to synchronously await `watchdog_task.cancel()`, ensuring the watchdog task is completely dead before sub-process termination.
  - **PID-Tracked Intentional Stop Set**: Added `stopped_pids` set tracking and explicit `asyncio.CancelledError` handling in `_watchdog()` to eliminate false crash recovery alerts (*"Watchdog: unexpectedly exited. Scheduling restart attempt 1/inf"*).
- **Single-Source HTTP Access Logging (`main.py`)**:
  - **Duplicate Log Suppression**: Attached `logging.NullHandler()` to `uvicorn.access` and bypassed `logger.info()` in `NginxAccessLogMiddleware` when `ACCESS_LOG_PATH` is configured, preventing duplicate log file writes.
- **Inactive Service UI Cleanup & Instant Telemetry Sync (`ServicesView.tsx`, `useProcesses.ts`)**:
  - **Inactive Card Control Cleanup**: Removed redundant STOP button from the `Configured Services (Inactive)` card list.
  - **Instant State Clearing**: Updated WebSocket telemetry listener in `useProcesses.ts` to clear `actionPending` instantly upon target status match (`stopped` or `running`), eliminating UI card freeze during state transitions.

## [1.38.1] - 2026-08-04

### Fixed
- **Strict ROUTE Badge Target Filtering (`AlsaAudioSettingsCard.tsx`)**:
  - **Capture PCM Quadrant Scoping**: Restricted `ROUTE:` badge rendering exclusively to PCM Capture ingestion channels (`isVirtualCapture` / bottom-left quadrant & hardware capture inputs).
  - **Non-Route Enum Exclusion**: Filtered out non-routing Enum controls (crossover modes, channel swap, SPDIF vs AES/EBU digital format selectors) from appearing in the subtext `ROUTE:` badge.

## [1.38.0] - 2026-08-04

### Added
- **ALSA Control Matrix Active Route Badge (`AlsaAudioSettingsCard.tsx`)**:
  - **Subtext Bar ROUTE Badge**: Added an amber/orange badge (`ROUTE: [Source Name]`) in the bottom subtext bar of ALSA channel strips displaying the currently selected capture/routing input at a glance.
  - **Preserved Abacus Grid Alignment**: Kept router control buttons strictly text-free and homogeneous (`w-9 h-8`) to maintain perfect horizontal icon alignment.
  - **Color Palette Consistency**: Matched the amber/orange route badge palette to hardware audio input channels for visual distinction against green FFmpeg process tags.

## [1.37.0] - 2026-08-04

### Added
- **Log Timestamp Timezone Setting (`logging_timestamp_tz`)**:
  - **Settings UI Control**: Added **Log Timestamp Format** dropdown selector in **Settings -> General -> LOGGING CONFIGURATION** with options for `UTC (Universal Coordinated Time - Standard)` and `Local Machine Timezone (Offset)`.
  - **Backend Persistence & Logging**: Persisted `timestamp_tz = utc | local` in `ffmpeg-gui.conf` and updated `ProcessManager` to format process launch and restart log headers according to user timezone preference.
  - **Multilingual Support**: Added translation keys across `en.json`, `es.json`, and `ca.json` with 100% key parity.

## [1.36.1] - 2026-08-04

### Fixed
- **Systemd Unit Update Automation (`update.sh`)**:
  - **Always Update Unit File**: Updated `update.sh` to overwrite `/etc/systemd/system/nvidia-uvm-init.service` with the latest resilient cross-distro unit definition even if the file already exists on the machine.

## [1.36.0] - 2026-08-04

### Added
- **Cross-Distro NVIDIA UVM Systemd Service (`nvidia-uvm-init.service`)**:
  - **Boot Initialization**: Created `/etc/systemd/system/nvidia-uvm-init.service` oneshot systemd unit running `modprobe nvidia_uvm || nvidia-modprobe -u -c 0` as `root` before `ffmpeg-gui.service` starts.
  - **Cross-Distro Resilience**: Added `ConditionPathExists=/proc/driver/nvidia` to ensure non-NVIDIA systems (VAAPI, Intel, AMD, CPU-only) skip the unit cleanly without error.
  - **Lifecycle Automation**: Integrated creation, management, and cleanup in `install.sh`, `update.sh`, and `uninstall.sh`.

### Fixed
- **CUDA Secondary JPEG Preview Restoration**:
  - **Restored Live Dashboard Thumbnails**: Re-enabled secondary 1 fps JPEG preview mapping for CUDA VRAM streams (`is_vram == True`) using `-vf hwdownload,format=nv12,fps=1,scale=480:-1`.

## [1.35.1] - 2026-08-04

### Fixed
- **CLI Flag Adjustments (`-nostdin` removal & `-loglevel info`)**:
  - **Removed `-nostdin`**: Removed `-nostdin` from `ProcessManager._build_ffmpeg_cmd()` to match standard terminal execution behavior.
  - **Adjusted Log level**: Changed debug mode loglevel from `debug` to `info` to prevent FFmpeg CUDA hardware context from querying headless EGL/OpenGL interop symbols during initialization.

## [1.35.0] - 2026-08-04

### Added
- **Diagnostic CLI Command Audit & Debug Logging (`-loglevel debug`)**:
  - **Exact CLI Command Audit Header**: Updated `ProcessManager.start_process()` to print the exact raw FFmpeg command line string (`EXACT CLI COMMAND:\n...`) at the very top of `process_{id}.log` for every process launch and restart.
  - **FFmpeg Verbose Debug Mode**: Enabled `-loglevel debug` flag in `ProcessManager._build_ffmpeg_cmd()` whenever a process has **Debug Mode** enabled (`media_proc.debug_mode == True`).

## [1.34.3] - 2026-08-03

### Fixed
- **Command CLI Preview Progress Path Matching (`process_id`)**:
  - **URL Parameter Propagation**: Updated `POST /processes/preview-cmd` API and `ProcessConfigForm.tsx` to pass and evaluate `process_id` when previewing an existing process command line.
  - **Accurate CLI Display**: Ensures `-progress /dev/shm/ffmpeg_progress_{id}.log` is accurately displayed in the CLI preview modal for saved processes instead of falling back to `_preview.log`.

## [1.34.2] - 2026-08-03

### Fixed
- **Process Log History Retention Across Restarts**:
  - **Preserved Stderr Trace Output**: Updated `ProcessManager.start_process()` to append restart headers (`--- PROCESS RESTART AT ... ---`) to `process_{id}.log` on automatic Watchdog restarts (`is_restart == True`), instead of wiping/truncating the log file to 0 bytes (`wb`).
  - **Crash Diagnostic Visibility**: Ensures previous execution stderr traces are preserved in `data/logs/process_{id}.log` for troubleshooting process crashes.

## [1.34.1] - 2026-08-03

### Fixed
- **CUDA VRAM Dual-Filtergraph Preview Crash (`-map 0:v ... preview_X.jpg`)**:
  - **Embedded Secondary Preview Guard**: Disabled embedding secondary preview JPEG outputs (`-map 0:v -c:v mjpeg -vf hwdownload...`) into main FFmpeg CLI arguments for CUDA/VRAM accelerated streams (`is_vram == True`). This prevents dual-filtering CUDA hardware surface context corruption that caused FFmpeg to crash after 4 seconds (~100 frames).
  - **Progress Log Path Fallback**: Fixed cosmetic progress log path evaluation (`/dev/shm/ffmpeg_progress_None.log`) when constructing preview commands for unsaved processes.

## [1.34.0] - 2026-08-03

### Fixed
- **Boot Concurrency & Hardware Driver Race Conditions (CUDA / NVENC / DeckLink)**:
  - **Global Async Subprocess Spawn Lock (`_spawn_lock`)**: Serialized process spawning in `ProcessManager` with a 1.0s hardware initialization grace gap so multiple FFmpeg instances never contend for CUDA driver contexts (`cuInit`) or DeckLink PCIe hardware locks at the exact same millisecond.
  - **Staggered Auto-Start Loop**: Added a 2.0s staggered delay between auto-started services in `auto_start_services()` on boot, preventing boot-time hardware lock contention.
  - **Anti-Lockstep Watchdog Jitter**: Added process-specific backoff jitter (`(process_id % 5) * 1.0s`) to `_watchdog`, breaking synchronized lockstep restart loops when multiple services crash simultaneously.

## [1.33.1] - 2026-08-03

### Fixed
- **FFmpeg Progress Log & Preview File Permissions (`Permission denied`)**:
  - **`prepare_process_file_permissions` Helper**: Implemented automatic pre-flight file permission reset (`0o666` world read/write) for `/dev/shm/ffmpeg_progress_*.log`, `/tmp/ffmpeg_progress_*.log`, and `/tmp/ffmpeg-gui-previews/preview_*.jpg`.
  - **Permission Conflict Prevention**: Prevents FFmpeg CLI option parser crash (`Failed to open progress URL... Permission denied`) when switching between manual terminal commands executed as `root` and systemd service daemon executed as unprivileged `ffmpeg-gui` user.

## [1.33.0] - 2026-08-03

### Added
- **Boot Reliability & Network Pre-Flight Check**:
  - **Systemd Network Wait Dependency**: Updated `install.sh` systemd unit templates (system & user space) with `After=network.target network-online.target` and `Wants=network-online.target` while strictly preserving `KillMode=process` so live 24/7 streams survive Web GUI panel restarts.
  - **Asynchronous Network Pre-Flight Check (`_async_check_network_readiness`)**: Native 0-dependency network route and DNS resolution readiness check in `ProcessManager` before executing stream restarts.
  - **Configurable Watchdog & Startup Settings**: Added `startup_grace_delay` (default 10s), `network_wait_timeout` (default 60s), and `watchdog_max_backoff` (default 30s) settings in `ffmpeg-gui.conf` and rendered in **WATCHDOG & STARTUP TIMING** card under `SettingsView` General tab.
  - **i18n Multi-Language Translations**: Full translation support in English (`en.json`), Spanish (`es.json`), and Catalan (`ca.json`).

## [1.32.0] - 2026-08-03

### Added
- **ALSA Hardware Controls UX & Performance Refinements**:
  - **Discrete Step Gain Selector (`⚡`)**: Low-step controls (`total_steps <= 6`, e.g. `Front Mic Boost Volume` `0..3`) render a dedicated discrete step button modal with real-time dB calculation (`0 dB`, `+12 dB`, `+24 dB`, `+36 dB`).
  - **60 FPS Synchronous Linked Faders (`<AlsaStereoFaderPair>`)**: Synchronous 60 FPS drag rendering for stereo fader pairs with zero network latency or UI lag.
  - **Smart dB Scale Normalization**: Automatic 0.01 dB scaling (`scale = 100`) for AudioScience & ALSA integer volume controls (`-10000` to `2000` mapped to `-100 dB` to `+20 dB` in 1 dB steps).
  - **Physical Audio Signal Flow Alignment**: Re-ordered channel strip nodes so pre-amp `Boost` controls are positioned directly next to physical connector icons, following natural hardware signal flow (`Bus` -> `Volume` -> `Boost` -> `Connector`).
  - **Master Playout Bus Reclassification**: Routed `Master` / `Master Playback Volume` controls on Intel HDA codecs to **Virtual Playout** (Top-Left Quadrant) for topological clarity.

### Fixed
- **ALSA `amixer cset` Negative Values**: Added `--` CLI option parser terminator to prevent negative numbers (`-2,-2`, `-10000`) from being rejected by `amixer`.
- **`Line` vs `Line Out` Categorization**: Disambiguated `Line` (Hardware Inputs - Bottom Right) from `Line Out` (Hardware Outputs - Top Right).
- **React INP Presentation Delay**: Optimized React render cycles with `React.memo` and `useCallback`, dropping INP presentation delay from 936ms to <16ms.
- **Hardware Output Vumeter Regressions**: Restored peak meters in Top-Right Quadrant via strict word-boundary regex matching.

## [1.31.0] - 2026-07-29

### Added
- **ALSA Audio Hardware GUI Control & Abstraction System**:
  - Native C-API backend wrapper (`AlsaManager` in `backend/core/alsa_manager.py`) using `ctypes` bindings against `libasound.so.2` with C memory safety.
  - Automatic topological classification of raw ALSA control elements into 4 logical quadrants: **Virtual Playout**, **Hardware Outputs**, **Virtual Capture**, and **Hardware Inputs**.
  - Fast-Path WebSocket (`/ws/alsa/meters/{card_index}`) streaming native read-only hardware LED Vumeters (~30Hz) directly onto HTML5 `<canvas>` (0 React DOM re-renders).
  - Broadcast-Grade 4-Quadrant Visual Grid UI (`AlsaAudioSettingsCard.tsx`) in Settings panel under the **ALSA AUDIO** tab.
  - AudioScience-inspired UI/UX rules: fixed compact strip height, synchronized row heights, directional flow arrows (`➔`, `⬅`), and endpoint icons (▶ PLAY, 🔴 REC, 🎤 Mic, 🔊 Speaker, 🎧 Headphones).
  - **Live FFmpeg Process Alias Badges**: Dynamic cross-referencing between running `MediaProcess` instances and ALSA device cards rendering `🏷️ LIVE: Alias` badges on active channels.
  - Multi-channel **Link / Unlink 🔗** toggles for multi-channel audio devices (e.g., Magewell 8-channel SDI capture).

## [1.30.0] - 2026-07-28

### Added
- Asynchronous Email Notifications & Alerting System (`NotificationManager` singleton with `asyncio.Queue` worker).
- State-based failure coalescing for infinite retries (initial crash notice -> silent retry loop -> recovery email after >60s stability).
- SMTP configuration & event trigger controls in Settings UI (Card 5).
- `POST /api/notifications/test` endpoint and **TEST SMTP CONNECTION** button with real-time glassmorphic feedback alert banner.
- Event notification hooks across `ProcessManager`, `TaskManager`, `BuildManager`, `CertificateManager`, and disk storage threshold monitor (>90%).

## [1.29.0] - 2026-07-27

### Added
- Integrated **HTTPS & SSL/TLS Certificate Management** system with standalone ACME (Let's Encrypt) auto-renewal and Custom Certificate Upload.
- Reorganized `Network & Security` Settings view into 3 distinct cards: `ACCESS PASSWORD`, `LISTEN PORTS & NETWORK INTERFACES`, and `SSL / TLS CERTIFICATES`.
- Core `CertificateManager` service with SSOT storage (`data/certs/live/`), keypair cryptographic validation, and event hooks for downstream services.
- System Task #2: `System SSL/TLS Certificate Auto-Renewal Routine` (`system://ssl_renew`) integrated with `ScheduledTasks` execution history and CLI logs.
- Pure Python ACME protocol client (`acme`, `josepy`, `cryptography`) removing system `certbot` binary dependency.
- Automatic temporary TCP Port 80 listener for Let's Encrypt HTTP-01 challenges when running on custom GUI ports.
- Dual HTTP / HTTPS Uvicorn server listeners with automatic HTTP -> HTTPS redirection.
- Dashboard `SYSTEM INFO` telemetry card displaying active SNI Hostname and color-coded expiration counter.

### Fixed
- Resolved false-positive restart warnings in `SettingsView` when logging mode is `journalctl`.
- Fixed local state bindings in `SettingsView` for Network & SSL controls enabling immediate dirty checking and Save Config action.
- Redesigned `sslRenewMessage` into a dedicated glassmorphic alert box.
- Optimized Dashboard `SYSTEM INFO` vertical layout spacing and removed legacy static host OS row.

## [1.28.0] - 2026-07-23

### Added
- Interface Theme System with 5 curated themes (`Studio Dark`, `Cyberpunk Neon`, `Nordic Frost`, `Broadcast Light`, `Warm Paper`).
- Interactive theme selector swatch cards in `SettingsView` with real-time live preview.
- Inline flash-prevention script in `index.html` reading `localStorage` before DOM render.
- Theme configuration persistence in backend settings API and `.conf` file.

## [1.27.0] - 2026-07-23

### Added
- Dedicated SDK Management Modal (`BuildSdksModal`) accessible via `Manage SDKs` button in ForgeView.
- Database persistence for SDK packages via `installed_sdks` table (Schema v1.7.0).
- Strategy pattern processors for `DeckLink` and `NDI` SDK uploads.
- Storage migration for installed SDKs between `sdk` type storage drives.
- Missing SDK safety guard disabling compilation when required SDK versions are missing.

### Changed
- Decoupled and cleaned SDK upload dropzones from `BuildFormModal`.

## [1.26.0] (Frontend) / [1.30.0] (Backend) - 2026-07-22

### Added
- Created `SystemInfoView` (`INFO` option in `MainMenuView`) displaying LAN IP Address, Web GUI Port, Backend Version, Frontend Version, and Node Name with multi-page navigation on 2-row LCD screens.
- Added `recording` LED status profile (`REC `) that blinks in Red when any active service or task is writing output to local disk storage paths (excluding network protocols like HTTP PUT/POST HLS, RTMP, SRT, etc.).
- Added `storage` LED status profile (`STO `) that lights Red when any configured system storage drive or root partition `/` exceeds 90% space utilization.
- Added new LED options (`services`, `resources`, `recording`, `storage`) to `SettingsView.tsx` with full i18n support across English (`en.json`), Spanish (`es.json`), and Catalan (`ca.json`).

### Changed
- Standardized LCD nomenclature from "Streams" to "Services" (`Services: {count}` line in `DashboardView` and `"SRV "` legend prefix).
- Re-labeled "CPU Alert" LED profile to "Resources Alert" (`resources` / `"RES "` legend prefix) checking CPU > 90% or RAM > 90%.

## [1.26.0] (Frontend) - 2026-07-22

### Added
- Completed full multi-language (i18n) refactoring for all form controls, modals, tooltips, warnings, and overlays in Settings (`SettingsView.tsx`) and FFmpeg Forge (`BuildFormModal.tsx`, `BuildProfileCard.tsx`, `BuildTerminal.tsx`).
- Added full translation coverage for LCD integration settings, serial COM port probes, backlight/dimming sliders, status LED profiles, storage drive management, path validation, space utilization details, security password forms, and panel restart confirmation overlays.
- Added full translation coverage for FFmpeg Build Profile creation/editing forms (General tab, GPU Acceleration options & dependency warnings, Third Party SDKs & Protocols, DeckLink/NDI drag-and-drop file uploaders, NDI custom patch uploaders, and Build Terminal log overlay).
- Expanded translation dictionaries (`en.json`, `es.json`, `ca.json`) to 457 keys with 100% key parity across English, Spanish, and Catalan.

## [1.25.0] (Frontend) / [1.29.0] (Backend) - 2026-07-21

### Added
- Integrated full multi-language (i18n) support across `ffmpeg-gui` frontend with English (`en`), Spanish (`es`), and Catalan (`ca`) dictionaries.
- Created `frontend/src/i18n/i18n.ts` initializer module using `i18next` and `react-i18next` with automatic English fallback and `localStorage` language persistence.
- Added dedicated **INTERFACE LANGUAGE** configuration card in `SettingsView.tsx` under General Settings.
- Extended backend `SettingsResponse` and `SettingsUpdate` schemas in `backend/main.py` with `language` persistence to `ffmpeg-gui.conf`.
- Refactored UI views (`Sidebar`, `DashboardView`, `ForgeView`, `InputSourcePanel`, `DestinationPanel`, `FiltersFormSection`) to systematically use `useTranslation()`.
- Added internationalization protocol rule to `.agents/AGENTS.md` enforcing `useTranslation()` and `en.json` single source of truth for future developments.

### Changed
- Added `ForgeIcon` (Lucide Anvil SVG) in `Icons.tsx` replacing wrench icon for La Forja.
- Standardized page headers and subtitles across all views (`ServicesView`, `ScheduledTasks`, `SettingsView`, `ForgeView`, `DashboardView`) to dynamically render translated titles.
- Refactored Services and Scheduled Tasks cards (`SYSTEM` badge, system log cleanup task routines, schedule types, active/disabled status badges, action tooltips, field labels) with `i18n` translations.
- Achieved 100% key parity (309 keys) across English (`en.json`), Spanish (`es.json`), and Catalan (`ca.json`) translation dictionaries.

## [1.24.0] (Frontend) - 2026-07-20

### Added
- Added visual accent color indicator dot to accordion headers and Canvas Badge Accent Color picker with 8 presets for Image layers.
- Assigned automatic unique colors to new layers on creation to distinguish multiple layers of the same format (e.g. multiple PNGs).
- Refactored `OverlayCanvasPreview` elements to measure their actual layout size using `ResizeObserver` and map it dynamically to FFmpeg virtual dimensions.

### Changed
- Configured overlays list to start completely collapsed to reduce layout vertical footprint on tab load.
- Replaced ambiguous reorder arrow icons in accordion headers with vertical arrows (↑/↓) and expand/collapse icons with a pill button (▾ EDIT / ▴ CLOSE).

### Fixed
- Fixed position expression parsing in `overlayPositionHelper.ts` to support negative integer and float margin offsets.
- Isolated the 3-character file format badge (e.g. `PNG`, `JPG`) on the preview canvas to prevent aspect ratio distortion caused by inline layer text labels.

## [1.23.0] (Frontend) - 2026-07-20

### Added
- Integrated 3x3 Broadcast Anchor Grid matrix positioning (9 anchor presets with active state highlighting) and Margin X / Margin Y sliders in `FiltersFormSection.tsx`.
- Refactored `FiltersFormSection.tsx` Overlays sub-tab into a responsive 2-column layout with sticky desktop TV Monitor canvas preview (`OverlayCanvasPreview`) on the left and layer editor controls on the right.
- Added positioning mode toggle per layer (3x3 Broadcast Anchor Grid vs Custom Expression freeform FFmpeg math).
- Enhanced Text overlay parameters with color picker + color presets and optional background box settings (`box=1`, `boxcolor`, `boxborderw`).
- Enhanced Image overlay parameters with Media Storage selector and relative path inputs.

## [1.22.0] (Frontend) - 2026-07-20

### Added
- Created `frontend/src/components/form/OverlayCanvasPreview.tsx` for real-time TV monitor video overlay preview with broadcast safe area guides (Title Safe 80%, Action Safe 90%, Center +) and aspect ratio options (16:9, 4:3, 9:16, 1:1).
- Created `frontend/src/utils/overlayPositionHelper.ts` containing `generateAnchorExpressions`, `parseAnchorFromExpressions`, and `calculateCanvasCoords` for 3x3 grid positioning in Video Overlays Studio.
- Added comprehensive unit tests in `frontend/src/utils/__tests__/overlayPositionHelper.test.ts`.

## [1.21.0] (Frontend) - 2026-07-17

### Added
- Added Logging Configuration settings card in General Settings to manage mode, logs storage, rotation (max bytes and backup count), compression, and retention days.
- Added visual styling and "SYSTEM" badge for system tasks in Scheduled Tasks list.
- Hid Edit and Delete buttons for system tasks while keeping Run Now and Run History/View Logs enabled.

## [1.28.0] (Backend) - 2026-07-17

### Added
- (Backend) Updated `SettingsUpdate` schema to accept new logging configuration fields.
- (Backend) Enhanced `make_settings_response` to read logging configuration from the config file and compare them with active Python logging handlers to flag `restart_required`.
- (Backend) Integrated `POST /settings` endpoint updates to write logging settings into the `.conf` file and query the database to validate storage directories.
- (Backend) Implemented comprehensive unit tests in `backend/tests/test_logging_settings_api.py` covering GET/POST settings endpoints, validation, and active handler state comparison.

## [1.27.0] (Backend) - 2026-07-17

### Added
- (Backend) Added system task execution bypass to bypass standard shell command spawning and run Python internal tasks (prefixed with `system://`).
- (Backend) Seeding of "System Log Rotation and Retention Cleanup" task automatically inside `init_db()` with daily midnight schedule.
- (Backend) Internal log rotation task logic implementation to clean up expired rotated `.gz` logs according to the configured `retention_days`.
- (Backend) Integrated unit tests in `backend/tests/test_system_tasks.py` to cover system task seeding, internal execution, log retention parsing, and execution history database saving.

## [1.26.0] (Backend) - 2026-07-17

### Added
- (Backend) Added `GzippedRotatingFileHandler` which compresses rotated log files using native `gzip` module and purges original uncompressed files.
- (Backend) Added configuration capabilities parsing the `[logging]` section of `ffmpeg-gui.conf` and supporting `journalctl`, `file`, and `both` logging modes.
- (Backend) Integrated unit tests in `backend/tests/test_logging_handler.py` to test Gzipped log rotations and logging configuration logic.

## [1.25.0] (Backend) / [1.5.0] (Database Schema) - 2026-07-17

### Added
- (Backend/Database) Added `is_system` column to `ScheduledTask` model with SQLite migrations to dynamically alter table if it does not exist.
- (Backend) Added comprehensive unit tests in `backend/tests/test_system_task_schema.py` to cover system task schema migrations and database model validation.

## [1.20.0] (Frontend) / [1.24.0] (Backend) / [1.4.0] (Database Schema) - 2026-07-16

### Added
- (Frontend) Added "Modo Debug" toggle, Network Timeout input field, and Logs Storage dropdown selector in the process configuration form.
- (Frontend) Rendered a sleek real-time progress metrics snapshot panel in the process modal when running in normal mode.
- (Frontend) Added a "DEBUG" badge to services cards configured in debug mode.
- (Frontend) Integrated "Descargar Log" button in the debug console preview header.
- (Frontend) Implemented pre-start log deletion confirmation prompts for debug-mode processes when existing console logs reside on the server.
- (Backend/Database) Added `network_timeout`, `debug_mode`, and `log_storage_id` columns to `MediaProcess` model with automatic SQLite schema migrations.
- (Backend) Integrated input network timeouts in command generator for RTMP, RTSP, HTTP, HLS, UDP, and RTP protocols.
- (Backend) Supported background decoupled execution (detaching processes from standard buffers when debug mode is disabled).
- (Backend) Parsed real-time progress stats in the watchdog loop to update DB columns and trigger 15s freeze stall kills.
- (Backend) Added support for re-attaching the watchdog to running processes upon panel restart.

## [1.23.0] (Backend) - 2026-07-16

### Added
- (Backend) Implemented `GET /api/processes/{process_id}/log-exists` endpoint to check process log existence.
- (Backend) Implemented `GET /api/processes/{process_id}/download-log` endpoint to download process log files.
- (Backend) Implemented `GET /api/processes/{process_id}/progress` endpoint to parse real-time progress metrics from shared memory.
- (Backend) Updated `DELETE /processes/{process_id}` endpoint to automatically clean up the associated physical log file from disk.
- (Backend) Added comprehensive unit tests in `backend/tests/test_log_apis.py` to cover log and progress endpoints and automatic log file cleanup.

## [1.22.0] (Backend) - 2026-07-16

### Added
- (Backend) Rewrote `_watchdog` to monitor `/dev/shm` (or `/tmp` fallback) progress files.
- (Backend) Parsed `frame`, `fps`, `bitrate`, `speed`, and `out_time_us` from the progress log, updating real-time process statistics in the database.
- (Backend) Implemented freeze/stall detection in the watchdog loop to force-kill frozen service pipelines if metrics do not change for 15 seconds.
- (Backend) Added support for re-attaching the watchdog to already-running processes upon panel restart, avoiding killing functional streams.
- (Backend) Added unit tests for watchdog stall detection/killing and startup process re-attachment.

## [1.21.0] (Backend) - 2026-07-16

### Added
- (Backend) Resolved logs storage inside `start_process`, falling back to default `"logs"` storage type.
- (Backend) Implemented `network_timeout` limits for RTMP, RTSP, HTTP, HLS, UDP, and RTP inputs.
- (Backend) Appended `-progress` telemetry logging to the FFmpeg arguments.
- (Backend) Supported decoupled/background execution mode when `debug_mode` is `False`, and piped stdout/stderr log reading in debug mode.

## [1.20.0] (Backend) / [1.3.0] (Database Schema) - 2026-07-16


### Added
- (Backend) Added `network_timeout`, `debug_mode`, and `log_storage_id` columns to the `MediaProcess` database model.
- (Backend) Added self-migration rules for the new columns in the `media_processes` table.
- (Backend) Registered and seeded `"Default Logs Storage"` to the default storages.

## [1.19.0] (Frontend) / [1.19.0] (Backend) - 2026-07-10

### Added
- (Frontend) Replaced absolute path inputs in `InputSourcePanel`, `DestinationPanel` (for local recording and local HLS), and `FiltersFormSection` (for overlays) with Storage Selector Dropdowns and Relative Path text inputs.
- (Frontend) Added a warning banner in `DestinationPanel` next to HLS outputs when no HLS storages are configured, and disabled the Deploy/Save buttons in `ProcessConfigForm` to prevent invalid configurations.
- (Backend) Implemented dynamic storage path lookup and resolution in `ProcessManager`, `TaskManager`, and `PreviewManager` using the storage ID and relative path.
- (Backend) Integrated input file existence and output directory writability validations in `ProcessManager` and `TaskManager` to verify paths prior to process spawning.

## [1.18.0] (Frontend) / [1.18.0] (Backend) - 2026-07-10

### Added
- (Frontend) Added a dropdown selector "Build Storage" inside the build profile create/edit form in `BuildFormModal.tsx`.
- (Frontend) Fetches the list of build-type storages from `/api/settings/storages` to populate the dropdown.
- (Frontend) Sends the selected `storage_id` on create/edit requests.
- (Backend) Updated path helpers `get_build_path`, `get_src_path`, `get_install_path`, and `get_disk_usage` in `BuildManager` to accept an optional `builds_root: str = None` argument.
- (Backend) Updated `run_build`, `clean_sources`, and `delete_build` in `BuildManager` to accept `builds_root: str = None` and pass it to any internal path helper calls.
- (Backend) Updated `BuildCreate` and `BuildUpdate` Pydantic schemas to accept `storage_id: Optional[int]`.
- (Backend) Fetch and pass the storage path from the DB for the build profile: `storage_path = build.storage.path if build.storage else None` in compile, delete, and clean endpoints.
- (Backend) In `PUT /builds/{build_id}`, physically migrate the build directory using `shutil.move()` when the `storage_id` is updated, updating the DB record and absolute paths of compiled binaries accordingly.
- (Backend) Added integration test case `test_build_storage_creation_and_migration` in `backend/tests/test_storage_apis.py`.

## [1.17.0] (Frontend) / [1.17.0] (Backend) - 2026-07-10

### Added
- (Frontend) Integrated dynamic **Storage Capacities** subsection inside the System Stats card on the Dashboard, rendering utilization bars and metadata for each configured storage.
- (Frontend) Added a dedicated "Storage" tab in SettingsView with full CRUD capabilities.
- (Frontend) Grouped storage configurations by type (build, media, hls, logs, sdk, preview) with default indicators, directory path validation, and premium space utilization bars.
- (Frontend) Enabled inline editing for storage properties and path testing.
- (Backend) Integrated storage usage telemetry into the broadcast loop: queries configured database storages and calculates space metrics using `shutil.disk_usage` (with grace handling for file/permission errors).
- (Backend) Expanded telemetry test coverage in `backend/tests/test_version_info.py`.

## [1.16.0] (Frontend) / [1.16.0] (Backend) - 2026-07-10

### Added
- (Backend) Implemented Storage CRUD REST API endpoints (`GET`, `POST`, `PUT`, `DELETE /api/settings/storages`).
- (Backend) Implemented `/api/settings/storages/test` preview connection endpoint.
- (Backend) Added disk space usage calculations using `shutil.disk_usage`.
- (Backend) Created comprehensive test suite in `backend/tests/test_storage_apis.py`.
- (Backend) Defined `Storage` database model to represent storage configurations ('build', 'media', 'hls', 'logs', 'sdk', 'preview').
- (Backend) Added a `storage_id` foreign key relation in `FfmpegBuild` model.
- (Backend) Implemented database migration inside `init_db()` to automatically create `storages` table and add `storage_id` column to `ffmpeg_builds` if missing.
- (Backend) Bumped database schema version to `1.2.0`.


## [1.16.0] (Frontend) / [1.14.0] (Backend) - 2026-07-09

### Added
- Added checkbox to enable Adaptive Bitrate (ABR) for HLS streaming in DestinationPanel.
- Implemented HLS Stream Name input field with automatic trailing `.m3u8` extension stripping.
- Added input validation rules for custom HLS variants (resolution format, video/audio bitrate suffixes, with auto-appending "k" suffix for raw digits) and red border indicators on fields failing validation.
- (Frontend) Renamed the Branding tab to "General" and added a "Network Settings" card for configuring the GUI listen port.
- (Frontend) Added restart warning banner, confirmation overlay, and reconnection blocking overlay.
- (Frontend) Implemented panel restart action triggering backend reload, with client-side polling and automatic redirection to the new port.
- (Backend) Integrated `FilterGraphBuilder` for compiling video and audio filters dynamically in HLS ABR flow.
- (Backend) Added dynamic hardware acceleration detection (VRAM/CPU) and automatic encoder transcode stage handling (hwdownload/hwupload) for HLS ABR.
- (Backend) Implemented dynamic naming of master playlist, variant playlists, and TS segment pattern for HLS ABR based on configured `hls_stream_name` and destination path.
- (Backend) Added support for `audio_volume` parameter in `FilterGraphBuilder` to handle raw multiplier/factor volume adjustments.
- (Backend) Add `gui_port` settings update with validation for port range, OS usage, and DB conflicts.
- (Backend) Added bidirectional validation for FFmpeg process ports to block usage of ports reserved by the GUI web panel.

### Fixed
- (Backend) Updated HLS ABR preview command API tests to validate filter integrations, overlays, and audio/video scaling assertions.

## [1.14.0] (Frontend) / [1.11.0] (Backend) - 2026-07-08

### Added
- Filtered out `avahi` from hardware capability cards on the Dashboard.
- Displayed unique, sorted ALSA sound cards under the ALSA capability card when ALSA is active.
- Made the NDI input/output options visible regardless of Avahi daemon availability, adding a warning banner with systemd activation instructions if Avahi is offline.
- Parsed `/proc/asound/cards` inside the capability detection function to extract a list of unique, sorted sound card names and exposed them via the `/system/capabilities` endpoint.
- Added red color-coding to inactive service status bullets and a detailed "ABNORMAL END" warning badge showing watchdog retry counts when a transcoding service halts with errors.
- Updated FFmpeg log telemetry parser to support optional `fps` fields, resolving the issue where speed, bitrate, and telemetry would show up as 0 for audio-only streams (such as ALSA or Icecast outputs).

## [1.13.2] - 2026-07-08

### Added
- Re-enabled full user control on Video/Audio checkboxes (removed rigid lockouts/disables).
- Implemented an interactive warning handler in `handleHasVideoChange`: when enabling video on an audio-only stream, the user can accept to shift the ALSA/Icecast input to INPUT 2 (Secondary Audio Source) and reset INPUT 1 / output to video-compatible defaults.

## [1.13.1] - 2026-07-08

### Added
- Implemented ALSA playout device automatic listing (using `aplay -l` in the backend and exposing `/alsa/playback-devices` route).
- Added dynamic ALSA playout devices dropdown selector in Destination panel with custom manual input fallback.
- Added interactive warning confirmation prompts when switching to an audio-only input or output when video is active, auto-disabling the video stream.
- Locked and disabled stream type checkboxes (Video / Audio) when pure-audio inputs (ALSA capture, HTTP audio stream, or audio generator) are active.

## [1.13.0] - 2026-07-08

### Added
- Integrated ALSA physical soundcard playout (`-f alsa`) support.
- Implemented automatic Audio-Only coercion and interface locking when selecting ALSA or Icecast outputs (automatically disabling the video streams option).
- Created tab state auto-healing redirecting active sub-tabs from video/overlays to audio when video streams are turned off.
- Hid the Transcode GPU/CPU flow diagram inside the General/System section when the stream is in audio-only mode.

## [1.12.0] - 2026-07-07

### Added
- Integrated ISO 10-Band Graphic Equalizer with vertical sliders and real-time SVG logarithmic frequency response curve visualization.
- Implemented Compand dynamic compressor/noise gate with 2D SVG plot mapping transfer function coordinates (-100 to 0 dBFS) over colored VU-meter zones (Gate, Linear, Compression).
- Added final Peak Output Brickwall Limiter (`alimiter`) to prevent audio clipping.
- Structured audio signal path ordering: Highpass/Lowpass -> Gain -> EQ -> Compand -> Limiter -> Sync.
- Introduced frame rate synchronization parameter (`-fps_mode` / `-vsync`) supporting Auto, CFR, VFR, and Passthrough based on FFmpeg version.
- Relocated Audio / Video Sync (`aresample`) configuration to the Video Filters tab, conditioned on the presence of an audio stream.

## [1.11.0] - 2026-07-06

### Changed
- Relocated the transcode pipeline flow diagram (`ResourcePipelineDiagram`) to the General/System tab contents in `ProcessConfigForm.tsx` to keep it structured and clean.
- Wrapped scheduling, lifecycle, and advanced flags components in a responsive 2-column grid layout inside the General/System tab contents.

## [1.10.0] - 2026-07-06

### Added
- Refactored `ResourcePipelineDiagram` to render a high-fidelity SVG Metro Map diagram of the transcode pipeline, visualizing real-time hardware decode/encode GPU/CPU flows, hybrid GPU+CPU filter paths, and stream bypass states.
- Implemented automated Raw/Compressed detection for broadcast capture inputs and outputs.
- Displayed stream-specific filter and decode operation counts next to active CPU and GPU nodes in the SVG diagram.

## [1.9.0] - 2026-07-06

### Added
- Enforced copy-codec filter constraints in ProcessConfigForm and FiltersFormSection, resetting video/audio filters to default empty/disabled states and disabling corresponding input controls when 'copy' is selected.
- Integrated audio codec status and active audio stream/filters into the transcode flow pipeline diagram.

## [1.8.0] - 2026-07-06

### Added
- Rich NVIDIA GPU capabilities detection (GPU model name, architecture, driver version, and CUDA version) using structured XML querying of `nvidia-smi`.
- Symmetric frontend video codec compatibility warning alerts for NVENC codecs (HEVC, H.264), matching VA-API check flows.
- Real-time service uptime tracking, watchdog rescue attempt badges, and last active timestamp labels on dashboard service cards.

### Changed
- Dashboard capabilities card expanded for NVIDIA/NVENC to display GPU details, driver version, CUDA version, and active hardware codecs.

### Fixed
- Resolved SQLite database lock contention and event loop freeze deadlocks by decoupling SQLAlchemy database sessions from asynchronous process and task spawning (`create_subprocess_exec`).

## [1.7.2] - 2026-07-06

### Changed
- Improved start/stop/restart interactions on service and scheduled task cards by disabling all control buttons and displaying animated loading spinners while an action is in progress to provide immediate visual feedback.

## [1.7.1] - 2026-07-02

### Added
- Added client-side port collision checking helper functions and active configuration loading to ProcessConfigForm.
- Initialize dynamic default ports and properties when switching output types in ProcessConfigForm.
- Dynamic port allocation for SRT/UDP/RTP inputs/outputs in initial state using getNextAvailablePort.
- Implemented full client-side validations, error state alerts, and blocked invalid form submissions in ProcessConfigForm.

## [1.7.0] - 2026-07-02

### Added
- Implemented dynamic video and audio codec filtering in the process configuration panel based on the selected output destination to prevent invalid configurations.
- Added software CPU video codecs `libvpx` (VP8) and `libvpx-vp9` (VP9) to the codec registry.
- Registered built-in software audio codec `mp2` (MPEG-2 Audio) for traditional broadcast headers over UDP/TS and SRT.
- Added user confirmation warnings and auto-healing code on output type changes to cleanly reset incompatible codecs to safe defaults.
- Completed and polished broadcast recipe cards for HLS, Local Recording (File), Icecast2, and RTP session streaming outputs.

## [1.6.1] - 2026-07-02

### Fixed
- Resolved a race condition where the terminal overlay was opened before the compilation POST request finished clearing the log file on the backend, causing the console to temporarily display the tail of the previous compilation log.

## [1.6.0] - 2026-07-02

### Added
- Added support for native WebRTC WHIP muxing in FFmpeg via OpenSSL backend configuration flag (`--enable-openssl`).
- Added `libvpx` to the optional pre-flight dependency checker, with auto-detection that automatically appends `--enable-libvpx` to compile options to enable VP8/VP9.
- Added validation constraints to abort compiling WHIP options if an FFmpeg version older than 8.0 is selected.
- Expanded `vainfo` telemetry parser to extract the GPU driver version, libva library version, and VA-API version.
- Display detailed VA-API driver info and hardware codec capabilities in the Dashboard UI.
- Registered `vp8_vaapi` and `vp9_vaapi` hardware video codecs with dynamic GPU compatibility warnings.

## [1.5.2] - 2026-07-01

### Fixed
- Resolved a race condition where aborting a build allowed starting a rebuild immediately before the previous compilation background task and subprocesses finished cleaning up, causing log file contamination and git checkout errors.

### Removed
- Cleaned up residual `libcurl` references and package mappings from the frontend.

## [1.5.1] - 2026-07-01

### Fixed
- Removed `libcurl` dependency check and configure flag generation from the build manager to prevent compilation failures with `Unknown option "--enable-libcurl"`.

## [1.5.0] - 2026-07-01

### Added
- Implemented copyable command snippets next to missing or uninstalled dependencies in both Required and Optional lists.
- Added `nvidia-cuda-dev` and `clang` packages to mapping configurations for Debian/Ubuntu, Fedora/RedHat, and Arch Linux.
- Added automatic GPU vendor and telemetry capability checks to filter out NVIDIA-specific optional dependencies from the aggregated installation command when no NVIDIA GPU is detected.
- Added a refresh button to the environment dependency modal and automatically check/reload dependencies when the modal opens to avoid requiring views swapping to trigger a status update.

### Changed
- Relocated the Linux distribution selector buttons (Debian/Ubuntu, Fedora/RedHat, Arch Linux) to the top of the environment/dependency detail view to serve as a view-wide setting.
- Compacted layout spacing in Dashboard, Services, and Scheduled Tasks views for 1080p density optimization.

### Fixed
- Fixed an infinite network request loop on dependency modal open by wrapping `fetchDeps` in a stable `useCallback` hook.

## [1.4.2] - 2026-07-01

### Added
- Added stale git lock file cleanup (`index.lock`) before repository updates in `BuildManager`.

### Changed
- Configured non-interactive git environment variables for all subprocesses spawned by `BuildManager`.
- Configured build subprocesses to run in a separate process group (`preexec_fn=os.setsid`) and updated `stop_build` to terminate the entire process group.

### Fixed
- Fixed a critical indentation bug in `ProcessManager._watchdog` that prevented SRT listener data activity checks from running and caused watchdog tests to hang.

## [1.4.1] - 2026-07-01

### Fixed
- Filtered out "ffmpeg" from the Dashboard's capabilities list, which represents form select options rather than physical hardware or peripherals.

## [1.4.0] - 2026-07-01

### Added
- Implemented real-time hardware compatibility checking for VA-API codecs: The system dynamically parses `vainfo` profiles (finding specific hardware encoders/decoders) and renders a warning block in `VideoCodecPanel` if the selected hardware codec is not supported by the host's active GPU (e.g. attempting HEVC encoding on a GPU that only supports H.264).

## [1.3.1] - 2026-07-01

### Added
- Integrated `vainfo` as an optional dependency check in pre-flight environment checks. The system will now check for `vainfo` presence and suggest package installation commands if missing to aid in VA-API GPU diagnostics.

## [1.3.0] - 2026-06-30

### Added
- Implemented WebRTC / WHIP (WebRTC HTTP Ingestion Protocol) output destination support. Users can now stream feeds directly to WebRTC-compliant endpoints (like MediaMTX).
- Added automatic `libcurl` pre-flight dependency checks and configure flags to build custom FFmpeg binaries with WebRTC/WHIP networking support.
- Added a "Recommended Broadcast Recipe" advisory card system in `DestinationPanel` for all output types (UDP, SRT, RTMP, WHIP, NDI, DeckLink) showing standard-compliant, optimal video/audio codec combinations.

## [1.2.5] - 2026-06-30

### Fixed
- Fixed dictionary lookup bug in build manager: Corrected the evaluation of the `libopus` dependency check result to access the nested `"dependencies"` dictionary instead of querying the root, resolving the issue where `--enable-libopus` was never appended to configure flags during compilation.

## [1.2.4] - 2026-06-30

### Added
- Integrated `libopus` dependency validation in pre-flight environment checks. If `libopus` headers are missing, the GUI now suggests the correct package installation commands (`libopus-dev` for Debian/Ubuntu, `opus-devel` for Fedora/RHEL, and `opus` for Arch Linux) under the environment overview.

## [1.2.3] - 2026-06-30

### Fixed
- Fixed Opus audio encoding: Changed `-application` and `-vbr` codec options in single-track audio command generation to use stream-specific specifiers (`-application:a` and `-vbr:a`) to prevent FFmpeg option parsing errors when multiple outputs/previews are configured.
- Added automatic `libopus` compilation support: Updated `build_manager.py` to check for system `libopus` library availability via `pkg-config` and automatically append the `--enable-libopus` compilation flag at configure time.

## [1.2.2] - 2026-06-30

### Fixed
- Addressed Chrome DevTools warnings/suggestions regarding missing autofill properties and unlinked labels by adding unique `id` and `name` attributes to all form inputs/selects and properly linking `<label>` elements via `htmlFor`.
- Implemented an `idPrefix` parameter in `InputSourcePanel` to prevent ID collisions when multiple panels are rendered simultaneously.

## [1.2.1] - 2026-06-30

### Changed
- Reverted form sections (Inputs, Codecs, Filters, Output, System) in `ProcessConfigForm` back to conditional rendering to decrease DOM complexity and optimize Interaction to Next Paint (INP).
- Stabilized reference for the `overlays` prop passed to `FiltersFormSection` by using a module-level `EMPTY_ARRAY` constant to prevent breaking `React.memo`.

## [1.2.0] - 2026-06-30

### Added
- Implemented static module-level caches in InputSourcePanel and DestinationPanel to cache Blackmagic Decklink, Video4Linux2, and ALSA devices and formats, preventing redundant backend API requests when rendering or switching inputs/outputs.

## [1.1.0] - 2026-06-30

### Changed
- Optimized tab switching performance in ProcessConfigForm (Service/Task Forms) by keeping all configuration panels mounted in the DOM and toggling visibility with the Tailwind CSS `hidden` class instead of conditional mounting.
- Redesigned the FFmpeg Build Forge modal (`BuildFormModal`) layout to organize options into three distinct tabs (General, Aceleración GPU, SDKs & Protocolos) and constrained scrollable content height to prevent page-level scrolling.

## [1.0.9] - 2026-06-30

### Fixed
- Prevented the watchdog from killing active SRT services by completely disabling active `ffprobe` socket checks for SRT connection types, which previously triggered connection conflicts on point-to-point flows.
- Optimized watchdog probing for UDP/RTP streams to only run when the parsed stream status indicates no active traffic, avoiding socket conflicts.
- Implemented automatic database cleaning on backend startup to permanently sanitize any existing dirty/stale GPU configurations for non-decodable inputs.
- Integrated request-level validation in `/processes` API endpoints to sanitize process creation, updates, and previews before committing to the database.
- Added input type context to the frontend transcode diagram to correctly force CPU-decode representation when decoders like `lavfi` or `alsa` are used, regardless of the selected encoder.

## [1.0.8] - 2026-06-26

### Fixed
- Sanitized input-level hardware decoding configuration. When changing input types in the frontend, stale `hwaccel` and `frames_destination` values are now cleared. In the backend, any stale hardware decoding options for non-decodable inputs (e.g. `lavfi_video`, `lavfi_audio`, `alsa`) are defensively stripped and set to CPU decoding during command generation, preventing FFmpeg conversion crashes and incorrect UI pipeline diagram descriptions.

## [1.0.7] - 2026-06-26

### Changed
- Aligned frontend and backend realtime (-re) flag behavior. The backend now respects explicit "Always ON" or "Always OFF" choices set in the UI instead of overriding them for network inputs, while keeping safe defaults for the "Auto" setting.

## [1.0.6] - 2026-06-26

### Fixed
- Optimized preview filter chain performance by placing `fps=1` before `hwdownload` in CUDA/VAAPI/QSV VRAM filter graphs. This reduces the number of frames downloaded from GPU to CPU from 25 fps to 1 fps, decreasing PCIe and CPU usage by 96% and preventing transcode bottlenecks.

## [1.0.5] - 2026-06-26

### Fixed
- Automatically force-disabled the realtime (-re) flag for network inputs (like RTMP or SRT) to prevent sluggish processing lag, stuttering, and eventual connection timeouts.

## [1.0.4] - 2026-06-26

### Fixed
- Fixed a race condition / self-cancellation bug where the delayed restart task would cancel itself inside `start_process` when attempting to clear pending restarts.

## [1.0.3] - 2026-06-26

### Fixed
- Fixed watchdog logic to prevent setting service status to 'stopped' in the database upon clean exit (exit code 0) if the exit was unexpected and the watchdog will restart the process. This prevents the delayed restart task from aborting.

## [1.0.2] - 2026-06-26

### Fixed
- Fixed SRT listener watchdog logic to prevent killing processes waiting for connections (having 0 kb/s bitrate/fps initially).
- Added logic to automatically restart SRT listeners when a client disconnects and traffic is lost.
- Reset the watchdog restart retry counter (`restart_counts`) to 0 when positive traffic is detected or when a process runs successfully for more than 60 seconds.

## [1.0.1] - 2026-06-26

### Fixed
- Sequential start sequence for 'start on boot' services on startup to avoid database lock contention / deadlock on SQLite.

## [1.0.0] - 2026-06-25

### Added
- Standardized version control system with Single Source of Truth (SSOT) files for Frontend (`package.json`), Backend (`backend/version.py`), and Database Schema (`backend/database/version.py`).
- Dynamic system information and version details rendered in the Dashboard's "System Info" section.
- Automatic Host OS and Architecture detection in backend telemetry broadcast.
- Versions exposed under the `/api/status` FastAPI endpoint.
- Database schema version tracking via the new `schema_info` table.
