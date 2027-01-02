import { useEffect, useRef, useState } from 'react';
import { Activity, ArrowDownRight, ArrowUpRight, Cpu, GitBranch, Network, Pause, Play, RefreshCw, ShieldCheck, WifiOff } from 'lucide-react';
import type { AuthSession } from '../../types/platform';
import { aggregate, JUNCTIONS, PERSISTENCE, SCENARIOS, validSummary, validUpdate } from './engine';
import type { JunctionId, Scenario, Summary, Update, Weights } from './engine';

const panel = 'rounded-xl border border-[#26374b] bg-[#0a1422] p-5 min-w-0';
const button = 'rounded-lg border border-slate-600 px-3 py-2 text-sm font-semibold hover:bg-slate-800 disabled:opacity-40 disabled:cursor-not-allowed';
const primary = 'rounded-lg bg-cyan-300 px-4 py-2 text-sm font-bold text-slate-950 hover:bg-cyan-200 disabled:opacity-40 disabled:cursor-not-allowed';
const fmt = (n: number) => n.toLocaleString('en-IN', { maximumFractionDigits: 1 });
const clock = (seconds: number) => [Math.floor(seconds / 60), seconds % 60].map(i => String(i).padStart(2,'0')).join(':');
const ROUNDS = 6;
type Eval = { samples: number; modelError: number; persistenceError: number };
type TrainState = { round: number; weights: Weights; updates: Map<number, Update>; evaluations: Map<number, Eval> };
type Result = { mae: number; baseline: number; samples: number; updates: number; deployed: boolean };

function JunctionDiagram({ summary }: { summary: Summary }) {
  const ns = summary.phase === 'NS', ew = summary.phase === 'EW';
  return <div className="relative mx-auto max-w-[380px]">
    <svg role="img" aria-label={`Schematic intersection. North-south ${ns ? 'green' : 'red'}, east-west ${ew ? 'green' : 'red'}`} viewBox="0 0 360 300" className="w-full max-h-64">
      <defs><pattern id="civic-grid" width="16" height="16" patternUnits="userSpaceOnUse"><path d="M16 0H0V16" fill="none" stroke="#203047" strokeWidth=".6"/></pattern></defs>
      <rect width="360" height="300" fill="url(#civic-grid)" rx="10"/>
      <path d="M116 0H244V300H116Z M0 96H360V204H0Z" fill="#263549"/>
      <path d="M180 0V94 M180 206V300 M0 150H114 M246 150H360" stroke="#718198" strokeDasharray="8 7" strokeWidth="1.5"/>
      <path d="M124 84H236 M124 216H236 M104 104V196 M256 104V196" stroke="#b0bbc8" strokeWidth="3"/>
      {[0,1,2,3,4].map(i => <g key={i} opacity=".45"><path d={`M${126+i*22} 91v10 M${126+i*22} 199v10`} stroke="#b2bdcb" strokeWidth="4"/><path d={`M111 ${104+i*22}h10 M239 ${104+i*22}h10`} stroke="#b2bdcb" strokeWidth="4"/></g>)}
      {[{x:255,y:54,on:ns},{x:76,y:218,on:ns},{x:57,y:55,on:ew},{x:282,y:216,on:ew}].map(({x,y,on},i)=><g key={i}><rect x={x} y={y} width="29" height="36" rx="5" fill="#08111e" stroke="#8593a3"/><circle cx={x+14.5} cy={y+10} r="6" fill={on?'#59303a':'#fb5472'}/><circle cx={x+14.5} cy={y+26} r="6" fill={on?'#55e8a4':'#285c50'}/></g>)}
      {Array.from({length:Math.min(4,summary.nsQueue)},(_,i)=><rect key={i} x="147" y={4+i*19} width="19" height="14" rx="3" fill="#38bdf8" stroke="#b5e9ff"/>)}
      {Array.from({length:Math.min(4,summary.ewQueue)},(_,i)=><rect key={i} x={4+i*23} y="162" width="19" height="14" rx="3" fill="#f6ad55" stroke="#ffe3be"/>)}
      <text x="180" y="140" textAnchor="middle" fill="#cbd5e1" fontSize="10" fontWeight="bold">SIGNAL STATE</text>
      <text x="180" y="159" textAnchor="middle" fill={ns||ew?'#55e8a4':'#fb5472'} fontSize="12" fontWeight="bold">{ns?'N–S GREEN':ew?'E–W GREEN':'ALL RED'}</text>
      <text x="180" y="177" textAnchor="middle" fill="#94a3b8" fontSize="10">{summary.remaining}s remaining</text>
      <text x="18" y="20" fill="#cbd5e1" fontSize="11">N ↑</text>
      <text x="180" y="292" fill="#94a3b8" fontSize="10" textAnchor="middle">Schematic · not actual junction geometry</text>
    </svg>
  </div>;
}
function Trend({ rows }: { rows: Summary[] }) {
  if (rows.length < 2) return <div className="h-36 grid place-items-center text-slate-400 text-sm">Waiting for simulation samples…</div>;
  const max = Math.max(10,...rows.flatMap(r=>[r.fixedQueue,r.adaptiveQueue]));
  const first = rows[0].tick, span = Math.max(1,rows.at(-1)!.tick-first);
  const path = (key: 'fixedQueue'|'adaptiveQueue') => rows.map((r,i)=>`${i?'L':'M'}${42+(r.tick-first)/span*432},${146-r[key]/max*120}`).join(' ');
  return <svg viewBox="0 0 500 180" role="img" aria-label="Queue comparison, fixed versus adaptive, simulated vehicles over time" className="w-full h-[172px]">
    {[0,1,2,3].map(i=><g key={i}><path d={`M42 ${26+i*40}H474`} stroke="#26374b"/><text x="36" y={30+i*40} textAnchor="end" fill="#94a3b8" fontSize="10">{Math.round(max*(1-i/3))}</text></g>)}
    <path d={path('fixedQueue')} stroke="#f6ad55" strokeWidth="2.2" fill="none" strokeLinejoin="round"/>
    <path d={path('adaptiveQueue')} stroke="#45d5e4" strokeWidth="2.5" fill="none" strokeLinejoin="round"/>
    {[0,1,2,3].map(i=><text key={i} x={42+i*144} y="165" textAnchor="middle" fill="#94a3b8" fontSize="10">{clock(Math.round(first+span*i/3))}</text>)}
    <text x="260" y="178" textAnchor="middle" fontSize="9" fill="#64748b">Simulation time (mm:ss)</text>
  </svg>;
}

