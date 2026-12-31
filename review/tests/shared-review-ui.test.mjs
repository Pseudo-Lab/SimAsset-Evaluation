import {observationCounts,linkedReasons} from '../src/simasset_review/static/observation-filter.mjs';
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
  const pageRequest=new AbortController();
  const controls={setAttribute(){}};
  const context={pageRequest,detailAbort:new AbortController(),sharedTicket:0,view:'assets',generalView:'assets',loading:0,activeDialog:null,sharedSelection:null,
    sharedAvailable:true,clearSharedEvidence(){},localStorage:{setItem(){}},document:{querySelectorAll:()=>[]},
    $:selector=>selector==='#detail'?detail:controls,m:text=>text,setText(){},renderStats(){},renderList(){}};
  const setView=loadFunction('setView',context);
  setView('shared');
  assert.ok(classes.has('shared-detail'));
  const stylesheet=await staticFile('workspace.css');
  assert.match(stylesheet,/#detail\.shared-detail\s*\{[^}]*overflow-y:\s*auto\b/);
  assert.match(stylesheet,/#detail\.shared-detail\s*>\s*\*\s*\{[^}]*flex-shrink:\s*0\b/);
  setView('assets');
  assert.equal(pageRequest.signal.aborted,true);
  assert.equal(context.detailAbort.signal.aborted,true);
  assert.equal(classes.size,0);
});

function mockNode(tag,cls='',text){
  const events={};
  return {
    tag,cls,text,children:[],attributes:{},isConnected:true,style:{},classList:{add(){}},
    hidden:false,currentTime:0,duration:1.8,
    append(...items){this.children.push(...items.filter(Boolean));},
    replaceChildren(...items){this.children=items;},
    setAttribute(name,value){this.attributes[name]=value;},
    removeAttribute(name){delete this.attributes[name];delete this[name];},
    querySelectorAll(name){return this.children.flatMap(child=>[...(child.tag===name?[child]:[]),...child.querySelectorAll(name)]);},
    remove(){this.isConnected=false;},
    addEventListener(name,callback){events[name]=callback;},
    removeEventListener(name,callback){if(events[name]===callback)delete events[name];},
    fire(name){return events[name]();},
    pause(){this.paused=true;},
    focus(){this.focused=true;},
    load(){},
    get childElementCount(){return this.children.length;},
  };
}

test('rapid reselection draws only the current scene and a public hold clears the workspace', async()=>{
  const writer={},row={round_id:'r',variant_id:'v'};
  const file={artifact_id:'a',filename:'clip_visual.mp4',channel:'video',artifact_type:'video',
    references:[{seconds:.2,reasons:['drop:base']},{seconds:.9,reasons:['drop:base','stability']}]};
  const run={run_id:'run',test_type:'drop',condition:'base',seed:0,artifacts:[file]};
  const scenes=[{run_id:'run',seconds:.2,reviews:1,artifact_ids:['a'],reasons:['drop:base']},
    {run_id:'run',seconds:.9,reviews:2,artifact_ids:['a'],reasons:['drop:base','stability']}];
  const publication={round_id:'r',asset_hash:'h',outcomes:{pass:2},reasons:[],runs:[run],scenes};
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
    conditionReason,m:(key,values)=>values?key.replace('{count}',values.count):key,join:(...parts)=>parts.join(''),
    attribute(){},pruneCharts(){},
    observationCounts,linkedReasons,AbortController,URLSearchParams,resolveSharedScene,sharedSceneAddress,sharedSceneEntries,SharedSceneRequest,seekSharedScene,
    renderSharedScene(stage,resolved){drawn.push(resolved.seconds);stage.append(mockNode('video'));},
  };
  const render=loadFunction('renderSharedEvidence',context);
  render(root,row,publication,writer);
  const workspace=root.children[0];
  const [first,second]=workspace.querySelectorAll('button').filter(item=>item.cls==='shared-scene-choice');
  const texts=choice=>choice.children[0].children.flatMap(node=>node.children.length?node.children.map(child=>child.text):[node.text]);
  assert.deepEqual(texts(first),['Drop test · Base pose · seed 0','1명','Visual geometry',.2]);
  assert.deepEqual(texts(second),['Drop test · Base pose · seed 0','2명','stability','Visual geometry',.9]);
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
  await context.sharedEvidence.revalidate();
  assert.equal(video.paused,true);
  assert.equal(workspace.isConnected,false);
  assert.equal(refreshed,1);
});

