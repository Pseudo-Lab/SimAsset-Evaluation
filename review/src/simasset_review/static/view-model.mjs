// Pure presentation rules shared by the browser and regression tests.
import {extraKind,extraMetrics} from './extra-review.mjs';
import {matchesAsset} from './meeting/ui.mjs';
import {searchText} from './unicode.mjs';
export const originLabel = {team_shared:'팀 공유 결과',local_reproduction:'로컬 재현 결과',fixture:'기능 시험 데이터'};
export const outcomes = {pass:'통과',fail:'불통과',inconclusive:'보류'};
// Fail/hold reasons, in the order the API stores them.
export const reasonLabels = {penetration:'관통',stability:'안정성',motion:'운동 모드',cavity:'홈·구멍 보존',pick:'파지·이송'};
export const executionLabel = {completed:'실행 완료',error:'실행 오류',skipped:'대상 아님'};
export const testLabel = value => ({joint:'관절 검사',probe:'홈 검사',incline:'빗면 검사',settle:'가만히 두기',drop:'떨어뜨리기',spin:'스핀 검사',pick:'집어 옮기기'}[value] || value);
export const conditionLabel = value => ({rg6_160:'RG6',rhp12_106:'RHP12',
  decomposed:'볼록 분해',single_hull:'단일 볼록체',ramp45deg:'45° 빗면',
  base:'기본 자세',yaw90:'90° 돌려 놓기',tilt30:'30° 기울여 놓기',
  geom_axis_min:'최소 관성축 회전',geom_axis_mid:'중간 관성축 회전',geom_axis_max:'최대 관성축 회전'}[value] || value || '조건 미기록');
