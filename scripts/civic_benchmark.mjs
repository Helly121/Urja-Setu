// Reproduce the actual three-worker masked FL + five-scenario judge flow from the CLI.
// Requires Node 22.12+ and npm ci; no Python services or external data.
import {Worker} from 'node:worker_threads';
import {PERSISTENCE} from '../src/views/civic/engine.ts';
import {aggregateMasked, validPublicKey} from '../src/views/civic/secureAggregation.ts';
import {combineBenchmark} from '../src/views/civic/benchmark.ts';
const session=crypto.randomUUID();
const peers=Array.from({length:3},()=>{
  const worker=new Worker(new URL('../tests/civicWorkerHarness.mjs', import.meta.url),{execArgv:['--import','tsx']});
  const messages=[];
  worker.on('message',m=>messages.push(m));
  let error;
  worker.on('error',e=>{error=e;});
  return {worker,post:m=>worker.postMessage(m),async take(type){
    const end=Date.now()+15000;
    while(Date.now()<end){
      if(error)throw error;
      const problem=messages.find(m=>m.type==='worker_error');
      if(problem)throw Error(problem.message);
      const index=messages.findIndex(m=>m.type===type);
      if(index!==-1)return messages.splice(index,1)[0];
      await new Promise(r=>setTimeout(r,10));
    }
    throw Error('Timeout: '+type);
  }};
});
try {
  peers.forEach((p,index)=>p.post({type:'init',index,scenario:'morning'}));
  await Promise.all(peers.map(p=>p.take('summary')));
  peers.forEach(p=>p.post({type:'prepare',session}));
  const roster=(await Promise.all(peers.map(p=>p.take('public_key')))).map((v,index)=>({index,key:v.key}));
  if(!roster.every(p=>validPublicKey(p.key)))throw Error('Invalid public key');
  let weights=[...PERSISTENCE];
  for(let round=1;round<=6;round++){
    peers.forEach(p=>p.post({type:'fit_masked',session,round,weights,roster}));
    const updates=await Promise.all(peers.map(p=>p.take('masked_update')));
    if(updates.some(r=>r.round!==round||r.session!==session))throw Error('Unexpected round update');
    weights=aggregateMasked(updates.map(r=>r.update));
  }
  peers.forEach(p=>p.post({type:'evaluate',session,weights}));
  const evaluations=await Promise.all(peers.map(p=>p.take('evaluation')));
  const count=evaluations.reduce((s,e)=>s+e.samples,0);
  const mae=evaluations.reduce((s,e)=>s+e.modelError,0)/count;
  const baseline=evaluations.reduce((s,e)=>s+e.persistenceError,0)/count;
  console.log({participants:3,rounds:6,maskedUpdates:18,heldOut:count,modelMAE:mae,persistenceMAE:baseline,deployed:mae<=baseline});
  if(mae>baseline)throw Error('Candidate failed the held-out gate');
  peers.forEach(p=>p.post({type:'benchmark',session,weights}));
  const results=combineBenchmark((await Promise.all(peers.map(p=>p.take('benchmark')))).map(m=>m.results));
  console.table(results.map(r=>({...r,fixed:r.fixed.toFixed(2),persistence:r.persistence.toFixed(2),fedavg:r.fedavg.toFixed(2),reduction:r.reduction.toFixed(2)+'%'})));
}finally{await Promise.all(peers.map(p=>p.worker.terminate()));}