test('the selected clip stays paused at the cited second and one decoder failure leaves the other clip usable',async()=>{
  let checks=0,active=true;
  const authorize=async()=>{checks++;return true;};
  const context={
    node:(tag,text,cls)=>mockNode(tag,cls,text),
    ui:tag=>mockNode(tag),join(){},m:key=>key,attribute(){},seekSharedScene,
    sharedArtifactLabel:artifact=>artifact.filename,
    setText(element,value){element.text=value;},
  };
  const render=loadFunction('sharedSceneVideo',context);
  const shown=[],failures=[];
  const events={shown(){shown.push(1);},failed(){failures.push(1);}};
  const visual=render({filename:'clip_visual.mp4',artifact_id:'visual'},.67,false,()=>active,authorize,events);
  const collision=render({filename:'clip_collision.mp4',artifact_id:'collision'},.67,true,()=>active,authorize,events);
  assert.equal(visual.video,visual.querySelectorAll('video')[0]);
  assert.equal(visual.video.controls,false);
  const [first]=visual.querySelectorAll('video'),[second]=collision.querySelectorAll('video');
  assert.equal(first.src,'/api/artifacts/visual');
  assert.equal(second.src,'/api/artifacts/collision');
  first.duration=second.duration=1.8;
  await first.fire('loadedmetadata');
  await second.fire('loadedmetadata');
  assert.equal(first.paused,true);
  assert.equal(first.currentTime,.67);
  assert.equal(second.currentTime,.67);
  assert.equal(shown.length,2);
  await first.fire('error');
  assert.equal(failures.length,1);
  assert.equal(first.hidden,true);
  assert.equal(second.hidden,false);
  assert.equal(checks,3);
  active=false;
  await second.fire('error');
  assert.equal(checks,3);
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
    const context={mountOpinionGroups:(_host,{opinions,render})=>render(opinions,[]),reasonName:()=>'',highlightMemo:(el,text)=>{el.textContent=text;},videoView:()=>mockNode('div','zoom','zoom'),
      m:key=>t(key,{},lang),testLabel,join:(...parts)=>parts.join(''),
      node:(tag,text,cls)=>mockNode(tag,cls,text),ui:(tag,text,cls)=>mockNode(tag,cls,text),
      sharedRunLabel:()=>heading,sharedSceneTime:()=>'Clip 0.6 s',
      sharedSceneVideo:()=>Object.assign(mockNode('figure'),{video:mockNode('video')}),metricStrip:()=>mockNode('dl'),
      playerBar:()=>mockNode('div'),attribute(){},button:(text,invoke,cls)=>Object.assign(mockNode('button',cls,text),{invoke}),
    };
    const label=loadFunction('sharedArtifactLabel',context);
    assert.deepEqual([video,collision,series].map(label),labels);
    context.sharedArtifactLabel=label;
    const render=loadFunction('renderSharedScene',context);
    const stage=mockNode('section');
    render(stage,{run,artifact:video,seconds:.6},{},null,()=>true,()=>{});
    const header=stage.children[0];
    assert.deepEqual(header.children.map(node=>node.text),[heading,labels[0],'Clip 0.6 s','zoom']);
    assert.equal(header.children[0].title,id);
    assert.equal(header.children[1].title,video.filename);
  }
});


