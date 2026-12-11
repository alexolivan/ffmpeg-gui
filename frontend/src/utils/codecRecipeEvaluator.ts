export type CodecRecipeStatus = 'ok' | 'info' | 'warning';

export interface CodecRecipeEvalInput {
  outputType?: string;
  vcodec?: string;
  acodec?: string;
  container?: string;
  hasVideo: boolean;
  hasAudio: boolean;
}

export interface FileContainerAudioPolicy {
  allowedAudioCodecs: readonly string[];
  defaultAudioCodec: string;
  recommendedAudioLabel: string;
}

const FILE_CONTAINER_AUDIO_POLICIES: Record<string, FileContainerAudioPolicy> = {
  mp3: {
    allowedAudioCodecs: ['libmp3lame', 'copy'],
    defaultAudioCodec: 'libmp3lame',
    recommendedAudioLabel: 'MP3 (libmp3lame) / Copy',
  },
  ogg: {
    allowedAudioCodecs: ['libopus', 'libvorbis', 'flac', 'copy'],
    defaultAudioCodec: 'libopus',
    recommendedAudioLabel: 'Opus (libopus) / Vorbis / FLAC / Copy',
  },
  flac: {
    allowedAudioCodecs: ['flac', 'copy'],
    defaultAudioCodec: 'flac',
    recommendedAudioLabel: 'FLAC (Lossless) / Copy',
  },
  aac: {
    allowedAudioCodecs: ['aac', 'libfdk_aac', 'copy'],
    defaultAudioCodec: 'aac',
    recommendedAudioLabel: 'AAC-LC (aac / libfdk_aac) / Copy',
  },
  mka: {
    allowedAudioCodecs: ['aac', 'libfdk_aac', 'libmp3lame', 'libopus', 'libvorbis', 'flac', 'pcm_s16le', 'pcm_s24le', 'mp2', 'copy'],
    defaultAudioCodec: 'libopus',
    recommendedAudioLabel: 'Opus / AAC / MP3 / FLAC / PCM / Copy',
  },
  wav: {
    allowedAudioCodecs: ['pcm_s16le', 'pcm_s24le', 'copy'],
    defaultAudioCodec: 'pcm_s16le',
    recommendedAudioLabel: 'PCM (16/24-bit) / Copy',
  },
  mp4_frag: {
    allowedAudioCodecs: ['aac', 'libfdk_aac', 'libmp3lame', 'libopus', 'copy'],
    defaultAudioCodec: 'aac',
    recommendedAudioLabel: 'AAC-LC (aac / libfdk_aac) / MP3 / Opus / Copy',
  },
  mp4: {
    allowedAudioCodecs: ['aac', 'libfdk_aac', 'libmp3lame', 'libopus', 'copy'],
    defaultAudioCodec: 'aac',
    recommendedAudioLabel: 'AAC-LC (aac / libfdk_aac) / MP3 / Opus / Copy',
  },
  mpegts: {
    allowedAudioCodecs: ['aac', 'libfdk_aac', 'libmp3lame', 'mp2', 'libopus', 'copy'],
    defaultAudioCodec: 'aac',
    recommendedAudioLabel: 'AAC-LC / MP2 / MP3 / Copy',
  },
  ts: {
    allowedAudioCodecs: ['aac', 'libfdk_aac', 'libmp3lame', 'mp2', 'libopus', 'copy'],
    defaultAudioCodec: 'aac',
    recommendedAudioLabel: 'AAC-LC / MP2 / MP3 / Copy',
  },
  mkv: {
    allowedAudioCodecs: ['aac', 'libfdk_aac', 'libmp3lame', 'libopus', 'libvorbis', 'flac', 'pcm_s16le', 'pcm_s24le', 'mp2', 'copy'],
    defaultAudioCodec: 'aac',
    recommendedAudioLabel: 'AAC-LC / PCM / Opus / FLAC / Copy',
  },
  mov: {
    allowedAudioCodecs: ['aac', 'libfdk_aac', 'libmp3lame', 'libopus', 'libvorbis', 'flac', 'pcm_s16le', 'pcm_s24le', 'mp2', 'copy'],
    defaultAudioCodec: 'aac',
    recommendedAudioLabel: 'AAC-LC / PCM / Opus / FLAC / Copy',
  },
};

