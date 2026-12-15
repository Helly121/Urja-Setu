import type { Vertical } from '../../types/platform';

export type AmravatiLane = Vertical | 'hub';

export interface AmravatiSite {
  /** Internal key aligned with backend/replay data and RBAC policies */
  id: string;
  /** Standardized Amravati Command Center display ID (A1) */
  displayId: string;
  /** Preserved internal source region key when backed by regional energy replay data */
  sourceRegion?: 'NR' | 'WR' | 'SR' | 'ER' | 'NER';
  name: string;
  lane: AmravatiLane;
  /** APPROXIMATE / ILLUSTRATIVE coordinates for demonstration — verify before field deployment */
  lat: number;
  /** APPROXIMATE / ILLUSTRATIVE coordinates for demonstration — verify before field deployment */
  lng: number;
  /**
   * APPROXIMATE / ILLUSTRATIVE District-view marker coordinates to separate central
   * Amravati city cluster nodes cleanly at district scale; City view uses exact lat/lng.
   */
  districtDisplayLat?: number;
  districtDisplayLng?: number;
  deviceId: string;
  displayDeviceId: string;
  subsystem: string;
  baselineMetricLabel: string;
  baselineMetricValue: string;
  cpuPercent: number;
  memoryMb: number;
  latencyP95Ms: number;
  modelVersion: string;
  baselineScore: number;
}

export interface AmravatiTownLabel {
  name: string;
  /** APPROXIMATE / ILLUSTRATIVE town coordinates */
  lat: number;
  lng: number;
  dx?: number;
  dy?: number;
}

export const AMRAVATI_TOWNS: AmravatiTownLabel[] = [
  { name: 'Amravati', lat: 20.932, lng: 77.752, dx: 0, dy: 24 },
  { name: 'Badnera', lat: 20.865, lng: 77.736, dx: 0, dy: 16 },
  { name: 'Achalpur', lat: 21.257, lng: 77.51, dx: 0, dy: 16 },
  { name: 'Daryapur', lat: 20.923, lng: 77.326, dx: 0, dy: 16 },
  { name: 'Morshi', lat: 21.326, lng: 78.012, dx: 0, dy: 16 },
];

/**
 * APPROXIMATE / ILLUSTRATIVE Amravati district & city edge node locations.
 * All telemetry, alerts, and actuator responses on these sites are SIMULATED.
 */
