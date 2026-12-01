import React, { useState } from 'react';
import type { MediaAssetItem } from '../../utils/mediaHelpers';

interface MediaKindThumbnailProps {
  API: string;
  asset: Pick<
    MediaAssetItem,
    'id' | 'filename' | 'media_kind' | 'status' | 'mtime_ns' | 'updated_at'
  >;
  size?: 'sm' | 'md';
}

const KIND_STYLE_MAP: Record<string, { box: string; iconText: string }> = {
  video: {
    box: 'bg-brand-orange/15 border-brand-orange/35',
    iconText: 'text-brand-orange',
  },
  audio: {
    box: 'bg-cyan-500/15 border-cyan-500/35',
    iconText: 'text-cyan-400',
  },
  image: {
    box: 'bg-purple-500/15 border-purple-500/35',
    iconText: 'text-purple-400',
  },
  other: {
    box: 'bg-[var(--input-bg)] border-[var(--glass-border)]',
    iconText: 'text-[var(--text-secondary)]',
  },
};

const KindGlyph: React.FC<{ kind: string; className?: string }> = ({ kind, className }) => {
  if (kind === 'video') {
    return (
      <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
        <rect x="2.5" y="4.5" width="19" height="15" rx="2.5" />
        <path d="M7 4.5v15M17 4.5v15M2.5 9.5H7M2.5 14.5H7M17 9.5h4.5M17 14.5h4.5" />
        <polygon points="10.5 9.5 15 12 10.5 14.5 10.5 9.5" fill="currentColor" stroke="none" />
      </svg>
    );
  }
  if (kind === 'audio') {
    return (
      <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
        <path d="M9 18V6l11-2v12" />
        <circle cx="6.5" cy="18" r="2.5" />
        <circle cx="17.5" cy="16" r="2.5" />
      </svg>
    );
  }
  if (kind === 'image') {
    return (
      <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
        <rect x="3" y="4" width="18" height="16" rx="2.5" />
        <circle cx="8.5" cy="9.5" r="1.5" fill="currentColor" stroke="none" />
        <path d="M21 15.5l-4.5-4.5a1.5 1.5 0 0 0-2.1 0L6.5 19" />
      </svg>
    );
  }
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
      <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
      <polyline points="14 2 14 8 20 8" />
    </svg>
  );
};

export const MediaKindThumbnail: React.FC<MediaKindThumbnailProps> = ({
  API,
  asset,
  size = 'md',
}) => {
  const cacheBust = `${asset.id}-${asset.mtime_ns || asset.updated_at || '0'}`;
  const [failedKey, setFailedKey] = useState<string | null>(null);

  const supportsThumb =
    asset.status === 'ready' &&
    (asset.media_kind === 'video' || asset.media_kind === 'image');
  const showThumb = supportsThumb && failedKey !== cacheBust;

  const style = KIND_STYLE_MAP[asset.media_kind] || KIND_STYLE_MAP.other;
  const dimClass = size === 'sm' ? 'w-10 h-10 rounded-lg' : 'w-12 h-12 rounded-xl';
  const glyphClass = size === 'sm' ? 'w-5 h-5' : 'w-6 h-6';

  return (
    <div
      className={`relative ${dimClass} border overflow-hidden shrink-0 flex items-center justify-center ${style.box}`}
      title={asset.media_kind.toUpperCase()}
    >
      {showThumb ? (
        <>
          <img
            src={`${API}/api/media/assets/${asset.id}/thumb?v=${encodeURIComponent(
              String(asset.mtime_ns || asset.updated_at || asset.id)
            )}`}
            alt={asset.filename}
            loading="lazy"
            onError={() => setFailedKey(cacheBust)}
            className="w-full h-full object-cover"
          />
          {asset.media_kind === 'video' && (
            <span className="absolute bottom-0.5 right-0.5 px-1 py-px rounded bg-black/75 text-brand-orange text-[8px] font-black leading-none">
              ▶
            </span>
          )}
        </>
      ) : (
        <KindGlyph kind={asset.media_kind} className={`${glyphClass} ${style.iconText}`} />
      )}
    </div>
  );
};

export const FolderKindIcon: React.FC<{ isParent?: boolean; isOwner?: boolean; size?: 'sm' | 'md' }> = ({
  isParent = false,
  isOwner = false,
  size = 'md',
}) => {
  const dimClass = size === 'sm' ? 'w-10 h-10 rounded-lg' : 'w-12 h-12 rounded-xl';
  const glyphClass = size === 'sm' ? 'w-5 h-5' : 'w-6 h-6';

  return (
    <div
      className={`${dimClass} border shrink-0 flex items-center justify-center ${
        isParent
          ? 'bg-[var(--input-bg)] border-[var(--glass-border)] text-[var(--text-secondary)]'
          : 'bg-brand-lime/12 border-brand-lime/35 text-brand-lime'
      }`}
    >
      {isParent ? (
        <svg className={glyphClass} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M9 14L4 9l5-5" />
          <path d="M4 9h10.5a5.5 5.5 0 0 1 5.5 5.5v0a5.5 5.5 0 0 1-5.5 5.5H11" />
        </svg>
      ) : (
        <svg className={glyphClass} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
          <path d="M3 6.5A2.5 2.5 0 0 1 5.5 4h4l2 2.5h7A2.5 2.5 0 0 1 21 9v8.5a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 17.5z" />
          {isOwner && (
            <path d="M12 11v4m-1.5-2.5h3" strokeWidth="1.8" />
          )}
        </svg>
      )}
    </div>
  );
};
