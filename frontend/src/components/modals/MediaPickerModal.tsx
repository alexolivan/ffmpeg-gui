import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  MediaLibraryIcon,
  PlayIcon,
  PlusIcon,
  RefreshIcon,
} from '../Icons';
import {
  buildOutputPatternPreview,
  filterAssetsForPicker,
  formatAssetSpecs,
  formatBytes,
  resolveNextSelectedFolderId,
  toErrorMessage,
  type MediaAssetItem,
  type MediaFolderItem,
  type MediaPickerKindFilter,
  type MediaStorageInfo,
} from '../../utils/mediaHelpers';
import { MediaPreviewModal } from './MediaPreviewModal';
import { MediaUploadModal } from './MediaUploadModal';
import { MediaFolderModal } from './MediaFolderModal';

interface MediaPickerModalProps {
  API?: string;
  mode: 'selectAsset' | 'selectFolder';
  kindFilter?: MediaPickerKindFilter;
  initialStorageId?: number | null;
  initialFolderId?: number | null;
  initialFilenamePrefix?: string;
  container?: string;
  isTask?: boolean;
  collisionMode?: string;
  onClose: () => void;
  onSelectAsset?: (asset: MediaAssetItem) => void;
  onSelectFolder?: (selection: {
    storage: MediaStorageInfo;
    folder: MediaFolderItem;
    filenamePrefix: string;
  }) => void;
}

