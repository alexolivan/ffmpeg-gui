import React, { useState, useEffect, useCallback, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import InputSourcePanel from './source/InputSourcePanel';
import type { InputSourceConfig } from './source/InputSourcePanel';
import VideoCodecPanel from './codec/VideoCodecPanel';
import AudioCodecPanel from './codec/AudioCodecPanel';
import { getDefaultParams, VIDEO_CODECS, AUDIO_CODECS, getAvailableVideoCodecs, getAvailableAudioCodecs, isRawHardwareAudioSource, isRawHardwareVideoSource, isPcmPassthroughViable } from './codec/codecRegistry';
import type { SystemCapabilities } from './codec/codecRegistry';
import type { BroadcastStandard } from '../utils/broadcastStandard';
import DestinationPanel from './destination/DestinationPanel';
import type { OutputConfig } from './destination/DestinationPanel';
import { ResourcePipelineDiagram } from './codec/ResourcePipelineDiagram';

import FiltersFormSection from './form/FiltersFormSection';
import SchedulingFormSection from './form/SchedulingFormSection';
import LifecycleFormSection from './form/LifecycleFormSection';
import { ServiceHaSection } from './forms/ServiceHaSection';
import { WatchdogFormSection, DEFAULT_SIGNAL_WATCHDOG, type SignalWatchdogConfig } from './form/WatchdogFormSection';
import AdvancedFlagsFormSection from './form/AdvancedFlagsFormSection';
import PreviewCmdModal from './modals/PreviewCmdModal';
import { SourceIcon, GearIcon, KnobsIcon, DestinationIcon, ShieldIcon, ToolsIcon } from './Icons';
import { AliasField } from './common/AliasField';
import { SearchableSelect } from './common/SearchableSelect';
import { findNextAvailableOutputPort, findOutputPortCollision } from '../utils/outputPortCollision';
import { localDatetimeInputToUtcIso, utcIsoToLocalDatetimeInput } from '../utils/dateTimeFormat';
import {
  resolveCompatibleAudioCodecForFileContainer,
  resolveEffectiveFileContainer,
} from '../utils/codecRecipeEvaluator';
import { isValidWallclockSegmentDuration } from '../utils/mediaHelpers';
import {
  evaluateZmqFallbackEligibility,
  getAllowedFallbackTypes,
  getAllowedFallbackSecondaryAudioTypes,
  isSignalWatchdogEnabled,
  isZmqFallbackActive,
} from '../utils/zmqFallback';

const VIDEO_ALLOWED_TYPES = ['file', 'desktop', 'srt', 'ndi', 'udp', 'rtp', 'decklink', 'v4l2', 'lavfi_video', 'rtmp', 'hls'];
const AUDIO_ALLOWED_TYPES = ['file', 'srt', 'ndi', 'udp', 'rtp', 'decklink', 'alsa', 'lavfi_audio', 'http_audio', 'rtmp', 'hls', 'pipewire'];

interface ProcessConfig {
  name: string;
  alias: string;
  ffmpeg_build_id: number | null;
  has_video: boolean;
  has_audio: boolean;
  use_secondary_input: boolean;

  input1: InputSourceConfig;
  input2: InputSourceConfig;
  fallback_input?: {
    use_secondary_input: boolean;
    input1: InputSourceConfig;
    input2?: InputSourceConfig;
  } | null;

  video_codec_id: string;
  video_codec_params: Record<string, string | number | boolean>;
  audio_codec_id: string;
  audio_codec_params: Record<string, string | number | boolean>;

  filters: {
    scale: string;
    deinterlace: boolean;
    framerate: string;
    advanced: {
      realtime: boolean | null;
      stream_loop: number | null;
      threads: number;
      hwaccel: string;
      hwaccel_output_format: string;
      probesize: string;
      thread_queue_size: number;
      enable_preview?: boolean | null;
      flush_packets?: boolean | null;
    };
    highpass?: string;
    lowpass?: string;
    equalizer?: {
      enabled?: boolean;
      bands?: Record<string, number>;
    };
    compressor?: {
      enabled?: boolean;
      attack?: number;
      release?: number;
      gate?: number;
      gate_ratio?: number;
      threshold?: number;
      ratio?: number;
      gain?: number;
    };
    limiter?: {
      enabled?: boolean;
      ceiling?: number;
      release?: number;
    };
    volume?: string;
    aresample?: {
      enabled?: boolean;
      mode?: 'basic' | 'advanced';
      osr?: string;
      min_comp?: number;
      min_hard_comp?: number;
      first_pts?: number | null;
    };
    overlays?: any[];
  };

  output: OutputConfig;

  auto_start: boolean;
  startup_order: number;
  startup_delay: number;
  watchdog_enabled: boolean;
  watchdog_retries: number;
  watchdog_circuit_breaker?: boolean;
  watchdog_min_speed: number | null;
  watchdog_min_speed_duration: number;
  watchdog_max_memory_mb: number | null;
  watchdog_max_memory_duration: number;
  signal_watchdog?: SignalWatchdogConfig;
  allow_auto_start_deps?: boolean;
  allow_auto_stop_deps?: boolean;
  ha_enabled?: boolean;
  ha_trigger_key?: string | null;
  ha_policy?: 'master_only' | 'always_on';
  ha_critical_for_health?: boolean;

  schedule_type: string;
  schedule_cron: string;
  schedule_datetime: string;
  duration_type: string;
  duration_seconds: number;
  duration_end_time: string;
  retry_max: number;
  retry_delay: number;
  network_timeout: number | null;
  debug_mode: boolean;
  log_storage_id: number | null;
  is_active?: boolean;
}

interface ProcessConfigFormProps {
  onCancel: () => void;
  onSubmit: (config: any) => void;
  onSaveAs?: (config: any) => void;
  initialConfig?: any;
  isTask?: boolean;
  canChangeStreamMode?: boolean;
  validationErrors?: Record<string, string>;
  broadcastStandard?: BroadcastStandard;
  defaultDecklinkFormat?: string;
}

const EMPTY_ARRAY: any[] = [];

const ProcessConfigForm: React.FC<ProcessConfigFormProps> = ({
  onCancel,
  onSubmit,
  onSaveAs,
  initialConfig,
  isTask = false,
  canChangeStreamMode = true,
  validationErrors: propsValidationErrors,
  broadcastStandard = '50hz',
  defaultDecklinkFormat = '',
}) => {
  const { t } = useTranslation();
  const [availableBuilds, setAvailableBuilds] = useState<any[]>([]);
  const [selectedBuildOptions, setSelectedBuildOptions] = useState<Record<string, boolean> | undefined>();
  const [activeSection, setActiveSection] = useState<string>('system');
  const [previewCmd, setPreviewCmd] = useState<string | null>(null);
  const [isPreviewing, setIsPreviewing] = useState(false);
  const [systemCapabilities, setSystemCapabilities] = useState<SystemCapabilities | undefined>();
  const [existingConfigs, setExistingConfigs] = useState<any[]>([]);
  const [storages, setStorages] = useState<any[]>([]);

  useEffect(() => {
    fetch('/settings/storages')
      .then(r => r.ok ? r.json() : [])
      .then(data => setStorages(data))
      .catch(() => {});

    Promise.all([
      fetch('/processes')
        .then(r => r.ok ? r.json() : [])
        .then(data => data.map((x: any) => ({ ...x, is_task: false }))),
      fetch('/tasks')
        .then(r => r.ok ? r.json() : [])
        .then(data => data.map((x: any) => ({ ...x, is_task: true })))
    ]).then(([procs, tsks]) => {
      setExistingConfigs([...procs, ...tsks]);
    }).catch(() => {});
  }, []);

  const getNextAvailablePort = (basePort: number): string => {
    return findNextAvailableOutputPort(basePort, existingConfigs, { initialConfig, isTask });
  };

  const checkFilePathCollision = (pathStr: string): any | null => {
    const cleanPath = (pathStr || '').trim().replace(/\/+$/, '');
    if (!cleanPath) return null;

    for (const item of existingConfigs) {
      if (initialConfig) {
        const isSelfTask = !!isTask === !!item.is_task;
        if (isSelfTask) {
          if (initialConfig.id !== undefined && initialConfig.id !== null && item.id === initialConfig.id) continue;
          if (initialConfig.name && item.name === initialConfig.name) continue;
        }
      }
      const out = item.output_config;
      if (out) {
        let itemPath = '';
        if (out.type === 'file') {
          itemPath = (out.path || '').trim();
        } else if (out.type === 'hls' && out.hls_method === 'local') {
          const hName = out.hls_stream_name || 'stream';
          const p = (out.path || '').trim().replace(/\/+$/, '');
          itemPath = p ? `${p}/${hName}.m3u8` : `${hName}.m3u8`;
        }

        if (itemPath && itemPath.replace(/\/+$/, '') === cleanPath) {
          return item;
        }
      }
    }
    return null;
  };

  const validateConfig = (): boolean => {
    const errors: Record<string, string> = {};
    const warnings: Record<string, string> = {};

    // 1. General name is required
    if (!config.name.trim()) {
      errors.name = 'General name is required';
    }

    // 1b. LCD Alias is required (max 12 chars)
    if (!config.alias || !config.alias.trim()) {
      errors.alias = t('forge.aliasRequired', 'El alias para LCD es obligatorio (máx. 12 caracteres)');
    } else if (config.alias.trim().length > 12) {
      errors.alias = t('common.aliasTooLong', 'Alias cannot exceed 12 characters');
    } else if (!/^[a-zA-Z0-9\s-_]+$/.test(config.alias.trim())) {
      errors.alias = t('common.aliasInvalidChars', 'Only letters, numbers, spaces, hyphens (-), and underscores (_) allowed');
    }

    // 2. Output validations based on type
    const out = config.output;
    if (out.type === 'udp' || out.type === 'rtp' || out.type === 'srt') {
      if (!(out.host || '').trim()) {
        errors.host = 'Host is required';
      }
      const portVal = (out.port || '').trim();
      if (!portVal) {
        errors.port = 'Port is required';
      } else {
        const portNum = Number(portVal);
        if (isNaN(portNum) || !Number.isInteger(portNum) || portNum < 1 || portNum > 65535) {
          errors.port = 'Port must be an integer between 1 and 65535';
        } else {
          const collision = findOutputPortCollision(out, existingConfigs, { initialConfig, isTask });
          if (collision) {
            errors.port = `Port collision: port ${portVal} is already in use by active configuration "${collision.name}"`;
          }
        }
      }
    } else if (out.type === 'rtmp' || out.type === 'whip') {
      if (!(out.url || '').trim()) {
        errors.url = 'Stream URL is required';
      }
    } else if (out.type === 'hls') {
      const isLocal = !out.hls_method || out.hls_method === 'local';
      const hasStorage = Boolean(out.storage_id);
      const hPath = (out.path || '').trim();
      const hName = (out.hls_stream_name || '').trim();

      if (isLocal && hasStorage) {
        if (!(out.relative_path || '').trim()) {
          errors.relative_path = 'Relative output subfolder is required';
        }
      } else {
        if (!hPath) {
          errors.path = isLocal ? 'HLS directory path is required' : 'HLS ingest URL is required';
        }
      }

      if (!hName) {
        errors.hls_stream_name = 'Stream Name is required';
      }

      if (hName && isLocal) {
        let finalHlsPlaylist = '';
        if (hasStorage) {
          const rel = (out.relative_path || '').trim().replace(/\/+$/, '');
          finalHlsPlaylist = rel ? `${rel}/${hName}.m3u8` : `${hName}.m3u8`;
        } else if (hPath) {
          const cleanHlsPath = hPath.replace(/\/+$/, '');
          finalHlsPlaylist = cleanHlsPath ? `${cleanHlsPath}/${hName}.m3u8` : `${hName}.m3u8`;
        }
        if (finalHlsPlaylist) {
          const collision = checkFilePathCollision(finalHlsPlaylist);
          if (collision) {
            warnings.path = `HLS playlist path collision: already in use by active configuration "${collision.name}"`;
          }
        }
      }
    } else if (out.type === 'icecast') {
      if (!(out.host || '').trim()) {
        errors.host = 'Icecast server host/URL is required';
      }
      if (!(out.icecast_mount || '').trim()) {
        errors.icecast_mount = 'Icecast mountpoint is required';
      }
    } else if (out.type === 'file') {
      if (!isTask && out.align_to_clock) {
        const segDur = Number(out.segment_duration_seconds ?? 1800);
        if (!isValidWallclockSegmentDuration(segDur)) {
          errors.segment_duration_seconds = t(
            'destinations.wallclockDurationError',
            'Wallclock alignment requires a segment duration that evenly divides 1 hour (60s–3600s, e.g. 5m, 10m, 15m, 20m, 30m, 60m).'
          );
        }
      }
      const isManagedOut =
        out.media_source_mode === 'managed' ||
        (out.media_source_mode !== 'manual' && Boolean(out.media_folder_id));
      if (isManagedOut) {
        if (!out.media_folder_id) {
          errors.media_folder_id = t('destinations.mediaFolderRequired', 'Target media folder is required');
        }
        if (out.filename_prefix !== undefined && !String(out.filename_prefix).trim()) {
          errors.filename_prefix = t('destinations.filenamePrefixRequired', 'Filename prefix is required');
        }
      } else {
        const hasStorage = Boolean(out.storage_id);
        const fPath = (out.path || '').trim();
        if (hasStorage) {
          if (!(out.relative_path || '').trim()) {
            errors.relative_path = 'Relative file path is required';
          }
        } else {
          if (!fPath) {
            errors.path = 'Output file path is required';
          } else {
            const collision = checkFilePathCollision(fPath);
            if (collision) {
              warnings.path = `Output file path collision: already in use by active configuration "${collision.name}"`;
            }
          }
        }
      }
    } else if (out.type === 'ndi') {
      if (!(out.path || '').trim()) {
        errors.path = 'NDI name/path is required';
      }
    } else if (out.type === 'decklink') {
      if (!(out.device || '').trim()) {
        errors.device = 'DeckLink device is required';
      }
    } else if (out.type === 'alsa') {
      if (!(out.device || '').trim()) {
        errors.device = 'ALSA device is required';
      }
    } else if (out.type === 'pipewire') {
      if (!out.provider_service_id && !out.pipewire_service_id) {
        errors.provider_service_id = 'PipeWire Hub Service is required';
      }
    }

    if (config.input1.type === 'pipewire') {
      if (!config.input1.provider_service_id && !config.input1.pipewire_service_id) {
        errors.input1 = 'PipeWire Hub Service is required';
      }
    }
    if (config.use_secondary_input && config.input2.type === 'pipewire') {
      if (!config.input2.provider_service_id && !config.input2.pipewire_service_id) {
        errors.input2 = 'PipeWire Hub Service is required';
      }
    }

    if (config.schedule_type === 'one_shot' && !localDatetimeInputToUtcIso(config.schedule_datetime)) {
      errors.schedule_datetime = t('tasks.invalidScheduleDateTime', 'Enter a valid target date (year 2024–2099) and 24-hour time.');
    }
    if (config.schedule_type && config.schedule_type !== 'manual' && config.duration_type === 'end_time' && !localDatetimeInputToUtcIso(config.duration_end_time)) {
      errors.duration_end_time = t('tasks.invalidScheduleDateTime', 'Enter a valid target date (year 2024–2099) and 24-hour time.');
    }

    if (!isTask && isSignalWatchdogEnabled(config.signal_watchdog) && config.signal_watchdog?.reaction_mode === 'switch_to_fallback') {
      if (!zmqEligibility.eligible) {
        errors.fallback = zmqEligibility.reason || t('watchdog.fallbackIneligible', 'Seamless ZMQ fallback is not compatible with the current configuration.');
      } else if (!config.fallback_input?.input1?.type) {
        errors.fallback = t('watchdog.fallbackRequired', 'Please configure a fallback input source.');
      } else if (config.fallback_input.input1.type === 'file' && !String(config.fallback_input.input1.path || '').trim()) {
        errors.fallback = t('watchdog.fallbackFilePathRequired', 'Fallback file path is required.');
      } else if (config.fallback_input.use_secondary_input && config.fallback_input.input2?.type === 'file' && !String(config.fallback_input.input2.path || '').trim()) {
        errors.fallback2 = t('watchdog.fallbackFilePathRequired', 'Fallback file path is required.');
      } else if (zmqEligibility.silentStatus === 'blocked_by_silence') {
        errors.fallback = t('watchdog.fallbackBlockedBySilence', 'Cannot save a silent fallback while the Silence Detection sensor is enabled.');
      } else if (zmqEligibility.selfCollision) {
        errors.fallback = t('watchdog.fallbackSelfCollision', 'Fallback cannot reuse the same physical input device as the primary source ({{device}}).', {
          device: zmqEligibility.selfCollision,
        });
      }
    }

    setLocalValidationErrors(errors);
    setLocalValidationWarnings(warnings);
    return Object.keys(errors).length === 0;
  };

  const defaultVideoCodec = VIDEO_CODECS[0];
  const defaultAudioCodec = AUDIO_CODECS[0];

  const getInitialState = (): ProcessConfig => {
    if (initialConfig) {
      const inputCfg = initialConfig.input_config || {};
      const fbCfg = initialConfig.fallback_input ?? initialConfig.config?.fallback_input ?? null;
      const codecCfg = initialConfig.codec_config || {};
      const filterCfg = initialConfig.filter_config || {};
      const outputCfg = initialConfig.output_config || {};

      const vCodecDef = VIDEO_CODECS.find(c => c.id === (codecCfg.vcodec || defaultVideoCodec.id)) || defaultVideoCodec;
      const aCodecDef = AUDIO_CODECS.find(c => c.id === (codecCfg.acodec || defaultAudioCodec.id)) || defaultAudioCodec;

      return {
        name: initialConfig.name || '',
        alias: initialConfig.alias || '',
        ffmpeg_build_id: initialConfig.ffmpeg_build_id ?? null,
        has_video: inputCfg.has_video !== false,
        has_audio: inputCfg.has_audio !== false,
        use_secondary_input: !!inputCfg.use_secondary_input,
        input1: inputCfg.input1 || { type: 'srt', host: '', port: getNextAvailablePort(9000), mode: 'listener' },
        input2: inputCfg.input2 || { type: 'file', path: '' },
        fallback_input: fbCfg && fbCfg.input1 ? {
          use_secondary_input: !!fbCfg.use_secondary_input,
          input1: fbCfg.input1,
          input2: fbCfg.input2 || { type: 'pipewire' },
        } : {
          use_secondary_input: false,
          input1: { type: 'file', path: '' },
          input2: { type: 'pipewire' },
        },
        video_codec_id: vCodecDef.id,
        video_codec_params: { ...getDefaultParams(vCodecDef), ...(codecCfg.video_params || {}) },
        audio_codec_id: aCodecDef.id,
        audio_codec_params: { ...getDefaultParams(aCodecDef), ...(codecCfg.audio_params || {}) },
        filters: {
          scale: filterCfg.scale || '',
          deinterlace: !!filterCfg.deinterlace,
          framerate: filterCfg.framerate || '',
          advanced: {
            realtime: (filterCfg.advanced?.realtime !== undefined) ? filterCfg.advanced.realtime : null,
            stream_loop: filterCfg.advanced?.stream_loop ?? null,
            threads: filterCfg.advanced?.threads ?? 0,
            hwaccel: filterCfg.advanced?.hwaccel ?? 'none',
            hwaccel_output_format: filterCfg.advanced?.hwaccel_output_format ?? '',
            probesize: filterCfg.advanced?.probesize ?? '',
            thread_queue_size: filterCfg.advanced?.thread_queue_size ?? 0,
            enable_preview: filterCfg.advanced?.enable_preview ?? null,
            flush_packets: filterCfg.advanced?.flush_packets ?? null,
          },
          highpass: filterCfg.highpass || '',
          lowpass: filterCfg.lowpass || '',
          equalizer: filterCfg.equalizer ? {
            enabled: !!filterCfg.equalizer.enabled,
            bands: {
              '31.5': filterCfg.equalizer.bands?.['31.5'] ?? 0,
              '63': filterCfg.equalizer.bands?.['63'] ?? 0,
              '125': filterCfg.equalizer.bands?.['125'] ?? 0,
              '250': filterCfg.equalizer.bands?.['250'] ?? 0,
              '500': filterCfg.equalizer.bands?.['500'] ?? 0,
              '1000': filterCfg.equalizer.bands?.['1000'] ?? 0,
              '2000': filterCfg.equalizer.bands?.['2000'] ?? 0,
              '4000': filterCfg.equalizer.bands?.['4000'] ?? 0,
              '8000': filterCfg.equalizer.bands?.['8000'] ?? 0,
              '16000': filterCfg.equalizer.bands?.['16000'] ?? 0,
            }
          } : {
            enabled: false,
            bands: { '31.5': 0, '63': 0, '125': 0, '250': 0, '500': 0, '1000': 0, '2000': 0, '4000': 0, '8000': 0, '16000': 0 }
          },
          compressor: typeof filterCfg.compressor === 'object' ? {
            enabled: !!filterCfg.compressor.enabled,
            attack: filterCfg.compressor.attack ?? 0.3,
            release: filterCfg.compressor.release ?? 0.3,
            gate: filterCfg.compressor.gate ?? -60,
            gate_ratio: filterCfg.compressor.gate_ratio ?? 4,
            threshold: filterCfg.compressor.threshold ?? -30,
            ratio: filterCfg.compressor.ratio ?? 4,
            gain: filterCfg.compressor.gain ?? 0,
          } : {
            enabled: !!filterCfg.compressor,
            attack: 0.3,
            release: 0.3,
            gate: -60,
            gate_ratio: 4,
            threshold: -30,
            ratio: 4,
            gain: 0,
          },
          limiter: filterCfg.limiter ? {
            enabled: !!filterCfg.limiter.enabled,
            ceiling: filterCfg.limiter.ceiling ?? -0.1,
            release: filterCfg.limiter.release ?? 50,
          } : {
            enabled: false,
            ceiling: -0.1,
            release: 50,
          },
          volume: filterCfg.volume || '',
          aresample: typeof filterCfg.aresample === 'object' ? {
            enabled: !!filterCfg.aresample.enabled,
            mode: filterCfg.aresample.mode || 'basic',
            osr: filterCfg.aresample.osr || '',
            min_comp: filterCfg.aresample.min_comp ?? 0.01,
            min_hard_comp: filterCfg.aresample.min_hard_comp ?? 0.1,
            first_pts: filterCfg.aresample.first_pts ?? null,
          } : {
            enabled: !!filterCfg.aresample,
            mode: 'basic',
            osr: '',
            min_comp: 0.01,
            min_hard_comp: 0.1,
            first_pts: null,
          },
          overlays: filterCfg.overlays || [],
        },
        output: Object.keys(outputCfg).length > 0 ? outputCfg : { type: 'udp', host: '239.0.0.1', port: getNextAvailablePort(1234) },
        auto_start: !!initialConfig.auto_start,
        startup_order: initialConfig.startup_order ?? 1,
        startup_delay: initialConfig.startup_delay ?? 0,
        ha_enabled: Boolean(initialConfig.ha_enabled),
        ha_trigger_key: initialConfig.ha_trigger_key || '',
        ha_policy: initialConfig.ha_policy === 'always_on' ? 'always_on' : 'master_only',
        ha_critical_for_health: Boolean(initialConfig.ha_critical_for_health),
        watchdog_enabled: !!initialConfig.watchdog_enabled,
        watchdog_retries: initialConfig.watchdog_retries ?? 5,
        watchdog_circuit_breaker: initialConfig.watchdog_circuit_breaker !== undefined ? !!initialConfig.watchdog_circuit_breaker : true,
        watchdog_min_speed: initialConfig.watchdog_min_speed !== undefined ? initialConfig.watchdog_min_speed : null,
        watchdog_min_speed_duration: initialConfig.watchdog_min_speed_duration ?? 30,
        watchdog_max_memory_mb: initialConfig.watchdog_max_memory_mb !== undefined ? initialConfig.watchdog_max_memory_mb : null,
        watchdog_max_memory_duration: initialConfig.watchdog_max_memory_duration ?? 30,
        signal_watchdog: {
          ...DEFAULT_SIGNAL_WATCHDOG,
          ...(initialConfig.signal_watchdog || initialConfig.config?.signal_watchdog || {}),
        },
        schedule_type: initialConfig.schedule_type || 'manual',
        schedule_cron: initialConfig.schedule_cron || '*/30 * * * *',
        schedule_datetime: utcIsoToLocalDatetimeInput(initialConfig.schedule_datetime),
        duration_type: initialConfig.duration_type || 'input_dependent',
        duration_seconds: initialConfig.duration_seconds ?? 60,
        duration_end_time: utcIsoToLocalDatetimeInput(initialConfig.duration_end_time),
        retry_max: initialConfig.retry_policy?.max_retries ?? 3,
        retry_delay: initialConfig.retry_policy?.retry_delay ?? 10,
        network_timeout: initialConfig.network_timeout ?? 15,
        debug_mode: !!initialConfig.debug_mode,
        log_storage_id: initialConfig.log_storage_id ?? null,
        allow_auto_start_deps: initialConfig.allow_auto_start_deps !== undefined ? !!initialConfig.allow_auto_start_deps : true,
        allow_auto_stop_deps: initialConfig.allow_auto_stop_deps !== undefined ? !!initialConfig.allow_auto_stop_deps : true,
        is_active: initialConfig.is_active !== undefined ? initialConfig.is_active : true,
      };
    }
    return {
      name: '',
      alias: '',
      ffmpeg_build_id: null,
      has_video: true,
      has_audio: true,
      use_secondary_input: false,
      input1: { type: 'srt', host: '', port: getNextAvailablePort(9000), mode: 'listener' },
      input2: { type: 'file', path: '' },
      fallback_input: {
        use_secondary_input: false,
        input1: { type: 'file', path: '' },
        input2: { type: 'pipewire' },
      },
      video_codec_id: defaultVideoCodec.id,
      video_codec_params: getDefaultParams(defaultVideoCodec),
      audio_codec_id: defaultAudioCodec.id,
      audio_codec_params: getDefaultParams(defaultAudioCodec),
      filters: {
        scale: '', deinterlace: false, framerate: '',
        advanced: {
          realtime: null, stream_loop: null, threads: 0,
          hwaccel: 'none', hwaccel_output_format: '', probesize: '', thread_queue_size: 0,
          enable_preview: null, flush_packets: null,
        },
        highpass: '',
        lowpass: '',
        equalizer: { enabled: false, bands: { '31.5': 0, '63': 0, '125': 0, '250': 0, '500': 0, '1000': 0, '2000': 0, '4000': 0, '8000': 0, '16000': 0 } },
        compressor: { enabled: false, attack: 0.3, release: 0.3, gate: -60, gate_ratio: 4, threshold: -30, ratio: 4, gain: 0 },
        limiter: { enabled: false, ceiling: -0.1, release: 50 },
        volume: '',
        aresample: { enabled: false, mode: 'basic', osr: '', min_comp: 0.01, min_hard_comp: 0.1, first_pts: 0 },
        overlays: [],
      },
      output: { type: 'udp', host: '239.0.0.1', port: getNextAvailablePort(1234) },
      auto_start: false,
      startup_order: 1,
      startup_delay: 0,
      ha_enabled: false,
      ha_trigger_key: '',
      ha_policy: 'master_only',
      ha_critical_for_health: false,
      watchdog_enabled: false,
      watchdog_retries: 5,
      watchdog_circuit_breaker: true,
      watchdog_min_speed: null,
      watchdog_min_speed_duration: 30,
      watchdog_max_memory_mb: null,
      watchdog_max_memory_duration: 30,
      signal_watchdog: { ...DEFAULT_SIGNAL_WATCHDOG },
      schedule_type: 'manual',
      schedule_cron: '*/30 * * * *',
      schedule_datetime: '',
      duration_type: 'input_dependent',
      duration_seconds: 60,
      duration_end_time: '',
      retry_max: 3,
      retry_delay: 10,
      network_timeout: 15,
      debug_mode: false,
      log_storage_id: null,
      allow_auto_start_deps: true,
      allow_auto_stop_deps: true,
      is_active: true,
    };
  };

  const [config, setConfig] = useState<ProcessConfig>(getInitialState);
  const [localValidationErrors, setLocalValidationErrors] = useState<Record<string, string>>({});
  const [localValidationWarnings, setLocalValidationWarnings] = useState<Record<string, string>>({});
  const validationErrors = { ...propsValidationErrors, ...localValidationErrors };

  useEffect(() => {
    setLocalValidationErrors({});
    setLocalValidationWarnings({});
  }, [config.output.type]);

  useEffect(() => {
    if (!initialConfig && existingConfigs.length > 0) {
      setConfig(prev => {
        const newOutputPort = getNextAvailablePort(1234);
        const newInput1Port = getNextAvailablePort(9000);
        let updated = false;
        const patch: Partial<ProcessConfig> = {};
        if (prev.output && prev.output.type === 'udp' && prev.output.port === '1234') {
          patch.output = { ...prev.output, port: newOutputPort };
          updated = true;
        }
        if (prev.input1 && prev.input1.type === 'srt' && prev.input1.port === '9000') {
          patch.input1 = { ...prev.input1, port: newInput1Port };
          updated = true;
        }
        if (updated) {
          return { ...prev, ...patch };
        }
        return prev;
      });
    }
  }, [existingConfigs, initialConfig]);

  const resolveBuildOptions = (build: any): Record<string, boolean> => {
    if (!build) return {};
    const opts = { ...(build.build_options || {}) };
    const ver = (build.version_output || build.ffmpeg_version_output || build.build_log_summary || '').toLowerCase();
    if (ver.includes('--enable-libfdk-aac') || ver.includes('libfdk-aac') || ver.includes('libfdk_aac')) {
      opts.libfdk_aac = true;
    }
    if (ver.includes('--enable-libvpx') || ver.includes('libvpx')) {
      opts.libvpx = true;
    }
    return opts;
  };

  useEffect(() => {
    fetch('/builds')
      .then(r => r.json())
      .then(builds => {
        const ready = builds.filter((b: any) => {
          if (b.status !== 'ready') return false;
          const swType = b.software_type || 'ffmpeg';
          if (swType !== 'ffmpeg') return false;
          const bin = (b.ffmpeg_binary || b.binary_path || '').split('/').pop() || '';
          if (bin && !bin.startsWith('ffmpeg')) return false;
          return true;
        });
        setAvailableBuilds(ready);
        
        const currentBuildId = initialConfig?.ffmpeg_build_id ?? null;
        if (currentBuildId) {
          const selected = ready.find((b: any) => b.id === currentBuildId);
          if (selected) {
            setSelectedBuildOptions(resolveBuildOptions(selected));
            return;
          }
        }

        const def = ready.find((b: any) => b.is_default);
        if (def) {
          if (!initialConfig || !initialConfig.ffmpeg_build_id) {
            if (!initialConfig) {
              setConfig(prev => ({ ...prev, ffmpeg_build_id: def.id }));
            }
            setSelectedBuildOptions(resolveBuildOptions(def));
          }
        }
      })
      .catch(() => {});
  }, [initialConfig]);

  useEffect(() => {
    fetch('/system/capabilities')
      .then(r => r.json())
      .then(caps => setSystemCapabilities(caps))
      .catch(() => {});
  }, []);

  const isDeckLinkOutput = config.output.type === 'decklink';
  const hasDeckLinkCodecIncompatibility = isDeckLinkOutput && (
    (config.has_video && config.video_codec_id !== 'v210' && config.video_codec_id !== 'rawvideo') ||
    (config.has_audio && config.audio_codec_id !== 'pcm_s16le' && config.audio_codec_id !== 'pcm_s24le')
  );

  const isNDIOutput = config.output.type === 'ndi';
const hasNDICodecIncompatibility = isNDIOutput && (
    (config.has_video && config.video_codec_id !== 'wrapped_avframe') ||
    (config.has_audio && config.audio_codec_id !== 'pcm_s16le')
  );

  const effectiveFileContainer = useMemo(
    () =>
      config.output.type === 'file'
        ? resolveEffectiveFileContainer(config.output.container, config.has_video, isTask)
        : undefined,
    [config.output.type, config.output.container, config.has_video, isTask]
  );

  const fileAudioCodecSuggestion = useMemo(() => {
    if (config.output.type !== 'file' || !config.has_audio || !effectiveFileContainer) {
      return null;
    }
    const effInputType = config.use_secondary_input ? config.input2.type : config.input1.type;
    const availAudioIds = getAvailableAudioCodecs(
      selectedBuildOptions,
      'file',
      systemCapabilities || undefined,
      effInputType
    ).map((c) => c.id);
    return resolveCompatibleAudioCodecForFileContainer(
      effectiveFileContainer,
      config.audio_codec_id,
      availAudioIds
    );
  }, [
    config.output.type,
    config.has_audio,
    config.audio_codec_id,
    config.use_secondary_input,
    config.input1.type,
    config.input2.type,
    effectiveFileContainer,
    selectedBuildOptions,
    systemCapabilities,
  ]);

  const selectedBuild = availableBuilds.find(b => b.id === config.ffmpeg_build_id);
  const activeBuild = selectedBuild || availableBuilds.find(b => b.is_default);
  const selectedDecklinkSdkVersion: string | null = activeBuild?.sdk_paths?.decklink || null;
  const selectedBuildHasDecklink: boolean | null = activeBuild
    ? Boolean(
        activeBuild.build_options?.decklink ||
        activeBuild.sdk_paths?.decklink ||
        String(activeBuild.version_output || '').toLowerCase().includes('--enable-decklink')
      )
    : null;
  const isFfmpeg9Plus = Boolean(activeBuild && (() => {
    const tag = activeBuild.ffmpeg_version || activeBuild.version_tag || '';
    const tagMatch = tag.match(/(?:^|[^\d])n?(\d+)(?:\.(\d+)|$)/);
    if (tagMatch) {
      return parseInt(tagMatch[1], 10) >= 9;
    }
    const outMatch = (activeBuild.version_output || '').match(/ffmpeg\s+version\s+n?(\d+)\.(\d+)/i);
    return outMatch ? parseInt(outMatch[1], 10) >= 9 : false;
  })());

  // Pre-flight check: WHIP compatibility (requires FFmpeg >= 8.0)
  const isWHIPOutput = config.output.type === 'whip';
  const hasWhipIncompatibleBuild = isWHIPOutput && selectedBuild && (() => {
    const v = selectedBuild.ffmpeg_version || selectedBuild.version_tag || '';
    const match = v.match(/(?:^|[^\d])(\d+)(?:\.(\d+))?/);
    if (match) {
      const major = parseInt(match[1], 10);
      if (major < 8) return true;
    }
    return false;
  })();

  // Pre-flight check: NDI compatibility (--enable-libndi_newtek)
  const isNDIUsed = config.input1.type === 'ndi' || config.output.type === 'ndi';
  const hasNDIIncompatibleBuild = isNDIUsed && selectedBuild && (() => {
    const opts = selectedBuild.build_options || {};
    const verOut = (selectedBuild.version_output || selectedBuild.build_log_summary || '').toLowerCase();
    if (opts.libndi_newtek === false) return true;
    if (verOut && !verOut.includes('libndi_newtek')) return true;
    return false;
  })();

  // Pre-flight check: DeckLink compatibility (--enable-decklink)
  const isDeckLinkUsed = config.input1.type === 'decklink' || config.output.type === 'decklink';
  const hasDeckLinkIncompatibleBuild = isDeckLinkUsed && selectedBuild && (() => {
    const opts = selectedBuild.build_options || {};
    const verOut = (selectedBuild.version_output || selectedBuild.build_log_summary || '').toLowerCase();
    if (opts.decklink === false) return true;
    if (verOut && !verOut.includes('decklink')) return true;
    return false;
  })();

  const handleBuildChange = (buildId: number | null) => {
    setConfig(prev => ({ ...prev, ffmpeg_build_id: buildId }));
    if (buildId) {
      const build = availableBuilds.find(b => b.id === buildId);
      setSelectedBuildOptions(build ? resolveBuildOptions(build) : undefined);
    } else {
      const def = availableBuilds.find(b => b.is_default);
      setSelectedBuildOptions(def ? resolveBuildOptions(def) : undefined);
    }
  };

  const createPayload = () => {
    const isTask = config.schedule_type && config.schedule_type !== 'manual';
    return {
      name: config.name,
      alias: config.alias ? config.alias.trim() : null,
      service_type: 'ffmpeg_stream',
      ffmpeg_build_id: config.ffmpeg_build_id,
      network_timeout: Number(config.network_timeout) || 15,
      debug_mode: config.debug_mode,
      log_storage_id: config.log_storage_id,
      input_config: {
        has_video: config.has_video,
        has_audio: config.has_audio,
        use_secondary_input: config.use_secondary_input,
        input1: config.input1,
        ...(config.use_secondary_input ? { input2: config.input2 } : {}),
      },
      ...(!isTask ? {
        fallback_input: (
          config.fallback_input?.input1?.type &&
          (config.fallback_input.input1.type !== 'file' || String(config.fallback_input.input1.path || '').trim() !== '')
        ) ? {
          use_secondary_input: Boolean(config.fallback_input.use_secondary_input && config.has_video && config.has_audio),
          input1: config.fallback_input.input1,
          ...(config.fallback_input.use_secondary_input && config.has_video && config.has_audio && config.fallback_input.input2
            ? { input2: config.fallback_input.input2 }
            : {}),
        } : null,
      } : {}),
      codec_config: {
        ...(config.has_video ? {
          vcodec: config.video_codec_id,
          video_params: config.video_codec_params,
        } : {}),
        ...(config.has_audio ? {
          acodec: config.audio_codec_id,
          audio_params: config.audio_codec_params,
        } : {}),
      },
      output_config: config.output,
      filter_config: {
        scale: config.filters.scale,
        deinterlace: config.filters.deinterlace,
        framerate: config.filters.framerate,
        advanced: config.filters.advanced,
        highpass: config.filters.highpass || null,
        lowpass: config.filters.lowpass || null,
        equalizer: config.filters.equalizer || null,
        compressor: config.filters.compressor || null,
        limiter: config.filters.limiter || null,
        volume: config.filters.volume || null,
        aresample: config.filters.aresample || null,
        overlays: config.filters.overlays || [],
      },
      ...(isTask ? {
        is_active: config.is_active !== undefined ? config.is_active : true,
        schedule_type: config.schedule_type,
        schedule_cron: config.schedule_type === 'recurring' ? config.schedule_cron : null,
        schedule_datetime: config.schedule_type === 'one_shot' ? localDatetimeInputToUtcIso(config.schedule_datetime) : null,
        duration_type: config.duration_type,
        duration_seconds: config.duration_type === 'timer' ? Number(config.duration_seconds) : null,
        duration_end_time: config.duration_type === 'end_time' ? localDatetimeInputToUtcIso(config.duration_end_time) : null,
        retry_policy: {
          max_retries: Number(config.retry_max),
          retry_delay: Number(config.retry_delay)
        },
        allow_auto_start_deps: config.allow_auto_start_deps ?? true,
        allow_auto_stop_deps: config.allow_auto_stop_deps ?? true,
      } : {
        auto_start: config.auto_start,
        startup_order: config.startup_order,
        startup_delay: config.startup_delay,
        watchdog_enabled: config.watchdog_enabled,
        watchdog_retries: config.watchdog_retries,
        watchdog_circuit_breaker: config.watchdog_circuit_breaker ?? true,
        watchdog_min_speed: config.watchdog_min_speed,
        watchdog_min_speed_duration: config.watchdog_min_speed_duration,
        watchdog_max_memory_mb: config.watchdog_max_memory_mb,
        watchdog_max_memory_duration: config.watchdog_max_memory_duration,
        signal_watchdog: config.signal_watchdog,
        allow_auto_start_deps: config.allow_auto_start_deps ?? true,
        allow_auto_stop_deps: config.allow_auto_stop_deps ?? true,
        ha_enabled: Boolean(config.ha_enabled),
        ha_trigger_key: config.ha_enabled ? config.ha_trigger_key || null : null,
        ha_policy: config.ha_policy === 'always_on' ? 'always_on' : 'master_only',
        ha_critical_for_health: config.ha_enabled ? Boolean(config.ha_critical_for_health) : false,
      })
    };
  };

  const handleSubmit = () => {
    if (!validateConfig()) return;
    onSubmit(createPayload());
  };

  const handleSaveAs = () => {
    if (!onSaveAs) return;
    if (!validateConfig()) return;
    const payload = createPayload();
    payload.name = `${config.name} (Copy)`;
    if (payload.alias) {
      payload.alias = `${config.alias.slice(0, 7)}_copy`.slice(0, 12);
    }
    onSaveAs(payload);
  };

  const handlePreview = async () => {
    if (!validateConfig()) return;
    setIsPreviewing(true);
    const previewUrl = isTask
      ? '/tasks/preview-cmd'
      : (initialConfig?.id ? `/processes/preview-cmd?process_id=${initialConfig.id}` : '/processes/preview-cmd');
    const payload = {
      ...createPayload(),
      ...(!isTask ? { type: 'service' } : {})
    };

    try {
      const res = await fetch(previewUrl, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (res.ok) {
        const data = await res.json();
        setPreviewCmd(data.command);
      }
    } catch (err) {
      console.error('Failed to get preview command', err);
    } finally {
      setIsPreviewing(false);
    }
  };

  const handleInput1Change = useCallback((input1: InputSourceConfig) => {
    const isPureAudio = input1.type === 'alsa' || input1.type === 'lavfi_audio' || input1.type === 'http_audio' || input1.type === 'pipewire';
    if (isPureAudio && config.has_video) {
      if (!canChangeStreamMode) {
        alert(t('services.streamModeLockedAlert', 'This selection would change the audio/video stream mode, which requires Admin permission.'));
        return;
      }
      const label = input1.type === 'http_audio' 
        ? 'Icecast/HTTP Audio' 
        : input1.type === 'lavfi_audio' 
        ? 'Generador de audio' 
        : input1.type === 'pipewire'
        ? 'PipeWire Audio Hub'
        : 'ALSA';
      const proceed = window.confirm(
        `La entrada seleccionada (${label}) es de solo audio. Se desactivará el flujo de vídeo de esta configuración.\n\n¿Deseas continuar?`
      );
      if (!proceed) return;
    }

    setConfig(prev => {
      let finalHasVideo = prev.has_video;
      let finalHasAudio = prev.has_audio;
      if (isPureAudio) {
        finalHasVideo = false;
        finalHasAudio = true;
      }
      let finalVideoCodecId = prev.video_codec_id;
      let finalVideoCodecParams = prev.video_codec_params;
      let finalAudioCodecId = prev.audio_codec_id;
      let finalAudioCodecParams = prev.audio_codec_params;

      // Auto-heal video codec if switched to uncompressed raw video source
      if (isRawHardwareVideoSource(input1.type) && finalVideoCodecId === 'copy') {
        const fallback = VIDEO_CODECS[0];
        finalVideoCodecId = fallback.id;
        finalVideoCodecParams = getDefaultParams(fallback);
      }

      // Auto-heal audio codec if switched to uncompressed raw audio source with incompatible compressed destination
      const isCompressedDest = ['icecast', 'rtmp', 'whip', 'hls'].includes(prev.output.type);
      if (!prev.use_secondary_input && isRawHardwareAudioSource(input1.type) && isCompressedDest && finalAudioCodecId === 'copy') {
        const fallback = AUDIO_CODECS[0];
        finalAudioCodecId = fallback.id;
        finalAudioCodecParams = getDefaultParams(fallback);
      } else if (!prev.use_secondary_input && isPcmPassthroughViable(input1.type, prev.output.type)) {
        finalAudioCodecId = 'copy';
        finalAudioCodecParams = {};
      }

      const isSelfPacedInput = ['file', 'lavfi_video', 'lavfi_audio'].includes(input1.type);
      const shouldResetLiveRealtime =
        prev.input1.type !== input1.type &&
        !isSelfPacedInput &&
        prev.filters.advanced.realtime === true;

      return {
        ...prev,
        input1,
        has_video: finalHasVideo,
        has_audio: finalHasAudio,
        video_codec_id: finalVideoCodecId,
        video_codec_params: finalVideoCodecParams,
        audio_codec_id: finalAudioCodecId,
        audio_codec_params: finalAudioCodecParams,
        filters: shouldResetLiveRealtime
          ? {
              ...prev.filters,
              advanced: {
                ...prev.filters.advanced,
                realtime: null,
              },
            }
          : prev.filters,
      };
    });
  }, [config.has_video, canChangeStreamMode, t]);

  const handleInput2Change = useCallback((input2: InputSourceConfig) => {
    setConfig(prev => {
      let finalAudioCodecId = prev.audio_codec_id;
      let finalAudioCodecParams = prev.audio_codec_params;
      const isCompressedDest = ['icecast', 'rtmp', 'whip', 'hls'].includes(prev.output.type);
      if (prev.use_secondary_input && isRawHardwareAudioSource(input2.type) && isCompressedDest && finalAudioCodecId === 'copy') {
        const fallback = AUDIO_CODECS[0];
        finalAudioCodecId = fallback.id;
        finalAudioCodecParams = getDefaultParams(fallback);
      } else if (prev.use_secondary_input && isPcmPassthroughViable(input2.type, prev.output.type)) {
        finalAudioCodecId = 'copy';
        finalAudioCodecParams = {};
      }
      return {
        ...prev,
        input2,
        audio_codec_id: finalAudioCodecId,
        audio_codec_params: finalAudioCodecParams,
      };
    });
  }, []);

  const handleSyncAlsaAudio = useCallback((alsaDevice: string) => {
    setConfig(prev => ({
      ...prev,
      use_secondary_input: true,
      input2: {
        ...prev.input2,
        type: 'alsa',
        device: alsaDevice
      }
    }));
  }, []);

  const handleVideoCodecChange = useCallback((id: string, params: Record<string, string | number | boolean>) => {
    setConfig(prev => {
      const filters = id === 'copy'
        ? {
            ...prev.filters,
            scale: '',
            deinterlace: false,
            framerate: '',
            overlays: []
          }
        : prev.filters;
      return {
        ...prev,
        video_codec_id: id,
        video_codec_params: params,
        filters,
      };
    });
  }, []);

  const handleAudioCodecChange = useCallback((id: string, params: Record<string, string | number | boolean>) => {
    setConfig(prev => {
      const filters = id === 'copy'
        ? {
            ...prev.filters,
            highpass: '',
            lowpass: '',
            equalizer: { enabled: false, bands: { '31.5': 0, '63': 0, '125': 0, '250': 0, '500': 0, '1000': 0, '2000': 0, '4000': 0, '8000': 0, '16000': 0 } },
            compressor: { enabled: false, attack: 0.3, release: 0.3, gate: -60, gate_ratio: 4, threshold: -30, ratio: 4, gain: 0 },
            limiter: { enabled: false, ceiling: -0.1, release: 50 },
            volume: '',
            aresample: { enabled: false, mode: 'basic' as 'basic' | 'advanced', osr: '', min_comp: 0.01, min_hard_comp: 0.1, first_pts: null }
          }
        : prev.filters;
      return {
        ...prev,
        audio_codec_id: id,
        audio_codec_params: params,
        filters,
      };
    });
  }, []);

  const handleFiltersChange = useCallback((updates: any) => {
    setConfig(prev => ({
      ...prev,
      filters: {
        ...prev.filters,
        ...updates,
      }
    }));
  }, []);

  const handleSignalWatchdogChange = useCallback((updates: Partial<SignalWatchdogConfig>) => {
    setConfig(prev => ({
      ...prev,
      signal_watchdog: {
        ...DEFAULT_SIGNAL_WATCHDOG,
        ...(prev.signal_watchdog || {}),
        ...updates,
      },
    }));
  }, []);

  const handleOutputChange = useCallback((output: OutputConfig) => {
    const oldType = config.output.type;
    const newType = output.type;

    if (oldType !== newType && (newType === 'icecast' || newType === 'alsa' || newType === 'pipewire') && config.has_video) {
      if (!canChangeStreamMode) {
        alert(t('services.streamModeLockedAlert', 'This selection would change the audio/video stream mode, which requires Admin permission.'));
        return;
      }
      const label = newType === 'icecast' ? 'Icecast' : newType === 'alsa' ? 'ALSA' : 'PipeWire Audio Hub';
      const proceed = window.confirm(
        `La salida seleccionada (${label}) es de solo audio. Se desactivará el flujo de vídeo de esta configuración.\n\n¿Deseas continuar?`
      );
      if (!proceed) return;
    }

    if (oldType === newType) {
      setConfig(prev => {
        const next: ProcessConfig = { ...prev, output };
        if (newType === 'file' && prev.has_audio) {
          const effInputType = prev.use_secondary_input ? prev.input2.type : prev.input1.type;
          const availAudio = getAvailableAudioCodecs(
            selectedBuildOptions,
            'file',
            systemCapabilities || undefined,
            effInputType
          );
          const effContainer = resolveEffectiveFileContainer(output.container, prev.has_video, isTask);
          const suggestedAcodec = resolveCompatibleAudioCodecForFileContainer(
            effContainer,
            prev.audio_codec_id,
            availAudio.map(c => c.id)
          );
          if (suggestedAcodec) {
            const codecDef = availAudio.find(c => c.id === suggestedAcodec) || AUDIO_CODECS.find(c => c.id === suggestedAcodec);
            next.audio_codec_id = suggestedAcodec;
            next.audio_codec_params = codecDef ? getDefaultParams(codecDef) : {};
          }
        }
        return next;
      });
      return;
    }

    // Apply default properties when output type changes
    const finalOutput = { ...output };
    let finalHasVideo = config.has_video;
    let finalHasAudio = config.has_audio;

    if (newType === 'udp' || newType === 'rtp') {
      finalOutput.host = '127.0.0.1';
      finalOutput.port = getNextAvailablePort(1234);
    } else if (newType === 'srt') {
      finalOutput.host = '127.0.0.1';
      finalOutput.port = getNextAvailablePort(9000);
      finalOutput.mode = 'caller';
    } else if (newType === 'ndi') {
      finalOutput.path = '';
      (finalOutput as any).name = '';
    } else if (newType === 'file') {
      finalOutput.path = '';
      finalOutput.container = resolveEffectiveFileContainer(finalOutput.container, finalHasVideo, isTask);
    } else if (newType === 'hls') {
      finalOutput.path = '';
      (finalOutput as any).hls_stream_name = '';
    } else if (newType === 'icecast') {
      finalOutput.url = '';
      finalOutput.host = '';
      finalOutput.icecast_mount = '';
      finalOutput.icecast_password = '';
      finalHasVideo = false;
      finalHasAudio = true;
    } else if (newType === 'alsa') {
      finalOutput.device = '';
      finalHasVideo = false;
      finalHasAudio = true;
    } else if (newType === 'pipewire') {
      finalHasVideo = false;
      finalHasAudio = true;
    } else if (newType === 'rtmp') {
      finalOutput.url = '';
    } else if (newType === 'whip') {
      finalOutput.url = '';
    }

    // Check codec compatibility
    const availableVideo = getAvailableVideoCodecs(selectedBuildOptions, systemCapabilities, newType);
    const effectiveInputType = config.use_secondary_input ? config.input2.type : config.input1.type;
    const availableAudio = getAvailableAudioCodecs(selectedBuildOptions, newType, systemCapabilities || undefined, effectiveInputType);

    const videoIncompatible = finalHasVideo && !availableVideo.some(c => c.id === config.video_codec_id);
    const audioIncompatible = finalHasAudio && !availableAudio.some(c => c.id === config.audio_codec_id);

    if (videoIncompatible || audioIncompatible) {
      const videoMsg = videoIncompatible 
        ? `\n- El códec de vídeo actual (${config.video_codec_id}) se cambiará a ${availableVideo[0]?.label || 'H.264'}.` 
        : '';
      const audioMsg = audioIncompatible 
        ? `\n- El códec de audio actual (${config.audio_codec_id}) se cambiará a ${availableAudio[0]?.label || 'AAC'}.` 
        : '';

      const proceed = window.confirm(
        `El cambio de tipo de salida a ${newType.toUpperCase()} requiere reconfigurar los códecs:${videoMsg}${audioMsg}\n\n¿Deseas continuar?`
      );

      if (!proceed) return;

      // User accepted: update output and auto-heal codecs
      setConfig(prev => {
        const patch: Partial<ProcessConfig> = { 
          ...prev, 
          output: finalOutput,
          has_video: finalHasVideo,
          has_audio: finalHasAudio
        };
        if (videoIncompatible && availableVideo.length > 0) {
          patch.video_codec_id = availableVideo[0].id;
          patch.video_codec_params = getDefaultParams(availableVideo[0]);
        }
        const isPcmViable = isPcmPassthroughViable(effectiveInputType, newType);
        if (isPcmViable) {
          patch.audio_codec_id = 'copy';
          patch.audio_codec_params = {};
        } else if (audioIncompatible && availableAudio.length > 0) {
          patch.audio_codec_id = availableAudio[0].id;
          patch.audio_codec_params = getDefaultParams(availableAudio[0]);
        }
        return patch as ProcessConfig;
      });
    } else {
      const isPcmViable = isPcmPassthroughViable(effectiveInputType, newType);
      const suggestedFileAcodec =
        newType === 'file' && finalHasAudio && !isPcmViable
          ? resolveCompatibleAudioCodecForFileContainer(
              finalOutput.container,
              config.audio_codec_id,
              availableAudio.map(c => c.id)
            )
          : null;
      const suggestedCodecDef = suggestedFileAcodec
        ? availableAudio.find(c => c.id === suggestedFileAcodec) || AUDIO_CODECS.find(c => c.id === suggestedFileAcodec)
        : null;
      setConfig(prev => ({ 
        ...prev, 
        output: finalOutput,
        has_video: finalHasVideo,
        has_audio: finalHasAudio,
        audio_codec_id: isPcmViable
          ? 'copy'
          : (suggestedFileAcodec || prev.audio_codec_id),
        audio_codec_params: isPcmViable
          ? {}
          : (suggestedCodecDef ? getDefaultParams(suggestedCodecDef) : prev.audio_codec_params),
      }));
    }
  }, [config.output.type, config.video_codec_id, config.audio_codec_id, config.has_video, config.has_audio, config.use_secondary_input, config.input1.type, config.input2.type, isTask, selectedBuildOptions, systemCapabilities, getNextAvailablePort, canChangeStreamMode, t]);

  const handleLifecycleOrSchedulingChange = useCallback((updates: any) => {
    setConfig(prev => ({
      ...prev,
      ...updates
    }));
  }, []);

  const handleAdvancedFlagsChange = useCallback((updates: any) => {
    setConfig(prev => ({
      ...prev,
      filters: {
        ...prev.filters,
        advanced: {
          ...prev.filters.advanced,
          ...updates
        }
      }
    }));
  }, []);

  const handleHasVideoChange = useCallback((val: boolean) => {
    if (!canChangeStreamMode) return;
    const isPureAudioInput = config.input1.type === 'alsa' || config.input1.type === 'lavfi_audio' || config.input1.type === 'http_audio' || config.input1.type === 'pipewire';
    const isPureAudioOutput = config.output.type === 'icecast' || config.output.type === 'alsa' || config.output.type === 'pipewire';

    if (val && (isPureAudioInput || isPureAudioOutput)) {
      const proceed = window.confirm(
        `Has activado el flujo de vídeo, pero la entrada/salida actuales son de solo audio.\n\n` +
        `Al continuar:\n` +
        `- Si la entrada es de solo audio, se moverá a Entrada Secundaria (INPUT 2) y la Entrada Principal (INPUT 1) se restablecerá a un archivo.\n` +
        `- Si la salida es de solo audio, se cambiará a UDP Multicast.\n\n` +
        `¿Deseas reconfigurar la entrada/salida para habilitar el vídeo?`
      );
      if (!proceed) return;

      setConfig(prev => {
        let nextInput1 = { ...prev.input1 };
        let nextInput2 = { ...prev.input2 };
        let nextSecondary = prev.use_secondary_input;
        let nextOutput = { ...prev.output };

        if (isPureAudioInput) {
          nextSecondary = true;
          nextInput2.type = prev.input1.type;
          nextInput2.device = (prev.input1 as any).device || '';
          nextInput2.path = prev.input1.path || '';
          (nextInput2 as any).url = (prev.input1 as any).url || '';
          (nextInput2 as any).sink_id = (prev.input1 as any).sink_id || '';
          (nextInput2 as any).provider_service_id = (prev.input1 as any).provider_service_id || null;
          (nextInput2 as any).pipewire_service_id = (prev.input1 as any).pipewire_service_id || null;

          // Reset input1 to file
          nextInput1.type = 'file';
          nextInput1.path = '/var/tmp/input.mp4';
        }

        if (isPureAudioOutput) {
          nextOutput.type = 'udp';
          nextOutput.host = '127.0.0.1';
          nextOutput.port = getNextAvailablePort(1234);
        }

        return {
          ...prev,
          has_video: true,
          use_secondary_input: nextSecondary,
          input1: nextInput1,
          input2: nextInput2,
          output: nextOutput
        };
      });
      return;
    }

    setConfig(prev => {
      const nextSecondary = val && prev.has_audio ? prev.use_secondary_input : false;
      let nextInput1 = prev.input1;
      if (!val && prev.has_audio) {
        if (!AUDIO_ALLOWED_TYPES.includes(nextInput1.type)) {
          nextInput1 = { ...nextInput1, type: 'file' };
        }
      } else if (val && !prev.has_audio) {
        if (!VIDEO_ALLOWED_TYPES.includes(nextInput1.type)) {
          nextInput1 = { ...nextInput1, type: 'file' };
        }
      }
      return {
        ...prev,
        has_video: val,
        use_secondary_input: nextSecondary,
        input1: nextInput1
      };
    });
  }, [config.input1, config.output, config.has_video, config.has_audio, getNextAvailablePort, canChangeStreamMode]);

  const handleHasAudioChange = useCallback((val: boolean) => {
    if (!canChangeStreamMode) return;
    setConfig(prev => {
      const nextSecondary = prev.has_video && val ? prev.use_secondary_input : false;
      let nextInput1 = prev.input1;
      if (prev.has_video && !val) {
        if (!VIDEO_ALLOWED_TYPES.includes(nextInput1.type)) {
          nextInput1 = { ...nextInput1, type: 'file' };
        }
      } else if (!prev.has_video && val) {
        if (!AUDIO_ALLOWED_TYPES.includes(nextInput1.type)) {
          nextInput1 = { ...nextInput1, type: 'file' };
        }
      }
      return {
        ...prev,
        has_audio: val,
        use_secondary_input: nextSecondary,
        input1: nextInput1
      };
    });
  }, [canChangeStreamMode]);

  const handleUseSecondaryInputChange = useCallback((val: boolean) => {
    setConfig(prev => {
      let nextInput1 = prev.input1;
      let nextInput2 = prev.input2;
      if (val) {
        if (!VIDEO_ALLOWED_TYPES.includes(nextInput1.type)) {
          nextInput1 = { ...nextInput1, type: 'file' };
        }
        if (!AUDIO_ALLOWED_TYPES.includes(nextInput2.type)) {
          nextInput2 = { ...nextInput2, type: 'file' };
        }
      }
      const effectiveAudioType = val ? nextInput2.type : nextInput1.type;
      let finalAudioCodecId = prev.audio_codec_id;
      let finalAudioCodecParams = prev.audio_codec_params;
      if (isRawHardwareAudioSource(effectiveAudioType) && finalAudioCodecId === 'copy') {
        const fallback = AUDIO_CODECS[0];
        finalAudioCodecId = fallback.id;
        finalAudioCodecParams = getDefaultParams(fallback);
      }
      return {
        ...prev,
        use_secondary_input: val,
        input1: nextInput1,
        input2: nextInput2,
        audio_codec_id: finalAudioCodecId,
        audio_codec_params: finalAudioCodecParams,
      };
    });
  }, []);

  const zmqEligibility = useMemo(() => evaluateZmqFallbackEligibility({
    input1: config.input1,
    input2: config.input2,
    useSecondaryInput: config.use_secondary_input,
    output: config.output,
    filters: config.filters,
    hasVideo: config.has_video,
    hasAudio: config.has_audio,
    videoCodecId: config.video_codec_id,
    audioCodecId: config.audio_codec_id,
    signalWatchdog: config.signal_watchdog,
    fallbackInput: config.fallback_input,
    selectedBuild: activeBuild,
    systemCapabilities,
    isTask,
    t,
  }), [
    config.input1,
    config.input2,
    config.use_secondary_input,
    config.output,
    config.filters,
    config.has_video,
    config.has_audio,
    config.video_codec_id,
    config.audio_codec_id,
    config.signal_watchdog,
    config.fallback_input,
    activeBuild,
    systemCapabilities,
    isTask,
    t,
  ]);

  const hasConfiguredFallback = Boolean(
    config.fallback_input?.input1?.type &&
    (config.fallback_input.input1.type !== 'file' || String(config.fallback_input.input1.path || '').trim() !== '')
  );

  const hasAnyWatchdogSensor = Boolean(
    (config.signal_watchdog?.silence_enabled && config.has_audio && config.audio_codec_id !== 'copy') ||
    ((config.signal_watchdog?.black_enabled || config.signal_watchdog?.freeze_enabled) &&
      config.has_video &&
      config.video_codec_id !== 'copy')
  );

  const showFallbackTab =
    !isTask && hasAnyWatchdogSensor && config.signal_watchdog?.reaction_mode === 'switch_to_fallback';

  useEffect(() => {
    if (!showFallbackTab && activeSection === 'fallback') {
      setActiveSection('inputs');
    }
  }, [showFallbackTab, activeSection]);

  const sections = [
    { id: 'system', label: t('form.sections.general', 'General'), icon: <ShieldIcon size={14} /> },
    ...(!isTask ? [{ id: 'watchdog', label: t('form.sections.watchdog', 'Watchdog'), icon: <ShieldIcon size={14} /> }] : []),
    { id: 'inputs', label: t('form.sections.input', 'Input'), icon: <SourceIcon size={14} /> },
    ...(showFallbackTab ? [{ id: 'fallback', label: t('form.sections.fallback', 'Fallback'), icon: <SourceIcon size={14} /> }] : []),
    { id: 'output', label: t('form.sections.output', 'Output'), icon: <DestinationIcon size={14} /> },
    { id: 'encoding', label: t('form.sections.codecs', 'Codecs'), icon: <GearIcon size={14} /> },
    { id: 'filters', label: t('form.sections.filters', 'Filters'), icon: <KnobsIcon size={14} /> },
  ];

  const hasErrors = Object.keys(validationErrors).length > 0;


  return (
    <div className="flex flex-col h-full max-h-[85vh]">
      {hasErrors && (
        <div className="flex-shrink-0 mb-3 p-3 bg-red-500/10 border border-red-500/20 rounded-2xl text-xs text-red-300 animate-in fade-in slide-in-from-top-1 duration-200">
          <div className="flex items-start gap-2.5">
            <span className="text-sm mt-0.5 text-red-400">
              <ShieldIcon size={14} />
            </span>
            <div>
              <strong className="block mb-1 font-bold text-red-200">Existen errores de validación en el formulario:</strong>
              <ul className="list-disc pl-4 space-y-0.5 text-red-400/90 font-medium">
                {Object.entries(validationErrors).map(([key, msg]) => (
                  <li key={key}>{msg}</li>
                ))}
              </ul>
            </div>
          </div>
        </div>
      )}

      {/* ── Header: Name + Build ── */}
      <div className="space-y-2 mb-2.5 flex-shrink-0">
        <div className="flex gap-2">
          <div className="flex-[3]">
            <input
              type="text"
              id="process-name"
              name="name"
              className={`w-full bg-white/5 border rounded-lg p-2 outline-none transition-all text-xs font-medium ${
                validationErrors.name
                  ? 'border-red-500/50 focus:border-red-500 bg-red-500/5'
                  : 'border-white/10 focus:border-brand-lime'
              }`}
              placeholder={isTask ? "Task name (e.g. Daily Transcode of Stream)" : "Service name (e.g. Primary Encoder Node-01)"}
              value={config.name}
              onChange={e => {
                const newName = e.target.value;
                const prevExpectedAlias = config.name.slice(0, 12).replace(/[^a-zA-Z0-9\s-_]/g, '');
                const autoAlias = newName.slice(0, 12).replace(/[^a-zA-Z0-9\s-_]/g, '');
                if (!config.alias || config.alias === prevExpectedAlias) {
                  setConfig({ ...config, name: newName, alias: autoAlias });
                } else {
                  setConfig({ ...config, name: newName });
                }
              }}
            />
          </div>
          <div className="w-[160px] flex-shrink-0">
            <AliasField
              compact
              required
              id="process-alias"
              name="alias"
              placeholder="LCD Alias *"
              value={config.alias}
              onChange={val => setConfig({ ...config, alias: val })}
              error={validationErrors.alias}
            />
          </div>
        </div>
        <div className="flex gap-2 items-center">
          {availableBuilds.length > 0 && (
            <SearchableSelect
              id="process-build"
              accent="lime"
              wrapLabels
              maxDropdownWidth={440}
              className="flex-1 min-w-0"
              value={config.ffmpeg_build_id ? String(config.ffmpeg_build_id) : ''}
              onChange={val => handleBuildChange(val ? Number(val) : null)}
              options={[
                { value: '', label: 'Default FFmpeg build' },
                ...availableBuilds.map(b => ({
                  value: String(b.id),
                  label: `${b.name} — FFmpeg ${b.ffmpeg_version}${b.is_default ? ' ★' : ''}${b.ha_enabled ? ' [HA]' : ''}`,
                })),
              ]}
            />
          )}
          {/* Stream toggles */}
          <div
            className={`flex items-center gap-3 bg-[var(--input-bg)] rounded-lg px-2.5 py-1.5 border border-[var(--glass-border)] flex-shrink-0 ${!canChangeStreamMode ? 'opacity-65' : ''}`}
            title={!canChangeStreamMode ? t('services.streamModeLockedTooltip', 'Changing audio/video stream mode requires Admin permission on this resource.') : undefined}
          >
            <label htmlFor="process-has-video" className={`flex items-center gap-1.5 ${canChangeStreamMode ? 'cursor-pointer' : 'cursor-not-allowed'}`}>
              <input
                type="checkbox" id="process-has-video" name="has_video" checked={config.has_video}
                disabled={!canChangeStreamMode}
                onChange={e => handleHasVideoChange(e.target.checked)}
                className="w-3.5 h-3.5 accent-brand-orange disabled:cursor-not-allowed"
              />
              <span className={`text-[10px] font-bold uppercase tracking-wider ${config.has_video ? 'text-brand-orange' : 'text-text-secondary'}`}>
                Video
              </span>
            </label>
            <span className="w-px h-3 bg-white/10" />
            <label htmlFor="process-has-audio" className={`flex items-center gap-1.5 ${canChangeStreamMode ? 'cursor-pointer' : 'cursor-not-allowed'}`}>
              <input
                type="checkbox" id="process-has-audio" name="has_audio" checked={config.has_audio}
                disabled={!canChangeStreamMode}
                onChange={e => handleHasAudioChange(e.target.checked)}
                className="w-3.5 h-3.5 accent-blue-400 disabled:cursor-not-allowed"
              />
              <span className={`text-[10px] font-bold uppercase tracking-wider ${config.has_audio ? 'text-blue-400' : 'text-text-secondary'}`}>
                Audio
              </span>
            </label>
            {!canChangeStreamMode && (
              <span className="text-[10px] text-[var(--text-secondary)]" aria-hidden="true">🔒</span>
            )}
          </div>
        </div>
      </div>



      {/* ── Section tabs ── */}
      <div className="flex gap-1 mb-2 flex-shrink-0 border-b border-[var(--glass-border)] pb-2">
        {sections.map(s => (
          <button
            key={s.id}
            onClick={() => setActiveSection(s.id)}
            className={`flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs font-bold uppercase tracking-wider transition-all ${
              activeSection === s.id
                ? 'bg-brand-lime/15 text-brand-lime border border-brand-lime/30 shadow-sm'
                : 'text-text-secondary hover:bg-[var(--input-bg)] hover:text-[var(--text-primary)] border border-transparent'
            }`}
          >
            <span className="flex items-center justify-center">{s.icon}</span>
            {s.label}
          </button>
        ))}
      </div>

      {/* ── Pre-flight Binary Incompatibility Warnings ── */}
      {hasWhipIncompatibleBuild && (
        <div className="flex flex-col md:flex-row items-start md:items-center justify-between gap-3 p-3.5 bg-amber-500/10 border border-amber-500/20 rounded-2xl text-xs text-amber-300 mb-3 animate-in fade-in slide-in-from-top-1 duration-200">
          <div className="flex items-start gap-2.5">
            <span className="text-sm mt-0.5 text-amber-400">
              <ShieldIcon size={14} />
            </span>
            <div>
              <strong>{t('forge.preflight.whipTitle', 'Incompatibilidad de binario detectada:')}</strong>{' '}
              {t('forge.preflight.whipIncompat', 'El protocolo de salida WHIP requiere FFmpeg >= 8.0. La compilación seleccionada ({{version}}) carece de soporte nativo para WHIP.', {
                version: selectedBuild?.ffmpeg_version || selectedBuild?.name || 'desconocida',
              })}
            </div>
          </div>
        </div>
      )}

      {hasNDIIncompatibleBuild && (
        <div className="flex flex-col md:flex-row items-start md:items-center justify-between gap-3 p-3.5 bg-amber-500/10 border border-amber-500/20 rounded-2xl text-xs text-amber-300 mb-3 animate-in fade-in slide-in-from-top-1 duration-200">
          <div className="flex items-start gap-2.5">
            <span className="text-sm mt-0.5 text-amber-400">
              <ShieldIcon size={14} />
            </span>
            <div>
              <strong>{t('forge.preflight.ndiTitle', 'Incompatibilidad de binario detectada:')}</strong>{' '}
              {t('forge.preflight.ndiIncompat', 'Has configurado entrada/salida NDI, pero la compilación seleccionada ("{{buildName}}") no incluye la librería libndi_newtek (--enable-libndi_newtek).', {
                buildName: selectedBuild?.name || 'FFmpeg',
              })}
            </div>
          </div>
        </div>
      )}

      {hasDeckLinkIncompatibleBuild && (
        <div className="flex flex-col md:flex-row items-start md:items-center justify-between gap-3 p-3.5 bg-amber-500/10 border border-amber-500/20 rounded-2xl text-xs text-amber-300 mb-3 animate-in fade-in slide-in-from-top-1 duration-200">
          <div className="flex items-start gap-2.5">
            <span className="text-sm mt-0.5 text-amber-400">
              <ShieldIcon size={14} />
            </span>
            <div>
              <strong>{t('forge.preflight.decklinkTitle', 'Incompatibilidad de binario detectada:')}</strong>{' '}
              {t('forge.preflight.decklinkIncompat', 'Has configurado entrada/salida DeckLink, pero la compilación seleccionada ("{{buildName}}") no incluye el módulo de hardware DeckLink (--enable-decklink).', {
                buildName: selectedBuild?.name || 'FFmpeg',
              })}
            </div>
          </div>
        </div>
      )}

      {hasDeckLinkCodecIncompatibility && (
        <div className="flex flex-col md:flex-row items-start md:items-center justify-between gap-3 p-3.5 bg-amber-500/10 border border-amber-500/20 rounded-2xl text-xs text-amber-300 mb-3 animate-in fade-in slide-in-from-top-1 duration-200">
          <div className="flex items-start gap-2.5">
            <span className="text-sm mt-0.5 text-amber-400">
              <ShieldIcon size={14} />
            </span>
            <div>
              <strong>{t('forge.incompatibleCodecTitle', 'Configuración de códec incompatible:')}</strong> {t('forge.decklinkIncompatNotice', 'Has seleccionado salida física DeckLink, pero la codificación de vídeo/audio configurada no es compatible con el hardware (requiere vídeo sin compresión v210 o rawvideo/uyvy422, y audio PCM).')}
            </div>
          </div>
          <button
            type="button"
            onClick={() => {
              setConfig(prev => ({
                ...prev,
                video_codec_id: prev.has_video ? 'v210' : prev.video_codec_id,
                video_codec_params: prev.has_video ? {} : prev.video_codec_params,
                audio_codec_id: prev.has_audio ? 'pcm_s16le' : prev.audio_codec_id,
                audio_codec_params: prev.has_audio ? { ar: '48000', ac: '2' } : prev.audio_codec_params,
              }));
            }}
            className="flex-shrink-0 flex items-center gap-1.5 bg-amber-500 hover:bg-amber-600 active:bg-amber-700 text-black font-black px-3 py-1.5 rounded-lg transition-colors cursor-pointer text-xs"
          >
            <ToolsIcon size={14} /> {t('forge.autoFixCompatible', 'Ajustar a compatible')}
          </button>
        </div>
      )}

      {hasNDICodecIncompatibility && (
        <div className="flex flex-col md:flex-row items-start md:items-center justify-between gap-3 p-3.5 bg-amber-500/10 border border-amber-500/20 rounded-2xl text-xs text-amber-300 mb-3 animate-in fade-in slide-in-from-top-1 duration-200">
          <div className="flex items-start gap-2.5">
            <span className="text-sm mt-0.5 text-amber-400">
              <ShieldIcon size={14} />
            </span>
            <div>
              <strong>{t('forge.incompatibleCodecTitle', 'Configuración de códec incompatible:')}</strong> {t('forge.ndiIncompatNotice', 'Has seleccionado salida NDI, pero la codificación de vídeo/audio configurada no es compatible con NDI (requiere vídeo wrapped_avframe y audio PCM 16-bit).')}
            </div>
          </div>
          <button
            type="button"
            onClick={() => {
              setConfig(prev => ({
                ...prev,
                video_codec_id: prev.has_video ? 'wrapped_avframe' : prev.video_codec_id,
                video_codec_params: prev.has_video ? {} : prev.video_codec_params,
                audio_codec_id: prev.has_audio ? 'pcm_s16le' : prev.audio_codec_id,
                audio_codec_params: prev.has_audio ? { ar: '48000', ac: '2' } : prev.audio_codec_params,
              }));
            }}
            className="flex-shrink-0 flex items-center gap-1.5 bg-amber-500 hover:bg-amber-600 active:bg-amber-700 text-black font-black px-3 py-1.5 rounded-lg transition-colors cursor-pointer text-xs"
          >
            <ToolsIcon size={14} /> {t('forge.autoFixCompatible', 'Ajustar a compatible')}
          </button>
        </div>
      )}

      {fileAudioCodecSuggestion && (
        <div className="flex flex-col md:flex-row items-start md:items-center justify-between gap-3 p-3.5 bg-amber-500/10 border border-amber-500/20 rounded-2xl text-xs text-amber-300 mb-3 animate-in fade-in slide-in-from-top-1 duration-200">
          <div className="flex items-start gap-2.5">
            <span className="text-sm mt-0.5 text-amber-400">
              <ShieldIcon size={14} />
            </span>
            <div>
              <strong>{t('forge.incompatibleCodecTitle', 'Configuración de códec incompatible:')}</strong>{' '}
              {t(
                'forge.fileAudioIncompatNotice',
                'El códec de audio actual ({{current}}) no es compatible con el contenedor {{container}}. Cámbialo a {{suggested}} o usa Stream Copy si la fuente ya está codificada en un formato compatible.',
                {
                  current: config.audio_codec_id,
                  container: (effectiveFileContainer || '').toUpperCase(),
                  suggested: fileAudioCodecSuggestion,
                }
              )}
            </div>
          </div>
          <button
            type="button"
            onClick={() => {
              const codecDef = AUDIO_CODECS.find(c => c.id === fileAudioCodecSuggestion);
              setConfig(prev => ({
                ...prev,
                audio_codec_id: fileAudioCodecSuggestion,
                audio_codec_params: codecDef ? getDefaultParams(codecDef) : {},
              }));
            }}
            className="flex-shrink-0 flex items-center gap-1.5 bg-amber-500 hover:bg-amber-600 active:bg-amber-700 text-black font-black px-3 py-1.5 rounded-lg transition-colors cursor-pointer text-xs"
          >
            <ToolsIcon size={14} /> {t('forge.autoFixCompatible', 'Ajustar a compatible')}
          </button>
        </div>
      )}

      {/* PCM Passthrough Recommendation Banner */}
      {(() => {
        const effectiveAudioInput = config.use_secondary_input ? config.input2?.type : config.input1?.type;
        const isPcmViable = isPcmPassthroughViable(effectiveAudioInput, config.output?.type);
        if (isPcmViable && config.has_audio && config.audio_codec_id !== 'copy') {
          return (
            <div className="flex flex-col md:flex-row items-start md:items-center justify-between gap-3 p-3.5 bg-brand-lime/10 border border-brand-lime/20 rounded-2xl text-xs text-brand-lime mb-3 animate-in fade-in slide-in-from-top-1 duration-200">
              <div className="flex items-start gap-2.5">
                <span className="text-sm mt-0.5 text-brand-lime font-bold">
                  ⚡
                </span>
                <div>
                  <strong>{t('forge.pcmCopyRecommendationTitle', 'PCM Passthrough Available:')}</strong>{' '}
                  {t('forge.pcmCopyRecommendationText', 'Both input and output are uncompressed PCM sources. Using Stream Copy (-c:a copy) eliminates CPU transcoding overhead and minimizes latency.')}
                </div>
              </div>
              <button
                type="button"
                onClick={() => {
                  setConfig(prev => ({
                    ...prev,
                    audio_codec_id: 'copy',
                    audio_codec_params: {},
                  }));
                }}
                className="flex-shrink-0 flex items-center gap-1.5 bg-brand-lime hover:bg-brand-lime/80 text-black font-black px-3 py-1.5 rounded-lg transition-colors cursor-pointer text-xs"
              >
                {t('forge.useStreamCopy', '⚡ Use Stream Copy')}
              </button>
            </div>
          );
        }
        return null;
      })()}

      {/* Live Audio Sync Recommendation Banner */}
      {(() => {
        const effectiveAudioInput = config.use_secondary_input ? config.input2?.type : config.input1?.type;
        const isLiveAudioInput = ['alsa', 'pipewire', 'decklink'].includes(effectiveAudioInput || '');
        const isLiveOutput = ['icecast', 'rtmp', 'srt', 'rtsp', 'whip', 'udp', 'hls'].includes(config.output?.type || '');
        const isPcmViable = isPcmPassthroughViable(effectiveAudioInput, config.output?.type);
        const needsAresampleSync = !config.filters.aresample?.enabled;
        const needsIcecastPtsReset =
          config.output?.type === 'icecast' &&
          (config.filters.aresample?.mode !== 'advanced' ||
            config.filters.aresample?.first_pts === null ||
            config.filters.aresample?.first_pts === undefined);
        const needsThreadQueueBoost =
          !isFfmpeg9Plus &&
          ['alsa', 'pipewire'].includes(effectiveAudioInput || '') &&
          (!config.filters.advanced?.thread_queue_size || config.filters.advanced.thread_queue_size < 1024);

        if (
          config.has_audio &&
          config.audio_codec_id !== 'copy' &&
          !isPcmViable &&
          isLiveAudioInput &&
          isLiveOutput &&
          (needsAresampleSync || needsIcecastPtsReset || needsThreadQueueBoost)
        ) {
          return (
            <div className="flex flex-col md:flex-row items-start md:items-center justify-between gap-3 p-3.5 bg-brand-orange/10 border border-brand-orange/30 rounded-2xl text-xs text-[var(--text-primary)] mb-3 animate-in fade-in slide-in-from-top-1 duration-200">
              <div className="flex items-start gap-2.5">
                <span className="text-sm mt-0.5 text-brand-orange font-bold">
                  ⏱
                </span>
                <div>
                  <strong className="text-brand-orange">{t('forge.liveAudioSyncRecommendationTitle')}</strong>{' '}
                  <span className="text-[var(--text-secondary)]">{t('forge.liveAudioSyncRecommendationText')}</span>
                </div>
              </div>
              <button
                type="button"
                onClick={() => {
                  setConfig(prev => ({
                    ...prev,
                    filters: {
                      ...prev.filters,
                      aresample: {
                        enabled: true,
                        mode: 'advanced',
                        osr: prev.filters.aresample?.osr || '',
                        min_comp: prev.filters.aresample?.min_comp ?? 0.01,
                        min_hard_comp: prev.filters.aresample?.min_hard_comp ?? 0.1,
                        first_pts: 0,
                      },
                      advanced: {
                        ...prev.filters.advanced,
                        thread_queue_size:
                          !isFfmpeg9Plus && (!prev.filters.advanced?.thread_queue_size || prev.filters.advanced.thread_queue_size < 1024)
                            ? 4096
                            : prev.filters.advanced?.thread_queue_size ?? 0,
                      },
                    },
                  }));
                }}
                className="flex-shrink-0 flex items-center gap-1.5 bg-brand-orange hover:bg-brand-orange/80 text-black font-black px-3 py-1.5 rounded-lg transition-colors cursor-pointer text-xs"
              >
                {t('forge.applyLiveAudioSync')}
              </button>
            </div>
          );
        }
        return null;
      })()}

      {/* ── Scrollable content ── */}
      <div className="flex-1 overflow-y-auto pr-3 space-y-4 min-h-0 custom-scrollbar">

        {/* ═══ INPUTS SECTION ═══ */}
        {activeSection === 'inputs' && (
          <div className="space-y-4 animate-in fade-in duration-300">
            {/* Input 1 (Primary) */}
            <div className="glass-card p-4 !rounded-2xl">
              <InputSourcePanel
                label={
                  config.use_secondary_input
                    ? "Input 1 — Video Source"
                    : config.has_video && !config.has_audio
                    ? "Input 1 — Video Source"
                    : !config.has_video && config.has_audio
                    ? "Input 1 — Audio Source"
                    : "Primary Source (Audio & Video)"
                }
                accentColor="var(--accent-lime)"
                config={config.input1}
                allowedTypes={
                  !config.has_audio && config.has_video
                    ? VIDEO_ALLOWED_TYPES
                    : config.has_video && !config.has_audio
                    ? VIDEO_ALLOWED_TYPES
                    : config.use_secondary_input
                    ? VIDEO_ALLOWED_TYPES
                    : !config.has_video && config.has_audio
                    ? AUDIO_ALLOWED_TYPES
                    : undefined
                }
                onChange={handleInput1Change}
                systemCapabilities={systemCapabilities}
                onSyncAlsaAudio={handleSyncAlsaAudio}
                ffmpegBuildId={config.ffmpeg_build_id}
                selectedDecklinkSdkVersion={selectedDecklinkSdkVersion}
                selectedBuildHasDecklink={selectedBuildHasDecklink}
                idPrefix="input1"
                storages={storages}
                currentProcessId={initialConfig?.id}
                isTask={isTask}
                scheduleType={config.schedule_type}
                scheduleCron={config.schedule_cron}
                broadcastStandard={broadcastStandard}
                defaultDecklinkFormat={defaultDecklinkFormat}
              />
            </div>

            {/* Toggle: Use secondary input */}
            {config.has_video && config.has_audio && (
              <div className="flex items-center gap-3 px-2">
                <label htmlFor="process-use-secondary-input" className="flex items-center gap-3 cursor-pointer group">
                  <input
                    type="checkbox"
                    id="process-use-secondary-input"
                    name="use_secondary_input"
                    checked={config.use_secondary_input}
                    onChange={e => handleUseSecondaryInputChange(e.target.checked)}
                    className="w-4 h-4 accent-brand-lime"
                  />
                  <span className="text-xs font-bold uppercase tracking-wider text-text-secondary group-hover:text-[var(--text-primary)] transition-colors">
                    Use separate source for Input 2
                  </span>
                </label>
                <span className="text-[10px] text-white/20 italic">
                  (e.g. video from SDI + audio from network)
                </span>
              </div>
            )}

            {/* Input 2 (Secondary) */}
            {config.use_secondary_input && (
              <div className="glass-card p-4 !rounded-2xl animate-in fade-in slide-in-from-top-2 duration-300">
                <InputSourcePanel
                  label="Input 2 — Audio Source"
                  accentColor="#60a5fa"
                  config={config.input2}
                  allowedTypes={AUDIO_ALLOWED_TYPES}
                  onChange={handleInput2Change}
                  systemCapabilities={systemCapabilities}
                  ffmpegBuildId={config.ffmpeg_build_id}
                  selectedDecklinkSdkVersion={selectedDecklinkSdkVersion}
                  selectedBuildHasDecklink={selectedBuildHasDecklink}
                  idPrefix="input2"
                  storages={storages}
                  currentProcessId={initialConfig?.id}
                  isTask={isTask}
                  scheduleType={config.schedule_type}
                  scheduleCron={config.schedule_cron}
                  broadcastStandard={broadcastStandard}
                  defaultDecklinkFormat={defaultDecklinkFormat}
                />
              </div>
            )}

            {/* Network Input Timeout Control */}
            {['rtmp', 'rtsp', 'hls', 'udp', 'rtp', 'http_audio'].includes(config.input1.type) && (
              <div className="glass-card p-4 !rounded-2xl space-y-2 border border-[var(--glass-border)] bg-[var(--input-bg)] animate-in fade-in duration-300">
                <div className="flex items-center gap-1.5 mb-1">
                  <span className="w-1.5 h-1.5 rounded-full bg-brand-lime" />
                  <h4 className="text-brand-lime font-bold text-xs uppercase tracking-wider">{t('sources.networkSettingsTitle', 'Input Network Settings')}</h4>
                </div>
                <div className="flex flex-col gap-1">
                  <label htmlFor="proc-network-timeout" className="text-xs font-semibold text-[var(--text-primary)]">
                    {t('sources.networkTimeoutLabel', 'Network Timeout (seconds)')}
                  </label>
                  <span className="text-[10px] text-text-secondary">
                    {t('sources.networkTimeoutDesc', 'Maximum waiting time before declaring signal loss. Applied to stream network requests.')}
                  </span>
                  <input
                    type="number"
                    id="proc-network-timeout"
                    name="network_timeout"
                    placeholder="15"
                    className={`bg-white/5 border rounded-lg px-2.5 py-1.5 text-xs outline-none w-36 focus:border-brand-lime text-white mt-1 ${
                      (config.network_timeout === undefined || config.network_timeout === null || String(config.network_timeout).trim() === '')
                        ? 'border-amber-500/50 bg-amber-500/5 focus:border-amber-500'
                        : 'border-white/10'
                    }`}
                    value={config.network_timeout !== undefined && config.network_timeout !== null ? config.network_timeout : ''}
                    onChange={e => {
                      const v = e.target.value;
                      setConfig(prev => ({
                        ...prev,
                        network_timeout: v === '' ? null : Math.max(1, parseInt(v) || 1)
                      }));
                    }}
                  />
                  {(config.network_timeout === undefined || config.network_timeout === null || String(config.network_timeout).trim() === '') && (
                    <span className="text-[10px] text-amber-400 block mt-1">
                      ⚠️ {t('sources.networkTimeoutWarning', 'Timeout field is empty. Default balanced value (15 seconds) will be applied at stream start.')}
                    </span>
                  )}
                </div>
              </div>
            )}
          </div>
        )}

        {/* ═══ FALLBACK INPUT SECTION ═══ */}
        {showFallbackTab && activeSection === 'fallback' && (
          <div className="space-y-4 animate-in fade-in duration-300">
            {zmqEligibility.targetFormatLabel && config.has_video && (
              <div className="p-3 rounded-xl bg-cyan-500/10 border border-cyan-500/30 text-xs text-[var(--text-primary)] flex items-center justify-between gap-2">
                <span>
                  {t('watchdog.fallbackFormatAlignment', 'Fallback stream will be automatically aligned to the primary pipeline geometry:')}
                </span>
                <span className="font-mono font-bold text-cyan-400 shrink-0">
                  {zmqEligibility.targetFormatLabel}
                </span>
              </div>
            )}

            {config.signal_watchdog?.enabled === false && (
              <div className="p-3 rounded-xl bg-amber-500/10 border border-amber-500/30 text-xs text-[var(--text-primary)]">
                {t('watchdog.signalPausedNotice', 'In-Band Signal Watchdog is disabled. Your sensor parameters and fallback source stay saved, while FFmpeg runs without signal detectors or fallback inputs (requires restarting the service to apply).')}
              </div>
            )}

            <fieldset
              disabled={config.signal_watchdog?.enabled === false}
              className={`space-y-4 border-0 p-0 m-0 min-w-0 transition-opacity ${config.signal_watchdog?.enabled === false ? 'opacity-50 pointer-events-none select-none' : ''}`}
            >
            {zmqEligibility.silentStatus === 'blocked_by_silence' && (
              <div className="p-3 rounded-xl bg-red-500/15 border border-red-500/40 text-xs text-red-400">
                {t('watchdog.fallbackBlockedBySilence', 'Cannot save a silent fallback while the Silence Detection sensor is enabled.')}
              </div>
            )}

            {zmqEligibility.silentStatus === 'info_muted' && (
              <div className="p-3 rounded-xl bg-amber-500/10 border border-amber-500/30 text-xs text-[var(--text-primary)]">
                {t('watchdog.fallbackInfoMuted', 'Selected fallback provides no audio track. Since Silence Detection is off, FFmpeg will inject a silent track (anullsrc) automatically to maintain A+V continuity.')}
              </div>
            )}

            {zmqEligibility.selfCollision && (
              <div className="p-3 rounded-xl bg-red-500/15 border border-red-500/40 text-xs text-red-400">
                {t('watchdog.fallbackSelfCollision', 'Fallback cannot reuse the same physical input device as the primary source ({{device}}).', {
                  device: zmqEligibility.selfCollision,
                })}
              </div>
            )}

            <div className="glass-card p-4 !rounded-2xl">
              <InputSourcePanel
                label={t('watchdog.fallbackInput1Label', 'Fallback Source (Emergency Continuity)')}
                accentColor="#22d3ee"
                config={config.fallback_input?.input1 || { type: 'file', path: '' }}
                allowedTypes={getAllowedFallbackTypes(config.has_video, config.has_audio)}
                onChange={(nextIn1) =>
                  setConfig(prev => ({
                    ...prev,
                    fallback_input: {
                      use_secondary_input: prev.fallback_input?.use_secondary_input ?? false,
                      input1: nextIn1,
                      input2: prev.fallback_input?.input2 || { type: 'pipewire' },
                    },
                  }))
                }
                systemCapabilities={systemCapabilities}
                ffmpegBuildId={config.ffmpeg_build_id}
                selectedDecklinkSdkVersion={selectedDecklinkSdkVersion}
                selectedBuildHasDecklink={selectedBuildHasDecklink}
                idPrefix="fallback_input1"
                storages={storages}
                currentProcessId={initialConfig?.id}
                isTask={isTask}
                scheduleType={config.schedule_type}
                scheduleCron={config.schedule_cron}
                broadcastStandard={broadcastStandard}
                defaultDecklinkFormat={defaultDecklinkFormat}
              />
            </div>

            {config.has_video && config.has_audio && (
              <div className="flex items-center gap-3 px-2">
                <label htmlFor="process-fallback-use-secondary" className="flex items-center gap-3 cursor-pointer group">
                  <input
                    type="checkbox"
                    id="process-fallback-use-secondary"
                    checked={Boolean(config.fallback_input?.use_secondary_input)}
                    onChange={e =>
                      setConfig(prev => ({
                        ...prev,
                        fallback_input: {
                          use_secondary_input: e.target.checked,
                          input1: prev.fallback_input?.input1 || { type: 'file', path: '' },
                          input2: prev.fallback_input?.input2 || { type: 'pipewire' },
                        },
                      }))
                    }
                    className="w-4 h-4 accent-cyan-400"
                  />
                  <span className="text-xs font-bold uppercase tracking-wider text-text-secondary group-hover:text-[var(--text-primary)] transition-colors">
                    {t('watchdog.fallbackUseSecondaryAudio', 'Use separate audio source for Fallback (e.g. still image + PipeWire audio)')}
                  </span>
                </label>
              </div>
            )}

            {config.has_video && config.has_audio && config.fallback_input?.use_secondary_input && (
              <div className="glass-card p-4 !rounded-2xl animate-in fade-in slide-in-from-top-2 duration-300">
                <InputSourcePanel
                  label={t('watchdog.fallbackInput2Label', 'Fallback Secondary Audio Source')}
                  accentColor="#60a5fa"
                  config={config.fallback_input?.input2 || { type: 'pipewire' }}
                  allowedTypes={getAllowedFallbackSecondaryAudioTypes()}
                  onChange={(nextIn2) =>
                    setConfig(prev => ({
                      ...prev,
                      fallback_input: {
                        use_secondary_input: true,
                        input1: prev.fallback_input?.input1 || { type: 'file', path: '' },
                        input2: nextIn2,
                      },
                    }))
                  }
                  systemCapabilities={systemCapabilities}
                  ffmpegBuildId={config.ffmpeg_build_id}
                  selectedDecklinkSdkVersion={selectedDecklinkSdkVersion}
                  selectedBuildHasDecklink={selectedBuildHasDecklink}
                  idPrefix="fallback_input2"
                  storages={storages}
                  currentProcessId={initialConfig?.id}
                  isTask={isTask}
                  scheduleType={config.schedule_type}
                  scheduleCron={config.schedule_cron}
                  broadcastStandard={broadcastStandard}
                  defaultDecklinkFormat={defaultDecklinkFormat}
                />
              </div>
            )}
            </fieldset>
          </div>
        )}

        {/* ═══ ENCODING SECTION ═══ */}
        {activeSection === 'encoding' && (
          <div className="space-y-4 animate-in fade-in duration-300">
            {config.has_video && (
              <div className="glass-card p-4 !rounded-2xl">
                <VideoCodecPanel
                  codecId={config.video_codec_id}
                  params={config.video_codec_params}
                  buildOptions={selectedBuildOptions}
                  systemCapabilities={systemCapabilities}
                  outputType={config.output.type}
                  inputType={config.input1?.type}
                  onChange={handleVideoCodecChange}
                />
              </div>
            )}
            {config.has_audio && (
              <div className="glass-card p-4 !rounded-2xl">
                <AudioCodecPanel
                  codecId={config.audio_codec_id}
                  params={config.audio_codec_params}
                  buildOptions={selectedBuildOptions}
                  outputType={config.output.type}
                  inputType={config.use_secondary_input ? config.input2?.type : config.input1?.type}
                  systemCapabilities={systemCapabilities || undefined}
                  onChange={handleAudioCodecChange}
                />
              </div>
            )}
            {!config.has_video && !config.has_audio && (
              <div className="text-center py-12 text-text-secondary text-sm italic">
                Enable at least one stream (Video or Audio) to configure encoding.
              </div>
            )}
          </div>
        )}

        {/* ═══ FILTERS SECTION ═══ */}
        {activeSection === 'filters' && (
          <FiltersFormSection
            hasVideo={config.has_video}
            hasAudio={config.has_audio}
            scale={config.filters.scale}
            framerate={config.filters.framerate}
            deinterlace={config.filters.deinterlace}
            highpass={config.filters.highpass}
            lowpass={config.filters.lowpass}
            equalizer={config.filters.equalizer}
            compressor={config.filters.compressor}
            limiter={config.filters.limiter}
            volume={config.filters.volume}
            aresample={config.filters.aresample}
            overlays={config.filters.overlays || EMPTY_ARRAY}
            hwaccel={config.input1.hwaccel || 'none'}
            isVram={
              config.input1.hwaccel_output_format !== '' &&
              config.input1.hwaccel_output_format !== 'system' &&
              config.input1.hwaccel_output_format !== undefined
            }
            systemCapabilities={systemCapabilities}
            onChange={handleFiltersChange}
            videoCodecId={config.video_codec_id}
            audioCodecId={config.audio_codec_id}
            storages={storages}
          />
        )}

        {/* ═══ OUTPUT SECTION ═══ */}
        {activeSection === 'output' && (
          <div className="animate-in fade-in duration-300">
            <div className="glass-card p-4 !rounded-2xl">
              <DestinationPanel
                config={config.output}
                hasVideo={config.has_video}
                hasAudio={config.has_audio}
                onChange={handleOutputChange}
                systemCapabilities={systemCapabilities}
                selectedDecklinkSdkVersion={selectedDecklinkSdkVersion}
                selectedBuildHasDecklink={selectedBuildHasDecklink}
                validationErrors={validationErrors}
                validationWarnings={localValidationWarnings}
                storages={storages}
                codecConfig={{
                  vcodec: config.video_codec_id,
                  video_params: config.video_codec_params,
                  acodec: config.audio_codec_id,
                  audio_params: config.audio_codec_params,
                }}
                currentProcessId={initialConfig?.id}
                isTask={isTask}
                scheduleType={config.schedule_type}
                scheduleCron={config.schedule_cron}
                durationType={config.duration_type}
                durationSeconds={config.duration_seconds}
                broadcastStandard={broadcastStandard}
                defaultDecklinkFormat={defaultDecklinkFormat}
              />
            </div>
          </div>
        )}

        {/* ═══ WATCHDOG SECTION ═══ */}
        {!isTask && activeSection === 'watchdog' && (
          <div className="space-y-4 animate-in fade-in duration-300">
            <WatchdogFormSection
              watchdog_enabled={config.watchdog_enabled}
              watchdog_retries={config.watchdog_retries}
              watchdog_circuit_breaker={config.watchdog_circuit_breaker ?? true}
              watchdog_min_speed={config.watchdog_min_speed}
              watchdog_min_speed_duration={config.watchdog_min_speed_duration}
              watchdog_max_memory_mb={config.watchdog_max_memory_mb}
              watchdog_max_memory_duration={config.watchdog_max_memory_duration}
              onLifecycleChange={handleLifecycleOrSchedulingChange}
              signal_watchdog={config.signal_watchdog || DEFAULT_SIGNAL_WATCHDOG}
              onSignalWatchdogChange={handleSignalWatchdogChange}
              hasVideo={config.has_video}
              hasAudio={config.has_audio}
              isVideoCopy={config.video_codec_id === 'copy'}
              isAudioCopy={config.audio_codec_id === 'copy'}
              isHardwareVideoCodec={['h264_vaapi', 'hevc_vaapi', 'h264_nvenc', 'hevc_nvenc', 'h264_qsv', 'hevc_qsv'].includes(config.video_codec_id)}
              availableServices={existingConfigs.filter((x: any) => !x.is_task)}
              currentProcessId={initialConfig?.id ?? null}
              zmqEligibility={zmqEligibility}
              hasConfiguredFallback={hasConfiguredFallback}
              onClearFallback={() =>
                setConfig(prev => ({
                  ...prev,
                  fallback_input: { use_secondary_input: false, input1: { type: 'file', path: '' }, input2: { type: 'pipewire' } },
                }))
              }
            />
          </div>
        )}

        {/* ═══ SYSTEM & WATCHDOG SECTION ═══ */}
        {activeSection === 'system' && (
          <div className="space-y-4 animate-in fade-in duration-300">
            {/* ── Transcode Flow Diagram in General Section ── */}
            {config.has_video && (
              <ResourcePipelineDiagram
                hwaccel={config.input1.hwaccel || 'none'}
                isVram={
                  config.input1.hwaccel_output_format !== '' &&
                  config.input1.hwaccel_output_format !== 'system' &&
                  config.input1.hwaccel_output_format !== undefined
                }
                codecId={config.video_codec_id}
                audioCodecId={config.audio_codec_id}
                hasCpuFilters={!!((config.filters.overlays && config.filters.overlays.length > 0) || (!isTask && config.signal_watchdog?.enabled !== false && (config.signal_watchdog?.black_enabled || config.signal_watchdog?.freeze_enabled)))}
                inputType={config.input1.type}
                outputType={config.output.type}
                filters={config.filters}
                hasVideo={config.has_video}
                hasAudio={config.has_audio}
                hasZmqFallback={!isTask && isZmqFallbackActive(config.signal_watchdog, config.fallback_input)}
              />
            )}

            <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
              {isTask ? (
                <SchedulingFormSection
                  is_active={config.is_active}
                  schedule_type={config.schedule_type}
                  schedule_cron={config.schedule_cron}
                  schedule_datetime={config.schedule_datetime}
                  duration_type={config.duration_type}
                  duration_seconds={config.duration_seconds}
                  duration_end_time={config.duration_end_time}
                  retry_max={config.retry_max}
                  retry_delay={config.retry_delay}
                  allow_auto_start_deps={config.allow_auto_start_deps}
                  allow_auto_stop_deps={config.allow_auto_stop_deps}
                  onChange={handleLifecycleOrSchedulingChange}
                />
              ) : (
                <LifecycleFormSection
                  auto_start={config.auto_start}
                  startup_order={config.startup_order}
                  startup_delay={config.startup_delay}
                  debug_mode={config.debug_mode}
                  log_storage_id={config.log_storage_id}
                  logsStorages={storages.filter((s: any) => s.type === 'logs')}
                  allow_auto_start_deps={config.allow_auto_start_deps}
                  allow_auto_stop_deps={config.allow_auto_stop_deps}
                  haManagedBoot={Boolean(config.ha_enabled) && (config.ha_policy || 'master_only') === 'master_only'}
                  onChange={handleLifecycleOrSchedulingChange}
                />
              )}

              {!isTask && (
                <ServiceHaSection
                  API=""
                  haEnabled={Boolean(config.ha_enabled)}
                  haTriggerKey={config.ha_trigger_key || ''}
                  haPolicy={config.ha_policy || 'master_only'}
                  haCriticalForHealth={Boolean(config.ha_critical_for_health)}
                  autoStart={config.auto_start}
                  outputConfig={config.output}
                  selectedBuild={selectedBuild || null}
                  onChange={handleLifecycleOrSchedulingChange}
                />
              )}

              <AdvancedFlagsFormSection
                inputType={config.input1.type}
                outputType={config.output.type}
                isTask={isTask}
                realtime={config.filters.advanced.realtime}
                stream_loop={config.filters.advanced.stream_loop}
                threads={config.filters.advanced.threads}
                probesize={config.filters.advanced.probesize}
                thread_queue_size={config.filters.advanced.thread_queue_size}
                enable_preview={config.filters.advanced.enable_preview}
                flush_packets={config.filters.advanced.flush_packets}
                inputThreadQueueUnsupported={isFfmpeg9Plus}
                onChange={handleAdvancedFlagsChange}
              />
            </div>
          </div>
        )}
      </div>

      {/* ── Sticky footer ── */}
      <div className="flex gap-3 pt-3 mt-2.5 border-t border-white/5 flex-shrink-0">
        <button
          onClick={onCancel}
          className="flex-1 py-2 bg-white/5 border border-white/10 rounded-lg font-bold hover:bg-white/10 transition-all uppercase tracking-widest text-xs"
        >
          {t('common.cancel', 'Cancel')}
        </button>
        <button
          onClick={handlePreview}
          disabled={isPreviewing}
          className="flex-1 py-2 bg-blue-500/20 text-blue-400 border border-blue-500/30 rounded-lg font-bold hover:bg-blue-500/30 transition-all uppercase tracking-widest text-xs"
        >
          {isPreviewing ? t('common.waiting', 'Wait...') : t('form.previewCli', 'Preview CLI')}
        </button>
        <button
          onClick={handleSubmit}
          disabled={config.output.type === 'hls' && config.output.hls_method === 'local' && storages.filter((s: any) => s.type === 'hls').length === 0}
          className={`flex-1 py-2 rounded-lg font-black transition-all uppercase tracking-widest text-xs shadow-xl ${
            config.output.type === 'hls' && config.output.hls_method === 'local' && storages.filter((s: any) => s.type === 'hls').length === 0
              ? 'bg-neutral-800 text-neutral-550 cursor-not-allowed border border-neutral-700/50 shadow-none opacity-50'
              : 'bg-brand-lime text-black hover:scale-[1.02] active:scale-[0.98] shadow-brand-lime/20'
          }`}
        >
          {initialConfig ? t('common.save', 'Save Changes') : (isTask ? t('form.createTask', 'Create Task') : t('form.deployService', 'Deploy Service'))}
        </button>
        {initialConfig && onSaveAs && (
          <button
            onClick={handleSaveAs}
            disabled={config.output.type === 'hls' && config.output.hls_method === 'local' && storages.filter((s: any) => s.type === 'hls').length === 0}
            className={`flex-1 py-2 rounded-lg font-bold transition-all uppercase tracking-widest text-xs ${
              config.output.type === 'hls' && config.output.hls_method === 'local' && storages.filter((s: any) => s.type === 'hls').length === 0
                ? 'bg-neutral-800 text-neutral-550 cursor-not-allowed border border-neutral-700/50 opacity-50'
                : 'bg-brand-orange/20 text-brand-orange border border-brand-orange/30 hover:bg-brand-orange/30'
            }`}
          >
            {t('form.saveAsNew', 'Save as New')}
          </button>
        )}
      </div>

      {/* ── Preview Modal ── */}
      {previewCmd && (
        <PreviewCmdModal
          previewCmd={previewCmd}
          onClose={() => setPreviewCmd(null)}
        />
      )}
    </div>
  );
};

export default ProcessConfigForm;
