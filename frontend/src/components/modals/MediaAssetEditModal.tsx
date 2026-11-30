import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { toErrorMessage, type MediaAssetItem, type MediaFolderItem } from '../../utils/mediaHelpers';

interface MediaAssetEditModalProps {
  asset: MediaAssetItem;
  writableFolders: MediaFolderItem[];
  onClose: () => void;
  onSubmit: (data: { filename?: string; folder_id?: number; notes?: string }) => Promise<void>;
}

export const MediaAssetEditModal: React.FC<MediaAssetEditModalProps> = ({
  asset,
  writableFolders,
  onClose,
  onSubmit,
}) => {
  const { t } = useTranslation();
  const [filename, setFilename] = useState<string>(asset.filename);
  const [folderId, setFolderId] = useState<number>(asset.folder_id);
  const [notes, setNotes] = useState<string>(asset.notes || '');
  const [isSaving, setIsSaving] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const isLocked = asset.status === 'recording' || asset.status === 'ingesting' || asset.used_by.some((r) => r.is_running);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!filename.trim()) {
      setError(t('media.filenameRequired', 'Filename is required.'));
      return;
    }
    setIsSaving(true);
    setError(null);
    try {
      const payload: { filename?: string; folder_id?: number; notes?: string } = { notes };
      if (!isLocked) {
        if (filename.trim() !== asset.filename) payload.filename = filename.trim();
        if (folderId !== asset.folder_id) payload.folder_id = folderId;
      }
      await onSubmit(payload);
    } catch (err: unknown) {
      setError(toErrorMessage(err, 'Failed to update media asset'));
      setIsSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 bg-black/80 backdrop-blur-md flex items-center justify-center p-4 z-50 animate-in fade-in duration-200">
      <form
        onSubmit={handleSubmit}
        className="glass-card w-full max-w-md p-6 border border-[var(--glass-border)] relative space-y-4 shadow-2xl"
      >
        <button
          type="button"
          onClick={onClose}
          className="absolute top-5 right-5 w-8 h-8 rounded-full bg-[var(--input-bg)] hover:bg-[var(--glass-border)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] flex items-center justify-center cursor-pointer"
        >
          ✕
        </button>

        <h3 className="text-lg font-black text-[var(--text-primary)]">
          {t('media.editAssetTitle', 'Edit / Move Media File')}
        </h3>

        {error && (
          <div className="p-2.5 rounded-xl bg-red-500/10 border border-red-500/30 text-red-400 text-xs font-semibold">
            ⚠ {error}
          </div>
        )}

        {isLocked && (
          <div className="p-2.5 rounded-xl bg-brand-orange/10 border border-brand-orange/30 text-brand-orange text-xs">
            {t('media.lockedMoveHint', 'Rename/move is disabled while this file is recording, ingesting, or used by a running service.')}
          </div>
        )}

        <div className="space-y-1">
          <label className="text-[11px] font-bold uppercase text-[var(--text-secondary)] tracking-wider block">
            {t('media.filenameLabel', 'Filename')} *
          </label>
          <input
            type="text"
            required
            disabled={isLocked}
            value={filename}
            onChange={(e) => setFilename(e.target.value)}
            className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-2 text-xs font-mono text-[var(--text-primary)] focus:border-brand-lime outline-none disabled:opacity-50"
          />
        </div>

        <div className="space-y-1">
          <label className="text-[11px] font-bold uppercase text-[var(--text-secondary)] tracking-wider block">
            {t('media.destinationFolderLabel', 'Folder')}
          </label>
          <select
            disabled={isLocked}
            value={folderId}
            onChange={(e) => setFolderId(Number(e.target.value))}
            className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-2 text-xs text-[var(--text-primary)] focus:border-brand-lime outline-none disabled:opacity-50"
          >
            {writableFolders.map((f) => (
              <option key={f.id} value={f.id}>
                {f.relative_dir || f.name}
              </option>
            ))}
          </select>
        </div>

        <div className="space-y-1">
          <label className="text-[11px] font-bold uppercase text-[var(--text-secondary)] tracking-wider block">
            {t('media.notesLabel', 'Notes')}
          </label>
          <textarea
            rows={2}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder={t('media.notesPlaceholder', 'Optional editorial notes or tags...')}
            className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-2 text-xs text-[var(--text-primary)] focus:border-brand-lime outline-none"
          />
        </div>

        <div className="flex items-center justify-end gap-3 pt-2 border-t border-[var(--glass-border)]">
          <button
            type="button"
            onClick={onClose}
            className="px-4 py-2 rounded-lg text-xs font-bold bg-[var(--input-bg)] border border-[var(--glass-border)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
          >
            {t('common.cancel', 'Cancel')}
          </button>
          <button
            type="submit"
            disabled={isSaving}
            className="px-5 py-2 rounded-lg text-xs font-black bg-brand-lime text-black hover:opacity-90 disabled:opacity-40 cursor-pointer"
          >
            {isSaving ? t('common.saving', 'Saving...') : t('common.saveChanges', 'Save')}
          </button>
        </div>
      </form>
    </div>
  );
};
