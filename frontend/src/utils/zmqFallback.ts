import type { TFunction } from 'i18next';
import { normalizeAlsaDeviceId, normalizePhysicalDeviceId } from './physicalDeviceUsage';

export const ELIGIBLE_PRIMARY_TYPES = ['decklink', 'v4l2', 'desktop', 'x11grab', 'alsa', 'pipewire'] as const;

const VIDEO_FALLBACK_TYPES = ['file', 'desktop', 'decklink', 'v4l2', 'lavfi_video'];
const AUDIO_FALLBACK_TYPES = ['file', 'pipewire', 'alsa', 'decklink', 'lavfi_audio'];
const AV_FALLBACK_TYPES = ['file', 'desktop', 'decklink', 'v4l2', 'lavfi_video'];
const FALLBACK_SECONDARY_AUDIO_TYPES = ['pipewire', 'file', 'alsa', 'lavfi_audio'];
const STILL_IMAGE_EXTS = ['.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tif', '.tiff'];
const AUDIO_FILE_EXTS = ['.mp3', '.wav', '.aac', '.m4a', '.ogg', '.opus', '.flac', '.wma'];

const DECKLINK_FORMAT_SPECS: Record<string, { size: string; fps: string }> = {
  ntsc: { size: '720x486', fps: '30000/1001' },
  nt23: { size: '720x486', fps: '24000/1001' },
  pal: { size: '720x576', fps: '25' },
  ntsp: { size: '720x486', fps: '60000/1001' },
  palp: { size: '720x576', fps: '50' },
  '23ps': { size: '1920x1080', fps: '24000/1001' },
  '24ps': { size: '1920x1080', fps: '24' },
  Hp23: { size: '1920x1080', fps: '24000/1001' },
  Hp24: { size: '1920x1080', fps: '24' },
  Hp25: { size: '1920x1080', fps: '25' },
  Hp29: { size: '1920x1080', fps: '30000/1001' },
  Hp30: { size: '1920x1080', fps: '30' },
  Hi50: { size: '1920x1080', fps: '25' },
  Hi59: { size: '1920x1080', fps: '30000/1001' },
  Hi60: { size: '1920x1080', fps: '30' },
  Hp50: { size: '1920x1080', fps: '50' },
  Hp59: { size: '1920x1080', fps: '60000/1001' },
  Hp60: { size: '1920x1080', fps: '60' },
  hp50: { size: '1280x720', fps: '50' },
  hp59: { size: '1280x720', fps: '60000/1001' },
  hp60: { size: '1280x720', fps: '60' },
  '4k23': { size: '3840x2160', fps: '24000/1001' },
  '4k24': { size: '3840x2160', fps: '24' },
  '4k25': { size: '3840x2160', fps: '25' },
  '4k29': { size: '3840x2160', fps: '30000/1001' },
  '4k30': { size: '3840x2160', fps: '30' },
  '4k50': { size: '3840x2160', fps: '50' },
  '4k59': { size: '3840x2160', fps: '60000/1001' },
  '4k60': { size: '3840x2160', fps: '60' },
};

export function isSignalWatchdogEnabled(sw: any): boolean {
  if (!sw || typeof sw !== 'object') return false;
  if (sw.enabled === false) return false;
  return Boolean(sw.silence_enabled || sw.black_enabled || sw.freeze_enabled || sw.enabled === true);
}

export function isZmqFallbackActive(sw: any, fb?: any): boolean {
  if (!isSignalWatchdogEnabled(sw)) return false;
  if (sw?.reaction_mode !== 'switch_to_fallback') return false;
  return Boolean(fb?.input1?.type);
}

export function getAllowedFallbackTypes(hasVideo: boolean, hasAudio: boolean): string[] {
  if (hasVideo && hasAudio) return AV_FALLBACK_TYPES;
  if (hasVideo) return VIDEO_FALLBACK_TYPES;
  return AUDIO_FALLBACK_TYPES;
}

export function getAllowedFallbackSecondaryAudioTypes(): string[] {
  return FALLBACK_SECONDARY_AUDIO_TYPES;
}

export function isStillImagePath(path?: string | null): boolean {
  if (!path) return false;
  const lower = String(path).trim().toLowerCase();
  return STILL_IMAGE_EXTS.some((ext) => lower.endsWith(ext));
}

export function isAudioOnlyFilePath(path?: string | null): boolean {
  if (!path) return false;
  const lower = String(path).trim().toLowerCase();
  return AUDIO_FILE_EXTS.some((ext) => lower.endsWith(ext));
}

