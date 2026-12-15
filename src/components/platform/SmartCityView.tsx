import React, { useState, useMemo } from 'react';
import { geoMercator } from 'd3-geo';
import { TrafficCone, Lightbulb, Droplets, CheckCircle2 } from 'lucide-react';
import type { AuthSession, CivicJunctionSnapshot } from '../../types/platform';
import { AMRAVATI_JUNCTIONS, MULTI_VERTICAL_RESULTS } from '../../data/replaySnapshot';

interface SmartCityViewProps {
  session: AuthSession;
}

export const SmartCityView: React.FC<SmartCityViewProps> = ({ session }) => {
  const [junctions, setJunctions] = useState<CivicJunctionSnapshot[]>(AMRAVATI_JUNCTIONS);
  const [selectedId, setSelectedId] = useState<string>(AMRAVATI_JUNCTIONS[0].device_id);
  const [dimmedCorridor, setDimmedCorridor] = useState<boolean>(true);
  const [pumpOffPeakActive, setPumpOffPeakActive] = useState<boolean>(true);

  const selected = useMemo(
    () => junctions.find((j) => j.device_id === selectedId) ?? junctions[0],
    [junctions, selectedId],
  );

  // Offline-tile-free d3-geo vector projection of Amravati's 8 junctions
  const projected = useMemo(() => {
    const fc = {
      type: 'FeatureCollection' as const,
      features: junctions.map((j) => ({
        type: 'Feature' as const,
        properties: { id: j.device_id },
        geometry: { type: 'Point' as const, coordinates: [j.lon, j.lat] },
      })),
    };
    const projection = geoMercator().fitExtent(
      [
        [45, 35],
        [475, 285],
      ],
      fc,
    );
    return junctions.map((j) => {
      const coords = projection([j.lon, j.lat]) ?? [260, 160];
      return { ...j, x: coords[0], y: coords[1] };
    });
  }, [junctions]);

  const applySignalOptimization = (deviceId: string) => {
    if (session.role === 'auditor') return;
    setJunctions((prev) =>
      prev.map((j) =>
        j.device_id === deviceId
          ? {
              ...j,
              current_ns_split_pct: j.recommended_ns_split_pct,
              queue_length: Number((j.queue_length * 0.62).toFixed(1)),
              avg_speed_kmph: Number(Math.min(44, j.avg_speed_kmph * 1.32).toFixed(1)),
              status: 'optimal',
            }
          : j,
      ),
    );
  };

  const civicRes = MULTI_VERTICAL_RESULTS.civic;
  const delayPct = civicRes.adaptive_signal_optimization.delay_reduction_pct.mean;

  return (
    <div className="h-full overflow-y-auto p-6 space-y-6 bg-[#050B14]">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 text-xs font-mono text-[#B8FF65] uppercase tracking-wider">
            <TrafficCone className="w-4 h-4" />
            <span>Amravati Smart Civic Automation • Offline Vector Corridor Map (Simulated)</span>
          </div>
          <h1 className="text-xl font-display font-bold text-white mt-1">
            Traffic Signal Optimization, Streetlights &amp; Water Scheduling
          </h1>
        </div>
        <div className="px-3 py-1.5 rounded-lg bg-[#081322] border border-[#162C4A] text-xs font-mono text-slate-300">
          Webster Delay Reduction: <span className="text-[#B8FF65] font-bold">-{delayPct.toFixed(2)}%</span>{' '}
          ({civicRes.adaptive_signal_optimization.fixed_avg_delay_s.mean.toFixed(1)}s -&gt;{' '}
          {civicRes.adaptive_signal_optimization.adaptive_avg_delay_s.mean.toFixed(1)}s)
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        {/* Offline d3-geo Amravati Map */}
        <div className="lg:col-span-7 rounded-xl border border-[#162C4A] bg-[#081322] p-4">
          <div className="text-xs font-mono text-slate-400 uppercase mb-2">
            Amravati 8-Junction Topology (d3-geo Mercator • No External Map Tiles)
          </div>
          <svg viewBox="0 0 520 320" className="w-full h-72 rounded-lg bg-[#040912] border border-[#112238]">
            {/* Corridor lines between key hubs */}
            {projected.slice(0, -1).map((pt, idx) => {
              const nxt = projected[idx + 1];
              return (
                <line
                  key={pt.device_id}
                  x1={pt.x}
                  y1={pt.y}
                  x2={nxt.x}
                  y2={nxt.y}
                  stroke="#1E3A5F"
                  strokeWidth="1.5"
                  strokeDasharray="4 4"
                />
              );
            })}
            {projected.map((j) => {
              const isSel = j.device_id === selected.device_id;
              const fill = j.status === 'congested' ? '#F59E0B' : j.status === 'incident' ? '#EF4444' : '#B8FF65';
              return (
                <g
                  key={j.device_id}
                  onClick={() => setSelectedId(j.device_id)}
                  className="cursor-pointer"
                >
                  {isSel && (
                    <circle cx={j.x} cy={j.y} r={14} fill="none" stroke="#38BDF8" strokeWidth="1.5" />
                  )}
                  <circle cx={j.x} cy={j.y} r={7} fill={fill} stroke="#050B14" strokeWidth="1.5" />
                  <text
                    x={j.x + 10}
                    y={j.y + 4}
                    fill={isSel ? '#FFFFFF' : '#94A3B8'}
                    fontSize="10"
                    fontFamily="JetBrains Mono, monospace"
                  >
                    {j.name}
                  </text>
                </g>
              );
            })}
          </svg>
        </div>

        {/* Selected Junction Inspector */}
        <div className="lg:col-span-5 rounded-xl border border-[#162C4A] bg-[#081322] p-4 flex flex-col justify-between space-y-4">
          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <div>
                <div className="text-base font-display font-bold text-white">{selected.name}</div>
                <div className="text-xs font-mono text-slate-400">
                  {selected.device_id} · {selected.lat.toFixed(4)}°N, {selected.lon.toFixed(4)}°E
                </div>
              </div>
              <span
                className={`px-2 py-0.5 rounded-full text-[10px] font-mono uppercase ${
                  selected.status === 'congested'
                    ? 'bg-amber-500/15 text-amber-300 border border-amber-500/40'
                    : 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/40'
                }`}
              >
                {selected.status}
              </span>
            </div>

            <div className="grid grid-cols-3 gap-2 text-xs font-mono">
              <div className="p-2.5 rounded-lg bg-[#050C16] border border-[#12243A]">
                <div className="text-[10px] text-slate-400">QUEUE</div>
                <div className="text-sm font-bold text-white mt-0.5">{selected.queue_length} veh</div>
              </div>
              <div className="p-2.5 rounded-lg bg-[#050C16] border border-[#12243A]">
                <div className="text-[10px] text-slate-400">FLOW</div>
                <div className="text-sm font-bold text-white mt-0.5">{selected.vehicles_per_lane}/ln</div>
              </div>
              <div className="p-2.5 rounded-lg bg-[#050C16] border border-[#12243A]">
                <div className="text-[10px] text-slate-400">AVG SPEED</div>
                <div className="text-sm font-bold text-white mt-0.5">{selected.avg_speed_kmph} km/h</div>
              </div>
            </div>

            <div className="p-3 rounded-lg bg-[#050C16] border border-[#14253B] space-y-2 text-xs font-mono">
              <div className="flex justify-between">
                <span className="text-slate-400">Current NS Green Split</span>
                <span className="text-white">{selected.current_ns_split_pct}%</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-400">Webster Recommended NS Split</span>
                <span className="text-[#B8FF65] font-bold">{selected.recommended_ns_split_pct}%</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-400">Delay Reduction</span>
                <span className="text-[#38BDF8]">
                  {selected.fixed_delay_s}s -&gt; {selected.adaptive_delay_s}s
                </span>
              </div>
            </div>
          </div>

          <button
            type="button"
            disabled={selected.current_ns_split_pct === selected.recommended_ns_split_pct}
            onClick={() => applySignalOptimization(selected.device_id)}
            className="w-full inline-flex items-center justify-center gap-2 px-4 py-2 rounded-lg bg-[#38BDF8] hover:bg-[#60CCF9] disabled:bg-[#102136] disabled:text-slate-500 text-[#04101E] text-xs font-mono font-bold transition-colors"
          >
            <CheckCircle2 className="w-3.5 h-3.5" />
            <span>
              {selected.current_ns_split_pct === selected.recommended_ns_split_pct
                ? 'Adaptive Webster Timing Active'
                : 'Apply Recommended Signal Split'}
            </span>
          </button>
        </div>
      </div>

      {/* Streetlight & Water Resource Optimization Panels */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="rounded-xl border border-[#162C4A] bg-[#081322] p-4 space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-xs font-mono text-[#38BDF8] uppercase">
              <Lightbulb className="w-4 h-4" />
              <span>Streetlight Corridor Dimming (Low-Occupancy)</span>
            </div>
            <button
              type="button"
              onClick={() => setDimmedCorridor((v) => !v)}
              className={`px-2.5 py-1 rounded text-[10px] font-mono border ${
                dimmedCorridor
                  ? 'bg-emerald-500/15 border-emerald-500/40 text-emerald-300'
                  : 'bg-[#050C16] border-[#1E3A5F] text-slate-400'
              }`}
            >
              {dimmedCorridor ? 'AUTO-DIM ACTIVE (35%)' : 'FULL 100% OUTPUT'}
            </button>
          </div>
          <div className="grid grid-cols-3 gap-2 text-xs font-mono">
            <div className="p-2.5 rounded-lg bg-[#050C16] border border-[#12243A]">
              <div className="text-[10px] text-slate-400">BASELINE</div>
              <div className="text-sm font-bold text-white">407.0 kWh</div>
            </div>
            <div className="p-2.5 rounded-lg bg-[#050C16] border border-[#12243A]">
              <div className="text-[10px] text-slate-400">OPTIMIZED</div>
              <div className="text-sm font-bold text-[#B8FF65]">
                {dimmedCorridor ? '305.2 kWh' : '407.0 kWh'}
              </div>
            </div>
            <div className="p-2.5 rounded-lg bg-[#050C16] border border-[#12243A]">
              <div className="text-[10px] text-slate-400">SAVED</div>
              <div className="text-sm font-bold text-[#38BDF8]">{dimmedCorridor ? '25.0%' : '0.0%'}</div>
            </div>
          </div>
        </div>

        <div className="rounded-xl border border-[#162C4A] bg-[#081322] p-4 space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-xs font-mono text-[#B8FF65] uppercase">
              <Droplets className="w-4 h-4" />
              <span>Municipal Water Pump Off-Peak Scheduler</span>
            </div>
            <button
              type="button"
              onClick={() => setPumpOffPeakActive((v) => !v)}
              className={`px-2.5 py-1 rounded text-[10px] font-mono border ${
                pumpOffPeakActive
                  ? 'bg-emerald-500/15 border-emerald-500/40 text-emerald-300'
                  : 'bg-[#050C16] border-[#1E3A5F] text-slate-400'
              }`}
            >
              {pumpOffPeakActive ? 'OFF-PEAK SCHEDULED' : 'PEAK TARIFF PUMPING'}
            </button>
          </div>
          <div className="grid grid-cols-3 gap-2 text-xs font-mono">
            <div className="p-2.5 rounded-lg bg-[#050C16] border border-[#12243A]">
              <div className="text-[10px] text-slate-400">PEAK BASELINE</div>
              <div className="text-sm font-bold text-white">171.9 kWh</div>
            </div>
            <div className="p-2.5 rounded-lg bg-[#050C16] border border-[#12243A]">
              <div className="text-[10px] text-slate-400">PEAK SHIFTED</div>
              <div className="text-sm font-bold text-[#B8FF65]">{pumpOffPeakActive ? '0.0 kWh' : '171.9 kWh'}</div>
            </div>
            <div className="p-2.5 rounded-lg bg-[#050C16] border border-[#12243A]">
              <div className="text-[10px] text-slate-400">TARIFF SAVED</div>
              <div className="text-sm font-bold text-[#38BDF8]">{pumpOffPeakActive ? '6.06%' : '0.0%'}</div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