export function getFileContainerAudioPolicy(container?: string): FileContainerAudioPolicy | null {
  const key = (container || '').trim().toLowerCase();
  if (!key) return null;
  return FILE_CONTAINER_AUDIO_POLICIES[key] || null;
}

/**
 * Returns a compatible non-copy audio codec ID if the current audio codec is incompatible
 * with the selected file recording container, or null when compatible (or already 'copy').
 */
export function resolveEffectiveFileContainer(
  container: string | undefined | null,
  hasVideo: boolean,
  isTask: boolean
): string {
  const raw = (container || '').trim().toLowerCase();
  if (!isTask) {
    if (hasVideo) {
      if (raw === '' || raw === 'mp4' || raw === 'mp4_frag' || raw === 'mov' || raw === 'fragmented_mp4') {
        return 'mp4_frag';
      }
      if (raw === 'mkv' || raw === 'matroska') return 'mkv';
      if (raw === 'mpegts' || raw === 'ts') return 'mpegts';
      return 'mp4_frag';
    }
    if (raw === 'mp3' || raw === 'ogg' || raw === 'flac' || raw === 'aac' || raw === 'mka') {
      return raw;
    }
    if (raw === 'mkv' || raw === 'matroska') return 'mka';
    return 'mp3';
  }
  if (hasVideo) {
    if (raw === 'mp4' || raw === 'mkv' || raw === 'mov' || raw === 'ts') return raw;
    return 'mp4';
  }
  if (raw === 'mp3' || raw === 'ogg' || raw === 'flac' || raw === 'aac' || raw === 'mka' || raw === 'wav') {
    return raw;
  }
  return 'mp3';
}

export function resolveCompatibleAudioCodecForFileContainer(
  container?: string,
  currentAcodec?: string,
  availableAudioIds?: readonly string[]
): string | null {
  if (!currentAcodec || currentAcodec === 'copy') return null;
  const policy = getFileContainerAudioPolicy(container);
  if (!policy || policy.allowedAudioCodecs.includes(currentAcodec)) return null;

  const candidates = [
    policy.defaultAudioCodec,
    ...policy.allowedAudioCodecs.filter((c) => c !== 'copy' && c !== policy.defaultAudioCodec),
  ];

  if (availableAudioIds && availableAudioIds.length > 0) {
    const match = candidates.find((c) => availableAudioIds.includes(c));
    if (match) return match;
  }
  return policy.defaultAudioCodec;
}

const H264_CODECS = new Set(['libx264', 'h264_vaapi', 'h264_qsv', 'h264_nvenc']);
const H265_CODECS = new Set(['libx265', 'hevc_vaapi', 'hevc_nvenc']);
const VPX_CODECS = new Set(['libvpx', 'libvpx-vp9', 'vp8_vaapi', 'vp9_vaapi']);
const RAW_VIDEO_CODECS = new Set(['rawvideo', 'v210', 'wrapped_avframe']);
const EDIT_VIDEO_CODECS = new Set(['prores_ks', 'dnxhd']);

const AAC_CODECS = new Set(['aac', 'libfdk_aac']);
const PCM_CODECS = new Set(['pcm_s16le', 'pcm_s24le']);

/**
 * Pure read-only visual classifier for DestinationPanel's Broadcast Recipe card.
 * Never mutates codecs — only chooses visual status ('ok' | 'info' | 'warning').
 */
