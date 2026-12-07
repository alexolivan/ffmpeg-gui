import type { TFunction } from 'i18next';

export type PhysicalDeviceKind = 'decklink' | 'v4l2' | 'alsa';
export type PhysicalDeviceDirection = 'input' | 'output';
export type PhysicalOwnerType = 'service' | 'task';

export interface PhysicalDeviceUsageEntry {
  kind: PhysicalDeviceKind;
  device: string;
  normalizedDevice: string;
  direction: PhysicalDeviceDirection;
  ownerType: PhysicalOwnerType;
  ownerId: number | string;
  ownerName: string;
  isRunning: boolean;
  isFallback?: boolean;
}

export type PhysicalDeviceUsageSeverity =
  | 'available'
  | 'own'
  | 'inactive'
  | 'unsupported_direction'
  | 'running_same'
  | 'running_opposite'
  | 'external_busy'
  | 'assigned_stopped';

export interface DecklinkDeviceCapability {
  display_name?: string;
  device_handle?: string | null;
  card_index?: number | null;
  card_label?: string | null;
  is_duplicate_name?: boolean;
  legacy_alias?: string | null;
  duplex_mode?: string;
  profile_code?: string;
  is_inactive?: boolean;
  supports_capture?: boolean;
  supports_playback?: boolean;
  connector_mapping?: string;
  sub_device_index?: number;
  num_sub_devices?: number;
}

export interface AlsaDeviceCapability {
  device?: string;
  name?: string;
  card_index?: number | null;
  card_alsa_id?: string | null;
  device_index?: number | null;
  subdevice_index?: number | null;
  busy?: boolean;
  owner_pid?: number | null;
  owner_comm?: string | null;
}

export type PhysicalDeviceCapability = DecklinkDeviceCapability & AlsaDeviceCapability;

export interface PhysicalDeviceEvaluation {
  severity: PhysicalDeviceUsageSeverity;
  ownMatch: PhysicalDeviceUsageEntry | null;
  activeSame: PhysicalDeviceUsageEntry[];
  activeOpposite: PhysicalDeviceUsageEntry[];
  stoppedMatches: PhysicalDeviceUsageEntry[];
  externalOwner?: { pid?: number | null; comm?: string | null } | null;
}

interface IoConfigLike {
  type?: string;
  device?: string;
  input1?: IoConfigLike;
  input2?: IoConfigLike;
}

interface DesktopConfigLike {
  audio_backend?: string;
  alsa_subdevice?: number | string | null;
}

export interface ProcessOrTaskLike {
  id: number | string;
  name?: string | null;
  alias?: string | null;
  status?: string | null;
  service_type?: string | null;
  desktop_config?: DesktopConfigLike | null;
  input_config?: IoConfigLike | null;
  fallback_input?: IoConfigLike | null;
  signal_watchdog?: { enabled?: boolean; reaction_mode?: string; silence_enabled?: boolean; black_enabled?: boolean; freeze_enabled?: boolean } | null;
  output_config?: IoConfigLike | null;
  config?: {
    desktop_config?: DesktopConfigLike | null;
    input_config?: IoConfigLike | null;
    fallback_input?: IoConfigLike | null;
    signal_watchdog?: { enabled?: boolean; reaction_mode?: string; silence_enabled?: boolean; black_enabled?: boolean; freeze_enabled?: boolean } | null;
    output_config?: IoConfigLike | null;
    input1?: IoConfigLike | null;
    input2?: IoConfigLike | null;
    output?: IoConfigLike | null;
  } | null;
}

export interface AlsaCardLike {
  card_id: number | string;
  card_alsa_id?: string | null;
  card_name?: string;
  card_label?: string;
  devices?: AlsaDeviceCapability[];
}

