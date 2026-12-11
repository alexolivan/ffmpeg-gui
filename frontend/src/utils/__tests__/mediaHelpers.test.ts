import { describe, expect, it, vi } from 'vitest';
import {
  buildOutputPatternPreview,
  estimateCronIntervalSeconds,
  filterAssetsForPicker,
  formatAssetSpecs,
  formatBytes,
  formatDurationSec,
  formatWallclockBoundaryExamples,
  getDirectChildFolders,
  getParentFolder,
  isValidWallclockSegmentDuration,
  readMediaListPrefs,
  resolveNextSelectedFolderId,
  uploadFileChunked,
  writeMediaListPrefs,
  type MediaAssetItem,
  type MediaFolderItem,
} from '../mediaHelpers';

describe('mediaHelpers formatting', () => {
  it('formats byte sizes across B, KB, MB, GB cleanly', () => {
    expect(formatBytes(0)).toBe('0 B');
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(1536)).toBe('1.5 KB');
    expect(formatBytes(5 * 1024 * 1024)).toBe('5.0 MB');
    expect(formatBytes(2.5 * 1024 * 1024 * 1024)).toBe('2.5 GB');
  });

  it('formats durations as MM:SS or HH:MM:SS', () => {
    expect(formatDurationSec(null)).toBe('—');
    expect(formatDurationSec(0)).toBe('—');
    expect(formatDurationSec(65)).toBe('01:05');
    expect(formatDurationSec(3661)).toBe('01:01:01');
  });

  it('formats technical ffprobe specs summary cleanly', () => {
    expect(
      formatAssetSpecs({
        width: 1920,
        height: 1080,
        video_codec: 'h264',
        audio_codec: 'aac',
        fps: 25,
        duration_sec: 120,
        has_alpha: false,
      })
    ).toBe('1920×1080 · H264 · AAC · 25fps · 02:00');

    expect(
      formatAssetSpecs({
        width: 400,
        height: 120,
        video_codec: 'png',
        has_alpha: true,
      })
    ).toBe('400×120 · PNG · Alpha');
  });
});

describe('uploadFileChunked', () => {
  it('splits file into chunks, reports progress, and completes upload', async () => {
    const content = new Uint8Array(150 * 1024); // 150 KiB
    const file = new File([content], 'demo_video.mp4', { type: 'video/mp4' });

    const fetchMock = vi.fn(async (url: string) => {
      if (url.endsWith('/uploads/init')) {
        return new Response(
          JSON.stringify({ upload_id: 'up123', chunk_size_bytes: 64 * 1024 }),
          { status: 200 }
        );
      }
      if (url.includes('/uploads/up123/chunk')) {
        return new Response(JSON.stringify({ upload_id: 'up123' }), { status: 200 });
      }
      if (url.endsWith('/uploads/up123/complete')) {
        return new Response(
          JSON.stringify({ id: 42, filename: 'demo_video.mp4', status: 'ready' }),
          { status: 200 }
        );
      }
      return new Response('not found', { status: 404 });
    });

    const originalFetch = globalThis.fetch;
    globalThis.fetch = fetchMock as unknown as typeof fetch;
    const progressCalls: number[] = [];
    try {
      const asset = await uploadFileChunked({
        API: '',
        storageId: 1,
        folderId: 2,
        file,
        chunkSizeBytes: 64 * 1024,
        onProgress: (loaded) => progressCalls.push(loaded),
      });

      expect(asset.id).toBe(42);
      // 150 KiB / 64 KiB = 3 chunks (64 KiB, 64 KiB, 22 KiB)
      expect(progressCalls).toEqual([64 * 1024, 128 * 1024, 150 * 1024]);
      const chunkUrls = fetchMock.mock.calls
        .map((c) => c[0])
        .filter((u) => u.includes('/chunk?index='));
      expect(chunkUrls).toEqual([
        '/api/media/uploads/up123/chunk?index=0',
        '/api/media/uploads/up123/chunk?index=1',
        '/api/media/uploads/up123/chunk?index=2',
      ]);
    } finally {
      globalThis.fetch = originalFetch;
    }
  });
});

function makeFolder(overrides: Partial<MediaFolderItem> & { id: number; name: string }): MediaFolderItem {
  return {
    storage_id: 1,
    parent_id: null,
    relative_dir: overrides.name,
    is_system: false,
    is_owner_folder: false,
    owner_username: null,
    visibility: 'shared_write',
    created_by: 'admin',
    created_at: null,
    updated_at: null,
    asset_count: 0,
    permissions: {
      can_read: true,
      can_upload: true,
      can_manage: true,
      can_delete: true,
      can_set_visibility: true,
    },
    ...overrides,
  };
}

