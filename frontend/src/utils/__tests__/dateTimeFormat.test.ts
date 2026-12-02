import { describe, expect, it } from 'vitest';
import {
  formatDateTime24h,
  formatTime24h,
  isValidLocalDatetimeInput,
  localDatetimeInputToUtcIso,
  parseUtcIso,
  utcIsoToLocalDatetimeInput,
} from '../dateTimeFormat';

describe('dateTimeFormat utilities', () => {
  it('parses naive UTC ISO strings and Z-suffixed strings identically as UTC', () => {
    const withZ = parseUtcIso('2026-11-30T03:05:00Z');
    const withoutZ = parseUtcIso('2026-11-30T03:05:00');
    const withSpace = parseUtcIso('2026-11-30 03:05:00');
    const withOffset = parseUtcIso('2026-11-30T05:05:00+02:00');

    expect(withZ).not.toBeNull();
    expect(withoutZ?.getTime()).toBe(withZ?.getTime());
    expect(withSpace?.getTime()).toBe(withZ?.getTime());
    expect(withOffset?.getTime()).toBe(withZ?.getTime());
    expect(parseUtcIso('')).toBeNull();
    expect(parseUtcIso('not-a-date')).toBeNull();
  });

  it('formats 24h datetimes without AM/PM and formats midnight as 00:xx', () => {
    // Construct local midnight & 14:07 and serialize via ISO
    const localMidnight = new Date(2026, 10, 30, 0, 5, 9, 0).toISOString();
    const formattedMidnight = formatDateTime24h(localMidnight, { includeSeconds: true });
    expect(formattedMidnight).toBe('30/11/2026 00:05:09');
    expect(formattedMidnight).not.toMatch(/AM|PM/i);

    const localAfternoon = new Date(2026, 10, 30, 14, 7, 0, 0).toISOString();
    expect(formatDateTime24h(localAfternoon)).toBe('30/11/2026 14:07');
    expect(formatTime24h(localAfternoon)).toBe('14:07');
    expect(formatTime24h(localMidnight, { includeSeconds: true })).toBe('00:05:09');
    expect(formatDateTime24h(null, { fallback: '—' })).toBe('—');
  });

  it('round-trips local YYYY-MM-DDTHH:mm through UTC ISO without drift', () => {
    const samples = [
      '2026-11-30T00:00',
      '2026-11-30T03:30',
      '2026-06-15T23:59',
      '2026-01-01T12:15',
    ];
    for (const localStr of samples) {
      const utcIso = localDatetimeInputToUtcIso(localStr);
      expect(utcIso).not.toBeNull();
      expect(utcIsoToLocalDatetimeInput(utcIso)).toBe(localStr);
      expect(utcIsoToLocalDatetimeInput(utcIso!.replace('Z', ''))).toBe(localStr);
    }
  });

  it('rejects 5-digit years, out-of-range years, and invalid calendar dates', () => {
    expect(isValidLocalDatetimeInput('20026-11-30T03:00')).toBe(false);
    expect(localDatetimeInputToUtcIso('20026-11-30T03:00')).toBeNull();
    expect(localDatetimeInputToUtcIso('2020-05-01T03:00')).toBeNull();
    expect(localDatetimeInputToUtcIso('2100-01-01T03:00')).toBeNull();
    expect(localDatetimeInputToUtcIso('2026-02-31T03:00')).toBeNull();
    expect(localDatetimeInputToUtcIso('2026-11-30T24:00')).toBeNull();
    expect(localDatetimeInputToUtcIso('2026-11-30T12:60')).toBeNull();
    expect(isValidLocalDatetimeInput('2026-11-30T04:15')).toBe(true);
  });

  it('appends short timezone abbreviation when includeTz is enabled', () => {
    const localMorning = new Date(2026, 11, 2, 8, 0, 0, 0).toISOString();
    const withTz = formatDateTime24h(localMorning, { includeSeconds: true, includeTz: true });
    expect(withTz.startsWith('02/12/2026 08:00:00 ')).toBe(true);
    expect(withTz.length).toBeGreaterThan('02/12/2026 08:00:00 '.length);
  });
});
