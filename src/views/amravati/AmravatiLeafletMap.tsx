import React, { useEffect, useMemo, useRef, useState } from 'react';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import { Check, Copy, Lock, X } from 'lucide-react';
import type { AuthSession, PlatformDecision } from '../../types/platform';
import { canApproveOrExecuteDecision } from '../../services/rbac';
import {
  centres,
  findCentreForSiteId,
  type AmravatiCentre,
} from '../../data/amravatiSites';
import { AMRAVATI_EDGES, pathTo } from './graph';
import type { CycleState, EnclaveRuntimeRow } from './useAmravatiData';
import type { ScenarioId, ScenarioSpec } from './amravatiSites';
import styles from './Amravati.module.css';

interface PrivacyComparisonStats {
  centralizedMb: number;
  maskedUpdatesKb: number;
  edgeNodeCount: number;
  readingsPerNode: number;
  bytesPerReading: number;
  assumptionTooltip: string;
}

export type MapMode = 'real' | 'schematic';

interface AmravatiLeafletMapProps {
  sites: EnclaveRuntimeRow[];
  scenario: ScenarioSpec;
  cycle: CycleState;
  session: AuthSession;
  activeScenarioDecision: PlatformDecision | null;
  onApproveCycleDecision: () => void;
  onRejectCycleDecision: () => void;
  restartEpoch?: number;
  cityView: boolean;
  onToggleCityView: () => void;
  mapMode: MapMode;
  onChangeMapMode: (mode: MapMode) => void;
  offlineNotice: string | null;
  onAutoFallbackOffline: (reason: string) => void;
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

const OSM_TILE_URL = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';

// Primary multi-hop corridor destination per scenario so all 3 verticals animate along road edges
const SCENARIO_CORRIDOR_CENTRE: Record<ScenarioId, number> = {
  energy_tamper: 6, // Badnera substation path: 0 <-> 4 <-> 6
  industrial_wear: 7, // MIDC Amravati factory path: 0 <-> 4 <-> 7
  civic_congestion: 2, // Irwin Chowk corridor path: 0 <-> 5 <-> 2
};

function isDistrictTownOrHub(c: AmravatiCentre): boolean {
  return c.kind === 'hub' || c.kind === 'town' || c.no >= 9 || c.no === 6;
}

function isCalibrationEnabled(): boolean {
  if (typeof window === 'undefined') return false;
  const search = window.location.search || '';
  const hashQuery = window.location.hash.includes('?') ? window.location.hash.split('?')[1] : '';
  return (
    new URLSearchParams(search).get('calibrate') === '1' ||
    new URLSearchParams(hashQuery).get('calibrate') === '1'
  );
}

function interpolateLatLngs(pts: Array<[number, number]>, t: number): [number, number] {
  if (pts.length === 0) return [20.93, 77.75];
  if (pts.length === 1) return pts[0];

  const segLens: number[] = [];
  let total = 0;
  for (let i = 0; i < pts.length - 1; i++) {
    const d = Math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]);
    segLens.push(d);
    total += d;
  }
  if (total <= 0) return pts[0];

  let target = Math.max(0, Math.min(1, t)) * total;
  for (let i = 0; i < segLens.length; i++) {
    const len = segLens[i];
    if (target <= len || i === segLens.length - 1) {
      const frac = len > 0 ? target / len : 0;
      const lat = pts[i][0] + (pts[i + 1][0] - pts[i][0]) * frac;
      const lng = pts[i][1] + (pts[i + 1][1] - pts[i][1]) * frac;
      return [lat, lng];
    }
    target -= len;
  }
  return pts[pts.length - 1];
}

