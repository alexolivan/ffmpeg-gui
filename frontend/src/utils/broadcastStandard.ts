export type BroadcastStandard = '50hz' | '60hz';

export interface DecklinkFormatPreset {
  code: string;
  label: string;
  video_size: string;
  framerate: string;
}

export const DECKLINK_PRESETS_50HZ: DecklinkFormatPreset[] = [
  { code: 'Hi50', label: 'Hi50 — 1920x1080 50i (EBU / PAL HD)', video_size: '1920x1080', framerate: '25000/1000' },
  { code: 'Hp25', label: 'Hp25 — 1920x1080 25p', video_size: '1920x1080', framerate: '25000/1000' },
  { code: 'Hp50', label: 'Hp50 — 1920x1080 50p', video_size: '1920x1080', framerate: '50000/1000' },
  { code: 'hp50', label: 'hp50 — 1280x720 50p', video_size: '1280x720', framerate: '50000/1000' },
  { code: 'pal', label: 'pal — 720x576 50i (SD PAL)', video_size: '720x576', framerate: '25000/1000' },
  { code: '4k25', label: '4k25 — 3840x2160 25p (UHD 50 Hz)', video_size: '3840x2160', framerate: '25000/1000' },
  { code: '4k50', label: '4k50 — 3840x2160 50p (UHD 50 Hz)', video_size: '3840x2160', framerate: '50000/1000' },
];

export const DECKLINK_PRESETS_60HZ: DecklinkFormatPreset[] = [
  { code: 'Hi59', label: 'Hi59 — 1920x1080 59.94i (NTSC / SMPTE HD)', video_size: '1920x1080', framerate: '30000/1001' },
  { code: 'Hi60', label: 'Hi60 — 1920x1080 60i', video_size: '1920x1080', framerate: '30000/1000' },
  { code: 'Hp29', label: 'Hp29 — 1920x1080 29.97p', video_size: '1920x1080', framerate: '30000/1001' },
  { code: 'Hp30', label: 'Hp30 — 1920x1080 30p', video_size: '1920x1080', framerate: '30000/1000' },
  { code: 'Hp59', label: 'Hp59 — 1920x1080 59.94p', video_size: '1920x1080', framerate: '60000/1001' },
  { code: 'Hp60', label: 'Hp60 — 1920x1080 60p', video_size: '1920x1080', framerate: '60000/1000' },
  { code: 'hp59', label: 'hp59 — 1280x720 59.94p', video_size: '1280x720', framerate: '60000/1001' },
  { code: 'hp60', label: 'hp60 — 1280x720 60p', video_size: '1280x720', framerate: '60000/1000' },
  { code: 'ntsc', label: 'ntsc — 720x486 59.94i (SD NTSC)', video_size: '720x486', framerate: '30000/1001' },
  { code: '4k29', label: '4k29 — 3840x2160 29.97p (UHD 60 Hz)', video_size: '3840x2160', framerate: '30000/1001' },
  { code: '4k30', label: '4k30 — 3840x2160 30p (UHD 60 Hz)', video_size: '3840x2160', framerate: '30000/1000' },
  { code: '4k59', label: '4k59 — 3840x2160 59.94p (UHD 60 Hz)', video_size: '3840x2160', framerate: '60000/1001' },
  { code: '4k60', label: '4k60 — 3840x2160 60p (UHD 60 Hz)', video_size: '3840x2160', framerate: '60000/1000' },
];

const _PRESET_LOOKUP: Record<string, DecklinkFormatPreset> = Object.fromEntries(
  [...DECKLINK_PRESETS_50HZ, ...DECKLINK_PRESETS_60HZ].map((p) => [p.code, p])
);

const _50HZ_CODES = new Set(DECKLINK_PRESETS_50HZ.map((p) => p.code.toLowerCase()).concat(['palp', '2k25']));
const _60HZ_CODES = new Set(
  DECKLINK_PRESETS_60HZ.map((p) => p.code.toLowerCase()).concat(['ntsp', 'nt23', '23ps', 'hp23'])
);

/** Normalize any stored broadcast_standard value into '50hz' or '60hz'. */
export function normalizeBroadcastStandard(raw?: string | null): BroadcastStandard {
  return String(raw || '').trim().toLowerCase() === '60hz' ? '60hz' : '50hz';
}

