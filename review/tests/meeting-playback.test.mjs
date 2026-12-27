import test from 'node:test';
import assert from 'node:assert/strict';
import { segmentLength, stepTime, teamMarks } from '../src/simasset_review/static/meeting/player.mjs';
import { metricCues } from '../src/simasset_review/static/meeting/plot.mjs';

test('Frame stepping uses the recorded rate and stays inside the clip', () => {
  assert.equal(stepTime(0, 1, 60, 1), 1.5 / 60);
  assert.equal(stepTime(1, 1, 24, 1), 23.5 / 24);
  assert.equal(stepTime(0, 1, 24, -1), 0.5 / 24);
  assert.equal(stepTime(0.5, 1, 25, -1), 11.5 / 25);
});

test('Unknown rates use a time increment with no assumed frame rate', () => {
  for (const fps of [undefined, null, 0, -1, NaN, Infinity]) {
    assert.equal(stepTime(0.5, 1, fps, 1), 0.6);
    assert.equal(stepTime(0.05, 1, fps, -1), 0);
    assert.equal(stepTime(0.99, 1, fps, 1), 1);
  }
});

test('Looping keeps the time offset and stops at the shorter span or clip end', () => {
  assert.equal(segmentLength([0, 3], [2, 4], [5, 5]), 1);
  assert.equal(segmentLength([0, 3], [2, 5], [5, 3.5]), 0.5);
  assert.equal(segmentLength([0, 3], [2, 3], [5, 5]), 0);
  assert.equal(segmentLength([0, 3], [2, 2.9], [5, 5]), 0);
  assert.equal(segmentLength([0, 3], [2, 3.01], [5, 5]), 0);
});

test('Extrema retain observed values, units and times, including zero and earliest ties', () => {
  const series = {
    columns: ['t', 'max_pen', 'pad_contacts', 'z'],
    units: ['s', 'mm', 'count', 'mm'],
    values: [
      [0, null, 0, null],
      [0.41, 15.11, null, null],
      [0.52, 15.11, 2, null],
      [0.55, 0, 2, null],
    ],
  };
  assert.deepEqual(
    metricCues(series, [1, 2, 3]).map(({ key, seconds, value, unit, kind }) => [
      key,
      seconds,
      value,
      unit,
      kind,
    ]),
    [
      ['max_pen', 0.41, 15.11, 'mm', 'max'],
      ['max_pen', 0.55, 0, 'mm', 'min'],
      ['pad_contacts', 0.52, 2, 'count', 'max'],
      ['pad_contacts', 0, 0, 'count', 'min'],
    ],
  );
  assert.deepEqual(metricCues({ ...series, units: ['s', 'm'] }, [1]), []);
});

test('Team markers require a matching run, video and timestamp', () => {
  const point = { run_id: 'r', artifact_id: 'v', seconds: 0, author: 'Reviewer' };
  const run = {
    id: 'r',
    v: 'v',
    c: 'c',
    teamMarks: [
      point,
      { ...point, run_id: 'other' },
      { ...point, artifact_id: 'asset' },
      { ...point, seconds: null },
    ],
  };
  assert.deepEqual(teamMarks(run), [
    {
      run_id: 'r',
      kind: 'team',
      seconds: 0,
      files: [{ id: 'v', video: true, authors: ['Reviewer'] }],
    },
  ]);
});
