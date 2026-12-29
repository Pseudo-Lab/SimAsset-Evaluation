import { resolveSharedScene, sharedSceneEntries, sharedSceneAddress } from '../shared-scenes.mjs';

export function samePublication(before, after) {
  return Boolean(
    after?.outcomes &&
      before.round_id === after.round_id &&
      before.asset_hash === after.asset_hash &&
      before.asset === after.asset &&
      ['opinions', 'outcomes', 'runs', 'scenes', 'reasons'].every(
        (key) => JSON.stringify(before[key]) === JSON.stringify(after[key])
      )
  );
}

export function videoMarks(shared, run) {
  return sharedSceneEntries(shared)
    .filter((entry) => entry.run.run_id === run.run_id)
    .map(({ reference, artifacts }) => ({
      run_id: run.run_id,
      kind: 'individual',
      seconds: reference.seconds,
      files: artifacts
        .filter(
          (a) =>
            a.channel === 'video' &&
            ['clip_visual.mp4', 'clip_collision.mp4'].includes(a.filename) &&
            a.references.some((r) => r.seconds === reference.seconds)
        )
        .map((a) => {
          const authors = (shared.opinions ?? []).filter(o => o.evidence_points?.some(p =>
            p.run_id === run.run_id && p.artifact_id === a.artifact_id && p.seconds === reference.seconds
          )).map(o => o.reviewer_name).filter(Boolean);
          return { id: a.artifact_id, video: true, ...(authors.length ? { authors } : {}) };
        }),
    }))
    .filter((scene) => scene.files.length && Number.isFinite(scene.seconds) && scene.seconds >= 0)
    .sort((a, b) => a.seconds - b.seconds);
}

export function namedMark(shared, opinion, point) {
  if (!shared.opinions?.includes(opinion) || !opinion.evidence_points?.includes(point)) return null;
  const run = shared.runs.find((r) => r.run_id === point.run_id);
  if (!run) return null;
  return (
    videoMarks(shared, run).find(
      (mark) => mark.seconds === point.seconds && mark.files.some((f) => f.id === point.artifact_id)
    ) ?? null
  );
}

// Both clips and the selected series must belong to this exact published run.
export function checkedRun(original, latest, variantId, run, detail) {
  if (
    !samePublication(original, latest) ||
    !run.artifacts.length ||
    detail?.run_id !== run.run_id ||
    !run.artifacts.every((file) =>
      resolveSharedScene(original, latest, sharedSceneAddress(run, file), detail, variantId)
    )
  )
    throw Error('실행 또는 공개 상태가 달라졌습니다.');
  if (detail.execution_status !== 'completed') return null;
  const clips = ['clip_visual.mp4', 'clip_collision.mp4'].map((filename) =>
    run.artifacts.find((a) => a.filename === filename && a.channel === 'video')
  );
  const rates = clips.map((file) => detail.artifacts.find((a) => a.artifact_id === file?.artifact_id)?.fps);
  return {
    id: run.run_id,
    test: run.test_type,
    v: clips[0]?.artifact_id,
    c: clips[1]?.artifact_id,
    rates,
    marks: videoMarks(latest, run),
  };
}

export function preferredRun(shared) {
  const runs = shared.runs;
  const count = (run) => new Set(videoMarks(shared, run).map((m) => m.seconds)).size;
  return runs.find((r) => count(r) > 1) ?? runs.find((r) => count(r) > 0) ?? runs[0];
}
