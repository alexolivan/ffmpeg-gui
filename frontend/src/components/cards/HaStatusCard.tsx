import React from 'react';
import { useTranslation } from 'react-i18next';
import type { HaKernelAdvisor, HaTriggerStatus } from '../../utils/haHelpers';

interface HaStatusCardProps {
  triggers?: HaTriggerStatus[];
  haWeight?: number;
  kernelAdvisor?: HaKernelAdvisor | null;
}

export const HaStatusCard: React.FC<HaStatusCardProps> = ({
  triggers = [],
  haWeight,
  kernelAdvisor,
}) => {
  const { t } = useTranslation();

  if (!triggers || triggers.length === 0) {
    return null;
  }

  const activeCount = triggers.filter(
    (tr) => String(tr.last_state || 'standby').toLowerCase() === 'active'
  ).length;
  const anyFlapping = triggers.some((tr) => Boolean(tr.is_flapping));

  const summaryBadgeClass = anyFlapping
    ? 'bg-red-500/20 border-red-500/35 text-red-400 animate-pulse'
    : activeCount > 0
      ? 'bg-emerald-500/20 border-emerald-500/35 text-emerald-400'
      : 'bg-brand-blue/15 border-brand-blue/35 text-brand-blue';

  const summaryText = anyFlapping
    ? t('dashboard.haStatus.flapping', 'FLAPPING')
    : activeCount > 0
      ? t('dashboard.haStatus.activeSummary', `${activeCount}/${triggers.length} ACTIVE`, {
          active: activeCount,
          total: triggers.length,
        })
      : t('dashboard.haStatus.standbySummary', 'STANDBY');

  return (
    <div className="glass-card p-3.5 border-brand-blue/15 bg-brand-blue/5 space-y-2.5">
      <div className="flex items-center justify-between gap-2 border-b border-[var(--glass-border)] pb-1.5 mb-2">
        <h3 className="text-sm font-black uppercase text-[var(--text-primary)] tracking-wider">
          {t('dashboard.haStatus.title', 'HA STATUS')}
        </h3>
        <div className="flex items-center gap-1.5 shrink-0">
          {haWeight !== undefined && haWeight !== null && (
            <span className="text-[9px] font-mono font-bold px-2 py-0.5 rounded-full bg-[var(--input-bg)] border border-[var(--glass-border)] text-[var(--text-secondary)]">
              {t('dashboard.haStatus.weight', `Weight ${haWeight}`, { weight: haWeight })}
            </span>
          )}
          <span className={`text-[9px] font-mono font-bold px-2 py-0.5 rounded-full border ${summaryBadgeClass}`}>
            {summaryText}
          </span>
        </div>
      </div>

      <div className="space-y-1.5 max-h-56 overflow-y-auto pr-0.5">
        {triggers.map((tr) => {
          const runtime = String(tr.runtime_state || tr.last_state || 'standby').toLowerCase();
          const isActive = runtime === 'active';
          const isTransitioning = runtime === 'promoting' || runtime === 'demoting';
          const serviceCount = Array.isArray(tr.linked_services) ? tr.linked_services.length : 0;

          const dotClass = isActive
            ? 'bg-emerald-400 shadow-[0_0_6px_rgba(52,211,153,0.6)]'
            : isTransitioning
              ? 'bg-amber-400 animate-pulse'
              : 'bg-brand-blue';

          const statePillClass = isActive
            ? 'bg-emerald-500/15 border-emerald-500/35 text-emerald-400'
            : isTransitioning
              ? 'bg-amber-500/15 border-amber-500/35 text-amber-400'
              : 'bg-[var(--bg-card)] border-[var(--glass-border)] text-[var(--text-secondary)]';

          return (
            <div
              key={tr.key}
              className="py-1.5 px-2.5 bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg flex items-center justify-between gap-2.5 hover:border-brand-blue/40 transition-all"
            >
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-1.5 mb-0.5">
                  <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${dotClass}`} />
                  <span className="text-xs font-mono font-bold text-[var(--text-primary)] truncate" title={tr.key}>
                    {tr.key}
                  </span>
                  <span className="text-[10px] text-[var(--text-secondary)] truncate" title={tr.name}>
                    {tr.name}
                  </span>
                </div>
                <div className="flex items-center gap-2 text-[10px] text-[var(--text-secondary)] font-mono truncate">
                  <span>
                    {tr.trigger_type === 'ip_presence'
                      ? `${tr.target_ip || '—'}${tr.interface_name ? ` (${tr.interface_name})` : ''}`
                      : t('dashboard.haStatus.externalSignal', 'external_signal')}
                  </span>
                  <span>
                    · {serviceCount} {t('dashboard.haStatus.servicesBound', 'services')}
                  </span>
                </div>
              </div>

              <div className="flex items-center gap-1.5 shrink-0">
                {tr.is_flapping && (
                  <span className="text-[9px] font-mono font-bold px-1.5 py-0.5 rounded bg-red-500/20 border border-red-500/35 text-red-400">
                    {t('dashboard.haStatus.flapping', 'FLAPPING')}
                  </span>
                )}
                <span className={`text-[10px] font-mono font-bold px-2 py-0.5 rounded border uppercase ${statePillClass}`}>
                  {runtime}
                </span>
              </div>
            </div>
          );
        })}
      </div>

      {kernelAdvisor?.level === 'warning' && (
        <div className="p-2 rounded-lg bg-amber-500/10 border border-amber-500/30 text-[10px] text-amber-400 font-mono">
          ⚠️ {t('dashboard.haStatus.kernelWarning', 'net.ipv4.ip_nonlocal_bind=0 with always_on VIP bind(s)')}
        </div>
      )}
    </div>
  );
};
