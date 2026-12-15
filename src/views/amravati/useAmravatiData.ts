import { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import type {
  AuthSession,
  EdgeHeartbeat,
  ImpactKpiSummary,
  PlatformDecision,
  PrivacyLedgerVertical,
  Vertical,
} from '../../types/platform';
import {
  approveDecisionApi,
  fetchDecisions,
  fetchFleetStatus,
  fetchKpis,
  fetchSecurityCenterData,
  injectFaultApi,
  rejectDecisionApi,
  toggleNodePartitionApi,
} from '../../services/controlPlaneApi';
import {
  ATTACK_RESULTS,
  REPLAY_AUDIT,
  REPLAY_DECISIONS,
  REPLAY_KPIS,
  REPLAY_LEDGER,
} from '../../data/replaySnapshot';
import {
  AMRAVATI_SITES,
  CYCLE_STEPS,
  SCENARIOS,
  type AmravatiSite,
  type ScenarioId,
} from './amravatiSites';
import type { AmravatiSection } from '../../constants/navigation';

export interface CycleState {
  scenarioId: ScenarioId;
  step: 1 | 2 | 3 | 4 | 5 | 6 | 7;
  isPlaying: boolean;
  approvedInCycle: boolean;
  actedInCycle: boolean;
  modelMinorVersion: number;
  epsilonSpent: number;
  theftCasesOpened: number;
}

export type CycleAction =
  | { type: 'SELECT_SCENARIO'; scenarioId: ScenarioId }
  | { type: 'SET_PLAYING'; isPlaying: boolean }
  | { type: 'NEXT_STEP' }
  | { type: 'RESTART' }
  | { type: 'APPROVE_AND_ACT' };

export function createInitialCycleState(scenarioId: ScenarioId = 'energy_tamper'): CycleState {
  return {
    scenarioId,
    step: 1,
    isPlaying: false,
    approvedInCycle: false,
    actedInCycle: false,
    modelMinorVersion: 0,
    epsilonSpent: 6.85,
    theftCasesOpened: 1,
  };
}

export function cycleReducer(state: CycleState, action: CycleAction): CycleState {
  switch (action.type) {
    case 'SELECT_SCENARIO':
      return {
        ...createInitialCycleState(action.scenarioId),
        modelMinorVersion: state.modelMinorVersion,
        theftCasesOpened: state.theftCasesOpened,
      };
    case 'SET_PLAYING':
      return { ...state, isPlaying: action.isPlaying };
    case 'RESTART':
      return {
        ...createInitialCycleState(state.scenarioId),
        modelMinorVersion: state.modelMinorVersion,
        theftCasesOpened: state.theftCasesOpened,
      };
    case 'APPROVE_AND_ACT': {
      const spec = SCENARIOS[state.scenarioId];
      return {
        ...state,
        step: state.step < 6 ? 6 : state.step,
        approvedInCycle: true,
        actedInCycle: true,
        theftCasesOpened: state.theftCasesOpened + spec.kpiDelta.theftCasesOpened,
      };
    }
    case 'NEXT_STEP': {
      if (state.step >= 7) {
        return { ...state, isPlaying: false };
      }
      const nextStep = (state.step + 1) as CycleState['step'];
      const bumpedVersion = nextStep === 4 ? state.modelMinorVersion + 1 : state.modelMinorVersion;
      const bumpedEps =
        nextStep === 3 ? Number((state.epsilonSpent + 0.68).toFixed(2)) : state.epsilonSpent;
      return {
        ...state,
        step: nextStep,
        modelMinorVersion: bumpedVersion,
        epsilonSpent: bumpedEps,
        isPlaying: nextStep === 7 ? false : state.isPlaying,
      };
    }
  }
}

export interface EnclaveRuntimeRow {
  site: AmravatiSite;
  status: 'online' | 'offline_buffered';
  alertActive: boolean;
  lastScore: number;
  latencyP95Ms: number;
  cpuPercent: number;
  memoryMb: number;
  bufferDepth: number;
  modelVersion: string;
}

export function useAmravatiData(
  session: AuthSession,
  initialSection: AmravatiSection | null = null,
  onReplayDetected?: () => void,
) {
  const [cycle, setCycle] = useState<CycleState>(() => createInitialCycleState('energy_tamper'));
  const [activeSection, setActiveSection] = useState<AmravatiSection | null>(initialSection ?? null);
  const [selectedSiteId, setSelectedSiteId] = useState<string | null>(null);
  const [cityView, setCityView] = useState<boolean>(false);
  const [networkCut, setNetworkCut] = useState<boolean>(false);
  const [privacyView, setPrivacyView] = useState<boolean>(false);
  const [isReplayMode, setIsReplayMode] = useState<boolean>(session.isReplayMode);
  const liveBackendConfigured = useMemo(() => {
    try {
      const meta = import.meta as unknown as { env?: Record<string, string | undefined> };
      return Boolean(meta?.env?.VITE_API_URL?.trim());
    } catch {
      return false;
    }
  }, []);

  const [fleetHeartbeats, setFleetHeartbeats] = useState<EdgeHeartbeat[]>([]);
  const [decisions, setDecisions] = useState<PlatformDecision[]>(REPLAY_DECISIONS);
  const [kpis, setKpis] = useState<ImpactKpiSummary>(REPLAY_KPIS);
  const [ledgers, setLedgers] = useState<Record<string, PrivacyLedgerVertical>>(REPLAY_LEDGER);
  const [auditIntegrity, setAuditIntegrity] = useState(REPLAY_AUDIT.integrity);
  const [bufferBySite, setBufferBySite] = useState<Record<string, number>>({});
  const [localAlertsCount, setLocalAlertsCount] = useState<Record<string, number>>({});
  const [draining, setDraining] = useState<boolean>(false);

  const [prefersReducedMotion, setPrefersReducedMotion] = useState<boolean>(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false;
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  });

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)');
    const onChange = (ev: MediaQueryListEvent) => setPrefersReducedMotion(ev.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);

  useEffect(() => {
    if (initialSection) {
      setActiveSection(initialSection);
    }
  }, [initialSection]);

  const markReplay = useCallback(() => {
    setIsReplayMode(true);
    if (onReplayDetected) onReplayDetected();
  }, [onReplayDetected]);

  // Initial load from control plane endpoints (graceful fallback to Replay Snapshot)
  useEffect(() => {
    let alive = true;
    async function load() {
      try {
        const [fl, dc, kp, sec] = await Promise.all([
          fetchFleetStatus(session),
          fetchDecisions(session),
          session.role === 'auditor' ? Promise.resolve({ data: REPLAY_KPIS, isReplayMode: session.isReplayMode }) : fetchKpis(session),
          fetchSecurityCenterData(session),
        ]);
        if (!alive) return;
        if (fl.isReplayMode || dc.isReplayMode || kp.isReplayMode || sec.isReplayMode) {
          markReplay();
        }
        setFleetHeartbeats(fl.data.nodes);
        setDecisions(dc.data.decisions);
        setKpis(kp.data);
        setLedgers(sec.data.ledgers);
        setAuditIntegrity(sec.data.integrity);
      } catch {
        if (alive) markReplay();
      }
    }
    void load();
    return () => {
      alive = false;
    };
  }, [session, markReplay]);

  // Playing auto-advances every 3 seconds
  useEffect(() => {
    if (!cycle.isPlaying) return;
    const timer = setInterval(() => {
      setCycle((prev) => cycleReducer(prev, { type: 'NEXT_STEP' }));
    }, 3000);
    return () => clearInterval(timer);
  }, [cycle.isPlaying]);

  // Trigger simulated fault injection gently when entering Step 2 in live mode
  const lastInjectedRef = useRef<string>('');
  useEffect(() => {
    if (cycle.step === 2) {
      const spec = SCENARIOS[cycle.scenarioId];
      const tag = `${spec.id}-${cycle.modelMinorVersion}`;
      if (lastInjectedRef.current !== tag && !isReplayMode) {
        lastInjectedRef.current = tag;
        void injectFaultApi(session, {
          vertical: spec.vertical,
          node_id: spec.targetSiteId,
          device_id: spec.targetDeviceId,
          fault: spec.faultName,
          duration: 120,
        });
      }
    }
  }, [cycle.step, cycle.scenarioId, cycle.modelMinorVersion, isReplayMode, session]);

  // Network cut: edge keeps detecting locally while buffer depth ticks up; reconnect drains to 0
  useEffect(() => {
    if (!networkCut) return;
    const spec = SCENARIOS[cycle.scenarioId];
    const timer = setInterval(() => {
      setBufferBySite((prev) => {
        const next: Record<string, number> = { ...prev };
        for (const site of AMRAVATI_SITES) {
          if (site.lane !== 'hub') {
            next[site.id] = (next[site.id] ?? 0) + (site.id === spec.targetSiteId ? 2 : 1);
          }
        }
        return next;
      });
      setLocalAlertsCount((prev) => ({
        ...prev,
        [spec.targetSiteId]: (prev[spec.targetSiteId] ?? 0) + 1,
      }));
    }, 1100);
    return () => clearInterval(timer);
  }, [networkCut, cycle.scenarioId]);

  const toggleNetworkCut = useCallback(async () => {
    const nextCut = !networkCut;
    setNetworkCut(nextCut);
    const res = await toggleNodePartitionApi('*', nextCut);
    if (res.isReplayMode) markReplay();

    if (nextCut) {
      const spec = SCENARIOS[cycle.scenarioId];
      setBufferBySite((prev) => {
        const seeded = { ...prev };
        for (const s of AMRAVATI_SITES) {
          if (s.lane !== 'hub') seeded[s.id] = (seeded[s.id] ?? 0) + 1;
        }
        return seeded;
      });
      setLocalAlertsCount((prev) => ({
        ...prev,
        [spec.targetSiteId]: (prev[spec.targetSiteId] ?? 0) + 1,
      }));
    } else {
      // Drain buffers smoothly on reconnect
      setDraining(true);
      setTimeout(() => {
        setBufferBySite({});
        setDraining(false);
      }, 650);
    }
  }, [networkCut, cycle.scenarioId, markReplay]);

  const scenario = SCENARIOS[cycle.scenarioId];
  const stepMeta = CYCLE_STEPS[cycle.step - 1];

  const handleApproveCycleDecision = useCallback(async () => {
    const targetDec =
      decisions.find((d) => d.vertical === scenario.vertical && d.status === 'proposed') ??
      decisions.find((d) => d.decision_id === scenario.decisionId) ??
      decisions[0];

    if (targetDec) {
      const res = await approveDecisionApi(session, targetDec.decision_id, true);
      if (res.isReplayMode) markReplay();
      setDecisions((prev) =>
        prev.map((d) => (d.decision_id === targetDec.decision_id ? res.data : d)),
      );
    }

    setCycle((prev) => cycleReducer(prev, { type: 'APPROVE_AND_ACT' }));
    setKpis((prev) => ({
      ...prev,
      decisions_executed: prev.decisions_executed + 1,
      actuator_commands_dispatched: prev.actuator_commands_dispatched + 1,
      downtime_avoided_min: Number(
        (prev.downtime_avoided_min + scenario.kpiDelta.downtimeAvoidedMin).toFixed(1),
      ),
      delay_reduction_pct:
        scenario.kpiDelta.delayReductionPct > 0
          ? Number(((prev.delay_reduction_pct + scenario.kpiDelta.delayReductionPct) / 2).toFixed(2))
          : prev.delay_reduction_pct,
      energy_saved_kwh: Number(
        (prev.energy_saved_kwh + scenario.kpiDelta.energySavedKwh).toFixed(1),
      ),
      raw_bytes_not_transmitted: prev.raw_bytes_not_transmitted + 9120,
    }));
  }, [decisions, scenario, session, markReplay]);

  const handleDecisionAction = useCallback(
    async (decisionId: string, action: 'approve' | 'reject') => {
      const res =
        action === 'approve'
          ? await approveDecisionApi(session, decisionId, true)
          : await rejectDecisionApi(session, decisionId);
      if (res.isReplayMode) markReplay();
      setDecisions((prev) => prev.map((d) => (d.decision_id === decisionId ? res.data : d)));
    },
    [session, markReplay],
  );

  // Merge live heartbeats + cycle state + networkCut buffer into unified site rows
  const sitesWithRuntime: EnclaveRuntimeRow[] = useMemo(() => {
    const hbById = new Map(fleetHeartbeats.map((h) => [h.node_id, h]));
    return AMRAVATI_SITES.map((site) => {
      const hb = hbById.get(site.id);
      const isTarget = site.id === scenario.targetSiteId;
      const alertActive =
        isTarget && !cycle.actedInCycle && (cycle.step >= 2 || (networkCut && (localAlertsCount[site.id] ?? 0) > 0));
      const bumpedVersion =
        site.lane === 'hub'
          ? `global-v1.${cycle.modelMinorVersion}`
          : cycle.step >= 4
            ? `edge-onnx-int8-v1.${cycle.modelMinorVersion}`
            : hb?.model_version ?? site.modelVersion;
      const lastScore = alertActive ? scenario.detectScore : cycle.actedInCycle && isTarget ? 0.14 : site.baselineScore;
      const status: 'online' | 'offline_buffered' =
        site.lane === 'hub' ? 'online' : networkCut ? 'offline_buffered' : hb?.status ?? 'online';

      return {
        site,
        status,
        alertActive,
        lastScore,
        latencyP95Ms: hb?.inference_latency_p95_ms ?? site.latencyP95Ms,
        cpuPercent: hb?.cpu_percent ?? site.cpuPercent,
        memoryMb: hb?.memory_mb ?? site.memoryMb,
        bufferDepth: bufferBySite[site.id] ?? hb?.queue_depth ?? 0,
        modelVersion: bumpedVersion,
      };
    });
  }, [fleetHeartbeats, scenario, cycle, networkCut, localAlertsCount, bufferBySite]);

  const liveLedgers = useMemo(() => {
    const v: Vertical = scenario.vertical;
    return {
      ...ledgers,
      [v]: {
        ...(ledgers[v] ?? REPLAY_LEDGER[v]),
        epsilon_spent: Number(cycle.epsilonSpent.toFixed(2)),
        rounds_completed: (ledgers[v]?.rounds_completed ?? 10) + (cycle.step >= 3 ? 1 : 0),
      },
    };
  }, [ledgers, scenario.vertical, cycle.epsilonSpent, cycle.step]);

  const kpiStrip = useMemo(() => {
    const activeLedger = liveLedgers[scenario.vertical] ?? REPLAY_LEDGER[scenario.vertical];
    const localCutAlerts = Object.values(localAlertsCount).reduce((acc, n) => acc + n, 0);
    const activeCycleAlert = cycle.step >= 2 ? 1 : 0;
    return {
      rawBytesSentOffSite: 0,
      detectionLatencyMs: cycle.step >= 2 ? scenario.detectLatencyMs : kpis.mean_detection_latency_ms,
      epsilonSpent: activeLedger?.epsilon_spent ?? cycle.epsilonSpent,
      epsilonBudget: activeLedger?.budget_threshold ?? 80,
      alertsRaised: (kpis.alerts_triggered ?? 0) + activeCycleAlert + localCutAlerts,
      decisionsPending: decisions.filter((d) => d.status === 'proposed').length,
    };
  }, [liveLedgers, scenario, cycle.step, cycle.epsilonSpent, kpis.mean_detection_latency_ms, kpis.alerts_triggered, localAlertsCount, decisions]);

  return {
    cycle,
    scenario,
    stepMeta,
    activeSection,
    setActiveSection,
    selectedSiteId,
    setSelectedSiteId,
    cityView,
    setCityView,
    networkCut,
    toggleNetworkCut,
    draining,
    privacyView,
    setPrivacyView,
    isReplayMode,
    liveBackendFailed: liveBackendConfigured && isReplayMode,
    prefersReducedMotion,
    sitesWithRuntime,
    decisions,
    kpis,
    kpiStrip,
    ledgers: liveLedgers,
    auditIntegrity,
    attackResults: ATTACK_RESULTS,
    selectScenario: (scenarioId: ScenarioId) => setCycle((s) => cycleReducer(s, { type: 'SELECT_SCENARIO', scenarioId })),
    play: () => setCycle((s) => cycleReducer(s, { type: 'SET_PLAYING', isPlaying: true })),
    pause: () => setCycle((s) => cycleReducer(s, { type: 'SET_PLAYING', isPlaying: false })),
    nextStep: () => setCycle((s) => cycleReducer(s, { type: 'NEXT_STEP' })),
    restart: () => setCycle((s) => cycleReducer(s, { type: 'RESTART' })),
    approveAndAct: handleApproveCycleDecision,
    handleDecisionAction,
  };
}
