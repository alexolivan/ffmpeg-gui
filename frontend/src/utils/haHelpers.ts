export interface HaLinkedServiceSummary {
  id: number;
  name: string;
  service_type: string;
  ha_policy: string;
  ha_desired_running: boolean;
  ha_critical_for_health: boolean;
  status: string;
}

export interface HaElectionVotePeerSummary {
  peer_id?: number | null;
  name: string;
  node_role?: string;
  vote_granted: boolean;
  reason?: string | null;
  leader_node_id?: string | null;
}

export interface HaElectionRuntimeSummary {
  trigger_key: string;
  epoch: number;
  votes_granted: number;
  quorum_required: number;
  voters_total: number;
  leader_node_id?: string | null;
  leader_name?: string | null;
  readiness_blocked_reason?: string | null;
  lease_remaining_seconds: number;
  quorum_warning?: 'EVEN_QUORUM_NO_FAULT_TOLERANCE' | 'SOLO_ELECTION_NODE' | string | null;
  peer_votes?: HaElectionVotePeerSummary[];
}

export interface ElectionQuorumSummary {
  isActive: boolean;
  votesGranted: number;
  quorumRequired: number;
  votersTotal: number;
  onlineVoters: number;
  hasLeader: boolean;
  leaderLabel: string;
  blockedReason: string | null;
}

export interface HaTriggerStatus {
  id: number;
  key: string;
  name: string;
  trigger_type: 'ip_presence' | 'external_signal' | 'cluster_election' | string;
  target_ip?: string | null;
  interface_name?: string | null;
  hold_off_seconds: number;
  demote_grace_seconds: number;
  flap_window_seconds: number;
  flap_threshold: number;
  health_enabled: boolean;
  election_heartbeat_interval_seconds?: number;
  election_lease_ttl_seconds?: number;
  election_preempt?: boolean;
  election_peer_ids?: number[] | null;
  election?: HaElectionRuntimeSummary | null;
  last_state: 'active' | 'standby' | string;
  runtime_state: 'active' | 'standby' | 'promoting' | 'demoting' | string;
  is_flapping: boolean;
  flap_count_in_window: number;
  effective_hold_off: number;
  last_changed_at?: string | null;
  linked_services?: HaLinkedServiceSummary[];
}

export interface HaKernelAdvisor {
  ip_nonlocal_bind: boolean;
  needs_nonlocal_bind: boolean;
  level: 'ok' | 'warning' | string;
  always_on_vip_services: Array<{
    id: number;
    name: string;
    ips: string[];
  }>;
  remediation_command: string;
  persistent_hint: string;
}

export interface HaStatusResponse {
  ha_node_id?: string | null;
  ha_weight: number;
  ha_ssl_trigger_key?: string | null;
  triggers: HaTriggerStatus[];
  kernel_advisor: HaKernelAdvisor;
  ssl_peers: Array<{
    id: number;
    name: string;
    status: string;
    allow_ha_replication: boolean;
    ha_ssl_sync_enabled: boolean;
    ha_group?: string | null;
    ha_weight: number;
    last_seen?: string | null;
  }>;
}

export interface HaBadgeMeta {
  state: 'active' | 'standby_armed' | 'standby_paused' | 'always_on' | 'promoting' | 'demoting';
  labelKey: string;
  defaultLabel: string;
  toneClass: string;
  isFlapping: boolean;
  isStandby: boolean;
  isTransitioning: boolean;
  policy: 'master_only' | 'always_on';
  triggerKey: string;
}

