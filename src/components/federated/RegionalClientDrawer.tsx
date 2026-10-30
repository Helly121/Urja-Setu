/**
 * RegionalClientDrawer.tsx — Regional Enclave Telemetry & Local Training Drawer
 * 
 * Displays deep telemetry for an individual regional client enclave:
 * - Local training status and DP parameter clipping diagnostics
 * - Sample count and non-IID dataset partitioning breakdown
 * - Local metric trajectory (Loss and F1 sparklines across completed rounds)
 * - FedAvg aggregation weight contribution and regional characteristics
 */

import React from 'react';
import {
  X,
  Cpu,
  Database,
  Lock,
  PieChart,
  Activity,
  MapPin,
  TrendingDown,
} from 'lucide-react';
import type { RegionalClientSummary, RoundRecord } from '../../types/fl';

export interface RegionalClientDrawerProps {
  clientId: string | null;
  onClose: () => void;
  regionalClients: Record<string, RegionalClientSummary>;
  currentRoundData: RoundRecord;
  roundsHistory: RoundRecord[];
}

export const RegionalClientDrawer: React.FC<RegionalClientDrawerProps> = ({
  clientId,
  onClose,
  regionalClients,
  currentRoundData,
  roundsHistory,
}) => {
  if (!clientId) return null;

  const clientSummary = regionalClients[clientId];
  const currentReport = currentRoundData.client_reports.find(
    (r) => r.client_id === clientId
  );

  if (!clientSummary || !currentReport) return null;

  // Compute total samples for FedAvg weight
  const totalRoundSamples = currentRoundData.client_reports.reduce(
    (acc, c) => acc + c.sample_count,
    0
  );
  const clientWeightPct =
    totalRoundSamples > 0
      ? ((currentReport.sample_count / totalRoundSamples) * 100).toFixed(2)
      : '0';

  // Region colors & info
  const regionConfig: Record<
    string,
    { color: string; states: string; discoms: number }
  > = {
    NR: {
      color: '#EF4444',
      states: 'Delhi, Uttar Pradesh, Punjab, Haryana, Rajasthan',
      discoms: 5,
    },
    WR: {
      color: '#38BDF8',
      states: 'Maharashtra, Gujarat, Madhya Pradesh, Goa',
      discoms: 4,
    },
    SR: {
      color: '#818CF8',
      states: 'Karnataka, Tamil Nadu, Andhra Pradesh, Telangana, Kerala',
      discoms: 4,
    },
    ER: {
      color: '#2DD4BF',
      states: 'West Bengal, Bihar, Odisha, Jharkhand',
      discoms: 3,
    },
    NER: {
      color: '#F59E0B',
      states: 'Assam, Meghalaya, Tripura & North-East States',
      discoms: 2,
    },
  };

  const currentConfig = regionConfig[clientId] || {
    color: '#38BDF8',
    states: 'National Grid Enclave',
    discoms: 3,
  };

  // Sparkline data for local loss across rounds
  const visibleRounds = roundsHistory.slice(0, currentRoundData.round);
  const sparklineWidth = 320;
  const sparklineHeight = 70;
  
  const clientLossHistory = visibleRounds.map((r) => {
    const rep = r.client_reports.find((c) => c.client_id === clientId);
    return rep ? rep.train_loss : 0.5;
  });

  const minLoss = Math.min(...clientLossHistory, 0.1);
  const maxLoss = Math.max(...clientLossHistory, 0.6);
  const lossRange = maxLoss - minLoss || 1;

  const lossPoints = clientLossHistory
    .map((val, idx) => {
      const x = (idx / (roundsHistory.length - 1 || 1)) * sparklineWidth;
      const y = sparklineHeight - ((val - minLoss) / lossRange) * (sparklineHeight - 15) - 8;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(' ');

  return (
    <div className="fixed inset-y-0 right-0 z-50 w-full max-w-md bg-[#050D18]/95 backdrop-blur-2xl border-l border-[#142842] shadow-2xl flex flex-col justify-between overflow-y-auto animate-in slide-in-from-right-4 duration-300">
      {/* Drawer Header */}
      <div className="sticky top-0 z-10 p-5 border-b border-[#14263D] bg-[#050D18]/95 backdrop-blur-xl flex items-start justify-between gap-3">
        <div className="flex items-center gap-3">
          <div
            className="w-10 h-10 rounded-xl flex items-center justify-center font-mono font-bold text-base shadow-lg"
            style={{
              backgroundColor: `${currentConfig.color}25`,
              borderColor: currentConfig.color,
              borderWidth: 1.5,
              color: currentConfig.color,
            }}
          >
            {clientId}
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h3 className="font-display font-bold text-white text-base">
                {clientSummary.region_name.split('(')[0].trim()}
              </h3>
            </div>
            <div className="text-xs font-mono text-slate-400 flex items-center gap-1.5 mt-0.5">
              <MapPin className="w-3.5 h-3.5 text-slate-500" />
              <span>{currentConfig.states}</span>
            </div>
          </div>
        </div>

        <button
          onClick={onClose}
          className="p-2 rounded-xl text-slate-400 hover:text-white hover:bg-[#14263D] transition-colors"
          aria-label="Close client panel"
        >
          <X className="w-5 h-5" />
        </button>
      </div>

      {/* Drawer Body Content */}
      <div className="p-5 space-y-5 flex-1">
        {/* Status Pill */}
        <div className="p-3 rounded-xl bg-[#071324] border border-[#142842] flex items-center justify-between">
          <div className="flex items-center gap-2">
            <span className="w-2.5 h-2.5 rounded-full bg-[#B8FF65] animate-pulse" />
            <span className="text-xs font-mono text-slate-300">
              Quorum Verified • Round #{currentRoundData.round}
            </span>
          </div>
          <span className="px-2 py-0.5 rounded text-[10px] font-mono font-bold bg-[#38BDF8]/15 text-[#38BDF8] border border-[#38BDF8]/30">
            {currentConfig.discoms} VIRTUAL DISCOMS
          </span>
        </div>

        {/* Local Round Telemetry */}
        <div className="space-y-2">
          <div className="flex items-center justify-between text-[11px] font-mono text-slate-400 uppercase tracking-wider">
            <span className="flex items-center gap-1.5">
              <Activity className="w-3.5 h-3.5 text-[#38BDF8]" />
              Local SGD Telemetry (Round #{currentRoundData.round})
            </span>
            <span className="text-[#B8FF65]">3 Local Epochs</span>
          </div>

          <div className="grid grid-cols-2 gap-2.5">
            <div className="p-3 rounded-xl bg-[#071324] border border-[#142842]">
              <div className="text-[10px] font-mono text-slate-400">LOCAL TRAIN LOSS</div>
              <div className="text-lg font-mono font-bold text-white mt-0.5">
                {currentReport.train_loss.toFixed(4)}
              </div>
              <div className="text-[10px] font-mono text-slate-500">Cross-entropy on local batch</div>
            </div>

            <div className="p-3 rounded-xl bg-[#071324] border border-[#142842]">
              <div className="text-[10px] font-mono text-slate-400">LOCAL VAL F1</div>
              <div className="text-lg font-mono font-bold text-[#B8FF65] mt-0.5">
                {currentReport.val_f1.toFixed(3)}
              </div>
              <div className="text-[10px] font-mono text-slate-500">
                ROC-AUC: {(currentReport.val_roc_auc * 100).toFixed(1)}%
              </div>
            </div>

            <div className="p-3 rounded-xl bg-[#071324] border border-[#142842]">
              <div className="text-[10px] font-mono text-slate-400">GRADIENT L2 NORM</div>
              <div className="text-lg font-mono font-bold text-[#38BDF8] mt-0.5">
                {currentReport.raw_l2_norm.toFixed(3)}
              </div>
              <div className="text-[10px] font-mono text-slate-500">Raw parameter delta</div>
            </div>

            <div className="p-3 rounded-xl bg-[#071324] border border-[#142842]">
              <div className="text-[10px] font-mono text-slate-400">DP BOUNDING (C=1.0)</div>
              <div className="text-sm font-mono font-bold text-emerald-400 mt-1 flex items-center gap-1">
                <Lock className="w-3 h-3 text-emerald-400" />
                CLIPPED (x{currentReport.clip_factor.toFixed(2)})
              </div>
              <div className="text-[10px] font-mono text-slate-500">Norm capped to C ≤ 1.0</div>
            </div>
          </div>
        </div>

        {/* Local Convergence Trajectory (Sparkline) */}
        <div className="p-4 rounded-xl bg-[#071324] border border-[#142842] space-y-2">
          <div className="flex items-center justify-between text-xs font-mono">
            <span className="text-slate-300 font-semibold flex items-center gap-1.5">
              <TrendingDown className="w-3.5 h-3.5 text-[#38BDF8]" />
              Local Train Loss Convergence
            </span>
            <span className="text-[10px] text-slate-500">R1 → R#{currentRoundData.round}</span>
          </div>

          <div className="bg-[#050D18] p-2 rounded-lg border border-[#122338]">
            <svg viewBox={`0 0 ${sparklineWidth} ${sparklineHeight}`} className="w-full h-16">
              <polyline
                fill="none"
                stroke={currentConfig.color}
                strokeWidth="2.5"
                strokeLinecap="round"
                strokeLinejoin="round"
                points={lossPoints}
              />
              {/* Highlight active point */}
              {(() => {
                const activeIdx = currentRoundData.round - 1;
                const activeVal = clientLossHistory[activeIdx];
                if (activeVal === undefined) return null;
                const x = (activeIdx / (roundsHistory.length - 1 || 1)) * sparklineWidth;
                const y =
                  sparklineHeight - ((activeVal - minLoss) / lossRange) * (sparklineHeight - 15) - 8;
                return (
                  <circle
                    cx={x}
                    cy={y}
                    r="4.5"
                    fill="#B8FF65"
                    stroke="#050B14"
                    strokeWidth="2"
                  />
                );
              })()}
            </svg>
            <div className="flex justify-between text-[10px] font-mono text-slate-500 mt-1">
              <span>R1: {clientLossHistory[0]?.toFixed(3)}</span>
              <span>Current: {currentReport.train_loss.toFixed(3)}</span>
            </div>
          </div>
        </div>

        {/* Sample Partitioning & FedAvg Contribution */}
        <div className="space-y-2">
          <div className="text-[11px] font-mono text-slate-400 uppercase tracking-wider flex items-center gap-1.5">
            <PieChart className="w-3.5 h-3.5 text-[#B8FF65]" />
            Dataset Partitioning & FedAvg Weight
          </div>

          <div className="p-3.5 rounded-xl bg-[#071324] border border-[#142842] space-y-3">
            <div className="flex items-center justify-between">
              <span className="text-xs font-mono text-slate-300">
                Central FedAvg Weight (n_k / N):
              </span>
              <span className="text-sm font-mono font-bold text-[#B8FF65]">
                {clientWeightPct}%
              </span>
            </div>

            {/* Visual Weight Bar */}
            <div className="h-2 rounded-full bg-[#050D18] overflow-hidden">
              <div
                className="h-full rounded-full transition-all duration-500"
                style={{
                  width: `${clientWeightPct}%`,
                  backgroundColor: currentConfig.color,
                }}
              />
            </div>

            <div className="grid grid-cols-3 gap-2 text-center text-xs font-mono pt-1">
              <div className="p-2 rounded-lg bg-[#050D18]">
                <div className="text-[10px] text-slate-500">TRAIN</div>
                <div className="font-bold text-white mt-0.5">{clientSummary.train_samples}</div>
              </div>
              <div className="p-2 rounded-lg bg-[#050D18]">
                <div className="text-[10px] text-slate-500">VAL</div>
                <div className="font-bold text-slate-300 mt-0.5">{clientSummary.val_samples}</div>
              </div>
              <div className="p-2 rounded-lg bg-[#050D18]">
                <div className="text-[10px] text-slate-500">TEST CONTRIB</div>
                <div className="font-bold text-[#38BDF8] mt-0.5">
                  {clientSummary.test_samples_contributed}
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* Regional Non-IID Profile Characteristics */}
        <div className="p-3.5 rounded-xl bg-[#071324] border border-[#142842] space-y-2">
          <div className="flex items-center gap-2">
            <Database className="w-4 h-4 text-[#38BDF8]" />
            <h4 className="font-display font-semibold text-white text-xs">
              Non-IID Empirical Profile
            </h4>
          </div>
          <div className="text-xs text-slate-300 font-sans leading-relaxed">
            <span className="font-mono text-[#38BDF8] font-semibold capitalize">
              {clientSummary.profile_type.replace('-', ' ')}:{' '}
            </span>
            Local distribution reflects regional industrial/residential balance with an empirical
            anomaly rate of{' '}
            <strong className="font-mono text-[#B8FF65]">
              {(clientSummary.train_anomaly_rate * 100).toFixed(1)}%
            </strong>
            . Model updates from this enclave prevent overfitting to any single climatic or tariff pattern.
          </div>
        </div>
      </div>

      {/* Drawer Footer */}
      <div className="p-4 border-t border-[#14263D] bg-[#050D18] flex items-center justify-between text-xs font-mono text-slate-400">
        <span className="flex items-center gap-1.5 text-[11px]">
          <Cpu className="w-3.5 h-3.5 text-[#38BDF8]" />
          Feature Dim: {clientSummary.feature_dim} load features
        </span>
        <button
          onClick={onClose}
          className="px-3 py-1.5 rounded-lg bg-[#142842] text-slate-200 hover:text-white transition-colors"
        >
          Close Drawer
        </button>
      </div>
    </div>
  );
};
