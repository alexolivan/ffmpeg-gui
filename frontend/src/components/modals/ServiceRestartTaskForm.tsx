import React, { useState, useEffect, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { EngineLogo } from '../common/EngineLogo';
import { SearchableSelect } from '../common/SearchableSelect';
import { DateTime24hPicker } from '../common/DateTime24hPicker';
import { CronPreviewHint } from '../common/CronPreviewHint';
import { getServiceLevel, hasMinLevel, type EdgePermissionsSummary } from '../../utils/permissions';
import { getNextNightlyDatetimeLocal } from '../../utils/forgeBuildHelpers';
import { localDatetimeInputToUtcIso, utcIsoToLocalDatetimeInput } from '../../utils/dateTimeFormat';
import {
  getOrchestratorAction,
  type OrchestratorAction,
} from '../../utils/taskOrchestratorHelpers';

export interface ServiceRestartTaskFormProps {
  API: string;
  initialConfig?: any | null;
  permissions?: EdgePermissionsSummary | null;
  onCancel: () => void;
  onSubmit: (taskPayload: any) => Promise<void>;
}

interface ServiceOption {
  id: number;
  name: string;
  service_type?: string;
  status?: string;
  pending_changes?: boolean;
  pending_change_mode?: string;
  startup_order?: number;
}

interface ScheduleWindowPreview {
  valid: boolean;
  last_start_local?: string | null;
  next_start_local?: string | null;
  has_matching_stop_task?: boolean;
  matched_stop_tasks?: Array<{
    id: number;
    name: string;
    schedule_cron: string;
    last_stop_local?: string | null;
    next_stop_local?: string | null;
  }>;
  unpaired_service_ids?: number[];
  last_stop_local?: string | null;
  next_stop_local?: string | null;
  currently_in_window?: boolean | null;
  tz_name?: string;
  tz_abbr?: string;
}

const SERVICE_TYPE_LABELS: Record<string, string> = {
  ffmpeg_stream: 'FFmpeg',
  mediamtx_hub: 'MediaMTX',
  icecast_server: 'Icecast',
  pipewire_hub: 'PipeWire',
  desktop: 'Desktop',
  kiosk_browser: 'Kiosk',
};

export const ServiceRestartTaskForm: React.FC<ServiceRestartTaskFormProps> = ({
  API,
  initialConfig,
  permissions,
  onCancel,
  onSubmit,
}) => {
  const { t } = useTranslation();

  const isEditing = Boolean(initialConfig && initialConfig.id);
  const inputCfg = initialConfig?.input_config || {};
  const initialAction: OrchestratorAction = getOrchestratorAction(inputCfg);

  const initialTargetMode: 'all_pending_restart' | 'selected' =
    initialAction !== 'restart'
      ? 'selected'
      : inputCfg.target_mode === 'all_pending_restart' || inputCfg.target_mode === 'selected'
        ? inputCfg.target_mode
        : Array.isArray(inputCfg.service_ids) && inputCfg.service_ids.length > 0
          ? 'selected'
          : isEditing
            ? 'selected'
            : 'all_pending_restart';

  const [name, setName] = useState<string>(initialConfig?.name || '');
  const [alias, setAlias] = useState<string>(initialConfig?.alias || '');
  const [action, setAction] = useState<OrchestratorAction>(initialAction);
  const [targetMode, setTargetMode] = useState<'all_pending_restart' | 'selected'>(initialTargetMode);
  const [serviceIds, setServiceIds] = useState<number[]>(
    Array.isArray(inputCfg.service_ids) ? inputCfg.service_ids.map(Number) : []
  );
  const [staggerDelaySeconds, setStaggerDelaySeconds] = useState<number>(
    inputCfg.stagger_delay_seconds !== undefined ? inputCfg.stagger_delay_seconds : 5
  );
  const [onlyIfRunning, setOnlyIfRunning] = useState<boolean>(
    inputCfg.only_if_running !== undefined ? Boolean(inputCfg.only_if_running) : true
  );
  const [onlyIfPendingRestart, setOnlyIfPendingRestart] = useState<boolean>(
    inputCfg.only_if_pending_restart !== undefined
      ? Boolean(inputCfg.only_if_pending_restart)
      : initialTargetMode === 'all_pending_restart'
  );
  const [reconcileOnBoot, setReconcileOnBoot] = useState<boolean>(
    Boolean(inputCfg.reconcile_on_boot)
  );
  const [windowPreview, setWindowPreview] = useState<ScheduleWindowPreview | null>(null);
  const [windowPreviewLoading, setWindowPreviewLoading] = useState<boolean>(false);

  // Filter state for selected mode
  const [typeFilter, setTypeFilter] = useState<string>('all');
  const [onlyPendingFilter, setOnlyPendingFilter] = useState<boolean>(false);

  // Scheduling state
  const [isActive, setIsActive] = useState<boolean>(
    initialConfig?.is_active !== undefined ? Boolean(initialConfig.is_active) : true
  );
  const [scheduleType, setScheduleType] = useState<string>(
    initialConfig?.schedule_type || 'recurring'
  );
  const [scheduleCron, setScheduleCron] = useState<string>(
    initialConfig?.schedule_cron || '0 4 * * *'
  );
  const [scheduleDatetime, setScheduleDatetime] = useState<string>(() => {
    if (initialConfig?.schedule_datetime) {
      return utcIsoToLocalDatetimeInput(initialConfig.schedule_datetime);
    }
    return getNextNightlyDatetimeLocal(4, 0);
  });

  // Available services list
  const [availableServices, setAvailableServices] = useState<ServiceOption[]>([]);
  const [selectedServiceToAdd, setSelectedServiceToAdd] = useState<string>('');
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [validationError, setValidationError] = useState<string | null>(null);

  useEffect(() => {
    let isMounted = true;
    const fetchServices = async () => {
      try {
        const res = await fetch(`${API}/processes`);
        if (res.ok) {
          const data = await res.json();
          if (isMounted && Array.isArray(data)) {
            const operable = data.filter((s: any) => hasMinLevel(getServiceLevel(permissions, s), 'operate'));
            setAvailableServices(operable);
            if (operable.length > 0 && !selectedServiceToAdd) {
              setSelectedServiceToAdd(String(operable[0].id));
            }
          }
        }
      } catch (err) {
        console.error('Failed to load services for task restarter:', err);
      }
    };
    fetchServices();
    return () => {
      isMounted = false;
    };
  }, [API, permissions]);

  useEffect(() => {
    const trimmedCron = scheduleCron.trim();
    if (!reconcileOnBoot || action !== 'start' || scheduleType !== 'recurring' || !trimmedCron || serviceIds.length === 0) {
      return;
    }

    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      setWindowPreviewLoading(true);
      fetch(`${API}/tasks/service-orchestrator/window-preview`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        signal: controller.signal,
        body: JSON.stringify({
          schedule_cron: trimmedCron,
          service_ids: serviceIds,
          exclude_task_id: initialConfig?.id ? Number(initialConfig.id) : null,
        }),
      })
        .then((res) => (res.ok ? res.json() : null))
        .then((data: ScheduleWindowPreview | null) => {
          if (data) {
            setWindowPreview(data);
          }
        })
        .catch(() => {
          // Ignore aborts or transient preview errors
        })
        .finally(() => {
          if (!controller.signal.aborted) {
            setWindowPreviewLoading(false);
          }
        });
    }, 300);

    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [API, reconcileOnBoot, action, scheduleType, scheduleCron, serviceIds, initialConfig?.id]);

  const distinctServiceTypes = useMemo(() => {
    const types = new Set<string>();
    for (const s of availableServices) {
      types.add(s.service_type || 'ffmpeg_stream');
    }
    return Array.from(types);
  }, [availableServices]);

  const pendingServicesSorted = useMemo(() => {
    return availableServices
      .filter((s) => Boolean(s.pending_changes))
      .slice()
      .sort((a, b) => (a.startup_order ?? 999) - (b.startup_order ?? 999) || a.id - b.id);
  }, [availableServices]);

  const filteredServices = useMemo(() => {
    return availableServices.filter((s) => {
      const sType = s.service_type || 'ffmpeg_stream';
      if (typeFilter !== 'all' && sType !== typeFilter) return false;
      if (onlyPendingFilter && !s.pending_changes) return false;
      return true;
    });
  }, [availableServices, typeFilter, onlyPendingFilter]);

  useEffect(() => {
    if (filteredServices.length === 0) {
      setSelectedServiceToAdd('');
      return;
    }
    const stillVisible = filteredServices.some((s) => String(s.id) === selectedServiceToAdd);
    if (!stillVisible) {
      setSelectedServiceToAdd(String(filteredServices[0].id));
    }
  }, [filteredServices, selectedServiceToAdd]);

  const missingFilteredPendingIds = useMemo(() => {
    return filteredServices
      .filter((s) => Boolean(s.pending_changes) && !serviceIds.includes(s.id))
      .map((s) => s.id);
  }, [filteredServices, serviceIds]);

  const handleAddService = () => {
    if (!selectedServiceToAdd) return;
    const sid = parseInt(selectedServiceToAdd, 10);
    if (!isNaN(sid)) {
      setServiceIds((prev) => [...prev, sid]);
      setValidationError(null);
    }
  };

  const handleAddAllFilteredPending = () => {
    if (missingFilteredPendingIds.length === 0) return;
    setServiceIds((prev) => [...prev, ...missingFilteredPendingIds]);
    setValidationError(null);
  };

  const handleMoveUp = (index: number) => {
    if (index <= 0) return;
    setServiceIds((prev) => {
      const copy = [...prev];
      const temp = copy[index - 1];
      copy[index - 1] = copy[index];
      copy[index] = temp;
      return copy;
    });
  };

  const handleMoveDown = (index: number) => {
    setServiceIds((prev) => {
      if (index >= prev.length - 1) return prev;
      const copy = [...prev];
      const temp = copy[index + 1];
      copy[index + 1] = copy[index];
      copy[index] = temp;
      return copy;
    });
  };

  const handleRemove = (index: number) => {
    setServiceIds((prev) => prev.filter((_, i) => i !== index));
  };

  const effectiveTargetMode: 'all_pending_restart' | 'selected' =
    action === 'restart' ? targetMode : 'selected';

  const handleActionChange = (nextAction: OrchestratorAction) => {
    setAction(nextAction);
    if (nextAction !== 'restart') {
      setTargetMode('selected');
    }
    setValidationError(null);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) {
      setValidationError(t('common.nameRequired', 'Task name is required.'));
      return;
    }
    if (effectiveTargetMode === 'selected' && serviceIds.length === 0) {
      setValidationError(
        action === 'start'
          ? t('tasks.serviceOrchestrator.noServicesSelectedStart', 'Please add at least one service to start.')
          : action === 'stop'
            ? t('tasks.serviceOrchestrator.noServicesSelectedStop', 'Please add at least one service to stop.')
            : t('tasks.serviceRestart.noServicesSelectedError', 'Please add at least one service to the restart sequence.')
      );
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
      command: 'system://service_restart',
      input_config: {
        type: 'service_restart',
        action,
        target_mode: effectiveTargetMode,
        service_ids: effectiveTargetMode === 'selected' ? serviceIds : [],
        stagger_delay_seconds: Math.max(0, parseInt(String(staggerDelaySeconds), 10) || 0),
        only_if_running: action === 'restart' ? onlyIfRunning : false,
        only_if_pending_restart:
          action === 'restart'
            ? effectiveTargetMode === 'all_pending_restart'
              ? true
              : onlyIfPendingRestart
            : false,
        reconcile_on_boot:
          action === 'start' && scheduleType === 'recurring' ? reconcileOnBoot : false,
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
    } catch (err: any) {
      setValidationError(err.message || 'Failed to save task');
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

      {/* Basic Task Information */}
      <div className="glass-card p-3 rounded-xl border border-[var(--glass-border)] bg-white/2 space-y-3">
        <div className="flex items-center gap-2">
          <span className="w-2 h-2 rounded-full bg-brand-lime" />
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
              placeholder="e.g. Nightly Playout DeckLink Restarter"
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
              placeholder="e.g. RESTART-DK"
              className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-2 text-xs font-mono text-[var(--text-primary)] focus:border-brand-lime outline-none uppercase"
            />
          </div>
        </div>
      </div>

      {/* Orchestrator Action Selector */}
      <div className="glass-card p-3 rounded-xl border border-[var(--glass-border)] space-y-2.5">
        <div className="flex items-center justify-between flex-wrap gap-2">
          <div className="flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-cyan-400" />
            <h4 className="text-xs font-bold uppercase tracking-wider text-[var(--text-primary)]">
              {t('tasks.serviceOrchestrator.actionLabel', 'Orchestrator Action')}
            </h4>
          </div>
          <div className="flex items-center gap-1.5 p-1 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)]">
            {([
              { id: 'start', label: t('tasks.serviceOrchestrator.actionStart', 'Start'), activeClass: 'bg-emerald-500/20 text-emerald-400 border border-emerald-500/40' },
              { id: 'stop', label: t('tasks.serviceOrchestrator.actionStop', 'Stop'), activeClass: 'bg-amber-500/20 text-amber-400 border border-amber-500/40' },
              { id: 'restart', label: t('tasks.serviceOrchestrator.actionRestart', 'Restart'), activeClass: 'bg-cyan-500/20 text-cyan-400 border border-cyan-500/40' },
            ] as const).map((opt) => (
              <button
                key={opt.id}
                type="button"
                onClick={() => handleActionChange(opt.id)}
                className={`px-3 py-1 rounded-lg text-[11px] font-bold uppercase tracking-wider transition-all cursor-pointer ${
                  action === opt.id
                    ? opt.activeClass
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)] border border-transparent'
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>
        {action !== 'restart' && (
          <p className="text-[11px] text-[var(--text-secondary)] bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-2">
            {action === 'start'
              ? t(
                  'tasks.serviceOrchestrator.startHint',
                  'Starts the selected services sequentially. Already active services are skipped cleanly.'
                )
              : t(
                  'tasks.serviceOrchestrator.stopHint',
                  'Gracefully stops active selected services without Watchdog resurrection (flushes active recordings cleanly).'
                )}
          </p>
        )}
      </div>

      {/* Target Mode & Service Queue */}
      <div className="glass-card p-3 rounded-xl border border-[var(--glass-border)] space-y-3">
        <div className="flex items-center justify-between flex-wrap gap-2">
          <div className="flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-brand-orange" />
            <h4 className="text-xs font-bold uppercase tracking-wider text-[var(--text-primary)]">
              {action === 'start'
                ? t('tasks.serviceOrchestrator.targetsStartTitle', 'Services to Start')
                : action === 'stop'
                  ? t('tasks.serviceOrchestrator.targetsStopTitle', 'Services to Stop')
                  : t('tasks.serviceRestart.targetSectionTitle', 'Restart Targets')}
            </h4>
          </div>

          {action === 'restart' && (
            <div className="flex items-center gap-1.5 p-1 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)]">
              <button
                type="button"
                onClick={() => {
                  setTargetMode('all_pending_restart');
                  setOnlyIfPendingRestart(true);
                  setValidationError(null);
                }}
                className={`px-3 py-1 rounded-lg text-[11px] font-bold transition-all cursor-pointer ${
                  effectiveTargetMode === 'all_pending_restart'
                    ? 'bg-brand-lime text-black'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
              >
                {t('tasks.serviceRestart.modeAllPending', 'All Pending Restart Services')}
              </button>
              <button
                type="button"
                onClick={() => {
                  setTargetMode('selected');
                  setValidationError(null);
                }}
                className={`px-3 py-1 rounded-lg text-[11px] font-bold transition-all cursor-pointer ${
                  effectiveTargetMode === 'selected'
                    ? 'bg-brand-lime text-black'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
              >
                {t('tasks.serviceRestart.modeSelected', 'Selected Services')}
              </button>
            </div>
          )}
        </div>

        {effectiveTargetMode === 'all_pending_restart' ? (
          <div className="space-y-2.5">
            <div className="p-3 rounded-xl bg-brand-lime/10 border border-brand-lime/25 text-xs text-[var(--text-primary)]">
              {t(
                'tasks.serviceRestart.allPendingInfo',
                'Automatically detects all services with pending restart changes at runtime and restarts them sequentially by startup order.'
              )}
            </div>

            <div className="p-2.5 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)] space-y-2">
              <div className="flex items-center justify-between text-[11px] font-bold uppercase tracking-wider text-[var(--text-secondary)]">
                <span>{t('tasks.serviceRestart.currentPendingPreview', 'Currently pending restart')}</span>
                <span className="font-mono text-brand-orange">{pendingServicesSorted.length}</span>
              </div>
              {pendingServicesSorted.length === 0 ? (
                <p className="text-[11px] text-[var(--text-secondary)] italic">
                  {t('tasks.serviceRestart.noPendingCurrently', 'No services currently have pending changes. Any service edited before execution runs will be restarted automatically.')}
                </p>
              ) : (
                <div className="flex flex-wrap gap-1.5">
                  {pendingServicesSorted.map((svc) => (
                    <span
                      key={svc.id}
                      className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-brand-orange/15 border border-brand-orange/30 text-[11px] font-semibold text-[var(--text-primary)]"
                    >
                      <EngineLogo softwareType={svc.service_type || 'ffmpeg_stream'} size={13} API={API} />
                      <span>{svc.name}</span>
                      <span className="font-mono text-[10px] text-[var(--text-secondary)]">#{svc.id}</span>
                    </span>
                  ))}
                </div>
              )}
            </div>
          </div>
        ) : (
          <>
            {/* Quick Filters Bar (by service type & pending restart state) */}
            <div className="flex flex-wrap items-center justify-between gap-2 p-2.5 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)]">
              <div className="flex flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setTypeFilter('all')}
                  className={`px-2.5 py-1 rounded-lg text-[10px] font-bold uppercase tracking-wider border transition-all cursor-pointer ${
                    typeFilter === 'all'
                      ? 'bg-brand-lime/15 text-brand-lime border-brand-lime/40'
                      : 'bg-transparent text-[var(--text-secondary)] border-[var(--glass-border)] hover:text-[var(--text-primary)]'
                  }`}
                >
                  {t('tasks.serviceRestart.filterAllTypes', 'All Types')}
                </button>
                {distinctServiceTypes.map((st) => (
                  <button
                    key={st}
                    type="button"
                    onClick={() => setTypeFilter(st)}
                    className={`px-2.5 py-1 rounded-lg text-[10px] font-bold uppercase tracking-wider border transition-all cursor-pointer flex items-center gap-1 ${
                      typeFilter === st
                        ? 'bg-brand-lime/15 text-brand-lime border-brand-lime/40'
                        : 'bg-transparent text-[var(--text-secondary)] border-[var(--glass-border)] hover:text-[var(--text-primary)]'
                    }`}
                  >
                    <EngineLogo softwareType={st} size={12} API={API} />
                    <span>{SERVICE_TYPE_LABELS[st] || st}</span>
                  </button>
                ))}
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setOnlyPendingFilter((prev) => !prev)}
                  className={`px-2.5 py-1 rounded-lg text-[10px] font-bold uppercase tracking-wider border transition-all cursor-pointer ${
                    onlyPendingFilter
                      ? 'bg-brand-orange/20 text-brand-orange border-brand-orange/40'
                      : 'bg-transparent text-[var(--text-secondary)] border-[var(--glass-border)] hover:text-[var(--text-primary)]'
                  }`}
                >
                  ⚡ {t('tasks.serviceRestart.filterPendingOnly', 'Pending only')} ({pendingServicesSorted.length})
                </button>
                {missingFilteredPendingIds.length > 0 && (
                  <button
                    type="button"
                    onClick={handleAddAllFilteredPending}
                    className="px-2.5 py-1 rounded-lg text-[10px] font-bold bg-brand-orange/15 hover:bg-brand-orange/25 text-brand-orange border border-brand-orange/30 transition-all cursor-pointer"
                  >
                    + {t('tasks.serviceRestart.addAllPending', 'Add pending ({{count}})', { count: missingFilteredPendingIds.length })}
                  </button>
                )}
              </div>
            </div>

            {/* Add service bar */}
            <div className="flex items-center justify-between flex-wrap gap-2">
              <span className="text-[11px] font-bold uppercase tracking-wider text-[var(--text-secondary)]">
                {action === 'start'
                  ? t('tasks.serviceOrchestrator.sequenceStartTitle', 'Ordered Startup Sequence')
                  : action === 'stop'
                    ? t('tasks.serviceOrchestrator.sequenceStopTitle', 'Ordered Shutdown Sequence')
                    : t('tasks.serviceRestart.sequenceTitle', 'Ordered Restart Sequence')}
              </span>
              <div className="flex items-center gap-2 flex-1 sm:flex-initial justify-end">
                <SearchableSelect
                  accent="lime"
                  wrapLabels
                  maxDropdownWidth={440}
                  className="min-w-[230px]"
                  buttonClassName="px-2.5 py-1.5"
                  value={selectedServiceToAdd}
                  onChange={(val) => setSelectedServiceToAdd(val)}
                  disabled={filteredServices.length === 0}
                  placeholder={t('common.noData', 'No services match filter')}
                  options={filteredServices.map((svc) => {
                    const typeTag = SERVICE_TYPE_LABELS[svc.service_type || 'ffmpeg_stream'] || svc.service_type || 'ffmpeg_stream';
                    const pendingTag = svc.pending_changes
                      ? ` · ⚡ ${t('tasks.serviceRestart.pendingBadge', 'Pending')}`
                      : '';
                    return {
                      value: String(svc.id),
                      label: `${svc.name} (#${svc.id}) [${typeTag}${pendingTag}]`,
                    };
                  })}
                />
                <button
                  type="button"
                  onClick={handleAddService}
                  disabled={filteredServices.length === 0 || !selectedServiceToAdd}
                  className="px-3 py-1.5 rounded-lg bg-brand-lime/10 hover:bg-brand-lime/20 text-brand-lime border border-brand-lime/30 text-xs font-bold transition-all disabled:opacity-50"
                >
                  + {t('tasks.serviceRestart.addService', 'Add to Sequence')}
                </button>
              </div>
            </div>

            {/* Sequence List */}
            {serviceIds.length === 0 ? (
              <div className="p-6 border border-dashed border-[var(--glass-border)] rounded-xl text-center text-xs text-[var(--text-secondary)] italic">
                {t('tasks.serviceRestart.emptySequence', 'No services added yet. Select a service above and click "Add to Sequence".')}
              </div>
            ) : (
              <div className="space-y-1.5">
                {serviceIds.map((sid, index) => {
                  const svc = availableServices.find((s) => s.id === sid);
                  const svcName = svc ? svc.name : `Service #${sid}`;
                  const svcType = svc?.service_type || 'ffmpeg_stream';
                  const isRunning = svc?.status === 'running';
                  const hasPending = Boolean(svc?.pending_changes);

                  return (
                    <div
                      key={`${sid}-${index}`}
                      className="flex items-center justify-between gap-3 p-2.5 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)] hover:border-brand-lime/30 transition-all text-xs"
                    >
                      <div className="flex items-center gap-2.5 min-w-0">
                        <span className="w-5 h-5 rounded-full bg-brand-lime/15 text-brand-lime text-[10px] font-mono font-bold flex items-center justify-center flex-shrink-0">
                          {index + 1}
                        </span>
                        <EngineLogo softwareType={svcType} size={16} API={API} />
                        <strong className="truncate text-[var(--text-primary)]">{svcName}</strong>
                        <span className="text-[10px] text-[var(--text-secondary)] font-mono">#{sid}</span>
                        <span
                          className={`text-[9px] px-1.5 py-0.5 rounded font-bold uppercase tracking-wider ${
                            isRunning
                              ? 'bg-brand-lime/10 text-brand-lime border border-brand-lime/20'
                              : 'bg-[var(--glass-border)]/40 text-[var(--text-secondary)] border border-[var(--glass-border)]'
                          }`}
                        >
                          {svc?.status || 'unknown'}
                        </span>
                        {hasPending && (
                          <span className="text-[9px] px-1.5 py-0.5 rounded font-bold uppercase tracking-wider bg-brand-orange/15 text-brand-orange border border-brand-orange/30">
                            ⚡ {t('tasks.serviceRestart.pendingBadge', 'Pending')}
                          </span>
                        )}
                      </div>

                      <div className="flex items-center gap-1 flex-shrink-0">
                        <button
                          type="button"
                          disabled={index === 0}
                          onClick={() => handleMoveUp(index)}
                          className="w-7 h-7 rounded bg-[var(--glass-border)]/30 hover:bg-[var(--glass-border)]/60 text-[var(--text-primary)] disabled:opacity-20 flex items-center justify-center font-bold"
                          title={t('tasks.serviceRestart.stepMoveUp', 'Move up')}
                        >
                          ↑
                        </button>
                        <button
                          type="button"
                          disabled={index === serviceIds.length - 1}
                          onClick={() => handleMoveDown(index)}
                          className="w-7 h-7 rounded bg-[var(--glass-border)]/30 hover:bg-[var(--glass-border)]/60 text-[var(--text-primary)] disabled:opacity-20 flex items-center justify-center font-bold"
                          title={t('tasks.serviceRestart.stepMoveDown', 'Move down')}
                        >
                          ↓
                        </button>
                        <button
                          type="button"
                          onClick={() => handleRemove(index)}
                          className="w-7 h-7 rounded bg-red-500/10 hover:bg-red-500/20 text-red-400 border border-red-500/20 flex items-center justify-center font-bold ml-1"
                          title={t('tasks.serviceRestart.stepRemove', 'Remove')}
                        >
                          ✕
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </>
        )}

        {/* Options Row: Stagger Delay, only_if_running, and only_if_pending_restart */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3 pt-3 border-t border-[var(--glass-border)]">
          <div className="space-y-1">
            <label className="text-[11px] font-bold uppercase text-[var(--text-secondary)] tracking-wider block">
              {t('tasks.serviceOrchestrator.staggerDelay', 'Stagger Delay Between Operations')}
            </label>
            <div className="flex items-center gap-2">
              <input
                type="number"
                min="0"
                max="600"
                step="1"
                value={staggerDelaySeconds}
                onChange={(e) => setStaggerDelaySeconds(Math.max(0, parseInt(e.target.value, 10) || 0))}
                className="w-28 bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-1.5 text-xs font-mono text-[var(--text-primary)] focus:border-brand-lime outline-none"
              />
              <span className="text-xs text-[var(--text-secondary)]">seconds</span>
            </div>
            <p className="text-[10px] text-[var(--text-secondary)]">
              {t('tasks.serviceOrchestrator.staggerDelayDesc', 'Seconds to wait before advancing to the next service in the sequence.')}
            </p>
          </div>

          {action === 'restart' && (
            <div className="space-y-2">
              <div className="flex items-center justify-between p-2.5 bg-[var(--input-bg)] rounded-xl border border-[var(--glass-border)]">
                <div className="flex flex-col gap-0.5 pr-2">
                  <span className="text-xs font-semibold text-[var(--text-primary)]">
                    {t('tasks.serviceRestart.onlyIfRunning', 'Only restart if currently running')}
                  </span>
                  <span className="text-[10px] text-[var(--text-secondary)]">
                    {t('tasks.serviceRestart.onlyIfRunningDesc', 'Safeguard: Skips services that are stopped or disabled.')}
                  </span>
                </div>
                <label className="relative inline-flex items-center cursor-pointer flex-shrink-0">
                  <input
                    type="checkbox"
                    checked={onlyIfRunning}
                    onChange={(e) => setOnlyIfRunning(e.target.checked)}
                    className="sr-only peer"
                  />
                  <div className="w-9 h-5 bg-[var(--glass-border)] peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-brand-lime" />
                </label>
              </div>

              {effectiveTargetMode === 'selected' && (
                <div className="flex items-center justify-between p-2.5 bg-[var(--input-bg)] rounded-xl border border-[var(--glass-border)]">
                  <div className="flex flex-col gap-0.5 pr-2">
                    <span className="text-xs font-semibold text-[var(--text-primary)]">
                      {t('tasks.serviceRestart.onlyIfPendingRestart', 'Only restart if pending changes')}
                    </span>
                    <span className="text-[10px] text-[var(--text-secondary)]">
                      {t('tasks.serviceRestart.onlyIfPendingRestartDesc', 'Skips selected services whose running config already matches saved settings.')}
                    </span>
                  </div>
                  <label className="relative inline-flex items-center cursor-pointer flex-shrink-0">
                    <input
                      type="checkbox"
                      checked={onlyIfPendingRestart}
                      onChange={(e) => setOnlyIfPendingRestart(e.target.checked)}
                      className="sr-only peer"
                    />
                    <div className="w-9 h-5 bg-[var(--glass-border)] peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-brand-orange" />
                  </label>
                </div>
              )}
            </div>
          )}

          {action === 'start' && scheduleType === 'recurring' && (
            <div className="space-y-2">
              <div className="flex items-center justify-between p-2.5 bg-[var(--input-bg)] rounded-xl border border-[var(--glass-border)]">
                <div className="flex flex-col gap-0.5 pr-2">
                  <span className="text-xs font-semibold text-[var(--text-primary)]">
                    {t('tasks.serviceOrchestrator.reconcileOnBoot', 'Reconcile Window on Boot')}
                  </span>
                  <span className="text-[10px] text-[var(--text-secondary)]">
                    {t(
                      'tasks.serviceOrchestrator.reconcileOnBootDesc',
                      'Catch-up on cold boot: starts stopped services if the server boots inside their Start/Stop schedule window (unless stopped manually).'
                    )}
                  </span>
                </div>
                <label className="relative inline-flex items-center cursor-pointer flex-shrink-0">
                  <input
                    type="checkbox"
                    checked={reconcileOnBoot}
                    onChange={(e) => setReconcileOnBoot(e.target.checked)}
                    className="sr-only peer"
                  />
                  <div className="w-9 h-5 bg-[var(--glass-border)] peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-brand-lime" />
                </label>
              </div>

              {reconcileOnBoot && scheduleCron.trim().length > 0 && serviceIds.length > 0 && (
                <div className="p-2.5 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)] text-[11px] space-y-1">
                  {windowPreviewLoading ? (
                    <span className="text-[var(--text-secondary)]">
                      {t('tasks.serviceOrchestrator.windowPreviewLoading', 'Evaluating Start/Stop schedule window...')}
                    </span>
                  ) : windowPreview?.valid ? (
                    <>
                      {windowPreview.has_matching_stop_task && (
                        <div className="flex items-center justify-between gap-2 flex-wrap">
                          <span className="text-[var(--text-primary)] font-semibold truncate">
                            {t('tasks.serviceOrchestrator.windowPreviewPairedWith', 'Paired Stop task(s): {{names}}', {
                              names: (windowPreview.matched_stop_tasks || []).map((m) => m.name).join(', '),
                            })}
                          </span>
                          <span
                            className={`px-2 py-0.5 rounded font-bold text-[10px] ${
                              windowPreview.currently_in_window
                                ? 'bg-brand-lime/15 text-brand-lime border border-brand-lime/30'
                                : 'bg-white/5 text-[var(--text-secondary)] border border-[var(--glass-border)]'
                            }`}
                          >
                            {windowPreview.currently_in_window
                              ? t('tasks.serviceOrchestrator.windowPreviewInWindow', 'IN WINDOW NOW')
                              : t('tasks.serviceOrchestrator.windowPreviewOutsideWindow', 'OUTSIDE WINDOW NOW')}
                          </span>
                        </div>
                      )}
                      {windowPreview.has_matching_stop_task && (
                        <div className="text-[10px] text-[var(--text-secondary)] font-mono">
                          {t('tasks.serviceOrchestrator.windowPreviewTimes', 'Last start: {{lastStart}} · Last stop: {{lastStop}} ({{tz}})', {
                            lastStart: windowPreview.last_start_local || '-',
                            lastStop: windowPreview.last_stop_local || '-',
                            tz: windowPreview.tz_abbr || windowPreview.tz_name || 'Local',
                          })}
                        </div>
                      )}
                      {Array.isArray(windowPreview.unpaired_service_ids) &&
                        windowPreview.unpaired_service_ids.length > 0 && (
                          <div className="text-[10px] text-amber-400 bg-amber-500/10 border border-amber-500/30 rounded-lg px-2 py-1">
                            ⚠{' '}
                            {t(
                              'tasks.serviceOrchestrator.windowPreviewNoStopWarning',
                              'No active recurring Stop task found for {{count}} selected service(s). Without a paired Stop cron, those services will always start on cold boot unless stopped manually.',
                              { count: windowPreview.unpaired_service_ids.length }
                            )}
                          </div>
                        )}
                    </>
                  ) : null}
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Scheduling Mechanism */}
      <div className="glass-card p-3 rounded-xl border border-[var(--glass-border)] bg-white/2 space-y-3">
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
                <div className="w-8 h-4.5 bg-white/10 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-3.5 after:w-3.5 after:transition-all peer-checked:bg-brand-lime" />
              </label>
            </div>
          )}
        </div>

        <div className="grid grid-cols-1 md:grid-cols-12 gap-3">
          <div className="md:col-span-5 space-y-1">
            <label className="text-[11px] font-bold uppercase text-[var(--text-secondary)] tracking-wider">
              Trigger Mechanism
            </label>
            <SearchableSelect
              accent="lime"
              searchable={false}
              buttonClassName="px-3 py-2"
              value={scheduleType}
              onChange={(val) => setScheduleType(val)}
              options={[
                { value: 'recurring', label: 'Recurring (Cron Schedule)' },
                { value: 'one_shot', label: 'One-shot (Target DateTime)' },
                { value: 'manual', label: 'Manual Trigger Only (On-Demand)' },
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
                placeholder={t('tasks.serviceRestart.cronPlaceholder', 'e.g. 0 4 * * * (04:00 server local time)')}
                className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-2 text-xs font-mono text-brand-lime focus:border-brand-lime outline-none"
              />
              <span className="text-[10px] text-[var(--text-secondary)] block">
                {t('tasks.serviceRestart.cronDefaultHint', 'Default: 0 4 * * * (04:00 server local time)')}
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
                defaultHour={4}
                defaultMinute={0}
                value={scheduleDatetime}
                onChange={setScheduleDatetime}
              />
            </div>
          )}
        </div>
      </div>

      {/* Form Action Buttons */}
      <div className="flex items-center justify-end gap-3 pt-3 border-t border-white/5">
        <button
          type="button"
          onClick={onCancel}
          disabled={isSubmitting}
          className="px-4 py-2 rounded-lg text-xs font-bold text-[var(--text-secondary)] hover:text-white hover:bg-white/5 transition-all"
        >
          {t('common.cancel', 'Cancel')}
        </button>
        <button
          type="submit"
          disabled={isSubmitting}
          className="px-5 py-2 rounded-lg text-xs font-bold bg-brand-lime text-black hover:opacity-90 shadow-md shadow-brand-lime/20 transition-all disabled:opacity-50"
        >
          {isSubmitting ? t('common.saving', 'Saving...') : isEditing ? t('common.saveChanges', 'Save Changes') : t('tasks.newTask', 'Create Task')}
        </button>
      </div>
    </form>
  );
};
