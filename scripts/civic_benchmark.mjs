// Deterministic synthetic benchmark using the same engine as the Civic Intelligence UI.
import { JUNCTIONS, SCENARIOS, CivicEdge, dataset, fitLocal, aggregate, evaluate, PERSISTENCE } from '../src/views/civic/engine.ts';
let weights = [...PERSISTENCE];
for (let i = 0; i < 6; i++) weights = aggregate(JUNCTIONS.map((_, j) => fitLocal(dataset(j), weights)));
const evaluations = JUNCTIONS.map((_, j) => evaluate(dataset(j, true), weights));
const count = evaluations.reduce((sum, r) => sum + r.samples, 0);
const mae = evaluations.reduce((sum, r) => sum + r.modelError, 0) / count;
const baseline = evaluations.reduce((sum, r) => sum + r.persistenceError, 0) / count;
console.log({ heldOut: count, modelMAE: mae, persistenceMAE: baseline, deployed: mae <= baseline });
const results = Object.keys(SCENARIOS).map(scenario => {
  const summaries = JUNCTIONS.map((_, i) => {
    const edge = new CivicEdge(i, scenario);
    if (mae <= baseline) edge.setModel(weights);
    return edge.advance(900);
  });
  const arrivals = summaries.reduce((sum, r) => sum + r.arrivals, 0);
  const fixed = summaries.reduce((sum, r) => sum + r.fixedDelay * r.arrivals, 0) / arrivals;
  const adaptive = summaries.reduce((sum, r) => sum + r.adaptiveDelay * r.arrivals, 0) / arrivals;
  return { scenario, arrivals, fixedSeconds: fixed.toFixed(2), adaptiveSeconds: adaptive.toFixed(2), reductionPct: (100 * (fixed - adaptive) / fixed).toFixed(2) };
});
console.table(results);
