import test from 'node:test';
import assert from 'node:assert/strict';
import {
  formDraft,
  noteKey,
  noteWithScene,
  togglePin,
} from '../src/simasset_review/static/meeting/discussion.mjs';
import { matchesSide, checkFiles } from '../src/simasset_review/static/meeting/side.mjs';
import { createHash } from 'node:crypto';

test('Select two opinions explicitly even if names match. No implicit replacement.', () => {
  const a = { reviewer_name: 'A' },
    b = { reviewer_name: 'A' },
    c = { reviewer_name: 'C' };
  const pair = togglePin(togglePin([], a), b);
  assert.deepEqual(togglePin(pair, c), pair);
  assert.equal(togglePin(pair, a)[0], b);
});
test('Draft transfer preserves evidence and requires explicit action, scope and text', () => {
  const row = { round_id: 'r', variant_id: 'v', asset_hash: 'h' };
  for (const k of Object.keys(row)) assert.notEqual(noteKey(row), noteKey({ ...row, [k]: 'changed' }));
  const original = { reason: 'old', evidence_ids: ['file'] };
  assert.deepEqual(formDraft(original, 'new', 'fail'), {
    ...original,
    reason: 'new',
    action: 'confirm',
    outcome: 'fail',
  });
  assert.equal(formDraft(original, 'more', 'continue').action, 'continue');
  assert.equal(original.reason, 'old');
  assert.throws(() => formDraft(original, ' ', 'pass'));
  assert.throws(() => formDraft(original, 'a'.repeat(5001), 'fail'));
  assert.throws(() => formDraft(original, 'ok', 'unrecognized'));
});
test('Scene text keeps zero, the actual channel and A/B times without double insertion', () => {
  const pair = [
    { slot: 'A', channel: 0, seconds: 0 },
    { slot: 'B', channel: 2, seconds: 1.5 },
  ];
  const memo = noteWithScene('reason', 'pick', pair);
  assert.equal(memo, 'reason\npick · A 외형 0.000초 / B 측면 1.500초');
  assert.equal(noteWithScene(memo, 'pick', pair), memo);
  assert.equal(noteWithScene(memo, 'pick', [{ seconds: null }]), memo);
});
test('Side view must match the selected run, both CSVs, visual video and local MP4', async () => {
  const h = 'a'.repeat(64);
  const artifacts = ['timeseries.csv', 'timeseries_pick.csv', 'clip_visual.mp4'].map((filename) => ({
    filename,
    sha256: h,
  }));
  const detail = {
    source_run_id: 'r',
    execution_status: 'completed',
    test_type: 'pick',
    asset: 'demo',
    asset_version: h,
    seed: 0,
    config: { condition: 'rg6', common_hash: 'abc' },
    raw_meta: { common_version: '4.0', scene_xml_sha256: h },
    engine_version: '4.0.1',
    source_status: 'ok',
    artifacts,
  };
  const media = new File(['0000ftypdemo'], 'clip_side.mp4');
  const sha = createHash('sha256')
    .update(new Uint8Array(await media.arrayBuffer()))
    .digest('hex');
  const manifest = {
    schema_version: 1,
    run_id: 'r',
    test: 'pick',
    asset_id: 'demo',
    asset_sha256: h,
    seed: 0,
    condition: 'rg6',
    common_hash: 'abc',
    common_version: '4.0',
    scene_xml_sha256: h,
    mujoco: '4.0.1',
    status: 'ok',
    fps: 60,
    files: { ...Object.fromEntries(artifacts.map((a) => [a.filename, a])), 'clip_side.mp4': { sha256: sha } },
  };
  const file = new File([JSON.stringify(manifest)], 'manifest.json');
  assert.equal((await checkFiles([file, media], detail)).fps, 60);
  for (const change of [
    { seed: 1 },
    { condition: 'other' },
    { common_hash: 'different' },
    { run_id: 'other' },
    { scene_xml_sha256: 'b'.repeat(64) },
  ])
    assert.equal(matchesSide({ ...manifest, ...change }, detail, sha), false);
  for (const { filename } of artifacts)
    assert.equal(
      matchesSide(manifest, { ...detail, artifacts: artifacts.filter((a) => a.filename !== filename) }, sha),
      false
    );
  await assert.rejects(checkFiles([file, new File(['0000ftypother'], 'clip_side.mp4')], detail));
});
