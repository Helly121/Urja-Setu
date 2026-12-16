/**
 * caseStore.ts
 * 
 * Shared in-memory state store for Anomaly Resolution Center cases.
 * Cases created from Anomaly Intelligence appear in Investigations & Reports.
 * 
 * This is a simple singleton store (no backend, no localStorage) —
 * data persists within the browser session only.
 * 
 * All data is synthetic/simulated. Anomaly scores are investigative
 * signals, not proof of any wrongdoing.
 */

import streamReplayData from '../data/streamReplay.json';
import { STATE_TO_REGION_MAP } from '../constants/gridData';

export type CaseStatus =
  | 'Detected'
  | 'Under Review'
  | 'Investigation Created'
  | 'Awaiting Verification'
  | 'Resolved'
  | 'False Alarm'
  | 'Inconclusive';

export type ResolutionOutcome =
  | 'Meter fault confirmed'
  | 'Communication error'
  | 'Normal seasonal variation'
  | 'Field inspection requested'
  | 'False positive — no action'
  | 'Inconclusive — further monitoring'
  | 'Other';

export type RecommendationId =
  | 'verify-readings'
  | 'check-comms'
  | 'compare-historical'
  | 'request-inspection'
  | 'cross-check-billing'
  | 'flag-for-audit';

export interface CaseRecommendation {
  id: RecommendationId;
  label: string;
  description: string;
  completed: boolean;
}

export interface CaseNote {
  id: string;
  author: string;
  timestamp: string;
  text: string;
}

export interface CaseTimelineEvent {
  id: string;
  timestamp: string;
  type: 'status-change' | 'note' | 'action' | 'investigation' | 'resolution';
  label: string;
  detail?: string;
  actor?: string;
}

export type CaseScope = 'india' | 'amravati';
export type CaseVertical = 'energy' | 'industrial' | 'civic';

export interface AnomalyCase {
  caseId: string;
  /** Report scope: national India grid vs Amravati District edge fabric */
  scope?: CaseScope;
  /** Vertical lane for multi-vertical Amravati reports */
  vertical?: CaseVertical;
  /** Stream record id from streamReplay.json */
  recordId: number;
  region: string;
  regionName: string;
  /** DP-FedAvg model score 0-1 */
  score: number;
  /** Ground truth label (0=normal, 1=anomaly) from dataset */
  groundTruthLabel: number;
  /** Synthetic meter ID derived deterministically from record id */
  meterId: string;
  /** Synthetic district derived deterministically */
  district: string;
  /** Synthetic state derived deterministically */
  state: string;
  hourlyLoad: number[];
  status: CaseStatus;
  createdAt: string;
  updatedAt: string;
  recommendations: CaseRecommendation[];
  notes: CaseNote[];
  timeline: CaseTimelineEvent[];
  resolutionOutcome?: ResolutionOutcome;
  resolutionNote?: string;
  investigationRef?: string;
  assignee?: string;
  tags: string[];
  anomalyType: string;
  isSimulated: true;
}

export const INDIA_ASSIGNEES = [
  'Unassigned',
  'Arvind Nair (Sr. Grid Analyst)',
  'Meenakshi Sundaram (DISCOM Audit)',
  'Rajeshwar Tiwari (Northern Circle Ops)',
  'Harpreet Gill (Smart Meter Comms)',
  'Debashis Chatterjee (Eastern Feeder Eng.)',
  'Kiran Deshpande (Western Load Dispatch)',
];

export const AMRAVATI_ASSIGNEES = [
  'Unassigned',
  'Prashant Deshmukh (MSEDCL Circle Lead)',
  'Snehal Kulkarni (Amravati Grid Analyst)',
  'Nitin Yawale (MIDC Maintenance Eng.)',
  'Pallavi Ingole (Smart City Traffic Ops)',
  'Sandeep Wankhade (Melghat Feeder Eng.)',
  'Vaibhav Raut (Achalpur Sub-Div Eng.)',
];

export const AVAILABLE_ASSIGNEES = [
  'Unassigned',
  ...AMRAVATI_ASSIGNEES.slice(1),
  ...INDIA_ASSIGNEES.slice(1),
];

export const AVAILABLE_TAGS = [
  'High Priority',
  'Suspected Bypass',
  'Comms Drop',
  'Industrial Feeder',
  'Commercial Feeder',
  'Residential Cluster',
  'Audit Required',
  'Field Inspection',
];

export function inferAnomalyType(hourlyLoad: number[] = [], score: number): string {
  if (!hourlyLoad || hourlyLoad.length === 0) {
    return score >= 0.7 ? 'Severe Load Deviation' : 'Unusual Consumption Spike';
  }
  const max = Math.max(...hourlyLoad);
  const nightAvg = hourlyLoad.slice(0, 6).reduce((a, b) => a + b, 0) / 6;
  const dayAvg = hourlyLoad.slice(6, 22).reduce((a, b) => a + b, 0) / 16;

  if (max < 0.25) return 'Zero Consumption Drop';
  if (nightAvg > dayAvg * 1.35) return 'Off-Peak Night Surge';
  if (score >= 0.85) return 'Suspected Meter Bypass';
  if (max > 0.9) return 'Peak Load Spike';
  if (score >= 0.6) return 'High Consumption Spike';
  return 'Unusual Consumption Pattern';
}


