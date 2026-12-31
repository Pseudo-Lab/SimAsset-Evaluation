import assert from 'node:assert/strict';
import test from 'node:test';
import { artifactKind, evidenceFor, matchesEvidence, parseTimeseries, sampleAt, timeKey, videoTime } from '../src/simasset_review/static/cases/evidence.mjs';
import { name } from '../src/simasset_review/static/meeting/ui.mjs';

test('the meeting and search screens share asset labels', () => {
  assert.equal(name({ asset: 'palatial_d00048-bottle-container' }), '병 모양 용기');
  assert.equal(name({ asset: 'libero_simple_rack_sim' }), '선반');
  assert.equal(name({ asset: 'palatial_000256-test' }), '주황색 호이스트');
});

test('a reference must match the exact recording and run', () => {
  const file = { artifact_id: 'a', filename: 'clip_visual.mp4', artifact_type: 'video' };
  const run = { run_id: 'a', artifacts: [file], condition: 'rg6', seed: 0 };
  const detail = { s: { runs: [run, { run_id: 'b', artifacts: [] }] } };
  const ref = { artifact_id: 'a', run_id: 'a', seconds: 0 };
  const refs = [ref, ...[{ run_id: 'b' }, { seed: 1 }, { condition: 'rhp' }, { artifact_id: 'b' },
    { filename: 'clip_collision.mp4' }].map(delta => ({ ...ref, ...delta }))];
  const [first, ...invalid] = evidenceFor(detail, refs);
  assert.equal(first.kind, 'visual');
  assert.ok(invalid.every(e => !e.kind && !e.file));
  assert.notEqual(timeKey(ref), timeKey({ ...ref, seconds: null }));
  assert.equal(artifactKind({ filename: 'plot.png' }), 'image');
});

test('zero, missing times, rounded ends and invalid points are distinct', () => {
  assert.equal(videoTime(0, 1), 'valid');
  assert.equal(videoTime(null, 1), 'untimed');
  assert.equal(videoTime(0, NaN), 'pending');
  assert.equal(videoTime(4.967, 4.966667), 'edge');
  assert.equal(videoTime(13.505, 9.85), 'outside');
  assert.equal(videoTime(12.162, 10.383333), 'outside');
});

test('only exact time series samples are marked and missing metrics stay missing', () => {
  const { rows } = parseTimeseries('t,value\n7.070,0\n7.090,\n');
  assert.deepEqual(sampleAt(rows, 7.07), [7.07, 0]);
  assert.deepEqual(sampleAt(rows, 7.09), [7.09, null]);
  assert.equal(sampleAt(rows, 7.08), null);
  assert.throws(() => parseTimeseries('t,value\n2,0\n1,0'));
  assert.throws(() => parseTimeseries('t,value,value\n1,3,3'));
});

test('a team citation from a different run or invalid time cannot override a filtered result', () => {
  const evidence = { kind: 'visual', owner: 'team', run: { run_id: 'r1' },
    file: {duration: 2.0}, point: {seconds: 0} };
  const selected = {run_ids: ['r1']};
  assert.equal(matchesEvidence(evidence, {run_ids: ['r2']}, 'visual', false), false);
  assert.equal(matchesEvidence(evidence, selected, 'collision', false), false);
  assert.equal(matchesEvidence(evidence, selected, 'visual', true), true);
  evidence.point.seconds = 2;
  assert.equal(matchesEvidence(evidence, selected, 'visual', true), false);
  assert.equal(matchesEvidence(evidence, selected, 'visual', false), true);
});

test('video scope includes video channels and a direct search requires the matching file', () => {
  const file = { duration: 4.0 };
  const run = { run_id: 'shared' };
  const collision = { kind: 'collision', run, file, point: { artifact_id: 'chosen', seconds: null } };
  const visual = { kind: 'visual', run, file, point: { artifact_id: 'same-run', seconds: 0 } };
  const image = { kind: 'image', run, file, point: { artifact_id: 'still', seconds: null } };
  const match = { run_ids: ['shared'], cited_artifact_ids: ['chosen'] };
  assert.equal(matchesEvidence(collision, match, 'video', false, true), true);
  assert.equal(matchesEvidence(visual, match, 'video', false, true), false);
  assert.equal(matchesEvidence(visual, match, 'video', false), true);
  assert.equal(matchesEvidence(image, match, 'video', false), false);
});

test('case comparison never pairs different tests, missing seeds or a different joint target',async()=>{
  const {comparableEvidence}=await import('../src/simasset_review/static/cases/evidence.mjs');
  const run={test_type:'joint',run_id:'a',condition:'rail_low',seed:0,status:'completed',
    joint_target:{joint:'rail',side:'low',unit:'mm',start:0,goal:-200}};
  const a={kind:'visual',run};
  const b={kind:'visual',run:{...run,run_id:'b',condition:'rail_low_contact'}};
  assert.equal(comparableEvidence(a,b),true);
  for(const change of [{seed:1},{test_type:'drop'},{status:'skipped'},{source_status:'diverged'},
    {condition:'rail_high'},{joint_target:{...run.joint_target,goal:-100}}])
    assert.equal(comparableEvidence(a,{...b,run:{...b.run,...change}}),false);
  assert.equal(comparableEvidence({kind:'visual',run:{...run,seed:null}},{kind:'collision',run:{...run,seed:null}}),false);
  assert.equal(sampleAt([[0,1],[0,2]],0),null);
});
