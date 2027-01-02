import type {
  AttackResultsPayload,
  AuditEntry,
  AuditVerifyResult,
  AuthSession,
  EdgeDeviceStatus,
  EdgeHeartbeat,
  ImpactKpiSummary,
  PlatformAlert,
  PlatformDecision,
  PrivacyLedgerVertical,
  Vertical,
} from '../types/platform';
import { ALL_ROLE_ACCOUNTS, ROLE_BADGE_LABELS } from './rbac';
import {
  ATTACK_RESULTS,
  REPLAY_ALERTS,
  REPLAY_AUDIT,
  REPLAY_DECISIONS,
  REPLAY_DEVICES,
  REPLAY_HEARTBEATS,
  REPLAY_KPIS,
  REPLAY_LEDGER,
} from '../data/replaySnapshot';

function getEnvVar(key: string, fallback: string): string {
  try {
    const meta = import.meta as unknown as { env?: Record<string, string | undefined> };
    return meta?.env?.[key] ?? fallback;
  } catch {
    return fallback;
  }
}

export const API_BASE_URL = getEnvVar('VITE_API_URL', 'http://127.0.0.1:8000');
export const SENSOR_CONTROL_URL = getEnvVar('VITE_SENSOR_CONTROL_URL', 'http://127.0.0.1:8100');

export interface ApiResult<T> {
  data: T;
  isReplayMode: boolean;
}

export function isAuthSession(value: unknown): value is AuthSession {
  if (!value || typeof value !== 'object') return false;
  const session = value as Partial<AuthSession>;
  const strings = (v: unknown) => Array.isArray(v) && v.every(item => typeof item === 'string');
  return typeof session.username === 'string' && !!session.username.trim()
    && typeof session.accessToken === 'string' && !!session.accessToken.trim()
    && typeof session.role === 'string' && Object.hasOwn(ROLE_BADGE_LABELS, session.role)
    && typeof session.isReplayMode === 'boolean'
    && strings(session.allowedVerticals) && strings(session.allowedNodes)
    && typeof session.selectedVertical === 'string'
    && ['energy', 'industrial', 'civic', 'all'].includes(session.selectedVertical);
}

export async function loginToControlPlane(
  username: string,
  password: string,
  selectedVertical: Vertical | 'all',
  fetchImpl: typeof fetch = fetch,
): Promise<AuthSession> {
  let resp: Response;
  try {
    resp = await fetchImpl(`${API_BASE_URL}/auth/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password }),
    });
  } catch (err) {
    if (!(err instanceof TypeError) && !(err instanceof Error && /\bECONNREFUSED\b/.test(err.message))) throw err;
    const preset = ALL_ROLE_ACCOUNTS.find((a) => a.username === username);
    if (!preset || preset.password !== password) {
      throw err instanceof Error ? err : new Error('Control plane unreachable and credentials unknown');
    }
    return {
      accessToken: `replay-offline-${preset.username}`,
      username: preset.username,
      role: preset.role,
      allowedVerticals: preset.allowedVerticals,
      allowedNodes: preset.allowedNodes,
      isReplayMode: true,
      selectedVertical,
    };
  }
  if (!resp.ok) throw new Error(`Authentication failed (${resp.status})`);
  const body = await resp.json();
  const candidate = {
    accessToken: body.access_token, username: body.username, role: body.role,
    allowedVerticals: body.allowed_verticals, allowedNodes: body.allowed_nodes,
    isReplayMode: false, selectedVertical,
  };
  if (!isAuthSession(candidate)) throw new Error('Invalid authentication response');
  return candidate;
}

async function fetchJsonWithFallback<T>(
  path: string,
  session: AuthSession,
  fallbackFn: () => T,
  init?: RequestInit,
  fetchImpl: typeof fetch = fetch,
): Promise<ApiResult<T>> {
  if (session.isReplayMode) {
    return { data: fallbackFn(), isReplayMode: true };
  }
  try {
    const resp = await fetchImpl(`${API_BASE_URL}${path}`, {
      ...init,
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${session.accessToken}`,
        ...(init?.headers ?? {}),
      },
    });
    if (!resp.ok) {
      throw new Error(`HTTP ${resp.status}`);
    }
    return { data: (await resp.json()) as T, isReplayMode: false };
  } catch (err) {
    if (init?.method === 'POST' || (err instanceof Error && err.message.startsWith('HTTP 4'))) {
      throw err;
    }
    return { data: fallbackFn(), isReplayMode: true };
  }
}

