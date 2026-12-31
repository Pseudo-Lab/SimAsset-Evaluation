import {assignmentRuns,summarize,fetchRuns} from './asset-list.mjs';
import {matchesAsset} from './meeting/ui.mjs';
import {parseScene} from './meeting/scene-link.mjs';
let pendingScene=parseScene(location.hash);
import {extraKind,isExtra,kindLabels,replayLabels,softFields,spinNotes,videoMessage} from './extra-review.mjs';
import {videoView} from './video-view.mjs';
import {coverRuns,visualClip,frameQueue,decodeFrame} from './thumbnail-frames.mjs';
import {pane,divider,displayName,sharedQuery,editName,onAliasChange} from './review-layout.mjs';
import {inspectionGroups,inspectionValue,firstClip,videoContext,executionSettings} from './view-model.mjs';
import {mountRubricChecks} from './review-hints.mjs';
import {observationCounts,linkedReasons} from './observation-filter.mjs';
import {mountOpinionGroups,highlightMemo} from './meeting/opinions.mjs';
import {formDraft} from './meeting/discussion.mjs';
import {originLabel,outcomes,reasonLabels,executionLabel,testLabel,conditionLabel,versionText,format,conditionGrid,cellState,conditionReason,reasonOptions,seriesSegments,engineNames,knownEngine} from './view-model.mjs';
import {purpose,pairOptions,canPair,measurementChart,mountConditionPair,comparisonOrder,measuredMetrics} from './inspection-compare.mjs';
import {conditionCaption,conditionText,jointAction,executionLabelLine,executionLabels,executionMetadata} from './execution-labels.mjs';
import {m,t,join,dateText,setText,attribute,initializeLanguage} from './i18n.mjs';
import {codePointLength,invalidUnicode,searchText} from './unicode.mjs';
import {chartChoices,chartDomain,observationAt,comparisonOptions,comparisonContext,citedClipTime,clipTime,seekClip,frameAt,frameCount,frameTime,setVideoFps,videoFps} from './comparison.mjs';
import {declaredReference,dropTimeline,nearestSample,replaySamples,comparisonFrame} from './comparison.mjs';
import {ReviewerSession,revisionBase} from './reviewer-session.mjs';
import {MyReviewQueue,filterMyReviews,nextPendingReview,roundProgress,takeMyReviewPreference} from './my-review-queue.mjs';
import {resolveSharedScene,seekSharedScene,sharedSceneAddress,sharedSceneEntries,SharedSceneRequest} from './shared-scenes.mjs';
import {reasonName,useRubrics,reasonGroups,sceneReasons,orderReasons,otherReason,reasonEvidenceChoices,reasonEvidenceChannel,selectedReasonEvidence} from './personal-review-reasons.mjs';
initializeLanguage();
const $=selector=>document.querySelector(selector);
const node=(tag,text,cls)=>{const e=document.createElement(tag);if(text!==undefined)setText(e,text);if(cls)e.className=cls;return e;};
const ui=(tag,key,cls)=>node(tag,typeof key==='function'?key:m(key),cls);
const button=(text,action,cls)=>{const b=ui('button',text,cls);b.type='button';b.onclick=action;return b;};
const badge=(text,status='')=>ui('span',text,'badge '+status);
const date=dateText;
const option=(label,value)=>{const o=new Option('',value);setText(o,label);return o;};
const assetDrafts=new Map(), personalDrafts=new Map(), teamDrafts=new Map(), dirtyRuns=new Set();
let runGroups=[],indexReady=false,detailAbort,searchTimer,searchController,conditionRows,idHits=[];
let allRuns=[],active=/^#[0-9a-f-]{36}$/.test(location.hash)?location.hash.slice(1):null;
let activeAsset=/^#asset-[0-9a-f-]{36}$/.test(location.hash)?location.hash.slice(7):null;
let loading=0,refreshTicket=0,assetQueue='target',detailSection='metrics',noticeTimer,assetJudgments=new Map(),activeVariant=null;
const generalView='assets';
let view=generalView,myRoundId='',myFilter='all',sharedSort='default',sharedDecision='all',sharedSearch='',sharedSearchTimer=0;
const myQueue=new MyReviewQueue();
const sharedLabels={evidence_required:'근거 확인 필요',evaluating:'평가 중',awaiting_more:'추가 평가 대기',
  mixed:'함께 검토',hold:'확인할 점이 있어요',different_reasons:'관찰 내용 공유',agreement:'합의 후보'};
