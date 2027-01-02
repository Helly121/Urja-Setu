// Fixed-size, three-client honest-but-curious rehearsal. WebCrypto P-256 ECDH
// and HMAC-SHA256 generate round-specific pairwise masks in the uint32 ring.
// Public-key relay is NOT authenticated independently of the coordinator.
import { validUpdate } from './engine';
import type { Update, Weights } from './engine';

export const CLIENTS = 3;
export const SCALE = 10_000;
export type MaskedUpdate = { masked: number[]; samples: number };
export type PublicKey = { index: number; key: JsonWebKey };
const u32 = (n: number) => n >>> 0;
export async function createPairKey() {
  if (!globalThis.crypto?.subtle) throw new Error('Secure aggregation requires HTTPS or localhost and Web Crypto.');
  const pair = await crypto.subtle.generateKey({ name: 'ECDH', namedCurve: 'P-256' }, false, ['deriveBits']);
  return { privateKey: pair.privateKey, publicKey: await crypto.subtle.exportKey('jwk', pair.publicKey) };
}
export function validPublicKey(value: unknown): value is JsonWebKey {
  if (!value || typeof value !== 'object') return false;
  const k = value as JsonWebKey;
  return Object.keys(k).every(n=>['kty','crv','x','y','key_ops','ext'].includes(n)) && (k.key_ops===undefined||(Array.isArray(k.key_ops)&&k.key_ops.length===0)) && (k.ext===undefined||typeof k.ext==='boolean') && k.kty === 'EC' && k.crv === 'P-256' && typeof k.x === 'string' && typeof k.y === 'string'
    && /^[A-Za-z0-9_-]{43}$/.test(k.x) && /^[A-Za-z0-9_-]{43}$/.test(k.y) && !('d' in k);
}
async function maskVector(privateKey: CryptoKey, other: JsonWebKey, context: string) {
  const peer = await crypto.subtle.importKey('jwk', other, {name:'ECDH',namedCurve:'P-256'}, false, []);
  const secret = await crypto.subtle.deriveBits({name:'ECDH',public:peer}, privateKey, 256);
  const key = await crypto.subtle.importKey('raw', secret, {name:'HMAC',hash:'SHA-256'}, false, ['sign']);
  const hash = await crypto.subtle.sign('HMAC',key,new TextEncoder().encode(context));
  const bytes = new DataView(hash);
  return Array.from({length:5},(_,i)=>bytes.getUint32(i*4));
}
export async function maskUpdate(update: Update, index: number, privateKey: CryptoKey, roster: PublicKey[], session: string, round: number): Promise<MaskedUpdate> {
  if (!validUpdate(update) || !Number.isInteger(index) || index<0 || index>=CLIENTS || !Number.isInteger(round) || round<1 ||
      roster.length!==CLIENTS || roster.some(p=>!Number.isInteger(p.index)||p.index<0||p.index>=CLIENTS||!validPublicKey(p.key)) ||
      new Set(roster.map(p=>p.index)).size!==CLIENTS || new Set(roster.map(p=>p.key.x+':'+p.key.y)).size!==CLIENTS) throw new Error('Invalid aggregation roster or update');
  const masked = update.weights.map(w=>u32(Math.round(w*update.samples*SCALE)));
  for(const peer of roster) {
    if(peer.index===index) continue;
    const context = `urjasetu-civic-v2|${session}|${round}|${Math.min(index,peer.index)}|${Math.max(index,peer.index)}`;
    const masks = await maskVector(privateKey,peer.key,context);
    masks.forEach((m,i)=>{masked[i]=u32(masked[i]+(index<peer.index?m:-m));});
  }
  return {masked,samples:update.samples};
}
export function validMasked(value:unknown):value is MaskedUpdate {
  if(!value||typeof value!=='object'||Object.keys(value).sort().join(',')!=='masked,samples')return false;
  const u=value as MaskedUpdate;
  return Number.isSafeInteger(u.samples)&&u.samples>0&&u.samples<=10_000&&Array.isArray(u.masked)&&u.masked.length===5&&u.masked.every(n=>Number.isInteger(n)&&n>=0&&n<=0xffffffff);
}
export function aggregateMasked(updates:MaskedUpdate[]):Weights {
  if(updates.length!==CLIENTS||!updates.every(validMasked))throw Error('All three valid masked updates are required');
  const total=updates.reduce((s,u)=>s+u.samples,0);
  // Each signed weighted parameter sum is bounded by 3 * 3 * 10000 * SCALE < 2^31.
  const result=Array.from({length:5},(_,i)=>(updates.reduce((s,u)=>u32(s+u.masked[i]),0)|0)/(SCALE*total));
  if(!result.every(n=>Number.isFinite(n)&&Math.abs(n)<=3.00001))throw Error('Masked aggregate outside model bounds');
  return result.map(n=>Math.max(-3,Math.min(3,n)));
}
