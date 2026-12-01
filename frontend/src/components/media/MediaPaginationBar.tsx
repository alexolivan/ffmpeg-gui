import React from 'react';
import { useTranslation } from 'react-i18next';
import { MEDIA_PAGE_SIZE_OPTIONS } from '../../utils/mediaHelpers';

interface MediaPaginationBarProps {
  page: number;
  pageSize: number;
  total: number;
  onPageChange: (nextPage: number) => void;
  onPageSizeChange: (nextSize: number) => void;
  pageSizeOptions?: readonly number[];
  compact?: boolean;
}

export const MediaPaginationBar: React.FC<MediaPaginationBarProps> = ({
  page,
  pageSize,
  total,
  onPageChange,
  onPageSizeChange,
  pageSizeOptions = MEDIA_PAGE_SIZE_OPTIONS,
  compact = false,
}) => {
  const { t } = useTranslation();

  const safeSize = Math.max(1, pageSize);
  const totalPages = Math.max(1, Math.ceil(total / safeSize));
  const safePage = Math.min(Math.max(1, page), totalPages);
  const startIdx = total === 0 ? 0 : (safePage - 1) * safeSize + 1;
  const endIdx = total === 0 ? 0 : Math.min(total, safePage * safeSize);

  return (
    <div
      className={`glass-card border border-[var(--glass-border)] flex flex-wrap items-center justify-between gap-2.5 ${
        compact ? 'px-3 py-2 text-[11px]' : 'px-3.5 py-2.5 text-xs'
      }`}
    >
      <div className="flex items-center gap-3 text-[var(--text-secondary)]">
        <span>
          {t('media.paginationRange', '{{from}}–{{to}} of {{total}}', {
            from: startIdx,
            to: endIdx,
            total,
          })}
        </span>

        <label className="flex items-center gap-1.5">
          <span className="text-[11px]">{t('media.perPageLabel', 'Per page')}:</span>
          <select
            value={safeSize}
            onChange={(e) => onPageSizeChange(Number(e.target.value) || 15)}
            className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2 py-1 text-[11px] font-mono text-[var(--text-primary)] outline-none focus:border-brand-lime cursor-pointer"
          >
            {pageSizeOptions.map((opt) => (
              <option key={opt} value={opt}>
                {opt}
              </option>
            ))}
          </select>
        </label>
      </div>

      <div className="flex items-center gap-1.5">
        <button
          type="button"
          disabled={safePage <= 1}
          onClick={() => onPageChange(1)}
          title={t('media.firstPage', 'First page')}
          className="px-2 py-1 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)] text-[var(--text-primary)] hover:border-brand-lime/40 disabled:opacity-35 disabled:cursor-not-allowed cursor-pointer font-mono text-xs"
        >
          «
        </button>
        <button
          type="button"
          disabled={safePage <= 1}
          onClick={() => onPageChange(safePage - 1)}
          title={t('media.prevPage', 'Previous page')}
          className="px-2 py-1 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)] text-[var(--text-primary)] hover:border-brand-lime/40 disabled:opacity-35 disabled:cursor-not-allowed cursor-pointer font-mono text-xs"
        >
          ‹
        </button>
        <span className="px-2 font-mono text-[11px] text-[var(--text-primary)]">
          {t('media.pageOf', 'Page {{page}} / {{totalPages}}', {
            page: safePage,
            totalPages,
          })}
        </span>
        <button
          type="button"
          disabled={safePage >= totalPages}
          onClick={() => onPageChange(safePage + 1)}
          title={t('media.nextPage', 'Next page')}
          className="px-2 py-1 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)] text-[var(--text-primary)] hover:border-brand-lime/40 disabled:opacity-35 disabled:cursor-not-allowed cursor-pointer font-mono text-xs"
        >
          ›
        </button>
        <button
          type="button"
          disabled={safePage >= totalPages}
          onClick={() => onPageChange(totalPages)}
          title={t('media.lastPage', 'Last page')}
          className="px-2 py-1 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)] text-[var(--text-primary)] hover:border-brand-lime/40 disabled:opacity-35 disabled:cursor-not-allowed cursor-pointer font-mono text-xs"
        >
          »
        </button>
      </div>
    </div>
  );
};
