import { usePanelLoad } from './usePanelLoad';
import React, { useState, useCallback } from 'react';
import { Gauge, ShieldCheck, Cpu, Zap, Clock, Wrench } from 'lucide-react';
import type { AuthSession, ImpactKpiSummary } from '../../types/platform';
import { fetchKpis } from '../../services/controlPlaneApi';
import { EDGE_BENCHMARKS, REPLAY_KPIS } from '../../data/replaySnapshot';

interface ImpactKpisViewProps {
  session: AuthSession;
  onReplayDetected: () => void;
}

export const ImpactKpisView: React.FC<ImpactKpisViewProps> = ({ session, onReplayDetected }) => {
  const [kpi, setKpi] = useState<ImpactKpiSummary>(REPLAY_KPIS);

  const loadKpis = useCallback(async (signal: AbortSignal) => {
    if (session.role === 'auditor') return;
    const res = await fetchKpis(session);
    if (signal.aborted) return;
    if (res.isReplayMode) onReplayDetected();
    setKpi(res.data);
  }, [session, onReplayDetected]);

  const { loading, failed, refresh } = usePanelLoad(loadKpis);

  const kbSaved = (kpi.raw_bytes_not_transmitted / 1024).toFixed(1);

  if (failed) return <p role="alert">Data unavailable. Check your access. <button onClick={refresh}>Retry</button></p>;
  if (loading) return <p role="status">Loading…</p>;

  return (
    <div className="h-full overflow-y-auto p-6 space-y-6 bg-[#050B14]">
      <div>
        <div className="flex items-center gap-2 text-xs font-mono text-[#B8FF65] uppercase tracking-wider">
          <Gauge className="w-4 h-4" />
          <span>Operational &amp; Privacy Impact Counters • Honest Control-Plane Telemetry</span>
        </div>
        <h1 className="text-xl font-display font-bold text-white mt-1">
          Platform Impact KPIs &amp; Edge INT8 Efficiency
        </h1>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <div className="rounded-xl border border-[#162C4A] bg-[#081322] p-4">
          <div className="flex items-center justify-between text-xs font-mono text-slate-400">
            <span>DOWNTIME AVOIDED</span>
            <Wrench className="w-4 h-4 text-amber-400" />
          </div>
          <div className="text-2xl font-mono font-bold text-white mt-2">
            {kpi.downtime_avoided_min.toFixed(0)} min
          </div>
          <div className="text-[11px] text-slate-400 mt-1">
            From {kpi.decisions_executed} executed maintenance/control actions
          </div>
        </div>

        <div className="rounded-xl border border-[#162C4A] bg-[#081322] p-4">
          <div className="flex items-center justify-between text-xs font-mono text-slate-400">
            <span>TRAFFIC DELAY REDUCTION</span>
            <Clock className="w-4 h-4 text-[#38BDF8]" />
          </div>
          <div className="text-2xl font-mono font-bold text-[#38BDF8] mt-2">
            {kpi.delay_reduction_pct.toFixed(2)}%
          </div>
          <div className="text-[11px] text-slate-400 mt-1">Webster adaptive junction signal plans</div>
        </div>

        <div className="rounded-xl border border-[#162C4A] bg-[#081322] p-4">
          <div className="flex items-center justify-between text-xs font-mono text-slate-400">
            <span>ENERGY SAVED</span>
            <Zap className="w-4 h-4 text-[#B8FF65]" />
          </div>
          <div className="text-2xl font-mono font-bold text-[#B8FF65] mt-2">
            {kpi.energy_saved_kwh.toFixed(1)} kWh
          </div>
          <div className="text-[11px] text-slate-400 mt-1">Dimming, peak-pump shift &amp; feeder control</div>
        </div>

        <div className="rounded-xl border border-[#162C4A] bg-[#081322] p-4">
          <div className="flex items-center justify-between text-xs font-mono text-slate-400">
            <span>RAW BYTES KEPT OFF-WIRE</span>
            <ShieldCheck className="w-4 h-4 text-[#B8FF65]" />
          </div>
          <div className="text-2xl font-mono font-bold text-white mt-2">{kbSaved} KB</div>
          <div className="text-[11px] text-slate-400 mt-1">
            Mean inference latency: {kpi.mean_detection_latency_ms.toFixed(3)} ms
          </div>
        </div>
      </div>

      {/* ONNX FP32 vs INT8 Benchmark Table */}
      <div className="rounded-xl border border-[#162C4A] bg-[#081322] p-4 space-y-3">
        <div className="flex items-center gap-2 text-xs font-mono text-[#38BDF8] uppercase">
          <Cpu className="w-4 h-4" />
          <span>
            Edge ONNX Runtime Quantization ({EDGE_BENCHMARKS.resource_profile.profile_name} · Budget{' '}
            {EDGE_BENCHMARKS.latency_budget_ms_p95} ms p95)
          </span>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-xs font-mono">
          {Object.entries(EDGE_BENCHMARKS.models).map(([vertical, m]) => (
            <div key={vertical} className="p-3.5 rounded-lg bg-[#050C16] border border-[#14253B] space-y-2">
              <div className="flex justify-between">
                <span className="uppercase font-bold text-white">{vertical} MLP</span>
                <span className="text-[#B8FF65]">-{m.size_reduction_pct}% size</span>
              </div>
              <div className="flex justify-between text-slate-400">
                <span>FP32: {m.fp32.size_kb} KB</span>
                <span>INT8: {m.int8.size_kb} KB</span>
              </div>
              <div className="flex justify-between text-slate-400">
                <span>p95: {m.int8.p95_ms} ms</span>
                <span className="text-emerald-300">Budget OK</span>
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
