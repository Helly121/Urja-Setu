import {test} from 'node:test';
import assert from 'node:assert/strict';
import {Worker} from 'node:worker_threads';
import {PERSISTENCE, validSummary, dataset, fitLocal, aggregate, evaluate} from '../src/views/civic/engine.ts';
import {aggregateMasked, validMasked, validPublicKey, createPairKey, maskUpdate} from '../src/views/civic/secureAggregation.ts';
import {combineBenchmark,validBenchmark} from '../src/views/civic/benchmark.ts';

function peer(){
  const worker=new Worker(new URL('./civicWorkerHarness.mjs',import.meta.url),{execArgv:['--import','tsx']});
  const messages=[], pending=[];
  let error;
  worker.on('error',e=>{error=e;for(const fn of pending.splice(0))fn();});
  worker.on('message',m=>{messages.push(m);for(const fn of pending.splice(0))fn();});
  async function receive(type,predicate=()=>true){
    const until=Date.now()+8000;
    while(Date.now()<until){
      if(error)throw error;
      const i=messages.findIndex(m=>m.type===type&&predicate(m));
      if(i>=0)return messages.splice(i,1)[0];
      const failure=messages.find(m=>m.type==='worker_error');
      if(failure)throw Error(failure.message);
      await new Promise(r=>{const t=setTimeout(r,50);pending.push(()=>{clearTimeout(t);r();});});
    }
    throw Error('Timed out waiting for '+type);
  }
  return {worker,messages,receive,post:data=>worker.postMessage(data)};
}
test('isolated worker publishes real intermediate summaries, survives partition and rejects prohibited probe at gateway',async()=>{
  const p=peer();
  try{
    p.post({type:'init',index:0,scenario:'morning'});
    assert.ok(validSummary((await p.receive('summary')).summary));
    p.post({type:'advance',seconds:180});
    const latest=(await p.receive('summary',m=>m.summary.tick===180)).summary;
    assert.equal(latest.tick,180);assert.ok(latest.sensorSamples===360);
    assert.ok(p.messages.some(m=>m.type==='summary'&&m.summary.tick===15));
    p.messages.length=0;
    p.post({type:'disconnect'});
    assert.equal((await p.receive('disconnected')).tick,180);
    p.post({type:'advance',seconds:300});
    p.post({type:'connect'});
    const restored=await p.receive('reconnected');
    assert.equal(restored.summary.tick,480);
    assert.ok(validSummary(restored.summary));
    assert.ok(!p.messages.some(m=>m.type==='summary'));
    p.post({type:'probe'});
    const malicious=await p.receive('summary');
    assert.equal(validSummary(malicious.summary),false);
    assert.deepEqual(malicious.summary.raw_frames,['synthetic-privacy-probe']);
  } finally {await p.worker.terminate();}
});
test('round masks cancel only when all three weighted client updates arrive',async()=>{
  const pairs=await Promise.all([0,1,2].map(()=>createPairKey()));
  const roster=pairs.map((p,index)=>({index,key:p.publicKey}));
  assert.ok(roster.every(p=>validPublicKey(p.key)&&!('d' in p.key)));
  const plain=[{weights:[0.2,-1,0,0.5,0.1],samples:50},{weights:[-0.1,0.2,0.4,0.2,0.7],samples:20},{weights:[0.3,0.1,-0.2,0.1,0],samples:90}];
  const masked=await Promise.all(pairs.map((p,i)=>maskUpdate(plain[i],i,p.privateKey,roster,'test-session',1)));
  const masked2=await Promise.all(pairs.map((p,i)=>maskUpdate(plain[i],i,p.privateKey,roster,'test-session',2)));
  assert.ok(masked.every(validMasked));
  assert.notDeepEqual(masked,masked2);
  const expected=aggregate(plain),actual=aggregateMasked(masked);
  expected.forEach((v,i)=>assert.ok(Math.abs(v-actual[i])<1e-5));
  assert.deepEqual(aggregateMasked(masked),aggregateMasked(masked2));
  assert.throws(()=>aggregateMasked(masked.slice(0,2)),/All three/);
  assert.equal(validMasked({...masked[0],weights:plain[0].weights}),false);
  assert.equal(validPublicKey({...roster[0].key,d:'private'}),false);
});
test('complete judge flow on three real worker modules: key exchange, 6 masked rounds, held-out gate and five scenario evidence',async()=>{
  const peers=[peer(),peer(),peer()],session='judge-test';
  try{
    peers.forEach((p,i)=>p.post({type:'init',index:i,scenario:'morning'}));
    const initial=await Promise.all(peers.map(p=>p.receive('summary')));
    assert.ok(initial.every(m=>validSummary(m.summary)));
    peers.forEach(p=>p.post({type:'prepare',session}));
    const roster=(await Promise.all(peers.map(p=>p.receive('public_key')))).map((v,index)=>({index,key:v.key}));
    let weights=[...PERSISTENCE], reference=[...PERSISTENCE];
    for(let round=1;round<=6;round++){
      peers.forEach(p=>p.post({type:'fit_masked',session,round,weights,roster}));
      const updates=await Promise.all(peers.map(p=>p.receive('masked_update',m=>m.round===round&&m.session===session)));
      for(const u of updates){
        assert.ok(validMasked(u.update));
        assert.deepEqual(Object.keys(u.update).sort(),['masked','samples']);
      }
      weights=aggregateMasked(updates.map(m=>m.update));
      reference=aggregate(peers.map((_,i)=>fitLocal(dataset(i),reference)));
      weights.forEach((v,i)=>assert.ok(Math.abs(v-reference[i])<1e-5));
    }
    peers.forEach(p=>p.post({type:'evaluate',session,weights}));
    const evaluations=await Promise.all(peers.map(p=>p.receive('evaluation',m=>m.session===session)));
    const n=evaluations.reduce((s,e)=>s+e.samples,0);
    assert.equal(n,1224);
    assert.ok(evaluations.reduce((s,e)=>s+e.modelError,0)<evaluations.reduce((s,e)=>s+e.persistenceError,0));
    const direct=peers.map((_,i)=>evaluate(dataset(i,true),weights));
    assert.deepEqual(evaluations.map(e=>e.modelError),direct.map(e=>e.modelError));
    peers.forEach(p=>{p.post({type:'deploy',weights});p.post({type:'benchmark',session,weights});});
    const bench=await Promise.all(peers.map(p=>p.receive('benchmark',m=>m.session===session)));
    assert.ok(bench.every((b,i)=>validBenchmark(b.results,i)));
    const combined=combineBenchmark(bench.map(b=>b.results));
    assert.equal(combined.length,5);
    assert.ok(combined.find(r=>r.scenario==='morning').reduction>0);
    assert.ok(combined.every(r=>r.arrivals>0&&Number.isFinite(r.persistence)));
    assert.ok(!validBenchmark([{...bench[0].results[0],rawRows:[1]},...bench[0].results.slice(1)],0));
    peers[0].post({type:'advance',seconds:180});
    const live=await peers[0].receive('summary',m=>m.summary.tick===180);
    assert.equal(live.summary.model,'fedavg');assert.ok(live.summary.nsForecast!==null);
    assert.ok(peers.every(p=>!p.messages.some(m=>m.type==='update')));
  }finally{await Promise.all(peers.map(p=>p.worker.terminate()));}
});
