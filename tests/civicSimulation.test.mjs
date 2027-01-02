import { test } from 'node:test';
import assert from 'node:assert/strict';
import { CivicEdge, JUNCTIONS, SCENARIOS, CYCLE, AVAILABLE, MIN_GREEN, PERSISTENCE, dataset, fitLocal, aggregate, evaluate, validSummary, validUpdate, signalAt } from '../src/views/civic/engine.ts';
import { resolveHashRoute } from '../src/constants/navigation.ts';
import { isNavAllowedForRole, getDefaultRouteForRoleAndVertical } from '../src/services/rbac.ts';

test('civic and physical prototype routes are reachable by intended roles', () => {
  assert.equal(resolveHashRoute('#/civic-intelligence').activeItem, 'public-traffic');
  assert.equal(resolveHashRoute('#/traffic-video').activeItem, 'traffic-video');
  assert.equal(isNavAllowedForRole('public-traffic', 'civic_authority'), true);
  assert.equal(isNavAllowedForRole('public-traffic', 'industry_operator'), false);
  assert.equal(isNavAllowedForRole('traffic-video', 'auditor'), false);
  assert.equal(isNavAllowedForRole('live-prototype', 'platform_admin'), true);
  for(const role of ['platform_admin','civic_authority','auditor'])assert.equal(getDefaultRouteForRoleAndVertical(role,'civic'),'public-traffic');
});
test('paired policies conserve identical arrivals and respect all-red and minimum-green in every scenario', () => {
  for (const scenario of Object.keys(SCENARIOS)) {
    for (let j=0;j<JUNCTIONS.length;j++) {
      const edge=new CivicEdge(j,scenario);
      for(let t=0;t<900;t++) {
        const s=edge.advance(1);
        assert.ok(validSummary(s));
        assert.equal(s.fixedServed+s.fixedQueue,s.arrivals);
        assert.equal(s.adaptiveServed+s.adaptiveQueue,s.arrivals);
        assert.ok(s.nsGreen >= MIN_GREEN && s.ewGreen >= MIN_GREEN);
        assert.equal(s.nsGreen+s.ewGreen,AVAILABLE);
      }
    }
  }
});
test('phase plans give six seconds all-red and mutually exclusive green phases', () => {
  for(let ns=MIN_GREEN;ns<=AVAILABLE-MIN_GREEN;ns++) {
    const phases=Array.from({length:CYCLE},(_,t)=>signalAt(t,ns));
    assert.equal(phases.filter(p=>p==='ALL_RED').length,CYCLE-AVAILABLE);
    assert.equal(phases.filter(p=>p==='NS').length,ns);
    assert.equal(phases.filter(p=>p==='EW').length,AVAILABLE-ns);
  }
});
test('same seed is reproducible (excluding measured wall-clock inference)', () => {
  const a=new CivicEdge(0,'morning').advance(900),b=new CivicEdge(0,'morning').advance(900);
  assert.deepEqual({...a,inferenceMs:0},{...b,inferenceMs:0});
  assert.ok(a.arrivals>0);
});
test('sensor loss falls back to a bounded fixed plan at the cycle boundary', () => {
  const e=new CivicEdge(0,'dropout');
  assert.equal(e.advance(180).sensorHealthy,false);
  const s=e.advance(61);
  assert.equal(s.controller,'fixed-fallback');
  assert.equal(s.nsGreen,s.ewGreen);
  assert.equal(s.sensorHealthy,false);
});
test('summary boundary rejects raw frames, unknown fields, invalid counters and stale schema', () => {
  const s=new CivicEdge(0,'morning').advance(180);
  assert.ok(validSummary(s));
  assert.equal(validSummary({...s,raw_frames:[]}),false);
  assert.equal(validSummary({...s,source:'physical'}),false);
  assert.equal(validSummary({...s,arrivals:s.arrivals+1}),false);
  assert.equal(validSummary({...s,inferenceMs:NaN}),false);
});
test('local training and weighted federated aggregation use compatible model updates only', () => {
  let weights=[...PERSISTENCE];
  for(let round=0;round<6;round++) {
    const updates=JUNCTIONS.map((_,i)=>fitLocal(dataset(i),weights));
    assert.ok(updates.every(validUpdate));
    assert.equal(validUpdate({...updates[0],rawRows:[1]}),false);
    weights=aggregate(updates);
  }
  assert.notDeepEqual(weights,PERSISTENCE);
  const metrics=JUNCTIONS.map((_,i)=>evaluate(dataset(i,true),weights));
  assert.ok(metrics.every(m=>m.samples>0&&Number.isFinite(m.modelError)));
  const edge=new CivicEdge(0,'morning'); edge.setModel(weights);
  assert.equal(edge.advance(180).model,'fedavg');
  assert.throws(()=>aggregate([{weights:[1],samples:2}]),/valid model/);
});
