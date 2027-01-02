import type { LucideIcon } from 'lucide-react';

export type NavItemId =
  | 'public-traffic'
  | 'traffic-video'
  | 'live-prototype'

  | 'amravati-command-center'
  | 'edge-fleet'
  | 'live-operations'
  | 'india-grid-explorer'
  | 'industrial-health'
  | 'smart-city'
  | 'decisions'
  | 'anomaly-intelligence'
  | 'federated-learning'
  | 'experiments'
  | 'privacy-security-center'
  | 'trust-model-health'
  | 'investigations'
  | 'impact-kpis'
  | 'state-analysis'
  | 'data-sources'
  | 'settings'
  // Legacy & shortcut routes
  | 'overview'
  | 'grid-regions'
  | 'meter-intelligence'
  | 'fl-lab'
  | 'privacy-security'
  | 'drift-health'
  | 'reports'
  | 'fleet'
  | 'live'
  | 'industrial'
  | 'civic'
  | 'actions'
  | 'security-center'
  | 'kpis';

export type NavSection =
  | 'CORE'
  | 'OPERATIONS'
  | 'INTELLIGENCE'
  | 'MONITORING'
  | 'SYSTEM';

export interface NavItem {
  id: NavItemId;
  label: string;
  shortLabel?: string;
  section: NavSection;
  icon: LucideIcon;
  badge?: string;
  description: string;
}

export interface GridRegionSummary {
  code: 'NR' | 'WR' | 'SR' | 'ER' | 'NER';
  name: string;
  discomCount: number;
  simulatedStatus: 'optimal' | 'syncing' | 'alert' | 'standby';
  dpEpsilon: number;
  lastRound: number;
}

export interface SystemStatus {
  simulatedEnvironment: string;
  engineVersion: string;
  privacyGuarantee: string;
  activeRound: number;
  edgeNodesOnline: number;
  totalEdgeNodes: number;
  isSimulatedOnly: boolean;
}
