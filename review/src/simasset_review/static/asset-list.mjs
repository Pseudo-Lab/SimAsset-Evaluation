// Each group contains counts for one file in one namespace, never fabricated runs.
import {supersededAsset} from './view-model.mjs';

export function summarize(groups,assets,namespace='',queue='target'){
  const rows=new Map();
  for(const g of groups){
    if(namespace&&namespace!==g.source_namespace)continue;
    const a=assets.get(g.variant_id);
    if(!a)continue;
    let r=rows.get(g.variant_id);
    if(!r){
      const hidden=Boolean(a.judgments_hidden);
      r={variant_id:g.variant_id,asset:a.asset,asset_version:a.asset_version,judgments_hidden:hidden,
        judgment:hidden||!a.outcome?null:a,runs:0,unsettled:0,diverged:0,skipped:0,errors:0,reviewed:0};
      rows.set(g.variant_id,r);
    }
    for(const key of ['runs','unsettled','diverged','skipped','errors','reviewed']){
      if(key==='reviewed'&&(a.independent_review||a.judgments_hidden))continue;
      r[key]+=g[key]??0;
    }
  }
  const names=new Set([...rows.values()].map(r=>r.asset));
  return [...rows.values()].map(r=>({...r,superseded:supersededAsset(r.asset,names)}))
    .filter(r=>queue==='all'||(!r.superseded&&(queue!=='unreviewed'||(!r.judgments_hidden&&!r.judgment))))
    .sort((a,b)=>a.asset.localeCompare(b.asset)||String(a.asset_version).localeCompare(String(b.asset_version)));
}

export async function fetchRuns(request,query,signal){
  const rows=[];
  for(let offset=0;;offset+=1000){
    const page=await request('/api/runs?'+new URLSearchParams({...query,offset}),{signal});
    if(query.variant_id&&page.some(r=>r.variant_id!==query.variant_id))throw Error('Unexpected asset ID');
    rows.push(...page);
    if(page.length<1000)return rows;
  }
}

// Only the assigned runs can enter a cross-batch workspace. Keep source IDs for media checks.
export async function assignmentRuns(request,assignment,selectedRuns,variant,signal){
  const variants=new Set(assignment.runs.map(run=>run.source_variant_id??variant));
  const sources=await Promise.all([...variants].map(id=>id===variant?selectedRuns:fetchRuns(request,{variant_id:id},signal)));
  const listed=new Map(sources.flat().map(run=>[run.run_id,run]));
  return assignment.runs.map(run=>{
    const actual=listed.get(run.run_id);
    const expected=run.source_variant_id??variant;
    if(!actual||actual.variant_id!==expected||actual.asset_version!==assignment.asset_hash||
        actual.source_namespace!==run.source_namespace)throw Error('Unexpected round evidence');
    return {...actual,...run,variant_id:variant,judgments:0,videos:run.artifacts.some(a=>a.artifact_type==='video')};
  });
}
