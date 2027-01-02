import { ArrowRight, Cpu, Database, Radio, ShieldCheck, ChartNoAxesCombined } from 'lucide-react';
import { SCENARIOS } from './engine';
import type { Summary } from './engine';
import type { MaskedUpdate } from './secureAggregation';
import type { BenchmarkRow } from './benchmark';

const card='rounded-xl border border-[#26374b] bg-[#0a1422] p-5 min-w-0';
const display=(v:number|null|undefined,d=1)=>v==null?'—':v.toFixed(d);
const stages=[
  {label:'Virtual sensors',detail:'Two directional arrivals per second',icon:Radio},
  {label:'Edge features',detail:'60s counts · two lagged cycles',icon:Cpu},
  {label:'Local forecast',detail:'Five-parameter linear regression',icon:ChartNoAxesCombined},
  {label:'Bounded decision',detail:'Queue pressure + predicted demand',icon:Database},
  {label:'Private output',detail:'Validated summary · masked FL',icon:ShieldCheck},
];

export function CivicEvidence({focused,stale,summaryBytes,accepted,packet,keysReady,probePassed}:{
  focused?:Summary;stale:boolean;summaryBytes:number;accepted:number;
  packet?:{round:number;node:string;update:MaskedUpdate};keysReady:number;probePassed:boolean;
}){
  const direction=[{label:'North–south',observed:focused?.nsObserved,forecast:focused?.nsForecast,queue:focused?.nsQueue,green:focused?.nsGreen},
    {label:'East–west',observed:focused?.ewObserved,forecast:focused?.ewForecast,queue:focused?.ewQueue,green:focused?.ewGreen}];
  const max=Math.max(30,...direction.flatMap(d=>[d.observed??0,d.forecast??0]));
  return <section className="space-y-4">
    <div className={card}>
      <h2 className="font-semibold text-lg">Live data lineage</h2>
      <p className="text-sm text-slate-400 mt-1">Source: seeded synthetic directional sensors generated inside each junction worker. No imported CCTV, GPS or municipal dataset.</p>
      <div className="grid sm:grid-cols-2 xl:grid-cols-5 gap-3 mt-4">
        {stages.map(({label,detail,icon:Icon},i)=><div key={label} className="relative bg-[#101e2e] rounded-lg p-3 border border-slate-700">
          <Icon className="text-cyan-300 mb-2" size={22}/><h3 className="text-sm font-semibold">{label}</h3><p className="text-xs text-slate-400 mt-1">{detail}</p>
          {i<stages.length-1&&<ArrowRight className="hidden xl:block absolute -right-3 top-1/2 text-cyan-400 z-10" size={15}/>}
        </div>)}
      </div>
      <div className="grid sm:grid-cols-3 gap-3 mt-4">
        <div><p className="text-xs text-slate-400">Sensor events processed · selected node{stale?' (stale)':''}</p><p className="text-2xl font-mono text-white">{focused?.sensorSamples.toLocaleString('en-IN')??'—'}</p><p className="text-xs text-slate-500">Valid binary samples, including zero arrivals</p></div>
        <div><p className="text-xs text-slate-400">Local model samples · selected node</p><p className="text-2xl font-mono text-white">{focused?.trainingRows.toLocaleString('en-IN')??'—'} / {focused?.heldOutRows??'—'}</p><p className="text-xs text-slate-500">Training / held-out directional examples</p></div>
        <div><p className="text-xs text-slate-400">Accepted summary payloads · all nodes</p><p className="text-2xl font-mono text-white">{(summaryBytes/1024).toFixed(1)} KiB</p><p className="text-xs text-slate-500">{accepted} messages · JSON payload bytes only</p></div>
      </div>
    </div>
    <div className="grid xl:grid-cols-2 gap-4">
      <article className={card}>
        <h3 className="font-semibold">Forecast → signal decision {stale&&<span className="text-amber-300 text-xs">· stale</span>}</h3>
        <p className="text-xs text-slate-400 mt-2">Observed previous completed cycle vs prediction for current cycle, vehicles per 60 seconds. Data withheld when sensor unavailable.</p>
        <div className="flex gap-3 text-xs mt-4"><span className="text-slate-300">━ Observed</span><span className="text-cyan-300">━ Predicted</span></div>
        {direction.map(d=><div key={d.label} className="mt-4">
          <div className="flex justify-between text-sm gap-3"><b>{d.label}</b><span className="text-xs text-slate-400">Queue {d.queue??'—'} v · green {d.green??'—'}s</span></div>
          {[{v:d.observed,c:'bg-slate-400'},{v:d.forecast,c:'bg-cyan-400'}].map(({v,c},i)=><div key={i} className="flex items-center gap-2 mt-2"><div className="flex-1 h-2 rounded bg-slate-800 overflow-hidden"><div className={'h-2 rounded '+c} style={{width:(v??0)/max*100+'%'}}/></div><span className="font-mono text-xs w-10 text-right">{display(v)}</span></div>)}
        </div>)}
        <div className="border-t border-slate-700 mt-4 pt-3 text-sm flex justify-between gap-3"><span className="text-slate-400">Previous forecast MAE (two directions)</span><b>{display(focused?.forecastError)} veh/cycle</b></div>
        <details className="mt-4 text-xs text-slate-400"><summary className="cursor-pointer text-cyan-300">How the decision is calculated</summary><p className="mt-2">Inputs: intercept, last two arrival rates, cycle sine feature and direction. Prediction is clipped to a plausible synthetic range. Controller weights the predicted vehicle count plus 0.65 × queued vehicles + 1, then allocates 54 available green seconds; each direction receives at least 12 seconds. A neutral deadband avoids reacting to small differences. No simultaneous opposing greens.</p></details>
      </article>
      <article className={card}>
        <h3 className="font-semibold">Privacy wire inspector</h3><p className="text-xs text-slate-400 mt-2">Actual coordinator-visible messages, not raw sensor records or individual unmasked training parameters.</p>
        <div className="grid grid-cols-2 gap-3 mt-4"><div className="rounded-lg bg-slate-900 border border-slate-700 p-3"><p className="text-xs text-slate-400">Ephemeral public keys exchanged</p><p className="text-lg font-mono">{keysReady}/3</p></div><div className="rounded-lg bg-slate-900 border border-slate-700 p-3"><p className="text-xs text-slate-400">Forbidden-field probe</p><p className={'text-sm font-semibold '+(probePassed?'text-emerald-300':'text-slate-300')}>{probePassed?'Rejected at boundary':'Not yet tested'}</p></div></div>
        <div className="mt-4 flex items-center justify-between gap-2 text-xs text-slate-400"><span>Last masked update</span><span>{packet?`${packet.node} · round ${packet.round}`:'Run judge demo to inspect'}</span></div>
        <pre className="mt-2 bg-[#050c16] border border-slate-700 rounded-lg p-3 overflow-auto text-xs text-cyan-200 max-h-[185px]">{packet?JSON.stringify(packet.update,null,2):'{ "masked": [ ... ], "samples": ... }'}</pre>
        <p className="text-xs text-slate-400 mt-3">Each node generates a private ECDH key; round-specific HMAC masks cancel in the sum. Only the weighted aggregate is recovered. A missing participant blocks completion. This is an honest-but-curious local rehearsal, not a malicious-coordinator, dropout-recovery or DP guarantee.</p>
      </article>
    </div>
  </section>;
}

