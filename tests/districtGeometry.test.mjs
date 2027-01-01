import { test } from 'node:test';
import assert from 'node:assert/strict';
import { geoArea, geoContains } from 'd3-geo';
import { normalizeGeoJSON } from '../src/components/analysis/districtGeometry.ts';

for (const type of ['Polygon', 'MultiPolygon']) {
  test(type + ' preserves holes and source coordinates across repeated map loads', () => {
    const square = (a, b) => [[a,a], [a,b], [b,b], [b,a], [a,a]];
    const rings = [square(1, 6), square(2, 4)];
    const source = { type: 'FeatureCollection', features: [{
      type: 'Feature', properties: { name: 'district' },
      geometry: { type, coordinates: type === 'Polygon' ? rings : [rings] },
    }] };
    const before = structuredClone(source);
    const data = normalizeGeoJSON(source);
    assert.deepEqual(source, before);
    assert.deepEqual(normalizeGeoJSON(data), data);
    assert.ok(geoContains(data, [5, 5]));
    assert.ok(!geoContains(data, [3, 3]));
    assert.ok(geoArea(data) < geoArea({ type: 'Polygon', coordinates: [rings[0]] }));
  });
}
