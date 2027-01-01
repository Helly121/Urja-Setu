import { usePanelLoad } from './usePanelLoad';
import React, { useState, useCallback } from 'react';
import { Factory, Wrench, Gauge, Thermometer, Activity, CheckCircle2 } from 'lucide-react';
import type { AuthSession, IndustrialMachineTwin, PlatformAlert, PlatformDecision } from '../../types/platform';
import { MULTI_VERTICAL_RESULTS, REPLAY_INDUSTRIAL_TWINS } from '../../data/replaySnapshot';
import { approveDecisionApi, fetchAlerts, fetchDecisions } from '../../services/controlPlaneApi';
import { canApproveOrExecuteDecision, filterItemsBySession } from '../../services/rbac';

interface IndustrialHealthViewProps {
  session: AuthSession;
  onReplayDetected: () => void;
}

const Sparkline: React.FC<{ values: number[]; color: string }> = ({ values, color }) => {
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = Math.max(max - min, 1e-4);
  const pts = values
    .map((v, i) => {
      const x = (i / Math.max(values.length - 1, 1)) * 120;
      const y = 26 - ((v - min) / span) * 22;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(' ');
  return (
    <svg width="120" height="28" viewBox="0 0 120 28" className="overflow-visible">
      <polyline fill="none" stroke={color} strokeWidth="2" strokeLinecap="round" points={pts} />
    </svg>
  );
};

export const IndustrialHealthView: React.FC<IndustrialHealthViewProps> = ({
  session,
  onReplayDetected,
}) => {
  const [twins, setTwins] = useState<IndustrialMachineTwin[]>(() =>
    filterItemsBySession(REPLAY_INDUSTRIAL_TWINS, session),
  );
  const [orders, setOrders] = useState<PlatformDecision[]>([]);
  const [alerts, setAlerts] = useState<PlatformAlert[]>([]);

  const loadData = useCallback(async (signal: AbortSignal) => {
    const [decRes, alertRes] = await Promise.all([fetchDecisions(session), fetchAlerts(session)]);
    if (signal.aborted) return;
    if (decRes.isReplayMode || alertRes.isReplayMode) onReplayDetected();

    const indOrders = filterItemsBySession(decRes.data.decisions, session).filter(
      (d) => d.vertical === 'industrial',
    );
    const indAlerts = filterItemsBySession(alertRes.data.alerts, session).filter(
      (a) => a.vertical === 'industrial',
    );
    setOrders(indOrders);
    setAlerts(indAlerts);

    // Reflect executed motor stop on machine twins
    const stoppedDevices = new Set(
      indOrders
        .filter((o) => o.status === 'executed' && o.actuator_command.command_type === 'stop_motor')
        .map((o) => o.device_id),
    );
    setTwins(
      filterItemsBySession(REPLAY_INDUSTRIAL_TWINS, session).map((t) =>
        stoppedDevices.has(t.device_id)
          ? { ...t, status: 'stopped', rpm: 0, motor_current_a: 0, vibration_rms: 0.02 }
          : t,
      ),
    );
  }, [session, onReplayDetected]);

  const { loading, failed, refresh } = usePanelLoad(loadData);

  const [commandError, setCommandError] = useState(false);
  const handleApproveAndExecute = async (dec: PlatformDecision) => {
    const res = await approveDecisionApi(session, dec.decision_id, true);
    if (res.isReplayMode) onReplayDetected();
    setOrders((prev) => prev.map((o) => (o.decision_id === dec.decision_id ? res.data : o)));
    if (res.data.status === 'executed' && res.data.actuator_command.command_type === 'stop_motor') {
      setTwins((prev) =>
        prev.map((t) =>
          t.device_id === dec.device_id
            ? { ...t, status: 'stopped', rpm: 0, motor_current_a: 0, vibration_rms: 0.02 }
            : t,
        ),
      );
    }
  };

  const indBench = MULTI_VERTICAL_RESULTS.industrial;

  if (failed) return <p role="alert">Data unavailable. Check your access. <button onClick={refresh}>Retry</button></p>;
  if (loading) return <p role="status">Loading…</p>;

  return (
    <div className="h-full overflow-y-auto p-6 space-y-6 bg-[#050B14]">
      {commandError && <p role="alert">Action unconfirmed. Refresh the decision before retrying. <button onClick={refresh}>Refresh</button></p>}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 text-xs font-mono text-amber-400 uppercase tracking-wider">
            <Factory className="w-4 h-4" />
            <span>Amravati MIDC IIoT Predictive Maintenance • Digital Twins</span>
          </div>
          <h1 className="text-xl font-display font-bold text-white mt-1">
            Industrial Machine Health, RUL &amp; Maintenance Orders
          </h1>
        </div>
        <div className="text-xs font-mono text-slate-400 px-3 py-1.5 rounded-lg bg-[#081322] border border-[#162C4A]">
          DP-FedAvg Fault AUC: <span className="text-[#B8FF65] font-bold">{indBench.task_a_fault_classification.dp_fedavg.roc_auc.mean}</span> ·
          DP-FedProx RUL MAE: <span className="text-[#38BDF8] font-bold">{indBench.task_b_rul_regression.dp_fedprox.mae_hours.mean}h</span>
        </div>
      </div>

      {/* Machine Twin Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
        {twins.map((twin) => {
          const rulPct = Math.min(100, Math.round((twin.rul_hours / 125) * 100));
          const rulColor =
            twin.status === 'stopped'
              ? 'bg-slate-400'
              : twin.rul_hours < 30
                ? 'bg-red-500'
                : twin.rul_hours < 60
                  ? 'bg-amber-400'
                  : 'bg-[#B8FF65]';
          return (
            <div key={twin.device_id} className="rounded-xl border border-[#162C4A] bg-[#081322] p-4 space-y-3">
              <div className="flex items-start justify-between">
                <div>
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-display font-bold text-white">{twin.device_id}</span>
                    <span className="text-[10px] font-mono uppercase px-1.5 py-0.5 rounded bg-[#0E1E34] text-[#38BDF8]">
                      {twin.machine_type}
                    </span>
                  </div>
                  <div className="text-[11px] font-mono text-slate-400 mt-0.5">{twin.factory_name}</div>
                </div>
                <span
                  className={`text-[10px] font-mono uppercase px-2 py-0.5 rounded-full border ${
                    twin.status === 'critical'
                      ? 'bg-red-500/15 border-red-500/40 text-red-300'
                      : twin.status === 'degrading'
                        ? 'bg-amber-500/15 border-amber-500/40 text-amber-300'
                        : twin.status === 'stopped'
                          ? 'bg-slate-500/15 border-slate-500/40 text-slate-300'
                          : 'bg-emerald-500/15 border-emerald-500/40 text-emerald-300'
                  }`}
                >
                  {twin.status}
                </span>
              </div>

              {/* RUL Gauge */}
              <div className="p-2.5 rounded-lg bg-[#050C16] border border-[#12243A]">
                <div className="flex items-center justify-between text-[11px] font-mono mb-1.5">
                  <span className="inline-flex items-center gap-1 text-slate-400">
                    <Gauge className="w-3.5 h-3.5 text-[#38BDF8]" />
                    Remaining Useful Life (RUL)
                  </span>
                  <span className="font-bold text-white">{twin.rul_hours.toFixed(1)} hrs</span>
                </div>
                <div className="h-2 rounded-full bg-[#102033] overflow-hidden">
                  <div className={`h-full ${rulColor}`} style={{ width: `${rulPct}%` }} />
                </div>
              </div>

              {/* Vibration + Temperature Sparklines */}
              <div className="grid grid-cols-2 gap-2.5">
                <div className="p-2.5 rounded-lg bg-[#050C16] border border-[#12243A]">
                  <div className="flex items-center justify-between text-[10px] font-mono text-slate-400 mb-1">
                    <span className="inline-flex items-center gap-1">
                      <Activity className="w-3 h-3 text-amber-400" /> Vib RMS
                    </span>
                    <span className="text-white font-bold">{twin.vibration_rms.toFixed(2)} mm/s</span>
                  </div>
                  <Sparkline values={twin.vibration_trend} color="#F59E0B" />
                </div>
                <div className="p-2.5 rounded-lg bg-[#050C16] border border-[#12243A]">
                  <div className="flex items-center justify-between text-[10px] font-mono text-slate-400 mb-1">
                    <span className="inline-flex items-center gap-1">
                      <Thermometer className="w-3 h-3 text-[#38BDF8]" /> Temp
                    </span>
                    <span className="text-white font-bold">{twin.temperature_c.toFixed(1)} °C</span>
                  </div>
                  <Sparkline values={twin.temperature_trend} color="#38BDF8" />
                </div>
              </div>

              <div className="flex items-center justify-between text-[11px] font-mono text-slate-400 pt-1">
                <span>RPM: {twin.rpm}</span>
                <span>Current: {twin.motor_current_a} A</span>
                <span>Health: {twin.health_score}/100</span>
              </div>
            </div>
          );
        })}
      </div>

      {/* Maintenance Work Orders & Fault Timeline */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="rounded-xl border border-[#162C4A] bg-[#081322] p-4 space-y-3">
          <div className="flex items-center gap-2 text-xs font-mono text-[#B8FF65] uppercase">
            <Wrench className="w-4 h-4" />
            <span>Maintenance Work Orders</span>
          </div>
          {orders.map((ord) => (
            <div key={ord.decision_id} className="p-3 rounded-lg bg-[#050C16] border border-[#14253B] space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-semibold text-white">{ord.title}</span>
                <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-[#0E1E34] text-[#38BDF8] uppercase">
                  {ord.status}
                </span>
              </div>
              <p className="text-xs text-slate-400">{ord.description}</p>
              <div className="flex items-center justify-between text-[11px] font-mono text-slate-300">
                <span>{ord.expected_benefit}</span>
                {ord.status === 'proposed' &&
                  canApproveOrExecuteDecision(session, ord.vertical, ord.node_id) && (
                    <button
                      type="button"
                      onClick={() => { setCommandError(false); void handleApproveAndExecute(ord).catch(() => setCommandError(true)); }}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-[#B8FF65] text-black font-bold text-[11px]"
                    >
                      <CheckCircle2 className="w-3 h-3" />
                      Approve &amp; Stop Motor
                    </button>
                  )}
              </div>
            </div>
          ))}
        </div>

        <div className="rounded-xl border border-[#162C4A] bg-[#081322] p-4 space-y-3">
          <div className="text-xs font-mono text-[#38BDF8] uppercase">
            Recent Industrial Fault Timeline
          </div>
          {alerts.map((al) => (
            <div
              key={al.idempotency_key}
              className="p-2.5 rounded-lg bg-[#050C16] border border-[#14253B] flex items-center justify-between text-xs font-mono"
            >
              <div>
                <span className="text-white font-semibold">{al.device_id}</span>
                <span className="text-slate-400 ml-2">({al.alert_reason ?? 'degradation'})</span>
              </div>
              <span className="text-amber-300">{(al.anomaly_score * 100).toFixed(0)}% anomaly</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
