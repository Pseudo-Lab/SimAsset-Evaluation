import {pairedClips,canOverlay,pinnedBundle,citedMoments,nextAfterSave} from './evidence-desk.mjs';
import {originLabel,outcomes,reasonLabels,executionLabel,testLabel,conditionLabel,versionKey,versionText,format,filterRuns,assetRows,conditionGrid,cellState,seedSiblings,seriesSegments,keyMetrics} from './view-model.mjs';
import {m,t,join,dateText,setText,attribute,initializeLanguage} from './i18n.mjs';
import {codePointLength,invalidUnicode} from './unicode.mjs';
import {chartChoices,chartDomain,observationAt,comparisonOptions,clipTime,seekClip,CLIP_FPS,frameAt,frameCount,frameTime} from './comparison.mjs';
import {ReviewerSession,canReviseRun,revisionBase} from './reviewer-session.mjs';
import {MyReviewQueue,filterMyReviews,nextPendingReview,roundProgress,takeMyReviewPreference} from './my-review-queue.mjs';
initializeLanguage();
const $=selector=>document.querySelector(selector);
const node=(tag,text,cls)=>{const e=document.createElement(tag);if(text!==undefined)setText(e,text);if(cls)e.className=cls;return e;};
const ui=(tag,key,cls)=>node(tag,typeof key==='function'?key:m(key),cls);
const button=(text,action,cls)=>{const b=ui('button',text,cls);b.type='button';b.onclick=action;return b;};
const badge=(text,status='')=>ui('span',text,'badge '+status);
const date=dateText;
const option=(label,value)=>{const o=new Option('',value);setText(o,label);return o;};
const judgmentDrafts=new Map(), assetDrafts=new Map(), personalDrafts=new Map(), teamDrafts=new Map(), dirtyRuns=new Set();
let allRuns=[],active=/^#[0-9a-f-]{36}$/.test(location.hash)?location.hash.slice(1):null;
let activeAsset=/^#asset-[0-9a-f-]{36}$/.test(location.hash)?location.hash.slice(7):null;
let loading=0,refreshTicket=0,queue='all',assetQueue='target',detailSection='metrics',noticeTimer,assetJudgments=new Map(),activeVariant=null;
let generalView=(()=>{try{return localStorage.getItem('simasset-list-view')==='runs'?'runs':'assets';}catch{return 'assets';}})();
let view=generalView,myRoundId='',myFilter='all';
const myQueue=new MyReviewQueue();
const sharedLabels={evidence_required:'근거 확인 필요',evaluating:'평가 중',awaiting_more:'추가 평가 대기',
  mixed:'함께 검토',hold:'확인할 점이 있어요',different_reasons:'관찰 내용 공유',agreement:'합의 후보'};
