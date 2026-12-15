// Operator page: roster, round setup and round status. Every write goes through the
// same server functions as `simasset-review reviewers` and `review-rounds`.
import {m,setText,attribute,initializeLanguage,dateText} from './i18n.mjs';
import {buildRound,defaultTargets,runChoices,roundState} from './ops-model.mjs';

const $=selector=>document.querySelector(selector);
function node(tag,text,className){const e=document.createElement(tag);if(className)e.className=className;if(text!==undefined)setText(e,text);return e;}
const ui=(tag,key,className,params)=>node(tag,m(key,params),className);
function button(key,action,className){const b=ui('button',key,className);b.type='button';b.onclick=action;return b;}
function field(key,control){const label=ui('label',key);label.append(control);return label;}
function check(value,checked,text){const label=node('label',undefined,'ops-check'),box=node('input');box.type='checkbox';box.value=value;box.checked=checked;label.append(box,node('span',text));return label;}

async function request(path,options={}){
  const response=await fetch(path,{headers:{'Content-Type':'application/json'},...options});
  const body=await response.json().catch(()=>({}));
  if(!response.ok){
    const detail=typeof body.detail==='string'?body.detail:Array.isArray(body.detail)?body.detail.map(d=>`${(d.loc||[]).slice(1).join('.')}: ${d.msg}`).join('\n'):response.statusText;
    throw new Error(detail);
  }
  return body;
}
function notice(text,error=false){const box=$('#ops-notice');box.hidden=!text;box.className=error?'warning':'ops-ok';setText(box,text||'');}
const ask=key=>window.confirm(m(key)());

let state={ready:false},draft=[],candidates=[],selected=new Set(),checked=null,builderState=null,batchChoice=null;
const sameBatches=(a,b)=>a.length===b.length&&a.every(n=>b.includes(n));

async function refresh(){
  try{state=await request('/api/ops');}
  catch(error){notice(error.message,true);return;}
  if(!state.ready){notice(m('먼저 simasset-review init-db를 실행해주세요.'),true);return;}
  draft=state.reviewers.map(r=>({reviewer_id:r.reviewer_id,name:r.name,use:r.active}));
  renderRoster();renderBuilder();renderRounds();
}

// Roster: the whole active list is applied at once, as with a roster file.
function renderRoster(){
  const status=$('#pilot-state');status.className='badge '+(state.enabled?'pass':'');
  setText(status,m(state.enabled?'공동 평가 켜짐':'공동 평가 꺼짐'));
  const root=$('#roster');root.replaceChildren();
  const table=node('table',undefined,'ops-table'),head=node('tr');
  ['사용','평가자 ID','표시 이름'].forEach(key=>head.append(ui('th',key)));table.createTHead().append(head);
  const body=node('tbody');
  draft.forEach(row=>{
    const tr=node('tr'),use=node('input'),name=node('input');
    use.type='checkbox';use.checked=row.use;use.onchange=()=>{row.use=use.checked;};attribute(use,'aria-label',m('{id} 사용',{id:row.reviewer_id}));
    name.value=row.name;name.maxLength=100;name.oninput=()=>{row.name=name.value;};attribute(name,'aria-label',m('{id} 표시 이름',{id:row.reviewer_id}));
    const a=node('td'),b=node('td',row.reviewer_id,'mono'),c=node('td');a.append(use);c.append(name);tr.append(a,b,c);body.append(tr);
  });
  if(!draft.length){const tr=node('tr'),td=ui('td','아직 등록한 평가자가 없습니다. 아래에서 추가해주세요.','hint');td.colSpan=3;tr.append(td);body.append(tr);}
  table.append(body);root.append(table);
  const add=node('div',undefined,'ops-row'),id=node('input'),name=node('input');
  id.placeholder=m('평가자 ID (영문 소문자·숫자)')();id.maxLength=64;name.placeholder=m('표시 이름')();name.maxLength=100;
  attribute(id,'aria-label',m('새 평가자 ID'));attribute(name,'aria-label',m('새 평가자 표시 이름'));
  add.append(id,name,button('추가',()=>{
    const key=id.value.trim();
    if(!/^[a-z0-9][a-z0-9_-]{0,63}$/.test(key)){notice(m('평가자 ID는 영문 소문자 또는 숫자로 시작하고 영문 소문자·숫자·-·_만 씁니다.'),true);return;}
    if(draft.some(r=>r.reviewer_id===key)){notice(m('이미 있는 평가자 ID입니다.'),true);return;}
    draft.push({reviewer_id:key,name:name.value.trim(),use:true});notice('');renderRoster();
  }));
  root.append(add);
  const actions=node('div',undefined,'ops-actions');
  actions.append(button('명단 적용하고 켜기',async()=>{
    const reviewers=draft.filter(r=>r.use).map(r=>({reviewer_id:r.reviewer_id,name:r.name.trim()}));
    if(!reviewers.length){notice(m('사용할 평가자를 한 명 이상 골라주세요.'),true);return;}
    if(!ask('명단을 적용하면 지금 평가자를 고른 모든 탭의 선택이 초기화됩니다. 계속할까요?'))return;
    try{state=await request('/api/ops/reviewers',{method:'PUT',body:JSON.stringify({enabled:true,reviewers})});notice(m('명단을 적용했습니다. 평가자 {count}명',{count:reviewers.length}));refresh();}
    catch(error){notice(error.message,true);}
  },'primary'));
  const off=button('공동 평가 끄기',async()=>{
    if(!ask('공동 평가를 끄면 평가자 선택과 개인 의견 제출, 팀 결론 저장이 멈춥니다. 진행 중인 회차는 그대로 남습니다. 계속할까요?'))return;
    try{await request('/api/ops/reviewers',{method:'PUT',body:JSON.stringify({enabled:false})});notice(m('공동 평가를 껐습니다.'));refresh();}
    catch(error){notice(error.message,true);}
  });
  off.disabled=!state.enabled;actions.append(off);root.append(actions);
}

