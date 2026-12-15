import React, { useState, useEffect, useMemo } from 'react';
import { geoArea, geoGraticule, geoMercator, geoPath } from 'd3-geo';
import { X } from 'lucide-react';
import type { EnclaveRuntimeRow } from './useAmravatiData';
import type { ScenarioSpec } from './amravatiSites';
import type { CycleState } from './useAmravatiData';

interface GeoFeature {
  type: 'Feature';
  properties: Record<string, string>;
  geometry: {
    type: 'Polygon' | 'MultiPolygon';
    coordinates: any;
  };
}

// Fallback coarse Amravati district polygon when static JSON fetch isn't mounted (e.g. unit tests)
const FALLBACK_AMRAVATI_FEATURE: GeoFeature = {
  type: 'Feature',
  properties: { name: 'Amravati', state: 'Maharashtra' },
  geometry: {
    type: 'Polygon',
    coordinates: [
      [
        [77.05, 20.85],
        [77.15, 21.35],
        [77.55, 21.52],
        [78.25, 21.48],
        [78.32, 21.05],
        [78.02, 20.72],
        [77.45, 20.74],
        [77.05, 20.85],
      ],
    ],
  },
};

const CITY_BOUNDS_FEATURE = {
  type: 'Feature' as const,
  properties: {},
  geometry: {
    type: 'Polygon' as const,
    coordinates: [
      [
        [77.7, 20.9],
        [77.8, 20.9],
        [77.8, 20.98],
        [77.7, 20.98],
        [77.7, 20.9],
      ],
    ],
  },
};

function rewindRingIfNeeded(ring: number[][]): number[][] {
  try {
    const poly = { type: 'Polygon' as const, coordinates: [ring] };
    if (geoArea(poly as any) > 2 * Math.PI) {
      return ring.slice().reverse();
    }
  } catch {
    // keep original
  }
  return ring;
}

function normalizeDistrictFeature(f: GeoFeature): GeoFeature {
  if (f.geometry.type === 'Polygon') {
    return {
      ...f,
      geometry: {
        ...f.geometry,
        coordinates: f.geometry.coordinates.map(rewindRingIfNeeded),
      },
    };
  }
  return {
    ...f,
    geometry: {
      ...f.geometry,
      coordinates: f.geometry.coordinates.map((poly: number[][][]) => poly.map(rewindRingIfNeeded)),
    },
  };
}

interface AmravatiMapProps {
  sites: EnclaveRuntimeRow[];
  scenario: ScenarioSpec;
  cycle: CycleState;
  cityView: boolean;
  onToggleCityView: () => void;
  networkCut: boolean;
  privacyView: boolean;
  prefersReducedMotion: boolean;
  selectedSiteId: string | null;
  onSelectSite: (id: string | null) => void;
}

const SVG_W = 580;
const SVG_H = 340;

const LANE_COLORS: Record<string, string> = {
  energy: '#14B8A6',
  industrial: '#F59E0B',
  civic: '#38BDF8',
  hub: '#A855F7',
};

