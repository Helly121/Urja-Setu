import { usePanelLoad } from './usePanelLoad';
import React, { useState, useCallback } from 'react';
import { ShieldAlert, Lock, CheckCircle2, XCircle, RefreshCw, EyeOff } from 'lucide-react';
import type {
  AttackResultsPayload,
  AuditEntry,
  AuditVerifyResult,
  AuthSession,
  PrivacyLedgerVertical,
} from '../../types/platform';
import { fetchSecurityCenterData } from '../../services/controlPlaneApi';
import { ATTACK_RESULTS, REPLAY_AUDIT, REPLAY_LEDGER } from '../../data/replaySnapshot';

interface PrivacySecurityCenterViewProps {
  session: AuthSession;
  onReplayDetected: () => void;
}

const REGIME_LABELS: Record<string, string> = {
  no_protection: 'No Protection',
  clipping_only: 'L2 Clipping Only',
  clipping_plus_dp: 'Clipping + DP (σ=0.5)',
  clipping_plus_dp_plus_secagg: 'Clipping + DP + SecAgg',
};

// Deterministic X25519 pairwise mask visualization numbers (masks sum to 0.000 exactly)
const UNMASKED_UPDATES = [
  { node: 'NR', vals: [0.412, -0.285, 0.194] },
  { node: 'WR', vals: [0.308, -0.195, 0.226] },
  { node: 'SR', vals: [0.24, -0.12, 0.18] },
];
const PAIRWISE_MASKS = [
  { node: 'NR', mask: [14.821, -22.419, 9.104] },
  { node: 'WR', mask: [-6.311, 15.104, -12.712] },
  { node: 'SR', mask: [-8.51, 7.315, 3.608] },
];

