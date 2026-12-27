import { test } from 'node:test';
import assert from 'node:assert/strict';
import { alternatives, matchingEvents, repetition } from '../src/simasset_review/static/meeting/runs.mjs';
test('only pair alternative conditions for same test and seed', () => {
  const a = { run_id: 'a', test_type: 'pick', condition: 'rg6', seed: 0 },
    b = { ...a, run_id: 'b', condition: 'rhp12' };
  assert.deepEqual(
    alternatives([a, b, { ...b, seed: 1 }, { ...b, test_type: 'drop' }, { ...b, condition: 'rg6' }], a),
    [b],
  );
});
test('failure is valid, skipped and missing successes are outside the denominator', () => {
  const row = (value, status = 'ok') => ({
    metrics: { success: { status, value } },
    fail_code: 'F4',
    fail_phase: 'lift',
  });
  const stats = repetition({ seeds: [row(0), row(1), row(null, 'missing'), row(0, 'skipped')] }, 'success');
  assert.equal(stats.count, 2);
  assert.equal(stats.yes, 1);
  assert.equal(stats.phases.get('F4 lift'), 1);
});
test('align event IDs across unequal timestamps without making up missing phases', () => {
  const a = { id: 'lift', seconds: 0 },
    b = { id: 'lift', seconds: 3 };
  assert.deepEqual(
    matchingEvents([a, { id: 'contact', seconds: 1 }], [b, { id: 'contact', seconds: null }]),
    [[a, b]],
  );
});
