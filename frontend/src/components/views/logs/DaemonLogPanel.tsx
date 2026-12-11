import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { getDaemonLevelClass } from '../../../utils/logHelpers';

interface DaemonLogLine {
  timestamp: string;
  level: string;
  logger: string;
  message: string;
  raw: string;
}

interface DaemonLogPanelProps {
  API: string;
}

export const DaemonLogPanel: React.FC<DaemonLogPanelProps> = ({ API }) => {
  const { t } = useTranslation();

  const [lines, setLines] = useState<DaemonLogLine[]>([]);
  const [source, setSource] = useState<'file' | 'memory_ring'>('memory_ring');
  const [filePath, setFilePath] = useState<string | null>(null);
  const [totalMatched, setTotalMatched] = useState<number>(0);
  const [tail, setTail] = useState<number>(400);
  const [levelFilter, setLevelFilter] = useState<string>('all');
  const [searchInput, setSearchInput] = useState<string>('');
  const [appliedSearch, setAppliedSearch] = useState<string>('');
  const [autoRefreshSec, setAutoRefreshSec] = useState<number>(0);
  const [autoScroll, setAutoScroll] = useState<boolean>(true);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [copied, setCopied] = useState<boolean>(false);

  const viewportRef = useRef<HTMLDivElement | null>(null);

  const fetchDaemonLogs = useCallback(async () => {
    setIsLoading(true);
    setErrorMsg(null);
    try {
      const params = new URLSearchParams();
      params.append('tail', String(tail));
      if (levelFilter !== 'all') {
        params.append('level', levelFilter);
      }
      if (appliedSearch) {
        params.append('search', appliedSearch);
      }

      const res = await fetch(`${API}/api/system/daemon-logs?${params.toString()}`, {
        credentials: 'include',
      });
      if (!res.ok) {
        let detail = t('logs.daemon.fetchError', 'Unable to load system daemon logs.');
        try {
          const body = await res.json();
          if (body?.detail) detail = String(body.detail);
        } catch {
          // ignore parse errors
        }
        setErrorMsg(detail);
        setLines([]);
        return;
      }

      const data = await res.json();
      setSource(data.source === 'file' ? 'file' : 'memory_ring');
      setFilePath(data.file_path || null);
      setTotalMatched(Number(data.total_matched || 0));
      setLines(Array.isArray(data.lines) ? data.lines : []);
    } catch (err) {
      console.error('Failed to fetch daemon logs:', err);
      setErrorMsg(t('logs.daemon.fetchError', 'Unable to load system daemon logs.'));
    } finally {
      setIsLoading(false);
    }
  }, [API, tail, levelFilter, appliedSearch, t]);

  useEffect(() => {
    fetchDaemonLogs();
  }, [fetchDaemonLogs]);

  useEffect(() => {
    if (!autoRefreshSec) return undefined;
    const timer = window.setInterval(() => {
      fetchDaemonLogs();
    }, autoRefreshSec * 1000);
    return () => window.clearInterval(timer);
  }, [autoRefreshSec, fetchDaemonLogs]);

  useEffect(() => {
    if (autoScroll && viewportRef.current) {
      viewportRef.current.scrollTop = viewportRef.current.scrollHeight;
    }
  }, [lines, autoScroll]);

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setAppliedSearch(searchInput.trim());
  };

  const handleCopy = async () => {
    if (!lines.length) return;
    try {
      await navigator.clipboard.writeText(lines.map((l) => l.raw).join('\n'));
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // clipboard unavailable
    }
  };

  return (
    <div className="bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-2xl p-5 md:p-6 space-y-5 shadow-[var(--card-shadow)]">
      {/* Header */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div className="space-y-1.5">
          <div className="flex flex-wrap items-center gap-2.5">
            <h2 className="text-lg font-bold text-[var(--text-primary)] flex items-center gap-2">
              <span>🖥️</span>
              <span>{t('logs.daemon.title', 'System Daemon Log')}</span>
            </h2>
            <span className="text-[10px] font-mono uppercase px-2 py-0.5 rounded border border-brand-lime/30 bg-brand-lime/10 text-brand-lime">
              {t('logs.daemon.localOwnerOnlyBadge', 'Local Owner Only')}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--text-secondary)]">
            <span className="px-2 py-0.5 rounded bg-[var(--input-bg)] border border-[var(--glass-border)] font-mono text-[11px] text-[var(--text-primary)]">
              {source === 'file'
                ? t('logs.daemon.sourceFile', 'Source: Log File')
                : t('logs.daemon.sourceMemory', 'Source: Memory Ring Buffer (journalctl mode)')}
            </span>
            {filePath && (
              <span className="font-mono text-[11px] truncate max-w-md" title={filePath}>
                {filePath}
              </span>
            )}
            <span className="font-mono text-[11px]">
              ({t('logs.daemon.lineCount', '{{shown}} / {{matched}} lines', {
                shown: lines.length,
                matched: totalMatched,
              })})
            </span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 self-start lg:self-auto">
          <label className="inline-flex items-center gap-1.5 px-2.5 py-1.5 bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg text-xs text-[var(--text-primary)] cursor-pointer">
            <input
              type="checkbox"
              checked={autoScroll}
              onChange={(e) => setAutoScroll(e.target.checked)}
              className="accent-brand-lime"
            />
            <span>{t('logs.daemon.autoScroll', 'Auto-scroll')}</span>
          </label>

          <select
            aria-label={t('logs.common.autoRefresh', 'Auto-refresh')}
            value={autoRefreshSec}
            onChange={(e) => setAutoRefreshSec(Number(e.target.value))}
            className="px-2.5 py-1.5 bg-[var(--input-bg)] text-[var(--text-primary)] border border-[var(--glass-border)] rounded-lg text-xs focus:outline-none focus:border-brand-lime"
          >
            <option value={0}>{t('logs.common.autoRefreshOff', 'Auto-refresh: Off')}</option>
            <option value={3}>{t('logs.common.autoRefresh3s', 'Auto-refresh: 3s')}</option>
            <option value={10}>{t('logs.common.autoRefresh10s', 'Auto-refresh: 10s')}</option>
          </select>

          <button
            type="button"
            onClick={handleCopy}
            disabled={lines.length === 0}
            className="px-3 py-1.5 bg-[var(--input-bg)] hover:bg-[var(--glass-border)] text-[var(--text-primary)] border border-[var(--glass-border)] rounded-lg text-xs font-semibold transition-all disabled:opacity-40 cursor-pointer"
          >
            {copied ? t('common.copied', 'Copied!') : t('common.copy', 'Copy')}
          </button>

          <a
            href={`${API}/api/system/daemon-logs/download`}
            target="_blank"
            rel="noreferrer"
            download="ffmpeg-gui-daemon.log"
            className="px-3 py-1.5 bg-[var(--input-bg)] hover:bg-[var(--glass-border)] text-[var(--text-primary)] border border-[var(--glass-border)] rounded-lg text-xs font-semibold transition-all flex items-center gap-1.5"
          >
            <span>📥</span>
            <span>{t('common.downloadLog', 'Download Log')}</span>
          </a>

          <button
            type="button"
            onClick={fetchDaemonLogs}
            className="px-3 py-1.5 bg-[var(--input-bg)] hover:bg-[var(--glass-border)] text-[var(--text-primary)] border border-[var(--glass-border)] rounded-lg text-xs font-semibold transition-all cursor-pointer"
          >
            ↻ {t('common.refresh', 'Refresh')}
          </button>
        </div>
      </div>

      {/* Filters */}
      <form onSubmit={handleSearchSubmit} className="grid grid-cols-1 sm:grid-cols-12 gap-2.5">
        <select
          aria-label={t('logs.daemon.tailLabel', 'Tail Lines')}
          value={tail}
          onChange={(e) => setTail(Number(e.target.value))}
          className="sm:col-span-3 px-3 py-1.5 bg-[var(--input-bg)] text-[var(--text-primary)] border border-[var(--glass-border)] rounded-lg text-xs focus:outline-none focus:border-brand-lime"
        >
          <option value={200}>{t('logs.daemon.tailLines', 'Last {{count}} lines', { count: 200 })}</option>
          <option value={400}>{t('logs.daemon.tailLines', 'Last {{count}} lines', { count: 400 })}</option>
          <option value={1000}>{t('logs.daemon.tailLines', 'Last {{count}} lines', { count: 1000 })}</option>
          <option value={2000}>{t('logs.daemon.tailLines', 'Last {{count}} lines', { count: 2000 })}</option>
        </select>

        <select
          aria-label={t('logs.daemon.levelLabel', 'Log Level')}
          value={levelFilter}
          onChange={(e) => setLevelFilter(e.target.value)}
          className="sm:col-span-3 px-3 py-1.5 bg-[var(--input-bg)] text-[var(--text-primary)] border border-[var(--glass-border)] rounded-lg text-xs focus:outline-none focus:border-brand-lime"
        >
          <option value="all">{t('logs.daemon.allLevels', 'All Levels')}</option>
          <option value="INFO">INFO</option>
          <option value="WARNING">WARNING</option>
          <option value="ERROR">ERROR</option>
        </select>

        <div className="sm:col-span-6 flex items-center gap-2">
          <input
            type="text"
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            placeholder={t('logs.daemon.searchPlaceholder', 'Filter log lines...')}
            className="flex-1 min-w-0 px-3 py-1.5 bg-[var(--input-bg)] text-[var(--text-primary)] border border-[var(--glass-border)] rounded-lg text-xs placeholder-[var(--text-secondary)] focus:outline-none focus:border-brand-lime"
          />
          <button
            type="submit"
            className="px-3 py-1.5 bg-brand-lime/15 hover:bg-brand-lime/25 text-brand-lime border border-brand-lime/30 rounded-lg text-xs font-bold transition-all cursor-pointer shrink-0"
          >
            {t('common.search', 'Search')}
          </button>
          {appliedSearch && (
            <button
              type="button"
              onClick={() => {
                setSearchInput('');
                setAppliedSearch('');
              }}
              className="px-2.5 py-1.5 bg-[var(--input-bg)] hover:bg-[var(--glass-border)] text-[var(--text-secondary)] border border-[var(--glass-border)] rounded-lg text-xs cursor-pointer shrink-0"
            >
              ✕
            </button>
          )}
        </div>
      </form>

      {/* Error Banner */}
      {errorMsg && (
        <div className="px-4 py-3 rounded-xl bg-red-500/10 border border-red-500/30 text-red-400 text-xs">
          {errorMsg}
        </div>
      )}

      {/* Monospace Log Viewport */}
      <div
        ref={viewportRef}
        className="h-[540px] overflow-y-auto rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)] p-3 font-mono text-[11px] leading-relaxed space-y-1 custom-scrollbar"
      >
        {isLoading && lines.length === 0 ? (
          <div className="h-full flex items-center justify-center text-[var(--text-secondary)]">
            {t('logs.daemon.loading', 'Reading daemon logs...')}
          </div>
        ) : lines.length === 0 ? (
          <div className="h-full flex items-center justify-center text-[var(--text-secondary)]">
            {t('logs.daemon.empty', 'No daemon log lines matched the current filters.')}
          </div>
        ) : (
          lines.map((entry, idx) => (
            <div
              key={`${idx}-${entry.timestamp}`}
              className="flex items-start gap-2 px-1.5 py-0.5 rounded hover:bg-[var(--bg-card)]/60"
            >
              {entry.timestamp && (
                <span className="text-[var(--text-secondary)] shrink-0 select-all">
                  {entry.timestamp}
                </span>
              )}
              <span
                className={`text-[10px] font-bold px-1.5 py-0 rounded border shrink-0 ${getDaemonLevelClass(
                  entry.level
                )}`}
              >
                {entry.level}
              </span>
              {entry.logger && (
                <span className="text-[var(--text-secondary)] shrink-0">[{entry.logger}]</span>
              )}
              <span className="text-[var(--text-primary)] break-all whitespace-pre-wrap">
                {entry.message}
              </span>
            </div>
          ))
        )}
      </div>
    </div>
  );
};
