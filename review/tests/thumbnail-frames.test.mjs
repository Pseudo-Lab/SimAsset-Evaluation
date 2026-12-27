import {test} from 'node:test';
import assert from 'node:assert/strict';
import {coverRuns,frameQueue,visualClip} from '../src/simasset_review/static/thumbnail-frames.mjs';

test('asset previews follow the exact variant, batch, run and visual channel',()=>{
  const one={variant_id:'a',asset:'dup',run_id:'one',source_namespace:'A',test_type:'settle',execution_status:'completed',videos:1,seed:0};
  const two={...one,run_id:'two',variant_id:'b'};
  const other={...one,run_id:'other',source_namespace:'B'};
  const covers=coverRuns([other,two,{...one,seed:2},one,{...one,execution_status:'error',variant_id:'c'}],'A');
  assert.equal(covers.get('a'),one);
  assert.equal(covers.get('b'),two);
  assert.equal(covers.get('c'),undefined);
  const file={filename:'clip_visual.mp4',artifact_id:'frame',artifact_type:'video'};
  const detail={...one,artifacts:[{...file,artifact_id:'wrong',filename:'clip_collision.mp4'},file]};
  assert.equal(visualClip(detail,one),'frame');
  assert.equal(visualClip(detail,two),undefined);
  assert.equal(visualClip({...detail,variant_id:'x'},one),undefined);
});

test('frame loading coalesces duplicates, bounds concurrency, skips hidden items and expires old frames',async()=>{
  const started=[],drawn=[],finish=[];
  const queue=frameQueue(({run_id})=>new Promise(resolve=>{
    started.push(run_id);finish.push(()=>resolve(run_id));
  }),2,1);
  const add=(id,visible=true,priority=false)=>queue({run_id:id},{visible:()=>visible,paint:v=>drawn.push(v)},priority);
  const next=async()=>{finish.shift()();await new Promise(resolve=>setImmediate(resolve));};
  add('a');add('a');add('b');add('c');add('offscreen',false);add('selected',true,true);
  assert.deepEqual(started,['a','b']);
  await next();assert.deepEqual(drawn,['a','a']);
  assert.equal(started.at(-1),'selected');
  await next();await next();await next();
  add('c');assert.deepEqual(started,['a','b','selected','c']);
  add('a');assert.equal(started.at(-1),'a');await next();
});
