import { describe, it, expect, vi } from 'vitest';
import type { TFunction } from 'i18next';
import {
  extractPhysicalDeviceBindings,
  evaluateDecklinkSdkCompatibility,
  evaluatePhysicalDeviceUsage,
  formatDecklinkDeviceLabel,
  formatPhysicalDeviceOptionSuffix,
  resolveDecklinkOptionValue,
  type DecklinkDeviceCapability,
  type ProcessOrTaskLike,
} from '../physicalDeviceUsage';

const mockT = ((key: string, defaultOrOpts?: string | Record<string, unknown>, opts?: Record<string, unknown>) => {
  const defaultVal = typeof defaultOrOpts === 'string' ? defaultOrOpts : key;
  const params = typeof defaultOrOpts === 'object' ? defaultOrOpts : opts;
  if (!params) return defaultVal;
  return Object.entries(params).reduce(
    (acc, [k, v]) => acc.replace(new RegExp(`\\{\\{${k}\\}\\}`, 'g'), String(v)),
    defaultVal
  );
}) as unknown as TFunction;

describe('physicalDeviceUsage helpers', () => {
  it('flags active DeckLink output collision as running_same while preserving non-blocking warning metadata', () => {
    const services: ProcessOrTaskLike[] = [
      {
        id: 1,
        name: 'PGM SDI Out 1',
        status: 'running',
        output_config: { type: 'decklink', device: 'DeckLink Duo (1)' },
      },
      {
        id: 2,
        name: 'PGM SDI Out 2',
        status: 'stopped',
        output_config: { type: 'decklink', device: 'DeckLink Duo (2)' },
      },
    ];

    const bindings = extractPhysicalDeviceBindings(services, [], new Set());
    const collision = evaluatePhysicalDeviceUsage(bindings, 'decklink', 'DeckLink Duo (1)', 'output', 2, false);
    expect(collision.severity).toBe('running_same');
    expect(collision.activeSame).toHaveLength(1);
    expect(collision.activeSame[0].ownerName).toBe('PGM SDI Out 1');

    const suffix = formatPhysicalDeviceOptionSuffix(collision, mockT);
    expect(suffix).toContain('🔴');
    expect(suffix).toContain('PGM SDI Out 1');

    const own = evaluatePhysicalDeviceUsage(bindings, 'decklink', 'DeckLink Duo (1)', 'output', 1, false);
    expect(own.severity).toBe('own');
    expect(formatPhysicalDeviceOptionSuffix(own, mockT)).toContain('🟢');
  });

  it('flags DeckLink opposite-direction active usage as running_opposite for half-duplex awareness', () => {
    const services: ProcessOrTaskLike[] = [
      {
        id: 10,
        alias: 'Studio Playout',
        status: 'running',
        output_config: { type: 'decklink', device: 'Intensity Pro' },
      },
    ];

    const bindings = extractPhysicalDeviceBindings(services, [], new Set());
    const evalInput = evaluatePhysicalDeviceUsage(bindings, 'decklink', 'Intensity Pro', 'input', 11, false);

    expect(evalInput.severity).toBe('running_opposite');
    expect(evalInput.activeOpposite[0].direction).toBe('output');
    expect(formatPhysicalDeviceOptionSuffix(evalInput, mockT)).toContain('🟠');
  });

  it('detects stopped services and scheduled tasks including V4L2 and nested inputs', () => {
    const services: ProcessOrTaskLike[] = [
      {
        id: 5,
        name: 'Webcam Standby',
        status: 'stopped',
        input_config: {
          input1: { type: 'v4l2', device: '/dev/video0' },
          input2: { type: 'alsa', device: 'hw:0,0' },
        },
      },
    ];
    const tasks: ProcessOrTaskLike[] = [
      {
        id: 8,
        name: 'Nightly SDI Capture',
        input_config: { type: 'decklink', device: 'DeckLink Duo (3)' },
      },
    ];

    const bindings = extractPhysicalDeviceBindings(services, tasks, new Set([8]));

    const v4l2Eval = evaluatePhysicalDeviceUsage(bindings, 'v4l2', '/dev/video0', 'input', 99, false);
    expect(v4l2Eval.severity).toBe('assigned_stopped');
    expect(v4l2Eval.stoppedMatches[0].ownerName).toBe('Webcam Standby');

    const activeTaskEval = evaluatePhysicalDeviceUsage(bindings, 'decklink', 'DeckLink Duo (3)', 'input', 99, false);
    expect(activeTaskEval.severity).toBe('running_same');
    expect(activeTaskEval.activeSame[0].ownerType).toBe('task');

    const freeEval = evaluatePhysicalDeviceUsage(bindings, 'v4l2', '/dev/video2', 'input', 99, false);
    expect(freeEval.severity).toBe('available');
    expect(vi.fn()).toBeDefined();
  });

  it('flags inactive sub-devices, unsupported directions, and suppresses false half-duplex conflict in full duplex mode', () => {
    const services: ProcessOrTaskLike[] = [
      {
        id: 21,
        name: 'Duo 1 Playout',
        status: 'running',
        output_config: { type: 'decklink', device: 'DeckLink Duo (1)' },
      },
    ];
    const bindings = extractPhysicalDeviceBindings(services, [], new Set());

    // 1. Inactive sub-device (e.g. Duo (3) in 1dfd profile)
    const inactiveEval = evaluatePhysicalDeviceUsage(
      bindings,
      'decklink',
      'DeckLink Duo (3)',
      'input',
      99,
      false,
      { is_inactive: true, duplex_mode: 'inactive', connector_mapping: 'Unmapped (paired with Ch #1)' }
    );
    expect(inactiveEval.severity).toBe('inactive');
    const inactiveSuffix = formatPhysicalDeviceOptionSuffix(inactiveEval, mockT, {
      is_inactive: true,
      connector_mapping: 'Unmapped (paired with Ch #1)',
    });
    expect(inactiveSuffix).toContain('⛔');
    expect(inactiveSuffix).toContain('Unmapped (paired with Ch #1)');

    // 2. Full duplex allows concurrent opposite direction without warning
    const fullDuplexInput = evaluatePhysicalDeviceUsage(
      bindings,
      'decklink',
      'DeckLink Duo (1)',
      'input',
      22,
      false,
      { duplex_mode: 'full', supports_capture: true, supports_playback: true, connector_mapping: 'SDI 1 + 3 (RX + TX)' }
    );
    expect(fullDuplexInput.severity).toBe('available');

    // 3. Half duplex still warns on opposite direction
    const halfDuplexInput = evaluatePhysicalDeviceUsage(
      bindings,
      'decklink',
      'DeckLink Duo (1)',
      'input',
      22,
      false,
      { duplex_mode: 'half', supports_capture: true, supports_playback: true }
    );
    expect(halfDuplexInput.severity).toBe('running_opposite');

    // 4. Unsupported direction (e.g. Mini Recorder selected as output)
    const unsupportedOut = evaluatePhysicalDeviceUsage(
      bindings,
      'decklink',
      'DeckLink Mini Recorder',
      'output',
      23,
      false,
      { supports_capture: true, supports_playback: false, duplex_mode: 'simplex' }
    );
    expect(unsupportedOut.severity).toBe('unsupported_direction');
    expect(formatPhysicalDeviceOptionSuffix(unsupportedOut, mockT)).toContain('⛔');
  });

  it('disambiguates identical DeckLink cards with human labels and resolves legacy names to Card #1', () => {
    const services: ProcessOrTaskLike[] = [
      {
        id: 1,
        name: 'Tac12',
        status: 'running',
        output_config: { type: 'decklink', device: 'DeckLink Duo (1)' },
      },
    ];
    const bindings = extractPhysicalDeviceBindings(services, [], new Set());

    const details: Record<string, DecklinkDeviceCapability> = {
      '81:696bd270:00000000': {
        display_name: 'DeckLink Duo (1)',
        device_handle: '81:696bd270:00000000',
        card_index: 1,
        is_duplicate_name: true,
        legacy_alias: 'DeckLink Duo (1)',
        duplex_mode: 'half',
      },
      '81:3d45bb70:00000000': {
        display_name: 'DeckLink Duo (1)',
        device_handle: '81:3d45bb70:00000000',
        card_index: 2,
        is_duplicate_name: true,
        legacy_alias: null,
        duplex_mode: 'full',
      },
    };

    // Human label never exposes 81:xxxxxxxx:00000000
    const lblCard1 = formatDecklinkDeviceLabel('81:696bd270:00000000', details['81:696bd270:00000000'], mockT);
    const lblCard2 = formatDecklinkDeviceLabel('81:3d45bb70:00000000', details['81:3d45bb70:00000000'], mockT);
    expect(lblCard1).toBe('DeckLink Duo (1) [Card #1]');
    expect(lblCard2).toBe('DeckLink Duo (1) [Card #2]');
    expect(lblCard2).not.toContain('3d45bb70');

    // Single card returns clean display name without [Card #N]
    expect(
      formatDecklinkDeviceLabel('Intensity Pro', { display_name: 'Intensity Pro', is_duplicate_name: false }, mockT)
    ).toBe('Intensity Pro');

    // Legacy stored name resolves cleanly to Card #1 handle
    const available = ['81:696bd270:00000000', '81:3d45bb70:00000000'];
    expect(resolveDecklinkOptionValue('DeckLink Duo (1)', available, details)).toBe('81:696bd270:00000000');
    expect(resolveDecklinkOptionValue('81:3d45bb70:00000000', available, details)).toBe('81:3d45bb70:00000000');

    // Collision stays isolated to Card #1 while Card #2 stays available
    const evalCard1 = evaluatePhysicalDeviceUsage(
      bindings,
      'decklink',
      '81:696bd270:00000000',
      'output',
      99,
      false,
      details['81:696bd270:00000000']
    );
    const evalCard2 = evaluatePhysicalDeviceUsage(
      bindings,
      'decklink',
      '81:3d45bb70:00000000',
      'output',
      99,
      false,
      details['81:3d45bb70:00000000']
    );
    expect(evalCard1.severity).toBe('running_same');
    expect(evalCard2.severity).toBe('available');
  });

  it('evaluates DeckLink SDK vs host driver major version compatibility generically', () => {
    expect(evaluateDecklinkSdkCompatibility('12.0', '16.0a1', true)).toEqual({
      status: 'mismatch',
      mismatch: true,
      buildSdkVersion: '12.0',
      hostDriverVersion: '16.0a1',
      buildMajor: 12,
      hostMajor: 16,
    });

    expect(evaluateDecklinkSdkCompatibility('16.0', '16.0.1-1', true)).toEqual({
      status: 'compatible',
      mismatch: false,
      buildSdkVersion: '16.0',
      hostDriverVersion: '16.0.1-1',
      buildMajor: 16,
      hostMajor: 16,
    });

    expect(evaluateDecklinkSdkCompatibility(null, '16.0a1', false)).toEqual({
      status: 'not_supported',
      mismatch: true,
      buildSdkVersion: '',
      hostDriverVersion: '16.0a1',
      buildMajor: null,
      hostMajor: 16,
    });

    expect(evaluateDecklinkSdkCompatibility('15.2', '16.0')?.mismatch).toBe(true);
    expect(evaluateDecklinkSdkCompatibility(null, '16.0', true)).toBeNull();
    expect(evaluateDecklinkSdkCompatibility('16.0', '')).toBeNull();
    expect(evaluateDecklinkSdkCompatibility('custom', '16.0')).toBeNull();
  });
});