export const AMRAVATI_SITES: AmravatiSite[] = [
  // Energy (5 feeder / substation edge nodes across Amravati district — Teal #14B8A6)
  {
    id: 'NR',
    displayId: 'AMR-SUB-01',
    sourceRegion: 'NR',
    name: 'Amravati Substation',
    lane: 'energy',
    lat: 20.931,
    lng: 77.742,
    districtDisplayLat: 20.958,
    districtDisplayLng: 77.672,
    deviceId: 'MTR-NR-001',
    displayDeviceId: 'MTR-SUB01-01',
    subsystem: '33kV Urban Feeder',
    baselineMetricLabel: 'Feeder Load',
    baselineMetricValue: '4.82 kW · 230 V',
    cpuPercent: 18.4,
    memoryMb: 142,
    latencyP95Ms: 0.067,
    modelVersion: 'edge-onnx-int8-v1',
    baselineScore: 0.14,
  },
  {
    id: 'WR',
    displayId: 'AMR-SUB-02',
    sourceRegion: 'WR',
    name: 'Badnera Substation',
    lane: 'energy',
    lat: 20.865,
    lng: 77.736,
    districtDisplayLat: 20.842,
    districtDisplayLng: 77.728,
    deviceId: 'MTR-WR-001',
    displayDeviceId: 'MTR-SUB02-01',
    subsystem: 'Railway Junction Feeder',
    baselineMetricLabel: 'Feeder Load',
    baselineMetricValue: '6.15 kW · 229 V',
    cpuPercent: 21.2,
    memoryMb: 148,
    latencyP95Ms: 0.066,
    modelVersion: 'edge-onnx-int8-v1',
    baselineScore: 0.18,
  },
  {
    id: 'AMR-ACH',
    displayId: 'AMR-SUB-03',
    sourceRegion: 'SR',
    name: 'Achalpur Substation',
    lane: 'energy',
    lat: 21.257,
    lng: 77.51,
    deviceId: 'MTR-ACH-001',
    displayDeviceId: 'MTR-SUB03-01',
    subsystem: 'Taluka 33/11kV Grid',
    baselineMetricLabel: 'Feeder Load',
    baselineMetricValue: '3.40 kW · 231 V',
    cpuPercent: 16.5,
    memoryMb: 136,
    latencyP95Ms: 0.064,
    modelVersion: 'edge-onnx-int8-v1',
    baselineScore: 0.11,
  },
  {
    id: 'AMR-DAR',
    displayId: 'AMR-SUB-04',
    sourceRegion: 'ER',
    name: 'Daryapur Substation',
    lane: 'energy',
    lat: 20.923,
    lng: 77.326,
    deviceId: 'MTR-DAR-001',
    displayDeviceId: 'MTR-SUB04-01',
    subsystem: 'Agri-Feeder West',
    baselineMetricLabel: 'Feeder Load',
    baselineMetricValue: '3.95 kW · 228 V',
    cpuPercent: 15.8,
    memoryMb: 134,
    latencyP95Ms: 0.065,
    modelVersion: 'edge-onnx-int8-v1',
    baselineScore: 0.13,
  },
  {
    id: 'AMR-MOR',
    displayId: 'AMR-SUB-05',
    sourceRegion: 'NER',
    name: 'Morshi Substation',
    lane: 'energy',
    lat: 21.326,
    lng: 78.012,
    deviceId: 'MTR-MOR-001',
    displayDeviceId: 'MTR-SUB05-01',
    subsystem: 'Upper Wardha Subgrid',
    baselineMetricLabel: 'Feeder Load',
    baselineMetricValue: '4.12 kW · 230 V',
    cpuPercent: 17.1,
    memoryMb: 139,
    latencyP95Ms: 0.066,
    modelVersion: 'edge-onnx-int8-v1',
    baselineScore: 0.12,
  },

  // Industrial (3 MIDC factory edge enclaves — Amber #F59E0B)
  {
    id: 'IND-AMR-TEX01',
    displayId: 'AMR-IND-01',
    name: 'MIDC Amravati Spinning Mill',
    lane: 'industrial',
    lat: 20.905,
    lng: 77.781,
    districtDisplayLat: 20.865,
    districtDisplayLng: 77.835,
    deviceId: 'MTR-TEX-01',
    displayDeviceId: 'MOTOR-IND01-01',
    subsystem: 'Ring Frame Induction Motor',
    baselineMetricLabel: 'Motor Telemetry',
    baselineMetricValue: '1468 RPM · 2.1 mm/s',
    cpuPercent: 24.8,
    memoryMb: 164,
    latencyP95Ms: 0.065,
    modelVersion: 'edge-onnx-int8-v1',
    baselineScore: 0.19,
  },
  {
    id: 'IND-AMR-COLD02',
    displayId: 'AMR-IND-02',
    name: 'Textile Park Nandgaon Peth',
    lane: 'industrial',
    lat: 21.028,
    lng: 77.832,
    districtDisplayLat: 21.055,
    districtDisplayLng: 77.855,
    deviceId: 'MTR-CLD-01',
    displayDeviceId: 'COMP-IND02-01',
    subsystem: 'Chiller Compressor Unit',
    baselineMetricLabel: 'Motor Telemetry',
    baselineMetricValue: '1385 RPM · 2.4 mm/s',
    cpuPercent: 19.3,
    memoryMb: 152,
    latencyP95Ms: 0.065,
    modelVersion: 'edge-onnx-int8-v1',
    baselineScore: 0.21,
  },
  {
    id: 'IND-AMR-PUMP03',
    displayId: 'AMR-IND-03',
    name: 'Achalpur MIDC Pump House',
    lane: 'industrial',
    lat: 21.222,
    lng: 77.565,
    deviceId: 'PMP-WTR-01',
    displayDeviceId: 'PUMP-IND03-01',
    subsystem: 'Effluent Lift Pump',
    baselineMetricLabel: 'Pump Telemetry',
    baselineMetricValue: '2940 RPM · 2.0 mm/s',
    cpuPercent: 17.5,
    memoryMb: 146,
    latencyP95Ms: 0.064,
    modelVersion: 'edge-onnx-int8-v1',
    baselineScore: 0.15,
  },

  // Civic (6 city junctions + 1 water/streetlight utility node — Blue #38BDF8)
  {
    id: 'JNC-RAJKAMAL',
    displayId: 'AMR-JN-01',
    name: 'Rajkamal Chowk',
    lane: 'civic',
    lat: 20.9319,
    lng: 77.7523,
    districtDisplayLat: 20.918,
    districtDisplayLng: 77.712,
    deviceId: 'JNC-RAJKAMAL',
    displayDeviceId: 'SIG-JN01',
    subsystem: 'Core Urban Intersection',
    baselineMetricLabel: 'Junction Flow',
    baselineMetricValue: '18 veh · 29 km/h',
    cpuPercent: 22.1,
    memoryMb: 159,
    latencyP95Ms: 0.067,
    modelVersion: 'edge-onnx-int8-v1',
    baselineScore: 0.22,
  },
  {
    id: 'JNC-IRWIN',
    displayId: 'AMR-JN-02',
    name: 'Irwin Chowk',
    lane: 'civic',
    lat: 20.9374,
    lng: 77.7575,
    districtDisplayLat: 20.968,
    districtDisplayLng: 77.742,
    deviceId: 'JNC-IRWIN',
    displayDeviceId: 'SIG-JN02',
    subsystem: 'Hospital Arterial Signal',
    baselineMetricLabel: 'Junction Flow',
    baselineMetricValue: '16 veh · 27 km/h',
    cpuPercent: 19.8,
    memoryMb: 151,
    latencyP95Ms: 0.066,
    modelVersion: 'edge-onnx-int8-v1',
    baselineScore: 0.2,
  },
  {
    id: 'JNC-JAISTAMBH',
    displayId: 'AMR-JN-03',
    name: 'Jaistambh Chowk',
    lane: 'civic',
    lat: 20.9333,
    lng: 77.7501,
    districtDisplayLat: 20.905,
    districtDisplayLng: 77.672,
    deviceId: 'JNC-JAISTAMBH',
    displayDeviceId: 'SIG-JN03',
    subsystem: 'Market Crossing Signal',
    baselineMetricLabel: 'Junction Flow',
    baselineMetricValue: '14 veh · 25 km/h',
    cpuPercent: 18.2,
    memoryMb: 147,
    latencyP95Ms: 0.066,
    modelVersion: 'edge-onnx-int8-v1',
    baselineScore: 0.18,
  },
  {
    id: 'JNC-PANCHAVATI',
    displayId: 'AMR-JN-04',
    name: 'Panchwati Chowk',
    lane: 'civic',
    lat: 20.9426,
    lng: 77.7681,
    districtDisplayLat: 20.985,
    districtDisplayLng: 77.798,
    deviceId: 'JNC-PANCHAVATI',
    displayDeviceId: 'SIG-JN04',
    subsystem: 'University Arterial Signal',
    baselineMetricLabel: 'Junction Flow',
    baselineMetricValue: '13 veh · 31 km/h',
    cpuPercent: 17.6,
    memoryMb: 144,
    latencyP95Ms: 0.065,
    modelVersion: 'edge-onnx-int8-v1',
    baselineScore: 0.16,
  },
  {
    id: 'JNC-GADGE',
    displayId: 'AMR-JN-05',
    name: 'Gadge Nagar Chowk',
    lane: 'civic',
    lat: 20.9465,
    lng: 77.7629,
    districtDisplayLat: 21.008,
    districtDisplayLng: 77.715,
    deviceId: 'JNC-GADGE',
    displayDeviceId: 'SIG-JN05',
    subsystem: 'Ring Road Crossing',
    baselineMetricLabel: 'Junction Flow',
    baselineMetricValue: '11 veh · 33 km/h',
    cpuPercent: 16.4,
    memoryMb: 141,
    latencyP95Ms: 0.064,
    modelVersion: 'edge-onnx-int8-v1',
    baselineScore: 0.14,
  },
  {
    id: 'JNC-CAMP',
    displayId: 'AMR-JN-06',
    name: 'Camp Road Chowk',
    lane: 'civic',
    lat: 20.9278,
    lng: 77.7728,
    districtDisplayLat: 20.922,
    districtDisplayLng: 77.825,
    deviceId: 'JNC-CAMP',
    displayDeviceId: 'SIG-JN06',
    subsystem: 'Cantonment Avenue',
    baselineMetricLabel: 'Junction Flow',
    baselineMetricValue: '9 veh · 35 km/h',
    cpuPercent: 15.9,
    memoryMb: 138,
    latencyP95Ms: 0.064,
    modelVersion: 'edge-onnx-int8-v1',
    baselineScore: 0.12,
  },
  {
    id: 'WTR-STR-AMR',
    displayId: 'AMR-UTL-01',
    name: 'Wadali Water & Streetlight Node',
    lane: 'civic',
    lat: 20.926,
    lng: 77.785,
    districtDisplayLat: 20.956,
    districtDisplayLng: 77.872,
    deviceId: 'STR-AMR-EAST01',
    displayDeviceId: 'UTL-01',
    subsystem: 'Corridor Lights & Reservoir',
    baselineMetricLabel: 'Resource Load',
    baselineMetricValue: '6.5 kW (dim 35%) · 72% tank',
    cpuPercent: 15.2,
    memoryMb: 135,
    latencyP95Ms: 0.063,
    modelVersion: 'edge-onnx-int8-v1',
    baselineScore: 0.11,
  },

  // Hub (1 Control + Federation Hub — Purple #A855F7)
  {
    id: 'AMR-FED-HUB',
    displayId: 'AMR-HUB',
    name: 'Control + Federation Hub',
    lane: 'hub',
    lat: 20.9355,
    lng: 77.7585,
    districtDisplayLat: 20.946,
    districtDisplayLng: 77.765,
    deviceId: 'HUB-AMRAVATI-01',
    displayDeviceId: 'AMR-HUB',
    subsystem: 'Flower DP + SecAgg Coordinator',
    baselineMetricLabel: 'Federation Status',
    baselineMetricValue: 'TLS + X25519 + Ed25519',
    cpuPercent: 28.0,
    memoryMb: 210,
    latencyP95Ms: 4.12,
    modelVersion: 'global-v1.0',
    baselineScore: 0.0,
  },
];