// Round builder: choose files, runs and reviewers; check first, then open the round.
function renderBuilder(){
  const root=$('#builder');root.replaceChildren();
  if(!state.enabled){root.append(ui('p','회차를 열려면 먼저 평가자 명단을 적용해 공동 평가를 켜주세요.','hint'));return;}
  // Several batches can go into one round; the most recently imported one starts checked.
  const known=state.namespaces.map(n=>n.namespace);
  batchChoice=(batchChoice||builderState?.namespaces||known.slice(0,1)).filter(n=>known.includes(n));
  const top=node('div',undefined,'ops-row'),picks=node('div',undefined,'ops-checks');
  picks.append(ui('span','실행 묶음','ops-label'));
  state.namespaces.forEach(n=>{
    const c=check(n.namespace,batchChoice.includes(n.namespace),`${n.namespace} · ${n.runs}`);
    c.querySelector('input').onchange=e=>{batchChoice=e.target.checked?[...batchChoice,n.namespace]:batchChoice.filter(x=>x!==n.namespace);renderBuilder();};
    picks.append(c);
  });
  const load=button('대상 불러오기',()=>loadCandidates([...batchChoice]));load.disabled=!batchChoice.length;
  top.append(picks,load);
  root.append(top);
  if(builderState&&sameBatches(builderState.namespaces,batchChoice)&&candidates.length)root.append(builderForm());
}
async function loadCandidates(namespaces){
  try{
    candidates=await request('/api/ops/candidates?'+namespaces.map(n=>'namespace='+encodeURIComponent(n)).join('&'));
    const {tests,seeds}=runChoices(candidates),active=state.reviewers.filter(r=>r.active).map(r=>r.reviewer_id);
    selected=defaultTargets(candidates);checked=null;
    builderState={namespaces,tests:new Set(tests),seeds:new Set(seeds),reviewers:new Set(active),perAsset:Math.min(2,active.length),roundId:'',rubric:'',search:''};
    notice(m('에셋 {count}개를 불러왔습니다.',{count:candidates.length}));renderBuilder();
  }catch(error){notice(error.message,true);}
}
function builderForm(){
  const form=node('div',undefined,'ops-builder'),s=builderState,{tests,seeds}=runChoices(candidates);
  // 1. Target files
  const targets=node('fieldset',undefined,'ops-fieldset');targets.append(ui('legend','대상 에셋'));
  const bar=node('div',undefined,'ops-row'),search=node('input'),count=node('span',undefined,'hint');
  search.type='search';search.placeholder=m('에셋 이름 검색')();search.value=s.search;attribute(search,'aria-label',m('에셋 이름 검색'));
  const list=node('div',undefined,'ops-list');
  function drawList(){
    list.replaceChildren();const q=s.search.toLowerCase();
    candidates.filter(c=>!q||c.asset.toLowerCase().includes(q)).forEach(c=>{
      const item=check(c.variant_id,selected.has(c.variant_id),s.namespaces.length>1?`${c.asset} · ${c.namespace} · ${c.runs.length}`:`${c.asset} · ${c.runs.length}`);
      item.querySelector('input').onchange=e=>{e.target.checked?selected.add(c.variant_id):selected.delete(c.variant_id);update();};
      list.append(item);
    });
    setText(count,m('{selected} / {total}개 선택',{selected:selected.size,total:candidates.length}));
  }
  search.oninput=()=>{s.search=search.value;drawList();};
  bar.append(search,
    button('판정 대상만',()=>{selected=defaultTargets(candidates);drawList();update();}),
    button('모두 선택',()=>{candidates.forEach(c=>selected.add(c.variant_id));drawList();update();}),
    button('모두 해제',()=>{selected.clear();drawList();update();}),count);
  targets.append(bar,list);form.append(targets);
  // 2. Runs to pin
  const runs=node('fieldset',undefined,'ops-fieldset');runs.append(ui('legend','포함할 실행'));
  const testRow=node('div',undefined,'ops-checks'),seedRow=node('div',undefined,'ops-checks');
  testRow.append(ui('span','검사','ops-label'));seedRow.append(ui('span','seed','ops-label'));
  tests.forEach(x=>{const c=check(x,s.tests.has(x),x);c.querySelector('input').onchange=e=>{e.target.checked?s.tests.add(x):s.tests.delete(x);update();};testRow.append(c);});
  seeds.forEach(x=>{const c=check(x,s.seeds.has(x),String(x));c.querySelector('input').onchange=e=>{e.target.checked?s.seeds.add(x):s.seeds.delete(x);update();};seedRow.append(c);});
  runs.append(testRow,seedRow,ui('p','회차를 시작하면 여기서 고른 실행이 근거로 고정됩니다. 나중에 같은 에셋에 등록한 실행은 이 회차에 들어가지 않습니다.','hint'));form.append(runs);
  // 3. Reviewers
  const people=node('fieldset',undefined,'ops-fieldset');people.append(ui('legend','평가자 배정'));
  const who=node('div',undefined,'ops-checks'),per=node('input');
  state.reviewers.filter(r=>r.active).forEach(r=>{const c=check(r.reviewer_id,s.reviewers.has(r.reviewer_id),`${r.name} (${r.reviewer_id})`);c.querySelector('input').onchange=e=>{e.target.checked?s.reviewers.add(r.reviewer_id):s.reviewers.delete(r.reviewer_id);update();};who.append(c);});
  per.type='number';per.min=1;per.max=20;per.value=s.perAsset;per.oninput=()=>{s.perAsset=Number(per.value);update();};
  people.append(who,field('에셋당 평가자 수',per),ui('p','고른 평가자를 차례로 돌려 가며 배정해 사람마다 수가 비슷해집니다. 각 에셋의 첫 번째 평가자가 팀 결론을 기록합니다.','hint'));form.append(people);
  // 4. Round name
  const meta=node('fieldset',undefined,'ops-fieldset');meta.append(ui('legend','회차 정보'));
  const roundId=node('input'),rubric=node('input'),metaRow=node('div',undefined,'ops-row');
  roundId.value=s.roundId;roundId.maxLength=64;roundId.placeholder=m('영문 소문자·숫자·-·_')();roundId.oninput=()=>{s.roundId=roundId.value.trim();update();};
  rubric.value=s.rubric;rubric.maxLength=100;rubric.oninput=()=>{s.rubric=rubric.value;update();};
  metaRow.append(field('회차 ID',roundId),field('평가 기준 버전',rubric));meta.append(metaRow);form.append(meta);
  // 5. Preview, check, start
  const preview=node('div',undefined,'ops-preview'),actions=node('div',undefined,'ops-actions');
  const checkButton=button('검사',runCheck),start=button('회차 시작',openRound,'primary'),save=button('배정 파일 내려받기',download);
  actions.append(checkButton,start,save);form.append(preview,actions);
  let current=null;
  function update(){
    current=buildRound({roundId:s.roundId,namespaces:s.namespaces,rubric:s.rubric,candidates,selected,tests:[...s.tests],seeds:[...s.seeds],reviewers:[...s.reviewers],perAsset:s.perAsset});
    const key=JSON.stringify(current.manifest);if(checked!==key)checked=null;
    preview.replaceChildren(ui('p','에셋 {targets}개 · 실행 {runs}건 고정',null,{targets:current.manifest.targets.length,runs:current.runs}));
    const names=Object.fromEntries(state.reviewers.map(r=>[r.reviewer_id,r.name]));
    const load=Object.entries(current.load).map(([id,n])=>`${names[id]||id} ${n}`).join(' · ');
    if(load)preview.append(ui('p','평가자별 배정 · {load}',null,{load}));
    current.problems.forEach(([key,params])=>preview.append(ui('p',key,'warning',params)));
    current.warnings.forEach(([key,params])=>preview.append(ui('p',key,'hint',params)));
    if(checked)preview.append(ui('p','검사를 통과했습니다. 회차를 시작할 수 있습니다.','ops-ok'));
    checkButton.disabled=save.disabled=current.problems.length>0;start.disabled=!checked;
  }
  async function runCheck(){
    const key=JSON.stringify(current.manifest);notice(m('검사하고 있습니다. 근거 파일 해시까지 확인해서 시간이 걸릴 수 있습니다.'));checkButton.disabled=true;
    try{await request('/api/ops/rounds?check=true',{method:'POST',body:key});checked=key;notice(m('검사를 통과했습니다. 회차를 시작할 수 있습니다.'));}
    catch(error){checked=null;notice(error.message,true);}
    update();
  }
  async function openRound(){
    const key=JSON.stringify(current.manifest);if(checked!==key)return;
    if(!ask('회차를 시작하면 배정한 에셋의 기존 판정이 평가가 끝날 때까지 가려지고, 고른 실행이 근거로 고정됩니다. 시작할까요?'))return;
    try{await request('/api/ops/rounds',{method:'POST',body:key});notice(m('{round} 회차를 시작했습니다. 열려 있는 검토 화면과 Grafana를 새로고침해주세요.',{round:s.roundId}));candidates=[];builderState=null;batchChoice=null;checked=null;refresh();}
    catch(error){notice(error.message,true);}
  }
  function download(){
    const blob=new Blob([JSON.stringify(current.manifest,null,2)+'\n'],{type:'application/json'}),a=node('a');
    a.href=URL.createObjectURL(blob);a.download=(s.roundId||'round')+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
  }
  drawList();update();return form;
}

