import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ClipboardIcon, CheckIcon, RefreshIcon } from '../../Icons';
import { copyToClipboard } from '../../../utils/clipboard';
import type { HaKernelAdvisor } from '../../../utils/haHelpers';

interface KernelAdvisorBannerProps {
  API: string;
  advisor?: HaKernelAdvisor | null;
}

export const KernelAdvisorBanner: React.FC<KernelAdvisorBannerProps> = ({ API, advisor: initialAdvisor }) => {
  const { t } = useTranslation();
  const [advisor, setAdvisor] = useState<HaKernelAdvisor | null>(initialAdvisor || null);
  const [loading, setLoading] = useState(false);
  const [copiedCmd, setCopiedCmd] = useState(false);
  const [copiedPersist, setCopiedPersist] = useState(false);

  const loadAdvisor = async () => {
    setLoading(true);
    try {
      const res = await fetch(`${API}/api/ha/kernel-advisor`);
      if (res.ok) {
        const data = await res.json();
        setAdvisor(data);
      }
    } catch {
      // Ignore network errors silently
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (initialAdvisor) {
      setAdvisor(initialAdvisor);
      return;
    }
    loadAdvisor();
  }, [API, initialAdvisor]);

  if (!advisor || advisor.level !== 'warning') return null;

  const handleCopy = async (text: string, type: 'cmd' | 'persist') => {
    const ok = await copyToClipboard(text);
    if (!ok) return;
    if (type === 'cmd') {
      setCopiedCmd(true);
      setTimeout(() => setCopiedCmd(false), 1800);
    } else {
      setCopiedPersist(true);
      setTimeout(() => setCopiedPersist(false), 1800);
    }
  };

  return (
    <div className="glass-card p-4 !rounded-2xl border border-amber-500/40 bg-amber-500/10 space-y-2">
      <div className="flex items-start justify-between gap-3">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <span className="text-amber-400 text-sm">⚠️</span>
            <h4 className="text-xs font-bold uppercase tracking-wider text-amber-400">
              {t('ha.kernelAdvisor.warningTitle', 'Kernel Advisor: net.ipv4.ip_nonlocal_bind = 0')}
            </h4>
          </div>
          <p className="text-[11px] text-[var(--text-primary)] leading-relaxed">
            {t(
              'ha.kernelAdvisor.warningDesc',
              'One or more always_on HA services explicitly bind to a VIP that may not exist on the STANDBY node. Enable ip_nonlocal_bind in the Linux kernel so services can bind cleanly before failover.'
            )}
          </p>
        </div>
        <button
          type="button"
          onClick={loadAdvisor}
          disabled={loading}
          className="px-2 py-1 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] text-[10px] font-bold flex items-center gap-1 cursor-pointer"
          title={t('common.refresh', 'Refresh')}
        >
          <RefreshIcon size={12} className={loading ? 'animate-spin' : ''} />
        </button>
      </div>

      {advisor.always_on_vip_services?.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {advisor.always_on_vip_services.map((svc) => (
            <span
              key={svc.id}
              className="px-2 py-0.5 rounded bg-[var(--input-bg)] border border-[var(--glass-border)] text-[10px] font-mono text-[var(--text-primary)]"
            >
              {svc.name} ({svc.ips.join(', ')})
            </span>
          ))}
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 gap-2 pt-1">
        <div className="flex items-center justify-between gap-2 bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5">
          <code className="text-[10px] font-mono text-amber-400 truncate">{advisor.remediation_command}</code>
          <button
            type="button"
            onClick={() => handleCopy(advisor.remediation_command, 'cmd')}
            className="shrink-0 p-1 rounded hover:bg-[var(--glass-border)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
            title={t('common.copy', 'Copy')}
          >
            {copiedCmd ? <CheckIcon size={13} className="text-brand-lime" /> : <ClipboardIcon size={13} />}
          </button>
        </div>

        <div className="flex items-center justify-between gap-2 bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5">
          <code className="text-[10px] font-mono text-[var(--text-secondary)] truncate">{advisor.persistent_hint}</code>
          <button
            type="button"
            onClick={() => handleCopy(advisor.persistent_hint, 'persist')}
            className="shrink-0 p-1 rounded hover:bg-[var(--glass-border)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
            title={t('ha.kernelAdvisor.copyPersistent', 'Copy persistent sysctl command')}
          >
            {copiedPersist ? <CheckIcon size={13} className="text-brand-lime" /> : <ClipboardIcon size={13} />}
          </button>
        </div>
      </div>
    </div>
  );
};
