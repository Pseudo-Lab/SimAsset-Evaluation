import {testLabel,conditionLabel} from './view-model.mjs';
import {setText} from './i18n.mjs';

const local = (ko,en) => () => document.documentElement.lang === 'en' ? en : ko;
const prompts = {
  drop: local('첫 접촉 전후에 물체가 놓인 높이와 튀어 오르는 장면을 비교해 보세요.', 'Compare the initial height with the first contact and rebound.'),
  incline: local('빗면에서 미끄러짐과 구름이 바뀌는 구간이 있나요?', 'Does the object switch between sliding and rolling?'),
  settle: local('마지막 구간에서도 떨림이나 이동이 이어지나요?', 'Is there still movement or vibration near the end?'),
  spin: local('회전축이 처음 방향에서 벗어나는 순간을 찾아보세요.', 'Check when the rotation axis departs from its initial direction.'),
  pick: local('들어 올릴 때와 옮길 때 집게와 물체 사이가 달라지나요?', 'Compare the gripper gap during lift and transport.'),
  probe: local('탐침이 들어간 깊이와 실제 빈 공간을 비교해 보세요.', 'Compare the probe depth with the visible opening.'),
};

export function mountHint(host,load,counts={},team,openRun) {
  const toggle=document.createElement('button'), body=document.createElement('div');
  toggle.type='button';
  body.className='hint';body.setAttribute('role','status');
  const state=open=>{
    toggle.setAttribute('aria-expanded',String(open));
    setText(toggle,open?local('AI 의견 접기 ▴','Hide AI comparison ▴'):local('AI 의견 비교 ▾','Compare AI assessment ▾'));
    body.hidden=!open;
  };
  state(false);
  let pending;
  toggle.onclick=async()=>{
    if(!body.hidden){state(false);pending?.abort();pending=null;return;}
    state(true);

    const task=pending=new AbortController();
    setText(body,local('측정값을 살펴보고 있습니다.','Checking measurements…'));
    try{
      const data=await load(task.signal);
      if(pending!==task||!host.isConnected)return;
      const heading=document.createElement('strong'), question=document.createElement('p');
      const context=document.createElement('p');
      setText(context,()=>[local(testLabel(data.test),data.test)(),local(conditionLabel(data.condition),data.condition)(),
        'seed '+data.seed].join(' · '));
      heading.textContent=data.metric+' = '+data.value+' '+data.unit;
      setText(question,prompts[data.test]);
      const human=document.createElement('div'), ai=document.createElement('div');
      const title=document.createElement('strong'),summary=document.createElement('p');
      const label={pass:local('통과','Pass'),fail:local('불통과','Fail'),inconclusive:local('보류','Hold')};
      const decision=label[team]??local('미확정','Pending');
      setText(title,()=>local('팀 결론 · ','Team decision · ')()+decision());
      setText(summary,()=>Object.entries(label).map(([key,name])=>name()+' '+(counts[key]??0)).join('   ·   '));
      human.append(title,summary);
      const observation=document.createElement('strong');
      const threshold=data.unit==='s'?local('정지 시간 기준','Settling limit'):local('집기 기준안','Draft grasp limit');
      const verdict=data.assessment==='exceeds'?local('초과','exceeded'):local('이내','met');
      setText(observation,()=>data.assessment==='insufficient'
        ?local('AI 의견 · 수치만으로 판단하기 어렵습니다','AI · Insufficient numeric evidence')()
        :'AI · '+threshold()+' '+data.limit+' '+data.unit+' '+verdict());
      const link=document.createElement('button');
      link.type='button';
      setText(link,local('근거 실행 보기','View source run'));
      link.onclick=()=>openRun(data.run_id);
      ai.append(observation,heading,context,question,link);
      body.replaceChildren(human,ai);
    }catch(error){
      if(pending!==task)return;
      setText(body,error.status===422?local('참고할 측정값이 없습니다.','No measurements available.'):
        local('AI 의견을 불러오지 못했습니다. 팀 결론은 그대로입니다.','Assessment unavailable. The team decision is unchanged.'));
    }
  };
  const note=document.createElement('small');
  setText(note,local('열면 검사명·지표·수치·단위만 OpenAI로 보냅니다. 영상은 직접 확인해 주세요.',
    'Only tests, metrics, values and units go to OpenAI on request. Review footage separately.'));
  host.append(toggle,note,body);
}