// ─────────────────────────────────────────────
// Deterministic synthetic helpers
// ─────────────────────────────────────────────

const REGION_STATES: Record<string, string[]> = {
  NR: ['Uttar Pradesh', 'Rajasthan', 'Punjab', 'Haryana', 'Delhi'],
  WR: ['Maharashtra', 'Gujarat', 'Madhya Pradesh', 'Chhattisgarh'],
  SR: ['Karnataka', 'Tamil Nadu', 'Telangana', 'Andhra Pradesh', 'Kerala'],
  ER: ['West Bengal', 'Bihar', 'Jharkhand', 'Odisha'],
  NER: ['Assam', 'Manipur', 'Meghalaya', 'Tripura'],
};

const REGION_NAMES: Record<string, string> = {
  NR: 'Northern',
  WR: 'Western',
  SR: 'Southern',
  ER: 'Eastern',
  NER: 'North-Eastern',
};

const REGION_DISTRICTS: Record<string, string[]> = {
  NR: ['Lucknow', 'Agra', 'Jaipur', 'Ludhiana', 'Gurugram', 'Noida'],
  WR: ['Mumbai', 'Pune', 'Ahmedabad', 'Surat', 'Indore', 'Bhopal'],
  SR: ['Bengaluru', 'Chennai', 'Hyderabad', 'Coimbatore', 'Mysuru', 'Vijayawada'],
  ER: ['Kolkata', 'Patna', 'Dhanbad', 'Bhubaneswar', 'Ranchi'],
  NER: ['Guwahati', 'Silchar', 'Imphal', 'Shillong'],
};

export function deterministicPick<T>(arr: T[], seed: number): T {
  return arr[seed % arr.length];
}

export function buildMeterId(recordId: number, region: string): string {
  return `MTR-${region}-${String(recordId).padStart(4, '0')}`;
}

export function buildCaseId(recordId: number): string {
  return `CASE-ARC-${String(recordId).padStart(5, '0')}`;
}

export function getSyntheticState(region: string, recordId: number): string {
  const states = REGION_STATES[region] ?? ['Unknown'];
  return deterministicPick(states, recordId);
}

export function getSyntheticDistrict(region: string, recordId: number): string {
  const districts = REGION_DISTRICTS[region] ?? ['Unknown'];
  return deterministicPick(districts, recordId + 3); // offset to vary
}

export function getRegionName(region: string): string {
  return REGION_NAMES[region] ?? region;
}

// ─────────────────────────────────────────────
// Default recommendations by anomaly severity
// ─────────────────────────────────────────────

function buildRecommendations(score: number): CaseRecommendation[] {
  const high = score >= 0.7;
  const medium = score >= 0.4;

  const recs: CaseRecommendation[] = [
    {
      id: 'verify-readings',
      label: 'Verify Meter Readings',
      description: 'Cross-check the flagged readings against the raw meter log and adjacent billing periods.',
      completed: false,
    },
    {
      id: 'check-comms',
      label: 'Check Communication Status',
      description: 'Verify that the meter\'s RF/PLC communication link is active and data is not being lost in transit.',
      completed: false,
    },
    {
      id: 'compare-historical',
      label: 'Compare Against Historical Baseline',
      description: 'Review the same meter\'s load profile over the past 30–90 days to distinguish seasonal variation from anomalous behaviour.',
      completed: false,
    },
  ];

  if (medium) {
    recs.push({
      id: 'cross-check-billing',
      label: 'Cross-Check Billing Records',
      description: 'Compare flagged consumption with DISCOM billing data to identify discrepancies that may warrant a field visit.',
      completed: false,
    });
  }

  if (high) {
    recs.push({
      id: 'request-inspection',
      label: 'Request Technical Field Inspection',
      description: 'Escalate to the field operations team for an on-site inspection of the meter hardware and seals.',
      completed: false,
    });
    recs.push({
      id: 'flag-for-audit',
      label: 'Flag for Revenue Audit',
      description: 'Mark this case for inclusion in the DISCOM\'s periodic revenue protection audit cycle.',
      completed: false,
    });
  }

  return recs;
}

// ─────────────────────────────────────────────
// Store
// ─────────────────────────────────────────────

class CaseStore {
  private cases: Map<string, AnomalyCase> = new Map();
  private listeners: Array<() => void> = [];

  constructor() {
    this.seedInitialCases();
    this.seedAmravatiCases();
  }

