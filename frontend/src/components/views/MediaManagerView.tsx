import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  MediaLibraryIcon,
  PencilIcon,
  PlusIcon,
  RefreshIcon,
  TrashIcon,
} from '../Icons';
import {
  canAccessDomain,
  type EdgePermissionsSummary,
} from '../../utils/permissions';
import {
  formatAssetSpecs,
  formatBytes,
  getDirectChildFolders,
  getParentFolder,
  readMediaListPrefs,
  resolveNextSelectedFolderId,
  toErrorMessage,
  writeMediaListPrefs,
  type MediaAssetItem,
  type MediaFolderItem,
  type MediaSortBy,
  type MediaSortDir,
  type MediaStorageInfo,
} from '../../utils/mediaHelpers';
import { formatDateTime24h } from '../../utils/dateTimeFormat';
import { FolderKindIcon, MediaKindThumbnail } from '../media/MediaKindThumbnail';
import { MediaPaginationBar } from '../media/MediaPaginationBar';
import { MediaPreviewModal } from '../modals/MediaPreviewModal';
import { MediaUploadModal } from '../modals/MediaUploadModal';
import { MediaFolderModal } from '../modals/MediaFolderModal';
import { MediaAssetEditModal } from '../modals/MediaAssetEditModal';

interface MediaManagerViewProps {
  API: string;
  permissions?: EdgePermissionsSummary | null;
}

