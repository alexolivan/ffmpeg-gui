import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ShieldIcon } from '../Icons';
import { useOptionalTelemetry } from '../../context/TelemetryContext';
import { shouldBlockAlwaysOnForOutput, type HaTriggerStatus } from '../../utils/haHelpers';

interface ServiceHaSectionProps {
  API: string;
  haEnabled: boolean;
  haTriggerKey: string;
  haPolicy: 'master_only' | 'always_on' | string;
  haCriticalForHealth: boolean;
  autoStart?: boolean;
  outputConfig?: any;
  selectedBuild?: {
    id?: number;
    name?: string;
    ha_enabled?: boolean;
    status?: string;
    source_type?: string;
  } | null;
  exemptFromBuildCheck?: boolean;
  onChange: (updates: {
    ha_enabled?: boolean;
    ha_trigger_key?: string;
    ha_policy?: 'master_only' | 'always_on';
    ha_critical_for_health?: boolean;
  }) => void;
}

export const ServiceHaSection: React.FC<ServiceHaSectionProps> = ({
  API,
  haEnabled,
  haTriggerKey,
  haPolicy,
  haCriticalForHealth,
  outputConfig,
  selectedBuild,
  exemptFromBuildCheck = false,
  onChange,
}) => {
  const { t } = useTranslation();
  const telemetryCtx = useOptionalTelemetry();
  const [triggers, setTriggers] = useState<HaTriggerStatus[]>([]);

  useEffect(() => {
    let active = true;
    const loadTriggers = async () => {
      try {
        const res = await fetch(`${API}/api/ha/triggers`);
        if (res.ok && active) {
          const data = await res.json();
          if (Array.isArray(data)) {
            setTriggers(data);
          }
        }
      } catch {
        // Fallback to live telemetry triggers if fetch fails
      }
    };
    loadTriggers();
    return () => {
      active = false;
    };
  }, [API]);

  const effectiveTriggers =
    triggers.length > 0
      ? triggers
      : telemetryCtx?.haTriggers
      ? Object.values(telemetryCtx.haTriggers)
      : [];

  const blockAlwaysOn = shouldBlockAlwaysOnForOutput(outputConfig);
  const currentPolicy: 'master_only' | 'always_on' =
    blockAlwaysOn || haPolicy !== 'always_on' ? 'master_only' : 'always_on';

  useEffect(() => {
    if (haEnabled && blockAlwaysOn && haPolicy === 'always_on') {
      onChange({ ha_policy: 'master_only' });
    }
  }, [haEnabled, blockAlwaysOn, haPolicy]);

  const handleToggleHa = (checked: boolean) => {
    if (!checked) {
      onChange({
        ha_enabled: false,
        ha_trigger_key: '',
        ha_critical_for_health: false,
      });
      return;
    }
    const nextTrigger = haTriggerKey || effectiveTriggers[0]?.key || '';
    onChange({
      ha_enabled: true,
      ha_trigger_key: nextTrigger,
      ha_policy: blockAlwaysOn ? 'master_only' : currentPolicy,
    });
  };

  const isTriggerMissing =
    Boolean(haTriggerKey) && !effectiveTriggers.some((tr) => tr.key === haTriggerKey);

  const showBuildGuidance =
    Boolean(haEnabled) &&
    !exemptFromBuildCheck &&
    selectedBuild !== undefined &&
    (!selectedBuild ||
      !selectedBuild.ha_enabled ||
      selectedBuild.source_type === 'installed' ||
      (selectedBuild.status && selectedBuild.status !== 'ready'));

  return (
    <div className="glass-card p-3 !rounded-xl border border-[var(--glass-border)] space-y-2.5">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <ShieldIcon size={15} className="text-brand-orange" />
          <div>
            <h4 className="text-xs font-bold uppercase tracking-wider text-brand-orange">
              {t('ha.form.sectionTitle', 'High Availability (HA)')}
            </h4>
            <p className="text-[10px] text-[var(--text-secondary)]">
              {t(
                'ha.form.sectionSubtitle',
                'Bind service lifecycle to an HA cluster trigger (VIP / external signal).'
              )}
            </p>
          </div>
        </div>

        <label className="relative inline-flex items-center cursor-pointer">
          <input
            type="checkbox"
            checked={Boolean(haEnabled)}
            onChange={(e) => handleToggleHa(e.target.checked)}
            className="sr-only peer"
          />
          <div className="w-9 h-5 bg-[var(--track-bg)] rounded-full peer peer-checked:after:translate-x-full after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-[var(--text-primary)] after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-brand-orange"></div>
        </label>
      </div>

      {haEnabled && (
        <div className="pt-2 border-t border-[var(--glass-border)] space-y-3 animate-in fade-in duration-200">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <div>
              <label className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block mb-1">
                {t('ha.form.triggerLabel', 'HA Trigger')}
              </label>
              <select
                value={haTriggerKey || ''}
                onChange={(e) => onChange({ ha_trigger_key: e.target.value })}
                className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs text-[var(--text-primary)] font-mono focus:border-brand-orange outline-none"
              >
                {isTriggerMissing && (
                  <option value={haTriggerKey} disabled>
                    ⚠ {haTriggerKey} — {t('ha.form.triggerMissingLocal', 'not configured on this node')}
                  </option>
                )}
                {(!haTriggerKey || effectiveTriggers.length === 0) && (
                  <option value="" disabled={effectiveTriggers.length > 0}>
                    {t('ha.form.selectTrigger', 'Select trigger...')}
                  </option>
                )}
                {effectiveTriggers.map((tr) => (
                  <option key={tr.key} value={tr.key}>
                    {tr.key} — {tr.name} ({String(tr.last_state || 'standby').toUpperCase()})
                  </option>
                ))}
              </select>
              {isTriggerMissing && (
                <p className="text-[10px] text-amber-400 mt-1">
                  {t(
                    'ha.form.triggerMissingLocalHint',
                    'Trigger "{{key}}" does not exist on this node. Select a valid local trigger before saving.',
                    { key: haTriggerKey }
                  )}
                </p>
              )}
              {effectiveTriggers.length === 0 && (
                <p className="text-[10px] text-amber-400 mt-1">
                  {t(
                    'ha.form.noTriggersHint',
                    'No HA triggers configured yet. Create one under Settings -> Network.'
                  )}
                </p>
              )}
            </div>

            <div>
              <label className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block mb-1">
                {t('ha.form.policyLabel', 'Standby Policy')}
              </label>
              <select
                value={currentPolicy}
                onChange={(e) =>
                  onChange({ ha_policy: e.target.value === 'always_on' ? 'always_on' : 'master_only' })
                }
                className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs text-[var(--text-primary)] focus:border-brand-orange outline-none"
              >
                <option value="master_only">
                  {t('ha.form.policyMasterOnly', 'master_only (Run ONLY on ACTIVE node)')}
                </option>
                <option value="always_on" disabled={blockAlwaysOn}>
                  {t('ha.form.policyAlwaysOn', 'always_on (Hot-Standby ready on all nodes)')}
                </option>
              </select>
              <p className="text-[10px] text-[var(--text-secondary)] mt-1">
                {blockAlwaysOn
                  ? t(
                      'ha.form.fileBlocksAlwaysOn',
                      'Services with File/Archive output must use master_only to prevent shared-storage write collisions.'
                    )
                  : currentPolicy === 'master_only'
                  ? t(
                      'ha.form.masterOnlyDesc',
                      'Starts automatically when promoted to ACTIVE and stops immediately on STANDBY demotion.'
                    )
                  : t(
                      'ha.form.alwaysOnDesc',
                      'Runs continuously on STANDBY for zero-gap hot standby (Signal Watchdog emails suppressed on STANDBY).'
                    )}
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
            <label className="inline-flex items-center gap-2 text-xs text-[var(--text-primary)] cursor-pointer">
              <input
                type="checkbox"
                checked={Boolean(haCriticalForHealth)}
                onChange={(e) => onChange({ ha_critical_for_health: e.target.checked })}
                className="w-4 h-4 rounded accent-brand-orange cursor-pointer"
              />
              <span>
                {t(
                  'ha.form.criticalForHealth',
                  'Enable external health checking on this service (VRRP integrations, etc.)'
                )}
              </span>
            </label>
          </div>

          {showBuildGuidance && (
            <div className="p-2.5 rounded-lg bg-amber-500/10 border border-amber-500/30 text-[11px] text-amber-400">
              ⚠️{' '}
              {t(
                'ha.form.requireHaBuildWarning',
                'HA services require an explicit ready Forge build marked as [HA] (and HA shared media storage for file, overlay, or HLS paths).'
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
