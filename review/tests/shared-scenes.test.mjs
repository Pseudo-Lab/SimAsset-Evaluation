import assert from 'node:assert/strict';
import {test} from 'node:test';
import {resolveSharedScene,seekSharedScene,sharedSceneAddress,sharedSceneEntries,SharedSceneRequest} from '../src/simasset_review/static/shared-scenes.mjs';

const clip = (id,filename,references=[])=>({artifact_id:id,filename,artifact_type:'video',channel:'video',references});
const visual=clip('visual','clip_visual.mp4',[{seconds:0,reasons:[]},{seconds:1.2,reasons:['drop:base']}]);
const collision=clip('collision','clip_collision.mp4');
const series={artifact_id:'series',filename:'timeseries.csv',artifact_type:'series',channel:'asset',
  references:[{seconds:null,reasons:[]}]};
const run={run_id:'run-1',test_type:'drop',condition:'base',seed:0,common_hash:'abcd',artifacts:[visual,collision,series]};
const publication={round_id:'round',asset_hash:'asset-hash',outcomes:{pass:2},runs:[run]};
const detail={run_id:run.run_id,variant_id:'variant',asset_version:'asset-hash',test_type:run.test_type,
  seed:run.seed,config:{condition:run.condition,common_hash:'ABCD'},artifacts:run.artifacts};
const resolve=(address,fresh=publication,stored=detail)=>resolveSharedScene(publication,fresh,address,stored,'variant');

const scenes=[
  {run_id:'run-1',seconds:1.2,reviews:3,artifact_ids:['visual','collision'],reasons:['drop:base']},
  {run_id:'run-1',seconds:0,reviews:1,artifact_ids:['visual'],reasons:[]},
  {run_id:'run-1',seconds:null,reviews:1,artifact_ids:['series'],reasons:[]},
];

test('the scene list follows the server scenes and distinguishes zero from an unrecorded time',()=>{
  const entries=sharedSceneEntries({runs:[run],scenes});
  assert.deepEqual(entries.map(entry=>[entry.artifacts.map(file=>file.artifact_id),entry.reviews]),
    [[['visual','collision'],3],[['visual'],1],[['series'],1]]);
  const addresses=entries.map(entry=>entry.address);
  assert.deepEqual(addresses.map(item=>[item.artifactId,item.seconds]),[['visual',1.2],['visual',0],['series',null]]);
  assert.deepEqual(sharedSceneEntries({runs:[run],scenes:[{...scenes[0],seconds:.75}]}),[]);
  assert.deepEqual(sharedSceneEntries({runs:[run]}),[]);
  addresses.unshift(addresses.splice(1,1)[0]);
  assert.equal(resolve(addresses[0]).seconds,0);
  assert.equal(resolve(addresses[2]).seconds,null);
  assert.equal(resolve(sharedSceneAddress(run,visual)).seconds,null);
  assert.equal(resolve({...addresses[0],seconds:.75}),null);
});

test('a companion is accepted only from the same fixed run and matching stored artifacts',()=>{
  const address=sharedSceneAddress(run,visual,visual.references[1]);
  assert.equal(resolve(address).artifact,visual);
  assert.equal(resolve(address).peer,collision);
  const noCompanion={...publication,runs:[{...run,artifacts:[visual,series]},
    {...run,run_id:'run-2',artifacts:[collision]}]};
  assert.equal(resolve(address,noCompanion).peer,undefined);
  assert.equal(resolve(address,publication,{...detail,artifacts:[visual,clip('new','clip_collision.mp4')]}).peer,undefined);
  assert.equal(resolve(sharedSceneAddress(run,series,series.references[0])).peer,undefined);
});

test('hold, replacement, a changed asset or protocol, and a same-name new file cannot resolve old citations',()=>{
  const address=sharedSceneAddress(run,visual,visual.references[0]);
  assert.equal(resolve(address,{round_id:'round',status:'awaiting_more'}),null);
  assert.equal(resolve(address,{...publication,status:'evidence_required',outcomes:undefined}),null);
  assert.equal(resolve(address,{...publication,round_id:'round-next'}),null);
  assert.equal(resolve(address,{...publication,asset_hash:'other'}),null);
  assert.equal(resolve(address,{...publication,runs:[{...run,common_hash:'changed'}]}),null);
  assert.equal(resolve(address,publication,{...detail,asset_version:'other'}),null);
  assert.equal(resolve(address,publication,{...detail,seed:1}),null);
  assert.equal(resolve(address,publication,{...detail,artifacts:[clip('new','clip_visual.mp4')]}),null);
});

test('scene positioning uses elapsed seconds per clip without substitution or an invented zero',()=>{
  const video={duration:2,currentTime:.4};
  assert.equal(seekSharedScene(video,null),'unrecorded');
  assert.equal(video.currentTime,.4);
  assert.equal(seekSharedScene(video,0),'positioned');
  assert.equal(video.currentTime,0);
  assert.equal(seekSharedScene(video,1.2),'positioned');
  assert.equal(video.currentTime,1.2);
  const shorter={duration:.9,currentTime:0};
  assert.equal(seekSharedScene(shorter,1.2),'unavailable');
  assert.equal(shorter.currentTime,0);
});

test('rapid selection and teardown invalidate earlier and pending requests',()=>{
  const requests=new SharedSceneRequest();
  const older=requests.begin();
  const newer=requests.begin();
  assert.equal(older.aborted,true);
  assert.equal(requests.owns(older),false);
  assert.equal(requests.owns(newer),true);
  requests.cancel();
  assert.equal(newer.aborted,true);
  assert.equal(requests.owns(newer),false);
});

test('a grouped publication resolves only the original file pinned to that run',()=>{
  const source={...run,source_variant_id:'second',source_namespace:'batch2',isaac_batch:'batch2'};
  const grouped={...publication,runs:[source]};
  const address=sharedSceneAddress(source,visual);
  const actual={...detail,variant_id:'second',source_namespace:'batch2',batch:'batch2'};
  const open=(fresh,stored)=>resolveSharedScene(grouped,fresh,address,stored,'variant');
  assert.equal(open(grouped,actual).artifact,visual);
  assert.equal(open(grouped,{...actual,variant_id:'variant'}),null);
  assert.equal(open(grouped,{...actual,source_namespace:'wrong'}),null);
  assert.equal(open({...grouped,runs:[{...source,source_variant_id:'wrong'}]},actual),null);
});