function mountEvidence(channel='video',opinions){
  const root=mockNode('root'),row={round_id:'r',variant_id:'v'};
  const files=channel==='video'
    ?[{artifact_id:'visual',filename:'clip_visual.mp4'},{artifact_id:'collision',filename:'clip_collision.mp4'}]
    :[{artifact_id:'series',filename:'timeseries.csv'}];
  const artifacts=files.map(file=>({...file,channel,artifact_type:channel==='video'?'video':'csv',
    references:[{seconds:null,reasons:[]},{seconds:0,reasons:[]},{seconds:.2,reasons:[]},{seconds:.9,reasons:[]}]}));
  const run={run_id:'run',test_type:'drop',condition:'base',seed:0,artifacts};
  const scenes=[.2,.9].map(seconds=>({run_id:'run',seconds,reviews:1,reasons:[],
    artifact_ids:files.map(file=>file.artifact_id)}));
  const publication={round_id:'r',asset_hash:'h',outcomes:{pass:2},reasons:[],runs:[run],scenes,opinions};
  const detail={run_id:'run',variant_id:'v',asset_version:'h',test_type:'drop',config:{condition:'base'},seed:0,artifacts};
  const pending=[];
  let dialog;
  const context={mountOpinionGroups:(_host,{opinions,render})=>render(opinions,[]),reasonName:()=>'',highlightMemo:(el,text)=>{el.textContent=text;},videoView:()=>mockNode('div','zoom','zoom'),
    view:'shared',sharedSelection:row,sharedEvidence:null,
    session:{headers:()=>({}),checkWriter:()=>true},
    sharedPath:(row,resource='shared-review')=>resource,sameSharedCase:(a,b)=>a===b,
    request(path,{signal}){
      if(path==='/api/runs/run')return Promise.resolve(detail);
      if(path.startsWith('/api/runs/run/series'))return Promise.resolve({points:[{t:.2}]});
      return new Promise(resolve=>pending.push({path,signal,resolve}));
    },
    showSharedReview(){},
    clearSharedEvidence(){context.sharedEvidence.dispose();context.sharedEvidence=null;},
    node:(tag,text,cls)=>mockNode(tag,cls,text),ui:(tag,text,cls)=>mockNode(tag,cls,text),
    userText:(tag,text)=>mockNode(tag,'',text),
    button(text,invoke,cls){return Object.assign(mockNode('button',cls,text),{invoke});},
    sharedRunLabel:()=>'',sharedSceneTime:(_,seconds)=>seconds,reasonText:()=>'',conditionReason,m:key=>key,
    outcomes:{pass:'Pass'},badge:()=>mockNode('span'),
    join:(...parts)=>parts.join(''),attribute(){},pruneCharts(){},setText(node,value){node.text=value;},
    metricStrip:()=>mockNode('dl'),chart:()=>Object.assign(mockNode('div','chart'),{
      startAt(seconds){this.start=seconds;},
    }),chartDomain:()=>({}),
    playerBar:()=>mockNode('div','player-bar'),videoTransport:videos=>Object.assign(mockNode('div','compare-transport'),{videos,steps:{onKey(){}}}),
    chartChoices:series=>['first','second'].map(short=>({short,points:series.points})),
    openDialog(){
      dialog?.close();
      dialog=Object.assign(mockNode('dialog'),{
        open:true,
        close(){if(this.open){this.open=false;this.fire('close');}},
      });
      dialog.addEventListener('close',()=>{});
      return {dialog,body:mockNode('div')};
    },
    observationCounts,linkedReasons,AbortController,URLSearchParams,resolveSharedScene,sharedSceneAddress,sharedSceneEntries,SharedSceneRequest,seekSharedScene,
  };
  for(const name of ['sharedArtifactLabel','sharedSceneVideo','openChartBoard','chartPanel','renderSharedScene'])
    context[name]=loadFunction(name,context);
  loadFunction('renderSharedEvidence',context)(root,row,publication,{});
  const workspace=root.children[0];
  const openChoice=async (button,fresh=publication)=>{
    const selected=button.invoke();
    await new Promise(setImmediate);
    const check=pending.shift();
    assert.equal(check.path,'shared-review');
    check.resolve(fresh);
    await selected;
  };
  const choose=index=>openChoice(workspace.querySelectorAll('button')
    .filter(item=>item.cls==='shared-scene-choice')[index]);
  return {context,workspace,choose,openChoice,publication,pending,dialog:()=>dialog};
}

