import { test } from 'node:test';
import assert from 'node:assert/strict';
import { comparisonTable, measure, repetition } from '../src/simasset_review/static/meeting/run-table.mjs';

const cell = (value, unit = 'mm', status = 'ok') => ({ value, unit, status });

function model(kind, key, value, unit = 'mm') {
  const rows = (values) =>
    values.map((v, i) => ({
      run_id: String(i),
      fail_code: 'F4',
      fail_phase: 'lift',
      metrics: {
        [key]: v,
        mass_kg: cell(2.4, 'kg'),
        success: cell(i === 0 ? 0 : 1, 'bool', i === 2 ? 'skipped' : 'ok'),
      },
    }));
  const data = {
    run_id: '0',
    scope: { complete: true },
    metrics: [
      { metric_name: key, unit },
      { metric_name: 'mass_kg', unit: 'kg' },
      { metric_name: 'success', unit: 'bool' },
    ],
    assets: rows([
      cell(value, unit),
      cell(0, unit),
      cell(1.39, unit),
      cell(null, unit, 'missing'),
      cell(10, 'm'),
    ]),
    seeds: rows([cell(value, unit), cell(0, unit), cell(null, unit, 'skipped')]),
  };
  return { id: '0', label: 'A', run: { test_type: kind }, data };
}

test('presentation rounds values without hiding tiny observations or inventing zero', () => {
  assert.equal(measure(5.9161, 'mm'), '5.92 mm');
  assert.equal(measure(21.8268, 'mm'), '21.83 mm');
  assert.equal(measure(1.395, 'mm'), '1.4 mm');
  assert.equal(measure(0, 'mm'), '0 mm');
  assert.equal(measure(0.000364, 'mm/s'), '0.000364 mm/s');
  assert.equal(measure(NaN, 's'), '미산출');
});

test('paired conditions report valid success, conditional median and same-asset range separately', () => {
  const host = {};
  const left = model('pick', 'lift_slip_mm', 5.9161);
  const right = model('pick', 'lift_slip_mm', 21.8268);
  left.run.condition = 'rg6_160';
  right.run.condition = 'rhp12_106';
  comparisonTable(host, 'pick', [left, right]);
  const [core, detail] = host.innerHTML.split('<details>');
  assert.match(core, /RG6/);
  assert.match(core, /RHP12/);
  assert.match(core, /1\/2/);
  assert.match(core, /5.92 mm/);
  assert.match(core, /21.83 mm/);
  assert.match(core, /1.39 mm · 유효 3\/5/);
  assert.match(core, /2.4 kg/);
  assert.doesNotMatch(core, /F4/);
  assert.match(detail, /F4 들기 × 1/);
  assert.match(detail, /0–5.92 mm · 유효 2\/3/);
  assert.equal(repetition(left.data, 'success').yes, 1);
});

test('all six tests use observed primary keys and escape user labels', () => {
  for (const [kind, key, unit] of [
    ['pick', 'lift_slip_mm', 'mm'],
    ['drop', 'peak_pen', 'mm'],
    ['settle', 'jitter', 'mm/s'],
    ['probe', 'probe_depth_ratio', '%'],
    ['incline', 'mu_k_eff', ''],
    ['spin', 'axis_dev_max_deg', 'deg'],
  ]) {
    const host = {};
    const column = model(kind, key, 4.2, unit);
    column.label = '<unsafe>';
    comparisonTable(host, kind, [column]);
    assert.match(host.innerHTML, /4.2/);
    assert.doesNotMatch(host.innerHTML, /<unsafe>/);
    assert.match(host.innerHTML, /상세 측정값/);
    assert.doesNotMatch(host.innerHTML, /undefined|NaN/);
  }
});

test('skipped and missing rows are unavailable, incomplete scopes have no distribution', () => {
  const host = {};
  const column = model('drop', 'peak_pen', 3.12);
  column.skipped = true;
  column.data.scope.complete = false;
  comparisonTable(host, 'drop', [column]);
  assert.match(host.innerHTML, /대상 제외/);
  assert.doesNotMatch(host.innerHTML, /유효 [0-9]/);
  comparisonTable(host, 'drop', [{ id: '0', label: 'A' }]);
  assert.match(host.innerHTML, /미산출/);
});

test('changing the other run keeps the chosen metric only for the same test', () => {
  const host = {
    querySelector(selector) {
      if (selector === 'select') return this.choice;
      if (selector === 'details') return { open: true };
      return {
        replaceChildren: (select) => {
          this.choice = select;
        },
      };
    },
  };
  globalThis.document = {
    documentElement: { lang: 'en' },
    createElement: () => ({ setAttribute() {}, add() {}, focus() {} }),
  };
  globalThis.Option = class {};
  try {
    const run = model('drop', 'rest_pen', 2.3);
    comparisonTable(host, 'drop', [run]);
    assert.equal(host.choice.value, 'peak_pen');
    host.choice.value = 'rest_pen';
    host.choice.onchange();
    comparisonTable(host, 'drop', [run, model('drop', 'rest_pen', 3.5)]);
    assert.equal(host.choice.value, 'rest_pen');
    assert.match(host.innerHTML, /Same-seed median/);
    assert.match(host.innerHTML, /2.3 mm/);
    assert.match(host.innerHTML, /<details open>/);
    comparisonTable(host, 'probe', [model('probe', 'probe_depth_ratio', 20, '%')]);
    assert.equal(host.choice.value, 'probe_depth_ratio');
  } finally {
    delete globalThis.document;
    delete globalThis.Option;
  }
});
