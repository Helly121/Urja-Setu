import React from 'react';
import { Check, Lock, RotateCcw } from 'lucide-react';
import type { AuthSession, ImpactKpiSummary } from '../../types/platform';
import { canApproveOrExecuteDecision } from '../../services/rbac';
import { CYCLE_STEPS, type CycleStepMeta, type ScenarioSpec } from './amravatiSites';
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

export const CycleStepper: React.FC<CycleStepperProps> = ({
  cycle,
  scenario,
  stepMeta,
  session,
  kpis,
  onApproveAndAct,
  onRestart,
}) => {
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
    <div className="h-full min-h-0 rounded-xl border border-[#162C4A] bg-[#07111F] p-3.5 flex flex-col justify-between gap-2.5 overflow-y-auto">
      {/* 7-Step Compact Rail */}
      <div className="grid grid-cols-7 gap-1 shrink-0">
        {CYCLE_STEPS.map((st) => {
          const active = st.step === cycle.step;
          const done = st.step < cycle.step || (st.step === 6 && cycle.actedInCycle);
          return (
            <div
              key={st.step}
              className={`${styles.mono} px-1 py-1 rounded text-center text-[10px] border transition-colors ${
                active
                  ? 'bg-[#0D233D] border-[#14B8A6] text-white font-bold'
                  : done
                    ? 'bg-[#091828] border-[#1B3A5C] text-[#14B8A6]'
                    : 'bg-[#050C16] border-[#12243B] text-slate-400'
              }`}
            >
              {st.step}. {st.shortTitle.split(' ')[0]}
            </div>
          );
        })}
      </div>

      {/* Active Step Headline & Explanation */}
      <div className="space-y-2 shrink-0">
        <div className="flex items-center justify-between gap-2">
          <span className={`${styles.mono} text-xs uppercase tracking-wider text-[#14B8A6]`}>
            Step {stepMeta.step} / 7 · {stepMeta.shortTitle}
          </span>
          <span className={`${styles.mono} text-[10px] px-2 py-0.5 rounded bg-[#050C16] border border-[#14253B] text-slate-300`}>
            {scenario.targetDisplayId}
          </span>
        </div>

        <p className="text-xs text-slate-200 leading-relaxed">{stepMeta.sentence}</p>

        {/* Contextual Detail Card */}
        <div className="p-2.5 rounded-lg bg-[#050C16] border border-[#12243B] text-xs space-y-1.5">
          {cycle.step === 1 && <div className="text-slate-200">{scenario.senseReadingText}</div>}
          {cycle.step === 2 && (
            <>
              <div className="text-amber-300">{scenario.detectSummary}</div>
              <div className={`${styles.mono} text-[11px] text-slate-400`}>
                Score: <span className="text-white">{(scenario.detectScore * 100).toFixed(0)}%</span> · Latency:{' '}
                <span className="text-[#14B8A6]">{scenario.detectLatencyMs} ms</span>
              </div>
            </>
          )}
          {cycle.step === 3 && (
            <div className={`${styles.mono} flex items-center justify-between text-[11px]`}>
              <span className="text-[#D8B4FE]">ε spent: {cycle.epsilonSpent.toFixed(2)}</span>
              <span className="text-[#14B8A6] font-bold">raw bytes sent: 0</span>
            </div>
          )}
          {cycle.step === 4 && (
            <div className={`${styles.mono} flex items-center justify-between text-[11px]`}>
              <span className="text-slate-300">DP noise added (σ=0.5)</span>
              <span className="text-[#14B8A6] font-bold">model v1.{cycle.modelMinorVersion}</span>
            </div>
          )}
          {cycle.step === 5 && (
            <div className="space-y-1">
              <div className="text-white font-semibold">{scenario.decisionTitle}</div>
              <div className={`${styles.mono} text-[11px] text-slate-400`}>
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

      {/* What Crosses The Wire */}
      <div className="min-h-0 flex-1 flex flex-col justify-end">
        <div className={`${styles.mono} text-[10px] uppercase tracking-wider text-slate-400 mb-1`}>
          What crosses the wire (Simulated)
        </div>
        <pre className={`${styles.mono} p-2.5 rounded-lg bg-[#040912] border border-[#12243B] text-[10.5px] text-slate-300 overflow-x-auto overflow-y-auto leading-snug`}>
          {JSON.stringify(wirePreview, null, 2)}
        </pre>
      </div>
    </div>
  );
};