test('held publication blocks metadata from seeking or exposing a video',async()=>{
  const {workspace,choose,pending}=mountEvidence();
  await choose(0);
  const [video]=workspace.querySelectorAll('video');
  const loaded=video.fire('loadedmetadata');
  assert.equal(video.currentTime,0);
  assert.equal(video.hidden,true);
  assert.equal(workspace.querySelectorAll('a').length,0);
  assert.equal(pending.length,1);
  const check=pending.shift();
  assert.equal(check.path,'shared-review');
  check.resolve({round_id:'r',status:'waiting'});
  await loaded;
  assert.equal(video.currentTime,0);
  assert.equal(workspace.isConnected,false);
});

test('simultaneous metadata shares an in-flight check that cannot reveal an old selection',async()=>{
  const {workspace,choose,pending,publication}=mountEvidence();
  await choose(0);
  const [visual,collision]=workspace.querySelectorAll('video');
  const first=visual.fire('loadedmetadata'),second=collision.fire('loadedmetadata');
  assert.equal(pending.length,1);
  const check=pending.shift();
  await choose(1);
  assert.equal(check.signal.aborted,true);
  check.resolve(publication);
  await Promise.all([first,second]);
  for(const video of [visual,collision]){
    assert.equal(video.currentTime,0);
    assert.equal(video.hidden,true);
  }
  assert.equal(workspace.isConnected,true);
  const current=workspace.querySelectorAll('video');
  const ready=current.map(video=>video.fire('loadedmetadata'));
  assert.equal(pending.length,1);
  pending.shift().resolve(publication);
  await Promise.all(ready);
  for(const video of current){
    assert.equal(video.currentTime,.9);
    assert.equal(video.hidden,false);
    assert.equal(video.paused,true);
  }
});

test('a pending metadata response cannot reveal a video after the poll detects a hold',async()=>{
  const {context,workspace,choose,pending,publication}=mountEvidence();
  await choose(0);
  const [video]=workspace.querySelectorAll('video');
  const loaded=video.fire('loadedmetadata');
  const metadata=pending.shift();
  const poll=context.sharedEvidence.revalidate();
  const check=pending.shift();
  assert.equal(check.path,'review-publication');
  check.resolve({state:'waiting'});
  await poll;
  assert.equal(workspace.isConnected,false);
  assert.equal(metadata.signal.aborted,true);
  metadata.resolve(publication);
  await loaded;
  assert.equal(video.hidden,true);
  assert.equal(video.currentTime,0);
});

test('later metadata verifies again and invalidates the stage when a frozen file changes',async()=>{
  const {workspace,choose,pending,publication}=mountEvidence();
  await choose(0);
  const [visual,collision]=workspace.querySelectorAll('video');
  const first=visual.fire('loadedmetadata');
  assert.equal(pending.length,1);
  pending.shift().resolve(publication);
  await first;
  assert.equal(visual.currentTime,.2);
  assert.equal(collision.hidden,true);
  const second=collision.fire('loadedmetadata');
  assert.equal(pending.length,1);
  const [run]=publication.runs;
  pending.shift().resolve({...publication,runs:[{...run,artifacts:[run.artifacts[0]]}]});
  await second;
  assert.equal(collision.currentTime,0);
  assert.equal(workspace.isConnected,false);
});

test('a new publication round cannot authorize an old video even with the same files',async()=>{
  const {workspace,choose,pending,publication}=mountEvidence();
  await choose(0);
  const [video]=workspace.querySelectorAll('video');
  const loaded=video.fire('loadedmetadata');
  pending.shift().resolve({...publication,round_id:'next'});
  await loaded;
  assert.equal(video.hidden,true);
  assert.equal(video.currentTime,0);
  assert.equal(workspace.isConnected,false);
});

test('scene chart board closes on reselection and on hold without closing another board',async()=>{
  const {context,workspace,choose,pending,dialog}=mountEvidence('asset');
  const expand=()=>workspace.querySelectorAll('button').find(item=>item.cls==='text-button chart-expand').invoke();
  await choose(0);
  expand();
  const first=dialog();
  assert.equal(first.open,true);
  await choose(1);
  assert.equal(first.open,false);

  expand();
  const second=dialog();
  const recheck=context.sharedEvidence.revalidate();
  pending.shift().resolve({state:'waiting'});
  await recheck;
  assert.equal(second.open,false);
  assert.equal(workspace.isConnected,false);

  const other=mountEvidence('asset');
  await other.choose(0);
  other.workspace.querySelectorAll('button').find(item=>item.cls==='text-button chart-expand').invoke();
  const regularChart=other.context.chartPanel({points:[{t:.2}]},null);
  regularChart.querySelectorAll('button').find(item=>item.cls==='text-button chart-expand').invoke();
  const outside=other.dialog();
  other.context.clearSharedEvidence();
  assert.equal(outside.open,true);
});

