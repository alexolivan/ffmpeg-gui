import React from 'react';
import { useTranslation } from 'react-i18next';
import type { SystemCapabilities } from '../codec/codecRegistry';
import {
  type BroadcastStandard,
  getDefaultFramerateForStandard,
  orderDecklinkFormatOptions,
} from '../../utils/broadcastStandard';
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
import { MediaLibraryIcon, PlayIcon } from '../Icons';
import { MediaPickerModal } from '../modals/MediaPickerModal';
import { MediaPreviewModal } from '../modals/MediaPreviewModal';
import {
  estimateCronIntervalSeconds,
  formatAssetSpecs,
  formatBytes,
  formatDurationSec,
  type MediaAssetItem,
  type MediaAssetSummary,
  type MediaPickerKindFilter,
} from '../../utils/mediaHelpers';

const buildInputProviderOptions = (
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

// ── Input source types ───────────────────────────────────────────

export interface InputSourceConfig {
  type: string;
  path?: string;
  host?: string;
  port?: string;
  mode?: string;
  device?: string;
  device_label?: string;
  name?: string;
  latency?: number;
  pattern?: string;
  size?: string;
  rate?: string;
  frequency?: number;
  video_input?: string;
  audio_input?: string;
  format_code?: string;
  pixel_format?: string;
  hwaccel?: string;
  hwaccel_output_format?: string;
  streamid?: string;
  frames_destination?: string;
  media_source_mode?: 'managed' | 'manual';
  media_asset_id?: number | null;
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
  icecast_mode?: boolean;
  icecast_mount?: string;
  icecast_target_type?: 'local' | 'remote' | 'managed' | 'external';
  tls?: boolean;
  display_num?: string | number;
  video_size?: string;
  framerate?: string | number;
  draw_mouse?: number | boolean;
  offset_x?: number;
  offset_y?: number;
  sink_id?: string;
  pipewire_service_id?: number | null;
}

interface InputSourcePanelProps {
  label: string;
  accentColor: string;
  config: InputSourceConfig;
  /** Restrict available source types (e.g. audio-only sources) */
  allowedTypes?: string[];
  onChange: (config: InputSourceConfig) => void;
  systemCapabilities?: SystemCapabilities;
  onSyncAlsaAudio?: (alsaDevice: string) => void;
  ffmpegBuildId?: number | null;
  selectedDecklinkSdkVersion?: string | null;
  selectedBuildHasDecklink?: boolean | null;
  idPrefix?: string;
  storages?: any[];
  currentProcessId?: number | string | null;
  isTask?: boolean;
  scheduleType?: string;
  scheduleCron?: string;
  broadcastStandard?: BroadcastStandard;
  defaultDecklinkFormat?: string;
}

const getHubSinkList = (hub: any, key: 'virtual_sinks' | 'remote_sinks'): any[] => {
  const nested = hub?.config?.pipewire_config?.[key];
  const root = hub?.config?.[key];
  if (Array.isArray(nested) && nested.length > 0) return nested;
  if (Array.isArray(root) && root.length > 0) return root;
  return Array.isArray(nested) ? nested : (Array.isArray(root) ? root : []);
};

const ALL_SOURCE_TYPES = [
  { value: 'file', labelKey: 'sources.types.file', label: 'Local File / VOD' },
  { value: 'desktop', labelKey: 'sources.types.desktop', label: 'Virtual Desktop (x11grab)' },
  { value: 'pipewire', labelKey: 'sources.types.pipewire', label: 'PipeWire Audio Hub' },
  { value: 'srt', labelKey: 'sources.types.srt', label: 'SRT Stream' },
  { value: 'ndi', labelKey: 'sources.types.ndi', label: 'NDI Source' },
  { value: 'udp', labelKey: 'sources.types.udp', label: 'UDP / MPEG-TS' },
  { value: 'rtp', labelKey: 'sources.types.rtp', label: 'RTP Stream' },
  { value: 'decklink', labelKey: 'sources.types.decklink', label: 'Blackmagic Decklink' },
  { value: 'alsa', labelKey: 'sources.types.alsa', label: 'ALSA Audio Device' },
  { value: 'v4l2', labelKey: 'sources.types.v4l2', label: 'Video4Linux2 (USB/Magewell)' },
  { value: 'lavfi_video', labelKey: 'sources.types.lavfi_video', label: 'Internal Generator (Video)' },
  { value: 'lavfi_audio', labelKey: 'sources.types.lavfi_audio', label: 'Internal Generator (Audio)' },
  { value: 'http_audio', labelKey: 'sources.types.http_audio', label: 'HTTP Audio Stream (Icecast/Shoutcast)' },
  { value: 'rtmp', labelKey: 'sources.types.rtmp', label: 'RTMP Stream' },
  { value: 'hls', labelKey: 'sources.types.hls', label: 'HLS Stream' },
];

const deviceCache: {
  decklinkDevices: string[] | null;
  decklinkDeviceDetails: Record<string, DecklinkDeviceCapability>;
  decklinkFormats: Record<string, any[]>;
  v4l2Devices: any[] | null;
  v4l2Formats: Record<string, any[]>;
  alsaDevices: any[] | null;
  alsaHierarchicalCards: any[] | null;
} = {
  decklinkDevices: null,
  decklinkDeviceDetails: {},
  decklinkFormats: {},
  v4l2Devices: null,
  v4l2Formats: {},
  alsaDevices: null,
  alsaHierarchicalCards: null,
};

const InputSourcePanel: React.FC<InputSourcePanelProps> = ({
  label,
  accentColor,
  config,
  allowedTypes,
  onChange,
  systemCapabilities,
  onSyncAlsaAudio,
  ffmpegBuildId,
  selectedDecklinkSdkVersion = null,
  selectedBuildHasDecklink = null,
  idPrefix = 'input',
  storages = [],
  currentProcessId = null,
  isTask = false,
  scheduleType = 'manual',
  scheduleCron = '',
  broadcastStandard = '50hz',
  defaultDecklinkFormat = '',
}) => {
  const { t } = useTranslation();
  const decklinkAvailable = systemCapabilities?.decklink?.available ?? true;
  const avahiAvailable = systemCapabilities?.avahi?.available ?? true;

  let filteredSourceTypes = ALL_SOURCE_TYPES;
  if (!decklinkAvailable) {
    filteredSourceTypes = filteredSourceTypes.filter(t => t.value !== 'decklink');
  }

  const types = allowedTypes
    ? filteredSourceTypes.filter(t => allowedTypes.includes(t.value))
    : filteredSourceTypes;

  const update = (patch: Partial<InputSourceConfig>) => {
    onChange({ ...config, ...patch });
  };

  const [devices, setDevices] = React.useState<string[]>([]);
  const [showMediaPicker, setShowMediaPicker] = React.useState(false);
  const [selectedAssetSummary, setSelectedAssetSummary] = React.useState<MediaAssetSummary | MediaAssetItem | null>(null);
  const [previewAsset, setPreviewAsset] = React.useState<MediaAssetItem | null>(null);
  const [loadingDevices, setLoadingDevices] = React.useState(false);
  const [formats, setFormats] = React.useState<{ code: string; description: string }[]>([]);
  const [loadingFormats, setLoadingFormats] = React.useState(false);
  const [manualDeviceMode, setManualDeviceMode] = React.useState(false);

  // V4L2 State
  const [v4l2Devices, setV4l2Devices] = React.useState<any[]>([]);
  const [loadingV4l2Devices, setLoadingV4l2Devices] = React.useState(false);
  const [v4l2Formats, setV4l2Formats] = React.useState<any[]>([]);
  const [loadingV4l2Formats, setLoadingV4l2Formats] = React.useState(false);
  const [decklinkDeviceDetails, setDecklinkDeviceDetails] = React.useState<Record<string, DecklinkDeviceCapability>>(
    deviceCache.decklinkDeviceDetails || {}
  );

  const resolvedDecklinkValue = React.useMemo(
    () =>
      config.type === 'decklink'
        ? resolveDecklinkOptionValue(config.device, devices, decklinkDeviceDetails)
        : '',
    [config.type, config.device, devices, decklinkDeviceDetails]
  );
  const effectiveDecklinkKey = resolvedDecklinkValue || config.device || '';

  const physicalBindings = usePhysicalDeviceBindings(
    config.type === 'decklink' || config.type === 'v4l2' || config.type === 'alsa'
  );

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
            'input',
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

  const selectedV4l2Evaluation = React.useMemo(
    () =>
      config.type === 'v4l2'
        ? evaluatePhysicalDeviceUsage(
            physicalBindings,
            'v4l2',
            config.device,
            'input',
            currentProcessId,
            isTask
          )
        : null,
    [physicalBindings, config.type, config.device, currentProcessId, isTask]
  );
  const [manualV4l2Mode, setManualV4l2Mode] = React.useState(false);

  // ALSA State
  const [alsaDevices, setAlsaDevices] = React.useState<any[]>([]);
  const [alsaCards, setAlsaCards] = React.useState<any[]>([]);
  const [selectedCardId, setSelectedCardId] = React.useState<string | number>('');
  const [loadingAlsaDevices, setLoadingAlsaDevices] = React.useState(false);
  const [manualAlsaMode, setManualAlsaMode] = React.useState(false);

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
            'input',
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

  // Virtual Desktop (x11grab) State
  const [desktops, setDesktops] = React.useState<any[]>([]);
  const [loadingDesktops, setLoadingDesktops] = React.useState(false);
  const [manualDesktopMode, setManualDesktopMode] = React.useState(false);
  const [pairedAlsaDevice, setPairedAlsaDevice] = React.useState<string | null>(null);

  React.useEffect(() => {
    if (config.type !== 'file' || !config.media_asset_id) {
      setSelectedAssetSummary(null);
      return;
    }
    let active = true;
    fetch(`/api/media/assets/${config.media_asset_id}/summary`)
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (active && data) setSelectedAssetSummary(data);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [config.type, config.media_asset_id]);

  React.useEffect(() => {
    let active = true;
    setLoadingDesktops(true);
    fetch('/processes')
      .then(res => res.ok ? res.json() : [])
      .then((procs: any[]) => {
        if (!active) return;
        const desktopList = procs.filter((p: any) => p.service_type === 'desktop');
        setDesktops(desktopList);
      })
      .catch(err => {
        console.error('Error fetching desktops in InputSourcePanel:', err);
        if (active) setDesktops([]);
      })
      .finally(() => {
        if (active) setLoadingDesktops(false);
      });
    return () => { active = false; };
  }, []);

  // PipeWire Audio Hub State
  const [pipewireHubs, setPipewireHubs] = React.useState<any[]>([]);
  const [loadingPipewireHubs, setLoadingPipewireHubs] = React.useState(false);

  React.useEffect(() => {
    let active = true;
    setLoadingPipewireHubs(true);
    fetch('/processes')
      .then(res => res.ok ? res.json() : [])
      .then((procs: any[]) => {
        if (!active) return;
        const hubList = procs.filter((p: any) => p.service_type === 'pipewire_hub');
        setPipewireHubs(hubList);
      })
      .catch(err => {
        console.error('Error fetching PipeWire hubs in InputSourcePanel:', err);
        if (active) setPipewireHubs([]);
      })
      .finally(() => {
        if (active) setLoadingPipewireHubs(false);
      });
    return () => { active = false; };
  }, []);

  React.useEffect(() => {
    if (config.type === 'pipewire' && pipewireHubs.length > 0 && !config.provider_service_id) {
      const firstHub = pipewireHubs[0];
      const virtualSinks = getHubSinkList(firstHub, 'virtual_sinks');
      const remoteSinks = getHubSinkList(firstHub, 'remote_sinks');
      const firstSinkId = virtualSinks[0]?.id || remoteSinks[0]?.id || 'mix_bus';
      update({
        provider_service_id: firstHub.id,
        sink_id: firstSinkId,
        device: `${firstSinkId}.monitor`
      });
    }
  }, [config.type, pipewireHubs]);

  // NDI Scan State
  const [ndiSources, setNdiSources] = React.useState<string[]>([]);
  const [scanningNdi, setScanningNdi] = React.useState(false);
  const [manualNdiMode, setManualNdiMode] = React.useState(false);
  const [scanResult, setScanResult] = React.useState<{
    success: boolean;
    count: number;
    error?: string;
    warning?: string;
    fallbackBuildName?: string;
  } | null>(null);

  const displayedNdiSources = React.useMemo(() => {
    const list = [...ndiSources];
    if (config.name && config.type === 'ndi' && !list.includes(config.name) && config.name !== '__manual__') {
      list.unshift(config.name);
    }
    return list;
  }, [ndiSources, config.name, config.type]);

  const scanNdi = async () => {
    setScanningNdi(true);
    setScanResult(null);
    try {
      const buildParam = ffmpegBuildId ? `?build_id=${ffmpegBuildId}` : '';
      const res = await fetch(`/ndi/sources${buildParam}`);
      if (res.ok) {
        const data = await res.json();
        const sourcesList = data.sources || [];
        setNdiSources(sourcesList);
        setScanResult({
          success: true,
          count: sourcesList.length,
          warning: data.warning,
          fallbackBuildName: data.fallback_build_name,
        });
      } else {
        setScanResult({ success: false, count: 0, error: "Failed to scan" });
      }
    } catch (err) {
      console.error("Failed to scan NDI sources", err);
      setScanResult({ success: false, count: 0, error: String(err) });
    } finally {
      setScanningNdi(false);
    }
  };

  React.useEffect(() => {
    if (config.type !== 'decklink') return;
    let active = true;

    if (deviceCache.decklinkDevices !== null) {
      setDevices(deviceCache.decklinkDevices);
      setDecklinkDeviceDetails(deviceCache.decklinkDeviceDetails || {});
      if (deviceCache.decklinkDevices.length > 0) {
        const resolved = resolveDecklinkOptionValue(
          config.device,
          deviceCache.decklinkDevices,
          deviceCache.decklinkDeviceDetails || {}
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
        const inputs = data.inputs || [];
        const details = data.device_details || {};
        deviceCache.decklinkDevices = inputs;
        deviceCache.decklinkDeviceDetails = details;
        if (active) {
          setDevices(inputs);
          setDecklinkDeviceDetails(details);
          if (inputs.length > 0) {
            const resolved = resolveDecklinkOptionValue(config.device, inputs, details);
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

  React.useEffect(() => {
    if (config.type !== 'decklink' || !effectiveDecklinkKey || manualDeviceMode) {
      setFormats([]);
      return;
    }
    let active = true;

    const cacheKey = effectiveDecklinkKey;
    if (deviceCache.decklinkFormats[cacheKey] !== undefined) {
      setFormats(deviceCache.decklinkFormats[cacheKey]);
      return;
    }

    const fetchFormats = async () => {
      setLoadingFormats(true);
      try {
        const res = await fetch(`/decklink/formats?device=${encodeURIComponent(effectiveDecklinkKey)}`);
        if (!res.ok) throw new Error("Failed to fetch formats");
        const data = await res.json();
        const formatsList = data || [];
        deviceCache.decklinkFormats[cacheKey] = formatsList;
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

  // Fetch V4L2 devices
  React.useEffect(() => {
    if (config.type !== 'v4l2') return;
    let active = true;

    if (deviceCache.v4l2Devices !== null) {
      setV4l2Devices(deviceCache.v4l2Devices);
      if (deviceCache.v4l2Devices.length > 0) {
        const found = deviceCache.v4l2Devices.some((d: any) => d.device === config.device);
        if (!found && config.device) {
          setManualV4l2Mode(true);
        }
      }
      return;
    }

    const fetchV4l2 = async () => {
      setLoadingV4l2Devices(true);
      try {
        const res = await fetch('/v4l2/devices');
        if (!res.ok) throw new Error("Failed to fetch V4L2 devices");
        const data = await res.json();
        const devicesList = data || [];
        deviceCache.v4l2Devices = devicesList;
        if (active) {
          setV4l2Devices(devicesList);
          if (devicesList.length > 0) {
            const found = devicesList.some((d: any) => d.device === config.device);
            if (!found && config.device) {
              setManualV4l2Mode(true);
            }
          }
        }
      } catch (err) {
        console.error("Error fetching V4L2 devices:", err);
      } finally {
        if (active) setLoadingV4l2Devices(false);
      }
    };
    fetchV4l2();
    return () => { active = false; };
  }, [config.type]);

  // Fetch V4L2 formats
  React.useEffect(() => {
    if (config.type !== 'v4l2' || !config.device || manualV4l2Mode) {
      setV4l2Formats([]);
      return;
    }
    let active = true;

    const cacheKey = config.device;
    if (deviceCache.v4l2Formats[cacheKey] !== undefined) {
      setV4l2Formats(deviceCache.v4l2Formats[cacheKey]);
      return;
    }

    const fetchV4l2Formats = async () => {
      setLoadingV4l2Formats(true);
      try {
        const res = await fetch(`/v4l2/formats?device=${encodeURIComponent(config.device || '')}`);
        if (!res.ok) throw new Error("Failed to fetch V4L2 formats");
        const data = await res.json();
        const formatsList = data || [];
        deviceCache.v4l2Formats[cacheKey] = formatsList;
        if (active) {
          setV4l2Formats(formatsList);
        }
      } catch (err) {
        console.error("Error fetching V4L2 formats:", err);
        if (active) setV4l2Formats([]);
      } finally {
        if (active) setLoadingV4l2Formats(false);
      }
    };
    fetchV4l2Formats();
    return () => { active = false; };
  }, [config.type, config.device, manualV4l2Mode]);

  // Fetch ALSA devices (hydrating from cache when available, then refreshing kernel busy state)
  const fetchAlsa = React.useCallback(async (force = false) => {
    const hasCache = !force && deviceCache.alsaHierarchicalCards !== null;
    if (hasCache && deviceCache.alsaHierarchicalCards !== null) {
      setAlsaCards(deviceCache.alsaHierarchicalCards);
      const cachedDevs: any[] = [];
      deviceCache.alsaHierarchicalCards.forEach((c: any) => {
        if (Array.isArray(c.devices)) cachedDevs.push(...c.devices);
      });
      setAlsaDevices(cachedDevs);
    } else {
      setLoadingAlsaDevices(true);
    }

    try {
      const res = await fetch('/alsa/devices-hierarchical');
      if (!res.ok) throw new Error("Failed to fetch hierarchical ALSA devices");
      const cardsList = await res.json();
      const hierarchical = Array.isArray(cardsList) ? cardsList : [];
      deviceCache.alsaHierarchicalCards = hierarchical;
      setAlsaCards(hierarchical);
      const allDevs: any[] = [];
      hierarchical.forEach((c: any) => {
        if (Array.isArray(c.devices)) allDevs.push(...c.devices);
      });
      deviceCache.alsaDevices = allDevs;
      setAlsaDevices(allDevs);
    } catch (err) {
      if (!hasCache) {
        console.error("Error fetching ALSA devices:", err);
        // Fallback to flat /alsa/devices
        try {
          const fallbackRes = await fetch('/alsa/devices');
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
            deviceCache.alsaHierarchicalCards = synthesizedCards;
            setAlsaCards(synthesizedCards);
          }
        } catch (fbErr) {
          console.error("Fallback ALSA query also failed:", fbErr);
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
    fetchAlsa(false);
  }, [config.type, fetchAlsa]);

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

  // Deterministic self-healing port & provider reconciliation
  React.useEffect(() => {
    if (!providers || providers.length === 0) return;
    const mediamtxProviders = providers.filter(p => p.service_type === 'mediamtx_hub');
    const icecastProviders = providers.filter(p => p.service_type === 'icecast_server');

    if (config.type === 'srt' && (config.mediamtx_mode || config.service_target === 'mediamtx')) {
      if (!config.peer_node_id && config.mediamtx_target_type !== 'remote' && config.mediamtx_target_type !== 'external' && mediamtxProviders.length > 0) {
        const prov = mediamtxProviders.find(p => p.id === config.provider_service_id) || mediamtxProviders[0];
        if (prov) {
          const pCfg = prov.config || {};
          const expectedPort = String(pCfg.srt_port || 8890);
          if (config.port !== expectedPort || config.provider_service_id !== prov.id) {
            update({
              provider_service_id: prov.id,
              port: expectedPort,
              host: config.host || '127.0.0.1',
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
    } else if (config.type === 'hls' && (config.mediamtx_mode || config.service_target === 'mediamtx')) {
      if (!config.peer_node_id && config.mediamtx_target_type !== 'remote' && config.mediamtx_target_type !== 'external' && mediamtxProviders.length > 0) {
        const prov = mediamtxProviders.find(p => p.id === config.provider_service_id) || mediamtxProviders[0];
        if (prov) {
          const pCfg = prov.config || {};
          const expectedPort = String(pCfg.hls_port || 8888);
          if (config.port !== expectedPort || config.provider_service_id !== prov.id) {
            update({
              provider_service_id: prov.id,
              port: expectedPort,
              host: config.host || '127.0.0.1',
            });
          }
        }
      }
    } else if (config.type === 'http_audio' && (config.icecast_mode || config.service_target === 'icecast')) {
      if (!config.peer_node_id && config.icecast_target_type !== 'remote' && config.icecast_target_type !== 'external' && icecastProviders.length > 0) {
        const prov = icecastProviders.find(p => p.id === config.provider_service_id) || icecastProviders[0];
        if (prov) {
          const pCfg = prov.config || {};
          const isTls = Boolean(config.tls || pCfg.is_ssl);
          const expectedPort = String(isTls ? (pCfg.ssl_port || 7443) : (pCfg.port || 7000));
          if (config.port !== expectedPort || config.provider_service_id !== prov.id) {
            update({
              provider_service_id: prov.id,
              port: expectedPort,
              host: config.host || '127.0.0.1',
            });
          }
        }
      }
    }
  }, [providers, config.type, config.provider_service_id, config.mediamtx_mode, config.service_target, config.icecast_mode, config.tls, config.peer_node_id, config.mediamtx_target_type, config.icecast_target_type]);

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-1.5 mb-0.5">
        <span className="w-1.5 h-1.5 rounded-full animate-pulse" style={{ backgroundColor: accentColor }} />
        <label htmlFor={`${idPrefix}-type`} className="font-bold text-[10px] uppercase tracking-wider cursor-pointer" style={{ color: accentColor }}>
          {label}
        </label>
      </div>

      <select
        id={`${idPrefix}-type`}
        name="type"
        className="w-full bg-white/5 border border-white/10 rounded-lg p-2 text-xs outline-none transition-all"
        value={config.type}
        onChange={e => {
          const newType = e.target.value;
          const isHwSupported = ['file', 'srt', 'udp', 'rtp', 'rtmp', 'hls'].includes(newType);
          const defaultDesk = desktops[0];
          const defaultDeskCfg = defaultDesk?.config?.desktop_config || defaultDesk?.config || {};
          update({
            type: newType,
            path: '', host: '', port: '', mode: ['srt', 'tcp'].includes(newType) ? 'listener' : undefined, device: '', name: '',
            provider_service_id: undefined,
            peer_node_id: undefined,
            peer_service_id: undefined,
            mediamtx_mode: undefined,
            service_target: undefined,
            mediamtx_target_type: undefined,
            path_id: undefined,
            stream_action: undefined,
            icecast_mode: undefined,
            icecast_target_type: undefined,
            pattern: newType === 'lavfi_video' ? 'testsrc' : newType === 'lavfi_audio' ? 'sine' : '',
            size: newType === 'lavfi_video' ? '1920x1080' : undefined,
            rate: newType === 'lavfi_video' ? String(getDefaultFramerateForStandard(broadcastStandard)) : undefined,
            frequency: newType === 'lavfi_audio' ? 1000 : undefined,
            ...(newType === 'desktop' ? {
              display_num: defaultDeskCfg.display_num !== undefined ? String(defaultDeskCfg.display_num) : '99',
              video_size: defaultDeskCfg.resolution || '1920x1080',
              framerate: defaultDeskCfg.framerate !== undefined ? Number(defaultDeskCfg.framerate) : getDefaultFramerateForStandard(broadcastStandard),
              provider_service_id: defaultDesk ? defaultDesk.id : null,
              draw_mouse: 0,
            } : {}),
            ...(newType === 'decklink'
              ? { format_code: defaultDecklinkFormat || '' }
              : {}),
            ...(newType === 'pipewire' ? (() => {
              const firstHub = pipewireHubs[0];
              const vSinks = getHubSinkList(firstHub, 'virtual_sinks');
              const rSinks = getHubSinkList(firstHub, 'remote_sinks');
              const firstSink = vSinks[0]?.id || rSinks[0]?.id || 'mix_bus';
              return {
                provider_service_id: firstHub?.id || null,
                sink_id: firstSink,
                device: `${firstSink}.monitor`
              };
            })() : {}),
            ...(!isHwSupported ? {
              hwaccel: 'none',
              hwaccel_output_format: '',
              frames_destination: 'cpu'
            } : {})
          });
        }}
      >
        {types.map(tItem => (
          <option key={tItem.value} value={tItem.value}>{t(tItem.labelKey, tItem.label)}</option>
        ))}
      </select>

      {/* ── Type-specific fields ── */}
      {config.type === 'file' && (() => {
        const isManagedFile =
          config.media_source_mode === 'managed' ||
          (config.media_source_mode !== 'manual' && Boolean(config.media_asset_id));

        const pickerKindFilter: MediaPickerKindFilter = allowedTypes
          ? (allowedTypes.includes('alsa') && !allowedTypes.includes('desktop')
              ? 'audio_compatible'
              : !allowedTypes.includes('alsa')
                ? 'video_compatible'
                : 'any')
          : 'any';

        const cronIntervalSec = isTask && scheduleType === 'recurring'
          ? estimateCronIntervalSeconds(scheduleCron)
          : null;
        const durationExceedsCron = Boolean(
          cronIntervalSec &&
          selectedAssetSummary?.duration_sec &&
          selectedAssetSummary.duration_sec > cronIntervalSec
        );

        const openPreviewForSelected = async () => {
          if (!config.media_asset_id) return;
          try {
            const res = await fetch(`/api/media/assets/${config.media_asset_id}`);
            if (res.ok) {
              const fullAsset: MediaAssetItem = await res.json();
              setPreviewAsset(fullAsset);
            }
          } catch {
            // Keep silent if forbidden by cross-ref rule
          }
        };

        return (
          <div className="space-y-2.5">
            {/* Dual Mode Selector: Media Manager vs Manual Path */}
            <div className="flex items-center gap-1.5 bg-[var(--input-bg)] p-1 rounded-lg border border-[var(--glass-border)] w-fit">
              <button
                type="button"
                onClick={() => update({ media_source_mode: 'managed' })}
                className={`px-2.5 py-1 rounded-md text-[10px] font-bold uppercase tracking-wider transition-all cursor-pointer ${
                  isManagedFile
                    ? 'bg-brand-lime text-black shadow-sm'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
              >
                {t('sources.mediaManagerMode', 'Media Manager')}
              </button>
              <button
                type="button"
                onClick={() => update({ media_source_mode: 'manual', media_asset_id: null })}
                className={`px-2.5 py-1 rounded-md text-[10px] font-bold uppercase tracking-wider transition-all cursor-pointer ${
                  !isManagedFile
                    ? 'bg-brand-lime text-black shadow-sm'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
              >
                {t('sources.manualPathMode', 'Manual Path')}
              </button>
            </div>

            {isManagedFile ? (
              <div className="p-2.5 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)] flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
                <div className="min-w-0 space-y-0.5">
                  {config.media_asset_id ? (
                    <>
                      <div className="flex items-center gap-2 flex-wrap">
                        <MediaLibraryIcon size={14} className="text-brand-lime shrink-0" />
                        <strong className="text-xs font-bold text-[var(--text-primary)] truncate">
                          {selectedAssetSummary?.filename || config.relative_path || `#${config.media_asset_id}`}
                        </strong>
                        {selectedAssetSummary?.status === 'missing' && (
                          <span className="text-[9px] font-bold uppercase px-1.5 py-0.5 rounded bg-red-500/15 text-red-400 border border-red-500/30">
                            {t('media.statusMissing', 'Missing')}
                          </span>
                        )}
                      </div>
                      <div className="text-[10px] font-mono text-[var(--text-secondary)] truncate">
                        {selectedAssetSummary
                          ? `${formatAssetSpecs(selectedAssetSummary)} · ${formatBytes(selectedAssetSummary.size_bytes)}`
                          : config.relative_path || t('common.loading', 'Loading...')}
                      </div>
                    </>
                  ) : (
                    <span className="text-xs text-[var(--text-secondary)]">
                      {t('sources.noMediaAssetSelected', 'No media file selected from Media Manager yet.')}
                    </span>
                  )}
                </div>

                <div className="flex items-center gap-1.5 shrink-0">
                  {config.media_asset_id && selectedAssetSummary && ('can_preview' in selectedAssetSummary ? selectedAssetSummary.can_preview : true) && (
                    <button
                      type="button"
                      onClick={() => void openPreviewForSelected()}
                      className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--glass-border)] text-xs text-[var(--text-primary)] hover:border-brand-lime/40 cursor-pointer flex items-center gap-1"
                    >
                      <PlayIcon size={12} />
                      <span>{t('media.previewBtn', 'Inspect')}</span>
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => setShowMediaPicker(true)}
                    className="px-3 py-1.5 rounded-lg bg-brand-lime/15 hover:bg-brand-lime/25 text-brand-lime border border-brand-lime/40 text-xs font-bold cursor-pointer"
                  >
                    {t('sources.browseMediaManager', 'Browse Media Manager')}
                  </button>
                </div>
              </div>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                <div>
                  <label htmlFor={`${idPrefix}-storage`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">{t('sources.mediaStorage')}</label>
                  <SearchableSelect
                    id={`${idPrefix}-storage`}
                    accent="lime"
                    wrapLabels
                    maxDropdownWidth={440}
                    buttonClassName="p-1.5"
                    value={config.storage_id ? String(config.storage_id) : ''}
                    onChange={val => update({ storage_id: val ? Number(val) : null })}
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
                  <label htmlFor={`${idPrefix}-relative-path`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                    {config.storage_id ? t('sources.relativePath') : t('sources.manualFilePath', 'File Path / Relative Path')}
                  </label>
                  <input
                    type="text"
                    id={`${idPrefix}-relative-path`}
                    name="relative_path"
                    placeholder={config.storage_id ? 'e.g. movies/clip.mp4' : '/path/to/clip.mp4'}
                    className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none focus:border-brand-lime font-mono"
                    value={config.storage_id ? (config.relative_path || '') : (config.path || config.relative_path || '')}
                    onChange={e => {
                      const val = e.target.value;
                      if (config.storage_id) {
                        update({ relative_path: val });
                      } else {
                        update({ path: val, relative_path: val });
                      }
                    }}
                  />
                </div>
              </div>
            )}

            {/* File Input Semantics Info + Cron Overlap Warning */}
            <div className="text-[10px] text-[var(--text-secondary)] bg-[var(--input-bg)] px-2.5 py-1.5 rounded-lg border border-[var(--glass-border)]">
              {isTask
                ? t('sources.taskFileSingleHint', 'Scheduled Task: file plays once without looping; overlapping parallel runs are prevented automatically.')
                : t('sources.serviceFileLoopHint', '24/7 Service: file plays in an infinite real-time loop (-stream_loop -1 -re).')}
            </div>

            {durationExceedsCron && cronIntervalSec && selectedAssetSummary?.duration_sec && (
              <div className="p-2.5 rounded-lg bg-amber-500/10 border border-amber-500/35 text-amber-400 text-[11px] leading-snug">
                ⚠ {t('sources.taskDurationCronWarning', 'File duration ({{fileDur}}) exceeds the cron interval (~{{cronSec}}s). Overlapping triggers will be skipped cleanly by the Scheduler while an execution is still running.', {
                  fileDur: formatDurationSec(selectedAssetSummary.duration_sec),
                  cronSec: cronIntervalSec,
                })}
              </div>
            )}

            {showMediaPicker && (
              <MediaPickerModal
                mode="selectAsset"
                kindFilter={pickerKindFilter}
                initialStorageId={config.storage_id ?? null}
                onClose={() => setShowMediaPicker(false)}
                onSelectAsset={(asset) => {
                  setSelectedAssetSummary(asset);
                  update({
                    media_source_mode: 'managed',
                    media_asset_id: asset.id,
                    storage_id: asset.storage_id,
                    relative_path: asset.relative_path,
                  });
                }}
              />
            )}

            {previewAsset && (
              <MediaPreviewModal API="" asset={previewAsset} onClose={() => setPreviewAsset(null)} />
            )}
          </div>
        );
      })()}

      {/* ── Virtual Desktop (x11grab) Input Panel ── */}
      {config.type === 'desktop' && (() => {
        const selectedDesktop = desktops.find(d => d.id === config.provider_service_id);
        const dCfg = selectedDesktop?.config?.desktop_config || selectedDesktop?.config || {};
        const nativeDisplay = dCfg.display_num !== undefined ? String(dCfg.display_num) : '99';
        const nativeRes = dCfg.resolution || '1920x1080';
        const nativeFps = dCfg.framerate !== undefined ? Number(dCfg.framerate) : getDefaultFramerateForStandard(broadcastStandard);

        const currentDisplay = config.display_num !== undefined && config.display_num !== ''
          ? String(config.display_num).replace(/^:/, '').replace(/\.0$/, '')
          : (selectedDesktop ? nativeDisplay : '99');
        const currentRes = config.video_size || config.size || (selectedDesktop ? nativeRes : '1920x1080');
        const currentFps = config.framerate !== undefined && config.framerate !== ''
          ? Number(config.framerate)
          : (config.rate !== undefined && config.rate !== '' ? Number(config.rate) : (selectedDesktop ? nativeFps : getDefaultFramerateForStandard(broadcastStandard)));
        const drawMouse = Boolean(config.draw_mouse === 1 || config.draw_mouse === true);

        const isFpsMatched = selectedDesktop ? currentFps === nativeFps : true;
        const isResMatched = selectedDesktop ? currentRes.trim().toLowerCase() === nativeRes.trim().toLowerCase() : true;
        const isFullySynced = Boolean(selectedDesktop && isFpsMatched && isResMatched);

        const handleSelectDesktop = (provIdStr: string) => {
          if (provIdStr === '__manual__') {
            setManualDesktopMode(true);
            update({
              provider_service_id: null,
            });
            return;
          }
          setManualDesktopMode(false);
          const provId = Number(provIdStr);
          const target = desktops.find(d => d.id === provId);
          if (target) {
            const tCfg = target.config?.desktop_config || target.config || {};
            const tDisplay = tCfg.display_num !== undefined ? String(tCfg.display_num) : '99';
            const tRes = tCfg.resolution || '1920x1080';
            const tFps = tCfg.framerate !== undefined ? Number(tCfg.framerate) : getDefaultFramerateForStandard(broadcastStandard);
            update({
              provider_service_id: provId,
              display_num: tDisplay,
              video_size: tRes,
              framerate: tFps,
            });
          } else {
            update({
              provider_service_id: null,
            });
          }
        };

        const handleAlign = () => {
          if (selectedDesktop) {
            update({
              display_num: nativeDisplay,
              video_size: nativeRes,
              framerate: nativeFps,
            });
          }
        };

        const deskCfg = selectedDesktop?.config?.desktop_config || selectedDesktop?.config || {};
        const deskDispNum = Number(deskCfg.display_num ?? currentDisplay ?? 99) || 0;
        const alsaSub = deskCfg.alsa_subdevice !== undefined && deskCfg.alsa_subdevice !== null
          ? Number(deskCfg.alsa_subdevice)
          : (deskDispNum % 8);
        const loopbackCaptureDev = `hw:Loopback,1,${alsaSub}`;

        return (
          <div className="space-y-3 p-3 bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-xl">
            {/* Header */}
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <span className="text-sm">🖥️</span>
                <span className="text-xs font-bold text-brand-lime uppercase tracking-wider">
                  {t('sources.desktop.title', 'Virtual Desktop Ingest (x11grab)')}
                </span>
              </div>
              {selectedDesktop && (
                <span className="text-[10px] px-2 py-0.5 rounded-full bg-brand-lime/10 border border-brand-lime/30 text-brand-lime font-mono">
                  Display :{nativeDisplay}.0
                </span>
              )}
            </div>

            {/* Desktop Selector */}
            <div>
              <label htmlFor={`${idPrefix}-desktop-provider`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-1">
                {t('sources.desktop.selectDesktop', 'Target Virtual Desktop')}
              </label>
              {loadingDesktops ? (
                <div className="text-xs text-[var(--text-secondary)] py-1.5 flex items-center gap-2">
                  <span className="animate-spin text-brand-lime">↻</span>
                  {t('common.loading', 'Loading virtual desktops...')}
                </div>
              ) : desktops.length === 0 ? (
                <div className="p-2.5 rounded-lg bg-amber-500/10 border border-amber-500/30 text-amber-300 text-xs flex items-center gap-2">
                  <span>⚠️</span>
                  <span>{t('sources.desktop.noDesktopsFound', 'No active Virtual Desktop found. You can configure one in Services or enter an X11 display manually.')}</span>
                </div>
              ) : (
                <SearchableSelect
                  id={`${idPrefix}-desktop-provider`}
                  accent="lime"
                  wrapLabels
                  maxDropdownWidth={460}
                  value={manualDesktopMode ? '__manual__' : (config.provider_service_id ? String(config.provider_service_id) : '')}
                  onChange={val => handleSelectDesktop(val)}
                  options={[
                    { value: '', label: t('sources.desktop.chooseDesktop', '-- Select Virtual Desktop --') },
                    ...desktops.map(desk => {
                      const cfg = desk.config?.desktop_config || desk.config || {};
                      return {
                        value: String(desk.id),
                        label: `#${desk.id} - ${desk.alias || desk.name} (Display :${cfg.display_num ?? 99} • ${cfg.resolution || '1920x1080'} @ ${cfg.framerate ?? 30} fps)`,
                      };
                    }),
                    { value: '__manual__', label: t('sources.desktop.manualDesktop', 'Manual / Custom X11 Display') },
                  ]}
                />
              )}
            </div>

            {/* Intelligent Sync Assistant Banner */}
            {selectedDesktop && (
              <div className="transition-all duration-200">
                {isFullySynced ? (
                  <div className="p-2.5 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-emerald-400 text-xs flex items-center justify-between">
                    <div className="flex items-center gap-2">
                      <span className="text-emerald-400 font-bold">✓</span>
                      <div>
                        <div className="font-semibold">
                          {t('sources.desktop.syncedBadge', '✓ Synchronized with Desktop #{{id}} ({{res}} @ {{fps}} fps)', {
                            id: selectedDesktop.id,
                            res: nativeRes,
                            fps: nativeFps
                          })}
                        </div>
                        <div className="text-[10px] text-emerald-300/70">
                          {t('sources.desktop.syncedHelp', 'Optimal capture pipeline without temporal judder or redundant scaling.')}
                        </div>
                      </div>
                    </div>
                    <span className="text-[10px] uppercase font-mono px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300">
                      1:1 Sync
                    </span>
                  </div>
                ) : (
                  <div className="p-2.5 rounded-lg bg-amber-500/10 border border-amber-500/30 text-amber-300 text-xs space-y-2">
                    <div className="flex items-start gap-2">
                      <span className="text-base mt-0.5">⚠️</span>
                      <div className="flex-1">
                        <div className="font-semibold text-amber-200">
                          {t('sources.desktop.mismatchWarning', 'Ingest parameters desynchronized from native display (#{{id}}: {{nativeRes}} @ {{nativeFps}} fps vs Ingest: {{currentRes}} @ {{currentFps}} fps). Risk of temporal judder or redundant CPU overhead.', {
                            id: selectedDesktop.id,
                            nativeRes,
                            nativeFps,
                            currentRes,
                            currentFps
                          })}
                        </div>
                        <div className="text-[10px] text-amber-300/70 mt-0.5">
                          {t('sources.desktop.mismatchTip', 'Framerate or resolution differences cause software scaling/conversion in FFmpeg.')}
                        </div>
                      </div>
                    </div>
                    <div className="flex justify-end">
                      <button
                        type="button"
                        onClick={handleAlign}
                        className="px-2.5 py-1 bg-amber-500/20 hover:bg-amber-500/30 text-amber-200 border border-amber-500/40 rounded text-xs font-semibold flex items-center gap-1.5 transition-all shadow-sm active:scale-95"
                      >
                        <span>🔄</span>
                        {t('sources.desktop.alignButton', 'Align with Desktop')}
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* Desktop Virtual Audio Pairing Assistant (ALSA Loopback) */}
            {onSyncAlsaAudio && (
              <div className="p-2.5 rounded-lg border border-brand-lime/20 bg-brand-lime/5 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-2 transition-all">
                <div className="space-y-0.5">
                  <div className="flex items-center gap-1.5">
                    <span className="text-xs">🔊</span>
                    <span className="text-[10px] font-bold uppercase tracking-wider text-brand-lime">
                      {t('sources.desktop.audioLoopbackTitle', 'Virtual Audio Capture')}
                    </span>
                    <span className="text-[9px] font-mono px-1.5 py-0.5 rounded bg-brand-lime/10 text-brand-lime border border-brand-lime/20">
                      {loopbackCaptureDev}
                    </span>
                  </div>
                  <p className="text-[11px] text-[var(--text-secondary)]">
                    {pairedAlsaDevice === loopbackCaptureDev
                      ? t('sources.desktop.audioPairedNotice', '✓ Audio paired with {{device}} as secondary input source.', { device: loopbackCaptureDev })
                      : t('sources.desktop.audioPairingTip', 'x11grab only provides video. Pair the desktop ALSA loopback channel to broadcast audio.')}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    onSyncAlsaAudio(loopbackCaptureDev);
                    setPairedAlsaDevice(loopbackCaptureDev);
                  }}
                  className={`px-2.5 py-1 rounded-lg text-xs font-bold flex items-center gap-1.5 transition-all shadow-sm cursor-pointer whitespace-nowrap self-end sm:self-center ${
                    pairedAlsaDevice === loopbackCaptureDev
                      ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40'
                      : 'bg-brand-lime hover:bg-brand-lime/90 text-black'
                  }`}
                >
                  <span>🔗</span>
                  {pairedAlsaDevice === loopbackCaptureDev
                    ? t('sources.desktop.audioPairedButton', 'Audio Paired (hw:Loopback,1,{{sub}})', { sub: alsaSub })
                    : t('sources.desktop.pairAudioButton', 'Pair Desktop Audio (hw:Loopback,1,{{sub}})', { sub: alsaSub })}
                </button>
              </div>
            )}

            {/* Ingest Geometry & Display Controls */}
            <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5 pt-1">
              <div>
                <label htmlFor={`${idPrefix}-display-num`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-1">
                  {t('sources.desktop.displayNum', 'X11 Display Socket')}
                </label>
                <div className="flex items-center">
                  <span className="bg-white/5 border border-r-0 border-[var(--glass-border)] rounded-l-lg px-2 py-1.5 text-xs text-[var(--text-secondary)] font-mono">
                    :
                  </span>
                  <input
                    type="text"
                    id={`${idPrefix}-display-num`}
                    value={currentDisplay}
                    onChange={e => update({ display_num: e.target.value.replace(/^:/, '').replace(/\.0$/, '') })}
                    placeholder="99"
                    className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-r-lg p-1.5 text-xs text-[var(--text-primary)] outline-none focus:border-brand-lime font-mono"
                  />
                </div>
                <span className="text-[9px] text-[var(--text-secondary)] mt-0.5 block">
                  {t('sources.desktop.displayNumHelp', 'Target display socket number (e.g. 99 for :99.0)')}
                </span>
              </div>

              <div>
                <label htmlFor={`${idPrefix}-video-size`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-1">
                  {t('sources.desktop.videoSize', 'Resolution (video_size)')}
                </label>
                <input
                  type="text"
                  id={`${idPrefix}-video-size`}
                  value={currentRes}
                  onChange={e => update({ video_size: e.target.value })}
                  placeholder="1920x1080"
                  className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none focus:border-brand-lime font-mono"
                />
                <div className="flex items-center gap-1 mt-1">
                  {['1920x1080', '1280x720', '2560x1440'].map(preset => (
                    <button
                      key={preset}
                      type="button"
                      onClick={() => update({ video_size: preset })}
                      className={`text-[9px] px-1.5 py-0.5 rounded border transition-colors ${
                        currentRes === preset
                          ? 'bg-brand-lime/20 border-brand-lime/50 text-brand-lime font-bold'
                          : 'bg-white/5 border-[var(--glass-border)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                      }`}
                    >
                      {preset}
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <label htmlFor={`${idPrefix}-framerate`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-1">
                  {t('sources.desktop.framerate', 'Framerate (fps)')}
                </label>
                <input
                  type="number"
                  id={`${idPrefix}-framerate`}
                  value={currentFps}
                  min={1}
                  max={120}
                  onChange={e => update({ framerate: Number(e.target.value) || getDefaultFramerateForStandard(broadcastStandard) })}
                  placeholder={String(getDefaultFramerateForStandard(broadcastStandard))}
                  className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none focus:border-brand-lime font-mono"
                />
                <div className="flex items-center gap-1 mt-1">
                  {[24, 25, 30, 50, 60].map(fpsVal => (
                    <button
                      key={fpsVal}
                      type="button"
                      onClick={() => update({ framerate: fpsVal })}
                      className={`text-[9px] px-1.5 py-0.5 rounded border transition-colors ${
                        currentFps === fpsVal
                          ? 'bg-brand-lime/20 border-brand-lime/50 text-brand-lime font-bold'
                          : 'bg-white/5 border-[var(--glass-border)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                      }`}
                    >
                      {fpsVal}
                    </button>
                  ))}
                </div>
              </div>
            </div>

            {/* Mouse Cursor Toggle */}
            <div className="pt-2 border-t border-[var(--glass-border)]">
              <label htmlFor={`${idPrefix}-draw-mouse`} className="flex items-center gap-2 cursor-pointer group">
                <input
                  type="checkbox"
                  id={`${idPrefix}-draw-mouse`}
                  checked={drawMouse}
                  onChange={e => update({ draw_mouse: e.target.checked ? 1 : 0 })}
                  className="w-4 h-4 accent-brand-lime rounded cursor-pointer"
                />
                <div>
                  <span className="text-xs font-semibold text-[var(--text-primary)] group-hover:text-brand-lime transition-colors">
                    {t('sources.desktop.drawMouse', 'Capture Mouse Cursor (draw_mouse)')}
                  </span>
                  <p className="text-[10px] text-[var(--text-secondary)]">
                    {t('sources.desktop.drawMouseHelp', 'Record pointer movements. Keep disabled for a clean broadcast feed.')}
                  </p>
                </div>
              </label>
            </div>

            {/* Optional Offset Coordinates */}
            <details className="text-xs text-[var(--text-secondary)] group">
              <summary className="cursor-pointer select-none py-1 hover:text-[var(--text-primary)] transition-colors flex items-center gap-1 text-[10px] font-bold uppercase tracking-wider">
                <span>▶</span>
                <span>{t('sources.desktop.advancedOffsets', 'Custom Window Offsets (Optional)')}</span>
              </summary>
              <div className="grid grid-cols-2 gap-2 pt-2">
                <div>
                  <label htmlFor={`${idPrefix}-offset-x`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                    {t('sources.desktop.offsetX', 'Offset X (px)')}
                  </label>
                  <input
                    type="number"
                    id={`${idPrefix}-offset-x`}
                    value={config.offset_x ?? ''}
                    onChange={e => update({ offset_x: e.target.value !== '' ? Number(e.target.value) : undefined })}
                    placeholder="0"
                    className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none focus:border-brand-lime font-mono"
                  />
                </div>
                <div>
                  <label htmlFor={`${idPrefix}-offset-y`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                    {t('sources.desktop.offsetY', 'Offset Y (px)')}
                  </label>
                  <input
                    type="number"
                    id={`${idPrefix}-offset-y`}
                    value={config.offset_y ?? ''}
                    onChange={e => update({ offset_y: e.target.value !== '' ? Number(e.target.value) : undefined })}
                    placeholder="0"
                    className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none focus:border-brand-lime font-mono"
                  />
                </div>
              </div>
            </details>
          </div>
        );
      })()}

      {/* ── HTTP Audio (Icecast / Shoutcast) Input Assistant ── */}
      {config.type === 'http_audio' && (() => {
        const icecastProviders = providers.filter(p => p.service_type === 'icecast_server');
        const remoteIcecastServices = remotePeers.flatMap(peer =>
          (peer.cached_services || peer.cached_services_json || [])
            .filter((s: any) => s.service_type === 'icecast_server')
            .map((s: any) => ({ peer, svc: s }))
        );
        const hasManagedProviders = icecastProviders.length > 0 || remoteIcecastServices.length > 0;
        const isIcecastMode = Boolean(config.icecast_mode || config.service_target === 'icecast' || config.provider_service_id || config.peer_node_id);
        const isExternal = (config.icecast_target_type === 'external' || (config.icecast_target_type === 'remote' && !config.peer_node_id)) || (!config.provider_service_id && !config.peer_node_id && !hasManagedProviders);
        const selectedProvider = icecastProviders.find(p => p.id === config.provider_service_id) || icecastProviders[0];

        // Resolve active icecast configuration (Local vs Peer)
        let availableMounts: any[] = [];
        let activeTls = false;
        let activePort = '8000';
        let currentHost = '127.0.0.1';

        if (config.peer_node_id) {
          const peer = remotePeers.find(p => p.id === config.peer_node_id);
          const services = peer ? (peer.cached_services || peer.cached_services_json || []) : [];
          const svc = services.find((s: any) => s.id === config.peer_service_id);
          const protos = svc?.protocols || {};
          availableMounts = Array.isArray(protos.mounts) ? protos.mounts : [];
          activeTls = Boolean(protos.ssl_enabled);
          activePort = String(config.tls ? (protos.ssl_port || 8443) : (protos.port || 8000));
          try {
            currentHost = peer ? new URL(peer.base_url).hostname : '127.0.0.1';
          } catch {
            currentHost = peer ? peer.base_url.replace(/https?:\/\//, '').split(':')[0] : '127.0.0.1';
          }
        } else {
          const iceCfg = selectedProvider?.config || {};
          availableMounts = Array.isArray(iceCfg.mounts) ? iceCfg.mounts : [];
          activeTls = Boolean(iceCfg.ssl_enabled || iceCfg.is_ssl);
          activePort = String(config.tls ? (iceCfg.ssl_port || 7443) : (iceCfg.port || 7000));
          currentHost = '127.0.0.1';
        }

        const mountNames = availableMounts.map((m: any) => typeof m === 'string' ? m : m.mount_name).filter(Boolean);

        const handleSelectProvider = (provId: number, isTls?: boolean) => {
          const prov = icecastProviders.find(p => p.id === provId);
          if (!prov) return;
          const pCfg = prov.config || {};
          const pMounts: any[] = Array.isArray(pCfg.mounts) ? pCfg.mounts : [];
          const firstMount = pMounts.length > 0 ? (typeof pMounts[0] === 'string' ? pMounts[0] : pMounts[0].mount_name) : (config.icecast_mount || '/live.mp3');

          const useTls = isTls !== undefined ? isTls : Boolean(pCfg.ssl_enabled || pCfg.is_ssl);
          const port = useTls ? (pCfg.ssl_port || 7443) : (pCfg.port || 7000);
          const scheme = useTls ? 'https' : 'http';
          const rUser = config.read_user || config.auth_user || '';
          const rPass = config.read_pass || config.auth_pass || '';
          const authPrefix = rUser ? `${encodeURIComponent(rUser)}:${encodeURIComponent(rPass)}@` : '';
          const genUrl = `${scheme}://${authPrefix}127.0.0.1:${port}${firstMount.startsWith('/') ? firstMount : `/${firstMount}`}`;

          update({
            provider_service_id: prov.id,
            peer_node_id: undefined,
            peer_service_id: undefined,
            service_target: 'icecast',
            icecast_target_type: 'managed',
            host: '127.0.0.1',
            port: String(port),
            icecast_mount: firstMount,
            icecast_mode: true,
            tls: useTls,
            path: genUrl,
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
          const pMounts: any[] = Array.isArray(protos.mounts) ? protos.mounts : [];
          const firstMount = pMounts.length > 0
            ? (typeof pMounts[0] === 'string' ? pMounts[0] : pMounts[0].mount_name)
            : (config.icecast_mount || '/live.mp3');

          const useTls = isTls !== undefined ? isTls : Boolean(protos.ssl_enabled);
          const port = useTls ? (protos.ssl_port || 8443) : (protos.port || 8000);
          const scheme = useTls ? 'https' : 'http';
          const rUser = config.read_user || config.auth_user || '';
          const rPass = config.read_pass || config.auth_pass || '';
          const authPrefix = rUser ? `${encodeURIComponent(rUser)}:${encodeURIComponent(rPass)}@` : '';
          const genUrl = `${scheme}://${authPrefix}${host}:${port}${firstMount.startsWith('/') ? firstMount : `/${firstMount}`}`;

          update({
            provider_service_id: undefined,
            peer_node_id: peer.id,
            peer_service_id: svc.id,
            service_target: 'icecast',
            icecast_target_type: 'managed',
            host: host,
            port: String(port),
            icecast_mount: firstMount,
            icecast_mode: true,
            tls: useTls,
            path: genUrl,
          });
        };

        const handleSelectMount = (val: string) => {
          const mountName = val === '__custom__' ? (config.icecast_mount && !mountNames.includes(config.icecast_mount) ? config.icecast_mount : '') : val;
          const scheme = config.tls ? 'https' : 'http';
          const rUser = config.read_user || config.auth_user || '';
          const rPass = config.read_pass || config.auth_pass || '';
          const authPrefix = rUser ? `${encodeURIComponent(rUser)}:${encodeURIComponent(rPass)}@` : '';
          const port = config.port || activePort;
          const cleanMount = mountName ? (mountName.startsWith('/') ? mountName : `/${mountName}`) : '/live.mp3';
          const genUrl = `${scheme}://${authPrefix}${config.host || currentHost}:${port}${cleanMount}`;

          update({
            icecast_mount: mountName,
            path: genUrl,
          });
        };

        return (
          <div className="space-y-3">
            {/* Mode Switcher */}
            <div className="flex bg-[var(--input-bg)] p-0.5 rounded-lg border border-[var(--glass-border)]">
              <button
                type="button"
                className={`flex-1 py-1.5 px-3 text-xs font-semibold rounded-md transition-colors ${
                  !isIcecastMode
                    ? 'bg-amber-500/25 text-[var(--text-primary)] border border-amber-500/40 shadow-sm font-bold'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
                onClick={() => update({
                  icecast_mode: false,
                  service_target: undefined,
                  icecast_mount: undefined,
                  provider_service_id: undefined,
                  peer_node_id: undefined,
                  peer_service_id: undefined,
                  icecast_target_type: undefined,
                })}
              >
                {t('sources.httpAudioManual', 'Manual Direct HTTP / Icecast URL')}
              </button>
              <button
                type="button"
                className={`flex-1 py-1.5 px-3 text-xs font-semibold rounded-md transition-colors flex items-center justify-center gap-1.5 ${
                  isIcecastMode
                    ? 'bg-brand-lime/20 text-brand-lime border border-brand-lime/40 shadow-sm font-bold'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
                onClick={() => {
                  if (icecastProviders.length > 0) {
                    const defaultProv = icecastProviders.find(p => p.id === config.provider_service_id) || icecastProviders[0];
                    handleSelectProvider(defaultProv.id);
                  } else if (remoteIcecastServices.length > 0) {
                    handleSelectRemotePeer(remoteIcecastServices[0].peer.id, remoteIcecastServices[0].svc.id);
                  } else {
                    update({
                      icecast_mode: true,
                      icecast_target_type: 'external',
                      service_target: 'icecast',
                      host: config.host && config.host !== '127.0.0.1' ? config.host : '',
                      port: config.port || '8000',
                      icecast_mount: config.icecast_mount || '/live.mp3',
                      path: `http://${config.host || '127.0.0.1'}:${config.port || '8000'}${config.icecast_mount || '/live.mp3'}`,
                    });
                  }
                }}
              >
                <span>📻</span>
                {t('sources.httpAudioIcecastServer', 'Icecast Server Integration')}
              </button>
            </div>

            {isIcecastMode ? (
              <div className="p-3 bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-xl space-y-3">
                {/* Managed Service vs Manual External Server */}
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
                      if (icecastProviders.length > 0) {
                        const defaultProv = icecastProviders.find(p => p.id === config.provider_service_id) || icecastProviders[0];
                        if (defaultProv) handleSelectProvider(defaultProv.id);
                      } else if (remoteIcecastServices.length > 0) {
                        handleSelectRemotePeer(remoteIcecastServices[0].peer.id, remoteIcecastServices[0].svc.id);
                      }
                    }}
                  >
                    <span>📻</span> {t('sources.managedService', 'Managed Service (Local & Peers)')} {!hasManagedProviders ? `(${t('common.none', 'None')})` : ''}
                  </button>
                  <button
                    type="button"
                    className={`flex-1 py-1 px-2 font-bold rounded transition-all flex items-center justify-center gap-1 ${
                      isExternal
                        ? 'bg-brand-lime/20 text-brand-lime border border-brand-lime/40 shadow-sm'
                        : 'text-[var(--text-secondary)] opacity-60 hover:text-[var(--text-primary)]'
                    }`}
                    onClick={() => update({
                      icecast_target_type: 'external',
                      provider_service_id: undefined,
                      peer_node_id: undefined,
                      peer_service_id: undefined,
                      host: config.host && config.host !== '127.0.0.1' ? config.host : '',
                      port: config.port || '8000',
                    })}
                  >
                    <span>🌐</span> {t('sources.externalServer', 'Manual External Server (Unfederated Host)')}
                  </button>
                </div>

                {!isExternal ? (
                  <div className="space-y-2.5">
                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.selectIcecastService', 'Icecast Service')}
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
                              handleSelectProvider(Number(val));
                            }
                          }}
                          options={buildInputProviderOptions(
                            icecastProviders,
                            remoteIcecastServices,
                            t('sources.localServices', 'Local Services (This Node)'),
                            t('sources.remotePeers', 'Federated Remote Peers'),
                            p => `${p.name} (Port :${p.config?.port || 7000})`
                          )}
                        />
                      </div>
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.icecastMountPoint', 'Mountpoint')}
                        </label>
                        <SearchableSelect
                          accent="lime"
                          wrapLabels
                          maxDropdownWidth={420}
                          buttonClassName="p-1.5 font-mono"
                          value={mountNames.includes(config.icecast_mount || '') ? (config.icecast_mount || '') : '__custom__'}
                          onChange={val => handleSelectMount(val)}
                          options={[
                            ...mountNames.map(mName => ({ value: mName, label: mName })),
                            { value: '__custom__', label: t('sources.customMountOption', '+ Custom Mountpoint...') },
                          ]}
                        />
                      </div>
                    </div>

                    {/* TLS / HTTPS toggle if supported by server */}
                    {activeTls && (
                      <div className="flex items-center justify-between p-2 bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg">
                        <div className="text-xs">
                          <span className="font-bold text-[var(--text-primary)] flex items-center gap-1.5">
                            🔒 {t('sources.enableHttpsIcecast', 'Secure HTTPS Pull (TLS)')}
                          </span>
                          <span className="text-[10px] text-[var(--text-secondary)] block">
                            Port :{activePort}
                          </span>
                        </div>
                        <input
                          type="checkbox"
                          checked={Boolean(config.tls)}
                          onChange={e => {
                            const useTls = e.target.checked;
                            if (config.peer_node_id) {
                              const peer = remotePeers.find(p => p.id === config.peer_node_id);
                              const services = peer ? (peer.cached_services || peer.cached_services_json || []) : [];
                              const svc = services.find((s: any) => s.id === config.peer_service_id);
                              const protos = svc?.protocols || {};
                              const port = useTls ? (protos.ssl_port || 8443) : (protos.port || 8000);
                              const scheme = useTls ? 'https' : 'http';
                              const rUser = config.read_user || config.auth_user || '';
                              const rPass = config.read_pass || config.auth_pass || '';
                              const authPrefix = rUser ? `${encodeURIComponent(rUser)}:${encodeURIComponent(rPass)}@` : '';
                              const mount = config.icecast_mount || '/live.mp3';
                              const cleanMount = mount.startsWith('/') ? mount : `/${mount}`;
                              update({
                                tls: useTls,
                                port: String(port),
                                path: `${scheme}://${authPrefix}${currentHost}:${port}${cleanMount}`,
                              });
                            } else if (selectedProvider) {
                              handleSelectProvider(selectedProvider.id, useTls);
                            }
                          }}
                          className="accent-brand-lime cursor-pointer w-4 h-4"
                        />
                      </div>
                    )}

                    {(!config.icecast_mount || !mountNames.includes(config.icecast_mount)) && (
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.customMountSlug', 'Custom Mountpoint')}
                        </label>
                        <input
                          type="text"
                          placeholder="e.g. /live.mp3, /stream.ogg"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                          value={config.icecast_mount || ''}
                          onChange={e => {
                            const newMount = e.target.value;
                            const scheme = config.tls ? 'https' : 'http';
                            const rUser = config.read_user || config.auth_user || '';
                            const rPass = config.read_pass || config.auth_pass || '';
                            const authPrefix = rUser ? `${encodeURIComponent(rUser)}:${encodeURIComponent(rPass)}@` : '';
                            const cleanMount = newMount ? (newMount.startsWith('/') ? newMount : `/${newMount}`) : '/live.mp3';
                            update({
                              icecast_mount: newMount,
                              path: `${scheme}://${authPrefix}${config.host || currentHost}:${config.port || activePort}${cleanMount}`,
                            });
                          }}
                        />
                      </div>
                    )}

                    {/* Generated URL & Auto-computed field */}
                    <div>
                      <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                        {t('sources.generatedStreamUrl', 'Generated Pull Audio URL')}
                      </label>
                      <input
                        type="text"
                        readOnly
                        className="w-full bg-[var(--input-bg)] border border-brand-lime/40 rounded-lg p-1.5 text-xs font-mono text-brand-lime select-all cursor-pointer"
                        value={config.path || ''}
                      />
                    </div>
                  </div>
                ) : (
                  /* Remote Server Mode */
                  <div className="space-y-2">
                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.remoteHostIp', 'Remote Host / IP')}<span className="text-red-500 ml-0.5">*</span>
                        </label>
                        <input
                          type="text"
                          placeholder="e.g. icecast.radio.lan"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                          value={config.host || ''}
                          onChange={e => {
                            const h = e.target.value;
                            const port = config.port || '8000';
                            const mount = config.icecast_mount || '/live.mp3';
                            const cleanMount = mount.startsWith('/') ? mount : `/${mount}`;
                            update({ host: h, path: `http://${h}:${port}${cleanMount}` });
                          }}
                        />
                      </div>
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.port', 'Port')}
                        </label>
                        <input
                          type="text"
                          placeholder="8000"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                          value={config.port || '8000'}
                          onChange={e => {
                            const p = e.target.value;
                            const mount = config.icecast_mount || '/live.mp3';
                            const cleanMount = mount.startsWith('/') ? mount : `/${mount}`;
                            update({ port: p, path: `http://${config.host || '127.0.0.1'}:${p}${cleanMount}` });
                          }}
                        />
                      </div>
                    </div>
                    <div>
                      <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                        {t('sources.icecastMountPoint', 'Mountpoint')}
                      </label>
                      <input
                        type="text"
                        placeholder="e.g. /live.mp3"
                        className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                        value={config.icecast_mount || ''}
                        onChange={e => {
                          const m = e.target.value;
                          const cleanMount = m ? (m.startsWith('/') ? m : `/${m}`) : '/live.mp3';
                          update({
                            icecast_mount: m,
                            path: `http://${config.host || '127.0.0.1'}:${config.port || '8000'}${cleanMount}`,
                          });
                        }}
                      />
                    </div>
                    <div>
                      <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                        {t('sources.generatedStreamUrl', 'Generated Pull Audio URL')}
                      </label>
                      <input
                        type="text"
                        readOnly
                        className="w-full bg-[var(--input-bg)] border border-brand-lime/40 rounded-lg p-1.5 text-xs font-mono text-brand-lime select-all"
                        value={config.path || ''}
                      />
                    </div>
                  </div>
                )}
              </div>
            ) : (
              /* Manual Mode */
              <div className="space-y-1.5">
                <label htmlFor={`${idPrefix}-http-audio-url`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                  {t('sources.streamUrl', 'Stream URL')}<span className="text-red-500 ml-0.5">*</span>
                </label>
                <input
                  type="text"
                  id={`${idPrefix}-http-audio-url`}
                  name="path"
                  placeholder="e.g. http://icecast.radio.org:8000/live.mp3"
                  className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none focus:border-brand-lime font-mono"
                  value={config.path || ''}
                  onChange={e => update({ path: e.target.value })}
                />
              </div>
            )}
          </div>
        );
      })()}

      {/* ── RTMP Input Assistant ── */}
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

        // Resolve active paths dictionary and security (Local vs Peer)
        let activePathsDict: Record<string, any> = {};
        let activeSecurity: any = {};
        let currentHost = '127.0.0.1';
        let activeSsl = false;
        let activeRtmpsPort = 1936;

        if (config.peer_node_id) {
          const peer = remotePeers.find(p => p.id === config.peer_node_id);
          const services = peer ? (peer.cached_services || peer.cached_services_json || []) : [];
          const svc = services.find((s: any) => s.id === config.peer_service_id);
          const protos = svc?.protocols || {};
          activeSecurity = protos.security || {};
          activeSsl = Boolean(protos.ssl_enabled);
          activeRtmpsPort = protos.rtmps?.port || 1936;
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
          const mtxCfg = selectedProvider?.config || {};
          activeSecurity = mtxCfg.security || {};
          activeSsl = Boolean(mtxCfg.ssl_enabled && mtxCfg.rtmps_enabled);
          activeRtmpsPort = mtxCfg.rtmps_port || 1936;
          currentHost = '127.0.0.1';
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

          let rUser = '';
          let rPass = '';
          if (pathConf.mode === 'custom') {
            rUser = pathConf.read_user || '';
            rPass = pathConf.read_pass || '';
          } else if (pathConf.mode !== 'open') {
            rUser = pathConf.read_user || pCfg.security?.read_user || pCfg.read_user || '';
            rPass = pathConf.read_pass || pCfg.security?.read_pass || pCfg.read_pass || '';
          }

          const useTls = isTls !== undefined ? isTls : Boolean(pCfg.ssl_enabled && pCfg.rtmps_enabled && config.tls);
          const port = useTls ? (pCfg.rtmps_port || 1936) : (pCfg.rtmp_port || 1935);
          const scheme = useTls ? 'rtmps' : 'rtmp';
          const authPrefix = rUser ? `${encodeURIComponent(rUser)}:${encodeURIComponent(rPass)}@` : '';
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
            read_user: rUser,
            read_pass: rPass,
            auth_user: rUser,
            auth_pass: rPass,
            mediamtx_mode: true,
            tls: useTls,
            path: genUrl,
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

          let rUser = '';
          let rPass = '';
          if (pathConf.mode === 'custom') {
            rUser = pathConf.read_user || '';
            rPass = pathConf.read_pass || '';
          } else if (pathConf.mode !== 'open') {
            rUser = pathConf.read_user || protos.security?.read_user || '';
            rPass = pathConf.read_pass || protos.security?.read_pass || '';
          }

          const useTls = isTls !== undefined ? isTls : Boolean(protos.ssl_enabled && protos.rtmps?.enabled && config.tls);
          const rtmpPort = useTls ? (protos.rtmps?.port || 1936) : (protos.rtmp?.port || 1935);
          const scheme = useTls ? 'rtmps' : 'rtmp';
          const authPrefix = rUser ? `${encodeURIComponent(rUser)}:${encodeURIComponent(rPass)}@` : '';
          const genUrl = `${scheme}://${authPrefix}${host}:${rtmpPort}/${firstPath}`;

          update({
            peer_node_id: peer.id,
            peer_service_id: svc.id,
            provider_service_id: undefined,
            service_target: 'mediamtx',
            mediamtx_target_type: 'managed',
            host: host,
            port: String(rtmpPort),
            path_id: firstPath,
            read_user: rUser,
            read_pass: rPass,
            auth_user: rUser,
            auth_pass: rPass,
            mediamtx_mode: true,
            tls: useTls,
            path: genUrl,
          });
        };

        const handleSelectPath = (val: string) => {
          const pathId = val === '__custom__' ? (config.path_id && !configuredPaths.includes(config.path_id) ? config.path_id : '') : val;
          const pathConf = activePathsDict[pathId] || {};
          let rUser = '';
          let rPass = '';
          if (pathConf.mode === 'custom') {
            rUser = pathConf.read_user || '';
            rPass = pathConf.read_pass || '';
          } else if (pathConf.mode !== 'open') {
            rUser = pathConf.read_user || activeSecurity?.read_user || '';
            rPass = pathConf.read_pass || activeSecurity?.read_pass || '';
          }

          const scheme = config.tls ? 'rtmps' : 'rtmp';
          const authPrefix = rUser ? `${encodeURIComponent(rUser)}:${encodeURIComponent(rPass)}@` : '';
          const port = config.port || (config.tls ? '1936' : '1935');
          const genUrl = `${scheme}://${authPrefix}${config.host || currentHost}:${port}/${pathId || 'stream1'}`;

          update({
            path_id: pathId,
            read_user: rUser,
            read_pass: rPass,
            auth_user: rUser,
            auth_pass: rPass,
            path: genUrl,
          });
        };

        return (
          <div className="space-y-3">
            {/* Mode Switcher */}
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
                  service_target: undefined,
                  path_id: undefined,
                  provider_service_id: undefined,
                  peer_node_id: undefined,
                  peer_service_id: undefined,
                  mediamtx_target_type: undefined,
                })}
              >
                {t('sources.rtmpManualDirect', 'Manual Direct RTMP')}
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
                      path: `rtmp://${config.host || '127.0.0.1'}:${config.port || '1935'}/${config.path_id || 'stream1'}`,
                    });
                  }
                }}
              >
                <span>⚡</span>
                {t('sources.rtmpMediaMtxHub', 'MediaMTX Hub Integration')}
              </button>
            </div>

            {isMediaMtxMode ? (
              <div className="p-3 bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-xl space-y-3">
                {/* Managed Service vs Manual External Server */}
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
                    <span>⚡</span> {t('sources.managedService', 'Managed Service (Local & Peers)')} {!hasManagedProviders ? `(${t('common.none', 'None')})` : ''}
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
                      host: config.host && config.host !== '127.0.0.1' ? config.host : '',
                      port: config.port || '1935',
                    })}
                  >
                    <span>🌐</span> {t('sources.externalServer', 'Manual External Server (Unfederated Host)')}
                  </button>
                </div>

                {!isExternal ? (
                  <div className="space-y-2.5">
                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.selectHubService', 'MediaMTX Service')}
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
                              handleSelectProvider(Number(val));
                            }
                          }}
                          options={buildInputProviderOptions(
                            mediamtxProviders,
                            remoteMtxServices,
                            t('sources.localServices', 'Local Hubs (This Node)'),
                            t('sources.remotePeers', 'Federated Remote Peers'),
                            p => `${p.name} (Port :${p.config?.rtmp_port || 1935})`
                          )}
                        />
                      </div>
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.streamPath', 'Stream Path')}
                        </label>
                        <SearchableSelect
                          accent="lime"
                          wrapLabels
                          maxDropdownWidth={420}
                          buttonClassName="p-1.5 font-mono"
                          value={configuredPaths.includes(config.path_id || '') ? (config.path_id || '') : '__custom__'}
                          onChange={val => handleSelectPath(val)}
                          options={[
                            ...configuredPaths.map(pName => ({
                              value: pName,
                              label: `/${pName}${activePathsDict[pName]?.mode === 'open' ? ' (LAN Open)' : ''}`,
                            })),
                            { value: '__custom__', label: t('sources.customPathOption', '+ Custom Path Slug...') },
                          ]}
                        />
                      </div>
                    </div>

                    {/* TLS / RTMPS toggle if supported by hub */}
                    {activeSsl && (
                      <div className="flex items-center justify-between p-2 bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg">
                        <div className="text-xs">
                          <span className="font-bold text-[var(--text-primary)] flex items-center gap-1.5">
                            🔒 {t('sources.enableRtmps', 'Encrypted RTMPS Pull (TLS)')}
                          </span>
                          <span className="text-[10px] text-[var(--text-secondary)] block">
                            Port :{activeRtmpsPort}
                          </span>
                        </div>
                        <input
                          type="checkbox"
                          checked={Boolean(config.tls)}
                          onChange={e => {
                            const useTls = e.target.checked;
                            if (config.peer_node_id && config.peer_service_id) {
                              handleSelectRemotePeer(config.peer_node_id, config.peer_service_id, useTls);
                            } else if (selectedProvider) {
                              handleSelectProvider(selectedProvider.id, useTls);
                            }
                          }}
                          className="accent-brand-lime cursor-pointer w-4 h-4"
                        />
                      </div>
                    )}

                    {(!config.path_id || !configuredPaths.includes(config.path_id)) && (
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.customPathSlug', 'Custom Path Slug')}
                        </label>
                        <input
                          type="text"
                          placeholder="e.g. live1, channel_master"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                          value={config.path_id || ''}
                          onChange={e => {
                            const newPath = e.target.value.replace(/[^a-zA-Z0-9_\-\/]/g, '');
                            const scheme = config.tls ? 'rtmps' : 'rtmp';
                            const rUser = config.read_user || config.auth_user || '';
                            const rPass = config.read_pass || config.auth_pass || '';
                            const authPrefix = rUser ? `${encodeURIComponent(rUser)}:${encodeURIComponent(rPass)}@` : '';
                            update({
                              path_id: newPath,
                              path: `${scheme}://${authPrefix}${config.host || currentHost}:${config.port || (config.tls ? activeRtmpsPort : 1935)}/${newPath}`,
                            });
                          }}
                        />
                      </div>
                    )}

                    {/* Generated URL & Auto-computed field */}
                    <div>
                      <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                        {t('sources.generatedRtmpUrl', 'Generated Source RTMP URL')}
                      </label>
                      <input
                        type="text"
                        readOnly
                        className="w-full bg-[var(--input-bg)] border border-brand-lime/40 rounded-lg p-1.5 text-xs font-mono text-brand-lime select-all cursor-pointer"
                        value={config.path || ''}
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
                            update({ host: h, path: `rtmp://${h}:${port}/${path}` });
                          }}
                        />
                      </div>
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.port', 'Port')}
                        </label>
                        <input
                          type="text"
                          placeholder="1935"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                          value={config.port || '1935'}
                          onChange={e => {
                            const p = e.target.value;
                            update({ port: p, path: `rtmp://${config.host || '127.0.0.1'}:${p}/${config.path_id || 'stream1'}` });
                          }}
                        />
                      </div>
                    </div>
                    <div>
                      <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                        {t('sources.generatedRtmpUrl', 'Generated Source RTMP URL')}
                      </label>
                      <input
                        type="text"
                        readOnly
                        className="w-full bg-[var(--input-bg)] border border-brand-lime/40 rounded-lg p-1.5 text-xs font-mono text-brand-lime select-all"
                        value={config.path || ''}
                      />
                    </div>
                  </div>
                )}
              </div>
            ) : (
              /* Manual Standalone RTMP Mode */
              <div className="space-y-1.5">
                <label htmlFor={`${idPrefix}-rtmp-path`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                  {t('sources.streamUrl', 'Stream URL')}<span className="text-red-500 ml-0.5">*</span>
                </label>
                <input
                  type="text"
                  id={`${idPrefix}-rtmp-path`}
                  name="path"
                  placeholder="RTMP URL (rtmp://server/live/stream)"
                  className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                  value={config.path || ''}
                  onChange={e => update({ path: e.target.value })}
                />
              </div>
            )}
          </div>
        );
      })()}

      {/* ── HLS Input Assistant ── */}
      {config.type === 'hls' && (() => {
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

        // Resolve active paths dictionary and security (Local vs Peer)
        let activePathsDict: Record<string, any> = {};
        let activeSecurity: any = {};
        let currentHost = '127.0.0.1';
        let activeSsl = false;
        let activeHlsPort = 8888;

        if (config.peer_node_id) {
          const peer = remotePeers.find(p => p.id === config.peer_node_id);
          const services = peer ? (peer.cached_services || peer.cached_services_json || []) : [];
          const svc = services.find((s: any) => s.id === config.peer_service_id);
          const protos = svc?.protocols || {};
          activeSecurity = protos.security || {};
          activeSsl = Boolean(protos.ssl_enabled);
          activeHlsPort = protos.hls?.port || 8888;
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
          const mtxCfg = selectedProvider?.config || {};
          activeSecurity = mtxCfg.security || {};
          activeSsl = Boolean(mtxCfg.ssl_enabled && (mtxCfg.hls_encryption || mtxCfg.hlsEncryption || mtxCfg.ssl_enabled));
          activeHlsPort = mtxCfg.hls_port || 8888;
          currentHost = '127.0.0.1';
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

          let rUser = '';
          let rPass = '';
          if (pathConf.mode === 'custom') {
            rUser = pathConf.read_user || '';
            rPass = pathConf.read_pass || '';
          } else if (pathConf.mode !== 'open') {
            rUser = pathConf.read_user || pCfg.security?.read_user || pCfg.read_user || '';
            rPass = pathConf.read_pass || pCfg.security?.read_pass || pCfg.read_pass || '';
          }

          const useTls = isTls !== undefined ? isTls : Boolean(pCfg.ssl_enabled && (pCfg.hls_encryption || pCfg.hlsEncryption));
          const port = pCfg.hls_port || 8888;
          const scheme = useTls ? 'https' : 'http';
          const authPrefix = rUser ? `${encodeURIComponent(rUser)}:${encodeURIComponent(rPass)}@` : '';
          const genUrl = `${scheme}://${authPrefix}127.0.0.1:${port}/${firstPath}/index.m3u8`;

          update({
            provider_service_id: prov.id,
            peer_node_id: undefined,
            peer_service_id: undefined,
            service_target: 'mediamtx',
            mediamtx_target_type: 'managed',
            host: '127.0.0.1',
            port: String(port),
            path_id: firstPath,
            read_user: rUser,
            read_pass: rPass,
            auth_user: rUser,
            auth_pass: rPass,
            mediamtx_mode: true,
            tls: useTls,
            path: genUrl,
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

          let rUser = '';
          let rPass = '';
          if (pathConf.mode === 'custom') {
            rUser = pathConf.read_user || '';
            rPass = pathConf.read_pass || '';
          } else if (pathConf.mode !== 'open') {
            rUser = pathConf.read_user || protos.security?.read_user || '';
            rPass = pathConf.read_pass || protos.security?.read_pass || '';
          }

          const useTls = isTls !== undefined ? isTls : Boolean(protos.ssl_enabled && config.tls);
          const hlsPort = protos.hls?.port || 8888;
          const scheme = useTls ? 'https' : 'http';
          const authPrefix = rUser ? `${encodeURIComponent(rUser)}:${encodeURIComponent(rPass)}@` : '';
          const genUrl = `${scheme}://${authPrefix}${host}:${hlsPort}/${firstPath}/index.m3u8`;

          update({
            peer_node_id: peer.id,
            peer_service_id: svc.id,
            provider_service_id: undefined,
            service_target: 'mediamtx',
            mediamtx_target_type: 'managed',
            host: host,
            port: String(hlsPort),
            path_id: firstPath,
            read_user: rUser,
            read_pass: rPass,
            auth_user: rUser,
            auth_pass: rPass,
            mediamtx_mode: true,
            tls: useTls,
            path: genUrl,
          });
        };

        const handleSelectPath = (val: string) => {
          const pathId = val === '__custom__' ? (config.path_id && !configuredPaths.includes(config.path_id) ? config.path_id : '') : val;
          const pathConf = activePathsDict[pathId] || {};
          let rUser = '';
          let rPass = '';
          if (pathConf.mode === 'custom') {
            rUser = pathConf.read_user || '';
            rPass = pathConf.read_pass || '';
          } else if (pathConf.mode !== 'open') {
            rUser = pathConf.read_user || activeSecurity?.read_user || '';
            rPass = pathConf.read_pass || activeSecurity?.read_pass || '';
          }

          const scheme = config.tls ? 'https' : 'http';
          const authPrefix = rUser ? `${encodeURIComponent(rUser)}:${encodeURIComponent(rPass)}@` : '';
          const port = config.port || activeHlsPort;
          const genUrl = `${scheme}://${authPrefix}${config.host || currentHost}:${port}/${pathId || 'stream1'}/index.m3u8`;

          update({
            path_id: pathId,
            read_user: rUser,
            read_pass: rPass,
            auth_user: rUser,
            auth_pass: rPass,
            path: genUrl,
          });
        };

        return (
          <div className="space-y-3">
            {/* Mode Switcher */}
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
                  service_target: undefined,
                  path_id: undefined,
                  provider_service_id: undefined,
                  peer_node_id: undefined,
                  peer_service_id: undefined,
                  mediamtx_target_type: undefined,
                })}
              >
                {t('sources.hlsManualDirect', 'Manual Direct HLS URL')}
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
                      port: config.port || '8888',
                      path_id: config.path_id || 'stream1',
                      path: `http://${config.host || '127.0.0.1'}:${config.port || '8888'}/${config.path_id || 'stream1'}/index.m3u8`,
                    });
                  }
                }}
              >
                <span>⚡</span>
                {t('sources.hlsMediaMtxHub', 'MediaMTX Hub Integration')}
              </button>
            </div>

            {isMediaMtxMode ? (
              <div className="p-3 bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-xl space-y-3">
                {/* Managed Service vs Manual External Server */}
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
                    <span>⚡</span> {t('sources.managedService', 'Managed Service (Local & Peers)')} {!hasManagedProviders ? `(${t('common.none', 'None')})` : ''}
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
                      host: config.host && config.host !== '127.0.0.1' ? config.host : '',
                      port: config.port || '8888',
                    })}
                  >
                    <span>🌐</span> {t('sources.externalServer', 'Manual External Server (Unfederated Host)')}
                  </button>
                </div>

                {!isExternal ? (
                  <div className="space-y-2.5">
                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.selectHubService', 'MediaMTX Service')}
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
                              handleSelectProvider(Number(val));
                            }
                          }}
                          options={buildInputProviderOptions(
                            mediamtxProviders,
                            remoteMtxServices,
                            t('sources.localServices', 'Local Hubs (This Node)'),
                            t('sources.remotePeers', 'Federated Remote Peers'),
                            p => `${p.name} (Port :${p.config?.hls_port || 8888})`
                          )}
                        />
                      </div>
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.streamPath', 'Stream Path')}
                        </label>
                        <SearchableSelect
                          accent="lime"
                          wrapLabels
                          maxDropdownWidth={420}
                          buttonClassName="p-1.5 font-mono"
                          value={configuredPaths.includes(config.path_id || '') ? (config.path_id || '') : '__custom__'}
                          onChange={val => handleSelectPath(val)}
                          options={[
                            ...configuredPaths.map(pName => ({
                              value: pName,
                              label: `/${pName}${activePathsDict[pName]?.mode === 'open' ? ' (LAN Open)' : ''}`,
                            })),
                            { value: '__custom__', label: t('sources.customPathOption', '+ Custom Path Slug...') },
                          ]}
                        />
                      </div>
                    </div>

                    {/* TLS / HTTPS toggle if supported by hub */}
                    {activeSsl && (
                      <div className="flex items-center justify-between p-2 bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg">
                        <div className="text-xs">
                          <span className="font-bold text-[var(--text-primary)] flex items-center gap-1.5">
                            🔒 {t('sources.enableHttpsHls', 'Encrypted HTTPS HLS Pull (TLS)')}
                          </span>
                          <span className="text-[10px] text-[var(--text-secondary)] block">
                            Port :{activeHlsPort}
                          </span>
                        </div>
                        <input
                          type="checkbox"
                          checked={Boolean(config.tls)}
                          onChange={e => {
                            const useTls = e.target.checked;
                            if (config.peer_node_id && config.peer_service_id) {
                              handleSelectRemotePeer(config.peer_node_id, config.peer_service_id, useTls);
                            } else if (selectedProvider) {
                              handleSelectProvider(selectedProvider.id, useTls);
                            }
                          }}
                          className="accent-brand-lime cursor-pointer w-4 h-4"
                        />
                      </div>
                    )}

                    {(!config.path_id || !configuredPaths.includes(config.path_id)) && (
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.customPathSlug', 'Custom Path Slug')}
                        </label>
                        <input
                          type="text"
                          placeholder="e.g. live1, channel_master"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                          value={config.path_id || ''}
                          onChange={e => {
                            const newPath = e.target.value.replace(/[^a-zA-Z0-9_\-\/]/g, '');
                            const scheme = config.tls ? 'https' : 'http';
                            const rUser = config.read_user || config.auth_user || '';
                            const rPass = config.read_pass || config.auth_pass || '';
                            const authPrefix = rUser ? `${encodeURIComponent(rUser)}:${encodeURIComponent(rPass)}@` : '';
                            update({
                              path_id: newPath,
                              path: `${scheme}://${authPrefix}${config.host || currentHost}:${config.port || activeHlsPort}/${newPath}/index.m3u8`,
                            });
                          }}
                        />
                      </div>
                    )}

                    {/* Generated URL & Auto-computed field */}
                    <div>
                      <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                        {t('sources.generatedHlsUrl', 'Generated Source HLS URL')}
                      </label>
                      <input
                        type="text"
                        readOnly
                        className="w-full bg-[var(--input-bg)] border border-brand-lime/40 rounded-lg p-1.5 text-xs font-mono text-brand-lime select-all cursor-pointer"
                        value={config.path || ''}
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
                            const port = config.port || '8888';
                            const path = config.path_id || 'stream1';
                            update({ host: h, path: `http://${h}:${port}/${path}/index.m3u8` });
                          }}
                        />
                      </div>
                      <div>
                        <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.port', 'Port')}
                        </label>
                        <input
                          type="text"
                          placeholder="8888"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                          value={config.port || '8888'}
                          onChange={e => {
                            const p = e.target.value;
                            update({ port: p, path: `http://${config.host || '127.0.0.1'}:${p}/${config.path_id || 'stream1'}/index.m3u8` });
                          }}
                        />
                      </div>
                    </div>
                    <div>
                      <label className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                        {t('sources.generatedHlsUrl', 'Generated Source HLS URL')}
                      </label>
                      <input
                        type="text"
                        readOnly
                        className="w-full bg-[var(--input-bg)] border border-brand-lime/40 rounded-lg p-1.5 text-xs font-mono text-brand-lime select-all"
                        value={config.path || ''}
                      />
                    </div>
                  </div>
                )}
              </div>
            ) : (
              /* Manual Standalone HLS Mode */
              <div className="space-y-1.5">
                <label htmlFor={`${idPrefix}-hls-path`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                  {t('sources.streamUrl', 'Stream URL')}<span className="text-red-500 ml-0.5">*</span>
                </label>
                <input
                  type="text"
                  id={`${idPrefix}-hls-path`}
                  name="path"
                  placeholder="HLS URL (http://server/live/index.m3u8)"
                  className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                  value={config.path || ''}
                  onChange={e => update({ path: e.target.value })}
                />
              </div>
            )}
          </div>
        );
      })()}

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

        // Resolve active paths dictionary and security (Local vs Peer)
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

          let rUser = '';
          let rPass = '';
          if (pathConf.mode === 'custom') {
            rUser = pathConf.read_user || '';
            rPass = pathConf.read_pass || '';
          } else if (pathConf.mode !== 'open') {
            rUser = pathConf.read_user || pCfg.security?.read_user || pCfg.read_user || '';
            rPass = pathConf.read_pass || pCfg.security?.read_pass || pCfg.read_pass || '';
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
            read_user: rUser,
            read_pass: rPass,
            auth_user: rUser,
            auth_pass: rPass,
            passphrase: undefined,
            pbkeylen: undefined,
            streamid: undefined,
            mode: 'caller',
            stream_action: 'request',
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
            host = new URL(peer.base_url).hostname;
          } catch {
            host = peer.base_url.replace(/https?:\/\//, '').split(':')[0];
          }

          const protos = svc.protocols || {};
          const srtPort = protos.srt?.port || 8890;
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

          let rUser = '';
          let rPass = '';
          if (pathConf.mode === 'custom') {
            rUser = pathConf.read_user || '';
            rPass = pathConf.read_pass || '';
          } else if (pathConf.mode !== 'open') {
            rUser = pathConf.read_user || protos.security?.read_user || '';
            rPass = pathConf.read_pass || protos.security?.read_pass || '';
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
            read_user: rUser,
            read_pass: rPass,
            auth_user: rUser,
            auth_pass: rPass,
            passphrase: undefined,
            pbkeylen: undefined,
            streamid: undefined,
            mode: 'caller',
            stream_action: 'request',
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
          let rUser = '';
          let rPass = '';
          if (pathConf.mode === 'custom') {
            rUser = pathConf.read_user || '';
            rPass = pathConf.read_pass || '';
          } else if (pathConf.mode !== 'open') {
            rUser = pathConf.read_user || activeSecurity?.read_user || '';
            rPass = pathConf.read_pass || activeSecurity?.read_pass || '';
          }

          update({
            path_id: val,
            read_user: rUser,
            read_pass: rPass,
            auth_user: rUser,
            auth_pass: rPass,
          });
        };

        const currentPathConf = activePathsDict[config.path_id || ''];
        const authHint = isMediaMtxMode && !isExternal ? (
          currentPathConf?.mode === 'custom'
            ? t('sources.srtAuthCustomHint', 'Credentials loaded from path-specific rules')
            : currentPathConf?.mode === 'open'
            ? t('sources.srtAuthOpenHint', 'Open path (no credentials required)')
            : (config.read_user || config.auth_user || activeSecurity?.read_user)
            ? t('sources.srtAuthInheritedHint', 'Credentials inherited from MediaMTX global security')
            : null
        ) : null;

        const effectiveReadUser = config.read_user ?? config.auth_user ?? '';
        const effectiveReadPass = config.read_pass ?? config.auth_pass ?? '';
        const streamIdPreview = isMediaMtxMode
          ? `#!::r=${config.path_id || '<path>'},m=request${effectiveReadUser ? `,u=${effectiveReadUser}` : ''}${effectiveReadPass ? `,p=••••••••` : ''}`
          : (config.streamid || '');

        return (
          <div className="space-y-3">
            {/* Connection Mode Switch */}
            <div className="flex bg-[var(--input-bg)] p-0.5 rounded-lg border border-[var(--glass-border)]">
              <button
                type="button"
                className={`flex-1 py-1.5 px-3 text-xs font-semibold rounded-md transition-colors ${
                  !isMediaMtxMode
                    ? 'bg-blue-600/30 text-[var(--text-primary)] border border-blue-500/40 shadow-sm'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
                onClick={() => update({
                  mediamtx_mode: false,
                  service_target: undefined,
                  stream_action: undefined,
                  path_id: undefined,
                  provider_service_id: undefined,
                  peer_node_id: undefined,
                  peer_service_id: undefined,
                  mediamtx_target_type: undefined,
                  read_user: undefined,
                  read_pass: undefined,
                  auth_user: undefined,
                  auth_pass: undefined,
                })}
              >
                {t('sources.srtManualDirect', 'Manual Direct SRT')}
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
                  } else if (remoteMtxServices.length > 0) {
                    handleSelectRemotePeer(remoteMtxServices[0].peer.id, remoteMtxServices[0].svc.id);
                  } else {
                    update({
                      mediamtx_mode: true,
                      mediamtx_target_type: 'external',
                      mode: 'caller',
                      stream_action: 'request',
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
                {t('sources.srtMediaMtxHub', 'MediaMTX Hub Integration')}
              </button>
            </div>

            {isMediaMtxMode ? (
              /* MediaMTX Hub Integration Mode */
              <div className="space-y-2.5 bg-brand-lime/5 border border-brand-lime/20 rounded-lg p-3">
                <div className="flex items-center justify-between">
                  <span className="text-[10px] uppercase font-bold text-brand-lime tracking-wider flex items-center gap-1">
                    <span>⚡</span> {t('sources.srtMediaMtxHub', 'MediaMTX Hub Integration')}
                  </span>
                  <span className="text-[10px] px-1.5 py-0.5 rounded bg-brand-lime/10 text-brand-lime font-mono">
                    caller → request ({config.host || '127.0.0.1'}:{config.port || '8890'})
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
                    <span>⚡</span> {t('sources.managedService', 'Managed Service (Local & Peers)')} {!hasManagedProviders ? `(${t('common.none', 'None')})` : ''}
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
                      stream_action: 'request',
                      host: config.host && config.host !== '127.0.0.1' ? config.host : '',
                      port: config.port || '8890',
                      path_id: config.path_id || 'stream1',
                      passphrase: undefined,
                      pbkeylen: undefined,
                      streamid: undefined,
                    })}
                  >
                    <span>🌐</span> {t('sources.externalServer', 'Manual External Server (Unfederated Host)')}
                  </button>
                </div>

                {!isExternal ? (
                  /* Managed Hub selector */
                  <div className="space-y-2">
                    <div>
                      <label htmlFor={`${idPrefix}-srt-hub`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                        {t('sources.srtSelectHub', 'Source MediaMTX Hub')}
                      </label>
                      <SearchableSelect
                        id={`${idPrefix}-srt-hub`}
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
                        options={buildInputProviderOptions(
                          mediamtxProviders,
                          remoteMtxServices,
                          t('sources.localServices', 'Local Hubs (This Node)'),
                          t('sources.remotePeers', 'Federated Remote Peers'),
                          p => `${p.name}${p.alias ? ` (${p.alias})` : ''} — ${p.status}`
                        )}
                      />
                    </div>

                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label htmlFor={`${idPrefix}-srt-path-select`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.srtTargetPath', 'Stream Path (Channel)')}
                        </label>
                        <SearchableSelect
                          id={`${idPrefix}-srt-path-select`}
                          accent="lime"
                          wrapLabels
                          maxDropdownWidth={420}
                          buttonClassName="p-1.5 font-mono"
                          value={isCustomPath ? '__custom__' : (config.path_id || '')}
                          onChange={val => handleSelectPath(val)}
                          options={[
                            ...configuredPaths.map(pKey => ({
                              value: pKey,
                              label: `/${pKey}${activePathsDict[pKey]?.mode ? ` (${activePathsDict[pKey].mode})` : ''}`,
                            })),
                            { value: '__custom__', label: t('sources.srtCustomPath', '✏️ Custom Path Slug...') },
                          ]}
                        />
                      </div>

                      <div>
                        <label htmlFor={`${idPrefix}-srt-latency-mtx`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.latencyMs', 'Latency (ms)')}
                        </label>
                        <input
                          type="number"
                          id={`${idPrefix}-srt-latency-mtx`}
                          min={20}
                          max={8000}
                          placeholder="250"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                          value={config.latency || 250}
                          onChange={e => update({ latency: Number(e.target.value) })}
                        />
                      </div>
                    </div>

                    {isCustomPath && (
                      <div>
                        <label htmlFor={`${idPrefix}-srt-path-custom`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.srtCustomPathSlug', 'Custom Path Slug')}
                        </label>
                        <input
                          type="text"
                          id={`${idPrefix}-srt-path-custom`}
                          placeholder={t('sources.srtCustomPathPlaceholder', 'e.g. live, studio_main, tx1')}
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

                    {/* Stream ID Preview */}
                    <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-2">
                      <span className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                        {t('sources.srtStreamIdPreview', 'Generated SRT Stream ID & URI')}
                      </span>
                      <p className="text-[11px] font-mono text-brand-lime break-all select-all">
                        srt://{config.host || '127.0.0.1'}:{config.port || '8890'}?mode=caller&latency={config.latency || 250}&streamid={streamIdPreview}
                      </p>
                    </div>
                  </div>
                ) : (
                  /* Remote Server fields */
                  <div className="space-y-2">
                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label htmlFor={`${idPrefix}-srt-remote-host`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.srtRemoteHost', 'Remote Host / IP')}<span className="text-red-500 ml-0.5">*</span>
                        </label>
                        <input
                          type="text"
                          id={`${idPrefix}-srt-remote-host`}
                          placeholder="e.g. ingest.streamingserver.com"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none focus:border-brand-lime font-mono"
                          value={config.host || ''}
                          onChange={e => update({ host: e.target.value })}
                        />
                      </div>
                      <div>
                        <label htmlFor={`${idPrefix}-srt-remote-port`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.srtRemotePort', 'SRT Port')}<span className="text-red-500 ml-0.5">*</span>
                        </label>
                        <input
                          type="text"
                          id={`${idPrefix}-srt-remote-port`}
                          placeholder="8890"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none focus:border-brand-lime font-mono"
                          value={config.port || '8890'}
                          onChange={e => update({ port: e.target.value })}
                        />
                      </div>
                    </div>

                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label htmlFor={`${idPrefix}-srt-remote-path`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.srtTargetPath', 'Stream Path (Channel)')}<span className="text-red-500 ml-0.5">*</span>
                        </label>
                        <input
                          type="text"
                          id={`${idPrefix}-srt-remote-path`}
                          placeholder="e.g. live/cam1, tx_main"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none focus:border-brand-lime font-mono"
                          value={config.path_id || ''}
                          onChange={e => update({ path_id: e.target.value })}
                        />
                      </div>
                      <div>
                        <label htmlFor={`${idPrefix}-srt-remote-latency`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.latencyMs', 'Latency (ms)')}
                        </label>
                        <input
                          type="number"
                          id={`${idPrefix}-srt-remote-latency`}
                          min={20}
                          max={8000}
                          placeholder="250"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                          value={config.latency || 250}
                          onChange={e => update({ latency: Number(e.target.value) })}
                        />
                      </div>
                    </div>

                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label htmlFor={`${idPrefix}-srt-remote-user`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.srtReadUser', 'Read Username (Optional)')}
                        </label>
                        <input
                          type="text"
                          id={`${idPrefix}-srt-remote-user`}
                          autoComplete="off"
                          placeholder="e.g. consumer"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                          value={config.read_user || config.auth_user || ''}
                          onChange={e => update({ read_user: e.target.value, auth_user: e.target.value })}
                        />
                      </div>
                      <div>
                        <label htmlFor={`${idPrefix}-srt-remote-pass`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                          {t('sources.srtReadPass', 'Read Password (Optional)')}
                        </label>
                        <input
                          type="password"
                          id={`${idPrefix}-srt-remote-pass`}
                          autoComplete="new-password"
                          data-lpignore="true"
                          data-1p-ignore="true"
                          placeholder="••••••••"
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-brand-lime"
                          value={config.read_pass || config.auth_pass || ''}
                          onChange={e => update({ read_pass: e.target.value, auth_pass: e.target.value })}
                        />
                      </div>
                    </div>

                    {/* Stream ID Preview */}
                    <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-2">
                      <span className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                        {t('sources.srtStreamIdPreview', 'Generated SRT Stream ID & URI')}
                      </span>
                      <p className="text-[11px] font-mono text-brand-lime break-all select-all">
                        srt://{config.host || 'remote.host'}:{config.port || '8890'}?mode=caller&latency={config.latency || 250}&streamid={streamIdPreview}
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
                    <label htmlFor={`${idPrefix}-srt-mode`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                      {t('sources.srtConnectionMode', 'SRT Connection Mode')}
                    </label>
                    <select
                      id={`${idPrefix}-srt-mode`}
                      name="mode"
                      className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none focus:border-blue-400"
                      value={config.mode || 'listener'}
                      onChange={e => {
                        const m = e.target.value;
                        update({ 
                          mode: m, 
                          host: m === 'listener' ? '0.0.0.0' : (config.host === '0.0.0.0' ? '127.0.0.1' : config.host) 
                        });
                      }}
                    >
                      <option value="listener">{t('sources.listenerMode')}</option>
                      <option value="caller">{t('sources.callerMode')}</option>
                      <option value="rendezvous">{t('sources.rendezvousMode')}</option>
                    </select>
                  </div>

                  <div>
                    <label htmlFor={`${idPrefix}-host`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                      {config.mode === 'listener' ? t('sources.bindInterfaceHost') : t('sources.remoteHostIp')}
                    </label>
                    <input
                      type="text"
                      id={`${idPrefix}-host`}
                      name="host"
                      autoComplete="off"
                      placeholder={config.mode === 'listener' ? "0.0.0.0 (all interfaces)" : "e.g. 52.210.205.135"}
                      className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none focus:border-blue-400"
                      value={config.host || ''}
                      onChange={e => update({ host: e.target.value })}
                    />
                  </div>

                  <div>
                    <label htmlFor={`${idPrefix}-port`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                      {t('sources.port')}
                    </label>
                    <input
                      type="text"
                      id={`${idPrefix}-port`}
                      name="port"
                      autoComplete="off"
                      placeholder="9000"
                      className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-blue-400"
                      value={config.port || ''}
                      onChange={e => update({ port: e.target.value })}
                    />
                  </div>

                  <div>
                    <label htmlFor={`${idPrefix}-latency`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                      {t('sources.latencyMs')}
                    </label>
                    <input
                      type="number"
                      id={`${idPrefix}-latency`}
                      name="latency"
                      placeholder="200"
                      min={20}
                      max={8000}
                      className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-blue-400"
                      value={config.latency || 200}
                      onChange={e => update({ latency: Number(e.target.value) })}
                    />
                  </div>

                  <div>
                    <label htmlFor={`${idPrefix}-streamid`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                      {t('sources.streamId')}
                    </label>
                    <input
                      type="text"
                      id={`${idPrefix}-streamid`}
                      name="streamid"
                      autoComplete="off"
                      placeholder="e.g. input_stream_1"
                      className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-blue-400"
                      value={config.streamid || ''}
                      onChange={e => update({ streamid: e.target.value })}
                    />
                  </div>

                  {/* Passphrase & Keylen */}
                  <div>
                    <label htmlFor={`${idPrefix}-passphrase`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                      {t('sources.srtPassphrase', 'Passphrase (Secret Key)')}
                    </label>
                    <input
                      type="password"
                      id={`${idPrefix}-passphrase`}
                      name="passphrase"
                      autoComplete="new-password"
                      data-lpignore="true"
                      data-1p-ignore="true"
                      placeholder={t('sources.srtPassphrasePlaceholder', 'Enter passphrase (optional)...')}
                      className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-blue-400"
                      value={config.passphrase || ''}
                      onChange={e => update({ passphrase: e.target.value })}
                    />
                  </div>

                  <div>
                    <label htmlFor={`${idPrefix}-pbkeylen`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-0.5">
                      {t('sources.srtPbkeylen', 'Key Length (pbkeylen)')}
                    </label>
                    <select
                      id={`${idPrefix}-pbkeylen`}
                      name="pbkeylen"
                      className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs text-[var(--text-primary)] outline-none font-mono focus:border-blue-400"
                      value={config.pbkeylen || ''}
                      onChange={e => update({ pbkeylen: e.target.value ? Number(e.target.value) : undefined })}
                    >
                      <option value="">{t('sources.srtPbkeylenDefault', 'Auto / Default')}</option>
                      <option value="16">16 bytes (AES-128)</option>
                      <option value="24">24 bytes (AES-192)</option>
                      <option value="32">32 bytes (AES-256)</option>
                    </select>
                  </div>
                </div>
                
                <div className="bg-blue-500/10 border border-blue-500/20 rounded-lg p-2 text-[10px] text-blue-300">
                  {config.mode === 'listener' ? (
                    <span>
                      <strong>Listener Mode:</strong> {t('sources.listenerDesc')} (Port: {config.port || '9000'})
                    </span>
                  ) : config.mode === 'caller' ? (
                    <span>
                      <strong>Caller Mode:</strong> {t('sources.callerDesc')} ({config.host || 'Host'}:{config.port || 'Port'})
                    </span>
                  ) : (
                    <span>
                      <strong>Rendezvous Mode:</strong> {t('sources.rendezvousDesc')}
                    </span>
                  )}
                </div>
              </div>
            )}
          </div>
        );
      })()}

      {config.type === 'ndi' && (
        <div className="space-y-1.5">
          {!avahiAvailable && (
            <div className="bg-brand-orange/10 border border-brand-orange/20 text-brand-orange text-xs p-2.5 rounded-lg leading-relaxed font-bold mb-2 flex flex-col gap-1">
              <div>{t('sources.ndiAvahiWarning')}</div>
              <div>{t('sources.ndiAvahiCommandHint')}</div>
            </div>
          )}
          <label htmlFor={`${idPrefix}-ndi-name`} className="text-[9px] text-text-secondary uppercase font-bold block mb-0.5">
            {t('sources.ndiSourceName')}
          </label>
          <div className="flex gap-1.5">
            {!manualNdiMode ? (
              <SearchableSelect
                id={`${idPrefix}-ndi-name`}
                accent="lime"
                wrapLabels
                maxDropdownWidth={440}
                buttonClassName="p-1.5"
                value={config.name || ''}
                onChange={val => {
                  if (val === '__manual__') {
                    setManualNdiMode(true);
                    update({ name: '' });
                  } else {
                    update({ name: val });
                  }
                }}
                options={[
                  { value: '', label: t('sources.selectNdiSource') },
                  ...displayedNdiSources.map(s => ({ value: s, label: s })),
                  { value: '__manual__', label: t('sources.manualInput') },
                ]}
              />
            ) : (
              <div className="flex w-full gap-1.5">
                <input
                  type="text"
                  id={`${idPrefix}-ndi-name`}
                  name="name"
                  placeholder="NDI Source Name (e.g. MY-PC (OBS))"
                  className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none"
                  value={config.name || ''}
                  onChange={e => update({ name: e.target.value })}
                />
                <button
                  type="button"
                  className="px-2.5 bg-white/10 hover:bg-white/20 rounded-lg text-xs transition-colors shrink-0"
                  onClick={() => {
                    setManualNdiMode(false);
                    update({ name: ndiSources[0] || '' });
                  }}
                >
                  {t('common.list')}
                </button>
              </div>
            )}
            <button
              type="button"
              disabled={scanningNdi}
              onClick={scanNdi}
              className="px-2.5 bg-brand-lime hover:bg-brand-lime/80 disabled:opacity-50 text-black font-black rounded-lg text-xs transition-colors shrink-0 cursor-pointer"
            >
              {scanningNdi ? t('common.scanning') : t('common.scan')}
            </button>
          </div>
          
          {/* NDI Scan Feedback and Helper Tips */}
          {scanningNdi && (
            <p className="text-[10px] text-brand-orange animate-pulse font-bold mt-1.5">
              {t('sources.scanningNdi')}
            </p>
          )}
          {!scanningNdi && scanResult && (
            <div className="space-y-1 mt-1.5">
              {scanResult.warning === 'fallback_ndi_build' && (
                <p className="text-[10px] font-bold text-amber-400">
                  {t(
                    'sources.ndiScanFallbackBuildWarning',
                    'Selected/default FFmpeg build lacks NDI support; scanned using "{{buildName}}". Remember to select an NDI-enabled FFmpeg build in this service.',
                    { buildName: scanResult.fallbackBuildName || 'NDI Build' }
                  )}
                </p>
              )}
              {scanResult.warning === 'no_ndi_build' && (
                <p className="text-[10px] font-bold text-red-400">
                  {t(
                    'sources.ndiNoBuildInstalled',
                    'No FFmpeg build compiled with NDI (libndi_newtek) support was found on this node.'
                  )}
                </p>
              )}
              <p className={`text-[10px] font-bold ${scanResult.success && scanResult.count > 0 ? 'text-brand-lime' : 'text-brand-orange'}`}>
                {scanResult.success 
                  ? (scanResult.count > 0 
                    ? t('sources.foundNdiSources', { count: scanResult.count })
                    : t('sources.noNdiSources'))
                  : t('sources.ndiScanError')}
              </p>
              {scanResult.success && scanResult.count > 0 && manualNdiMode && (
                <button
                  type="button"
                  onClick={() => setManualNdiMode(false)}
                  className="text-[9px] text-brand-lime underline hover:text-brand-lime/80 block font-bold cursor-pointer text-left"
                >
                  {t('sources.clickToSelectNdi')}
                </button>
              )}
            </div>
          )}
        </div>
      )}

      {config.type === 'udp' && (
        <div className="grid grid-cols-2 gap-2">
          <input
            type="text"
            id={`${idPrefix}-udp-host`}
            name="host"
            placeholder={t('sources.bindInterfaceHost')}
            className="bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none"
            value={config.host || ''} onChange={e => update({ host: e.target.value })}
          />
          <input
            type="text"
            id={`${idPrefix}-udp-port`}
            name="port"
            placeholder={t('sources.port')}
            className="bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none"
            value={config.port || ''} onChange={e => update({ port: e.target.value })}
          />
        </div>
      )}

      {config.type === 'rtp' && (
        <div className="grid grid-cols-2 gap-2">
          <input
            type="text"
            id={`${idPrefix}-rtp-host`}
            name="host"
            placeholder={t('sources.remoteHostIp')}
            className="bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none"
            value={config.host || ''} onChange={e => update({ host: e.target.value })}
          />
          <input
            type="text"
            id={`${idPrefix}-rtp-port`}
            name="port"
            placeholder={t('sources.port')}
            className="bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none"
            value={config.port || ''} onChange={e => update({ port: e.target.value })}
          />
        </div>
      )}

      {config.type === 'decklink' && (
        <div className="space-y-2">
          <div>
            <label htmlFor={`${idPrefix}-decklink-device`} className="text-[9px] text-text-secondary uppercase font-bold block mb-0.5">{t('sources.decklinkDevice')}</label>
            {loadingDevices ? (
              <div className="text-[10px] text-text-secondary animate-pulse">{t('sources.loadingDevices')}</div>
            ) : devices.length === 0 ? (
              <div className="space-y-1.5">
                <div className="text-[10px] text-amber-500 font-medium">{t('sources.noDecklinkDetected')}</div>
                <input
                  type="text"
                  id={`${idPrefix}-decklink-device`}
                  name="device"
                  placeholder="Device name (e.g. DeckLink Mini Recorder)"
                  className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none"
                  value={config.device || ''}
                  onChange={e => update({ device: e.target.value, device_label: undefined })}
                />
              </div>
            ) : (
              <div className="space-y-1.5">
                <div className="flex gap-1.5">
                  {!manualDeviceMode ? (
                    <SearchableSelect
                      id={`${idPrefix}-decklink-device`}
                      accent="lime"
                      wrapLabels
                      maxDropdownWidth={440}
                      buttonClassName="p-1.5"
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
                            'input',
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
                    <div className="flex flex-col w-full gap-1.5">
                      <div className="flex w-full gap-1.5">
                        <input
                          type="text"
                          id={`${idPrefix}-decklink-device`}
                          name="device"
                          placeholder="Device Name"
                          className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none"
                          value={config.device || ''}
                          onChange={e => update({ device: e.target.value, device_label: undefined })}
                        />
                        <button
                          type="button"
                          className="px-2.5 bg-white/10 hover:bg-white/20 rounded-lg text-xs transition-colors shrink-0"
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
                    </div>
                  )}
                </div>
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
              currentDirection="input"
              capability={selectedDecklinkCapability}
              sdkCompatibility={decklinkSdkCompat}
            />
          </div>

          <div>
            <label htmlFor={`${idPrefix}-decklink-video-input`} className="text-[9px] text-text-secondary uppercase font-bold block mb-0.5">{t('sources.videoConnector')}</label>
            <select
              id={`${idPrefix}-decklink-video-input`}
              name="video_input"
              className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none"
              value={config.video_input || ''}
              onChange={e => update({ video_input: e.target.value })}
            >
              <option value="">{t('sources.defaultUnspecified')}</option>
              <option value="sdi">SDI</option>
              <option value="hdmi">HDMI</option>
              <option value="optical_sdi">Optical SDI</option>
              <option value="component">Component</option>
              <option value="composite">Composite</option>
              <option value="s_video">S-Video</option>
            </select>
          </div>

          <div>
            <label htmlFor={`${idPrefix}-decklink-audio-input`} className="text-[9px] text-text-secondary uppercase font-bold block mb-0.5">{t('sources.audioConnector')}</label>
            <select
              id={`${idPrefix}-decklink-audio-input`}
              name="audio_input"
              className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none"
              value={config.audio_input || ''}
              onChange={e => update({ audio_input: e.target.value })}
            >
              <option value="">{t('sources.defaultUnspecified')}</option>
              <option value="embedded">Embedded (SDI/HDMI)</option>
              <option value="aes_ebu">AES/EBU (Digital)</option>
              <option value="analog">Analog (XLR/RCA)</option>
            </select>
          </div>

          <div>
            <label htmlFor={`${idPrefix}-decklink-format-code`} className="text-[9px] text-text-secondary uppercase font-bold block mb-0.5">{t('sources.inputFormat')}</label>
            {manualDeviceMode ? (
              <input
                type="text"
                id={`${idPrefix}-decklink-format-code`}
                name="format_code"
                placeholder="Format code (e.g. hp50)"
                className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none font-mono"
                value={config.format_code || ''}
                onChange={e => update({ format_code: e.target.value })}
              />
            ) : loadingFormats ? (
              <div className="text-[10px] text-text-secondary animate-pulse">{t('sources.loadingFormats')}</div>
            ) : formats.length === 0 ? (
              <input
                type="text"
                id={`${idPrefix}-decklink-format-code`}
                name="format_code"
                placeholder="Format code (e.g. hp50)"
                className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none font-mono"
                value={config.format_code || ''}
                onChange={e => update({ format_code: e.target.value })}
              />
            ) : (
              <SearchableSelect
                id={`${idPrefix}-decklink-format-code`}
                accent="lime"
                wrapLabels
                maxDropdownWidth={440}
                buttonClassName="p-1.5 font-mono"
                value={config.format_code || ''}
                onChange={val => update({ format_code: val })}
                options={orderDecklinkFormatOptions(formats, broadcastStandard, t('sources.defaultAutoSdk'))}
              />
            )}
          </div>
        </div>
      )}

      {config.type === 'alsa' && (
        <div className="space-y-2">
          {/* Header with Title, Mode Segmented Selector, and Refresh Button */}
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-1.5 mb-0.5">
            <label htmlFor={`${idPrefix}-alsa-card`} className="text-[9px] text-text-secondary uppercase font-bold">
              {t('sources.alsaDevice')}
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
                          'input',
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
                  🎛️ {t('sources.modeDetected', 'Detected Devices')}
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
                  ✏️ {t('sources.modeManual', 'Manual Input')}
                </button>
              </div>

              {/* Refresh Button: Shown only in detected mode */}
              {!manualAlsaMode && (
                <button
                  type="button"
                  title={t('sources.alsaRefresh')}
                  onClick={() => fetchAlsa(true)}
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
                id={`${idPrefix}-alsa-device`}
                name="device"
                placeholder="hw:0,0 or default"
                className="w-full bg-input-bg border border-glass-border rounded-lg p-2 text-xs text-text-primary outline-none focus:border-purple-400 font-mono transition-all"
                value={config.device || ''}
                onChange={e => update({ device: e.target.value, device_label: undefined })}
              />
              <span className="text-[10px] text-text-secondary block">
                {t('sources.alsaDeviceManualHelp', 'Specify custom ALSA device string (e.g. hw:0,0, hw:2,0,1, plughw:1,0 or default).')}
              </span>
            </div>
          ) : alsaCards.length === 0 && alsaDevices.length === 0 ? (
            /* EMPTY HARDWARE DETECTED STATE */
            <div className="space-y-1.5 p-2 rounded-lg bg-amber-500/10 border border-amber-500/20">
              <div className="text-[10px] text-amber-500 font-medium">{t('sources.noAlsaDetected')}</div>
              <input
                type="text"
                id={`${idPrefix}-alsa-device`}
                name="device"
                placeholder="ALSA Device ID (e.g. hw:0,0)"
                className="w-full bg-input-bg border border-glass-border rounded-lg p-1.5 text-xs text-text-primary outline-none font-mono"
                value={config.device || ''}
                onChange={e => update({ device: e.target.value, device_label: undefined })}
              />
            </div>
          ) : (
            /* ASSISTED VISUAL MODE: Card Selector + Subdevice Selector */
            <div className="space-y-2">
              {/* Level 1: Sound Card / Host Hardware Selector */}
              <div>
                <label htmlFor={`${idPrefix}-alsa-card`} className="text-[9px] text-text-secondary uppercase font-semibold block mb-0.5">
                  {t('sources.alsaSoundCard')}
                </label>
                <SearchableSelect
                  id={`${idPrefix}-alsa-card`}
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
                        'input',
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
                    { value: '__default__', label: `🌟 ${t('sources.defaultDevice', 'System Default (default)')}` },
                    { value: '', label: t('sources.alsaSelectCard') },
                    ...alsaCards.map(c => {
                      const summary = summarizeAlsaCardAvailability(c, physicalBindings, 'input', currentProcessId, isTask);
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

              {/* Level 2: Subdevice / Channel / Plug Selector (Shown only when physical card is selected) */}
              {selectedCardId !== '__default__' && (
                <div>
                  <label htmlFor={`${idPrefix}-alsa-subdevice`} className="text-[9px] text-text-secondary uppercase font-semibold block mb-0.5">
                    {t('sources.alsaSubdevice')}
                  </label>
                  {(() => {
                    const currentCard = alsaCards.find(c => String(c.card_id) === String(selectedCardId));
                    const subdevices = currentCard ? (currentCard.devices || []) : alsaDevices;
                    const resolvedValue = selectedAlsaCapability?.device || config.device || '';

                    return (
                      <SearchableSelect
                        id={`${idPrefix}-alsa-subdevice`}
                        accent="lime"
                        wrapLabels
                        maxDropdownWidth={560}
                        disabled={subdevices.length === 0}
                        value={resolvedValue}
                        onChange={val => {
                          const matched = subdevices.find((d: any) => d.device === val);
                          update({ device: val, device_label: matched?.name || undefined });
                        }}
                        options={[
                          { value: '', label: t('sources.alsaSelectSubdevice') },
                          ...subdevices.map((d: any) => {
                            const ev = evaluatePhysicalDeviceUsage(
                              physicalBindings,
                              'alsa',
                              d.device,
                              'input',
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
                </div>
              )}
            </div>
          )}

          {!loadingAlsaDevices && config.device && String(config.device).trim() !== 'default' && (
            <PhysicalDeviceUsageBanner
              evaluation={selectedAlsaEvaluation}
              deviceLabel={selectedAlsaLabel}
              currentDirection="input"
              deviceKind="alsa"
            />
          )}
        </div>
      )}

      {config.type === 'pipewire' && (() => {
        const targetHubId = Number(config.provider_service_id || config.pipewire_service_id);
        const selectedHub = pipewireHubs.find(h => Number(h.id) === targetHubId) || pipewireHubs[0];
        const virtualSinks: any[] = getHubSinkList(selectedHub, 'virtual_sinks');
        const remoteSinks: any[] = getHubSinkList(selectedHub, 'remote_sinks');
        const currentSinkId = config.sink_id || (config.device ? config.device.replace(/\.monitor$/, '') : 'mix_bus');

        return (
          <div className="space-y-3 p-3 bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-xl">
            {/* Header */}
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <span className="text-sm">🌐</span>
                <span className="text-xs font-bold text-brand-lime uppercase tracking-wider">
                  {t('sources.pipewire.title', 'PipeWire Audio Hub Ingest')}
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

            {loadingPipewireHubs ? (
              <div className="text-xs text-[var(--text-secondary)] py-2 flex items-center gap-2">
                <span className="animate-spin text-brand-lime">↻</span>
                <span>{t('sources.pipewire.loadingHubs', 'Loading PipeWire Hub services...')}</span>
              </div>
            ) : pipewireHubs.length === 0 ? (
              <div className="p-3 rounded-lg bg-amber-500/10 border border-amber-500/30 text-amber-300 text-xs flex items-start gap-2">
                <span>⚠️</span>
                <div>
                  <p className="font-semibold">{t('sources.pipewire.noHubsTitle', 'No PipeWire Audio Hubs Found')}</p>
                  <p className="text-[11px] text-amber-200/80 mt-0.5">
                    {t('sources.pipewire.noHubs', 'Create and start a PipeWire Audio Hub service first in the Services tab.')}
                  </p>
                </div>
              </div>
            ) : (
              <div className="space-y-2.5">
                {/* Selector 1: Hub Service */}
                <div>
                  <label htmlFor={`${idPrefix}-pw-provider`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-1">
                    {t('sources.pipewire.hubService', 'PipeWire Audio Hub Service')}
                  </label>
                  <SearchableSelect
                    id={`${idPrefix}-pw-provider`}
                    accent="lime"
                    wrapLabels
                    maxDropdownWidth={420}
                    value={String(selectedHub?.id || config.provider_service_id || '')}
                    onChange={val => {
                      if (!val) return;
                      const nextHubId = Number(val);
                      const nextHub = pipewireHubs.find(h => Number(h.id) === nextHubId);
                      const nextSinks = getHubSinkList(nextHub, 'virtual_sinks');
                      const nextRemoteSinks = getHubSinkList(nextHub, 'remote_sinks');
                      const defaultSink = nextSinks[0]?.id || nextRemoteSinks[0]?.id || 'mix_bus';
                      update({
                        provider_service_id: nextHubId,
                        sink_id: defaultSink,
                        device: `${defaultSink}.monitor`,
                      });
                    }}
                    options={[
                      { value: '', label: t('sources.pipewire.selectHub', 'Select PipeWire Hub...') },
                      ...pipewireHubs.map(h => ({
                        value: String(h.id),
                        label: `${h.name} (${h.status === 'running' ? t('common.active', 'Active') : t('common.inactive', 'Inactive')})`,
                      })),
                    ]}
                  />
                </div>

                {/* Selector 2: Target Virtual Audio Bus Monitor */}
                <div>
                  <label htmlFor={`${idPrefix}-pw-sink`} className="text-[9px] text-[var(--text-secondary)] uppercase font-bold block mb-1">
                    {t('sources.pipewire.sinkMonitor', 'Audio Bus / Sink Monitor Target')}
                  </label>
                  <SearchableSelect
                    id={`${idPrefix}-pw-sink`}
                    accent="lime"
                    wrapLabels
                    maxDropdownWidth={480}
                    value={currentSinkId}
                    onChange={selectedSink => {
                      update({
                        sink_id: selectedSink,
                        device: `${selectedSink}.monitor`,
                      });
                    }}
                    options={[
                      { value: 'default', label: `🌟 ${t('sources.pipewire.defaultMonitor', 'System Default (default.monitor)')}` },
                      ...virtualSinks.map((s: any) => ({
                        value: s.id,
                        label: `🎛️ ${s.name || s.id} (${s.channels || 2}ch) [${s.id}.monitor]${s.aes67_enabled ? ' [AES67 Tx]' : ''}`,
                        group: t('sources.pipewire.localSinksGroup', 'Local Virtual Buses (Tx)'),
                      })),
                      ...remoteSinks.map((rs: any) => ({
                        value: rs.id,
                        label: `📡 ${rs.name || rs.id} (${rs.channels || 2}ch) [${rs.id}.monitor] [${rs.multicast_ip}:${rs.rtp_port}]`,
                        group: t('sources.pipewire.remoteSinksGroup', 'Remote AoIP Sinks (Rx)'),
                      })),
                    ]}
                  />
                  <p className="text-[10px] text-[var(--text-secondary)] mt-1">
                    {t('sources.pipewire.sinkHelp', 'FFmpeg captures uncompressed audio directly from this PipeWire virtual bus monitor (.monitor).')}
                  </p>
                </div>
              </div>
            )}
          </div>
        );
      })()}

      {config.type === 'v4l2' && (
        <div className="space-y-2">
          <div>
            <label htmlFor={`${idPrefix}-v4l2-device`} className="text-[9px] text-text-secondary uppercase font-bold block mb-0.5">{t('sources.v4l2Device')}</label>
            {loadingV4l2Devices ? (
              <div className="text-[10px] text-text-secondary animate-pulse">{t('sources.loadingV4l2')}</div>
            ) : v4l2Devices.length === 0 ? (
              <div className="space-y-1.5">
                <div className="text-[10px] text-amber-500 font-medium">{t('sources.noV4l2Detected')}</div>
                <input
                  type="text"
                  id={`${idPrefix}-v4l2-device`}
                  name="device"
                  placeholder="Device Path (e.g. /dev/video0)"
                  className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none"
                  value={config.device || ''}
                  onChange={e => update({ device: e.target.value, device_label: undefined })}
                />
              </div>
            ) : (
              <div className="space-y-1.5">
                <div className="flex gap-1.5">
                  {!manualV4l2Mode ? (
                    <SearchableSelect
                      id={`${idPrefix}-v4l2-device`}
                      accent="lime"
                      wrapLabels
                      maxDropdownWidth={440}
                      buttonClassName="p-1.5"
                      value={config.device || ''}
                      onChange={val => {
                        if (val === '__manual__') {
                          setManualV4l2Mode(true);
                          update({ device: '', device_label: undefined });
                        } else {
                          const matched = v4l2Devices.find(d => d.device === val);
                          update({ device: val, device_label: matched?.name || undefined });
                        }
                      }}
                      options={[
                        { value: '', label: t('sources.selectV4l2') },
                        ...v4l2Devices.map(d => {
                          const evalRes = evaluatePhysicalDeviceUsage(
                            physicalBindings,
                            'v4l2',
                            d.device,
                            'input',
                            currentProcessId,
                            isTask
                          );
                          return {
                            value: d.device,
                            label: `${d.name} (${d.device})${formatPhysicalDeviceOptionSuffix(evalRes, t)}`,
                          };
                        }),
                        { value: '__manual__', label: t('sources.manualInput') },
                      ]}
                    />
                  ) : (
                    <div className="flex flex-col w-full gap-1.5">
                      <div className="flex w-full gap-1.5">
                        <input
                          type="text"
                          placeholder="Device Path (e.g. /dev/video0)"
                          className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none"
                          value={config.device || ''}
                          onChange={e => update({ device: e.target.value, device_label: undefined })}
                        />
                        <button
                          type="button"
                          className="px-2.5 bg-white/10 hover:bg-white/20 rounded-lg text-xs transition-colors shrink-0"
                          onClick={() => {
                            setManualV4l2Mode(false);
                            const firstV4l2 = v4l2Devices[0];
                            update({ device: firstV4l2?.device || '', device_label: firstV4l2?.name || undefined });
                          }}
                        >
                          {t('common.list')}
                        </button>
                      </div>
                    </div>
                  )}
                </div>
                <PhysicalDeviceUsageBanner
                  evaluation={selectedV4l2Evaluation}
                  deviceLabel={config.device || ''}
                  currentDirection="input"
                />
              </div>
            )}
          </div>

          {!manualV4l2Mode && config.device && (
            <div>
              <label htmlFor={`${idPrefix}-v4l2-format`} className="text-[9px] text-text-secondary uppercase font-bold block mb-0.5">{t('sources.formatResolution')}</label>
              {loadingV4l2Formats ? (
                <div className="text-[10px] text-text-secondary animate-pulse">{t('sources.loadingFormats')}</div>
              ) : v4l2Formats.length === 0 ? (
                <div className="text-[10px] text-text-secondary italic">No formats detected.</div>
              ) : (
                <SearchableSelect
                  id={`${idPrefix}-v4l2-format`}
                  accent="lime"
                  wrapLabels
                  maxDropdownWidth={420}
                  buttonClassName="p-1.5 font-mono"
                  value={config.pixel_format && config.size ? `${config.pixel_format}|${config.size}` : ''}
                  onChange={val => {
                    if (!val) {
                      update({ pixel_format: undefined, size: undefined });
                    } else {
                      const [fmt, sz] = val.split('|');
                      update({ pixel_format: fmt, size: sz });
                    }
                  }}
                  options={[
                    { value: '', label: t('sources.defaultAutoSdk') },
                    ...v4l2Formats.flatMap(f =>
                      f.resolutions.map((r: string) => ({
                        value: `${f.pixel_format}|${r}`,
                        label: `${f.pixel_format} @ ${r}`,
                        group: `${f.type}: ${f.description || f.pixel_format}`,
                      }))
                    ),
                  ]}
                />
              )}
            </div>
          )}

          {(() => {
            const selDev = v4l2Devices.find(d => d.device === config.device);
            if (selDev && selDev.is_magewell && selDev.alsa_device && onSyncAlsaAudio) {
              return (
                <div className="border border-lime-500/20 bg-lime-500/5 p-2 rounded-lg flex flex-col sm:flex-row items-start sm:items-center justify-between gap-1.5 animate-in fade-in duration-300">
                  <div className="space-y-0.5">
                    <div className="flex items-center gap-1">
                      <span className="text-[9px] bg-lime-500/20 text-lime-400 px-1 py-0.5 rounded-full font-bold uppercase tracking-wider">
                        Magewell Link
                      </span>
                      <span className="text-[11px] font-semibold text-white">{t('sources.magewellEmbeddedAudio')}</span>
                    </div>
                    <p className="text-[10px] text-text-secondary">
                      {t('sources.magewellAssociatedAlsa')} <span className="font-mono text-lime-400">{selDev.alsa_device}</span>.
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => onSyncAlsaAudio(selDev.alsa_device)}
                    className="text-[10px] bg-lime-500 hover:bg-lime-600 text-black font-bold px-2 py-1 rounded-lg transition-colors whitespace-nowrap self-end sm:self-center"
                  >
                    {t('sources.syncAudio')}
                  </button>
                </div>
              );
            }
            return null;
          })()}
        </div>
      )}

      {config.type === 'lavfi_video' && (
        <div className="space-y-2">
          <select
            id={`${idPrefix}-lavfi-video-pattern`}
            name="pattern"
            className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none"
            value={config.pattern || 'testsrc'}
            onChange={e => update({ pattern: e.target.value })}
          >
            <option value="testsrc">Color Bars (testsrc)</option>
            <option value="smptebars">SMPTE Bars (smptebars)</option>
            <option value="color=c=black">Black Screen</option>
            <option value="color=c=white">White Screen</option>
          </select>
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label htmlFor={`${idPrefix}-lavfi-video-size`} className="text-[9px] text-text-secondary uppercase font-bold block mb-0.5">{t('sources.resolution')}</label>
              <select
                id={`${idPrefix}-lavfi-video-size`}
                name="size"
                className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none"
                value={config.size || '1920x1080'}
                onChange={e => update({ size: e.target.value })}
              >
                <option value="1920x1080">1920x1080 (1080p)</option>
                <option value="1280x720">1280x720 (720p)</option>
                <option value="720x576">720x576 (PAL)</option>
                <option value="720x480">720x480 (NTSC)</option>
                <option value="640x360">640x360</option>
              </select>
            </div>
            <div>
              <label htmlFor={`${idPrefix}-lavfi-video-rate`} className="text-[9px] text-text-secondary uppercase font-bold block mb-0.5">{t('sources.framerate')}</label>
              <select
                id={`${idPrefix}-lavfi-video-rate`}
                name="rate"
                className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none font-mono"
                value={config.rate || '25'}
                onChange={e => update({ rate: e.target.value })}
              >
                <option value="60">60 fps</option>
                <option value="59.94">59.94 fps</option>
                <option value="50">50 fps</option>
                <option value="30">30 fps</option>
                <option value="29.97">29.97 fps</option>
                <option value="25">25 fps</option>
                <option value="24">24 fps</option>
              </select>
            </div>
          </div>
        </div>
      )}

      {config.type === 'lavfi_audio' && (
        <div className="space-y-2">
          <select
            id={`${idPrefix}-lavfi-audio-pattern`}
            name="pattern"
            className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none"
            value={config.pattern || 'sine'}
            onChange={e => update({ pattern: e.target.value })}
          >
            <option value="sine">Sine Tone (sine)</option>
            <option value="anoisesrc=c=pink">Pink Noise</option>
            <option value="anoisesrc=c=white">White Noise</option>
            <option value="anullsrc">Silence</option>
          </select>
          {(config.pattern === 'sine' || !config.pattern) && (
            <div>
              <label htmlFor={`${idPrefix}-lavfi-audio-frequency`} className="text-[9px] text-text-secondary uppercase font-bold block mb-0.5">{t('sources.frequencyHz')}</label>
              <input
                type="number"
                id={`${idPrefix}-lavfi-audio-frequency`}
                name="frequency"
                placeholder="1000"
                min={20}
                max={20000}
                className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none font-mono"
                value={config.frequency || 1000}
                onChange={e => update({ frequency: Number(e.target.value) })}
              />
            </div>
          )}
        </div>
      )}

      {['file', 'srt', 'udp', 'rtp', 'rtmp', 'hls'].includes(config.type) && (
        <div className="space-y-1.5 pt-2 border-t border-white/5 animate-in fade-in duration-300">
          <div className="flex items-center gap-1.5">
            <span className="w-1.5 h-1.5 rounded-full bg-brand-lime" />
            <label htmlFor={`${idPrefix}-hwaccel`} className="text-brand-lime font-bold text-[10px] uppercase tracking-wider cursor-pointer">{t('sources.hardwareDecoding')}</label>
            <span className="text-[9px] text-white/20 italic ml-auto">-hwaccel</span>
          </div>

          <select
            id={`${idPrefix}-hwaccel`}
            name="hwaccel"
            className="w-full bg-white/5 border border-white/10 rounded-lg p-2 text-xs outline-none transition-all focus:border-brand-lime"
            value={config.hwaccel || 'none'}
            onChange={e => {
              const val = e.target.value;
              update({ 
                hwaccel: val,
                hwaccel_output_format: val !== 'none' ? 'system' : '',
                frames_destination: 'cpu'
              });
            }}
          >
            <option value="none">{t('sources.noneSoftware')}</option>
            {(!systemCapabilities || systemCapabilities.nvenc?.available) && (
              <option value="cuda">{t('sources.nvidiaGpuCuda')}</option>
            )}
            {(!systemCapabilities || systemCapabilities.vaapi?.available) && (
              <>
                <option value="vaapi">{t('sources.intelAmdVaapi')}</option>
                <option value="qsv">{t('sources.intelQsv')}</option>
              </>
            )}
            <option value="auto">{t('sources.autoDetect')}</option>
          </select>
          <span className="text-[9px] text-text-secondary block px-1">
            {t('sources.hardwareDecodingDesc')}
          </span>

          {config.hwaccel && config.hwaccel !== 'none' && (
            <div className="mt-1.5 animate-in fade-in duration-200">
              <label htmlFor={`${idPrefix}-hwaccel-output-format`} className="text-[9px] text-text-secondary uppercase font-bold block mb-0.5">
                {t('sources.decodedFramesDest')}
              </label>
              <select
                id={`${idPrefix}-hwaccel-output-format`}
                name="hwaccel_output_format"
                className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none"
                value={config.hwaccel_output_format || 'system'}
                onChange={e => {
                  const val = e.target.value;
                  update({ 
                    hwaccel_output_format: val,
                    frames_destination: val === 'system' ? 'cpu' : 'vram'
                  });
                }}
              >
                <option value="system">{t('sources.systemMemoryCpu')}</option>
                <option value={config.hwaccel}>{t('sources.gpuMemoryVram')}</option>
              </select>
              <span className="text-[9px] text-text-secondary block mt-1 px-1">
                {config.hwaccel_output_format === 'system'
                  ? t('sources.systemMemoryDesc')
                  : t('sources.gpuMemoryDesc')
                }
              </span>
            </div>
          )}
        </div>
      )}
    </div>
  );
};

export default React.memo(InputSourcePanel);
