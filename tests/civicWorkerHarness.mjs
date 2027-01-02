import { parentPort } from 'node:worker_threads';
// Browser-worker transport shim for deterministic protocol tests without a browser.
globalThis.self = { postMessage: data => parentPort.postMessage(data) };
await import('../src/views/civic/civic.worker.ts');
parentPort.on('message', data => globalThis.self.onmessage({data}));
