import {test} from 'node:test';
import assert from 'node:assert/strict';
import {summarize} from '../src/simasset_review/static/meeting/cohort.mjs';

function dataset(unit, entries){
  return {run_id:'0',metrics:[{metric_name:'measurement',unit}],
    assets:entries.map(([value,status='ok',u=unit],i)=>({
      run_id:String(i),metrics:{measurement:{unit:u,status,value}}
    }))};
}

test('same-condition counts keep zero and omit undefined, incompatible and skipped runs',()=>{
  const data=dataset('mm',[[0],[15],[20],[1,'ok','m'],[null,'missing'],[null,'skipped'],[null,'error']]);
  const batch=summarize(data,'assets','measurement');
  assert.equal(batch.current,0);
  assert.equal(batch.median,15);
  assert.equal(batch.all,7);
  assert.deepEqual(batch.omitted,{unit_mismatch:1,missing:1,skipped:1,error:1});
  data.seeds=data.assets.slice(0,2);
  assert.equal(summarize(data,'seeds','measurement').median,7.5);
});
test('no invented boolean median or invented value on an empty axis',()=>{
  const data=dataset('bool',[[0],[1]]);
  assert.equal(summarize(data,'assets','measurement').median,null);
  data.seeds=[];
  assert.equal(summarize(data,'seeds','measurement').current,null);
});

test('bad boolean samples never become a negative outcome in the valid denominator',()=>{
  const result=summarize(dataset('bool',[[0],[1],[2],[null],[NaN]]),'assets','measurement');
  assert.deepEqual(result.values,[0,1]);
  assert.deepEqual(result.omitted,{invalid:3});
});
