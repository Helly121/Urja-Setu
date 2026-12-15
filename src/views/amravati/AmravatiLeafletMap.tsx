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
import {
  clusterCentresInScreenSpace,
  selectNonOverlappingLabels,
  type LabelCandidate,
  type ScreenPoint,
  type ScreenRect,
} from './mapLayout';
import type { CycleState, EnclaveRuntimeRow } from './useAmravatiData';
import type { ScenarioId, ScenarioSpec } from './amravatiSites';
import styles from './Amravati.module.css';

// All tunable visual refinement constants in one block (Rule 7)
export const MAP_VISUAL_CONFIG = {
  districtBoundsPaddingPx: 20,
  cityBoundsPaddingPx: 48,
  minZoomBelowFit: 1,
  maxBoundsExpandDeg: 0.8,
  outsideDimOpacity: 0.35,
  outsideDimPaneZIndex: 250,
  boundaryPaneZIndex: 350,
  linksPaneZIndex: 380,
  boundaryGlowWeightPx: 8,
  boundaryGlowOpacity: 0.25,
  boundaryStrokeWeightPx: 3,
  boundaryStrokeOpacity: 0.95,
  boundaryFillOpacity: 0.1,
  boundaryAccentColor: '#38BDF8',
  boundaryStrokeColor: '#7DD3FC',
  districtLabelFadeZoom: 11,
  districtLabelOpacity: 0.55,
  cityClusterThresholdZoom: 11,
  kmLabelThresholdZoom: 12,
  markerSizeDistrictPx: 12,
  markerSizeDistrictHubPx: 16,
  markerSizeCityPx: 22,
  markerSizeCityHubPx: 28,
  markerDistrictOutlinePx: 1.5,
  clusterRadiusPx: 26,
  clusterBadgeSizePx: 24,
  clusterDebounceMs: 120,
  linkWeightPx: 1.5,
  linkOpacity: 0.5,
  labelFontPx: 11,
  labelMaxWidthPx: 140,
  districtPriorityNos: [0, 6, 9, 10, 11] as number[],
} as const;

interface PrivacyComparisonStats {
  centralizedMb: number;
  maskedUpdatesKb: number;
  edgeNodeCount: number;
  readingsPerNode: number;
  bytesPerReading: number;
  assumptionTooltip: string;
}

export type MapMode = 'real' | 'schematic';
export type BasemapTheme = 'dark' | 'light';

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
  onSetCityView?: (city: boolean) => void;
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

// Keyless OpenStreetMap tiles (CARTO basemaps.cartocdn.com requires an API key in this environment)
const OSM_TILE_URL = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';

