import React, { useCallback, useEffect, useState } from 'react';
import { Activity, AlertTriangle, Droplets, Play, Pause, Square, RotateCcw } from 'lucide-react';
import type { AuthSession } from '../../types/platform';
import { waterApi, type WaterOverview } from '../../services/waterApi';
import { buildWebSocketUrl } from '../../services/controlPlaneApi';
import { WaterNetwork } from './WaterNetwork';

interface Props { session: AuthSession }
const SCENARIOS = [
  ['normal', 'Normal supply'], ['pipeline_leak', 'Pipeline leakage'], ['low_reservoir', 'Low reservoir'],
  ['pump_failure', 'Pump failure'], ['water_quality', 'Water quality'], ['summer_scarcity', 'High demand / scarcity'],
];
const n = (value: unknown, digits = 1) => typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '—';

export const AquaSetuDashboard: React.FC<Props> = ({ session }) => {
  const [data, setData] = useState<WaterOverview | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [scenario, setScenario] = useState('normal');
  const [speed, setSpeed] = useState(10);
  const [lastSuccess, setLastSuccess] = useState<number | null>(null);
  const refresh = useCallback(async () => {
    try { const result = await waterApi.overview(session); setData(result); setScenario(result.simulation.scenario ?? 'normal'); setSpeed(Number(result.simulation.speed ?? 10)); setLastSuccess(Date.now()); setError(''); }
    catch (e) { setError(e instanceof Error ? e.message : 'Unable to load water monitoring data'); }
  }, [session]);
  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 3000);
    let ws: WebSocket | undefined; let reconnect: number | undefined; let disposed = false;
    const connect = () => {
      if (disposed) return;
      try {
        ws = new WebSocket(buildWebSocketUrl(session));
        ws.onmessage = (event) => { try { const msg = JSON.parse(event.data); if (String(msg.type).startsWith('water.')) void refresh(); } catch { /* ignore malformed event */ } };
        ws.onclose = () => { if (!disposed) reconnect = window.setTimeout(connect, 1800); };
        ws.onerror = () => ws?.close();
      } catch { reconnect = window.setTimeout(connect, 3000); }
    };
    connect();
    return () => { disposed = true; window.clearInterval(timer); if (reconnect) window.clearTimeout(reconnect); ws?.close(); };
  }, [refresh, session]);
  const act = async (fn: () => Promise<unknown>) => { setBusy(true); setError(''); try { await fn(); await refresh(); } catch (e) { setError(e instanceof Error ? e.message : 'Water operation failed'); } finally { setBusy(false); } };
  const sim = data?.simulation ?? {};
  const analytics = data?.analytics ?? {};
  const alerts = data?.alerts ?? [];

  return <div className="h-full overflow-auto bg-[#07111d] p-4 md:p-6 text-slate-100">
    <div className="mx-auto max-w-[1500px] space-y-5">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div><div className="flex items-center gap-2 text-cyan-300"><Droplets size={20}/><span className="text-xs font-mono tracking-[.2em]">CIVIC WATER OPERATIONS</span></div><h1 className="mt-1 text-2xl font-semibold">AquaSetu Supply Monitor</h1><p className="mt-1 text-sm text-slate-400">Illustrative Amravati source, treatment, storage and distribution network</p></div>
        <div className="flex flex-col items-end gap-2"><span className="rounded-lg border border-amber-400/40 bg-amber-400/10 px-3 py-2 text-xs font-semibold text-amber-200">SIMULATED DATA · NO FIELD SENSORS</span><span className={`text-[10px] ${error || (lastSuccess !== null && Date.now() - lastSuccess > 10000) ? 'text-amber-300' : 'text-emerald-300'}`}>{lastSuccess === null ? 'Connecting to backend…' : error || Date.now() - lastSuccess > 10000 ? 'Backend data stale · reconnecting' : `Backend synced · ${new Date(lastSuccess).toLocaleTimeString()}`}</span></div>
      </header>
      {error && <div role="alert" className="rounded-lg border border-rose-500/40 bg-rose-950/30 p-3 text-sm text-rose-200">{error}</div>}
      <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {[["Reservoir storage", `${n(analytics.current_reservoir_storage_m3, 0)} m³`, "Across modeled storage assets"], ["Supply / demand", `${n(analytics.water_supplied_m3h)} / ${n(analytics.water_demand_m3h)} m³/h`, "Current simulated rates"], ["Distribution efficiency", analytics.distribution_efficiency_pct == null ? '—' : `${n(analytics.distribution_efficiency_pct)}%`, "Estimated from model balance"], ["Average pressure", `${n(analytics.average_pressure_bar, 2)} bar`, "Modeled zone average"]].map(([label, value, help]) => <div key={label} className="rounded-xl border border-slate-700/70 bg-[#0b1927] p-4"><div className="text-xs text-slate-400">{label}</div><div className="mt-2 text-xl font-semibold">{value}</div><div className="mt-1 text-[11px] text-slate-500">{help}</div></div>)}
      </section>
      <WaterNetwork assets={data?.assets ?? []} pipelines={sim.last_snapshot?.pipelines?.length ? sim.last_snapshot.pipelines : data?.pipelines ?? []} zones={data?.zones ?? []} snapshot={sim.last_snapshot ?? {}} status={sim.status ?? 'stopped'} alerts={alerts} />
      <section className="grid gap-4 xl:grid-cols-2">
        <div className="space-y-4">
          <div className="rounded-xl border border-slate-700/70 bg-[#0b1927] p-4"><h2 className="mb-3 font-semibold">Simulation controls</h2><div className="mb-3 flex flex-wrap gap-2">{SCENARIOS.map(([id, label]) => <button key={id} disabled={busy} onClick={() => { setScenario(id); if (sim.status === 'running' || sim.status === 'paused') void act(() => waterApi.setScenario(session, id)); }} className={`rounded-md border px-2 py-1.5 text-[11px] ${scenario === id ? 'border-cyan-400 bg-cyan-400/15 text-cyan-200' : 'border-slate-700 text-slate-300'}`}>{label}</button>)}</div><div className="flex flex-wrap gap-2">{sim.status === 'running' ? <button disabled={busy} onClick={() => void act(() => waterApi.control(session, 'pause'))} className="control"><Pause size={14}/>Pause</button> : <button disabled={busy} onClick={() => void act(() => sim.status === 'paused' ? waterApi.control(session, 'resume') : waterApi.start(session, scenario))} className="control"><Play size={14}/>{sim.status === 'paused' ? 'Resume' : 'Start'}</button>}<button disabled={busy || !sim.simulation_id} onClick={() => void act(() => waterApi.control(session, 'stop'))} className="control"><Square size={14}/>Stop</button><button disabled={busy} onClick={() => void act(() => waterApi.reset(session, scenario))} className="control"><RotateCcw size={14}/>Reset to selected scenario</button></div><div className="mt-3 flex flex-wrap items-center gap-3 text-xs text-slate-400">Status <b className="text-slate-200">{sim.status ?? 'stopped'}</b> · Tick {sim.tick_index ?? 0} · Model {sim.model_status ?? 'loading'}<label className="ml-auto flex items-center gap-2">Speed {speed}×<input type="range" min="1" max="60" step="1" value={speed} onChange={(event) => setSpeed(Number(event.target.value))} aria-label="Simulation speed multiplier"/><button className="control" disabled={busy || !['running','paused'].includes(sim.status)} onClick={() => void act(() => waterApi.speed(session, speed))}>Apply</button></label></div></div>
          <div className="rounded-xl border border-slate-700/70 bg-[#0b1927] p-4"><h2 className="mb-3 flex items-center gap-2 font-semibold"><Activity size={16} className="text-cyan-300"/>Water quality & anomaly methods</h2><div className="grid grid-cols-3 gap-2 text-center">{[["pH", n((sim.last_snapshot as any)?.quality?.ph, 2)], ["Turbidity", `${n((sim.last_snapshot as any)?.quality?.turbidity_ntu, 2)} NTU`], ["Chlorine", `${n((sim.last_snapshot as any)?.quality?.residual_chlorine_mg_l, 2)} mg/L`]].map(([a,b])=><div key={a} className="rounded-lg bg-[#081522] p-2"><div className="text-[10px] text-slate-500">{a}</div><div className="mt-1 text-xs">{b}</div></div>)}</div><p className="mt-3 text-[11px] text-slate-500">Layered detection: engineering rules, rolling pressure statistics, and a trained Gaussian baseline model.</p></div>
        </div>
      </section>
      <section className="rounded-xl border border-slate-700/70 bg-[#0b1927] p-4"><h2 className="mb-3 flex items-center gap-2 font-semibold"><AlertTriangle size={16} className="text-amber-300"/>Anomalies & recommendations <span className="text-xs text-slate-500">({alerts.length})</span></h2>{alerts.length === 0 ? <p className="text-sm text-slate-400">No detected anomalies. Start a scenario to generate model-derived telemetry.</p> : <div className="space-y-2">{alerts.map((alert: any) => <div key={alert.alert_id} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-800 bg-[#081522] p-3"><div><div className="text-sm">{String(alert.anomaly_type).replaceAll('_', ' ')} <span className="ml-2 text-[10px] text-amber-300">{alert.severity} · {alert.detection_method}</span></div><div className="mt-1 text-xs text-slate-400">{alert.status} · {alert.asset_id}</div></div><div className="flex gap-2">{alert.status === 'open' && <button className="control" onClick={() => void act(() => waterApi.action(session, alert.alert_id, 'acknowledge'))}>Acknowledge</button>}<button className="control" onClick={() => void act(() => waterApi.action(session, alert.alert_id, 'resolve'))}>Resolve</button></div></div>)}</div>}</section>
    </div>
    <style>{`.control{display:inline-flex;align-items:center;gap:.4rem;border:1px solid #334155;border-radius:.45rem;padding:.45rem .65rem;font-size:.72rem;color:#cbd5e1;background:#0b1927}.control:disabled{opacity:.5}`}</style>
  </div>;
};
