import React from 'react';
import { useTranslation } from 'react-i18next';
import { MAX_SCHEDULE_YEAR, MIN_SCHEDULE_YEAR } from '../../utils/dateTimeFormat';

export interface DateTime24hPickerProps {
  value: string;
  onChange: (val: string) => void;
  required?: boolean;
  disabled?: boolean;
  id?: string;
  accent?: 'lime' | 'orange';
  defaultHour?: number;
  defaultMinute?: number;
}

const HOURS = Array.from({ length: 24 }, (_, i) => String(i).padStart(2, '0'));
const MINUTES = Array.from({ length: 60 }, (_, i) => String(i).padStart(2, '0'));

function getTodayDateString(): string {
  const now = new Date();
  const yyyy = now.getFullYear();
  const clampedYear = Math.max(MIN_SCHEDULE_YEAR, Math.min(MAX_SCHEDULE_YEAR, yyyy));
  const mm = String(now.getMonth() + 1).padStart(2, '0');
  const dd = String(now.getDate()).padStart(2, '0');
  return `${clampedYear}-${mm}-${dd}`;
}

function splitValue(value: string, defaultHour: number, defaultMinute: number) {
  const raw = (value || '').trim();
  const [rawDate, rawTime] = raw.split('T');
  const datePart = /^\d{4}-\d{2}-\d{2}$/.test(rawDate || '') ? rawDate : '';
  const timeMatch = /^(\d{2}):(\d{2})/.exec(rawTime || '');
  const hour =
    timeMatch && Number(timeMatch[1]) >= 0 && Number(timeMatch[1]) <= 23
      ? timeMatch[1]
      : String(Math.max(0, Math.min(23, defaultHour))).padStart(2, '0');
  const minute =
    timeMatch && Number(timeMatch[2]) >= 0 && Number(timeMatch[2]) <= 59
      ? timeMatch[2]
      : String(Math.max(0, Math.min(59, defaultMinute))).padStart(2, '0');
  return { datePart, hour, minute };
}

export const DateTime24hPicker: React.FC<DateTime24hPickerProps> = ({
  value,
  onChange,
  required = false,
  disabled = false,
  id,
  accent = 'lime',
  defaultHour = 3,
  defaultMinute = 0,
}) => {
  const { t } = useTranslation();
  const { datePart, hour, minute } = splitValue(value, defaultHour, defaultMinute);
  const focusClass = accent === 'orange' ? 'focus:border-brand-orange' : 'focus:border-brand-lime';
  const baseControlClass = `bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-2 text-xs font-mono text-[var(--text-primary)] ${focusClass} outline-none disabled:opacity-50`;

  const handleDateChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const nextDate = e.target.value;
    if (!nextDate) {
      if (!required) {
        onChange('');
      }
      return;
    }
    const parts = nextDate.split('-');
    if (parts.length !== 3 || parts[0].length !== 4) {
      // Prevent 5+ digit years (e.g. 20026) from corrupting the model
      return;
    }
    const yearNum = Number(parts[0]);
    if (Number.isNaN(yearNum) || yearNum < MIN_SCHEDULE_YEAR || yearNum > MAX_SCHEDULE_YEAR) {
      const clampedYear = Math.max(MIN_SCHEDULE_YEAR, Math.min(MAX_SCHEDULE_YEAR, yearNum || MIN_SCHEDULE_YEAR));
      onChange(`${clampedYear}-${parts[1]}-${parts[2]}T${hour}:${minute}`);
      return;
    }
    onChange(`${nextDate}T${hour}:${minute}`);
  };

  const handleHourChange = (e: React.ChangeEvent<HTMLSelectElement>) => {
    const nextHour = e.target.value;
    const effectiveDate = datePart || getTodayDateString();
    onChange(`${effectiveDate}T${nextHour}:${minute}`);
  };

  const handleMinuteChange = (e: React.ChangeEvent<HTMLSelectElement>) => {
    const nextMinute = e.target.value;
    const effectiveDate = datePart || getTodayDateString();
    onChange(`${effectiveDate}T${hour}:${nextMinute}`);
  };

  return (
    <div className="flex items-center gap-2 flex-wrap">
      <input
        id={id}
        type="date"
        required={required}
        disabled={disabled}
        min={`${MIN_SCHEDULE_YEAR}-01-01`}
        max={`${MAX_SCHEDULE_YEAR}-12-31`}
        value={datePart}
        onChange={handleDateChange}
        className={`${baseControlClass} w-[156px] sm:w-[168px] shrink-0`}
      />
      <div className="flex items-center gap-1.5 shrink-0">
        <select
          aria-label={t('common.hour24', 'Hour (24h)')}
          disabled={disabled}
          value={hour}
          onChange={handleHourChange}
          className={`${baseControlClass} select-compact w-[76px] min-w-[76px] tabular-nums text-left cursor-pointer`}
        >
          {HOURS.map((h) => (
            <option key={h} value={h}>
              {h}
            </option>
          ))}
        </select>
        <span className="text-xs font-mono font-bold text-[var(--text-secondary)] select-none">:</span>
        <select
          aria-label={t('common.minute', 'Minute')}
          disabled={disabled}
          value={minute}
          onChange={handleMinuteChange}
          className={`${baseControlClass} select-compact w-[76px] min-w-[76px] tabular-nums text-left cursor-pointer`}
        >
          {MINUTES.map((m) => (
            <option key={m} value={m}>
              {m}
            </option>
          ))}
        </select>
        <span className="text-[10px] font-mono font-bold px-2 py-1 rounded bg-[var(--input-bg)] border border-[var(--glass-border)] text-[var(--text-secondary)] select-none">
          24h
        </span>
      </div>
    </div>
  );
};
