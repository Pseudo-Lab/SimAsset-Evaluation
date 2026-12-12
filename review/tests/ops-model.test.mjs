import test from 'node:test';
import assert from 'node:assert/strict';
import {buildRound,defaultTargets,runChoices,spreadReviewers,roundState} from '../src/simasset_review/static/ops-model.mjs';

const run=(id,test,seed,hash='b0037f09')=>({run_id:id,test,seed,condition:'base',common_version:'4.0',common_hash:hash});
const candidates=[
  {variant_id:'v1',asset_hash:'a'.repeat(64),asset:'cup',runs:[run('r1','drop',0),run('r2','drop',1),run('r3','probe',0)]},
  {variant_id:'v2',asset_hash:'b'.repeat(64),asset:'herb_sim',runs:[run('r4','drop',0)]},
  {variant_id:'v3',asset_hash:'c'.repeat(64),asset:'herb_sim_json',runs:[run('r5','drop',0),run('r6','probe',0)]},
];

test('review targets skip a density _sim file when its _sim_json exists, as in the asset list',()=>{
  assert.deepEqual([...defaultTargets(candidates)].sort(),['v1','v3']);
  assert.deepEqual(runChoices(candidates),{tests:['drop','probe'],seeds:[0,1]});
});

test('reviewers are spread in turn so the load stays even, first one records',()=>{
  const out=spreadReviewers(5,['a','b','c'],2);
  assert.deepEqual(out,[['a','b'],['c','a'],['b','c'],['a','b'],['c','a']]);
  const load={};out.flat().forEach(r=>{load[r]=(load[r]||0)+1;});
  assert.deepEqual(load,{a:4,b:3,c:3});
  assert.deepEqual(spreadReviewers(2,['a'],3),[['a'],['a']]);
});

test('a round manifest pins only the chosen tests and seeds and matches the server schema',()=>{
  const built=buildRound({roundId:'v44-round-1',namespaces:['ns'],rubric:' r1 ',candidates,selected:new Set(['v1','v3']),
    tests:['drop'],seeds:[0],reviewers:['a','b','c'],perAsset:2});
  assert.deepEqual(built.problems,[]);
  assert.deepEqual(built.manifest,{schema_version:1,round_id:'v44-round-1',source_namespace:'ns',rubric_version:'r1',targets:[
    {variant_id:'v1',asset_hash:'a'.repeat(64),run_ids:['r1'],reviewers:['a','b'],recorder_id:'a'},
    {variant_id:'v3',asset_hash:'c'.repeat(64),run_ids:['r5'],reviewers:['c','a'],recorder_id:'c'},
  ]});
  assert.equal(built.runs,2);
  assert.deepEqual(built.load,{a:2,b:1,c:1});
});

test('problems block a bad round before it reaches the server',()=>{
  const mixed=[{...candidates[0],runs:[run('r1','drop',0),run('r2','drop',1,'ffffffff')]}];
  const built=buildRound({roundId:'Bad ID',namespaces:['ns'],rubric:'',candidates:mixed,selected:new Set(['v1']),
    tests:['drop'],seeds:[0,1],reviewers:['a'],perAsset:1});
  assert.deepEqual(built.problems.map(p=>p[0]),[
    '회차 ID는 영문 소문자·숫자로 시작하고 영문 소문자·숫자·-·_만 씁니다(64자 이하).','평가 기준 버전을 입력해주세요.','공통규약 기록이 섞인 에셋: {assets}']);
  assert.equal(built.warnings.length,1);
  const none=buildRound({roundId:'r',namespaces:['ns'],rubric:'x',candidates,selected:new Set(['v2']),tests:['probe'],seeds:[0],reviewers:['a','b'],perAsset:3});
  assert.deepEqual(none.problems.map(p=>p[0]),['에셋당 평가자 수는 1명 이상, 고른 평가자 수 이하로 정해주세요.','고른 검사·seed에 해당하는 실행이 없는 에셋: {assets}']);
  assert.deepEqual([{closed_at:null,publication_held:false},{closed_at:'t',publication_held:false},{closed_at:'t',publication_held:true}].map(roundState),['open','closed','held']);
});

test('a round over several batches lists them and warns about repeated assets',()=>{
  const two=[...candidates,{variant_id:'v4',asset_hash:'d'.repeat(64),asset:'cup',namespace:'ns2',runs:[run('r7','drop',0,'ffffffff')]}];
  const built=buildRound({roundId:'r',namespaces:['ns','ns2'],rubric:'x',candidates:two,selected:new Set(['v1','v4']),
    tests:['drop'],seeds:[0],reviewers:['a','b'],perAsset:2});
  assert.deepEqual(built.problems,[]);
  assert.deepEqual(built.manifest.source_namespace,['ns','ns2']);
  assert.deepEqual(built.warnings.map(w=>w[0]),['여러 실행 묶음에서 같은 이름의 에셋을 골랐습니다: {assets}','에셋마다 공통규약 기록이 다릅니다. 에셋끼리 비교할 때 주의해주세요.']);
  assert.equal(built.warnings[0][1].assets,'cup');
  const one=buildRound({roundId:'r',namespaces:['ns'],rubric:'x',candidates,selected:new Set(['v1']),tests:['drop'],seeds:[0],reviewers:['a','b'],perAsset:2});
  assert.equal(one.manifest.source_namespace,'ns');
  assert.deepEqual(one.warnings,[]);
});
