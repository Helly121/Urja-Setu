import { test } from 'node:test';
import assert from 'node:assert/strict';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { summaryReport } from '../src/services/prototype.ts';
import { Trend } from '../src/components/platform/LivePrototype.tsx';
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