test('both clips of a scene share the run view player row, shown only after both are authorized',async()=>{
  const {workspace,choose,pending,publication}=mountEvidence();
  await choose(1);
  const [transport]=workspace.querySelectorAll('div').filter(item=>item.cls==='compare-transport');
  const videos=workspace.querySelectorAll('video');
  assert.ok(transport.videos.length===2&&transport.videos.every((video,i)=>video===videos[i]));
  assert.equal(transport.hidden,true);
  const back=transport.children.find(item=>item.text==='기록 시점으로');
  assert.ok(back);
  const loaded=videos.map(video=>video.fire('loadedmetadata'));
  pending.shift().resolve(publication);
  await Promise.all(loaded);
  assert.equal(transport.hidden,false);
  videos.forEach(video=>{video.currentTime=0;});
  back.invoke();
  assert.deepEqual(videos.map(video=>video.currentTime),[.9,.9]);
});

test('a clip that fails before its companion appears still leaves the companion with controls',async()=>{
  const {workspace,choose,pending,publication}=mountEvidence();
  await choose(0);
  const [transport]=workspace.querySelectorAll('div').filter(item=>item.cls==='compare-transport');
  const [visual,collision]=workspace.querySelectorAll('video');
  const failing=collision.fire('error');
  const loaded=visual.fire('loadedmetadata');
  while(pending.length)pending.shift().resolve(publication);
  await Promise.all([failing,loaded]);
  while(pending.length)pending.shift().resolve(publication);
  await new Promise(setImmediate);
  assert.equal(collision.hidden,true);
  assert.equal(visual.hidden,false);
  assert.equal(visual.controls,true);
  assert.equal(transport.hidden,true);
});


function citedOpinion(id,points){
  return {reviewer_id:id,reviewer_name:id,outcome:'pass',memo:'Video 0.2 s',evidence_points:points};
}

function authorButtons(workspace,index){
  const group=workspace.querySelectorAll('ul').find(item=>item.cls==='shared-findings shared-opinions');
  return group.children[index].querySelectorAll('button');
}

test('each public opinion opens its own exact file and recorded second',async()=>{
  const point=(artifact_id,seconds)=>({run_id:'run',artifact_id,seconds});
  const {workspace,openChoice,pending,publication}=mountEvidence('video',[
    citedOpinion('a',[point('collision',0)]),citedOpinion('b',[point('collision',.9)]),
  ]);
  const stage=workspace.children[1];
  for(const [index,seconds] of [0,.9].entries()){
    const [button]=authorButtons(workspace,index);
    await openChoice(button);
    assert.equal(stage.focused,true);
    assert.equal(button.attributes['aria-pressed'],'true');
    const videos=stage.querySelectorAll('video');
    assert.deepEqual(videos.map(video=>video.src),['/api/artifacts/collision']);
    const [video]=videos;
    video.currentTime=.4;
    const loaded=video.fire('loadedmetadata');
    pending.shift().resolve(publication);
    await loaded;
    assert.equal(video.currentTime,seconds);
    assert.equal(video.paused,true);
  }
  assert.equal(authorButtons(workspace,0)[0].attributes['aria-pressed'],'false');
});

