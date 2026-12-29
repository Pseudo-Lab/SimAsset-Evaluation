import test from 'node:test';
import assert from 'node:assert/strict';
import { citations, compileNote, teamCitations } from '../src/simasset_review/static/meeting/decision-evidence.mjs';
import { formDraft } from '../src/simasset_review/static/meeting/discussion.mjs';
import { decisionSummary } from '../src/simasset_review/static/meeting/discussion-drawer.mjs';

const run = {
  run_id: 'run-1', seed: 7,
  artifacts: [
    { artifact_id: 'a', filename: 'clip_visual.mp4', channel: 'video', references: [{ seconds: 0 }, { seconds: 1 }] },
    { artifact_id: 'b', filename: 'meta.json', channel: null, references: [{ seconds: null }] },
  ],
};
const point = { run_id: 'run-1', artifact_id: 'a', seconds: 0 };
const shared = {
  runs: [run],
  opinions: [
    { reviewer_name: 'A', reviewer_id: 'a1', evidence_points: [point] },
    { reviewer_name: 'A', reviewer_id: 'a2', evidence_points: [{ ...point, seconds: 1 }] },
    { reviewer_name: 'B', reviewer_id: 'b', evidence_points: [{ ...point, artifact_id: 'b', seconds: null }] },
  ],
};
const label = () => 'pick';
const items = citations(shared, label);

test('Transfer only chosen evidence and retain the author, run, source time and exclusion explanation', () => {
  const draft = { text: 'Rationale', choices: new Map() };
  assert.equal(compileNote(draft, items).evidence, undefined);
  draft.choices.set(items[0].key, { action: 'adopt' });
  draft.choices.set(items[1].key, { action: 'exclude' });
  assert.ok(compileNote(draft, items).error);
  draft.choices.set(items[1].key, { action: 'exclude', reason: 'Different phase' });
  const result = compileNote(draft, items);
  assert.equal(result.error, '');
  assert.match(result.text, /채택 · A · pick · 시드 7 · run-1 · clip_visual.mp4 · 개인 기록 영상 0초/);
  assert.match(result.text, /제외 · .*1초 — Different phase/);
  assert.doesNotMatch(result.text, /meta.json/);
  const form = formDraft({ evidence_ids: ['b'] }, result.text, 'fail', result.evidence);
  assert.deepEqual(form.evidence_ids, ['a']);
  assert.deepEqual(form.evidence_points, [{ artifact_id: 'a', seconds: 0 }]);
  assert.throws(() => formDraft({}, result.text, '', result.evidence));
  assert.equal(shared.opinions[1].evidence_points[0].seconds, 1);
});

test('Conflicting times require review. Untimed files never gain a synthetic zero.', () => {
  const choices = new Map(items.map(({ key }) => [key, { action: 'adopt' }]));
  assert.ok(compileNote({ text: 'Rationale', choices }, items).error);
  choices.delete(items[1].key);
  const result = compileNote({ text: 'Rationale', choices }, items);
  assert.equal(result.error, '');
  assert.deepEqual(result.evidence.evidence_ids, ['a', 'b']);
  assert.deepEqual(result.evidence.evidence_points, [{ artifact_id: 'a', seconds: 0 }]);
});

test('Only exact individual references and separately recorded team times are shown', () => {
  const wrong = [{ run_id: 'other' }, { seconds: 5 }, { artifact_id: 'missing' }];
  const opinions = [{ reviewer_id: 'a1', reviewer_name: 'A', evidence_points: wrong.map((p) => ({ ...point, ...p })) }];
  assert.deepEqual(citations({ ...shared, opinions }, label), []);
  const team = { ...run.artifacts[0], ...point, seconds: 2.5 };
  const decision = { reviewer: 'C', details: { evidence: [team] } };
  const [record] = teamCitations(shared, decision, label);
  assert.equal(record.run, run);
  assert.equal(record.point.seconds, 2.5);
  assert.match(record.source, /팀 기록 영상 2.5초/);
  assert.match(items[0].source, /개인 기록 영상 0초/);
  assert.doesNotMatch(record.short, /run-1|clip_visual/);
  assert.match(record.details, /run-1 · clip_visual.mp4/);
});

test('Drawer shows the recorded team conclusion independently of a draft proposal', () => {
  const draft = { selection: 'pass', text: 'draft' };
  const decision = { outcome: 'fail', details: { memo: 'record', evidence: [point] } };
  assert.equal(decisionSummary(decision, draft, 0).text, 'record');
  assert.equal(decisionSummary(decision, draft, 0).code, 'fail');
  assert.equal(decisionSummary(decision, draft, 0).count, 1);
  assert.equal(decisionSummary(null, draft, 2).text, 'draft');
  assert.equal(decisionSummary(null, draft, 2).count, 2);
  assert.equal(decisionSummary(null, { text: '', selection: '' }, 0).status, '미확정');
});

test('team evidence cannot silently switch publication, file channel, condition or seed',()=>{
  const ref = {...point,channel:'video',seed:7};
  const decision = {reviewer:'C', details:{evidence:[ref]}};
  const entries=details=>teamCitations(shared,{...decision,details:{...decision.details,...details}},label);
  assert.equal(entries({}).length,1);
  for(const change of [{seed:0},{test_type:'drop'},{condition:'base'},{channel:'asset'},{filename:'other'}])
    assert.deepEqual(entries({evidence:[{...ref,...change}]}),[]);
  assert.deepEqual(entries({round_id:'different'}),[]);
  assert.deepEqual(entries({asset_hash:'different'}),[]);
});
