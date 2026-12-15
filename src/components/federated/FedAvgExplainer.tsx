/**
 * FedAvgExplainer.tsx — FedAvg Algorithm & Differential Privacy Deep Dive
 * 
 * Provides:
 * 1. Visual representation of client model updates flowing into the aggregator.
 * 2. Multi-color stacked weight distribution bar (n_k / N contribution per client).
 * 3. Step-by-step mathematical and intuitive explanation of FedAvg + DP.
 * 4. Academic privacy guarantee analysis (L2 clipping norm C=1.0, Gaussian noise σ=0.5).
 */

import React, { useState } from 'react';
import {
  Layers,
  Code2,
  BookOpen,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import type { RoundRecord, RegionalClientSummary } from '../../types/fl';

export interface FedAvgExplainerProps {
  currentRoundData: RoundRecord;
  regionalClients: Record<string, RegionalClientSummary>;
}

export const FedAvgExplainer: React.FC<FedAvgExplainerProps> = ({
  currentRoundData,
  regionalClients,
}) => {
  const [viewMode, setViewMode] = useState<'plain' | 'math'>('plain');

  const clientColors: Record<string, string> = {
    NR: '#EF4444',
    WR: '#38BDF8',
    SR: '#818CF8',
    ER: '#2DD4BF',
    NER: '#F59E0B',
  };

  const totalSamples = currentRoundData.client_reports.reduce(
    (acc, c) => acc + c.sample_count,
    0
  );

  return (
    <div className="p-5 rounded-2xl bg-[#071324] border border-[#142842] shadow-xl space-y-4">
      {/* Header with Mode Toggle */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-[#14263D]">
        <div className="flex items-center gap-2.5">
          <div className="w-8 h-8 rounded-xl bg-[#38BDF8]/15 border border-[#38BDF8]/30 flex items-center justify-center">
            <Layers className="w-4 h-4 text-[#38BDF8]" />
          </div>
          <div>
            <h3 className="font-display font-semibold text-white text-base">
              FedAvg Parameter Aggregation Engine
            </h3>
            <p className="text-xs text-slate-400 font-sans mt-0.5">
              Sample-weighted averaging with L2-bounded differential privacy guarantees.
            </p>
          </div>
        </div>

        {/* View Toggle */}
        <div className="flex items-center p-1 rounded-xl bg-[#050D18] border border-[#122338]">
          <button
            onClick={() => setViewMode('plain')}
            className={`flex items-center gap-1.5 px-3 py-1 rounded-lg text-xs font-mono transition-all ${
              viewMode === 'plain'
                ? 'bg-[#38BDF8] text-slate-950 font-bold shadow'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            <BookOpen className="w-3.5 h-3.5" />
            <span>Plain English</span>
          </button>
          <button
            onClick={() => setViewMode('math')}
            className={`flex items-center gap-1.5 px-3 py-1 rounded-lg text-xs font-mono transition-all ${
              viewMode === 'math'
                ? 'bg-[#B8FF65] text-slate-950 font-bold shadow'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            <Code2 className="w-3.5 h-3.5" />
            <span>Mathematical Rigor</span>
          </button>
        </div>
      </div>

      {/* 1. Client Weight Breakdown Bar */}
      <div className="space-y-2">
        <div className="flex items-center justify-between text-xs font-mono text-slate-400">
          <span className="flex items-center gap-1.5">
            <Sparkles className="w-3.5 h-3.5 text-[#B8FF65]" />
            <span>
              Regional Weight Partition in Round #{currentRoundData.round} (
              <span className="font-serif italic">
                n<sub className="text-[0.75em]">k</sub> / N
              </span>
              )
            </span>
          </span>
          <span className="text-white font-bold">{totalSamples.toLocaleString()} Total Samples</span>
        </div>

        {/* Stacked Multi-Color Progress Bar */}
        <div className="h-4 rounded-xl bg-[#050D18] border border-[#122338] overflow-hidden flex">
          {currentRoundData.client_reports.map((report) => {
            const pct = (report.sample_count / totalSamples) * 100;
            const color = clientColors[report.client_id] || '#38BDF8';

            return (
              <div
                key={report.client_id}
                className="h-full relative group transition-all duration-500 cursor-pointer"
                style={{ width: `${pct}%`, backgroundColor: color }}
                title={`${report.client_id}: ${pct.toFixed(1)}% (${report.sample_count} samples)`}
              />
            );
          })}
        </div>

        {/* Legend with percentages */}
        <div className="grid grid-cols-2 sm:grid-cols-5 gap-2 pt-1">
          {currentRoundData.client_reports.map((report) => {
            const pct = ((report.sample_count / totalSamples) * 100).toFixed(1);
            const color = clientColors[report.client_id] || '#38BDF8';
            const name = regionalClients[report.client_id]?.region_name.split('(')[0].trim() || report.client_id;

            return (
              <div
                key={report.client_id}
                className="p-2 rounded-lg bg-[#050D18] border border-[#122338] text-[11px] font-mono"
              >
                <div className="flex items-center gap-1.5 mb-1">
                  <span
                    className="w-2 h-2 rounded-full shrink-0"
                    style={{ backgroundColor: color }}
                  />
                  <span className="text-white font-bold truncate">{report.client_id}</span>
                </div>
                <div className="text-slate-400 text-[10px] truncate">{name}</div>
                <div className="text-[#38BDF8] font-bold mt-0.5">
                  {pct}% <span className="text-slate-500 text-[9px]">({report.sample_count})</span>
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* 2. Step-by-Step Explanation Cards */}
      {viewMode === 'plain' ? (
        <div className="grid grid-cols-1 md:grid-cols-4 gap-3 text-xs">
          <div className="p-3.5 rounded-xl bg-[#050D18] border border-[#14263D] space-y-1.5">
            <div className="text-[#38BDF8] font-mono font-bold flex items-center gap-1">
              <span>Step 1: Local SGD</span>
            </div>
            <p className="text-slate-300 font-sans leading-relaxed text-[11px]">
              Each regional enclave trains on its own DISCOM smart meter data for 3 epochs.
              Raw consumer consumption profiles never leave local hardware.
            </p>
          </div>

          <div className="p-3.5 rounded-xl bg-[#050D18] border border-[#14263D] space-y-1.5">
            <div className="text-[#B8FF65] font-mono font-bold flex items-center gap-1">
              <span>Step 2: DP Clipping</span>
            </div>
            <p className="text-slate-300 font-sans leading-relaxed text-[11px]">
              Parameter updates are capped to maximum L2-norm C ≤ 1.0. This ensures no
              individual extreme consumer profile can excessively steer global weights.
            </p>
          </div>

          <div className="p-3.5 rounded-xl bg-[#050D18] border border-[#14263D] space-y-1.5">
            <div className="text-[#38BDF8] font-mono font-bold flex items-center gap-1">
              <span>Step 3: Central FedAvg</span>
            </div>
            <p className="text-slate-300 font-sans leading-relaxed text-[11px]">
              The central coordinator calculates a sample-weighted average across all 5 enclaves,
              then adds calibrated Gaussian noise (σ = 0.5) for provable differential privacy.
            </p>
          </div>

          <div className="p-3.5 rounded-xl bg-[#050D18] border border-[#14263D] space-y-1.5">
            <div className="text-[#B8FF65] font-mono font-bold flex items-center gap-1">
              <span>Step 4: Model Broadcast</span>
            </div>
            <p className="text-slate-300 font-sans leading-relaxed text-[11px]">
              The new global model is transmitted back to all regions, giving each DISCOM the benefit
              of national anomaly intelligence without exposing any private data.
            </p>
          </div>
        </div>
      ) : (
        /* Mathematical Formulation View */
        <div className="p-4 rounded-xl bg-[#050D18] border border-[#14263D] space-y-3 font-mono text-xs">
          <div className="text-slate-300 space-y-1">
            <div className="text-slate-400 text-[10px] uppercase tracking-wider">
              Sample-Weighted Federated Averaging (McMahan et al., 2017) + Renyi DP
            </div>
            <div
              className="p-4 rounded-lg bg-[#030912] border border-[#162D4A] text-[#B8FF65] overflow-x-auto flex items-center"
              role="img"
              aria-label="w_{t+1} = w_t + sum from k=1 to K of (n_k / N) times Clip_C(Delta_k) + N(0, sigma squared C squared I)"
            >
              <span className="inline-flex items-center gap-2 whitespace-nowrap font-serif text-base sm:text-lg tracking-wide">
                <span>
                  <var className="italic">w</var>
                  <sub className="text-[0.7em] ml-0.5">
                    <var className="italic">t</var>+1
                  </sub>
                </span>
                <span>=</span>
                <span>
                  <var className="italic">w</var>
                  <sub className="text-[0.7em] ml-0.5 italic">t</sub>
                </span>
                <span>+</span>
                <span className="inline-flex flex-col items-center leading-none mx-0.5">
                  <span className="text-[0.65em] italic mb-0.5">K</span>
                  <span className="text-2xl leading-none font-normal">∑</span>
                  <span className="text-[0.65em] mt-0.5">
                    <var className="italic">k</var>=1
                  </span>
                </span>
                <span className="inline-flex flex-col items-center leading-tight mx-0.5 text-[0.85em]">
                  <span className="px-1 border-b border-[#B8FF65]/70">
                    <var className="italic">n</var>
                    <sub className="text-[0.72em] italic">k</sub>
                  </span>
                  <span className="px-1">
                    <var className="italic">N</var>
                  </span>
                </span>
                <span>·</span>
                <span>
                  <span>Clip</span>
                  <sub className="text-[0.7em] italic ml-0.5">C</sub>
                  <span>(Δ</span>
                  <sub className="text-[0.7em] italic">k</sub>
                  <span>)</span>
                </span>
                <span>+</span>
                <span>
                  <span className="italic">𝒩</span>
                  <span>(0, σ</span>
                  <sup className="text-[0.7em]">2</sup>
                  <span className="ml-1">
                    <var className="italic">C</var>
                    <sup className="text-[0.7em]">2</sup>
                  </span>
                  <var className="italic ml-1">I</var>
                  <span>)</span>
                </span>
              </span>
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-[11px] pt-1">
            <div className="p-2.5 rounded-lg bg-[#071324] border border-[#122338]">
              <span className="text-[#38BDF8] font-bold">1. Gradient Clipping:</span>
              <p className="text-slate-400 mt-1">
                Δ̄_k = Δ_k / max(1, ||Δ_k||₂ / C) where C = 1.0. Bounds local sensitivity Δf ≤ C against outlier meters.
              </p>
            </div>

            <div className="p-2.5 rounded-lg bg-[#071324] border border-[#122338]">
              <span className="text-[#B8FF65] font-bold">2. Sample Weights:</span>
              <p className="text-slate-400 mt-1">
                p_k = n_k / N, Σ p_k = 1.0. Regions with more meters (e.g. Western Region, 608) contribute proportionally higher deltas.
              </p>
            </div>

            <div className="p-2.5 rounded-lg bg-[#071324] border border-[#122338]">
              <span className="text-emerald-400 font-bold">3. Gaussian Mechanism:</span>
              <p className="text-slate-400 mt-1">
                Calibrated noise multiplier σ = 0.5 yields Renyi DP (ε ≤ 10.0, δ = 1e-5) across T=20 rounds.
              </p>
            </div>
          </div>
        </div>
      )}

      {/* Due Process & Academic Research Disclaimer */}
      <div className="p-3.5 rounded-xl bg-[#050D18] border border-[#142842] flex items-center justify-between text-xs font-mono text-slate-400">
        <div className="flex items-center gap-2">
          <ShieldCheck className="w-4 h-4 text-[#B8FF65]" />
          <span>
            Strict Privacy Guarantees: Model parameter vectors only. Zero consumer readings exposed.
          </span>
        </div>
        <span className="text-[10px] text-slate-500">EXP-URJA-FL-2026-R20</span>
      </div>
    </div>
  );
};
