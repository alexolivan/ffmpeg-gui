import React, { useState, useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { PlusIcon, TrashIcon } from '../Icons';
import { AliasField } from '../common/AliasField';
import { SearchableSelect } from '../common/SearchableSelect';
import { ServiceHaSection } from './ServiceHaSection';

export interface VirtualSinkConfig {
  id: string;
  name: string;
  channels: number;
  aes67_enabled: boolean;
  multicast_ip?: string;
  rtp_port?: number;
  sap_name?: string;
}

export interface RemoteSinkConfig {
  id: string;
  name: string;
  multicast_ip: string;
  rtp_port: number;
  channels: number;
  format: 'S24BE' | 'S16BE';
  rate?: number;
  sap_name?: string;
  origin_ip?: string;
}

export interface NetworkAuditInterface {
  name: string;
  ip: string | null;
  is_up: boolean;
  speed: number;
  ptp_support?: 'hardware' | 'software' | 'none';
  ptp_device?: string | null;
  ptp_hardware_capable: boolean;
  ptp_software_capable?: boolean;
  canonical_base_multicast_prefix?: string;
  active_ptp_master?: {
    detected: boolean;
    source_ip?: string | null;
    is_local: boolean;
  };
}

export interface NetworkAuditData {
  interfaces: NetworkAuditInterface[];
  hostname?: string;
  active_streams?: {
    service_id: number;
    service_name: string;
    sink_id: string;
    sink_name: string;
    multicast_ip: string;
    rtp_port: number;
    sap_name?: string;
  }[];
  host_ptp: {
    ptp4l_installed: boolean;
    ptp4l_bin?: string | null;
    ptp4l_running: boolean;
    active_master_detected?: boolean;
  };
}

interface PipeWireConfigFormProps {
  initialConfig?: any;
  onSubmit: (data: any) => void;
  onCancel: () => void;
  isEditing?: boolean;
  API?: string;
}

export const PipeWireConfigForm: React.FC<PipeWireConfigFormProps> = ({
  initialConfig,
  onSubmit,
  onCancel,
  isEditing = false,
  API = '',
}) => {
  const { t } = useTranslation();

  const pwCfg = initialConfig?.config?.pipewire_config || initialConfig?.pipewire_config || initialConfig?.config || {};

  // 1. Identity & Engine
  const [name, setName] = useState<string>(initialConfig?.name || 'PipeWire Master Hub');
  const [alias, setAlias] = useState<string>(initialConfig?.alias || '');
  const [buildId, setBuildId] = useState<number | null>(
    initialConfig?.ffmpeg_build_id ?? initialConfig?.config?.software_build_id ?? initialConfig?.config?.ffmpeg_build_id ?? null
  );
  const [availableBuilds, setAvailableBuilds] = useState<any[]>([]);

  // Sample Rate & Quantum
  const [sampleRate, setSampleRate] = useState<number>(Number(pwCfg.sample_rate) || 48000);
  const [quantum, setQuantum] = useState<number>(Number(pwCfg.quantum) || 1024);

  // Storage & Logging
  const [storages, setStorages] = useState<any[]>([]);
  const [logStorageId, setLogStorageId] = useState<number | null>(
    initialConfig?.log_storage_id ?? initialConfig?.config?.log_storage_id ?? null
  );

  // Lifecycle & Watchdog
  const [autoStart, setAutoStart] = useState<boolean>(
    initialConfig?.auto_start ?? initialConfig?.config?.auto_start ?? false
  );
  const [startupOrder, setStartupOrder] = useState<number>(
    initialConfig?.startup_order ?? initialConfig?.config?.startup_order ?? 1
  );
  const [startupDelay, setStartupDelay] = useState<number>(
    initialConfig?.startup_delay ?? initialConfig?.config?.startup_delay ?? 0
  );
  const [watchdogEnabled, setWatchdogEnabled] = useState<boolean>(
    initialConfig?.watchdog_enabled ?? initialConfig?.config?.watchdog_enabled !== false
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

  // Fetch available PipeWire builds from Forge and Storage volumes
  useEffect(() => {
    fetch(`${API}/builds`)
      .then((r) => (r.ok ? r.json() : []))
      .then((builds) => {
        const pwBuilds = builds.filter(
          (b: any) => b.software_type === 'pipewire' && b.status === 'ready'
        );
        setAvailableBuilds(pwBuilds);
        if (!buildId && pwBuilds.length > 0) {
          const def = pwBuilds.find((b: any) => b.is_default);
          if (def) setBuildId(def.id);
        }
      })
      .catch(() => {});

    fetch(`${API}/settings/storages`)
      .then((res) => (res.ok ? res.json() : []))
      .then((data) => {
        if (Array.isArray(data)) {
          setStorages(data);
          const logsList = data.filter((s: any) => s.type === 'logs');
          if (!logStorageId && logsList.length > 0) {
            const defLog = logsList.find((s: any) => s.is_default);
            setLogStorageId(defLog ? defLog.id : logsList[0].id);
          }
        }
      })
      .catch(() => {});
  }, [API]);

  // 2. Virtual Sinks Manager
  const defaultInitialSinks: VirtualSinkConfig[] = [
    {
      id: 'mix_bus',
      name: 'Master Mix Bus',
      channels: 2,
      aes67_enabled: false,
      multicast_ip: '239.69.1.10',
      rtp_port: 5004,
      sap_name: 'PipeWire Master Mix',
    },
  ];

  const [virtualSinks, setVirtualSinks] = useState<VirtualSinkConfig[]>(() => {
    if (Array.isArray(pwCfg.virtual_sinks) && pwCfg.virtual_sinks.length > 0) {
      return pwCfg.virtual_sinks.map((s: any) => ({
        id: String(s.id || 'sink'),
        name: String(s.name || s.id || 'Virtual Sink'),
        channels: Number(s.channels) || 2,
        aes67_enabled: Boolean(s.aes67_enabled),
        multicast_ip: s.multicast_ip || '239.69.1.10',
        rtp_port: Number(s.rtp_port) || 5004,
        sap_name: s.sap_name || `PipeWire ${s.id || 'sink'}`,
      }));
    }
    return defaultInitialSinks;
  });

  const [remoteSinks, setRemoteSinks] = useState<RemoteSinkConfig[]>(() => {
    const list = pwCfg.remote_sinks || initialConfig?.config?.remote_sinks || initialConfig?.remote_sinks;
    if (Array.isArray(list) && list.length > 0) {
      return list.map((s: any) => ({
        id: String(s.id || 'remote_sink'),
        name: String(s.name || s.id || 'Remote AoIP Sink'),
        multicast_ip: s.multicast_ip || '239.69.11.1',
        rtp_port: Number(s.rtp_port) || 5004,
        channels: Number(s.channels) || 2,
        format: s.format === 'S16BE' ? 'S16BE' : 'S24BE',
        rate: Number(s.rate) || 48000,
        sap_name: s.sap_name || '',
        origin_ip: s.origin_ip || '',
      }));
    }
    return [];
  });

  const [discoveredStreams, setDiscoveredStreams] = useState<any[]>([]);
  const [isLoadingDiscovery, setIsLoadingDiscovery] = useState<boolean>(false);

  // 3. AES67 / Dante Broadcast (Tx) Network Module
  const aesNetCfg = pwCfg.aes67_network || {};
  const [aoipProfile, setAoipProfile] = useState<'standalone' | 'dante' | 'ravenna'>(
    pwCfg.aoip_profile || aesNetCfg.aoip_profile || 'standalone'
  );
  const [aes67Enabled, setAes67Enabled] = useState<boolean>(Boolean(aesNetCfg.enabled));
  const [selectedInterface, setSelectedInterface] = useState<string>(aesNetCfg.interface || '');
  const [baseMulticastPrefix, setBaseMulticastPrefix] = useState<string>(
    aesNetCfg.base_multicast_prefix || '239.69.1'
  );
  const [hostName, setHostName] = useState<string>('host');
  const [networkAudit, setNetworkAudit] = useState<NetworkAuditData | null>(null);
  const [isLoadingAudit, setIsLoadingAudit] = useState<boolean>(false);
  const [auditError, setAuditError] = useState<string | null>(null);
  const [reservedNics, setReservedNics] = useState<Record<string, { serviceId: number; serviceName: string }>>({});
  const [sinkValidationFeedback, setSinkValidationFeedback] = useState<Record<number, any>>({});
  const [recalcFeedback, setRecalcFeedback] = useState<string | null>(null);

  // PTP Master Clock State
  // 253 yields to hardware Dante consoles (e.g. AEQ 249, standard 247-252) while beating passive 254 slaves
  const DANTE_BACKUP_DEFAULT_PRIORITY1 = 253;
  const initialPtp = aesNetCfg.ptp || {};
  const initialForceLocalMaster = Boolean(initialPtp.force_local_master);
  const [forceLocalMaster, setForceLocalMaster] = useState<boolean>(initialForceLocalMaster);
  const [ptpEnabled, setPtpEnabled] = useState<boolean>(Boolean(initialPtp.enabled));
  const [ptpAutoInhibit, setPtpAutoInhibit] = useState<boolean>(
    initialPtp.auto_inhibit !== undefined ? Boolean(initialPtp.auto_inhibit) : true
  );
  const [ptpPriority1, setPtpPriority1] = useState<number>(() => {
    const raw = initialPtp.priority1;
    const hasSavedPriority = raw !== undefined && raw !== null && raw !== '' && Number.isFinite(Number(raw));
    if (aoipProfile === 'dante') {
      if (!initialForceLocalMaster) return 254;
      return hasSavedPriority ? Number(raw) : DANTE_BACKUP_DEFAULT_PRIORITY1;
    }
    return hasSavedPriority ? Number(raw) : 128;
  });

  const handleProfileChange = (profile: 'standalone' | 'dante' | 'ravenna') => {
    if (profile === 'dante' && isDanteBlocked) {
      return;
    }
    setAoipProfile(profile);
    if (profile === 'dante') {
      setSampleRate(48000);
      setRtpPtimeMode('1ms');
      setPtpDomain(0);
      setPtpPriority1(
        forceLocalMaster
          ? (ptpPriority1 < 254 && ptpPriority1 >= 0 && ptpPriority1 !== 128
              ? ptpPriority1
              : DANTE_BACKUP_DEFAULT_PRIORITY1)
          : 254
      );
      setPtpAutoInhibit(true);
      setVirtualSinks((prev) => prev.map((s) => ({ ...s, rtp_port: 5004 })));
    }
  };

  const handleForceLocalMasterToggle = (forced: boolean) => {
    setForceLocalMaster(forced);
    if (aoipProfile === 'dante') {
      setPtpPriority1(
        forced
          ? (ptpPriority1 === 254 || ptpPriority1 === 128
              ? DANTE_BACKUP_DEFAULT_PRIORITY1
              : ptpPriority1)
          : 254
      );
      setPtpAutoInhibit(true);
    }
  };
  const [ptpDomain, setPtpDomain] = useState<number>(
    initialPtp.domain !== undefined ? Number(initialPtp.domain) : 0
  );
  const [ptpProfile, setPtpProfile] = useState<string>(
    initialPtp.profile || 'aes67'
  );

  // AoIP Packet Cadence (ptime) & Receiver Jitter Buffer Profile
  const [rtpPtimeMode, setRtpPtimeMode] = useState<'auto' | '4ms' | '1ms'>(
    aesNetCfg.rtp_ptime_mode === '1ms' || aesNetCfg.rtp_ptime_mode === '4ms'
      ? aesNetCfg.rtp_ptime_mode
      : 'auto'
  );
  const [jitterBufferMs, setJitterBufferMs] = useState<'auto' | number>(() => {
    const raw = aesNetCfg.jitter_buffer_ms;
    if (raw === undefined || raw === null || raw === 'auto' || Number(raw) <= 0) {
      return 'auto';
    }
    return Number(raw);
  });

  // Mathematical Guardrail: minimum safe jitter buffer >= ceil(3 * quantum_ms)
  const quantumMs = (Number(quantum) / Math.max(8000, Number(sampleRate))) * 1000;
  const minSafeJitterMs = Math.max(10, Math.ceil(quantumMs * 3));
  const autoJitterMs = Math.max(60, Math.ceil(quantumMs * 4), minSafeJitterMs);
  const effectiveJitterMs =
    jitterBufferMs === 'auto' ? autoJitterMs : Math.max(Number(jitterBufferMs), minSafeJitterMs);

  const cleanSapSuffix = (rawSap: string | undefined, host: string, fallbackId: string): string => {
    if (!rawSap) return fallbackId;
    const trimmed = rawSap.trim();
    if (trimmed.startsWith(`${host} `)) {
      return trimmed.slice(host.length + 1);
    }
    return trimmed;
  };

  // Recalculate canonical base multicast prefix from active NIC and re-seed all virtual sinks
  const handleRecalculateRoutes = () => {
    const activeIface =
      networkAudit?.interfaces?.find((i) => i.name === selectedInterface) ||
      networkAudit?.interfaces?.find((i) => i.is_up && i.ip && !reservedNics[i.name]) ||
      networkAudit?.interfaces?.[0];

    if (!activeIface) return;

    if (activeIface.name !== selectedInterface) {
      setSelectedInterface(activeIface.name);
    }

    let calculatedPrefix = activeIface.canonical_base_multicast_prefix;
    if (!calculatedPrefix && activeIface.ip) {
      const parts = activeIface.ip.split('.');
      if (parts.length === 4) calculatedPrefix = `239.69.${parts[3]}`;
    }
    const cleanPrefix = (calculatedPrefix || baseMulticastPrefix || '239.69.1').trim().replace(/\.$/, '');

    setBaseMulticastPrefix(cleanPrefix);

    setVirtualSinks((prev) =>
      prev.map((sink, idx) => {
        const nextIp = `${cleanPrefix}.${idx + 1}`;
        const nextPort = 5004;
        const currentSuffix = cleanSapSuffix(sink.sap_name, hostName, sink.id);
        return {
          ...sink,
          multicast_ip: nextIp,
          rtp_port: nextPort,
          sap_name: `${hostName} ${currentSuffix}`.trim(),
        };
      })
    );

    setSinkValidationFeedback({});
    setRecalcFeedback(cleanPrefix);
    setTimeout(() => {
      setRecalcFeedback(null);
    }, 3000);
  };

  // Query existing services to detect NICs already claimed by another PipeWire Hub for AES67
  useEffect(() => {
    fetch(`${API}/processes`)
      .then((r) => (r.ok ? r.json() : []))
      .then((procs) => {
        if (!Array.isArray(procs)) return;
        const currentServiceId = initialConfig?.id;
        const reserved: Record<string, { serviceId: number; serviceName: string }> = {};
        for (const p of procs) {
          if (p.service_type === 'pipewire_hub' && p.id !== currentServiceId) {
            const cfg = p.config?.pipewire_config || p.config || {};
            const aesNet = cfg.aes67_network;
            if (aesNet?.enabled && aesNet?.interface) {
              reserved[aesNet.interface] = {
                serviceId: p.id,
                serviceName: p.alias || p.name || `PipeWire Hub #${p.id}`,
              };
            }
          }
        }
        setReservedNics(reserved);
      })
      .catch(() => {});
  }, [API, initialConfig?.id]);

  // Fetch Network Audit when AES67 is enabled or on mount if already enabled
  useEffect(() => {
    if (!aes67Enabled) return;

    let isMounted = true;
    setIsLoadingAudit(true);
    setAuditError(null);

    fetch(`${API}/api/pipewire/network-audit`)
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json();
      })
      .then((data: NetworkAuditData) => {
        if (!isMounted) return;
        setNetworkAudit(data);
        if (data.hostname) {
          setHostName(data.hostname);
        }

        // Auto-select first active physical NIC if none selected or if selectedInterface does not exist locally
        const ifaceExists = data.interfaces?.some((iface) => iface.name === selectedInterface);
        if ((!selectedInterface || !ifaceExists) && Array.isArray(data.interfaces) && data.interfaces.length > 0) {
          const firstAvailable =
            data.interfaces.find((iface) => iface.is_up && iface.ip && !reservedNics[iface.name]) ||
            data.interfaces.find((iface) => !reservedNics[iface.name]) ||
            data.interfaces[0];
          if (firstAvailable) {
            setSelectedInterface(firstAvailable.name);
            if ((!ifaceExists || !aesNetCfg.base_multicast_prefix) && firstAvailable.canonical_base_multicast_prefix) {
              setBaseMulticastPrefix(firstAvailable.canonical_base_multicast_prefix);
            }
          }
        } else if (selectedInterface && !aesNetCfg.base_multicast_prefix) {
          const currentIface = data.interfaces?.find((i) => i.name === selectedInterface);
          if (currentIface?.canonical_base_multicast_prefix) {
            setBaseMulticastPrefix(currentIface.canonical_base_multicast_prefix);
          }
        }
      })
      .catch((err) => {
        if (!isMounted) return;
        setAuditError(err.message || 'Error loading network audit');
      })
      .finally(() => {
        if (isMounted) setIsLoadingAudit(false);
      });

    return () => {
      isMounted = false;
    };
  }, [aes67Enabled, API, reservedNics, selectedInterface, aesNetCfg.base_multicast_prefix]);

  const handleInterfaceChange = (newIface: string) => {
    setSelectedInterface(newIface);
    const target = networkAudit?.interfaces?.find((i) => i.name === newIface);
    if (target?.canonical_base_multicast_prefix) {
      setBaseMulticastPrefix(target.canonical_base_multicast_prefix);
    }
    if (target && aoipProfile === 'dante') {
      const nextPtpSupport = target.ptp_support || (target.ptp_hardware_capable ? 'hardware' : (target.ptp_software_capable ? 'software' : 'none'));
      if (nextPtpSupport !== 'hardware') {
        setAoipProfile('ravenna');
      }
    }
  };

  // Virtual Sink actions
  const handleAddSink = () => {
    const nextIndex = virtualSinks.length + 1;
    const newId = `bus_${nextIndex}`;
    const cleanPrefix = baseMulticastPrefix.trim().replace(/\.$/, '') || '239.69.1';
    const newSink: VirtualSinkConfig = {
      id: newId,
      name: `Aux Mix Bus ${nextIndex}`,
      channels: 2,
      aes67_enabled: false,
      multicast_ip: `${cleanPrefix}.${nextIndex}`,
      rtp_port: 5004,
      sap_name: `${hostName} aes_${newId}`,
    };
    setVirtualSinks([...virtualSinks, newSink]);
  };

  const handleRemoveSink = (index: number) => {
    if (virtualSinks.length <= 1) return;
    setVirtualSinks(virtualSinks.filter((_, i) => i !== index));
  };

  const validateSinkMulticast = (idx: number, ip: string | undefined, port: number | undefined) => {
    if (!API || !ip) return;
    fetch(`${API}/api/pipewire/validate-multicast`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        service_id: initialConfig?.id,
        sink_id: virtualSinks[idx]?.id,
        multicast_ip: ip.trim(),
        rtp_port: Number(port) || 5004,
      }),
    })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (data) {
          setSinkValidationFeedback((prev) => ({ ...prev, [idx]: data }));
        }
      })
      .catch(() => {});
  };

  const internalCollisions = React.useMemo(() => {
    const map: Record<string, number[]> = {};
    virtualSinks.forEach((s, idx) => {
      if (aes67Enabled && s.aes67_enabled && s.multicast_ip) {
        const key = `${s.multicast_ip.trim()}:${s.rtp_port || 5004}`;
        if (!map[key]) map[key] = [];
        map[key].push(idx);
      }
    });
    return Object.entries(map).filter(([_, indices]) => indices.length > 1);
  }, [virtualSinks, aes67Enabled]);

  const handleSinkChange = (index: number, field: keyof VirtualSinkConfig, value: any) => {
    setVirtualSinks((prev) => {
      const updated = [...prev];
      const target = { ...updated[index], [field]: value };

      // Auto-update default SAP name if ID changed and user didn't customize it
      if (field === 'id' && (!target.sap_name || target.sap_name.startsWith('PipeWire '))) {
        target.sap_name = `PipeWire ${value}`;
      }

      updated[index] = target;
      return updated;
    });
  };

  const isNicConflict = aes67Enabled && Boolean(selectedInterface && reservedNics[selectedInterface]);

  // Derived PTP capabilities & detection flags
  const selectedIfaceObj = networkAudit?.interfaces?.find((i) => i.name === selectedInterface);
  const currentNicPtpSupport = selectedIfaceObj?.ptp_support || (selectedIfaceObj?.ptp_hardware_capable ? 'hardware' : (selectedIfaceObj?.ptp_software_capable ? 'software' : 'none'));
  const isDanteBlocked = Boolean(selectedIfaceObj) && currentNicPtpSupport !== 'hardware';
  const isPtpInstalled = Boolean(networkAudit?.host_ptp?.ptp4l_installed);
  const canEnableMasterClock = isPtpInstalled && currentNicPtpSupport !== 'none';
  const isPtpMasterDetected = Boolean(selectedIfaceObj?.active_ptp_master?.detected || networkAudit?.host_ptp?.active_master_detected);
  const detectedMasterIp = selectedIfaceObj?.active_ptp_master?.source_ip || 'LAN';
  const isLocalMaster = Boolean(
    selectedIfaceObj?.active_ptp_master?.is_local ||
    (selectedIfaceObj?.ip && detectedMasterIp === selectedIfaceObj.ip)
  );
  const isExternalMasterDetected = isPtpMasterDetected && !isLocalMaster;

  // Auto-seed priority 200 on new service only if an external Grandmaster clock is detected on LAN
  useEffect(() => {
    if (!isEditing && !initialConfig?.id && isExternalMasterDetected && ptpPriority1 === 128) {
      setPtpPriority1(200);
    }
  }, [isExternalMasterDetected, isEditing, initialConfig?.id]);

  // Fetch AoIP stream discovery (SAP announcements) from network
  const fetchAoIpDiscovery = () => {
    setIsLoadingDiscovery(true);
    const token = localStorage.getItem('token') || '';
    fetch(`${API}/api/pipewire/aoip-discovery?service_id=${initialConfig?.id || ''}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (data && Array.isArray(data.discovered_streams)) {
          setDiscoveredStreams(data.discovered_streams);
        }
      })
      .catch((err) => console.debug('Could not fetch AoIP discovery:', err))
      .finally(() => setIsLoadingDiscovery(false));
  };

  useEffect(() => {
    if (aes67Enabled) {
      fetchAoIpDiscovery();
    }
  }, [aes67Enabled]);

  const handleAddRemoteSink = () => {
    const nextIdx = remoteSinks.length + 1;
    setRemoteSinks((prev) => [
      ...prev,
      {
        id: `remote_sink_${nextIdx}`,
        name: `Remote Audio Stream ${nextIdx}`,
        multicast_ip: '239.69.1.1',
        rtp_port: 5004,
        channels: 2,
        format: 'S24BE',
        rate: Number(sampleRate) || 48000,
      },
    ]);
  };

  const handleRemoteSinkChange = (index: number, field: keyof RemoteSinkConfig, value: any) => {
    setRemoteSinks((prev) => {
      const updated = [...prev];
      updated[index] = { ...updated[index], [field]: value };
      return updated;
    });
  };

  const handleRemoveRemoteSink = (index: number) => {
    setRemoteSinks((prev) => prev.filter((_, i) => i !== index));
  };

  const handleImportDiscoveredStream = (stream: any) => {
    if (!stream) return;
    const cleanName = stream.session_name || stream.sap_name || stream.name || `Remote ${stream.multicast_ip}`;
    const baseId = cleanName.toLowerCase().replace(/[^a-z0-9_]/g, '_').replace(/^_+|_+$/g, '').slice(0, 32) || 'remote_sink';
    let uniqueId = baseId;
    let counter = 1;
    while (remoteSinks.some((rs) => rs.id === uniqueId) || virtualSinks.some((vs) => vs.id === uniqueId)) {
      uniqueId = `${baseId}_${counter}`;
      counter++;
    }

    const newSink: RemoteSinkConfig = {
      id: uniqueId,
      name: cleanName,
      multicast_ip: stream.multicast_ip,
      rtp_port: Number(stream.rtp_port) || 5004,
      channels: Number(stream.channels) || 2,
      format: stream.format === 'S16BE' ? 'S16BE' : 'S24BE',
      rate: Number(stream.sample_rate || stream.rate) || 48000,
      sap_name: cleanName,
      origin_ip: stream.origin_ip || '',
    };
    setRemoteSinks((prev) => [...prev, newSink]);
  };

  // Form submission
  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (isNicConflict || internalCollisions.length > 0) return;

    if (alias && alias.trim()) {
      if (alias.trim().length > 12) {
        alert(t('common.aliasTooLong', 'Alias cannot exceed 12 characters'));
        return;
      }
      if (!/^[a-zA-Z0-9\s-_]+$/.test(alias.trim())) {
        alert(t('common.aliasInvalidChars', 'Only letters, numbers, spaces, hyphens (-), and underscores (_) allowed'));
        return;
      }
    }

    // Find selected interface IP for aes67_network payload
    const activeIface = networkAudit?.interfaces?.find((i) => i.name === selectedInterface);
    const selectedIp = activeIface?.ip || aesNetCfg.ip || '0.0.0.0';
    const cleanPrefix = baseMulticastPrefix.trim().replace(/\.$/, '') || '239.69.1';

    const cleanSinks = virtualSinks.map((s, idx) => {
      const suffix = cleanSapSuffix(s.sap_name, hostName, s.id.trim());
      const fullSap = `${hostName} ${suffix}`.trim();
      return {
        id: s.id.trim(),
        name: s.name.trim(),
        channels: Number(s.channels) || 2,
        aes67_enabled: aes67Enabled && Boolean(s.aes67_enabled),
        multicast_ip: s.multicast_ip?.trim() || `${cleanPrefix}.${idx + 1}`,
        rtp_port: aoipProfile === 'dante' ? 5004 : (Number(s.rtp_port) || 5004),
        sap_name: fullSap,
      };
    });

    const cleanRemoteSinks = remoteSinks.map((rs) => ({
      id: rs.id.trim(),
      name: rs.name.trim(),
      multicast_ip: rs.multicast_ip.trim(),
      rtp_port: Number(rs.rtp_port) || 5004,
      channels: Number(rs.channels) || 2,
      format: rs.format || 'S24BE',
      rate: Number(rs.rate) || Number(sampleRate) || 48000,
      sap_name: rs.sap_name?.trim() || undefined,
      origin_ip: rs.origin_ip?.trim() || undefined,
    }));

    const effectiveSampleRate = aoipProfile === 'dante' ? 48000 : Number(sampleRate);
    const effectivePtimeMode = aoipProfile === 'dante' ? '1ms' : rtpPtimeMode;
    const effectivePtpDomain = aoipProfile === 'dante' ? 0 : Math.max(0, Math.min(127, Number(ptpDomain) || 0));
    const parsedPriority1 = Number(ptpPriority1);
    const clampedPriority1 = Number.isFinite(parsedPriority1) ? Math.max(0, Math.min(255, parsedPriority1)) : null;
    const effectivePtpPriority1 = aoipProfile === 'dante'
      ? (forceLocalMaster ? (clampedPriority1 ?? DANTE_BACKUP_DEFAULT_PRIORITY1) : 254)
      : (clampedPriority1 ?? 128);

    const configPayload = {
      aoip_profile: aoipProfile,
      sample_rate: effectiveSampleRate,
      quantum: Number(quantum),
      min_quantum: 128,
      max_quantum: 2048,
      virtual_sinks: cleanSinks,
      remote_sinks: cleanRemoteSinks,
      aes67_network: {
        aoip_profile: aoipProfile,
        enabled: aes67Enabled,
        interface: aes67Enabled ? selectedInterface : null,
        ip: aes67Enabled ? selectedIp : '0.0.0.0',
        base_multicast_prefix: aes67Enabled ? cleanPrefix : null,
        rtp_ptime_mode: effectivePtimeMode,
        jitter_buffer_ms: jitterBufferMs === 'auto' ? 'auto' : effectiveJitterMs,
        ptp: aes67Enabled ? {
          aoip_profile: aoipProfile,
          enabled: Boolean(ptpEnabled && canEnableMasterClock),
          auto_inhibit: aoipProfile === 'dante' ? true : Boolean(ptpAutoInhibit),
          force_local_master: aoipProfile === 'dante' ? forceLocalMaster : false,
          priority1: effectivePtpPriority1,
          domain: effectivePtpDomain,
          profile: ptpProfile || 'aes67',
        } : undefined,
      },
    };

    onSubmit({
      name: name.trim() || 'PipeWire Master Hub',
      alias: alias.trim() || undefined,
      type: 'service',
      service_type: 'pipewire_hub',
      ffmpeg_build_id: buildId,
      auto_start: autoStart,
      startup_order: Number(startupOrder) || 1,
      startup_delay: Number(startupDelay) || 0,
      watchdog_enabled: watchdogEnabled,
      watchdog_retries: Number(watchdogRetries) || 5,
      log_storage_id: logStorageId ? Number(logStorageId) : null,
      is_shared_with_peers: false,
      allow_peer_lease: false,
      ha_enabled: haEnabled,
      ha_trigger_key: haEnabled ? haTriggerKey || null : null,
      ha_policy: haPolicy,
      ha_critical_for_health: haEnabled ? haCriticalForHealth : false,
      config: {
        auto_start: autoStart,
        startup_order: Number(startupOrder) || 1,
        startup_delay: Number(startupDelay) || 0,
        watchdog_enabled: watchdogEnabled,
        watchdog_retries: Number(watchdogRetries) || 5,
        log_storage_id: logStorageId ? Number(logStorageId) : null,
        software_build_id: buildId,
        ffmpeg_build_id: buildId,
        virtual_sinks: cleanSinks,
        remote_sinks: cleanRemoteSinks,
        pipewire_config: configPayload,
      },
    });
  };

  return (
    <form onSubmit={handleSubmit} className="flex flex-col h-full overflow-hidden text-[var(--text-primary)]">
      {/* Scrollable Form Body */}
      <div className="flex-1 overflow-y-auto space-y-5 p-1 pr-2 custom-scrollbar">
        {/* ── Section 1: General / Service Info ── */}
        <div className="bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-xl p-4 shadow-sm space-y-4">
          <div className="border-b border-[var(--glass-border)] pb-2 flex items-center justify-between">
            <h4 className="text-xs font-black uppercase tracking-wider text-brand-lime flex items-center gap-2">
              <span>🔊</span>
              {t('services.pipewire.generalSection', '1. General / Service Info')}
            </h4>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
            <div>
              <label className="block text-[11px] font-bold uppercase text-[var(--text-secondary)] mb-1">
                {t('services.pipewire.name', 'Service Name')} <span className="text-red-400">*</span>
              </label>
              <input
                type="text"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-2 text-xs font-medium text-[var(--text-primary)] focus:outline-none focus:border-brand-lime transition-colors"
                placeholder="PipeWire Master Hub"
              />
            </div>

            <AliasField
              value={alias}
              onChange={setAlias}
              label={t('services.pipewire.alias', 'Alias / Call-sign')}
              placeholder="e.g. PW-HUB"
              helperText={t('services.pipewire.aliasHelp', 'Short identifier for LCD panel and compact badges (max 12 chars)')}
            />
          </div>

          <div>
            <label className="block text-[11px] font-bold uppercase text-[var(--text-secondary)] mb-1">
              {t('services.pipewire.engineBuild', 'PipeWire Software Engine')}
            </label>
            <SearchableSelect
              accent="lime"
              wrapLabels
              maxDropdownWidth={420}
              value={buildId ? String(buildId) : ''}
              onChange={(val) => setBuildId(val ? Number(val) : null)}
              buttonClassName="px-3 py-2 font-medium"
              options={[
                { value: '', label: t('services.pipewire.systemDefault', 'Host System Binary ($PATH / pipewire)') },
                ...availableBuilds.map((b) => ({
                  value: String(b.id),
                  label: `${b.name} (v${b.version_tag || 'custom'})${b.is_default ? ` [${t('common.default', 'Default')}]` : ''}${b.ha_enabled ? ' [HA]' : ''}`,
                })),
              ]}
            />
            <p className="text-[10px] text-[var(--text-secondary)] mt-1">
              {t('services.pipewire.engineHint', 'If you do not select a compiled build from Forge, the panel will use the system PipeWire binary.')}
            </p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5 pt-1 border-t border-[var(--glass-border)]">
            <div>
              <div className="flex items-center justify-between mb-1">
                <label className="block text-[11px] font-bold uppercase text-[var(--text-secondary)]">
                  {t('services.pipewire.sampleRate', 'Sample Rate (Hz)')}
                </label>
                {aoipProfile === 'dante' && (
                  <span className="text-[10px] text-blue-400 font-bold flex items-center gap-1">
                    <span>🔒</span>
                    <span>{t('services.pipewire.danteLockedBadge', 'Locked by Dante Profile')}</span>
                  </span>
                )}
              </div>
              <select
                value={sampleRate}
                disabled={aoipProfile === 'dante'}
                onChange={(e) => setSampleRate(Number(e.target.value))}
                className={`w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-2 text-xs font-mono text-[var(--text-primary)] focus:outline-none focus:border-brand-lime transition-colors cursor-pointer ${
                  aoipProfile === 'dante' ? 'opacity-60 cursor-not-allowed' : ''
                }`}
              >
                <option value={44100}>44100 Hz</option>
                <option value={48000}>48000 Hz ({t('common.default', 'Default')})</option>
                <option value={96000}>96000 Hz (Pro Hi-Res)</option>
              </select>
            </div>

            <div>
              <label className="block text-[11px] font-bold uppercase text-[var(--text-secondary)] mb-1">
                {t('services.pipewire.quantum', 'Buffer Quantum (Frames / Latency)')}
              </label>
              <select
                value={quantum}
                onChange={(e) => setQuantum(Number(e.target.value))}
                className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-2 text-xs font-mono text-[var(--text-primary)] focus:outline-none focus:border-brand-lime transition-colors cursor-pointer"
              >
                <option value={128}>128 ({t('services.pipewire.quantumUltraLow', 'Ultra-low / 2.6ms')})</option>
                <option value={256}>256 ({t('services.pipewire.quantumLow', 'Low / 5.3ms')})</option>
                <option value={512}>512 ({t('services.pipewire.quantumMedium', 'Balanced / 10.6ms')})</option>
                <option value={1024}>1024 ({t('services.pipewire.quantumDefault', 'Standard / 21.3ms - Default')})</option>
                <option value={2048}>2048 ({t('services.pipewire.quantumSafe', 'High Buffer / 42.6ms')})</option>
              </select>
            </div>
          </div>
        </div>

        {/* ── Section 2: AES67 / Dante Broadcast (Tx) Network Module ── */}
        <div className="bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-xl p-4 shadow-sm space-y-4">
          <div className="border-b border-[var(--glass-border)] pb-2 flex items-center justify-between">
            <div>
              <h4 className="text-xs font-black uppercase tracking-wider text-brand-lime flex items-center gap-2">
                <span>🌐</span>
                {t('services.pipewire.aes67Section', '2. AES67 / Dante Broadcast (Tx) Network Module')}
              </h4>
              <p className="text-[10px] text-[var(--text-secondary)] mt-0.5">
                {t('services.pipewire.aes67Help', 'Stream low-latency uncompressed audio across the LAN to Dante and AES67 receivers with SAP announce.')}
              </p>
            </div>

            <label className="flex items-center gap-2 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={aes67Enabled}
                onChange={(e) => setAes67Enabled(e.target.checked)}
                className="accent-brand-lime w-4 h-4 cursor-pointer"
              />
              <span className="text-xs font-bold text-[var(--text-primary)]">
                {t('services.pipewire.enableAes67', 'Enable AES67 Network Tx')}
              </span>
            </label>
          </div>

          {aes67Enabled && (
            <div className="space-y-4 pt-1">
              {/* AoIP Operating Profile Selector */}
              <div className="p-3.5 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)] space-y-2">
                <div className="flex items-center justify-between">
                  <label className="block text-[11px] font-bold uppercase text-[var(--text-secondary)]">
                    {t('services.pipewire.aoipProfileLabel', 'AoIP Operating Profile')}
                  </label>
                  {aoipProfile === 'dante' && (
                    <span className="text-[10px] text-blue-400 font-bold px-2 py-0.5 rounded bg-blue-500/10 border border-blue-500/30 flex items-center gap-1">
                      <span>⚡</span>
                      <span>Dante Controller Ready</span>
                    </span>
                  )}
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                  <button
                    type="button"
                    onClick={() => handleProfileChange('standalone')}
                    className={`p-3 rounded-lg border text-left transition-all cursor-pointer ${
                      aoipProfile === 'standalone'
                        ? 'border-brand-lime bg-brand-lime/10 shadow-sm'
                        : 'border-[var(--glass-border)] hover:border-[var(--text-secondary)] bg-[var(--bg-card)]'
                    }`}
                  >
                    <div className="flex items-center gap-1.5 font-bold text-xs text-[var(--text-primary)]">
                      <span>📻</span>
                      <span>{t('services.pipewire.profileStandalone', 'ffmpeg-gui Mesh (Flexible)')}</span>
                    </div>
                    <p className="text-[10px] text-[var(--text-secondary)] mt-1 leading-snug">
                      {t('services.pipewire.profileStandaloneDesc', 'Relaxed packet framing and flexible clocking. Best for inter-node ffmpeg-gui mesh audio.')}
                    </p>
                  </button>

                  <button
                    type="button"
                    disabled={isDanteBlocked}
                    onClick={() => handleProfileChange('dante')}
                    className={`p-3 rounded-lg border text-left transition-all ${
                      isDanteBlocked
                        ? 'opacity-55 cursor-not-allowed border-[var(--glass-border)] bg-[var(--bg-card)]'
                        : aoipProfile === 'dante'
                          ? 'cursor-pointer border-blue-500 bg-blue-500/10 shadow-sm ring-1 ring-blue-500/30'
                          : 'cursor-pointer border-[var(--glass-border)] hover:border-[var(--text-secondary)] bg-[var(--bg-card)]'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-1.5 font-bold text-xs text-[var(--text-primary)]">
                      <div className="flex items-center gap-1.5">
                        <span>⚡</span>
                        <span className="text-blue-400">{t('services.pipewire.profileDante', 'Audinate Dante / AES67 (Strict)')}</span>
                      </div>
                      {isDanteBlocked && (
                        <span className="text-[9px] font-semibold px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-400 border border-amber-500/30">
                          {t('services.pipewire.danteRequiresPhc', 'Requires Hardware PHC')}
                        </span>
                      )}
                    </div>
                    <p className="text-[10px] text-[var(--text-secondary)] mt-1 leading-snug">
                      {t('services.pipewire.profileDanteDesc', 'Strict 1ms packetization (1000 pkt/s), 48kHz S24BE, RFC 7273 SDP timing, and passive PTP slave clocking for Dante Controller integration.')}
                    </p>
                  </button>

                  <button
                    type="button"
                    onClick={() => handleProfileChange('ravenna')}
                    className={`p-3 rounded-lg border text-left transition-all cursor-pointer ${
                      aoipProfile === 'ravenna'
                        ? 'border-brand-lime bg-brand-lime/10 shadow-sm'
                        : 'border-[var(--glass-border)] hover:border-[var(--text-secondary)] bg-[var(--bg-card)]'
                    }`}
                  >
                    <div className="flex items-center gap-1.5 font-bold text-xs text-[var(--text-primary)]">
                      <span>🌐</span>
                      <span>{t('services.pipewire.profileRavenna', 'Broadcast / AES67 (Standard)')}</span>
                    </div>
                    <p className="text-[10px] text-[var(--text-secondary)] mt-1 leading-snug">
                      {t('services.pipewire.profileRavennaDesc', 'Standard broadcast AES67 (1ms or 4ms framing, configurable PTP domain). Supports expanded interoperability with Ravenna, AES67 standard devices, and receiving (RX) Audinate Dante AES67 streams.')}
                    </p>
                  </button>
                </div>
                {isDanteBlocked && (
                  <p className="text-[10px] text-amber-400 mt-1.5 leading-snug">
                    {t('services.pipewire.dantePhcBlockedWarning', 'Audinate Dante / AES67 (Strict) is disabled because the selected NIC lacks a Hardware PTP Clock (PHC). Select a PHC-capable NIC or use Broadcast / AES67 (Standard).')}
                  </p>
                )}
              </div>

              {/* NIC Selector */}
              <div>
                <label className="block text-[11px] font-bold uppercase text-[var(--text-secondary)] mb-1">
                  {t('services.pipewire.networkInterface', 'Dedicated Audio Network Interface (NIC)')}
                </label>
                {isLoadingAudit ? (
                  <div className="text-xs text-[var(--text-secondary)] py-2">
                    {t('common.loading', 'Loading network audit...')}
                  </div>
                ) : auditError ? (
                  <div className="text-xs text-red-400 py-1">{auditError}</div>
                ) : (
                  <SearchableSelect
                    accent="lime"
                    wrapLabels
                    maxDropdownWidth={520}
                    value={selectedInterface}
                    onChange={(val) => handleInterfaceChange(val)}
                    disabled={!networkAudit?.interfaces || networkAudit.interfaces.length === 0}
                    buttonClassName="px-3 py-2 font-mono"
                    placeholder={t('services.pipewire.noInterfaces', 'No physical interfaces detected')}
                    options={
                      networkAudit?.interfaces && networkAudit.interfaces.length > 0
                        ? networkAudit.interfaces.map((iface) => {
                            const inUseBy = reservedNics[iface.name];
                            const ptpBadge = (iface.ptp_support === 'hardware' || iface.ptp_hardware_capable)
                              ? `🟢 ${t('services.pipewire.nicPtpHardware', 'PTP HW')}`
                              : (iface.ptp_support === 'software' || iface.ptp_software_capable)
                              ? `⚠️ ${t('services.pipewire.nicPtpSoftware', 'Software Clock')}`
                              : `🔴 ${t('services.pipewire.nicPtpNone', 'No PTP')}`;
                            return {
                              value: iface.name,
                              disabled: Boolean(inUseBy),
                              label: `${iface.name} (${iface.ip || 'No IPv4'}) · [${ptpBadge}]${inUseBy ? ` — [${t('services.pipewire.nicReservedBy', 'Reserved by: {{name}}', { name: inUseBy.serviceName })}]` : ''}`,
                            };
                          })
                        : []
                    }
                  />
                )}
                <span className="text-[10px] text-[var(--text-secondary)] mt-1 block">
                  {t('services.pipewire.nicHelp', 'Select the physical LAN port connected to the Dante/AES67 audio subnet.')}
                </span>

                {/* Selected NIC Capability Badge */}
                {selectedIfaceObj && (
                  <div className="flex items-center gap-2 mt-2 text-[11px]">
                    <span className="text-[var(--text-secondary)] font-mono text-[10px] uppercase font-bold">{selectedIfaceObj.name}:</span>
                    {(selectedIfaceObj.ptp_support === 'hardware' || selectedIfaceObj.ptp_hardware_capable) ? (
                      <span className="px-2 py-0.5 rounded bg-emerald-500/10 text-emerald-500 border border-emerald-500/30 font-semibold flex items-center gap-1 text-[10px]">
                        <span>🟢</span>
                        <span>{t('services.pipewire.nicPtpHardware', 'PTP HW')} ({selectedIfaceObj.ptp_device || 'SOF_TIMESTAMPING_TX_HARDWARE'})</span>
                      </span>
                    ) : (selectedIfaceObj.ptp_support === 'software' || selectedIfaceObj.ptp_software_capable) ? (
                      <span className="px-2 py-0.5 rounded bg-amber-500/10 text-amber-500 border border-amber-500/30 font-semibold flex items-center gap-1 text-[10px]">
                        <span>⚠️</span>
                        <span>{t('services.pipewire.nicPtpSoftware', 'Software Clock')} (SOF_TIMESTAMPING_TX_SOFTWARE)</span>
                      </span>
                    ) : (
                      <span className="px-2 py-0.5 rounded bg-red-500/10 text-red-500 border border-red-500/30 font-semibold flex items-center gap-1 text-[10px]">
                        <span>🔴</span>
                        <span>{t('services.pipewire.nicPtpNone', 'No PTP')}</span>
                      </span>
                    )}
                  </div>
                )}

                {isNicConflict && (
                  <div className="p-3 rounded-xl bg-amber-500/10 border border-amber-500/30 text-amber-600 dark:text-amber-400 text-xs flex items-start gap-2.5 mt-2 animate-in fade-in duration-200">
                    <span className="text-base shrink-0 mt-0.5">⚠️</span>
                    <div>
                      <p className="font-bold">
                        {t('services.pipewire.nicConflictTitle', 'Network Interface In Use')}
                      </p>
                      <p className="text-[11px] text-[var(--text-secondary)] mt-1 leading-relaxed">
                        {t(
                          'services.pipewire.nicConflictDesc',
                          'The interface {{iface}} is already reserved by {{name}} for AES67 broadcast. In a single host, AES67 must be managed from a single Hub to avoid PTP clock and SAP port conflicts. Please add virtual sinks to the existing service or choose another interface.',
                          { iface: selectedInterface, name: reservedNics[selectedInterface].serviceName }
                        )}
                      </p>
                    </div>
                  </div>
                )}
              </div>

              {/* Base Multicast Prefix & Host Node Identifier */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5 pt-1">
                <div>
                  <label className="block text-[11px] font-bold uppercase text-[var(--text-secondary)] mb-1">
                    {t('services.pipewire.baseMulticastPrefix', 'Base Multicast Prefix (AES67 / Dante 239.69.X)')}
                  </label>
                  <div className="flex items-center gap-2">
                    <input
                      type="text"
                      required
                      value={baseMulticastPrefix}
                      onChange={(e) => setBaseMulticastPrefix(e.target.value)}
                      className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-2 text-xs font-mono text-[var(--text-primary)] focus:outline-none focus:border-brand-lime transition-colors"
                      placeholder="239.69.1"
                    />
                    <button
                      type="button"
                      onClick={handleRecalculateRoutes}
                      title={t('services.pipewire.recalculatePrefixTitle', 'Recalculate canonical prefix from NIC and re-seed all sink routes')}
                      className="px-3 py-2 rounded-lg bg-[var(--bg-card)] border border-[var(--glass-border)] text-xs font-medium hover:border-brand-lime text-[var(--text-secondary)] hover:text-brand-lime whitespace-nowrap cursor-pointer transition-colors shadow-sm flex items-center gap-1.5"
                    >
                      <span>↻</span>
                      <span>{t('services.pipewire.recalc', 'Recalc')}</span>
                    </button>
                  </div>
                  <div className="flex items-center justify-between mt-1">
                    <span className="text-[10px] text-[var(--text-secondary)] block">
                      {t('services.pipewire.baseMulticastHelp', 'Canonical 239.69.X range derived from host NIC IP to guarantee zero collisions between nodes.')}
                    </span>
                    {recalcFeedback && (
                      <span className="text-[10px] text-brand-lime font-mono font-bold animate-pulse">
                        ✓ {t('services.pipewire.recalcDone', 'Synchronized ({{prefix}}.X)', { prefix: recalcFeedback })}
                      </span>
                    )}
                  </div>
                </div>

                <div>
                  <label className="block text-[11px] font-bold uppercase text-[var(--text-secondary)] mb-1">
                    {t('services.pipewire.nodeHostname', 'Host Node Identifier')}
                  </label>
                  <div className="px-3 py-2 rounded-lg bg-[var(--bg-card)]/60 border border-[var(--glass-border)] text-xs font-mono text-brand-lime font-bold flex items-center gap-2">
                    <span>🖥️</span>
                    <span>{hostName}</span>
                  </div>
                  <span className="text-[10px] text-[var(--text-secondary)] mt-1 block">
                    {t('services.pipewire.hostnameHelp', 'Locked hostname prefix automatically prepended to SAP announcements.')}
                  </span>
                </div>
              </div>

              {/* AoIP Timing & Network Jitter Profile */}
              <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--glass-border)] space-y-3">
                <div>
                  <h5 className="text-xs font-bold uppercase tracking-wider text-[var(--text-primary)] flex items-center gap-2">
                    <span>🎛️</span>
                    <span>{t('services.pipewire.aoipTimingSection', 'AoIP Packet Timing & Jitter Resilience')}</span>
                  </h5>
                  <p className="text-[10px] text-[var(--text-secondary)] mt-0.5">
                    {t(
                      'services.pipewire.aoipTimingHelp',
                      'Balance network packet cadence and reception buffer depth according to your LAN switch and host CPU capabilities.'
                    )}
                  </p>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5 pt-1">
                  {/* Packet Time (ptime) Cadence */}
                  <div>
                    <div className="flex items-center justify-between mb-1">
                      <label className="block text-[10px] font-bold uppercase text-[var(--text-secondary)]">
                        {t('services.pipewire.rtpPtimeLabel', 'RTP Packet Cadence (Tx ptime)')}
                      </label>
                      {aoipProfile === 'dante' && (
                        <span className="text-[10px] text-blue-400 font-bold flex items-center gap-1">
                          <span>🔒</span>
                          <span>{t('services.pipewire.danteLockedBadge', 'Locked by Dante Profile')}</span>
                        </span>
                      )}
                    </div>
                    <select
                      value={aoipProfile === 'dante' ? '1ms' : rtpPtimeMode}
                      disabled={aoipProfile === 'dante'}
                      onChange={(e) => setRtpPtimeMode(e.target.value as 'auto' | '4ms' | '1ms')}
                      className={`w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs font-mono text-[var(--text-primary)] focus:outline-none focus:border-brand-lime cursor-pointer ${
                        aoipProfile === 'dante' ? 'opacity-60 cursor-not-allowed' : ''
                      }`}
                    >
                      <option value="auto">
                        {t('services.pipewire.rtpPtimeAuto', 'Relaxed Auto (2–20ms · ~230 pkt/s · Recommended)')}
                      </option>
                      <option value="4ms">
                        {t('services.pipewire.rtpPtime4ms', 'Balanced Broadcast (4ms · 250 pkt/s)')}
                      </option>
                      <option value="1ms">
                        {t('services.pipewire.rtpPtime1ms', 'Strict AES67 / Dante (1ms · 1000 pkt/s · High CPU)')}
                      </option>
                    </select>
                    <span className="text-[9px] text-[var(--text-secondary)] mt-1 block leading-tight">
                      {(aoipProfile === 'dante' || rtpPtimeMode === '1ms')
                        ? t(
                            'services.pipewire.rtpPtime1msWarn',
                            '⚠️ 1ms fires 1,000 timers/sec. On non-RT kernels or modest NICs this can trigger timer jitter.'
                          )
                        : t(
                            'services.pipewire.rtpPtimeHint',
                            'Relaxed framing packs more audio frames per UDP datagram, reducing interrupt load by 4x between PipeWire Hubs.'
                          )}
                    </span>
                  </div>

                  {/* Receiver Jitter Buffer (sess.latency.msec) */}
                  <div>
                    <div className="flex items-center justify-between mb-1">
                      <label className="block text-[10px] font-bold uppercase text-[var(--text-secondary)]">
                        {t('services.pipewire.jitterBufferLabel', 'Network Jitter Buffer (sess.latency)')}
                      </label>
                      <span className="text-[9px] font-mono text-brand-lime font-bold">
                        {t('services.pipewire.minSafeJitterBadge', 'Min Safe: {{ms}}ms (3×Quantum)', { ms: minSafeJitterMs })}
                      </span>
                    </div>
                    <select
                      value={jitterBufferMs === 'auto' ? 'auto' : String(effectiveJitterMs)}
                      onChange={(e) => {
                        const val = e.target.value;
                        setJitterBufferMs(val === 'auto' ? 'auto' : Number(val));
                      }}
                      className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs font-mono text-[var(--text-primary)] focus:outline-none focus:border-brand-lime cursor-pointer"
                    >
                      <option value="auto">
                        {t('services.pipewire.jitterBufferAuto', 'Auto Safe ({{ms}}ms · 4×Quantum · Recommended)', {
                          ms: autoJitterMs,
                        })}
                      </option>
                      <option value="20" disabled={20 < minSafeJitterMs}>
                        {t('services.pipewire.jitterBuffer20ms', '20ms (Low Latency — requires Quantum ≤ 256)')}
                      </option>
                      <option value="50" disabled={50 < minSafeJitterMs}>
                        {t('services.pipewire.jitterBuffer50ms', '50ms (Medium — requires Quantum ≤ 512)')}
                      </option>
                      <option value="100" disabled={100 < minSafeJitterMs}>
                        {t('services.pipewire.jitterBuffer100ms', '100ms (High Stability — Standard LAN)')}
                      </option>
                      <option value="200">
                        {t('services.pipewire.jitterBuffer200ms', '200ms (Ultra Resilient — Congested LAN)')}
                      </option>
                    </select>
                    <span className="text-[9px] text-[var(--text-secondary)] mt-1 block leading-tight">
                      {t(
                        'services.pipewire.jitterBufferHint',
                        'Guardrail active: buffer is automatically kept ≥ 3×Quantum ({{ms}}ms) to prevent ringbuffer truncation.',
                        { ms: minSafeJitterMs }
                      )}
                    </span>
                  </div>
                </div>
              </div>

              {/* PTPv2 Master Clock & Synchronization Section */}
              <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--glass-border)] space-y-3.5">
                <div className="flex items-center justify-between">
                  <div>
                    <h5 className="text-xs font-bold uppercase tracking-wider text-[var(--text-primary)] flex items-center gap-2">
                      <span>⏱️</span>
                      <span>{t('services.pipewire.ptpMasterSection', 'PTPv2 Master Clock & Synchronization')}</span>
                    </h5>
                    <p className="text-[10px] text-[var(--text-secondary)] mt-0.5">
                      {t('services.pipewire.ptpMasterHelp', 'Synchronize AoIP broadcast streams using precision PTPv2 (IEEE 1588-2008 / AES67).')}
                    </p>
                  </div>

                  {/* Toggle 1: Enable PTP Master Clock */}
                  <label className={`relative inline-flex items-center cursor-pointer ${!canEnableMasterClock ? 'opacity-50 cursor-not-allowed' : ''}`}>
                    <input
                      type="checkbox"
                      disabled={!canEnableMasterClock}
                      checked={ptpEnabled && canEnableMasterClock}
                      onChange={(e) => setPtpEnabled(e.target.checked)}
                      className="sr-only peer"
                    />
                    <div className="w-9 h-5 bg-zinc-700 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-zinc-300 after:border after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-brand-lime"></div>
                  </label>
                </div>

                {!isPtpInstalled ? (
                  <div className="p-2.5 rounded-lg bg-amber-500/10 border border-amber-500/25 text-amber-600 dark:text-amber-300 text-[11px] flex items-center gap-2">
                    <span className="text-sm shrink-0">⚠️</span>
                    <span>{t('services.pipewire.ptpNotInstalled', 'ptp4l utility not found on host. Install linuxptp system package to enable PTP Master Clock.')}</span>
                  </div>
                ) : currentNicPtpSupport === 'none' ? (
                  <div className="p-2.5 rounded-lg bg-red-500/10 border border-red-500/25 text-red-600 dark:text-red-300 text-[11px] flex items-center gap-2">
                    <span className="text-sm shrink-0">🔴</span>
                    <span>{t('services.pipewire.ptpNicNotSupported', 'Selected network interface does not support PTP timestamping.')}</span>
                  </div>
                ) : null}

                {ptpEnabled && canEnableMasterClock && (
                  <div className="space-y-3 pt-2 border-t border-[var(--glass-border)]">
                    {aoipProfile === 'dante' ? (
                      <div className="p-3.5 rounded-xl bg-blue-500/10 border border-blue-500/30 text-blue-500 text-xs space-y-2.5">
                        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                          <div className="flex items-center gap-2 font-bold text-xs text-[var(--text-primary)]">
                            <span>⏱️</span>
                            <span>
                              {forceLocalMaster
                                ? t('services.pipewire.ptpBackupMasterModeLabel', 'PTP Synchronization (BMCA Backup Master · Dante Compatible)')
                                : t('services.pipewire.ptpSlaveModeLabel', 'PTP Synchronization (Slave Only · Dante Compatible)')}
                            </span>
                          </div>
                          <div className="flex items-center gap-1.5 flex-wrap">
                            <span className="px-2 py-0.5 rounded bg-blue-500/20 text-blue-400 font-mono text-[10px] font-bold">
                              {forceLocalMaster ? `serverOnly 0 · Priority ${ptpPriority1}` : 'clientOnly 1 · Priority 254'}
                            </span>
                            {selectedIfaceObj && (
                              (selectedIfaceObj.ptp_support === 'hardware' || selectedIfaceObj.ptp_hardware_capable) ? (
                                <span className="px-2 py-0.5 rounded bg-emerald-500/10 text-emerald-500 border border-emerald-500/30 font-semibold text-[10px]">
                                  {t('services.pipewire.ptpHwCapableBadge', 'Hardware PTP Capable (PHC + phc2sys support)')}
                                </span>
                              ) : (
                                <span className="px-2 py-0.5 rounded bg-amber-500/10 text-amber-500 border border-amber-500/30 font-semibold text-[10px]">
                                  {t('services.pipewire.ptpSwOnlyBadge', 'Software PTP Only (Emulated Clock)')}
                                </span>
                              )
                            )}
                          </div>
                        </div>

                        <p className="text-[11px] text-[var(--text-secondary)] leading-relaxed">
                          {forceLocalMaster
                            ? t('services.pipewire.ptpBackupMasterModeHelp', 'This node is configured as a BMCA backup master (serverOnly=0). It acts as Grandmaster if no external console is broadcasting, and automatically yields back to SLAVE whenever a hardware master (AEQ/Yamaha) is detected.')
                            : t('services.pipewire.ptpSlaveModeHelp', 'Under the Dante profile, this node acts strictly as a PTP client (clientOnly=1, priority=254) to synchronize to the console/Grandmaster without causing clock conflicts.')}
                        </p>

                        {/* Collapsible Lab Override */}
                        <div className="pt-2 border-t border-blue-500/20 flex flex-col gap-1.5">
                          <label className="flex items-center gap-2 cursor-pointer select-none">
                            <input
                              type="checkbox"
                              checked={forceLocalMaster}
                              onChange={(e) => handleForceLocalMasterToggle(e.target.checked)}
                              className="accent-amber-500 w-3.5 h-3.5 cursor-pointer"
                            />
                            <span className="text-[11px] font-semibold text-[var(--text-primary)]">
                              {t('services.pipewire.ptpForceMasterLab', 'Enable BMCA Backup Master (Fallback when external master is off)')}
                            </span>
                          </label>
                          {forceLocalMaster && (
                            <div className="p-2.5 rounded-lg bg-blue-500/15 border border-blue-500/30 text-blue-600 dark:text-blue-300 text-[10px] leading-relaxed">
                              {t(
                                'services.pipewire.ptpForceMasterWarn',
                                'ℹ️ BMCA BACKUP MASTER: Participates in IEEE 1588 BMCA election with priority {{prio}}. If an external hardware console (priority 128) is online, this node automatically defers and synchronizes as a slave.',
                                { prio: ptpPriority1 }
                              )}
                            </div>
                          )}
                        </div>
                      </div>
                    ) : (
                      <>
                        {/* Toggle 2: Auto-inhibition (BMCA) */}
                        <div className="flex items-center justify-between p-2.5 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)]">
                          <div className="pr-4">
                            <label className="text-xs font-semibold text-[var(--text-primary)] block cursor-pointer">
                              {t('services.pipewire.ptpAutoInhibit', 'Auto-inhibit if another Master is detected (BMCA)')}
                            </label>
                            <span className="text-[10px] text-[var(--text-secondary)] block mt-0.5 leading-relaxed">
                              {t('services.pipewire.ptpAutoInhibitHelp', 'Enables Best Master Clock Algorithm negotiation. Prevents clock collisions by yielding if an external Grandmaster is present on the network.')}
                            </span>
                          </div>
                          <label className="relative inline-flex items-center cursor-pointer shrink-0">
                            <input
                              type="checkbox"
                              checked={ptpAutoInhibit}
                              onChange={(e) => setPtpAutoInhibit(e.target.checked)}
                              className="sr-only peer"
                            />
                            <div className="w-8 h-4 bg-zinc-700 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-zinc-300 after:border after:rounded-full after:h-3 after:w-3 after:transition-all peer-checked:bg-brand-lime"></div>
                          </label>
                        </div>

                        {/* Dynamic Master Detection Status Banners */}
                        {!isExternalMasterDetected ? (
                          <div className="p-2.5 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-emerald-600 dark:text-emerald-400 text-xs flex items-center gap-2">
                            <span className="text-sm shrink-0">🟢</span>
                            <span>
                              {isLocalMaster
                                ? t('services.pipewire.ptpStatusLocalMaster', 'This host is currently broadcasting as PTP Master on this interface.')
                                : t('services.pipewire.ptpStatusFree', 'No external PTP clock detected on LAN. This node will act as Grandmaster.')}
                            </span>
                          </div>
                        ) : !ptpAutoInhibit ? (
                          <div className="p-3 rounded-lg bg-red-500/15 border border-red-500/40 text-red-600 dark:text-red-400 text-xs flex items-start gap-2 animate-in fade-in duration-200">
                            <span className="text-base shrink-0">🚨</span>
                            <div>
                              <p className="font-bold">
                                {t(
                                  'services.pipewire.ptpStatusDanger',
                                  'CLOCK COLLISION RISK: Auto-inhibition is disabled while another Grandmaster ({{ip}}) is broadcasting. This will cause packet jitter and packet loss on AES67/Dante receivers unless domain or priority is isolated.',
                                  { ip: detectedMasterIp }
                                )}
                              </p>
                            </div>
                          </div>
                        ) : ptpPriority1 >= 200 ? (
                          <div className="p-2.5 rounded-lg bg-blue-500/10 border border-blue-500/30 text-blue-600 dark:text-blue-300 text-xs flex items-center justify-between gap-2">
                            <div className="flex items-center gap-2">
                              <span className="text-sm shrink-0">⏱️</span>
                              <span>
                                {t(
                                  'services.pipewire.ptpStatusHealthyBackup',
                                  'External PTP Grandmaster active on LAN ({{ip}}). This node is configured as secondary/backup clock (Priority {{prio}}).',
                                  { ip: detectedMasterIp, prio: ptpPriority1 }
                                )}
                              </span>
                            </div>
                            <span className="shrink-0 px-2 py-0.5 rounded bg-blue-500/15 text-blue-400 border border-blue-500/30 text-[10px] font-mono font-bold">
                              BMCA Backup
                            </span>
                          </div>
                        ) : (
                          <div className="p-3 rounded-xl bg-amber-500/10 border border-amber-500/30 text-amber-600 dark:text-amber-400 text-xs flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
                            <div className="flex items-start gap-2">
                              <span className="text-sm shrink-0 mt-0.5">ℹ️</span>
                              <div>
                                <p className="font-semibold leading-snug">
                                  {t(
                                    'services.pipewire.ptpStatusContending',
                                    'External PTP Grandmaster detected on LAN ({{ip}}). Both nodes claim primary priority ({{prio}}). BMCA will negotiate leadership, or you can designate this node as backup.',
                                    { ip: detectedMasterIp, prio: ptpPriority1 }
                                  )}
                                </p>
                              </div>
                            </div>
                            <button
                              type="button"
                              onClick={() => setPtpPriority1(200)}
                              title={t('services.pipewire.ptpSetBackupTitle', 'Set priority to 200 to ensure this node acts as a non-intrusive backup slave')}
                              className="shrink-0 px-2.5 py-1.5 rounded-lg bg-amber-500/20 hover:bg-amber-500/30 text-amber-700 dark:text-amber-300 border border-amber-500/40 text-[11px] font-bold transition-all cursor-pointer flex items-center gap-1.5 self-start sm:self-auto shadow-sm"
                            >
                              <span>🛡️</span>
                              <span>{t('services.pipewire.ptpSetBackupBtn', 'Set Backup Priority (200)')}</span>
                            </button>
                          </div>
                        )}
                      </>
                    )}

                    {/* 3 Intercompatibility Parameters */}
                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-1">
                      {/* Priority 1 */}
                      <div>
                        <div className="flex items-center justify-between mb-1">
                          <label className="block text-[10px] font-bold uppercase text-[var(--text-secondary)]">
                            {t('services.pipewire.ptpPriority1', 'Priority 1 (BMCA)')}
                          </label>
                          {aoipProfile === 'dante' ? (
                            <span className="text-[9px] font-mono text-blue-400 font-bold">
                              {forceLocalMaster ? `[Backup ${ptpPriority1}]` : '[Slave 254]'}
                            </span>
                          ) : ptpPriority1 >= 200 && (
                            <span className="text-[9px] font-mono text-emerald-500 font-bold">
                              [Backup]
                            </span>
                          )}
                        </div>
                        <input
                          type="number"
                          min={0}
                          max={255}
                          disabled={aoipProfile === 'dante' && !forceLocalMaster}
                          value={aoipProfile === 'dante' ? (forceLocalMaster ? ptpPriority1 : 254) : ptpPriority1}
                          onChange={(e) => setPtpPriority1(Math.max(0, Math.min(255, Number(e.target.value) || 0)))}
                          className={`w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs font-mono text-[var(--text-primary)] focus:outline-none focus:border-brand-lime ${
                            aoipProfile === 'dante' && !forceLocalMaster ? 'opacity-60 cursor-not-allowed' : ''
                          }`}
                        />
                        <span className="text-[9px] text-[var(--text-secondary)] mt-0.5 block leading-tight">
                          {aoipProfile === 'dante'
                            ? (forceLocalMaster
                                ? t('services.pipewire.ptpBackupPriorityHelp', 'BMCA backup master priority (0-255; lower = higher priority). 253 yields to hardware Dante consoles (typically 247-252) and leads only if no hardware master is present.')
                                : t('services.pipewire.ptpSlavePriorityHelp', 'Locked to 254 (passive client) in Dante profile.'))
                            : t('services.pipewire.ptpPriority1Help', 'BMCA preference (0-255). 128 is default; 64 for primary, 200 for backup.')}
                        </span>
                      </div>

                      {/* Domain */}
                      <div>
                        <div className="flex items-center justify-between mb-1">
                          <label className="block text-[10px] font-bold uppercase text-[var(--text-secondary)]">
                            {t('services.pipewire.ptpDomain', 'PTP Domain')}
                          </label>
                          {aoipProfile === 'dante' && (
                            <span className="text-[9px] font-mono text-blue-400 font-bold">
                              [Domain 0]
                            </span>
                          )}
                        </div>
                        <input
                          type="number"
                          min={0}
                          max={127}
                          disabled={aoipProfile === 'dante'}
                          value={aoipProfile === 'dante' ? 0 : ptpDomain}
                          onChange={(e) => setPtpDomain(Math.max(0, Math.min(127, Number(e.target.value) || 0)))}
                          className={`w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs font-mono text-[var(--text-primary)] focus:outline-none focus:border-brand-lime ${
                            aoipProfile === 'dante' ? 'opacity-60 cursor-not-allowed' : ''
                          }`}
                        />
                        <span className="text-[9px] text-[var(--text-secondary)] mt-0.5 block leading-tight">
                          {aoipProfile === 'dante'
                            ? 'Dante standard domain 0 (strictly locked).'
                            : t('services.pipewire.ptpDomainHelp', 'PTP domain (0-127). Domain 0 is AES67 / Dante default.')}
                        </span>
                      </div>

                      {/* Profile */}
                      <div>
                        <div className="flex items-center justify-between mb-1">
                          <label className="block text-[10px] font-bold uppercase text-[var(--text-secondary)]">
                            {t('services.pipewire.ptpProfile', 'PTP Profile')}
                          </label>
                          {aoipProfile === 'dante' && (
                            <span className="text-[9px] font-mono text-blue-400 font-bold">
                              [AES67]
                            </span>
                          )}
                        </div>
                        <select
                          value={aoipProfile === 'dante' ? 'aes67' : ptpProfile}
                          disabled={aoipProfile === 'dante'}
                          onChange={(e) => setPtpProfile(e.target.value)}
                          className={`w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs font-mono text-[var(--text-primary)] focus:outline-none focus:border-brand-lime cursor-pointer ${
                            aoipProfile === 'dante' ? 'opacity-60 cursor-not-allowed' : ''
                          }`}
                        >
                          <option value="aes67">{t('services.pipewire.ptpProfileAes67', 'AES67 Media (8 sync/s · DSCP 46/34)')}</option>
                          <option value="ieee1588">{t('services.pipewire.ptpProfileIeee1588', 'IEEE 1588 Default (1 sync/s)')}</option>
                        </select>
                      </div>
                    </div>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>

        {/* ── Section 3: Virtual Sinks Manager ── */}
        <div className="bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-xl p-4 shadow-sm space-y-4">
          <div className="border-b border-[var(--glass-border)] pb-2 flex items-center justify-between">
            <div>
              <h4 className="text-xs font-black uppercase tracking-wider text-brand-lime flex items-center gap-2">
                <span>🎚️</span>
                {t('services.pipewire.virtualSinksSection', '3. Virtual Sinks Manager')}
              </h4>
              <p className="text-[10px] text-[var(--text-secondary)] mt-0.5">
                {t('services.pipewire.virtualSinksHelp', 'Virtual audio endpoints available for routing, application capture, and broadcast distribution.')}
              </p>
            </div>

            <div className="flex items-center gap-2">
              {aes67Enabled && (
                <button
                  type="button"
                  onClick={handleRecalculateRoutes}
                  title={t('services.pipewire.recalculatePrefixTitle', 'Recalculate canonical prefix from NIC and re-seed all sink routes')}
                  className="px-2.5 py-1.5 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)] hover:border-brand-lime text-xs font-mono font-medium text-[var(--text-secondary)] hover:text-brand-lime transition-all cursor-pointer flex items-center gap-1.5 shadow-sm"
                >
                  <span>↻</span>
                  <span>{t('services.pipewire.recalcAllSinks', 'Recalc Sinks')}</span>
                </button>
              )}
              <button
                type="button"
                onClick={handleAddSink}
                className="px-2.5 py-1.5 rounded-lg bg-brand-lime/10 text-brand-lime hover:bg-brand-lime/20 border border-brand-lime/30 text-xs font-bold flex items-center gap-1.5 transition-all cursor-pointer"
              >
                <PlusIcon size={13} />
                {t('services.pipewire.addSink', 'Add Virtual Sink')}
              </button>
            </div>
          </div>

          <div className="space-y-3">
            {virtualSinks.map((sink, idx) => (
              <div
                key={idx}
                className="bg-[var(--input-bg)]/60 border border-[var(--glass-border)] rounded-xl p-3.5 space-y-3"
              >
                <div className="flex items-center justify-between gap-3">
                  <div className="flex items-center gap-2">
                    <span className="w-5 h-5 rounded-full bg-brand-lime/10 text-brand-lime text-[10px] font-mono font-bold flex items-center justify-center border border-brand-lime/30">
                      #{idx + 1}
                    </span>
                    <span className="text-xs font-bold text-[var(--text-primary)]">
                      {sink.name || sink.id || `Sink ${idx + 1}`}
                    </span>
                  </div>

                  {virtualSinks.length > 1 && (
                    <button
                      type="button"
                      onClick={() => handleRemoveSink(idx)}
                      className="text-[var(--text-secondary)] hover:text-red-400 p-1 rounded-md transition-colors cursor-pointer"
                      title={t('services.pipewire.removeSink', 'Remove sink')}
                    >
                      <TrashIcon size={14} />
                    </button>
                  )}
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-12 gap-3">
                  <div className="sm:col-span-4">
                    <label className="block text-[10px] font-bold uppercase text-[var(--text-secondary)] mb-1">
                      {t('services.pipewire.sinkId', 'Node Identifier (ID)')} <span className="text-red-400">*</span>
                    </label>
                    <input
                      type="text"
                      required
                      pattern="^[a-zA-Z0-9_\-]+$"
                      title={t('services.pipewire.sinkIdPatternError', 'Only letters, numbers, underscores and dashes allowed')}
                      value={sink.id}
                      onChange={(e) => handleSinkChange(idx, 'id', e.target.value.replace(/[^a-zA-Z0-9_\-]/g, ''))}
                      className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs font-mono text-[var(--text-primary)] focus:outline-none focus:border-brand-lime transition-colors"
                      placeholder="mix_bus"
                    />
                  </div>

                  <div className="sm:col-span-5">
                    <label className="block text-[10px] font-bold uppercase text-[var(--text-secondary)] mb-1">
                      {t('services.pipewire.sinkDescription', 'Human Readable Description')} <span className="text-red-400">*</span>
                    </label>
                    <input
                      type="text"
                      required
                      value={sink.name}
                      onChange={(e) => handleSinkChange(idx, 'name', e.target.value)}
                      className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs text-[var(--text-primary)] focus:outline-none focus:border-brand-lime transition-colors"
                      placeholder="Master Mix Bus"
                    />
                  </div>

                  <div className="sm:col-span-3">
                    <label className="block text-[10px] font-bold uppercase text-[var(--text-secondary)] mb-1">
                      {t('services.pipewire.sinkChannels', 'Audio Channels')}
                    </label>
                    <select
                      value={sink.channels}
                      onChange={(e) => handleSinkChange(idx, 'channels', Number(e.target.value))}
                      className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs font-mono text-[var(--text-primary)] focus:outline-none focus:border-brand-lime transition-colors cursor-pointer"
                    >
                      <option value={1}>1 (Mono)</option>
                      <option value={2}>2 (Stereo FL/FR)</option>
                      <option value={4}>4 (Quad FL/FR/RL/RR)</option>
                      <option value={6}>6 (5.1 Surround)</option>
                      <option value={8}>8 (7.1 Surround / Octo)</option>
                    </select>
                  </div>
                </div>

                {/* Per-sink AES67 Transmitter Parameters if Global AES67 enabled */}
                {aes67Enabled && (
                  <div className="mt-2 pt-2 border-t border-[var(--glass-border)] bg-[var(--bg-card)]/40 p-2.5 rounded-lg space-y-2.5">
                    <label className="flex items-center gap-2 cursor-pointer select-none">
                      <input
                        type="checkbox"
                        checked={sink.aes67_enabled}
                        onChange={(e) => handleSinkChange(idx, 'aes67_enabled', e.target.checked)}
                        className="accent-brand-lime w-3.5 h-3.5 cursor-pointer"
                      />
                      <span className="text-xs font-bold text-brand-lime flex items-center gap-1.5">
                        <span>📻</span>
                        {t('services.pipewire.sinkAes67Enable', 'Broadcast via AES67 / Dante (RTP Multicast)')}
                      </span>
                    </label>

                    {sink.aes67_enabled && (
                      <div className="space-y-2 pt-1">
                        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                          <div>
                            <label className="block text-[10px] font-bold uppercase text-[var(--text-secondary)] mb-1">
                              {t('services.pipewire.multicastIp', 'Multicast IP')}
                            </label>
                            <input
                              type="text"
                              required
                              value={sink.multicast_ip || `${baseMulticastPrefix.trim().replace(/\.$/, '')}.${idx + 1}`}
                              onChange={(e) => handleSinkChange(idx, 'multicast_ip', e.target.value)}
                              onBlur={() => validateSinkMulticast(idx, sink.multicast_ip, sink.rtp_port)}
                              className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2 py-1 text-xs font-mono text-[var(--text-primary)] focus:outline-none focus:border-brand-lime"
                              placeholder="239.69.1.10"
                            />
                            {sinkValidationFeedback[idx] && (
                              <div className="mt-1">
                                {sinkValidationFeedback[idx].collision ? (
                                  <p className="text-[10px] text-red-500 font-bold leading-tight">
                                    🚫 {sinkValidationFeedback[idx].message}
                                  </p>
                                ) : sinkValidationFeedback[idx].is_reserved ? (
                                  <p className="text-[10px] text-red-400 font-bold leading-tight">
                                    ⚠️ {sinkValidationFeedback[idx].message}
                                  </p>
                                ) : sinkValidationFeedback[idx].advisory_same_ip ? (
                                  <p className="text-[10px] text-amber-500 font-medium leading-tight">
                                    ℹ️ {sinkValidationFeedback[idx].message}
                                  </p>
                                ) : !sinkValidationFeedback[idx].valid ? (
                                  <p className="text-[10px] text-red-400 font-bold leading-tight">
                                    ❌ {sinkValidationFeedback[idx].message}
                                  </p>
                                ) : null}
                              </div>
                            )}
                          </div>

                          <div>
                            <label className="block text-[10px] font-bold uppercase text-[var(--text-secondary)] mb-1">
                              {t('services.pipewire.rtpPort', 'RTP Port')}
                            </label>
                            <input
                              type="number"
                              required
                              min={1024}
                              max={65535}
                              value={aoipProfile === 'dante' ? 5004 : (sink.rtp_port || 5004)}
                              disabled={aoipProfile === 'dante'}
                              onChange={(e) => handleSinkChange(idx, 'rtp_port', Number(e.target.value))}
                              onBlur={() => validateSinkMulticast(idx, sink.multicast_ip, sink.rtp_port)}
                              className={`w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2 py-1 text-xs font-mono text-[var(--text-primary)] focus:outline-none focus:border-brand-lime ${
                                aoipProfile === 'dante' ? 'opacity-70 cursor-not-allowed bg-[var(--bg-card)]' : ''
                              }`}
                              placeholder="5004"
                            />
                            {aoipProfile === 'ravenna' && Number(sink.rtp_port || 5004) !== 5004 && (
                              <p className="text-[10px] text-amber-400/80 mt-1 flex items-center gap-1">
                                <span>ℹ️</span>
                                <span>{t('services.pipewire.nonStandardPortNotice', 'Non-standard AES67 port (standard is 5004)')}</span>
                              </p>
                            )}
                          </div>

                          <div>
                            <label className="block text-[10px] font-bold uppercase text-[var(--text-secondary)] mb-1">
                              {t('services.pipewire.sapName', 'SAP Broadcast Name')}
                            </label>
                            <div className="flex items-center">
                              <span className="px-2.5 py-1 bg-[var(--bg-card)] border border-r-0 border-[var(--glass-border)] rounded-l-lg text-xs font-mono font-bold text-brand-lime flex items-center gap-1 select-none whitespace-nowrap">
                                🖥️ {hostName}
                              </span>
                              <input
                                type="text"
                                required
                                value={cleanSapSuffix(sink.sap_name, hostName, sink.id)}
                                onChange={(e) => handleSinkChange(idx, 'sap_name', `${hostName} ${e.target.value}`.trim())}
                                className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-r-lg px-2 py-1 text-xs text-[var(--text-primary)] focus:outline-none focus:border-brand-lime"
                                placeholder={`aes_${sink.id}`}
                              />
                            </div>
                            <div className="text-[10px] font-mono text-[var(--text-secondary)] mt-0.5 truncate">
                              {t('services.pipewire.sdpSessionPreview', 'SDP Session')}: <span className="text-brand-lime font-bold">s={hostName} {cleanSapSuffix(sink.sap_name, hostName, sink.id) || sink.id}</span>
                            </div>
                          </div>
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            ))}
          </div>

          {internalCollisions.length > 0 && (
            <div className="p-3 rounded-xl bg-red-500/10 border border-red-500/30 text-red-500 text-xs flex items-start gap-2.5 mt-2 animate-in fade-in duration-200">
              <span className="text-base shrink-0">🚫</span>
              <div>
                <p className="font-bold">
                  {t('services.pipewire.internalCollisionError', 'Duplicate Multicast IP / Port route detected within this Hub. Each AES67 stream must have a unique destination IP.')}
                </p>
                <p className="text-[11px] opacity-80 mt-0.5 font-mono">
                  {internalCollisions.map(([key]) => key).join(', ')}
                </p>
              </div>
            </div>
          )}
        </div>

        {/* ── Section 4: Remote AoIP Sinks (Network Audio Rx) ── */}
        {aes67Enabled && (
          <div className="bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-xl p-4 shadow-sm space-y-4">
            <div className="border-b border-[var(--glass-border)] pb-2 flex items-center justify-between flex-wrap gap-2">
              <div>
                <h4 className="text-xs font-black uppercase tracking-wider text-purple-400 flex items-center gap-2">
                  <span>📡</span>
                  {t('services.pipewire.remoteSinksSection', '4. Remote AoIP Sinks (Network Audio Rx)')}
                </h4>
                <p className="text-[10px] text-[var(--text-secondary)] mt-0.5">
                  {t('services.pipewire.remoteSinksHelp', 'Persistent remote RTP/AES67 streams ingested into this Hub from other network nodes.')}
                </p>
              </div>

              <div className="flex items-center gap-2">
                {/* SAP Network Discovery Selector */}
                {(() => {
                  const unconfigured = discoveredStreams.filter(
                    (ds: any) => !ds.is_local && !remoteSinks.some((rs) => rs.multicast_ip === ds.multicast_ip && rs.rtp_port === ds.rtp_port)
                  );
                  return (
                    <div className="flex items-center gap-1.5">
                      <select
                        onChange={(e) => {
                          const val = e.target.value;
                          if (!val) return;
                          const found = unconfigured.find((s) => `${s.multicast_ip}:${s.rtp_port}` === val);
                          if (found) {
                            handleImportDiscoveredStream(found);
                          }
                          e.target.value = '';
                        }}
                        defaultValue=""
                        className="bg-[var(--input-bg)] border border-[var(--glass-border)] hover:border-purple-400 text-xs font-mono text-[var(--text-primary)] rounded-lg px-2 py-1.5 transition-colors cursor-pointer outline-none max-w-[210px] truncate"
                      >
                        <option value="" disabled>
                          📡 {t('services.pipewire.importSapStream', 'Import from Network (SAP)')} ({unconfigured.length})
                        </option>
                        {unconfigured.length === 0 ? (
                          <option value="" disabled>
                            {t('services.pipewire.noDiscoveredStreams', 'No new SAP streams detected on LAN')}
                          </option>
                        ) : (
                          unconfigured.map((ds: any) => (
                            <option key={`${ds.multicast_ip}:${ds.rtp_port}`} value={`${ds.multicast_ip}:${ds.rtp_port}`}>
                              {ds.session_name || ds.sap_name || `${ds.multicast_ip}:${ds.rtp_port}`} ({ds.channels}ch)
                            </option>
                          ))
                        )}
                      </select>

                      <button
                        type="button"
                        onClick={fetchAoIpDiscovery}
                        disabled={isLoadingDiscovery}
                        title={t('services.pipewire.refreshDiscovery', 'Refresh network discovery')}
                        className="p-1.5 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)] hover:border-purple-400 text-[var(--text-secondary)] hover:text-purple-400 transition-colors cursor-pointer"
                      >
                        <span className={isLoadingDiscovery ? 'animate-spin inline-block' : ''}>↻</span>
                      </button>
                    </div>
                  );
                })()}

                <button
                  type="button"
                  onClick={handleAddRemoteSink}
                  className="px-2.5 py-1.5 rounded-lg bg-purple-500/10 text-purple-400 hover:bg-purple-500/20 border border-purple-500/30 text-xs font-bold flex items-center gap-1.5 transition-all cursor-pointer"
                >
                  <PlusIcon size={13} />
                  {t('services.pipewire.addRemoteSink', 'Add Remote Sink (Manual)')}
                </button>
              </div>
            </div>

            {remoteSinks.length === 0 ? (
              <div className="p-4 rounded-xl bg-[var(--input-bg)]/40 border border-dashed border-[var(--glass-border)] text-center text-xs text-[var(--text-secondary)]">
                <span className="text-xl block mb-1">📻</span>
                <p className="font-semibold text-[var(--text-primary)]">
                  {t('services.pipewire.noRemoteSinksTitle', 'No Remote AoIP Sinks Configured')}
                </p>
                <p className="text-[11px] mt-0.5 max-w-md mx-auto">
                  {t('services.pipewire.noRemoteSinks', 'Add a remote RTP/AES67 stream manually or import one from network SAP announcements to persist audio ingestion on boot.')}
                </p>
              </div>
            ) : (
              <div className="space-y-3">
                {remoteSinks.map((rs, idx) => (
                  <div
                    key={idx}
                    className="bg-[var(--input-bg)]/60 border border-[var(--glass-border)] rounded-xl p-3.5 space-y-3"
                  >
                    <div className="flex items-center justify-between gap-3">
                      <div className="flex items-center gap-2">
                        <span className="w-5 h-5 rounded-full bg-purple-500/10 text-purple-400 text-[10px] font-mono font-bold flex items-center justify-center border border-purple-500/30">
                          #{idx + 1}
                        </span>
                        <span className="text-xs font-bold text-[var(--text-primary)]">
                          {rs.name || rs.id || `Remote Sink ${idx + 1}`}
                        </span>
                        {rs.sap_name && (
                          <span className="px-2 py-0.5 rounded-full text-[9px] font-mono bg-purple-500/10 text-purple-300 border border-purple-500/30">
                            SAP: {rs.sap_name}
                          </span>
                        )}
                      </div>

                      <button
                        type="button"
                        onClick={() => handleRemoveRemoteSink(idx)}
                        className="text-[var(--text-secondary)] hover:text-red-400 p-1 rounded-md transition-colors cursor-pointer"
                        title={t('services.pipewire.remoteRemove', 'Remove remote sink')}
                      >
                        <TrashIcon size={14} />
                      </button>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-12 gap-3">
                      <div className="sm:col-span-4">
                        <label className="block text-[10px] font-bold uppercase text-[var(--text-secondary)] mb-1">
                          {t('services.pipewire.remoteSinkId', 'Node Identifier (ID)')} <span className="text-red-400">*</span>
                        </label>
                        <input
                          type="text"
                          required
                          pattern="^[a-zA-Z0-9_\-]+$"
                          value={rs.id}
                          onChange={(e) => handleRemoteSinkChange(idx, 'id', e.target.value.replace(/[^a-zA-Z0-9_\-]/g, ''))}
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs font-mono text-[var(--text-primary)] focus:outline-none focus:border-brand-lime"
                          placeholder="remote_test1_aes"
                        />
                      </div>

                      <div className="sm:col-span-5">
                        <label className="block text-[10px] font-bold uppercase text-[var(--text-secondary)] mb-1">
                          {t('services.pipewire.remoteSinkName', 'Description / Stream Name')} <span className="text-red-400">*</span>
                        </label>
                        <input
                          type="text"
                          required
                          value={rs.name}
                          onChange={(e) => handleRemoteSinkChange(idx, 'name', e.target.value)}
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs text-[var(--text-primary)] focus:outline-none focus:border-brand-lime"
                          placeholder="Test1 AES67 Stream"
                        />
                      </div>

                      <div className="sm:col-span-3">
                        <label className="block text-[10px] font-bold uppercase text-[var(--text-secondary)] mb-1">
                          {t('services.pipewire.remoteChannels', 'Channels')}
                        </label>
                        <select
                          value={rs.channels}
                          onChange={(e) => handleRemoteSinkChange(idx, 'channels', Number(e.target.value))}
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs font-mono text-[var(--text-primary)] focus:outline-none focus:border-brand-lime cursor-pointer"
                        >
                          <option value={1}>1 (Mono)</option>
                          <option value={2}>2 (Stereo)</option>
                          <option value={4}>4 (Quad)</option>
                          <option value={6}>6 (5.1 Surround)</option>
                          <option value={8}>8 (Octa / MultiTrack)</option>
                        </select>
                      </div>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-12 gap-3 pt-1">
                      <div className="sm:col-span-5">
                        <label className="block text-[10px] font-bold uppercase text-[var(--text-secondary)] mb-1">
                          {t('services.pipewire.remoteMulticastIp', 'Multicast IP (Rx)')} <span className="text-red-400">*</span>
                        </label>
                        <input
                          type="text"
                          required
                          value={rs.multicast_ip}
                          onChange={(e) => handleRemoteSinkChange(idx, 'multicast_ip', e.target.value.trim())}
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs font-mono text-[var(--text-primary)] focus:outline-none focus:border-brand-lime"
                          placeholder="239.69.11.1"
                        />
                      </div>

                      <div className="sm:col-span-3">
                        <label className="block text-[10px] font-bold uppercase text-[var(--text-secondary)] mb-1">
                          {t('services.pipewire.remoteRtpPort', 'RTP Port')} <span className="text-red-400">*</span>
                        </label>
                        <input
                          type="number"
                          required
                          min={1024}
                          max={65535}
                          value={rs.rtp_port}
                          onChange={(e) => handleRemoteSinkChange(idx, 'rtp_port', Number(e.target.value))}
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs font-mono text-[var(--text-primary)] focus:outline-none focus:border-brand-lime"
                        />
                      </div>

                      <div className="sm:col-span-4">
                        <label className="block text-[10px] font-bold uppercase text-[var(--text-secondary)] mb-1">
                          {t('services.pipewire.remoteFormat', 'Audio Format')}
                        </label>
                        <select
                          value={rs.format}
                          onChange={(e) => handleRemoteSinkChange(idx, 'format', e.target.value as any)}
                          className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs font-mono text-[var(--text-primary)] focus:outline-none focus:border-brand-lime cursor-pointer"
                        >
                          <option value="S24BE">S24BE (AES67 standard L24)</option>
                          <option value="S16BE">S16BE (Standard L16)</option>
                        </select>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* ── Section 5: Dedicated Log Storage Volume ── */}
        <div className="bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-xl p-4 shadow-sm space-y-3">
          <div className="border-b border-[var(--glass-border)] pb-2 flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-orange-400" />
            <h4 className="text-xs font-black uppercase tracking-wider text-orange-400">
              5. {t('services.pipewire.logStorageTitle', 'Log Storage Volume')}
            </h4>
          </div>

          <div>
            <label className="block text-[11px] font-bold uppercase text-[var(--text-secondary)] mb-1">
              {t('services.pipewire.logStorage', 'Log Storage Drive')}
            </label>
            <SearchableSelect
              accent="lime"
              wrapLabels
              maxDropdownWidth={420}
              value={logStorageId ? String(logStorageId) : ''}
              onChange={(val) => setLogStorageId(val ? Number(val) : null)}
              buttonClassName="px-3 py-2"
              options={[
                { value: '', label: t('common.default', 'Default (Host / data/logs)') },
                ...storages.filter((s: any) => s.type === 'logs').map((s: any) => ({
                  value: String(s.id),
                  label: `${s.name} (${s.path})${s.is_default ? ` [${t('common.default', 'Default')}]` : ''}`,
                })),
              ]}
            />
            <span className="text-[10px] text-[var(--text-secondary)] mt-1 block">
              {t('services.pipewire.logStorageDesc', 'Stores PipeWire process logs and stdout/stderr with automated log rotation.')}
            </span>
          </div>
        </div>

        {/* ── Section 6: Lifecycle, Boot Order & Watchdog ── */}
        <div className="bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-xl p-4 shadow-sm space-y-3">
          <div className="border-b border-[var(--glass-border)] pb-2 flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-emerald-400" />
            <h4 className="text-xs font-black uppercase tracking-wider text-emerald-400">
              6. {t('services.pipewire.lifecycleTitle', 'Lifecycle, Boot Order & Watchdog')}
            </h4>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-4 text-xs">
            <div className="flex items-center gap-6 flex-wrap">
              <label className={`flex items-center gap-2 select-none ${haEnabled && haPolicy === 'master_only' ? 'opacity-45 cursor-not-allowed' : 'cursor-pointer'}`}>
                <input
                  type="checkbox"
                  disabled={haEnabled && haPolicy === 'master_only'}
                  checked={!(haEnabled && haPolicy === 'master_only') && autoStart}
                  onChange={(e) => setAutoStart(e.target.checked)}
                  className="accent-brand-lime w-4 h-4 cursor-pointer disabled:cursor-not-allowed"
                />
                <span className="font-bold uppercase tracking-wide text-xs">
                  {t('services.autoStart', 'Auto-start on Boot')}
                </span>
                {haEnabled && haPolicy === 'master_only' && (
                  <span className="text-[9px] font-mono font-bold uppercase px-1.5 py-0.5 rounded bg-brand-orange/15 text-brand-orange border border-brand-orange/30">
                    {t('ha.form.managedByHaBadge', 'Managed by HA')}
                  </span>
                )}
              </label>

              <label className="flex items-center gap-2 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={watchdogEnabled}
                  onChange={(e) => setWatchdogEnabled(e.target.checked)}
                  className="accent-brand-lime w-4 h-4 cursor-pointer"
                />
                <span className="font-bold uppercase tracking-wide text-xs">
                  {t('services.watchdog', 'Watchdog Restart')}
                </span>
              </label>
            </div>

            <div className="flex items-center gap-4 flex-wrap">
              <div className="flex items-center gap-1.5">
                <label className="text-[10px] uppercase font-bold text-[var(--text-secondary)] shrink-0">
                  {t('services.startupOrder', 'Order')}:
                </label>
                <input
                  type="number"
                  min={1}
                  max={100}
                  value={startupOrder}
                  onChange={(e) => setStartupOrder(Number(e.target.value))}
                  className="w-14 bg-[var(--input-bg)] border border-[var(--glass-border)] rounded px-2 py-1 text-xs text-center font-mono focus:border-brand-lime outline-none"
                />
              </div>

              <div className="flex items-center gap-1.5">
                <label className="text-[10px] uppercase font-bold text-[var(--text-secondary)] shrink-0">
                  {t('services.startupDelay', 'Delay (s)')}:
                </label>
                <input
                  type="number"
                  min={0}
                  max={300}
                  value={startupDelay}
                  onChange={(e) => setStartupDelay(Number(e.target.value))}
                  className="w-14 bg-[var(--input-bg)] border border-[var(--glass-border)] rounded px-2 py-1 text-xs text-center font-mono focus:border-brand-lime outline-none"
                />
              </div>

              <div className="flex items-center gap-1.5">
                <label className="text-[10px] uppercase font-bold text-[var(--text-secondary)] shrink-0">
                  {t('common.retries', 'Reintentos')}:
                </label>
                <input
                  type="number"
                  min={-1}
                  max={50}
                  value={watchdogRetries}
                  onChange={(e) => setWatchdogRetries(Number(e.target.value))}
                  className="w-14 bg-[var(--input-bg)] border border-[var(--glass-border)] rounded px-2 py-1 text-xs text-center font-mono focus:border-brand-lime outline-none"
                  title="-1 para reintentos infinitos"
                />
              </div>
            </div>
          </div>
        </div>

        <ServiceHaSection
          API={API}
          haEnabled={haEnabled}
          haTriggerKey={haTriggerKey}
          haPolicy={haPolicy}
          haCriticalForHealth={haCriticalForHealth}
          autoStart={autoStart}
          selectedBuild={availableBuilds.find((b) => b.id === buildId) || null}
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
          className="px-4 py-2 rounded-xl text-xs font-semibold text-[var(--text-secondary)] hover:text-[var(--text-primary)] bg-white/5 hover:bg-white/10 transition-all cursor-pointer"
        >
          {t('common.cancel', 'Cancel')}
        </button>
        <button
          type="submit"
          disabled={
            isNicConflict ||
            internalCollisions.length > 0 ||
            Boolean(alias && alias.trim() && (alias.trim().length > 12 || !/^[a-zA-Z0-9\s-_]+$/.test(alias.trim())))
          }
          className="px-5 py-2 rounded-xl text-xs font-black uppercase tracking-wider bg-brand-lime text-black hover:opacity-90 transition-all shadow-md cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
        >
          {isEditing
            ? t('common.save', 'Save Changes')
            : t('services.createService', 'Create Service')}
        </button>
      </div>
    </form>
  );
};
