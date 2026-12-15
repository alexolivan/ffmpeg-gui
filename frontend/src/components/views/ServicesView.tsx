import React, { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { 
  ImportIcon, 
  PlusIcon
} from '../Icons';
import { FfmpegServiceCard } from '../cards/FfmpegServiceCard';
import { MediaMtxServiceCard } from '../cards/MediaMtxServiceCard';
import { IcecastServiceCard } from '../cards/IcecastServiceCard';
import { DesktopServiceCard } from '../cards/DesktopServiceCard';
import { KioskServiceCard } from '../cards/KioskServiceCard';
import { PipeWireServiceCard } from '../cards/PipeWireServiceCard';
import { hasVideo, type ServiceItem } from '../cards/UnifiedServiceCard';
import { ResourceFilterBar } from '../common/ResourceFilterBar';
import {
  collectAvailableIoTypes,
  computeCategoryCounts,
  DEFAULT_RESOURCE_FILTER_STATE,
  filterServices,
  getServiceCategory,
  hasActiveResourceFilters,
  loadFilterState,
  saveFilterState,
  type ResourceFilterState,
} from '../../utils/listFilters';
import {
  canCreateService,
  canCreateTask,
  getServiceLevel,
  hasMinLevel,
  type EdgePermissionsSummary,
} from '../../utils/permissions';

export { hasVideo };

interface ServicesViewProps {
  telemetry: any[];
  actionPending: Record<number, 'starting' | 'stopping' | 'restarting'>;
  reloadingIds?: Record<number, boolean>;
  reloadAckIds?: Record<number, boolean>;
  onEditProcess: (proc: any) => void;
  onCloneProcess: (proc: any) => void;
  onStartService: (procId: number) => void;
  onStopService: (procId: number, procName?: string) => void;
  onRestartService: (procId: number, name: string) => void;
  onReloadService?: (procId: number, name?: string) => void;
  onHaArmService?: (procId: number, armed: boolean) => Promise<void> | void;
  onDeleteProcess: (proc: any) => void;
  onSelectedProcess: (proc: any) => void;
  importFileRef: React.RefObject<HTMLInputElement | null>;
  handleImportFileChange: (e: React.ChangeEvent<HTMLInputElement>) => void;
  setShowAddModal: (show: boolean) => void;
  permissions?: EdgePermissionsSummary | null;
  API: string;
}

export const isActiveService = (p: any, actionPending: Record<number, string> = {}) => {
  if (p.type && p.type !== 'service') return false;
  if (p.status === 'running' || p.status === 'starting' || p.status === 'stopping' || p.status === 'restarting') return true;
  if (actionPending[p.id]) return true;
  if (p.watchdog_enabled && p.restart_count > 0 && p.status !== 'stopped') return true;
  return false;
};

export const SERVICES_FILTER_STORAGE_KEY = 'ffmpeg_gui_services_filter';

const SERVICE_CATEGORY_ORDER = [
  'ffmpeg_stream',
  'mediamtx_hub',
  'icecast_server',
  'desktop',
  'kiosk_browser',
  'pipewire_hub',
];

export const ServicesView: React.FC<ServicesViewProps> = ({
  telemetry,
  actionPending,
  reloadingIds = {},
  reloadAckIds = {},
  onEditProcess,
  onCloneProcess,
  onStartService,
  onStopService,
  onRestartService,
  onReloadService,
  onHaArmService,
  onDeleteProcess,
  onSelectedProcess,
  importFileRef,
  handleImportFileChange,
  setShowAddModal,
  permissions,
  API
}) => {
  const { t } = useTranslation();
  const [filterState, setFilterState] = useState<ResourceFilterState>(() =>
    loadFilterState(SERVICES_FILTER_STORAGE_KEY)
  );

  const handleFilterChange = (next: ResourceFilterState) => {
    setFilterState(next);
    saveFilterState(SERVICES_FILTER_STORAGE_KEY, next);
  };

  const canCreateAnyService = canCreateService(permissions);
  const canConvertTask = canCreateTask(permissions);
  const visibleServices = telemetry.filter(
    (p) => (!p.type || p.type === 'service') && hasMinLevel(getServiceLevel(permissions, p), 'monitor')
  );

  const categoryCounts = useMemo(
    () => computeCategoryCounts(visibleServices, getServiceCategory),
    [visibleServices]
  );
  const { inputTypes, outputTypes } = useMemo(
    () => collectAvailableIoTypes(visibleServices, (p) => getServiceCategory(p) === 'ffmpeg_stream'),
    [visibleServices]
  );
  const filteredServices = useMemo(
    () => filterServices(visibleServices, filterState),
    [visibleServices, filterState]
  );

  const activeServices = filteredServices.filter(p => isActiveService(p, actionPending));
  const inactiveServices = filteredServices.filter(p => !isActiveService(p, actionPending));
  const filtersActive = hasActiveResourceFilters(filterState);

  const handleExport = (proc: any) => {
    fetch(`${API}/processes/${proc.id}/export`)
      .then(r => r.json())
      .then(data => {
        const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = `${proc.name}_profile.json`;
        a.click();
      });
  };

  const handleCloneAsTask = async (proc: any) => {
    try {
      const res = await fetch(`${API}/processes/${proc.id}/clone-as-task`, { method: 'POST' });
      if (!res.ok) throw new Error('Failed to clone service as task');
      alert(t('common.clonedSuccess', 'Cloned successfully!'));
    } catch (err: any) {
      alert(err.message || 'Error cloning service as task');
    }
  };

  const renderCard = (proc: any) => {
    const svcLevel = getServiceLevel(permissions, proc);
    if (proc.service_type === 'mediamtx_hub') {
      return (
        <MediaMtxServiceCard
          key={proc.id}
          service={proc as ServiceItem}
          telemetryItem={proc}
          actionPending={actionPending[proc.id]}
          isReloading={!!reloadingIds[proc.id]}
          isReloadAck={!!reloadAckIds[proc.id]}
          onStartService={onStartService}
          onStopService={onStopService}
          onRestartService={onRestartService}
          onReloadService={onReloadService}
          onHaArmService={onHaArmService}
          onEditProcess={onEditProcess}
          onCloneProcess={onCloneProcess}
          onDeleteProcess={onDeleteProcess}
          onSelectedProcess={onSelectedProcess}
          onExportProcess={handleExport}
          serviceLevel={svcLevel}
          API={API}
        />
      );
    }
    if (proc.service_type === 'icecast_server') {
      return (
        <IcecastServiceCard
          key={proc.id}
          service={proc as ServiceItem}
          telemetryItem={proc}
          actionPending={actionPending[proc.id]}
          isReloading={!!reloadingIds[proc.id]}
          isReloadAck={!!reloadAckIds[proc.id]}
          onStartService={onStartService}
          onStopService={onStopService}
          onRestartService={onRestartService}
          onReloadService={onReloadService}
          onHaArmService={onHaArmService}
          onEditProcess={onEditProcess}
          onCloneProcess={onCloneProcess}
          onDeleteProcess={onDeleteProcess}
          onSelectedProcess={onSelectedProcess}
          onExportProcess={handleExport}
          serviceLevel={svcLevel}
          API={API}
        />
      );
    }
    if (proc.service_type === 'desktop') {
      return (
        <DesktopServiceCard
          key={proc.id}
          service={proc as ServiceItem}
          telemetryItem={proc}
          actionPending={actionPending[proc.id]}
          onStartService={onStartService}
          onStopService={onStopService}
          onRestartService={onRestartService}
          onHaArmService={onHaArmService}
          onEditProcess={onEditProcess}
          onCloneProcess={onCloneProcess}
          onDeleteProcess={onDeleteProcess}
          onSelectedProcess={onSelectedProcess}
          onExportProcess={handleExport}
          serviceLevel={svcLevel}
          API={API}
        />
      );
    }
    if (proc.service_type === 'kiosk_browser') {
      return (
        <KioskServiceCard
          key={proc.id}
          service={proc as ServiceItem}
          telemetryItem={proc}
          actionPending={actionPending[proc.id]}
          onStartService={onStartService}
          onStopService={onStopService}
          onRestartService={onRestartService}
          onHaArmService={onHaArmService}
          onEditProcess={onEditProcess}
          onCloneProcess={onCloneProcess}
          onDeleteProcess={onDeleteProcess}
          onSelectedProcess={onSelectedProcess}
          onExportProcess={handleExport}
          serviceLevel={svcLevel}
          API={API}
        />
      );
    }
    if (proc.service_type === 'pipewire_hub') {
      return (
        <PipeWireServiceCard
          key={proc.id}
          service={proc as ServiceItem}
          telemetryItem={proc}
          actionPending={actionPending[proc.id]}
          onStartService={onStartService}
          onStopService={onStopService}
          onRestartService={onRestartService}
          onHaArmService={onHaArmService}
          onEditProcess={onEditProcess}
          onCloneProcess={onCloneProcess}
          onDeleteProcess={onDeleteProcess}
          onSelectedProcess={onSelectedProcess}
          onExportProcess={handleExport}
          serviceLevel={svcLevel}
          API={API}
        />
      );
    }
    // Standard FFmpeg stream services render with FfmpegServiceCard / UnifiedServiceCard
    const swCfg = proc.signal_watchdog || proc.config?.signal_watchdog;
    const backupTarget =
      swCfg?.reaction_mode === 'activate_backup' && swCfg?.backup_service_id
        ? telemetry.find((p: any) => p.id === swCfg.backup_service_id)
        : undefined;
    return (
      <FfmpegServiceCard
        key={proc.id}
        service={proc as ServiceItem}
        telemetryItem={proc}
        backupServiceName={backupTarget?.name || swCfg?.backup_service_name}
        actionPending={actionPending[proc.id]}
        onStartService={onStartService}
        onStopService={onStopService}
        onRestartService={onRestartService}
        onHaArmService={onHaArmService}
        onEditProcess={onEditProcess}
        onCloneProcess={onCloneProcess}
        onDeleteProcess={onDeleteProcess}
        onSelectedProcess={onSelectedProcess}
        onExportProcess={handleExport}
        onCloneAsTask={canConvertTask ? handleCloneAsTask : undefined}
        serviceLevel={svcLevel}
        API={API}
      />
    );
  };

  return (
    <div className="space-y-6">
      {/* Top Banner Actions */}
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4">
        <div>
          <h2 className="text-2xl font-black tracking-tight text-[var(--text-primary)]">
            {t('nav.services', 'Services')}
          </h2>
          <p className="text-xs text-[var(--text-secondary)] mt-0.5">
            {t('services.manageServicesSubtitle', 'Manage 24/7 background broadcast streaming services and media routing hubs.')}
          </p>
        </div>

        {canCreateAnyService && (
          <div className="flex items-center gap-2.5 w-full sm:w-auto">
            <input
              type="file"
              ref={importFileRef}
              onChange={handleImportFileChange}
              accept=".json"
              className="hidden"
            />
            <button
              onClick={() => importFileRef.current?.click()}
              className="pill-button bg-white/5 hover:bg-white/10 text-[var(--text-primary)] border border-white/10 text-xs py-2 px-3.5 flex items-center gap-1.5 flex-1 sm:flex-initial justify-center"
            >
              <ImportIcon size={14} />
              {t('common.import', 'Import')}
            </button>
            <button
              onClick={() => setShowAddModal(true)}
              className="pill-button bg-brand-lime hover:bg-brand-lime/90 text-black font-bold text-xs py-2 px-4 flex items-center gap-1.5 flex-1 sm:flex-initial justify-center shadow-lg shadow-brand-lime/10"
            >
              <PlusIcon size={14} />
              {t('services.createService', 'Create Service')}
            </button>
          </div>
        )}
      </div>

      {visibleServices.length > 0 && (
        <ResourceFilterBar
          value={filterState}
          onChange={handleFilterChange}
          totalCount={visibleServices.length}
          filteredCount={filteredServices.length}
          ffmpegCategoryValue="ffmpeg_stream"
          searchPlaceholder={t('filtersBar.searchPlaceholderServices', 'Search by name, alias, ID, host, device...')}
          categories={SERVICE_CATEGORY_ORDER.map((cat) => ({
            value: cat,
            label: t(`filtersBar.serviceCat_${cat}`, cat),
            count: categoryCounts[cat] || 0,
          }))}
          inputOptions={inputTypes.map((io) => ({
            value: io,
            label: t(`filtersBar.io_${io}`, io.toUpperCase()),
          }))}
          outputOptions={outputTypes.map((io) => ({
            value: io,
            label: t(`filtersBar.io_${io}`, io.toUpperCase()),
          }))}
        />
      )}

      {filtersActive && filteredServices.length === 0 ? (
        <div className="glass-card p-8 text-center space-y-3">
          <p className="text-sm font-bold text-[var(--text-primary)]">
            {t('filtersBar.noResultsTitle', 'No matches for the active filters')}
          </p>
          <p className="text-xs text-[var(--text-secondary)]">
            {t('filtersBar.noResultsHint', 'Try relaxing the search query or resetting category/I/O filters.')}
          </p>
          <button
            type="button"
            onClick={() => handleFilterChange({ ...DEFAULT_RESOURCE_FILTER_STATE })}
            className="pill-button bg-[var(--input-bg)] border border-[var(--glass-border)] text-[var(--text-primary)] hover:border-brand-lime/40 hover:text-brand-lime text-xs py-1.5 px-4 cursor-pointer"
          >
            {t('filtersBar.clear', 'Clear filters')}
          </button>
        </div>
      ) : (
        <div className="space-y-5">
          {/* Active Running Services Section */}
          <div className="glass-card p-4 md:p-5">
            {(() => {
              const runningCount = activeServices.filter(s => s.status === 'running').length;
              const retryingCount = activeServices.length - runningCount;
              const headerTitle = retryingCount > 0
                ? t('services.activeHeaderDetailed', 'ACTIVE SERVICES ({{running}} running · {{retrying}} retrying)', { running: runningCount, retrying: retryingCount })
                : t('services.activeHeaderRunning', 'ACTIVE SERVICES ({{count}} running)', { count: runningCount });
              return (
                <h3 className="text-xl font-black mb-3 text-[var(--text-primary)]">
                  {headerTitle}
                </h3>
              );
            })()}
            {activeServices.length === 0 ? (
              <div className="text-[var(--text-secondary)] py-8 text-center border border-dashed border-white/5 rounded-2xl">
                {t('services.noActiveServices', 'No active services running')}
              </div>
            ) : (
              <div className="space-y-2.5">
                {activeServices.map(renderCard)}
              </div>
            )}
          </div>

          {/* Inactive Configured Services Section */}
          <div className="glass-card p-4 md:p-5">
            <h3 className="text-xl font-black mb-3 text-[var(--text-secondary)]">
              {t('services.configuredServicesInactive', 'Configured Services (Inactive)')} ({inactiveServices.length})
            </h3>
            {inactiveServices.length === 0 ? (
              <div className="text-[var(--text-secondary)] py-8 text-center border border-dashed border-white/5 rounded-2xl">
                {t('services.noInactiveServices', 'No inactive services')}
              </div>
            ) : (
              <div className="space-y-2.5">
                {inactiveServices.map(renderCard)}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