const decisionLabels={pass:'팀 결론: 통과',fail:'팀 결론: 불통과',inconclusive:'팀 결론: 보류'};
const decisionBadge=outcome=>badge(decisionLabels[outcome]??'확정된 팀 결론',outcome);
const reasonChecks={
  penetration:'외형과 충돌 형상을 비교하고 접촉 관통 깊이가 커지는 구간을 확인하세요.',
  stability:'초기 자세를 확인한 뒤 흔들림과 정지 여부를 보세요.',
  motion:'미끄러지거나 구르거나 넘어지기 시작한 순간을 살펴보세요.',
  cavity:'홈 입구의 충돌 형상과 공의 진입 깊이를 확인하세요.',
  pick:'접촉, 들어 올리기, 이송 구간에서 물체의 움직임과 패드 관통을 확인하세요.',
};
// Condition reasons ("drop:base") point at the check for their test.
const testChecks={settle:'stability',drop:'penetration',incline:'motion',spin:'motion',pick:'pick',probe:'cavity'};
const reasonCheck=reason=>reasonChecks[reason]||reasonChecks[testChecks[String(reason).split(':')[0]]]||'';
// Run judgments keep their own labels, so they skip the rubric names.
function reasonLabel(reason,rubric=true,run){
  if(rubric&&reasonName(reason))return t(reasonName(reason));
  if(reasonLabels[reason])return t(reasonLabels[reason]);
  const at=String(reason).indexOf(':');
  return at<0?reason:`${t(testLabel(reason.slice(0,at)))} · ${conditionText(run??{test_type:reason.slice(0,at),condition:reason.slice(at+1)})()}`;
}
let pageRequest;
let sharedAvailable=false,sharedPage=null,sharedOffset=0,sharedTicket=0,sharedSelection=null;
let sharedEvidence=null;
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
function openDetails(d,other,elapsed){
  const {body}=openDialog('상세 자료','details-dialog');
  const runs=other?comparisonOrder(d,other):[d];
  const header=node('div',undefined,'detail-context'),tabs=node('div');
  const describe=run=>join(conditionText(run),' · ',m('시드 {seed}',{seed:run.seed}),' · ',run.run_id.slice(0,8));
  const show=run=>{
    // Keep the same disclosure rules when opening the second run of a pair.
    const privateRun=runs.some(r=>r.judgments_hidden||protectedVariants.has(r.variant_id));
    tabs.replaceChildren(detailTabs(privateRun?{...run,judgments_hidden:true,judgments:[]}:run));
  };
  header.append(node('strong',join(displayName(d.asset),' · ',m(testLabel(d.test_type)))));
  if(other){
    const select=node('select');attribute(select,'aria-label',m('상세 자료 대상'));
    runs.forEach((run,i)=>select.append(option(join(m(i?'오른쪽':'왼쪽'),' · ',describe(run)),run.run_id)));
    select.value=d.run_id;
    select.onchange=()=>show(runs[select.selectedIndex]);
    header.append(select);
    if(Number.isFinite(elapsed))header.append(ui('span',m('영상 {seconds}초',{seconds:elapsed.toFixed(3)}),'hint'));
  }else header.append(node('span',describe(d)));
  body.append(header,tabs);show(d);
}
async function runBundle(id){
  const [d,series]=await Promise.all([request('/api/runs/'+id),request('/api/runs/'+id+'/series')]);
  const channel=d.artifacts.some(file=>reasonEvidenceChannel(d,file)==='soft')?'soft':
    ['probe','pick'].includes(d.test_type)?d.test_type:null;
  const auxiliary=channel?await request('/api/runs/'+id+'/series?channel='+channel):null;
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
  includeQueues:true,
  changed(){
    const wasPrivate=view==='mine'||view==='shared';
    reviewAccess.mine='평가 배정을 확인하고 있습니다.';
    reviewAccess.shared='공동 검토 목록을 확인하고 있습니다.';
    resetMyReviewView();resetSharedView();
    $('#run-list').setAttribute('aria-busy','false');
    if(wasPrivate){
      activeAsset=active=activeVariant=null;
      history.replaceState(null,'','#detail');
    }
    loading++;
    assetDrafts.clear();personalDrafts.clear();teamDrafts.clear();dirtyRuns.clear();detailSection='metrics';
    activeDialog?.close();$('#detail').replaceChildren();pruneCharts();
    renderReviewer(false);
    if(activeAsset)showAsset(activeAsset);
    else if(active)showRun(active);
    else refresh();
    refreshMyReviews(undefined,true);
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
    const start=button(writer?'평가자 전환':'평가자 설정',()=>changeReviewer(select.value),'primary');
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
  const metadata=assetJudgments.get(id)??summary;
  assetJudgments.set(id,summary?.details?.kind==='team_decision'?summary:{
    variant_id:id,asset:metadata?.asset,asset_version:metadata?.asset_version,judgments_hidden:true
  });
  assetDrafts.delete(id);dirtyRuns.delete('asset:'+id);
  for(const run of allRuns){
    if(run.variant_id!==id)continue;
    run.judgments=null;run.judgments_hidden=true;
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
    }else if(view==='shared'&&changed.includes(sharedSelection?.variant_id)&&!comparisonDialog?.open){
      // The desk revalidates its selected publication independently. A list refresh
      // must not tear it down when the user is reviewing another asset.
      clearSharedEvidence();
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
  $('.totals').hidden=view==='mine'||view==='shared';
  const namespace=$('#namespace').value,runs=summarize(runGroups,assetJudgments,view==='assets'?namespace:'','all');
  setText($('.overview-caption'),m(view==='mine'||view==='shared'?'영상과 측정값을 함께 보고, 판정 근거를 남깁니다.':
    view==='assets'&&namespace?'선택한 실행 묶음 합계 · 검색과 필터는 목록에만 적용됩니다.':'모든 실행 묶음 합계 · 검색과 필터는 목록에만 적용됩니다.'));
  const variants=new Set(runs.map(r=>r.variant_id));
  const counts=[
    [runs.reduce((n,r)=>n+r.runs,0),'저장된 실행'],[new Set(runs.map(r=>r.asset)).size,'에셋 이름'],
    [runs.reduce((n,r)=>n+r.reviewed,0),'이전 판정이 있는 실행'],
    [[...assetJudgments.values()].filter(j=>variants.has(j.variant_id)&&!j.judgments_hidden&&j.outcome).length,'판정된 에셋'],
  ];
  for(const [value,label]of counts){
    const stat=node('div',undefined,'stat');stat.append(node('b',value.toLocaleString('ko-KR')),ui('span',label));$('#stats').append(stat);
  }
}
function optionFilter(id,values,label,display=v=>v){
  const select=$(id),old=select.value;select.replaceChildren(option(m(label),''));
  [...new Set(values)].sort().forEach(v=>select.add(option(display(v),v)));
  select.value=[...select.options].some(o=>o.value===old)?old:'';
}
function refreshAliases(){
  const heading=$('#detail h2[data-asset-name]');
  if(heading)setText(heading,displayName(heading.dataset.assetName));
  $('#run-list').replaceChildren();
  renderList();
}
onAliasChange(refreshAliases);
window.addEventListener('simasset-language-change',refreshAliases);
async function refresh(prefetch=null){
  const ticket=++refreshTicket;$('#refresh').disabled=true;$('#refresh').setAttribute('aria-busy','true');
  try{
    const previous=loading;
    const {groups,assets,target}=(prefetch instanceof Promise&&await prefetch)||await request('/api/asset-index'+(active?'?run_id='+encodeURIComponent(active):''));
    if(ticket!==refreshTicket)return;
    const first=!indexReady;
    indexReady=true;runGroups=groups;conditionRows=null;idHits=[];
    assetJudgments=new Map(assets.map(j=>[j.variant_id,j]));
    for(const row of assets)if(row.independent_review||row.judgments_hidden)protectedVariants.add(row.variant_id);
    for(const id of protectedVariants)protectVariant(id,assetJudgments.get(id));
    optionFilter('#namespace',groups.map(r=>r.source_namespace),'모든 실행 묶음');
    if(first&&groups.length){
      const linked=groups.filter(r=>r.variant_id===activeAsset);
      $('#namespace').value=target?.source_namespace??(linked.length>1?'':(linked[0]??groups[0]).source_namespace);
    }
    renderStats();renderList();
    if($('#search').value)filterList();
    if(view==='shared'||previous!==loading)return;
    if(activeAsset)await showAsset(activeAsset);
    else if(active&&target)await showAsset(target.variant_id,active);
    else if(active)showEmpty('근거 영상을 찾을 수 없습니다.','에셋을 선택해주세요.');
    else if(groups.length)showEmpty('에셋을 선택해주세요.','목록에서 에셋을 선택하면 검사 결과와 영상을 불러옵니다.');
    else showEmpty('아직 가져온 실행이 없습니다.','결과 폴더를 가져오면 영상과 측정값이 여기에 표시됩니다.');
    if($('.imports').open)await renderImports();
  }catch(error){if(ticket!==refreshTicket)return;notice(error.message,true);if(!indexReady)showEmpty('결과를 불러오지 못했습니다.','서버 연결을 확인한 뒤 다시 시도해주세요.',true);}
  finally{if(ticket===refreshTicket){$('#refresh').disabled=false;$('#refresh').setAttribute('aria-busy','false');}}
}
function showEmpty(title,text,retry=false){const e=node('div',undefined,'empty');e.append(node('div','◇','empty-symbol'),ui('h2',title),ui('p',text));if(retry)e.append(button('다시 불러오기',refresh));$('#detail').replaceChildren(e);}
function setView(value){
  if((value==='mine'&&!myQueue.rounds.length)||(value==='shared'&&!sharedAvailable))return;
  if(view==='shared'&&value!=='shared'){
    detailAbort?.abort();pageRequest?.abort();sharedTicket++;$('#run-list').setAttribute('aria-busy','false');
    loading++;activeDialog?.close();sharedSelection=null;
    clearSharedEvidence();
    $('#detail').setAttribute('aria-busy','false');$('#detail').replaceChildren();
  }
  view=value;
  const mine=value==='mine',shared=value==='shared';
  $('#detail').classList.toggle('shared-detail',shared);
  document.querySelectorAll('[data-view]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.view===value)));
  $('#asset-controls').hidden=value!=='assets';
  $('#my-review-controls').hidden=!mine;
  $('#shared-controls').hidden=!shared;
  $('#global-search').hidden=$('.sidebar-footer').hidden=$('#stats').hidden=mine||shared;
  setText($('#list-title'),m(mine?'내 평가 목록':shared?'공동 검토 목록':value==='assets'?'에셋 목록':'실행 기록'));
  renderStats();
  renderList();
}
const reviewAccess={mine:'평가 배정을 확인하고 있습니다.',shared:'공동 검토 목록을 확인하고 있습니다.'};
function showReviewAccess(){
  const mine=$('[data-view=mine]'),shared=$('[data-view=shared]');
  const common=!session.enabled?'평가자별 작업이 꺼져 있습니다.':!session.browser||!session.reviewers.length?
    '평가자 선택을 사용할 수 없어 조회만 가능합니다.':!session.writer?.reviewer_id?'평가자를 선택하면 배정된 작업을 확인할 수 있습니다.':'';
  const reasons=[];
  for(const [item,available,reason] of [[mine,myQueue.rounds.length,reviewAccess.mine],
    [shared,sharedAvailable,reviewAccess.shared]]){
    item.hidden=false;
    item.disabled=!available||!!common;
    if(item.disabled){
      item.setAttribute('aria-describedby','review-access');
      attribute(item,'title',m(common||reason));
      if(!common)reasons.push(m(reason));
    }else{
      item.removeAttribute('aria-describedby');attribute(item,'title','');
    }
  }
  let note=$('#review-access');
  if(!note){
    note=node('p',undefined,'hint');note.id='review-access';note.setAttribute('role','status');
    mine.closest('.view-task').append(note);
  }
  setText(note,common?m(common):()=>reasons.map(fn=>fn()).join(' '));
  note.hidden=!common&&!reasons.length;
}
function selectedReviewRound(){return myQueue.rounds.find(round=>round.round_id===myRoundId);}
function resetMyReviewView(){
  myQueue.reset();myRoundId='';myFilter='all';
  showReviewAccess();
  $('#my-review-round').replaceChildren();
  setText($('#my-review-progress'),'');
  try{sessionStorage.removeItem(queueViewKey);}catch{/* Optional preference. */}
  if(view==='mine')setView(generalView);
}
async function refreshMyReviews(preference,includeShared=false){
  try{
    if(!await myQueue.refresh(session,request,includeShared))return;
    if(includeShared)applySharedAvailability(myQueue.sharedAvailable);
    const rounds=myQueue.rounds;
    reviewAccess.mine='내게 배정된 평가가 없습니다.';
    showReviewAccess();
    if(!rounds.length){resetMyReviewView();return true;}
    myRoundId=preference?.round??myRoundId;
    if(!selectedReviewRound())myRoundId=rounds[0].round_id;
    if(preference && ['all','pending','submitted'].includes(preference.filter))myFilter=preference.filter;
    const select=$('#my-review-round');
    select.replaceChildren(...rounds.map(round=>option(round.round_id,round.round_id)));
    if(preference)setView('mine');
    else if(view==='mine')renderMyReviews();
    return true;
  }catch(error){
    if(includeShared)refreshSharedAvailability();
    reviewAccess.mine='평가 배정을 확인할 수 없습니다.';
    showReviewAccess();notice(error.message,true);
  }
}
async function refreshCurrentView(){
  if(view==='shared')return refreshSharedPage(sharedOffset,sharedSelection);
  if(view!=='mine')return Promise.all([refreshMyReviews(undefined,true),refresh()]);
  const writer=session.writer,button=$('#refresh');
  button.disabled=true;button.setAttribute('aria-busy','true');
  try{
    if(!await refreshMyReviews()||writer!==session.writer)return;
    if(view==='mine'&&!selectedReviewRound()?.files.some(file=>file.variant_id===activeVariant))
      await syncMySelection();
    else if(activeAsset)await showAsset(activeAsset);
    else if(active)await showRun(active);
  }finally{
    button.disabled=false;button.setAttribute('aria-busy','false');
  }
}
function resetSharedView(){
  pageRequest?.abort();
  sharedAvailable=false;sharedPage=null;sharedSelection=null;sharedOffset=0;sharedTicket++;
  showReviewAccess();
  if(view==='shared')setView(generalView);
}
function applySharedAvailability(available){
    if(available===undefined){refreshSharedAvailability();return;}
    sharedAvailable=available;
    reviewAccess.shared='함께 검토할 항목이 없습니다.';
    if(available && pendingScene && view!=='shared') enterSharedView(pendingScene);
    showReviewAccess();
    document.querySelectorAll('.open-shared-review').forEach(button=>{button.hidden=!available;});
}
async function refreshSharedAvailability(){
  const writer=session.writer;
  if(!writer?.reviewer_id)return;
  try{
    const {available}=await request('/api/shared-review-queue?limit=0',{headers:session.headers(writer)});
    if(!session.checkWriter(writer))return;
    applySharedAvailability(available);
  }catch(error){
    if(writer!==session.writer)return;
    reviewAccess.shared='공동 검토 목록을 확인할 수 없습니다.';
    showReviewAccess();
    if(error.status===403)session.check();
  }
}
function sharedPath(row,resource='shared-review'){
  return '/api/variants/'+row.variant_id+'/'+resource+'?'+new URLSearchParams({round_id:row.round_id});
}
function sharedFailCount(outcomes){
  return {fail:outcomes.fail??0,hold:outcomes.inconclusive??0,total:Object.values(outcomes).reduce((sum,count)=>sum+count,0)};
}
function sameSharedCase(a,b){return a?.variant_id===b?.variant_id && a?.round_id===b?.round_id;}
function enterSharedView(row){
  detailAbort?.abort();
  loading++;refreshTicket++;activeDialog?.close();
  clearSharedEvidence();
  sharedSelection=null;
  $('#refresh').disabled=false;$('#refresh').setAttribute('aria-busy','false');
  activeAsset=active=activeVariant=null;
  history.replaceState(null,'','#detail');
  setView('shared');
  $('#detail').setAttribute('aria-busy','false');
  showEmpty('공동 검토 목록','목록에서 에셋을 선택하세요.');
  refreshSharedPage(0,row);
}
async function refreshSharedPage(offset,row){
  pageRequest?.abort();
  const {signal}=pageRequest=new AbortController();
  const writer=session.writer,ticket=++sharedTicket,detailTicket=loading;
  if(!writer?.reviewer_id)return;
  const list=$('#run-list');
  list.setAttribute('aria-busy','true');
  try{
    const path='/api/shared-review-queue?'+new URLSearchParams({offset,limit:sharedPageSize,sort:sharedSort,decision:sharedDecision,q:sharedQuery(sharedSearch)});
    const page=await request(path,{headers:session.headers(writer),signal});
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
  const covers=listCovers();
  const list=$('#run-list'),files=sharedPage?.files??[];
  list.replaceChildren();
  $('#run-count').textContent=files.length?`${sharedOffset+1}–${sharedOffset+files.length}`:'—';
  for(const row of files){
    const current=sameSharedCase(row,sharedSelection);
    const item=button('',()=>showSharedReview(row,true),'run asset-row'+(current?' active':''));
    item.setAttribute('aria-current',String(current));
    const name=node('span',undefined,'shared-asset-name');
    item.title=row.asset;
    name.append(userText('strong',displayName(row.asset)),row.decided?decisionBadge(row.decision_outcome??undefined):badge(sharedLabels[row.status]));
    if(row.outcomes)name.append(badge(()=>t('불통과 {fail} · 보류 {hold} / {total}',sharedFailCount(row.outcomes)),'shared-fail-count'));
    item.title+='\n'+row.round_id+' · '+versionText(row.asset_hash);
    item.append(name);addThumbnail(item,covers.get(row.variant_id));
    list.append(item);
  }
  if(!files.length)list.append(ui('p',!sharedPage?'공동 검토 목록을 불러오는 중입니다.'
    :sharedSearch||sharedDecision!=='all'?'조건에 맞는 공동 검토 사례가 없습니다.':'조회할 수 있는 공동 검토 사례가 없습니다.','list-empty'));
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
  detailAbort?.abort();detailAbort=new AbortController();
  const {signal}=detailAbort;
  sharedSelection=row;
  clearSharedEvidence();
  renderSharedQueue();root.replaceChildren();root.setAttribute('aria-busy','true');
  if(focus)root.focus();
  try{
    const headers=session.headers(writer);
    const [result,decision]=await Promise.all([
      request(sharedPath(row),{headers,signal}),request(teamDecisionPath(row),{headers,signal}),
    ]);
    if(ticket!==loading||view!=='shared'||!session.checkWriter(writer))return;
    for(const item of sharedPage?.files??[])if(sameSharedCase(item,row))item.status=result.status;
    renderSharedQueue();
    const head=node('header',undefined,'detail-head shared-heading'),identity=node('div',undefined,'identity');
    const info=node('details',undefined,'round-info');
    const title=node('div',undefined,'identity-title');
    title.append(userText('h2',displayName(result.asset)),assetInfoButton(row.variant_id));
    identity.append(title,info);
    info.append(ui('summary',m('회차 {round} · 기준 {rubric}',{round:result.round_id,rubric:result.rubric_version}),'hint'),
      ui('p',m('에셋 해시 {version}',{version:result.asset_hash}),'hint'));
    if(decision.available)info.append(
      ui('p',decision.closed_at?m('운영자 마감 · {when}',{when:date(decision.closed_at)}):'운영자 마감 대기','hint'),
      ui('p','배정자 누구나 팀 결론을 기록할 수 있습니다.','hint'));
    const actions=node('div',undefined,'shared-heading-actions');
    actions.append(result.outcomes&&decision.decision?decisionBadge(decision.decision.outcome):badge(sharedLabels[result.status]));
    if(decision.available)actions.append(button('팀 결론으로 이동',()=>root.querySelector('.team-decision')?.focus()));
    if(result.outcomes){
      actions.append(button('비교 화면 열기',()=>openDesk({...row,asset:result.asset,asset_hash:result.asset_hash},writer)));
      actions.append(button('회의 보기',()=>openDesk({...row,asset:result.asset,asset_hash:result.asset_hash},writer,{meeting:true})));
    }
    head.append(identity,actions);root.append(head);
    useRubrics(result.rubrics);
    if(result.outcomes){
      renderSharedEvidence(root,row,result,writer);
      const panel=root.querySelector('.shared-scene-workspace');
      evidenceSections(panel,result);
      const toggle=button('근거 목록 접기',null,'pane-toggle');
      actions.append(toggle);
      sharedPaneCleanup=pane({root:panel,side:panel.querySelector('.shared-scene-list'),
        handle:divider(panel,'근거 목록 너비 조절'),toggle,key:'evidence',min:224,
        maximum:w=>w*.48,opened:'근거 목록 접기',closed:'근거 목록 펼치기'});
    }
    else if(result.evidence_issue==='mixed_common_protocol')
      root.append(ui('p','공통규약 기록이 섞여 있습니다. 같은 규약의 근거로 새 회차를 배정해주세요.','hint'));
    else root.append(ui('p',result.status==='evidence_required'
      ?'고정된 근거를 확인할 때까지 비교할 수 없습니다.'
      :'공개 조건이 충족되면 익명 결과와 근거를 확인할 수 있습니다.','hint'));
    if(result.opinions?.length&&result.rubrics?.length){
      const host=node('section',undefined,'panel shared-assessment');
      root.append(host);
      mountRubricChecks(host,signal=>request(sharedPath(row,'review-hint'),{
        method:'POST',headers:session.headers(writer),cache:'no-store',signal,
      }),{ai:result.ai_enabled,outcomes:result.outcomes,team:decision.decision,openRun:id=>showRun(id)});
    }
    if(decision.available)root.append(teamDecisionPanel(row,result,decision,writer));
    root.scrollTop=0;
    if(pendingScene&&sameSharedCase(row,pendingScene)&&result.outcomes){
      const scene=pendingScene;pendingScene=null;
      openDesk({...row,asset:result.asset,asset_hash:result.asset_hash},writer,scene);
    }
  }catch(error){
    if(ticket!==loading||!session.checkWriter(writer))return;
    if(error.status===403)session.check();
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
  if(judgment.rubrics?.length)item.append(ui('p',m('걸린 루브릭 · {names}',{names:judgment.rubrics.join(', ')}),'hint'));
  if(details.followup)item.append(ui('p',m('다음 확인 · {reviewer} · {date}',
    {reviewer:details.followup.reviewer,date:details.followup.date}),'hint'),userText('p',details.followup.check));
  const list=node('ul',undefined,'shared-findings');
  for(const file of details.evidence){
    const li=node('li'),label=join(m(testLabel(file.test_type)),' · ',conditionText(file),' · ',m('시드 {seed}',{seed:file.seed}),' · ',file.filename);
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
  const box=node('section',undefined,'verdict-card asset-card confirmed-decision');
  const current=review.history.find(row=>row.judgment_id===review.summary.judgment_id)??review.summary;
  const earlier=review.history.filter(row=>row.judgment_id!==current.judgment_id);
  box.append(ui('h3','확정된 팀 결론'),teamDecisionItem(current),node('small',date(current.reviewed_at)));
  if(earlier.length){
    const history=node('details');
    history.append(ui('summary','팀 결론 이력'),...earlier.map(teamDecisionItem));
    box.append(history);
  }
  if(review.discussions?.length)box.append(discussionList(review.discussions));
  return box;
}
function teamEvidencePicker(runs,draft){
  const picker=node('details',undefined,'evidence team-evidence-picker'),title=node('summary');
  const filter=node('select',undefined,'team-evidence-filter'),list=node('div',undefined,'team-evidence-list');
  const selected=node('div',undefined,'team-evidence-selected'),rows=[];
  attribute(filter,'aria-label',m('검사 선택'));
  filter.append(option(m('전체 검사'),''));
  for(const test of new Set(runs.filter(run=>run.artifacts.length).map(run=>run.test_type)))
    filter.append(option(m(testLabel(test)),test));
  filter.hidden=filter.options.length<3;
  filter.onchange=()=>{
    for(const scope of list.children)scope.hidden=!!filter.value&&scope.dataset.test!==filter.value;
    list.scrollTop=0;
  };
  picker.append(title,filter,list);
  selected.setAttribute('role','group');attribute(selected,'aria-label',m('선택한 근거'));
  for(const run of runs){
    if(!run.artifacts.length)continue;
    const caption=join(m(testLabel(run.test_type)),' · ',conditionText(run),' · ',m('시드 {seed}',{seed:run.seed}));
    const scope=node('div',undefined,'personal-evidence-run');
    scope.dataset.test=run.test_type;scope.append(ui('strong',caption));list.append(scope);
    for(const artifact of run.artifacts){
      const label=node('label'),check=node('input'),item=node('div',undefined,'team-evidence-item');
      check.type='checkbox';check.name='team-evidence';check.value=artifact.artifact_id;
      check.checked=draft.evidence_ids?.includes(artifact.artifact_id)??false;
      const name=join(caption,' · ',artifact.filename);
      attribute(check,'aria-label',name);
      label.append(check,userText('span',artifact.filename));scope.append(label);
      item.append(ui('span',name));
      let time;
      if(artifact.channel){
        const kind=m(artifact.channel==='video'?'영상 시점(초)':'시뮬레이션 시점(초)'),timeLabel=ui('label',kind,'evidence-time');
        time=node('input');time.type='number';time.name='team-time';time.min='0';time.max='86400';time.step='any';
        time.dataset.artifact=artifact.artifact_id;attribute(time,'aria-label',join(kind,' · ',name));
        time.value=draft.evidence_points?.find(point=>point.artifact_id===artifact.artifact_id)?.seconds??'';
        timeLabel.append(time);item.append(timeLabel);
      }
      const remove=button('선택 해제',()=>{
        check.click();
        (selected.querySelector('.team-evidence-item:not([hidden]) button')??title).focus();
      });
      attribute(remove,'aria-label',join(m('선택 해제'),' · ',name));
      item.append(remove);selected.append(item);
      rows.push({check,time,item});
    }
  }
  function update(outcome){
    let count=0;
    for(const {check,item,time} of rows){
      item.hidden=!check.checked;
      if(time)time.disabled=!check.checked;
      if(check.checked)count++;
    }
    selected.hidden=!count;
    setText(title,join(m(outcome==='pass'?'핵심 근거 선택 (통과는 선택 사항)':'핵심 근거 선택'),
      ' · ',m('파일 {total}개 중 {count}개 선택',{total:rows.length,count})));
  }
  // A test filter only changes visibility. Keep the original file order and times across modes.
  function read(){
    const chosen=rows.filter(row=>row.check.checked);
    return {
      evidence_ids:chosen.map(({check})=>check.value),
      evidence_points:chosen.filter(({time})=>time&&time.value!=='')
        .map(({time})=>({artifact_id:time.dataset.artifact,seconds:time.valueAsNumber})),
    };
  }
  return {picker,selected,filter,update,read,reveal(){picker.open=true;title.focus();}};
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
  const rubricBox=node('details',undefined,'evidence');   // reference only; nothing here is saved
  rubricBox.append(ui('summary','판정 루브릭 참고'));
  for(const rubric of state.rubrics??[]){
    const line=node('div',undefined,'personal-evidence-run'),name=node('span');
    name.append(userText('strong',rubric.name),' ',badge(outcomes[rubric.outcome],rubric.outcome));
    line.append(name,userText('small',rubric.criterion));rubricBox.append(line);
  }
  const evidence=teamEvidencePicker(result.runs,draft);
  const followup=node('fieldset'),checkLabel=ui('label','다음 확인'),check=node('input'),
    ownerLabel=ui('label','다음 확인 담당'),owner=node('select'),dateLabel=ui('label','재확인일'),due=node('input');
  followup.className='team-followup';followup.append(ui('legend','팀 보류 후속 확인'));
  owner.append(option(m('담당 선택'),''),...state.followup_reviewers.map(person=>option(person.name,person.reviewer_id)));
  check.required=owner.required=due.required=true;due.type='date';
  check.value=draft.followup_check??'';multilingual(check,1000);
  owner.value=draft.followup_reviewer_id??'';due.value=draft.followup_date??'';
  checkLabel.append(check);ownerLabel.append(owner);dateLabel.append(due);followup.append(checkLabel,ownerLabel,dateLabel);
  const confirmed=node('input'),accept=node('label',undefined,'team-accept');
  confirmed.type='checkbox';confirmed.required=true;
  accept.append(confirmed,ui('span','논의한 결론과 근거를 확인했습니다.'));
  confirmFields.append(followup);
  if(state.rubrics?.length)confirmFields.append(rubricBox);
  confirmFields.append(evidence.picker,evidence.selected);
  const submit=ui('button',m('{reviewer} · 팀 기록 저장',{reviewer:writer.name}),'primary');
  const footer=node('div',undefined,'team-submit');
  submit.type='submit';footer.append(accept,submit);form.append(mode,reasonLabel,confirmFields,footer);
  function update(){
    confirmFields.hidden=confirmFields.disabled=action.value!=='confirm';
    accept.hidden=confirmed.disabled=confirmFields.hidden;
    followup.hidden=followup.disabled=outcome.value!=='inconclusive';
    evidence.update(outcome.value);
  }
  function remember(){
    const value={action:action.value,reason:reason.value,outcome:outcome.value,
      ...evidence.read(),
      followup_check:check.value,followup_reviewer_id:owner.value,followup_date:due.value};
    teamDrafts.set(key,value);dirtyRuns.add(key);return value;
  }
  update();
  for(const event of ['input','change'])form.addEventListener(event,({target})=>{
    if(target===evidence.filter)return;
    if(target===action||target===outcome||target.name==='team-evidence')update();
    remember();
  });
  form.onsubmit=async event=>{
    event.preventDefault();
    if(!form.isConnected||submit.disabled||!session.checkWriter(writer))return;
    form.querySelectorAll('[data-codepoint-limit]').forEach(validateText);
    if(!form.reportValidity())return;
    const draft=remember(),value={action:draft.action,reason:draft.reason,round_id:row.round_id,
      publication_at:state.publication_at,latest_judgment_id:state.latest_judgment_id,
      latest_discussion_id:state.discussions[0]?.discussion_id??null};
    if(draft.action==='confirm'){
      if(draft.outcome!=='pass'&&!draft.evidence_ids.length){evidence.reveal();notice('핵심 근거를 하나 이상 선택해주세요.',true);return;}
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
      if(error.status===403)await session.check();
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
// Keep the current form and reviewer in this tab. The frame only receives read functions.
let comparisonDialog;
function openDesk(row,writer,scene){
  const valid=()=>view==='shared'&&sameSharedCase(row,sharedSelection)&&session.checkWriter(writer);
  if(!valid()||comparisonDialog)return;
  const dialog=document.createElement('dialog');
  const frame=document.createElement('iframe');
  dialog.className='comparison-dialog';
  frame.title=t('공동 평가 비교');
  frame.src=new URL('./meeting/index.html',import.meta.url);
  const close=()=>{dialog.close();dialog.remove();if(comparisonDialog===dialog)comparisonDialog=null;};
  frame.onload=()=>{
    if(!dialog.open||!valid()||!frame.contentWindow.startDesk){close();return;}
    const options=signal=>({headers:session.headers(writer),signal,cache:'no-store'});
    const check=()=>{if(!dialog.open||!valid())throw Error('inactive');};
    frame.contentWindow.startDesk({
      row,close,scene,
      async present(room,position,signal){
        check();
        const headers=new Headers(session.headers(writer));
        const method=position===undefined?'GET':position===null?'DELETE':'POST';
        if(position)headers.set('Content-Type','application/json');
        return request('/api/meeting-position/'+room,{method,headers,signal,cache:'no-store',
          body:position?JSON.stringify(position):undefined});
      },
      lang:document.documentElement.lang,dark:document.documentElement.dataset.theme==='dark',
      draft(item){
        const prev=teamDrafts.get('team:'+item.round_id+':'+item.variant_id);
        return {evidence:prev && {evidence_ids:prev.evidence_ids??[],evidence_points:prev.evidence_points??[]},text:prev?.reason??'',selection:prev?.action==='confirm'&&prev.outcome?prev.outcome:prev?.action==='continue'?'continue':''};
      },
      async transfer(item,draft){
        check();
        const key='team:'+item.round_id+':'+item.variant_id;
        teamDrafts.set(key,formDraft(teamDrafts.get(key),draft.text,draft.selection,draft.evidence));
        dirtyRuns.add(key);
        close();
        await showSharedReview(item,true);
        if(sameSharedCase(item,sharedSelection))$('#detail').querySelector('.team-decision-form textarea')?.focus();
      },
      async assist(item,adopted,signal){
        check();
        const headers=new Headers(session.headers(writer));
        headers.set('Content-Type','application/json');
        return request(sharedPath(item,'discussion-hint'),{method:'POST',headers,signal,cache:'no-store',
          body:JSON.stringify({adopted,lang:document.documentElement.lang==='en'?'en':'ko'})});
      },
      async queue(offset,signal){
        check();
        return request('/api/shared-review-queue?limit=24&offset='+offset,options(signal));
      },
      async read(item,signal){
        check();
        const [shared,state]=await Promise.all([
          request(sharedPath(item),options(signal)),
          request(teamDecisionPath(item),options(signal))
        ]);
        check();
        return {shared,decision:state.decision,discussions:state.discussions,canRecord:state.available&&state.can_record};
      }
    });
  };
  dialog.addEventListener('close',close,{once:true});
  dialog.append(frame);
  document.body.append(dialog);
  comparisonDialog=dialog;
  dialog.showModal();
}
let sharedPaneCleanup;
function clearSharedEvidence(){
  sharedPaneCleanup?.();sharedPaneCleanup=null;
  comparisonDialog?.close();
  sharedEvidence?.dispose();
  sharedEvidence=null;
}
function sharedRunLabel(run){
  return join(m(testLabel(run.test_type)),' · ',conditionText(run),' · ',m('시드 {seed}',{seed:run.seed}));
}
function sharedSceneTime(artifact,seconds){
  if(seconds===null)return m('시점 미기록');
  return m(artifact.channel==='video'?'영상 {seconds}초':'시뮬레이션 {seconds}초',{seconds});
}
function sharedArtifactLabel(artifact,run=artifact){
  if(artifact.channel==='soft')return m('연체 시계열');
  if(artifact.channel==='video' && run?.replay_kind)return m(replayLabels[run.replay_kind]);
  if(artifact.channel==='video'){
    if(artifact.derived_pose_replay===true)return m('강체 자세 재생');
    if(artifact.filename==='clip_visual.mp4')return m('외형 보기');
    if(artifact.filename==='clip_collision.mp4')return m('충돌 형상');
  }else if(artifact.channel){
    return artifact.channel==='asset'?m('시계열'):join(m('시계열'),' · ',m(testLabel(artifact.channel)));
  }
  return artifact.filename;
}
function evidenceSections(panel,result){
  const list=panel.querySelector('.shared-scene-list');
  const [findings,files]=list.querySelectorAll('.shared-scene-details');
  const scenes=list.querySelector('.shared-scene-entries');
  const pages=[scenes,findings,files], tabs=node('div',undefined,'scene-tabs');
  tabs.setAttribute('role','group');attribute(tabs,'aria-label',m('함께 볼 장면'));
  const empty=list.querySelector(':scope > .hint');
  const counts=[scenes.children.length,result.opinions?.length,result.runs.reduce((sum,r)=>sum+r.artifacts.length,0)];
  const labels=['함께 볼 장면',result.opinions?.length?'평가 의견':'공개 결과','실행 파일'];
  function choose(i){
    pages.forEach((page,k)=>{
      page.hidden=i!==k;
      if(k>0)page.open=i===k;
      tabs.children[k].setAttribute('aria-pressed',String(i===k));
    });
    if(empty)empty.hidden=i!==0;
  }
  labels.forEach((label,i)=>{
    const tab=button(label,()=>choose(i));
    if(counts[i])tab.append(node('small',' '+counts[i]));
    tabs.append(tab);
  });
  list.querySelector('h3').replaceWith(tabs);
  // Keep long comments available without pushing the clips or transport away.
  if(findings.querySelector('.shared-opinions')){
    const checks=node('details',undefined,'reason-guide');
    checks.append(ui('summary','사유별 확인 항목'));
    const reasons=findings.querySelector('.shared-findings');
    if(reasons&&!reasons.classList.contains('shared-opinions')){
      reasons.previousElementSibling.replaceWith(checks);
      checks.append(reasons);
    }
  }
  choose(!counts[0] && counts[1] ? 1 : 0);
}

function renderSharedEvidence(root,row,result,writer){
  const panel=node('section',undefined,'shared-scene-workspace');
  const list=node('section',undefined,'panel shared-scene-list');
  const stage=node('section',undefined,'panel shared-scene-stage');
  const scenes=node('ul',undefined,'shared-scene-entries');
  stage.tabIndex=-1;
  attribute(stage,'aria-label',m('선택한 근거'));
  list.append(ui('h3','함께 볼 장면'),scenes);
  stage.append(ui('p','근거 목록에서 장면이나 파일을 선택해주세요.','hint'));
  panel.append(list,stage);
  root.append(panel);

  const requests=new SharedSceneRequest();
  const status=m('근거를 확인하고 있습니다.');
  const headers=session.headers(writer);
  const controls=[],opinionAddresses=[],shownOpinions=result.opinions??[];
  let poll=null,sceneDialog=null,stageCleanup=null;
  const inScope=()=>panel.isConnected&&view==='shared'&&sameSharedCase(row,sharedSelection)&&session.checkWriter(writer);

  function resetStage(){
    sceneDialog?.close();
    sceneDialog=null;
    stageCleanup?.();
    stageCleanup=null;
    for(const video of stage.querySelectorAll('video')){
      video.pause();
      video.removeAttribute('src');
      video.load();
    }
    stage.replaceChildren();
    pruneCharts();
  }
  function dispose(){
    requests.cancel();
    poll?.abort();
    resetStage();
    panel.remove();
  }
  function invalidate(){
    if(!inScope())return;
    clearSharedEvidence();
    showSharedReview(row);
  }
  function sameOpinion(shown,fresh){
    return shown.reviewer_id&&fresh?.reviewer_id===shown.reviewer_id
      &&fresh.reviewer_name===shown.reviewer_name&&fresh.outcome===shown.outcome
      &&(fresh.memo??'')===(shown.memo??'')
      &&JSON.stringify(fresh.reason_evidence??[])===JSON.stringify(shown.reason_evidence??[])
      &&JSON.stringify(fresh.reasons??[])===JSON.stringify(shown.reasons??[]);
  }
  function hasOpinionEvidence(comparison,address){
    const shown=shownOpinions.find(item=>item.reviewer_id===address.reviewerId);
    const opinion=comparison?.opinions?.find(item=>item.reviewer_id===address.reviewerId);
    if(!shown||!sameOpinion(shown,opinion)||!Array.isArray(opinion.evidence_points))return false;
    const run=comparison.runs?.find(run=>run.run_id===address.runId);
    const artifact=run?.artifacts.find(file=>file.artifact_id===address.artifactId);
    return artifact?.references.some(reference=>reference.seconds===address.seconds)
      &&opinion.evidence_points.some(point=>
        point?.run_id===address.runId&&point.artifact_id===address.artifactId&&point.seconds===address.seconds);
  }
  function hasShownOpinions(comparison){
    const fresh=comparison?.opinions;
    return fresh?.length===shownOpinions.length
      &&shownOpinions.every(shown=>sameOpinion(shown,fresh.find(item=>item.reviewer_id===shown.reviewer_id)));
  }
  async function revalidate(){
    if(!inScope()||poll)return;
    const check=new AbortController();
    poll=check;
    try{
      // A reopened round can keep its anonymous distribution while hiding named opinions.
      const checkOpinions=shownOpinions.length>0;
      const publication=await request(sharedPath(row,checkOpinions?'shared-review':'review-publication'),
        {headers,signal:check.signal});
      if(!inScope()||check.signal.aborted)return;
      const stillPublic=checkOpinions
        ?publication?.outcomes&&publication.round_id===result.round_id&&publication.asset_hash===result.asset_hash
          &&hasShownOpinions(publication)
          &&opinionAddresses.every(address=>hasOpinionEvidence(publication,address))
        :publication.state==='published';
      if(!stillPublic)invalidate();
    }catch{
      if(inScope()&&!check.signal.aborted)invalidate();
    }finally{
      if(poll===check)poll=null;
    }
  }
  sharedEvidence={dispose,revalidate};

  function control(target,address,label){
    const open=button('',()=>selectScene(address,open),'shared-scene-choice');
    open.append(label);
    open.setAttribute('aria-pressed','false');
    target.append(open);
    controls.push(open);
  }
  for(const {run,artifact,artifacts,reference,reviews,reasons,address} of sharedSceneEntries(result)){
    const item=node('li'),label=node('span',undefined,'shared-scene-choice-text');
    const additional=reasons.filter(reason=>reason!==conditionReason(run));
    const fileLabel=node('span',join(...artifacts.flatMap((file,i)=>i?[' · ',sharedArtifactLabel(file,run)]:[sharedArtifactLabel(file,run)])));
    fileLabel.title=artifacts.map(file=>file.filename).join(', ');
    const heading=node('span',undefined,'shared-scene-choice-head');
    heading.append(ui('strong',sharedRunLabel(run)),ui('span',m('{count}명',{count:reviews}),'shared-scene-count'));
    label.append(heading);
    const authors=shownOpinions.filter(o=>o.evidence_points?.some(p=>p.run_id===run.run_id
      &&artifacts.some(a=>a.artifact_id===p.artifact_id)&&p.seconds===reference.seconds));
    for(const o of authors){
      const byline=node('small',undefined,'citation-author');
      byline.append(userText('b',o.reviewer_name),ui('span',outcomes[o.outcome]));
      if(o.memo){
        const excerpt=userText('span',o.memo);
        excerpt.title=o.memo;
        byline.append(excerpt);
      }
      label.append(byline);
    }
    if(additional.length)label.append(ui('small',reasonText(additional)));
    label.append(fileLabel,ui('span',sharedSceneTime(artifact,reference.seconds),'shared-scene-time'));
    control(item,address,label);
    scenes.append(item);
  }
  if(!scenes.childElementCount)list.append(ui('p','인용된 근거 장면이 없습니다. 전체 근거 파일을 열 수 있습니다.','hint'));

  const findings=node('details',undefined,'panel shared-scene-details');
  findings.append(ui('summary','공개 결과'),ui('p',m('공개 요약 · 통과 {pass} · 불통과 {fail} · 보류 {inconclusive}',result.outcomes)));
  const reasons=node('ul',undefined,'shared-findings');
  for(const {reason,count} of result.reasons){
    const item=node('li');
    item.append(ui('strong',m('{reason} · {count}건',{reason:()=>reasonLabel(reason),count})),ui('p',reasonCheck(reason)));
    reasons.append(item);
  }
  if(result.reasons.length)findings.append(ui('h4','사유별 확인 항목'),reasons);
  if(result.without_structured_reason)findings.append(ui('p','선택형 사유가 없는 의견이 있습니다. 실행의 조건, 영상 또는 측정값을 확인하세요.','hint'));
  if(result.outcomes.inconclusive)findings.append(ui('p','보류된 건은 자료가 부족했는지, 기준이 모호했는지, 재실험이 필요한지 확인하세요.','hint'));
  if(shownOpinions.length){
    const opinions=node('ul',undefined,'shared-findings shared-opinions'), memoByOpinion=new Map();
    for(const opinion of shownOpinions){
      const item=node('li'),head=node('span',undefined,'run-top');
      head.append(userText('strong',opinion.reviewer_name),badge(outcomes[opinion.outcome],opinion.outcome));
      item.append(head);
      if(opinion.reasons?.length)item.append(node('p',reasonText(opinion.reasons),'history-reasons'));
      if(opinion.memo){const memo=userText('p',opinion.memo);memoByOpinion.set(opinion,memo);item.append(memo);}
      const evidence=node('div',undefined,'shared-scene-entries');
      if(opinion.reviewer_id&&Array.isArray(opinion.evidence_points)){
        for(const point of opinion.evidence_points){
          const run=result.runs.find(run=>run.run_id===point?.run_id);
          const artifact=run?.artifacts.find(file=>file.artifact_id===point.artifact_id);
          if(!artifact)continue;
          const {seconds}=point;
          if(seconds!==null&&(!artifact.channel||!Number.isFinite(seconds)||seconds<0))continue;
          if(!artifact.references.some(reference=>reference.seconds===seconds))continue;
          const address={...sharedSceneAddress(run,artifact,point),
            reviewerId:opinion.reviewer_id};
          const label=node('span',undefined,'shared-scene-choice-text');
          const fileLabel=ui('span',sharedArtifactLabel(artifact,run));
          fileLabel.title=artifact.filename;
          label.append(ui('strong',sharedRunLabel(run)),fileLabel);
          if(artifact.channel)label.append(ui('span',sharedSceneTime(artifact,seconds),'shared-scene-time'));
          const tags=linkedReasons(opinion,point);
          if(tags.length)label.append(node('small',reasonText(tags)));
          control(evidence,address,label);
          opinionAddresses.push(address);
        }
      }
      if(evidence.childElementCount)item.append(evidence);
      opinions.append(item);
    }
    findings.append(ui('h4','평가 의견'),ui('p','회차를 마감한 뒤에는 고정된 의견을 평가자 이름과 함께 공유합니다.','hint'));
    const selector=node('div');
    findings.append(selector);
    const groupState={};
    function regroup(source){
      selector.replaceChildren();
      mountOpinionGroups(selector,{opinions:source,runs:result.runs,reasonName,state:groupState,
        render(items,terms){
          [...opinions.children].forEach((item,i)=>{
            const opinion=shownOpinions[i];
            item.hidden=!items.includes(opinion);
            const memo=memoByOpinion.get(opinion);
            if(memo)highlightMemo(memo,opinion.memo,terms);
          });
          opinions.scrollTop=0;
        }});
    }
    regroup(shownOpinions);
    const counts=observationCounts(shownOpinions);
    if(counts.length){
      const filter=node('select');
      filter.append(option(m('모든 사유'),''));
      for(const [reason,count] of counts)filter.append(option(()=>reasonLabel(reason)+' ('+count+')',reason));
      filter.onchange=()=>regroup(shownOpinions.filter(o=>!filter.value||o.reasons?.includes(filter.value)));
      const caption=node('label',m('사유 · 평가자 수'));
      caption.append(filter);findings.append(caption);
    }
    findings.append(opinions);
  }

  const files=node('details',undefined,'panel shared-scene-details');
  files.append(ui('summary','회차에 고정된 실행과 근거'));
  for(const run of result.runs){
    const group=node('section',undefined,'shared-run'),items=node('ul',undefined,'shared-scene-entries');
    group.append(ui('h4',sharedRunLabel(run)),userText('small',run.run_id),items);
    for(const artifact of run.artifacts){
      const item=node('li'),label=node('span',undefined,'shared-scene-choice-text');
      label.append(userText('span',artifact.filename));
      if(artifact.cited)label.append(ui('span',m('{count}명 인용',{count:artifact.cited}),'shared-scene-count'));
      control(item,sharedSceneAddress(run,artifact),label);
      items.append(item);
    }
    files.append(group);
  }
  list.append(findings,files);

  async function selectScene(address,opener){
    if(!inScope())return;
    const signal=requests.begin();
    const current=()=>requests.owns(signal)&&inScope();
    resetStage();
    controls.forEach(button=>button.setAttribute('aria-pressed',String(button===opener)));
    stage.setAttribute('aria-busy','true');
    const waiting=ui('p',status,'hint');waiting.setAttribute('role','status');
    stage.append(waiting);
    stage.focus({preventScroll:true});
    stage.scrollIntoView?.({block:'nearest'});
    try{
      const artifact=result.runs.find(run=>run.run_id===address.runId)?.artifacts
        .find(file=>file.artifact_id===address.artifactId);
      const options={signal};
      const seriesChannel=artifact?.channel&&artifact.channel!=='video'?artifact.channel:null;
      const [detail,series]=await Promise.all([
        request('/api/runs/'+address.runId,options),
        seriesChannel?request('/api/runs/'+address.runId+'/series?'+new URLSearchParams({channel:seriesChannel}),options)
          .catch(()=>null):null,
      ]);
      if(!current())return;
      async function resolveCurrentScene(){
        const fresh=await request(sharedPath(row),{headers,signal});
        if(!current()||(shownOpinions.length&&!hasShownOpinions(fresh))
            ||(address.reviewerId&&!hasOpinionEvidence(fresh,address)))return null;
        const scene=resolveSharedScene(result,fresh,address,detail,row.variant_id);
        // A named citation opens the exact file selected by that reviewer.
        if(scene&&address.reviewerId)scene.peer=undefined;
        return scene;
      }
      const resolved=await resolveCurrentScene();
      if(!current())return;
      if(!resolved){invalidate();return;}

      // Share only the check still in flight when a companion's metadata arrives.
      let videoCheck=null;
      function authorizeVideo(){
        if(!videoCheck)videoCheck=checkVideo().finally(()=>{videoCheck=null;});
        return videoCheck;
      }
      async function checkVideo(){
        try{
          const latest=await resolveCurrentScene();
          if(!current())return false;
          if(latest&&latest.peer?.artifact_id===resolved.peer?.artifact_id)return true;
        }catch{
          if(!current())return false;
        }
        invalidate();
        return false;
      }
      function openSceneBoard(series,auxiliary){
        if(!current())return;
        const dialog=openChartBoard(series,auxiliary);
        sceneDialog=dialog;
        dialog.addEventListener('close',()=>{if(sceneDialog===dialog)sceneDialog=null;},{once:true});
      }
      resetStage();
      stageCleanup=renderSharedScene(stage,resolved,detail,series,current,authorizeVideo,openSceneBoard);
    }catch(error){
      if(!current())return;
      if([403,404,409].includes(error.status)){invalidate();return;}
      const message=ui('p','근거를 불러오지 못했습니다.','warning');
      message.setAttribute('role','status');
      stage.replaceChildren(message);
    }finally{
      if(current())stage.setAttribute('aria-busy','false');
    }
  }
}
function renderSharedScene(stage,{run,artifact,peer,seconds},detail,series,current,authorizeVideo,openSceneBoard){
  const head=node('header',undefined,'shared-scene-heading');
  const title=ui('h3',sharedRunLabel(run)),fileLabel=ui('p',sharedArtifactLabel(artifact,detail));
  title.title=run.run_id;
  fileLabel.title=artifact.filename;
  head.append(title,fileLabel);
  if(artifact.channel)head.append(ui('p',sharedSceneTime(artifact,seconds),'shared-scene-time'));
  stage.append(head);
  let cleanup=null;
  if(artifact.channel==='video'){
    if(detail.derived_pose_replay===true && !detail.replay_kind)head.append(ui('p','검사 중 기록한 위치와 회전으로 나중에 만든 영상입니다.','shared-scene-time'));
    const videos=node('div',undefined,'shared-scene-videos');
    const events={shown,failed};
    // The frozen citation has no frame rate; the run detail reads it from the same stored file.
    const rate=file=>{
      const stored=detail.artifacts?.find(item=>item.artifact_id===file.artifact_id);
      return {...file,replay_kind:detail.replay_kind,fps:stored?.fps,derived_pose_replay:stored?.derived_pose_replay};
    };
    const clips=[sharedSceneVideo(rate(artifact),seconds,false,current,authorizeVideo,events)];
    if(peer)clips.push(sharedSceneVideo(rate(peer),seconds,true,current,authorizeVideo,events));
    const players=clips.map(clip=>clip.video);
    // The same player row as the run view: one clip gets its own bar, two clips of one run play together.
    const controls=players.length===2?videoTransport(players):playerBar(players[0]);
    const onKey=players.length===2?controls.steps.onKey:controls.onKey;
    if(players.length===1)players[0].addEventListener('click',controls.toggle);
    controls.classList.add('shared-scene-player');
    controls.hidden=true;
    if(Number.isFinite(seconds)){
      const back=button('기록 시점으로',()=>players.forEach(video=>{
        video.pause();
        if(seekSharedScene(video,seconds)!=='positioned')video.currentTime=0;
      }),'text-button');
      attribute(back,'title',m('영상 {seconds}초',{seconds}));
      controls.append(back);
    }
    let broken=false;
    function shown(){
      if(!broken&&players.every(video=>!video.hidden))controls.hidden=false;
      // After a decoder failure the other clip keeps the browser's own controls.
      if(broken)players.filter(video=>!video.hidden).forEach(video=>{video.controls=true;});
    }
    function failed(){
      broken=true;
      controls.hidden=true;
      shown();
    }
    videos.append(...clips);
    stage.append(videos,controls);
    head.append(videoView(players));
    stage.addEventListener('keydown',onKey);
    cleanup=()=>{stage.removeEventListener('keydown',onKey);controls.dispose?.();};
    if(peer)stage.append(ui('p','두 영상은 같은 실행의 근거라 아래 조작 줄로 함께 움직입니다.','hint'));
  }else{
    const link=ui('a','근거 열기');
    link.href='/api/artifacts/'+artifact.artifact_id;link.target='_blank';link.rel='noopener';
    stage.append(link);
    if(artifact.channel){
      const empty={points:[]};
      if(series?.points.length)stage.append(artifact.channel==='asset'
        ?chartPanel(series,null,{...artifact,seconds},openSceneBoard):chartPanel(empty,series,{...artifact,seconds},openSceneBoard));
      else stage.append(ui('p','시계열이 기록되지 않았습니다.','hint'));
    }
  }
  const measurements=node('details',undefined,'shared-scene-details');
  measurements.append(ui('summary','측정 항목'),metricStrip(detail));
  stage.append(measurements);
  return cleanup;
}
function sharedSceneVideo(artifact,seconds,companion,current,authorizeVideo,{shown,failed:failedClip}){
  const frame=node('figure',undefined,'shared-scene-video');
  const title=sharedArtifactLabel(artifact);
  const name=node('figcaption',companion?join(title,' · ',m('같은 실행의 참고 영상')):title);
  const video=node('video'),message=node('p',undefined,'hint');
  if(artifact.fps)setVideoFps(video,artifact.fps);
  // Our player row sits below the clips, as in the run view.
  video.controls=false;
  video.preload='metadata';
  video.playsInline=true;
  attribute(video,'aria-label',title);
  message.setAttribute('role','status');
  message.hidden=true;
  const link=ui('a','영상 열기 ↗');
  link.href='/api/artifacts/'+artifact.artifact_id;link.target='_blank';link.rel='noopener';
  let failed=false;
  video.hidden=true;
  video.addEventListener('loadedmetadata',async()=>{
    if(!current()||failed||!await authorizeVideo()||!current()||failed)return;
    video.pause();
    if(seekSharedScene(video,seconds)==='unavailable'){
      setText(message,m('기록 시점이 이 영상 범위를 벗어납니다. 영상은 시작 위치에서 열립니다.'));
      message.hidden=false;
    }
    video.hidden=false;
    frame.append(link);
    shown();
  },{once:true});
  video.addEventListener('error',async()=>{
    if(!current())return;
    failed=true;
    video.hidden=true;
    failedClip();
    if(!await authorizeVideo()||!current())return;
    setText(message,m('영상을 불러오지 못했습니다. “영상 열기”에서 원본을 확인해주세요.'));
    message.hidden=false;
    frame.append(link);
  },{once:true});
  video.src=link.href;
  frame.append(name,video,message);
  frame.video=video;
  return frame;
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
  const covers=listCovers();
  for(const row of rows){
    const current=row.variant_id===activeVariant;
    const item=button('',()=>openAsset(row),'run asset-row'+(current?' active':''));
    item.setAttribute('aria-current',String(current));
    attribute(item,'title',m('{asset}\n에셋 해시 {version}',{asset:row.asset,version:row.asset_hash}));
    const name=node('div',undefined,'run-top');
    name.append(userText('strong',displayName(row.asset)),badge(row.submitted?'제출 완료':'미제출'));
    item.append(name);addThumbnail(item,covers.get(row.variant_id));
    list.append(item);
  }
  if(!rows.length)list.append(ui('p','선택한 상태에 해당하는 내 평가가 없습니다.','list-empty'));
  scrollToCurrent();
}
function syncMySelection(){
  const round=selectedReviewRound();
  if(!round||round.files.some(file=>file.variant_id===activeVariant))return;
  loading++;detailAbort?.abort();activeAsset=active=activeVariant=null;
  history.replaceState(null,'','#detail');
  $('#detail').setAttribute('aria-busy','false');
  if(filterMyReviews(round,myFilter).length)
    showEmpty('에셋을 선택해주세요.','목록에서 에셋을 선택하면 검사 결과와 영상을 불러옵니다.');
  else showEmpty('선택한 상태에 해당하는 내 평가가 없습니다.','제출 상태 필터를 바꿔주세요.');
}
function openAsset(row){detailSection='metrics';return showAsset(row.variant_id);}
// Filter whole variants after grouping. Do not drop sibling runs from the inspection workspace.
function matchingAssets(runs,query,namespace){
  const terms=searchText(query).trim().split(/\s+/u).filter(Boolean);
  if(!terms.length)return null;
  const matches=new Set();
  for(const run of runs){
    if((namespace&&run.source_namespace!==namespace)||matches.has(run.variant_id))continue;
    const labels=searchText([run.test_type,run.condition,run.source_run_id,run.run_id,run.variant_id,
      testLabel(run.test_type),t(testLabel(run.test_type),{},'en'),conditionCaption(run,'ko'),conditionCaption(run,'en'),
      ...(run.seeds??[run.seed]).flatMap(seed=>['seed '+seed,t('시드 {seed}',{seed},'ko')])].join(' '));
    if(terms.every(term=>matchesAsset(run.asset,term,displayName(run.asset))||labels.includes(term)))matches.add(run.variant_id);
  }
  return matches;
}
function filterList(){
  clearTimeout(searchTimer);searchController?.abort();idHits=[];
  renderList();
  const q=$('#search').value.trim();
  if(!q)return;
  const controller=searchController=new AbortController(),signal=controller.signal;
  searchTimer=setTimeout(async()=>{
    try{
      const [conditions,hits]=await Promise.all([
        conditionRows??request('/api/asset-index/search',{signal}),
        /^[a-z0-9_./:-]{2,256}$/i.test(q)?request('/api/asset-index/search?identifier='+encodeURIComponent(q),{signal}):[]
      ]);
      if(signal.aborted||q!==$('#search').value.trim())return;
      conditionRows=conditions;idHits=hits;renderList();
    }catch(e){if(!signal.aborted)notice(e.message,true);}
  },140);
}
function renderAssets(){
  if(!indexReady)return;
  const namespace=$('#namespace').value,query=$('#search').value.trim();
  const covers=listCovers(namespace);
  const matches=query?new Set():null;
  if(matches){
    for(const hit of idHits)if(!namespace||namespace===hit.source_namespace)matches.add(hit.variant_id);
    const records=(conditionRows??[]).filter(g=>!namespace||namespace===g.source_namespace).flatMap(g=>{
      const a=assetJudgments.get(g.variant_id);
      if(!a)return [];
      return [{...g,asset:a.asset,asset_version:a.asset_version}];
    });
    for(const id of matchingAssets(records,query,namespace)??[])matches.add(id);
  }
  const rows=summarize(runGroups,assetJudgments,namespace,assetQueue)
    .filter(r=>!matches||matches.has(r.variant_id)||matchesAsset(r.asset,searchText(query),displayName(r.asset))||r.variant_id.includes(query.toLowerCase()));
  const total=summarize(runGroups,assetJudgments,namespace,'all').length;
  $('#run-count').textContent=`${rows.length} / ${total}`;$('#run-list').replaceChildren();
  for(const r of rows){
    const current=r.variant_id===activeVariant,b=button('',()=>openAsset(r),'run asset-row'+(current?' active':''));b.setAttribute('aria-current',String(current));
    const top=node('div',undefined,'run-top');top.append(node('strong',displayName(r.asset)),
      r.judgments_hidden?badge('판정 가림'):r.judgment?badge(outcomes[r.judgment.outcome],r.judgment.outcome):badge('미판정'));
    const details=m('실행 {runs} · 미정지 {unsettled} · 발산 {diverged} · 대상 아님 {skipped} · 오류 {errors}',r);
    const reviewer=r.judgment?m('{reviewer} · {date}',{reviewer:r.judgment.reviewer,date:date(r.judgment.reviewed_at)}):'';
    attribute(b,'title',join(m('{asset}\n에셋 해시 {version}',{asset:r.asset,version:r.asset_version||m('해시 미기록')}),'\n',details,'\n',reviewer));
    if(r.superseded)top.append(ui('small','json 변형본이 있어 판정에서 뺌'));
    b.append(top);addThumbnail(b,covers.get(r.variant_id));$('#run-list').append(b);
  }
  if(!rows.length)$('#run-list').append(ui('p','조건에 맞는 에셋이 없습니다. 필터를 초기화해보세요.','list-empty'));
  if(matches&&activeVariant&&!rows.some(r=>r.variant_id===activeVariant))
    $('#run-list').prepend(ui('p','열어 둔 에셋은 검색 결과에 포함되지 않습니다.','hint search-scope'));
  scrollToCurrent();
}
function scrollToCurrent(){
  const selected=$('#run-list [aria-current="true"]');
  if(selected){const list=$('#run-list'),item=selected.getBoundingClientRect(),bounds=list.getBoundingClientRect();if(item.bottom>bounds.bottom)list.scrollTop+=item.bottom-bounds.bottom;else if(item.top<bounds.top)list.scrollTop-=bounds.top-item.top;}
}
function renderList(){
  if(view==='mine')return renderMyReviews();
  if(view==='shared')return renderSharedQueue();
  return renderAssets();
}
function setAssetQueue(value){assetQueue=value;document.querySelectorAll('[data-asset-queue]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.assetQueue===value)));renderList();}
function clearFilters(){$('#search').value='';$('#namespace').value='';setAssetQueue('target');renderStats();}
function metricStrip(d){
  const strip=node('dl',undefined,'key-metrics');
  measuredMetrics(d).forEach(metric=>{
    const cell=node('div',undefined,'key-metric');
    const shown=metric.key==='success' && metric.value!==null
      ?m(metric.value===1?'성공':'실패'):extraKind(d)?format(metric.value,6):m(inspectionValue(metric));
    const value=node('dd',shown);
    value.append(node('span',metric.unit));cell.append(ui('dt',metric.label),value);
    attribute(cell,'title',metric.value===null?()=>t(metric.reason):metric.key+' · '+metric.value+' '+metric.unit);strip.append(cell);
  });
  return strip;
}
function mediaPanel(d,scene,{playerControls=true,picker}={}){
  const panel=node('section',undefined,'panel media-panel'),head=node('div',undefined,'panel-heading');
  const duration=ui('small','저장된 실행');
  const replay=replayLabels[d.replay_kind] ||
    (d.derived_pose_replay===true||d.artifacts.some(a=>a.derived_pose_replay===true)?'강체 자세 재생':null);
  head.append(ui('h3',replay||'시뮬레이션 영상'),duration);panel.append(head);
  if(replay && !d.replay_kind)panel.append(ui('p','검사 중 기록한 위치와 회전으로 나중에 만든 영상입니다.','replay-note'));
  const videos=d.artifacts.filter(a=>a.artifact_type==='video').sort((a,b)=>Number(b.filename==='clip_visual.mp4')-Number(a.filename==='clip_visual.mp4'));
  if(!videos.length){missingVideo(panel,d);return panel;}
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
  let shown=null;
  function select(v,b,initial=video.currentTime){
    const at=Number.isFinite(initial)?initial:0;
    // Loading another source can discard the queued pause event.
    video.pause();bar.update();mediaError.hidden=true;
    video.defaultPlaybackRate=video.playbackRate;
    setVideoFps(video,v.fps);
    video.src='/api/artifacts/'+v.artifact_id;
    video.onloadedmetadata=()=>{setText(duration,Number.isFinite(video.duration)?m('영상 {seconds}초',{seconds:format(video.duration,3)}):m('저장된 실행'));if(at>0)seekClip(video,at);bar.update();};
    tabs.querySelectorAll('button').forEach(x=>x.setAttribute('aria-pressed',String(x===b)));
    filename.textContent=v.filename;link.href=video.src;shown=v;
  }
  const chosen=videos.find(v=>v.artifact_id===scene?.artifact_id)??videos[0];
  if(scene?.channel==='video'&&scene.artifact_id!==chosen.artifact_id){
    panel.append(ui('p','근거 영상을 찾을 수 없습니다.','warning'));
    return panel;
  }
  videos.forEach(v=>{const b=button(labels[v.filename]||v.filename,()=>select(v,b));b.setAttribute('aria-pressed','false');tabs.append(b);if(v===chosen)select(v,b,citedClipTime(scene,v.artifact_id));});
  if(!replay||videos.length>1){
    if(playerControls)head.prepend(tabs);
    else panel.append(tabs);
  }
  if(playerControls){
    const size=node('input',undefined,'video-size');
    size.type='range';size.min='140';size.max='720';size.step='1';
    requestAnimationFrame(()=>{if(video.isConnected)size.value=String(video.offsetHeight);});
    attribute(size,'aria-label',m('영상 높이'));attribute(size,'title',m('영상 높이'));
    size.oninput=()=>panel.style.setProperty('--video-height',size.value+'px');
    head.append(ui('label','영상 높이'));head.lastChild.append(size);
  }
  panel.append(video,bar,caption,mediaError);
  head.append(videoView([video]));
  if(picker)scenePicker(panel,caption,d,video,()=>shown,picker);
  return panel;
}
// Links the paused frame to a rubric. The run, file and time come from the player.
function scenePicker(panel,caption,d,video,artifact,{rubrics,add}){
  const choices=node('div',undefined,'scene-choices');choices.hidden=true;
  const chips=list=>{const row=node('div',undefined,'reason-chips');for(const {rubric_id,name,criterion} of list){
    const chip=button(m(name),()=>{if(add(rubric_id,scene))close();});
    if(criterion)attribute(chip,'title',m(criterion));row.append(chip);}return row;};
  let scene=null;
  const close=()=>{choices.hidden=true;use.focus();};
  const use=button('이 장면을 근거로',()=>{
    if(!artifact()||video.readyState<1||video.error||video.seeking)return;
    video.pause();scene={run_id:d.run_id,artifact_id:artifact().artifact_id,seconds:Math.round(video.currentTime*1000)/1000};
    if(!rubrics){add(null,{...scene,filename:artifact().filename});return;}
    const {near,far}=sceneReasons(rubrics,d.test_type),more=node('details');
    more.append(ui('summary','다른 루브릭 보기'),chips([...far,{rubric_id:otherReason,name:'기타 (메모에 적기)'}]));
    choices.replaceChildren(ui('h4',m('{seconds}초 장면은 어떤 사유인가요?',{seconds:scene.seconds})),chips(near),more,button('닫기',close,'text-button'));
    choices.hidden=false;choices.querySelector('button')?.focus();
  },'primary');
  // The choices float over the player so the frame keeps its size.
  choices.addEventListener('keydown',event=>{if(event.key==='Escape'){event.stopPropagation();close();}});
  for(const event of ['play','emptied','seeking'])video.addEventListener(event,()=>{choices.hidden=true;});
  caption.append(use);panel.append(choices);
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
    const fps=videoFps(video),total=frameCount(video.duration,fps);
    if(video.ended||(total&&frameAt(video.currentTime,video.duration,fps)>=total-1))video.currentTime=0;
    video.play().catch(()=>notice('영상을 재생하지 못했습니다. 원본 영상을 확인해주세요.',true));
  }
  function step(delta){video.pause();const fps=videoFps(video),at=frameTime(frameAt(video.currentTime,video.duration,fps)+delta,video.duration,fps);if(at!==null)video.currentTime=at;}
  function update(){
    const fps=videoFps(video),total=frameCount(video.duration,fps),frame=frameAt(video.currentTime,video.duration,fps);
    [play,prev,next,slider,slow].forEach(x=>{x.disabled=!total;});
    setText(play,video.paused?'▷':'Ⅱ');attribute(play,'aria-label',m(video.paused?'영상 재생':'영상 일시정지'));attribute(play,'title',m(video.paused?'영상 재생':'영상 일시정지'));
    slow.textContent=video.playbackRate===1?'1×':'0.25×';slow.setAttribute('aria-pressed',String(video.playbackRate!==1));
    if(!total){setText(readout,'');slider.max=0;slider.value=0;return;}
    prev.disabled=frame<=0;next.disabled=frame>=total-1;slider.max=total-1;slider.value=frame;
    setText(readout,m('프레임 {frame} / {total} · {seconds} s',{frame:frame+1,total,seconds:(frame/fps).toFixed(3)}));
  }
  function tick(){update();raf=video.paused?0:requestAnimationFrame(tick);}
  slider.addEventListener('input',()=>{video.pause();const at=frameTime(Number(slider.value),video.duration,videoFps(video));if(at!==null)video.currentTime=at;});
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
    const {time,duration,fps}=position(),total=frameCount(duration,fps),frame=frameAt(time,duration,fps);
    prev.disabled=next.disabled=!total;
    if(!total){setText(readout,'');return;}
    prev.disabled=frame<=0;next.disabled=frame>=total-1;
    setText(readout,m('프레임 {frame} / {total} · {seconds} s',{frame:frame+1,total,seconds:(frame/fps).toFixed(3)}));
  };
  bar.onKey=e=>{
    if(e.altKey||e.ctrlKey||e.metaKey||e.target.closest('input,textarea,select'))return;
    if(e.key===','||e.key==='.'){e.preventDefault();step(e.key===','?-1:1);}
  };
  bar.update();return bar;
}
function svgNode(tag,attrs={},text){const e=document.createElementNS('http://www.w3.org/2000/svg',tag);Object.entries(attrs).forEach(([k,v])=>attribute(e,k,v));if(text!==undefined)setText(e,text);return e;}
function chart(points,key,label,{domain=chartDomain([points],key),onInspect,color='var(--accent)'}={}){
  const unit=softFields[key]?.unit ?? (key==='tilt_deg'?'°':'mm');
  const segments=seriesSegments(points,key),valid=segments.flat(),timeline=points.filter(p=>Number.isFinite(p.t)),wrap=node('div',undefined,'chart');
  const head=node('div',undefined,'chart-head');head.append(ui('h3',label));wrap.append(head);
  if(!valid.length){wrap.append(ui('p','유효한 관측값이 없습니다.','hint'));wrap.inspectAt=()=>{};return wrap;}
  const high=valid.reduce((v,p)=>Math.max(v,p[key]),-Infinity);
  head.append(ui('span',m(unit==='°'?'최대 {value}°':'최대 {value} {unit}',{value:format(high),unit})));
  const svg=svgNode('svg',{role:'img','aria-label':m('{label} 시계열. 좌우 방향키로 관측값 탐색',{label:typeof label==='function'?label:m(label)}),tabindex:0});
  const readout=node('div',`— s · — ${unit}`,'chart-readout');let pointIndex=0,lastTime=null,geometry,marker,line,dot;
  attribute(wrap,'title',m('{valid} / {total}개 유효 관측',{valid:valid.length.toLocaleString(),total:points.length.toLocaleString()}));
  wrap.inspectAt=time=>{
    lastTime=time;if(!geometry)return;
    const p=observationAt(points,key,time),shown=p?.t??time,X=geometry.x(time);
    marker.setAttribute('visibility',time>=domain.start&&time<=domain.end?'visible':'hidden');
    line.setAttribute('x1',X);line.setAttribute('x2',X);
    dot.setAttribute('visibility',p?.value!==null&&p?.value!==undefined?'visible':'hidden');
    if(p?.value!==null&&p?.value!==undefined){dot.setAttribute('cx',geometry.x(p.t));dot.setAttribute('cy',geometry.y(p.value));}
    setText(readout,`${format(shown)} s · ${format(p?.value)} ${unit}`);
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
    svg.append(svgNode('text',{x:6,y:11},unit),svgNode('text',{x:W-3,y:H-8,'text-anchor':'end'},'s'));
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
  const {dialog,body}=openDialog('그래프 모아보기','chart-board-dialog'),choices=chartChoices(series,auxiliary),grid=node('div',undefined,'chart-board');
  grid.style.gridTemplateRows=`repeat(${choices.length},minmax(145px,1fr))`;
  const range=chartDomain(choices.map(c=>c.points),'t'),charts=[];
  choices.forEach(c=>{
    const own=chartDomain([c.points],c.key),card=chart(c.points,c.key,c.title,{domain:{...own,start:range.start,end:range.end},onInspect:time=>charts.forEach(other=>other.inspectAt(time))});
    card.classList.add('panel');charts.push(card);grid.append(card);
  });
  body.append(grid);
  return dialog;
}
function chartPanel(series,auxiliary,scene,showBoard=openChartBoard){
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
  bar.append(tabs);if(choices.length>1)bar.append(button('모아보기',()=>showBoard(series,auxiliary),'text-button chart-expand'));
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
  // A 30 fps clip next to a 60 fps one steps by the finer rate and holds each of its frames twice.
  const finest=()=>Math.max(...videos.map(videoFps));
  const steps=frameStepper(delta=>{
    const fps=finest(),at=frameTime(frameAt(Number(slider.value),longest(),fps)+delta,longest(),fps);if(at===null)return;
    videos.forEach(v=>{v.pause();const t=clipTime(at,v.duration);if(t!==null)v.currentTime=t;});slider.value=at;
  },()=>({time:Number(slider.value),duration:longest(),fps:finest()}));
  videos.forEach(v=>['loadedmetadata','seeked','timeupdate','emptied'].forEach(event=>v.addEventListener(event,steps.update)));
  controls.steps=steps;
  controls.append(play,steps,timeLabel,steps.readout,slow,reset);update();
  controls.dispose=()=>videos.forEach(v=>{events.forEach(event=>v.removeEventListener(event,update));['loadedmetadata','seeked','timeupdate','emptied'].forEach(event=>v.removeEventListener(event,steps.update));v.pause();});return controls;
}
async function loadReplay({d,series}){
  if(!d.derived_pose_replay)return undefined;
  const file=d.artifacts.find(a=>a.filename==='replay.json');
  if(!file)return null;
  try{
    const trace=await request('/api/artifacts/'+file.artifact_id,{cache:'no-store'});
    return replaySamples(d,series,trace);
  }catch{return null;}
}

function dropControls(bundles,timeline,replays,grid,inspect){
  const bar=node('div',undefined,'compare-transport drop-transport');
  const label=ui('label','같은 경과 시간'),slider=node('input'),output=node('output');
  slider.type='range';slider.min=0;slider.max=timeline.end;slider.step=timeline.step;slider.value=0;
  label.append(slider);bar.append(label,output);
  let target=null;
  const sides=bundles.map(({series},i)=>{
    const card=grid.children[i],video=card.querySelector('video');
    const detail=node('p',undefined,'drop-sample'),clip=node('span');
    card.append(detail,clip);
    let requested=null;
    const seek=()=>{
      if(target===null || !video)return;
      video.pause();
      const frame=comparisonFrame(target,video.duration,Number(video.dataset.fps),replays[i]);
      if(!frame){
        requested=null;
        setText(clip,m('이 시각의 영상 프레임을 확인할 수 없습니다.'));
        return;
      }
      requested=frame.seek;
      video.currentTime=requested;
      setText(clip,join(m('영상 {seconds}초',{seconds:frame.time.toFixed(3)}),
        frame.poseTime===undefined?'':join(' · ',m('재생 표본 {seconds}초',{seconds:frame.poseTime.toFixed(3)}))));
    };
    video?.addEventListener('loadedmetadata',seek);
    video?.addEventListener('seeking',()=>{
      if(requested!==null && Math.abs(video.currentTime-requested)>.001)setText(clip,'');
    });
    video?.addEventListener('play',()=>setText(clip,''));
    video?.addEventListener('error',()=>setText(clip,m('이 시각의 영상 프레임을 확인할 수 없습니다.')));
    return time=>{
      const p=nearestSample(series.points,time);
      setText(detail,m('표본 {seconds}초 · 높이 {height} mm · 기울기 {angle}°',
        {seconds:p.t.toFixed(3),height:format(p.z),angle:format(p.tilt_deg)}));
      seek();
    };
  });
  function move(time){
    target=Math.max(0,Math.min(timeline.end,time));
    slider.value=target;setText(output,target.toFixed(3)+' s');
    sides.forEach(show=>show(target));
    inspect(target);
  }
  slider.oninput=()=>move(Number(slider.value));
  bar.append(button('처음으로',()=>move(0)));
  timeline.contacts.forEach((time,i)=>{
    if(time!==null)bar.append(button(m('첫 접촉 {side} · {seconds}초',{side:i?'B':'A',seconds:time.toFixed(3)}),()=>move(time)));
  });
  if(timeline.end>=2)bar.append(button('2초 시점 비교',()=>move(2)));
  return {bar,move};
}

async function loadComparison(base){
  const ticket=loading;
  try{
    const candidates=await fetchRuns(request,{test:base.d.test_type},detailAbort?.signal);
    if(ticket===loading)openRunComparison(base,candidates);
  }catch(e){if(ticket===loading&&e.name!=='AbortError')notice(e.message,true);}
}
function openRunComparison(base,candidates=allRuns){
  const choices=comparisonOptions(candidates,base.d),{dialog,body,cleanups}=openDialog('실행 비교','run-compare-dialog');
  const engines=new Set([base.d,...choices].map(knownEngine));
  const coverage=[...engines].filter(Boolean);
  const engineScope=coverage.length===0?m('비교 범위에 엔진이 확인된 실행이 없습니다.'):
    coverage.length===1?m('비교 범위에서 확인된 엔진은 {engine}뿐입니다.',{engine:engineNames[coverage[0]]}):null;
  if(!choices.length){
    if(engineScope)body.append(node('p',engineScope,'hint'));
    body.append(ui('p','이 검사에서 선택할 수 있는 다른 실행이 없습니다.','hint'));return;
  }
  const toolbar=node('div',undefined,'compare-picker'),baseLabel=node('div',undefined,'compare-base'),picker=ui('label','비교 실행'),select=node('select'),content=node('div',undefined,'compare-content');
  const hash=base.d.common_hash??base.d.config.common_hash??m('미기록');
  baseLabel.append(ui('small',join(m('기준 실행'),' · ',m('공통 해시'),' ',hash)),node('strong',base.d.asset),node('span',join(m(conditionLabel(base.d.condition??base.d.config.condition)),' · ',m('시드 {seed}',{seed:base.d.seed??m('미기록')}),' · ',base.d.run_id.slice(0,8))),node('small',executionLabelLine(base.d)));
  if(engineScope)baseLabel.append(node('small',engineScope));
  choices.forEach(r=>select.add(option(join(declaredReference(base.d,r)?join(m('기록된 참조 실행'),' · '):'',
    executionLabelLine(r),' · ',r.asset,' · ',m(conditionLabel(r.condition)),' · ',m('시드 {seed}',{seed:r.seed}),' · ',r.run_id.slice(0,8)),r.run_id)));
  picker.append(select);toolbar.append(baseLabel,picker);body.append(toolbar,content);
  let ticket=0,dispose=()=>{};cleanups.push(()=>{ticket++;dispose();});
  select.onchange=load;load();
  async function load(){
    const pending=++ticket;dispose();content.replaceChildren(ui('p','결과를 불러오고 있습니다.','hint'));pruneCharts();
    try{
      const other=await runBundle(select.value);if(!dialog.open||pending!==ticket)return;
      const bundles=[base,other],grid=node('div',undefined,'run-compare-grid'),plots=node('div',undefined,'comparison-plots'),chartToolbar=node('div',undefined,'comparison-chart-toolbar'),metricLabel=ui('label','그래프 항목'),metric=node('select');
      const context=comparisonContext(base.d,other.d),controls=node('div',undefined,'comparison-controls');
      const timeline=context.engine==='different'?dropTimeline(bundles):null;
      const replays=timeline?await Promise.all(bundles.map(loadReplay)):null;
      if(!dialog.open||pending!==ticket)return;
      const notices={engine:{different:'물리 엔진이 다릅니다.',unknown:'한쪽 이상의 물리 엔진이 미확인입니다.'},
        protocol:{different:'공통규약 해시가 다릅니다.',unknown:'한쪽 이상의 공통규약 해시가 미기록입니다.'},
        step:{different:'물리 시간 간격이 다릅니다.'}};
      const notes=Object.entries(notices).flatMap(([key,messages])=>messages[context[key]]?[m(messages[context[key]])]:[]);
      if(base.d.asset!==other.d.asset)notes.push(m('에셋 ID가 다릅니다. 두 파일이 같은 물체에 대응하는지 확인하세요.'));
      if(base.d.config.condition!==other.d.config.condition)notes.push(m('검사 조건이 다릅니다.'));
      if(base.d.seed!==other.d.seed)notes.push(m('시드가 다릅니다.'));
      if(base.d.engine_variant && other.d.engine_variant && base.d.engine_variant!==other.d.engine_variant)
        notes.push(m('엔진 변형이 다릅니다.'));
      if(notes.length)notes.push(m('두 실행의 조건 동등성은 확인되지 않았습니다.'));
      const help=node('details');
      help.append(ui('summary','비교 방법과 주의사항'));
      if(notes.length)controls.append(ui('p','비교 조건이 다르거나 확인되지 않은 항목이 있습니다.','hint'));
      if(timeline)notes.push(m('시간 막대로 양쪽을 함께 이동합니다. 그래프 방향키는 선택한 그래프만 움직입니다. 접촉과 관통량은 엔진별 계산 방식이 달라 직접 비교하기 어렵습니다.'));
      else if(!context.linked)notes.push(m('영상과 그래프의 시점은 각 실행에서 개별로 조절합니다.'));
      if(notes.length){help.append(node('p',join(...notes.flatMap((note,i)=>i?[' ',note]:[note])),'hint'));controls.append(help);}
      const options=[...new Map(bundles.flatMap(b=>chartChoices(b.series,b.auxiliary)).map(c=>[c.key,c])).values()];
      if(timeline)options.unshift({key:'tilt_deg',title:'세로축 기울기',short:'기울기'});
      options.forEach(c=>metric.add(option(m(c.short),c.key)));metricLabel.append(metric);chartToolbar.append(metricLabel);
      bundles.forEach(({d},i)=>{
        const card=node('section',undefined,'compare-run'),h=node('div',undefined,'compare-run-heading');
        attribute(card,'aria-label',m(i?'비교 실행':'기준 실행'));
        h.append(node('b',i?'B':'A'),node('strong',d.asset),badge(executionLabel[d.execution_status]||d.source_status,d.execution_status));
        const labels=executionLabels(d,{includeMissing:true}),runInfo=node('div',undefined,'comparison-settings');
        labels.forEach(label=>runInfo.append(node('span',label)));
        if(d.derived_pose_replay)runInfo.append(ui('span','강체 자세 재생'));
        card.append(h);
        if(d.raw_meta?.run_id){
          const source=node('small',join(m('원본 실행'),' · ',d.raw_meta.run_id));
          attribute(source,'title',d.source_run_id);card.append(source);
        }
        card.append(node('small',join(m(conditionLabel(d.config.condition)),' · ',m('시드 {seed}',{seed:d.seed}),' · ',m('에셋 해시 {version}',{version:m(versionText(d.asset_version))}))),
          node('small',join(m('공통규약 버전'),' ',d.config.common_version||m('미기록'),' · ',m('공통규약 해시'),' ',d.config.common_hash||m('미기록'))),runInfo,mediaPanel(d,undefined,{playerControls:!context.linked}),metricStrip(d));grid.append(card);
      });
      const videos=[...grid.querySelectorAll('video')];
      if(context.linked){
        const transport=videoTransport(videos);dialog.addEventListener('keydown',transport.steps.onKey);controls.append(transport);
        dispose=()=>{dialog.removeEventListener('keydown',transport.steps.onKey);transport.dispose();};
      }else dispose=()=>videos.forEach(video=>video.pause());
      let target=null,charts=[];
      const inspect=time=>{target=time;charts.forEach(graph=>graph.startAt(time));};
      const shared=timeline?dropControls(bundles,timeline,replays,grid,inspect):null;
      if(shared)controls.append(shared.bar);
      content.replaceChildren(controls,grid,chartToolbar,plots);
      function plot(){
        const c=options.find(c=>c.key===metric.value),collections=bundles.map(b=>c.key==='tilt_deg'?b.series.points:(chartChoices(b.series,b.auxiliary).find(x=>x.key===c.key)?.points)||[]),domain=chartDomain(collections,c.key);
        charts=[];
        plots.replaceChildren();collections.forEach((points,i)=>{const graph=chart(points,c.key,join(i?'B · ':'A · ',m(c.title)),{domain,color:i?'var(--amber)':'var(--accent)',onInspect:context.linked?time=>charts.forEach(other=>other.inspectAt(time)):undefined});graph.classList.add('panel');charts.push(graph);plots.append(graph);});pruneCharts();
        if(target!==null)inspect(target);
      }
      if(options.length){metric.onchange=plot;plot();}else{chartToolbar.hidden=true;plots.append(ui('p','시계열이 기록되지 않았습니다.','hint'));}
      shared?.move(0);
    }catch(error){if(dialog.open&&pending===ticket)content.replaceChildren(ui('p',error.message,'warning'));}
  }
}
// Asset › test · condition › seed. Earlier levels are links back up.
function crumbs(items){
  const nav=node('nav',undefined,'crumbs');attribute(nav,'aria-label',m('경로'));const list=node('ol');
  items.forEach(([label,action],i)=>{const li=node('li');
    if(action){const b=button('',action,'crumb-link');setText(b,label);li.append(b);}else{const span=node('span',label);if(i===items.length-1)span.setAttribute('aria-current','page');li.append(span);}
    list.append(li);});
  nav.append(list);return nav;
}
const stateLabel={ok:'정상',diverged:'발산',unsettled:'미정지',skipped:'대상 아님',error:'실행 오류'};
function verdictBanner(s){
  const details=s.details||{},count=details.scenes?.length||0;
  const expandable=!!(details.reasons?.length||details.memo||count);
  const box=node(expandable?'details':'section',undefined,'asset-verdict');
  attribute(box,'aria-label',m('현재 에셋 판정'));
  if(s.outcome)box.classList.add(s.outcome);
  const top=node(expandable?'summary':'div',undefined,'asset-verdict-top');
  const team=details.kind==='team_decision';
  top.append(badge(team&&s.outcome==='inconclusive'?'팀 보류':outcomes[s.outcome],s.outcome),
    userText('strong',team?t('기록 담당 {reviewer}',{reviewer:s.reviewer}):s.reviewer),node('small',date(s.reviewed_at)));
  if(team)top.prepend(badge('확정된 팀 결론'));
  if(expandable)top.append(node('span',count?m('근거 장면 {count}개',{count}):m('판정 상세'),'verdict-more'));
  box.append(top);
  if(details.reasons?.length)box.append(node('p',reasonText(details.reasons,false),'history-reasons'));
  if(details.memo)box.append(userText('p',details.memo));
  for(const point of details.scenes||[]){
    const link=assetSceneLink(point);
    link.addEventListener('click',()=>{box.open=false;});
    box.append(link);
  }
  return box;
}
const enqueueFrame=frameQueue(async run=>{
  const detail=run.artifacts?run:await request('/api/runs/'+run.run_id,{signal:AbortSignal.timeout(12000)});
  const id=visualClip(detail,run);
  return id?decodeFrame(id):null;
});
const previews=new WeakMap();
const thumbnailObserver=new IntersectionObserver(entries=>{
  for(const {target,isIntersecting} of entries){
    const job=previews.get(target);
    if(!job)continue;
    job.inView=isIntersecting;
    if(isIntersecting&&target.isConnected)enqueueFrame(job.run,job);
  }
});
function listCovers(namespace=''){
  thumbnailObserver.disconnect();
  return coverRuns(allRuns,namespace);
}
// Keep the source intact for the dialog. Static, centred settle shots can be
// framed more tightly than moving or off-axis tests.
function squarePreview(frame,size,zoom){
  const canvas=node('canvas');canvas.width=canvas.height=size;
  const side=Math.min(frame.width,frame.height)/zoom;
  canvas.getContext('2d').drawImage(frame,(frame.width-side)/2,(frame.height-side)/2,side,side,0,0,size,size);
  return canvas;
}
const photoZoom=run=>run.test_type==='settle'&&run.condition==='base'?2.8:1;
function addThumbnail(item,run){
  if(!run)return;
  const slot=node('span','◇','asset-thumb');slot.setAttribute('aria-hidden','true');
  item.classList.add('with-thumb');item.prepend(slot);
  const job={run,inView:false,visible:()=>job.inView&&slot.isConnected,
    paint(frame){
      thumbnailObserver.unobserve(slot);
      previews.delete(slot);
      if(frame)slot.replaceChildren(squarePreview(frame,96,photoZoom(run)));
    }};
  previews.set(slot,job);thumbnailObserver.observe(slot);
}

function mountAssetPhoto(head,identity,run){
  if(!run)return;
  const photo=node('span',undefined,'asset-photo');
  head.insertBefore(photo,identity);
  const context=join(m(testLabel(run.test_type)),' · ',conditionText(run),' · ',m('시드 {seed}',{seed:run.seed}));
  photo.append(ui('small','불러오는 중'));
  enqueueFrame(run,{visible:()=>photo.isConnected,paint(frame){
    if(!frame){photo.replaceChildren(ui('small','미리보기 없음'));return;}
    const preview=button('',()=>{
      const {body,dialog}=openDialog(join(displayName(run.asset),' · ',context),'frame-dialog');
      const viewport=node('div',undefined,'frame-viewport'),controls=node('div',undefined,'frame-controls');
      const still=node('canvas');still.width=frame.width;still.height=frame.height;
      still.getContext('2d').drawImage(frame,0,0);viewport.append(still);
      const smaller=button('축소',()=>scale(zoom-0.5)),larger=button('확대',()=>scale(zoom+0.5)),level=node('output');
      let zoom=1;
      function scale(value){
        zoom=Math.min(5,Math.max(1,value));
        still.style.transform='scale('+zoom+')';
        level.textContent=Math.round(zoom*100)+'%';
        smaller.disabled=zoom===1;larger.disabled=zoom===5;
      }
      controls.append(smaller,level,larger,button('전체 장면',()=>scale(1)),
        button('첫 영상 보기',()=>{dialog.close();detailSection='metrics';showRun(run.run_id);},'primary'));
      body.append(viewport,controls);scale(photoZoom(run));
    },'frame-button');
    attribute(preview,'aria-label',join(m('외형 보기'),' · ',context));
    attribute(preview,'title',join(m('외형 보기'),' · ',context));
    preview.append(squarePreview(frame,256,photoZoom(run)));photo.replaceChildren(preview);
  }},true);
}
function reviewEntry(runs,head,identity){
  mountAssetPhoto(head,identity,firstClip(runs));
  const entry=button(m('전체 기록 {total}건',{total:runs.length}),()=>{
    const records=$('.inspection-records');
    if(records){records.open=true;records.scrollIntoView({block:'nearest'});records.querySelector('summary')?.focus({preventScroll:true});}
  },'records-link');
  identity.querySelector('.identity-meta').append(entry);
}
function missingVideo(panel,d){
  const run=allRuns.find(r=>r.run_id===d.run_id);
  const info=videoContext(run||d,run?allRuns.filter(r=>r.variant_id===d.variant_id):[]);
  const empty=node('div',undefined,'no-media');
  if(isExtra(d)){
    empty.append(ui('h3',videoMessage(d)),ui('p','검사 결과와 파일은 상세 자료에서 확인하세요.'));
    panel.append(empty);
    return;
  }
  const reasons={
    skipped:'이 조건은 검사 대상에서 제외됐습니다. 상세 자료에서 사유를 확인하세요.',
    error:'실행 오류가 기록됐습니다. 원본 상태를 확인하세요.',
    alternate:'이 시드에는 영상이 없습니다. 같은 조건의 다른 시드에서 촬영한 영상을 볼 수 있습니다.',
    missing:'이 실행에는 영상 파일이 등록되지 않았습니다. 측정값과 원본 상태를 확인하세요.'
  };
  empty.append(ui('h3',info.kind==='skipped'?'검사 대상이 아닙니다.':'영상이 없는 실행입니다.'),ui('p',reasons[info.kind]));
  if(info.alternate)empty.append(button(m('시드 {seed} 영상으로 이동',{seed:info.alternate.seed}),()=>showRun(info.alternate.run_id)));
  panel.append(empty);
}
function seedTable(runs,{showJudgments=true}={}){
  const panel=node('section',undefined,'panel condition-panel'),head=node('div',undefined,'panel-heading');
  const help=node('details',undefined,'seed-help');
  help.append(ui('summary','시드란?'),ui('p','숫자는 같은 조건을 반복할 때 초기 위치나 각도 등을 정하는 난수 시드입니다. 점수나 평가자 번호가 아닙니다. ▶는 영상이 있는 실행입니다.'));
  head.append(ui('h3','조건 × 시드'),help,ui('small','칸의 색은 실행 상태입니다. 통과 여부는 사람이 판정합니다.'));panel.append(head);
  const filters=node('div',undefined,'grid-filters'),count=node('output');
  const fields=[
    ['test_type','전체 검사',value=>m(testLabel(value))],
    ['condition','모든 조건',value=>conditionText(runs.find(r=>r.condition===value))],
    ['engine','모든 엔진',value=>engineNames[knownEngine({engine:value})]||value]
  ];
  const controls=fields.map(([,label],index)=>{
    const select=node('select');
    attribute(select,'aria-label',m(label));
    select.onchange=()=>refresh(index);
    filters.append(select);
    return select;
  });
  filters.append(count);
  panel.append(filters);
  let grid;
  function refresh(changed){
    let subset=runs;
    fields.forEach(([key,label,display],i)=>{
      const select=controls[i];
      if(i>changed){
        const values=[...new Set(subset.map(r=>r[key]).filter(Boolean))];
        select.replaceChildren(option(m(label),''),...values.map(v=>option(display(v),v)));
        select.hidden=values.length<2;
      }
      if(select.value)subset=subset.filter(r=>r[key]===select.value);
    });
    const skipped=subset.filter(run=>cellState(run)==='skipped').length;
    setText(count,m('기록 {total}건 · 대상 아님 {skipped}건 · 영상 포함 {videos}건',{
      total:subset.length,skipped,videos:subset.filter(run=>run.videos).length
    }));
    const next=seedGrid(subset);
    if(grid)grid.replaceWith(next);
    else panel.append(next);
    grid=next;
  }
  refresh(-1);
  const legend=node('div',undefined,'seed-legend');
  [['ok','정상 실행'],['unsettled','미정지'],['diverged','발산'],['skipped','대상 아님'],['error','실행 오류']].forEach(([state,label])=>{const item=node('span');item.append(node('i','', 'seed-cell '+state),ui('span',label));legend.append(item);});
  legend.append(ui('span','▶ 영상 있음'));
  if(showJudgments)legend.append(ui('span','• 실행 판정 있음'));
  panel.append(legend);
  return panel;
}
function seedGrid(runs){
  const {seeds,rows}=conditionGrid(runs);
  const wrap=node('div',undefined,'table-wrap'),table=node('table',undefined,'seed-table'),thead=node('thead'),tr=node('tr');
  const common=new Set(rows.map(row=>JSON.stringify(executionSettings(row.run)))).size===1;
  if(common) table.append(node('caption',executionLabelLine(rows[0].run),'common-engine'));
  for(const label of ['검사','조건']){
    const th=ui('th',label);th.scope='col';tr.append(th);
  }
  seeds.forEach(seed=>{const th=node('th',String(seed));attribute(th,'aria-label',m('시드 {seed}',{seed}));attribute(th,'title',m('시드 {seed} · 같은 조건을 반복할 때 쓰는 난수 번호',{seed}));th.scope='col';tr.append(th);});thead.append(tr);table.append(thead);
  let body,group;
  rows.forEach((row,index)=>{
    const tr=node('tr'),th=node('th');th.scope='row';
    if(!index||row.test!==rows[index-1].test){
      body=node('tbody');table.append(body);
      group=node('th',m(testLabel(row.test)),'test-group');group.scope='rowgroup';tr.append(group);
    }else group.rowSpan++;
    th.append(node('span',conditionText(row.run),'seed-condition'));
    if(!common)th.append(node('span',executionLabelLine(row.run),'seed-engine'));
    tr.append(th);
    seeds.forEach(seed=>{const td=node('td'),r=row.cells.get(seed);
      if(r){const state=cellState(r),b=button('',()=>{detailSection='metrics';showRun(r.run_id);},'seed-cell '+state+(r.judgments?' judged':''));
        setText(b,state==='diverged'?(r.videos?'!▶':'!'):r.videos?'▶':state==='skipped'?'–':state==='error'?'!':state==='unsettled'?'~':'·');attribute(b,'aria-label',join(m('{test} · {condition} · 시드 {seed} · {state}',{test:m(testLabel(row.test)),condition:conditionText(row.run),seed,state:m(stateLabel[state])}),' · ',executionLabelLine(r)));
        attribute(b,'title',m('시드 {seed} · {state}{video}{judged}',{seed,state:m(stateLabel[state]),video:r.videos?m(' · 영상 있음'):m(' · 영상 없음'),judged:r.judgments?m(' · 실행 판정 있음'):''}));td.append(b);}
      tr.append(td);});
    body.append(tr);
  });
  wrap.append(table);return wrap;
}
// Use the same disclosure rule for the asset page and direct links to evidence.
function applyReviewVisibility(review,personal){
  const summary=review.summary;
  if(personal.active){
    Object.assign(summary,{details:null,outcome:null,judgment_id:null,reviewer:null,reviewer_id:null,reviewed_at:null,judgments_hidden:true});
    review.history=[];review.discussions=[];
  }
  if(summary.independent_review||summary.judgments_hidden||personal.active){
    protectVariant(summary.variant_id,summary);renderStats();
  }
}
function independentPanel(side,review,assignment){
  if(review.summary.details?.kind==='team_decision'){
    side.append(teamHistory(review));
    // An anonymous visitor cannot add a new verdict to a finalized round.
    if(!assignment)return;
  }
  side.append(personalReviewForm(review.summary.variant_id,assignment));
}
// Keep the assessment form mounted while changing clips in the same asset.
function inspectionWorkspace(runs,hidden,personal,side,requested,scene){
  const box=node('section',undefined,'inspection-workspace');
  const groups=inspectionGroups(runs);
  const records=node('details',undefined,'inspection-records');
  records.append(ui('summary',m('전체 실행 기록 ({count}건)',{count:runs.length})),seedTable(runs,{showJudgments:!hidden}));
  if(!groups.length){records.open=true;box.append(records);return box;}
  const nav=node('div',undefined,'inspection-nav'),choices=node('div',undefined,'inspection-choice');
  nav.setAttribute('role','group');attribute(nav,'aria-label',m('검사 선택'));
  const viewer=node('div',undefined,'inspection-view');
  const guide=node('p',undefined,'inspection-purpose'),duo=node('div',undefined,'condition-duo');
  duo.hidden=true;
  box.append(nav,choices,guide,duo,viewer,records);
  let sequence=0,disposePair=null,pairedRun=null,showPairs=()=>{};
  function resetPair(){
    disposePair?.();disposePair=null;pairedRun=null;
    viewer.hidden=false;duo.hidden=true;duo.replaceChildren();showPairs(false);
  }
  // Stop media even if the next navigation removes the workspace instead of changing the run.
  const observer=new MutationObserver(()=>{
    if(!box.isConnected){observer.disconnect();resetPair();}
  });
  observer.observe($('#detail'),{childList:true});
  function offerCompare(run,d,point,token){
    const peers=pairOptions(run,runs).filter(r=>r.videos);
    if(!peers.length||!run.videos||!d.artifacts.some(a=>a.filename==='clip_visual.mp4'))return;
    const toggle=button(m('조건 비교'),()=>{},'pair-toggle');
    const peer=node('select',undefined,'pair-choice');
    attribute(peer,'aria-label',m('비교할 조건'));
    for(const r of peers)peer.append(option(conditionText(r),r.run_id));
    peer.hidden=true;
    toggle.setAttribute('aria-pressed','false');
    actions.prepend(toggle,peer);
    let revision=0;
    async function compare(){
      const attempt=++revision;
      const otherId=peer.value;
      const active=()=>token===sequence&&attempt===revision&&box.isConnected;
      try{
        toggle.disabled=true;
        const other=await request('/api/runs/'+otherId);
        if(!active())return;
        const peerRun=peers.find(item=>item.run_id===otherId);
        if(other.run_id!==otherId||!peerRun||other.variant_id!==(peerRun.source_variant_id??activeVariant)||
            !canPair({...d,source_variant_id:run.source_variant_id,variant_id:run.variant_id},
                     {...other,source_variant_id:peerRun.source_variant_id,variant_id:peerRun.variant_id}))throw new Error('Not comparable');
        const video=viewer.querySelector('video');
        const when=disposePair?.currentTime()??(video?.currentSrc.endsWith('/'+d.artifacts.find(a=>a.filename==='clip_visual.mp4').artifact_id)?video.currentTime:0);
        video?.pause();resetPair();
        viewer.hidden=true;duo.hidden=false;showPairs(true);
        const open=(id,seconds,artifact_id)=>box.openRun(id,{channel:'video',seconds,artifact_id});
        let player;
        const render=()=>{
          const time=player?.currentTime()??when;
          player?.();
          player=mountConditionPair(duo,d,other,time,open);
        };
        render();pairedRun=other;
        window.addEventListener('simasset-language-change',render);
        disposePair=Object.assign(()=>{window.removeEventListener('simasset-language-change',render);player();},
          {currentTime:()=>player.currentTime(),pause:()=>player.pause()});
        toggle.setAttribute('aria-pressed','true');
        peer.hidden=peers.length<2;
        box.scrollTop=0;
      }catch{
        if(!active())return;
        resetPair();peer.hidden=true;
        toggle.setAttribute('aria-pressed','false');
        notice(m('비교 조건이나 영상을 확인할 수 없어 개별 실행을 표시합니다.')(),true);
      }finally{if(active())toggle.disabled=false;}
    }
    toggle.onclick=()=>{
      if(!disposePair)return compare();
      const at=disposePair.pause();
      const file=d.artifacts.find(a=>a.filename==='clip_visual.mp4');
      box.openRun(run.run_id,{channel:'video',seconds:at,artifact_id:file.artifact_id});
    };
    peer.onchange=compare;
    if(run.test_type==='joint'&&!point&&peers.length===1)compare();
  }
  async function display(run,point){
    resetPair();
    actions.replaceChildren();
    box.scrollTop=0;
    setText(guide,()=>purpose(run));
    const token=++sequence;
    viewer.querySelector('video')?.pause();
    viewer.replaceChildren(ui('p','검사 자료를 불러오는 중입니다.','hint'));pruneCharts();
    try{
      const {d,series,auxiliary}=await runBundle(run.run_id);
      if(sequence!==token||!box.isConnected)return;
      if(d.run_id!==run.run_id||d.variant_id!==(run.source_variant_id??activeVariant)||
          (run.source_variant_id&&d.asset_version!==run.asset_version))throw new Error('Run mismatch');
      const picker=sceneTarget(side,personal,d);
      if(hidden||protectedVariants.has(d.variant_id)){d.judgments_hidden=true;d.judgments=[];}
      const state=cellState(d),kind=extraKind(d);
      if(kind)actions.append(badge(kind==='parts' && d.test_type==='spin'?'본체만 회전':kindLabels[kind]));
      actions.append(badge(state==='ok'?executionLabel.completed:stateLabel[state],state));
      if(!isExtra(d))actions.append(button('실행 비교',()=>loadComparison({d,series,auxiliary})));
      actions.append(button('상세 자료',()=>openDetails(d,pairedRun,disposePair?.pause())));
      viewer.replaceChildren(mediaPanel(d,point,{picker}));
      if(d.test_type==='joint'&&d.execution_status==='completed')viewer.append(measurementChart([d]));
      offerCompare(run,d,point,token);
      if(d.execution_status==='error')viewer.prepend(ui('p',m('실행 오류 · {reason}',{reason:d.status_reason||d.source_status}),'warning'));
      if(d.execution_status==='skipped'){
        const reason=d.test_type==='pick'&&d.metrics.find(x=>x.metric_name==='precheck')?.metric_text;
        viewer.prepend(ui('p',reason?m('파지 대상 아님 · 사전 검사 {reason}',{reason}):m('대상 아님으로 기록된 결과입니다. 누락이나 불통과로 집계하지 않습니다.'),'warning neutral'));
      }
      if(d.execution_status!=='skipped'||series.points.length){
        viewer.append(metricStrip(d));
        if(kind){
          const notes=node('details',undefined,'replay-note');
          notes.append(ui('summary','측정과 재생 방법'),
            ui('p',kind==='parts'?'부품별 위치와 회전으로 재생합니다.':'절점 위치로 변형을 재생합니다.'),
            node('p',m('영상의 재생 시간과 물리 시계열의 시각은 다를 수 있습니다.')));
          for(const [key,params] of spinNotes(d))viewer.append(ui('p',m(key,params),'hint'));
          if(d.test_type==='joint'){
            const {joint,contact,unit}=d.raw_meta.metrics;
            notes.append(node('code',d.config.condition),ui('p',join(joint,' · ',m(unit==='deg'?'회전 관절':'직선 관절'),' · ',
              m(contact?'연결 부품 간 충돌 켬':'연결 부품 간 충돌은 원본 설정을 따릅니다.'))));
          }
          if(d.raw_meta.soft_diagnostics){
            const {limit_mm_s,hold_s}=d.raw_meta.soft_diagnostics;
            notes.append(ui('p',m('정지 기준은 절점 속력 RMS가 {speed} mm/s 미만으로 {time}초 유지되는 것입니다.',{speed:format(limit_mm_s),time:format(hold_s)})));
          }
          viewer.append(notes);
        }
        if(kind && d.config?.extra_manifest)viewer.append(ui('p','원본 기록은 MinIO에 보관됩니다.','hint'));
        else if(kind==='parts')viewer.append(ui('p','부품별 자세는 상세 자료의 poses.npz에 있습니다.','hint'));
        else if(kind && !auxiliary)viewer.append(ui('p','물리 단계별 연체 시계열이 기록되지 않았습니다.','hint'));
        else viewer.append(chartPanel(series,auxiliary,point?.channel==='video'?null:point));
      }
    }catch{
      if(token===sequence&&box.isConnected)viewer.replaceChildren(ui('p','검사 자료를 열지 못했습니다.','warning'),button('다시 시도',()=>display(run,point)));
    }
  }
  const actions=node('div',undefined,'inspection-actions');
  function select(group,tab,target,point){
    for(const other of nav.children)other.setAttribute('aria-pressed',String(other===tab));
    const select=node('select');
    attribute(select,'aria-label',m('조건과 시드 선택'));
    const {options,selected}=group;
    const labels=options.map(r=>join(conditionText(r),' · ',m('시드 {seed}',{seed:r.seed}),r.videos?'':m(' · 영상 없음')));
    const counts=new Map();
    for(const label of labels)counts.set(label(),(counts.get(label())||0)+1);
    const run=target||options.find(r=>jointAction(r)?.open&&r.videos&&!r.condition.endsWith('_contact')&&r.execution_status==='completed')||selected;
    const fullLabels=options.map((r,i)=>counts.get(labels[i]())>1?
      join(labels[i],' · ',executionLabelLine(r),' · ',r.run_id.slice(0,8)):labels[i]);
    options.forEach((r,i)=>select.append(option(fullLabels[i],r.run_id)));
    select.value=run.run_id;
    const showCondition=()=>attribute(select,'title',()=>select.selectedOptions[0]?.textContent||'');
    showPairs=paired=>{
      if(group.test!=='joint')return;
      // Collapse only an actual 1:1 contact pair, preserving the requested run for single view.
      options.forEach((r,i)=>{
        const item=select.options[i];
        const matches=paired&&r.videos?pairOptions(r,options).filter(v=>v.videos):[];
        const pair=matches.length===1&&pairOptions(matches[0],options).filter(v=>v.videos).length===1;
        item.hidden=pair&&!item.selected&&(matches[0].run_id===select.value||r.condition.endsWith('_contact'));
        setText(item,pair?join(()=>jointAction(r)?.label??conditionText(r)().split(' · ')[0],' · ',m('시드 {seed}',{seed:r.seed})):fullLabels[i]);
      });
      showCondition();
    };
    showCondition();
    select.onchange=()=>{showCondition();display(options[select.selectedIndex]);};
    choices.replaceChildren(select,actions);
    display(run,point);
  }
  const tabs=new Map();
  const initial=firstClip(runs)?.test_type;
  for(const group of groups){
    const tab=button(testLabel(group.test),()=>select(group,tab));
    tab.setAttribute('aria-pressed','false');nav.append(tab);tabs.set(group.test,tab);
  }
  box.openRun=(id,point)=>{
    const run=runs.find(r=>r.run_id===id);
    if(!run)return false;
    select(groups.find(g=>g.test===run.test_type),tabs.get(run.test_type),run,point);
    return true;
  };
  if(!requested||!box.openRun(requested,scene)){
    if(requested)notice('이 실행은 내 평가 회차에 포함되지 않습니다.',true);
    const first=groups.find(g=>g.test===initial)||groups[0];
    select(first,tabs.get(first.test));
  }
  return box;
}

function assetInfoButton(id){
  const info=button('에셋 정보',null,'asset-info-button');
  info.dataset.assetInfo=id;
  return info;
}
async function showAsset(id,requested,scene){
  const ticket=++loading;$('#detail').setAttribute('aria-busy','true');
  const writer=session.writer,path='/api/variants/'+id;
  detailAbort?.abort();detailAbort=new AbortController();
  const {signal}=detailAbort;
  try{
    const [review,personal,selectedRuns]=await Promise.all([request(path,{signal}),
      request(path+'/personal-review',{signal,headers:writer?.reviewer_id?session.headers(writer):{}}),
      fetchRuns(request,{variant_id:id},signal)]);

    if(ticket!==loading||writer!==session.writer||(writer?.reviewer_id&&!session.checkWriter(writer)))return;
    allRuns=selectedRuns;
    const s=review.summary,assignment=personal.assignment;
    applyReviewVisibility(review,personal);
    const hidden=protectedVariants.has(id);
    let runs=allRuns.filter(r=>r.variant_id===id);
    if(hidden){
      runs=assignment
        ?await assignmentRuns(request,assignment,runs,id,signal)
        :runs.map(run=>({...run,judgments:0}));
      if(ticket!==loading||writer!==session.writer||(writer?.reviewer_id&&!session.checkWriter(writer)))return;
      allRuns=runs;
    }
    const namespaces=[...new Set(runs.map(r=>r.source_namespace))];
    activeAsset=id;active=null;activeVariant=id;history.replaceState(null,'','#asset-'+id);renderList();const root=$('#detail');root.replaceChildren();
    root.append(crumbs([[namespaces.join(', ')||m('실행 묶음')],[s.asset]]));
    const head=node('div',undefined,'detail-head'),identity=node('div',undefined,'identity'),title=node('div',undefined,'identity-title'),meta=node('div',undefined,'identity-meta');
    title.dataset.sourceAsset=s.asset;
    title.append(node('h2',displayName(s.asset)),assetInfoButton(id));
    [m('에셋 해시 {version}',{version:versionText(s.asset_version)}),m('검사 {tests}종 · 영상 포함 {clips}건',{tests:new Set(runs.map(r=>r.test_type)).size,clips:runs.filter(r=>r.videos>0).length})].forEach(t=>meta.append(node('span',t)));
    identity.append(title,meta);head.append(identity);root.append(head);
    reviewEntry(runs,head,identity);
    if(!hidden&&s.judgment_id)root.append(verdictBanner(s));
    const columns=node('div',undefined,'columns asset-page'),side=node('div',undefined,'verdict-column');
    const sidePanel=assetPanel(columns,side,head,review,personal,runs,hidden);
    columns.append(inspectionWorkspace(runs,hidden,personal,side,requested,scene));
    if(sidePanel)columns.append(sidePanel);
    root.append(columns);
    layoutDetail(columns,sidePanel,head,s.asset);
    pruneCharts();
  }catch(error){
    if(ticket===loading){
      if(error.status===403 && writer?.reviewer_id)session.check();
      notice(error.message,true);showEmpty('에셋을 불러오지 못했습니다.',error.message,true);
    }
  }
  finally{if(ticket===loading)$('#detail').setAttribute('aria-busy','false');}
}
// A run only supplies evidence for an asset assessment.
function assetPanel(columns,side,head,review,personal,runs,hidden){
  const {assignment}=personal,s=review.summary;
  if(hidden&&session.writer?.reviewer_id&&!assignment&&s.details?.kind!=='team_decision'){
    head.append(ui('span','이 회차에서 내게 배정된 평가가 없습니다.','hint'));
    columns.classList.add('unassigned');
    return null;
  }
  if(hidden)independentPanel(side,review,assignment);
  else side.append(assetForm({variant_id:s.variant_id,asset_review:review,runs}));
  return side;
}
function sceneTarget(side,personal,run){
  const form=side.querySelector('form.asset-card');
  if(!form?.addScene)return;
  if(form.classList.contains('personal-review-form')){
    const a=personal.assignment;
    if(!personal.active||!a||a.closed_at||!a.runs.some(r=>r.run_id===run.run_id))return;
    return {rubrics:a.rubrics,add:form.addScene};
  }
  return {add:form.addScene};
}
// Old run URLs and evidence links resolve to the same asset workspace.
async function showRun(id,scene){
  const run=allRuns.find(r=>r.run_id===id);
  if(!run){
    const ticket=loading;
    try{
      const {target}=await request('/api/asset-index?run_id='+encodeURIComponent(id));
      if(ticket!==loading)return;
      if(target){
        if(view==='shared')setView(generalView);
        if(view==='assets'&&$('#namespace').value&&$('#namespace').value!==target.source_namespace){
          $('#namespace').value=target.source_namespace;
          renderStats();
        }
        return showAsset(target.variant_id,id,scene);
      }
    }catch(e){if(ticket!==loading)return;}
    notice('근거 영상을 찾을 수 없습니다.',true);return;
  }
  if(view==='shared')setView(generalView);
  const box=$('#detail .inspection-workspace');
  if(activeAsset===run.variant_id&&box){
    if(!box.openRun?.(id,scene)){notice('이 실행은 내 평가 회차에 포함되지 않습니다.',true);return;}
    box.querySelector('.inspection-nav').scrollIntoView({block:'nearest'});
    return;
  }
  return showAsset(run.variant_id,id,scene);
}
function metricsTable(d){
  const wrap=node('div',undefined,'table-wrap'),table=node('table',undefined,'metric-table');attribute(table,'aria-label',m('전체 측정값'));
  const thead=node('thead'),tr=node('tr');['측정 항목','저장값 · SI','원본 값','상태'].forEach(t=>{const th=ui('th',t);th.scope='col';tr.append(th);});thead.append(tr);table.append(thead);const body=node('tbody');
  const present=value=>value!=null&&String(value).trim()!==''&&(typeof value!=='number'||Number.isFinite(value));
  function cell(value,unit){
    if(!present(value))return node('td','—');
    const td=node('td');
    td.append(node('span',String(value)));
    if(unit)td.append(node('span',' '+unit,'unit'));
    return td;
  }
  for(const metric of d.metrics){
    const row=node('tr'),value=metric.metric_value??metric.metric_text;
    const valid=metric.valid&&present(value);
    const reason=metric.invalid_reason;
    const status=valid?'유효':reason==='pick_not_evaluated'?'파지 평가 제외':
      reason==='source_missing_or_undefined'?'미측정':reason||'미측정';
    row.append(node('td',metric.metric_name,'metric-name'),cell(valid?value:null,metric.metric_value!=null?metric.unit:''),
      cell(metric.raw_value,metric.raw_unit),ui('td',status));
    body.append(row);
  }
  table.append(body);wrap.append(table);return wrap;
}
// A function, like m(), so the text follows a language change.
const reasonText=(reasons,rubric=true)=>()=>(reasons||[]).map(reason=>reasonLabel(reason,rubric)).join(' · ');
function judgmentHistory(d){
  const section=node('section');
  if(!d.judgments.length){section.append(ui('div','기존 실행 판정이 없습니다.','history-empty'));return section;}
  d.judgments.forEach(j=>{
    const h=node('article',undefined,'history'),top=node('div',undefined,'history-top');top.append(badge(outcomes[j.outcome],j.outcome),userText('strong',j.reviewer));if(!j.current)top.append(ui('small','이전 판정'));
    const context=node('small');if(j.criterion_key!=='overall')context.append(userText('bdi',j.criterion_key),document.createTextNode(' · '));context.append(userText('bdi',j.protocol_version),document.createTextNode(' · '),node('span',date(j.reviewed_at)));
    h.append(top);if(j.reasons?.length)h.append(node('p',reasonText(j.reasons,false),'history-reasons'));if(j.rationale)h.append(userText('p',j.rationale));h.append(context);
    section.append(h);
  });return section;
}
function metadata(d){
  const section=node('section'),list=node('dl',undefined,'metadata-list');
  for(const [key,value]of [['검사',m(testLabel(d.test_type))],['조건',conditionText(d)],
    ['원본 조건',d.condition??d.config?.condition??d.raw_meta?.condition],['시드',d.seed],...executionMetadata(d),['자료 구분',m(originLabel[d.origin])],['실행 묶음',d.source_namespace],['실행 ID',d.run_id],['원본 실행',d.raw_meta?.run_id??d.source_run_id],['공통규약 버전',d.config.common_version],['공통규약 해시',d.config.common_hash],['에셋 해시',d.asset_version],['원본 상태',d.source_status],['처리 상태',d.execution_status],['가져온 시각',date(d.imported_at)]])list.append(ui('dt',key),node('dd',value??m('미기록')));
  if(extraKind(d)){
    const raw=d.raw_meta;
    const fields=[['검사 유형',m(kindLabels[extraKind(d)])],['기준 부품',raw.root_part],
      ['회전에서 제외한 부품',d.config.hidden_parts?.join(', ')],
      ['월드 고정 해제',raw.released_world_joints?.join(', ')],['관절 상태 추가',raw.joint_state_added?.join(', ')],
      ['영상 생성 상태',d.video_status],['영상 오류',raw.video_error]];
    for(const [label,value] of fields)if(value!=null&&value!=='')list.append(ui('dt',label),node('dd',value));
  }
  section.append(list);
  if(d.config.extra_manifest){
    const manifest=node('details');
    manifest.append(ui('summary','MinIO 원본 경로와 SHA-256'),node('pre',JSON.stringify(d.config.extra_manifest,null,2)));
    section.append(manifest);
  }
  if(d.warnings.length){const warnings=node('details');warnings.append(ui('summary',m('자료 확인 사항 · {count}',{count:d.warnings.length})));d.warnings.forEach(t=>warnings.append(ui('p',t,'hint')));section.append(warnings);}
  const raw=node('details');raw.append(ui('summary','전체 실행 설정 · JSON'),node('pre',JSON.stringify(d.raw_meta,null,2)));section.append(raw);
  const files=node('div',undefined,'artifact-list');d.artifacts.forEach(a=>{const link=node('a');link.append(node('span',a.filename),node('small',`${format(a.size_bytes/1024,3)} KiB ↗`));link.href='/api/artifacts/'+a.artifact_id;link.target='_blank';link.rel='noopener';files.append(link);});section.append(files);return section;
}
function detailTabs(d){
  const section=node('section',undefined,'detail-tabs'),tabs=node('div',undefined,'tab-list');tabs.setAttribute('role','tablist');attribute(tabs,'aria-label',m('상세 자료'));section.append(tabs);
  const entries=[['metrics',m('전체 측정값 {count}',{count:d.metrics.length}),metricsTable(d)]];
  if(!d.judgments_hidden)entries.push(['history',m('이전 실행 판정 {count}',{count:d.judgments.length}),judgmentHistory(d)]);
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
// options: asset-level reason keys (test conditions that ran); without it, the run-level reasons.
function verdictFields(form,{outcome,reasons=[],memo='',memoName,includePick,options,groups,runs=[]}){
  const personal=Boolean(groups);
  const radios=node('fieldset',undefined,'verdicts');radios.append(ui('legend','사람 판정'));
  Object.entries(outcomes).forEach(([value,text])=>{const label=node('label'),radio=node('input');radio.type='radio';radio.name='outcome';radio.value=value;radio.required=personal;radio.checked=value===(outcome||(personal?null:'inconclusive'));label.append(radio,ui('span',text));radios.append(label);});
  const box=node('fieldset',undefined,'reason-options');box.append(ui('legend',personal?'사유 · 루브릭에서 고르기':options?'사유 · 문제가 보인 검사 조건 (여러 개 선택)':'사유 · 여러 개 선택'));
  if(options&&!options.length)box.append(ui('p','실행된 검사 조건이 없습니다. 메모에 사유를 적어주세요.','hint'));
  for(const [category,entries] of groups||[]){
    const row=node('div',undefined,'reason-group'),chips=node('div',undefined,'reason-chips');
    for(const {id,name,criterion} of entries){
      const label=node('label'),check=node('input');check.type='checkbox';check.name='reasons';check.value=id;check.checked=reasons.includes(id);
      if(criterion)attribute(label,'title',m(criterion));
      label.append(check,ui('span',name?m(name):()=>reasonLabel(id)));chips.append(label);
    }
    row.append(ui('span',category,'reason-category'),chips);box.append(row);
  }
  if(!personal)(options?options.map(value=>[value,()=>reasonLabel(value,true,runs.find(r=>conditionReason(r)===value))]):Object.entries(reasonLabels).filter(([value])=>includePick||value!=='pick'||reasons.includes(value))).forEach(([value,text])=>{const label=node('label'),check=node('input');check.type='checkbox';check.name='reasons';check.value=value;check.checked=reasons.includes(value);label.append(check,ui('span',text));box.append(label);});
  const memoLabel=ui('label','메모','reason-label'),input=node('textarea');input.name=memoName;multilingual(input,5000);input.value=memo;attribute(input,'placeholder',m(personal?'평가 내용을 간단히 적어주세요.':'어떤 장면이나 측정값을 근거로 판단했나요?'));memoLabel.append(input);
  const counter=node('div',undefined,'reason-counter');
  const sync=()=>{
    const value={outcome:new FormData(form).get('outcome'),reasons:[...form.querySelectorAll('[name=reasons]:checked')].map(x=>x.value),memo:input.value};
    if(!personal&&value.outcome==='pass')value.reasons=[];
    box.hidden=!personal&&value.outcome==='pass';
    input.required=(Boolean(value.outcome)&&value.outcome!=='pass'&&!value.reasons.length)||
      (personal&&value.reasons.includes(otherReason));
    validateText(input);
    setText(counter,`${codePointLength(input.value).toLocaleString()} / 5,000`);return value;
  };
  return {nodes:[radios,box,memoLabel,counter],sync};
}
function personalReviewForm(variantId,assignment){
  const writer=session.writer,form=node('form',undefined,'verdict-card asset-card personal-review-form');
  form.append(ui('h3','내 에셋 평가'));
  if(!writer?.reviewer_id)return browsing(form);
  if(!assignment){
    form.append(ui('p','이 회차에서 내게 배정된 평가가 없습니다.','hint'));
    return form;
  }

  form.autocomplete='off';useRubrics(assignment.rubrics);
  const key='personal:'+assignment.round_id+':'+variantId;
  const [current,...earlier]=assignment.history;
  const scope=ui('p',m('회차 {round} · 기준 {rubric}',{round:assignment.round_id,rubric:assignment.rubric_version}),'hint personal-scope');
  const hash=ui('p',m('에셋 해시 {version}',{version:assignment.asset_hash}),'hint personal-scope');
  const executionInfo=node('details',undefined,'personal-execution-info');
  executionInfo.append(ui('summary','실행 상세 정보'),scope,hash);
  const runLabel=run=>join(m(testLabel(run.test_type)),' · ',conditionText(run),
    ' · ',m('시드 {seed} · 실행 {id}',{seed:run.seed,id:run.run_id.slice(0,8)}));
  for(const run of assignment.runs){
    const link=ui('a',runLabel(run));link.href='#'+run.run_id;
    link.onclick=event=>{event.preventDefault();showRun(run.run_id);};
    executionInfo.append(link,ui('p',join(m('공통규약 해시'),' ',run.common_hash??m('미기록')),'hint personal-scope'));
  }
  if(assignment.closed_at){
    personalDrafts.delete(key);dirtyRuns.delete(key);
    form.append(ui('p','마감된 평가 회차입니다.','hint'),executionInfo);
    appendPersonalHistory(form,assignment.history,'내 평가 이력',assignment.runs);
    form.append(publicationPanel(variantId,assignment.round_id,writer));
    return form;
  }
  const draft=personalDrafts.get(key)??current??{};
  // Keep the revision the reviewer saw even when refreshing a dirty draft.
  const base=personalDrafts.has(key)?draft.supersedes_review_id:current?.review_id??null;
  const body=node('div',undefined,'review-fields');
  body.append(reviewerField(writer,draft).label);
  const reasonSets=reasonGroups(assignment.rubrics,draft.reasons),options=reasonSets.flatMap(([,entries])=>entries.map(({id})=>id));
  const fields=verdictFields(form,{outcome:draft.outcome,reasons:draft.reasons,memo:draft.memo||'',memoName:'memo',groups:reasonSets});
  let order=[...(draft.reasons||[])];
  const checkbox=reason=>form.querySelector(`[name=reasons][value="${reason}"]`);
  const chosen=node('section',undefined,'personal-picks'),noChoice=ui('p','영상에서 ‘이 장면을 근거로’를 누르거나 위에서 고르세요.','hint');
  const picks=options.map(reason=>{
    const card=node('article',undefined,'personal-pick'),head=node('header'),scenes=node('div');
    const main=ui('span','주된 사유','badge inconclusive');
    const promote=button('주된 사유로',()=>{order=[reason,...order.filter(other=>other!==reason)];remember(true);},'text-button');
    const drop=button('빼기',()=>{checkbox(reason).checked=false;remember(true);checkbox(reason).focus();},'text-button');
    for(const control of [promote,drop])attribute(control,'aria-label',m('{reason} · {action}',{reason:()=>reasonLabel(reason),action:m(control===promote?'주된 사유로':'빼기')}));
    head.append(node('strong',()=>reasonLabel(reason)),main,promote,drop);
    const details=node('details',undefined,'personal-reason-details');
    const summary=ui('summary','근거 직접 고르기');
    const group=node('fieldset',undefined,'personal-reason-editor');
    attribute(group,'aria-label',m('{reason} · 근거 장면',{reason:()=>reasonLabel(reason)}));
    details.append(summary,group);card.append(head,scenes,details);
    const matches=reasonEvidenceChoices(assignment.runs,reason).filter(run=>run.artifacts.length);
    const rows=[];
    function add(point={},focus=false){
      const row=node('div',undefined,'personal-evidence-run');
      const runSelect=node('select'),fileSelect=node('select'),time=node('input');
      const runLabel=ui('label','근거 실행'),fileLabel=ui('label','근거 파일');
      const timeLabel=node('label',undefined,'evidence-time'),timeCaption=ui('span','영상 시점(초)');
      runLabel.append(runSelect);fileLabel.append(fileSelect);timeLabel.append(timeCaption,time);
      runSelect.append(option(m('실행 선택'),''));
      for(const run of matches)runSelect.append(option(join(m(testLabel(run.test_type)),' · ',
        conditionText(run),' · ',m('시드 {seed}',{seed:run.seed}),' · ',run.run_id.slice(0,8)),run.run_id));
      runSelect.value=point.run_id||'';
      time.type='number';time.min='0';time.max='86400';time.step='any';
      const find=button('시점 찾기',()=>{
        const {run,artifact}=selected();
        if(!artifact||!session.checkWriter(writer))return;
        const {dialog,body}=openDialog('시점 찾기','shared-scene');
        const player=mediaPanel({...run,artifacts:[artifact]},{artifact_id:artifact.artifact_id,seconds:time.valueAsNumber});
        const video=player.querySelector('video');
        if(!video){body.append(player);return;}
        const use=button('현재 영상 시점 사용',()=>{
          if(!form.isConnected||!row.isConnected||!session.checkWriter(writer)||selected().artifact!==artifact)return;
          time.value=Math.round(video.currentTime*1000)/1000;
          remember(true);dialog.close();time.focus();
        });
        use.disabled=video.readyState<1;
        video.addEventListener('loadedmetadata',()=>{use.disabled=false;});
        body.append(player,use);
      });
      function selected(){
        const run=matches.find(candidate=>candidate.run_id===runSelect.value);
        return {run,artifact:run?.artifacts.find(file=>file.artifact_id===fileSelect.value)};
      }
      function syncTime(seconds=''){
        const {run,artifact}=selected(),channel=artifact&&reasonEvidenceChannel(run,artifact);
        setText(timeCaption,m(channel==='video'?'영상 시점(초)':'시뮬레이션 시점(초)'));
        time.disabled=!channel;timeLabel.hidden=!channel;time.value=channel?seconds:'';
        find.hidden=channel!=='video';
      }
      function syncFiles(id='',seconds=''){
        const run=selected().run;
        fileSelect.replaceChildren(option(m('파일 선택'),''));
        for(const file of run?.artifacts||[])fileSelect.append(option(file.filename,file.artifact_id));
        fileSelect.value=id;fileSelect.disabled=!run;fileSelect.required=Boolean(run);
        syncTime(seconds);
      }
      runSelect.addEventListener('change',()=>syncFiles());
      fileSelect.addEventListener('change',()=>syncTime());
      const remove=button('근거 연결 제거',()=>{
        rows.splice(rows.indexOf(read),1);row.remove();remember(true);addButton.focus();
      });
      const read=()=>({reason,run_id:runSelect.value,artifact_id:fileSelect.value,
        seconds:time.disabled||time.value===''?null:time.valueAsNumber});
      syncFiles(point.artifact_id,point.seconds??'');
      rows.push(read);row.append(runLabel,fileLabel,timeLabel,find,remove);
      group.insertBefore(row,addButton);
      if(focus)runSelect.focus();
    }
    const addButton=button('근거 추가',()=>add({},true));
    group.append(addButton);
    addButton.disabled=!matches.length;
    for(const point of draft.reason_evidence||[])if(point.reason===reason)add(point);
    return {reason,card,main,promote,scenes,group,rows,add,shown:''};
  });
  const evidence=node('details',undefined,'evidence');
  evidence.hidden=!(draft.evidence_ids||[]).length;
  // Only the runs of the chosen condition reasons are offered as evidence.
  const evidenceTitle=ui('summary','회차 근거 선택'),evidenceEmpty=ui('p','사유로 고른 검사 조건의 실행이 여기에 나옵니다.','hint');
  evidence.append(evidenceTitle,evidenceEmpty);
  for(const run of assignment.runs){
    const link=ui('a',join(m(testLabel(run.test_type)),' · ',conditionText(run),' · ',m('시드 {seed}',{seed:run.seed})));
    link.href='#'+run.run_id;
    link.onclick=event=>{event.preventDefault();showRun(run.run_id);};
    const scope=node('div',undefined,'personal-evidence-run');scope.dataset.reason=conditionReason(run);
    scope.append(link,ui('small',join(m('공통규약 해시'),' ',run.common_hash??m('미기록'))));
    for(const artifact of run.artifacts){
      const label=node('label'),check=node('input');
      check.type='checkbox';check.name='evidence';check.value=artifact.artifact_id;
      check.checked=(draft.evidence_ids||[]).includes(artifact.artifact_id);
      label.append(check,userText('span',artifact.filename));scope.append(label);
      const channel=reasonEvidenceChannel(run,artifact);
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
            const player=mediaPanel({...run,artifacts:[artifact]},{artifact_id:artifact.artifact_id,seconds:time.valueAsNumber});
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
  const text=m(current?'평가 정정':'평가 제출');
  const submit=ui('button',text,'primary'),state=ui('p',dirtyRuns.has(key)?'미저장':'','draft-state dirty');
  submit.type='submit';
  chosen.append(ui('h4','고른 사유'),noChoice);
  const [radios,box,...memo]=fields.nodes;
  const guide=node('details',undefined,'review-guide');
  guide.append(ui('summary','평가 기준'));
  for(const rubric of assignment.rubrics)guide.append(ui('strong',rubric.name),ui('p',rubric.criterion,'hint'));
  body.append(guide,radios,box,chosen,...memo,executionInfo,evidence);
  appendPersonalHistory(body,earlier,'내 이전 평가',assignment.runs);
  const actions=node('div',undefined,'personal-review-actions');
  state.setAttribute('role','status');
  actions.append(state,submit);
  const next=ui('button','제출 후 다음 미평가로','primary');
  next.type='submit';
  if(nextPendingReview(myQueue.rounds.find(r=>r.round_id===assignment.round_id),variantId)){
    submit.className='save-only';actions.append(next);
  }
  body.append(publicationPanel(variantId,assignment.round_id,writer));
  form.append(body,actions);

  function remember(dirty=false){
    if(writer!==session.writer)return;
    const verdict=fields.sync(),scopes=[...evidence.querySelectorAll('.personal-evidence-run')];
    scopes.forEach(scope=>{scope.hidden=!verdict.reasons.includes(scope.dataset.reason)&&
      !scope.querySelector('[name=evidence]:checked');});
    verdict.reasons=order=orderReasons(order,verdict.reasons);
    const reasonEvidence=selectedReasonEvidence(verdict.reasons,picks.flatMap(({rows})=>rows.map(read=>read())));
    noChoice.hidden=order.length>0;
    for(const pick of picks){
      const at=order.indexOf(pick.reason);
      pick.group.disabled=at<0;
      if(at<0){pick.card.remove();continue;}
      pick.main.hidden=at>0;pick.promote.hidden=at===0;
      const links=reasonEvidence.filter(link=>link.reason===pick.reason),next=JSON.stringify(links);
      if(pick.shown===next)continue;   // redrawing would reload the thumbnails
      pick.shown=next;
      pick.scenes.replaceChildren(...(links.length?links.map(sceneLine):[ui('p','근거 장면 없음 · 그대로 제출할 수 있습니다','hint')]));
    }
    const cards=order.map(reason=>picks.find(pick=>pick.reason===reason).card);
    if(cards.some((card,index)=>chosen.children[index+2]!==card))chosen.append(...cards);
    const shown=':not([hidden]) > ';evidenceEmpty.hidden=scopes.some(scope=>!scope.hidden);
    const value={...verdict,round_id:assignment.round_id,supersedes_review_id:base,
      evidence_ids:[...evidence.querySelectorAll(shown+'label > [name=evidence]:checked')].map(input=>input.value),
      evidence_points:[...evidence.querySelectorAll(shown+'label > [name=evidence-time]:enabled')].filter(input=>input.value!=='')
        .map(input=>({artifact_id:input.dataset.artifact,seconds:input.valueAsNumber})),
      reason_evidence:reasonEvidence};
    setText(evidenceTitle,value.evidence_ids.length?m('회차 근거 선택 · {count}개 선택',{count:value.evidence_ids.length}):m('회차 근거 선택'));
    if(dirty){personalDrafts.set(key,value);dirtyRuns.add(key);setText(state,m('미저장'));}
    return value;
  }
  function sceneLine(link){
    const run=assignment.runs.find(candidate=>candidate.run_id===link.run_id),artifact=run?.artifacts.find(file=>file.artifact_id===link.artifact_id);
    const line=node('div',undefined,'personal-scene');
    if(!artifact)return line;
    const clip=artifact.artifact_type==='video';
    if(clip&&link.seconds!==null){
      const thumb=node('video');thumb.muted=true;thumb.preload='metadata';thumb.tabIndex=-1;thumb.setAttribute('aria-hidden','true');
      thumb.src='/api/artifacts/'+artifact.artifact_id+'#t='+link.seconds;line.append(thumb);
    }
    line.append(ui('span',join(m(testLabel(run.test_type)),' · ',conditionText(run),' · ',artifact.filename,' · ',
      link.seconds===null?m('시점 미기록'):m(clip?'영상 {seconds}초':'시뮬레이션 {seconds}초',{seconds:link.seconds}))));
    return line;
  }
  // Called from the player: choose the rubric and link the paused scene in one step.
  form.addScene=(reason,point)=>{
    if(writer!==session.writer||!form.isConnected)return false;
    const pick=picks.find(candidate=>candidate.reason===reason),links=pick.rows.map(read=>read());
    if(remember().reason_evidence.length>=20){notice('근거는 20개까지 선택할 수 있습니다.',true);return false;}
    checkbox(reason).checked=true;
    if(!links.some(link=>link.artifact_id===point.artifact_id&&link.seconds===point.seconds))pick.add(point);
    remember(true);pick.card.scrollIntoView?.({block:'nearest'});return true;
  };
  form.addEventListener('invalid',event=>{
    const details=event.target.closest('details');
    if(details)details.open=true;
  },true);
  form.addEventListener('input',()=>remember(true));
  form.addEventListener('change',()=>remember(true));
  remember();
  form.onsubmit=async event=>{
    event.preventDefault();
    if(writer!==session.writer||submit.disabled||!form.isConnected)return;
    const value=remember();
    form.querySelectorAll('[data-codepoint-limit]').forEach(validateText);
    if(!form.reportValidity())return;
    if(value.evidence_ids.length>20||value.reason_evidence.length>20){notice('근거는 20개까지 선택할 수 있습니다.',true);return;}
    if(new Set(value.reason_evidence.map(link=>JSON.stringify(link))).size!==value.reason_evidence.length){
      notice('같은 사유에 같은 근거를 두 번 연결할 수 없습니다.',true);return;
    }
    submit.disabled=true;setText(submit,m('저장 중…'));
    try{
      next.disabled=true;
      const saved=await session.save(writer,'/api/variants/'+variantId+'/personal-review',value);
      if(!saved||!session.checkWriter(writer))return;
      personalDrafts.delete(key);dirtyRuns.delete(key);
      notice('내 평가를 저장했습니다.');
      const updated=await refreshMyReviews(undefined,true);
      if(!form.isConnected||writer!==session.writer)return;
      const round=myQueue.rounds.find(r=>r.round_id===assignment.round_id);
      const target=updated&&event.submitter===next&&nextPendingReview(round,variantId);
      if(target){
        myRoundId=round.round_id;myFilter='pending';setView('mine');
        await openAsset(target);$('#detail').focus();
      }else if(active)await showRun(active);
      else await showAsset(variantId);
    }catch(error){
      saveFailure(error,form,()=>{personalDrafts.delete(key);dirtyRuns.delete(key);showAsset(variantId);});
    }finally{submit.disabled=false;next.disabled=false;setText(submit,text);}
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
    for(const point of entry.reason_evidence||[]){
      const run=runs.find(candidate=>candidate.run_id===point.run_id);
      const artifact=run?.artifacts.find(file=>file.artifact_id===point.artifact_id);
      if(!artifact)continue;
      const text=join(()=>reasonLabel(point.reason),' · ',m(testLabel(run.test_type)),' · ',
        conditionText(run),' · ',artifact.filename,point.seconds==null?'':join(' · ',
          m(artifact.artifact_type==='video'?'영상 {seconds}초':'시뮬레이션 {seconds}초',{seconds:point.seconds})));
      item.append(ui('p',text,'hint'));
    }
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
  if(details.reasons?.length)h.append(node('p',reasonText(details.reasons,false),'history-reasons'));if(details.memo)h.append(userText('p',details.memo));
  const context=node('small');context.append(node('span',m('실행 판정 {count}건 참고',{count:(details.run_judgment_ids||[]).length})),document.createTextNode(' · '),node('span',date(j.reviewed_at)));
  for(const point of details.scenes||[])h.append(assetSceneLink(point));
  h.append(context);return h;
}
function assetSceneLink(point){
  const run=allRuns.find(r=>r.run_id===point.run_id);
  const label=run?join(m(testLabel(run.test_type)),' · ',conditionText(run),' · ',m('시드 {seed}',{seed:run.seed})):point.run_id;
  const filename=point.filename||point.artifact_id.slice(0,8);
  const clip=filename==='clip_visual.mp4'?m(replayLabels[run?.replay_kind]||'외형 보기'):filename==='clip_collision.mp4'?m('충돌 형상'):filename;
  return button(join(label,' · ',clip,' · ',m('영상 {seconds}초',{seconds:point.seconds})),
    ()=>showRun(point.run_id,{...point,channel:'video'}),'text-button');
}
// One judgment per asset file: the latest saved row is the asset's judgment.
function assetForm(d){
  const writer=session.writer,{summary:s,history}=d.asset_review,key='asset:'+d.variant_id,form=node('form',undefined,'verdict-card asset-card');
  // Asset assessments share one latest row, including when the pilot is off.
  const prefill=writer && s.judgment_id && s.details?.kind!=='team_decision' && (!writer.reviewer_id || writer.reviewer_id===s.reviewer_id);
  const draft=assetDrafts.get(d.variant_id)||(prefill?{outcome:s.outcome,reasons:s.details?.reasons||[],memo:s.details?.memo||'',scenes:s.details?.scenes||[]}:{});
  const heading=node('div',undefined,'form-heading'),state=ui('span',dirtyRuns.has(key)?'미저장':'','draft-state'+(dirtyRuns.has(key)?' dirty':''));heading.append(ui('h3',s.judgment_id?'에셋 판정 수정':'에셋 판정'),state);
  const scope=node('p',undefined,'hint');scope.append(userText('bdi',()=>displayName(s.asset)),document.createTextNode(' · '),node('span',m(versionText(s.asset_version))));
  form.append(heading,scope);
  function appendHistory(parent=form){
    if(history.length){const older=node('details',undefined,'evidence');older.append(ui('summary',m('판정 이력 {count}',{count:history.length})));history.forEach(j=>older.append(assetJudgmentItem(j)));parent.append(older);}
  }
  if(!writer){browsing(form);appendHistory();return form;}
  if(writer.reviewer_id)form.autocomplete='off';
  const {label:reviewerLabel,input:reviewer}=reviewerField(writer,draft);
  const fields=verdictFields(form,{outcome:draft.outcome,reasons:draft.reasons||[],memo:draft.memo||'',memoName:'memo',
    runs:d.runs,options:reasonOptions(d.runs||[],draft.reasons||[])});
  const saveLabel=writer.name?m('{reviewer} · 에셋 판정 저장',{reviewer:writer.name}):m('에셋 판정 저장');
  const submit=ui('button',saveLabel,'primary');submit.type='submit';
  const scenes=[...(draft.scenes||[])],evidence=node('div',undefined,'asset-scenes');
  function renderScenes(){
    evidence.replaceChildren();
    if(!scenes.length)return;
    evidence.append(ui('h4','근거 장면'));
    scenes.forEach((point,i)=>{
      const row=node('div',undefined,'asset-scene');
      const remove=button('×',()=>{
        scenes.splice(i,1);renderScenes();remember(true);
      },'text-button');
      for(const key of ['title','aria-label'])attribute(remove,key,m('근거 연결 제거'));
      row.append(assetSceneLink(point),remove);
      evidence.append(row);
    });
  }
  form.addScene=(_,point)=>{
    if(writer!==session.writer||!form.isConnected||submit.disabled)return false;
    if(scenes.some(p=>p.artifact_id===point.artifact_id&&p.seconds===point.seconds)){
      notice('이미 첨부한 장면입니다.');return false;
    }
    if(scenes.length>=20){notice('근거는 20개까지 선택할 수 있습니다.',true);return false;}
    scenes.push(point);renderScenes();remember(true);
    evidence.scrollIntoView({block:'nearest'});notice('에셋 판정에 장면을 첨부했습니다.');return true;
  };
  renderScenes();
  const actions=node('div',undefined,'asset-review-actions');
  actions.append(submit);
  const body=node('div',undefined,'review-fields');
  body.append(reviewerLabel,...fields.nodes,evidence,ui('p','최신 판정이 에셋 판정이 되고, 이전 판정은 이력으로 남습니다.','save-context'));
  appendHistory(body);form.append(body,actions);
  const latest=revisionBase(writer,draft,'latest_judgment_id',s.judgment_id);
  const remember=(dirty=false)=>{
    if(writer!==session.writer)return;
    const value={reviewer:reviewer.value,...fields.sync(),scenes:[...scenes],latest_judgment_id:latest};
    if(dirty || !writer.reviewer_id)assetDrafts.set(d.variant_id,value);
    if(dirty){dirtyRuns.add(key);setText(state,m('미저장'));state.classList.add('dirty');}
    return value;
  };
  form.addEventListener('input',()=>remember(true));form.addEventListener('change',()=>remember(true));remember();
  form.onsubmit=async e=>{
    e.preventDefault();if(writer!==session.writer||submit.disabled||protectedVariants.has(d.variant_id))return;
    const value=remember();form.querySelectorAll('[data-codepoint-limit]').forEach(validateText);if(!form.reportValidity())return;submit.disabled=true;setText(submit,m('저장 중…'));
    try{
      const links=value.scenes.map(({run_id,artifact_id,seconds})=>({run_id,artifact_id,seconds}));
      const saved=await session.save(writer,'/api/variants/'+d.variant_id+'/judgments',{...value,scenes:links});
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
$('#namespace').onchange=()=>{renderStats();renderList();};
$('.imports').addEventListener('toggle',()=>{if($('.imports').open)renderImports().catch(e=>notice(e.message,true));});
$('#search').oninput=filterList;$('#clear-filters').onclick=clearFilters;
$('#refresh').onclick=refreshCurrentView;
$('#asset-queue').addEventListener('click',e=>{const b=e.target.closest('[data-asset-queue]');if(b)setAssetQueue(b.dataset.assetQueue);});
$('#view-switch').addEventListener('click',event=>{
  const button=event.target.closest('[data-view]');
  if(!button||button.disabled)return;
  const wasShared=view==='shared';
  if(button.dataset.view==='shared'){enterSharedView();return;}
  setView(button.dataset.view);
  if(view==='mine')syncMySelection();
  else if(wasShared||!indexReady)refresh();
});
$('#my-review-round').onchange=event=>{
  myRoundId=event.target.value;renderMyReviews();syncMySelection();
};
$('#my-review-state').onchange=event=>{myFilter=event.target.value;renderMyReviews();};
$('#shared-sort').onchange=event=>{sharedSort=event.target.value;refreshSharedPage(0);};
$('#shared-decision').onchange=event=>{sharedDecision=event.target.value;refreshSharedPage(0);};
$('#shared-search').oninput=event=>{
  clearTimeout(sharedSearchTimer);
  sharedSearchTimer=setTimeout(()=>{const value=event.target.value.trim();if(value!==sharedSearch){sharedSearch=value;refreshSharedPage(0);}},300);
};
// Drag the list edge to change its width; the width is kept per browser. Double-click resets it.
const totals=$('.totals');
document.addEventListener('pointerdown',event=>{
  if(totals.open&&!totals.contains(event.target))totals.open=false;
});
totals.addEventListener('keydown',event=>{
  if(event.key==='Escape'){totals.open=false;totals.querySelector('summary').focus();}
});
const listToggle=button('목록 접기',null,'pane-toggle');
$('.overview h1').append(listToggle);
$('.run-sidebar').id='review-list';
listToggle.setAttribute('aria-controls','review-list');
pane({root:$('.workspace'),side:$('.run-sidebar'),handle:$('#list-resizer'),toggle:listToggle,
  key:'list',min:184,maximum:w=>Math.min(w*.45,w-680),opened:'목록 접기',closed:'목록 펼치기'});

function layoutDetail(columns,side,head,raw){
  const heading=head.querySelector('h2');
  heading.title=raw;
  heading.dataset.assetName=raw;
  const edit=button('별칭',()=>editName(raw,refreshAliases),'alias-button');
  heading.after(edit);
  if(!side)return;
  const toggle=button('평가 접기',null,'pane-toggle');
  const handle=node('div',undefined,'review-resizer');
  handle.tabIndex=0;handle.setAttribute('role','separator');handle.setAttribute('aria-orientation','vertical');
  attribute(handle,'aria-label',m('평가 너비 조절'));
  attribute(handle,'title',m('끌어서 평가 너비 조절 · 두 번 누르면 기본 너비'));
  columns.append(handle);side.id='review-pane';toggle.setAttribute('aria-controls',side.id);
  const actions=head.querySelector('.detail-actions')||node('div',undefined,'detail-actions');
  actions.append(toggle);head.append(actions);
  const stop=pane({root:columns,side,handle,toggle,key:'review',right:true,min:260,
    maximum:w=>Math.min(w*.52,w-370),opened:'평가 접기',closed:'평가 펼치기'});
  const cleanup=new MutationObserver(()=>{
    if(!columns.isConnected){stop();cleanup.disconnect();}
  });
  cleanup.observe($('#detail'),{childList:true});
}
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
  clearSharedEvidence();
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
  else if(view==='mine')syncMySelection();
  else refresh();
});
function refreshOpenReview() {
  refreshVisibility();
  sharedEvidence?.revalidate();
}
window.addEventListener('focus',refreshOpenReview);
document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='visible')refreshOpenReview();});
setInterval(()=>{if(document.visibilityState==='visible')refreshOpenReview();},30_000);
// The public index does not depend on a reviewer. Do not prefetch it for a private queue or scene.
const routeView=new URL(location.href).searchParams.get('view');
let restoring=false;
try{restoring=!!sessionStorage.getItem(queueViewKey);}catch{/* storage disabled */}
const firstIndex=location.pathname==='/'&&!pendingScene&&!restoring&&!['mine','shared'].includes(routeView)
  ?request('/api/asset-index'+(active?'?run_id='+encodeURIComponent(active):'')).catch(()=>null):null;
try{await session.open();}catch(error){notice(error.message,true);}
renderReviewer(!session.writer);
showReviewAccess();
let queuePreference;
try{queuePreference=takeMyReviewPreference(sessionStorage,queueViewKey,session.writer);}catch{/* Optional preference. */}
const accessReady=refreshMyReviews(pendingScene?undefined:queuePreference,true);
// Explicit links and restored queues decide which view takes precedence.
const initialView=!active&&!activeAsset&&!pendingScene&&new URL(location.href).searchParams.get('view');
if(pendingScene||queuePreference||['mine','shared'].includes(initialView))await accessReady;
if(initialView==='shared'&&sharedAvailable)enterSharedView();
else if(!active&&!activeAsset&&!pendingScene&&(initialView==='mine'||queuePreference)&&myQueue.rounds.length){
  setView('mine');syncMySelection();
}else if(view!=='shared')refresh(firstIndex);
window.addEventListener('hashchange',()=>{
  if(view!=='assets')return;
  const match=/^#(asset-)?([0-9a-f-]{36})$/i.exec(location.hash);
  if(!match)return;
  if(match[1])showAsset(match[2]);
  else showRun(match[2]);
});
