import test from 'node:test';
import assert from 'node:assert/strict';
import { segmentLength, stepTime, teamMarks } from '../src/simasset_review/static/meeting/player.mjs';
import { evidenceCues, metricCues } from '../src/simasset_review/static/meeting/plot.mjs';
import {
  sampleSummary,
  sampleLabel,
  timeOffset,
  peakDelta,
} from '../src/simasset_review/static/meeting/sample-summary.mjs';
import { insetCrop, pictureRect, picturePoint } from '../src/simasset_review/static/meeting/inset.mjs';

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

test('The positive span containing the first peak ends at the last observed positive sample', () => {
  for (const key of ['max_pen', 'pad_pen_mm', 'pad_contacts', 'depth_mm']) {
    const series = {
      columns: ['t', key],
      units: ['s', key === 'pad_contacts' ? 'count' : 'mm'],
      values: [
        [0, 0],
        [0.3, 1],
        [0.42, 2],
        [0.6, 1],
        [0.7, null],
        [0.8, 2],
        [1, 0],
      ],
    };
    const result = sampleSummary(series, 1);
    assert.equal(result.intervals, 2);
    assert.deepEqual(result.peakSpan, { start: 0.3, end: 0.6, samples: 3 });
    assert.deepEqual(result.end, { seconds: 1, value: 0 });
    assert.match(sampleLabel(series, 1), /0\.3–0\.6 s \(0\.3 s\)/);
    series.values = [
      [0, 0],
      [0.1, 1],
      [0.2, null],
    ];
    assert.deepEqual(sampleSummary(series, 1).end, { seconds: 0.2, value: null });
    assert.match(sampleLabel(series, 1), /단일 시점 0\.1 s/);
    assert.match(sampleLabel(series, 1), /— @ 0\.2 s/);
  }
});

test('Height measurements show the last value without inventing a contact threshold', () => {
  for (const key of ['z', 'grip_z_mm', 'ball_z_mm']) {
    const series = {
      columns: ['t', key],
      units: ['s', 'mm'],
      values: [
        [0, 10],
        [0.5, -1],
      ],
    };
    assert.equal(sampleSummary(series, 1).peakSpan, null);
    assert.equal(sampleLabel(series, 1), '끝 -1 mm @ 0.5 s');
    series.values = [[0, null]];
    assert.equal(sampleLabel(series, 1), '');
  }
});

test('Evidence offsets retain the sign, zero and the selected height channel', () => {
  assert.equal(timeOffset(0.917, 0.46), '+0.457 s');
  assert.equal(timeOffset(0.46, 0.917), '−0.457 s');
  assert.equal(timeOffset(0, 0), '0 s');
  const cues = metricCues(
    {
      columns: ['t', 'z', 'grip_z_mm'],
      units: ['s', 'mm', 'mm'],
      values: [
        [0, 3, 1],
        [1, 1, 4],
      ],
    },
    [1, 2],
  );
  assert.match(peakDelta(cues, 0.5, 'grip_z_mm'), /−0\.5 s$/);
  assert.match(peakDelta(cues, 0.5, 'z'), /\+0\.5 s$/);
  assert.equal(peakDelta(cues, 0.5, 'missing'), '');
});

test('Inset selection excludes letterboxing and crops within the source at each edge', () => {
  const box = { left: 10, top: 10, width: 320, height: 240 };
  const rect = pictureRect(box, 1920, 1080);
  assert.deepEqual(rect, { left: 10, top: 40, width: 320, height: 180 });
  assert.equal(picturePoint(rect, 10, 39), null);
  assert.deepEqual(picturePoint(rect, 170, 130), { u: 0.5, v: 0.5 });
  assert.equal(pictureRect(box, 0, 0), null);
  assert.deepEqual(insetCrop({ u: 0, v: 0 }, 800, 600, 100, 80, 0.5), { x: 0, y: 0, w: 50, h: 40 });
  assert.deepEqual(insetCrop({ u: 1, v: 1 }, 800, 600, 100, 80, 0.5), { x: 750, y: 560, w: 50, h: 40 });
});

test('drop uses contact events instead of a release-height maximum and keeps trace bounds', () => {
  const series = { columns:['t','z','max_pen'], units:['s','mm','mm'], values:[[0,150,0],[0.5,10,1],[1,30,0]] };
  const raw = metricCues(series, [1,2]);
  const cues = evidenceCues(raw, 'drop');
  assert.equal(peakDelta(cues, 0.5, 'z'), '');
  assert.equal(cues.find(c => c.key === 'z').kind, 'min');
  assert.equal(cues.find(c => c.key === 'max_pen' && c.kind === 'max').seconds, 0.5);
  assert.equal(raw.find(c => c.kind === 'max' && c.key === 'z').value, 150);
  assert.deepEqual(evidenceCues(raw, 'settle'), raw);
});
