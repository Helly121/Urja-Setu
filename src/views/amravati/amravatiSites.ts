import type { Vertical } from '../../types/platform';

export type AmravatiLane = Vertical | 'hub';

export interface AmravatiSite {
  id: string;
  name: string;
  lane: AmravatiLane;
  /** APPROXIMATE / ILLUSTRATIVE coordinates for demonstration — verify before field deployment */
  lat: number;
  /** APPROXIMATE / ILLUSTRATIVE coordinates for demonstration — verify before field deployment */
  lng: number;
  deviceId: string;
  subsystem: string;
  baselineMetricLabel: string;
  baselineMetricValue: string;
  cpuPercent: number;
  memoryMb: number;
  latencyP95Ms: number;
  modelVersion: string;
  baselineScore: number;
}

/**
 * APPROXIMATE / ILLUSTRATIVE Amravati district & city edge node locations.
 * All telemetry, alerts, and actuator responses on these sites are SIMULATED.
 */
export const AMRAVATI_SITES: AmravatiSite[] = [
  // Energy (5 feeder / substation edge nodes across Amravati district — Teal #14B8A6)
  {
    id: 'NR',
    name: 'Amravati Feeder Substation',
    lane: 'energy',
    lat: 20.931,
    lng: 77.742,
    deviceId: 'MTR-NR-001',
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
    name: 'Badnera Feeder Substation',
    lane: 'energy',
    lat: 20.892,
    lng: 77.746,
    deviceId: 'MTR-WR-001',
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
    name: 'Achalpur Substation',
    lane: 'energy',
    lat: 21.257,
    lng: 77.51,
    deviceId: 'MTR-ACH-001',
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
    name: 'Daryapur Substation',
    lane: 'energy',
    lat: 20.923,
    lng: 77.326,
    deviceId: 'MTR-DAR-001',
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
    name: 'Morshi Substation',
    lane: 'energy',
    lat: 21.326,
    lng: 78.012,
    deviceId: 'MTR-MOR-001',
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
    name: 'MIDC Amravati Spinning Mill',
    lane: 'industrial',
    lat: 20.905,
    lng: 77.781,
    deviceId: 'MTR-TEX-01',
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
    name: 'Textile Park Nandgaon Peth',
    lane: 'industrial',
    lat: 21.012,
    lng: 77.808,
    deviceId: 'MTR-CLD-01',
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
    name: 'Achalpur MIDC Pump House',
    lane: 'industrial',
    lat: 21.242,
    lng: 77.532,
    deviceId: 'PMP-WTR-01',
    subsystem: 'Effluent Lift Pump',
    baselineMetricLabel: 'Pump Telemetry',
    baselineMetricValue: '2940 RPM · 2.0 mm/s',
    cpuPercent: 17.5,
    memoryMb: 146,
    latencyP95Ms: 0.064,
    modelVersion: 'edge-onnx-int8-v1',
    baselineScore: 0.15,
  },

  // Civic (6 city junctions + 1 water/streetlight corridor — Blue #38BDF8)
  {
    id: 'JNC-RAJKAMAL',
    name: 'Rajkamal Chowk',
    lane: 'civic',
    lat: 20.9319,
    lng: 77.7523,
    deviceId: 'JNC-RAJKAMAL',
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
    name: 'Irwin Chowk',
    lane: 'civic',
    lat: 20.9374,
    lng: 77.7575,
    deviceId: 'JNC-IRWIN',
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
    name: 'Jaistambh Chowk',
    lane: 'civic',
    lat: 20.9333,
    lng: 77.7501,
    deviceId: 'JNC-JAISTAMBH',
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
    name: 'Panchwati Chowk',
    lane: 'civic',
    lat: 20.9426,
    lng: 77.7681,
    deviceId: 'JNC-PANCHAVATI',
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
    name: 'Gadge Nagar Chowk',
    lane: 'civic',
    lat: 20.9465,
    lng: 77.7629,
    deviceId: 'JNC-GADGE',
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
    name: 'Camp Road Chowk',
    lane: 'civic',
    lat: 20.9278,
    lng: 77.7728,
    deviceId: 'JNC-CAMP',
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
    name: 'Wadali Water & Streetlight Node',
    lane: 'civic',
    lat: 20.926,
    lng: 77.785,
    deviceId: 'STR-AMR-EAST01',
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
    name: 'Control + Federation Hub',
    lane: 'hub',
    lat: 20.9355,
    lng: 77.7585,
    deviceId: 'HUB-AMRAVATI-01',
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

export type ScenarioId = 'energy_tamper' | 'industrial_wear' | 'civic_congestion';

export interface ScenarioSpec {
  id: ScenarioId;
  label: string;
  vertical: Vertical;
  targetSiteId: string;
  targetDeviceId: string;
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
    vertical: 'energy',
    targetSiteId: 'NR',
    targetDeviceId: 'MTR-NR-001',
    faultName: 'bypass',
    senseReadingText: 'Simulated 24-hr window emitted at MTR-NR-001: sudden 78% night drop (0.85 kW vs 3.9 kW baseline).',
    detectSummary: 'Local Energy ONNX INT8 flags bypass tamper locally; no raw kWh leaves NR enclave.',
    detectScore: 0.89,
    detectLatencyMs: 0.067,
    decisionId: 'DEC-ENE-REPLAY02',
    decisionTitle: 'Open Theft Case & Isolate Bypass Path (MTR-NR-001)',
    actionCommand: 'isolate_feeder',
    confidence: 0.951,
    topFeatures: ['night_to_day_ratio (0.62)', 'peak_drop_delta (0.24)', 'zero_fraction (0.14)'],
    expectedBenefit: 'Opens forensic inspection CASE-NR-MTR-NR-001 and saves 18.0 kWh non-technical loss.',
    afterActionText: 'Feeder path flagged & isolated; MTR-NR-001 load stabilized at 0.00 kW and theft case logged.',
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
    vertical: 'industrial',
    targetSiteId: 'IND-AMR-TEX01',
    targetDeviceId: 'MTR-TEX-01',
    faultName: 'bearing_wear',
    senseReadingText: 'Simulated MIDC spinning motor MTR-TEX-01 streams vib RMS 6.42 mm/s, temp 89.5°C, 1468 RPM.',
    detectSummary: 'Local Industrial ONNX INT8 detects bearing wear surge and predicts 19.2h Remaining Useful Life.',
    detectScore: 0.84,
    detectLatencyMs: 0.065,
    decisionId: 'DEC-IND-REPLAY01',
    decisionTitle: 'Maintenance Work Order: Emergency Motor Stop (MTR-TEX-01)',
    actionCommand: 'stop_motor',
    confidence: 0.903,
    topFeatures: ['vibration_kurtosis (0.48)', 'rul_hours_drop (0.34)', 'temp_rise (0.18)'],
    expectedBenefit: 'Prevents ~95 min unplanned spinning-line downtime and saves 18.0 kWh wasted friction draw.',
    afterActionText: 'Actuator stopped MTR-TEX-01 safely: 1468 RPM -> 0 RPM, vib RMS -> 0.02 mm/s, wear paused.',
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
    vertical: 'civic',
    targetSiteId: 'JNC-RAJKAMAL',
    targetDeviceId: 'JNC-RAJKAMAL',
    faultName: 'accident',
    senseReadingText: 'Simulated loop counter at Rajkamal Chowk reports 28.4 veh queue, avg speed dropped to 14.2 km/h.',
    detectSummary: 'Local Civic ONNX INT8 detects bottleneck build-up at JNC-RAJKAMAL under 0.07 ms.',
    detectScore: 0.78,
    detectLatencyMs: 0.067,
    decisionId: 'DEC-CIV-REPLAY03',
    decisionTitle: 'Webster Adaptive Signal Split Plan (JNC-RAJKAMAL)',
    actionCommand: 'update_signal_timing',
    confidence: 0.878,
    topFeatures: ['queue_length (0.68)', 'speed_drop (0.32)'],
    expectedBenefit: 'Reallocates NS green phase 45% -> 62%, cutting junction delay by 18.4% (42.1s -> 34.2s).',
    afterActionText: 'Signal controller updated to 62% NS green; queue dropped 28.4 -> 17.6 veh, speed +32%.',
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
  sentence: string;
}

export const CYCLE_STEPS: CycleStepMeta[] = [
  { step: 1, shortTitle: 'Sense', sentence: 'Simulated site sensors emit local readings inside the enclave.' },
  { step: 2, shortTitle: 'Detect at edge', sentence: 'Local ONNX INT8 model scores the window and fires an enclave alert.' },
  { step: 3, shortTitle: 'Learn privately', sentence: 'Clipped, X25519-masked gradients travel node to hub with zero raw bytes sent.' },
  { step: 4, shortTitle: 'Aggregate', sentence: 'Hub aggregates masked updates with Gaussian DP noise and bumps model version.' },
  { step: 5, shortTitle: 'Decide', sentence: 'Decision Engine attaches confidence, top features, and expected benefit.' },
  { step: 6, shortTitle: 'Approve and act', sentence: 'Role-gated approval dispatches an actuator command to change site telemetry.' },
  { step: 7, shortTitle: 'Measure', sentence: 'Impact KPIs update honestly and record raw bytes kept off the wire.' },
];
