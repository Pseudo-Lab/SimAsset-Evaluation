import {knownEngine} from './view-model.mjs';

// Charts never synthesize observations or convert missing values to zero.
export function chartChoices(series, auxiliary) {
  const choices=[];
  if(auxiliary?.points.length){
    const points=auxiliary.points;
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
  const timeline=points.filter(p=>Number.isFinite(p.t));
  if(!timeline.length || !Number.isFinite(time) || time<timeline[0].t || time>timeline.at(-1).t)return null;
  let nearest=timeline[0];
  for(const point of timeline)if(Math.abs(point.t-time)<Math.abs(nearest.t-time))nearest=point;
  return {t:nearest.t,value:Number.isFinite(nearest[key])?nearest[key]:null};
}
const protocolHash=run=>String(run.common_hash ?? run.config?.common_hash ?? '').trim().toLowerCase();
const condition=run=>run.condition ?? run.config?.condition;
const differentEngines=(a,b)=>Boolean(knownEngine(a) && knownEngine(b) && knownEngine(a)!==knownEngine(b));

export function comparisonOptions(runs, current) {
  const hash=protocolHash(current);
  const sameSetup=run=>run.asset===current.asset && run.seed===current.seed && condition(run)===condition(current);
  return runs.filter(r=>r.run_id!==current.run_id && r.test_type===current.test_type
      && (protocolHash(r)===hash || differentEngines(r,current)))
    .sort((a,b)=>Number(b.asset===current.asset)-Number(a.asset===current.asset)
      || Number(differentEngines(b,current) && sameSetup(b))-Number(differentEngines(a,current) && sameSetup(a))
      || Number(condition(b)!==condition(current))-Number(condition(a)!==condition(current))
      || Number(b.videos>0)-Number(a.videos>0));
}
export function comparisonContext(a,b) {
  const engine=differentEngines(a,b)?'different':knownEngine(a) && knownEngine(b)?'same':'unknown';
  const protocol=!protocolHash(a) || !protocolHash(b)?'unknown':protocolHash(a)===protocolHash(b)?'same':'different';
  const step=a.physics_dt>0 && b.physics_dt>0 && Number(a.physics_dt)!==Number(b.physics_dt)?'different':null;
  return {engine,protocol,step,linked:engine==='same' && step!=='different' && protocol!=='different'};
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
