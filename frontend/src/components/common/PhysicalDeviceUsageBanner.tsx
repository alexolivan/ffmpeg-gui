import React from 'react';
import { useTranslation } from 'react-i18next';
import type {
  DecklinkDeviceCapability,
  PhysicalDeviceDirection,
  PhysicalDeviceEvaluation,
  PhysicalDeviceUsageEntry,
} from '../../utils/physicalDeviceUsage';

interface PhysicalDeviceUsageBannerProps {
  evaluation: PhysicalDeviceEvaluation | null;
  deviceLabel: string;
  currentDirection: PhysicalDeviceDirection;
  capability?: DecklinkDeviceCapability | null;
}

export const PhysicalDeviceUsageBanner: React.FC<PhysicalDeviceUsageBannerProps> = ({
  evaluation,
  deviceLabel,
  currentDirection,
  capability,
}) => {
  const { t } = useTranslation();

  if (!evaluation || !deviceLabel || evaluation.severity === 'available' || evaluation.severity === 'own') {
    return null;
  }

  const formatOwners = (entries: PhysicalDeviceUsageEntry[]): string =>
    entries
      .map((e) => {
        const typeLabel =
          e.ownerType === 'task'
            ? t('physicalDeviceUsage.ownerTask', 'Task')
            : t('physicalDeviceUsage.ownerService', 'Service');
        const dirLabel =
          e.direction === 'input'
            ? t('physicalDeviceUsage.directionInput', 'Input')
            : t('physicalDeviceUsage.directionOutput', 'Output');
        return `${e.ownerName} (${typeLabel} · ${dirLabel})`;
      })
      .join(', ');

  if (evaluation.severity === 'inactive') {
    return (
      <div className="flex items-start gap-2.5 p-2.5 rounded-lg bg-amber-500/10 border border-amber-500/30 text-[var(--text-primary)] text-xs mt-1.5">
        <span className="text-sm shrink-0">⛔</span>
        <div className="space-y-0.5 min-w-0">
          <div className="font-semibold text-amber-400">
            {t('physicalDeviceUsage.inactiveTitle', 'DeckLink sub-device is currently inactive')}
          </div>
          <div className="text-[11px] text-[var(--text-secondary)] leading-relaxed break-words">
            {t(
              'physicalDeviceUsage.inactiveDesc',
              '"{{device}}" is unmapped because its paired port is operating in Full Duplex mode{{connectorHint}}. Switch the card profile to Half Duplex under Hardware & I/O > DeckLink to use this port independently.',
              {
                device: deviceLabel,
                connectorHint: capability?.connector_mapping ? ` (${capability.connector_mapping})` : '',
              }
            )}
          </div>
        </div>
      </div>
    );
  }

  if (evaluation.severity === 'unsupported_direction') {
    const dirLabel =
      currentDirection === 'input'
        ? t('physicalDeviceUsage.directionInput', 'Input')
        : t('physicalDeviceUsage.directionOutput', 'Output');
    return (
      <div className="flex items-start gap-2.5 p-2.5 rounded-lg bg-red-500/10 border border-red-500/30 text-[var(--text-primary)] text-xs mt-1.5">
        <span className="text-sm shrink-0">⛔</span>
        <div className="space-y-0.5 min-w-0">
          <div className="font-semibold text-red-400">
            {t('physicalDeviceUsage.unsupportedDirectionTitle', 'Selected DeckLink connector does not support this direction')}
          </div>
          <div className="text-[11px] text-[var(--text-secondary)] leading-relaxed break-words">
            {t(
              'physicalDeviceUsage.unsupportedDirectionDesc',
              '"{{device}}" does not support {{direction}} in its current hardware configuration.',
              {
                device: deviceLabel,
                direction: dirLabel,
              }
            )}
          </div>
        </div>
      </div>
    );
  }

  if (evaluation.severity === 'running_same') {
    const dirLabel =
      currentDirection === 'input'
        ? t('physicalDeviceUsage.directionInput', 'Input')
        : t('physicalDeviceUsage.directionOutput', 'Output');
    return (
      <div className="flex items-start gap-2.5 p-2.5 rounded-lg bg-red-500/10 border border-red-500/30 text-[var(--text-primary)] text-xs mt-1.5">
        <span className="text-sm shrink-0">⚠️</span>
        <div className="space-y-0.5 min-w-0">
          <div className="font-semibold text-red-400">
            {t('physicalDeviceUsage.runningSameTitle', 'Physical device currently in use')}
          </div>
          <div className="text-[11px] text-[var(--text-secondary)] leading-relaxed break-words">
            {t(
              'physicalDeviceUsage.runningSameDesc',
              '"{{device}}" is actively used as {{direction}} by {{owners}}. You can save this configuration, but running both concurrently will fail at the hardware driver level.',
              {
                device: deviceLabel,
                direction: dirLabel,
                owners: formatOwners(evaluation.activeSame),
              }
            )}
          </div>
        </div>
      </div>
    );
  }

  if (evaluation.severity === 'running_opposite') {
    return (
      <div className="flex items-start gap-2.5 p-2.5 rounded-lg bg-amber-500/10 border border-amber-500/30 text-[var(--text-primary)] text-xs mt-1.5">
        <span className="text-sm shrink-0">⚠️</span>
        <div className="space-y-0.5 min-w-0">
          <div className="font-semibold text-amber-400">
            {t('physicalDeviceUsage.runningOppositeTitle', 'Device active in opposite direction (Half/Full-Duplex check)')}
          </div>
          <div className="text-[11px] text-[var(--text-secondary)] leading-relaxed break-words">
            {t(
              'physicalDeviceUsage.runningOppositeDesc',
              '"{{device}}" is actively used by {{owners}}. Concurrent capture and playout only works if this sub-device supports and is configured for full-duplex operation.',
              {
                device: deviceLabel,
                owners: formatOwners(evaluation.activeOpposite),
              }
            )}
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="flex items-start gap-2.5 p-2.5 rounded-lg bg-blue-500/10 border border-blue-500/30 text-[var(--text-primary)] text-xs mt-1.5">
      <span className="text-sm shrink-0">ℹ️</span>
      <div className="space-y-0.5 min-w-0">
        <div className="font-semibold text-blue-400">
          {t('physicalDeviceUsage.assignedStoppedTitle', 'Device also configured on inactive process')}
        </div>
        <div className="text-[11px] text-[var(--text-secondary)] leading-relaxed break-words">
          {t(
            'physicalDeviceUsage.assignedStoppedDesc',
            '"{{device}}" is configured in stopped or scheduled entry: {{owners}}. Make sure they do not run at the same time.',
            {
              device: deviceLabel,
              owners: formatOwners(evaluation.stoppedMatches),
            }
          )}
        </div>
      </div>
    </div>
  );
};
