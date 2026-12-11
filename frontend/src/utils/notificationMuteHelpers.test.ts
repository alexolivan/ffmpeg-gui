import { describe, it, expect } from 'vitest';
import {
  formatSnoozeRemaining,
  getServiceNotificationMuteState,
} from './notificationMuteHelpers';

describe('notificationMuteHelpers', () => {
  it('resolves unmuted, indefinite, and timed snooze states accurately', () => {
    const now = Date.parse('2026-12-11T10:00:00Z');

    expect(getServiceNotificationMuteState({}, now)).toEqual({
      mode: 'none',
      until: null,
      active: false,
      remaining_seconds: null,
    });

    expect(
      getServiceNotificationMuteState(
        { config: { notification_mute_mode: 'indefinite' } },
        now
      )
    ).toEqual({
      mode: 'indefinite',
      until: null,
      active: true,
      remaining_seconds: null,
    });

    const activeSnooze = getServiceNotificationMuteState(
      {
        notification_mute: {
          mode: 'until',
          until: '2026-12-11T11:30:00Z',
        },
      },
      now
    );
    expect(activeSnooze.active).toBe(true);
    expect(activeSnooze.mode).toBe('until');
    expect(activeSnooze.remaining_seconds).toBe(5400);

    const expiredSnooze = getServiceNotificationMuteState(
      {
        notification_mute: {
          mode: 'until',
          until: '2026-12-11T09:55:00Z',
        },
      },
      now
    );
    expect(expiredSnooze.active).toBe(false);
    expect(expiredSnooze.mode).toBe('none');
  });

  it('formats snooze remaining durations cleanly', () => {
    expect(formatSnoozeRemaining(45)).toBe('1m');
    expect(formatSnoozeRemaining(2700)).toBe('45m');
    expect(formatSnoozeRemaining(3600)).toBe('1h');
    expect(formatSnoozeRemaining(5400)).toBe('1h 30m');
    expect(formatSnoozeRemaining(86400)).toBe('1d');
    expect(formatSnoozeRemaining(93600)).toBe('1d 2h');
  });
});
