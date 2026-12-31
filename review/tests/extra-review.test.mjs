import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {runInNewContext} from 'node:vm';
import {conditionCaption} from '../src/simasset_review/static/execution-labels.mjs';
import {cellState,keyMetrics,testLabel,seriesSegments} from '../src/simasset_review/static/view-model.mjs';
import {replayLabels,videoMessage} from '../src/simasset_review/static/extra-review.mjs';
import {citedClipTime,chartChoices,comparisonOptions,comparisonContext,declaredReference,observationAt} from '../src/simasset_review/static/comparison.mjs';
import {reasonEvidenceChannel} from '../src/simasset_review/static/personal-review-reasons.mjs';
import {chartData} from '../src/simasset_review/static/meeting/metrics.mjs';
import {metricCues} from '../src/simasset_review/static/meeting/plot.mjs';
import {alternatives} from '../src/simasset_review/static/meeting/runs.mjs';
import {artifactKind,parseTimeseries} from '../src/simasset_review/static/cases/evidence.mjs';
import {t} from '../src/simasset_review/static/i18n.mjs';

const metric=(metric_name,raw_value,raw_unit)=>({metric_name,raw_value,raw_unit,valid:raw_value!==''});
const parts={extra_kind:'parts',test_type:'drop',engine:'isaac_sim',condition:'base',seed:0,
  run_id:'chain',execution_status:'completed',source_status:'ok',replay_kind:'parts'};
const soft={...parts,extra_kind:'surface',run_id:'cloth',replay_kind:'soft'};

test('joint captions preserve long names, internal underscores and raw conditions',()=>{
  const name='왼쪽_rail_high_contact_'.repeat(12);
  const run={test_type:'joint',condition:name+'_high_contact'};
  assert.equal(conditionCaption(run,'ko'),name+' 상한 · 충돌 켬');
  assert.equal(conditionCaption(run,'en'),name+' upper limit · Collisions on');
  assert.equal(conditionCaption({...run,condition:'rail_low'},'ko'),'rail 하한 · 충돌 기본');
  assert.equal(conditionCaption({...run,test_type:'drop'}),run.condition);
  assert.equal(run.condition,name+'_high_contact');
});

test('joint inspection preserves signed travel and separates linear and angular units',()=>{
  assert.equal(t(testLabel('joint'),{},'en'),'Joint test');
  for(const unit of ['deg','mm']){
    const run={...parts,test_type:'joint',raw_meta:{metrics:{unit}},
      metrics:[metric('goal','-90',unit),metric('final','-90',unit),metric('miss','0',unit)]};
    assert.deepEqual(keyMetrics(run).map(m=>[m.value,m.unit]),[[-90,unit],[-90,unit],[0,unit]]);
    assert.equal(keyMetrics(run)[0].label,unit==='deg'?'목표 각도':'목표 위치');
    run.metrics[0].raw_unit='m';
    run.metrics[1].raw_value=' ';
    run.metrics[2].valid=false;
    assert.ok(keyMetrics(run).every(m=>m.value===null));
  }
});

test('a root angle, surface area and volume are different observations',()=>{
  const metrics=[metric('root_tilt_deg','4','deg'),metric('max_floor_penetration_mm','0','mm'),
    metric('settle_time_s','','s'),metric('max_stretch_p99_pct','14.8','%'),
    metric('final_area_change_pct','-1.2','%'),metric('final_volume_change_pct','3.5','%')];
  assert.deepEqual(keyMetrics({...parts,metrics}).map(m=>m.value),[4,0,null]);
  assert.deepEqual(keyMetrics({...soft,metrics}).map(m=>m.value),[14.8,-1.2,null]);
  assert.deepEqual(keyMetrics({...soft,extra_kind:'volume',metrics}).map(m=>m.value),[14.8,3.5,null]);
  assert.equal(replayLabels[parts.replay_kind],'부품 자세 재생');
  assert.equal(replayLabels[soft.replay_kind],'연체 변형 재생');
});

