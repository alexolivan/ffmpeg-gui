import React, { useState, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import {
  formatBytes,
  toErrorMessage,
  uploadFileChunked,
  type MediaFolderItem,
} from '../../utils/mediaHelpers';

interface MediaUploadModalProps {
  API: string;
  storageId: number;
  folder: MediaFolderItem;
  onClose: () => void;
  onUploaded: () => void;
}

interface UploadQueueItem {
  id: string;
  file: File;
  progress: number;
  status: 'queued' | 'uploading' | 'done' | 'error' | 'aborted';
  error?: string;
}

export const MediaUploadModal: React.FC<MediaUploadModalProps> = ({
  API,
  storageId,
  folder,
  onClose,
  onUploaded,
}) => {
  const { t } = useTranslation();
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const [queue, setQueue] = useState<UploadQueueItem[]>([]);
  const [overwrite, setOverwrite] = useState<boolean>(false);
  const [isUploading, setIsUploading] = useState<boolean>(false);
  const [isDragging, setIsDragging] = useState<boolean>(false);

  const addFiles = (files: FileList | null) => {
    if (!files || files.length === 0) return;
    const next: UploadQueueItem[] = Array.from(files).map((file, idx) => ({
      id: `${Date.now()}-${idx}-${file.name}`,
      file,
      progress: 0,
      status: 'queued',
    }));
    setQueue((prev) => [...prev, ...next]);
  };

  const handleStartUpload = async () => {
    if (isUploading) return;
    const pending = queue.filter((q) => q.status === 'queued' || q.status === 'error');
    if (pending.length === 0) return;

    setIsUploading(true);
    let anySucceeded = false;

    for (const item of pending) {
      const controller = new AbortController();
      abortRef.current = controller;

      setQueue((prev) =>
        prev.map((q) => (q.id === item.id ? { ...q, status: 'uploading', error: undefined } : q))
      );

      try {
        await uploadFileChunked({
          API,
          storageId,
          folderId: folder.id,
          file: item.file,
          overwrite,
          signal: controller.signal,
          onProgress: (loaded, total) => {
            const pct = total > 0 ? Math.min(100, Math.round((loaded / total) * 100)) : 100;
            setQueue((prev) =>
              prev.map((q) => (q.id === item.id ? { ...q, progress: pct } : q))
            );
          },
        });
        anySucceeded = true;
        setQueue((prev) =>
          prev.map((q) => (q.id === item.id ? { ...q, status: 'done', progress: 100 } : q))
        );
      } catch (err: unknown) {
        const isAbort = err instanceof DOMException && err.name === 'AbortError';
        setQueue((prev) =>
          prev.map((q) =>
            q.id === item.id
              ? {
                  ...q,
                  status: isAbort ? 'aborted' : 'error',
                  error: isAbort ? t('media.uploadAborted', 'Aborted') : toErrorMessage(err, 'Upload error'),
                }
              : q
          )
        );
        if (isAbort) break;
      } finally {
        abortRef.current = null;
      }
    }

    setIsUploading(false);
    if (anySucceeded) {
      onUploaded();
    }
  };

  const handleAbort = () => {
    abortRef.current?.abort();
  };

  return (
    <div className="fixed inset-0 bg-black/80 backdrop-blur-md flex items-center justify-center p-4 z-50 animate-in fade-in duration-200">
      <div className="glass-card w-full max-w-xl p-6 border border-[var(--glass-border)] relative space-y-4 shadow-2xl">
        <button
          type="button"
          disabled={isUploading}
          onClick={onClose}
          className="absolute top-5 right-5 w-8 h-8 rounded-full bg-[var(--input-bg)] hover:bg-[var(--glass-border)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] flex items-center justify-center transition-colors disabled:opacity-40 cursor-pointer"
        >
          ✕
        </button>

        <div>
          <h3 className="text-lg font-black text-[var(--text-primary)]">
            {t('media.uploadTitle', 'Upload Media Files')}
          </h3>
          <p className="text-xs text-[var(--text-secondary)] font-mono mt-0.5">
            {t('media.targetFolderLabel', 'Target folder')}: {folder.name}{' '}
            {folder.relative_dir ? `(${folder.relative_dir})` : ''}
          </p>
        </div>

        {/* Dropzone */}
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setIsDragging(true);
          }}
          onDragLeave={() => setIsDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setIsDragging(false);
            if (!isUploading) addFiles(e.dataTransfer.files);
          }}
          onClick={() => !isUploading && fileInputRef.current?.click()}
          className={`p-6 border-2 border-dashed rounded-2xl text-center cursor-pointer transition-all ${
            isDragging
              ? 'border-brand-lime bg-brand-lime/10'
              : 'border-[var(--glass-border)] bg-[var(--input-bg)] hover:border-brand-lime/40'
          }`}
        >
          <input
            ref={fileInputRef}
            type="file"
            multiple
            className="hidden"
            onChange={(e) => {
              addFiles(e.target.files);
              e.target.value = '';
            }}
          />
          <div className="text-2xl mb-1">📤</div>
          <p className="text-xs font-bold text-[var(--text-primary)]">
            {t('media.dropFilesPrompt', 'Drag & drop files here or click to browse')}
          </p>
          <p className="text-[11px] text-[var(--text-secondary)] mt-1">
            {t('media.chunkedHint', 'Uses 2 MB chunked transfer with automatic ffprobe analysis (CloudHub compatible).')}
          </p>
        </div>

        {/* Queue list */}
        {queue.length > 0 && (
          <div className="space-y-2 max-h-56 overflow-y-auto pr-1">
            {queue.map((item) => (
              <div
                key={item.id}
                className="p-2.5 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)] space-y-1.5 text-xs"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-[var(--text-primary)] truncate">
                    {item.file.name}
                  </span>
                  <div className="flex items-center gap-2 shrink-0">
                    <span className="font-mono text-[11px] text-[var(--text-secondary)]">
                      {formatBytes(item.file.size)}
                    </span>
                    <span
                      className={`text-[10px] font-bold uppercase px-1.5 py-0.5 rounded ${
                        item.status === 'done'
                          ? 'bg-emerald-500/20 text-emerald-400'
                          : item.status === 'error'
                            ? 'bg-red-500/20 text-red-400'
                            : item.status === 'uploading'
                              ? 'bg-brand-lime/20 text-brand-lime'
                              : 'bg-[var(--glass-border)]/50 text-[var(--text-secondary)]'
                      }`}
                    >
                      {item.status === 'uploading' ? `${item.progress}%` : item.status}
                    </span>
                  </div>
                </div>
                {(item.status === 'uploading' || item.progress > 0) && (
                  <div className="w-full h-1.5 rounded-full bg-[var(--glass-border)] overflow-hidden">
                    <div
                      className="h-full bg-brand-lime transition-all duration-150"
                      style={{ width: `${item.progress}%` }}
                    />
                  </div>
                )}
                {item.error && <p className="text-[11px] text-red-400">{item.error}</p>}
              </div>
            ))}
          </div>
        )}

        {folder.permissions.can_manage && (
          <label className="flex items-center gap-2 text-xs text-[var(--text-primary)] cursor-pointer">
            <input
              type="checkbox"
              checked={overwrite}
              disabled={isUploading}
              onChange={(e) => setOverwrite(e.target.checked)}
              className="accent-brand-orange w-4 h-4 cursor-pointer"
            />
            <span>{t('media.overwriteExisting', 'Overwrite existing file with the same name')}</span>
          </label>
        )}

        <div className="flex items-center justify-end gap-3 pt-2 border-t border-[var(--glass-border)]">
          {isUploading ? (
            <button
              type="button"
              onClick={handleAbort}
              className="px-4 py-2 rounded-lg text-xs font-bold bg-red-500/15 text-red-400 border border-red-500/30 hover:bg-red-500/25 cursor-pointer"
            >
              {t('media.abortUpload', 'Abort Upload')}
            </button>
          ) : (
            <>
              <button
                type="button"
                onClick={onClose}
                className="px-4 py-2 rounded-lg text-xs font-bold bg-[var(--input-bg)] border border-[var(--glass-border)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
              >
                {t('common.close', 'Close')}
              </button>
              <button
                type="button"
                disabled={queue.filter((q) => q.status === 'queued' || q.status === 'error').length === 0}
                onClick={handleStartUpload}
                className="px-5 py-2 rounded-lg text-xs font-black bg-brand-lime text-black hover:opacity-90 disabled:opacity-40 cursor-pointer"
              >
                {t('media.startUpload', 'Start Upload')}
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
};
