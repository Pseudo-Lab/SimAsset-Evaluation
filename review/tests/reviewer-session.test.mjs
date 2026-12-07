import {test} from 'node:test';
import assert from 'node:assert/strict';
import {webcrypto} from 'node:crypto';
import {ReviewerSession,canReviseRun,revisionBase} from '../src/simasset_review/static/reviewer-session.mjs';
import {t} from '../src/simasset_review/static/i18n.mjs';

globalThis.crypto??=webcrypto;
const A={reviewer_id:'demo-a',name:'시범 A'}, B={reviewer_id:'demo-b',name:'시범 B'};
const TOKEN='X-Reviewer-Session', BROWSER='X-Reviewer-Browser';
const yes=()=>true;
function storage(){
  const values=new Map();
  return {values,getItem:key=>values.get(key)??null,setItem:(key,value)=>values.set(key,value),removeItem:key=>values.delete(key)};
}
function tab(localStorage=storage(),sessionStorage=storage()){
  const events={},timers=new Map(),warnings=[],errors=[],calls=[];
  const host={localStorage,sessionStorage,addEventListener:(event,callback)=>events[event]=callback,
    setTimeout(fn,delay){timers.set(fn,delay);return fn;},clearTimeout(fn){timers.delete(fn);}};
  const ui={changes:0,changed:()=>ui.changes++,warn:flag=>warnings.push(flag),failed:msg=>errors.push(msg)};
  const request=async(path,options)=>{
    const {headers,body,method='GET'}=options;
    calls.push({path,headers,method,data:body?JSON.parse(body):null});
    if(path.endsWith('/judgments'))return {judgment_id:'saved'};
    if(method==='DELETE')return {session:null};
    const person=(body?JSON.parse(body).reviewer_id:headers[TOKEN])===B.reviewer_id?B:A;
    const session={...person,expires_in:3600};
    if(path.endsWith('/activity'))return session;
    if(method==='POST')return {token:person.reviewer_id,session};
    return {enabled:true,reviewers:[A,B],session:headers[TOKEN]?session:null};
  };
  const session=new ReviewerSession(request,ui,host);
  return {session,host,events,ui,calls,warnings,errors,timers};
}

test('legacy writes remain free text and do not send pilot headers',async()=>{
  const {session,host,calls}=tab();
  const request=session.request;
  session.request=async()=>({enabled:false});
  await session.open();
  assert.equal(session.enabled,false);
  session.request=request;
  await session.save(session.writer,'/api/runs/r/judgments',{reviewer:'  가상  '});
  assert.deepEqual(calls[0].headers,{'Content-Type':'application/json'});
  assert.equal(calls[0].data.reviewer,'가상');
  assert.equal(host.localStorage.getItem('simasset-reviewer'),'가상');
});

test('the active page gives a new tab no credential and hands off only on navigation',async()=>{
  const {session,host,events,calls}=tab();
  host.localStorage.setItem('simasset-reviewer',A.name);
  await session.open();
  assert.equal(session.writer,null);
  assert.equal(await session.save(null,'/api/runs/r/judgments',{}),null);
  assert.equal(calls.length,1);
  await session.change(A.reviewer_id,yes);
  assert.equal(host.sessionStorage.values.size,0);
  assert.equal(host.localStorage.getItem('simasset-reviewer'),A.name);
  assert.ok(![...host.localStorage.values.values()].includes(session.writer.token));
  const other=tab(host.localStorage);
  await other.session.open();
  assert.equal(other.session.writer,null);
  assert.equal(other.session.browser,session.browser);
  events.pagehide();
  const reload=tab(host.localStorage,host.sessionStorage);
  await reload.session.open();
  assert.deepEqual(reload.session.writer,session.writer);
  assert.equal(reload.calls[0].headers[TOKEN],session.writer.token);
  assert.equal(host.sessionStorage.values.size,0);
  assert.ok(!calls.some(c=>c.path.includes(session.writer.token)));
});

test('an opener copy or rejected handoff never activates a name',async()=>{
  const original=tab();
  await original.session.open();await original.session.change(A.reviewer_id,yes);
  for(const copied of [true,false]){
    original.events.pagehide();
    const next=tab(original.host.localStorage,original.host.sessionStorage);
    if(copied)next.host.opener={};
    else next.session.request=async()=>({enabled:true,reviewers:[A,B],session:null});
    await next.session.open();
    assert.equal(next.session.writer,null);
    if(copied)assert.equal(next.calls[0].headers[TOKEN],undefined);
    else assert.equal(next.errors.length,1);
  }
});

test('cancelling a switch or end preserves the writer and drafts; old forms cannot save after switching',async()=>{
  const {session,calls,ui}=tab();
  await session.open();await session.change(A.reviewer_id,yes);
  const first=session.writer;
  for(const id of [B.reviewer_id,null]){
    assert.equal(await session.change(id,()=>false),false);
    assert.equal(session.writer,first);
    assert.equal(ui.changes,1);
    assert.equal(calls.length,2);
  }
  await session.change(B.reviewer_id,yes);
  assert.equal(ui.changes,2);
  for(const path of ['/api/runs/r/judgments','/api/variants/v/judgments']){
    assert.equal(await session.save(first,path,{reviewer:A.name}),null);
    await session.save(session.writer,path,{reviewer:A.name});
  }
  const writes=calls.filter(c=>c.path.endsWith('/judgments'));
  assert.equal(writes.length,2);
  for(const call of writes){
    assert.equal(call.data.reviewer,B.name);
    assert.equal(call.headers[TOKEN],session.writer.token);
    assert.equal(call.headers[BROWSER],session.browser);
  }
  await session.change(null,yes);
  assert.equal(calls.at(-1).method,'DELETE');
  assert.equal(session.writer,null);
  assert.equal(ui.changes,3);
});

