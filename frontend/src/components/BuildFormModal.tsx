import { useState, useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import type { BuildProfile } from './BuildProfileCard'
import { SearchableSelect } from './common/SearchableSelect'
import { evaluateNvencTagCompatibility, findHighestCompatibleNvencTag } from '../utils/forgeHwHelpers'

interface BuildFormModalProps {
  editBuild: BuildProfile | null
  cloneBuild?: BuildProfile | null
  onClose: () => void
  onSubmit: (data: BuildFormData) => void
  buildDeps: any
  onOpenSdksModal?: () => void
  initialSoftwareType?: 'ffmpeg' | 'icecast2' | 'decklink_tools' | 'pipewire' | string
}

export interface BuildFormData {
  name: string
  ffmpeg_version: string
  srt_version: string | null
  build_options: Record<string, boolean>
  sdk_paths: Record<string, string>
  auto_clean: boolean
  storage_id: number | null
  software_type?: string
}

const API_BASE = '';

export default function BuildFormModal({ editBuild, cloneBuild = null, onClose, onSubmit, buildDeps, onOpenSdksModal, initialSoftwareType }: BuildFormModalProps) {
  const { t } = useTranslation()
  const templateBuild = editBuild || cloneBuild || null
  const isEditing = editBuild !== null
  const isCloning = !isEditing && cloneBuild !== null
  const defaultSoftwareType = templateBuild?.software_type || initialSoftwareType || 'ffmpeg'
  const [softwareType] = useState(defaultSoftwareType)
  const [name, setName] = useState(templateBuild?.name || (
    defaultSoftwareType === 'decklink_tools' ? 'DeckLink Tools (Production)' :
    defaultSoftwareType === 'icecast2' ? 'Icecast Server (Production)' :
    defaultSoftwareType === 'pipewire' ? t('forge.pipewireProfileDefault', 'PipeWire Standard (Meson/Ninja)') : ''
  ))
  const [ffmpegVersion, setFfmpegVersion] = useState(templateBuild?.ffmpeg_version || templateBuild?.version_tag || (
    defaultSoftwareType === 'decklink_tools' ? '1.0.0' :
    defaultSoftwareType === 'icecast2' ? '2.4.4' :
    defaultSoftwareType === 'pipewire' ? '1.6.9' : ''
  ))
  const [srtVersion, setSrtVersion] = useState(templateBuild?.srt_version || (templateBuild?.build_options as any)?.srt_version || '')
  const [autoClean, setAutoClean] = useState(templateBuild?.auto_clean || false)
  const [activeTab, setActiveTab] = useState<'general' | 'gpu' | 'sdks'>('general')
  const [storages, setStorages] = useState<{ id: number; name: string; path: string; type: string }[]>([])
  const [storageId, setStorageId] = useState<number | null>(templateBuild?.storage_id || null)
  const [softwareTags, setSoftwareTags] = useState<string[]>([])

  const [options, setOptions] = useState<Record<string, any>>(templateBuild?.build_options ? { ...templateBuild.build_options } : { 
    libsrt: true, 
    vaapi: false, 
    ndi: false,
    decklink: false,
    decklink_tools: false,
    nvenc: false,
    cuda_filters: false,
    whip: false
  })
  
  const [sdkPaths, setSdkPaths] = useState<Record<string, string>>(templateBuild?.sdk_paths ? { ...templateBuild.sdk_paths } : { 
    decklink: '', 
    ndi: '',
    ndi_patch_file: '',
    nvenc_headers: 'auto'
  })

  const [srtTags, setSrtTags] = useState<string[]>([])
  const [nvencTags, setNvencTags] = useState<string[]>([])
  const [hostCapabilities, setHostCapabilities] = useState<any>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)

  // Installed SDKs from inventory
  const [installedSdks, setInstalledSdks] = useState<any[]>([])

  // Dynamic Patch list
  interface PatchItem {
    filename: string;
    display_name: string;
    ffmpeg_version_major: string;
    source: string;
  }
  const [patches, setPatches] = useState<PatchItem[]>([])
  const [uploadingPatch, setUploadingPatch] = useState(false)
  const [uploadPatchError, setUploadPatchError] = useState('')
  const [showAddPatchForm, setShowAddPatchForm] = useState(false)
  const [newPatchDisplayName, setNewPatchDisplayName] = useState('')
  const [newPatchFfmpegVersion, setNewPatchFfmpegVersion] = useState('7')
  const [selectedPatchFile, setSelectedPatchFile] = useState<File | null>(null)

  // Ref for patch file input
  const patchInputRef = useRef<HTMLInputElement>(null)

  const decklinkSdks = installedSdks.filter((s: any) => s.sdk_type === 'decklink')
  const ndiSdks = installedSdks.filter((s: any) => s.sdk_type === 'ndi')

  const fetchPatches = async () => {
    try {
      const res = await fetch(`${API_BASE}/system/patches`)
      if (res.ok) {
        const data = await res.json()
        if (Array.isArray(data)) {
          setPatches(data)
        }
      }
    } catch (err) {
      console.error('Failed to fetch patches:', err)
    }
  }

  const fetchStorages = async () => {
    try {
      const res = await fetch(`${API_BASE}/settings/storages`)
      if (res.ok) {
        const data = await res.json()
        if (Array.isArray(data)) {
          const buildStorages = data.filter((s: any) => s.type === 'build' || s.type === 'builds')
          setStorages(buildStorages)
        }
      }
    } catch (err) {
      console.error('Failed to fetch build storages:', err)
    }
  }

  const fetchInstalledSdks = async () => {
    try {
      const res = await fetch(`${API_BASE}/sdks`)
      if (res.ok) {
        const data = await res.json()
        setInstalledSdks(data)
      }
    } catch (err) {
      console.error('Failed to fetch installed SDKs:', err)
    }
  }

  useEffect(() => {
    if (!isEditing && !isCloning && installedSdks.length > 0) {
      const dSdks = installedSdks.filter((s: any) => s.sdk_type === 'decklink')
      const nSdks = installedSdks.filter((s: any) => s.sdk_type === 'ndi')
      setSdkPaths(prev => ({
        ...prev,
        decklink: prev.decklink || (dSdks.length > 0 ? dSdks[0].version : ''),
        ndi: prev.ndi || (nSdks.length > 0 ? nSdks[0].version : ''),
      }))
    }
  }, [installedSdks, isEditing, isCloning])

  useEffect(() => {
    const fetchTags = async () => {
      try {
        if (softwareType === 'ffmpeg') {
          const [ffRes, srtRes, nvencRes, capsRes] = await Promise.all([
            fetch(`${API_BASE}/builds/tags/ffmpeg`),
            fetch(`${API_BASE}/builds/tags/srt`),
            fetch(`${API_BASE}/builds/tags/nvenc`),
            fetch(`${API_BASE}/system/capabilities`).catch(() => null),
          ])
          const ffData = await ffRes.json()
          const srtData = await srtRes.json()
          const nvencData = await nvencRes.json()
          const capsData = capsRes && capsRes.ok ? await capsRes.json().catch(() => null) : null
          setSoftwareTags(ffData.tags || [])
          setSrtTags(srtData.tags || [])
          setNvencTags(nvencData.tags || [])
          if (capsData) setHostCapabilities(capsData)

          if (!isEditing) {
            if (ffData.tags?.length > 0 && !ffmpegVersion) setFfmpegVersion(ffData.tags[0])
            if (srtData.tags?.length > 0 && !srtVersion) setSrtVersion(srtData.tags[0])
          }

          if (nvencData.tags?.length > 0) {
            const hostCompatTag = !isEditing && !isCloning && capsData?.nvenc?.api_version
              ? findHighestCompatibleNvencTag(nvencData.tags, capsData.nvenc.api_version)
              : null
            setSdkPaths(prev => {
              const currentVal = prev.nvenc_headers
              if (!currentVal || currentVal === 'auto') {
                return { ...prev, nvenc_headers: hostCompatTag || nvencData.tags[0] }
              }
              return prev
            })
          }
        } else {
          const res = await fetch(`${API_BASE}/builds/tags/${softwareType}`)
          const data = await res.json()
          setSoftwareTags(data.tags || [])
          if (!isEditing && !ffmpegVersion && data.tags?.length > 0) {
            setFfmpegVersion(data.tags[0])
          }
        }
      } catch (err) {
        console.error('Failed to load tags:', err)
      }
    }
    fetchTags()
  }, [softwareType])

  useEffect(() => {
    fetchInstalledSdks()
    fetchPatches()
    fetchStorages()
  }, [])

  const handlePatchUpload = async () => {
    if (!selectedPatchFile) return
    setUploadingPatch(true)
    setUploadPatchError('')
    
    const formData = new FormData()
    formData.append('file', selectedPatchFile)
    formData.append('display_name', newPatchDisplayName || selectedPatchFile.name)
    formData.append('ffmpeg_version_major', newPatchFfmpegVersion)
    
    try {
      const res = await fetch(`${API_BASE}/system/patches/upload`, {
        method: 'POST',
        body: formData
      })
      if (!res.ok) {
        const errData = await res.json()
        throw new Error(errData.detail || 'Upload failed')
      }
      const data = await res.json()
      await fetchPatches()
      setSdkPaths(prev => ({ ...prev, ndi_patch_file: data.patch.filename }))
      setSelectedPatchFile(null)
      setNewPatchDisplayName('')
      setShowAddPatchForm(false)
    } catch (err: any) {
      console.error('Failed to upload patch:', err)
      setUploadPatchError(err.message || 'Upload failed')
    } finally {
      setUploadingPatch(false)
    }
  }

  const handleSubmit = async () => {
    if (!name.trim() || !ffmpegVersion) return
    setIsSubmitting(true)
    
    // Clean paths object based on enabled options
    const finalSdkPaths: Record<string, string> = {}
    if (softwareType === 'ffmpeg') {
      if (options.decklink && sdkPaths.decklink) {
        finalSdkPaths.decklink = sdkPaths.decklink
      }
      if (options.ndi && sdkPaths.ndi) {
        finalSdkPaths.ndi = sdkPaths.ndi
        if (sdkPaths.ndi_patch_file) {
          finalSdkPaths.ndi_patch_file = sdkPaths.ndi_patch_file
        }
      }
      if (options.nvenc && sdkPaths.nvenc_headers) {
        finalSdkPaths.nvenc_headers = sdkPaths.nvenc_headers
      }
      if (options.vaapi && sdkPaths.vaapi) {
        finalSdkPaths.vaapi = sdkPaths.vaapi
      }
    } else if (softwareType === 'decklink_tools') {
      if (sdkPaths.decklink) {
        finalSdkPaths.decklink = sdkPaths.decklink
      } else if (decklinkSdks.length > 0) {
        finalSdkPaths.decklink = decklinkSdks[0].version
      }
    }

    const finalOptions: Record<string, any> = softwareType === 'ffmpeg' ? { ...options } : {}
    const targetSrtVersion = softwareType === 'ffmpeg' && options.libsrt ? srtVersion || null : null
    if (softwareType === 'ffmpeg') {
      if (options.libsrt && targetSrtVersion) {
        finalOptions.srt_version = targetSrtVersion
      } else {
        delete finalOptions.srt_version
      }
    }

    await onSubmit({
      name: name.trim(),
      ffmpeg_version: ffmpegVersion,
      srt_version: targetSrtVersion,
      build_options: finalOptions,
      sdk_paths: finalSdkPaths,
      auto_clean: autoClean,
      storage_id: storageId,
      software_type: softwareType,
    } as any)
    setIsSubmitting(false)
  }

  const isPipewireSub1 = softwareType === 'pipewire' && (() => {
    const match = ffmpegVersion.trim().match(/^v?(\d+)\.(\d+)/);
    return match ? Number(match[1]) < 1 : false;
  })();

  const isValid = name.trim().length > 0 && 
                  ffmpegVersion.length > 0 && 
                  !isPipewireSub1 &&
                  (softwareType === 'decklink_tools' ? (decklinkSdks.length > 0 && (!!sdkPaths.decklink || decklinkSdks.length > 0)) :
                   softwareType !== 'ffmpeg' || (
                    (!options.decklink || !!sdkPaths.decklink) && 
                    (!options.ndi || !!sdkPaths.ndi) &&
                    (!options.nvenc || !!sdkPaths.nvenc_headers) &&
                    (!options.libsrt || !!srtVersion)
                  ))

  return (
    <div className="fixed inset-0 bg-black/80 backdrop-blur-md flex items-center justify-center p-4 z-50 animate-in fade-in duration-300">
      <div className="glass-card w-full max-w-2xl border border-white/10 shadow-2xl rounded-2xl overflow-hidden flex flex-col max-h-[90vh]">
        
        {/* Header - Sticky */}
        <div className="flex justify-between items-center px-4 py-3 border-b border-white/10 bg-white/5">
          <h3 className="text-sm font-bold tracking-wide">
            {isEditing
              ? t('forge.editProfile', 'EDIT PROFILE')
              : isCloning
                ? t('forge.cloneProfile', 'CLONE PROFILE')
                : t('forge.newBuildProfile', 'NEW BUILD PROFILE')}
          </h3>
          <button onClick={onClose}
            className="w-6 h-6 flex items-center justify-center rounded-full hover:bg-white/10 transition-colors text-text-secondary hover:text-white text-xs">✕</button>
        </div>

        {/* Navigation Tabs */}
        <div className="flex gap-1 px-4 py-2 border-b border-white/10 bg-white/5 shrink-0">
          {[
            { id: 'general', label: t('form.sections.general', 'General') },
            ...(softwareType === 'ffmpeg' ? [
              { id: 'gpu', label: t('forge.gpuAcceleration', 'GPU Acceleration') },
              { id: 'sdks', label: t('forge.sdksAndProtocols', 'SDKs & Protocols') },
            ] : []),
          ].map(tab => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id as any)}
              className={`flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs font-bold uppercase tracking-wider transition-all ${
                activeTab === tab.id
                  ? 'bg-brand-lime/15 text-brand-lime border border-brand-lime/30 shadow-sm'
                  : 'text-text-secondary hover:bg-[var(--input-bg)] hover:text-[var(--text-primary)] border border-transparent'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        {/* Content - Scrollable */}
        <div className="p-4 overflow-y-auto custom-scrollbar space-y-4 max-h-[60vh]">
          
          {activeTab === 'general' && (
            <div className="space-y-4 animate-in fade-in duration-200">
              {/* DeckLink SDK Selector for DeckLink Tools */}
              {softwareType === 'decklink_tools' && (
                <div className="p-3 bg-white/5 rounded-xl border border-brand-orange/30 space-y-2">
                  <div className="flex items-center justify-between">
                    <label className="text-[10px] font-bold text-brand-orange uppercase tracking-wider">
                      {t('forge.targetDecklinkSdk', 'Target DeckLink SDK')}
                    </label>
                    {onOpenSdksModal && (
                      <button
                        type="button"
                        onClick={onOpenSdksModal}
                        className="text-[10px] font-bold text-text-secondary hover:text-brand-orange transition-colors"
                      >
                        ⚙️ {t('sdks.manageSdks', 'Manage SDKs')}
                      </button>
                    )}
                  </div>
                  {decklinkSdks.length > 0 ? (
                    <SearchableSelect
                      searchable={decklinkSdks.length > 6}
                      value={sdkPaths.decklink || (decklinkSdks[0]?.version || '')}
                      onChange={val => setSdkPaths({ ...sdkPaths, decklink: val })}
                      buttonClassName="font-mono font-bold"
                      options={decklinkSdks.map((sdk: any) => ({
                        value: sdk.version,
                        label: `Blackmagic DeckLink SDK v${sdk.version} (${sdk.path})`,
                      }))}
                    />
                  ) : (
                    <div className="p-2 bg-red-500/10 border border-red-500/30 rounded-lg text-xs text-red-400 font-bold flex items-center justify-between">
                      <span>⚠️ {t('forge.noDecklinkSdkUploaded', 'No DeckLink SDK uploaded yet.')}</span>
                      {onOpenSdksModal && (
                        <button
                          type="button"
                          onClick={onOpenSdksModal}
                          className="px-2 py-1 bg-brand-orange text-black rounded font-black text-[10px]"
                        >
                          {t('sdks.uploadSdk', 'Upload SDK')}
                        </button>
                      )}
                    </div>
                  )}
                </div>
              )}

              {/* Identity & Core Version */}
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="text-[9px] text-text-secondary uppercase tracking-widest mb-1 block font-bold">{t('forge.profileName', 'Profile Name')}</label>
                  <input
                    type="text"
                    placeholder="e.g. Production 12G"
                    className="w-full bg-white/5 border border-white/10 rounded-lg p-2 text-xs focus:border-brand-orange outline-none text-[var(--text-primary)]"
                    value={name}
                    onChange={e => setName(e.target.value)}
                  />
                </div>
                {softwareType === 'decklink_tools' ? (
                  <div>
                    <label className="text-[9px] text-text-secondary uppercase tracking-widest mb-1 block font-bold">
                      {t('forge.softwareType', 'Software Type')}
                    </label>
                    <div className="w-full bg-white/5 border border-white/10 rounded-lg p-2 text-xs font-mono text-text-secondary flex items-center justify-between">
                      <span className="font-bold text-[var(--text-primary)]">decklink-ctl v1.0.1</span>
                      <span className="text-[9px] bg-brand-orange/20 text-brand-orange px-1.5 py-0.5 rounded font-bold">
                        {t('forge.internalToolSource', 'Internal Source Engine')}
                      </span>
                    </div>
                  </div>
                ) : softwareTags.length > 0 ? (
                  <div>
                    <label className="text-[9px] text-text-secondary uppercase tracking-widest mb-1 block font-bold">
                      {softwareType === 'ffmpeg' ? t('forge.ffmpegTag', 'FFmpeg Tag') : t('forge.versionTag', 'Version Tag')}
                    </label>
                    <SearchableSelect
                      searchable={true}
                      value={ffmpegVersion}
                      onChange={val => setFfmpegVersion(val)}
                      buttonClassName="font-mono"
                      options={[
                        ...(ffmpegVersion && !softwareTags.includes(ffmpegVersion)
                          ? [{ value: ffmpegVersion, label: ffmpegVersion }]
                          : []),
                        ...softwareTags.map(tag => ({ value: tag, label: tag })),
                      ]}
                    />
                  </div>
                ) : (
                  <div>
                    <label className="text-[9px] text-text-secondary uppercase tracking-widest mb-1 block font-bold">
                      {softwareType === 'ffmpeg' ? t('forge.ffmpegTag', 'FFmpeg Tag') : t('forge.versionTag', 'Version Tag')}
                    </label>
                    <input
                      type="text"
                      placeholder={softwareType === 'icecast2' ? '2.4.4' : softwareType === 'pipewire' ? '1.6.9' : '6.1.1'}
                      className="w-full bg-white/5 border border-white/10 rounded-lg p-2 text-xs focus:border-brand-orange outline-none text-[var(--text-primary)]"
                      value={ffmpegVersion}
                      onChange={e => setFfmpegVersion(e.target.value)}
                    />
                    {isPipewireSub1 && (
                      <p className="text-[10px] text-red-400 font-semibold mt-1 flex items-center gap-1">
                        <span>⚠️</span>
                        <span>{t('forge.pipewireVersionTooOld', 'PipeWire < 1.0.0 is not supported. ffmpeg-gui requires PipeWire >= 1.0.0 for AES67 modular RTP/SAP architecture.')}</span>
                      </p>
                    )}
                  </div>
                )}
              </div>

              {/* PipeWire Architecture Info Card */}
              {softwareType === 'pipewire' && (
                <div className="p-3 bg-purple-500/10 border border-purple-500/30 rounded-xl space-y-1.5 animate-in fade-in duration-200">
                  <div className="flex items-center gap-2">
                    <span className="text-xs">⚡</span>
                    <span className="text-xs font-bold text-purple-600 dark:text-purple-400 uppercase tracking-wider">
                      {t('forge.pipewireOption', 'PipeWire Audio')}
                    </span>
                    <span className="px-2 py-0.5 rounded bg-purple-500/20 text-purple-400 border border-purple-500/30 text-[9px] font-mono font-bold">
                      {t('forge.pipewireMinVersionBadge', 'Requires >= 1.0.0')}
                    </span>
                  </div>
                  <p className="text-[10px] text-[var(--text-secondary)] leading-relaxed">
                    {t('forge.pipewireInfo', 'PipeWire is built using Meson/Ninja with native ALSA, D-Bus, and udev hardware support.')}{' '}
                    {t('forge.pipewireModularNotice', 'Versions >= 1.0.0 decouple RTP streaming and SAP announcement modules for broadcast-grade AES67.')}
                  </p>
                </div>
              )}

              {/* Build Storage Selector */}
              <div>
                <label className="text-[9px] text-text-secondary uppercase tracking-widest mb-1 block font-bold">{t('forge.buildStorage', 'Build Storage')}</label>
                <SearchableSelect
                  searchable={storages.length > 6}
                  value={storageId ? String(storageId) : ''}
                  onChange={val => setStorageId(val ? Number(val) : null)}
                  options={[
                    { value: '', label: t('forge.defaultBuildStorage', 'Default (Default Build Storage)') },
                    ...storages.map(s => ({
                      value: String(s.id),
                      label: `${s.name} (${s.path})`,
                    })),
                  ]}
                />
              </div>

              {/* Auto Clean Option */}
              <div className="p-2 bg-white/5 rounded-lg border border-white/5">
                <div className="flex items-center justify-between">
                  <div className="flex flex-col">
                    <span className="text-xs font-bold text-brand-orange">{t('forge.autoClean', 'Automatic Post-compilation Cleanup')}</span>
                    <span className="text-[9px] text-text-secondary leading-tight mt-0.5">
                      {t('forge.autoCleanDesc', 'Deletes source code directory (src/) after build, keeping compiled binaries.')}
                    </span>
                  </div>
                  <input type="checkbox" className="w-3.5 h-3.5 accent-brand-orange" checked={autoClean} onChange={e => setAutoClean(e.target.checked)} />
                </div>
              </div>
            </div>
          )}

          {activeTab === 'gpu' && (
            <div className="space-y-3 animate-in fade-in duration-200">
              <label className="text-[9px] text-text-secondary uppercase tracking-widest block font-bold">{t('forge.hwAccelTitle', 'Hardware Acceleration (GPU)')}</label>
              
              <div className="grid grid-cols-1 gap-2.5">
                {/* VAAPI */}
                <div className={`p-2.5 bg-white/5 rounded-lg border ${options.vaapi ? 'border-brand-orange/40' : 'border-white/5'}`}>
                  <div className="flex items-center justify-between mb-1">
                    <span className="text-xs font-bold">{t('forge.vaapiAccel', 'VAAPI HW Accel')}</span>
                    <input type="checkbox" className="w-3.5 h-3.5 accent-brand-orange" checked={options.vaapi} onChange={e => setOptions({...options, vaapi: e.target.checked})} />
                  </div>
                  <p className="text-[9px] text-text-secondary leading-tight mb-1.5">{t('forge.vaapiDesc', 'Intel/AMD GPU encoding.')}</p>
                  {options.vaapi && hostCapabilities?.vaapi && (
                    hostCapabilities.vaapi.available ? (
                      <div className="bg-emerald-500/10 border border-emerald-500/20 text-emerald-400 text-[9px] p-1.5 rounded-lg leading-snug mb-1.5">
                        ✓ {t('forge.hostVaapiReady', {
                          node: hostCapabilities.vaapi.render_node || '/dev/dri/renderD*',
                          version: hostCapabilities.vaapi.vaapi_version || hostCapabilities.vaapi.libva_version || 'VAAPI',
                          defaultValue: 'Host VAAPI ready: {{node}} ({{version}})',
                        })}
                      </div>
                    ) : (
                      <div className="bg-brand-orange/10 border border-brand-orange/25 text-brand-orange text-[9px] p-1.5 rounded-lg leading-snug mb-1.5">
                        ⚠️ {t('forge.hostVaapiMissing', 'No Intel/AMD VAAPI render node detected on this host — binary will still compile, but VAAPI runtime tests/streams on this machine will fail.')}
                      </div>
                    )
                  )}
                  {options.vaapi && (buildDeps?.dependencies?.libva?.installed === false || buildDeps?.dependencies?.libdrm?.installed === false) && (
                    <div className="bg-brand-orange/10 border border-brand-orange/20 text-brand-orange text-[9px] p-1.5 rounded-lg leading-snug font-bold">
                      ⚠️ {t('forge.vaapiDepsWarning', 'Missing VAAPI dependencies (libva/libdrm).')}
                    </div>
                  )}
                </div>

                {/* NVENC */}
                <div className={`p-2.5 bg-white/5 rounded-lg border ${options.nvenc ? 'border-brand-orange/40' : 'border-white/5'}`}>
                  <div className="flex items-center justify-between mb-1">
                    <div className="flex flex-col">
                      <span className="text-xs font-bold">{t('forge.nvencAccel', 'NVIDIA NVENC (GPU Acceleration)')}</span>
                      <span className="text-[9px] text-text-secondary leading-tight mt-0.5">
                        {t('forge.nvencDesc', 'Automatic download and registration of ffnvcodec headers from GitHub.')}
                      </span>
                    </div>
                    <input 
                      type="checkbox" 
                      className="w-3.5 h-3.5 accent-brand-orange" 
                      checked={options.nvenc} 
                      onChange={e => {
                        const checked = e.target.checked;
                        setOptions({
                          ...options,
                          nvenc: checked,
                          cuda_filters: checked ? options.cuda_filters : false
                        });
                      }} 
                    />
                  </div>
                  {options.nvenc && (
                    <div className="space-y-1.5 mt-1.5 pt-1.5 border-t border-white/5 animate-in slide-in-from-top-2 duration-300">
                      <label className="text-[8px] text-text-secondary uppercase tracking-widest block font-bold">{t('forge.ffnvcodecHeaders', 'ffnvcodec headers (SDK Version)')}</label>
                      <SearchableSelect
                        searchable={true}
                        value={sdkPaths.nvenc_headers || ''}
                        onChange={val => setSdkPaths({ ...sdkPaths, nvenc_headers: val })}
                        buttonClassName="p-1.5 font-mono"
                        options={[
                          ...(sdkPaths.nvenc_headers && !nvencTags.includes(sdkPaths.nvenc_headers)
                            ? [{ value: sdkPaths.nvenc_headers, label: sdkPaths.nvenc_headers }]
                            : []),
                          ...nvencTags.map(tag => ({ value: tag, label: tag })),
                        ]}
                      />

                      {hostCapabilities?.nvenc && (
                        hostCapabilities.nvenc.available ? (() => {
                          const compat = evaluateNvencTagCompatibility(
                            sdkPaths.nvenc_headers,
                            hostCapabilities.nvenc.api_version,
                            nvencTags
                          );
                          return (
                            <div className="space-y-1.5 pt-0.5">
                              <div className="bg-emerald-500/10 border border-emerald-500/20 text-emerald-400 text-[9px] p-1.5 rounded-lg leading-snug">
                                ✓ {t('forge.hostNvencReady', {
                                  gpu: hostCapabilities.nvenc.gpu_name || 'NVIDIA GPU',
                                  driver: hostCapabilities.nvenc.driver_version || '-',
                                  api: hostCapabilities.nvenc.api_version || '?',
                                  defaultValue: 'Host GPU: {{gpu}} · Driver {{driver}} · NVENC API {{api}}',
                                })}
                              </div>
                              {compat.status === 'incompatible' && (
                                <div className="bg-brand-orange/10 border border-brand-orange/30 text-brand-orange text-[9px] p-2 rounded-lg leading-snug flex items-center justify-between gap-2">
                                  <span>
                                    ⚠️ {t('forge.nvencApiMismatchWarning', {
                                      tag: sdkPaths.nvenc_headers,
                                      required: compat.selectedApi,
                                      host: compat.hostApi,
                                      defaultValue: 'SDK {{tag}} requires NVENC API {{required}}, but the host driver supports up to {{host}}. Compilation will succeed, yet NVENC will fail at runtime.',
                                    })}
                                  </span>
                                  <button
                                    type="button"
                                    onClick={() => setSdkPaths({ ...sdkPaths, nvenc_headers: compat.recommendedTag || 'auto' })}
                                    className="px-2 py-1 rounded bg-brand-orange/20 hover:bg-brand-orange/30 border border-brand-orange/40 font-bold uppercase tracking-wider shrink-0 cursor-pointer"
                                  >
                                    {t('forge.useCompatibleTag', {
                                      tag: compat.recommendedTag || 'auto',
                                      defaultValue: 'Use {{tag}}',
                                    })}
                                  </button>
                                </div>
                              )}
                            </div>
                          );
                        })() : hostCapabilities.nvenc.hardware_detected ? (
                          <div className="bg-brand-orange/10 border border-brand-orange/25 text-brand-orange text-[9px] p-1.5 rounded-lg leading-snug">
                            ⚠️ {t('forge.hostNvencRuntimeMissing', {
                              gpu: hostCapabilities.nvenc.gpu_name || 'NVIDIA GPU',
                              details: hostCapabilities.nvenc.details || 'libcuda1 / libnvidia-encode1',
                              defaultValue: '{{gpu}} detected, but NVENC runtime libraries are missing: {{details}}',
                            })}
                          </div>
                        ) : (
                          <div className="bg-brand-orange/10 border border-brand-orange/25 text-brand-orange text-[9px] p-1.5 rounded-lg leading-snug">
                            ⚠️ {t('forge.hostNvencMissing', 'No NVIDIA GPU detected on this host — binary will still compile, but NVENC runtime tests/streams on this machine will fail.')}
                          </div>
                        )
                      )}

                      {/* Indented NVIDIA CUDA Filters Checkbox */}
                      <div className="pt-1.5 mt-1.5 border-t border-white/5 space-y-1.5 pl-3">
                        <div className="flex items-center justify-between">
                          <div className="flex flex-col">
                            <span className="text-xs font-semibold">{t('forge.cudaFilters', 'NVIDIA CUDA Filters (yadif_cuda, scale_npp)')}</span>
                            <span className="text-[9px] text-text-secondary leading-tight mt-0.5">
                              {t('forge.cudaFiltersDesc', 'Enables hardware-accelerated filter processing in VRAM.')}
                            </span>
                          </div>
                          <input 
                            type="checkbox" 
                            className="w-3.5 h-3.5 accent-brand-orange" 
                            checked={options.cuda_filters} 
                            onChange={e => setOptions({...options, cuda_filters: e.target.checked})} 
                          />
                        </div>
                        {options.cuda_filters && (buildDeps?.dependencies?.clang?.installed === false || buildDeps?.dependencies?.['nvidia-cuda-dev']?.installed === false) && (
                          <div className="bg-brand-orange/10 border border-brand-orange/20 text-brand-orange text-[9px] p-1.5 rounded-lg leading-snug font-bold">
                            ⚠️ {t('forge.cudaDepsWarning', 'Missing CUDA Filters dependencies:')}
                            {buildDeps?.dependencies?.clang?.installed === false && ' [clang]'}
                            {buildDeps?.dependencies?.['nvidia-cuda-dev']?.installed === false && ' [nvidia-cuda-dev (npp.h)]'}.
                          </div>
                        )}
                      </div>
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}

          {activeTab === 'sdks' && (
            <div className="space-y-3 animate-in fade-in duration-200">
              <label className="text-[9px] text-text-secondary uppercase tracking-widest block font-bold">{t('forge.thirdPartySdks', 'Third Party SDKs & Protocols')}</label>
              
              <div className="space-y-3">
                {/* LibSRT - Combined */}
                <div className={`p-2.5 bg-white/5 rounded-lg border ${options.libsrt ? 'border-brand-orange/40' : 'border-white/5'} transition-all`}>
                  <div className="flex items-center justify-between mb-1.5">
                    <span className="text-xs font-bold">{t('forge.libsrtSupport', 'LibSRT Support')}</span>
                    <input
                      type="checkbox"
                      className="w-3.5 h-3.5 accent-brand-orange"
                      checked={options.libsrt}
                      onChange={e => {
                        const isChecked = e.target.checked
                        setOptions(prev => {
                          const next: Record<string, any> = { ...prev, libsrt: isChecked }
                          if (!isChecked) {
                            delete next.srt_version
                          } else if (srtVersion) {
                            next.srt_version = srtVersion
                          }
                          return next
                        })
                      }}
                    />
                  </div>
                  {options.libsrt && (
                    <div className="space-y-1.5">
                      <SearchableSelect
                        searchable={true}
                        value={srtVersion || ''}
                        onChange={newVer => {
                          setSrtVersion(newVer)
                          setOptions(prev => ({ ...prev, srt_version: newVer }))
                        }}
                        buttonClassName="p-1.5 font-mono"
                        options={[
                          ...(srtVersion && !srtTags.includes(srtVersion)
                            ? [{ value: srtVersion, label: srtVersion }]
                            : []),
                          ...srtTags.map(tag => ({ value: tag, label: tag })),
                        ]}
                      />
                    </div>
                  )}
                </div>

                {/* WebRTC WHIP */}
                <div className={`p-2.5 bg-white/5 rounded-lg border ${options.whip ? 'border-brand-orange/40' : 'border-white/5'} transition-all`}>
                  <div className="flex items-center justify-between mb-1.5">
                    <span className="text-xs font-bold">{t('forge.whipSupport', 'WebRTC WHIP Support')}</span>
                    <input type="checkbox" className="w-3.5 h-3.5 accent-brand-orange" checked={options.whip} onChange={e => setOptions({...options, whip: e.target.checked})} />
                  </div>
                  {options.whip && (
                    <div className="space-y-1.5 mt-1 animate-in slide-in-from-top-2 duration-300">
                      <p className="text-[10px] text-text-secondary leading-snug">
                        {t('forge.whipDesc', 'Enables native WHIP muxer for real-time streaming.')}
                      </p>
                    </div>
                  )}
                </div>

                {/* DeckLink */}
                <div className={`p-2.5 bg-white/5 rounded-lg border ${options.decklink ? 'border-brand-orange/40' : 'border-white/5'}`}>
                  <div className="flex items-center justify-between mb-1.5">
                    <span className="text-xs font-bold">{t('forge.decklinkSdk', 'Blackmagic DeckLink SDK')}</span>
                    <input type="checkbox" className="w-3.5 h-3.5 accent-brand-orange" checked={options.decklink} onChange={e => setOptions({...options, decklink: e.target.checked})} />
                  </div>
                  {options.decklink && (
                    <div className="space-y-2 mt-1 animate-in slide-in-from-top-2 duration-300">
                      <label className="text-[8px] text-text-secondary uppercase tracking-widest block mb-0.5 font-bold">{t('forge.chooseSdkVersion', 'Choose SDK Version')}</label>
                      {decklinkSdks.length > 0 ? (
                        <SearchableSelect
                          searchable={decklinkSdks.length > 6}
                          value={sdkPaths.decklink || ''}
                          onChange={val => setSdkPaths({ ...sdkPaths, decklink: val })}
                          buttonClassName="p-1.5"
                          options={[
                            { value: '', label: t('forge.selectInstalledSdk', '-- Select installed SDK --') },
                            ...decklinkSdks.map((sdk: any) => ({
                              value: sdk.version,
                              label: `${t('forge.version', 'Version')} ${sdk.version}${sdk.status === 'missing' ? ` (${t('sdks.missingOnDisk', 'Missing on disk')})` : ''}`,
                            })),
                          ]}
                        />
                      ) : (
                        <div className="bg-brand-orange/10 border border-brand-orange/20 rounded-lg p-2.5 flex items-center justify-between">
                          <span className="text-[10px] text-brand-orange font-bold">
                            ⚠️ {t('forge.noDecklinkSdks', 'No DeckLink SDK installed')}
                          </span>
                          {onOpenSdksModal && (
                            <button
                              type="button"
                              onClick={onOpenSdksModal}
                              className="text-[9px] font-bold bg-brand-orange text-black px-2 py-1 rounded hover:bg-brand-orange/90 uppercase tracking-wider cursor-pointer"
                            >
                              {t('forge.openManageSdks', '+ Open Manage SDKs')}
                            </button>
                          )}
                        </div>
                      )}
                      {!sdkPaths.decklink && <p className="text-[9px] text-red-400 pl-1 font-bold">⚠ {t('forge.decklinkRequired', 'Selecting a DeckLink SDK is required')}</p>}
                    </div>
                  )}
                </div>

                {/* NDI */}
                <div className={`p-2.5 bg-white/5 rounded-lg border ${options.ndi ? 'border-brand-orange/40' : 'border-white/5'}`}>
                  <div className="flex items-center justify-between mb-1.5">
                    <span className="text-xs font-bold">{t('forge.ndiSdk', 'NewTek NDI® SDK')}</span>
                    <input type="checkbox" className="w-3.5 h-3.5 accent-brand-orange" checked={options.ndi} onChange={e => setOptions({...options, ndi: e.target.checked})} />
                  </div>
                  {options.ndi && (
                    <div className="space-y-2 mt-1 animate-in slide-in-from-top-2 duration-300">
                      
                      {/* Legal Warning */}
                      <div className="bg-brand-orange/10 border border-brand-orange/30 text-brand-orange text-[9px] p-2 rounded-lg leading-snug font-bold">
                        ⚠️ {t('forge.ndiLegalWarning', 'LEGAL WARNING: NewTek NDI SDK is proprietary. Resulting binary under GPL with --enable-nonfree.')}
                      </div>

                      {buildDeps?.dependencies?.['avahi-daemon']?.installed === false && (
                        <div className="bg-brand-orange/10 border border-brand-orange/20 text-brand-orange text-[9px] p-2 rounded-lg leading-snug font-bold">
                          ⚠️ {t('forge.ndiAvahiWarning', 'NDI runtime requires Avahi. Install \'avahi-daemon\' and \'avahi-utils\' on the host system to run.')}
                        </div>
                      )}

                      <div>
                        <label className="text-[8px] text-text-secondary uppercase tracking-widest block mb-0.5 font-bold">{t('forge.chooseSdkVersion', 'Choose SDK Version')}</label>
                        {ndiSdks.length > 0 ? (
                          <SearchableSelect
                            searchable={ndiSdks.length > 6}
                            value={sdkPaths.ndi || ''}
                            onChange={val => setSdkPaths({ ...sdkPaths, ndi: val })}
                            buttonClassName="p-1.5"
                            options={[
                              { value: '', label: t('forge.selectInstalledSdk', '-- Select installed SDK --') },
                              ...ndiSdks.map((sdk: any) => ({
                                value: sdk.version,
                                label: `${t('forge.version', 'Version')} ${sdk.version}${sdk.status === 'missing' ? ` (${t('sdks.missingOnDisk', 'Missing on disk')})` : ''}`,
                              })),
                            ]}
                          />
                        ) : (
                          <div className="bg-brand-orange/10 border border-brand-orange/20 rounded-lg p-2.5 flex items-center justify-between">
                            <span className="text-[10px] text-brand-orange font-bold">
                              ⚠️ {t('forge.noNdiSdks', 'No NDI SDK installed')}
                            </span>
                            {onOpenSdksModal && (
                              <button
                                type="button"
                                onClick={onOpenSdksModal}
                                className="text-[9px] font-bold bg-brand-orange text-black px-2 py-1 rounded hover:bg-brand-orange/90 uppercase tracking-wider cursor-pointer"
                              >
                                {t('forge.openManageSdks', '+ Open Manage SDKs')}
                              </button>
                            )}
                          </div>
                        )}
                      </div>

                      {/* Parche NDI local */}
                      <div className="space-y-2 pt-1 border-t border-white/5">
                        <div className="flex items-center justify-between">
                          <label className="text-[8px] text-text-secondary uppercase tracking-widest block font-bold">{t('forge.ndiPatchTitle', 'NDI Compilation Patch')}</label>
                          <button
                            type="button"
                            onClick={() => setShowAddPatchForm(!showAddPatchForm)}
                            className="text-[9px] font-bold text-brand-orange hover:underline cursor-pointer"
                          >
                            {showAddPatchForm ? t('common.cancelUpload', '✕ Cancel upload') : t('forge.uploadCustomPatch', '+ Upload Custom Patch')}
                          </button>
                        </div>

                        {showAddPatchForm ? (
                          <div className="p-2.5 bg-black/40 border border-white/10 rounded-lg space-y-2 animate-in slide-in-from-top-1 duration-200">
                            <span className="text-[9px] font-bold text-white block uppercase tracking-wider">{t('forge.uploadCustomPatchTitle', 'Upload Custom Patch (.patch / .diff)')}</span>
                            
                            <div className="grid grid-cols-2 gap-2">
                              <div>
                                <label className="text-[8px] text-text-secondary uppercase tracking-widest block mb-0.5 font-bold">{t('forge.patchAlias', 'Descriptive alias')}</label>
                                <input
                                  type="text"
                                  placeholder="e.g. Parche NDI v7.1.3"
                                  className="w-full bg-black/50 border border-white/5 rounded p-1 text-[9px] outline-none focus:border-brand-orange text-white"
                                  value={newPatchDisplayName}
                                  onChange={e => setNewPatchDisplayName(e.target.value)}
                                />
                              </div>
                              <div>
                                <label className="text-[8px] text-text-secondary uppercase tracking-widest block mb-0.5 font-bold">{t('forge.patchFfmpegVersion', 'FFmpeg version')}</label>
                                <SearchableSelect
                                  searchable={false}
                                  value={newPatchFfmpegVersion}
                                  onChange={val => setNewPatchFfmpegVersion(val)}
                                  buttonClassName="!p-1 !text-[9px] rounded"
                                  options={[
                                    { value: '7', label: 'FFmpeg 7.x' },
                                    { value: '6', label: 'FFmpeg 6.x' },
                                    { value: '5', label: 'FFmpeg 5.x' },
                                    { value: 'any', label: t('forge.anyFfmpegVersion', 'Any / Other') },
                                  ]}
                                />
                              </div>
                            </div>

                            <div className="flex items-center gap-2">
                              <button
                                type="button"
                                onClick={() => patchInputRef.current?.click()}
                                className="px-3 py-1 bg-white/10 text-white text-[9px] font-bold rounded hover:bg-white/15 tracking-wider uppercase"
                              >
                                {t('forge.selectFile', 'Select File')}
                              </button>
                              <input
                                type="file"
                                ref={patchInputRef}
                                className="hidden"
                                accept=".patch,.diff"
                                onChange={e => {
                                  if (e.target.files && e.target.files.length > 0) {
                                    setSelectedPatchFile(e.target.files[0])
                                    if (!newPatchDisplayName) {
                                      setNewPatchDisplayName(e.target.files[0].name)
                                    }
                                  }
                                }}
                              />
                              <span className="text-[9px] font-mono text-text-secondary truncate max-w-[150px]">
                                {selectedPatchFile ? selectedPatchFile.name : t('forge.noneSelected', 'None selected')}
                              </span>
                            </div>

                            {uploadPatchError && (
                              <div className="text-[8px] text-red-400 font-bold bg-red-500/10 border border-red-500/20 p-1 rounded">
                                ⚠️ {uploadPatchError}
                              </div>
                            )}

                            <button
                              type="button"
                              disabled={uploadingPatch || !selectedPatchFile}
                              onClick={handlePatchUpload}
                              className={`w-full py-1 text-center font-black rounded text-[9px] uppercase tracking-widest ${
                                selectedPatchFile && !uploadingPatch
                                  ? "bg-brand-orange hover:bg-brand-orange/90 text-black cursor-pointer"
                                  : "bg-white/5 text-white/30 cursor-not-allowed"
                              }`}
                            >
                              {uploadingPatch ? t('common.uploading', 'Uploading...') : t('forge.confirmAndUploadPatch', 'Confirm & Upload Patch')}
                            </button>
                          </div>
                        ) : (
                          <SearchableSelect
                            searchable={patches.length > 6}
                            value={sdkPaths.ndi_patch_file || ''}
                            onChange={val => setSdkPaths({ ...sdkPaths, ndi_patch_file: val })}
                            buttonClassName="p-1.5"
                            options={[
                              { value: '', label: t('forge.autodetectRecommendedPatch', '-- Autodetect recommended patch (System) --') },
                              ...patches
                                .filter(p => p.ffmpeg_version_major === ffmpegVersion.replace(/^n/, '').split('.')[0])
                                .map(p => ({
                                  value: p.filename,
                                  label: `${p.display_name} (${p.source === 'system' ? t('common.system', 'System') : t('common.user', 'User')})`,
                                  group: t('forge.recommendedForFfmpeg', 'Recommended for FFmpeg {{version}}.x', { version: ffmpegVersion.replace(/^n/, '').split('.')[0] }),
                                })),
                              ...patches
                                .filter(p => p.ffmpeg_version_major !== ffmpegVersion.replace(/^n/, '').split('.')[0])
                                .map(p => ({
                                  value: p.filename,
                                  label: `${p.display_name} (${p.ffmpeg_version_major === 'any' ? t('common.universal', 'Universal') : `v${p.ffmpeg_version_major}.x`})`,
                                  group: t('forge.otherPatchesAvailable', 'Other available patches'),
                                })),
                            ]}
                          />
                        )}
                      </div>

                      {!sdkPaths.ndi && <p className="text-[9px] text-red-400 pl-1 font-bold">⚠ {t('forge.ndiRequired', 'Selecting or uploading an NDI SDK is required')}</p>}
                    </div>
                  )}
                </div>
              </div>

            </div>
          )}
        </div>

        {/* Footer - Sticky */}
        <div className="p-3 border-t border-white/10 bg-white/5 flex gap-3 shrink-0">
          <button onClick={onClose}
            className="flex-1 py-2 text-xs font-bold bg-white/5 rounded-lg border border-white/5 hover:bg-white/10">{t('common.cancel', 'CANCEL')}</button>
          <button
            onClick={handleSubmit}
            disabled={!isValid || isSubmitting}
            className={`flex-1 py-2 text-xs font-black tracking-widest rounded-lg ${isValid && !isSubmitting ? 'bg-brand-orange text-black hover:scale-[1.01] shadow-lg shadow-brand-orange/10' : 'bg-white/5 text-white/20'} transition-all`}
          >
            {isSubmitting ? t('common.processing', 'PROCESSING...') : isEditing ? t('forge.updateProfile', 'UPDATE PROFILE') : t('forge.createProfile', 'CREATE PROFILE')}
          </button>
        </div>
      </div>
    </div>
  )
}
