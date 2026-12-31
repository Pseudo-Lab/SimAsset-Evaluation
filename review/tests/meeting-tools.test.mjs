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

test('single replay links wait for a frame and never clamp an invalid scene to the clip',async()=>{
  const {replayClock}=await import('../src/simasset_review/static/meeting/scene-link.mjs');
  const video={readyState:1,duration:2,currentTime:1,paused:false,pause(){this.paused=true;}};
  const clock=replayClock(video);
  assert.equal(clock.ready(),false);
  assert.equal(clock.seek(.5),false);
  video.readyState=2;
  assert.equal(clock.ready(),true);
  assert.equal(clock.seek(.5),true);
  assert.equal(clock.time(),.5);
  assert.equal(video.paused,true);
  assert.equal(clock.seek(3),false);
  assert.equal(clock.time(),.5);
  assert.equal(clock.seek(0),true);
  assert.equal(clock.time(),0);
  video.error={};
  assert.equal(clock.ready(),false);
  assert.equal(clock.failed(),true);
});

test('shared links seek the selected clip only and keep live follow opt-in',async t=>{
  const {installMeetingTools}=await import('../src/simasset_review/static/meeting/tools.mjs');
  const elements=new Map();
  function element(id) {
    if(!elements.has(id))elements.set(id,{addEventListener(){},textContent:''});
    return elements.get(id);
  }
  const globals={document:{body:{dataset:{}},documentElement:{lang:'en'},getElementById:element,addEventListener(){}},
    window:{addEventListener(){}}};
  for(const [key,value] of Object.entries(globals)){
    const old=globalThis[key];
    globalThis[key]=value;
    t.after(()=>{if(old===undefined)delete globalThis[key];else globalThis[key]=old;});
  }
  const calls=[],runs=[{run_id:'default'},{run_id:'linked'}];
  const selected={variant_id:'v',round_id:'round'};
  const state={selected,run:runs[0],shared:{runs},meeting:false};
  const bridge={present(){assert.fail('must not share automatically');}};
  const tools=installMeetingTools({
    bridge,
    state:()=>state, setMeeting:value=>state.meeting=value,
    select:async run=>{
      state.run=run;
      state.clock={ready:()=>true,seek:(...args)=>{calls.push(args);return true;}};
    },
  });
  tools.refresh();
  assert.equal(element('live').hidden,true);
  assert.equal(element('copyScene').hidden,true);
  await tools.start({...selected,run_id:'linked',seconds:.375,meeting:true,room:'room'});
  assert.equal(state.run,runs[1]);
  assert.deepEqual(calls,[[.375,true]]);
  assert.equal(element('follow').hidden,false);
  assert.equal(element('live').hidden,true);
  assert.equal(element('copyScene').hidden,false);
  assert.equal(element('toolStatus').textContent,'');
  delete bridge.present;
  tools.refresh();
  assert.equal(element('copyScene').hidden,false);
  assert.equal(element('follow').hidden,true);
  assert.equal(element('liveHelp').hidden,true);
  state.clock=null;
  tools.refresh();
  assert.equal(element('follow').hidden,true);
  assert.equal(element('copyScene').hidden,true);
});
