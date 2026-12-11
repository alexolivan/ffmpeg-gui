import React, { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  formatSnoozeRemaining,
  getServiceNotificationMuteState,
  SNOOZE_PRESETS,
  type NotificationMuteMode,
  type ServiceNotificationMuteState,
} from '../../utils/notificationMuteHelpers';

const BellSvg: React.FC<{ muted: boolean; size?: number }> = ({ muted, size = 16 }) =>
  muted ? (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M8.7 3A6 6 0 0 1 18 8a21.3 21.3 0 0 0 .6 5" />
      <path d="M17 17H3s3-2 3-9a4.67 4.67 0 0 1 .3-1.7" />
      <path d="M10.3 21a1.94 1.94 0 0 0 3.4 0" />
      <line x1="2" y1="2" x2="22" y2="22" />
    </svg>
  ) : (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9" />
      <path d="M10.3 21a1.94 1.94 0 0 0 3.4 0" />
    </svg>
  );

export const ServiceNotificationMuteBadge: React.FC<{ service: any }> = ({ service }) => {
  const { t } = useTranslation();
  const state = getServiceNotificationMuteState(service);
  if (!state.active) return null;

  const isIndefinite = state.mode === 'indefinite';
  const remaining = formatSnoozeRemaining(state.remaining_seconds);
  const label = isIndefinite
    ? t('services.notificationMute.badgeMuted', 'EMAIL MUTED')
    : t('services.notificationMute.badgeSnoozed', 'SNOOZE {{remaining}}', { remaining });

  const tooltip = isIndefinite
    ? t(
        'services.notificationMute.tooltipMuted',
        'Email alerts are muted indefinitely for this service. Watchdog, logs, and metrics remain active.'
      )
    : t(
        'services.notificationMute.tooltipSnoozed',
        'Email alerts are snoozed ({{remaining}} remaining). Watchdog, logs, and metrics remain active.',
        { remaining }
      );

  return (
    <span
      className="text-[9px] bg-amber-500/15 text-amber-500 border border-amber-500/35 px-2 py-0.5 rounded font-bold flex items-center gap-1"
      title={tooltip}
    >
      🔕 {label}
    </span>
  );
};

interface ServiceNotificationMuteButtonProps {
  service: any;
  canOperate: boolean;
  API?: string;
}

