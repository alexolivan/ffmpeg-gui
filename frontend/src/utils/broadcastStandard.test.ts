import { describe, it, expect } from 'vitest';
import {
  getDecklinkOutputSpecForCode,
  getDefaultFramerateForStandard,
  getDesktopFramerateOptions,
  getRecommendedDecklinkFormat,
  normalizeBroadcastStandard,
  orderDecklinkFormatOptions,
  resolveDefaultDecklinkFormat,
} from './broadcastStandard';

describe('broadcastStandard', () => {
  it('normalizes broadcast standard with 50hz as default', () => {
    expect(normalizeBroadcastStandard(undefined)).toBe('50hz');
    expect(normalizeBroadcastStandard(null)).toBe('50hz');
    expect(normalizeBroadcastStandard('')).toBe('50hz');
    expect(normalizeBroadcastStandard('50hz')).toBe('50hz');
    expect(normalizeBroadcastStandard('60hz')).toBe('60hz');
    expect(normalizeBroadcastStandard(' 60Hz ')).toBe('60hz');
  });

  it('returns standard defaults for DeckLink format and framerate', () => {
    expect(getRecommendedDecklinkFormat('50hz')).toBe('Hi50');
    expect(getRecommendedDecklinkFormat('60hz')).toBe('Hi59');
    expect(getDefaultFramerateForStandard('50hz')).toBe(25);
    expect(getDefaultFramerateForStandard('60hz')).toBe(30);
  });

  it('resolves default DeckLink format while preserving explicit Auto ("")', () => {
    expect(resolveDefaultDecklinkFormat({ broadcast_standard: '50hz' })).toBe('Hi50');
    expect(resolveDefaultDecklinkFormat({ broadcast_standard: '60hz' })).toBe('Hi59');
    expect(resolveDefaultDecklinkFormat({ broadcast_standard: '50hz', default_decklink_format: 'Hp50' })).toBe('Hp50');
    expect(resolveDefaultDecklinkFormat({ broadcast_standard: '50hz', default_decklink_format: '' })).toBe('');
  });

  it('orders matching broadcast formats first and places Auto strictly last', () => {
    const sampleFormats = [
      { code: 'Hi59', description: '1920x1080 at 29.97 fps interlaced' },
      { code: 'Hi50', description: '1920x1080 at 25 fps interlaced' },
      { code: 'ntsc', description: '720x486 at 29.97 fps' },
      { code: 'Hp25', description: '1920x1080 at 25 fps' },
      { code: 'Hp30', description: '1920x1080 at 30 fps' },
      { code: 'pal', description: '720x576 at 25 fps' },
    ];

    const opts50 = orderDecklinkFormatOptions(sampleFormats, '50hz', 'Default / Auto (SDK)');
    expect(opts50.slice(0, 3).map((o) => o.value)).toEqual(['Hi50', 'Hp25', 'pal']);
    expect(opts50.slice(3, 6).map((o) => o.value)).toEqual(['Hi59', 'ntsc', 'Hp30']);
    expect(opts50[opts50.length - 1]).toEqual({ value: '', label: 'Default / Auto (SDK)' });

    const opts60 = orderDecklinkFormatOptions(sampleFormats, '60hz', 'Default / Auto (SDK)');
    expect(opts60.slice(0, 3).map((o) => o.value)).toEqual(['Hi59', 'ntsc', 'Hp30']);
    expect(opts60.slice(3, 6).map((o) => o.value)).toEqual(['Hi50', 'Hp25', 'pal']);
    expect(opts60[opts60.length - 1]).toEqual({ value: '', label: 'Default / Auto (SDK)' });
  });

  it('resolves DeckLink output video_size and framerate metadata cleanly', () => {
    expect(getDecklinkOutputSpecForCode('Hi50')).toEqual({ video_size: '1920x1080', framerate: '25000/1000' });
    expect(getDecklinkOutputSpecForCode('hi59')).toEqual({ video_size: '1920x1080', framerate: '30000/1001' });
    expect(getDecklinkOutputSpecForCode('4k50')).toEqual({ video_size: '3840x2160', framerate: '50000/1000' });
    expect(getDecklinkOutputSpecForCode('')).toEqual({});
    expect(getDecklinkOutputSpecForCode('unknown')).toEqual({});
  });

  it('orders Virtual Desktop framerates with 25/50 first for 50Hz and 30/60 first for 60Hz', () => {
    expect(getDesktopFramerateOptions('50hz').map((o) => o.value)).toEqual([25, 50, 30, 60]);
    expect(getDesktopFramerateOptions('60hz').map((o) => o.value)).toEqual([30, 60, 25, 50]);
  });
});
