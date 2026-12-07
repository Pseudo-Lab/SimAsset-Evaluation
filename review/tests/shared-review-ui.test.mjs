import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {test} from 'node:test';
import {runInNewContext} from 'node:vm';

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
    sharedAvailable:true,localStorage:{setItem(){}},document:{querySelectorAll:()=>[]},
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

test('closing a shared scene restores focus only while its case and session still match',async()=>{
  const writer={};
  let currentWriter=writer,focusCount=0;
  const cleanups=[];
  const context={
    loading:1,sceneTicket:0,view:'shared',
    session:{headers:()=>({}),checkWriter:value=>value===currentWriter},
    request:async()=>({outcomes:{pass:2}}),sharedPath:()=>'/shared-review',
    runBundle:async()=>({d:{},series:{}}),
    openDialog:()=>({body:{append(){}},cleanups}),
    ui(){},join(){},m(){},testLabel(){},conditionLabel(){},metricStrip(){},chartPanel(){},
  };
  const opener={isConnected:true,focus(){assert.equal(this.disabled,false);focusCount++;}};
  const openSharedScene=loadFunction('openSharedScene',context);
  async function openAndClose(change){
    await openSharedScene({}, {}, {channel:'asset'}, writer, opener);
    assert.equal(cleanups.length,1);
    change?.();
    cleanups.pop()();
  }

  await openAndClose();
  assert.equal(focusCount,1);
  await openAndClose(()=>{context.loading++;});
  await openAndClose(()=>{opener.isConnected=false;});
  opener.isConnected=true;
  await openAndClose(()=>{currentWriter=null;});
  assert.equal(focusCount,1);
});
