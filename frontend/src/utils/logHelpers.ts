import {
  canAccessDomain,
  hasAnyServiceAccess,
  hasAnyTaskAccess,
  type EdgePermissionsSummary,
} from './permissions';

export type AuditCategoryOption = {
  id: 'all' | 'service' | 'task' | 'media' | 'forge' | 'settings' | 'auth' | 'system';
  labelKey: string;
  defaultLabel: string;
};

export type AuditChannelMeta = {
  key: string;
  icon: string;
  labelKey: string;
  defaultLabel: string;
  badgeClass: string;
};

export type DateRangePreset = 'all' | '24h' | '7d' | '30d';

export function getAvailableAuditCategories(
  permissions: EdgePermissionsSummary | undefined | null
): AuditCategoryOption[] {
  const unrestricted =
    !permissions ||
    permissions.is_owner !== false ||
    canAccessDomain(permissions, 'settings', 'monitor');

  const options: AuditCategoryOption[] = [
    { id: 'all', labelKey: 'logs.audit.categories.all', defaultLabel: 'All Categories' },
  ];

  if (unrestricted || hasAnyServiceAccess(permissions, 'monitor')) {
    options.push({
      id: 'service',
      labelKey: 'logs.audit.categories.service',
      defaultLabel: 'Services & Watchdog',
    });
  }
  if (unrestricted || hasAnyTaskAccess(permissions, 'monitor')) {
    options.push({
      id: 'task',
      labelKey: 'logs.audit.categories.task',
      defaultLabel: 'Scheduled Tasks',
    });
  }
  if (unrestricted || canAccessDomain(permissions, 'media', 'monitor')) {
    options.push({
      id: 'media',
      labelKey: 'logs.audit.categories.media',
      defaultLabel: 'Media & Storage',
    });
  }
  if (unrestricted || canAccessDomain(permissions, 'forge', 'monitor')) {
    options.push({
      id: 'forge',
      labelKey: 'logs.audit.categories.forge',
      defaultLabel: 'Software Forge',
    });
  }
  if (unrestricted) {
    options.push(
      {
        id: 'settings',
        labelKey: 'logs.audit.categories.settings',
        defaultLabel: 'Settings & CloudHub',
      },
      {
        id: 'auth',
        labelKey: 'logs.audit.categories.auth',
        defaultLabel: 'Authentication',
      },
      {
        id: 'system',
        labelKey: 'logs.audit.categories.system',
        defaultLabel: 'System & Daemon',
      }
    );
  }

  return options;
}

export function getAuditActionBadgeClass(action: string): string {
  const act = (action || '').toUpperCase();
  if (
    act.includes('RECOVERY') ||
    act.includes('SUCCESS') ||
    act.includes('CREATE') ||
    act.includes('START') ||
    act.includes('ENROLL') ||
    act.includes('PROMOTED') ||
    (act.includes('ARMED') && !act.includes('DISARMED')) ||
    act === 'HA_SSL_SYNC' ||
    act === 'AUTH_LOGIN'
  ) {
    // WATCHDOG_RESTART must stay amber, not green via START substring
    if (!act.includes('RESTART')) {
      return 'bg-brand-lime/15 text-brand-lime border-brand-lime/30';
    }
  }
  if (
    act.includes('DELETE') ||
    act.includes('STOP') ||
    act.includes('UNLINK') ||
    act.includes('REVOKED') ||
    act.includes('CRASH') ||
    act.includes('EXHAUSTED') ||
    act.includes('FAILED') ||
    act.includes('ALARM') ||
    act.includes('FALLBACK') ||
    act.includes('DEMOTED') ||
    act.includes('DISARMED')
  ) {
    return 'bg-red-500/15 text-red-400 border-red-500/30';
  }
  if (
    act.includes('UPDATE') ||
    act.includes('RESTART') ||
    act.includes('RELOAD') ||
    act.includes('SWITCH') ||
    act.includes('MUTE') ||
    act.includes('RESET') ||
    act.includes('FLAPPING')
  ) {
    return 'bg-amber-500/15 text-amber-400 border-amber-500/30';
  }
  return 'bg-blue-500/15 text-blue-400 border-blue-500/30';
}

