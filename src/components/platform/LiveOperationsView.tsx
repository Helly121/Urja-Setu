import { usePanelLoad } from './usePanelLoad';
import React, { useState, useEffect, useCallback } from 'react';
import { Radio, AlertTriangle, Zap, Factory, Building2, Play } from 'lucide-react';
import type { AuthSession, PlatformAlert, Vertical } from '../../types/platform';
import {
  buildWebSocketUrl,
  fetchAlerts,
  injectFaultApi,
} from '../../services/controlPlaneApi';
import { filterItemsBySession } from '../../services/rbac';

interface LiveOperationsViewProps {
  session: AuthSession;
  onReplayDetected: () => void;
  onNavigateToDecisions?: () => void;
}

const FAULT_PRESETS: Array<{
  label: string;
  vertical: Vertical;
  node_id: string;
  device_id: string;
  fault: string;
}> = [
  {
    label: 'Energy: Meter Bypass (NR)',
    vertical: 'energy',
    node_id: 'NR',
    device_id: 'MTR-NR-001',
    fault: 'bypass',
  },
  {
    label: 'Industry: Bearing Wear (MIDC Textile)',
    vertical: 'industrial',
    node_id: 'IND-AMR-TEX01',
    device_id: 'MTR-TEX-01',
    fault: 'bearing_wear',
  },
  {
    label: 'Civic: Junction Accident (Rajkamal)',
    vertical: 'civic',
    node_id: 'CIV-AMR-CITY01',
    device_id: 'JNC-RAJKAMAL',
    fault: 'accident',
  },
];