export function normalizeAlsaDeviceId(
  device: string | undefined | null,
  cardAliasMap?: Record<string, number>
): string {
  const trimmed = String(device ?? '').trim().toLowerCase();
  if (!trimmed) return '';
  if (
    trimmed === 'default' ||
    trimmed === 'sysdefault' ||
    trimmed === 'pipewire' ||
    trimmed.startsWith('default:') ||
    trimmed.startsWith('sysdefault:') ||
    trimmed.startsWith('dmix:') ||
    trimmed.startsWith('dsnoop:')
  ) {
    return '';
  }

  const match = trimmed.match(/^(?:plug)?hw:(?:card=)?([^,:\s]+)(?:,(?:dev=)?(\d+))?(?:,(\d+))?$/i);
  if (!match) return '';

  let cardPart = match[1].toLowerCase();
  if (cardPart === 'default' || cardPart === 'sysdefault') return '';
  if (cardAliasMap) {
    if (cardPart in cardAliasMap) {
      cardPart = String(cardAliasMap[cardPart]);
    } else {
      const aliasHit = Object.entries(cardAliasMap).find(([k]) => k.toLowerCase() === cardPart);
      if (aliasHit) cardPart = String(aliasHit[1]);
    }
  }
  const devPart = match[2] ?? '0';
  const subPart = match[3] ?? '0';
  return `hw:${cardPart},${devPart},${subPart}`;
}

export function normalizePhysicalDeviceId(kind: PhysicalDeviceKind, device: string | undefined | null): string {
  const trimmed = String(device ?? '').trim();
  if (!trimmed) return '';
  if (kind === 'decklink') return trimmed.toLowerCase();
  if (kind === 'alsa') return normalizeAlsaDeviceId(trimmed);
  return trimmed;
}

/**
 * Formats a human-readable DeckLink device label without exposing internal FFmpeg hardware handles.
 */
export function formatDecklinkDeviceLabel(
  deviceValue: string,
  capability?: DecklinkDeviceCapability | null,
  t?: TFunction
): string {
  const baseName = capability?.display_name ? String(capability.display_name).trim() : '';
  if (baseName) {
    if (capability?.is_duplicate_name && capability?.card_index) {
      const cardTag = t
        ? t('physicalDeviceUsage.cardTag', 'Card #{{index}}', { index: capability.card_index })
        : `Card #${capability.card_index}`;
      return `${baseName} [${cardTag}]`;
    }
    return baseName;
  }
  return String(deviceValue ?? '');
}

/**
 * Resolves a stored DeckLink device string (hardware handle or legacy display_name)
 * to the matching dropdown option value in availableDevices, or '' if unresolved.
 */
export function resolveDecklinkOptionValue(
  savedDevice: string | undefined | null,
  availableDevices: string[],
  details: Record<string, DecklinkDeviceCapability>
): string {
  const raw = String(savedDevice ?? '').trim();
  if (!raw || availableDevices.length === 0) return '';
  if (availableDevices.includes(raw)) return raw;

  const rawLower = raw.toLowerCase();
  for (const opt of availableDevices) {
    if (opt.toLowerCase() === rawLower) return opt;
    const alias = String(details[opt]?.legacy_alias ?? '').trim().toLowerCase();
    if (alias && alias === rawLower) return opt;
  }
  return '';
}

export interface DecklinkSdkCompatibility {
  status: 'not_supported' | 'mismatch' | 'compatible';
  mismatch: boolean;
  buildSdkVersion: string;
  hostDriverVersion: string;
  buildMajor: number | null;
  hostMajor: number | null;
}

/**
 * Compares the DeckLink compile support and SDK version of the selected FFmpeg build
 * against the host Desktop Video driver version using leading major version numbers.
 */
