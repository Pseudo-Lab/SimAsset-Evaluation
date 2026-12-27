import {test} from 'node:test';
import assert from 'node:assert/strict';
import {limits,shift} from '../src/simasset_review/static/video-view.mjs';

test('fit inside each pane before zoom, with no panning into black bars',()=>{
  assert.deepEqual(limits(400,300,640,480,1),[0,0]);
  assert.deepEqual(limits(800,300,640,480,2),[0,150]);
  assert.deepEqual(limits(300,600,640,480,4),[450,150]);
  assert.deepEqual(limits(300,600,0,0,4),[0,0]);
});
test('drag offsets are normalized and bounded across the two cameras',()=>{
  assert.equal(shift(0,50,100),.5);
  assert.equal(shift(.5,200,100),1);
  assert.equal(shift(.5,-200,100),-1);
  assert.equal(shift(.5,20,0),0);
});
