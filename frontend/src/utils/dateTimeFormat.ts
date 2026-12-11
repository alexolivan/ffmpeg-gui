export const MIN_SCHEDULE_YEAR = 2024;
export const MAX_SCHEDULE_YEAR = 2099;

const HAS_TIMEZONE_RE = /(?:Z|[+-]\d{2}:?\d{2})$/i;
const LOCAL_INPUT_RE = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/;

function pad2(n: number): string {
  return String(n).padStart(2, '0');
}

/**
 * Parse an ISO-8601 datetime string from the backend into a Date.
 * Backend naive UTC ISO timestamps (without trailing Z) are normalized as UTC.
 */
export function parseUtcIso(iso: string | null | undefined): Date | null {
  if (!iso || typeof iso !== 'string') return null;
  let raw = iso.trim().replace(' ', 'T');
  if (!raw) return null;
  if (!HAS_TIMEZONE_RE.test(raw)) {
    raw = `${raw}Z`;
  }
  const d = new Date(raw);
  return Number.isNaN(d.getTime()) ? null : d;
}

/**
 * Format a UTC ISO timestamp in strict 24-hour local time: DD/MM/YYYY HH:mm[:ss].
 */
export function formatDateTime24h(
  iso: string | null | undefined,
  options?: { includeSeconds?: boolean; includeTz?: boolean; fallback?: string }
): string {
  const fallback = options?.fallback ?? 'N/A';
  const d = parseUtcIso(iso);
  if (!d) return fallback;

  const day = pad2(d.getDate());
  const month = pad2(d.getMonth() + 1);
  const year = d.getFullYear();
  const hours = pad2(d.getHours());
  const minutes = pad2(d.getMinutes());
  const baseStr = options?.includeSeconds
    ? `${day}/${month}/${year} ${hours}:${minutes}:${pad2(d.getSeconds())}`
    : `${day}/${month}/${year} ${hours}:${minutes}`;

  if (options?.includeTz) {
    try {
      const tzPart = new Intl.DateTimeFormat('en-GB', { timeZoneName: 'short' })
        .formatToParts(d)
        .find((p) => p.type === 'timeZoneName')?.value;
      if (tzPart) {
        return `${baseStr} ${tzPart}`;
      }
    } catch {
      // Ignore Intl errors cleanly
    }
  }
  return baseStr;
}

/**
 * Format a UTC ISO timestamp as strict 24-hour local time-of-day: HH:mm[:ss].
 */
export function formatTime24h(
  iso: string | null | undefined,
  options?: { includeSeconds?: boolean; fallback?: string }
): string {
  const fallback = options?.fallback ?? 'N/A';
  const d = parseUtcIso(iso);
  if (!d) return fallback;

  const hours = pad2(d.getHours());
  const minutes = pad2(d.getMinutes());
  if (options?.includeSeconds) {
    const seconds = pad2(d.getSeconds());
    return `${hours}:${minutes}:${seconds}`;
  }
  return `${hours}:${minutes}`;
}

/**
 * Convert a UTC ISO timestamp into local "YYYY-MM-DDTHH:mm" parts for DateTime24hPicker.
 */
export function utcIsoToLocalDatetimeInput(iso: string | null | undefined): string {
  const d = parseUtcIso(iso);
  if (!d) return '';
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}T${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
}

/**
 * Validate a local "YYYY-MM-DDTHH:mm" value against year bounds (2024..2099) and calendar validity,
 * then convert to canonical UTC ISO string. Returns null if invalid.
 */
export function localDatetimeInputToUtcIso(localVal: string | null | undefined): string | null {
  if (!localVal || typeof localVal !== 'string') return null;
  const match = LOCAL_INPUT_RE.exec(localVal.trim());
  if (!match) return null;

  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const hour = Number(match[4]);
  const minute = Number(match[5]);

  if (
    year < MIN_SCHEDULE_YEAR ||
    year > MAX_SCHEDULE_YEAR ||
    month < 1 ||
    month > 12 ||
    day < 1 ||
    day > 31 ||
    hour < 0 ||
    hour > 23 ||
    minute < 0 ||
    minute > 59
  ) {
    return null;
  }

  const d = new Date(year, month - 1, day, hour, minute, 0, 0);
  if (
    Number.isNaN(d.getTime()) ||
    d.getFullYear() !== year ||
    d.getMonth() !== month - 1 ||
    d.getDate() !== day ||
    d.getHours() !== hour ||
    d.getMinutes() !== minute
  ) {
    return null;
  }
  return d.toISOString();
}

export function isValidLocalDatetimeInput(localVal: string | null | undefined): boolean {
  return localDatetimeInputToUtcIso(localVal) !== null;
}
