import { describe, it, expect, vi } from 'vitest';
import type { TFunction } from 'i18next';
import {
  extractPhysicalDeviceBindings,
  evaluateDecklinkSdkCompatibility,
  evaluatePhysicalDeviceUsage,
  findAlsaDeviceCapability,
  formatDecklinkDeviceLabel,
  formatPhysicalDeviceOptionSuffix,
  normalizeAlsaDeviceId,
  pickFirstAvailableAlsaDevice,
  resolveDecklinkOptionValue,
  summarizeAlsaCardAvailability,
  type AlsaCardLike,
  type AlsaDeviceCapability,
  type DecklinkDeviceCapability,
  type ProcessOrTaskLike,
} from '../physicalDeviceUsage';
import {
  detectFallbackSelfCollision,
  evaluateZmqFallbackEligibility,
  isZmqFallbackActive,
} from '../zmqFallback';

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

  it('normalizes ALSA hardware strings and skips non-exclusive defaults', () => {
    expect(normalizeAlsaDeviceId('hw:0,0')).toBe('hw:0,0,0');
    expect(normalizeAlsaDeviceId('plughw:0,0')).toBe('hw:0,0,0');
    expect(normalizeAlsaDeviceId('hw:Loopback,1,0')).toBe('hw:loopback,1,0');
    expect(normalizeAlsaDeviceId('hw:Loopback,1,0', { loopback: 3 })).toBe('hw:3,1,0');
    expect(normalizeAlsaDeviceId('default')).toBe('');
    expect(normalizeAlsaDeviceId('sysdefault:CARD=PCH')).toBe('');
    expect(normalizeAlsaDeviceId('dmix:0,0')).toBe('');
    expect(normalizeAlsaDeviceId('dsnoop:0,0')).toBe('');
    expect(normalizeAlsaDeviceId('pipewire')).toBe('');
  });

  it('treats ALSA capture and playback as independent and detects same-direction, desktop loopback, and external busy locks', () => {
    const services: ProcessOrTaskLike[] = [
      {
        id: 1,
        name: 'Line-In Stream',
        status: 'running',
        input_config: { type: 'alsa', device: 'hw:0,0' },
        output_config: { type: 'alsa', device: 'hw:1,0,0' },
      },
      {
        id: 2,
        name: 'Kiosk Desktop 1',
        status: 'running',
        service_type: 'desktop',
        config: {
          desktop_config: { audio_backend: 'alsa_loopback', alsa_subdevice: 2 },
        },
      },
      {
        id: 3,
        name: 'Stopped Radio',
        status: 'stopped',
        input_config: { type: 'alsa', device: 'plughw:1,0' },
      },
    ];

    const bindings = extractPhysicalDeviceBindings(services, [], new Set());

    // Capture collision on hw:0,0 vs hw:0,0,0
    const capSame = evaluatePhysicalDeviceUsage(bindings, 'alsa', 'hw:0,0,0', 'input', 99, false);
    expect(capSame.severity).toBe('running_same');
    expect(capSame.activeSame[0].ownerName).toBe('Line-In Stream');
    expect(formatPhysicalDeviceOptionSuffix(capSame, mockT)).toContain('🔴');

    // Playback on hw:0,0 is allowed because Service 1 only uses capture
    const capOpposite = evaluatePhysicalDeviceUsage(bindings, 'alsa', 'hw:0,0', 'output', 99, false);
    expect(capOpposite.severity).toBe('available');

    // Playback collision via Desktop alsa_loopback on hw:3,0,2 (resolved alias hw:Loopback,0,2)
    const loopbackOutCap: AlsaDeviceCapability = {
      device: 'hw:3,0,2',
      card_index: 3,
      card_alsa_id: 'Loopback',
      device_index: 0,
      subdevice_index: 2,
      busy: true,
      owner_pid: 2222,
      owner_comm: 'firefox',
    };
    const desktopCollision = evaluatePhysicalDeviceUsage(
      bindings,
      'alsa',
      'hw:3,0,2',
      'output',
      99,
      false,
      loopbackOutCap
    );
    expect(desktopCollision.severity).toBe('running_same');
    expect(desktopCollision.activeSame[0].ownerName).toBe('Kiosk Desktop 1');

    // Capture on hw:Loopback,1,2 stays available
    const loopbackInFree = evaluatePhysicalDeviceUsage(
      bindings,
      'alsa',
      'hw:3,1,2',
      'input',
      99,
      false,
      { device: 'hw:3,1,2', card_index: 3, card_alsa_id: 'Loopback', device_index: 1, subdevice_index: 2 }
    );
    expect(loopbackInFree.severity).toBe('available');

    // External kernel busy triggers when unassigned or stopped, and includes process info
    const externalBusyEval = evaluatePhysicalDeviceUsage(
      bindings,
      'alsa',
      'hw:1,0',
      'input',
      99,
      false,
      { device: 'hw:1,0', card_index: 1, card_alsa_id: 'ASI5810', busy: true, owner_pid: 777, owner_comm: 'arecord' }
    );
    expect(externalBusyEval.severity).toBe('external_busy');
    expect(externalBusyEval.externalOwner).toEqual({ pid: 777, comm: 'arecord' });
    expect(formatPhysicalDeviceOptionSuffix(externalBusyEval, mockT)).toContain('arecord · PID 777');

    // Own running service suppresses false external_busy
    const ownRunningCap: AlsaDeviceCapability = {
      device: 'hw:0,0',
      card_index: 0,
      busy: true,
      owner_pid: 1111,
      owner_comm: 'ffmpeg',
    };
    const ownRunningEval = evaluatePhysicalDeviceUsage(bindings, 'alsa', 'hw:0,0', 'input', 1, false, ownRunningCap);
    expect(ownRunningEval.severity).toBe('own');

    // Stopped service assignment shows assigned_stopped when kernel is not busy
    const stoppedEval = evaluatePhysicalDeviceUsage(bindings, 'alsa', 'hw:1,0', 'input', 99, false);
    expect(stoppedEval.severity).toBe('assigned_stopped');
    expect(stoppedEval.stoppedMatches[0].ownerName).toBe('Stopped Radio');
  });

  it('summarizes ALSA card availability and picks the first free subdevice', () => {
    const services: ProcessOrTaskLike[] = [
      {
        id: 10,
        name: 'Capture 0',
        status: 'running',
        input_config: { type: 'alsa', device: 'hw:2,0,0' },
      },
      {
        id: 11,
        name: 'Capture 1 (standby)',
        status: 'stopped',
        input_config: { type: 'alsa', device: 'hw:2,0,1' },
      },
    ];
    const bindings = extractPhysicalDeviceBindings(services, [], new Set());

    const cards: AlsaCardLike[] = [
      {
        card_id: 2,
        card_alsa_id: 'ASI5810',
        card_name: 'AudioScience ASI5810',
        devices: [
          { device: 'hw:2,0,0', name: 'ASI5810 (Sub #0)', device_index: 0, subdevice_index: 0, busy: true },
          { device: 'hw:2,0,1', name: 'ASI5810 (Sub #1)', device_index: 0, subdevice_index: 1, busy: false },
          { device: 'hw:2,0,2', name: 'ASI5810 (Sub #2)', device_index: 0, subdevice_index: 2, busy: false },
        ],
      },
    ];

    const summary = summarizeAlsaCardAvailability(cards[0], bindings, 'input', 99, false);
    expect(summary).toEqual({ total: 3, available: 2, busy: 1 });

    // Skips busy (sub 0) and stopped-assigned (sub 1) and picks genuinely available sub 2
    expect(pickFirstAvailableAlsaDevice(cards[0].devices!, bindings, 'input', 99, false, cards[0])).toBe('hw:2,0,2');

    // Resolves textual card alias back to card device capability
    const cap = findAlsaDeviceCapability('hw:ASI5810,0,1', cards);
    expect(cap?.device).toBe('hw:2,0,1');
    expect(cap?.card_index).toBe(2);
  });

  it('tracks active ZMQ fallback devices as occupied with (Fallback) suffix and leaves disabled watchdog fallback inert', () => {
    const activeService: ProcessOrTaskLike = {
      id: 10,
      name: 'Live Studio 1',
      status: 'running',
      input_config: { input1: { type: 'decklink', device: 'DeckLink SDI 4K (1)' } },
      signal_watchdog: { enabled: true, black_enabled: true, reaction_mode: 'switch_to_fallback' },
      fallback_input: { input1: { type: 'v4l2', device: '/dev/video4' } },
    };
    const disabledService: ProcessOrTaskLike = {
      id: 11,
      name: 'Live Studio 2',
      status: 'running',
      input_config: { input1: { type: 'decklink', device: 'DeckLink SDI 4K (2)' } },
      signal_watchdog: { enabled: false, black_enabled: true, reaction_mode: 'switch_to_fallback' },
      fallback_input: { input1: { type: 'v4l2', device: '/dev/video6' } },
    };

    const bindings = extractPhysicalDeviceBindings([activeService, disabledService], [], new Set());
    const activeFbBinding = bindings.find(b => b.kind === 'v4l2' && b.normalizedDevice === '/dev/video4');
    expect(activeFbBinding).toBeDefined();
    expect(activeFbBinding?.isFallback).toBe(true);
    expect(bindings.some(b => b.normalizedDevice === '/dev/video6')).toBe(false);
    expect(isZmqFallbackActive(disabledService.signal_watchdog, disabledService.fallback_input)).toBe(false);
    expect(
      isZmqFallbackActive(
        { enabled: true, silence_enabled: false, black_enabled: false, freeze_enabled: false, reaction_mode: 'switch_to_fallback' },
        activeService.fallback_input
      )
    ).toBe(false);

    const evaluation = evaluatePhysicalDeviceUsage(bindings, 'v4l2', '/dev/video4', 'input', 99, false);
    const suffix = formatPhysicalDeviceOptionSuffix(evaluation, mockT);
    expect(suffix).toContain('Fallback');
  });

  it('evaluates ZMQ fallback eligibility rules (Caso 1 silent blocking/info, Caso 2 auto format, and self-collision)', () => {
    expect(
      detectFallbackSelfCollision(
        { input1: { type: 'decklink', device: 'DeckLink Quad (1)' } },
        { input1: { type: 'decklink', device: 'DeckLink Quad (1)' } }
      )
    ).toBe('decklink:decklink quad (1)');

    const autoFormatRes = evaluateZmqFallbackEligibility({
      input1: { type: 'decklink', device: 'DeckLink Quad (1)', format_code: 'unset' },
      output: { type: 'srt', url: 'srt://127.0.0.1:9000' },
      filters: {},
      hasVideo: true,
      hasAudio: true,
      videoCodecId: 'libx264',
      audioCodecId: 'aac',
      signalWatchdog: { enabled: true, black_enabled: true },
      fallbackInput: { input1: { type: 'file', path: '/media/loop.mp4' } },
      t: mockT,
    });
    expect(autoFormatRes.eligible).toBe(false);
    expect(autoFormatRes.reason).toContain('automatic detection');

    const silenceBlockedRes = evaluateZmqFallbackEligibility({
      input1: { type: 'decklink', device: 'DeckLink Quad (1)', format_code: 'Hp25' },
      output: { type: 'srt', url: 'srt://127.0.0.1:9000' },
      filters: {},
      hasVideo: true,
      hasAudio: true,
      videoCodecId: 'libx264',
      audioCodecId: 'aac',
      signalWatchdog: { enabled: true, silence_enabled: true, black_enabled: true },
      fallbackInput: { input1: { type: 'file', path: '/media/still.png' } },
      t: mockT,
    });
    expect(silenceBlockedRes.eligible).toBe(true);
    expect(silenceBlockedRes.silentStatus).toBe('blocked_by_silence');

    const infoMutedRes = evaluateZmqFallbackEligibility({
      input1: { type: 'decklink', device: 'DeckLink Quad (1)', format_code: 'Hp25' },
      output: { type: 'srt', url: 'srt://127.0.0.1:9000' },
      filters: {},
      hasVideo: true,
      hasAudio: true,
      videoCodecId: 'libx264',
      audioCodecId: 'aac',
      signalWatchdog: { enabled: true, silence_enabled: false, black_enabled: true },
      fallbackInput: { input1: { type: 'file', path: '/media/still.png' } },
      t: mockT,
    });
    expect(infoMutedRes.eligible).toBe(true);
    expect(infoMutedRes.silentStatus).toBe('info_muted');
  });
});
