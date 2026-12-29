import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {runInNewContext} from 'node:vm';
import {conditionText} from '../src/simasset_review/static/execution-labels.mjs';
import {t} from '../src/simasset_review/static/i18n.mjs';
import {nextPendingReview} from '../src/simasset_review/static/my-review-queue.mjs';
import * as reasons from '../src/simasset_review/static/personal-review-reasons.mjs';

const {useRubrics,reasonName,reasonGroups,sceneReasons,orderReasons,reasonEvidenceChoices,reasonEvidenceChannel,selectedReasonEvidence}=reasons;
const {rubrics}=JSON.parse(await readFile(new URL('../src/simasset_review/rubric.json',import.meta.url),'utf8'));

test('the form offers exactly the rubrics it is given, plus other and earlier reasons',()=>{
  const listed=groups=>groups.flatMap(([,entries])=>entries.map(({id})=>id));
  assert.deepEqual(listed(reasonGroups(rubrics)).sort(),[...rubrics.map(r=>r.rubric_id),'other_observation'].sort());
  const added={rubric_id:'new_rule',category:'형상',name:'새 루브릭',criterion:'예시',test_types:['drop']};
  const groups=new Map(reasonGroups([...rubrics,added],['drop:base','new_rule']));
  assert.ok(groups.get('형상').some(({id})=>id==='new_rule'));
  assert.deepEqual(groups.get('이전 사유'),[{id:'drop:base'}]);
  useRubrics([added]);
  assert.equal(reasonName('new_rule'),'새 루브릭');
  assert.equal(reasonName('gap_filled'),undefined);
});

test('a scene offers the rubrics of its test first and loses none',()=>{
  const {near,far}=sceneReasons(rubrics,'incline');
  assert.deepEqual(near.map(r=>r.rubric_id),['not_settling','incline_slide']);
  assert.equal(near.length+far.length,rubrics.length);
});

test('the main reason stays first while other choices change',()=>{
  assert.deepEqual(orderReasons(['b','a'],['a','b','c']),['b','a','c']);
  assert.deepEqual(orderReasons(['b','a'],['a']),['a']);
});

test('reason links keep distinct times for one run and retain the difference between zero and no time',()=>{
  const runs=[{run_id:'a',test_type:'drop',condition:'base'},{run_id:'b',test_type:'pick',condition:'RG6'}];
  assert.deepEqual(reasonEvidenceChoices(runs,'drop:base'),runs.slice(0,1));
  assert.deepEqual(reasonEvidenceChoices(runs,'gap_filled'),runs);
  assert.equal(reasonEvidenceChannel(runs[0],{artifact_type:'trajectory',filename:'timeseries_pick.csv'}),null);
  const items=[
    {reason:'gap_filled',run_id:'a',artifact_id:'f',seconds:0},
    {reason:'gap_filled',run_id:'a',artifact_id:'f',seconds:null},
    {reason:'not_settling',run_id:'a',artifact_id:'f',seconds:1},
    {reason:'gap_filled',run_id:'a',artifact_id:'',seconds:null},
  ];
  assert.deepEqual(selectedReasonEvidence(['gap_filled'],items),items.slice(0,2));
});

