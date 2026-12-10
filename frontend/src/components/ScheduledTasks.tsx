import React, { useState, useEffect, useRef, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import ProcessConfigForm from './ProcessConfigForm';
import { normalizeBroadcastStandard, resolveDefaultDecklinkFormat } from '../utils/broadcastStandard';
import { ServiceRestartTaskForm } from './modals/ServiceRestartTaskForm';
import { ForgeBuildTaskForm } from './modals/ForgeBuildTaskForm';
import { MediaCleanupTaskForm } from './modals/MediaCleanupTaskForm';
import { TaskTypePickerModal, type TaskCategory } from './modals/TaskTypePickerModal';
import { formatInputDesc, formatOutputDesc } from '../utils/formatters';
import { useIoDisplayContext } from '../hooks/useIoDisplayContext';
import { formatDateTime24h, formatTime24h } from '../utils/dateTimeFormat';
import { ResourceFilterBar } from './common/ResourceFilterBar';
import {
  collectAvailableIoTypes,
  computeCategoryCounts,
  DEFAULT_RESOURCE_FILTER_STATE,
  filterTasks,
  getTaskCategory,
  hasActiveResourceFilters,
  loadFilterState,
  saveFilterState,
  type ResourceFilterState,
} from '../utils/listFilters';
import {
  getActiveExecutionSignature,
  getOrchestratorAction,
  getOrchestratorActionStyle,
  hasStaleRunningTaskSnapshot,
  isMediaCleanupTask,
  isServiceOrchestratorTask,
  resolveCardExecutionState,
} from '../utils/taskOrchestratorHelpers';
import { 
  ImportIcon, 
  PlusIcon, 
  ClipboardIcon, 
  ExportIcon, 
  PencilIcon, 
  TrashIcon, 
  SourceIcon, 
  StopIcon,
  PlayIcon,
  ServerIcon,
  ForgeIcon
} from './Icons';
import { EngineLogo } from './common/EngineLogo';
import { PermissionLevelBadge } from './common/PermissionLevelBadge';
import { useTelemetry } from '../context/TelemetryContext';
import {
  canCreateService,
  canCreateTask,
  getDomainLevel,
  getTaskLevel,
  hasMinLevel,
  type EdgePermissionsSummary,
} from '../utils/permissions';

interface ScheduledTasksProps {
  API: string;
  taskExecutions: any[]; // Active executions from websocket telemetry
  permissions?: EdgePermissionsSummary | null;
  settings?: any;
}

export const ScheduledTasks: React.FC<ScheduledTasksProps> = ({ API, taskExecutions, permissions, settings }) => {
  const { t } = useTranslation();
  const ioDisplayCtx = useIoDisplayContext();
  const [tasks, setTasks] = useState<any[]>([]);
  const [allServices, setAllServices] = useState<any[]>([]);
  const [mediaStorages, setMediaStorages] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  
  // Modals state
  const [showAddModal, setShowAddModal] = useState(false);
  const [taskCreationStep, setTaskCreationStep] = useState<'picker' | 'form'>('picker');
  const [newTaskCategory, setNewTaskCategory] = useState<TaskCategory>('ffmpeg');
  const [editingTask, setEditingTask] = useState<any | null>(null);
  const [selectedTaskDetails, setSelectedTaskDetails] = useState<any | null>(null);
  const [viewingLogsExecutionId, setViewingLogsExecutionId] = useState<number | null>(null);
  const [logs, setLogs] = useState<any[]>([]);
  const [taskTriggerPending, setTaskTriggerPending] = useState<Record<number, boolean>>({});
  const [execStopPending, setExecStopPending] = useState<Record<number, boolean>>({});
  const [filterState, setFilterState] = useState<ResourceFilterState>(() =>
    loadFilterState('ffmpeg_gui_tasks_filter')
  );

  const handleFilterChange = (next: ResourceFilterState) => {
    setFilterState(next);
    saveFilterState('ffmpeg_gui_tasks_filter', next);
  };

  // Logs autoscroll reference
  const logsContainerRef = useRef<HTMLDivElement>(null);

  // File import reference
  const importFileRef = useRef<HTMLInputElement>(null);

  const hasVideoTask = (task: any) => {
    if (
      task.command?.startsWith('system://') ||
      task.input_config?.type === 'service_restart' ||
      task.input_config?.type === 'forge_build' ||
      task.input_config?.type === 'media_cleanup'
    ) {
      return false;
    }
    const isAudioOnlyCodec = task.codec_config?.vcodec === 'none';
    const hasVideoInput = task.input_config?.has_video !== false;
    return hasVideoInput && !isAudioOnlyCodec;
  };

  const fetchTasks = async (silent = false) => {
    try {
      if (!silent) setLoading(true);
      const r = await fetch(`${API}/tasks`);
      if (!r.ok) throw new Error('Failed to load tasks');
      setTasks(await r.json());
      setError(null);
    } catch (e: any) {
      setError(e.message);
    } finally {
      if (!silent) setLoading(false);
    }
  };

  const { subscribe, systemTelemetry } = useTelemetry();
  const hasLiveTelemetry = Boolean(systemTelemetry?.backend_version);
  const prevExecSigRef = useRef<string | null>(null);
  const staleSyncCooldownRef = useRef<number>(0);
  const selectedTaskIdRef = useRef<number | null>(null);

  const fetchAllServices = async () => {
    try {
      const res = await fetch(`${API}/processes`);
      if (res.ok) {
        setAllServices(await res.json());
      }
    } catch {}
  };

  const fetchMediaStorages = async () => {
    if (!hasMinLevel(getDomainLevel(permissions, 'media'), 'monitor')) return;
    try {
      const res = await fetch(`${API}/api/media/storages`);
      if (res.ok) {
        setMediaStorages(await res.json());
      }
    } catch {}
  };

  useEffect(() => {
    fetchTasks();
    fetchAllServices();
    fetchMediaStorages();
  }, []);

  useEffect(() => {
    selectedTaskIdRef.current = selectedTaskDetails?.task?.id ?? null;
  }, [selectedTaskDetails]);

  // Reconcile card metadata cleanly via WebSocket deltas (zero HTTP polling)
  useEffect(() => {
    const sig = getActiveExecutionSignature(taskExecutions);
    if (prevExecSigRef.current === null) {
      prevExecSigRef.current = sig;
    } else if (sig !== prevExecSigRef.current) {
      prevExecSigRef.current = sig;
      fetchTasks(true);
      if (selectedTaskIdRef.current !== null) {
        viewTaskDetails(selectedTaskIdRef.current);
      }
      return;
    }

    if (hasLiveTelemetry && hasStaleRunningTaskSnapshot(tasks, taskExecutions)) {
      const nowMs = Date.now();
      if (nowMs - staleSyncCooldownRef.current >= 1500) {
        staleSyncCooldownRef.current = nowMs;
        fetchTasks(true);
        if (selectedTaskIdRef.current !== null) {
          viewTaskDetails(selectedTaskIdRef.current);
        }
      }
    }
  }, [taskExecutions, tasks, hasLiveTelemetry]);

  // Subscribe to task logs via WebSocket on-demand (Zero HTTP polling)
  useEffect(() => {
    if (viewingLogsExecutionId === null) {
      setLogs([]);
      return;
    }

    const unsub = subscribe('task_logs', viewingLogsExecutionId, (msg: any) => {
      if (msg.reset) {
        setLogs(msg.lines || []);
      } else if (Array.isArray(msg.lines) && msg.lines.length > 0) {
        setLogs((prev) => [...prev, ...msg.lines]);
      }
    });

    return () => unsub();
  }, [viewingLogsExecutionId, subscribe]);

  // Autoscroll logs
  useEffect(() => {
    if (logsContainerRef.current) {
      logsContainerRef.current.scrollTop = logsContainerRef.current.scrollHeight;
    }
  }, [logs]);

  // Load task details when selected
  const viewTaskDetails = async (taskId: number) => {
    try {
      fetchAllServices();
      const r = await fetch(`${API}/tasks/${taskId}`);
      if (r.ok) {
        setSelectedTaskDetails(await r.json());
      }
    } catch {}
  };

  const handleClearTaskHistory = async (taskId: number) => {
    if (!window.confirm(t('tasks.clearHistoryConfirm', 'Are you sure you want to delete all execution history and logs for this task?'))) {
      return;
    }
    try {
      const r = await fetch(`${API}/tasks/${taskId}/executions`, { method: 'DELETE' });
      if (r.ok) {
        viewTaskDetails(taskId);
        fetchTasks();
      }
    } catch {}
  };

  // Handle Save (Create / Update)
  const handleSaveTask = async (payload: any) => {
    const isManual = payload.schedule_type === 'manual';
    const finalPayload: Record<string, any> = {
      ...payload,
      is_active: isManual
        ? true
        : (payload.is_active !== undefined ? payload.is_active : (editingTask ? editingTask.is_active : true))
    };
    if (editingTask?.config_revision) {
      finalPayload.expected_revision = editingTask.config_revision;
    }
    try {
      const url = editingTask ? `${API}/tasks/${editingTask.id}` : `${API}/tasks`;
      const method = editingTask ? 'PUT' : 'POST';
      const r = await fetch(url, {
        method,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(finalPayload)
      });
      if (!r.ok) {
        if (r.status === 409) {
          throw new Error(
            t(
              'common.concurrencyConflict',
              'This item was modified by another session. Please close and reopen it to load the latest changes before saving.'
            )
          );
        }
        const errData = await r.json();
        throw new Error(errData.detail || 'Failed to save task');
      }
      setShowAddModal(false);
      setEditingTask(null);
      fetchTasks();
    } catch (e: any) {
      alert(e.message);
      throw e;
    }
  };

  const handleEditClick = (task: any) => {
    setEditingTask(task);
    const isRestart = isServiceOrchestratorTask(task);
    const isForge = task.command === 'system://forge_build' || task.input_config?.type === 'forge_build';
    const isCleanup = isMediaCleanupTask(task);
    setNewTaskCategory(
      isRestart ? 'service_restart' : isCleanup ? 'media_cleanup' : isForge ? 'forge_build' : 'ffmpeg'
    );
    setTaskCreationStep('form');
    setShowAddModal(true);
  };

  const handleDeleteTask = async (taskId: number) => {
    if (!confirm('Are you sure you want to delete this task? All execution logs will be lost.')) return;
    try {
      const r = await fetch(`${API}/tasks/${taskId}`, { method: 'DELETE' });
      if (r.ok) {
        fetchTasks();
        if (selectedTaskDetails?.task.id === taskId) {
          setSelectedTaskDetails(null);
        }
      }
    } catch {}
  };

  const handleTriggerTask = async (taskId: number) => {
    setTaskTriggerPending(prev => ({ ...prev, [taskId]: true }));
    try {
      const r = await fetch(`${API}/tasks/${taskId}/trigger`, { method: 'POST' });
      if (r.ok) {
        fetchTasks(true);
        alert('Execution triggered successfully!');
      }
    } catch {} finally {
      setTaskTriggerPending(prev => {
        const next = { ...prev };
        delete next[taskId];
        return next;
      });
    }
  };

  const handleStopExecution = async (execId: number) => {
    setExecStopPending(prev => ({ ...prev, [execId]: true }));
    try {
      const r = await fetch(`${API}/tasks/executions/${execId}/stop`, { method: 'POST' });
      if (r.ok) {
        alert('Task execution stop signal sent.');
        fetchTasks(true);
      }
    } catch {} finally {
      setExecStopPending(prev => {
        const next = { ...prev };
        delete next[execId];
        return next;
      });
    }
  };

  const handleExportTask = async (task: any) => {
    try {
      const r = await fetch(`${API}/tasks/${task.id}/export`);
      if (r.ok) {
        const data = await r.json();
        const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
        const url = window.URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `ffmpeg_scheduled_task_${task.name.replace(/\s+/g, '_')}.json`;
        document.body.appendChild(a);
        a.click();
        a.remove();
      } else {
        alert('Failed to export task.');
      }
    } catch (err) {
      console.error("Error exporting task:", err);
    }
  };

  const handleCloneTask = async (task: any) => {
    try {
      const isServiceRestart = isServiceOrchestratorTask(task);
      const isForgeBuild = task.command === 'system://forge_build' || task.input_config?.type === 'forge_build';
      const isMediaCleanup = isMediaCleanupTask(task);
      const res = await fetch(`${API}/tasks`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: `${task.name} (Copy)`,
          alias: task.alias ? `${task.alias.slice(0, 7)}_copy`.slice(0, 12) : null,
          is_active: task.schedule_type === 'manual' ? true : false,
          command:
            task.command ||
            (isServiceRestart
              ? 'system://service_restart'
              : isMediaCleanup
                ? 'system://media_cleanup'
                : isForgeBuild
                  ? 'system://forge_build'
                  : null),
          input_config: task.input_config,
          output_config: task.output_config || {},
          codec_config: task.codec_config || {},
          filter_config: task.filter_config,
          ffmpeg_build_id: task.ffmpeg_build_id,
          schedule_type: task.schedule_type,
          schedule_cron: task.schedule_cron,
          schedule_datetime: task.schedule_datetime,
          duration_type: task.duration_type,
          duration_seconds: task.duration_seconds,
          duration_end_time: task.duration_end_time,
          retry_policy: task.retry_policy,
        })
      });
      if (res.ok) {
        fetchTasks();
        alert('Task cloned successfully!');
      } else {
        const errData = await res.json();
        alert(`Error cloning task: ${errData.detail || 'Unknown error'}`);
      }
    } catch (err) {
      console.error("Error cloning task:", err);
    }
  };

  const handleToggleTaskActive = async (taskId: number, currentActive: boolean) => {
    try {
      const res = await fetch(`${API}/tasks/${taskId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ is_active: !currentActive })
      });
      if (res.ok) {
        fetchTasks();
      }
    } catch (err) {
      console.error("Error toggling task active state:", err);
    }
  };

  const handleImportFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = async (evt) => {
      try {
        const json = JSON.parse(evt.target?.result as string);
        const response = await fetch(`${API}/tasks/import`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(json)
        });
        
        if (!response.ok) {
          const errData = await response.json();
          throw new Error(errData.detail || 'Import failed');
        }
        
        alert(`Successfully imported task(s).`);
        e.target.value = '';
        fetchTasks();
      } catch (err: any) {
        alert(`Import Error: ${err.message || err}`);
      }
    };
    reader.readAsText(file);
  };


  const getStatusBadgeClass = (status: string) => {
    switch (status) {
      case 'running': return 'bg-brand-lime text-black animate-pulse';
      case 'finished': return 'bg-green-500/20 text-green-400 border border-green-500/30';
      case 'error': return 'bg-red-500/20 text-red-400 border border-red-500/30';
      case 'stopped': return 'bg-yellow-500/20 text-yellow-400 border border-yellow-500/30';
      case 'interrupted': return 'bg-gray-500/20 text-gray-400 border border-gray-500/30';
      default: return 'bg-white/10 text-white/60';
    }
  };

  const canCreateAnyTask = canCreateTask(permissions);
  const canConvertService = canCreateService(permissions, 'ffmpeg_stream');
  const visibleTasks = tasks.filter(task => hasMinLevel(getTaskLevel(permissions, task), 'monitor'));

  const taskCategoryCounts = useMemo(
    () => computeCategoryCounts(visibleTasks, getTaskCategory),
    [visibleTasks]
  );
  const { inputTypes: taskInputTypes, outputTypes: taskOutputTypes } = useMemo(
    () => collectAvailableIoTypes(visibleTasks, (task) => getTaskCategory(task) === 'ffmpeg'),
    [visibleTasks]
  );
  const filteredTasks = useMemo(
    () => filterTasks(visibleTasks, filterState),
    [visibleTasks, filterState]
  );
  const activeFilteredTasks = filteredTasks.filter(t => t.schedule_type === 'manual' || t.is_active);
  const pausedFilteredTasks = filteredTasks.filter(t => t.schedule_type !== 'manual' && !t.is_active);
  const filtersActive = hasActiveResourceFilters(filterState);

  // Metrics
  const totalTasks = visibleTasks.length;
  const activeTasks = visibleTasks.filter(t => t.schedule_type === 'manual' || t.is_active).length;
  const recurringTasks = visibleTasks.filter(t => t.schedule_type === 'recurring').length;
  const runningExecutions = taskExecutions.length;

  const getOrchestratorBadgeLabel = (action: string) => {
    if (action === 'start') return t('tasks.serviceOrchestrator.badgeStart', 'SERVICE START');
    if (action === 'stop') return t('tasks.serviceOrchestrator.badgeStop', 'SERVICE STOP');
    return t('tasks.serviceRestart.badge', 'MAINTENANCE RESTART');
  };

  const renderOrchestratorCardSummary = (task: any) => {
    const orchAction = getOrchestratorAction(task.input_config);
    const orchStyle = getOrchestratorActionStyle(orchAction);
    const restartSids: number[] = Array.isArray(task.input_config?.service_ids) ? task.input_config.service_ids : [];
    const restartAllPending = orchAction === 'restart' && (task.input_config?.target_mode === 'all_pending_restart' || restartSids.length === 0);
    return (
      <p className="truncate text-xs">
        <span className="text-text-secondary font-medium">
          {t('tasks.serviceRestart.cardTargetServicesLabel', 'Target Services:')}{' '}
        </span>
        <strong className={`${orchStyle.accentTextClass} font-bold font-mono`}>
          {restartAllPending
            ? t('tasks.serviceRestart.cardAllPending', 'All Pending Restart Services')
            : restartSids.length === 1
              ? t('tasks.serviceRestart.cardServicesCount_one', '1 service')
              : t('tasks.serviceRestart.cardServicesCount', '{{count}} services', { count: restartSids.length })}
        </strong>
        <span className="text-text-secondary text-[11px] ml-1.5 font-medium">
          ({task.input_config?.stagger_delay_seconds ? t('tasks.serviceRestart.cardStaggerDelay', '{{delay}}s delay', { delay: task.input_config.stagger_delay_seconds }) : t('tasks.serviceRestart.cardConcurrent', 'concurrent')})
        </span>
        {orchAction === 'restart' && task.input_config?.only_if_running && (
          <span className="text-text-secondary text-[11px] ml-1.5 opacity-80">
            · {t('tasks.serviceRestart.onlyRunningFilter', 'only active')}
          </span>
        )}
        {orchAction === 'restart' && !restartAllPending && task.input_config?.only_if_pending_restart && (
          <span className="text-brand-orange text-[11px] ml-1.5 font-semibold">
            · {t('tasks.serviceRestart.onlyPendingBadge', 'only pending restart')}
          </span>
        )}
        {orchAction === 'start' && task.input_config?.reconcile_on_boot && (
          <span className="text-brand-lime text-[11px] ml-1.5 font-semibold">
            · {t('tasks.serviceOrchestrator.reconcileOnBootBadge', 'boot reconcile')}
          </span>
        )}
      </p>
    );
  };

  const renderMediaCleanupCardSummary = (task: any) => {
    const cfg = task.input_config || {};
    const stObj = mediaStorages.find((s: any) => Number(s.id) === Number(cfg.storage_id));
    const stLabel = stObj ? stObj.name : `Storage #${cfg.storage_id || '?'}`;
    const rules: string[] = [];
    if (cfg.max_age_hours) rules.push(`>${cfg.max_age_hours}h`);
    if (cfg.max_usage_percent) rules.push(`>${cfg.max_usage_percent}%`);
    if (cfg.purge_missing_records !== false) rules.push(t('tasks.mediaCleanup.cardMissingShort', 'orphans'));
    return (
      <p className="truncate text-xs">
        <span className="text-text-secondary font-medium">
          {t('tasks.mediaCleanup.cardScopeLabel', 'Scope:')}{' '}
        </span>
        <strong className="text-emerald-400 font-bold font-mono">{stLabel}</strong>
        <span className="text-text-secondary text-[11px] ml-1.5 font-medium">
          ({cfg.folder_id
            ? `folder #${cfg.folder_id}${cfg.include_subfolders === false ? ' · flat' : ' · recursive'}`
            : cfg.scope_cloudhub_only
              ? '_cloudhub/'
              : t('tasks.mediaCleanup.cardAllVolume', 'entire volume')})
        </span>
        {rules.length > 0 && (
          <span className="text-text-secondary text-[11px] ml-1.5 font-mono">
            · {rules.join(' · ')}
          </span>
        )}
      </p>
    );
  };

  return (
    <div className="space-y-4 animate-in fade-in slide-in-from-bottom-4 duration-500">
      
      {/* HEADER */}
      <header className="flex flex-col md:flex-row justify-between items-start md:items-center gap-6 mb-4">
        <div>
          <h1 className="text-2xl font-black tracking-tight text-[var(--text-primary)] uppercase mb-0.5">
            {t('tasks.title', 'Task Scheduling')}
          </h1>
          <p className="text-xs text-text-secondary">{t('tasks.subtitle', 'Automate batch jobs, recurring feeds and cron conversions.')}</p>
        </div>
        {canCreateAnyTask && (
          <div className="flex gap-4">
            <button 
              onClick={() => importFileRef.current?.click()} 
              className="pill-button bg-[var(--input-bg)] border border-[var(--glass-border)] text-[var(--text-primary)] hover:border-brand-lime/40 text-sm py-2.5 px-6 flex items-center gap-1.5"
            >
              <ImportIcon size={14} /> {t('tasks.importTask', 'IMPORT TASK')}
            </button>
            <input 
              type="file" 
              ref={importFileRef} 
              className="hidden" 
              accept=".json" 
              onChange={handleImportFileChange} 
            />
            <button 
              onClick={() => {
                setEditingTask(null);
                setNewTaskCategory('ffmpeg');
                setTaskCreationStep('picker');
                setShowAddModal(true);
              }}
              className="pill-button bg-brand-lime text-black font-black text-sm py-2.5 px-6 shadow-lg shadow-brand-lime/20 flex items-center gap-1.5"
            >
              <PlusIcon size={14} /> {t('tasks.newTask', 'CREATE TASK')}
            </button>
          </div>
        )}
      </header>

      {/* METRIC CARDS */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 md:gap-4">
        <div className="glass-card py-3 px-4 bg-white/5 border-white/5 flex flex-col justify-between">
          <span className="text-xs uppercase font-bold tracking-wider text-text-secondary">Total Tasks</span>
          <span className="text-2xl font-black text-[var(--text-primary)] mt-1">{totalTasks}</span>
        </div>
        <div className="glass-card py-3 px-4 bg-white/5 border-white/5 flex flex-col justify-between">
          <span className="text-xs uppercase font-bold tracking-wider text-text-secondary">Active Timers</span>
          <span className="text-2xl font-black text-brand-orange mt-1">{activeTasks}</span>
        </div>
        <div className="glass-card py-3 px-4 bg-white/5 border-white/5 flex flex-col justify-between">
          <span className="text-xs uppercase font-bold tracking-wider text-text-secondary">Recurring Cron</span>
          <span className="text-2xl font-black text-brand-blue mt-1">{recurringTasks}</span>
        </div>
        <div className="glass-card py-3 px-4 bg-white/5 border-white/5 flex flex-col justify-between">
          <span className="text-xs uppercase font-bold tracking-wider text-text-secondary">Active Executions</span>
          <span className="text-2xl font-black text-brand-lime mt-1 flex items-center gap-3">
            {runningExecutions}
            {runningExecutions > 0 && <span className="w-2.5 h-2.5 rounded-full bg-brand-lime animate-pulse"></span>}
          </span>
        </div>
      </div>

      {/* FILTER BAR */}
      {visibleTasks.length > 0 && (
        <ResourceFilterBar
          value={filterState}
          onChange={handleFilterChange}
          totalCount={visibleTasks.length}
          filteredCount={filteredTasks.length}
          ffmpegCategoryValue="ffmpeg"
          searchPlaceholder={t('filtersBar.searchPlaceholderTasks', 'Search tasks by name, alias, ID, cron, device...')}
          categories={['ffmpeg', 'service_restart', 'media_cleanup', 'forge_build', 'system'].map((cat) => ({
            value: cat,
            label: t(`filtersBar.taskCat_${cat}`, cat),
            count: taskCategoryCounts[cat] || 0,
          }))}
          inputOptions={taskInputTypes.map((io) => ({
            value: io,
            label: t(`filtersBar.io_${io}`, io.toUpperCase()),
          }))}
          outputOptions={taskOutputTypes.map((io) => ({
            value: io,
            label: t(`filtersBar.io_${io}`, io.toUpperCase()),
          }))}
          scheduleOptions={[
            { value: 'recurring', label: t('filtersBar.scheduleRecurring', 'Recurring (Cron)') },
            { value: 'one_shot', label: t('filtersBar.scheduleOneShot', 'One-Shot') },
            { value: 'manual', label: t('filtersBar.scheduleManual', 'Manual (On-Demand)') },
          ]}
        />
      )}

      {/* TASKS LIST - TWO STACKS (ACTIVE VS DISABLED) */}
      {!loading && !error && filtersActive && filteredTasks.length === 0 ? (
        <div className="glass-card p-8 text-center space-y-3">
          <p className="text-sm font-bold text-[var(--text-primary)]">
            {t('filtersBar.noResultsTitle', 'No matches for the active filters')}
          </p>
          <p className="text-xs text-[var(--text-secondary)]">
            {t('filtersBar.noResultsHint', 'Try relaxing the search query or resetting category/I/O filters.')}
          </p>
          <button
            type="button"
            onClick={() => handleFilterChange({ ...DEFAULT_RESOURCE_FILTER_STATE })}
            className="pill-button bg-[var(--input-bg)] border border-[var(--glass-border)] text-[var(--text-primary)] hover:border-brand-lime/40 hover:text-brand-lime text-xs py-1.5 px-4 cursor-pointer"
          >
            {t('filtersBar.clear', 'Clear filters')}
          </button>
        </div>
      ) : (
      <div className="space-y-6">
        {/* Active & On-Demand Tasks */}
        <div className="glass-card p-4 md:p-5 bg-white/5 border-white/5">
          <h2 className="text-xl font-bold mb-3 text-[var(--text-primary)]">{t('tasks.activeAndOnDemand', 'Active & On-Demand Tasks')}</h2>
          
          {loading ? (
            <div className="py-12 text-center text-text-secondary animate-pulse">{t('common.loading', 'Loading task configurations...')}</div>
          ) : error ? (
            <div className="py-8 text-center text-red-400 font-bold border border-red-500/20 rounded-2xl bg-red-500/5">{error}</div>
          ) : activeFilteredTasks.length === 0 ? (
            <div className="py-12 text-center text-white/20 italic border border-dashed border-white/5 rounded-2xl">
              {t('tasks.noActiveTasks', 'No active or on-demand tasks.')}
            </div>
          ) : (
            <div className="divide-y divide-white/5">
              {activeFilteredTasks.map(task => {
                const cardExecState = resolveCardExecutionState(task, taskExecutions, hasLiveTelemetry);
                const exec: typeof task.last_execution = cardExecState.exec;
                const isRunning = cardExecState.isRunning;
                const isServiceRestart = isServiceOrchestratorTask(task);
                const isForgeBuild = task.command === 'system://forge_build' || task.input_config?.type === 'forge_build';
                const isMediaCleanup = isMediaCleanupTask(task);
                const orchAction = isServiceRestart ? getOrchestratorAction(task.input_config) : 'restart';
                const orchStyle = isServiceRestart ? getOrchestratorActionStyle(orchAction, false) : null;
                const taskLvl = getTaskLevel(permissions, task);
                const canOperateTask = hasMinLevel(taskLvl, 'operate');
                const canManageTask = hasMinLevel(taskLvl, 'manage');
                const canAdminTask = hasMinLevel(taskLvl, 'admin');
                return (
                  <div 
                    key={task.id} 
                    onClick={() => {
                      if (exec && exec.id) {
                        setViewingLogsExecutionId(exec.id);
                      } else {
                        viewTaskDetails(task.id);
                      }
                    }}
                    className={`py-3.5 flex flex-col md:flex-row md:items-center justify-between gap-4 transition-all px-2 cursor-pointer ${
                      isRunning
                        ? 'border border-brand-lime/30 rounded-xl bg-brand-lime/[0.02] px-3 my-1 shadow-sm shadow-brand-lime/5 hover:bg-brand-lime/[0.05]'
                        : task.is_system 
                          ? 'border border-brand-orange/30 rounded-xl bg-brand-orange/[0.02] px-3 my-1 shadow-sm shadow-brand-orange/5 hover:bg-brand-orange/[0.05]' 
                          : orchStyle
                            ? orchStyle.cardBorderClass
                            : isMediaCleanup
                              ? 'border border-emerald-500/30 rounded-xl bg-emerald-500/[0.02] px-3 my-1 shadow-sm shadow-emerald-500/5 hover:bg-emerald-500/[0.05]'
                              : isForgeBuild
                                ? 'border border-brand-orange/30 rounded-xl bg-brand-orange/[0.02] px-3 my-1 shadow-sm shadow-brand-orange/5 hover:bg-brand-orange/[0.05]'
                                : 'hover:bg-white/[0.02] rounded-xl'
                    }`}
                  >
                    <div className="flex-1 space-y-0.5 min-w-0">
                      <div className="flex items-center gap-3 flex-wrap">
                        <div className="flex items-center gap-2 min-w-0">
                          {!task.is_system && !isServiceRestart && !isForgeBuild && !isMediaCleanup && (
                            <EngineLogo softwareType="ffmpeg" size={16} API={API} />
                          )}
                          {isForgeBuild && (
                            <ForgeIcon size={16} className="text-brand-orange shrink-0" />
                          )}
                          <h3 className="font-bold text-lg truncate text-[var(--text-primary)]">
                            {task.is_system && (task.name === 'System Log Rotation and Retention Cleanup' || task.command === 'system://log_rotate')
                              ? t('tasks.systemLogTaskName', 'System Log Rotation and Retention Cleanup')
                              : task.is_system && (task.name === 'System SSL/TLS Certificate Auto-Renewal Routine' || task.command === 'system://ssl_renew')
                              ? t('tasks.systemSslTaskName', 'System SSL/TLS Certificate Auto-Renewal Routine')
                              : task.name}
                            {task.alias && (
                              <span className="text-xs font-semibold text-text-secondary ml-1.5 opacity-80" title={`LCD Alias: ${task.alias}`}>
                                [{task.alias}]
                              </span>
                            )}
                          </h3>
                        </div>
                        {task.is_system && (
                          <span className="text-[9px] font-black px-2 py-0.5 rounded uppercase tracking-wider bg-brand-orange/15 text-brand-orange border border-brand-orange/30">
                            {t('tasks.systemBadge', 'SYSTEM')}
                          </span>
                        )}
                        {isServiceRestart && orchStyle && (
                          <span className={`text-[9px] font-black px-2 py-0.5 rounded uppercase tracking-wider ${orchStyle.badgeClass}`}>
                            {getOrchestratorBadgeLabel(orchAction)}
                          </span>
                        )}
                        {isMediaCleanup && (
                          <>
                            <span className="text-[9px] font-black px-2 py-0.5 rounded uppercase tracking-wider bg-emerald-500/15 text-emerald-400 border border-emerald-500/30">
                              {t('tasks.mediaCleanup.badge', 'MEDIA CLEANUP')}
                            </span>
                            {task.input_config?.dry_run && (
                              <span className="text-[9px] font-black px-2 py-0.5 rounded uppercase tracking-wider bg-amber-500/15 text-amber-400 border border-amber-500/30">
                                {t('tasks.mediaCleanup.dryRunBadge', 'DRY RUN')}
                              </span>
                            )}
                          </>
                        )}
                        {isForgeBuild && (
                          <span className="text-[9px] font-black px-2 py-0.5 rounded uppercase tracking-wider bg-brand-orange/15 text-brand-orange border border-brand-orange/30">
                            {t('tasks.forgeBuild.badge', 'FORGE BUILD')}
                          </span>
                        )}
                        <span className={`text-[9px] font-black px-2 py-0.5 rounded uppercase tracking-wider ${
                          task.schedule_type === 'recurring' ? 'bg-brand-blue/10 text-brand-blue border border-brand-blue/20' :
                          task.schedule_type === 'one_shot' ? 'bg-brand-orange/10 text-brand-orange border border-brand-orange/20' :
                          'bg-[var(--input-bg)] text-text-secondary border border-[var(--glass-border)]'
                        }`}>
                          {task.schedule_type === 'recurring' ? t('tasks.scheduleTypes.recurring', 'recurring') :
                           task.schedule_type === 'one_shot' ? t('tasks.scheduleTypes.oneShot', 'one-shot') :
                           task.schedule_type}
                        </span>
                        <PermissionLevelBadge level={taskLvl} />
                        {exec?.retry_count > 0 && (
                          isRunning || exec?.status === 'retrying' ? (
                            <span className="text-[9px] bg-brand-orange/20 text-brand-orange border border-brand-orange/30 px-2 py-0.5 rounded font-black animate-pulse flex items-center gap-1">
                              ⚠️ RESCUED {exec.retry_count}/{task.retry_policy?.max_retries || '∞'}
                            </span>
                          ) : exec?.status === 'finished' || exec?.status === 'completed' ? (
                            <span className="text-[9px] bg-emerald-500/10 text-emerald-400 border border-emerald-500/20 px-2 py-0.5 rounded font-bold flex items-center gap-1" title={`Completed successfully after ${exec.retry_count} watchdog retries`}>
                              ✓ RESCUED ({exec.retry_count})
                            </span>
                          ) : (
                            <span className="text-[9px] bg-red-500/20 text-red-400 border border-red-500/30 px-2 py-0.5 rounded font-bold flex items-center gap-1" title="Failed after retrying">
                              ⚠️ FAILED ({exec.retry_count})
                            </span>
                          )
                        )}
                        {task.dependencies && task.dependencies.length > 0 && task.dependencies.map((d: any, idx: number) => (
                          <span 
                            key={idx}
                            className={`text-[9px] px-2 py-0.5 rounded font-bold flex items-center gap-1 ${
                              d.is_remote_peer 
                                ? 'bg-cyan-500/20 text-cyan-400 border border-cyan-500/30' 
                                : 'bg-emerald-500/20 text-emerald-400 border border-emerald-500/30'
                            }`}
                            title={d.is_remote_peer 
                              ? `Federated remote peer: ${d.service_name ? `${d.service_name} @ ${d.peer_name}` : (d.peer_name || d.provider_name)}` 
                              : `Depends on auxiliary service: ${d.provider_name}`}
                          >
                            {d.is_remote_peer ? '🌐' : '🔗'} {d.is_remote_peer && d.service_name ? `${d.peer_name} · ${d.service_name}` : (d.peer_name || d.provider_name)}
                          </span>
                        ))}
                        {task.retry_policy?.max_retries > 0 && (!exec || exec.retry_count === 0 || exec.status !== 'running') && (
                          <span className="text-[9px] bg-brand-blue/20 text-brand-blue border border-brand-blue/30 px-2 py-0.5 rounded font-black flex items-center gap-1" title={`Watchdog active (${task.retry_policy.max_retries} max retries)`}>
                            🛡️ WATCHDOG ({task.retry_policy.max_retries})
                          </span>
                        )}
                        {task.schedule_type === 'manual' ? (
                          <span 
                            title={t('tasks.onDemandHelp', 'This task runs exclusively on-demand via the Play button or API')}
                            className="text-[9px] font-black px-2 py-0.5 rounded uppercase tracking-wider border flex items-center gap-1.5 bg-amber-500/10 text-amber-400 border-amber-500/20 select-none"
                          >
                            <span className="w-1.5 h-1.5 rounded-full bg-amber-400"></span>
                            {t('tasks.onDemand', 'On-Demand')}
                          </span>
                        ) : task.is_system || !canManageTask ? (
                          <span 
                            title={task.is_system ? "Managed via Settings > General > Logging" : t('tasks.pauseSchedule', 'Automated schedule')}
                            className="text-[9px] font-black px-2 py-0.5 rounded uppercase tracking-wider border flex items-center gap-1.5 opacity-80 bg-green-500/10 text-green-400 border-green-500/20 select-none"
                          >
                            <span className="w-1.5 h-1.5 rounded-full bg-green-400"></span>
                            {t('common.enabled', 'Active')}
                          </span>
                        ) : (
                          <button 
                            onClick={(e) => {
                              e.stopPropagation();
                              handleToggleTaskActive(task.id, task.is_active);
                            }}
                            className="text-[9px] font-black px-2 py-0.5 rounded uppercase tracking-wider transition-all border flex items-center gap-1.5 bg-green-500/10 text-green-400 border-green-500/20 hover:bg-green-500/20 cursor-pointer"
                            title={t('tasks.pauseSchedule', 'Pause automated schedule')}
                          >
                            <span className="w-1.5 h-1.5 rounded-full bg-green-400"></span>
                            {t('common.enabled', 'Active')}
                          </button>
                        )}
                      </div>

                      <div className="text-xs text-text-secondary space-y-1">
                        {task.is_system ? (
                          <p className="truncate">
                            {t('tasks.systemActionLabel', 'System Action:')} <strong className="text-brand-orange font-medium">{t('tasks.systemLogTaskRoutine', 'Log Retention & Cleanup Routine')}</strong>
                          </p>
                        ) : isServiceRestart ? (
                          renderOrchestratorCardSummary(task)
                        ) : isMediaCleanup ? (
                          renderMediaCleanupCardSummary(task)
                        ) : isForgeBuild ? (
                          <p className="truncate text-xs">
                            <span className="text-text-secondary font-medium">
                              {t('tasks.forgeBuild.cardTargetLabel', 'Forge Targets:')}{' '}
                            </span>
                            <strong className="text-brand-orange font-bold font-mono">
                              {(task.input_config?.target_mode === 'all_pending' || !(task.input_config?.build_ids?.length))
                                ? t('tasks.forgeBuild.modeAllPending', 'All Pending Profiles')
                                : t('tasks.forgeBuild.cardProfilesCount', '{{count}} profile(s)', { count: (task.input_config?.build_ids || []).length })}
                            </strong>
                            <span className="text-text-secondary text-[11px] ml-1.5 font-mono">
                              (-j{task.input_config?.max_jobs || 'auto'})
                            </span>
                          </p>
                        ) : (
                          <>
                            {(() => {
                              const inLabel = formatInputDesc(task.input_config, ioDisplayCtx);
                              const outLabel = formatOutputDesc(task.output_config, ioDisplayCtx);
                              return (
                                <>
                                  <p className="truncate" title={inLabel}>
                                    {t('tasks.inputLabel', 'Input:')} <code className="text-[var(--text-primary)] font-mono">{inLabel}</code>
                                  </p>
                                  <p className="truncate" title={outLabel}>
                                    {t('tasks.outputLabel', 'Output:')} <code className="text-[var(--text-primary)] font-mono">{outLabel}</code>
                                  </p>
                                </>
                              );
                            })()}
                          </>
                        )}
                        {isRunning ? (
                          <div className="flex gap-x-3 gap-y-1 mt-1 text-xs text-text-secondary flex-wrap items-center font-mono tabular-nums">
                            <span>PID: <strong className="text-[var(--text-primary)] inline-block min-w-[5ch]">{exec.pid || 'N/A'}</strong></span>
                            <span className="opacity-20 select-none">|</span>
                            <span>CPU: <strong className="text-[var(--text-primary)] inline-block min-w-[4ch] text-right">{exec.cpu || 0}%</strong></span>
                            <span className="opacity-20 select-none">|</span>
                            <span>RAM: <strong className="text-[var(--text-primary)] inline-block min-w-[6ch] text-right">{exec.ram || 0} MB</strong></span>
                            {hasVideoTask(task) && exec.fps && exec.fps !== '0' && exec.fps !== '0.0' && exec.fps !== 'N/A' && (
                              <>
                                <span className="opacity-20 select-none">|</span>
                                <span>FPS: <strong className="text-[var(--text-primary)] inline-block min-w-[4ch] text-right">{exec.fps}</strong></span>
                              </>
                            )}
                            {exec.bitrate && exec.bitrate !== 'N/A' && exec.bitrate !== '0 kb/s' && exec.bitrate !== '0.0kbits/s' && (
                              <>
                                <span className="opacity-20 select-none">|</span>
                                <span>Bitrate: <strong className="text-[var(--text-primary)] inline-block min-w-[9ch] text-right">{exec.bitrate}</strong></span>
                              </>
                            )}
                            {exec.speed && exec.speed !== '0x' && exec.speed !== '0.00x' && exec.speed !== 'N/A' && (
                              <>
                                <span className="opacity-20 select-none">|</span>
                                <span>Speed: <strong className="text-[var(--text-primary)] inline-block min-w-[5ch] text-right">{exec.speed}</strong></span>
                              </>
                            )}
                          </div>
                        ) : (
                          <>
                            {task.schedule_type === 'recurring' && (
                              <p>
                                {t('tasks.cronExpressionLabel', 'Cron Expression:')} <code className="text-brand-lime font-mono">{task.schedule_cron}</code>
                              </p>
                            )}
                            {task.schedule_type === 'one_shot' && (
                              <p>
                                {t('tasks.targetDateLabel', 'Target Date:')} <strong className="text-[var(--text-primary)] font-mono">{formatDateTime24h(task.schedule_datetime, { includeSeconds: true, includeTz: true })}</strong>
                              </p>
                            )}
                            {task.next_run && (
                              <p>
                                {t('tasks.nextExecutionLabel', 'Next execution:')} <strong className="text-brand-orange font-mono">{formatDateTime24h(task.next_run, { includeSeconds: true, includeTz: true })}</strong>
                              </p>
                            )}
                            {exec && !isRunning && (
                              <p className="flex items-center gap-2 mt-1">
                                <span className="text-[10px] uppercase font-bold text-text-secondary tracking-widest">{t('tasks.lastExecutionLabel', 'Last Execution:')}</span>
                                <span className={`inline-block text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-md ${getStatusBadgeClass(exec.status)}`}>
                                  {exec.status}
                                </span>
                              </p>
                            )}
                          </>
                        )}
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-3" onClick={(e) => e.stopPropagation()}>

                      <button 
                        disabled={taskTriggerPending[task.id]}
                        onClick={() => viewTaskDetails(task.id)}
                        className="w-9 h-9 rounded-xl bg-zinc-800 text-zinc-300 hover:bg-zinc-700 hover:text-white border border-[var(--glass-border)] transition-all flex items-center justify-center disabled:opacity-50"
                        title={t('tasks.runHistory', 'View Run History')}
                      >
                        📜
                      </button>
                      
                      {canOperateTask && (isRunning ? (
                        <button 
                          disabled={execStopPending[exec.id]}
                          onClick={() => handleStopExecution(exec.id)}
                          className="w-9 h-9 rounded-xl bg-red-500/10 text-red-400 hover:bg-red-500/20 border border-red-500/30 flex items-center justify-center transition-all disabled:opacity-50"
                          title="Abort Execution"
                        >
                          {execStopPending[exec.id] ? (
                            <span className="w-4 h-4 border-2 border-red-400 border-t-transparent rounded-full animate-spin" />
                          ) : (
                            <StopIcon size={16} />
                          )}
                        </button>
                      ) : (
                        <button 
                          disabled={taskTriggerPending[task.id]}
                          onClick={() => handleTriggerTask(task.id)}
                          className="w-9 h-9 rounded-xl bg-brand-lime/10 text-brand-lime hover:bg-brand-lime/20 border border-brand-lime/30 flex items-center justify-center transition-all disabled:opacity-50"
                          title="Run Now"
                        >
                          {taskTriggerPending[task.id] ? (
                            <span className="w-4 h-4 border-2 border-brand-lime border-t-transparent rounded-full animate-spin" />
                          ) : (
                            <PlayIcon size={16} />
                          )}
                        </button>
                      ))}

                      {!task.is_system && canAdminTask && (
                        <>
                          <button 
                            disabled={taskTriggerPending[task.id]}
                            onClick={() => handleCloneTask(task)}
                            className="w-9 h-9 rounded-xl bg-white/5 hover:bg-white/10 flex items-center justify-center border border-white/10 transition-all hover:scale-105 disabled:opacity-50 disabled:pointer-events-none"
                            title="Clone Task"
                          >
                            <ClipboardIcon size={16} />
                          </button>

                          {!isServiceRestart && !isForgeBuild && !isMediaCleanup && canConvertService && (
                            <button 
                              disabled={taskTriggerPending[task.id]}
                              onClick={async () => {
                                try {
                                  const res = await fetch(`${API}/tasks/${task.id}/clone-as-service`, { method: 'POST' });
                                  if (!res.ok) throw new Error('Failed to clone task as service');
                                  alert(t('common.clonedSuccess', 'Cloned successfully!'));
                                  fetchTasks();
                                } catch (err: any) {
                                  alert(err.message || 'Error cloning task as service');
                                }
                              }}
                              className="w-9 h-9 rounded-xl bg-white/5 hover:bg-white/10 flex items-center justify-center border border-white/10 transition-all hover:scale-105 text-brand-orange disabled:opacity-50 disabled:pointer-events-none"
                              title={t('tasks.cloneAsService', 'Copy as Service')}
                            >
                              <ServerIcon size={16} />
                            </button>
                          )}

                          <button 
                            disabled={taskTriggerPending[task.id]}
                            onClick={() => handleExportTask(task)}
                            className="w-9 h-9 rounded-xl bg-white/5 hover:bg-white/10 flex items-center justify-center border border-white/10 transition-all hover:scale-105 disabled:opacity-50 disabled:pointer-events-none"
                            title="Export Task"
                          >
                            <ExportIcon size={16} />
                          </button>
                        </>
                      )}

                      {!task.is_system && canManageTask && (
                        <button 
                          disabled={taskTriggerPending[task.id]}
                          onClick={() => handleEditClick(task)}
                          className="w-9 h-9 rounded-xl bg-white/5 hover:bg-white/10 flex items-center justify-center border border-white/10 transition-all hover:scale-105 disabled:opacity-50 disabled:pointer-events-none"
                          title="Edit Task"
                        >
                          <PencilIcon size={16} />
                        </button>
                      )}

                      {!task.is_system && canAdminTask && (
                        <button 
                          disabled={taskTriggerPending[task.id]}
                          onClick={() => handleDeleteTask(task.id)}
                          className="w-9 h-9 rounded-xl bg-red-500/10 hover:bg-red-500/20 text-red-400 flex items-center justify-center border border-red-500/20 transition-all hover:scale-105 disabled:opacity-50 disabled:pointer-events-none"
                          title="Delete Task"
                        >
                          <TrashIcon size={16} />
                        </button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Paused Scheduled Tasks */}
        <div className="glass-card p-4 md:p-5 bg-white/5 border-white/5">
          <h2 className="text-xl font-bold mb-3 text-text-secondary">{t('tasks.pausedScheduledTasks', 'Paused Scheduled Tasks (Standby)')}</h2>
          
          {loading ? (
            <div className="py-12 text-center text-text-secondary animate-pulse">{t('common.loading', 'Loading task configurations...')}</div>
          ) : pausedFilteredTasks.length === 0 ? (
            <div className="py-12 text-center text-white/20 italic border border-dashed border-white/5 rounded-2xl">
              {t('tasks.noDisabledTasks', 'No paused scheduled tasks.')}
            </div>
          ) : (
            <div className="divide-y divide-white/5">
              {pausedFilteredTasks.map(task => {
                const cardExecState = resolveCardExecutionState(task, taskExecutions, hasLiveTelemetry);
                const exec: typeof task.last_execution = cardExecState.exec;
                const isRunning = cardExecState.isRunning;
                const isServiceRestart = isServiceOrchestratorTask(task);
                const isForgeBuild = task.command === 'system://forge_build' || task.input_config?.type === 'forge_build';
                const isMediaCleanup = isMediaCleanupTask(task);
                const orchAction = isServiceRestart ? getOrchestratorAction(task.input_config) : 'restart';
                const orchStyle = isServiceRestart ? getOrchestratorActionStyle(orchAction, true) : null;
                const taskLvl = getTaskLevel(permissions, task);
                const canOperateTask = hasMinLevel(taskLvl, 'operate');
                const canManageTask = hasMinLevel(taskLvl, 'manage');
                const canAdminTask = hasMinLevel(taskLvl, 'admin');
                return (
                  <div 
                    key={task.id} 
                    onClick={() => {
                      if (exec && exec.id) {
                        setViewingLogsExecutionId(exec.id);
                      } else {
                        viewTaskDetails(task.id);
                      }
                    }}
                    className={`py-3.5 flex flex-col md:flex-row md:items-center justify-between gap-4 transition-all px-2 opacity-75 hover:opacity-100 cursor-pointer ${
                      isRunning
                        ? 'border border-brand-lime/30 rounded-xl bg-brand-lime/[0.02] px-3 my-1 shadow-sm shadow-brand-lime/5 hover:bg-brand-lime/[0.05]'
                        : task.is_system 
                          ? 'border border-white/10 rounded-xl bg-white/[0.01] px-3 my-1 hover:bg-white/[0.03]'
                          : orchStyle
                            ? orchStyle.cardBorderClass
                            : isMediaCleanup
                              ? 'border border-emerald-500/20 rounded-xl bg-emerald-500/[0.01] px-3 my-1 hover:bg-emerald-500/[0.03]'
                              : isForgeBuild
                                ? 'border border-brand-orange/20 rounded-xl bg-brand-orange/[0.01] px-3 my-1 hover:bg-brand-orange/[0.03]'
                                : 'hover:bg-white/[0.02] rounded-xl'
                    }`}
                  >
                    <div className="flex-1 space-y-0.5 min-w-0">
                      <div className="flex items-center gap-3 flex-wrap">
                        <div className="flex items-center gap-2 min-w-0">
                          <h3 className="font-bold text-lg truncate text-text-secondary">
                            {task.is_system && (task.name === 'System Log Rotation and Retention Cleanup' || task.command === 'system://log_rotate')
                              ? t('tasks.systemLogTaskName', 'System Log Rotation and Retention Cleanup')
                              : task.is_system && (task.name === 'System SSL/TLS Certificate Auto-Renewal Routine' || task.command === 'system://ssl_renew')
                              ? t('tasks.systemSslTaskName', 'System SSL/TLS Certificate Auto-Renewal Routine')
                              : task.name}
                            {task.alias && (
                              <span className="text-xs font-semibold text-text-secondary ml-1.5 opacity-80" title={`LCD Alias: ${task.alias}`}>
                                [{task.alias}]
                              </span>
                            )}
                          </h3>
                        </div>
                        {task.is_system && (
                          <span className="text-[9px] font-black px-2 py-0.5 rounded uppercase tracking-wider bg-[var(--input-bg)] text-text-secondary border border-[var(--glass-border)]">
                            {t('tasks.systemBadge', 'SYSTEM')}
                          </span>
                        )}
                        {isServiceRestart && orchStyle && (
                          <span className={`text-[9px] font-black px-2 py-0.5 rounded uppercase tracking-wider ${orchStyle.badgeClass}`}>
                            {getOrchestratorBadgeLabel(orchAction)}
                          </span>
                        )}
                        {isMediaCleanup && (
                          <>
                            <span className="text-[9px] font-black px-2 py-0.5 rounded uppercase tracking-wider bg-emerald-500/15 text-emerald-400 border border-emerald-500/30">
                              {t('tasks.mediaCleanup.badge', 'MEDIA CLEANUP')}
                            </span>
                            {task.input_config?.dry_run && (
                              <span className="text-[9px] font-black px-2 py-0.5 rounded uppercase tracking-wider bg-amber-500/15 text-amber-400 border border-amber-500/30">
                                {t('tasks.mediaCleanup.dryRunBadge', 'DRY RUN')}
                              </span>
                            )}
                          </>
                        )}
                        {isForgeBuild && (
                          <span className="text-[9px] font-black px-2 py-0.5 rounded uppercase tracking-wider bg-brand-orange/15 text-brand-orange border border-brand-orange/30">
                            {t('tasks.forgeBuild.badge', 'FORGE BUILD')}
                          </span>
                        )}
                        <span className="text-[9px] font-black px-2 py-0.5 rounded uppercase tracking-wider bg-[var(--input-bg)] text-text-secondary border border-[var(--glass-border)]">
                          {task.schedule_type === 'recurring' ? t('tasks.scheduleTypes.recurring', 'recurring') :
                           task.schedule_type === 'one_shot' ? t('tasks.scheduleTypes.oneShot', 'one-shot') :
                           task.schedule_type}
                        </span>
                        <PermissionLevelBadge level={taskLvl} />
                        {exec?.retry_count > 0 && (
                          isRunning || exec?.status === 'retrying' ? (
                            <span className="text-[9px] bg-brand-orange/20 text-brand-orange border border-brand-orange/30 px-2 py-0.5 rounded font-black animate-pulse flex items-center gap-1">
                              ⚠️ RESCUED {exec.retry_count}/{task.retry_policy?.max_retries || '∞'}
                            </span>
                          ) : exec?.status === 'finished' || exec?.status === 'completed' ? (
                            <span className="text-[9px] bg-emerald-500/10 text-emerald-400 border border-emerald-500/20 px-2 py-0.5 rounded font-bold flex items-center gap-1" title={`Completed successfully after ${exec.retry_count} watchdog retries`}>
                              ✓ RESCUED ({exec.retry_count})
                            </span>
                          ) : (
                            <span className="text-[9px] bg-red-500/20 text-red-400 border border-red-500/30 px-2 py-0.5 rounded font-bold flex items-center gap-1" title="Failed after retrying">
                              ⚠️ FAILED ({exec.retry_count})
                            </span>
                          )
                        )}
                        {task.dependencies && task.dependencies.length > 0 && task.dependencies.map((d: any, idx: number) => (
                          <span 
                            key={idx}
                            className={`text-[9px] px-2 py-0.5 rounded font-bold flex items-center gap-1 ${
                              d.is_remote_peer 
                                ? 'bg-cyan-500/20 text-cyan-400 border border-cyan-500/30' 
                                : 'bg-emerald-500/20 text-emerald-400 border border-emerald-500/30'
                            }`}
                            title={d.is_remote_peer 
                              ? `Federated remote peer: ${d.service_name ? `${d.service_name} @ ${d.peer_name}` : (d.peer_name || d.provider_name)}` 
                              : `Depends on auxiliary service: ${d.provider_name}`}
                          >
                            {d.is_remote_peer ? '🌐' : '🔗'} {d.is_remote_peer && d.service_name ? `${d.peer_name} · ${d.service_name}` : (d.peer_name || d.provider_name)}
                          </span>
                        ))}
                        {task.retry_policy?.max_retries > 0 && (!exec || exec.retry_count === 0 || exec.status !== 'running') && (
                          <span className="text-[9px] bg-brand-blue/20 text-brand-blue border border-brand-blue/30 px-2 py-0.5 rounded font-black flex items-center gap-1" title={`Watchdog active (${task.retry_policy.max_retries} max retries)`}>
                            🛡️ WATCHDOG ({task.retry_policy.max_retries})
                          </span>
                        )}
                        {task.is_system || !canManageTask ? (
                          <span 
                            title={task.is_system ? "Managed via Settings > General > Logging" : t('tasks.resumeSchedule', 'Scheduled')}
                            className="text-[9px] font-black px-2 py-0.5 rounded uppercase tracking-wider border flex items-center gap-1.5 opacity-80 bg-[var(--input-bg)] text-text-secondary border border-[var(--glass-border)]"
                          >
                            <span className="w-1.5 h-1.5 rounded-full bg-white/20"></span>
                            {t('common.disabled', 'Disabled')}
                          </span>
                        ) : (
                          <button 
                            onClick={(e) => {
                              e.stopPropagation();
                              handleToggleTaskActive(task.id, task.is_active);
                            }}
                            className="text-[9px] font-black px-2 py-0.5 rounded uppercase tracking-wider transition-all border flex items-center gap-1.5 bg-[var(--input-bg)] text-text-secondary border border-[var(--glass-border)] hover:bg-white/10 cursor-pointer"
                            title={t('tasks.resumeSchedule', 'Resume automated schedule')}
                          >
                            <span className="w-1.5 h-1.5 rounded-full bg-white/20"></span>
                            {t('common.disabled', 'Disabled')}
                          </button>
                        )}
                      </div>

                      <div className="text-xs text-text-secondary space-y-1">
                        {task.is_system ? (
                          <p className="truncate">
                            {t('tasks.systemActionLabel', 'System Action:')} <strong className="text-text-secondary font-medium">{t('tasks.systemLogTaskRoutine', 'Log Retention & Cleanup Routine')}</strong>
                          </p>
                        ) : isServiceRestart ? (
                          renderOrchestratorCardSummary(task)
                        ) : isMediaCleanup ? (
                          renderMediaCleanupCardSummary(task)
                        ) : isForgeBuild ? (
                          <p className="truncate text-xs">
                            <span className="text-text-secondary font-medium">
                              {t('tasks.forgeBuild.cardTargetLabel', 'Forge Targets:')}{' '}
                            </span>
                            <strong className="text-brand-orange font-bold font-mono">
                              {(task.input_config?.target_mode === 'all_pending' || !(task.input_config?.build_ids?.length))
                                ? t('tasks.forgeBuild.modeAllPending', 'All Pending Profiles')
                                : t('tasks.forgeBuild.cardProfilesCount', '{{count}} profile(s)', { count: (task.input_config?.build_ids || []).length })}
                            </strong>
                            <span className="text-text-secondary text-[11px] ml-1.5 font-mono">
                              (-j{task.input_config?.max_jobs || 'auto'})
                            </span>
                          </p>
                        ) : (
                          <>
                            {(() => {
                              const inLabel = formatInputDesc(task.input_config, ioDisplayCtx);
                              const outLabel = formatOutputDesc(task.output_config, ioDisplayCtx);
                              return (
                                <>
                                  <p className="truncate" title={inLabel}>
                                    {t('tasks.inputLabel', 'Input:')} <code className="text-text-secondary font-mono">{inLabel}</code>
                                  </p>
                                  <p className="truncate" title={outLabel}>
                                    {t('tasks.outputLabel', 'Output:')} <code className="text-text-secondary font-mono">{outLabel}</code>
                                  </p>
                                </>
                              );
                            })()}
                          </>
                        )}
                        {isRunning ? (
                          <div className="flex gap-x-3 gap-y-1 mt-1 text-xs text-text-secondary flex-wrap items-center font-mono tabular-nums">
                            <span>PID: <strong className="text-[var(--text-primary)] inline-block min-w-[5ch]">{exec.pid || 'N/A'}</strong></span>
                            <span className="opacity-20 select-none">|</span>
                            <span>CPU: <strong className="text-[var(--text-primary)] inline-block min-w-[4ch] text-right">{exec.cpu || 0}%</strong></span>
                            <span className="opacity-20 select-none">|</span>
                            <span>RAM: <strong className="text-[var(--text-primary)] inline-block min-w-[6ch] text-right">{exec.ram || 0} MB</strong></span>
                            {hasVideoTask(task) && exec.fps && exec.fps !== '0' && exec.fps !== '0.0' && exec.fps !== 'N/A' && (
                              <>
                                <span className="opacity-20 select-none">|</span>
                                <span>FPS: <strong className="text-[var(--text-primary)] inline-block min-w-[4ch] text-right">{exec.fps}</strong></span>
                              </>
                            )}
                            {exec.bitrate && exec.bitrate !== 'N/A' && exec.bitrate !== '0 kb/s' && exec.bitrate !== '0.0kbits/s' && (
                              <>
                                <span className="opacity-20 select-none">|</span>
                                <span>Bitrate: <strong className="text-[var(--text-primary)] inline-block min-w-[9ch] text-right">{exec.bitrate}</strong></span>
                              </>
                            )}
                            {exec.speed && exec.speed !== '0x' && exec.speed !== '0.00x' && exec.speed !== 'N/A' && (
                              <>
                                <span className="opacity-20 select-none">|</span>
                                <span>Speed: <strong className="text-[var(--text-primary)] inline-block min-w-[5ch] text-right">{exec.speed}</strong></span>
                              </>
                            )}
                          </div>
                        ) : (
                          <>
                            {task.schedule_type === 'recurring' && (
                              <p>
                                {t('tasks.cronExpressionLabel', 'Cron Expression:')} <code className="text-text-secondary font-mono">{task.schedule_cron}</code>
                              </p>
                            )}
                            {task.schedule_type === 'one_shot' && task.schedule_datetime && (
                              <p>
                                {t('tasks.targetDateLabel', 'Target Date:')} <strong className="text-text-secondary font-mono">{formatDateTime24h(task.schedule_datetime, { includeSeconds: true, includeTz: true })}</strong>
                              </p>
                            )}
                            {exec && !isRunning && (
                              <p className="flex items-center gap-2 mt-1">
                                <span className="text-[10px] uppercase font-bold text-text-secondary tracking-widest">{t('tasks.lastExecutionLabel', 'Last Execution:')}</span>
                                <span className={`inline-block text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-md ${getStatusBadgeClass(exec.status)}`}>
                                  {exec.status}
                                </span>
                              </p>
                            )}
                          </>
                        )}
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-3" onClick={(e) => e.stopPropagation()}>

                      <button 
                        disabled={taskTriggerPending[task.id]}
                        onClick={() => viewTaskDetails(task.id)}
                        className="w-9 h-9 rounded-xl bg-zinc-800 text-zinc-300 hover:bg-zinc-700 hover:text-white border border-[var(--glass-border)] transition-all flex items-center justify-center disabled:opacity-50"
                        title={t('tasks.runHistory', 'View Run History')}
                      >
                        📜
                      </button>
                      
                      {canOperateTask && (isRunning ? (
                        <button 
                          disabled={execStopPending[exec.id]}
                          onClick={() => handleStopExecution(exec.id)}
                          className="w-9 h-9 rounded-xl bg-red-500/10 text-red-400 hover:bg-red-500/20 border border-red-500/30 flex items-center justify-center transition-all disabled:opacity-50"
                          title="Abort Execution"
                        >
                          {execStopPending[exec.id] ? (
                            <span className="w-4 h-4 border-2 border-red-400 border-t-transparent rounded-full animate-spin" />
                          ) : (
                            <StopIcon size={16} />
                          )}
                        </button>
                      ) : (
                        <button 
                          disabled={taskTriggerPending[task.id]}
                          onClick={() => handleTriggerTask(task.id)}
                          className="w-9 h-9 rounded-xl bg-brand-lime/10 text-brand-lime hover:bg-brand-lime/20 border border-brand-lime/30 flex items-center justify-center transition-all disabled:opacity-50"
                          title="Run Now"
                        >
                          {taskTriggerPending[task.id] ? (
                            <span className="w-4 h-4 border-2 border-brand-lime border-t-transparent rounded-full animate-spin" />
                          ) : (
                            <PlayIcon size={16} />
                          )}
                        </button>
                      ))}

                      {!task.is_system && canAdminTask && (
                        <>
                          <button 
                            disabled={taskTriggerPending[task.id]}
                            onClick={() => handleCloneTask(task)}
                            className="w-9 h-9 rounded-xl bg-white/5 hover:bg-white/10 flex items-center justify-center border border-white/10 transition-all hover:scale-105 disabled:opacity-50 disabled:pointer-events-none"
                            title="Clone Task"
                          >
                            <ClipboardIcon size={16} />
                          </button>

                          {!isServiceRestart && !isForgeBuild && !isMediaCleanup && canConvertService && (
                            <button 
                              disabled={taskTriggerPending[task.id]}
                              onClick={async () => {
                                try {
                                  const res = await fetch(`${API}/tasks/${task.id}/clone-as-service`, { method: 'POST' });
                                  if (!res.ok) throw new Error('Failed to clone task as service');
                                  alert(t('common.clonedSuccess', 'Cloned successfully!'));
                                  fetchTasks();
                                } catch (err: any) {
                                  alert(err.message || 'Error cloning task as service');
                                }
                              }}
                              className="w-9 h-9 rounded-xl bg-white/5 hover:bg-white/10 flex items-center justify-center border border-white/10 transition-all hover:scale-105 text-brand-orange disabled:opacity-50 disabled:pointer-events-none"
                              title={t('tasks.cloneAsService', 'Copy as Service')}
                            >
                              <ServerIcon size={16} />
                            </button>
                          )}

                          <button 
                            disabled={taskTriggerPending[task.id]}
                            onClick={() => handleExportTask(task)}
                            className="w-9 h-9 rounded-xl bg-white/5 hover:bg-white/10 flex items-center justify-center border border-white/10 transition-all hover:scale-105 disabled:opacity-50 disabled:pointer-events-none"
                            title="Export Task"
                          >
                            <ExportIcon size={16} />
                          </button>
                        </>
                      )}

                      {!task.is_system && canManageTask && (
                        <button 
                          disabled={taskTriggerPending[task.id]}
                          onClick={() => handleEditClick(task)}
                          className="w-9 h-9 rounded-xl bg-white/5 hover:bg-white/10 flex items-center justify-center border border-white/10 transition-all hover:scale-105 disabled:opacity-50 disabled:pointer-events-none"
                          title="Edit Task"
                        >
                          <PencilIcon size={16} />
                        </button>
                      )}

                      {!task.is_system && canAdminTask && (
                        <button 
                          disabled={taskTriggerPending[task.id]}
                          onClick={() => handleDeleteTask(task.id)}
                          className="w-9 h-9 rounded-xl bg-red-500/10 hover:bg-red-500/20 text-red-400 flex items-center justify-center border border-red-500/20 transition-all hover:scale-105 disabled:opacity-50 disabled:pointer-events-none"
                          title="Delete Task"
                        >
                          <TrashIcon size={16} />
                        </button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>
      )}

      {/* TASK DETAIL / HISTORY SIDE/MODAL WINDOW */}
      {selectedTaskDetails && (
        <div className="fixed inset-0 bg-black/80 backdrop-blur-md flex items-center justify-center p-6 z-40">
          <div className="glass-card w-full max-w-4xl p-8 relative max-h-[85vh] overflow-y-auto">
            <button 
              onClick={() => setSelectedTaskDetails(null)}
              className="absolute top-6 right-6 text-text-secondary hover:text-white text-xl"
            >
              ✕
            </button>
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 mb-6 pr-8">
              <div>
                <h3 className="text-2xl font-black mb-1">
                  {selectedTaskDetails.task.name}
                  {selectedTaskDetails.task.alias && (
                    <span className="text-sm font-semibold text-text-secondary ml-2 opacity-80" title={`LCD Alias: ${selectedTaskDetails.task.alias}`}>
                      [{selectedTaskDetails.task.alias}]
                    </span>
                  )}
                </h3>
                <p className="text-text-secondary text-sm">Execution History & Diagnostics</p>
              </div>

              {hasMinLevel(getTaskLevel(permissions, selectedTaskDetails.task), 'admin') && selectedTaskDetails.executions.length > 0 && (
                <button
                  onClick={() => handleClearTaskHistory(selectedTaskDetails.task.id)}
                  className="px-3.5 py-2 rounded-xl bg-red-500/10 hover:bg-red-500/20 text-red-400 text-xs font-bold border border-red-500/20 flex items-center gap-2 transition-all self-start sm:self-auto"
                  title={t('tasks.clearHistory', 'Clear History')}
                >
                  <TrashIcon size={14} />
                  {t('tasks.clearHistory', 'CLEAR HISTORY')}
                </button>
              )}
            </div>

            <div className="space-y-4">
              {(() => {
                const isDetailsForge = selectedTaskDetails.task.command === 'system://forge_build' || selectedTaskDetails.task.input_config?.type === 'forge_build';
                if (!isDetailsForge) return null;
                const inputCfg = selectedTaskDetails.task.input_config || {};
                const bids: number[] = Array.isArray(inputCfg.build_ids) ? inputCfg.build_ids : [];
                return (
                  <div className="p-4 rounded-xl bg-brand-orange/10 border border-brand-orange/30 text-xs space-y-2">
                    <div className="flex items-center gap-2 text-brand-orange font-bold uppercase tracking-wider text-[11px]">
                      <ForgeIcon size={14} /> {t('tasks.forgeBuild.badge', 'FORGE BUILD')}
                    </div>
                    <div>
                      <span className="text-text-secondary">{t('tasks.forgeBuild.cardTargetLabel', 'Forge Targets:')} </span>
                      <strong className="font-mono text-brand-orange">
                        {(inputCfg.target_mode === 'all_pending' || bids.length === 0)
                          ? t('tasks.forgeBuild.modeAllPending', 'All Pending Profiles')
                          : bids.map(id => `#${id}`).join(', ')}
                      </strong>
                    </div>
                    <div className="flex items-center gap-6 flex-wrap font-mono">
                      <span>-j{inputCfg.max_jobs || 'auto'}</span>
                      <span>{inputCfg.low_priority !== false ? 'nice +15 / ionice idle' : 'normal priority'}</span>
                      <span>{inputCfg.clean ? 'clean sources' : 'incremental'}</span>
                      {inputCfg.only_if_pending && <span>{t('tasks.forgeBuild.onlyIfPendingBadge', 'only if pending')}</span>}
                    </div>
                  </div>
                );
              })()}

              {(() => {
                const isDetailsRestart = isServiceOrchestratorTask(selectedTaskDetails.task);
                if (!isDetailsRestart) return null;
                const inputCfg = selectedTaskDetails.task.input_config || {};
                const orchAction = getOrchestratorAction(inputCfg);
                const orchStyle = getOrchestratorActionStyle(orchAction);
                const sids: number[] = Array.isArray(inputCfg.service_ids) ? inputCfg.service_ids : [];
                const isAllPendingMode = orchAction === 'restart' && (inputCfg.target_mode === 'all_pending_restart' || sids.length === 0);
                return (
                  <div className="p-4 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)] text-xs space-y-2">
                    <div className={`flex items-center gap-2 ${orchStyle.accentTextClass} font-bold uppercase tracking-wider text-[11px]`}>
                      <span>↻</span> {getOrchestratorBadgeLabel(orchAction)}
                    </div>
                    <div>
                      <span className="text-text-secondary">
                        {orchAction === 'start'
                          ? t('tasks.serviceOrchestrator.sequenceStartTitle', 'Ordered Startup Sequence')
                          : orchAction === 'stop'
                            ? t('tasks.serviceOrchestrator.sequenceStopTitle', 'Ordered Shutdown Sequence')
                            : t('tasks.serviceRestart.sequenceTitle', 'Ordered Restart Sequence')}:{' '}
                      </span>
                      <span className={`font-mono ${orchStyle.accentTextClass} font-bold`}>
                        {isAllPendingMode
                          ? t('tasks.serviceRestart.cardAllPending', 'All Pending Restart Services')
                          : sids.map((id: number) => {
                              const s = allServices.find((svc: any) => svc.id === id);
                              return s ? `${s.name} (#${id})` : `Svc #${id}`;
                            }).join(' → ')}
                      </span>
                    </div>
                    <div className="flex items-center gap-6 flex-wrap">
                      <div>
                        <span className="text-text-secondary">{t('tasks.serviceOrchestrator.staggerDelay', 'Stagger Delay Between Operations')}: </span>
                        <strong className="font-mono text-[var(--text-primary)]">
                          {inputCfg.stagger_delay_seconds ?? 5}s
                        </strong>
                      </div>
                      {orchAction === 'restart' && (
                        <div>
                          <span className="text-text-secondary">{t('tasks.serviceRestart.onlyIfRunning', 'Only restart if currently running')}: </span>
                          <strong className="text-[var(--text-primary)]">
                            {inputCfg.only_if_running ? t('common.enabled', 'Active') : t('common.disabled', 'Disabled')}
                          </strong>
                        </div>
                      )}
                      {orchAction === 'restart' && !isAllPendingMode && (
                        <div>
                          <span className="text-text-secondary">{t('tasks.serviceRestart.onlyIfPendingRestart', 'Only restart if pending changes')}: </span>
                          <strong className="text-[var(--text-primary)]">
                            {inputCfg.only_if_pending_restart ? t('common.enabled', 'Active') : t('common.disabled', 'Disabled')}
                          </strong>
                        </div>
                      )}
                      {orchAction === 'start' && (
                        <div>
                          <span className="text-text-secondary">{t('tasks.serviceOrchestrator.reconcileOnBoot', 'Reconcile Window on Boot')}: </span>
                          <strong className="text-[var(--text-primary)]">
                            {inputCfg.reconcile_on_boot ? t('common.enabled', 'Active') : t('common.disabled', 'Disabled')}
                          </strong>
                        </div>
                      )}
                    </div>
                  </div>
                );
              })()}

              {(() => {
                if (!isMediaCleanupTask(selectedTaskDetails.task)) return null;
                const inputCfg = selectedTaskDetails.task.input_config || {};
                const stObj = mediaStorages.find((s: any) => Number(s.id) === Number(inputCfg.storage_id));
                return (
                  <div className="p-4 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-xs space-y-2">
                    <div className="flex items-center gap-2 text-emerald-400 font-bold uppercase tracking-wider text-[11px]">
                      <TrashIcon size={14} /> {t('tasks.mediaCleanup.badge', 'MEDIA CLEANUP')}
                      {inputCfg.dry_run && (
                        <span className="px-2 py-0.5 rounded bg-amber-500/20 text-amber-400 border border-amber-500/30 text-[9px]">
                          {t('tasks.mediaCleanup.dryRunBadge', 'DRY RUN')}
                        </span>
                      )}
                    </div>
                    <div className="flex items-center gap-6 flex-wrap font-mono">
                      <span>{stObj ? `${stObj.name} (${stObj.path})` : `Storage #${inputCfg.storage_id}`}</span>
                      <span>
                        {inputCfg.folder_id
                          ? `Folder #${inputCfg.folder_id} (${inputCfg.include_subfolders === false ? 'flat' : 'recursive'})`
                          : inputCfg.scope_cloudhub_only
                            ? '_cloudhub/ subtree'
                            : t('tasks.mediaCleanup.cardAllVolume', 'entire volume')}
                      </span>
                      <span>origin={inputCfg.origin_filter || 'ffmpeg_output_only'}</span>
                      {inputCfg.max_age_hours && <span>max_age={inputCfg.max_age_hours}h</span>}
                      {inputCfg.max_usage_percent && <span>max_usage={inputCfg.max_usage_percent}%</span>}
                      <span>purge_missing={inputCfg.purge_missing_records !== false ? 'on' : 'off'}</span>
                    </div>
                  </div>
                );
              })()}

              {selectedTaskDetails.executions.length === 0 ? (
                <div className="py-12 text-center text-text-secondary italic">This task has not been executed yet.</div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse text-sm">
                    <thead>
                      <tr className="border-b border-white/5 text-text-secondary font-bold">
                        <th className="pb-3">ID</th>
                        <th className="pb-3">Status</th>
                        <th className="pb-3">Started</th>
                        <th className="pb-3">Stopped</th>
                        <th className="pb-3">Exit Code</th>
                        <th className="pb-3">Details</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-white/5">
                      {selectedTaskDetails.executions.map((exec: any) => (
                        <tr key={exec.id} className="hover:bg-white/[0.01]">
                          <td className="py-3 font-mono text-white/50">#{exec.id}</td>
                          <td className="py-3">
                            <span className={`text-[10px] font-black uppercase tracking-wider px-2 py-0.5 rounded-md ${getStatusBadgeClass(exec.status)}`}>
                              {exec.status}
                            </span>
                          </td>
                          <td className="py-3 text-xs font-mono">{exec.started_at ? formatDateTime24h(exec.started_at, { includeSeconds: true }) : 'N/A'}</td>
                          <td className="py-3 text-xs font-mono">{exec.stopped_at ? formatDateTime24h(exec.stopped_at, { includeSeconds: true }) : 'N/A'}</td>
                          <td className="py-3 font-mono text-xs">{exec.exit_code !== null ? exec.exit_code : '-'}</td>
                          <td className="py-3">
                            <div className="flex gap-2">
                              <button 
                                onClick={() => setViewingLogsExecutionId(exec.id)}
                                className="text-brand-lime text-xs font-bold hover:underline"
                              >
                                View Logs
                              </button>
                              {exec.error_message && exec.status !== 'finished' && exec.status !== 'completed' && (
                                <span className="text-red-400 text-xs italic block truncate max-w-[200px]" title={exec.error_message}>
                                  — {exec.error_message}
                                </span>
                              )}
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* LIVE LOGGER CLI MODAL */}
      {viewingLogsExecutionId !== null && (
        <div className="fixed inset-0 bg-black/80 backdrop-blur-md flex items-center justify-center p-4 md:p-8 z-50">
          <div 
            className="glass-card w-full max-w-5xl max-h-[90vh] flex flex-col overflow-hidden relative border border-white/10"
          >
            {(() => {
              const activeExec = taskExecutions.find(e => e.id === viewingLogsExecutionId);
              const lastExecTask = tasks.find(t => t.last_execution?.id === viewingLogsExecutionId);
              const historyExec = selectedTaskDetails?.executions?.find((e: any) => e.id === viewingLogsExecutionId);
              const taskConfig = (activeExec ? tasks.find(t => t.id === activeExec.task_id) : null) || lastExecTask || selectedTaskDetails?.task;
              const exec = activeExec || lastExecTask?.last_execution || historyExec;

              const isRunning = activeExec
                ? activeExec.status === 'running' || activeExec.status === 'retrying'
                : hasLiveTelemetry
                  ? false
                  : exec?.status === 'running' || exec?.status === 'retrying';
              const isServiceRestart = isServiceOrchestratorTask(taskConfig);
              const isForgeBuild = taskConfig?.command === 'system://forge_build' || taskConfig?.input_config?.type === 'forge_build';
              const isMediaCleanup = isMediaCleanupTask(taskConfig);
              const isSystemTask = Boolean(taskConfig?.is_system || taskConfig?.command?.startsWith('system://') || isServiceRestart || isForgeBuild || isMediaCleanup);
              const hasVideo = !isSystemTask && hasVideoTask(taskConfig);
              const showPreview = isRunning && hasVideo;
              
              const title = taskConfig ? (
                taskConfig.is_system && (taskConfig.name === 'System Log Rotation and Retention Cleanup' || taskConfig.command === 'system://log_rotate')
                  ? t('tasks.systemLogTaskName', 'System Log Rotation and Retention Cleanup')
                  : taskConfig.is_system && (taskConfig.name === 'System SSL/TLS Certificate Auto-Renewal Routine' || taskConfig.command === 'system://ssl_renew')
                  ? t('tasks.systemSslTaskName', 'System SSL/TLS Certificate Auto-Renewal Routine')
                  : taskConfig.name
              ) : `Task Execution #${viewingLogsExecutionId}`;
              const status = exec ? exec.status : (activeExec ? activeExec.status : 'finished');

              return (
                <>
                  {/* Header */}
                  <div className="p-6 border-b border-white/5 flex justify-between items-center flex-shrink-0 bg-white/2">
                    <div>
                      <h3 className="text-2xl font-black uppercase tracking-tight">{title}</h3>
                      <p className="text-text-secondary text-xs uppercase tracking-wider mt-0.5">
                        {showPreview
                          ? t('tasks.livePreviewVideo', 'Live Task Preview (MJPEG)')
                          : isServiceRestart
                          ? t('tasks.serviceOrchestrator.modalSubtitle', 'Service Lifecycle Orchestrator (Start / Stop / Restart)')
                          : isMediaCleanup
                          ? t('tasks.mediaCleanup.modalSubtitle', 'Media Retention & Catalog Cleanup Routine')
                          : isSystemTask
                          ? t('tasks.systemTaskModalSubtitle', 'System Maintenance Routine & Logs')
                          : t('tasks.taskLogsSubtitle', 'Task Execution Status & Logs')}
                      </p>
                    </div>
                    <button 
                      onClick={() => { setViewingLogsExecutionId(null); setLogs([]); }}
                      className="w-10 h-10 bg-white/5 hover:bg-white/10 rounded-full flex items-center justify-center text-text-secondary hover:text-white transition-colors"
                    >
                      ✕
                    </button>
                  </div>

                  {/* Scrollable Body */}
                  <div className="flex-1 overflow-y-auto p-6 space-y-6 min-h-0 custom-scrollbar">
                    {showPreview ? (
                      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 items-start">
                        {/* Col 1: System Telemetry Stats */}
                        <div className="space-y-4">
                          <div className="grid grid-cols-2 gap-4">
                            <div className="bg-white/5 border border-white/5 rounded-2xl p-4 text-center">
                              <div className="text-[10px] uppercase font-bold text-text-secondary mb-1">Status</div>
                              <div className="font-black text-sm tracking-tight text-brand-lime">
                                RUNNING
                              </div>
                            </div>
                            <div className="bg-white/5 border border-white/5 rounded-2xl p-4 text-center">
                              <div className="text-[10px] uppercase font-bold text-text-secondary mb-1">Bitrate</div>
                              <div className="font-bold font-mono text-sm">{activeExec?.bitrate || '0 kb/s'}</div>
                            </div>
                            <div className="bg-white/5 border border-white/5 rounded-2xl p-4 text-center">
                              <div className="text-[10px] uppercase font-bold text-text-secondary mb-1">FPS</div>
                              <div className="font-bold font-mono text-sm">{activeExec?.fps || '0'}</div>
                            </div>
                            <div className="bg-white/5 border border-white/5 rounded-2xl p-4 text-center">
                              <div className="text-[10px] uppercase font-bold text-text-secondary mb-1">Speed</div>
                              <div className="font-bold font-mono text-sm">{activeExec?.speed || '0x'}</div>
                            </div>
                          </div>

                          <div className="grid grid-cols-3 gap-4">
                            <div className="bg-white/5 border border-white/5 rounded-2xl p-4 flex justify-between items-center">
                              <span className="text-[10px] uppercase font-black text-text-secondary">PID</span>
                              <span className="font-mono font-bold text-[var(--text-primary)]">{activeExec?.pid || 'N/A'}</span>
                            </div>
                            <div className="bg-white/5 border border-white/5 rounded-2xl p-4 flex justify-between items-center">
                              <span className="text-[10px] uppercase font-black text-text-secondary">CPU</span>
                              <span className="font-mono font-bold text-brand-lime">{activeExec?.cpu || 0}%</span>
                            </div>
                            <div className="bg-white/5 border border-white/5 rounded-2xl p-4 flex justify-between items-center">
                              <span className="text-[10px] uppercase font-black text-text-secondary">RAM</span>
                              <span className="font-mono font-bold text-brand-orange">{activeExec?.ram || 0} MB</span>
                            </div>
                          </div>
                        </div>

                        {/* Col 2: Live Video Preview */}
                        <div className="flex flex-col justify-center">
                          <div className="aspect-video bg-black rounded-2xl overflow-hidden border border-white/5 flex items-center justify-center relative shadow-2xl">
                            <img 
                              src={`${API}/tasks/executions/${viewingLogsExecutionId}/preview`} 
                              alt="Live Preview" 
                              className="max-h-full max-w-full object-contain" 
                              />
                            <div className="absolute top-3 left-3 px-2.5 py-1 bg-brand-lime text-black text-[9px] font-black rounded-md tracking-wider uppercase animate-pulse">
                              LIVE
                            </div>
                          </div>
                        </div>
                      </div>
                    ) : isServiceRestart ? (
                      /* Service Maintenance Restart Orchestrator Panel */
                      <div className="max-w-4xl mx-auto space-y-4">
                        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                          <div className="bg-white/5 border border-white/5 rounded-2xl p-4 text-center">
                            <div className="text-[10px] uppercase font-bold text-text-secondary mb-1">
                              {t('common.status', 'Status')}
                            </div>
                            <div className={`font-black text-sm tracking-tight ${
                              status === 'running' || status === 'retrying'
                                ? 'text-brand-lime animate-pulse'
                                : status === 'finished' || status === 'completed'
                                ? 'text-green-400'
                                : status === 'error'
                                ? 'text-red-400'
                                : 'text-white/60'
                            }`}>
                              {status.toUpperCase()}
                            </div>
                          </div>
                          <div className="bg-white/5 border border-white/5 rounded-2xl p-4 text-center">
                            <div className="text-[10px] uppercase font-bold text-text-secondary mb-1">
                              {t('common.services', 'Services')}
                            </div>
                            <div className="font-bold font-mono text-sm text-cyan-400">
                              {(taskConfig?.input_config?.target_mode === 'all_pending_restart' || !(taskConfig?.input_config?.service_ids || []).length)
                                ? t('tasks.serviceRestart.modeAllPendingShort', 'Auto (Pending)')
                                : (taskConfig?.input_config?.service_ids || []).length}
                            </div>
                          </div>
                          <div className="bg-white/5 border border-white/5 rounded-2xl p-4 text-center">
                            <div className="text-[10px] uppercase font-bold text-text-secondary mb-1">
                              {t('tasks.serviceRestart.staggerDelayShort', 'Delay')}
                            </div>
                            <div className="font-bold font-mono text-sm text-[var(--text-primary)]">
                              {taskConfig?.input_config?.stagger_delay_seconds ?? 5}s
                            </div>
                          </div>
                          <div className="bg-white/5 border border-white/5 rounded-2xl p-4 text-center">
                            <div className="text-[10px] uppercase font-bold text-text-secondary mb-1">
                              {t('tasks.serviceRestart.onlyIfRunning', 'Only Running')}
                            </div>
                            <div className={`font-bold text-xs ${taskConfig?.input_config?.only_if_running ? 'text-brand-lime' : 'text-text-secondary'}`}>
                              {taskConfig?.input_config?.only_if_running
                                ? t('tasks.serviceRestart.onlyRunningSafeguardOn', 'Running Only')
                                : t('tasks.serviceRestart.onlyRunningSafeguardOff', 'All Targets')}
                            </div>
                          </div>
                        </div>

                        {exec && (exec.started_at || exec.exit_code !== null) && (
                          <div className="p-3 bg-white/[0.02] border border-white/5 rounded-xl flex items-center justify-between text-xs text-text-secondary flex-wrap gap-2 font-mono">
                            {exec.started_at && (
                              <span>
                                {t('tasks.startedAtLabel', 'Started At')}: <strong className="text-[var(--text-primary)]">{formatDateTime24h(exec.started_at, { includeSeconds: true })}</strong>
                              </span>
                            )}
                            {exec.stopped_at && (
                              <span>
                                {t('tasks.stoppedAtLabel', 'Stopped At')}: <strong className="text-[var(--text-primary)]">{formatDateTime24h(exec.stopped_at, { includeSeconds: true })}</strong>
                              </span>
                            )}
                            {exec.exit_code !== null && (
                              <span>
                                {t('tasks.exitCodeLabel', 'Exit Code')}: <strong className={exec.exit_code === 0 ? 'text-green-400' : 'text-red-400'}>{exec.exit_code}</strong>
                              </span>
                            )}
                          </div>
                        )}

                        {/* Wide Ordered Service Restart Sequence */}
                        <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-2xl p-4 space-y-3">
                          <div className="flex items-center justify-between flex-wrap gap-2">
                            <div className="flex items-center gap-2">
                              <span className="w-2 h-2 rounded-full bg-cyan-400" />
                              <h4 className="text-xs font-bold uppercase tracking-wider text-cyan-400">
                                {t('tasks.serviceRestart.sequenceTitle', 'Ordered Restart Sequence')}
                              </h4>
                            </div>
                            <span className="text-[11px] text-text-secondary font-mono">
                              {(taskConfig?.input_config?.target_mode === 'all_pending_restart' || !(taskConfig?.input_config?.service_ids || []).length)
                                ? t('tasks.serviceRestart.cardAllPending', 'All Pending Restart Services')
                                : `${(taskConfig?.input_config?.service_ids || []).length} ${t('common.services', 'services')}`}
                              {' · '}
                              {taskConfig?.input_config?.stagger_delay_seconds ?? 5}s {t('tasks.serviceRestart.staggerDelayShort', 'delay')}
                            </span>
                          </div>

                          {(taskConfig?.input_config?.target_mode === 'all_pending_restart' || !(taskConfig?.input_config?.service_ids || []).length) ? (
                            <div className="py-4 px-3 text-center text-xs text-cyan-400 bg-cyan-500/5 border border-cyan-500/20 rounded-xl">
                              {t('tasks.serviceRestart.allPendingInfo', 'Automatically detects all services with pending restart changes at runtime and restarts them sequentially by startup order.')}
                            </div>
                          ) : (taskConfig?.input_config?.service_ids || []).length === 0 ? (
                            <div className="py-6 text-center text-xs text-text-secondary italic">
                              {t('tasks.serviceRestart.emptySequence', 'No services added yet.')}
                            </div>
                          ) : (
                            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5">
                              {(taskConfig?.input_config?.service_ids || []).map((sid: number, idx: number) => {
                                const svc = allServices.find((s: any) => s.id === sid);
                                const svcName = svc ? svc.name : `Service #${sid}`;
                                const svcType = svc?.service_type || 'ffmpeg_stream';
                                const isSvcRunning = svc?.status === 'running';

                                return (
                                  <div
                                    key={`${sid}-${idx}`}
                                    className="flex items-center justify-between gap-3 p-3 rounded-xl bg-white/[0.03] border border-white/5 hover:border-cyan-500/30 transition-all text-xs"
                                  >
                                    <div className="flex items-center gap-2.5 min-w-0">
                                      <span className="w-5 h-5 rounded-full bg-cyan-500/20 text-cyan-400 text-[10px] font-mono font-bold flex items-center justify-center flex-shrink-0">
                                        {idx + 1}
                                      </span>
                                      <EngineLogo softwareType={svcType} size={16} API={API} />
                                      <div className="min-w-0">
                                        <strong className="block truncate text-[var(--text-primary)]" title={svcName}>
                                          {svcName}
                                        </strong>
                                        <span className="text-[10px] text-text-secondary font-mono">
                                          #{sid} · {svcType}
                                        </span>
                                      </div>
                                    </div>

                                    <span
                                      className={`text-[9px] px-2 py-0.5 rounded font-bold uppercase tracking-wider flex-shrink-0 ${
                                        isSvcRunning
                                          ? 'bg-brand-lime/10 text-brand-lime border border-brand-lime/20'
                                          : 'bg-white/5 text-text-secondary border border-white/5'
                                      }`}
                                    >
                                      {svc?.status || 'unknown'}
                                    </span>
                                  </div>
                                );
                              })}
                            </div>
                          )}
                        </div>
                      </div>
                    ) : isSystemTask ? (
                      /* General System Maintenance Task Panel (Log Rotator, SSL Renew, etc.) */
                      <div className="max-w-3xl mx-auto space-y-4">
                        <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
                          <div className="bg-white/5 border border-white/5 rounded-2xl p-4 text-center">
                            <div className="text-[10px] uppercase font-bold text-text-secondary mb-1">
                              {t('common.status', 'Status')}
                            </div>
                            <div className={`font-black text-sm tracking-tight ${
                              status === 'running' || status === 'retrying'
                                ? 'text-brand-lime animate-pulse'
                                : status === 'finished' || status === 'completed'
                                ? 'text-green-400'
                                : status === 'error'
                                ? 'text-red-400'
                                : 'text-white/60'
                            }`}>
                              {status.toUpperCase()}
                            </div>
                          </div>
                          <div className="bg-white/5 border border-white/5 rounded-2xl p-4 text-center">
                            <div className="text-[10px] uppercase font-bold text-text-secondary mb-1">
                              {t('tasks.exitCodeLabel', 'Exit Code')}
                            </div>
                            <div className="font-bold font-mono text-sm text-[var(--text-primary)]">
                              {exec?.exit_code !== null && exec?.exit_code !== undefined ? exec.exit_code : (isRunning ? '...' : '0')}
                            </div>
                          </div>
                          <div className="bg-white/5 border border-white/5 rounded-2xl p-4 text-center">
                            <div className="text-[10px] uppercase font-bold text-text-secondary mb-1">
                              {t('tasks.startedAtLabel', 'Started At')}
                            </div>
                            <div className="font-mono text-xs text-[var(--text-primary)]">
                              {exec?.started_at ? formatTime24h(exec.started_at, { includeSeconds: true }) : 'N/A'}
                            </div>
                          </div>
                          <div className="bg-white/5 border border-white/5 rounded-2xl p-4 text-center">
                            <div className="text-[10px] uppercase font-bold text-text-secondary mb-1">
                              {t('tasks.stoppedAtLabel', 'Stopped At')}
                            </div>
                            <div className="font-mono text-xs text-[var(--text-primary)]">
                              {exec?.stopped_at ? formatTime24h(exec.stopped_at, { includeSeconds: true }) : (isRunning ? t('common.running', 'Running...') : 'N/A')}
                            </div>
                          </div>
                        </div>

                        <div className="p-4 bg-brand-orange/5 border border-brand-orange/20 rounded-2xl flex items-center gap-3">
                          <span className="text-brand-orange text-lg flex-shrink-0">⚙️</span>
                          <div className="text-xs">
                            <strong className="text-brand-orange block uppercase tracking-wider font-bold">
                              {title}
                            </strong>
                            <span className="text-text-secondary">
                              {taskConfig?.command === 'system://log_rotate'
                                ? t('tasks.systemLogTaskRoutine', 'Log Retention & Cleanup Routine')
                                : taskConfig?.command === 'system://ssl_renew'
                                ? t('tasks.systemSslTaskName', 'System SSL/TLS Certificate Auto-Renewal Routine')
                                : t('tasks.systemBadge', 'System Maintenance Task')}
                            </span>
                          </div>
                        </div>
                      </div>
                    ) : (
                      /* Standard FFmpeg Media Task (Audio-only or finished task) */
                      <div className="max-w-3xl mx-auto space-y-4">
                        {isRunning ? (
                          <>
                            <div className="grid grid-cols-3 gap-4">
                              <div className="bg-white/5 border border-white/5 rounded-2xl p-4 text-center">
                                <div className="text-[10px] uppercase font-bold text-text-secondary mb-1">Status</div>
                                <div className="font-black text-sm tracking-tight text-brand-lime animate-pulse">
                                  RUNNING
                                </div>
                              </div>
                              <div className="bg-white/5 border border-white/5 rounded-2xl p-4 text-center">
                                <div className="text-[10px] uppercase font-bold text-text-secondary mb-1">Bitrate</div>
                                <div className="font-bold font-mono text-sm">{activeExec?.bitrate || '0 kb/s'}</div>
                              </div>
                              <div className="bg-white/5 border border-white/5 rounded-2xl p-4 text-center">
                                <div className="text-[10px] uppercase font-bold text-text-secondary mb-1">Speed</div>
                                <div className="font-bold font-mono text-sm">{activeExec?.speed || '0x'}</div>
                              </div>
                            </div>

                            <div className="grid grid-cols-3 gap-4">
                              <div className="bg-white/5 border border-white/5 rounded-2xl p-4 flex justify-between items-center">
                                <span className="text-[10px] uppercase font-black text-text-secondary">PID</span>
                                <span className="font-mono font-bold text-[var(--text-primary)]">{activeExec?.pid || 'N/A'}</span>
                              </div>
                              <div className="bg-white/5 border border-white/5 rounded-2xl p-4 flex justify-between items-center">
                                <span className="text-[10px] uppercase font-black text-text-secondary">CPU</span>
                                <span className="font-mono font-bold text-brand-lime">{activeExec?.cpu || 0}%</span>
                              </div>
                              <div className="bg-white/5 border border-white/5 rounded-2xl p-4 flex justify-between items-center">
                                <span className="text-[10px] uppercase font-black text-text-secondary">RAM</span>
                                <span className="font-mono font-bold text-brand-orange">{activeExec?.ram || 0} MB</span>
                              </div>
                            </div>

                            <div className="p-5 bg-brand-blue/10 border border-brand-blue/20 rounded-2xl flex items-center gap-4 animate-in fade-in duration-300">
                              <span className="text-brand-blue flex-shrink-0">
                                <SourceIcon size={24} />
                              </span>
                              <div>
                                <div className="font-bold text-brand-blue uppercase text-xs tracking-wider">Audio-Only Task Active</div>
                                <div className="text-xs text-text-secondary mt-0.5">This execution does not produce video outputs. Audio signals are processing normally.</div>
                              </div>
                            </div>
                          </>
                        ) : (
                          <>
                            <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
                              <div className="bg-white/5 border border-white/5 rounded-2xl p-4 text-center">
                                <div className="text-[10px] uppercase font-bold text-text-secondary mb-1">Status</div>
                                <div className={`font-black text-sm tracking-tight ${status === 'finished' || status === 'completed' ? 'text-green-400' : status === 'error' ? 'text-red-400' : 'text-white/60'}`}>
                                  {status.toUpperCase()}
                                </div>
                              </div>
                              <div className="bg-white/5 border border-white/5 rounded-2xl p-4 text-center">
                                <div className="text-[10px] uppercase font-bold text-text-secondary mb-1">Exit Code</div>
                                <div className="font-bold font-mono text-sm text-[var(--text-primary)]">
                                  {exec?.exit_code !== null && exec?.exit_code !== undefined ? exec.exit_code : '—'}
                                </div>
                              </div>
                              <div className="bg-white/5 border border-white/5 rounded-2xl p-4 text-center">
                                <div className="text-[10px] uppercase font-bold text-text-secondary mb-1">Started At</div>
                                <div className="font-mono text-xs text-[var(--text-primary)]">
                                  {exec?.started_at ? formatTime24h(exec.started_at, { includeSeconds: true }) : 'N/A'}
                                </div>
                              </div>
                              <div className="bg-white/5 border border-white/5 rounded-2xl p-4 text-center">
                                <div className="text-[10px] uppercase font-bold text-text-secondary mb-1">Stopped At</div>
                                <div className="font-mono text-xs text-[var(--text-primary)]">
                                  {exec?.stopped_at ? formatTime24h(exec.stopped_at, { includeSeconds: true }) : 'N/A'}
                                </div>
                              </div>
                            </div>

                            <div className="p-5 bg-white/2 border border-white/5 rounded-2xl flex items-center gap-4 text-text-secondary">
                              <span className="text-text-secondary flex-shrink-0">
                                <StopIcon size={24} />
                              </span>
                              <div>
                                <div className="font-bold uppercase text-xs tracking-wider">Execution Inactive</div>
                                <div className="text-xs mt-0.5">This task execution has finished running or has been stopped.</div>
                              </div>
                            </div>
                          </>
                        )}
                      </div>
                    )}

                    {/* Terminal logs */}
                    <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-2xl p-4 font-mono text-xs max-w-5xl mx-auto w-full">
                      <div className="flex justify-between items-center mb-3">
                        <span className="text-brand-lime font-bold uppercase tracking-wider text-[10px]">Execution Logs</span>
                        <span className="text-text-secondary text-[10px] font-bold">{logs.length} lines buffered</span>
                      </div>
                      <div 
                        ref={logsContainerRef}
                        className="h-44 space-y-1 custom-scrollbar pr-2 select-text overflow-y-auto"
                      >
                        {logs.length === 0 ? (
                          <div className="text-text-secondary opacity-40 italic text-center py-10 select-none">No logs available for this task execution</div>
                        ) : (
                          logs.map((log) => (
                            <div key={log.id} className="leading-relaxed whitespace-pre-wrap flex gap-4">
                              <span className="text-text-secondary select-none">[{formatTime24h(log.timestamp, { includeSeconds: true })}]</span>
                              <span className={log.level === 'error' ? 'text-red-400 font-bold' : log.level === 'warning' ? 'text-brand-orange' : 'text-[var(--text-primary)]'}>
                                {log.message}
                              </span>
                            </div>
                          ))
                        )}
                      </div>
                    </div>
                  </div>

                  {/* Footer */}
                  <div className="p-6 border-t border-white/5 flex-shrink-0 bg-white/2 flex justify-end items-center gap-3">
                    {isRunning && hasMinLevel(getTaskLevel(permissions, taskConfig || selectedTaskDetails?.task || { id: exec?.task_id }), 'operate') && (
                      <button 
                        onClick={() => handleStopExecution(viewingLogsExecutionId)}
                        className="pill-button bg-red-500/20 hover:bg-red-500/30 text-red-400 text-xs font-bold py-2 px-6 border border-red-500/25"
                      >
                        ABORT TASK
                      </button>
                    )}
                    <button 
                      onClick={() => { setViewingLogsExecutionId(null); setLogs([]); }}
                      className="pill-button bg-white/5 hover:bg-white/10 text-xs border border-white/10 py-2 px-6"
                    >
                      CLOSE
                    </button>
                  </div>
                </>
              );
            })()}
          </div>
        </div>
      )}

      {/* CREATE / EDIT TASK MODAL */}
      {showAddModal && !editingTask && taskCreationStep === 'picker' && (
        <TaskTypePickerModal
          API={API}
          permissions={permissions}
          onClose={() => {
            setShowAddModal(false);
            setEditingTask(null);
          }}
          onSelectTaskType={(category) => {
            setNewTaskCategory(category);
            setTaskCreationStep('form');
          }}
        />
      )}

      {showAddModal && (Boolean(editingTask) || taskCreationStep === 'form') && (() => {
        const isEditingServiceRestart = editingTask && isServiceOrchestratorTask(editingTask);
        const isEditingForgeBuild = editingTask && (editingTask.command === 'system://forge_build' || editingTask.input_config?.type === 'forge_build');
        const isEditingMediaCleanup = editingTask && isMediaCleanupTask(editingTask);
        const showServiceRestartForm = (editingTask && isEditingServiceRestart) || (!editingTask && newTaskCategory === 'service_restart');
        const showForgeBuildForm = (editingTask && isEditingForgeBuild) || (!editingTask && newTaskCategory === 'forge_build');
        const showMediaCleanupForm = (editingTask && isEditingMediaCleanup) || (!editingTask && newTaskCategory === 'media_cleanup');

        return (
          <div className="fixed inset-0 bg-black/80 backdrop-blur-md flex items-center justify-center p-4 z-50">
            <div className="glass-card w-full max-w-4xl p-5 border-brand-orange/20 shadow-2xl relative max-h-[95vh] flex flex-col overflow-hidden">
              <button 
                onClick={() => {
                  setShowAddModal(false);
                  setEditingTask(null);
                }}
                className="absolute top-4 right-4 w-6 h-6 bg-white/10 rounded-full flex items-center justify-center text-text-secondary hover:text-white hover:bg-white/20 transition-all z-10 text-xs"
              >
                ✕
              </button>
              
              <div className="flex items-center justify-between mb-3 pr-8 flex-shrink-0 gap-3 flex-wrap">
                <h3 className={`text-base font-bold tracking-wide uppercase ${showForgeBuildForm ? 'text-brand-orange' : showServiceRestartForm ? 'text-cyan-400' : showMediaCleanupForm ? 'text-emerald-400' : 'text-brand-lime'}`}>
                  {editingTask
                    ? (isEditingServiceRestart
                      ? t('tasks.serviceOrchestrator.titleEdit', 'Edit Service Orchestrator Task')
                      : isEditingMediaCleanup
                        ? t('tasks.mediaCleanup.titleEdit', 'Edit Media Retention & Cleanup Task')
                        : isEditingForgeBuild
                          ? t('tasks.forgeBuild.titleEdit', 'Edit Forge Nightly / Deferred Build Task')
                          : t('tasks.editTask', 'Edit Scheduled Task'))
                    : (newTaskCategory === 'service_restart'
                      ? t('tasks.serviceOrchestrator.titleNew', 'New Service Orchestrator Task')
                      : newTaskCategory === 'media_cleanup'
                        ? t('tasks.mediaCleanup.titleNew', 'New Media Retention & Cleanup Task')
                        : newTaskCategory === 'forge_build'
                          ? t('tasks.forgeBuild.titleNew', 'New Forge Nightly / Deferred Build Task')
                          : t('tasks.newTask', 'New Scheduled Task'))}
                </h3>

                {!editingTask && (
                  <button
                    type="button"
                    onClick={() => setTaskCreationStep('picker')}
                    className="px-3 py-1 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)] text-[11px] font-bold text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-brand-lime/40 transition-colors cursor-pointer"
                  >
                    ← {t('tasks.picker.changeType', 'Change Type')}
                  </button>
                )}
              </div>

              {showForgeBuildForm ? (
                <ForgeBuildTaskForm
                  API={API}
                  initialConfig={editingTask}
                  onCancel={() => {
                    setShowAddModal(false);
                    setEditingTask(null);
                  }}
                  onSubmit={handleSaveTask}
                />
              ) : showMediaCleanupForm ? (
                <MediaCleanupTaskForm
                  API={API}
                  initialConfig={editingTask}
                  permissions={permissions}
                  onCancel={() => {
                    setShowAddModal(false);
                    setEditingTask(null);
                  }}
                  onSubmit={handleSaveTask}
                />
              ) : showServiceRestartForm ? (
                <ServiceRestartTaskForm
                  API={API}
                  initialConfig={editingTask}
                  permissions={permissions}
                  onCancel={() => {
                    setShowAddModal(false);
                    setEditingTask(null);
                  }}
                  onSubmit={handleSaveTask}
                />
              ) : (
                <ProcessConfigForm
                  isTask={true}
                  initialConfig={editingTask}
                  broadcastStandard={normalizeBroadcastStandard(settings?.broadcast_standard)}
                  defaultDecklinkFormat={resolveDefaultDecklinkFormat(settings)}
                  canChangeStreamMode={editingTask ? hasMinLevel(getTaskLevel(permissions, editingTask), 'admin') : true}
                  onCancel={() => {
                    setShowAddModal(false);
                    setEditingTask(null);
                  }}
                  onSubmit={handleSaveTask}
                />
              )}
            </div>
          </div>
        );
      })()}

    </div>
  );
};
