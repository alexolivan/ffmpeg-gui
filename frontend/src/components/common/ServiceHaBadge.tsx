import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useOptionalTelemetry } from '../../context/TelemetryContext';
import { RefreshIcon, ShieldIcon } from '../Icons';
import {
  getHaBadgeMeta,
  shouldShowStandbyArmAction,
  type HaTriggerStatus,
} from '../../utils/haHelpers';

interface ServiceHaBadgeProps {
  service: {
    ha_enabled?: boolean;
    ha_trigger_key?: string | null;
    ha_policy?: string | null;
    ha_desired_running?: boolean;
  } | null | undefined;
  triggerStatus?: HaTriggerStatus | null;
  compact?: boolean;
}

export const ServiceHaBadge: React.FC<ServiceHaBadgeProps> = ({
  service,
  triggerStatus,
  compact = false,
}) => {
  const { t } = useTranslation();
  const telemetryCtx = useOptionalTelemetry();

  if (!service?.ha_enabled) return null;

  const triggerKey = String(service.ha_trigger_key || '');
  const resolvedTrigger =
    triggerStatus || (triggerKey && telemetryCtx?.haTriggers?.[triggerKey]) || null;

  const meta = getHaBadgeMeta(service, resolvedTrigger);
  if (!meta) return null;

  return (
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
  const telemetryCtx = useOptionalTelemetry();
  const [busy, setBusy] = useState(false);

  if (!canOperate || !service?.ha_enabled) return null;

  const triggerKey = String(service.ha_trigger_key || '');
  const trigger = triggerKey ? telemetryCtx?.haTriggers?.[triggerKey] || null : null;
  if (!shouldShowStandbyArmAction(service, trigger)) return null;

  const armed = service.ha_desired_running !== false;

  const handleToggle = async () => {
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
    ? 'bg-amber-500/15 border-amber-500/35 text-amber-400 hover:bg-amber-500/25'
    : 'bg-brand-lime/15 border-brand-lime/35 text-brand-lime hover:bg-brand-lime/25';

  const tooltip = armed
    ? t('ha.actions.disarmTooltip', 'Disarm HA failover (keep stopped even if promoted to ACTIVE)')
    : t('ha.actions.armTooltip', 'Arm HA failover (start automatically when promoted to ACTIVE)');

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
      ) : (
        <ShieldIcon size={variant === 'pill' ? 13 : 16} />
      )}
      {variant === 'pill' && (
        <span>{armed ? t('ha.actions.disarm', 'Disarm') : t('ha.actions.arm', 'Arm')}</span>
      )}
    </button>
  );
};
