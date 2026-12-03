import { describe, it, expect } from 'vitest';
import { formatInputDesc, formatOutputDesc, type FormatIoContext } from '../formatters';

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

describe('enriched FormatIoContext & protocol polish', () => {
  const ctx: FormatIoContext = {
    decklinkLabels: {
      'DeckLink Duo (1)': 'DeckLink Duo (1) [Card #1]',
      'decklink duo (1)': 'DeckLink Duo (1) [Card #1]',
      '81:3d45bb70:00000000': 'DeckLink Duo (1) [Card #2]',
    },
    alsaCaptureLabels: {
      'hw:2,0,1': 'ASI5640 - Asihpi PCM (Subdevice #1)',
      'hw:3,1,0': 'ALSA Loopback - Capture Subdevice 0 (hw:3,1,0)',
      'hw:loopback,1,0': 'ALSA Loopback - Capture Subdevice 0 (hw:3,1,0)',
    },
    alsaPlaybackLabels: {
      'hw:2,0,0': 'ASI5640 - Asihpi PCM (Subdevice #0)',
    },
    v4l2Labels: {
      '/dev/video0': 'Magewell Pro Capture SDI',
    },
    serviceNamesById: {
      '42': 'Kiosk Browser Desktop',
      '7': 'Studio Audio Hub',
    },
  };

  it('formats NDI input name and output path/name instead of falling back to default', () => {
    expect(formatInputDesc({ type: 'ndi', name: 'ENCODER0126B (vMix - Output 1)' })).toBe(
      'NDI(ENCODER0126B (vMix - Output 1))'
    );
    expect(formatInputDesc({ type: 'ndi' })).toBe('NDI(unconfigured)');
    expect(formatOutputDesc({ type: 'ndi', path: 'PGM-MAIN' })).toBe('NDI(PGM-MAIN)');
    expect(formatOutputDesc({ type: 'ndi', name: 'LegacyNDI' })).toBe('NDI(LegacyNDI)');
  });

  it('disambiguates DeckLink Card #1 and Card #2 symmetrically via live context', () => {
    expect(
      formatOutputDesc({ type: 'decklink', device: 'DeckLink Duo (1)' }, ctx)
    ).toBe('DECKLINK(DeckLink Duo (1) [Card #1])');
    expect(
      formatOutputDesc({ type: 'decklink', device: '81:3d45bb70:00000000' }, ctx)
    ).toBe('DECKLINK(DeckLink Duo (1) [Card #2])');
    expect(
      formatInputDesc({ type: 'decklink', device: 'DeckLink Duo (1)', device_label: 'Custom Label' })
    ).toBe('DECKLINK(Custom Label)');
  });

  it('formats ALSA inputs/outputs with cleaned human labels and normalized Loopback aliases', () => {
    expect(formatInputDesc({ type: 'alsa', device: 'hw:2,0,1' }, ctx)).toBe(
      'ALSA(ASI5640 - Asihpi PCM (Subdevice #1))'
    );
    expect(formatInputDesc({ type: 'alsa', device: 'hw:Loopback,1,0' }, ctx)).toBe(
      'ALSA(Loopback - Capture Subdevice 0)'
    );
    expect(formatOutputDesc({ type: 'alsa', device: 'plughw:2,0,0' }, ctx)).toBe(
      'ALSA(ASI5640 - Asihpi PCM (Subdevice #0))'
    );
    expect(
      formatInputDesc({ type: 'alsa', device: 'hw:2,0,1', device_label: 'ALSA Custom Card (hw:2,0,1)' })
    ).toBe('ALSA(Custom Card)');
  });

  it('formats SRT modes, MediaMTX paths, and strips credentials safely', () => {
    expect(
      formatOutputDesc({
        type: 'srt',
        host: '127.0.0.1',
        port: '8890',
        mode: 'caller',
        mediamtx_mode: true,
        path_id: 'live/tac12',
      })
    ).toBe('SRT(127.0.0.1:8890/live/tac12)');

    expect(
      formatInputDesc({
        type: 'srt',
        host: '0.0.0.0',
        port: '9000',
        mode: 'listener',
      })
    ).toBe('SRT(listen :9000)');

    expect(
      formatInputDesc({
        type: 'srt',
        host: '10.0.0.5',
        port: '9001',
        mode: 'caller',
      })
    ).toBe('SRT(caller 10.0.0.5:9001)');

    expect(
      formatInputDesc({
        type: 'srt',
        url: 'srt://srt.example.com:8890?mode=caller&passphrase=secret123&streamid=#!::r=studio/feed1,m=request,u=alice,p=hunter2',
      })
    ).toBe('SRT(srt.example.com:8890/studio/feed1)');
  });

  it('formats V4L2, Desktop, Lavfi, UDP/RTP listener, RTP_MPEGTS, RTSP/RTMP/WHIP and PipeWire hub cleanly', () => {
    expect(formatInputDesc({ type: 'v4l2', device: '/dev/video0', size: '1920x1080' }, ctx)).toBe(
      'V4L2(Magewell Pro Capture SDI · /dev/video0 · 1920x1080)'
    );
    expect(
      formatInputDesc(
        { type: 'desktop', provider_service_id: 42, display_num: '99', video_size: '1920x1080', framerate: '30' },
        ctx
      )
    ).toBe('DESKTOP(Kiosk Browser Desktop · :99 · 1920x1080@30)');
    expect(formatInputDesc({ type: 'lavfi_video', pattern: 'smptehdbars', size: '1280x720', rate: '50' })).toBe(
      'LAVFI_VIDEO(smptehdbars · 1280x720@50fps)'
    );
    expect(formatInputDesc({ type: 'lavfi_audio', pattern: 'sine', frequency: '1000' })).toBe(
      'LAVFI_AUDIO(sine · 1000Hz)'
    );
    expect(formatInputDesc({ type: 'lavfi', path: 'testsrc=duration=10' })).toBe('LAVFI(testsrc=duration=10)');

    expect(formatInputDesc({ type: 'udp', host: '0.0.0.0', port: '5000' })).toBe('UDP(listen :5000)');
    expect(formatOutputDesc({ type: 'rtp_mpegts', host: '239.10.0.1', port: '5004', service_name: 'TV1' })).toBe(
      'RTP_MPEGTS(239.10.0.1:5004 · TV1)'
    );
    expect(formatOutputDesc({ type: 'rtsp', host: '127.0.0.1', port: '8554', path_id: 'cam1', rtsp_transport: 'udp' })).toBe(
      'RTSP(rtsp://127.0.0.1:8554/cam1 · udp)'
    );
    expect(formatOutputDesc({ type: 'rtmp', host: 'live.local', port: '1935', path_id: 'ingest' })).toBe(
      'RTMP(rtmp://live.local:1935/ingest)'
    );
    expect(formatOutputDesc({ type: 'whip', host: 'mtx.local', port: '8889', path_id: 'room1' })).toBe(
      'WHIP(http://mtx.local:8889/room1/whip)'
    );
    expect(formatInputDesc({ type: 'pipewire', provider_service_id: 7, sink_id: 'mix_bus' }, ctx)).toBe(
      'PIPEWIRE(Studio Audio Hub / mix_bus)'
    );
  });
});