export const MediaPickerModal: React.FC<MediaPickerModalProps> = ({
  API = '',
  mode,
  kindFilter = 'any',
  initialStorageId = null,
  initialFolderId = null,
  initialFilenamePrefix = '',
  container = 'mp4_frag',
  isTask = false,
  collisionMode = 'timestamp',
  onClose,
  onSelectAsset,
  onSelectFolder,
}) => {
  const { t } = useTranslation();

  const [storages, setStorages] = useState<MediaStorageInfo[]>([]);
  const [selectedStorageId, setSelectedStorageId] = useState<number | null>(initialStorageId);
  const [folders, setFolders] = useState<MediaFolderItem[]>([]);
  const [selectedFolderId, setSelectedFolderId] = useState<number | null>(initialFolderId);
  const [assets, setAssets] = useState<MediaAssetItem[]>([]);
  const [searchQuery, setSearchQuery] = useState('');
  const [filenamePrefix, setFilenamePrefix] = useState(
    initialFilenamePrefix || (isTask ? 'task_output' : 'recording')
  );
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [previewAsset, setPreviewAsset] = useState<MediaAssetItem | null>(null);
  const [showUploadModal, setShowUploadModal] = useState(false);
  const [showNewFolderModal, setShowNewFolderModal] = useState(false);

  const fetchTreeSnapshot = useCallback(async (
    preferredStorageId?: number | null,
    preferredFolderId?: number | null,
    currentStId?: number | null,
    currentFId?: number | null
  ) => {
    const stRes = await fetch(`${API}/api/media/storages`);
    if (!stRes.ok) throw new Error(`Failed loading media storages (${stRes.status})`);
    const stData: MediaStorageInfo[] = await stRes.json();

    const nextStId =
      preferredStorageId && stData.some((s) => s.id === preferredStorageId)
        ? preferredStorageId
        : currentStId && stData.some((s) => s.id === currentStId)
          ? currentStId
          : stData[0]?.id ?? null;

    if (nextStId === null) {
      return { stData, nextStId: null as number | null, fData: [] as MediaFolderItem[], nextFId: null as number | null };
    }

    const fRes = await fetch(`${API}/api/media/folders?storage_id=${nextStId}`);
    if (!fRes.ok) throw new Error(`Failed loading media folders (${fRes.status})`);
    const fData: MediaFolderItem[] = await fRes.json();

    const visibleList = mode === 'selectFolder'
      ? fData.filter((f) => f.permissions.can_upload)
      : fData;
    const nextFId = resolveNextSelectedFolderId(visibleList, currentFId ?? null, {
      preferredFolderId: preferredFolderId ?? initialFolderId,
    });
    return { stData, nextStId, fData, nextFId };
  }, [API, mode, initialFolderId]);

  const applyTreeSnapshot = useCallback((snap: {
    stData: MediaStorageInfo[];
    nextStId: number | null;
    fData: MediaFolderItem[];
    nextFId: number | null;
  }) => {
    setStorages(snap.stData);
    setSelectedStorageId(snap.nextStId);
    setFolders(snap.fData);
    setSelectedFolderId(snap.nextFId);
  }, []);

  const loadTree = useCallback(async (
    preferredStorageId?: number | null,
    preferredFolderId?: number | null
  ) => {
    setLoading(true);
    setError(null);
    try {
      const snap = await fetchTreeSnapshot(
        preferredStorageId,
        preferredFolderId,
        selectedStorageId,
        selectedFolderId
      );
      applyTreeSnapshot(snap);
    } catch (err: unknown) {
      setError(toErrorMessage(err, 'Failed loading media tree'));
    } finally {
      setLoading(false);
    }
  }, [fetchTreeSnapshot, applyTreeSnapshot, selectedStorageId, selectedFolderId]);

  const fetchAssetsList = useCallback(async (
    stId: number,
    fId: number | null,
    signal?: AbortSignal
  ): Promise<MediaAssetItem[]> => {
    const params = new URLSearchParams();
    params.set('storage_id', String(stId));
    if (fId !== null) params.set('folder_id', String(fId));
    params.set('include_subfolders', 'true');
    if (kindFilter === 'image') params.set('media_kind', 'image');
    if (searchQuery.trim()) params.set('q', searchQuery.trim());
    params.set('limit', '200');

    const res = await fetch(`${API}/api/media/assets?${params.toString()}`, { signal });
    if (!res.ok) throw new Error(`Failed loading assets (${res.status})`);
    const data = await res.json();
    return Array.isArray(data.items) ? data.items : [];
  }, [API, kindFilter, searchQuery]);

  const loadAssets = useCallback(async (signal?: AbortSignal) => {
    if (mode !== 'selectAsset' || selectedStorageId === null) {
      setAssets([]);
      return;
    }
    try {
      const items = await fetchAssetsList(selectedStorageId, selectedFolderId, signal);
      setAssets(items);
    } catch (err: unknown) {
      if (err instanceof DOMException && err.name === 'AbortError') return;
      setError(toErrorMessage(err, 'Failed loading media assets'));
    }
  }, [mode, selectedStorageId, selectedFolderId, fetchAssetsList]);

  useEffect(() => {
    let cancelled = false;
    fetchTreeSnapshot(initialStorageId, initialFolderId, initialStorageId, initialFolderId)
      .then((snap) => {
        if (!cancelled) applyTreeSnapshot(snap);
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(toErrorMessage(err, 'Failed loading media tree'));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
    // Initial modal mount
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (mode !== 'selectAsset' || selectedStorageId === null) {
      return;
    }
    const controller = new AbortController();
    fetchAssetsList(selectedStorageId, selectedFolderId, controller.signal)
      .then((items) => {
        if (!controller.signal.aborted) setAssets(items);
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === 'AbortError') return;
        setError(toErrorMessage(err, 'Failed loading media assets'));
      });
    return () => controller.abort();
  }, [mode, selectedStorageId, selectedFolderId, fetchAssetsList]);

  const displayedFolders = useMemo(
    () => (mode === 'selectFolder' ? folders.filter((f) => f.permissions.can_upload) : folders),
    [folders, mode]
  );

  const selectedStorage = useMemo(
    () => storages.find((s) => s.id === selectedStorageId) || null,
    [storages, selectedStorageId]
  );

  const selectedFolder = useMemo(
    () => displayedFolders.find((f) => f.id === selectedFolderId) || null,
    [displayedFolders, selectedFolderId]
  );

  const filteredAssets = useMemo(
    () =>
      mode !== 'selectAsset' || selectedStorageId === null
        ? []
        : filterAssetsForPicker(assets, kindFilter).filter((a) => a.status !== 'missing'),
    [mode, selectedStorageId, assets, kindFilter]
  );

  const folderDepth = (f: MediaFolderItem) => {
    if (!f.relative_dir) return 0;
    return Math.min(4, f.relative_dir.split('/').length - (f.is_owner_folder ? 0 : 1));
  };

  const liveOutputPreview = useMemo(() => {
    if (mode !== 'selectFolder' || !selectedFolder) return '';
    return buildOutputPatternPreview({
      folderRelativeDir: selectedFolder.relative_dir,
      filenamePrefix,
      container,
      isTask,
      collisionMode,
    });
  }, [mode, selectedFolder, filenamePrefix, container, isTask, collisionMode]);

  return (
    <div
      className="fixed inset-0 z-[70] bg-black/75 backdrop-blur-sm flex items-center justify-center p-4"
      onClick={onClose}
    >
      <div
        className="glass-card w-full max-w-4xl max-h-[88vh] flex flex-col border border-[var(--glass-border)] shadow-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <header className="px-5 py-3.5 border-b border-[var(--glass-border)] flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <MediaLibraryIcon size={20} className="text-brand-lime shrink-0" />
            <div className="min-w-0">
              <h3 className="text-sm font-black uppercase tracking-wider text-[var(--text-primary)] truncate">
                {mode === 'selectAsset'
                  ? t('media.pickerSelectAssetTitle', 'Select Media File')
                  : t('media.pickerSelectFolderTitle', 'Select Target Media Folder')}
              </h3>
              <p className="text-[11px] text-[var(--text-secondary)] truncate">
                {mode === 'selectAsset'
                  ? t('media.pickerAssetHint', 'Choose an indexed asset or upload directly to an authorized folder.')
                  : t('media.pickerFolderHint', 'Only writable folders are shown. Create a subfolder on the fly if needed.')}
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={onClose}
            className="w-8 h-8 rounded-lg bg-[var(--input-bg)] border border-[var(--glass-border)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer flex items-center justify-center text-sm font-bold"
          >
            ✕
          </button>
        </header>

        {/* Storage Selector Strip */}
        <div className="px-5 py-2.5 border-b border-[var(--glass-border)] flex items-center gap-2 flex-wrap bg-[var(--input-bg)]">
          {storages.map((st) => {
            const active = st.id === selectedStorageId;
            return (
              <button
                key={st.id}
                type="button"
                onClick={() => void loadTree(st.id)}
                className={`px-3 py-1.5 rounded-xl text-xs font-bold border transition-all cursor-pointer flex items-center gap-2 ${
                  active
                    ? 'bg-brand-lime/15 text-brand-lime border-brand-lime/50 shadow-sm'
                    : 'bg-[var(--bg-card)] text-[var(--text-secondary)] border-[var(--glass-border)] hover:text-[var(--text-primary)]'
                }`}
              >
                <span>{st.name}</span>
                <span className="text-[10px] font-mono opacity-80">
                  {formatBytes(st.stats.free)} {t('media.freeLabel', 'free')}
                </span>
              </button>
            );
          })}
          <button
            type="button"
            onClick={() => {
              void loadTree(selectedStorageId, selectedFolderId);
              if (mode === 'selectAsset') void loadAssets();
            }}
            className="ml-auto px-2.5 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--glass-border)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] text-xs cursor-pointer flex items-center gap-1"
            title={t('common.refresh', 'Refresh')}
          >
            <RefreshIcon size={12} />
          </button>
        </div>

        {error && (
          <div className="mx-5 mt-3 p-2.5 rounded-lg bg-red-500/10 border border-red-500/30 text-red-400 text-xs">
            ⚠ {error}
          </div>
        )}

        {/* Body */}
        <div className="flex-1 min-h-0 overflow-y-auto p-5">
          {loading ? (
            <div className="py-10 text-center text-xs text-[var(--text-secondary)]">
              {t('common.loading', 'Loading...')}
            </div>
          ) : storages.length === 0 ? (
            <div className="py-10 text-center space-y-1">
              <p className="text-sm font-bold text-[var(--text-primary)]">
                {t('media.noMediaStoragesTitle', 'No Media Storages Configured')}
              </p>
              <p className="text-xs text-[var(--text-secondary)]">
                {t('media.noMediaStoragesDesc', 'Configure a Storage of type "media" under Settings > Storage to manage media assets.')}
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-12 gap-4">
              {/* Folder column */}
              <div className={`${mode === 'selectAsset' ? 'md:col-span-4' : 'md:col-span-6'} space-y-2`}>
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[10px] font-black uppercase tracking-wider text-[var(--text-secondary)]">
                    {t('media.foldersHeading', 'Folders')}
                  </span>
                  {selectedFolder?.permissions.can_upload && (
                    <button
                      type="button"
                      onClick={() => setShowNewFolderModal(true)}
                      className="text-[10px] font-bold px-2 py-1 rounded-lg bg-brand-lime/15 text-brand-lime border border-brand-lime/30 hover:bg-brand-lime/25 cursor-pointer flex items-center gap-1"
                    >
                      <PlusIcon size={11} />
                      {t('media.newFolder', 'New Folder')}
                    </button>
                  )}
                </div>

                <div className="space-y-1 max-h-[45vh] overflow-y-auto pr-1">
                  {displayedFolders.length === 0 ? (
                    <p className="text-xs text-[var(--text-secondary)] italic p-2">
                      {t('media.pickerNoWritableFolders', 'No authorized folders available in this storage.')}
                    </p>
                  ) : (
                    displayedFolders.map((f) => {
                      const active = f.id === selectedFolderId;
                      return (
                        <button
                          key={f.id}
                          type="button"
                          onClick={() => setSelectedFolderId(f.id)}
                          style={{ paddingLeft: `${8 + folderDepth(f) * 12}px` }}
                          className={`w-full text-left flex items-center justify-between gap-2 p-2 rounded-xl border text-xs transition-all cursor-pointer ${
                            active
                              ? 'bg-brand-lime/12 border-brand-lime/45 text-[var(--text-primary)]'
                              : 'bg-[var(--input-bg)] border-transparent hover:border-[var(--glass-border)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                          }`}
                        >
                          <div className="min-w-0 flex items-center gap-1.5">
                            <span>{f.is_owner_folder ? '🔒' : '📁'}</span>
                            <span className="font-bold truncate">{f.name}</span>
                          </div>
                          <span className="text-[9px] font-mono opacity-75 shrink-0">
                            {f.visibility}
                          </span>
                        </button>
                      );
                    })
                  )}
                </div>
              </div>

              {/* Right Column: Asset Browser OR Folder Output Prefix Config */}
              {mode === 'selectAsset' ? (
                <div className="md:col-span-8 space-y-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <input
                      type="text"
                      value={searchQuery}
                      onChange={(e) => setSearchQuery(e.target.value)}
                      placeholder={t('media.searchPlaceholder', 'Search filename or notes...')}
                      className="flex-1 min-w-[160px] bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-1.5 text-xs text-[var(--text-primary)] outline-none focus:border-brand-lime"
                    />
                    {selectedFolder?.permissions.can_upload && selectedStorageId !== null && (
                      <button
                        type="button"
                        onClick={() => setShowUploadModal(true)}
                        className="px-3 py-1.5 rounded-lg bg-brand-lime text-black font-black text-xs flex items-center gap-1 cursor-pointer"
                      >
                        <PlusIcon size={12} />
                        {t('media.pickerUploadHere', 'Upload Here')}
                      </button>
                    )}
                  </div>

                  <div className="space-y-2 max-h-[45vh] overflow-y-auto pr-1">
                    {filteredAssets.length === 0 ? (
                      <div className="p-8 text-center rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)] text-xs text-[var(--text-secondary)]">
                        {t('media.pickerNoCompatibleAssets', 'No compatible media assets found in this folder.')}
                      </div>
                    ) : (
                      filteredAssets.map((asset) => {
                        const ready = asset.status === 'ready';
                        return (
                          <div
                            key={asset.id}
                            className="p-2.5 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)] hover:border-brand-lime/40 flex items-center justify-between gap-3 transition-all"
                          >
                            <div className="flex items-center gap-2.5 min-w-0">
                              {asset.media_kind === 'image' && asset.browser_playable && ready ? (
                                <div
                                  className="w-11 h-11 rounded-lg border border-[var(--glass-border)] overflow-hidden shrink-0 flex items-center justify-center"
                                  style={
                                    asset.has_alpha
                                      ? {
                                          backgroundImage:
                                            'linear-gradient(45deg, rgba(128,128,128,0.22) 25%, transparent 25%), linear-gradient(-45deg, rgba(128,128,128,0.22) 25%, transparent 25%), linear-gradient(45deg, transparent 75%, rgba(128,128,128,0.22) 75%), linear-gradient(-45deg, transparent 75%, rgba(128,128,128,0.22) 75%)',
                                          backgroundSize: '10px 10px',
                                          backgroundPosition: '0 0, 0 5px, 5px -5px, -5px 0',
                                        }
                                      : undefined
                                  }
                                >
                                  <img
                                    src={`${API}/api/media/assets/${asset.id}/stream`}
                                    alt={asset.filename}
                                    className="max-w-full max-h-full object-contain"
                                  />
                                </div>
                              ) : null}

                              <div className="min-w-0">
                                <div className="flex items-center gap-1.5 flex-wrap">
                                  <strong className="text-xs font-bold text-[var(--text-primary)] truncate">
                                    {asset.filename}
                                  </strong>
                                  {asset.has_alpha && (
                                    <span className="text-[9px] font-black uppercase px-1.5 py-0.5 rounded bg-purple-500/15 text-purple-400 border border-purple-500/30">
                                      Alpha
                                    </span>
                                  )}
                                  {asset.status === 'recording' && (
                                    <span className="text-[9px] font-black uppercase px-1.5 py-0.5 rounded bg-red-500/20 text-red-400 border border-red-500/30">
                                      REC
                                    </span>
                                  )}
                                </div>
                                <div className="text-[10px] font-mono text-[var(--text-secondary)] truncate">
                                  {formatAssetSpecs(asset)} · {formatBytes(asset.size_bytes)}
                                </div>
                              </div>
                            </div>

                            <div className="flex items-center gap-1.5 shrink-0">
                              <button
                                type="button"
                                onClick={() => setPreviewAsset(asset)}
                                className="px-2 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--glass-border)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] text-xs cursor-pointer"
                                title={t('media.previewBtn', 'Inspect')}
                              >
                                <PlayIcon size={12} />
                              </button>
                              <button
                                type="button"
                                disabled={!ready && asset.status !== 'recording'}
                                onClick={() => {
                                  onSelectAsset?.(asset);
                                  onClose();
                                }}
                                className="px-3 py-1.5 rounded-lg bg-brand-lime/15 hover:bg-brand-lime text-brand-lime hover:text-black border border-brand-lime/40 text-xs font-bold transition-colors cursor-pointer disabled:opacity-40"
                              >
                                {t('common.select', 'Select')}
                              </button>
                            </div>
                          </div>
                        );
                      })
                    )}
                  </div>
                </div>
              ) : (
                <div className="md:col-span-6 space-y-3 bg-[var(--input-bg)] p-4 rounded-xl border border-[var(--glass-border)] self-start">
                  <div>
                    <span className="text-[10px] font-black uppercase tracking-wider text-[var(--text-secondary)] block mb-1">
                      {t('media.pickerSelectedFolderLabel', 'Target Folder')}
                    </span>
                    <div className="p-2 rounded-lg bg-[var(--bg-card)] border border-[var(--glass-border)] text-xs font-mono text-[var(--text-primary)] truncate">
                      {selectedStorage && selectedFolder
                        ? `${selectedStorage.name} / ${selectedFolder.relative_dir || selectedFolder.name}`
                        : '—'}
                    </div>
                  </div>

                  <div>
                    <label className="text-[10px] font-black uppercase tracking-wider text-[var(--text-secondary)] block mb-1">
                      {t('destinations.filenamePrefix', 'Filename Prefix')}
                    </label>
                    <input
                      type="text"
                      value={filenamePrefix}
                      onChange={(e) => setFilenamePrefix(e.target.value)}
                      placeholder={isTask ? 'task_output' : 'recording'}
                      className="w-full bg-[var(--bg-card)] border border-[var(--glass-border)] rounded-lg px-3 py-2 text-xs font-mono text-[var(--text-primary)] outline-none focus:border-brand-lime"
                    />
                  </div>

                  {liveOutputPreview && (
                    <div className="space-y-1">
                      <span className="text-[10px] font-black uppercase tracking-wider text-[var(--text-secondary)] block">
                        {t('destinations.outputPatternPreview', 'Resulting Filename Pattern')}
                      </span>
                      <div className="p-2 rounded-lg bg-[var(--bg-card)] border border-brand-lime/30 text-[11px] font-mono text-brand-lime break-all">
                        {liveOutputPreview}
                      </div>
                    </div>
                  )}

                  <div className="pt-2 flex justify-end gap-2">
                    <button
                      type="button"
                      onClick={onClose}
                      className="px-4 py-2 rounded-lg bg-[var(--bg-card)] border border-[var(--glass-border)] text-xs font-bold text-[var(--text-secondary)] cursor-pointer"
                    >
                      {t('common.cancel', 'Cancel')}
                    </button>
                    <button
                      type="button"
                      disabled={!selectedStorage || !selectedFolder}
                      onClick={() => {
                        if (selectedStorage && selectedFolder) {
                          onSelectFolder?.({
                            storage: selectedStorage,
                            folder: selectedFolder,
                            filenamePrefix: filenamePrefix.trim() || (isTask ? 'task_output' : 'recording'),
                          });
                          onClose();
                        }
                      }}
                      className="px-4 py-2 rounded-lg bg-brand-lime text-black text-xs font-black uppercase tracking-wider cursor-pointer disabled:opacity-40"
                    >
                      {t('media.pickerUseFolder', 'Use This Folder')}
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {previewAsset && (
        <MediaPreviewModal API={API} asset={previewAsset} onClose={() => setPreviewAsset(null)} />
      )}

      {showUploadModal && selectedStorageId !== null && selectedFolder && (
        <MediaUploadModal
          API={API}
          storageId={selectedStorageId}
          folder={selectedFolder}
          onClose={() => setShowUploadModal(false)}
          onUploaded={() => {
            void loadTree(selectedStorageId, selectedFolder.id);
            void loadAssets();
          }}
        />
      )}

      {showNewFolderModal && selectedStorageId !== null && selectedFolder && (
        <MediaFolderModal
          mode="create"
          parentFolder={selectedFolder}
          onClose={() => setShowNewFolderModal(false)}
          onSubmit={async (data) => {
            const res = await fetch(`${API}/api/media/folders`, {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                storage_id: selectedStorageId,
                parent_id: selectedFolder.id,
                name: data.name,
                visibility: data.visibility,
              }),
            });
            if (!res.ok) {
              const errData = await res.json().catch(() => ({}));
              throw new Error(errData.detail || 'Failed creating folder');
            }
            const created: MediaFolderItem = await res.json();
            setShowNewFolderModal(false);
            await loadTree(selectedStorageId, created.id);
          }}
        />
      )}
    </div>
  );
};
