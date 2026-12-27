import test from 'node:test';
import assert from 'node:assert/strict';
import {filterRuns,statsRuns,runListPage,assetRows,conditionGrid,cellState,seedSiblings,conditionSiblings,reasonOptions,reasonName,seriesSegments,keyMetrics,format} from '../src/simasset_review/static/view-model.mjs';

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
test('a protected file does not appear in either unreviewed filter or retain a stale verdict',()=>{
  const hidden={run_id:'hidden',variant_id:'a',asset:'Masked',judgments_hidden:true,judgments:0};
  const visible={run_id:'visible',variant_id:'b',asset:'Ordinary',judgments:0};
  const rows=[hidden,visible];
  const stale=new Map([['a',{outcome:'fail',reviewer:'previous reviewer'}]]);
  assert.deepEqual(filterRuns(rows,{queue:'unreviewed'}),[visible]);
  assert.deepEqual(assetRows(rows,stale,{queue:'unreviewed'}).map(r=>r.variant_id),['b']);
  const masked=assetRows(rows,stale,{queue:'all'}).find(r=>r.variant_id==='a');
  assert.equal(masked.judgments_hidden,true);
  assert.equal(masked.judgment,null);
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
  for(const search of ["seed 1","Seed1","시드 1"])assert.deepEqual(filterRuns(runs,{search}).map(r=>r.run_id),['b']);
});
test('asset page table orders tests, keeps seeds as columns and shows each cell state',()=>{
  const run=(id,test,condition,seed,extra={})=>({run_id:id,variant_id:'v',test_type:test,condition,seed,source_status:'ok',execution_status:'completed',...extra});
  const runs=[run('p0','pick','rg6_160',0,{execution_status:'skipped'}),run('d1','drop','tilt30',1,{source_status:'unsettled'}),
    run('d0','drop','tilt30',0),run('s0','settle','base',0),run('d0b','drop','base',0),run('x','incline','base',2,{execution_status:'error'}),
    run('d0again','drop','tilt30',0)];
  const grid=conditionGrid(runs);
  assert.deepEqual(grid.seeds,[0,1,2]);
  assert.deepEqual(grid.rows.map(r=>r.test+'/'+r.condition),['settle/base','drop/base','drop/tilt30','incline/base','pick/rg6_160']);
  const tilt=grid.rows[2];
  // A repeated import of the same cell keeps the first run and is counted, not shown twice.
  assert.deepEqual([tilt.cells.get(0).run_id,tilt.cells.get(1).run_id,tilt.cells.has(2),tilt.repeats],['d0','d1',false,1]);
  assert.deepEqual(runs.map(cellState),['skipped','unsettled','ok','ok','ok','error','ok']);
  assert.deepEqual(seedSiblings([...runs,run('other','drop','tilt30',3,{variant_id:'w'})],runs[1]).map(r=>r.run_id),['d0','d0again','d1']);
});
test('reasons are the conditions that ran, and the viewer steps through conditions at one seed',()=>{
  const run=(id,test,condition,seed,extra={})=>({run_id:id,variant_id:'v',test_type:test,condition,seed,execution_status:'completed',...extra});
  const runs=[run('p0','probe','decomposed',0,{execution_status:'skipped'}),run('d1','drop','base',1),run('s0','settle','base',0),
    run('d0','drop','base',0),run('x','incline','ramp45deg',0,{execution_status:'error'}),run('n0','spin','geom_axis_min',0),run('w','drop','base',0,{variant_id:'w'})];
  // "Not applicable" and failed runs are not offered; an earlier choice stays visible.
  assert.deepEqual(reasonOptions(runs),['settle:base','drop:base','spin:geom_axis_min']);
  assert.deepEqual(reasonOptions(runs,['probe:decomposed','stability']),['settle:base','drop:base','spin:geom_axis_min','probe:decomposed','stability']);
  assert.deepEqual(['drop:base','stability','spin:'].map(reasonName),['떨어뜨리기 · 기본 자세','안정성','스핀 검사 · 조건 미기록']);
  assert.deepEqual(conditionSiblings(runs,runs[3]).map(r=>r.run_id),['s0','d0','x','n0']);
  assert.deepEqual(conditionSiblings(runs,runs[0]).map(r=>r.run_id),['s0','d0','x','n0','p0']);
});

test('a published team decision is visible on the asset while its run assessments remain hidden',()=>{
  const run={run_id:'r',variant_id:'asset',asset:'Fixture',judgments_hidden:true};
  const team={outcome:'fail',details:{kind:'team_decision'}};
  assert.equal(assetRows([run],new Map([['asset',team]]))[0].judgment,team);
  assert.deepEqual(filterRuns([run],{queue:'unreviewed'}),[]);
  const [reopened]=assetRows([run],new Map([['asset',{judgments_hidden:true}]]));
  assert.equal(reopened.judgment,null);
  assert.equal(reopened.judgments_hidden,true);
});

test('run paging keeps every row in order and follows deep links and condition changes',()=>{
  const runs=Array.from({length:10169},(_,i)=>({run_id:String(i)}));
  const last=runListPage(runs,'10168');
  assert.equal(last.page,102);
  assert.equal(last.total,102);
  assert.equal(last.items.length,69);
  assert.equal(runListPage(runs,'99').page,1);
  assert.equal(runListPage(runs,'100').page,2);
  const pages=Array.from({length:last.total},(_,i)=>runListPage(runs,'10168',i+1));
  assert.ok(pages.every(p=>p.items.length<=100&&p.selected===102));
  assert.deepEqual(pages.flatMap(p=>p.items),runs);
  assert.equal(runListPage(runs,'10168',1).page,1);
  assert.equal(runListPage(runs.slice(0,100),'10168',102).page,1);
});

test('global search and judgment visibility apply before paging',()=>{
  const runs=Array.from({length:245},(_,i)=>({run_id:String(i),asset:i<123?'cup':'bowl',seed:0,judgments:0}));
  runs[244].judgments_hidden=true;
  const rows=filterRuns(runs,{search:'bowl',seed:'0',queue:'unreviewed'});
  assert.equal(rows.length,121);
  assert.equal(runListPage(rows,'244').selected,0);
  assert.equal(runListPage(rows,'244').page,1);
  const last=runListPage(rows,'243');
  assert.equal(last.page,2);
  assert.equal(last.items.length,21);
  assert.equal(last.items.at(-1).run_id,'243');
  assert.deepEqual(runListPage([],'243'),{page:1,total:0,selected:0,items:[]});
});

test('run totals ignore the batch selected in the asset browser',()=>{
  const runs=[{source_namespace:'first'}, {source_namespace:'last'}];
  assert.deepEqual(statsRuns(runs,'assets','last'),[runs[1]]);
  assert.deepEqual(statsRuns(runs,'assets',''),runs);
  assert.deepEqual(statsRuns(runs,'runs','last'),runs);
});
