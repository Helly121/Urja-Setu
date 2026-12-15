import { describe, it } from 'node:test';
import assert from 'node:assert/strict';

import { centres, findCentreForSiteId, sites } from '../../data/amravatiSites.ts';
import { AMRAVATI_ADJACENCY, AMRAVATI_EDGES, pathTo, shortestPathByKm } from './graph.ts';

describe('Amravati Centres & Road Graph (M1)', () => {
  it('loads all 13 verified centres in Amravati district and maps all 16 existing sites', () => {
    assert.equal(centres.length, 13);
    for (let i = 0; i < centres.length; i++) {
      assert.equal(centres[i].no, i);
      assert.equal(centres[i].verified, true, `centre ${centres[i].name} should be verified`);
      assert.ok(centres[i].lat >= 20.7 && centres[i].lat <= 21.6);
      assert.ok(centres[i].lng >= 77.2 && centres[i].lng <= 78.1);
    }

    for (const s of sites) {
      const host = findCentreForSiteId(s.displayId);
      assert.ok(host, `site ${s.displayId} should map to a centre`);
    }
  });

  it('builds a single connected graph with positive road distances and computes Dijkstra shortest paths', () => {
    assert.ok(AMRAVATI_EDGES.length >= 13);
    for (const e of AMRAVATI_EDGES) {
      assert.notEqual(e.a, e.b);
      assert.ok(e.km > 0);
    }

    assert.deepEqual(pathTo(0, 0), [0]);
    assert.deepEqual(pathTo(0, 999), []);

    for (const c of centres) {
      const res = shortestPathByKm(0, c.no);
      assert.ok(res.path.length >= 1, `hub 0 should reach centre ${c.no} (${c.name})`);
      assert.equal(res.path[0], 0);
      assert.equal(res.path[res.path.length - 1], c.no);
      assert.ok(Number.isFinite(res.totalKm));

      // Verify every hop matches adjacency weights
      let hopSum = 0;
      for (const hop of res.hops) {
        const edge = AMRAVATI_ADJACENCY.get(hop.from)?.find((n) => n.to === hop.to);
        assert.ok(edge, `missing edge ${hop.from} -> ${hop.to}`);
        assert.equal(edge.km, hop.km);
        hopSum += hop.km;
      }
      assert.equal(Number(hopSum.toFixed(1)), res.totalKm);
    }

    // Scenario corridors are multi-hop paths along road links
    assert.ok(pathTo(0, 6).length >= 3, 'Energy corridor (0 -> Badnera 6) should be multi-hop');
    assert.ok(pathTo(0, 7).length >= 3, 'Industrial corridor (0 -> MIDC 7) should be multi-hop');
    assert.ok(pathTo(0, 2).length >= 3, 'Civic corridor (0 -> Irwin Chowk 2) should be multi-hop');
  });
});
