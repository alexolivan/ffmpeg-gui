export interface HaLinkedServiceSummary {
  id: number;
  name: string;
  service_type: string;
  ha_policy: string;
  ha_desired_running: boolean;
  ha_critical_for_health: boolean;
  status: string;
}

export interface HaTriggerStatus {
  id: number;
  key: string;
  name: string;
  trigger_type: 'ip_presence' | 'external_signal' | string;
  target_ip?: string | null;
  interface_name?: string | null;
  hold_off_seconds: number;
  demote_grace_seconds: number;
  flap_window_seconds: number;
  flap_threshold: number;
  health_enabled: boolean;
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
