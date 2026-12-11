import React from 'react';
import { useTranslation } from 'react-i18next';
import { DateTime24hPicker } from '../common/DateTime24hPicker';
import { CronPreviewHint } from '../common/CronPreviewHint';

interface SchedulingFormSectionProps {
  is_active?: boolean;
  schedule_type: string;
  schedule_cron: string;
  schedule_datetime: string;
  duration_type: string;
  duration_seconds: number;
  duration_end_time: string;
  retry_max: number;
  retry_delay: number;
  allow_auto_start_deps?: boolean;
  allow_auto_stop_deps?: boolean;
  onChange: (updates: {
    is_active?: boolean;
    schedule_type?: string;
    schedule_cron?: string;
    schedule_datetime?: string;
    duration_type?: string;
    duration_seconds?: number;
    duration_end_time?: string;
    retry_max?: number;
    retry_delay?: number;
    allow_auto_start_deps?: boolean;
    allow_auto_stop_deps?: boolean;
  }) => void;
}

export const SchedulingFormSection: React.FC<SchedulingFormSectionProps> = ({
  is_active = true,
  schedule_type,
  schedule_cron,
  schedule_datetime,
  duration_type,
  duration_seconds,
  duration_end_time,
  retry_max,
  retry_delay,
  allow_auto_start_deps = true,
  allow_auto_stop_deps = true,
  onChange,
}) => {
  const { t } = useTranslation();

  return (
    <div className="glass-card p-2.5 !rounded-lg space-y-2">
      <div className="flex items-center gap-1.5 mb-1.5">
        <span className="w-1.5 h-1.5 rounded-full bg-brand-lime" />
        <h4 className="text-brand-lime font-bold text-xs uppercase tracking-wider">{t('tasks.triggerAndScheduling', 'Trigger & Scheduling')}</h4>
      </div>

      {/* Task Schedule Activation Toggle Switch */}
      <div className="flex items-center justify-between p-2 bg-white/5 rounded-lg border border-white/5">
        <div className="flex items-center gap-2">
          <span className="text-xs font-semibold text-[var(--text-primary)]">{t('tasks.taskScheduleStatus', 'Task Schedule Status')}</span>
          <span className={`text-[10px] font-black uppercase px-2 py-0.5 rounded-md ${
            is_active ? 'bg-brand-lime/20 text-brand-lime border border-brand-lime/30' : 'bg-white/10 text-text-secondary border border-white/10'
          }`}>
            {is_active ? t('common.enabled', 'Enabled') : t('common.disabled', 'Disabled')}
          </span>
        </div>

        <label className="relative inline-flex items-center cursor-pointer">
          <input
            type="checkbox"
            checked={is_active}
            onChange={(e) => onChange({ is_active: e.target.checked })}
            className="sr-only peer"
          />
          <div className="w-9 h-5 bg-white/10 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-brand-lime" />
        </label>
      </div>

      {/* Trigger Mechanism */}
      <div className="grid grid-cols-1 md:grid-cols-12 gap-2.5">
        <div className="md:col-span-5 space-y-0.5">
          <label className="text-[9px] uppercase font-bold text-text-secondary tracking-wider block mb-0.5">Trigger Mechanism</label>
          <select
            className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none"
            value={schedule_type}
            onChange={e => onChange({ schedule_type: e.target.value })}
          >
            <option value="manual">Manual Trigger Only</option>
            <option value="one_shot">One-shot (Target DateTime)</option>
            <option value="recurring">Recurring (Cron Schedule)</option>
          </select>
        </div>

        {/* Cron Expression (Recurring) */}
        {schedule_type === 'recurring' && (
          <div className="md:col-span-7 space-y-0.5">
            <label className="text-[9px] uppercase font-bold text-brand-lime tracking-wider block mb-0.5">
              {t('tasks.cronExpressionLabel', 'Cron Expression')}
            </label>
            <input 
              type="text" required
              className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-1.5 text-xs outline-none focus:border-brand-lime transition-all text-brand-lime font-mono"
              placeholder="e.g. */15 * * * *"
              value={schedule_cron}
              onChange={e => onChange({ schedule_cron: e.target.value })}
            />
            <span className="text-[10px] text-[var(--text-secondary)] block">
              {t('tasks.cronUtcHint', 'Cron schedules follow server local 24h time (DST-aware).')}
            </span>
            <CronPreviewHint cronExpression={schedule_cron} />
          </div>
        )}

        {/* One-shot DateTime */}
        {schedule_type === 'one_shot' && (
          <div className="md:col-span-7 space-y-0.5">
            <label className="text-[9px] uppercase font-bold text-brand-orange tracking-wider block mb-0.5">
              {t('tasks.targetDateLabel', 'Target Date & Time')}
            </label>
            <DateTime24hPicker
              required
              accent="orange"
              defaultHour={3}
              defaultMinute={0}
              value={schedule_datetime}
              onChange={(val) => onChange({ schedule_datetime: val })}
            />
          </div>
        )}
      </div>

      {/* Task duration limit */}
      <div className="grid grid-cols-1 md:grid-cols-12 gap-2.5 pt-2 border-t border-white/5">
        <div className="md:col-span-5 space-y-0.5">
          <label className="text-[9px] uppercase font-bold text-text-secondary tracking-wider block mb-0.5">Duration Type</label>
          <select
            className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none"
            value={duration_type}
            onChange={e => onChange({ duration_type: e.target.value })}
          >
            <option value="input_dependent">Input Dependent (FFmpeg processes naturally)</option>
            <option value="timer">Max Duration Timer</option>
            <option value="end_time">Target Datetime (Stop at absolute time)</option>
          </select>
        </div>

        {duration_type === 'timer' && (
          <div className="md:col-span-7 space-y-0.5">
            <label className="text-[9px] uppercase font-bold text-text-secondary tracking-wider block mb-0.5">Duration Limit (Seconds)</label>
            <input
              type="number" min="1"
              className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none"
              value={duration_seconds}
              onChange={e => onChange({ duration_seconds: Number(e.target.value) })}
            />
          </div>
        )}

        {duration_type === 'end_time' && (
          <div className="md:col-span-7 space-y-0.5">
            <label className="text-[9px] uppercase font-bold text-text-secondary tracking-wider block mb-0.5">Target Stop Datetime</label>
            <DateTime24hPicker
              required
              accent="lime"
              defaultHour={4}
              defaultMinute={0}
              value={duration_end_time || ''}
              onChange={(val) => onChange({ duration_end_time: val })}
            />
          </div>
        )}
      </div>

      {/* Retry policy */}
      <div className="grid grid-cols-2 gap-2 pt-2 border-t border-white/5">
        <div className="space-y-0.5">
          <label className="text-[9px] uppercase font-bold text-text-secondary tracking-wider block mb-0.5">Maximum Retries</label>
          <input
            type="number" min="0" max="10"
            className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none"
            value={retry_max}
            onChange={e => onChange({ retry_max: Number(e.target.value) })}
          />
        </div>
        <div className="space-y-0.5">
          <label className="text-[9px] uppercase font-bold text-text-secondary tracking-wider block mb-0.5">Retry Delay (Seconds)</label>
          <input
            type="number" min="1" max="300"
            className="w-full bg-white/5 border border-white/10 rounded-lg p-1.5 text-xs outline-none"
            value={retry_delay}
            onChange={e => onChange({ retry_delay: Number(e.target.value) })}
          />
        </div>
      </div>

      {/* Dependency Safety Capabilities */}
      <div className="p-2 bg-white/5 rounded-lg border border-white/5 space-y-2 mt-2">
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
    </div>
  );
};
export default React.memo(SchedulingFormSection);
