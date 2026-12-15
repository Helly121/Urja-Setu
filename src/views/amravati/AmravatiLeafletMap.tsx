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
import { pathTo, shortestPathByKm } from './graph';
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

// Coarse Amravati district polygon fallback while /geo/districts/maharashtra.json loads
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

const DISTRICT_MAJOR_NOS = [0, 6, 8, 9, 10, 11, 12];
const DISTRICT_DISPLAY_LINKS: Array<[number, number]> = [
  [0, 6],
  [0, 8],
  [0, 9],
  [0, 10],
  [6, 10],
  [8, 11],
  [9, 10],
  [9, 12],
];

const CITY_MAJOR_NOS = [0, 2, 3, 4, 6, 7, 8];
const CITY_DISPLAY_LINKS: Array<[number, number]> = [
  [0, 2],
  [0, 3],
  [0, 4],
  [2, 3],
  [3, 8],
  [4, 6],
  [4, 7],
  [6, 7],
  [2, 8],
];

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

  const onSelectSiteRef = useRef(onSelectSite);
  const selectedSiteIdRef = useRef(selectedSiteId);
  const prevSelectedCentreNoRef = useRef<number | null>(null);
  const userInteractedRef = useRef<boolean>(false);
  const tileErrorsRef = useRef<number>(0);

  onSelectSiteRef.current = onSelectSite;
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

  const activeCentres = calibrateMode ? calibratedCentres : centres;

  // Load real Amravati district polygon from bundled Maharashtra GeoJSON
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
        // fallback polygon remains active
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

  const visibleCentreNos = useMemo(() => {
    if (cityView) return CITY_MAJOR_NOS;
    const nos = [...DISTRICT_MAJOR_NOS];
    if ((scenario.id === 'industrial_wear' || selectedCentre?.no === 7) && !nos.includes(7)) {
      nos.push(7);
    }
    return nos;
  }, [cityView, scenario.id, selectedCentre?.no]);

  const visibleCentres = useMemo(
    () => visibleCentreNos.map((no) => centreByNo.get(no)).filter((c): c is AmravatiCentre => Boolean(c)),
    [visibleCentreNos, centreByNo],
  );

  const visibleEdges = useMemo(() => {
    const pairs: Array<[number, number]> = cityView ? [...CITY_DISPLAY_LINKS] : [...DISTRICT_DISPLAY_LINKS];
    if (!cityView && visibleCentreNos.includes(7)) {
      pairs.push([0, 7], [6, 7]);
    }
    return pairs.map(([a, b]) => {
      const sp = shortestPathByKm(a, b);
      const km = Number.isFinite(sp.totalKm) && sp.totalKm > 0 ? sp.totalKm : 5.0;
      const estimated = sp.hops.some((h) => h.estimated);
      return { a, b, km, estimated };
    });
  }, [cityView, visibleCentreNos]);

  const activeGraphPathNos = useMemo(() => {
    const rawTargetNo = targetCentre?.no ?? 0;
    const routeTargetNo = rawTargetNo === 0 ? SCENARIO_CORRIDOR_CENTRE[scenario.id] : rawTargetNo;
    if (!cityView && routeTargetNo === 7) {
      return [0, 7];
    }
    const p = pathTo(0, routeTargetNo);
    return p.length >= 2 ? p : [0, routeTargetNo];
  }, [targetCentre, scenario.id, cityView]);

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

  // 1. Imperative Leaflet map mount, custom panes, ResizeObserver, tileerror fallback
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

    // Custom panes (V1.3 outside-dim below boundary, boundary glow/stroke below links & markers)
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
    map.on('zoomend', () => {
      setCurrentZoom(map.getZoom());
    });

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
              !cityView &&
              w > 240 &&
              h > 160 &&
              (Math.abs(w - lastFitW) > 24 || Math.abs(h - lastFitH) > 24)
            ) {
              lastFitW = w;
              lastFitH = h;
              fitDistrictToView(map, districtBounds, false);
            }
          })
        : null;
    ro?.observe(el);

    return () => {
      window.removeEventListener('offline', handleOffline);
      ro?.disconnect();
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

  // 2. V1.2 + V1.3 Dual-layer district boundary glow/stroke & inverted evenodd outside dim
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
      // Soft wide glow underneath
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

      // Crisp bright solid boundary + light accent tint inside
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

  // 3. V1.4 "AMRAVATI DISTRICT" watermark label near centroid (fades out at zoom >= 11)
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

  // 4. V1.1 Fit view to DISTRICT bounds in District view, or City nodes in City view / Civic scenario
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    userInteractedRef.current = false;
    map.invalidateSize({ animate: false });

    const animate = !prefersReducedMotion;
    const animOpts = { animate, duration: animate ? 0.75 : 0 };

    if (cityView || scenario.id === 'civic_congestion') {
      const subset = [0, 2, 3, 4].map((n) => centreByNo.get(n)).filter((c): c is AmravatiCentre => Boolean(c));
      if (subset.length > 0) {
        const b = L.latLngBounds(subset.map((c) => [c.lat, c.lng] as [number, number]));
        map.fitBounds(b, {
          padding: [MAP_VISUAL_CONFIG.cityBoundsPaddingPx, MAP_VISUAL_CONFIG.cityBoundsPaddingPx],
          maxZoom: 14,
          ...animOpts,
        });
        setCurrentZoom(map.getZoom());
      }
      return;
    }

    // Fit full Amravati district polygon bounds in District view (V1.1 hero framing)
    fitDistrictToView(map, districtBounds, animate);
  }, [cityView, scenario.id, restartEpoch, prefersReducedMotion, centreByNo, districtBounds]);

  // 5. Selection sync: pan/fly when row selected in Edge Fleet table
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !selectedCentre) {
      prevSelectedCentreNoRef.current = null;
      return;
    }
    if (prevSelectedCentreNoRef.current === selectedCentre.no) return;
    prevSelectedCentreNoRef.current = selectedCentre.no;
    const targetZoom = Math.max(map.getZoom(), cityView ? 14 : 11);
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

  // 7. Render road links & km midpoint pills
  useEffect(() => {
    const layer = linksLayerRef.current;
    if (!layer) return;
    layer.clearLayers();

    for (const edge of visibleEdges) {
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
          pane: 'network-links-pane',
          color: isCut ? '#64748B' : networkCut ? '#475569' : basemapTheme === 'dark' ? '#38BDF8' : '#1E293B',
          weight: isCut ? 2.4 : 2.0,
          opacity: networkCut ? 0.65 : basemapTheme === 'dark' ? 0.65 : 0.85,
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
  }, [visibleEdges, centreByNo, networkCut, activePathEdgeSet, basemapTheme]);

  // 8. Privacy view: dashed "trust boundary" circles
  useEffect(() => {
    const layer = privacyLayerRef.current;
    if (!layer) return;
    layer.clearLayers();
    if (!privacyView) return;

    for (const c of visibleCentres) {
      const circle = L.circle([c.lat, c.lng], {
        radius: cityView ? 140 : 650,
        color: '#9333EA',
        weight: 1.8,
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
  }, [privacyView, visibleCentres, targetCentre.no, cityView]);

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
    const runners: Array<{ pts: Array<[number, number]>; marker: L.CircleMarker; speed: number; offset: number }> = [];

    if (isLearnStep) {
      const revPts = [...pathPts].reverse();
      L.polyline(revPts, {
        color: '#A855F7',
        weight: 3.4,
        opacity: 0.9,
        interactive: false,
      }).addTo(routeLayer);

      if (animateActive) {
        const m1 = L.circleMarker(revPts[0], {
          radius: 5.5,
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
        weight: 3.0,
        dashArray: '6 8',
        opacity: 0.9,
        interactive: false,
      }).addTo(routeLayer);

      if (animateActive) {
        const m2 = L.circleMarker(pathPts[0], {
          radius: 5.5,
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
        weight: 3.6,
        opacity: 0.95,
        interactive: false,
      }).addTo(routeLayer);

      if (animateActive) {
        const m3 = L.circleMarker(pathPts[0], {
          radius: 6.5,
          color: '#FFFFFF',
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

  // 10. Render numbered markers
  useEffect(() => {
    const layer = markersLayerRef.current;
    if (!layer) return;
    layer.clearLayers();

    for (const c of visibleCentres) {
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

      const circleClasses = [
        styles.leafletCircle,
        isHub ? styles.leafletCircleHub : '',
        isSelected ? styles.leafletCircleSelected : '',
        isOffline ? styles.leafletCircleOffline : '',
      ]
        .filter(Boolean)
        .join(' ');

      const placePillTop = c.no === 0 || c.no === 12 || c.no === 3;
      const pillClasses = placePillTop
        ? `${styles.leafletNamePill} ${styles.leafletNamePillTop}`
        : styles.leafletNamePill;

      const displayCentreName = !cityView && c.no === 0 ? 'Amravati' : c.name;
      const pillText = `${c.no} · ${displayCentreName}`;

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
    visibleCentres,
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

  const hostClasses = [
    styles.leafletHost,
    basemapTheme === 'light' ? styles.leafletHostLight : '',
    basemapTheme === 'dark' ? styles.leafletTileDark : styles.leafletTileLight,
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <div className="relative h-full min-h-0 rounded-xl border border-[#162C4A] bg-[#07111F] p-2.5 flex flex-col overflow-hidden">
      {/* Tidy Map Header + Grouped Controls */}
      <div className="flex flex-wrap items-center justify-between gap-2 pb-1.5 shrink-0 z-10">
        <div className="flex flex-wrap items-center gap-2 text-[11px]">
          <span className="text-white font-semibold tracking-wide">
            {cityView ? 'Amravati City Road Network' : 'Amravati District'}
          </span>
          {(networkCut || draining) && (
            <span className={`${styles.mono} px-2 py-0.5 rounded bg-amber-500/15 border border-amber-500/40 text-[10px] text-amber-300`}>
              {networkCut ? 'Uplink cut · Buffering' : 'Draining queue -> 0'}
            </span>
          )}
          {offlineNotice && (
            <span className={`${styles.mono} px-2 py-0.5 rounded bg-amber-500/15 border border-amber-500/40 text-[10px] text-amber-300`}>
              {offlineNotice}
            </span>
          )}
        </div>

        <div className={`${styles.mono} flex flex-wrap items-center gap-1.5 text-[10.5px]`}>
          {calibrateMode && (
            <button
              type="button"
              onClick={handleCopyCalibratedJson}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-[#F59E0B] bg-[#F59E0B]/15 text-amber-200 hover:bg-[#F59E0B]/25"
            >
              <Copy className="w-3 h-3" />
              <span>{copiedJson ? 'Copied!' : 'Copy sites JSON'}</span>
            </button>
          )}

          {/* V1.3 Highlight District Toggle */}
          <button
            type="button"
            aria-pressed={highlightDistrict}
            onClick={() => setHighlightDistrict((v) => !v)}
            className={`px-2 py-0.5 rounded border transition-colors ${
              highlightDistrict
                ? 'bg-[#0D233D] border-[#38BDF8]/70 text-[#7DD3FC]'
                : 'bg-[#050C16] border-[#1E3A5F] text-slate-300 hover:text-white'
            }`}
          >
            Highlight district
          </button>

          {/* V1.6 Dark | Light Basemap Toggle */}
          <div
            role="group"
            aria-label="Basemap theme"
            className="inline-flex items-center rounded border border-[#1E3A5F] bg-[#050C16] p-0.5"
          >
            <button
              type="button"
              aria-pressed={basemapTheme === 'dark'}
              onClick={() => setBasemapTheme('dark')}
              className={`px-1.5 py-0.5 rounded transition-colors ${
                basemapTheme === 'dark'
                  ? 'bg-[#0D233D] text-white border border-[#38BDF8]/60'
                  : 'text-slate-300 hover:text-white border border-transparent'
              }`}
            >
              Dark
            </button>
            <button
              type="button"
              aria-pressed={basemapTheme === 'light'}
              onClick={() => setBasemapTheme('light')}
              className={`px-1.5 py-0.5 rounded transition-colors ${
                basemapTheme === 'light'
                  ? 'bg-[#0D233D] text-white border border-[#38BDF8]/60'
                  : 'text-slate-300 hover:text-white border border-transparent'
              }`}
            >
              Light
            </button>
          </div>

          {/* Real map | Schematic */}
          <div
            role="group"
            aria-label="Map renderer mode"
            className="inline-flex items-center rounded border border-[#1E3A5F] bg-[#050C16] p-0.5"
          >
            <button
              type="button"
              aria-pressed={mapMode === 'real'}
              onClick={() => onChangeMapMode('real')}
              className={`px-1.5 py-0.5 rounded transition-colors ${
                mapMode === 'real' ? 'bg-[#0D233D] text-white border border-[#14B8A6]/60' : 'text-slate-300 hover:text-white border border-transparent'
              }`}
            >
              Real map
            </button>
            <button
              type="button"
              aria-pressed={mapMode === 'schematic'}
              onClick={() => onChangeMapMode('schematic')}
              className={`px-1.5 py-0.5 rounded transition-colors ${
                mapMode === 'schematic' ? 'bg-[#0D233D] text-white border border-[#14B8A6]/60' : 'text-slate-300 hover:text-white border border-transparent'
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
                : 'bg-[#050C16] border-[#1A3352] text-slate-300 hover:border-[#38BDF8]/50'
            }`}
          >
            {cityView ? 'District view' : 'City view'}
          </button>
        </div>
      </div>

      {/* Map Host Canvas */}
      <div className="relative flex-1 min-h-0 w-full overflow-hidden rounded-lg border border-[#12243B]">
        <div ref={containerRef} className={hostClasses} />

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

      {/* Compact Single-Line Legend */}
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
