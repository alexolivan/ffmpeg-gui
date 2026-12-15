import { describe, expect, it } from 'vitest';
import {
  collectAvailableIoTypes,
  computeCategoryCounts,
  DEFAULT_RESOURCE_FILTER_STATE,
  extractInputTypes,
  extractOutputType,
  filterServices,
  filterTasks,
  getServiceCategory,
  getTaskCategory,
  hasActiveResourceFilters,
} from './listFilters';

describe('listFilters', () => {
  const sampleServices = [
    {
      id: 1,
      name: 'Studio SDI Capture',
      alias: 'SDI1',
      service_type: 'ffmpeg_stream',
      input_config: {
        has_video: true,
        has_audio: true,
        use_secondary_input: false,
        input1: { type: 'decklink', device: 'DeckLink SDI (1)', format_code: 'Hi50' },
      },
      output_config: { type: 'srt', host: '198.51.100.50', port: 8890 },
    },
    {
      id: 2,
      name: 'Desktop Broadcast Mix',
      alias: 'DSKMIX',
      service_type: 'ffmpeg_stream',
      input_config: {
        has_video: true,
        has_audio: true,
        use_secondary_input: true,
        input1: { type: 'x11grab', display_num: '99' },
        input2: { type: 'pipewire_hub', sink_id: 'master_bus' },
      },
      output_config: { type: 'hls', path: '/var/hls/mix' },
    },
    {
      id: 3,
      name: 'Test Sine to Icecast',
      service_type: 'ffmpeg_stream',
      input_config: {
        use_secondary_input: false,
        input1: { type: 'lavfi_audio', pattern: 'sine=f=1000' },
      },
      output_config: { type: 'icecast', icecast_mount: '/live.mp3' },
    },
    {
      id: 4,
      name: 'Legacy Flat ALSA',
      service_type: 'ffmpeg_stream',
      input_config: { type: 'alsa', device: 'hw:2,0,0' },
      output_config: { type: 'udp', host: '239.0.0.1', port: 1234 },
    },
    {
      id: 8,
      name: 'Icecast2 Server Legacy',
      service_type: 'icecast_server',
      config: {},
    },
    {
      id: 11,
      name: 'Agenda Desktop',
      service_type: 'desktop',
      config: {},
    },
    {
      id: 14,
      name: 'Audio Hub',
      service_type: 'pipewire_hub',
      config: {},
    },
  ];

  const sampleTasks = [
    {
      id: 10,
      name: 'Daily Recording Cleanup',
      command: 'system://media_cleanup',
      schedule_type: 'recurring',
      schedule_cron: '0 3 * * *',
      input_config: { type: 'media_cleanup', storage_id: 2 },
      output_config: {},
    },
    {
      id: 11,
      name: 'Nightly Forge Rebuild',
      command: 'system://forge_build',
      schedule_type: 'recurring',
      schedule_cron: '0 4 * * *',
      input_config: { type: 'forge_build', target_mode: 'all_pending' },
      output_config: {},
    },
    {
      id: 12,
      name: 'Rolling Service Restart',
      command: 'system://service_restart',
      schedule_type: 'manual',
      input_config: { type: 'service_restart', action: 'restart', service_ids: [1, 2] },
      output_config: {},
    },
    {
      id: 13,
      name: 'System Log Rotate',
      is_system: true,
      command: 'system://log_rotate',
      schedule_type: 'recurring',
      schedule_cron: '0 0 * * *',
      input_config: {},
      output_config: {},
    },
    {
      id: 14,
      name: 'RTMP Promo Ingest',
      alias: 'PROMO',
      schedule_type: 'one_shot',
      input_config: {
        use_secondary_input: false,
        input1: { type: 'rtmp', path: 'rtmp://10.0.0.5/live/promo' },
      },
      output_config: { type: 'file', path: '/media/promo.mp4' },
    },
  ];

  it('normalizes synonymous input and output types including secondary inputs and legacy shapes', () => {
    expect(extractInputTypes(sampleServices[1].input_config)).toEqual(['desktop', 'pipewire']);
    expect(extractInputTypes(sampleServices[2].input_config)).toEqual(['lavfi']);
    expect(extractInputTypes(sampleServices[3].input_config)).toEqual(['alsa']);
    expect(extractOutputType(sampleServices[0].output_config)).toBe('srt');
    expect(extractOutputType({ type: 'pipewire_hub' })).toBe('pipewire');
    expect(extractOutputType(null)).toBeNull();
  });

  it('computes category counts and dynamically collects I/O options across FFmpeg items only', () => {
    const svcCounts = computeCategoryCounts(sampleServices, getServiceCategory);
    expect(svcCounts).toEqual({
      ffmpeg_stream: 4,
      icecast_server: 1,
      desktop: 1,
      pipewire_hub: 1,
    });

    const ioOpts = collectAvailableIoTypes(
      sampleServices,
      (s) => getServiceCategory(s) === 'ffmpeg_stream'
    );
    expect(ioOpts.inputTypes).toEqual(['alsa', 'decklink', 'desktop', 'lavfi', 'pipewire']);
    expect(ioOpts.outputTypes).toEqual(['hls', 'icecast', 'srt', 'udp']);
  });

  it('filters services by search query (name, alias, ID, host, mount, device), category, and FFmpeg I/O', () => {
    expect(filterServices(sampleServices, DEFAULT_RESOURCE_FILTER_STATE)).toHaveLength(7);

    // Search by device / mount / alias / #id
    expect(filterServices(sampleServices, { ...DEFAULT_RESOURCE_FILTER_STATE, query: 'hw:2,0' }).map(s => s.id)).toEqual([4]);
    expect(filterServices(sampleServices, { ...DEFAULT_RESOURCE_FILTER_STATE, query: '/live.mp3' }).map(s => s.id)).toEqual([3]);
    expect(filterServices(sampleServices, { ...DEFAULT_RESOURCE_FILTER_STATE, query: 'dskmix' }).map(s => s.id)).toEqual([2]);
    expect(filterServices(sampleServices, { ...DEFAULT_RESOURCE_FILTER_STATE, query: '#11' }).map(s => s.id)).toEqual([11]);

    // Filter by category pill
    expect(filterServices(sampleServices, { ...DEFAULT_RESOURCE_FILTER_STATE, category: 'desktop' }).map(s => s.id)).toEqual([11]);

    // Filter by FFmpeg secondary input & output type
    expect(filterServices(sampleServices, { ...DEFAULT_RESOURCE_FILTER_STATE, inputType: 'pipewire' }).map(s => s.id)).toEqual([2]);
    expect(filterServices(sampleServices, { ...DEFAULT_RESOURCE_FILTER_STATE, outputType: 'srt' }).map(s => s.id)).toEqual([1]);

    // Combined filter mismatch returns empty
    expect(filterServices(sampleServices, { ...DEFAULT_RESOURCE_FILTER_STATE, category: 'icecast_server', outputType: 'srt' })).toEqual([]);
  });

  it('filters tasks by subtype category, schedule_type, FFmpeg I/O, and cron/alias query', () => {
    expect(sampleTasks.map(getTaskCategory)).toEqual([
      'media_cleanup',
      'forge_build',
      'service_restart',
      'system',
      'ffmpeg',
    ]);

    expect(filterTasks(sampleTasks, { ...DEFAULT_RESOURCE_FILTER_STATE, category: 'forge_build' }).map(t => t.id)).toEqual([11]);
    expect(filterTasks(sampleTasks, { ...DEFAULT_RESOURCE_FILTER_STATE, scheduleType: 'manual' }).map(t => t.id)).toEqual([12]);
    expect(filterTasks(sampleTasks, { ...DEFAULT_RESOURCE_FILTER_STATE, inputType: 'rtmp', outputType: 'file' }).map(t => t.id)).toEqual([14]);
    expect(filterTasks(sampleTasks, { ...DEFAULT_RESOURCE_FILTER_STATE, query: '0 4 * * *' }).map(t => t.id)).toEqual([11]);
    expect(filterTasks(sampleTasks, { ...DEFAULT_RESOURCE_FILTER_STATE, query: 'promo' }).map(t => t.id)).toEqual([14]);
  });

  it('detects active filter state correctly', () => {
    expect(hasActiveResourceFilters(DEFAULT_RESOURCE_FILTER_STATE)).toBe(false);
    expect(hasActiveResourceFilters({ ...DEFAULT_RESOURCE_FILTER_STATE, query: '   ' })).toBe(false);
    expect(hasActiveResourceFilters({ ...DEFAULT_RESOURCE_FILTER_STATE, query: 'sdi' })).toBe(true);
    expect(hasActiveResourceFilters({ ...DEFAULT_RESOURCE_FILTER_STATE, category: 'desktop' })).toBe(true);
    expect(hasActiveResourceFilters({ ...DEFAULT_RESOURCE_FILTER_STATE, scheduleType: 'recurring' })).toBe(true);
  });
});
