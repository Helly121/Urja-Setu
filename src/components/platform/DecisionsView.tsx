import { usePanelLoad } from './usePanelLoad';
import React, { useState, useCallback } from 'react';
import { CheckSquare, Check, X, Play, ShieldCheck, AlertCircle } from 'lucide-react';
import type { AuthSession, PlatformDecision } from '../../types/platform';
import {
  approveDecisionApi,
  executeDecisionApi,
  fetchDecisions,
  rejectDecisionApi,
} from '../../services/controlPlaneApi';
import { canApproveOrExecuteDecision, filterItemsBySession } from '../../services/rbac';

interface DecisionsViewProps {
  session: AuthSession;
  onReplayDetected: () => void;
}

export const DecisionsView: React.FC<DecisionsViewProps> = ({ session, onReplayDetected }) => {
  const [decisions, setDecisions] = useState<PlatformDecision[]>([]);
  const [statusFilter, setStatusFilter] = useState<'all' | 'proposed' | 'approved' | 'executed' | 'rejected'>('all');

  const loadDecisions = useCallback(async (signal: AbortSignal) => {
    const res = await fetchDecisions(session);
    if (signal.aborted) return;
    if (res.isReplayMode) onReplayDetected();
    setDecisions(filterItemsBySession(res.data.decisions, session));
  }, [session, onReplayDetected]);

  const { loading, failed, refresh } = usePanelLoad(loadDecisions);

  const [commandError, setCommandError] = useState(false);
  const handleApprove = async (dec: PlatformDecision, executeNow: boolean) => {
    const res = await approveDecisionApi(session, dec.decision_id, executeNow);
    if (res.isReplayMode) onReplayDetected();
    setDecisions((prev) => prev.map((d) => (d.decision_id === dec.decision_id ? res.data : d)));
  };

  const handleReject = async (dec: PlatformDecision) => {
    const res = await rejectDecisionApi(session, dec.decision_id);
    if (res.isReplayMode) onReplayDetected();
    setDecisions((prev) => prev.map((d) => (d.decision_id === dec.decision_id ? res.data : d)));
  };

  const handleExecute = async (dec: PlatformDecision) => {
    const res = await executeDecisionApi(session, dec.decision_id);
    if (res.isReplayMode) onReplayDetected();
    setDecisions((prev) => prev.map((d) => (d.decision_id === dec.decision_id ? res.data : d)));
  };

  const visible = decisions.filter((d) => statusFilter === 'all' || d.status === statusFilter);

  if (failed) return <p role="alert">Data unavailable. Check your access. <button onClick={refresh}>Retry</button></p>;
  if (loading) return <p role="status">Loading…</p>;

  return (
    <div className="h-full overflow-y-auto p-6 space-y-5 bg-[#050B14]">
      {commandError && <p role="alert">Action unconfirmed. Refresh the decision before retrying. <button onClick={refresh}>Refresh</button></p>}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 text-xs font-mono text-[#38BDF8] uppercase tracking-wider">
            <CheckSquare className="w-4 h-4" />
            <span>Explainable Decision Engine &amp; Actuator Governance</span>
          </div>
          <h1 className="text-xl font-display font-bold text-white mt-1">
            Automated &amp; Human-in-the-Loop Decisions
          </h1>
        </div>

        <div className="flex flex-wrap gap-2">
          {(['all', 'proposed', 'approved', 'executed', 'rejected'] as const).map((st) => (
            <button
              key={st}
              type="button"
              onClick={() => setStatusFilter(st)}
              className={`px-3 py-1.5 rounded-lg text-xs font-mono uppercase border transition-colors ${
                statusFilter === st
                  ? 'bg-[#0D233D] border-[#38BDF8] text-white'
                  : 'bg-[#081322] border-[#162C4A] text-slate-400 hover:text-slate-200'
              }`}
            >
              {st}
            </button>
          ))}
        </div>
      </div>

      <div className="space-y-4">
        {visible.map((dec) => {
          const permitted = canApproveOrExecuteDecision(session, dec.vertical, dec.node_id);
          return (
            <div
              key={dec.decision_id}
              data-testid={`decision-card-${dec.decision_id}`}
              className="rounded-xl border border-[#162C4A] bg-[#081322] p-4 space-y-3"
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-display font-bold text-white">{dec.title}</span>
                    <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-[#0E1E34] text-[#38BDF8] uppercase">
                      {dec.vertical} · {dec.node_id}
                    </span>
                    <span
                      className={`text-[10px] font-mono px-2 py-0.5 rounded uppercase border ${
                        dec.risk_level === 'high'
                          ? 'bg-red-500/15 border-red-500/40 text-red-300'
                          : 'bg-emerald-500/15 border-emerald-500/40 text-emerald-300'
                      }`}
                    >
                      {dec.risk_level === 'high' ? 'HIGH IMPACT · APPROVAL REQ' : 'LOW RISK · AUTO POLICY'}
                    </span>
                  </div>
                  <p className="text-xs text-slate-300 mt-1">{dec.description}</p>
                </div>

                <div className="text-right font-mono">
                  <span
                    className={`inline-block px-2.5 py-1 rounded-md text-[11px] font-bold uppercase ${
                      dec.status === 'executed'
                        ? 'bg-[#B8FF65]/15 text-[#B8FF65] border border-[#B8FF65]/40'
                        : dec.status === 'approved'
                          ? 'bg-[#38BDF8]/15 text-[#38BDF8] border border-[#38BDF8]/40'
                          : dec.status === 'rejected'
                            ? 'bg-red-500/15 text-red-300 border border-red-500/40'
                            : 'bg-amber-500/15 text-amber-300 border border-amber-500/40'
                    }`}
                  >
                    {dec.status}
                  </span>
                  <div className="text-[10px] text-slate-400 mt-1">
                    Confidence: {(dec.confidence * 100).toFixed(1)}%
                  </div>
                </div>
              </div>

              {/* Contributing Features & Expected Benefit */}
              <div className="grid grid-cols-1 lg:grid-cols-12 gap-3 pt-1">
                <div className="lg:col-span-7 p-3 rounded-lg bg-[#050C16] border border-[#12243A] space-y-2">
                  <div className="text-[10px] font-mono text-slate-400 uppercase">
                    Top Contributing Features
                  </div>
                  {dec.contributing_features.map((cf) => (
                    <div key={cf.feature} className="space-y-1">
                      <div className="flex justify-between text-[11px] font-mono text-slate-300">
                        <span>{cf.feature}</span>
                        <span>
                          val={cf.value} · {(cf.contribution * 100).toFixed(0)}% weight
                        </span>
                      </div>
                      <div className="h-1.5 rounded-full bg-[#102033] overflow-hidden">
                        <div
                          className="h-full bg-[#38BDF8]"
                          style={{ width: `${Math.round(cf.contribution * 100)}%` }}
                        />
                      </div>
                    </div>
                  ))}
                </div>

                <div className="lg:col-span-5 p-3 rounded-lg bg-[#050C16] border border-[#12243A] flex flex-col justify-between space-y-2 text-xs font-mono">
                  <div>
                    <div className="text-[10px] text-slate-400 uppercase">Expected Benefit</div>
                    <div className="text-[#B8FF65] mt-1">{dec.expected_benefit}</div>
                  </div>
                  <div className="text-[11px] text-slate-400">
                    Actuator: <span className="text-white">{dec.actuator_command.command_type}</span> on{' '}
                    <span className="text-white">{dec.device_id}</span>
                    {dec.case_id && (
                      <div className="text-[#38BDF8] mt-0.5">Linked Theft Case: {dec.case_id}</div>
                    )}
                  </div>
                </div>
              </div>

              {/* Action Buttons (Role-Gated) */}
              <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-[#14253B]">
                <div className="text-[11px] font-mono text-slate-400">
                  ID: {dec.decision_id}
                  {dec.reviewed_by ? ` · reviewed by ${dec.reviewed_by}` : ''}
                  {dec.executed_by ? ` · executed by ${dec.executed_by}` : ''}
                </div>

                {permitted ? (
                  <div className="flex flex-wrap items-center gap-2">
                    {dec.status === 'proposed' && (
                      <>
                        <button
                          type="button"
                          onClick={() => { setCommandError(false); void handleApprove(dec, false).catch(() => setCommandError(true)); }}
                          className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-[#0E243E] hover:bg-[#15355C] border border-[#38BDF8]/50 text-[#38BDF8] text-xs font-mono font-semibold"
                        >
                          <Check className="w-3.5 h-3.5" /> Approve
                        </button>
                        <button
                          type="button"
                          onClick={() => { setCommandError(false); void handleApprove(dec, true).catch(() => setCommandError(true)); }}
                          className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-[#B8FF65] hover:bg-[#CAFF8A] text-black text-xs font-mono font-bold"
                        >
                          <Play className="w-3.5 h-3.5" /> Approve &amp; Execute
                        </button>
                        <button
                          type="button"
                          onClick={() => { setCommandError(false); void handleReject(dec).catch(() => setCommandError(true)); }}
                          className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-red-500/10 hover:bg-red-500/20 border border-red-500/40 text-red-300 text-xs font-mono"
                        >
                          <X className="w-3.5 h-3.5" /> Reject
                        </button>
                      </>
                    )}
                    {dec.status === 'approved' && (
                      <button
                        type="button"
                        onClick={() => { setCommandError(false); void handleExecute(dec).catch(() => setCommandError(true)); }}
                        className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-[#B8FF65] text-black text-xs font-mono font-bold"
                      >
                        <Play className="w-3.5 h-3.5" /> Execute Actuator
                      </button>
                    )}
                    {dec.status === 'executed' && (
                      <span className="inline-flex items-center gap-1 text-xs font-mono text-[#B8FF65]">
                        <ShieldCheck className="w-3.5 h-3.5" /> Actuator Dispatched
                      </span>
                    )}
                  </div>
                ) : (
                  <span className="inline-flex items-center gap-1 text-[11px] font-mono text-slate-500">
                    <AlertCircle className="w-3.5 h-3.5" /> Read-only for role {session.role}
                  </span>
                )}
              </div>
            </div>
          );
        })}

        {visible.length === 0 && (
          <div className="rounded-xl border border-[#162C4A] bg-[#081322] p-8 text-center text-xs font-mono text-slate-400">
            No decisions matching current filter &amp; role permissions.
          </div>
        )}
      </div>
    </div>
  );
};
