// Offline, synthetic traffic digital twin. No cameras, map requests or physical actuators.
export const JUNCTIONS = [
  { id: 'JNC-RAJKAMAL', name: 'Rajkamal Chowk', scale: 1.06 },
  { id: 'JNC-IRWIN', name: 'Irwin Chowk', scale: 0.90 },
  { id: 'JNC-JAISTAMBH', name: 'Jaistambh Chowk', scale: 0.98 },
] as const;
export type JunctionId = typeof JUNCTIONS[number]['id'];
export type Scenario = 'morning' | 'evening' | 'balanced' | 'restriction' | 'dropout';
export const SCENARIOS = {
  morning: 'Morning rush · north–south demand',
  evening: 'Evening rush · east–west demand',
  balanced: 'Balanced traffic',
  restriction: 'East–west capacity restriction',
  dropout: 'Sensor loss · fixed-plan fallback',
} satisfies Record<Scenario, string>;
export const CYCLE = 60, ALL_RED = 3, AVAILABLE = CYCLE - 2 * ALL_RED, MIN_GREEN = 12;
const BASE = AVAILABLE / 2;
export type Weights = number[];
export const PERSISTENCE: Weights = [0, 1, 0, 0, 0];
const clamp = (x: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, x));
function rng(seed: number) {
  let state = seed >>> 0;
  return () => { state = (Math.imul(state, 1664525) + 1013904223) >>> 0; return state / 4294967296; };
}
const rate = (scenario: Scenario, scale: number, direction: number, t: number) => {
  const morning = scenario === 'morning' || scenario === 'dropout' || scenario === 'restriction';
  const base = scenario === 'balanced' ? 0.20 : (direction === (morning ? 0 : 1) ? 0.32 : 0.095);
  return clamp(scale * (base + 0.035 * Math.sin(t / 360 + direction)), 0.03, 0.43);
};
type Example = { x: number[]; y: number; baseline: number };
function features(a: number, b: number, cycle: number, axis: number): number[] {
  return [1, a, b, Math.sin(cycle / 6), axis === 0 ? 1 : -1];
}
function dot(weights: Weights, x: number[]) { return weights.reduce((s, w, j) => s + w * x[j], 0); }
function forecast(weights: Weights, x: number[]) { return clamp(dot(weights, x), 0, 0.75); }
// Distinct deterministic synthetic episodes; workers never return examples.
export function dataset(index: number, heldOut = false): Example[] {
  const rnd = rng(4200 + index * 97 + (heldOut ? 50000 : 0));
  const rows: Example[] = [];
  const scenarios: Scenario[] = ['morning', 'evening', 'balanced'];
  for (let ep = 0; ep < (heldOut ? 6 : 18); ep++) {
    const scenario = scenarios[(ep + index) % scenarios.length];
    for (let axis = 0; axis < 2; axis++) {
      const rates: number[] = [];
      for (let c = 0; c < 36; c++) {
        let n = 0;
        for (let t = 0; t < CYCLE; t++) if (rnd() < rate(scenario, JUNCTIONS[index].scale, axis, (c + ep) * CYCLE + t)) n++;
        rates.push(n / CYCLE);
        if (c >= 2) rows.push({ x: features(rates[c - 1], rates[c - 2], c, axis), y: rates[c], baseline: rates[c - 1] });
      }
    }
  }
  return rows;
}
export type Update = { weights: Weights; samples: number };
export function fitLocal(rows: Example[], initial: Weights): Update {
  const weights = [...initial];
  for (let epoch = 0; epoch < 25; epoch++) {
    const gradient = weights.map(() => 0);
    for (const { x, y } of rows) {
      const error = dot(weights, x) - y;
      x.forEach((v, j) => { gradient[j] += 2 * error * v / rows.length; });
    }
    weights.forEach((w, j) => { weights[j] = clamp(w - 0.08 * gradient[j], -3, 3); });
  }
  return { weights, samples: rows.length };
}
export function validUpdate(value: unknown): value is Update {
  if (!value || typeof value !== 'object') return false;
  const u = value as Update;
  return Object.keys(u).sort().join(',') === 'samples,weights' &&
    Number.isSafeInteger(u.samples) && u.samples > 0 && u.samples <= 10000 &&
    Array.isArray(u.weights) && u.weights.length === 5 && u.weights.every(w => Number.isFinite(w) && Math.abs(w) <= 3);
}
export function aggregate(updates: Update[]): Weights {
  if (updates.length < 2 || !updates.every(validUpdate)) throw new Error('At least two valid model updates are required');
  const total = updates.reduce((sum, u) => sum + u.samples, 0);
  return PERSISTENCE.map((_, j) => updates.reduce((s, u) => s + u.weights[j] * u.samples / total, 0));
}
export function evaluate(rows: Example[], weights: Weights) {
  return { samples: rows.length, modelError: rows.reduce((s, r) => s + Math.abs(forecast(weights, r.x) - r.y) * CYCLE, 0),
    persistenceError: rows.reduce((s, r) => s + Math.abs(r.baseline - r.y) * CYCLE, 0) };
}
export type Phase = 'NS' | 'EW' | 'ALL_RED';
export function signalAt(t: number, ns: number): Phase {
  const pos = t % CYCLE;
  return pos < ns ? 'NS' : pos < ns + ALL_RED ? 'ALL_RED' : pos < AVAILABLE + ALL_RED ? 'EW' : 'ALL_RED';
}
export function greenFor(pred: number[], queues: number[]): number {
  const weights = pred.map((p, i) => p * CYCLE + 0.65 * queues[i] + 1);
  const total = weights[0] + weights[1];
  // A deadband keeps nearly balanced approaches on the neutral plan instead of reacting to noise.
  if (Math.abs(weights[0] - weights[1]) / total < 0.18) return BASE;
  return clamp(Math.round(AVAILABLE * weights[0] / total), MIN_GREEN, AVAILABLE - MIN_GREEN);
}
type Policy = { queues: [number, number]; served: number; queuedSeconds: number; green: number };
const fresh = (): Policy => ({ queues: [0, 0], served: 0, queuedSeconds: 0, green: BASE });
function stepPolicy(policy: Policy, arrivals: number[], tick: number, capacityRestriction: boolean) {
  arrivals.forEach((n, i) => { policy.queues[i] += n; });
  const phase = signalAt(tick, policy.green);
  const direction = phase === 'NS' ? 0 : phase === 'EW' ? 1 : null;
  // One vehicle every 2 seconds; restricted EW has half the saturation service.
  if (direction !== null && tick % (capacityRestriction && direction === 1 ? 4 : 2) === 0 && policy.queues[direction] > 0) {
    policy.queues[direction]--; policy.served++;
  }
  policy.queuedSeconds += policy.queues[0] + policy.queues[1];
}
export type Summary = {
  id: JunctionId; source: 'synthetic'; tick: number; arrivals: number;
  fixedQueue: number; adaptiveQueue: number; nsQueue: number; ewQueue: number; fixedNsQueue: number; fixedEwQueue: number; fixedPhase: Phase; fixedRemaining: number;
  fixedServed: number; adaptiveServed: number; fixedDelay: number; adaptiveDelay: number;
  nsGreen: number; ewGreen: number; phase: Phase; remaining: number;
  sensorHealthy: boolean; controller: 'forecast' | 'fixed-fallback'; reason: string;
  model: 'persistence' | 'fedavg'; alert: boolean; inferenceMs: number;
  nsObserved: number | null; ewObserved: number | null;
  nsForecast: number | null; ewForecast: number | null;
  forecastError: number | null; sensorSamples: number;
  trainingRows: number; heldOutRows: number;
};
const SUMMARY_KEYS = [
  'id','source','tick','arrivals','fixedQueue','adaptiveQueue','nsQueue','ewQueue','fixedNsQueue','fixedEwQueue','fixedPhase','fixedRemaining','fixedServed','adaptiveServed',
  'fixedDelay','adaptiveDelay','nsGreen','ewGreen','phase','remaining','sensorHealthy','controller','reason','model','alert','inferenceMs',
  'nsObserved','ewObserved','nsForecast','ewForecast','forecastError','sensorSamples','trainingRows','heldOutRows',
].sort().join(',');
const REASONS = ['Equal split · awaiting history','Forecast + queue pressure','Sensor unavailable · safe fixed split','Capacity restriction · forecast + queue pressure'];
export function validSummary(value: unknown): value is Summary {
  if (!value || typeof value !== 'object' || Object.keys(value).sort().join(',') !== SUMMARY_KEYS) return false;
  const s = value as Summary;
  const ints = [s.tick,s.arrivals,s.fixedQueue,s.adaptiveQueue,s.nsQueue,s.ewQueue,s.fixedServed,s.adaptiveServed,s.fixedNsQueue,s.fixedEwQueue,s.fixedRemaining,s.nsGreen,s.ewGreen,s.remaining,s.sensorSamples,s.trainingRows,s.heldOutRows];
  return JUNCTIONS.some(j => j.id === s.id) && s.source === 'synthetic' &&
    ints.every(v => Number.isSafeInteger(v) && v >= 0) &&
    s.nsGreen + s.ewGreen === AVAILABLE && s.nsGreen >= MIN_GREEN && s.ewGreen >= MIN_GREEN &&
    s.arrivals === s.fixedServed + s.fixedQueue && s.arrivals === s.adaptiveServed + s.adaptiveQueue &&
    s.adaptiveQueue === s.nsQueue + s.ewQueue && s.fixedQueue === s.fixedNsQueue + s.fixedEwQueue &&
    [s.fixedDelay,s.adaptiveDelay,s.inferenceMs].every(v => Number.isFinite(v) && v >= 0) &&
    ['NS','EW','ALL_RED'].includes(s.phase) && ['NS','EW','ALL_RED'].includes(s.fixedPhase) && ['forecast','fixed-fallback'].includes(s.controller) &&
    ['persistence','fedavg'].includes(s.model) && REASONS.includes(s.reason) &&
    typeof s.sensorHealthy === 'boolean' && typeof s.alert === 'boolean' &&
    [s.nsObserved,s.ewObserved,s.nsForecast,s.ewForecast,s.forecastError].every(v=>v===null||(typeof v==='number'&&Number.isFinite(v)&&v>=0&&v<=60)) &&
    (s.nsObserved===null)===(s.ewObserved===null) && (s.nsForecast===null)===(s.ewForecast===null) &&
    s.sensorSamples<=s.tick*2 && s.trainingRows===18*2*34 && s.heldOutRows===6*2*34;
}
export class CivicEdge {
  readonly fixed = fresh();
  readonly adaptive = fresh();
  private readonly random: () => number;
  private readonly scale: number;
  private observed: [number, number] = [0, 0];
  private history: [number, number][] = [];
  private modelWeights = [...PERSISTENCE];
  private model: Summary['model'] = 'persistence';
  private planModel: Summary['model'] = 'persistence';
  private lastPrediction: number[] | null = null;
  private lastObservation: [number, number] | null = null;
  private forecastError: number | null = null;
  private sensorSamples = 0;
  private inferenceMs = 0;
  private reason = REASONS[0];
  private controller: Summary['controller'] = 'fixed-fallback';
  private alert = false;
  tick = 0;
  arrivals = 0;
  readonly id: JunctionId;
  readonly scenario: Scenario;
  constructor(index: number, scenario: Scenario, seed = 729) {
    this.id = JUNCTIONS[index].id;
    this.scenario = scenario;
    this.scale = JUNCTIONS[index].scale;
    this.random = rng(seed + index * 97);
  }
  setModel(weights: Weights) {
    if (!validUpdate({weights, samples: 1})) throw new Error('Bad model');
    this.modelWeights = [...weights]; this.model = 'fedavg';
  }
  get sensorHealthy() { return this.scenario !== 'dropout' || this.tick < 180; }
  advance(seconds: number): Summary {
    for (let i = 0; i < seconds; i++) {
      const t = this.tick;
      if (t % CYCLE === 0) {
        if (t > 0 && this.sensorHealthy) {
          const observed: [number, number] = [this.observed[0] / CYCLE, this.observed[1] / CYCLE];
          this.lastObservation = observed;
          if (this.lastPrediction) {
            this.forecastError = (Math.abs(observed[0]-this.lastPrediction[0])+Math.abs(observed[1]-this.lastPrediction[1]))*CYCLE/2;
            this.alert = observed.some((v, j) => Math.abs(v - this.lastPrediction![j]) > 0.13);
          }
          this.history.push(observed);
          this.history = this.history.slice(-2);
        }
        this.observed = [0, 0];
        if (!this.sensorHealthy || this.history.length < 2) {
          this.adaptive.green = BASE; this.controller = 'fixed-fallback'; this.lastPrediction = null;
          this.reason = this.sensorHealthy ? REASONS[0] : REASONS[2]; this.inferenceMs = 0;
          this.alert = false;
        } else {
          const started = performance.now();
          const [a, b] = this.history;
          const pred = [0,1].map(axis => forecast(this.modelWeights, features(b[axis], a[axis], t / CYCLE, axis)));
          this.inferenceMs = performance.now() - started;
          this.adaptive.green = greenFor(pred, this.adaptive.queues);
          this.lastPrediction = pred; this.planModel = this.model;
          this.controller = 'forecast'; this.reason = this.scenario === 'restriction' ? REASONS[3] : REASONS[1];
        }
      }
      const arrivals = [0,1].map(axis => this.random() < rate(this.scenario, this.scale, axis, t) ? 1 : 0);
      this.arrivals += arrivals[0] + arrivals[1];
      if (this.sensorHealthy) { this.observed[0] += arrivals[0]; this.observed[1] += arrivals[1]; this.sensorSamples+=2; }
      const restricted = this.scenario === 'restriction' && t >= 180;
      stepPolicy(this.fixed, arrivals, t, restricted);
      stepPolicy(this.adaptive, arrivals, t, restricted);
      this.tick++;
    }
    return this.summary();
  }
  summary(): Summary {
    const pos = Math.max(0,this.tick - 1) % CYCLE;
    const ns = this.adaptive.green;
    const phase = signalAt(pos, ns);
    const fixedPhase=signalAt(pos,BASE), fixedEnd=pos<BASE?BASE:pos<BASE+ALL_RED?BASE+ALL_RED:pos<AVAILABLE+ALL_RED?AVAILABLE+ALL_RED:CYCLE;
    const end = pos < ns ? ns : pos < ns + ALL_RED ? ns + ALL_RED : pos < AVAILABLE + ALL_RED ? AVAILABLE + ALL_RED : CYCLE;
    return { id: this.id, source: 'synthetic', tick: this.tick, arrivals: this.arrivals,
      fixedQueue: this.fixed.queues[0] + this.fixed.queues[1], adaptiveQueue: this.adaptive.queues[0] + this.adaptive.queues[1],
      nsQueue: this.adaptive.queues[0], ewQueue: this.adaptive.queues[1], fixedNsQueue:this.fixed.queues[0],fixedEwQueue:this.fixed.queues[1],fixedPhase,fixedRemaining:fixedEnd-pos,
      fixedServed: this.fixed.served, adaptiveServed: this.adaptive.served,
      fixedDelay: this.fixed.queuedSeconds / Math.max(1, this.arrivals), adaptiveDelay: this.adaptive.queuedSeconds / Math.max(1, this.arrivals),
      nsGreen: ns, ewGreen: AVAILABLE - ns, phase, remaining: end - pos,
      sensorHealthy: this.sensorHealthy, controller: this.controller, reason: this.reason,
      model: this.planModel, alert: this.sensorHealthy && this.alert, inferenceMs: this.inferenceMs,
      nsObserved: this.sensorHealthy && this.lastObservation ? Math.round(this.lastObservation[0]*CYCLE) : null,
      ewObserved: this.sensorHealthy && this.lastObservation ? Math.round(this.lastObservation[1]*CYCLE) : null,
      nsForecast: this.sensorHealthy && this.lastPrediction ? this.lastPrediction[0]*CYCLE : null,
      ewForecast: this.sensorHealthy && this.lastPrediction ? this.lastPrediction[1]*CYCLE : null,
      forecastError: this.sensorHealthy ? this.forecastError : null,
      sensorSamples: this.sensorSamples, trainingRows:18*2*34, heldOutRows:6*2*34 };
  }
}
