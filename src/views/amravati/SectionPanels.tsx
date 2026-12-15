import React from 'react';
import { Check, X } from 'lucide-react';
import type {
  AttackResultsPayload,
  AuditVerifyResult,
  AuthSession,
  ImpactKpiSummary,
  PlatformDecision,
  PrivacyLedgerVertical,
} from '../../types/platform';
import type { AmravatiSection } from '../../constants/navigation';
import { canApproveOrExecuteDecision } from '../../services/rbac';
import type { EnclaveRuntimeRow } from './useAmravatiData';

interface SectionPanelsProps {
  activeSection: AmravatiSection;
  onChangeSection: (section: AmravatiSection) => void;
  selectedSiteId: string | null;
  onClearSiteFilter: () => void;
  sites: EnclaveRuntimeRow[];
  decisions: PlatformDecision[];
  session: AuthSession;
  onDecisionAction: (decisionId: string, action: 'approve' | 'reject') => void;
  ledgers: Record<string, PrivacyLedgerVertical>;
  secAggOn: boolean;
  onToggleSecAgg: () => void;
  auditIntegrity: AuditVerifyResult;
  attackResults: AttackResultsPayload;
  kpis: ImpactKpiSummary;
  draining: boolean;
}

const TABS: Array<{ id: AmravatiSection; label: string }> = [
  { id: 'fleet', label: 'Edge Fleet' },
  { id: 'decisions', label: 'Decisions' },
  { id: 'privacy', label: 'Privacy & Security' },
  { id: 'kpis', label: 'Impact KPIs' },
];