export function BenchmarkEvidence({rows}:{rows:BenchmarkRow[]}){
  const max=Math.max(1,...rows.flatMap(r=>[r.fixed,r.persistence,r.fedavg]));
  return <article className={card}>
    <div className="flex flex-wrap justify-between items-start gap-2"><div><h2 className="text-lg font-semibold">Measured traffic benchmark</h2><p className="text-xs text-slate-400 mt-1">5 scenarios × 3 nodes × 15 simulated minutes · identical arrivals per policy · trained candidate from time zero</p></div><span className="text-xs text-emerald-300 border border-emerald-800 bg-emerald-950/30 rounded px-2 py-1">EXECUTED · SYNTHETIC</span></div>
    <div className="flex flex-wrap gap-4 text-xs mt-4"><span className="text-amber-300">━ Fixed timing</span><span className="text-slate-300">━ Adaptive persistence</span><span className="text-cyan-300">━ Adaptive FedAvg</span></div>
    <div className="grid md:grid-cols-2 xl:grid-cols-5 gap-3 mt-4">
      {rows.map(r=><div key={r.scenario} className="rounded-lg border border-slate-700 p-3 bg-[#101e2e]">
        <p className="text-xs font-semibold min-h-9">{SCENARIOS[r.scenario]}</p>
        <p className={'text-2xl font-mono mt-1 '+(r.reduction>=0?'text-emerald-300':'text-amber-300')}>{r.reduction>=0?'↓':'↑'}{Math.abs(r.reduction).toFixed(1)}%</p><p className="text-xs text-slate-400 mb-3">{r.reduction>=0?'less':'more'} delay vs fixed</p>
        {[{v:r.fixed,c:'bg-amber-400'},{v:r.persistence,c:'bg-slate-400'},{v:r.fedavg,c:'bg-cyan-400'}].map(({v,c},i)=><div key={i} className="flex items-center gap-2 mt-2"><div className="flex-1 bg-slate-800 h-2 rounded"><div className={c+' h-2 rounded'} style={{width:v/max*100+'%'}}/></div><span className="text-xs font-mono w-12 text-right">{v.toFixed(1)}s</span></div>)}
        <p className="text-xs text-slate-400 mt-3">{r.arrivals} arrivals · {r.served} served vs {r.fixedServed} fixed</p>
      </div>)}
    </div>
    <p className="text-xs text-slate-400 mt-4">Delay = queued vehicle-seconds ÷ total arrivals. Persistence is a separate adaptive baseline using the last observed rate. The traffic experiment measures controller behavior; the held-out MAE measures forecast quality. These synthetic results are not measured municipal savings.</p>
  </article>;
}
