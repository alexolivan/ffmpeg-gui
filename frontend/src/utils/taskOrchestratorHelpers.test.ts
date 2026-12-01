import { describe, it, expect } from 'vitest';
import {
  formatStorageBytes,
  getOrchestratorAction,
  getOrchestratorActionStyle,
  isMediaCleanupTask,
  isServiceOrchestratorTask,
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
});