  /**
   * Seed initial cases from the held-out stream replay dataset
   * so the Anomaly Resolution Center has realistic cases on load.
   */
  private seedInitialCases(): void {
    try {
      const raw: any = streamReplayData;
      const records = (Array.isArray(raw)
        ? raw
        : raw?.stream ?? raw?.records ?? raw?.samples ?? []) as Array<{
          id: number;
          region: string;
          label: number;
          score: number;
          hourly_load: number[];
        }>;

      if (!records || records.length === 0) return;

      // Take top 25 highest anomaly scores
      const topRecords = [...records].sort((a, b) => b.score - a.score).slice(0, 25);

      const sampleStatuses: CaseStatus[] = [
        'Detected',
        'Under Review',
        'Investigation Created',
        'Awaiting Verification',
        'Under Review',
        'Detected',
        'Resolved',
        'False Alarm',
      ];

      const sampleAssignees = [
        'Rajeshwar Tiwari (Northern Circle Ops)',
        'Arvind Nair (Sr. Grid Analyst)',
        'Meenakshi Sundaram (DISCOM Audit)',
        'Harpreet Gill (Smart Meter Comms)',
        'Debashis Chatterjee (Eastern Feeder Eng.)',
        'Kiran Deshpande (Western Load Dispatch)',
        'Unassigned',
      ];

      topRecords.forEach((rec, idx) => {
        const c = this.openCase(rec);
        c.scope = 'india';
        c.vertical = 'energy';
        // Vary statuses and assignees for initial triage queue
        const assignedStatus = sampleStatuses[idx % sampleStatuses.length];
        const assignedPerson = sampleAssignees[idx % sampleAssignees.length];

        c.status = assignedStatus;
        c.assignee = assignedPerson;

        // If high score, tag it
        if (rec.score >= 0.85) {
          c.tags = ['High Priority', 'Suspected Bypass'];
        } else if (rec.score >= 0.65) {
          c.tags = ['Audit Required'];
        } else {
          c.tags = ['Field Inspection'];
        }

        // Add some realistic notes on a few cases
        if (idx === 1) {
          c.notes.push({
            id: `seed-note-1`,
            author: 'Arvind Nair (Sr. Grid Analyst)',
            timestamp: new Date(Date.now() - 3600000 * 4).toISOString(),
            text: 'Telemetry shows sudden 82% drop in daytime load while neighbor meters remain constant. Cross-referencing billing history.',
          });
        } else if (idx === 3) {
          c.notes.push({
            id: `seed-note-2`,
            author: 'Rajeshwar Tiwari (Northern Circle Ops)',
            timestamp: new Date(Date.now() - 3600000 * 2).toISOString(),
            text: 'Inspection dispatch ticket #DISP-9842 logged with local circle office.',
          });
        }
      });
    } catch (e) {
      console.warn('Failed to seed initial cases:', e);
    }
  }

