import test from 'node:test';
import assert from 'node:assert/strict';
import {chartChoices,chartDomain,observationAt,comparisonOptions,comparisonGroups,comparisonMetricRows,comparisonVideos,overlayChoices,clipTime,seekClip,frameAt,frameCount,frameTime} from '../src/simasset_review/static/comparison.mjs';

test('compared charts use a shared range including negative values and true zero',()=>{
  const a=[{t:0,v:0},{t:1,v:2},{t:2,v:null}],b=[{t:.5,v:-5},{t:4,v:20}];
  const domain=chartDomain([a,b],'v');
  assert.equal(domain.start,0);assert.equal(domain.end,4);
  assert(domain.min<-5);assert(domain.max>20);
  assert.deepEqual(chartDomain([a,b],'v'),chartDomain([b,a],'v'));
  assert.equal(chartDomain([[{t:0,v:null},{t:1,v:NaN}]],'v').hasValues,false);
});
test('shared cursor keeps missing observations and out-of-range periods empty',()=>{
  const points=[{t:0,v:0},{t:1,v:null},{t:2,v:3}];
  assert.deepEqual(observationAt(points,'v',0),{t:0,value:0});
  assert.deepEqual(observationAt(points,'v',.9),{t:1,value:null});
  assert.equal(observationAt(points,'v',3),null);
  assert.equal(observationAt(points,'v',-1),null);
  assert.equal(observationAt([],'v',0),null);
});
test('comparison preserves run identity and only pairs the same test type',()=>{
  const current={run_id:'a',asset:'cup',test_type:'probe',config:{condition:'decomposed'}};
  const runs=[
    {...current,condition:'decomposed'},
    {run_id:'b',asset:'bowl',test_type:'probe',condition:'decomposed',videos:1},
    {run_id:'c',asset:'cup',test_type:'incline',condition:'ramp45deg',videos:1},
    {run_id:'d',asset:'cup',test_type:'probe',condition:'single_hull',videos:1},
  ];
  assert.deepEqual(comparisonOptions(runs,current).map(r=>r.run_id),['d','b']);
  assert.equal(runs.length,4);
});
test('comparison keeps different protocol hashes and legacy runs apart',()=>{
  const current={run_id:'a',test_type:'incline',config:{common_hash:'AABBCCDD'}};
  const rows=['aabbccdd','aabbccde',null].map((common_hash,i)=>({run_id:String(i),test_type:'incline',common_hash}));
  assert.deepEqual(comparisonOptions(rows,current).map(r=>r.run_id),['0']);
  assert.deepEqual(comparisonOptions(rows,{...current,config:{}}).map(r=>r.run_id),['2']);
});
test('shared video seek uses clip seconds and clamps at each clip end',()=>{
  assert.equal(clipTime(.9,.733),.733);assert.equal(clipTime(.9,1.2),.9);
  assert.equal(clipTime(-1,1.2),0);assert.equal(clipTime(0,1.2),0);
  for(const duration of [0,NaN,Infinity])assert.equal(clipTime(.5,duration),null);
});
test('pad and probe graphs use their own observation channels',()=>{
  const series={points:[{t:0,z:4,max_pen:0}]};
  const keys=extra=>chartChoices(series,{points:extra}).map(c=>c.key);
  assert.deepEqual(keys([{t:0,pad_pen_mm:0}]),['pad_pen_mm','max_pen','z']);
  assert.deepEqual(keys([{t:0,depth_mm:null}]),['depth_mm','max_pen','z']);
  assert.deepEqual(keys([]),['max_pen','z']);
});

test('opening a recorded scene seeks its loaded video in clip seconds',()=>{
  const video={duration:NaN,currentTime:0};
  seekClip(video,1.25);
  assert.equal(video.currentTime,0);
  video.duration=3;
  seekClip(video,1.25);
  assert.equal(video.currentTime,1.25);
  seekClip(video,0);
  assert.equal(video.currentTime,0);
});