export function evaluateDecklinkSdkCompatibility(
  buildSdkVersion: string | undefined | null,
  hostDriverVersion: string | undefined | null,
  buildHasDecklink?: boolean | null
): DecklinkSdkCompatibility | null {
  const cleanBuild = String(buildSdkVersion ?? '').trim();
  const cleanHost = String(hostDriverVersion ?? '').trim();
  const hostMatch = cleanHost ? cleanHost.match(/^v?(\d+)/i) : null;
  const parsedHostMajor = hostMatch ? parseInt(hostMatch[1], 10) : NaN;
  const hostMajor = !Number.isNaN(parsedHostMajor) ? parsedHostMajor : null;

  if (buildHasDecklink === false) {
    return {
      status: 'not_supported',
      mismatch: true,
      buildSdkVersion: '',
      hostDriverVersion: cleanHost,
      buildMajor: null,
      hostMajor,
    };
  }

  if (!cleanBuild || !cleanHost) return null;

  const buildMatch = cleanBuild.match(/^v?(\d+)/i);
  if (!buildMatch || hostMajor === null) return null;

  const buildMajor = parseInt(buildMatch[1], 10);
  if (Number.isNaN(buildMajor)) return null;

  const isMismatch = buildMajor !== hostMajor;
  return {
    status: isMismatch ? 'mismatch' : 'compatible',
    mismatch: isMismatch,
    buildSdkVersion: cleanBuild,
    hostDriverVersion: cleanHost,
    buildMajor,
    hostMajor,
  };
}

function isZmqFallbackEnabledForUsage(item: ProcessOrTaskLike): boolean {
  const sw = item.signal_watchdog ?? item.config?.signal_watchdog;
  if (!sw || typeof sw !== 'object') return false;
  if (sw.enabled === false) return false;
  const swActive = Boolean(sw.silence_enabled || sw.black_enabled || sw.freeze_enabled || sw.enabled === true);
  if (!swActive || sw.reaction_mode !== 'switch_to_fallback') return false;
  const fb = item.fallback_input ?? item.config?.fallback_input;
  return Boolean(fb && typeof fb === 'object' && fb.input1?.type);
}

function collectInputConfigs(item: ProcessOrTaskLike): Array<{ ioCfg: IoConfigLike; isFallback: boolean }> {
  const results: Array<{ ioCfg: IoConfigLike; isFallback: boolean }> = [];
  const rootInput = item.input_config ?? item.config?.input_config;
  if (rootInput) {
    results.push({ ioCfg: rootInput, isFallback: false });
    if (rootInput.input1) results.push({ ioCfg: rootInput.input1, isFallback: false });
    if (rootInput.input2) results.push({ ioCfg: rootInput.input2, isFallback: false });
  }
  if (item.config?.input1) results.push({ ioCfg: item.config.input1, isFallback: false });
  if (item.config?.input2) results.push({ ioCfg: item.config.input2, isFallback: false });

  if (isZmqFallbackEnabledForUsage(item)) {
    const fbInput = item.fallback_input ?? item.config?.fallback_input;
    if (fbInput) {
      if (fbInput.input1) results.push({ ioCfg: fbInput.input1, isFallback: true });
      if (fbInput.input2) results.push({ ioCfg: fbInput.input2, isFallback: true });
    }
  }
  return results;
}

function appendBindingIfSupported(
  target: PhysicalDeviceUsageEntry[],
  seenKeys: Set<string>,
  ioCfg: IoConfigLike | null | undefined,
  direction: PhysicalDeviceDirection,
  ownerType: PhysicalOwnerType,
  ownerId: number | string,
  ownerName: string,
  isRunning: boolean,
  isFallback: boolean = false
): void {
  if (!ioCfg || typeof ioCfg !== 'object') return;
  const rawType = String(ioCfg.type ?? '').trim().toLowerCase();
  if (rawType !== 'decklink' && rawType !== 'v4l2' && rawType !== 'alsa') return;
  if (rawType === 'v4l2' && direction === 'output') return;

  const kind: PhysicalDeviceKind = rawType;
  const device = String(ioCfg.device ?? '').trim();
  const normalizedDevice = normalizePhysicalDeviceId(kind, device);
  if (!normalizedDevice) return;

  const dedupKey = `${ownerType}:${ownerId}:${direction}:${kind}:${normalizedDevice}`;
  if (seenKeys.has(dedupKey)) return;
  seenKeys.add(dedupKey);

  target.push({
    kind,
    device,
    normalizedDevice,
    direction,
    ownerType,
    ownerId,
    ownerName,
    isRunning,
    isFallback,
  });
}

