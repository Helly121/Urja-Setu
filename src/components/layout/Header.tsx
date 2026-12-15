import React from 'react';
import { UrjaSetuLogo } from '../common/UrjaSetuLogo';
import { ROLE_BADGE_LABELS } from '../../services/rbac';
import type { AuthSession } from '../../types/platform';
import { LogOut, Wifi, WifiOff } from 'lucide-react';

interface HeaderProps {
  onReturnToLanding?: () => void;
  session?: AuthSession;
  onSwitchRole?: () => void;
}

export const Header: React.FC<HeaderProps> = ({
  onReturnToLanding,
  session,
  onSwitchRole,
}) => {
  return (
    <header className="relative flex items-center justify-between h-16 px-6 border-b border-[#14243A] bg-[#060E1A]/95 backdrop-blur-md z-20 shrink-0">
      <div className="w-48 hidden sm:flex items-center gap-2">
        {session && (
          <span
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[10px] font-mono border ${
              session.isReplayMode
                ? 'bg-amber-500/10 border-amber-500/40 text-amber-300'
                : 'bg-emerald-500/10 border-emerald-500/40 text-emerald-300'
            }`}
          >
            {session.isReplayMode ? <WifiOff className="w-3 h-3" /> : <Wifi className="w-3 h-3" />}
            {session.isReplayMode ? 'REPLAY MODE' : 'LIVE API'}
          </span>
        )}
      </div>

      <UrjaSetuLogo
        size="md"
        showDescriptor={true}
        onClick={onReturnToLanding}
        className="cursor-pointer"
      />

      <div className="w-56 flex items-center justify-end gap-2">
        {session && (
          <>
            <span
              data-testid="role-badge"
              className="px-2 py-1 rounded-md bg-[#0C1D33] border border-[#1E3A5F] text-[10px] font-mono font-semibold text-[#38BDF8] truncate"
            >
              {ROLE_BADGE_LABELS[session.role]}
            </span>
            {onSwitchRole && (
              <button
                type="button"
                onClick={onSwitchRole}
                className="p-1.5 rounded-md text-slate-400 hover:text-white hover:bg-[#102136] border border-transparent hover:border-[#1E3352] transition-colors"
                title="Switch role / return to login"
                aria-label="Switch role"
              >
                <LogOut className="w-3.5 h-3.5" />
              </button>
            )}
          </>
        )}
      </div>
    </header>
  );
};