  /**
   * Seed deterministic Amravati District Edge AI investigation reports across
   * Energy substations, Industrial IIoT plants, and Civic traffic/utility enclaves.
   */
  private seedAmravatiCases(): void {
    const specs: Array<{
      seq: number;
      siteId: string;
      locality: string;
      vertical: CaseVertical;
      anomalyType: string;
      score: number;
      status: CaseStatus;
      assignee: string;
      tags: string[];
      hoursAgo: number;
      peakHours: [number, number];
      note: string;
    }> = [
      {
        seq: 1,
        siteId: 'AMR-SUB-02',
        locality: 'Badnera',
        vertical: 'energy',
        anomalyType: 'Suspected Meter Bypass',
        score: 0.942,
        status: 'Detected',
        assignee: 'Prashant Deshmukh (MSEDCL Circle Lead)',
        tags: ['High Priority', 'Suspected Bypass', 'Amravati Edge'],
        hoursAgo: 2,
        peakHours: [1, 5],
        note: 'Badnera 33kV feeder enclave detected sustained 38% daytime draw drop with nocturnal bypass spike (0 B raw data sent).',
      },
      {
        seq: 2,
        siteId: 'AMR-IND-01',
        locality: 'MIDC Amravati',
        vertical: 'industrial',
        anomalyType: 'Bearing Wear Vibration',
        score: 0.916,
        status: 'Investigation Created',
        assignee: 'Nitin Yawale (MIDC Maintenance Eng.)',
        tags: ['High Priority', 'Industrial Feeder', 'Audit Required'],
        hoursAgo: 4,
        peakHours: [13, 18],
        note: 'Motor M-04 RMS vibration reached 6.8 mm/s and winding temp 82 C; RUL dropped below 36h threshold.',
      },
      {
        seq: 3,
        siteId: 'AMR-JN-01',
        locality: 'Rajkamal Chowk',
        vertical: 'civic',
        anomalyType: 'Peak Queue Bottleneck',
        score: 0.884,
        status: 'Under Review',
        assignee: 'Pallavi Ingole (Smart City Traffic Ops)',
        tags: ['High Priority', 'Field Inspection'],
        hoursAgo: 5,
        peakHours: [17, 21],
        note: 'Evening peak queue length hit 28.4 veh/lane; adaptive signal retiming projected to cut delay by 26%.',
      },
      {
        seq: 4,
        siteId: 'AMR-SUB-05',
        locality: 'Warud',
        vertical: 'energy',
        anomalyType: 'Feeder Phase Imbalance',
        score: 0.858,
        status: 'Awaiting Verification',
        assignee: 'Snehal Kulkarni (Amravati Grid Analyst)',
        tags: ['High Priority', 'Audit Required'],
        hoursAgo: 8,
        peakHours: [10, 15],
        note: 'Agricultural cold-chain feeder imbalance at Warud 132kV substation exceeds 18% phase delta.',
      },
      {
        seq: 5,
        siteId: 'AMR-IND-02',
        locality: 'Nandgaon Peth',
        vertical: 'industrial',
        anomalyType: 'Motor Thermal Overload',
        score: 0.831,
        status: 'Under Review',
        assignee: 'Nitin Yawale (MIDC Maintenance Eng.)',
        tags: ['Industrial Feeder', 'Field Inspection'],
        hoursAgo: 11,
        peakHours: [14, 19],
        note: 'Textile Park spinning line current surge +14 A above nominal rated load for 3 consecutive windows.',
      },
      {
        seq: 6,
        siteId: 'AMR-SUB-03',
        locality: 'Achalpur',
        vertical: 'energy',
        anomalyType: 'Off-Peak Night Surge',
        score: 0.804,
        status: 'Detected',
        assignee: 'Vaibhav Raut (Achalpur Sub-Div Eng.)',
        tags: ['Suspected Bypass', 'Audit Required'],
        hoursAgo: 14,
        peakHours: [0, 4],
        note: 'Achalpur feeder recorded repeated 02:00-04:00 surge disconnected from scheduled agricultural tariff hours.',
      },
      {
        seq: 7,
        siteId: 'AMR-JN-02',
        locality: 'Irwin Chowk',
        vertical: 'civic',
        anomalyType: 'Signal Phase Desync',
        score: 0.779,
        status: 'Resolved',
        assignee: 'Pallavi Ingole (Smart City Traffic Ops)',
        tags: ['Field Inspection'],
        hoursAgo: 20,
        peakHours: [9, 12],
        note: 'Webster green-wave cycle split adjusted (+12s NS corridor); verified queue recovery in subsequent telemetry.',
      },
      {
        seq: 8,
        siteId: 'AMR-IND-03',
        locality: 'Achalpur MIDC',
        vertical: 'industrial',
        anomalyType: 'Rotor Imbalance Alert',
        score: 0.742,
        status: 'Under Review',
        assignee: 'Vaibhav Raut (Achalpur Sub-Div Eng.)',
        tags: ['Industrial Feeder'],
        hoursAgo: 24,
        peakHours: [11, 16],
        note: 'Vibration kurtosis elevated to 4.9 on compressor unit C-02 at Achalpur MIDC.',
      },
      {
        seq: 9,
        siteId: 'AMR-SUB-04',
        locality: 'Daryapur',
        vertical: 'energy',
        anomalyType: 'Zero Consumption Drop',
        score: 0.718,
        status: 'Detected',
        assignee: 'Prashant Deshmukh (MSEDCL Circle Lead)',
        tags: ['Comms Drop', 'Audit Required'],
        hoursAgo: 28,
        peakHours: [18, 22],
        note: 'Commercial meter cluster dropped to near-zero during evening tariff hours while upstream feeder load stayed steady.',
      },
      {
        seq: 10,
        siteId: 'AMR-IND-01',
        locality: 'Dhamangaon Railway',
        vertical: 'industrial',
        anomalyType: 'Rail Sidings Transformer Heat',
        score: 0.684,
        status: 'Investigation Created',
        assignee: 'Nitin Yawale (MIDC Maintenance Eng.)',
        tags: ['Industrial Feeder', 'Audit Required'],
        hoursAgo: 32,
        peakHours: [13, 17],
        note: 'Oil temperature excursion (+11 C over baseline) logged on warehouse freight feeder.',
      },
      {
        seq: 11,
        siteId: 'AMR-UTL-01',
        locality: 'Chikhaldara',
        vertical: 'civic',
        anomalyType: 'Water Pump Peak Draw',
        score: 0.642,
        status: 'Resolved',
        assignee: 'Sandeep Wankhade (Melghat Feeder Eng.)',
        tags: ['Field Inspection'],
        hoursAgo: 38,
        peakHours: [18, 21],
        note: 'Rescheduled reservoir pumping off peak tariff window; saved 19.4% daily pump energy.',
      },
      {
        seq: 12,
        siteId: 'AMR-SUB-03',
        locality: 'Dharni',
        vertical: 'energy',
        anomalyType: 'Microgrid Voltage Sag',
        score: 0.615,
        status: 'Awaiting Verification',
        assignee: 'Sandeep Wankhade (Melghat Feeder Eng.)',
        tags: ['Field Inspection'],
        hoursAgo: 44,
        peakHours: [19, 22],
        note: 'Melghat remote feeder voltage sag detected locally during SQLite store-and-forward buffer window.',
      },
      {
        seq: 13,
        siteId: 'AMR-JN-04',
        locality: 'Panchwati Chowk',
        vertical: 'civic',
        anomalyType: 'Arterial Congestion Spike',
        score: 0.562,
        status: 'False Alarm',
        assignee: 'Pallavi Ingole (Smart City Traffic Ops)',
        tags: ['Residential Cluster'],
        hoursAgo: 52,
        peakHours: [17, 19],
        note: 'Temporary market procession cleared within 20 minutes; no signal plan change needed.',
      },
      {
        seq: 14,
        siteId: 'AMR-SUB-05',
        locality: 'Morshi',
        vertical: 'energy',
        anomalyType: 'Harmonic Load Distortion',
        score: 0.495,
        status: 'Under Review',
        assignee: 'Unassigned',
        tags: ['Audit Required'],
        hoursAgo: 60,
        peakHours: [10, 14],
        note: 'Mild harmonic distortion observed across irrigation pump cluster; monitoring next 24h window.',
      },
    ];

    specs.forEach((s) => {
      const caseId = `CASE-AMR-${String(s.seq).padStart(5, '0')}`;
      if (this.cases.has(caseId)) return;

      const createdAt = new Date(Date.now() - s.hoursAgo * 3600000).toISOString();
      const hourlyLoad: number[] = [];
      for (let h = 0; h < 24; h++) {
        let v = 0.28 + 0.16 * Math.sin((h / 24) * Math.PI * 2 - Math.PI / 2);
        if (h >= 9 && h <= 12) v += 0.14;
        if (h >= s.peakHours[0] && h <= s.peakHours[1]) v += 0.42;
        v += (((s.seq * 13 + h * 7) % 9) - 4) / 100;
        hourlyLoad.push(Math.max(0.06, Math.min(0.99, v)));
      }

      const newCase: AnomalyCase = {
        caseId,
        scope: 'amravati',
        vertical: s.vertical,
        recordId: 90000 + s.seq,
        region: 'AMR',
        regionName: 'Amravati District',
        score: s.score,
        groundTruthLabel: s.score >= 0.6 ? 1 : 0,
        meterId: s.siteId,
        district: s.locality,
        state: 'Maharashtra',
        hourlyLoad,
        status: s.status,
        createdAt,
        updatedAt: createdAt,
        recommendations: buildRecommendations(s.score),
        notes: [
          {
            id: `amr-note-${s.seq}`,
            author: 'Edge Enclave Agent',
            timestamp: createdAt,
            text: s.note,
          },
        ],
        timeline: [
          {
            id: `amr-tl-${s.seq}`,
            timestamp: createdAt,
            type: 'status-change',
            label: 'Edge report generated',
            detail: `${s.vertical.toUpperCase()} anomaly flagged locally at ${s.locality} (${s.siteId}). Zero raw data sent off-site.`,
            actor: 'Amravati Edge Fabric',
          },
        ],
        assignee: s.assignee,
        tags: s.tags,
        anomalyType: s.anomalyType,
        isSimulated: true,
      };

      this.cases.set(caseId, newCase);
    });
  }

