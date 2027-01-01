/**
 * FLTrainingControls.tsx — UrjaSetu Federated Learning Training Controls
 * 
 * Provides playback controls (Play, Pause, Step Forward, Step Backward, Reset),
 * playback speed adjustment, round scrubbing slider, and an interactive 4-phase
 * FL training lifecycle indicator (Local SGD -> DP Upload -> FedAvg -> Broadcast).
 */

import React from 'react';
import {
  Play,
  Pause,
  RotateCcw,
  ChevronLeft,
  ChevronRight,
  Cpu,
  UploadCloud,
  Layers,
  Radio,
  Sliders,
} from 'lucide-react';

export type FLTrainingPhase = 'local_training' | 'upload_clipping' | 'aggregation' | 'broadcast';

export interface FLTrainingControlsProps {
  currentRound: number;
  totalRounds: number;
  isPlaying: boolean;
  playSpeed: number;
  currentPhase: FLTrainingPhase;
  onPlayPause: () => void;
  onStepForward: () => void;
  onStepBackward: () => void;
  onReset: () => void;
  onChangeSpeed: (speed: number) => void;
  onSelectRound: (round: number) => void;
  onSelectPhase: (phase: FLTrainingPhase) => void;
}

export const FLTrainingControls: React.FC<FLTrainingControlsProps> = ({
  currentRound,
  totalRounds,
  isPlaying,
  playSpeed,
  currentPhase,
  onPlayPause,
  onStepForward,
  onStepBackward,
  onReset,
  onChangeSpeed,
  onSelectRound,
  onSelectPhase,
}) => {
  const phases: Array<{
    id: FLTrainingPhase;
    label: string;
    sublabel: string;
    icon: React.ComponentType<{ className?: string }>;
  }> = [
    {
      id: 'local_training',
      label: '1. Local SGD',
      sublabel: '3 Epochs / Enclave',
      icon: Cpu,
    },
    {
      id: 'upload_clipping',
      label: '2. DP Upload',
      sublabel: 'L2 Norm C ≤ 1.0',
      icon: UploadCloud,
    },
    {
      id: 'aggregation',
      label: '3. FedAvg Aggregation',
      sublabel: 'Weighted + σ=0.5 Noise',
      icon: Layers,
    },
    {
      id: 'broadcast',
      label: '4. Model Broadcast',
      sublabel: 'Sync Global Weights',
      icon: Radio,
    },
  ];

  const speedOptions = [0.5, 1, 2, 4];

  return (
    <div className="p-4 sm:p-5 rounded-2xl bg-[#071324] border border-[#142842] shadow-xl space-y-4">
      {/* Top Bar: Playback Controls + Round Indicator */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 pb-3 border-b border-[#14263D]">
        <div className="flex items-center gap-3">
          {/* Main Play/Pause Button */}
          <button
            onClick={onPlayPause}
            className={`flex items-center gap-2 px-4 py-2 rounded-xl font-semibold text-xs transition-all shadow-lg ${
              isPlaying
                ? 'bg-amber-500 hover:bg-amber-400 text-slate-950 shadow-amber-500/20'
                : 'bg-gradient-to-r from-[#38BDF8] to-[#0EA5E9] hover:from-[#60A5FA] hover:to-[#38BDF8] text-slate-950 font-bold shadow-cyan-500/25'
            }`}
          >
            {isPlaying ? (
              <>
                <Pause className="w-4 h-4 fill-current" />
                <span>Pause Training</span>
              </>
            ) : (
              <>
                <Play className="w-4 h-4 fill-current" />
                <span>{currentRound >= totalRounds && currentPhase === 'broadcast' ? 'Replay Training' : 'Run Simulation'}</span>
              </>
            )}
          </button>

          {/* Step Backward */}
          <button
            onClick={onStepBackward}
            disabled={currentRound <= 1}
            title="Step to previous round"
            className="p-2 rounded-xl bg-[#0A1A2E] border border-[#162D4A] text-slate-300 hover:text-white hover:bg-[#0E2436] disabled:opacity-40 disabled:cursor-not-allowed transition-all"
          >
            <ChevronLeft className="w-4 h-4" />
          </button>

          {/* Step Forward */}
          <button
            onClick={onStepForward}
            disabled={currentRound >= totalRounds}
            title="Step to next round"
            className="p-2 rounded-xl bg-[#0A1A2E] border border-[#162D4A] text-slate-300 hover:text-white hover:bg-[#0E2436] disabled:opacity-40 disabled:cursor-not-allowed transition-all"
          >
            <ChevronRight className="w-4 h-4" />
          </button>

          {/* Reset */}
          <button
            onClick={onReset}
            title="Reset to Round 1"
            className="p-2 rounded-xl bg-[#0A1A2E] border border-[#162D4A] text-slate-400 hover:text-white hover:bg-[#0E2436] transition-all"
          >
            <RotateCcw className="w-4 h-4" />
          </button>

          {/* Speed Selector */}
          <div className="flex items-center gap-1 p-1 rounded-xl bg-[#050D18] border border-[#122338]">
            {speedOptions.map((speed) => (
              <button
                key={speed}
                onClick={() => onChangeSpeed(speed)}
                className={`px-2 py-0.5 rounded-lg text-[10px] font-mono transition-all ${
                  playSpeed === speed
                    ? 'bg-[#38BDF8] text-slate-950 font-bold shadow'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                {speed}x
              </button>
            ))}
          </div>
        </div>

        {/* Current Round Badge & Status */}
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-[#B8FF65] animate-pulse" />
            <span className="text-xs font-mono text-slate-400">STATUS:</span>
            <span className="text-xs font-mono font-bold text-[#B8FF65]">
              {isPlaying
                ? `ACTIVE ROUND #${currentRound}`
                : currentRound >= totalRounds && currentPhase === 'broadcast'
                ? 'CONVERGED (20/20)'
                : 'PAUSED / INSPECTING'}
            </span>
          </div>

          <div className="px-3 py-1.5 rounded-xl bg-[#050D18] border border-[#162D4A] flex items-center gap-2">
            <span className="text-[10px] font-mono text-slate-400">ROUND</span>
            <span className="text-sm font-mono font-bold text-[#38BDF8]">
              #{currentRound}
            </span>
            <span className="text-[10px] font-mono text-slate-500">/ {totalRounds}</span>
          </div>
        </div>
      </div>

      {/* Slider Scrubbing Track */}
      <div className="space-y-1.5">
        <div className="flex items-center justify-between text-[11px] font-mono text-slate-400">
          <span className="flex items-center gap-1.5">
            <Sliders className="w-3.5 h-3.5 text-[#38BDF8]" />
            Scrub Training History
          </span>
          <span className="text-[#38BDF8] font-bold">
            {Math.round((currentRound / totalRounds) * 100)}% Complete
          </span>
        </div>

        <div className="relative flex items-center">
          <input
            type="range"
            aria-label="Training round"
            min={1}
            max={totalRounds}
            value={currentRound}
            onChange={(e) => onSelectRound(Number(e.target.value))}
            className="w-full h-2 rounded-lg bg-[#0A1A2E] appearance-none cursor-pointer accent-[#38BDF8] focus:outline-none focus:ring-1 focus:ring-[#38BDF8]"
          />
        </div>

        {/* Quick Jump Buttons for Key Milestones */}
        <div className="flex items-center justify-between pt-1">
          {[1, 5, 10, 15, 20].map((r) => (
            <button
              key={r}
              onClick={() => onSelectRound(r)}
              className={`px-2 py-0.5 rounded text-[10px] font-mono transition-all ${
                r === currentRound
                  ? 'bg-[#38BDF8] text-slate-950 font-bold'
                  : 'text-slate-500 hover:text-slate-300 hover:bg-[#0A1A2E]'
              }`}
            >
              R#{r}
            </button>
          ))}
        </div>
      </div>

      {/* 4-Phase Lifecycle Indicator */}
      <div className="pt-2">
        <div className="text-[10px] font-mono uppercase tracking-wider text-slate-400 mb-2">
          Synchronous Round Lifecycle
        </div>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
          {phases.map((p) => {
            const Icon = p.icon;
            const isActive = currentPhase === p.id;

            return (
              <button
                key={p.id}
                onClick={() => onSelectPhase(p.id)}
                className={`p-2.5 rounded-xl text-left border transition-all flex items-center gap-2.5 ${
                  isActive
                    ? 'bg-[#38BDF8]/15 border-[#38BDF8] text-white shadow-lg shadow-[#38BDF8]/10'
                    : 'bg-[#050D18] border-[#122338] text-slate-400 hover:border-[#1E3A5F] hover:text-slate-200'
                }`}
              >
                <div
                  className={`w-7 h-7 rounded-lg flex items-center justify-center shrink-0 ${
                    isActive ? 'bg-[#38BDF8] text-slate-950' : 'bg-[#0A1A2E] text-slate-400'
                  }`}
                >
                  <Icon className="w-4 h-4" />
                </div>
                <div className="min-w-0">
                  <div
                    className={`text-xs font-semibold truncate ${
                      isActive ? 'text-[#38BDF8]' : 'text-slate-300'
                    }`}
                  >
                    {p.label}
                  </div>
                  <div className="text-[10px] font-mono text-slate-500 truncate">{p.sublabel}</div>
                </div>
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
};
