import React, { useState } from 'react';
import { Lock, Zap, X, ArrowRight, Factory, Route } from 'lucide-react';
import { DEMO_ACCOUNTS, ALL_ROLE_ACCOUNTS, type DemoAccountPreset } from '../../services/rbac';
import { loginToControlPlane } from '../../services/controlPlaneApi';
import type { AuthSession, Vertical } from '../../types/platform';

interface RoleAccessModalProps {
  isOpen: boolean;
  onClose: () => void;
  onAuthenticated: (session: AuthSession) => void;
}

const VERTICAL_OPTIONS: Array<{ id: Vertical; label: string; icon: React.FC<{ className?: string }> }> = [
  { id: 'energy', label: 'Energy Grid', icon: Zap },
  { id: 'industrial', label: 'Industrial', icon: Factory },
  { id: 'civic', label: 'Civic Intelligence', icon: Route },
];

export const RoleAccessModal: React.FC<RoleAccessModalProps> = ({
  isOpen,
  onClose,
  onAuthenticated,
}) => {
  const [selectedVertical, setSelectedVertical] = useState<Vertical>('energy');
  const [selectedPreset, setSelectedPreset] = useState<DemoAccountPreset>(DEMO_ACCOUNTS[0]);
  const [username, setUsername] = useState<string>(DEMO_ACCOUNTS[0].username);
  const [password, setPassword] = useState<string>(DEMO_ACCOUNTS[0].password);
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const pending = React.useRef<AbortController | null>(null);
  React.useEffect(() => () => pending.current?.abort(), []);

  if (!isOpen) return null;

  const handleSelectPreset = (preset: DemoAccountPreset) => {
    setSelectedPreset(preset);
    setUsername(preset.username);
    setPassword(preset.password);
    setErrorMsg(null);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (pending.current) return;
    const controller = new AbortController();
    pending.current = controller;
    setIsSubmitting(true);
    setErrorMsg(null);
    try {
      const session = await loginToControlPlane(username.trim(), password, selectedVertical,
        (url, init) => fetch(url, { ...init, signal: controller.signal }));
      if (!controller.signal.aborted) onAuthenticated(session);
    } catch (err) {
      if (!controller.signal.aborted) setErrorMsg(err instanceof Error ? err.message : 'Login failed');
    } finally {
      pending.current = null;
      if (!controller.signal.aborted) setIsSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 backdrop-blur-sm p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="role-access-title"
    >
      <div className="w-full max-w-xl rounded-xl border border-[#1E3A5F] bg-[#07111F] text-slate-100 shadow-2xl overflow-hidden">
        <div className="flex items-center justify-between px-6 py-4 border-b border-[#14243A] bg-[#060E1A]">
          <div className="flex items-center gap-2.5">
            <Lock className="w-4 h-4 text-[#38BDF8]" />
            <h2 id="role-access-title" className="text-base font-display font-semibold text-white">
              Login Window
            </h2>
          </div>
          <button
            type="button"
            onClick={() => { pending.current?.abort(); onClose(); }}
            className="p-1.5 rounded-md text-slate-400 hover:text-white hover:bg-[#102136]"
            aria-label="Close login modal"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-6 space-y-5">
          {/* Vertical Picker */}
          <div>
            <div className="text-[10px] font-mono uppercase tracking-wider text-slate-400 mb-2">
              1. Target Domain Vertical
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
              {VERTICAL_OPTIONS.map((v) => {
                const Icon = v.icon;
                const active = selectedVertical === v.id;
                return (
                  <button
                    key={v.id}
                    type="button"
                    onClick={() => {setSelectedVertical(v.id); if(selectedPreset.role!=='platform_admin'&&selectedPreset.role!=='auditor'&&selectedPreset.defaultVertical!==v.id)handleSelectPreset(DEMO_ACCOUNTS[0]);}}
                    className={`flex items-center gap-2 px-3 py-2 rounded-lg border text-xs font-medium transition-colors ${
                      active
                        ? 'bg-[#0D233D] border-[#38BDF8] text-white'
                        : 'bg-[#091526] border-[#14263E] text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    <Icon className={`w-3.5 h-3.5 ${active ? 'text-[#38BDF8]' : 'text-slate-500'}`} />
                    <span className="truncate">{v.label}</span>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Role Preset Picker */}
          <div>
            <div className="text-[10px] font-mono uppercase tracking-wider text-slate-400 mb-2">
              2. Operator / Authority Role
            </div>
            <div className="grid grid-cols-1 gap-2">
              {ALL_ROLE_ACCOUNTS.filter(acct=>acct.role==='platform_admin'||acct.role==='auditor'||acct.defaultVertical===selectedVertical).map((acct) => {
                const active = selectedPreset.username === acct.username;
                return (
                  <button
                    key={acct.username}
                    type="button"
                    onClick={() => handleSelectPreset(acct)}
                    className={`text-left px-3 py-2.5 rounded-lg border transition-all ${
                      active
                        ? 'bg-[#0D233D] border-[#B8FF65]/60 text-white'
                        : 'bg-[#091526] border-[#14263E] text-slate-300 hover:border-[#244269]'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold">{acct.label}</span>
                      <span className="text-[9px] font-mono px-1.5 py-0.5 rounded bg-[#050C16] text-[#38BDF8] border border-[#162C4A]">
                        {acct.role}
                      </span>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Credentials */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
            <label className="block">
              <span className="text-[10px] font-mono uppercase tracking-wider text-slate-400">Username</span>
              <input
                type="text"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                required
                className="mt-1 w-full px-3 py-2 rounded-lg bg-[#050C16] border border-[#182E4A] text-xs font-mono text-white focus:outline-none focus:border-[#38BDF8]"
              />
            </label>
            <label className="block">
              <span className="text-[10px] font-mono uppercase tracking-wider text-slate-400">Password</span>
              <input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                className="mt-1 w-full px-3 py-2 rounded-lg bg-[#050C16] border border-[#182E4A] text-xs font-mono text-white focus:outline-none focus:border-[#38BDF8]"
              />
            </label>
          </div>

          {errorMsg && (
            <div className="px-3 py-2 rounded-lg bg-red-500/10 border border-red-500/30 text-xs text-red-300 font-mono">
              {errorMsg}
            </div>
          )}

          <div className="flex items-center justify-end pt-2 border-t border-[#14243A]">
            <button
              type="submit"
              disabled={isSubmitting}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-[#38BDF8] hover:bg-[#60CCF9] text-[#04101E] text-xs font-mono font-bold transition-colors disabled:opacity-50"
            >
              <span>{isSubmitting ? 'Signing In...' : 'Enter Workspace'}</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