export const PrivacySecurityCenterView: React.FC<PrivacySecurityCenterViewProps> = ({
  session,
  onReplayDetected,
}) => {
  const [ledgers, setLedgers] = useState<Record<string, PrivacyLedgerVertical>>(REPLAY_LEDGER);
  const [integrity, setIntegrity] = useState<AuditVerifyResult>(REPLAY_AUDIT.integrity);
  const [auditEntries, setAuditEntries] = useState<AuditEntry[]>(REPLAY_AUDIT.recent_entries);
  const [attackResults, setAttackResults] = useState<AttackResultsPayload>(ATTACK_RESULTS);
  const [secAggEnabled, setSecAggEnabled] = useState<boolean>(true);

  const loadSecurity = useCallback(async (signal: AbortSignal) => {
    const res = await fetchSecurityCenterData(session);
    if (signal.aborted) return;
    if (res.isReplayMode) onReplayDetected();
    setLedgers(res.data.ledgers);
    setIntegrity(res.data.integrity);
    setAuditEntries(res.data.recentEntries);
    setAttackResults(res.data.attackResults);
  }, [session, onReplayDetected]);

  const { loading, failed, refresh } = usePanelLoad(loadSecurity);

  const aggregateSum = [0, 1, 2].map((col) =>
    UNMASKED_UPDATES.reduce((acc, row) => acc + row.vals[col], 0),
  );

  if (failed) return <p role="alert">Data unavailable. Check your access. <button onClick={refresh}>Retry</button></p>;
  if (loading) return <p role="status">Loading…</p>;

  return (
    <div className="h-full overflow-y-auto p-6 space-y-6 bg-[#050B14]">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 text-xs font-mono text-[#38BDF8] uppercase tracking-wider">
            <ShieldAlert className="w-4 h-4" />
            <span>Provable Privacy &amp; Cryptographic Integrity • Phase 5</span>
          </div>
          <h1 className="text-xl font-display font-bold text-white mt-1">
            Privacy &amp; Security Center
          </h1>
        </div>
        <button
          type="button"
          onClick={() => refresh()}
          className="inline-flex items-center gap-2 px-3 py-2 rounded-lg bg-[#0A1828] border border-[#1E3A5F] text-xs font-mono text-slate-200"
        >
          <RefreshCw className="w-3.5 h-3.5 text-[#38BDF8]" />
          <span>Verify Security State</span>
        </button>
      </div>

      {/* 1. Per-Vertical Privacy Budget Ledger */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {Object.entries(ledgers).map(([vertical, info]) => {
          const pct = Math.min(100, Math.round((info.epsilon_spent / Math.max(info.budget_threshold, 1)) * 100));
          return (
            <div key={vertical} className="rounded-xl border border-[#162C4A] bg-[#081322] p-4 space-y-2.5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-mono uppercase text-[#38BDF8] font-bold">{vertical} Ledger</span>
                <span
                  className={`text-[10px] font-mono px-2 py-0.5 rounded ${
                    info.paused
                      ? 'bg-red-500/15 text-red-300 border border-red-500/40'
                      : 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/40'
                  }`}
                >
                  {info.paused ? 'BUDGET PAUSED' : 'WITHIN BUDGET'}
                </span>
              </div>
              <div className="text-lg font-mono font-bold text-white">
                ε = {info.epsilon_spent.toFixed(2)}{' '}
                <span className="text-xs text-slate-400 font-normal">/ {info.budget_threshold.toFixed(1)}</span>
              </div>
              <div className="h-2 rounded-full bg-[#102033] overflow-hidden">
                <div
                  className={`h-full ${info.budget_alert ? 'bg-red-500' : 'bg-[#B8FF65]'}`}
                  style={{ width: `${pct}%` }}
                />
              </div>
              <div className="text-[11px] font-mono text-slate-400">
                {info.rounds_completed} FL rounds · alert={String(info.budget_alert)}
              </div>
            </div>
          );
        })}
      </div>

      {/* 2. Secure Aggregation Visual (Masked vs Unmasked Updates) */}
      <div className="rounded-xl border border-[#162C4A] bg-[#081322] p-4 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2 text-xs font-mono text-[#B8FF65] uppercase">
              <EyeOff className="w-4 h-4" />
              <span>X25519 Pairwise-Mask Secure Aggregation Visualizer</span>
            </div>
            <p className="text-xs text-slate-400 mt-0.5">
              When ON, each node adds pairwise PRG masks derived from X25519 shared keys; server sees noise per upload, yet masks cancel to 0.000 in the aggregate.
            </p>
          </div>
          <button
            type="button"
            onClick={() => setSecAggEnabled((v) => !v)}
            className={`px-3.5 py-1.5 rounded-lg text-xs font-mono font-bold border transition-colors ${
              secAggEnabled
                ? 'bg-[#B8FF65] text-black border-[#B8FF65]'
                : 'bg-red-500/15 text-red-300 border-red-500/40'
            }`}
          >
            Secure Aggregation: {secAggEnabled ? 'ON (Masked)' : 'OFF (Raw Clipped Δ)'}
          </button>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-4 gap-3 text-xs font-mono">
          {UNMASKED_UPDATES.map((row, idx) => {
            const shown = row.vals.map((v, c) =>
              secAggEnabled ? Number((v + PAIRWISE_MASKS[idx].mask[c]).toFixed(3)) : v,
            );
            return (
              <div key={row.node} className="p-3 rounded-lg bg-[#050C16] border border-[#12243A]">
                <div className="text-[10px] text-slate-400">
                  SERVER SEES FROM <span className="text-[#38BDF8] font-bold">{row.node}</span>
                </div>
                <div className="mt-1.5 text-white font-semibold">
                  [{shown.map((x) => (x >= 0 ? `+${x}` : `${x}`)).join(', ')}]
                </div>
                <div className="text-[10px] text-slate-500 mt-1">
                  {secAggEnabled ? 'Obfuscated by ±PRG(K_ij)' : 'Individual update exposed'}
                </div>
              </div>
            );
          })}

          <div className="p-3 rounded-lg bg-[#0B1E32] border border-[#38BDF8]/50">
            <div className="text-[10px] text-[#B8FF65] font-bold">AGGREGATE Σ Δ_k (EXACT)</div>
            <div className="mt-1.5 text-white font-bold">
              [{aggregateSum.map((x) => (x >= 0 ? `+${x.toFixed(3)}` : x.toFixed(3))).join(', ')}]
            </div>
            <div className="text-[10px] text-[#38BDF8] mt-1">Pairwise masks canceled (diff ≈ 0.000)</div>
          </div>
        </div>
      </div>

      {/* 3. Attack Demo Chart (Honest Empirical Measurements from attackResults.json) */}
      <div className="rounded-xl border border-[#162C4A] bg-[#081322] p-4 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="flex items-center gap-2 text-xs font-mono text-[#38BDF8] uppercase">
              <Lock className="w-4 h-4" />
              <span>Empirical Privacy Attack Benchmark (attackResults.json)</span>
            </div>
            <p className="text-xs text-slate-400 mt-0.5">{attackResults.metadata.note}</p>
          </div>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          {Object.entries(attackResults.regimes).map(([key, metrics]) => {
            const corr = metrics.gradient_inversion.diurnal_shape_correlation;
            const corrPct = Math.round(Math.max(0, corr) * 100);
            const miaAuc = metrics.membership_inference.mia_roc_auc;
            return (
              <div key={key} className="p-3.5 rounded-lg bg-[#050C16] border border-[#14253B] space-y-2.5 text-xs font-mono">
                <div className="flex items-center justify-between">
                  <span className="font-bold text-white">{REGIME_LABELS[key] ?? key}</span>
                  <span className="text-slate-400">
                    L2 Error: <span className="text-[#B8FF65] font-bold">{metrics.gradient_inversion.l2_reconstruction_error}</span>
                  </span>
                </div>

                <div>
                  <div className="flex justify-between text-[11px] text-slate-300 mb-1">
                    <span>Gradient Inversion Load-Curve Corr</span>
                    <span>{corr.toFixed(4)}</span>
                  </div>
                  <div className="h-2 rounded-full bg-[#102033] overflow-hidden">
                    <div
                      className={`h-full ${corr > 0.7 ? 'bg-red-500' : corr > 0.3 ? 'bg-amber-400' : 'bg-emerald-400'}`}
                      style={{ width: `${Math.max(4, corrPct)}%` }}
                    />
                  </div>
                </div>

                <div className="flex justify-between text-[11px] text-slate-400 pt-1 border-t border-[#102033]">
                  <span>MIA ROC-AUC: <span className="text-white">{miaAuc.toFixed(4)}</span></span>
                  <span>MIA Advantage: <span className="text-white">{metrics.membership_inference.mia_advantage.toFixed(4)}</span></span>
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* 4. Hash-Chained Ed25519 Audit Log Verifier */}
      <div className="rounded-xl border border-[#162C4A] bg-[#081322] p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-xs font-mono uppercase">
            {integrity.valid ? (
              <CheckCircle2 className="w-4 h-4 text-[#B8FF65]" />
            ) : (
              <XCircle className="w-4 h-4 text-red-400" />
            )}
            <span className={integrity.valid ? 'text-[#B8FF65]' : 'text-red-400'}>
              SHA-256 Hash-Chained Audit Log: {integrity.valid ? 'VERIFIED INTACT' : 'TAMPER DETECTED'} ({integrity.entries_checked} entries)
            </span>
          </div>
          <span className="text-[11px] font-mono text-slate-400">Ed25519 + Nonce Anti-Replay</span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-[11px] font-mono">
            <thead className="text-slate-400 border-b border-[#14253B]">
              <tr>
                <th className="py-2 pr-3">#</th>
                <th className="py-2 pr-3">Actor</th>
                <th className="py-2 pr-3">Action</th>
                <th className="py-2 pr-3">FL Round</th>
                <th className="py-2 pr-3">Checksum</th>
                <th className="py-2">Entry Hash</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#102033] text-slate-300">
              {auditEntries.map((e) => (
                <tr key={e.index}>
                  <td className="py-2 pr-3 text-slate-500">{e.index}</td>
                  <td className="py-2 pr-3 text-[#38BDF8]">{e.actor}</td>
                  <td className="py-2 pr-3">{e.action}</td>
                  <td className="py-2 pr-3">{e.fl_round}</td>
                  <td className="py-2 pr-3 text-slate-400">{e.checksum.slice(0, 12)}…</td>
                  <td className="py-2 text-[#B8FF65]">{e.entry_hash.slice(0, 14)}…</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