export const DISPLAY_ID_MAP: Record<string, string> = {
  ...Object.fromEntries(AMRAVATI_SITES.map((s) => [s.id, s.displayId])),
  ...Object.fromEntries(AMRAVATI_SITES.map((s) => [s.deviceId, s.displayDeviceId])),
  SR: 'AMR-SUB-03',
  ER: 'AMR-SUB-04',
  NER: 'AMR-SUB-05',
  'CIV-AMR-CITY01': 'AMR-JN-01',
};

export function getDisplayId(internalId: string): string {
  return DISPLAY_ID_MAP[internalId] ?? internalId;
}

export function sanitizeDisplayText(text: string): string {
  let out = text;
  const replacements: Array<[RegExp, string]> = [
    [/CASE-NR-MTR-NR-001/g, 'CASE-AMR-SUB01'],
    [/MTR-NR-001/g, 'MTR-SUB01-01'],
    [/MTR-WR-001/g, 'MTR-SUB02-01'],
    [/MTR-TEX-01/g, 'MOTOR-IND01-01'],
    [/IND-AMR-TEX01/g, 'AMR-IND-01'],
    [/IND-AMR-COLD02/g, 'AMR-IND-02'],
    [/IND-AMR-PUMP03/g, 'AMR-IND-03'],
    [/CIV-AMR-CITY01/g, 'AMR-JN-01'],
    [/STR-AMR-EAST01/g, 'UTL-01'],
    [/JNC-RAJKAMAL/g, 'AMR-JN-01'],
    [/JNC-IRWIN/g, 'AMR-JN-02'],
    [/JNC-JAISTAMBH/g, 'AMR-JN-03'],
    [/JNC-PANCHAVATI/g, 'AMR-JN-04'],
    [/JNC-GADGE/g, 'AMR-JN-05'],
    [/JNC-CAMP/g, 'AMR-JN-06'],
    [/AMR-FED-HUB/g, 'AMR-HUB'],
    [/\bNR\b/g, 'AMR-SUB-01'],
    [/\bWR\b/g, 'AMR-SUB-02'],
    [/\bSR\b/g, 'AMR-SUB-03'],
    [/\bER\b/g, 'AMR-SUB-04'],
    [/\bNER\b/g, 'AMR-SUB-05'],
  ];
  for (const [pattern, replacement] of replacements) {
    out = out.replace(pattern, replacement);
  }
  return out;
}