export function getHaBadgeMeta(
  service: {
    ha_enabled?: boolean;
    ha_trigger_key?: string | null;
    ha_policy?: string | null;
    ha_desired_running?: boolean;
  } | null | undefined,
  trigger?: Pick<HaTriggerStatus, 'key' | 'last_state' | 'runtime_state' | 'is_flapping'> | null
): HaBadgeMeta | null {
  if (!service?.ha_enabled) return null;

  const policy: 'master_only' | 'always_on' =
    service.ha_policy === 'always_on' ? 'always_on' : 'master_only';
  const triggerKey = String(service.ha_trigger_key || trigger?.key || '');
  const committed = String(trigger?.last_state || 'standby').toLowerCase();
  const runtime = String(trigger?.runtime_state || committed).toLowerCase();
  const isFlapping = Boolean(trigger?.is_flapping);
  const desiredRunning = service.ha_desired_running !== false;

  if (runtime === 'promoting') {
    return {
      state: 'promoting',
      labelKey: 'ha.badges.promoting',
      defaultLabel: 'HA: PROMOTING',
      toneClass: 'bg-amber-500/15 text-amber-400 border-amber-500/35',
      isFlapping,
      isStandby: true,
      isTransitioning: true,
      policy,
      triggerKey,
    };
  }

  if (runtime === 'demoting') {
    return {
      state: 'demoting',
      labelKey: 'ha.badges.demoting',
      defaultLabel: 'HA: DEMOTING',
      toneClass: 'bg-amber-500/15 text-amber-400 border-amber-500/35',
      isFlapping,
      isStandby: false,
      isTransitioning: true,
      policy,
      triggerKey,
    };
  }

  if (policy === 'always_on') {
    return {
      state: 'always_on',
      labelKey: 'ha.badges.alwaysOn',
      defaultLabel: committed === 'active' ? 'HA: ACTIVE (ALWAYS-ON)' : 'HA: ALWAYS-ON',
      toneClass:
        committed === 'active'
          ? 'bg-brand-lime/15 text-brand-lime border-brand-lime/35'
          : 'bg-brand-blue/15 text-brand-blue border-brand-blue/35',
      isFlapping,
      isStandby: committed !== 'active',
      isTransitioning: false,
      policy,
      triggerKey,
    };
  }

  if (committed === 'active') {
    return {
      state: 'active',
      labelKey: 'ha.badges.active',
      defaultLabel: 'HA: ACTIVE',
      toneClass: 'bg-brand-lime/15 text-brand-lime border-brand-lime/35',
      isFlapping,
      isStandby: false,
      isTransitioning: false,
      policy,
      triggerKey,
    };
  }

  if (desiredRunning) {
    return {
      state: 'standby_armed',
      labelKey: 'ha.badges.standbyArmed',
      defaultLabel: 'HA: STANDBY (ARMED)',
      toneClass: 'bg-amber-500/15 text-amber-400 border-amber-500/35',
      isFlapping,
      isStandby: true,
      isTransitioning: false,
      policy,
      triggerKey,
    };
  }

  return {
    state: 'standby_paused',
    labelKey: 'ha.badges.standbyPaused',
    defaultLabel: 'HA: STANDBY (PAUSED)',
    toneClass: 'bg-[var(--input-bg)] text-[var(--text-secondary)] border-[var(--glass-border)]',
    isFlapping,
    isStandby: true,
    isTransitioning: false,
    policy,
    triggerKey,
  };
}

export function shouldBlockAlwaysOnForOutput(outputConfig: any): boolean {
  if (!outputConfig || typeof outputConfig !== 'object') return false;
  const outType = String(outputConfig.type || '').trim().toLowerCase();
  if (outType === 'file') return true;
  if (outType === 'tee' && Array.isArray(outputConfig.tee_targets)) {
    return outputConfig.tee_targets.some(
      (target: any) => target && String(target.type || '').trim().toLowerCase() === 'file'
    );
  }
  return false;
}

export function shouldShowStandbyArmAction(
  service: {
    ha_enabled?: boolean;
    ha_policy?: string | null;
  } | null | undefined,
  trigger?: Pick<HaTriggerStatus, 'last_state'> | null
): boolean {
  if (!service?.ha_enabled) return false;
  const policy = service.ha_policy || 'master_only';
  if (policy !== 'master_only') return false;
  const committed = String(trigger?.last_state || 'standby').toLowerCase();
  return committed !== 'active';
}