/**
 * Extracts all configured DeckLink (input/output), V4L2 (input), and ALSA (input/output)
 * bindings from existing services and scheduled tasks so UI selectors can warn operators
 * before reusing an occupied physical device.
 */
export function extractPhysicalDeviceBindings(
  services: ProcessOrTaskLike[],
  tasks: ProcessOrTaskLike[],
  runningTaskIds: Set<number | string>
): PhysicalDeviceUsageEntry[] {
  const bindings: PhysicalDeviceUsageEntry[] = [];
  const seenKeys = new Set<string>();

  for (const svc of services) {
    if (!svc || svc.id === undefined || svc.id === null) continue;
    const ownerName = String(svc.alias || svc.name || `Service #${svc.id}`);
    const isRunning = String(svc.status ?? '').toLowerCase() === 'running';

    for (const { ioCfg, isFallback } of collectInputConfigs(svc)) {
      appendBindingIfSupported(bindings, seenKeys, ioCfg, 'input', 'service', svc.id, ownerName, isRunning, isFallback);
    }
    const outCfg = svc.output_config ?? svc.config?.output_config ?? svc.config?.output;
    appendBindingIfSupported(bindings, seenKeys, outCfg, 'output', 'service', svc.id, ownerName, isRunning);

    if (String(svc.service_type ?? '').toLowerCase() === 'desktop') {
      const deskCfg = svc.desktop_config ?? svc.config?.desktop_config;
      const audioBackend = String(deskCfg?.audio_backend ?? 'alsa_loopback').toLowerCase();
      if (audioBackend === 'alsa_loopback') {
        const subRaw = deskCfg?.alsa_subdevice;
        const subIdx = subRaw !== undefined && subRaw !== null && String(subRaw) !== '' ? Number(subRaw) : 0;
        const safeSub = Number.isFinite(subIdx) && subIdx >= 0 ? Math.trunc(subIdx) : 0;
        appendBindingIfSupported(
          bindings,
          seenKeys,
          { type: 'alsa', device: `hw:Loopback,0,${safeSub}` },
          'output',
          'service',
          svc.id,
          ownerName,
          isRunning
        );
      }
    }
  }

  for (const task of tasks) {
    if (!task || task.id === undefined || task.id === null) continue;
    const ownerName = String(task.alias || task.name || `Task #${task.id}`);
    const isRunning = runningTaskIds.has(task.id) || runningTaskIds.has(String(task.id));

    for (const { ioCfg, isFallback } of collectInputConfigs(task)) {
      appendBindingIfSupported(bindings, seenKeys, ioCfg, 'input', 'task', task.id, ownerName, isRunning, isFallback);
    }
    const outCfg = task.output_config ?? task.config?.output_config ?? task.config?.output;
    appendBindingIfSupported(bindings, seenKeys, outCfg, 'output', 'task', task.id, ownerName, isRunning);
  }

  return bindings;
}

/**
 * Evaluates whether selecting a specific DeckLink, V4L2, or ALSA device collides with
 * active or configured services/tasks (or kernel PCM open state for ALSA).
 */
