export type OrchestratorAction = 'start' | 'stop' | 'restart';

export interface MediaCleanupDraft {
  name: string;
  storageId: string | number | null;
  folderId: string | number | null;
  includeSubfolders: boolean;
  originFilter: 'ffmpeg_output_only' | 'all';
  enableAgeRule: boolean;
  maxAgeHours: number;
  enableUsageRule: boolean;
  maxUsagePercent: number;
  purgeMissingRecords: boolean;
  dryRun: boolean;
}

export interface OrchestratorInputConfig {
  type?: string;
  action?: string;
  [key: string]: unknown;
}

export interface ScheduledTaskLike {
  command?: string | null;
  input_config?: OrchestratorInputConfig | null;
}

export function isServiceOrchestratorTask(task?: ScheduledTaskLike | null): boolean {
  return Boolean(
    task &&
      (task.command === 'system://service_restart' ||
        task.input_config?.type === 'service_restart')
  );
}

export function isMediaCleanupTask(task?: ScheduledTaskLike | null): boolean {
  return Boolean(
    task &&
      (task.command === 'system://media_cleanup' ||
        task.input_config?.type === 'media_cleanup')
  );
}

export function getOrchestratorAction(inputConfig?: OrchestratorInputConfig | null): OrchestratorAction {
  const raw = String(inputConfig?.action || 'restart')
    .trim()
    .toLowerCase();
  if (raw === 'start' || raw === 'stop' || raw === 'restart') {
    return raw;
  }
  return 'restart';
}

export interface OrchestratorActionStyle {
  action: OrchestratorAction;
  badgeClass: string;
  cardBorderClass: string;
  accentTextClass: string;
}

export function getOrchestratorActionStyle(
  action: OrchestratorAction,
  paused = false
): OrchestratorActionStyle {
  if (action === 'start') {
    return {
      action,
      badgeClass:
        'bg-emerald-500/15 text-emerald-400 border border-emerald-500/30',
      cardBorderClass: paused
        ? 'border border-emerald-500/20 rounded-xl bg-emerald-500/[0.01] px-3 my-1 hover:bg-emerald-500/[0.03]'
        : 'border border-emerald-500/30 rounded-xl bg-emerald-500/[0.02] px-3 my-1 shadow-sm shadow-emerald-500/5 hover:bg-emerald-500/[0.05]',
      accentTextClass: 'text-emerald-400',
    };
  }
  if (action === 'stop') {
    return {
      action,
      badgeClass: 'bg-amber-500/15 text-amber-400 border border-amber-500/30',
      cardBorderClass: paused
        ? 'border border-amber-500/20 rounded-xl bg-amber-500/[0.01] px-3 my-1 hover:bg-amber-500/[0.03]'
        : 'border border-amber-500/30 rounded-xl bg-amber-500/[0.02] px-3 my-1 shadow-sm shadow-amber-500/5 hover:bg-amber-500/[0.05]',
      accentTextClass: 'text-amber-400',
    };
  }
  return {
    action: 'restart',
    badgeClass: 'bg-cyan-500/15 text-cyan-400 border border-cyan-500/30',
    cardBorderClass: paused
      ? 'border border-cyan-500/20 rounded-xl bg-cyan-500/[0.01] px-3 my-1 hover:bg-cyan-500/[0.03]'
      : 'border border-cyan-500/30 rounded-xl bg-cyan-500/[0.02] px-3 my-1 shadow-sm shadow-cyan-500/5 hover:bg-cyan-500/[0.05]',
    accentTextClass: 'text-cyan-400',
  };
}

export type MediaCleanupValidationErrorCode =
  | 'name_required'
  | 'storage_required'
  | 'no_rules_enabled'
  | 'invalid_age_hours'
  | 'invalid_usage_percent';

export function validateMediaCleanupDraft(
  draft: MediaCleanupDraft
): MediaCleanupValidationErrorCode | null {
  if (!draft.name || !draft.name.trim()) {
    return 'name_required';
  }
  if (
    draft.storageId === null ||
    draft.storageId === undefined ||
    String(draft.storageId).trim() === ''
  ) {
    return 'storage_required';
  }
  if (
    !draft.enableAgeRule &&
    !draft.enableUsageRule &&
    !draft.purgeMissingRecords
  ) {
    return 'no_rules_enabled';
  }
  if (
    draft.enableAgeRule &&
    (!Number.isFinite(draft.maxAgeHours) || draft.maxAgeHours < 1)
  ) {
    return 'invalid_age_hours';
  }
  if (
    draft.enableUsageRule &&
    (!Number.isFinite(draft.maxUsagePercent) ||
      draft.maxUsagePercent < 10 ||
      draft.maxUsagePercent > 99)
  ) {
    return 'invalid_usage_percent';
  }
  return null;
}

export function formatStorageBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let idx = 0;
  let val = bytes;
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx += 1;
  }
  return `${val >= 10 || idx === 0 ? val.toFixed(0) : val.toFixed(1)} ${units[idx]}`;
}

export interface TaskExecutionLike {
  id: number;
  task_id?: number;
  status?: string | null;
  pid?: number | null;
  cpu?: number | null;
  ram?: number | null;
  fps?: string | null;
  bitrate?: string | null;
  speed?: string | null;
  retry_count?: number;
  started_at?: string | null;
  stopped_at?: string | null;
  exit_code?: number | null;
  error_message?: string | null;
}

export interface TaskSnapshotLike {
  id: number;
  last_execution?: TaskExecutionLike | null;
}

const ACTIVE_EXEC_STATUSES = new Set(['running', 'retrying']);
const PENDING_OR_ACTIVE_EXEC_STATUSES = new Set(['pending', 'running', 'retrying']);

export function getActiveExecutionSignature(
  taskExecutions: ReadonlyArray<TaskExecutionLike>
): string {
  return taskExecutions
    .filter((e) => e.status && ACTIVE_EXEC_STATUSES.has(e.status))
    .map((e) => `${e.id}:${e.status}`)
    .sort()
    .join(',');
}

export function resolveCardExecutionState(
  task: TaskSnapshotLike,
  taskExecutions: ReadonlyArray<TaskExecutionLike>,
  hasLiveTelemetry: boolean
): { exec: TaskExecutionLike | null; isRunning: boolean } {
  const liveExec = taskExecutions.find(
    (e) =>
      e.task_id === task.id &&
      Boolean(e.status && ACTIVE_EXEC_STATUSES.has(e.status))
  );
  if (liveExec) {
    return { exec: liveExec, isRunning: true };
  }
  const fallbackExec = task.last_execution ?? null;
  const fallbackActive = Boolean(
    fallbackExec?.status && ACTIVE_EXEC_STATUSES.has(fallbackExec.status)
  );
  return {
    exec: fallbackExec,
    isRunning: hasLiveTelemetry ? false : fallbackActive,
  };
}

export function hasStaleRunningTaskSnapshot(
  tasks: ReadonlyArray<TaskSnapshotLike>,
  taskExecutions: ReadonlyArray<TaskExecutionLike>
): boolean {
  const activeTaskIds = new Set(
    taskExecutions
      .filter((e) => e.status && ACTIVE_EXEC_STATUSES.has(e.status) && e.task_id !== undefined)
      .map((e) => e.task_id)
  );
  return tasks.some((t) => {
    const st = t.last_execution?.status;
    return Boolean(st && PENDING_OR_ACTIVE_EXEC_STATUSES.has(st) && !activeTaskIds.has(t.id));
  });
}

