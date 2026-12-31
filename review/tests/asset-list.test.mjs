import test from 'node:test';
import assert from 'node:assert/strict';
import {summarize,fetchRuns} from '../src/simasset_review/static/asset-list.mjs';

test('grouped counts preserve namespaces, variant exclusions and hidden decisions',()=>{
  const assets=new Map([['1',{asset:'bowl_sim'}],['2',{asset:'bowl_sim_json',judgments_hidden:true,outcome:'pass'}]]);
  const groups=[{variant_id:'1',source_namespace:'a',runs:10,errors:1},{variant_id:'1',source_namespace:'b',runs:5,errors:2},{variant_id:'2',source_namespace:'b',runs:3,reviewed:2}];
  assert.equal(summarize(groups,assets,'a')[0].runs,10);
  const target=summarize(groups,assets);
  assert.equal(target.length,1);
  assert.equal(target[0].judgment,null);
  assert.equal(target[0].reviewed,0);
  assert.equal(summarize(groups,assets,'','unreviewed').length,0);
  assert.equal(summarize(groups,assets,'','all').find(r=>r.variant_id==='1').errors,3);
});

test('selection fetch is scoped on every page and rejects unrelated results',async()=>{
  const queries=[];
  const rows=await fetchRuns(async path=>{
    queries.push(path);
    return Array(queries.length===1?1000:3).fill({variant_id:'drawer'});
  },{variant_id:'drawer'});
  assert.equal(rows.length,1003);
  assert.deepEqual(queries,['/api/runs?variant_id=drawer&offset=0','/api/runs?variant_id=drawer&offset=1000']);
  await assert.rejects(fetchRuns(async()=>[{variant_id:'other'}],{variant_id:'drawer'}),/Unexpected asset/);
});

test('a grouped assignment loads only the pinned runs and checks their original variants',async()=>{
  const {assignmentRuns}=await import('../src/simasset_review/static/asset-list.mjs');
  const a={variant_id:'old',asset_version:'hash',run_id:'a',source_namespace:'first'};
  const b={...a,variant_id:'new',source_namespace:'second',run_id:'b'};
  const assignment={asset_hash:'hash',runs:[a,b].map(r=>({...r,source_variant_id:r.variant_id,artifacts:[]}))};
  const request=async()=>[b,{...b,run_id:'unassigned'}];
  const rows=await assignmentRuns(request,assignment,[a],'old');
  assert.deepEqual(rows.map(r=>[r.run_id,r.variant_id,r.source_variant_id]),[['a','old','old'],['b','old','new']]);
  await assert.rejects(assignmentRuns(async()=>[{...b,asset_version:'wrong'}],assignment,[a],'old'));
});
