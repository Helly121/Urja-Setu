import { usePanelLoad } from './usePanelLoad';
import React, { useState, useEffect, useCallback } from 'react';
import { Server, Wifi, WifiOff, Cpu, HardDrive, Activity, ShieldAlert, RefreshCw } from 'lucide-react';
import type { AuthSession, EdgeHeartbeat } from '../../types/platform';
import { fetchFleetStatus, toggleNodePartitionApi } from '../../services/controlPlaneApi';
import { filterItemsBySession } from '../../services/rbac';

interface EdgeFleetViewProps {
  session: AuthSession;
  onReplayDetected: () => void;
}

export const EdgeFleetView: React.FC<EdgeFleetViewProps> = ({ session, onReplayDetected }) => {
  const [nodes, setNodes] = useState<EdgeHeartbeat[]>([]);
  const [partitionedMap, setPartitionedMap] = useState<Record<string, boolean>>({});

  const loadFleet = useCallback(async (signal: AbortSignal) => {
    const res = await fetchFleetStatus(session);
    if (signal.aborted) return;
    if (res.isReplayMode) onReplayDetected();
    const filtered = filterItemsBySession(res.data.nodes, session);
    setNodes(filtered);
  }, [session, onReplayDetected]);

  const { loading, failed, refresh } = usePanelLoad(loadFleet);

  // While any node is partitioned in UI demo, tick buffered queue depth to show local inference continues
  useEffect(() => {
    const hasPartition = Object.values(partitionedMap).some(Boolean);
    if (!hasPartition) return;
    const timer = setInterval(() => {
      setNodes((prev) =>
        prev.map((n) =>
          partitionedMap[n.node_id]
            ? {
                ...n,
                status: 'offline_buffered',
                queue_depth: n.queue_depth + 2,
                local_alerts_count:
                  n.inference_status === 'unavailable'
                    ? n.local_alerts_count
                    : n.local_alerts_count + 1,
                ts: new Date().toISOString(),
              }
            : n,
        ),
      );
    }, 1500);
    return () => clearInterval(timer);
  }, [partitionedMap]);

  const handleTogglePartition = async (nodeId: string) => {
    const nextState = !partitionedMap[nodeId];
    setPartitionedMap((prev) => ({ ...prev, [nodeId]: nextState }));
    if (session.isReplayMode) {
      onReplayDetected();
    } else {
      const res = await toggleNodePartitionApi(nodeId, nextState);
      if (res.isReplayMode) onReplayDetected();
    }

    setNodes((prev) =>
      prev.map((n) =>
        n.node_id === nodeId
          ? {
              ...n,
              status: nextState ? 'offline_buffered' : 'online',
              queue_depth: nextState ? Math.max(1, n.queue_depth + 1) : 0,
            }
          : n,
      ),
    );
  };

  if (failed) return <p role="alert">Data unavailable. Check your access. <button onClick={refresh}>Retry</button></p>;
  if (loading) return <p role="status">Loading…</p>;

  return (
    <div className="h-full overflow-y-auto p-6 space-y-6 bg-[#050B14]">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 text-xs font-mono text-[#38BDF8] uppercase tracking-wider">
            <Server className="w-4 h-4" />
            <span>Autonomous Edge Node Fleet • Constrained Pi-4 Profile (1 vCPU / 512 MB)</span>
          </div>
          <h1 className="text-xl font-display font-bold text-white mt-1">
            Edge Runtime Health &amp; Partition Resilience
          </h1>
          <p className="text-xs text-slate-400 mt-0.5">
            Nodes run local inference when a compatible model is available. Raw telemetry stays on the edge.
          </p>
        </div>

        <button
          type="button"
          onClick={() => refresh()}
          className="inline-flex items-center gap-2 px-3 py-2 rounded-lg bg-[#0A1828] border border-[#1E3A5F] hover:border-[#38BDF8]/50 text-xs font-mono text-slate-200"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin text-[#38BDF8]' : ''}`} />
          <span>Refresh Fleet</span>
        </button>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
        {nodes.map((node) => {
          const isCut = Boolean(partitionedMap[node.node_id]) || node.status === 'offline_buffered';
          const inferenceUnavailable = node.inference_status === 'unavailable';
          const memPct = Math.min(100, Math.round((node.memory_mb / node.memory_budget_mb) * 100));
          return (
            <div
              key={node.node_id}
              className={`rounded-xl border p-4 bg-[#081322] transition-colors ${
                isCut ? 'border-amber-500/60' : 'border-[#162C4A]'
              }`}
            >
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-display font-bold text-white">{node.node_id}</span>
                    <span className="px-1.5 py-0.5 rounded text-[10px] font-mono uppercase bg-[#0E1E34] text-[#38BDF8] border border-[#1B3556]">
                      {node.vertical}
                    </span>
                  </div>
                  <div className="text-[11px] font-mono text-slate-400 mt-0.5">
                    {inferenceUnavailable
                      ? 'INFERENCE UNAVAILABLE · MODEL MISSING'
                      : `${node.model_version} · FL Rd #${node.last_fl_round}`}
                  </div>
                </div>

                <span
                  className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-mono font-semibold ${
                    isCut
                      ? 'bg-amber-500/15 text-amber-300 border border-amber-500/40'
                      : 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/40'
                  }`}
                >
                  {isCut ? <WifiOff className="w-3 h-3" /> : <Wifi className="w-3 h-3" />}
                  {isCut ? 'OFFLINE BUFFERED' : 'ONLINE'}
                </span>
              </div>

              <div className="grid grid-cols-2 gap-2.5 mt-4 text-xs font-mono">
                <div className="p-2.5 rounded-lg bg-[#050C16] border border-[#12243A]">
                  <div className="flex items-center gap-1.5 text-[10px] text-slate-400">
                    <Cpu className="w-3 h-3 text-[#38BDF8]" />
                    <span>CPU ({node.cpus_budget} vCPU)</span>
                  </div>
                  <div className="text-sm font-bold text-white mt-1">{node.cpu_percent.toFixed(1)}%</div>
                </div>
                <div className="p-2.5 rounded-lg bg-[#050C16] border border-[#12243A]">
                  <div className="flex items-center gap-1.5 text-[10px] text-slate-400">
                    <HardDrive className="w-3 h-3 text-[#B8FF65]" />
                    <span>RAM ({memPct}%)</span>
                  </div>
                  <div className="text-sm font-bold text-white mt-1">
                    {node.memory_mb.toFixed(0)} / {node.memory_budget_mb} MB
                  </div>
                </div>
                <div className="p-2.5 rounded-lg bg-[#050C16] border border-[#12243A]">
                  <div className="flex items-center gap-1.5 text-[10px] text-slate-400">
                    <Activity className="w-3 h-3 text-[#38BDF8]" />
                    <span>ONNX Latency</span>
                  </div>
                  <div className="text-sm font-bold text-white mt-1">
                    {inferenceUnavailable
                      ? 'N/A · no model loaded'
                      : `${node.inference_latency_p95_ms.toFixed(3)} ms p95`}
                  </div>
                </div>
                <div className="p-2.5 rounded-lg bg-[#050C16] border border-[#12243A]">
                  <div className="flex items-center gap-1.5 text-[10px] text-slate-400">
                    <ShieldAlert className="w-3 h-3 text-amber-400" />
                    <span>Outbound Queue</span>
                  </div>
                  <div className="text-sm font-bold text-white mt-1">
                    {node.queue_depth} awaiting delivery · {node.local_alerts_count} alerts
                  </div>
                </div>
                {node.vertical === 'industrial' && (
                  <div className="p-2.5 rounded-lg bg-[#050C16] border border-[#12243A]">
                    <div className="flex items-center gap-1.5 text-[10px] text-slate-400">
                      <HardDrive className="w-3 h-3 text-[#B8FF65]" />
                      <span>Stored Industrial Observations</span>
                    </div>
                    <div className="text-sm font-bold text-white mt-1">
                      {node.industrial_observation_count ?? 0} stored locally
                    </div>
                  </div>
                )}
              </div>

              <div className="mt-4 pt-3 border-t border-[#14253B] flex items-center justify-between">
                <span className="text-[10px] font-mono text-slate-400">
                  {inferenceUnavailable
                    ? 'Telemetry ingestion active · observations buffered locally'
                    : isCut
                      ? 'Local inference active · buffering SQLite'
                      : node.queue_depth > 0
                        ? 'Outbound delivery pending'
                        : 'Store-and-forward synced'}
                </span>
                <button
                  type="button"
                  onClick={() => void handleTogglePartition(node.node_id)}
                  className={`px-3 py-1.5 rounded-lg text-[11px] font-mono font-semibold border transition-colors ${
                    isCut
                      ? 'bg-emerald-500/15 border-emerald-500/40 text-emerald-300 hover:bg-emerald-500/25'
                      : 'bg-amber-500/15 border-amber-500/40 text-amber-300 hover:bg-amber-500/25'
                  }`}
                >
                  {isCut ? 'Restore Network' : 'Cut Network'}
                </button>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
};