export async function fetchFleetStatus(
  session: AuthSession,
  fetchImpl: typeof fetch = fetch,
): Promise<ApiResult<{ nodes: EdgeHeartbeat[]; devices: EdgeDeviceStatus[] }>> {
  return fetchJsonWithFallback(
    '/fleet/status',
    session,
    () => ({ nodes: REPLAY_HEARTBEATS, devices: REPLAY_DEVICES }),
    undefined,
    fetchImpl,
  );
}

export async function fetchAlerts(
  session: AuthSession,
  fetchImpl: typeof fetch = fetch,
): Promise<ApiResult<{ alerts: PlatformAlert[] }>> {
  return fetchJsonWithFallback(
    '/alerts',
    session,
    () => ({ alerts: REPLAY_ALERTS }),
    undefined,
    fetchImpl,
  );
}

export async function fetchDecisions(
  session: AuthSession,
  fetchImpl: typeof fetch = fetch,
): Promise<ApiResult<{ decisions: PlatformDecision[] }>> {
  return fetchJsonWithFallback(
    '/decisions',
    session,
    () => ({ decisions: REPLAY_DECISIONS }),
    undefined,
    fetchImpl,
  );
}

export async function approveDecisionApi(
  session: AuthSession,
  decisionId: string,
  execute: boolean,
  fetchImpl: typeof fetch = fetch,
): Promise<ApiResult<PlatformDecision>> {
  return fetchJsonWithFallback(
    `/decisions/${decisionId}/approve`,
    session,
    () => {
      const target = REPLAY_DECISIONS.find((d) => d.decision_id === decisionId) ?? REPLAY_DECISIONS[0];
      return {
        ...target,
        decision_id: decisionId,
        status: execute ? 'executed' : 'approved',
        reviewed_by: session.username,
        executed_by: execute ? session.username : target.executed_by,
        executed_at: execute ? new Date().toISOString() : target.executed_at,
      };
    },
    { method: 'POST', body: JSON.stringify({ execute }) },
    fetchImpl,
  );
}

export async function rejectDecisionApi(
  session: AuthSession,
  decisionId: string,
  fetchImpl: typeof fetch = fetch,
): Promise<ApiResult<PlatformDecision>> {
  return fetchJsonWithFallback(
    `/decisions/${decisionId}/reject`,
    session,
    () => {
      const target = REPLAY_DECISIONS.find((d) => d.decision_id === decisionId) ?? REPLAY_DECISIONS[0];
      return {
        ...target,
        decision_id: decisionId,
        status: 'rejected',
        reviewed_by: session.username,
      };
    },
    { method: 'POST' },
    fetchImpl,
  );
}

export async function executeDecisionApi(
  session: AuthSession,
  decisionId: string,
  fetchImpl: typeof fetch = fetch,
): Promise<ApiResult<PlatformDecision>> {
  return fetchJsonWithFallback(
    `/decisions/${decisionId}/execute`,
    session,
    () => {
      const target = REPLAY_DECISIONS.find((d) => d.decision_id === decisionId) ?? REPLAY_DECISIONS[0];
      return {
        ...target,
        decision_id: decisionId,
        status: 'executed',
        executed_by: session.username,
        executed_at: new Date().toISOString(),
      };
    },
    { method: 'POST' },
    fetchImpl,
  );
}

export async function fetchKpis(
  session: AuthSession,
  fetchImpl: typeof fetch = fetch,
): Promise<ApiResult<ImpactKpiSummary>> {
  return fetchJsonWithFallback('/kpis', session, () => REPLAY_KPIS, undefined, fetchImpl);
}

export async function toggleNodePartitionApi(
  nodeId: string,
  partitioned: boolean,
  fetchImpl: typeof fetch = fetch,
): Promise<{ ok: boolean; isReplayMode: boolean }> {
  try {
    const resp = await fetchImpl(`${SENSOR_CONTROL_URL}/partition`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ node_id: nodeId, partitioned }),
    });
    if (!resp.ok) throw new Error('Partition endpoint error');
    return { ok: true, isReplayMode: false };
  } catch {
    return { ok: true, isReplayMode: true };
  }
}

