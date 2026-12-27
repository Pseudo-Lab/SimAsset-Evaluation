const uuid=/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;
export function parseScene(hash) {
  if (!hash.startsWith('#scene=')) return null;
  const q=new URLSearchParams(hash.slice(1));
  const variant_id=q.get('scene'),round_id=q.get('round'),run_id=q.get('run'),room=q.get('live');
  const seconds=Number(q.get('t'));
  if(!uuid.test(variant_id)||!uuid.test(run_id)||!round_id||!/^[a-z0-9][a-z0-9_-]{0,63}$/.test(round_id)
    ||!q.get('t')||!Number.isFinite(seconds)||seconds<0||seconds>86400||(room&&!uuid.test(room))) return null;
  return {variant_id,round_id,run_id,seconds,room,meeting:true};
}
export function sceneLink(origin,position,room) {
  const {variant_id:scene,round_id:round,run_id:run,seconds:t}=position;
  return origin+'/#'+new URLSearchParams({scene,round,run,t,...(room?{live:room}:{})});
}
