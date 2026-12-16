import { describe, it } from 'node:test';
import assert from 'node:assert/strict';

import { caseStore } from '../src/services/caseStore.ts';

describe('CaseStore Amravati & India Reports', () => {
  it('seeds separate Amravati and India investigation reports without overlap', () => {
    const all = caseStore.getCases();
    const amravati = all.filter((c) => c.scope === 'amravati');
    const india = all.filter((c) => (c.scope ?? 'india') === 'india');

    assert.equal(amravati.length, 14);
    assert.equal(india.length, 25);

    const amrVerticals = new Set(amravati.map((c) => c.vertical));
    assert.ok(amrVerticals.has('energy'));
    assert.ok(amrVerticals.has('industrial'));
    assert.ok(amrVerticals.has('civic'));

    const amrJson = JSON.parse(caseStore.exportToJson(amravati));
    assert.equal(amrJson.totalCases, 14);
    assert.ok(amrJson.cases.every((c) => c.scope === 'amravati'));

    const indiaCsv = caseStore.exportToCsv(india);
    assert.ok(indiaCsv.includes('Scope'));
    assert.ok(!indiaCsv.includes('CASE-AMR-'));
  });
});
