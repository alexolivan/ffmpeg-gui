export interface ResourceFilterState {
  query: string;
  category: string;
  inputType: string;
  outputType: string;
  scheduleType?: string;
}

export const DEFAULT_RESOURCE_FILTER_STATE: ResourceFilterState = {
  query: '',
  category: 'all',
  inputType: 'all',
  outputType: 'all',
  scheduleType: 'all',
};

const IO_TYPE_ALIASES: Record<string, string> = {
  x11grab: 'desktop',
  pipewire_hub: 'pipewire',
  lavfi_video: 'lavfi',
  lavfi_audio: 'lavfi',
  lavfi: 'lavfi',
  http_audio: 'http',
  icecast_server: 'icecast',
};

/** Normalize synonymous FFmpeg input/output protocol identifiers into filter buckets. */
export function normalizeIoType(raw?: string | null): string | null {
  if (!raw || typeof raw !== 'string') return null;
  const cleaned = raw.trim().toLowerCase();
  if (!cleaned) return null;
  return IO_TYPE_ALIASES[cleaned] || cleaned;
}

/** Extract normalized input protocol types from nested (input1/input2) or legacy flat configs. */
export function extractInputTypes(inputConfig: any): string[] {
  if (!inputConfig || typeof inputConfig !== 'object') return [];
  const types: string[] = [];

  const pushNormalized = (raw?: string | null) => {
    const norm = normalizeIoType(raw);
    if (norm && !types.includes(norm)) {
      types.push(norm);
    }
  };

  if (inputConfig.input1 && typeof inputConfig.input1 === 'object') {
    pushNormalized(inputConfig.input1.type);
    if (inputConfig.use_secondary_input && inputConfig.input2 && typeof inputConfig.input2 === 'object') {
      pushNormalized(inputConfig.input2.type);
    }
  } else {
    pushNormalized(inputConfig.type);
  }

  return types;
}

/** Extract the normalized output protocol type from an output_config object. */
export function extractOutputType(outputConfig: any): string | null {
  if (!outputConfig || typeof outputConfig !== 'object') return null;
  return normalizeIoType(outputConfig.type);
}

/** Resolve canonical service category key used for category filter pills. */
export function getServiceCategory(proc: any): string {
  return String(proc?.service_type || 'ffmpeg_stream');
}

/** Resolve canonical task category key matching ScheduledTasks subtypes. */
export function getTaskCategory(task: any): string {
  if (task?.is_system) return 'system';
  const cmd = task?.command;
  const inType = task?.input_config?.type;
  if (cmd === 'system://service_restart' || inType === 'service_restart') return 'service_restart';
  if (cmd === 'system://media_cleanup' || inType === 'media_cleanup') return 'media_cleanup';
  if (cmd === 'system://forge_build' || inType === 'forge_build') return 'forge_build';
  return 'ffmpeg';
}

/** Count items per category using the supplied classifier function. */
export function computeCategoryCounts<T>(items: T[], getCategory: (item: T) => string): Record<string, number> {
  const counts: Record<string, number> = {};
  for (const item of items) {
    const cat = getCategory(item);
    counts[cat] = (counts[cat] || 0) + 1;
  }
  return counts;
}

function getEffectiveInputConfig(item: any): any {
  return item?.input_config || item?.config?.input_config;
}

function getEffectiveOutputConfig(item: any): any {
  return item?.output_config || item?.config?.output_config;
}

function getEffectiveFallbackConfig(item: any): any {
  return item?.fallback_input || item?.config?.fallback_input;
}

/** Collect sorted unique normalized input & output types present across FFmpeg entries. */
export function collectAvailableIoTypes<T>(
  items: T[],
  isFfmpeg: (item: T) => boolean
): { inputTypes: string[]; outputTypes: string[] } {
  const inSet = new Set<string>();
  const outSet = new Set<string>();

  for (const item of items) {
    if (!isFfmpeg(item)) continue;
    for (const t of extractInputTypes(getEffectiveInputConfig(item))) {
      inSet.add(t);
    }
    const outT = extractOutputType(getEffectiveOutputConfig(item));
    if (outT) outSet.add(outT);
  }

  return {
    inputTypes: Array.from(inSet).sort(),
    outputTypes: Array.from(outSet).sort(),
  };
}

function collectEndpointSearchTokens(node: any, out: string[]): void {
  if (!node || typeof node !== 'object') return;
  const fields = [
    'type',
    'device',
    'host',
    'port',
    'path',
    'path_id',
    'name',
    'sink_id',
    'streamid',
    'icecast_mount',
    'url',
    'pattern',
    'display_num',
    'format_code',
    'resolution',
  ];
  for (const f of fields) {
    const v = node[f];
    if (v !== undefined && v !== null && String(v).trim() !== '') {
      out.push(String(v));
    }
  }
  if (node.input1 && typeof node.input1 === 'object') {
    collectEndpointSearchTokens(node.input1, out);
  }
  if (node.input2 && typeof node.input2 === 'object') {
    collectEndpointSearchTokens(node.input2, out);
  }
}

