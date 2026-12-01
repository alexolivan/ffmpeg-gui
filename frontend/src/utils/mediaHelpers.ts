export interface MediaFolderPermissions {
  can_read: boolean;
  can_upload: boolean;
  can_manage: boolean;
  can_delete: boolean;
  can_set_visibility: boolean;
}

export interface MediaFolderItem {
  id: number;
  storage_id: number;
  parent_id: number | null;
  name: string;
  relative_dir: string;
  is_system: boolean;
  is_owner_folder: boolean;
  owner_username: string | null;
  visibility: 'private' | 'shared_read' | 'shared_write';
  created_by: string;
  created_at: string | null;
  updated_at: string | null;
  asset_count?: number | null;
  permissions: MediaFolderPermissions;
}

export interface MediaAssetSummary {
  id: number;
  storage_id: number;
  folder_id: number;
  relative_path: string;
  filename: string;
  media_kind: 'video' | 'audio' | 'image' | 'other';
  status: string;
  size_bytes: number;
  duration_sec: number | null;
  width: number | null;
  height: number | null;
  fps: number | null;
  video_codec: string | null;
  audio_codec: string | null;
  has_alpha: boolean;
  browser_playable: boolean;
  can_preview: boolean;
}

export interface MediaAssetReference {
  entity_type: 'service' | 'task';
  id: number;
  name: string;
  status: string;
  is_running: boolean;
}

export interface MediaAssetItem {
  id: number;
  storage_id: number;
  folder_id: number;
  folder_name?: string | null;
  folder_relative_dir?: string | null;
  relative_path: string;
  filename: string;
  media_kind: 'video' | 'audio' | 'image' | 'other';
  status: 'ingesting' | 'recording' | 'ready' | 'missing' | 'error';
  origin: 'upload' | 'ffmpeg_output' | 'discovered';
  size_bytes: number;
  mtime_ns: number;
  mime_type: string | null;
  container_format: string | null;
  duration_sec: number | null;
  width: number | null;
  height: number | null;
  fps: number | null;
  video_codec: string | null;
  audio_codec: string | null;
  audio_channels: number | null;
  sample_rate: number | null;
  bitrate_kbps: number | null;
  has_alpha: boolean;
  browser_playable: boolean;
  probe_error: string | null;
  source_service_id: number | null;
  source_task_id: number | null;
  created_by: string;
  created_channel: string;
  notes: string | null;
  used_by: MediaAssetReference[];
  created_at: string | null;
  updated_at: string | null;
}

export interface MediaStorageInfo {
  id: number;
  name: string;
  path: string;
  is_default: boolean;
  stats: {
    total: number;
    used: number;
    free: number;
    percent: number;
  };
  asset_count: number;
}

export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || Number.isNaN(bytes) || bytes < 0) {
    return '0 B';
  }
  if (bytes < 1024) return `${Math.round(bytes)} B`;
  const units = ['KB', 'MB', 'GB', 'TB'];
  let val = bytes / 1024;
  let unitIdx = 0;
  while (val >= 1024 && unitIdx < units.length - 1) {
    val /= 1024;
    unitIdx += 1;
  }
  return `${val >= 100 ? Math.round(val) : val.toFixed(1)} ${units[unitIdx]}`;
}

export function formatDurationSec(sec: number | null | undefined): string {
  if (sec === null || sec === undefined || Number.isNaN(sec) || sec <= 0) {
    return '—';
  }
  const total = Math.round(sec);
  const hrs = Math.floor(total / 3600);
  const mins = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  const mm = String(mins).padStart(2, '0');
  const ss = String(secs).padStart(2, '0');
  if (hrs > 0) {
    return `${String(hrs).padStart(2, '0')}:${mm}:${ss}`;
  }
  return `${mm}:${ss}`;
}

