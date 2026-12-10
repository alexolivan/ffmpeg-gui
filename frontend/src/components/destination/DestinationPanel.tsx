import React from 'react';
import { useTranslation } from 'react-i18next';
import type { SystemCapabilities } from '../codec/codecRegistry';
import {
  type BroadcastStandard,
  getDecklinkOutputSpecForCode,
  orderDecklinkFormatOptions,
} from '../../utils/broadcastStandard';
import {
  evaluateCodecRecipeStatus,
  getFileContainerAudioPolicy,
  resolveEffectiveFileContainer,
} from '../../utils/codecRecipeEvaluator';
import { HlsVariantsForm, type HlsVariant } from './HlsVariantsForm';
import { ShieldIcon } from '../Icons';
import { useTelemetry } from '../../context/TelemetryContext';
import { SearchableSelect, type SelectOption } from '../common/SearchableSelect';
import { PhysicalDeviceUsageBanner } from '../common/PhysicalDeviceUsageBanner';
import { usePhysicalDeviceBindings } from '../../hooks/usePhysicalDeviceBindings';
import {
  evaluateDecklinkSdkCompatibility,
  evaluatePhysicalDeviceUsage,
  findAlsaDeviceCapability,
  formatDecklinkDeviceLabel,
  formatPhysicalDeviceOptionSuffix,
  pickFirstAvailableAlsaDevice,
  resolveDecklinkOptionValue,
  summarizeAlsaCardAvailability,
  type DecklinkDeviceCapability,
} from '../../utils/physicalDeviceUsage';
import { MediaLibraryIcon } from '../Icons';
import { MediaPickerModal } from '../modals/MediaPickerModal';
import {
  RECORDING_CONTAINERS_AUDIO,
  RECORDING_CONTAINERS_VIDEO,
  SEGMENT_DURATION_PRESETS,
  buildOutputPatternPreview,
  estimateCronIntervalSeconds,
  formatWallclockBoundaryExamples,
  isValidWallclockSegmentDuration,
} from '../../utils/mediaHelpers';

const buildOutputProviderOptions = (
  localList: any[],
  remoteList: Array<{ peer: any; svc: any }>,
  localGroupLabel: string,
  remoteGroupLabel: string,
  formatLocalLabel: (p: any) => string
): SelectOption[] => [
  ...localList.map((p) => ({
    value: String(p.id),
    label: formatLocalLabel(p),
    group: localGroupLabel,
  })),
  ...remoteList.map(({ peer, svc }) => ({
    value: `peer:${peer.id}:${svc.id}`,
    label: `${svc.name} @ ${peer.name} (${peer.status === 'online' ? `${peer.latency_ms || 0}ms` : 'offline'})`,
    group: remoteGroupLabel,
  })),
];

const getHubVirtualSinks = (hub: any): any[] => {
  const nested = hub?.config?.pipewire_config?.virtual_sinks;
  const root = hub?.config?.virtual_sinks;
  if (Array.isArray(nested) && nested.length > 0) return nested;
  if (Array.isArray(root) && root.length > 0) return root;
  return Array.isArray(nested) ? nested : (Array.isArray(root) ? root : []);
};

export interface OutputConfig {
  type: string;
  host?: string;
  port?: string;
  path?: string;
  url?: string;
  mode?: string;
  latency?: number;
  container?: string;
  rtsp_transport?: 'tcp' | 'udp';
  icecast_mount?: string;
  icecast_password?: string;
  device?: string;
  device_label?: string;
  format_code?: string;
  video_size?: string;
  framerate?: string;
  hls_method?: string;
  hls_time?: number;
  hls_list_size?: number;
  hls_delete_segments?: boolean;
  headers?: string;
  hls_abr_enabled?: boolean;
  hls_stream_name?: string;
  variants?: HlsVariant[];
  muxrate?: string;
  service_provider?: string;
  service_name?: string;
  transport_stream_id?: string;
  original_network_id?: string;
  service_id?: string;
  pkt_size?: number;
  streamid?: string;
  media_source_mode?: 'managed' | 'manual';
  media_folder_id?: number | null;
  filename_prefix?: string;
  segment_duration_seconds?: number;
  align_to_clock?: boolean;
  max_segments?: number;
  output_collision_mode?: 'timestamp' | 'overwrite';
  storage_id?: number | null;
  relative_path?: string;
  provider_service_id?: number | null;
  mediamtx_mode?: boolean;
  path_id?: string;
  auth_user?: string;
  auth_pass?: string;
  publish_user?: string;
  publish_pass?: string;
  read_user?: string;
  read_pass?: string;
  passphrase?: string;
  pbkeylen?: number | string;
  stream_action?: string;
  service_target?: string;
  mediamtx_target_type?: 'local' | 'remote' | 'managed' | 'external';
  peer_node_id?: number | null;
  peer_service_id?: number | null;
  icecast_mode?: 'local' | 'remote' | 'managed' | 'external';
  icecast_username?: string;
  ice_name?: string;
  ice_genre?: string;
  ice_description?: string;
  ice_url?: string;
  ice_public?: boolean;
  legacy_icecast?: boolean;
  tls?: boolean;
  sink_id?: string;
  pipewire_service_id?: number | null;
}

export const isLegacyIcecastStr = (versionStr?: string | null): boolean => {
  if (!versionStr) return false;
  const m = String(versionStr).match(/(\d+)\.(\d+)/);
  if (m) {
    const major = parseInt(m[1], 10);
    const minor = parseInt(m[2], 10);
    if (major < 2 || (major === 2 && minor < 4)) {
      return true;
    }
  }
  return String(versionStr).toLowerCase().includes('legacy');
};

interface DestinationPanelProps {
  config: OutputConfig;
  hasVideo: boolean;
  hasAudio: boolean;
  onChange: (config: OutputConfig) => void;
  systemCapabilities?: SystemCapabilities;
  selectedDecklinkSdkVersion?: string | null;
  selectedBuildHasDecklink?: boolean | null;
  validationErrors?: Record<string, string>;
  validationWarnings?: Record<string, string>;
  storages?: any[];
  codecConfig?: any;
  currentProcessId?: number | string | null;
  isTask?: boolean;
  scheduleType?: string;
  scheduleCron?: string;
  durationType?: string;
  durationSeconds?: number;
  broadcastStandard?: BroadcastStandard;
  defaultDecklinkFormat?: string;
}

const OUTPUT_TYPES = [
  { value: 'udp', labelKey: 'destinations.types.udp', label: 'UDP Multicast (MPEG-TS)', requiresVideo: false },
  { value: 'srt', labelKey: 'destinations.types.srt', label: 'SRT Stream', requiresVideo: false },
  { value: 'rtsp', labelKey: 'destinations.types.rtsp', label: 'RTSP Stream (MediaMTX / TCP)', requiresVideo: false },
  { value: 'rtmp', labelKey: 'destinations.types.rtmp', label: 'RTMP / RTMPS Push', requiresVideo: true },
  { value: 'whip', labelKey: 'destinations.types.whip', label: 'WHIP Push (WebRTC)', requiresVideo: false },
  { value: 'ndi', labelKey: 'destinations.types.ndi', label: 'NDI Output', requiresVideo: true },
  { value: 'decklink', labelKey: 'destinations.types.decklink', label: 'Blackmagic Decklink Output', requiresVideo: true },
  { value: 'file', labelKey: 'destinations.types.file', label: 'Local Recording', requiresVideo: false },
  { value: 'icecast', labelKey: 'destinations.types.icecast', label: 'Icecast2 (Audio Stream)', requiresVideo: false },
  { value: 'alsa', labelKey: 'destinations.types.alsa', label: 'ALSA Audio Device', requiresVideo: false },
  { value: 'pipewire', labelKey: 'destinations.types.pipewire', label: 'PipeWire Audio Hub', requiresVideo: false },
  { value: 'rtp', labelKey: 'destinations.types.rtp', label: 'RTP Stream', requiresVideo: false },
  { value: 'hls', labelKey: 'destinations.types.hls', label: 'HLS Live Streaming', requiresVideo: false },
];

const CONTAINERS = [
  { value: 'mp4', label: 'MP4' },
  { value: 'mkv', label: 'MKV (Matroska)' },
  { value: 'mov', label: 'MOV (QuickTime)' },
  { value: 'ts', label: 'MPEG-TS' },
];

const AUDIO_TASK_CONTAINERS = [
  { value: 'mp3', label: 'MP3' },
  { value: 'ogg', label: 'OGG' },
  { value: 'flac', label: 'FLAC (Lossless)' },
  { value: 'aac', label: 'AAC' },
  { value: 'mka', label: 'MKA (Matroska Audio)' },
  { value: 'wav', label: 'WAV (PCM)' },
];

const destinationCache: {
  decklinkDevices: string[] | null;
  decklinkDeviceDetails: Record<string, DecklinkDeviceCapability>;
  decklinkFormats: Record<string, any[]>;
  alsaPlaybackDevices?: any[] | null;
  alsaHierarchicalCards?: any[] | null;
} = {
  decklinkDevices: null,
  decklinkDeviceDetails: {},
  decklinkFormats: {},
  alsaPlaybackDevices: null,
  alsaHierarchicalCards: null,
};