export const LiveOperationsView: React.FC<LiveOperationsViewProps> = ({
  session,
  onReplayDetected,
  onNavigateToDecisions,
}) => {
  const [alerts, setAlerts] = useState<PlatformAlert[]>([]);
  const [verticalFilter, setVerticalFilter] = useState<Vertical | 'all'>('all');
  const [wsState, setWsState] = useState<'connecting' | 'connected' | 'offline'>('connecting');
  const [injectMsg, setInjectMsg] = useState<string | null>(null);

  const loadAlerts = useCallback(async (signal: AbortSignal) => {
    const res = await fetchAlerts(session);
    if (signal.aborted) return;
    if (res.isReplayMode) onReplayDetected();
    setAlerts(filterItemsBySession(res.data.alerts, session));
  }, [session, onReplayDetected]);

  const { loading, failed, refresh } = usePanelLoad(loadAlerts);

  useEffect(() => {
    if (session.isReplayMode || typeof WebSocket === 'undefined') {
      return;
    }
    let active = true;
    let ws: WebSocket | null = null;
    try {
      ws = new WebSocket(buildWebSocketUrl(session));
      ws.onopen = () => {
        if (active) setWsState('connected');
      };
      ws.onmessage = (ev) => {
        try {
          if (!active) return;
          const msg = JSON.parse(String(ev.data)) as { type: string; data: PlatformAlert };
          if ((msg.type === 'alert' || msg.type === 'edge_output') && msg.data?.device_id) {
            setAlerts((prev) => [msg.data, ...prev].slice(0, 60));
          }
        } catch {
          // ignore malformed frames
        }
      };
      ws.onerror = () => {
        if (active) setWsState('offline');
      };
      ws.onclose = () => {
        if (active) setWsState('offline');
      };
    } catch {
      queueMicrotask(() => { if (active) setWsState('offline'); });
    }
    return () => {
      active = false;
      ws?.close();
    };
  }, [session]);

  const permittedPresets = FAULT_PRESETS.filter(
    (p) =>
      session.role === 'platform_admin' ||
      ((session.allowedVerticals.includes('*') || session.allowedVerticals.includes(p.vertical)) &&
        (session.allowedNodes.includes('*') || session.allowedNodes.includes(p.node_id))),
  );

  const handleInjectPreset = async (timestamp: string, preset: (typeof FAULT_PRESETS)[number]) => {
    const res = await injectFaultApi(session, { ...preset, duration: 120 });
    if (!res.ok) {
      setInjectMsg('Fault request unconfirmed. Check simulator status before retrying.');
      return;
    }
    if (res.isReplayMode) {
      onReplayDetected();
      const syntheticAlert: PlatformAlert = {
        idempotency_key: `sim-${preset.device_id}-${timestamp}`,
        vertical: preset.vertical,
        node_id: preset.node_id,
        device_id: preset.device_id,
        ts: timestamp,
        anomaly_score: 0.91,
        severity: 'critical',
        health_score: 9.0,
        inference_latency_ms: 0.06,
        quality_status: 'fault_injected',
        alert_reason: preset.fault,
        is_simulated: true,
      };
      setAlerts((prev) => [syntheticAlert, ...prev]);
      setInjectMsg(`Injected ${preset.fault} on ${preset.device_id} (Replay stream alert appended).`);
    } else {
      setInjectMsg(`Injected ${preset.fault} on ${preset.device_id} via Phase 6 Control API.`);
      setTimeout(() => {
        refresh();
      }, 600);
    }
  };

  const visibleAlerts = alerts.filter(
    (a) => verticalFilter === 'all' || a.vertical === verticalFilter,
  );

  const iconForVertical = (v: Vertical) => {
    if (v === 'energy') return <Zap className="w-3.5 h-3.5 text-[#38BDF8]" />;
    if (v === 'industrial') return <Factory className="w-3.5 h-3.5 text-amber-400" />;
    return <Building2 className="w-3.5 h-3.5 text-[#B8FF65]" />;
  };

  if (failed) return <p role="alert">Data unavailable. Check your access. <button onClick={refresh}>Retry</button></p>;
  if (loading) return <p role="status">Loading…</p>;

  return (
    <div className="h-full overflow-y-auto p-6 space-y-5 bg-[#050B14]">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 text-xs font-mono text-[#38BDF8] uppercase tracking-wider">
            <Radio className="w-4 h-4" />
            <span>
              WebSocket Event Stream •{' '}
              {session.isReplayMode ? 'REPLAY STREAM MODE' : wsState.toUpperCase()}
            </span>
          </div>
          <h1 className="text-xl font-display font-bold text-white mt-1">
            Live Operations &amp; Edge Alert Feed
          </h1>
        </div>

        <div className="flex items-center gap-2">
          {(['all', 'energy', 'industrial', 'civic'] as const)
            .filter(
              (v) =>
                v === 'all' ||
                session.role === 'platform_admin' ||
                session.allowedVerticals.includes(v),
            )
            .map((v) => (
              <button
                key={v}
                type="button"
                onClick={() => setVerticalFilter(v)}
                className={`px-3 py-1.5 rounded-lg text-xs font-mono uppercase border transition-colors ${
                  verticalFilter === v
                    ? 'bg-[#0D233D] border-[#38BDF8] text-white'
                    : 'bg-[#081322] border-[#162C4A] text-slate-400 hover:text-slate-200'
                }`}
              >
                {v}
              </button>
            ))}
        </div>
      </div>

      {/* Fault Injection Demo Bar */}
      <div className="rounded-xl border border-[#162C4A] bg-[#081322] p-4 space-y-3">
        <div className="flex items-center justify-between flex-wrap gap-2">
          <div className="text-xs font-mono text-slate-300">
            SIMULATOR FAULT INJECTION TRIGGER (closes loop via Edge ONNX -&gt; Decision Engine)
          </div>
          {onNavigateToDecisions && (
            <button
              type="button"
              onClick={onNavigateToDecisions}
              className="text-xs font-mono text-[#B8FF65] hover:underline"
            >
              View Generated Decisions -&gt;
            </button>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          {permittedPresets.map((p) => (
            <button
              key={p.device_id + p.fault}
              type="button"
              onClick={() => void handleInjectPreset(new Date().toISOString(), p)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#0D223B] hover:bg-[#133054] border border-[#244A77] text-xs font-mono text-[#38BDF8]"
            >
              <Play className="w-3 h-3" />
              <span>{p.label}</span>
            </button>
          ))}
        </div>
        {injectMsg && (
          <div className="text-xs font-mono text-[#B8FF65]">{injectMsg}</div>
        )}
      </div>

      {/* Alert Stream */}
      <div className="space-y-2.5">
        {visibleAlerts.map((alert) => (
          <div
            key={alert.idempotency_key}
            className="rounded-xl border border-[#162C4A] bg-[#081322] p-3.5 flex flex-wrap items-center justify-between gap-3"
          >
            <div className="flex items-center gap-3">
              <div className="p-2 rounded-lg bg-[#050C16] border border-[#14253B]">
                {iconForVertical(alert.vertical)}
              </div>
              <div>
                <div className="flex items-center gap-2">
                  <span className="text-sm font-display font-semibold text-white">
                    {alert.device_id}
                  </span>
                  <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-[#0E1E34] text-slate-300">
                    {alert.node_id}
                  </span>
                  <span
                    className={`text-[10px] font-mono px-1.5 py-0.5 rounded uppercase ${
                      alert.severity === 'critical'
                        ? 'bg-red-500/15 text-red-300 border border-red-500/30'
                        : 'bg-amber-500/15 text-amber-300 border border-amber-500/30'
                    }`}
                  >
                    {alert.severity}
                  </span>
                </div>
                <div className="text-xs text-slate-400 mt-0.5 font-mono">
                  reason: {alert.alert_reason ?? 'threshold_exceeded'} · quality: {alert.quality_status} ·{' '}
                  {alert.inference_latency_ms.toFixed(2)} ms
                </div>
              </div>
            </div>

            <div className="flex items-center gap-4 text-right font-mono">
              <div>
                <div className="text-[10px] text-slate-500">ANOMALY SCORE</div>
                <div className="text-sm font-bold text-amber-300 flex items-center gap-1 justify-end">
                  <AlertTriangle className="w-3.5 h-3.5" />
                  {(alert.anomaly_score * 100).toFixed(1)}%
                </div>
              </div>
              <div>
                <div className="text-[10px] text-slate-500">HEALTH</div>
                <div className="text-sm font-bold text-white">{alert.health_score.toFixed(0)}/100</div>
              </div>
            </div>
          </div>
        ))}
        {visibleAlerts.length === 0 && (
          <div className="rounded-xl border border-[#162C4A] bg-[#081322] p-8 text-center text-xs font-mono text-slate-400">
            No alerts currently matching your permitted vertical/node scope.
          </div>
        )}
      </div>
    </div>
  );
};