export function CivicIntelligence({ session }: {session: AuthSession}) {
  const [scenario,setScenario] = useState<Scenario>('morning');
  const [resetId,setResetId] = useState(0);
  const [running,setRunning] = useState(true);
  const [speed,setSpeed] = useState(5);
  const [selected,setSelected] = useState<JunctionId>(JUNCTIONS[0].id);
  const [snapshots,setSnapshots] = useState<Partial<Record<JunctionId,Summary>>>({});
  const [series,setSeries] = useState<Partial<Record<JunctionId,Summary[]>>>({});
  const [accepted,setAccepted] = useState(0);
  const [rejected,setRejected] = useState(0);
  const [disconnected,setDisconnected] = useState<JunctionId[]>([]);
  const [training,setTraining] = useState(false);
  const [round,setRound] = useState(0);
  const [result,setResult] = useState<Result>();
  const [error,setError] = useState('');
  const [evidence,setEvidence] = useState('');
  const [events,setEvents] = useState<string[]>([]);
  const workers = useRef<Worker[]>([]);
  const latest = useRef<Partial<Record<JunctionId,Summary>>>({});
  const trainState = useRef<TrainState | null>(null);
  const weights = useRef<Weights | undefined>(undefined);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const disconnectAt = useRef<Partial<Record<JunctionId,number>>>({});
  const pausedLinks = useRef<Set<JunctionId>>(new Set());
  const canOperate = session.role === 'platform_admin' || session.role === 'civic_authority';
  function addEvent(event:string){ setEvents(v=>[event,...v].slice(0,18)); }
  useEffect(()=>{
    latest.current={}; disconnectAt.current={}; pausedLinks.current.clear(); trainState.current=null;
    clearTimeout(timer.current);
    setSnapshots({});setSeries({});setDisconnected([]);setAccepted(0);setRejected(0);setTraining(false);setRound(0);setResult(undefined);setEvidence('');setError('');setEvents([]);
    weights.current=undefined;
    const current = JUNCTIONS.map((j,index)=>{
      const w=new Worker(new URL('./civic.worker.ts',import.meta.url),{type:'module'});
      w.onmessage=({data})=>{
        if(data?.type==='disconnected'){
          if (Number.isSafeInteger(data.tick) && data.tick >= 0) disconnectAt.current[j.id]=data.tick;
        } else if(data?.type==='summary'||data?.type==='reconnected'){
          if(pausedLinks.current.has(j.id)&&data.type!=='reconnected')return;
          if(!validSummary(data.summary) || data.summary.id!==j.id){setRejected(n=>n+1);return;}
          const s:Summary=data.summary, prev=latest.current[j.id];
          if(prev&&s.tick<prev.tick){setRejected(n=>n+1);return;}
          const disconnectedTick=disconnectAt.current[j.id];
          if(data.type==='reconnected'&&disconnectedTick!==undefined){pausedLinks.current.delete(j.id);setDisconnected(v=>v.filter(x=>x!==j.id));setEvidence(`${j.name}: edge advanced ${s.tick-disconnectedTick} simulated seconds while its uplink was paused. Latest summary restored.`);delete disconnectAt.current[j.id];}
          if(prev&&prev.controller!==s.controller) addEvent(`${clock(s.tick)} · ${j.name}: ${s.reason}`);
          if(s.alert&&!prev?.alert) addEvent(`${clock(s.tick)} · ${j.name}: demand forecast deviation detected`);
          if(!s.sensorHealthy&&prev?.sensorHealthy) addEvent(`${clock(s.tick)} · ${j.name}: simulated sensor unavailable`);
          latest.current[j.id]=s;
          setSnapshots(v=>({...v,[j.id]:s}));
          setSeries(v=>({...v,[j.id]:[...(v[j.id]||[]).filter(r=>r.tick!==s.tick).slice(-89),s]}));
          setAccepted(n=>n+1);
        } else if(data?.type==='update'){
          const state=trainState.current;
          if(!state || data.round!==state.round || !validUpdate(data.update) || state.updates.has(index)) return;
          state.updates.set(index,data.update);
          if(state.updates.size===JUNCTIONS.length){
            state.weights=aggregate([...state.updates.values()]);
            setRound(state.round);
            if(state.round<ROUNDS){
              state.round++; state.updates.clear();
              workers.current.forEach(worker=>worker.postMessage({type:'fit',round:state.round,weights:state.weights}));
            }else workers.current.forEach(worker=>worker.postMessage({type:'evaluate',weights:state.weights}));
          }
        }else if(data?.type==='evaluation'){
          const state=trainState.current;
          if(!state||state.round!==ROUNDS||state.evaluations.has(index))return;
          const v:Eval=data;
          if(![v.samples,v.modelError,v.persistenceError].every(n=>typeof n==='number'&&Number.isFinite(n)&&n>=0)||v.samples<1)return;
          state.evaluations.set(index,{samples:v.samples,modelError:v.modelError,persistenceError:v.persistenceError});
          if(state.evaluations.size===JUNCTIONS.length){
            const all=[...state.evaluations.values()],samples=all.reduce((s,r)=>s+r.samples,0);
            const mae=all.reduce((s,r)=>s+r.modelError,0)/samples,baseline=all.reduce((s,r)=>s+r.persistenceError,0)/samples;
            const deployed=mae<=baseline;
            setResult({mae,baseline,samples,updates:ROUNDS*JUNCTIONS.length,deployed});
            if(deployed){weights.current=state.weights;workers.current.forEach(worker=>worker.postMessage({type:'deploy',weights:state.weights}));}
            trainState.current=null;clearTimeout(timer.current);setTraining(false);
            addEvent(deployed?'Federated model passed synthetic MAE gate and deployed to simulated edge nodes.':'Federated candidate did not beat persistence; previous model retained.');
          }
        }
      };
      w.onerror=()=>{if(trainState.current){trainState.current=null;clearTimeout(timer.current);setTraining(false);}setError(`${j.name} worker stopped. Reset the simulation to recover.`);};
      return w;
    });
    workers.current=current;
    current.forEach((w,index)=>w.postMessage({type:'init',index,scenario}));
    return ()=>{current.forEach(w=>w.terminate());workers.current=[];clearTimeout(timer.current);trainState.current=null;};
  },[scenario,resetId]);
  useEffect(()=>{
    if(!running)return;
    const id=setInterval(()=>workers.current.forEach(w=>w.postMessage({type:'advance',seconds:speed})),250);
    return ()=>clearInterval(id);
  },[running,speed]);
  function train(){
    if(!canOperate||training||disconnected.length||Object.keys(snapshots).length!==3)return;
    const initial=[...(weights.current||PERSISTENCE)];
    trainState.current={round:1,weights:initial,updates:new Map(),evaluations:new Map()};
    setTraining(true);setRound(0);setResult(undefined);setError('');
    timer.current=setTimeout(()=>{trainState.current=null;setTraining(false);setError('Federated rehearsal timed out; previous model remains active.');},15000);
    workers.current.forEach(w=>w.postMessage({type:'fit',round:1,weights:initial}));
  }
  function toggleConnection(id:JunctionId){
    if(!canOperate||training)return;
    const index=JUNCTIONS.findIndex(j=>j.id===id);
    if(disconnected.includes(id)){
      workers.current[index]?.postMessage({type:'connect'});
      if(weights.current)workers.current[index]?.postMessage({type:'deploy',weights:weights.current});
    }else{
      pausedLinks.current.add(id);disconnectAt.current[id]=latest.current[id]?.tick??0;
      workers.current[index]?.postMessage({type:'disconnect'});setDisconnected(v=>[...v,id]);addEvent(`${JUNCTIONS[index].name}: simulated uplink paused`);
    }
  }
  const focused=snapshots[selected];
  const stale=disconnected.includes(selected);
  const delayImprovement=focused&&focused.fixedDelay>0?(focused.fixedDelay-focused.adaptiveDelay)/focused.fixedDelay*100:0;
  return <section className="flex-1 overflow-y-auto bg-[#07101c] text-slate-100 p-4 xl:p-7">
    <div className="max-w-[1480px] mx-auto space-y-5">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div><p className="text-xs tracking-widest uppercase text-cyan-300">PS-06 · Civic edge intelligence</p><h1 className="text-3xl font-semibold mt-1">Amravati traffic operations</h1><p className="text-sm text-slate-400 mt-2">Three logical junction edges · live synthetic demand · predictive control</p></div>
        <div className="flex flex-col items-end gap-2"><span className="rounded-full border border-amber-700/70 bg-amber-950/40 px-3 py-1 text-xs font-bold text-amber-200">SIMULATION ONLY · no municipal control</span><span className="text-xs text-slate-400">Browser-local · no map tiles or camera feed</span></div>
      </header>
      {error&&<p role="alert" className="rounded-lg border border-red-700 bg-red-950/60 p-3 text-red-200">{error}</p>}
      <div className={panel+' flex flex-wrap items-end gap-3'}>
        <label className="flex-1 min-w-56 text-xs text-slate-400">Demand scenario<select value={scenario} disabled={!canOperate||training} onChange={e=>{setScenario(e.target.value as Scenario);}} className="mt-1 w-full rounded-lg border border-slate-600 bg-slate-950 px-3 py-2 text-sm text-white">{Object.entries(SCENARIOS).map(([id,label])=><option value={id} key={id}>{label}</option>)}</select></label>
        <label className="text-xs text-slate-400">Playback<select value={speed} disabled={!canOperate} onChange={e=>setSpeed(Number(e.target.value))} className="mt-1 block rounded-lg border border-slate-600 bg-slate-950 px-3 py-2 text-sm text-white"><option value={1}>4×</option><option value={5}>20×</option><option value={15}>60×</option></select></label>
        <button className={button} disabled={!canOperate} onClick={()=>setRunning(v=>!v)}>{running?<Pause size={16} className="inline mr-2"/>:<Play size={16} className="inline mr-2"/>}{running?'Pause':'Resume'}</button>
        <button className={button} disabled={!canOperate||training} onClick={()=>{setRunning(false);workers.current.forEach(w=>w.postMessage({type:'advance',seconds:900}));}}>Run +15 min</button>
        <button className={button} disabled={!canOperate} onClick={()=>setResetId(n=>n+1)}><RefreshCw size={16} className="inline mr-2"/>Reset</button>
      </div>
      <div className="grid md:grid-cols-3 gap-3">
        {JUNCTIONS.map(j=>{const s=snapshots[j.id],off=disconnected.includes(j.id);return <article key={j.id} className={panel+(selected===j.id?' border-cyan-400 ring-1 ring-cyan-500/30':'')}>
          <button className="text-left w-full" onClick={()=>setSelected(j.id)}><div className="flex justify-between gap-2 items-center"><span className="font-semibold">{j.name}</span><span className={off?'text-xs text-amber-300':'text-xs text-emerald-300'}>{off?'STALE':s?'STREAMING':'CONNECTING'}</span></div>
          <div className="flex gap-3 mt-3"><Cpu className="text-cyan-300 shrink-0" size={24}/><div className="text-xs text-slate-400">Adaptive queue <strong className="block text-xl text-white">{s?fmt(s.adaptiveQueue):'—'} <small className="text-xs font-normal">vehicles</small></strong></div><div className="ml-auto text-right text-xs text-slate-400">Last sync<strong className="block text-sm text-slate-100">{s?clock(s.tick):'—'}</strong></div></div></button>
          <button className={button+' mt-3 w-full text-xs'} disabled={!canOperate||training||!s} onClick={()=>toggleConnection(j.id)}>{off?'Restore simulated uplink':'Pause simulated uplink'} <WifiOff size={14} className="inline ml-1"/></button>
        </article>;})}
      </div>
      {focused&&<>
        <div className="flex flex-wrap items-center gap-2"><h2 className="text-xl font-bold">{JUNCTIONS.find(j=>j.id===selected)?.name}</h2><span className="text-xs rounded bg-slate-800 px-2 py-1">{clock(focused.tick)} elapsed</span>{stale&&<span className="text-amber-300 text-xs font-semibold">Last received snapshot · stale</span>}</div>
        <div className="grid grid-cols-2 xl:grid-cols-4 gap-3">
          {[['Fixed delay',fmt(focused.fixedDelay)+' s','Cumulative queue delay / arrivals'],['Adaptive delay',fmt(focused.adaptiveDelay)+' s','Same demand, same elapsed time'],['Delay change',focused.fixedDelay>0?fmt(delayImprovement)+'%':'—',delayImprovement>=0?'Reduction vs fixed':'Increase vs fixed'],['Vehicles served',fmt(focused.adaptiveServed),'Fixed served: '+fmt(focused.fixedServed)]].map(([label,value,description],i)=><article className={panel} key={label}><p className="text-xs text-slate-400">{label}</p><p className={'font-mono text-2xl font-semibold mt-2 '+(i===2?(delayImprovement>=0?'text-emerald-300':'text-amber-300'):'text-white')}>{value}{i===2&&(delayImprovement>=0?<ArrowDownRight className="inline ml-1" size={18}/>:<ArrowUpRight className="inline ml-1" size={18}/>)}</p><p className="text-xs text-slate-400 mt-2">{description}</p></article>)}
        </div>
        <div className="grid xl:grid-cols-[1fr_1.4fr] gap-4">
          <article className={panel}><div className="flex justify-between"><h3 className="font-semibold">Adaptive signal twin</h3><span className="text-xs text-cyan-300">{stale?'Stale snapshot':focused.controller==='forecast'?'Predictive':'Fixed fallback'}</span></div><JunctionDiagram summary={focused}/><div className="flex justify-between text-xs text-slate-300 mb-2"><span>N–S · {focused.nsGreen}s green</span><span>E–W · {focused.ewGreen}s green</span></div><div className="h-3 flex rounded overflow-hidden" aria-label="Signal split"><div style={{width:focused.nsGreen/60*100+'%'}} className="bg-cyan-400"/><div style={{width:'5%'}} className="bg-rose-400"/><div style={{width:focused.ewGreen/60*100+'%'}} className="bg-amber-400"/><div style={{width:'5%'}} className="bg-rose-400"/></div><p className="text-xs text-slate-400 mt-2">60s cycle · two 3s all-red transitions · minimum 12s green</p></article>
          <article className={panel}><h3 className="font-semibold">Queue evolution · matched simulation</h3><div className="flex gap-4 text-xs mt-2"><span className="text-amber-300">━ Fixed timing</span><span className="text-cyan-300">━ Edge optimized</span><span className="text-slate-400">Vehicles</span></div><Trend rows={series[selected]||[]}/><div className="grid grid-cols-2 gap-3 border-t border-slate-700 pt-3"><div><small className="text-slate-400">Fixed queue</small><p className="text-2xl font-mono text-amber-300">{focused.fixedQueue}</p></div><div><small className="text-slate-400">Adaptive queue</small><p className="text-2xl font-mono text-cyan-300">{focused.adaptiveQueue}</p></div></div><p className="text-xs text-slate-400 mt-3">Computed from identical seeded arrivals and capacity. Unserved vehicles remain in the queue; results may improve or worsen.</p></article>
        </div>
        <article className={panel+' grid md:grid-cols-3 gap-4'}><div><p className="text-xs text-slate-400">EDGE DECISION</p><h3 className="font-semibold mt-2">{focused.reason}</h3><p className="text-xs text-slate-400 mt-2">Plan changes only at the next cycle boundary.</p></div><div><p className="text-xs text-slate-400">SENSOR / ANOMALY</p><h3 className={'font-semibold mt-2 '+(!focused.sensorHealthy||focused.alert?'text-amber-300':'text-emerald-300')}>{!focused.sensorHealthy?'Sensor unavailable':focused.alert?'Demand deviation alert':'No forecast deviation flagged'}</h3><p className="text-xs text-slate-400 mt-2">Source: generated directional counts; no camera data.</p></div><div><p className="text-xs text-slate-400">MODEL INFERENCE</p><h3 className="font-semibold mt-2">{focused.controller==='forecast'?(focused.model==='fedavg'?'Federated regression':'Persistence forecast'):'Not used'} · {focused.controller==='forecast'?focused.inferenceMs.toFixed(3)+' ms':'—'}</h3><p className="text-xs text-slate-400 mt-2">Local computation timing (not network latency).</p></div></article>
      </>}
      <div className="grid xl:grid-cols-2 gap-4">
        <article className={panel}>
          <h3 className="font-semibold flex items-center gap-2"><GitBranch size={18} className="text-cyan-300"/> Federated traffic forecast</h3>
          <p className="text-sm text-slate-400 mt-2">Each junction worker trains on its own generated episodes. The browser coordinator averages model parameters by sample count; never receives training rows.</p>
          <div className="grid grid-cols-3 gap-2 mt-4"><div><p className="text-xs text-slate-400">Rounds</p><p className="text-xl font-mono">{round}/{ROUNDS}</p></div><div><p className="text-xs text-slate-400">Participants</p><p className="text-xl font-mono">{3-disconnected.length}/3</p></div><div><p className="text-xs text-slate-400">Updates</p><p className="text-xl font-mono">{round*3}</p></div></div>
          <div className="h-2 rounded bg-slate-800 overflow-hidden mt-3"><div className="h-full bg-cyan-400 transition-all" style={{width:round/ROUNDS*100+'%'}}/></div>
          <button className={primary+' mt-3'} disabled={!canOperate||training||disconnected.length>0||Object.keys(snapshots).length!==3} onClick={train}>{training?'Training local workers…':'Train 6 federated rounds'}</button>
          {result&&<div className="mt-4 border-t border-slate-700 pt-3 text-sm space-y-2"><p>Held-out synthetic evaluation · {result.samples} examples</p><p>FedAvg MAE <strong>{result.mae.toFixed(2)} vehicles/cycle</strong> · persistence <strong>{result.baseline.toFixed(2)}</strong></p><p className="text-xs text-slate-400">{result.updates} updates; {result.deployed?'passed the synthetic MAE gate and deployed. New plans use the model at the next cycle boundary.':'did not beat the persistence baseline. Previous model retained.'}</p></div>}
          <p className="text-xs text-slate-400 mt-3">Local FL rehearsal, not networked Flower, differential privacy or cryptographic secure aggregation. The existing FL workspace is separate.</p>
        </article>
        <article className={panel}>
          <h3 className="font-semibold flex items-center gap-2"><ShieldCheck className="text-emerald-300" size={18}/> Privacy and resilience evidence</h3>
          <div className="flex gap-2 items-center text-xs mt-4"><span className="flex-1 rounded border border-slate-600 p-2 text-center"><Cpu size={18} className="mx-auto mb-1 text-cyan-300"/>3 workers<br/>private episodes</span><Network size={18} className="shrink-0 text-emerald-300"/><span className="flex-1 rounded border border-emerald-800 p-2 text-center">Allowlisted summaries<br/>and weights</span><Network size={18} className="shrink-0 text-emerald-300"/><span className="flex-1 rounded border border-slate-600 p-2 text-center"><Activity size={18} className="mx-auto mb-1 text-cyan-300"/>Dashboard<br/>coordinator</span></div>
          <div className="grid grid-cols-2 gap-3 mt-4"><div><p className="text-xs text-slate-400">Accepted summaries</p><p className="font-mono text-2xl">{accepted}</p></div><div><p className="text-xs text-slate-400">Rejected invalid payloads</p><p className="font-mono text-2xl">{rejected}</p></div></div>
          <button className={button+' mt-3'} disabled={!canOperate||!focused} onClick={()=>{if(focused&&!validSummary({...focused,raw_frames:['synthetic-test']})){setRejected(n=>n+1);addEvent('Privacy boundary test: prohibited raw_frames field rejected.');}}}>Test raw-field rejection</button>
          {evidence&&<p role="status" className="mt-3 text-sm text-emerald-300">{evidence}</p>}
          <p className="text-xs text-slate-400 mt-3">No HTTP telemetry calls from this simulator. Uplink controls simulate a partition between browser workers; not a claim of a physical network security test.</p>
        </article>
      </div>
      <article className={panel}><div className="flex flex-wrap justify-between gap-2"><h3 className="font-semibold">Operations timeline</h3><button className={button+' text-xs'} disabled={!focused||stale} onClick={()=>{const blob=new Blob([JSON.stringify({source:'synthetic',scenario,selected,summary:focused,comparison:'Cumulative queued vehicle-seconds divided by arrived vehicles',fl:result??null,privacy:{accepted,rejected},events},null,2)],{type:'application/json'});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download='urjasetu-civic-simulation.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}}>Export simulation report</button></div><ul className="mt-3 space-y-2">{events.length?events.map((event,i)=><li key={i} className="text-sm text-slate-300 border-l-2 border-cyan-800 pl-3">{event}</li>):<li className="text-sm text-slate-400">Events appear as forecasts, faults, and policy transitions occur.</li>}</ul></article>
      {canOperate&&!session.isReplayMode&&<p className="text-xs text-slate-400">Optional authorized local video analysis: <a href="#/traffic-video" className="text-cyan-300 underline">open camera / MP4 workspace</a>. This is separate from the synthetic experiment.</p>}
      <footer className="text-xs text-slate-400 pb-2">Illustrative junction names; synthetic two-direction queue model, not calibrated to actual Amravati traffic. No real-world signal commands, vehicle identities, or live traffic claims.</footer>
    </div>
  </section>;
}
