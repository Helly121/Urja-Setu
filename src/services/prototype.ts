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
export type Detail = {
  transport: 'wifi' | 'usb' | 'virtual';
  identity: string;
  ackMs: number | null;
  ackP95: number | null;
  authErrors: number;
  ageMs: number | null;
  deviceMs: number | null;
  seq: number | null;
  reconnects: number;
  lastError: string | null;
  confirmed: boolean | null;
  until: number | null;
  impacts: Record<string, number>;
  events: {
    id: number;
    ts: string;
    action: string;
    op: string | null;
    result: string | null;
    state: number | null;
  }[];
  decision: { id: string; op: string; reason: string; ts: number; status: string } | null;
  nonce: string | null;
  ack: string;
  enabled: number;
  health: number;
  port: string | null;
  online: boolean;
  samples: number;
  errors: number;
  queue: number;
  wh: number;
  gaps: number;
  scene: string | null;
  readings: Record<string, number>;
  traces: Record<string, number[]>;
  latency: number[];
  throughput: number | null;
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
  denied: number;
  fields: string[];
  experiments: Experiment[];
  busy: boolean;
};
const fields = [
  'ts',
  'source',
  'state',
  'rule',
  'prediction',
  'reason',
  'severity',
  'drift',
  'version',
  'p95',
] as const;

export function summaryReport({
  mode,
  source,
  history,
  accepted,
  rejected,
  devices,
  experiments,
  now,
}: Snapshot) {
  const benchmarks = Object.entries(devices).map(([zone, d]) => ({
    zone,
    latencyMs: d.latency,
    throughput: d.throughput,
    errorRate: d.errorRate,
  }));
  // Do not export additional server fields if the status contract grows.
  const permitted = Object.fromEntries(
    zones.map((zone) => [
      zone,
      (history?.[zone] ?? []).map((row) => Object.fromEntries(fields.map((key) => [key, row[key]]))),
    ]),
  );
  return {
    mode,
    source,
    history: permitted,
    accepted,
    rejected,
    generated: now,
    benchmarks,
    experiments,
  };
}

export type Counts = { tp: number; tn: number; fp: number; fn: number };
type Run = { zone: string; source: 'synthetic'; ts: number; durationMs: number; testRows: number };
export type Experiment = Run &
  (
    | {
        kind: 'federation';
        features: string[];
        client_count: number;
        trainRows: number;
        rounds: (Counts & { round: number; loss: number; f1: number })[];
      }
    | ({ kind: 'benchmark'; latency: number[]; throughput: number } & Counts)
  );
export const zones = ['industrial', 'energy'] as const;
export type Zone = (typeof zones)[number];
export type PanelProps = {
  data: Snapshot;
  offline: boolean;
  send: (path: string, body: object) => Promise<boolean>;
};
export function linkLabel(device: Detail, mode: string) {
  if (device.transport === 'wifi') return mode === 'virtual' ? 'Virtual Wi-Fi' : 'Wi-Fi';
  return device.transport === 'usb' ? 'USB serial' : 'Virtual';
}

export function zoneState({ data, offline }: PanelProps, zone: Zone) {
  const rows = data.history[zone] ?? [];
  const last = rows.at(-1);
  const device: Detail | undefined = data.devices[zone];
  const stale =
    offline ||
    !last ||
    last.source !== data.source ||
    (data.mode !== 'replay' &&
      (!Number.isFinite(data.now - last.ts) || Math.abs(data.now - last.ts) > 3000 || device?.online === false));
  return {
    rows,
    last,
    device,
    stale,
    locked: stale || !data.local || !device?.online || !device.nonce || !!device.queue ||
      data.mode !== data.source || !['virtual', 'physical'].includes(data.mode),
  };
}
export function summaryCSV({ history }: Snapshot) {
  return [
    'zone,' + fields.join(','),
    ...zones.flatMap((z) => (history[z] ?? []).map((r) => [z, ...fields.map((k) => r[k])].join(','))),
  ].join('\r\n');
}