const reasonChecks={
  penetration:'외형과 충돌 형상을 비교하고 접촉 관통 깊이가 커지는 구간을 확인하세요.',
  stability:'초기 자세를 확인한 뒤 흔들림과 정지 여부를 보세요.',
  motion:'미끄러지거나 구르거나 넘어지기 시작한 순간을 살펴보세요.',
  cavity:'홈 입구의 충돌 형상과 공의 진입 깊이를 확인하세요.',
  pick:'접촉, 들어 올리기, 이송 구간에서 물체의 움직임과 패드 관통을 확인하세요.',
};
const seriesChannels={'timeseries.csv':'asset','timeseries_probe.csv':'probe','timeseries_pick.csv':'pick'};
let sharedAvailable=false,sharedPage=null,sharedOffset=0,sharedTicket=0,sharedSelection=null,sceneTicket=0;
const sharedPageSize=12;
const protectedVariants=new Set();
const queueViewKey='simasset-my-review-view';
let activeDialog=null;
const chartRenderers=new Map();
const chartObserver=new ResizeObserver(entries=>entries.forEach(({target})=>chartRenderers.get(target)?.()));
function pruneCharts(){for(const [svg]of chartRenderers)if(!svg.isConnected){chartObserver.unobserve(svg);chartRenderers.delete(svg);}}
function openDialog(title,kind=''){
  activeDialog?.close();
  $('#detail').querySelectorAll('video').forEach(v=>v.pause());
  const dialog=node('dialog',undefined,'workspace-dialog '+kind),header=node('div',undefined,'dialog-heading'),body=node('div',undefined,'dialog-body'),heading=ui('h2',title),cleanups=[];
  heading.id='workspace-dialog-title';dialog.setAttribute('aria-labelledby',heading.id);
  header.append(heading,button('닫기',()=>dialog.close(),'dialog-close'));dialog.append(header,body);document.body.append(dialog);
  dialog.addEventListener('close',()=>{dialog.querySelectorAll('video').forEach(v=>v.pause());cleanups.forEach(fn=>fn());dialog.remove();if(activeDialog===dialog)activeDialog=null;pruneCharts();});
  dialog.addEventListener('click',e=>{const r=dialog.getBoundingClientRect();if(e.target===dialog&&(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom))dialog.close();});
  activeDialog=dialog;dialog.showModal();return {dialog,body,cleanups};
}
function openDetails(d){const {body}=openDialog('상세 자료','details-dialog');body.append(detailTabs(d));}
async function runBundle(id){
  const [d,series]=await Promise.all([request('/api/runs/'+id),request('/api/runs/'+id+'/series')]);
  const auxiliary=['probe','pick'].includes(d.test_type)
    ?await request('/api/runs/'+id+'/series?channel='+d.test_type):null;
  return {d,series,auxiliary};
}
function userText(tag,value){const e=node(tag,value);e.dir='auto';e.classList.add('authored-text');return e;}
function validateText(input){
  if(input.dataset.composing==='true')return;
  const value=input.value,limit=Number(input.dataset.codepointLimit);
  input.setCustomValidity(input.required&&!value.trim()?t('빈 값은 저장할 수 없습니다.'):invalidUnicode(value)?t('지원하지 않는 제어 문자나 잘못된 유니코드가 있습니다.'):codePointLength(value)>limit?t('최대 {count}자까지 입력할 수 있습니다.',{count:limit}):'');
}
function multilingual(input,limit){
  input.dir='auto';input.dataset.codepointLimit=limit;
  input.addEventListener('compositionstart',()=>{input.dataset.composing='true';});
  input.addEventListener('compositionend',()=>{delete input.dataset.composing;validateText(input);});
  input.addEventListener('input',()=>validateText(input));
}
window.addEventListener('simasset-language-change',()=>document.querySelectorAll('[data-codepoint-limit]').forEach(validateText));
function savedReviewer(){try{return localStorage.getItem('simasset-reviewer')||'';}catch{return '';}}
async function request(path,options={}){
  const response=await fetch(path,options);
  const data=await response.json().catch(()=>null);
  if(!response.ok){
    const message=typeof data?.detail==='string'?data.detail:response.status===422?'입력 내용을 확인해주세요. 길이 제한이나 지원하지 않는 제어 문자가 있는지 확인해주세요.':'요청을 처리하지 못했습니다. 잠시 후 다시 시도해주세요.';
    throw Object.assign(Error(message),{status:response.status});
  }
  return data;
}
function notice(text,error=false){
  clearTimeout(noticeTimer);setText($('#notice span'),typeof text==='function'?text:m(text));
  $('#notice').className='notice show'+(error?' error':'');
  noticeTimer=setTimeout(()=>$('#notice').classList.remove('show'),8000);
}
$('#notice button').onclick=()=>$('#notice').classList.remove('show');
const session=new ReviewerSession(request,{
  changed(){
    const wasPrivate=view==='mine'||view==='shared';
    resetMyReviewView();resetSharedView();
    $('#run-list').setAttribute('aria-busy','false');
    if(wasPrivate){
      activeAsset=active=activeVariant=null;
      history.replaceState(null,'','#detail');
    }
    loading++;
    judgmentDrafts.clear();assetDrafts.clear();personalDrafts.clear();teamDrafts.clear();dirtyRuns.clear();detailSection='metrics';
    activeDialog?.close();$('#detail').replaceChildren();pruneCharts();
    renderReviewer(false);
    if(activeAsset)showAsset(activeAsset);
    else if(active)showRun(active);
    else refresh();
    refreshMyReviews();refreshSharedAvailability();
  },
  warn(show){
    const warning=$('#reviewer-warning'),message=m('5분 안에 평가 세션이 만료됩니다. 작성한 판정을 저장해주세요.');
    if(show&&!warning.textContent)notice(message);
    setText(warning,show?message:'');
  },
  failed:message=>notice(message,true),
});
function renderReviewer(picking){
  const bar=$('#reviewer-bar'),controls=$('#reviewer-controls'),writer=session.writer;
  bar.hidden=!session.enabled;
  if(bar.hidden)return;
  controls.replaceChildren();
  if(!session.browser || !session.reviewers.length){
    controls.append(ui('span','평가자 선택을 사용할 수 없어 조회만 가능합니다.'),button('다시 불러오기',()=>location.reload()));
    return;
  }
  if(writer)controls.append(ui('span','평가자'),userText('strong',writer.name));
  else controls.append(ui('strong','조회 전용'));
  if(picking){
    const select=node('select');attribute(select,'aria-label',m('평가자 선택'));select.autocomplete='off';
    select.add(option(m('본인을 선택해주세요.'),''));
    for(const r of session.reviewers)if(r.reviewer_id!==writer?.reviewer_id)select.add(option(r.name,r.reviewer_id));
    const start=button(writer?'평가자 전환':'평가 시작',()=>changeReviewer(select.value),'primary');
    start.disabled=true;select.onchange=()=>{start.disabled=!select.value;};
    controls.append(select,start,button(writer?'취소':'조회만 하기',()=>{renderReviewer(false);controls.querySelector('button')?.focus();}),
      ui('small','다른 이름으로 전환하면 이 브라우저의 다른 탭에서도 미저장 입력이 사라집니다.'));
  }else{
    if(!writer || session.reviewers.length>1)controls.append(button(writer?'평가자 바꾸기':'평가자 선택',pickReviewer));
    if(writer)controls.append(button('평가 종료',()=>changeReviewer(null)),ui('small','종료하면 다른 탭의 평가도 끝납니다. 공용 로그인은 유지됩니다.'));
  }
}
function pickReviewer(){renderReviewer(true);$('#reviewer-controls select')?.focus();}
async function changeReviewer(id){
  const bar=$('#reviewer-bar'),detail=$('#detail'),sidebar=$('.run-sidebar');
  bar.inert=detail.inert=sidebar.inert=true;
  try{
    const changed=await session.change(id,()=>!dirtyRuns.size||window.confirm(t('저장하지 않은 실행·에셋 판정이 모두 사라집니다. 계속할까요?')));
    if(changed && !id)notice('평가를 종료했습니다. 공용 로그인은 유지됩니다.');
    if(!changed && session.writer)renderReviewer(false);
  }finally{
    bar.inert=detail.inert=sidebar.inert=false;
    $('#reviewer-controls button:not(:disabled)')?.focus();
  }
}
function browsing(card){
  if(session.browser && session.reviewers.length)card.append(ui('p','조회 전용입니다. 판정을 저장하려면 본인을 선택해주세요.','hint'),button('평가자 선택',pickReviewer));
  else card.append(ui('p','평가자 선택을 사용할 수 없어 조회만 가능합니다.','hint'));
  return card;
}
function reviewerField(writer,draft){
  const label=ui('label','평가자'),input=node('input');
  input.name='reviewer';input.required=true;multilingual(input,100);
  input.readOnly=Boolean(writer.reviewer_id);
  input.value=writer.name??draft.reviewer??savedReviewer();
  attribute(input,'placeholder',m('이름'));label.append(input);
  return {label,input};
}
function saveFailure(error,form,discard){
  notice(error.message,true);
  if(error.status!==409 || !session.enabled || form.querySelector('.reload-judgment'))return;
  form.append(button('이 입력을 버리고 최신 판정 불러오기',()=>{
    if(form.isConnected)discard();
  },'reload-judgment'));
}
function protectVariant(id,summary){
  const added=!protectedVariants.has(id);
  protectedVariants.add(id);
  assetJudgments.set(id,summary?.details?.kind==='team_decision'?summary:{judgments_hidden:true});
  assetDrafts.delete(id);dirtyRuns.delete('asset:'+id);
  for(const run of allRuns){
    if(run.variant_id!==id)continue;
    run.judgments=null;run.judgments_hidden=true;
    judgmentDrafts.delete(run.run_id);dirtyRuns.delete(run.run_id);
  }
  return added;
}
let visibilityTicket=0;
async function refreshVisibility(){
  const ticket=++visibilityTicket;
  try{
    const {protected_variants:ids,visible_team_decisions:teams={}}=await request('/api/review-visibility');
    if(ticket!==visibilityTicket)return;
    const changed=ids.filter(id=>!protectedVariants.has(id)
      ||(assetJudgments.get(id)?.judgment_id??null)!==(teams[id]??null));
    if(!changed.length)return;
    changed.forEach(id=>protectVariant(id));
    renderStats();renderList();activeDialog?.close();
    if(changed.includes(activeVariant)){
      $('#detail').replaceChildren();
      if(activeAsset)await showAsset(activeAsset);
      else if(active)await showRun(active);
    }else if(view==='shared'&&changed.includes(sharedSelection?.variant_id)){
      $('#detail').replaceChildren();
      await refreshSharedPage(sharedOffset,sharedSelection);
    }
    if(changed.some(id=>teams[id])){
      const rows=await request('/api/assets');
      if(ticket!==visibilityTicket)return;
      for(const row of rows)if(teams[row.variant_id]===row.judgment_id&&changed.includes(row.variant_id))
        protectVariant(row.variant_id,row);
      renderStats();renderList();
    }
  }catch{/* Detail requests also enforce visibility on the server. */}
}
function renderStats(){
  $('#stats').replaceChildren();
  const counts=[
    [allRuns.length,'저장된 실행'],[new Set(allRuns.map(r=>r.asset)).size,'에셋 이름'],
    [allRuns.filter(r=>!r.judgments_hidden&&r.judgments>0).length,'판정된 실행'],
    [[...assetJudgments.values()].filter(j=>!j.judgments_hidden&&j.outcome).length,'판정된 에셋'],
  ];
  for(const [value,label]of counts){
    const stat=node('div',undefined,'stat');stat.append(node('b',String(value)),ui('span',label));$('#stats').append(stat);
  }
}
function optionFilter(id,values,label,display=v=>v){
  const select=$(id),old=select.value;select.replaceChildren(option(m(label),''));
  [...new Set(values)].sort().forEach(v=>select.add(option(display(v),v)));
  select.value=[...select.options].some(o=>o.value===old)?old:'';
}
async function refresh(){
  const ticket=++refreshTicket;$('#refresh').disabled=true;$('#refresh').setAttribute('aria-busy','true');
  try{
    const runs=[];
    for(let offset=0;;offset+=1000){const page=await request('/api/runs?offset='+offset);runs.push(...page);if(page.length<1000)break;}
    const judged=await request('/api/assets');
    if(ticket!==refreshTicket)return;
    const first=!allRuns.length;allRuns=runs;assetJudgments=new Map(judged.map(j=>[j.variant_id,j]));
    for(const row of [...judged,...runs])if(row.judgments_hidden)protectedVariants.add(row.variant_id);
    for(const id of protectedVariants)protectVariant(id,assetJudgments.get(id));
    optionFilter('#asset',runs.map(r=>r.asset),'전체 에셋');optionFilter('#test',runs.map(r=>r.test_type),'전체 검사',v=>m(testLabel(v)));
    optionFilter('#version',runs.map(versionKey),'전체 버전',v=>v==='__missing__'?m('해시 미기록'):versionText(v));
    optionFilter('#seed',runs.map(r=>String(r.seed)),'전체');optionFilter('#namespace',runs.map(r=>r.source_namespace),'모든 실행 묶음');
    // Start on the most recently imported batch; the reviewer can widen it.
    if(first&&runs.length)$('#namespace').value=runs.reduce((a,b)=>a.imported_at>b.imported_at?a:b).source_namespace;
    renderStats();renderList();
    if(activeAsset)await showAsset(activeAsset);
    else if(active)await showRun(active);
    else if(view==='mine')await openFirstMyReview();
    else if(runs.length){const asset=view==='assets'&&assetRows(runs,assetJudgments,{namespace:$('#namespace').value,queue:assetQueue})[0];if(asset)await showAsset(asset.variant_id);else await showRun((runs.find(r=>r.videos>0)||runs[0]).run_id);}
    else showEmpty('아직 가져온 실행이 없습니다.','결과 폴더를 가져오면 영상과 측정값이 여기에 표시됩니다.');
    await renderImports();
  }catch(error){notice(error.message,true);if(!allRuns.length)showEmpty('결과를 불러오지 못했습니다.','서버 연결을 확인한 뒤 다시 시도해주세요.',true);}
  finally{if(ticket===refreshTicket){$('#refresh').disabled=false;$('#refresh').setAttribute('aria-busy','false');}}
}
function showEmpty(title,text,retry=false){const e=node('div',undefined,'empty');e.append(node('div','◇','empty-symbol'),ui('h2',title),ui('p',text));if(retry)e.append(button('다시 불러오기',refresh));$('#detail').replaceChildren(e);}
function setView(value){
  if((value==='mine'&&!myQueue.rounds.length)||(value==='shared'&&!sharedAvailable))return;
  if(view==='shared'&&value!=='shared'){
    loading++;activeDialog?.close();sharedSelection=null;
    $('#detail').setAttribute('aria-busy','false');$('#detail').replaceChildren();
  }
  view=value;
  if(value==='assets'||value==='runs'){
    generalView=value;
    try{localStorage.setItem('simasset-list-view',value);}catch{/* Optional preference. */}
  }
  const mine=value==='mine',shared=value==='shared';
  $('#detail').classList.toggle('shared-detail',shared);
  document.querySelectorAll('[data-view]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.view===value)));
  $('#asset-controls').hidden=value!=='assets';
  $('#run-controls').hidden=value!=='runs';
  $('#my-review-controls').hidden=!mine;
  $('#global-search').hidden=$('.sidebar-footer').hidden=$('#stats').hidden=mine||shared;
  setText($('#list-title'),m(mine?'내 평가 목록':shared?'공동 검토 목록':value==='assets'?'에셋 목록':'실행 목록'));
  renderList();
}
function selectedReviewRound(){return myQueue.rounds.find(round=>round.round_id===myRoundId);}
function resetMyReviewView(){
  myQueue.reset();myRoundId='';myFilter='all';
  $('[data-view=mine]').hidden=true;
  $('#my-review-round').replaceChildren();
  setText($('#my-review-progress'),'');
  try{sessionStorage.removeItem(queueViewKey);}catch{/* Optional preference. */}
  if(view==='mine')setView(generalView);
}
async function refreshMyReviews(preference){
  try{
    if(!await myQueue.refresh(session,request))return;
    const rounds=myQueue.rounds;
    $('[data-view=mine]').hidden=!rounds.length;
    if(!rounds.length){resetMyReviewView();return true;}
    myRoundId=preference?.round??myRoundId;
    if(!selectedReviewRound())myRoundId=rounds[0].round_id;
    if(preference && ['all','pending','submitted'].includes(preference.filter))myFilter=preference.filter;
    const select=$('#my-review-round');
    select.replaceChildren(...rounds.map(round=>option(round.round_id,round.round_id)));
    if(preference)setView('mine');
    else if(view==='mine')renderMyReviews();
    return true;
  }catch(error){notice(error.message,true);}
}
async function refreshCurrentView(){
  if(view==='shared')return refreshSharedPage(sharedOffset,sharedSelection);
  if(view!=='mine')return Promise.all([refreshMyReviews(),refreshSharedAvailability(),refresh()]);
  const writer=session.writer,button=$('#refresh');
  button.disabled=true;button.setAttribute('aria-busy','true');
  try{
    if(!await refreshMyReviews()||writer!==session.writer)return;
    if(view==='mine'&&!selectedReviewRound()?.files.some(file=>file.variant_id===activeVariant))
      await openFirstMyReview();
    else if(activeAsset)await showAsset(activeAsset);
    else if(active)await showRun(active);
  }finally{
    button.disabled=false;button.setAttribute('aria-busy','false');
  }
}
function resetSharedView(){
  sharedAvailable=false;sharedPage=null;sharedSelection=null;sharedOffset=0;sharedTicket++;
  $('[data-view=shared]').hidden=true;
  if(view==='shared')setView(generalView);
}
async function refreshSharedAvailability(){
  const writer=session.writer;
  if(!writer?.reviewer_id)return;
  try{
    const {available}=await request('/api/shared-review-queue?limit=0',{headers:session.headers(writer)});
    if(!session.checkWriter(writer))return;
    sharedAvailable=available;
    $('[data-view=shared]').hidden=!available;
    document.querySelectorAll('.open-shared-review').forEach(button=>{button.hidden=!available;});
  }catch(error){
    if(writer===session.writer&&error.status===403)session.check();
  }
}
function sharedPath(row){
  return '/api/variants/'+row.variant_id+'/shared-review?'+new URLSearchParams({round_id:row.round_id});
}
function sameSharedCase(a,b){return a?.variant_id===b?.variant_id && a?.round_id===b?.round_id;}
function resetRevokedReview(error){
  if(view!=='shared'||![403,404].includes(error.status))return false;
  sharedSelection=null;sharedPage=null;
  enterSharedView();
  if(error.status===403)session.check();
  notice(error.message,true);
  return true;
}
function enterSharedView(row){
  loading++;refreshTicket++;activeDialog?.close();
  $('#refresh').disabled=false;$('#refresh').setAttribute('aria-busy','false');
  activeAsset=active=activeVariant=null;
  history.replaceState(null,'','#detail');
  setView('shared');
  $('#detail').setAttribute('aria-busy','false');
  showEmpty('공동 검토 목록','목록에서 에셋을 선택하세요.');
  refreshSharedPage(0,row);
}
async function refreshSharedPage(offset,row){
  const writer=session.writer,ticket=++sharedTicket,detailTicket=loading;
  if(!writer?.reviewer_id)return;
  const list=$('#run-list');
  list.setAttribute('aria-busy','true');
  try{
    const path='/api/shared-review-queue?'+new URLSearchParams({offset,limit:sharedPageSize});
    const page=await request(path,{headers:session.headers(writer)});
    if(view!=='shared'||ticket!==sharedTicket||!session.checkWriter(writer))return;
    if(offset&&!page.files.length)return refreshSharedPage(Math.max(0,offset-sharedPageSize),row);
    sharedPage=page;sharedOffset=offset;
    const pageControl=list.contains(document.activeElement)&&document.activeElement.dataset.page;
    renderSharedQueue();
    if(pageControl)(list.querySelector('[data-page='+pageControl+']:enabled')??list.querySelector('button:enabled'))?.focus();
    if(row&&detailTicket===loading)await showSharedReview(row);
  }catch(error){
    if(view!=='shared'||ticket!==sharedTicket||writer!==session.writer)return;
    if(error.status===403)session.check();
    else notice(error.message,true);
  }finally{if(ticket===sharedTicket)list.setAttribute('aria-busy','false');}
}
function renderSharedQueue(){
  const list=$('#run-list'),files=sharedPage?.files??[];
  list.replaceChildren();
  $('#run-count').textContent=files.length?`${sharedOffset+1}–${sharedOffset+files.length}`:'—';
  for(const row of files){
    const current=sameSharedCase(row,sharedSelection);
    const item=button('',()=>showSharedReview(row,true),'run asset-row'+(current?' active':''));
    item.setAttribute('aria-current',String(current));
    const name=node('span',undefined,'run-top');
    name.append(userText('strong',row.asset),badge(sharedLabels[row.status]));
    item.append(name,node('small',join(row.round_id,' · ',versionText(row.asset_hash)),'my-review-hash'));
    list.append(item);
  }
  if(!files.length)list.append(ui('p',sharedPage?'조회할 수 있는 공동 검토 사례가 없습니다.':'공동 검토 목록을 불러오는 중입니다.','list-empty'));
  if(sharedOffset||sharedPage?.has_more){
    const paging=node('div',undefined,'shared-paging');
    const prev=button('이전 페이지',()=>refreshSharedPage(sharedOffset-sharedPageSize));
    const next=button('다음 페이지',()=>refreshSharedPage(sharedOffset+sharedPageSize));
    prev.dataset.page='prev';next.dataset.page='next';
    prev.disabled=!sharedOffset;next.disabled=!sharedPage.has_more;
    paging.append(prev,next);list.append(paging);
  }
}
async function showSharedReview(row,focus=false){
  const writer=session.writer,ticket=++loading,root=$('#detail');
  if(!writer?.reviewer_id)return;
  sharedSelection=row;
  renderSharedQueue();root.replaceChildren();root.setAttribute('aria-busy','true');
  if(focus)root.focus();
  try{
    const headers=session.headers(writer);
    const [result,decision]=await Promise.all([
      request(sharedPath(row),{headers}),request(teamDecisionPath(row),{headers}),
    ]);
    if(ticket!==loading||view!=='shared'||!session.checkWriter(writer))return;
    for(const item of sharedPage?.files??[])if(sameSharedCase(item,row))item.status=result.status;
    renderSharedQueue();
    const head=node('header',undefined,'detail-head shared-heading'),identity=node('div',undefined,'identity');
    identity.append(userText('h2',result.asset),ui('p',m('회차 {round} · 기준 {rubric}',{round:result.round_id,rubric:result.rubric_version}),'hint'),
      Object.assign(ui('p',m('파일 버전 {version}',{version:versionText(result.asset_hash)}),'hint'),{title:result.asset_hash}));
    if(decision.available)identity.append(
      ui('p',decision.closed_at?m('운영자 마감 · {when}',{when:date(decision.closed_at)}):'운영자 마감 대기','hint'),
      ui('p',decision.recorder_name?m('기록 담당 {reviewer}',{reviewer:decision.recorder_name}):'기록 담당 미지정','hint'));
    const actions=node('div',undefined,'shared-heading-actions');
    actions.append(badge(result.outcomes&&decision.decision?'확정된 팀 결론':sharedLabels[result.status]));
    if(decision.available)actions.append(button('팀 결론으로 이동',()=>root.querySelector('.team-decision')?.focus()));
    head.append(identity,actions);root.append(head);
    if(result.outcomes){
      const layout=node('div',undefined,'desk-layout team-layout');
      const records=node('div',undefined,'desk-records');
      renderSharedEvidence(records,row,result,writer);
      if(decision.available)records.append(teamDecisionPanel(row,result,decision,writer));
      const desk=evidenceDesk({runs:result.runs,variantId:row.variant_id,writer,sharedRow:row,
        form:records.querySelector('.team-decision-form')});
      layout.append(desk,records);root.append(layout);
    }
    else if(result.evidence_issue==='mixed_common_protocol')
      root.append(ui('p','공통규약 기록이 섞여 있습니다. 같은 규약의 근거로 새 회차를 배정해주세요.','hint'));
    else root.append(ui('p',result.status==='evidence_required'
      ?'고정된 근거를 확인할 때까지 비교할 수 없습니다.'
      :'공개 조건이 충족되면 익명 결과와 근거를 확인할 수 있습니다.','hint'));
    if(!result.outcomes&&decision.available)root.append(teamDecisionPanel(row,result,decision,writer));
  }catch(error){
    if(ticket!==loading||!session.checkWriter(writer))return;
    if(resetRevokedReview(error))return;
    showEmpty('공동 검토를 불러오지 못했습니다.',error.message);
  }finally{if(ticket===loading)root.setAttribute('aria-busy','false');}
}
function teamDecisionPath(row){
  return '/api/variants/'+row.variant_id+'/team-decision?'+new URLSearchParams({round_id:row.round_id});
}
function teamDecisionPanel(row,result,state,writer){
  const panel=node('section',undefined,'panel shared-evidence team-decision');
  panel.tabIndex=-1;
  panel.append(ui('h3','팀 결론'));
  if(result.outcomes&&state.decision){
    const key='team:'+row.round_id+':'+row.variant_id;
    teamDrafts.delete(key);dirtyRuns.delete(key);
    panel.append(teamDecisionItem(state.decision));
  }
  if(result.outcomes&&state.discussions.length)panel.append(discussionList(state.discussions));
  if(!result.outcomes||!state.can_record)return panel;
  panel.append(teamDecisionForm(row,result,state,writer));
  return panel;
}
function teamDecisionItem(judgment){
  const details=judgment.details, item=node('article',undefined,'history team-decision-history');
  item.append(badge(judgment.outcome==='inconclusive'?'팀 보류':outcomes[judgment.outcome],judgment.outcome),
    ui('p',m('회차 {round} · 기준 {rubric}',{round:details.round_id,rubric:details.rubric_version}),'hint'),
    ui('p',m('기록 담당 {reviewer}',{reviewer:judgment.reviewer}),'hint'),userText('p',details.memo));
  if(details.followup)item.append(ui('p',m('다음 확인 · {reviewer} · {date}',
    {reviewer:details.followup.reviewer,date:details.followup.date}),'hint'),userText('p',details.followup.check));
  const list=node('ul',undefined,'shared-findings');
  for(const file of details.evidence){
    const li=node('li'),label=join(m(testLabel(file.test_type)),' · ',m(conditionLabel(file.condition)),' · seed ',file.seed,' · ',file.filename);
    if(file.channel){
      li.append(button(label,()=>{
        if(view==='shared')setView(generalView);
        showRun(file.run_id,file);
      }));
    }else{
      const link=ui('a',label);link.href='/api/artifacts/'+file.artifact_id;li.append(link);
    }
    if(file.seconds!==null)li.append(ui('p',m(file.channel==='video'?'영상 {seconds}초':'시뮬레이션 {seconds}초',{seconds:file.seconds})));
    list.append(li);
  }
  item.append(list);return item;
}
function discussionList(notes){
  const notesBox=node('details',undefined,'evidence');
  notesBox.append(ui('summary','논의 이력'));
  for(const note of notes){
    const item=node('article',undefined,'history');
    if(note.round_id)item.append(userText('small',note.round_id));
    item.append(userText('p',note.note),ui('small',join(m('기록 담당 {reviewer}',{reviewer:note.recorder_name}),' · ',date(note.recorded_at))));
    notesBox.append(item);
  }
  return notesBox;
}
function teamHistory(review){
  const box=node('section',undefined,'verdict-card asset-card');
  box.append(ui('h3','팀 결론 이력'));
  for(const decision of review.history)box.append(teamDecisionItem(decision));
  if(review.discussions?.length)box.append(discussionList(review.discussions));
  return box;
}
function teamDecisionForm(row,result,state,writer){
  const form=node('form',undefined,'team-decision-form'),key='team:'+row.round_id+':'+row.variant_id;
  const draft=teamDrafts.get(key)??{};
  const action=node('select'),mode=ui('label','기록 방식');
  action.append(option(m('기록 방식 선택'),''),option(m('논의 계속'),'continue'),option(m('팀 결론 확정'),'confirm'));
  action.required=true;action.value=draft.action??'';mode.append(action);
  const reason=node('textarea'),reasonLabel=ui('label','합의 사유 또는 남은 쟁점');
  reason.required=true;reason.value=draft.reason??'';multilingual(reason,5000);reasonLabel.append(reason);
  const confirmFields=node('fieldset'),outcome=node('select'),outcomeLabel=ui('label','팀 결론');
  confirmFields.append(ui('legend','확정할 항목'));
  outcome.append(option(m('팀 결론 선택'),''),option(m('통과'),'pass'),option(m('불통과'),'fail'),option(m('팀 보류'),'inconclusive'));
  outcome.required=true;outcome.value=draft.outcome??'';outcomeLabel.append(outcome);confirmFields.append(outcomeLabel);
  const evidence=node('details',undefined,'evidence');evidence.append(ui('summary','핵심 근거 선택'));
  for(const run of result.runs){
    const scope=node('div',undefined,'personal-evidence-run');
    scope.append(ui('strong',join(m(testLabel(run.test_type)),' · ',m(conditionLabel(run.condition)),' · seed ',run.seed)));
    for(const artifact of run.artifacts){
      const label=node('label'),check=node('input');
      check.type='checkbox';check.name='team-evidence';check.value=artifact.artifact_id;
      check.checked=draft.evidence_ids?.includes(artifact.artifact_id)??false;
      label.append(check,userText('span',artifact.filename));scope.append(label);
      if(artifact.channel){
        const time=node('input'),timeLabel=ui('label',artifact.channel==='video'?'영상 시점(초)':'시뮬레이션 시점(초)','evidence-time');
        time.type='number';time.name='team-time';time.min='0';time.max='86400';time.step='any';
        time.dataset.artifact=artifact.artifact_id;time.disabled=!check.checked;
        time.value=draft.evidence_points?.find(point=>point.artifact_id===artifact.artifact_id)?.seconds??'';
        check.addEventListener('change',()=>{time.disabled=!check.checked;});
        timeLabel.append(time);scope.append(timeLabel);
      }
    }
    evidence.append(scope);
  }
  const followup=node('fieldset'),checkLabel=ui('label','다음 확인'),check=node('input'),
    ownerLabel=ui('label','다음 확인 담당'),owner=node('select'),dateLabel=ui('label','재확인일'),due=node('input');
  followup.append(ui('legend','팀 보류 후속 확인'));
  owner.append(option(m('담당 선택'),''),...state.followup_reviewers.map(person=>option(person.name,person.reviewer_id)));
  check.required=owner.required=due.required=true;due.type='date';
  check.value=draft.followup_check??'';multilingual(check,1000);
  owner.value=draft.followup_reviewer_id??'';due.value=draft.followup_date??'';
  checkLabel.append(check);ownerLabel.append(owner);dateLabel.append(due);followup.append(checkLabel,ownerLabel,dateLabel);
  const confirmed=node('input'),accept=node('label',undefined,'team-accept');
  confirmed.type='checkbox';confirmed.required=true;
  accept.append(confirmed,ui('span','논의한 결론과 근거를 확인했습니다.'));
  const selected=node('div',undefined,'desk-selection');
  confirmFields.append(evidence,selected,followup,accept);
  const submit=ui('button',m('{reviewer} · 팀 기록 저장',{reviewer:writer.name}),'primary');
  submit.type='submit';form.append(mode,reasonLabel,confirmFields,submit);
  function update(){
    confirmFields.hidden=confirmFields.disabled=action.value!=='confirm';
    followup.hidden=followup.disabled=outcome.value!=='inconclusive';
    setText(submit,!action.value?m('{reviewer} · 팀 기록 저장',{reviewer:writer.name}):m(action.value==='continue'?'논의 메모 저장':outcome.value==='inconclusive'?'팀 보류 확정':'팀 결론 확정'));
    const chosen=[...evidence.querySelectorAll('[name=team-evidence]:checked')];
    const count=chosen.length;
    selected.replaceChildren(...chosen.map(input=>{
      const time=evidence.querySelector('input[data-artifact="'+input.value+'"]');
      const run=result.runs.find(r=>r.artifacts.some(a=>a.artifact_id===input.value));
      return node('div',join(m(conditionLabel(run.condition)),' · seed ',run.seed,' · ',input.parentElement.textContent,
        time?.value?' · '+time.value+' s':''));
    }));
    setText(evidence.querySelector('summary'),m('핵심 근거 선택 · {count}',{count}));
  }
  function remember(){
    const value={action:action.value,reason:reason.value,outcome:outcome.value,
      evidence_ids:[...evidence.querySelectorAll('[name=team-evidence]:checked')].map(input=>input.value),
      evidence_points:[...evidence.querySelectorAll('[name=team-time]:enabled')].filter(input=>input.value!=='')
        .map(input=>({artifact_id:input.dataset.artifact,seconds:input.valueAsNumber})),
      followup_check:check.value,followup_reviewer_id:owner.value,followup_date:due.value};
    teamDrafts.set(key,value);dirtyRuns.add(key);return value;
  }
  update();
  for(const event of ['input','change'])form.addEventListener(event,()=>{update();remember();});
  form.onsubmit=async event=>{
    event.preventDefault();
    if(!form.isConnected||submit.disabled||!session.checkWriter(writer))return;
    form.querySelectorAll('[data-codepoint-limit]').forEach(validateText);
    if(!form.reportValidity())return;
    const draft=remember(),value={action:draft.action,reason:draft.reason,round_id:row.round_id,
      publication_at:state.publication_at,latest_judgment_id:state.latest_judgment_id,
      latest_discussion_id:state.discussions[0]?.discussion_id??null};
    if(draft.action==='confirm'){
      if(!draft.evidence_ids.length){evidence.open=true;notice('핵심 근거를 하나 이상 선택해주세요.',true);return;}
      if(draft.evidence_ids.length>20){notice('근거는 20개까지 선택할 수 있습니다.',true);return;}
      Object.assign(value,{outcome:draft.outcome,confirmed:confirmed.checked,
        evidence_ids:draft.evidence_ids,evidence_points:draft.evidence_points});
      if(draft.outcome==='inconclusive')Object.assign(value,
        {followup_check:draft.followup_check,followup_reviewer_id:draft.followup_reviewer_id,followup_date:draft.followup_date});
    }
    submit.disabled=true;
    try{
      const saved=await session.save(writer,teamDecisionPath(row).split('?')[0],value);
      if(!saved||!session.checkWriter(writer))return;
      teamDrafts.delete(key);dirtyRuns.delete(key);notice(saved.judgment_id?'팀 결론을 확정했습니다.':'논의 이력을 저장했습니다.');
      if(form.isConnected)await showSharedReview(row);
      if(saved.judgment_id)refreshVisibility();
    }catch(error){
      if(!form.isConnected||!session.checkWriter(writer))return;
      if(resetRevokedReview(error))return;
      else{
        notice(error.message,true);
        if(error.status===409&&!form.querySelector('.reload-judgment'))
          form.append(button('팀 기록을 새로 불러오기',()=>showSharedReview(row),'reload-judgment'));
      }
      confirmed.checked=false;
    }finally{submit.disabled=false;}
  };
  return form;
}
// Single evidence surface for assigned runs. Never derive team findings from private notes.
function evidenceDesk({runs,variantId,form,writer,sharedRow}){
  const desk=node('section',undefined,'evidence-desk'),tools=node('div',undefined,'desk-tools');
  const select=node('select'),body=node('div',undefined,'desk-body'),counter=node('span');
  const prev=button('‹',()=>load(select.selectedIndex-1)),next=button('›',()=>load(select.selectedIndex+1));
  attribute(prev,'aria-label',m('이전 근거 실행'));attribute(next,'aria-label',m('다음 근거 실행'));
  attribute(select,'aria-label',m('근거 실행'));
  const describe=run=>join(m(testLabel(run.test_type)),' · ',m(conditionLabel(run.condition)),' · seed ',run.seed,' · ',run.run_id.slice(0,8));
  for(const run of runs)select.add(option(describe(run),run.run_id));
  select.onchange=()=>load(select.selectedIndex);
  tools.append(counter,prev,select,next);desk.append(tools,body);
  let sequence=0;
  const moments=citedMoments(runs);
  if(sharedRow && moments.length){
    const marks=node('div',undefined,'desk-marks');
    marks.append(ui('h3','함께 볼 장면'));
    for(const mark of moments){
      const {run,file,seconds,reasons}=mark;
      const go=button('',()=>load(runs.indexOf(run),mark),'desk-mark');
      go.append(node('span',join(m(conditionLabel(run.condition)),' · seed ',run.seed,' · ',file.filename)),
        node('strong',seconds==null?m('근거 열기'):m(file.channel==='video'?'영상 {seconds}초':'시뮬레이션 {seconds}초',{seconds})),
        node('span',reasonText(reasons)));
      mark.button=go;marks.append(go);
    }
    desk.append(marks);
  }
  const ticket=loading;
  async function load(index,mark){
    const run=runs[index];if(!run)return;
    const requestId=++sequence;
    const valid=()=>requestId===sequence&&ticket===loading&&desk.isConnected&&session.checkWriter(writer);
    select.selectedIndex=index;prev.disabled=index===0;next.disabled=index===runs.length-1;
    setText(counter,m('근거 실행 {at} / {total}',{at:index+1,total:runs.length}));
    for(const item of moments)item.button?.setAttribute('aria-pressed',String(item===mark));
    body.querySelector('.desk-player .compare-transport')?.dispose();
    body.querySelectorAll('video').forEach(video=>video.pause());
    tools.querySelector('.desk-actions')?.remove();
    body.replaceChildren(ui('p','결과를 불러오고 있습니다.','hint'));pruneCharts();
    try{
      if(sharedRow){
        const latest=await request(sharedPath(sharedRow),{headers:session.headers(writer)});
        if(!valid())return;
        if(!latest.outcomes || !latest.runs.some(r=>r.run_id===run.run_id)){
          await showSharedReview(sharedRow);return;
        }
      }
      const bundle=await runBundle(run.run_id);
      if(!valid())return;
      const {d,series,auxiliary}=bundle;
      if(!pinnedBundle(run,variantId,d))throw new Error(t('회차 근거와 실행이 일치하지 않습니다.'));
      const scene=mark?{...mark.file,seconds:mark.seconds}:null;
      const pair=pairedClips(run);
      const media=pair && (!scene || scene.channel!=='video' || pair.some(f=>f.artifact_id===scene.artifact_id))
        ?pairedPlayer(pair,scene,form,Boolean(sharedRow)):mediaPanel(d,scene?.channel==='video'?scene:null);
      const bar=node('div',undefined,'desk-actions');
      async function authorize(){
        if(!valid())return false;
        if(!sharedRow)return true;
        try{
          const current=await request(sharedPath(sharedRow),{headers:session.headers(writer)});
          if(!valid())return false;
          if(current.outcomes&&current.runs.some(r=>r.run_id===run.run_id))return true;
          activeDialog?.close();await showSharedReview(sharedRow);
        }catch(error){
          if(valid()&&!resetRevokedReview(error))notice(error.message,true);
        }
        return false;
      }
      bar.append(button('실행 비교',async()=>{
        if(await authorize())openRunComparison(bundle,{runs,variantId,authorize});
      }),button('상세 자료',async()=>{
        if(await authorize())openDetails({...d,judgments_hidden:true,judgments:[]});
      }));
      const chartView=chartPanel(series,auxiliary,scene?.channel==='video'?null:scene);
      tools.append(bar);
      body.replaceChildren(media,chartView);
      if(d.execution_status!=='completed')body.prepend(ui('p',executionLabel[d.execution_status]||'실행 오류','warning'));
      if(pair && d.artifacts.some(a=>a.artifact_type==='video'&&!pair.some(p=>p.artifact_id===a.artifact_id)))
        bar.append(button('모든 영상',()=>openDialog('모든 영상').body.append(mediaPanel(d))));
      if(mark)body.scrollIntoView({block:'nearest'});
    }catch(error){
      if(!valid())return;
      if(sharedRow&&resetRevokedReview(error))return;
      if(error.status===403){session.check();return;}
      body.replaceChildren(ui('p','근거를 불러오지 못했습니다.','warning'),button('다시 불러오기',()=>load(index,mark)));
    }
  }
  const first=moments.find(item=>item.seconds!=null);
  if(runs.length)queueMicrotask(()=>{if(desk.isConnected)load(first?runs.indexOf(first.run):0,first);});
  return desk;
}

function pairedPlayer(pair,scene,form,shared){
  const panel=node('section',undefined,'desk-player'),tabs=node('div',undefined,'desk-tabs');
  const stage=node('div',undefined,'desk-stage'),modes=['외형 보기','충돌 형상','나란히 보기','겹쳐 보기'];
  const clips=pair.map((file,i)=>{
    const fig=node('figure'),v=node('video');v.muted=true;v.playsInline=true;v.preload='metadata';
    attribute(v,'aria-label',m(modes[i]));
    const label=ui('figcaption',modes[i]);
    fig.append(v,label);stage.append(fig);
    return v;
  });
  const controls=videoTransport(clips);
  const modeButtons=modes.map((key,i)=>button(key,()=>setMode(i)));
  const info=ui('small','두 영상의 구도와 시점이 맞는지 확인하세요.','hint');
  let mode=shared?2:0,aligned=false;
  const error=ui('p','영상 한 개를 재생할 수 없습니다. 원본을 확인하세요.','warning');
  error.hidden=true;
  function setMode(i){
    if(i===3&&!canOverlay(...clips))return;
    if(i===3&&!aligned){
      if(!window.confirm(t('두 영상의 구도와 시점이 일치하나요?')))return;
      aligned=true;
    }
    mode=i;stage.dataset.mode=['visual','collision','split','overlay'][i];
    modeButtons.forEach((b,j)=>b.setAttribute('aria-pressed',String(i===j)));
    info.hidden=i!==3;
    clips.forEach((v,j)=>v.parentElement.hidden=i<2 && j!==i);
    panel.querySelectorAll('.pin-clip').forEach((b,j)=>b.hidden=i<2&&i!==j);
  }
  tabs.append(...modeButtons);
  modeButtons[3].disabled=true;
  attribute(modeButtons[3],'title',m('같은 해상도와 길이의 영상만 겹칠 수 있습니다.'));
  const pins=node('div',undefined,'desk-pins');
  clips.forEach((v,i)=>{
    const file=pair[i];
    const pin=button(join(m(modes[i]),' + ',m('현재 시점 추가')),()=>pinMoment(form,file,v),'pin-clip');
    pin.disabled=true;
    if(form?.querySelector('input[data-artifact="'+file.artifact_id+'"]'))pins.append(pin);
    v.addEventListener('loadedmetadata',()=>{
      if(scene?.channel==='video'&&Number.isFinite(scene.seconds))seekClip(v,scene.seconds);
      modeButtons[3].disabled=!canOverlay(...clips);
    });
    const refreshPin=()=>{pin.disabled=Boolean(v.error)||v.readyState<2||v.seeking;};
    for(const event of ['loadeddata','seeking','seeked','canplay','emptied'])v.addEventListener(event,refreshPin);
    v.addEventListener('error',()=>{
      pin.disabled=modeButtons[3].disabled=true;error.hidden=false;
      clips.forEach(clip=>{clip.pause();clip.controls=!clip.error;});
      controls.hidden=true;setMode(2);
    });
    v.src='/api/artifacts/'+file.artifact_id;
  });
  panel.append(tabs,stage,controls,error,info,pins);
  panel.addEventListener('keydown',controls.steps.onKey);
  setMode(mode);
  return panel;
}

function pinMoment(form,file,video){
  if(!form?.isConnected || video.error || video.readyState<2 || video.seeking)return;
  const checkbox=[...form.querySelectorAll('input[type=checkbox]')].find(c=>c.value===file.artifact_id);
  const time=form.querySelector('input[data-artifact="'+file.artifact_id+'"]');
  if(!checkbox||!time)return;
  if(checkbox.matches(':disabled')){notice('팀 결론 확정을 선택한 뒤 근거를 추가하세요.');return;}
  video.closest('.desk-player').querySelectorAll('video').forEach(clip=>clip.pause());
  checkbox.checked=true;checkbox.dispatchEvent(new Event('change',{bubbles:true}));
  time.value=Math.round(video.currentTime*1000)/1000;
  time.dispatchEvent(new Event('input',{bubbles:true}));
  notice(m('{file} · {seconds}초를 근거로 선택했습니다.',{file:file.filename,seconds:time.value}));
}

function renderSharedEvidence(root,row,result,writer){
  const findings=node('details',undefined,'panel shared-evidence');
  findings.append(ui('summary',m('공개 요약 · 통과 {pass} · 불통과 {fail} · 보류 {inconclusive}',result.outcomes)));
  const reasons=node('ul',undefined,'shared-findings');
  for(const {reason,count} of result.reasons){
    const item=node('li');
    item.append(ui('strong',m('{reason} · {count}건',{reason:m(reasonLabels[reason]),count})),ui('p',reasonChecks[reason]));
    reasons.append(item);
  }
  if(result.reasons.length)findings.append(ui('h3','사유별 확인 항목'),reasons);
  if(result.without_structured_reason)findings.append(ui('p','선택형 사유가 없는 의견이 있습니다. 실행의 조건, 영상 또는 측정값을 확인하세요.','hint'));
  if(result.outcomes.inconclusive)findings.append(ui('p','보류된 건은 자료가 부족했는지, 기준이 모호했는지, 재실험이 필요한지 확인하세요.','hint'));
  root.append(findings);
  const evidence=node('details',undefined,'panel shared-evidence');
  evidence.append(ui('summary','회차에 고정된 실행과 근거'));
  for(const run of result.runs){
    const group=node('section',undefined,'shared-run');
    const title=join(m(testLabel(run.test_type)),' · ',m(conditionLabel(run.condition)),' · seed ',run.seed);
    group.append(ui('h4',title),userText('small',run.run_id),
      button('실행 근거 열기',event=>openSharedScene(row,run,null,writer,event.currentTarget)));
    const files=node('ul',undefined,'shared-findings');
    for(const artifact of run.artifacts){
      const file=node('li');
      file.append(userText('strong',artifact.filename));
      if(!artifact.references.length&&artifact.channel)
        file.append(button('근거 열기',event=>openSharedScene(row,run,{...artifact,seconds:null},writer,event.currentTarget)));
      else if(!artifact.channel){
        const link=ui('a','근거 열기');
        link.href='/api/artifacts/'+artifact.artifact_id;link.target='_blank';link.rel='noopener';file.append(link);
      }
      for(const reference of artifact.references){
        const entry=node('div',undefined,'shared-reference');
        if(artifact.channel)entry.append(button(reference.seconds===null?'근거 열기':m(
          artifact.channel==='video'?'영상 {seconds}초로 이동':'시뮬레이션 {seconds}초로 이동',{seconds:reference.seconds}),
          event=>openSharedScene(row,run,{...artifact,seconds:reference.seconds},writer,event.currentTarget)));
        if(reference.reasons.length)entry.append(ui('small',reasonText(reference.reasons)));
        file.append(entry);
      }
      files.append(file);
    }
    group.append(files);evidence.append(group);
  }
  root.append(evidence);
}
async function openSharedScene(row,run,scene,writer,opener){
  if(!session.checkWriter(writer))return;
  const ticket=loading,sceneRequest=++sceneTicket;
  const stillOpen=()=>ticket===loading&&sceneRequest===sceneTicket&&view==='shared'&&opener.isConnected&&session.checkWriter(writer);
  opener.disabled=true;
  try{
    const check=await request(sharedPath(row),{headers:session.headers(writer)});
    if(!stillOpen())return;
    if(!check.outcomes){await showSharedReview(row);return;}
    const {d,series,auxiliary}=await runBundle(run.run_id);
    if(!stillOpen())return;
    opener.disabled=false;
    const {body,cleanups}=openDialog('실행 근거','shared-scene');
    cleanups.push(()=>{if(stillOpen())opener.focus();});
    body.append(ui('p',join(m(testLabel(run.test_type)),' · ',m(conditionLabel(run.condition)),' · seed ',run.seed)));
    if(scene?.channel==='video'||!scene)body.append(mediaPanel(d,scene));
    body.append(metricStrip(d),chartPanel(series,auxiliary,scene?.channel==='video'?null:scene));
  }catch(error){
    if(!stillOpen()||resetRevokedReview(error))return;
    notice(error.message,true);
  }finally{opener.disabled=false;}
}
function renderMyReviews(){
  const round=selectedReviewRound(),rows=filterMyReviews(round,myFilter);
  const {total,submitted,pending}=roundProgress(round);
  $('#my-review-round').value=myRoundId;
  $('#my-review-state').value=myFilter;
  $('#my-review-next').disabled=!nextPendingReview(round,activeVariant);
  setText($('#my-review-progress'),m('제출 {submitted} / {total} · 미제출 {pending}',{submitted,total,pending}));
  $('#run-count').textContent=`${rows.length} / ${total}`;
  const list=$('#run-list');
  list.replaceChildren();
  for(const row of rows){
    const current=row.variant_id===activeVariant;
    const item=button('',()=>openAsset(row),'run asset-row'+(current?' active':''));
    item.setAttribute('aria-current',String(current));
    attribute(item,'title',m('{asset}\n에셋 해시 {version}',{asset:row.asset,version:row.asset_hash}));
    const name=node('div',undefined,'run-top');
    name.append(userText('strong',row.asset),badge(row.submitted?'제출 완료':'미제출'));
    item.append(name,node('small',versionText(row.asset_hash),'my-review-hash'));
    list.append(item);
  }
  if(!rows.length)list.append(ui('p','선택한 상태에 해당하는 내 평가가 없습니다.','list-empty'));
  scrollToCurrent();
}
function openFirstMyReview(){
  const round=selectedReviewRound();
  if(!round)return;
  if(filterMyReviews(round,myFilter).some(file=>file.variant_id===activeVariant))return showAsset(activeVariant);
  const [first]=filterMyReviews(round,myFilter);
  if(first)return openAsset(first);
  loading++;activeAsset=active=activeVariant=null;
  history.replaceState(null,'','#detail');
  $('#detail').setAttribute('aria-busy','false');
  showEmpty('선택한 상태에 해당하는 내 평가가 없습니다.','제출 상태 필터를 바꿔주세요.');
}
function openAsset(row){detailSection='metrics';return showAsset(row.variant_id);}
function renderAssets(){
  const rows=assetRows(allRuns,assetJudgments,{namespace:$('#namespace').value,queue:assetQueue,search:$('#search').value});
  const total=assetRows(allRuns,assetJudgments,{namespace:$('#namespace').value,queue:'all'}).length;
  $('#run-count').textContent=`${rows.length} / ${total}`;$('#run-list').replaceChildren();
  for(const r of rows){
    const current=r.variant_id===activeVariant,b=button('',()=>openAsset(r),'run asset-row'+(current?' active':''));b.setAttribute('aria-current',String(current));
    attribute(b,'title',m('{asset}\n에셋 해시 {version}',{asset:r.asset,version:r.asset_version||m('해시 미기록')}));
    const top=node('div',undefined,'run-top');top.append(node('strong',r.asset),
      r.judgments_hidden?badge('판정 가림'):r.judgment?badge(outcomes[r.judgment.outcome],r.judgment.outcome):badge('미판정'));
    const bottom=node('div',undefined,'run-bottom');bottom.append(node('small',m(versionText(r.asset_version))),ui('span',r.superseded?'json 변형본이 있어 판정에서 뺌':r.judgment?m('{reviewer} · {date}',{reviewer:r.judgment.reviewer,date:date(r.judgment.reviewed_at)}):'','review-mark'));
    b.append(top,ui('small',m('실행 {runs} · 미정지 {unsettled} · 대상 아님 {skipped} · 오류 {errors}',r)),bottom);$('#run-list').append(b);
  }
  if(!rows.length)$('#run-list').append(ui('p','조건에 맞는 에셋이 없습니다. 필터를 초기화해보세요.','list-empty'));
  scrollToCurrent();
}
function scrollToCurrent(){
  const selected=$('#run-list [aria-current="true"]');
  if(selected){const list=$('#run-list'),item=selected.getBoundingClientRect(),bounds=list.getBoundingClientRect();if(item.bottom>bounds.bottom)list.scrollTop+=item.bottom-bounds.bottom;else if(item.top<bounds.top)list.scrollTop-=bounds.top-item.top;}
}
function renderList(){
  if(view==='mine')return renderMyReviews();
  if(view==='shared')return renderSharedQueue();
  if(view==='assets')return renderAssets();
  const rows=filterRuns(allRuns,{asset:$('#asset').value,test:$('#test').value,version:$('#version').value,origin:$('#origin').value,seed:$('#seed').value,search:$('#search').value,queue});
  $('#run-count').textContent=`${rows.length} / ${allRuns.length}`;
  const extras=Number(Boolean($('#version').value))+Number(Boolean($('#origin').value));$('#filter-count').textContent=extras?`· ${extras}`:'';
  $('#run-list').replaceChildren();
  for(const r of rows){
    const b=button('',()=>{detailSection='metrics';showRun(r.run_id);},'run'+(r.run_id===active?' active':''));
    b.dataset.runId=r.run_id;b.setAttribute('aria-current',String(r.run_id===active));
    attribute(b,'title',m('{source}\n실행 {id}\n{origin} · {date}\n{version}',{source:r.source_run_id,id:r.run_id,origin:m(originLabel[r.origin]),date:date(r.imported_at),version:r.asset_version||m('해시 미기록')}));
    const top=node('div',undefined,'run-top');top.append(node('strong',r.asset),ui('span',r.videos?'▷ 영상':'수치','run-media'));
    const bottom=node('div',undefined,'run-bottom');bottom.append(badge(executionLabel[r.execution_status]||r.source_status,r.execution_status),ui('span',
      r.judgments_hidden?'판정 가림':r.judgments?m('판정 {count}',{count:r.judgments}):'판정 없음','review-mark'));
    b.append(top,node('small',join(m(testLabel(r.test_type)),' · ',m(conditionLabel(r.condition)))),ui('small',m('seed {seed} · 실행 {id}',{seed:r.seed,id:r.run_id.slice(0,8)})),bottom);
    $('#run-list').append(b);
  }
  if(!rows.length)$('#run-list').append(ui('p','조건에 맞는 실행이 없습니다. 필터를 초기화해보세요.','list-empty'));
  scrollToCurrent();
}
function setQueue(value){queue=value;document.querySelectorAll('[data-queue]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.queue===value)));renderList();}
function setAssetQueue(value){assetQueue=value;document.querySelectorAll('[data-asset-queue]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.assetQueue===value)));renderList();}
function clearFilters(){['#asset','#test','#version','#origin','#seed','#search'].forEach(id=>$(id).value='');queue='all';document.querySelectorAll('[data-queue]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.queue==='all')));setAssetQueue('target');}
function metricStrip(d){
  const strip=node('dl',undefined,'key-metrics');
  keyMetrics(d).forEach(metric=>{
    const cell=node('div',undefined,'key-metric');
    const shown=metric.key==='success' && metric.value!==null
      ?m(metric.value===1?'성공':'실패'):format(metric.value,4);
    const value=node('dd',shown);
    value.append(node('span',metric.unit));cell.append(ui('dt',metric.label),value);
    attribute(cell,'title',metric.value===null?()=>t(metric.reason):metric.key);strip.append(cell);
  });
  return strip;
}
function mediaPanel(d,scene,{playerControls=true}={}){
  const panel=node('section',undefined,'panel media-panel'),head=node('div',undefined,'panel-heading');
  const duration=ui('small','저장된 실행');
  head.append(ui('h3','시뮬레이션 영상'),duration);panel.append(head);
  const videos=d.artifacts.filter(a=>a.artifact_type==='video').sort((a,b)=>Number(b.filename==='clip_visual.mp4')-Number(a.filename==='clip_visual.mp4'));
  if(!videos.length){
    const empty=node('div',undefined,'no-media');empty.append(node('div','◇','empty-symbol'),ui('h3',d.execution_status==='skipped'?'검사 대상이 아닙니다.':'영상이 없는 실행입니다.'),ui('p',d.execution_status==='skipped' && d.test_type!=='pick'?'이 결과에는 영상과 시계열을 생성하지 않습니다.':'수치와 원본 상태를 확인해주세요.'));
    panel.append(empty);return panel;
  }
  const tabs=node('div',undefined,'media-switch'),video=node('video'),caption=node('div',undefined,'media-caption'),filename=node('span'),link=ui('a','영상 열기 ↗');
  tabs.setAttribute('role','group');attribute(tabs,'aria-label',m('영상 표현'));
  // The browser's own controls cover the frame while paused; ours sit below the clip.
  video.controls=false;video.preload='metadata';video.playsInline=true;attribute(video,'aria-label',m('검사 영상'));
  link.target='_blank';link.rel='noopener';
  const bar=playerBar(video);
  if(playerControls){panel.addEventListener('keydown',bar.onKey);video.addEventListener('click',bar.toggle);}else bar.hidden=true;
  caption.append(filename,link);
  const mediaError=ui('p','영상을 불러오지 못했습니다. “영상 열기”에서 원본을 확인해주세요.','warning');mediaError.hidden=true;
  video.addEventListener('error',()=>{mediaError.hidden=false;});
  const labels={'clip_visual.mp4':'외형 보기','clip_collision.mp4':'충돌 형상'};
  function select(v,b,initial=video.currentTime){
    const at=Number.isFinite(initial)?initial:0;
    // Loading another source can discard the queued pause event.
    video.pause();bar.update();mediaError.hidden=true;
    video.defaultPlaybackRate=video.playbackRate;
    video.src='/api/artifacts/'+v.artifact_id;
    video.onloadedmetadata=()=>{setText(duration,Number.isFinite(video.duration)?m('영상 {seconds}초',{seconds:format(video.duration,3)}):m('저장된 실행'));if(at>0)seekClip(video,at);bar.update();};
    tabs.querySelectorAll('button').forEach(x=>x.setAttribute('aria-pressed',String(x===b)));
    filename.textContent=v.filename;link.href=video.src;
  }
  const chosen=videos.find(v=>v.artifact_id===scene?.artifact_id)??videos[0];
  videos.forEach(v=>{const b=button(labels[v.filename]||v.filename,()=>select(v,b));b.setAttribute('aria-pressed','false');tabs.append(b);if(v===chosen)select(v,b,scene?.seconds);});
  panel.append(tabs,video,bar,caption,mediaError);return panel;
}
// One row under the clip: play, previous/next frame, a frame slider, the frame readout, speed and full screen.
function playerBar(video){
  const bar=node('div',undefined,'player-bar'),slider=node('input'),readout=node('output','','frame-readout');
  slider.type='range';slider.min=0;slider.max=0;slider.step=1;slider.value=0;attribute(slider,'aria-label',m('영상 프레임'));
  const play=button('▷',()=>toggle(),'player-play'),prev=button('◀',()=>step(-1),'step-button'),next=button('▶',()=>step(1),'step-button');
  attribute(prev,'aria-label',m('이전 프레임'));attribute(next,'aria-label',m('다음 프레임'));
  attribute(prev,'title',m('이전 프레임 (,)'));attribute(next,'title',m('다음 프레임 (.)'));
  const slow=button('1×',()=>{video.playbackRate=video.playbackRate===1?.25:1;update();},'text-button');
  attribute(slow,'aria-label',m('느리게 재생'));attribute(slow,'title',m('1배속 / 0.25배속'));
  const full=button('⛶',()=>video.requestFullscreen?.().catch(()=>{}),'text-button');
  attribute(full,'aria-label',m('전체 화면'));attribute(full,'title',m('전체 화면'));full.hidden=!video.requestFullscreen;
  bar.append(play,prev,next,slider,readout,slow,full);
  let raf=0;
  function toggle(){
    if(!video.paused){video.pause();return;}
    const total=frameCount(video.duration);
    if(video.ended||(total&&frameAt(video.currentTime,video.duration)>=total-1))video.currentTime=0;
    video.play().catch(()=>notice('영상을 재생하지 못했습니다. 원본 영상을 확인해주세요.',true));
  }
  function step(delta){video.pause();const at=frameTime(frameAt(video.currentTime,video.duration)+delta,video.duration);if(at!==null)video.currentTime=at;}
  function update(){
    const total=frameCount(video.duration),frame=frameAt(video.currentTime,video.duration);
    [play,prev,next,slider,slow].forEach(x=>{x.disabled=!total;});
    setText(play,video.paused?'▷':'Ⅱ');attribute(play,'aria-label',m(video.paused?'영상 재생':'영상 일시정지'));attribute(play,'title',m(video.paused?'영상 재생':'영상 일시정지'));
    slow.textContent=video.playbackRate===1?'1×':'0.25×';slow.setAttribute('aria-pressed',String(video.playbackRate!==1));
    if(!total){setText(readout,'');slider.max=0;slider.value=0;return;}
    prev.disabled=frame<=0;next.disabled=frame>=total-1;slider.max=total-1;slider.value=frame;
    setText(readout,m('프레임 {frame} / {total} · {seconds} s',{frame:frame+1,total,seconds:(frame/CLIP_FPS).toFixed(3)}));
  }
  function tick(){update();raf=video.paused?0:requestAnimationFrame(tick);}
  slider.addEventListener('input',()=>{video.pause();const at=frameTime(Number(slider.value),video.duration);if(at!==null)video.currentTime=at;});
  video.addEventListener('play',()=>{cancelAnimationFrame(raf);raf=requestAnimationFrame(tick);});
  for(const event of ['pause','ended','seeked','loadedmetadata','emptied','ratechange'])video.addEventListener(event,update);
  // Full screen has no bar of ours, so the browser's controls come back there.
  video.addEventListener('fullscreenchange',()=>{video.controls=document.fullscreenElement===video;});
  bar.toggle=toggle;bar.update=update;
  bar.onKey=e=>{
    if(e.altKey||e.ctrlKey||e.metaKey||e.target.closest('input:not([type=range]),textarea,select'))return;
    if(e.key===','||e.key==='.'){e.preventDefault();step(e.key===','?-1:1);}
  };
  update();return bar;
}
// Previous/next frame buttons with the current frame number; ',' and '.' keys do the same.
function frameStepper(step,position){
  const bar=node('div',undefined,'frame-step'),readout=node('output','','frame-readout');
  const prev=button('◀',()=>step(-1),'step-button'),next=button('▶',()=>step(1),'step-button');
  attribute(prev,'aria-label',m('이전 프레임'));attribute(next,'aria-label',m('다음 프레임'));
  attribute(prev,'title',m('이전 프레임 (,)'));attribute(next,'title',m('다음 프레임 (.)'));
  // The caller places the readout, so both players read: play · ◀ ▶ · slider · frame · speed.
  bar.append(prev,next);bar.readout=readout;
  bar.update=()=>{
    const {time,duration}=position(),total=frameCount(duration),frame=frameAt(time,duration);
    prev.disabled=next.disabled=!total;
    if(!total){setText(readout,'');return;}
    prev.disabled=frame<=0;next.disabled=frame>=total-1;
    setText(readout,m('프레임 {frame} / {total} · {seconds} s',{frame:frame+1,total,seconds:(frame/CLIP_FPS).toFixed(3)}));
  };
  bar.onKey=e=>{
    if(e.altKey||e.ctrlKey||e.metaKey||e.target.closest('input,textarea,select'))return;
    if(e.key===','||e.key==='.'){e.preventDefault();step(e.key===','?-1:1);}
  };
  bar.update();return bar;
}
function svgNode(tag,attrs={},text){const e=document.createElementNS('http://www.w3.org/2000/svg',tag);Object.entries(attrs).forEach(([k,v])=>attribute(e,k,v));if(text!==undefined)setText(e,text);return e;}
function chart(points,key,label,{domain=chartDomain([points],key),onInspect,color='var(--accent)'}={}){
  const segments=seriesSegments(points,key),valid=segments.flat(),timeline=points.filter(p=>Number.isFinite(p.t)),wrap=node('div',undefined,'chart');
  const head=node('div',undefined,'chart-head');head.append(ui('h3',label));wrap.append(head);
  if(!valid.length){wrap.append(ui('p','유효한 관측값이 없습니다.','hint'));wrap.inspectAt=()=>{};return wrap;}
  const high=valid.reduce((v,p)=>Math.max(v,p[key]),-Infinity);
  head.append(ui('span',m('최대 {value} mm',{value:format(high)})));
  const svg=svgNode('svg',{role:'img','aria-label':m('{label} 시계열. 좌우 방향키로 관측값 탐색',{label:typeof label==='function'?label:m(label)}),tabindex:0});
  const readout=node('div','— s · — mm','chart-readout');let pointIndex=0,lastTime=null,geometry,marker,line,dot;
  attribute(wrap,'title',m('{valid} / {total}개 유효 관측',{valid:valid.length.toLocaleString(),total:points.length.toLocaleString()}));
  wrap.inspectAt=time=>{
    lastTime=time;if(!geometry)return;
    const p=observationAt(points,key,time),shown=p?.t??time,X=geometry.x(time);
    marker.setAttribute('visibility',time>=domain.start&&time<=domain.end?'visible':'hidden');
    line.setAttribute('x1',X);line.setAttribute('x2',X);
    dot.setAttribute('visibility',p?.value!==null&&p?.value!==undefined?'visible':'hidden');
    if(p?.value!==null&&p?.value!==undefined){dot.setAttribute('cx',geometry.x(p.t));dot.setAttribute('cy',geometry.y(p.value));}
    setText(readout,`${format(shown)} s · ${format(p?.value)} mm`);
  };
  let previousSize='';
  function draw(){
    const W=Math.max(220,svg.clientWidth),H=Math.max(90,svg.clientHeight),size=W+':'+H;
    if(size===previousSize)return;previousSize=size;
    const left=44,right=W-14,top=15,bottom=H-25;
    const x=time=>left+(time-domain.start)/(domain.end-domain.start||1)*(right-left),y=value=>bottom-(value-domain.min)/(domain.max-domain.min)*(bottom-top);
    geometry={x,y,left,right,W};svg.setAttribute('viewBox',`0 0 ${W} ${H}`);svg.replaceChildren();
    for(let i=0;i<=3;i++){
      const value=domain.min+(domain.max-domain.min)*i/3,Y=y(value);
      svg.append(svgNode('line',{x1:left,y1:Y,x2:right,y2:Y,class:'grid-line'}),svgNode('text',{x:left-7,y:Y+3,'text-anchor':'end'},format(value,3)));
    }
    const ticks=W<360?2:4;
    for(let i=0;i<=ticks;i++){
      const time=domain.start+(domain.end-domain.start)*i/ticks,X=x(time);
      svg.append(svgNode('line',{x1:X,y1:top,x2:X,y2:bottom,class:'grid-line'}),svgNode('text',{x:X,y:H-8,'text-anchor':'middle'},format(time,3)));
    }
    svg.append(svgNode('text',{x:6,y:11},'mm'),svgNode('text',{x:W-3,y:H-8,'text-anchor':'end'},'s'));
    segments.forEach(segment=>{
      if(segment.length===1)svg.append(svgNode('circle',{cx:x(segment[0].t),cy:y(segment[0][key]),r:2,fill:color}));
      else svg.append(svgNode('polyline',{points:segment.map(p=>`${x(p.t)},${y(p[key])}`).join(' '),class:'plot-line',style:'stroke:'+color}));
    });
    marker=svgNode('g',{visibility:'hidden'});line=svgNode('line',{y1:top,y2:bottom,stroke:'var(--muted)','stroke-dasharray':'3 4'});dot=svgNode('circle',{r:3,fill:color,stroke:'var(--bg)','stroke-width':2});marker.append(line,dot);svg.append(marker);
    if(lastTime!==null)wrap.inspectAt(lastTime);
  }
  wrap.startAt=time=>{
    const observation=observationAt(points,key,time);
    if(observation)pointIndex=timeline.findIndex(point=>point.t===observation.t);
    wrap.inspectAt(time);
  };
  const inspect=time=>{wrap.inspectAt(time);onInspect?.(time);};
  svg.onpointermove=e=>{if(!geometry)return;const r=svg.getBoundingClientRect(),px=(e.clientX-r.left)/r.width*geometry.W;inspect(domain.start+Math.max(0,Math.min(1,(px-geometry.left)/(geometry.right-geometry.left)))*(domain.end-domain.start));};
  svg.onkeydown=e=>{if(['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){e.preventDefault();pointIndex=Math.max(0,Math.min(timeline.length-1,e.key==='Home'?0:e.key==='End'?timeline.length-1:pointIndex+(e.key==='ArrowRight'?1:-1)));inspect(timeline[pointIndex].t);}};
  wrap.append(svg,readout);chartRenderers.set(svg,draw);chartObserver.observe(svg);return wrap;
}
function openChartBoard(series,auxiliary){
  const {body}=openDialog('그래프 모아보기','chart-board-dialog'),choices=chartChoices(series,auxiliary),grid=node('div',undefined,'chart-board');
  grid.style.gridTemplateRows=`repeat(${choices.length},minmax(145px,1fr))`;
  const range=chartDomain(choices.map(c=>c.points),'t'),charts=[];
  choices.forEach(c=>{
    const own=chartDomain([c.points],c.key),card=chart(c.points,c.key,c.title,{domain:{...own,start:range.start,end:range.end},onInspect:time=>charts.forEach(other=>other.inspectAt(time))});
    card.classList.add('panel');charts.push(card);grid.append(card);
  });
  body.append(grid);
}
function chartPanel(series,auxiliary,scene){
  const choices=chartChoices(series,auxiliary);
  if(!choices.length)return ui('p','시계열이 기록되지 않았습니다.','hint');
  const panel=node('section',undefined,'panel chart-panel'),bar=node('div',undefined,'chart-toolbar'),tabs=node('div',undefined,'chart-select'),body=node('div',undefined,'chart-body');tabs.setAttribute('role','group');attribute(tabs,'aria-label',m('그래프 항목'));
  const target=scene?(scene.channel==='asset'?series.points:auxiliary?.points):null;
  const chosen=choices.find(c=>c.points===target)??choices[0];
  choices.forEach(c=>{const b=button(c.short,()=>select(c,b));b.setAttribute('aria-pressed','false');tabs.append(b);if(c===chosen)select(c,b);});
  function select(c,b){
    tabs.querySelectorAll('button').forEach(x=>x.setAttribute('aria-pressed',String(x===b)));
    const plot=chart(c.points,c.key,c.title);
    if(Number.isFinite(scene?.seconds)&&c.points===target)plot.startAt?.(scene.seconds);
    body.replaceChildren(plot);if(panel.isConnected)pruneCharts();
  }
  bar.append(tabs);if(choices.length>1)bar.append(button('모아보기',()=>openChartBoard(series,auxiliary),'text-button chart-expand'));
  panel.append(bar,body);return panel;
}
function videoTransport(videos){
  const controls=node('div',undefined,'compare-transport'),timeLabel=ui('label','영상 시간'),slider=node('input'),readout=node('output','0 s');slider.type='range';slider.min=0;slider.max=0;slider.step=.001;slider.value=0;attribute(slider,'aria-label',m('영상 시간'));timeLabel.append(slider);
  let speed=1;
  const slow=button('1×',()=>{speed=speed===1?.25:1;videos.forEach(v=>v.playbackRate=speed);slow.textContent=speed===1?'1×':'0.25×';slow.setAttribute('aria-pressed',String(speed!==1));});
  attribute(slow,'aria-label',m('느리게 재생'));attribute(slow,'title',m('1배속 / 0.25배속'));slow.setAttribute('aria-pressed','false');
  const play=button('함께 재생',async()=>{
    if(videos.some(v=>!v.paused)){videos.forEach(v=>v.pause());return;}
    const target=Number(slider.value)>=Number(slider.max)-.01?0:Number(slider.value);
    videos.forEach(v=>{v.currentTime=clipTime(target,v.duration);});
    const results=await Promise.allSettled(videos.filter(v=>v.currentTime<v.duration).map(v=>v.play()));
    if(results.some(r=>r.status==='rejected')){videos.forEach(v=>v.pause());notice('영상을 재생하지 못했습니다.',true);}
  },'primary');
  const reset=button('처음으로',()=>{videos.forEach(v=>{v.pause();const at=clipTime(0,v.duration);if(at!==null)v.currentTime=at;});slider.value=0;update();});
  slider.addEventListener('input',()=>{const time=Number(slider.value);videos.forEach(v=>{v.pause();const at=clipTime(time,v.duration);if(at!==null)v.currentTime=at;});setText(readout,`${format(time,3)} s`);});
  function update(event){
    if(event?.type==='emptied')videos.forEach(v=>v.pause());
    if(event?.type==='loadedmetadata')event.target.playbackRate=speed;
    const ready=videos.length===2&&videos.every(v=>Number.isFinite(v.duration)&&v.duration>0&&!v.error);
    play.disabled=slider.disabled=reset.disabled=slow.disabled=!ready;
    if(ready){slider.max=Math.max(...videos.map(v=>v.duration));slider.value=Math.max(...videos.map(v=>v.currentTime));setText(readout,`${format(Number(slider.value),3)} / ${format(Number(slider.max),3)} s`);}
    setText(play,m(videos.some(v=>!v.paused)?'함께 일시정지':'함께 재생'));
  }
  const events=['loadedmetadata','timeupdate','play','pause','ended','error','emptied'];
  videos.forEach(v=>events.forEach(event=>v.addEventListener(event,update)));
  const longest=()=>Math.max(...videos.map(v=>Number.isFinite(v.duration)?v.duration:0));
  const steps=frameStepper(delta=>{
    const at=frameTime(frameAt(Number(slider.value),longest())+delta,longest());if(at===null)return;
    videos.forEach(v=>{v.pause();const t=clipTime(at,v.duration);if(t!==null)v.currentTime=t;});slider.value=at;
  },()=>({time:Number(slider.value),duration:longest()}));
  videos.forEach(v=>['loadedmetadata','seeked','timeupdate','emptied'].forEach(event=>v.addEventListener(event,steps.update)));
  controls.steps=steps;
  controls.append(play,steps,timeLabel,steps.readout,slow,reset);update();
  controls.dispose=()=>videos.forEach(v=>{events.forEach(event=>v.removeEventListener(event,update));['loadedmetadata','seeked','timeupdate','emptied'].forEach(event=>v.removeEventListener(event,steps.update));v.pause();});return controls;
}
function openRunComparison(base,scope=null){
  const choices = comparisonOptions(allRuns,base.d,scope?.runs);
  const {dialog,body,cleanups} = openDialog('실행 비교','run-compare-dialog compare-desk');
  if(!choices.length){
    body.append(ui('p','검사 종류와 공통규약 해시가 일치하는 다른 실행이 없습니다.','hint'));
    return;
  }

  const toolbar = node('div',undefined,'compare-desk-toolbar');
  const identity = node('div',undefined,'compare-desk-identity');
  identity.append(node('strong',base.d.asset),node('small',join(
    base.d.source_namespace,' · ',m('에셋 해시'),' ',m(versionText(base.d.asset_version)),
    ' · ',m('공통 해시'),' ',base.d.config.common_hash || m('미기록'))));
  const picker = ui('label','비교 실행'), select = node('select');
  const mode = node('select'), modeLabel = node('label',undefined,'compare-desk-view');
  modeLabel.hidden = true;
  picker.append(select);
  toolbar.append(identity,picker,modeLabel);
  const content = node('div',undefined,'compare-desk-content');
  body.append(toolbar,content);

  let ticket = 0, dispose = ()=>{}, selectedCamera = '';
  const comparison = import('./comparison.mjs');
  cleanups.push(()=>{ticket++;dispose();});

  function labelRun(run) {
    return join(run.asset,' · ',m(testLabel(run.test_type)),' · ',
      m(conditionLabel(run.condition ?? run.config?.condition)),
      ' · seed ',run.seed,' · ',run.run_id.slice(0,8));
  }

  async function initialize() {
    const {comparisonGroups,comparisonText} = await comparison;
    if(!dialog.open)return;
    for(const [name,runs] of comparisonGroups(choices,base.d)){
      const group = node('optgroup');
      attribute(group,'label',comparisonText(name));
      for(const run of runs)group.append(option(labelRun(run),run.run_id));
      select.append(group);
    }
    select.value = choices[0].run_id;
    setText(modeLabel,comparisonText('videoView'));
    modeLabel.append(mode);
    if(base.d.variant_id&&!scope){
      toolbar.append(button(comparisonText('openAssessment'),()=>{
        dialog.close();
        showAsset(base.d.variant_id);
      },'primary'));
    }
    select.onchange = load;
    await load();
  }

  async function load() {
    const pending = ++ticket;
    dispose();
    modeLabel.hidden = true;
    mode.onchange = null;
    content.setAttribute('aria-busy','true');
    const loadingText = ui('p','결과를 불러오고 있습니다.','hint');
    loadingText.setAttribute('role','status');
    content.replaceChildren(loadingText);
    try{
      if(scope&&(!await scope.authorize()||!dialog.open||pending!==ticket))return;
      const [other,{comparisonText,comparisonMetricRows,comparisonVideos,overlayChoices,renderComparisonPlot}] = await Promise.all([
        runBundle(select.value),comparison,
      ]);
      if(!dialog.open || pending!==ticket)return;

      const pinned=scope?.runs.find(r=>r.run_id===select.value);
      if((scope&&(!pinned||!pinnedBundle(pinned,scope.variantId,other.d))) ||
        other.d.run_id!==select.value || !comparisonOptions([{
        ...other.d, common_hash:other.d.config.common_hash,
      }],base.d).length)throw new Error(t('회차 근거와 실행이 일치하지 않습니다.'));
      const bundles = [base,other], runs = bundles.map(bundle=>bundle.d);
      const conditions = runs.map(run=>m(conditionLabel(run.config.condition)));
      const letters = ['A','B'];
      const media = node('section',undefined,'compare-desk-media');
      const grid = node('div',undefined,'compare-desk-videos');
      const {clips,paired,shared} = comparisonVideos(runs);
      const camera = shared.find(clip=>clip.filename===selectedCamera) ?? shared[0];
      if(camera)media.classList.add('compare-desk-common-view');
      const frames = [];
      runs.forEach((run,index)=>{
        const card = node('section',undefined,'compare-desk-run');
        attribute(card,'aria-label',m(index?'비교 실행':'기준 실행'));
        const heading = node('div',undefined,'compare-desk-run-heading');
        heading.append(node('b',letters[index]),node('strong',conditions[index]),
          node('span',join('seed ',run.seed)),
          badge(executionLabel[run.execution_status]||run.source_status,run.execution_status));
        const artifact = clips[index].find(clip=>clip.filename===camera?.filename);
        const playback = mediaPanel(run,artifact?{artifact_id:artifact.artifact_id}:undefined,{playerControls:!paired});
        const video = playback.querySelector('video');
        if(video)attribute(video,'aria-label',join(letters[index],' · ',m('검사 영상'),' · ',conditions[index]));
        card.append(heading,node('small',join(run.asset,' · ',m(versionText(run.asset_version)),' · ',
          run.source_namespace,' · ',run.run_id.slice(0,8))),playback);
        frames.push(playback);
        grid.append(card);
      });
      media.append(grid);
      if(shared.length>1){
        const display = {'clip_visual.mp4':m('외형 보기'),'clip_collision.mp4':m('충돌 형상')};
        mode.replaceChildren(...shared.map(clip=>option(display[clip.filename]??clip.filename,clip.filename)));
        mode.value = camera.filename;
        mode.onchange = ()=>{
          selectedCamera = mode.value;
          frames.forEach((frame,index)=>{
            const buttonIndex = clips[index].findIndex(clip=>clip.filename===mode.value);
            frame.querySelectorAll('.media-switch button')[buttonIndex]?.click();
          });
        };
        modeLabel.hidden = false;
      }

      const videos = [...grid.querySelectorAll('video')];
      let transport;
      if(paired){
        transport = videoTransport(videos);
        transport.classList.add('compare-desk-transport');
        transport.prepend(node('span',comparisonText('pairedPlayback'),'compare-desk-transport-label'));
        if(media.requestFullscreen){
          const full = button('⛶',()=>{
            if(document.fullscreenElement===media)document.exitFullscreen().catch(()=>{});
            else media.requestFullscreen().catch(()=>{});
          });
          attribute(full,'aria-label',m('전체 화면'));
          attribute(full,'title',m('전체 화면'));
          transport.append(full);
        }
        // Keep the playable clip usable if its partner is missing or corrupt.
        const syncControls=()=>{
          const broken=videos.some(v=>v.error);
          transport.hidden=broken;
          if(broken)dialog.removeEventListener('keydown',transport.steps.onKey);
          else dialog.addEventListener('keydown',transport.steps.onKey);
          videos.forEach(v=>{
            if(broken)v.pause();
            v.controls=broken&&!v.error;
          });
        };
        for(const v of videos)for(const event of ['loadedmetadata','error'])v.addEventListener(event,syncControls);
        syncControls();
        transport.detachFallback=()=>{
          for(const v of videos)for(const event of ['loadedmetadata','error'])v.removeEventListener(event,syncControls);
        };
        media.append(transport);
      }
      let stopPlot = ()=>{};
      dispose = ()=>{
        stopPlot();
        videos.forEach(video=>video.pause());
        if(transport){
          dialog.removeEventListener('keydown',transport.steps.onKey);
          transport.detachFallback();
          transport.dispose();
        }
      };

      const analysis = node('div',undefined,'compare-desk-analysis');
      const chartBox = node('section',undefined,'compare-desk-chart');
      const options = overlayChoices(bundles);
      const graphTitle = node('h3'), graph = node('div',undefined,'compare-desk-graph');
      const chartHeader = node('div',undefined,'compare-desk-chart-heading');
      chartHeader.append(graphTitle);
      chartBox.append(chartHeader);
      analysis.append(chartBox);
      content.replaceChildren(media,analysis);
      if(options.length){
        const metrics = node('select'), metricLabel = ui('label','그래프 항목');
        for(const optionData of options)metrics.append(option(m(optionData.short),optionData.key));
        const penetration = options.find(item=>item.key==='max_pen' && item.domain.hasValues);
        metrics.value = (penetration ?? options.find(item=>item.domain.hasValues) ?? options[0]).key;
        metricLabel.append(metrics);
        chartHeader.append(metricLabel);
        const legend = node('ul',undefined,'compare-desk-legend');
        conditions.forEach((condition,index)=>
          legend.append(node('li',join(letters[index],' ',condition),index?'compare-desk-key-b':'compare-desk-key-a')));
        chartBox.append(legend,graph,node('p',comparisonText('simulationTime'),'compare-desk-axis'));
        metrics.onchange = plot;
        function plot(){
          stopPlot();
          const choice = options.find(item=>item.key===metrics.value);
          setText(graphTitle,join(m(choice.title),' (mm)'));
          if(choice.domain.hasValues)stopPlot = renderComparisonPlot(graph,choice);
          else graph.replaceChildren(ui('p','유효한 관측값이 없습니다.','hint'));
        }
        plot();
      }else{
        setText(graphTitle,m('그래프 항목'));
        chartBox.append(ui('p','시계열이 기록되지 않았습니다.','hint'));
      }

      const metrics = node('section',undefined,'compare-desk-metrics');
      const {featured,rest} = comparisonMetricRows(runs);
      metrics.append(measurements(featured));
      if(rest.length){
        const all = node('details');
        all.append(ui('summary','전체 측정값'),measurements(rest));
        metrics.append(all);
      }
      analysis.append(metrics);

      function measurements(rows){
        const wrap = node('div',undefined,'compare-desk-table-wrap');
        const table = node('table');
        attribute(table,'aria-label',m('측정 항목'));
        const head = node('thead'), header = node('tr'), label = ui('th','측정 항목');
        label.scope = 'col';
        header.append(label);
        conditions.forEach((condition,index)=>{
          const cell = node('th',join(letters[index],' ',condition));
          cell.scope = 'col';
          header.append(cell);
        });
        head.append(header);
        const values = node('tbody');
        for(const {label,cells} of rows){
          const row = node('tr'), name = node('th',comparisonText(label));
          name.scope = 'row';
          row.append(name);
          cells.forEach(cell=>{
            const shown = cell ? join(format(cell.value),cell.unit?' '+cell.unit:'') : comparisonText('missingMetric');
            row.append(node('td',shown,cell?'':'compare-desk-unmeasured'));
          });
          values.append(row);
        }
        table.append(head,values);
        wrap.append(table);
        return wrap;
      }
    }catch(error){
      if(dialog.open && pending===ticket)content.replaceChildren(ui('p',error.message,'warning'));
    }finally{
      if(pending===ticket)content.setAttribute('aria-busy','false');
    }
  }

  initialize().catch(error=>{
    if(dialog.open)content.replaceChildren(ui('p',error.message,'warning'));
  });
}
// Asset › test · condition › seed. Earlier levels are links back up.
function crumbs(items){
  const nav=node('nav',undefined,'crumbs');attribute(nav,'aria-label',m('경로'));const list=node('ol');
  items.forEach(([label,action],i)=>{const li=node('li');
    if(action){const b=button('',action,'crumb-link');setText(b,label);li.append(b);}else{const span=node('span',label);if(i===items.length-1)span.setAttribute('aria-current','page');li.append(span);}
    list.append(li);});
  nav.append(list);return nav;
}
const stateLabel={ok:'정상',unsettled:'미정지',skipped:'대상 아님',error:'실행 오류'};
function verdictBanner(s){
  const box=node('section',undefined,'asset-verdict'+(s.outcome?' '+s.outcome:''));attribute(box,'aria-label',m('현재 에셋 판정'));
  if(!s.judgment_id){box.append(badge('미판정'),ui('p','아직 에셋 판정이 없습니다. 아래 표에서 영상을 확인한 뒤 오른쪽에 판정을 남겨주세요.','hint'));return box;}
  const top=node('div',undefined,'asset-verdict-top'),details=s.details||{};
  const team=details.kind==='team_decision';
  top.append(badge(team&&s.outcome==='inconclusive'?'팀 보류':outcomes[s.outcome],s.outcome),
    userText('strong',team?t('기록 담당 {reviewer}',{reviewer:s.reviewer}):s.reviewer),node('small',date(s.reviewed_at)));
  if(team)top.prepend(badge('확정된 팀 결론'));
  box.append(top);
  if(details.reasons?.length)box.append(node('p',reasonText(details.reasons),'history-reasons'));
  if(details.memo)box.append(userText('p',details.memo));
  return box;
}
function seedTable(runs,{showJudgments=true}={}){
  const {seeds,rows}=conditionGrid(runs),panel=node('section',undefined,'panel condition-panel'),head=node('div',undefined,'panel-heading');
  head.append(ui('h3','조건 × seed'),ui('small',m('칸을 누르면 그 실행의 영상과 측정값을 봅니다.')));panel.append(head);
  const wrap=node('div',undefined,'table-wrap'),table=node('table',undefined,'seed-table'),thead=node('thead'),tr=node('tr');
  const corner=ui('th','조건');corner.scope='col';tr.append(corner);
  seeds.forEach(seed=>{const th=node('th',String(seed));th.scope='col';tr.append(th);});thead.append(tr);table.append(thead);
  const body=node('tbody');
  rows.forEach(row=>{
    const tr=node('tr'),th=node('th');th.scope='row';th.append(node('span',m(testLabel(row.test)),'seed-test'),node('span',m(conditionLabel(row.condition)),'seed-condition'));tr.append(th);
    seeds.forEach(seed=>{const td=node('td'),r=row.cells.get(seed);
      if(r){const state=cellState(r),b=button('',()=>{detailSection='metrics';showRun(r.run_id);},'seed-cell '+state+(r.judgments?' judged':''));
        setText(b,r.videos?'▶':'');attribute(b,'aria-label',m('{test} · {condition} · seed {seed} · {state}',{test:m(testLabel(row.test)),condition:m(conditionLabel(row.condition)),seed,state:m(stateLabel[state])}));
        attribute(b,'title',m('seed {seed} · {state}{video}{judged}',{seed,state:m(stateLabel[state]),video:r.videos?m(' · 영상 있음'):'',judged:r.judgments?m(' · 실행 판정 있음'):''}));td.append(b);}
      tr.append(td);});
    body.append(tr);
  });
  table.append(body);wrap.append(table);panel.append(wrap);
  const legend=node('div',undefined,'seed-legend');
  [['ok','정상'],['unsettled','미정지'],['skipped','대상 아님'],['error','실행 오류']].forEach(([state,label])=>{const item=node('span');item.append(node('i','', 'seed-cell '+state),ui('span',label));legend.append(item);});
  legend.append(ui('span','▶ 영상 있음'));
  if(showJudgments)legend.append(ui('span','• 실행 판정 있음'));
  panel.append(legend);
  return panel;
}
async function showAsset(id){
  const ticket=++loading;$('#detail').setAttribute('aria-busy','true');
  const writer=session.writer,path='/api/variants/'+id;
  try{
    const [review,personal]=await Promise.all([request(path),
      request(path+'/personal-review'+(view==='mine'&&selectedReviewRound()?.files.some(row=>row.variant_id===id)?'?'+new URLSearchParams({round_id:myRoundId}):''),{headers:writer?.reviewer_id?session.headers(writer):{}})]);
    if(ticket!==loading||writer!==session.writer||(writer?.reviewer_id&&!session.checkWriter(writer)))return;
    const s=review.summary,assignment=personal.assignment;
    if(personal.active&&s.details?.kind==='team_decision'){
      Object.assign(s,{details:null,outcome:null,judgment_id:null,judgments_hidden:true});
      review.history=[];review.discussions=[];
    }
    if(s.independent_review||s.judgments_hidden||personal.active){protectVariant(id,s);renderStats();}
    const hidden=protectedVariants.has(id);
    let runs=allRuns.filter(r=>r.variant_id===id);
    if(hidden)runs=assignment
      ?assignment.runs.map(run=>({...run,videos:run.artifacts.some(a=>a.artifact_type==='video')}))
      :runs.map(run=>({...run,judgments:0}));
    const namespaces=[...new Set(runs.map(r=>r.source_namespace))];
    activeAsset=id;active=null;activeVariant=id;history.replaceState(null,'','#asset-'+id);renderList();const root=$('#detail');root.replaceChildren();
    root.append(crumbs([[namespaces.join(', ')||m('실행 묶음')],[s.asset]]));
    const head=node('div',undefined,'detail-head'),identity=node('div',undefined,'identity'),title=node('div',undefined,'identity-title'),meta=node('div',undefined,'identity-meta');
    title.append(node('h2',s.asset),ui('span','에셋','type-tag'));
    [m('에셋 해시 {version}',{version:versionText(s.asset_version)}),m('실행 {count}',{count:runs.length}),m('미정지 {count}',{count:runs.filter(r=>r.source_status==='unsettled').length})].forEach(t=>meta.append(node('span',t)));
    identity.append(title,meta);head.append(identity);root.append(head);
    if(!hidden||s.details?.kind==='team_decision')root.append(verdictBanner(s));
    const columns=node('div',undefined,'columns asset-page'),side=node('div',undefined,'verdict-column');
    if(s.details?.kind==='team_decision')side.append(teamHistory(review));
    side.append(hidden?personalReviewForm(id,assignment):assetForm({variant_id:id,asset_review:review}));
    if(assignment && writer?.reviewer_id && !assignment.closed_at){
      columns.classList.add('desk-layout');
      const form=side.querySelector('form');
      const desk=evidenceDesk({runs:assignment.runs,variantId:id,form,writer});
      const grid=node('details',undefined,'desk-grid');
      grid.append(ui('summary','조건 × seed'),seedTable(runs,{showJudgments:false}));
      desk.append(grid);columns.append(desk,side);
    }else columns.append(seedTable(runs,{showJudgments:!hidden}),side);
    root.append(columns);pruneCharts();
  }catch(error){
    if(ticket===loading){
      if(error.status===403 && writer?.reviewer_id)session.check();
      notice(error.message,true);showEmpty('에셋을 불러오지 못했습니다.',error.message,true);
    }
  }
  finally{if(ticket===loading)$('#detail').setAttribute('aria-busy','false');}
}
// A small link back to the asset page, where the asset judgment is recorded.
function assetLink(d){
  const s=d.asset_review.summary,card=node('section',undefined,'verdict-card asset-link'),heading=node('div',undefined,'form-heading');
  const team=s.details?.kind==='team_decision';
  heading.append(ui('h3',team?'확정된 팀 결론':d.judgments_hidden?'독립 평가':'에셋 판정'),
    s.outcome?badge(team&&s.outcome==='inconclusive'?'팀 보류':outcomes[s.outcome],s.outcome):
      d.judgments_hidden?badge('판정 가림'):badge('미판정'));card.append(heading);
  card.append(ui('p',d.judgments_hidden?'에셋 화면에서 내 평가와 공개 요약을 확인할 수 있습니다.':
    '에셋 판정은 에셋 화면에서 남깁니다. 조건 × seed 표에서 다른 실행도 함께 볼 수 있습니다.','hint'),
    button('에셋 화면으로',()=>showAsset(d.variant_id),'primary'));
  return card;
}
async function showRun(id,scene){
  const ticket=++loading;$('#detail').setAttribute('aria-busy','true');
  try{
    const {d,series,auxiliary}=await runBundle(id);
    if(ticket!==loading)return;
    if(d.judgments_hidden){protectVariant(d.variant_id,d.asset_review.summary);renderStats();}
    if(protectedVariants.has(d.variant_id)){d.judgments_hidden=true;d.judgments=[];}
    active=id;activeAsset=null;activeVariant=d.variant_id;history.replaceState(null,'','#'+id);renderList();const root=$('#detail');root.replaceChildren();
    const listed=allRuns.find(r=>r.run_id===id),siblings=listed?seedSiblings(allRuns,listed):[],at=siblings.findIndex(r=>r.run_id===id);
    const bar=node('div',undefined,'crumb-bar'),step=node('div',undefined,'seed-step');
    bar.append(crumbs([[d.source_namespace],[d.asset,()=>showAsset(d.variant_id)],[join(m(testLabel(d.test_type)),' · ',m(conditionLabel(d.config.condition)))],[`seed ${d.seed}`]]));
    if(siblings.length>1){
      const prev=button('이전 seed',()=>showRun(siblings[at-1].run_id),'step-button'),next=button('다음 seed',()=>showRun(siblings[at+1].run_id),'step-button');
      prev.disabled=at<=0;next.disabled=at<0||at>=siblings.length-1;step.append(prev,node('span',`${at+1} / ${siblings.length}`),next);bar.append(step);
    }
    root.append(bar);
    const head=node('div',undefined,'detail-head'),identity=node('div',undefined,'identity'),title=node('div',undefined,'identity-title'),meta=node('div',undefined,'identity-meta');
    title.append(node('h2',d.asset),ui('span',testLabel(d.test_type),'type-tag'),badge(executionLabel[d.execution_status]||d.source_status,d.execution_status));
    [m(conditionLabel(d.config.condition)),`MuJoCo ${d.engine_version}`,`seed ${d.seed}`].forEach(t=>meta.append(node('span',t)));
    identity.append(title,meta);const actions=node('div',undefined,'detail-actions');actions.append(button('실행 비교',()=>openRunComparison({d,series,auxiliary})),button('상세 자료',()=>openDetails(d)));head.append(identity,actions);root.append(head);
    if(d.execution_status==='error')root.append(ui('p',m('실행 오류 · {reason}',{reason:d.status_reason||d.source_status}),'warning'));
    if(d.execution_status==='skipped'){
      const reason=d.test_type==='pick' && d.metrics.find(x=>x.metric_name==='precheck')?.metric_text;
      const warning=reason?m('파지 대상 아님 · 사전 검사 {reason}',{reason}):m('대상 아님으로 기록된 결과입니다. 누락이나 불통과로 집계하지 않습니다.');
      root.append(ui('p',warning,'warning neutral'));
    }
    const columns=node('div',undefined,'columns'),left=node('section',undefined,'evidence-column');left.append(mediaPanel(d,scene));
    if(d.execution_status!=='skipped'||series.points.length)left.append(metricStrip(d),chartPanel(series,auxiliary,scene?.channel==='video'?null:scene));
    const side=node('div',undefined,'verdict-column');side.append(assetLink(d));
    if(!d.judgments_hidden)side.append(judgmentForm(d));
    columns.append(left,side);root.append(columns);pruneCharts();
  }catch(error){if(ticket===loading){notice(error.message,true);if(!$('#detail .detail-head'))showEmpty('실행을 불러오지 못했습니다.',error.message,true);}}
  finally{if(ticket===loading)$('#detail').setAttribute('aria-busy','false');}
}
function metricsTable(d){
  const wrap=node('div',undefined,'table-wrap'),table=node('table',undefined,'metric-table');attribute(table,'aria-label',m('전체 측정값'));
  const thead=node('thead'),tr=node('tr');['측정 항목','저장값 · SI','원본 값','상태'].forEach(t=>{const th=ui('th',t);th.scope='col';tr.append(th);});thead.append(tr);table.append(thead);const body=node('tbody');
  d.metrics.forEach(m=>{const row=node('tr'),value=node('td'),raw=node('td');
    value.append(node('span',m.valid?format(m.metric_value??m.metric_text):'—'),node('span',m.valid&&m.metric_value!==null?' '+m.unit:'','unit'));
    raw.append(node('span',m.raw_value),node('span',m.raw_unit?' '+m.raw_unit:'','unit'));
    row.append(node('td',m.metric_name,'metric-name'),value,raw,ui('td',m.valid?'유효':m.invalid_reason==='pick_not_evaluated'?'파지 평가 제외':m.invalid_reason||'미측정'));body.append(row);
  });table.append(body);wrap.append(table);return wrap;
}
// A function, like m(), so the text follows a language change.
const reasonText=reasons=>()=>(reasons||[]).map(r=>t(reasonLabels[r]||r)).join(' · ');
function judgmentHistory(d){
  const section=node('section');
  if(!d.judgments.length){section.append(ui('div','아직 판정이 없습니다. 영상과 측정값을 검토한 뒤 기록해주세요.','history-empty'));return section;}
  d.judgments.forEach(j=>{
    const h=node('article',undefined,'history'),top=node('div',undefined,'history-top');top.append(badge(outcomes[j.outcome],j.outcome),userText('strong',j.reviewer));if(!j.current)top.append(ui('small','이전 판정'));
    const context=node('small');if(j.criterion_key!=='overall')context.append(userText('bdi',j.criterion_key),document.createTextNode(' · '));context.append(userText('bdi',j.protocol_version),document.createTextNode(' · '),node('span',date(j.reviewed_at)));
    h.append(top);if(j.reasons?.length)h.append(node('p',reasonText(j.reasons),'history-reasons'));if(j.rationale)h.append(userText('p',j.rationale));h.append(context);
    if(j.current&&j.criterion_key==='overall'&&canReviseRun(session.writer,j))h.append(button('이 판정 수정',async()=>{
      if(!canReviseRun(session.writer,j))return;
      judgmentDrafts.set(d.run_id,{reviewer:j.reviewer,outcome:j.outcome,reasons:j.reasons||[],rationale:j.rationale,protocol_version:j.protocol_version,evidence_ids:j.evidence_ids||[],supersedes_judgment_id:j.judgment_id});dirtyRuns.delete(d.run_id);
      activeDialog?.close();await showRun(d.run_id);$('#detail [name=rationale]')?.focus();
    },'edit-judgment'));section.append(h);
  });return section;
}
function metadata(d){
  const section=node('section'),list=node('dl',undefined,'metadata-list');
  for(const [key,value]of [['자료 구분',m(originLabel[d.origin])],['실행 묶음',d.source_namespace],['실행 ID',d.run_id],['원본 실행',d.source_run_id],['공통규약 버전',d.config.common_version||m('미기록')],['공통규약 해시',d.config.common_hash||m('미기록')],['에셋 해시',d.asset_version||m('미기록')],['원본 상태',d.source_status],['처리 상태',d.execution_status],['가져온 시각',date(d.imported_at)]])list.append(ui('dt',key),node('dd',value));
  section.append(list);
  if(d.warnings.length){const warnings=node('details');warnings.append(ui('summary',m('자료 확인 사항 · {count}',{count:d.warnings.length})));d.warnings.forEach(t=>warnings.append(ui('p',t,'hint')));section.append(warnings);}
  const raw=node('details');raw.append(ui('summary','전체 실행 설정 · JSON'),node('pre',JSON.stringify(d.raw_meta,null,2)));section.append(raw);
  const files=node('div',undefined,'artifact-list');d.artifacts.forEach(a=>{const link=node('a');link.append(node('span',a.filename),node('small',`${format(a.size_bytes/1024,3)} KiB ↗`));link.href='/api/artifacts/'+a.artifact_id;link.target='_blank';link.rel='noopener';files.append(link);});section.append(files);return section;
}
function detailTabs(d){
  const section=node('section',undefined,'detail-tabs'),tabs=node('div',undefined,'tab-list');tabs.setAttribute('role','tablist');attribute(tabs,'aria-label',m('상세 자료'));section.append(tabs);
  const entries=[['metrics',m('전체 측정값 {count}',{count:d.metrics.length}),metricsTable(d)]];
  if(!d.judgments_hidden)entries.push(['history',m('판정 이력 {count}',{count:d.judgments.length}),judgmentHistory(d)]);
  entries.push(['metadata','검사 조건·파일',metadata(d)]);
  const buttons=[],panels=[];
  entries.forEach(([key,label,content])=>{
    const tab=button(label,()=>select(key)),panel=node('div',undefined,'tab-panel');tab.id='tab-'+key;tab.setAttribute('role','tab');tab.setAttribute('aria-controls','panel-'+key);panel.id='panel-'+key;panel.setAttribute('role','tabpanel');panel.setAttribute('aria-labelledby',tab.id);panel.tabIndex=0;panel.append(content);buttons.push(tab);panels.push(panel);tabs.append(tab);section.append(panel);
    tab.onkeydown=e=>{if(['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){e.preventDefault();const i=buttons.indexOf(tab),next=e.key==='Home'?0:e.key==='End'?entries.length-1:(i+(e.key==='ArrowRight'?1:-1)+entries.length)%entries.length;select(entries[next][0]);buttons[next].focus();}};
  });
  function select(key){detailSection=key;entries.forEach(([id],i)=>{buttons[i].setAttribute('aria-selected',String(id===key));buttons[i].tabIndex=id===key?0:-1;panels[i].hidden=id!==key;});}
  select(entries.some(([key])=>key===detailSection)?detailSection:'metrics');return section;
}
// Overall outcome first; reasons and the memo only matter for fail and hold.
function verdictFields(form,{outcome,reasons=[],memo='',memoName,includePick,explicit=false}){
  const radios=node('fieldset',undefined,'verdicts');radios.append(ui('legend','사람 판정'));
  Object.entries(outcomes).forEach(([value,text])=>{const label=node('label'),radio=node('input');radio.type='radio';radio.name='outcome';radio.value=value;radio.required=explicit;radio.checked=value===(explicit?outcome:outcome||'inconclusive');label.append(radio,ui('span',text));radios.append(label);});
  const box=node('fieldset',undefined,'reason-options');box.append(ui('legend','사유 · 여러 개 선택'));
  Object.entries(reasonLabels).filter(([value])=>includePick||value!=='pick'||reasons.includes(value)).forEach(([value,text])=>{const label=node('label'),check=node('input');check.type='checkbox';check.name='reasons';check.value=value;check.checked=reasons.includes(value);label.append(check,ui('span',text));box.append(label);});
  const memoLabel=ui('label','메모','reason-label'),input=node('textarea');input.name=memoName;multilingual(input,5000);input.value=memo;attribute(input,'placeholder',m('어떤 장면이나 측정값을 근거로 판단했나요?'));memoLabel.append(input);
  const counter=node('div',undefined,'reason-counter');
  const sync=()=>{
    const value={outcome:new FormData(form).get('outcome'),reasons:[...form.querySelectorAll('[name=reasons]:checked')].map(x=>x.value),memo:input.value};
    if(value.outcome==='pass')value.reasons=[];
    box.hidden=!value.outcome||value.outcome==='pass';input.required=Boolean(value.outcome)&&value.outcome!=='pass'&&!value.reasons.length;validateText(input);
    setText(counter,`${codePointLength(input.value).toLocaleString()} / 5,000`);return value;
  };
  return {nodes:[radios,box,memoLabel,counter],sync};
}
function judgmentForm(d){
  const writer=session.writer;
  const draft=judgmentDrafts.get(d.run_id)||{},form=node('form',undefined,'verdict-card');
  const heading=node('div',undefined,'form-heading'),state=ui('span',dirtyRuns.has(d.run_id)?'미저장':'','draft-state'+(dirtyRuns.has(d.run_id)?' dirty':''));heading.append(ui('h3','실행 판정 · 선택'),state);
  form.append(heading);
  if(!writer)return browsing(form);
  if(writer.reviewer_id)form.autocomplete='off';
  const {label:reviewerLabel,input:reviewer}=reviewerField(writer,draft);
  const fields=verdictFields(form,{outcome:draft.outcome,reasons:draft.reasons||[],memo:draft.rationale||'',memoName:'rationale',includePick:d.test_type==='pick'});
  const criterion=ui('label','판정 기준 버전'),version=node('input');version.name='protocol_version';version.value=draft.protocol_version??'review-draft-1';version.required=true;multilingual(version,100);criterion.append(version);
  const evidence=node('details',undefined,'evidence'),evidenceTitle=ui('summary','기준·근거');evidence.append(evidenceTitle,criterion);
  d.artifacts.filter(a=>['video','screenshot','trajectory'].includes(a.artifact_type)).forEach(a=>{const label=node('label'),check=node('input');check.type='checkbox';check.name='evidence';check.value=a.artifact_id;check.checked=(draft.evidence_ids||[]).includes(a.artifact_id);label.append(check,node('span',a.filename));evidence.append(label);});
  const saveLabel=writer.name?m('{reviewer} · 실행 판정 저장',{reviewer:writer.name}):m('판정 저장');
  const submit=ui('button',saveLabel,'primary'),context=node('p',undefined,'save-context');submit.type='submit';
  const current=()=>d.judgments.find(j=>j.current && canReviseRun(writer,j)
    && (writer.reviewer_id || j.reviewer===reviewer.value.trim())
    && j.protocol_version===version.value.trim() && j.criterion_key==='overall');
  const remember=(dirty=false)=>{
    if(writer!==session.writer)return;
    const f=fields.sync(),value={reviewer:reviewer.value,outcome:f.outcome,reasons:f.reasons,rationale:f.memo,criterion_key:'overall',protocol_version:version.value,evidence_ids:[...form.querySelectorAll('[name=evidence]:checked')].map(x=>x.value)};
    const base=draft.protocol_version===value.protocol_version?draft:{};
    value.supersedes_judgment_id=revisionBase(writer,base,'supersedes_judgment_id',current()?.judgment_id);
    judgmentDrafts.set(d.run_id,value);if(dirty){dirtyRuns.add(d.run_id);setText(state,m('미저장'));state.classList.add('dirty');}
    setText(context,m(current()?'현재 판정을 수정하며, 이전 기록은 보존합니다.':'새 판정으로 기록합니다.'));
    setText(evidenceTitle,m('기준·근거 · {count}개 선택',{count:value.evidence_ids.length}));return value;
  };
  form.append(reviewerLabel,...fields.nodes,evidence,submit,context);
  form.addEventListener('input',()=>remember(true));form.addEventListener('change',()=>remember(true));remember();
  form.onsubmit=async e=>{
    e.preventDefault();if(writer!==session.writer||submit.disabled||protectedVariants.has(d.variant_id))return;
    const value=remember();form.querySelectorAll('[data-codepoint-limit]').forEach(validateText);if(!form.reportValidity())return;submit.disabled=true;setText(submit,m('저장 중…'));
    value.protocol_version=value.protocol_version.trim();
    try{
      const saved=await session.save(writer,'/api/runs/'+d.run_id+'/judgments',value);
      if(!saved || !session.checkWriter(writer) || protectedVariants.has(d.variant_id))return;
      judgmentDrafts.set(d.run_id,{...value,reviewer:value.reviewer.trim(),supersedes_judgment_id:saved.judgment_id});dirtyRuns.delete(d.run_id);
      notice('판정과 근거를 저장했습니다.');await refresh();
    }catch(error){if(error.status===409)refreshVisibility();saveFailure(error,form,()=>{
      judgmentDrafts.delete(d.run_id);dirtyRuns.delete(d.run_id);showRun(d.run_id);
    });}
    finally{submit.disabled=false;setText(submit,saveLabel);}
  };
  return form;
}
function personalReviewForm(variantId,assignment){
  const writer=session.writer,form=node('form',undefined,'verdict-card asset-card');
  form.append(ui('h3','내 에셋 평가'));
  if(!writer?.reviewer_id)return browsing(form);
  if(!assignment){
    form.append(ui('p','이 회차에서 내게 배정된 평가가 없습니다.','hint'));
    return form;
  }

  form.autocomplete='off';
  const key='personal:'+assignment.round_id+':'+variantId;
  const [current,...earlier]=assignment.history;
  const scope=ui('p',m('회차 {round} · 기준 {rubric}',{round:assignment.round_id,rubric:assignment.rubric_version}),'hint personal-scope');
  const hash=ui('p',m('에셋 해시 {version}',{version:assignment.asset_hash}),'hint personal-scope');
  const version=node('details',undefined,'file-version');
  version.append(ui('summary',m('파일 버전 {version}',{version:versionText(assignment.asset_hash)})),hash);
  form.append(scope,version);
  if(assignment.closed_at){
    personalDrafts.delete(key);dirtyRuns.delete(key);
    form.append(ui('p','마감된 평가 회차입니다.','hint'));
    appendPersonalHistory(form,assignment.history,'내 평가 이력',assignment.runs);
    form.append(publicationPanel(variantId,assignment.round_id,writer));
    return form;
  }
  const draft=personalDrafts.get(key)??current??{};
  // Keep the revision the reviewer saw even when refreshing a dirty draft.
  const base=personalDrafts.has(key)?draft.supersedes_review_id:current?.review_id??null;
  form.append(reviewerField(writer,draft).label);
  const fields=verdictFields(form,{outcome:draft.outcome,reasons:draft.reasons||[],memo:draft.memo||'',memoName:'memo',includePick:true,explicit:true});
  const evidence=node('details',undefined,'evidence');
  evidence.append(ui('summary','회차 근거 선택'));
  for(const run of assignment.runs){
    const link=ui('a',join(m(testLabel(run.test_type)),' · ',m(conditionLabel(run.condition)),' · seed ',run.seed));
    link.href='#'+run.run_id;
    link.onclick=event=>{event.preventDefault();showRun(run.run_id);};
    const scope=node('div',undefined,'personal-evidence-run');
    scope.append(link,ui('small',join(m('공통규약 해시'),' ',run.common_hash??m('미기록'))));
    for(const artifact of run.artifacts){
      const label=node('label'),check=node('input');
      check.type='checkbox';check.name='evidence';check.value=artifact.artifact_id;
      check.checked=(draft.evidence_ids||[]).includes(artifact.artifact_id);
      label.append(check,userText('span',artifact.filename));scope.append(label);
      const seriesChannel=seriesChannels[artifact.filename];
      const channel=artifact.artifact_type==='video'?'video':
        artifact.artifact_type==='trajectory'&&['asset',run.test_type].includes(seriesChannel)?seriesChannel:null;
      if(channel){
        const time=node('input'),timeLabel=ui('label',channel==='video'?'영상 시점(초)':'시뮬레이션 시점(초)','evidence-time');
        time.type='number';time.name='evidence-time';time.min='0';time.max='86400';time.step='any';
        time.dataset.artifact=artifact.artifact_id;
        time.value=(draft.evidence_points||[]).find(point=>point.artifact_id===artifact.artifact_id)?.seconds??'';
        time.disabled=!check.checked;
        check.addEventListener('change',()=>{time.disabled=!check.checked;});
        timeLabel.append(time);scope.append(timeLabel);
        if(channel==='video'){
          const find=button('시점 찾기',()=>{
            if(!session.checkWriter(writer))return;
            const {dialog,body}=openDialog('시점 찾기','shared-scene');
            const player=mediaPanel({artifacts:[artifact]},{artifact_id:artifact.artifact_id,seconds:time.valueAsNumber});
            const video=player.querySelector('video');
            const use=button('현재 영상 시점 사용',()=>{
              if(!form.isConnected||!session.checkWriter(writer))return;
              time.value=Math.round(video.currentTime*1000)/1000;
              remember(true);dialog.close();time.focus();
            });
            use.disabled=true;
            video.addEventListener('loadedmetadata',()=>{use.disabled=false;});
            body.append(player,use);
          });
          find.disabled=!check.checked;
          check.addEventListener('change',()=>{find.disabled=!check.checked;});
          scope.append(find);
        }
      }
    }
    evidence.append(scope);
  }
  const text=m(current?'{reviewer} · 내 평가 정정':'{reviewer} · 내 평가 제출',{reviewer:writer.name});
  const submit=ui('button',text,'primary'),state=ui('p',dirtyRuns.has(key)?'미저장':'','draft-state dirty');
  submit.type='submit';
  const advance=ui('button','제출 후 다음','primary');
  advance.type='submit';
  const offerNext=()=>view==='mine' && myFilter!=='submitted' && myRoundId===assignment.round_id &&
    Boolean(nextPendingReview(selectedReviewRound(),variantId));
  const selection=node('div',undefined,'desk-selection');
  function summary(){
    selection.replaceChildren();
    for(const check of evidence.querySelectorAll('[name=evidence]:checked')){
      const time=evidence.querySelector('input[data-artifact="'+check.value+'"]');
      const run=assignment.runs.find(r=>r.artifacts.some(a=>a.artifact_id===check.value));
      const file=run.artifacts.find(a=>a.artifact_id===check.value);
      const remove=button('×',()=>{check.checked=false;check.dispatchEvent(new Event('change',{bubbles:true}));});
      attribute(remove,'aria-label',m('근거 삭제 · {name}',{name:file.filename}));
      const line=node('div');
      line.append(node('span',join(m(conditionLabel(run.condition)),' · seed ',run.seed,' · ',file.filename,
        time?.value?' · '+time.value+' s':'')),remove);
      selection.append(line);
    }
  }
  evidence.addEventListener('change',summary);evidence.addEventListener('input',summary);summary();
  form.append(...fields.nodes,selection,evidence,state);
  if(offerNext()){submit.className='';form.append(advance);}
  form.append(submit);
  appendPersonalHistory(form,earlier,'내 이전 평가',assignment.runs);
  form.append(publicationPanel(variantId,assignment.round_id,writer));

  function remember(dirty=false){
    if(writer!==session.writer)return;
    const value={...fields.sync(),round_id:assignment.round_id,supersedes_review_id:base,
      evidence_ids:[...form.querySelectorAll('[name=evidence]:checked')].map(input=>input.value),
      evidence_points:[...form.querySelectorAll('[name=evidence-time]:enabled')].filter(input=>input.value!=='')
        .map(input=>({artifact_id:input.dataset.artifact,seconds:input.valueAsNumber}))};
    if(dirty){personalDrafts.set(key,value);dirtyRuns.add(key);setText(state,m('미저장'));}
    return value;
  }
  form.addEventListener('input',()=>remember(true));
  form.addEventListener('change',()=>remember(true));
  remember();
  form.onsubmit=async event=>{
    event.preventDefault();
    if(writer!==session.writer||submit.disabled||!form.isConnected)return;
    const value=remember();
    form.querySelectorAll('[data-codepoint-limit]').forEach(validateText);
    if(!form.reportValidity())return;
    if(value.evidence_ids.length>20){notice('근거는 20개까지 선택할 수 있습니다.',true);return;}
    const goNext=offerNext()&&event.submitter===advance;
    const savedTicket=loading;
    const action=goNext?advance:submit;
    submit.disabled=advance.disabled=true;setText(action,m('저장 중…'));
    try{
      const saved=await session.save(writer,'/api/variants/'+variantId+'/personal-review',value);
      if(!saved||!session.checkWriter(writer))return;
      personalDrafts.delete(key);dirtyRuns.delete(key);
      notice('내 평가를 저장했습니다.');
      const [refreshed]=await Promise.all([refreshMyReviews(),refreshSharedAvailability()]);
      if(savedTicket!==loading||!form.isConnected||!session.checkWriter(writer))return;
      const next=goNext&&refreshed&&view==='mine'&&nextAfterSave(selectedReviewRound(),assignment.round_id,variantId,myFilter);
      await showAsset(next?.variant_id??variantId);
    }catch(error){
      saveFailure(error,form,()=>{personalDrafts.delete(key);dirtyRuns.delete(key);showAsset(variantId);});
    }finally{submit.disabled=advance.disabled=false;setText(submit,text);setText(advance,m('제출 후 다음'));}
  };
  return form;
}
function appendPersonalHistory(form,entries,label,runs){
  if(!entries.length)return;
  const history=node('details',undefined,'evidence');
  history.append(ui('summary',label));
  for(const entry of entries){
    const item=node('article',undefined,'history');
    item.append(badge(outcomes[entry.outcome],entry.outcome),node('small',date(entry.submitted_at)));
    if(entry.reasons.length)item.append(node('p',reasonText(entry.reasons),'history-reasons'));
    if(entry.memo)item.append(userText('p',entry.memo));
    for(const point of entry.evidence_points||[]){
      const artifact=runs.flatMap(run=>run.artifacts).find(file=>file.artifact_id===point.artifact_id);
      if(artifact)item.append(ui('p',join(artifact.filename,' · ',m(artifact.artifact_type==='video'
        ?'영상 {seconds}초':'시뮬레이션 {seconds}초',{seconds:point.seconds})),'hint'));
    }
    history.append(item);
  }
  form.append(history);
}
function publicationPanel(variantId,roundId,writer){
  const section=node('section',undefined,'publication-summary'),summary=node('p',undefined,'hint');
  summary.setAttribute('role','status');
  const check=button('공개 요약 확인',async()=>{
    if(!session.checkWriter(writer))return;
    check.disabled=true;setText(summary,'');
    try{
      const path='/api/variants/'+variantId+'/review-publication?'+new URLSearchParams({round_id:roundId});
      const result=await request(path,{headers:session.headers(writer)});
      if(!section.isConnected||!session.checkWriter(writer))return;
      if(result.state==='published')setText(summary,m('공개 요약 · 통과 {pass} · 불통과 {fail} · 보류 {inconclusive}',result.outcomes));
      else setText(summary,m(result.state==='evidence_required'?'근거 확인 필요':'공개 대기'));
    }catch(error){
      if(!section.isConnected||!session.checkWriter(writer))return;
      if(error.status===403)session.check();
      setText(summary,m(error.message));
    }finally{check.disabled=false;}
  });
  const open=button('공동 검토 열기',()=>{
    if(session.checkWriter(writer)&&sharedAvailable)enterSharedView({variant_id:variantId,round_id:roundId});
  },'open-shared-review');
  open.hidden=!sharedAvailable;
  section.append(check,open,summary);
  return section;
}
function assetJudgmentItem(j,label){
  const h=node('article',undefined,'history'),top=node('div',undefined,'history-top');top.append(badge(outcomes[j.outcome],j.outcome),userText('strong',j.reviewer));if(label)top.append(ui('small',label));
  h.append(top);const details=j.details||{};
  if(details.reasons?.length)h.append(node('p',reasonText(details.reasons),'history-reasons'));if(details.memo)h.append(userText('p',details.memo));
  const context=node('small');context.append(node('span',m('실행 판정 {count}건 참고',{count:(details.run_judgment_ids||[]).length})),document.createTextNode(' · '),node('span',date(j.reviewed_at)));
  h.append(context);return h;
}
// One judgment per asset file: the latest saved row is the asset's judgment.
function assetForm(d){
  const writer=session.writer,{summary:s,history}=d.asset_review,key='asset:'+d.variant_id,form=node('form',undefined,'verdict-card asset-card');
  // Asset assessments share one latest row, including when the pilot is off.
  const prefill=writer && s.judgment_id && (!writer.reviewer_id || writer.reviewer_id===s.reviewer_id);
  const draft=assetDrafts.get(d.variant_id)||(prefill?{outcome:s.outcome,reasons:s.details?.reasons||[],memo:s.details?.memo||''}:{});
  const heading=node('div',undefined,'form-heading'),state=ui('span',dirtyRuns.has(key)?'미저장':'','draft-state'+(dirtyRuns.has(key)?' dirty':''));heading.append(ui('h3',s.judgment_id?'에셋 판정 수정':'에셋 판정'),state);
  const scope=node('p',undefined,'hint');scope.append(userText('bdi',s.asset),document.createTextNode(' · '),node('span',m(versionText(s.asset_version))));
  form.append(heading,scope,ui('p',m('실행 판정 · 통과 {pass} · 불통과 {fail} · 보류 {hold} · 미판정 {none}',{pass:s.pass_runs,fail:s.fail_runs,hold:s.inconclusive_runs,none:s.runs-s.reviewed_runs}),'hint asset-counts'));
  if(s.fail_runs)form.append(ui('p','불통과 실행이 있습니다. 확인한 뒤 판정해주세요.','asset-warning'));
  function appendHistory(){
    if(history.length>1){const older=node('details',undefined,'evidence');older.append(ui('summary',m('이전 에셋 판정 {count}',{count:history.length-1})));history.slice(1).forEach(j=>older.append(assetJudgmentItem(j)));form.append(older);}
  }
  if(!writer){browsing(form);appendHistory();return form;}
  if(writer.reviewer_id)form.autocomplete='off';
  const {label:reviewerLabel,input:reviewer}=reviewerField(writer,draft);
  const fields=verdictFields(form,{outcome:draft.outcome,reasons:draft.reasons||[],memo:draft.memo||'',memoName:'memo',includePick:true});
  const saveLabel=writer.name?m('{reviewer} · 에셋 판정 저장',{reviewer:writer.name}):m('에셋 판정 저장');
  const submit=ui('button',saveLabel,'primary');submit.type='submit';
  form.append(reviewerLabel,...fields.nodes,submit,ui('p','최신 판정이 에셋 판정이 되고, 이전 판정은 이력으로 남습니다.','save-context'));
  appendHistory();
  const latest=revisionBase(writer,draft,'latest_judgment_id',s.judgment_id);
  const remember=(dirty=false)=>{
    if(writer!==session.writer)return;
    const value={reviewer:reviewer.value,...fields.sync(),latest_judgment_id:latest};
    if(dirty || !writer.reviewer_id)assetDrafts.set(d.variant_id,value);
    if(dirty){dirtyRuns.add(key);setText(state,m('미저장'));state.classList.add('dirty');}
    return value;
  };
  form.addEventListener('input',()=>remember(true));form.addEventListener('change',()=>remember(true));remember();
  form.onsubmit=async e=>{
    e.preventDefault();if(writer!==session.writer||submit.disabled||protectedVariants.has(d.variant_id))return;
    const value=remember();form.querySelectorAll('[data-codepoint-limit]').forEach(validateText);if(!form.reportValidity())return;submit.disabled=true;setText(submit,m('저장 중…'));
    try{
      const saved=await session.save(writer,'/api/variants/'+d.variant_id+'/judgments',value);
      if(!saved || !session.checkWriter(writer) || protectedVariants.has(d.variant_id))return;
      assetDrafts.delete(d.variant_id);dirtyRuns.delete(key);
      notice('에셋 판정을 저장했습니다.');await refresh();
    }catch(error){if(error.status===409)refreshVisibility();saveFailure(error,form,()=>{
      assetDrafts.delete(d.variant_id);dirtyRuns.delete(key);showAsset(d.variant_id);
    });}
    finally{submit.disabled=false;setText(submit,saveLabel);}
  };
  return form;
}
async function renderImports(){
  const rows=await request('/api/imports');setText($('#import-count'),m('최근 {count}건',{count:rows.length}));$('#imports').replaceChildren();
  const labels={imported:'가져옴',duplicate:'중복',conflict:'충돌',invalid:'형식 오류'};
  rows.forEach(r=>{const article=node('article'),body=node('div');body.append(node('strong',r.source_namespace),ui('p',r.diagnostics.message||r.diagnostics.code||'파일 검증 완료'));article.append(badge(labels[r.status]||r.status,['conflict','invalid'].includes(r.status)?'error':''),body,node('small',date(r.created_at)));$('#imports').append(article);});
}
['#asset','#test','#version','#origin','#seed','#namespace'].forEach(id=>$(id).onchange=renderList);
$('#search').oninput=renderList;$('#clear-filters').onclick=clearFilters;
$('#refresh').onclick=refreshCurrentView;
$('#run-queue').addEventListener('click',e=>{const b=e.target.closest('[data-queue]');if(b)setQueue(b.dataset.queue);});
$('#asset-queue').addEventListener('click',e=>{const b=e.target.closest('[data-asset-queue]');if(b)setAssetQueue(b.dataset.assetQueue);});
$('#view-switch').addEventListener('click',event=>{
  const button=event.target.closest('[data-view]');
  if(!button)return;
  const wasShared=view==='shared';
  if(button.dataset.view==='shared'){enterSharedView();return;}
  setView(button.dataset.view);
  if(view==='mine')openFirstMyReview();
  else if(wasShared)refresh();
});
$('#my-review-round').onchange=event=>{
  myRoundId=event.target.value;renderMyReviews();openFirstMyReview();
};
$('#my-review-state').onchange=event=>{myFilter=event.target.value;renderMyReviews();openFirstMyReview();};
$('#my-review-next').onclick=()=>{
  const next=nextPendingReview(selectedReviewRound(),activeVariant);
  if(!next)return;
  myFilter='pending';renderMyReviews();openAsset(next);
  $('#detail').focus();
};
setView(view);
window.addEventListener('beforeunload',e=>{if(dirtyRuns.size){e.preventDefault();e.returnValue='';}});
window.addEventListener('pagehide',()=>{
  try{
    const writer=session.writer;
    if(view==='mine' && writer?.reviewer_id && Date.now()<session.deadline)
      sessionStorage.setItem(queueViewKey,JSON.stringify({owner:writer.reviewer_id,round:myRoundId,filter:myFilter}));
    else sessionStorage.removeItem(queueViewKey);
  }catch{/* Optional preference. */}
  loading++;refreshTicket++;sharedTicket++;sharedPage=null;
  activeDialog?.close();
  for(const selector of ['#run-list','#detail','#stats'])$(selector).replaceChildren();
  $('#run-count').textContent='—';
  if(view==='mine'){
    // A page restored from the browser's back/forward cache needs a fresh
    // session check before any private DOM is reconstructed.
    myQueue.reset();
    for(const selector of ['#my-review-round','#my-review-progress'])$(selector).replaceChildren();
    $('#my-review-next').disabled=true;
  }
});
window.addEventListener('pageshow',async event=>{
  if(!event.persisted)return;
  $('#refresh').disabled=false;$('#refresh').setAttribute('aria-busy','false');
  if(view==='shared'){await refreshSharedPage(sharedOffset,sharedSelection);return;}
  if(view!=='mine'){await refresh();return;}
  const writer=session.writer;
  await refreshMyReviews();
  if(writer!==session.writer)return;
  if(activeAsset)showAsset(activeAsset);
  else if(active)showRun(active);
  else if(view==='mine')openFirstMyReview();
  else refresh();
});
window.addEventListener('focus',refreshVisibility);
setInterval(()=>{if(document.visibilityState==='visible')refreshVisibility();},30_000);
try{await session.open();}catch(error){notice(error.message,true);}
renderReviewer(!session.writer);
let queuePreference;
try{queuePreference=takeMyReviewPreference(sessionStorage,queueViewKey,session.writer);}catch{/* Optional preference. */}
await Promise.all([refreshMyReviews(queuePreference),refreshSharedAvailability()]);
refresh();