test('frame stepping lands in the middle of each 30 fps frame and stays inside the clip',()=>{
  const duration=34/30;
  assert.equal(frameCount(duration),34);
  assert.equal(frameCount(NaN),0);
  assert.equal(frameAt(0,duration),0);
  assert.equal(frameAt(duration,duration),33);
  // Seeking to a frame and reading it back gives the same frame.
  for(const f of [0,1,12,33])assert.equal(frameAt(frameTime(f,duration),duration),f);
  assert.equal(frameTime(-1,duration),frameTime(0,duration));
  assert.equal(frameTime(99,duration),frameTime(33,duration));
  assert.ok(frameTime(33,duration)<=duration);
  assert.equal(frameTime(0,NaN),null);
  assert.equal(frameAt(1,0),null);
});

test('comparison picker distinguishes matching, different and unrecorded conditions',()=>{
  const candidates=[{run_id:'a',condition:'base'},{run_id:'b',condition:'yaw90'},{run_id:'c'}];
  assert.deepEqual(comparisonGroups(candidates,{config:{condition:'base'}}).map(([key,runs])=>
    [key,runs.map(run=>run.run_id)]),[
    ['sameCondition',['a']],['differentCondition',['b']],['unknownCondition',['c']],
  ]);
  assert.deepEqual(comparisonGroups(candidates,{config:{}}),[['unknownCondition',candidates]]);
});

test('incline comparison rows keep zero, missing measurements and penetration units distinct',()=>{
  const metric=(metric_name,metric_value,unit='',valid=true)=>({metric_name,metric_value,unit,valid});
  const a={test_type:'incline',metrics:[
    metric('mode_match',0),metric('mu_k_eff',0,'',false),metric('peak_pen',.00256,'m'),
  ]};
  const b={test_type:'incline',metrics:[
    metric('mode_match',1,'bool'),metric('mu_k_eff',.378,'1'),metric('peak_pen',.00108,'m'),metric('slip_ratio',0),
  ]};
  const {featured,rest}=comparisonMetricRows([a,b]);
  assert.deepEqual(featured.slice(0,3).map(row=>[row.key,row.cells]),[
    ['mode_match',[{value:0,unit:''},{value:1,unit:''}]],
    ['mu_k_eff',[null,{value:.378,unit:''}]],
    ['peak_pen',[{value:2.56,unit:'mm'},{value:1.08,unit:'mm'}]],
  ]);
  assert.deepEqual(rest,[{key:'slip_ratio',label:'slip_ratio',cells:[null,{value:0,unit:''}]}]);
});

test('overlay uses both real series on a shared domain and keeps missing channels separate',()=>{
  const a={series:{points:[{t:0,max_pen:0},{t:1,max_pen:null}]},auxiliary:{points:[{t:0,depth_mm:3}]}};
  const b={series:{points:[{t:2,max_pen:4}]}};
  const choices=overlayChoices([a,b]);
  const penetration=choices.find(item=>item.key==='max_pen');
  assert.deepEqual(penetration.collections,[a.series.points,b.series.points]);
  assert.equal(penetration.domain.start,0);
  assert.equal(penetration.domain.end,2);
  assert.equal(choices.find(item=>item.key==='z').domain.hasValues,false);
  assert.deepEqual(choices.find(item=>item.key==='depth_mm').collections,[a.auxiliary.points,[]]);
});

test('shared video selector preserves alternate views and falls back for asymmetric or missing clips',()=>{
  const run=(...filenames)=>({artifacts:filenames.map(filename=>({filename,artifact_type:'video'}))});
  const visual='clip_visual.mp4', collision='clip_collision.mp4';
  const common=comparisonVideos([run(collision,visual),run(visual,collision)]);
  assert.deepEqual(common.shared.map(clip=>clip.filename),[visual,collision]);
  assert.equal(common.paired,true);
  assert.deepEqual(comparisonVideos([run(visual),run(visual,collision)]).shared,[]);
  assert.equal(comparisonVideos([run(visual),run()]).paired,false);
});

test('a review can only compare runs fixed to the active assignment',()=>{
  const base={run_id:'a',test_type:'incline',config:{common_hash:'x'}};
  const candidates=['b','other-round'].map(run_id=>({run_id,test_type:'incline',common_hash:'x'}));
  assert.deepEqual(comparisonOptions(candidates,base,[{run_id:'b'}]),[candidates[0]]);
  assert.deepEqual(comparisonOptions(candidates,base,[]),[]);
  assert.equal(comparisonOptions(candidates,base).length,2);
});
