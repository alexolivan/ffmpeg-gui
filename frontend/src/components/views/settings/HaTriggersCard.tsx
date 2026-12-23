import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { PlusIcon, RefreshIcon, ShieldIcon, TrashIcon, PencilIcon } from '../../Icons';
import { KeepalivedTemplateModal } from './KeepalivedTemplateModal';
import {
  summarizeElectionQuorum,
  validateHaElectionParams,
  validateHaHysteresis,
  type HaStatusResponse,
  type HaTriggerStatus,
} from '../../../utils/haHelpers';

interface HaTriggersCardProps {
  API: string;
  haWeight: number;
  onHaWeightChange: (weight: number) => void;
  onTriggersChanged?: () => void;
}

interface ElectionPeerCandidate {
  id: number;
  name: string;
  node_role?: string;
  allow_ha_replication?: boolean;
  status?: string;
}

const DEFAULT_FORM = {
  key: '',
  name: '',
  trigger_type: 'ip_presence' as 'ip_presence' | 'external_signal' | 'cluster_election',
  target_ip: '',
  interface_name: '',
  hold_off_seconds: 3,
  demote_grace_seconds: 1,
  flap_window_seconds: 300,
  flap_threshold: 4,
  health_enabled: true,
  election_heartbeat_interval_seconds: 2,
  election_lease_ttl_seconds: 10,
  election_preempt: false,
  election_peer_ids: [] as number[],
};

