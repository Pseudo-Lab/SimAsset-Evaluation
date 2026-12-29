// Reasons are the rubrics the server sends with a round; no rubric is named in this code.
export const otherReason='other_observation';
const names=new Map();

export function useRubrics(rubrics=[]) {
  names.clear();
  for(const rubric of rubrics)names.set(rubric.rubric_id,rubric.name);
  if(rubrics.length)names.set(otherReason,'기타');
}
export const reasonName=reason=>names.get(reason);

// [category, [{id,name,criterion}]] for the form. Reasons saved before the rubric keep their own group.
export function reasonGroups(rubrics, saved=[]) {
  const groups=new Map();
  for(const {rubric_id,category,name,criterion} of rubrics)
    groups.set(category,[...(groups.get(category)||[]),{id:rubric_id,name,criterion}]);
  groups.set('기타',[{id:otherReason,name:'기타 (메모에 적기)'}]);
  const known=new Set([...rubrics.map(rubric=>rubric.rubric_id),otherReason]);
  const old=saved.filter(reason=>!known.has(reason)).map(id=>({id}));
  if(old.length)groups.set('이전 사유',old);
  return [...groups];
}

// Rubrics to offer for a paused scene: the ones checked in this test come first.
export function sceneReasons(rubrics, testType) {
  const near=rubrics.filter(rubric=>rubric.test_types?.includes(testType));
  return {near,far:rubrics.filter(rubric=>!near.includes(rubric))};
}

// The first reason is the main one, so keep the reviewer's order and add new choices last.
export function orderReasons(order, checked) {
  return [...order.filter(reason=>checked.includes(reason)),...checked.filter(reason=>!order.includes(reason))];
}

export function reasonEvidenceChoices(runs, reason) {
  return runs.filter(run => !reason.includes(':') ||
    `${run.test_type}:${run.condition || ''}` === reason);
}

export function reasonEvidenceChannel(run, artifact) {
  if (artifact.artifact_type === 'video') return 'video';
  if (artifact.artifact_type !== 'trajectory') return null;
  if (artifact.filename === 'soft_steps.csv' && ['surface','volume'].includes(run.extra_kind)) return 'soft';
  if (artifact.filename === 'timeseries.csv') return 'asset';
  return ['probe', 'pick'].includes(run.test_type) && artifact.filename === `timeseries_${run.test_type}.csv`
    ? run.test_type : null;
}

export function selectedReasonEvidence(reasons, rows) {
  return rows.filter(row => reasons.includes(row.reason) && row.run_id && row.artifact_id);
}
