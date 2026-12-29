import test from 'node:test';
import assert from 'node:assert/strict';
import {runInNewContext} from 'node:vm';
import {pairedTimeline,mountPairedPlayback} from '../src/simasset_review/static/paired-playback.mjs';

test('both clips must have finite, positive durations before playing',()=>{
  const clip={duration:3,fps:60};
  assert.equal(pairedTimeline([clip]),null);
  for(const duration of [NaN,0,-1,Infinity,null]){
    assert.equal(pairedTimeline([clip,{...clip,duration}]),null);
  }
});

test('the shorter clip bounds seeking and stepping in either order',()=>{
  const shorter={duration:1,fps:30},longer={duration:4,fps:60};
  for(const clips of [[shorter,longer],[longer,shorter]]){
    const timeline=pairedTimeline(clips);
    assert.equal(timeline.duration,1);
    assert.equal(timeline.trimmed,true);
    assert.equal(timeline.last,59.5/60);
    assert.equal(timeline.clamp(3),timeline.last);
    assert.equal(timeline.clamp(-1),0);
    assert.equal(timeline.step(timeline.last,1),timeline.last);
    assert.equal(timeline.step(.5,-1),29.5/60);
    assert.equal(timeline.step(.5,1),31.5/60);
  }
});

test('the 181-frame drawer clips restart after microsecond rounding of the last seek',()=>{
  const clip={duration:3.016667,fps:60};
  const timeline=pairedTimeline([clip,{...clip,duration:181/60}]);
  assert.equal(timeline.trimmed,false);
  assert.equal(timeline.atEnd(3.008333),true);
  assert.equal(timeline.atEnd(3),false);
  assert.equal(timeline.step(3.008333,-1),179.5/60);
});

test('one unknown frame rate switches both controls to time increments',()=>{
  for(const fps of [0,null,undefined,NaN,-1,Infinity]){
    const timeline=pairedTimeline([{duration:1,fps:60},{duration:2,fps}]);
    assert.equal(timeline.fps,null);
    assert.equal(timeline.step(.5,1),.6);
    assert.equal(timeline.step(.05,-1),0);
    assert.equal(timeline.step(.99,1),timeline.last);
    assert.ok(timeline.last<1);
  }
});

test('a dialog or a native pause stops both clips and an error clears the time',async()=>{
  const nodes=[];
  function createElement(tag){
    const node={tag,children:[],readyState:0,currentTime:0,paused:true,duration:3,
      append(...items){this.children.push(...items);},replaceChildren(...items){this.children=items;},
      setAttribute(name,value){this[name]=value;},removeAttribute(name){delete this[name];},
      querySelectorAll(){return nodes.filter(el=>el.className==='paired-label');},
      pause(){this.paused=true;},play(){this.paused=false;return Promise.resolve();},load(){},remove(){}};
    nodes.push(node);
    return node;
  }
  const mount=runInNewContext('('+mountPairedPlayback.toString()+')',{
    pairedTimeline,document:{createElement},videoView:()=>createElement('div'),
    requestAnimationFrame:()=>1,cancelAnimationFrame(){},
  });
  const player=mount(createElement('div'),{left:{label:'A',url:'a'},right:{label:'B',url:'b'},onSelect(){}});
  const clips=nodes.filter(n=>n.tag==='video'),play=nodes.find(n=>n.className==='primary');
  assert.equal(player.pause(),null);
  for(const el of clips){el.readyState=1;el.onloadedmetadata();}
  assert.equal(player.pause(),0);
  await play.onclick();
  clips[0].currentTime=.4;clips[1].currentTime=.405;
  assert.equal(player.pause(),.4);
  assert.ok(clips.every(v=>v.paused&&v.currentTime===.4));
  assert.equal(play.title,'함께 재생');
  await play.onclick();
  assert.ok(clips.every(v=>!v.paused));
  clips[0].pause();clips[0].onpause();
  assert.equal(play.title,'함께 재생');
  assert.ok(clips[1].paused);
  clips[1].onerror();
  assert.equal(player.currentTime(),null);
  assert.equal(nodes.find(n=>n.className==='paired-time').textContent,'—');
  assert.match(nodes.find(n=>n.className==='paired-status').textContent,/B/);
  assert.ok(play.disabled&&nodes.filter(n=>n.className==='paired-label').every(n=>n.disabled));
  player();
});
