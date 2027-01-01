export type Sample = {
  ts: number;
  state: number;
  severity: number;
  rule: string;
  prediction: string;
  reason: string;
  version: string;
  drift: number;
  p95: number;
  source: string;
};
type Detail = {
  nonce: string;
  ack: string;
  enabled: number;
  health: number;
  port: string;
  online: boolean;
  samples: number;
  errors: number;
  queue: number;
  wh: number;
  gaps: number;
  scene: string;
  readings: Record<string, number>;
  traces: Record<string, number[]>;
  latency: number[];
  throughput: number;
  errorRate: number;
  training: { version: string; rows: number; created: number; p95: number }[];
};
export type Snapshot = {
  now: number;
  local: boolean;
  mode: string;
  source: string;
  ports: string[];
  history: Record<string, Sample[]>;
  devices: Record<string, Detail>;
  cpu: number;
  memory: number;
  uptime: number;
  accepted: number;
  rejected: number;
  forwarded: number | null;
  networkErrors: number | null;
  civic: { baseline: number; optimized: number };
};
export function summaryReport({ mode, source, history, accepted, rejected, civic, devices }: Snapshot) {
  const benchmarks = Object.entries(devices).map(([zone, d]) => ({
    zone,
    latencyMs: d.latency,
    throughput: d.throughput,
    errorRate: d.errorRate,
  }));
  return { mode, source, history, accepted, rejected, civicSimulation: civic, benchmarks };
}