test('a late save response cannot restore a previous draft, even after switching back',async()=>{
  const {session}=tab();await session.open();await session.change(A.reviewer_id,yes);
  let finish;
  const request=session.request;
  session.request=(path,options)=>path.endsWith('/judgments')?new Promise(resolve=>finish=resolve):request(path,options);
  const save=session.save(session.writer,'/api/runs/r/judgments',{reviewer:A.name});
  await session.change(B.reviewer_id,yes);await session.change(A.reviewer_id,yes);
  finish({judgment_id:'old'});
  assert.equal(await save,null);
});

for(const path of ['/api/runs/r/judgments','/api/variants/v/judgments']){
  test(`a committed save response received after expiry is ignored for ${path}`,async t=>{
    let now=1_000_000;
    t.mock.method(Date,'now',()=>now);
    const {session,ui}=tab();
    await session.open();await session.change(A.reviewer_id,yes);
    const writer=session.writer;
    const request=session.request;
    let finish, writes=0;
    session.request=(url,options)=>{
      if(url!==path)return request(url,options);
      writes++;
      return new Promise(resolve=>{finish=resolve;});
    };
    const saving=session.save(writer,path,{reviewer:A.name});
    // A rerendered form for this target must wait for the pending request.
    assert.equal(await session.save(writer,path,{reviewer:A.name}),null);
    now=session.deadline;
    // Advance the clock without running the expiry timer.
    finish({judgment_id:'committed'});
    assert.equal(await saving,null);
    assert.equal(session.writer,null);
    assert.equal(ui.changes,2);
    assert.equal(await session.save(writer,path,{reviewer:A.name}),null);
    assert.equal(writes,1);
  });
}

test('storage and focus recheck without sending activity; a stale tab drops its writer',async()=>{
  const {session,events,ui,calls}=tab();await session.open();await session.change(A.reviewer_id,yes);
  session.lastTouch=0;
  events.focus();events.input({isTrusted:false});events.pageshow({persisted:true});
  assert.equal(calls.at(-1).method,'GET');
  assert.equal(calls.filter(c=>c.path.endsWith('/activity')).length,0);
  events.keydown({isTrusted:true});events.input({isTrusted:true});
  assert.equal(calls.filter(c=>c.path.endsWith('/activity')).length,1);
  session.request=async()=>({enabled:true,session:null});
  events.storage({key:'simasset-review-changed'});
  await new Promise(setImmediate);
  assert.equal(session.writer,null);
  assert.equal(ui.changes,2);
});

test('the timer warns five minutes before expiry and blocks a delayed submit',async t=>{
  let now=1_000_000;
  t.mock.method(Date,'now',()=>now);
  const {session,timers,warnings,calls}=tab();await session.open();await session.change(A.reviewer_id,yes);
  const [[tick,delay]]=timers;
  assert.equal(delay,55*60_000);
  now+=delay;tick();
  assert.equal(warnings.at(-1),true);
  now+=5*60_000;
  assert.equal(await session.save(session.writer,'/api/runs/r/judgments',{}),null);
  assert.equal(calls.length,2);
  assert.equal(session.writer,null);
});

test('a rejected token clears the selection but a normal write conflict does not',async()=>{
  const {session}=tab();await session.open();await session.change(A.reviewer_id,yes);
  const writer=session.writer;
  let status=409;
  session.request=async()=>{throw Object.assign(Error('rejected'),{status});};
  await assert.rejects(session.save(writer,'/api/variants/v/judgments',{}),/rejected/);
  assert.equal(session.writer,writer);
  status=403;
  assert.equal(await session.save(writer,'/api/variants/v/judgments',{}),null);
  assert.equal(session.writer,null);
});

test('history ownership uses IDs and a draft keeps the previous ID it actually saw',()=>{
  const legacy={reviewer:A.name,reviewer_id:null};
  assert.equal(canReviseRun(null,A),false);
  assert.equal(canReviseRun({},A),false);
  assert.equal(canReviseRun({},legacy),true);
  assert.equal(canReviseRun({},{reviewer:A.name}),true);
  assert.equal(canReviseRun(A,legacy),false);
  assert.equal(canReviseRun(A,B),false);
  assert.equal(canReviseRun(A,{reviewer_id:A.reviewer_id,reviewer:'old display name'}),true);
  for(const field of ['latest_judgment_id','supersedes_judgment_id']){
    assert.equal(revisionBase(A,{},field,'new'),'new');
    assert.equal(revisionBase(A,{[field]:null},field,'new'),null);
    assert.equal(revisionBase(A,{[field]:'previous'},field,'new'),'previous');
  }
  for(const lang of ['ko','en'])for(const label of ['{reviewer} · 실행 판정 저장','{reviewer} · 에셋 판정 저장']){
    const reviewer='🧪'.repeat(100);
    assert.ok(t(label,{reviewer},lang).includes(reviewer));
  }
});
