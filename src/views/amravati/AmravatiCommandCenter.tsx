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

export const AmravatiCommandCenter: React.FC<AmravatiCommandCenterProps> = ({
  session,
  initialSection,
  onReplayDetected,
}) => {
  const data = useAmravatiData(session, initialSection ?? null, onReplayDetected);
  const [secAggOn, setSecAggOn] = useState<boolean>(true);

  return (
    <div className={`${styles.amravatiRoot} h-full overflow-hidden flex flex-col gap-2.5 p-2.5 bg-[#050B14] text-slate-100`}>
      {/* Top Control Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 rounded-xl border border-[#162C4A] bg-[#07111F] shrink-0">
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

        <div className={`${styles.mono} flex flex-wrap items-center gap-2 text-xs`}>
          {/* Scenario Selector */}
          <select
            aria-label="Scenario selector"
            value={data.cycle.scenarioId}
            onChange={(e) => data.selectScenario(e.target.value as ScenarioId)}
            className="px-2.5 py-1 rounded-md bg-[#050C16] border border-[#1E3A5F] text-xs text-white focus:outline-none focus:border-[#14B8A6]"
          >
            {Object.values(SCENARIOS).map((s) => (
              <option key={s.id} value={s.id}>
                {s.label}
              </option>
            ))}
          </select>

          {/* Play / Pause / Step / Restart */}
          <div className="inline-flex items-center rounded-md border border-[#1E3A5F] bg-[#050C16] overflow-hidden">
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
            className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-md border transition-colors ${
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
            className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-md border transition-colors ${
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

      {/* Main Row: 62% Amravati Map + 38% Cycle Stepper (fills remaining height without vertical scroll) */}
      <div className="grid grid-cols-1 lg:grid-cols-[62%_minmax(0,1fr)] gap-2.5 flex-1 min-h-0">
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
