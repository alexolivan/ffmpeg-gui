import React from 'react';
import { useTranslation } from 'react-i18next';
import { PlusIcon, TrashIcon } from '../../Icons';

export interface ListenSocketConfig {
  bind_address: string;
  port: number;
  ssl: boolean;
}

interface IcecastListenSocketsEditorProps {
  sockets: ListenSocketConfig[];
  onChange: (next: ListenSocketConfig[]) => void;
}

const isSpecificIp = (bindAddr: string): boolean => {
  const clean = (bindAddr || '').trim();
  return Boolean(clean && !['0.0.0.0', '::', '127.0.0.1', 'localhost', '::1'].includes(clean));
};

export const IcecastListenSocketsEditor: React.FC<IcecastListenSocketsEditorProps> = ({
  sockets,
  onChange,
}) => {
  const { t } = useTranslation();

  const handleAdd = () => {
    const lastPort = sockets.length > 0 ? Number(sockets[sockets.length - 1].port) || 7000 : 7000;
    onChange([...sockets, { bind_address: '127.0.0.1', port: lastPort, ssl: false }]);
  };

  const handleUpdate = (idx: number, patch: Partial<ListenSocketConfig>) => {
    const next = sockets.map((s, i) => (i === idx ? { ...s, ...patch } : s));
    onChange(next);
  };

  const handleRemove = (idx: number) => {
    onChange(sockets.filter((_, i) => i !== idx));
  };

  const hasNonLoopbackIp = sockets.some((s) => isSpecificIp(s.bind_address));

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-secondary)]">
          {t('services.icecast.multiSocketListLabel', 'Configured Listen Sockets')}
        </span>
        <button
          type="button"
          onClick={handleAdd}
          className="flex items-center gap-1 px-2.5 py-1 bg-brand-lime/10 border border-brand-lime/30 text-brand-lime rounded-lg text-[10px] font-bold uppercase tracking-wider hover:bg-brand-lime/20 transition-colors cursor-pointer"
        >
          <PlusIcon size={12} />
          <span>{t('services.icecast.addListenSocket', 'Add Socket')}</span>
        </button>
      </div>

      {sockets.length === 0 ? (
        <div className="text-center py-3 text-[11px] text-[var(--text-secondary)] border border-dashed border-[var(--glass-border)] rounded-lg">
          {t('services.icecast.noMultiSockets', 'No listen sockets configured. Add at least one socket.')}
        </div>
      ) : (
        <div className="space-y-1.5">
          {sockets.map((sock, idx) => (
            <div
              key={idx}
              className="grid grid-cols-12 gap-2 items-center p-2 rounded-lg bg-[var(--bg-card)] border border-[var(--glass-border)]"
            >
              <div className="col-span-6 sm:col-span-6">
                <label className="block text-[9px] uppercase font-semibold text-[var(--text-secondary)] mb-0.5">
                  {t('services.icecast.socketBindAddress', 'Bind IP')}
                </label>
                <input
                  type="text"
                  value={sock.bind_address}
                  onChange={(e) => handleUpdate(idx, { bind_address: e.target.value })}
                  placeholder="0.0.0.0"
                  className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded px-2 py-1 text-xs font-mono text-[var(--text-primary)] focus:outline-none focus:border-brand-lime"
                />
              </div>

              <div className="col-span-3 sm:col-span-3">
                <label className="block text-[9px] uppercase font-semibold text-[var(--text-secondary)] mb-0.5">
                  {t('services.icecast.socketPort', 'Port')}
                </label>
                <input
                  type="number"
                  min={1}
                  max={65535}
                  value={sock.port || ''}
                  onChange={(e) => handleUpdate(idx, { port: Number(e.target.value) || 0 })}
                  placeholder="7000"
                  className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded px-2 py-1 text-xs font-mono text-[var(--text-primary)] focus:outline-none focus:border-brand-lime"
                />
              </div>

              <div className="col-span-2 sm:col-span-2 flex flex-col items-center justify-center">
                <label className="block text-[9px] uppercase font-semibold text-[var(--text-secondary)] mb-1">
                  TLS/SSL
                </label>
                <input
                  type="checkbox"
                  checked={Boolean(sock.ssl)}
                  onChange={(e) => handleUpdate(idx, { ssl: e.target.checked })}
                  className="accent-brand-lime w-3.5 h-3.5 cursor-pointer"
                />
              </div>

              <div className="col-span-1 flex justify-end pt-3">
                <button
                  type="button"
                  disabled={sockets.length <= 1}
                  onClick={() => handleRemove(idx)}
                  className="text-[var(--text-secondary)] hover:text-red-400 p-1 disabled:opacity-30 cursor-pointer disabled:cursor-not-allowed"
                  title={t('common.delete', 'Delete')}
                >
                  <TrashIcon size={13} />
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {hasNonLoopbackIp && (
        <div className="p-2 rounded-lg bg-cyan-500/10 border border-cyan-500/30 text-[11px] text-[var(--text-secondary)]">
          {t(
            'services.icecast.nonlocalBindHint',
            'Tip: For standby VIPs (e.g. VRRP/Floating IP), enable net.ipv4.ip_nonlocal_bind=1 on Linux so ffmpeg-gui preserves specific bind IPs on standby nodes.'
          )}
        </div>
      )}
    </div>
  );
};
