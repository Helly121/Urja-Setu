import { describe, it } from 'node:test';
import assert from 'node:assert/strict';

import {
  isNavAllowedForRole,
  canApproveOrExecuteDecision,
  canControlFlForVertical,
  filterItemsBySession,
  getDefaultRouteForRoleAndVertical,
  ALL_ROLE_ACCOUNTS,
  DEMO_ACCOUNTS,
} from '../src/services/rbac.ts';
import {
  loginToControlPlane,
  fetchFleetStatus,
  fetchDecisions,
  fetchKpis,
  fetchSecurityCenterData,
  approveDecisionApi,
  executeDecisionApi,
} from '../src/services/controlPlaneApi.ts';
import { REPLAY_DECISIONS } from '../src/data/replaySnapshot.ts';

describe('Phase 7 Frontend RBAC Role Gating', () => {
  it('enforces distinct page & vertical visibility per role', () => {
    // industry_operator
    assert.equal(isNavAllowedForRole('industrial-health', 'industry_operator'), true);
    assert.equal(isNavAllowedForRole('decisions', 'industry_operator'), true);
    assert.equal(isNavAllowedForRole('smart-city', 'industry_operator'), false);
    assert.equal(isNavAllowedForRole('india-grid-explorer', 'industry_operator'), false);
    assert.equal(isNavAllowedForRole('privacy-security-center', 'industry_operator'), false);

    // utility_admin
    assert.equal(isNavAllowedForRole('india-grid-explorer', 'utility_admin'), true);
    assert.equal(isNavAllowedForRole('investigations', 'utility_admin'), true);
    assert.equal(isNavAllowedForRole('industrial-health', 'utility_admin'), false);
    assert.equal(isNavAllowedForRole('smart-city', 'utility_admin'), false);
    assert.equal(canControlFlForVertical('utility_admin', 'energy'), true);
    assert.equal(canControlFlForVertical('utility_admin', 'civic'), false);

    // civic_authority
    assert.equal(isNavAllowedForRole('smart-city', 'civic_authority'), true);
    assert.equal(isNavAllowedForRole('decisions', 'civic_authority'), true);
    assert.equal(isNavAllowedForRole('industrial-health', 'civic_authority'), false);
    assert.equal(isNavAllowedForRole('india-grid-explorer', 'civic_authority'), false);
    assert.equal(canControlFlForVertical('civic_authority', 'civic'), false);

    // auditor (read-only security/privacy/benchmarks)
    assert.equal(isNavAllowedForRole('privacy-security-center', 'auditor'), true);
    assert.equal(isNavAllowedForRole('experiments', 'auditor'), true);
    assert.equal(isNavAllowedForRole('edge-fleet', 'auditor'), false);
    assert.equal(isNavAllowedForRole('live-operations', 'auditor'), false);
    assert.equal(isNavAllowedForRole('decisions', 'auditor'), false);
    assert.equal(isNavAllowedForRole('industrial-health', 'auditor'), false);
    assert.equal(isNavAllowedForRole('smart-city', 'auditor'), false);

    assert.equal(getDefaultRouteForRoleAndVertical('auditor', 'all'), 'amravati-command-center');
    assert.equal(getDefaultRouteForRoleAndVertical('industry_operator', 'industrial'), 'amravati-command-center');
  });

  it('scopes tenant items and decision approval authority by node and role', () => {
    const texSession = {
      accessToken: 'tok',
      username: 'operator_tex',
      role: 'industry_operator',
      allowedVerticals: ['industrial'],
      allowedNodes: ['IND-AMR-TEX01'],
      isReplayMode: false,
      selectedVertical: 'industrial',
    };
    const filtered = filterItemsBySession(REPLAY_DECISIONS, texSession);
    assert.equal(filtered.every((d) => d.node_id === 'IND-AMR-TEX01'), true);
    assert.equal(canApproveOrExecuteDecision(texSession, 'industrial', 'IND-AMR-TEX01'), true);
    assert.equal(canApproveOrExecuteDecision(texSession, 'industrial', 'IND-AMR-COLD02'), false);
    assert.equal(canApproveOrExecuteDecision(texSession, 'energy', 'NR'), false);

    const auditorSession = {
      ...texSession,
      username: 'auditor',
      role: 'auditor',
      allowedVerticals: [],
      allowedNodes: [],
    };
    assert.equal(canApproveOrExecuteDecision(auditorSession, 'industrial', 'IND-AMR-TEX01'), false);
    assert.equal(filterItemsBySession(REPLAY_DECISIONS, auditorSession).length, 0);
  });
});