const FALLBACK_AMRAVATI_GEOJSON: GeoJSON.Feature<GeoJSON.Polygon> = {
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

const SCENARIO_CORRIDOR_CENTRE: Record<ScenarioId, number> = {
  energy_tamper: 6,
  industrial_wear: 7,
  civic_congestion: 2,
};

function extractDistrictOuterRingsLatLng(feature: GeoJSON.Feature): Array<Array<[number, number]>> {
  const geom = feature.geometry;
  if (!geom) return [];
  if (geom.type === 'Polygon') {
    const outer = geom.coordinates[0] ?? [];
    return [outer.map(([lng, lat]) => [lat, lng] as [number, number])];
  }
  if (geom.type === 'MultiPolygon') {
    return geom.coordinates
      .map((poly) => (poly[0] ?? []).map(([lng, lat]) => [lat, lng] as [number, number]))
      .filter((ring) => ring.length > 0);
  }
  return [];
}

function computeCentroidLatLng(rings: Array<Array<[number, number]>>): [number, number] {
  const pts = rings[0] ?? [];
  if (pts.length === 0) return [21.08, 77.66];
  let sumLat = 0;
  let sumLng = 0;
  for (const [lat, lng] of pts) {
    sumLat += lat;
    sumLng += lng;
  }
  return [sumLat / pts.length, sumLng / pts.length];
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
  onSetCityView,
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
  const dimLayerRef = useRef<L.LayerGroup | null>(null);
  const boundaryLayerRef = useRef<L.LayerGroup | null>(null);
  const districtLabelLayerRef = useRef<L.LayerGroup | null>(null);
  const linksLayerRef = useRef<L.LayerGroup | null>(null);
  const privacyLayerRef = useRef<L.LayerGroup | null>(null);
  const routeLayerRef = useRef<L.LayerGroup | null>(null);
  const markersLayerRef = useRef<L.LayerGroup | null>(null);
  const packetLayerRef = useRef<L.LayerGroup | null>(null);

  // V2.6 persistent Leaflet pools (avoid destroying/recreating markers & edges on every update)
  const nodeMarkerPoolRef = useRef<Map<number, L.Marker>>(new Map());
  const clusterMarkerPoolRef = useRef<Map<string, L.Marker>>(new Map());
  const linkPolylinePoolRef = useRef<Map<string, L.Polyline>>(new Map());
  const kmPillPoolRef = useRef<Map<string, L.Marker>>(new Map());

  const onSelectSiteRef = useRef(onSelectSite);
  const onSetCityViewRef = useRef(onSetCityView);
  const onToggleCityViewRef = useRef(onToggleCityView);
  const cityViewRef = useRef(cityView);
  const selectedSiteIdRef = useRef(selectedSiteId);
  const prevSelectedCentreNoRef = useRef<number | null>(null);
  const userInteractedRef = useRef<boolean>(false);
  const tileErrorsRef = useRef<number>(0);

  onSelectSiteRef.current = onSelectSite;
  onSetCityViewRef.current = onSetCityView;
  onToggleCityViewRef.current = onToggleCityView;
  cityViewRef.current = cityView;
  selectedSiteIdRef.current = selectedSiteId;

  const calibrateMode = useMemo(() => isCalibrationEnabled(), []);
  const [calibratedCentres, setCalibratedCentres] = useState<AmravatiCentre[]>(() => centres);
  const [copiedJson, setCopiedJson] = useState<boolean>(false);
  const [decisionAnchorPt, setDecisionAnchorPt] = useState<{ x: number; y: number } | null>(null);
  const [mapSize, setMapSize] = useState<{ width: number; height: number }>({ width: 680, height: 420 });
  const [amravatiGeoJson, setAmravatiGeoJson] = useState<GeoJSON.Feature>(FALLBACK_AMRAVATI_GEOJSON);
  const [highlightDistrict, setHighlightDistrict] = useState<boolean>(true);
  const [basemapTheme, setBasemapTheme] = useState<BasemapTheme>('dark');
  const [currentZoom, setCurrentZoom] = useState<number>(10);
  const [hoveredCentreNo, setHoveredCentreNo] = useState<number | null>(null);
  const [layoutTick, setLayoutTick] = useState<number>(0);

  const activeCentres = calibrateMode ? calibratedCentres : centres;

  // Load real Amravati district polygon locally
  useEffect(() => {
    let active = true;
    fetch('/geo/districts/maharashtra.json')
      .then((r) => (r.ok ? r.json() : null))
      .then((fc: { features?: Array<GeoJSON.Feature & { properties?: Record<string, string> }> } | null) => {
        if (!active || !fc?.features) return;
        const found = fc.features.find(
          (f) => String(f.properties?.name || '').toLowerCase() === 'amravati',
        );
        if (found) setAmravatiGeoJson(found);
      })
      .catch(() => {
        // fallback remains active
      });
    return () => {
      active = false;
    };
  }, []);

  const districtOuterRings = useMemo(
    () => extractDistrictOuterRingsLatLng(amravatiGeoJson),
    [amravatiGeoJson],
  );

  const districtBounds = useMemo(() => {
    if (districtOuterRings.length === 0) {
      return L.latLngBounds([20.72, 77.05], [21.52, 78.32]);
    }
    return L.latLngBounds(districtOuterRings.flat());
  }, [districtOuterRings]);

  const districtCentroid = useMemo(
    () => computeCentroidLatLng(districtOuterRings),
    [districtOuterRings],
  );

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

  const fitDistrictToView = (map: L.Map, bounds: L.LatLngBounds, animate: boolean) => {
    map.fitBounds(bounds, {
      padding: [MAP_VISUAL_CONFIG.districtBoundsPaddingPx, MAP_VISUAL_CONFIG.districtBoundsPaddingPx],
      animate,
      duration: animate ? 0.65 : 0,
    });
    const fittedZoom = map.getZoom();
    map.setMinZoom(Math.max(1, fittedZoom - MAP_VISUAL_CONFIG.minZoomBelowFit));
    const maxB = L.latLngBounds(
      [
        bounds.getSouth() - MAP_VISUAL_CONFIG.maxBoundsExpandDeg,
        bounds.getWest() - MAP_VISUAL_CONFIG.maxBoundsExpandDeg,
      ],
      [
        bounds.getNorth() + MAP_VISUAL_CONFIG.maxBoundsExpandDeg,
        bounds.getEast() + MAP_VISUAL_CONFIG.maxBoundsExpandDeg,
      ],
    );
    map.setMaxBounds(maxB);
    setCurrentZoom(fittedZoom);
  };

  // 1. Imperative Leaflet map mount, custom panes, debounced cluster/declutter trigger, ResizeObserver
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    if (typeof navigator !== 'undefined' && navigator.onLine === false) {
      onAutoFallbackOffline('Offline: showing schematic map');
      return;
    }

    tileErrorsRef.current = 0;
    userInteractedRef.current = false;

    const map = L.map(el, {
      center: [21.08, 77.66],
      zoom: 10,
      zoomControl: true,
      attributionControl: true,
      maxBoundsViscosity: 0.85,
      fadeAnimation: !prefersReducedMotion,
      zoomAnimation: !prefersReducedMotion,
    });

    map.zoomControl.setPosition('topleft');
    L.control.scale({ position: 'bottomleft', imperial: false }).addTo(map);

    const dimPane = map.createPane('outside-dim-pane');
    dimPane.style.zIndex = String(MAP_VISUAL_CONFIG.outsideDimPaneZIndex);
    dimPane.style.pointerEvents = 'none';

    const boundaryPane = map.createPane('district-boundary-pane');
    boundaryPane.style.zIndex = String(MAP_VISUAL_CONFIG.boundaryPaneZIndex);
    boundaryPane.style.pointerEvents = 'none';

    const linksPane = map.createPane('network-links-pane');
    linksPane.style.zIndex = String(MAP_VISUAL_CONFIG.linksPaneZIndex);

    map.on('dragstart', () => {
      userInteractedRef.current = true;
    });

    // V2.2 Debounced (~120 ms) clustering & label collision recompute on zoomend / moveend
    let clusterTimer: ReturnType<typeof setTimeout> | null = null;
    const scheduleDeclutter = () => {
      setCurrentZoom(map.getZoom());
      if (clusterTimer) clearTimeout(clusterTimer);
      clusterTimer = setTimeout(() => {
        setLayoutTick((t) => t + 1);
      }, MAP_VISUAL_CONFIG.clusterDebounceMs);
    };
    map.on('zoomend moveend', scheduleDeclutter);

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

    const dimLayer = L.layerGroup().addTo(map);
    const boundaryLayer = L.layerGroup().addTo(map);
    const districtLabelLayer = L.layerGroup().addTo(map);
    const linksLayer = L.layerGroup().addTo(map);
    const privacyLayer = L.layerGroup().addTo(map);
    const routeLayer = L.layerGroup().addTo(map);
    const markersLayer = L.layerGroup().addTo(map);
    const packetLayer = L.layerGroup().addTo(map);

    mapRef.current = map;
    dimLayerRef.current = dimLayer;
    boundaryLayerRef.current = boundaryLayer;
    districtLabelLayerRef.current = districtLabelLayer;
    linksLayerRef.current = linksLayer;
    privacyLayerRef.current = privacyLayer;
    routeLayerRef.current = routeLayer;
    markersLayerRef.current = markersLayer;
    packetLayerRef.current = packetLayer;

    fitDistrictToView(map, districtBounds, false);
    setLayoutTick((t) => t + 1);

    const handleOffline = () => {
      if (!fellBack) {
        fellBack = true;
        onAutoFallbackOffline('Offline: showing schematic map');
      }
    };
    window.addEventListener('offline', handleOffline);

    let lastFitW = 0;
    let lastFitH = 0;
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
            if (
              !userInteractedRef.current &&
              !cityViewRef.current &&
              w > 240 &&
              h > 160 &&
              (Math.abs(w - lastFitW) > 24 || Math.abs(h - lastFitH) > 24)
            ) {
              lastFitW = w;
              lastFitH = h;
              fitDistrictToView(map, districtBounds, false);
            }
            setLayoutTick((t) => t + 1);
          })
        : null;
    ro?.observe(el);

    const nodePool = nodeMarkerPoolRef.current;
    const clusterPool = clusterMarkerPoolRef.current;
    const linkPool = linkPolylinePoolRef.current;
    const kmPool = kmPillPoolRef.current;

    return () => {
      if (clusterTimer) clearTimeout(clusterTimer);
      window.removeEventListener('offline', handleOffline);
      ro?.disconnect();
      map.off('zoomend moveend', scheduleDeclutter);
      nodePool.clear();
      clusterPool.clear();
      linkPool.clear();
      kmPool.clear();
      map.remove();
      mapRef.current = null;
      dimLayerRef.current = null;
      boundaryLayerRef.current = null;
      districtLabelLayerRef.current = null;
      linksLayerRef.current = null;
      privacyLayerRef.current = null;
      routeLayerRef.current = null;
      markersLayerRef.current = null;
      packetLayerRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [prefersReducedMotion]);

  // 2. Dual-layer district boundary glow/stroke & inverted evenodd outside dim
  useEffect(() => {
    const dimLayer = dimLayerRef.current;
    const boundaryLayer = boundaryLayerRef.current;
    if (!dimLayer || !boundaryLayer) return;

    dimLayer.clearLayers();
    boundaryLayer.clearLayers();

    if (highlightDistrict && districtOuterRings.length > 0) {
      const worldRing: Array<[number, number]> = [
        [-85, -180],
        [-85, 180],
        [85, 180],
        [85, -180],
      ];
      L.polygon([worldRing, ...districtOuterRings], {
        pane: 'outside-dim-pane',
        stroke: false,
        fillColor: '#000000',
        fillOpacity: MAP_VISUAL_CONFIG.outsideDimOpacity,
        fillRule: 'evenodd',
        interactive: false,
      }).addTo(dimLayer);
    }

    if (highlightDistrict) {
      L.geoJSON(amravatiGeoJson, {
        pane: 'district-boundary-pane',
        style: {
          color: MAP_VISUAL_CONFIG.boundaryAccentColor,
          weight: MAP_VISUAL_CONFIG.boundaryGlowWeightPx,
          opacity: MAP_VISUAL_CONFIG.boundaryGlowOpacity,
          lineJoin: 'round',
          lineCap: 'round',
          fillOpacity: 0,
        },
        interactive: false,
      }).addTo(boundaryLayer);

      L.geoJSON(amravatiGeoJson, {
        pane: 'district-boundary-pane',
        style: {
          color: MAP_VISUAL_CONFIG.boundaryStrokeColor,
          weight: MAP_VISUAL_CONFIG.boundaryStrokeWeightPx,
          opacity: MAP_VISUAL_CONFIG.boundaryStrokeOpacity,
          lineJoin: 'round',
          lineCap: 'round',
          fillColor: MAP_VISUAL_CONFIG.boundaryAccentColor,
          fillOpacity: MAP_VISUAL_CONFIG.boundaryFillOpacity,
        },
        interactive: false,
      }).addTo(boundaryLayer);
    }
  }, [amravatiGeoJson, districtOuterRings, highlightDistrict]);

  // 3. "AMRAVATI DISTRICT" watermark label near centroid (fades out at zoom >= 11)
  useEffect(() => {
    const layer = districtLabelLayerRef.current;
    if (!layer) return;
    layer.clearLayers();
    if (!highlightDistrict || currentZoom >= MAP_VISUAL_CONFIG.districtLabelFadeZoom) return;

    const cls =
      basemapTheme === 'light'
        ? `${styles.leafletDistrictWatermark} ${styles.leafletDistrictWatermarkLight}`
        : styles.leafletDistrictWatermark;

    const icon = L.divIcon({
      className: '',
      iconSize: [0, 0],
      iconAnchor: [0, 0],
      html: `<div class="${cls}" style="opacity: ${MAP_VISUAL_CONFIG.districtLabelOpacity};">AMRAVATI DISTRICT</div>`,
    });
    L.marker(districtCentroid, { icon, interactive: false, keyboard: false }).addTo(layer);
  }, [districtCentroid, currentZoom, highlightDistrict, basemapTheme]);

  // 4. Fit view to DISTRICT bounds in District view, or City nodes (0..8) in City view
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    userInteractedRef.current = false;
    map.invalidateSize({ animate: false });

    const animate = !prefersReducedMotion;
    const animOpts = { animate, duration: animate ? 0.75 : 0 };

    if (cityView || scenario.id === 'civic_congestion') {
      const subset = activeCentres.filter((c) => c.no <= 8);
      if (subset.length > 0) {
        const b = L.latLngBounds(subset.map((c) => [c.lat, c.lng] as [number, number]));
        map.fitBounds(b, {
          padding: [MAP_VISUAL_CONFIG.cityBoundsPaddingPx, MAP_VISUAL_CONFIG.cityBoundsPaddingPx],
          maxZoom: 13,
          ...animOpts,
        });
        setCurrentZoom(map.getZoom());
      }
      setLayoutTick((t) => t + 1);
      return;
    }

    fitDistrictToView(map, districtBounds, animate);
    setLayoutTick((t) => t + 1);
  }, [cityView, scenario.id, restartEpoch, prefersReducedMotion, activeCentres, districtBounds]);

  // 5. Selection sync: pan/fly when row selected in Edge Fleet table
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

  // 6. Anchored Step 5 decision card synced to target marker pixel coordinates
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

  // 7. V2.1 + V2.2 + V2.3 + V2.4 + V2.6 Combined Cluster + Label Declutter + Persistent Marker/Edge Reconciliation
  useEffect(() => {
    const map = mapRef.current;
    const markersLayer = markersLayerRef.current;
    const linksLayer = linksLayerRef.current;
    if (!map || !markersLayer || !linksLayer) return;

    const zoom = map.getZoom();
    const isDistrictDots = zoom < MAP_VISUAL_CONFIG.cityClusterThresholdZoom;
    const screenByNo = new Map<number, ScreenPoint>();
    for (const c of activeCentres) {
      const p = map.latLngToContainerPoint([c.lat, c.lng]);
      screenByNo.set(c.no, { x: p.x, y: p.y });
    }

    // Exempt nodes (never hidden inside cluster): selected node & active cycle nodes
    const exemptNos = new Set<number>();
    if (selectedCentre) exemptNos.add(selectedCentre.no);
    if (cycle.step >= 2) {
      exemptNos.add(targetCentre.no);
      const corrNo = SCENARIO_CORRIDOR_CENTRE[scenario.id];
      if (targetCentre.no === 0) exemptNos.add(corrNo);
    }

    const { singles, clusters } = clusterCentresInScreenSpace(
      activeCentres,
      screenByNo,
      exemptNos,
      MAP_VISUAL_CONFIG.clusterRadiusPx,
      isDistrictDots,
    );

    const priorityTownSet = new Set(MAP_VISUAL_CONFIG.districtPriorityNos);
    const activeCentreSet = new Set<number>();
    if (cycle.step >= 2) activeCentreSet.add(targetCentre.no);

    const labelCandidates: LabelCandidate[] = [];
    const blockedMarkerRects: ScreenRect[] = [];

    // Reserve tight marker footprints so labels prefer clear space
    for (const c of singles) {
      const pt = screenByNo.get(c.no);
      if (!pt) continue;
      const r =
        (isDistrictDots
          ? c.kind === 'hub'
            ? MAP_VISUAL_CONFIG.markerSizeDistrictHubPx
            : MAP_VISUAL_CONFIG.markerSizeDistrictPx
          : c.kind === 'hub'
            ? MAP_VISUAL_CONFIG.markerSizeCityHubPx
            : MAP_VISUAL_CONFIG.markerSizeCityPx) / 2;
      blockedMarkerRects.push({
        left: pt.x - r,
        top: pt.y - r,
        right: pt.x + r,
        bottom: pt.y + r,
      });

      const isHovered = hoveredCentreNo === c.no;
      const isSelected = selectedCentre?.no === c.no;
      const isHub = c.kind === 'hub' || c.no === 0;
      const isActiveNode = activeCentreSet.has(c.no);

      // V2.3 eligibility
      const eligible =
        !isDistrictDots ||
        isHovered ||
        isSelected ||
        isHub ||
        isActiveNode ||
        priorityTownSet.has(c.no);

      if (eligible) {
        const priority = isHovered
          ? 0
          : isSelected
            ? 1
            : isHub
              ? 2
              : isActiveNode
                ? 3
                : priorityTownSet.has(c.no)
                  ? 10 + c.no
                  : 30 + c.no;
        const text = isDistrictDots ? c.name : `${c.no} · ${c.name}`;
        labelCandidates.push({
          key: `node-${c.no}`,
          priority,
          anchor: pt,
          text,
          markerRadiusPx: r,
        });
      }
    }

    for (const cl of clusters) {
      const r = MAP_VISUAL_CONFIG.clusterBadgeSizePx / 2;
      blockedMarkerRects.push({
        left: cl.screen.x - r,
        top: cl.screen.y - r,
        right: cl.screen.x + r,
        bottom: cl.screen.y + r,
      });
      if (cl.containsHub) {
        labelCandidates.push({
          key: cl.id,
          priority: 2,
          anchor: cl.screen,
          text: `Amravati city (${cl.members.length})`,
          markerRadiusPx: r,
        });
      }
    }

    // V2.3 greedy screen-space collision pass for node/cluster pills
    const visibleLabelKeys = selectNonOverlappingLabels(
      labelCandidates,
      MAP_VISUAL_CONFIG.labelMaxWidthPx,
      MAP_VISUAL_CONFIG.labelFontPx,
      blockedMarkerRects,
    );

    // Reserve accepted node pills before checking km pills
    const placedForKm: ScreenRect[] = [...blockedMarkerRects];
    for (const cand of labelCandidates) {
      if (!visibleLabelKeys.has(cand.key)) continue;
      const w = Math.min(MAP_VISUAL_CONFIG.labelMaxWidthPx, Math.max(26, Math.round(cand.text.length * 6.6 + 14)));
      const top = cand.anchor.y + cand.markerRadiusPx + 4;
      placedForKm.push({
        left: cand.anchor.x - w / 2 - 2,
        top: top - 2,
        right: cand.anchor.x + w / 2 + 2,
        bottom: top + 22,
      });
    }

    // V2.4 Links & km midpoint collision pass
    const showAllKm = zoom >= MAP_VISUAL_CONFIG.kmLabelThresholdZoom;
    const kmCandidates: LabelCandidate[] = [];

    for (const edge of AMRAVATI_EDGES) {
      const edgeKey = `${Math.min(edge.a, edge.b)}-${Math.max(edge.a, edge.b)}`;
      const ca = centreByNo.get(edge.a);
      const cb = centreByNo.get(edge.b);
      if (!ca || !cb) continue;

      const isAffectedPath = activePathEdgeSet.has(edgeKey);
      const isCut = networkCut && isAffectedPath;
      const isConnectedToFocus =
        (selectedCentre !== null && (edge.a === selectedCentre.no || edge.b === selectedCentre.no)) ||
        (hoveredCentreNo !== null && (edge.a === hoveredCentreNo || edge.b === hoveredCentreNo));

      const lineColor = isCut
        ? '#64748B'
        : networkCut
          ? '#475569'
          : basemapTheme === 'dark'
            ? '#38BDF8'
            : '#1E293B';

      let line = linkPolylinePoolRef.current.get(edgeKey);
      if (!line) {
        line = L.polyline(
          [
            [ca.lat, ca.lng],
            [cb.lat, cb.lng],
          ],
          {
            pane: 'network-links-pane',
            color: lineColor,
            weight: isCut ? 2.2 : MAP_VISUAL_CONFIG.linkWeightPx,
            opacity: networkCut ? 0.65 : MAP_VISUAL_CONFIG.linkOpacity,
            dashArray: networkCut ? '6 6' : undefined,
          },
        );
        const tooltipText = `${edge.km} km (road${edge.estimated ? ', approx' : ''})`;
        line.bindTooltip(tooltipText, { sticky: true });
        line.addTo(linksLayer);
        linkPolylinePoolRef.current.set(edgeKey, line);
      } else {
        line.setLatLngs([
          [ca.lat, ca.lng],
          [cb.lat, cb.lng],
        ]);
        line.setStyle({
          color: lineColor,
          weight: isCut ? 2.2 : MAP_VISUAL_CONFIG.linkWeightPx,
          opacity: networkCut ? 0.65 : MAP_VISUAL_CONFIG.linkOpacity,
          dashArray: networkCut ? '6 6' : undefined,
        });
      }

      if (isConnectedToFocus || isAffectedPath || showAllKm) {
        const midLat = (ca.lat + cb.lat) / 2;
        const midLng = (ca.lng + cb.lng) / 2;
        const mPt = map.latLngToContainerPoint([midLat, midLng]);
        const labelKm = `${edge.estimated ? '~' : ''}${edge.km.toFixed(1).replace(/\.0$/, '')}`;
        kmCandidates.push({
          key: edgeKey,
          priority: isConnectedToFocus ? 1 : isAffectedPath ? 2 : 10,
          anchor: { x: mPt.x, y: mPt.y - 12 },
          text: labelKm,
          markerRadiusPx: 0,
        });
      }
    }

    const visibleKmKeys = selectNonOverlappingLabels(kmCandidates, 60, 10, placedForKm);

    for (const [key, marker] of kmPillPoolRef.current.entries()) {
      if (!visibleKmKeys.has(key)) {
        linksLayer.removeLayer(marker);
        kmPillPoolRef.current.delete(key);
      }
    }

    for (const edge of AMRAVATI_EDGES) {
      const edgeKey = `${Math.min(edge.a, edge.b)}-${Math.max(edge.a, edge.b)}`;
      if (!visibleKmKeys.has(edgeKey)) continue;
      const ca = centreByNo.get(edge.a);
      const cb = centreByNo.get(edge.b);
      if (!ca || !cb) continue;

      const midLat = (ca.lat + cb.lat) / 2;
      const midLng = (ca.lng + cb.lng) / 2;
      const labelKm = `${edge.estimated ? '~' : ''}${edge.km.toFixed(1).replace(/\.0$/, '')}`;
      const tooltipText = `${edge.km} km (road${edge.estimated ? ', approx' : ''})`;
      const pillClass =
        basemapTheme === 'light'
          ? `${styles.leafletKmPill} ${styles.leafletKmPillLight}`
          : styles.leafletKmPill;
      const icon = L.divIcon({
        className: '',
        iconSize: [0, 0],
        iconAnchor: [0, 0],
        html: `<div class="${pillClass}" title="${tooltipText}">${labelKm}</div>`,
      });

      let kmMarker = kmPillPoolRef.current.get(edgeKey);
      if (!kmMarker) {
        kmMarker = L.marker([midLat, midLng], { icon, keyboard: false });
        kmMarker.bindTooltip(tooltipText, { direction: 'top', offset: [0, -8] });
        kmMarker.addTo(linksLayer);
        kmPillPoolRef.current.set(edgeKey, kmMarker);
      } else {
        kmMarker.setLatLng([midLat, midLng]);
        kmMarker.setIcon(icon);
      }
    }

    // Reconcile single markers (update existing in place when possible, remove clustered ones)
    const singleNosSet = new Set(singles.map((s) => s.no));
    for (const [no, marker] of nodeMarkerPoolRef.current.entries()) {
      if (!singleNosSet.has(no)) {
        markersLayer.removeLayer(marker);
        nodeMarkerPoolRef.current.delete(no);
      }
    }

    for (const c of singles) {
      const hostedRows = c.siteIds
        .map((did) => siteByDisplayId.get(did))
        .filter((r): r is EnclaveRuntimeRow => Boolean(r));
      const isHub = c.kind === 'hub' || c.no === 0;
      const hasAlert = hostedRows.some((r) => r.alertActive);
      const isTargetCentre = c.no === targetCentre.no;
      const isOffline =
        !isHub &&
        hostedRows.length > 0 &&
        hostedRows.every((r) => r.peerOffline || (r.status === 'offline_buffered' && r.site.id !== scenario.targetSiteId));
      const isSelected = selectedCentre?.no === c.no;
      const laneColor = LANE_COLORS[c.lane] ?? '#38BDF8';
      const showPill = visibleLabelKeys.has(`node-${c.no}`);
      const pillText = isDistrictDots ? c.name : `${c.no} · ${c.name}`;
      const pillClass = [
        styles.leafletNamePill,
        basemapTheme === 'light' ? styles.leafletNamePillLight : '',
        showPill ? '' : styles.leafletDistrictHoverPill,
      ]
        .filter(Boolean)
        .join(' ');

      const bufferCount = hostedRows.reduce((acc, r) => acc + r.bufferDepth, 0);
      const bufferBadge =
        (networkCut || draining) && bufferCount > 0 && !isHub
          ? `<div class="${styles.leafletBufferChip}">q:${bufferCount}</div>`
          : '';
      const actedBadge =
        cycle.step === 6 && cycle.actedInCycle && isTargetCentre && targetRow
          ? `<div class="${styles.leafletActedChip}">${targetRow.liveMetricValue}</div>`
          : '';

      const pulseCls = isDistrictDots
        ? `${styles.leafletPulseHalo} ${styles.leafletPulseHaloSmall}`
        : styles.leafletPulseHalo;
      const pulseHtml = hasAlert ? `<span class="${pulseCls}"></span>` : '';
      const strikeHtml = isOffline ? `<span class="${styles.leafletOfflineStrike}"></span>` : '';

      let shapeHtml = '';
      if (isDistrictDots) {
        const dotSize = isHub
          ? MAP_VISUAL_CONFIG.markerSizeDistrictHubPx
          : MAP_VISUAL_CONFIG.markerSizeDistrictPx;
        const dotCls = [
          styles.leafletDot,
          isHub ? styles.leafletDotHub : '',
          isSelected ? styles.leafletDotSelected : '',
          isOffline ? styles.leafletDotOffline : '',
        ]
          .filter(Boolean)
          .join(' ');
        shapeHtml = `<div class="${dotCls}" style="--dot-size: ${dotSize}px;">${pulseHtml}${strikeHtml}</div>`;
      } else {
        const circleSize = isHub
          ? MAP_VISUAL_CONFIG.markerSizeCityHubPx
          : MAP_VISUAL_CONFIG.markerSizeCityPx;
        const circleCls = [
          styles.leafletCircle,
          isHub ? styles.leafletCircleHub : '',
          isSelected ? styles.leafletCircleSelected : '',
          isOffline ? styles.leafletCircleOffline : '',
        ]
          .filter(Boolean)
          .join(' ');
        shapeHtml = `<div class="${circleCls}" style="--circle-size: ${circleSize}px;">${pulseHtml}<span>${c.no}</span>${strikeHtml}</div>`;
      }

      const icon = L.divIcon({
        className: '',
        iconSize: [0, 0],
        iconAnchor: [0, 0],
        html: `
          <div class="${styles.leafletMarkerWrap}" style="--lane-color: ${laneColor};">
            ${shapeHtml}
            <div class="${pillClass}">${pillText}</div>
            ${bufferBadge}
            ${actedBadge}
          </div>
        `,
      });

      const zOffset = isHub ? 500 : isSelected ? 400 : hasAlert ? 300 : 100;
      let marker = nodeMarkerPoolRef.current.get(c.no);
      if (!marker) {
        marker = L.marker([c.lat, c.lng], {
          icon,
          draggable: calibrateMode,
          zIndexOffset: zOffset,
        });
        marker.on('mouseover', () => setHoveredCentreNo(c.no));
        marker.on('mouseout', () => setHoveredCentreNo((prev) => (prev === c.no ? null : prev)));
        marker.on('click', () => {
          const curHosted = c.siteIds
            .map((did) => siteByDisplayId.get(did))
            .filter((r): r is EnclaveRuntimeRow => Boolean(r));
          const primaryRow = curHosted[0];
          if (!primaryRow) return;
          const alreadySameCentre =
            selectedSiteIdRef.current !== null &&
            c.siteIds.some((did) => siteByDisplayId.get(did)?.site.id === selectedSiteIdRef.current);
          prevSelectedCentreNoRef.current = c.no;
          onSelectSiteRef.current(alreadySameCentre ? null : primaryRow.site.id);
        });
        if (calibrateMode) {
          marker.on('dragend', () => {
            const pos = marker!.getLatLng();
            setCalibratedCentres((prev) =>
              prev.map((item) =>
                item.no === c.no
                  ? { ...item, lat: Number(pos.lat.toFixed(6)), lng: Number(pos.lng.toFixed(6)) }
                  : item,
              ),
            );
          });
        }
        marker.addTo(markersLayer);
        nodeMarkerPoolRef.current.set(c.no, marker);
      } else {
        marker.setLatLng([c.lat, c.lng]);
        marker.setIcon(icon);
        marker.setZIndexOffset(zOffset);
      }
    }

    // Reconcile cluster badges (V2.2)
    const activeClusterIds = new Set(clusters.map((cl) => cl.id));
    for (const [id, marker] of clusterMarkerPoolRef.current.entries()) {
      if (!activeClusterIds.has(id)) {
        markersLayer.removeLayer(marker);
        clusterMarkerPoolRef.current.delete(id);
      }
    }

    for (const cl of clusters) {
      const badgeCls = cl.containsHub
        ? `${styles.leafletClusterBadge} ${styles.leafletClusterHub}`
        : styles.leafletClusterBadge;
      const showClusterPill = cl.containsHub && visibleLabelKeys.has(cl.id);
      const pillCls = [
        styles.leafletNamePill,
        basemapTheme === 'light' ? styles.leafletNamePillLight : '',
      ]
        .filter(Boolean)
        .join(' ');
      const pillHtml = showClusterPill ? `<div class="${pillCls}">Amravati city (${cl.members.length})</div>` : '';

      const icon = L.divIcon({
        className: '',
        iconSize: [0, 0],
        iconAnchor: [0, 0],
        html: `
          <div class="${styles.leafletMarkerWrap}">
            <div class="${badgeCls}" style="--cluster-size: ${MAP_VISUAL_CONFIG.clusterBadgeSizePx}px;">
              ${cl.members.length}
            </div>
            ${pillHtml}
          </div>
        `,
      });

      let clMarker = clusterMarkerPoolRef.current.get(cl.id);
      if (!clMarker) {
        clMarker = L.marker([cl.lat, cl.lng], {
          icon,
          zIndexOffset: cl.containsHub ? 450 : 250,
        });
        clMarker.on('click', () => {
          const curMap = mapRef.current;
          if (curMap) {
            const b = L.latLngBounds(cl.members.map((m) => [m.lat, m.lng] as [number, number]));
            curMap.fitBounds(b, {
              padding: [MAP_VISUAL_CONFIG.cityBoundsPaddingPx, MAP_VISUAL_CONFIG.cityBoundsPaddingPx],
              maxZoom: 13,
              animate: !prefersReducedMotion,
              duration: prefersReducedMotion ? 0 : 0.65,
            });
          }
          if (onSetCityViewRef.current) {
            onSetCityViewRef.current(true);
          } else if (!cityViewRef.current) {
            onToggleCityViewRef.current();
          }
        });
        clMarker.addTo(markersLayer);
        clusterMarkerPoolRef.current.set(cl.id, clMarker);
      } else {
        clMarker.setLatLng([cl.lat, cl.lng]);
        clMarker.setIcon(icon);
      }
    }
  }, [
    activeCentres,
    centreByNo,
    siteByDisplayId,
    selectedCentre,
    hoveredCentreNo,
    currentZoom,
    layoutTick,
    basemapTheme,
    networkCut,
    draining,
    activePathEdgeSet,
    scenario.id,
    scenario.targetSiteId,
    targetCentre.no,
    targetRow,
    cycle.step,
    cycle.actedInCycle,
    calibrateMode,
    prefersReducedMotion,
  ]);

  // 8. Privacy view: dashed "trust boundary" circles
  useEffect(() => {
    const layer = privacyLayerRef.current;
    if (!layer) return;
    layer.clearLayers();
    if (!privacyView) return;

    for (const c of activeCentres) {
      const circle = L.circle([c.lat, c.lng], {
        radius: cityView ? 140 : 600,
        color: '#9333EA',
        weight: 1.6,
        dashArray: '5 4',
        fillColor: '#A855F7',
        fillOpacity: 0.08,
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
  }, [privacyView, activeCentres, targetCentre.no, cityView]);

  // 9. Highlight active multi-hop route & animate packets via requestAnimationFrame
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

    const isLearnStep = cycle.step === 3 || cycle.step === 4;
    const isGlobalStep = cycle.step === 4;
    const isActuatorStep = cycle.step === 6 && cycle.actedInCycle;
    const isRawOnlyStep = privacyView || cycle.step === 1 || cycle.step === 2;

    if (isRawOnlyStep && targetCentre) {
      L.circleMarker([targetCentre.lat, targetCentre.lng], {
        radius: 18,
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
    const runners: Array<{ pts: Array<[number, number]>; marker: L.CircleMarker; speed: number; offset: number }> = [];

    if (isLearnStep) {
      const revPts = [...pathPts].reverse();
      L.polyline(revPts, {
        color: '#A855F7',
        weight: 3.2,
        opacity: 0.9,
        interactive: false,
      }).addTo(routeLayer);

      if (animateActive) {
        const m1 = L.circleMarker(revPts[0], {
          radius: 5,
          color: '#FFFFFF',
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
          radius: 5,
          color: '#FFFFFF',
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
        weight: 3.4,
        opacity: 0.95,
        interactive: false,
      }).addTo(routeLayer);

      if (animateActive) {
        const m3 = L.circleMarker(pathPts[0], {
          radius: 6,
          color: '#FFFFFF',
          weight: 1.6,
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

  const hostClasses = [
    styles.leafletHost,
    basemapTheme === 'light' ? styles.leafletHostLight : '',
    basemapTheme === 'dark' ? styles.leafletTileDark : styles.leafletTileLight,
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <div className="relative h-full min-h-0 rounded-xl border border-[#162C4A] bg-[#07111F] p-2.5 flex flex-col overflow-hidden">
      {/* Map Host Canvas + Floating Tidy Toolbar (top-right, small, never covers district center) */}
      <div className="relative flex-1 min-h-0 w-full overflow-hidden rounded-lg border border-[#12243B]">
        <div ref={containerRef} className={hostClasses} />

        {/* Tidy Grouped Top-Right Floating Map Toolbar (V2.5) */}
        <div className={`${styles.mono} absolute top-2 right-2 z-[630] flex flex-wrap items-center justify-end gap-1 rounded-lg border border-[#1E3A5F] bg-[#050C16]/90 px-1.5 py-1 text-[10px] shadow-lg backdrop-blur-sm`}>
          {calibrateMode && (
            <button
              type="button"
              onClick={handleCopyCalibratedJson}
              className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded border border-[#F59E0B] bg-[#F59E0B]/15 text-amber-200 hover:bg-[#F59E0B]/25"
            >
              <Copy className="w-3 h-3" />
              <span>{copiedJson ? 'Copied!' : 'Copy sites JSON'}</span>
            </button>
          )}

          <button
            type="button"
            aria-pressed={highlightDistrict}
            onClick={() => setHighlightDistrict((v) => !v)}
            className={`px-1.5 py-0.5 rounded border transition-colors ${
              highlightDistrict
                ? 'bg-[#0D233D] border-[#38BDF8]/70 text-[#7DD3FC]'
                : 'bg-[#050C16] border-[#1E3A5F] text-slate-300 hover:text-white'
            }`}
          >
            Highlight
          </button>

          <div role="group" aria-label="Basemap theme" className="inline-flex items-center rounded border border-[#1E3A5F] bg-[#050C16] p-0.5">
            <button
              type="button"
              aria-pressed={basemapTheme === 'dark'}
              onClick={() => setBasemapTheme('dark')}
              className={`px-1.5 py-0.5 rounded transition-colors ${
                basemapTheme === 'dark' ? 'bg-[#0D233D] text-white' : 'text-slate-300 hover:text-white'
              }`}
            >
              Dark
            </button>
            <button
              type="button"
              aria-pressed={basemapTheme === 'light'}
              onClick={() => setBasemapTheme('light')}
              className={`px-1.5 py-0.5 rounded transition-colors ${
                basemapTheme === 'light' ? 'bg-[#0D233D] text-white' : 'text-slate-300 hover:text-white'
              }`}
            >
              Light
            </button>
          </div>

          <div role="group" aria-label="Map renderer mode" className="inline-flex items-center rounded border border-[#1E3A5F] bg-[#050C16] p-0.5">
            <button
              type="button"
              aria-pressed={mapMode === 'real'}
              onClick={() => onChangeMapMode('real')}
              className={`px-1.5 py-0.5 rounded transition-colors ${
                mapMode === 'real' ? 'bg-[#0D233D] text-[#14B8A6]' : 'text-slate-300 hover:text-white'
              }`}
            >
              Real map
            </button>
            <button
              type="button"
              aria-pressed={mapMode === 'schematic'}
              onClick={() => onChangeMapMode('schematic')}
              className={`px-1.5 py-0.5 rounded transition-colors ${
                mapMode === 'schematic' ? 'bg-[#0D233D] text-[#14B8A6]' : 'text-slate-300 hover:text-white'
              }`}
            >
              Schematic
            </button>
          </div>

          <button
            type="button"
            onClick={onToggleCityView}
            className={`px-2 py-0.5 rounded border transition-colors ${
              cityView
                ? 'bg-[#0D233D] border-[#38BDF8] text-[#38BDF8]'
                : 'bg-[#050C16] border-[#1A3352] text-slate-200 hover:border-[#38BDF8]/50'
            }`}
          >
            {cityView ? 'District view' : 'City view'}
          </button>
        </div>

        {/* Status pills (offline fallback / network cut) */}
        {(networkCut || draining || offlineNotice) && (
          <div className={`${styles.mono} absolute top-2 left-12 z-[610] flex items-center gap-1.5 text-[10px]`}>
            {(networkCut || draining) && (
              <span className="px-2 py-0.5 rounded bg-[#050C16]/90 border border-amber-500/50 text-amber-300">
                {networkCut ? 'Uplink cut · Buffering' : 'Draining queue -> 0'}
              </span>
            )}
            {offlineNotice && (
              <span className="px-2 py-0.5 rounded bg-[#050C16]/90 border border-amber-500/50 text-amber-300">
                {offlineNotice}
              </span>
            )}
          </div>
        )}

        {/* Privacy comparison overlay */}
        {privacyView && (
          <div className="absolute top-9 left-12 space-y-1.5 z-[600] max-w-sm pointer-events-none">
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

        {/* Anchored Step 5 Decision Card */}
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
          <div className={`${styles.mono} absolute top-11 right-2 w-72 rounded-lg border border-[#1E3A5F] bg-[#050C16]/95 p-3 shadow-xl text-xs space-y-2 z-[650]`}>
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

      {/* Compact Single-Line Legend (V2.5) */}
      <div className="flex items-center justify-between gap-3 pt-1.5 text-[10.5px] text-slate-200 shrink-0 whitespace-nowrap overflow-x-auto">
        <div className="flex items-center gap-3">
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
          <span className="text-slate-600">|</span>
          <span className="inline-flex items-center gap-1">
            <span className="w-3 border-t-2 border-dotted border-slate-400" /> Raw
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="w-3 border-t-2 border-[#A855F7]" /> Masked Δ
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="w-3 border-t-2 border-dashed border-[#14B8A6]" /> Global
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="w-2.5 h-2.5 rounded-full bg-[#F59E0B]" /> Actuator
          </span>
        </div>

        <span className={`${styles.mono} text-[10px] text-slate-300 shrink-0`}>
          All telemetry simulated
        </span>
      </div>
    </div>
  );
};
