import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { CheckIcon, RefreshIcon, ShieldIcon } from '../Icons';
import {
  formatApiErrorDetail,
  formatLockRemainingSeconds,
  type HaActiveLockInfo,
} from '../../utils/haHelpers';

export interface HaLockChangeState {
  lockToken: string | null;
  readOnly: boolean;
  degradedMode: boolean;
  zeroPeerBypass: boolean;
}

interface HaEditLockBannerProps {
  API: string;
  service: {
    id: number;
    name?: string;
    ha_enabled?: boolean;
    ha_uuid?: string | null;
    ha_revision?: number | null;
  };
  onLockChange: (state: HaLockChangeState) => void;
  onDetachLocal: () => Promise<void>;
  markReleased?: boolean;
}

export const HaEditLockBanner: React.FC<HaEditLockBannerProps> = ({
  API,
  service,
  onLockChange,
  onDetachLocal,
  markReleased = false,
}) => {
  const { t } = useTranslation();
  const [status, setStatus] = useState<'acquiring' | 'acquired' | 'locked' | 'error'>('acquiring');
  const [lockInfo, setLockInfo] = useState<HaActiveLockInfo | null>(null);
  const [remainingSec, setRemainingSec] = useState<number>(300);
  const [degradedMode, setDegradedMode] = useState<boolean>(false);
  const [zeroPeerBypass, setZeroPeerBypass] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [detaching, setDetaching] = useState<boolean>(false);

  const lockTokenRef = useRef<string | null>(null);
  const releasedRef = useRef<boolean>(false);

  useEffect(() => {
    if (markReleased) {
      releasedRef.current = true;
    }
  }, [markReleased]);

  const acquireLock = useCallback(async () => {
    if (!service?.id || !service?.ha_enabled) return;
    setStatus('acquiring');
    setErrorMsg(null);
    releasedRef.current = false;
    try {
      const res = await fetch(`${API}/api/ha/services/${service.id}/lock/acquire`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ allow_degraded: true }),
      });
      const body = await res.json().catch(() => ({}));
      if (res.ok && body?.granted) {
        const tok = body?.lock?.lock_token || null;
        const deg = Boolean(body?.degraded_mode);
        const zpb = Boolean(body?.zero_peer_bypass);
        lockTokenRef.current = tok;
        setLockInfo(body.lock || null);
        setRemainingSec(Number(body?.lock?.remaining_seconds ?? 300));
        setDegradedMode(deg);
        setZeroPeerBypass(zpb);
        setStatus('acquired');
        onLockChange({ lockToken: tok, readOnly: false, degradedMode: deg, zeroPeerBypass: zpb });
      } else {
        const detail = body?.detail || body || {};
        lockTokenRef.current = null;
        setLockInfo(detail?.lock || null);
        setRemainingSec(Number(detail?.lock?.remaining_seconds ?? 0));
        setDegradedMode(false);
        setZeroPeerBypass(false);
        setErrorMsg(formatApiErrorDetail(detail, t('ha.lock.lockedFallback', 'Locked by another operator')));
        setStatus(res.status === 423 ? 'locked' : 'error');
        onLockChange({ lockToken: null, readOnly: true, degradedMode: false, zeroPeerBypass: false });
      }
    } catch (err: any) {
      lockTokenRef.current = null;
      setErrorMsg(err?.message || t('ha.lock.networkError', 'Network error acquiring HA edit lock'));
      setStatus('error');
      onLockChange({ lockToken: null, readOnly: true, degradedMode: false, zeroPeerBypass: false });
    }
  }, [API, service?.id, service?.ha_enabled, onLockChange, t]);

  useEffect(() => {
    if (!service?.ha_enabled) {
      onLockChange({ lockToken: null, readOnly: false, degradedMode: false, zeroPeerBypass: true });
      return;
    }
    acquireLock();

    return () => {
      const tok = lockTokenRef.current;
      if (tok && !releasedRef.current) {
        releasedRef.current = true;
        fetch(`${API}/api/ha/services/${service.id}/lock/release`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ lock_token: tok }),
        }).catch(() => {});
      }
      lockTokenRef.current = null;
    };
  }, [API, service?.id, service?.ha_enabled, acquireLock, onLockChange]);

  // 60s heartbeat renewal while holding the lock
  useEffect(() => {
    if (status !== 'acquired' || !lockTokenRef.current) return;
    const heartbeat = window.setInterval(async () => {
      const tok = lockTokenRef.current;
      if (!tok || releasedRef.current) return;
      try {
        const res = await fetch(`${API}/api/ha/services/${service.id}/lock/renew`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ lock_token: tok }),
        });
        const body = await res.json().catch(() => ({}));
        if (res.ok && body?.granted) {
          setRemainingSec(Number(body?.lock?.remaining_seconds ?? 300));
        } else {
          setStatus('locked');
          onLockChange({ lockToken: null, readOnly: true, degradedMode: false, zeroPeerBypass: false });
        }
      } catch {
        // transient network hiccup; countdown continues
      }
    }, 60000);

    const ticker = window.setInterval(() => {
      setRemainingSec((prev) => Math.max(0, prev - 1));
    }, 1000);

    return () => {
      window.clearInterval(heartbeat);
      window.clearInterval(ticker);
    };
  }, [API, service?.id, status, onLockChange]);

  if (!service?.ha_enabled) return null;

  const handleDetachClick = async () => {
    const confirmed = window.confirm(
      t(
        'ha.lock.detachConfirm',
        'Detach this service from HA replication on this node only? Peers will keep their replicated HA service intact.'
      )
    );
    if (!confirmed) return;
    setDetaching(true);
    try {
      releasedRef.current = true;
      await onDetachLocal();
    } finally {
      setDetaching(false);
    }
  };

  if (status === 'acquiring') {
    return (
      <div className="mb-3 px-3 py-2 rounded-xl border border-[var(--glass-border)] bg-[var(--input-bg)] flex items-center gap-2 text-xs text-[var(--text-secondary)]">
        <RefreshIcon size={14} className="animate-spin text-brand-orange" />
        <span>{t('ha.lock.acquiring', 'Acquiring cluster edit lock...')}</span>
      </div>
    );
  }

  if (status === 'locked' || status === 'error') {
    return (
      <div className="mb-3 p-3 rounded-xl border border-red-500/40 bg-red-500/10 flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex items-start gap-2 text-[var(--text-primary)]">
          <ShieldIcon size={16} className="text-red-400 flex-shrink-0 mt-0.5" />
          <div>
            <div className="font-bold text-red-400">
              {status === 'locked' && lockInfo
                ? t('ha.lock.heldByOther', 'Read-only: locked by {{actor}} on {{node}} ({{remaining}} left)', {
                    actor: lockInfo.holder_actor,
                    node: lockInfo.holder_node_name,
                    remaining: formatLockRemainingSeconds(remainingSec),
                  })
                : t('ha.lock.cannotEdit', 'Read-only: cluster consensus unavailable')}
            </div>
            {errorMsg && <div className="text-[11px] text-[var(--text-secondary)] mt-0.5">{errorMsg}</div>}
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={acquireLock}
            className="px-2.5 py-1 rounded-lg border border-[var(--glass-border)] bg-[var(--bg-card)] text-[var(--text-primary)] hover:border-brand-orange/40 font-semibold text-[11px] cursor-pointer"
          >
            {t('ha.lock.retryBtn', 'Retry Lock')}
          </button>
          <button
            type="button"
            disabled={detaching}
            onClick={handleDetachClick}
            className="px-2.5 py-1 rounded-lg border border-amber-500/40 bg-amber-500/15 text-amber-400 hover:bg-amber-500/25 font-semibold text-[11px] cursor-pointer disabled:opacity-50"
          >
            {detaching ? t('common.saving', 'Saving...') : t('ha.lock.detachLocalBtn', 'Detach Local HA')}
          </button>
        </div>
      </div>
    );
  }

  if (degradedMode) {
    return (
      <div className="mb-3 px-3 py-2 rounded-xl border border-amber-500/40 bg-amber-500/10 flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex items-center gap-2 text-[var(--text-primary)]">
          <ShieldIcon size={15} className="text-amber-400 flex-shrink-0" />
          <span>
            <strong className="text-amber-400">{t('ha.lock.degradedTitle', 'Degraded Lock Mode')}:</strong>{' '}
            {t(
              'ha.lock.degradedDesc',
              'Peer unreachable — editing allowed with catch-up sync upon reconnect ({{remaining}} TTL).',
              { remaining: formatLockRemainingSeconds(remainingSec) }
            )}
          </span>
        </div>
        <span className="font-mono text-[11px] text-amber-400">
          v{service.ha_revision || 1}
        </span>
      </div>
    );
  }

  return (
    <div className="mb-3 px-3 py-1.5 rounded-xl border border-emerald-500/30 bg-emerald-500/10 flex flex-wrap items-center justify-between gap-2 text-xs">
      <div className="flex items-center gap-2 text-[var(--text-primary)]">
        <CheckIcon size={14} className="text-emerald-400 flex-shrink-0" />
        <span>
          {zeroPeerBypass
            ? t('ha.lock.acquiredStandalone', 'HA edit lock active (standalone 0-peer mode · v{{rev}})', {
                rev: service.ha_revision || 1,
              })
            : t('ha.lock.acquiredCluster', 'Cluster edit lock acquired (v{{rev}} · {{remaining}} TTL)', {
                rev: service.ha_revision || 1,
                remaining: formatLockRemainingSeconds(remainingSec),
              })}
        </span>
      </div>
      <span className="font-mono text-[10px] uppercase tracking-wider text-emerald-400">
        {t('ha.lock.lockBadge', 'LOCKED FOR EDIT')}
      </span>
    </div>
  );
};
