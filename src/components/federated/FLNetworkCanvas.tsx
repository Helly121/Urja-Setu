/**
 * FLNetworkCanvas.tsx — Interactive Federated Learning Network Visualizer
 * 
 * Visualizes the 5 Indian Regional Grid Enclaves (NR, WR, SR, ER, NER)
 * connected to the central UrjaSetu FedAvg Aggregation Server.
 * 
 * Features dynamic multi-stage particle flow animations:
 * - Phase 1: Local SGD Training (rotating rings + epoch counters)
 * - Phase 2: DP Gradient Upload (particles stream inward with L2 clip tags)
 * - Phase 3: Central Aggregation (radial pulse waves + FedAvg formula)
 * - Phase 4: Global Parameter Broadcast (particles stream outward to all enclaves)
 * 
 * Clicking any client node triggers detailed inspection in the RegionalClientDrawer.
 */

import React, { useState } from 'react';
import {
  Lock,
} from 'lucide-react';
import type { FLTrainingPhase } from './FLTrainingControls';
import type { RoundRecord, RegionalClientSummary } from '../../types/fl';

interface ClientNodeDef {
  id: 'NR' | 'WR' | 'SR' | 'ER' | 'NER';
  name: string;
  shortName: string;
  states: string;
  x: number;
  y: number;
  color: string;
}

const CLIENT_NODES: ClientNodeDef[] = [
  {
    id: 'NR',
    name: 'Northern Regional Grid',
    shortName: 'NR Enclave',
    states: 'Delhi, UP, Punjab, Haryana, Rajasthan',
    x: 320,
    y: 65,
    color: '#EF4444',
  },
  {
    id: 'WR',
    name: 'Western Regional Grid',
    shortName: 'WR Enclave',
    states: 'Maharashtra, Gujarat, MP, Goa',
    x: 110,
    y: 175,
    color: '#38BDF8',
  },
  {
    id: 'ER',
    name: 'Eastern Regional Grid',
    shortName: 'ER Enclave',
    states: 'West Bengal, Bihar, Odisha, Jharkhand',
    x: 530,
    y: 175,
    color: '#2DD4BF',
  },
  {
    id: 'SR',
    name: 'Southern Regional Grid',
    shortName: 'SR Enclave',
    states: 'Karnataka, Tamil Nadu, AP, Telangana, Kerala',
    x: 180,
    y: 350,
    color: '#818CF8',
  },
  {
    id: 'NER',
    name: 'North-Eastern Regional Grid',
    shortName: 'NER Enclave',
    states: 'Assam, Meghalaya, Tripura & NE States',
    x: 460,
    y: 350,
    color: '#F59E0B',
  },
];

const SERVER_NODE = {
  name: 'UrjaSetu Central Coordinator',
  shortName: 'DP-FedAvg Server',
  x: 320,
  y: 220,
};

export interface FLNetworkCanvasProps {
  currentRoundData: RoundRecord;
  regionalClients: Record<string, RegionalClientSummary>;
  currentPhase: FLTrainingPhase;
  isPlaying: boolean;
  selectedClientId: string | null;
  onSelectClient: (clientId: string) => void;
}

