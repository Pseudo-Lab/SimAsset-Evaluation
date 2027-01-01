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
  const [base,yaw]=body.children[1].children.at(-1).children;
  base.onclick();assert.equal(opened,'r-base');
  yaw.onclick();assert.equal(opened,'r-yaw90');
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

test('gripper evidence opens every distinct run, including seed zero',async()=>{
  const host=new Element(),opened=[];
  const hit=result({status:'off'});
  const finding=(condition,value)=>({...missing(condition),test_type:'pick',seed:0,op:'<',
    label:'관통',unit:'mm',limit:-5,value});
  const rg6=finding('rg6_160',-5.64524),rhp=finding('rhp12_106',-5.69538);
  hit.rubrics[0].findings=[rg6,rhp,{...rg6,label:'두 번째 항목'}];
  mountRubricChecks(host,async()=>hit,{ai:false,openRun:id=>opened.push(id)});
  await host.children[0].onclick();
  const row=host.children[2].children[1],buttons=row.children.at(-1).children;
  assert.equal(buttons.length,2);
  assert.match(buttons[0].all,/RG6 · 시드 0/);
  assert.match(buttons[1].all,/RHP12 · 시드 0/);
  assert.doesNotMatch(row.all,/rg6_160|rhp12_106/);
  buttons.forEach(button=>button.onclick());
  assert.deepEqual(opened,['r-rg6_160','r-rhp12_106']);
  assert.equal(findingLines([rg6,{...rhp,value:rg6.value,limit:-4}]).length,2);
});

test('counts distinguish incomplete evidence from an inapplicable gripper',async()=>{
  const host=new Element(),data=result({status:'off'});
  const coverage=(metric,applicable,valid)=>[{metric,planned:2,applicable,valid}];
  data.rubrics[0].coverage=coverage('settle_time_s',2,2);
  data.rubrics.push({name:'집기 실패',status:'not_run',criterion:'기준',findings:[],coverage:coverage('success',2,1)});
  mountRubricChecks(host,async()=>data);
  const [toggle,,body]=host.children;
  await toggle.onclick();
  assert.match(body.all,/정지 여부 · 예정 2건 · 대상 2건 · 유효 2건/);
  assert.match(body.all,/집기 결과 · 예정 2건 · 대상 2건 · 유효 1건/);
  assert.match(body.children[2].all,/자료 부족/);
  assert.match(body.all,/결과 없음 0개/);
  await toggle.onclick();
  data.rubrics.at(-1).coverage=coverage('success',1,1);
  data.rubrics.at(-1).status='clear';
  await toggle.onclick();
  assert.match(body.all,/집기 결과 · 예정 2건 · 대상 1건 · 유효 1건/);
  assert.doesNotMatch(body.all,/자료 부족/);
});
