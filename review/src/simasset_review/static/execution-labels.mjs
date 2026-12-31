import {extraKind} from './extra-review.mjs';
import {join,m,t,locale} from './i18n.mjs';
import {conditionLabel,engineNames,executionSettings,knownEngine} from './view-model.mjs';

import labels from './meeting/asset-names.json' with { type: 'json' };

// joint_motion is optional. Only an explicit per-joint closed endpoint or a verified
// versioned dictionary entry can assign a semantic direction. Zero is not always closed.
const parts={drawer:'서랍',door:'문',lid:'뚜껑',gripper:'그리퍼'};
export function jointAction(run,lang=locale().slice(0,2)){
  if(run.test_type!=='joint')return null;
  const match=/^(.+)_(low|high)(?:_contact)?$/u.exec(run.condition??run.config?.condition);
  if(!match)return null;
  const [,name,side]=match;
  const c=run.joint_target??run.config??run.raw_meta?.metrics??{};
  if((c.joint!=null&&c.joint!==name)||(c.side!=null&&c.side!==side))return null;
  const linear=c.unit==='mm';
  const measured=(linear||c.unit==='deg')&&Number.isFinite(c.start)&&Number.isFinite(c.goal);
  const hold=measured&&c.start===c.goal;
  const hash=run.asset_version??run.asset_hash??run.raw_meta?.usd_sha256;
  const verified=labels.jointActions?.[hash]?.[name];
  const declared=run.raw_meta?.joint_motion??run.joint_target?.motion;
  const def=declared??verified;
  if(def&&['low','high'].includes(def.closed_side)&&
    (!declared||declared.joint===name)&&(!verified||verified.closed_side===def.closed_side)&&
    (!run.asset_hash||hash===run.asset_hash)&&(!run.raw_meta?.usd_sha256||hash===run.raw_meta.usd_sha256)){
    const open=side!==def.closed_side;
    const part=Object.hasOwn(parts,def.kind)?t(parts[def.kind],{},lang):name;
    const phrase=hold?(open?'{part} 열린 위치 유지':'{part} 닫힌 위치 유지'):(open?'{part} 열기':'{part} 닫기');
    return {open:open&&!hold,label:t(phrase,{part},lang)};
  }
  if(!measured)return null;
  if(hold)return {open:false,label:t('{name} · 위치 유지',{name},lang)};
  const n=v=>Number(v.toPrecision(5));
  const path=n(c.start)+' → '+n(c.goal)+(linear?' mm':'°');
  return {open:false,label:t(linear?'{name} · 이동 {path}':'{name} · 회전 {path}',{name,path},lang)};
}

// Only joint tests use the suffix convention. Keep the full name and the stored ID intact.
export function conditionCaption(run,lang) {
  const value=run.condition ?? run.config?.condition;
  if(extraKind(run)==='parts' && run.test_type==='spin'){
    return t('본체만 회전',{},lang)+' · '+t(conditionLabel(value),{},lang);
  }
  const match=run.test_type==='joint' && /^(.+)_(low|high)(_contact)?$/u.exec(value);
  if(!match)return t(conditionLabel(value),{},lang);
  const [,name,side,contact]=match;
  return (jointAction(run,lang)?.label??(name+' '+t(side==='high'?'상한':'하한',{},lang)))+' · '+t(contact?'충돌 켬':'충돌 기본',{},lang);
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

// A publication records the version at the asset level. Never write display fields into a frozen run.
export function publishedCondition(run, publication, lang) {
  return conditionCaption({...run, asset_hash:publication?.asset_hash}, lang);
}
