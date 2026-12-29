import {isExtra,softFields} from './extra-review.mjs';
import {knownEngine} from './view-model.mjs';

// Charts never synthesize observations or convert missing values to zero.
export function chartChoices(series, auxiliary) {
  const choices=[];
  if(auxiliary?.points.length){
    const points=auxiliary.points;
    for(const [key,field] of Object.entries(softFields)){
      if(key in points[0] && auxiliary.units?.t==='s' && auxiliary.units[key]===field.unit)
        choices.push({points,key,...field});
    }
    if('depth_mm' in points[0])choices.push({points,key:'depth_mm',title:'공의 진입 깊이',short:'진입 깊이'});
    if('pad_pen_mm' in points[0])choices.push({points,key:'pad_pen_mm',title:'파지 패드 관통 깊이',short:'패드 관통'});
  }
  if(series.points.length)choices.push(
    {points:series.points,key:'max_pen',title:'접촉 관통 깊이',short:'관통 깊이'},
    {points:series.points,key:'z',title:'질량중심 높이',short:'질량중심'});
  return choices;
}
export function chartDomain(collections, key) {
  let start=Infinity,end=-Infinity,low=Infinity,high=-Infinity;
  for(const points of collections)for(const point of points){
    if(!Number.isFinite(point.t))continue;
    start=Math.min(start,point.t);end=Math.max(end,point.t);
    if(Number.isFinite(point[key])){low=Math.min(low,point[key]);high=Math.max(high,point[key]);}
  }
  const hasValues=Number.isFinite(low);
  if(!Number.isFinite(start)){start=0;end=1;}
  if(!hasValues){low=0;high=0;}
  const span=high-low,padding=span?span*.08:Math.max(Math.abs(high)*.1,1)/2;
  return {start,end,min:low-padding,max:high+padding,hasValues};
}
export function observationAt(points, key, time) {
  const nearest=nearestSample(points.filter(p=>Number.isFinite(p.t)),time);
  if(!nearest)return null;
  return {t:nearest.t,value:Number.isFinite(nearest[key])?nearest[key]:null};
}
// Validated time series are strictly increasing. An exact tie uses the earlier sample.
export function nearestSample(points,time) {
  if(!points.length || !Number.isFinite(time) || time<points[0].t || time>points.at(-1).t)return null;
  let low=0,high=points.length-1;
  while(low<high){
    const middle=Math.floor((low+high)/2);
    if(points[middle].t<time)low=middle+1;
    else high=middle;
  }
  if(low && time-points[low-1].t<=points[low].t-time)low--;
  return points[low];
}
const protocolHash=run=>String(run.common_hash ?? run.config?.common_hash ?? '').trim().toLowerCase();
const condition=run=>run.config?.condition ?? run.condition;
const differentEngines=(a,b)=>Boolean(knownEngine(a) && knownEngine(b) && knownEngine(a)!==knownEngine(b));

export function declaredReference(a,b) {
  if(isExtra(a) || isExtra(b) || !differentEngines(a,b) || a.test_type!==b.test_type || !Number.isInteger(a.seed) ||
      a.seed!==b.seed || !condition(a) || condition(a)!==condition(b))return false;
  const [isaac,mj]=a.engine==='isaac_sim'?[a,b]:[b,a];
  const reference=isaac.raw_meta?.mujoco_run_id ?? isaac.mujoco_run_id;
  return Boolean(reference && reference===(mj.raw_meta?.run_id ?? mj.source_run_id));
}

export function comparisonOptions(runs, current) {
  if(isExtra(current))return [];
  const hash=protocolHash(current);
  const sameSetup=run=>run.asset===current.asset && run.seed===current.seed && condition(run)===condition(current);
  return runs.filter(r=>!isExtra(r) && r.run_id!==current.run_id && r.test_type===current.test_type
      && (protocolHash(r)===hash || differentEngines(r,current)))
    .sort((a,b)=>Number(declaredReference(b,current))-Number(declaredReference(a,current))
      || Number(b.asset===current.asset)-Number(a.asset===current.asset)
      || Number(differentEngines(b,current) && sameSetup(b))-Number(differentEngines(a,current) && sameSetup(a))
      || Number(condition(b)!==condition(current))-Number(condition(a)!==condition(current))
      || Number(b.videos>0)-Number(a.videos>0));
}
export function comparisonContext(a,b) {
  const engine=differentEngines(a,b)?'different':knownEngine(a) && knownEngine(b)?'same':'unknown';
  const protocol=!protocolHash(a) || !protocolHash(b)?'unknown':protocolHash(a)===protocolHash(b)?'same':'different';
  const step=a.physics_dt>0 && b.physics_dt>0 && Number(a.physics_dt)!==Number(b.physics_dt)?'different':null;
  return {engine,protocol,step,linked:!isExtra(a) && !isExtra(b) && engine==='same' && step!=='different' && protocol!=='different'};
}

