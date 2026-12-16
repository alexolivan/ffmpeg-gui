import React, { useState, useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { RefreshIcon, ShieldIcon } from '../Icons';
import { AliasField } from '../common/AliasField';
import { SearchableSelect } from '../common/SearchableSelect';
import {
  type BroadcastStandard,
  getDefaultFramerateForStandard,
  getDesktopFramerateOptions,
} from '../../utils/broadcastStandard';
import { ServiceHaSection } from './ServiceHaSection';

interface DesktopConfigFormProps {
  initialConfig?: any;
  onCancel: () => void;
  onSubmit: (config: any) => Promise<void> | void;
  API?: string;
  broadcastStandard?: BroadcastStandard;
}

const getHubVirtualSinks = (hub: any): any[] => {
  if (!hub?.config) return [];
  if (Array.isArray(hub.config.virtual_sinks)) return hub.config.virtual_sinks;
  if (Array.isArray(hub.config.pipewire_config?.virtual_sinks)) return hub.config.pipewire_config.virtual_sinks;
  return [];
};

export const DesktopConfigForm: React.FC<DesktopConfigFormProps> = ({
  initialConfig,
  onCancel,
  onSubmit,
  API = '',
  broadcastStandard = '50hz',
}) => {
  const { t } = useTranslation();

  const deskCfg = initialConfig?.config?.desktop_config || initialConfig?.desktop_config || {};

  const [name, setName] = useState(initialConfig?.name || 'Virtual Desktop');
  const [alias, setAlias] = useState(initialConfig?.alias || '');

  // Desktop display parameters
  const [displayNum, setDisplayNum] = useState<number>(deskCfg.display_num ?? 99);
  const [vncPort, setVncPort] = useState<number>(deskCfg.vnc_port ?? 5999);
  const [resolution, setResolution] = useState<string>(deskCfg.resolution || '1920x1080');
  const [framerate, setFramerate] = useState<number>(
    deskCfg.framerate ?? getDefaultFramerateForStandard(broadcastStandard)
  );
  const [colorDepth, setColorDepth] = useState<number>(deskCfg.color_depth || 24);

  // Auto-allocate ports
  const [isAllocating, setIsAllocating] = useState(false);

  // ALSA Loopback audio subdevice & detection
  const [alsaSubdevice, setAlsaSubdevice] = useState<number | ''>(
    deskCfg.alsa_subdevice !== undefined && deskCfg.alsa_subdevice !== null ? deskCfg.alsa_subdevice : ''
  );
  const [occupiedSubdevices, setOccupiedSubdevices] = useState<Record<number, string>>({});
  const [nextAvailableSubdevice, setNextAvailableSubdevice] = useState<number>(0);
  const [hasLoopback, setHasLoopback] = useState<boolean | null>(null);

  // Audio subsystem configuration
  const [audioBackend, setAudioBackend] = useState<'alsa_loopback' | 'pipewire_hub'>(
    deskCfg.audio_backend || 'alsa_loopback'
  );
  const [pipewireServiceId, setPipewireServiceId] = useState<number | ''>(
    deskCfg.pipewire_service_id ? Number(deskCfg.pipewire_service_id) : ''
  );
  const [pipewireSinkId, setPipewireSinkId] = useState<string>(
    deskCfg.pipewire_sink_id || ''
  );
  const [availablePipewireHubs, setAvailablePipewireHubs] = useState<any[]>([]);
  const [isLoadingHubs, setIsLoadingHubs] = useState<boolean>(false);

  // Auto-start & Lifecycle
  const [autoStart, setAutoStart] = useState<boolean>(
    initialConfig?.auto_start ?? initialConfig?.config?.auto_start ?? false
  );
  const [startupOrder, setStartupOrder] = useState<number>(
    initialConfig?.startup_order ?? initialConfig?.config?.startup_order ?? 1
  );
  const [startupDelay, setStartupDelay] = useState<number>(
    initialConfig?.startup_delay ?? initialConfig?.config?.startup_delay ?? 0
  );

  // Watchdog
  const [watchdogEnabled, setWatchdogEnabled] = useState<boolean>(
    initialConfig?.watchdog_enabled ?? initialConfig?.config?.watchdog_enabled ?? true
  );
  const [watchdogRetries, setWatchdogRetries] = useState<number>(
    initialConfig?.watchdog_retries ?? initialConfig?.config?.watchdog_retries ?? 5
  );

  // High Availability (HA-1)
  const [haEnabled, setHaEnabled] = useState<boolean>(Boolean(initialConfig?.ha_enabled));
  const [haTriggerKey, setHaTriggerKey] = useState<string>(initialConfig?.ha_trigger_key || '');
  const [haPolicy, setHaPolicy] = useState<'master_only' | 'always_on'>(
    initialConfig?.ha_policy === 'always_on' ? 'always_on' : 'master_only'
  );
  const [haCriticalForHealth, setHaCriticalForHealth] = useState<boolean>(
    Boolean(initialConfig?.ha_critical_for_health)
  );

  const [isSubmitting, setIsSubmitting] = useState(false);

  // Fetch clean candidate ports & ALSA loopback subdevices
  useEffect(() => {
    setIsAllocating(true);
    const excludeId = initialConfig?.id ? `?exclude_service_id=${initialConfig.id}` : '';
    fetch(`${API}/api/services/desktop/next-available-ports${excludeId}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (data) {
          if (!initialConfig?.id) {
            if (data.display_num !== undefined) setDisplayNum(data.display_num);
            if (data.vnc_port !== undefined) setVncPort(data.vnc_port);
            if (data.next_available_subdevice !== undefined && (alsaSubdevice === '' || alsaSubdevice === undefined)) {
              setAlsaSubdevice(data.next_available_subdevice);
            }
          }
          if (data.occupied_subdevices) setOccupiedSubdevices(data.occupied_subdevices);
          if (data.next_available_subdevice !== undefined) setNextAvailableSubdevice(data.next_available_subdevice);
        }
      })
      .catch(() => {})
      .finally(() => setIsAllocating(false));
  }, [API, initialConfig?.id]);

  // Check ALSA Loopback card availability
  useEffect(() => {
    fetch(`${API}/api/settings/alsa/cards`)
      .then((r) => (r.ok ? r.json() : []))
      .then((cards: any[]) => {
        const found = Array.isArray(cards) && cards.some(
          (c) =>
            (c.card_id && String(c.card_id).toLowerCase().includes('loopback')) ||
            (c.name && String(c.name).toLowerCase().includes('loopback')) ||
            (c.driver && String(c.driver).toLowerCase().includes('loopback'))
        );
        setHasLoopback(found);
      })
      .catch(() => setHasLoopback(null));
  }, [API]);

  // Fetch available PipeWire Hub services
  useEffect(() => {
    let isMounted = true;
    const controller = new AbortController();
    setIsLoadingHubs(true);
    fetch(`${API}/processes`, { signal: controller.signal })
      .then((r) => (r.ok ? r.json() : []))
      .then((procs: any[]) => {
        if (!isMounted) return;
        const hubs = Array.isArray(procs) ? procs.filter((p) => p.service_type === 'pipewire_hub') : [];
        setAvailablePipewireHubs(hubs);
        if (hubs.length > 0) {
          const initialHubId = deskCfg.pipewire_service_id ? Number(deskCfg.pipewire_service_id) : '';
          const matchingHub = initialHubId ? hubs.find((h) => h.id === initialHubId) : null;
          if (matchingHub) {
            const sinks = getHubVirtualSinks(matchingHub);
            const initialSinkId = deskCfg.pipewire_sink_id || '';
            if (initialSinkId && sinks.some((s: any) => s.id === initialSinkId)) {
              setPipewireSinkId(initialSinkId);
            } else {
              setPipewireSinkId(sinks[0]?.id || '');
            }
          } else {
            setPipewireServiceId(hubs[0].id);
            setPipewireSinkId(getHubVirtualSinks(hubs[0])[0]?.id || '');
          }
        }
      })
      .catch((err) => {
        if (err?.name !== 'AbortError') {
          console.error('Error fetching PipeWire hubs:', err);
        }
      })
      .finally(() => {
        if (isMounted) {
          setIsLoadingHubs(false);
        }
      });

    return () => {
      isMounted = false;
      controller.abort();
    };
  }, [API, deskCfg.pipewire_service_id, deskCfg.pipewire_sink_id]);

  const handlePipewireHubChange = (newHubId: number | '') => {
    setPipewireServiceId(newHubId);
    if (!newHubId) {
      setPipewireSinkId('');
      return;
    }
    const hub = availablePipewireHubs.find((h) => h.id === Number(newHubId));
    const nextSinks = getHubVirtualSinks(hub);
    setPipewireSinkId(nextSinks[0]?.id || '');
  };

  const selectedHub = availablePipewireHubs.find((h) => h.id === Number(pipewireServiceId));
  const currentHubSinks: any[] = getHubVirtualSinks(selectedHub);

  const handleAutoAssign = () => {
    setIsAllocating(true);
    const excludeId = initialConfig?.id ? `?exclude_service_id=${initialConfig.id}` : '';
    fetch(`${API}/api/services/desktop/next-available-ports${excludeId}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (data) {
          if (data.display_num !== undefined) setDisplayNum(data.display_num);
          if (data.vnc_port !== undefined) setVncPort(data.vnc_port);
          if (data.occupied_subdevices) setOccupiedSubdevices(data.occupied_subdevices);
          if (data.next_available_subdevice !== undefined) {
            setNextAvailableSubdevice(data.next_available_subdevice);
            setAlsaSubdevice(data.next_available_subdevice);
          }
        }
      })
      .catch((err) => {
        console.error('Error auto-allocating desktop ports:', err);
      })
      .finally(() => setIsAllocating(false));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (audioBackend === 'pipewire_hub' && (!pipewireServiceId || !pipewireSinkId)) {
      return;
    }
    setIsSubmitting(true);
    try {
      if (alias && alias.trim()) {
        if (alias.trim().length > 12) {
          alert(t('common.aliasTooLong', 'Alias cannot exceed 12 characters'));
          setIsSubmitting(false);
          return;
        }
        if (!/^[a-zA-Z0-9\s-_]+$/.test(alias.trim())) {
          alert(t('common.aliasInvalidChars', 'Only letters, numbers, spaces, hyphens (-), and underscores (_) allowed'));
          setIsSubmitting(false);
          return;
        }
      }

      const payload = {
        name: name.trim() || 'Virtual Desktop',
        alias: alias.trim() || null,
        service_type: 'desktop',
        config: {
          desktop_config: {
            display_num: Number(displayNum),
            vnc_port: Number(vncPort),
            resolution,
            framerate: Number(framerate),
            color_depth: Number(colorDepth),
            audio_backend: audioBackend,
            alsa_subdevice: audioBackend === 'alsa_loopback'
              ? (alsaSubdevice === '' ? nextAvailableSubdevice : Number(alsaSubdevice))
              : undefined,
            pipewire_service_id: audioBackend === 'pipewire_hub' ? (pipewireServiceId ? Number(pipewireServiceId) : null) : undefined,
            pipewire_sink_id: audioBackend === 'pipewire_hub' ? (pipewireSinkId || null) : undefined,
          },
          auto_start: autoStart,
          startup_order: Number(startupOrder),
          startup_delay: Number(startupDelay),
          watchdog_enabled: watchdogEnabled,
          watchdog_retries: Number(watchdogRetries),
        },
        auto_start: autoStart,
        startup_order: Number(startupOrder),
        startup_delay: Number(startupDelay),
        watchdog_enabled: watchdogEnabled,
        watchdog_retries: Number(watchdogRetries),
        ha_enabled: haEnabled,
        ha_trigger_key: haEnabled ? haTriggerKey || null : null,
        ha_policy: haPolicy,
        ha_critical_for_health: haEnabled ? haCriticalForHealth : false,
      };

      await onSubmit(payload);
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="flex flex-col h-full overflow-hidden text-[var(--text-primary)]">
      {/* Scrollable Form Body */}
      <div className="flex-1 overflow-y-auto space-y-6 p-1 pr-2">
        {/* Basic Service Identification */}
        <div className="bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-xl p-4 shadow-sm space-y-4">
          <h3 className="text-sm font-bold flex items-center gap-2 text-brand-lime">
            <span>🖥️</span>
            {t('desktop.general_settings', 'Virtual Desktop Configuration')}
          </h3>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-semibold text-[var(--text-secondary)] mb-1">
                {t('desktop.name_label', 'Service Name')} <span className="text-red-400">*</span>
              </label>
              <input
                type="text"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Desktop 1080p Master"
                className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-2 text-sm text-[var(--text-primary)] focus:border-brand-lime outline-none"
              />
            </div>

            <AliasField
              value={alias}
              onChange={setAlias}
              label={t('desktop.alias_label', 'Custom Alias (Optional)')}
              placeholder="e.g. STUDIO-DESK"
              helperText={t('desktop.alias_help', 'Short identifier for LCD panel and compact badges (max 12 chars)')}
            />
          </div>
        </div>

        {/* Display & Remote Access Section */}
        <div className="bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-xl p-4 shadow-sm space-y-4">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-bold text-[var(--text-primary)] flex items-center gap-2">
              <span>🎛️</span>
              {t('desktop.display_parameters', 'X11 Display & Remote VNC Settings')}
            </h3>

            <button
              type="button"
              onClick={handleAutoAssign}
              disabled={isAllocating}
              className="text-xs bg-brand-lime/10 text-brand-lime border border-brand-lime/30 hover:bg-brand-lime/20 px-2.5 py-1 rounded-lg flex items-center gap-1.5 transition-all cursor-pointer disabled:opacity-50"
              title="Automatically calculate conflict-free Display number and VNC port"
            >
              <RefreshIcon size={12} className={isAllocating ? 'animate-spin' : ''} />
              {t('desktop.auto_assign', 'Auto-Assign Free Ports')}
            </button>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-semibold text-[var(--text-secondary)] mb-1">
                {t('desktop.display_num_label', 'X11 Display Number (:N)')} <span className="text-red-400">*</span>
              </label>
              <div className="flex items-center gap-2">
                <span className="text-sm font-mono text-[var(--text-secondary)]">:</span>
                <input
                  type="number"
                  required
                  min={1}
                  max={999}
                  value={displayNum}
                  onChange={(e) => {
                    const d = parseInt(e.target.value) || 0;
                    setDisplayNum(d);
                    setVncPort(5900 + d);
                  }}
                  className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-2 text-sm text-[var(--text-primary)] font-mono focus:border-brand-lime outline-none"
                />
              </div>
              <span className="text-[10px] text-[var(--text-secondary)] mt-1 block">
                {t('desktop.display_num_help', 'Internal Xvfb display socket. Default :99.')}
              </span>
            </div>

            <div>
              <label className="block text-xs font-semibold text-[var(--text-secondary)] mb-1">
                {t('desktop.vnc_port_label', 'Local VNC Port (TCP)')} <span className="text-red-400">*</span>
              </label>
              <input
                type="number"
                required
                min={1024}
                max={65535}
                value={vncPort}
                onChange={(e) => setVncPort(parseInt(e.target.value) || 5999)}
                className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-2 text-sm text-[var(--text-primary)] font-mono focus:border-brand-lime outline-none"
              />
              <span className="text-[10px] text-[var(--text-secondary)] mt-1 block">
                {t('desktop.vnc_port_help', 'Bound to 127.0.0.1. Remote clients connect securely through WebSocket proxy.')}
              </span>
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 pt-2">
            <div>
              <label className="block text-xs font-semibold text-[var(--text-secondary)] mb-1">
                {t('desktop.resolution_label', 'Canvas Resolution')}
              </label>
              <select
                value={resolution}
                onChange={(e) => setResolution(e.target.value)}
                className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-2 text-sm text-[var(--text-primary)] focus:border-brand-lime outline-none"
              >
                <option value="1920x1080">1920x1080 (1080p Full HD)</option>
                <option value="1280x720">1280x720 (720p HD)</option>
              </select>
            </div>

            <div>
              <label className="block text-xs font-semibold text-[var(--text-secondary)] mb-1">
                {t('desktop.framerate_label', 'Target Framerate')}
              </label>
              <select
                value={framerate}
                onChange={(e) => setFramerate(Number(e.target.value))}
                className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-2 text-sm text-[var(--text-primary)] focus:border-brand-lime outline-none"
              >
                {getDesktopFramerateOptions(broadcastStandard).map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.value === getDefaultFramerateForStandard(broadcastStandard)
                      ? t('desktop.framerate_recommended', '{{fps}} fps (Standard)', { fps: opt.value })
                      : t('desktop.framerate_option', '{{fps}} fps', { fps: opt.value })}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-xs font-semibold text-[var(--text-secondary)] mb-1">
                {t('desktop.color_depth_label', 'Color Depth')}
              </label>
              <select
                value={colorDepth}
                onChange={(e) => setColorDepth(Number(e.target.value))}
                className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-2 text-sm text-[var(--text-primary)] focus:border-brand-lime outline-none"
              >
                <option value={24}>24-bit TrueColor (RGB888)</option>
                <option value={16}>16-bit HighColor (RGB565)</option>
              </select>
            </div>
          </div>
        </div>

        {/* Virtual Audio Subsystem Section */}
        <div className="bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-xl p-4 shadow-sm space-y-4">
          <h3 className="text-sm font-bold text-[var(--text-primary)] flex items-center gap-2">
            <span>🔊</span>
            {t('desktop.audio_settings', 'Virtual Audio Subsystem')}
          </h3>

          {/* Segmented Mode Selector */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3" role="radiogroup" aria-label={t('desktop.audio_settings', 'Virtual Audio Subsystem')}>
            <button
              type="button"
              role="radio"
              aria-checked={audioBackend === 'alsa_loopback'}
              onClick={() => setAudioBackend('alsa_loopback')}
              className={`p-3 rounded-xl border flex items-center gap-2.5 text-xs font-semibold cursor-pointer transition-all ${
                audioBackend === 'alsa_loopback'
                  ? 'bg-brand-lime/10 border-brand-lime text-[var(--text-primary)] shadow-sm ring-1 ring-brand-lime/30'
                  : 'bg-[var(--input-bg)] border-[var(--glass-border)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-brand-lime/30'
              }`}
            >
              <span className="text-base leading-none">🔊</span>
              <span>{t('desktop.audio_mode_alsa', 'ALSA Loopback (snd-aloop)')}</span>
            </button>

            <button
              type="button"
              role="radio"
              aria-checked={audioBackend === 'pipewire_hub'}
              onClick={() => setAudioBackend('pipewire_hub')}
              className={`p-3 rounded-xl border flex items-center gap-2.5 text-xs font-semibold cursor-pointer transition-all ${
                audioBackend === 'pipewire_hub'
                  ? 'bg-brand-lime/10 border-brand-lime text-[var(--text-primary)] shadow-sm ring-1 ring-brand-lime/30'
                  : 'bg-[var(--input-bg)] border-[var(--glass-border)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-brand-lime/30'
              }`}
            >
              <span className="text-base leading-none">🌐</span>
              <span>{t('desktop.audio_mode_pipewire', 'PipeWire Audio Hub')}</span>
            </button>
          </div>

          {audioBackend === 'alsa_loopback' && (
            <div className="space-y-3">
              {hasLoopback === false && (
                <div className="p-3 bg-amber-500/10 border border-amber-500/30 rounded-lg flex items-start gap-2.5 text-xs text-amber-600 dark:text-amber-300">
                  <span className="text-base leading-none">⚠️</span>
                  <div>
                    <p className="font-semibold">
                      {t('desktop.loopback_missing_title', 'ALSA Loopback module (snd-aloop) not detected')}
                    </p>
                    <p className="text-[11px] text-[var(--text-secondary)] mt-0.5">
                      {t(
                        'desktop.loopback_missing_desc',
                        'Virtual audio output will not be isolated until the snd-aloop kernel module is loaded on the host (sudo modprobe snd-aloop).'
                      )}
                    </p>
                  </div>
                </div>
              )}

              <div>
                <label className="block text-xs font-semibold text-[var(--text-secondary)] mb-1">
                  {t('desktop.alsa_subdevice_label', 'ALSA Subdevice (Loopback Playout)')}
                </label>
                <SearchableSelect
                  accent="lime"
                  wrapLabels
                  maxDropdownWidth={460}
                  buttonClassName="px-3 py-2 text-sm font-mono"
                  value={alsaSubdevice === '' ? '' : String(alsaSubdevice)}
                  onChange={(val) => setAlsaSubdevice(val === '' ? '' : Number(val))}
                  options={[
                    {
                      value: '',
                      label: t('desktop.alsa_subdevice_auto', 'Auto-Assign: Subdevice {{sub}} [Available]', {
                        sub: nextAvailableSubdevice,
                      }),
                    },
                    ...[0, 1, 2, 3, 4, 5, 6, 7].map((s) => {
                      const isOccupied = occupiedSubdevices[s] !== undefined;
                      const occupantName = occupiedSubdevices[s];
                      const isCurrent = initialConfig?.id && deskCfg.alsa_subdevice === s;
                      let statusBadge = `[${t('desktop.subdevice_available', 'Available')}]`;
                      if (isCurrent) {
                        statusBadge = `[${t('desktop.subdevice_current', 'Current')}]`;
                      } else if (isOccupied) {
                        statusBadge = `[${t('desktop.subdevice_in_use', 'In Use')}: ${occupantName}]`;
                      }
                      return {
                        value: String(s),
                        label: `Subdevice ${s} — ${statusBadge} (hw:Loopback,0,${s})`,
                      };
                    }),
                  ]}
                />
                <span className="text-[10px] text-[var(--text-secondary)] mt-1 block">
                  {t(
                    'desktop.alsa_subdevice_help',
                    'Designates the snd-aloop virtual audio playback subdevice where Kiosk browsers will stream sound.'
                  )}
                </span>
              </div>
            </div>
          )}

          {audioBackend === 'pipewire_hub' && (
            <div className="space-y-4">
              {isLoadingHubs ? (
                <div className="p-3 bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg flex items-center gap-2 text-xs text-[var(--text-secondary)]">
                  <RefreshIcon size={14} className="animate-spin text-brand-lime" />
                  <span>{t('common.loading', 'Loading...')}</span>
                </div>
              ) : availablePipewireHubs.length === 0 ? (
                <div className="p-3 bg-amber-500/10 border border-amber-500/30 rounded-lg flex items-start gap-2.5 text-xs text-amber-600 dark:text-amber-300">
                  <span className="text-base leading-none">⚠️</span>
                  <div>
                    <p className="font-semibold">
                      {t(
                        'desktop.pipewire_no_hubs',
                        'No PipeWire Hub services found. Create a PipeWire Audio Hub service first in the Services tab.'
                      )}
                    </p>
                  </div>
                </div>
              ) : (
                <>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    {/* PipeWire Hub Service Selector */}
                    <div>
                      <label className="block text-xs font-semibold text-[var(--text-secondary)] mb-1">
                        {t('desktop.pipewire_hub_label', 'PipeWire Hub Service')} <span className="text-red-400">*</span>
                      </label>
                      <SearchableSelect
                        accent="lime"
                        wrapLabels
                        maxDropdownWidth={420}
                        buttonClassName="px-3 py-2 text-sm"
                        value={pipewireServiceId === '' ? '' : String(pipewireServiceId)}
                        onChange={(val) => handlePipewireHubChange(val === '' ? '' : Number(val))}
                        options={availablePipewireHubs.map((hub) => ({
                          value: String(hub.id),
                          label: `${hub.name} (${hub.status === 'running' ? t('common.active', 'Active') : t('common.inactive', 'Inactive')})`,
                        }))}
                      />
                    </div>

                    {/* Target Virtual Audio Sink Selector */}
                    <div>
                      <label className="block text-xs font-semibold text-[var(--text-secondary)] mb-1">
                        {t('desktop.pipewire_sink_label', 'Target Virtual Audio Sink')} <span className="text-red-400">*</span>
                      </label>
                      <SearchableSelect
                        accent="lime"
                        wrapLabels
                        maxDropdownWidth={460}
                        buttonClassName="px-3 py-2 text-sm font-mono"
                        value={pipewireSinkId}
                        onChange={(val) => setPipewireSinkId(val)}
                        placeholder={t('desktop.pipewire_sink_select', 'Select Virtual Sink...')}
                        options={currentHubSinks.map((sink: any) => ({
                          value: sink.id,
                          label: `${sink.name || sink.id} (${sink.channels || 2}ch)${sink.aes67_enabled ? ' [AES67 Tx]' : ''}`,
                        }))}
                      />
                    </div>
                  </div>

                  {/* Informative Help & Badge */}
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pt-1 text-xs">
                    <span className="text-[11px] text-[var(--text-secondary)]">
                      {t(
                        'desktop.pipewire_sink_help',
                        'Virtual audio bus where browsers running on this display will stream sound.'
                      )}
                    </span>
                    <span className="inline-flex items-center px-2 py-0.5 rounded text-[10px] font-medium bg-purple-500/10 text-purple-600 dark:text-purple-300 border border-purple-500/30 whitespace-nowrap self-start sm:self-auto">
                      {t(
                        'desktop.pipewire_inherited_kiosk',
                        'Inherited by Kiosks running on this Virtual Desktop (bypasses apulse)'
                      )}
                    </span>
                  </div>
                </>
              )}
            </div>
          )}
        </div>

        {/* Reliability, Lifecycle & Watchdog Section */}
        <div className="bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-xl p-4 shadow-sm space-y-4">
          <h3 className="text-sm font-bold text-[var(--text-primary)] flex items-center gap-2">
            <ShieldIcon size={14} className="text-purple-600 dark:text-purple-300" />
            {t('desktop.lifecycle_watchdog', 'Service Lifecycle & Reliability Watchdog')}
          </h3>

          <div className="space-y-3">
            {/* Auto Start Toggle */}
            <div className={`flex items-center justify-between p-3 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)] ${haEnabled && haPolicy === 'master_only' ? 'opacity-50' : ''}`}>
              <div>
                <div className="flex items-center gap-2 flex-wrap">
                  <p className="text-xs font-bold text-[var(--text-primary)]">
                    {t('services.autoStart', 'Auto-start on Boot')}
                  </p>
                  {haEnabled && haPolicy === 'master_only' && (
                    <span className="text-[9px] font-mono font-bold uppercase px-1.5 py-0.5 rounded bg-brand-orange/15 text-brand-orange border border-brand-orange/30">
                      {t('ha.form.managedByHaBadge', 'Managed by HA')}
                    </span>
                  )}
                </div>
                <p className="text-[11px] text-[var(--text-secondary)]">
                  {t('services.autoStartDesc', 'Automatically start this desktop server when ffmpeg-gui boots up')}
                </p>
              </div>
              <input
                type="checkbox"
                disabled={haEnabled && haPolicy === 'master_only'}
                checked={!(haEnabled && haPolicy === 'master_only') && autoStart}
                onChange={(e) => setAutoStart(e.target.checked)}
                className="w-4 h-4 accent-brand-lime cursor-pointer disabled:cursor-not-allowed"
              />
            </div>

            {(autoStart || (haEnabled && haPolicy === 'master_only')) && (
              <div className="grid grid-cols-2 gap-3 pl-3">
                <div className="p-3 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)] flex items-center justify-between">
                  <div>
                    <p className="text-xs font-semibold text-[var(--text-primary)]">
                      {t('services.startupOrder', 'Startup Order')}
                    </p>
                    <p className="text-[10px] text-[var(--text-secondary)]">
                      {t('services.startupOrderDesc', 'Execution sequence')}
                    </p>
                  </div>
                  <input
                    type="number"
                    min={1}
                    max={99}
                    value={startupOrder}
                    onChange={(e) => setStartupOrder(parseInt(e.target.value) || 1)}
                    className="w-16 bg-[var(--bg-card)] border border-[var(--glass-border)] rounded px-2 py-1 text-xs text-right font-mono text-[var(--text-primary)] focus:border-brand-lime outline-none"
                  />
                </div>

                <div className="p-3 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)] flex items-center justify-between">
                  <div>
                    <p className="text-xs font-semibold text-[var(--text-primary)]">
                      {t('services.startupDelay', 'Startup Delay (s)')}
                    </p>
                    <p className="text-[10px] text-[var(--text-secondary)]">
                      {t('services.startupDelayDesc', 'Seconds before launch')}
                    </p>
                  </div>
                  <input
                    type="number"
                    min={0}
                    max={60}
                    value={startupDelay}
                    onChange={(e) => setStartupDelay(parseInt(e.target.value) || 0)}
                    className="w-16 bg-[var(--bg-card)] border border-[var(--glass-border)] rounded px-2 py-1 text-xs text-right font-mono text-[var(--text-primary)] focus:border-brand-lime outline-none"
                  />
                </div>
              </div>
            )}

            {/* Watchdog Toggle */}
            <div className="flex items-center justify-between p-3 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)]">
              <div>
                <p className="text-xs font-bold text-[var(--text-primary)]">
                  {t('services.watchdogEnable', 'Supervised Process Watchdog')}
                </p>
                <p className="text-[11px] text-[var(--text-secondary)]">
                  {t('services.watchdogDesc', 'Automatically recover and restart Xvfb or x11vnc if terminated unexpectedly')}
                </p>
              </div>
              <input
                type="checkbox"
                checked={watchdogEnabled}
                onChange={(e) => setWatchdogEnabled(e.target.checked)}
                className="w-4 h-4 accent-brand-lime cursor-pointer"
              />
            </div>

            {watchdogEnabled && (
              <div className="p-3 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)] flex items-center justify-between">
                <div>
                  <p className="text-xs font-semibold text-[var(--text-primary)]">
                    {t('services.watchdogRetries', 'Max Restart Retries')}
                  </p>
                  <p className="text-[10px] text-[var(--text-secondary)]">
                    {t('services.watchdogRetriesDesc', 'Consecutive failure restart threshold (-1 for unlimited)')}
                  </p>
                </div>
                <input
                  type="number"
                  min={-1}
                  max={50}
                  value={watchdogRetries}
                  onChange={(e) => setWatchdogRetries(parseInt(e.target.value) || 0)}
                  className="w-20 bg-[var(--bg-card)] border border-[var(--glass-border)] rounded px-2 py-1 text-xs text-right font-mono text-[var(--text-primary)] focus:border-brand-lime outline-none"
                />
              </div>
            )}
          </div>
        </div>

        <ServiceHaSection
          API={API}
          haEnabled={haEnabled}
          haTriggerKey={haTriggerKey}
          haPolicy={haPolicy}
          haCriticalForHealth={haCriticalForHealth}
          autoStart={autoStart}
          exemptFromBuildCheck={true}
          onChange={(u) => {
            if (u.ha_enabled !== undefined) setHaEnabled(u.ha_enabled);
            if (u.ha_trigger_key !== undefined) setHaTriggerKey(u.ha_trigger_key);
            if (u.ha_policy !== undefined) setHaPolicy(u.ha_policy);
            if (u.ha_critical_for_health !== undefined) setHaCriticalForHealth(u.ha_critical_for_health);
          }}
        />
      </div>

      {/* Footer Action Buttons */}
      <div className="pt-4 border-t border-[var(--glass-border)] flex items-center justify-end gap-3 shrink-0">
        <button
          type="button"
          onClick={onCancel}
          disabled={isSubmitting}
          className="px-4 py-2 rounded-xl text-xs font-semibold text-[var(--text-secondary)] hover:text-[var(--text-primary)] bg-white/5 hover:bg-white/10 transition-all cursor-pointer"
        >
          {t('common.cancel', 'Cancel')}
        </button>
        <button
          type="submit"
          disabled={
            isSubmitting ||
            isAllocating ||
            Boolean(alias && alias.trim() && (alias.trim().length > 12 || !/^[a-zA-Z0-9\s-_]+$/.test(alias.trim()))) ||
            (audioBackend === 'pipewire_hub' && (!pipewireServiceId || !pipewireSinkId))
          }
          className="px-5 py-2 rounded-xl text-xs font-bold bg-brand-lime text-black hover:opacity-90 transition-all shadow-md cursor-pointer disabled:opacity-50"
        >
          {isSubmitting
            ? t('common.saving', 'Saving...')
            : initialConfig?.id
            ? t('common.save_changes', 'Save Changes')
            : t('common.create_service', 'Create Desktop Server')}
        </button>
      </div>
    </form>
  );
};