export function formatAssetSpecs(
  asset: Partial<Omit<MediaAssetItem, 'status'>>
): string {
  const parts: string[] = [];
  if (asset.width && asset.height) {
    parts.push(`${asset.width}×${asset.height}`);
  }
  if (asset.video_codec) {
    parts.push(asset.video_codec.toUpperCase());
  }
  if (asset.audio_codec) {
    parts.push(asset.audio_codec.toUpperCase());
  }
  if (asset.fps) {
    parts.push(`${asset.fps}fps`);
  }
  if (asset.duration_sec && asset.duration_sec > 0) {
    parts.push(formatDurationSec(asset.duration_sec));
  }
  if (asset.has_alpha) {
    parts.push('Alpha');
  }
  return parts.join(' · ') || '—';
}

export interface ChunkedUploadParams {
  API: string;
  storageId: number;
  folderId: number;
  file: File;
  overwrite?: boolean;
  chunkSizeBytes?: number;
  signal?: AbortSignal;
  onProgress?: (uploadedBytes: number, totalBytes: number) => void;
}

export function toErrorMessage(err: unknown, fallback = 'Unexpected error'): string {
  if (err instanceof Error && err.message) return err.message;
  if (typeof err === 'string' && err) return err;
  return fallback;
}

export async function uploadFileChunked({
  API,
  storageId,
  folderId,
  file,
  overwrite = false,
  chunkSizeBytes = 2 * 1024 * 1024,
  signal,
  onProgress,
}: ChunkedUploadParams): Promise<MediaAssetItem> {
  const initRes = await fetch(`${API}/api/media/uploads/init`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    signal,
    body: JSON.stringify({
      storage_id: storageId,
      folder_id: folderId,
      filename: file.name,
      total_size_bytes: file.size,
      chunk_size_bytes: chunkSizeBytes,
      overwrite,
    }),
  });
  if (!initRes.ok) {
    const errData = await initRes.json().catch(() => ({}));
    throw new Error(errData.detail || `Upload init failed (${initRes.status})`);
  }

  const initData = await initRes.json();
  const uploadId: string = initData.upload_id;
  const effectiveChunkSize: number = Math.max(64 * 1024, Number(initData.chunk_size_bytes) || chunkSizeBytes);

  try {
    let offset = 0;
    let index = 0;

    while (offset < file.size || (file.size === 0 && index === 0)) {
      if (signal?.aborted) {
        throw new DOMException('Upload aborted', 'AbortError');
      }
      const end = Math.min(file.size, offset + effectiveChunkSize);
      const slice = file.slice(offset, end);

      let attempt = 0;
      let chunkOk = false;
      let lastErr: Error | null = null;
      while (attempt < 3 && !chunkOk) {
        attempt += 1;
        try {
          const chunkRes = await fetch(
            `${API}/api/media/uploads/${uploadId}/chunk?index=${index}`,
            {
              method: 'PUT',
              headers: { 'Content-Type': 'application/octet-stream' },
              body: slice,
              signal,
            }
          );
          if (!chunkRes.ok) {
            const errData = await chunkRes.json().catch(() => ({}));
            throw new Error(errData.detail || `Chunk ${index} failed (${chunkRes.status})`);
          }
          chunkOk = true;
        } catch (err: unknown) {
          if (err instanceof DOMException && err.name === 'AbortError') throw err;
          lastErr = err instanceof Error ? err : new Error(String(err));
          if (attempt >= 3) throw lastErr;
          if (signal?.aborted) {
            throw new DOMException('Upload aborted', 'AbortError');
          }
          await new Promise<void>((resolve, reject) => {
            const onAbort = () => {
              clearTimeout(timer);
              reject(new DOMException('Upload aborted', 'AbortError'));
            };
            const timer = setTimeout(() => {
              signal?.removeEventListener('abort', onAbort);
              resolve();
            }, 500 * attempt);
            signal?.addEventListener('abort', onAbort, { once: true });
          });
        }
      }

      offset = end;
      index += 1;
      onProgress?.(offset, file.size);
      if (file.size === 0) break;
    }

    const completeRes = await fetch(`${API}/api/media/uploads/${uploadId}/complete`, {
      method: 'POST',
      signal,
    });
    if (!completeRes.ok) {
      const errData = await completeRes.json().catch(() => ({}));
      throw new Error(errData.detail || `Upload completion failed (${completeRes.status})`);
    }
    return await completeRes.json();
  } catch (err) {
    // Best-effort abort cleanup on server staging
    fetch(`${API}/api/media/uploads/${uploadId}`, { method: 'DELETE' }).catch(() => {});
    throw err;
  }
}