// The reference is a recorded link, not a claim that MJCF and USD are identical.
export function dropTimeline(bundles) {
  const [a,b]=bundles.map(x=>x.d);
  if(a.test_type!=='drop' || !declaredReference(a,b) || a.physics_dt!==b.physics_dt || !(a.physics_dt>0))return null;
  const isaac=a.engine==='isaac_sim'?a:b;
  const mj=isaac===a?b:a;
  if(isaac.raw_meta?.isaac_only!==false || isaac.engine_variant!=='native' ||
      isaac.config?.material!=='file' || mj.raw_meta?.asset?.material!=='file' ||
      bundles.some(({d,series})=>d.source_status!=='ok' || d.execution_status!=='completed' ||
        !d.asset_version || !protocolHash(d) || series.units?.t!=='s' || series.units?.z!=='mm' ||
        series.units?.tilt_deg!=='deg' || series.points[0]?.t!==0))return null;
  const value=(d,name,unit)=>d.metrics.find(m=>m.metric_name===name && m.unit===unit && m.valid)?.metric_value;
  for(const [name,unit] of [['mass_kg','kg'],['bbox_diag_mm','m'],['drop_height_mm','m']]){
    const x=value(a,name,unit),y=value(b,name,unit);
    if(!Number.isFinite(x) || x<=0 || x!==y)return null;
  }
  const [first,second]=bundles.map(({series})=>series.points[0]);
  if(!['z','tilt_deg'].every(key=>Number.isFinite(first[key]) && Number.isFinite(second[key]) &&
      Math.abs(first[key]-second[key])<.001))return null;
  const end=Math.min(...bundles.map(({series})=>series.points.at(-1).t));
  if(!Number.isFinite(end) || end<=0)return null;
  const contacts=[a,b].map(d=>value(d,'first_contact_s','s')).map(t=>t>=0 && t<=end?t:null);
  return {end,step:a.physics_dt,contacts};
}

export function replaySamples(run,series,trace) {
  if(trace?.kind!=='derived_pose_replay' || !trace.source_run_id || !trace.source_pose_sha256 ||
      !trace.source_body_prim || trace.source_run_id!==run.raw_meta?.run_id ||
      trace.source_pose_sha256!==run.raw_meta?.body_poses?.sha256 ||
      trace.source_body_prim!==run.raw_meta?.body_prim || !Array.isArray(trace.frames) ||
      trace.video_frames!==trace.frames.length || !trace.frames.length ||
      trace.fps!==run.artifacts?.find(a=>a.filename==='clip_visual.mp4')?.fps)return null;
  const samples=trace.frames.map(({frame,sample,t_s})=>({frame,t:t_s,sample}));
  if(samples.some(({frame,t,sample},i)=>frame!==i || !Number.isFinite(t) ||
    !Number.isInteger(sample) || !series.points[sample] || Math.abs(series.points[sample].t-t)>1e-8 ||
    (i>0 && t<=samples[i-1].t)))return null;
  return samples;
}

export function comparisonFrame(time,duration,fps,replay) {
  if(!Number.isFinite(fps) || fps<=0 || !Number.isFinite(time) || time<0 || time>=duration)return null;
  const count=frameCount(duration,fps);
  if(!count || (replay!==undefined && replay?.length!==count))return null;
  const sample=replay && nearestSample(replay,time);
  if(replay && !sample)return null;
  const index=sample?.frame ?? Math.min(count-1,Math.round(time*fps));
  return {time:index/fps,poseTime:sample?.t,seek:frameTime(index,duration,fps)};
}
// Simulation seconds belong to the trace, even if a video exists for the same run.
export function citedClipTime(point,artifactId) {
  if(!artifactId || point?.artifact_id!==artifactId || (point.channel && point.channel!=='video'))return null;
  return Number.isFinite(point.seconds) && point.seconds>=0?point.seconds:null;
}
export function clipTime(time,duration) {
  return Number.isFinite(time)&&Number.isFinite(duration)&&duration>0?Math.max(0,Math.min(time,duration)):null;
}

// Playback metadata must be present before reopening a stored clip position.
export function seekClip(video,seconds) {
  const position=clipTime(seconds,video.duration);
  if(position!==null)video.currentTime=position;
}

// Clips are rendered at tests.<test>.video.fps in simasset_env/common/config.yaml: 30 before
// 2026-12-10, 60 after. The server reads each MP4's rate into artifact.fps; the player keeps it
// on video.dataset.fps, and 30 is only the fallback when the file could not be read.
export const CLIP_FPS=30;
export function videoFps(video) {
  const fps=Number(video?.dataset?.fps);
  return Number.isFinite(fps)&&fps>0?fps:CLIP_FPS;
}
export function setVideoFps(video,fps) {
  if(Number.isFinite(fps)&&fps>0)video.dataset.fps=String(fps);
  else delete video.dataset?.fps;
}
export function frameCount(duration,fps=CLIP_FPS) {
  return Number.isFinite(duration)&&duration>0?Math.max(1,Math.round(duration*fps)):0;
}
export function frameAt(time,duration,fps=CLIP_FPS) {
  const total=frameCount(duration,fps);
  if(!total)return null;
  return Math.max(0,Math.min(total-1,Math.floor((Number.isFinite(time)?time:0)*fps+1e-6)));
}
// Seek to the middle of a frame so the browser shows that frame and not its neighbour.
export function frameTime(frame,duration,fps=CLIP_FPS) {
  const total=frameCount(duration,fps);
  if(!total)return null;
  return Math.min(duration,(Math.max(0,Math.min(total-1,frame))+.5)/fps);
}
