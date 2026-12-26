import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {runInNewContext} from 'node:vm';
import {chartChoices,chartDomain,comparisonContext,comparisonOptions,declaredReference,dropTimeline,
  comparisonFrame,replaySamples,nearestSample} from '../src/simasset_review/static/comparison.mjs';
import {executionLabelLine,executionMetadata,executionLabels} from '../src/simasset_review/static/execution-labels.mjs';
import {english,join,m} from '../src/simasset_review/static/i18n.mjs';
import {conditionGrid,conditionLabel,engineNames,executionLabel,filterRuns,knownEngine,versionText} from '../src/simasset_review/static/view-model.mjs';

const mujoco={run_id:'mujoco-drop',asset:'bottle-mjcf',test_type:'drop',condition:'base',seed:0,
  engine:'mujoco',engine_version:'3.3.7',physics_dt:.002,common_hash:'af01cd02',config:{condition:'base',common_hash:'af01cd02'}};
const isaac={...mujoco,run_id:'isaac-drop',asset:'bottle-usd',engine:'isaac_sim',engine_version:'5.1.0',
  engine_variant:'native',repeat:0,batch:'batch-123',physics_dt:.004,common_hash:'0034abcd',config:{condition:'base',common_hash:'0034abcd'}};

test('engine labels and filters keep source metadata, including an explicit repeat zero',()=>{
  const line=executionLabelLine(isaac)();
  for(const value of ['Isaac Sim','5.1.0','native','반복 번호 0','0.004 s','batch-123']) assert.ok(line.includes(value),line);
  assert.equal(executionLabelLine({})(),'엔진 미기록');
  assert.match(executionLabelLine(mujoco)(),/^MuJoCo/);
  for(const [key] of executionMetadata(isaac))assert.ok(key in english,key);
  assert.deepEqual(filterRuns([mujoco,isaac],{search:'isaac sim'}),[isaac]);
});

test('an asset condition and seed can each reach runs with different engines, repeats and batches',()=>{
  const repeated={...isaac,run_id:'isaac-again',repeat:1};
  const anotherBatch={...repeated,run_id:'isaac-batch2',batch:'batch-456'};
  const unknown={...mujoco,run_id:'legacy-drop',engine:null};
  const rows=[mujoco,isaac,repeated,anotherBatch,unknown];
  const grid=conditionGrid(rows);
  assert.deepEqual(grid.seeds,[0]);
  assert.deepEqual(grid.rows.map(row=>row.cells.get(0)),rows);
});

test('only a known cross-engine run bypasses the same-test protocol hash gate',()=>{
  const sameEngineOtherHash={...mujoco,run_id:'other-config',common_hash:isaac.common_hash};
  const unknownOtherHash={...isaac,run_id:'unknown',engine:null};
  const otherTest={...isaac,run_id:'incline',test_type:'incline'};
  assert.deepEqual(comparisonOptions([mujoco,isaac,sameEngineOtherHash,unknownOtherHash,otherTest],mujoco),[isaac]);
  assert.deepEqual(comparisonOptions([mujoco,isaac],isaac),[mujoco]);
  assert.equal(comparisonContext(mujoco,{...mujoco,common_hash:mujoco.common_hash.toUpperCase()}).linked,true);
  assert.deepEqual(comparisonContext(mujoco,isaac),{engine:'different',protocol:'different',step:'different',linked:false});
  assert.deepEqual(comparisonContext(mujoco,{engine:null}),{engine:'unknown',protocol:'unknown',step:null,linked:false});
});

test('comparison dialog shows two different engine results and leaves each side independently controlled',async()=>{
  const source=await readFile(new URL('../src/simasset_review/static/app.js',import.meta.url),'utf8');
  const declaration=source.match(/^function openRunComparison\([^\n]*\n[\s\S]*?^}/m);
  assert.ok(declaration);
  const render=value=>typeof value==='function'?value():value;
  function node(tag,text,cls){
    return {tag,text:render(text),cls,children:[],append(...children){this.children.push(...children);},
      replaceChildren(...children){this.children=children;},add(child){this.value??=child.value;this.append(child);},
      querySelectorAll(name){return this.children.flatMap(child=>[...(child.tag===name?[child]:[]),...child.querySelectorAll(name)]);}};
  }
  const ui=(tag,text,cls)=>node(tag,typeof text==='function'?text:m(text),cls);
  const bundle=d=>({d,series:{points:[{t:0,z:0,max_pen:0}]}});
  const optionsSeen=[],charts=[],body=node('div'),dialog={open:true};
  const openComparison=runInNewContext(declaration[0]+'\nopenRunComparison',{
    allRuns:[mujoco,isaac],openDialog:()=>({dialog,body,cleanups:[]}),runBundle:async id=>{
      assert.equal(id,isaac.run_id);return bundle(isaac);
    },comparisonOptions,comparisonContext,declaredReference,dropTimeline,chartChoices,chartDomain,knownEngine,engineNames,executionLabel,
    executionLabelLine,executionLabels,conditionLabel,versionText,join,m,node,ui,option:(text,value)=>({...node('option',text),value}),
    attribute(){},pruneCharts(){},badge:()=>node('span'),metricStrip:()=>node('dl'),
    mediaPanel(run,scene,options){optionsSeen.push(options.playerControls);return node('section');},
    videoTransport(){throw Error('Cross-engine playback must be independent');},
    chart(points,key,label,options){charts.push(options);return {...node('figure'),classList:{add(){}}};},
  });
  openComparison(bundle(mujoco));
  await new Promise(resolve=>setImmediate(resolve));
  const texts=node=>[node.text,...node.children.flatMap(texts)].filter(Boolean).join('\n');
  for(const value of ['MuJoCo','Isaac Sim','bottle-mjcf','bottle-usd','반복 번호 0','에셋 ID가 다릅니다.','공통규약 해시가 다릅니다.'])assert.ok(texts(body).includes(value),value);
  assert.deepEqual(optionsSeen,[true,true]);
  assert.deepEqual(charts.map(options=>options.onInspect),[undefined,undefined]);
});