function lookupDecklinkSpec(code?: string | null): { size: string; fps: string } | null {
  const raw = String(code ?? '').trim();
  if (!raw || raw.toLowerCase() === 'unset') return null;
  if (DECKLINK_FORMAT_SPECS[raw]) return DECKLINK_FORMAT_SPECS[raw];
  const lower = raw.toLowerCase();
  const hits = Object.entries(DECKLINK_FORMAT_SPECS).filter(([k]) => k.toLowerCase() === lower);
  return hits.length === 1 ? hits[0][1] : null;
}

export function resolveCommonVideoFormat(
  inputCfg: any,
  outputCfg: any,
  filterCfg: any
): { size: string | null; fps: string | null; label: string | null } {
  const f = filterCfg || {};
  const o = outputCfg || {};
  const in1 = inputCfg?.input1 || inputCfg || {};
  const inType = String(in1?.type || '').toLowerCase();
  const outType = String(o?.type || '').toLowerCase();

  const outDl = outType === 'decklink' ? lookupDecklinkSpec(o?.format_code) : null;
  const inDl = inType === 'decklink' ? lookupDecklinkSpec(in1?.format_code) : null;

  const size =
    (f.scale && String(f.scale).trim()) ||
    (o.video_size && String(o.video_size).trim()) ||
    (o.size && String(o.size).trim()) ||
    outDl?.size ||
    (in1.video_size && String(in1.video_size).trim()) ||
    (in1.size && String(in1.size).trim()) ||
    inDl?.size ||
    (inType === 'desktop' || inType === 'x11grab' ? '1920x1080' : null);

  const fps =
    (f.framerate && String(f.framerate).trim()) ||
    (o.framerate && String(o.framerate).trim()) ||
    outDl?.fps ||
    (in1.framerate && String(in1.framerate).trim()) ||
    (in1.rate && String(in1.rate).trim()) ||
    inDl?.fps ||
    (inType === 'desktop' || inType === 'x11grab' ? '30' : null);

  return {
    size: size || null,
    fps: fps || null,
    label: size && fps ? `${size} @ ${fps} fps` : null,
  };
}

export function fallbackHasRealAudio(fallbackInput: any): boolean {
  if (!fallbackInput || typeof fallbackInput !== 'object') return false;
  if (fallbackInput.use_secondary_input && fallbackInput.input2?.type) {
    const t2 = String(fallbackInput.input2.type).toLowerCase();
    if (['alsa', 'pipewire', 'decklink'].includes(t2)) return true;
    if (['lavfi', 'lavfi_audio'].includes(t2)) {
      const pat = String(fallbackInput.input2.pattern || fallbackInput.input2.path || '').toLowerCase();
      return !pat.includes('anullsrc');
    }
    if (t2 === 'file') {
      return !isStillImagePath(fallbackInput.input2.path);
    }
  }
  const in1 = fallbackInput.input1 || {};
  const t1 = String(in1.type || '').toLowerCase();
  if (['decklink', 'alsa', 'pipewire'].includes(t1)) return true;
  if (t1 === 'lavfi_audio') {
    const pat = String(in1.pattern || in1.path || '').toLowerCase();
    return !pat.includes('anullsrc');
  }
  if (['desktop', 'x11grab', 'v4l2', 'lavfi_video'].includes(t1)) return false;
  if (t1 === 'file') {
    if (isStillImagePath(in1.path)) return false;
    if (in1.has_audio !== undefined && in1.has_audio !== null) return Boolean(in1.has_audio);
    return true;
  }
  return false;
}

function physicalToken(node: any): string | null {
  if (!node || typeof node !== 'object') return null;
  const t = String(node.type || '').trim().toLowerCase();
  if (t === 'decklink') {
    const norm = normalizePhysicalDeviceId('decklink', node.device || node.path);
    return norm ? `decklink:${norm}` : null;
  }
  if (t === 'v4l2') {
    const norm = normalizePhysicalDeviceId('v4l2', node.device || node.path);
    return norm ? `v4l2:${norm}` : null;
  }
  if (t === 'alsa') {
    const norm = normalizeAlsaDeviceId(node.device);
    return norm ? `alsa:${norm}` : null;
  }
  if (t === 'desktop' || t === 'x11grab') {
    const prov = String(node.provider_service_id || '').trim();
    const disp = String(node.display_num || node.display || '').trim();
    return prov ? `desktop:svc:${prov}` : disp ? `desktop:disp:${disp}` : null;
  }
  if (t === 'pipewire') {
    const sink = String(node.sink_id || node.device || '').trim();
    return sink ? `pipewire:${sink}` : null;
  }
  return null;
}

export function detectFallbackSelfCollision(primaryInputCfg: any, fallbackInputCfg: any): string | null {
  if (!primaryInputCfg || !fallbackInputCfg) return null;
  const priNodes = [primaryInputCfg.input1, primaryInputCfg.use_secondary_input ? primaryInputCfg.input2 : null];
  const fbNodes = [fallbackInputCfg.input1, fallbackInputCfg.use_secondary_input ? fallbackInputCfg.input2 : null];
  const priTokens = new Set(priNodes.map(physicalToken).filter((x): x is string => Boolean(x)));
  for (const fbTok of fbNodes.map(physicalToken)) {
    if (fbTok && priTokens.has(fbTok)) return fbTok;
  }
  return null;
}

