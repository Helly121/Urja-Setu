import { CivicEdge, dataset, evaluate, fitLocal, PERSISTENCE, validUpdate } from './engine';
import type { Scenario, Weights } from './engine';
import { benchmarkNode } from './benchmark';
import { createPairKey, maskUpdate } from './secureAggregation';
import type { PublicKey } from './secureAggregation';

let edge: CivicEdge | undefined;
let index = 0;
let connected = true;
let train = dataset(0), heldOut = dataset(0, true);
let active: { session:string; privateKey:CryptoKey; round:number } | undefined;
type Message = { type: 'init'; index: number; scenario: Scenario; weights?: Weights }
  | { type: 'advance'; seconds: number } | { type: 'connect' | 'disconnect' | 'probe' }
  | { type: 'prepare'; session:string }
  | { type: 'fit_masked'; session:string; round:number; weights:Weights; roster:PublicKey[] }
  | { type: 'evaluate'; session:string; weights:Weights }
  | { type: 'deploy'; weights:Weights }
  | { type: 'benchmark'; session:string; weights:Weights };
const emit = () => { if (connected && edge) self.postMessage({ type: 'summary', summary: edge.summary() }); };
self.onmessage = async ({ data }: MessageEvent<Message>) => {
  try {
    switch (data.type) {
      case 'init':
        index = data.index; connected = true; active=undefined;
        edge = new CivicEdge(index, data.scenario);
        train = dataset(index); heldOut = dataset(index, true);
        if (data.weights) edge.setModel(data.weights);
        emit(); break;
      case 'advance': {
        let remaining=Math.max(0,Math.min(1800,Math.floor(data.seconds)));
        // Emit genuine intermediate summaries for fast-forward charts.
        while(remaining>0){const step=Math.min(15,remaining);edge?.advance(step);remaining-=step;emit();}
        break;
      }
      case 'disconnect': connected = false; if (edge) self.postMessage({type:'disconnected',tick:edge.tick}); break;
      case 'connect': connected = true; if(edge) self.postMessage({type:'reconnected',summary:edge.summary()}); break;
      case 'prepare': {
        if(!connected)break;
        const pair=await createPairKey();
        active={session:data.session,privateKey:pair.privateKey,round:0};
        if(connected)self.postMessage({type:'public_key',session:data.session,key:pair.publicKey});
        break;
      }
      case 'fit_masked': {
        if(!connected||active?.session!==data.session||data.round!==active.round+1||!validUpdate({weights:data.weights,samples:1}))break;
        active.round=data.round;
        const masked=await maskUpdate(fitLocal(train,data.weights),index,active.privateKey,data.roster,data.session,data.round);
        if(connected)self.postMessage({type:'masked_update',session:data.session,round:data.round,update:masked});
        break;
      }
      case 'evaluate':
        if(connected&&active?.session===data.session&&validUpdate({weights:data.weights,samples:1}))self.postMessage({type:'evaluation',session:data.session,...evaluate(heldOut,data.weights)});
        break;
      case 'deploy':
        if (connected) edge?.setModel(data.weights ?? PERSISTENCE);
        break;
      case 'benchmark':
        if(connected&&validUpdate({weights:data.weights,samples:1}))self.postMessage({type:'benchmark',session:data.session,results:benchmarkNode(index,data.weights)});
        break;
      case 'probe':
        // Deliberately malformed SYNTHETIC sentinel, not any real raw telemetry.
        if(connected&&edge)self.postMessage({type:'summary',summary:{...edge.summary(),raw_frames:['synthetic-privacy-probe']}});
        break;
    }
  }catch(err){self.postMessage({type:'worker_error',session:'session' in data?data.session:null,message:err instanceof Error?err.message:'Worker operation failed'});}
};
