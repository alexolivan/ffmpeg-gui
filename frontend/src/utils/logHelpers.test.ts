import { describe, it, expect } from 'vitest';
import {
  getAvailableAuditCategories,
  getAuditActionBadgeClass,
  getAuditChannelMeta,
  computeDateRangeFromPreset,
  getDaemonLevelClass,
} from './logHelpers';
import { isLocalOwner, canAccessLogsView, type EdgePermissionsSummary } from './permissions';

describe('logHelpers & logs permissions', () => {
  it('detects strict local owner session only when channel is not cloudhub', () => {
    const localOwner: EdgePermissionsSummary = {
      is_owner: true,
      is_local_owner: true,
      channel: 'local_gui',
    };
    const cloudhubOwner: EdgePermissionsSummary = {
      is_owner: true,
      is_local_owner: false,
      channel: 'cloudhub',
    };
    const scopedOperator: EdgePermissionsSummary = {
      is_owner: false,
      is_local_owner: false,
      channel: 'cloudhub',
      scopes: { processes: { services: { '1': 'monitor' } } },
    };

    expect(isLocalOwner(localOwner, false)).toBe(true);
    expect(isLocalOwner(localOwner, true)).toBe(false);
    expect(isLocalOwner(cloudhubOwner, false)).toBe(false);
    expect(isLocalOwner(scopedOperator, false)).toBe(false);
    expect(isLocalOwner(null, false)).toBe(false);
  });

  it('scopes audit categories to caller permissions', () => {
    const serviceOnlyOp: EdgePermissionsSummary = {
      is_owner: false,
      channel: 'cloudhub',
      scopes: {
        dashboard: 'monitor',
        media: 'none',
        forge: 'none',
        settings: 'none',
        processes: { default: 'none', services: { '3': 'operate' } },
      },
      service_levels: { '3': 'operate' },
      task_levels: {},
    };

    const cats = getAvailableAuditCategories(serviceOnlyOp).map((c) => c.id);
    expect(cats).toEqual(['all', 'service']);
    expect(canAccessLogsView(serviceOnlyOp)).toBe(true);

    const noPermUser: EdgePermissionsSummary = {
      is_owner: false,
      channel: 'cloudhub',
      scopes: { dashboard: 'monitor', settings: 'none', media: 'none', forge: 'none', processes: { default: 'none' } },
    };
    expect(canAccessLogsView(noPermUser)).toBe(false);
  });

  it('includes full categories for owner or settings:monitor', () => {
    const ownerCats = getAvailableAuditCategories({ is_owner: true, is_local_owner: true }).map((c) => c.id);
    expect(ownerCats).toEqual(['all', 'service', 'task', 'media', 'forge', 'settings', 'auth', 'system']);
  });

  it('maps action & channel metadata consistently', () => {
    expect(getAuditActionBadgeClass('SERVICE_CRASH')).toContain('red-400');
    expect(getAuditActionBadgeClass('FALLBACK_RECOVERY')).toContain('brand-lime');
    expect(getAuditActionBadgeClass('WATCHDOG_RESTART')).toContain('amber-400');

    expect(getAuditChannelMeta('SYSTEM_TASK').key).toBe('scheduler');
    expect(getAuditChannelMeta('watchdog').key).toBe('watchdog');
    expect(getAuditChannelMeta('cloudhub').key).toBe('cloudhub');
    expect(getAuditChannelMeta('system').key).toBe('system');
  });

  it('computes UTC date ranges from presets and styles daemon levels', () => {
    const now = new Date('2026-12-11T12:00:00.000Z');
    expect(computeDateRangeFromPreset('all', now)).toEqual({});
    expect(computeDateRangeFromPreset('24h', now)).toEqual({
      dateFrom: '2026-12-10T12:00:00.000Z',
      dateTo: '2026-12-11T12:00:00.000Z',
    });
    expect(getDaemonLevelClass('ERROR')).toContain('red-400');
    expect(getDaemonLevelClass('WARN')).toContain('amber-400');
    expect(getDaemonLevelClass('INFO')).toContain('brand-lime');
  });
});