describe('resolveNextSelectedFolderId', () => {
  const rootOwner = makeFolder({ id: 1, name: 'Local / Owner', relative_dir: '', is_system: true });
  const rootCloud = makeFolder({ id: 2, name: 'Shared / CloudHub', relative_dir: '_cloudhub', is_system: true });
  const child = makeFolder({ id: 10, parent_id: 2, name: 'broadcast', relative_dir: '_cloudhub/broadcast' });
  const sibling = makeFolder({ id: 11, parent_id: 2, name: 'overlays', relative_dir: '_cloudhub/overlays' });

  it('falls back to parent_id when the currently selected folder is deleted', () => {
    const remaining = [rootOwner, rootCloud, sibling];
    expect(resolveNextSelectedFolderId(remaining, 10, { fallbackFolderId: child.parent_id })).toBe(2);
  });

  it('falls back to parent_id when an ancestor of a deleted subtree is deleted', () => {
    const remaining = [rootOwner, rootCloud];
    // Selected was grandchild 12 whose subtree under 10 (parent_id=2) was removed
    expect(resolveNextSelectedFolderId(remaining, 12, { fallbackFolderId: 2 })).toBe(2);
  });

  it('falls back to the first available folder if neither current nor fallback exists', () => {
    const remaining = [rootOwner, rootCloud];
    expect(resolveNextSelectedFolderId(remaining, 99, { fallbackFolderId: 88 })).toBe(1);
  });

  it('preserves currentFolderId when deleting an unrelated sibling folder', () => {
    const remaining = [rootOwner, rootCloud, child];
    expect(resolveNextSelectedFolderId(remaining, 10, { fallbackFolderId: sibling.parent_id })).toBe(10);
  });

  it('prefers preferredFolderId when creating a new folder', () => {
    const folders = [rootOwner, rootCloud, child];
    expect(resolveNextSelectedFolderId(folders, 2, { preferredFolderId: 10 })).toBe(10);
  });

  it('returns null when folder list is empty', () => {
    expect(resolveNextSelectedFolderId([], 10, { preferredFolderId: 2, fallbackFolderId: 1 })).toBeNull();
  });
});

function makeAsset(overrides: Partial<MediaAssetItem> & { id: number; media_kind: MediaAssetItem['media_kind'] }): MediaAssetItem {
  return {
    storage_id: 1,
    folder_id: 1,
    relative_path: 'clip.mp4',
    filename: 'clip.mp4',
    status: 'ready',
    origin: 'upload',
    size_bytes: 1024,
    mtime_ns: 0,
    mime_type: null,
    container_format: null,
    duration_sec: 10,
    width: null,
    height: null,
    fps: null,
    video_codec: null,
    audio_codec: null,
    audio_channels: null,
    sample_rate: null,
    bitrate_kbps: null,
    has_alpha: false,
    browser_playable: true,
    probe_error: null,
    source_service_id: null,
    source_task_id: null,
    created_by: 'admin',
    created_channel: 'local_gui',
    notes: null,
    used_by: [],
    created_at: null,
    updated_at: null,
    ...overrides,
  };
}