export type ScenarioId = 'energy_tamper' | 'industrial_wear' | 'civic_congestion';

export interface ScenarioEvidence24h {
  metricTitle: string;
  unit: string;
  /** 24 hourly points (00:00..23:00), deterministic simulated baseline vs observed */
  baseline: number[];
  observed: number[];
  anomalyStartHour: number;
  anomalyEndHour: number;
}

export interface ScenarioSpec {
  id: ScenarioId;
  label: string;
  shortLabel: 'Energy' | 'Industrial' | 'Civic';
  vertical: Vertical;
  targetSiteId: string;
  targetDisplayId: string;
  targetDeviceId: string;
  targetDisplayDeviceId: string;
  faultName: string;
  senseReadingText: string;
  detectSummary: string;
  detectScore: number;
  detectLatencyMs: number;
  decisionId: string;
  decisionTitle: string;
  actionCommand: string;
  confidence: number;
  topFeatures: string[];
  expectedBenefit: string;
  afterActionText: string;
  afterActionMetricValue: string;
  evidence24h: ScenarioEvidence24h;
  kpiDelta: {
    downtimeAvoidedMin: number;
    delayReductionPct: number;
    theftCasesOpened: number;
    energySavedKwh: number;
  };
}

export const SCENARIOS: Record<ScenarioId, ScenarioSpec> = {
  energy_tamper: {
    id: 'energy_tamper',
    label: 'A · Energy: Meter Tampering',
    shortLabel: 'Energy',
    vertical: 'energy',
    targetSiteId: 'NR',
    targetDisplayId: 'AMR-SUB-01',
    targetDeviceId: 'MTR-NR-001',
    targetDisplayDeviceId: 'MTR-SUB01-01',
    faultName: 'bypass',
    senseReadingText:
      'Simulated 24-hr window emitted at AMR-SUB-01 (MTR-SUB01-01): sudden 78% night drop (0.85 kW vs 3.9 kW baseline).',
    detectSummary: 'Local Energy ONNX INT8 flags bypass tamper locally; no raw kWh leaves AMR-SUB-01 enclave.',
    detectScore: 0.89,
    detectLatencyMs: 0.067,
    decisionId: 'DEC-ENE-REPLAY02',
    decisionTitle: 'Open Theft Case & Isolate Bypass Path (AMR-SUB-01)',
    actionCommand: 'isolate_feeder',
    confidence: 0.951,
    topFeatures: ['night_to_day_ratio (0.62)', 'peak_drop_delta (0.24)', 'zero_fraction (0.14)'],
    expectedBenefit: 'Opens forensic inspection CASE-AMR-SUB01 and saves 18.0 kWh non-technical loss.',
    afterActionText: 'Feeder path flagged & isolated; AMR-SUB-01 load stabilized at 0.00 kW and theft case logged.',
    afterActionMetricValue: 'Isolated · 0.00 kW (Bypass cut)',
    evidence24h: {
      metricTitle: '24h Feeder Load (kW) — Baseline vs Bypassed Meter',
      unit: 'kW',
      baseline: [3.8, 3.7, 3.6, 3.5, 3.6, 3.9, 4.4, 4.9, 5.2, 5.0, 4.7, 4.6, 4.8, 4.9, 4.7, 4.8, 5.1, 5.5, 5.8, 5.4, 4.9, 4.5, 4.2, 3.9],
      observed: [3.8, 0.9, 0.82, 0.85, 0.88, 0.92, 4.1, 4.8, 5.1, 4.9, 4.7, 4.6, 4.7, 4.8, 4.7, 4.8, 5.0, 5.4, 5.7, 5.3, 4.8, 4.4, 4.1, 3.8],
      anomalyStartHour: 1,
      anomalyEndHour: 5,
    },
    kpiDelta: {
      downtimeAvoidedMin: 0,
      delayReductionPct: 0,
      theftCasesOpened: 1,
      energySavedKwh: 18.0,
    },
  },
  industrial_wear: {
    id: 'industrial_wear',
    label: 'B · Industrial: Bearing Wear',
    shortLabel: 'Industrial',
    vertical: 'industrial',
    targetSiteId: 'IND-AMR-TEX01',
    targetDisplayId: 'AMR-IND-01',
    targetDeviceId: 'MTR-TEX-01',
    targetDisplayDeviceId: 'MOTOR-IND01-01',
    faultName: 'bearing_wear',
    senseReadingText:
      'Simulated MIDC spinning motor at AMR-IND-01 streams vib RMS 6.42 mm/s, temp 89.5°C, 1468 RPM.',
    detectSummary: 'Local Industrial ONNX INT8 detects bearing wear surge and predicts 19.2h Remaining Useful Life.',
    detectScore: 0.84,
    detectLatencyMs: 0.065,
    decisionId: 'DEC-IND-REPLAY01',
    decisionTitle: 'Maintenance Work Order: Emergency Motor Stop (AMR-IND-01)',
    actionCommand: 'stop_motor',
    confidence: 0.903,
    topFeatures: ['vibration_kurtosis (0.48)', 'rul_hours_drop (0.34)', 'temp_rise (0.18)'],
    expectedBenefit: 'Prevents ~95 min unplanned spinning-line downtime and saves 18.0 kWh wasted friction draw.',
    afterActionText: 'Actuator stopped AMR-IND-01 safely: 1468 RPM -> 0 RPM, vib RMS -> 0.02 mm/s, wear paused.',
    afterActionMetricValue: '0 RPM · 0.02 mm/s (Safed)',
    evidence24h: {
      metricTitle: '24h Vibration RMS (mm/s) — Healthy vs Bearing Wear',
      unit: 'mm/s',
      baseline: [2.0, 2.05, 2.1, 2.08, 2.1, 2.12, 2.15, 2.1, 2.14, 2.12, 2.1, 2.08, 2.11, 2.13, 2.12, 2.1, 2.14, 2.12, 2.1, 2.09, 2.11, 2.1, 2.08, 2.1],
      observed: [2.1, 2.1, 2.2, 2.2, 2.3, 2.4, 2.5, 2.7, 2.8, 3.0, 3.2, 3.5, 3.8, 4.1, 4.4, 4.8, 5.1, 5.4, 5.7, 6.0, 6.2, 6.3, 6.4, 6.42],
      anomalyStartHour: 15,
      anomalyEndHour: 23,
    },
    kpiDelta: {
      downtimeAvoidedMin: 95,
      delayReductionPct: 0,
      theftCasesOpened: 0,
      energySavedKwh: 18.0,
    },
  },
  civic_congestion: {
    id: 'civic_congestion',
    label: 'C · Civic: Junction Congestion',
    shortLabel: 'Civic',
    vertical: 'civic',
    targetSiteId: 'JNC-RAJKAMAL',
    targetDisplayId: 'AMR-JN-01',
    targetDeviceId: 'JNC-RAJKAMAL',
    targetDisplayDeviceId: 'SIG-JN01',
    faultName: 'accident',
    senseReadingText:
      'Simulated loop counter at AMR-JN-01 (Rajkamal Chowk) reports 28.4 veh queue, avg speed dropped to 14.2 km/h.',
    detectSummary: 'Local Civic ONNX INT8 detects bottleneck build-up at AMR-JN-01 under 0.07 ms.',
    detectScore: 0.78,
    detectLatencyMs: 0.067,
    decisionId: 'DEC-CIV-REPLAY03',
    decisionTitle: 'Webster Adaptive Signal Split Plan (AMR-JN-01)',
    actionCommand: 'update_signal_timing',
    confidence: 0.878,
    topFeatures: ['queue_length (0.68)', 'speed_drop (0.32)'],
    expectedBenefit: 'Reallocates NS green phase 45% -> 62%, cutting junction delay by 18.4% (42.1s -> 34.2s).',
    afterActionText: 'Signal controller at AMR-JN-01 updated to 62% NS green; queue dropped 28.4 -> 17.6 veh, speed +32%.',
    afterActionMetricValue: '17.6 veh · 62% NS green (-18.4% delay)',
    evidence24h: {
      metricTitle: '24h Queue Length (veh) — Normal Flow vs Peak Bottleneck',
      unit: 'veh',
      baseline: [4, 3, 2, 2, 3, 4, 6, 9, 13, 14, 13, 12, 12, 13, 12, 13, 15, 17, 18, 16, 13, 10, 7, 5],
      observed: [4, 3, 2, 2, 3, 4, 6, 9, 14, 15, 14, 13, 13, 14, 15, 17, 21, 25.4, 28.4, 27.6, 24.1, 18.0, 11.0, 7.0],
      anomalyStartHour: 16,
      anomalyEndHour: 20,
    },
    kpiDelta: {
      downtimeAvoidedMin: 0,
      delayReductionPct: 18.4,
      theftCasesOpened: 0,
      energySavedKwh: 12.5,
    },
  },
};

