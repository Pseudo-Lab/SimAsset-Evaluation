import test from 'node:test';
import assert from 'node:assert/strict';
import {observationCounts,linkedReasons} from '../src/simasset_review/static/observation-filter.mjs';

test('counts reviewers once across verdicts and keeps legacy conditions separate',()=>{
  assert.deepEqual(observationCounts([
    {outcome:'pass',reasons:['gap_blocked','gap_blocked','drop:base']},
    {outcome:'fail',reasons:['mass_uncertain','gap_blocked']},{}
  ]),[['gap_blocked',2],['mass_uncertain',1]]);
});

test('a scene label requires exact run, file and timestamp including zero',()=>{
  const point={run_id:'a',artifact_id:'v',seconds:0};
  const item={reasons:['gap_blocked'],reason_evidence:[{...point,reason:'gap_blocked'}]};
  assert.deepEqual(linkedReasons(item,point),['gap_blocked']);
  for(const change of [{run_id:'b'},{artifact_id:'w'},{seconds:null},{seconds:1}])
    assert.deepEqual(linkedReasons(item,{...point,...change}),[]);
});
