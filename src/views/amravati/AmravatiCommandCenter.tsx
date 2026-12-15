import React, { useState, useRef, useEffect } from 'react';
import { Play, Pause, SkipForward, RotateCcw, WifiOff, Shield, Presentation, Sparkles } from 'lucide-react';
import type { AuthSession } from '../../types/platform';
import type { AmravatiSection } from '../../constants/navigation';
import { SCENARIOS, type ScenarioId } from './amravatiSites';
import { useAmravatiData } from './useAmravatiData';
import { AmravatiMap } from './AmravatiMap';
import { AmravatiLeafletMap, type MapMode } from './AmravatiLeafletMap';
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
  const [presenterMode, setPresenterMode] = useState<boolean>(false);
  const [mapMode, setMapMode] = useState<MapMode>('real');
  const [offlineNotice, setOfflineNotice] = useState<string | null>(null);
  const [restartEpoch, setRestartEpoch] = useState<number>(0);
  const eventLogRef = useRef<HTMLDivElement | null>(null);
  const stopGuidedDemo = data.stopGuidedDemo;

  useEffect(() => {
    const el = eventLogRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [data.eventLog.length]);

  // D3: Pressing Esc exits both Guided demo and Presenter mode
  useEffect(() => {
    if (!presenterMode && !data.guidedDemo) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setPresenterMode(false);
        stopGuidedDemo();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [presenterMode, data.guidedDemo, stopGuidedDemo]);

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
              onClick={() => {
                data.restart();
                setRestartEpoch((n) => n + 1);
              }}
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

          {/* D3: Start guided demo + Presenter mode */}
          <button
            type="button"
            onClick={() => (data.guidedDemo ? data.stopGuidedDemo() : data.startGuidedDemo())}
            className={`${styles.mono} inline-flex items-center gap-1 px-2.5 py-1 rounded-md border transition-colors ${
              data.guidedDemo
                ? 'bg-[#14B8A6] border-[#14B8A6] text-black font-bold'
                : 'bg-[#050C16] border-[#1E3A5F] text-[#14B8A6] hover:border-[#14B8A6]/60'
            }`}
            title="Play Energy -> Industrial -> Civic loop (7 steps each, Esc to stop)"
          >
            <Sparkles className="w-3.5 h-3.5" />
            <span>{data.guidedDemo ? 'Stop demo' : 'Start guided demo'}</span>
          </button>

          <button
            type="button"
            onClick={() => setPresenterMode((v) => !v)}
            className={`${styles.mono} inline-flex items-center gap-1 px-2.5 py-1 rounded-md border transition-colors ${
              presenterMode
                ? 'bg-[#0D233D] border-[#38BDF8] text-[#38BDF8]'
                : 'bg-[#050C16] border-[#1E3A5F] text-slate-300 hover:border-[#38BDF8]/50'
            }`}
            title="Hide bottom drawer and enlarge map + cycle card (Esc to exit)"
          >
            <Presentation className="w-3.5 h-3.5" />
            <span>{presenterMode ? 'Exit presenter (Esc)' : 'Presenter mode'}</span>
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

      {/* Main Row: 62% Amravati Real Map (default) / Schematic Fallback + 38% Cycle Stepper */}
      <div className="grid grid-cols-1 lg:grid-cols-[62%_minmax(0,1fr)] gap-2 flex-1 min-h-0">
        {mapMode === 'real' ? (
          <AmravatiLeafletMap
            sites={data.sitesWithRuntime}
            scenario={data.scenario}
            cycle={data.cycle}
            session={session}
            activeScenarioDecision={data.activeScenarioDecision}
            onApproveCycleDecision={() => void data.approveAndAct()}
            onRejectCycleDecision={() => void data.rejectCycleDecision()}
            restartEpoch={restartEpoch}
            cityView={data.cityView}
            onSetCityView={data.setCityView}
            onToggleCityView={() => data.setCityView(!data.cityView)}
            mapMode={mapMode}
            onChangeMapMode={(m) => {
              if (m === 'real') setOfflineNotice(null);
              setMapMode(m);
            }}
            offlineNotice={offlineNotice}
            onAutoFallbackOffline={(reason) => {
              setOfflineNotice(reason);
              setMapMode('schematic');
            }}
            networkCut={data.networkCut}
            draining={data.draining}
            privacyView={data.privacyView}
            privacyComparison={data.privacyComparison}
            prefersReducedMotion={data.prefersReducedMotion}
            selectedSiteId={data.selectedSiteId}
            onSelectSite={data.setSelectedSiteId}
          />
        ) : (
          <AmravatiMap
            sites={data.sitesWithRuntime}
            scenario={data.scenario}
            cycle={data.cycle}
            session={session}
            activeScenarioDecision={data.activeScenarioDecision}
            onApproveCycleDecision={() => void data.approveAndAct()}
            onRejectCycleDecision={() => void data.rejectCycleDecision()}
            cityView={data.cityView}
            onToggleCityView={() => data.setCityView(!data.cityView)}
            mapMode={mapMode}
            onChangeMapMode={(m) => {
              if (m === 'real') setOfflineNotice(null);
              setMapMode(m);
            }}
            offlineNotice={offlineNotice}
            networkCut={data.networkCut}
            draining={data.draining}
            privacyView={data.privacyView}
            privacyComparison={data.privacyComparison}
            prefersReducedMotion={data.prefersReducedMotion}
            selectedSiteId={data.selectedSiteId}
            onSelectSite={data.setSelectedSiteId}
          />
        )}

        {/* Right 38% Column: Cycle Card + Slim Timestamped Event Feed (C2) */}
        <div className="flex flex-col gap-2 min-h-0 h-full">
          <div className="flex-1 min-h-0">
            <CycleStepper
              cycle={data.cycle}
              scenario={data.scenario}
              stepMeta={data.stepMeta}
              session={session}
              kpis={data.kpis}
              onApproveAndAct={() => void data.approveAndAct()}
              onRestart={() => {
                data.restart();
                setRestartEpoch((n) => n + 1);
              }}
            />
          </div>

          <div
            aria-label="Live cycle event log"
            className="shrink-0 h-[126px] rounded-xl border border-[#162C4A] bg-[#07111F] p-2.5 flex flex-col overflow-hidden"
          >
            <div className="flex items-center justify-between gap-2 pb-1 border-b border-[#12243B] shrink-0">
              <span className="text-[11px] font-semibold text-slate-200">Cycle Event Feed</span>
              <span className={`${styles.mono} text-[10px] text-slate-400`}>
                Latest {Math.min(8, data.eventLog.length)} events (Simulated)
              </span>
            </div>
            <div
              ref={eventLogRef}
              className={`${styles.mono} flex-1 min-h-0 overflow-y-auto pt-1 space-y-0.5 text-[10.5px] leading-snug`}
            >
              {data.eventLog.slice(-16).map((item) => {
                const toneClass =
                  item.tone === 'alert'
                    ? 'text-amber-300'
                    : item.tone === 'privacy'
                      ? 'text-[#D8B4FE]'
                      : item.tone === 'action'
                        ? 'text-[#14B8A6]'
                        : 'text-slate-300';
                return (
                  <div key={item.id} className="flex items-baseline gap-1.5 whitespace-nowrap overflow-hidden">
                    <span className="text-slate-500 shrink-0">{item.ts}</span>
                    <span className="text-white font-semibold shrink-0">{item.siteDisplayId}</span>
                    <span className={`${toneClass} truncate`}>{item.message}</span>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      </div>

      {/* Collapsible Bottom Drawer (hidden in Presenter mode to enlarge map + cycle card) */}
      {!presenterMode && (
        <SectionPanels
          activeSection={data.activeSection}
          onChangeSection={data.setActiveSection}
          selectedSiteId={data.selectedSiteId}
          onSelectSite={data.setSelectedSiteId}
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
          privacyComparison={data.privacyComparison}
          draining={data.draining}
        />
      )}
    </div>
  );
};
