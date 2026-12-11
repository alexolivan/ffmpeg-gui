import React from 'react';
import { useTranslation } from 'react-i18next';
import {
  DEFAULT_RESOURCE_FILTER_STATE,
  hasActiveResourceFilters,
  type ResourceFilterState,
} from '../../utils/listFilters';

export interface CategoryPillOption {
  value: string;
  label: string;
  count: number;
}

export interface SelectFilterOption {
  value: string;
  label: string;
}

interface ResourceFilterBarProps {
  value: ResourceFilterState;
  onChange: (next: ResourceFilterState) => void;
  totalCount: number;
  filteredCount: number;
  categories: CategoryPillOption[];
  ffmpegCategoryValue: string;
  inputOptions: SelectFilterOption[];
  outputOptions: SelectFilterOption[];
  scheduleOptions?: SelectFilterOption[];
  searchPlaceholder: string;
}

/**
 * Reusable theme-safe filter bar for ServicesView and ScheduledTasks:
 * provides text search, category pills with counts, dynamic I/O dropdowns,
 * optional schedule selector, and active result summary.
 */
export const ResourceFilterBar: React.FC<ResourceFilterBarProps> = ({
  value,
  onChange,
  totalCount,
  filteredCount,
  categories,
  ffmpegCategoryValue,
  inputOptions,
  outputOptions,
  scheduleOptions,
  searchPlaceholder,
}) => {
  const { t } = useTranslation();
  const isFiltered = hasActiveResourceFilters(value);
  const showIoSelects =
    (value.category === 'all' || value.category === ffmpegCategoryValue) &&
    (inputOptions.length > 0 || outputOptions.length > 0);
  const visibleCategories = categories.filter((c) => c.count > 0 || value.category === c.value);

  const handleCategoryClick = (catValue: string) => {
    const isNonFfmpeg = catValue !== 'all' && catValue !== ffmpegCategoryValue;
    onChange({
      ...value,
      category: catValue,
      ...(isNonFfmpeg ? { inputType: 'all', outputType: 'all' } : {}),
    });
  };

  return (
    <div className="glass-card p-3.5 md:p-4 space-y-3">
      {/* Row 1: Search input + contextual I/O & schedule dropdowns */}
      <div className="flex flex-col lg:flex-row gap-2.5 items-stretch lg:items-center">
        <div className="relative flex-1 min-w-0">
          <span
            aria-hidden="true"
            className="absolute left-3 top-1/2 -translate-y-1/2 text-xs text-[var(--text-secondary)] pointer-events-none select-none"
          >
            🔍
          </span>
          <input
            type="text"
            autoComplete="off"
            value={value.query}
            onChange={(e) => onChange({ ...value, query: e.target.value })}
            placeholder={searchPlaceholder}
            className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-xl pl-8 pr-8 py-1.5 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-secondary)]/70 outline-none focus:border-brand-lime transition-colors"
          />
          {value.query && (
            <button
              type="button"
              onClick={() => onChange({ ...value, query: '' })}
              title={t('filtersBar.clearSearch', 'Clear search')}
              aria-label={t('filtersBar.clearSearch', 'Clear search')}
              className="absolute right-2 top-1/2 -translate-y-1/2 w-5 h-5 rounded-md flex items-center justify-center text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--glass-border)] transition-colors cursor-pointer"
            >
              ×
            </button>
          )}
        </div>

        {(showIoSelects || (scheduleOptions && scheduleOptions.length > 0)) && (
          <div className="flex flex-wrap sm:flex-nowrap gap-2 shrink-0">
            {showIoSelects && inputOptions.length > 0 && (
              <select
                aria-label={t('filtersBar.inputLabel', 'Input')}
                value={value.inputType}
                onChange={(e) => onChange({ ...value, inputType: e.target.value })}
                className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-xl px-2.5 py-1.5 text-xs text-[var(--text-primary)] outline-none focus:border-brand-lime transition-colors min-w-[140px]"
              >
                <option value="all">{t('filtersBar.inputAll', 'Input: All')}</option>
                {inputOptions.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {t('filtersBar.inputLabel', 'Input')}: {opt.label}
                  </option>
                ))}
              </select>
            )}

            {showIoSelects && outputOptions.length > 0 && (
              <select
                aria-label={t('filtersBar.outputLabel', 'Output')}
                value={value.outputType}
                onChange={(e) => onChange({ ...value, outputType: e.target.value })}
                className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-xl px-2.5 py-1.5 text-xs text-[var(--text-primary)] outline-none focus:border-brand-lime transition-colors min-w-[145px]"
              >
                <option value="all">{t('filtersBar.outputAll', 'Output: All')}</option>
                {outputOptions.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {t('filtersBar.outputLabel', 'Output')}: {opt.label}
                  </option>
                ))}
              </select>
            )}

            {scheduleOptions && scheduleOptions.length > 0 && (
              <select
                aria-label={t('filtersBar.scheduleLabel', 'Schedule')}
                value={value.scheduleType || 'all'}
                onChange={(e) => onChange({ ...value, scheduleType: e.target.value })}
                className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-xl px-2.5 py-1.5 text-xs text-[var(--text-primary)] outline-none focus:border-brand-lime transition-colors min-w-[155px]"
              >
                <option value="all">{t('filtersBar.scheduleAll', 'Schedule: All')}</option>
                {scheduleOptions.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            )}
          </div>
        )}
      </div>

      {/* Row 2: Category pills + counter / reset */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => handleCategoryClick('all')}
            className={`px-2.5 py-1 rounded-lg text-[11px] font-bold border transition-all cursor-pointer ${
              value.category === 'all'
                ? 'bg-brand-lime/15 text-brand-lime border-brand-lime/40 shadow-sm'
                : 'bg-[var(--input-bg)] text-[var(--text-secondary)] border-[var(--glass-border)] hover:text-[var(--text-primary)]'
            }`}
          >
            {t('filtersBar.allTypes', 'All ({{count}})', { count: totalCount })}
          </button>

          {visibleCategories.map((cat) => {
            const active = value.category === cat.value;
            return (
              <button
                key={cat.value}
                type="button"
                onClick={() => handleCategoryClick(cat.value)}
                className={`px-2.5 py-1 rounded-lg text-[11px] font-bold border transition-all flex items-center gap-1.5 cursor-pointer ${
                  active
                    ? 'bg-brand-lime/15 text-brand-lime border-brand-lime/40 shadow-sm'
                    : 'bg-[var(--input-bg)] text-[var(--text-secondary)] border-[var(--glass-border)] hover:text-[var(--text-primary)]'
                }`}
              >
                <span>{cat.label}</span>
                <span className={`font-mono text-[10px] px-1 rounded ${active ? 'bg-brand-lime/20' : 'opacity-70'}`}>
                  {cat.count}
                </span>
              </button>
            );
          })}
        </div>

        <div className="flex items-center gap-2 ml-auto text-[11px]">
          <span className="text-[var(--text-secondary)] font-mono">
            {t('filtersBar.showingCount', 'Showing {{shown}} of {{total}}', {
              shown: filteredCount,
              total: totalCount,
            })}
          </span>
          {isFiltered && (
            <button
              type="button"
              onClick={() => onChange({ ...DEFAULT_RESOURCE_FILTER_STATE })}
              className="px-2.5 py-1 rounded-lg font-bold border border-[var(--glass-border)] bg-[var(--input-bg)] text-[var(--text-primary)] hover:border-brand-lime/40 hover:text-brand-lime transition-colors cursor-pointer"
            >
              {t('filtersBar.clear', 'Clear filters')}
            </button>
          )}
        </div>
      </div>
    </div>
  );
};
