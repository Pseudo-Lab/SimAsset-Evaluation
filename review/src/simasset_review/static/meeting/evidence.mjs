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
            a.channel === 'video' && a.artifact_type === 'video' &&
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
    new Set(run.artifacts.map(file => file.artifact_id)).size !== run.artifacts.length ||
    ['clip_visual.mp4','clip_collision.mp4'].some(name =>
      run.artifacts.filter(file => file.filename === name).length > 1) ||
    detail?.run_id !== run.run_id ||
    !run.artifacts.every((file) =>
      resolveSharedScene(original, latest, sharedSceneAddress(run, file), detail, variantId)
    )
  )
    throw Error('실행 또는 공개 상태가 달라졌습니다.');
  if (detail.execution_status !== 'completed') return null;
  const clips = ['clip_visual.mp4', 'clip_collision.mp4'].map((filename) =>
    run.artifacts.find((a) => a.filename === filename && a.channel === 'video' && a.artifact_type === 'video')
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
  const ready = runs.filter(r => !r.execution_status || r.execution_status === 'completed');
  const clip = (r, filename) => r.artifacts?.some(file => file.artifact_id &&
    file.artifact_type === 'video' && file.channel === 'video' && file.filename === filename);
  const playable = ready.filter(r => clip(r, 'clip_visual.mp4') &&
    (r.replay_kind || clip(r, 'clip_collision.mp4')));
  return ready.find((r) => count(r) > 1) ?? ready.find((r) => count(r) > 0) ??
    playable.find(r => r.seed === 0) ?? playable[0] ?? ready[0] ?? runs[0];
}

// An aggregate and its anchor must match the selected frozen run before driving
// playback or displaying distribution values. Check the anchor in both axes.
export function matchesCohort(data, run, variantId, hash) {
  const scope = data?.scope;
  if (data?.run_id !== run.run_id || !scope || scope.test_type !== run.test_type ||
      scope.condition !== run.condition || !Number.isSafeInteger(run.seed) || scope.seed !== run.seed ||
      (scope.common_hash ?? null) !== (run.common_hash ?? null)) return false;
  return [data.assets, data.seeds].every(axis => {
    const anchors = axis?.filter(row => row.run_id === run.run_id);
    return anchors?.length === 1 && anchors[0].variant_id === (run.source_variant_id ?? variantId) &&
      anchors[0].asset_version === hash && anchors[0].seed === run.seed;
  });
}
