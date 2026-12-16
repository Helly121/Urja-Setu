import { describe, it } from 'node:test';
import assert from 'node:assert/strict';

import {
  createInitialCycleState,
  cycleReducer,
} from '../src/views/amravati/useAmravatiData.ts';
import { SCENARIOS } from '../src/views/amravati/amravatiSites.ts';
import { NAV_ITEMS, resolveHashRoute } from '../src/constants/navigation.ts';
import { canApproveOrExecuteDecision } from '../src/services/rbac.ts';
import {
  fetchFleetStatus,
  fetchKpis,
  fetchSecurityCenterData,
  loginToControlPlane,
} from '../src/services/controlPlaneApi.ts';

describe('Amravati Command Center', () => {
  it('advances the 7-step cycle state machine across all 3 scenarios and restarts cleanly', () => {
    for (const scenarioId of ['energy_tamper', 'industrial_wear', 'civic_congestion']) {
      let state = createInitialCycleState(scenarioId);
      assert.equal(state.step, 1);

      state = cycleReducer(state, { type: 'SET_PLAYING', isPlaying: true });
      assert.equal(state.isPlaying, true);

      // Step through 1 -> 7
      for (let expected = 2; expected <= 7; expected++) {
        state = cycleReducer(state, { type: 'NEXT_STEP' });
        assert.equal(state.step, expected);
        if (expected === 6) {
          state = cycleReducer(state, { type: 'APPROVE_AND_ACT' });
          assert.equal(state.approvedInCycle, true);
          assert.equal(state.actedInCycle, true);
        }
      }

      // Auto-stops at step 7 and incremented model version & epsilon
      assert.equal(state.isPlaying, false);
      assert.equal(state.modelMinorVersion, 1);
      assert.ok(state.epsilonSpent > 6.85);

      const restarted = cycleReducer(state, { type: 'RESTART' });
      assert.equal(restarted.step, 1);
      assert.equal(restarted.actedInCycle, false);
    }
  });

  it('enforces role gating on Approve and redirects merged routes into Amravati section tabs', () => {
    const adminSession = {
      accessToken: 'a',
      username: 'admin',
      role: 'platform_admin',
      allowedVerticals: ['*'],
      allowedNodes: ['*'],
      isReplayMode: true,
      selectedVertical: 'energy',
    };
    const auditorSession = {
      ...adminSession,
      username: 'auditor',
      role: 'auditor',
      allowedVerticals: [],
      allowedNodes: [],
    };
    const texSession = {
      ...adminSession,
      username: 'operator_tex',
      role: 'industry_operator',
      allowedVerticals: ['industrial'],
      allowedNodes: ['IND-AMR-TEX01'],
    };

    // Role gating on scenario Approve
    assert.equal(canApproveOrExecuteDecision(adminSession, 'energy', SCENARIOS.energy_tamper.targetSiteId), true);
    assert.equal(canApproveOrExecuteDecision(adminSession, 'industrial', SCENARIOS.industrial_wear.targetSiteId), true);
    assert.equal(canApproveOrExecuteDecision(adminSession, 'civic', SCENARIOS.civic_congestion.targetSiteId), true);

    assert.equal(canApproveOrExecuteDecision(auditorSession, 'energy', SCENARIOS.energy_tamper.targetSiteId), false);
    assert.equal(canApproveOrExecuteDecision(texSession, 'industrial', 'IND-AMR-TEX01'), true);
    assert.equal(canApproveOrExecuteDecision(texSession, 'energy', 'NR'), false);

    // Merged routes redirect cleanly into #/amravati-command-center?section=...
    assert.equal(resolveHashRoute('#/edge-fleet').redirectHash, '#/amravati-command-center?section=fleet');
    assert.equal(resolveHashRoute('#/live-operations').redirectHash, '#/amravati-command-center?section=fleet');
    assert.equal(resolveHashRoute('#/industrial-health').redirectHash, '#/amravati-command-center?section=fleet');
    assert.equal(resolveHashRoute('#/decisions').redirectHash, '#/amravati-command-center?section=decisions');
    assert.equal(resolveHashRoute('#/privacy-security-center').redirectHash, '#/amravati-command-center?section=privacy');
    assert.equal(resolveHashRoute('#/impact-kpis').redirectHash, '#/amravati-command-center?section=kpis');
    assert.equal(resolveHashRoute('#/smart-city').redirectHash, '#/amravati-command-center?section=kpis');

    // Sidebar has no badges and includes restored Anomaly Intelligence & State Deep-Dive panels
    assert.equal(NAV_ITEMS.length, 10);
    assert.equal(NAV_ITEMS.some((item) => item.id === 'anomaly-intelligence'), true);
    assert.equal(NAV_ITEMS.some((item) => item.id === 'state-analysis'), true);
    assert.equal(NAV_ITEMS.every((item) => item.badge === undefined), true);
  });

  it('falls back cleanly to simulated replay mode when the backend API is unreachable', async () => {
    const offlineFetch = async () => {
      throw new Error('ECONNREFUSED');
    };
    const session = await loginToControlPlane('admin', 'admin', 'energy', offlineFetch);
    assert.equal(session.isReplayMode, true);

    const fleet = await fetchFleetStatus(session, offlineFetch);
    assert.equal(fleet.isReplayMode, true);
    assert.ok(fleet.data.nodes.length > 0);

    const sec = await fetchSecurityCenterData(session, offlineFetch);
    assert.equal(sec.isReplayMode, true);
    assert.ok(sec.data.attackResults.regimes.no_protection);

    const kpis = await fetchKpis(session, offlineFetch);
    assert.equal(kpis.isReplayMode, true);
    assert.ok(kpis.data.raw_bytes_not_transmitted > 0);
  });
});