export const versionKey = run => run.asset_version || '__missing__';
export const versionText = (value,n=8) => !value || value==='__missing__' ? '해시 미기록' : value.slice(0,n);
export const engineNames={isaac_sim:'Isaac Sim',mujoco:'MuJoCo','ovphysx-cpu':'PhysX (CPU)'};
export const knownEngine=run=>Object.hasOwn(engineNames,run.engine)?run.engine:null;
export function executionSettings(run) {
  return [knownEngine(run) ?? run.engine,run.engine_version,run.engine_variant,run.repeat,run.physics_dt,run.batch]
    .map(value=>value===undefined || value===null || value===''?null:value);
}
export function format(value,precision=5) {
  if(value===null || value===undefined || (typeof value==='number' && !Number.isFinite(value))) return '—';
  if(typeof value!=='number') return String(value);
  if(value!==0 && Math.abs(value)<.0001) return value.toExponential(2);
  return value.toLocaleString('ko-KR',{maximumSignificantDigits:precision});
}
export function filterRuns(runs,{asset='',test='',version='',origin='',seed='',displayName=()=>'',search='',queue='all'}={}) {
  const query=searchText(search.trim());
  const aliases={joint:'joint test',probe:'cavity test',incline:'incline test',settle:'settle test',drop:'drop test',spin:'spin test',pick:'pick and place · 파지',
    decomposed:'convex decomposition',single_hull:'single convex hull',ramp45deg:'45° incline',
    base:'base pose',yaw90:'rotated 90°',tilt30:'tilted 30°',geom_axis_min:'minimum inertia axis',
    geom_axis_mid:'intermediate inertia axis',geom_axis_max:'maximum inertia axis'};
  return runs.filter(r=>(!asset || r.asset===asset) && (!test || r.test_type===test)
    && (!version || versionKey(r)===version) && (!origin || r.origin===origin) && (seed==='' || String(r.seed)===String(seed))
    && (queue!=='unreviewed' || (!r.judgments_hidden && r.judgments===0)) && (queue!=='error' || r.execution_status==='error')
    && (!query || matchesAsset(r.asset,query,displayName(r.asset)) || searchText([r.asset,displayName(r.asset),r.test_type,testLabel(r.test_type),aliases[r.test_type],r.condition,conditionLabel(r.condition),aliases[r.condition],r.source_run_id,r.run_id,`seed ${r.seed} seed${r.seed} 시드 ${r.seed} 시드${r.seed}`,engineNames[knownEngine(r)],...executionSettings(r)].join(' ')).includes(query)));
}
// Page requests browse the list without changing the selected detail.
export function statsRuns(runs,view,namespace){
  return view==='assets' && namespace ? runs.filter(r=>r.source_namespace===namespace) : runs;
}
export function runListPage(rows,active,requested){
  const size=100,total=Math.ceil(rows.length/size);
  const selected=Math.floor(rows.findIndex(r=>r.run_id===active)/size)+1;
  const page=Math.max(1,Math.min(requested??selected,total));
  return {page,total,selected,items:rows.slice((page-1)*size,page*size)};
}
// #33: when a batch has both Palatial density (`X_sim`) and json-mass (`X_sim_json`) files, only json is reviewed.
export const supersededAsset = (name,names) => name.endsWith('_sim') && names.has(name+'_json');
// One row per asset file (variant). The representative run is seed 0 with a video when there is one.
export function assetRows(runs,judgments=new Map(),{namespace='',queue='target',displayName=()=>'',search=''}={}) {
  const rows=new Map();
  for(const r of runs) {
    if(namespace && r.source_namespace!==namespace) continue;
    let row=rows.get(r.variant_id);
    if(!row) rows.set(r.variant_id,row={variant_id:r.variant_id,asset:r.asset,asset_version:r.asset_version,runs:0,unsettled:0,diverged:0,skipped:0,errors:0,run:r});
    row.runs+=1;row.diverged+=r.source_status==='diverged';row.unsettled+=r.source_status==='unsettled';row.skipped+=r.execution_status==='skipped';row.errors+=r.execution_status==='error';
    const rank=x=>(x.seed===0?0:2)+(x.videos?0:1);
    if(rank(r)<rank(row.run)) row.run=r;
  }
  const names=new Set([...rows.values()].map(r=>r.asset)),query=searchText(search.trim());
  return [...rows.values()].map(r=>{
    const verdict=judgments.get(r.variant_id);
    const team=verdict?.details?.kind==='team_decision';
    const hidden=Boolean(verdict?.judgments_hidden || (!team && r.run.judgments_hidden));
    return {...r,superseded:supersededAsset(r.asset,names),judgments_hidden:hidden,
      judgment:!hidden && verdict?.outcome?verdict:null};
  })
    .filter(r=>(queue==='all' || !r.superseded) && (queue!=='unreviewed' || (!r.judgments_hidden && !r.judgment)) && (!query || matchesAsset(r.asset,query,displayName(r.asset))))
    .sort((a,b)=>a.asset.localeCompare(b.asset) || String(a.asset_version).localeCompare(String(b.asset_version)));
}
export function seriesSegments(points,key) {
  const segments=[]; let current=[];
  for(const p of points) {
    if(Number.isFinite(p.t) && Number.isFinite(p[key])) current.push(p);
    else if(current.length) {segments.push(current);current=[];}
  }
  if(current.length) segments.push(current);
  return segments;
}
export function keyMetrics(run) {
  if(extraKind(run))return extraMetrics(run);
  const keys={
    pick:run.execution_status==='skipped'
      ?[['gripper_max_open_mm','최대 벌림','mm',1000],['grasp_width_mm','물체 파지 폭','mm',1000],['mass_kg','질량','kg',1]]
      :[['success','자동 파지 결과','',1],['fail_code','실패 코드','',1],['lift_slip_mm','들기 중 미끄러짐','mm',1000]],
    probe:[['probe_depth','안착 진입 깊이','mm',1000],['peak_pen','최대 관통 깊이','mm',1000],['ball_settle_time','공 안착 시간','s',1]],
    settle:[['settle_class','안착 분류','',1],['jitter','떨림','mm/s',1000],['peak_pen','최대 관통 깊이','mm',1000]],
    drop:[['peak_pen','최대 관통 깊이','mm',1000],['bounce_height_mm','튀어 오른 높이','mm',1000],['slide_mm','미끄러진 거리','mm',1000]],
    spin:[['axis_dev_max_deg','최대 축 이탈','deg',180/Math.PI],['expected_stable','안정 예상','',1],['energy_increase_pct','에너지 증가','%',100]],
  }[run.test_type] || [['peak_pen','최대 관통 깊이','mm',1000],['mass_kg','질량','kg',1],['motion_mode','운동 모드','',1]];
  return keys.map(([key,label,unit,scale])=>{
    const m=run.metrics.find(m=>m.metric_name===key);
    const value=!m?.valid ? null : Number.isFinite(m.metric_value) ? m.metric_value*scale
      : m.metric_value==null && m.metric_text?.trim() ? m.metric_text : null;
    return {key,label,unit:value===null?'':unit,value,reason:m?.invalid_reason||'미측정'};
  });
}
// Review order of tests inside one asset page.
const testOrder=['settle','drop','incline','spin','pick','probe','joint'];
const byTest=(a,b)=>((testOrder.indexOf(a)+1)||99)-((testOrder.indexOf(b)+1)||99) || String(a).localeCompare(String(b));
// What one seed cell shows: errors and skips first, then the harness settle state.
export const cellState = run => run.execution_status==='error'?'error':run.execution_status==='skipped'?'skipped':['unsettled','diverged'].includes(run.source_status)?run.source_status:'ok';
// One row per test, condition and recorded execution settings, with seeds as columns.
export function conditionGrid(runs) {
  const seeds=[...new Set(runs.map(r=>r.seed))].sort((a,b)=>a-b),rows=new Map();
  for(const r of runs) {
    const key=JSON.stringify([r.test_type,r.condition||'',extraKind(r),...executionSettings(r)]);
    if(!rows.has(key)) rows.set(key,{test:r.test_type,condition:r.condition,run:r,cells:new Map(),repeats:0});
    const row=rows.get(key);
    if(row.cells.has(r.seed)) row.repeats+=1; else row.cells.set(r.seed,r);
  }
  return {seeds,rows:[...rows.values()].sort((a,b)=>byTest(a.test,b.test) || String(a.condition).localeCompare(String(b.condition)))};
}
// The other seeds of the same asset file, test and condition, in seed order.
export function seedSiblings(runs,run) {
  return runs.filter(r=>r.variant_id===run.variant_id && r.test_type===run.test_type && (r.condition||'')===(run.condition||''))
    .sort((a,b)=>a.seed-b.seed || String(a.run_id).localeCompare(String(b.run_id)));
}
// Asset-level reasons name one test condition, e.g. "drop:base". Older
// reasons (penetration, stability, ...) stay readable through reasonLabels.
export const conditionReason = run => `${run.test_type}:${run.condition||''}`;
export function reasonName(reason) {
  if(reasonLabels[reason]) return reasonLabels[reason];
  const at=String(reason).indexOf(':');
  return at<0 ? reason : `${testLabel(reason.slice(0,at))} · ${conditionLabel(reason.slice(at+1)||null)}`;
}
// Only conditions that actually ran can be chosen; a reason chosen earlier stays visible.
export function reasonOptions(runs,chosen=[]) {
  const keys=new Map();
  for(const r of runs) if(r.execution_status==='completed') keys.set(conditionReason(r),[r.test_type,r.condition||'']);
  for(const key of chosen) if(!keys.has(key)) {const at=key.indexOf(':');keys.set(key,at<0?['~',key]:[key.slice(0,at),key.slice(at+1)]);}
  return [...keys].sort(([,a],[,b])=>byTest(a[0],b[0]) || a[1].localeCompare(b[1])).map(([key])=>key);
}
// The same seed of the other conditions, in grid order; "not applicable" runs are skipped.
export function conditionSiblings(runs,run) {
  return runs.filter(r=>r.variant_id===run.variant_id && r.seed===run.seed && (r.execution_status!=='skipped' || r.run_id===run.run_id))
    .sort((a,b)=>byTest(a.test_type,b.test_type) || String(a.condition||'').localeCompare(String(b.condition||'')) || String(a.run_id).localeCompare(String(b.run_id)));
}

