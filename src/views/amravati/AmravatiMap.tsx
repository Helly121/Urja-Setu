import React, { useState, useEffect, useMemo, useRef } from 'react';
import { geoArea, geoDistance, geoGraticule, geoMercator, geoPath } from 'd3-geo';
import { Check, Lock, X } from 'lucide-react';
import type { AuthSession, PlatformDecision } from '../../types/platform';
import { canApproveOrExecuteDecision } from '../../services/rbac';
import type { EnclaveRuntimeRow, CycleState } from './useAmravatiData';
import { AMRAVATI_TOWNS, type ScenarioSpec } from './amravatiSites';
import styles from './Amravati.module.css';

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
        [77.69, 20.895],
        [77.81, 20.895],
        [77.81, 20.98],
        [77.69, 20.98],
        [77.69, 20.895],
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

interface PrivacyComparisonStats {
  centralizedMb: number;
  maskedUpdatesKb: number;
  edgeNodeCount: number;
  readingsPerNode: number;
  bytesPerReading: number;
  assumptionTooltip: string;
}

interface AmravatiMapProps {
  sites: EnclaveRuntimeRow[];
  scenario: ScenarioSpec;
  cycle: CycleState;
  session: AuthSession;
  activeScenarioDecision: PlatformDecision | null;
  onApproveCycleDecision: () => void;
  onRejectCycleDecision: () => void;
  cityView: boolean;
  onToggleCityView: () => void;
  mapMode?: 'real' | 'schematic';
  onChangeMapMode?: (mode: 'real' | 'schematic') => void;
  offlineNotice?: string | null;
  networkCut: boolean;
  draining: boolean;
  privacyView: boolean;
  privacyComparison: PrivacyComparisonStats;
  prefersReducedMotion: boolean;
  selectedSiteId: string | null;
  onSelectSite: (id: string | null) => void;
}

const LANE_COLORS: Record<string, string> = {
  energy: '#14B8A6',
  industrial: '#F59E0B',
  civic: '#38BDF8',
  hub: '#A855F7',
};

const MAP_PADDING_PX = 16;