test('a missing MP4 does not replace the physics status',()=>{
  const statuses=['frames_ready','not_requested','pending','bake_failed','render_failed'];
  for(const source_status of ['ok','diverged','unsettled']){
    const messages=statuses.map(video_status=>{
      const run={...soft,video_status,source_status};
      assert.equal(cellState(run),source_status);
      return videoMessage(run);
    });
    assert.equal(new Set(messages).size,statuses.length);
  }
});

test('extra traces cannot enter paired video controls, including legacy and cross-engine fallbacks',()=>{
  const legacy={run_id:'old',engine:'isaac_sim',seed:0,test_type:'drop',condition:'base'};
  const listed={...legacy,run_id:'listed',protocol_version:'isaac-extra-v1-parts-none'};
  for(const [a,b] of [[parts,soft],[soft,legacy],[legacy,listed],[listed,{...listed,run_id:'other'}]]){
    assert.deepEqual(comparisonOptions([b],a),[]);
    assert.deepEqual(alternatives([{...b,condition:'tilt30'}],a),[]);
    assert.equal(comparisonContext(a,b).linked,false);
  }
  const mj={...legacy,engine:'mujoco',source_run_id:'other'};
  assert.equal(declaredReference({...parts,mujoco_run_id:'other'},mj),false);
  assert.deepEqual(comparisonOptions([parts],mj),[]);
});

const trace={artifact_id:'steps',artifact_type:'trajectory',filename:'soft_steps.csv',channel:'soft'};
const series={units:{t:'s',node_speed_rms_mm_s:'mm/s',lowest_node_z_mm:'mm',below_limit_s:'s'},points:[
  {t:0,node_speed_rms_mm_s:null,lowest_node_z_mm:-2,below_limit_s:0},
  {t:.002,node_speed_rms_mm_s:0,lowest_node_z_mm:-1,below_limit_s:0},
  {t:.004,node_speed_rms_mm_s:.4,lowest_node_z_mm:0,below_limit_s:.002},
]};
test('soft evidence keeps simulation units, the first speed gap and genuine zero readings',()=>{
  assert.equal(reasonEvidenceChannel(soft,trace),'soft');
  assert.equal(reasonEvidenceChannel(parts,trace),null);
  assert.equal(reasonEvidenceChannel(soft,{...trace,filename:'nodes.npz'}),null);
  assert.equal(artifactKind(trace),'timeseries');
  assert.deepEqual(chartChoices({points:[]},null),[]);
  const choices=chartChoices({points:[]},series);
  assert.deepEqual(choices.map(c=>c.unit),['mm/s','mm','s']);
  const {points,key}=choices[0];
  assert.deepEqual(seriesSegments(points,key),[points.slice(1)]);
  assert.deepEqual(observationAt(points,key,0),{t:0,value:null});
  assert.deepEqual(observationAt(points,key,.002),{t:.002,value:0});
  const chart=chartData('soft',series);
  assert.deepEqual(metricCues(chart,[1]).map(c=>c.value),[.4,0]);
  assert.deepEqual(metricCues(chart,[3]).map(c=>c.value),[.002,0]);
  assert.throws(()=>chartData('soft',{...series,units:{...series.units,below_limit_s:'mm'}}));
  const csv='time_s,node_speed_rms_mm_s,lowest_node_z_mm,below_limit_s\n0,,-2,0\n.002,0,-1,0\n.004,.4,0,.002';
  assert.deepEqual(parseTimeseries(csv).rows,chart.values);
});

test('the run view loads only registered soft traces and keeps evidence clocks separate',async()=>{
  assert.equal(citedClipTime({...trace,seconds:.002},'video'),null);
  assert.equal(citedClipTime({...trace,seconds:.002},'steps'),null);
  assert.equal(citedClipTime({artifact_id:'video',seconds:0},'video'),0);
  assert.equal(citedClipTime({artifact_id:'video',channel:'video',seconds:1.25},'video'),1.25);
  const source=await readFile(new URL('../src/simasset_review/static/app.js',import.meta.url),'utf8');
  const d={...soft,artifacts:[]};
  const paths=[];
  const request=async path=>{
    paths.push(path);
    if(path.endsWith('/series?channel=soft'))return series;
    if(path.endsWith('/series'))return {points:[]};
    return d;
  };
  const bundle=runInNewContext(source.match(/^async function runBundle[\s\S]+?^}/m)[0]+'\nrunBundle',
    {request,reasonEvidenceChannel});
  assert.equal((await bundle(d.run_id)).auxiliary,null);
  d.artifacts.push(trace);
  assert.equal((await bundle(d.run_id)).auxiliary,series);
  assert.deepEqual(paths.filter(p=>p.includes('channel=')),['/api/runs/cloth/series?channel=soft']);
});

