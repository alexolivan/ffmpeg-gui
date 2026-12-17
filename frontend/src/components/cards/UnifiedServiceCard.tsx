import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { formatInputDesc, formatOutputDesc } from '../../utils/formatters';
import { useIoDisplayContext } from '../../hooks/useIoDisplayContext';
import { 
  PlayIcon, 
  StopIcon, 
  RefreshIcon, 
  PencilIcon, 
  ClipboardIcon, 
  TrashIcon, 
  LightningIcon, 
  ShieldIcon,
  CalendarIcon,
  ExportIcon,
  PowerIcon
} from '../Icons';
import { EngineLogo } from '../common/EngineLogo';
import {
  ServiceNotificationMuteBadge,
  ServiceNotificationMuteButton,
} from './ServiceNotificationMuteControl';
import { MicroSparkline } from '../common/MicroSparkline';
import { ServiceRRDDrawer } from './ServiceRRDDrawer';
import { PermissionLevelBadge } from '../common/PermissionLevelBadge';
import { ServiceHaArmButton, ServiceHaBadge } from '../common/ServiceHaBadge';
import { hasMinLevel, type CapabilityLevel } from '../../utils/permissions';
import {
  getWatchdogCounterSummary,
  type SignalWatchdogState,
  type WatchdogTelemetry,
} from '../../types/watchdogTelemetry';
import { isZmqFallbackActive } from '../../utils/zmqFallback';

export interface ServiceItem {
  id: number;
  name: string;
  alias?: string | null;
  service_type?: string; // 'ffmpeg_stream', 'icecast_server', 'kiosk_browser', 'mediamtx_hub', 'pipewire_hub', 'desktop'
  type?: string;
  status: string;
  pid?: number | null;
  cpu?: number;
  ram?: number;
  bitrate?: string | null;
  fps?: string | null;
  speed?: string | null;
  sparkline?: number[] | null;
  sparkline_metric?: string | null;
  has_rrd_outlier?: boolean;
  ffmpeg_build_id?: number | null;
  input_config?: any;
  output_config?: any;
  codec_config?: any;
  filter_config?: any;
  config?: any;
  auto_start?: boolean;
  startup_order?: number;
  startup_delay?: number;
  watchdog_enabled?: boolean;
  watchdog_retries?: number;
  watchdog_min_speed?: number | null;
  watchdog_min_speed_duration?: number;
  watchdog_max_memory_mb?: number | null;
  watchdog_max_memory_duration?: number;
  signal_watchdog?: any;
  signal_watchdog_state?: SignalWatchdogState;
  watchdog_telemetry?: WatchdogTelemetry;
  pending_changes?: boolean;
  pending_change_mode?: 'none' | 'reload' | 'restart';
  notification_mute?: any;
  last_start?: string | null;
  last_stop?: string | null;
  restart_count?: number;
  network_timeout?: number;
  debug_mode?: boolean;
  log_storage_id?: number | null;
  dependencies?: Array<{
    id?: number;
    provider_service_id: number;
    provider_name?: string;
    is_auto_managed?: boolean;
  }>;
  active_leases?: string[];
  is_pinned?: boolean;
  allow_auto_start_deps?: boolean;
  allow_auto_stop_deps?: boolean;
  ptp_role?: string | null;
  ptp_time_stamping?: string | null;
  ha_enabled?: boolean;
  ha_uuid?: string | null;
  ha_trigger_key?: string | null;
  ha_policy?: string | null;
  ha_critical_for_health?: boolean;
  ha_desired_running?: boolean;
}

interface UnifiedServiceCardProps {
  service: ServiceItem;
  telemetryItem?: any;
  backupServiceName?: string;
  actionPending?: 'starting' | 'stopping' | 'restarting';
  onStartService: (procId: number) => void;
  onStopService: (procId: number, name?: string) => void;
  onRestartService: (procId: number, name: string) => void;
  onHaArmService?: (procId: number, armed: boolean) => Promise<void> | void;
  onEditProcess: (service: ServiceItem) => void;
  onCloneProcess?: (service: ServiceItem) => void;
  onDeleteProcess: (service: ServiceItem) => void;
  onSelectedProcess: (service: ServiceItem) => void;
  onExportProcess?: (service: ServiceItem) => void;
  onCloneAsTask?: (service: ServiceItem) => void;
  serviceLevel?: CapabilityLevel;
  API?: string;
}