export function getAuditChannelMeta(channel: string | undefined | null): AuditChannelMeta {
  const ch = (channel || 'local_gui').trim().toLowerCase();
  if (ch === 'cloudhub') {
    return {
      key: 'cloudhub',
      icon: '☁️',
      labelKey: 'logs.audit.channels.cloudhub',
      defaultLabel: 'CloudHub',
      badgeClass: 'bg-blue-500/10 text-blue-400 border-blue-500/30',
    };
  }
  if (ch === 'watchdog') {
    return {
      key: 'watchdog',
      icon: '🛡️',
      labelKey: 'logs.audit.channels.watchdog',
      defaultLabel: 'Watchdog',
      badgeClass: 'bg-red-500/10 text-red-400 border-red-500/30',
    };
  }
  if (ch === 'scheduler' || ch === 'system_task') {
    return {
      key: 'scheduler',
      icon: '⏱️',
      labelKey: 'logs.audit.channels.scheduler',
      defaultLabel: 'Scheduler',
      badgeClass: 'bg-amber-500/10 text-amber-400 border-amber-500/30',
    };
  }
  if (ch === 'system') {
    return {
      key: 'system',
      icon: '⚙️',
      labelKey: 'logs.audit.channels.system',
      defaultLabel: 'System',
      badgeClass: 'bg-cyan-500/10 text-cyan-400 border-cyan-500/30',
    };
  }
  if (ch === 'p2p') {
    return {
      key: 'p2p',
      icon: '🔗',
      labelKey: 'logs.audit.channels.p2p',
      defaultLabel: 'P2P Sync',
      badgeClass: 'bg-cyan-500/10 text-cyan-400 border-cyan-500/30',
    };
  }
  if (ch === 'local_gui') {
    return {
      key: 'local_gui',
      icon: '🖥️',
      labelKey: 'logs.audit.channels.local_gui',
      defaultLabel: 'Local GUI',
      badgeClass: 'bg-purple-500/10 text-purple-400 border-purple-500/30',
    };
  }
  return {
    key: ch || 'local_cli',
    icon: '⌨️',
    labelKey: 'logs.audit.channels.local_cli',
    defaultLabel: ch ? ch.toUpperCase() : 'CLI',
    badgeClass: 'bg-[var(--input-bg)] text-[var(--text-secondary)] border-[var(--glass-border)]',
  };
}

export function computeDateRangeFromPreset(
  preset: DateRangePreset,
  now: Date = new Date()
): { dateFrom?: string; dateTo?: string } {
  if (preset === 'all') {
    return {};
  }
  const hoursMap: Record<Exclude<DateRangePreset, 'all'>, number> = {
    '24h': 24,
    '7d': 24 * 7,
    '30d': 24 * 30,
  };
  const hours = hoursMap[preset];
  const from = new Date(now.getTime() - hours * 3600 * 1000);
  return {
    dateFrom: from.toISOString(),
    dateTo: now.toISOString(),
  };
}

export function getDaemonLevelClass(level: string | undefined | null): string {
  const lvl = (level || 'INFO').trim().toUpperCase();
  if (lvl === 'ERROR' || lvl === 'CRITICAL' || lvl === 'FATAL') {
    return 'text-red-400 bg-red-500/10 border-red-500/30';
  }
  if (lvl === 'WARNING' || lvl === 'WARN') {
    return 'text-amber-400 bg-amber-500/10 border-amber-500/30';
  }
  if (lvl === 'DEBUG') {
    return 'text-[var(--text-secondary)] bg-[var(--input-bg)] border-[var(--glass-border)]';
  }
  return 'text-brand-lime bg-brand-lime/10 border-brand-lime/30';
}