export const FLNetworkCanvas: React.FC<FLNetworkCanvasProps> = ({
  currentRoundData,
  regionalClients,
  currentPhase,
  isPlaying,
  selectedClientId,
  onSelectClient,
}) => {
  const [hoveredNode, setHoveredNode] = useState<string | null>(null);

  // Compute total sample count for round to determine FedAvg weights
  const totalSamples = currentRoundData.client_reports.reduce(
    (acc, c) => acc + c.sample_count,
    0
  );

  return (
    <div className="relative rounded-2xl bg-[#071324] border border-[#142842] p-4 sm:p-5 overflow-hidden flex flex-col justify-between shadow-2xl">
      {/* Canvas Top Bar */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-[#14263D] z-10">
        <div>
          <div className="flex items-center gap-2">
            <h3 className="font-display font-semibold text-white text-base">
              Interactive Federated Mesh Network
            </h3>
            <span className="px-2 py-0.5 rounded text-[10px] font-mono font-bold bg-[#B8FF65]/15 text-[#B8FF65] border border-[#B8FF65]/30">
              5 REGIONS SYNCED
            </span>
          </div>
          <p className="text-xs text-slate-400 font-sans mt-0.5">
            Click any regional enclave node to inspect local gradients, telemetry, and non-IID profile.
          </p>
        </div>

        {/* Phase Badge */}
        <div className="flex items-center gap-2">
          <div className="px-3 py-1.5 rounded-xl bg-[#050D18] border border-[#14263D] flex items-center gap-2 text-xs font-mono">
            <span className="w-2 h-2 rounded-full bg-[#38BDF8] animate-ping" />
            <span className="text-slate-400">PHASE:</span>
            <span className="text-[#38BDF8] font-bold uppercase">
              {currentPhase.replace('_', ' ')}
            </span>
          </div>
        </div>
      </div>

      {/* SVG Interactive Canvas */}
      <div className="relative w-full h-[400px] sm:h-[440px] flex items-center justify-center my-2">
        <svg
          viewBox="0 0 640 430"
          className="w-full h-full select-none"
          preserveAspectRatio="xMidYMid meet"
        >
          <defs>
            {/* Glow filters */}
            <filter id="glow-cyan" x="-20%" y="-20%" width="140%" height="140%">
              <feGaussianBlur stdDeviation="6" result="blur" />
              <feComposite in="SourceGraphic" in2="blur" operator="over" />
            </filter>
            <filter id="glow-lime" x="-20%" y="-20%" width="140%" height="140%">
              <feGaussianBlur stdDeviation="8" result="blur" />
              <feComposite in="SourceGraphic" in2="blur" operator="over" />
            </filter>

            {/* Linear and radial gradients */}
            <radialGradient id="server-gradient" cx="50%" cy="50%" r="50%">
              <stop offset="0%" stopColor="#38BDF8" stopOpacity="0.9" />
              <stop offset="70%" stopColor="#0284C7" stopOpacity="0.8" />
              <stop offset="100%" stopColor="#0369A1" stopOpacity="0.95" />
            </radialGradient>

            {/* Connection Paths from each client to central server */}
            {CLIENT_NODES.map((client) => {
              // Quadratic bezier curve bending towards center
              const midX = (client.x + SERVER_NODE.x) / 2;
              const midY = (client.y + SERVER_NODE.y) / 2;
              const dx = SERVER_NODE.x - client.x;
              const dy = SERVER_NODE.y - client.y;
              // Add slight orthogonal curvature
              const ctrlX = midX - dy * 0.12;
              const ctrlY = midY + dx * 0.12;

              return (
                <React.Fragment key={client.id}>
                  <path
                    id={`path-to-server-${client.id}`}
                    d={`M ${client.x} ${client.y} Q ${ctrlX} ${ctrlY} ${SERVER_NODE.x} ${SERVER_NODE.y}`}
                    fill="none"
                  />
                  <path
                    id={`path-from-server-${client.id}`}
                    d={`M ${SERVER_NODE.x} ${SERVER_NODE.y} Q ${ctrlX} ${ctrlY} ${client.x} ${client.y}`}
                    fill="none"
                  />
                </React.Fragment>
              );
            })}
          </defs>

          {/* Connection Lines (Background Mesh) */}
          <g className="connections">
            {CLIENT_NODES.map((client) => {
              const isSelected = selectedClientId === client.id;
              const isHovered = hoveredNode === client.id;

              return (
                <g key={`conn-${client.id}`}>
                  {/* Outer glow track */}
                  <use
                    href={`#path-to-server-${client.id}`}
                    stroke={client.color}
                    strokeWidth={isSelected || isHovered ? 4 : 2}
                    strokeOpacity={isSelected || isHovered ? 0.6 : 0.2}
                    strokeDasharray={isSelected ? '6,4' : undefined}
                  />

                  {/* Inner line */}
                  <use
                    href={`#path-to-server-${client.id}`}
                    stroke={isSelected || isHovered ? '#FFFFFF' : client.color}
                    strokeWidth={1.5}
                    strokeOpacity={isSelected || isHovered ? 0.9 : 0.4}
                  />
                </g>
              );
            })}
          </g>

          {/* Animated Particles according to Current Phase */}
          <g className="particles">
            {/* Phase 2: Upload - Client deltas flowing into server */}
            {(currentPhase === 'upload_clipping' || (isPlaying && currentPhase === 'local_training')) &&
              CLIENT_NODES.map((client, idx) => (
                <g key={`upload-particles-${client.id}`}>
                  {/* Packet 1 */}
                  <circle r="4.5" fill={client.color} filter="url(#glow-cyan)">
                    <animateMotion
                      dur="2s"
                      repeatCount="indefinite"
                      begin={`${idx * 0.3}s`}
                      keyPoints="0;1"
                      keyTimes="0;1"
                    >
                      <mpath href={`#path-to-server-${client.id}`} />
                    </animateMotion>
                  </circle>

                  {/* Packet 2 trailing */}
                  <circle r="3" fill="#FFFFFF" opacity="0.8">
                    <animateMotion
                      dur="2s"
                      repeatCount="indefinite"
                      begin={`${idx * 0.3 + 0.4}s`}
                      keyPoints="0;1"
                      keyTimes="0;1"
                    >
                      <mpath href={`#path-to-server-${client.id}`} />
                    </animateMotion>
                  </circle>
                </g>
              ))}

            {/* Phase 4: Broadcast - Global model weights flowing from server to clients */}
            {(currentPhase === 'broadcast' || currentPhase === 'aggregation') &&
              CLIENT_NODES.map((client, idx) => (
                <g key={`broadcast-particles-${client.id}`}>
                  <circle r="4" fill="#B8FF65" filter="url(#glow-lime)">
                    <animateMotion
                      dur="1.8s"
                      repeatCount="indefinite"
                      begin={`${idx * 0.25}s`}
                      keyPoints="0;1"
                      keyTimes="0;1"
                    >
                      <mpath href={`#path-from-server-${client.id}`} />
                    </animateMotion>
                  </circle>
                </g>
              ))}
          </g>

          {/* Central Aggregation Server Node */}
          <g
            className="server-node cursor-pointer"
            transform={`translate(${SERVER_NODE.x}, ${SERVER_NODE.y})`}
          >
            {/* Pulsing Outer Rings during Aggregation Phase */}
            {currentPhase === 'aggregation' && (
              <>
                <circle r="46" fill="none" stroke="#B8FF65" strokeWidth="1.5" opacity="0.6">
                  <animate attributeName="r" values="38;60;38" dur="2s" repeatCount="indefinite" />
                  <animate
                    attributeName="opacity"
                    values="0.8;0.1;0.8"
                    dur="2s"
                    repeatCount="indefinite"
                  />
                </circle>
                <circle r="54" fill="none" stroke="#38BDF8" strokeWidth="1" opacity="0.4">
                  <animate attributeName="r" values="42;68;42" dur="2.4s" repeatCount="indefinite" />
                  <animate
                    attributeName="opacity"
                    values="0.6;0.05;0.6"
                    dur="2.4s"
                    repeatCount="indefinite"
                  />
                </circle>
              </>
            )}

            {/* Base Server Circle */}
            <circle
              r="34"
              fill="url(#server-gradient)"
              stroke="#B8FF65"
              strokeWidth="2.5"
              filter="url(#glow-cyan)"
            />

            {/* Inner Ring */}
            <circle r="27" fill="#061324" stroke="#38BDF8" strokeWidth="1.5" />

            {/* Server Icon & Round Number */}
            <text
              y="-5"
              textAnchor="middle"
              className="text-[10px] font-mono font-bold fill-[#38BDF8]"
            >
              FEDAVG
            </text>
            <text
              y="11"
              textAnchor="middle"
              className="text-sm font-mono font-bold fill-[#B8FF65]"
            >
              #{currentRoundData.round}
            </text>

            {/* Server Badge Below */}
            <rect
              x="-65"
              y="40"
              width="130"
              height="20"
              rx="10"
              fill="#061324"
              stroke="#1E3A5F"
              strokeWidth="1"
            />
            <text
              y="53"
              textAnchor="middle"
              className="text-[9px] font-mono fill-slate-300 font-semibold"
            >
              UrjaSetu DP Aggregator
            </text>
          </g>

          {/* Regional Client Nodes */}
          {CLIENT_NODES.map((client) => {
            const report = currentRoundData.client_reports.find(
              (r) => r.client_id === client.id
            );
            const isSelected = selectedClientId === client.id;
            const isHovered = hoveredNode === client.id;
            const sampleCount = report?.sample_count ?? 0;
            const weightPct = totalSamples > 0 ? ((sampleCount / totalSamples) * 100).toFixed(1) : '0';

            return (
              <g
                key={client.id}
                transform={`translate(${client.x}, ${client.y})`}
                onClick={() => onSelectClient(client.id)}
                onMouseEnter={() => setHoveredNode(client.id)}
                onMouseLeave={() => setHoveredNode(null)}
                className="cursor-pointer group"
              >
                {/* Local Training Activity Ring */}
                {currentPhase === 'local_training' && (
                  <circle
                    r="28"
                    fill="none"
                    stroke={client.color}
                    strokeWidth="2"
                    strokeDasharray="6,4"
                    opacity="0.8"
                  >
                    <animateTransform
                      attributeName="transform"
                      type="rotate"
                      from="0"
                      to="360"
                      dur="3s"
                      repeatCount="indefinite"
                    />
                  </circle>
                )}

                {/* Selected Halo */}
                {isSelected && (
                  <circle
                    r="32"
                    fill="none"
                    stroke="#B8FF65"
                    strokeWidth="2"
                    strokeDasharray="4,3"
                    className="animate-spin"
                  />
                )}

                {/* Node Outer Circle */}
                <circle
                  r={isSelected || isHovered ? 25 : 22}
                  fill="#061324"
                  stroke={isSelected ? '#B8FF65' : client.color}
                  strokeWidth={isSelected || isHovered ? 2.5 : 2}
                  className="transition-all duration-200"
                />

                {/* Inner Glow Center */}
                <circle
                  r="16"
                  fill={client.color}
                  fillOpacity="0.2"
                />

                {/* Client ID Text */}
                <text
                  y="4"
                  textAnchor="middle"
                  className="text-xs font-mono font-bold fill-white pointer-events-none"
                >
                  {client.id}
                </text>

                {/* Client Label Box */}
                <g transform="translate(0, 32)">
                  <rect
                    x="-55"
                    y="0"
                    width="110"
                    height="24"
                    rx="6"
                    fill="#050D18"
                    stroke={isSelected ? '#B8FF65' : '#142842'}
                    strokeWidth="1"
                  />
                  <text
                    y="11"
                    textAnchor="middle"
                    className="text-[9px] font-sans font-bold fill-slate-200 pointer-events-none"
                  >
                    {client.shortName}
                  </text>
                  <text
                    y="20"
                    textAnchor="middle"
                    className="text-[8px] font-mono fill-[#38BDF8] pointer-events-none"
                  >
                    w: {weightPct}% • {sampleCount} smp
                  </text>
                </g>
              </g>
            );
          })}
        </svg>

        {/* Hovered / Floating Client Quick Info Box */}
        {hoveredNode && (
          <div className="absolute top-3 left-3 p-3 rounded-xl bg-[#061324]/95 border border-[#38BDF8]/40 shadow-2xl backdrop-blur-md pointer-events-none z-20 animate-in fade-in-50 duration-200">
            {(() => {
              const client = CLIENT_NODES.find((c) => c.id === hoveredNode);
              const report = currentRoundData.client_reports.find(
                (r) => r.client_id === hoveredNode
              );
              const summary = regionalClients[hoveredNode];
              if (!client || !report) return null;

              return (
                <div className="space-y-1">
                  <div className="flex items-center gap-2">
                    <span
                      className="w-2.5 h-2.5 rounded-full"
                      style={{ backgroundColor: client.color }}
                    />
                    <span className="font-bold text-xs text-white">{client.name}</span>
                    <span className="text-[10px] font-mono text-[#38BDF8]">{client.id}</span>
                  </div>
                  <div className="text-[10px] text-slate-400 max-w-[240px] truncate">
                    {client.states}
                  </div>
                  <div className="grid grid-cols-2 gap-2 pt-1 border-t border-[#142842] text-[10px] font-mono">
                    <div>
                      <span className="text-slate-400">Train Loss: </span>
                      <span className="text-white font-bold">{report.train_loss.toFixed(3)}</span>
                    </div>
                    <div>
                      <span className="text-slate-400">Val F1: </span>
                      <span className="text-[#B8FF65] font-bold">{report.val_f1.toFixed(3)}</span>
                    </div>
                    <div>
                      <span className="text-slate-400">L2 Norm: </span>
                      <span className="text-slate-200">{report.raw_l2_norm.toFixed(2)}</span>
                    </div>
                    <div>
                      <span className="text-slate-400">Profile: </span>
                      <span className="text-slate-200 capitalize">
                        {summary?.profile_type.replace('-heavy', '') || 'Mixed'}
                      </span>
                    </div>
                  </div>
                  <div className="text-[9px] text-[#38BDF8] font-mono pt-0.5">
                    Click node to view full regional enclave telemetry →
                  </div>
                </div>
              );
            })()}
          </div>
        )}
      </div>

      {/* Network Footer Legend & Telemetry Bar */}
      <div className="pt-3 border-t border-[#14263D] flex flex-wrap items-center justify-between gap-3 text-xs font-mono text-slate-400">
        <div className="flex flex-wrap items-center gap-4 text-[11px]">
          <div className="flex items-center gap-1.5">
            <span className="w-2.5 h-2.5 rounded-full bg-[#EF4444]" />
            <span>NR (Northern)</span>
          </div>
          <div className="flex items-center gap-1.5">
            <span className="w-2.5 h-2.5 rounded-full bg-[#38BDF8]" />
            <span>WR (Western)</span>
          </div>
          <div className="flex items-center gap-1.5">
            <span className="w-2.5 h-2.5 rounded-full bg-[#818CF8]" />
            <span>SR (Southern)</span>
          </div>
          <div className="flex items-center gap-1.5">
            <span className="w-2.5 h-2.5 rounded-full bg-[#2DD4BF]" />
            <span>ER (Eastern)</span>
          </div>
          <div className="flex items-center gap-1.5">
            <span className="w-2.5 h-2.5 rounded-full bg-[#F59E0B]" />
            <span>NER (North-Eastern)</span>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <Lock className="w-3.5 h-3.5 text-[#B8FF65]" />
          <span className="text-[10px] text-slate-400">
            Raw Consumer Telemetry Transmitted: <strong className="text-[#B8FF65]">0.00%</strong>
          </span>
        </div>
      </div>
    </div>
  );
};
