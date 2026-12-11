export type NotificationMuteMode = 'none' | 'indefinite' | 'until';

export interface ServiceNotificationMuteState {
  mode: NotificationMuteMode;
  until: string | null;
  active: boolean;
  remaining_seconds: number | null;
}

export const SNOOZE_PRESETS: ReadonlyArray<{ minutes: number; key: string; defaultLabel: string }> = [
  { minutes: 60, key: 'snooze1h', defaultLabel: 'Snooze 1h' },
  { minutes: 240, key: 'snooze4h', defaultLabel: 'Snooze 4h' },
  { minutes: 1440, key: 'snooze24h', defaultLabel: 'Snooze 24h' },
];

/**
 * Resolve normalized email notification mute/snooze state for a service object,
 * evaluating `until` expiry dynamically against `nowMs`.
 */
export function getServiceNotificationMuteState(
  service: any,
  nowMs: number = Date.now()
): ServiceNotificationMuteState {
  const payload = service?.notification_mute;
  const rawMode = String(
    payload?.mode ?? service?.config?.notification_mute_mode ?? 'none'
  )
    .trim()
    .toLowerCase();
  const rawUntil = payload?.until ?? service?.config?.notification_mute_until ?? null;

  if (rawMode === 'indefinite') {
    return {
      mode: 'indefinite',
      until: null,
      active: true,
      remaining_seconds: null,
    };
  }

  if (rawMode === 'until' && rawUntil) {
    const parsedMs = Date.parse(String(rawUntil));
    if (!Number.isNaN(parsedMs)) {
      const diffSec = Math.floor((parsedMs - nowMs) / 1000);
      if (diffSec > 0) {
        return {
          mode: 'until',
          until: new Date(parsedMs).toISOString(),
          active: true,
          remaining_seconds: diffSec,
        };
      }
      return {
        mode: 'none',
        until: null,
        active: false,
        remaining_seconds: 0,
      };
    }
  }

  return {
    mode: 'none',
    until: null,
    active: false,
    remaining_seconds: null,
  };
}

/**
 * Format remaining snooze seconds concisely (e.g. `45m`, `3h 20m`, `1d`).
 */
export function formatSnoozeRemaining(remainingSeconds: number | null | undefined): string {
  if (remainingSeconds === null || remainingSeconds === undefined || remainingSeconds <= 0) {
    return '0m';
  }
  const totalMinutes = Math.max(1, Math.ceil(remainingSeconds / 60));
  if (totalMinutes < 60) {
    return `${totalMinutes}m`;
  }
  const totalHours = Math.floor(totalMinutes / 60);
  const remMinutes = totalMinutes % 60;
  if (totalHours < 24) {
    return remMinutes > 0 ? `${totalHours}h ${remMinutes}m` : `${totalHours}h`;
  }
  const days = Math.floor(totalHours / 24);
  const remHours = totalHours % 24;
  return remHours > 0 ? `${days}d ${remHours}h` : `${days}d`;
}