test('MinIO originals stay in a collapsed text record separate from server downloads',async()=>{
  const source=await readFile(new URL('../src/simasset_review/static/app.js',import.meta.url),'utf8');
  const node=(tag,text)=>({tag,text,children:[],append(...items){this.children.push(...items);}});
  const metadata=runInNewContext('('+source.slice(source.indexOf('function metadata(d)'),source.indexOf('function detailTabs(d)'))+')',{
    node,ui:node,testLabel,conditionText:conditionCaption,executionMetadata:()=>[],originLabel:{},m:value=>value,date:value=>value,
    extraKind:r=>r.extra_kind,kindLabels:{surface:'표면 연체'},
  });
  const manifest={schema_version:1,source:'results/isaac_extra-1',files:[
    {path:'results/isaac_extra-1/nodes.npz',sha256:'f'.repeat(64),bytes:123},
  ]};
  const d={...soft,config:{extra_manifest:manifest},raw_meta:{},warnings:[],artifacts:[]};
  const details=metadata(d).children;
  const fields=details[0].children;
  assert.equal(fields[fields.findIndex(x=>x.text==='시드')+1].text,0);
  assert.equal(fields[fields.findIndex(x=>x.text==='원본 조건')+1].text,d.condition);
  const record=details.find(item=>item.children[0]?.text==='MinIO 원본 경로와 SHA-256');
  assert.equal(record.tag,'details');
  assert.ok(!record.open);
  assert.equal(record.children[1].tag,'pre');
  assert.deepEqual(JSON.parse(record.children[1].text),manifest);
  assert.equal(details.at(-1).children.length,0);
  assert.equal(metadata({...d,config:{}}).children.length,details.length-1);
  assert.equal(t('원본 기록은 MinIO에 보관됩니다.',{},'en'),'Original records are stored in MinIO.');
});

test('spin captions and observations keep the main body distinct from a full asset',async()=>{
  const {spinNotes}=await import('../src/simasset_review/static/extra-review.mjs');
  const run={...parts,test_type:'spin',condition:'geom_axis_min',engine:'ovphysx-cpu',
    raw_meta:{metrics:{spin_body:'Jar',hidden_parts:['Lid','Plate'],inertia_authored:false,expected_stable:'undefined'}},
    metrics:[metric('axis_dev_max_deg','11','deg'),metric('axis_dev_final_deg','2','deg'),metric('com_offset_mm','0','mm')]};
  assert.match(conditionCaption(run,'ko'),/본체만 회전/);
  assert.match(conditionCaption(run,'en'),/Main body only/);
  assert.deepEqual(keyMetrics(run).map(m=>m.value),[11,2,0]);
  const notes=spinNotes(run).map(([key,params])=>t(key,params,'en'));
  assert.match(notes[0],/Only Jar was spun.*Lid, Plate/);
  assert.match(notes[1],/derived inertia/);
  assert.match(notes[2],/undefined/);
  const single={test_type:'spin',condition:'geom_axis_min'};
  assert.doesNotMatch(conditionCaption(single,'ko'),/본체만/);
  assert.deepEqual(spinNotes(single),[]);
  const ramp={...parts,test_type:'incline',metrics:[metric('root_slide_mm','10','mm'),
    metric('root_max_tilt_on_ramp_deg','45','deg'),metric('floor_time_s','','s')]};
  assert.deepEqual(keyMetrics(ramp).map(m=>m.value),[10,45,null]);
});
