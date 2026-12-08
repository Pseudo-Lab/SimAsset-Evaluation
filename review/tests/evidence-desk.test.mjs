import {test} from 'node:test';
import assert from 'node:assert/strict';
import {pairedClips,canOverlay,citedMoments,pinnedBundle,nextAfterSave} from '../src/simasset_review/static/evidence-desk.mjs';

const visual={artifact_id:'a',filename:'clip_visual.mp4',artifact_type:'video',sha256:'abcd'};
const collision={artifact_id:'b',filename:'clip_collision.mp4',artifact_type:'video'};
const run={run_id:'run',variant_id:'asset',artifacts:[collision,visual]};
test('pair by canonical video name within one run regardless of order',()=>{
  assert.deepEqual(pairedClips(run),[visual,collision]);
  assert.equal(pairedClips({artifacts:[visual]}),null);
  assert.equal(pairedClips({artifacts:[visual,{...collision,artifact_type:'image'}]}),null);
});
test('overlay rejects unreadable clips, mismatched geometry and different durations',()=>{
  const v={videoWidth:1280,videoHeight:720,duration:3};
  assert.ok(canOverlay(v,v));
  for(const fields of [{videoHeight:640},{videoWidth:0},{duration:NaN},{duration:3.1},{error:{}}])
    assert.equal(canOverlay(v,{...v,...fields}),false);
});
test('fail closed on swapped, missing or changed evidence',()=>{
  assert.ok(pinnedBundle(run,'asset',{...run,artifacts:[visual,collision]}));
  for(const fields of [{variant_id:'other'},{run_id:'other'},{artifacts:[visual]},
    {artifacts:[collision,{...visual,sha256:'def'}]},{artifacts:[collision,{...visual,filename:'changed'}]}])
    assert.equal(pinnedBundle(run,'asset',{...run,...fields}),false);
});
test('preserve zero and separate simulation and video time references',()=>{
  const moments=citedMoments([{...run,artifacts:[{...visual,channel:'video',references:[{seconds:0}]},
    {channel:'timeseries',references:[{seconds:1.2}]},{...collision,references:[{seconds:2}]}]}]);
  assert.deepEqual(moments.map(m=>[m.file.channel,m.seconds]),[['video',0],['timeseries',1.2]]);
});
test('advance only after the current submission appears in the same round',()=>{
  const row={variant_id:'a',submitted:false};
  const round={round_id:'r',files:[row,{variant_id:'b',submitted:true}]};
  assert.equal(nextAfterSave(round,'r','b','pending'),row);
  for(const args of [['other','b','all'],['r','missing','all'],['r','b','submitted'],['r','a','pending']])
    assert.equal(nextAfterSave(round,...args),null);
  assert.equal(nextAfterSave({...round,files:round.files.slice(1)},'r','b','all'),null);
});
