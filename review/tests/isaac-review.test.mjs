import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {runInNewContext} from 'node:vm';
import {chartChoices,chartDomain,comparisonContext,comparisonOptions} from '../src/simasset_review/static/comparison.mjs';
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
    },comparisonOptions,comparisonContext,chartChoices,chartDomain,knownEngine,engineNames,executionLabel,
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
