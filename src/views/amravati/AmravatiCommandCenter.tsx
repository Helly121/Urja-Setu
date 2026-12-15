import React, { useState } from 'react';
import { Play, Pause, SkipForward, RotateCcw, WifiOff, Shield } from 'lucide-react';
import type { AuthSession } from '../../types/platform';
import type { AmravatiSection } from '../../constants/navigation';
import { SCENARIOS, type ScenarioId } from './amravatiSites';
import { useAmravatiData } from './useAmravatiData';
import { AmravatiMap } from './AmravatiMap';
import { CycleStepper } from './CycleStepper';
import { SectionPanels } from './SectionPanels';
import styles from './Amravati.module.css';

interface AmravatiCommandCenterProps {
  session: AuthSession;
  initialSection?: AmravatiSection;
  onReplayDetected?: () => void;
}

const SCENARIO_ORDER: ScenarioId[] = ['energy_tamper', 'industrial_wear', 'civic_congestion'];

export const AmravatiCommandCenter: React.FC<AmravatiCommandCenterProps> = ({
  session,
  initialSection,
  onReplayDetected,
}) => {
  const data = useAmravatiData(session, initialSection ?? null, onReplayDetected);
  const [secAggOn, setSecAggOn] = useState<boolean>(true);

  return (
    <div className={`${styles.amravatiRoot} h-full overflow-hidden flex flex-col gap-2 p-2.5 bg-[#050B14] text-slate-100`}>
      {/* Top Control Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-1.5 rounded-xl border border-[#162C4A] bg-[#07111F] shrink-0">
        <div className="flex flex-wrap items-center gap-2.5">
          <h1 className="text-sm sm:text-base font-display font-bold text-white">
            Amravati Command Center
          </h1>
          <span className={`${styles.mono} px-2 py-0.5 rounded bg-[#050C16] border border-[#1A3352] text-[10px] text-slate-300`}>
            Simulation mode
          </span>
          {data.liveBackendFailed && (
            <span className={`${styles.mono} px-2 py-0.5 rounded bg-amber-500/15 border border-amber-500/40 text-[10px] text-amber-300`}>
              Live backend unreachable, using simulation
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          {/* 3-Option Segmented Control: Energy | Industrial | Civic (B3) */}
          <div
            role="group"
            aria-label="Scenario selector"
            className="inline-flex items-center rounded-md border border-[#1E3A5F] bg-[#050C16] p-0.5"
          >
            {SCENARIO_ORDER.map((id) => {
              const s = SCENARIOS[id];
              const active = data.cycle.scenarioId === id;
              return (
                <button
                  key={id}
                  type="button"
                  aria-pressed={active}
                  onClick={() => data.selectScenario(id)}
                  className={`px-2.5 py-1 rounded text-xs font-medium transition-colors ${
                    active
                      ? 'bg-[#0D233D] text-white border border-[#14B8A6]/60'
                      : 'text-slate-300 hover:text-white border border-transparent'
                  }`}
                >
                  {s.shortLabel}
                </button>
              );
            })}
          </div>

          {/* Play / Pause / Step / Restart */}
          <div className={`${styles.mono} inline-flex items-center rounded-md border border-[#1E3A5F] bg-[#050C16] overflow-hidden`}>
            <button
              type="button"
              onClick={data.cycle.isPlaying ? data.pause : data.play}
              className="inline-flex items-center gap-1 px-2.5 py-1 hover:bg-[#0D233D] text-[#14B8A6]"
            >
              {data.cycle.isPlaying ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
              <span>{data.cycle.isPlaying ? 'Pause' : 'Play'}</span>
            </button>
            <button
              type="button"
              onClick={data.nextStep}
              disabled={data.cycle.step >= 7}
              className="inline-flex items-center gap-1 px-2.5 py-1 border-l border-[#1E3A5F] hover:bg-[#0D233D] text-slate-200 disabled:opacity-40"
            >
              <SkipForward className="w-3.5 h-3.5" />
              <span>Step</span>
            </button>
            <button
              type="button"
              onClick={data.restart}
              className="inline-flex items-center gap-1 px-2.5 py-1 border-l border-[#1E3A5F] hover:bg-[#0D233D] text-slate-300"
              title="Restart cycle"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span>Restart</span>
            </button>
          </div>

          {/* Network Cut & Privacy View Toggles */}
          <button
            type="button"
            onClick={() => void data.toggleNetworkCut()}
            className={`${styles.mono} inline-flex items-center gap-1 px-2.5 py-1 rounded-md border transition-colors ${
              data.networkCut
                ? 'bg-[#F59E0B] border-[#F59E0B] text-black font-bold'
                : 'bg-[#050C16] border-[#1E3A5F] text-slate-300 hover:border-amber-500/50'
            }`}
          >
            <WifiOff className="w-3.5 h-3.5" />
            <span>{data.networkCut ? 'Restore network' : 'Network cut'}</span>
          </button>

          <button
            type="button"
            onClick={() => data.setPrivacyView(!data.privacyView)}
            className={`${styles.mono} inline-flex items-center gap-1 px-2.5 py-1 rounded-md border transition-colors ${
              data.privacyView
                ? 'bg-[#A855F7]/20 border-[#A855F7] text-[#E9D5FF]'
                : 'bg-[#050C16] border-[#1E3A5F] text-slate-300 hover:border-[#A855F7]/50'
            }`}
          >
            <Shield className="w-3.5 h-3.5" />
            <span>Privacy view</span>
          </button>
        </div>
      </div>

      {/* Always-Visible 5-Tile Top KPI Strip (B1) */}
      <div className="grid grid-cols-2 sm:grid-cols-5 gap-2 shrink-0">
        <div
          title="Simulated · Enclave contract: zero raw sensor bytes leave edge nodes"
          className="px-3 py-1.5 rounded-lg border border-[#14253B] bg-[#07111F] flex items-center justify-between gap-2"
        >
          <span className="text-[11px] text-slate-300">Raw bytes sent off-site</span>
          <span className={`${styles.mono} text-sm font-bold text-[#14B8A6]`}>
            {data.kpiStrip.rawBytesSentOffSite} B
          </span>
        </div>

        <div
          title="Simulated · Edge ONNX INT8 local inference latency"
          className="px-3 py-1.5 rounded-lg border border-[#14253B] bg-[#07111F] flex items-center justify-between gap-2"
        >
          <span className="text-[11px] text-slate-300">Detection latency (edge)</span>
          <span className={`${styles.mono} text-sm font-bold text-white`}>
            {data.kpiStrip.detectionLatencyMs.toFixed(3)} ms
          </span>
        </div>

        <div
          title="Simulated · Renyi DP privacy budget spent in active federation lane"
          className="px-3 py-1.5 rounded-lg border border-[#14253B] bg-[#07111F] flex items-center justify-between gap-2"
        >
          <span className="text-[11px] text-slate-300">Privacy budget ε spent</span>
          <span className={`${styles.mono} text-sm font-bold text-[#D8B4FE]`}>
            {data.kpiStrip.epsilonSpent.toFixed(2)} / {data.kpiStrip.epsilonBudget.toFixed(0)}
          </span>
        </div>

        <div
          title="Simulated · Local alerts raised by edge anomaly models"
          className="px-3 py-1.5 rounded-lg border border-[#14253B] bg-[#07111F] flex items-center justify-between gap-2"
        >
          <span className="text-[11px] text-slate-300">Alerts raised</span>
          <span className={`${styles.mono} text-sm font-bold text-[#F59E0B]`}>
            {data.kpiStrip.alertsRaised}
          </span>
        </div>

        <div
          title="Simulated · Proposed high-impact decisions awaiting operator approval"
          className="px-3 py-1.5 rounded-lg border border-[#14253B] bg-[#07111F] flex items-center justify-between gap-2 col-span-2 sm:col-span-1"
        >
          <span className="text-[11px] text-slate-300">Decisions pending</span>
          <span className={`${styles.mono} text-sm font-bold text-white`}>
            {data.kpiStrip.decisionsPending}
          </span>
        </div>
      </div>

      {/* Main Row: 62% Amravati Map + 38% Cycle Stepper (fits remaining height without vertical scroll) */}
      <div className="grid grid-cols-1 lg:grid-cols-[62%_minmax(0,1fr)] gap-2 flex-1 min-h-0">
        <AmravatiMap
          sites={data.sitesWithRuntime}
          scenario={data.scenario}
          cycle={data.cycle}
          cityView={data.cityView}
          onToggleCityView={() => data.setCityView(!data.cityView)}
          networkCut={data.networkCut}
          privacyView={data.privacyView}
          prefersReducedMotion={data.prefersReducedMotion}
          selectedSiteId={data.selectedSiteId}
          onSelectSite={data.setSelectedSiteId}
        />

        <CycleStepper
          cycle={data.cycle}
          scenario={data.scenario}
          stepMeta={data.stepMeta}
          session={session}
          kpis={data.kpis}
          onApproveAndAct={() => void data.approveAndAct()}
          onRestart={data.restart}
        />
      </div>

      {/* Collapsible Bottom Drawer (collapsed to single tab bar by default) */}
      <SectionPanels
        activeSection={data.activeSection}
        onChangeSection={data.setActiveSection}
        selectedSiteId={data.selectedSiteId}
        onClearSiteFilter={() => data.setSelectedSiteId(null)}
        sites={data.sitesWithRuntime}
        decisions={data.decisions}
        session={session}
        onDecisionAction={(id, action) => void data.handleDecisionAction(id, action)}
        ledgers={data.ledgers}
        secAggOn={secAggOn}
        onToggleSecAgg={() => setSecAggOn((v) => !v)}
        auditIntegrity={data.auditIntegrity}
        attackResults={data.attackResults}
        kpis={data.kpis}
        draining={data.draining}
      />
    </div>
  );
};