  subscribe(fn: () => void) {
    this.listeners.push(fn);
    return () => {
      this.listeners = this.listeners.filter((l) => l !== fn);
    };
  }

  private notify() {
    this.listeners.forEach((fn) => fn());
  }

  getCases(): AnomalyCase[] {
    return Array.from(this.cases.values()).sort(
      (a, b) => new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime()
    );
  }

  getCase(caseId: string): AnomalyCase | undefined {
    return this.cases.get(caseId);
  }

  hasCase(recordId: number): boolean {
    return this.cases.has(buildCaseId(recordId));
  }

  /**
   * Retrieve all anomaly cases for a given state & district.
   * If cases don't yet exist in the store, deterministically generates
   * realistic simulated cases based on the district's stream telemetry.
   */
  getDistrictCases(
    state: string,
    district: string,
    districtStats?: { n?: number; flagged?: number; avgScore?: number; trueAnomalies?: number }
  ): AnomalyCase[] {
    const sLower = state.toLowerCase().trim();
    const dLower = district.toLowerCase().trim();

      // 1. Check existing stored cases (India grid scope only so Amravati reports stay separate)
    const existing = this.getCases().filter(
      (c) =>
        (c.scope ?? 'india') === 'india' &&
        c.state.toLowerCase().trim() === sLower &&
        c.district.toLowerCase().trim() === dLower
    );

    if (existing.length >= 2) {
      return existing;
    }

    // 2. Deterministically seed cases for this district based on telemetry
    const countToEnsure = Math.max(existing.length, Math.min(Math.max(districtStats?.flagged ?? 3, 2), 5));
    const baseScore = districtStats?.avgScore ?? 0.68;
    const region = STATE_TO_REGION_MAP[state] ?? 'WR';

    let hash = 0;
    const str = `${state}_${district}`;
    for (let j = 0; j < str.length; j++) {
      hash = ((hash << 5) - hash + str.charCodeAt(j)) | 0;
    }
    const seed = Math.abs(hash);

    const needed = countToEnsure - existing.length;
    for (let i = 0; i < needed; i++) {
      const idx = existing.length + i;
      const recordId = 30000 + (seed % 40000) + idx * 101;
      const caseId = buildCaseId(recordId);

      if (this.cases.has(caseId)) continue;

      // Deterministic score variation
      const scoreVariance = ((((seed + idx * 17) % 20) - 10) / 100);
      const score = Math.max(0.35, Math.min(0.96, baseScore + scoreVariance));
      const groundTruthLabel = score >= 0.6 ? 1 : 0;

      // Deterministic 24-hour load profile
      const hourlyLoad: number[] = [];
      const isNightSurge = (seed + idx) % 3 === 0;
      const isDaySpike = (seed + idx) % 3 === 1;

      for (let h = 0; h < 24; h++) {
        let val = 0.3 + 0.15 * Math.sin((h / 24) * Math.PI * 2 - Math.PI / 2);
        if (h >= 9 && h <= 12) val += 0.25;
        if (h >= 19 && h <= 22) val += 0.35;

        if (isNightSurge && h >= 1 && h <= 5) {
          val += 0.45;
        } else if (isDaySpike && h >= 13 && h <= 17) {
          val += 0.4;
        } else if (!isNightSurge && !isDaySpike && h >= 10 && h <= 18) {
          val = Math.max(0.08, val * 0.3);
        }
        val += (((seed + h * 7) % 10) - 5) / 100;
        hourlyLoad.push(Math.max(0.05, Math.min(1.0, val)));
      }

      const now = new Date(Date.now() - ((seed + idx * 86400) % (7 * 86400000))).toISOString();
      const sampleStatuses: CaseStatus[] = [
        'Detected',
        'Under Review',
        'Investigation Created',
        'Awaiting Verification',
        'Under Review',
      ];
      const assignedStatus = sampleStatuses[(seed + idx) % sampleStatuses.length];
      const assignedPerson = INDIA_ASSIGNEES[(seed + idx) % (INDIA_ASSIGNEES.length - 1) + 1];

      const newCase: AnomalyCase = {
        caseId,
        scope: 'india',
        vertical: 'energy',
        recordId,
        region,
        regionName: getRegionName(region),
        score,
        groundTruthLabel,
        meterId: buildMeterId(recordId, region),
        district,
        state,
        hourlyLoad,
        status: assignedStatus,
        createdAt: now,
        updatedAt: now,
        recommendations: buildRecommendations(score),
        notes: [
          {
            id: `note-${Date.now()}-${idx}`,
            author: 'System',
            timestamp: now,
            text: `Telemetry flagged in ${district} circle with ${(score * 100).toFixed(1)}% model divergence. Telemetry baseline logged.`,
          },
        ],
        timeline: [
          {
            id: `tl-${Date.now()}-${idx}`,
            timestamp: now,
            type: 'status-change',
            label: 'Case opened',
            detail: `Telemetry flagged by DP-FedAvg model stream for ${district}, ${state}.`,
            actor: 'System',
          },
        ],
        assignee: assignedPerson,
        tags: score >= 0.7 ? ['High Priority', 'Audit Required'] : ['Field Inspection'],
        anomalyType: inferAnomalyType(hourlyLoad, score),
        isSimulated: true,
      };

      this.cases.set(caseId, newCase);
    }

    this.notify();
    return this.getCases().filter(
      (c) => c.state.toLowerCase().trim() === sLower && c.district.toLowerCase().trim() === dLower
    );
  }

