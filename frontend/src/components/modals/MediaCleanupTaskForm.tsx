import React, { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { SearchableSelect } from '../common/SearchableSelect';
import { DateTime24hPicker } from '../common/DateTime24hPicker';
import { CronPreviewHint } from '../common/CronPreviewHint';
import { getNextNightlyDatetimeLocal } from '../../utils/forgeBuildHelpers';
import { localDatetimeInputToUtcIso, utcIsoToLocalDatetimeInput } from '../../utils/dateTimeFormat';
import {
  formatStorageBytes,
  validateMediaCleanupDraft,
} from '../../utils/taskOrchestratorHelpers';
import type { EdgePermissionsSummary } from '../../utils/permissions';

export interface MediaCleanupInitialConfig {
  id?: number;
  name?: string;
  alias?: string | null;
  is_active?: boolean;
  schedule_type?: string;
  schedule_cron?: string | null;
  schedule_datetime?: string | null;
  input_config?: {
    type?: string;
    storage_id?: number | string | null;
    folder_id?: number | string | null;
    include_subfolders?: boolean;
    origin_filter?: string;
    max_age_hours?: number | null;
    max_usage_percent?: number | null;
    purge_missing_records?: boolean;
    dry_run?: boolean;
  } | null;
}

export interface MediaCleanupTaskPayload {
  name: string;
  alias: string | null;
  is_active: boolean;
  command: string;
  input_config: Record<string, unknown>;
  output_config: Record<string, unknown>;
  codec_config: Record<string, unknown>;
  filter_config: null;
  ffmpeg_build_id: null;
  schedule_type: string;
  schedule_cron: string | null;
  schedule_datetime: string | null;
  duration_type: string;
  duration_seconds: null;
  duration_end_time: null;
  retry_policy: null;
  allow_auto_start_deps: boolean;
  allow_auto_stop_deps: boolean;
}

export interface MediaCleanupTaskFormProps {
  API: string;
  initialConfig?: MediaCleanupInitialConfig | null;
  permissions?: EdgePermissionsSummary | null;
  onCancel: () => void;
  onSubmit: (taskPayload: MediaCleanupTaskPayload) => Promise<void>;
}

interface MediaStorageOption {
  id: number;
  name: string;
  path: string;
  total_bytes?: number;
  free_bytes?: number;
  used_bytes?: number;
  used_percent?: number;
}

interface MediaFolderOption {
  id: number;
  storage_id: number;
  name: string;
  relative_dir: string;
  is_system?: boolean;
  is_owner_folder?: boolean;
  visibility?: string;
}

export const MediaCleanupTaskForm: React.FC<MediaCleanupTaskFormProps> = ({
  API,
  initialConfig,
  permissions,
  onCancel,
  onSubmit,
}) => {
  const { t } = useTranslation();
  const isEditing = Boolean(initialConfig && initialConfig.id);
  const inputCfg = initialConfig?.input_config || {};
  const isOwner = permissions?.is_owner !== false;

  const [name, setName] = useState<string>(initialConfig?.name || '');
  const [alias, setAlias] = useState<string>(initialConfig?.alias || '');
  const [storageId, setStorageId] = useState<string>(
    inputCfg.storage_id !== undefined && inputCfg.storage_id !== null
      ? String(inputCfg.storage_id)
      : ''
  );
  const [folderId, setFolderId] = useState<string>(
    inputCfg.folder_id !== undefined && inputCfg.folder_id !== null
      ? String(inputCfg.folder_id)
      : ''
  );
  const [includeSubfolders, setIncludeSubfolders] = useState<boolean>(
    inputCfg.include_subfolders !== undefined ? Boolean(inputCfg.include_subfolders) : true
  );
  const [originFilter, setOriginFilter] = useState<'ffmpeg_output_only' | 'all'>(
    inputCfg.origin_filter === 'all' ? 'all' : 'ffmpeg_output_only'
  );
  const [enableAgeRule, setEnableAgeRule] = useState<boolean>(
    isEditing
      ? inputCfg.max_age_hours !== undefined && inputCfg.max_age_hours !== null
      : true
  );
  const [maxAgeHours, setMaxAgeHours] = useState<number>(
    inputCfg.max_age_hours !== undefined && inputCfg.max_age_hours !== null
      ? Number(inputCfg.max_age_hours)
      : 168
  );
  const [enableUsageRule, setEnableUsageRule] = useState<boolean>(
    inputCfg.max_usage_percent !== undefined && inputCfg.max_usage_percent !== null
  );
  const [maxUsagePercent, setMaxUsagePercent] = useState<number>(
    inputCfg.max_usage_percent !== undefined && inputCfg.max_usage_percent !== null
      ? Number(inputCfg.max_usage_percent)
      : 80
  );
  const [purgeMissingRecords, setPurgeMissingRecords] = useState<boolean>(
    inputCfg.purge_missing_records !== undefined ? Boolean(inputCfg.purge_missing_records) : true
  );
  const [dryRun, setDryRun] = useState<boolean>(
    inputCfg.dry_run !== undefined ? Boolean(inputCfg.dry_run) : false
  );

  // Scheduling
  const [isActive, setIsActive] = useState<boolean>(
    initialConfig?.is_active !== undefined ? Boolean(initialConfig.is_active) : true
  );
  const [scheduleType, setScheduleType] = useState<string>(
    initialConfig?.schedule_type || 'recurring'
  );
  const [scheduleCron, setScheduleCron] = useState<string>(
    initialConfig?.schedule_cron || '30 3 * * *'
  );
  const [scheduleDatetime, setScheduleDatetime] = useState<string>(() => {
    if (initialConfig?.schedule_datetime) {
      return utcIsoToLocalDatetimeInput(initialConfig.schedule_datetime);
    }
    return getNextNightlyDatetimeLocal(3, 30);
  });

  const [storages, setStorages] = useState<MediaStorageOption[]>([]);
  const [folders, setFolders] = useState<MediaFolderOption[]>([]);
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [validationError, setValidationError] = useState<string | null>(null);

  useEffect(() => {
    let mounted = true;
    fetch(`${API}/api/media/storages`)
      .then((res) => (res.ok ? res.json() : []))
      .then((data) => {
        if (!mounted || !Array.isArray(data)) return;
        setStorages(data);
        if (!storageId && data.length > 0) {
          setStorageId(String(data[0].id));
        }
      })
      .catch((err) => console.error('Failed loading media storages:', err));
    return () => {
      mounted = false;
    };
  }, [API, storageId]);

  useEffect(() => {
    let mounted = true;
    if (!storageId) {
      return () => {
        mounted = false;
      };
    }
    fetch(`${API}/api/media/folders?storage_id=${encodeURIComponent(storageId)}`)
      .then((res) => (res.ok ? res.json() : []))
      .then((data) => {
        if (!mounted || !Array.isArray(data)) return;
        const allowed = isOwner
          ? data
          : data.filter((f: MediaFolderOption) => !f.is_owner_folder);
        setFolders(allowed);
      })
      .catch((err) => console.error('Failed loading media folders:', err));
    return () => {
      mounted = false;
    };
  }, [API, storageId, isOwner]);

  const selectedStorage = useMemo(
    () => storages.find((s) => String(s.id) === String(storageId)) || null,
    [storages, storageId]
  );

  const selectedFolder = useMemo(
    () => folders.find((f) => String(f.id) === String(folderId)) || null,
    [folders, folderId]
  );

  const handleStorageChange = (val: string) => {
    setStorageId(val);
    setFolderId('');
    setFolders([]);
    setValidationError(null);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const errCode = validateMediaCleanupDraft({
      name,
      storageId,
      folderId: folderId || null,
      includeSubfolders,
      originFilter,
      enableAgeRule,
      maxAgeHours,
      enableUsageRule,
      maxUsagePercent,
      purgeMissingRecords,
      dryRun,
    });

    if (errCode) {
      const errorMessages: Record<string, string> = {
        name_required: t('common.nameRequired', 'Task name is required.'),
        storage_required: t('tasks.mediaCleanup.storageRequired', 'Please select a target Media Storage.'),
        no_rules_enabled: t(
          'tasks.mediaCleanup.noRulesEnabled',
          'Enable at least one cleanup rule: max age, disk usage threshold, or orphan record purge.'
        ),
        invalid_age_hours: t('tasks.mediaCleanup.invalidAgeHours', 'Max age must be at least 1 hour.'),
        invalid_usage_percent: t(
          'tasks.mediaCleanup.invalidUsagePercent',
          'Disk usage threshold must be between 10% and 99%.'
        ),
      };
      setValidationError(errorMessages[errCode] || errCode);
      return;
    }

    let normalizedScheduleIso: string | null = null;
    if (scheduleType === 'one_shot') {
      normalizedScheduleIso = localDatetimeInputToUtcIso(scheduleDatetime);
      if (!normalizedScheduleIso) {
        setValidationError(
          t('tasks.invalidScheduleDateTime', 'Enter a valid target date (year 2024–2099) and 24-hour time.')
        );
        return;
      }
    }

    setIsSubmitting(true);
    setValidationError(null);

    const payload = {
      name: name.trim(),
      alias: alias.trim() ? alias.trim() : null,
      is_active: scheduleType === 'manual' ? true : isActive,
      command: 'system://media_cleanup',
      input_config: {
        type: 'media_cleanup',
        storage_id: Number(storageId),
        folder_id: folderId ? Number(folderId) : null,
        include_subfolders: folderId ? includeSubfolders : true,
        origin_filter: originFilter,
        max_age_hours: enableAgeRule ? Math.max(1, Math.round(maxAgeHours)) : null,
        max_usage_percent: enableUsageRule
          ? Math.min(99, Math.max(10, Math.round(maxUsagePercent)))
          : null,
        purge_missing_records: purgeMissingRecords,
        dry_run: dryRun,
      },
      output_config: {},
      codec_config: {},
      filter_config: null,
      ffmpeg_build_id: null,
      schedule_type: scheduleType,
      schedule_cron: scheduleType === 'recurring' ? scheduleCron.trim() : null,
      schedule_datetime: normalizedScheduleIso,
      duration_type: 'input_dependent',
      duration_seconds: null,
      duration_end_time: null,
      retry_policy: null,
      allow_auto_start_deps: false,
      allow_auto_stop_deps: false,
    };

    try {
      await onSubmit(payload);
    } catch (err: unknown) {
      setValidationError(err instanceof Error ? err.message : 'Failed to save task');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-4 overflow-y-auto max-h-[80vh] p-1 pr-2">
      {validationError && (
        <div className="p-3 bg-red-500/10 border border-red-500/30 rounded-xl text-red-400 text-xs font-semibold">
          ⚠ {validationError}
        </div>
      )}

      {/* General Information */}
      <div className="glass-card p-3 rounded-xl border border-[var(--glass-border)] bg-[var(--bg-card)]/40 space-y-3">
        <div className="flex items-center gap-2">
          <span className="w-2 h-2 rounded-full bg-emerald-400" />
          <h4 className="text-xs font-bold uppercase tracking-wider text-[var(--text-primary)]">
            {t('common.general', 'General Configuration')}
          </h4>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          <div className="md:col-span-2 space-y-1">
            <label className="text-[11px] font-bold uppercase text-[var(--text-secondary)] tracking-wider">
              {t('common.name', 'Task Name')} *
            </label>
            <input
              type="text"
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={t('tasks.mediaCleanup.namePlaceholder', 'e.g. Nightly Recordings Retention')}
              className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-2 text-xs text-[var(--text-primary)] focus:border-brand-lime outline-none"
            />
          </div>

          <div className="space-y-1">
            <label className="text-[11px] font-bold uppercase text-[var(--text-secondary)] tracking-wider">
              {t('settings.lcdAlias', 'LCD Alias')}
            </label>
            <input
              type="text"
              maxLength={12}
              value={alias}
              onChange={(e) => setAlias(e.target.value)}
              placeholder="CLEAN-REC"
              className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-2 text-xs font-mono text-[var(--text-primary)] focus:border-brand-lime outline-none uppercase"
            />
          </div>
        </div>
      </div>

      {/* Target Scope: Storage & Folder */}
      <div className="glass-card p-3 rounded-xl border border-[var(--glass-border)] space-y-3">
        <div className="flex items-center gap-2">
          <span className="w-2 h-2 rounded-full bg-brand-lime" />
          <h4 className="text-xs font-bold uppercase tracking-wider text-[var(--text-primary)]">
            {t('tasks.mediaCleanup.scopeTitle', 'Cleanup Scope & Origin Filter')}
          </h4>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div className="space-y-1">
            <label className="text-[11px] font-bold uppercase text-[var(--text-secondary)] tracking-wider block">
              {t('tasks.mediaCleanup.storageLabel', 'Media Storage Volume')} *
            </label>
            <SearchableSelect
              accent="lime"
              buttonClassName="px-3 py-2"
              value={storageId}
              onChange={handleStorageChange}
              disabled={storages.length === 0}
              placeholder={t('tasks.mediaCleanup.noMediaStorages', 'No media storages configured')}
              options={storages.map((s) => ({
                value: String(s.id),
                label: `${s.name} (${s.path})`,
              }))}
            />
          </div>

          <div className="space-y-1">
            <label className="text-[11px] font-bold uppercase text-[var(--text-secondary)] tracking-wider block">
              {t('tasks.mediaCleanup.folderLabel', 'Target Folder')}
            </label>
            <SearchableSelect
              accent="lime"
              buttonClassName="px-3 py-2"
              value={folderId}
              onChange={(val) => setFolderId(val)}
              disabled={!storageId}
              options={[
                {
                  value: '',
                  label: isOwner
                    ? t('tasks.mediaCleanup.allStorageScope', 'Entire Media Storage (Owner + Shared)')
                    : t('tasks.mediaCleanup.allCloudHubScope', 'All Shared / CloudHub Folders (_cloudhub/)'),
                },
                ...folders.map((f) => ({
                  value: String(f.id),
                  label: f.relative_dir ? `/${f.relative_dir}` : f.name,
                })),
              ]}
            />
          </div>
        </div>

        {selectedStorage && selectedStorage.total_bytes ? (
          <div className="p-2.5 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)] space-y-1.5">
            <div className="flex items-center justify-between text-[11px]">
              <span className="text-[var(--text-secondary)] font-semibold">
                {t('tasks.mediaCleanup.currentDiskUsage', 'Current Volume Usage')}
              </span>
              <span className="font-mono font-bold text-[var(--text-primary)]">
                {formatStorageBytes(selectedStorage.used_bytes || 0)} / {formatStorageBytes(selectedStorage.total_bytes)}{' '}
                ({Math.round(selectedStorage.used_percent || 0)}%)
              </span>
            </div>
            <div className="w-full h-1.5 rounded-full bg-[var(--glass-border)] overflow-hidden">
              <div
                className={`h-full rounded-full transition-all ${
                  (selectedStorage.used_percent || 0) >= 85
                    ? 'bg-red-400'
                    : (selectedStorage.used_percent || 0) >= 70
                      ? 'bg-amber-400'
                      : 'bg-emerald-400'
                }`}
                style={{ width: `${Math.min(100, Math.max(0, selectedStorage.used_percent || 0))}%` }}
              />
            </div>
          </div>
        ) : null}

        {/* Optional subfolder recursion checkbox when targeting a specific folder */}
        {folderId && (
          <label className="flex items-start gap-2.5 p-2.5 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)] cursor-pointer hover:border-brand-lime/40 transition-colors">
            <input
              type="checkbox"
              checked={includeSubfolders}
              onChange={(e) => setIncludeSubfolders(e.target.checked)}
              className="mt-0.5 accent-brand-lime"
            />
            <div className="space-y-0.5">
              <span className="text-xs font-semibold text-[var(--text-primary)] block">
                {t('tasks.mediaCleanup.includeSubfolders', 'Include subfolders recursively')}
                {selectedFolder ? ` (${selectedFolder.relative_dir ? `/${selectedFolder.relative_dir}` : selectedFolder.name})` : ''}
              </span>
              <span className="text-[10px] text-[var(--text-secondary)] block">
                {t(
                  'tasks.mediaCleanup.includeSubfoldersDesc',
                  'When disabled, only assets directly inside this folder are evaluated; nested child folders are skipped.'
                )}
              </span>
            </div>
          </label>
        )}

        {/* Origin filter */}
        <div className="space-y-1.5">
          <label className="text-[11px] font-bold uppercase text-[var(--text-secondary)] tracking-wider block">
            {t('tasks.mediaCleanup.originFilterLabel', 'File Origin Protection')}
          </label>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            <button
              type="button"
              onClick={() => setOriginFilter('ffmpeg_output_only')}
              className={`p-2.5 rounded-xl border text-left transition-all cursor-pointer ${
                originFilter === 'ffmpeg_output_only'
                  ? 'bg-brand-lime/15 border-brand-lime text-[var(--text-primary)]'
                  : 'bg-[var(--input-bg)] border-[var(--glass-border)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
              }`}
            >
              <div className="text-xs font-bold">
                {t('tasks.mediaCleanup.originFfmpegOnly', 'FFmpeg Outputs Only (Recommended)')}
              </div>
              <div className="text-[10px] opacity-80 mt-0.5">
                {t('tasks.mediaCleanup.originFfmpegOnlyDesc', 'Protects manual uploads, logos, and externally discovered media.')}
              </div>
            </button>
            <button
              type="button"
              onClick={() => setOriginFilter('all')}
              className={`p-2.5 rounded-xl border text-left transition-all cursor-pointer ${
                originFilter === 'all'
                  ? 'bg-amber-500/15 border-amber-400 text-[var(--text-primary)]'
                  : 'bg-[var(--input-bg)] border-[var(--glass-border)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
              }`}
            >
              <div className="text-xs font-bold">
                {t('tasks.mediaCleanup.originAll', 'All Unreferenced Media')}
              </div>
              <div className="text-[10px] opacity-80 mt-0.5">
                {t('tasks.mediaCleanup.originAllDesc', 'Includes manual uploads & discovered files (still protects active/referenced files).')}
              </div>
            </button>
          </div>
        </div>
      </div>

      {/* Retention Rules & Safety Toggles */}
      <div className="glass-card p-3 rounded-xl border border-[var(--glass-border)] space-y-3">
        <div className="flex items-center gap-2">
          <span className="w-2 h-2 rounded-full bg-amber-400" />
          <h4 className="text-xs font-bold uppercase tracking-wider text-[var(--text-primary)]">
            {t('tasks.mediaCleanup.rulesTitle', 'Retention Rules & Safeguards')}
          </h4>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {/* Max Age Hours */}
          <div className="p-3 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)] space-y-2">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-bold text-[var(--text-primary)]">
                {t('tasks.mediaCleanup.maxAgeLabel', 'Max Retention Age (Hours)')}
              </span>
              <label className="relative inline-flex items-center cursor-pointer">
                <input
                  type="checkbox"
                  checked={enableAgeRule}
                  onChange={(e) => setEnableAgeRule(e.target.checked)}
                  className="sr-only peer"
                />
                <div className="w-9 h-5 bg-[var(--glass-border)] rounded-full peer peer-checked:after:translate-x-full after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-brand-lime" />
              </label>
            </div>
            {enableAgeRule && (
              <div className="space-y-2">
                <div className="flex items-center gap-2">
                  <input
                    type="number"
                    min={1}
                    max={87600}
                    value={maxAgeHours}
                    onChange={(e) => setMaxAgeHours(Math.max(1, parseInt(e.target.value, 10) || 1))}
                    className="w-28 bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs font-mono text-[var(--text-primary)] focus:border-brand-lime outline-none"
                  />
                  <span className="text-xs text-[var(--text-secondary)]">h</span>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {[
                    { h: 24, label: '24h' },
                    { h: 72, label: '3d (72h)' },
                    { h: 168, label: '7d (168h)' },
                    { h: 720, label: '30d (720h)' },
                  ].map((preset) => (
                    <button
                      key={preset.h}
                      type="button"
                      onClick={() => setMaxAgeHours(preset.h)}
                      className={`px-2 py-0.5 rounded text-[10px] font-mono font-bold border transition-colors cursor-pointer ${
                        maxAgeHours === preset.h
                          ? 'bg-brand-lime/20 border-brand-lime text-brand-lime'
                          : 'bg-[var(--bg-card)] border-[var(--glass-border)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                      }`}
                    >
                      {preset.label}
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>

          {/* Max Disk Usage % FIFO */}
          <div className="p-3 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)] space-y-2">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-bold text-[var(--text-primary)]">
                {t('tasks.mediaCleanup.maxUsageLabel', 'Max Disk Usage Quota (FIFO)')}
              </span>
              <label className="relative inline-flex items-center cursor-pointer">
                <input
                  type="checkbox"
                  checked={enableUsageRule}
                  onChange={(e) => setEnableUsageRule(e.target.checked)}
                  className="sr-only peer"
                />
                <div className="w-9 h-5 bg-[var(--glass-border)] rounded-full peer peer-checked:after:translate-x-full after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-brand-lime" />
              </label>
            </div>
            {enableUsageRule && (
              <div className="space-y-1.5">
                <div className="flex items-center gap-2">
                  <input
                    type="number"
                    min={10}
                    max={99}
                    value={maxUsagePercent}
                    onChange={(e) => setMaxUsagePercent(Math.min(99, Math.max(10, parseInt(e.target.value, 10) || 80)))}
                    className="w-28 bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs font-mono text-[var(--text-primary)] focus:border-brand-lime outline-none"
                  />
                  <span className="text-xs text-[var(--text-secondary)]">%</span>
                </div>
                <p className="text-[10px] text-[var(--text-secondary)]">
                  {t(
                    'tasks.mediaCleanup.maxUsageDesc',
                    'Deletes oldest eligible files first whenever volume usage exceeds this percentage.'
                  )}
                </p>
              </div>
            )}
          </div>
        </div>

        {/* Purge orphaned / missing DB records + Dry Run */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          <label className="flex items-start gap-2.5 p-2.5 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)] cursor-pointer hover:border-brand-lime/40 transition-colors">
            <input
              type="checkbox"
              checked={purgeMissingRecords}
              onChange={(e) => setPurgeMissingRecords(e.target.checked)}
              className="mt-0.5 accent-brand-lime"
            />
            <div className="space-y-0.5">
              <span className="text-xs font-semibold text-[var(--text-primary)] block">
                {t('tasks.mediaCleanup.purgeMissingLabel', 'Purge orphaned / missing DB records')}
              </span>
              <span className="text-[10px] text-[var(--text-secondary)] block">
                {t(
                  'tasks.mediaCleanup.purgeMissingDesc',
                  'Removes catalog rows whose files were deleted outside the GUI (still preserves rows referenced by Services/Tasks).'
                )}
              </span>
            </div>
          </label>

          <label className="flex items-start gap-2.5 p-2.5 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)] cursor-pointer hover:border-amber-400/40 transition-colors">
            <input
              type="checkbox"
              checked={dryRun}
              onChange={(e) => setDryRun(e.target.checked)}
              className="mt-0.5 accent-amber-400"
            />
            <div className="space-y-0.5">
              <span className="text-xs font-semibold text-[var(--text-primary)] block">
                {t('tasks.mediaCleanup.dryRunLabel', 'Dry Run (Simulation Mode)')}
              </span>
              <span className="text-[10px] text-[var(--text-secondary)] block">
                {t(
                  'tasks.mediaCleanup.dryRunDesc',
                  'Logs exactly which files and DB rows would be removed without deleting anything.'
                )}
              </span>
            </div>
          </label>
        </div>

        <div className="p-2.5 rounded-xl bg-emerald-500/10 border border-emerald-500/25 text-[11px] text-emerald-400">
          🛡️{' '}
          {t(
            'tasks.mediaCleanup.safeguardsNotice',
            'Inviolable safeguards: Active recordings (REC), ingesting uploads, and assets referenced by any Service or Task are never deleted.'
          )}
        </div>
      </div>

      {/* Scheduling Mechanism */}
      <div className="glass-card p-3 rounded-xl border border-[var(--glass-border)] bg-[var(--bg-card)]/40 space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-brand-lime" />
            <h4 className="text-xs font-bold uppercase tracking-wider text-[var(--text-primary)]">
              {t('tasks.triggerAndScheduling', 'Trigger & Scheduling')}
            </h4>
          </div>

          {scheduleType !== 'manual' && (
            <div className="flex items-center gap-2">
              <span className="text-xs text-[var(--text-secondary)] font-medium">
                {t('tasks.taskScheduleStatus', 'Task Schedule Status')}
              </span>
              <label className="relative inline-flex items-center cursor-pointer">
                <input
                  type="checkbox"
                  checked={isActive}
                  onChange={(e) => setIsActive(e.target.checked)}
                  className="sr-only peer"
                />
                <div className="w-8 h-4.5 bg-[var(--glass-border)] rounded-full peer peer-checked:after:translate-x-full after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:rounded-full after:h-3.5 after:w-3.5 after:transition-all peer-checked:bg-brand-lime" />
              </label>
            </div>
          )}
        </div>

        <div className="grid grid-cols-1 md:grid-cols-12 gap-3">
          <div className="md:col-span-5 space-y-1">
            <label className="text-[11px] font-bold uppercase text-[var(--text-secondary)] tracking-wider">
              {t('tasks.triggerMechanism', 'Trigger Mechanism')}
            </label>
            <SearchableSelect
              accent="lime"
              searchable={false}
              buttonClassName="px-3 py-2"
              value={scheduleType}
              onChange={(val) => setScheduleType(val)}
              options={[
                { value: 'recurring', label: t('tasks.recurringCronOption', 'Recurring (Cron Schedule)') },
                { value: 'one_shot', label: t('tasks.oneShotOption', 'One-shot (Target DateTime)') },
                { value: 'manual', label: t('tasks.manualOption', 'Manual Trigger Only (On-Demand)') },
              ]}
            />
          </div>

          {scheduleType === 'recurring' && (
            <div className="md:col-span-7 space-y-1">
              <label className="text-[11px] font-bold uppercase text-brand-lime tracking-wider">
                {t('tasks.cronExpressionLabel', 'Cron Expression')} *
              </label>
              <input
                type="text"
                required
                value={scheduleCron}
                onChange={(e) => setScheduleCron(e.target.value)}
                placeholder="30 3 * * *"
                className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-2 text-xs font-mono text-brand-lime focus:border-brand-lime outline-none"
              />
              <span className="text-[10px] text-[var(--text-secondary)] block">
                {t('tasks.cronUtcHint', 'Cron schedules follow server local 24h time (DST-aware).')}
              </span>
              <CronPreviewHint API={API} cronExpression={scheduleCron} />
            </div>
          )}

          {scheduleType === 'one_shot' && (
            <div className="md:col-span-7 space-y-1">
              <label className="text-[11px] font-bold uppercase text-brand-orange tracking-wider block">
                {t('tasks.targetDateLabel', 'Target Date & Time')} *
              </label>
              <DateTime24hPicker
                required
                accent="lime"
                defaultHour={3}
                defaultMinute={30}
                value={scheduleDatetime}
                onChange={setScheduleDatetime}
              />
            </div>
          )}
        </div>
      </div>

      {/* Form Action Buttons */}
      <div className="flex items-center justify-end gap-3 pt-3 border-t border-[var(--glass-border)]">
        <button
          type="button"
          onClick={onCancel}
          disabled={isSubmitting}
          className="px-4 py-2 rounded-lg text-xs font-bold text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--input-bg)] transition-all cursor-pointer"
        >
          {t('common.cancel', 'Cancel')}
        </button>
        <button
          type="submit"
          disabled={isSubmitting}
          className="px-5 py-2 rounded-lg text-xs font-bold bg-brand-lime text-black hover:opacity-90 shadow-md shadow-brand-lime/20 transition-all disabled:opacity-50 cursor-pointer"
        >
          {isSubmitting
            ? t('common.saving', 'Saving...')
            : isEditing
              ? t('common.saveChanges', 'Save Changes')
              : t('tasks.newTask', 'Create Task')}
        </button>
      </div>
    </form>
  );
};
