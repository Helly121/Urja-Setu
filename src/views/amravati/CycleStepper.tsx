import React, { useState } from 'react';
import { Check, ChevronDown, ChevronUp, Lock, RotateCcw } from 'lucide-react';
import type { AuthSession, ImpactKpiSummary } from '../../types/platform';
import { canApproveOrExecuteDecision } from '../../services/rbac';
import { CYCLE_STEPS, type CycleStepMeta, type ScenarioEvidence24h, type ScenarioSpec } from './amravatiSites';
import type { CycleState } from './useAmravatiData';
import styles from './Amravati.module.css';

interface CycleStepperProps {
  cycle: CycleState;
  scenario: ScenarioSpec;
  stepMeta: CycleStepMeta;
  session: AuthSession;
  kpis: ImpactKpiSummary;
  onApproveAndAct: () => void;
  onRestart: () => void;
}

const EvidenceChart24h: React.FC<{ evidence: ScenarioEvidence24h; highlightAnomaly: boolean }> = ({
  evidence,
  highlightAnomaly,
}) => {
  const w = 320;
  const h = 92;
  const padL = 26;
  const padR = 8;
  const padT = 12;
  const padB = 18;
  const plotW = w - padL - padR;
  const plotH = h - padT - padB;

  const allVals = [...evidence.baseline, ...evidence.observed];
  const minVal = Math.min(...allVals, 0);
  const maxVal = Math.max(...allVals, 1) * 1.08;
  const span = Math.max(maxVal - minVal, 0.1);

  const xAt = (hr: number) => padL + (hr / 23) * plotW;
  const yAt = (v: number) => padT + plotH - ((v - minVal) / span) * plotH;

  const baselinePts = evidence.baseline.map((v, i) => `${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`).join(' ');
  const observedPts = evidence.observed.map((v, i) => `${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`).join(' ');

  const winX = xAt(evidence.anomalyStartHour);
  const winW = Math.max(8, xAt(evidence.anomalyEndHour) - winX);

  return (
    <div className="rounded-lg bg-[#040912] border border-[#12243B] p-2 space-y-1">
      <div className="flex items-center justify-between gap-2 text-[11px]">
        <span className="text-slate-200 font-medium truncate">{evidence.metricTitle}</span>
        <span className={`${styles.mono} text-[10px] text-slate-400 shrink-0`}>
          00h–23h ({evidence.unit})
        </span>
      </div>

      <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-[84px]" role="img" aria-label={evidence.metricTitle}>
        {/* Horizontal gridlines */}
        {[0.25, 0.5, 0.75].map((frac) => {
          const y = padT + plotH * frac;
          return <line key={frac} x1={padL} y1={y} x2={w - padR} y2={y} stroke="#102033" strokeWidth="1" />;
        })}

        {/* Anomalous window shading */}
        <rect
          x={winX}
          y={padT}
          width={winW}
          height={plotH}
          fill={highlightAnomaly ? 'rgba(245, 158, 11, 0.22)' : 'rgba(245, 158, 11, 0.11)'}
          stroke={highlightAnomaly ? '#F59E0B' : 'none'}
          strokeDasharray="2 2"
          strokeWidth="0.8"
        />

        {/* Baseline polyline */}
        <polyline
          fill="none"
          stroke="#64748B"
          strokeWidth="1.4"
          strokeDasharray="3 3"
          points={baselinePts}
        />

        {/* Observed polyline */}
        <polyline fill="none" stroke="#F59E0B" strokeWidth="1.9" points={observedPts} />

        {/* Y-axis min/max & X-axis labels */}
        <text x={padL - 4} y={padT + 6} textAnchor="end" fill="#94A3B8" fontSize="8.5" fontFamily="JetBrains Mono, monospace">
          {maxVal.toFixed(0)}
        </text>
        <text x={padL - 4} y={padT + plotH} textAnchor="end" fill="#94A3B8" fontSize="8.5" fontFamily="JetBrains Mono, monospace">
          {minVal.toFixed(0)}
        </text>
        <text x={padL} y={h - 4} fill="#94A3B8" fontSize="8.5" fontFamily="JetBrains Mono, monospace">
          00:00
        </text>
        <text x={xAt(12)} y={h - 4} textAnchor="middle" fill="#94A3B8" fontSize="8.5" fontFamily="JetBrains Mono, monospace">
          12:00
        </text>
        <text x={w - padR} y={h - 4} textAnchor="end" fill="#94A3B8" fontSize="8.5" fontFamily="JetBrains Mono, monospace">
          23:00
        </text>
      </svg>

      <div className="flex items-center justify-between text-[10px] text-slate-400">
        <span className="inline-flex items-center gap-3">
          <span className="inline-flex items-center gap-1">
            <span className="w-3 border-t border-dashed border-slate-400" /> Baseline
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="w-3 border-t-2 border-[#F59E0B]" /> Affected site
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="w-2.5 h-2.5 rounded-sm bg-[#F59E0B]/25 border border-[#F59E0B]/60" /> Anomaly window
          </span>
        </span>
        <span>Simulated</span>
      </div>
    </div>
  );
};