export const MediaManagerView: React.FC<MediaManagerViewProps> = ({ API, permissions }) => {
  const { t } = useTranslation();

  const [storages, setStorages] = useState<MediaStorageInfo[]>([]);
  const [selectedStorageId, setSelectedStorageId] = useState<number | null>(null);
  const [folders, setFolders] = useState<MediaFolderItem[]>([]);
  const [selectedFolderId, setSelectedFolderId] = useState<number | null>(null);
  const [includeSubfolders, setIncludeSubfolders] = useState<boolean>(false);
  const [assets, setAssets] = useState<MediaAssetItem[]>([]);
  const [totalAssets, setTotalAssets] = useState<number>(0);

  const [searchQuery, setSearchQuery] = useState<string>('');
  const [kindFilter, setKindFilter] = useState<string>('all');
  const [sortBy, setSortBy] = useState<MediaSortBy>(() => readMediaListPrefs().sortBy);
  const [sortDir, setSortDir] = useState<MediaSortDir>(() => readMediaListPrefs().sortDir);
  const [page, setPage] = useState<number>(1);
  const [pageSize, setPageSize] = useState<number>(() => readMediaListPrefs().pageSize);
  const [loading, setLoading] = useState<boolean>(true);
  const [rescanning, setRescanning] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const [previewAsset, setPreviewAsset] = useState<MediaAssetItem | null>(null);
  const [editingAsset, setEditingAsset] = useState<MediaAssetItem | null>(null);
  const [showUploadModal, setShowUploadModal] = useState<boolean>(false);
  const [folderModalState, setFolderModalState] = useState<{
    mode: 'create' | 'edit';
    parent?: MediaFolderItem | null;
    folder?: MediaFolderItem | null;
  } | null>(null);

  const canManageGlobal = canAccessDomain(permissions, 'media', 'manage');
  const canAdminGlobal = canAccessDomain(permissions, 'media', 'admin');

  const fetchStoragesAndFolders = useCallback(async (
    preferredStorageId?: number | null,
    folderOptions?: { preferredFolderId?: number | null; fallbackFolderId?: number | null }
  ): Promise<{ storageId: number | null; folderId: number | null } | null> => {
    try {
      setError(null);
      const stRes = await fetch(`${API}/api/media/storages`);
      if (!stRes.ok) throw new Error(`Failed loading media storages (${stRes.status})`);
      const stData: MediaStorageInfo[] = await stRes.json();
      setStorages(stData);

      const activeStId =
        preferredStorageId && stData.some((s) => s.id === preferredStorageId)
          ? preferredStorageId
          : selectedStorageId && stData.some((s) => s.id === selectedStorageId)
            ? selectedStorageId
            : stData[0]?.id ?? null;
      setSelectedStorageId(activeStId);

      if (activeStId !== null) {
        const fRes = await fetch(`${API}/api/media/folders?storage_id=${activeStId}`);
        if (!fRes.ok) throw new Error(`Failed loading media folders (${fRes.status})`);
        const fData: MediaFolderItem[] = await fRes.json();
        setFolders(fData);
        const nextFolderId = resolveNextSelectedFolderId(fData, selectedFolderId, folderOptions);
        setSelectedFolderId(nextFolderId);
        return { storageId: activeStId, folderId: nextFolderId };
      } else {
        setFolders([]);
        setSelectedFolderId(null);
        return { storageId: null, folderId: null };
      }
    } catch (err: unknown) {
      setError(toErrorMessage(err, 'Error loading media storages'));
      return null;
    } finally {
      setLoading(false);
    }
  }, [API, selectedStorageId, selectedFolderId]);

  const fetchAssets = useCallback(async (
    overrideStorageId?: number | null,
    overrideFolderId?: number | null,
    signal?: AbortSignal
  ) => {
    const effectiveStorageId = overrideStorageId !== undefined ? overrideStorageId : selectedStorageId;
    const effectiveFolderId = overrideFolderId !== undefined ? overrideFolderId : selectedFolderId;
    if (effectiveStorageId === null) {
      setAssets([]);
      setTotalAssets(0);
      return;
    }
    try {
      const params = new URLSearchParams();
      params.set('storage_id', String(effectiveStorageId));
      if (effectiveFolderId !== null) {
        params.set('folder_id', String(effectiveFolderId));
      }
      if (includeSubfolders) params.set('include_subfolders', 'true');
      if (kindFilter !== 'all') params.set('media_kind', kindFilter);
      if (searchQuery.trim()) params.set('q', searchQuery.trim());
      params.set('sort_by', sortBy);
      params.set('sort_dir', sortDir);
      params.set('limit', String(pageSize));
      params.set('offset', String(Math.max(0, (page - 1) * pageSize)));

      const res = await fetch(`${API}/api/media/assets?${params.toString()}`, { signal });
      if (!res.ok) throw new Error(`Failed loading media assets (${res.status})`);
      const data = await res.json();
      setAssets(Array.isArray(data.items) ? data.items : []);
      setTotalAssets(Number(data.total || 0));
    } catch (err: unknown) {
      if (err instanceof DOMException && err.name === 'AbortError') return;
      setError(toErrorMessage(err, 'Error loading media assets'));
    }
  }, [API, selectedStorageId, selectedFolderId, includeSubfolders, kindFilter, searchQuery, sortBy, sortDir, page, pageSize]);

  const refreshView = useCallback(async (
    preferredStorageId?: number | null,
    folderOptions?: { preferredFolderId?: number | null; fallbackFolderId?: number | null }
  ) => {
    const resolved = await fetchStoragesAndFolders(preferredStorageId, folderOptions);
    if (!resolved) return;
    if (resolved.storageId === selectedStorageId && resolved.folderId === selectedFolderId) {
      await fetchAssets(resolved.storageId, resolved.folderId);
    }
  }, [fetchStoragesAndFolders, fetchAssets, selectedStorageId, selectedFolderId]);

  useEffect(() => {
    let active = true;
    const loadInitial = async () => {
      if (active) await fetchStoragesAndFolders();
    };
    void loadInitial();
    return () => {
      active = false;
    };
    // Initial mount load
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const loadAssets = async () => {
      await fetchAssets(undefined, undefined, controller.signal);
    };
    void loadAssets();
    return () => {
      controller.abort();
    };
  }, [fetchAssets]);

  const selectedStorage = useMemo(
    () => storages.find((s) => s.id === selectedStorageId) || null,
    [storages, selectedStorageId]
  );

  const selectedFolder = useMemo(
    () => folders.find((f) => f.id === selectedFolderId) || null,
    [folders, selectedFolderId]
  );

  const writableFolders = useMemo(
    () => folders.filter((f) => f.permissions.can_upload),
    [folders]
  );

  const missingCount = useMemo(
    () => assets.filter((a) => a.status === 'missing').length,
    [assets]
  );

  const handleStorageChange = async (stId: number) => {
    setPage(1);
    await fetchStoragesAndFolders(stId);
  };

  const selectFolderAndResetPage = (folderId: number) => {
    setSelectedFolderId(folderId);
    setPage(1);
  };

  const parentFolder = useMemo(
    () => getParentFolder(folders, selectedFolder),
    [folders, selectedFolder]
  );

  const visibleSubfolders = useMemo(() => {
    if (includeSubfolders || page !== 1) return [];
    const direct = getDirectChildFolders(folders, selectedFolderId);
    const q = searchQuery.trim().toLowerCase();
    return q ? direct.filter((f) => f.name.toLowerCase().includes(q)) : direct;
  }, [folders, selectedFolderId, includeSubfolders, page, searchQuery]);

  const handleRescan = async () => {
    if (selectedStorageId === null || rescanning) return;
    setRescanning(true);
    setError(null);
    try {
      const res = await fetch(`${API}/api/media/rescan`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          storage_id: selectedStorageId,
          folder_id:
            selectedFolder && selectedFolder.permissions.can_manage
              ? selectedFolder.id
              : null,
        }),
      });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || 'Rescan failed');
      }
      await refreshView(selectedStorageId);
    } catch (err: unknown) {
      setError(toErrorMessage(err, 'Rescan error'));
    } finally {
      setRescanning(false);
    }
  };

  const handlePurgeMissing = async () => {
    if (selectedStorageId === null) return;
    if (!window.confirm(t('media.purgeMissingConfirm', 'Remove all missing file entries from the catalog?'))) {
      return;
    }
    try {
      const res = await fetch(`${API}/api/media/assets/purge-missing`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ storage_id: selectedStorageId }),
      });
      if (res.ok) {
        await refreshView(selectedStorageId);
      }
    } catch (err: unknown) {
      setError(toErrorMessage(err, 'Purge missing error'));
    }
  };

  const handleDeleteAsset = async (asset: MediaAssetItem) => {
    if (!window.confirm(t('media.deleteAssetConfirm', 'Delete "{{name}}" from disk and catalog?', { name: asset.filename }))) {
      return;
    }
    try {
      let res = await fetch(`${API}/api/media/assets/${asset.id}`, { method: 'DELETE' });
      if (res.status === 409) {
        const errData = await res.json().catch(() => ({}));
        const detail = String(errData.detail || '');
        if (detail.includes('force=true')) {
          if (!window.confirm(t('media.deleteReferencedConfirm', 'This asset is referenced by stopped services/tasks. Delete anyway?'))) {
            return;
          }
          res = await fetch(`${API}/api/media/assets/${asset.id}?force=true`, { method: 'DELETE' });
        } else {
          throw new Error(detail || 'Asset is locked and cannot be deleted');
        }
      }
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || 'Failed to delete asset');
      }
      await refreshView(selectedStorageId);
    } catch (err: unknown) {
      setError(toErrorMessage(err, 'Delete failed'));
    }
  };

  const handleDeleteFolder = async (folder: MediaFolderItem) => {
    if (folder.is_system) return;
    if (!window.confirm(t('media.deleteFolderConfirm', 'Delete folder "{{name}}" and all files inside?', { name: folder.name }))) {
      return;
    }
    try {
      const res = await fetch(`${API}/api/media/folders/${folder.id}?recursive=true`, {
        method: 'DELETE',
      });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || 'Failed to delete folder');
      }
      await refreshView(selectedStorageId, { fallbackFolderId: folder.parent_id });
    } catch (err: unknown) {
      setError(toErrorMessage(err, 'Delete folder failed'));
    }
  };

  const folderDepth = (f: MediaFolderItem) => {
    if (!f.relative_dir) return 0;
    return Math.min(4, f.relative_dir.split('/').length - (f.is_owner_folder ? 0 : 1));
  };

  return (
    <div className="space-y-4 animate-in fade-in slide-in-from-bottom-4 duration-500">
      {/* Header */}
      <header className="flex flex-col md:flex-row justify-between items-start md:items-center gap-4">
        <div>
          <h1 className="text-2xl font-black tracking-tight text-[var(--text-primary)] uppercase flex items-center gap-2.5">
            <MediaLibraryIcon size={24} className="text-brand-lime" />
            <span>{t('media.title', 'Media Manager')}</span>
          </h1>
          <p className="text-xs text-[var(--text-secondary)]">
            {t('media.subtitle', 'Organize, inspect, upload and preview media assets across Media Storages.')}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {canManageGlobal && selectedStorageId !== null && (
            <button
              type="button"
              disabled={rescanning}
              onClick={handleRescan}
              className="pill-button bg-[var(--input-bg)] border border-[var(--glass-border)] text-[var(--text-primary)] hover:border-brand-lime/40 text-xs py-2 px-4 flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
            >
              <RefreshIcon size={14} className={rescanning ? 'animate-spin' : ''} />
              {rescanning ? t('media.rescanning', 'Rescanning...') : t('media.rescan', 'Rescan Disk')}
            </button>
          )}
          {canAdminGlobal && missingCount > 0 && (
            <button
              type="button"
              onClick={handlePurgeMissing}
              className="pill-button bg-red-500/15 border border-red-500/30 text-red-400 hover:bg-red-500/25 text-xs py-2 px-4 cursor-pointer"
            >
              {t('media.purgeMissing', 'Purge Missing ({{count}})', { count: missingCount })}
            </button>
          )}
          {selectedFolder?.permissions.can_upload && selectedStorageId !== null && (
            <button
              type="button"
              onClick={() => setShowUploadModal(true)}
              className="pill-button bg-brand-lime text-black font-black text-xs py-2 px-5 shadow-lg shadow-brand-lime/20 flex items-center gap-1.5 cursor-pointer"
            >
              <PlusIcon size={14} />
              {t('media.uploadFiles', 'Upload Media')}
            </button>
          )}
        </div>
      </header>

      {error && (
        <div className="p-3 rounded-xl bg-red-500/10 border border-red-500/30 text-red-400 text-xs font-semibold flex items-center justify-between gap-3">
          <span>⚠ {error}</span>
          <button
            type="button"
            onClick={() => setError(null)}
            className="text-xs underline cursor-pointer"
          >
            {t('common.close', 'Dismiss')}
          </button>
        </div>
      )}

      {/* Storage Tabs / Disk Usage Strip */}
      {storages.length > 0 && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
          {storages.map((st) => {
            const active = st.id === selectedStorageId;
            return (
              <button
                key={st.id}
                type="button"
                aria-pressed={active}
                onClick={() => handleStorageChange(st.id)}
                className={`text-left glass-card p-3.5 rounded-2xl border transition-all cursor-pointer space-y-2 ${
                  active
                    ? 'glass-card-active'
                    : 'opacity-75 hover:opacity-100'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 min-w-0">
                    <span
                      className={`w-2 h-2 rounded-full shrink-0 transition-all ${
                        active
                          ? 'bg-brand-lime shadow-[0_0_8px_var(--accent-lime)]'
                          : 'bg-[var(--glass-border)]'
                      }`}
                    />
                    <strong className="text-xs font-bold text-[var(--text-primary)] truncate">
                      {st.name}
                    </strong>
                  </div>
                  <span
                    className={`text-[10px] font-mono px-2 py-0.5 rounded border shrink-0 transition-colors ${
                      active
                        ? 'bg-brand-lime/15 border-brand-lime/40 text-brand-lime font-bold'
                        : 'bg-[var(--input-bg)] border-[var(--glass-border)] text-[var(--text-secondary)]'
                    }`}
                  >
                    {st.asset_count} {t('media.itemsLabel', 'items')}
                  </span>
                </div>
                <div className="w-full h-1.5 rounded-full bg-[var(--glass-border)] overflow-hidden">
                  <div
                    className={`h-full ${
                      st.stats.percent > 85 ? 'bg-red-500' : 'bg-brand-lime'
                    }`}
                    style={{ width: `${Math.min(100, st.stats.percent)}%` }}
                  />
                </div>
                <div className="flex items-center justify-between text-[10px] font-mono text-[var(--text-secondary)]">
                  <span>{formatBytes(st.stats.free)} {t('media.freeLabel', 'free')}</span>
                  <span>{st.stats.percent}% / {formatBytes(st.stats.total)}</span>
                </div>
              </button>
            );
          })}
        </div>
      )}

      {loading ? (
        <div className="glass-card p-12 text-center text-xs text-[var(--text-secondary)]">
          {t('common.loading', 'Loading...')}
        </div>
      ) : storages.length === 0 ? (
        <div className="glass-card p-12 text-center space-y-2">
          <p className="text-sm font-bold text-[var(--text-primary)]">
            {t('media.noMediaStoragesTitle', 'No Media Storages Configured')}
          </p>
          <p className="text-xs text-[var(--text-secondary)]">
            {t('media.noMediaStoragesDesc', 'Configure a Storage of type "media" under Settings > Storage to manage media assets.')}
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          {/* Folder Tree Sidebar */}
          <aside className="lg:col-span-4 xl:col-span-3 glass-card p-3.5 border border-[var(--glass-border)] space-y-3 self-start">
            <div className="flex items-center justify-between gap-2 pb-2 border-b border-[var(--glass-border)]">
              <span className="text-[11px] font-black uppercase tracking-wider text-[var(--text-secondary)]">
                {t('media.foldersHeading', 'Folders')}
              </span>
              {selectedFolder?.permissions.can_upload && (
                <button
                  type="button"
                  onClick={() =>
                    setFolderModalState({ mode: 'create', parent: selectedFolder })
                  }
                  className="text-[11px] font-bold px-2.5 py-1 rounded-lg bg-brand-lime/15 text-brand-lime border border-brand-lime/30 hover:bg-brand-lime/25 cursor-pointer"
                >
                  + {t('media.newFolder', 'Folder')}
                </button>
              )}
            </div>

            <div className="space-y-1 max-h-[60vh] overflow-y-auto pr-0.5">
              {folders.map((folder) => {
                const isSelected = folder.id === selectedFolderId;
                const depth = folderDepth(folder);
                return (
                  <div
                    key={folder.id}
                    onClick={() => selectFolderAndResetPage(folder.id)}
                    style={{ paddingLeft: `${8 + depth * 12}px` }}
                    className={`group flex items-center justify-between gap-2 p-2 rounded-xl cursor-pointer transition-all text-xs border ${
                      isSelected
                        ? 'bg-brand-lime/10 border-brand-lime/40 text-[var(--text-primary)]'
                        : 'border-transparent hover:bg-[var(--input-bg)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                    }`}
                  >
                    <div className="min-w-0 flex items-center gap-2">
                      <span className="shrink-0">
                        {folder.is_owner_folder ? '🔒' : '📁'}
                      </span>
                      <div className="min-w-0">
                        <div className="font-bold truncate">{folder.name}</div>
                        <div className="text-[9px] font-mono opacity-75 truncate">
                          {folder.visibility}
                          {folder.owner_username ? ` · ${folder.owner_username}` : ''}
                        </div>
                      </div>
                    </div>

                    <div className="flex items-center gap-1 shrink-0" onClick={(e) => e.stopPropagation()}>
                      <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-[var(--input-bg)] text-[var(--text-secondary)]">
                        {folder.asset_count ?? 0}
                      </span>
                      {(folder.permissions.can_set_visibility || (!folder.is_system && folder.permissions.can_manage)) && (
                        <button
                          type="button"
                          onClick={() => setFolderModalState({ mode: 'edit', folder })}
                          className="w-6 h-6 rounded flex items-center justify-center hover:bg-[var(--glass-border)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
                          title={t('common.edit', 'Edit')}
                        >
                          <PencilIcon size={12} />
                        </button>
                      )}
                      {folder.permissions.can_delete && !folder.is_system && (
                        <button
                          type="button"
                          onClick={() => handleDeleteFolder(folder)}
                          className="w-6 h-6 rounded flex items-center justify-center hover:bg-red-500/20 text-red-400 cursor-pointer"
                          title={t('common.delete', 'Delete')}
                        >
                          <TrashIcon size={12} />
                        </button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>

            {selectedStorage && (
              <div className="pt-2 border-t border-[var(--glass-border)] text-[10px] font-mono text-[var(--text-secondary)] truncate" title={selectedStorage.path}>
                {selectedStorage.path}
              </div>
            )}
          </aside>

          {/* Main Assets Catalog */}
          <section className="lg:col-span-8 xl:col-span-9 space-y-3">
            {/* Toolbar */}
            <div className="glass-card p-3 border border-[var(--glass-border)] flex flex-wrap items-center justify-between gap-2.5">
              <div className="flex flex-wrap items-center gap-1.5">
                {(['all', 'video', 'audio', 'image'] as const).map((k) => (
                  <button
                    key={k}
                    type="button"
                    onClick={() => {
                      setKindFilter(k);
                      setPage(1);
                    }}
                    className={`px-2.5 py-1 rounded-lg text-[11px] font-bold uppercase tracking-wider border transition-all cursor-pointer ${
                      kindFilter === k
                        ? 'bg-brand-lime/15 text-brand-lime border-brand-lime/40'
                        : 'bg-[var(--input-bg)] text-[var(--text-secondary)] border-[var(--glass-border)] hover:text-[var(--text-primary)]'
                    }`}
                  >
                    {t(`media.kind_${k}`, k === 'all' ? 'All' : k)}
                  </button>
                ))}
              </div>

              <div className="flex flex-wrap items-center gap-2 flex-1 justify-end">
                <div className="flex items-center gap-1 bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-2 py-1">
                  <span className="text-[10px] uppercase font-bold text-[var(--text-secondary)]">
                    {t('media.sortLabel', 'Sort')}:
                  </span>
                  <select
                    value={sortBy}
                    onChange={(e) => {
                      const next = e.target.value as MediaSortBy;
                      setSortBy(next);
                      setPage(1);
                      writeMediaListPrefs({ sortBy: next });
                    }}
                    className="bg-transparent text-xs font-bold text-[var(--text-primary)] outline-none cursor-pointer"
                  >
                    <option value="name">{t('media.sortByName', 'Name')}</option>
                    <option value="date">{t('media.sortByDate', 'Date')}</option>
                    <option value="size">{t('media.sortBySize', 'Size')}</option>
                    <option value="kind">{t('media.sortByKind', 'Type')}</option>
                  </select>
                  <button
                    type="button"
                    onClick={() => {
                      const nextDir: MediaSortDir = sortDir === 'asc' ? 'desc' : 'asc';
                      setSortDir(nextDir);
                      setPage(1);
                      writeMediaListPrefs({ sortDir: nextDir });
                    }}
                    title={
                      sortDir === 'asc'
                        ? t('media.sortAsc', 'Ascending')
                        : t('media.sortDesc', 'Descending')
                    }
                    className="px-1.5 py-0.5 rounded bg-[var(--bg-card)] border border-[var(--glass-border)] text-xs font-mono text-[var(--text-primary)] hover:border-brand-lime/40 cursor-pointer"
                  >
                    {sortDir === 'asc' ? '↑' : '↓'}
                  </button>
                </div>

                <label className="flex items-center gap-1.5 text-[11px] text-[var(--text-secondary)] cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={includeSubfolders}
                    onChange={(e) => {
                      setIncludeSubfolders(e.target.checked);
                      setPage(1);
                    }}
                    className="accent-brand-lime w-3.5 h-3.5 cursor-pointer"
                  />
                  <span>{t('media.includeSubfolders', 'Include subfolders')}</span>
                </label>

                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => {
                    setSearchQuery(e.target.value);
                    setPage(1);
                  }}
                  placeholder={t('media.searchPlaceholder', 'Search filename or notes...')}
                  className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-lg px-3 py-1.5 text-xs text-[var(--text-primary)] focus:border-brand-lime outline-none min-w-[180px]"
                />
              </div>
            </div>

            {/* Assets & Subfolders List */}
            {assets.length === 0 && visibleSubfolders.length === 0 && !(!includeSubfolders && page === 1 && parentFolder) ? (
              <div className="glass-card p-10 text-center space-y-2 border border-[var(--glass-border)]">
                <p className="text-sm font-bold text-[var(--text-primary)]">
                  {t('media.emptyFolderTitle', 'No media assets found')}
                </p>
                <p className="text-xs text-[var(--text-secondary)]">
                  {selectedFolder?.permissions.can_upload
                    ? t('media.emptyFolderHint', 'Upload media files or run a Disk Rescan to index existing files.')
                    : t('media.emptyFolderReadonlyHint', 'No matching media assets in this folder.')}
                </p>
              </div>
            ) : (
              <div className="space-y-2">
                {/* Parent folder shortcut row */}
                {!includeSubfolders && page === 1 && parentFolder && (
                  <div
                    role="button"
                    tabIndex={0}
                    onClick={() => selectFolderAndResetPage(parentFolder.id)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        selectFolderAndResetPage(parentFolder.id);
                      }
                    }}
                    className="glass-card p-3 border border-[var(--glass-border)] hover:border-brand-lime/40 transition-all flex items-center justify-between gap-3 cursor-pointer"
                  >
                    <div className="flex items-center gap-3 min-w-0">
                      <FolderKindIcon isParent size="md" />
                      <div className="min-w-0">
                        <strong className="text-sm font-mono font-bold text-[var(--text-primary)] block truncate">
                          .. ({parentFolder.name})
                        </strong>
                        <span className="text-[11px] text-[var(--text-secondary)]">
                          {t('media.parentFolderUp', 'Return to parent folder')}
                        </span>
                      </div>
                    </div>
                  </div>
                )}

                {/* Direct subfolders */}
                {visibleSubfolders.map((sub) => (
                  <div
                    key={`sub-${sub.id}`}
                    role="button"
                    tabIndex={0}
                    onClick={() => selectFolderAndResetPage(sub.id)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        selectFolderAndResetPage(sub.id);
                      }
                    }}
                    className="glass-card p-3 border border-[var(--glass-border)] hover:border-brand-lime/45 transition-all flex items-center justify-between gap-3 cursor-pointer"
                  >
                    <div className="flex items-center gap-3 min-w-0 flex-1">
                      <FolderKindIcon isOwner={sub.is_owner_folder} size="md" />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2 flex-wrap">
                          <strong className="text-sm font-bold text-[var(--text-primary)] truncate">
                            {sub.name}
                          </strong>
                          <span className="text-[9px] font-black uppercase px-1.5 py-0.5 rounded bg-brand-lime/12 text-brand-lime border border-brand-lime/30">
                            {t('media.subfolderBadge', 'Folder')}
                          </span>
                        </div>
                        <div className="flex items-center gap-2 text-[11px] font-mono text-[var(--text-secondary)]">
                          <span>{sub.visibility}</span>
                          <span>·</span>
                          <span>
                            {t('media.itemsInFolder', '{{count}} item(s)', {
                              count: sub.asset_count ?? 0,
                            })}
                          </span>
                        </div>
                      </div>
                    </div>
                    <span className="text-xs font-mono text-[var(--text-secondary)] px-2">›</span>
                  </div>
                ))}

                {/* Asset rows — click anywhere on card to open preview modal */}
                {assets.map((asset) => {
                  const assetFolder = folders.find((f) => f.id === asset.folder_id) || selectedFolder;
                  const canEditAsset = Boolean(assetFolder?.permissions.can_manage);
                  const canDeleteAsset = Boolean(assetFolder?.permissions.can_delete);
                  const isLocked =
                    asset.status === 'recording' ||
                    asset.status === 'ingesting' ||
                    asset.used_by.some((r) => r.is_running);

                  return (
                    <div
                      key={asset.id}
                      role="button"
                      tabIndex={0}
                      onClick={() => setPreviewAsset(asset)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault();
                          setPreviewAsset(asset);
                        }
                      }}
                      title={t('media.inspectOrPreview', 'Preview & Details')}
                      className="glass-card p-3 border border-[var(--glass-border)] hover:border-brand-lime/45 transition-all flex flex-col md:flex-row md:items-center justify-between gap-3 cursor-pointer"
                    >
                      <div className="min-w-0 flex-1 flex items-center gap-3">
                        <MediaKindThumbnail API={API} asset={asset} size="md" />

                        <div className="min-w-0 flex-1 space-y-1">
                          <div className="flex items-center gap-2 flex-wrap">
                            <strong className="text-sm font-bold text-[var(--text-primary)] truncate">
                              {asset.filename}
                            </strong>
                            {asset.status === 'recording' && (
                              <span className="text-[9px] font-black uppercase px-1.5 py-0.5 rounded bg-red-500/20 text-red-400 border border-red-500/30 animate-pulse">
                                REC
                              </span>
                            )}
                            {asset.status === 'missing' && (
                              <span className="text-[9px] font-black uppercase px-1.5 py-0.5 rounded bg-red-500/15 text-red-400 border border-red-500/30">
                                {t('media.statusMissing', 'Missing')}
                              </span>
                            )}
                            {asset.browser_playable && asset.status === 'ready' && (
                              <span className="text-[9px] font-bold uppercase px-1.5 py-0.5 rounded bg-brand-lime/10 text-brand-lime border border-brand-lime/25">
                                ▶ {t('media.previewReady', 'Preview')}
                              </span>
                            )}
                            {asset.used_by && asset.used_by.length > 0 && (
                              <span className="text-[9px] font-bold uppercase px-1.5 py-0.5 rounded bg-brand-orange/15 text-brand-orange border border-brand-orange/30">
                                🔗 {asset.used_by.length} {t('media.inUse', 'In Use')}
                              </span>
                            )}
                          </div>

                          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] font-mono text-[var(--text-secondary)]">
                            <span>{formatAssetSpecs(asset)}</span>
                            <span>·</span>
                            <span>{formatBytes(asset.size_bytes)}</span>
                            <span>·</span>
                            <span className="truncate max-w-[260px]" title={asset.relative_path}>
                              {asset.relative_path}
                            </span>
                            <span>·</span>
                            <span>{formatDateTime24h(asset.updated_at || asset.created_at)}</span>
                          </div>
                        </div>
                      </div>

                      <div
                        className="flex items-center gap-2 shrink-0"
                        onClick={(e) => e.stopPropagation()}
                      >
                        {asset.status !== 'missing' && (
                          <a
                            href={`${API}/api/media/assets/${asset.id}/download`}
                            className="px-2.5 py-1.5 rounded-lg bg-[var(--input-bg)] hover:border-brand-lime/40 border border-[var(--glass-border)] text-xs font-bold text-[var(--text-primary)]"
                            title={t('media.downloadFile', 'Download File')}
                          >
                            ⬇
                          </a>
                        )}

                        {canEditAsset && (
                          <button
                            type="button"
                            onClick={() => setEditingAsset(asset)}
                            className="w-8 h-8 rounded-lg bg-[var(--input-bg)] hover:border-brand-lime/40 border border-[var(--glass-border)] flex items-center justify-center text-[var(--text-primary)] cursor-pointer"
                            title={t('common.edit', 'Edit / Move')}
                          >
                            <PencilIcon size={13} />
                          </button>
                        )}

                        {canDeleteAsset && (
                          <button
                            type="button"
                            disabled={isLocked}
                            onClick={() => handleDeleteAsset(asset)}
                            className="w-8 h-8 rounded-lg bg-red-500/10 hover:bg-red-500/20 text-red-400 border border-red-500/25 flex items-center justify-center disabled:opacity-35 disabled:cursor-not-allowed cursor-pointer"
                            title={t('common.delete', 'Delete')}
                          >
                            <TrashIcon size={13} />
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}

                {totalAssets > 0 && (
                  <MediaPaginationBar
                    page={page}
                    pageSize={pageSize}
                    total={totalAssets}
                    onPageChange={setPage}
                    onPageSizeChange={(nextSize) => {
                      setPageSize(nextSize);
                      setPage(1);
                      writeMediaListPrefs({ pageSize: nextSize });
                    }}
                  />
                )}
              </div>
            )}
          </section>
        </div>
      )}

      {/* Modals */}
      {previewAsset && (
        <MediaPreviewModal
          API={API}
          asset={previewAsset}
          onClose={() => setPreviewAsset(null)}
        />
      )}

      {showUploadModal && selectedStorageId !== null && selectedFolder && (
        <MediaUploadModal
          API={API}
          storageId={selectedStorageId}
          folder={selectedFolder}
          onClose={() => setShowUploadModal(false)}
          onUploaded={() => {
            void refreshView(selectedStorageId);
          }}
        />
      )}

      {folderModalState && selectedStorageId !== null && (
        <MediaFolderModal
          mode={folderModalState.mode}
          parentFolder={folderModalState.parent}
          folder={folderModalState.folder}
          onClose={() => setFolderModalState(null)}
          onSubmit={async (data) => {
            if (folderModalState.mode === 'create') {
              const res = await fetch(`${API}/api/media/folders`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                  storage_id: selectedStorageId,
                  parent_id: folderModalState.parent?.id ?? null,
                  name: data.name,
                  visibility: data.visibility,
                }),
              });
              if (!res.ok) {
                const errData = await res.json().catch(() => ({}));
                throw new Error(errData.detail || 'Failed creating folder');
              }
              const created: MediaFolderItem = await res.json();
              setFolderModalState(null);
              await refreshView(selectedStorageId, { preferredFolderId: created.id });
            } else if (folderModalState.folder) {
              const res = await fetch(`${API}/api/media/folders/${folderModalState.folder.id}`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(data),
              });
              if (!res.ok) {
                const errData = await res.json().catch(() => ({}));
                throw new Error(errData.detail || 'Failed updating folder');
              }
              setFolderModalState(null);
              await refreshView(selectedStorageId);
            }
          }}
        />
      )}

      {editingAsset && (
        <MediaAssetEditModal
          asset={editingAsset}
          writableFolders={writableFolders}
          onClose={() => setEditingAsset(null)}
          onSubmit={async (data) => {
            const res = await fetch(`${API}/api/media/assets/${editingAsset.id}`, {
              method: 'PATCH',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify(data),
            });
            if (!res.ok) {
              const errData = await res.json().catch(() => ({}));
              throw new Error(errData.detail || 'Failed updating media asset');
            }
            setEditingAsset(null);
            await refreshView(selectedStorageId);
          }}
        />
      )}
    </div>
  );
};