export function evaluatePhysicalDeviceUsage(
  bindings: PhysicalDeviceUsageEntry[],
  kind: PhysicalDeviceKind,
  device: string | undefined | null,
  direction: PhysicalDeviceDirection,
  currentProcessId?: number | string | null,
  isTask: boolean = false,
  capability?: PhysicalDeviceCapability | null
): PhysicalDeviceEvaluation {
  const normalizedTarget = normalizePhysicalDeviceId(kind, device);
  if (!normalizedTarget) {
    return {
      severity: 'available',
      ownMatch: null,
      activeSame: [],
      activeOpposite: [],
      stoppedMatches: [],
      externalOwner: null,
    };
  }

  const targetKeys = new Set<string>([normalizedTarget]);
  if (kind === 'decklink' && capability) {
    const handleKey = normalizePhysicalDeviceId('decklink', capability.device_handle);
    if (handleKey) targetKeys.add(handleKey);
    const aliasKey = normalizePhysicalDeviceId('decklink', capability.legacy_alias);
    if (aliasKey) targetKeys.add(aliasKey);
  } else if (kind === 'alsa' && capability) {
    const alsaMatch = normalizedTarget.match(/^hw:[^,]+,(\d+),(\d+)$/);
    const devPart = capability.device_index ?? (alsaMatch ? Number(alsaMatch[1]) : 0);
    const subPart = capability.subdevice_index ?? (alsaMatch ? Number(alsaMatch[2]) : 0);
    if (capability.card_index !== undefined && capability.card_index !== null) {
      targetKeys.add(`hw:${capability.card_index},${devPart},${subPart}`);
    }
    if (capability.card_alsa_id) {
      targetKeys.add(`hw:${String(capability.card_alsa_id).trim().toLowerCase()},${devPart},${subPart}`);
    }
    const capDevKey = normalizeAlsaDeviceId(capability.device);
    if (capDevKey) targetKeys.add(capDevKey);
  }

  const expectedOwnerType: PhysicalOwnerType = isTask ? 'task' : 'service';
  const hasCurrentId = currentProcessId !== undefined && currentProcessId !== null && String(currentProcessId) !== '';

  let ownMatch: PhysicalDeviceUsageEntry | null = null;
  const activeSame: PhysicalDeviceUsageEntry[] = [];
  const activeOpposite: PhysicalDeviceUsageEntry[] = [];
  const stoppedMatches: PhysicalDeviceUsageEntry[] = [];

  const isFullDuplex = String(capability?.duplex_mode ?? '').toLowerCase() === 'full';

  for (const entry of bindings) {
    if (entry.kind !== kind || !targetKeys.has(entry.normalizedDevice)) continue;
    // ALSA capture (pcmYc) and playback (pcmYp) streams are independent hardware paths.
    if (kind === 'alsa' && entry.direction !== direction) continue;

    const isOwn =
      hasCurrentId &&
      entry.ownerType === expectedOwnerType &&
      String(entry.ownerId) === String(currentProcessId);

    if (isOwn) {
      if (entry.direction === direction || ownMatch === null) {
        ownMatch = entry;
      }
      continue;
    }

    if (entry.isRunning) {
      if (entry.direction === direction) {
        activeSame.push(entry);
      } else if (kind === 'decklink' && !isFullDuplex) {
        activeOpposite.push(entry);
      }
    } else {
      stoppedMatches.push(entry);
    }
  }

  const isInactive =
    kind === 'decklink' &&
    Boolean(capability?.is_inactive || String(capability?.duplex_mode ?? '').toLowerCase() === 'inactive');
  const unsupportedDirection =
    kind === 'decklink' &&
    Boolean(
      (direction === 'input' && capability?.supports_capture === false) ||
      (direction === 'output' && capability?.supports_playback === false)
    );

  const alsaCap = kind === 'alsa' ? (capability as AlsaDeviceCapability | null | undefined) : null;
  const isExternalBusy =
    kind === 'alsa' &&
    Boolean(alsaCap?.busy) &&
    activeSame.length === 0 &&
    !(ownMatch && ownMatch.isRunning);

  let severity: PhysicalDeviceUsageSeverity = 'available';
  let externalOwner: { pid?: number | null; comm?: string | null } | null = null;

  if (isInactive) {
    severity = 'inactive';
  } else if (unsupportedDirection) {
    severity = 'unsupported_direction';
  } else if (activeSame.length > 0) {
    severity = 'running_same';
  } else if (activeOpposite.length > 0) {
    severity = 'running_opposite';
  } else if (isExternalBusy) {
    severity = 'external_busy';
    externalOwner = {
      pid: alsaCap?.owner_pid ?? null,
      comm: alsaCap?.owner_comm ?? null,
    };
  } else if (stoppedMatches.length > 0) {
    severity = 'assigned_stopped';
  } else if (ownMatch !== null) {
    severity = 'own';
  }

  return {
    severity,
    ownMatch,
    activeSame,
    activeOpposite,
    stoppedMatches,
    externalOwner,
  };
}

