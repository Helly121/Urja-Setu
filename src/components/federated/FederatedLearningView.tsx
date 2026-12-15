/**
 * FederatedLearningView.tsx — UrjaSetu Federated Learning Visualizer & Laboratory
 * 
 * Comprehensive interactive federated learning demonstration environment:
 * 1. Interactive 5-client mesh network with central aggregator and 4-phase animated telemetry.
 * 2. Training controls: Start, pause, resume, reset, step forward/backward, speed controls, and round scrubbing.
 * 3. Round performance convergence metrics, trajectories, benchmark comparisons, and confusion matrices.
 * 4. Regional client detail drawer with local SGD loss, gradient L2-norm clipping, and non-IID characteristics.
 * 5. Deep-dive FedAvg aggregation engine with sample weight partitions and mathematical breakdown.
 * 
 * All data is sourced deterministically from EXP-URJA-FL-2026-R20 experiment results.
 */

import React, { useState, useEffect, useCallback, useMemo } from 'react';
import {
  Share2,
  ShieldCheck,
  Layers,
  Lock,
  Info,
  Play,
  RefreshCw,
} from 'lucide-react';
import experimentDataRaw from '../../data/federatedExperimentResults.json';
import type { FederatedExperimentPayload } from '../../types/fl';
import type { AuthSession, Vertical } from '../../types/platform';
import {
  PRIVACY_BUDGET,
  REGIONAL_CLIENTS,
} from '../../data/projectFacts';
import { MULTI_VERTICAL_RESULTS } from '../../data/replaySnapshot';
import { fetchLiveFlRounds, startLiveFlApi } from '../../services/controlPlaneApi';
import { canControlFlForVertical } from '../../services/rbac';

import { FLTrainingControls, type FLTrainingPhase } from './FLTrainingControls';
import { FLNetworkCanvas } from './FLNetworkCanvas';
import { FLMetricsPanel } from './FLMetricsPanel';
import { RegionalClientDrawer } from './RegionalClientDrawer';
import { FedAvgExplainer } from './FedAvgExplainer';

const experimentData = experimentDataRaw as unknown as FederatedExperimentPayload;

interface FederatedLearningViewProps {
  session?: AuthSession;
  onReplayDetected?: () => void;
}

