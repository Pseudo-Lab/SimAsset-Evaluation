import {testLabel,conditionLabel} from './view-model.mjs';
import {m,setText} from './i18n.mjs';

const labels={hit:['관심 항목','inconclusive'],video:['영상 확인',''],clear:['기준 이내','pass'],not_run:['결과 없음',''],incomplete:['자료 부족','']};
const outcomes={pass:'통과',fail:'불통과',inconclusive:'보류'};

function node(tag,text,cls){
  const element=document.createElement(tag);
  if(text!==undefined)setText(element,text);
  if(cls)element.className=cls;
  return element;
}
const short=value=>String(Number(value.toPrecision(3)));

// "빗면 검사 · 기본 자세, 90° 돌려 놓기: 제한 시간 안에 멈춘 기록 없음" — the wording comes from the rubric file.
export function findingLines(findings) {
  const groups=new Map();
  for(const item of findings){
    const value=['>','<'].includes(item.op)?` ${short(item.value)} ${item.unit}`:'';
    const limit=value?m(item.op==='>'?' (관심 기준 {limit} {unit} 초과)':' (관심 기준 {limit} {unit} 미만)',{limit:item.limit,unit:item.unit}):'';
    const key=JSON.stringify([item.test_type,item.label,item.value,item.unit,item.op,item.limit]);
    if(!groups.has(key))groups.set(key,{...item,value,limit,conditions:new Set()});
    groups.get(key).conditions.add(item.condition||null);
  }
  return [...groups.values()].map(({test_type,label,value,limit,conditions})=>()=>[
    m(testLabel(test_type))(),' · ',[...conditions].map(condition=>m(conditionLabel(condition))()).join(', '),
    ': ',m(label)(),value,limit&&limit()].join(''));
}

const incomplete=rubric=>rubric.coverage?.some(c=>c.valid<c.applicable);
const displayStatus=rubric=>rubric.status==='not_run'&&incomplete(rubric)?'incomplete':rubric.status;
function rubricRow(rubric,openRun){
  const [label,style]=labels[displayStatus(rubric)],row=node('div',undefined,'rubric-check'),text=node('div');
  const lines=findingLines(rubric.findings);
  if(lines.length)for(const line of lines)text.append(node('p',line));
  else if(!incomplete(rubric))text.append(node('p',m(rubric.criterion)));
  for(const counts of rubric.coverage??[]){
    if(!counts.planned)continue;
    text.append(node('p',m(counts.metric==='settle_time_s'
      ?'정지 여부 · 예정 {planned}건 · 대상 {applicable}건 · 유효 {valid}건'
      :'집기 결과 · 예정 {planned}건 · 대상 {applicable}건 · 유효 {valid}건',counts)));
  }
  row.append(node('span',m(label),'badge '+style),node('strong',m(rubric.name)),text);
  if(incomplete(rubric))text.append(node('p',m('자료 부족으로 일부 실행을 확인할 수 없습니다.')));
  if(rubric.status==='hit'){
    const runs=new Map(rubric.findings.map(item=>[item.run_id,item]));
    const links=node('div',undefined,'rubric-runs');
    for(const [id,item] of runs){
      const caption=runs.size===1 ? m('근거 실행 보기') : m('{test} · {condition} · 시드 {seed} 보기',{
        test:m(testLabel(item.test_type)),condition:m(conditionLabel(item.condition)),seed:item.seed??'?',
      });
      const open=node('button',caption);
      open.type='button';
      open.onclick=()=>openRun(id);
      links.append(open);
    }
    row.append(links);
  }
  return row;
}

function comparison(result,{outcomes:counts={},team}){
  const box=node('div',undefined,'rubric-compare'),human=node('div'),ai=node('div');
  human.append(node('small',m('팀 결론')),node('strong',m(outcomes[team?.outcome]??'미확정')));
  if(team?.rubrics?.length)human.append(node('p',team.rubrics.join(', ')));
  human.append(node('p',m('개인 평가 · 통과 {pass} · 불통과 {fail} · 보류 {inconclusive}',{pass:0,fail:0,inconclusive:0,...counts})));
  box.append(human);
  if(result.ai.status==='off')return box;
  ai.append(node('small',m('AI 의견 · 주된 사유')));
  if(result.ai.status==='ok'){
    ai.append(node('strong',m(result.rubrics.find(rubric=>rubric.rubric_id===result.ai.main_rubric).name)),
      node('p',result.ai.summary),node('p',m('영상에서 볼 점: {text}',{text:result.ai.look_for})));
  }else if(result.ai.status==='key_rejected')ai.append(node('span',m('확인 필요'),'badge inconclusive'),
    node('p',m('OpenAI 키가 만료되었거나 거부되어 AI 의견을 만들지 못했습니다. 운영자에게 새 키를 요청해 주세요. 아래 점검 결과는 그대로 볼 수 있습니다.')));
  else ai.append(node('p',m(result.ai.status==='no_match'
    ?'수치로 찾은 관심 항목이 없어 AI에 보내지 않았습니다.':'AI 의견을 불러오지 못했습니다. 아래 점검 결과는 그대로 볼 수 있습니다.')));
  box.append(ai);return box;
}

export function mountRubricChecks(host,load,{ai=false,outcomes:counts,team,openRun}={}){
  const toggle=document.createElement('button'),body=document.createElement('div');
  toggle.type='button';body.setAttribute('role','status');
  const title=m(ai?'AI 의견 비교':'루브릭별 점검');
  const state=open=>{
    toggle.setAttribute('aria-expanded',String(open));
    setText(toggle,()=>title()+(open?' ▴':' ▾'));body.hidden=!open;
  };
  state(false);
  let pending;
  toggle.onclick=async()=>{
    if(!body.hidden){state(false);pending?.abort();pending=null;return;}
    state(true);
    const task=pending=new AbortController();
    body.replaceChildren(node('p',m('측정값을 살펴보고 있습니다.')));
    try{
      const result=await load(task.signal);
      if(pending!==task||!host.isConnected)return;
      const by=status=>result.rubrics.filter(rubric=>displayStatus(rubric)===status);
      const rows=status=>by(status).map(rubric=>rubricRow(rubric,openRun));
      const video=node('details'),rest=node('details');
      video.append(node('summary',m('영상으로 확인할 루브릭 {count}개',{count:by('video').length})),...rows('video'));
      rest.append(node('summary',m('기준 이내 {clear}개 · 결과 없음 {none}개',{clear:by('clear').length,none:by('not_run').length})),...rows('clear'),...rows('not_run'));
      body.replaceChildren(comparison(result,{outcomes:counts,team}),
        ...(by('hit').length?rows('hit'):[node('p',m('수치로 찾은 관심 항목이 없습니다.'))]),...rows('incomplete'),video,rest);
    }catch{
      if(pending!==task)return;
      body.replaceChildren(node('p',m('점검 결과를 불러오지 못했습니다. 팀 결론은 그대로입니다.')));
    }
  };
  host.append(toggle,node('small',m(ai
    ?'직접 확인해 볼 관심 항목이며 합불 기준이 아닙니다. 열면 관심 항목의 루브릭과 측정값만 OpenAI로 보냅니다.'
    :'저장된 측정값에서 직접 확인해 볼 관심 항목을 찾습니다. 합불 기준이 아닙니다.')),body);
}
