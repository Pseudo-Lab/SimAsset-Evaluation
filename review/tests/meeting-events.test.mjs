import test from 'node:test';
import assert from 'node:assert/strict';
import { runEvents, eventStage, stageMarks } from '../src/simasset_review/static/meeting/events.mjs';

const metric = (metric_name, metric_value) => ({ metric_name, metric_value, valid: true, unit: 's' });
const byId = (events, id) => events.find((event) => event.id === id);

test('Pick uses recorded phase transitions and first pad contact instead of highest starting pose', () => {
  const events = runEvents('pick', {
    units: { t: 's', phase: 'index', grip_z_mm: 'mm', pad_contacts: 'count' },
    points: [
      { t: 0, phase: 0, grip_z_mm: 500, pad_contacts: 0 },
      { t: 0.1, phase: 1, grip_z_mm: 300, pad_contacts: 0 },
      { t: 0.2, phase: 2, grip_z_mm: 20, pad_contacts: 0 },
      { t: 0.3, phase: 2, grip_z_mm: 20, pad_contacts: 1 },
      { t: 0.4, phase: 3, grip_z_mm: 20, pad_contacts: 2 },
      { t: 0.5, phase: 3, grip_z_mm: 80, pad_contacts: 2 },
      { t: 0.6, phase: 4, grip_z_mm: 90, pad_contacts: 2 },
    ],
  });
  assert.equal(byId(events, 'contact').seconds, 0.3);
  assert.equal(byId(events, 'lift').seconds, 0.4);
  assert.equal(byId(events, 'lift_peak').seconds, 0.5);
  assert.equal(byId(events, 'release'), undefined);
  assert.equal(eventStage(events, 0.3), '닫기 +0.1 s');
  assert.equal(eventStage(events, 0.5), '들기 +0.1 s');
  assert.equal(eventStage(events, 0.8), '');
  assert.match(stageMarks(events, [{ seconds: 0.4, source: 'Reviewer', short: 'A' }])[0].short, /들기 0 s/);
});

test('Without recorded phases, an observed height increase after contact is an estimate', () => {
  const series = {
    columns: ['t', 'grip_z_mm', 'pad_contacts'],
    units: ['s', 'mm', 'count'],
    values: [
      [0, 100, 0],
      [1, 50, 1],
      [2, 40, 1],
      [3, 42, 1],
    ],
  };
  const events = runEvents('pick', series);
  assert.equal(byId(events, 'lift').estimated, true);
  assert.equal(byId(events, 'lift').seconds, 3);
  assert.match(eventStage(events, 3), /추정/);
  series.values[3][1] = 10;
  assert.equal(byId(runEvents('pick', series), 'lift'), undefined);
});

test('Probe preserves pre-release gaps and requires both positive depth and inside_opening', () => {
  const events = runEvents('probe', {
    units: { t: 's', depth_mm: 'mm', inside_opening: 'bool' },
    points: [
      { t: 0, depth_mm: null, inside_opening: null },
      { t: 1, depth_mm: -2, inside_opening: 1 },
      { t: 2, depth_mm: 1, inside_opening: 0 },
      { t: 3, depth_mm: 4, inside_opening: 1 },
    ],
  });
  assert.equal(byId(events, 'observed').seconds, 1);
  assert.equal(byId(events, 'entry').seconds, 3);
  assert.equal(eventStage(events, 0.5), '');
});

const asset = {
  units: { t: 's', z: 'mm', max_pen: 'mm' },
  points: [
    { t: 0, z: 300, max_pen: 0 },
    { t: 1, z: 5, max_pen: 0 },
    { t: 2, z: 3, max_pen: 1 },
    { t: 3, z: 6, max_pen: 0 },
    { t: 4, z: 3, max_pen: 0 },
  ],
};
test('Drop settles relative to first contact; settle and incline metrics are absolute', () => {
  const metrics = [metric('first_contact_s', 1), metric('settle_time_s', 2)];
  const drop = runEvents('drop', asset, metrics);
  assert.equal(byId(drop, 'contact').estimated, false);
  assert.equal(byId(drop, 'post_contact_high').seconds, 3);
  assert.equal(byId(drop, 'settled').seconds, 3);
  for (const test of ['settle', 'incline']) {
    assert.equal(byId(runEvents(test, asset, metrics), 'settled').seconds, 2);
  }
  const approximate = runEvents('drop', asset, [metric('settle_time_s', 2)]);
  assert.equal(byId(approximate, 'contact').estimated, true);
  assert.equal(byId(approximate, 'settled'), undefined);
});

test('Spin uses the recorded deviation time only when valid and inside the record', () => {
  const marker = metric('t_dev_10deg_s', 1);
  assert.equal(byId(runEvents('spin', asset, [marker]), 'axis_deviation').seconds, 1);
  for (const invalid of [{ valid: false }, { metric_value: 5 }, { unit: 'mm' }]) {
    assert.equal(byId(runEvents('spin', asset, [{ ...marker, ...invalid }]), 'axis_deviation'), undefined);
  }
  assert.deepEqual(runEvents('spin', { ...asset, units: { t: 'ms' } }), []);
  assert.deepEqual(runEvents('spin', { ...asset, points: [...asset.points].reverse() }), []);
});

test('loss of contact on lift is separate from intentional release', () => {
  const make = (phase) =>
    runEvents('pick', {
      units: { t: 's', phase: 'index', pad_contacts: 'count' },
      points: [
        { t: 0, phase: 2, pad_contacts: 2 },
        { t: 1, phase, pad_contacts: 0 },
      ],
    });
  assert.equal(byId(make(3), 'lost').seconds, 1);
  assert.equal(byId(make(6), 'lost'), undefined);
});