  /** Create a new case from a stream record — idempotent. */
  openCase(record: {
    id: number;
    region: string;
    score: number;
    label: number;
    hourly_load: number[];
  }): AnomalyCase {
    const caseId = buildCaseId(record.id);
    if (this.cases.has(caseId)) {
      return this.cases.get(caseId)!;
    }

    const now = new Date().toISOString();
    const newCase: AnomalyCase = {
      caseId,
      scope: 'india',
      vertical: 'energy',
      recordId: record.id,
      region: record.region,
      regionName: getRegionName(record.region),
      score: record.score,
      groundTruthLabel: record.label,
      meterId: buildMeterId(record.id, record.region),
      district: getSyntheticDistrict(record.region, record.id),
      state: getSyntheticState(record.region, record.id),
      hourlyLoad: record.hourly_load || [],
      status: 'Detected',
      createdAt: now,
      updatedAt: now,
      recommendations: buildRecommendations(record.score),
      notes: [],
      timeline: [
        {
          id: `tl-${Date.now()}`,
          timestamp: now,
          type: 'status-change',
          label: 'Case opened',
          detail: 'Anomaly detected by DP-FedAvg model. Case created for review.',
          actor: 'System',
        },
      ],
      assignee: 'Unassigned',
      tags: record.score >= 0.7 ? ['High Priority', 'Audit Required'] : ['Review Needed'],
      anomalyType: inferAnomalyType(record.hourly_load, record.score),
      isSimulated: true,
    };

    this.cases.set(caseId, newCase);
    this.notify();
    return newCase;
  }

