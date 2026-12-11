import React from 'react';
import { useTranslation } from 'react-i18next';
import {
  DashboardIcon,
  LightningIcon,
  CalendarIcon,
  GearIcon,
  ForgeIcon,
  LogoutIcon,
  SlidersIcon,
  MediaLibraryIcon,
  ActivityLogIcon,
} from './Icons';
import {
  canAccessDomain,
  canAccessLogsView,
  hasAnyProcessAccess,
  hasAnyServiceAccess,
  hasAnyTaskAccess,
  type EdgePermissionsSummary,
} from '../utils/permissions';

interface SidebarProps {
  activeView: string;
  onViewChange: (view: string) => void;
  logoText?: string;
  logoPath?: string;
  accentColor?: string;
  nodeAlias?: string;
  nodeName?: string;
  onLogout?: () => void;
  isCloudHubSession?: boolean;
  permissions?: EdgePermissionsSummary | null;
}

const Sidebar: React.FC<SidebarProps> = ({ 
  activeView, 
  onViewChange, 
  logoText = 'FF', 
  logoPath, 
  accentColor = '#FF6B00',
  nodeAlias,
  nodeName,
  onLogout,
  isCloudHubSession = false,
  permissions,
}) => {
  const { t } = useTranslation();
  const primaryNodeId = (nodeAlias || nodeName || 'NODE-01').trim();
  const secondaryNodeId = nodeName && nodeName.trim() && nodeName.trim() !== primaryNodeId ? nodeName.trim() : null;
  const fullNodeTitle = secondaryNodeId ? `${primaryNodeId} — ${secondaryNodeId}` : primaryNodeId;

  const cloudHubRawUsername = permissions?.username?.trim() || '';
  const showCloudHubUserBadge =
    Boolean(cloudHubRawUsername) &&
    (Boolean(isCloudHubSession) || permissions?.channel === 'cloudhub');
  const impersonationMatch = cloudHubRawUsername.match(/^(.+?)\s+\(as\s+(.+)\)$/);
  const cloudHubActor = impersonationMatch ? impersonationMatch[1].trim() : null;
  const cloudHubDisplayUser = impersonationMatch ? impersonationMatch[2].trim() : cloudHubRawUsername;
  const cloudHubInitials = cloudHubDisplayUser.substring(0, 2).toUpperCase();

  const allItems = [
    {
      id: 'dashboard',
      icon: <DashboardIcon size={20} />,
      label: t('nav.dashboard'),
      allowed: canAccessDomain(permissions, 'dashboard', 'monitor') || hasAnyProcessAccess(permissions, 'monitor'),
    },
    {
      id: 'services',
      icon: <LightningIcon size={20} />,
      label: t('nav.services'),
      allowed: hasAnyServiceAccess(permissions, 'monitor'),
    },
    {
      id: 'batch',
      icon: <CalendarIcon size={20} />,
      label: t('nav.tasks'),
      allowed: hasAnyTaskAccess(permissions, 'monitor'),
    },
    {
      id: 'media',
      icon: <MediaLibraryIcon size={20} />,
      label: t('nav.media', 'Media'),
      allowed: canAccessDomain(permissions, 'media', 'monitor'),
    },
    {
      id: 'hardware',
      icon: <SlidersIcon size={20} />,
      label: t('nav.hardware', 'Hardware & I/O'),
      allowed: canAccessDomain(permissions, 'hardware', 'monitor'),
    },
    {
      id: 'settings',
      icon: <GearIcon size={20} />,
      label: t('nav.settings'),
      allowed: canAccessDomain(permissions, 'settings', 'monitor'),
    },
    {
      id: 'tools',
      icon: <ForgeIcon size={20} />,
      label: t('nav.forge', 'Forge'),
      allowed: canAccessDomain(permissions, 'forge', 'monitor'),
    },
    {
      id: 'logs',
      icon: <ActivityLogIcon size={20} />,
      label: t('nav.logs', 'Logs'),
      allowed: canAccessLogsView(permissions),
    },
  ];
  const items = allItems.filter((item) => item.allowed);

  return (
    <div className="w-20 lg:w-64 h-screen bg-card-bg border-r border-[var(--glass-border)] flex flex-col items-center py-5 transition-colors duration-300">
      {/* Top Zone: Brand Logo + Node Identity */}
      <div className="w-full flex flex-col items-center px-2 lg:px-4 pb-4 border-b border-[var(--glass-border)] shrink-0">
        <div
          className="w-11 h-11 rounded-2xl flex items-center justify-center mb-3 shadow-lg cursor-pointer transition-all hover:scale-110 overflow-hidden"
          style={!logoPath ? { backgroundColor: accentColor, boxShadow: `0 10px 20px ${accentColor}33` } : undefined}
          onClick={() => onViewChange(items.some((i) => i.id === 'dashboard') ? 'dashboard' : (items[0]?.id || 'dashboard'))}
        >
          {logoPath ? (
            <img src={logoPath} alt="Logo" className="w-full h-full object-contain" />
          ) : (
            <span className="text-black font-black text-xl">{logoText}</span>
          )}
        </div>

        <div className="w-full" title={fullNodeTitle}>
          <div className="bg-[var(--input-bg)] border border-[var(--glass-border)] rounded-xl px-2 py-2 lg:px-3 lg:py-2 flex items-center justify-center lg:justify-start gap-2 min-w-0">
            <span className="w-2 h-2 rounded-full bg-brand-lime shrink-0" />
            <div className="hidden lg:flex flex-col min-w-0 flex-1">
              <span className="text-xs font-black font-mono text-[var(--text-primary)] tracking-tight truncate">
                {primaryNodeId}
              </span>
              {secondaryNodeId && (
                <span className="text-[10px] font-mono text-[var(--text-secondary)] truncate">
                  {secondaryNodeId}
                </span>
              )}
            </div>
            <span className="lg:hidden text-[9px] font-black font-mono text-[var(--text-primary)] truncate max-w-[3.25rem]">
              {primaryNodeId}
            </span>
          </div>
        </div>
      </div>

      {/* Middle Zone: Primary Navigation */}
      <nav className="flex-1 w-full overflow-y-auto px-2.5 lg:px-4 py-4 flex flex-col gap-1.5 custom-scrollbar">
        {items.map((item) => (
          <div
            key={item.id}
            onClick={() => onViewChange(item.id)}
            title={item.label}
            className={`flex items-center justify-center lg:justify-start gap-3 px-3 py-2.5 rounded-xl border cursor-pointer transition-all ${
              activeView === item.id
                ? 'bg-brand-lime/15 text-brand-lime border-brand-lime/25'
                : 'text-[var(--text-secondary)] border-transparent hover:bg-[var(--input-bg)] hover:text-[var(--text-primary)]'
            }`}
          >
            <span className="flex items-center justify-center w-5 h-5 shrink-0">{item.icon}</span>
            <span className="hidden lg:block font-medium text-sm truncate">{item.label}</span>
          </div>
        ))}
      </nav>

      {/* Bottom Zone: Session Actor + Exit */}
      {(onLogout || showCloudHubUserBadge) && (
        <div className="w-full px-2.5 lg:px-4 pt-4 mt-auto border-t border-[var(--glass-border)] flex flex-col gap-2 shrink-0">
          {showCloudHubUserBadge && (
            <div
              className={`flex items-center justify-center lg:justify-start gap-3 p-2 lg:p-2.5 rounded-xl border transition-colors ${
                cloudHubActor
                  ? 'bg-amber-500/10 border-dashed border-amber-500/40'
                  : 'bg-[var(--input-bg)] border-[var(--glass-border)]'
              }`}
              title={cloudHubRawUsername}
            >
              <div
                className={`w-8 h-8 rounded-lg shrink-0 flex items-center justify-center font-bold text-xs ${
                  cloudHubActor
                    ? 'bg-amber-500/20 text-amber-400'
                    : 'bg-brand-lime/20 text-brand-lime'
                }`}
              >
                {cloudHubInitials}
              </div>
              <div className="hidden lg:flex flex-col min-w-0 overflow-hidden">
                <span className="text-xs font-semibold text-[var(--text-primary)] truncate">
                  {cloudHubDisplayUser}
                </span>
                <span
                  className={`text-[10px] font-mono uppercase truncate ${
                    cloudHubActor ? 'text-amber-400' : 'text-[var(--text-secondary)]'
                  }`}
                >
                  {cloudHubActor
                    ? t('nav.impersonatedBy', { actor: cloudHubActor, defaultValue: 'via {{actor}}' })
                    : t('nav.cloudHubSession', 'CloudHub Session')}
                </span>
              </div>
            </div>
          )}

          {onLogout && (
            <div
              onClick={onLogout}
              className={`flex items-center justify-center lg:justify-start gap-3 px-3 py-2.5 rounded-xl cursor-pointer transition-all ${
                isCloudHubSession
                  ? 'text-amber-400 hover:bg-amber-500/10'
                  : 'text-red-400 hover:bg-red-500/10'
              }`}
              title={isCloudHubSession ? t('nav.exitCloudHub', 'Disconnect and return to CloudHub') : t('nav.logout')}
            >
              <span className="flex items-center justify-center w-5 h-5 shrink-0">
                <LogoutIcon size={20} />
              </span>
              <span className="hidden lg:block font-medium text-sm">
                {isCloudHubSession ? t('nav.disconnect', 'Disconnect') : t('nav.logout')}
              </span>
            </div>
          )}
        </div>
      )}
    </div>
  );
};

export default Sidebar;
