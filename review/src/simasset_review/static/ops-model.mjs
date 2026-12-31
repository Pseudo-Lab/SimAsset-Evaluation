// Pure helpers for the operator page: pick targets and runs, spread reviewers, build a round manifest.
import {supersededAsset} from './view-model.mjs';

export const ROUND_ID = /^[a-z0-9][a-z0-9_-]{0,63}$/;

// Files that the asset list counts as review targets start checked (#33 rule).
export function defaultTargets(candidates) {
  const names=new Set(candidates.map(c=>c.asset));
  return new Set(candidates.filter(c=>!supersededAsset(c.asset,names)).map(c=>c.variant_id));
}

export function runChoices(candidates) {
  const tests=new Set(),seeds=new Set();
  for(const c of candidates)for(const r of c.runs){tests.add(r.test);seeds.add(r.seed);}
  return {tests:[...tests].sort(),seeds:[...seeds].sort((a,b)=>a-b)};
}

// Each file gets `perAsset` reviewers in turn, so everyone ends up with about the same count.
// The first reviewer assigned to a file records the team decision.
export function spreadReviewers(count,reviewers,perAsset) {
  const n=reviewers.length,k=Math.min(perAsset,n),out=[];
  for(let i=0;i<count;i++){
    const picked=[];
    for(let j=0;j<k;j++)picked.push(reviewers[(i*k+j)%n]);
    out.push(picked);
  }
  return out;
}

// `namespaces` lists the batches the candidates came from; one batch keeps the plain string form.
export function buildRound({roundId,namespaces,rubric,candidates,selected,tests,seeds,reviewers,perAsset}) {
  // Problems and warnings are [message key, params] pairs for i18n.
  const problems=[],chosen=candidates.filter(c=>selected.has(c.variant_id));
  const testSet=new Set(tests),seedSet=new Set(seeds.map(Number));
  if(!ROUND_ID.test(roundId||''))problems.push(['회차 ID는 영문 소문자·숫자로 시작하고 영문 소문자·숫자·-·_만 씁니다(64자 이하).']);
  if(!(rubric||'').trim())problems.push(['평가 기준 버전을 입력해주세요.']);
  if(!chosen.length)problems.push(['대상 에셋을 하나 이상 골라주세요.']);
  if(!reviewers.length)problems.push(['평가자를 한 명 이상 골라주세요.']);
  else if(perAsset<1||perAsset>reviewers.length)problems.push(['에셋당 평가자 수는 1명 이상, 고른 평가자 수 이하로 정해주세요.']);
  const empty=[],mixed=[],targets=[];
  const people=reviewers.length&&perAsset>=1?spreadReviewers(chosen.length,reviewers,perAsset):chosen.map(()=>[]);
  chosen.forEach((c,i)=>{
    const runs=c.runs.filter(r=>testSet.has(r.test)&&seedSet.has(Number(r.seed)));
    if(!runs.length){empty.push(c.asset);return;}
    if(new Set(runs.map(r=>`${r.common_version||''}|${(r.common_hash||'').toLowerCase()}`)).size>1)mixed.push(c.asset);
    const variant_id=runs.some(r=>r.source_variant_id===c.variant_id)?c.variant_id:(runs[0]?.source_variant_id??c.variant_id);
    targets.push({variant_id,asset_hash:c.asset_hash,run_ids:runs.map(r=>r.run_id),
      reviewers:people[i],recorder_id:people[i][0]??null,asset:c.asset});
  });
  if(empty.length)problems.push(['고른 검사·seed에 해당하는 실행이 없는 에셋: {assets}',{assets:empty.join(', ')}]);
  if(mixed.length)problems.push(['공통규약 기록이 섞인 에셋: {assets}',{assets:mixed.join(', ')}]);
  const load={};targets.forEach(t=>t.reviewers.forEach(r=>{load[r]=(load[r]||0)+1;}));
  const batches=[...new Set(namespaces)];
  const manifest={schema_version:1,round_id:roundId,source_namespace:batches.length===1?batches[0]:batches,rubric_version:(rubric||'').trim(),
    targets:targets.map(({asset,...t})=>t)};
  const warnings=perAsset<2?[['팀 결론은 의견이 2개 이상일 때만 확정할 수 있습니다.']]:[];
  // Several batches can hold the same asset; picking both asks for the same file to be reviewed twice.
  const seen=new Map();chosen.forEach(c=>seen.set(c.asset,(seen.get(c.asset)||0)+1));
  const twice=[...seen].filter(([,n])=>n>1).map(([name])=>name);
  if(twice.length)warnings.push(['여러 실행 묶음에서 같은 이름의 에셋을 골랐습니다: {assets}',{assets:twice.join(', ')}]);
  const stamps=new Set(chosen.flatMap(c=>c.runs.filter(r=>testSet.has(r.test)&&seedSet.has(Number(r.seed))).map(r=>`${r.common_version||''}|${(r.common_hash||'').toLowerCase()}`)));
  if(batches.length>1&&stamps.size>1)warnings.push(['에셋마다 공통규약 기록이 다릅니다. 에셋끼리 비교할 때 주의해주세요.']);
  return {manifest,problems,load,runs:targets.reduce((n,t)=>n+t.run_ids.length,0),warnings};
}

export const roundState = r => r.publication_held?'held':r.closed_at?'closed':'open';
