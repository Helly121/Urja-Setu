import type { AuthSession } from '../types/platform';
import type {
  TrafficCameraConfiguration,
  TrafficForecastResponse,
  TrafficMetrics,
  TrafficModelStatus,
  TrafficRecommendation,
  TrafficVideoSession,
} from '../types/publicTraffic';
import { API_BASE_URL } from './controlPlaneApi';

async function readError(response: Response): Promise<Error> {
  const body = (await response.json()) as {
    detail?: string | { message?: string };
  };
  const detail = body.detail;
  const message =
    typeof detail === 'string'
      ? detail
      : detail?.message ?? `Public Traffic request failed (${response.status})`;
  return new Error(message);
}

export async function uploadTrafficVideo(
  file: File,
  session: AuthSession,
): Promise<TrafficVideoSession> {
  if (session.isReplayMode) {
    throw new Error('Video uploads require an authenticated connection to the control plane.');
  }
  const query = new URLSearchParams({ filename: file.name });
  const response = await fetch(`${API_BASE_URL}/public-traffic/sessions?${query}`, {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${session.accessToken}`,
      'Content-Type': file.type === 'video/mp4' ? 'video/mp4' : 'application/octet-stream',
    },
    body: file,
  });
  if (!response.ok) throw await readError(response);
  return (await response.json()) as TrafficVideoSession;
}

export async function fetchTrafficSession(
  sessionId: string,
  session: AuthSession,
): Promise<TrafficVideoSession> {
  if (session.isReplayMode) {
    throw new Error('Traffic sessions are unavailable in offline replay mode.');
  }
  const response = await fetch(
    `${API_BASE_URL}/public-traffic/sessions/${encodeURIComponent(sessionId)}`,
    { headers: { Authorization: `Bearer ${session.accessToken}` } },
  );
  if (!response.ok) throw await readError(response);
  return (await response.json()) as TrafficVideoSession;
}

async function requestTraffic<T>(
  path: string,
  session: AuthSession,
  init: RequestInit = {},
): Promise<T> {
  if (session.isReplayMode) {
    throw new Error('Public Traffic processing requires an authenticated control-plane connection.');
  }
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      Authorization: `Bearer ${session.accessToken}`,
      ...(init.body ? { 'Content-Type': 'application/json' } : {}),
      ...(init.headers ?? {}),
    },
  });
  if (!response.ok) throw await readError(response);
  return (await response.json()) as T;
}

export async function listTrafficSessions(session: AuthSession): Promise<TrafficVideoSession[]> {
  return requestTraffic('/public-traffic/sessions', session);
}

export async function fetchTrafficModelStatus(session: AuthSession): Promise<TrafficModelStatus> {
  return requestTraffic('/public-traffic/model-status', session);
}

export async function createTrafficSource(
  source: { source_type: 'browser_camera' | 'rtsp'; name: string; rtsp_url?: string },
  session: AuthSession,
): Promise<TrafficVideoSession> {
  return requestTraffic('/public-traffic/sources', session, {
    method: 'POST',
    body: JSON.stringify(source),
  });
}

export async function startTrafficProcessing(
  sessionId: string,
  session: AuthSession,
): Promise<TrafficVideoSession> {
  return requestTraffic(`/public-traffic/sessions/${encodeURIComponent(sessionId)}/start`, session, {
    method: 'POST',
    body: JSON.stringify({}),
  });
}

export async function stopTrafficProcessing(
  sessionId: string,
  session: AuthSession,
): Promise<TrafficVideoSession> {
  return requestTraffic(`/public-traffic/sessions/${encodeURIComponent(sessionId)}/stop`, session, {
    method: 'POST',
  });
}

export async function retryTrafficProcessing(
  sessionId: string,
  session: AuthSession,
): Promise<TrafficVideoSession> {
  return requestTraffic(`/public-traffic/sessions/${encodeURIComponent(sessionId)}/retry`, session, {
    method: 'POST',
    body: JSON.stringify({}),
  });
}

export async function updateTrafficCameraConfiguration(
  sessionId: string,
  configuration: TrafficCameraConfiguration,
  session: AuthSession,
): Promise<TrafficVideoSession> {
  return requestTraffic(
    `/public-traffic/sessions/${encodeURIComponent(sessionId)}/camera-configuration`,
    session,
    { method: 'PUT', body: JSON.stringify(configuration) },
  );
}

export async function fetchTrafficMetrics(
  sessionId: string,
  session: AuthSession,
): Promise<TrafficMetrics[]> {
  return requestTraffic(`/public-traffic/sessions/${encodeURIComponent(sessionId)}/metrics?limit=100`, session);
}

export async function fetchTrafficRecommendations(
  sessionId: string,
  session: AuthSession,
): Promise<TrafficRecommendation[]> {
  return requestTraffic(
    `/public-traffic/sessions/${encodeURIComponent(sessionId)}/recommendations`,
    session,
  );
}

export async function acknowledgeTrafficRecommendation(
  recommendationId: string,
  session: AuthSession,
): Promise<void> {
  await requestTraffic(`/public-traffic/recommendations/${encodeURIComponent(recommendationId)}/acknowledge`, session, {
    method: 'POST',
  });
}

export async function decideTrafficRecommendation(
  recommendationId: string,
  decision: 'approved' | 'rejected' | 'resolved',
  session: AuthSession,
  note?: string,
): Promise<{ recommendation_id: string; status: string; decision_by: string }> {
  return requestTraffic(
    `/public-traffic/recommendations/${encodeURIComponent(recommendationId)}/decision`,
    session,
    {
      method: 'POST',
      body: JSON.stringify({ decision, note: note ?? null }),
    },
  );
}

export async function fetchTrafficForecast(
  sessionId: string,
  session: AuthSession,
): Promise<TrafficForecastResponse> {
  return requestTraffic(
    `/public-traffic/sessions/${encodeURIComponent(sessionId)}/forecast`,
    session,
  );
}

export function buildTrafficWebSocketUrl(path: string, session: AuthSession): string {
  const base = API_BASE_URL.replace(/^http/, 'ws');
  return `${base}/public-traffic${path}?token=${encodeURIComponent(session.accessToken)}`;
}

export async function fetchTrafficVideo(
  sessionId: string,
  session: AuthSession,
  signal?: AbortSignal,
): Promise<Blob> {
  if (session.isReplayMode) {
    throw new Error('Video preview is unavailable in offline replay mode.');
  }
  const response = await fetch(
    `${API_BASE_URL}/public-traffic/sessions/${encodeURIComponent(sessionId)}/video`,
    {
      headers: { Authorization: `Bearer ${session.accessToken}` },
      signal,
    },
  );
  if (!response.ok) throw await readError(response);
  return response.blob();
}
