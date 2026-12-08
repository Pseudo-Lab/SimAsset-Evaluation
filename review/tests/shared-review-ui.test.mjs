import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {test} from 'node:test';
import {runInNewContext} from 'node:vm';
import {t} from '../src/simasset_review/static/i18n.mjs';
import {conditionReason,testLabel} from '../src/simasset_review/static/view-model.mjs';
import {resolveSharedScene,sharedSceneAddress,sharedSceneEntries,SharedSceneRequest,seekSharedScene} from '../src/simasset_review/static/shared-scenes.mjs';

const staticFile=name=>readFile(new URL('../src/simasset_review/static/'+name,import.meta.url),'utf8');
const app=await staticFile('app.js');

function loadFunction(name,context){
  const declaration=app.match(new RegExp('^(?:async )?function '+name+'\\([^\\n]*\\n[\\s\\S]*?^}', 'm'));
  assert.ok(declaration,name);
  return runInNewContext(declaration[0]+'\n'+name,context);
}

test('shared view gives the detail pane one scrollbar and preserves every section height',async()=>{
  const classes=new Set();
  const detail={classList:{toggle(name,enabled){if(enabled)classes.add(name);else classes.delete(name);}},
    replaceChildren(){},setAttribute(){}};
  const controls={};
  const context={view:'assets',generalView:'assets',loading:0,activeDialog:null,sharedSelection:null,
    sharedAvailable:true,clearSharedEvidence(){},localStorage:{setItem(){}},document:{querySelectorAll:()=>[]},
    $:selector=>selector==='#detail'?detail:controls,m:text=>text,setText(){},renderList(){}};
  const setView=loadFunction('setView',context);
  setView('shared');
  assert.ok(classes.has('shared-detail'));
  const stylesheet=await staticFile('workspace.css');
  assert.match(stylesheet,/#detail\.shared-detail\s*\{[^}]*overflow-y:\s*auto\b/);
  assert.match(stylesheet,/#detail\.shared-detail\s*>\s*\*\s*\{[^}]*flex-shrink:\s*0\b/);
  setView('assets');
  assert.equal(classes.size,0);
});

function mockNode(tag,cls='',text){
  return {
    tag,cls,text,children:[],attributes:{},isConnected:true,
    append(...items){this.children.push(...items.filter(Boolean));},
    replaceChildren(...items){this.children=items;},
    setAttribute(name,value){this.attributes[name]=value;},
    querySelectorAll(name){return this.children.flatMap(child=>[...(child.tag===name?[child]:[]),...child.querySelectorAll(name)]);},
    remove(){this.isConnected=false;},
    get childElementCount(){return this.children.length;},
  };
}

test('rapid reselection draws only the current scene and a public hold clears the workspace', async()=>{
  const writer={},row={round_id:'r',variant_id:'v'};
  const file={artifact_id:'a',filename:'clip_visual.mp4',channel:'video',artifact_type:'video',
    references:[{seconds:.2,reasons:['drop:base']},{seconds:.9,reasons:['drop:base','stability']}]};
  const run={run_id:'run',test_type:'drop',condition:'base',seed:0,artifacts:[file]};
  const publication={round_id:'r',asset_hash:'h',outcomes:{pass:2},reasons:[],runs:[run]};
  const detail={run_id:'run',variant_id:'v',asset_version:'h',test_type:'drop',config:{condition:'base'},
    seed:0,artifacts:[file]};
  const waiting=[],drawn=[],root=mockNode('root');
  let refreshed=0;
  const context={
    view:'shared',sharedSelection:row,sharedEvidence:null,
    session:{headers:()=>({}),checkWriter:()=>true},
    sharedPath:(row,resource='shared-review')=>'/api/variants/v/'+resource+'?round_id=r',sameSharedCase:(a,b)=>a===b,
    request(path){
      if(path.includes('review-publication'))return Promise.resolve({state:'waiting'});
      if(path.includes('shared-review'))return Promise.resolve(publication);
      return new Promise(resolve=>waiting.push(resolve));
    },
    showSharedReview(){refreshed++;},
    clearSharedEvidence(){context.sharedEvidence.dispose();context.sharedEvidence=null;},
    node:(tag,text,cls)=>mockNode(tag,cls,text),ui:(tag,text,cls)=>mockNode(tag,cls,text),
    userText:(tag,text)=>mockNode(tag,'',text),
    button(text,invoke,cls){return Object.assign(mockNode('button',cls),{invoke});},
    sharedRunLabel:()=>'Drop test · Base pose · seed 0',sharedSceneTime:(_,seconds)=>seconds,
    reasonText:reasons=>reasons.join(', '),sharedArtifactLabel:()=>'Visual geometry',
    conditionReason,m(){},attribute(){},pruneCharts(){},
    AbortController,URLSearchParams,resolveSharedScene,sharedSceneAddress,sharedSceneEntries,SharedSceneRequest,seekSharedScene,
    renderSharedScene(stage,resolved){drawn.push(resolved.seconds);stage.append(mockNode('video'));},
  };
  const render=loadFunction('renderSharedEvidence',context);
  render(root,row,publication,writer);
  const workspace=root.children[0];
  const [first,second]=workspace.querySelectorAll('button').filter(item=>item.cls==='shared-scene-choice');
  assert.deepEqual(first.children[0].children.map(node=>node.text),['Drop test · Base pose · seed 0','Visual geometry',.2]);
  assert.deepEqual(second.children[0].children.map(node=>node.text),['Drop test · Base pose · seed 0','stability','Visual geometry',.9]);
  assert.equal(first.children[0].children[1].title,file.filename);
  assert.equal(workspace.querySelectorAll('small').find(node=>node.text===run.run_id).text,run.run_id);
  const older=first.invoke(),newer=second.invoke();
  waiting[1](detail);
  await newer;
  waiting[0](detail);
  await older;
  assert.deepEqual(drawn,[.9]);
  assert.equal(first.attributes['aria-pressed'],'false');
  assert.equal(second.attributes['aria-pressed'],'true');
  const video=workspace.querySelectorAll('video')[0];
  let paused=false;
  video.pause=()=>{paused=true;};
  video.load=()=>{};
  video.removeAttribute=()=>{};
  await context.sharedEvidence.revalidate();
  assert.equal(paused,true);
  assert.equal(workspace.isConnected,false);
  assert.equal(refreshed,1);
});

test('the selected clip stays paused at the cited second and one decoder failure leaves the other clip usable',()=>{
  let checks=0,active=true;
  const context={
    node(tag,text,cls){
      const events={};
      return Object.assign(mockNode(tag,cls),{
        addEventListener(name,callback){events[name]=callback;},
        fire(name){events[name]();},
        pause(){this.paused=true;},
      });
    },
    ui:tag=>mockNode(tag),join(){},m:key=>key,attribute(){},seekSharedScene,
    sharedArtifactLabel:artifact=>artifact.filename,
    setText(element,value){element.text=value;},
  };
  const render=loadFunction('sharedSceneVideo',context);
  const visual=render({filename:'clip_visual.mp4',artifact_id:'visual'},.67,false,()=>active,()=>checks++);
  const collision=render({filename:'clip_collision.mp4',artifact_id:'collision'},.67,true,()=>active,()=>checks++);
  const [first]=visual.querySelectorAll('video'),[second]=collision.querySelectorAll('video');
  assert.equal(first.src,'/api/artifacts/visual');
  assert.equal(second.src,'/api/artifacts/collision');
  first.duration=second.duration=1.8;
  first.fire('loadedmetadata');
  second.fire('loadedmetadata');
  assert.equal(first.paused,true);
  assert.equal(first.currentTime,.67);
  assert.equal(second.currentTime,.67);
  first.fire('error');
  assert.equal(first.hidden,true);
  assert.equal(second.hidden,undefined);
  assert.equal(checks,1);
  active=false;
  second.fire('error');
  assert.equal(checks,1);
});

test('scene captions use localized short names and the player heading keeps the full ID in its tooltip',()=>{
  const heading='Settle test · Base pose · seed 0', id='aabbccdd-1111-2222-3333-01234567890a';
  const run={run_id:id};
  const video={filename:'clip_visual.mp4',channel:'video'};
  const collision={filename:'clip_collision.mp4',channel:'video'};
  const series={filename:'timeseries.csv',channel:'asset'};
  for(const [lang,labels] of [
    ['en',['Visual geometry','Collision geometry','Time series']],
    ['ko',['외형 보기','충돌 형상','시계열']],
  ]){
    const context={
      m:key=>t(key,{},lang),testLabel,join:(...parts)=>parts.join(''),
      node:(tag,text,cls)=>mockNode(tag,cls,text),ui:(tag,text,cls)=>mockNode(tag,cls,text),
      sharedRunLabel:()=>heading,sharedSceneTime:()=>'Clip 0.6 s',
      sharedSceneVideo:()=>mockNode('figure'),metricStrip:()=>mockNode('dl'),
    };
    const label=loadFunction('sharedArtifactLabel',context);
    assert.deepEqual([video,collision,series].map(label),labels);
    context.sharedArtifactLabel=label;
    const render=loadFunction('renderSharedScene',context);
    const stage=mockNode('section');
    render(stage,{run,artifact:video,seconds:.6},{},null,()=>true,()=>{});
    const header=stage.children[0];
    assert.deepEqual(header.children.map(node=>node.text),[heading,labels[0],'Clip 0.6 s']);
    assert.equal(header.children[0].title,id);
    assert.equal(header.children[1].title,video.filename);
  }
});
