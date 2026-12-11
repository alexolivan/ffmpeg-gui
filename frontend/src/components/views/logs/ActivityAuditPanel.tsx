import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { canAccessDomain, type EdgePermissionsSummary } from '../../../utils/permissions';
import {
  computeDateRangeFromPreset,
  getAuditActionBadgeClass,
  getAuditChannelMeta,
  getAvailableAuditCategories,
  type DateRangePreset,
} from '../../../utils/logHelpers';

export interface AuditEntry {
  id: number;
  timestamp: string;
  channel: string;
  username: string;
  ip_address: string | null;
  action: string;
  target_type: string;
  target_id: string;
  target_name: string;
  changes: string;
  details: string;
}

interface ActivityAuditPanelProps {
  API: string;
  permissions?: EdgePermissionsSummary | null;
}

export const ActivityAuditPanel: React.FC<ActivityAuditPanelProps> = ({ API, permissions }) => {
  const { t } = useTranslation();

  const [logs, setLogs] = useState<AuditEntry[]>([]);
  const [total, setTotal] = useState<number>(0);
  const [availableActions, setAvailableActions] = useState<string[]>([]);
  const [canDownload, setCanDownload] = useState<boolean>(false);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [page, setPage] = useState<number>(0);
  const pageSize = 25;

  const [categoryFilter, setCategoryFilter] = useState<string>('all');
  const [actionFilter, setActionFilter] = useState<string>('all');
  const [channelFilter, setChannelFilter] = useState<string>('all');
  const [datePreset, setDatePreset] = useState<DateRangePreset>('all');
  const [searchInput, setSearchInput] = useState<string>('');
  const [appliedSearch, setAppliedSearch] = useState<string>('');
  const [autoRefreshSec, setAutoRefreshSec] = useState<number>(0);
  const [expandedId, setExpandedId] = useState<number | null>(null);

  const showIpColumn = useMemo(
    () =>
      !permissions ||
      permissions.is_owner !== false ||
      canAccessDomain(permissions, 'settings', 'monitor'),
    [permissions]
  );

  const categoryOptions = useMemo(
    () => getAvailableAuditCategories(permissions),
    [permissions]
  );

  const fetchLogs = useCallback(async () => {
    setIsLoading(true);
    setErrorMsg(null);
    try {
      const params = new URLSearchParams();
      params.append('limit', String(pageSize));
      params.append('offset', String(page * pageSize));

      if (categoryFilter !== 'all') {
        params.append('target_type', categoryFilter);
      }
      if (actionFilter !== 'all') {
        params.append('action', actionFilter);
      }
      if (channelFilter !== 'all') {
        params.append('channel', channelFilter);
      }
      const range = computeDateRangeFromPreset(datePreset);
      if (range.dateFrom) {
        params.append('date_from', range.dateFrom);
      }
      if (range.dateTo) {
        params.append('date_to', range.dateTo);
      }
      if (appliedSearch) {
        params.append('search', appliedSearch);
      }

      const res = await fetch(`${API}/api/audit-logs?${params.toString()}`, {
        credentials: 'include',
      });
      if (!res.ok) {
        let detail = t('logs.audit.fetchError', 'Failed to load activity audit logs.');
        try {
          const errBody = await res.json();
          if (errBody?.detail) detail = String(errBody.detail);
        } catch {
          // keep generic message
        }
        setErrorMsg(detail);
        setLogs([]);
        setTotal(0);
        return;
      }

      const data = await res.json();
      setLogs(data.logs || []);
      setTotal(data.total || 0);
      setAvailableActions(Array.isArray(data.available_actions) ? data.available_actions : []);
      setCanDownload(Boolean(data.can_download));
    } catch (err) {
      console.error('Failed to fetch audit logs:', err);
      setErrorMsg(t('logs.audit.fetchError', 'Failed to load activity audit logs.'));
    } finally {
      setIsLoading(false);
    }
  }, [API, page, categoryFilter, actionFilter, channelFilter, datePreset, appliedSearch, t]);

  useEffect(() => {
    fetchLogs();
  }, [fetchLogs]);

  useEffect(() => {
    if (!autoRefreshSec) return undefined;
    const timer = window.setInterval(() => {
      fetchLogs();
    }, autoRefreshSec * 1000);
    return () => window.clearInterval(timer);
  }, [autoRefreshSec, fetchLogs]);

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setPage(0);
    setAppliedSearch(searchInput.trim());
  };

  const handleResetFilters = () => {
    setCategoryFilter('all');
    setActionFilter('all');
    setChannelFilter('all');
    setDatePreset('all');
    setSearchInput('');
    setAppliedSearch('');
    setPage(0);
  };

  const formatTimestamp = (iso: string) => {
    if (!iso) return '—';
    try {
      return new Date(iso).toLocaleString();
    } catch {
      return iso;
    }
  };

  const maxPages = Math.ceil(total / pageSize);
  const hasActiveFilters =
    categoryFilter !== 'all' ||
    actionFilter !== 'all' ||
    channelFilter !== 'all' ||
    datePreset !== 'all' ||
    Boolean(appliedSearch);

  return (
    <div className="bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-2xl p-5 md:p-6 space-y-5 shadow-[var(--card-shadow)]">
      {/* Toolbar Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h2 className="text-lg font-bold text-[var(--text-primary)] flex items-center gap-2">
            <span>🛡️</span>
            <span>{t('logs.audit.title', 'Operational & Event Audit')}</span>
          </h2>
          <p className="text-xs text-[var(--text-secondary)] mt-1">
            {t(
              'logs.audit.subtitle',
              'Unified timeline of human actions, watchdog/failover transitions, task failures, and permitted system events.'
            )}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 self-start sm:self-auto">
          <select
            aria-label={t('logs.common.autoRefresh', 'Auto-refresh')}
            value={autoRefreshSec}
            onChange={(e) => setAutoRefreshSec(Number(e.target.value))}
            className="px-2.5 py-1.5 bg-[var(--input-bg)] text-[var(--text-primary)] border border-[var(--glass-border)] rounded-lg text-xs focus:outline-none focus:border-brand-lime"
          >
            <option value={0}>{t('logs.common.autoRefreshOff', 'Auto-refresh: Off')}</option>
            <option value={5}>{t('logs.common.autoRefresh5s', 'Auto-refresh: 5s')}</option>
            <option value={15}>{t('logs.common.autoRefresh15s', 'Auto-refresh: 15s')}</option>
          </select>

          {canDownload && (
            <a
              href={`${API}/api/audit-logs/download`}
              target="_blank"
              rel="noreferrer"
              download="audit.log"
              className="px-3 py-1.5 bg-[var(--input-bg)] hover:bg-[var(--glass-border)] text-[var(--text-primary)] border border-[var(--glass-border)] rounded-lg text-xs font-semibold transition-all flex items-center gap-1.5"
              title={t('logs.audit.downloadTooltip', 'Download raw audit.log from disk')}
            >
              <span>📥</span>
              <span>{t('logs.audit.download', 'Download audit.log')}</span>
            </a>
          )}

          <button
            type="button"
            onClick={fetchLogs}
            className="px-3 py-1.5 bg-[var(--input-bg)] hover:bg-[var(--glass-border)] text-[var(--text-primary)] border border-[var(--glass-border)] rounded-lg text-xs font-semibold transition-all flex items-center gap-1.5 cursor-pointer"
          >
            <span>↻</span>
            <span>{t('common.refresh', 'Refresh')}</span>
          </button>
        </div>
      </div>

      {/* Filter Toolbar */}
      <form onSubmit={handleSearchSubmit} className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-12 gap-2.5">
        <select
          aria-label={t('logs.audit.colCategory', 'Category')}
          value={categoryFilter}
          onChange={(e) => {
            setCategoryFilter(e.target.value);
            setPage(0);
          }}
          className="lg:col-span-2 px-3 py-1.5 bg-[var(--input-bg)] text-[var(--text-primary)] border border-[var(--glass-border)] rounded-lg text-xs focus:outline-none focus:border-brand-lime"
        >
          {categoryOptions.map((opt) => (
            <option key={opt.id} value={opt.id}>
              {t(opt.labelKey, opt.defaultLabel)}
            </option>
          ))}
        </select>

        <select
          aria-label={t('logs.audit.colAction', 'Action')}
          value={actionFilter}
          onChange={(e) => {
            setActionFilter(e.target.value);
            setPage(0);
          }}
          className="lg:col-span-2 px-3 py-1.5 bg-[var(--input-bg)] text-[var(--text-primary)] border border-[var(--glass-border)] rounded-lg text-xs focus:outline-none focus:border-brand-lime"
        >
          <option value="all">{t('logs.audit.allActions', 'All Actions')}</option>
          {availableActions.map((act) => (
            <option key={act} value={act}>
              {act}
            </option>
          ))}
        </select>

        <select
          aria-label={t('logs.audit.colChannel', 'Channel')}
          value={channelFilter}
          onChange={(e) => {
            setChannelFilter(e.target.value);
            setPage(0);
          }}
          className="lg:col-span-2 px-3 py-1.5 bg-[var(--input-bg)] text-[var(--text-primary)] border border-[var(--glass-border)] rounded-lg text-xs focus:outline-none focus:border-brand-lime"
        >
          <option value="all">{t('logs.audit.allChannels', 'All Origins')}</option>
          <option value="local_gui">{t('logs.audit.channels.local_gui', 'Local GUI')}</option>
          <option value="cloudhub">{t('logs.audit.channels.cloudhub', 'CloudHub')}</option>
          <option value="watchdog">{t('logs.audit.channels.watchdog', 'Watchdog')}</option>
          <option value="scheduler">{t('logs.audit.channels.scheduler', 'Scheduler')}</option>
          <option value="system">{t('logs.audit.channels.system', 'System')}</option>
          <option value="local_cli">{t('logs.audit.channels.local_cli', 'CLI')}</option>
        </select>

        <select
          aria-label={t('logs.audit.timeRange', 'Time Range')}
          value={datePreset}
          onChange={(e) => {
            setDatePreset(e.target.value as DateRangePreset);
            setPage(0);
          }}
          className="lg:col-span-2 px-3 py-1.5 bg-[var(--input-bg)] text-[var(--text-primary)] border border-[var(--glass-border)] rounded-lg text-xs focus:outline-none focus:border-brand-lime"
        >
          <option value="all">{t('logs.audit.rangeAll', 'All Time')}</option>
          <option value="24h">{t('logs.audit.range24h', 'Last 24h')}</option>
          <option value="7d">{t('logs.audit.range7d', 'Last 7 days')}</option>
          <option value="30d">{t('logs.audit.range30d', 'Last 30 days')}</option>
        </select>

        <div className="sm:col-span-2 lg:col-span-4 flex items-center gap-2">
          <input
            type="text"
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            placeholder={t('logs.audit.searchPlaceholder', 'Search target, actor, details...')}
            className="flex-1 min-w-0 px-3 py-1.5 bg-[var(--input-bg)] text-[var(--text-primary)] border border-[var(--glass-border)] rounded-lg text-xs placeholder-[var(--text-secondary)] focus:outline-none focus:border-brand-lime"
          />
          <button
            type="submit"
            className="px-3 py-1.5 bg-brand-lime/15 hover:bg-brand-lime/25 text-brand-lime border border-brand-lime/30 rounded-lg text-xs font-bold transition-all cursor-pointer shrink-0"
          >
            {t('common.search', 'Search')}
          </button>
          {hasActiveFilters && (
            <button
              type="button"
              onClick={handleResetFilters}
              className="px-2.5 py-1.5 bg-[var(--input-bg)] hover:bg-[var(--glass-border)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] border border-[var(--glass-border)] rounded-lg text-xs transition-all cursor-pointer shrink-0"
              title={t('logs.common.clearFilters', 'Reset filters')}
            >
              ✕
            </button>
          )}
        </div>
      </form>

      {/* Error State */}
      {errorMsg && (
        <div className="px-4 py-3 rounded-xl bg-red-500/10 border border-red-500/30 text-red-400 text-xs flex items-center justify-between gap-3">
          <span>{errorMsg}</span>
          <button
            type="button"
            onClick={fetchLogs}
            className="px-2.5 py-1 rounded bg-red-500/20 hover:bg-red-500/30 text-red-300 font-semibold cursor-pointer"
          >
            {t('common.refresh', 'Refresh')}
          </button>
        </div>
      )}

      {/* Table */}
      <div className="border border-[var(--glass-border)] rounded-xl overflow-hidden">
        {isLoading && logs.length === 0 ? (
          <div className="text-center py-12 text-xs text-[var(--text-secondary)]">
            {t('logs.audit.loading', 'Loading activity records...')}
          </div>
        ) : logs.length === 0 ? (
          <div className="text-center py-12 text-xs text-[var(--text-secondary)] space-y-2">
            <p>{t('logs.audit.noRecords', 'No audit events match the current filter.')}</p>
            {hasActiveFilters && (
              <button
                type="button"
                onClick={handleResetFilters}
                className="px-3 py-1 bg-[var(--input-bg)] hover:bg-[var(--glass-border)] text-[var(--text-primary)] border border-[var(--glass-border)] rounded-lg text-xs cursor-pointer"
              >
                {t('logs.common.clearFilters', 'Reset filters')}
              </button>
            )}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-[var(--input-bg)] text-[var(--text-secondary)] border-b border-[var(--glass-border)] uppercase tracking-wider font-mono text-[10px]">
                <tr>
                  <th className="px-4 py-3">{t('logs.audit.colTime', 'Timestamp')}</th>
                  <th className="px-4 py-3">{t('logs.audit.colChannel', 'Origin')}</th>
                  <th className="px-4 py-3">{t('logs.audit.colUser', 'Actor')}</th>
                  <th className="px-4 py-3">{t('logs.audit.colAction', 'Action')}</th>
                  <th className="px-4 py-3">{t('logs.audit.colTarget', 'Target')}</th>
                  {showIpColumn && <th className="px-4 py-3">{t('logs.audit.colIp', 'IP / Tunnel')}</th>}
                  <th className="px-4 py-3">{t('logs.audit.colChanges', 'Details & Semantic Diffs')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--glass-border)] text-[var(--text-primary)]">
                {logs.map((entry) => {
                  const isExpanded = expandedId === entry.id;
                  const hasBothDetails = Boolean(entry.changes && entry.details);
                  const summaryText = entry.changes || entry.details || '';
                  const hasExpandableText = summaryText.length > 72 || hasBothDetails;
                  const chMeta = getAuditChannelMeta(entry.channel);
                  const targetDisplay = entry.target_name
                    ? entry.target_name
                    : `${entry.target_type}${entry.target_id ? ` #${entry.target_id}` : ''}`;

                  return (
                    <React.Fragment key={entry.id}>
                      <tr
                        onClick={() => hasExpandableText && setExpandedId(isExpanded ? null : entry.id)}
                        className={`hover:bg-[var(--input-bg)]/40 transition-colors ${
                          hasExpandableText ? 'cursor-pointer' : ''
                        }`}
                      >
                        <td className="px-4 py-3 font-mono text-[11px] text-[var(--text-secondary)] whitespace-nowrap">
                          {formatTimestamp(entry.timestamp)}
                        </td>
                        <td className="px-4 py-3 whitespace-nowrap">
                          <span
                            className={`text-[10px] font-mono px-2 py-0.5 rounded border inline-flex items-center gap-1 ${chMeta.badgeClass}`}
                          >
                            <span>{chMeta.icon}</span>
                            <span>{t(chMeta.labelKey, chMeta.defaultLabel)}</span>
                          </span>
                        </td>
                        <td className="px-4 py-3 font-medium whitespace-nowrap max-w-[140px] truncate" title={entry.username}>
                          {entry.username}
                        </td>
                        <td className="px-4 py-3 whitespace-nowrap">
                          <span
                            className={`text-[10px] font-mono font-bold px-2 py-0.5 rounded-full border ${getAuditActionBadgeClass(
                              entry.action
                            )}`}
                          >
                            {entry.action}
                          </span>
                        </td>
                        <td className="px-4 py-3 whitespace-nowrap max-w-[210px] truncate" title={targetDisplay}>
                          <span className="font-mono text-[11px] font-semibold text-[var(--text-primary)]">
                            {targetDisplay}
                          </span>
                          {entry.target_name && entry.target_id && (
                            <span className="ml-1.5 text-[10px] font-mono text-[var(--text-secondary)]">
                              #{entry.target_id}
                            </span>
                          )}
                        </td>
                        {showIpColumn && (
                          <td className="px-4 py-3 font-mono text-[11px] text-[var(--text-secondary)] whitespace-nowrap">
                            {entry.ip_address || '—'}
                          </td>
                        )}
                        <td className="px-4 py-3 text-[var(--text-secondary)] max-w-md">
                          <div className="truncate" title={summaryText}>
                            {summaryText || '—'}
                          </div>
                        </td>
                      </tr>
                      {isExpanded && (
                        <tr className="bg-[var(--input-bg)]/50">
                          <td colSpan={showIpColumn ? 7 : 6} className="px-4 py-3 text-xs space-y-1.5">
                            {entry.changes && (
                              <div className="font-mono text-[11px] text-[var(--text-primary)] whitespace-pre-wrap break-all">
                                <span className="font-bold text-[var(--text-secondary)] mr-2">
                                  {t('logs.audit.diffLabel', 'Changes:')}
                                </span>
                                {entry.changes}
                              </div>
                            )}
                            {entry.details && (
                              <div className="font-mono text-[11px] text-[var(--text-secondary)] whitespace-pre-wrap break-all">
                                <span className="font-bold mr-2">
                                  {t('logs.audit.detailsLabel', 'Details:')}
                                </span>
                                {entry.details}
                              </div>
                            )}
                          </td>
                        </tr>
                      )}
                    </React.Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Pagination Footer */}
      {total > 0 && (
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs text-[var(--text-secondary)]">
          <div>
            {t('logs.audit.paginationSummary', 'Showing {{start}}-{{end}} of {{total}} events', {
              start: page * pageSize + 1,
              end: Math.min((page + 1) * pageSize, total),
              total,
            })}
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={page === 0}
              onClick={() => setPage((p) => Math.max(0, p - 1))}
              className="px-3 py-1 bg-[var(--input-bg)] text-[var(--text-primary)] border border-[var(--glass-border)] rounded-lg text-xs font-medium disabled:opacity-40 disabled:cursor-not-allowed hover:bg-[var(--glass-border)] transition-colors cursor-pointer"
            >
              {t('common.prev', 'Previous')}
            </button>
            <span className="font-mono text-[11px]">
              {page + 1} / {Math.max(1, maxPages)}
            </span>
            <button
              type="button"
              disabled={page + 1 >= maxPages}
              onClick={() => setPage((p) => p + 1)}
              className="px-3 py-1 bg-[var(--input-bg)] text-[var(--text-primary)] border border-[var(--glass-border)] rounded-lg text-xs font-medium disabled:opacity-40 disabled:cursor-not-allowed hover:bg-[var(--glass-border)] transition-colors cursor-pointer"
            >
              {t('common.next', 'Next')}
            </button>
          </div>
        </div>
      )}
    </div>
  );
};