export interface ResolveFolderSelectionOptions {
  preferredFolderId?: number | null;
  fallbackFolderId?: number | null;
}

/**
 * Resolves a valid folder ID from the refreshed folder list, preventing stale IDs
 * after deletions or disk rescans while honoring preferred/fallback targets.
 */
export function resolveNextSelectedFolderId(
  folders: MediaFolderItem[],
  currentFolderId: number | null,
  options?: ResolveFolderSelectionOptions
): number | null {
  if (folders.length === 0) return null;

  const hasFolder = (id: number | null | undefined): id is number =>
    id != null && folders.some((f) => f.id === id);

  if (hasFolder(options?.preferredFolderId)) {
    return options.preferredFolderId;
  }
  if (hasFolder(currentFolderId)) {
    return currentFolderId;
  }
  if (hasFolder(options?.fallbackFolderId)) {
    return options.fallbackFolderId;
  }
  return folders[0]?.id ?? null;
}

export interface RecordingContainerOption {
  value: string;
  ext: string;
  label: string;
  crashSafe: boolean;
  browserPlayable: boolean;
  recommended?: boolean;
}

export const RECORDING_CONTAINERS_VIDEO: RecordingContainerOption[] = [
  {
    value: 'mp4_frag',
    ext: 'mp4',
    label: 'MP4 Fragmentado (empty_moov)',
    crashSafe: true,
    browserPlayable: true,
    recommended: true,
  },
  {
    value: 'mkv',
    ext: 'mkv',
    label: 'Matroska (MKV)',
    crashSafe: true,
    browserPlayable: false,
  },
  {
    value: 'mpegts',
    ext: 'ts',
    label: 'MPEG-TS (Broadcast)',
    crashSafe: true,
    browserPlayable: false,
  },
];

export const RECORDING_CONTAINERS_AUDIO: RecordingContainerOption[] = [
  {
    value: 'mp3',
    ext: 'mp3',
    label: 'MP3 Audio',
    crashSafe: true,
    browserPlayable: true,
    recommended: true,
  },
  {
    value: 'ogg',
    ext: 'ogg',
    label: 'OGG (Vorbis / Opus)',
    crashSafe: true,
    browserPlayable: true,
  },
  {
    value: 'flac',
    ext: 'flac',
    label: 'FLAC Lossless',
    crashSafe: true,
    browserPlayable: true,
  },
  {
    value: 'aac',
    ext: 'aac',
    label: 'AAC ADTS',
    crashSafe: true,
    browserPlayable: true,
  },
  {
    value: 'mka',
    ext: 'mka',
    label: 'Matroska Audio (MKA)',
    crashSafe: true,
    browserPlayable: false,
  },
];

export const SEGMENT_DURATION_PRESETS = [
  { seconds: 300, label: '5m' },
  { seconds: 600, label: '10m' },
  { seconds: 900, label: '15m' },
  { seconds: 1800, label: '30m' },
  { seconds: 3600, label: '60m' },
];

export function isValidWallclockSegmentDuration(seconds: number): boolean {
  return Number.isInteger(seconds) && seconds >= 60 && seconds <= 3600 && 3600 % seconds === 0;
}

