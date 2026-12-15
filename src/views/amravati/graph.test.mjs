import { describe, it } from 'node:test';
import assert from 'node:assert/strict';

import { centres, findCentreForSiteId, sites } from '../../data/amravatiSites.ts';
import { AMRAVATI_ADJACENCY, AMRAVATI_EDGES, pathTo, shortestPathByKm } from './graph.ts';
import { clusterCentresInScreenSpace, selectNonOverlappingLabels } from './mapLayout.ts';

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

  it('clusters dense nodes within pixel radius, keeps exempt nodes individual, and declutters labels under 16ms', () => {
    const screenMap = new Map(
      centres.map((c) => [
        c.no,
        // Dense city cluster 0..5 within ~15px; outer towns far apart
        c.no <= 5 ? { x: 300 + c.no * 4, y: 240 + c.no * 3 } : { x: 120 + c.no * 60, y: 120 + (c.no % 3) * 80 },
      ]),
    );

    const t0 = performance.now();
    const { singles, clusters } = clusterCentresInScreenSpace(centres, screenMap, new Set([2]), 26, true);
    const labelKeys = selectNonOverlappingLabels(
      singles.map((s) => ({
        key: `node-${s.no}`,
        priority: s.no,
        anchor: screenMap.get(s.no),
        text: `${s.no} · ${s.name}`,
        markerRadiusPx: 6,
      })),
      140,
      11,
    );
    const elapsedMs = performance.now() - t0;

    assert.ok(clusters.length >= 1, 'dense inner-city nodes should cluster');
    assert.equal(clusters[0].containsHub, true);
    assert.ok(singles.some((s) => s.no === 2), 'exempt node 2 must remain unclustered');
    assert.ok(labelKeys.size >= 1);
    assert.ok(elapsedMs < 16, `clustering + declutter took ${elapsedMs.toFixed(2)}ms (<16ms required)`);
  });
});
