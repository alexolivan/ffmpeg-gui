import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { isLocalOwner, type EdgePermissionsSummary } from '../../utils/permissions';
import { ActivityAuditPanel } from './logs/ActivityAuditPanel';
import { DaemonLogPanel } from './logs/DaemonLogPanel';

interface LogsViewProps {
  API: string;
  permissions?: EdgePermissionsSummary | null;
  isCloudHubSession?: boolean;
}

export const LogsView: React.FC<LogsViewProps> = ({
  API,
  permissions,
  isCloudHubSession = false,
}) => {
  const { t } = useTranslation();
  const showDaemonTab = isLocalOwner(permissions, isCloudHubSession);
  const [activeTab, setActiveTab] = useState<'audit' | 'daemon'>('audit');

  const effectiveTab = showDaemonTab ? activeTab : 'audit';

  return (
    <div className="space-y-6">
      {/* Header & Optional Local-Owner Sub-Navigation */}
      <div className="flex flex-col md:flex-row md:items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-black tracking-tight text-[var(--text-primary)]">
            {t('logs.pageTitle', 'Logs & Activity')}
          </h1>
          <p className="text-sm text-[var(--text-secondary)] mt-1">
            {t(
              'logs.pageSubtitle',
              'Inspect operational changes, watchdog triggers, failover transitions, and node events.'
            )}
          </p>
        </div>

        {showDaemonTab && (
          <div className="inline-flex items-center gap-1.5 p-1 rounded-xl bg-[var(--bg-card)] border border-[var(--glass-border)] self-start md:self-auto">
            <button
              type="button"
              onClick={() => setActiveTab('audit')}
              className={`px-3 py-1.5 rounded-lg text-xs font-bold uppercase tracking-wider transition-all cursor-pointer ${
                effectiveTab === 'audit'
                  ? 'bg-brand-lime/15 text-brand-lime border border-brand-lime/30'
                  : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)] border border-transparent'
              }`}
            >
              {t('logs.tabs.audit', 'Activity & Audit')}
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('daemon')}
              className={`px-3 py-1.5 rounded-lg text-xs font-bold uppercase tracking-wider transition-all cursor-pointer ${
                effectiveTab === 'daemon'
                  ? 'bg-brand-lime/15 text-brand-lime border border-brand-lime/30'
                  : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)] border border-transparent'
              }`}
            >
              {t('logs.tabs.daemon', 'Daemon Log')}
            </button>
          </div>
        )}
      </div>

      {effectiveTab === 'daemon' && showDaemonTab ? (
        <DaemonLogPanel API={API} />
      ) : (
        <ActivityAuditPanel API={API} permissions={permissions} />
      )}
    </div>
  );
};
