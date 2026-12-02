import { describe, it, expect } from 'vitest';
import {
  formatStorageBytes,
  getActiveExecutionSignature,
  getOrchestratorAction,
  getOrchestratorActionStyle,
  hasStaleRunningTaskSnapshot,
  isMediaCleanupTask,
  isServiceOrchestratorTask,
  resolveCardExecutionState,
  validateMediaCleanupDraft,
  type MediaCleanupDraft,
} from './taskOrchestratorHelpers';

const baseDraft: MediaCleanupDraft = {
  name: 'Nightly Media Purge',
  storageId: 1,
  folderId: null,
  includeSubfolders: true,
  originFilter: 'ffmpeg_output_only',
  enableAgeRule: true,
  maxAgeHours: 168,
  enableUsageRule: false,
  maxUsagePercent: 80,
  purgeMissingRecords: true,
  dryRun: false,
};

describe('taskOrchestratorHelpers', () => {
  it('defaults omitted orchestrator action to restart for backward compatibility', () => {
    expect(getOrchestratorAction(undefined)).toBe('restart');
    expect(getOrchestratorAction({})).toBe('restart');
    expect(getOrchestratorAction({ action: 'invalid' })).toBe('restart');
    expect(getOrchestratorAction({ action: 'START' })).toBe('start');
    expect(getOrchestratorAction({ action: 'stop' })).toBe('stop');
  });

  it('returns distinct semantic styles for start, stop, and restart actions', () => {
    expect(getOrchestratorActionStyle('start').accentTextClass).toContain('emerald');
    expect(getOrchestratorActionStyle('stop').accentTextClass).toContain('amber');
    expect(getOrchestratorActionStyle('restart').accentTextClass).toContain('cyan');
  });

  it('detects service orchestrator and media cleanup tasks accurately', () => {
    expect(isServiceOrchestratorTask({ command: 'system://service_restart' })).toBe(true);
    expect(isServiceOrchestratorTask({ input_config: { type: 'service_restart' } })).toBe(true);
    expect(isMediaCleanupTask({ command: 'system://media_cleanup' })).toBe(true);
    expect(isMediaCleanupTask({ input_config: { type: 'media_cleanup' } })).toBe(true);
    expect(isMediaCleanupTask({ command: 'system://forge_build' })).toBe(false);
  });

  it('validates media cleanup rules and rejects empty rule set or out-of-range thresholds', () => {
    expect(validateMediaCleanupDraft(baseDraft)).toBeNull();
    expect(validateMediaCleanupDraft({ ...baseDraft, name: '   ' })).toBe('name_required');
    expect(validateMediaCleanupDraft({ ...baseDraft, storageId: '' })).toBe('storage_required');
    expect(
      validateMediaCleanupDraft({
        ...baseDraft,
        enableAgeRule: false,
        enableUsageRule: false,
        purgeMissingRecords: false,
      })
    ).toBe('no_rules_enabled');
    expect(
      validateMediaCleanupDraft({ ...baseDraft, enableAgeRule: true, maxAgeHours: 0 })
    ).toBe('invalid_age_hours');
    expect(
      validateMediaCleanupDraft({ ...baseDraft, enableUsageRule: true, maxUsagePercent: 100 })
    ).toBe('invalid_usage_percent');
    expect(
      validateMediaCleanupDraft({
        ...baseDraft,
        enableAgeRule: false,
        enableUsageRule: false,
        purgeMissingRecords: true,
      })
    ).toBeNull();
  });

  it('formats storage byte values cleanly', () => {
    expect(formatStorageBytes(0)).toBe('0 B');
    expect(formatStorageBytes(1024 * 1024 * 512)).toBe('512 MB');
  });

  it('builds deterministic active execution signatures', () => {
    expect(getActiveExecutionSignature([])).toBe('');
    expect(
      getActiveExecutionSignature([
        { id: 12, task_id: 2, status: 'retrying' },
        { id: 5, task_id: 1, status: 'running' },
        { id: 9, task_id: 3, status: 'finished' },
      ])
    ).toBe('12:retrying,5:running');
  });

  it('resolves card execution state using live telemetry without leaving stale running cards', () => {
    const taskWithStaleRunning = {
      id: 7,
      last_execution: { id: 100, status: 'running' },
    };
    const liveExec = { id: 100, task_id: 7, status: 'running', pid: 4321 };

    // Active while present in live taskExecutions
    expect(
      resolveCardExecutionState(taskWithStaleRunning, [liveExec], true)
    ).toEqual({ exec: liveExec, isRunning: true });

    // Once execution ends and disappears from live telemetry, isRunning must immediately be false
    expect(resolveCardExecutionState(taskWithStaleRunning, [], true)).toEqual({
      exec: taskWithStaleRunning.last_execution,
      isRunning: false,
    });

    // Before initial WS telemetry arrives, fallback preserves DB snapshot
    expect(resolveCardExecutionState(taskWithStaleRunning, [], false)).toEqual({
      exec: taskWithStaleRunning.last_execution,
      isRunning: true,
    });
  });

  it('detects stale pending/running task snapshots absent from active telemetry', () => {
    expect(
      hasStaleRunningTaskSnapshot(
        [{ id: 7, last_execution: { id: 100, status: 'running' } }],
        []
      )
    ).toBe(true);

    expect(
      hasStaleRunningTaskSnapshot(
        [{ id: 7, last_execution: { id: 100, status: 'pending' } }],
        []
      )
    ).toBe(true);

    expect(
      hasStaleRunningTaskSnapshot(
        [{ id: 7, last_execution: { id: 100, status: 'running' } }],
        [{ id: 100, task_id: 7, status: 'running' }]
      )
    ).toBe(false);

    expect(
      hasStaleRunningTaskSnapshot(
        [{ id: 7, last_execution: { id: 100, status: 'finished' } }],
        []
      )
    ).toBe(false);
  });
});
