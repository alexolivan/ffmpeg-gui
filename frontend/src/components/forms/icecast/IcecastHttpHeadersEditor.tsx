import React, { useState, useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { PlusIcon, TrashIcon } from '../../Icons';

export interface IcecastHttpHeader {
  name: string;
  value: string;
}

interface IcecastHttpHeadersEditorProps {
  headers: IcecastHttpHeader[];
  onChangeHeaders: (next: IcecastHttpHeader[]) => void;
  fileserve: boolean;
  onChangeFileserve: (val: boolean) => void;
  ypDirectoryEnabled: boolean;
  onChangeYpDirectoryEnabled: (val: boolean) => void;
  rootAlias: string;
  onChangeRootAlias: (val: string) => void;
  defaultOpen?: boolean;
}

const BROADCAST_CORS_PRESET: IcecastHttpHeader[] = [
  { name: 'Access-Control-Allow-Origin', value: '*' },
  {
    name: 'Access-Control-Allow-Headers',
    value: 'Origin, Accept, X-Requested-With, Content-Type, If-Modified-Since',
  },
  { name: 'Access-Control-Allow-Methods', value: 'GET, OPTIONS, HEAD' },
  { name: 'X-Robots-Tag', value: 'index, noarchive' },
];

export const IcecastHttpHeadersEditor: React.FC<IcecastHttpHeadersEditorProps> = ({
  headers,
  onChangeHeaders,
  fileserve,
  onChangeFileserve,
  ypDirectoryEnabled,
  onChangeYpDirectoryEnabled,
  rootAlias,
  onChangeRootAlias,
  defaultOpen = false,
}) => {
  const { t } = useTranslation();
  const [expanded, setExpanded] = useState<boolean>(
    defaultOpen || headers.length > 0 || Boolean(rootAlias) || ypDirectoryEnabled
  );

  useEffect(() => {
    if (defaultOpen || headers.length > 0 || Boolean(rootAlias) || ypDirectoryEnabled) {
      setExpanded(true);
    }
  }, [defaultOpen, headers.length, rootAlias, ypDirectoryEnabled]);

  const handleAddHeader = () => {
    onChangeHeaders([...headers, { name: '', value: '' }]);
  };

  const handleUpdateHeader = (idx: number, patch: Partial<IcecastHttpHeader>) => {
    onChangeHeaders(headers.map((h, i) => (i === idx ? { ...h, ...patch } : h)));
  };

  const handleRemoveHeader = (idx: number) => {
    onChangeHeaders(headers.filter((_, i) => i !== idx));
  };

  const handleApplyCorsPreset = () => {
    const existingNames = new Set(headers.map((h) => h.name.trim().toLowerCase()));
    const merged = [...headers];
    for (const preset of BROADCAST_CORS_PRESET) {
      if (!existingNames.has(preset.name.toLowerCase())) {
        merged.push({ ...preset });
      }
    }
    onChangeHeaders(merged);
  };

  return (
    <div className="pt-2 border-t border-[var(--glass-border)] space-y-2">
      <button
        type="button"
        onClick={() => setExpanded((prev) => !prev)}
        className="w-full flex items-center justify-between text-left text-[11px] font-semibold uppercase tracking-wider text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
      >
        <span>
          {expanded ? '▾' : '▸'}{' '}
          {t('services.icecast.advancedHttpSection', 'HTTP Headers (CORS), Web Root Alias & YP Directory')}
          {headers.length > 0 ? ` (${headers.length})` : ''}
        </span>
      </button>

      {expanded && (
        <div className="space-y-3 pt-1">
          {/* Headers List */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <span className="text-[10px] uppercase font-semibold text-[var(--text-secondary)]">
                {t('services.icecast.httpHeadersLabel', 'Global <http-headers>')}
              </span>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={handleApplyCorsPreset}
                  className="px-2 py-0.5 rounded bg-cyan-500/10 border border-cyan-500/30 text-cyan-400 text-[10px] font-bold uppercase cursor-pointer hover:bg-cyan-500/20"
                >
                  {t('services.icecast.applyCorsPreset', '+ Broadcast CORS Preset')}
                </button>
                <button
                  type="button"
                  onClick={handleAddHeader}
                  className="flex items-center gap-1 px-2 py-0.5 rounded bg-brand-lime/10 border border-brand-lime/30 text-brand-lime text-[10px] font-bold uppercase cursor-pointer hover:bg-brand-lime/20"
                >
                  <PlusIcon size={11} />
                  <span>{t('services.icecast.addHeader', 'Add Header')}</span>
                </button>
              </div>
            </div>

            {headers.length === 0 ? (
              <div className="text-[10.5px] text-[var(--text-secondary)] py-2 px-2.5 border border-dashed border-[var(--glass-border)] rounded-lg">
                {t('services.icecast.noHttpHeaders', 'No custom HTTP headers defined.')}
              </div>
            ) : (
              <div className="space-y-1.5">
                {headers.map((hdr, idx) => (
                  <div key={idx} className="grid grid-cols-12 gap-1.5 items-center">
                    <input
                      type="text"
                      value={hdr.name}
                      onChange={(e) => handleUpdateHeader(idx, { name: e.target.value })}
                      placeholder="Access-Control-Allow-Origin"
                      className="col-span-5 bg-[var(--input-bg)] border border-[var(--glass-border)] rounded px-2 py-1 text-[11px] font-mono text-[var(--text-primary)] focus:outline-none focus:border-brand-lime"
                    />
                    <input
                      type="text"
                      value={hdr.value}
                      onChange={(e) => handleUpdateHeader(idx, { value: e.target.value })}
                      placeholder="*"
                      className="col-span-6 bg-[var(--input-bg)] border border-[var(--glass-border)] rounded px-2 py-1 text-[11px] font-mono text-[var(--text-primary)] focus:outline-none focus:border-brand-lime"
                    />
                    <button
                      type="button"
                      onClick={() => handleRemoveHeader(idx)}
                      className="col-span-1 flex justify-end text-[var(--text-secondary)] hover:text-red-400 p-1 cursor-pointer"
                      title={t('common.delete', 'Delete')}
                    >
                      <TrashIcon size={12} />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Fileserve, Root Alias, YP Directory */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
            <div>
              <label className="block text-[10px] uppercase font-semibold text-[var(--text-secondary)] mb-1">
                {t('services.icecast.rootAliasLabel', 'Web Root Alias (source="/")')}
              </label>
              <input
                type="text"
                value={rootAlias}
                onChange={(e) => onChangeRootAlias(e.target.value)}
                placeholder="/index.html"
                className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2.5 py-1 text-xs font-mono text-[var(--text-primary)] focus:outline-none focus:border-brand-lime"
              />
            </div>

            <div className="flex flex-col justify-center gap-2 pt-1">
              <label className="flex items-center gap-2 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={fileserve}
                  onChange={(e) => onChangeFileserve(e.target.checked)}
                  className="accent-brand-lime w-3.5 h-3.5"
                />
                <span className="text-[11px] text-[var(--text-primary)]">
                  {t('services.icecast.fileserveLabel', 'Enable static file serving (<fileserve>)')}
                </span>
              </label>

              <label className="flex items-center gap-2 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={ypDirectoryEnabled}
                  onChange={(e) => onChangeYpDirectoryEnabled(e.target.checked)}
                  className="accent-amber-400 w-3.5 h-3.5"
                />
                <span className="text-[11px] text-[var(--text-primary)]">
                  {t('services.icecast.ypDirectoryLabel', 'Enable public Xiph YP <directory>')}
                </span>
              </label>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
