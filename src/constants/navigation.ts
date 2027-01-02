import {
  Globe,
  Activity,
  Map as MapIcon,
  Share2,
  FlaskConical,
  ShieldCheck,
  SearchCheck,
  Database,
  Sliders,
  MapPin,
  Route,
} from 'lucide-react';
import type { NavItem, NavItemId } from '../types';

export type AmravatiSection = 'fleet' | 'decisions' | 'privacy' | 'kpis';

// Clean sidebar: Landing button in Sidebar + these 11 primary views (zero sidebar badges)
export const NAV_ITEMS: NavItem[] = [
  {
    id: 'public-traffic',
    label: 'Civic Intelligence',
    shortLabel: 'Civic AI',
    section: 'CORE',
    icon: Route,
    description: 'Offline predictive traffic control, federated learning and privacy evidence',
  },
  {
    id: 'amravati-command-center',
    label: 'Amravati Command Center',
    shortLabel: 'Amravati Hub',
    section: 'CORE',
    icon: MapPin,
    description: 'Unified Amravati district Edge AI, FL cycle, Fleet, Decisions, Privacy & KPIs',
  },
  {
    id: 'india-grid-explorer',
    label: 'India Grid Explorer',
    shortLabel: 'Explorer',
    section: 'CORE',
    icon: Globe,
    description: 'Interactive India power grid with state selection and regional intelligence',
  },
  {
    id: 'anomaly-intelligence',
    label: 'Anomaly Intelligence',
    shortLabel: 'Anomalies',
    section: 'INTELLIGENCE',
    icon: Activity,
    description: 'Consumption patterns, severity analysis, and smart-meter anomaly detection',
  },
  {
    id: 'federated-learning',
    label: 'Federated Learning',
    shortLabel: 'FL Lab',
    section: 'INTELLIGENCE',
    icon: Share2,
    description: 'Participating clients, training rounds, and aggregation status',
  },
  {
    id: 'experiments',
    label: 'Experiments & Evaluation',
    shortLabel: 'Experiments',
    section: 'INTELLIGENCE',
    icon: FlaskConical,
    description: 'Model configurations, metrics, and performance comparisons',
  },
  {
    id: 'state-analysis',
    label: 'State Deep-Dive',
    shortLabel: 'State Analysis',
    section: 'INTELLIGENCE',
    icon: MapIcon,
    description: 'Maharashtra and state-wise district analysis with anomaly scores and city insights',
  },
  {
    id: 'trust-model-health',
    label: 'Trust & Model Health',
    shortLabel: 'Trust',
    section: 'MONITORING',
    icon: ShieldCheck,
    description: 'Privacy configuration, drift detection, and model health monitoring',
  },
  {
    id: 'investigations',
    label: 'Investigations & Reports',
    shortLabel: 'Reports',
    section: 'MONITORING',
    icon: SearchCheck,
    description: 'Detailed cases and exportable findings',
  },
  {
    id: 'data-sources',
    label: 'Data Sources',
    shortLabel: 'Sources',
    section: 'SYSTEM',
    icon: Database,
    description: 'DISCOM, IIoT & civic telemetry connectors and schemas',
  },
  {
    id: 'settings',
    label: 'Settings',
    shortLabel: 'Settings',
    section: 'SYSTEM',
    icon: Sliders,
    description: 'Platform topology, node certificates & display preferences',
  },
];

// Old routes + merged phase routes redirect into #/amravati-command-center with section anchors
export const ROUTE_ALIASES: Record<string, string> = {
  'civic-intelligence': 'public-traffic',
  overview: 'india-grid-explorer',
  'grid-regions': 'india-grid-explorer',
  'meter-intelligence': 'anomaly-intelligence',
  'fl-lab': 'federated-learning',
  'drift-health': 'trust-model-health',
  reports: 'investigations',
  'edge-fleet': 'amravati-command-center?section=fleet',
  fleet: 'amravati-command-center?section=fleet',
  'live-operations': 'amravati-command-center?section=fleet',
  live: 'amravati-command-center?section=fleet',
  'live-ops': 'amravati-command-center?section=fleet',
  'industrial-health': 'amravati-command-center?section=fleet',
  industrial: 'amravati-command-center?section=fleet',
  'predictive-maintenance': 'amravati-command-center?section=fleet',
  'smart-city': 'amravati-command-center?section=kpis',
  civic: 'amravati-command-center?section=kpis',
  amravati: 'amravati-command-center?section=fleet',
  decisions: 'amravati-command-center?section=decisions',
  actions: 'amravati-command-center?section=decisions',
  'privacy-security-center': 'amravati-command-center?section=privacy',
  'security-center': 'amravati-command-center?section=privacy',
  security: 'amravati-command-center?section=privacy',
  'privacy-security': 'amravati-command-center?section=privacy',
  'impact-kpis': 'amravati-command-center?section=kpis',
  kpis: 'amravati-command-center?section=kpis',
};

// Preserve the existing application navigation contract for other verticals.
export const SHELL_ITEMS: NavItem[] = [
  ...NAV_ITEMS,
  { id: 'live-prototype', label: 'Live Prototype', shortLabel: 'Prototype', section: 'CORE',
    icon: Activity, description: 'Industrial and energy edge operations' },
];

const VALID_DIRECT_ITEMS: ReadonlySet<string> = new Set([
  ...SHELL_ITEMS.map((item) => item.id),
  'traffic-video',
  'anomaly-intelligence',
  'meter-intelligence',
  'state-analysis',
]);

export interface ParsedRouteResult {
  view: 'landing' | 'app';
  activeItem: NavItemId;
  section?: AmravatiSection;
  redirectHash?: string;
}

export function resolveHashRoute(rawHashInput: string): ParsedRouteResult {
  const cleaned = rawHashInput.replace(/^#\/?/, '').trim();
  if (!cleaned || cleaned === 'landing') {
    return { view: 'landing', activeItem: 'india-grid-explorer' };
  }

  const [pathPart, queryPart = ''] = cleaned.split('?');
  const params = new URLSearchParams(queryPart);
  const rawSection = params.get('section');
  const querySection: AmravatiSection | undefined =
    rawSection === 'fleet' || rawSection === 'decisions' || rawSection === 'privacy' || rawSection === 'kpis'
      ? rawSection
      : undefined;

  if (Object.hasOwn(ROUTE_ALIASES, pathPart)) {
    const aliasTarget = ROUTE_ALIASES[pathPart];
    const [targetItem, targetQuery = ''] = aliasTarget.split('?');
    const targetParams = new URLSearchParams(targetQuery);
    const aliasSection = targetParams.get('section') as AmravatiSection | null;
    return {
      view: 'app',
      activeItem: targetItem as NavItemId,
      section: querySection ?? aliasSection ?? undefined,
      redirectHash: `#/${aliasTarget}`,
    };
  }

  if (pathPart === 'dashboard') {
    return { view: 'app', activeItem: 'india-grid-explorer' };
  }

  if (VALID_DIRECT_ITEMS.has(pathPart)) {
    return {
      view: 'app',
      activeItem: pathPart as NavItemId,
      section: querySection,
    };
  }

  return { view: 'landing', activeItem: 'india-grid-explorer' };
}
