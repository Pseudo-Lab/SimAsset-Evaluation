import test from 'node:test';
import assert from 'node:assert/strict';

class Element {
  children=[];isConnected=true;dataset={};
  setAttribute(k,v){this[k]=v;}
  append(...items){this.children.push(...items);}
  replaceChildren(...items){this.children=items;}
  get all(){return [this.textContent??'',...this.children.map(child=>child.all??child.nodeValue??'')].join('\n');}
}
globalThis.document={documentElement:{lang:'ko'},createElement:()=>new Element(),createTextNode:text=>({nodeValue:text})};
const {mountRubricChecks,findingLines}=await import('../src/simasset_review/static/review-hints.mjs');

const missing=condition=>({run_id:'r-'+condition,test_type:'incline',condition,label:'제한 시간 안에 멈춘 기록 없음',op:'missing',value:null,unit:null,limit:null});
const result=ai=>({ai,rubrics:[
  {rubric_id:'not_settling',name:'멈추지 않음·떨림',criterion:'기준',status:'hit',findings:[missing('base'),missing('yaw90')]},
  {rubric_id:'penetration',name:'깊은 관통',criterion:'기준',status:'clear',findings:[{...missing('base'),test_type:'drop',label:'낙하 관통',op:'>',value:15.1366,unit:'mm',limit:30}]},
  {rubric_id:'size_off',name:'크기 이상',criterion:'지나치게 크거나 작다',status:'video',findings:[]},
]});

test('findings join conditions and state the limit',()=>{
  const {rubrics:[hit,clear]}=result();
  assert.deepEqual(findingLines(hit.findings).map(line=>line()),['빗면 검사 · 기본 자세, 90° 돌려 놓기: 제한 시간 안에 멈춘 기록 없음']);
  assert.match(findingLines(clear.findings)[0](),/낙하 관통 15.1 mm \(관심 기준 30 mm 초과\)/);
});

test('nothing loads before a click, a closed panel discards its response, and AI failure keeps the checks',async()=>{
  const host=new Element();
  let calls=0,finish,opened;
  mountRubricChecks(host,()=>{calls++;return new Promise(resolve=>{finish=resolve;});},
    {ai:true,outcomes:{pass:5,fail:2},team:{outcome:'fail',rubrics:['멈추지 않음·떨림']},openRun:id=>{opened=id;}});
  const [toggle,,body]=host.children;
  assert.equal(calls,0);assert.ok(body.hidden);
  const closed=toggle.onclick();
  await toggle.onclick();
  finish(result({status:'off'}));await closed;
  assert.ok(body.hidden);assert.equal(body.children.length,1);
  const next=toggle.onclick();
  finish(result({status:'ok',main_rubric:'not_settling',summary:'요약 문장',look_for:'끝 장면'}));await next;
  assert.match(body.all,/요약 문장/);assert.match(body.all,/통과 5 · 불통과 2 · 보류 0/);
  body.children[1].children.at(-1).onclick();
  assert.equal(opened,'r-base');
  await toggle.onclick();
  const failed=toggle.onclick();
  finish(result({status:'unavailable'}));await failed;
  assert.match(body.all,/AI 의견을 불러오지 못했습니다/);assert.match(body.all,/멈춘 기록 없음/);
  await toggle.onclick();
  const expired=toggle.onclick();
  finish(result({status:'key_rejected'}));await expired;
  assert.match(body.all,/키가 만료되었거나 거부/);assert.match(body.all,/멈춘 기록 없음/);
  assert.equal(calls,4);
});
