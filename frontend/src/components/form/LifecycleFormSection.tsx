import React from 'react';
import { useTranslation } from 'react-i18next';
import { SearchableSelect } from '../common/SearchableSelect';

interface LifecycleFormSectionProps {
  auto_start: boolean;
  startup_order?: number;
  startup_delay?: number;
  debug_mode: boolean;
  log_storage_id: number | null;
  logsStorages: any[];
  allow_auto_start_deps?: boolean;
  allow_auto_stop_deps?: boolean;
  haManagedBoot?: boolean;
  onChange: (updates: {
    auto_start?: boolean;
    startup_order?: number;
    startup_delay?: number;
    debug_mode?: boolean;
    log_storage_id?: number | null;
    allow_auto_start_deps?: boolean;
    allow_auto_stop_deps?: boolean;
  }) => void;
}

export const LifecycleFormSection: React.FC<LifecycleFormSectionProps> = ({
  auto_start,
  startup_order = 1,
  startup_delay = 0,
  debug_mode,
  log_storage_id,
  logsStorages,
  allow_auto_start_deps = true,
  allow_auto_stop_deps = true,
  haManagedBoot = false,
  onChange,
}) => {
  const { t } = useTranslation();

  return (
    <div className="glass-card p-2.5 !rounded-lg space-y-2">
      <div className="flex items-center gap-1.5 mb-1.5">
        <span className="w-1.5 h-1.5 rounded-full bg-brand-lime" />
        <h4 className="text-brand-lime font-bold text-xs uppercase tracking-wider">{t('lifecycle.title', 'Process Lifecycle Settings')}</h4>
      </div>

      {/* Auto Start Toggle */}
      <div className="flex flex-col p-2 bg-white/5 rounded-lg border border-white/5 gap-2">
        <div className={`flex items-center justify-between ${haManagedBoot ? 'opacity-50' : ''}`}>
          <div className="flex flex-col gap-0.5">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="text-xs font-semibold text-white">{t('lifecycle.autoStart', 'Auto-start on boot')}</span>
              {haManagedBoot && (
                <span className="text-[9px] font-mono font-bold uppercase px-1.5 py-0.5 rounded bg-brand-orange/15 text-brand-orange border border-brand-orange/30">
                  {t('ha.form.managedByHaBadge', 'Managed by HA')}
                </span>
              )}
            </div>
            <span className="text-[10px] text-text-secondary">{t('lifecycle.autoStartDesc', 'Launch this service automatically when the application starts.')}</span>
          </div>
          <label className={`relative inline-flex items-center ${haManagedBoot ? 'cursor-not-allowed' : 'cursor-pointer'}`}>
            <input
              type="checkbox"
              disabled={haManagedBoot}
              checked={!haManagedBoot && auto_start}
              onChange={e => onChange({ auto_start: e.target.checked })}
              className="sr-only peer"
            />
            <div className="w-9 h-5 bg-white/10 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-brand-lime"></div>
          </label>
        </div>

        {/* Proxmox-Style Startup Order and Delay (visible when BOOT or HA master_only enabled) */}
        {(auto_start || haManagedBoot) && (
          <div className="grid grid-cols-2 gap-2 pt-2 border-t border-white/5 animate-in fade-in duration-200">
            <div className="flex flex-col gap-1">
              <label className="text-[11px] font-semibold text-[var(--text-primary)]">
                {t('services.startupOrder', 'Startup Order')}
              </label>
              <input
                type="number"
                min="1"
                step="1"
                value={startup_order}
                onChange={e => onChange({ startup_order: Math.max(1, parseInt(e.target.value) || 1) })}
                className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-md px-2.5 py-1 text-xs font-mono text-[var(--text-primary)] focus:border-brand-lime focus:outline-none"
                placeholder="1"
              />
              <span className="text-[9px] text-text-secondary">
                {t('services.startupOrderDesc', 'Boot execution priority (1 = highest priority)')}
              </span>
            </div>

            <div className="flex flex-col gap-1">
              <label className="text-[11px] font-semibold text-[var(--text-primary)]">
                {t('services.startupDelay', 'Startup Delay (s)')}
              </label>
              <input
                type="number"
                min="0"
                step="1"
                value={startup_delay}
                onChange={e => onChange({ startup_delay: Math.max(0, parseInt(e.target.value) || 0) })}
                className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-md px-2.5 py-1 text-xs font-mono text-[var(--text-primary)] focus:border-brand-lime focus:outline-none"
                placeholder="0"
              />
              <span className="text-[9px] text-text-secondary">
                {t('services.startupDelayDesc', 'Delay in seconds before initiating launch')}
              </span>
            </div>
          </div>
        )}
      </div>

      {/* Debug Mode Toggle */}
      <div className="flex items-center justify-between p-2 bg-white/5 rounded-lg border border-white/5">
        <div className="flex flex-col gap-0.5">
          <span className="text-xs font-semibold text-white">{t('lifecycle.debugMode', 'Debug Mode (Live Console)')}</span>
          <span className="text-[10px] text-text-secondary">{t('lifecycle.debugModeDesc', 'Enables interactive log reading. Sensitive to panel restarts.')}</span>
        </div>
        <label className="relative inline-flex items-center cursor-pointer">
          <input
            type="checkbox"
            checked={debug_mode}
            onChange={e => onChange({ debug_mode: e.target.checked })}
            className="sr-only peer"
          />
          <div className="w-9 h-5 bg-white/10 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-brand-lime"></div>
        </label>
      </div>

      {/* Dependency Safety Capabilities */}
      <div className="p-2 bg-white/5 rounded-lg border border-white/5 space-y-2">
        <div className="flex items-center justify-between border-b border-white/5 pb-1">
          <span className="text-[10px] font-bold uppercase tracking-wider text-brand-lime flex items-center gap-1">
            🔗 {t('services.dependencyCapabilities', 'Dependency Management & Permissions')}
          </span>
        </div>

        <div className="flex items-center justify-between">
          <div className="flex flex-col gap-0.5">
            <span className="text-xs font-semibold text-white">{t('services.allowAutoStartDeps', 'Auto-start required auxiliary services')}</span>
            <span className="text-[9px] text-text-secondary">{t('services.allowAutoStartDepsDesc', 'Start required Hubs or servers if stopped when this process starts.')}</span>
          </div>
          <label className="relative inline-flex items-center cursor-pointer">
            <input
              type="checkbox"
              checked={allow_auto_start_deps}
              onChange={e => onChange({ allow_auto_start_deps: e.target.checked })}
              className="sr-only peer"
            />
            <div className="w-9 h-5 bg-white/10 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-brand-lime"></div>
          </label>
        </div>

        <div className="flex items-center justify-between">
          <div className="flex flex-col gap-0.5">
            <span className="text-xs font-semibold text-white">{t('services.allowAutoStopDeps', 'Auto-stop auxiliary services on finish')}</span>
            <span className="text-[9px] text-text-secondary">{t('services.allowAutoStopDepsDesc', 'Gracefully shut down on-demand Hubs when no other processes are using them.')}</span>
          </div>
          <label className="relative inline-flex items-center cursor-pointer">
            <input
              type="checkbox"
              checked={allow_auto_stop_deps}
              onChange={e => onChange({ allow_auto_stop_deps: e.target.checked })}
              className="sr-only peer"
            />
            <div className="w-9 h-5 bg-white/10 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-brand-lime"></div>
          </label>
        </div>
      </div>

      {/* Logs Storage Dropdown */}
      <div className="p-2 bg-white/5 rounded-lg border border-white/5 space-y-1.5">
        <label htmlFor="log-storage-select" className="text-[10px] font-bold uppercase tracking-wider text-text-secondary block">
          {t('lifecycle.logStorage', 'Log Storage')}
        </label>
        <SearchableSelect
          id="log-storage-select"
          accent="lime"
          wrapLabels
          maxDropdownWidth={420}
          buttonClassName="p-1.5"
          value={log_storage_id ? String(log_storage_id) : ''}
          onChange={val => onChange({ log_storage_id: val ? parseInt(val, 10) : null })}
          options={[
            { value: '', label: t('lifecycle.defaultLogStorage', 'Default (Use Default Log Storage)') },
            ...logsStorages.map((s: any) => ({
              value: String(s.id),
              label: `${s.name} (${s.path})${s.is_default ? ` [${t('common.default', 'Default')}]` : ''}`,
            })),
          ]}
        />
      </div>
    </div>
  );
};
export default React.memo(LifecycleFormSection);
