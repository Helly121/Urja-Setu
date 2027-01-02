import type { AuthSession } from '../types/platform';
import { API_BASE_URL } from './controlPlaneApi';

export type WaterOverview = {
  simulation: Record<string, any>;
  analytics: Record<string, any>;
  assets: Array<Record<string, any>>;
  pipelines: Array<Record<string, any>>;
  zones: Array<Record<string, any>>;
  alerts: Array<Record<string, any>>;
  is_simulated: true;
};

async function request<T>(path: string, session: AuthSession, method = 'GET', body?: unknown): Promise<T> {
  if (session.isReplayMode) throw new Error('AquaSetu requires an authenticated backend session.');
  const response = await fetch(`${API_BASE_URL}/api/water${path}`, {
    method,
    headers: { Authorization: `Bearer ${session.accessToken}`, ...(body ? { 'Content-Type': 'application/json' } : {}) },
    ...(body ? { body: JSON.stringify(body) } : {}),
  });
  if (!response.ok) {
    let detail = `Water API request failed (${response.status})`;
    try { const result = await response.json(); detail = typeof result.detail === 'string' ? result.detail : detail; } catch { /* keep status message */ }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

export const waterApi = {
  overview: (s: AuthSession) => request<WaterOverview>('/overview', s),
  start: (s: AuthSession, scenario: string) => request('/simulation/start', s, 'POST', { scenario, random_seed: 2027, speed: 10 }),
  control: (s: AuthSession, action: 'pause' | 'resume' | 'stop') => request(`/simulation/${action}`, s, 'POST'),
  reset: (s: AuthSession, scenario: string) => request('/simulation/reset', s, 'POST', { scenario }),
  speed: (s: AuthSession, speed: number) => request('/simulation/speed', s, 'POST', { speed }),
  setScenario: (s: AuthSession, scenario: string) => request('/simulation/scenario', s, 'POST', { scenario }),
  alerts: (s: AuthSession) => request<Array<Record<string, any>>>('/alerts', s),
  action: (s: AuthSession, id: string, action: 'acknowledge' | 'resolve' | 'dismiss') => request(`/alerts/${encodeURIComponent(id)}/${action}`, s, 'POST', { note: action === 'dismiss' ? 'Reviewed in AquaSetu dashboard' : 'Reviewed by operator' }),
};
