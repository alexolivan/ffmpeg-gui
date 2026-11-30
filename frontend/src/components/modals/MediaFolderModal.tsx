import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { toErrorMessage, type MediaFolderItem } from '../../utils/mediaHelpers';

interface MediaFolderModalProps {
  mode: 'create' | 'edit';
  parentFolder?: MediaFolderItem | null;
  folder?: MediaFolderItem | null;
  onClose: () => void;
  onSubmit: (data: { name?: string; visibility?: string }) => Promise<void>;
}

export const MediaFolderModal: React.FC<MediaFolderModalProps> = ({
  mode,
  parentFolder,
  folder,
  onClose,
  onSubmit,
}) => {
  const { t } = useTranslation();
  const isOwnerTree =
    mode === 'edit' ? Boolean(folder?.is_owner_folder) : Boolean(parentFolder?.is_owner_folder);
  const isSystemFolder = mode === 'edit' && Boolean(folder?.is_system);

  const [name, setName] = useState<string>(mode === 'edit' ? folder?.name || '' : '');
  const [visibility, setVisibility] = useState<string>(
    mode === 'edit'
      ? folder?.visibility || (isOwnerTree ? 'private' : 'shared_write')
      : isOwnerTree
        ? 'private'
        : 'shared_write'
  );
  const [isSaving, setIsSaving] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const visibilityOptions = isOwnerTree
    ? [
        { value: 'private', label: t('media.visOwnerPrivate', 'Private (Owner only)') },
        { value: 'shared_read', label: t('media.visSharedRead', 'Shared Read-Only (Visible to CloudHub)') },
      ]
    : [
        { value: 'shared_write', label: t('media.visSharedWrite', 'Shared Read/Write (CloudHub workspace)') },
        { value: 'shared_read', label: t('media.visSharedReadOnly', 'Shared Read-Only (Protected against edits)') },
        { value: 'private', label: t('media.visUserPrivate', 'Private (Creator & CloudHub Admin only)') },
      ];

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!isSystemFolder && !name.trim()) {
      setError(t('media.folderNameRequired', 'Folder name is required.'));
      return;
    }
    setIsSaving(true);
    setError(null);
    try {
      const payload: { name?: string; visibility?: string } = {};
      if (!isSystemFolder) payload.name = name.trim();
      if (mode === 'create' || folder?.permissions.can_set_visibility) {
        payload.visibility = visibility;
      }
      await onSubmit(payload);
    } catch (err: unknown) {
      setError(toErrorMessage(err, 'Failed to save folder'));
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

        <div>
          <h3 className="text-lg font-black text-[var(--text-primary)]">
            {mode === 'create'
              ? t('media.createFolderTitle', 'New Media Folder')
              : t('media.editFolderTitle', 'Edit Folder Settings')}
          </h3>
          {mode === 'create' && parentFolder && (
            <p className="text-xs font-mono text-[var(--text-secondary)] mt-0.5">
              {t('media.parentFolderLabel', 'Inside')}: {parentFolder.name}
            </p>
          )}
        </div>

        {error && (
          <div className="p-2.5 rounded-xl bg-red-500/10 border border-red-500/30 text-red-400 text-xs font-semibold">
            ⚠ {error}
          </div>
        )}

        {!isSystemFolder && (
          <div className="space-y-1">
            <label className="text-[11px] font-bold uppercase text-[var(--text-secondary)] tracking-wider block">
              {t('media.folderNameLabel', 'Folder Name')} *
            </label>
            <input
              type="text"
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={t('media.folderNamePlaceholder', 'e.g. promos')}
              className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-2 text-xs text-[var(--text-primary)] focus:border-brand-lime outline-none"
            />
          </div>
        )}

        {(mode === 'create' || folder?.permissions.can_set_visibility) && (
          <div className="space-y-1">
            <label className="text-[11px] font-bold uppercase text-[var(--text-secondary)] tracking-wider block">
              {t('media.visibilityLabel', 'Visibility & Access')}
            </label>
            <select
              value={visibility}
              onChange={(e) => setVisibility(e.target.value)}
              className="w-full bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-2 text-xs text-[var(--text-primary)] focus:border-brand-lime outline-none"
            >
              {visibilityOptions.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
        )}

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
