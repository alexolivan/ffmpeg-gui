import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { summarizeElectionQuorum, type HaKernelAdvisor, type HaParityResponse, type HaTriggerStatus } from '../../utils/haHelpers';

interface HaStatusCardProps {
  triggers?: HaTriggerStatus[];
  haWeight?: number;
  kernelAdvisor?: HaKernelAdvisor | null;
  API?: string;
}

export const HaStatusCard: React.FC<HaStatusCardProps> = ({
  triggers = [],
  haWeight,
  kernelAdvisor,
  API = '',
}) => {
  const { t } = useTranslation();
  const [parity, setParity] = useState<HaParityResponse | null>(null);

  useEffect(() => {
    if (!triggers || triggers.length === 0) return;
    let active = true;
    const fetchParity = async () => {
      try {
        const res = await fetch(`${API}/api/ha/parity`);
        if (res.ok && active) {
          const data = await res.json();
          setParity(data);
        }
      } catch {
        // Silent fallback on monitor poll
      }
    };
    fetchParity();
    const timer = setInterval(fetchParity, 30000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [API, triggers.length]);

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
                  {(() => {
                    if (tr.trigger_type === 'ip_presence') {
                      return <span>{tr.target_ip || '—'}{tr.interface_name ? ` (${tr.interface_name})` : ''}</span>;
                    }
                    if (tr.trigger_type !== 'cluster_election') {
                      return <span>{t('dashboard.haStatus.externalSignal', 'external_signal')}</span>;
                    }
                    const q = summarizeElectionQuorum(tr);
                    if (q.blockedReason) {
                      return (
                        <span className="text-amber-400 truncate" title={q.blockedReason}>
                          {t('dashboard.haStatus.notReadyCompact', 'Not ready ({{online}}/{{total}})', {
                            online: q.onlineVoters,
                            total: q.votersTotal,
                          })}
                        </span>
                      );
                    }
                    if (q.isActive) {
                      return (
                        <span className="truncate">
                          {t('dashboard.haStatus.votesCompact', '{{votes}}/{{total}} votes (min {{min}})', {
                            votes: q.votesGranted,
                            total: q.votersTotal,
                            min: q.quorumRequired,
                          })}
                        </span>
                      );
                    }
                    if (q.hasLeader) {
                      return (
                        <span className="truncate" title={q.leaderLabel}>
                          {t('dashboard.haStatus.onlineCompact', '{{online}}/{{total}} online', {
                            online: q.onlineVoters,
                            total: q.votersTotal,
                          })}
                          {q.leaderLabel ? ` · ${q.leaderLabel}` : ''}
                        </span>
                      );
                    }
                    return (
                      <span className="text-amber-400 truncate">
                        {t('dashboard.haStatus.noQuorumCompact', 'No quorum ({{online}}/{{total}}, min {{min}})', {
                          online: q.onlineVoters,
                          total: q.votersTotal,
                          min: q.quorumRequired,
                        })}
                      </span>
                    );
                  })()}
                  <span className="shrink-0">
                    · {serviceCount} {t('dashboard.haStatus.servicesBound', 'services')}
                  </span>
                </div>
              </div>

              <div className="flex items-center gap-1.5 shrink-0">
                {tr.trigger_type === 'cluster_election' && tr.election?.quorum_warning && (
                  <span
                    className="text-[9px] font-mono font-bold px-1.5 py-0.5 rounded bg-amber-500/15 border border-amber-500/35 text-amber-400"
                    title={
                      tr.election.quorum_warning === 'EVEN_QUORUM_NO_FAULT_TOLERANCE'
                        ? t(
                            'ha.election.evenQuorumHint',
                            'Even voter count provides zero fault tolerance; add a 3rd member or ffmpeg-gui-quorator witness.'
                          )
                        : t(
                            'ha.election.soloNodeHint',
                            'Single voter node configured; add peers for distributed quorum.'
                          )
                    }
                  >
                    ⚠️ {t('dashboard.haStatus.quorumWarn', 'QUORUM')}
                  </span>
                )}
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

      {parity && Array.isArray(parity.warnings) && parity.warnings.length > 0 && (
        <div className="space-y-1 pt-1 border-t border-[var(--glass-border)]">
          <div className="text-[10px] font-bold uppercase tracking-wider text-amber-400">
            {t('dashboard.haStatus.parityWarningsTitle', 'Cluster Parity Alerts')} ({parity.warnings.length})
          </div>
          {parity.warnings.slice(0, 4).map((w, idx) => {
            const isErr = String(w.severity || '').toLowerCase() === 'error';
            return (
              <div
                key={`${w.code}-${idx}`}
                className={`px-2 py-1 rounded border text-[10px] font-mono ${
                  isErr
                    ? 'bg-red-500/10 border-red-500/30 text-red-400'
                    : 'bg-amber-500/10 border-amber-500/30 text-amber-400'
                }`}
              >
                <span className="font-bold mr-1">[{w.code}]</span>
                <span>{w.message}</span>
              </div>
            );
          })}
          {parity.warnings.length > 4 && (
            <div className="text-[10px] font-mono text-[var(--text-secondary)]">
              +{parity.warnings.length - 4} {t('dashboard.haStatus.moreWarnings', 'more parity alerts')}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