export interface ZmqFallbackEligibility {
  eligible: boolean;
  reason: string | null;
  targetFormatLabel: string | null;
  silentStatus: 'blocked_by_silence' | 'info_muted' | null;
  selfCollision: string | null;
}

export function evaluateZmqFallbackEligibility(params: {
  input1: any;
  input2?: any;
  useSecondaryInput?: boolean;
  output: any;
  filters: any;
  hasVideo: boolean;
  hasAudio: boolean;
  videoCodecId?: string;
  audioCodecId?: string;
  signalWatchdog: any;
  fallbackInput?: any;
  selectedBuild?: any;
  systemCapabilities?: any;
  isTask?: boolean;
  t: TFunction;
}): ZmqFallbackEligibility {
  const {
    input1,
    input2,
    useSecondaryInput,
    output,
    filters,
    hasVideo,
    hasAudio,
    videoCodecId,
    audioCodecId,
    signalWatchdog,
    fallbackInput,
    selectedBuild,
    systemCapabilities,
    isTask,
    t,
  } = params;

  const priType = String(input1?.type || '').toLowerCase();
  const isVideoCopy = hasVideo && videoCodecId === 'copy';
  const isAudioCopy = hasAudio && audioCodecId === 'copy';
  const isAbr = output?.type === 'hls' && (output?.hls_abr_enabled || (Array.isArray(output?.variants) && output.variants.length > 0));
  const fmt = resolveCommonVideoFormat({ input1, input2, use_secondary_input: useSecondaryInput }, output, filters);

  let reason: string | null = null;

  if (isTask) {
    reason = t('watchdog.fallbackIneligibleTask', 'Seamless ZMQ input switching is available only for 24/7 services.');
  } else if (!(ELIGIBLE_PRIMARY_TYPES as readonly string[]).includes(priType)) {
    reason = t(
      'watchdog.fallbackIneligiblePrimary',
      'Only continuous local inputs (DeckLink, V4L2, Desktop, ALSA, PipeWire) support in-process ZMQ switching; network drops stall the FFmpeg filtergraph.'
    );
  } else if (isVideoCopy || isAudioCopy) {
    reason = t(
      'watchdog.fallbackIneligibleCopy',
      'Stream Copy (passthrough) bypasses FFmpeg filters, so seamless ZMQ switching requires active transcoding.'
    );
  } else if (isAbr) {
    reason = t(
      'watchdog.fallbackIneligibleAbr',
      'Multi-variant HLS ABR pipelines are not supported with seamless ZMQ input switching.'
    );
  } else if (hasVideo && (!fmt.size || !fmt.fps)) {
    reason = t(
      'watchdog.fallbackIneligibleAutoFormat',
      'FFmpeg needs a known resolution and framerate beforehand to keep both inputs aligned. Because the primary input is set to automatic detection, please select an explicit format in Input or set a fixed Scale and Framerate in Filters.'
    );
  } else if (systemCapabilities?.zmq?.pyzmq_available === false) {
    reason = t(
      'watchdog.fallbackIneligiblePyzmq',
      'Python ZMQ driver (pyzmq) is missing on this host. Run update.sh to install dependencies.'
    );
  } else if (selectedBuild && selectedBuild.supports_zmq === false) {
    reason = t(
      'watchdog.fallbackIneligibleBuild',
      'Selected FFmpeg build ("{{name}}" ) was compiled without libzmq support. Recompile the build in Forge after updating.',
      { name: selectedBuild.name || 'FFmpeg' }
    );
  } else if (!selectedBuild && systemCapabilities?.zmq && systemCapabilities.zmq.effective_ffmpeg_supported === false) {
    reason = t(
      'watchdog.fallbackIneligibleSystemFfmpeg',
      'Active FFmpeg binary lacks zmq/azmq/streamselect filters.'
    );
  }

  let silentStatus: 'blocked_by_silence' | 'info_muted' | null = null;
  if (hasVideo && hasAudio && fallbackInput?.input1?.type && !fallbackHasRealAudio(fallbackInput)) {
    silentStatus = signalWatchdog?.silence_enabled ? 'blocked_by_silence' : 'info_muted';
  }

  const selfCollision = detectFallbackSelfCollision(
    { input1, input2, use_secondary_input: useSecondaryInput },
    fallbackInput
  );

  return {
    eligible: reason === null,
    reason,
    targetFormatLabel: fmt.label,
    silentStatus,
    selfCollision,
  };
}
