// Only match the two canonical clips on a run, never by asset name or array index.
export function pairedClips(run) {
  const videos=run.artifacts.filter(file=>file.artifact_type==='video');
  const pair=['clip_visual.mp4','clip_collision.mp4'].map(name=>videos.find(f=>f.filename===name));
  return pair.every(Boolean) ? pair : null;
}

export function canOverlay(a,b) {
  return a.videoWidth>0 && a.videoHeight>0 && a.videoWidth===b.videoWidth &&
    a.videoHeight===b.videoHeight && Number.isFinite(a.duration) && a.duration>0 &&
    Math.abs(a.duration-b.duration)<0.001 && !a.error && !b.error;
}

export function pinnedBundle(run,variantId,detail) {
  if(detail.run_id!==run.run_id || detail.variant_id!==variantId)return false;
  const files=new Map(detail.artifacts.map(file=>[file.artifact_id,file]));
  return run.artifacts.every(file=>{
    const match=files.get(file.artifact_id);
    return match && match.filename===file.filename && (!file.sha256 || match.sha256===file.sha256);
  });
}

export function citedMoments(runs) {
  return runs.flatMap(run=>run.artifacts.flatMap(file=>
    (file.channel?file.references??[]:[]).map(ref=>({run,file,...ref}))));
}

// Do not reuse a draft or navigate on a stale response from another round.
export function nextAfterSave(round,roundId,current,filter) {
  if(!round || round.round_id!==roundId || filter==='submitted')return null;
  const at=round.files.findIndex(row=>row.variant_id===current);
  if(at<0 || !round.files[at].submitted)return null;
  return [...round.files.slice(at+1),...round.files.slice(0,at)].find(row=>!row.submitted)??null;
}
