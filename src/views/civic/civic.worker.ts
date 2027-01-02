import { CivicEdge, dataset, evaluate, fitLocal, PERSISTENCE, validUpdate } from './engine';
import type { Scenario, Weights } from './engine';

let edge: CivicEdge | undefined;
let index = 0;
let connected = true;
let train = dataset(0), heldOut = dataset(0, true);
type Message = { type: 'init'; index: number; scenario: Scenario; weights?: Weights }
  | { type: 'advance'; seconds: number } | { type: 'connect' | 'disconnect' }
  | { type: 'fit'; round: number; weights: Weights } | { type: 'evaluate'; weights: Weights }
  | { type: 'deploy'; weights: Weights };
const emit = () => { if (connected && edge) self.postMessage({ type: 'summary', summary: edge.summary() }); };
self.onmessage = ({ data }: MessageEvent<Message>) => {
  switch (data.type) {
    case 'init':
      index = data.index; connected = true;
      edge = new CivicEdge(index, data.scenario);
      train = dataset(index); heldOut = dataset(index, true);
      if (data.weights) edge.setModel(data.weights);
      emit(); break;
    case 'advance':
      edge?.advance(Math.max(0, Math.min(1800, Math.floor(data.seconds)))); emit(); break;
    case 'disconnect': connected = false; if (edge) self.postMessage({ type: 'disconnected', tick: edge.tick }); break;
    case 'connect': connected = true; if(edge) self.postMessage({ type: 'reconnected', summary: edge.summary() }); break;
    case 'fit':
      if (connected && validUpdate({weights: data.weights, samples: 1})) self.postMessage({ type: 'update', round: data.round, update: fitLocal(train, data.weights) });
      break;
    case 'evaluate':
      if (connected && validUpdate({weights: data.weights, samples: 1})) self.postMessage({ type: 'evaluation', ...evaluate(heldOut, data.weights) });
      break;
    case 'deploy':
      if (connected) edge?.setModel(data.weights ?? PERSISTENCE);
      break;
  }
};