const formatUptime = (lastStartStr: string | null | undefined, isRunning: boolean = true): string => {
  if (!isRunning || !lastStartStr) return '-';
  const start = new Date(lastStartStr);
  const diffMs = Date.now() - start.getTime();
  if (diffMs <= 0) return '0s';
  
  const diffSecs = Math.floor(diffMs / 1000);
  const days = Math.floor(diffSecs / 86400);
  const hours = Math.floor((diffSecs % 86400) / 3600);
  const mins = Math.floor((diffSecs % 3600) / 60);
  const secs = diffSecs % 60;
  
  if (days > 0) return `${days}d ${hours}h`;
  if (hours > 0) return `${hours}h ${mins}m`;
  if (mins > 0) return `${mins}m ${secs}s`;
  return `${secs}s`;
};

export const hasVideo = (proc: ServiceItem): boolean => {
  if (!proc) return false;
  const svcType = proc.service_type || 'ffmpeg_stream';
  if (svcType !== 'ffmpeg_stream') return false;
  try {
    const codecCfg = typeof proc.codec_config === 'string' 
      ? JSON.parse(proc.codec_config) 
      : (proc.codec_config || proc.config?.codec_config || {});
    if (codecCfg.vcodec === 'none') return false;
    if (codecCfg.vcodec && codecCfg.vcodec !== 'none') return true;

    const inputCfg = typeof proc.input_config === 'string' 
      ? JSON.parse(proc.input_config) 
      : (proc.input_config || proc.config?.input_config || {});
    if (inputCfg.has_video === false) return false;
    if (inputCfg.has_video === true) return true;

    // Check if input is audio-only device or type
    const inType = (inputCfg.type || proc.type || '').toLowerCase();
    if (['alsa', 'pulseaudio', 'jack', 'sndio', 'audio'].includes(inType)) {
      return false;
    }

    const outCfg = typeof proc.output_config === 'string'
      ? JSON.parse(proc.output_config)
      : (proc.output_config || proc.config?.output_config || {});
    if (outCfg.has_video === false) return false;

    // If fps is reported and > 0, it is video
    if (proc.fps && parseFloat(proc.fps) > 0) return true;

    // If audio codec is specified without any video codec
    if (codecCfg.acodec && !codecCfg.vcodec) return false;
  } catch (e) {
    // Ignore parse errors
  }
  return false;
};

