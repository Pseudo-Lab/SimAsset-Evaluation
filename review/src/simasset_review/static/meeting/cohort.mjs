import {displayName} from '../review-layout.mjs';
import {metrics} from '../cases/labels.mjs';

const names = {
  ...metrics, success:['파지 성공','Grasp success'], bounce_height_mm:['반발 높이','Bounce height'],
  drift:['드리프트','Drift'], slip_ratio:['미끄럼 비율','Slip ratio'], slide_mm:['미끄러진 거리','Slide distance'],
  amplitude:['진폭','Amplitude'], settle_time_s:['정지 시간','Settling time'], probe_depth:['안착 진입 깊이','Probe depth'],
  probe_floor_gap:['바닥 간격','Floor gap'], grip_force_n:['파지력','Grip force'],travel_m:['이동 거리','Travel distance'],
  peak_pen_pct_diag:['대각선 대비 최대 관통','Relative penetration'],n_impacts:['충돌 횟수','Impact count'],
  momentum_drift_pct:['운동량 변화','Momentum drift'],energy_increase_pct:['에너지 증가','Energy increase'],
  grasp_width_mm:['파지 너비','Grasp width'], max_tilt_on_ramp_deg:['최대 기울기','Max tilt']
};
const defaults = {drop:'peak_pen',pick:'lift_slip_mm',settle:'jitter',incline:'mode_match',probe:'probe_depth_ratio',spin:'axis_dev_max_deg'};
const topics={'관통':'peak_pen','질량':'mass_kg','떨림':'jitter','회전':'axis_dev_max_deg','홈 검사':'probe_depth_ratio',
  '미끄러짐':'lift_slip_mm','접촉':'peak_pen'};
const en=()=>document.documentElement.lang==='en';
const text=(ko,eng)=>en()?eng:ko;
const num=n=>n==null?'—':String(Number(n.toPrecision(7)));
function cellStatus(cell,unit) {
  if(cell?.status!=='ok')return cell?.status||'missing';
  if(cell.unit!==unit)return 'unit_mismatch';
  return Number.isFinite(cell.value) && (unit!=='bool'||[0,1].includes(cell.value))?'ok':'invalid';
}
export function summarize(data,axis,key){
  const unit=data.metrics.find(m=>m.metric_name===key)?.unit;
  const rows=data[axis], values=[], omitted={};
  let current=null;
  for(const row of rows){
    const cell=row.metrics[key];
    const reason=cellStatus(cell,unit);
    if(reason==='ok'){
      values.push(cell.value);
      if(row.run_id===data.run_id)current=cell.value;
    }else{
      omitted[reason]=(omitted[reason]||0)+1;
    }
  }
  values.sort((a,b)=>a-b);
  const n=values.length;
  const median=n && unit!=='bool' ? (values[(n-1)>>1]+values[n>>1])/2 : null;
  return {values,current,median,omitted,unit,all:rows.length};
}
function strip({values,current,unit}){
  const el=document.createElement('div');
  el.className='distribution';
  const first=values[0],last=values.at(-1);
  if(unit==='bool'){
    const yes=values.filter(v=>v===1).length;
    el.textContent=text('예','Yes')+' '+yes+'  /  '+text('아니요','No')+' '+(values.length-yes);
    return el;
  }
  const pos=v=>first===last?50:100*(v-first)/(last-first);
  const band=document.createElement('div');
  for(const v of values){
    const tick=document.createElement('i');
    tick.style.left=pos(v)+'%';
    tick.title=num(v);
    band.append(tick);
  }
  if(current!==null){
    const dot=document.createElement('b');
    dot.style.left=pos(current)+'%';
    dot.title=text('현재 ','Current ')+num(current);
    band.append(dot);
  }
  el.append(num(first),band,num(last));
  return el;
}
const reasons={skipped:['대상 제외','Skipped'],invalid:['유효하지 않음','Invalid'],missing:['미산출','Missing'],
  error:['실행 오류','Error'],unit_mismatch:['단위 불일치','Unit mismatch'],ambiguous:['중복','Ambiguous']};