test('an untimed opinion opens only its file and legacy opinions have no inferred links',async()=>{
  const {workspace,openChoice,pending,publication}=mountEvidence('video',[
    citedOpinion('untimed',[{run_id:'run',artifact_id:'visual',seconds:null}]),
    citedOpinion('legacy',undefined),
    citedOpinion('unmatched',[{run_id:'other-run',artifact_id:'visual',seconds:.2},
      {run_id:'run',artifact_id:'missing-file',seconds:.2},{run_id:'run',artifact_id:'visual',seconds:.7}]),
  ]);
  assert.equal(authorButtons(workspace,1).length,0);
  assert.equal(authorButtons(workspace,2).length,0);
  const [untimed]=authorButtons(workspace,0);
  await openChoice(untimed);
  const stage=workspace.children[1],videos=stage.querySelectorAll('video');
  assert.deepEqual(videos.map(video=>video.src),['/api/artifacts/visual']);
  const [video]=videos;
  video.currentTime=.4;
  const loaded=video.fire('loadedmetadata');
  pending.shift().resolve(publication);
  await loaded;
  assert.equal(video.hidden,false);
  assert.equal(video.currentTime,.4);
  assert.ok(!stage.querySelectorAll('button').some(button=>button.text==='기록 시점으로'));
});

test('an opinion with a series citation selects the recorded simulation time',async()=>{
  const {workspace,openChoice}=mountEvidence('asset',[
    citedOpinion('a',[{run_id:'run',artifact_id:'series',seconds:.2}]),
  ]);
  await openChoice(authorButtons(workspace,0)[0]);
  const stage=workspace.children[1];
  const [plot]=stage.querySelectorAll('div').filter(item=>item.cls==='chart');
  assert.equal(plot.start,.2);
  assert.equal(stage.querySelectorAll('a')[0].href,'/api/artifacts/series');
});

test('the same aggregate point from a different author cannot authorize an opinion jump',async()=>{
  const point={run_id:'run',artifact_id:'visual',seconds:.2};
  const {workspace,openChoice,publication}=mountEvidence('video',[citedOpinion('a',[point])]);
  const [button]=authorButtons(workspace,0);
  await openChoice(button,{...publication,opinions:[citedOpinion('b',[point])]});
  assert.equal(workspace.isConnected,false);
  assert.equal(workspace.querySelectorAll('video').length,0);
});

test('media readiness checks the author again after the initial selection was allowed',async()=>{
  const point={run_id:'run',artifact_id:'visual',seconds:.9};
  const {workspace,openChoice,pending,publication}=mountEvidence('video',[citedOpinion('a',[point])]);
  await openChoice(authorButtons(workspace,0)[0]);
  const [video]=workspace.querySelectorAll('video');
  const loaded=video.fire('loadedmetadata');
  pending.shift().resolve({...publication,opinions:[citedOpinion('other',[point])]});
  await loaded;
  assert.equal(workspace.isConnected,false);
  assert.equal(video.currentTime,0);
  assert.equal(video.hidden,true);
});

test('late media and polling respect withdrawal of named opinions even if aggregates remain public',async()=>{
  const point={run_id:'run',artifact_id:'visual',seconds:.2};
  const {workspace,context,openChoice,pending,publication}=mountEvidence('video',[citedOpinion('a',[point])]);
  await openChoice(authorButtons(workspace,0)[0]);
  const [video]=workspace.querySelectorAll('video');
  const loaded=video.fire('loadedmetadata');
  const metadataCheck=pending.shift();
  const poll=context.sharedEvidence.revalidate();
  assert.equal(pending[0].path,'shared-review');
  pending.shift().resolve({...publication,opinions:undefined});
  await poll;
  assert.equal(metadataCheck.signal.aborted,true);
  metadataCheck.resolve(publication);
  await loaded;
  assert.equal(workspace.isConnected,false);
  assert.equal(video.hidden,true);
  assert.equal(video.currentTime,0);
});


for(const [kind,evidence] of [['no selected evidence',[]],['no evidence field in the legacy API',undefined]]){
  test(`named opinions clear when only anonymous publication remains (${kind})`,async()=>{
    const {workspace,context,pending,publication}=mountEvidence('video',[
      citedOpinion('one',evidence),citedOpinion('two',evidence),
    ]);
    assert.equal(authorButtons(workspace,0).length,0);
    assert.equal(authorButtons(workspace,1).length,0);

    const unchanged=context.sharedEvidence.revalidate();
    assert.equal(pending[0].path,'shared-review');
    pending.shift().resolve(structuredClone(publication));
    await unchanged;
    assert.equal(workspace.isConnected,true);

    const reopened=context.sharedEvidence.revalidate();
    assert.equal(pending[0].path,'shared-review');
    const {opinions,...anonymous}=publication;
    pending.shift().resolve(anonymous);
    await reopened;
    assert.equal(workspace.isConnected,false);
  });
}