export const AmravatiMap: React.FC<AmravatiMapProps> = ({
  sites,
  scenario,
  cycle,
  session,
  activeScenarioDecision,
  onApproveCycleDecision,
  onRejectCycleDecision,
  cityView,
  onToggleCityView,
  mapMode = 'schematic',
  onChangeMapMode,
  offlineNotice = null,
  networkCut,
  draining,
  privacyView,
  privacyComparison,
  prefersReducedMotion,
  selectedSiteId,
  onSelectSite,
}) => {
  const [districtFeature, setDistrictFeature] = useState<GeoFeature>(FALLBACK_AMRAVATI_FEATURE);
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const mapWrapRef = useRef<HTMLDivElement | null>(null);
  const [svgSize, setSvgSize] = useState<{ width: number; height: number }>({
    width: 680,
    height: 420,
  });

  useEffect(() => {
    const el = mapWrapRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return;

    const update = () => {
      const rect = el.getBoundingClientRect();
      const nextW = Math.max(320, Math.round(rect.width));
      const nextH = Math.max(240, Math.round(rect.height));
      setSvgSize((prev) => (prev.width === nextW && prev.height === nextH ? prev : { width: nextW, height: nextH }));
    };

    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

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
        [MAP_PADDING_PX, MAP_PADDING_PX],
        [Math.max(MAP_PADDING_PX + 40, svgSize.width - MAP_PADDING_PX), Math.max(MAP_PADDING_PX + 40, svgSize.height - MAP_PADDING_PX)],
      ],
      target as any,
    );
  }, [cityView, districtFeature, svgSize]);

  const pathGen = useMemo(() => geoPath().projection(projection), [projection]);
  const districtPath = useMemo(() => pathGen(districtFeature as any) ?? '', [pathGen, districtFeature]);

  const graticulePath = useMemo(() => {
    if (!cityView) return '';
    const grat = geoGraticule()
      .extent([
        [77.68, 20.89],
        [77.82, 20.99],
      ])
      .step([0.02, 0.02]);
    return pathGen(grat()) ?? '';
  }, [cityView, pathGen]);

  const projectedSites = useMemo(() => {
    return sites.map((row) => {
      const useLng = cityView ? row.site.lng : (row.site.districtDisplayLng ?? row.site.lng);
      const useLat = cityView ? row.site.lat : (row.site.districtDisplayLat ?? row.site.lat);
      const pt = projection([useLng, useLat]) ?? [svgSize.width / 2, svgSize.height / 2];
      return { ...row, x: pt[0], y: pt[1] };
    });
  }, [sites, projection, cityView, svgSize]);

  const projectedTowns = useMemo(() => {
    if (cityView) return [];
    return AMRAVATI_TOWNS.map((t) => {
      const pt = projection([t.lng, t.lat]) ?? [0, 0];
      return { ...t, x: pt[0], y: pt[1] };
    });
  }, [cityView, projection]);

  const scaleBar = useMemo(() => {
    const refA: [number, number] = [77.5, 21.0];
    const refB: [number, number] = [77.6, 21.0];
    const pA = projection(refA);
    const pB = projection(refB);
    if (!pA || !pB) return { label: '20 km', widthPx: 72 };
    const distKm = geoDistance(refA, refB) * 6371;
    const pxPerKm = Math.hypot(pB[0] - pA[0], pB[1] - pA[1]) / Math.max(distKm, 0.01);
    const targetKm = cityView ? 2 : 20;
    const widthPx = Math.max(32, Math.min(130, Math.round(pxPerKm * targetKm)));
    return { label: `${targetKm} km`, widthPx };
  }, [projection, cityView]);

  const hubRow = projectedSites.find((s) => s.site.lane === 'hub') ?? projectedSites[0];
  const targetRow = projectedSites.find((s) => s.site.id === scenario.targetSiteId) ?? null;
  const selectedRow = projectedSites.find((s) => s.site.id === selectedSiteId) ?? null;
  const animatePackets = !networkCut && !prefersReducedMotion;
  const canApprove = canApproveOrExecuteDecision(session, scenario.vertical, scenario.targetSiteId);

  // C1 anchored card position next to affected node at Step 5
  const decisionCardPos = useMemo(() => {
    if (!targetRow) return { left: 16, top: 16 };
    const cardW = 268;
    const cardH = 185;
    const placeRight = targetRow.x + 22 + cardW <= svgSize.width - 8;
    const rawLeft = placeRight ? targetRow.x + 18 : targetRow.x - cardW - 18;
    const left = Math.max(10, Math.min(svgSize.width - cardW - 10, rawLeft));
    const top = Math.max(10, Math.min(svgSize.height - cardH - 10, targetRow.y - 54));
    return { left, top };
  }, [targetRow, svgSize]);

  return (
    <div className="relative h-full min-h-0 rounded-xl border border-[#162C4A] bg-[#07111F] p-2.5 flex flex-col overflow-hidden">
      {/* Map Header */}
      <div className="flex items-center justify-between gap-2 pb-1.5 shrink-0 z-10">
        <div className="flex items-center gap-3 text-[11px]">
          <span className="text-white font-semibold tracking-wide">
            {cityView ? 'Amravati City Junction Cluster' : 'Amravati District Fabric'}
          </span>
          <span className={`${styles.mono} text-slate-400`}>
            {cityView ? '20.90–20.98°N · 77.69–77.81°E' : 'District Enclaves (16 Nodes)'}
          </span>
          {(networkCut || draining) && (
            <span className={`${styles.mono} px-2 py-0.5 rounded bg-amber-500/15 border border-amber-500/40 text-[10px] text-amber-300`}>
              {networkCut ? 'Uplink cut · Local buffering active (Sim)' : 'Replaying buffered queue -> 0'}
            </span>
          )}
          {offlineNotice && (
            <span className={`${styles.mono} px-2 py-0.5 rounded bg-amber-500/15 border border-amber-500/40 text-[10px] text-amber-300`}>
              {offlineNotice}
            </span>
          )}
        </div>

        <div className="flex items-center gap-2">
          {onChangeMapMode && (
            <div
              role="group"
              aria-label="Map renderer mode"
              className={`${styles.mono} inline-flex items-center rounded-md border border-[#1E3A5F] bg-[#050C16] p-0.5 text-[10.5px]`}
            >
              <button
                type="button"
                aria-pressed={mapMode === 'real'}
                onClick={() => onChangeMapMode('real')}
                className={`px-2 py-0.5 rounded transition-colors ${
                  mapMode === 'real' ? 'bg-[#0D233D] text-white border border-[#14B8A6]/60' : 'text-slate-300 hover:text-white border border-transparent'
                }`}
              >
                Real map
              </button>
              <button
                type="button"
                aria-pressed={mapMode === 'schematic'}
                onClick={() => onChangeMapMode('schematic')}
                className={`px-2 py-0.5 rounded transition-colors ${
                  mapMode === 'schematic' ? 'bg-[#0D233D] text-white border border-[#14B8A6]/60' : 'text-slate-300 hover:text-white border border-transparent'
                }`}
              >
                Schematic
              </button>
            </div>
          )}

          <button
            type="button"
            onClick={onToggleCityView}
            className={`${styles.mono} px-2.5 py-1 rounded-md text-[11px] border transition-colors ${
              cityView
                ? 'bg-[#0D233D] border-[#38BDF8] text-[#38BDF8]'
                : 'bg-[#050C16] border-[#1A3352] text-slate-300 hover:border-[#38BDF8]/50'
            }`}
          >
            {cityView ? 'District view' : 'City view'}
          </button>
        </div>
      </div>

      {/* SVG Map Container */}
      <div ref={mapWrapRef} className="relative flex-1 min-h-0 w-full overflow-hidden rounded-lg bg-[#040912] border border-[#12243B]">
        <svg
          width={svgSize.width}
          height={svgSize.height}
          viewBox={`0 0 ${svgSize.width} ${svgSize.height}`}
          className="block w-full h-full"
          role="img"
          aria-label="Amravati district Edge AI and Federated Learning map"
        >
          {cityView && graticulePath && (
            <path d={graticulePath} fill="none" stroke="#12263F" strokeWidth="0.7" />
          )}

          <path d={districtPath} fill="#081526" stroke="#1E3A5F" strokeWidth="1.5" />

          {projectedTowns.map((town) => (
            <text
              key={`town-${town.name}`}
              x={town.x + (town.dx ?? 0)}
              y={town.y + (town.dy ?? 16)}
              textAnchor="middle"
              fill="#64748B"
              fontSize="10"
              fontWeight="500"
              opacity={0.78}
              style={{ pointerEvents: 'none', userSelect: 'none' }}
            >
              {town.name}
            </text>
          ))}

          {/* Node-to-Hub Links + Encoded Packet Styles */}
          {projectedSites
            .filter((r) => r.site.lane !== 'hub')
            .map((r) => {
              const isScenarioTarget = r.site.id === scenario.targetSiteId;
              const isMaskedStep = cycle.step === 3 || cycle.step === 4;
              const isGlobalBroadcast = cycle.step === 4;
              const isActuatorStep = cycle.step === 6 && isScenarioTarget && cycle.actedInCycle;

              const dx = hubRow.x - r.x;
              const dy = hubRow.y - r.y;
              const dist = Math.max(Math.hypot(dx, dy), 1);
              const ux = dx / dist;
              const uy = dy / dist;
              const angleDeg = (Math.atan2(-uy, -ux) * 180) / Math.PI;
              const rawStopX = r.x + ux * Math.min(20, dist * 0.25);
              const rawStopY = r.y + uy * Math.min(20, dist * 0.25);

              const chevX = hubRow.x - ux * (dist * 0.45);
              const chevY = hubRow.y - uy * (dist * 0.45);

              return (
                <g key={`link-${r.site.id}`}>
                  <line
                    x1={r.x}
                    y1={r.y}
                    x2={hubRow.x}
                    y2={hubRow.y}
                    stroke={networkCut ? '#334155' : '#1A314D'}
                    strokeWidth={isScenarioTarget ? 1.4 : 0.85}
                    strokeDasharray={networkCut ? '4 4' : undefined}
                    opacity={networkCut ? 0.42 : 0.72}
                  />

                  {/* Raw local telemetry (short dotted gray stopping inside enclave) */}
                  {(privacyView || cycle.step === 1 || cycle.step === 2 || networkCut) && !r.peerOffline && (
                    <line
                      x1={r.x}
                      y1={r.y}
                      x2={rawStopX}
                      y2={rawStopY}
                      stroke="#94A3B8"
                      strokeWidth="2"
                      strokeDasharray="2 3"
                    />
                  )}

                  {privacyView && (
                    <circle
                      cx={r.x}
                      cy={r.y}
                      r={20}
                      fill="none"
                      stroke="#A855F7"
                      strokeWidth="1"
                      strokeDasharray="3 3"
                      opacity={0.7}
                    />
                  )}

                  {/* Masked update = solid purple line node -> hub */}
                  {isMaskedStep && !networkCut && (
                    <>
                      <line
                        x1={r.x}
                        y1={r.y}
                        x2={hubRow.x}
                        y2={hubRow.y}
                        stroke="#A855F7"
                        strokeWidth={isScenarioTarget ? 2.1 : 1.3}
                      />
                      {animatePackets && (
                        <circle r={isScenarioTarget ? 3.2 : 2.3} fill="#D8B4FE">
                          <animateMotion
                            dur="1.4s"
                            repeatCount="indefinite"
                            path={`M${r.x},${r.y} L${hubRow.x},${hubRow.y}`}
                          />
                        </circle>
                      )}
                    </>
                  )}

                  {/* Global model = teal chevrons hub -> node */}
                  {isGlobalBroadcast && !networkCut && (
                    <g transform={`translate(${chevX}, ${chevY}) rotate(${angleDeg})`}>
                      <polyline
                        points="-5,-4 1,0 -5,4"
                        fill="none"
                        stroke="#14B8A6"
                        strokeWidth="1.8"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                      />
                      <polyline
                        points="-10,-4 -4,0 -10,4"
                        fill="none"
                        stroke="#14B8A6"
                        strokeWidth="1.5"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        opacity="0.7"
                      />
                    </g>
                  )}

                  {/* Actuator command = amber pulse hub -> target node */}
                  {isActuatorStep && !networkCut && (
                    <>
                      <line
                        x1={hubRow.x}
                        y1={hubRow.y}
                        x2={r.x}
                        y2={r.y}
                        stroke="#F59E0B"
                        strokeWidth="2.4"
                        opacity="0.8"
                      />
                      {animatePackets && (
                        <circle r={4.5} fill="#F59E0B" stroke="#FEF3C7" strokeWidth="1.2">
                          <animateMotion
                            dur="1.05s"
                            repeatCount="indefinite"
                            path={`M${hubRow.x},${hubRow.y} L${r.x},${r.y}`}
                          />
                        </circle>
                      )}
                    </>
                  )}
                </g>
              );
            })}

          {/* Sites / Nodes */}
          {projectedSites.map((r) => {
            const isHub = r.site.lane === 'hub';
            const isScenarioTarget = r.site.id === scenario.targetSiteId;
            // C3: Peer node goes full gray offline; active target keeps detecting locally even on network cut
            const renderGrayOffline = r.peerOffline || (r.status === 'offline_buffered' && !isScenarioTarget);
            const baseColor = renderGrayOffline ? '#64748B' : LANE_COLORS[r.site.lane];
            const isSelected = selectedSiteId === r.site.id;
            const isHovered = hoveredId === r.site.id;
            const radius = isHub ? 10 : isScenarioTarget ? 8 : 6.5;

            return (
              <g
                key={r.site.id}
                onMouseEnter={() => setHoveredId(r.site.id)}
                onMouseLeave={() => setHoveredId(null)}
                onClick={() => onSelectSite(isSelected ? null : r.site.id)}
                className="cursor-pointer"
              >
                {r.alertActive && (
                  <circle
                    cx={r.x}
                    cy={r.y}
                    r={radius + 6}
                    fill="none"
                    stroke="#F59E0B"
                    strokeWidth="1.8"
                    className={!prefersReducedMotion ? styles.alertRing : 'opacity-90'}
                  />
                )}

                {isSelected && (
                  <circle cx={r.x} cy={r.y} r={radius + 4} fill="none" stroke="#FFFFFF" strokeWidth="1.5" />
                )}

                <circle
                  cx={r.x}
                  cy={r.y}
                  r={radius}
                  fill={baseColor}
                  stroke="#050B14"
                  strokeWidth="1.8"
                />

                {renderGrayOffline && (
                  <line
                    x1={r.x - (radius + 1)}
                    y1={r.y - (radius + 1)}
                    x2={r.x + (radius + 1)}
                    y2={r.y + (radius + 1)}
                    stroke="#E2E8F0"
                    strokeWidth="1.7"
                  />
                )}

                {(networkCut || draining) && r.bufferDepth > 0 && !isHub && (
                  <text
                    x={r.x + radius + 4}
                    y={r.y - radius + 2}
                    fill="#F59E0B"
                    stroke="#040912"
                    strokeWidth="3"
                    paintOrder="stroke"
                    fontSize="9.5"
                    fontFamily="JetBrains Mono, monospace"
                  >
                    q:{r.bufferDepth}
                  </text>
                )}

                {isHub && (
                  <g transform={`translate(${r.x + 14}, ${r.y - 16})`} style={{ pointerEvents: 'none' }}>
                    <rect
                      x={0}
                      y={-11}
                      width={68}
                      height={17}
                      rx={4}
                      fill="#040912"
                      fillOpacity={0.92}
                      stroke="#A855F7"
                      strokeOpacity={0.7}
                      strokeWidth={1}
                    />
                    <text
                      x={6}
                      y={1}
                      fill="#E9D5FF"
                      fontSize="10"
                      fontWeight="700"
                      fontFamily="JetBrains Mono, monospace"
                    >
                      {r.site.displayId}
                    </text>
                  </g>
                )}

                {!isHub && (isHovered || isSelected) && (
                  <g style={{ pointerEvents: 'none' }}>
                    <text
                      x={r.x + radius + 6}
                      y={r.y + 3}
                      fill="#F8FAFC"
                      stroke="#040912"
                      strokeWidth="4"
                      paintOrder="stroke"
                      fontSize="10.5"
                      fontWeight="600"
                      fontFamily="JetBrains Mono, monospace"
                    >
                      {r.site.displayId} · {r.site.name}
                    </text>
                  </g>
                )}
              </g>
            );
          })}

          {/* Geographic Scale Bar */}
          <g transform={`translate(14, ${svgSize.height - 16})`} style={{ pointerEvents: 'none' }}>
            <rect
              x={-6}
              y={-14}
              width={scaleBar.widthPx + 50}
              height={20}
              rx={4}
              fill="#040912"
              fillOpacity={0.82}
            />
            <line x1={0} y1={-2} x2={scaleBar.widthPx} y2={-2} stroke="#94A3B8" strokeWidth="1.6" />
            <line x1={0} y1={-6} x2={0} y2={1} stroke="#94A3B8" strokeWidth="1.6" />
            <line x1={scaleBar.widthPx} y1={-6} x2={scaleBar.widthPx} y2={1} stroke="#94A3B8" strokeWidth="1.6" />
            <text
              x={scaleBar.widthPx + 6}
              y={1}
              fill="#CBD5E1"
              fontSize="9.5"
              fontFamily="JetBrains Mono, monospace"
            >
              {scaleBar.label}
            </text>
          </g>
        </svg>

        {privacyView && (
          <div className="absolute top-2 left-2 space-y-1.5 z-20 max-w-sm">
            <div className={`${styles.mono} px-2.5 py-1 rounded bg-[#050C16]/95 border border-[#A855F7]/50 text-[10px] text-[#D8B4FE]`}>
              Trust boundary active: dotted raw telemetry stays inside · only solid purple masked deltas cross
            </div>
            {/* D2 Privacy View Comparison Card */}
            <div
              title={privacyComparison.assumptionTooltip}
              className="p-2.5 rounded-lg bg-[#050C16]/95 border border-[#1E3A5F] shadow-xl text-xs space-y-1"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold text-white text-[11px]">Raw vs Federated Wire Volume</span>
                <span className={`${styles.mono} text-[10px] text-slate-400`}>estimate</span>
              </div>
              <div className="text-[11px] text-slate-300">
                Centralized approach:{' '}
                <span className={`${styles.mono} text-amber-300 font-semibold`}>
                  ~{privacyComparison.centralizedMb.toFixed(2)} MB
                </span>{' '}
                raw data uploaded
              </div>
              <div className="text-[11px] text-slate-200">
                UrjaSetu:{' '}
                <span className={`${styles.mono} text-[#14B8A6] font-bold`}>0 B raw</span>,{' '}
                <span className={`${styles.mono} text-[#D8B4FE] font-semibold`}>
                  ~{privacyComparison.maskedUpdatesKb.toFixed(1)} KB
                </span>{' '}
                masked updates
              </div>
            </div>
          </div>
        )}

        {/* C1 Anchored Decision Card on the Map at Step 5 (Decide) */}
        {cycle.step === 5 && targetRow && (
          <div
            data-testid="map-decision-card"
            style={{ left: decisionCardPos.left, top: decisionCardPos.top, width: 268 }}
            className="absolute rounded-lg border border-[#F59E0B]/70 bg-[#050C16]/95 p-2.5 shadow-2xl space-y-1.5 z-20"
          >
            <div className="flex items-center justify-between gap-2">
              <span className={`${styles.mono} text-[10px] uppercase font-bold text-[#F59E0B]`}>
                Decision · {targetRow.site.displayId}
              </span>
              <span className={`${styles.mono} text-[10px] text-slate-300`}>
                {(scenario.confidence * 100).toFixed(1)}% conf
              </span>
            </div>
            <div className="text-xs font-semibold text-white leading-snug">{scenario.decisionTitle}</div>
            <div className={`${styles.mono} text-[10px] text-slate-300 truncate`}>
              {scenario.topFeatures.slice(0, 2).join(' · ')}
            </div>
            <div className="text-[11px] text-[#14B8A6] leading-snug">{scenario.expectedBenefit}</div>

            {activeScenarioDecision?.status === 'rejected' ? (
              <div className={`${styles.mono} text-[11px] text-amber-300 pt-1`}>
                Rejected by {session.role}
              </div>
            ) : canApprove ? (
              <div className="flex items-center gap-1.5 pt-1">
                <button
                  type="button"
                  onClick={onApproveCycleDecision}
                  className={`${styles.mono} flex-1 inline-flex items-center justify-center gap-1 px-2 py-1 rounded bg-[#14B8A6] hover:bg-teal-400 text-black text-[11px] font-bold`}
                >
                  <Check className="w-3 h-3" /> Approve
                </button>
                <button
                  type="button"
                  onClick={onRejectCycleDecision}
                  className={`${styles.mono} inline-flex items-center justify-center gap-1 px-2.5 py-1 rounded border border-[#1E3A5F] hover:border-slate-400 text-slate-200 text-[11px]`}
                >
                  <X className="w-3 h-3" /> Reject
                </button>
              </div>
            ) : (
              <div className={`${styles.mono} inline-flex items-center gap-1 text-[10px] text-slate-400 pt-1`}>
                <Lock className="w-3 h-3" /> Role {session.role} cannot approve
              </div>
            )}
          </div>
        )}

        {/* C1 Step 6 On-Map Metric Effect Callout */}
        {cycle.step === 6 && cycle.actedInCycle && targetRow && (
          <div
            style={{
              left: Math.max(10, Math.min(svgSize.width - 235, targetRow.x + 14)),
              top: Math.max(10, Math.min(svgSize.height - 60, targetRow.y - 42)),
            }}
            className="absolute rounded-md border border-[#14B8A6]/70 bg-[#050C16]/95 px-2.5 py-1.5 shadow-lg text-[11px] z-20 pointer-events-none"
          >
            <div className={`${styles.mono} text-[10px] text-[#F59E0B] font-semibold`}>
              {scenario.actionCommand} applied · {targetRow.site.displayId}
            </div>
            <div className={`${styles.mono} text-[#14B8A6] font-bold`}>{targetRow.liveMetricValue}</div>
          </div>
        )}

        {/* Click Node Side Popover */}
        {selectedRow && (
          <div className={`${styles.mono} absolute top-2 right-2 w-64 rounded-lg border border-[#1E3A5F] bg-[#050C16]/95 p-3 shadow-xl text-xs space-y-1.5 z-30`}>
            <div className="flex items-start justify-between gap-2">
              <div>
                <div className="font-bold text-white">{selectedRow.site.displayId}</div>
                <div className="text-[11px] text-slate-300 font-sans">{selectedRow.site.name}</div>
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
              <div className="flex justify-between gap-2">
                <span className="text-slate-400">Telemetry</span>
                <span className="text-white text-right truncate max-w-[145px]">{selectedRow.liveMetricValue}</span>
              </div>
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
                <span className="text-[#14B8A6] truncate max-w-[130px]">{selectedRow.modelVersion}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-400">Last score</span>
                <span className="text-amber-300">{(selectedRow.lastScore * 100).toFixed(0)}%</span>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Separated Legend: Lanes (Color Only) + Packets (Style & Shape) */}
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 pt-1.5 text-[10.5px] text-slate-300 shrink-0">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
          <div className="flex items-center gap-2.5">
            <span className={`${styles.mono} text-[10px] uppercase text-slate-400`}>Lanes:</span>
            <span className="inline-flex items-center gap-1">
              <span className="w-2.5 h-2.5 rounded-full bg-[#14B8A6]" /> Energy
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="w-2.5 h-2.5 rounded-full bg-[#F59E0B]" /> Industrial
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="w-2.5 h-2.5 rounded-full bg-[#38BDF8]" /> Civic
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="w-2.5 h-2.5 rounded-full bg-[#A855F7]" /> Hub
            </span>
          </div>

          <span className="text-slate-600 hidden sm:inline">|</span>

          <div className="flex flex-wrap items-center gap-2.5">
            <span className={`${styles.mono} text-[10px] uppercase text-slate-400`}>Packets:</span>
            <span className="inline-flex items-center gap-1">
              <svg width="16" height="8" aria-hidden="true">
                <line x1="1" y1="4" x2="15" y2="4" stroke="#94A3B8" strokeWidth="2" strokeDasharray="2 2" />
              </svg>
              Raw local
            </span>
            <span className="inline-flex items-center gap-1">
              <svg width="16" height="8" aria-hidden="true">
                <line x1="1" y1="4" x2="15" y2="4" stroke="#A855F7" strokeWidth="2" />
              </svg>
              Masked Δ
            </span>
            <span className="inline-flex items-center gap-1">
              <svg width="14" height="10" aria-hidden="true">
                <polyline points="2,2 6,5 2,8" fill="none" stroke="#14B8A6" strokeWidth="1.6" />
                <polyline points="7,2 11,5 7,8" fill="none" stroke="#14B8A6" strokeWidth="1.6" />
              </svg>
              Global model
            </span>
            <span className="inline-flex items-center gap-1">
              <svg width="12" height="10" aria-hidden="true">
                <circle cx="6" cy="5" r="3.5" fill="#F59E0B" stroke="#FEF3C7" strokeWidth="1" />
              </svg>
              Actuator pulse
            </span>
          </div>
        </div>

        <span className={`${styles.mono} text-[10px] text-slate-400`}>
          Site positions illustrative · All data simulated
        </span>
      </div>
    </div>
  );
};
