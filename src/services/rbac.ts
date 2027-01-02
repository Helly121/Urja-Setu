import type { NavItemId } from '../types';
import type { AuthSession, UserRole, Vertical } from '../types/platform';

export interface DemoAccountPreset {
  username: string;
  password: string;
  role: UserRole;
  label: string;
  scopeSummary: string;
  defaultVertical: Vertical | 'all';
  allowedVerticals: string[];
  allowedNodes: string[];
}

export const DEMO_ACCOUNTS: DemoAccountPreset[] = [
  {
    username: 'admin',
    password: 'admin',
    role: 'platform_admin',
    label: 'Platform Admin',
    scopeSummary: 'Full access: Energy, Industrial MIDC, Smart City, FL & Security',
    defaultVertical: 'energy',
    allowedVerticals: ['*'],
    allowedNodes: ['*'],
  },
];

export const ALL_ROLE_ACCOUNTS: DemoAccountPreset[] = [
  ...DEMO_ACCOUNTS,
  {
    username: 'utility_admin',
    password: 'admin',
    role: 'utility_admin',
    label: 'Utility & Operations Admin',
    scopeSummary: 'Energy grid, theft investigations, decisions & Energy FL control',
    defaultVertical: 'energy',
    allowedVerticals: ['energy'],
    allowedNodes: ['*'],
  },
  {
    username: 'operator_tex',
    password: 'urjasetu-tex-op',
    role: 'industry_operator',
    label: 'Industry Operator (MIDC Textile)',
    scopeSummary: 'Own factory IND-AMR-TEX01 machines, RUL & work orders',
    defaultVertical: 'industrial',
    allowedVerticals: ['industrial'],
    allowedNodes: ['IND-AMR-TEX01'],
  },
  {
    username: 'civic_officer',
    password: 'urjasetu-civic-auth',
    role: 'civic_authority',
    label: 'Civic Authority (Amravati)',
    scopeSummary: 'Amravati junctions, Webster signal plans, streetlights & water',
    defaultVertical: 'civic',
    allowedVerticals: ['civic'],
    allowedNodes: ['*'],
  },
  {
    username: 'auditor',
    password: 'urjasetu-auditor',
    role: 'auditor',
    label: 'Security & Privacy Auditor',
    scopeSummary: 'Read-only privacy ledger, hash-chained audit & attack proofs',
    defaultVertical: 'all',
    allowedVerticals: [],
    allowedNodes: [],
  },
];

export const ROLE_BADGE_LABELS: Record<UserRole, string> = {
  platform_admin: 'PLATFORM ADMIN',
  utility_admin: 'UTILITY ADMIN',
  industry_operator: 'INDUSTRY OPERATOR',
  civic_authority: 'CIVIC AUTHORITY',
  auditor: 'PRIVACY AUDITOR (RO)',
};

const ROLE_ALLOWED_NAV: Record<UserRole, ReadonlySet<NavItemId>> = {
  platform_admin: new Set<NavItemId>([
    'live-prototype',
    'public-traffic',
    'traffic-video',

    'amravati-command-center',
    'edge-fleet',
    'live-operations',
    'india-grid-explorer',
    'industrial-health',
    'smart-city',
    'decisions',
    'anomaly-intelligence',
    'federated-learning',
    'experiments',
    'state-analysis',
    'privacy-security-center',
    'trust-model-health',
    'investigations',
    'impact-kpis',
    'data-sources',
    'settings',
  ]),
  utility_admin: new Set<NavItemId>([
    'live-prototype',
    'amravati-command-center',
    'edge-fleet',
    'live-operations',
    'india-grid-explorer',
    'decisions',
    'anomaly-intelligence',
    'federated-learning',
    'experiments',
    'state-analysis',
    'trust-model-health',
    'investigations',
    'impact-kpis',
    'data-sources',
    'settings',
  ]),
  industry_operator: new Set<NavItemId>([
    'live-prototype',
    'amravati-command-center',
    'edge-fleet',
    'live-operations',
    'industrial-health',
    'decisions',
    'experiments',
    'impact-kpis',
    'settings',
  ]),
  civic_authority: new Set<NavItemId>([
    'public-traffic',
    'traffic-video',

    'amravati-command-center',
    'edge-fleet',
    'live-operations',
    'smart-city',
    'decisions',
    'experiments',
    'impact-kpis',
    'settings',
  ]),
  auditor: new Set<NavItemId>([
    'public-traffic',
    'live-prototype',
    'amravati-command-center',
    'privacy-security-center',
    'trust-model-health',
    'experiments',
    'settings',
  ]),
};

export function isNavAllowedForRole(navId: NavItemId, role: UserRole): boolean {
  const allowed = ROLE_ALLOWED_NAV[role];
  return allowed ? allowed.has(navId) : false;
}

export function getDefaultRouteForRoleAndVertical(
  role: UserRole,
  vertical: Vertical | 'all',
): NavItemId {
  if (role === 'auditor') return vertical === 'civic' ? 'public-traffic' : 'amravati-command-center';
  if (role === 'industry_operator') return 'amravati-command-center';
  if (role === 'civic_authority') return 'public-traffic';
  if (role === 'utility_admin') return 'india-grid-explorer';
  if (vertical === 'civic') return 'public-traffic';
  if (vertical === 'industrial') return 'amravati-command-center';
  return 'india-grid-explorer';
}

export function canApproveOrExecuteDecision(session: AuthSession, vertical: Vertical, nodeId: string): boolean {
  if (session.role === 'auditor') return false;
  if (session.role === 'platform_admin') return true;
  const vOk = session.allowedVerticals.includes('*') || session.allowedVerticals.includes(vertical);
  const nOk = session.allowedNodes.includes('*') || session.allowedNodes.includes(nodeId);
  return vOk && nOk;
}

export function canControlFlForVertical(role: UserRole, vertical: Vertical): boolean {
  if (role === 'platform_admin') return true;
  return role === 'utility_admin' && vertical === 'energy';
}

export function filterItemsBySession<T extends { vertical?: string; node_id?: string }>(
  items: T[],
  session: AuthSession,
): T[] {
  if (session.role === 'auditor') return [];
  if (session.role === 'platform_admin') return items;
  return items.filter((item) => {
    const vOk =
      session.allowedVerticals.includes('*') ||
      (item.vertical ? session.allowedVerticals.includes(item.vertical) : true);
    const nOk =
      session.allowedNodes.includes('*') ||
      (item.node_id ? session.allowedNodes.includes(item.node_id) : true);
    return vOk && nOk;
  });
}
