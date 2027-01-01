import { test } from 'node:test';
import assert from 'node:assert/strict';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { summaryCSV, summaryReport, zoneState } from '../src/services/prototype.ts';
import { Trend } from '../src/components/platform/prototype/Twin.tsx';
import { resolveHashRoute } from '../src/constants/navigation.ts';

test('prototype route and accessible history render', () => {
  assert.equal(resolveHashRoute('#/live-prototype').activeItem, 'live-prototype');
  const html = renderToStaticMarkup(
    React.createElement(Trend, {
      rows: [{ ts: 1, severity: 50, prediction: 'warning', reason: 'speed', rule: 'ok' }],
    }),
  );
  assert.match(html, /role="img"/);
  assert.match(html, /warning \/ speed/);
});
test('export excludes local readings, approval tokens and ports', () => {
  const data = {
    history: { energy: [{ source: 'virtual', readings: { ma: 97 }, nonce: 'secret' }] },
    devices: {
      energy: {
        readings: { ma: 97 },
        traces: { ma: [97] },
        port: 'COM4',
        nonce: 'secret',
        latency: [1, 2, 3],
      },
    },
  };
  const report = JSON.stringify(summaryReport(data));
  assert.doesNotMatch(report, /secret|COM4|readings|97/);
  assert.match(report, /latencyMs/);
});

test('stale frames, replay and viewer access lock hardware buttons', () => {
  const data = {
    now: 4500,
    mode: 'physical',
    local: true,
    source: 'physical',
    history: { industrial: [{ ts: 4000, source: 'physical' }] },
    devices: { industrial: { nonce: 'token', online: true, queue: 0 } },
  };
  const state = () => zoneState({ data, offline: false }, 'industrial');
  assert.equal(state().locked, false);
  data.local = false;
  assert.equal(state().locked, true);
  data.local = true;
  data.history.industrial[0].source = 'virtual';
  assert.equal(state().locked, true);
  data.history.industrial[0].source = 'physical';
  data.now = 0;
  assert.equal(state().locked, true);
  data.now = 8000;
  assert.equal(state().locked, true);
  data.mode = 'replay';
  assert.equal(state().locked, true);
  data.mode = 'physical';
  data.now = 4400;
  data.devices = {};
  assert.equal(state().locked, true);
});

test('CSV exports only fixed summary fields for the two zones', () => {
  const csv = summaryCSV({
    history: {
      industrial: [{ source: 'virtual', ts: 100, readings: { temp_c: 31 }, nonce: 'secret' }],
      unknown: [{ ts: 900 }],
    },
  });
  assert.match(csv, /industrial,100,virtual/);
  assert.doesNotMatch(csv, /secret|temp_c|unknown|900/);
});