// Keep the preview and the first review action tied to the same listed run.
export function firstClip(runs) {
  const candidates=runs.filter(r=>r.videos>0 && r.execution_status==='completed');
  const rank=r=>[testOrder.indexOf(r.test_type)<0?99:testOrder.indexOf(r.test_type),
    r.condition==='base'?0:1,Number(r.seed)];
  return candidates.sort((a,b)=>{
    const x=rank(a),y=rank(b);
    return x[0]-y[0]||x[1]-y[1]||x[2]-y[2];
  })[0];
}

export function videoContext(run,runs){
  if(run.execution_status==='skipped')return {kind:'skipped'};
  if(run.execution_status==='error')return {kind:'error'};
  const key=r=>JSON.stringify([r.variant_id,r.test_type,r.condition,r.source_namespace,
    r.protocol_version,r.common_hash,...executionSettings(r)]);
  const target=key(run);
  const alternate=firstClip(runs.filter(other=>other.seed!==run.seed && key(other)===target));
  return alternate?{kind:'alternate',alternate}:{kind:'missing'};
}

// Preserve distinct runs even if two engines share a test, condition and seed.
export function inspectionGroups(runs){
  return [...new Set(runs.map(r=>r.test_type))].sort(byTest).map(test=>{
    const rows=runs.filter(r=>r.test_type===test);
    const clips=rows.filter(r=>r.videos>0 && r.execution_status==='completed');
    const selected=firstClip(clips)||rows.find(r=>r.execution_status==='completed')||rows[0];
    return {test,selected,options:rows};
  });
}
export function inspectionValue({key,value}){
  if(key==='settle_class'&&value==='still')return '정지 상태';
  if(typeof value==='number'&&value>0&&value<0.001)return '0.001 미만';
  return format(value,4);
}

// Both views supply runs from a single published asset. Reject absent seeds and
// contradictory recorded metadata instead of treating two missing fields as a match.
export function sameTestSeed(a,b){
  return Boolean(a?.run_id && b?.run_id && a.test_type && a.test_type===b.test_type &&
    Number.isSafeInteger(a.seed) && a.seed===b.seed &&
    ['variant_id','asset_version','common_hash','protocol_version','source_namespace','simulator_version']
      .every(key=>(a[key]??null)===(b[key]??null)) &&
    executionSettings(a).every((v,i)=>v===executionSettings(b)[i]) && extraKind(a)===extraKind(b));
}