describe('Phase 7 Replay-Mode Fallback & Decision Approval Flow', () => {
  it('falls back cleanly to simulated replay mode when Phase 6 API is unreachable', async () => {
    const offlineFetch = async () => {
      throw new Error('connect ECONNREFUSED 127.0.0.1:8000');
    };

    assert.equal(DEMO_ACCOUNTS.length, 1);
    assert.equal(DEMO_ACCOUNTS[0].username, 'admin');
    assert.equal(DEMO_ACCOUNTS[0].password, 'admin');
    const texPreset = ALL_ROLE_ACCOUNTS.find((a) => a.username === 'operator_tex');
    const session = await loginToControlPlane(
      texPreset.username,
      texPreset.password,
      'industrial',
      offlineFetch,
    );
    assert.equal(session.isReplayMode, true);
    assert.equal(session.role, 'industry_operator');

    const fleet = await fetchFleetStatus(session, offlineFetch);
    assert.equal(fleet.isReplayMode, true);
    assert.ok(fleet.data.nodes.length >= 1);

    const decs = await fetchDecisions(session, offlineFetch);
    assert.equal(decs.isReplayMode, true);
    assert.ok(decs.data.decisions.length >= 1);

    const kpis = await fetchKpis(session, offlineFetch);
    assert.equal(kpis.isReplayMode, true);
    assert.ok(kpis.data.raw_bytes_not_transmitted > 0);

    const sec = await fetchSecurityCenterData(session, offlineFetch);
    assert.equal(sec.isReplayMode, true);
    assert.ok(sec.data.attackResults.regimes.no_protection);
  });

  it('rethrows explicit 401 authentication errors without silently falling back', async () => {
    const unauthorizedFetch = async () => new Response('Unauthorized', { status: 401 });
    await assert.rejects(
      () => loginToControlPlane('operator_tex', 'wrong-pass', 'industrial', unauthorizedFetch),
      /Authentication failed \(401\)/,
    );
  });

  it('does not treat backend HTTP errors as offline replay mode', async () => {
    const unavailableFetch = async () => new Response('Backend unavailable', { status: 503 });
    await assert.rejects(
      () => loginToControlPlane('admin', 'admin', 'energy', unavailableFetch),
      /Authentication failed \(503\)/,
    );
  });

  it('executes decision approval and actuator dispatch against live API and offline replay', async () => {
    const liveSession = {
      accessToken: 'jwt-valid',
      username: 'operator_tex',
      role: 'industry_operator',
      allowedVerticals: ['industrial'],
      allowedNodes: ['IND-AMR-TEX01'],
      isReplayMode: false,
      selectedVertical: 'industrial',
    };

    const calls = [];
    const mockLiveFetch = async (url, init) => {
      calls.push({ url: String(url), method: init?.method });
      const base = REPLAY_DECISIONS[0];
      const status = String(url).endsWith('/execute') ? 'executed' : 'approved';
      return new Response(JSON.stringify({ ...base, status, reviewed_by: 'operator_tex' }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    };

    const approved = await approveDecisionApi(
      liveSession,
      REPLAY_DECISIONS[0].decision_id,
      false,
      mockLiveFetch,
    );
    assert.equal(approved.isReplayMode, false);
    assert.equal(approved.data.status, 'approved');

    const executed = await executeDecisionApi(
      liveSession,
      REPLAY_DECISIONS[0].decision_id,
      mockLiveFetch,
    );
    assert.equal(executed.isReplayMode, false);
    assert.equal(executed.data.status, 'executed');
    assert.equal(calls.length, 2);

    // Offline fallback approval
    const replayApproved = await approveDecisionApi(
      { ...liveSession, isReplayMode: true },
      REPLAY_DECISIONS[0].decision_id,
      true,
    );
    assert.equal(replayApproved.isReplayMode, true);
    assert.equal(replayApproved.data.status, 'executed');
  });
});
