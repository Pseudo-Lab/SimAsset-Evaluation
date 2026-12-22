import {test} from 'node:test';
import assert from 'node:assert/strict';
import {t} from '../src/simasset_review/static/i18n.mjs';
import {observationReasonLabels,personalReasonOptions,reasonEvidenceChoices,reasonEvidenceChannel,
  selectedReasonEvidence} from '../src/simasset_review/static/personal-review-reasons.mjs';

test('all eight observations have English names and old reason keys stay editable',()=>{
  assert.equal(Object.keys(observationReasonLabels).length,8);
  for(const label of Object.values(observationReasonLabels))assert.notEqual(t(label,{},'en'),label);
  assert.deepEqual(personalReasonOptions(['drop:base','gap_blocked']).slice(-2),['other_observation','drop:base']);
});

test('reason links keep distinct times for one run and retain the difference between zero and no time',()=>{
  const runs=[{run_id:'a',test_type:'drop',condition:'base'},{run_id:'b',test_type:'pick',condition:'RG6'}];
  assert.deepEqual(reasonEvidenceChoices(runs,'drop:base'),runs.slice(0,1));
  assert.deepEqual(reasonEvidenceChoices(runs,'gap_blocked'),runs);
  assert.equal(reasonEvidenceChannel(runs[0],{artifact_type:'trajectory',filename:'timeseries_pick.csv'}),null);
  const items=[
    {reason:'gap_blocked',run_id:'a',artifact_id:'f',seconds:0},
    {reason:'gap_blocked',run_id:'a',artifact_id:'f',seconds:null},
    {reason:'persistent_motion',run_id:'a',artifact_id:'f',seconds:1},
    {reason:'gap_blocked',run_id:'a',artifact_id:'',seconds:null},
  ];
  assert.deepEqual(selectedReasonEvidence(['gap_blocked'],items),items.slice(0,2));
});
