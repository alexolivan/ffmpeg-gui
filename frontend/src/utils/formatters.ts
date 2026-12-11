import { CONTAINER_EXTENSION_MAP } from './mediaHelpers';
import { normalizeAlsaDeviceId } from './physicalDeviceUsage';

export interface FormatIoContext {
  decklinkLabels?: Record<string, string>;
  alsaCaptureLabels?: Record<string, string>;
  alsaPlaybackLabels?: Record<string, string>;
  v4l2Labels?: Record<string, string>;
  serviceNamesById?: Record<string, string>;
}

type IoRecord = Record<string, unknown>;

const asRecord = (val: unknown): IoRecord | null =>
  val && typeof val === 'object' && !Array.isArray(val) ? (val as IoRecord) : null;

const asText = (val: unknown): string =>
  typeof val === 'string' ? val.trim() : typeof val === 'number' ? String(val) : '';

const sanitizeUrlCredentials = (raw: string): string =>
  raw.replace(/^([a-zA-Z][a-zA-Z0-9+.-]*:\/\/)([^/@]+@)/, '$1');

const containerToExt = (container: string): string =>
  CONTAINER_EXTENSION_MAP[container.trim().toLowerCase()] || '';

const formatStreamHostMount = (cfg: IoRecord, scheme = ''): string => {
  const rawUrl = asText(cfg.url);
  if (rawUrl) return sanitizeUrlCredentials(rawUrl);

  const host = asText(cfg.host);
  const port = asText(cfg.port);
  const rawMount = asText(cfg.icecast_mount);
  const mount = rawMount ? (rawMount.startsWith('/') ? rawMount : `/${rawMount}`) : '';

  if (!host && !mount) {
    return sanitizeUrlCredentials(asText(cfg.path));
  }
  const hostPart = host || '127.0.0.1';
  const portPart = port ? `:${port}` : '';
  return `${scheme}${hostPart}${portPart}${mount}`;
};

const cleanAlsaHumanLabel = (rawLabel: string): string => {
  let label = rawLabel.trim();
  label = label.replace(/^ALSA\s+/i, '');
  label = label.replace(/\s*\((?:plug)?hw:[^)]+\)\s*$/i, '');
  return label.trim();
};

const extractSafeSrtResource = (rawStreamId: string): string => {
  const s = rawStreamId.trim();
  if (!s) return '';
  if (s.startsWith('#!::')) {
    const parts = s.slice(4).split(',');
    for (const part of parts) {
      const idx = part.indexOf('=');
      if (idx === -1) continue;
      const k = part.slice(0, idx).trim();
      const v = part.slice(idx + 1).trim();
      if (k === 'r' && v) return v;
    }
    return '';
  }
  return s;
};

