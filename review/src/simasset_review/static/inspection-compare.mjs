import {extraKind} from './extra-review.mjs';
import {executionSettings,keyMetrics} from './view-model.mjs';
import {conditionCaption} from './execution-labels.mjs';
import {t,setText} from './i18n.mjs';
import {mountPairedPlayback} from './paired-playback.mjs';

const purposes={
  joint:['부품 간 충돌 설정에 따라 관절이 어디까지 움직이는지 확인합니다.','Check how far the joint moves with each collision setting.'],
  settle:['놓은 뒤 움직임과 회전이 잦아드는지 확인합니다.','Check whether movement and rotation settle after release.'],
  drop:['떨어뜨린 뒤 튀어 오름과 바닥 접촉, 정지 상태를 확인합니다.','Inspect rebound, floor contact and settling after a drop.'],
  incline:['빗면에서 미끄러짐, 구름, 넘어짐을 구분합니다.','Distinguish sliding, rolling and tipping on the slope.'],
  spin:['회전 중 처음 축에서 얼마나 벗어나는지 확인합니다.','Check how far the rotation axis deviates from its starting direction.'],
  pick:['집어 옮기는 동안의 접촉과 미끄러짐을 확인합니다.','Inspect contact and slipping during grasp and transport.'],
  probe:['탐침이 홈 안으로 들어가는 깊이와 벽면 접촉을 확인합니다.','Inspect probe depth and contact with the cavity walls.'],
};
const local=(ko,en,lang=globalThis.document?.documentElement.lang)=>lang==='en'?en:ko;
const condition=r=>r.condition??r.config?.condition;
const contact=r=>condition(r)?.endsWith('_contact');
export const comparisonOrder=(a,b)=>a.test_type==='joint'&&contact(a)?[b,a]:[a,b];
const clip=r=>r.artifacts?.find(a=>a.artifact_type==='video'&&a.filename==='clip_visual.mp4'&&a.artifact_id);
export function purpose(run,lang){
  const texts=purposes[run.test_type];
  return texts ? local(...texts,lang) : '';
}
function comparable(r){
  return r.run_id && r.variant_id && r.source_namespace && r.asset_version && r.test_type && condition(r)
    && Number.isInteger(r.seed) && r.engine && r.protocol_version && r.execution_status==='completed'
    && r.source_status!=='diverged';
}
// Only compare different conditions within the current assignment and a single run family.
export function pairOptions(run,rows){
  if(!comparable(run))return [];
  const family=r=>{
    const pinned=r.source_variant_id&&r.engine==='isaac_sim'&&r.engine_variant==='native'&&r.repeat===1&&
      (r.common_hash??r.config?.common_hash)&&r.batch===r.source_namespace;
    const settings=executionSettings(r);
    if(pinned)settings.pop();
    return JSON.stringify([r.variant_id,r.asset_version,pinned?'assigned':r.source_namespace,r.test_type,r.seed,
      r.protocol_version,r.common_hash??r.config?.common_hash??null,extraKind(r),...settings]);
  };
  const ref=family(run);
  return rows.filter(r=>comparable(r)&&r.run_id!==run.run_id&&family(r)===ref&&condition(r)!==condition(run)
    && (run.test_type!=='joint'||condition(r).replace(/_contact$/,'')===condition(run).replace(/_contact$/,'')));
}
export function jointTravel(run){
  const meta=run.raw_meta?.metrics;
  if(run.test_type!=='joint'||!['deg','mm'].includes(meta?.unit))return null;
  const read=key=>{
    const m=run.metrics?.find(v=>v.metric_name===key);
    if(!m?.valid||m.raw_unit!==meta.unit||
      !(typeof m.raw_value==='number'||(typeof m.raw_value==='string'&&m.raw_value.trim())))return null;
    const n=Number(m.raw_value);
    return Number.isFinite(n)?n:null;
  };
  const start=read('start'),goal=read('goal'),final=read('final');
  if([start,goal,final].includes(null))return null;
  return {start,goal,unit:meta.unit,delta:final-start,travel:Math.abs(final-start),target:Math.abs(goal-start)};
}
export function canPair(a,b){
  if(!pairOptions(a,[b]).length||!clip(a)||!clip(b))return false;
  if([a,b].some(r=>[r.config?.condition,r.raw_meta?.condition].some(c=>c!=null&&c!==condition(r))))return false;
  if(a.test_type!=='joint')return true;
  const x=jointTravel(a),y=jointTravel(b);
  return !!(x&&y&&x.unit===y.unit&&x.start===y.start&&x.goal===y.goal&&
    a.config?.joint&&a.config.joint===b.config?.joint&&a.config.side===b.config?.side&&
    [a,b].every(r=>['low','high'].includes(r.config.side)&&r.config.contact===contact(r)&&
      condition(r)===r.config.joint+'_'+r.config.side+(r.config.contact?'_contact':'')));
}
function el(tag,cls,content){
  const node=document.createElement(tag);
  if(cls)node.className=cls;
  if(content!==undefined)setText(node,content);
  return node;
}
const caption=r=>r.test_type==='joint'?t(contact(r)?'충돌 켬':'충돌 기본'):conditionCaption(r);
function value(n,unit){
  if(!Number.isFinite(n))return t('미측정');
  return (n!==0&&Math.abs(n)<.01?n.toPrecision(2):Number(n.toFixed(2)).toLocaleString('en-US'))+(unit==='deg'?'°':unit?' '+unit:'');
}
function track(label,n,unit,limit,cls=''){
  const row=el('div','condition-bar '+cls),meter=el('div','condition-scale'),bar=el('span');
  if(!Number.isFinite(n))meter.classList.add('missing');
  bar.style.width=(limit&&Number.isFinite(n)?Math.abs(n)/limit*100:0)+'%';
  meter.setAttribute('aria-hidden','true');meter.append(bar);
  const name=el('span','condition-name',label);name.title=name.textContent;
  row.append(name,meter,el('b','',value(n,unit)));
  return row;
}
// Standard runs convert SI values through keyMetrics. Extra runs use checked raw units.
export function measuredMetrics(run){
  const si={mm:'m','mm/s':'m/s',deg:'rad','%':'1',kg:'kg',s:'s'};
  return keyMetrics(run).map(metric=>{
    if(extraKind(run)||!metric.unit)return metric;
    const source=run.metrics.find(m=>m.metric_name===metric.key);
    return Number.isFinite(source?.metric_value)&&source.unit===si[metric.unit]&&Number.isFinite(metric.value)
      ?metric:{...metric,value:null,unit:'',reason:'미측정'};
  });
}
export function measurementChart(runs){
  const box=el('section','condition-plot'),head=el('div','condition-plot-head'),body=el('div');
  box.append(head,body);
  if(runs[0].test_type==='joint'){
    const readings=runs.map(jointTravel);
    if(readings.some(r=>!r))return el('p','hint',()=>local('이동량 산출에 필요한 시작 위치, 목표 또는 최종 값이 없습니다.','Start, target or final position is missing.'));
    const {unit,target}=readings[0];
    const limit=Math.max(target,...readings.map(r=>r.travel));
    head.append(el('strong','',()=>unit==='deg'?local('시작 각도에서 회전한 양','Angular displacement'):local('시작 위치에서 이동한 거리','Displacement from start')));
    const difference=readings.length===2?Math.abs(readings[0].travel-readings[1].travel):null;
    if(difference!==null)head.append(el('span','',()=>local('두 설정의 차이 ','Difference ')+value(difference,unit)));
    body.append(track(()=>local('관절 목표','Joint target'),target,unit,limit,'target'));
    for(const [i,r] of runs.entries())body.append(track(()=>caption(r),readings[i].travel,unit,limit));
    const notes=el('p','condition-note',()=>target===0?
      local('시작 위치와 목표가 같습니다. 반대쪽에서 돌아오는 동작은 이 실행으로 확인할 수 없습니다.',
        'Start and target coincide. This run does not test the return motion.'):
      local('목표는 관절에 지정된 위치입니다. 충돌 설정에 따른 차이만으로 에셋 결함을 판단할 수 없습니다.',
        'The target is the specified joint position. A change with collision settings alone does not establish an asset defect.'));
    box.append(notes);
  }else{
    const [a,b]=runs.map(measuredMetrics);
    const pairs=a.map(m=>[m,b.find(n=>n.key===m.key)]).filter(([m,n])=>n&&
      (Number.isFinite(m.value)||Number.isFinite(n.value))&&
      (m.unit||n.unit)&&(!m.unit||!n.unit||m.unit===n.unit));
    if(!pairs.length)return el('p','hint',()=>local('공통으로 표시할 수치가 없습니다.','No shared numeric measurement.'));
    const select=el('select');select.setAttribute('aria-label',local('비교 지표','Compare metric'));
    for(const [m] of pairs)select.append(el('option','',()=>t(m.label)));
    const draw=()=>{
      const pair=pairs[select.selectedIndex],limit=Math.max(...pair.map(m=>Math.abs(m.value??0)));
      body.replaceChildren(...pair.map((m,i)=>track(()=>caption(runs[i]),m.value,m.unit,limit)));
      const signed=pair.some(m=>m.value<0);
      note.textContent=signed?local('막대는 절댓값이며 숫자에 방향을 표시합니다.','Bar length shows magnitude. Values retain their sign.'):'';
    };
    const note=el('p','condition-note');box.append(note);
    select.onchange=draw;head.append(select);draw();
  }
  return box;
}
// Keep the original single-run player for scene selection. The shared clock only addresses video time.
export function mountConditionPair(host,a,b,startTime,openSingle){
  const items=comparisonOrder(a,b);
  const videoHost=el('div'),chart=measurementChart(items);
  host.replaceChildren(videoHost,chart);
  const [left,right]=items.map(r=>({url:'/api/artifacts/'+clip(r).artifact_id,label:caption(r),selected:r===a,fps:clip(r).fps}));
  const cleanup=mountPairedPlayback(videoHost,{left,right,startTime,lang:document.documentElement.lang,
    onSelect:(side,time)=>{const r=items[side==='left'?0:1];openSingle(r.run_id,time,clip(r).artifact_id);}});
  host.append(el('p','condition-note clock',()=>local(
    '영상 경과 시간은 물리 시각과 다를 수 있습니다. 제목을 눌러 그 시점의 근거를 선택하세요.',
    'Elapsed video time may differ from simulation time. Open a clip title to cite its frame.')));
  return cleanup;
}