export function validateHaHysteresis(
  holdOffSeconds: number,
  demoteGraceSeconds: number,
  flapWindowSeconds: number = 300,
  flapThreshold: number = 4
): { valid: boolean; errorKey?: string; defaultMessage?: string } {
  if (!Number.isFinite(holdOffSeconds) || holdOffSeconds < 0 || holdOffSeconds > 300) {
    return {
      valid: false,
      errorKey: 'ha.validation.holdOffRange',
      defaultMessage: 'Hold-off must be between 0 and 300 seconds.',
    };
  }
  if (!Number.isFinite(demoteGraceSeconds) || demoteGraceSeconds < 0 || demoteGraceSeconds > holdOffSeconds) {
    return {
      valid: false,
      errorKey: 'ha.validation.demoteExceedsHoldOff',
      defaultMessage: 'Demote grace must be between 0 and hold-off seconds.',
    };
  }
  if (!Number.isFinite(flapWindowSeconds) || flapWindowSeconds < 10 || flapWindowSeconds > 3600) {
    return {
      valid: false,
      errorKey: 'ha.validation.flapWindowRange',
      defaultMessage: 'Flap window must be between 10 and 3600 seconds.',
    };
  }
  if (!Number.isFinite(flapThreshold) || flapThreshold < 2 || flapThreshold > 50) {
    return {
      valid: false,
      errorKey: 'ha.validation.flapThresholdRange',
      defaultMessage: 'Flap threshold must be between 2 and 50 transitions.',
    };
  }
  return { valid: true };
}

export function isHaStandbyBlockedError(detail: any): boolean {
  if (!detail) return false;
  if (typeof detail === 'object' && detail.code === 'HA_STANDBY_BLOCKED') return true;
  if (typeof detail === 'string' && detail.includes('HA_STANDBY_BLOCKED')) return true;
  return false;
}

/** Merge REST /api/ha/status trigger rows with live SSE haTriggers updates without losing initial order. */
export function mergeHaTriggers(
  baseTriggers: HaTriggerStatus[] | undefined | null,
  liveMap: Record<string, HaTriggerStatus> | undefined | null
): HaTriggerStatus[] {
  const base = Array.isArray(baseTriggers) ? baseTriggers : [];
  if (!liveMap || Object.keys(liveMap).length === 0) return base;
  const merged = base.map((tr) => (liveMap[tr.key] ? { ...tr, ...liveMap[tr.key] } : tr));
  Object.values(liveMap).forEach((liveTr) => {
    if (!merged.some((item) => item.key === liveTr.key)) {
      merged.push(liveTr);
    }
  });
  return merged;
}

export interface HaParityWarning {
  code: string;
  severity: 'warning' | 'error' | string;
  peer?: string;
  target?: string;
  message: string;
}

export interface HaParityResponse {
  parity_ok: boolean;
  warnings: HaParityWarning[];
  local: {
    ha_node_id?: string | null;
    ha_weight: number;
    smtp_enabled: boolean;
    broadcast_standard: string;
    ha_builds: Array<Record<string, any>>;
    ha_storages: Array<Record<string, any>>;
  };
  peers: Array<{
    peer_id: number;
    peer_name: string;
    status: string;
    snapshot?: Record<string, any> | null;
  }>;
}

export interface HaStorageVerifyPeerResult {
  peer_id: number;
  peer_name: string;
  result?: 'verified' | 'failed' | 'offline' | string;
  status?: 'verified' | 'missing' | 'mismatch' | 'offline' | 'error' | string;
  fs_type?: string | null;
  writable?: boolean;
  error?: string | null;
  reason?: string | null;
  detail?: string | null;
}

export interface HaStorageVerifyResult {
  status: 'verified' | 'partial_offline' | 'failed' | 'no_peers' | string;
  code?: string;
  message?: string | null;
  ha_storage_key?: string;
  fs_type?: string | null;
  is_shared_fs?: boolean;
  peer_count?: number;
  verified_count?: number;
  failed_count?: number;
  offline_count?: number;
  peers?: HaStorageVerifyPeerResult[];
  verified_at?: string | null;
}

