import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {runInNewContext} from 'node:vm';
import {t} from '../src/simasset_review/static/i18n.mjs';
import {observationReasonLabels,personalReasonOptions,reasonEvidenceChoices,reasonEvidenceChannel,
  selectedReasonEvidence} from '../src/simasset_review/static/personal-review-reasons.mjs';

test('all eight observations have English names and old reason keys stay editable',()=>{
  assert.equal(Object.keys(observationReasonLabels).length,8);
  for(const label of Object.values(observationReasonLabels))assert.notEqual(t(label,{},'en'),label);
  assert.deepEqual(personalReasonOptions(['drop:base','gap_blocked']).slice(-2),['other_observation','drop:base']);
});

test('reason links keep distinct times for one run and retain the difference between zero and no time',()=>{
  const runs=[{run_id:'a',test_type:'drop',condition:'base'},{run_id:'b',test_type:'pick',condition:'RG6'}];
  assert.deepEqual(reasonEvidenceChoices(runs,'drop:base'),runs.slice(0,1));
  assert.deepEqual(reasonEvidenceChoices(runs,'gap_blocked'),runs);
  assert.equal(reasonEvidenceChannel(runs[0],{artifact_type:'trajectory',filename:'timeseries_pick.csv'}),null);
  const items=[
    {reason:'gap_blocked',run_id:'a',artifact_id:'f',seconds:0},
    {reason:'gap_blocked',run_id:'a',artifact_id:'f',seconds:null},
    {reason:'persistent_motion',run_id:'a',artifact_id:'f',seconds:1},
    {reason:'gap_blocked',run_id:'a',artifact_id:'',seconds:null},
  ];
  assert.deepEqual(selectedReasonEvidence(['gap_blocked'],items),items.slice(0,2));
});

test('the personal form places a collapsed evidence editor immediately below its selected reason',async()=>{
  const app=await readFile(new URL('../src/simasset_review/static/app.js',import.meta.url),'utf8');
  const source=app.slice(app.indexOf('function personalReviewForm('),app.indexOf('function appendPersonalHistory('));
  function node(tag,text,cls){
    return {tag,text,cls,children:[],dataset:{},events:{},isConnected:true,
      get valueAsNumber(){return this.value===''?NaN:Number(this.value);},
      append(...children){this.children.push(...children);},
      insertBefore(child,before){this.children.splice(this.children.indexOf(before),0,child);},
      replaceChildren(...children){this.children=children;},
      addEventListener(name,listener){this.events[name]=listener;},
      setAttribute(){},querySelectorAll(){return [];},focus(){}};
  }
  const ui=(tag,value,cls)=>node(tag,value,cls);
  const m=(key,params={})=>()=>t(key,params,'en');
  const join=(...parts)=>()=>parts.map(part=>typeof part==='function'?part():part).join('');
  const writer={name:'Reviewer',reviewer_id:'demo'};
  let selected=['gap_blocked'];
  let slots;
  const verdictFields=(_,options)=>{
    slots=new Map(options.options.map(reason=>{
      const row=node('div');row.append(node('label',reason));return [reason,row];
    }));
    const reasons=node('fieldset');reasons.append(...slots.values());
    return {nodes:[reasons],reasonSlots:slots,sync:()=>({outcome:'pass',reasons:selected,memo:''})};
  };
  const scope={node,ui,m,t:(...args)=>t(args[0],args[1],'en'),join,verdictFields,
    session:{writer},personalDrafts:new Map(),dirtyRuns:new Set(),reviewerField:()=>({label:node('label')}),
    personalReasonOptions,reasonEvidenceChoices,reasonEvidenceChannel,selectedReasonEvidence,
    testLabel:value=>value,conditionLabel:value=>value,conditionReason:()=>'',reasonLabel:value=>value,
    seriesChannels:{},appendPersonalHistory(){},publicationPanel:()=>node('section'),
    button:(value,action)=>({text:value,action}),option:(label,value)=>node('option',{label,value}),
    setText:(element,value)=>{element.text=value;},attribute(){},userText:ui};
  const form=runInNewContext(source+'\npersonalReviewForm',scope)('asset',{
    round_id:'demo-round',rubric_version:'v1',asset_hash:'a'.repeat(64),
    history:[{review_id:'review',reasons:['gap_blocked'],reason_evidence:[
      {reason:'gap_blocked',run_id:'run-a',artifact_id:'video-a',seconds:0},
    ]}],
    runs:[{run_id:'run-a',test_type:'drop',condition:'base',seed:0,artifacts:[
      {artifact_id:'video-a',filename:'clip_visual.mp4',artifact_type:'video'},
    ]}],
  });
  const [label,details]=slots.get('gap_blocked').children;
  assert.equal(label.tag,'label');
  assert.equal(details.tag,'details');
  assert.equal(details.hidden,false);
  assert.ok(!details.open);
  assert.equal(details.children[0].text(),'drop · base · Clip 0 s');
  assert.equal(slots.get('persistent_motion').children[1].hidden,true);
  selected=[];
  form.events.input();
  assert.equal(details.hidden,true);
  assert.equal(details.children[1].disabled,true);
  selected=['gap_blocked'];
  form.events.input();
  assert.equal(details.hidden,false);
  assert.equal(details.children[0].text(),'drop · base · Clip 0 s');
  assert.equal(form.children.at(-1).cls,'personal-review-actions');
  assert.equal(form.children.find(child=>child.cls==='personal-execution-info').tag,'details');
});
