import { test } from 'node:test';
import assert from 'node:assert/strict';
import { resolveHashRoute } from '../src/constants/navigation.ts';
import {
  loginToControlPlane, isAuthSession, approveDecisionApi, executeDecisionApi,
  rejectDecisionApi, startLiveFlApi, injectFaultApi,
} from '../src/services/controlPlaneApi.ts';

const login = fetch => loginToControlPlane('admin', 'admin', 'energy', fetch);
const offline = async () => { throw new TypeError('Failed to fetch'); };
const replay = await login(offline);
const live = { ...replay, isReplayMode: false, accessToken: 'fixture' };

test('HTTP login errors never grant offline access', async () => {
  for (const status of [401, 403, 429, 500, 503]) {
    await assert.rejects(login(async () => new Response('', { status })), new RegExp(String(status)));
  }
});

test('malformed and cancelled logins fail closed', async () => {
  await assert.rejects(login(async () => Response.json({})), /Invalid authentication/);
  await assert.rejects(login(async () => new Response('<html>')), SyntaxError);
  await assert.rejects(login(async () => { throw new DOMException('closed', 'AbortError'); }));
});

test('invalid session storage cannot crash role or scope lookup', () => {
  assert.ok(isAuthSession(replay) && isAuthSession(live));
  for (const value of [null, {}, { ...live, role: 'constructor' }, { ...live, allowedNodes: [null] },
    { ...live, allowedVerticals: '*' }, { ...live, accessToken: ' ' }]) {
    assert.equal(isAuthSession(value), false);
  }
});

test('unknown hashes inherited from Object fall back to landing', () => {
  for (const name of ['constructor', '__proto__', 'toString']) {
    assert.equal(resolveHashRoute('#/' + name).view, 'landing');
  }
});

test('failed live commands cannot produce synthetic success', async () => {
  for (const send of [offline, async () => new Response('', { status: 503 })]) {
    await assert.rejects(approveDecisionApi(live, 'id', true, send));
    await assert.rejects(rejectDecisionApi(live, 'id', send));
    await assert.rejects(executeDecisionApi(live, 'id', send));
    await assert.rejects(startLiveFlApi(live, { vertical: 'energy' }, send));
    assert.equal((await injectFaultApi(live, {}, send)).ok, false);
  }
});

test('replay fault injection never contacts the live API', async () => {
  let sent = false;
  const result = await injectFaultApi(replay, {}, async () => { sent = true; });
  assert.ok(result.isReplayMode && !sent);
});
