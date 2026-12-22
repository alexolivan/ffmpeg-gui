import { describe, it, expect } from 'vitest';
import {
  hasConfigurableProfiles,
  hasLegacyConfigurableDuplex,
  hasConfigurablePortOptions,
} from '../decklinkCapabilities';

describe('decklinkCapabilities', () => {
  it('hides duplex selector on Intensity Pro even with legacy supports_full_duplex=true', () => {
    const intensityPro = {
      video_input_connections: 58,
      num_sub_devices: 1,
      available_profiles: [],
      supports_full_duplex: true,
    };

    expect(hasConfigurableProfiles(intensityPro)).toBe(false);
    expect(hasLegacyConfigurableDuplex(intensityPro)).toBe(false);
    expect(hasConfigurablePortOptions(intensityPro)).toBe(true);
  });

  it('reports no configurable port options on DeckLink Mini Monitor', () => {
    const miniMonitor = {
      video_input_connections: 0,
      num_sub_devices: 1,
      available_profiles: [],
      supports_full_duplex: false,
    };

    expect(hasConfigurableProfiles(miniMonitor)).toBe(false);
    expect(hasLegacyConfigurableDuplex(miniMonitor)).toBe(false);
    expect(hasConfigurablePortOptions(miniMonitor)).toBe(false);
  });

  it('allows input connection config only on DeckLink Mini Recorder', () => {
    const miniRecorder = {
      video_input_connections: 3,
      num_sub_devices: 1,
      available_profiles: [],
      supports_full_duplex: false,
    };

    expect(hasConfigurableProfiles(miniRecorder)).toBe(false);
    expect(hasLegacyConfigurableDuplex(miniRecorder)).toBe(false);
    expect(hasConfigurablePortOptions(miniRecorder)).toBe(true);
  });

  it('uses profile selector on DeckLink Duo 2 with available_profiles', () => {
    const duo2WithProfiles = {
      video_input_connections: 1,
      num_sub_devices: 4,
      available_profiles: [{ profile_id: 1, code: '2dhd', duplex_mode: 'half', is_active: true }],
      supports_full_duplex: true,
    };

    expect(hasConfigurableProfiles(duo2WithProfiles)).toBe(true);
    expect(hasLegacyConfigurableDuplex(duo2WithProfiles)).toBe(false);
    expect(hasConfigurablePortOptions(duo2WithProfiles)).toBe(true);
  });

  it('falls back to legacy duplex selector on multi-subdevice Duo 2 without profiles', () => {
    const duo2Legacy = {
      video_input_connections: 1,
      num_sub_devices: 4,
      available_profiles: [],
      supports_full_duplex: true,
    };

    expect(hasConfigurableProfiles(duo2Legacy)).toBe(false);
    expect(hasLegacyConfigurableDuplex(duo2Legacy)).toBe(true);
    expect(hasConfigurablePortOptions(duo2Legacy)).toBe(true);
  });
});