/** Return the canonical default DeckLink format code for a broadcast standard. */
export function getRecommendedDecklinkFormat(standard: BroadcastStandard): string {
  return standard === '60hz' ? 'Hi59' : 'Hi50';
}

/** Return default integer FPS (25 or 30) matching the node broadcast standard. */
export function getDefaultFramerateForStandard(standard: BroadcastStandard): number {
  return standard === '60hz' ? 30 : 25;
}

/** Resolve default DeckLink format from system settings (preserving explicit '' Auto when chosen). */
export function resolveDefaultDecklinkFormat(settings?: any): string {
  const std = normalizeBroadcastStandard(settings?.broadcast_standard);
  if (settings && typeof settings.default_decklink_format === 'string') {
    return settings.default_decklink_format.trim();
  }
  return getRecommendedDecklinkFormat(std);
}

/** Check whether a DeckLink FourCC/description belongs to the 50 Hz (25/50 fps) family. */
export function is50HzDecklinkFormat(code: string, description?: string): boolean {
  const c = String(code || '').trim().toLowerCase();
  if (_50HZ_CODES.has(c)) return true;
  const d = String(description || '').toLowerCase();
  return /\b(25|50)\s*(fps|i|p)\b/.test(d) || /@\s*(25|50)\b/.test(d);
}

/** Check whether a DeckLink FourCC/description belongs to the 60 Hz (29.97/30/59.94/60 fps) family. */
export function is60HzDecklinkFormat(code: string, description?: string): boolean {
  const c = String(code || '').trim().toLowerCase();
  if (_60HZ_CODES.has(c)) return true;
  const d = String(description || '').toLowerCase();
  return /\b(29\.97|30|59\.94|60)\s*(fps|i|p)\b/.test(d) || /@\s*(29\.97|30|59\.94|60)\b/.test(d);
}

/**
 * Order DeckLink format options so formats matching the node's broadcast_standard appear first,
 * remaining formats appear next, and Auto / Default (SDK) ALWAYS appears strictly LAST.
 */
export function orderDecklinkFormatOptions(
  formats: Array<{ code: string; description: string }>,
  standard: BroadcastStandard,
  autoLabel: string
): Array<{ value: string; label: string }> {
  const preferred: Array<{ value: string; label: string }> = [];
  const other: Array<{ value: string; label: string }> = [];

  for (const fmt of formats || []) {
    if (!fmt?.code) continue;
    const option = {
      value: fmt.code,
      label: fmt.description ? `${fmt.code} (${fmt.description})` : fmt.code,
    };
    const matchesStd =
      standard === '50hz'
        ? is50HzDecklinkFormat(fmt.code, fmt.description)
        : is60HzDecklinkFormat(fmt.code, fmt.description);
    if (matchesStd) {
      preferred.push(option);
    } else {
      other.push(option);
    }
  }

  return [...preferred, ...other, { value: '', label: autoLabel }];
}

/** Resolve video_size and framerate metadata for a known DeckLink FourCC code. */
export function getDecklinkOutputSpecForCode(code?: string | null): { video_size?: string; framerate?: string } {
  const raw = String(code || '').trim();
  if (!raw) return {};
  const exact = _PRESET_LOOKUP[raw];
  if (exact) {
    return { video_size: exact.video_size, framerate: exact.framerate };
  }
  const lower = raw.toLowerCase();
  const ci = Object.values(_PRESET_LOOKUP).find((p) => p.code.toLowerCase() === lower);
  return ci ? { video_size: ci.video_size, framerate: ci.framerate } : {};
}

/** Return Virtual Desktop framerate selector options ordered by node broadcast standard. */
export function getDesktopFramerateOptions(
  standard: BroadcastStandard
): Array<{ value: number; is50Hz: boolean }> {
  return standard === '60hz'
    ? [
        { value: 30, is50Hz: false },
        { value: 60, is50Hz: false },
        { value: 25, is50Hz: true },
        { value: 50, is50Hz: true },
      ]
    : [
        { value: 25, is50Hz: true },
        { value: 50, is50Hz: true },
        { value: 30, is50Hz: false },
        { value: 60, is50Hz: false },
      ];
}
