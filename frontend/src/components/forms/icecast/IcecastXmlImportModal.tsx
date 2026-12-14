import React, { useState, useRef } from 'react';
import { useTranslation } from 'react-i18next';

export interface ParsedIcecastXmlResult {
  icecast_config: Record<string, any>;
  suggested_name?: string;
  summary?: {
    sockets?: number;
    mounts?: number;
    relays?: number;
    headers?: number;
    is_multisocket?: boolean;
  };
  warnings?: string[];
}

interface IcecastXmlImportModalProps {
  open: boolean;
  onClose: () => void;
  onImported: (result: ParsedIcecastXmlResult) => void;
  API?: string;
}

export const IcecastXmlImportModal: React.FC<IcecastXmlImportModalProps> = ({
  open,
  onClose,
  onImported,
  API = '',
}) => {
  const { t } = useTranslation();
  const [xmlContent, setXmlContent] = useState('');
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  if (!open) return null;

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setErrorMsg(null);
    try {
      const text = await file.text();
      setXmlContent(text);
    } catch {
      setErrorMsg(t('services.icecast.xmlImportReadError', 'Could not read the selected XML file.'));
    }
    e.target.value = '';
  };

  const handleParse = async () => {
    if (!xmlContent.trim()) return;
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await fetch(`${API}/api/icecast/parse-xml`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ xml_content: xmlContent }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(
          typeof data?.detail === 'string'
            ? data.detail
            : t('services.icecast.xmlImportFailed', 'Failed to parse Icecast XML configuration.')
        );
      }
      onImported(data as ParsedIcecastXmlResult);
      setXmlContent('');
      onClose();
    } catch (err: any) {
      setErrorMsg(err?.message || t('services.icecast.xmlImportFailed', 'Failed to parse Icecast XML configuration.'));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/70 backdrop-blur-sm">
      <div className="bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-xl w-full max-w-2xl max-h-[90vh] flex flex-col overflow-hidden shadow-2xl">
        <div className="px-4 py-3 border-b border-[var(--glass-border)] flex items-center justify-between">
          <div>
            <h4 className="text-xs font-bold uppercase tracking-wider text-brand-lime">
              {t('services.icecast.xmlImportModalTitle', 'Import Existing icecast.xml')}
            </h4>
            <p className="text-[11px] text-[var(--text-secondary)] mt-0.5">
              {t(
                'services.icecast.xmlImportModalDesc',
                'Upload or paste an existing icecast.xml file to populate sockets, mounts, relays, and headers into this form.'
              )}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="text-xs px-2 py-1 rounded border border-[var(--glass-border)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
          >
            ✕
          </button>
        </div>

        <div className="p-4 space-y-3 flex-1 min-h-0 overflow-y-auto custom-scrollbar">
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <input
              ref={fileInputRef}
              type="file"
              accept=".xml,text/xml,application/xml"
              onChange={handleFileChange}
              className="hidden"
            />
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              className="px-3 py-1.5 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)] text-xs font-semibold text-[var(--text-primary)] hover:border-brand-lime transition-colors cursor-pointer"
            >
              {t('services.icecast.xmlSelectFile', 'Load .xml File...')}
            </button>
            <span className="text-[10px] text-[var(--text-secondary)]">
              {t('services.icecast.xmlPasteHint', 'Or paste XML directly below (UTF-8 supported)')}
            </span>
          </div>

          <textarea
            value={xmlContent}
            onChange={(e) => setXmlContent(e.target.value)}
            rows={12}
            spellCheck={false}
            placeholder="<icecast>...</icecast>"
            className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg p-2.5 text-[11px] font-mono text-[var(--text-primary)] focus:outline-none focus:border-brand-lime"
          />

          {errorMsg && (
            <div className="p-2.5 rounded-lg bg-red-500/10 border border-red-500/30 text-red-400 text-xs">
              {errorMsg}
            </div>
          )}
        </div>

        <div className="px-4 py-3 border-t border-[var(--glass-border)] flex items-center justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            className="px-3 py-1.5 rounded-lg border border-[var(--glass-border)] text-xs font-bold uppercase text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
          >
            {t('common.cancel', 'Cancel')}
          </button>
          <button
            type="button"
            disabled={loading || !xmlContent.trim()}
            onClick={handleParse}
            className="px-4 py-1.5 rounded-lg bg-brand-lime text-black text-xs font-bold uppercase tracking-wider disabled:opacity-50 cursor-pointer"
          >
            {loading
              ? t('services.icecast.xmlParsing', 'Parsing XML...')
              : t('services.icecast.xmlApply', 'Import into Form')}
          </button>
        </div>
      </div>
    </div>
  );
};