  updateStatus(caseId: string, status: CaseStatus, actor = 'Analyst'): void {
    const c = this.cases.get(caseId);
    if (!c) return;
    const now = new Date().toISOString();
    c.status = status;
    c.updatedAt = now;
    c.timeline.push({
      id: `tl-${Date.now()}`,
      timestamp: now,
      type: 'status-change',
      label: `Status changed to "${status}"`,
      actor,
    });
    this.notify();
  }

  assignCase(caseId: string, assignee: string, actor = 'Analyst'): void {
    const c = this.cases.get(caseId);
    if (!c) return;
    const now = new Date().toISOString();
    const oldAssignee = c.assignee ?? 'Unassigned';
    c.assignee = assignee;
    c.updatedAt = now;
    c.timeline.push({
      id: `tl-${Date.now()}`,
      timestamp: now,
      type: 'action',
      label: `Assigned to ${assignee}`,
      detail: `Reassigned from ${oldAssignee}`,
      actor,
    });
    this.notify();
  }

  updateTags(caseId: string, tags: string[], actor = 'Analyst'): void {
    const c = this.cases.get(caseId);
    if (!c) return;
    const now = new Date().toISOString();
    c.tags = tags;
    c.updatedAt = now;
    c.timeline.push({
      id: `tl-${Date.now()}`,
      timestamp: now,
      type: 'action',
      label: `Tags updated (${tags.length} active)`,
      detail: tags.join(', ') || 'No tags',
      actor,
    });
    this.notify();
  }

  addTag(caseId: string, tag: string): void {
    const c = this.cases.get(caseId);
    if (!c) return;
    if (!c.tags.includes(tag)) {
      c.tags = [...c.tags, tag];
      c.updatedAt = new Date().toISOString();
      this.notify();
    }
  }

  removeTag(caseId: string, tag: string): void {
    const c = this.cases.get(caseId);
    if (!c) return;
    c.tags = c.tags.filter((t) => t !== tag);
    c.updatedAt = new Date().toISOString();
    this.notify();
  }

  addNote(caseId: string, text: string, author = 'Analyst'): void {
    const c = this.cases.get(caseId);
    if (!c) return;
    const now = new Date().toISOString();
    const note: CaseNote = {
      id: `note-${Date.now()}`,
      author,
      timestamp: now,
      text,
    };
    c.notes.push(note);
    c.updatedAt = now;
    c.timeline.push({
      id: `tl-${Date.now()}`,
      timestamp: now,
      type: 'note',
      label: 'Note added',
      detail: text.length > 80 ? text.slice(0, 80) + '…' : text,
      actor: author,
    });
    this.notify();
  }

  toggleRecommendation(caseId: string, recId: RecommendationId): void {
    const c = this.cases.get(caseId);
    if (!c) return;
    const rec = c.recommendations.find((r) => r.id === recId);
    if (!rec) return;
    const now = new Date().toISOString();
    rec.completed = !rec.completed;
    c.updatedAt = now;
    c.timeline.push({
      id: `tl-${Date.now()}`,
      timestamp: now,
      type: 'action',
      label: rec.completed
        ? `Recommendation completed: "${rec.label}"`
        : `Recommendation unmarked: "${rec.label}"`,
      actor: 'Analyst',
    });
    this.notify();
  }

  createInvestigation(caseId: string): void {
    const c = this.cases.get(caseId);
    if (!c) return;
    const now = new Date().toISOString();
    const invRef = `INV-${caseId}-${Date.now().toString(36).toUpperCase()}`;
    c.investigationRef = invRef;
    c.status = 'Investigation Created';
    c.updatedAt = now;
    c.timeline.push({
      id: `tl-${Date.now()}`,
      timestamp: now,
      type: 'investigation',
      label: `Investigation created`,
      detail: `Reference: ${invRef}`,
      actor: 'Analyst',
    });
    this.notify();
  }