export function mountCohort(host,data){
  host.replaceChildren();
  if(!data.scope.complete||!data.metrics.length){
    host.textContent=text('비교 조건 또는 수치 지표가 부족합니다.','Insufficient comparison metadata or metrics.');
    return;
  }
  const tabs=document.createElement('div'), body=document.createElement('div'), select=document.createElement('select');
  const titles=['assets','seeds'], buttons=[];
  const labels=[text('동일 조건','Same seed'),text('반복','Seeds')];
  const kind=data.scope.test_type;
  let axis='assets',linked;
  tabs.className='cohort-head';
  for(const [i,k] of titles.entries()){
    const btn=document.createElement('button');
    btn.textContent=labels[i]+' '+new Set(data[k].map(r=>k==='assets'?r.variant_id:r.seed)).size+text(i?'회':'종','');
    btn.onclick=()=>{axis=k;draw();};
    tabs.append(btn);buttons.push(btn);
  }
  select.setAttribute('aria-label',text('비교 지표','Comparison metric'));
  const has=k=>data.metrics.some(m=>m.metric_name===k)&&data.assets.some(r=>r.metrics[k]?.status==='ok');
  for(const {metric_name:k,unit} of data.metrics){
    select.add(new Option((names[k]?.[en()?1:0]||k)+(unit&&unit!=='bool'?' ('+unit+')':''),k));
  }
  const preferred=[defaults[kind],kind==='pick'?'success':null,'mass_kg'].find(has);
  if(preferred)select.value=preferred;
  select.onchange=draw;
  const fold=document.createElement('button');
  fold.onclick=()=>{
    body.hidden=!body.hidden;
    fold.setAttribute('aria-expanded',String(!body.hidden));
    fold.textContent=body.hidden?text('펼치기','Expand'):text('접기','Collapse');
  };
  fold.textContent=text('접기','Collapse');
  fold.setAttribute('aria-expanded','true');
  tabs.append(select,fold);
  host.append(tabs,body);
  function draw(){
    const stats=summarize(data,axis,select.value);
    buttons.forEach((b,i)=>b.setAttribute('aria-pressed',String(titles[i]===axis)));
    const {values,current,median,unit,omitted,all}=stats;
    const status=document.createElement('span');
    status.textContent=text('유효 ','Valid ')+values.length+'/'+all;
    status.title=text('전체 실행 중 유효 측정값 수','Valid samples across runs');
    const line=document.createElement('div');
    line.className='cohort-line';
    const read=v=>v===null?text('값 없음','N/A'):unit==='bool'?(v?text('예','Yes'):text('아니요','No')):num(v);
    if(values.length){
      const statsLabel=document.createElement('strong');
      statsLabel.textContent=text('현재 ','Current ')+read(current)+(median==null?'':text(' · 중앙값 ',' · Median ')+read(median));
      line.append(strip(stats),statsLabel);
    }
    line.append(status);
    const missing=Object.entries(omitted).map(([k,n])=>(reasons[k]?.[en()?1:0]||k)+' '+n);
    if(missing.length)line.append(missing.join(' · '));
    body.replaceChildren(line);
    const s=data.scope;
    const detail=document.createElement('details');
    const summary=document.createElement('summary');
    summary.textContent=text('비교 범위와 개별 값','Scope and values');
    const context=document.createElement('p');
    const unsettled=data[axis].filter(row=>row.source_status==='unsettled').length;
    const note=document.createElement('p');
    note.textContent=text('미정지 '+unsettled+'건 · 유효값은 포함합니다. 분포는 판정 기준이 아닙니다.',
      unsettled+' unsettled runs. Valid readings included. This distribution is not a pass threshold.');
    context.textContent=[s.test_type,s.condition,axis==='assets'?'seed '+s.seed:text('같은 에셋','Same asset'),s.engine,s.engine_version,s.protocol_version,s.common_version,s.common_hash,s.source_namespace].filter(Boolean).join(' · ');
    detail.append(summary,context,note);
    for(const row of data[axis]){
      const cell=row.metrics[select.value],p=document.createElement('p');
      const status=cellStatus(cell,unit);
      const title=axis==='assets'?displayName(row.asset):text('시드 ','Seed ')+(row.seed??'—');
      p.title=row.asset;
      p.textContent=title+'  ·  '+(status==='ok'?read(cell.value):reasons[status]?.[en()?1:0]||'—');
      if(row.source_status==='unsettled')p.append(text(' · 미정지',' · Unsettled'));
      if(row.run_id===data.run_id)p.className='current';
      detail.append(p);
    }
    body.append(detail);
  }
  draw();
  return key=>{
    if(key===linked)return;
    linked=key;
    const metric=key==='미끄러짐'&&kind!=='pick'?(kind==='drop'?'slide_mm':'slip_ratio'):topics[key]||defaults[key];
    const next=has(metric)?metric:preferred;
    if(next){select.value=next;draw();}
  };
}
