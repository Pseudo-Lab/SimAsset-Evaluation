import test from 'node:test';
import assert from 'node:assert/strict';
import {
  checkedRun,
  namedMark,
  samePublication,
  preferredRun,
  videoMarks,
} from '../src/simasset_review/static/meeting/evidence.mjs';
import { chartData, displayMetrics } from '../src/simasset_review/static/meeting/metrics.mjs';

function sample() {
  const file = {
    artifact_id: 'a',
    artifact_type: 'video',
    channel: 'video',
    filename: 'clip_visual.mp4',
    references: [{ seconds: 0 }, { seconds: 1 }, { seconds: null }],
  };
  const run = {
    run_id: 'r',
    test_type: 'pick',
    condition: 'example',
    seed: 0,
    common_hash: 'abc',
    artifacts: [file],
  };
  const detail = {
    ...run,
    variant_id: 'v',
    asset_version: 'hash',
    execution_status: 'completed',
    config: { condition: run.condition, common_hash: run.common_hash },
    artifacts: [{ ...file }],
  };
  const point = { run_id: 'r', artifact_id: 'a', seconds: 0 };
  const opinion = { evidence_points: [point] };
  const shared = {
    asset: 'sample',
    round_id: 'one',
    asset_hash: 'hash',
    opinions: [opinion],
    outcomes: { pass: 1 },
    runs: [{ ...run, run_id: 'other' }, run],
    scenes: file.references.map(({ seconds }) => ({ run_id: 'r', artifact_ids: ['a'], seconds })),
  };
  return { shared, run, detail, opinion, point };
}

test('Timed video marks preserve zero and prefer a run with two distinct times', () => {
  const { shared, run, detail } = sample();
  assert.equal(preferredRun(shared), run);
  assert.deepEqual(
    checkedRun(shared, structuredClone(shared), 'v', run, detail).marks.map((m) => m.seconds),
    [0, 1]
  );
  assert.deepEqual(videoMarks(shared, shared.runs[0]), []);
  run.artifacts[0].channel = 'pick';
  assert.deepEqual(videoMarks(shared, run), []);
});
test('Only explicit published video citations can be pinned to a reviewer', () => {
  const { shared, opinion, point } = sample();
  assert.equal(namedMark(shared, opinion, point).seconds, 0);
  assert.equal(namedMark(shared, { ...opinion }, point), null);
  assert.equal(namedMark(shared, opinion, { ...point }), null);
  for (const mismatch of [{ artifact_id: 'b' }, { run_id: 'other' }, { seconds: 2 }, { seconds: null }]) {
    const wrong = { ...point, ...mismatch };
    opinion.evidence_points = [wrong];
    assert.equal(namedMark(shared, opinion, wrong), null);
  }
});
test('Reopening or replacing a publication invalidates the old comparison', () => {
  const { shared } = sample();
  for (const change of [
    { round_id: 'two' },
    { asset_hash: 'changed' },
    { asset: 'other' },
    { outcomes: null },
    { opinions: [] },
    { scenes: [] },
  ]) {
    assert.equal(samePublication(shared, { ...shared, ...change }), false);
  }
});
test('A skipped run cannot show media and mismatched identifiers or files are rejected', () => {
  const { shared, run, detail } = sample();
  const verify = (change) => checkedRun(shared, shared, 'v', run, { ...detail, ...change });
  assert.equal(verify({ execution_status: 'skipped' }), null);
  for (const change of [
    { variant_id: 'different' },
    { seed: 1 },
    { run_id: 'other' },
    { asset_version: 'other' },
    { config: { ...detail.config, common_hash: 'different' } },
    { config: { ...detail.config, condition: 'other' } },
    { artifacts: [{ ...detail.artifacts[0], filename: 'another.mp4' }] },
  ]) {
    assert.throws(() => verify(change));
  }
});
test('Do not convert absent measurements into zeros or draw a trace with wrong units or reversed time', () => {
  const units = { t: 's', grip_z_mm: 'mm', pad_contacts: 'count', pad_pen_mm: 'mm' };
  const row = { t: 0, grip_z_mm: 0, pad_contacts: 0, pad_pen_mm: null };
  const points = [row];
  assert.deepEqual(chartData('pick', { units, points }).values, [[0, 0, 0, null]]);
  assert.throws(() => chartData('pick', { units: { ...units, grip_z_mm: 'm' }, points }));
  assert.throws(() => chartData('pick', { units, points: [{ ...row, t: 1 }, row] }));
  assert.deepEqual(
    displayMetrics('incline', [{ metric_name: 'mode_match', valid: true, metric_value: 0, unit: '1' }]).map(
      (m) => m.value
    ),
    [0, null]
  );
});

test('published joint labels use the matching hash, retain zero and leave source rows unchanged', async () => {
  const {publishedCondition} = await import('../src/simasset_review/static/execution-labels.mjs');
  const hash = '8a806b95d8bd4043372a227b00f0ab1c07608ef7678bbf0f12d5849640860435';
  const row = Object.freeze({test_type:'joint',condition:'rail_high_contact',
    joint_target:{joint:'rail',side:'high',unit:'mm',start:0,goal:0}});
  assert.equal(publishedCondition(row,{asset_hash:hash},'ko'),'서랍 닫힌 위치 유지 · 충돌 켬');
  assert.equal(publishedCondition({...row,asset_version:'other'},{asset_hash:hash},'ko'),'rail · 위치 유지 · 충돌 켬');
  assert.equal(publishedCondition(row,{asset_hash:'unknown'},'ko'),'rail · 위치 유지 · 충돌 켬');
  assert.equal(publishedCondition({...row,joint_target:undefined},{},'ko'),'rail 상한 · 충돌 켬');
  assert.equal(row.asset_version,undefined);
});

test('a fallback preview needs actual video files, and duplicate references cannot select media', () => {
  const {shared, run, detail} = sample();
  shared.scenes=[];
  const pair={...run,run_id:'pair',artifacts:[...run.artifacts,
    {...run.artifacts[0],filename:'clip_collision.mp4',artifact_id:'c'}]};
  shared.runs.push(pair);
  assert.equal(preferredRun(shared),pair);
  run.artifacts.push({...run.artifacts[0]});
  assert.throws(()=>checkedRun(shared,shared,'v',run,detail));
});

test('cohort values must match the selected asset, test, condition, hash and seed on both axes',async()=>{
  const {matchesCohort}=await import('../src/simasset_review/static/meeting/evidence.mjs');
  const {run}=sample();
  const anchor={run_id:'r',variant_id:'v',asset_version:'hash',seed:0};
  const data={run_id:'r',scope:{...run},seeds:[anchor],assets:[anchor]};
  const check=input=>matchesCohort(input,run,'v','hash');
  assert.equal(check(data),true);
  for(const override of [{seed:null},{test_type:'drop'},{condition:'other'},{common_hash:'different'}])
    assert.equal(check({...data,scope:{...run,...override}}),false);
  for(const axis of ['assets','seeds']){
    assert.equal(check({...data,[axis]:[anchor,anchor]}),false);
    assert.equal(check({...data,[axis]:[{...anchor,asset_version:'other'}]}),false);
  }
});
