import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { RefreshIcon, ShieldIcon, TrashIcon } from '../Icons';
import { formatApiErrorDetail } from '../../utils/haHelpers';

interface HaDeleteServiceModalProps {
  API: string;
  service: {
    id: number;
    name: string;
    ha_uuid?: string | null;
    ha_revision?: number | null;
    status?: string;
  };
  onClose: () => void;
  onCompleted: (deletedServiceId?: number) => void;
}

export const HaDeleteServiceModal: React.FC<HaDeleteServiceModalProps> = ({
  API,
  service,
  onClose,
  onCompleted,
}) => {
  const { t } = useTranslation();
  const [selectedAction, setSelectedAction] = useState<'detach' | 'cluster'>('detach');
  const [alsoDeleteLocal, setAlsoDeleteLocal] = useState<boolean>(false);
  const [confirmClusterChecked, setConfirmClusterChecked] = useState<boolean>(false);
  const [busy, setBusy] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const handleConfirm = async () => {
    setBusy(true);
    setError(null);
    try {
      if (selectedAction === 'detach') {
        const detachRes = await fetch(`${API}/processes/${service.id}`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ha_enabled: false, ha_trigger_key: null }),
        });
        if (!detachRes.ok) {
          const errBody = await detachRes.json().catch(() => ({}));
          setError(formatApiErrorDetail(errBody?.detail, t('ha.deleteModal.detachError', 'Failed to detach service from HA')));
          setBusy(false);
          return;
        }
        if (alsoDeleteLocal) {
          const delRes = await fetch(`${API}/processes/${service.id}`, { method: 'DELETE' });
          if (!delRes.ok) {
            const errBody = await delRes.json().catch(() => ({}));
            setError(formatApiErrorDetail(errBody?.detail, t('ha.deleteModal.localDeleteError', 'Detached from HA, but failed to delete local copy')));
            setBusy(false);
            return;
          }
          onCompleted(service.id);
        } else {
          onCompleted();
        }
        return;
      }

      const clusterRes = await fetch(`${API}/processes/${service.id}?ha_cluster_delete=true`, {
        method: 'DELETE',
      });
      if (!clusterRes.ok) {
        const errBody = await clusterRes.json().catch(() => ({}));
        setError(formatApiErrorDetail(errBody?.detail, t('ha.deleteModal.clusterDeleteError', 'Failed to delete service across HA cluster')));
        setBusy(false);
        return;
      }
      onCompleted(service.id);
    } catch (err: any) {
      setError(err?.message || t('common.networkError', 'Network error'));
    } finally {
      setBusy(false);
    }
  };

  const canSubmit =
    !busy && (selectedAction === 'detach' || (selectedAction === 'cluster' && confirmClusterChecked));

  return (
    <div className="fixed inset-0 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4 z-50">
      <div className="glass-card w-full max-w-lg p-5 border border-[var(--glass-border)] bg-[var(--bg-card)] shadow-2xl rounded-2xl">
        <div className="flex items-start justify-between gap-3 mb-3">
          <div className="flex items-center gap-2.5">
            <div className="p-2 rounded-xl bg-red-500/15 text-red-400 border border-red-500/30">
              <ShieldIcon size={18} />
            </div>
            <div>
              <h3 className="text-sm font-bold uppercase tracking-wider text-[var(--text-primary)]">
                {t('ha.deleteModal.title', 'Delete HA Service: {{name}}', { name: service.name })}
              </h3>
              <p className="text-[11px] text-[var(--text-secondary)] font-mono">
                {t('ha.deleteModal.subtitle', 'Replicated HA service (rev v{{rev}}) — choose deletion scope', {
                  rev: service.ha_revision || 1,
                })}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="text-xs px-2 py-1 rounded-lg border border-[var(--glass-border)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
          >
            ✕
          </button>
        </div>

        <div className="space-y-3 mb-4">
          {/* Option 1: Detach Local HA */}
          <label
            className={`block p-3.5 rounded-xl border transition-all cursor-pointer ${
              selectedAction === 'detach'
                ? 'border-amber-500/50 bg-amber-500/10'
                : 'border-[var(--glass-border)] bg-[var(--input-bg)] hover:border-amber-500/30'
            }`}
          >
            <div className="flex items-start gap-2.5">
              <input
                type="radio"
                name="ha_delete_scope"
                checked={selectedAction === 'detach'}
                onChange={() => setSelectedAction('detach')}
                className="mt-1 accent-amber-500"
              />
              <div className="flex-1 text-xs">
                <div className="font-bold text-[var(--text-primary)]">
                  {t('ha.deleteModal.detachOptionTitle', 'Option 1: Detach Local HA (Safe / Node-Only)')}
                </div>
                <p className="text-[11px] text-[var(--text-secondary)] mt-1 leading-relaxed">
                  {t(
                    'ha.deleteModal.detachOptionDesc',
                    'Converts this service into a standalone local service on this node without touching peer nodes. Other cluster nodes keep their HA copy running normally.'
                  )}
                </p>
                {selectedAction === 'detach' && (
                  <label className="mt-2.5 flex items-center gap-2 text-[11px] text-[var(--text-primary)] cursor-pointer">
                    <input
                      type="checkbox"
                      checked={alsoDeleteLocal}
                      onChange={(e) => setAlsoDeleteLocal(e.target.checked)}
                      className="accent-amber-500"
                    />
                    <span>
                      {t(
                        'ha.deleteModal.alsoDeleteLocal',
                        'Also permanently delete the detached local service from this node afterwards'
                      )}
                    </span>
                  </label>
                )}
              </div>
            </div>
          </label>

          {/* Option 2: Delete from Entire HA Cluster */}
          <label
            className={`block p-3.5 rounded-xl border transition-all cursor-pointer ${
              selectedAction === 'cluster'
                ? 'border-red-500/55 bg-red-500/10'
                : 'border-[var(--glass-border)] bg-[var(--input-bg)] hover:border-red-500/30'
            }`}
          >
            <div className="flex items-start gap-2.5">
              <input
                type="radio"
                name="ha_delete_scope"
                checked={selectedAction === 'cluster'}
                onChange={() => setSelectedAction('cluster')}
                className="mt-1 accent-red-500"
              />
              <div className="flex-1 text-xs">
                <div className="font-bold text-red-400">
                  {t('ha.deleteModal.clusterOptionTitle', 'Option 2: Delete from Entire HA Cluster')}
                </div>
                <p className="text-[11px] text-[var(--text-secondary)] mt-1 leading-relaxed">
                  {t(
                    'ha.deleteModal.clusterOptionDesc',
                    'Stops and deletes this service across all online cluster peers and writes a tombstone so offline peers automatically remove their copy on reconnect.'
                  )}
                </p>
                {selectedAction === 'cluster' && (
                  <label className="mt-2.5 flex items-center gap-2 text-[11px] text-red-300 font-semibold cursor-pointer">
                    <input
                      type="checkbox"
                      checked={confirmClusterChecked}
                      onChange={(e) => setConfirmClusterChecked(e.target.checked)}
                      className="accent-red-500"
                    />
                    <span>
                      {t(
                        'ha.deleteModal.clusterConfirmCheck',
                        'I understand this will stop and permanently delete "{{name}}" across all cluster peers.',
                        { name: service.name }
                      )}
                    </span>
                  </label>
                )}
              </div>
            </div>
          </label>
        </div>

        {error && (
          <div className="mb-3 px-3 py-2 rounded-lg border border-red-500/40 bg-red-500/10 text-red-400 text-xs">
            {error}
          </div>
        )}

        <div className="flex items-center justify-end gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={onClose}
            className="px-3.5 py-2 rounded-xl border border-[var(--glass-border)] text-xs font-semibold text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
          >
            {t('common.cancel', 'Cancel')}
          </button>
          <button
            type="button"
            disabled={!canSubmit}
            onClick={handleConfirm}
            className={`px-4 py-2 rounded-xl text-xs font-bold uppercase tracking-wider flex items-center gap-1.5 cursor-pointer disabled:opacity-40 transition-all ${
              selectedAction === 'cluster'
                ? 'bg-red-500/20 text-red-400 border border-red-500/45 hover:bg-red-500/30'
                : 'bg-amber-500/20 text-amber-400 border border-amber-500/45 hover:bg-amber-500/30'
            }`}
          >
            {busy ? <RefreshIcon size={14} className="animate-spin" /> : <TrashIcon size={14} />}
            <span>
              {selectedAction === 'cluster'
                ? t('ha.deleteModal.submitClusterDelete', 'Delete from Cluster')
                : alsoDeleteLocal
                  ? t('ha.deleteModal.submitDetachAndDelete', 'Detach & Delete Locally')
                  : t('ha.deleteModal.submitDetachOnly', 'Detach Local HA')}
            </span>
          </button>
        </div>
      </div>
    </div>
  );
};
