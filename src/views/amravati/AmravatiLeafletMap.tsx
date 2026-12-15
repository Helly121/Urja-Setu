import React, { useEffect, useMemo, useRef } from 'react';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import { X } from 'lucide-react';
import {
  centres,
  findCentreForSiteId,
  type AmravatiCentre,
} from '../../data/amravatiSites';
import { AMRAVATI_EDGES } from './graph';
import type { CycleState, EnclaveRuntimeRow } from './useAmravatiData';
import type { ScenarioSpec } from './amravatiSites';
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

const CARTO_DARK_URL = 'https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png';

function isDistrictTownOrHub(c: AmravatiCentre): boolean {
  return c.kind === 'hub' || c.kind === 'town' || c.no >= 9 || c.no === 6;
}

export const AmravatiLeafletMap: React.FC<AmravatiLeafletMapProps> = ({
  sites,
  scenario,
  cycle,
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
  const markersLayerRef = useRef<L.LayerGroup | null>(null);
  const onSelectSiteRef = useRef(onSelectSite);
  const selectedSiteIdRef = useRef(selectedSiteId);
  const prevSelectedCentreNoRef = useRef<number | null>(null);
  const tileErrorsRef = useRef<number>(0);

  onSelectSiteRef.current = onSelectSite;
  selectedSiteIdRef.current = selectedSiteId;

  const siteByDisplayId = useMemo(
    () => new Map(sites.map((row) => [row.site.displayId, row])),
    [sites],
  );

  const selectedCentre = useMemo(
    () => (selectedSiteId ? findCentreForSiteId(selectedSiteId) ?? null : null),
    [selectedSiteId],
  );

  const hostedRowsForSelected = useMemo(() => {
    if (!selectedCentre) return [];
    return selectedCentre.siteIds
      .map((did) => siteByDisplayId.get(did))
      .filter((r): r is EnclaveRuntimeRow => Boolean(r));
  }, [selectedCentre, siteByDisplayId]);

  // 1. Imperative Leaflet map mount, CARTO basemap, ResizeObserver, tileerror detection, strict cleanup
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

    const tileLayer = L.tileLayer(CARTO_DARK_URL, {
      subdomains: 'abcd',
      maxZoom: 19,
      attribution: '&copy; OpenStreetMap contributors &copy; CARTO',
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
    const markersLayer = L.layerGroup().addTo(map);

    mapRef.current = map;
    linksLayerRef.current = linksLayer;
    markersLayerRef.current = markersLayer;

    // Fit initial bounds
    const targetList = cityView ? centres.filter((c) => c.no <= 8) : centres;
    const bounds = L.latLngBounds(targetList.map((c) => [c.lat, c.lng] as [number, number]));
    map.fitBounds(bounds, {
      padding: cityView ? [42, 42] : [36, 36],
      maxZoom: cityView ? 13 : 11,
      animate: false,
    });

    const handleOffline = () => {
      if (!fellBack) {
        fellBack = true;
        onAutoFallbackOffline('Offline: showing schematic map');
      }
    };
    window.addEventListener('offline', handleOffline);

    const ro =
      typeof ResizeObserver !== 'undefined'
        ? new ResizeObserver(() => {
            map.invalidateSize({ animate: false });
          })
        : null;
    ro?.observe(el);

    return () => {
      window.removeEventListener('offline', handleOffline);
      ro?.disconnect();
      map.remove();
      mapRef.current = null;
      linksLayerRef.current = null;
      markersLayerRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [prefersReducedMotion]);

  // 2. Sync City vs District fitBounds when cityView changes
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    const subset = cityView ? centres.filter((c) => c.no <= 8) : centres;
    const bounds = L.latLngBounds(subset.map((c) => [c.lat, c.lng] as [number, number]));
    map.fitBounds(bounds, {
      padding: cityView ? [42, 42] : [36, 36],
      maxZoom: cityView ? 13 : 11,
      animate: !prefersReducedMotion,
      duration: prefersReducedMotion ? 0 : 0.7,
    });
  }, [cityView, prefersReducedMotion]);

  // 3. Pan/fly to marker when selection changes (e.g. clicking a row in Edge Fleet table)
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
      duration: prefersReducedMotion ? 0 : 0.65,
    });
  }, [selectedCentre, cityView, prefersReducedMotion]);

  // 4. Render road links & km midpoint pills (M2.3)
  useEffect(() => {
    const layer = linksLayerRef.current;
    if (!layer) return;
    layer.clearLayers();

    const centreByNo = new Map(centres.map((c) => [c.no, c]));
    for (const edge of AMRAVATI_EDGES) {
      const ca = centreByNo.get(edge.a);
      const cb = centreByNo.get(edge.b);
      if (!ca || !cb) continue;

      const line = L.polyline(
        [
          [ca.lat, ca.lng],
          [cb.lat, cb.lng],
        ],
        {
          color: networkCut ? '#475569' : '#24466B',
          weight: 2.2,
          opacity: networkCut ? 0.5 : 0.82,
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
  }, [networkCut]);

  // 5. Render numbered divIcon markers (M2.2 + M2.4)
  useEffect(() => {
    const layer = markersLayerRef.current;
    if (!layer) return;
    layer.clearLayers();

    for (const c of centres) {
      const hostedRows = c.siteIds
        .map((did) => siteByDisplayId.get(did))
        .filter((r): r is EnclaveRuntimeRow => Boolean(r));
      const isHub = c.kind === 'hub';
      const hasAlert = hostedRows.some((r) => r.alertActive);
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
          </div>
        `,
      });

      const marker = L.marker([c.lat, c.lng], {
        icon,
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

      marker.addTo(layer);
    }
  }, [siteByDisplayId, selectedCentre, cityView, scenario.targetSiteId]);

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
          {/* M2.6 Real map | Schematic Segmented Control */}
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

        {/* Privacy boundary banner & comparison overlay (when toggled on) */}
        {privacyView && (
          <div className="absolute top-2 left-12 space-y-1.5 z-[600] max-w-sm pointer-events-none">
            <div className={`${styles.mono} px-2.5 py-1 rounded bg-[#050C16]/95 border border-[#A855F7]/50 text-[10px] text-[#D8B4FE]`}>
              Trust boundary active · zero raw telemetry crosses node links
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

        {/* Selected Centre & Hosted AMR-* Sites Popover (M2.4) */}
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

      {/* Legend & Attribution Note */}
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
          <span className={`${styles.mono} text-[10px] text-slate-400`}>
            Edge pills = OSRM road km · Step {cycle.step}/7 ({scenario.shortLabel})
          </span>
        </div>

        <span className={`${styles.mono} text-[10px] text-slate-400`}>
          All telemetry simulated · Click edge or node to inspect
        </span>
      </div>
    </div>
  );
};