test('evidence labels distinguish a recorded pose replay from a standard video',async()=>{
  const script=await readFile(new URL('../src/simasset_review/static/app.js',import.meta.url),'utf8');
  const label=runInNewContext(script.slice(script.indexOf('function sharedArtifactLabel('),
    script.indexOf('function renderSharedEvidence('))+';sharedArtifactLabel',{m});
  const clip={channel:'video',filename:'clip_visual.mp4'};
  assert.equal(label(clip)(),'외형 보기');
  assert.equal(label({...clip,derived_pose_replay:true})(),'강체 자세 재생');
  assert.equal(english['강체 자세 재생'],'Rigid body pose replay');
});

function referencePair(){
  const metrics=[['mass_kg','kg',2.4],['bbox_diag_mm','m',.222649],['drop_height_mm','m',1],['first_contact_s','s',.454]]
    .map(([metric_name,unit,metric_value])=>({metric_name,unit,metric_value,valid:true}));
  const bundle=(run,end)=>({
    d:{...run,physics_dt:.002,asset_version:'a'.repeat(64),execution_status:'completed',source_status:'ok',metrics:structuredClone(metrics)},
    series:{units:{t:'s',z:'mm',tilt_deg:'deg'},points:[{t:0,z:1086.46,tilt_deg:.92},{t:2,z:35,tilt_deg:90},{t:end,z:0,tilt_deg:0}]}
  });
  const mj=bundle({...mujoco,source_run_id:'reference',raw_meta:{run_id:'reference',asset:{material:'file'}}},2.436);
  const usd=bundle({...isaac,config:{...isaac.config,material:'file'},raw_meta:{run_id:'replay',isaac_only:false,mujoco_run_id:'reference'}},3.412);
  usd.d.metrics.at(-1).metric_value=.452;
  return [mj,usd];
}

test('declared reference wins in either direction and shared time ends at the shorter series',()=>{
  const [mj,usd]=referencePair();
  const unrelated={...mj.d,asset:usd.d.asset,run_id:'other',source_run_id:'other',raw_meta:{run_id:'other'}};
  assert.equal(comparisonOptions([unrelated,mj.d,usd.d],usd.d)[0],mj.d);
  const listed={...usd.d,raw_meta:undefined,mujoco_run_id:'reference'};
  assert.equal(comparisonOptions([listed,mj.d],mj.d)[0],listed);
  assert.deepEqual(dropTimeline([mj,usd]),{step:.002,end:2.436,contacts:[.454,.452]});
  assert.deepEqual(dropTimeline([usd,mj]).contacts,[.452,.454]);
  assert.equal(comparisonContext(usd.d,mj.d).linked,false);
  usd.d.metrics.at(-1).valid=false;
  assert.deepEqual(dropTimeline([mj,usd]).contacts,[.454,null]);
});

test('unsupported evidence keeps independent controls even if the display name matches',()=>{
  for(const change of [
    b=>b.d.raw_meta.mujoco_run_id='different', b=>b.d.raw_meta.isaac_only=true,
    b=>b.d.seed=1, b=>b.d.config.condition='yaw90', b=>b.d.engine_variant='r0',
    b=>b.d.config.material='alternate', b=>b.d.physics_dt=.004, b=>b.d.source_status='diverged',
    b=>b.d.metrics[1].unit='mm', b=>b.d.metrics[2].valid=false, b=>b.series.units.z='m',
    b=>b.series.points[0].tilt_deg=null, b=>b.series.points[0].z=0, b=>b.series.points=[],
  ]){
    const pair=referencePair();
    pair[1].d.asset=pair[0].d.asset;
    change(pair[1]);
    assert.equal(dropTimeline(pair),null);
  }
});

test('elapsed time, sampled pose and displayed frame stay distinct at contact and at the final sample',()=>{
  const series={points:[{t:0},{t:.018},{t:.034}]};
  const run={raw_meta:{run_id:'replay',body_prim:'/body',body_poses:{sha256:'a'.repeat(64)}},
    artifacts:[{filename:'clip_visual.mp4',fps:60}]};
  const trace={kind:'derived_pose_replay',source_run_id:'replay',source_pose_sha256:'a'.repeat(64),source_body_prim:'/body',
    fps:60,video_frames:3,frames:series.points.map(({t},i)=>({frame:i,sample:i,t_s:t}))};
  const samples=replaySamples(run,series,trace);
  const frame=comparisonFrame(.019,.05,60,samples);
  assert.equal(frame.poseTime,.018);
  assert.equal(frame.time,1/60);
  assert.equal(frame.seek,.025);
  assert.equal(comparisonFrame(.452,2.45,60).time,.45);
  assert.equal(comparisonFrame(2,2.45,60).time,2);
  assert.equal(comparisonFrame(2.45,2.45,60),null);
  assert.equal(comparisonFrame(.018,.05,60,null),null);
  assert.equal(comparisonFrame(.018,.05,undefined),null);
  assert.equal(comparisonFrame(.018,.06,60,samples),null);
  assert.equal(replaySamples(run,series,{...trace,source_run_id:'other'}),null);
  assert.equal(replaySamples(run,series,{...trace,fps:30}),null);
  assert.equal(nearestSample(series.points,.009).t,0);
  assert.equal(nearestSample(series.points,.035),null);
});
