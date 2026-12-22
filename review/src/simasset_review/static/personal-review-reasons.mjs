export const observationReasonLabels = {
  gap_blocked:'보이는 틈이 충돌 형상에서 막힘',
  mass_uncertain:'질량이 의심되지만 재질·내용물 미확인',
  parts_move_together:'따로 움직일 부품이 몸체와 함께 움직임',
  rotation_axis_deviation:'회전축 이탈이 큼',
  persistent_motion:'8초 안에 멈추지 않거나 계속 떨림',
  grip_slip_uncertain:'놓치지는 않았으나 집기 중 미끄러짐·원인 미확인',
  incline_motion_mismatch:'빗면 거동이 예상과 다르지만 계산 마찰은 설정값과 비슷함',
  other_observation:'기타 관찰',
};

export function personalReasonOptions(saved = []) {
  return [...new Set([...Object.keys(observationReasonLabels), ...saved])];
}

export function reasonEvidenceChoices(runs, reason) {
  return runs.filter(run => !reason.includes(':') ||
    `${run.test_type}:${run.condition || ''}` === reason);
}

export function reasonEvidenceChannel(run, artifact) {
  if (artifact.artifact_type === 'video') return 'video';
  if (artifact.artifact_type !== 'trajectory') return null;
  if (artifact.filename === 'timeseries.csv') return 'asset';
  return ['probe', 'pick'].includes(run.test_type) && artifact.filename === `timeseries_${run.test_type}.csv`
    ? run.test_type : null;
}

export function selectedReasonEvidence(reasons, rows) {
  return rows.filter(row => reasons.includes(row.reason) && row.run_id && row.artifact_id);
}
