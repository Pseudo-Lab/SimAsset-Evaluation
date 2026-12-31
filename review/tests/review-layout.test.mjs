import test from 'node:test';
import assert from 'node:assert/strict';
import {shortName} from '../src/simasset_review/static/review-layout.mjs';
import {assetRows,filterRuns} from '../src/simasset_review/static/view-model.mjs';

const raw='palatial_d00048-bottle-container-591d14';
test('short names use the shared dictionary and keep variant identifiers',()=>{
  assert.equal(shortName('D00048'),'병 모양 용기 · D00048');
  assert.equal(shortName('D99999'),'D99999');
  assert.equal(shortName(raw),'병 모양 용기 · D00048');
  assert.equal(shortName(raw+'_sim_json'),'병 모양 용기 · D00048_sim_json');
  assert.equal(shortName('custom_object'),'custom_object');
});
test('asset aliases and raw identifiers locate the same record without changing its identity',()=>{
  const run={asset:raw,variant_id:'v',run_id:'r',test_type:'drop',condition:'base'};
  for(const search of ['내 병',raw]){
    const filters={search,displayName:()=>'내 병'};
    assert.equal(assetRows([run],new Map(),filters)[0].asset,raw);
    assert.equal(filterRuns([run],filters)[0],run);
  }
});

import {firstClip,videoContext} from '../src/simasset_review/static/view-model.mjs';
test('preview uses an available base-pose video and skips failures and non-targets',()=>{
  const base={seed:0,condition:'base',test_type:'settle',execution_status:'completed',videos:2};
  const drop={...base,test_type:'drop'};
  assert.equal(firstClip([drop,{...base,seed:1},base]),base);
  assert.equal(firstClip([{...base,videos:0},{...base,execution_status:'skipped'},drop]),drop);
  assert.equal(firstClip([{...base,execution_status:'error'}]),undefined);
});
test('a different seed must have the same asset, condition, protocol, batch and engine',()=>{
  const base={variant_id:'a',seed:0,condition:'base',test_type:'settle',execution_status:'completed',
    engine:'mujoco',batch:'one',common_hash:'hash',videos:1};
  const noVideo={...base,seed:1,videos:0};
  for(const field of ['variant_id','condition','test_type','engine','engine_version','engine_variant','batch','common_hash','source_namespace','protocol_version']){
    assert.equal(videoContext(noVideo,[{...base,[field]:'other'}]).kind,'missing');
  }
  assert.equal(videoContext(noVideo,[base]).alternate,base);
  for(const state of ['skipped','error'])assert.equal(videoContext({...noVideo,execution_status:state},[base]).kind,state);
});

import {inspectionGroups,inspectionValue} from '../src/simasset_review/static/view-model.mjs';
test('inspection tabs retain each engine and tests without footage',()=>{
  const r={run_id:'one',seed:0,test_type:'settle',videos:1,execution_status:'completed',engine:'mujoco'};
  const empty={...r,test_type:'probe',videos:0,execution_status:'skipped'};
  const groups=inspectionGroups([empty,r,{...r,run_id:'two',engine:'isaacsim'}]);
  assert.equal(groups[0].options.length,2);
  assert.equal(groups[1].selected,empty);
  assert.deepEqual(inspectionGroups([]),[]);
});
test('readable metric labels keep zero, null and tiny measurements distinct',()=>{
  assert.deepEqual([0,null,6.98e-8,0.001,-1].map(value=>inspectionValue({value})),['0','—','0.001 미만','0.001','-1']);
  assert.equal(inspectionValue({key:'settle_class',value:'still'}),'정지 상태');
});

test('shared names cover coded assets while preserving the variant suffix',()=>{
  assert.equal(shortName('palatial_000076-tool-6e1b51_sim'),'도구 · 000076_sim');
  assert.equal(shortName('D00793'),'숟가락 세트 · D00793');
  assert.equal(shortName('D00048_sim_json'),'병 모양 용기 · D00048_sim_json');
  assert.equal(shortName('other_d00048-file'),'other_d00048-file');
});

test('inspection keeps a seed without video alongside a recorded seed',()=>{
  const clip={run_id:'a',test_type:'drop',seed:0,videos:1,execution_status:'completed'};
  const other={...clip,run_id:'b',seed:1,videos:0};
  const [group]=inspectionGroups([other,clip]);
  assert.deepEqual(group.options,[other,clip]);
  assert.equal(group.selected,clip);
});

test('an alias supplements the Korean name, and duplicate local aliases are never guessed',async t=>{
  const old=globalThis.localStorage;
  t.after(()=>{if(old===undefined)delete globalThis.localStorage;else globalThis.localStorage=old;});
  globalThis.localStorage={getItem:()=>JSON.stringify([[raw,'내 병'],['one','공통'],['two','공통']])};
  const {displayName,exactAlias}=await import('../src/simasset_review/static/review-layout.mjs?test-alias');
  assert.equal(exactAlias('내병'.normalize('NFD')),raw);
  assert.equal(exactAlias('공통'),null);
  assert.equal(exactAlias('내'),null);
  const run={asset:raw,run_id:'r',variant_id:'v'};
  for(const search of ['병모양용기',raw,'내 병']){
    const options={displayName,search};
    assert.equal(filterRuns([run],options)[0],run);
    assert.equal(assetRows([run],new Map(),options)[0].asset,raw);
  }
});
