import React, { useState, useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { ShieldIcon } from '../Icons';
import { EngineLogo } from '../common/EngineLogo';
import { AliasField } from '../common/AliasField';
import { SearchableSelect } from '../common/SearchableSelect';
import { ServiceHaSection } from './ServiceHaSection';

interface KioskConfigFormProps {
  initialConfig?: any;
  onCancel: () => void;
  onSubmit: (config: any) => Promise<void> | void;
  API?: string;
}

export const KioskConfigForm: React.FC<KioskConfigFormProps> = ({
  initialConfig,
  onCancel,
  onSubmit,
  API = '',
}) => {
  const { t } = useTranslation();

  const kCfg = initialConfig?.config?.kiosk_config || initialConfig?.kiosk_config || {};

  const [name, setName] = useState(initialConfig?.name || 'Web Kiosk Display');
  const [alias, setAlias] = useState(initialConfig?.alias || '');

  // Desktop selection
  const [desktopServiceId, setDesktopServiceId] = useState<number | ''>(
    kCfg.desktop_service_id ? Number(kCfg.desktop_service_id) : ''
  );
  const [availableDesktops, setAvailableDesktops] = useState<any[]>([]);
  const [isLoadingDesktops, setIsLoadingDesktops] = useState<boolean>(true);

  // Engine & Build
  const [engineId, setEngineId] = useState<'chromium' | 'firefox'>(
    kCfg.engine_id === 'firefox' ? 'firefox' : 'chromium'
  );
  const [buildId, setBuildId] = useState<number | string>(
    kCfg.build_id || initialConfig?.ffmpeg_build_id || initialConfig?.config?.software_build_id || ''
  );
  const [availableBuilds, setAvailableBuilds] = useState<any[]>([]);
  const [systemBinaryStatus, setSystemBinaryStatus] = useState<Record<string, { found: boolean; path?: string; version?: string }>>({});

  // Target Source
  const [targetSource, setTargetSource] = useState<string>(
    kCfg.target_source || 'https://google.com'
  );

  // Display & Performance Options
  const [hideScrollbars, setHideScrollbars] = useState<boolean>(
    kCfg.hide_scrollbars !== undefined ? Boolean(kCfg.hide_scrollbars) : true
  );
  const [profileMode, setProfileMode] = useState<'ephemeral' | 'persistent'>(
    kCfg.profile_mode === 'persistent' ? 'persistent' : 'ephemeral'
  );
  const [cacheMode, setCacheMode] = useState<'ram' | 'disabled' | 'custom'>(
    kCfg.cache_mode || (kCfg.disk_cache_disabled === true ? 'disabled' : 'ram')
  );
  const [cacheStorageId, setCacheStorageId] = useState<number | ''>(
    kCfg.cache_storage_id ? Number(kCfg.cache_storage_id) : ''
  );
  const [availableCacheStorages, setAvailableCacheStorages] = useState<any[]>([]);
  const [gpuAcceleration, setGpuAcceleration] = useState<'auto' | 'enabled' | 'disabled'>(
    kCfg.gpu_acceleration || 'auto'
  );
  const [customFlags, setCustomFlags] = useState<string>(kCfg.custom_flags || '');

  // Auto-start & Lifecycle
  const [autoStart, setAutoStart] = useState<boolean>(
    initialConfig?.auto_start ?? initialConfig?.config?.auto_start ?? false
  );
  const [startupOrder, setStartupOrder] = useState<number>(
    initialConfig?.startup_order ?? initialConfig?.config?.startup_order ?? 2
  );
  const [startupDelay, setStartupDelay] = useState<number>(
    initialConfig?.startup_delay ?? initialConfig?.config?.startup_delay ?? 2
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

  // Fetch available Virtual Desktop services
  useEffect(() => {
    setIsLoadingDesktops(true);
    fetch(`${API}/processes`)
      .then((r) => (r.ok ? r.json() : []))
      .then((procs: any[]) => {
        const desktops = procs.filter((p) => p.service_type === 'desktop');
        setAvailableDesktops(desktops);
        if (desktops.length > 0 && !desktopServiceId) {
          setDesktopServiceId(desktops[0].id);
        }
      })
      .catch((err) => console.error('Error fetching desktops for kiosk:', err))
      .finally(() => setIsLoadingDesktops(false));
  }, [API]);

  // Fetch system software capabilities and binary presence
  useEffect(() => {
    fetch(`${API}/settings/software`)
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (data?.engines) {
          const statusMap: Record<string, { found: boolean; path?: string; version?: string }> = {};
          for (const [key, val] of Object.entries(data.engines as Record<string, any>)) {
            statusMap[key] = {
              found: Boolean(val?.system_binary?.found),
              path: val?.system_binary?.path,
              version: val?.system_binary?.version
            };
          }
          setSystemBinaryStatus(statusMap);
        }
      })
      .catch((err) => console.error('Error fetching software status for kiosk:', err));
  }, [API]);

  const handleEngineChange = (newEngine: 'chromium' | 'firefox') => {
    setEngineId(newEngine);
  };

  // Fetch storages to populate custom cache storage options
  useEffect(() => {
    fetch(`${API}/settings/storages`)
      .then((r) => (r.ok ? r.json() : []))
      .then((storages: any[]) => {
        const cacheOnly = (storages || []).filter((s: any) => s.type === 'cache');
        setAvailableCacheStorages(cacheOnly);
        if (cacheOnly.length > 0 && !cacheStorageId) {
          const defaultCache = cacheOnly.find((s: any) => s.is_default);
          if (defaultCache) {
            setCacheStorageId(defaultCache.id);
          }
        }
      })
      .catch((err) => console.error('Error fetching cache storages:', err));
  }, [API]);

  // Fetch builds for selected engine
  useEffect(() => {
    fetch(`${API}/builds`)
      .then((r) => (r.ok ? r.json() : []))
      .then((builds: any[]) => {
        if (initialConfig?.ffmpeg_build_id && !kCfg.engine_id) {
          const matched = builds.find((b: any) => b.id === initialConfig.ffmpeg_build_id);
          if (matched && (matched.software_type === 'firefox' || matched.software_type === 'chromium')) {
            setEngineId(matched.software_type);
          }
        }
        const engineBuilds = builds.filter(
          (b) => b.software_type === engineId && b.status === 'ready'
        );
        setAvailableBuilds(engineBuilds);
      })
      .catch((err) => console.error('Error fetching engine builds:', err));
  }, [API, engineId]);

  const hasSystemBinary = Boolean(systemBinaryStatus[engineId]?.found);
  const systemPath = systemBinaryStatus[engineId]?.path;

  // Synchronize and validate buildId when engine, available builds, or software status changes
  useEffect(() => {
    const isBuildValid = availableBuilds.some((b) => String(b.id) === String(buildId));
    const isSystemValid = buildId === 'system' && hasSystemBinary;

    if (!isBuildValid && !isSystemValid) {
      if (availableBuilds.length > 0) {
        setBuildId(String(availableBuilds[0].id));
      } else if (hasSystemBinary) {
        setBuildId('system');
      } else {
        setBuildId('');
      }
    }
  }, [availableBuilds, hasSystemBinary, buildId, engineId]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!desktopServiceId) {
      alert(t('kiosk.no_desktop_warning', 'Please select or create a Virtual Desktop Server first.'));
      return;
    }
    if (!buildId || (buildId === 'system' && !hasSystemBinary)) {
      alert(t('kiosk.invalid_binary_warning', 'Please select a valid browser binary or install one in Settings → Software.'));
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

      const parsedBuildId = buildId === 'system' || !buildId ? null : Number(buildId);
      const payload = {
        name: name.trim() || 'Web Kiosk Display',
        alias: alias.trim() || null,
        service_type: 'kiosk_browser',
        ffmpeg_build_id: parsedBuildId,
        config: {
          kiosk_config: {
            desktop_service_id: Number(desktopServiceId),
            engine_id: engineId,
            build_id: parsedBuildId,
            target_source: targetSource.trim() || 'about:blank',
            hide_scrollbars: hideScrollbars,
            profile_mode: profileMode,
            cache_mode: cacheMode,
            cache_storage_id: cacheMode === 'custom' && cacheStorageId ? Number(cacheStorageId) : null,
            disk_cache_disabled: cacheMode === 'disabled',
            gpu_acceleration: gpuAcceleration,
            custom_flags: customFlags.trim(),
          },
          software_build_id: parsedBuildId,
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
            <span>🌐</span>
            {t('kiosk.general_settings', 'Web Kiosk Display Configuration')}
          </h3>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-semibold text-[var(--text-secondary)] mb-1">
                {t('kiosk.name_label', 'Service Name')} <span className="text-red-400">*</span>
              </label>
              <input
                type="text"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Kiosk Display Master"
                className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-2 text-sm text-[var(--text-primary)] focus:border-brand-lime outline-none"
              />
            </div>

            <AliasField
              value={alias}
              onChange={setAlias}
              label={t('kiosk.alias_label', 'Custom Alias (Optional)')}
              placeholder="e.g. KIOSK-MAIN"
              helperText={t('kiosk.alias_help', 'Short identifier for LCD panel and compact badges (max 12 chars)')}
            />
          </div>
        </div>

        {/* Target Virtual Desktop Association */}
        <div className="bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-xl p-4 shadow-sm space-y-4">
          <h3 className="text-sm font-bold text-[var(--text-primary)] flex items-center gap-2">
            <span>🖥️</span>
            {t('kiosk.target_desktop_label', 'Target Virtual Desktop')} <span className="text-red-400">*</span>
          </h3>

          {isLoadingDesktops ? (
            <div className="text-xs text-[var(--text-secondary)] py-2">
              {t('common.loading', 'Loading virtual desktops...')}
            </div>
          ) : availableDesktops.length === 0 ? (
            <div className="p-3 rounded-lg bg-amber-500/10 border border-amber-500/30 text-amber-300 text-xs flex items-center gap-2">
              <span>⚠️</span>
              <span>
                {t(
                  'kiosk.no_desktop_warning',
                  'No active Virtual Desktop found. Please create a Virtual Desktop Server service first before launching a kiosk.'
                )}
              </span>
            </div>
          ) : (
            <div>
              <SearchableSelect
                accent="lime"
                wrapLabels
                maxDropdownWidth={460}
                buttonClassName="px-3 py-2 text-sm"
                value={desktopServiceId === '' ? '' : String(desktopServiceId)}
                onChange={(val) => setDesktopServiceId(val ? Number(val) : '')}
                options={availableDesktops.map((desk) => {
                  const dCfg = desk.config?.desktop_config || desk.desktop_config || {};
                  return {
                    value: String(desk.id),
                    label: `#${desk.id} - ${desk.alias || desk.name} (Display :${dCfg.display_num ?? 99} • ${dCfg.resolution || '1920x1080'})`,
                  };
                })}
              />
              <span className="text-[10px] text-[var(--text-secondary)] mt-1 block">
                {t('kiosk.target_desktop_help', 'The browser will attach full-screen to this virtual X11 display socket.')}
              </span>

              {(() => {
                const selectedDesktop = availableDesktops.find((d) => d.id === Number(desktopServiceId));
                if (!selectedDesktop) return null;
                const selDeskCfg = selectedDesktop?.config?.desktop_config || selectedDesktop?.desktop_config || {};
                const isPipeWire = selDeskCfg.audio_backend === 'pipewire_hub';

                return (
                  <div className="mt-3 p-3 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)] flex flex-col gap-1.5">
                    <div className="flex items-center justify-between gap-2 flex-wrap">
                      <span className="text-xs font-semibold text-[var(--text-secondary)]">
                        {t('kiosk.inherited_audio_label', 'Inherited Audio Output')}
                      </span>
                      {isPipeWire ? (
                        <span className="px-2 py-0.5 rounded bg-brand-lime/10 text-brand-lime border border-brand-lime/30 text-[10px] font-mono font-bold flex items-center gap-1">
                          🌐 PipeWire Hub #{selDeskCfg.pipewire_service_id || '?'} • {selDeskCfg.pipewire_sink_id || 'mix_bus'}
                        </span>
                      ) : (
                        <span className="px-2 py-0.5 rounded bg-emerald-500/10 text-emerald-400 border border-emerald-500/30 text-[10px] font-mono font-semibold flex items-center gap-1">
                          🔊 ALSA Loopback (hw:Loopback,0,{selDeskCfg.alsa_subdevice ?? 0})
                        </span>
                      )}
                    </div>
                    <span className="text-[10px] text-[var(--text-secondary)]">
                      {t('kiosk.inherited_audio_help', 'Browser audio routing is determined by the selected Virtual Desktop configuration.')}
                    </span>
                  </div>
                );
              })()}
            </div>
          )}
        </div>

        {/* Browser Engine & Binary Selector */}
        <div className="bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-xl p-4 shadow-sm space-y-4">
          <h3 className="text-sm font-bold text-[var(--text-primary)] flex items-center gap-2">
            <span>🚀</span>
            {t('kiosk.browser_engine', 'Browser Engine & Binary')}
          </h3>

          {/* Engine Choice Cards */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div
              onClick={() => handleEngineChange('chromium')}
              className={`p-3 rounded-xl border flex items-center gap-3 cursor-pointer transition-all ${
                engineId === 'chromium'
                  ? 'bg-brand-lime/10 border-brand-lime shadow-sm ring-1 ring-brand-lime/30'
                  : 'bg-[var(--input-bg)] border-[var(--glass-border)] hover:border-brand-lime/30'
              }`}
            >
              <div className="w-9 h-9 rounded-lg bg-[var(--bg-card)] border border-[var(--glass-border)] flex items-center justify-center p-1.5 shrink-0">
                <EngineLogo softwareType="chromium" size={24} API={API} />
              </div>
              <div className="min-w-0">
                <div className="text-xs font-bold text-[var(--text-primary)]">
                  {t('kiosk.engine_chromium', 'Chromium / Google Chrome')}
                </div>
                <div className="text-[10px] text-[var(--text-secondary)] truncate">
                  Blink / V8 • Autoplay & WebGL
                </div>
              </div>
            </div>

            <div
              onClick={() => handleEngineChange('firefox')}
              className={`p-3 rounded-xl border flex items-center gap-3 cursor-pointer transition-all ${
                engineId === 'firefox'
                  ? 'bg-brand-lime/10 border-brand-lime shadow-sm ring-1 ring-brand-lime/30'
                  : 'bg-[var(--input-bg)] border-[var(--glass-border)] hover:border-brand-lime/30'
              }`}
            >
              <div className="w-9 h-9 rounded-lg bg-[var(--bg-card)] border border-[var(--glass-border)] flex items-center justify-center p-1.5 shrink-0">
                <EngineLogo softwareType="firefox" size={24} API={API} />
              </div>
              <div className="min-w-0">
                <div className="text-xs font-bold text-[var(--text-primary)]">
                  {t('kiosk.engine_firefox', 'Mozilla Firefox')}
                </div>
                <div className="text-[10px] text-[var(--text-secondary)] truncate">
                  Gecko • Custom Profiles & Hardware Accel
                </div>
              </div>
            </div>
          </div>

          {/* Release / Build Selector */}
          <div>
            <label className="block text-xs font-semibold text-[var(--text-secondary)] mb-1">
              {t('kiosk.build_label', 'Software Release / Binary')}
            </label>
            <SearchableSelect
              accent="lime"
              wrapLabels
              maxDropdownWidth={480}
              buttonClassName="px-3 py-2 text-sm"
              value={String(buildId)}
              disabled={!hasSystemBinary && availableBuilds.length === 0}
              placeholder={t('kiosk.no_binaries_available', 'No binary available (System or Downloaded)')}
              onChange={(val) => setBuildId(val)}
              options={[
                ...(hasSystemBinary
                  ? [{
                      value: 'system',
                      label: `${t('kiosk.build_system', 'Host System Binary (PATH audit)')} (${systemPath || 'PATH'})`,
                    }]
                  : []),
                ...availableBuilds.map((b) => ({
                  value: String(b.id),
                  label: `${b.name || `${b.software_type} v${b.version_tag || b.version}`} (${b.binary_path || 'Precompiled'})${b.ha_enabled ? ' [HA]' : ''}`,
                })),
              ]}
            />

            {!hasSystemBinary && availableBuilds.length === 0 && (
              <div className="mt-2 p-2.5 rounded-lg bg-amber-500/10 border border-amber-500/30 text-amber-400 text-xs flex items-center gap-2">
                <span>⚠️</span>
                <span>
                  {t(
                    'kiosk.no_browser_binary_warning',
                    'No executable binary found for this engine. Please install it on the host or provision an official release in Settings → Software.'
                  )}
                </span>
              </div>
            )}
          </div>
        </div>

        {/* Target Source URL or Path */}
        <div className="bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-xl p-4 shadow-sm space-y-4">
          <h3 className="text-sm font-bold text-[var(--text-primary)] flex items-center gap-2">
            <span>🔗</span>
            {t('kiosk.target_source_label', 'Target URL or File Path')} <span className="text-red-400">*</span>
          </h3>

          <div>
            <input
              type="text"
              required
              value={targetSource}
              onChange={(e) => setTargetSource(e.target.value)}
              placeholder={t('kiosk.target_source_placeholder', 'https://example.com or /var/www/dashboard/index.html')}
              className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-2 text-sm text-[var(--text-primary)] font-mono focus:border-brand-lime outline-none"
            />
            <span className="text-[10px] text-[var(--text-secondary)] mt-1 block">
              {t('kiosk.target_source_help', 'Web page URL or local HTML file loaded on launch in full-screen kiosk mode.')}
            </span>
          </div>
        </div>

        {/* Kiosk Options & Flash Protection */}
        <div className="bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-xl p-4 shadow-sm space-y-4">
          <h3 className="text-sm font-bold text-[var(--text-primary)] flex items-center gap-2">
            <span>⚙️</span>
            {t('kiosk.advanced_options', 'Kiosk & Flash Protection Options')}
          </h3>

          {/* Hide Scrollbars */}
          <div className="flex items-center justify-between p-3 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)]">
            <div>
              <p className="text-xs font-bold text-[var(--text-primary)]">
                {t('kiosk.hide_scrollbars', 'Hide Scrollbars')}
              </p>
              <p className="text-[11px] text-[var(--text-secondary)]">
                {t('kiosk.hide_scrollbars_desc', 'Collapse and hide all scrollbars for clean broadcast and signage output.')}
              </p>
            </div>
            <input
              type="checkbox"
              checked={hideScrollbars}
              onChange={(e) => setHideScrollbars(e.target.checked)}
              className="w-4 h-4 accent-brand-lime cursor-pointer"
            />
          </div>

          {/* User Profile & Session Storage */}
          <div className="space-y-1.5 p-3 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)]">
            <label className="block text-xs font-bold text-[var(--text-primary)]">
              {t('kiosk.profile_mode_label', 'User Profile & Session Storage')}
            </label>
            <p className="text-[11px] text-[var(--text-secondary)]">
              {t('kiosk.profile_mode_help', 'Ephemeral protects flash and discards state; Persistent preserves site cookies and logins across reboots.')}
            </p>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2 pt-1">
              <label className={`flex items-center gap-2 p-2.5 rounded-lg border cursor-pointer transition-colors ${profileMode === 'ephemeral' ? 'bg-brand-lime/10 border-brand-lime/40 text-[var(--text-primary)]' : 'bg-[var(--bg-card)] border-[var(--glass-border)] text-[var(--text-secondary)]'}`}>
                <input
                  type="radio"
                  name="profileMode"
                  value="ephemeral"
                  checked={profileMode === 'ephemeral'}
                  onChange={() => setProfileMode('ephemeral')}
                  className="w-4 h-4 accent-brand-lime"
                />
                <span className="text-xs font-medium">
                  {t('kiosk.profile_mode_ephemeral', 'Ephemeral (/tmp, freshly created on restart)')}
                </span>
              </label>

              <label className={`flex items-center gap-2 p-2.5 rounded-lg border cursor-pointer transition-colors ${profileMode === 'persistent' ? 'bg-brand-lime/10 border-brand-lime/40 text-[var(--text-primary)]' : 'bg-[var(--bg-card)] border-[var(--glass-border)] text-[var(--text-secondary)]'}`}>
                <input
                  type="radio"
                  name="profileMode"
                  value="persistent"
                  checked={profileMode === 'persistent'}
                  onChange={() => setProfileMode('persistent')}
                  className="w-4 h-4 accent-brand-lime"
                />
                <span className="text-xs font-medium">
                  {t('kiosk.profile_mode_persistent', 'Persistent (Saves cookies & logins)')}
                </span>
              </label>
            </div>
          </div>

          {/* Web Browser Cache Destination */}
          <div className="space-y-2 p-3 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)]">
            <div>
              <label className="block text-xs font-bold text-[var(--text-primary)]">
                {t('kiosk.cache_mode_label', 'Web Browser Cache Destination')}
              </label>
              <p className="text-[11px] text-[var(--text-secondary)]">
                {t('kiosk.cache_storage_help', 'Browser cache will be directed to this dedicated cache storage.')}
              </p>
            </div>

            <select
              value={cacheMode}
              onChange={(e) => setCacheMode(e.target.value as any)}
              className="w-full bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-lg px-3 py-2 text-sm text-[var(--text-primary)] focus:border-brand-lime outline-none"
            >
              <option value="ram">{t('kiosk.cache_mode_ram', 'RAM Memory (/dev/shm - Recommended / Flash Safe)')}</option>
              <option value="disabled">{t('kiosk.cache_mode_disabled', 'Disabled (/dev/null - Maximum Flash Protection)')}</option>
              <option value="custom" disabled={availableCacheStorages.length === 0}>
                {availableCacheStorages.length > 0
                  ? t('kiosk.cache_mode_custom', "Persistent Storage (Requires 'cache' storage)")
                  : t('kiosk.cache_mode_custom_disabled', "Persistent Storage (No 'cache' storage configured)")}
              </option>
            </select>

            {cacheMode === 'custom' && (
              <div className="pt-1">
                <label className="block text-xs font-semibold text-[var(--text-secondary)] mb-1">
                  {t('kiosk.cache_storage_select', 'Target Cache Storage')}
                </label>
                <SearchableSelect
                  accent="lime"
                  wrapLabels
                  maxDropdownWidth={440}
                  buttonClassName="!bg-[var(--bg-card)] px-3 py-2 text-sm"
                  value={cacheStorageId === '' ? '' : String(cacheStorageId)}
                  onChange={(val) => setCacheStorageId(val ? Number(val) : '')}
                  placeholder={t('kiosk.cache_storage_none', 'Select a cache storage...')}
                  options={[
                    { value: '', label: t('kiosk.cache_storage_none', 'Select a cache storage...'), disabled: true },
                    ...availableCacheStorages.map((s) => ({
                      value: String(s.id),
                      label: `${s.name} (${s.path})${s.is_default ? ' ★' : ''}`,
                    })),
                  ]}
                />
              </div>
            )}
          </div>

          {/* GPU Acceleration */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-1">
            <div>
              <label className="block text-xs font-semibold text-[var(--text-secondary)] mb-1">
                {t('kiosk.gpu_accel_label', 'GPU Hardware Acceleration')}
              </label>
              <select
                value={gpuAcceleration}
                onChange={(e) => setGpuAcceleration(e.target.value as any)}
                className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-2 text-sm text-[var(--text-primary)] focus:border-brand-lime outline-none"
              >
                <option value="auto">{t('kiosk.gpu_accel_auto', 'Automatic (Recommended on Xvfb)')}</option>
                <option value="enabled">{t('kiosk.gpu_accel_enabled', 'Force Enabled (SwiftShader CPU 3D on Xvfb)')}</option>
                <option value="disabled">{t('kiosk.gpu_accel_disabled', 'Disabled (CPU 2D — Lowest RAM)')}</option>
              </select>
              {gpuAcceleration === 'enabled' && (
                <p className="mt-1.5 text-[11px] leading-snug rounded-lg border border-amber-500/40 bg-amber-500/10 px-2.5 py-2 text-[var(--text-primary)]">
                  <span className="font-semibold text-amber-500">{t('common.warning', 'Warning')}: </span>
                  {t('kiosk.gpu_accel_enabled_warning', 'Under headless Xvfb without GPU EGL/Vulkan drivers, forcing GPU rasterization triggers Chromium SwiftShader software 3D rendering (~2x CPU usage). "Automatic" or "Disabled" is recommended.')}
                </p>
              )}
            </div>

            <div>
              <label className="block text-xs font-semibold text-[var(--text-secondary)] mb-1">
                {t('kiosk.custom_flags_label', 'Custom Operator CLI Flags')}
              </label>
              <input
                type="text"
                value={customFlags}
                onChange={(e) => setCustomFlags(e.target.value)}
                placeholder={t('kiosk.custom_flags_placeholder', 'e.g. --disable-web-security')}
                className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-2 text-sm text-[var(--text-primary)] font-mono focus:border-brand-lime outline-none"
              />
              <span className="text-[10px] text-[var(--text-secondary)] mt-1 block">
                {t('kiosk.custom_flags_help', 'Appended directly to the browser executable on launch.')}
              </span>
            </div>
          </div>
        </div>

        {/* Reliability, Auto-Start & Watchdog */}
        <div className="bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-xl p-4 shadow-sm space-y-4">
          <h3 className="text-sm font-bold text-[var(--text-primary)] flex items-center gap-2">
            <ShieldIcon size={16} className="text-brand-lime" />
            {t('desktop.lifecycle_watchdog', 'Service Lifecycle & Reliability Watchdog')}
          </h3>

          <div className="space-y-3">
            {/* Auto-start Toggle */}
            <div className={`flex items-center justify-between p-3 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)] ${haEnabled && haPolicy === 'master_only' ? 'opacity-50' : ''}`}>
              <div>
                <div className="flex items-center gap-2 flex-wrap">
                  <p className="text-xs font-bold text-[var(--text-primary)]">
                    {t('services.autoStart', 'Auto-Start on Boot / Daemon Initialization')}
                  </p>
                  {haEnabled && haPolicy === 'master_only' && (
                    <span className="text-[9px] font-mono font-bold uppercase px-1.5 py-0.5 rounded bg-brand-orange/15 text-brand-orange border border-brand-orange/30">
                      {t('ha.form.managedByHaBadge', 'Managed by HA')}
                    </span>
                  )}
                </div>
                <p className="text-[11px] text-[var(--text-secondary)]">
                  {t('services.autoStartDesc', 'Automatically start this kiosk when the system daemon initializes')}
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
              <div className="grid grid-cols-2 gap-3 p-3 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)]">
                <div>
                  <label className="block text-xs font-semibold text-[var(--text-secondary)] mb-1">
                    {t('services.startupOrder', 'Startup Order')}
                  </label>
                  <input
                    type="number"
                    min={1}
                    max={100}
                    value={startupOrder}
                    onChange={(e) => setStartupOrder(parseInt(e.target.value) || 2)}
                    className="w-full bg-[var(--bg-card)] border border-[var(--glass-border)] rounded px-3 py-1.5 text-xs font-mono text-[var(--text-primary)] focus:border-brand-lime outline-none"
                  />
                  <span className="text-[10px] text-[var(--text-secondary)] mt-0.5 block">
                    Higher order runs after Virtual Desktop (Order #1)
                  </span>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-[var(--text-secondary)] mb-1">
                    {t('services.startupDelay', 'Startup Delay (seconds)')}
                  </label>
                  <input
                    type="number"
                    min={0}
                    max={300}
                    value={startupDelay}
                    onChange={(e) => setStartupDelay(parseInt(e.target.value) || 2)}
                    className="w-full bg-[var(--bg-card)] border border-[var(--glass-border)] rounded px-3 py-1.5 text-xs font-mono text-[var(--text-primary)] focus:border-brand-lime outline-none"
                  />
                  <span className="text-[10px] text-[var(--text-secondary)] mt-0.5 block">
                    Gives X11 time to initialize
                  </span>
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
                  {t('services.watchdogDesc', 'Automatically restart browser if terminated unexpectedly')}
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
          selectedBuild={availableBuilds.find((b) => String(b.id) === String(buildId)) || null}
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
            !desktopServiceId ||
            !buildId ||
            (!hasSystemBinary && availableBuilds.length === 0) ||
            Boolean(alias && alias.trim() && (alias.trim().length > 12 || !/^[a-zA-Z0-9\s-_]+$/.test(alias.trim())))
          }
          className="px-5 py-2 rounded-xl text-xs font-bold bg-brand-lime text-black hover:opacity-90 transition-all shadow-md cursor-pointer disabled:opacity-50"
        >
          {isSubmitting
            ? t('common.saving', 'Saving...')
            : initialConfig?.id
            ? t('common.save_changes', 'Save Changes')
            : t('kiosk.create_button', 'Create Kiosk Display')}
        </button>
      </div>
    </form>
  );
};