export function evaluateCodecRecipeStatus({
  outputType,
  vcodec,
  acodec,
  container,
  hasVideo,
  hasAudio,
}: CodecRecipeEvalInput): CodecRecipeStatus {
  if (!outputType || (!vcodec && !acodec)) {
    return 'info';
  }

  const v = vcodec || '';
  const a = acodec || '';

  switch (outputType) {
    case 'udp':
    case 'srt':
    case 'rtsp': {
      const badVideo = hasVideo && Boolean(v) && (RAW_VIDEO_CODECS.has(v) || EDIT_VIDEO_CODECS.has(v) || VPX_CODECS.has(v));
      const badAudio = hasAudio && (a === 'libvorbis' || a === 'flac');
      if (badVideo || badAudio) return 'warning';

      const okVideo = !hasVideo || !v || H264_CODECS.has(v) || H265_CODECS.has(v) || v === 'copy';
      const okAudio =
        !hasAudio ||
        !a ||
        AAC_CODECS.has(a) ||
        PCM_CODECS.has(a) ||
        a === 'libopus' ||
        a === 'mp2' ||
        a === 'libmp3lame' ||
        a === 'copy';
      return okVideo && okAudio ? 'ok' : 'info';
    }

    case 'rtmp': {
      const badVideo = hasVideo && Boolean(v) && !H264_CODECS.has(v) && v !== 'copy';
      const badAudio = hasAudio && Boolean(a) && !AAC_CODECS.has(a) && a !== 'libmp3lame' && a !== 'copy';
      return badVideo || badAudio ? 'warning' : 'ok';
    }

    case 'whip': {
      const badVideo = hasVideo && Boolean(v) && !H264_CODECS.has(v) && !VPX_CODECS.has(v) && v !== 'copy';
      const badAudio = hasAudio && Boolean(a) && a !== 'libopus' && a !== 'copy';
      return badVideo || badAudio ? 'warning' : 'ok';
    }

    case 'hls': {
      const badVideo = hasVideo && Boolean(v) && !H264_CODECS.has(v) && !H265_CODECS.has(v) && v !== 'copy';
      const badAudio =
        hasAudio && Boolean(a) && !AAC_CODECS.has(a) && a !== 'libmp3lame' && a !== 'libopus' && a !== 'copy';
      return badVideo || badAudio ? 'warning' : 'ok';
    }

    case 'ndi': {
      const badVideo = hasVideo && Boolean(v) && v !== 'wrapped_avframe';
      const badAudio = hasAudio && Boolean(a) && a !== 'pcm_s16le' && a !== 'copy';
      return badVideo || badAudio ? 'warning' : 'ok';
    }

    case 'decklink': {
      const badVideo = hasVideo && Boolean(v) && v !== 'rawvideo' && v !== 'v210';
      const badAudio = hasAudio && Boolean(a) && !PCM_CODECS.has(a);
      return badVideo || badAudio ? 'warning' : 'ok';
    }

    case 'icecast': {
      if (hasVideo) return 'warning';
      if (hasAudio && PCM_CODECS.has(a)) return 'warning';
      const okAudio =
        !hasAudio ||
        !a ||
        AAC_CODECS.has(a) ||
        a === 'libmp3lame' ||
        a === 'libopus' ||
        a === 'libvorbis' ||
        a === 'flac' ||
        a === 'copy';
      return okAudio ? 'ok' : 'info';
    }

    case 'alsa':
    case 'pipewire': {
      if (hasVideo) return 'warning';
      const okAudio = !hasAudio || !a || PCM_CODECS.has(a) || a === 'copy';
      return okAudio ? 'ok' : 'info';
    }

    case 'rtp': {
      const badVideo = hasVideo && Boolean(v) && (RAW_VIDEO_CODECS.has(v) || EDIT_VIDEO_CODECS.has(v));
      if (badVideo) return 'warning';
      const okVideo = !hasVideo || !v || H264_CODECS.has(v) || H265_CODECS.has(v) || v === 'copy';
      const okAudio =
        !hasAudio || !a || AAC_CODECS.has(a) || PCM_CODECS.has(a) || a === 'libopus' || a === 'mp2' || a === 'copy';
      return okVideo && okAudio ? 'ok' : 'info';
    }

    case 'file': {
      if (hasAudio && a && container) {
        const policy = getFileContainerAudioPolicy(container);
        if (policy && !policy.allowedAudioCodecs.includes(a)) {
          return 'warning';
        }
      }
      if (hasVideo && Boolean(v) && RAW_VIDEO_CODECS.has(v)) return 'info';
      return 'ok';
    }

    default:
      return 'info';
  }
}
