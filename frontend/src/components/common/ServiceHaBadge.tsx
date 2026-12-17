import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useOptionalTelemetry } from '../../context/TelemetryContext';
import { RefreshIcon, ShieldIcon, ShieldOffIcon } from '../Icons';
import {
  formatApiErrorDetail,
  getHaBadgeMeta,
  getHaServiceSyncBadgeMeta,
  shouldShowStandbyArmAction,
  type HaActiveLockInfo,
  type HaTriggerStatus,
} from '../../utils/haHelpers';

interface ServiceHaBadgeProps {
  service: {
    id?: number;
    name?: string;
    ha_enabled?: boolean;
    ha_trigger_key?: string | null;
    ha_policy?: string | null;
    ha_desired_running?: boolean;
    ha_revision?: number | null;
    ha_sync_state?: string | null;
    ha_sync_error?: string | null;
    ha_active_lock?: HaActiveLockInfo | null;
    ha_cluster_pending_restarts?: number | null;
    pending_change_mode?: string | null;
  } | null | undefined;
  triggerStatus?: HaTriggerStatus | null;
  compact?: boolean;
  API?: string;
}

export const ServiceHaBadge: React.FC<ServiceHaBadgeProps> = ({
  service,
  triggerStatus,
  compact = false,
  API = '',
}) => {
  const { t } = useTranslation();
  const telemetryCtx = useOptionalTelemetry();
  const [resolvingBusy, setResolvingBusy] = useState(false);

  if (!service?.ha_enabled) return null;

  const triggerKey = String(service.ha_trigger_key || '');
  const resolvedTrigger =
    triggerStatus || (triggerKey && telemetryCtx?.haTriggers?.[triggerKey]) || null;

  const meta = getHaBadgeMeta(service, resolvedTrigger);
  if (!meta) return null;

  const syncMeta = getHaServiceSyncBadgeMeta(
    service.ha_enabled,
    service.ha_sync_state,
    service.ha_revision,
    service.ha_sync_error
  );
  const pendingRestarts = Number(service.ha_cluster_pending_restarts || 0);
  const activeLock = service.ha_active_lock || null;
  const pendingMode = service.pending_change_mode;
  const pendingLabel =
    pendingMode === 'reload'
      ? t('ha.sync.pendingReloadBadge', 'PENDING RELOAD ({{count}})', { count: pendingRestarts })
      : pendingMode === 'restart'
      ? t('ha.sync.pendingRestartBadge', 'PENDING RESTART ({{count}})', { count: pendingRestarts })
      : t('ha.sync.pendingGenericBadge', 'PENDING APPLY ({{count}})', { count: pendingRestarts });

  const handleResolveConflict = async (e: React.MouseEvent) => {
    e.stopPropagation();
    if (!service.id || resolvingBusy) return;
    const confirmed = window.confirm(
      t(
        'ha.sync.resolveConfirm',
        'Resolve HA split-brain conflict by promoting this local node configuration as authoritative winner and pushing to peers?'
      )
    );
    if (!confirmed) return;
    setResolvingBusy(true);
    try {
      const res = await fetch(`${API}/api/ha/services/${service.id}/resolve-conflict`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ winner: 'local' }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        alert(formatApiErrorDetail(body?.detail, t('ha.sync.resolveError', 'Failed to resolve HA conflict')));
      }
    } finally {
      setResolvingBusy(false);
    }
  };

  return (
    <span className="inline-flex flex-wrap items-center gap-1">
      <span
        className={`inline-flex items-center gap-1 rounded border font-mono uppercase tracking-wider ${
          compact ? 'px-1.5 py-0.5 text-[9px]' : 'px-2 py-0.5 text-[10px]'
        } ${meta.toneClass}`}
        title={
          meta.triggerKey
            ? `${t(meta.labelKey, meta.defaultLabel)} (${meta.triggerKey})`
            : t(meta.labelKey, meta.defaultLabel)
        }
      >
        <span className="font-bold">{t(meta.labelKey, meta.defaultLabel)}</span>
        {meta.triggerKey && !compact && (
          <span className="opacity-75">[{meta.triggerKey}]</span>
        )}
        {meta.isFlapping && (
          <span className="ml-0.5 px-1 rounded bg-red-500/20 text-red-400 border border-red-500/40 font-bold">
            {t('ha.badges.flapping', 'FLAPPING')}
          </span>
        )}
      </span>

      {!compact && syncMeta && (
        <span
          className={`inline-flex items-center gap-1 rounded border font-mono uppercase tracking-wider px-1.5 py-0.5 text-[9px] font-bold ${syncMeta.toneClass}`}
          title={syncMeta.errorDetail || t(syncMeta.labelKey, syncMeta.defaultLabel, { rev: syncMeta.revision })}
        >
          {t(syncMeta.labelKey, syncMeta.defaultLabel, { rev: syncMeta.revision })}
        </span>
      )}

      {!compact && syncMeta?.state === 'sync_conflict' && service.id && (
        <button
          type="button"
          disabled={resolvingBusy}
          onClick={handleResolveConflict}
          className="inline-flex items-center gap-1 rounded border border-red-500/45 bg-red-500/15 hover:bg-red-500/25 text-red-400 px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wider cursor-pointer disabled:opacity-50"
          title={t('ha.sync.resolveTooltip', 'Resolve split-brain conflict using local version as winner')}
        >
          {resolvingBusy ? '...' : t('ha.sync.resolveBtn', 'Resolve')}
        </button>
      )}

      {!compact && activeLock && (
        <span
          className="inline-flex items-center gap-1 rounded border border-amber-500/35 bg-amber-500/10 text-amber-400 px-1.5 py-0.5 text-[9px] font-mono"
          title={t('ha.lock.cardTooltip', 'Locked for editing by {{actor}} on {{node}}', {
            actor: activeLock.holder_actor,
            node: activeLock.holder_node_name,
          })}
        >
          {t('ha.lock.cardBadge', 'LOCK: {{actor}}@{{node}}', {
            actor: activeLock.holder_actor,
            node: activeLock.holder_node_name,
          })}
        </span>
      )}

      {!compact && pendingRestarts > 0 && service.id && (
        <span
          className="inline-flex items-center gap-1 rounded border border-amber-500/35 bg-amber-500/10 text-amber-400 px-1.5 py-0.5 text-[9px] font-mono font-bold uppercase tracking-wider"
          title={t(
            'ha.rollingRestart.tooltip',
            '{{count}} node(s) have pending configuration changes — use the Reload or Restart button to apply across the cluster',
            { count: pendingRestarts }
          )}
        >
          {pendingLabel}
        </span>
      )}
    </span>
  );
};