export const CycleStepper: React.FC<CycleStepperProps> = ({
  cycle,
  scenario,
  stepMeta,
  session,
  kpis,
  onApproveAndAct,
  onRestart,
}) => {
  const [showPayload, setShowPayload] = useState<boolean>(false);
  const canApprove = canApproveOrExecuteDecision(session, scenario.vertical, scenario.targetSiteId);

  const wirePreview = (() => {
    switch (cycle.step) {
      case 1:
        return {
          crossing_hub_network: false,
          local_enclave_only: true,
          site: scenario.targetDisplayId,
          device: scenario.targetDisplayDeviceId,
          raw_bytes_sent_off_node: 0,
        };
      case 2:
        return {
          topic: `urjasetu/${scenario.vertical}/${scenario.targetDisplayId}/edge-output`,
          device_id: scenario.targetDisplayDeviceId,
          anomaly_score: scenario.detectScore,
          inference_latency_ms: scenario.detectLatencyMs,
          raw_fields_present: false,
        };
      case 3:
        return {
          fl_client: scenario.targetDisplayId,
          l2_clipped_norm_C: 1.0,
          masking: 'X25519 pairwise PRG',
          signed: 'Ed25519 + nonce',
          raw_bytes_sent: 0,
          epsilon_spent: cycle.epsilonSpent,
        };
      case 4:
        return {
          hub: 'AMR-HUB',
          dp_gaussian_sigma: 0.5,
          secagg_masks_canceled: true,
          global_model_version: `edge-onnx-int8-v1.${cycle.modelMinorVersion}`,
        };
      case 5:
        return {
          decision_id: scenario.decisionId,
          action: scenario.actionCommand,
          confidence: scenario.confidence,
          requires_approval: true,
        };
      case 6:
        return {
          topic: 'urjasetu/control/actuators',
          command_type: scenario.actionCommand,
          target: scenario.targetDisplayDeviceId,
          status: cycle.actedInCycle ? 'executed' : 'awaiting_approval',
        };
      case 7:
        return {
          downtime_avoided_min: kpis.downtime_avoided_min,
          delay_reduction_pct: kpis.delay_reduction_pct,
          theft_cases_opened: cycle.theftCasesOpened,
          energy_saved_kwh: kpis.energy_saved_kwh,
          raw_bytes_not_transmitted: kpis.raw_bytes_not_transmitted,
        };
    }
  })();

  return (
    <div className="h-full min-h-0 rounded-xl border border-[#162C4A] bg-[#07111F] p-3 flex flex-col justify-between gap-2 overflow-y-auto">
      {/* B3: 7-Step Horizontal Progress Rail with Numbered Icons & Checkmarks */}
      <div className="relative pt-0.5 pb-1 shrink-0">
        <div className="absolute left-[7%] right-[7%] top-3.5 h-[2px] bg-[#162C4A]" aria-hidden="true">
          <div
            className="h-full bg-[#14B8A6] transition-all duration-300"
            style={{ width: `${((cycle.step - 1) / 6) * 100}%` }}
          />
        </div>
        <div className="relative grid grid-cols-7 gap-0.5">
          {CYCLE_STEPS.map((st) => {
            const active = st.step === cycle.step;
            const done = st.step < cycle.step || (st.step === 6 && cycle.actedInCycle && cycle.step !== 6);
            return (
              <div key={st.step} className="flex flex-col items-center gap-1 min-w-0">
                <span
                  className={`${styles.mono} w-6 h-6 rounded-full flex items-center justify-center text-[11px] border transition-colors ${
                    active
                      ? 'bg-[#0D233D] border-[#14B8A6] ring-2 ring-[#14B8A6]/35 text-white font-bold'
                      : done
                        ? 'bg-[#14B8A6] border-[#14B8A6] text-black font-bold'
                        : 'bg-[#081322] border-[#28486F] text-slate-200 font-semibold'
                  }`}
                >
                  {done ? <Check className="w-3.5 h-3.5" strokeWidth={3} /> : st.step}
                </span>
                <span
                  className={`text-[10.5px] leading-tight text-center whitespace-nowrap ${
                    active ? 'text-white font-semibold' : done ? 'text-[#14B8A6]' : 'text-slate-300'
                  }`}
                >
                  {st.railLabel}
                </span>
              </div>
            );
          })}
        </div>
      </div>

      {/* Active Step Headline & Explanation */}
      <div className="space-y-2 shrink-0">
        <div className="flex items-center justify-between gap-2">
          <span className={`${styles.mono} text-xs uppercase tracking-wider text-[#14B8A6]`}>
            Step {stepMeta.step} / 7 · {stepMeta.shortTitle}
          </span>
          <span className={`${styles.mono} text-[11px] px-2 py-0.5 rounded bg-[#050C16] border border-[#1E3A5F] text-slate-200`}>
            Site: {scenario.targetDisplayId}
          </span>
        </div>

        <p className="text-xs text-slate-200 leading-relaxed">{stepMeta.sentence}</p>

        {/* Step 1 & 2 Visual 24-hour Evidence Chart (B2) */}
        {(cycle.step === 1 || cycle.step === 2) && (
          <EvidenceChart24h evidence={scenario.evidence24h} highlightAnomaly={cycle.step === 2} />
        )}

        {/* Contextual Detail Card */}
        <div className="p-2.5 rounded-lg bg-[#050C16] border border-[#12243B] text-xs space-y-1.5">
          {cycle.step === 1 && <div className="text-slate-200">{scenario.senseReadingText}</div>}
          {cycle.step === 2 && (
            <>
              <div className="text-amber-300">{scenario.detectSummary}</div>
              <div className={`${styles.mono} text-[11px] text-slate-300`}>
                Score: <span className="text-white font-semibold">{(scenario.detectScore * 100).toFixed(0)}%</span> · Latency:{' '}
                <span className="text-[#14B8A6] font-semibold">{scenario.detectLatencyMs} ms</span>
              </div>
            </>
          )}
          {cycle.step === 3 && (
            <div className={`${styles.mono} flex items-center justify-between text-[11px]`}>
              <span className="text-[#D8B4FE]">ε spent: {cycle.epsilonSpent.toFixed(2)}</span>
              <span className="text-[#14B8A6] font-bold">X25519 + Ed25519 signed Δ</span>
            </div>
          )}
          {cycle.step === 4 && (
            <div className={`${styles.mono} flex items-center justify-between text-[11px]`}>
              <span className="text-slate-200">Gaussian DP (σ=0.5) aggregated</span>
              <span className="text-[#14B8A6] font-bold">model v1.{cycle.modelMinorVersion}</span>
            </div>
          )}
          {cycle.step === 5 && (
            <div className="space-y-1">
              <div className="text-white font-semibold">{scenario.decisionTitle}</div>
              <div className={`${styles.mono} text-[11px] text-slate-300`}>
                Confidence {(scenario.confidence * 100).toFixed(1)}% · {scenario.topFeatures.join(' · ')}
              </div>
              <div className="text-[11px] text-[#14B8A6]">{scenario.expectedBenefit}</div>
            </div>
          )}
          {cycle.step === 6 && (
            <div className="space-y-2">
              <div className="text-slate-200">{cycle.actedInCycle ? scenario.afterActionText : scenario.decisionTitle}</div>
              {!cycle.actedInCycle && (
                <div className="flex items-center justify-between">
                  {canApprove ? (
                    <button
                      type="button"
                      onClick={onApproveAndAct}
                      className={`${styles.mono} inline-flex items-center gap-1.5 px-3 py-1.5 rounded bg-[#F59E0B] hover:bg-amber-400 text-black text-xs font-bold`}
                    >
                      <Check className="w-3.5 h-3.5" />
                      Approve &amp; Act ({scenario.actionCommand})
                    </button>
                  ) : (
                    <span className={`${styles.mono} inline-flex items-center gap-1 text-[11px] text-slate-400`}>
                      <Lock className="w-3.5 h-3.5" /> Role {session.role} cannot approve
                    </span>
                  )}
                </div>
              )}
            </div>
          )}
          {cycle.step === 7 && (
            <div className={`${styles.mono} flex flex-wrap items-center justify-between gap-2 text-[11px]`}>
              <span className="text-[#14B8A6]">
                Downtime -{kpis.downtime_avoided_min}m · Delay -{kpis.delay_reduction_pct}% · Energy +{kpis.energy_saved_kwh} kWh · Cases {cycle.theftCasesOpened}
              </span>
              <button
                type="button"
                onClick={onRestart}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-[#0D233D] border border-[#14B8A6]/50 text-[#14B8A6]"
              >
                <RotateCcw className="w-3 h-3" /> Restart
              </button>
            </div>
          )}
        </div>
      </div>

      {/* B2: Plain Privacy Guarantee Banner + Collapsible "Show payload" JSON Toggle */}
      <div className="rounded-lg bg-[#040912] border border-[#142B47] p-2.5 space-y-2 shrink-0">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <span className="w-7 h-7 rounded-md bg-[#09202B] border border-[#14B8A6]/40 flex items-center justify-center shrink-0">
              <Lock className="w-3.5 h-3.5 text-[#14B8A6]" />
            </span>
            <div className="min-w-0">
              <div className="text-xs font-semibold text-white">
                Raw data left the site: <span className={`${styles.mono} text-[#14B8A6]`}>0 bytes</span>
              </div>
              <div className="text-[11px] text-slate-400 truncate">
                {cycle.step <= 2
                  ? 'Raw waveform stays inside local enclave; only derived score alerts.'
                  : cycle.step <= 4
                    ? 'Only L2-clipped, X25519-masked gradients cross the boundary.'
                    : 'Only signed proposal & actuator telemetry cross the wire (Simulated).'}
              </div>
            </div>
          </div>

          <button
            type="button"
            onClick={() => setShowPayload((v) => !v)}
            className={`${styles.mono} inline-flex items-center gap-1 px-2 py-1 rounded border border-[#1E3A5F] bg-[#07111F] text-[10.5px] text-slate-300 hover:text-white shrink-0`}
          >
            <span>{showPayload ? 'Hide payload' : 'Show payload'}</span>
            {showPayload ? <ChevronUp className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
          </button>
        </div>

        {showPayload && (
          <pre className={`${styles.mono} p-2 rounded bg-[#050C16] border border-[#12243B] text-[10px] text-slate-300 overflow-x-auto max-h-28 overflow-y-auto leading-snug`}>
            {JSON.stringify(wirePreview, null, 2)}
          </pre>
        )}
      </div>
    </div>
  );
};
