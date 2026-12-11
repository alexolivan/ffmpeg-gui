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
    <div className="w-20 lg:w-64 h-screen bg-card-bg border-r border-[var(--glass-border)] flex flex-col items-center py-8 transition-colors duration-300">
      <div 
        className="w-12 h-12 rounded-2xl flex items-center justify-center mb-6 shadow-lg cursor-pointer transition-all hover:scale-110 overflow-hidden" 
        style={!logoPath ? { backgroundColor: accentColor, boxShadow: `0 10px 20px ${accentColor}33` } : undefined}
        onClick={() => onViewChange(items.some((i) => i.id === 'dashboard') ? 'dashboard' : (items[0]?.id || 'dashboard'))}
      >
        {logoPath ? (
          <img src={logoPath} alt="Logo" className="w-full h-full object-contain" />
        ) : (
          <span className="text-black font-black text-xl">{logoText}</span>
        )}
      </div>

      <div
        className="w-full px-2 lg:px-4 mb-5"
        title={fullNodeTitle}
      >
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
      
      <div className="flex-1 flex flex-col gap-6 w-full px-4">
        {items.map((item) => (
          <div 
            key={item.id}
            onClick={() => onViewChange(item.id)}
            className={`flex items-center gap-4 p-3 rounded-2xl cursor-pointer transition-all ${activeView === item.id ? 'bg-white/10 text-brand-lime' : 'text-text-secondary hover:bg-white/5'}`}
          >
            <span className="flex items-center justify-center w-6 h-6">{item.icon}</span>
            <span className="hidden lg:block font-medium">{item.label}</span>
          </div>
        ))}
      </div>

      {(onLogout || showCloudHubUserBadge) && (
        <div className="w-full px-4 mt-auto flex flex-col gap-3">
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
              className={`flex items-center gap-4 p-3 rounded-2xl cursor-pointer transition-all ${
                isCloudHubSession 
                  ? 'text-amber-400 hover:bg-amber-500/10' 
                  : 'text-red-400 hover:bg-red-500/10'
              }`}
              title={isCloudHubSession ? t('nav.exitCloudHub', 'Disconnect and return to CloudHub') : t('nav.logout')}
            >
              <span className="flex items-center justify-center w-6 h-6">
                <LogoutIcon size={20} />
              </span>
              <span className="hidden lg:block font-medium">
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
