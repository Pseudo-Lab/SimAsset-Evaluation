import assert from 'node:assert/strict';
import {test} from 'node:test';
import {MyReviewQueue,filterMyReviews,nextPendingReview,roundProgress,takeMyReviewPreference} from '../src/simasset_review/static/my-review-queue.mjs';

const a={reviewer_id:'demo-a'}, b={reviewer_id:'demo-b'};
const round={round_id:'round-a',files:[
  {variant_id:'1',submitted:false},
  {variant_id:'2',submitted:true},
  {variant_id:'3',submitted:false},
]};
const bRound={round_id:'round-b',files:[{variant_id:'4',submitted:false}]};
function mockSession(){
  return {
    writer:a,
    expired:false,
    checkWriter(writer){return !this.expired&&this.writer===writer;},
    headers(writer){return {header:writer.reviewer_id};},
    lost(){this.writer=null;},
  };
}

test('filters leave the denominator unchanged and next pending wraps within the round',()=>{
  assert.deepEqual(roundProgress(round),{total:3,submitted:1,pending:2});
  assert.deepEqual(filterMyReviews(round,'pending').map(x=>x.variant_id),['1','3']);
  assert.deepEqual(filterMyReviews(round,'submitted').map(x=>x.variant_id),['2']);
  assert.equal(nextPendingReview(round,'1').variant_id,'3');
  assert.equal(nextPendingReview(round,'3').variant_id,'1');
  assert.equal(nextPendingReview(round,'unknown').variant_id,'1');
  assert.equal(nextPendingReview(bRound,'4'),undefined);
  assert.equal(roundProgress(undefined).total,0);
});

test('only the selected writer can load reviews and one request brings all their rounds',async()=>{
  const queue=new MyReviewQueue(),session=mockSession();
  const calls=[];
  const request=async(path,options)=>{calls.push({path,options});return {rounds:[round,bRound]};};
  session.writer=null;
  assert.equal(await queue.refresh(session,request),false);
  assert.deepEqual(calls,[]);
  session.writer=a;
  assert.equal(await queue.refresh(session,request),true);
  assert.deepEqual(calls,[{path:'/api/my-review-queue',options:{headers:{header:a.reviewer_id}}}]);
  assert.deepEqual(queue.rounds,[round,bRound]);
});

test('a late response or rejection from a previous writer cannot replace the current queue',async()=>{
  const queue=new MyReviewQueue(),session=mockSession();
  for(const rejectOld of [false,true]){
    session.writer=a;
    let resolve,reject;
    const late=queue.refresh(session,()=>new Promise((ok,fail)=>{resolve=ok;reject=fail;}));
    queue.reset();
    assert.deepEqual(queue.rounds,[]);
    session.writer=b;
    await queue.refresh(session,async()=>({rounds:[bRound]}));
    if(rejectOld)reject(Object.assign(new Error('old token'),{status:403}));
    else resolve({rounds:[round]});
    assert.equal(await late,false);
    assert.equal(session.writer,b);
    assert.deepEqual(queue.rounds,[bRound]);
  }
});

test('a superseded refresh and a response reaching the deadline cannot reapply data',async()=>{
  const queue=new MyReviewQueue(),session=mockSession();
  let finish;
  const old=queue.refresh(session,()=>new Promise(resolve=>{finish=resolve;}));
  await queue.refresh(session,async()=>({rounds:[round]}));
  finish({rounds:[]});
  assert.equal(await old,false);
  assert.deepEqual(queue.rounds,[round]);

  queue.reset();
  const pending=queue.refresh(session,()=>new Promise(resolve=>{finish=resolve;}));
  session.expired=true;
  finish({rounds:[round]});
  assert.equal(await pending,false);
  assert.deepEqual(queue.rounds,[]);
});

test('a current 403 requires session selection again',async()=>{
  const queue=new MyReviewQueue(),session=mockSession();
  assert.equal(await queue.refresh(session,async()=>{throw Object.assign(new Error(),{status:403});}),false);
  assert.equal(session.writer,null);
  assert.deepEqual(queue.rounds,[]);
});

test('a tab can restore its view only once and only after the same writer is restored',()=>{
  const pref={owner:a.reviewer_id,round:round.round_id,filter:'submitted'};
  for(const writer of [a,b,null]){
    let value=JSON.stringify(pref);
    const storage={getItem:()=>value,removeItem:()=>{value=null;}};
    assert.deepEqual(takeMyReviewPreference(storage,'key',writer),writer===a?pref:undefined);
    assert.equal(takeMyReviewPreference(storage,'key',a),undefined);
  }
});

test('session queue is consumed once and never reused by another selection',async()=>{
  const queue=new MyReviewQueue(), session=mockSession();
  const initial={writer:a,data:{rounds:[round],shared_available:true}};
  session.initialQueues=initial;
  let calls=0;
  const request=async()=>{calls++;return {rounds:[bRound],shared_available:false};};
  await queue.refresh(session,request,true);
  assert.deepEqual(queue.rounds,[round]);
  assert.equal(queue.sharedAvailable,true);
  assert.equal(calls,0);
  await queue.refresh(session,request,true);
  assert.equal(calls,1);
  session.initialQueues=initial;
  session.writer=b;
  await queue.refresh(session,request,true);
  assert.equal(calls,2);
  assert.deepEqual(queue.rounds,[bRound]);
  assert.equal(queue.sharedAvailable,false);
});