export interface CycleStepMeta {
  step: 1 | 2 | 3 | 4 | 5 | 6 | 7;
  shortTitle: string;
  railLabel: string;
  sentence: string;
}

export const CYCLE_STEPS: CycleStepMeta[] = [
  { step: 1, shortTitle: 'Sense', railLabel: 'Sense', sentence: 'Simulated site sensors emit local readings inside the enclave.' },
  { step: 2, shortTitle: 'Detect at edge', railLabel: 'Detect', sentence: 'Local ONNX INT8 model scores the window and fires an enclave alert.' },
  { step: 3, shortTitle: 'Learn privately', railLabel: 'Learn', sentence: 'Clipped, X25519-masked gradients travel node to hub with zero raw bytes sent.' },
  { step: 4, shortTitle: 'Aggregate', railLabel: 'Aggregate', sentence: 'Hub aggregates masked updates with Gaussian DP noise and bumps model version.' },
  { step: 5, shortTitle: 'Decide', railLabel: 'Decide', sentence: 'Decision Engine attaches confidence, top features, and expected benefit.' },
  { step: 6, shortTitle: 'Approve and act', railLabel: 'Approve', sentence: 'Role-gated approval dispatches an actuator command to change site telemetry.' },
  { step: 7, shortTitle: 'Measure', railLabel: 'Measure', sentence: 'Impact KPIs update honestly and record raw bytes kept off the wire.' },
];