for(const [field,value] of [
  ['reviewer_id','another'],['reviewer_name','renamed'],['outcome','fail'],
  ['reasons',['motion']],['memo','new text'],
]){
  test(`a changed public opinion field (${field}) clears the stale opinion`,async()=>{
    const {workspace,context,pending,publication}=mountEvidence('video',[citedOpinion('a',[])]);
    const check=context.sharedEvidence.revalidate();
    assert.equal(pending[0].path,'shared-review');
    pending.shift().resolve({...publication,opinions:[{...publication.opinions[0],[field]:value}]});
    await check;
    assert.equal(workspace.isConnected,false);
  });
}

test('an untimed opinion still requires its file to have an untimed public reference',async()=>{
  const point={run_id:'run',artifact_id:'visual',seconds:null};
  const {workspace,openChoice,publication}=mountEvidence('video',[citedOpinion('a',[point])]);
  const fresh=structuredClone(publication);
  fresh.runs[0].artifacts[0].references=fresh.runs[0].artifacts[0].references.filter(ref=>ref.seconds!==null);
  await openChoice(authorButtons(workspace,0)[0],fresh);
  assert.equal(workspace.isConnected,false);
  assert.equal(workspace.querySelectorAll('video').length,0);
});


test('polling removes an untimed opinion link whose public reference disappeared',async()=>{
  const point={run_id:'run',artifact_id:'visual',seconds:null};
  const {workspace,context,pending,publication}=mountEvidence('video',[citedOpinion('a',[point])]);
  const fresh=structuredClone(publication);
  fresh.runs[0].artifacts[0].references=fresh.runs[0].artifacts[0].references.filter(ref=>ref.seconds!==null);
  const check=context.sharedEvidence.revalidate();
  assert.equal(pending[0].path,'shared-review');
  pending.shift().resolve(fresh);
  await check;
  assert.equal(workspace.isConnected,false);
});

test('catalog refresh never replaces a shared scene with the first asset',async()=>{
  const opened=[],requests=[],groups=[{variant_id:'variant',source_namespace:'sample',runs:10}];
  const control={setAttribute(){},removeAttribute(){},value:'',open:false};
  const context={
    view:'shared',loading:0,refreshTicket:0,indexReady:false,activeAsset:null,active:null,runGroups:[],protectedVariants:new Set(),
    $:selector=>selector==='#search'?{value:''}:control,request:async path=>{requests.push(path);return {groups,assets:[],target:{variant_id:'variant'}};},
    optionFilter(){},renderStats(){},renderList(){},showEmpty(){},
    showAsset:(...args)=>opened.push(args),notice:message=>assert.fail(message),
  };
  const refresh=loadFunction('refresh',context);
  await refresh();
  assert.deepEqual(opened,[]);
  assert.equal(context.runGroups[0],groups[0]);
  context.view='assets';
  await refresh();
  assert.deepEqual(opened,[]);
  assert.deepEqual(requests,['/api/asset-index','/api/asset-index']);
  context.active='first';
  await refresh();
  assert.deepEqual(opened,[['variant','first']]);
});