describe('Phase 2 picker & scheduling helpers', () => {
  it('filters assets appropriately by picker kindFilter', () => {
    const img = makeAsset({ id: 1, media_kind: 'image', filename: 'logo.png', has_alpha: true });
    const aud = makeAsset({ id: 2, media_kind: 'audio', filename: 'jingle.mp3', audio_codec: 'mp3' });
    const vidWithAudio = makeAsset({ id: 3, media_kind: 'video', filename: 'promo.mp4', video_codec: 'h264', audio_codec: 'aac' });
    const vidMute = makeAsset({ id: 4, media_kind: 'video', filename: 'silent.mp4', video_codec: 'h264', audio_codec: null });

    expect(filterAssetsForPicker([img, aud, vidWithAudio, vidMute], 'image').map((a) => a.id)).toEqual([1]);
    expect(filterAssetsForPicker([img, aud, vidWithAudio, vidMute], 'audio_compatible').map((a) => a.id)).toEqual([2, 3]);
    expect(filterAssetsForPicker([img, aud, vidWithAudio, vidMute], 'video_compatible').map((a) => a.id)).toEqual([3, 4]);
    expect(filterAssetsForPicker([img, aud, vidWithAudio, vidMute], 'any').map((a) => a.id)).toEqual([1, 2, 3, 4]);
  });

  it('estimates cron intervals cleanly for overlap warnings', () => {
    expect(estimateCronIntervalSeconds('* * * * *')).toBe(60);
    expect(estimateCronIntervalSeconds('*/5 * * * *')).toBe(300);
    expect(estimateCronIntervalSeconds('0,30 * * * *')).toBe(1800);
    expect(estimateCronIntervalSeconds('0 * * * *')).toBe(3600);
    expect(estimateCronIntervalSeconds('0 */4 * * *')).toBe(14400);
    expect(estimateCronIntervalSeconds('0 3 * * *')).toBe(86400);
    expect(estimateCronIntervalSeconds('invalid')).toBeNull();
  });

  it('builds live filename pattern previews for Service segments and Task collision modes', () => {
    expect(
      buildOutputPatternPreview({
        folderRelativeDir: '_cloudhub/rec',
        filenamePrefix: 'studio_a',
        container: 'mp4_frag',
        isTask: false,
      })
    ).toBe('_cloudhub/rec/studio_a_YYYY-MM-DD_HH-MM-SS.mp4');

    expect(
      buildOutputPatternPreview({
        folderRelativeDir: '_cloudhub/exports',
        filenamePrefix: 'report',
        container: 'mkv',
        isTask: true,
        collisionMode: 'overwrite',
      })
    ).toBe('_cloudhub/exports/report.mkv');

    expect(
      buildOutputPatternPreview({
        folderRelativeDir: '_cloudhub/exports',
        filenamePrefix: 'report',
        container: 'flac',
        isTask: true,
        collisionMode: 'timestamp',
      })
    ).toBe('_cloudhub/exports/report_YYYY-MM-DD_HH-MM-SS.flac');
  });
});

describe('Explorer hierarchy and persisted list preferences', () => {
  it('computes sorted direct child folders and parent folder cleanly', () => {
    const rootOwner = makeFolder({ id: 1, name: 'Local / Owner', relative_dir: '', is_system: true });
    const rootCloud = makeFolder({ id: 2, name: 'Shared / CloudHub', relative_dir: '_cloudhub', is_system: true });
    const subB = makeFolder({ id: 10, parent_id: 2, name: 'News', relative_dir: '_cloudhub/News' });
    const subA = makeFolder({ id: 11, parent_id: 2, name: 'Events', relative_dir: '_cloudhub/Events' });
    const nested = makeFolder({ id: 12, parent_id: 10, name: 'Daily', relative_dir: '_cloudhub/News/Daily' });
    const folders = [rootOwner, rootCloud, subB, subA, nested];

    const directChildren = getDirectChildFolders(folders, 2);
    expect(directChildren.map((f) => f.name)).toEqual(['Events', 'News']);
    expect(getParentFolder(folders, subB)?.id).toBe(2);
    expect(getParentFolder(folders, rootOwner)).toBeNull();
  });

  it('reads and persists media list preferences with safe defaults', () => {
    const store: Record<string, string> = {};
    vi.stubGlobal('window', {
      localStorage: {
        getItem: (k: string) => (k in store ? store[k] : null),
        setItem: (k: string, v: string) => {
          store[k] = v;
        },
      },
    });
    expect(readMediaListPrefs()).toEqual({ sortBy: 'name', sortDir: 'asc', pageSize: 15 });
    writeMediaListPrefs({ sortBy: 'size', sortDir: 'desc', pageSize: 25 });
    expect(readMediaListPrefs()).toEqual({ sortBy: 'size', sortDir: 'desc', pageSize: 25 });
    vi.unstubAllGlobals();
  });

  it('validates wallclock 1h divisors and previews boundary/TZ patterns cleanly', () => {
    expect(isValidWallclockSegmentDuration(300)).toBe(true);
    expect(isValidWallclockSegmentDuration(600)).toBe(true);
    expect(isValidWallclockSegmentDuration(900)).toBe(true);
    expect(isValidWallclockSegmentDuration(1800)).toBe(true);
    expect(isValidWallclockSegmentDuration(3600)).toBe(true);
    expect(isValidWallclockSegmentDuration(420)).toBe(false);
    expect(isValidWallclockSegmentDuration(7200)).toBe(false);

    expect(formatWallclockBoundaryExamples(3600)).toBe('00:00, 01:00…');
    expect(formatWallclockBoundaryExamples(1800)).toBe('00:00, 00:30, 01:00, 01:30…');
    expect(formatWallclockBoundaryExamples(420)).toBe('');

    expect(
      buildOutputPatternPreview({
        folderRelativeDir: '_cloudhub/rec',
        filenamePrefix: 'radio',
        container: 'mp3',
        isTask: false,
        alignToClock: true,
      })
    ).toBe('_cloudhub/rec/radio_YYYY-MM-DD_HH-MM-SS_TZ.mp3');
  });
});