export const AmravatiLeafletMap: React.FC<AmravatiLeafletMapProps> = ({
  sites,
  scenario,
  cycle,
  session,
  activeScenarioDecision,
  onApproveCycleDecision,
  onRejectCycleDecision,
  restartEpoch = 0,
  cityView,
  onToggleCityView,
  mapMode,
  onChangeMapMode,
  offlineNotice,
  onAutoFallbackOffline,
  networkCut,
  draining,
  privacyView,
  privacyComparison,
  prefersReducedMotion,
  selectedSiteId,
  onSelectSite,
}) => {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const linksLayerRef = useRef<L.LayerGroup | null>(null);
  const privacyLayerRef = useRef<L.LayerGroup | null>(null);
  const routeLayerRef = useRef<L.LayerGroup | null>(null);
  const markersLayerRef = useRef<L.LayerGroup | null>(null);
  const packetLayerRef = useRef<L.LayerGroup | null>(null);

  const onSelectSiteRef = useRef(onSelectSite);
  const selectedSiteIdRef = useRef(selectedSiteId);
  const prevSelectedCentreNoRef = useRef<number | null>(null);
  const tileErrorsRef = useRef<number>(0);

  onSelectSiteRef.current = onSelectSite;
  selectedSiteIdRef.current = selectedSiteId;

  const calibrateMode = useMemo(() => isCalibrationEnabled(), []);
  const [calibratedCentres, setCalibratedCentres] = useState<AmravatiCentre[]>(() => centres);
  const [copiedJson, setCopiedJson] = useState<boolean>(false);
  const [decisionAnchorPt, setDecisionAnchorPt] = useState<{ x: number; y: number } | null>(null);
  const [mapSize, setMapSize] = useState<{ width: number; height: number }>({ width: 680, height: 420 });

  const activeCentres = calibrateMode ? calibratedCentres : centres;

  const centreByNo = useMemo(
    () => new Map(activeCentres.map((c) => [c.no, c])),
    [activeCentres],
  );

  const siteByDisplayId = useMemo(
    () => new Map(sites.map((row) => [row.site.displayId, row])),
    [sites],
  );

  const selectedCentre = useMemo(() => {
    if (!selectedSiteId) return null;
    const base = findCentreForSiteId(selectedSiteId);
    return base ? centreByNo.get(base.no) ?? base : null;
  }, [selectedSiteId, centreByNo]);

  const hostedRowsForSelected = useMemo(() => {
    if (!selectedCentre) return [];
    return selectedCentre.siteIds
      .map((did) => siteByDisplayId.get(did))
      .filter((r): r is EnclaveRuntimeRow => Boolean(r));
  }, [selectedCentre, siteByDisplayId]);

  const targetCentre = useMemo(() => {
    const base = findCentreForSiteId(scenario.targetSiteId);
    const no = base ? base.no : 0;
    return centreByNo.get(no) ?? activeCentres[0];
  }, [scenario.targetSiteId, centreByNo, activeCentres]);

  const targetRow = useMemo(
    () => sites.find((r) => r.site.id === scenario.targetSiteId) ?? null,
    [sites, scenario.targetSiteId],
  );

  // Shortest graph path between hub (0) and scenario's multi-hop corridor centre
  const activeGraphPathNos = useMemo(() => {
    const rawTargetNo = targetCentre?.no ?? 0;
    const routeTargetNo = rawTargetNo === 0 ? SCENARIO_CORRIDOR_CENTRE[scenario.id] : rawTargetNo;
    const p = pathTo(0, routeTargetNo);
    return p.length >= 2 ? p : [0, routeTargetNo];
  }, [targetCentre, scenario.id]);

  const activePathEdgeSet = useMemo(() => {
    const s = new Set<string>();
    for (let i = 0; i < activeGraphPathNos.length - 1; i++) {
      const a = Math.min(activeGraphPathNos[i], activeGraphPathNos[i + 1]);
      const b = Math.max(activeGraphPathNos[i], activeGraphPathNos[i + 1]);
      s.add(`${a}-${b}`);
    }
    return s;
  }, [activeGraphPathNos]);

  // 1. Imperative Leaflet map mount, CARTO basemap, ResizeObserver, tileerror fallback
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    if (typeof navigator !== 'undefined' && navigator.onLine === false) {
      onAutoFallbackOffline('Offline: showing schematic map');
      return;
    }

    tileErrorsRef.current = 0;
    const map = L.map(el, {
      center: [20.935, 77.755],
      zoom: 12,
      zoomControl: true,
      attributionControl: true,
      fadeAnimation: !prefersReducedMotion,
      zoomAnimation: !prefersReducedMotion,
    });

    map.zoomControl.setPosition('topleft');
    L.control.scale({ position: 'bottomleft', imperial: false }).addTo(map);

    const tileLayer = L.tileLayer(OSM_TILE_URL, {
      maxZoom: 19,
      attribution: '&copy; OpenStreetMap contributors',
    });

    let fellBack = false;
    tileLayer.on('tileerror', () => {
      tileErrorsRef.current += 1;
      if (!fellBack && tileErrorsRef.current > 6) {
        fellBack = true;
        onAutoFallbackOffline('Offline: showing schematic map');
      }
    });

    tileLayer.addTo(map);

    const linksLayer = L.layerGroup().addTo(map);
    const privacyLayer = L.layerGroup().addTo(map);
    const routeLayer = L.layerGroup().addTo(map);
    const markersLayer = L.layerGroup().addTo(map);
    const packetLayer = L.layerGroup().addTo(map);

    mapRef.current = map;
    linksLayerRef.current = linksLayer;
    privacyLayerRef.current = privacyLayer;
    routeLayerRef.current = routeLayer;
    markersLayerRef.current = markersLayer;
    packetLayerRef.current = packetLayer;

    const fitActiveBounds = (animate: boolean) => {
      const targetList = cityView ? activeCentres.filter((c) => c.no <= 8) : activeCentres;
      const bounds = L.latLngBounds(targetList.map((c) => [c.lat, c.lng] as [number, number]));
      map.fitBounds(bounds, {
        padding: cityView ? [44, 44] : [36, 36],
        maxZoom: cityView ? 14 : 12,
        animate,
      });
    };

    fitActiveBounds(false);

    const handleOffline = () => {
      if (!fellBack) {
        fellBack = true;
        onAutoFallbackOffline('Offline: showing schematic map');
      }
    };
    window.addEventListener('offline', handleOffline);

    let initialSizedFit = false;
    const ro =
      typeof ResizeObserver !== 'undefined'
        ? new ResizeObserver(() => {
            const rect = el.getBoundingClientRect();
            const w = Math.round(rect.width);
            const h = Math.round(rect.height);
            setMapSize({
              width: Math.max(320, w),
              height: Math.max(240, h),
            });
            map.invalidateSize({ animate: false });
            if (!initialSizedFit && w > 240 && h > 160) {
              initialSizedFit = true;
              fitActiveBounds(false);
            }
          })
        : null;
    ro?.observe(el);

    return () => {
      window.removeEventListener('offline', handleOffline);
      ro?.disconnect();
      map.remove();
      mapRef.current = null;
      linksLayerRef.current = null;
      privacyLayerRef.current = null;
      routeLayerRef.current = null;
      markersLayerRef.current = null;
      packetLayerRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [prefersReducedMotion]);

  // 2. Sync City vs District toggle (manual or auto)
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    map.invalidateSize({ animate: false });
    const subset = cityView ? activeCentres.filter((c) => c.no <= 8) : activeCentres;
    const bounds = L.latLngBounds(subset.map((c) => [c.lat, c.lng] as [number, number]));
    map.fitBounds(bounds, {
      padding: cityView ? [44, 44] : [36, 36],
      maxZoom: cityView ? 14 : 12,
      animate: !prefersReducedMotion,
      duration: prefersReducedMotion ? 0 : 0.8,
    });
  }, [cityView, prefersReducedMotion, activeCentres]);

  // 3. M3.4 Scenario auto-zoom + Restart reset (~0.8s, none under reduced motion)
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    map.invalidateSize({ animate: false });
    const animOpts = {
      animate: !prefersReducedMotion,
      duration: prefersReducedMotion ? 0 : 0.8,
    };

    if (scenario.id === 'civic_congestion') {
      const subset = activeCentres.filter((c) => c.no <= 6);
      const b = L.latLngBounds(subset.map((c) => [c.lat, c.lng] as [number, number]));
      map.fitBounds(b, { padding: [46, 46], maxZoom: 14, ...animOpts });
    } else if (scenario.id === 'industrial_wear') {
      const pathPts = activeGraphPathNos
        .map((no) => centreByNo.get(no))
        .filter((c): c is AmravatiCentre => Boolean(c));
      if (pathPts.length >= 2) {
        const b = L.latLngBounds(pathPts.map((c) => [c.lat, c.lng] as [number, number]));
        map.fitBounds(b, { padding: [55, 55], maxZoom: 14, ...animOpts });
      }
    } else {
      const b = L.latLngBounds(activeCentres.map((c) => [c.lat, c.lng] as [number, number]));
      map.fitBounds(b, { padding: [36, 36], maxZoom: 12, ...animOpts });
    }
  }, [scenario.id, restartEpoch, prefersReducedMotion, centreByNo, activeCentres, targetCentre.no, activeGraphPathNos]);

  // 4. Selection sync: pan/fly when row selected in Edge Fleet table
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !selectedCentre) {
      prevSelectedCentreNoRef.current = null;
      return;
    }
    if (prevSelectedCentreNoRef.current === selectedCentre.no) return;
    prevSelectedCentreNoRef.current = selectedCentre.no;
    const targetZoom = Math.max(map.getZoom(), cityView ? 13 : 11);
    map.flyTo([selectedCentre.lat, selectedCentre.lng], targetZoom, {
      animate: !prefersReducedMotion,
      duration: prefersReducedMotion ? 0 : 0.7,
    });
  }, [selectedCentre, cityView, prefersReducedMotion]);

  // 5. M3.3 Keep anchored Step 5 decision card synced to target marker pixel coordinates
  useEffect(() => {
    const map = mapRef.current;
    if (!map || cycle.step !== 5 || !targetCentre) {
      setDecisionAnchorPt(null);
      return;
    }

    const updatePt = () => {
      const pt = map.latLngToContainerPoint([targetCentre.lat, targetCentre.lng]);
      setDecisionAnchorPt({ x: pt.x, y: pt.y });
    };

    updatePt();
    map.on('move zoom moveend zoomend resize', updatePt);
    return () => {
      map.off('move zoom moveend zoomend resize', updatePt);
    };
  }, [cycle.step, targetCentre]);

  // 6. Render base links & km midpoint pills (with M3.2 Network cut on affected path)
  useEffect(() => {
    const layer = linksLayerRef.current;
    if (!layer) return;
    layer.clearLayers();

    for (const edge of AMRAVATI_EDGES) {
      const ca = centreByNo.get(edge.a);
      const cb = centreByNo.get(edge.b);
      if (!ca || !cb) continue;

      const edgeKey = `${Math.min(edge.a, edge.b)}-${Math.max(edge.a, edge.b)}`;
      const isAffectedPath = activePathEdgeSet.has(edgeKey);
      const isCut = networkCut && isAffectedPath;

      const line = L.polyline(
        [
          [ca.lat, ca.lng],
          [cb.lat, cb.lng],
        ],
        {
          color: isCut ? '#64748B' : networkCut ? '#334155' : '#24466B',
          weight: isCut ? 2.6 : 2.2,
          opacity: networkCut ? 0.65 : 0.82,
          dashArray: networkCut ? '6 6' : undefined,
        },
      );
      const labelKm = `${edge.estimated ? '~' : ''}${edge.km.toFixed(1).replace(/\.0$/, '')}`;
      const tooltipText = `${edge.km} km (road${edge.estimated ? ', approx' : ''})`;
      line.bindTooltip(tooltipText, { sticky: true });
      line.addTo(layer);

      const midLat = (ca.lat + cb.lat) / 2;
      const midLng = (ca.lng + cb.lng) / 2;
      const pillIcon = L.divIcon({
        className: '',
        iconSize: [0, 0],
        iconAnchor: [0, 0],
        html: `<div class="${styles.leafletKmPill}" title="${tooltipText}">${labelKm}</div>`,
      });
      const midMarker = L.marker([midLat, midLng], { icon: pillIcon, keyboard: false });
      midMarker.bindTooltip(tooltipText, { direction: 'top', offset: [0, -8] });
      midMarker.addTo(layer);
    }
  }, [centreByNo, networkCut, activePathEdgeSet]);

  // 7. M3.2 Privacy view: dashed 140m "trust boundary" circles around nodes
  useEffect(() => {
    const layer = privacyLayerRef.current;
    if (!layer) return;
    layer.clearLayers();
    if (!privacyView) return;

    for (const c of activeCentres) {
      const circle = L.circle([c.lat, c.lng], {
        radius: 140,
        color: '#A855F7',
        weight: 1.5,
        dashArray: '4 4',
        fillColor: '#A855F7',
        fillOpacity: 0.05,
        interactive: false,
      });
      if (c.no === targetCentre.no) {
        circle.bindTooltip('trust boundary', {
          permanent: true,
          direction: 'top',
          offset: [0, -14],
          className: styles.leafletTrustTooltip,
        });
      }
      circle.addTo(layer);
    }
  }, [privacyView, activeCentres, targetCentre.no]);

  // 8. M3.1 Highlight active multi-hop route & animate packets via requestAnimationFrame along graph path
  useEffect(() => {
    const routeLayer = routeLayerRef.current;
    const packetLayer = packetLayerRef.current;
    if (!routeLayer || !packetLayer) return;

    routeLayer.clearLayers();
    packetLayer.clearLayers();

    const pathPts = activeGraphPathNos
      .map((no) => centreByNo.get(no))
      .filter((c): c is AmravatiCentre => Boolean(c))
      .map((c) => [c.lat, c.lng] as [number, number]);

    if (pathPts.length < 2) return;

    const isLearnStep = cycle.step === 3 || cycle.step === 4; // Masked updates node -> hub
    const isGlobalStep = cycle.step === 4; // Global model hub -> node
    const isActuatorStep = cycle.step === 6 && cycle.actedInCycle;
    const isRawOnlyStep = privacyView || cycle.step === 1 || cycle.step === 2;

    // Raw local telemetry pulse ring strictly around target node (never along road links)
    if (isRawOnlyStep && targetCentre) {
      L.circleMarker([targetCentre.lat, targetCentre.lng], {
        radius: 22,
        color: '#94A3B8',
        weight: 2,
        dashArray: '3 4',
        fillOpacity: 0,
        interactive: false,
      }).addTo(routeLayer);
    }

    if (networkCut) return;

    const animateActive = !prefersReducedMotion;
    let rafId = 0;

    // Helper: draw highlighted path and optionally animate a travelling circleMarker
    const runners: Array<{ pts: Array<[number, number]>; marker: L.CircleMarker; speed: number; offset: number }> = [];

    if (isLearnStep) {
      const revPts = [...pathPts].reverse(); // node -> hub
      L.polyline(revPts, {
        color: '#A855F7',
        weight: 3.2,
        opacity: 0.88,
        interactive: false,
      }).addTo(routeLayer);

      if (animateActive) {
        const m1 = L.circleMarker(revPts[0], {
          radius: 5.5,
          color: '#E9D5FF',
          weight: 1.5,
          fillColor: '#A855F7',
          fillOpacity: 1,
          interactive: false,
        }).addTo(packetLayer);
        runners.push({ pts: revPts, marker: m1, speed: 0.42, offset: 0 });
      }
    }

    if (isGlobalStep) {
      L.polyline(pathPts, {
        color: '#14B8A6',
        weight: 2.8,
        dashArray: '6 8',
        opacity: 0.9,
        interactive: false,
      }).addTo(routeLayer);

      if (animateActive) {
        const m2 = L.circleMarker(pathPts[0], {
          radius: 5.5,
          color: '#CCFBF1',
          weight: 1.5,
          fillColor: '#14B8A6',
          fillOpacity: 1,
          interactive: false,
        }).addTo(packetLayer);
        runners.push({ pts: pathPts, marker: m2, speed: 0.48, offset: 0.5 });
      }
    }

    if (isActuatorStep) {
      L.polyline(pathPts, {
        color: '#F59E0B',
        weight: 3.6,
        opacity: 0.92,
        interactive: false,
      }).addTo(routeLayer);

      if (animateActive) {
        const m3 = L.circleMarker(pathPts[0], {
          radius: 6.5,
          color: '#FEF3C7',
          weight: 1.8,
          fillColor: '#F59E0B',
          fillOpacity: 1,
          interactive: false,
        }).addTo(packetLayer);
        runners.push({ pts: pathPts, marker: m3, speed: 0.58, offset: 0 });
      }
    }

    if (runners.length > 0 && typeof requestAnimationFrame === 'function') {
      const start = performance.now();
      const tick = (now: number) => {
        const elapsedSec = (now - start) / 1000;
        for (const r of runners) {
          const t = (elapsedSec * r.speed + r.offset) % 1;
          r.marker.setLatLng(interpolateLatLngs(r.pts, t));
        }
        rafId = requestAnimationFrame(tick);
      };
      rafId = requestAnimationFrame(tick);
    }

    return () => {
      if (rafId) cancelAnimationFrame(rafId);
      routeLayer.clearLayers();
      packetLayer.clearLayers();
    };
  }, [
    activeGraphPathNos,
    centreByNo,
    cycle.step,
    cycle.actedInCycle,
    networkCut,
    privacyView,
    prefersReducedMotion,
    targetCentre,
  ]);

  // 9. Render numbered divIcon markers (plus optional ?calibrate=1 dragging & Step 6 metric badge)
  useEffect(() => {
    const layer = markersLayerRef.current;
    if (!layer) return;
    layer.clearLayers();

    for (const c of activeCentres) {
      const hostedRows = c.siteIds
        .map((did) => siteByDisplayId.get(did))
        .filter((r): r is EnclaveRuntimeRow => Boolean(r));
      const isHub = c.kind === 'hub';
      const hasAlert = hostedRows.some((r) => r.alertActive);
      const isTargetCentre = c.no === targetCentre.no;
      const isOffline =
        !isHub &&
        hostedRows.length > 0 &&
        hostedRows.every((r) => r.peerOffline || (r.status === 'offline_buffered' && r.site.id !== scenario.targetSiteId));
      const isSelected = selectedCentre?.no === c.no;
      const laneColor = LANE_COLORS[c.lane] ?? '#38BDF8';

      const pillAlwaysVisible = cityView || isDistrictTownOrHub(c) || isSelected || hasAlert;
      const pillClasses = pillAlwaysVisible
        ? styles.leafletNamePill
        : `${styles.leafletNamePill} ${styles.leafletDistrictHoverPill}`;

      const circleClasses = [
        styles.leafletCircle,
        isHub ? styles.leafletCircleHub : '',
        isSelected ? styles.leafletCircleSelected : '',
        isOffline ? styles.leafletCircleOffline : '',
      ]
        .filter(Boolean)
        .join(' ');

      const pulseHtml = hasAlert ? `<span class="${styles.leafletPulseHalo}"></span>` : '';
      const strikeHtml = isOffline ? `<span class="${styles.leafletOfflineStrike}"></span>` : '';
      const bufferCount = hostedRows.reduce((acc, r) => acc + r.bufferDepth, 0);
      const bufferBadge =
        (networkCut || draining) && bufferCount > 0 && !isHub
          ? `<div class="${styles.leafletBufferChip}">q:${bufferCount}</div>`
          : '';
      const actedBadge =
        cycle.step === 6 && cycle.actedInCycle && isTargetCentre && targetRow
          ? `<div class="${styles.leafletActedChip}">${targetRow.liveMetricValue}</div>`
          : '';
      const pillText = `${c.no} · ${c.name}`;

      const icon = L.divIcon({
        className: '',
        iconSize: [0, 0],
        iconAnchor: [0, 0],
        html: `
          <div class="${styles.leafletMarkerWrap}" style="--lane-color: ${laneColor};">
            <div class="${circleClasses}">
              ${pulseHtml}
              <span>${c.no}</span>
              ${strikeHtml}
            </div>
            <div class="${pillClasses}">${pillText}</div>
            ${bufferBadge}
            ${actedBadge}
          </div>
        `,
      });

      const marker = L.marker([c.lat, c.lng], {
        icon,
        draggable: calibrateMode,
        zIndexOffset: isHub ? 500 : isSelected ? 400 : hasAlert ? 300 : 100,
      });

      marker.on('click', () => {
        const primaryRow = hostedRows[0];
        if (!primaryRow) return;
        const alreadySameCentre =
          selectedSiteIdRef.current !== null &&
          c.siteIds.some((did) => siteByDisplayId.get(did)?.site.id === selectedSiteIdRef.current);
        prevSelectedCentreNoRef.current = c.no;
        onSelectSiteRef.current(alreadySameCentre ? null : primaryRow.site.id);
      });

      if (calibrateMode) {
        marker.on('dragend', () => {
          const pos = marker.getLatLng();
          setCalibratedCentres((prev) =>
            prev.map((item) =>
              item.no === c.no
                ? { ...item, lat: Number(pos.lat.toFixed(6)), lng: Number(pos.lng.toFixed(6)) }
                : item,
            ),
          );
        });
      }

      marker.addTo(layer);
    }
  }, [
    activeCentres,
    siteByDisplayId,
    selectedCentre,
    cityView,
    scenario.targetSiteId,
    targetCentre.no,
    targetRow,
    cycle.step,
    cycle.actedInCycle,
    networkCut,
    draining,
    calibrateMode,
  ]);

  const canApprove = canApproveOrExecuteDecision(session, scenario.vertical, scenario.targetSiteId);

  const decisionCardStyle = useMemo(() => {
    if (!decisionAnchorPt) return { left: 16, top: 16, width: 268 };
    const cardW = 268;
    const cardH = 186;
    const placeRight = decisionAnchorPt.x + 24 + cardW <= mapSize.width - 10;
    const rawLeft = placeRight ? decisionAnchorPt.x + 22 : decisionAnchorPt.x - cardW - 22;
    const left = Math.max(10, Math.min(mapSize.width - cardW - 10, rawLeft));
    const top = Math.max(10, Math.min(mapSize.height - cardH - 10, decisionAnchorPt.y - 54));
    return { left, top, width: cardW };
  }, [decisionAnchorPt, mapSize]);

  const handleCopyCalibratedJson = () => {
    const payload = JSON.stringify({ centres: calibratedCentres }, null, 2);
    if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
      void navigator.clipboard.writeText(payload).then(() => {
        setCopiedJson(true);
        setTimeout(() => setCopiedJson(false), 1800);
      });
    }
  };

  return (
    <div className="relative h-full min-h-0 rounded-xl border border-[#162C4A] bg-[#07111F] p-2.5 flex flex-col overflow-hidden">
      {/* Map Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 pb-1.5 shrink-0 z-10">
        <div className="flex flex-wrap items-center gap-2.5 text-[11px]">
          <span className="text-white font-semibold tracking-wide">
            {cityView ? 'Amravati City Road Network' : 'Amravati District Road Network'}
          </span>
          <span className={`${styles.mono} text-slate-400`}>
            13 Centres · {AMRAVATI_EDGES.length} Links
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
          {calibrateMode && (
            <button
              type="button"
              onClick={handleCopyCalibratedJson}
              className={`${styles.mono} inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-[10.5px] border border-[#F59E0B] bg-[#F59E0B]/15 text-amber-200 hover:bg-[#F59E0B]/25`}
            >
              <Copy className="w-3 h-3" />
              <span>{copiedJson ? 'Copied sites JSON!' : 'Copy sites JSON'}</span>
            </button>
          )}

          {/* Real map | Schematic Segmented Control */}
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

      {/* Map Host Canvas */}
      <div className="relative flex-1 min-h-0 w-full overflow-hidden rounded-lg bg-[#040912] border border-[#12243B]">
        <div ref={containerRef} className={styles.leafletHost} />

        {/* Privacy comparison overlay */}
        {privacyView && (
          <div className="absolute top-2 left-12 space-y-1.5 z-[600] max-w-sm pointer-events-none">
            <div className={`${styles.mono} px-2.5 py-1 rounded bg-[#050C16]/95 border border-[#A855F7]/50 text-[10px] text-[#D8B4FE]`}>
              Trust boundary active · raw packets stay inside boundary
            </div>
            <div
              title={privacyComparison.assumptionTooltip}
              className="p-2.5 rounded-lg bg-[#050C16]/95 border border-[#1E3A5F] shadow-xl text-xs space-y-1 pointer-events-auto"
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

        {/* M3.3 Anchored Step 5 Decision Card on the Leaflet Marker */}
        {cycle.step === 5 && decisionAnchorPt && (
          <div
            data-testid="map-decision-card"
            style={decisionCardStyle}
            className="absolute rounded-lg border border-[#F59E0B]/75 bg-[#050C16]/95 p-2.5 shadow-2xl space-y-1.5 z-[620]"
          >
            <div className="flex items-center justify-between gap-2">
              <span className={`${styles.mono} text-[10px] uppercase font-bold text-[#F59E0B]`}>
                Decision · {scenario.targetDisplayId}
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

        {/* Selected Centre & Hosted AMR-* Sites Popover */}
        {selectedCentre && (
          <div className={`${styles.mono} absolute top-2 right-2 w-72 rounded-lg border border-[#1E3A5F] bg-[#050C16]/95 p-3 shadow-xl text-xs space-y-2 z-[650]`}>
            <div className="flex items-start justify-between gap-2">
              <div>
                <div className="font-bold text-white">
                  {selectedCentre.no} · {selectedCentre.name}
                </div>
                <div className="text-[11px] text-slate-300 font-sans">
                  Hosts: {selectedCentre.siteIds.join(', ')}
                </div>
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

            <div className="space-y-1.5 max-h-48 overflow-y-auto pr-0.5">
              {hostedRowsForSelected.map((row) => (
                <div key={row.site.id} className="pt-1.5 border-t border-[#14253B] space-y-0.5 text-[11px]">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-[#14B8A6]">{row.site.displayId}</span>
                    <span className={row.status === 'offline_buffered' ? 'text-amber-300' : 'text-teal-300'}>
                      {row.status}
                    </span>
                  </div>
                  <div className="flex justify-between gap-2">
                    <span className="text-slate-400">Telemetry</span>
                    <span className="text-white text-right truncate max-w-[160px]">{row.liveMetricValue}</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-400">Inference / Alert</span>
                    <span className="text-white">
                      {row.inferenceMs.toFixed(3)} / {row.sensorToAlertMs.toFixed(2)} ms
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-400">Buffer · Score</span>
                    <span className="text-amber-300">
                      q:{row.bufferDepth} · {(row.lastScore * 100).toFixed(0)}%
                    </span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>

      {/* Separated Legend (Lanes + Graph Packets) */}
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
              <svg width="14" height="8" aria-hidden="true">
                <line x1="1" y1="4" x2="13" y2="4" stroke="#94A3B8" strokeWidth="2" strokeDasharray="2 2" />
              </svg>
              Raw local
            </span>
            <span className="inline-flex items-center gap-1">
              <svg width="14" height="8" aria-hidden="true">
                <line x1="1" y1="4" x2="13" y2="4" stroke="#A855F7" strokeWidth="2" />
              </svg>
              Masked Δ
            </span>
            <span className="inline-flex items-center gap-1">
              <svg width="14" height="10" aria-hidden="true">
                <polyline points="2,2 6,5 2,8" fill="none" stroke="#14B8A6" strokeWidth="1.6" />
                <polyline points="7,2 11,5 7,8" fill="none" stroke="#14B8A6" strokeWidth="1.6" />
              </svg>
              Global
            </span>
            <span className="inline-flex items-center gap-1">
              <svg width="10" height="10" aria-hidden="true">
                <circle cx="5" cy="5" r="3.5" fill="#F59E0B" />
              </svg>
              Actuator
            </span>
          </div>
        </div>

        <span className={`${styles.mono} text-[10px] text-slate-400`}>
          All telemetry simulated · Graph shortest-path km
        </span>
      </div>
    </div>
  );
};
