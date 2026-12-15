import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { PlusIcon, RefreshIcon, ShieldIcon, TrashIcon, PencilIcon } from '../../Icons';
import { KeepalivedTemplateModal } from './KeepalivedTemplateModal';
import {
  validateHaHysteresis,
  type HaStatusResponse,
  type HaTriggerStatus,
} from '../../../utils/haHelpers';

interface HaTriggersCardProps {
  API: string;
  settings?: any;
  onUpdateSettings?: (newSettings: any) => Promise<void>;
}

const DEFAULT_FORM = {
  key: '',
  name: '',
  trigger_type: 'ip_presence' as 'ip_presence' | 'external_signal',
  target_ip: '',
  interface_name: '',
  hold_off_seconds: 3,
  demote_grace_seconds: 1,
  flap_window_seconds: 300,
  flap_threshold: 4,
  health_enabled: true,
};

export const HaTriggersCard: React.FC<HaTriggersCardProps> = ({
  API,
  settings,
  onUpdateSettings,
}) => {
  const { t } = useTranslation();
  const [statusData, setStatusData] = useState<HaStatusResponse | null>(null);
  const [triggers, setTriggers] = useState<HaTriggerStatus[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Trigger create/edit modal state
  const [showModal, setShowModal] = useState(false);
  const [editingKey, setEditingKey] = useState<string | null>(null);
  const [form, setForm] = useState({ ...DEFAULT_FORM });
  const [savingTrigger, setSavingTrigger] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  // Keepalived modal
  const [templateKey, setTemplateKey] = useState<string | null>(null);

  // Cluster Node Weight & SSL Owner state
  const [haWeight, setHaWeight] = useState<number>(settings?.ha_weight ?? 100);
  const [haSslTriggerKey, setHaSslTriggerKey] = useState<string>(settings?.ha_ssl_trigger_key || '');
  const [savingNodeHa, setSavingNodeHa] = useState(false);
  const [syncingSsl, setSyncingSsl] = useState(false);
  const [sslSyncMsg, setSslSyncMsg] = useState<string | null>(null);
  const sslDisabled = (settings?.ssl_mode || 'disabled') === 'disabled';

  useEffect(() => {
    setHaWeight(settings?.ha_weight ?? 100);
    setHaSslTriggerKey(settings?.ha_ssl_trigger_key || '');
  }, [settings?.ha_weight, settings?.ha_ssl_trigger_key]);

  const loadHaStatus = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${API}/api/ha/status`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data: HaStatusResponse = await res.json();
      setStatusData(data);
      setTriggers(Array.isArray(data.triggers) ? data.triggers : []);
    } catch (err: any) {
      setError(err?.message || 'Failed to load HA triggers');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadHaStatus();
  }, [API]);

  const openCreate = () => {
    setEditingKey(null);
    setForm({ ...DEFAULT_FORM });
    setFormError(null);
    setShowModal(true);
  };

  const openEdit = (tr: HaTriggerStatus) => {
    setEditingKey(tr.key);
    setForm({
      key: tr.key,
      name: tr.name,
      trigger_type: tr.trigger_type === 'external_signal' ? 'external_signal' : 'ip_presence',
      target_ip: tr.target_ip || '',
      interface_name: tr.interface_name || '',
      hold_off_seconds: tr.hold_off_seconds,
      demote_grace_seconds: tr.demote_grace_seconds,
      flap_window_seconds: tr.flap_window_seconds,
      flap_threshold: tr.flap_threshold,
      health_enabled: tr.health_enabled,
    });
    setFormError(null);
    setShowModal(true);
  };

  const handleSaveTrigger = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);
    const hyst = validateHaHysteresis(
      form.hold_off_seconds,
      form.demote_grace_seconds,
      form.flap_window_seconds,
      form.flap_threshold
    );
    if (!hyst.valid) {
      setFormError(t(hyst.errorKey || '', hyst.defaultMessage || 'Invalid hysteresis settings'));
      return;
    }

    setSavingTrigger(true);
    try {
      const url = editingKey
        ? `${API}/api/ha/triggers/${encodeURIComponent(editingKey)}`
        : `${API}/api/ha/triggers`;
      const method = editingKey ? 'PUT' : 'POST';
      const payload = editingKey
        ? {
            name: form.name,
            trigger_type: form.trigger_type,
            target_ip: form.trigger_type === 'ip_presence' ? form.target_ip : null,
            interface_name: form.interface_name || null,
            hold_off_seconds: form.hold_off_seconds,
            demote_grace_seconds: form.demote_grace_seconds,
            flap_window_seconds: form.flap_window_seconds,
            flap_threshold: form.flap_threshold,
            health_enabled: form.health_enabled,
          }
        : form;

      const res = await fetch(url, {
        method,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        const msg = typeof body?.detail === 'string' ? body.detail : body?.detail?.message || `HTTP ${res.status}`;
        throw new Error(msg);
      }
      setShowModal(false);
      await loadHaStatus();
    } catch (err: any) {
      setFormError(err?.message || 'Error saving trigger');
    } finally {
      setSavingTrigger(false);
    }
  };

  const handleDeleteTrigger = async (key: string) => {
    if (!window.confirm(t('ha.triggers.confirmDelete', `Delete HA trigger '${key}'?`, { key }))) return;
    setError(null);
    try {
      const res = await fetch(`${API}/api/ha/triggers/${encodeURIComponent(key)}`, {
        method: 'DELETE',
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        const msg = typeof body?.detail === 'string' ? body.detail : body?.detail?.message || `HTTP ${res.status}`;
        throw new Error(msg);
      }
      await loadHaStatus();
    } catch (err: any) {
      setError(err?.message || 'Failed to delete trigger');
    }
  };

  const handleSignal = async (key: string, targetState: 'active' | 'standby') => {
    setError(null);
    try {
      const res = await fetch(`${API}/api/ha/triggers/${encodeURIComponent(key)}/signal`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ state: targetState, force: false }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(body?.detail || `HTTP ${res.status}`);
      }
      await loadHaStatus();
    } catch (err: any) {
      setError(err?.message || 'Failed to apply trigger signal');
    }
  };

  const handleSaveNodeHaSettings = async () => {
    setSavingNodeHa(true);
    setError(null);
    try {
      const payload = {
        ha_weight: haWeight,
        ha_ssl_trigger_key: haSslTriggerKey,
      };
      if (onUpdateSettings) {
        await onUpdateSettings(payload);
      } else {
        const res = await fetch(`${API}/api/settings`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        const body = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(body?.detail || `HTTP ${res.status}`);
      }
      await loadHaStatus();
    } catch (err: any) {
      setError(err?.message || 'Failed to update HA node settings');
    } finally {
      setSavingNodeHa(false);
    }
  };

  const handleSyncSslNow = async () => {
    setSyncingSsl(true);
    setSslSyncMsg(null);
    setError(null);
    try {
      const res = await fetch(`${API}/api/ha/ssl/sync-now`, { method: 'POST' });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data?.detail || `HTTP ${res.status}`);
      setSslSyncMsg(
        t(
          'ha.ssl.syncResult',
          `Pushed: ${data.pushed ?? 0}, Unchanged: ${data.unchanged ?? 0}, Failed: ${data.failed ?? 0}`,
          { pushed: data.pushed ?? 0, unchanged: data.unchanged ?? 0, failed: data.failed ?? 0 }
        )
      );
    } catch (err: any) {
      setError(err?.message || 'SSL sync failed');
    } finally {
      setSyncingSsl(false);
    }
  };

  const stateBadgeClass = (tr: HaTriggerStatus) => {
    const rt = String(tr.runtime_state || tr.last_state || 'standby').toLowerCase();
    if (rt === 'active') return 'bg-brand-lime/15 text-brand-lime border-brand-lime/35';
    if (rt === 'promoting' || rt === 'demoting') return 'bg-amber-500/15 text-amber-400 border-amber-500/35';
    return 'bg-[var(--input-bg)] text-[var(--text-secondary)] border-[var(--glass-border)]';
  };

  return (
    <div className="glass-card p-5 !rounded-2xl space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--glass-border)] pb-3">
        <div className="flex items-center gap-2">
          <ShieldIcon size={16} className="text-brand-orange" />
          <div>
            <h4 className="text-brand-orange font-bold text-xs uppercase tracking-wider">
              {t('ha.triggers.cardTitle', 'High Availability Triggers & Cluster Ownership (HA-1)')}
            </h4>
            <p className="text-[11px] text-[var(--text-secondary)]">
              {t(
                'ha.triggers.cardSubtitle',
                'Define VIP presence or external Keepalived signals with asymmetric anti-flapping hysteresis.'
              )}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={loadHaStatus}
            disabled={loading}
            className="px-2.5 py-1.5 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)] text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
            title={t('common.refresh', 'Refresh')}
          >
            <RefreshIcon size={14} className={loading ? 'animate-spin' : ''} />
          </button>
          <button
            type="button"
            onClick={openCreate}
            className="px-3 py-1.5 rounded-lg bg-brand-lime/15 border border-brand-lime/35 text-brand-lime text-xs font-bold flex items-center gap-1.5 hover:bg-brand-lime/25 cursor-pointer"
          >
            <PlusIcon size={14} />
            <span>{t('ha.triggers.newButton', 'New HA Trigger')}</span>
          </button>
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-xl bg-red-500/10 border border-red-500/30 text-xs text-red-400">
          {error}
        </div>
      )}

      {/* Triggers list */}
      {triggers.length === 0 ? (
        <div className="p-4 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)] text-xs text-[var(--text-secondary)] text-center">
          {t('ha.triggers.empty', 'No HA triggers configured yet.')}
        </div>
      ) : (
        <div className="space-y-2.5">
          {triggers.map((tr) => (
            <div
              key={tr.key}
              className="p-3 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)] flex flex-col lg:flex-row lg:items-center justify-between gap-3"
            >
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-xs font-bold text-[var(--text-primary)]">{tr.key}</span>
                  <span className="text-xs text-[var(--text-secondary)]">— {tr.name}</span>
                  <span className={`px-2 py-0.5 rounded border text-[10px] font-mono font-bold uppercase ${stateBadgeClass(tr)}`}>
                    {String(tr.runtime_state || tr.last_state).toUpperCase()}
                  </span>
                  {tr.is_flapping && (
                    <span className="px-2 py-0.5 rounded border text-[10px] font-mono font-bold bg-red-500/15 text-red-400 border-red-500/35">
                      {t('ha.badges.flapping', 'FLAPPING')}
                    </span>
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-3 text-[10px] font-mono text-[var(--text-secondary)]">
                  <span>{tr.trigger_type === 'ip_presence' ? `VIP: ${tr.target_ip}${tr.interface_name ? ` @ ${tr.interface_name}` : ''}` : 'EXTERNAL SIGNAL'}</span>
                  <span>Hold: {tr.effective_hold_off}s (base {tr.hold_off_seconds}s)</span>
                  <span>Demote: {tr.demote_grace_seconds}s</span>
                  <span>Services: {tr.linked_services?.length ?? 0}</span>
                  <span>Health: {tr.health_enabled ? 'ON' : 'OFF'}</span>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-1.5">
                {tr.trigger_type === 'external_signal' && (
                  <>
                    <button
                      type="button"
                      onClick={() => handleSignal(tr.key, 'active')}
                      className="px-2 py-1 rounded-lg bg-brand-lime/10 border border-brand-lime/30 text-brand-lime text-[10px] font-bold hover:bg-brand-lime/20 cursor-pointer"
                    >
                      {t('ha.triggers.signalActive', 'Signal ACTIVE')}
                    </button>
                    <button
                      type="button"
                      onClick={() => handleSignal(tr.key, 'standby')}
                      className="px-2 py-1 rounded-lg bg-amber-500/10 border border-amber-500/30 text-amber-400 text-[10px] font-bold hover:bg-amber-500/20 cursor-pointer"
                    >
                      {t('ha.triggers.signalStandby', 'Signal STANDBY')}
                    </button>
                  </>
                )}
                <button
                  type="button"
                  onClick={() => setTemplateKey(tr.key)}
                  className="px-2 py-1 rounded-lg bg-[var(--bg-card)] border border-[var(--glass-border)] text-[var(--text-primary)] text-[10px] font-bold hover:border-brand-blue/50 cursor-pointer"
                >
                  {t('ha.triggers.keepalivedBtn', 'Keepalived Snippet')}
                </button>
                <button
                  type="button"
                  onClick={() => openEdit(tr)}
                  className="p-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--glass-border)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
                  title={t('common.edit', 'Edit')}
                >
                  <PencilIcon size={13} />
                </button>
                <button
                  type="button"
                  onClick={() => handleDeleteTrigger(tr.key)}
                  className="p-1.5 rounded-lg bg-red-500/10 border border-red-500/25 text-red-400 hover:bg-red-500/20 cursor-pointer"
                  title={t('common.delete', 'Delete')}
                >
                  <TrashIcon size={13} />
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Node HA Weight & Cluster SSL Ownership */}
      <div className="pt-3 border-t border-[var(--glass-border)] grid grid-cols-1 md:grid-cols-3 gap-3 items-end">
        <div>
          <label className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block mb-1">
            {t('ha.node.weightLabel', 'Local Node HA Weight')}
          </label>
          <input
            type="number"
            min={1}
            max={10000}
            value={haWeight}
            onChange={(e) => setHaWeight(parseInt(e.target.value, 10) || 100)}
            className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs font-mono text-[var(--text-primary)]"
          />
          {statusData?.ha_node_id && (
            <span className="text-[9px] font-mono text-[var(--text-secondary)] block mt-0.5 truncate">
              Node UUID: {statusData.ha_node_id}
            </span>
          )}
        </div>

        <div>
          <label className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block mb-1">
            {t('ha.ssl.ownerTriggerLabel', 'Cluster SSL Renewal Owner Trigger')}
          </label>
          <select
            value={haSslTriggerKey}
            onChange={(e) => setHaSslTriggerKey(e.target.value)}
            className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs font-mono text-[var(--text-primary)]"
          >
            <option value="">{t('ha.ssl.standaloneOption', 'None — follow local SSL settings')}</option>
            {triggers.map((tr) => (
              <option key={tr.key} value={tr.key}>
                {tr.key} ({String(tr.last_state || 'standby').toUpperCase()})
              </option>
            ))}
          </select>
          <span className="text-[10px] text-[var(--text-secondary)] block mt-0.5">
            {t(
              'ha.ssl.ownerTriggerHint',
              "Optional. Only applies when Let's Encrypt (ACME) is enabled; STANDBY nodes skip renewal."
            )}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={savingNodeHa}
            onClick={handleSaveNodeHaSettings}
            className="px-3 py-1.5 rounded-lg bg-brand-blue/15 border border-brand-blue/35 text-brand-blue text-xs font-bold hover:bg-brand-blue/25 disabled:opacity-40 cursor-pointer"
          >
            {savingNodeHa ? t('common.saving', 'Saving...') : t('ha.node.saveOwnership', 'Save HA Node')}
          </button>
          <button
            type="button"
            disabled={syncingSsl || sslDisabled}
            title={sslDisabled ? t('ha.ssl.disabledTooltip', 'SSL is disabled on this node') : undefined}
            onClick={handleSyncSslNow}
            className="px-3 py-1.5 rounded-lg bg-brand-lime/15 border border-brand-lime/35 text-brand-lime text-xs font-bold hover:bg-brand-lime/25 disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
          >
            {syncingSsl ? t('ha.ssl.syncing', 'Syncing...') : t('ha.ssl.syncNowBtn', 'Sync SSL Now')}
          </button>
        </div>
      </div>

      {sslSyncMsg && (
        <div className="p-2.5 rounded-lg bg-brand-lime/10 border border-brand-lime/30 text-[11px] font-mono text-brand-lime">
          {sslSyncMsg}
        </div>
      )}

      {/* Trigger Create/Edit Modal */}
      {showModal && (
        <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
          <form
            onSubmit={handleSaveTrigger}
            className="glass-card w-full max-w-lg !rounded-2xl border border-[var(--glass-border)] p-5 space-y-3"
          >
            <div className="flex items-center justify-between border-b border-[var(--glass-border)] pb-2">
              <h3 className="text-sm font-bold text-[var(--text-primary)]">
                {editingKey
                  ? t('ha.triggers.editModalTitle', `Edit HA Trigger: ${editingKey}`, { key: editingKey })
                  : t('ha.triggers.createModalTitle', 'Create HA Trigger')}
              </h3>
              <button
                type="button"
                onClick={() => setShowModal(false)}
                className="text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
              >
                ✕
              </button>
            </div>

            {formError && (
              <div className="p-2.5 rounded-lg bg-red-500/10 border border-red-500/30 text-xs text-red-400">
                {formError}
              </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block mb-1">
                  {t('ha.triggers.keyLabel', 'Trigger Key')}
                </label>
                <input
                  type="text"
                  required
                  disabled={Boolean(editingKey)}
                  value={form.key}
                  onChange={(e) => setForm({ ...form, key: e.target.value })}
                  placeholder="vip_primary"
                  className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs font-mono text-[var(--text-primary)] disabled:opacity-50"
                />
              </div>
              <div>
                <label className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block mb-1">
                  {t('ha.triggers.nameLabel', 'Display Name')}
                </label>
                <input
                  type="text"
                  required
                  value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                  placeholder="Primary Cluster VIP"
                  className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs text-[var(--text-primary)]"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <div>
                <label className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block mb-1">
                  {t('ha.triggers.typeLabel', 'Trigger Type')}
                </label>
                <select
                  value={form.trigger_type}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      trigger_type: e.target.value === 'external_signal' ? 'external_signal' : 'ip_presence',
                    })
                  }
                  className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs text-[var(--text-primary)]"
                >
                  <option value="ip_presence">ip_presence</option>
                  <option value="external_signal">external_signal</option>
                </select>
              </div>
              {form.trigger_type === 'ip_presence' && (
                <>
                  <div>
                    <label className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block mb-1">
                      {t('ha.triggers.targetIpLabel', 'Target VIP')}
                    </label>
                    <input
                      type="text"
                      required
                      value={form.target_ip}
                      onChange={(e) => setForm({ ...form, target_ip: e.target.value })}
                      placeholder="198.51.100.10"
                      className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs font-mono text-[var(--text-primary)]"
                    />
                  </div>
                  <div>
                    <label className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block mb-1">
                      {t('ha.triggers.ifaceLabel', 'NIC (optional)')}
                    </label>
                    <input
                      type="text"
                      value={form.interface_name}
                      onChange={(e) => setForm({ ...form, interface_name: e.target.value })}
                      placeholder="eth0"
                      className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs font-mono text-[var(--text-primary)]"
                    />
                  </div>
                </>
              )}
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
              <div>
                <label className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block mb-1">
                  {t('ha.triggers.holdOffLabel', 'Hold-off (s)')}
                </label>
                <input
                  type="number"
                  min={0}
                  max={300}
                  value={form.hold_off_seconds}
                  onChange={(e) => setForm({ ...form, hold_off_seconds: parseInt(e.target.value, 10) || 0 })}
                  className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2 py-1 text-xs font-mono text-[var(--text-primary)]"
                />
              </div>
              <div>
                <label className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block mb-1">
                  {t('ha.triggers.demoteGraceLabel', 'Demote (s)')}
                </label>
                <input
                  type="number"
                  min={0}
                  max={300}
                  value={form.demote_grace_seconds}
                  onChange={(e) => setForm({ ...form, demote_grace_seconds: parseInt(e.target.value, 10) || 0 })}
                  className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2 py-1 text-xs font-mono text-[var(--text-primary)]"
                />
              </div>
              <div>
                <label className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block mb-1">
                  {t('ha.triggers.flapWindowLabel', 'Flap Win (s)')}
                </label>
                <input
                  type="number"
                  min={10}
                  max={3600}
                  value={form.flap_window_seconds}
                  onChange={(e) => setForm({ ...form, flap_window_seconds: parseInt(e.target.value, 10) || 300 })}
                  className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2 py-1 text-xs font-mono text-[var(--text-primary)]"
                />
              </div>
              <div>
                <label className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block mb-1">
                  {t('ha.triggers.flapThresholdLabel', 'Flap Thr')}
                </label>
                <input
                  type="number"
                  min={2}
                  max={50}
                  value={form.flap_threshold}
                  onChange={(e) => setForm({ ...form, flap_threshold: parseInt(e.target.value, 10) || 4 })}
                  className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2 py-1 text-xs font-mono text-[var(--text-primary)]"
                />
              </div>
            </div>

            <label className="inline-flex items-center gap-2 text-xs text-[var(--text-primary)] cursor-pointer pt-1">
              <input
                type="checkbox"
                checked={form.health_enabled}
                onChange={(e) => setForm({ ...form, health_enabled: e.target.checked })}
                className="w-4 h-4 rounded accent-brand-lime cursor-pointer"
              />
              <span>{t('ha.triggers.healthEnabledLabel', 'Enable passive GET /api/ha/health/<key> endpoint')}</span>
            </label>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setShowModal(false)}
                className="px-3 py-1.5 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)] text-xs font-bold text-[var(--text-secondary)] cursor-pointer"
              >
                {t('common.cancel', 'Cancel')}
              </button>
              <button
                type="submit"
                disabled={savingTrigger}
                className="px-3 py-1.5 rounded-lg bg-brand-lime/15 border border-brand-lime/35 text-brand-lime text-xs font-bold hover:bg-brand-lime/25 disabled:opacity-40 cursor-pointer"
              >
                {savingTrigger ? t('common.saving', 'Saving...') : t('common.save', 'Save')}
              </button>
            </div>
          </form>
        </div>
      )}

      {templateKey && (
        <KeepalivedTemplateModal
          API={API}
          triggerKey={templateKey}
          defaultWeight={haWeight}
          onClose={() => setTemplateKey(null)}
        />
      )}
    </div>
  );
};
