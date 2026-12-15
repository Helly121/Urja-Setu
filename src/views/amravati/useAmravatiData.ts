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
  peerOffline: boolean;
  alertActive: boolean;
  lastScore: number;
  liveMetricValue: string;
  latencyP95Ms: number;
  /** D1: Seeded simulated inference vs end-to-end sensor-to-alert latencies */
  inferenceMs: number;
  sensorToAlertMs: number;
  cpuPercent: number;
  memoryMb: number;
  bufferDepth: number;
  modelVersion: string;
}

function deterministicSeedRatio(id: string): number {
  let h = 2166136261;
  for (let i = 0; i < id.length; i++) {
    h ^= id.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return ((h >>> 0) % 1000) / 1000;
}

const GUIDED_DEMO_ORDER: ScenarioId[] = ['energy_tamper', 'industrial_wear', 'civic_congestion'];

export interface CycleEventLogItem {
  id: string;
  key: string;
  ts: string;
  siteDisplayId: string;
  message: string;
  tone: 'info' | 'alert' | 'privacy' | 'action';
}

function nowHms(): string {
  const d = new Date();
  const hh = String(d.getHours()).padStart(2, '0');
  const mm = String(d.getMinutes()).padStart(2, '0');
  const ss = String(d.getSeconds()).padStart(2, '0');
  return `${hh}:${mm}:${ss}`;
}

const PEER_OFFLINE_BY_VERTICAL: Record<Vertical, string> = {
  energy: 'AMR-ACH',
  industrial: 'IND-AMR-COLD02',
  civic: 'JNC-JAISTAMBH',
};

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
  const [guidedDemo, setGuidedDemo] = useState<boolean>(false);
  const [eventLog, setEventLog] = useState<CycleEventLogItem[]>([]);

  const pushLog = useCallback(
    (key: string, siteDisplayId: string, message: string, tone: CycleEventLogItem['tone']) => {
      setEventLog((prev) => {
        if (prev.some((item) => item.key === key)) return prev;
        const next: CycleEventLogItem = {
          id: `${key}-${prev.length}`,
          key,
          ts: nowHms(),
          siteDisplayId,
          message,
          tone,
        };
        return [...prev.slice(-39), next];
      });
    },
    [],
  );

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

  // Playing auto-advances every 3 seconds; Guided demo loops Energy -> Industrial -> Civic (7 steps each)
  useEffect(() => {
    if (!cycle.isPlaying && !guidedDemo) return;
    const timer = setInterval(() => {
      setCycle((prev) => {
        if (guidedDemo) {
          if (prev.step === 5 && !prev.actedInCycle) {
            return cycleReducer(prev, { type: 'APPROVE_AND_ACT' });
          }
          if (prev.step >= 7) {
            const curIdx = GUIDED_DEMO_ORDER.indexOf(prev.scenarioId);
            const nextScenario = GUIDED_DEMO_ORDER[(curIdx + 1) % GUIDED_DEMO_ORDER.length];
            setCityView(nextScenario === 'civic_congestion');
            return {
              ...cycleReducer(prev, { type: 'SELECT_SCENARIO', scenarioId: nextScenario }),
              isPlaying: true,
            };
          }
          return { ...cycleReducer(prev, { type: 'NEXT_STEP' }), isPlaying: true };
        }
        return cycleReducer(prev, { type: 'NEXT_STEP' });
      });
    }, 3000);
    return () => clearInterval(timer);
  }, [cycle.isPlaying, guidedDemo]);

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

  const scenario = SCENARIOS[cycle.scenarioId];
  const stepMeta = CYCLE_STEPS[cycle.step - 1];

  // C2: Record cycle step transitions into timestamped event log
  useEffect(() => {
    const kBase = `${cycle.scenarioId}-v${cycle.modelMinorVersion}`;
    switch (cycle.step) {
      case 1:
        pushLog(
          `${kBase}-s1`,
          scenario.targetDisplayId,
          `local window ingested (${scenario.targetDisplayDeviceId}) | 0 B raw sent`,
          'info',
        );
        break;
      case 2:
        pushLog(
          `${kBase}-s2`,
          scenario.targetDisplayId,
          `anomaly score ${scenario.detectScore.toFixed(2)} | local alert fired (${scenario.detectLatencyMs} ms)`,
          'alert',
        );
        break;
      case 3:
        pushLog(
          `${kBase}-s3`,
          scenario.targetDisplayId,
          `clipped + X25519 masked Δ sent | ε=${cycle.epsilonSpent.toFixed(2)} | 0 B raw`,
          'privacy',
        );
        break;
      case 4:
        pushLog(
          `${kBase}-s4`,
          'AMR-HUB',
          `DP aggregate complete (σ=0.5) | global model v1.${cycle.modelMinorVersion} pushed`,
          'privacy',
        );
        break;
      case 5:
        pushLog(
          `${kBase}-s5`,
          scenario.targetDisplayId,
          `decision ${scenario.decisionId} proposed (${(scenario.confidence * 100).toFixed(0)}% conf)`,
          'action',
        );
        break;
      case 6:
        pushLog(
          `${kBase}-s6-${cycle.actedInCycle ? 'done' : 'wait'}`,
          scenario.targetDisplayId,
          cycle.actedInCycle
            ? `actuator ${scenario.actionCommand} executed -> ${scenario.afterActionMetricValue}`
            : `awaiting operator approval for ${scenario.actionCommand}`,
          'action',
        );
        break;
      case 7:
        pushLog(
          `${kBase}-s7`,
          'AMR-HUB',
          `KPIs updated | downtime -${kpis.downtime_avoided_min}m | delay -${kpis.delay_reduction_pct}%`,
          'info',
        );
        break;
    }
  }, [
    cycle.scenarioId,
    cycle.step,
    cycle.actedInCycle,
    cycle.modelMinorVersion,
    cycle.epsilonSpent,
    scenario,
    kpis.downtime_avoided_min,
    kpis.delay_reduction_pct,
    pushLog,
  ]);

  const drainTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const toggleNetworkCut = useCallback(async () => {
    const nextCut = !networkCut;
    setNetworkCut(nextCut);
    const res = await toggleNodePartitionApi('*', nextCut);
    if (res.isReplayMode) markReplay();

    if (drainTimerRef.current) {
      clearInterval(drainTimerRef.current);
      drainTimerRef.current = null;
    }

    if (nextCut) {
      const spec = SCENARIOS[cycle.scenarioId];
      setDraining(false);
      setBufferBySite((prev) => {
        const seeded = { ...prev };
        for (const s of AMRAVATI_SITES) {
          if (s.lane !== 'hub') seeded[s.id] = (seeded[s.id] ?? 0) + (s.id === spec.targetSiteId ? 2 : 1);
        }
        return seeded;
      });
      setLocalAlertsCount((prev) => ({
        ...prev,
        [spec.targetSiteId]: (prev[spec.targetSiteId] ?? 0) + 1,
      }));
      pushLog(
        `net-cut-${Date.now()}`,
        spec.targetDisplayId,
        'uplink cut (simulated) | local detection active, SQLite store-and-forward buffering',
        'alert',
      );
    } else {
      // C3: Drain queued buffers smoothly step-by-step on reconnect so user sees replay
      setDraining(true);
      pushLog(
        `net-restore-${Date.now()}`,
        'AMR-HUB',
        'uplink restored | replaying buffered derived outputs with idempotency keys',
        'info',
      );
      drainTimerRef.current = setInterval(() => {
        setBufferBySite((prev) => {
          const next: Record<string, number> = {};
          let remaining = 0;
          for (const [k, v] of Object.entries(prev)) {
            const reduced = v <= 1 ? 0 : Math.floor(v / 2);
            if (reduced > 0) {
              next[k] = reduced;
              remaining += reduced;
            }
          }
          if (remaining === 0 && drainTimerRef.current) {
            clearInterval(drainTimerRef.current);
            drainTimerRef.current = null;
            setDraining(false);
          }
          return next;
        });
      }, 240);
    }
  }, [networkCut, cycle.scenarioId, markReplay, pushLog]);

  useEffect(() => {
    return () => {
      if (drainTimerRef.current) clearInterval(drainTimerRef.current);
    };
  }, []);

  const activeScenarioDecision = useMemo(
    () =>
      decisions.find((d) => d.decision_id === scenario.decisionId) ??
      decisions.find((d) => d.vertical === scenario.vertical && d.status === 'proposed') ??
      decisions[0] ??
      null,
    [decisions, scenario.decisionId, scenario.vertical],
  );

  // C1 Unified decision approve/reject handler shared across Map card, Cycle card, and Decisions tab
  const handleDecisionAction = useCallback(
    async (decisionId: string, action: 'approve' | 'reject') => {
      const targetDec = decisions.find((d) => d.decision_id === decisionId);
      const res =
        action === 'approve'
          ? await approveDecisionApi(session, decisionId, true)
          : await rejectDecisionApi(session, decisionId);
      if (res.isReplayMode) markReplay();
      setDecisions((prev) => prev.map((d) => (d.decision_id === decisionId ? res.data : d)));

      const matchesScenario =
        decisionId === scenario.decisionId || targetDec?.vertical === scenario.vertical;

      if (action === 'approve' && matchesScenario) {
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
        pushLog(
          `dec-approve-${decisionId}-${Date.now()}`,
          scenario.targetDisplayId,
          `approved ${decisionId} -> dispatched ${scenario.actionCommand}`,
          'action',
        );
      } else if (action === 'reject') {
        pushLog(
          `dec-reject-${decisionId}-${Date.now()}`,
          scenario.targetDisplayId,
          `decision ${decisionId} rejected by ${session.role}`,
          'info',
        );
      }
    },
    [decisions, session, markReplay, scenario, pushLog],
  );

  const handleApproveCycleDecision = useCallback(async () => {
    if (!activeScenarioDecision) return;
    await handleDecisionAction(activeScenarioDecision.decision_id, 'approve');
  }, [activeScenarioDecision, handleDecisionAction]);

  const handleRejectCycleDecision = useCallback(async () => {
    if (!activeScenarioDecision) return;
    await handleDecisionAction(activeScenarioDecision.decision_id, 'reject');
  }, [activeScenarioDecision, handleDecisionAction]);

  // Merge live heartbeats + cycle state + networkCut buffer into unified site rows
  const sitesWithRuntime: EnclaveRuntimeRow[] = useMemo(() => {
    const hbById = new Map(fleetHeartbeats.map((h) => [h.node_id, h]));
    const peerOfflineId = PEER_OFFLINE_BY_VERTICAL[scenario.vertical];
    return AMRAVATI_SITES.map((site) => {
      const hb = hbById.get(site.id);
      const isTarget = site.id === scenario.targetSiteId;
      const peerOffline = networkCut && site.id === peerOfflineId;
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
      const liveMetricValue = isTarget
        ? cycle.actedInCycle
          ? scenario.afterActionMetricValue
          : cycle.step >= 2
            ? scenario.vertical === 'energy'
              ? '0.85 kW (-78% night bypass)'
              : scenario.vertical === 'industrial'
                ? '6.42 mm/s · 89.5°C · 1468 RPM'
                : '28.4 veh · 14.2 km/h (Congested)'
            : site.baselineMetricValue
        : site.baselineMetricValue;

      const seed = deterministicSeedRatio(site.id);
      const baseInf = hb?.inference_latency_p95_ms ?? site.latencyP95Ms;
      const inferenceMs =
        site.lane === 'hub'
          ? Number((baseInf + (seed - 0.5) * 0.45).toFixed(2))
          : Number((baseInf + 0.008 + seed * 0.029).toFixed(3));
      const sensorToAlertMs =
        site.lane === 'hub'
          ? Number((4.8 + seed * 2.1).toFixed(2))
          : Number((1.65 + seed * 2.85 + (site.lane === 'industrial' ? 0.55 : 0)).toFixed(2));

      return {
        site,
        status,
        peerOffline,
        alertActive,
        lastScore,
        liveMetricValue,
        latencyP95Ms: baseInf,
        inferenceMs,
        sensorToAlertMs,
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

  const privacyComparison = useMemo(() => {
    const edgeNodeCount = Math.max(1, AMRAVATI_SITES.filter((s) => s.lane !== 'hub').length);
    const bytesPerReading = 128;
    const readingsPerNode = Math.max(1, Math.round(kpis.raw_bytes_kept_local / (edgeNodeCount * bytesPerReading)));
    const centralizedMb = Number(
      ((edgeNodeCount * readingsPerNode * bytesPerReading) / (1024 * 1024)).toFixed(2),
    );
    const maskedUpdatesKb = Number((kpis.derived_bytes_transmitted / 1024).toFixed(1));
    return {
      centralizedMb,
      maskedUpdatesKb,
      edgeNodeCount,
      readingsPerNode,
      bytesPerReading,
      assumptionTooltip: `Estimate (Simulated): ${edgeNodeCount} edge nodes × ~${readingsPerNode} telemetry windows/node × ${bytesPerReading} B/reading vs derived/masked X25519 updates (${kpis.derived_bytes_transmitted.toLocaleString()} B).`,
    };
  }, [kpis.raw_bytes_kept_local, kpis.derived_bytes_transmitted]);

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
    guidedDemo,
    startGuidedDemo: () => {
      setGuidedDemo(true);
      setCityView(false);
      setCycle((s) => ({ ...createInitialCycleState('energy_tamper'), modelMinorVersion: s.modelMinorVersion, isPlaying: true }));
    },
    stopGuidedDemo: () => {
      setGuidedDemo(false);
      setCycle((s) => cycleReducer(s, { type: 'SET_PLAYING', isPlaying: false }));
    },
    privacyView,
    setPrivacyView,
    isReplayMode,
    liveBackendFailed: liveBackendConfigured && isReplayMode,
    prefersReducedMotion,
    sitesWithRuntime,
    decisions,
    activeScenarioDecision,
    eventLog,
    kpis,
    kpiStrip,
    privacyComparison,
    ledgers: liveLedgers,
    auditIntegrity,
    attackResults: ATTACK_RESULTS,
    selectScenario: (scenarioId: ScenarioId) => {
      setGuidedDemo(false);
      setCityView(scenarioId === 'civic_congestion');
      setCycle((s) => cycleReducer(s, { type: 'SELECT_SCENARIO', scenarioId }));
    },
    play: () => {
      if (cycle.scenarioId === 'civic_congestion') setCityView(true);
      setCycle((s) => cycleReducer(s, { type: 'SET_PLAYING', isPlaying: true }));
    },
    pause: () => {
      setGuidedDemo(false);
      setCycle((s) => cycleReducer(s, { type: 'SET_PLAYING', isPlaying: false }));
    },
    nextStep: () => setCycle((s) => cycleReducer(s, { type: 'NEXT_STEP' })),
    restart: () => setCycle((s) => cycleReducer(s, { type: 'RESTART' })),
    approveAndAct: handleApproveCycleDecision,
    rejectCycleDecision: handleRejectCycleDecision,
    handleDecisionAction,
  };
}