export const SectionPanels: React.FC<SectionPanelsProps> = ({
  activeSection,
  onChangeSection,
  selectedSiteId,
  onClearSiteFilter,
  sites,
  decisions,
  session,
  onDecisionAction,
  ledgers,
  secAggOn,
  onToggleSecAgg,
  auditIntegrity,
  attackResults,
  kpis,
  draining,
}) => {
  const filteredSites = selectedSiteId
    ? sites.filter((s) => s.site.id === selectedSiteId)
    : sites;
  const filteredDecisions = selectedSiteId
    ? decisions.filter((d) => d.node_id === selectedSiteId || d.device_id === selectedSiteId)
    : decisions;

  const kbSaved = (kpis.raw_bytes_not_transmitted / 1024).toFixed(1);

  return (
    <div className="rounded-xl border border-[#162C4A] bg-[#07111F] flex flex-col overflow-hidden">
      {/* Tab Strip Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-1.5 border-b border-[#14243A] bg-[#060E1A]">
        <div className="flex items-center gap-1" role="tablist" aria-label="Amravati Command Sections">
          {TABS.map((t) => {
            const active = activeSection === t.id;
            return (
              <button
                key={t.id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => onChangeSection(t.id)}
                className={`px-3 py-1 rounded-md text-xs font-mono transition-colors ${
                  active
                    ? 'bg-[#0D233D] text-white border border-[#14B8A6]/60 font-semibold'
                    : 'text-slate-400 hover:text-slate-200 border border-transparent'
                }`}
              >
                {t.label}
              </button>
            );
          })}
        </div>

        <div className="flex items-center gap-3 text-[11px] font-mono">
          {draining && <span className="text-[#14B8A6]">Replaying queued buffers -&gt; 0</span>}
          {selectedSiteId && (
            <button
              type="button"
              onClick={onClearSiteFilter}
              className="px-2 py-0.5 rounded bg-[#0D233D] text-[#14B8A6] border border-[#1E3A5F]"
            >
              Filtered: {selectedSiteId} ×
            </button>
          )}
        </div>
      </div>

      {/* Compact Scrollable Body (max ~240px to keep 1280x720 clean) */}
      <div className="p-3 max-h-[235px] overflow-y-auto">
        {activeSection === 'fleet' && (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[11px] font-mono">
              <thead className="text-slate-400 border-b border-[#14253B]">
                <tr>
                  <th className="py-1.5 pr-3">Node</th>
                  <th className="py-1.5 pr-3">Lane</th>
                  <th className="py-1.5 pr-3">CPU%</th>
                  <th className="py-1.5 pr-3">RAM</th>
                  <th className="py-1.5 pr-3">Latency p95</th>
                  <th className="py-1.5 pr-3">Model</th>
                  <th className="py-1.5 pr-3">Buffer</th>
                  <th className="py-1.5">State</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#102033] text-slate-200">
                {filteredSites.map((row) => (
                  <tr key={row.site.id}>
                    <td className="py-1.5 pr-3 font-semibold text-white">
                      {row.site.id}{' '}
                      <span className="text-slate-400 font-normal">({row.site.name})</span>
                    </td>
                    <td className="py-1.5 pr-3 uppercase text-slate-300">{row.site.lane}</td>
                    <td className="py-1.5 pr-3">{row.cpuPercent.toFixed(1)}%</td>
                    <td className="py-1.5 pr-3">{row.memoryMb} MB</td>
                    <td className="py-1.5 pr-3">{row.latencyP95Ms.toFixed(3)} ms</td>
                    <td className="py-1.5 pr-3 text-[#14B8A6]">{row.modelVersion}</td>
                    <td className="py-1.5 pr-3">{row.bufferDepth}</td>
                    <td className="py-1.5">
                      <span
                        className={
                          row.status === 'offline_buffered'
                            ? 'text-amber-300'
                            : row.alertActive
                              ? 'text-[#F59E0B] font-bold'
                              : 'text-[#14B8A6]'
                        }
                      >
                        {row.status === 'offline_buffered'
                          ? 'offline_buffered'
                          : row.alertActive
                            ? 'alert'
                            : 'online'}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {activeSection === 'decisions' && (
          <div className="space-y-2">
            {filteredDecisions.map((dec) => {
              const canAct = canApproveOrExecuteDecision(session, dec.vertical, dec.node_id);
              return (
                <div
                  key={dec.decision_id}
                  className="p-2.5 rounded-lg bg-[#050C16] border border-[#14253B] flex flex-wrap items-center justify-between gap-2 text-xs font-mono"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-white font-semibold truncate">{dec.title}</span>
                      <span className="text-[10px] px-1.5 py-0.5 rounded bg-[#0D233D] text-slate-300 uppercase">
                        {dec.vertical} · {dec.status}
                      </span>
                      <span className="text-[10px] text-slate-400">
                        conf {(dec.confidence * 100).toFixed(0)}%
                      </span>
                    </div>
                    <div className="text-[11px] text-slate-400 truncate mt-0.5">
                      {dec.expected_benefit}
                    </div>
                  </div>

                  {dec.status === 'proposed' && (
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        disabled={!canAct}
                        onClick={() => onDecisionAction(dec.decision_id, 'approve')}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-[#14B8A6] disabled:bg-[#102033] disabled:text-slate-500 text-black text-[11px] font-bold"
                      >
                        <Check className="w-3 h-3" /> Approve
                      </button>
                      <button
                        type="button"
                        disabled={!canAct}
                        onClick={() => onDecisionAction(dec.decision_id, 'reject')}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded border border-[#1E3A5F] text-slate-300 disabled:opacity-40 text-[11px]"
                      >
                        <X className="w-3 h-3" /> Reject
                      </button>
                    </div>
                  )}
                </div>
              );
            })}
            {filteredDecisions.length === 0 && (
              <div className="text-xs font-mono text-slate-400 py-4 text-center">
                No decisions for selected node.
              </div>
            )}
          </div>
        )}

        {activeSection === 'privacy' && (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-3 text-xs font-mono">
            <div className="lg:col-span-5 space-y-2">
              <div className="p-2.5 rounded-lg bg-[#050C16] border border-[#14253B] space-y-1.5">
                <div className="text-[10px] text-slate-400 uppercase">Epsilon Ledger (per lane)</div>
                {(['energy', 'industrial', 'civic'] as const).map((v) => {
                  const row = ledgers[v];
                  return (
                    <div key={v} className="flex justify-between text-[11px]">
                      <span className="uppercase text-slate-300">{v}</span>
                      <span className="text-[#14B8A6]">
                        ε = {row?.epsilon_spent?.toFixed(2) ?? '6.85'} / {row?.budget_threshold ?? 80} ({row?.rounds_completed ?? 10} rds)
                      </span>
                    </div>
                  );
                })}
              </div>

              <div className="p-2.5 rounded-lg bg-[#050C16] border border-[#14253B] flex flex-wrap items-center justify-between gap-2 text-[11px]">
                <button
                  type="button"
                  onClick={onToggleSecAgg}
                  className="text-left text-slate-300 hover:text-white"
                >
                  Secure Agg (X25519):{' '}
                  <span className={secAggOn ? 'text-[#A855F7] font-bold' : 'text-amber-300'}>
                    {secAggOn ? 'ON' : 'OFF'}
                  </span>
                </button>
                <span className="text-slate-400">
                  Audit log (Ed25519/SHA-256):{' '}
                  <span className={auditIntegrity.valid ? 'text-[#14B8A6]' : 'text-amber-300'}>
                    {auditIntegrity.valid ? `verified (${auditIntegrity.entries_checked})` : 'tampered'}
                  </span>
                </span>
              </div>
            </div>

            <div className="lg:col-span-7 p-2.5 rounded-lg bg-[#050C16] border border-[#14253B] space-y-2">
              <div className="text-[10px] text-slate-400 uppercase">
                Empirical Attack Results (attackResults.json · Simulated)
              </div>
              {Object.entries(attackResults.regimes).map(([regime, m]) => {
                const corr = Math.max(0, m.gradient_inversion.diurnal_shape_correlation);
                return (
                  <div key={regime} className="space-y-0.5 text-[11px]">
                    <div className="flex justify-between text-slate-300">
                      <span>{regime}</span>
                      <span>
                        Inversion corr {m.gradient_inversion.diurnal_shape_correlation.toFixed(3)} · L2 err{' '}
                        {m.gradient_inversion.l2_reconstruction_error.toFixed(2)} · MIA AUC{' '}
                        {m.membership_inference.mia_roc_auc.toFixed(2)}
                      </span>
                    </div>
                    <div className="h-1.5 rounded bg-[#102033] overflow-hidden">
                      <div
                        className="h-full bg-[#A855F7]"
                        style={{ width: `${Math.max(4, Math.round(corr * 100))}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {activeSection === 'kpis' && (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-3 text-xs font-mono">
            <div className="lg:col-span-8 grid grid-cols-2 sm:grid-cols-4 gap-2.5">
              <div className="p-2.5 rounded-lg bg-[#050C16] border border-[#14253B]">
                <div className="text-[10px] text-slate-400">DOWNTIME AVOIDED</div>
                <div className="text-lg font-bold text-[#F59E0B] mt-1">
                  {kpis.downtime_avoided_min.toFixed(0)} min
                </div>
              </div>
              <div className="p-2.5 rounded-lg bg-[#050C16] border border-[#14253B]">
                <div className="text-[10px] text-slate-400">DELAY REDUCTION</div>
                <div className="text-lg font-bold text-[#14B8A6] mt-1">
                  {kpis.delay_reduction_pct.toFixed(1)}%
                </div>
              </div>
              <div className="p-2.5 rounded-lg bg-[#050C16] border border-[#14253B]">
                <div className="text-[10px] text-slate-400">ENERGY SAVED</div>
                <div className="text-lg font-bold text-[#14B8A6] mt-1">
                  {kpis.energy_saved_kwh.toFixed(1)} kWh
                </div>
              </div>
              <div className="p-2.5 rounded-lg bg-[#050C16] border border-[#14253B]">
                <div className="text-[10px] text-slate-400">RAW NOT SENT</div>
                <div className="text-lg font-bold text-white mt-1">{kbSaved} KB</div>
              </div>
            </div>

            {/* Compact Before / After Mini Chart (Plain SVG) */}
            <div className="lg:col-span-4 p-2.5 rounded-lg bg-[#050C16] border border-[#14253B] flex flex-col justify-between">
              <div className="text-[10px] text-slate-400 uppercase mb-1">
                Signal Delay Before / After (s)
              </div>
              <svg viewBox="0 0 220 56" className="w-full h-14">
                <text x="4" y="18" fill="#94A3B8" fontSize="10" fontFamily="JetBrains Mono, monospace">
                  Before
                </text>
                <rect x="52" y="8" width="132" height="12" rx="2" fill="#475569" />
                <text x="190" y="18" fill="#CBD5E1" fontSize="10" fontFamily="JetBrains Mono, monospace">
                  38.4s
                </text>

                <text x="4" y="42" fill="#14B8A6" fontSize="10" fontFamily="JetBrains Mono, monospace">
                  After
                </text>
                <rect x="52" y="32" width="108" height="12" rx="2" fill="#14B8A6" />
                <text x="166" y="42" fill="#14B8A6" fontSize="10" fontFamily="JetBrains Mono, monospace">
                  {(38.4 * (1 - kpis.delay_reduction_pct / 100)).toFixed(1)}s
                </text>
              </svg>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
