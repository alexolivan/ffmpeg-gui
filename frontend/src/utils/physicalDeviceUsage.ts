import type { TFunction } from 'i18next';

export type PhysicalDeviceKind = 'decklink' | 'v4l2';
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
}

export type PhysicalDeviceUsageSeverity =
  | 'available'
  | 'own'
  | 'inactive'
  | 'unsupported_direction'
  | 'running_same'
  | 'running_opposite'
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

export interface PhysicalDeviceEvaluation {
  severity: PhysicalDeviceUsageSeverity;
  ownMatch: PhysicalDeviceUsageEntry | null;
  activeSame: PhysicalDeviceUsageEntry[];
  activeOpposite: PhysicalDeviceUsageEntry[];
  stoppedMatches: PhysicalDeviceUsageEntry[];
}

interface IoConfigLike {
  type?: string;
  device?: string;
  input1?: IoConfigLike;
  input2?: IoConfigLike;
}

export interface ProcessOrTaskLike {
  id: number | string;
  name?: string | null;
  alias?: string | null;
  status?: string | null;
  input_config?: IoConfigLike | null;
  output_config?: IoConfigLike | null;
  config?: {
    input_config?: IoConfigLike | null;
    output_config?: IoConfigLike | null;
    input1?: IoConfigLike | null;
    input2?: IoConfigLike | null;
    output?: IoConfigLike | null;
  } | null;
}

export function normalizePhysicalDeviceId(kind: PhysicalDeviceKind, device: string | undefined | null): string {
  const trimmed = String(device ?? '').trim();
  if (!trimmed) return '';
  return kind === 'decklink' ? trimmed.toLowerCase() : trimmed;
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

function collectInputConfigs(item: ProcessOrTaskLike): IoConfigLike[] {
  const results: IoConfigLike[] = [];
  const rootInput = item.input_config ?? item.config?.input_config;
  if (rootInput) {
    results.push(rootInput);
    if (rootInput.input1) results.push(rootInput.input1);
    if (rootInput.input2) results.push(rootInput.input2);
  }
  if (item.config?.input1) results.push(item.config.input1);
  if (item.config?.input2) results.push(item.config.input2);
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
  isRunning: boolean
): void {
  if (!ioCfg || typeof ioCfg !== 'object') return;
  const rawType = String(ioCfg.type ?? '').trim().toLowerCase();
  if (rawType !== 'decklink' && rawType !== 'v4l2') return;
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
  });
}

/**
 * Extracts all configured DeckLink (input/output) and V4L2 (input) bindings
 * from existing services and scheduled tasks so UI selectors can warn operators
 * before reusing an occupied physical connector.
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

    for (const inCfg of collectInputConfigs(svc)) {
      appendBindingIfSupported(bindings, seenKeys, inCfg, 'input', 'service', svc.id, ownerName, isRunning);
    }
    const outCfg = svc.output_config ?? svc.config?.output_config ?? svc.config?.output;
    appendBindingIfSupported(bindings, seenKeys, outCfg, 'output', 'service', svc.id, ownerName, isRunning);
  }

  for (const task of tasks) {
    if (!task || task.id === undefined || task.id === null) continue;
    const ownerName = String(task.alias || task.name || `Task #${task.id}`);
    const isRunning = runningTaskIds.has(task.id) || runningTaskIds.has(String(task.id));

    for (const inCfg of collectInputConfigs(task)) {
      appendBindingIfSupported(bindings, seenKeys, inCfg, 'input', 'task', task.id, ownerName, isRunning);
    }
    const outCfg = task.output_config ?? task.config?.output_config ?? task.config?.output;
    appendBindingIfSupported(bindings, seenKeys, outCfg, 'output', 'task', task.id, ownerName, isRunning);
  }

  return bindings;
}

/**
 * Evaluates whether selecting a specific DeckLink or V4L2 device collides with
 * active or configured services/tasks.
 */
export function evaluatePhysicalDeviceUsage(
  bindings: PhysicalDeviceUsageEntry[],
  kind: PhysicalDeviceKind,
  device: string | undefined | null,
  direction: PhysicalDeviceDirection,
  currentProcessId?: number | string | null,
  isTask: boolean = false,
  capability?: DecklinkDeviceCapability | null
): PhysicalDeviceEvaluation {
  const normalizedTarget = normalizePhysicalDeviceId(kind, device);
  if (!normalizedTarget) {
    return {
      severity: 'available',
      ownMatch: null,
      activeSame: [],
      activeOpposite: [],
      stoppedMatches: [],
    };
  }

  const targetKeys = new Set<string>([normalizedTarget]);
  if (kind === 'decklink' && capability) {
    const handleKey = normalizePhysicalDeviceId('decklink', capability.device_handle);
    if (handleKey) targetKeys.add(handleKey);
    const aliasKey = normalizePhysicalDeviceId('decklink', capability.legacy_alias);
    if (aliasKey) targetKeys.add(aliasKey);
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

  const isInactive = Boolean(capability?.is_inactive || String(capability?.duplex_mode ?? '').toLowerCase() === 'inactive');
  const unsupportedDirection =
    kind === 'decklink' &&
    Boolean(
      (direction === 'input' && capability?.supports_capture === false) ||
      (direction === 'output' && capability?.supports_playback === false)
    );

  let severity: PhysicalDeviceUsageSeverity = 'available';
  if (isInactive) {
    severity = 'inactive';
  } else if (unsupportedDirection) {
    severity = 'unsupported_direction';
  } else if (activeSame.length > 0) {
    severity = 'running_same';
  } else if (activeOpposite.length > 0) {
    severity = 'running_opposite';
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
      return `${mapHint} · 🔴 [${t('physicalDeviceUsage.inUseBy', 'In use by {{owner}}', { owner: `${first.ownerName}${extra}` })}]`;
    }
    case 'running_opposite': {
      const first = evaluation.activeOpposite[0];
      const dirLabel =
        first.direction === 'input'
          ? t('physicalDeviceUsage.directionInput', 'Input')
          : t('physicalDeviceUsage.directionOutput', 'Output');
      return `${mapHint} · 🟠 [${t('physicalDeviceUsage.activeOppositeBy', 'Active ({{direction}}) by {{owner}}', {
        direction: dirLabel,
        owner: first.ownerName,
      })}]`;
    }
    case 'assigned_stopped': {
      const first = evaluation.stoppedMatches[0];
      const extra = evaluation.stoppedMatches.length > 1 ? ` (+${evaluation.stoppedMatches.length - 1})` : '';
      return `${mapHint} · 🟡 [${t('physicalDeviceUsage.assignedStoppedBy', 'Assigned (stopped): {{owner}}', {
        owner: `${first.ownerName}${extra}`,
      })}]`;
    }
  }
}