/**
 * Formats a concise status suffix for physical I/O dropdown options.
 */
export function formatPhysicalDeviceOptionSuffix(
  evaluation: PhysicalDeviceEvaluation,
  t: TFunction,
  capability?: DecklinkDeviceCapability | null
): string {
  const mapHint = capability?.connector_mapping ? ` · ${capability.connector_mapping}` : '';

  switch (evaluation.severity) {
    case 'inactive':
      return `${mapHint} · ⛔ [${t('physicalDeviceUsage.inactive', 'Inactive')}]`;
    case 'unsupported_direction':
      return `${mapHint} · ⛔ [${t('physicalDeviceUsage.unsupportedDirection', 'Unsupported direction')}]`;
    case 'available':
      return `${mapHint} · 🟢 [${t('physicalDeviceUsage.available', 'Available')}]`;
    case 'own':
      return `${mapHint} · 🟢 [${t('physicalDeviceUsage.inUseCurrent', 'In use (this process)')}]`;
    case 'running_same': {
      const first = evaluation.activeSame[0];
      const extra = evaluation.activeSame.length > 1 ? ` (+${evaluation.activeSame.length - 1})` : '';
      const ownerTag = first.isFallback ? `${first.ownerName} (Fallback)` : first.ownerName;
      return `${mapHint} · 🔴 [${t('physicalDeviceUsage.inUseBy', 'In use by {{owner}}', { owner: `${ownerTag}${extra}` })}]`;
    }
    case 'running_opposite': {
      const first = evaluation.activeOpposite[0];
      const dirLabel =
        first.direction === 'input'
          ? t('physicalDeviceUsage.directionInput', 'Input')
          : t('physicalDeviceUsage.directionOutput', 'Output');
      const ownerTag = first.isFallback ? `${first.ownerName} (Fallback)` : first.ownerName;
      return `${mapHint} · 🟠 [${t('physicalDeviceUsage.activeOppositeBy', 'Active ({{direction}}) by {{owner}}', {
        direction: dirLabel,
        owner: ownerTag,
      })}]`;
    }
    case 'external_busy': {
      const comm = evaluation.externalOwner?.comm;
      const pid = evaluation.externalOwner?.pid;
      const procLabel = comm && pid ? `${comm} · PID ${pid}` : pid ? `PID ${pid}` : comm || '';
      const label = procLabel
        ? t('physicalDeviceUsage.externalBusyProcess', 'In use by system ({{process}})', { process: procLabel })
        : t('physicalDeviceUsage.externalBusy', 'In use by system');
      return `${mapHint} · 🔴 [${label}]`;
    }
    case 'assigned_stopped': {
      const first = evaluation.stoppedMatches[0];
      const extra = evaluation.stoppedMatches.length > 1 ? ` (+${evaluation.stoppedMatches.length - 1})` : '';
      const ownerTag = first.isFallback ? `${first.ownerName} (Fallback)` : first.ownerName;
      return `${mapHint} · 🟡 [${t('physicalDeviceUsage.assignedStoppedBy', 'Assigned (stopped): {{owner}}', {
        owner: `${ownerTag}${extra}`,
      })}]`;
    }
  }
}

/**
 * Finds the matching ALSA device capability entry from hierarchical cards,
 * matching exact strings as well as numeric <-> textual card ID aliases (e.g. hw:Loopback,1,0 <-> hw:3,1,0).
 */