const parseRawSrtUrl = (rawUrl: string): { host: string; port: string; mode: string; streamid: string } => {
  const withoutScheme = rawUrl.replace(/^srt:\/\//i, '');
  const qIdx = withoutScheme.indexOf('?');
  const authority = (qIdx >= 0 ? withoutScheme.slice(0, qIdx) : withoutScheme).replace(/\/+$/, '');
  const query = qIdx >= 0 ? withoutScheme.slice(qIdx + 1) : '';

  let host = '';
  let port = '';
  if (authority) {
    const colonIdx = authority.lastIndexOf(':');
    if (colonIdx >= 0) {
      host = authority.slice(0, colonIdx);
      port = authority.slice(colonIdx + 1);
    } else {
      host = authority;
    }
  }

  let mode = '';
  let streamid = '';
  if (query) {
    for (const pair of query.split('&')) {
      const eqIdx = pair.indexOf('=');
      if (eqIdx === -1) continue;
      const k = pair.slice(0, eqIdx).trim().toLowerCase();
      const rawV = pair.slice(eqIdx + 1).trim();
      let v = rawV;
      try {
        v = decodeURIComponent(rawV);
      } catch {
        v = rawV;
      }
      if (k === 'mode') mode = v.toLowerCase();
      if (k === 'streamid') streamid = v;
    }
  }

  return { host, port, mode, streamid };
};

const formatSrtTarget = (cfg: IoRecord, direction: 'input' | 'output'): string => {
  const rawUrl = asText(cfg.url) || (asText(cfg.path).startsWith('srt://') ? asText(cfg.path) : '');
  const parsed = rawUrl.toLowerCase().startsWith('srt://') ? parseRawSrtUrl(rawUrl) : null;

  const isMediaMtx =
    cfg.mediamtx_mode === true ||
    asText(cfg.service_target) === 'mediamtx' ||
    Boolean(asText(cfg.path_id));

  const mode = (asText(cfg.mode) || parsed?.mode || 'caller').toLowerCase() === 'listener' ? 'listener' : 'caller';
  const defaultPort = direction === 'input' ? '9000' : '1234';
  const host = asText(cfg.host) || parsed?.host || '';
  const port = asText(cfg.port) || parsed?.port || defaultPort;

  const rawPathCandidate =
    asText(cfg.path_id) ||
    extractSafeSrtResource(asText(cfg.streamid) || parsed?.streamid || '') ||
    (isMediaMtx ? asText(cfg.path) || asText(cfg.stream_path) || asText(cfg.stream_name) : '');
  const cleanPath = rawPathCandidate.replace(/^\/+/, '');
  const pathSuffix = cleanPath ? `/${cleanPath}` : '';

  if (mode === 'listener') {
    const isWildcardHost = !host || host === '0.0.0.0' || host === '*';
    const addr = isWildcardHost ? `:${port}` : `${host}:${port}`;
    return `listen ${addr}${pathSuffix}`;
  }

  const effectiveHost = host || '127.0.0.1';
  if (cleanPath) {
    return `${effectiveHost}:${port}/${cleanPath}`;
  }
  return `caller ${effectiveHost}:${port}`;
};

const formatUdpRtpTarget = (cfg: IoRecord, direction: 'input' | 'output', defaultPort: string): string => {
  const host = asText(cfg.host);
  const port = asText(cfg.port) || defaultPort;
  if (direction === 'input' && (!host || host === '0.0.0.0' || host === '*')) {
    return `listen :${port}`;
  }
  const base = `${host || '127.0.0.1'}:${port}`;
  if (direction === 'output') {
    const svcName = asText(cfg.service_name);
    if (svcName) return `${base} · ${svcName}`;
  }
  return base;
};

const formatDecklinkTarget = (cfg: IoRecord, ctx?: FormatIoContext): string => {
  const device = asText(cfg.device);
  if (device && ctx?.decklinkLabels) {
    const liveLabel = ctx.decklinkLabels[device] || ctx.decklinkLabels[device.toLowerCase()];
    if (liveLabel) return liveLabel;
  }
  return asText(cfg.device_label) || device || 'device';
};

const formatAlsaTarget = (cfg: IoRecord, direction: 'input' | 'output', ctx?: FormatIoContext): string => {
  const device = asText(cfg.device);
  const labelMap = direction === 'input' ? ctx?.alsaCaptureLabels : ctx?.alsaPlaybackLabels;
  if (device && labelMap) {
    const norm = normalizeAlsaDeviceId(device);
    const liveLabel = labelMap[device] || (norm ? labelMap[norm] : '');
    if (liveLabel) return cleanAlsaHumanLabel(liveLabel) || device;
  }
  const savedLabel = asText(cfg.device_label);
  if (savedLabel) return cleanAlsaHumanLabel(savedLabel) || device || 'default';
  return device || 'default';
};

const formatPipewireTarget = (cfg: IoRecord, ctx?: FormatIoContext): string => {
  const sink = asText(cfg.sink_id) || asText(cfg.device) || 'default';
  const hubId = asText(cfg.provider_service_id) || asText(cfg.pipewire_service_id);
  const hubName = hubId ? ctx?.serviceNamesById?.[hubId] : '';
  return hubName ? `${hubName} / ${sink}` : sink;
};

const buildNetworkSchemeTarget = (
  cfg: IoRecord,
  scheme: string,
  defaultPort: string,
  suffixPath = '',
  fallbackLabel = 'url'
): string => {
  const direct = sanitizeUrlCredentials(asText(cfg.url) || asText(cfg.path));
  if (direct) return direct;

  const host = asText(cfg.host);
  const port = asText(cfg.port) || defaultPort;
  const pathId = asText(cfg.path_id).replace(/^\/+/, '');
  if (!host && !pathId) return fallbackLabel;

  const cleanHost = host || '127.0.0.1';
  const pathSeg = pathId ? `/${pathId}${suffixPath}` : '';
  return `${scheme}${cleanHost}:${port}${pathSeg}`;
};

const formatFileInputTarget = (inp: IoRecord): string => {
  const cleanRel = asText(inp.relative_path).replace(/^\/+/, '');
  const mode = asText(inp.media_source_mode);
  const isManaged = mode === 'managed' || (mode !== 'manual' && Boolean(inp.media_asset_id));

  if ((isManaged || Boolean(inp.storage_id)) && cleanRel) {
    return cleanRel;
  }
  const rawPath = asText(inp.path);
  if (rawPath) return rawPath;
  if (cleanRel) return cleanRel;
  if (inp.media_asset_id) return `#${String(inp.media_asset_id)}`;
  return 'no path';
};

const formatFileOutputTarget = (out: IoRecord): string => {
  const cleanRel = asText(out.relative_path).replace(/^\/+|\/+$/g, '');
  const mode = asText(out.media_source_mode);
  const isManaged = mode === 'managed' || (mode !== 'manual' && Boolean(out.media_folder_id));

  if (isManaged) {
    const prefixRaw = asText(out.filename_prefix) || 'recording';
    const ext = containerToExt(asText(out.container));
    const stem =
      ext && prefixRaw.toLowerCase().endsWith(`.${ext}`)
        ? prefixRaw.slice(0, -(ext.length + 1))
        : prefixRaw;
    const isOverwrite = asText(out.output_collision_mode) === 'overwrite';
    const filename = isOverwrite
      ? ext
        ? `${stem}.${ext}`
        : stem
      : ext
        ? `${stem}_*.${ext}`
        : `${stem}_*`;
    return cleanRel ? `${cleanRel}/${filename}` : filename;
  }

  if (out.storage_id && cleanRel) {
    return cleanRel;
  }
  return asText(out.path) || cleanRel || asText(out.filename_prefix) || 'no path';
};

export const formatInputDesc = (inputCfg: unknown, ctx?: FormatIoContext): string => {
  const root = asRecord(inputCfg);
  if (!root) return 'N/A';

  const isNewFormat = 'input1' in root;
  const input1 = isNewFormat ? asRecord(root.input1) : root;

  const formatSingle = (inp: IoRecord | null): string => {
    const type = asText(inp?.type);
    if (!inp || !type) return '';
    const typeUpper = type.toUpperCase();
    switch (type) {
      case 'file':
        return `${typeUpper}(${formatFileInputTarget(inp)})`;
      case 'srt':
        return `${typeUpper}(${formatSrtTarget(inp, 'input')})`;
      case 'udp':
        return `${typeUpper}(${formatUdpRtpTarget(inp, 'input', '1234')})`;
      case 'rtp':
        return `${typeUpper}(${formatUdpRtpTarget(inp, 'input', '5004')})`;
      case 'ndi':
        return `${typeUpper}(${asText(inp.name) || asText(inp.source_name) || asText(inp.ndi_source) || 'unconfigured'})`;
      case 'decklink':
        return `${typeUpper}(${formatDecklinkTarget(inp, ctx)})`;
      case 'alsa':
        return `${typeUpper}(${formatAlsaTarget(inp, 'input', ctx)})`;
      case 'v4l2': {
        const device = asText(inp.device) || '/dev/video0';
        const label = (device && ctx?.v4l2Labels?.[device]) || asText(inp.device_label);
        const size = asText(inp.size);
        const base = label ? `${label} · ${device}` : device;
        return `${typeUpper}(${size ? `${base} · ${size}` : base})`;
      }
      case 'desktop':
      case 'x11grab': {
        const svcId = asText(inp.provider_service_id);
        const svcName = svcId ? ctx?.serviceNamesById?.[svcId] : '';
        const dispRaw = asText(inp.display_num) || asText(inp.display);
        const disp = dispRaw ? (dispRaw.startsWith(':') ? dispRaw : `:${dispRaw}`) : '';
        const videoSize = asText(inp.video_size) || asText(inp.size);
        const fps = asText(inp.framerate);
        const resPart = videoSize ? (fps ? `${videoSize}@${fps}` : videoSize) : (fps ? `@${fps}` : '');
        const parts = [svcName, disp, resPart].filter(Boolean);
        return `${typeUpper}(${parts.join(' · ') || 'x11grab'})`;
      }
      case 'pipewire':
        return `${typeUpper}(${formatPipewireTarget(inp, ctx)})`;
      case 'http':
      case 'http_audio':
        return `${typeUpper}(${formatStreamHostMount(inp, inp.tls ? 'https://' : 'http://') || 'stream'})`;
      case 'rtsp':
        return `${typeUpper}(${buildNetworkSchemeTarget(inp, 'rtsp://', '8554')})`;
      case 'rtmp':
        return `${typeUpper}(${buildNetworkSchemeTarget(inp, 'rtmp://', '1935')})`;
      case 'hls':
        return `${typeUpper}(${buildNetworkSchemeTarget(inp, 'http://', '8888', '/index.m3u8')})`;
      case 'lavfi_video': {
        const pattern = asText(inp.pattern) || 'testsrc';
        const specs = [asText(inp.size), asText(inp.rate) ? `${asText(inp.rate)}fps` : ''].filter(Boolean).join('@');
        return `${typeUpper}(${specs ? `${pattern} · ${specs}` : pattern})`;
      }
      case 'lavfi_audio': {
        const pattern = asText(inp.pattern) || 'sine';
        const freq = asText(inp.frequency);
        return `${typeUpper}(${pattern === 'sine' && freq ? `${pattern} · ${freq}Hz` : pattern})`;
      }
      case 'lavfi':
        return `${typeUpper}(${asText(inp.path) || 'testsrc'})`;
      default:
        return typeUpper;
    }
  };

  const desc1 = formatSingle(input1) || 'N/A';
  if (isNewFormat && root.use_secondary_input && root.input2) {
    const desc2 = formatSingle(asRecord(root.input2));
    return desc2 ? `${desc1} + ${desc2}` : desc1;
  }
  return desc1;
};

export const formatOutputDesc = (outputCfg: unknown, ctx?: FormatIoContext): string => {
  const out = asRecord(outputCfg);
  const type = asText(out?.type);
  if (!out || !type) return 'N/A';

  const typeUpper = type.toUpperCase();
  switch (type) {
    case 'file':
      return `${typeUpper}(${formatFileOutputTarget(out)})`;
    case 'srt':
      return `${typeUpper}(${formatSrtTarget(out, 'output')})`;
    case 'udp':
      return `${typeUpper}(${formatUdpRtpTarget(out, 'output', '1234')})`;
    case 'rtp':
    case 'rtp_mpegts':
      return `${typeUpper}(${formatUdpRtpTarget(out, 'output', '5004')})`;
    case 'ndi':
      return `${typeUpper}(${asText(out.path) || asText(out.name) || asText(out.ndi_name) || 'unconfigured'})`;
    case 'decklink':
      return `${typeUpper}(${formatDecklinkTarget(out, ctx)})`;
    case 'alsa':
      return `${typeUpper}(${formatAlsaTarget(out, 'output', ctx)})`;
    case 'pipewire':
      return `${typeUpper}(${formatPipewireTarget(out, ctx)})`;
    case 'icecast':
      return `${typeUpper}(${formatStreamHostMount(out, out.tls ? 'https://' : '') || 'stream'})`;
    case 'whip': {
      const target = buildNetworkSchemeTarget(out, 'http://', '8889', '/whip');
      return `${typeUpper}(${target})`;
    }
    case 'rtsp': {
      const target = buildNetworkSchemeTarget(out, 'rtsp://', '8554');
      const transport = asText(out.rtsp_transport).toLowerCase();
      return `${typeUpper}(${transport === 'udp' ? `${target} · udp` : target})`;
    }
    case 'rtmp':
      return `${typeUpper}(${buildNetworkSchemeTarget(out, 'rtmp://', '1935')})`;
    case 'hls': {
      const streamName = asText(out.hls_stream_name);
      if (streamName) return `${typeUpper}(${streamName})`;
      const method = asText(out.hls_method).toUpperCase();
      if (method === 'PUT' || method === 'POST') {
        const pushUrl = sanitizeUrlCredentials(asText(out.path));
        return `${typeUpper}(${pushUrl ? `${method} ${pushUrl}` : method})`;
      }
      return `${typeUpper}(${asText(out.relative_path) || asText(out.hls_path) || asText(out.path) || 'stream'})`;
    }
    default:
      return typeUpper;
  }
};