export const AmravatiMap: React.FC<AmravatiMapProps> = ({
  sites,
  scenario,
  cycle,
  cityView,
  onToggleCityView,
  networkCut,
  privacyView,
  prefersReducedMotion,
  selectedSiteId,
  onSelectSite,
}) => {
  const [districtFeature, setDistrictFeature] = useState<GeoFeature>(FALLBACK_AMRAVATI_FEATURE);
  const [hoveredId, setHoveredId] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    fetch('/geo/districts/maharashtra.json')
      .then((r) => (r.ok ? r.json() : null))
      .then((fc: { features?: GeoFeature[] } | null) => {
        if (!active || !fc?.features) return;
        const found = fc.features.find(
          (f) => String(f.properties?.name || '').toLowerCase() === 'amravati',
        );
        if (found) setDistrictFeature(normalizeDistrictFeature(found));
      })
      .catch(() => {
        // fallback polygon remains active
      });
    return () => {
      active = false;
    };
  }, []);

  const projection = useMemo(() => {
    const target = cityView ? CITY_BOUNDS_FEATURE : districtFeature;
    return geoMercator().fitExtent(
      [
        [28, 22],
        [SVG_W - 28, SVG_H - 26],
      ],
      target as any,
    );
  }, [cityView, districtFeature]);

  const pathGen = useMemo(() => geoPath().projection(projection), [projection]);
  const districtPath = useMemo(() => pathGen(districtFeature as any) ?? '', [pathGen, districtFeature]);

  const graticulePath = useMemo(() => {
    if (!cityView) return '';
    const grat = geoGraticule()
      .extent([
        [77.69, 20.89],
        [77.81, 20.99],
      ])
      .step([0.02, 0.02]);
    return pathGen(grat()) ?? '';
  }, [cityView, pathGen]);

  const projectedSites = useMemo(() => {
    return sites.map((row) => {
      const pt = projection([row.site.lng, row.site.lat]) ?? [SVG_W / 2, SVG_H / 2];
      return { ...row, x: pt[0], y: pt[1] };
    });
  }, [sites, projection]);

  const hubRow = projectedSites.find((s) => s.site.lane === 'hub') ?? projectedSites[0];
  const selectedRow = projectedSites.find((s) => s.site.id === selectedSiteId) ?? null;
  const animatePackets = !networkCut && !prefersReducedMotion;

  return (
    <div className="relative h-full rounded-xl border border-[#162C4A] bg-[#07111F] p-3 flex flex-col justify-between overflow-hidden">
      {/* Map Header */}
      <div className="flex items-center justify-between gap-2 pb-2 z-10">
        <div className="flex items-center gap-3 text-[11px] font-mono">
          <span className="text-white font-semibold uppercase tracking-wide">
            {cityView ? 'Amravati City Junction Cluster' : 'Amravati District Fabric'}
          </span>
          <span className="text-slate-400">
            {cityView ? '20.90–20.98°N · 77.70–77.80°E' : 'Maharashtra Census Boundary'}
          </span>
        </div>

        <button
          type="button"
          onClick={onToggleCityView}
          className={`px-2.5 py-1 rounded-md text-[11px] font-mono border transition-colors ${
            cityView
              ? 'bg-[#0D233D] border-[#38BDF8] text-[#38BDF8]'
              : 'bg-[#050C16] border-[#1A3352] text-slate-300 hover:border-[#38BDF8]/50'
          }`}
        >
          {cityView ? 'District view' : 'City view'}
        </button>
      </div>

      {/* SVG Map */}
      <div className="relative flex-1 min-h-0 flex items-center justify-center">
        <svg
          viewBox={`0 0 ${SVG_W} ${SVG_H}`}
          className="w-full h-full max-h-[340px] rounded-lg bg-[#040912] border border-[#12243B]"
          role="img"
          aria-label="Amravati district Edge AI and Federated Learning map"
        >
          {cityView && graticulePath && (
            <path d={graticulePath} fill="none" stroke="#12263F" strokeWidth="0.7" />
          )}

          {/* District Polygon */}
          <path
            d={districtPath}
            fill="#081526"
            stroke="#1E3A5F"
            strokeWidth="1.5"
          />

          {/* Straight Node-to-Hub Links + Animated Packets */}
          {projectedSites
            .filter((r) => r.site.lane !== 'hub')
            .map((r) => {
              const isScenarioTarget = r.site.id === scenario.targetSiteId;
              const isMaskedStep = cycle.step === 3 || cycle.step === 4;
              const isGlobalBroadcast = cycle.step === 4;
              const isActuatorStep = cycle.step === 6 && isScenarioTarget && cycle.actedInCycle;

              // Raw local short hop inside enclave perimeter (never reaches hub)
              const dx = hubRow.x - r.x;
              const dy = hubRow.y - r.y;
              const dist = Math.max(Math.hypot(dx, dy), 1);
              const rawStopX = r.x + (dx / dist) * Math.min(18, dist * 0.25);
              const rawStopY = r.y + (dy / dist) * Math.min(18, dist * 0.25);

              return (
                <g key={`link-${r.site.id}`}>
                  {/* Base uplink path */}
                  <line
                    x1={r.x}
                    y1={r.y}
                    x2={hubRow.x}
                    y2={hubRow.y}
                    stroke={networkCut ? '#334155' : '#1A314D'}
                    strokeWidth={isScenarioTarget ? 1.4 : 0.8}
                    strokeDasharray={networkCut ? '4 4' : undefined}
                    opacity={networkCut ? 0.4 : 0.75}
                  />

                  {/* Gray raw telemetry stops inside local node boundary */}
                  {(privacyView || cycle.step === 1 || cycle.step === 2) && (
                    <line
                      x1={r.x}
                      y1={r.y}
                      x2={rawStopX}
                      y2={rawStopY}
                      stroke="#94A3B8"
                      strokeWidth="1.6"
                      strokeDasharray={prefersReducedMotion ? undefined : '4 4'}
                      className={!prefersReducedMotion ? 'packet-flow' : undefined}
                    />
                  )}

                  {/* Privacy Trust Boundary ring around each edge enclave */}
                  {privacyView && (
                    <circle
                      cx={r.x}
                      cy={r.y}
                      r={19}
                      fill="none"
                      stroke="#A855F7"
                      strokeWidth="1"
                      strokeDasharray="3 3"
                      opacity={0.7}
                    />
                  )}

                  {/* Step 3-4: Purple masked model updates node -> hub */}
                  {isMaskedStep && !networkCut && (
                    <line
                      x1={r.x}
                      y1={r.y}
                      x2={hubRow.x}
                      y2={hubRow.y}
                      stroke="#A855F7"
                      strokeWidth={isScenarioTarget ? 2 : 1.2}
                      strokeDasharray="6 10"
                      className={animatePackets ? 'packet-flow' : undefined}
                    />
                  )}

                  {/* Step 4: Teal global model hub -> node */}
                  {isGlobalBroadcast && !networkCut && (
                    <line
                      x1={hubRow.x}
                      y1={hubRow.y}
                      x2={r.x}
                      y2={r.y}
                      stroke="#14B8A6"
                      strokeWidth="1.4"
                      strokeDasharray="5 12"
                      className={animatePackets ? 'packet-flow' : undefined}
                    />
                  )}

                  {/* Step 6: Amber actuator command hub -> target node */}
                  {isActuatorStep && !networkCut && (
                    <line
                      x1={hubRow.x}
                      y1={hubRow.y}
                      x2={r.x}
                      y2={r.y}
                      stroke="#F59E0B"
                      strokeWidth="2.4"
                      strokeDasharray="6 8"
                      className={animatePackets ? 'packet-flow' : undefined}
                    />
                  )}
                </g>
              );
            })}

          {/* Sites / Nodes */}
          {projectedSites.map((r) => {
            const isHub = r.site.lane === 'hub';
            const isOffline = r.status === 'offline_buffered';
            const baseColor = isOffline ? '#64748B' : LANE_COLORS[r.site.lane];
            const isSelected = selectedSiteId === r.site.id;
            const isHovered = hoveredId === r.site.id;
            const isScenarioTarget = r.site.id === scenario.targetSiteId;
            const showLabel = isHovered || isSelected || isHub || isScenarioTarget;

            return (
              <g
                key={r.site.id}
                onMouseEnter={() => setHoveredId(r.site.id)}
                onMouseLeave={() => setHoveredId(null)}
                onClick={() => onSelectSite(isSelected ? null : r.site.id)}
                className="cursor-pointer"
              >
                {/* Alert pulse ring (respects reduced motion) */}
                {r.alertActive && (
                  <circle
                    cx={r.x}
                    cy={r.y}
                    r={isHub ? 15 : 13}
                    fill="none"
                    stroke="#F59E0B"
                    strokeWidth="1.8"
                    className={!prefersReducedMotion ? 'animate-ping opacity-75' : 'opacity-90'}
                  />
                )}

                {isSelected && (
                  <circle cx={r.x} cy={r.y} r={11} fill="none" stroke="#FFFFFF" strokeWidth="1.4" />
                )}

                <circle
                  cx={r.x}
                  cy={r.y}
                  r={isHub ? 8 : isScenarioTarget ? 6.5 : 5}
                  fill={baseColor}
                  stroke="#050B14"
                  strokeWidth="1.5"
                />

                {/* Offline strike line */}
                {isOffline && (
                  <line
                    x1={r.x - 6}
                    y1={r.y - 6}
                    x2={r.x + 6}
                    y2={r.y + 6}
                    stroke="#E2E8F0"
                    strokeWidth="1.6"
                  />
                )}

                {/* Network cut buffer chip */}
                {networkCut && r.bufferDepth > 0 && !isHub && (
                  <text
                    x={r.x + 8}
                    y={r.y - 6}
                    fill="#F59E0B"
                    fontSize="8.5"
                    fontFamily="JetBrains Mono, monospace"
                  >
                    q:{r.bufferDepth}
                  </text>
                )}

                {/* Hover / target / hub label */}
                {showLabel && (
                  <text
                    x={r.x + 9}
                    y={r.y + 3}
                    fill="#E2E8F0"
                    fontSize="9.5"
                    fontFamily="JetBrains Mono, monospace"
                  >
                    {r.site.name}
                  </text>
                )}
              </g>
            );
          })}
        </svg>

        {/* Privacy boundary caption */}
        {privacyView && (
          <div className="absolute top-2 left-2 px-2.5 py-1 rounded bg-[#050C16]/90 border border-[#A855F7]/50 text-[10px] font-mono text-[#D8B4FE]">
            Trust boundary active: gray raw telemetry stays local · only purple masked deltas cross
          </div>
        )}

        {/* Click Node Side Popover */}
        {selectedRow && (
          <div className="absolute top-2 right-2 w-60 rounded-lg border border-[#1E3A5F] bg-[#050C16]/95 p-3 shadow-xl text-xs font-mono space-y-1.5 z-20">
            <div className="flex items-start justify-between gap-2">
              <div>
                <div className="font-bold text-white">{selectedRow.site.id}</div>
                <div className="text-[10px] text-slate-400">{selectedRow.site.name}</div>
              </div>
              <button
                type="button"
                onClick={() => onSelectSite(null)}
                className="text-slate-400 hover:text-white"
                aria-label="Close node details"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
            <div className="pt-1 border-t border-[#14253B] space-y-1 text-[11px]">
              <div className="flex justify-between">
                <span className="text-slate-400">Status</span>
                <span className={selectedRow.status === 'offline_buffered' ? 'text-amber-300' : 'text-teal-300'}>
                  {selectedRow.status}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-400">Latency p95</span>
                <span className="text-white">{selectedRow.latencyP95Ms.toFixed(3)} ms</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-400">Buffer depth</span>
                <span className="text-white">{selectedRow.bufferDepth}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-400">Model</span>
                <span className="text-[#14B8A6] truncate max-w-[125px]">{selectedRow.modelVersion}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-400">Last score</span>
                <span className="text-amber-300">{(selectedRow.lastScore * 100).toFixed(0)}%</span>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Legend & Footnote */}
      <div className="flex flex-wrap items-center justify-between gap-2 pt-2 text-[10px] font-mono text-slate-400">
        <div className="flex flex-wrap items-center gap-3">
          <span className="inline-flex items-center gap-1">
            <span className="w-2 h-2 rounded-full bg-[#14B8A6]" /> Energy / Global
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="w-2 h-2 rounded-full bg-[#F59E0B]" /> Industrial / Actuator
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="w-2 h-2 rounded-full bg-[#38BDF8]" /> Civic
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="w-2 h-2 rounded-full bg-[#A855F7]" /> Hub / Masked Δ
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="w-2 h-2 rounded-full bg-[#94A3B8]" /> Local Raw (Blocked)
          </span>
        </div>
        <span>Site positions illustrative · All data simulated</span>
      </div>
    </div>
  );
};
