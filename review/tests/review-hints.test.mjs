import test from 'node:test';
import assert from 'node:assert/strict';
import {mountHint} from '../src/simasset_review/static/review-hints.mjs';

class Element {
  children=[];
  isConnected=true;
  setAttribute(k,v){this[k]=v;}
  append(...items){this.children.push(...items);}
  replaceChildren(...items){this.children=items;for(const item of items)item.parentNode=this;}
}
globalThis.document={documentElement:{lang:'ko'},createElement:()=>new Element(),createTextNode:()=>({})};

test('only an explicit click loads the hint, and a closed response is discarded',async()=>{
  const host=new Element();
  let calls=0, finish;
  mountHint(host,()=>{calls++;return new Promise(resolve=>{finish=resolve;});});
  const [toggle,,body]=host.children;
  assert.equal(toggle.type,'button');
  assert.equal(calls,0);
  assert.ok(body.hidden);
  const pending=toggle.onclick();
  assert.equal(calls,1);
  await toggle.onclick();
  finish({test:'drop',metric:'private',value:3});
  await pending;
  assert.ok(body.hidden);
  assert.equal(body.children.length,1);
  const next=toggle.onclick();
  finish({test:'drop',metric:'first_contact_s',unit:'s',value:0.452,seed:0,condition:'base'});
  await next;
  assert.match(body.children[1].children[1].textContent,/0.452 s/);
  await toggle.onclick();
  const reopened=toggle.onclick();
  finish({test:"drop",value:1,assessment:"insufficient"});
  await reopened;
  assert.equal(calls,3);
});