export function formatWallclockBoundaryExamples(seconds: number): string {
  if (!isValidWallclockSegmentDuration(seconds)) return '';
  const slots: string[] = [];
  for (let t = 0; t < 7200 && slots.length < 4; t += seconds) {
    const hh = String(Math.floor(t / 3600)).padStart(2, '0');
    const mm = String(Math.floor((t % 3600) / 60)).padStart(2, '0');
    slots.push(`${hh}:${mm}`);
  }
  return `${slots.join(', ')}…`;
}

export type MediaPickerKindFilter = 'image' | 'audio_compatible' | 'video_compatible' | 'any';

export function filterAssetsForPicker(
  assets: MediaAssetItem[],
  kindFilter: MediaPickerKindFilter
): MediaAssetItem[] {
  if (kindFilter === 'any') return assets;
  if (kindFilter === 'image') {
    return assets.filter((a) => a.media_kind === 'image');
  }
  if (kindFilter === 'audio_compatible') {
    return assets.filter((a) => a.media_kind === 'audio' || Boolean(a.audio_codec));
  }
  if (kindFilter === 'video_compatible') {
    return assets.filter((a) => a.media_kind === 'video');
  }
  return assets;
}

/**
 * Estimates minimum interval in seconds between consecutive triggers of a standard
 * 5-field cron expression (minute hour day month weekday) for UI overlap warnings.
 */
export function estimateCronIntervalSeconds(cronExpr?: string | null): number | null {
  const parts = String(cronExpr || '').trim().split(/\s+/);
  if (parts.length !== 5) return null;
  const [minF, hourF, domF, monF, dowF] = parts;

  const countStep = (field: string, span: number): number => {
    if (field === '*') return span;
    if (field.startsWith('*/')) {
      const step = parseInt(field.slice(2), 10);
      if (!isNaN(step) && step > 0) return Math.max(1, Math.ceil(span / step));
    }
    if (field.includes(',')) {
      return Math.max(1, field.split(',').filter(Boolean).length);
    }
    return 1;
  };

  const minsPerHour = countStep(minF, 60);
  const hoursPerDay = countStep(hourF, 24);

  if (minF === '*') return 60;
  if (minF.startsWith('*/')) {
    const step = parseInt(minF.slice(2), 10);
    if (!isNaN(step) && step > 0) return step * 60;
  }
  if (minsPerHour > 1 && hourF === '*') {
    return Math.round(3600 / minsPerHour);
  }
  if (hourF === '*') return 3600;
  if (hourF.startsWith('*/')) {
    const stepH = parseInt(hourF.slice(2), 10);
    if (!isNaN(stepH) && stepH > 0) return stepH * 3600;
  }
  if (hoursPerDay > 1 && domF === '*' && monF === '*' && dowF === '*') {
    return Math.round(86400 / hoursPerDay);
  }
  if (domF === '*' && monF === '*' && dowF === '*') return 86400;
  if (dowF !== '*' && domF === '*' && monF === '*') {
    const daysPerWeek = countStep(dowF, 7);
    return Math.round((7 * 86400) / daysPerWeek);
  }
  return 86400 * 30;
}

export const CONTAINER_EXTENSION_MAP: Record<string, string> = {
  mp4: 'mp4',
  mp4_frag: 'mp4',
  mkv: 'mkv',
  mov: 'mov',
  ts: 'ts',
  mpegts: 'ts',
  mka: 'mka',
  mp3: 'mp3',
  ogg: 'ogg',
  flac: 'flac',
  aac: 'aac',
  wav: 'wav',
};

