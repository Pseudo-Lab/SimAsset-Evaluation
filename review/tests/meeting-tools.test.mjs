import {test} from 'node:test';
import assert from 'node:assert/strict';
import {parseScene,sceneLink} from '../src/simasset_review/static/meeting/scene-link.mjs';
import {topicGuide} from '../src/simasset_review/static/meeting/topic.mjs';

test('links preserve scene zero and exclude reviewer/draft state',()=>{
  const id='ed031b4a-17ce-5eef-a30e-e0702bf9a842';
  const point={variant_id:id,run_id:id,round_id:'v44_round_1',seconds:0};
  const url=sceneLink('http://localhost',{...point,memo:'private',reviewer:'name'},id);
  assert.ok(!url.includes('private')&&!url.includes('name'));
  const hash=new URL(url).hash;
  assert.deepEqual(parseScene(hash),{...point,meeting:true,room:id});
  assert.equal(parseScene(hash.replace('t=0','t=-1')),null);
  assert.equal(parseScene('#detail'),null);
});
test('topics use test-specific channels, no invented mass trace',()=>{
  assert.equal(topicGuide({key:'관통'},'drop').chart,'max_pen');
  assert.equal(topicGuide({key:'관통'},'pick').chart,'pad_pen_mm');
  assert.equal(topicGuide({key:'질량'},'pick').chart,null);
});

test('shared queue resolves unique Korean names without guessing short ambiguous searches', async()=>{
  const {sharedQuery}=await import('../src/simasset_review/static/review-layout.mjs');
  assert.equal(sharedQuery('병 모양 용기'),'d00048');
  assert.equal(sharedQuery('병 모양 용기 (TRINIX)'),'trinix_d00048');
  assert.equal(sharedQuery('쿠키 용기'),'d00192');
  assert.equal(sharedQuery('쿠키 용기 (TRINIX 수정 전)'),'trinix_d00192_before');
  assert.equal(sharedQuery('천 (TRINIX)'),'trinix_cloth');
  assert.equal(sharedQuery('스펀지 (예제)'),'sponge');
  assert.equal(sharedQuery('아키타 검정 그릇'),'libero_akita_black_bowl_sim');
  assert.equal(sharedQuery('그릇'),'그릇');
  assert.equal(sharedQuery('bottle'),'bottle');
});