export function useIsHaStandbyBlocked(
  service?: {
    ha_enabled?: boolean;
    ha_trigger_key?: string | null;
    ha_policy?: string | null;
  } | null
): boolean {
  const telemetryCtx = useOptionalTelemetry();
  if (!service?.ha_enabled) return false;
  const triggerKey = String(service.ha_trigger_key || '');
  const trigger = triggerKey ? telemetryCtx?.haTriggers?.[triggerKey] || null : null;
  return shouldShowStandbyArmAction(service, trigger);
}

interface ServiceHaArmButtonProps {
  service?: {
    id: number;
    name?: string | null;
    status?: string | null;
    ha_enabled?: boolean;
    ha_trigger_key?: string | null;
    ha_policy?: string | null;
    ha_desired_running?: boolean;
  } | null;
  canOperate: boolean;
  API?: string;
  onHaArmService?: (procId: number, armed: boolean) => Promise<void> | void;
  variant?: 'icon' | 'pill';
}

export const ServiceHaArmButton: React.FC<ServiceHaArmButtonProps> = ({
  service,
  canOperate,
  API = '',
  onHaArmService,
  variant = 'icon',
}) => {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);

  if (!canOperate || !service?.ha_enabled) return null;

  const armed = service.ha_desired_running !== false;

  const handleToggle = async () => {
    if (armed) {
      const confirmMessage =
        service.status === 'running'
          ? t(
              'ha.actions.disarmLiveConfirm',
              'Disarm HA service "{{name}}"? It will stop the live process on the ACTIVE node and keep all cluster peers stopped until re-armed.',
              { name: service.name || `#${service.id}` }
            )
          : t(
              'ha.actions.disarmClusterConfirm',
              'Disarm HA service "{{name}}"? Even though this node is currently stopped/STANDBY, disarming is a cluster-wide action and will immediately STOP the live service on the ACTIVE node until re-armed.',
              { name: service.name || `#${service.id}` }
            );
      const ok = window.confirm(confirmMessage);
      if (!ok) return;
    }
    setBusy(true);
    try {
      if (onHaArmService) {
        await onHaArmService(service.id, !armed);
      } else {
        await fetch(`${API}/api/processes/${service.id}/ha-arm`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ armed: !armed }),
        });
      }
    } finally {
      setBusy(false);
    }
  };

  const toneClass = armed
    ? 'bg-red-500/15 border-red-500/40 text-red-400 hover:bg-red-500/25'
    : 'bg-emerald-500/15 border-emerald-500/40 text-emerald-400 hover:bg-emerald-500/25';

  const tooltip = armed
    ? t('ha.actions.haArmedTooltip', 'HA Armed in cluster — click to disarm and stop across nodes')
    : t('ha.actions.haDisarmedTooltip', 'HA Disarmed in cluster — click to arm and allow active execution');

  return (
    <button
      type="button"
      disabled={busy}
      onClick={handleToggle}
      className={
        variant === 'pill'
          ? `h-9 px-3 rounded-xl border flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider transition-all hover:scale-105 disabled:opacity-50 cursor-pointer ${toneClass}`
          : `w-9 h-9 rounded-xl border flex items-center justify-center transition-all hover:scale-105 disabled:opacity-50 cursor-pointer ${toneClass}`
      }
      title={tooltip}
    >
      {busy ? (
        <RefreshIcon size={variant === 'pill' ? 13 : 16} className="animate-spin" />
      ) : armed ? (
        <ShieldOffIcon size={variant === 'pill' ? 13 : 16} />
      ) : (
        <ShieldIcon size={variant === 'pill' ? 13 : 16} />
      )}
      {variant === 'pill' && (
        <span>{armed ? t('ha.actions.disarmBtnLabel', 'Disarm HA') : t('ha.actions.armBtnLabel', 'Arm HA')}</span>
      )}
    </button>
  );
};