export function buildOutputPatternPreview(opts: {
  folderRelativeDir?: string | null;
  filenamePrefix?: string | null;
  container?: string | null;
  isTask?: boolean;
  collisionMode?: string | null;
  alignToClock?: boolean;
}): string {
  const folder = (opts.folderRelativeDir || '').trim().replace(/^\/+|\/+$/g, '');
  const prefixRaw = (opts.filenamePrefix || '').trim() || (opts.isTask ? 'task_output' : 'recording');
  const c = (opts.container || '').trim().toLowerCase();
  const ext = CONTAINER_EXTENSION_MAP[c] || 'mp4';

  let filename: string;
  if (!opts.isTask) {
    const tzSuffix = opts.alignToClock ? '_TZ' : '';
    filename = `${prefixRaw}_YYYY-MM-DD_HH-MM-SS${tzSuffix}.${ext}`;
  } else if (opts.collisionMode === 'overwrite') {
    filename = `${prefixRaw}.${ext}`;
  } else {
    filename = `${prefixRaw}_YYYY-MM-DD_HH-MM-SS.${ext}`;
  }

  return folder ? `${folder}/${filename}` : filename;
}

export type MediaSortBy = 'name' | 'date' | 'size' | 'kind';
export type MediaSortDir = 'asc' | 'desc';

export const MEDIA_PAGE_SIZE_OPTIONS = [10, 15, 25, 50, 100] as const;

export interface MediaListPrefs {
  sortBy: MediaSortBy;
  sortDir: MediaSortDir;
  pageSize: number;
}

const MEDIA_LIST_PREFS_STORAGE_KEY = 'ffmpeg_gui_media_list_prefs_v1';
const DEFAULT_MEDIA_LIST_PREFS: MediaListPrefs = {
  sortBy: 'name',
  sortDir: 'asc',
  pageSize: 15,
};

export function readMediaListPrefs(): MediaListPrefs {
  try {
    if (typeof window === 'undefined' || !window.localStorage) {
      return { ...DEFAULT_MEDIA_LIST_PREFS };
    }
    const raw = window.localStorage.getItem(MEDIA_LIST_PREFS_STORAGE_KEY);
    if (!raw) return { ...DEFAULT_MEDIA_LIST_PREFS };
    const parsed = JSON.parse(raw) as Partial<MediaListPrefs>;
    const sortBy: MediaSortBy =
      parsed.sortBy === 'name' ||
      parsed.sortBy === 'date' ||
      parsed.sortBy === 'size' ||
      parsed.sortBy === 'kind'
        ? parsed.sortBy
        : DEFAULT_MEDIA_LIST_PREFS.sortBy;
    const sortDir: MediaSortDir =
      parsed.sortDir === 'asc' || parsed.sortDir === 'desc'
        ? parsed.sortDir
        : DEFAULT_MEDIA_LIST_PREFS.sortDir;
    const pageSize =
      typeof parsed.pageSize === 'number' &&
      (MEDIA_PAGE_SIZE_OPTIONS as readonly number[]).includes(parsed.pageSize)
        ? parsed.pageSize
        : DEFAULT_MEDIA_LIST_PREFS.pageSize;
    return { sortBy, sortDir, pageSize };
  } catch {
    return { ...DEFAULT_MEDIA_LIST_PREFS };
  }
}

export function writeMediaListPrefs(patch: Partial<MediaListPrefs>): MediaListPrefs {
  const next = { ...readMediaListPrefs(), ...patch };
  try {
    if (typeof window !== 'undefined' && window.localStorage) {
      window.localStorage.setItem(MEDIA_LIST_PREFS_STORAGE_KEY, JSON.stringify(next));
    }
  } catch {
    // Ignore storage quota or private browsing errors
  }
  return next;
}

export function getDirectChildFolders(
  folders: MediaFolderItem[],
  parentFolderId: number | null
): MediaFolderItem[] {
  if (parentFolderId === null) return [];
  return folders
    .filter((f) => f.parent_id === parentFolderId)
    .slice()
    .sort((a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: 'base' }));
}

export function getParentFolder(
  folders: MediaFolderItem[],
  currentFolder: MediaFolderItem | null | undefined
): MediaFolderItem | null {
  if (!currentFolder || currentFolder.parent_id == null) return null;
  return folders.find((f) => f.id === currentFolder.parent_id) || null;
}