export function normalizeHaVerifyPeerEntry(pr: HaStorageVerifyPeerResult): {
  state: string;
  detail: string;
  toneClass: string;
} {
  const state = String(pr.result || pr.status || 'unknown').toLowerCase();
  const detail = String(pr.error || pr.reason || pr.detail || '').trim();
  const toneClass =
    state === 'verified'
      ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30'
      : state === 'offline'
        ? 'bg-amber-500/10 text-amber-400 border-amber-500/30'
        : 'bg-red-500/10 text-red-400 border-red-500/30';
  return { state, detail, toneClass };
}

export interface HaBuildSyncBadgeMeta {
  state: 'synced' | 'build_drift' | 'not_ready' | 'sync_conflict' | string;
  labelKey: string;
  defaultLabel: string;
  toneClass: string;
}

export function getHaBuildSyncBadgeMeta(
  haEnabled?: boolean,
  haSyncState?: string | null
): HaBuildSyncBadgeMeta | null {
  if (!haEnabled) return null;
  const state = String(haSyncState || 'synced').toLowerCase();
  if (state === 'build_drift') {
    return {
      state,
      labelKey: 'ha.builds.syncStateDrift',
      defaultLabel: 'HA: DRIFT',
      toneClass: 'bg-amber-500/15 text-amber-400 border-amber-500/35',
    };
  }
  if (state === 'not_ready') {
    return {
      state,
      labelKey: 'ha.builds.syncStateNotReady',
      defaultLabel: 'HA: NOT READY',
      toneClass: 'bg-red-500/15 text-red-400 border-red-500/35',
    };
  }
  if (state === 'sync_conflict') {
    return {
      state,
      labelKey: 'ha.builds.syncStateConflict',
      defaultLabel: 'HA: CONFLICT',
      toneClass: 'bg-red-500/15 text-red-400 border-red-500/35',
    };
  }
  return {
    state: 'synced',
    labelKey: 'ha.builds.syncStateSynced',
    defaultLabel: 'HA: SYNCED',
    toneClass: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/35',
  };
}

export function formatApiErrorDetail(detail: any, fallback: string): string {
  if (!detail) return fallback;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    const msgs = detail
      .map((item) => {
        if (typeof item === 'string') return item;
        if (item && typeof item === 'object') {
          return item.msg || item.message || item.detail || JSON.stringify(item);
        }
        return String(item);
      })
      .filter(Boolean);
    return msgs.length > 0 ? msgs.join('; ') : fallback;
  }
  if (typeof detail === 'object') {
    if (typeof detail.message === 'string' && detail.message.trim()) {
      return detail.code ? `[${detail.code}] ${detail.message}` : detail.message;
    }
    if (typeof detail.detail === 'string' && detail.detail.trim()) {
      return detail.detail;
    }
    try {
      return JSON.stringify(detail);
    } catch {
      return fallback;
    }
  }
  return fallback;
}

export function slugifyHaStorageKey(name: string): string {
  const clean = String(name || '')
    .toLowerCase()
    .replace(/[^a-z0-9_-]+/g, '_')
    .replace(/^_+|_+$/g, '');
  return clean.slice(0, 64);
}

export interface HaActiveLockInfo {
  ha_uuid: string;
  holder_node_id: string;
  holder_node_name: string;
  holder_actor: string;
  lock_token?: string;
  base_revision?: number;
  degraded_mode?: boolean;
  acquired_at?: string | null;
  expires_at?: string | null;
  remaining_seconds?: number;
}

export interface HaServiceSyncBadgeMeta {
  state: 'synced' | 'sync_conflict' | 'sync_error' | 'pending_pull' | string;
  revision: number;
  labelKey: string;
  defaultLabel: string;
  toneClass: string;
  errorDetail: string | null;
}

