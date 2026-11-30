import { describe, expect, it, vi } from 'vitest';
import {
  formatAssetSpecs,
  formatBytes,
  formatDurationSec,
  uploadFileChunked,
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
    globalThis.fetch = fetchMock as any;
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
