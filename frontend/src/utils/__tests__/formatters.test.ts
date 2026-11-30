import { describe, it, expect } from 'vitest';
import { formatInputDesc, formatOutputDesc } from '../formatters';

describe('formatInputDesc', () => {
  it('prefers relative_path for managed file inputs without exposing host absolute paths', () => {
    expect(
      formatInputDesc({
        has_video: true,
        has_audio: true,
        input1: {
          type: 'file',
          media_source_mode: 'managed',
          media_asset_id: 12,
          storage_id: 2,
          relative_path: 'intros/loop_hero.mp4',
          path: '/mnt/media/intros/loop_hero.mp4',
        },
      })
    ).toBe('FILE(intros/loop_hero.mp4)');
  });

  it('falls back to manual path and handles dual inputs cleanly', () => {
    expect(
      formatInputDesc({
        use_secondary_input: true,
        input1: { type: 'file', media_source_mode: 'manual', path: '/srv/raw/video.ts' },
        input2: { type: 'http_audio', host: 'radio.local', port: '8000', icecast_mount: '/stream.mp3' },
      })
    ).toBe('FILE(/srv/raw/video.ts) + HTTP_AUDIO(http://radio.local:8000/stream.mp3)');
  });

  it('formats pipewire, alsa, rtp and sanitizes URL credentials', () => {
    expect(formatInputDesc({ type: 'pipewire', sink_id: 'mix_bus' })).toBe('PIPEWIRE(mix_bus)');
    expect(formatInputDesc({ type: 'alsa', device: 'hw:Loopback,0,0' })).toBe('ALSA(hw:Loopback,0,0)');
    expect(formatInputDesc({ type: 'rtp', host: '239.0.0.1', port: 5004 })).toBe('RTP(239.0.0.1:5004)');
    expect(formatInputDesc({ type: 'rtsp', url: 'rtsp://admin:secret@cam.local/live' })).toBe(
      'RTSP(rtsp://cam.local/live)'
    );
  });
});

describe('formatOutputDesc', () => {
  it('formats managed service file output cleanly without falling back to no path', () => {
    expect(
      formatOutputDesc({
        type: 'file',
        media_source_mode: 'managed',
        media_folder_id: 7,
        storage_id: 2,
        relative_path: 'recordings',
        filename_prefix: 'icecast_feed',
        container: 'mp3',
        path: '',
      })
    ).toBe('FILE(recordings/icecast_feed_*.mp3)');
  });

  it('formats managed task overwrite output and root folder outputs without duplicate extensions', () => {
    expect(
      formatOutputDesc({
        type: 'file',
        media_source_mode: 'managed',
        media_folder_id: 3,
        relative_path: '',
        filename_prefix: 'daily_clip.mp4',
        container: 'mp4',
        output_collision_mode: 'overwrite',
      })
    ).toBe('FILE(daily_clip.mp4)');

    expect(
      formatOutputDesc({
        type: 'file',
        media_source_mode: 'manual',
        storage_id: 1,
        relative_path: '_cloudhub/archive',
      })
    ).toBe('FILE(_cloudhub/archive)');

    expect(formatOutputDesc({ type: 'file' })).toBe('FILE(no path)');
  });

  it('formats modern hls, ndi, icecast, whip, pipewire, and alsa outputs', () => {
    expect(formatOutputDesc({ type: 'hls', hls_stream_name: 'main_program' })).toBe('HLS(main_program)');
    expect(formatOutputDesc({ type: 'ndi', name: 'StudioPGM' })).toBe('NDI(StudioPGM)');
    expect(formatOutputDesc({ type: 'icecast', host: 'ice.local', port: '8000', icecast_mount: 'live.ogg' })).toBe(
      'ICECAST(ice.local:8000/live.ogg)'
    );
    expect(formatOutputDesc({ type: 'whip', url: 'https://user:token@edge.local/whip/room1' })).toBe(
      'WHIP(https://edge.local/whip/room1)'
    );
    expect(formatOutputDesc({ type: 'pipewire', sink_id: 'master_bus' })).toBe('PIPEWIRE(master_bus)');
    expect(formatOutputDesc({ type: 'alsa', device: 'hw:1,0' })).toBe('ALSA(hw:1,0)');
  });
});