export function findAlsaDeviceCapability(
  device: string | undefined | null,
  alsaCards: AlsaCardLike[]
): AlsaDeviceCapability | null {
  const raw = String(device ?? '').trim();
  if (!raw || !Array.isArray(alsaCards) || alsaCards.length === 0) return null;

  const normalized = normalizeAlsaDeviceId(raw);
  const aliasMap: Record<string, number> = {};
  for (const card of alsaCards) {
    const numId = Number(card.card_id);
    if (card.card_alsa_id && Number.isFinite(numId)) {
      aliasMap[String(card.card_alsa_id).toLowerCase()] = numId;
    }
  }
  const resolvedNormalized = normalizeAlsaDeviceId(raw, aliasMap);

  for (const card of alsaCards) {
    const devs = card.devices || [];
    for (const d of devs) {
      if (d.device === raw) {
        return {
          card_index: typeof card.card_id === 'number' ? card.card_id : Number(card.card_id),
          card_alsa_id: card.card_alsa_id ?? null,
          ...d,
        };
      }
      const dNorm = normalizeAlsaDeviceId(d.device, aliasMap);
      if (dNorm && (dNorm === normalized || dNorm === resolvedNormalized)) {
        return {
          card_index: typeof card.card_id === 'number' ? card.card_id : Number(card.card_id),
          card_alsa_id: card.card_alsa_id ?? null,
          ...d,
        };
      }
    }
  }
  return null;
}

/**
 * Summarizes how many subdevices on an ALSA sound card are free vs actively occupied.
 */
export function summarizeAlsaCardAvailability(
  card: AlsaCardLike,
  bindings: PhysicalDeviceUsageEntry[],
  direction: PhysicalDeviceDirection,
  currentProcessId?: number | string | null,
  isTask: boolean = false
): { total: number; available: number; busy: number } {
  const devs = card?.devices || [];
  let available = 0;
  let busy = 0;
  for (const d of devs) {
    const cap: AlsaDeviceCapability = {
      card_index: Number.isFinite(Number(card.card_id)) ? Number(card.card_id) : null,
      card_alsa_id: card.card_alsa_id ?? null,
      ...d,
    };
    const ev = evaluatePhysicalDeviceUsage(bindings, 'alsa', d.device, direction, currentProcessId, isTask, cap);
    if (ev.severity === 'running_same' || ev.severity === 'external_busy') {
      busy += 1;
    } else {
      available += 1;
    }
  }
  return { total: devs.length, available, busy };
}

/**
 * Picks the first free ALSA subdevice on a card (preferring completely available / own,
 * falling back to stopped-assigned, then finally the first subdevice).
 */
export function pickFirstAvailableAlsaDevice(
  devices: AlsaDeviceCapability[],
  bindings: PhysicalDeviceUsageEntry[],
  direction: PhysicalDeviceDirection,
  currentProcessId?: number | string | null,
  isTask: boolean = false,
  cardMeta?: { card_id?: number | string; card_alsa_id?: string | null }
): string {
  if (!Array.isArray(devices) || devices.length === 0) return '';

  let firstStopped = '';
  for (const d of devices) {
    const cap: AlsaDeviceCapability = {
      card_index: cardMeta?.card_id !== undefined && Number.isFinite(Number(cardMeta.card_id)) ? Number(cardMeta.card_id) : null,
      card_alsa_id: cardMeta?.card_alsa_id ?? null,
      ...d,
    };
    const ev = evaluatePhysicalDeviceUsage(bindings, 'alsa', d.device, direction, currentProcessId, isTask, cap);
    if (ev.severity === 'available' || ev.severity === 'own') {
      return d.device || '';
    }
    if (!firstStopped && ev.severity === 'assigned_stopped') {
      firstStopped = d.device || '';
    }
  }
  return firstStopped || devices[0]?.device || '';
}