export async function injectFaultApi(
  session: AuthSession,
  payload: { vertical: Vertical; node_id: string; device_id: string; fault: string; duration: number },
  fetchImpl: typeof fetch = fetch,
): Promise<{ ok: boolean; isReplayMode: boolean }> {
  if (session.isReplayMode) return { ok: true, isReplayMode: true };
  try {
    const resp = await fetchImpl(`${API_BASE_URL}/sensors/inject`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${session.accessToken}`,
      },
      body: JSON.stringify(payload),
    });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    return { ok: true, isReplayMode: false };
  } catch {
    return { ok: false, isReplayMode: false };
  }
}

export async function fetchSecurityCenterData(
  session: AuthSession,
  fetchImpl: typeof fetch = fetch,
): Promise<
  ApiResult<{
    ledgers: Record<string, PrivacyLedgerVertical>;
    integrity: AuditVerifyResult;
    recentEntries: AuditEntry[];
    attackResults: AttackResultsPayload;
  }>
> {
  if (session.isReplayMode) {
    return {
      isReplayMode: true,
      data: {
        ledgers: REPLAY_LEDGER,
        integrity: REPLAY_AUDIT.integrity,
        recentEntries: REPLAY_AUDIT.recent_entries,
        attackResults: ATTACK_RESULTS,
      },
    };
  }
  try {
    const hdr = { Authorization: `Bearer ${session.accessToken}` };
    const [ledR, audR, atkR] = await Promise.all([
      fetchImpl(`${API_BASE_URL}/security/ledger`, { headers: hdr }),
      fetchImpl(`${API_BASE_URL}/security/audit`, { headers: hdr }),
      fetchImpl(`${API_BASE_URL}/security/attack-results`, { headers: hdr }),
    ]);
    if (!ledR.ok || !audR.ok || !atkR.ok) {
      throw new Error('Security endpoint unreachable');
    }
    const ledJson = (await ledR.json()) as { ledgers: Record<string, PrivacyLedgerVertical> };
    const audJson = (await audR.json()) as { integrity: AuditVerifyResult; recent_entries: AuditEntry[] };
    const atkJson = (await atkR.json()) as AttackResultsPayload;
    return {
      isReplayMode: false,
      data: {
        ledgers: ledJson.ledgers,
        integrity: audJson.integrity,
        recentEntries: audJson.recent_entries,
        attackResults: atkJson,
      },
    };
  } catch {
    return {
      isReplayMode: true,
      data: {
        ledgers: REPLAY_LEDGER,
        integrity: REPLAY_AUDIT.integrity,
        recentEntries: REPLAY_AUDIT.recent_entries,
        attackResults: ATTACK_RESULTS,
      },
    };
  }
}

export async function fetchLiveFlRounds(
  session: AuthSession,
  vertical: Vertical,
  fetchImpl: typeof fetch = fetch,
): Promise<ApiResult<{ rounds_history: Array<Record<string, unknown>>; cumulative_epsilon: number }>> {
  return fetchJsonWithFallback(
    `/fl/rounds/${vertical}`,
    session,
    () => ({ rounds_history: [], cumulative_epsilon: REPLAY_LEDGER[vertical].epsilon_spent }),
    undefined,
    fetchImpl,
  );
}

export async function startLiveFlApi(
  session: AuthSession,
  payload: { vertical: Vertical; rounds: number; algorithm: 'fedavg' | 'fedprox'; secure_aggregation: boolean },
  fetchImpl: typeof fetch = fetch,
): Promise<ApiResult<Record<string, unknown>>> {
  return fetchJsonWithFallback(
    '/fl/start',
    session,
    () => ({ status: 'simulated_replay', vertical: payload.vertical, rounds: payload.rounds }),
    { method: 'POST', body: JSON.stringify({ ...payload, require_signatures: true }) },
    fetchImpl,
  );
}

export function buildWebSocketUrl(session: AuthSession): string {
  const wsBase = API_BASE_URL.replace(/^http/, 'ws');
  return `${wsBase}/ws/stream?token=${encodeURIComponent(session.accessToken)}`;
}
