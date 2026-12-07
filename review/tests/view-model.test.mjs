import test from 'node:test';
import assert from 'node:assert/strict';
import {filterRuns,assetRows,seriesSegments,keyMetrics,format} from '../src/simasset_review/static/view-model.mjs';

test('execution success never implies human approval and skipped is not an error',()=>{
  const runs=[
    {run_id:'a',asset:'cup',test_type:'probe',condition:'decomposed',execution_status:'completed',judgments:0},
    {run_id:'b',asset:'cylinder',test_type:'probe',execution_status:'skipped',judgments:0},
    {run_id:'c',asset:'invalid',test_type:'incline',execution_status:'error',judgments:1},
  ];
  assert.deepEqual(filterRuns(runs,{queue:'unreviewed'}).map(r=>r.run_id),['a','b']);
  assert.deepEqual(filterRuns(runs,{queue:'error'}).map(r=>r.run_id),['c']);
  assert.deepEqual(filterRuns(runs,{search:'볼록 분해',test:'probe'}).map(r=>r.run_id),['a']);
  assert.deepEqual(filterRuns(runs,{search:'missing'}),[]);
});
test('missing hash and real versions stay distinct across combined filters',()=>{
  const runs=[{asset:'cup',asset_version:null,origin:'fixture'},{asset:'cup',asset_version:'abc',origin:'local_reproduction'}];
  assert.equal(filterRuns(runs,{asset:'cup',version:'__missing__',origin:'fixture'}).length,1);
  assert.equal(filterRuns(runs,{version:'abc',origin:'fixture'}).length,0);
});
test('chart gaps are neither zero-filled nor joined by an invented line',()=>{
  const points=[{t:0,depth:null},{t:1,depth:0},{t:2,depth:3},{t:3,depth:null},{t:4,depth:5},{t:5,depth:NaN},{t:6,depth:Infinity}];
  assert.deepEqual(seriesSegments(points,'depth'),[[points[1],points[2]],[points[4]]]);
  assert.deepEqual(seriesSegments([{t:NaN,depth:3}],'depth'),[]);
});
test('headline values keep SI conversion, true zero and unmeasured distinct',()=>{
  const result=keyMetrics({test_type:'probe',metrics:[
    {metric_name:'probe_depth',metric_value:0.087,valid:true},
    {metric_name:'peak_pen',metric_value:0,valid:true},
    {metric_name:'ball_settle_time',metric_value:0,valid:false,invalid_reason:'not settled'},
    {metric_name:'probe_pass',metric_value:1,valid:true},
  ]});
  assert.deepEqual(result.map(m=>[m.value,m.unit]),[[87,'mm'],[0,'mm'],[null,'']]);
  assert.equal(result[2].reason,'not settled');
  assert.equal(format(null),'—');assert.equal(format(0),'0');
  assert.notEqual(format(.00000006),'0');
  assert.equal(result.some(m=>m.key==='probe_pass'),false);
});
test('pick result, actual zero, skipped widths and missing slip remain distinct',()=>{
  const run={test_type:'pick',condition:'rg6_160',metrics:[
    {metric_name:'success',valid:true,metric_value:0},
    {metric_name:'fail_code',valid:true,metric_value:null,metric_text:'F5'},
    {metric_name:'grasp_width_mm',valid:true,metric_value:.152},
  ]};
  assert.deepEqual(keyMetrics(run).map(m=>m.value),[0,'F5',null]);
  assert.deepEqual(keyMetrics({...run,execution_status:'skipped'}).map(m=>m.value),[null,152,null]);
  for(const search of ['파지','집어 옮기기','pick and place','rg6_160'])assert.equal(filterRuns([run],{search}).length,1);
});
test('asset rows group runs by asset file and pick a seed 0 run with video',()=>{
  const run=(id,asset,variant,seed,extra={})=>({run_id:id,asset,variant_id:variant,asset_version:variant+'hash',seed,videos:0,
    source_namespace:'batch',source_status:'ok',execution_status:'completed',...extra});
  const runs=[run('a1','cup','v1',1,{videos:2}),run('a2','cup','v1',0),run('a3','cup','v1',0,{videos:2,source_status:'unsettled'}),
    run('b1','herb_sim','v2',0,{execution_status:'skipped'}),run('c1','herb_sim_json','v3',0),run('d1','box_sim','v4',0),
    run('e1','cup','v5',0,{source_namespace:'old'})];
  const rows=assetRows(runs,new Map([['v3',{outcome:'pass',reviewer:'A'}],['v4',{outcome:null}]]),{namespace:'batch'});
  // Density _sim is left out only when its _sim_json sibling is in the same batch (#33).
  assert.deepEqual(rows.map(r=>r.asset),['box_sim','cup','herb_sim_json']);
  const cup=rows.find(r=>r.asset==='cup');
  assert.deepEqual([cup.runs,cup.unsettled,cup.run.run_id],[3,1,'a3']);
  assert.equal(rows.find(r=>r.asset==='box_sim').judgment,null);
  assert.deepEqual(assetRows(runs,new Map([['v3',{outcome:'pass'}]]),{namespace:'batch',queue:'unreviewed'}).map(r=>r.asset),['box_sim','cup']);
  const all=assetRows(runs,new Map(),{namespace:'batch',queue:'all'});
  assert.deepEqual(all.map(r=>[r.asset,r.superseded]),[['box_sim',false],['cup',false],['herb_sim',true],['herb_sim_json',false]]);
  assert.equal(all.find(r=>r.asset==='herb_sim').skipped,1);
  assert.equal(assetRows(runs,new Map(),{search:'HERB',queue:'all'}).length,2);
  // Without a batch filter the same name from another batch is another asset file.
  assert.deepEqual(assetRows(runs).map(r=>r.asset),['box_sim','cup','cup','herb_sim_json']);
});
test('runs can be narrowed to one seed by filter or search text',()=>{
  const runs=[{run_id:'a',seed:0},{run_id:'b',seed:1},{run_id:'c',seed:0}];
  assert.deepEqual(filterRuns(runs,{seed:'0'}).map(r=>r.run_id),['a','c']);
  assert.deepEqual(filterRuns(runs,{seed:'1'}).map(r=>r.run_id),['b']);
  for(const search of ['seed 1','Seed1'])assert.deepEqual(filterRuns(runs,{search}).map(r=>r.run_id),['b']);
});
