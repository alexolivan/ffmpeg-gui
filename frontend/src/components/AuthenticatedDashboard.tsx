import React, { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import Sidebar from './Sidebar';
import ProcessConfigForm from './ProcessConfigForm';
import { ScheduledTasks } from './ScheduledTasks';
import { useBuilds } from '../hooks/useBuilds';
import { useProcesses } from '../hooks/useProcesses';
import {
  canAccessDomain,
  canAccessLogsView,
  canCreateService,
  getDomainLevel,
  getServiceLevel,
  hasAnyProcessAccess,
  hasAnyServiceAccess,
  hasAnyTaskAccess,
  hasMinLevel,
  type EdgePermissionsSummary,
} from '../utils/permissions';
import { DashboardView } from './views/DashboardView';
import { ServicesView } from './views/ServicesView';
import { SettingsView } from './views/SettingsView';
import { HardwareIOView } from './views/HardwareIOView';
import { ForgeView } from './views/ForgeView';
import { MediaManagerView } from './views/MediaManagerView';
import { LogsView } from './views/LogsView';
import { FfmpegPreviewModal } from './modals/FfmpegPreviewModal';
import { MediaMtxPreviewModal } from './modals/MediaMtxPreviewModal';
import { IcecastPreviewModal } from './modals/IcecastPreviewModal';
import { DesktopPreviewModal } from './modals/DesktopPreviewModal';
import { KioskPreviewModal } from './modals/KioskPreviewModal';
import { PipeWirePreviewModal } from './modals/PipeWirePreviewModal';
import { ServiceTypePickerModal } from './modals/ServiceTypePickerModal';
import { MediaMtxConfigForm } from './forms/MediaMtxConfigForm';
import { IcecastConfigForm } from './forms/IcecastConfigForm';
import { DesktopConfigForm } from './forms/DesktopConfigForm';
import { KioskConfigForm } from './forms/KioskConfigForm';
import { PipeWireConfigForm } from './forms/PipeWireConfigForm';
import { normalizeBroadcastStandard, resolveDefaultDecklinkFormat } from '../utils/broadcastStandard';
import { formatApiErrorDetail } from '../utils/haHelpers';
import { HaDeleteServiceModal } from './common/HaDeleteServiceModal';
import { HaEditLockBanner, type HaLockChangeState } from './common/HaEditLockBanner';

const API = '';

interface AuthenticatedDashboardProps {
  settings: any;
  onUpdateSettings: (newSettings: any) => Promise<void>;
  handleLogoUpload: (e: React.ChangeEvent<HTMLInputElement>) => Promise<void>;
  onLogout?: () => void;
  isCloudHubSession?: boolean;
  permissions?: EdgePermissionsSummary | null;
  newPassword: string;
  setNewPassword: (v: string) => void;
  confirmPassword: string;
  setConfirmPassword: (v: string) => void;
  passwordError: string;
  setPasswordError: (v: string) => void;
  passwordSuccess: string;
  setPasswordSuccess: (v: string) => void;
}

export const AuthenticatedDashboard: React.FC<AuthenticatedDashboardProps> = ({
  settings,
  onUpdateSettings,
  handleLogoUpload,
  onLogout,
  isCloudHubSession = false,
  permissions,
  newPassword,
  setNewPassword,
  confirmPassword,
  setConfirmPassword,
  passwordError,
  setPasswordError,
  passwordSuccess,
  setPasswordSuccess,
}) => {
  const { t } = useTranslation();

  const alertUpdateFailure = async (res: Response, fallbackPrefix: string) => {
    if (res.status === 409) {
      alert(
        t(
          'common.concurrencyConflict',
          'This item was modified by another session. Please close and reopen it to load the latest changes before saving.'
        )
      );
      return;
    }
    const errData = await res.json().catch(() => ({}));
    alert(`${fallbackPrefix}: ${formatApiErrorDetail(errData.detail, 'Unknown error')}`);
  };
  const [activeView, setActiveView] = useState('dashboard');
  const [showEnvModal, setShowEnvModal] = useState(false);
  const [haDeleteTarget, setHaDeleteTarget] = useState<any | null>(null);
  const [haLockState, setHaLockState] = useState<HaLockChangeState>({
    lockToken: null,
    readOnly: false,
    degradedMode: false,
    zeroPeerBypass: false,
  });
  const [haLockReleased, setHaLockReleased] = useState<boolean>(false);

  const handleHaLockChange = useCallback((state: HaLockChangeState) => {
    setHaLockState(state);
  }, []);
  const [selectedLinuxDistro, setSelectedLinuxDistro] = useState<'debian' | 'fedora' | 'arch'>('debian');
  const [creationServiceType, setCreationServiceType] = useState<
    'ffmpeg_stream' | 'mediamtx_hub' | 'icecast_server' | 'desktop' | 'kiosk_browser' | 'pipewire_hub'
  >('ffmpeg_stream');
  const [creationStep, setCreationStep] = useState<'picker' | 'form'>('picker');

  const {
    builds,
    diskInfo,
    buildDeps,
    checkStatus,
    capabilities,
    terminalBuild,
    setTerminalBuild,
    validationResult,
    setValidationResult,
    showBuildForm,
    setShowBuildForm,
    editingBuild,
    setEditingBuild,
    importRecipeRef,
    refreshBuilds,
    refreshDiskInfo,
    handleCreateBuild,
    handleUpdateBuild,
    handleCompile,
    handleRollback,
    handleScheduleBuild,
    handleStopBuild,
    handleCleanSources,
    handleValidate,
    handleSetDefault,
    handleDeleteBuild,
    handleToggleBuildHa,
    handleSyncHaBuilds,
    handleImportRecipeChange,
    handleExportRecipe,
    fetchDeps,
  } = useBuilds(activeView);

  const {
    telemetry,
    taskExecutions,
    upcomingTasks,
    systemTelemetry,
    taskStats,
    selectedProcess,
    setSelectedProcess,
    logs,
    showAddModal,
    setShowAddModal,
    editingProcess,
    setEditingProcess,
    importFileRef,
    handleDeleteProcess,
    handleStartService,
    handleStopService,
    handleCloneProcess,
    handleRestartService,
    handleReloadService,
    handleHaArmService,
    reloadingIds,
    reloadedAckIds,
    handleImportFileChange,
    actionPending,
  } = useProcesses();

  const allowedViews = [
    {
      id: 'dashboard',
      ok: canAccessDomain(permissions, 'dashboard', 'monitor') || hasAnyProcessAccess(permissions, 'monitor'),
    },
    { id: 'services', ok: hasAnyServiceAccess(permissions, 'monitor') },
    { id: 'batch', ok: hasAnyTaskAccess(permissions, 'monitor') },
    { id: 'media', ok: canAccessDomain(permissions, 'media', 'monitor') },
    { id: 'hardware', ok: canAccessDomain(permissions, 'hardware', 'monitor') },
    { id: 'settings', ok: canAccessDomain(permissions, 'settings', 'monitor') },
    { id: 'tools', ok: canAccessDomain(permissions, 'forge', 'monitor') },
    { id: 'logs', ok: canAccessLogsView(permissions) },
  ]
    .filter((v) => v.ok)
    .map((v) => v.id);

  useEffect(() => {
    if (allowedViews.length > 0 && !allowedViews.includes(activeView)) {
      setActiveView(allowedViews[0]);
    }
  }, [allowedViews.join(','), activeView]);

  return (
    <div className="flex h-screen overflow-hidden bg-[var(--bg-dark)] text-[var(--text-primary)] transition-colors duration-300">
      <Sidebar 
        activeView={activeView} 
        onViewChange={setActiveView} 
        logoText={settings.logo_text}
        logoPath={settings.logo_path ? `${API}${settings.logo_path}` : undefined}
        accentColor={settings.accent_color}
        nodeAlias={settings.lcd_alias}
        nodeName={settings.node_name}
        onLogout={(settings.has_gui_password || settings.gui_password || isCloudHubSession) ? onLogout : undefined}
        isCloudHubSession={isCloudHubSession}
        permissions={permissions}
      />

      <main className="flex-1 overflow-y-auto p-8 lg:p-12">
        {allowedViews.length === 0 && (
          <div className="glass-card p-8 text-center text-[var(--text-secondary)]">
            {t('auth.noPermittedViews', 'Your account currently has no permitted modules assigned on this node.')}
          </div>
        )}

        {/* ════ DASHBOARD VIEW ════ */}
        {activeView === 'dashboard' && allowedViews.includes('dashboard') && (
          <DashboardView
            telemetry={telemetry}
            systemTelemetry={{
              ...systemTelemetry,
              capabilities,
            }}
            taskStats={taskStats}
            upcomingTasks={upcomingTasks}
            builds={builds}
            settings={settings}
            permissions={permissions}
          />
        )}

        {/* ════ SERVICES VIEW ════ */}
        {activeView === 'services' && allowedViews.includes('services') && (
          <ServicesView
            telemetry={telemetry}
            actionPending={actionPending}
            reloadingIds={reloadingIds}
            reloadAckIds={reloadedAckIds}
            onEditProcess={setEditingProcess}
            onCloneProcess={handleCloneProcess}
            onStartService={handleStartService}
            onStopService={handleStopService}
            onRestartService={handleRestartService}
            onReloadService={handleReloadService}
            onHaArmService={handleHaArmService}
            onDeleteProcess={(proc: any) => {
              if (proc?.ha_enabled) {
                setHaDeleteTarget(proc);
              } else {
                handleDeleteProcess(proc);
              }
            }}
            onSelectedProcess={setSelectedProcess}
            importFileRef={importFileRef}
            handleImportFileChange={handleImportFileChange}
            setShowAddModal={setShowAddModal}
            permissions={permissions}
            API={API}
          />
        )}

        {/* ════ SCHEDULED TASKS VIEW ════ */}
        {activeView === 'batch' && allowedViews.includes('batch') && (
          <ScheduledTasks API={API} taskExecutions={taskExecutions} permissions={permissions} settings={settings} />
        )}

        {/* ════ MEDIA MANAGER VIEW ════ */}
        {activeView === 'media' && allowedViews.includes('media') && (
          <MediaManagerView API={API} permissions={permissions} />
        )}

        {/* ════ HARDWARE / I/O VIEW ════ */}
        {activeView === 'hardware' && allowedViews.includes('hardware') && (
          <HardwareIOView
            capabilities={capabilities}
            API={API}
            hardwareLevel={getDomainLevel(permissions, 'hardware')}
            onNavigateToForge={allowedViews.includes('tools') ? () => setActiveView('tools') : undefined}
          />
        )}

        {/* ════ SETTINGS VIEW ════ */}
        {activeView === 'settings' && allowedViews.includes('settings') && (
          <SettingsView
            settings={settings}
            onUpdateSettings={onUpdateSettings}
            handleLogoUpload={handleLogoUpload}
            newPassword={newPassword}
            setNewPassword={setNewPassword}
            confirmPassword={confirmPassword}
            setConfirmPassword={setConfirmPassword}
            passwordError={passwordError}
            setPasswordError={setPasswordError}
            passwordSuccess={passwordSuccess}
            setPasswordSuccess={setPasswordSuccess}
            capabilities={capabilities}
            systemTelemetry={systemTelemetry}
            permissions={permissions}
            API={API}
          />
        )}

        {/* ════ FFMPEG FORGE VIEW ════ */}
        {activeView === 'tools' && allowedViews.includes('tools') && (
          <ForgeView
            builds={builds}
            diskInfo={diskInfo}
            buildDeps={buildDeps}
            checkStatus={checkStatus}
            showEnvModal={showEnvModal}
            setShowEnvModal={setShowEnvModal}
            selectedLinuxDistro={selectedLinuxDistro}
            setSelectedLinuxDistro={setSelectedLinuxDistro}
            systemTelemetry={systemTelemetry}
            validationResult={validationResult}
            setValidationResult={setValidationResult}
            terminalBuild={terminalBuild}
            setTerminalBuild={setTerminalBuild}
            showBuildForm={showBuildForm}
            setShowBuildForm={setShowBuildForm}
            editingBuild={editingBuild}
            setEditingBuild={setEditingBuild}
            handleCreateBuild={handleCreateBuild}
            handleUpdateBuild={handleUpdateBuild}
            handleCompile={handleCompile}
            handleRollback={handleRollback}
            handleScheduleBuild={handleScheduleBuild}
            handleStopBuild={handleStopBuild}
            handleCleanSources={handleCleanSources}
            handleValidate={handleValidate}
            handleSetDefault={handleSetDefault}
            handleDeleteBuild={handleDeleteBuild}
            handleToggleBuildHa={handleToggleBuildHa}
            handleSyncHaBuilds={handleSyncHaBuilds}
            handleImportRecipeChange={handleImportRecipeChange}
            handleExportRecipe={handleExportRecipe}
            importRecipeRef={importRecipeRef}
            refreshBuilds={refreshBuilds}
            refreshDiskInfo={refreshDiskInfo}
            refreshDeps={fetchDeps}
            permissions={permissions}
          />
        )}

        {/* ════ LOGS & ACTIVITY VIEW ════ */}
        {activeView === 'logs' && allowedViews.includes('logs') && (
          <LogsView
            API={API}
            permissions={permissions}
            isCloudHubSession={isCloudHubSession}
          />
        )}
      </main>

      {/* ── Add Service Modal (Step 1: Engine Picker, Step 2: Dedicated Form) ── */}
      {showAddModal && creationStep === 'picker' && (
        <ServiceTypePickerModal
          API={API}
          permissions={permissions}
          onClose={() => {
            setShowAddModal(false);
          }}
          onSelectServiceType={(serviceType) => {
            setCreationServiceType(serviceType as any);
            setCreationStep('form');
          }}
        />
      )}

      {showAddModal && creationStep === 'form' && (
        <div className="fixed inset-0 bg-black/80 backdrop-blur-md flex items-center justify-center p-4 z-50">
          <div className="glass-card w-full max-w-4xl p-5 border-brand-orange/20 shadow-2xl relative max-h-[95vh] flex flex-col overflow-hidden">
            <button
              onClick={() => {
                setShowAddModal(false);
                setCreationStep('picker');
              }}
              className="absolute top-4 right-4 w-6 h-6 bg-white/10 rounded-full flex items-center justify-center text-text-secondary hover:text-white hover:bg-white/20 transition-all z-10 text-xs cursor-pointer"
            >
              ✕
            </button>
            <div className="flex items-center justify-between gap-4 mb-3 flex-shrink-0">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setCreationStep('picker')}
                  className="text-xs text-[var(--text-secondary)] hover:text-brand-lime font-bold uppercase tracking-wider flex items-center gap-1 cursor-pointer"
                  title="Volver al selector"
                >
                  ← {t('common.back', 'Back')}
                </button>
                <span className="text-[var(--glass-border)]">|</span>
                <h3 className="text-base font-bold tracking-wide uppercase">
                  {t('services.addNewService')}: {creationServiceType === 'mediamtx_hub' ? 'MediaMTX Hub' : creationServiceType === 'icecast_server' ? 'Icecast2 Server' : creationServiceType === 'desktop' ? 'Virtual Desktop' : creationServiceType === 'kiosk_browser' ? 'Web Kiosk Display' : creationServiceType === 'pipewire_hub' ? 'PipeWire Audio Hub' : 'FFmpeg Stream'}
                </h3>
              </div>
            </div>

            {creationServiceType === 'mediamtx_hub' ? (
              <MediaMtxConfigForm
                API={API}
                onCancel={() => {
                  setShowAddModal(false);
                  setCreationStep('picker');
                }}
                onSubmit={async (payload) => {
                  try {
                    const res = await fetch(`${API}/processes`, {
                      method: 'POST',
                      headers: { 'Content-Type': 'application/json' },
                      body: JSON.stringify(payload),
                    });
                    if (res.ok) {
                      setShowAddModal(false);
                      setCreationStep('picker');
                    } else {
                      const errData = await res.json().catch(() => ({}));
                      alert(`Error creating MediaMTX service: ${formatApiErrorDetail(errData.detail, 'Unknown error')}`);
                    }
                  } catch (err: any) {
                    alert(`Network error: ${err.message || err}`);
                  }
                }}
              />
            ) : creationServiceType === 'icecast_server' ? (
              <IcecastConfigForm
                API={API}
                onCancel={() => {
                  setShowAddModal(false);
                  setCreationStep('picker');
                }}
                onSubmit={async (payload) => {
                  try {
                    const res = await fetch(`${API}/processes`, {
                      method: 'POST',
                      headers: { 'Content-Type': 'application/json' },
                      body: JSON.stringify(payload),
                    });
                    if (res.ok) {
                      setShowAddModal(false);
                      setCreationStep('picker');
                    } else {
                      const errData = await res.json().catch(() => ({}));
                      alert(`Error creating Icecast service: ${formatApiErrorDetail(errData.detail, 'Unknown error')}`);
                    }
                  } catch (err: any) {
                    alert(`Network error: ${err.message || err}`);
                  }
                }}
              />
            ) : creationServiceType === 'desktop' ? (
              <DesktopConfigForm
                API={API}
                broadcastStandard={normalizeBroadcastStandard(settings?.broadcast_standard)}
                onCancel={() => {
                  setShowAddModal(false);
                  setCreationStep('picker');
                }}
                onSubmit={async (payload) => {
                  try {
                    const res = await fetch(`${API}/processes`, {
                      method: 'POST',
                      headers: { 'Content-Type': 'application/json' },
                      body: JSON.stringify(payload),
                    });
                    if (res.ok) {
                      setShowAddModal(false);
                      setCreationStep('picker');
                    } else {
                      const errData = await res.json().catch(() => ({}));
                      alert(`Error creating Virtual Desktop service: ${formatApiErrorDetail(errData.detail, 'Unknown error')}`);
                    }
                  } catch (err: any) {
                    alert(`Network error: ${err.message || err}`);
                  }
                }}
              />
            ) : creationServiceType === 'kiosk_browser' ? (
              <KioskConfigForm
                API={API}
                onCancel={() => {
                  setShowAddModal(false);
                  setCreationStep('picker');
                }}
                onSubmit={async (payload) => {
                  try {
                    const res = await fetch(`${API}/processes`, {
                      method: 'POST',
                      headers: { 'Content-Type': 'application/json' },
                      body: JSON.stringify(payload),
                    });
                    if (res.ok) {
                      setShowAddModal(false);
                      setCreationStep('picker');
                    } else {
                      const errData = await res.json().catch(() => ({}));
                      alert(`Error creating Kiosk service: ${formatApiErrorDetail(errData.detail, 'Unknown error')}`);
                    }
                  } catch (err: any) {
                    alert(`Network error: ${err.message || err}`);
                  }
                }}
              />
            ) : creationServiceType === 'pipewire_hub' ? (
              <PipeWireConfigForm
                API={API}
                onCancel={() => {
                  setShowAddModal(false);
                  setCreationStep('picker');
                }}
                onSubmit={async (payload) => {
                  try {
                    const res = await fetch(`${API}/processes`, {
                      method: 'POST',
                      headers: { 'Content-Type': 'application/json' },
                      body: JSON.stringify(payload),
                    });
                    if (res.ok) {
                      setShowAddModal(false);
                      setCreationStep('picker');
                    } else {
                      const errData = await res.json().catch(() => ({}));
                      alert(`Error creating PipeWire service: ${formatApiErrorDetail(errData.detail, 'Unknown error')}`);
                    }
                  } catch (err: any) {
                    alert(`Network error: ${err.message || err}`);
                  }
                }}
              />
            ) : (
              <ProcessConfigForm
                broadcastStandard={normalizeBroadcastStandard(settings?.broadcast_standard)}
                defaultDecklinkFormat={resolveDefaultDecklinkFormat(settings)}
                onCancel={() => {
                  setShowAddModal(false);
                  setCreationStep('picker');
                }}
                onSubmit={async (config) => {
                  try {
                    const res = await fetch(`${API}/processes`, {
                      method: 'POST',
                      headers: { 'Content-Type': 'application/json' },
                      body: JSON.stringify({
                        name: config.name,
                        type: 'service',
                        service_type: 'ffmpeg_stream',
                        alias: config.alias,
                        input_config: config.input_config,
                        output_config: config.output_config,
                        codec_config: config.codec_config,
                        filter_config: config.filter_config,
                        ffmpeg_build_id: config.ffmpeg_build_id,
                        auto_start: config.auto_start,
                        startup_order: config.startup_order,
                        startup_delay: config.startup_delay,
                        watchdog_enabled: config.watchdog_enabled,
                        watchdog_retries: config.watchdog_retries,
                        watchdog_circuit_breaker: config.watchdog_circuit_breaker,
                        watchdog_min_speed: config.watchdog_min_speed,
                        watchdog_min_speed_duration: config.watchdog_min_speed_duration,
                        watchdog_max_memory_mb: config.watchdog_max_memory_mb,
                        watchdog_max_memory_duration: config.watchdog_max_memory_duration,
                        signal_watchdog: config.signal_watchdog,
                        fallback_input: config.fallback_input,
                        allow_auto_start_deps: config.allow_auto_start_deps,
                        allow_auto_stop_deps: config.allow_auto_stop_deps,
                        network_timeout: config.network_timeout,
                        debug_mode: config.debug_mode,
                        log_storage_id: config.log_storage_id,
                      }),
                    });
                    if (res.ok) {
                      setShowAddModal(false);
                      setCreationStep('picker');
                    } else {
                      const errData = await res.json().catch(() => ({}));
                      alert(`Error creating service: ${formatApiErrorDetail(errData.detail, 'Unknown error')}`);
                    }
                  } catch (err: any) {
                    alert(`Network error creating service: ${err.message || err}`);
                  }
                }}
              />
            )}
          </div>
        </div>
      )}

      {/* ── Edit Service Modal ── */}
      {editingProcess && (
        <div className="fixed inset-0 bg-black/80 backdrop-blur-md flex items-center justify-center p-4 z-50">
          <div className="glass-card w-full max-w-4xl p-5 border-brand-orange/20 shadow-2xl relative max-h-[95vh] flex flex-col overflow-hidden">
            <button
              onClick={() => {
                setHaLockReleased(false);
                setEditingProcess(null);
              }}
              className="absolute top-4 right-4 w-6 h-6 bg-white/10 rounded-full flex items-center justify-center text-text-secondary hover:text-white hover:bg-white/20 transition-all z-10 text-xs cursor-pointer"
            >
              ✕
            </button>
            <h3 className="text-base font-bold mb-3 flex-shrink-0 tracking-wide uppercase">
              {t('services.editService')}: {editingProcess.name.toUpperCase()}
            </h3>

            {editingProcess.ha_enabled && (
              <div className="flex-shrink-0">
                <HaEditLockBanner
                  API={API}
                  service={editingProcess}
                  markReleased={haLockReleased}
                  onLockChange={handleHaLockChange}
                  onDetachLocal={async () => {
                    const res = await fetch(`${API}/processes/${editingProcess.id}`, {
                      method: 'PUT',
                      headers: { 'Content-Type': 'application/json' },
                      body: JSON.stringify({
                        ha_enabled: false,
                        ha_trigger_key: null,
                        expected_revision: editingProcess?.config_revision,
                      }),
                    });
                    if (res.ok) {
                      setHaLockReleased(true);
                      setEditingProcess(null);
                    } else {
                      await alertUpdateFailure(res, 'Error detaching HA service');
                    }
                  }}
                />
              </div>
            )}

            <div
              className={`flex-1 min-h-0 flex flex-col overflow-hidden ${
                editingProcess.ha_enabled && haLockState.readOnly ? 'pointer-events-none opacity-60' : ''
              }`}
            >
            {editingProcess.service_type === 'mediamtx_hub' ? (
              <MediaMtxConfigForm
                API={API}
                initialConfig={editingProcess}
                onCancel={() => setEditingProcess(null)}
                onSubmit={async (payload) => {
                  try {
                    const res = await fetch(`${API}/processes/${editingProcess.id}`, {
                      method: 'PUT',
                      headers: {
                        'Content-Type': 'application/json',
                        ...(haLockState.lockToken ? { 'X-HA-Lock-Token': haLockState.lockToken } : {}),
                      },
                      body: JSON.stringify({
                        ...payload,
                        expected_revision: editingProcess?.config_revision,
                        ...(haLockState.lockToken ? { ha_lock_token: haLockState.lockToken } : {}),
                      }),
                    });
                    if (res.ok) {
                      setHaLockReleased(true);
                      setEditingProcess(null);
                    } else {
                      await alertUpdateFailure(res, 'Error updating MediaMTX service');
                    }
                  } catch (err: any) {
                    alert(`Network error updating service: ${err.message || err}`);
                  }
                }}
              />
            ) : editingProcess.service_type === 'icecast_server' ? (
              <IcecastConfigForm
                API={API}
                initialConfig={editingProcess}
                onCancel={() => setEditingProcess(null)}
                onSubmit={async (payload) => {
                  try {
                    const res = await fetch(`${API}/processes/${editingProcess.id}`, {
                      method: 'PUT',
                      headers: {
                        'Content-Type': 'application/json',
                        ...(haLockState.lockToken ? { 'X-HA-Lock-Token': haLockState.lockToken } : {}),
                      },
                      body: JSON.stringify({
                        ...payload,
                        expected_revision: editingProcess?.config_revision,
                        ...(haLockState.lockToken ? { ha_lock_token: haLockState.lockToken } : {}),
                      }),
                    });
                    if (res.ok) {
                      setHaLockReleased(true);
                      setEditingProcess(null);
                    } else {
                      await alertUpdateFailure(res, 'Error updating Icecast service');
                    }
                  } catch (err: any) {
                    alert(`Network error updating service: ${err.message || err}`);
                  }
                }}
              />
            ) : editingProcess.service_type === 'desktop' ? (
              <DesktopConfigForm
                API={API}
                initialConfig={editingProcess}
                broadcastStandard={normalizeBroadcastStandard(settings?.broadcast_standard)}
                onCancel={() => setEditingProcess(null)}
                onSubmit={async (payload) => {
                  try {
                    const res = await fetch(`${API}/processes/${editingProcess.id}`, {
                      method: 'PUT',
                      headers: {
                        'Content-Type': 'application/json',
                        ...(haLockState.lockToken ? { 'X-HA-Lock-Token': haLockState.lockToken } : {}),
                      },
                      body: JSON.stringify({
                        ...payload,
                        expected_revision: editingProcess?.config_revision,
                        ...(haLockState.lockToken ? { ha_lock_token: haLockState.lockToken } : {}),
                      }),
                    });
                    if (res.ok) {
                      setHaLockReleased(true);
                      setEditingProcess(null);
                    } else {
                      await alertUpdateFailure(res, 'Error updating Virtual Desktop service');
                    }
                  } catch (err: any) {
                    alert(`Network error updating service: ${err.message || err}`);
                  }
                }}
              />
            ) : editingProcess.service_type === 'kiosk_browser' ? (
              <KioskConfigForm
                API={API}
                initialConfig={editingProcess}
                onCancel={() => setEditingProcess(null)}
                onSubmit={async (payload) => {
                  try {
                    const res = await fetch(`${API}/processes/${editingProcess.id}`, {
                      method: 'PUT',
                      headers: {
                        'Content-Type': 'application/json',
                        ...(haLockState.lockToken ? { 'X-HA-Lock-Token': haLockState.lockToken } : {}),
                      },
                      body: JSON.stringify({
                        ...payload,
                        expected_revision: editingProcess?.config_revision,
                        ...(haLockState.lockToken ? { ha_lock_token: haLockState.lockToken } : {}),
                      }),
                    });
                    if (res.ok) {
                      setHaLockReleased(true);
                      setEditingProcess(null);
                    } else {
                      await alertUpdateFailure(res, 'Error updating Kiosk service');
                    }
                  } catch (err: any) {
                    alert(`Network error updating service: ${err.message || err}`);
                  }
                }}
              />
            ) : editingProcess.service_type === 'pipewire_hub' ? (
              <PipeWireConfigForm
                API={API}
                initialConfig={editingProcess}
                isEditing={true}
                onCancel={() => setEditingProcess(null)}
                onSubmit={async (payload) => {
                  try {
                    const res = await fetch(`${API}/processes/${editingProcess.id}`, {
                      method: 'PUT',
                      headers: {
                        'Content-Type': 'application/json',
                        ...(haLockState.lockToken ? { 'X-HA-Lock-Token': haLockState.lockToken } : {}),
                      },
                      body: JSON.stringify({
                        ...payload,
                        expected_revision: editingProcess?.config_revision,
                        ...(haLockState.lockToken ? { ha_lock_token: haLockState.lockToken } : {}),
                      }),
                    });
                    if (res.ok) {
                      setHaLockReleased(true);
                      setEditingProcess(null);
                    } else {
                      await alertUpdateFailure(res, 'Error updating PipeWire service');
                    }
                  } catch (err: any) {
                    alert(`Network error updating service: ${err.message || err}`);
                  }
                }}
              />
            ) : (
              <ProcessConfigForm
                initialConfig={editingProcess}
                broadcastStandard={normalizeBroadcastStandard(settings?.broadcast_standard)}
                defaultDecklinkFormat={resolveDefaultDecklinkFormat(settings)}
                canChangeStreamMode={hasMinLevel(getServiceLevel(permissions, editingProcess), 'admin')}
                onCancel={() => setEditingProcess(null)}
                onSubmit={async (config) => {
                  try {
                    const res = await fetch(`${API}/processes/${editingProcess.id}`, {
                      method: 'PUT',
                      headers: {
                        'Content-Type': 'application/json',
                        ...(haLockState.lockToken ? { 'X-HA-Lock-Token': haLockState.lockToken } : {}),
                      },
                      body: JSON.stringify({
                        expected_revision: editingProcess?.config_revision,
                        ...(haLockState.lockToken ? { ha_lock_token: haLockState.lockToken } : {}),
                        name: config.name,
                        service_type: 'ffmpeg_stream',
                        alias: config.alias,
                        input_config: config.input_config,
                        output_config: config.output_config,
                        codec_config: config.codec_config,
                        filter_config: config.filter_config,
                        ffmpeg_build_id: config.ffmpeg_build_id,
                        auto_start: config.auto_start,
                        startup_order: config.startup_order,
                        startup_delay: config.startup_delay,
                        watchdog_enabled: config.watchdog_enabled,
                        watchdog_retries: config.watchdog_retries,
                        watchdog_circuit_breaker: config.watchdog_circuit_breaker,
                        watchdog_min_speed: config.watchdog_min_speed,
                        watchdog_min_speed_duration: config.watchdog_min_speed_duration,
                        watchdog_max_memory_mb: config.watchdog_max_memory_mb,
                        watchdog_max_memory_duration: config.watchdog_max_memory_duration,
                        signal_watchdog: config.signal_watchdog,
                        fallback_input: config.fallback_input,
                        allow_auto_start_deps: config.allow_auto_start_deps,
                        allow_auto_stop_deps: config.allow_auto_stop_deps,
                        network_timeout: config.network_timeout,
                        debug_mode: config.debug_mode,
                        log_storage_id: config.log_storage_id,
                        is_shared_with_peers: config.is_shared_with_peers,
                        allow_peer_lease: config.allow_peer_lease,
                        ha_enabled: config.ha_enabled,
                        ha_trigger_key: config.ha_trigger_key,
                        ha_policy: config.ha_policy,
                        ha_critical_for_health: config.ha_critical_for_health,
                      }),
                    });
                    if (res.ok) {
                      setHaLockReleased(true);
                      setEditingProcess(null);
                    } else {
                      await alertUpdateFailure(res, 'Error updating service');
                    }
                  } catch (err: any) {
                    alert(`Network error updating service: ${err.message || err}`);
                  }
                }}
                onSaveAs={
                  canCreateService(permissions, editingProcess?.service_type || 'ffmpeg_stream')
                    ? async (config) => {
                        try {
                          const res = await fetch(`${API}/processes`, {
                            method: 'POST',
                            headers: { 'Content-Type': 'application/json' },
                            body: JSON.stringify(config),
                          });
                          if (res.ok) {
                            setEditingProcess(null);
                          } else {
                            const errData = await res.json().catch(() => ({}));
                            alert(`Error saving service as copy: ${formatApiErrorDetail(errData.detail, 'Unknown error')}`);
                          }
                        } catch (err: any) {
                          alert(`Network error saving service copy: ${err.message || err}`);
                        }
                      }
                    : undefined
                }
              />
            )}
            </div>
          </div>
        </div>
      )}

      {haDeleteTarget && (
        <HaDeleteServiceModal
          API={API}
          service={haDeleteTarget}
          onClose={() => setHaDeleteTarget(null)}
          onCompleted={(deletedId) => {
            if (deletedId && selectedProcess && selectedProcess.id === deletedId) {
              setSelectedProcess(null);
            }
            setHaDeleteTarget(null);
          }}
        />
      )}

      {/* ── Preview / Monitor Modals ── */}
      {selectedProcess && (
        selectedProcess.service_type === 'mediamtx_hub' ? (
          <MediaMtxPreviewModal
            selectedProcess={selectedProcess}
            telemetry={telemetry}
            actionPending={actionPending}
            isReloading={!!reloadingIds[selectedProcess.id]}
            isReloadAck={!!reloadedAckIds[selectedProcess.id]}
            logs={logs}
            onClose={() => setSelectedProcess(null)}
            onEditProcess={setEditingProcess}
            onCloneProcess={handleCloneProcess}
            onStartService={handleStartService}
            onStopService={handleStopService}
            onRestartService={handleRestartService}
            onReloadService={handleReloadService}
            onHaArmService={handleHaArmService}
            API={API}
            settings={settings}
            isCloudHubSession={isCloudHubSession}
            permissions={permissions}
          />
        ) : selectedProcess.service_type === 'icecast_server' ? (
          <IcecastPreviewModal
            selectedProcess={selectedProcess}
            telemetry={telemetry}
            actionPending={actionPending}
            isReloading={!!reloadingIds[selectedProcess.id]}
            isReloadAck={!!reloadedAckIds[selectedProcess.id]}
            logs={logs}
            onClose={() => setSelectedProcess(null)}
            onEditProcess={setEditingProcess}
            onCloneProcess={handleCloneProcess}
            onStartService={handleStartService}
            onStopService={handleStopService}
            onRestartService={handleRestartService}
            onReloadService={handleReloadService}
            onHaArmService={handleHaArmService}
            API={API}
            settings={settings}
            isCloudHubSession={isCloudHubSession}
            permissions={permissions}
          />
        ) : selectedProcess.service_type === 'kiosk_browser' ? (
          <KioskPreviewModal
            selectedProcess={selectedProcess}
            telemetry={telemetry}
            actionPending={actionPending}
            logs={logs}
            onClose={() => setSelectedProcess(null)}
            onEditProcess={setEditingProcess}
            onCloneProcess={handleCloneProcess}
            onStartService={handleStartService}
            onStopService={handleStopService}
            onRestartService={handleRestartService}
            API={API}
            permissions={permissions}
          />
        ) : selectedProcess.service_type === 'desktop' ? (
          <DesktopPreviewModal
            selectedProcess={selectedProcess}
            telemetry={telemetry}
            actionPending={actionPending}
            logs={logs}
            onClose={() => setSelectedProcess(null)}
            onEditProcess={setEditingProcess}
            onCloneProcess={handleCloneProcess}
            onStartService={handleStartService}
            onStopService={handleStopService}
            onRestartService={handleRestartService}
            API={API}
            permissions={permissions}
          />
        ) : selectedProcess.service_type === 'pipewire_hub' ? (
          <PipeWirePreviewModal
            selectedProcess={selectedProcess}
            telemetry={telemetry}
            actionPending={actionPending}
            logs={logs}
            onClose={() => setSelectedProcess(null)}
            onEditProcess={setEditingProcess}
            onCloneProcess={handleCloneProcess}
            onStartService={handleStartService}
            onStopService={handleStopService}
            onRestartService={handleRestartService}
            API={API}
            permissions={permissions}
          />
        ) : (
          <FfmpegPreviewModal
            selectedProcess={selectedProcess}
            telemetry={telemetry}
            actionPending={actionPending}
            logs={logs}
            onClose={() => setSelectedProcess(null)}
            onEditProcess={setEditingProcess}
            onCloneProcess={handleCloneProcess}
            onStartService={handleStartService}
            onStopService={handleStopService}
            onRestartService={handleRestartService}
            API={API}
            settings={settings}
            isCloudHubSession={isCloudHubSession}
            permissions={permissions}
          />
        )
      )}
    </div>
  );
};
