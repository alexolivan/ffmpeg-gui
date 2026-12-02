import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';

interface CronPreviewResult {
  valid: boolean;
  next_run?: string | null;
  next_run_local?: string;
  tz_name?: string;
  tz_abbr?: string;
  utc_offset?: string;
}

export interface CronPreviewHintProps {
  API?: string;
  cronExpression: string;
}

export const CronPreviewHint: React.FC<CronPreviewHintProps> = ({
  API = '',
  cronExpression,
}) => {
  const { t } = useTranslation();
  const [preview, setPreview] = useState<CronPreviewResult | null>(null);

  useEffect(() => {
    const trimmed = cronExpression.trim();
    if (!trimmed) {
      return;
    }

    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      fetch(`${API}/tasks/cron-preview?expr=${encodeURIComponent(trimmed)}`, {
        signal: controller.signal,
      })
        .then((res) => (res.ok ? res.json() : null))
        .then((data: CronPreviewResult | null) => {
          if (data) {
            setPreview(data);
          }
        })
        .catch(() => {
          // Ignore abort/network glitches
        });
    }, 250);

    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [API, cronExpression]);

  if (!cronExpression.trim() || !preview) {
    return null;
  }

  if (!preview.valid) {
    return (
      <span className="text-[10px] text-red-400 font-semibold block">
        ⚠ {t('tasks.cronPreviewInvalid', 'Invalid cron expression')}
      </span>
    );
  }

  const formattedDt = preview.tz_abbr
    ? `${preview.next_run_local} ${preview.tz_abbr}`
    : preview.next_run_local;

  return (
    <span className="text-[10px] text-brand-lime font-mono block">
      🕒{' '}
      {t('tasks.cronPreviewNext', 'Next run: {{datetime}} ({{tz}})', {
        datetime: formattedDt,
        tz: preview.tz_name || 'Local',
      })}
    </span>
  );
};
