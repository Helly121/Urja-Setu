/**
 * FLMetricsPanel.tsx — Global Federated Model Convergence & Round Metrics
 * 
 * Displays:
 * 1. Global KPI cards for the active training round (Accuracy, Loss, ROC-AUC, F1, Quorum).
 * 2. Interactive SVG Convergence Trajectory Chart supporting ROC-AUC, Loss, Accuracy, and F1.
 * 3. Architectural Benchmark comparison overlays (Centralized Ceiling vs Local-Only Baseline).
 * 4. Active round Confusion Matrix with Precision, Recall, and Specificity metrics.
 */

import React, { useState } from 'react';
import {
  TrendingUp,
  Target,
  ShieldCheck,
  Eye,
  Crosshair,
  BarChart2,
} from 'lucide-react';
import type { RoundRecord, CentralizedBenchmark, LocalOnlyBenchmark } from '../../types/fl';

export interface FLMetricsPanelProps {
  currentRoundData: RoundRecord;
  roundsHistory: RoundRecord[];
  centralizedBenchmark: CentralizedBenchmark;
  localOnlyBenchmark: LocalOnlyBenchmark;
  onSelectRound: (round: number) => void;
}

type MetricType = 'roc_auc' | 'loss' | 'accuracy' | 'f1';

export const FLMetricsPanel: React.FC<FLMetricsPanelProps> = ({
  currentRoundData,
  roundsHistory,
  centralizedBenchmark,
  localOnlyBenchmark,
  onSelectRound,
}) => {
  const [activeMetric, setActiveMetric] = useState<MetricType>('roc_auc');
  const [showBenchmarks, setShowBenchmarks] = useState(true);

  // SVG Chart Config
  const chartWidth = 520;
  const chartHeight = 160;
  const padding = { top: 20, right: 30, bottom: 25, left: 40 };
  const graphWidth = chartWidth - padding.left - padding.right;
  const graphHeight = chartHeight - padding.top - padding.bottom;

  // Extract metric values across all rounds
  const getRoundValue = (r: RoundRecord, metric: MetricType): number => {
    switch (metric) {
      case 'roc_auc':
        return r.test_roc_auc;
      case 'loss':
        return r.test_loss;
      case 'accuracy':
        return r.test_accuracy;
      case 'f1':
        return r.test_f1;
    }
  };

  const allValues = roundsHistory.map((r) => getRoundValue(r, activeMetric));
  
  // Benchmark values
  const getCentralizedValue = (metric: MetricType): number => {
    switch (metric) {
      case 'roc_auc':
        return centralizedBenchmark.test_roc_auc;
      case 'loss':
        return centralizedBenchmark.final_loss;
      case 'accuracy':
        return centralizedBenchmark.test_accuracy;
      case 'f1':
        return centralizedBenchmark.test_f1;
    }
  };

  const getLocalOnlyValue = (metric: MetricType): number => {
    switch (metric) {
      case 'roc_auc':
        return localOnlyBenchmark.average_test_roc_auc;
      case 'loss':
        return 1.25; // estimated local loss
      case 'accuracy':
        return 0.44; // local accuracy
      case 'f1':
        return localOnlyBenchmark.average_test_f1;
    }
  };

  const centVal = getCentralizedValue(activeMetric);
  const localVal = getLocalOnlyValue(activeMetric);

  const minVal = Math.min(...allValues, localVal, 0);
  const maxVal = Math.max(...allValues, centVal, 1.0);
  const valRange = maxVal - minVal || 1;

  // Generate SVG points for progressive rounds (up to current round) and full ghost trajectory
  const points = roundsHistory.map((r, idx) => {
    const x = padding.left + (idx / (roundsHistory.length - 1 || 1)) * graphWidth;
    const normY = (getRoundValue(r, activeMetric) - minVal) / valRange;
    const y = padding.top + graphHeight - normY * graphHeight;
    return { x, y, round: r.round, val: getRoundValue(r, activeMetric) };
  });

  const polylineStr = points
    .slice(0, currentRoundData.round)
    .map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`)
    .join(' ');

  const ghostPolylineStr = points
    .map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`)
    .join(' ');

  // Compute confusion matrix metrics
  const cm = currentRoundData.confusion_matrix;
  const precision = cm.tp + cm.fp > 0 ? (cm.tp / (cm.tp + cm.fp)) * 100 : 0;
  const recall = cm.tp + cm.fn > 0 ? (cm.tp / (cm.tp + cm.fn)) * 100 : 0;
  const specificity = cm.tn + cm.fp > 0 ? (cm.tn / (cm.tn + cm.fp)) * 100 : 0;

  return (
    <div className="space-y-4">
      {/* 1. Global Round KPI Cards */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        {/* Metric 1: ROC-AUC */}
        <div className="p-3.5 rounded-xl bg-[#071324] border border-[#142842] shadow-lg">
          <div className="flex items-center justify-between text-slate-400 mb-1">
            <span className="text-[10px] font-mono uppercase tracking-wider">Global ROC-AUC</span>
            <Target className="w-4 h-4 text-[#B8FF65]" />
          </div>
          <div className="text-xl sm:text-2xl font-bold font-mono text-[#B8FF65]">
            {(currentRoundData.test_roc_auc * 100).toFixed(1)}%
          </div>
          <div className="text-[10px] font-mono text-slate-400 mt-1 flex items-center gap-1">
            <span className="text-[#38BDF8]">
              {currentRoundData.round > 1
                ? `${((currentRoundData.test_roc_auc - roundsHistory[0].test_roc_auc) * 100).toFixed(1)}% vs R1`
                : 'Initial broadcast'}
            </span>
          </div>
        </div>

        {/* Metric 2: Test Loss */}
        <div className="p-3.5 rounded-xl bg-[#071324] border border-[#142842] shadow-lg">
          <div className="flex items-center justify-between text-slate-400 mb-1">
            <span className="text-[10px] font-mono uppercase tracking-wider">Test Loss (BCE)</span>
            <TrendingUp className="w-4 h-4 text-[#38BDF8]" />
          </div>
          <div className="text-xl sm:text-2xl font-bold font-mono text-white">
            {currentRoundData.test_loss.toFixed(4)}
          </div>
          <div className="text-[10px] font-mono text-slate-400 mt-1">
            Held-out global validation
          </div>
        </div>

        {/* Metric 3: F1-Score */}
        <div className="p-3.5 rounded-xl bg-[#071324] border border-[#142842] shadow-lg">
          <div className="flex items-center justify-between text-slate-400 mb-1">
            <span className="text-[10px] font-mono uppercase tracking-wider">Global F1 Score</span>
            <Crosshair className="w-4 h-4 text-[#38BDF8]" />
          </div>
          <div className="text-xl sm:text-2xl font-bold font-mono text-[#38BDF8]">
            {currentRoundData.test_f1.toFixed(3)}
          </div>
          <div className="text-[10px] font-mono text-slate-400 mt-1">
            Prec: {precision.toFixed(1)}% • Rec: {recall.toFixed(1)}%
          </div>
        </div>

        {/* Metric 4: Quorum & Participation */}
        <div className="p-3.5 rounded-xl bg-[#071324] border border-[#142842] shadow-lg">
          <div className="flex items-center justify-between text-slate-400 mb-1">
            <span className="text-[10px] font-mono uppercase tracking-wider">Quorum Consensus</span>
            <ShieldCheck className="w-4 h-4 text-[#B8FF65]" />
          </div>
          <div className="text-xl sm:text-2xl font-bold font-mono text-white">
            {currentRoundData.client_count} / {roundsHistory[0].client_count} Enclaves
          </div>
          <div className="text-[10px] font-mono text-[#B8FF65] mt-1">
            100% Regional Quorum
          </div>
        </div>
      </div>

      {/* 2. Convergence Trajectory Chart */}
      <div className="p-4 sm:p-5 rounded-2xl bg-[#071324] border border-[#142842] shadow-xl space-y-3">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-[#14263D]">
          <div>
            <div className="flex items-center gap-2">
              <h3 className="font-display font-semibold text-white text-sm">
                Model Convergence Trajectory
              </h3>
              <span className="text-[10px] font-mono text-slate-400">
                (Round 1 → #{roundsHistory.length})
              </span>
            </div>
            <p className="text-xs text-slate-400 font-sans mt-0.5">
              Click any round on the curve to inspect historic weights and metrics.
            </p>
          </div>

          <div className="flex items-center gap-2">
            {/* Metric Selector Buttons */}
            <div className="flex items-center p-1 rounded-xl bg-[#050D18] border border-[#122338]">
              {(
                [
                  { id: 'roc_auc', label: 'ROC-AUC' },
                  { id: 'loss', label: 'Loss' },
                  { id: 'f1', label: 'F1 Score' },
                  { id: 'accuracy', label: 'Accuracy' },
                ] as const
              ).map((m) => (
                <button
                  key={m.id}
                  onClick={() => setActiveMetric(m.id)}
                  className={`px-2.5 py-1 rounded-lg text-xs font-mono transition-all ${
                    activeMetric === m.id
                      ? 'bg-[#38BDF8] text-slate-950 font-bold shadow'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  {m.label}
                </button>
              ))}
            </div>

            {/* Toggle Benchmark Comparison */}
            <button
              onClick={() => setShowBenchmarks(!showBenchmarks)}
              className={`p-1.5 rounded-xl border text-xs font-mono transition-all flex items-center gap-1 ${
                showBenchmarks
                  ? 'bg-[#B8FF65]/15 border-[#B8FF65]/40 text-[#B8FF65]'
                  : 'bg-[#050D18] border-[#162D4A] text-slate-500 hover:text-slate-300'
              }`}
              title="Toggle Centralized and Local baseline benchmark comparison"
            >
              <Eye className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">Baselines</span>
            </button>
          </div>
        </div>

        {/* SVG Chart Rendering */}
        <div className="relative w-full overflow-hidden bg-[#050D18] rounded-xl border border-[#122338] p-2">
          <svg
            viewBox={`0 0 ${chartWidth} ${chartHeight}`}
            className="w-full h-44 select-none overflow-visible"
          >
            {/* Grid lines */}
            {[0, 0.25, 0.5, 0.75, 1.0].map((frac, idx) => {
              const y = padding.top + graphHeight * (1 - frac);
              const labelVal = minVal + frac * valRange;
              return (
                <g key={idx}>
                  <line
                    x1={padding.left}
                    y1={y}
                    x2={chartWidth - padding.right}
                    y2={y}
                    stroke="#14263D"
                    strokeDasharray="3,3"
                    strokeWidth="1"
                  />
                  <text
                    x={padding.left - 6}
                    y={y + 3}
                    textAnchor="end"
                    className="text-[9px] font-mono fill-slate-500"
                  >
                    {activeMetric === 'roc_auc' || activeMetric === 'accuracy'
                      ? `${(labelVal * 100).toFixed(0)}%`
                      : labelVal.toFixed(2)}
                  </text>
                </g>
              );
            })}

            {/* Benchmark Overlay Lines */}
            {showBenchmarks && (
              <>
                {/* Centralized Ceiling */}
                {(() => {
                  const centY =
                    padding.top + graphHeight - ((centVal - minVal) / valRange) * graphHeight;
                  return (
                    <g>
                      <line
                        x1={padding.left}
                        y1={centY}
                        x2={chartWidth - padding.right}
                        y2={centY}
                        stroke="#B8FF65"
                        strokeWidth="1.5"
                        strokeDasharray="5,4"
                        opacity="0.8"
                      />
                      <text
                        x={chartWidth - padding.right - 4}
                        y={centY - 4}
                        textAnchor="end"
                        className="text-[8px] font-mono fill-[#B8FF65] font-bold"
                      >
                        Centralized Ceiling (Upper Bound)
                      </text>
                    </g>
                  );
                })()}

                {/* Local-Only Baseline */}
                {(() => {
                  const localY =
                    padding.top + graphHeight - ((localVal - minVal) / valRange) * graphHeight;
                  return (
                    <g>
                      <line
                        x1={padding.left}
                        y1={localY}
                        x2={chartWidth - padding.right}
                        y2={localY}
                        stroke="#F59E0B"
                        strokeWidth="1.5"
                        strokeDasharray="5,4"
                        opacity="0.8"
                      />
                      <text
                        x={chartWidth - padding.right - 4}
                        y={localY + 11}
                        textAnchor="end"
                        className="text-[8px] font-mono fill-[#F59E0B] font-bold"
                      >
                        Local-Only (No Collab)
                      </text>
                    </g>
                  );
                })()}
              </>
            )}

            {/* Ghost Full Trajectory */}
            <polyline
              fill="none"
              stroke="#1E3A5F"
              strokeWidth="2"
              strokeDasharray="3,3"
              points={ghostPolylineStr}
            />

            {/* Active Round History Polyline */}
            <polyline
              fill="none"
              stroke="#38BDF8"
              strokeWidth="2.5"
              strokeLinecap="round"
              strokeLinejoin="round"
              points={polylineStr}
            />

            {/* Clickable Round Points */}
            {points.map((p) => {
              const isSelected = p.round === currentRoundData.round;
              const isPast = p.round <= currentRoundData.round;

              return (
                <g
                  key={p.round}
                  className="cursor-pointer group"
                  onClick={() => onSelectRound(p.round)}
                >
                  <circle
                    cx={p.x}
                    cy={p.y}
                    r={isSelected ? 6 : isPast ? 3.5 : 2}
                    fill={isSelected ? '#B8FF65' : isPast ? '#38BDF8' : '#1E3A5F'}
                    stroke={isSelected ? '#050B14' : '#050D18'}
                    strokeWidth={isSelected ? 2 : 1}
                    className="transition-all hover:scale-150"
                  />
                  {isSelected && (
                    <text
                      x={p.x}
                      y={p.y - 10}
                      textAnchor="middle"
                      className="text-[9px] font-mono font-bold fill-[#B8FF65]"
                    >
                      R#{p.round}
                    </text>
                  )}
                </g>
              );
            })}
          </svg>

          {/* Chart Sub-legend */}
          <div className="flex flex-wrap items-center justify-between gap-2 px-2 pt-1 border-t border-[#122338] text-[10px] font-mono text-slate-400">
            <div className="flex items-center gap-3">
              <span className="flex items-center gap-1.5">
                <span className="w-2.5 h-0.5 bg-[#38BDF8]" />
                UrjaSetu FedAvg
              </span>
              {showBenchmarks && (
                <>
                  <span className="flex items-center gap-1.5 text-[#B8FF65]">
                    <span className="w-2.5 h-0.5 bg-[#B8FF65] border-t border-dashed" />
                    Centralized
                  </span>
                  <span className="flex items-center gap-1.5 text-[#F59E0B]">
                    <span className="w-2.5 h-0.5 bg-[#F59E0B] border-t border-dashed" />
                    Local-Only
                  </span>
                </>
              )}
            </div>
            <span>
              Active R#{currentRoundData.round}:{' '}
              <strong className="text-white">
                {activeMetric === 'roc_auc' || activeMetric === 'accuracy'
                  ? `${(getRoundValue(currentRoundData, activeMetric) * 100).toFixed(1)}%`
                  : getRoundValue(currentRoundData, activeMetric).toFixed(4)}
              </strong>
            </span>
          </div>
        </div>
      </div>

      {/* 3. Confusion Matrix Breakdown Card */}
      <div className="p-4 rounded-xl bg-[#071324] border border-[#142842] shadow-lg">
        <div className="flex items-center justify-between pb-2 mb-3 border-b border-[#14263D]">
          <div className="flex items-center gap-2">
            <BarChart2 className="w-4 h-4 text-[#38BDF8]" />
            <h4 className="font-display font-semibold text-white text-xs">
              Global Confusion Matrix (Round #{currentRoundData.round})
            </h4>
          </div>
          <span className="text-[10px] font-mono text-slate-400">
            Held-out Test Evaluation
          </span>
        </div>

        <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-center">
          <div className="p-2.5 rounded-lg bg-[#050D18] border border-emerald-500/20">
            <div className="text-[10px] font-mono text-slate-400">TRUE POSITIVES (TP)</div>
            <div className="text-lg font-mono font-bold text-emerald-400 mt-0.5">{cm.tp}</div>
            <div className="text-[9px] text-slate-500 font-mono">Flagged true anomalies</div>
          </div>

          <div className="p-2.5 rounded-lg bg-[#050D18] border border-red-500/20">
            <div className="text-[10px] font-mono text-slate-400">FALSE POSITIVES (FP)</div>
            <div className="text-lg font-mono font-bold text-amber-400 mt-0.5">{cm.fp}</div>
            <div className="text-[9px] text-slate-500 font-mono">Normal flagged</div>
          </div>

          <div className="p-2.5 rounded-lg bg-[#050D18] border border-red-500/30">
            <div className="text-[10px] font-mono text-slate-400">FALSE NEGATIVES (FN)</div>
            <div className="text-lg font-mono font-bold text-red-400 mt-0.5">{cm.fn}</div>
            <div className="text-[9px] text-slate-500 font-mono">Missed anomalies</div>
          </div>

          <div className="p-2.5 rounded-lg bg-[#050D18] border border-[#142842]">
            <div className="text-[10px] font-mono text-slate-400">TRUE NEGATIVES (TN)</div>
            <div className="text-lg font-mono font-bold text-slate-200 mt-0.5">{cm.tn}</div>
            <div className="text-[9px] text-slate-500 font-mono">Normal verified</div>
          </div>
        </div>

        <div className="mt-3 pt-2 border-t border-[#122338] flex flex-wrap items-center justify-between gap-2 text-[11px] font-mono text-slate-400">
          <span>
            Sensitivity / Recall:{' '}
            <strong className="text-[#B8FF65]">{recall.toFixed(1)}%</strong>
          </span>
          <span>
            Precision: <strong className="text-[#38BDF8]">{precision.toFixed(1)}%</strong>
          </span>
          <span>
            Specificity: <strong className="text-slate-300">{specificity.toFixed(1)}%</strong>
          </span>
        </div>
      </div>
    </div>
  );
};
