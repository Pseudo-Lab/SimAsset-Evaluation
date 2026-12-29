import {seekSharedScene} from '../shared-scenes.mjs';

const uuid=/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;
export function parseScene(hash) {
  if (!hash.startsWith('#scene=')) return null;
  const q=new URLSearchParams(hash.slice(1));
  const variant_id=q.get('scene'),round_id=q.get('round'),run_id=q.get('run'),room=q.get('live');
  const seconds=Number(q.get('t'));
  if(!uuid.test(variant_id)||!uuid.test(run_id)||!round_id||!/^[a-z0-9][a-z0-9_-]{0,63}$/.test(round_id)
    ||!q.get('t')?.trim()||q.getAll('t').length!==1||!Number.isFinite(seconds)||seconds<0||seconds>86400||(room&&!uuid.test(room))) return null;
  return {variant_id,round_id,run_id,seconds,room,meeting:true};
}
// The single replay exposes only its clip clock. It never drives a physics trace.
export function replayClock(video) {
  const ready=()=>!video.error && video.readyState>=2 && Number.isFinite(video.duration) && video.duration>0;
  return {
    ready,
    failed:()=>Boolean(video.error),
    time:()=>video.currentTime,
    seek(seconds) {
      if(!ready())return false;
      video.pause();
      return seekSharedScene(video,seconds)==='positioned';
    },
  };
}
export function sceneLink(origin,position,room) {
  const {variant_id:scene,round_id:round,run_id:run,seconds:t}=position;
  return origin+'/#'+new URLSearchParams({scene,round,run,t,...(room?{live:room}:{})});
}
