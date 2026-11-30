import React from 'react';
import { useTranslation } from 'react-i18next';
import {
  formatBytes,
  formatDurationSec,
  type MediaAssetItem,
} from '../../utils/mediaHelpers';
import { formatDateTime24h } from '../../utils/dateTimeFormat';

interface MediaPreviewModalProps {
  API: string;
  asset: MediaAssetItem;
  onClose: () => void;
}

export const MediaPreviewModal: React.FC<MediaPreviewModalProps> = ({
  API,
  asset,
  onClose,
}) => {
  const { t } = useTranslation();
  const streamUrl = `${API}/api/media/assets/${asset.id}/stream`;
  const downloadUrl = `${API}/api/media/assets/${asset.id}/download`;

  return (
    <div className="fixed inset-0 bg-black/80 backdrop-blur-md flex items-center justify-center p-4 z-50 animate-in fade-in duration-200">
      <div className="glass-card w-full max-w-4xl p-6 border border-[var(--glass-border)] relative space-y-5 shadow-2xl max-h-[92vh] overflow-y-auto">
        <button
          type="button"
          onClick={onClose}
          className="absolute top-5 right-5 w-8 h-8 rounded-full bg-[var(--input-bg)] hover:bg-[var(--glass-border)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] flex items-center justify-center transition-colors cursor-pointer"
          aria-label={t('common.close', 'Close')}
        >
          ✕
        </button>

        <div className="pr-10 space-y-1">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="text-[10px] font-black uppercase tracking-wider px-2 py-0.5 rounded bg-brand-lime/15 text-brand-lime border border-brand-lime/30">
              {asset.media_kind}
            </span>
            <h3 className="text-lg font-black text-[var(--text-primary)] truncate">
              {asset.filename}
            </h3>
          </div>
          <p className="text-xs font-mono text-[var(--text-secondary)] truncate">
            {asset.relative_path}
          </p>
        </div>

        {/* Media Viewport */}
        <div className="rounded-2xl overflow-hidden border border-[var(--glass-border)] bg-[var(--input-bg)] flex items-center justify-center min-h-[220px]">
          {asset.status === 'missing' ? (
            <div className="p-8 text-center text-xs text-red-400">
              {t('media.missingOnDiskHint', 'This file is missing on disk. Run a Rescan or purge stale records.')}
            </div>
          ) : asset.browser_playable && asset.media_kind === 'video' ? (
            <video
              controls
              preload="metadata"
              src={streamUrl}
              className="w-full max-h-[420px] bg-black"
            />
          ) : asset.browser_playable && asset.media_kind === 'audio' ? (
            <div className="w-full p-8 flex flex-col items-center gap-4">
              <div className="text-3xl">🎵</div>
              <audio controls preload="metadata" src={streamUrl} className="w-full max-w-lg" />
            </div>
          ) : asset.browser_playable && asset.media_kind === 'image' ? (
            <div
              className="p-4 flex items-center justify-center w-full"
              style={
                asset.has_alpha
                  ? {
                      backgroundImage:
                        'repeating-conic-gradient(rgba(128,128,128,0.18) 0% 25%, transparent 0% 50%)',
                      backgroundSize: '20px 20px',
                    }
                  : undefined
              }
            >
              <img
                src={streamUrl}
                alt={asset.filename}
                className="max-h-[400px] max-w-full object-contain rounded"
              />
            </div>
          ) : (
            <div className="p-8 text-center space-y-3">
              <p className="text-xs text-[var(--text-secondary)]">
                {t(
                  'media.previewUnsupportedHint',
                  'This container or codec cannot be played directly by your browser. You can inspect its ffprobe metadata below or download the file.'
                )}
              </p>
              <a
                href={downloadUrl}
                className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-brand-lime text-black font-bold text-xs hover:opacity-90 transition-all"
              >
                ⬇ {t('media.downloadFile', 'Download File')}
              </a>
            </div>
          )}
        </div>

        {/* ffprobe Technical Metadata Grid */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-xs">
          <div className="p-2.5 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)]">
            <span className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block">
              {t('media.sizeLabel', 'Size')}
            </span>
            <strong className="font-mono text-[var(--text-primary)]">{formatBytes(asset.size_bytes)}</strong>
          </div>
          <div className="p-2.5 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)]">
            <span className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block">
              {t('media.durationLabel', 'Duration')}
            </span>
            <strong className="font-mono text-[var(--text-primary)]">{formatDurationSec(asset.duration_sec)}</strong>
          </div>
          <div className="p-2.5 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)]">
            <span className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block">
              {t('media.resolutionLabel', 'Resolution / FPS')}
            </span>
            <strong className="font-mono text-[var(--text-primary)]">
              {asset.width && asset.height ? `${asset.width}×${asset.height}` : '—'}
              {asset.fps ? ` @ ${asset.fps}fps` : ''}
            </strong>
          </div>
          <div className="p-2.5 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)]">
            <span className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block">
              {t('media.codecsLabel', 'Codecs')}
            </span>
            <strong className="font-mono text-[var(--text-primary)]">
              {[asset.video_codec, asset.audio_codec].filter(Boolean).join(' / ') || '—'}
            </strong>
          </div>
          <div className="p-2.5 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)]">
            <span className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block">
              {t('media.containerLabel', 'Container / Bitrate')}
            </span>
            <strong className="font-mono text-[var(--text-primary)]">
              {asset.container_format || asset.mime_type || '—'}
              {asset.bitrate_kbps ? ` · ${asset.bitrate_kbps} kbps` : ''}
            </strong>
          </div>
          <div className="p-2.5 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)]">
            <span className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block">
              {t('media.audioSpecsLabel', 'Audio')}
            </span>
            <strong className="font-mono text-[var(--text-primary)]">
              {asset.audio_channels ? `${asset.audio_channels}ch` : '—'}
              {asset.sample_rate ? ` · ${asset.sample_rate} Hz` : ''}
            </strong>
          </div>
          <div className="p-2.5 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)]">
            <span className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block">
              {t('media.originLabel', 'Origin / Author')}
            </span>
            <strong className="font-mono text-[var(--text-primary)]">
              {asset.origin} · {asset.created_by}
            </strong>
          </div>
          <div className="p-2.5 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)]">
            <span className="text-[10px] uppercase font-bold text-[var(--text-secondary)] block">
              {t('media.updatedAtLabel', 'Updated')}
            </span>
            <strong className="font-mono text-[var(--text-primary)]">
              {formatDateTime24h(asset.updated_at || asset.created_at)}
            </strong>
          </div>
        </div>

        {asset.notes && (
          <div className="p-3 rounded-xl bg-[var(--input-bg)] border border-[var(--glass-border)] text-xs text-[var(--text-primary)]">
            <span className="text-[10px] font-bold uppercase text-[var(--text-secondary)] block mb-1">
              {t('media.notesLabel', 'Notes')}
            </span>
            {asset.notes}
          </div>
        )}

        {asset.used_by && asset.used_by.length > 0 && (
          <div className="p-3 rounded-xl bg-brand-orange/10 border border-brand-orange/30 space-y-1.5">
            <span className="text-[10px] font-bold uppercase tracking-wider text-brand-orange block">
              {t('media.referencedByHeading', 'Referenced by')}
            </span>
            <div className="flex flex-wrap gap-1.5">
              {asset.used_by.map((ref) => (
                <span
                  key={`${ref.entity_type}-${ref.id}`}
                  className="text-[11px] font-mono px-2 py-0.5 rounded bg-[var(--input-bg)] border border-brand-orange/30 text-[var(--text-primary)]"
                >
                  {ref.entity_type} #{ref.id}: {ref.name} ({ref.status})
                </span>
              ))}
            </div>
          </div>
        )}

        <div className="flex items-center justify-end gap-3 pt-2 border-t border-[var(--glass-border)]">
          <a
            href={downloadUrl}
            className="px-4 py-2 rounded-lg text-xs font-bold bg-[var(--input-bg)] border border-[var(--glass-border)] text-[var(--text-primary)] hover:border-brand-lime/40 transition-all"
          >
            ⬇ {t('media.downloadFile', 'Download File')}
          </a>
          <button
            type="button"
            onClick={onClose}
            className="px-4 py-2 rounded-lg text-xs font-bold bg-brand-lime text-black hover:opacity-90 transition-all cursor-pointer"
          >
            {t('common.close', 'Close')}
          </button>
        </div>
      </div>
    </div>
  );
};
