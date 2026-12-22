import {observationReasonLabels} from './personal-review-reasons.mjs';

export function observationCounts(opinions) {
  const counts=new Map();
  for(const item of opinions)
    for(const key of new Set(item.reasons||[]))
      if(Object.hasOwn(observationReasonLabels,key))counts.set(key,(counts.get(key)||0)+1);
  return [...counts].sort((a,b)=>b[1]-a[1]);
}

export function linkedReasons(item, point){
  return [...new Set((item.reason_evidence||[]).filter(link=>
    link.run_id===point.run_id && link.artifact_id===point.artifact_id && link.seconds===point.seconds
    && item.reasons?.includes(link.reason)).map(link=>link.reason))];
}