// Round status: counts only. Close stops new opinions; hold also withholds the comparison.
const stateLabel={open:'진행 중',closed:'마감됨',held:'공개 보류'};
function renderRounds(){
  const root=$('#rounds');root.replaceChildren();
  if(!state.rounds.length){root.append(ui('p','아직 연 회차가 없습니다.','hint'));return;}
  const names=Object.fromEntries(state.reviewers.map(r=>[r.reviewer_id,r.name]));
  const table=node('table',undefined,'ops-table'),head=node('tr');table.createTHead().append(head);
  ['회차','실행 묶음 · 기준','시작','상태','에셋','개인 의견','공개 · 팀 결론','평가자별 제출',''].forEach(key=>head.append(key?ui('th',key):node('th')));
  const body=node('tbody');
  state.rounds.forEach(r=>{
    const tr=node('tr'),now=roundState(r),actions=node('td',undefined,'ops-actions');
    const status=node('td');status.append(node('span',m(stateLabel[now]),'badge '+(now==='open'?'pass':now==='held'?'inconclusive':'')));
    const people=r.reviewers.map(p=>`${names[p.reviewer_id]||p.reviewer_id} ${p.submitted}/${p.assigned}`).join(' · ');
    if(now==='open')actions.append(button('마감',()=>closeRound(r.round_id,'close','마감하면 더 이상 개인 의견을 받지 않고, 의견이 2개 이상인 에셋은 비교가 공개됩니다. 마감할까요?')));
    if(now==='closed')actions.append(button('다시 열기',()=>closeRound(r.round_id,'reopen','다시 열면 개인 의견을 다시 받습니다. 마감 때 일부 의견만으로 공개된 비교는 다시 가려지고, 배정자 전원이 내면 다시 공개됩니다. 팀 결론이나 논의가 저장된 회차는 다시 열 수 없습니다. 다시 열까요?')));
    if(now!=='held')actions.append(button('보류',()=>closeRound(r.round_id,'hold','보류하면 이 회차의 제출과 비교 공개, 새 팀 결론이 멈춥니다. 보류할까요?')));
    tr.append(node('td',r.round_id,'mono'),node('td',`${r.source_namespace} · ${r.rubric_version}`),node('td',dateText(r.opened_at)),status,
      node('td',String(r.targets)),node('td',`${r.submitted} / ${r.assignments}`),node('td',`${r.published} · ${r.decided}`),node('td',people,'ops-people'),actions);
    body.append(tr);
  });
  table.append(body);root.append(table);
}
async function closeRound(roundId,action,question){
  if(!ask(question))return;
  try{state=await request(`/api/ops/rounds/${encodeURIComponent(roundId)}/${action}`,{method:'POST'});notice(m({close:'{round} 회차를 마감했습니다.',hold:'{round} 회차를 보류했습니다.',reopen:'{round} 회차를 다시 열었습니다.'}[action],{round:roundId}));renderRounds();}
  catch(error){notice(error.message,true);}
}

initializeLanguage();
$('#refresh').onclick=()=>{notice('');refresh();};
refresh();
