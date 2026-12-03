import { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useOptionalTelemetry } from '../context/TelemetryContext';
import type { FormatIoContext } from '../utils/formatters';
import {
  formatDecklinkDeviceLabel,
  normalizeAlsaDeviceId,
  type AlsaCardLike,
  type DecklinkDeviceCapability,
} from '../utils/physicalDeviceUsage';

interface HardwareLabelCatalog {
  decklinkDetails: Record<string, DecklinkDeviceCapability>;
  alsaCaptureCards: AlsaCardLike[];
  alsaPlaybackCards: AlsaCardLike[];
  v4l2Devices: Array<{ device?: string; name?: string }>;
}

let cachedCatalog: HardwareLabelCatalog | null = null;
let inflightCatalogPromise: Promise<HardwareLabelCatalog> | null = null;
const catalogListeners = new Set<(cat: HardwareLabelCatalog) => void>();

async function safeJsonFetch<T>(url: string, fallback: T): Promise<T> {
  if (typeof fetch !== 'function') return fallback;
  try {
    const res = await fetch(url);
    if (!res.ok) return fallback;
    return (await res.json()) as T;
  } catch {
    return fallback;
  }
}

function loadHardwareCatalog(): Promise<HardwareLabelCatalog> {
  if (cachedCatalog) return Promise.resolve(cachedCatalog);
  if (inflightCatalogPromise) return inflightCatalogPromise;

  inflightCatalogPromise = Promise.all([
    safeJsonFetch<{ device_details?: Record<string, DecklinkDeviceCapability> }>('/decklink/devices', {}),
    safeJsonFetch<AlsaCardLike[]>('/alsa/devices-hierarchical', []),
    safeJsonFetch<AlsaCardLike[]>('/alsa/playback-devices-hierarchical', []),
    safeJsonFetch<Array<{ device?: string; name?: string }>>('/v4l2/devices', []),
  ]).then(([dlRes, alsaCapRes, alsaPlayRes, v4l2Res]) => {
    const catalog: HardwareLabelCatalog = {
      decklinkDetails:
        dlRes && typeof dlRes.device_details === 'object' && dlRes.device_details
          ? dlRes.device_details
          : {},
      alsaCaptureCards: Array.isArray(alsaCapRes) ? alsaCapRes : [],
      alsaPlaybackCards: Array.isArray(alsaPlayRes) ? alsaPlayRes : [],
      v4l2Devices: Array.isArray(v4l2Res) ? v4l2Res : [],
    };
    cachedCatalog = catalog;
    inflightCatalogPromise = null;
    catalogListeners.forEach((cb) => cb(catalog));
    return catalog;
  });

  return inflightCatalogPromise;
}

function buildAlsaLabelMap(cards: AlsaCardLike[]): Record<string, string> {
  const map: Record<string, string> = {};
  for (const card of cards) {
    const cardAlsaId = card.card_alsa_id ? String(card.card_alsa_id).trim().toLowerCase() : '';
    for (const dev of card.devices || []) {
      const devStr = String(dev.device ?? '').trim();
      const nameStr = String(dev.name ?? '').trim();
      if (!devStr || !nameStr) continue;

      map[devStr] = nameStr;
      const norm = normalizeAlsaDeviceId(devStr);
      if (norm) {
        map[norm] = nameStr;
        if (cardAlsaId) {
          const match = norm.match(/^hw:[^,]+,(\d+),(\d+)$/);
          if (match) {
            map[`hw:${cardAlsaId},${match[1]},${match[2]}`] = nameStr;
          }
        }
      }
    }
  }
  return map;
}

/**
 * Provides a shared, singleton-cached FormatIoContext for Service and Task cards
 * so human-friendly DeckLink, ALSA, V4L2, Desktop, and PipeWire labels stay
 * consistent with the Source/Destination selectors without per-card network fetches.
 */
export function useIoDisplayContext(): FormatIoContext {
  const { t } = useTranslation();
  const telemetryCtx = useOptionalTelemetry();
  const telemetry = telemetryCtx?.telemetry;
  const [catalog, setCatalog] = useState<HardwareLabelCatalog | null>(() => cachedCatalog);

  useEffect(() => {
    if (cachedCatalog) {
      setCatalog(cachedCatalog);
      return;
    }
    let active = true;
    const listener = (cat: HardwareLabelCatalog) => {
      if (active) setCatalog(cat);
    };
    catalogListeners.add(listener);
    void loadHardwareCatalog().then((cat) => {
      if (active) setCatalog(cat);
    });
    return () => {
      active = false;
      catalogListeners.delete(listener);
    };
  }, []);

  return useMemo<FormatIoContext>(() => {
    const decklinkLabels: Record<string, string> = {};
    if (catalog?.decklinkDetails) {
      for (const [key, detail] of Object.entries(catalog.decklinkDetails)) {
        const label = formatDecklinkDeviceLabel(key, detail, t);
        if (!label) continue;
        decklinkLabels[key] = label;
        decklinkLabels[key.toLowerCase()] = label;
        if (detail?.legacy_alias) {
          const alias = String(detail.legacy_alias).trim();
          if (alias) {
            decklinkLabels[alias] = label;
            decklinkLabels[alias.toLowerCase()] = label;
          }
        }
      }
    }

    const alsaCaptureLabels = catalog ? buildAlsaLabelMap(catalog.alsaCaptureCards) : {};
    const alsaPlaybackLabels = catalog ? buildAlsaLabelMap(catalog.alsaPlaybackCards) : {};

    const v4l2Labels: Record<string, string> = {};
    if (catalog?.v4l2Devices) {
      for (const d of catalog.v4l2Devices) {
        const devPath = String(d.device ?? '').trim();
        const name = String(d.name ?? '').trim();
        if (devPath && name) {
          v4l2Labels[devPath] = name;
        }
      }
    }

    const serviceNamesById: Record<string, string> = {};
    if (Array.isArray(telemetry)) {
      for (const svc of telemetry) {
        if (!svc || svc.id === undefined || svc.id === null) continue;
        const label = String(svc.alias || svc.name || '').trim();
        if (label) serviceNamesById[String(svc.id)] = label;
      }
    }

    return {
      decklinkLabels,
      alsaCaptureLabels,
      alsaPlaybackLabels,
      v4l2Labels,
      serviceNamesById,
    };
  }, [catalog, telemetry, t]);
}