test('team evidence keeps timestamps visible and removable across tests and collapsed files',()=>{
  const node=(tag,text,cls)=>{
    const el=mockNode(tag,cls,text);
    el.dataset={};
    if(tag==='select')el.options=el.children;
    if(tag==='input')Object.defineProperty(el,'valueAsNumber',{get:()=>Number(el.value)});
    return el;
  };
  const pickerFor=loadFunction('teamEvidencePicker',{
    node,ui:node,userText:node,option:(label,value)=>Object.assign(node('option',label),{value}),
    button:(text,invoke)=>Object.assign(node('button',text),{invoke}),
    attribute(){},setText:(el,text)=>{el.text=text;},m:t,join:(...parts)=>parts.join(''),
    testLabel,conditionText:run=>run.condition,
  });
  const runs=['drop','settle'].map(test_type=>({
    test_type,condition:'base',seed:0,artifacts:[{artifact_id:test_type,filename:'clip.mp4',channel:'video'}],
  }));
  const draft={evidence_ids:['drop'],evidence_points:[{artifact_id:'drop',seconds:0}]};
  const controls=pickerFor(runs,draft),{picker,selected,filter}=controls;
  controls.update('fail');
  const [title,,list]=picker.children,[drop,settle]=picker.querySelectorAll('input');
  const [clip,next]=selected.querySelectorAll('input');
  const snapshot=()=>JSON.parse(JSON.stringify(controls.read()));
  assert.ok(!picker.open);
  assert.match(title.text,/2개 중 1개/);
  assert.equal(clip.disabled,false);
  assert.equal(next.disabled,true);
  assert.deepEqual(snapshot(),draft);
  controls.reveal();
  assert.ok(picker.open&&title.focused);
  filter.value='settle';filter.onchange();
  assert.deepEqual(list.children.map(el=>el.hidden),[true,false]);
  assert.deepEqual(snapshot(),draft);
  settle.checked=true;controls.update('fail');
  next.value='0.125';picker.open=false;
  assert.deepEqual(snapshot().evidence_points,[...draft.evidence_points,{artifact_id:'settle',seconds:0.125}]);
  drop.click=()=>{drop.checked=false;controls.update('fail');};
  selected.querySelector=()=>null;
  selected.querySelectorAll('button')[0].invoke();
  assert.equal(clip.disabled,true);
  assert.equal(selected.children[0].hidden,true);
  assert.deepEqual(snapshot(),{evidence_ids:['settle'],evidence_points:[{artifact_id:'settle',seconds:0.125}]});
});

test('the metrics table mounts every row and keeps zero, invalid and text readings distinct',()=>{
  const node=(tag,text,cls)=>mockNode(tag,cls,text);
  const render=loadFunction('metricsTable',{node,ui:node,m:key=>key,attribute(){}});
  const table=render({metrics:[
    {metric_name:'start',metric_value:0,unit:'m',raw_value:'0.0',raw_unit:'mm',valid:true},
    {metric_name:'gap',metric_value:null,unit:'m',raw_value:'',raw_unit:'mm',valid:false,invalid_reason:'source_missing_or_undefined'},
    {metric_name:'joint',metric_text:'rail',unit:'1',raw_value:'rail',valid:true},
    {metric_name:'empty',metric_value:null,metric_text:null,valid:true},
  ]});
  const body=table.querySelectorAll('tbody')[0];
  const content=el=>el.text??el.children.map(content).join('');
  assert.deepEqual(body.children.map(row=>row.children.map(content)),[
    ['start','0 m','0.0 mm','유효'],['gap','—','—','미측정'],
    ['joint','rail','rail','유효'],['empty','—','—','미측정'],
  ]);
});

test('review queues explain disabled states without revealing a different reviewer’s assignment',()=>{
  const mine=mockNode('button'),shared=mockNode('button'),note=mockNode('p');
  const session={enabled:false,reviewers:[]};
  const context={session,myQueue:{rounds:[]},sharedAvailable:false,reviewAccess:{mine:'unassigned',shared:'locked'},
    $:s=>s==='#review-access'?note:s.includes('mine')?mine:shared,m:v=>()=>v,
    attribute(){},setText:(e,v)=>{e.text=v();}};
  const update=loadFunction('showReviewAccess',context);
  update();
  assert.ok(!mine.hidden&&!shared.hidden&&mine.disabled&&shared.disabled);
  assert.equal(note.text,'평가자별 작업이 꺼져 있습니다.');
  Object.assign(session,{enabled:true,browser:'browser',reviewers:[{name:'Other reviewer'}]});
  update();
  assert.equal(note.text,'평가자를 선택하면 배정된 작업을 확인할 수 있습니다.');
  session.writer={reviewer_id:'owner'};
  context.myQueue.rounds=[{round_id:'private'}];
  update();
  assert.equal(mine.disabled,false);
  assert.equal(shared.disabled,true);
  assert.equal(note.text,'locked');
  context.sharedAvailable=true;
  update();
  assert.ok(!shared.disabled&&note.hidden);
});