const DestinationPanel: React.FC<DestinationPanelProps> = ({
  config,
  hasVideo,
  hasAudio,
  onChange,
  systemCapabilities,
  selectedDecklinkSdkVersion = null,
  selectedBuildHasDecklink = null,
  validationErrors,
  validationWarnings,
  storages = [],
  codecConfig,
  currentProcessId,
  isTask = false,
  scheduleType = 'manual',
  scheduleCron = '',
  durationType = 'input_dependent',
  durationSeconds = 60,
  broadcastStandard = '50hz',
  defaultDecklinkFormat = '',
}) => {
  const { t } = useTranslation();
  const decklinkAvailable = systemCapabilities?.decklink?.available ?? true;
  const avahiAvailable = systemCapabilities?.avahi?.available ?? true;

  let filteredOutputTypes = OUTPUT_TYPES;
  if (!decklinkAvailable) {
    filteredOutputTypes = filteredOutputTypes.filter(t => t.value !== 'decklink');
  }

  const availableTypes = filteredOutputTypes.filter(t => {
    if (t.requiresVideo && !hasVideo) return false;
    if (t.value === 'icecast' && !hasAudio) return false;
    if (t.value === 'alsa' && !hasAudio) return false;
    if (t.value === 'pipewire' && !hasAudio) return false;
    return true;
  });

  const update = (patch: Partial<OutputConfig>) => {
    onChange({ ...config, ...patch });
  };

  const [devices, setDevices] = React.useState<string[]>([]);
  const [decklinkDeviceDetails, setDecklinkDeviceDetails] = React.useState<Record<string, DecklinkDeviceCapability>>(
    destinationCache.decklinkDeviceDetails || {}
  );
  const [showMediaFolderPicker, setShowMediaFolderPicker] = React.useState(false);
  const [loadingDevices, setLoadingDevices] = React.useState(false);
  const [manualDeviceMode, setManualDeviceMode] = React.useState(false);

  const resolvedDecklinkValue = React.useMemo(
    () =>
      config.type === 'decklink'
        ? resolveDecklinkOptionValue(config.device, devices, decklinkDeviceDetails)
        : '',
    [config.type, config.device, devices, decklinkDeviceDetails]
  );
  const effectiveDecklinkKey = resolvedDecklinkValue || config.device || '';

  const [alsaDevices, setAlsaDevices] = React.useState<any[]>([]);
  const [alsaCards, setAlsaCards] = React.useState<any[]>([]);
  const [selectedCardId, setSelectedCardId] = React.useState<string | number>('');
  const [loadingAlsaDevices, setLoadingAlsaDevices] = React.useState(false);
  const [manualAlsaMode, setManualAlsaMode] = React.useState(false);

  React.useEffect(() => {
    if (config.type !== 'decklink') return;
    let active = true;

    if (destinationCache.decklinkDevices !== null) {
      setDevices(destinationCache.decklinkDevices);
      setDecklinkDeviceDetails(destinationCache.decklinkDeviceDetails || {});
      if (destinationCache.decklinkDevices.length > 0) {
        const resolved = resolveDecklinkOptionValue(
          config.device,
          destinationCache.decklinkDevices,
          destinationCache.decklinkDeviceDetails || {}
        );
        if (!resolved && config.device) {
          setManualDeviceMode(true);
        }
      }
      return;
    }

    const fetchDevices = async () => {
      setLoadingDevices(true);
      try {
        const res = await fetch('/decklink/devices');
        if (!res.ok) throw new Error("Failed to fetch");
        const data = await res.json();
        const outputs = data.outputs || [];
        const details = data.device_details || {};
        destinationCache.decklinkDevices = outputs;
        destinationCache.decklinkDeviceDetails = details;
        if (active) {
          setDevices(outputs);
          setDecklinkDeviceDetails(details);
          if (outputs.length > 0) {
            const resolved = resolveDecklinkOptionValue(config.device, outputs, details);
            if (!resolved && config.device) {
              setManualDeviceMode(true);
            }
          }
        }
      } catch (err) {
        console.error("Error fetching decklink devices:", err);
      } finally {
        if (active) setLoadingDevices(false);
      }
    };
    fetchDevices();
    return () => { active = false; };
  }, [config.type]);

  const [formats, setFormats] = React.useState<any[]>([]);
  const [loadingFormats, setLoadingFormats] = React.useState(false);

  React.useEffect(() => {
    if (config.type !== 'decklink' || !effectiveDecklinkKey || manualDeviceMode) {
      setFormats([]);
      return;
    }
    let active = true;

    const cacheKey = effectiveDecklinkKey;
    if (destinationCache.decklinkFormats[cacheKey] !== undefined) {
      setFormats(destinationCache.decklinkFormats[cacheKey]);
      return;
    }

    const fetchFormats = async () => {
      setLoadingFormats(true);
      try {
        const res = await fetch(`/decklink/formats?device=${encodeURIComponent(effectiveDecklinkKey)}`);
        if (!res.ok) throw new Error("Failed to fetch formats");
        const data = await res.json();
        const formatsList = data || [];
        destinationCache.decklinkFormats[cacheKey] = formatsList;
        if (active) {
          setFormats(formatsList);
        }
      } catch (err) {
        console.error("Error fetching formats:", err);
        if (active) setFormats([]);
      } finally {
        if (active) setLoadingFormats(false);
      }
    };
    fetchFormats();
    return () => { active = false; };
  }, [config.type, effectiveDecklinkKey, manualDeviceMode]);

  const fetchAlsaPlayback = React.useCallback(async (force = false) => {
    const hasCache =
      !force &&
      destinationCache.alsaHierarchicalCards !== null &&
      destinationCache.alsaHierarchicalCards !== undefined;

    if (hasCache && destinationCache.alsaHierarchicalCards) {
      setAlsaCards(destinationCache.alsaHierarchicalCards);
      const cachedDevs: any[] = [];
      destinationCache.alsaHierarchicalCards.forEach((c: any) => {
        if (Array.isArray(c.devices)) cachedDevs.push(...c.devices);
      });
      setAlsaDevices(cachedDevs);
    } else {
      setLoadingAlsaDevices(true);
    }

    try {
      const res = await fetch('/alsa/playback-devices-hierarchical');
      if (!res.ok) throw new Error("Failed to fetch hierarchical ALSA playback devices");
      const cardsList = await res.json();
      const hierarchical = Array.isArray(cardsList) ? cardsList : [];
      destinationCache.alsaHierarchicalCards = hierarchical;
      setAlsaCards(hierarchical);
      const allDevs: any[] = [];
      hierarchical.forEach((c: any) => {
        if (Array.isArray(c.devices)) allDevs.push(...c.devices);
      });
      destinationCache.alsaPlaybackDevices = allDevs;
      setAlsaDevices(allDevs);
    } catch (err) {
      if (!hasCache) {
        console.error("Error fetching ALSA playback devices:", err);
        // Fallback to flat /alsa/playback-devices
        try {
          const fallbackRes = await fetch('/alsa/playback-devices');
          if (fallbackRes.ok) {
            const flatList = await fallbackRes.json();
            setAlsaDevices(flatList || []);
            // Synthesize cards from flat list if hierarchical failed
            const cardsDict: Record<number, any> = {};
            (flatList || []).forEach((d: any) => {
              const m = String(d.device || '').match(/hw:(\d+)/);
              const cardId = m ? parseInt(m[1], 10) : 0;
              if (!cardsDict[cardId]) {
                const cardName = (d.name || `Card ${cardId}`).split(' - ')[0];
                cardsDict[cardId] = {
                  card_id: cardId,
                  card_name: cardName,
                  card_label: `${cardName} [Card ${cardId}]`,
                  devices: []
                };
              }
              cardsDict[cardId].devices.push(d);
            });
            const synthesizedCards = Object.values(cardsDict);
            destinationCache.alsaHierarchicalCards = synthesizedCards;
            setAlsaCards(synthesizedCards);
          }
        } catch (fbErr) {
          console.error("Fallback ALSA playback query also failed:", fbErr);
        }
      }
    } finally {
      if (!hasCache) {
        setLoadingAlsaDevices(false);
      }
    }
  }, []);

  React.useEffect(() => {
    if (config.type !== 'alsa') return;
    fetchAlsaPlayback(false);
  }, [config.type, fetchAlsaPlayback]);

  // Initial detection of manual vs assisted mode when loading or switching to ALSA
  const alsaInitializedRef = React.useRef(false);
  React.useEffect(() => {
    if (config.type !== 'alsa') {
      alsaInitializedRef.current = false;
      return;
    }
    if (alsaInitializedRef.current) return;
    if (alsaCards.length === 0 && alsaDevices.length === 0) return;

    alsaInitializedRef.current = true;
    const curDev = (config.device || '').trim();
    if (!curDev || curDev === 'default') {
      setSelectedCardId('__default__');
      setManualAlsaMode(false);
      return;
    }

    const matchedCap = findAlsaDeviceCapability(curDev, alsaCards);
    if (matchedCap && matchedCap.card_index !== undefined && matchedCap.card_index !== null) {
      setSelectedCardId(matchedCap.card_index);
      setManualAlsaMode(false);
      return;
    }

    const matchedCard = alsaCards.find(c => (c.devices || []).some((d: any) => d.device === curDev));
    if (matchedCard) {
      setSelectedCardId(matchedCard.card_id);
      setManualAlsaMode(false);
    } else {
      setManualAlsaMode(true);
    }
  }, [config.type, alsaCards, alsaDevices]);

  // Synchronize selectedCardId with current config.device without overriding manual mode
  React.useEffect(() => {
    if (config.type !== 'alsa') return;
    const curDev = (config.device || '').trim();
    if (!curDev || curDev === 'default') {
      setSelectedCardId('__default__');
      return;
    }
    const matchedCap = findAlsaDeviceCapability(curDev, alsaCards);
    if (matchedCap && matchedCap.card_index !== undefined && matchedCap.card_index !== null) {
      setSelectedCardId(matchedCap.card_index);
      return;
    }
    for (const card of alsaCards) {
      const match = (card.devices || []).some((d: any) => d.device === curDev);
      if (match) {
        setSelectedCardId(card.card_id);
        return;
      }
    }
  }, [config.type, config.device, alsaCards]);

  const [providers, setProviders] = React.useState<any[]>([]);
  const [remotePeers, setRemotePeers] = React.useState<any[]>([]);

  React.useEffect(() => {
    let active = true;
    fetch('/api/dependencies/providers')
      .then(res => res.ok ? res.json() : [])
      .then(data => {
        if (active) setProviders(data || []);
      })
      .catch(() => {
        if (active) setProviders([]);
      });

    fetch('/api/peers/remote-nodes')
      .then(res => res.ok ? res.json() : [])
      .then(data => {
        if (active) setRemotePeers(data || []);
      })
      .catch(() => {
        if (active) setRemotePeers([]);
      });

    return () => { active = false; };
  }, []);

  // Resource collision locks tracking
  const { resourceLocks: localResourceLocks } = useTelemetry();
  const [remoteResourceLocks, setRemoteResourceLocks] = React.useState<any[]>([]);
  const physicalBindings = usePhysicalDeviceBindings(config.type === 'decklink' || config.type === 'alsa');
  const selectedDecklinkCapability = React.useMemo(
    () => (config.type === 'decklink' && effectiveDecklinkKey ? decklinkDeviceDetails[effectiveDecklinkKey] || null : null),
    [config.type, effectiveDecklinkKey, decklinkDeviceDetails]
  );
  const selectedDecklinkEvaluation = React.useMemo(
    () =>
      config.type === 'decklink'
        ? evaluatePhysicalDeviceUsage(
            physicalBindings,
            'decklink',
            effectiveDecklinkKey,
            'output',
            currentProcessId,
            isTask,
            selectedDecklinkCapability
          )
        : null,
    [physicalBindings, config.type, effectiveDecklinkKey, currentProcessId, isTask, selectedDecklinkCapability]
  );

  const decklinkSdkCompat = React.useMemo(
    () =>
      config.type === 'decklink'
        ? evaluateDecklinkSdkCompatibility(
            selectedDecklinkSdkVersion,
            systemCapabilities?.decklink?.driver_version,
            selectedBuildHasDecklink
          )
        : null,
    [config.type, selectedDecklinkSdkVersion, systemCapabilities?.decklink?.driver_version, selectedBuildHasDecklink]
  );

  const selectedAlsaCapability = React.useMemo(
    () => (config.type === 'alsa' ? findAlsaDeviceCapability(config.device, alsaCards) : null),
    [config.type, config.device, alsaCards]
  );

  const selectedAlsaEvaluation = React.useMemo(
    () =>
      config.type === 'alsa'
        ? evaluatePhysicalDeviceUsage(
            physicalBindings,
            'alsa',
            config.device,
            'output',
            currentProcessId,
            isTask,
            selectedAlsaCapability
          )
        : null,
    [physicalBindings, config.type, config.device, currentProcessId, isTask, selectedAlsaCapability]
  );

  const selectedAlsaLabel = React.useMemo(() => {
    if (selectedAlsaCapability?.name && selectedAlsaCapability?.device) {
      return `${selectedAlsaCapability.name} (${selectedAlsaCapability.device})`;
    }
    return String(config.device ?? '');
  }, [selectedAlsaCapability, config.device]);

  React.useEffect(() => {
    if (!config.peer_node_id) {
      setRemoteResourceLocks([]);
      return;
    }
    let active = true;
    const params = new URLSearchParams();
    params.set('peer_node_id', String(config.peer_node_id));
    if (config.peer_service_id) {
      params.set('service_id', String(config.peer_service_id));
    }
    const qs = params.toString() ? `?${params.toString()}` : '';
    fetch(`/api/resources/locks${qs}`)
      .then(res => (res.ok ? res.json() : { locks: [] }))
      .then(data => {
        if (active) setRemoteResourceLocks(data.locks || []);
      })
      .catch(() => {
        if (active) setRemoteResourceLocks([]);
      });

    return () => {
      active = false;
    };
  }, [config.peer_node_id, config.peer_service_id]);

  const resourceLocks = config.peer_node_id ? remoteResourceLocks : localResourceLocks;

  const getResourceLock = (serviceType: 'icecast' | 'mediamtx', pathOrMount: string) => {
    if (!pathOrMount) return null;
    const cleanPath = pathOrMount.trim();
    return resourceLocks.find(l => {
      if (l.service_type !== serviceType && l.service_type !== 'generic') return false;
      const lockPath = l.resource_path;
      const pathMatch = lockPath === cleanPath ||
        (serviceType === 'icecast' && (lockPath === (cleanPath.startsWith('/') ? cleanPath : `/${cleanPath}`)));
      if (!pathMatch) return false;

      const lockSvcId = l.service_id ?? l.target_id;
      const lockKey = l.lock_key ?? l.resource_key ?? '';

      // If peer destination is selected: match peer_service_id
      if (config.peer_node_id && config.peer_service_id) {
        if (lockSvcId !== undefined && lockSvcId !== null) {
          return String(lockSvcId) === String(config.peer_service_id);
        }
        return true;
      }

      // Match local provider if set
      if (config.provider_service_id && lockSvcId !== undefined && lockSvcId !== null) {
        return String(lockSvcId) === String(config.provider_service_id);
      }

      // Match host endpoint if set
      if (config.host && lockKey && lockKey.includes(config.host)) {
        return true;
      }
      return true;
    });
  };

  const isLockHeldByCurrent = (lock: any) => {
    if (!lock) return false;
    if (lock.is_own_lease === true) return true;
    if (!currentProcessId) return false;
    const expectedOwnerType = isTask ? 'task' : 'service';
    return lock.owner_type === expectedOwnerType && String(lock.owner_id) === String(currentProcessId);
  };

  const getOptionLockStatus = (serviceType: 'icecast' | 'mediamtx', pathOrMount: string) => {
    const lock = getResourceLock(serviceType, pathOrMount);
    if (!lock) {
      return ` · 🟢 [${t('destinations.resourceLocks.available', 'Disponible')}]`;
    }
    if (isLockHeldByCurrent(lock)) {
      return ` · 🟢 [${t('destinations.resourceLocks.inUseCurrent', 'En uso (este proceso)')}]`;
    }
    return ` · 🔴 [${t('destinations.resourceLocks.inUseBy', 'En uso por')} ${lock.owner_name || lock.owner_type}]`;
  };

  const renderCollisionWarning = (lock: any, resourceLabel: string) => {
    if (!lock || isLockHeldByCurrent(lock)) return null;
    const ownerDesc = lock.owner_name ? `${lock.owner_name} (${lock.owner_type})` : lock.owner_type;
    return (
      <div className="flex items-start gap-2.5 p-3 rounded-lg bg-amber-500/10 border border-amber-500/30 text-amber-300 text-xs my-2">
        <span className="text-sm">⚠️</span>
        <div className="space-y-0.5">
          <div className="font-semibold text-amber-200">
            {t('destinations.resourceLocks.warningTitle', 'Recurso en uso')}
          </div>
          <div className="text-[11px] opacity-90">
            {t('destinations.resourceLocks.warningDesc', 'Este punto de emisión ({{resource}}) ya está siendo utilizado activamente por "{{owner}}". Puedes guardar la configuración, pero el arranque concurrente será bloqueado.', {
              resource: resourceLabel,
              owner: ownerDesc
            })}
          </div>
        </div>
      </div>
    );
  };

  // Deterministic port and provider synchronization on mount or provider resolution
  React.useEffect(() => {
    if (providers.length === 0) return;
    const mediamtxProviders = providers.filter(p => p.service_type === 'mediamtx_hub');
    const icecastProviders = providers.filter(p => p.service_type === 'icecast_server');

    if (config.type === 'srt' && (config.mediamtx_mode || config.service_target === 'mediamtx')) {
      if (!config.peer_node_id && config.mediamtx_target_type !== 'remote' && config.mediamtx_target_type !== 'external' && mediamtxProviders.length > 0) {
        const prov = mediamtxProviders.find(p => p.id === config.provider_service_id) || mediamtxProviders[0];
        if (prov) {
          const expectedPort = String(prov.config?.srt_port || 8890);
          if (config.port !== expectedPort || config.provider_service_id !== prov.id) {
            update({
              provider_service_id: prov.id,
              port: expectedPort,
              host: config.host || '127.0.0.1',
            });
          }
        }
      }
    } else if (config.type === 'icecast' && (config.icecast_mode === 'local' || config.icecast_mode === 'managed')) {
      if (!config.peer_node_id && icecastProviders.length > 0) {
        const prov = icecastProviders.find(p => p.id === config.provider_service_id) || icecastProviders[0];
        if (prov) {
          const pCfg = prov.config || {};
          const isTls = pCfg.ssl_enabled === true;
          const expectedPort = String(isTls ? (pCfg.ssl_port || 7443) : (pCfg.port || 7000));
          if (config.port !== expectedPort || config.provider_service_id !== prov.id) {
            update({
              provider_service_id: prov.id,
              port: expectedPort,
              host: '127.0.0.1',
              tls: isTls,
              legacy_icecast: Boolean(prov.is_legacy ?? pCfg.is_legacy),
            });
          }
        }
      }
    } else if (config.type === 'rtmp' && (config.mediamtx_mode || config.service_target === 'mediamtx')) {
      if (!config.peer_node_id && config.mediamtx_target_type !== 'remote' && config.mediamtx_target_type !== 'external' && mediamtxProviders.length > 0) {
        const prov = mediamtxProviders.find(p => p.id === config.provider_service_id) || mediamtxProviders[0];
        if (prov) {
          const pCfg = prov.config || {};
          const isTls = Boolean(config.tls && pCfg.ssl_enabled && pCfg.rtmps_enabled);
          const expectedPort = String(isTls ? (pCfg.rtmps_port || 1936) : (pCfg.rtmp_port || 1935));
          if (config.port !== expectedPort || config.provider_service_id !== prov.id) {
            update({
              provider_service_id: prov.id,
              port: expectedPort,
              host: config.host || '127.0.0.1',
            });
          }
        }
      }
    } else if (config.type === 'rtsp' && (config.mediamtx_mode || config.service_target === 'mediamtx')) {
      if (!config.peer_node_id && config.mediamtx_target_type !== 'remote' && config.mediamtx_target_type !== 'external' && mediamtxProviders.length > 0) {
        const prov = mediamtxProviders.find(p => p.id === config.provider_service_id) || mediamtxProviders[0];
        if (prov) {
          const pCfg = prov.config || {};
          const isTls = Boolean(config.tls && pCfg.ssl_enabled && pCfg.rtsps_enabled);
          const expectedPort = String(isTls ? (pCfg.rtsps_port || 8322) : (pCfg.rtsp_port || 8554));
          if (config.port !== expectedPort || config.provider_service_id !== prov.id) {
            update({
              provider_service_id: prov.id,
              port: expectedPort,
              host: config.host || '127.0.0.1',
              rtsp_transport: config.rtsp_transport || 'tcp',
            });
          }
        }
      }
    } else if (config.type === 'whip' && (config.mediamtx_mode || config.service_target === 'mediamtx')) {
      if (!config.peer_node_id && config.mediamtx_target_type !== 'remote' && config.mediamtx_target_type !== 'external' && mediamtxProviders.length > 0) {
        const prov = mediamtxProviders.find(p => p.id === config.provider_service_id) || mediamtxProviders[0];
        if (prov) {
          const pCfg = prov.config || {};
          const expectedPort = String(pCfg.webrtc_port || 8889);
          if (config.port !== expectedPort || config.provider_service_id !== prov.id) {
            update({
              provider_service_id: prov.id,
              port: expectedPort,
              host: config.host || '127.0.0.1',
            });
          }
        }
      }
    } else if (config.type === 'pipewire') {
      const pipewireProviders = providers.filter(p => p.service_type === 'pipewire_hub');
      if (pipewireProviders.length > 0) {
        const targetId = Number(config.provider_service_id || config.pipewire_service_id);
        const prov = pipewireProviders.find(p => Number(p.id) === targetId) || pipewireProviders[0];
        if (prov) {
          const sinks = getHubVirtualSinks(prov);
          const defaultSink = sinks[0]?.id || 'mix_bus';
          const currentSink = config.sink_id || (config.device || '');
          const validSink = sinks.some((s: any) => s.id === currentSink) ? currentSink : defaultSink;
          if (config.provider_service_id !== prov.id || config.sink_id !== validSink || config.device !== validSink) {
            update({
              provider_service_id: prov.id,
              pipewire_service_id: prov.id,
              sink_id: validSink,
              device: validSink,
            });
          }
        }
      }
    } else if (config.type && !['srt', 'rtmp', 'rtsp', 'whip', 'icecast', 'pipewire'].includes(config.type) && (config.provider_service_id || config.mediamtx_mode || config.service_target)) {
      update({
        provider_service_id: undefined,
        mediamtx_mode: false,
        service_target: undefined,
        mediamtx_target_type: undefined,
        path_id: undefined,
        stream_action: undefined,
      });
    }
  }, [providers, config.type, config.provider_service_id, config.mediamtx_mode, config.service_target, config.icecast_mode, config.tls, config.rtsp_transport, config.sink_id, config.device]);

  const parseFormatDescription = (desc: string) => {
    const resMatch = desc.match(/(\d+)x(\d+)/);
    const fpsMatch = desc.match(/at ([\d/]+) fps/);
    return {
      video_size: resMatch ? `${resMatch[1]}x${resMatch[2]}` : undefined,
      framerate: fpsMatch ? fpsMatch[1] : undefined,
    };
  };

  const handleFormatChange = (code: string) => {
    if (!code) {
      update({
        format_code: undefined,
        video_size: undefined,
        framerate: undefined,
      });
    } else {
      const fmt = formats.find(f => f.code === code);
      if (fmt) {
        const parsed = parseFormatDescription(fmt.description);
        update({
          format_code: code,
          video_size: parsed.video_size || '',
          framerate: parsed.framerate || '',
        });
      } else {
        update({
          format_code: code,
        });
      }
    }
  };

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-1.5 mb-0.5">
        <span className="w-1.5 h-1.5 rounded-full bg-purple-400 animate-pulse" />
        <label htmlFor="dest-type" className="text-purple-400 font-bold text-xs uppercase tracking-wider cursor-pointer">{t('destinations.destination')}</label>
      </div>

      <select
        id="dest-type"
        name="type"
        className="w-full bg-white/5 border border-white/10 rounded-lg p-2 text-xs outline-none focus:border-purple-400 transition-all"
        value={config.type}
        onChange={e => {
          const newType = e.target.value;
          update({
            type: newType,
            host: '', port: newType === 'rtsp' ? '8554' : '', path: '', url: '',
            mode: 'caller', latency: 200,
            rtsp_transport: newType === 'rtsp' ? 'tcp' : undefined,
            container: newType === 'pipewire' || newType === 'alsa' ? undefined : 'mp4',
            icecast_mount: '', icecast_password: '',
            hls_method: (storages || []).some((s: any) => s.type === 'hls') ? 'local' : 'PUT',
            storage_id: (storages || []).find((s: any) => s.type === 'hls')?.id || null,
            hls_time: 2, hls_list_size: 5, hls_delete_segments: true, headers: '',
            hls_abr_enabled: false, hls_stream_name: 'stream', variants: [],
            ...(newType === 'pipewire' ? (() => {
              const pwProviders = providers.filter(p => p.service_type === 'pipewire_hub');
              const firstHub = pwProviders[0];
              const sinks = getHubVirtualSinks(firstHub);
              const firstSink = sinks[0]?.id || 'mix_bus';
              return {
                provider_service_id: firstHub?.id || null,
                pipewire_service_id: firstHub?.id || null,
                sink_id: firstSink,
                device: firstSink,
              };
            })() : {
              provider_service_id: undefined,
              pipewire_service_id: undefined,
              sink_id: undefined,
            }),
            mediamtx_mode: false,
            service_target: undefined,
            mediamtx_target_type: undefined,
            path_id: undefined,
            stream_action: undefined,
            ...(newType === 'decklink'
              ? (defaultDecklinkFormat
                ? { format_code: defaultDecklinkFormat, ...getDecklinkOutputSpecForCode(defaultDecklinkFormat) }
                : { format_code: '' })
              : {}),
          });
        }}
      >
        {availableTypes.map(tItem => (
          <option key={tItem.value} value={tItem.value}>{t(tItem.labelKey, tItem.label)}</option>
        ))}
      </select>

      {/* ── Type-specific fields ── */}

      {(config.type === 'udp' || config.type === 'rtp') && (
        <div className="space-y-2">
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label htmlFor={`dest-${config.type}-host`} className="text-[9px] text-text-secondary uppercase font-bold block mb-0.5">
                {t('destinations.hostMulticastIp')}<span className="text-red-500 ml-0.5">*</span>
              </label>
              <input
                type="text"
                id={`dest-${config.type}-host`}
                name="host"
                placeholder="e.g. 239.0.0.1 or 127.0.0.1"
                className={`w-full bg-white/5 border rounded-lg p-1.5 text-xs outline-none placeholder-white/20 ${
                  validationErrors?.host ? 'border-red-500/50' : 'border-white/10 focus:border-brand-lime'
                }`}
                value={config.host || ''}
                onChange={e => update({ host: e.target.value })}
              />
              {validationErrors?.host && (
                <p className="text-[9px] text-red-400 mt-0.5">{validationErrors.host}</p>
              )}
            </div>

            <div>
              <label htmlFor={`dest-${config.type}-port`} className="text-[9px] text-text-secondary uppercase font-bold block mb-0.5">
                {t('destinations.port')}<span className="text-red-500 ml-0.5">*</span>
              </label>
              <input
                type="text"
                id={`dest-${config.type}-port`}
                name="port"
                placeholder="e.g. 1234"
                className={`w-full bg-white/5 border rounded-lg p-1.5 text-xs outline-none placeholder-white/20 ${
                  validationErrors?.port ? 'border-red-500/50' : 'border-white/10 focus:border-brand-lime'
                }`}
                value={config.port || ''}
                onChange={e => update({ port: e.target.value })}
              />
              {validationErrors?.port && (
                <p className="text-[9px] text-red-400 mt-0.5">{validationErrors.port}</p>
              )}
            </div>
          </div>

          {config.type === 'udp' && (
            <div className="space-y-2 pt-2 border-t border-white/5">
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label htmlFor="dest-udp-pkt-size" className="text-[9px] text-text-secondary uppercase font-bold block mb-0.5">
                    {t('destinations.packetSize')}
                  </label>
                  <select
                    id="dest-udp-pkt-size"
                    name="pkt_size"
                    className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none"
                    value={config.pkt_size || 1316}
                    onChange={e => update({ pkt_size: Number(e.target.value) })}
                  >
                    <option value={1316}>1316 {t('destinations.standardDvb')}</option>
                    <option value={188}>188 {t('destinations.singlePacket')}</option>
                    <option value={7}>7 {t('destinations.lanJumbo')}</option>
                  </select>
                </div>

                <div>
                  <label htmlFor="dest-udp-muxrate" className="text-[9px] text-text-secondary uppercase font-bold block mb-0.5">
                    {t('destinations.cbrMuxrate')}
                  </label>
                  <input
                    type="text"
                    id="dest-udp-muxrate"
                    name="muxrate"
                    placeholder="e.g. 10M, 5000k"
                    className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none placeholder-white/20"
                    value={config.muxrate || ''}
                    onChange={e => update({ muxrate: e.target.value })}
                  />
                </div>
              </div>

              {/* DVB / MPEG-TS SI Table Metadata Form */}
              <div className="bg-white/[0.03] border border-white/5 rounded-lg p-2.5 space-y-2">
                <span className="text-[9px] font-bold text-brand-lime uppercase tracking-wider block">
                  {t('destinations.dvbMetadata')}
                </span>
                
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label htmlFor="dest-udp-service-prov" className="text-[9px] text-text-secondary font-bold block mb-0.5">{t('destinations.serviceProvider')}</label>
                    <input
                      type="text"
                      id="dest-udp-service-prov"
                      name="service_provider"
                      placeholder="e.g. Broadcaster TV"
                      className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none font-mono"
                      value={config.service_provider || ''} onChange={e => update({ service_provider: e.target.value })}
                    />
                  </div>

                  <div>
                    <label htmlFor="dest-udp-service-name" className="text-[9px] text-text-secondary font-bold block mb-0.5">{t('destinations.serviceName')}</label>
                    <input
                      type="text"
                      id="dest-udp-service-name"
                      name="service_name"
                      placeholder="e.g. Channel 1 HD"
                      className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none font-mono"
                      value={config.service_name || ''} onChange={e => update({ service_name: e.target.value })}
                    />
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label htmlFor="dest-udp-ts-id" className="text-[9px] text-text-secondary font-bold block mb-0.5">{t('destinations.transportStreamId')}</label>
                    <input
                      type="text"
                      id="dest-udp-ts-id"
                      name="transport_stream_id"
                      placeholder="e.g. 0x0001 or 1"
                      className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none font-mono"
                      value={config.transport_stream_id || ''} onChange={e => update({ transport_stream_id: e.target.value })}
                    />
                  </div>

                  <div>
                    <label htmlFor="dest-udp-net-id" className="text-[9px] text-text-secondary font-bold block mb-0.5">{t('destinations.originalNetworkId')}</label>
                    <input
                      type="text"
                      id="dest-udp-net-id"
                      name="original_network_id"
                      placeholder="e.g. 0x20fa or 8442"
                      className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none font-mono"
                      value={config.original_network_id || ''} onChange={e => update({ original_network_id: e.target.value })}
                    />
                  </div>

                  <div className="col-span-2">
                    <label htmlFor="dest-udp-service-id" className="text-[9px] text-text-secondary font-bold block mb-0.5">{t('destinations.serviceId')}</label>
                    <input
                      type="text"
                      id="dest-udp-service-id"
                      name="service_id"
                      placeholder="e.g. 0x0001 or 1"
                      className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none font-mono"
                      value={config.service_id || ''} onChange={e => update({ service_id: e.target.value })}
                    />
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {config.type === 'srt' && (() => {
        const mediamtxProviders = providers.filter(p => p.service_type === 'mediamtx_hub');
        const remoteMtxServices = remotePeers.flatMap(peer =>
          (peer.cached_services || peer.cached_services_json || [])
            .filter((s: any) => s.service_type === 'mediamtx_hub')
            .map((s: any) => ({ peer, svc: s }))
        );
        const hasManagedProviders = mediamtxProviders.length > 0 || remoteMtxServices.length > 0;
        const isMediaMtxMode = (config.mediamtx_mode === false || config.service_target === 'manual')
          ? false
          : Boolean(config.mediamtx_mode || config.service_target === 'mediamtx' || config.provider_service_id || config.peer_node_id);
        const isExternal = (config.mediamtx_target_type === 'external' || (config.mediamtx_target_type === 'remote' && !config.peer_node_id)) || (!config.provider_service_id && !config.peer_node_id && !hasManagedProviders);
        const selectedProvider = mediamtxProviders.find(p => p.id === config.provider_service_id) || mediamtxProviders[0];

        // Extract active paths dictionary from either local provider or remote peer
        let activePathsDict: Record<string, any> = {};
        let activeSecurity: any = {};
        if (config.peer_node_id) {
          const peer = remotePeers.find(p => p.id === config.peer_node_id);
          const services = peer ? (peer.cached_services || peer.cached_services_json || []) : [];
          const svc = services.find((s: any) => s.id === config.peer_service_id);
          const protos = svc?.protocols || {};
          activeSecurity = protos.security || {};
          const paths = protos.paths || {};
          if (Array.isArray(paths)) {
            for (const p of paths) {
              if (typeof p === 'string') activePathsDict[p] = { mode: 'inherit' };
              else if (p && p.path_id) activePathsDict[p.path_id] = p;
            }
          } else if (typeof paths === 'object' && paths !== null) {
            activePathsDict = paths;
          }
        } else {
          const mtxCfg = selectedProvider?.config || {};
          activeSecurity = mtxCfg.security || {};
          const rawPaths = mtxCfg.paths || {};
          if (Array.isArray(rawPaths)) {
            for (const p of rawPaths) {
              if (typeof p === 'string') activePathsDict[p] = { mode: 'inherit' };
              else if (p && p.path_id) activePathsDict[p.path_id] = p;
            }
          } else if (typeof rawPaths === 'object' && rawPaths !== null) {
            activePathsDict = rawPaths;
          }
        }
        const configuredPaths = Object.keys(activePathsDict);
        const isCustomPath = !config.path_id || !configuredPaths.includes(config.path_id);

        const handleSelectProvider = (provId: number) => {
          const prov = mediamtxProviders.find(p => p.id === provId);
          if (!prov) return;
          const pCfg = prov.config || {};
          const paths = pCfg.paths || {};
          let pKeys: string[] = [];
          let pathsDict: Record<string, any> = {};
          if (Array.isArray(paths)) {
            for (const p of paths) {
              if (typeof p === 'string') { pKeys.push(p); pathsDict[p] = { mode: 'inherit' }; }
              else if (p && p.path_id) { pKeys.push(p.path_id); pathsDict[p.path_id] = p; }
            }
          } else if (typeof paths === 'object' && paths !== null) {
            pKeys = Object.keys(paths);
            pathsDict = paths;
          }
          const firstPath = pKeys.length > 0 ? pKeys[0] : (config.path_id || 'stream1');
          const pathConf = pathsDict[firstPath] || {};

          let pubUser = '';
          let pubPass = '';
          if (pathConf.mode === 'custom') {
            pubUser = pathConf.publish_user || '';
            pubPass = pathConf.publish_pass || '';
          } else if (pathConf.mode !== 'open') {
            pubUser = pathConf.publish_user || pCfg.security?.publish_user || pCfg.publish_user || '';
            pubPass = pathConf.publish_pass || pCfg.security?.publish_pass || pCfg.publish_pass || '';
          }

          update({
            provider_service_id: prov.id,
            peer_node_id: undefined,
            peer_service_id: undefined,
            service_target: 'mediamtx',
            mediamtx_target_type: 'managed',
            host: '127.0.0.1',
            port: String(pCfg.srt_port || 8890),
            path_id: firstPath,
            publish_user: pubUser,
            publish_pass: pubPass,
            auth_user: pubUser,
            auth_pass: pubPass,
            passphrase: undefined,
            pbkeylen: undefined,
            streamid: undefined,
            mode: 'caller',
            stream_action: 'publish',
            mediamtx_mode: true,
          });
        };

        const handleSelectRemotePeer = (peerId: number, svcId: number) => {
          const peer = remotePeers.find(p => p.id === peerId);
          if (!peer) return;
          const services = peer.cached_services || peer.cached_services_json || [];
          const svc = services.find((s: any) => s.id === svcId);
          if (!svc) return;

          let host = '127.0.0.1';
          try {
            const u = new URL(peer.base_url);
            host = u.hostname;
          } catch {
            host = peer.base_url.replace(/https?:\/\//, '').split(':')[0];
          }

          const protos = svc.protocols || {};
          const srtPort = protos.srt_port || protos.srt?.port || 8890;
          const paths = protos.paths || {};
          let pKeys: string[] = [];
          let pathsDict: Record<string, any> = {};
          if (Array.isArray(paths)) {
            for (const p of paths) {
              if (typeof p === 'string') {
                pKeys.push(p);
                pathsDict[p] = { mode: 'inherit' };
              } else if (p && p.path_id) {
                pKeys.push(p.path_id);
                pathsDict[p.path_id] = p;
              }
            }
          } else if (typeof paths === 'object' && paths !== null) {
            pKeys = Object.keys(paths);
            pathsDict = paths;
          }

          const firstPath = pKeys.length > 0 ? pKeys[0] : (config.path_id || 'stream1');
          const pathConf = pathsDict[firstPath] || {};

          let pubUser = '';
          let pubPass = '';
          if (pathConf.mode === 'custom') {
            pubUser = pathConf.publish_user || '';
            pubPass = pathConf.publish_pass || '';
          } else if (pathConf.mode !== 'open') {
            pubUser = pathConf.publish_user || protos.security?.publish_user || '';
            pubPass = pathConf.publish_pass || protos.security?.publish_pass || '';
          }

          update({
            peer_node_id: peer.id,
            peer_service_id: svc.id,
            provider_service_id: undefined,
            service_target: 'mediamtx',
            mediamtx_target_type: 'managed',
            host: host,
            port: String(srtPort),
            path_id: firstPath,
            publish_user: pubUser,
            publish_pass: pubPass,
            auth_user: pubUser,
            auth_pass: pubPass,
            passphrase: undefined,
            pbkeylen: undefined,
            streamid: undefined,
            mode: 'caller',
            stream_action: 'publish',
            mediamtx_mode: true,
          });
        };

        const handleSelectPath = (val: string) => {
          if (val === '__custom__') {
            update({
              path_id: config.path_id && !configuredPaths.includes(config.path_id) ? config.path_id : '',
            });
            return;
          }
          const pathConf = activePathsDict[val] || {};
          let pubUser = '';
          let pubPass = '';
          if (pathConf.mode === 'custom') {
            pubUser = pathConf.publish_user || '';
            pubPass = pathConf.publish_pass || '';
          } else if (pathConf.mode !== 'open') {
            pubUser = pathConf.publish_user || activeSecurity?.publish_user || '';
            pubPass = pathConf.publish_pass || activeSecurity?.publish_pass || '';
          }

          update({
            path_id: val,
            publish_user: pubUser,
            publish_pass: pubPass,
            auth_user: pubUser,
            auth_pass: pubPass,
          });
        };

        const currentPathConf = activePathsDict[config.path_id || ''];
        const authHint = isMediaMtxMode && !isExternal ? (
          currentPathConf?.mode === 'custom'
            ? t('destinations.srtAuthCustomHint', 'Credentials loaded from path-specific rules')
            : currentPathConf?.mode === 'open'
            ? t('destinations.srtAuthOpenHint', 'Open path (no credentials required)')
            : (config.publish_user || config.auth_user || activeSecurity?.publish_user)
            ? t('destinations.srtAuthInheritedHint', 'Credentials inherited from MediaMTX global security')
            : null
        ) : null;

        const effectivePubUser = config.publish_user ?? config.auth_user ?? '';
        const effectivePubPass = config.publish_pass ?? config.auth_pass ?? '';
        const streamIdPreview = isMediaMtxMode
          ? `#!::r=${config.path_id || '<path>'},m=publish${effectivePubUser ? `,u=${effectivePubUser}` : ''}${effectivePubPass ? `,p=••••••••` : ''}`
          : (config.streamid || '');

        return (
          <div className="space-y-3">
            {/* Connection Mode Switch */}
            <div className="flex bg-[var(--input-bg)] p-0.5 rounded-lg border border-[var(--glass-border)]">
              <button
                type="button"
                className={`flex-1 py-1.5 px-3 text-xs font-semibold rounded-md transition-colors ${
                  !isMediaMtxMode
                    ? 'bg-purple-600/30 text-[var(--text-primary)] border border-purple-500/40 shadow-sm'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
                onClick={() => update({
                  mediamtx_mode: false,
                  service_target: 'manual',
                  stream_action: undefined,
                  path_id: undefined,
                  provider_service_id: undefined,
                  peer_node_id: undefined,
                  peer_service_id: undefined,
                  mediamtx_target_type: undefined,
                  publish_user: undefined,
                  publish_pass: undefined,
                  auth_user: undefined,
                  auth_pass: undefined,
                })}
              >
                {t('destinations.srtManualDirect', 'Manual Direct SRT')}
              </button>
              <button
                type="button"
                className={`flex-1 py-1.5 px-3 text-xs font-semibold rounded-md transition-colors flex items-center justify-center gap-1.5 ${
                  isMediaMtxMode
                    ? 'bg-brand-lime/20 text-brand-lime border border-brand-lime/40 shadow-sm'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
                onClick={() => {
                  if (mediamtxProviders.length > 0) {
                    const defaultProv = mediamtxProviders.find(p => p.id === config.provider_service_id) || mediamtxProviders[0];
                    handleSelectProvider(defaultProv.id);
                  } else {
                    update({
                      mediamtx_mode: true,
                      mediamtx_target_type: 'remote',
                      mode: 'caller',
                      stream_action: 'publish',
                      service_target: 'mediamtx',
                      host: config.host && config.host !== '127.0.0.1' ? config.host : '',
                      port: config.port || '8890',
                      path_id: config.path_id || 'stream1',
                      passphrase: undefined,
                      pbkeylen: undefined,
                      streamid: undefined,
                    });
                  }
                }}
              >
                <span>⚡</span>
                {t('destinations.srtMediaMtxHub', 'MediaMTX Hub Integration')}
              </button>
            </div>

            {isMediaMtxMode ? (
              /* MediaMTX Hub Integration Mode */
              <div className="space-y-2.5 bg-brand-lime/5 border border-brand-lime/20 rounded-lg p-3">
                <div className="flex items-center justify-between">
                  <span className="text-[10px] uppercase font-bold text-brand-lime tracking-wider flex items-center gap-1">
                    <span>⚡</span> {t('destinations.srtMediaMtxHub', 'MediaMTX Hub Integration')}
                  </span>
                  <span className="text-[10px] px-1.5 py-0.5 rounded bg-brand-lime/10 text-brand-lime font-mono">
                    caller → publish ({config.host || '127.0.0.1'}:{config.port || '8890'})
                  </span>
                </div>

                {/* Sub-selector: Managed Service vs Manual External Server */}
                <div className="flex bg-[var(--input-bg)] p-0.5 rounded-lg border border-[var(--glass-border)] text-xs">
                  <button
                    type="button"
                    disabled={!hasManagedProviders}
                    className={`flex-1 py-1 px-2 font-bold rounded transition-all flex items-center justify-center gap-1 ${
                      !isExternal && hasManagedProviders
                        ? 'bg-brand-lime/20 text-brand-lime border border-brand-lime/40 shadow-sm'
                        : 'text-[var(--text-secondary)] opacity-60 hover:text-[var(--text-primary)]'
                    }`}
                    onClick={() => {
                      if (mediamtxProviders.length > 0) {
                        const defaultProv = mediamtxProviders.find(p => p.id === config.provider_service_id) || mediamtxProviders[0];
                        if (defaultProv) {
                          handleSelectProvider(defaultProv.id);
                        }
                      } else if (remoteMtxServices.length > 0) {
                        handleSelectRemotePeer(remoteMtxServices[0].peer.id, remoteMtxServices[0].svc.id);
                      }
                    }}
                  >
                    <span>⚡</span> {t('destinations.managedService', 'Managed Service (Local & Peers)')} {!hasManagedProviders ? `(${t('common.none', 'None')})` : ''}
                  </button>
                  <button
                    type="button"
                    className={`flex-1 py-1 px-2 font-bold rounded transition-all flex items-center justify-center gap-1 ${
                      isExternal
                        ? 'bg-brand-lime/20 text-brand-lime border border-brand-lime/40 shadow-sm'
                        : 'text-[var(--text-secondary)] opacity-60 hover:text-[var(--text-primary)]'
                    }`}
                    onClick={() => update({
                      mediamtx_target_type: 'external',
                      provider_service_id: undefined,
                      peer_node_id: undefined,
                      peer_service_id: undefined,
                      service_target: 'mediamtx',
                      mediamtx_mode: true,
                      mode: 'caller',
                      stream_action: 'publish',
                      host: config.host && config.host !== '127.0.0.1' ? config.host : '',
                      port: config.port || '8890',
                      path_id: config.path_id || 'stream1',
                      passphrase: undefined,
                      pbkeylen: undefined,
                      streamid: undefined,
                    })}
                  >
                    <span>🌐</span> {t('destinations.externalServer', 'Manual External Server (Unfederated Host)')}
                  </button>
                </div>

                {!isExternal ? (
                  /* Managed Hub selector */
                  <div className="space-y-2">
                    <div>
                      <label htmlFor="dest-srt-hub" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                        {t('destinations.srtSelectHub', 'Target MediaMTX Hub')}
                      </label>
                      <SearchableSelect
                        id="dest-srt-hub"
                        accent="lime"
                        wrapLabels
                        maxDropdownWidth={440}
                        buttonClassName="p-1.5 font-mono"
                        value={config.peer_node_id ? `peer:${config.peer_node_id}:${config.peer_service_id}` : String(config.provider_service_id || selectedProvider?.id || '')}
                        onChange={val => {
                          if (val.startsWith('peer:')) {
                            const [, pId, sId] = val.split(':');
                            handleSelectRemotePeer(parseInt(pId), parseInt(sId));
                          } else {
                            handleSelectProvider(parseInt(val));
                          }
                        }}
                        options={buildOutputProviderOptions(
                          mediamtxProviders,
                          remoteMtxServices,
                          t('destinations.localServices', 'Local Hubs (This Node)'),
                          t('destinations.remotePeers', 'Federated Remote Peers'),
                          p => `${p.name}${p.alias ? ` (${p.alias})` : ''} — ${p.status}`
                        )}
                      />
                    </div>

                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label htmlFor="dest-srt-path-select" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('destinations.srtTargetPath', 'Stream Path (Channel)')}
                        </label>
                        <SearchableSelect
                          id="dest-srt-path-select"
                          accent="lime"
                          wrapLabels
                          maxDropdownWidth={460}
                          buttonClassName="p-1.5 font-mono"
                          value={isCustomPath ? '__custom__' : (config.path_id || '')}
                          onChange={val => handleSelectPath(val)}
                          options={[
                            ...configuredPaths.map(pKey => ({
                              value: pKey,
                              label: `/${pKey}${activePathsDict[pKey]?.mode ? ` (${activePathsDict[pKey].mode})` : ''} ${getOptionLockStatus('mediamtx', pKey)}`,
                            })),
                            { value: '__custom__', label: t('destinations.srtCustomPath', '✏️ Custom Path Slug...') },
                          ]}
                        />
                      </div>

                      <div>
                        <label htmlFor="dest-srt-latency-mtx" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.latencyMs', 'Latency (ms)')}
                        </label>
                        <input
                          type="number"
                          id="dest-srt-latency-mtx"
                          min={20}
                          max={8000}
                          placeholder="200"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                          value={config.latency || 200}
                          onChange={e => update({ latency: Number(e.target.value) })}
                        />
                      </div>
                    </div>

                    {isCustomPath && (
                      <div>
                        <label htmlFor="dest-srt-path-custom" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('destinations.srtCustomPathSlug', 'Custom Path Slug')}
                        </label>
                        <input
                          type="text"
                          id="dest-srt-path-custom"
                          placeholder={t('destinations.srtCustomPathPlaceholder', 'e.g. live, studio_main, tx1')}
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none focus:border-brand-lime font-mono"
                          value={config.path_id || ''}
                          onChange={e => update({ path_id: e.target.value })}
                        />
                      </div>
                    )}

                    {authHint && (
                      <div className="text-[10px] text-brand-lime/90 bg-brand-lime/10 px-2 py-1 rounded border border-brand-lime/20 flex items-center gap-1.5">
                        <span>🔐</span>
                        <span>{authHint}</span>
                      </div>
                    )}

                    {/* Resource collision warning banner */}
                    {renderCollisionWarning(getResourceLock('mediamtx', config.path_id || ''), config.path_id || '')}

                    {/* Stream ID Preview */}
                    <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-2">
                      <span className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                        {t('destinations.srtStreamIdPreview', 'Generated SRT Stream ID & URI')}
                      </span>
                      <p className="text-[11px] font-mono text-brand-lime break-all select-all">
                        srt://{config.host || '127.0.0.1'}:{config.port || '8890'}?mode=caller&latency={config.latency || 200}&streamid={streamIdPreview}
                      </p>
                    </div>
                  </div>
                ) : (
                  /* Remote Server fields */
                  <div className="space-y-2">
                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label htmlFor="dest-srt-remote-host" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('destinations.srtRemoteHost', 'Remote Host / IP')}<span className="text-red-500 ml-0.5">*</span>
                        </label>
                        <input
                          type="text"
                          id="dest-srt-remote-host"
                          placeholder="e.g. ingest.streamingserver.com"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none focus:border-brand-lime font-mono"
                          value={config.host || ''}
                          onChange={e => update({ host: e.target.value })}
                        />
                      </div>
                      <div>
                        <label htmlFor="dest-srt-remote-port" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('destinations.srtRemotePort', 'SRT Port')}<span className="text-red-500 ml-0.5">*</span>
                        </label>
                        <input
                          type="text"
                          id="dest-srt-remote-port"
                          placeholder="8890"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none focus:border-brand-lime font-mono"
                          value={config.port || '8890'}
                          onChange={e => update({ port: e.target.value })}
                        />
                      </div>
                    </div>

                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label htmlFor="dest-srt-remote-path" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('destinations.srtTargetPath', 'Stream Path (Channel)')}<span className="text-red-500 ml-0.5">*</span>
                        </label>
                        <input
                          type="text"
                          id="dest-srt-remote-path"
                          placeholder="e.g. live/cam1, tx_main"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none focus:border-brand-lime font-mono"
                          value={config.path_id || ''}
                          onChange={e => update({ path_id: e.target.value })}
                        />
                      </div>
                      <div>
                        <label htmlFor="dest-srt-remote-latency" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.latencyMs', 'Latency (ms)')}
                        </label>
                        <input
                          type="number"
                          id="dest-srt-remote-latency"
                          min={20}
                          max={8000}
                          placeholder="200"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                          value={config.latency || 200}
                          onChange={e => update({ latency: Number(e.target.value) })}
                        />
                      </div>
                    </div>

                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label htmlFor="dest-srt-remote-user" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('destinations.srtPublishUser', 'Publish Username (Optional)')}
                        </label>
                        <input
                          type="text"
                          id="dest-srt-remote-user"
                          autoComplete="off"
                          placeholder="e.g. publisher"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                          value={config.publish_user || config.auth_user || ''}
                          onChange={e => update({ publish_user: e.target.value, auth_user: e.target.value })}
                        />
                      </div>
                      <div>
                        <label htmlFor="dest-srt-remote-pass" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('destinations.srtPublishPass', 'Publish Password (Optional)')}
                        </label>
                        <input
                          type="password"
                          id="dest-srt-remote-pass"
                          autoComplete="new-password"
                          data-lpignore="true"
                          data-1p-ignore="true"
                          placeholder="••••••••"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                          value={config.publish_pass || config.auth_pass || ''}
                          onChange={e => update({ publish_pass: e.target.value, auth_pass: e.target.value })}
                        />
                      </div>
                    </div>

                    {/* Stream ID Preview */}
                    <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-2">
                      <span className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                        {t('destinations.srtStreamIdPreview', 'Generated SRT Stream ID & URI')}
                      </span>
                      <p className="text-[11px] font-mono text-brand-lime break-all select-all">
                        srt://{config.host || 'remote.host'}:{config.port || '8890'}?mode=caller&latency={config.latency || 200}&streamid={streamIdPreview}
                      </p>
                    </div>
                  </div>
                )}
              </div>
            ) : (
              /* Manual Direct SRT Mode */
              <div className="space-y-2">
                <div className="grid grid-cols-2 gap-2">
                  <div className="col-span-2">
                    <label htmlFor="dest-srt-mode" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                      {t('destinations.srtConnectionMode', 'SRT Connection Mode')}
                    </label>
                    <select
                      id="dest-srt-mode"
                      name="mode"
                      className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none focus:border-purple-400"
                      value={config.mode || 'caller'}
                      onChange={e => {
                        const m = e.target.value;
                        update({ 
                          mode: m, 
                          host: m === 'listener' ? '0.0.0.0' : (config.host === '0.0.0.0' ? '127.0.0.1' : config.host) 
                        });
                      }}
                    >
                      <option value="caller">{t('destinations.callerMode')}</option>
                      <option value="listener">{t('destinations.listenerMode')}</option>
                      <option value="rendezvous">{t('destinations.rendezvousMode')}</option>
                    </select>
                  </div>

                  <div>
                    <label htmlFor="dest-srt-host" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                      {config.mode === 'listener' ? t('sources.bindInterfaceHost') : t('destinations.hostMulticastIp')}
                      <span className="text-red-500 ml-0.5">*</span>
                    </label>
                    <input
                      type="text"
                      id="dest-srt-host"
                      name="host"
                      placeholder={config.mode === 'listener' ? "0.0.0.0 (all interfaces)" : "e.g. 52.210.205.135"}
                      className={`w-full bg-[var(--input-bg)] border rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none placeholder-[var(--text-secondary)]/40 ${
                        validationErrors?.host
                          ? 'border-red-500/50 focus:border-red-500 bg-red-500/5'
                          : 'border-[var(--glass-border)] focus:border-purple-400'
                      }`}
                      value={config.host || ''}
                      onChange={e => update({ host: e.target.value })}
                    />
                    {validationErrors?.host && (
                      <span className="text-[10px] text-red-400 block mt-1">{validationErrors.host}</span>
                    )}
                  </div>

                  <div>
                    <label htmlFor="dest-srt-port" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                      {t('destinations.port')}<span className="text-red-500 ml-0.5">*</span>
                    </label>
                    <input
                      type="text"
                      id="dest-srt-port"
                      name="port"
                      placeholder="9000"
                      className={`w-full bg-[var(--input-bg)] border rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono placeholder-[var(--text-secondary)]/40 ${
                        validationErrors?.port
                          ? 'border-red-500/50 focus:border-red-500 bg-red-500/5'
                          : 'border-[var(--glass-border)] focus:border-purple-400'
                      }`}
                      value={config.port || ''}
                      onChange={e => update({ port: e.target.value })}
                    />
                    {validationErrors?.port && (
                      <span className="text-[10px] text-red-400 block mt-1">{validationErrors.port}</span>
                    )}
                  </div>

                  <div>
                    <label htmlFor="dest-srt-latency" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                      {t('sources.latencyMs')}
                    </label>
                    <input
                      type="number"
                      id="dest-srt-latency"
                      name="latency"
                      placeholder="200"
                      min={20}
                      max={8000}
                      className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-purple-400"
                      value={config.latency || 200}
                      onChange={e => update({ latency: Number(e.target.value) })}
                    />
                  </div>

                  <div>
                    <label htmlFor="dest-srt-streamid" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                      {t('sources.streamId')}
                    </label>
                    <input
                      type="text"
                      id="dest-srt-streamid"
                      name="streamid"
                      autoComplete="off"
                      placeholder="e.g. output_stream_1"
                      className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-purple-400"
                      value={config.streamid || ''}
                      onChange={e => update({ streamid: e.target.value })}
                    />
                  </div>

                  {/* Passphrase & Keylen */}
                  <div>
                    <label htmlFor="dest-srt-passphrase" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                      {t('destinations.srtPassphrase', 'Passphrase (Secret Key)')}
                    </label>
                    <input
                      type="password"
                      id="dest-srt-passphrase"
                      name="passphrase"
                      autoComplete="new-password"
                      data-lpignore="true"
                      data-1p-ignore="true"
                      placeholder={t('destinations.srtPassphrasePlaceholder', 'Enter passphrase (optional)...')}
                      className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-purple-400"
                      value={config.passphrase || ''}
                      onChange={e => update({ passphrase: e.target.value })}
                    />
                  </div>

                  <div>
                    <label htmlFor="dest-srt-pbkeylen" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                      {t('destinations.srtPbkeylen', 'Key Length (pbkeylen)')}
                    </label>
                    <select
                      id="dest-srt-pbkeylen"
                      name="pbkeylen"
                      className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-purple-400"
                      value={config.pbkeylen || ''}
                      onChange={e => update({ pbkeylen: e.target.value ? Number(e.target.value) : undefined })}
                    >
                      <option value="">{t('destinations.srtPbkeylenDefault', 'Auto / Default')}</option>
                      <option value="16">16 bytes (AES-128)</option>
                      <option value="24">24 bytes (AES-192)</option>
                      <option value="32">32 bytes (AES-256)</option>
                    </select>
                  </div>
                </div>

                <div className="bg-purple-500/10 border border-purple-500/20 rounded-lg p-2 text-[10px] text-purple-300">
                  {config.mode === 'caller' ? (
                    <span>
                      <strong>Caller Mode:</strong> {t('destinations.callerDesc')} ({config.host || 'Host'}:{config.port || 'Port'})
                    </span>
                  ) : config.mode === 'listener' ? (
                    <span>
                      <strong>Listener Mode:</strong> {t('destinations.listenerDesc')} (Port: {config.port || '9000'})
                    </span>
                  ) : (
                    <span>
                      <strong>Rendezvous Mode:</strong> {t('destinations.rendezvousDesc')}
                    </span>
                  )}
                </div>
              </div>
            )}
          </div>
        );
      })()}

      {config.type === 'rtsp' && (() => {
        const mediamtxProviders = providers.filter(p => p.service_type === 'mediamtx_hub');
        const remoteMtxServices = remotePeers.flatMap(peer =>
          (peer.cached_services || peer.cached_services_json || [])
            .filter((s: any) => s.service_type === 'mediamtx_hub')
            .map((s: any) => ({ peer, svc: s }))
        );
        const hasManagedProviders = mediamtxProviders.length > 0 || remoteMtxServices.length > 0;
        const isMediaMtxMode = (config.mediamtx_mode === false || config.service_target === 'manual')
          ? false
          : Boolean(config.mediamtx_mode || config.service_target === 'mediamtx' || config.provider_service_id || config.peer_node_id);
        const isExternal = (config.mediamtx_target_type === 'external' || (config.mediamtx_target_type === 'remote' && !config.peer_node_id)) || (!config.provider_service_id && !config.peer_node_id && !hasManagedProviders);
        const selectedProvider = mediamtxProviders.find(p => p.id === config.provider_service_id) || mediamtxProviders[0];

        // Active configuration resolution (Local Provider vs Federated Peer)
        let activePathsDict: Record<string, any> = {};
        let activeSecurity: any = {};
        let activeMtxCfg: any = {};
        let currentHost = '127.0.0.1';

        if (config.peer_node_id) {
          const peer = remotePeers.find(p => p.id === config.peer_node_id);
          const services = peer ? (peer.cached_services || peer.cached_services_json || []) : [];
          const svc = services.find((s: any) => s.id === config.peer_service_id);
          const protos = svc?.protocols || {};
          activeSecurity = protos.security || {};
          activeMtxCfg = {
            ssl_enabled: protos.rtsps_enabled,
            rtsps_enabled: protos.rtsps_enabled,
            rtsps_port: protos.rtsps_port || 8322,
            rtsp_port: protos.rtsp_port || 8554,
          };
          try {
            currentHost = peer ? new URL(peer.base_url).hostname : '127.0.0.1';
          } catch {
            currentHost = peer ? peer.base_url.replace(/https?:\/\//, '').split(':')[0] : '127.0.0.1';
          }
          const paths = protos.paths || {};
          if (Array.isArray(paths)) {
            for (const p of paths) {
              if (typeof p === 'string') activePathsDict[p] = { mode: 'inherit' };
              else if (p && p.path_id) activePathsDict[p.path_id] = p;
            }
          } else if (typeof paths === 'object' && paths !== null) {
            activePathsDict = paths;
          }
        } else {
          activeMtxCfg = selectedProvider?.config || {};
          activeSecurity = activeMtxCfg.security || {};
          const rawPaths = activeMtxCfg.paths || {};
          if (Array.isArray(rawPaths)) {
            for (const p of rawPaths) {
              if (typeof p === 'string') activePathsDict[p] = { mode: 'inherit' };
              else if (p && p.path_id) activePathsDict[p.path_id] = p;
            }
          } else if (typeof rawPaths === 'object' && rawPaths !== null) {
            activePathsDict = rawPaths;
          }
        }
        const configuredPaths = Object.keys(activePathsDict);

        const handleSelectProvider = (provId: number, isTls?: boolean) => {
          const prov = mediamtxProviders.find(p => p.id === provId);
          if (!prov) return;
          const pCfg = prov.config || {};
          const paths = pCfg.paths || {};
          let pKeys: string[] = [];
          let pathsDict: Record<string, any> = {};
          if (Array.isArray(paths)) {
            for (const p of paths) {
              if (typeof p === 'string') { pKeys.push(p); pathsDict[p] = { mode: 'inherit' }; }
              else if (p && p.path_id) { pKeys.push(p.path_id); pathsDict[p.path_id] = p; }
            }
          } else if (typeof paths === 'object' && paths !== null) {
            pKeys = Object.keys(paths);
            pathsDict = paths;
          }
          const firstPath = pKeys.length > 0 ? pKeys[0] : (config.path_id || 'stream1');
          const pathConf = pathsDict[firstPath] || {};

          let pubUser = '';
          let pubPass = '';
          if (pathConf.mode === 'custom') {
            pubUser = pathConf.publish_user || '';
            pubPass = pathConf.publish_pass || '';
          } else if (pathConf.mode !== 'open') {
            pubUser = pathConf.publish_user || pCfg.security?.publish_user || pCfg.publish_user || '';
            pubPass = pathConf.publish_pass || pCfg.security?.publish_pass || pCfg.publish_pass || '';
          }

          const useTls = isTls !== undefined ? isTls : Boolean(pCfg.ssl_enabled && pCfg.rtsps_enabled && config.tls);
          const port = useTls ? (pCfg.rtsps_port || 8322) : (pCfg.rtsp_port || 8554);
          const scheme = useTls ? 'rtsps' : 'rtsp';
          const authPrefix = pubUser ? `${encodeURIComponent(pubUser)}:${encodeURIComponent(pubPass)}@` : '';
          const genUrl = `${scheme}://${authPrefix}127.0.0.1:${port}/${firstPath}`;

          update({
            provider_service_id: prov.id,
            peer_node_id: undefined,
            peer_service_id: undefined,
            service_target: 'mediamtx',
            mediamtx_target_type: 'managed',
            host: '127.0.0.1',
            port: String(port),
            path_id: firstPath,
            publish_user: pubUser,
            publish_pass: pubPass,
            auth_user: pubUser,
            auth_pass: pubPass,
            mediamtx_mode: true,
            tls: useTls,
            rtsp_transport: config.rtsp_transport || 'tcp',
            url: genUrl,
          });
        };

        const handleSelectRemotePeer = (peerId: number, svcId: number, isTls?: boolean) => {
          const peer = remotePeers.find(p => p.id === peerId);
          if (!peer) return;
          const services = peer.cached_services || peer.cached_services_json || [];
          const svc = services.find((s: any) => s.id === svcId);
          if (!svc) return;

          let host = '127.0.0.1';
          try {
            host = new URL(peer.base_url).hostname;
          } catch {
            host = peer.base_url.replace(/https?:\/\//, '').split(':')[0];
          }

          const protos = svc.protocols || {};
          const paths = protos.paths || {};
          let pKeys: string[] = [];
          let pathsDict: Record<string, any> = {};
          if (Array.isArray(paths)) {
            for (const p of paths) {
              if (typeof p === 'string') { pKeys.push(p); pathsDict[p] = { mode: 'inherit' }; }
              else if (p && p.path_id) { pKeys.push(p.path_id); pathsDict[p.path_id] = p; }
            }
          } else if (typeof paths === 'object' && paths !== null) {
            pKeys = Object.keys(paths);
            pathsDict = paths;
          }
          const firstPath = pKeys.length > 0 ? pKeys[0] : (config.path_id || 'stream1');
          const pathConf = pathsDict[firstPath] || {};

          let pubUser = '';
          let pubPass = '';
          if (pathConf.mode === 'custom') {
            pubUser = pathConf.publish_user || '';
            pubPass = pathConf.publish_pass || '';
          } else if (pathConf.mode !== 'open') {
            pubUser = pathConf.publish_user || protos.security?.publish_user || '';
            pubPass = pathConf.publish_pass || protos.security?.publish_pass || '';
          }

          const useTls = isTls !== undefined ? isTls : Boolean(protos.rtsps_enabled && config.tls);
          const port = useTls ? (protos.rtsps_port || 8322) : (protos.rtsp_port || 8554);
          const scheme = useTls ? 'rtsps' : 'rtsp';
          const authPrefix = pubUser ? `${encodeURIComponent(pubUser)}:${encodeURIComponent(pubPass)}@` : '';
          const genUrl = `${scheme}://${authPrefix}${host}:${port}/${firstPath}`;

          update({
            peer_node_id: peer.id,
            peer_service_id: svc.id,
            provider_service_id: undefined,
            service_target: 'mediamtx',
            mediamtx_target_type: 'managed',
            host: host,
            port: String(port),
            path_id: firstPath,
            publish_user: pubUser,
            publish_pass: pubPass,
            auth_user: pubUser,
            auth_pass: pubPass,
            mediamtx_mode: true,
            tls: useTls,
            rtsp_transport: config.rtsp_transport || 'tcp',
            url: genUrl,
          });
        };

        const handleSelectPath = (val: string) => {
          const pathId = val === '__custom__' ? (config.path_id && !configuredPaths.includes(config.path_id) ? config.path_id : '') : val;
          const pathConf = activePathsDict[pathId] || {};
          let pubUser = '';
          let pubPass = '';
          if (pathConf.mode === 'custom') {
            pubUser = pathConf.publish_user || '';
            pubPass = pathConf.publish_pass || '';
          } else if (pathConf.mode !== 'open') {
            pubUser = pathConf.publish_user || activeSecurity?.publish_user || '';
            pubPass = pathConf.publish_pass || activeSecurity?.publish_pass || '';
          }

          const scheme = config.tls ? 'rtsps' : 'rtsp';
          const authPrefix = pubUser ? `${encodeURIComponent(pubUser)}:${encodeURIComponent(pubPass)}@` : '';
          const port = config.port || (config.tls ? '8322' : '8554');
          const genUrl = `${scheme}://${authPrefix}${currentHost}:${port}/${pathId || 'stream1'}`;

          update({
            path_id: pathId,
            publish_user: pubUser,
            publish_pass: pubPass,
            auth_user: pubUser,
            auth_pass: pubPass,
            url: genUrl,
          });
        };

        return (
          <div className="space-y-3">
            {/* Connection Mode Switch */}
            <div className="flex bg-[var(--input-bg)] p-0.5 rounded-lg border border-[var(--glass-border)]">
              <button
                type="button"
                className={`flex-1 py-1.5 px-3 text-xs font-semibold rounded-md transition-colors ${
                  !isMediaMtxMode
                    ? 'bg-amber-500/25 text-[var(--text-primary)] border border-amber-500/40 shadow-sm font-bold'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
                onClick={() => update({
                  mediamtx_mode: false,
                  service_target: 'manual',
                  path_id: undefined,
                  provider_service_id: undefined,
                  peer_node_id: undefined,
                  peer_service_id: undefined,
                  mediamtx_target_type: undefined,
                })}
              >
                {t('destinations.rtspManualDirect', 'Manual Direct RTSP')}
              </button>
              <button
                type="button"
                className={`flex-1 py-1.5 px-3 text-xs font-semibold rounded-md transition-colors flex items-center justify-center gap-1.5 ${
                  isMediaMtxMode
                    ? 'bg-brand-lime/20 text-brand-lime border border-brand-lime/40 shadow-sm font-bold'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
                onClick={() => {
                  if (mediamtxProviders.length > 0) {
                    const defaultProv = mediamtxProviders.find(p => p.id === config.provider_service_id) || mediamtxProviders[0];
                    handleSelectProvider(defaultProv.id);
                  } else if (remoteMtxServices.length > 0) {
                    handleSelectRemotePeer(remoteMtxServices[0].peer.id, remoteMtxServices[0].svc.id);
                  } else {
                    update({
                      mediamtx_mode: true,
                      mediamtx_target_type: 'external',
                      service_target: 'mediamtx',
                      host: config.host && config.host !== '127.0.0.1' ? config.host : '',
                      port: config.port || '8554',
                      path_id: config.path_id || 'stream1',
                      rtsp_transport: config.rtsp_transport || 'tcp',
                      url: `rtsp://${config.host || '127.0.0.1'}:${config.port || '8554'}/${config.path_id || 'stream1'}`,
                    });
                  }
                }}
              >
                <span>⚡</span>
                {t('destinations.rtspMediaMtxHub', 'MediaMTX Hub Integration')}
              </button>
            </div>

            {isMediaMtxMode ? (
              <div className="space-y-2.5 bg-brand-lime/5 border border-brand-lime/20 rounded-lg p-3">
                <div className="flex items-center justify-between">
                  <span className="text-[10px] uppercase font-bold text-brand-lime tracking-wider flex items-center gap-1">
                    <span>⚡</span> {t('destinations.rtspMediaMtxHub', 'MediaMTX Hub Integration')}
                  </span>
                  <span className="text-[10px] px-1.5 py-0.5 rounded bg-brand-lime/10 text-brand-lime font-mono">
                    {config.tls ? 'rtsps://' : 'rtsp://'}{currentHost}:{config.port || (config.tls ? '8322' : '8554')}
                  </span>
                </div>

                {/* Sub-selector: Managed Service vs Manual External Server */}
                <div className="flex bg-[var(--input-bg)] p-0.5 rounded-lg border border-[var(--glass-border)] text-xs">
                  <button
                    type="button"
                    disabled={!hasManagedProviders}
                    className={`flex-1 py-1 px-2 font-bold rounded transition-all flex items-center justify-center gap-1 ${
                      !isExternal && hasManagedProviders
                        ? 'bg-brand-lime/20 text-brand-lime border border-brand-lime/40 shadow-sm'
                        : 'text-[var(--text-secondary)] opacity-60 hover:text-[var(--text-primary)]'
                    }`}
                    onClick={() => {
                      if (mediamtxProviders.length > 0) {
                        const defaultProv = mediamtxProviders.find(p => p.id === config.provider_service_id) || mediamtxProviders[0];
                        if (defaultProv) handleSelectProvider(defaultProv.id);
                      } else if (remoteMtxServices.length > 0) {
                        handleSelectRemotePeer(remoteMtxServices[0].peer.id, remoteMtxServices[0].svc.id);
                      }
                    }}
                  >
                    <span>⚡</span> {t('destinations.managedService', 'Managed Service (Local & Peers)')} {!hasManagedProviders ? `(${t('common.none', 'None')})` : ''}
                  </button>
                  <button
                    type="button"
                    className={`flex-1 py-1 px-2 font-bold rounded transition-all flex items-center justify-center gap-1 ${
                      isExternal
                        ? 'bg-brand-lime/20 text-brand-lime border border-brand-lime/40 shadow-sm'
                        : 'text-[var(--text-secondary)] opacity-60 hover:text-[var(--text-primary)]'
                    }`}
                    onClick={() => update({
                      mediamtx_target_type: 'external',
                      provider_service_id: undefined,
                      peer_node_id: undefined,
                      peer_service_id: undefined,
                      service_target: 'mediamtx',
                      mediamtx_mode: true,
                      host: config.host && config.host !== '127.0.0.1' ? config.host : '',
                      port: config.port || '8554',
                      path_id: config.path_id || 'stream1',
                      rtsp_transport: config.rtsp_transport || 'tcp',
                    })}
                  >
                    <span>🌐</span> {t('destinations.externalServer', 'Manual External Server (Unfederated Host)')}
                  </button>
                </div>

                {!isExternal && (selectedProvider || config.peer_node_id) ? (
                  <div className="space-y-2">
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('destinations.rtspProviderHub', 'MediaMTX Provider Instance')}
                        </label>
                        <SearchableSelect
                          accent="lime"
                          wrapLabels
                          maxDropdownWidth={440}
                          buttonClassName="p-1.5 font-mono"
                          value={config.peer_node_id ? `peer:${config.peer_node_id}:${config.peer_service_id}` : String(config.provider_service_id || selectedProvider?.id || '')}
                          onChange={val => {
                            if (val.startsWith('peer:')) {
                              const [, pId, sId] = val.split(':');
                              handleSelectRemotePeer(parseInt(pId), parseInt(sId));
                            } else {
                              handleSelectProvider(parseInt(val));
                            }
                          }}
                          options={buildOutputProviderOptions(
                            mediamtxProviders,
                            remoteMtxServices,
                            t('destinations.localServices', 'Local Hubs (This Node)'),
                            t('destinations.remotePeers', 'Federated Remote Peers'),
                            p => `${p.name}${p.alias ? ` (${p.alias})` : ''} — Port ${p.config?.rtsp_port || 8554}`
                          )}
                        />
                      </div>

                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('destinations.rtspPathId', 'Target Stream Path')}
                        </label>
                        <SearchableSelect
                          accent="lime"
                          wrapLabels
                          maxDropdownWidth={460}
                          buttonClassName="p-1.5"
                          value={configuredPaths.includes(config.path_id || '') ? (config.path_id || '') : '__custom__'}
                          onChange={val => handleSelectPath(val)}
                          options={[
                            ...configuredPaths.map(pName => ({
                              value: pName,
                              label: `/${pName} ${getOptionLockStatus('mediamtx', pName)}`,
                            })),
                            { value: '__custom__', label: `✎ ${t('destinations.customPathPrompt', 'Custom Path...')}` },
                          ]}
                        />
                      </div>
                    </div>

                    {/* Transport & TLS controls */}
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('destinations.rtsp.transport', 'Transport Protocol')}
                        </label>
                        <select
                          value={config.rtsp_transport || 'tcp'}
                          onChange={e => update({ rtsp_transport: e.target.value as 'tcp' | 'udp' })}
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                        >
                          <option value="tcp">TCP ({t('destinations.rtsp.transportTcpRecommended', 'Recommended - Low Jitter')})</option>
                          <option value="udp">UDP ({t('destinations.rtsp.transportUdp', 'UDP')})</option>
                        </select>
                      </div>

                      {/* TLS / RTSPS toggle if supported by hub */}
                      {activeMtxCfg.ssl_enabled && activeMtxCfg.rtsps_enabled && (
                        <div className="flex items-center justify-between p-2 bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg self-end">
                          <div className="text-xs">
                            <span className="font-bold text-[var(--text-primary)] flex items-center gap-1.5">
                              🔒 {t('destinations.enableRtsps', 'Encrypted RTSPS (TLS)')}
                            </span>
                            <span className="text-[10px] text-[var(--text-secondary)] block">
                              Port :{activeMtxCfg.rtsps_port || 8322}
                            </span>
                          </div>
                          <input
                            type="checkbox"
                            checked={Boolean(config.tls)}
                            onChange={e => {
                              if (config.peer_node_id && config.peer_service_id) {
                                handleSelectRemotePeer(config.peer_node_id, config.peer_service_id, e.target.checked);
                              } else if (selectedProvider) {
                                handleSelectProvider(selectedProvider.id, e.target.checked);
                              }
                            }}
                            className="accent-brand-lime cursor-pointer w-4 h-4"
                          />
                        </div>
                      )}
                    </div>

                    {(!config.path_id || !configuredPaths.includes(config.path_id)) && (
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('destinations.customPathSlug', 'Custom Path Slug')}
                        </label>
                        <input
                          type="text"
                          placeholder="e.g. live1, channel_master"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                          value={config.path_id || ''}
                          onChange={e => {
                            const newPath = e.target.value.replace(/[^a-zA-Z0-9_\-\/]/g, '');
                            const scheme = config.tls ? 'rtsps' : 'rtsp';
                            const pubUser = config.publish_user || config.auth_user || '';
                            const pubPass = config.publish_pass || config.auth_pass || '';
                            const authPrefix = pubUser ? `${encodeURIComponent(pubUser)}:${encodeURIComponent(pubPass)}@` : '';
                            update({
                              path_id: newPath,
                              url: `${scheme}://${authPrefix}${currentHost}:${config.port || (config.tls ? 8322 : 8554)}/${newPath}`,
                            });
                          }}
                        />
                      </div>
                    )}

                    {/* Resource collision warning banner */}
                    {renderCollisionWarning(getResourceLock('mediamtx', config.path_id || ''), config.path_id || '')}

                    {/* Generated URL & Auto-computed field */}
                    <div>
                      <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                        {t('destinations.generatedRtspUrl', 'Generated Target RTSP URL')}
                      </label>
                      <input
                        type="text"
                        readOnly
                        className="w-full bg-[var(--input-bg)] border border-brand-lime/40 rounded-lg p-1.5 text-xs font-mono text-brand-lime select-all cursor-pointer"
                        value={config.url || ''}
                      />
                    </div>
                  </div>
                ) : (
                  /* Remote Hub Mode */
                  <div className="space-y-2">
                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.remoteHostIp', 'Remote Host / IP')}<span className="text-red-500 ml-0.5">*</span>
                        </label>
                        <input
                          type="text"
                          placeholder="e.g. mediamtx.mycorp.lan"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                          value={config.host || ''}
                          onChange={e => {
                            const h = e.target.value;
                            const port = config.port || '8554';
                            const path = config.path_id || 'stream1';
                            update({ host: h, url: `rtsp://${h}:${port}/${path}` });
                          }}
                        />
                      </div>
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('destinations.port', 'Port')}
                        </label>
                        <input
                          type="text"
                          placeholder="8554"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                          value={config.port || '8554'}
                          onChange={e => {
                            const p = e.target.value;
                            update({ port: p, url: `rtsp://${config.host || '127.0.0.1'}:${p}/${config.path_id || 'stream1'}` });
                          }}
                        />
                      </div>
                    </div>
                    <div>
                      <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                        {t('destinations.rtsp.transport', 'Transport Protocol')}
                      </label>
                      <select
                        value={config.rtsp_transport || 'tcp'}
                        onChange={e => update({ rtsp_transport: e.target.value as 'tcp' | 'udp' })}
                        className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                      >
                        <option value="tcp">TCP ({t('destinations.rtsp.transportTcpRecommended', 'Recommended - Low Jitter')})</option>
                        <option value="udp">UDP ({t('destinations.rtsp.transportUdp', 'UDP')})</option>
                      </select>
                    </div>
                    <div>
                      <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                        {t('destinations.generatedRtspUrl', 'Generated Target RTSP URL')}
                      </label>
                      <input
                        type="text"
                        readOnly
                        className="w-full bg-[var(--input-bg)] border border-brand-lime/40 rounded-lg p-1.5 text-xs font-mono text-brand-lime select-all"
                        value={config.url || ''}
                      />
                    </div>
                  </div>
                )}
              </div>
            ) : (
              /* Manual Standalone RTSP Mode */
              <div className="space-y-2">
                <div className="space-y-1.5">
                  <label htmlFor="dest-rtsp-url" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                    {t('destinations.streamUrl')}<span className="text-red-500 ml-0.5">*</span>
                  </label>
                  <input
                    type="text"
                    id="dest-rtsp-url"
                    name="url"
                    placeholder="RTSP URL (rtsp://server:8554/live)"
                    className={`w-full bg-[var(--input-bg)] border rounded-lg p-1.5 text-xs outline-none font-mono placeholder-white/20 ${
                      validationErrors?.url
                        ? 'border-red-500/50 focus:border-red-500 bg-red-500/5'
                        : 'border-[var(--glass-border)] focus:border-purple-400'
                    }`}
                    value={config.url || ''}
                    onChange={e => update({ url: e.target.value })}
                  />
                  {validationErrors?.url && (
                    <span className="text-[10px] text-red-400 block mt-1">{validationErrors.url}</span>
                  )}
                </div>
                <div>
                  <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                    {t('destinations.rtsp.transport', 'Transport Protocol')}
                  </label>
                  <select
                    value={config.rtsp_transport || 'tcp'}
                    onChange={e => update({ rtsp_transport: e.target.value as 'tcp' | 'udp' })}
                    className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                  >
                    <option value="tcp">TCP ({t('destinations.rtsp.transportTcpRecommended', 'Recommended - Low Jitter')})</option>
                    <option value="udp">UDP ({t('destinations.rtsp.transportUdp', 'UDP')})</option>
                  </select>
                </div>
              </div>
            )}
          </div>
        );
      })()}

      {config.type === 'rtmp' && (() => {
        const mediamtxProviders = providers.filter(p => p.service_type === 'mediamtx_hub');
        const remoteMtxServices = remotePeers.flatMap(peer =>
          (peer.cached_services || peer.cached_services_json || [])
            .filter((s: any) => s.service_type === 'mediamtx_hub')
            .map((s: any) => ({ peer, svc: s }))
        );
        const hasManagedProviders = mediamtxProviders.length > 0 || remoteMtxServices.length > 0;
        const isMediaMtxMode = (config.mediamtx_mode === false || config.service_target === 'manual')
          ? false
          : Boolean(config.mediamtx_mode || config.service_target === 'mediamtx' || config.provider_service_id || config.peer_node_id);
        const isExternal = (config.mediamtx_target_type === 'external' || (config.mediamtx_target_type === 'remote' && !config.peer_node_id)) || (!config.provider_service_id && !config.peer_node_id && !hasManagedProviders);
        const selectedProvider = mediamtxProviders.find(p => p.id === config.provider_service_id) || mediamtxProviders[0];

        // Active configuration resolution (Local Provider vs Federated Peer)
        let activePathsDict: Record<string, any> = {};
        let activeSecurity: any = {};
        let activeMtxCfg: any = {};
        let currentHost = '127.0.0.1';

        if (config.peer_node_id) {
          const peer = remotePeers.find(p => p.id === config.peer_node_id);
          const services = peer ? (peer.cached_services || peer.cached_services_json || []) : [];
          const svc = services.find((s: any) => s.id === config.peer_service_id);
          const protos = svc?.protocols || {};
          activeSecurity = protos.security || {};
          activeMtxCfg = {
            ssl_enabled: protos.rtmps_enabled,
            rtmps_enabled: protos.rtmps_enabled,
            rtmps_port: protos.rtmps_port || 1936,
            rtmp_port: protos.rtmp_port || 1935,
          };
          try {
            currentHost = peer ? new URL(peer.base_url).hostname : '127.0.0.1';
          } catch {
            currentHost = peer ? peer.base_url.replace(/https?:\/\//, '').split(':')[0] : '127.0.0.1';
          }
          const paths = protos.paths || {};
          if (Array.isArray(paths)) {
            for (const p of paths) {
              if (typeof p === 'string') activePathsDict[p] = { mode: 'inherit' };
              else if (p && p.path_id) activePathsDict[p.path_id] = p;
            }
          } else if (typeof paths === 'object' && paths !== null) {
            activePathsDict = paths;
          }
        } else {
          activeMtxCfg = selectedProvider?.config || {};
          activeSecurity = activeMtxCfg.security || {};
          const rawPaths = activeMtxCfg.paths || {};
          if (Array.isArray(rawPaths)) {
            for (const p of rawPaths) {
              if (typeof p === 'string') activePathsDict[p] = { mode: 'inherit' };
              else if (p && p.path_id) activePathsDict[p.path_id] = p;
            }
          } else if (typeof rawPaths === 'object' && rawPaths !== null) {
            activePathsDict = rawPaths;
          }
        }
        const configuredPaths = Object.keys(activePathsDict);

        const handleSelectProvider = (provId: number, isTls?: boolean) => {
          const prov = mediamtxProviders.find(p => p.id === provId);
          if (!prov) return;
          const pCfg = prov.config || {};
          const paths = pCfg.paths || {};
          let pKeys: string[] = [];
          let pathsDict: Record<string, any> = {};
          if (Array.isArray(paths)) {
            for (const p of paths) {
              if (typeof p === 'string') { pKeys.push(p); pathsDict[p] = { mode: 'inherit' }; }
              else if (p && p.path_id) { pKeys.push(p.path_id); pathsDict[p.path_id] = p; }
            }
          } else if (typeof paths === 'object' && paths !== null) {
            pKeys = Object.keys(paths);
            pathsDict = paths;
          }
          const firstPath = pKeys.length > 0 ? pKeys[0] : (config.path_id || 'stream1');
          const pathConf = pathsDict[firstPath] || {};

          let pubUser = '';
          let pubPass = '';
          if (pathConf.mode === 'custom') {
            pubUser = pathConf.publish_user || '';
            pubPass = pathConf.publish_pass || '';
          } else if (pathConf.mode !== 'open') {
            pubUser = pathConf.publish_user || pCfg.security?.publish_user || pCfg.publish_user || '';
            pubPass = pathConf.publish_pass || pCfg.security?.publish_pass || pCfg.publish_pass || '';
          }

          const useTls = isTls !== undefined ? isTls : Boolean(pCfg.ssl_enabled && pCfg.rtmps_enabled && config.tls);
          const port = useTls ? (pCfg.rtmps_port || 1936) : (pCfg.rtmp_port || 1935);
          const scheme = useTls ? 'rtmps' : 'rtmp';
          const authPrefix = pubUser ? `${encodeURIComponent(pubUser)}:${encodeURIComponent(pubPass)}@` : '';
          const genUrl = `${scheme}://${authPrefix}127.0.0.1:${port}/${firstPath}`;

          update({
            provider_service_id: prov.id,
            peer_node_id: undefined,
            peer_service_id: undefined,
            service_target: 'mediamtx',
            mediamtx_target_type: 'managed',
            host: '127.0.0.1',
            port: String(port),
            path_id: firstPath,
            publish_user: pubUser,
            publish_pass: pubPass,
            auth_user: pubUser,
            auth_pass: pubPass,
            mediamtx_mode: true,
            tls: useTls,
            url: genUrl,
          });
        };

        const handleSelectRemotePeer = (peerId: number, svcId: number, isTls?: boolean) => {
          const peer = remotePeers.find(p => p.id === peerId);
          if (!peer) return;
          const services = peer.cached_services || peer.cached_services_json || [];
          const svc = services.find((s: any) => s.id === svcId);
          if (!svc) return;

          let host = '127.0.0.1';
          try {
            host = new URL(peer.base_url).hostname;
          } catch {
            host = peer.base_url.replace(/https?:\/\//, '').split(':')[0];
          }

          const protos = svc.protocols || {};
          const paths = protos.paths || {};
          let pKeys: string[] = [];
          let pathsDict: Record<string, any> = {};
          if (Array.isArray(paths)) {
            for (const p of paths) {
              if (typeof p === 'string') { pKeys.push(p); pathsDict[p] = { mode: 'inherit' }; }
              else if (p && p.path_id) { pKeys.push(p.path_id); pathsDict[p.path_id] = p; }
            }
          } else if (typeof paths === 'object' && paths !== null) {
            pKeys = Object.keys(paths);
            pathsDict = paths;
          }
          const firstPath = pKeys.length > 0 ? pKeys[0] : (config.path_id || 'stream1');
          const pathConf = pathsDict[firstPath] || {};

          let pubUser = '';
          let pubPass = '';
          if (pathConf.mode === 'custom') {
            pubUser = pathConf.publish_user || '';
            pubPass = pathConf.publish_pass || '';
          } else if (pathConf.mode !== 'open') {
            pubUser = pathConf.publish_user || protos.security?.publish_user || '';
            pubPass = pathConf.publish_pass || protos.security?.publish_pass || '';
          }

          const useTls = isTls !== undefined ? isTls : Boolean(protos.rtmps_enabled && config.tls);
          const port = useTls ? (protos.rtmps_port || 1936) : (protos.rtmp_port || 1935);
          const scheme = useTls ? 'rtmps' : 'rtmp';
          const authPrefix = pubUser ? `${encodeURIComponent(pubUser)}:${encodeURIComponent(pubPass)}@` : '';
          const genUrl = `${scheme}://${authPrefix}${host}:${port}/${firstPath}`;

          update({
            peer_node_id: peer.id,
            peer_service_id: svc.id,
            provider_service_id: undefined,
            service_target: 'mediamtx',
            mediamtx_target_type: 'managed',
            host: host,
            port: String(port),
            path_id: firstPath,
            publish_user: pubUser,
            publish_pass: pubPass,
            auth_user: pubUser,
            auth_pass: pubPass,
            mediamtx_mode: true,
            tls: useTls,
            url: genUrl,
          });
        };

        const handleSelectPath = (val: string) => {
          const pathId = val === '__custom__' ? (config.path_id && !configuredPaths.includes(config.path_id) ? config.path_id : '') : val;
          const pathConf = activePathsDict[pathId] || {};
          let pubUser = '';
          let pubPass = '';
          if (pathConf.mode === 'custom') {
            pubUser = pathConf.publish_user || '';
            pubPass = pathConf.publish_pass || '';
          } else if (pathConf.mode !== 'open') {
            pubUser = pathConf.publish_user || activeSecurity?.publish_user || '';
            pubPass = pathConf.publish_pass || activeSecurity?.publish_pass || '';
          }

          const scheme = config.tls ? 'rtmps' : 'rtmp';
          const authPrefix = pubUser ? `${encodeURIComponent(pubUser)}:${encodeURIComponent(pubPass)}@` : '';
          const port = config.port || (config.tls ? '1936' : '1935');
          const genUrl = `${scheme}://${authPrefix}${currentHost}:${port}/${pathId || 'stream1'}`;

          update({
            path_id: pathId,
            publish_user: pubUser,
            publish_pass: pubPass,
            auth_user: pubUser,
            auth_pass: pubPass,
            url: genUrl,
          });
        };

        return (
          <div className="space-y-3">
            {/* Connection Mode Switch */}
            <div className="flex bg-[var(--input-bg)] p-0.5 rounded-lg border border-[var(--glass-border)]">
              <button
                type="button"
                className={`flex-1 py-1.5 px-3 text-xs font-semibold rounded-md transition-colors ${
                  !isMediaMtxMode
                    ? 'bg-amber-500/25 text-[var(--text-primary)] border border-amber-500/40 shadow-sm font-bold'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
                onClick={() => update({
                  mediamtx_mode: false,
                  service_target: 'manual',
                  path_id: undefined,
                  provider_service_id: undefined,
                  peer_node_id: undefined,
                  peer_service_id: undefined,
                  mediamtx_target_type: undefined,
                })}
              >
                {t('destinations.rtmpManualDirect', 'Manual Direct RTMP / RTMPS')}
              </button>
              <button
                type="button"
                className={`flex-1 py-1.5 px-3 text-xs font-semibold rounded-md transition-colors flex items-center justify-center gap-1.5 ${
                  isMediaMtxMode
                    ? 'bg-brand-lime/20 text-brand-lime border border-brand-lime/40 shadow-sm font-bold'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
                onClick={() => {
                  if (mediamtxProviders.length > 0) {
                    const defaultProv = mediamtxProviders.find(p => p.id === config.provider_service_id) || mediamtxProviders[0];
                    handleSelectProvider(defaultProv.id);
                  } else if (remoteMtxServices.length > 0) {
                    handleSelectRemotePeer(remoteMtxServices[0].peer.id, remoteMtxServices[0].svc.id);
                  } else {
                    update({
                      mediamtx_mode: true,
                      mediamtx_target_type: 'external',
                      service_target: 'mediamtx',
                      host: config.host && config.host !== '127.0.0.1' ? config.host : '',
                      port: config.port || '1935',
                      path_id: config.path_id || 'stream1',
                      url: `rtmp://${config.host || '127.0.0.1'}:${config.port || '1935'}/${config.path_id || 'stream1'}`,
                    });
                  }
                }}
              >
                <span>⚡</span>
                {t('destinations.rtmpMediaMtxHub', 'MediaMTX Hub Integration')}
              </button>
            </div>

            {isMediaMtxMode ? (
              <div className="space-y-2.5 bg-brand-lime/5 border border-brand-lime/20 rounded-lg p-3">
                <div className="flex items-center justify-between">
                  <span className="text-[10px] uppercase font-bold text-brand-lime tracking-wider flex items-center gap-1">
                    <span>⚡</span> {t('destinations.rtmpMediaMtxHub', 'MediaMTX Hub Integration')}
                  </span>
                  <span className="text-[10px] px-1.5 py-0.5 rounded bg-brand-lime/10 text-brand-lime font-mono">
                    {config.tls ? 'rtmps://' : 'rtmp://'}{currentHost}:{config.port || (config.tls ? '1936' : '1935')}
                  </span>
                </div>

                {/* Sub-selector: Managed Service vs Manual External Server */}
                <div className="flex bg-[var(--input-bg)] p-0.5 rounded-lg border border-[var(--glass-border)] text-xs">
                  <button
                    type="button"
                    disabled={!hasManagedProviders}
                    className={`flex-1 py-1 px-2 font-bold rounded transition-all flex items-center justify-center gap-1 ${
                      !isExternal && hasManagedProviders
                        ? 'bg-brand-lime/20 text-brand-lime border border-brand-lime/40 shadow-sm'
                        : 'text-[var(--text-secondary)] opacity-60 hover:text-[var(--text-primary)]'
                    }`}
                    onClick={() => {
                      if (mediamtxProviders.length > 0) {
                        const defaultProv = mediamtxProviders.find(p => p.id === config.provider_service_id) || mediamtxProviders[0];
                        if (defaultProv) handleSelectProvider(defaultProv.id);
                      } else if (remoteMtxServices.length > 0) {
                        handleSelectRemotePeer(remoteMtxServices[0].peer.id, remoteMtxServices[0].svc.id);
                      }
                    }}
                  >
                    <span>⚡</span> {t('destinations.managedService', 'Managed Service (Local & Peers)')} {!hasManagedProviders ? `(${t('common.none', 'None')})` : ''}
                  </button>
                  <button
                    type="button"
                    className={`flex-1 py-1 px-2 font-bold rounded transition-all flex items-center justify-center gap-1 ${
                      isExternal
                        ? 'bg-brand-lime/20 text-brand-lime border border-brand-lime/40 shadow-sm'
                        : 'text-[var(--text-secondary)] opacity-60 hover:text-[var(--text-primary)]'
                    }`}
                    onClick={() => update({
                      mediamtx_target_type: 'external',
                      provider_service_id: undefined,
                      peer_node_id: undefined,
                      peer_service_id: undefined,
                      service_target: 'mediamtx',
                      mediamtx_mode: true,
                      host: config.host && config.host !== '127.0.0.1' ? config.host : '',
                      port: config.port || '1935',
                      path_id: config.path_id || 'stream1',
                    })}
                  >
                    <span>🌐</span> {t('destinations.externalServer', 'Manual External Server (Unfederated Host)')}
                  </button>
                </div>

                {!isExternal && (selectedProvider || config.peer_node_id) ? (
                  <div className="space-y-2">
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('destinations.rtmpProviderHub', 'MediaMTX Provider Instance')}
                        </label>
                        <SearchableSelect
                          accent="lime"
                          wrapLabels
                          maxDropdownWidth={440}
                          buttonClassName="p-1.5 font-mono"
                          value={config.peer_node_id ? `peer:${config.peer_node_id}:${config.peer_service_id}` : String(config.provider_service_id || selectedProvider?.id || '')}
                          onChange={val => {
                            if (val.startsWith('peer:')) {
                              const [, pId, sId] = val.split(':');
                              handleSelectRemotePeer(parseInt(pId), parseInt(sId));
                            } else {
                              handleSelectProvider(parseInt(val));
                            }
                          }}
                          options={buildOutputProviderOptions(
                            mediamtxProviders,
                            remoteMtxServices,
                            t('destinations.localServices', 'Local Hubs (This Node)'),
                            t('destinations.remotePeers', 'Federated Remote Peers'),
                            p => `${p.name}${p.alias ? ` (${p.alias})` : ''} — Port ${p.config?.rtmp_port || 1935}`
                          )}
                        />
                      </div>

                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('destinations.rtmpPathId', 'Target Stream Path')}
                        </label>
                        <SearchableSelect
                          accent="lime"
                          wrapLabels
                          maxDropdownWidth={460}
                          buttonClassName="p-1.5"
                          value={configuredPaths.includes(config.path_id || '') ? (config.path_id || '') : '__custom__'}
                          onChange={val => handleSelectPath(val)}
                          options={[
                            ...configuredPaths.map(pName => ({
                              value: pName,
                              label: `/${pName} ${getOptionLockStatus('mediamtx', pName)}`,
                            })),
                            { value: '__custom__', label: `✎ ${t('destinations.customPathPrompt', 'Custom Path...')}` },
                          ]}
                        />
                      </div>
                    </div>

                    {/* TLS / RTMPS toggle if supported by hub */}
                    {activeMtxCfg.ssl_enabled && activeMtxCfg.rtmps_enabled && (
                      <div className="flex items-center justify-between p-2 bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg">
                        <div className="text-xs">
                          <span className="font-bold text-[var(--text-primary)] flex items-center gap-1.5">
                            🔒 {t('destinations.enableRtmps', 'Encrypted RTMPS Push (TLS)')}
                          </span>
                          <span className="text-[10px] text-[var(--text-secondary)] block">
                            Port :{activeMtxCfg.rtmps_port || 1936}
                          </span>
                        </div>
                        <input
                          type="checkbox"
                          checked={Boolean(config.tls)}
                          onChange={e => {
                            if (config.peer_node_id && config.peer_service_id) {
                              handleSelectRemotePeer(config.peer_node_id, config.peer_service_id, e.target.checked);
                            } else if (selectedProvider) {
                              handleSelectProvider(selectedProvider.id, e.target.checked);
                            }
                          }}
                          className="accent-brand-lime cursor-pointer w-4 h-4"
                        />
                      </div>
                    )}

                    {(!config.path_id || !configuredPaths.includes(config.path_id)) && (
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('destinations.customPathSlug', 'Custom Path Slug')}
                        </label>
                        <input
                          type="text"
                          placeholder="e.g. live1, channel_master"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                          value={config.path_id || ''}
                          onChange={e => {
                            const newPath = e.target.value.replace(/[^a-zA-Z0-9_\-\/]/g, '');
                            const scheme = config.tls ? 'rtmps' : 'rtmp';
                            const pubUser = config.publish_user || config.auth_user || '';
                            const pubPass = config.publish_pass || config.auth_pass || '';
                            const authPrefix = pubUser ? `${encodeURIComponent(pubUser)}:${encodeURIComponent(pubPass)}@` : '';
                            update({
                              path_id: newPath,
                              url: `${scheme}://${authPrefix}${currentHost}:${config.port || (config.tls ? 1936 : 1935)}/${newPath}`,
                            });
                          }}
                        />
                      </div>
                    )}

                    {/* Resource collision warning banner */}
                    {renderCollisionWarning(getResourceLock('mediamtx', config.path_id || ''), config.path_id || '')}

                    {/* Generated URL & Auto-computed field */}
                    <div>
                      <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                        {t('destinations.generatedRtmpUrl', 'Generated Target RTMP URL')}
                      </label>
                      <input
                        type="text"
                        readOnly
                        className="w-full bg-[var(--input-bg)] border border-brand-lime/40 rounded-lg p-1.5 text-xs font-mono text-brand-lime select-all cursor-pointer"
                        value={config.url || ''}
                      />
                    </div>
                  </div>
                ) : (
                  /* Remote Hub Mode */
                  <div className="space-y-2">
                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.remoteHostIp', 'Remote Host / IP')}<span className="text-red-500 ml-0.5">*</span>
                        </label>
                        <input
                          type="text"
                          placeholder="e.g. mediamtx.mycorp.lan"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                          value={config.host || ''}
                          onChange={e => {
                            const h = e.target.value;
                            const port = config.port || '1935';
                            const path = config.path_id || 'stream1';
                            update({ host: h, url: `rtmp://${h}:${port}/${path}` });
                          }}
                        />
                      </div>
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('destinations.port', 'Port')}
                        </label>
                        <input
                          type="text"
                          placeholder="1935"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                          value={config.port || '1935'}
                          onChange={e => {
                            const p = e.target.value;
                            update({ port: p, url: `rtmp://${config.host || '127.0.0.1'}:${p}/${config.path_id || 'stream1'}` });
                          }}
                        />
                      </div>
                    </div>
                    <div>
                      <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                        {t('destinations.generatedRtmpUrl', 'Generated Target RTMP URL')}
                      </label>
                      <input
                        type="text"
                        readOnly
                        className="w-full bg-[var(--input-bg)] border border-brand-lime/40 rounded-lg p-1.5 text-xs font-mono text-brand-lime select-all"
                        value={config.url || ''}
                      />
                    </div>
                  </div>
                )}
              </div>
            ) : (
              /* Manual Standalone RTMP Mode */
              <div className="space-y-1.5">
                <label htmlFor="dest-rtmp-url" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                  {t('destinations.streamUrl')}<span className="text-red-500 ml-0.5">*</span>
                </label>
                <input
                  type="text"
                  id="dest-rtmp-url"
                  name="url"
                  placeholder="RTMP URL (rtmp://server/live/key)"
                  className={`w-full bg-[var(--input-bg)] border rounded-lg p-1.5 text-xs outline-none font-mono placeholder-white/20 ${
                    validationErrors?.url
                      ? 'border-red-500/50 focus:border-red-500 bg-red-500/5'
                      : 'border-[var(--glass-border)] focus:border-purple-400'
                  }`}
                  value={config.url || ''}
                  onChange={e => update({ url: e.target.value })}
                />
                {validationErrors?.url && (
                  <span className="text-[10px] text-red-400 block mt-1">{validationErrors.url}</span>
                )}
              </div>
            )}
          </div>
        );
      })()}

      {config.type === 'ndi' && (
        <div className="space-y-2">
          {!avahiAvailable && (
            <div className="bg-brand-orange/10 border border-brand-orange/20 text-brand-orange text-xs p-2.5 rounded-lg leading-relaxed font-bold mb-2 flex flex-col gap-1">
              <div>{t('destinations.ndiAvahiWarning')}</div>
              <div>{t('destinations.ndiAvahiCommandHint')}</div>
            </div>
          )}
          <div>
            <label htmlFor="dest-ndi-path" className="text-[9px] text-text-secondary uppercase font-bold block mb-0.5">
              {t('destinations.ndiStreamName')}<span className="text-red-500 ml-0.5">*</span>
            </label>
            <input
              type="text"
              id="dest-ndi-path"
              name="path"
              placeholder="e.g. MY-ENCODER-OUT"
              className={`w-full bg-white/5 border rounded-lg p-1.5 text-xs outline-none font-mono placeholder-white/20 ${
                validationErrors?.path
                  ? 'border-red-500/50 focus:border-red-500 bg-red-500/5'
                  : 'border-white/10'
              }`}
              value={config.path || ''} onChange={e => update({ path: e.target.value })}
            />
            {validationErrors?.path && (
              <span className="text-[10px] text-red-400 block mt-1">{validationErrors.path}</span>
            )}
          </div>
          <div className="p-2 bg-purple-500/10 border border-purple-500/20 rounded-lg text-[10px] text-purple-300 space-y-0.5">
            <div className="flex items-center gap-1 font-bold">
              <span>{t('destinations.ndiSpecsLocked')}</span>
            </div>
            <ul className="list-disc pl-3.5 space-y-0.5 text-text-secondary">
              <li>Format: <code className="text-purple-300 font-mono text-[9px]">libndi_newtek</code></li>
              <li>Pixel Format: <code className="text-purple-300 font-mono text-[9px]">uyvy422</code></li>
              <li>Framerate / Resolution: Dynamic (pass-through)</li>
            </ul>
          </div>
        </div>
      )}

      {config.type === 'decklink' && (
        <div className="space-y-2">
          <div className="p-2 bg-purple-500/10 border border-purple-500/20 rounded-lg text-[10px] text-purple-300 flex items-start gap-1.5">
            <span className="text-xs">ℹ️</span>
            <div>
              {t('destinations.decklinkNotice')}
            </div>
          </div>
          <div>
            <label htmlFor="dest-decklink-device" className="text-[9px] text-text-secondary uppercase font-bold block mb-0.5">
              {t('destinations.deviceNameIndex')}<span className="text-red-500 ml-0.5">*</span>
            </label>
            {loadingDevices ? (
              <div className="text-[10px] text-text-secondary animate-pulse">{t('sources.loadingDevices')}</div>
            ) : devices.length === 0 ? (
              <div className="space-y-1.5">
                <div className="text-[10px] text-amber-500 font-medium">{t('destinations.noDecklinkOutputs')}</div>
                <input
                  type="text"
                  id="dest-decklink-device"
                  name="device"
                  placeholder="Device Name (e.g. DeckLink Mini Monitor)"
                  className={`w-full bg-white/5 border rounded-lg p-1.5 text-xs outline-none placeholder-white/20 ${
                    validationErrors?.device
                      ? 'border-red-500/50 focus:border-red-500 bg-red-500/5'
                      : 'border-white/10'
                  }`}
                  value={config.device || ''}
                  onChange={e => update({ device: e.target.value, device_label: undefined })}
                />
                {validationErrors?.device && (
                  <span className="text-[10px] text-red-400 block mt-1">{validationErrors.device}</span>
                )}
              </div>
            ) : (
              <div className="space-y-1.5">
                <div className="flex gap-1.5">
                  {!manualDeviceMode ? (
                    <SearchableSelect
                      id="dest-decklink-device"
                      accent="lime"
                      wrapLabels
                      maxDropdownWidth={440}
                      buttonClassName={`p-1.5 ${validationErrors?.device ? '!border-red-500/50 !bg-red-500/5' : ''}`}
                      value={effectiveDecklinkKey}
                      onChange={val => {
                        if (val === '__manual__') {
                          setManualDeviceMode(true);
                          update({ device: '', device_label: undefined });
                        } else {
                          const cap = decklinkDeviceDetails[val] || null;
                          update({
                            device: val,
                            device_label: val && cap ? formatDecklinkDeviceLabel(val, cap, t) : undefined,
                          });
                        }
                      }}
                      options={[
                        { value: '', label: t('sources.selectDevice') },
                        ...devices.map(d => {
                          const cap = decklinkDeviceDetails[d] || null;
                          const evalRes = evaluatePhysicalDeviceUsage(
                            physicalBindings,
                            'decklink',
                            d,
                            'output',
                            currentProcessId,
                            isTask,
                            cap
                          );
                          return {
                            value: d,
                            label: `${formatDecklinkDeviceLabel(d, cap, t)}${formatPhysicalDeviceOptionSuffix(evalRes, t, cap)}`,
                          };
                        }),
                        { value: '__manual__', label: t('sources.manualInput') },
                      ]}
                    />
                  ) : (
                    <div className="flex w-full gap-1.5">
                      <input
                        type="text"
                        id="dest-decklink-device"
                        name="device"
                        placeholder="Device Name"
                        className={`w-full bg-white/5 border rounded-lg p-1.5 text-xs outline-none placeholder-white/20 ${
                          validationErrors?.device
                            ? 'border-red-500/50 focus:border-red-500 bg-red-500/5'
                            : 'border-white/10'
                        }`}
                        value={config.device || ''}
                        onChange={e => update({ device: e.target.value, device_label: undefined })}
                      />
                      <button
                        type="button"
                        className="px-2.5 bg-white/10 hover:bg-white/20 rounded-lg text-xs transition-colors"
                        onClick={() => {
                          setManualDeviceMode(false);
                          const firstDev = devices[0] || '';
                          const cap = firstDev ? decklinkDeviceDetails[firstDev] || null : null;
                          update({
                            device: firstDev,
                            device_label: firstDev && cap ? formatDecklinkDeviceLabel(firstDev, cap, t) : undefined,
                          });
                        }}
                      >
                        {t('common.list')}
                      </button>
                    </div>
                  )}
                </div>
                {validationErrors?.device && (
                  <span className="text-[10px] text-red-400 block mt-1">{validationErrors.device}</span>
                )}
                {!manualDeviceMode &&
                  config.device &&
                  resolvedDecklinkValue &&
                  resolvedDecklinkValue !== config.device &&
                  selectedDecklinkCapability?.is_duplicate_name && (() => {
                    const humanLabel = formatDecklinkDeviceLabel(resolvedDecklinkValue, selectedDecklinkCapability, t);
                    return (
                      <div className="flex flex-wrap items-center justify-between gap-2 p-2 rounded-lg bg-amber-500/10 border border-amber-500/30 text-[11px] text-[var(--text-primary)]">
                        <span className="text-[var(--text-secondary)]">
                          ⚠️ {t('physicalDeviceUsage.legacyNameHint', { label: humanLabel })}
                        </span>
                        <button
                          type="button"
                          onClick={() =>
                            update({
                              device: resolvedDecklinkValue,
                              device_label: humanLabel,
                            })
                          }
                          className="px-2 py-0.5 rounded bg-brand-lime text-black font-bold text-[10px] hover:opacity-90 cursor-pointer shrink-0"
                        >
                          {t('physicalDeviceUsage.pinCardBtn', { label: humanLabel })}
                        </button>
                      </div>
                    );
                  })()}
              </div>
            )}
            <PhysicalDeviceUsageBanner
              evaluation={selectedDecklinkEvaluation}
              deviceLabel={formatDecklinkDeviceLabel(effectiveDecklinkKey, selectedDecklinkCapability, t)}
              currentDirection="output"
              capability={selectedDecklinkCapability}
              sdkCompatibility={decklinkSdkCompat}
            />
          </div>

          <div>
            <label htmlFor="dest-decklink-format-code" className="text-[9px] text-text-secondary uppercase font-bold block mb-0.5">{t('destinations.outputFormatCode')}</label>
            {manualDeviceMode ? (
              <div className="grid grid-cols-3 gap-2">
                <input
                  type="text"
                  id="dest-decklink-format-code"
                  name="format_code"
                  placeholder="Format (e.g. Hp25)"
                  className="col-span-1 bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none font-mono"
                  value={config.format_code || ''}
                  onChange={e => update({ format_code: e.target.value })}
                />
                <input
                  type="text"
                  id="dest-decklink-video-size"
                  name="video_size"
                  placeholder="Resolution (e.g. 1920x1080)"
                  className="col-span-1 bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none font-mono"
                  value={config.video_size || ''}
                  onChange={e => update({ video_size: e.target.value })}
                />
                <input
                  type="text"
                  id="dest-decklink-framerate"
                  name="framerate"
                  placeholder="FPS (e.g. 25)"
                  className="col-span-1 bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none font-mono"
                  value={config.framerate || ''}
                  onChange={e => update({ framerate: e.target.value })}
                />
              </div>
            ) : loadingFormats ? (
              <div className="text-[10px] text-text-secondary animate-pulse">{t('sources.loadingFormats')}</div>
            ) : formats.length === 0 ? (
              <div className="grid grid-cols-3 gap-2">
                <input
                  type="text"
                  id="dest-decklink-format-code"
                  name="format_code"
                  placeholder="Format (e.g. Hp25)"
                  className="col-span-1 bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none font-mono"
                  value={config.format_code || ''}
                  onChange={e => update({ format_code: e.target.value })}
                />
                <input
                  type="text"
                  id="dest-decklink-video-size"
                  name="video_size"
                  placeholder="Resolution (e.g. 1920x1080)"
                  className="col-span-1 bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none font-mono"
                  value={config.video_size || ''}
                  onChange={e => update({ video_size: e.target.value })}
                />
                <input
                  type="text"
                  id="dest-decklink-framerate"
                  name="framerate"
                  placeholder="FPS (e.g. 25)"
                  className="col-span-1 bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none font-mono"
                  value={config.framerate || ''}
                  onChange={e => update({ framerate: e.target.value })}
                />
              </div>
            ) : (
              <div className="space-y-1.5">
                <SearchableSelect
                  id="dest-decklink-format-code"
                  accent="lime"
                  wrapLabels
                  maxDropdownWidth={440}
                  buttonClassName="p-1.5 font-mono"
                  value={config.format_code || ''}
                  onChange={val => handleFormatChange(val)}
                  options={orderDecklinkFormatOptions(formats, broadcastStandard, t('sources.defaultAutoSdk'))}
                />
                
                {config.format_code && (
                  <div className="flex gap-4 px-1 text-[10px] text-text-secondary font-mono">
                    <div>{t('destinations.forcedResolution')} <span className="text-purple-300">{config.video_size || 'Auto'}</span></div>
                    <div>{t('destinations.forcedFramerate')} <span className="text-purple-300">{config.framerate || 'Auto'}</span></div>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}

      {config.type === 'file' && (() => {
        const isManagedOutput =
          config.media_source_mode === 'managed' ||
          (config.media_source_mode !== 'manual' && Boolean(config.media_folder_id));

        const serviceContainers = hasVideo ? RECORDING_CONTAINERS_VIDEO : RECORDING_CONTAINERS_AUDIO;
        const effectiveContainerVal = resolveEffectiveFileContainer(config.container, hasVideo, Boolean(isTask));
        const activeServiceContainerSpec =
          serviceContainers.find((c) => c.value === effectiveContainerVal) ||
          serviceContainers[0];

        const segDur = Number(config.segment_duration_seconds) || 1800;
        const alignToClock = Boolean(config.align_to_clock);
        const wallclockDurationValid = isValidWallclockSegmentDuration(segDur);
        const wallclockDurationInvalid = !isTask && alignToClock && !wallclockDurationValid;
        const isPresetSeg = SEGMENT_DURATION_PRESETS.some((p) => p.seconds === segDur);
        const maxSegs = Number(config.max_segments ?? 0);
        const isVideoCopy = codecConfig?.vcodec === 'copy';
        const effectiveCollision = config.output_collision_mode || (scheduleType === 'recurring' ? 'timestamp' : 'overwrite');

        const cronIntervalSec = isTask && scheduleType === 'recurring'
          ? estimateCronIntervalSeconds(scheduleCron)
          : null;
        const showsContinuousTaskWarning = Boolean(
          isTask &&
          scheduleType === 'recurring' &&
          cronIntervalSec &&
          (durationType === 'infinite' || (durationType === 'timer' && durationSeconds >= 0.8 * cronIntervalSec))
        );

        const taskContainers = hasVideo ? CONTAINERS : AUDIO_TASK_CONTAINERS;
        const activeContainerVal = isTask
          ? effectiveContainerVal
          : activeServiceContainerSpec.value;

        const folderDisplay = config.relative_path || (config.media_folder_id ? `#${config.media_folder_id}` : '');
        const storageDisplay = storages.find((s: any) => s.id === config.storage_id)?.name || '';
        const livePattern = isManagedOutput
          ? buildOutputPatternPreview({
              folderRelativeDir: folderDisplay,
              filenamePrefix: config.filename_prefix,
              container: activeContainerVal,
              isTask,
              collisionMode: effectiveCollision,
              alignToClock,
            })
          : buildOutputPatternPreview({
              folderRelativeDir: undefined,
              filenamePrefix: config.filename_prefix || config.relative_path || config.path,
              container: activeContainerVal,
              isTask,
              collisionMode: effectiveCollision,
              alignToClock,
            });

        return (
          <div className="space-y-3">
            {/* Dual Mode Toggle: Media Manager vs Manual Path */}
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <div className="flex items-center gap-1.5 bg-[var(--input-bg)] p-1 rounded-lg border border-[var(--glass-border)] w-fit">
                <button
                  type="button"
                  onClick={() => update({ media_source_mode: 'managed' })}
                  className={`px-2.5 py-1 rounded-md text-[10px] font-bold uppercase tracking-wider transition-all cursor-pointer ${
                    isManagedOutput
                      ? 'bg-brand-lime text-black shadow-sm'
                      : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                  }`}
                >
                  {t('destinations.mediaManagerMode', 'Media Manager')}
                </button>
                <button
                  type="button"
                  onClick={() => update({ media_source_mode: 'manual', media_folder_id: null })}
                  className={`px-2.5 py-1 rounded-md text-[10px] font-bold uppercase tracking-wider transition-all cursor-pointer ${
                    !isManagedOutput
                      ? 'bg-brand-lime text-black shadow-sm'
                      : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                  }`}
                >
                  {t('destinations.manualPathMode', 'Manual Path')}
                </button>
              </div>

              <span className="text-[10px] font-bold uppercase px-2 py-0.5 rounded bg-[var(--input-bg)] border border-[var(--glass-border)] text-[var(--text-secondary)]">
                {isTask
                  ? t('destinations.taskOutputBadge', 'Task Output (Bounded)')
                  : t('destinations.serviceRecordingBadge', '24/7 Segmented Recorder')}
              </span>
            </div>

            {isManagedOutput ? (
              <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
                <div className="md:col-span-2 p-2.5 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)] flex items-center justify-between gap-2">
                  <div className="min-w-0">
                    <span className="text-[9px] uppercase font-bold text-[var(--text-secondary)] block">
                      {t('destinations.targetFolderLabel', 'Target Media Folder')}
                    </span>
                    <div className="text-xs font-mono font-bold text-[var(--text-primary)] truncate">
                      {config.media_folder_id
                        ? `${storageDisplay ? `${storageDisplay} / ` : ''}${folderDisplay || 'Local / Owner'}`
                        : t('destinations.noFolderSelected', 'Select a writable folder...')}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => setShowMediaFolderPicker(true)}
                    className="px-3 py-1.5 rounded-lg bg-brand-lime/15 hover:bg-brand-lime/25 text-brand-lime border border-brand-lime/40 text-xs font-bold shrink-0 cursor-pointer flex items-center gap-1.5"
                  >
                    <MediaLibraryIcon size={13} />
                    <span>{t('destinations.selectFolderBtn', 'Select Folder')}</span>
                  </button>
                </div>

                <div>
                  <label htmlFor="dest-file-prefix" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                    {t('destinations.filenamePrefix', 'Filename Prefix')}<span className="text-red-500 ml-0.5">*</span>
                  </label>
                  <input
                    type="text"
                    id="dest-file-prefix"
                    placeholder={isTask ? 'task_output' : 'recording'}
                    className={`w-full bg-[var(--input-bg)] border rounded-lg p-2 text-xs font-mono outline-none focus:border-brand-lime text-[var(--text-primary)] ${
                      validationErrors?.filename_prefix ? 'border-red-500/50 bg-red-500/5' : 'border-[var(--glass-border)]'
                    }`}
                    value={config.filename_prefix ?? ''}
                    onChange={(e) => update({ filename_prefix: e.target.value })}
                  />
                </div>
              </div>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                <div>
                  <label htmlFor="dest-file-storage" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                    {t('destinations.mediaStorage')}<span className="text-red-500 ml-0.5">*</span>
                  </label>
                  <SearchableSelect
                    id="dest-file-storage"
                    accent="lime"
                    wrapLabels
                    maxDropdownWidth={440}
                    buttonClassName={`p-1.5 ${validationErrors?.storage_id || validationErrors?.path ? '!border-red-500/50 !bg-red-500/5' : ''}`}
                    value={config.storage_id ? String(config.storage_id) : ''}
                    onChange={val => {
                      const sid = val ? Number(val) : null;
                      const st = storages.find((s: any) => s.id === sid);
                      const rel = config.relative_path || '';
                      const full = st?.path ? (rel ? `${st.path.replace(/\/+$/, '')}/${rel.replace(/^\/+/, '')}` : st.path) : '';
                      update({ storage_id: sid, path: full });
                    }}
                    options={[
                      { value: '', label: t('sources.selectStorage') },
                      ...storages.filter((s: any) => s.type === 'media').map((s: any) => ({
                        value: String(s.id),
                        label: `${s.name} (${s.path})`,
                      })),
                    ]}
                  />
                </div>
                <div>
                  <label htmlFor="dest-file-relative-path" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                    {config.storage_id ? t('destinations.relativePathFilename') : t('destinations.manualOutputPath', 'Output Path / Prefix')}
                    <span className="text-red-500 ml-0.5">*</span>
                  </label>
                  <input
                    type="text"
                    id="dest-file-relative-path"
                    name="relative_path"
                    placeholder="e.g. _cloudhub/recordings/feed.mp4"
                    className={`w-full bg-[var(--input-bg)] border rounded-lg p-1.5 text-xs outline-none placeholder-[var(--text-secondary)]/40 focus:border-brand-lime text-[var(--text-primary)] font-mono ${
                      validationErrors?.relative_path || validationErrors?.path
                        ? 'border-red-500/50 focus:border-red-500 bg-red-500/5'
                        : validationWarnings?.path
                          ? 'border-amber-500/50 focus:border-amber-500 bg-amber-500/5'
                          : 'border-[var(--glass-border)]'
                    }`}
                    value={config.storage_id ? (config.relative_path || '') : (config.path || config.relative_path || '')}
                    onChange={e => {
                      const rel = e.target.value;
                      if (config.storage_id) {
                        const st = storages.find((s: any) => s.id === config.storage_id);
                        const full = st?.path ? (rel ? `${st.path.replace(/\/+$/, '')}/${rel.replace(/^\/+/, '')}` : st.path) : '';
                        update({ relative_path: rel, path: full });
                      } else {
                        update({ path: rel, relative_path: rel });
                      }
                    }}
                  />
                </div>
              </div>
            )}

            {/* Container & Entity-Specific Recording Settings */}
            {!isTask ? (
              <div className="p-3 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)] space-y-3">
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                  <div>
                    <label htmlFor="dest-file-container" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-1">
                      {t('destinations.container')}
                    </label>
                    <select
                      id="dest-file-container"
                      name="container"
                      className="w-full bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs outline-none focus:border-brand-lime text-[var(--text-primary)]"
                      value={activeServiceContainerSpec.value}
                      onChange={(e) => update({ container: e.target.value })}
                    >
                      {serviceContainers.map((c) => (
                        <option key={c.value} value={c.value}>
                          {c.label}{c.recommended ? ` (${t('common.recommended', 'Recommended')})` : ''}
                        </option>
                      ))}
                    </select>
                    <div className="flex items-center gap-1.5 mt-1.5 flex-wrap">
                      <span
                        className={`text-[9px] font-bold uppercase px-1.5 py-0.5 rounded border ${
                          activeServiceContainerSpec.browserPlayable
                            ? 'bg-cyan-500/15 text-cyan-400 border-cyan-500/30'
                            : 'bg-[var(--bg-card)] text-[var(--text-secondary)] border-[var(--glass-border)]'
                        }`}
                      >
                        {activeServiceContainerSpec.browserPlayable
                          ? t('destinations.webPreviewYes', 'Web Preview')
                          : t('destinations.downloadOnlyBadge', 'Download Only')}
                      </span>
                    </div>
                  </div>

                  <div>
                    <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-1">
                      {t('destinations.segmentDuration', 'Segment Duration')}
                    </label>
                    <div className="flex flex-wrap gap-1 mb-1.5">
                      {SEGMENT_DURATION_PRESETS.map((p) => (
                        <button
                          key={p.seconds}
                          type="button"
                          onClick={() => update({ segment_duration_seconds: p.seconds })}
                          className={`px-2 py-0.5 rounded text-[10px] font-bold border cursor-pointer ${
                            segDur === p.seconds
                              ? 'bg-brand-lime text-black border-brand-lime'
                              : 'bg-[var(--bg-card)] text-[var(--text-secondary)] border-[var(--glass-border)]'
                          }`}
                        >
                          {p.label}
                        </button>
                      ))}
                    </div>
                    <input
                      type="number"
                      min={60}
                      max={86400}
                      className={`w-full bg-[var(--bg-card)] border rounded-lg px-2.5 py-1 text-xs font-mono text-[var(--text-primary)] outline-none ${
                        wallclockDurationInvalid || validationErrors?.segment_duration_seconds
                          ? 'border-red-500/70 bg-red-500/10 focus:border-red-500'
                          : 'border-[var(--glass-border)] focus:border-brand-lime'
                      }`}
                      value={segDur}
                      onChange={(e) => update({ segment_duration_seconds: Math.max(60, Math.min(86400, parseInt(e.target.value || '1800', 10) || 1800)) })}
                    />
                    {!isPresetSeg && (
                      <span className="text-[9px] text-[var(--text-secondary)] block mt-0.5">
                        {Math.round(segDur / 60)} min
                      </span>
                    )}
                  </div>

                  <div>
                    <label htmlFor="dest-max-segments" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-1">
                      {t('destinations.maxSegmentsRetention', 'Max Kept Segments (FIFO)')}
                    </label>
                    <input
                      id="dest-max-segments"
                      type="number"
                      min={0}
                      max={10000}
                      className="w-full bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs font-mono text-[var(--text-primary)] outline-none focus:border-brand-lime"
                      value={maxSegs}
                      onChange={(e) => update({ max_segments: Math.max(0, parseInt(e.target.value || '0', 10) || 0) })}
                    />
                    <span className="text-[9px] text-[var(--text-secondary)] block mt-1">
                      {maxSegs === 0
                        ? t('destinations.maxSegmentsUnlimitedHint', '0 = Keep all segments (rely on Media Cleanup task).')
                        : t('destinations.maxSegmentsLimitHint', 'Deletes oldest closed segment above {{count}}.', { count: maxSegs })}
                    </span>
                  </div>
                </div>

                {/* Wallclock Alignment Option */}
                <div className="p-2.5 rounded-lg bg-[var(--bg-card)] border border-[var(--glass-border)] space-y-1.5">
                  <label className="flex items-center gap-2 text-xs font-bold text-[var(--text-primary)] cursor-pointer select-none">
                    <input
                      type="checkbox"
                      checked={alignToClock}
                      onChange={(e) => update({ align_to_clock: e.target.checked })}
                      className="accent-brand-lime w-3.5 h-3.5 cursor-pointer"
                    />
                    <span>{t('destinations.alignToWallclock', 'Align segments to wallclock boundaries')}</span>
                  </label>

                  {alignToClock && !wallclockDurationInvalid && (
                    <div className="space-y-1 pl-5">
                      <div className="text-[11px] font-mono text-brand-lime">
                        {t('destinations.wallclockBoundariesPreview', 'Clock cuts: {{examples}}', {
                          examples: formatWallclockBoundaryExamples(segDur),
                        })}
                      </div>
                      <div className="text-[10px] text-[var(--text-secondary)] leading-snug">
                        {t(
                          'destinations.wallclockFifoDstHint',
                          'Appends timezone suffix (_TZ) to prevent DST overlap collisions. Partial startup/recovery segments align at the next boundary and count toward Max Kept Segments (FIFO).'
                        )}
                      </div>
                    </div>
                  )}

                  {wallclockDurationInvalid && (
                    <div className="pl-5 text-[11px] text-red-400 font-medium leading-snug">
                      ⚠{' '}
                      {t(
                        'destinations.wallclockDurationError',
                        'Wallclock alignment requires a segment duration that evenly divides 1 hour (60s–3600s, e.g. 5m, 10m, 15m, 20m, 30m, 60m).'
                      )}
                    </div>
                  )}
                </div>

                <div className="text-[10px] text-[var(--text-secondary)]">
                  {t('destinations.allContainersCrashSafeNote', 'All selectable recording containers are crash-safe and remain readable on unexpected drops.')}
                </div>

                {hasVideo && (
                  <div className="text-[10px] text-[var(--text-secondary)]">
                    {isVideoCopy
                      ? t('destinations.copyKeyframeCutHint', 'Video codec is Copy: segments split cleanly on incoming stream keyframes without frame loss.')
                      : t('destinations.reencodeKeyframeCutHint', 'Re-encoding forces clean keyframes at exact segment boundaries (-force_key_frames).')}
                  </div>
                )}

                <div className="text-[11px] font-mono text-brand-lime bg-[var(--bg-card)] px-2.5 py-1.5 rounded-lg border border-brand-lime/25 truncate" title={livePattern}>
                  {t('destinations.outputPatternPreview', 'Pattern')}: {livePattern}
                </div>
              </div>
            ) : (
              <div className="p-3 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)] space-y-2.5">
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  <div>
                    <label htmlFor="dest-file-container" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-1">
                      {t('destinations.container')}
                    </label>
                    <select
                      id="dest-file-container"
                      name="container"
                      className="w-full bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs outline-none focus:border-brand-lime text-[var(--text-primary)]"
                      value={activeContainerVal}
                      onChange={(e) => update({ container: e.target.value })}
                    >
                      {taskContainers.map((c) => (
                        <option key={c.value} value={c.value}>{c.label}</option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-1">
                      {t('destinations.outputCollisionMode', 'File Naming / Collision Mode')}
                    </label>
                    <div className="flex items-center gap-1.5 bg-[var(--bg-card)] p-1 rounded-lg border border-[var(--glass-border)]">
                      <button
                        type="button"
                        onClick={() => update({ output_collision_mode: 'timestamp' })}
                        className={`flex-1 py-1 px-2 rounded text-[10px] font-bold uppercase cursor-pointer transition-all ${
                          effectiveCollision === 'timestamp'
                            ? 'bg-brand-lime text-black'
                            : 'text-[var(--text-secondary)]'
                        }`}
                      >
                        {t('destinations.collisionTimestamp', 'Append Timestamp')}
                      </button>
                      <button
                        type="button"
                        onClick={() => update({ output_collision_mode: 'overwrite' })}
                        className={`flex-1 py-1 px-2 rounded text-[10px] font-bold uppercase cursor-pointer transition-all ${
                          effectiveCollision === 'overwrite'
                            ? 'bg-brand-orange text-black'
                            : 'text-[var(--text-secondary)]'
                        }`}
                      >
                        {t('destinations.collisionOverwrite', 'Overwrite (-y)')}
                      </button>
                    </div>
                  </div>
                </div>

                <div className="text-[11px] font-mono text-brand-lime bg-[var(--bg-card)] px-2.5 py-1.5 rounded-lg border border-brand-lime/25 truncate" title={livePattern}>
                  {t('destinations.outputPatternPreview', 'Output')}: {livePattern}
                </div>

                {showsContinuousTaskWarning && (
                  <div className="p-2.5 rounded-lg bg-amber-500/10 border border-amber-500/35 text-amber-400 text-[11px] leading-snug">
                    ℹ {t('destinations.taskContinuousAntipatternBanner', 'This recurring task appears configured for near-continuous recording. Consider creating a 24/7 Service with Local Recording output instead: it provides crash-safe segmentation and automatic FIFO segment retention.')}
                  </div>
                )}
              </div>
            )}

            {(validationErrors?.storage_id || validationErrors?.relative_path || validationErrors?.path || validationErrors?.media_folder_id || validationErrors?.filename_prefix || validationErrors?.segment_duration_seconds) && (
              <span className="text-[10px] text-red-400 block mt-1">
                {validationErrors.segment_duration_seconds || validationErrors.media_folder_id || validationErrors.filename_prefix || validationErrors.storage_id || validationErrors.relative_path || validationErrors.path}
              </span>
            )}
            {validationWarnings?.path && !(validationErrors?.storage_id || validationErrors?.relative_path || validationErrors?.path) && (
              <span className="text-[10px] text-amber-400 block mt-1">{validationWarnings.path}</span>
            )}

            {showMediaFolderPicker && (
              <MediaPickerModal
                mode="selectFolder"
                initialStorageId={config.storage_id ?? null}
                initialFolderId={config.media_folder_id ?? null}
                initialFilenamePrefix={config.filename_prefix || ''}
                container={activeContainerVal}
                isTask={isTask}
                collisionMode={effectiveCollision}
                onClose={() => setShowMediaFolderPicker(false)}
                onSelectFolder={({ storage, folder, filenamePrefix }) => {
                  update({
                    media_source_mode: 'managed',
                    media_folder_id: folder.id,
                    storage_id: storage.id,
                    relative_path: folder.relative_dir,
                    filename_prefix: filenamePrefix,
                  });
                }}
              />
            )}
          </div>
        );
      })()}

      {config.type === 'icecast' && (() => {
        const icecastProviders = providers.filter(p => p.service_type === 'icecast_server');
        const remoteIcecastServices = remotePeers.flatMap(peer =>
          (peer.cached_services || peer.cached_services_json || [])
            .filter((s: any) => s.service_type === 'icecast_server')
            .map((s: any) => ({ peer, svc: s }))
        );
        const hasManagedIcecast = icecastProviders.length > 0 || remoteIcecastServices.length > 0;
        const isManagedMode = Boolean(
          config.icecast_mode === 'local' ||
          config.icecast_mode === 'managed' ||
          config.peer_node_id ||
          (config.icecast_mode !== 'remote' && hasManagedIcecast && config.provider_service_id)
        );
        const selectedProvider = icecastProviders.find(p => p.id === config.provider_service_id) || icecastProviders[0];

        // Resolve active icecast configuration (Local vs Peer)
        let availableMounts: any[] = [];
        let activePass = 'hackme';
        let activeTls = false;
        let activeLegacy = false;
        let activePort = '8000';
        let currentHost = '127.0.0.1';
        let statusBadge = 'stopped';

        if (config.peer_node_id) {
          const peer = remotePeers.find(p => p.id === config.peer_node_id);
          const services = peer ? (peer.cached_services || peer.cached_services_json || []) : [];
          const svc = services.find((s: any) => s.id === config.peer_service_id);
          const protos = svc?.protocols || {};
          availableMounts = (Array.isArray(protos.mounts) ? protos.mounts : []).filter((m: any) => !m?.relay_enabled);
          activePass = protos.source_password || 'hackme';
          activeTls = Boolean(protos.ssl_enabled);
          activeLegacy = Boolean(
            svc?.is_legacy ??
            protos.is_legacy ??
            isLegacyIcecastStr(svc?.software_version) ??
            isLegacyIcecastStr(protos.software_version) ??
            isLegacyIcecastStr(svc?.name) ??
            isLegacyIcecastStr(svc?.alias)
          );
          activePort = String(activeTls ? (protos.ssl_port || 8443) : (protos.port || 8000));
          try {
            currentHost = peer ? new URL(peer.base_url).hostname : '127.0.0.1';
          } catch {
            currentHost = peer ? peer.base_url.replace(/https?:\/\//, '').split(':')[0] : '127.0.0.1';
          }
          statusBadge = peer?.status === 'online' ? `${peer.latency_ms || 0}ms` : 'offline';
        } else if (selectedProvider) {
          const iceCfg = selectedProvider.config || {};
          availableMounts = (Array.isArray(iceCfg.mounts) ? iceCfg.mounts : []).filter((m: any) => !m?.relay_enabled);
          activePass = iceCfg.source_password || 'hackme';
          activeTls = Boolean(iceCfg.ssl_enabled);
          activeLegacy = Boolean(
            selectedProvider.is_legacy ??
            iceCfg.is_legacy ??
            isLegacyIcecastStr(selectedProvider.software_version) ??
            isLegacyIcecastStr(iceCfg.software_version) ??
            isLegacyIcecastStr(selectedProvider.name) ??
            isLegacyIcecastStr(selectedProvider.alias)
          );
          activePort = String(activeTls ? (iceCfg.ssl_port || 7443) : (iceCfg.port || 7000));
          statusBadge = selectedProvider.status || 'stopped';
        }
        const mountNames = availableMounts.map((m: any) => m.mount_name).filter(Boolean);

        const handleSelectProvider = (provId: number) => {
          const prov = icecastProviders.find(p => p.id === provId);
          if (!prov) return;
          const pCfg = prov.config || {};
          const pMounts: any[] = (Array.isArray(pCfg.mounts) ? pCfg.mounts : []).filter((m: any) => !m?.relay_enabled);
          const firstMount = pMounts.length > 0 ? pMounts[0].mount_name : (config.icecast_mount || '/live.mp3');
          const firstMountObj = pMounts.find((m: any) => m.mount_name === firstMount);
          const pass = firstMountObj?.source_password || pCfg.source_password || 'hackme';
          const isTls = pCfg.ssl_enabled === true;
          const isLegacy = Boolean(
            prov.is_legacy ??
            pCfg.is_legacy ??
            isLegacyIcecastStr(prov.software_version) ??
            isLegacyIcecastStr(pCfg.software_version) ??
            isLegacyIcecastStr(prov.name) ??
            isLegacyIcecastStr(prov.alias)
          );

          update({
            provider_service_id: prov.id,
            peer_node_id: undefined,
            peer_service_id: undefined,
            icecast_mode: 'local',
            host: '127.0.0.1',
            port: String(isTls ? (pCfg.ssl_port || 7443) : (pCfg.port || 7000)),
            icecast_mount: firstMount,
            icecast_password: pass,
            tls: isTls,
            legacy_icecast: isLegacy,
          });
        };

        const handleSelectRemotePeer = (peerId: number, svcId: number) => {
          const peer = remotePeers.find(p => p.id === peerId);
          if (!peer) return;
          const services = peer.cached_services || peer.cached_services_json || [];
          const svc = services.find((s: any) => s.id === svcId);
          if (!svc) return;

          let host = '127.0.0.1';
          try {
            host = new URL(peer.base_url).hostname;
          } catch {
            host = peer.base_url.replace(/https?:\/\//, '').split(':')[0];
          }

          const protos = svc.protocols || {};
          const pMounts: any[] = (Array.isArray(protos.mounts) ? protos.mounts : []).filter((m: any) => !m?.relay_enabled);
          const firstMount = pMounts.length > 0 ? pMounts[0].mount_name : (config.icecast_mount || '/live.mp3');
          const firstMountObj = pMounts.find((m: any) => m.mount_name === firstMount);
          const pass = firstMountObj?.source_password || protos.source_password || 'hackme';
          const isTls = protos.ssl_enabled === true;
          const isLegacy = Boolean(
            svc.is_legacy ??
            protos.is_legacy ??
            isLegacyIcecastStr(svc.software_version) ??
            isLegacyIcecastStr(protos.software_version) ??
            isLegacyIcecastStr(svc.name) ??
            isLegacyIcecastStr(svc.alias)
          );

          update({
            peer_node_id: peer.id,
            peer_service_id: svc.id,
            provider_service_id: undefined,
            icecast_mode: 'managed',
            host: host,
            port: String(isTls ? (protos.ssl_port || 8443) : (protos.port || 8000)),
            icecast_mount: firstMount,
            icecast_password: pass,
            tls: isTls,
            legacy_icecast: isLegacy,
          });
        };

        const handleSelectMount = (mountName: string) => {
          if (mountName === '__custom__') {
            update({
              icecast_mount: config.icecast_mount && !mountNames.includes(config.icecast_mount) ? config.icecast_mount : '',
            });
            return;
          }
          const mountObj = availableMounts.find((m: any) => m.mount_name === mountName);
          const pass = mountObj?.source_password || activePass;
          update({
            icecast_mount: mountName,
            icecast_password: pass,
          });
        };

        return (
          <div className="space-y-3">
            {/* Mode Switcher: Managed Service vs Remote / Manual Server */}
            <div className="flex bg-[var(--input-bg)] p-0.5 rounded-lg border border-[var(--glass-border)] text-xs">
              <button
                type="button"
                disabled={!hasManagedIcecast}
                onClick={() => {
                  if (icecastProviders.length > 0) {
                    handleSelectProvider(selectedProvider?.id || icecastProviders[0].id);
                  } else if (remoteIcecastServices.length > 0) {
                    handleSelectRemotePeer(remoteIcecastServices[0].peer.id, remoteIcecastServices[0].svc.id);
                  }
                }}
                className={`flex-1 py-1.5 px-2 rounded-md font-bold text-center transition-all flex items-center justify-center gap-1.5 ${
                  isManagedMode && hasManagedIcecast
                    ? 'bg-brand-lime/20 text-brand-lime border border-brand-lime/40 shadow-sm'
                    : 'text-[var(--text-secondary)] opacity-60 hover:text-[var(--text-primary)]'
                }`}
              >
                <span>📻</span> {t('destinations.icecast.managedHub', 'Servidor Icecast2 Gestionado (Local y Peers)')} {!hasManagedIcecast ? `(${t('common.none', 'None')})` : ''}
              </button>
              <button
                type="button"
                onClick={() => update({ icecast_mode: 'remote', provider_service_id: undefined, peer_node_id: undefined, peer_service_id: undefined })}
                className={`flex-1 py-1.5 px-2 rounded-md font-bold text-center transition-all flex items-center justify-center gap-1.5 ${
                  !isManagedMode
                    ? 'bg-brand-lime/20 text-brand-lime border border-brand-lime/40 shadow-sm'
                    : 'text-[var(--text-secondary)] opacity-60 hover:text-[var(--text-primary)]'
                }`}
              >
                <span>🌐</span> {t('destinations.icecast.remoteServer', 'Servidor Remoto / Manual')}
              </button>
            </div>

            {/* Managed Hub Assistant Controls */}
            {isManagedMode && hasManagedIcecast ? (
              <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] p-3 rounded-xl space-y-3">
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  <div>
                    <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-1">
                      {t('destinations.icecast.targetServer', 'Servidor Icecast Destino')}
                    </label>
                    <SearchableSelect
                      accent="lime"
                      wrapLabels
                      maxDropdownWidth={440}
                      buttonClassName="p-1.5 font-mono"
                      value={config.peer_node_id ? `peer:${config.peer_node_id}:${config.peer_service_id}` : String(config.provider_service_id || selectedProvider?.id || '')}
                      onChange={(val) => {
                        if (val.startsWith('peer:')) {
                          const [, pId, sId] = val.split(':');
                          handleSelectRemotePeer(parseInt(pId), parseInt(sId));
                        } else {
                          handleSelectProvider(parseInt(val));
                        }
                      }}
                      options={buildOutputProviderOptions(
                        icecastProviders,
                        remoteIcecastServices,
                        t('destinations.localServices', 'Local Hubs (This Node)'),
                        t('destinations.remotePeers', 'Federated Remote Peers'),
                        p => `${p.name}${p.alias ? ` (${p.alias})` : ''} — Port ${p.config?.port || 7000}`
                      )}
                    />
                  </div>

                  <div>
                    <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-1">
                      {t('destinations.icecast.targetMount', 'Punto de Montaje (Mountpoint)')}
                    </label>
                    <div className="flex gap-2">
                      <SearchableSelect
                        accent="lime"
                        wrapLabels
                        maxDropdownWidth={460}
                        className="w-full"
                        buttonClassName="p-1.5 font-mono"
                        value={mountNames.includes(config.icecast_mount) ? (config.icecast_mount || '') : '__custom__'}
                        onChange={(val) => handleSelectMount(val)}
                        options={[
                          ...mountNames.map((m: string) => ({
                            value: m,
                            label: `${m} ${getOptionLockStatus('icecast', m)}`,
                          })),
                          { value: '__custom__', label: `✎ ${t('destinations.icecast.customMount', 'Personalizado...')}` },
                        ]}
                      />
                    </div>
                  </div>
                </div>

                {/* If custom mount selected, show text input */}
                {(!config.icecast_mount || !mountNames.includes(config.icecast_mount)) && (
                  <div>
                    <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                      {t('destinations.icecast.customMountName', 'Ruta del Montaje Personalizado')}
                    </label>
                    <input
                      type="text"
                      placeholder="/live.mp3"
                      value={config.icecast_mount || ''}
                      onChange={(e) => update({ icecast_mount: e.target.value })}
                      className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs font-mono text-[var(--text-primary)] focus:outline-none focus:border-brand-lime"
                    />
                  </div>
                )}

                {/* Resource collision warning banner */}
                {renderCollisionWarning(getResourceLock('icecast', config.icecast_mount || ''), config.icecast_mount || '')}

                {/* Auto-managed Protocol & TLS notices */}
                {activeLegacy && (
                  <div className="flex items-center gap-1.5 text-[11px] text-brand-lime bg-brand-lime/10 border border-brand-lime/30 px-2.5 py-1 rounded-lg">
                    <span>⚡</span>
                    <span>{t('destinations.icecast.legacyAutoManaged', 'Servidor Icecast Legacy (< 2.4) detectado: el método HTTP SOURCE se gestiona automáticamente.')}</span>
                  </div>
                )}
                {activeTls && (
                  <div className="flex items-center gap-1.5 text-[11px] text-emerald-400 bg-emerald-500/10 border border-emerald-500/30 px-2.5 py-1 rounded-lg">
                    <ShieldIcon size={12} />
                    <span>{t('destinations.icecast.tlsAutoManaged', 'Conexión cifrada TLS / SSL auto-gestionada para este servidor.')}</span>
                  </div>
                )}

                <div className="flex items-center justify-between text-[11px] text-[var(--text-secondary)] pt-1 border-t border-[var(--glass-border)]/50">
                  <div className="flex items-center gap-1.5 font-mono text-[10px]">
                    <span className="text-brand-lime">Host:</span>
                    <span>{currentHost}:{config.port || activePort}</span>
                    <span className="text-[var(--glass-border)]">•</span>
                    <span className="text-brand-lime">Mount:</span>
                    <span>{config.icecast_mount || '/'}</span>
                  </div>

                  <span className={`px-2 py-0.5 rounded text-[10px] font-bold uppercase ${statusBadge.includes('ms') || statusBadge === 'running' ? 'text-emerald-400 bg-emerald-500/10 border border-emerald-500/20' : 'text-zinc-400 bg-zinc-500/10'}`}>
                    {statusBadge}
                  </span>
                </div>
              </div>
            ) : (
              /* Remote / Manual Controls */
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label htmlFor="dest-icecast-host" className="text-[9px] text-text-secondary uppercase font-bold block mb-0.5">
                    {t('destinations.serverUrl')}<span className="text-red-500 ml-0.5">*</span>
                  </label>
                  <input
                    type="text"
                    id="dest-icecast-host"
                    name="host"
                    placeholder="127.0.0.1"
                    className={`w-full bg-white/5 border rounded-lg p-1.5 text-xs outline-none placeholder-white/20 ${
                      validationErrors?.host
                        ? 'border-red-500/50 focus:border-red-500 bg-red-500/5'
                        : 'border-white/10'
                    }`}
                    value={config.host || ''} onChange={e => update({ host: e.target.value })}
                  />
                  {validationErrors?.host && (
                    <span className="text-[10px] text-red-400 block mt-1">{validationErrors.host}</span>
                  )}
                </div>

                <div>
                  <label htmlFor="dest-icecast-port" className="text-[9px] text-text-secondary uppercase font-bold block mb-0.5">
                    {t('destinations.port')}
                  </label>
                  <input
                    type="text"
                    id="dest-icecast-port"
                    name="port"
                    placeholder="7000"
                    className={`w-full bg-white/5 border rounded-lg p-1.5 text-xs outline-none placeholder-white/20 ${
                      validationErrors?.port
                        ? 'border-red-500/50 focus:border-red-500 bg-red-500/5'
                        : 'border-white/10'
                    }`}
                    value={config.port || ''} onChange={e => update({ port: e.target.value })}
                  />
                  {validationErrors?.port && (
                    <span className="text-[10px] text-red-400 block mt-1">{validationErrors.port}</span>
                  )}
                </div>

                <div>
                  <label htmlFor="dest-icecast-mount" className="text-[9px] text-text-secondary uppercase font-bold block mb-0.5">
                    {t('destinations.mountpointUrl')}<span className="text-red-500 ml-0.5">*</span>
                  </label>
                  <input
                    type="text"
                    id="dest-icecast-mount"
                    name="icecast_mount"
                    autoComplete="off"
                    placeholder="/live.mp3"
                    className={`w-full bg-white/5 border rounded-lg p-1.5 text-xs outline-none placeholder-white/20 ${
                      validationErrors?.icecast_mount
                        ? 'border-red-500/50 focus:border-red-500 bg-red-500/5'
                        : 'border-white/10'
                    }`}
                    value={config.icecast_mount || ''} onChange={e => update({ icecast_mount: e.target.value })}
                  />
                  {validationErrors?.icecast_mount && (
                    <span className="text-[10px] text-red-400 block mt-1">{validationErrors.icecast_mount}</span>
                  )}
                  {renderCollisionWarning(getResourceLock('icecast', config.icecast_mount || ''), config.icecast_mount || '')}
                </div>

                <div>
                  <label htmlFor="dest-icecast-password" className="text-[9px] text-text-secondary uppercase font-bold block mb-0.5">
                    {t('destinations.sourcePassword')}
                  </label>
                  <input
                    type="password"
                    id="dest-icecast-password"
                    name="icecast_password"
                    autoComplete="new-password"
                    data-lpignore="true"
                    data-1p-ignore="true"
                    placeholder="hackme"
                    className={`w-full bg-white/5 border rounded-lg p-1.5 text-xs outline-none placeholder-white/20 ${
                      validationErrors?.icecast_password
                        ? 'border-red-500/50 focus:border-red-500 bg-red-500/5'
                        : 'border-white/10'
                    }`}
                    value={config.icecast_password || ''} onChange={e => update({ icecast_password: e.target.value })}
                  />
                  {validationErrors?.icecast_password && (
                    <span className="text-[10px] text-red-400 block mt-1">{validationErrors.icecast_password}</span>
                  )}
                </div>
              </div>
            )}

            {/* Optional Stream Metadata (Collapsible) */}
            <details className="bg-white/5 border border-white/10 rounded-xl p-3 text-xs group">
              <summary className="font-bold uppercase tracking-wider text-text-secondary cursor-pointer hover:text-brand-lime flex items-center justify-between">
                <span>📻 {t('destinations.icecast.streamMeta', 'Metadatos de la Emisión (Opcional)')}</span>
                <span className="text-[10px] text-text-secondary group-open:rotate-180 transition-transform">▼</span>
              </summary>
              <div className="grid grid-cols-2 gap-2 mt-3 pt-2 border-t border-white/5">
                <div>
                  <label className="text-[9px] text-text-secondary uppercase font-bold block mb-0.5">
                    {t('destinations.icecast.iceName', 'Nombre de la Emisora')}
                  </label>
                  <input
                    type="text"
                    placeholder="p. ej. Radio FM Stereo"
                    value={config.ice_name || ''}
                    onChange={(e) => update({ ice_name: e.target.value })}
                    className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs focus:outline-none focus:border-brand-lime"
                  />
                </div>
                <div>
                  <label className="text-[9px] text-text-secondary uppercase font-bold block mb-0.5">
                    {t('destinations.icecast.iceGenre', 'Género Musical / Categoría')}
                  </label>
                  <input
                    type="text"
                    placeholder="Rock, Talk, Electronic..."
                    value={config.ice_genre || ''}
                    onChange={(e) => update({ ice_genre: e.target.value })}
                    className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs focus:outline-none focus:border-brand-lime"
                  />
                </div>
                <div className="col-span-2">
                  <label className="text-[9px] text-text-secondary uppercase font-bold block mb-0.5">
                    {t('destinations.icecast.iceDesc', 'Descripción del Stream')}
                  </label>
                  <input
                    type="text"
                    placeholder="Emisión en directo desde el estudio principal"
                    value={config.ice_description || ''}
                    onChange={(e) => update({ ice_description: e.target.value })}
                    className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs focus:outline-none focus:border-brand-lime"
                  />
                </div>
                <div className="col-span-2">
                  <label className="text-[9px] text-text-secondary uppercase font-bold block mb-0.5">
                    {t('destinations.icecast.iceUrl', 'URL del Sitio Web (Stream URL)')}
                  </label>
                  <input
                    type="url"
                    placeholder={t('destinations.icecast.iceUrlPlaceholder', 'https://www.mi-radio.fm')}
                    value={config.ice_url || ''}
                    onChange={(e) => update({ ice_url: e.target.value })}
                    className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs focus:outline-none focus:border-brand-lime"
                  />
                </div>
                <div className="col-span-2 flex items-center justify-between pt-1 border-t border-white/5">
                  <div className="flex flex-col pr-2">
                    <span className="text-[10px] font-bold text-[var(--text-primary)]">
                      {t('destinations.icecast.icePublic', 'Listar en Directorios Públicos (YP Directory)')}
                    </span>
                    <span className="text-[9px] text-[var(--text-secondary)]">
                      {t('destinations.icecast.icePublicDesc', 'Envía -ice_public 1 al servidor para publicar la emisora en directorios públicos')}
                    </span>
                  </div>
                  <label className="relative inline-flex items-center cursor-pointer ml-3 shrink-0">
                    <input
                      type="checkbox"
                      checked={Boolean(config.ice_public)}
                      onChange={(e) => update({ ice_public: e.target.checked })}
                      className="sr-only peer"
                    />
                    <div className="w-8 h-4 bg-white/10 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-3 after:w-3 after:transition-all peer-checked:bg-brand-lime peer-checked:after:border-black peer-checked:after:bg-black"></div>
                  </label>
                </div>
              </div>
            </details>

            {/* Protocol & Compatibility Options: Legacy SOURCE method (< v2.4) & TLS */}
            <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-xl p-3 space-y-2.5">
              <div className="flex items-center justify-between">
                <div className="flex flex-col pr-2">
                  <span className="text-xs font-bold text-[var(--text-primary)] flex items-center gap-1.5">
                    <span>⚡</span>
                    <span>{t('destinations.icecast.legacyIcecast', 'Modo Servidor Legacy (Icecast < v2.4)')}</span>
                    {isManagedMode && Boolean(config.legacy_icecast) && (
                      <span className="text-[10px] text-brand-lime bg-brand-lime/10 px-1.5 py-0.5 rounded border border-brand-lime/20 font-normal">
                        {t('destinations.icecast.legacyAutoManaged', 'Detectado automáticamente (< 2.4)')}
                      </span>
                    )}
                  </span>
                  <span className="text-[10px] text-[var(--text-secondary)]">
                    {t('destinations.icecast.legacyIcecastDesc', 'Activa el método HTTP SOURCE (en lugar de HTTP PUT). Imprescindible para servidores Icecast 2.3.x o anteriores.')}
                  </span>
                </div>
                <label className="relative inline-flex items-center cursor-pointer ml-3 shrink-0">
                  <input
                    type="checkbox"
                    checked={Boolean(config.legacy_icecast)}
                    onChange={(e) => update({ legacy_icecast: e.target.checked })}
                    className="sr-only peer"
                  />
                  <div className="w-9 h-5 bg-white/10 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-brand-lime peer-checked:after:border-black peer-checked:after:bg-black"></div>
                </label>
              </div>

              <div className="flex items-center justify-between pt-2 border-t border-[var(--glass-border)]">
                <div className="flex flex-col pr-2">
                  <span className="text-xs font-bold text-[var(--text-primary)] flex items-center gap-1.5">
                    <ShieldIcon size={12} />
                    <span>{t('destinations.icecast.tls', 'Conexión Cifrada TLS / SSL')}</span>
                    {isManagedMode && Boolean(config.tls) && (
                      <span className="text-[10px] text-emerald-400 bg-emerald-500/10 px-1.5 py-0.5 rounded border border-emerald-500/20 font-normal">
                        {t('destinations.icecast.tlsAutoManaged', 'Auto-configurado (SSL activo)')}
                      </span>
                    )}
                  </span>
                  <span className="text-[10px] text-[var(--text-secondary)]">
                    {t('destinations.icecast.tlsDesc', 'Fuerza transmisión cifrada TLS (-tls 1) para conectar con puertos seguros HTTPS/TLS de Icecast.')}
                  </span>
                </div>
                <label className="relative inline-flex items-center cursor-pointer ml-3 shrink-0">
                  <input
                    type="checkbox"
                    checked={Boolean(config.tls)}
                    onChange={(e) => {
                      const isTls = e.target.checked;
                      let newPort = config.port;
                      if (config.peer_node_id) {
                        const peer = remotePeers.find(p => p.id === config.peer_node_id);
                        const services = peer ? (peer.cached_services || peer.cached_services_json || []) : [];
                        const svc = services.find((s: any) => s.id === config.peer_service_id);
                        const protos = svc?.protocols || {};
                        newPort = String(isTls ? (protos.ssl_port || 8443) : (protos.port || 8000));
                      } else if (selectedProvider) {
                        const pCfg = selectedProvider.config || {};
                        newPort = String(isTls ? (pCfg.ssl_port || 7443) : (pCfg.port || 7000));
                      }
                      update({ tls: isTls, port: newPort });
                    }}
                    className="sr-only peer"
                  />
                  <div className="w-9 h-5 bg-white/10 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-emerald-500 peer-checked:after:border-black peer-checked:after:bg-black"></div>
                </label>
              </div>
            </div>

            {/* Auto-negotiated Codec Notice */}
            <div className="bg-brand-lime/5 border border-brand-lime/20 rounded-lg p-2.5 text-[11px] text-text-secondary flex items-start gap-2">
              <span className="text-brand-lime shrink-0">ℹ️</span>
              <span>
                {t('destinations.icecast.autoCodecNote', 'El formato del contenedor (-f) y el MIME type (-content_type) se configuran de forma automática según el códec de audio seleccionado en el pipeline (MP3 → audio/mpeg, AAC → audio/aac, Opus → audio/ogg, FLAC → audio/flac).')}
              </span>
            </div>
          </div>
        );
      })()}

      {config.type === 'hls' && (() => {
        const hlsStorages = (storages || []).filter((s: any) => s.type === 'hls');
        const hasHlsStorages = hlsStorages.length > 0;
        const currentMethod = config.hls_method || (hasHlsStorages ? 'local' : 'PUT');

        const handleHlsStorageChange = (sid: number | null) => {
          const st = hlsStorages.find((s: any) => s.id === sid);
          const rel = config.relative_path || '';
          const full = st?.path ? (rel ? `${st.path.replace(/\/+$/, '')}/${rel.replace(/^\/+/, '')}` : st.path) : '';
          update({ storage_id: sid, path: full });
        };

        const handleHlsRelPathChange = (rel: string) => {
          const st = hlsStorages.find((s: any) => s.id === config.storage_id);
          const full = st?.path ? (rel ? `${st.path.replace(/\/+$/, '')}/${rel.replace(/^\/+/, '')}` : st.path) : '';
          update({ relative_path: rel, path: full });
        };

        return (
          <div className="space-y-3">
            {!hasHlsStorages && (
              <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] text-[var(--text-secondary)] p-3 rounded-xl text-xs leading-relaxed flex items-start gap-2.5">
                <span className="text-brand-lime shrink-0 text-sm">ℹ️</span>
                <div>
                  <p className="font-bold text-[var(--text-primary)]">
                    {t('destinations.hlsHttpIngestOnly', 'HTTP Streaming Mode (PUT / POST)')}
                  </p>
                  <p className="text-[11px] text-[var(--text-secondary)] mt-0.5">
                    {t(
                      'destinations.noHlsStorageNotice',
                      'No local HLS storage volume is configured. You can stream HLS via HTTP PUT/POST or configure an HLS Storage in Settings → Storages for local disk generation.'
                    )}
                  </p>
                </div>
              </div>
            )}

            <div>
              <label htmlFor="dest-hls-method" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-1">
                {t('destinations.hlsIngestMethod', 'HLS Ingest Method')}
              </label>
              <select
                id="dest-hls-method"
                name="hls_method"
                className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-2 text-xs outline-none focus:border-brand-lime text-[var(--text-primary)]"
                value={currentMethod}
                onChange={e => update({ hls_method: e.target.value })}
              >
                {hasHlsStorages && (
                  <option value="local">{t('destinations.localDir', 'Local Storage (HLS Disk Directory)')}</option>
                )}
                <option value="PUT">{t('destinations.httpPutUpload', 'HTTP PUT Upload')}</option>
                <option value="POST">{t('destinations.httpPostUpload', 'HTTP POST Upload')}</option>
              </select>
            </div>

            {hasHlsStorages && currentMethod === 'local' ? (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
                <div>
                  <label htmlFor="dest-hls-storage" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-1">
                    {t('destinations.hlsStorage', 'HLS Storage Directory')}<span className="text-red-500 ml-0.5">*</span>
                  </label>
                  <SearchableSelect
                    id="dest-hls-storage"
                    accent="lime"
                    wrapLabels
                    maxDropdownWidth={440}
                    buttonClassName={validationErrors?.storage_id || validationErrors?.path ? '!border-red-500/50 !bg-red-500/5' : ''}
                    value={config.storage_id ? String(config.storage_id) : ''}
                    onChange={val => handleHlsStorageChange(val ? Number(val) : null)}
                    options={[
                      { value: '', label: t('sources.selectStorage', 'Select HLS Storage Volume') },
                      ...hlsStorages.map((s: any) => ({
                        value: String(s.id),
                        label: `${s.name} (${s.path})`,
                      })),
                    ]}
                  />
                </div>
                <div>
                  <label htmlFor="dest-hls-relative-path" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-1">
                    {t('destinations.relativePathDir', 'Relative Output Subfolder')}<span className="text-red-500 ml-0.5">*</span>
                  </label>
                  <input
                    type="text"
                    id="dest-hls-relative-path"
                    name="relative_path"
                    placeholder="e.g. live"
                    className={`w-full bg-[var(--input-bg)] border rounded-lg p-2 text-xs outline-none placeholder-[var(--text-secondary)]/40 focus:border-brand-lime text-[var(--text-primary)] ${
                      validationErrors?.relative_path || validationErrors?.path
                        ? 'border-red-500/50 focus:border-red-500 bg-red-500/5'
                        : validationWarnings?.path
                          ? 'border-amber-500/50 focus:border-amber-500 bg-amber-500/5'
                          : 'border-[var(--glass-border)]'
                    }`}
                    value={config.relative_path || ''}
                    onChange={e => handleHlsRelPathChange(e.target.value)}
                  />
                </div>
                {(validationErrors?.storage_id || validationErrors?.relative_path || validationErrors?.path) && (
                  <div className="col-span-1 md:col-span-2">
                    <span className="text-[10px] text-red-400 block mt-1">
                      {validationErrors.storage_id || validationErrors.relative_path || validationErrors.path}
                    </span>
                  </div>
                )}
                {validationWarnings?.path && !(validationErrors?.storage_id || validationErrors?.relative_path || validationErrors?.path) && (
                  <div className="col-span-1 md:col-span-2">
                    <span className="text-[10px] text-amber-400 block mt-1">{validationWarnings.path}</span>
                  </div>
                )}
              </div>
            ) : (
              <div>
                <label htmlFor="dest-hls-path" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-1">
                  {t('destinations.serverIngestUrl', 'Server Ingest URL')}<span className="text-red-500 ml-0.5">*</span>
                </label>
                <input
                  type="text"
                  id="dest-hls-path"
                  name="path"
                  placeholder="e.g. http://ingest.server/live/"
                  className={`w-full bg-[var(--input-bg)] border rounded-lg p-2 text-xs outline-none placeholder-[var(--text-secondary)]/40 focus:border-brand-lime text-[var(--text-primary)] ${
                    validationErrors?.path
                      ? 'border-red-500/50 focus:border-red-500 bg-red-500/5'
                      : 'border-[var(--glass-border)]'
                  }`}
                  value={config.path || ''}
                  onChange={e => update({ path: e.target.value })}
                />
                {validationErrors?.path && (
                  <span className="text-[10px] text-red-400 block mt-1">{validationErrors.path}</span>
                )}
              </div>
            )}

            <div>
              <div className="flex items-center justify-between mb-1">
                <label htmlFor="dest-hls-stream-name" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold">
                  {t('destinations.hlsStreamName', 'HLS Stream Name (Playlist / Slug)')}<span className="text-red-500 ml-0.5">*</span>
                </label>
                <span className="text-[10px] font-mono text-brand-lime bg-brand-lime/10 px-1.5 py-0.5 rounded border border-brand-lime/20">
                  📄 {(config.hls_stream_name || 'stream').replace(/\.m3u8$/, '')}.m3u8
                </span>
              </div>
              <input
                type="text"
                id="dest-hls-stream-name"
                name="hls_stream_name"
                placeholder="e.g. stream"
                className={`w-full bg-[var(--input-bg)] border rounded-lg p-2 text-xs outline-none placeholder-[var(--text-secondary)]/40 focus:border-brand-lime text-[var(--text-primary)] ${
                  validationErrors?.hls_stream_name
                    ? 'border-red-500/50 focus:border-red-500 bg-red-500/5'
                    : 'border-[var(--glass-border)]'
                }`}
                value={config.hls_stream_name ?? 'stream'}
                onChange={e => update({ hls_stream_name: e.target.value.replace(/\.m3u8$/, '') })}
                required
              />
              <span className="text-[10px] text-[var(--text-secondary)] block mt-0.5">
                {t('destinations.hlsSlugHelper', 'Playlist slug without extension (e.g. "Stream1" generates "Stream1.m3u8")')}
              </span>
              {validationErrors?.hls_stream_name && (
                <span className="text-[10px] text-red-400 block mt-1">{validationErrors.hls_stream_name}</span>
              )}
            </div>

            {/* Segment & Playlist Window Settings */}
            <div className="p-3 bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-xl space-y-2.5">
              <div className="text-[10px] uppercase font-bold text-[var(--text-secondary)] tracking-wider flex items-center gap-1.5">
                <span>⏱️</span>
                <span>{t('destinations.hlsWindowSettings', 'HLS Playlist & Segment Window')}</span>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
                <div>
                  <label htmlFor="dest-hls-time" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-1">
                    {t('destinations.segmentSeconds', 'Segment Target Duration (s)')}
                  </label>
                  <input
                    type="number"
                    id="dest-hls-time"
                    name="hls_time"
                    min={1}
                    max={60}
                    className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-2 text-xs outline-none focus:border-brand-lime text-[var(--text-primary)] font-mono"
                    value={config.hls_time ?? 2}
                    onChange={e => update({ hls_time: Number(e.target.value) })}
                  />
                </div>
                <div>
                  <label htmlFor="dest-hls-list-size" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-1">
                    {t('destinations.listSize', 'Playlist Segment Capacity (list_size)')}
                  </label>
                  <input
                    type="number"
                    id="dest-hls-list-size"
                    name="hls_list_size"
                    min={2}
                    max={100}
                    className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-2 text-xs outline-none focus:border-brand-lime text-[var(--text-primary)] font-mono"
                    value={config.hls_list_size ?? 5}
                    onChange={e => update({ hls_list_size: Number(e.target.value) })}
                  />
                </div>
              </div>
              {hasHlsStorages && currentMethod === 'local' && (
                <div className="flex items-center gap-2 pt-1 border-t border-[var(--glass-border)]/50">
                  <input
                    type="checkbox"
                    id="hls-delete-chk"
                    name="hls_delete_segments"
                    className="w-3.5 h-3.5 accent-brand-lime rounded"
                    checked={config.hls_delete_segments ?? true}
                    onChange={e => update({ hls_delete_segments: e.target.checked })}
                  />
                  <label htmlFor="hls-delete-chk" className="text-xs font-medium cursor-pointer text-[var(--text-primary)] select-none">
                    {t('destinations.deleteExpiredSegments', 'Auto-Delete Expired Segments')}
                  </label>
                </div>
              )}
            </div>

            {(currentMethod === 'PUT' || currentMethod === 'POST') && (
              <div>
                <label htmlFor="dest-hls-headers" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-1">
                  {t('destinations.customHttpHeaders', 'Custom HTTP Headers')}
                </label>
                <textarea
                  id="dest-hls-headers"
                  name="headers"
                  placeholder={'e.g. Authorization: Bearer token123\nX-Custom-Header: value'}
                  rows={2}
                  className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-2 text-xs outline-none focus:border-brand-lime text-[var(--text-primary)] font-mono resize-none"
                  value={config.headers || ''}
                  onChange={e => update({ headers: e.target.value })}
                />
              </div>
            )}

            <div className="flex items-center gap-2 p-2 bg-[var(--input-bg)] rounded-lg border border-[var(--glass-border)]">
              <input
                type="checkbox"
                id="hls-abr-enabled-chk"
                name="hls_abr_enabled"
                className="w-3.5 h-3.5 accent-brand-lime rounded"
                checked={config.hls_abr_enabled ?? false}
                onChange={e => {
                  const checked = e.target.checked;
                  update({
                    hls_abr_enabled: checked,
                    variants: checked ? (config.variants || []) : [],
                  });
                }}
              />
              <label htmlFor="hls-abr-enabled-chk" className="text-xs font-medium cursor-pointer text-[var(--text-primary)] select-none">
                {t('destinations.enableAbr', 'Adaptive Bitrate (ABR) Streaming')}
              </label>
            </div>

            {config.hls_abr_enabled && (
              <HlsVariantsForm
                variants={config.variants || []}
                onChange={variants => update({ variants })}
                vcodec={codecConfig?.vcodec}
                videoParams={codecConfig?.video_params}
              />
            )}
          </div>
        );
      })()}

      {config.type === 'whip' && (() => {
        const mediamtxProviders = providers.filter(p => p.service_type === 'mediamtx_hub');
        const remoteMtxServices = remotePeers.flatMap(peer =>
          (peer.cached_services || peer.cached_services_json || [])
            .filter((s: any) => s.service_type === 'mediamtx_hub')
            .map((s: any) => ({ peer, svc: s }))
        );
        const hasManagedProviders = mediamtxProviders.length > 0 || remoteMtxServices.length > 0;
        const isMediaMtxMode = (config.mediamtx_mode === false || config.service_target === 'manual')
          ? false
          : Boolean(config.mediamtx_mode || config.service_target === 'mediamtx' || config.provider_service_id || config.peer_node_id);
        const isExternal = (config.mediamtx_target_type === 'external' || (config.mediamtx_target_type === 'remote' && !config.peer_node_id)) || (!config.provider_service_id && !config.peer_node_id && !hasManagedProviders);
        const selectedProvider = mediamtxProviders.find(p => p.id === config.provider_service_id) || mediamtxProviders[0];

        // Active configuration resolution (Local Provider vs Federated Peer)
        let activePathsDict: Record<string, any> = {};
        let activeSecurity: any = {};
        let activeMtxCfg: any = {};
        let currentHost = '127.0.0.1';

        if (config.peer_node_id) {
          const peer = remotePeers.find(p => p.id === config.peer_node_id);
          const services = peer ? (peer.cached_services || peer.cached_services_json || []) : [];
          const svc = services.find((s: any) => s.id === config.peer_service_id);
          const protos = svc?.protocols || {};
          activeSecurity = protos.security || {};
          activeMtxCfg = {
            ssl_enabled: protos.ssl_enabled,
            webrtc_port: protos.webrtc_port || 8889,
          };
          try {
            currentHost = peer ? new URL(peer.base_url).hostname : '127.0.0.1';
          } catch {
            currentHost = peer ? peer.base_url.replace(/https?:\/\//, '').split(':')[0] : '127.0.0.1';
          }
          const paths = protos.paths || {};
          if (Array.isArray(paths)) {
            for (const p of paths) {
              if (typeof p === 'string') activePathsDict[p] = { mode: 'inherit' };
              else if (p && p.path_id) activePathsDict[p.path_id] = p;
            }
          } else if (typeof paths === 'object' && paths !== null) {
            activePathsDict = paths;
          }
        } else {
          activeMtxCfg = selectedProvider?.config || {};
          activeSecurity = activeMtxCfg.security || {};
          const rawPaths = activeMtxCfg.paths || {};
          if (Array.isArray(rawPaths)) {
            for (const p of rawPaths) {
              if (typeof p === 'string') activePathsDict[p] = { mode: 'inherit' };
              else if (p && p.path_id) activePathsDict[p.path_id] = p;
            }
          } else if (typeof rawPaths === 'object' && rawPaths !== null) {
            activePathsDict = rawPaths;
          }
        }
        const configuredPaths = Object.keys(activePathsDict);

        const handleSelectProvider = (provId: number, isTls?: boolean) => {
          const prov = mediamtxProviders.find(p => p.id === provId);
          if (!prov) return;
          const pCfg = prov.config || {};
          const paths = pCfg.paths || {};
          let pKeys: string[] = [];
          let pathsDict: Record<string, any> = {};
          if (Array.isArray(paths)) {
            for (const p of paths) {
              if (typeof p === 'string') { pKeys.push(p); pathsDict[p] = { mode: 'inherit' }; }
              else if (p && p.path_id) { pKeys.push(p.path_id); pathsDict[p.path_id] = p; }
            }
          } else if (typeof paths === 'object' && paths !== null) {
            pKeys = Object.keys(paths);
            pathsDict = paths;
          }
          const firstPath = pKeys.length > 0 ? pKeys[0] : (config.path_id || 'stream1');
          const pathConf = pathsDict[firstPath] || {};

          let pubUser = '';
          let pubPass = '';
          if (pathConf.mode === 'custom') {
            pubUser = pathConf.publish_user || '';
            pubPass = pathConf.publish_pass || '';
          } else if (pathConf.mode !== 'open') {
            pubUser = pathConf.publish_user || pCfg.security?.publish_user || pCfg.publish_user || '';
            pubPass = pathConf.publish_pass || pCfg.security?.publish_pass || pCfg.publish_pass || '';
          }

          const useTls = isTls !== undefined ? isTls : Boolean(pCfg.ssl_enabled && (pCfg.webrtc_encryption || pCfg.webrtcEncryption));
          const port = pCfg.webrtc_port || 8889;
          const scheme = useTls ? 'https' : 'http';
          const authPrefix = pubUser ? `${encodeURIComponent(pubUser)}:${encodeURIComponent(pubPass)}@` : '';
          const genUrl = `${scheme}://${authPrefix}127.0.0.1:${port}/${firstPath}/whip`;

          update({
            provider_service_id: prov.id,
            peer_node_id: undefined,
            peer_service_id: undefined,
            service_target: 'mediamtx',
            mediamtx_target_type: 'managed',
            host: '127.0.0.1',
            port: String(port),
            path_id: firstPath,
            publish_user: pubUser,
            publish_pass: pubPass,
            auth_user: pubUser,
            auth_pass: pubPass,
            mediamtx_mode: true,
            tls: useTls,
            url: genUrl,
          });
        };

        const handleSelectRemotePeer = (peerId: number, svcId: number, isTls?: boolean) => {
          const peer = remotePeers.find(p => p.id === peerId);
          if (!peer) return;
          const services = peer.cached_services || peer.cached_services_json || [];
          const svc = services.find((s: any) => s.id === svcId);
          if (!svc) return;

          let host = '127.0.0.1';
          try {
            host = new URL(peer.base_url).hostname;
          } catch {
            host = peer.base_url.replace(/https?:\/\//, '').split(':')[0];
          }

          const protos = svc.protocols || {};
          const paths = protos.paths || {};
          let pKeys: string[] = [];
          let pathsDict: Record<string, any> = {};
          if (Array.isArray(paths)) {
            for (const p of paths) {
              if (typeof p === 'string') { pKeys.push(p); pathsDict[p] = { mode: 'inherit' }; }
              else if (p && p.path_id) { pKeys.push(p.path_id); pathsDict[p.path_id] = p; }
            }
          } else if (typeof paths === 'object' && paths !== null) {
            pKeys = Object.keys(paths);
            pathsDict = paths;
          }
          const firstPath = pKeys.length > 0 ? pKeys[0] : (config.path_id || 'stream1');
          const pathConf = pathsDict[firstPath] || {};

          let pubUser = '';
          let pubPass = '';
          if (pathConf.mode === 'custom') {
            pubUser = pathConf.publish_user || '';
            pubPass = pathConf.publish_pass || '';
          } else if (pathConf.mode !== 'open') {
            pubUser = pathConf.publish_user || protos.security?.publish_user || '';
            pubPass = pathConf.publish_pass || protos.security?.publish_pass || '';
          }

          const useTls = isTls !== undefined ? isTls : Boolean(protos.ssl_enabled && config.tls);
          const port = protos.webrtc_port || 8889;
          const scheme = useTls ? 'https' : 'http';
          const authPrefix = pubUser ? `${encodeURIComponent(pubUser)}:${encodeURIComponent(pubPass)}@` : '';
          const genUrl = `${scheme}://${authPrefix}${host}:${port}/${firstPath}/whip`;

          update({
            peer_node_id: peer.id,
            peer_service_id: svc.id,
            provider_service_id: undefined,
            service_target: 'mediamtx',
            mediamtx_target_type: 'managed',
            host: host,
            port: String(port),
            path_id: firstPath,
            publish_user: pubUser,
            publish_pass: pubPass,
            auth_user: pubUser,
            auth_pass: pubPass,
            mediamtx_mode: true,
            tls: useTls,
            url: genUrl,
          });
        };

        const handleSelectPath = (val: string) => {
          const pathId = val === '__custom__' ? (config.path_id && !configuredPaths.includes(config.path_id) ? config.path_id : '') : val;
          const pathConf = activePathsDict[pathId] || {};
          let pubUser = '';
          let pubPass = '';
          if (pathConf.mode === 'custom') {
            pubUser = pathConf.publish_user || '';
            pubPass = pathConf.publish_pass || '';
          } else if (pathConf.mode !== 'open') {
            pubUser = pathConf.publish_user || activeSecurity?.publish_user || '';
            pubPass = pathConf.publish_pass || activeSecurity?.publish_pass || '';
          }

          const scheme = config.tls ? 'https' : 'http';
          const authPrefix = pubUser ? `${encodeURIComponent(pubUser)}:${encodeURIComponent(pubPass)}@` : '';
          const port = config.port || '8889';
          const genUrl = `${scheme}://${authPrefix}${currentHost}:${port}/${pathId || 'stream1'}/whip`;

          update({
            path_id: pathId,
            publish_user: pubUser,
            publish_pass: pubPass,
            auth_user: pubUser,
            auth_pass: pubPass,
            url: genUrl,
          });
        };

        return (
          <div className="space-y-3">
            {/* Connection Mode Switch */}
            <div className="flex bg-[var(--input-bg)] p-0.5 rounded-lg border border-[var(--glass-border)]">
              <button
                type="button"
                className={`flex-1 py-1.5 px-3 text-xs font-semibold rounded-md transition-colors ${
                  !isMediaMtxMode
                    ? 'bg-amber-500/25 text-[var(--text-primary)] border border-amber-500/40 shadow-sm font-bold'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
                onClick={() => update({
                  mediamtx_mode: false,
                  service_target: 'manual',
                  path_id: undefined,
                  provider_service_id: undefined,
                  peer_node_id: undefined,
                  peer_service_id: undefined,
                  mediamtx_target_type: undefined,
                })}
              >
                {t('destinations.whipManualDirect', 'Manual Direct WHIP Endpoint')}
              </button>
              <button
                type="button"
                className={`flex-1 py-1.5 px-3 text-xs font-semibold rounded-md transition-colors flex items-center justify-center gap-1.5 ${
                  isMediaMtxMode
                    ? 'bg-brand-lime/20 text-brand-lime border border-brand-lime/40 shadow-sm font-bold'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
                onClick={() => {
                  if (mediamtxProviders.length > 0) {
                    const defaultProv = mediamtxProviders.find(p => p.id === config.provider_service_id) || mediamtxProviders[0];
                    handleSelectProvider(defaultProv.id);
                  } else if (remoteMtxServices.length > 0) {
                    handleSelectRemotePeer(remoteMtxServices[0].peer.id, remoteMtxServices[0].svc.id);
                  } else {
                    update({
                      mediamtx_mode: true,
                      mediamtx_target_type: 'external',
                      service_target: 'mediamtx',
                      host: config.host && config.host !== '127.0.0.1' ? config.host : '',
                      port: config.port || '8889',
                      path_id: config.path_id || 'stream1',
                      url: `http://${config.host || '127.0.0.1'}:${config.port || '8889'}/${config.path_id || 'stream1'}/whip`,
                    });
                  }
                }}
              >
                <span>⚡</span>
                {t('destinations.whipMediaMtxHub', 'MediaMTX Hub WebRTC/WHIP')}
              </button>
            </div>

            {isMediaMtxMode ? (
              <div className="p-3 bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-xl space-y-3">
                {/* Sub-selector: Managed Service vs Manual External Server */}
                <div className="flex bg-[var(--input-bg)] p-0.5 rounded-lg border border-[var(--glass-border)] text-xs">
                  <button
                    type="button"
                    disabled={!hasManagedProviders}
                    className={`flex-1 py-1 px-2 font-bold rounded transition-all flex items-center justify-center gap-1 ${
                      !isExternal && hasManagedProviders
                        ? 'bg-brand-lime/20 text-brand-lime border border-brand-lime/40 shadow-sm'
                        : 'text-[var(--text-secondary)] opacity-60 hover:text-[var(--text-primary)]'
                    }`}
                    onClick={() => {
                      if (mediamtxProviders.length > 0) {
                        const defaultProv = mediamtxProviders.find(p => p.id === config.provider_service_id) || mediamtxProviders[0];
                        if (defaultProv) handleSelectProvider(defaultProv.id);
                      } else if (remoteMtxServices.length > 0) {
                        handleSelectRemotePeer(remoteMtxServices[0].peer.id, remoteMtxServices[0].svc.id);
                      }
                    }}
                  >
                    <span>⚡</span> {t('destinations.managedService', 'Managed Service (Local & Peers)')} {!hasManagedProviders ? `(${t('common.none', 'None')})` : ''}
                  </button>
                  <button
                    type="button"
                    className={`flex-1 py-1 px-2 font-bold rounded transition-all flex items-center justify-center gap-1 ${
                      isExternal
                        ? 'bg-brand-lime/20 text-brand-lime border border-brand-lime/40 shadow-sm'
                        : 'text-[var(--text-secondary)] opacity-60 hover:text-[var(--text-primary)]'
                    }`}
                    onClick={() => update({
                      mediamtx_target_type: 'external',
                      provider_service_id: undefined,
                      peer_node_id: undefined,
                      peer_service_id: undefined,
                      service_target: 'mediamtx',
                      mediamtx_mode: true,
                      host: config.host && config.host !== '127.0.0.1' ? config.host : '',
                      port: config.port || '8889',
                      path_id: config.path_id || 'stream1',
                    })}
                  >
                    <span>🌐</span> {t('destinations.externalServer', 'Manual External Server (Unfederated Host)')}
                  </button>
                </div>

                {!isExternal && (selectedProvider || config.peer_node_id) ? (
                  <div className="space-y-2.5">
                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('destinations.selectHubService', 'MediaMTX Service')}
                        </label>
                        <SearchableSelect
                          accent="lime"
                          wrapLabels
                          maxDropdownWidth={440}
                          buttonClassName="p-1.5 font-mono"
                          value={config.peer_node_id ? `peer:${config.peer_node_id}:${config.peer_service_id}` : String(config.provider_service_id || selectedProvider?.id || '')}
                          onChange={val => {
                            if (val.startsWith('peer:')) {
                              const [, pId, sId] = val.split(':');
                              handleSelectRemotePeer(parseInt(pId), parseInt(sId));
                            } else {
                              handleSelectProvider(parseInt(val));
                            }
                          }}
                          options={buildOutputProviderOptions(
                            mediamtxProviders,
                            remoteMtxServices,
                            t('destinations.localServices', 'Local Hubs (This Node)'),
                            t('destinations.remotePeers', 'Federated Remote Peers'),
                            p => `${p.name} (Port :${p.config?.webrtc_port || 8889})`
                          )}
                        />
                      </div>
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('destinations.streamPath', 'Publish Path')}
                        </label>
                        <SearchableSelect
                          accent="lime"
                          wrapLabels
                          maxDropdownWidth={460}
                          buttonClassName="p-1.5"
                          value={configuredPaths.includes(config.path_id || '') ? (config.path_id || '') : '__custom__'}
                          onChange={val => handleSelectPath(val)}
                          options={[
                            ...configuredPaths.map(pName => ({
                              value: pName,
                              label: `/${pName}${activePathsDict[pName]?.mode === 'open' ? ' (LAN Open)' : ''} ${getOptionLockStatus('mediamtx', pName)}`,
                            })),
                            { value: '__custom__', label: t('destinations.customPathOption', '+ Custom Path Slug...') },
                          ]}
                        />
                      </div>
                    </div>

                    {/* TLS / HTTPS toggle if supported by hub */}
                    {activeMtxCfg.ssl_enabled && (
                      <div className="flex items-center justify-between p-2 bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg">
                        <div className="text-xs">
                          <span className="font-bold text-[var(--text-primary)] flex items-center gap-1.5">
                            🔒 {t('destinations.enableHttpsWhip', 'Encrypted HTTPS WHIP Ingest (TLS)')}
                          </span>
                          <span className="text-[10px] text-[var(--text-secondary)] block">
                            Port :{activeMtxCfg.webrtc_port || 8889}
                          </span>
                        </div>
                        <input
                          type="checkbox"
                          checked={Boolean(config.tls)}
                          onChange={e => {
                            if (config.peer_node_id && config.peer_service_id) {
                              handleSelectRemotePeer(config.peer_node_id, config.peer_service_id, e.target.checked);
                            } else if (selectedProvider) {
                              handleSelectProvider(selectedProvider.id, e.target.checked);
                            }
                          }}
                          className="accent-brand-lime cursor-pointer w-4 h-4"
                        />
                      </div>
                    )}

                    {(!config.path_id || !configuredPaths.includes(config.path_id)) && (
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('destinations.customPathSlug', 'Custom Path Slug')}
                        </label>
                        <input
                          type="text"
                          placeholder="e.g. live1, channel_master"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                          value={config.path_id || ''}
                          onChange={e => {
                            const newPath = e.target.value.replace(/[^a-zA-Z0-9_\-\/]/g, '');
                            const scheme = config.tls ? 'https' : 'http';
                            const pubUser = config.publish_user || config.auth_user || '';
                            const pubPass = config.publish_pass || config.auth_pass || '';
                            const authPrefix = pubUser ? `${encodeURIComponent(pubUser)}:${encodeURIComponent(pubPass)}@` : '';
                            update({
                              path_id: newPath,
                              url: `${scheme}://${authPrefix}${currentHost}:${config.port || '8889'}/${newPath}/whip`,
                            });
                          }}
                        />
                      </div>
                    )}

                    {/* Resource collision warning banner */}
                    {renderCollisionWarning(getResourceLock('mediamtx', config.path_id || ''), config.path_id || '')}

                    {/* Generated URL & Auto-computed field */}
                    <div>
                      <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                        {t('destinations.generatedWhipUrl', 'Generated Target WHIP Ingestion URL')}
                      </label>
                      <input
                        type="text"
                        readOnly
                        className="w-full bg-[var(--input-bg)] border border-brand-lime/40 rounded-lg p-1.5 text-xs font-mono text-brand-lime select-all cursor-pointer"
                        value={config.url || ''}
                      />
                    </div>
                  </div>
                ) : (
                  /* Remote Hub Mode */
                  <div className="space-y-2">
                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.remoteHostIp', 'Remote Host / IP')}<span className="text-red-500 ml-0.5">*</span>
                        </label>
                        <input
                          type="text"
                          placeholder="e.g. mediamtx.mycorp.lan"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                          value={config.host || ''}
                          onChange={e => {
                            const h = e.target.value;
                            const port = config.port || '8889';
                            const path = config.path_id || 'stream1';
                            update({ host: h, url: `http://${h}:${port}/${path}/whip` });
                          }}
                        />
                      </div>
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('destinations.port', 'Port')}
                        </label>
                        <input
                          type="text"
                          placeholder="8889"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                          value={config.port || '8889'}
                          onChange={e => {
                            const p = e.target.value;
                            update({ port: p, url: `http://${config.host || '127.0.0.1'}:${p}/${config.path_id || 'stream1'}/whip` });
                          }}
                        />
                      </div>
                    </div>
                    <div>
                      <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                        {t('destinations.generatedWhipUrl', 'Generated Target WHIP Ingestion URL')}
                      </label>
                      <input
                        type="text"
                        readOnly
                        className="w-full bg-[var(--input-bg)] border border-brand-lime/40 rounded-lg p-1.5 text-xs font-mono text-brand-lime select-all"
                        value={config.url || ''}
                      />
                    </div>
                  </div>
                )}
              </div>
            ) : (
              /* Manual Standalone WHIP Mode */
              <div className="space-y-1.5 animate-in fade-in duration-200">
                <label htmlFor="dest-whip-url" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                  {t('destinations.whipIngestUrl', 'WHIP Ingestion URL')}<span className="text-red-500 ml-0.5">*</span>
                </label>
                <input
                  type="text"
                  id="dest-whip-url"
                  name="url"
                  placeholder="WHIP Ingestion URL (e.g. http://mediamtx:8889/mystream/whip)"
                  className={`w-full bg-[var(--input-bg)] border rounded-lg p-1.5 text-xs outline-none font-mono placeholder-[var(--text-secondary)]/40 ${
                    validationErrors?.url
                      ? 'border-red-500/50 focus:border-red-500 bg-red-500/5'
                      : 'border-[var(--glass-border)] focus:border-purple-400'
                  }`}
                  value={config.url || ''}
                  onChange={e => update({ url: e.target.value })}
                />
                {validationErrors?.url && (
                  <span className="text-[10px] text-red-400 block mt-1">{validationErrors.url}</span>
                )}
              </div>
            )}
          </div>
        );
      })()}

      {config.type === 'alsa' && (
        <div className="space-y-2 animate-in fade-in duration-200">
          {/* Header with Title, Mode Segmented Selector, and Refresh Button */}
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-1.5 mb-0.5">
            <label htmlFor="dest-alsa-card" className="text-[9px] text-text-secondary uppercase font-bold block">
              {t('destinations.alsaPlayoutDevice')}<span className="text-red-500 ml-0.5">*</span>
            </label>
            <div className="flex items-center gap-1.5 self-end sm:self-auto">
              {/* Segmented Mode Selector: Detected Devices vs Manual Input */}
              <div className="inline-flex items-center bg-white/5 border border-glass-border rounded-lg p-0.5" role="radiogroup">
                <button
                  type="button"
                  role="radio"
                  aria-checked={!manualAlsaMode}
                  onClick={() => {
                    setManualAlsaMode(false);
                    const curDev = (config.device || '').trim();
                    if (!curDev || curDev === 'default') {
                      setSelectedCardId('__default__');
                      update({ device: 'default', device_label: undefined });
                    } else {
                      const matchCap = findAlsaDeviceCapability(curDev, alsaCards);
                      const matchCard =
                        (matchCap?.card_index !== undefined && matchCap?.card_index !== null
                          ? alsaCards.find(c => String(c.card_id) === String(matchCap.card_index))
                          : undefined) ||
                        alsaCards.find(c => (c.devices || []).some((d: any) => d.device === curDev));
                      if (matchCard) {
                        setSelectedCardId(matchCard.card_id);
                      } else if (alsaCards.length > 0 && alsaCards[0].devices?.length > 0) {
                        setSelectedCardId(alsaCards[0].card_id);
                        const firstDev = pickFirstAvailableAlsaDevice(
                          alsaCards[0].devices,
                          physicalBindings,
                          'output',
                          currentProcessId,
                          isTask,
                          alsaCards[0]
                        );
                        const matched = (alsaCards[0].devices || []).find((d: any) => d.device === firstDev);
                        update({ device: firstDev, device_label: matched?.name || undefined });
                      } else {
                        setSelectedCardId('__default__');
                        update({ device: 'default', device_label: undefined });
                      }
                    }
                  }}
                  className={`px-2.5 py-1 rounded text-[10px] font-medium transition-all ${
                    !manualAlsaMode
                      ? 'bg-purple-600 text-white shadow-sm'
                      : 'text-text-secondary hover:text-text-primary'
                  }`}
                >
                  🎛️ {t('destinations.modeDetected', 'Detected Devices')}
                </button>
                <button
                  type="button"
                  role="radio"
                  aria-checked={manualAlsaMode}
                  onClick={() => setManualAlsaMode(true)}
                  className={`px-2.5 py-1 rounded text-[10px] font-medium transition-all ${
                    manualAlsaMode
                      ? 'bg-purple-600 text-white shadow-sm'
                      : 'text-text-secondary hover:text-text-primary'
                  }`}
                >
                  ✏️ {t('destinations.modeManual', 'Manual Input')}
                </button>
              </div>

              {/* Refresh Button: Shown only in detected mode */}
              {!manualAlsaMode && (
                <button
                  type="button"
                  title={t('destinations.alsaRefresh')}
                  onClick={() => fetchAlsaPlayback(true)}
                  disabled={loadingAlsaDevices}
                  className="px-2 py-1 rounded-lg bg-white/5 hover:bg-white/10 border border-glass-border text-text-secondary hover:text-text-primary text-[10px] transition-all flex items-center gap-1 disabled:opacity-50"
                >
                  <span className={loadingAlsaDevices ? 'animate-spin inline-block' : 'inline-block'}>🔄</span>
                  <span className="hidden sm:inline">{t('common.refresh', 'Refresh')}</span>
                </button>
              )}
            </div>
          </div>

          {loadingAlsaDevices ? (
            <div className="text-[10px] text-text-secondary animate-pulse py-2 flex items-center gap-2">
              <span className="w-2 h-2 rounded-full bg-purple-400 animate-ping" />
              {t('sources.loadingAlsa')}
            </div>
          ) : manualAlsaMode ? (
            /* MANUAL MODE: Explicit Direct String Input */
            <div className="space-y-1">
              <input
                type="text"
                id="dest-alsa-device"
                name="device"
                placeholder="default, hw:0,0, sysdefault"
                className={`w-full bg-input-bg border rounded-lg p-2 text-xs text-text-primary outline-none font-mono focus:border-purple-400 transition-all ${
                  validationErrors?.device ? 'border-red-500/50 bg-red-500/5' : 'border-glass-border'
                }`}
                value={config.device || ''}
                onChange={e => update({ device: e.target.value, device_label: undefined })}
              />
              <span className="text-[10px] text-text-secondary block">
                {t('sources.alsaDeviceManualHelp', 'Specify custom ALSA device string (e.g. hw:0,0, hw:2,0,1, plughw:1,0 or default).')}
              </span>
              {validationErrors?.device && (
                <span className="text-[10px] text-red-400 block mt-1">{validationErrors.device}</span>
              )}
            </div>
          ) : alsaCards.length === 0 && alsaDevices.length === 0 ? (
            /* EMPTY HARDWARE DETECTED STATE */
            <div className="space-y-1.5 p-2 rounded-lg bg-amber-500/10 border border-amber-500/20">
              <div className="text-[10px] text-amber-500 font-medium">{t('destinations.noAlsaPlaybackDetected')}</div>
              <input
                type="text"
                id="dest-alsa-device"
                name="device"
                placeholder="default, hw:0,0, sysdefault"
                className={`w-full bg-input-bg border rounded-lg p-1.5 text-xs text-text-primary outline-none font-mono ${
                  validationErrors?.device ? 'border-red-500/50 bg-red-500/5' : 'border-glass-border'
                }`}
                value={config.device || ''}
                onChange={e => update({ device: e.target.value, device_label: undefined })}
              />
            </div>
          ) : (
            /* ASSISTED VISUAL MODE: Card Selector + Subdevice Selector */
            <div className="space-y-2">
              {/* Level 1: Sound Card / Host Hardware Selector */}
              <div>
                <label htmlFor="dest-alsa-card" className="text-[9px] text-text-secondary uppercase font-semibold block mb-0.5">
                  {t('destinations.alsaSoundCard')}
                </label>
                <SearchableSelect
                  id="dest-alsa-card"
                  accent="lime"
                  wrapLabels
                  maxDropdownWidth={460}
                  value={selectedCardId !== '' ? String(selectedCardId) : (config.device === 'default' ? '__default__' : '')}
                  onChange={newCardId => {
                    if (newCardId === '__default__') {
                      setSelectedCardId('__default__');
                      update({ device: 'default', device_label: undefined });
                      return;
                    }
                    setSelectedCardId(newCardId);
                    if (newCardId === '') {
                      update({ device: '', device_label: undefined });
                      return;
                    }
                    const card = alsaCards.find(c => String(c.card_id) === String(newCardId));
                    if (card && card.devices && card.devices.length > 0) {
                      const nextDev = pickFirstAvailableAlsaDevice(
                        card.devices,
                        physicalBindings,
                        'output',
                        currentProcessId,
                        isTask,
                        card
                      );
                      const matched = card.devices.find((d: any) => d.device === nextDev);
                      update({ device: nextDev, device_label: matched?.name || undefined });
                    } else {
                      update({ device: '', device_label: undefined });
                    }
                  }}
                  options={[
                    { value: '__default__', label: `🌟 ${t('destinations.defaultDevice', 'System Default (default)')}` },
                    { value: '', label: t('destinations.alsaSelectCard') },
                    ...alsaCards.map(c => {
                      const summary = summarizeAlsaCardAvailability(c, physicalBindings, 'output', currentProcessId, isTask);
                      const statusBadge =
                        summary.total === 0
                          ? ''
                          : summary.available === 0
                          ? ` · 🔴 ${t('physicalDeviceUsage.alsaCardAllBusy', 'All in use ({{total}})', { total: summary.total })}`
                          : ` · 🟢 ${t('physicalDeviceUsage.alsaCardAvailable', '{{available}}/{{total}} available', {
                              available: summary.available,
                              total: summary.total,
                            })}`;
                      return {
                        value: String(c.card_id),
                        label: `🎛️ ${c.card_label || `${c.card_name} [Card ${c.card_id}]`}${statusBadge}`,
                      };
                    }),
                  ]}
                />
              </div>

              {/* Level 2: Subdevice / Channel Selector (Shown only when physical card is selected) */}
              {selectedCardId !== '__default__' && (
                <div>
                  <label htmlFor="dest-alsa-device" className="text-[9px] text-text-secondary uppercase font-semibold block mb-0.5">
                    {t('destinations.alsaSubdevice')}
                  </label>
                  {(() => {
                    const currentCard = alsaCards.find(c => String(c.card_id) === String(selectedCardId));
                    const subdevices = currentCard ? (currentCard.devices || []) : alsaDevices;
                    const resolvedValue = selectedAlsaCapability?.device || config.device || '';

                    return (
                      <SearchableSelect
                        id="dest-alsa-device"
                        accent="lime"
                        wrapLabels
                        maxDropdownWidth={560}
                        buttonClassName={validationErrors?.device ? '!border-red-500/50 !bg-red-500/5' : ''}
                        disabled={subdevices.length === 0}
                        value={resolvedValue}
                        onChange={val => {
                          const matched = subdevices.find((d: any) => d.device === val);
                          update({ device: val, device_label: matched?.name || undefined });
                        }}
                        options={[
                          { value: '', label: t('destinations.alsaSelectSubdevice') },
                          ...subdevices.map((d: any) => {
                            const ev = evaluatePhysicalDeviceUsage(
                              physicalBindings,
                              'alsa',
                              d.device,
                              'output',
                              currentProcessId,
                              isTask,
                              {
                                card_index: currentCard?.card_id ?? d.card_index,
                                card_alsa_id: currentCard?.card_alsa_id ?? d.card_alsa_id,
                                ...d,
                              }
                            );
                            const suffix = formatPhysicalDeviceOptionSuffix(ev, t);
                            return {
                              value: d.device,
                              label: `${d.name} (${d.device})${suffix}`,
                            };
                          }),
                        ]}
                      />
                    );
                  })()}
                  {validationErrors?.device && (
                    <span className="text-[10px] text-red-400 block mt-1">{validationErrors.device}</span>
                  )}
                </div>
              )}
            </div>
          )}

          {!loadingAlsaDevices && config.device && String(config.device).trim() !== 'default' && (
            <PhysicalDeviceUsageBanner
              evaluation={selectedAlsaEvaluation}
              deviceLabel={selectedAlsaLabel}
              currentDirection="output"
              deviceKind="alsa"
            />
          )}
        </div>
      )}

      {config.type === 'pipewire' && (() => {
        const pipewireProviders = providers.filter(p => p.service_type === 'pipewire_hub');
        const targetId = Number(config.provider_service_id || config.pipewire_service_id);
        const selectedHub = pipewireProviders.find(p => Number(p.id) === targetId) || pipewireProviders[0];
        const virtualSinks: any[] = getHubVirtualSinks(selectedHub);
        const currentSinkId = config.sink_id || config.device || (virtualSinks[0]?.id || 'mix_bus');

        return (
          <div className="space-y-3 p-3 bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-xl animate-in fade-in duration-200">
            {/* Header */}
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <span className="text-sm">🌐</span>
                <span className="text-xs font-bold text-brand-lime uppercase tracking-wider">
                  {t('destinations.pipewire.title', 'PipeWire Audio Hub Output')}
                </span>
              </div>
              {selectedHub && (
                <span className={`text-[10px] px-2 py-0.5 rounded-full font-mono font-semibold border ${
                  selectedHub.status === 'running'
                    ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-400'
                    : 'bg-zinc-500/10 border-zinc-500/30 text-[var(--text-secondary)]'
                }`}>
                  {selectedHub.status === 'running' ? t('common.active', 'Active') : t('common.inactive', 'Inactive')}
                </span>
              )}
            </div>

            {pipewireProviders.length === 0 ? (
              <div className="p-3 rounded-lg bg-amber-500/10 border border-amber-500/30 text-amber-300 text-xs flex items-start gap-2">
                <span>⚠️</span>
                <div>
                  <p className="font-semibold">{t('destinations.pipewire.noHubsTitle', 'No PipeWire Audio Hubs Found')}</p>
                  <p className="text-[11px] text-amber-200/80 mt-0.5">
                    {t('destinations.pipewire.noHubs', 'Create and start a PipeWire Audio Hub service first in the Services tab.')}
                  </p>
                </div>
              </div>
            ) : (
              <div className="space-y-2.5">
                {/* Selector 1: Hub Service */}
                <div>
                  <label htmlFor="dest-pw-provider" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-1">
                    {t('destinations.pipewire.hubService', 'PipeWire Audio Hub Service')}
                  </label>
                  <SearchableSelect
                    id="dest-pw-provider"
                    accent="lime"
                    wrapLabels
                    maxDropdownWidth={420}
                    value={String(selectedHub?.id || config.provider_service_id || '')}
                    onChange={val => {
                      if (!val) return;
                      const nextHubId = Number(val);
                      const nextHub = pipewireProviders.find(h => Number(h.id) === nextHubId);
                      const nextSinks = getHubVirtualSinks(nextHub);
                      const defaultSink = nextSinks[0]?.id || 'mix_bus';
                      update({
                        provider_service_id: nextHubId,
                        pipewire_service_id: nextHubId,
                        sink_id: defaultSink,
                        device: defaultSink,
                      });
                    }}
                    options={[
                      { value: '', label: t('destinations.pipewire.selectHub', 'Select PipeWire Hub...') },
                      ...pipewireProviders.map(h => ({
                        value: String(h.id),
                        label: `${h.name} (${h.status === 'running' ? t('common.active', 'Active') : t('common.inactive', 'Inactive')})`,
                      })),
                    ]}
                  />
                </div>

                {/* Selector 2: Target Virtual Audio Sink */}
                <div>
                  <label htmlFor="dest-pw-sink" className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-1">
                    {t('destinations.pipewire.sinkTarget', 'Target Virtual Audio Sink')}
                  </label>
                  <SearchableSelect
                    id="dest-pw-sink"
                    accent="lime"
                    wrapLabels
                    maxDropdownWidth={480}
                    value={currentSinkId}
                    onChange={selectedSink => {
                      update({
                        sink_id: selectedSink,
                        device: selectedSink,
                      });
                    }}
                    options={
                      virtualSinks.length === 0
                        ? [{ value: 'default', label: t('destinations.pipewire.defaultSink', 'System Default (default)') }]
                        : virtualSinks.map((s: any) => ({
                            value: s.id,
                            label: `🎛️ ${s.name || s.id} (${s.channels || 2}ch) [${s.id}]${s.aes67_enabled ? ' [AES67 Tx]' : ''}`,
                          }))
                    }
                  />
                  <p className="text-[10px] text-[var(--text-secondary)] mt-1">
                    {t('destinations.pipewire.sinkHelp', 'FFmpeg injects uncompressed audio directly into this PipeWire virtual sink via the PulseAudio socket.')}
                  </p>
                </div>
              </div>
            )}
          </div>
        );
      })()}

      {/* ── Recommended Broadcast Recipe Card ── */}
      {renderBroadcastRecipe(
        config.type,
        codecConfig,
        hasVideo,
        hasAudio,
        t,
        config.type === 'file' ? resolveEffectiveFileContainer(config.container, hasVideo, Boolean(isTask)) : undefined,
        Boolean(isTask)
      )}
    </div>
  );
};

const renderBroadcastRecipe = (
  type: string,
  codecConfig: any,
  hasVideo: boolean,
  hasAudio: boolean,
  t: any,
  fileContainer?: string,
  isTask?: boolean
) => {
  const filePolicy = getFileContainerAudioPolicy(fileContainer);
  const fileContainerLabelMap: Record<string, string> = {
    mp4_frag: 'MP4 Fragmentado (empty_moov)',
    mp4: 'MP4',
    mkv: 'Matroska (MKV)',
    mov: 'MOV (QuickTime)',
    mpegts: 'MPEG-TS',
    ts: 'MPEG-TS',
    mp3: 'MP3 Audio (.mp3)',
    ogg: 'OGG (.ogg)',
    flac: 'FLAC (.flac)',
    aac: 'AAC ADTS (.aac)',
    mka: 'Matroska Audio (.mka)',
    wav: 'WAV PCM (.wav)',
  };
  const resolvedContainerLabel =
    (fileContainer && fileContainerLabelMap[fileContainer]) ||
    (hasVideo ? 'MP4 / MKV / MPEG-TS' : 'MP3 / OGG / FLAC / AAC / MKA');
  const fileRecipe = !hasVideo
    ? {
        title: isTask
          ? t('destinations.recipeFileAudioTaskTitle', 'Grabación de Audio (Tarea)')
          : t('destinations.recipeFileAudioServiceTitle', 'Grabación Continua 24/7 (Solo Audio)'),
        video: t('destinations.recipeVideoNone', 'Ninguno (Solo Audio)'),
        audio: filePolicy?.recommendedAudioLabel || 'MP3 (libmp3lame) / Opus / FLAC / AAC / Copy',
        container: !isTask ? `${resolvedContainerLabel} — Segmentado` : resolvedContainerLabel,
        details: t(
          'destinations.recipeFileAudioDetails',
          'Grabación local solo audio. Ajusta el códec de audio al contenedor elegido (o usa Stream Copy si la fuente ya viene en ese códec).'
        ),
      }
    : {
        title: isTask
          ? t('destinations.recipeFileVideoTaskTitle', 'Grabación Local (Tarea)')
          : t('destinations.recipeFileVideoServiceTitle', 'Grabación Continua 24/7 (Archivo Segmentado)'),
        video: isTask ? 'ProRes (edición) / H.264 / H.265 / Copy' : 'H.264 (AVC) / H.265 (HEVC) / Copy',
        audio: filePolicy?.recommendedAudioLabel || 'AAC-LC / PCM / Copy',
        container: !isTask ? `${resolvedContainerLabel} — Segmentado` : resolvedContainerLabel,
        details: t(
          'destinations.recipeFileVideoDetails',
          'Muxer local para volcado a disco. En Servicios 24/7 segmenta automáticamente en bloques tolerantes a cortes sin pérdida.'
        ),
      };
  const recipes: Record<string, { title: string; video: string; audio: string; details: string; container: string }> = {
    udp: {
      title: "UDP Multicast (MPEG-TS)",
      video: "H.264 (AVC) / H.265 (HEVC)",
      audio: "MP2 (MPEG-2 Audio) / AAC-LC",
      container: "MPEG-TS",
      details: "Ideal para cabeceras y decodificadores locales en redes LAN. Utiliza códecs estándar y un tamaño de paquete (pkt_size) de 1316 para alineación óptima de red."
    },
    srt: {
      title: "SRT Stream (Low Latency WAN)",
      video: "H.265 (HEVC) / H.264 (AVC)",
      audio: "Opus (libopus) / AAC / MP2",
      container: "MPEG-TS",
      details: "Recomendado para enlaces WAN inestables de contribución punto a punto. La combinación de HEVC con Opus o MP2 ofrece excelente eficiencia y tolerancia a pérdidas."
    },
    rtmp: {
      title: "RTMP / RTMPS Ingest",
      video: "H.264 (AVC)",
      audio: "AAC-LC",
      container: "FLV (Autogestionado)",
      details: "Estándar de facto para ingesta en redes sociales (YouTube, Twitch, Facebook). No admite HEVC u Opus en la mayoría de plataformas tradicionales."
    },
    whip: {
      title: "WHIP Push (WebRTC Live Ingest)",
      video: "H.264 (AVC) / VP8 / VP9 — zero-latency settings",
      audio: "Opus (libopus)",
      container: "WebRTC Payload",
      details: "Ideal para monitorización interactiva sub-segundo en MediaMTX o Janus. Se admiten códecs H.264, VP8 y VP9 (hardware y software). Requiere obligatoriamente tune: zerolatency."
    },
    ndi: {
      title: "NDI Output (Studio IP LAN)",
      video: "SpeedHQ (Interno)",
      audio: "PCM Sin Compresión",
      container: "NDI Stream",
      details: "Excelente para producción local y mezcladores software (vMix, OBS). El codificador SpeedHQ y audio raw se gestionan automáticamente."
    },
    decklink: {
      title: "Blackmagic DeckLink (Physical SDI/HDMI)",
      video: "rawvideo (UYVY 4:2:2 sin compresión) / v210",
      audio: "pcm_s16le / pcm_s24le (PCM)",
      container: "Dispositivo físico",
      details: "Salida de hardware directa para monitores profesionales o matrices SDI. Los códecs deben ser configurados estrictamente sin compresión en la pestaña de códecs."
    },
    file: fileRecipe,
    hls: {
      title: "HLS Live Streaming (HTTP Live)",
      video: "H.264 (AVC) / H.265 (HEVC)",
      audio: "AAC-LC / Opus",
      container: "HLS (.m3u8 + segmentos)",
      details: "Ideal para distribución masiva web. Genera playlists (.m3u8) y segmentos indexados. Requiere códecs con amplio soporte en navegadores móviles."
    },
    icecast: {
      title: "Icecast2 (Audio Streaming)",
      video: "Ninguno (Solo Audio)",
      audio: "MP3 / AAC / Opus / Vorbis",
      container: "ADTS / Ogg / MP3 Stream",
      details: "Destinado a radio por internet o streaming de audio puro. Permite ingesta remota hacia servidores Icecast2."
    },
    alsa: {
      title: "ALSA Audio Playout (Dispositivo de Sonido)",
      video: "Ninguno (Solo Audio)",
      audio: "PCM (16/24-bit)",
      container: "Dispositivo de audio ALSA",
      details: "Salida directa hacia dispositivos de hardware Linux/ALSA (por ejemplo, tarjetas de sonido analógicas, digitales o interfaces virtuales)."
    },
    rtp: {
      title: "RTP Session Stream",
      video: "H.264 (AVC)",
      audio: "AAC / Opus / PCM",
      container: "RTP Session",
      details: "Flujo unicast directo sin contenedor de transporte pesado, comúnmente utilizado para contribuciones de bajísima latencia o integraciones con sistemas legacy."
    },
    pipewire: {
      title: "PipeWire Audio Hub (Virtual Audio Bus)",
      video: "Ninguno (Solo Audio)",
      audio: "PCM (16/24-bit / Direct Stream Copy)",
      container: "PulseAudio Emulation Socket",
      details: "Inyección directa hacia un bus virtual de PipeWire. El audio inyectado se puede enrutar hacia salidas físicas locales o retransmitir por red mediante multidifusión AES67 / Dante."
    }
  };

  const recipe = recipes[type];
  if (!recipe) return null;

  const status = evaluateCodecRecipeStatus({
    outputType: type,
    vcodec: codecConfig?.vcodec,
    acodec: codecConfig?.acodec,
    container: fileContainer,
    hasVideo,
    hasAudio,
  });

  const toneConfig = {
    ok: {
      container: 'bg-emerald-500/5 border-emerald-500/20',
      header: 'text-emerald-400',
      icon: '✓',
      badge: t('destinations.recipeStatusOk', 'Compatible'),
    },
    info: {
      container: 'bg-blue-500/5 border-blue-500/20',
      header: 'text-blue-400',
      icon: 'ℹ',
      badge: t('destinations.recipeStatusInfo', 'Sugerencia'),
    },
    warning: {
      container: 'bg-brand-orange/10 border-brand-orange/30',
      header: 'text-brand-orange',
      icon: '⚠️',
      badge: t('destinations.recipeStatusWarning', 'Revisar códecs'),
    },
  }[status];

  return (
    <div className={`mt-4 p-3 border rounded-xl text-[10px] space-y-1.5 animate-in fade-in duration-200 ${toneConfig.container}`}>
      <div className={`flex items-center justify-between gap-2 font-bold ${toneConfig.header}`}>
        <span>{t('destinations.recommendedRecipe')}</span>
        <span className="text-[9px] uppercase tracking-wider px-1.5 py-0.5 rounded bg-[var(--input-bg)] border border-[var(--glass-border)]">
          {toneConfig.icon} {toneConfig.badge}
        </span>
      </div>
      <div className="grid grid-cols-2 gap-x-3 gap-y-1.5 text-text-secondary">
        <div>
          <span className="font-bold block text-[9px] uppercase tracking-wider text-text-secondary">{t('destinations.videoCodec')}</span>
          <span className="text-[var(--text-primary)] font-mono">{recipe.video}</span>
        </div>
        <div>
          <span className="font-bold block text-[9px] uppercase tracking-wider text-text-secondary">{t('destinations.audioCodec')}</span>
          <span className="text-[var(--text-primary)] font-mono">{recipe.audio}</span>
        </div>
        <div className="col-span-2">
          <span className="font-bold block text-[9px] uppercase tracking-wider text-text-secondary">{t('destinations.containerMuxer')}</span>
          <span className="text-[var(--text-primary)] font-mono">{recipe.container}</span>
        </div>
      </div>
      <div className="text-[10px] text-text-secondary border-t border-[var(--glass-border)] pt-1.5 leading-relaxed">
        {recipe.details}
      </div>
    </div>
  );
};

export default React.memo(DestinationPanel);