export const UnifiedServiceCard: React.FC<UnifiedServiceCardProps> = ({
  service,
  telemetryItem,
  backupServiceName,
  actionPending,
  onStartService,
  onStopService,
  onRestartService,
  onHaArmService,
  onEditProcess,
  onCloneProcess,
  onDeleteProcess,
  onSelectedProcess,
  onExportProcess,
  onCloneAsTask,
  serviceLevel = 'admin',
  API = ''
}) => {
  const { t } = useTranslation();
  const ioDisplayCtx = useIoDisplayContext();
  const [isRrdExpanded, setIsRrdExpanded] = useState(false);
  const canOperate = hasMinLevel(serviceLevel, 'operate');
  const isHaControlled = Boolean(service?.ha_enabled);
  const canManage = hasMinLevel(serviceLevel, 'manage');
  const canAdmin = hasMinLevel(serviceLevel, 'admin');
  const isRunning = service.status === 'running';
  const isError = service.status === 'error';
  const isPending = !!actionPending;
  const isRetrying = !!service.watchdog_enabled && (service.restart_count || 0) > 0 && service.status !== 'running' && service.status !== 'stopped';

  const cpu = telemetryItem?.cpu ?? service.cpu ?? 0;
  const ram = telemetryItem?.ram ?? service.ram ?? 0;
  const bitrate = telemetryItem?.bitrate || service.bitrate || '0 kb/s';
  const fps = telemetryItem?.fps || service.fps || '0';
  const speed = telemetryItem?.speed || service.speed || '0x';
  const pid = telemetryItem?.pid || service.pid;
  const sparkline = telemetryItem?.sparkline || service.sparkline || [];
  const hasRrdOutlier = telemetryItem?.has_rrd_outlier ?? service.has_rrd_outlier ?? false;
  const effectiveWatchdogTelemetry = telemetryItem?.watchdog_telemetry ?? service.watchdog_telemetry;
  const effectiveSignalState = telemetryItem?.signal_watchdog_state ?? service.signal_watchdog_state;
  const wdSummary = getWatchdogCounterSummary(effectiveWatchdogTelemetry);

  const serviceType = service.service_type || 'ffmpeg_stream';
  const isFfmpegStream = serviceType === 'ffmpeg_stream';
  const isVideo = hasVideo(service);
  const hasBitrate = Boolean(bitrate && bitrate !== 'N/A' && bitrate !== '0 kb/s' && bitrate !== '0.0kbits/s' && bitrate !== '0');
  const hasFps = Boolean(isVideo && fps && fps !== '0' && fps !== 'N/A');

  const inputCfg = service.input_config || service.config?.input_config;
  const fallbackCfg = (service as any).fallback_input || service.config?.fallback_input;
  const signalWatchdogCfg = (service as any).signal_watchdog || service.config?.signal_watchdog;
  const zmqFallbackActive = isZmqFallbackActive(signalWatchdogCfg, fallbackCfg);
  const activeInputSlot = isRunning ? (effectiveSignalState?.active_input_slot || 'primary') : 'primary';
  const isManualFallback = zmqFallbackActive && activeInputSlot === 'fallback' && effectiveSignalState?.switch_reason === 'manual_override';
  const isAutoFallback = zmqFallbackActive && activeInputSlot === 'fallback' && effectiveSignalState?.switch_reason !== 'manual_override';
  const outputCfg = service.output_config || service.config?.output_config;

  return (
    <div 
      onClick={() => onSelectedProcess(service)}
      className={`group relative flex flex-col p-3.5 rounded-xl border transition-all duration-200 cursor-pointer ${
        isRunning 
          ? 'bg-brand-lime/5 border-brand-lime/20 hover:bg-brand-lime/10 hover:border-brand-lime/40' 
          : isError
          ? 'bg-red-500/5 border-red-500/20 hover:bg-red-500/10 hover:border-red-500/40'
          : 'bg-white/2 hover:bg-white/5 border-[var(--glass-border)] opacity-85 hover:opacity-100'
      }`}
    >
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
      {/* Left Info Column */}
      <div className="flex flex-col gap-1.5 min-w-0 flex-1 pr-4">
        {/* Title & Badges Row */}
        <div className="flex items-center gap-2 flex-wrap">
          {/* Status Indicator Dot */}
          <span className={`w-2.5 h-2.5 rounded-full flex-shrink-0 ${
            actionPending === 'starting' ? 'bg-blue-500 animate-pulse' :
            actionPending === 'stopping' ? 'bg-brand-orange animate-pulse' :
            actionPending === 'restarting' ? 'bg-purple-500 animate-pulse' :
            isRetrying ? 'bg-brand-orange animate-pulse' :
            isRunning && wdSummary.isFlapping ? 'bg-amber-400 animate-pulse shadow-[0_0_6px_rgba(251,191,36,0.6)]' :
            isRunning ? 'bg-brand-lime shadow-[0_0_6px_rgba(212,255,91,0.5)]' :
            isError ? 'bg-red-500 shadow-[0_0_6px_rgba(239,68,68,0.5)]' :
            'bg-zinc-600'
          }`} />

          {/* Service Title & Alias */}
          <span className="font-bold text-[var(--text-primary)] text-sm group-hover:text-brand-lime transition-colors truncate">
            {service.alias || service.name}
            {service.alias && (
              <span className="text-xs font-normal text-[var(--text-secondary)] ml-1.5 opacity-80" title={`Original Name: ${service.name}`}>
                [{service.name}]
              </span>
            )}
          </span>

          {/* Service Type Tag */}
          <span className={`text-[9px] uppercase font-mono px-2 py-0.5 rounded border font-bold flex items-center gap-1.5 ${
            serviceType === 'ffmpeg_stream' 
              ? 'bg-brand-orange/10 text-brand-orange border-brand-orange/30' 
              : serviceType === 'mediamtx_hub'
              ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30'
              : serviceType === 'icecast_server' 
              ? 'bg-blue-500/10 text-blue-400 border-blue-500/30' 
              : serviceType === 'kiosk_browser' 
              ? 'bg-amber-500/10 text-amber-400 border-amber-500/30' 
              : serviceType === 'desktop'
              ? 'bg-cyan-500/10 text-cyan-400 border-cyan-500/30'
              : serviceType === 'pipewire_hub'
              ? 'bg-brand-lime/10 text-brand-lime border-brand-lime/30'
              : 'bg-purple-500/10 text-purple-400 border-purple-500/30'
          }`}>
            <EngineLogo
              softwareType={
                serviceType === 'kiosk_browser'
                  ? (service.config?.kiosk_config?.engine_id || 'chromium')
                  : serviceType === 'pipewire_hub'
                  ? 'pipewire'
                  : serviceType
              }
              size={12}
              API={API}
            />
            {serviceType === 'ffmpeg_stream' 
              ? 'FFmpeg' 
              : serviceType === 'mediamtx_hub'
              ? 'MediaMTX'
              : serviceType === 'icecast_server' 
              ? 'Icecast' 
              : serviceType === 'kiosk_browser' 
              ? ((service.config?.kiosk_config?.engine_id || 'chromium') === 'firefox' ? 'Firefox Kiosk' : 'Chrome Kiosk')
              : serviceType === 'desktop'
              ? 'Desktop'
              : serviceType === 'pipewire_hub'
              ? 'PipeWire'
              : 'Service'}
          </span>
          <PermissionLevelBadge level={serviceLevel} />

          {/* Badges */}
          {!!(service.debug_mode || service.config?.debug_mode) && (
            <span 
              className="text-[9px] bg-amber-500/20 text-amber-400 border border-amber-500/30 px-2 py-0.5 rounded font-bold flex items-center gap-1"
              title="Debug mode active (-loglevel info)"
            >
              🐞 DEBUG
            </span>
          )}

          {service.pending_changes && (
            <span className="text-[9px] bg-brand-orange/20 text-brand-orange border border-brand-orange/30 px-2 py-0.5 rounded font-black animate-pulse">
              PENDING REBOOT
            </span>
          )}

          {service.auto_start && (
            <span className="text-[9px] bg-blue-500/20 text-blue-400 border border-blue-500/30 px-2 py-0.5 rounded font-bold flex items-center gap-1" title={`Auto-starts on boot (Order #${service.startup_order || 1}${service.startup_delay ? `, Delay ${service.startup_delay}s` : ''})`}>
              <LightningIcon size={10} /> BOOT (#{service.startup_order || 1}{service.startup_delay ? ` | ${service.startup_delay}s` : ''})
            </span>
          )}

          <ServiceNotificationMuteBadge service={service} />
          <ServiceHaBadge service={service} />

          {(() => {
            const sw = service.signal_watchdog || service.config?.signal_watchdog || {};
            const swMasterEnabled = sw.enabled !== false;
            const hasSilence = swMasterEnabled && Boolean(sw.silence_enabled);
            const hasBlack = swMasterEnabled && Boolean(sw.black_enabled);
            const hasFreeze = swMasterEnabled && Boolean(sw.freeze_enabled);
            const showWatchdog = Boolean(service.watchdog_enabled || hasSilence || hasBlack || hasFreeze);
            const activeModes = [
              service.watchdog_enabled ? 'Process' : null,
              hasSilence ? 'Silence' : null,
              hasBlack ? 'Black' : null,
              hasFreeze ? 'Freeze' : null,
            ].filter(Boolean);
            const hasBackup = swMasterEnabled && (hasSilence || hasBlack || hasFreeze) && sw.reaction_mode === 'activate_backup' && Boolean(sw.backup_service_id);
            return (
              <>
                {showWatchdog && (
                  <span
                    className={`text-[9px] px-2 py-0.5 rounded font-bold flex items-center gap-1 border ${
                      wdSummary.totalTrips > 0
                        ? 'bg-amber-500/20 text-amber-400 border-amber-500/30'
                        : 'bg-purple-500/20 text-purple-400 border-purple-500/30'
                    }`}
                    title={`Watchdog (${activeModes.join(' + ')})${wdSummary.totalTrips > 0 ? ` — ${t('watchdog.totalTrips', 'Trips')}: ${wdSummary.totalTrips}` : ''}`}
                  >
                    {service.watchdog_enabled && (
                      <span className="inline-flex items-center gap-0.5">
                        <ShieldIcon size={10} />
                        {wdSummary.process > 0 && <span className="font-mono">{wdSummary.process}</span>}
                      </span>
                    )}
                    {hasSilence && (
                      <span className="inline-flex items-center gap-0.5">
                        🔇{wdSummary.silence > 0 && <span className="font-mono">{wdSummary.silence}</span>}
                      </span>
                    )}
                    {hasBlack && (
                      <span className="inline-flex items-center gap-0.5">
                        ⬛{wdSummary.black > 0 && <span className="font-mono">{wdSummary.black}</span>}
                      </span>
                    )}
                    {hasFreeze && (
                      <span className="inline-flex items-center gap-0.5">
                        ❄️{wdSummary.freeze > 0 && <span className="font-mono">{wdSummary.freeze}</span>}
                      </span>
                    )}
                    <span>WATCHDOG</span>
                  </span>
                )}
                {wdSummary.isFlapping && (
                  <span className="text-[9px] bg-amber-500/20 text-amber-400 border border-amber-500/40 px-2 py-0.5 rounded font-black animate-pulse flex items-center gap-1">
                    🔄 {t('watchdog.flappingBadge', 'FLAPPING')}
                  </span>
                )}
                {hasBackup && (
                  <span
                    className="text-[9px] bg-amber-500/20 text-amber-400 border border-amber-500/30 px-2 py-0.5 rounded font-bold flex items-center gap-1 max-w-[140px]"
                    title={`${t('watchdog.backupService', 'Backup Service')}: ${backupServiceName || `#${sw.backup_service_id}`}`}
                  >
                    <span>🔁</span>
                    <span className="truncate">{backupServiceName || `#${sw.backup_service_id}`}</span>
                  </span>
                )}
              </>
            );
          })()}

          {service.dependencies && service.dependencies.length > 0 && service.dependencies.map((d: any, idx: number) => (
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

          {isRetrying && (
            <span className="text-[9px] bg-brand-orange/20 text-brand-orange border border-brand-orange/30 px-2 py-0.5 rounded font-black animate-pulse flex items-center gap-1">
              ⚠️ {t('services.retrying', 'RETRYING')} ({service.restart_count}{service.watchdog_retries !== undefined && service.watchdog_retries !== null ? `/${service.watchdog_retries === -1 ? '∞' : service.watchdog_retries}` : ''})
            </span>
          )}

          {service.status === 'error' && !isRetrying && (
            <span className="text-[9px] bg-red-500/20 text-red-400 border border-red-500/30 px-2 py-0.5 rounded font-bold flex items-center gap-1" title="Process exited with error / stopped abnormally">
              ⚠ ABNORMAL END
            </span>
          )}

          {effectiveSignalState?.state && effectiveSignalState.state !== 'normal' && (
            <span
              className="text-[9px] bg-red-500/20 text-red-400 border border-red-500/40 px-2 py-0.5 rounded font-black animate-pulse flex items-center gap-1"
              title={`Signal Watchdog: ${effectiveSignalState.state} (${(effectiveSignalState.tripped_sensors || []).join(', ')})`}
            >
              🚨 {t('watchdog.signalAlarmBadge', 'SIGNAL ALARM')}
              {(effectiveSignalState.tripped_sensors?.length ?? 0) > 0
                ? `: ${(effectiveSignalState.tripped_sensors || []).map((s: string) => s.toUpperCase()).join('+')}`
                : ''}
            </span>
          )}

          {isAutoFallback && (
            <span
              className="text-[9px] bg-amber-500/15 text-amber-500 border border-amber-500/30 px-2 py-0.5 rounded font-black flex items-center gap-1"
              title={t('watchdog.fallbackAutoTooltip', 'Automatic ZMQ failover active due to primary signal alarm')}
            >
              ⇄ {t('watchdog.fallbackAutoBadge', 'FALLBACK (AUTO)')}
            </span>
          )}

          {isManualFallback && (
            <span
              className="text-[9px] bg-cyan-500/15 text-cyan-500 border border-cyan-500/30 px-2 py-0.5 rounded font-bold flex items-center gap-1"
              title={t('watchdog.fallbackManualTooltip', 'Manual fallback override active — auto-recovery to primary is paused until returned manually')}
            >
              ⇄ {t('watchdog.fallbackManualBadge', 'FALLBACK (MANUAL)')}
            </span>
          )}
        </div>

        {/* I/O Description Details */}
        <div className="text-xs text-[var(--text-secondary)] space-y-0.5 font-mono truncate">
          {serviceType === 'desktop' ? (
            <p className="truncate">
              Display: <code className="text-[var(--text-primary)]">:{service.config?.desktop_config?.display_num ?? 99}</code> • Resolution: <code className="text-[var(--text-primary)]">{service.config?.desktop_config?.resolution ?? '1920x1080'}</code> • VNC: <code className="text-[var(--text-primary)]">:{service.config?.desktop_config?.vnc_port ?? 5999}</code>
            </p>
          ) : serviceType === 'kiosk_browser' ? (
            <p className="truncate">
              URL: <code className="text-[var(--text-primary)]">{service.config?.kiosk_config?.target_source || 'about:blank'}</code> • Desktop: <code className="text-cyan-400">#{service.config?.kiosk_config?.desktop_service_id || '?'}</code> • Engine: <code className="text-amber-400 capitalize">{service.config?.kiosk_config?.engine_id || 'chromium'}</code>
            </p>
          ) : (
            <>
              {inputCfg && (() => {
                const inLabel = formatInputDesc(inputCfg, ioDisplayCtx);
                const dimmed = zmqFallbackActive && activeInputSlot === 'fallback';
                return (
                  <p className={`truncate ${dimmed ? 'opacity-55' : ''}`} title={inLabel}>
                    In: <code className="text-[var(--text-primary)]">{inLabel}</code>
                  </p>
                );
              })()}
              {zmqFallbackActive && fallbackCfg && (() => {
                const fbLabel = formatInputDesc(fallbackCfg, ioDisplayCtx);
                const onFb = activeInputSlot === 'fallback';
                return (
                  <p className={`truncate ${onFb ? 'font-semibold' : 'opacity-75'}`} title={fbLabel}>
                    Fb:{' '}
                    <code className={isManualFallback ? 'text-cyan-500' : isAutoFallback ? 'text-amber-500' : 'text-[var(--text-primary)]'}>
                      {fbLabel}
                    </code>
                  </p>
                );
              })()}
              {outputCfg && (() => {
                const outLabel = formatOutputDesc(outputCfg, ioDisplayCtx);
                return (
                  <p className="truncate" title={outLabel}>
                    Out: <code className="text-[var(--text-primary)]">{outLabel}</code>
                  </p>
                );
              })()}
            </>
          )}
        </div>

        {/* Compact Telemetry Strip */}
        <div className="flex gap-x-3 gap-y-1 mt-0.5 text-xs text-[var(--text-secondary)] flex-wrap items-center font-mono tabular-nums">
          {isRunning && (
            <>
              <MicroSparkline
                data={sparkline}
                label="CPU"
                hasOutlier={hasRrdOutlier}
                isExpanded={isRrdExpanded}
                onToggle={() => setIsRrdExpanded((prev) => !prev)}
              />
              <span className="opacity-20">|</span>
            </>
          )}
          <span>PID: <strong className={isRunning && pid ? "text-[var(--text-primary)] font-bold" : "text-zinc-500 font-normal"}>{isRunning && pid ? pid : t('common.offline', 'OFFLINE')}</strong></span>
          <span className="opacity-20">|</span>
          <span>Uptime: <strong className="text-[var(--text-primary)]">{formatUptime(service.last_start, isRunning)}</strong></span>
          <span className="opacity-20">|</span>
          <span>CPU: <strong className={isRunning && cpu > 80 ? 'text-red-400 font-bold' : 'text-[var(--text-primary)]'}>{isRunning ? `${cpu}%` : '-'}</strong></span>
          <span className="opacity-20">|</span>
          <span>RAM: <strong className="text-[var(--text-primary)]">{isRunning ? `${ram} MB` : '-'}</strong></span>
          {isFfmpegStream && hasVideo(service) && fps && fps !== '0' && (
            <>
              <span className="opacity-20">|</span>
              <span>FPS: <strong className="text-[var(--text-primary)]">{fps}</strong></span>
            </>
          )}
          {bitrate && bitrate !== 'N/A' && bitrate !== '0 kb/s' && bitrate !== '0.0kbits/s' && (
            <>
              <span className="opacity-20">|</span>
              <span>Bitrate: <strong className="text-brand-lime font-bold">{bitrate}</strong></span>
            </>
          )}
          {speed && speed !== '0x' && (
            <>
              <span className="opacity-20">|</span>
              <span>Speed: <strong className="text-[var(--text-primary)]">{speed}</strong></span>
            </>
          )}
        </div>
      </div>

      {/* Right Iconic Action Button Bar */}
      <div className="flex items-center gap-1.5 mt-3 lg:mt-0 flex-shrink-0" onClick={e => e.stopPropagation()}>
        {/* Edit Button */}
        {canManage && (
          <button
            disabled={isPending}
            onClick={() => onEditProcess(service)}
            className="w-9 h-9 rounded-xl bg-white/5 hover:bg-white/10 flex items-center justify-center border border-white/10 transition-all hover:scale-105 disabled:opacity-50"
            title={t('common.edit', 'Edit Service Settings')}
          >
            <PencilIcon size={16} />
          </button>
        )}

        {/* Clone Service Button */}
        {canAdmin && onCloneProcess && (
          <button
            disabled={isPending}
            onClick={() => onCloneProcess(service)}
            className="w-9 h-9 rounded-xl bg-white/5 hover:bg-white/10 flex items-center justify-center border border-white/10 transition-all hover:scale-105 disabled:opacity-50"
            title={t('services.cloneService', 'Clone Service')}
          >
            <ClipboardIcon size={16} />
          </button>
        )}

        {/* Clone as Task Button (Conditional for FFmpeg Streams Only) */}
        {canAdmin && isFfmpegStream && onCloneAsTask && (
          <button
            disabled={isPending}
            onClick={() => onCloneAsTask(service)}
            className="w-9 h-9 rounded-xl bg-white/5 hover:bg-white/10 flex items-center justify-center border border-white/10 transition-all hover:scale-105 text-brand-lime disabled:opacity-50"
            title={t('services.cloneAsTask', 'Copy as Task')}
          >
            <CalendarIcon size={16} />
          </button>
        )}

        {/* Export Button */}
        {canAdmin && onExportProcess && (
          <button
            disabled={isPending}
            onClick={() => onExportProcess(service)}
            className="w-9 h-9 rounded-xl bg-white/5 hover:bg-white/10 flex items-center justify-center border border-white/10 transition-all hover:scale-105 disabled:opacity-50"
            title={t('services.exportService', 'Export Service')}
          >
            <ExportIcon size={16} />
          </button>
        )}

        <ServiceNotificationMuteButton service={service} canOperate={canOperate} API={API} />

        {/* Restart Button (only when running) */}
        {canOperate && isRunning && (
          <button
            disabled={isPending}
            onClick={() => onRestartService(service.id, service.name)}
            className={`w-9 h-9 rounded-xl flex items-center justify-center transition-all hover:scale-105 disabled:opacity-50 ${
              actionPending === 'restarting'
                ? "bg-blue-500/20 border border-blue-500 text-blue-400"
                : service.pending_changes
                ? "bg-brand-orange/20 hover:bg-brand-orange/30 border border-brand-orange text-brand-orange animate-pulse"
                : "bg-blue-500/10 hover:bg-blue-500/20 border border-blue-500/20 text-blue-400"
            }`}
            title={
              isHaControlled
                ? t('ha.actions.haRestartTooltip', 'HA Rolling Restart (standby verified first, then ACTIVE node restarted)')
                : t('common.restart', 'Restart Service')
            }
          >
            <RefreshIcon size={16} className={actionPending === 'restarting' ? 'animate-spin' : ''} />
          </button>
        )}

        {/* Action Controls: Unified HA Shield vs Retrying vs Running (Stop) vs Inactive (Start) */}
        {canOperate && (isHaControlled ? (
          <ServiceHaArmButton
            service={service}
            canOperate={canOperate}
            API={API}
            onHaArmService={onHaArmService}
            variant="icon"
          />
        ) : isRetrying ? (
          <>
            {/* Retry Now / Force Start */}
            <button
              disabled={actionPending === 'starting' || actionPending === 'stopping'}
              onClick={() => onStartService(service.id)}
              className="w-9 h-9 rounded-xl bg-brand-lime/10 hover:bg-brand-lime/20 flex items-center justify-center border border-brand-lime/20 text-brand-lime transition-all hover:scale-105 disabled:opacity-50"
              title={t('common.retryNow', 'Reintentar ahora')}
            >
              {actionPending === 'starting' ? (
                <RefreshIcon size={16} className="animate-spin text-brand-lime" />
              ) : (
                <PlayIcon size={16} />
              )}
            </button>
            {/* Deactivate Service / Cancel Retries */}
            <button
              disabled={actionPending === 'stopping'}
              onClick={() => onStopService(service.id, service.name)}
              className="w-9 h-9 rounded-xl bg-red-500/10 hover:bg-red-500/20 flex items-center justify-center border border-red-500/20 text-red-400 transition-all hover:scale-105 disabled:opacity-50"
              title={t('common.deactivate', 'Desactivar servicio')}
            >
              {actionPending === 'stopping' ? (
                <RefreshIcon size={16} className="animate-spin text-brand-orange" />
              ) : (
                <PowerIcon size={16} />
              )}
            </button>
          </>
        ) : isRunning ? (
          <button
            disabled={actionPending === 'stopping'}
            onClick={() => onStopService(service.id, service.name)}
            className="w-9 h-9 rounded-xl bg-red-500/10 hover:bg-red-500/20 flex items-center justify-center border border-red-500/20 text-red-400 transition-all hover:scale-105 disabled:opacity-50"
            title={t('common.stop', 'Stop Service')}
          >
            {actionPending === 'stopping' ? (
              <RefreshIcon size={16} className="animate-spin text-brand-orange" />
            ) : (
              <StopIcon size={16} />
            )}
          </button>
        ) : (
          <button
            disabled={actionPending === 'starting' || actionPending === 'stopping'}
            onClick={() => onStartService(service.id)}
            className="w-9 h-9 rounded-xl bg-brand-lime/10 hover:bg-brand-lime/20 flex items-center justify-center border border-brand-lime/20 text-brand-lime transition-all hover:scale-105 disabled:opacity-50"
            title={t('common.start', 'Start Service')}
          >
            {actionPending === 'starting' ? (
              <RefreshIcon size={16} className="animate-spin text-brand-lime" />
            ) : (
              <PlayIcon size={16} />
            )}
          </button>
        ))}

        {/* Delete Button */}
        {canAdmin && (
          <button
            disabled={isRunning || isRetrying || isPending}
            onClick={() => onDeleteProcess(service)}
            className="w-9 h-9 rounded-xl bg-red-500/5 hover:bg-red-500/20 flex items-center justify-center border border-red-500/20 text-red-400 transition-all hover:scale-105 disabled:opacity-30 disabled:pointer-events-none"
            title={t('common.delete', 'Delete Service')}
          >
            <TrashIcon size={16} />
          </button>
        )}
      </div>
      </div>

      {/* Expandable Volatile RRD Metrics Drawer */}
      <div onClick={(e) => e.stopPropagation()}>
        <ServiceRRDDrawer
          serviceId={service.id}
          isOpen={isRrdExpanded}
          hasVideo={isVideo}
          hasBitrate={hasBitrate}
          hasFps={hasFps}
          serviceType={service.service_type || 'ffmpeg_stream'}
          initialMetric="cpu"
          onClose={() => setIsRrdExpanded(false)}
        />
      </div>
    </div>
  );
};
