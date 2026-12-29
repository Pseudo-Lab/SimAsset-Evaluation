import {extraKind} from './extra-review.mjs';
import {join,m,t} from './i18n.mjs';
import {conditionLabel,engineNames,executionSettings,knownEngine} from './view-model.mjs';

// Only joint tests use the suffix convention. Keep the full name and the stored ID intact.
export function conditionCaption(run,lang) {
  const value=run.condition ?? run.config?.condition;
  if(extraKind(run)==='parts' && run.test_type==='spin'){
    return t('본체만 회전',{},lang)+' · '+t(conditionLabel(value),{},lang);
  }
  const match=run.test_type==='joint' && /^(.+)_(low|high)(_contact)?$/u.exec(value);
  if(!match)return t(conditionLabel(value),{},lang);
  const [,name,side,contact]=match;
  return name+' '+t(side==='high'?'상한':'하한',{},lang)+' · '+t(contact?'충돌 켬':'충돌 기본',{},lang);
}
export const conditionText=run=>()=>conditionCaption(run);

export function executionMetadata(run) {
  const [engine,version,variant,repeat,timestep,batch]=executionSettings(run);
  return [
    ['물리 엔진',engineNames[knownEngine(run)] ?? engine ?? m('엔진 미기록')],
    ['엔진 버전',version],
    ['엔진 변형',variant],
    ['반복 번호',repeat],
    ['물리 시간 간격',timestep===null?null:`${timestep} s`],
    ['원본 배치',batch],
  ];
}

export function executionLabels(run,{includeMissing=false}={}) {
  const [[,engine],[,version],...fields]=executionMetadata(run);
  const labels=[version===null && !includeMissing?engine:join(engine,' · ',m('버전 {value}',{value:version??m('미기록')}))];
  for(const [key,value] of fields) {
    if(value!==null || includeMissing)labels.push(join(m(key),' ',value??m('미기록')));
  }
  return labels;
}

export function executionLabelLine(run) {
  return join(...executionLabels(run).flatMap((label,i)=>i?[' · ',label]:[label]));
}