export const HaTriggersCard: React.FC<HaTriggersCardProps> = ({
  API,
  haWeight,
  onHaWeightChange,
  onTriggersChanged,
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

  // Keepalived modal & election candidates
  const [templateKey, setTemplateKey] = useState<string | null>(null);
  const [eligiblePeers, setEligiblePeers] = useState<ElectionPeerCandidate[]>([]);
  const [steppingDownKey, setSteppingDownKey] = useState<string | null>(null);
  const followUpTimersRef = useRef<number[]>([]);

  const loadHaStatus = useCallback(async (silent = false) => {
    if (!silent) {
      setLoading(true);
      setError(null);
    }
    try {
      const [res, peersRes] = await Promise.all([
        fetch(`${API}/api/ha/status`),
        fetch(`${API}/api/peers/remote-nodes`).catch(() => null),
      ]);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data: HaStatusResponse = await res.json();
      setStatusData(data);
      setTriggers(Array.isArray(data.triggers) ? data.triggers : []);
      if (peersRes && peersRes.ok) {
        const peersData = await peersRes.json().catch(() => []);
        if (Array.isArray(peersData)) {
          setEligiblePeers(
            peersData.filter(
              (p: ElectionPeerCandidate) =>
                Boolean(p.allow_ha_replication) || String(p.node_role || 'member').toLowerCase() === 'voter_only'
            )
          );
        }
      }
    } catch (err: any) {
      if (!silent) {
        setError(err?.message || 'Failed to load HA triggers');
      }
    } finally {
      if (!silent) {
        setLoading(false);
      }
    }
  }, [API]);

  const scheduleFollowUpRefreshes = useCallback((delaysMs: number[]) => {
    followUpTimersRef.current.forEach((timerId) => window.clearTimeout(timerId));
    followUpTimersRef.current = delaysMs.map((ms) =>
      window.setTimeout(() => {
        void loadHaStatus(true);
      }, ms)
    );
  }, [loadHaStatus]);

  useEffect(() => {
    void loadHaStatus(false);
    const intervalId = window.setInterval(() => {
      if (document.visibilityState !== 'hidden') {
        void loadHaStatus(true);
      }
    }, 5000);
    return () => {
      window.clearInterval(intervalId);
      followUpTimersRef.current.forEach((timerId) => window.clearTimeout(timerId));
      followUpTimersRef.current = [];
    };
  }, [loadHaStatus]);

  const openCreate = () => {
    setEditingKey(null);
    setForm({ ...DEFAULT_FORM });
    setFormError(null);
    setShowModal(true);
  };

  const openEdit = (tr: HaTriggerStatus) => {
    setEditingKey(tr.key);
    const tType =
      tr.trigger_type === 'external_signal'
        ? 'external_signal'
        : tr.trigger_type === 'cluster_election'
        ? 'cluster_election'
        : 'ip_presence';
    setForm({
      key: tr.key,
      name: tr.name,
      trigger_type: tType,
      target_ip: tr.target_ip || '',
      interface_name: tr.interface_name || '',
      hold_off_seconds: tr.hold_off_seconds,
      demote_grace_seconds: tr.demote_grace_seconds,
      flap_window_seconds: tr.flap_window_seconds,
      flap_threshold: tr.flap_threshold,
      health_enabled: tr.health_enabled,
      election_heartbeat_interval_seconds: tr.election_heartbeat_interval_seconds ?? 2,
      election_lease_ttl_seconds: tr.election_lease_ttl_seconds ?? 10,
      election_preempt: Boolean(tr.election_preempt),
      election_peer_ids: Array.isArray(tr.election_peer_ids) ? tr.election_peer_ids : [],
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
    if (form.trigger_type === 'cluster_election') {
      const elVal = validateHaElectionParams(
        form.election_heartbeat_interval_seconds,
        form.election_lease_ttl_seconds,
        form.demote_grace_seconds
      );
      if (!elVal.valid) {
        setFormError(t(elVal.errorKey || '', elVal.defaultMessage || 'Invalid election settings'));
        return;
      }
    }

    setSavingTrigger(true);
    try {
      const url = editingKey
        ? `${API}/api/ha/triggers/${encodeURIComponent(editingKey)}`
        : `${API}/api/ha/triggers`;
      const method = editingKey ? 'PUT' : 'POST';
      const peerIdsPayload =
        form.trigger_type === 'cluster_election' && form.election_peer_ids.length > 0
          ? form.election_peer_ids
          : null;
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
            election_heartbeat_interval_seconds: form.election_heartbeat_interval_seconds,
            election_lease_ttl_seconds: form.election_lease_ttl_seconds,
            election_preempt: form.election_preempt,
            election_peer_ids: peerIdsPayload,
          }
        : {
            ...form,
            target_ip: form.trigger_type === 'ip_presence' ? form.target_ip : null,
            interface_name: form.interface_name || null,
            election_peer_ids: peerIdsPayload,
          };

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
      onTriggersChanged?.();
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
      onTriggersChanged?.();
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
      await loadHaStatus(true);
      onTriggersChanged?.();
      scheduleFollowUpRefreshes([2500, 6000]);
    } catch (err: any) {
      setError(err?.message || 'Failed to apply trigger signal');
    }
  };

  const handleStepDown = async (tr: HaTriggerStatus) => {
    if (
      !window.confirm(
        t(
          'ha.election.stepDownConfirm',
          'Step down leadership for "{{key}}"? Active HA master_only services will stop locally and another quorum peer will assume ACTIVE leadership.',
          { key: tr.key }
        )
      )
    ) {
      return;
    }
    setSteppingDownKey(tr.key);
    setError(null);
    try {
      const res = await fetch(`${API}/api/ha/triggers/${encodeURIComponent(tr.key)}/step-down`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ reason: 'ui_manual' }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(body?.detail || `HTTP ${res.status}`);
      }
      await loadHaStatus(true);
      onTriggersChanged?.();
      scheduleFollowUpRefreshes([2500, 6000]);
    } catch (err: any) {
      setError(err?.message || 'Failed to step down trigger');
    } finally {
      setSteppingDownKey(null);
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
              {t('ha.triggers.cardTitle', 'High Availability Triggers & Cluster Ownership')}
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
            onClick={() => void loadHaStatus(false)}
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
                  {tr.trigger_type === 'cluster_election' && tr.election?.quorum_warning && (
                    <span
                      className="px-2 py-0.5 rounded border text-[10px] font-bold bg-amber-500/15 text-amber-400 border-amber-500/35"
                      title={
                        tr.election.quorum_warning === 'EVEN_QUORUM_NO_FAULT_TOLERANCE'
                          ? t(
                              'ha.election.evenQuorumHint',
                              'Even voter count provides zero fault tolerance; add a 3rd member or ffmpeg-gui-quorator witness.'
                            )
                          : t(
                              'ha.election.soloNodeHint',
                              'Single voter node configured; add peers for distributed quorum.'
                            )
                      }
                    >
                      ⚠️{' '}
                      {tr.election.quorum_warning === 'EVEN_QUORUM_NO_FAULT_TOLERANCE'
                        ? t('ha.election.evenQuorumBadge', 'Even quorum — no fault tolerance')
                        : tr.election.quorum_warning === 'SOLO_ELECTION_NODE'
                        ? t('ha.election.soloNodeBadge', 'Single node — no quorum')
                        : tr.election.quorum_warning}
                    </span>
                  )}
                  {tr.trigger_type === 'cluster_election' && tr.election?.readiness_blocked_reason && (
                    <span
                      className="px-2 py-0.5 rounded border text-[10px] font-bold bg-amber-500/15 text-amber-400 border-amber-500/35"
                      title={tr.election.readiness_blocked_reason}
                    >
                      ⚠️ {t('ha.election.notReadyBadge', 'Not ready')}
                    </span>
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-3 text-[10px] font-mono text-[var(--text-secondary)]">
                  <span>
                    {(() => {
                      if (tr.trigger_type === 'ip_presence') {
                        return `VIP: ${tr.target_ip}${tr.interface_name ? ` @ ${tr.interface_name}` : ''}`;
                      }
                      if (tr.trigger_type !== 'cluster_election') {
                        return 'EXTERNAL SIGNAL';
                      }
                      const q = summarizeElectionQuorum(tr);
                      if (q.isActive) {
                        return t(
                          'ha.election.summaryActive',
                          'CLUSTER ELECTION · Votes: {{votes}}/{{total}} (quorum {{min}}) · Online: {{online}}/{{total}}',
                          {
                            votes: q.votesGranted,
                            total: q.votersTotal,
                            min: q.quorumRequired,
                            online: q.onlineVoters,
                          }
                        );
                      }
                      if (q.hasLeader) {
                        return t(
                          'ha.election.summaryStandbyLeader',
                          'CLUSTER ELECTION · Active: {{leader}} · Voters online: {{online}}/{{total}} (quorum {{min}})',
                          {
                            leader: q.leaderLabel,
                            online: q.onlineVoters,
                            total: q.votersTotal,
                            min: q.quorumRequired,
                          }
                        );
                      }
                      return t(
                        'ha.election.summaryNoQuorum',
                        'CLUSTER ELECTION · No quorum · Voters online: {{online}}/{{total}} (quorum {{min}})',
                        {
                          online: q.onlineVoters,
                          total: q.votersTotal,
                          min: q.quorumRequired,
                        }
                      );
                    })()}
                  </span>
                  {tr.trigger_type === 'cluster_election' && (
                    <>
                      <span>HB: {tr.election_heartbeat_interval_seconds ?? 2}s / TTL: {tr.election_lease_ttl_seconds ?? 10}s</span>
                      <span>{tr.election_preempt ? t('ha.election.preemptBadge', 'Preempt') : t('ha.election.stickyBadge', 'Sticky')}</span>
                    </>
                  )}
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
                {tr.trigger_type === 'cluster_election' &&
                  String(tr.runtime_state || tr.last_state).toLowerCase() === 'active' && (
                    <button
                      type="button"
                      disabled={steppingDownKey === tr.key}
                      onClick={() => handleStepDown(tr)}
                      className="px-2 py-1 rounded-lg bg-amber-500/15 border border-amber-500/35 text-amber-400 text-[10px] font-bold hover:bg-amber-500/25 disabled:opacity-50 cursor-pointer"
                    >
                      {steppingDownKey === tr.key
                        ? t('ha.election.steppingDown', 'Stepping down...')
                        : t('ha.election.stepDownBtn', 'Step-down')}
                    </button>
                  )}
                {tr.trigger_type !== 'cluster_election' && (
                  <button
                    type="button"
                    onClick={() => setTemplateKey(tr.key)}
                    className="px-2 py-1 rounded-lg bg-[var(--bg-card)] border border-[var(--glass-border)] text-[var(--text-primary)] text-[10px] font-bold hover:border-brand-blue/50 cursor-pointer"
                  >
                    {t('ha.triggers.keepalivedBtn', 'Keepalived Snippet')}
                  </button>
                )}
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

      {/* Node HA Weight & Identity (saved with global Settings Save Changes) */}
      <div className="pt-3 border-t border-[var(--glass-border)] grid grid-cols-1 md:grid-cols-2 gap-3 items-end">
        <div>
          <label className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block mb-1">
            {t('ha.node.weightLabel', 'Local Node HA Weight')}
          </label>
          <input
            type="number"
            min={1}
            max={10000}
            value={haWeight}
            onChange={(e) => onHaWeightChange(parseInt(e.target.value, 10) || 100)}
            className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs font-mono text-[var(--text-primary)]"
          />
        </div>

        {statusData?.ha_node_id && (
          <div className="pb-1">
            <span className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block mb-1">
              {t('ha.node.uuidLabel', 'HA Node UUID')}
            </span>
            <span className="text-[11px] font-mono text-[var(--text-primary)] block truncate bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5">
              {statusData.ha_node_id}
            </span>
          </div>
        )}
      </div>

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
                  onChange={(e) => {
                    const val = e.target.value;
                    setForm({
                      ...form,
                      trigger_type:
                        val === 'external_signal'
                          ? 'external_signal'
                          : val === 'cluster_election'
                          ? 'cluster_election'
                          : 'ip_presence',
                    });
                  }}
                  className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs text-[var(--text-primary)]"
                >
                  <option value="ip_presence">ip_presence</option>
                  <option value="external_signal">external_signal</option>
                  <option value="cluster_election">cluster_election</option>
                </select>
              </div>
              {form.trigger_type === 'cluster_election' && (
                <>
                  <div>
                    <label className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block mb-1">
                      {t('ha.election.heartbeatLabel', 'Heartbeat (s)')}
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={10}
                      value={form.election_heartbeat_interval_seconds}
                      onChange={(e) =>
                        setForm({
                          ...form,
                          election_heartbeat_interval_seconds: parseInt(e.target.value, 10) || 2,
                        })
                      }
                      className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs font-mono text-[var(--text-primary)]"
                    />
                  </div>
                  <div>
                    <label className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block mb-1">
                      {t('ha.election.leaseTtlLabel', 'Lease TTL (s)')}
                    </label>
                    <input
                      type="number"
                      min={6}
                      max={60}
                      value={form.election_lease_ttl_seconds}
                      onChange={(e) =>
                        setForm({
                          ...form,
                          election_lease_ttl_seconds: parseInt(e.target.value, 10) || 10,
                        })
                      }
                      className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs font-mono text-[var(--text-primary)]"
                    />
                  </div>
                </>
              )}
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

            {form.trigger_type === 'cluster_election' && (
              <div className="p-3 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)] space-y-2">
                <label className="inline-flex items-center gap-2 text-xs text-[var(--text-primary)] cursor-pointer">
                  <input
                    type="checkbox"
                    checked={form.election_preempt}
                    onChange={(e) => setForm({ ...form, election_preempt: e.target.checked })}
                    className="w-4 h-4 rounded accent-brand-orange cursor-pointer"
                  />
                  <span>
                    {t(
                      'ha.election.preemptLabel',
                      'Preempt (automatically step down when higher-weight node returns)'
                    )}
                  </span>
                </label>

                {eligiblePeers.length > 0 && (
                  <div className="space-y-1 pt-1">
                    <span className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block">
                      {t(
                        'ha.election.votersFilterLabel',
                        'Voter Peers (leave all unchecked to include all HA & voter_only peers)'
                      )}
                    </span>
                    <div className="flex flex-wrap gap-2">
                      {eligiblePeers.map((ep) => {
                        const checked = form.election_peer_ids.includes(ep.id);
                        return (
                          <label
                            key={ep.id}
                            className="inline-flex items-center gap-1.5 px-2 py-1 rounded-lg bg-[var(--bg-card)] border border-[var(--glass-border)] text-[11px] text-[var(--text-primary)] cursor-pointer"
                          >
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={(e) => {
                                const next = e.target.checked
                                  ? [...form.election_peer_ids, ep.id]
                                  : form.election_peer_ids.filter((id) => id !== ep.id);
                                setForm({ ...form, election_peer_ids: next });
                              }}
                              className="w-3.5 h-3.5 rounded accent-brand-lime cursor-pointer"
                            />
                            <span>{ep.name}</span>
                            {String(ep.node_role || 'member').toLowerCase() === 'voter_only' && (
                              <span className="px-1 py-0.5 rounded bg-brand-blue/15 text-brand-blue text-[9px] font-bold uppercase">
                                {t('ha.peers.voterOnlyBadge', 'VOTER ONLY')}
                              </span>
                            )}
                          </label>
                        );
                      })}
                    </div>
                  </div>
                )}

                {(() => {
                  const selectedCount =
                    form.election_peer_ids.length > 0 ? form.election_peer_ids.length : eligiblePeers.length;
                  const totalVoters = 1 + selectedCount;
                  if (totalVoters >= 2 && totalVoters % 2 === 0) {
                    return (
                      <div className="p-2 rounded-lg bg-amber-500/10 border border-amber-500/30 text-[11px] text-amber-400">
                        ⚠️{' '}
                        {t(
                          'ha.election.evenQuorumHint',
                          'Even voter count provides zero fault tolerance; add a 3rd member or ffmpeg-gui-quorator witness.'
                        )}
                      </div>
                    );
                  }
                  return null;
                })()}
              </div>
            )}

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
