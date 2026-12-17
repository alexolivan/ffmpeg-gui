import React, { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { hasVideo as hasVideoHelper } from '../cards/UnifiedServiceCard';
import { ServiceNotificationMuteBadge } from '../cards/ServiceNotificationMuteControl';
import { ServiceHaArmButton, ServiceHaBadge } from '../common/ServiceHaBadge';
import { EngineLogo } from '../common/EngineLogo';
import { HlsPlayer } from '../common/HlsPlayer';
import { copyToClipboard } from '../../utils/clipboard';
import { PlayIcon, PowerIcon } from '../Icons';
import { useTelemetry } from '../../context/TelemetryContext';
import { PermissionLevelBadge } from '../common/PermissionLevelBadge';
import { canCreateTask, getServiceLevel, hasMinLevel, type EdgePermissionsSummary } from '../../utils/permissions';
import { formatDateTime24h } from '../../utils/dateTimeFormat';
import { getWatchdogCounterSummary, type SignalWatchdogState, type WatchdogTelemetry } from '../../types/watchdogTelemetry';
import { formatInputDesc } from '../../utils/formatters';
import { useIoDisplayContext } from '../../hooks/useIoDisplayContext';
import { isZmqFallbackActive } from '../../utils/zmqFallback';

interface FfmpegPreviewModalProps {
  selectedProcess: any;
  telemetry: any[];
  actionPending: Record<number, 'starting' | 'stopping' | 'restarting'>;
  logs: any[];
  onClose: () => void;
  onEditProcess: (proc: any) => void;
  onCloneProcess: (proc: any) => void;
  onStartService: (id: number) => void;
  onStopService: (id: number, name?: string) => void;
  onRestartService: (id: number, name: string) => void;
  API: string;
  settings?: any;
  isCloudHubSession?: boolean;
  permissions?: EdgePermissionsSummary | null;
}

export const FfmpegPreviewModal: React.FC<FfmpegPreviewModalProps> = ({
  selectedProcess,
  telemetry,
  actionPending,
  logs: externalLogs,
  onClose,
  onEditProcess,
  onCloneProcess,
  onStartService,
  onStopService,
  onRestartService,
  API,
  settings,
  isCloudHubSession = false,
  permissions,
}) => {
  const { t } = useTranslation();
  const ioDisplayCtx = useIoDisplayContext();
  const processLogsContainerRef = useRef<HTMLDivElement | null>(null);

  const currentProcess = telemetry.find((p) => p.id === selectedProcess.id) || selectedProcess;
  const inputCfg = currentProcess.config?.input_config || currentProcess.input_config || {};
  const fbCfg = currentProcess.config?.fallback_input || currentProcess.fallback_input;
  const swCfg = currentProcess.config?.signal_watchdog || currentProcess.signal_watchdog;
  const zmqFallbackActive = isZmqFallbackActive(swCfg, fbCfg);
  const svcLevel = getServiceLevel(permissions, currentProcess);
  const canOperate = hasMinLevel(svcLevel, 'operate');
  const canManage = hasMinLevel(svcLevel, 'manage');
  const canAdmin = hasMinLevel(svcLevel, 'admin');
  const canCloneAsTask = canAdmin && canCreateTask(permissions);
  const isVideoProcess = hasVideoHelper(currentProcess);
  const isRunning = currentProcess.status === 'running';
  const isHaControlled = Boolean(currentProcess?.ha_enabled);

  const outputConfig = currentProcess.config?.output_config || currentProcess.output_config || {};
  const isHls = outputConfig.type === 'hls';
  const isHlsRemote = isHls && (outputConfig.hls_method === 'PUT' || outputConfig.hls_method === 'POST');
  const isHlsLocal = isHls && !isHlsRemote;

  const advancedCfg = currentProcess.config?.filter_config?.advanced || currentProcess.filter_config?.advanced || {};
  const explicitPreview = advancedCfg.enable_preview !== undefined && advancedCfg.enable_preview !== null
    ? advancedCfg.enable_preview
    : (outputConfig.enable_preview !== undefined && outputConfig.enable_preview !== null ? outputConfig.enable_preview : null);

  const previewEnabled = explicitPreview !== null ? !!explicitPreview : (!isHls);
  const showPreview = isRunning && isVideoProcess;

  let hlsPlaylistName = 'stream.m3u8';
  if (outputConfig.hls_stream_name) {
    const clean = outputConfig.hls_stream_name.replace(/\.m3u8$/, '');
    hlsPlaylistName = `${clean}.m3u8`;
  } else if (outputConfig.path && outputConfig.path.endsWith('.m3u8')) {
    hlsPlaylistName = outputConfig.path.split('/').pop() || 'stream.m3u8';
  }
  const isCloudHub = Boolean(
    isCloudHubSession || (typeof window !== 'undefined' && window.location.pathname.includes('/proxy/'))
  );
  const host = typeof window !== 'undefined' && window.location.hostname ? window.location.hostname : '127.0.0.1';
  const port = typeof window !== 'undefined' && window.location.port ? `:${window.location.port}` : '';
  const protocol = typeof window !== 'undefined' && window.location.protocol ? window.location.protocol : 'http:';
  const externalHost = isCloudHub ? (settings?.primary_ip || host) : host;
  const externalPort = isCloudHub
    ? (settings?.gui_port ? `:${settings.gui_port}` : '')
    : port;
  const externalProtocol = isCloudHub ? (settings?.ssl_enabled ? 'https:' : 'http:') : protocol;

  const publicHlsPath = currentProcess?.public_hls_path || selectedProcess?.public_hls_path || null;
  const publicHlsUrl = publicHlsPath ? `${externalProtocol}//${externalHost}${externalPort}${publicHlsPath}` : null;

  const internalHlsUrl = `${API}/processes/${currentProcess.id}/hls/${hlsPlaylistName}`;
  const activePlayerHlsSrc = publicHlsPath || internalHlsUrl;

  const isCrashLoop = currentProcess.status === 'restarting' || (typeof currentProcess.restart_count === 'number' && currentProcess.restart_count > 0 && (currentProcess.status === 'error' || currentProcess.status === 'restarting'));

  const [progressData, setProgressData] = useState<any>(null);
  const [daemonLogs, setDaemonLogs] = useState<any[]>([]);
  const [hasWsLogs, setHasWsLogs] = useState<boolean>(false);
  const [copySuccess, setCopySuccess] = useState(false);
  const [copyHlsSuccess, setCopyHlsSuccess] = useState(false);
  const [showDiagnosticLogs, setShowDiagnosticLogs] = useState<boolean>(false);
  const [resettingWatchdog, setResettingWatchdog] = useState<boolean>(false);
  const [switchingInput, setSwitchingInput] = useState<boolean>(false);
  const [switchError, setSwitchError] = useState<string | null>(null);
  const [switchStateOverride, setSwitchStateOverride] = useState<{
    processId: number;
    state: SignalWatchdogState;
  } | null>(null);
  const [wdResetOverride, setWdResetOverride] = useState<{
    processId: number;
    snapshotTotal: number;
    data: WatchdogTelemetry;
  } | null>(null);

  const baseTotalTrips = Number(currentProcess.watchdog_telemetry?.total_trips || 0);
  const rawWatchdogTelemetry: WatchdogTelemetry | undefined =
    wdResetOverride &&
    wdResetOverride.processId === currentProcess.id &&
    wdResetOverride.snapshotTotal === baseTotalTrips
      ? wdResetOverride.data
      : currentProcess.watchdog_telemetry;
  const wdSummary = getWatchdogCounterSummary(rawWatchdogTelemetry);
  const lastTrip = rawWatchdogTelemetry?.last_trip;
  const signalBackoffSec = Number(rawWatchdogTelemetry?.signal_restart_backoff_seconds || 0);
  const recentRestarts = Number(rawWatchdogTelemetry?.recent_restarts || 0);
  const windowMinutes = Number(rawWatchdogTelemetry?.window_minutes || 10);
  const showWatchdogDiagnostics =
    wdSummary.isFlapping ||
    wdSummary.totalTrips > 0 ||
    (currentProcess.signal_watchdog_state?.state &&
      currentProcess.signal_watchdog_state.state !== 'normal');

  const rawSignalState: SignalWatchdogState | undefined = currentProcess.signal_watchdog_state;
  const effectiveSignalState: SignalWatchdogState | undefined =
    switchStateOverride &&
    switchStateOverride.processId === currentProcess.id &&
    (!rawSignalState?.last_switch_at || rawSignalState.last_switch_at === switchStateOverride.state.last_switch_at ||
      new Date(switchStateOverride.state.last_switch_at || 0).getTime() >= new Date(rawSignalState.last_switch_at || 0).getTime())
      ? switchStateOverride.state
      : rawSignalState;

  const activeInputSlot = isRunning ? (effectiveSignalState?.active_input_slot || 'primary') : 'primary';
  const switchReason = effectiveSignalState?.switch_reason || 'normal';

  const handleSwitchInput = async (target: 'primary' | 'fallback', confirmWhileAlarm = false) => {
    if (!canOperate || !isRunning || switchingInput) return;
    setSwitchingInput(true);
    setSwitchError(null);
    try {
      const res = await fetch(`${API}/processes/${currentProcess.id}/switch-input`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ target, confirm_while_alarm: confirmWhileAlarm }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.status === 409 && (data?.requires_confirmation || data?.detail?.requires_confirmation)) {
        const msg = t(
          'watchdog.confirmReturnDuringAlarm',
          'Primary input sensors are still in alarm. Return to primary anyway?'
        );
        if (window.confirm(msg)) {
          setSwitchingInput(false);
          await handleSwitchInput(target, true);
        }
        return;
      }
      if (!res.ok) {
        const errDetail =
          (typeof data?.detail === 'string' ? data.detail : data?.detail?.message) ||
          data?.message ||
          `HTTP ${res.status}`;
        setSwitchError(errDetail);
        return;
      }
      if (data?.signal_watchdog_state) {
        setSwitchStateOverride({
          processId: currentProcess.id,
          state: data.signal_watchdog_state,
        });
      }
    } catch (err: any) {
      setSwitchError(err?.message || t('common.networkError', 'Network error'));
    } finally {
      setSwitchingInput(false);
    }
  };

  const handleResetWatchdog = async () => {
    if (!canOperate || resettingWatchdog) return;
    setResettingWatchdog(true);
    try {
      const res = await fetch(`${API}/processes/${currentProcess.id}/watchdog-reset`, {
        method: 'POST',
      });
      if (res.ok) {
        const data = await res.json();
        if (data?.watchdog_telemetry) {
          setWdResetOverride({
            processId: currentProcess.id,
            snapshotTotal: baseTotalTrips,
            data: data.watchdog_telemetry,
          });
        }
      }
    } catch (err) {
      console.error('Failed resetting watchdog counters:', err);
    } finally {
      setResettingWatchdog(false);
    }
  };

  // Automatically expand diagnostic logs if the process is in an error or restarting state
  useEffect(() => {
    if (currentProcess.status === 'error' || currentProcess.status === 'restarting') {
      setShowDiagnosticLogs(true);
    }
  }, [currentProcess.status]);

  const showFrames = progressData?.frame !== undefined && progressData?.frame !== null && progressData?.frame !== '0' && progressData?.frame !== 0;
  const showFps = progressData?.fps !== undefined && progressData?.fps !== null && progressData?.fps !== '0.0' && progressData?.fps !== 0;
  const showBitrate = progressData?.bitrate && progressData?.bitrate !== 'N/A' && progressData?.bitrate !== '0.0kbits/s' && progressData?.bitrate !== '0 kb/s';
  const showSpeed = progressData?.speed && progressData?.speed !== 'N/A' && progressData?.speed !== '0x';
  const showDups = progressData?.dup_frames !== undefined && progressData?.dup_frames !== null && progressData?.dup_frames !== '0' && progressData?.dup_frames !== 0;
  const showDrops = progressData?.drop_frames !== undefined && progressData?.drop_frames !== null && progressData?.drop_frames !== '0' && progressData?.drop_frames !== 0;

  const { subscribe } = useTelemetry();

  // Read progress metrics reactively from currentProcess updated by WebSocket (Zero HTTP polling)
  useEffect(() => {
    if (!isRunning || currentProcess.debug_mode) {
      setProgressData(null);
      return;
    }
    setProgressData({
      fps: currentProcess.fps,
      bitrate: currentProcess.bitrate,
      speed: currentProcess.speed,
      cpu: currentProcess.cpu,
      ram: currentProcess.ram,
    });
  }, [
    isRunning,
    currentProcess.debug_mode,
    currentProcess.fps,
    currentProcess.bitrate,
    currentProcess.speed,
    currentProcess.cpu,
    currentProcess.ram
  ]);

  // Subscribe to logs via WebSocket when in debug mode OR when diagnostic log view is enabled (Zero HTTP polling)
  useEffect(() => {
    if (!currentProcess.debug_mode && !showDiagnosticLogs) {
      setDaemonLogs([]);
      setHasWsLogs(false);
      return;
    }

    setHasWsLogs(false);
    const unsub = subscribe('process_logs', currentProcess.id, (msg: any) => {
      if (msg.reset) {
        setHasWsLogs(true);
        setDaemonLogs((msg.lines || []).slice(-500));
      } else if (Array.isArray(msg.lines) && msg.lines.length > 0) {
        setHasWsLogs(true);
        setDaemonLogs((prev) => [...prev, ...msg.lines].slice(-500));
      }
    });

    return () => unsub();
  }, [currentProcess.id, currentProcess.debug_mode, showDiagnosticLogs, subscribe]);

  const activeLogs = hasWsLogs ? daemonLogs : externalLogs;

  // Auto-scroll logs when container is available and active
  useEffect(() => {
    if (processLogsContainerRef.current && (isRunning || currentProcess.debug_mode || showDiagnosticLogs)) {
      processLogsContainerRef.current.scrollTop = processLogsContainerRef.current.scrollHeight;
    }
  }, [activeLogs, isRunning, currentProcess.debug_mode, showDiagnosticLogs]);

  const handleCopyLogs = () => {
    const text = activeLogs
      .map((l) => (typeof l === 'string' ? l : `[${l.timestamp || ''}] ${l.message || ''}`))
      .join('\n');
    copyToClipboard(text).then((success) => {
      if (success) {
        setCopySuccess(true);
        setTimeout(() => setCopySuccess(false), 2000);
      }
    });
  };

  // Escape key listener to close modal
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 bg-black/80 backdrop-blur-md flex items-center justify-center p-4 md:p-8 z-50 cursor-pointer"
      onClick={onClose}
    >
      <div
        className="glass-card w-full max-w-5xl max-h-[90vh] flex flex-col overflow-hidden relative border border-white/10 cursor-default text-[var(--text-primary)]"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="p-5 border-b border-[var(--glass-border)] flex justify-between items-center flex-shrink-0 bg-white/2">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)] flex items-center justify-center p-1.5 shrink-0">
              <EngineLogo softwareType="ffmpeg" size={26} API={API} />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h3 className="text-xl font-black uppercase tracking-tight">{currentProcess.alias || currentProcess.name}</h3>
                <span className="text-[9px] uppercase font-mono px-2 py-0.5 rounded border font-bold bg-brand-orange/10 text-brand-orange border-brand-orange/30">
                  FFmpeg Stream
                </span>
                <PermissionLevelBadge level={svcLevel} />
                <ServiceNotificationMuteBadge service={currentProcess} />
                <ServiceHaBadge service={currentProcess} />
              </div>
              <p className="text-[var(--text-secondary)] text-xs uppercase tracking-wider mt-0.5">
                {isHlsLocal
                  ? t('modals.preview.hlsLiveTitle', 'Live Stream Preview (HLS)')
                  : (previewEnabled
                    ? t('modals.preview.mjpegLiveTitle', 'Live Stream Preview (MJPEG)')
                    : t('modals.preview.statusAndConfig', 'Service Status & Configuration'))}
              </p>
            </div>
          </div>

          <button
            onClick={onClose}
            className="w-8 h-8 bg-white/5 hover:bg-white/10 rounded-full flex items-center justify-center text-[var(--text-secondary)] hover:text-white transition-colors cursor-pointer text-xs"
          >
            ✕
          </button>
        </div>

        {/* Scrollable Body */}
        <div className="flex-1 overflow-y-auto p-5 space-y-5 min-h-0 custom-scrollbar">
          {currentProcess.pending_changes && (
            <div className="bg-brand-orange/10 border border-brand-orange/30 text-brand-orange p-3.5 rounded-xl flex items-center gap-3 animate-pulse">
              <span className="text-xl">⚠️</span>
              <div className="text-xs">
                <span className="font-bold block uppercase tracking-wider mb-0.5">Configuration Pending Reboot</span>
                This service has modified configurations that are not yet active in the running instance. Restart the service to apply these changes.
              </div>
            </div>
          )}

          {/* Crash Loop Alert Banner */}
          {isCrashLoop && (
            <div className="bg-red-500/15 border border-red-500/30 text-red-300 p-4 rounded-xl flex flex-col md:flex-row items-start md:items-center justify-between gap-3 animate-in fade-in duration-200">
              <div className="flex items-center gap-3">
                <span className="text-2xl animate-bounce">⚠️</span>
                <div>
                  <div className="font-bold uppercase tracking-wider text-xs text-red-200">
                    {t('modals.crashLoop.detected', 'Bucle de reinicios detectado')} (
                    {t('modals.crashLoop.attempt', 'Intento #{{count}}', { count: currentProcess.restart_count || 1 })})
                  </div>
                  <div className="text-[11px] text-red-300/80 mt-0.5">
                    {t('modals.crashLoop.desc', 'El proceso termina inmediatamente tras arrancar. El watchdog continúa reintentando según la configuración.')}
                  </div>
                </div>
              </div>
              {canOperate && (
                <div className="flex items-center gap-2 flex-shrink-0">
                  <button
                    type="button"
                    onClick={() => onStartService(currentProcess.id)}
                    disabled={actionPending[currentProcess.id] === 'starting' || actionPending[currentProcess.id] === 'stopping'}
                    className="px-3.5 py-1.5 bg-emerald-600 hover:bg-emerald-500 active:bg-emerald-700 text-white font-bold text-xs rounded-lg uppercase tracking-wider transition-colors cursor-pointer flex items-center gap-1.5 shadow-lg shadow-emerald-950/50 disabled:opacity-50"
                  >
                    <PlayIcon size={14} />
                    <span>{t('modals.crashLoop.retryNow', 'Reintentar ahora')}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => onStopService(currentProcess.id, currentProcess.name)}
                    disabled={actionPending[currentProcess.id] === 'stopping'}
                    className="px-3.5 py-1.5 bg-red-600 hover:bg-red-500 active:bg-red-700 text-white font-bold text-xs rounded-lg uppercase tracking-wider transition-colors cursor-pointer flex items-center gap-1.5 shadow-lg shadow-red-950/50 disabled:opacity-50"
                  >
                    <PowerIcon size={14} />
                    <span>{t('modals.crashLoop.deactivateAndCancel', 'Desactivar servicio y cancelar reintentos')}</span>
                  </button>
                </div>
              )}
            </div>
          )}

          {/* Watchdog & Flapping Diagnostics Panel */}
          {showWatchdogDiagnostics && (
            <div className={`p-4 rounded-xl border space-y-3 ${
              wdSummary.isFlapping || currentProcess.signal_watchdog_state?.state === 'alarm'
                ? 'bg-amber-500/10 border-amber-500/30'
                : 'bg-[var(--input-bg)] border-[var(--glass-border)]'
            }`}>
              <div className="flex items-center justify-between gap-3 flex-wrap">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className={`text-[10px] font-black uppercase tracking-wider px-2 py-0.5 rounded border ${
                    wdSummary.isFlapping
                      ? 'bg-amber-500/20 text-amber-400 border-amber-500/40 animate-pulse'
                      : 'bg-purple-500/20 text-purple-400 border-purple-500/30'
                  }`}>
                    {wdSummary.isFlapping
                      ? t('watchdog.previewFlappingTitle', '🔄 FLAPPING ({{count}} restarts / {{mins}}m)', {
                          count: recentRestarts,
                          mins: windowMinutes,
                        })
                      : t('watchdog.previewActivityTitle', '🛡️ WATCHDOG SESSION DIAGNOSTICS')}
                  </span>
                  {signalBackoffSec > 0 && (
                    <span className="text-[10px] font-mono font-bold text-amber-400 bg-amber-500/10 border border-amber-500/30 px-2 py-0.5 rounded">
                      {t('watchdog.previewBackoffCooldown', 'Restart cooldown: {{sec}}s', { sec: signalBackoffSec })}
                    </span>
                  )}
                </div>

                {canOperate && (
                  <button
                    type="button"
                    onClick={handleResetWatchdog}
                    disabled={resettingWatchdog}
                    className="px-2.5 py-1 rounded-lg text-[10px] font-bold uppercase tracking-wider bg-[var(--input-bg)] hover:bg-white/10 text-[var(--text-primary)] border border-[var(--glass-border)] transition-colors cursor-pointer disabled:opacity-50"
                  >
                    {resettingWatchdog
                      ? t('common.saving', 'Resetting...')
                      : t('watchdog.resetCounters', 'Reset Counters')}
                  </button>
                )}
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs font-mono">
                <div className="px-2.5 py-1.5 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)] flex items-center justify-between">
                  <span className="text-[var(--text-secondary)]">🛡️ {t('watchdog.sensorProcess', 'Process')}</span>
                  <strong className={wdSummary.process > 0 ? 'text-amber-400' : 'text-[var(--text-primary)]'}>
                    {wdSummary.process}
                  </strong>
                </div>
                <div className="px-2.5 py-1.5 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)] flex items-center justify-between">
                  <span className="text-[var(--text-secondary)]">🔇 {t('watchdog.sensorSilence', 'Silence')}</span>
                  <strong className={wdSummary.silence > 0 ? 'text-amber-400' : 'text-[var(--text-primary)]'}>
                    {wdSummary.silence}
                  </strong>
                </div>
                <div className="px-2.5 py-1.5 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)] flex items-center justify-between">
                  <span className="text-[var(--text-secondary)]">⬛ {t('watchdog.sensorBlack', 'Black')}</span>
                  <strong className={wdSummary.black > 0 ? 'text-amber-400' : 'text-[var(--text-primary)]'}>
                    {wdSummary.black}
                  </strong>
                </div>
                <div className="px-2.5 py-1.5 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)] flex items-center justify-between">
                  <span className="text-[var(--text-secondary)]">❄️ {t('watchdog.sensorFreeze', 'Freeze')}</span>
                  <strong className={wdSummary.freeze > 0 ? 'text-amber-400' : 'text-[var(--text-primary)]'}>
                    {wdSummary.freeze}
                  </strong>
                </div>
              </div>

              {lastTrip && (
                <div className="text-[11px] font-mono text-[var(--text-secondary)] flex items-center gap-2 flex-wrap">
                  <span>{t('watchdog.lastTripLabel', 'Last trigger')}:</span>
                  <strong className="text-[var(--text-primary)]">
                    {(lastTrip.sensors && lastTrip.sensors.length > 0 ? lastTrip.sensors : [lastTrip.sensor || 'unknown'])
                      .map((s) => String(s).toUpperCase())
                      .join(' + ')}
                  </strong>
                  <span>→</span>
                  <code className="text-amber-400">
                    {t(`watchdog.reaction_${lastTrip.reaction || 'unknown'}`, lastTrip.reaction || 'unknown')}
                  </code>
                  {lastTrip.at && (
                    <span className="opacity-80">
                      ({formatDateTime24h(lastTrip.at, { includeSeconds: true, includeTz: true })})
                    </span>
                  )}
                </div>
              )}
            </div>
          )}

          {zmqFallbackActive && fbCfg && (() => {
            const onFallback = activeInputSlot === 'fallback';
            const isManualOverride = onFallback && switchReason === 'manual_override';
            const primarySensorAlarm = Boolean(effectiveSignalState?.state && effectiveSignalState.state !== 'normal');
            const priLabel = formatInputDesc(inputCfg, ioDisplayCtx);
            const fbLabel = formatInputDesc(fbCfg, ioDisplayCtx);

            return (
              <div className="mb-5 p-3.5 rounded-xl border border-[var(--glass-border)] bg-[var(--input-bg)] space-y-2.5">
                <div className="flex items-center justify-between gap-3 flex-wrap">
                  <div className="flex items-center gap-2">
                    <span className="text-[10px] font-black uppercase tracking-wider text-[var(--text-primary)]">
                      ⇄ {t('watchdog.liveSwitcherTitle', 'Continuity · Live Input Switch')}
                    </span>
                    {onFallback && isManualOverride && (
                      <span className="text-[9px] font-bold px-2 py-0.5 rounded bg-cyan-500/15 text-cyan-500 border border-cyan-500/30">
                        {t('watchdog.fallbackManualBadge', 'FALLBACK (MANUAL)')}
                      </span>
                    )}
                    {onFallback && !isManualOverride && (
                      <span className="text-[9px] font-black px-2 py-0.5 rounded bg-amber-500/15 text-amber-500 border border-amber-500/30">
                        {t('watchdog.fallbackAutoBadge', 'FALLBACK (AUTO)')}
                      </span>
                    )}
                  </div>

                  {canOperate && (
                    <button
                      type="button"
                      disabled={!isRunning || switchingInput}
                      onClick={() => handleSwitchInput(onFallback ? 'primary' : 'fallback')}
                      className={`px-3 py-1.5 rounded-lg text-[11px] font-bold uppercase tracking-wider border transition-colors cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed ${
                        onFallback
                          ? 'bg-brand-lime/15 text-brand-lime border-brand-lime/35 hover:bg-brand-lime/25'
                          : 'bg-cyan-500/15 text-cyan-500 border-cyan-500/35 hover:bg-cyan-500/25'
                      }`}
                    >
                      {switchingInput
                        ? t('watchdog.switchingInput', 'Switching...')
                        : onFallback
                        ? `↩ ${t('watchdog.returnToPrimary', 'Return to Primary')}`
                        : `⇄ ${t('watchdog.forceFallback', 'Force Fallback')}`}
                    </button>
                  )}
                </div>

                {switchError && (
                  <div className="p-2 rounded-lg bg-red-500/15 border border-red-500/30 text-[11px] text-red-400">
                    {switchError}
                  </div>
                )}

                {isManualOverride && (
                  <div className="text-[11px] text-cyan-500">
                    {t('watchdog.manualOverrideReminder', 'Manual fallback override active — automatic return to primary stays paused until you switch back manually.')}
                  </div>
                )}

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-xs font-mono">
                  <div className={`p-2.5 rounded-lg border transition-colors ${
                    !onFallback
                      ? 'bg-brand-lime/10 border-brand-lime/30'
                      : 'bg-[var(--input-bg)] border-[var(--glass-border)] opacity-75'
                  }`}>
                    <div className="flex items-center justify-between gap-2 mb-1">
                      <span className="text-[10px] font-bold uppercase text-[var(--text-secondary)]">
                        {t('watchdog.primarySlotLabel', 'Primary')}
                      </span>
                      <div className="flex items-center gap-1.5">
                        {primarySensorAlarm && (
                          <span className="text-[9px] font-bold px-1.5 py-0.5 rounded bg-red-500/15 text-red-400 border border-red-500/30">
                            🚨 {(effectiveSignalState?.tripped_sensors || []).map(s => s.toUpperCase()).join('+') || 'ALARM'}
                          </span>
                        )}
                        {!onFallback && isRunning && (
                          <span className="text-[9px] font-black px-1.5 py-0.5 rounded bg-brand-lime/20 text-brand-lime">
                            {t('watchdog.onAirPill', 'ON AIR')}
                          </span>
                        )}
                      </div>
                    </div>
                    <div className="truncate text-[var(--text-primary)]" title={priLabel}>{priLabel}</div>
                  </div>

                  <div className={`p-2.5 rounded-lg border transition-colors ${
                    onFallback
                      ? isManualOverride
                        ? 'bg-cyan-500/10 border-cyan-500/35'
                        : 'bg-amber-500/10 border-amber-500/35'
                      : 'bg-[var(--input-bg)] border-[var(--glass-border)] opacity-75'
                  }`}>
                    <div className="flex items-center justify-between gap-2 mb-1">
                      <span className="text-[10px] font-bold uppercase text-[var(--text-secondary)]">
                        {t('watchdog.fallbackSlotLabel', 'Fallback')}
                      </span>
                      {onFallback && isRunning && (
                        <span className={`text-[9px] font-black px-1.5 py-0.5 rounded ${
                          isManualOverride
                            ? 'bg-cyan-500/20 text-cyan-500'
                            : 'bg-amber-500/20 text-amber-500'
                        }`}>
                          {t('watchdog.onAirPill', 'ON AIR')}
                        </span>
                      )}
                    </div>
                    <div className="truncate text-[var(--text-primary)]" title={fbLabel}>{fbLabel}</div>
                  </div>
                </div>
              </div>
            );
          })()}

          {showPreview ? (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-5 items-start">
              {/* Col 1: Stats */}
              <div className="space-y-3">
                <div className="grid grid-cols-2 gap-3">
                  <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-xl p-3 text-center">
                    <div className="text-[9px] uppercase font-bold text-[var(--text-secondary)] mb-0.5">Status</div>
                    <div
                      className={`font-black text-xs tracking-tight ${
                        currentProcess.status === 'running'
                          ? 'text-brand-lime'
                          : currentProcess.status === 'error'
                          ? 'text-red-400'
                          : 'text-white/60'
                      }`}
                    >
                      {currentProcess.status.toUpperCase()}
                    </div>
                  </div>
                  <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-xl p-3 text-center">
                    <div className="text-[9px] uppercase font-bold text-[var(--text-secondary)] mb-0.5">Bitrate</div>
                    <div className="font-bold font-mono text-xs text-[var(--text-primary)]">
                      {currentProcess.bitrate || '0 kb/s'}
                    </div>
                  </div>
                  <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-xl p-3 text-center">
                    <div className="text-[9px] uppercase font-bold text-[var(--text-secondary)] mb-0.5">FPS</div>
                    <div className="font-bold font-mono text-xs text-[var(--text-primary)]">
                      {currentProcess.fps || '0'}
                    </div>
                  </div>
                  <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-xl p-3 text-center">
                    <div className="text-[9px] uppercase font-bold text-[var(--text-secondary)] mb-0.5">Speed</div>
                    <div className="font-bold font-mono text-xs text-[var(--text-primary)]">
                      {currentProcess.speed || '0x'}
                    </div>
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-xl p-3 flex justify-between items-center">
                    <span className="text-[9px] uppercase font-black text-[var(--text-secondary)]">CPU Usage</span>
                    <span className="font-mono font-bold text-brand-lime text-xs">{currentProcess.cpu || 0}%</span>
                  </div>
                  <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-xl p-3 flex justify-between items-center">
                    <span className="text-[9px] uppercase font-black text-[var(--text-secondary)]">RAM Usage</span>
                    <span className="font-mono font-bold text-brand-orange text-xs">{currentProcess.ram || 0} MB</span>
                  </div>
                </div>
              </div>

              {/* Col 2: Live Preview or Informative Card */}
              <div className="flex flex-col justify-center">
                {isHlsLocal ? (
                  <div className="space-y-2">
                    <HlsPlayer src={activePlayerHlsSrc} />
                    {publicHlsUrl && (
                      <div className="flex items-center justify-between gap-2 p-2 bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-xl">
                        <div className="flex items-center gap-1.5 overflow-hidden">
                          <span className="text-[10px] uppercase font-mono font-bold text-brand-lime shrink-0">HLS URL:</span>
                          <span className="text-[11px] font-mono text-[var(--text-secondary)] truncate" title={publicHlsUrl}>
                            {publicHlsUrl}
                          </span>
                        </div>
                        <button
                          type="button"
                          onClick={() => {
                            copyToClipboard(publicHlsUrl).then((ok) => {
                              if (ok) {
                                setCopyHlsSuccess(true);
                                setTimeout(() => setCopyHlsSuccess(false), 2000);
                              }
                            });
                          }}
                          className="px-2.5 py-1 bg-white/5 hover:bg-white/10 text-[var(--text-primary)] text-[10px] font-bold uppercase rounded-lg border border-[var(--glass-border)] transition-colors shrink-0 cursor-pointer"
                        >
                          {copyHlsSuccess ? t('common.copied', '¡Copiado!') : t('common.copy', 'Copiar')}
                        </button>
                      </div>
                    )}
                  </div>
                ) : isHlsRemote && !previewEnabled ? (
                  <div className="aspect-video bg-[var(--input-bg)] rounded-xl border border-[var(--glass-border)] flex flex-col items-center justify-center p-6 text-center shadow-xl">
                    <span className="text-3xl mb-2">🌐</span>
                    <h4 className="text-xs uppercase font-bold text-brand-orange tracking-wider">
                      {t('modals.preview.hlsRemoteTitle', 'Emisión HLS HTTP Activa (PUT/POST)')}
                    </h4>
                    <p className="text-[11px] text-[var(--text-secondary)] mt-1 max-w-sm">
                      {t('modals.preview.hlsRemoteDesc', 'El flujo se transfiere directamente a un destino HTTP remoto. El monitor de vídeo local está desactivado para maximizar el rendimiento.')}
                    </p>
                    <div className="mt-3 px-3 py-1.5 bg-black/40 rounded-lg border border-white/5 font-mono text-[10px] text-zinc-300 max-w-full truncate">
                      {outputConfig.path || 'HTTP Ingest URL'}
                    </div>
                  </div>
                ) : previewEnabled ? (
                  <div className="aspect-video bg-black rounded-xl overflow-hidden border border-white/5 flex items-center justify-center relative shadow-2xl">
                    <img
                      src={`${API}/processes/${currentProcess.id}/preview`}
                      alt="Live Preview"
                      className="max-h-full max-w-full object-contain"
                    />
                    <div className="absolute top-2.5 left-2.5 px-2 py-0.5 bg-brand-lime text-black text-[8px] font-black rounded tracking-wider uppercase animate-pulse">
                      LIVE
                    </div>
                  </div>
                ) : (
                  <div className="aspect-video bg-[var(--input-bg)] rounded-xl border border-[var(--glass-border)] flex flex-col items-center justify-center p-6 text-center shadow-xl">
                    <span className="text-3xl mb-2">⚡</span>
                    <h4 className="text-xs uppercase font-bold text-brand-lime tracking-wider">
                      {t('modals.preview.disabledTitle', 'Monitor de Vídeo Desactivado')}
                    </h4>
                    <p className="text-[11px] text-[var(--text-secondary)] mt-1 max-w-sm">
                      {t('modals.preview.disabledDesc', 'El monitor secundario se encuentra desactivado para maximizar el rendimiento de la CPU y evitar caídas en la captura en tiempo real.')}
                    </p>
                    <span className="text-[10px] text-zinc-400 mt-2 font-mono">
                      {t('modals.preview.enableInSettings', 'Puedes reactivarlo en Configuración del Servicio → Filtros → Ajustes Avanzados.')}
                    </span>
                  </div>
                )}
              </div>
            </div>
          ) : (
            <div className="max-w-3xl mx-auto space-y-3">
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-xl p-3 text-center">
                  <div className="text-[9px] uppercase font-bold text-[var(--text-secondary)] mb-0.5">Status</div>
                  <div
                    className={`font-black text-xs tracking-tight ${
                      currentProcess.status === 'running'
                        ? 'text-brand-lime'
                        : currentProcess.status === 'error'
                        ? 'text-red-400'
                        : 'text-white/60'
                    }`}
                  >
                    {currentProcess.status.toUpperCase()}
                  </div>
                </div>
                <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-xl p-3 text-center">
                  <div className="text-[9px] uppercase font-bold text-[var(--text-secondary)] mb-0.5">Bitrate</div>
                  <div className="font-bold font-mono text-xs text-[var(--text-primary)]">
                    {currentProcess.bitrate || '0 kb/s'}
                  </div>
                </div>
                <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-xl p-3 text-center">
                  <div className="text-[9px] uppercase font-bold text-[var(--text-secondary)] mb-0.5">Stream</div>
                  <div className="font-bold font-mono text-xs text-[var(--text-primary)]">AUDIO ONLY</div>
                </div>
                <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-xl p-3 text-center">
                  <div className="text-[9px] uppercase font-bold text-[var(--text-secondary)] mb-0.5">Speed</div>
                  <div className="font-bold font-mono text-xs text-[var(--text-primary)]">
                    {currentProcess.speed || '0x'}
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-xl p-3 flex justify-between items-center">
                  <span className="text-[9px] uppercase font-black text-[var(--text-secondary)]">CPU Usage</span>
                  <span className="font-mono font-bold text-brand-lime text-xs">{currentProcess.cpu || 0}%</span>
                </div>
                <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-xl p-3 flex justify-between items-center">
                  <span className="text-[9px] uppercase font-black text-[var(--text-secondary)]">RAM Usage</span>
                  <span className="font-mono font-bold text-brand-orange text-xs">{currentProcess.ram || 0} MB</span>
                </div>
              </div>

              {!isVideoProcess && isRunning && (
                <div className="p-3.5 bg-brand-blue/10 border border-brand-blue/20 rounded-xl flex items-center gap-3 animate-in fade-in duration-300">
                  <span className="text-xl">📻</span>
                  <div>
                    <div className="font-bold text-brand-blue uppercase text-xs tracking-wider">Audio-Only Broadcast Active</div>
                    <div className="text-[11px] text-[var(--text-secondary)] mt-0.5">This service does not produce video outputs. Audio signals are processing normally.</div>
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Telemetry Snapshot Panel (Normal Mode) */}
          {!currentProcess.debug_mode && (
            <div className="bg-[var(--bg-card)] border border-[var(--glass-border)] text-[var(--text-primary)] rounded-xl p-4 max-w-5xl mx-auto w-full space-y-3">
              <div className="flex justify-between items-center pb-2 border-b border-[var(--glass-border)] flex-wrap gap-2">
                <div className="flex items-center gap-2">
                  <span className="w-2 h-2 rounded-full bg-brand-lime animate-pulse" />
                  <span className="text-[var(--text-primary)] font-bold uppercase tracking-wider text-[10px]">
                    {t('modals.telemetry.title', 'Telemetría de Progreso (Snapshot)')}
                  </span>
                  <span className="text-[9px] text-[var(--text-secondary)] bg-white/5 px-2 py-0.5 rounded font-mono">
                    ⚡ {t('modals.telemetry.ramBuffer', 'Buffer RAM')}
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => setShowDiagnosticLogs((prev) => !prev)}
                  className={`px-2.5 py-1 text-[9px] font-bold rounded uppercase tracking-wider transition-colors cursor-pointer border flex items-center gap-1.5 ${
                    showDiagnosticLogs
                      ? 'bg-brand-lime/15 text-brand-lime border-brand-lime/30'
                      : 'bg-white/5 hover:bg-white/10 text-[var(--text-primary)] border-[var(--glass-border)]'
                  }`}
                >
                  <span>📋</span>
                  <span>
                    {showDiagnosticLogs
                      ? t('modals.diagnosticLogs.hide', 'Ocultar Logs')
                      : t('modals.diagnosticLogs.show', 'Ver Registro de Ejecución (Logs)')}
                  </span>
                </button>
              </div>

              <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                {showFrames && (
                  <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-2.5 flex flex-col justify-between">
                    <span className="text-[9px] uppercase font-bold text-[var(--text-secondary)]">Frames</span>
                    <span className="text-[var(--text-primary)] font-mono font-black text-sm">{progressData?.frame}</span>
                  </div>
                )}
                {showFps && (
                  <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-2.5 flex flex-col justify-between">
                    <span className="text-[9px] uppercase font-bold text-[var(--text-secondary)]">FPS</span>
                    <span className="text-[var(--text-primary)] font-mono font-black text-sm">{progressData?.fps}</span>
                  </div>
                )}
                {showBitrate && (
                  <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-2.5 flex flex-col justify-between">
                    <span className="text-[9px] uppercase font-bold text-[var(--text-secondary)]">Bitrate</span>
                    <span className="text-[var(--text-primary)] font-mono font-black text-sm">{progressData?.bitrate}</span>
                  </div>
                )}
                {showSpeed && (
                  <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-2.5 flex flex-col justify-between">
                    <span className="text-[9px] uppercase font-bold text-[var(--text-secondary)]">Speed</span>
                    <span className="text-[var(--text-primary)] font-mono font-black text-sm">{progressData?.speed}</span>
                  </div>
                )}
                {showDups && (
                  <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-2.5 flex flex-col justify-between">
                    <span className="text-[9px] uppercase font-bold text-[var(--text-secondary)]">Dups</span>
                    <span className="text-[var(--text-primary)] font-mono font-black text-sm">{progressData?.dup_frames}</span>
                  </div>
                )}
                {showDrops && (
                  <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-2.5 flex flex-col justify-between">
                    <span className="text-[9px] uppercase font-bold text-[var(--text-secondary)]">Drops</span>
                    <span className="text-[var(--text-primary)] font-mono font-black text-sm">{progressData?.drop_frames}</span>
                  </div>
                )}
              </div>
            </div>
          )}

          {/* Diagnostic Execution Log Panel (Production or Debug Mode) */}
          {(currentProcess.debug_mode || showDiagnosticLogs) && (
            <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-xl p-3.5 font-mono text-xs space-y-2 max-w-5xl mx-auto w-full animate-in fade-in duration-200">
              <div className="flex justify-between items-center border-b border-[var(--glass-border)] pb-2 flex-wrap gap-2">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className={`w-2 h-2 rounded-full ${currentProcess.debug_mode ? 'bg-brand-orange' : 'bg-brand-lime'} animate-pulse`} />
                  <span className={`${currentProcess.debug_mode ? 'text-brand-orange' : 'text-brand-lime'} font-bold uppercase tracking-wider text-[10px]`}>
                    {currentProcess.debug_mode
                      ? t('modals.debugConsole.title', 'FFmpeg Real-Time Audit Console (Debug Mode)')
                      : t('modals.diagnosticLogs.title', 'Registro de Ejecución y Diagnóstico')}
                  </span>
                  <span className="text-[9px] text-[var(--text-secondary)] bg-white/5 px-2 py-0.5 rounded font-mono select-all">
                    📁 {currentProcess.log_file_path || `data/logs/process_${currentProcess.id}.log`}
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={handleCopyLogs}
                    className="px-2.5 py-1 bg-white/5 hover:bg-white/10 text-[var(--text-primary)] border border-[var(--glass-border)] text-[9px] font-bold rounded uppercase tracking-wider transition-colors cursor-pointer flex items-center gap-1"
                  >
                    {copySuccess ? '✓ ' + t('common.copied', 'Copied') : t('common.copyLogs', 'Copy Logs')}
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      const a = document.createElement('a');
                      a.href = `${API}/api/processes/${currentProcess.id}/download-log`;
                      a.download = `process_${currentProcess.id}.log`;
                      a.click();
                    }}
                    className={`px-2.5 py-1 text-[9px] font-bold rounded uppercase tracking-wider transition-colors cursor-pointer border ${
                      currentProcess.debug_mode
                        ? 'bg-brand-orange/15 hover:bg-brand-orange/25 text-brand-orange border-brand-orange/30'
                        : 'bg-brand-lime/15 hover:bg-brand-lime/25 text-brand-lime border-brand-lime/30'
                    }`}
                  >
                    {t('common.downloadLog', 'Download Log')}
                  </button>
                  <span className="text-[var(--text-secondary)] text-[10px] font-bold">{activeLogs.length} {t('common.lines', 'lines')}</span>
                </div>
              </div>

              <div
                ref={processLogsContainerRef}
                className="h-72 overflow-y-auto space-y-1 custom-scrollbar pr-2 select-text text-[11px] leading-relaxed"
              >
                {activeLogs.length === 0 ? (
                  <div className="text-[var(--text-secondary)] opacity-40 italic text-center py-20 select-none">
                    {isRunning
                      ? t('modals.diagnosticLogs.waiting', 'Servicio activo. Esperando salida de FFmpeg...')
                      : t('modals.diagnosticLogs.empty', 'No hay registros disponibles para este proceso.')}
                  </div>
                ) : (
                  activeLogs.map((log, i) => {
                    const logMsg = typeof log === 'string' ? log : log.message || '';
                    const logTime = typeof log === 'object' && log.timestamp ? new Date(log.timestamp).toLocaleTimeString() : '';
                    const isErr = logMsg.toLowerCase().includes('error') || logMsg.toLowerCase().includes('failed') || (typeof log === 'object' && log.level === 'ERROR');
                    const isWarn = logMsg.toLowerCase().includes('warn') || (typeof log === 'object' && log.level === 'WARN');

                    return (
                      <div key={i} className="whitespace-pre-wrap flex items-start gap-2">
                        {logTime && (
                          <span className="text-[var(--text-secondary)] select-none shrink-0 opacity-70">
                            [{logTime}]
                          </span>
                        )}
                        <span
                          className={`${
                            isErr ? 'text-red-400 font-bold' : isWarn ? 'text-amber-400' : 'text-[var(--text-primary)]'
                          }`}
                        >
                          {logMsg}
                        </span>
                      </div>
                    );
                  })
                )}
              </div>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="p-4 border-t border-[var(--glass-border)] flex-shrink-0 bg-white/2 flex justify-between items-center flex-wrap gap-3">
          <div>
            {canAdmin && (
              <button
                onClick={() => {
                  fetch(`${API}/processes/${currentProcess.id}/export`)
                    .then((r) => r.json())
                    .then((data) => {
                      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
                      const a = document.createElement('a');
                      a.href = URL.createObjectURL(blob);
                      a.download = `${currentProcess.name}_profile.json`;
                      a.click();
                    });
                }}
                className="pill-button bg-white/10 hover:bg-white/15 text-xs py-1.5 px-4 cursor-pointer"
              >
                EXPORT PROFILE
              </button>
            )}
          </div>

          <div className="flex gap-2">
            {canManage && (
              <button
                disabled={!!actionPending[currentProcess.id]}
                onClick={() => {
                  onEditProcess(currentProcess);
                  onClose();
                }}
                className="pill-button bg-blue-500/20 hover:bg-blue-500/30 text-blue-400 text-xs font-bold py-1.5 px-4 border border-blue-500/25 disabled:opacity-50 disabled:pointer-events-none cursor-pointer"
              >
                EDIT CONFIG
              </button>
            )}

            {canAdmin && (
              <>
                <button
                  disabled={!!actionPending[currentProcess.id]}
                  onClick={() => {
                    onCloneProcess(currentProcess);
                    onClose();
                  }}
                  className="pill-button bg-white/10 hover:bg-white/15 text-xs py-1.5 px-4 disabled:opacity-50 disabled:pointer-events-none cursor-pointer"
                >
                  CLONE SERVICE
                </button>

                {canCloneAsTask && (
                  <button
                    disabled={!!actionPending[currentProcess.id]}
                    onClick={async () => {
                      try {
                        const res = await fetch(`${API}/processes/${currentProcess.id}/clone-as-task`, { method: 'POST' });
                        if (!res.ok) throw new Error('Failed to clone service as task');
                        alert(t('common.clonedSuccess', 'Cloned successfully!'));
                        onClose();
                      } catch (err: any) {
                        alert(err.message || 'Error cloning service as task');
                      }
                    }}
                    className="pill-button bg-brand-lime/10 hover:bg-brand-lime/20 text-brand-lime border border-brand-lime/20 text-xs font-bold py-1.5 px-3 disabled:opacity-50 disabled:pointer-events-none cursor-pointer"
                  >
                    COPY AS TASK
                  </button>
                )}
              </>
            )}

            {canOperate && (currentProcess.status === 'running' ? (
              <>
                <button
                  disabled={!!actionPending[currentProcess.id]}
                  onClick={() => onRestartService(currentProcess.id, currentProcess.name)}
                  className={`pill-button hover:scale-[1.02] text-black text-xs font-black py-1.5 px-5 transition-all disabled:opacity-50 disabled:pointer-events-none flex items-center gap-1.5 justify-center cursor-pointer ${
                    currentProcess.pending_changes
                      ? 'bg-brand-orange shadow-xl shadow-brand-orange/20'
                      : 'bg-brand-lime shadow-xl shadow-brand-lime/20'
                  }`}
                >
                  {actionPending[currentProcess.id] === 'restarting' && (
                    <span className="w-3.5 h-3.5 border-2 border-black border-t-transparent rounded-full animate-spin inline-block" />
                  )}
                  {actionPending[currentProcess.id] === 'restarting' ? 'RESTARTING...' : 'RESTART SERVICE'}
                </button>
                {isHaControlled ? (
                  <ServiceHaArmButton
                    service={currentProcess}
                    canOperate={canOperate}
                    API={API}
                    variant="pill"
                  />
                ) : (
                  <button
                    disabled={!!actionPending[currentProcess.id]}
                    onClick={() => onStopService(currentProcess.id, currentProcess.name)}
                    className="pill-button bg-red-500/20 hover:bg-red-500/30 text-red-400 text-xs font-bold py-1.5 px-5 disabled:opacity-50 disabled:pointer-events-none flex items-center gap-1.5 justify-center cursor-pointer"
                  >
                    {actionPending[currentProcess.id] === 'stopping' && (
                      <span className="w-3.5 h-3.5 border-2 border-red-400 border-t-transparent rounded-full animate-spin inline-block" />
                    )}
                    {actionPending[currentProcess.id] === 'stopping' ? 'STOPPING...' : 'STOP SERVICE'}
                  </button>
                )}
              </>
            ) : isHaControlled ? (
              <ServiceHaArmButton
                service={currentProcess}
                canOperate={canOperate}
                API={API}
                variant="pill"
              />
            ) : (
              <button
                disabled={!!actionPending[currentProcess.id]}
                onClick={() => onStartService(currentProcess.id)}
                className="pill-button bg-brand-lime hover:scale-[1.02] text-black text-xs font-black py-1.5 px-5 disabled:opacity-50 disabled:pointer-events-none flex items-center gap-1.5 justify-center cursor-pointer"
              >
                {actionPending[currentProcess.id] === 'starting' && (
                  <span className="w-3.5 h-3.5 border-2 border-black border-t-transparent rounded-full animate-spin inline-block" />
                )}
                {actionPending[currentProcess.id] === 'starting' ? 'STARTING...' : 'START SERVICE'}
              </button>
            ))}

            <button
              onClick={onClose}
              className="pill-button bg-white/5 hover:bg-white/10 text-xs border border-white/10 py-1.5 px-4 cursor-pointer"
            >
              CLOSE
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
