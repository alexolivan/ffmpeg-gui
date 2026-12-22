import React, { useState, useEffect, useCallback, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { SearchableSelect } from '../../common/SearchableSelect';
import {
  hasConfigurableProfiles,
  hasLegacyConfigurableDuplex,
  hasConfigurablePortOptions,
} from '../../../utils/decklinkCapabilities';

export interface DecklinkActiveProcess {
  process_id: number;
  name: string;
  status: string;
  direction: 'input' | 'output';
}

export interface DecklinkProfileOption {
  profile_id: number;
  code: string;
  duplex_mode: string;
  is_active: boolean;
}

export interface DecklinkSubDevice {
  index: number;
  display_name: string;
  model_name: string;
  persistent_id: number;
  topological_id: number;
  device_group_id?: number;
  card_group_id?: number | string;
  card_index?: number;
  physical_index?: number;
  card_label?: string;
  sub_device_index: number;
  num_sub_devices: number;
  profile_id: number;
  profile_code?: string;
  available_profiles?: DecklinkProfileOption[];
  duplex_mode: string;
  is_inactive?: boolean;
  supports_full_duplex: boolean;
  supports_capture?: boolean;
  supports_playback?: boolean;
  connector_mapping?: string;
  supports_internal_keying: boolean;
  video_input_connections: number;
  video_output_connections: number;
  current_video_input_connection?: string;
  current_video_output_connection?: string;
  signal_locked: boolean;
  detected_mode: string;
  detected_pixel_format: string;
  active_processes?: DecklinkActiveProcess[];
}

export interface DecklinkSystemStatus {
  driver_version: string | null;
  driver_installed: boolean;
  helper_path: string | null;
  helper_version: string | null;
  helper_available: boolean;
  helper_supports_profiles?: boolean;
  firmware: {
    available: boolean;
    needs_update: boolean;
    raw_output?: string;
    devices?: string[];
  };
  kernel_device_nodes?: string[];
  unenumerated_kernel_nodes_count?: number;
  devices: DecklinkSubDevice[];
  device_count: number;
  system_status: 'READY' | 'WARNING' | 'SETUP_REQUIRED';
}

function getProfileDisplayLabel(
  code: string | undefined,
  duplexMode: string | undefined,
  t: (key: string, defaultVal: string) => string
): string {
  switch ((code || '').toLowerCase()) {
    case '1dfd':
      return t('settings.decklink.profile1dfd', '1 × Full Duplex (Paired RX + TX SDI Connectors)');
    case '2dhd':
      return t('settings.decklink.profile2dhd', '2 × Half Duplex (2 Independent SDI Channels)');
    case '2dfd':
      return t('settings.decklink.profile2dfd', '2 × Full Duplex (Paired RX + TX Links)');
    case '4dhd':
      return t('settings.decklink.profile4dhd', '4 × Half Duplex (4 Independent SDI Channels)');
    case '1dhd':
      return t('settings.decklink.profile1dhd', '1 × Half Duplex');
    default:
      return `${code ? `${code.toUpperCase()} · ` : ''}${(duplexMode || 'unknown').toUpperCase()}`;
  }
}

export interface PhysicalDecklinkCard {
  id: string;
  physical_index: number;
  model_name: string;
  card_label: string;
  display_name: string;
  channels: DecklinkSubDevice[];
}

export const DecklinkSettingsCard: React.FC<{
  API?: string;
  onNavigateToForge?: () => void;
  canManage?: boolean;
}> = ({
  API = '',
  onNavigateToForge,
  canManage = true,
}) => {
  const { t } = useTranslation();
  const [status, setStatus] = useState<DecklinkSystemStatus | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [selectedCardIdx, setSelectedCardIdx] = useState<number>(0);
  const [selectedChannelIdx, setSelectedChannelIdx] = useState<number>(0);
  
  // Configuration Modal state
  const [configuringDevice, setConfiguringDevice] = useState<DecklinkSubDevice | null>(null);
  const [configProfile, setConfigProfile] = useState<string>('');
  const [configDuplex, setConfigDuplex] = useState<string>('half');
  const [configVideoInputConn, setConfigVideoInputConn] = useState<string>('auto');
  const [configDefaultMode, setConfigDefaultMode] = useState<number>(0);
  const [isSavingConfig, setIsSavingConfig] = useState<boolean>(false);
  const [configError, setConfigError] = useState<string | null>(null);
  const [configSuccess, setConfigSuccess] = useState<string | null>(null);

  // Firmware update state
  const [isUpdatingFirmware, setIsUpdatingFirmware] = useState<boolean>(false);
  const [firmwareResult, setFirmwareResult] = useState<{ success: boolean; output: string } | null>(null);
  
  // Refresh button ACK state
  const [isRefreshing, setIsRefreshing] = useState<boolean>(false);
  const [refreshSuccess, setRefreshSuccess] = useState<boolean>(false);

  const isMountedRef = useRef<boolean>(true);

  const fetchStatus = useCallback(async () => {
    try {
      const res = await fetch(`${API}/api/settings/decklink/status`);
      if (res.ok) {
        const data = await res.json();
        if (isMountedRef.current) {
          setStatus(data);
          setErrorMsg(null);
        }
      } else {
        const err = await res.json().catch(() => ({}));
        if (isMountedRef.current) {
          setErrorMsg(err.detail || 'Error loading DeckLink status');
        }
      }
    } catch (e: any) {
      if (isMountedRef.current) {
        setErrorMsg(e.message || 'Network error connecting to backend');
      }
    } finally {
      if (isMountedRef.current) {
        setLoading(false);
      }
    }
  }, [API]);

  const handleManualRefresh = async () => {
    setIsRefreshing(true);
    setRefreshSuccess(false);
    await fetchStatus();
    if (isMountedRef.current) {
      setIsRefreshing(false);
      setRefreshSuccess(true);
      setTimeout(() => {
        if (isMountedRef.current) setRefreshSuccess(false);
      }, 1000);
    }
  };

  useEffect(() => {
    isMountedRef.current = true;
    fetchStatus();

    return () => {
      isMountedRef.current = false;
    };
  }, [fetchStatus]);

  const handleCloseConfig = () => {
    setConfiguringDevice(null);
    setConfigError(null);
    setConfigSuccess(null);
  };

  const handleOpenConfig = (device: DecklinkSubDevice) => {
    setConfiguringDevice(device);
    const activeProfileCode =
      device.available_profiles?.find((p) => p.is_active)?.code || device.profile_code || '';
    setConfigProfile(activeProfileCode);
    setConfigDuplex(device.duplex_mode === 'full' ? 'full' : 'half');
    setConfigVideoInputConn(device.current_video_input_connection || 'auto');
    setConfigDefaultMode(0);
    setConfigError(null);
    setConfigSuccess(null);
  };

  const handleSaveConfig = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!configuringDevice) return;

    setIsSavingConfig(true);
    setConfigError(null);
    setConfigSuccess(null);

    try {
      const payload: Record<string, string | number | undefined> = {
        default_mode: configDefaultMode || undefined,
      };
      if (hasConfigurableProfiles(configuringDevice) && configProfile) {
        payload.profile = configProfile;
      } else if (hasLegacyConfigurableDuplex(configuringDevice)) {
        payload.duplex = configDuplex;
      }
      if (configVideoInputConn && configVideoInputConn !== 'auto') {
        payload.video_input_connection = configVideoInputConn;
      }

      const res = await fetch(`${API}/api/settings/decklink/${configuringDevice.persistent_id || configuringDevice.index}/configure`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });

      const data = await res.json();
      if (res.ok && data.success !== false) {
        setConfigSuccess(t('settings.decklink.configAppliedSuccess', 'Configuration applied successfully'));
        await fetchStatus();
        setTimeout(() => {
          if (isMountedRef.current) handleCloseConfig();
        }, 400);
      } else {
        setConfigError(data.detail || data.error || 'Failed to apply configuration');
      }
    } catch (err: any) {
      setConfigError(err.message || 'Network error applying configuration');
    } finally {
      if (isMountedRef.current) setIsSavingConfig(false);
    }
  };

  const handleFirmwareUpdate = async (deviceIdx: number) => {
    if (!window.confirm(t('settings.decklink.confirmFirmwareUpdate', 'Are you sure you want to update the firmware on this DeckLink card? Do not power off the machine during the update.'))) {
      return;
    }

    setIsUpdatingFirmware(true);
    setFirmwareResult(null);

    try {
      const res = await fetch(`${API}/api/settings/decklink/${deviceIdx}/firmware-update`, {
        method: 'POST',
      });
      const data = await res.json();
      setFirmwareResult({
        success: res.ok && data.success,
        output: data.output || data.detail || (res.ok ? 'Update completed' : 'Update failed'),
      });
      await fetchStatus();
    } catch (e: any) {
      setFirmwareResult({
        success: false,
        output: e.message || 'Network error during firmware update',
      });
    } finally {
      if (isMountedRef.current) setIsUpdatingFirmware(false);
    }
  };

  const physicalCards: PhysicalDecklinkCard[] = React.useMemo(() => {
    if (!status?.devices || status.devices.length === 0) return [];

    const map = new Map<string, PhysicalDecklinkCard>();
    status.devices.forEach((dev) => {
      const cardKey = dev.card_group_id
        ? String(dev.card_group_id)
        : dev.device_group_id && dev.device_group_id > 0
        ? `grp_${dev.device_group_id}`
        : dev.topological_id > 255
        ? `topo_${Math.floor(dev.topological_id / 256)}`
        : dev.model_name || dev.display_name || `card_${dev.index}`;

      if (!map.has(cardKey)) {
        const idxInList = map.size;
        const modelName = dev.model_name || dev.display_name || 'DeckLink Card';
        map.set(cardKey, {
          id: cardKey,
          physical_index: dev.physical_index ?? idxInList,
          model_name: modelName,
          card_label: dev.card_label || modelName,
          display_name: (dev.display_name || modelName).replace(/\s*\(\d+\)$/, '').trim(),
          channels: [],
        });
      }
      map.get(cardKey)!.channels.push(dev);
    });

    const list = Array.from(map.values());
    const modelTotals: Record<string, number> = {};
    list.forEach((c) => {
      modelTotals[c.model_name] = (modelTotals[c.model_name] || 0) + 1;
    });
    const modelSeen: Record<string, number> = {};
    list.forEach((c) => {
      modelSeen[c.model_name] = (modelSeen[c.model_name] || 0) + 1;
      if (modelTotals[c.model_name] > 1 && !/#\d+$/.test(c.card_label)) {
        c.card_label = `${c.model_name} #${modelSeen[c.model_name]}`;
      }
    });

    return list;
  }, [status?.devices]);

  const currentCard = physicalCards[selectedCardIdx] || physicalCards[0] || null;
  const currentChannels = currentCard?.channels || [];
  const activeChannel = currentChannels[selectedChannelIdx] || currentChannels[0] || null;
  const totalChannelsCount = status?.devices?.length || 0;

  // Helper version text sanitation
  const cleanHelperVer = status?.helper_version
    ? status.helper_version.split('\n')[0].trim()
    : null;

  if (loading && !status) {
    return (
      <div className="glass-card p-8 text-center bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-2xl">
        <span className="w-8 h-8 border-2 border-brand-orange border-t-transparent rounded-full animate-spin inline-block mb-3" />
        <p className="text-xs text-text-secondary font-mono uppercase tracking-widest">{t('common.processing', 'Loading...')}</p>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* ── HEADER & COMPATIBILITY BANNER ────────────────────────────────────────── */}
      <div className="glass-card p-4 md:p-5 bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-2xl shadow-lg relative overflow-hidden">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-black tracking-wider uppercase text-[var(--text-primary)] flex items-center gap-2">
              <span className="text-lg">🎛️</span>
              <span>{t('settings.decklink.title', 'BLACKMAGIC DECKLINK HARDWARE CONTROL')}</span>
            </h2>
            <p className="text-[11px] text-text-secondary mt-0.5">
              {t('settings.decklink.subtitle', 'Headless SDI/HDMI connector mapping, live signal telemetry, and firmware management')}
            </p>
          </div>

          <div className="flex items-center gap-3 shrink-0">
            <button
              onClick={handleManualRefresh}
              disabled={isRefreshing}
              className={`px-3 py-1.5 rounded-xl border text-xs font-bold transition-all flex items-center gap-1.5 cursor-pointer shadow-sm disabled:opacity-50 ${
                refreshSuccess
                  ? 'bg-brand-lime/20 border-brand-lime text-brand-lime scale-105'
                  : 'bg-[var(--input-bg)] border-[var(--glass-border)] text-text-secondary hover:text-[var(--text-primary)] hover:border-brand-lime'
              }`}
              title={t('common.refresh', 'Refresh')}
            >
              <span className={isRefreshing ? 'inline-block animate-spin' : ''}>
                {refreshSuccess ? '✓' : '🔄'}
              </span>
              <span>{refreshSuccess ? t('common.updated', 'Updated!') : t('common.refresh', 'Refresh')}</span>
            </button>
          </div>
        </div>

        {/* Global Error Banner */}
        {errorMsg && (
          <div className="mt-3 p-2.5 bg-red-500/15 border border-red-500/30 rounded-xl text-red-400 text-xs font-bold flex items-center justify-between">
            <span>⚠️ {errorMsg}</span>
            <button onClick={() => setErrorMsg(null)} className="text-red-400 font-bold ml-2">✕</button>
          </div>
        )}

        {/* Dedicated Multiline Key: Value Telemetry Flow */}
        <div className="mt-3.5 pt-2.5 border-t border-[var(--glass-border)] space-y-1.5 text-xs font-mono">
          {/* Row 1: Kernel Driver */}
          <div className="flex items-center gap-2 py-0.5">
            <span className="text-text-secondary font-bold">
              {t('settings.decklink.kernelDriver', 'Kernel Driver (OS)')}:
            </span>
            <span className={`font-bold text-xs flex items-center gap-1.5 ${status?.driver_installed ? 'text-emerald-400' : 'text-red-400'}`}>
              <span className="shrink-0">{status?.driver_installed ? '🟢' : '🔴'}</span>
              <span>{status?.driver_installed ? `desktopvideo v${status.driver_version}` : t('settings.decklink.driverNotInstalled', 'desktopvideo not installed')}</span>
            </span>
          </div>

          {/* Row 2: Active Helper Tool */}
          <div className="flex items-center gap-2 py-0.5">
            <span className="text-text-secondary font-bold">
              {t('settings.decklink.activeHelper', 'Active Helper Tool')}:
            </span>
            <div className="flex items-center gap-2">
              <span className={`font-bold text-xs flex items-center gap-1.5 ${status?.helper_available ? 'text-emerald-400' : 'text-amber-400'}`}>
                <span className="shrink-0">{status?.helper_available ? '🟢' : '⚠️'}</span>
                <span>{cleanHelperVer || 'decklink-ctl (Pending Build)'}</span>
              </span>
              {onNavigateToForge && !status?.helper_available && (
                <button
                  onClick={onNavigateToForge}
                  className="px-2 py-0.5 bg-brand-orange text-black font-black rounded text-[9px] hover:scale-105 transition-transform cursor-pointer shrink-0"
                >
                  {t('forge.mainTitle', 'FORGE')}
                </button>
              )}
            </div>
          </div>

          {/* Row 3: Firmware Integrity */}
          <div className="flex items-center gap-2 py-0.5">
            <span className="text-text-secondary font-bold">
              {t('settings.decklink.firmwareStatus', 'Firmware Integrity')}:
            </span>
            <span className={`font-bold text-xs flex items-center gap-1.5 ${
              status?.firmware?.needs_update || (status?.unenumerated_kernel_nodes_count ?? 0) > 0
                ? 'text-amber-400'
                : 'text-emerald-400'
            }`}>
              <span className="shrink-0">
                {status?.firmware?.needs_update || (status?.unenumerated_kernel_nodes_count ?? 0) > 0 ? '⚠️' : '✅'}
              </span>
              <span>
                {status?.firmware?.needs_update
                  ? t('settings.decklink.firmwareUpdateRequired', 'Update Required')
                  : (status?.unenumerated_kernel_nodes_count ?? 0) > 0
                  ? t('settings.decklink.firmwareMismatchDetected', 'Kernel Device Hidden (Possible Firmware Mismatch)')
                  : t('settings.decklink.firmwareUpToDate', 'Up to Date')}
              </span>
            </span>
          </div>

          {/* Row 4: Active Sub-Devices Channels */}
          <div className="flex items-center gap-2 py-0.5">
            <span className="text-text-secondary font-bold">
              {t('settings.decklink.detectedSubDevices', 'Active Channels')}:
            </span>
            <span className="font-bold text-brand-lime text-xs flex items-center gap-1.5">
              <span className="shrink-0">🎛️</span>
              <span>{totalChannelsCount} {totalChannelsCount === 1 ? 'Channel' : 'Channels'} ({physicalCards.length} {physicalCards.length === 1 ? 'Physical Card' : 'Physical Cards'})</span>
            </span>
          </div>
        </div>

        {/* Firmware Warning Notice */}
        {status?.firmware?.needs_update && (
          <div className="mt-3 p-3 bg-amber-500/15 border border-amber-500/40 rounded-xl text-amber-300 text-xs flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3 animate-pulse">
            <div>
              <p className="font-bold flex items-center gap-1.5">
                <span>⚠️</span> {t('settings.decklink.firmwareAlertTitle', 'Firmware Update Required on Hardware')}
              </p>
              <p className="text-[11px] text-amber-200/80 mt-0.5">
                {t('settings.decklink.firmwareAlertSubtitle', 'One or more DeckLink cards require a firmware update to maintain compatibility with the host driver.')}
              </p>
            </div>
            {canManage && (
              <button
                onClick={() => handleFirmwareUpdate(currentCard?.physical_index ?? selectedCardIdx)}
                disabled={isUpdatingFirmware}
                className="px-4 py-2 bg-amber-500 hover:bg-amber-400 text-black font-black text-xs rounded-xl transition-all cursor-pointer disabled:opacity-50 shrink-0"
              >
                {isUpdatingFirmware ? t('common.processing', 'Updating...') : t('settings.decklink.updateFirmwareBtn', 'Update Firmware Now')}
              </button>
            )}
          </div>
        )}

        {/* Unenumerated Kernel Nodes Warning */}
        {(status?.unenumerated_kernel_nodes_count ?? 0) > 0 && (
          <div className="mt-3 p-3 bg-amber-500/15 border border-amber-500/40 rounded-xl text-[var(--text-primary)] text-xs space-y-1">
            <p className="font-bold flex items-center gap-1.5 text-amber-400">
              <span>⚠️</span>
              <span>
                {t('settings.decklink.unenumeratedNodesTitle', '{{count}} Blackmagic kernel device node(s) not enumerated by the SDK', {
                  count: status?.unenumerated_kernel_nodes_count ?? 0,
                })}
              </span>
            </p>
            <p className="text-[11px] text-[var(--text-secondary)] leading-relaxed">
              {t('settings.decklink.unenumeratedNodesDesc', 'The kernel driver created /dev/blackmagic/* nodes that decklink-ctl cannot open. This usually indicates a firmware version mismatch or driver incompatibility. Check "dmesg | grep -i blackmagic" and update the card firmware if needed.')}
            </p>
            {status?.kernel_device_nodes && status.kernel_device_nodes.length > 0 && (
              <p className="text-[11px] font-mono text-[var(--text-secondary)]">
                {t('settings.decklink.kernelNodesLabel', 'Detected kernel nodes')}: <strong className="text-[var(--text-primary)]">{status.kernel_device_nodes.join(', ')}</strong>
              </p>
            )}
          </div>
        )}

        {/* Firmware Result Box */}
        {firmwareResult && (
          <div className={`mt-3 p-3 rounded-xl border text-xs font-mono whitespace-pre-wrap ${
            firmwareResult.success ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-300' : 'bg-red-500/10 border-red-500/30 text-red-300'
          }`}>
            <div className="flex justify-between items-center mb-1 font-bold">
              <span>{firmwareResult.success ? '✅ Firmware Update Result' : '❌ Firmware Update Error'}</span>
              <button onClick={() => setFirmwareResult(null)} className="cursor-pointer font-bold">✕</button>
            </div>
            {firmwareResult.output}
          </div>
        )}
      </div>

      {/* ── CARD 2: HARDWARE CARDS & CONNECTOR CAROUSEL ────────────────────────────── */}
      {physicalCards.length === 0 ? (
        <div className="glass-card p-12 text-center bg-[var(--bg-card)] border border-dashed border-[var(--glass-border)] rounded-2xl">
          <span className="text-3xl mb-2 block">🎛️</span>
          <h3 className="text-sm font-bold uppercase tracking-wider text-[var(--text-primary)]">
            {t('settings.decklink.noDevicesFound', 'No Blackmagic DeckLink Cards Detected')}
          </h3>
          <p className="text-xs text-text-secondary mt-1 max-w-md mx-auto">
            {t('settings.decklink.noDevicesFoundDesc', 'Make sure your PCIe DeckLink card is seated properly and that the Linux kernel driver (bmd-io / desktopvideo) is installed and loaded.')}
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          {/* Card Device Selector Bar */}
          <div className="flex flex-wrap items-center justify-between gap-4 bg-[var(--input-bg)]/70 p-2.5 md:p-3 rounded-2xl border border-[var(--glass-border)]">
            <div className="flex items-center gap-3">
              <span className="text-xs font-bold uppercase tracking-wider text-text-secondary">
                {t('settings.decklink.selectCard', 'Physical Card:')}
              </span>
              <SearchableSelect
                accent="lime"
                wrapLabels
                maxDropdownWidth={440}
                className="min-w-[220px]"
                buttonClassName="!bg-[var(--bg-card)] rounded-xl px-3 py-1.5 font-bold font-mono"
                value={String(selectedCardIdx)}
                onChange={(val) => {
                  setSelectedCardIdx(Number(val));
                  setSelectedChannelIdx(0);
                }}
                options={physicalCards.map((c, idx) => ({
                  value: String(idx),
                  label: `[${idx + 1}] ${c.card_label || c.display_name} (${c.channels.length} ${c.channels.length === 1 ? 'Channel' : 'Channels'})`,
                }))}
              />
            </div>

            {activeChannel && (
              <div className="flex items-center gap-3 font-mono text-[11px] text-text-secondary">
                <span>Persistent ID: <strong className="text-brand-lime">{activeChannel.persistent_id || activeChannel.index}</strong></span>
                {activeChannel.topological_id > 0 && (
                  <span className="hidden sm:inline">Topo ID: <strong className="text-[var(--text-primary)]">{activeChannel.topological_id}</strong></span>
                )}
              </div>
            )}
          </div>

          {/* Sub-Devices / Channels Pagination Pills (if > 1 channel) */}
          {currentChannels.length > 1 && (
            <div className="flex items-center justify-between gap-2 px-1">
              <div className="flex items-center gap-1.5 overflow-x-auto py-1">
                {currentChannels.map((dev, idx) => {
                  const isActive = idx === selectedChannelIdx;
                  const isLocked = dev.signal_locked;
                  const isInactiveChannel = Boolean(dev.is_inactive || dev.duplex_mode === 'inactive');
                  return (
                    <button
                      key={dev.persistent_id || idx}
                      onClick={() => setSelectedChannelIdx(idx)}
                      className={`px-3 py-1 rounded-xl text-xs font-mono font-bold transition-all flex items-center gap-1.5 cursor-pointer shrink-0 border ${
                        isActive
                          ? 'bg-brand-lime text-black border-brand-lime shadow-md scale-105'
                          : isInactiveChannel
                          ? 'bg-[var(--input-bg)]/50 hover:bg-[var(--bg-card)] text-text-secondary/70 border-dashed border-[var(--glass-border)]'
                          : 'bg-[var(--input-bg)] hover:bg-[var(--bg-card)] text-text-secondary hover:text-[var(--text-primary)] border-[var(--glass-border)]'
                      }`}
                      title={dev.connector_mapping || undefined}
                    >
                      <span className="text-[9px]">{isInactiveChannel ? '⛔' : isLocked ? '🟢' : '⚫'}</span>
                      <span>{t('settings.decklink.channelLabel', 'Channel')} #{dev.sub_device_index + 1}</span>
                      <span className="text-[9px] opacity-75">
                        ({isInactiveChannel ? t('settings.decklink.inactiveShort', 'INACTIVE') : dev.duplex_mode.toUpperCase()})
                      </span>
                    </button>
                  );
                })}
              </div>

              <div className="text-xs font-mono font-bold text-text-secondary shrink-0 hidden sm:block">
                {t('settings.decklink.channelCounter', 'Channel {{current}} of {{total}}', {
                  current: (selectedChannelIdx % currentChannels.length) + 1,
                  total: currentChannels.length,
                })}
              </div>
            </div>
          )}

          {/* Carousel Layout: Lateral Controls & Compact Central Card */}
          {activeChannel && (() => {
            const isLocked = activeChannel.signal_locked;
            const isInactiveChannel = Boolean(activeChannel.is_inactive || activeChannel.duplex_mode === 'inactive');
            const isOutput = !isInactiveChannel && activeChannel.video_output_connections > 0 && activeChannel.video_input_connections === 0;
            const hasActiveProcesses = activeChannel.active_processes && activeChannel.active_processes.length > 0;
            const ioCapabilitiesText = isInactiveChannel
              ? t('settings.decklink.ioInactive', 'Inactive (Unmapped)')
              : [
                  activeChannel.supports_capture ?? activeChannel.video_input_connections > 0
                    ? t('settings.decklink.ioCapture', 'Capture (RX)')
                    : null,
                  activeChannel.supports_playback ?? activeChannel.video_output_connections > 0
                    ? t('settings.decklink.ioPlayout', 'Playout (TX)')
                    : null,
                ]
                  .filter(Boolean)
                  .join(' / ') || 'General SDI/HDMI';

            const cleanMode = (activeChannel.detected_mode || '').trim();
            const hasValidMode = cleanMode && !cleanMode.toLowerCase().includes('unknown') && !cleanMode.toLowerCase().includes('auto');
            const displayFormat = isLocked && hasValidMode
              ? cleanMode
              : isLocked
              ? t('settings.decklink.autoDetecting', 'Auto / Detecting')
              : t('settings.decklink.noSignal', 'NO SIGNAL');

            const cleanPixel = (activeChannel.detected_pixel_format || '').trim();
            const hasValidPixel = cleanPixel && !cleanPixel.toLowerCase().includes('unknown') && !cleanPixel.toLowerCase().includes('auto');
            const displayColorspace = isLocked && hasValidPixel
              ? cleanPixel
              : isLocked
              ? 'Auto'
              : '—';

            const canConfigureChannel = hasConfigurablePortOptions(activeChannel);

            const duplexSubtitle = activeChannel.duplex_mode === 'half'
              ? t('settings.decklink.duplexHalfSubtitle', 'Half-Duplex mode: dedicated capture/playback channel')
              : activeChannel.duplex_mode === 'full'
              ? t('settings.decklink.duplexFullSubtitle', 'Full-Duplex mode: paired bidirectional hardware link')
              : activeChannel.duplex_mode === 'simplex'
              ? (
                  activeChannel.supports_playback && !activeChannel.supports_capture
                    ? t('settings.decklink.duplexSimplexPlaybackSubtitle', 'Simplex mode: dedicated playback-only output')
                    : activeChannel.supports_capture && !activeChannel.supports_playback
                    ? t('settings.decklink.duplexSimplexCaptureSubtitle', 'Simplex mode: dedicated capture-only input')
                    : t('settings.decklink.duplexSimplexSubtitle', 'Simplex mode: dedicated single-direction channel')
                )
              : t('settings.decklink.duplexInactiveSubtitle', 'Inactive mode: port disabled / low power');

            return (
              <div className="relative flex items-center justify-center gap-2.5 md:gap-4">
                {/* Left Carousel Arrow (Only rendered when > 1 channel) */}
                {currentChannels.length > 1 && (
                  <button
                    onClick={() => setSelectedChannelIdx(prev => (prev > 0 ? prev - 1 : currentChannels.length - 1))}
                    className="w-9 h-9 md:w-11 md:h-11 rounded-2xl bg-[var(--input-bg)] hover:bg-brand-lime/20 border border-[var(--glass-border)] hover:border-brand-lime/40 text-[var(--text-primary)] hover:text-brand-lime font-black text-lg flex items-center justify-center transition-all cursor-pointer shadow-lg shrink-0"
                    title={t('settings.decklink.prevChannel', 'Previous Channel')}
                  >
                    ‹
                  </button>
                )}

                {/* Central Wide Detailed Card (Compact & Clean) */}
                <div className="glass-card p-4 md:p-5 rounded-2xl bg-[var(--bg-card)] border border-brand-lime/30 shadow-xl flex-1 max-w-3xl space-y-3.5">
                  {/* Card Header: Channel title, Duplex subtitle & Configure action */}
                  <div className="flex items-center justify-between pb-2.5 border-b border-[var(--glass-border)] gap-3">
                    <div className="flex items-center gap-2.5 min-w-0">
                      <span className="text-xl shrink-0">{isInactiveChannel ? '⛔' : isOutput ? '🔵' : isLocked ? '🟢' : '⚫'}</span>
                      <div className="min-w-0">
                        <h4 className="text-sm md:text-base font-mono font-bold text-[var(--text-primary)] leading-tight flex flex-wrap items-center gap-2">
                          <span>{activeChannel.display_name || `${t('settings.decklink.channelLabel', 'Channel')} #${activeChannel.sub_device_index + 1}`}</span>
                          {activeChannel.profile_code && (
                            <span className="text-[10px] px-2 py-0.5 rounded bg-[var(--input-bg)] border border-[var(--glass-border)] text-brand-lime font-mono">
                              {activeChannel.profile_code}
                            </span>
                          )}
                        </h4>
                        <p className="text-[11px] text-text-secondary font-mono truncate" title={duplexSubtitle}>
                          {duplexSubtitle}
                        </p>
                      </div>
                    </div>

                    {canManage && (
                      canConfigureChannel ? (
                        <button
                          onClick={() => handleOpenConfig(activeChannel)}
                          className="px-3.5 py-1.5 rounded-xl bg-brand-lime hover:bg-brand-lime/80 text-black font-black text-xs font-mono transition-all flex items-center gap-1.5 cursor-pointer shadow-md hover:scale-105 shrink-0"
                          title={t('settings.decklink.configurePort', 'Configure Port')}
                        >
                          <span className="text-sm">⚙️</span>
                          <span>{t('settings.decklink.configurePort', 'Configure Port')}</span>
                        </button>
                      ) : (
                        <span
                          className="px-3 py-1.5 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)] text-[var(--text-secondary)] font-bold text-[11px] font-mono shrink-0"
                          title={t('settings.decklink.noConfigurableOptionsHint', 'This DeckLink model uses fixed hardware routing with no configurable port options.')}
                        >
                          {t('settings.decklink.fixedPortBadge', 'Fixed Hardware Port')}
                        </span>
                      )
                    )}
                  </div>

                  {isInactiveChannel && (
                    <div className="p-2.5 rounded-xl bg-amber-500/10 border border-amber-500/30 text-[11px] text-[var(--text-primary)] flex items-start gap-2">
                      <span className="shrink-0">ℹ️</span>
                      <span className="text-[var(--text-secondary)] leading-relaxed">
                        {t('settings.decklink.inactiveChannelHint', 'This logical sub-device is inactive because its paired port is currently operating in Full Duplex mode. Click "Configure Port" and switch the pair profile to Half Duplex to activate independent SDI ports.')}
                      </span>
                    </div>
                  )}

                  {/* Card Body: 2 Wide Columns */}
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                    {/* Left Column: Live Signal Telemetry & Connectors */}
                    <div className="bg-[var(--input-bg)] p-3 rounded-xl border border-[var(--glass-border)] space-y-1.5 font-mono text-xs">
                      <div className="text-[9px] font-bold text-text-secondary uppercase tracking-wider pb-1 border-b border-[var(--glass-border)]/50">
                        {t('settings.decklink.signalStatus', 'Signal')} & Hardware Matrix
                      </div>

                      <div className="flex items-center gap-2 py-0.5">
                        <span className="text-text-secondary font-bold shrink-0 text-[11px]">
                          {t('settings.decklink.signalStatus', 'Signal')}:
                        </span>
                        <span className={`font-bold text-xs flex items-center gap-1.5 ${
                          isLocked ? 'text-emerald-400 animate-pulse' : 'text-text-secondary/70'
                        }`}>
                          <span>{isLocked ? '●' : '○'}</span>
                          <span>{isLocked ? t('settings.decklink.signalLocked', 'LOCKED') : t('settings.decklink.noSignal', 'NO SIGNAL')}</span>
                        </span>
                      </div>

                      <div className="flex items-center gap-2 py-0.5">
                        <span className="text-text-secondary font-bold shrink-0 text-[11px]">
                          {t('settings.decklink.format', 'Format')}:
                        </span>
                        <span className="font-bold text-xs text-[var(--text-primary)]">
                          {displayFormat}
                        </span>
                      </div>

                      <div className="flex items-center gap-2 py-0.5">
                        <span className="text-text-secondary font-bold shrink-0 text-[11px]">
                          {t('settings.decklink.pixelFormat', 'Colorspace')}:
                        </span>
                        <span className="font-bold text-xs text-text-secondary">
                          {displayColorspace}
                        </span>
                      </div>

                      {activeChannel.connector_mapping && (
                        <div className="flex items-center gap-2 py-0.5">
                          <span className="text-text-secondary font-bold shrink-0 text-[11px]">
                            {t('settings.decklink.connectorMapLabel', 'Connector Map')}:
                          </span>
                          <span className="font-bold text-xs text-brand-lime">
                            {activeChannel.connector_mapping}
                          </span>
                        </div>
                      )}

                      <div className="flex items-center gap-2 py-0.5">
                        <span className="text-text-secondary font-bold shrink-0 text-[11px]">
                          {t('settings.decklink.connectionsLabel', 'Connections')}:
                        </span>
                        <span className="font-bold text-xs text-[var(--text-primary)]">
                          {ioCapabilitiesText}
                        </span>
                      </div>

                      <div className="flex items-center gap-2 py-0.5">
                        <span className="text-text-secondary font-bold shrink-0 text-[11px]">
                          {t('settings.decklink.keyingLabel', 'Internal Keying')}:
                        </span>
                        <span className="font-bold text-xs text-text-secondary">
                          {activeChannel.supports_internal_keying ? '✅ Supported' : '— Not Supported'}
                        </span>
                      </div>
                    </div>

                    {/* Right Column: Assigned FFmpeg Services */}
                    <div className="bg-[var(--input-bg)] p-3 rounded-xl border border-[var(--glass-border)] space-y-1.5 font-mono text-xs flex flex-col justify-start">
                      <div className="text-[9px] font-bold text-text-secondary uppercase tracking-wider pb-1 border-b border-[var(--glass-border)]/50">
                        {t('settings.decklink.assignedProcesses', 'Assigned Services')}
                      </div>

                      {hasActiveProcesses ? (
                        <div className="flex flex-wrap gap-1.5 pt-0.5">
                          {activeChannel.active_processes!.map((proc) => (
                            <span
                              key={proc.process_id}
                              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-brand-lime/15 border border-brand-lime/30 text-xs font-mono font-bold text-[var(--text-primary)] shadow-sm"
                              title={`Process #${proc.process_id} (${proc.status})`}
                            >
                              <span className="w-1.5 h-1.5 rounded-full bg-brand-lime animate-pulse shrink-0" />
                              <span>#{proc.process_id} {proc.name}</span>
                              <span className="text-[9px] uppercase text-brand-lime font-mono shrink-0">[{proc.direction}]</span>
                            </span>
                          ))}
                        </div>
                      ) : (
                        <div className="p-3 rounded-xl bg-[var(--bg-card)]/50 border border-dashed border-[var(--glass-border)] text-text-secondary/60 text-[11px] italic text-center my-auto">
                          {t('settings.decklink.noProcessesAssigned', 'No active services assigned')}
                        </div>
                      )}
                    </div>
                  </div>
                </div>

                {/* Right Carousel Arrow (Only rendered when > 1 channel) */}
                {currentChannels.length > 1 && (
                  <button
                    onClick={() => setSelectedChannelIdx(prev => (prev < currentChannels.length - 1 ? prev + 1 : 0))}
                    className="w-9 h-9 md:w-11 md:h-11 rounded-2xl bg-[var(--input-bg)] hover:bg-brand-lime/20 border border-[var(--glass-border)] hover:border-brand-lime/40 text-[var(--text-primary)] hover:text-brand-lime font-black text-lg flex items-center justify-center transition-all cursor-pointer shadow-lg shrink-0"
                    title={t('settings.decklink.nextChannel', 'Next Channel')}
                  >
                    ›
                  </button>
                )}
              </div>
            );
          })()}
        </div>
      )}

      {/* ── PORT CONFIGURATION MODAL ────────────────────────────────────────────── */}
      {configuringDevice && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/75 backdrop-blur-sm animate-in fade-in duration-150">
          <div className="w-full max-w-lg p-6 bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-3xl shadow-2xl space-y-4">
            <div className="flex items-center justify-between border-b border-[var(--glass-border)] pb-3">
              <h3 className="text-sm font-black uppercase tracking-wider text-[var(--text-primary)] flex items-center gap-2">
                <span>⚙️</span>
                <span>{t('settings.decklink.configTitle', 'Configure Port')} — {configuringDevice.display_name}</span>
              </h3>
              <button
                onClick={handleCloseConfig}
                className="w-7 h-7 rounded-full bg-[var(--input-bg)] hover:bg-brand-lime/10 text-text-secondary hover:text-[var(--text-primary)] flex items-center justify-center font-bold text-xs cursor-pointer"
              >
                ✕
              </button>
            </div>

            {configError && (
              <div className="p-3 bg-red-500/15 border border-red-500/30 rounded-xl text-red-400 text-xs font-bold">
                ⚠️ {configError}
              </div>
            )}

            {configSuccess && (
              <div className="p-3 bg-emerald-500/15 border border-emerald-500/30 rounded-xl text-emerald-400 text-xs font-bold">
                ✅ {configSuccess}
              </div>
            )}

            <form onSubmit={handleSaveConfig} className="space-y-4 text-xs">
              {/* Video Input Connector Selector (for cards with video inputs like Mini Recorder, Intensity Pro, etc.) */}
              {configuringDevice.video_input_connections > 0 && (
                <div>
                  <label className="block text-[10px] font-bold text-text-secondary uppercase tracking-wider mb-1">
                    {t('settings.decklink.videoInputConnLabel', 'Video Input Connection')}
                  </label>
                  <select
                    value={configVideoInputConn}
                    onChange={(e) => setConfigVideoInputConn(e.target.value)}
                    className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] text-[var(--text-primary)] rounded-xl p-2.5 font-bold focus:border-brand-lime outline-none cursor-pointer"
                  >
                    <option value="auto">{t('settings.decklink.autoDefault', 'Automatic / Hardware Default')}</option>
                    {(configuringDevice.video_input_connections & 1) !== 0 && (
                      <option value="sdi">SDI</option>
                    )}
                    {(configuringDevice.video_input_connections & 2) !== 0 && (
                      <option value="hdmi">HDMI</option>
                    )}
                    {(configuringDevice.video_input_connections & 4) !== 0 && (
                      <option value="optical_sdi">Optical SDI</option>
                    )}
                    {(configuringDevice.video_input_connections & 8) !== 0 && (
                      <option value="component">Component (YPbPr)</option>
                    )}
                    {(configuringDevice.video_input_connections & 16) !== 0 && (
                      <option value="composite">Composite (CVBS)</option>
                    )}
                    {(configuringDevice.video_input_connections & 32) !== 0 && (
                      <option value="svideo">S-Video (Y/C)</option>
                    )}
                  </select>
                  <p className="text-[10px] text-text-secondary mt-1">
                    {t('settings.decklink.videoInputConnHint', 'Select the active physical video input connector for capture.')}
                  </p>
                </div>
              )}

              {/* Profile / Duplex Mode Selector (for dense multi-subdevice cards) */}
              {hasConfigurableProfiles(configuringDevice) ? (
                <div>
                  <label className="block text-[10px] font-bold text-text-secondary uppercase tracking-wider mb-1">
                    {t('settings.decklink.hardwareProfileLabel', 'Hardware Profile (Paired SDI Connectors)')}
                  </label>
                  <select
                    value={configProfile}
                    onChange={(e) => setConfigProfile(e.target.value)}
                    className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] text-[var(--text-primary)] rounded-xl p-2.5 font-bold focus:border-brand-lime outline-none cursor-pointer"
                  >
                    {configuringDevice.available_profiles!.map((prof) => (
                      <option key={prof.profile_id} value={prof.code || String(prof.profile_id)}>
                        {getProfileDisplayLabel(prof.code, prof.duplex_mode, t)}
                      </option>
                    ))}
                  </select>
                  <p className="text-[10px] text-text-secondary mt-1">
                    {t('settings.decklink.duplexHint', 'On dense cards like DeckLink Duo 2 / Quad 2, Half Duplex allows treating each BNC as an independent capture/playback stream.')}
                  </p>
                </div>
              ) : hasLegacyConfigurableDuplex(configuringDevice) ? (
                <div className="space-y-2">
                  {status?.helper_supports_profiles === false && configuringDevice.num_sub_devices > 1 && (
                    <div className="p-2.5 rounded-xl bg-amber-500/10 border border-amber-500/30 text-[11px] text-[var(--text-secondary)] flex items-center justify-between gap-2">
                      <span>
                        ⚠️ {t('settings.decklink.helperUpgradeNotice', 'Recompile DeckLink Tools in Forge to enable IDeckLinkProfileManager pair switching on Duo 2 / Quad 2 cards.')}
                      </span>
                      {onNavigateToForge && (
                        <button
                          type="button"
                          onClick={onNavigateToForge}
                          className="px-2 py-0.5 rounded bg-brand-orange text-black font-black text-[9px] shrink-0 cursor-pointer"
                        >
                          {t('forge.mainTitle', 'FORGE')}
                        </button>
                      )}
                    </div>
                  )}
                  <label className="block text-[10px] font-bold text-text-secondary uppercase tracking-wider mb-1">
                    {t('settings.decklink.duplexModeLabel', 'Duplex Mode (Connector Mapping)')}
                  </label>
                  <select
                    value={configDuplex}
                    onChange={(e) => setConfigDuplex(e.target.value)}
                    className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] text-[var(--text-primary)] rounded-xl p-2.5 font-bold focus:border-brand-lime outline-none cursor-pointer"
                  >
                    <option value="half">{t('settings.decklink.duplexHalf', 'Half Duplex (Independent Individual SDI Channels)')}</option>
                    {configuringDevice.supports_full_duplex && (
                      <option value="full">{t('settings.decklink.duplexFull', 'Full Duplex (Paired Bidirectional In/Out Link)')}</option>
                    )}
                  </select>
                  <p className="text-[10px] text-text-secondary mt-1">
                    {t('settings.decklink.duplexHint', 'On dense cards like DeckLink Duo 2 / Quad 2, Half Duplex allows treating each BNC as an independent capture/playback stream.')}
                  </p>
                </div>
              ) : null}

              {!hasConfigurablePortOptions(configuringDevice) && (
                  <div className="p-3 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)] text-[11px] text-[var(--text-secondary)] leading-relaxed">
                    {t('settings.decklink.noConfigurableOptionsHint', 'This DeckLink model uses fixed hardware routing with no configurable port options.')}
                  </div>
                )}

              {/* Action Buttons */}
              <div className="flex items-center justify-end gap-3 pt-2 border-t border-[var(--glass-border)]">
                <button
                  type="button"
                  onClick={handleCloseConfig}
                  className="px-4 py-2 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)] text-text-secondary hover:text-[var(--text-primary)] font-bold transition-all cursor-pointer"
                >
                  {t('common.cancel', 'Cancel')}
                </button>
                {hasConfigurablePortOptions(configuringDevice) && (
                  <button
                    type="submit"
                    disabled={isSavingConfig}
                    className="px-5 py-2 rounded-xl bg-brand-lime hover:bg-brand-lime/90 text-black font-black shadow-lg transition-all cursor-pointer disabled:opacity-50"
                  >
                    {isSavingConfig ? t('common.processing', 'Saving...') : t('common.saveChanges', 'Apply Configuration')}
                  </button>
                )}
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