  resolveCase(caseId: string, outcome: ResolutionOutcome, note: string): void {
    const c = this.cases.get(caseId);
    if (!c) return;
    const now = new Date().toISOString();
    c.status = 'Resolved';
    c.resolutionOutcome = outcome;
    c.resolutionNote = note;
    c.updatedAt = now;
    c.timeline.push({
      id: `tl-${Date.now()}`,
      timestamp: now,
      type: 'resolution',
      label: `Case resolved — ${outcome}`,
      detail: note || undefined,
      actor: 'Analyst',
    });
    this.notify();
  }

  markFalseAlarm(caseId: string, note: string): void {
    const c = this.cases.get(caseId);
    if (!c) return;
    const now = new Date().toISOString();
    c.status = 'False Alarm';
    c.resolutionOutcome = 'False positive — no action';
    c.resolutionNote = note;
    c.updatedAt = now;
    c.timeline.push({
      id: `tl-${Date.now()}`,
      timestamp: now,
      type: 'resolution',
      label: 'Marked as False Alarm',
      detail: note || undefined,
      actor: 'Analyst',
    });
    this.notify();
  }

  reopenCase(caseId: string): void {
    const c = this.cases.get(caseId);
    if (!c) return;
    const now = new Date().toISOString();
    c.status = 'Under Review';
    c.resolutionOutcome = undefined;
    c.resolutionNote = undefined;
    c.updatedAt = now;
    c.timeline.push({
      id: `tl-${Date.now()}`,
      timestamp: now,
      type: 'status-change',
      label: 'Case reopened',
      actor: 'Analyst',
    });
    this.notify();
  }

  // ─────────────────────────────────────────────
  // Bulk Actions
  // ─────────────────────────────────────────────

  bulkUpdateStatus(caseIds: string[], status: CaseStatus, actor = 'Analyst'): void {
    caseIds.forEach((id) => this.updateStatus(id, status, actor));
  }

  bulkAssign(caseIds: string[], assignee: string, actor = 'Analyst'): void {
    caseIds.forEach((id) => this.assignCase(id, assignee, actor));
  }

  // ─────────────────────────────────────────────
  // Export Helpers
  // ─────────────────────────────────────────────

  exportToJson(casesToExport?: AnomalyCase[]): string {
    const list = casesToExport ?? this.getCases();
    return JSON.stringify(
      {
        exportedAt: new Date().toISOString(),
        system: 'UrjaSetu Anomaly Resolution Center',
        environment: 'Simulated Grid Stream (DP-FedAvg model)',
        totalCases: list.length,
        cases: list.map((c) => ({
          caseId: c.caseId,
          scope: c.scope ?? 'india',
          vertical: c.vertical ?? 'energy',
          meterId: c.meterId,
          region: c.region,
          state: c.state,
          district: c.district,
          anomalyScore: Number(c.score.toFixed(4)),
          anomalyType: c.anomalyType,
          status: c.status,
          assignee: c.assignee ?? 'Unassigned',
          tags: c.tags,
          groundTruthLabel: c.groundTruthLabel,
          createdAt: c.createdAt,
          updatedAt: c.updatedAt,
          resolutionOutcome: c.resolutionOutcome ?? null,
          resolutionNote: c.resolutionNote ?? null,
          investigationRef: c.investigationRef ?? null,
          completedRecommendations: c.recommendations.filter((r) => r.completed).map((r) => r.label),
          notesCount: c.notes.length,
        })),
      },
      null,
      2
    );
  }

  exportToCsv(casesToExport?: AnomalyCase[]): string {
    const list = casesToExport ?? this.getCases();
    const headers = [
      'Case ID',
      'Scope',
      'Vertical',
      'Meter ID',
      'Region',
      'State',
      'District',
      'Anomaly Score (%)',
      'Anomaly Type',
      'Status',
      'Assignee',
      'Tags',
      'Dataset Label',
      'Created At',
      'Updated At',
      'Resolution Outcome',
      'Resolution Notes',
      'Investigation Ref',
    ];

    const rows = list.map((c) => [
      c.caseId,
      c.scope ?? 'india',
      c.vertical ?? 'energy',
      c.meterId,
      c.region,
      `"${c.state}"`,
      `"${c.district}"`,
      (c.score * 100).toFixed(1),
      `"${c.anomalyType}"`,
      c.status,
      `"${c.assignee ?? 'Unassigned'}"`,
      `"${c.tags.join('; ')}"`,
      c.groundTruthLabel === 1 ? 'Anomaly' : 'Normal',
      c.createdAt,
      c.updatedAt,
      `"${c.resolutionOutcome ?? ''}"`,
      `"${(c.resolutionNote ?? '').replace(/"/g, '""')}"`,
      c.investigationRef ?? '',
    ]);

    return [headers.join(','), ...rows.map((r) => r.join(','))].join('\n');
  }
}

/** Singleton case store shared across the entire application */
export const caseStore = new CaseStore();

