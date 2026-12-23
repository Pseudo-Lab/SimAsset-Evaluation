import test from 'node:test';
import assert from 'node:assert/strict';
import {useRubrics} from '../src/simasset_review/static/personal-review-reasons.mjs';
import {observationCounts,linkedReasons} from '../src/simasset_review/static/observation-filter.mjs';

test('counts reviewers once across verdicts and keeps legacy conditions separate',()=>{
  useRubrics([{rubric_id:'gap_filled',name:'빈 공간 막힘'},{rubric_id:'mass_only',name:'질량 판단 유보'}]);
  assert.deepEqual(observationCounts([
    {outcome:'pass',reasons:['gap_filled','gap_filled','drop:base']},
    {outcome:'fail',reasons:['mass_only','gap_filled']},{}
  ]),[['gap_filled',2],['mass_only',1]]);
});

test('a scene label requires exact run, file and timestamp including zero',()=>{
  const point={run_id:'a',artifact_id:'v',seconds:0};
  const item={reasons:['gap_filled'],reason_evidence:[{...point,reason:'gap_filled'}]};
  assert.deepEqual(linkedReasons(item,point),['gap_filled']);
  for(const change of [{run_id:'b'},{artifact_id:'w'},{seconds:null},{seconds:1}])
    assert.deepEqual(linkedReasons(item,{...point,...change}),[]);
});