export const FederatedLearningView: React.FC<FederatedLearningViewProps> = ({
  session,
  onReplayDetected,
}) => {
  const { metadata, regional_clients, benchmarks } = experimentData;
  const fedavgHistory = benchmarks.fedavg.rounds_history;

  const [flMode, setFlMode] = useState<'replay' | 'live'>('replay');
  const [selectedVertical, setSelectedVertical] = useState<Vertical>('energy');
  const [liveRounds, setLiveRounds] = useState<Array<Record<string, unknown>>>([]);
  const [liveStatusMsg, setLiveStatusMsg] = useState<string | null>(null);

  const loadLiveFl = useCallback(async () => {
    if (!session) return;
    const res = await fetchLiveFlRounds(session, selectedVertical);
    if (res.isReplayMode && onReplayDetected) onReplayDetected();
    setLiveRounds(res.data.rounds_history);
  }, [session, selectedVertical, onReplayDetected]);

  useEffect(() => {
    if (flMode === 'live') {
      void loadLiveFl();
    }
  }, [flMode, loadLiveFl]);

  const handleStartLiveFl = async () => {
    if (!session) return;
    const res = await startLiveFlApi(session, {
      vertical: selectedVertical,
      rounds: 5,
      algorithm: 'fedavg',
      secure_aggregation: true,
    });
    if (res.isReplayMode && onReplayDetected) onReplayDetected();
    setLiveStatusMsg(
      res.isReplayMode
        ? `API offline: showing benchmark summary for ${selectedVertical}.`
        : `Started live Flower gRPC federation for ${selectedVertical} (5 rounds, SecAgg + Ed25519).`,
    );
    await loadLiveFl();
  };

  // Active round state (1 to total_rounds)
  const [currentRoundNum, setCurrentRoundNum] = useState<number>(1);
  const [isPlaying, setIsPlaying] = useState<boolean>(false);
  const [playSpeed, setPlaySpeed] = useState<number>(1);
  const [currentPhase, setCurrentPhase] = useState<FLTrainingPhase>('aggregation');
  const [selectedClientId, setSelectedClientId] = useState<string | null>(null);

  // Active round data safely indexed
  const currentRound = useMemo(() => {
    return fedavgHistory[currentRoundNum - 1] || fedavgHistory[fedavgHistory.length - 1];
  }, [fedavgHistory, currentRoundNum]);

  // Synchronous phase lifecycle progression during automated playback
  useEffect(() => {
    if (!isPlaying) return;

    // Phase cycle: local_training -> upload_clipping -> aggregation -> broadcast -> next round
    const phaseOrder: FLTrainingPhase[] = [
      'local_training',
      'upload_clipping',
      'aggregation',
      'broadcast',
    ];

    const phaseDuration = 900 / playSpeed;

    const interval = setInterval(() => {
      setCurrentPhase((prevPhase) => {
        const nextIdx = (phaseOrder.indexOf(prevPhase) + 1) % phaseOrder.length;

        // If cycling back to local_training, advance round
        if (nextIdx === 0) {
          setCurrentRoundNum((prevRound) => {
            if (prevRound >= fedavgHistory.length) {
              setIsPlaying(false);
              return prevRound;
            }
            return prevRound + 1;
          });
        }

        return phaseOrder[nextIdx];
      });
    }, phaseDuration);

    return () => clearInterval(interval);
  }, [isPlaying, playSpeed, fedavgHistory.length]);

  // Playback Control Callbacks
  const handlePlayPause = useCallback(() => {
    if (currentRoundNum >= fedavgHistory.length) {
      setCurrentRoundNum(1);
      setCurrentPhase('local_training');
    }
    setIsPlaying((prev) => !prev);
  }, [currentRoundNum, fedavgHistory.length]);

  const handleStepForward = useCallback(() => {
    setIsPlaying(false);
    setCurrentRoundNum((prev) => Math.min(prev + 1, fedavgHistory.length));
  }, [fedavgHistory.length]);

  const handleStepBackward = useCallback(() => {
    setIsPlaying(false);
    setCurrentRoundNum((prev) => Math.max(prev - 1, 1));
  }, []);

  const handleReset = useCallback(() => {
    setIsPlaying(false);
    setCurrentRoundNum(1);
    setCurrentPhase('local_training');
  }, []);

  const handleSelectRound = useCallback((round: number) => {
    setIsPlaying(false);
    setCurrentRoundNum(round);
  }, []);

  return (
    <div className="flex-1 flex flex-col h-full overflow-y-auto p-4 sm:p-6 space-y-6 bg-[#050B14] text-slate-100">
      {/* 1. Header Banner */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-4 border-b border-[#14263D]">
        <div>
          <div className="flex items-center gap-2.5">
            <h1 className="text-xl sm:text-2xl font-bold tracking-tight text-white font-display">
              Federated Learning Visualizer
            </h1>
            <span className="px-2.5 py-0.5 text-[10px] font-mono tracking-wider font-semibold text-[#B8FF65] bg-[#B8FF65]/10 rounded border border-[#B8FF65]/30">
              ACADEMIC BENCHMARK
            </span>
          </div>
          <p className="text-xs sm:text-sm text-slate-400 mt-1 font-sans">
            Interactive multi-region parameter aggregation (DP-FedAvg) across {REGIONAL_CLIENTS.count} Indian Power Grid Enclaves without transmitting private consumption telemetry.
          </p>
        </div>

        {/* Experiment Badges + Live/Offline + Vertical Selector */}
        <div className="flex flex-wrap items-center gap-2 text-xs font-mono">
          <div className="inline-flex rounded-lg bg-[#071324] border border-[#142842] p-0.5">
            {(['replay', 'live'] as const).map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => setFlMode(m)}
                className={`px-2.5 py-1 rounded-md text-[11px] uppercase transition-colors ${
                  flMode === m ? 'bg-[#38BDF8] text-black font-bold' : 'text-slate-400 hover:text-white'
                }`}
              >
                {m === 'replay' ? '20-Round Replay' : 'Live Flower API'}
              </button>
            ))}
          </div>

          <div className="inline-flex rounded-lg bg-[#071324] border border-[#142842] p-0.5">
            {(['energy', 'industrial', 'civic'] as const).map((v) => (
              <button
                key={v}
                type="button"
                onClick={() => setSelectedVertical(v)}
                className={`px-2.5 py-1 rounded-md text-[11px] uppercase transition-colors ${
                  selectedVertical === v
                    ? 'bg-[#B8FF65] text-black font-bold'
                    : 'text-slate-400 hover:text-white'
                }`}
              >
                {v}
              </button>
            ))}
          </div>

          <div className="px-3 py-1.5 rounded-xl bg-[#071324] border border-[#142842] text-slate-300 flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-[#B8FF65] animate-pulse" />
            <span className="text-slate-400">EXP ID:</span>
            <span className="text-[#38BDF8] font-bold">{metadata.experiment_id}</span>
          </div>
          <div className="px-3 py-1.5 rounded-xl bg-[#071324] border border-[#142842] text-slate-300 flex items-center gap-2">
            <Lock className="w-3.5 h-3.5 text-[#B8FF65]" />
            <span className="text-slate-400">DP BUDGET:</span>
            <span className="text-[#B8FF65] font-bold">ε ≤ {PRIVACY_BUDGET.epsilon.toFixed(1)}</span>
          </div>
        </div>
      </div>

      {/* Live Flower / Multi-Vertical Panel */}
      {(flMode === 'live' || selectedVertical !== 'energy') && (
        <div className="p-4 rounded-xl bg-[#081526] border border-[#1E3A5F] space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="text-xs font-mono text-[#38BDF8] uppercase font-bold">
                {flMode === 'live'
                  ? `Live Flower gRPC Federation (${selectedVertical})`
                  : `Multi-Vertical Benchmark Summary (${selectedVertical})`}
              </div>
              <div className="text-xs text-slate-400 mt-0.5">
                {selectedVertical === 'industrial'
                  ? `Industrial Fault AUC (DP-FedAvg): ${MULTI_VERTICAL_RESULTS.industrial.task_a_fault_classification.dp_fedavg.roc_auc.mean} · RUL MAE (DP-FedProx): ${MULTI_VERTICAL_RESULTS.industrial.task_b_rul_regression.dp_fedprox.mae_hours.mean}h`
                  : selectedVertical === 'civic'
                    ? `Civic 15m Queue MAE (DP-FedAvg): ${MULTI_VERTICAL_RESULTS.civic.traffic_queue_forecast_mae_vehicles.dp_fedavg.mean} veh · Delay Reduction: -${MULTI_VERTICAL_RESULTS.civic.adaptive_signal_optimization.delay_reduction_pct.mean}%`
                    : `Energy DP-FedAvg Calibrated F1: ${MULTI_VERTICAL_RESULTS.energy.headline_dp_fedavg.primary_calibrated_f1.toFixed(4)} · Multi-seed ROC-AUC: ${MULTI_VERTICAL_RESULTS.energy.headline_dp_fedavg.multiseed_roc_auc.mean}`}
              </div>
            </div>

            {session && flMode === 'live' && (
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => void loadLiveFl()}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#050C16] border border-[#1E3A5F] text-xs font-mono text-slate-200"
                >
                  <RefreshCw className="w-3.5 h-3.5" /> Refresh Rounds
                </button>
                {canControlFlForVertical(session.role, selectedVertical) && (
                  <button
                    type="button"
                    onClick={() => void handleStartLiveFl()}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#B8FF65] text-black text-xs font-mono font-bold"
                  >
                    <Play className="w-3.5 h-3.5" /> Start Live FL (SecAgg)
                  </button>
                )}
              </div>
            )}
          </div>

          {liveStatusMsg && <div className="text-xs font-mono text-[#B8FF65]">{liveStatusMsg}</div>}
          {flMode === 'live' && (
            <div className="text-xs font-mono text-slate-300">
              {liveRounds.length > 0
                ? `Persisted live Flower rounds: ${liveRounds.length} · Latest ε=${String(liveRounds[liveRounds.length - 1]?.estimated_dp_epsilon ?? '—')}`
                : 'No live Flower rounds persisted yet for this vertical; showing offline Energy 20-round visualizer below.'}
            </div>
          )}
        </div>
      )}

      {/* 2. Top Summary KPI Cards */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <div className="p-3.5 rounded-xl bg-[#071324] border border-[#142842]">
          <div className="flex items-center justify-between text-slate-400 mb-1">
            <span className="text-[10px] font-mono uppercase tracking-wider">Aggregation Algorithm</span>
            <Share2 className="w-4 h-4 text-[#38BDF8]" />
          </div>
          <div className="text-xl sm:text-2xl font-bold font-mono text-white">DP-FedAvg</div>
          <div className="text-[10px] font-mono text-[#B8FF65] mt-1">Sample-Weighted Averaging</div>
        </div>

        <div className="p-3.5 rounded-xl bg-[#071324] border border-[#142842]">
          <div className="flex items-center justify-between text-slate-400 mb-1">
            <span className="text-[10px] font-mono uppercase tracking-wider">Training Progress</span>
            <Layers className="w-4 h-4 text-[#B8FF65]" />
          </div>
          <div className="text-xl sm:text-2xl font-bold font-mono text-white">
            {currentRoundNum} / {metadata.total_rounds} Rounds
          </div>
          <div className="text-[10px] font-mono text-slate-400 mt-1">
            3 Local SGD Epochs / Round
          </div>
        </div>

        <div className="p-3.5 rounded-xl bg-[#071324] border border-[#142842]">
          <div className="flex items-center justify-between text-slate-400 mb-1">
            <span className="text-[10px] font-mono uppercase tracking-wider">L2 Gradient Clipping</span>
            <Lock className="w-4 h-4 text-[#38BDF8]" />
          </div>
          <div className="text-xl sm:text-2xl font-bold font-mono text-white">
            C = {PRIVACY_BUDGET.clipNorm.toFixed(1)}
          </div>
          <div className="text-[10px] font-mono text-slate-400 mt-1">
            Gaussian Multiplier σ = {PRIVACY_BUDGET.sigma.toFixed(2)}
          </div>
        </div>

        <div className="p-3.5 rounded-xl bg-[#071324] border border-[#142842]">
          <div className="flex items-center justify-between text-slate-400 mb-1">
            <span className="text-[10px] font-mono uppercase tracking-wider">Raw Data Transmission</span>
            <ShieldCheck className="w-4 h-4 text-[#B8FF65]" />
          </div>
          <div className="text-xl sm:text-2xl font-bold font-mono text-[#B8FF65]">0.00%</div>
          <div className="text-[10px] font-mono text-slate-400 mt-1">
            Strict Boundary Isolation
          </div>
        </div>
      </div>

      {/* 3. Training Controls Bar */}
      <FLTrainingControls
        currentRound={currentRoundNum}
        totalRounds={metadata.total_rounds}
        isPlaying={isPlaying}
        playSpeed={playSpeed}
        currentPhase={currentPhase}
        onPlayPause={handlePlayPause}
        onStepForward={handleStepForward}
        onStepBackward={handleStepBackward}
        onReset={handleReset}
        onChangeSpeed={setPlaySpeed}
        onSelectRound={handleSelectRound}
        onSelectPhase={setCurrentPhase}
      />

      {/* 4. Main Interactive Section: Network Canvas + Metrics Panel */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-6 items-start">
        {/* Left Column: Interactive FL Network (7 cols) */}
        <div className="xl:col-span-7 space-y-4">
          <FLNetworkCanvas
            currentRoundData={currentRound}
            regionalClients={regional_clients}
            currentPhase={currentPhase}
            isPlaying={isPlaying}
            selectedClientId={selectedClientId}
            onSelectClient={setSelectedClientId}
          />

          {/* Regional Enclave Quick Cards */}
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-2.5">
            {Object.keys(regional_clients).map((cId) => {
              const rep = currentRound.client_reports.find((r) => r.client_id === cId);
              const summary = regional_clients[cId];
              const isSelected = selectedClientId === cId;

              return (
                <button
                  key={cId}
                  onClick={() => setSelectedClientId(cId)}
                  className={`p-3 rounded-xl text-left border transition-all ${
                    isSelected
                      ? 'bg-[#38BDF8]/15 border-[#38BDF8] text-white shadow-lg'
                      : 'bg-[#071324] border-[#142842] hover:border-[#1E3A5F] text-slate-300'
                  }`}
                >
                  <div className="flex items-center justify-between mb-1">
                    <span className="font-mono text-xs font-bold text-[#38BDF8]">{cId}</span>
                    <span className="text-[9px] font-mono text-slate-500">
                      {rep?.sample_count} smp
                    </span>
                  </div>
                  <div className="text-[10px] text-slate-400 truncate">
                    {summary.region_name.split('(')[0].trim()}
                  </div>
                  <div className="text-[10px] font-mono text-[#B8FF65] mt-1">
                    F1: {rep?.val_f1.toFixed(3) ?? '—'}
                  </div>
                </button>
              );
            })}
          </div>
        </div>

        {/* Right Column: Round Convergence Metrics (5 cols) */}
        <div className="xl:col-span-5 space-y-4">
          <FLMetricsPanel
            currentRoundData={currentRound}
            roundsHistory={fedavgHistory}
            centralizedBenchmark={benchmarks.centralized}
            localOnlyBenchmark={benchmarks.local_only}
            onSelectRound={handleSelectRound}
          />
        </div>
      </div>

      {/* 5. FedAvg Aggregation Explainer & Mathematical Deep Dive */}
      <FedAvgExplainer
        currentRoundData={currentRound}
        regionalClients={regional_clients}
      />

      {/* 6. Scientific & Research Integrity Notice */}
      <div className="p-4 rounded-2xl bg-[#071324] border border-[#142842] flex items-start gap-3">
        <Info className="w-5 h-5 text-[#38BDF8] shrink-0 mt-0.5" />
        <div className="text-xs text-slate-300 font-sans leading-relaxed">
          <strong className="text-white">Academic Demonstration Notice: </strong>
          The convergence trajectories and regional metrics displayed reflect simulated empirical benchmark data (EXP-URJA-FL-2026-R20). Federated learning produces privacy-preserving model updates for research evaluation. No claim of live SCADA network manipulation or utility disconnections is made.
        </div>
      </div>

      {/* 7. Slide-over Client Telemetry Drawer */}
      <RegionalClientDrawer
        clientId={selectedClientId}
        onClose={() => setSelectedClientId(null)}
        regionalClients={regional_clients}
        currentRoundData={currentRound}
        roundsHistory={fedavgHistory}
      />
    </div>
  );
};