test('one click on a scene chooses the reason, links it once and leaves the outcome alone',async()=>{
  const app=await readFile(new URL('../src/simasset_review/static/app.js',import.meta.url),'utf8');
  const source=app.slice(app.indexOf('function personalReviewForm('),app.indexOf('function appendPersonalHistory('));
  function node(tag,text,cls){
    return {tag,text,cls,children:[],dataset:{},events:{},isConnected:true,value:'',
      get valueAsNumber(){return this.value===''?NaN:Number(this.value);},
      append(...items){for(const item of items){item.parent?.children.splice(item.parent.children.indexOf(item),1);item.parent=this;this.children.push(item);}},
      remove(){this.parent?.children.splice(this.parent.children.indexOf(this),1);this.parent=null;},
      insertBefore(child,before){this.children.splice(this.children.indexOf(before),0,child);},
      replaceChildren(...items){this.children=items;},
      addEventListener(name,listener){this.events[name]=listener;},
      setAttribute(){},querySelectorAll(){return [];},focus(){},
      querySelector(selector){return boxes.get(selector.match(/value="(.+)"/)?.[1]);}};
  }
  const boxes=new Map(),drafts=new Map();
  const ui=(tag,value,cls)=>node(tag,value,cls),m=(key,params={})=>()=>t(key,params);
  const verdictFields=(_,{groups,reasons:chosen=[],outcome})=>{
    for(const [,entries] of groups)for(const {id} of entries)boxes.set(id,{checked:chosen.includes(id),focus(){}});
    return {nodes:[node('fieldset'),node('fieldset'),node('label'),node('div')],
      sync:()=>({outcome:outcome??null,reasons:[...boxes].filter(([,box])=>box.checked).map(([id])=>id),memo:''})};
  };
  const writer={name:'Reviewer',reviewer_id:'demo'};
  const scope={...reasons,node,ui,m,t,verdictFields,join:(...parts)=>()=>parts.map(part=>typeof part==='function'?part():part).join(''),
    myQueue:{rounds:[{round_id:'demo-round',files:[{variant_id:'asset'},{variant_id:'other'}]}]},nextPendingReview,
    session:{writer},personalDrafts:drafts,dirtyRuns:new Set(),reviewerField:()=>({label:node('label')}),
    testLabel:value=>value,conditionLabel:value=>value,conditionReason:()=>'',reasonLabel:value=>value,
    conditionText,appendPersonalHistory(){},publicationPanel:()=>node('section'),notice(){},
    button:(value,action)=>Object.assign(node('button',value),{action}),option:(label,value)=>node('option',label),
    setText:(element,value)=>{element.text=value;},attribute(){},userText:ui};
  const render=runInNewContext(source+'\npersonalReviewForm',scope);
  const assignment={
    round_id:'demo-round',rubric_version:'v2',asset_hash:'a'.repeat(64),history:[],rubrics,
    runs:[{run_id:'run-a',test_type:'incline',condition:'base',seed:0,artifacts:[
      {artifact_id:'video-a',filename:'clip_visual.mp4',artifact_type:'video'}]}],
  };
  const form=render('asset',assignment);
  const picks=form.children.find(child=>child.cls==='review-fields').children.find(child=>child.cls==='personal-picks');
  assert.equal(picks.children.length,2);   // heading and hint only
  const scene={run_id:'run-a',artifact_id:'video-a',seconds:7.5};
  assert.equal(form.addScene('incline_slide',scene),true);
  assert.equal(form.addScene('incline_slide',scene),true);
  form.addScene('not_settling',scene);
  const saved=()=>JSON.parse(JSON.stringify(drafts.get('personal:demo-round:asset')));
  assert.deepEqual(saved().reasons,['incline_slide','not_settling']);
  assert.deepEqual(saved().reason_evidence.map(link=>link.reason).sort(),['incline_slide','not_settling']);
  assert.ok(saved().reason_evidence.every(link=>link.artifact_id==='video-a'&&link.seconds===7.5));
  assert.equal(saved().outcome,null);
  assert.equal(picks.children.length,4);
  // Making the second reason the main one only changes the order.
  picks.children[3].children[0].children[2].action();
  assert.deepEqual(saved().reasons,['not_settling','incline_slide']);
  picks.children[2].children[0].children[3].action();
  assert.deepEqual(saved().reasons,['incline_slide']);
  assert.equal(saved().reason_evidence.length,1);
  assert.equal(form.children.at(-1).cls,'personal-review-actions');
  assert.equal(form.children.at(-1).children.at(-1).text,'제출 후 다음 미평가로');
  const reopened=render('asset',assignment);
  assert.equal(reopened.children.find(child=>child.cls==='review-fields').children.find(child=>child.cls==='personal-picks').children.length,3);
  const closed=render('asset',{...assignment,closed_at:'2026-12-01'});
  assert.equal(closed.addScene,undefined);
  assert.equal(closed.children.some(item=>item.cls==='personal-review-actions'),false);
  assert.equal(drafts.size,0);
});


test('a reopened round clears the old team verdict and discussion before displaying personal evidence',async()=>{
  const app=await readFile(new URL('../src/simasset_review/static/app.js',import.meta.url),'utf8');
  const code=app.slice(app.indexOf('function applyReviewVisibility('),app.indexOf('function independentPanel('));
  const protectedIds=[];
  const apply=runInNewContext(code+'\napplyReviewVisibility',{protectVariant:id=>protectedIds.push(id),renderStats(){}});
  const review={summary:{variant_id:'A',independent_review:true,details:{kind:'team_decision'},outcome:'pass',reviewer:'R'},
    history:[{outcome:'pass'}],discussions:[{note:'private'}]};
  apply(review,{active:false});
  assert.equal(review.summary.outcome,'pass');
  assert.equal(review.history.length,1);
  apply(review,{active:true});
  assert.equal(review.summary.outcome,null);
  assert.equal(review.summary.reviewer,null);
  assert.equal(review.summary.details,null);
  assert.equal(review.history.length+review.discussions.length,0);
  assert.deepEqual(protectedIds,['A','A']);
});