function matchesSearchQuery(item: any, rawQuery: string, extraTokens: string[] = []): boolean {
  const q = rawQuery.trim().toLowerCase();
  if (!q) return true;

  const tokens: string[] = [];
  if (item?.id !== undefined && item?.id !== null) {
    tokens.push(String(item.id), `#${item.id}`);
  }
  if (item?.name) tokens.push(String(item.name));
  if (item?.alias) tokens.push(String(item.alias));
  for (const t of extraTokens) {
    if (t) tokens.push(t);
  }
  collectEndpointSearchTokens(getEffectiveInputConfig(item), tokens);
  collectEndpointSearchTokens(getEffectiveOutputConfig(item), tokens);
  collectEndpointSearchTokens(getEffectiveFallbackConfig(item), tokens);

  return tokens.some((tok) => tok.toLowerCase().includes(q));
}

/** Return true if any non-default filter is active. */
export function hasActiveResourceFilters(state: ResourceFilterState): boolean {
  return Boolean(
    state.query.trim() !== '' ||
      state.category !== 'all' ||
      state.inputType !== 'all' ||
      state.outputType !== 'all' ||
      (state.scheduleType && state.scheduleType !== 'all')
  );
}

/** Filter services by search query, service type category, and FFmpeg input/output types. */
export function filterServices<T extends Record<string, any>>(
  services: T[],
  state: ResourceFilterState
): T[] {
  const activeCat = state.category || 'all';
  const activeIn = state.inputType || 'all';
  const activeOut = state.outputType || 'all';
  const query = state.query || '';

  return services.filter((svc) => {
    const cat = getServiceCategory(svc);
    if (activeCat !== 'all' && cat !== activeCat) return false;

    if (activeIn !== 'all') {
      if (cat !== 'ffmpeg_stream') return false;
      const inTypes = extractInputTypes(getEffectiveInputConfig(svc));
      if (!inTypes.includes(activeIn)) return false;
    }

    if (activeOut !== 'all') {
      if (cat !== 'ffmpeg_stream') return false;
      const outType = extractOutputType(getEffectiveOutputConfig(svc));
      if (outType !== activeOut) return false;
    }

    const extra: string[] = [cat];
    const targetUrl = svc?.kiosk_url || svc?.config?.kiosk_config?.url;
    if (targetUrl) extra.push(String(targetUrl));
    if (!matchesSearchQuery(svc, query, extra)) return false;

    return true;
  });
}

/** Filter scheduled tasks by search query, task subtype, schedule mode, and FFmpeg input/output types. */
export function filterTasks<T extends Record<string, any>>(
  tasks: T[],
  state: ResourceFilterState
): T[] {
  const activeCat = state.category || 'all';
  const activeIn = state.inputType || 'all';
  const activeOut = state.outputType || 'all';
  const activeSched = state.scheduleType || 'all';
  const query = state.query || '';

  return tasks.filter((task) => {
    const cat = getTaskCategory(task);
    if (activeCat !== 'all' && cat !== activeCat) return false;

    if (activeSched !== 'all' && String(task?.schedule_type || '') !== activeSched) {
      return false;
    }

    if (activeIn !== 'all') {
      if (cat !== 'ffmpeg') return false;
      const inTypes = extractInputTypes(getEffectiveInputConfig(task));
      if (!inTypes.includes(activeIn)) return false;
    }

    if (activeOut !== 'all') {
      if (cat !== 'ffmpeg') return false;
      const outType = extractOutputType(getEffectiveOutputConfig(task));
      if (outType !== activeOut) return false;
    }

    const extra: string[] = [
      cat,
      task?.command ? String(task.command) : '',
      task?.schedule_cron ? String(task.schedule_cron) : '',
    ];
    if (!matchesSearchQuery(task, query, extra)) return false;

    return true;
  });
}

/** Load persisted filter state safely from sessionStorage, falling back to defaults. */
export function loadFilterState(storageKey: string): ResourceFilterState {
  try {
    if (typeof window === 'undefined' || !window.sessionStorage) {
      return { ...DEFAULT_RESOURCE_FILTER_STATE };
    }
    const raw = window.sessionStorage.getItem(storageKey);
    if (!raw) return { ...DEFAULT_RESOURCE_FILTER_STATE };
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object') return { ...DEFAULT_RESOURCE_FILTER_STATE };
    return {
      query: typeof parsed.query === 'string' ? parsed.query : '',
      category: typeof parsed.category === 'string' ? parsed.category : 'all',
      inputType: typeof parsed.inputType === 'string' ? parsed.inputType : 'all',
      outputType: typeof parsed.outputType === 'string' ? parsed.outputType : 'all',
      scheduleType: typeof parsed.scheduleType === 'string' ? parsed.scheduleType : 'all',
    };
  } catch {
    return { ...DEFAULT_RESOURCE_FILTER_STATE };
  }
}

/** Persist filter state safely into sessionStorage. */
export function saveFilterState(storageKey: string, state: ResourceFilterState): void {
  try {
    if (typeof window === 'undefined' || !window.sessionStorage) return;
    window.sessionStorage.setItem(storageKey, JSON.stringify(state));
  } catch {
    // Ignore storage quota or private-mode access errors
  }
}
