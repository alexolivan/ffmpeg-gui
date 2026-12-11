import React from 'react';
import { useTranslation } from 'react-i18next';
import type {
  DecklinkDeviceCapability,
  DecklinkSdkCompatibility,
  PhysicalDeviceDirection,
  PhysicalDeviceEvaluation,
  PhysicalDeviceKind,
  PhysicalDeviceUsageEntry,
} from '../../utils/physicalDeviceUsage';

interface PhysicalDeviceUsageBannerProps {
  evaluation: PhysicalDeviceEvaluation | null;
  deviceLabel: string;
  currentDirection: PhysicalDeviceDirection;
  deviceKind?: PhysicalDeviceKind;
  capability?: DecklinkDeviceCapability | null;
  sdkCompatibility?: DecklinkSdkCompatibility | null;
}

export const PhysicalDeviceUsageBanner: React.FC<PhysicalDeviceUsageBannerProps> = ({
  evaluation,
  deviceLabel,
  currentDirection,
  deviceKind,
  capability,
  sdkCompatibility,
}) => {
  const { t } = useTranslation();

  const hasSdkMismatch = Boolean(sdkCompatibility?.mismatch);
  const hasUsageWarning = Boolean(
    evaluation && deviceLabel && evaluation.severity !== 'available' && evaluation.severity !== 'own'
  );

  if (!hasSdkMismatch && !hasUsageWarning) {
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

  const sdkBanner =
    hasSdkMismatch && sdkCompatibility ? (
      sdkCompatibility.status === 'not_supported' ? (
        <div className="flex items-start gap-2.5 p-2.5 rounded-lg bg-red-500/10 border border-red-500/30 text-[var(--text-primary)] text-xs mt-1.5">
          <span className="text-sm shrink-0">⛔</span>
          <div className="space-y-0.5 min-w-0">
            <div className="font-semibold text-red-400">
              {t('physicalDeviceUsage.decklinkNotCompiledTitle', 'Selected FFmpeg build has no DeckLink support')}
            </div>
            <div className="text-[11px] text-[var(--text-secondary)] leading-relaxed break-words">
              {t(
                'physicalDeviceUsage.decklinkNotCompiledDesc',
                'The selected FFmpeg binary (e.g. system FFmpeg) was not compiled with DeckLink SDK support (--enable-decklink). Select a Forge FFmpeg build compiled with DeckLink support to use SDI/HDMI capture or playout.'
              )}
            </div>
          </div>
        </div>
      ) : (
        <div className="flex items-start gap-2.5 p-2.5 rounded-lg bg-amber-500/10 border border-amber-500/30 text-[var(--text-primary)] text-xs mt-1.5">
          <span className="text-sm shrink-0">⚠️</span>
          <div className="space-y-0.5 min-w-0">
            <div className="font-semibold text-amber-400">
              {t('physicalDeviceUsage.decklinkSdkMismatchTitle', 'DeckLink SDK / host driver version mismatch')}
            </div>
            <div className="text-[11px] text-[var(--text-secondary)] leading-relaxed break-words">
              {t(
                'physicalDeviceUsage.decklinkSdkMismatchDesc',
                'Selected FFmpeg build was compiled against DeckLink SDK {{buildSdk}}, while the host Desktop Video driver is {{hostDriver}}. Major version differences can cause capture/playout stalls or failures.',
                {
                  buildSdk: sdkCompatibility.buildSdkVersion,
                  hostDriver: sdkCompatibility.hostDriverVersion,
                }
              )}
            </div>
          </div>
        </div>
      )
    ) : null;

  let usageBanner: React.ReactNode = null;
  if (hasUsageWarning && evaluation) {
    if (evaluation.severity === 'inactive') {
      usageBanner = (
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
    } else if (evaluation.severity === 'unsupported_direction') {
      const dirLabel =
        currentDirection === 'input'
          ? t('physicalDeviceUsage.directionInput', 'Input')
          : t('physicalDeviceUsage.directionOutput', 'Output');
      usageBanner = (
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
    } else if (evaluation.severity === 'running_same') {
      const dirLabel =
        currentDirection === 'input'
          ? t('physicalDeviceUsage.directionInput', 'Input')
          : t('physicalDeviceUsage.directionOutput', 'Output');
      usageBanner = (
        <div className="flex items-start gap-2.5 p-2.5 rounded-lg bg-red-500/10 border border-red-500/30 text-[var(--text-primary)] text-xs mt-1.5">
          <span className="text-sm shrink-0">⚠️</span>
          <div className="space-y-0.5 min-w-0">
            <div className="font-semibold text-red-400">
              {t('physicalDeviceUsage.runningSameTitle', 'Physical device currently in use')}
            </div>
            <div className="text-[11px] text-[var(--text-secondary)] leading-relaxed break-words">
              {deviceKind === 'alsa'
                ? t(
                    'physicalDeviceUsage.alsaRunningSameDesc',
                    '"{{device}}" is actively locked as {{direction}} by {{owners}}. Direct ALSA hardware subdevices are exclusive; select another subdevice or route shared audio through a PipeWire Audio Hub.',
                    {
                      device: deviceLabel,
                      direction: dirLabel,
                      owners: formatOwners(evaluation.activeSame),
                    }
                  )
                : t(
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
    } else if (evaluation.severity === 'external_busy') {
      const comm = evaluation.externalOwner?.comm;
      const pid = evaluation.externalOwner?.pid;
      const procDesc = comm && pid ? `${comm} (PID ${pid})` : pid ? `PID ${pid}` : comm || t('physicalDeviceUsage.externalUnknownProcess', 'an external process');
      usageBanner = (
        <div className="flex items-start gap-2.5 p-2.5 rounded-lg bg-red-500/10 border border-red-500/30 text-[var(--text-primary)] text-xs mt-1.5">
          <span className="text-sm shrink-0">⚠️</span>
          <div className="space-y-0.5 min-w-0">
            <div className="font-semibold text-red-400">
              {t('physicalDeviceUsage.externalBusyTitle', 'ALSA subdevice currently held open by host process')}
            </div>
            <div className="text-[11px] text-[var(--text-secondary)] leading-relaxed break-words">
              {t(
                'physicalDeviceUsage.externalBusyDesc',
                '"{{device}}" is currently opened in the Linux ALSA subsystem by {{process}}. Direct hardware capture/playback will fail while locked; choose another subdevice or share audio via PipeWire Audio Hub.',
                {
                  device: deviceLabel,
                  process: procDesc,
                }
              )}
            </div>
          </div>
        </div>
      );
    } else if (evaluation.severity === 'running_opposite') {
      usageBanner = (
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
    } else {
      usageBanner = (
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
    }
  }

  return (
    <>
      {usageBanner}
      {sdkBanner}
    </>
  );
};
