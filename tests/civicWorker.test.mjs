import {test} from 'node:test';
import assert from 'node:assert/strict';
import {Worker} from 'node:worker_threads';
import {PERSISTENCE, validSummary, validUpdate} from '../src/views/civic/engine.ts';
test('isolated worker advances through a simulated partition, reconnects and sends model-only updates',async()=>{
  const w=new Worker(new URL('./civicWorkerHarness.mjs',import.meta.url),{execArgv:['--import','tsx']});
  const messages=[], pending=[];
  w.on('message',m=>{messages.push(m);for(const fn of pending.splice(0))fn();});
  async function receive(type){
    const until=Date.now()+5000;
    while(Date.now()<until){
      const i=messages.findIndex(m=>m.type===type);
      if(i>=0)return messages.splice(i,1)[0];
      await new Promise(r=>{const t=setTimeout(r,50);pending.push(()=>{clearTimeout(t);r();});});
    }
    throw Error('Timed out waiting for '+type);
  }
  try{
    w.postMessage({type:'init',index:0,scenario:'morning'});
    assert.ok(validSummary((await receive('summary')).summary));
    w.postMessage({type:'advance',seconds:180});
    assert.equal((await receive('summary')).summary.tick,180);
    w.postMessage({type:'disconnect'});
    assert.equal((await receive('disconnected')).tick,180);
    w.postMessage({type:'advance',seconds:300});
    w.postMessage({type:'connect'});
    const restored=await receive('reconnected');
    assert.equal(restored.summary.tick,480);
    assert.ok(validSummary(restored.summary));
    assert.ok(!messages.some(m=>m.type==='summary'));
    w.postMessage({type:'fit',round:1,weights:PERSISTENCE});
    const update=await receive('update');assert.equal(update.round,1);
    assert.ok(validUpdate(update.update));assert.deepEqual(Object.keys(update.update).sort(),['samples','weights']);
    w.postMessage({type:'evaluate',weights:update.update.weights});
    const evaluation=await receive('evaluation');assert.ok(evaluation.samples>0);
    assert.deepEqual(Object.keys(evaluation).sort(),['modelError','persistenceError','samples','type']);
    w.postMessage({type:'deploy',weights:update.update.weights});
    w.postMessage({type:'advance',seconds:120});
    assert.equal((await receive('summary')).summary.model,'fedavg');
  } finally {await w.terminate();}
});
