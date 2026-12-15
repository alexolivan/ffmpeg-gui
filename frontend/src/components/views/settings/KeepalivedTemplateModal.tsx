import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ClipboardIcon, CheckIcon } from '../../Icons';
import { copyToClipboard } from '../../../utils/clipboard';

interface KeepalivedTemplateModalProps {
  API: string;
  triggerKey: string;
  defaultWeight?: number;
  onClose: () => void;
}

export const KeepalivedTemplateModal: React.FC<KeepalivedTemplateModalProps> = ({
  API,
  triggerKey,
  defaultWeight = 100,
  onClose,
}) => {
  const { t } = useTranslation();
  const [vrid, setVrid] = useState<number>(51);
  const [roleState, setRoleState] = useState<'BACKUP' | 'MASTER'>('BACKUP');
  const [priority, setPriority] = useState<number>(Math.min(254, Math.max(1, defaultWeight)));
  const [template, setTemplate] = useState<string>('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const fetchTemplate = async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams({
        virtual_router_id: String(Math.min(255, Math.max(1, vrid || 51))),
        priority: String(Math.min(254, Math.max(1, priority || 100))),
        state: roleState,
      });
      const res = await fetch(`${API}/api/ha/triggers/${encodeURIComponent(triggerKey)}/keepalived-template?${qs}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setTemplate(data.template || '');
    } catch (err: any) {
      setError(err?.message || 'Failed to generate keepalived.conf template');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchTemplate();
  }, [triggerKey, vrid, roleState, priority]);

  const handleCopy = async () => {
    if (!template) return;
    const ok = await copyToClipboard(template);
    if (ok) {
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="glass-card w-full max-w-2xl !rounded-2xl border border-[var(--glass-border)] p-5 space-y-4">
        <div className="flex items-center justify-between border-b border-[var(--glass-border)] pb-3">
          <div>
            <h3 className="text-sm font-bold text-[var(--text-primary)]">
              {t('ha.keepalived.title', 'Keepalived Configuration Snippet')} — <span className="font-mono text-brand-lime">{triggerKey}</span>
            </h3>
            <p className="text-[11px] text-[var(--text-secondary)]">
              {t('ha.keepalived.subtitle', 'Read-only VRRP reference aligned with this HA trigger. Deploy in /etc/keepalived/keepalived.conf.')}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="px-2.5 py-1 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)] text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
          >
            ✕
          </button>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <div>
            <label className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block mb-1">
              {t('ha.keepalived.vrid', 'Virtual Router ID (1-255)')}
            </label>
            <input
              type="number"
              min={1}
              max={255}
              value={vrid}
              onChange={(e) => setVrid(parseInt(e.target.value, 10) || 51)}
              className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs font-mono text-[var(--text-primary)]"
            />
          </div>
          <div>
            <label className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block mb-1">
              {t('ha.keepalived.initialState', 'VRRP State')}
            </label>
            <select
              value={roleState}
              onChange={(e) => setRoleState(e.target.value === 'MASTER' ? 'MASTER' : 'BACKUP')}
              className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs text-[var(--text-primary)]"
            >
              <option value="BACKUP">BACKUP</option>
              <option value="MASTER">MASTER</option>
            </select>
          </div>
          <div>
            <label className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block mb-1">
              {t('ha.keepalived.priority', 'Priority (1-254)')}
            </label>
            <input
              type="number"
              min={1}
              max={254}
              value={priority}
              onChange={(e) => setPriority(parseInt(e.target.value, 10) || 100)}
              className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1.5 text-xs font-mono text-[var(--text-primary)]"
            />
          </div>
        </div>

        {error ? (
          <div className="p-3 rounded-xl bg-red-500/10 border border-red-500/30 text-xs text-red-400">{error}</div>
        ) : (
          <pre className="w-full max-h-80 overflow-auto bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-xl p-3 text-[11px] font-mono text-[var(--text-primary)] leading-relaxed">
            {loading ? t('common.loading', 'Loading...') : template}
          </pre>
        )}

        <div className="flex items-center justify-end gap-2 pt-1">
          <button
            type="button"
            onClick={handleCopy}
            disabled={!template}
            className="px-3 py-1.5 rounded-lg bg-brand-lime/15 border border-brand-lime/35 text-brand-lime text-xs font-bold flex items-center gap-1.5 hover:bg-brand-lime/25 disabled:opacity-40 cursor-pointer"
          >
            {copied ? <CheckIcon size={14} /> : <ClipboardIcon size={14} />}
            <span>{copied ? t('common.copied', 'Copied') : t('ha.keepalived.copyBtn', 'Copy Snippet')}</span>
          </button>
          <button
            type="button"
            onClick={onClose}
            className="px-3 py-1.5 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)] text-xs font-bold text-[var(--text-primary)] cursor-pointer"
          >
            {t('common.close', 'Close')}
          </button>
        </div>
      </div>
    </div>
  );
};
