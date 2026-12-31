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

test('a missing seed, empty condition or contradictory run context cannot select an alternative',()=>{
  const a={test_type:'drop',run_id:'a',seed:0,condition:'base',common_hash:'p',engine:'mujoco'};
  const b={...a,run_id:'b',condition:'tilt30'};
  for(const change of [{condition:null},{common_hash:'q'},{engine:'isaac_sim'},{variant_id:'other'}])
    assert.deepEqual(alternatives([{...b,...change}],a),[]);
  for(const seed of [undefined,null,'0',NaN])
    assert.deepEqual(alternatives([{...b,seed}],{...a,seed}),[]);
});

test('a combined assignment compares the two slope directions with their original batch identities',()=>{
  const a={run_id:'a',test_type:'incline',condition:'base',seed:0,common_hash:'12345678',
    source_variant_id:'first',source_namespace:'isaac_sim-6.2.0-native-r1-20261231',
    isaac_batch:'isaac_sim-6.2.0-native-r1-20261231',protocol_version:'isaac-sim-incline-v4-adapter-1'};
  const b={...a,run_id:'b',condition:'yaw90',source_variant_id:'second',
    source_namespace:'isaac_sim-6.2.0-native-r1-20261228',isaac_batch:'isaac_sim-6.2.0-native-r1-20261228'};
  assert.deepEqual(alternatives([b],a),[b]);
  assert.deepEqual(alternatives([{...b,common_hash:'other'}],a),[]);
  assert.deepEqual(alternatives([{...b,source_namespace:'other'}],a),[]);
});