export function getHaServiceSyncBadgeMeta(
  haEnabled?: boolean,
  haSyncState?: string | null,
  haRevision?: number | null,
  haSyncError?: string | null
): HaServiceSyncBadgeMeta | null {
  if (!haEnabled) return null;
  const rev = Math.max(1, Number(haRevision || 1));
  const state = String(haSyncState || 'synced').toLowerCase();
  if (state === 'sync_conflict') {
    return {
      state,
      revision: rev,
      labelKey: 'ha.sync.conflictBadge',
      defaultLabel: 'SYNC CONFLICT',
      toneClass: 'bg-red-500/15 text-red-400 border-red-500/35',
      errorDetail: haSyncError || null,
    };
  }
  if (state === 'sync_error') {
    return {
      state,
      revision: rev,
      labelKey: 'ha.sync.errorBadge',
      defaultLabel: 'SYNC ERROR',
      toneClass: 'bg-red-500/15 text-red-400 border-red-500/35',
      errorDetail: haSyncError || null,
    };
  }
  if (state === 'pending_pull') {
    return {
      state,
      revision: rev,
      labelKey: 'ha.sync.pendingBadge',
      defaultLabel: 'PENDING PULL',
      toneClass: 'bg-amber-500/15 text-amber-400 border-amber-500/35',
      errorDetail: haSyncError || null,
    };
  }
  return {
    state: 'synced',
    revision: rev,
    labelKey: 'ha.sync.syncedBadge',
    defaultLabel: `SYNCED v${rev}`,
    toneClass: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/35',
    errorDetail: null,
  };
}

export function validateHaElectionParams(
  heartbeatSeconds: number,
  leaseTtlSeconds: number,
  demoteGraceSeconds: number
): { valid: boolean; errorKey?: string; defaultMessage?: string } {
  if (!Number.isFinite(heartbeatSeconds) || heartbeatSeconds < 1 || heartbeatSeconds > 10) {
    return {
      valid: false,
      errorKey: 'ha.validation.electionHeartbeatRange',
      defaultMessage: 'Election heartbeat interval must be between 1 and 10 seconds.',
    };
  }
  if (!Number.isFinite(leaseTtlSeconds) || leaseTtlSeconds < 6 || leaseTtlSeconds > 60) {
    return {
      valid: false,
      errorKey: 'ha.validation.electionLeaseRange',
      defaultMessage: 'Election lease TTL must be between 6 and 60 seconds.',
    };
  }
  if (leaseTtlSeconds < heartbeatSeconds * 3) {
    return {
      valid: false,
      errorKey: 'ha.validation.electionLeaseRatio',
      defaultMessage: 'Election lease TTL must be at least 3x heartbeat interval.',
    };
  }
  if (leaseTtlSeconds <= demoteGraceSeconds) {
    return {
      valid: false,
      errorKey: 'ha.validation.electionLeaseExceedsDemote',
      defaultMessage: 'Election lease TTL must be strictly greater than demote grace seconds.',
    };
  }
  return { valid: true };
}

export function formatLockRemainingSeconds(seconds?: number | null): string {
  const s = Math.max(0, Math.floor(Number(seconds || 0)));
  const mins = Math.floor(s / 60);
  const rem = s % 60;
  return `${String(mins).padStart(2, '0')}:${String(rem).padStart(2, '0')}`;
}

export function summarizeElectionQuorum(tr: HaTriggerStatus): ElectionQuorumSummary {
  const runtime = String(tr.runtime_state || tr.last_state || 'standby').toLowerCase();
  const isActive = runtime === 'active';
  const el = tr.election;
  const votersTotal = Math.max(1, el?.voters_total ?? 1);
  const quorumRequired = Math.max(1, el?.quorum_required ?? 1);
  const votesGranted = Math.max(0, el?.votes_granted ?? 0);
  const peerVotes = Array.isArray(el?.peer_votes) ? el!.peer_votes! : [];
  const onlineVoters =
    peerVotes.length > 0
      ? peerVotes.filter((v) => v.reason !== 'OFFLINE').length
      : isActive
        ? Math.max(votesGranted, 1)
        : 0;
  const rawLeaderId = (el?.leader_node_id || '').trim();
  const rawLeaderName = (el?.leader_name || '').trim();
  const shortId = rawLeaderId.length > 10 ? `${rawLeaderId.slice(0, 8)}…` : rawLeaderId;
  return {
    isActive,
    votesGranted,
    quorumRequired,
    votersTotal,
    onlineVoters,
    hasLeader: Boolean(rawLeaderId),
    leaderLabel: rawLeaderName || shortId,
    blockedReason: el?.readiness_blocked_reason || null,
  };
}