export const ServiceNotificationMuteButton: React.FC<ServiceNotificationMuteButtonProps> = ({
  service,
  canOperate,
  API = '',
}) => {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [optimisticState, setOptimisticState] = useState<ServiceNotificationMuteState | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);

  const serverState = getServiceNotificationMuteState(service);
  const activeState = optimisticState ?? serverState;

  useEffect(() => {
    if (
      optimisticState &&
      serverState.active === optimisticState.active &&
      serverState.mode === optimisticState.mode
    ) {
      setOptimisticState(null);
    }
  }, [optimisticState, serverState.active, serverState.mode]);

  useEffect(() => {
    if (!open) return;
    const handleOutside = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', handleOutside);
    document.addEventListener('keydown', handleEsc);
    return () => {
      document.removeEventListener('mousedown', handleOutside);
      document.removeEventListener('keydown', handleEsc);
    };
  }, [open]);

  if (!canOperate || !service?.id) return null;

  const applyMute = async (mode: NotificationMuteMode, durationMinutes?: number) => {
    setSaving(true);
    setErrorMsg(null);
    try {
      const res = await fetch(`${API}/processes/${service.id}/notification-mute`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          mode,
          ...(durationMinutes !== undefined ? { duration_minutes: durationMinutes } : {}),
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setErrorMsg(data.detail || t('services.notificationMute.updateError', 'Failed to update alert mute state.'));
        return;
      }
      if (data.notification_mute) {
        setOptimisticState(data.notification_mute);
      }
      setOpen(false);
    } catch {
      setErrorMsg(t('common.networkError', 'Network error'));
    } finally {
      setSaving(false);
    }
  };

  const buttonTooltip = activeState.active
    ? activeState.mode === 'indefinite'
      ? t('services.notificationMute.buttonTitleMuted', 'Email notifications muted — click to manage')
      : t('services.notificationMute.buttonTitleSnoozed', 'Email notifications snoozed ({{remaining}}) — click to manage', {
          remaining: formatSnoozeRemaining(activeState.remaining_seconds),
        })
    : t('services.notificationMute.buttonTitle', 'Mute / snooze email notifications for this service');

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        disabled={saving}
        onClick={() => {
          setErrorMsg(null);
          setOpen((prev) => !prev);
        }}
        className={`w-9 h-9 rounded-xl flex items-center justify-center border transition-all hover:scale-105 disabled:opacity-50 cursor-pointer ${
          activeState.active
            ? 'bg-amber-500/20 hover:bg-amber-500/30 border-amber-500/40 text-amber-500'
            : 'bg-white/5 hover:bg-white/10 border-white/10 text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
        }`}
        title={buttonTooltip}
        aria-label={buttonTooltip}
      >
        <BellSvg muted={activeState.active} size={16} />
      </button>

      {open && (
        <div
          className="absolute right-0 bottom-11 z-50 w-64 rounded-xl border border-[var(--glass-border)] bg-[var(--bg-card)] shadow-2xl p-3 space-y-2 backdrop-blur-xl"
          role="dialog"
          aria-label={t('services.notificationMute.menuTitle', 'Email Notifications')}
        >
          <div className="flex items-center justify-between gap-2 border-b border-[var(--glass-border)] pb-2">
            <span className="text-[11px] font-bold uppercase tracking-wider text-[var(--text-primary)]">
              {t('services.notificationMute.menuTitle', 'Email Notifications')}
            </span>
            <span
              className={`text-[10px] font-semibold px-1.5 py-0.5 rounded ${
                activeState.active
                  ? 'bg-amber-500/15 text-amber-500'
                  : 'bg-brand-lime/15 text-brand-lime'
              }`}
            >
              {activeState.active
                ? activeState.mode === 'indefinite'
                  ? t('services.notificationMute.statusMuted', 'Muted')
                  : formatSnoozeRemaining(activeState.remaining_seconds)
                : t('services.notificationMute.statusActive', 'Active')}
            </span>
          </div>

          <div className="grid grid-cols-3 gap-1.5">
            {SNOOZE_PRESETS.map((preset) => (
              <button
                key={preset.minutes}
                type="button"
                disabled={saving}
                onClick={() => applyMute('until', preset.minutes)}
                className="px-2 py-1.5 rounded-lg text-[11px] font-semibold bg-[var(--input-bg)] hover:bg-amber-500/15 hover:text-amber-500 border border-[var(--glass-border)] text-[var(--text-primary)] transition-colors cursor-pointer disabled:opacity-50"
              >
                {t(`services.notificationMute.${preset.key}`, preset.defaultLabel)}
              </button>
            ))}
          </div>

          <button
            type="button"
            disabled={saving}
            onClick={() => applyMute('indefinite')}
            className={`w-full px-2.5 py-1.5 rounded-lg text-xs font-semibold border transition-colors cursor-pointer disabled:opacity-50 text-left ${
              activeState.active && activeState.mode === 'indefinite'
                ? 'bg-amber-500/20 border-amber-500/40 text-amber-500'
                : 'bg-[var(--input-bg)] hover:bg-amber-500/15 border-[var(--glass-border)] text-[var(--text-primary)] hover:text-amber-500'
            }`}
          >
            🔕 {t('services.notificationMute.muteIndefinite', 'Mute indefinitely')}
          </button>

          {activeState.active && (
            <button
              type="button"
              disabled={saving}
              onClick={() => applyMute('none')}
              className="w-full px-2.5 py-1.5 rounded-lg text-xs font-semibold bg-brand-lime/15 hover:bg-brand-lime/25 border border-brand-lime/35 text-brand-lime transition-colors cursor-pointer disabled:opacity-50 text-left"
            >
              🔔 {t('services.notificationMute.resumeAlerts', 'Resume email alerts')}
            </button>
          )}

          {errorMsg && (
            <p className="text-[11px] text-red-500 bg-red-500/10 border border-red-500/30 rounded-lg px-2 py-1">
              {errorMsg}
            </p>
          )}

          <p className="text-[10px] leading-snug text-[var(--text-secondary)]">
            {t(
              'services.notificationMute.watchdogNote',
              'Watchdog monitoring, logs, and metrics keep running while email alerts are silenced.'
            )}
          </p>
        </div>
      )}
    </div>
  );
};
