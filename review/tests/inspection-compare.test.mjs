import test from 'node:test';
import assert from 'node:assert/strict';
import {conditionCaption,jointAction} from '../src/simasset_review/static/execution-labels.mjs';
import {purpose,canPair,pairOptions,jointTravel,comparisonOrder,measuredMetrics} from '../src/simasset_review/static/inspection-compare.mjs';

const base={
  run_id:'a',test_type:'joint',source_namespace:'pilot',variant_id:'var',execution_status:'completed',
  protocol_version:'p',engine:'isaac_sim',engine_version:'6.2.0',seed:0,extra_kind:'parts',
  asset_version:'8a806b95d8bd4043372a227b00f0ab1c07608ef7678bbf0f12d5849640860435',
  config:{condition:'rail_low',joint:'rail',side:'low',contact:false,start:0,goal:-200,unit:'mm'},
  artifacts:[{artifact_type:'video',filename:'clip_visual.mp4',artifact_id:'clip1'}],
  raw_meta:{metrics:{unit:'mm'}},
  metrics:['start','goal','final'].map((metric_name,i)=>({metric_name,raw_value:[0,-200,-199.95][i],valid:true,raw_unit:'mm'}))
};
const other={...base,run_id:'b',config:{...base.config,condition:'rail_low_contact',contact:true}};
test('the closed endpoint is explicit and can be either limit',()=>{
  assert.equal(conditionCaption(base,'ko'),'서랍 열기 · 충돌 기본');
  assert.equal(conditionCaption({...base,config:{...base.config,goal:0,side:'high',condition:'rail_high'}},'ko'),'서랍 닫힌 위치 유지 · 충돌 기본');
  const slide={asset_version:'ebffd6180be49370a777664497929e31ef317ec00e606437602761537ac343a7',test_type:'joint',condition:'DrawerSlide_high'};
  assert.equal(jointAction(slide,'en').label,'Open drawer');
  assert.equal(jointAction({...slide,condition:'DrawerSlide_low'},'ko').label,'서랍 닫기');
});
test('other hinges use explicit metadata or a neutral signed trajectory, never a name heuristic',()=>{
  const row={asset_version:'new',test_type:'joint',condition:'hinge_high',joint_target:{joint:'hinge',side:'high',start:-15,goal:70,unit:'deg'}};
  assert.equal(jointAction(row,'ko').label,'hinge · 회전 -15 → 70°');
  const motion={joint:'hinge',kind:'lid',closed_side:'low'};
  const detail={...row,raw_meta:{joint_motion:motion}};
  assert.equal(jointAction(detail,'ko').label,'뚜껑 열기');
  assert.equal(jointAction({...row,joint_target:{...row.joint_target,motion}},'en').label,'Open lid');
  assert.equal(jointAction({...detail,raw_meta:{joint_motion:{...motion,joint:'other'}}},'ko').label,'hinge · 회전 -15 → 70°');
  assert.equal(jointAction({...base,asset_version:'unknown'},'ko').label,'rail · 이동 0 → -200 mm');
  assert.equal(jointAction({...base,raw_meta:{joint_motion:{joint:'rail',kind:'drawer',closed_side:'low'}}},'ko').label,'rail · 이동 0 → -200 mm');
});
test('pairing rejects different targets, invalid clips and mismatched families',()=>{
  assert.equal(canPair(base,other),true);
  for(const patch of [{seed:1},{source_namespace:'others'},{engine:'mujoco'},{engine_version:'6.1'},{variant_id:'v'},
    {asset_version:'other'},{protocol_version:'p2'},{common_hash:'abc'},{execution_status:'skipped'},{source_status:'diverged'},
    {artifacts:[]},{config:{...other.config,side:'high'}},{config:{...other.config,contact:false}},{metrics:[]}]){
    assert.equal(canPair(base,{...other,...patch}),false,JSON.stringify(patch));
  }
  const drop={...base,test_type:'drop',condition:'base',config:{}};
  const tilt={...drop,condition:'tilt30',run_id:'t'};
  assert.deepEqual(pairOptions(drop,[drop,tilt,other]),[tilt]);
  assert.equal(canPair(drop,tilt),true);
});
test('displacement uses the recorded start and preserves a measured zero',()=>{
  assert.deepEqual(jointTravel(base),{unit:'mm',start:0,goal:-200,delta:-199.95,target:200,travel:199.95});
  const final=raw_value=>jointTravel({...base,metrics:[...base.metrics.slice(0,2),{...base.metrics[2],raw_value}]});
  assert.equal(final(0).travel,0);
  for(const n of [null,undefined,'','NaN',false,true,'  '])assert.equal(final(n),null);
  for(const test_type of ['joint','pick','drop','settle','probe','spin','incline']){
    assert.ok(purpose({test_type},'ko'));assert.ok(purpose({test_type},'en'));
  }
});


test('comparison details follow clip order and reject conflicting conditions',()=>{
  assert.deepEqual(comparisonOrder(base,other),[base,other]);
  assert.deepEqual(comparisonOrder(other,base),[base,other]);
  assert.equal(canPair(base,{...other,raw_meta:{metrics:{unit:'mm'},condition:'rail_high'}}),false);
  const tilt={test_type:'drop',condition:'tilt30'},upright={test_type:'drop',condition:'base'};
  assert.deepEqual(comparisonOrder(tilt,upright),[tilt,upright]);
});
test('comparison uses a measured zero and does not infer mm from absent or inconsistent SI units',()=>{
  const sample=(metric_value,unit)=>measuredMetrics({test_type:'drop',metrics:[
    {metric_name:'peak_pen',valid:true,metric_value,unit}
  ]})[0];
  assert.equal(sample(0,'m').value,0);
  assert.equal(sample(.123,'m').value,123);
  assert.equal(sample(.123,'m').unit,'mm');
  for(const val of ['',false,null,NaN,undefined])assert.equal(sample(val,'m').value,null);
  for(const unit of [null,'mm','rad'])assert.equal(sample(0,unit).value,null);
});

test('only pinned Isaac slope runs can compare directions across batches',()=>{
  const a={...base,engine_variant:'native',repeat:1,physics_dt:.002,extra_kind:null,config:{},
    test_type:'incline',condition:'base',batch:'pilot',common_hash:'12345678',source_variant_id:'old'};
  const b={...a,run_id:'b',condition:'yaw90',batch:'new',source_namespace:'new',source_variant_id:'new'};
  assert.ok(canPair(a,b));
  assert.ok(!canPair(a,{...b,source_variant_id:undefined}));
  assert.ok(!canPair(a,{...b,common_hash:'34567890'}));
  assert.ok(!canPair(a,{...b,asset_version:'changed'}));
});
