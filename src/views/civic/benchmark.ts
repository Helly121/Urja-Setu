import { CivicEdge, JUNCTIONS, SCENARIOS, validSummary } from './engine';
import type { Scenario, Summary, Weights } from './engine';
export type ScenarioResult = { scenario: Scenario; forecast: Summary; persistence: Summary };
export type BenchmarkRow = { scenario:Scenario; arrivals:number; fixed:number; persistence:number; fedavg:number; reduction:number; served:number; fixedServed:number };
export function benchmarkNode(index:number, weights:Weights):ScenarioResult[] {
  return (Object.keys(SCENARIOS) as Scenario[]).map(scenario=>{
    const fedavg=new CivicEdge(index,scenario), previous=new CivicEdge(index,scenario);
    fedavg.setModel(weights);
    return {scenario,forecast:fedavg.advance(900),persistence:previous.advance(900)};
  });
}
export function validBenchmark(value:unknown,index:number):value is ScenarioResult[] {
  if(!Array.isArray(value)||value.length!==Object.keys(SCENARIOS).length)return false;
  return new Set(value.map(r=>r?.scenario)).size===value.length&&value.every(r=>
    r&&Object.keys(r).sort().join(',')==='forecast,persistence,scenario'&&Object.hasOwn(SCENARIOS,r.scenario)&&
    validSummary(r.forecast)&&validSummary(r.persistence)&&[r.forecast,r.persistence].every(s=>s.id===JUNCTIONS[index].id&&s.tick===900)&&
    r.forecast.arrivals===r.persistence.arrivals&&r.forecast.fixedQueue===r.persistence.fixedQueue&&r.forecast.fixedDelay===r.persistence.fixedDelay);
}
export function combineBenchmark(nodes:ScenarioResult[][]):BenchmarkRow[] {
  if(nodes.length!==JUNCTIONS.length||!nodes.every((v,i)=>validBenchmark(v,i)))throw Error('Invalid benchmark summaries');
  return (Object.keys(SCENARIOS) as Scenario[]).map(scenario=>{
    const rows=nodes.map(n=>n.find(r=>r.scenario===scenario)!);
    const arrivals=rows.reduce((s,r)=>s+r.forecast.arrivals,0);
    const fixed=rows.reduce((s,r)=>s+r.forecast.fixedDelay*r.forecast.arrivals,0)/arrivals;
    const persistence=rows.reduce((s,r)=>s+r.persistence.adaptiveDelay*r.persistence.arrivals,0)/arrivals;
    const fedavg=rows.reduce((s,r)=>s+r.forecast.adaptiveDelay*r.forecast.arrivals,0)/arrivals;
    return {scenario,arrivals,fixed,persistence,fedavg,reduction:100*(fixed-fedavg)/fixed,
      served:rows.reduce((s,r)=>s+r.forecast.adaptiveServed,0),fixedServed:rows.reduce((s,r)=>s+r.forecast.fixedServed,0)};
  });
}
