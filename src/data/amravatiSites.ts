import geocodeRaw from './amravatiGeocode.json';
import {
  AMRAVATI_SITES,
  AMRAVATI_TOWNS,
  CYCLE_STEPS,
  DISPLAY_ID_MAP,
  SCENARIOS,
  getDisplayId,
  sanitizeDisplayText,
  type AmravatiLane,
  type AmravatiSite,
  type CycleStepMeta,
  type ScenarioId,
  type ScenarioSpec,
} from '../views/amravati/amravatiSites';

export type CentreKind = 'hub' | 'junction' | 'substation' | 'factory' | 'town';

export interface AmravatiCentre {
  no: number;
  name: string;
  kind: CentreKind;
  lane: AmravatiLane;
  siteIds: string[];
  lat: number;
  lng: number;
  verified: boolean;
  displayName?: string;
}

interface GeocodePayload {
  centres: Array<{
    no: number;
    name: string;
    kind: CentreKind;
    lane: AmravatiLane;
    siteIds: string[];
    lat: number;
    lng: number;
    verified: boolean;
    display_name?: string;
  }>;
}

const parsedGeocode = geocodeRaw as GeocodePayload;

/** Keep existing 16 sites array intact */
export const sites: AmravatiSite[] = AMRAVATI_SITES;

/** 23 Amravati district centres geocoded offline via OpenStreetMap Nominatim (cached in amravatiGeocode.json) */
export const centres: AmravatiCentre[] = parsedGeocode.centres.map((c) => ({
  no: c.no,
  name: c.name,
  kind: c.kind,
  lane: c.lane,
  siteIds: c.siteIds,
  lat: c.lat,
  lng: c.lng,
  verified: c.verified,
  displayName: c.display_name,
}));

export const CENTRE_BY_NO: Map<number, AmravatiCentre> = new Map(centres.map((c) => [c.no, c]));

export function findCentreForSiteId(siteIdOrDisplayId: string): AmravatiCentre | undefined {
  const display = getDisplayId(siteIdOrDisplayId);
  return centres.find((c) => c.siteIds.includes(display) || c.siteIds.includes(siteIdOrDisplayId));
}

export {
  AMRAVATI_SITES,
  AMRAVATI_TOWNS,
  CYCLE_STEPS,
  DISPLAY_ID_MAP,
  SCENARIOS,
  getDisplayId,
  sanitizeDisplayText,
};
export type { AmravatiLane, AmravatiSite, CycleStepMeta, ScenarioId, ScenarioSpec };
