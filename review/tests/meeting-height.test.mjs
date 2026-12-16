import { strict as assert } from 'node:assert';
import test from 'node:test';
import {
  chartData,
  heightDifference,
  mergePickHeights,
  tracePath,
} from '../src/simasset_review/static/meeting/metrics.mjs';

const pickUnits = { t: 's', grip_z_mm: 'mm', pad_contacts: 'count', pad_pen_mm: 'mm' };
const assetUnits = { t: 's', z: 'mm', max_pen: 'mm' };

function pickChart() {
  return chartData('pick', {
    units: pickUnits,
    points: [
      { t: 0, grip_z_mm: 10, pad_contacts: 0, pad_pen_mm: null },
      { t: 1, grip_z_mm: 15, pad_contacts: 2, pad_pen_mm: 0 },
      { t: 2, grip_z_mm: null, pad_contacts: 1, pad_pen_mm: 1 },
    ],
  });
}

function assetChart(lastTime = 2) {
  return chartData('asset', {
    units: assetUnits,
    points: [
      { t: 0, z: 0, max_pen: 0 },
      { t: 1, z: 3, max_pen: 0 },
      { t: lastTime, z: null, max_pen: null },
    ],
  });
}

test('pick heights share exact timestamps and preserve zero, null, and the existing pick measurements', () => {
  const pick = pickChart();
  const asset = assetChart();
  assert.deepEqual(mergePickHeights(pick, asset), {
    columns: ['t', 'grip_z_mm', 'z', 'pad_contacts', 'pad_pen_mm'],
    units: ['s', 'mm', 'mm', 'count', 'mm'],
    values: [
      [0, 10, 0, 0, null],
      [1, 15, 3, 2, 0],
      [2, null, null, 1, 1],
    ],
  });
  assert.deepEqual(pick, pickChart());
  assert.deepEqual(asset, assetChart());
});

test('mismatched time, row counts, and units cannot pair pick and asset heights', () => {
  const pick = pickChart();
  const asset = assetChart();
  assert.equal(mergePickHeights(pick, assetChart(2.001)), pick);
  assert.equal(mergePickHeights(pick, { ...asset, values: asset.values.slice(0, 2) }), pick);
  assert.equal(mergePickHeights(pick, { ...asset, units: ['s', 'm', 'mm'] }), pick);
  assert.equal(mergePickHeights(pick, { ...asset, units: ['ms', 'mm', 'mm'] }), pick);
  assert.equal(mergePickHeights(pick, null), pick);
  assert.equal(mergePickHeights(null, asset), asset);
  assert.equal(mergePickHeights(null, null), null);
});

test('B minus A preserves direction, measured zero and missing values', () => {
  const [a, b, missing] = mergePickHeights(pickChart(), assetChart()).values;
  assert.equal(heightDifference(a, b, 1), 5);
  assert.equal(heightDifference(b, a, 2), -3);
  assert.equal(heightDifference(a, a, 2), 0);
  assert.equal(heightDifference(a, missing, 2), null);
  assert.equal(heightDifference(null, b, 1), null);
});

test('a trace keeps blank spans open and includes isolated observed samples', () => {
  const rows = [
    [0, 0],
    [1, null],
    [2, -3],
    [3, 0],
  ];
  assert.equal(tracePath(rows, 1, Number, Number), 'M0.00 0.00h0M2.00 -3.00L3.00 0.00');
  assert.equal(tracePath([[0, null]], 1, Number, Number), '');
});
