import { CONTAINER_EXTENSION_MAP } from './mediaHelpers';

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

export const formatInputDesc = (inputCfg: unknown): string => {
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
      case 'udp':
      case 'rtp':
        return `${typeUpper}(${asText(inp.host) || '0.0.0.0'}:${asText(inp.port)})`;
      case 'ndi':
        return `${typeUpper}(${asText(inp.source_name) || asText(inp.ndi_source) || 'default'})`;
      case 'decklink':
        return `${typeUpper}(${asText(inp.device_label) || asText(inp.device) || 'device'})`;
      case 'alsa':
        return `${typeUpper}(${asText(inp.device) || 'default'})`;
      case 'pipewire':
        return `${typeUpper}(${asText(inp.sink_id) || asText(inp.device) || 'default'})`;
      case 'http_audio':
        return `${typeUpper}(${formatStreamHostMount(inp, 'http://') || 'stream'})`;
      case 'rtsp':
      case 'rtmp':
      case 'hls':
        return `${typeUpper}(${sanitizeUrlCredentials(asText(inp.url) || asText(inp.path)) || 'url'})`;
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

export const formatOutputDesc = (outputCfg: unknown): string => {
  const out = asRecord(outputCfg);
  const type = asText(out?.type);
  if (!out || !type) return 'N/A';

  const typeUpper = type.toUpperCase();
  switch (type) {
    case 'file':
      return `${typeUpper}(${formatFileOutputTarget(out)})`;
    case 'srt':
    case 'udp':
    case 'rtp':
      return `${typeUpper}(${asText(out.host) || '0.0.0.0'}:${asText(out.port)})`;
    case 'ndi':
      return `${typeUpper}(${asText(out.name) || asText(out.ndi_name) || 'ndi'})`;
    case 'decklink':
      return `${typeUpper}(${asText(out.device_label) || asText(out.device) || 'device'})`;
    case 'alsa':
      return `${typeUpper}(${asText(out.device) || 'default'})`;
    case 'pipewire':
      return `${typeUpper}(${asText(out.sink_id) || asText(out.device) || 'default'})`;
    case 'icecast':
      return `${typeUpper}(${formatStreamHostMount(out) || 'stream'})`;
    case 'whip':
      return `${typeUpper}(${sanitizeUrlCredentials(asText(out.url) || asText(out.host)) || 'url'})`;
    case 'rtsp':
    case 'rtmp':
      return `${typeUpper}(${sanitizeUrlCredentials(asText(out.url)) || 'url'})`;
    case 'hls':
      return `${typeUpper}(${asText(out.hls_stream_name) || asText(out.relative_path) || asText(out.hls_path) || asText(out.path) || 'stream'})`;
    default:
      return typeUpper;
  }
};
