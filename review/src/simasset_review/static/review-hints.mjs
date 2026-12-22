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

export function mountHint(host,load) {
  const toggle=document.createElement('button'), body=document.createElement('div');
  toggle.type='button';
  body.className='hint';body.setAttribute('role','status');
  const state=open=>{
    toggle.setAttribute('aria-expanded',String(open));
    setText(toggle,open?local('힌트 닫기','Hide hint'):local('AI 힌트 보기','Show AI hint'));
    body.hidden=!open;
  };
  state(false);
  let pending, result;
  toggle.onclick=async()=>{
    if(!body.hidden){state(false);pending?.abort();pending=null;return;}
    state(true);
    if(result)return;
    const task=pending=new AbortController();
    setText(body,local('측정값을 살펴보고 있습니다.','Checking measurements…'));
    try{
      const data=await load(task.signal);
      if(pending!==task||!host.isConnected)return;
      const heading=document.createElement('strong'), question=document.createElement('p');
      heading.textContent=[data.test,data.condition,'seed '+data.seed,data.metric+' = '+data.value+' '+data.unit].join(' · ');
      setText(question,prompts[data.test]);
      body.replaceChildren(heading,question);
      result=data;
    }catch(error){
      if(pending!==task)return;
      setText(body,error.status===422?local('참고할 측정값이 없습니다.','No measurements available.'):
        local('지금은 힌트를 불러올 수 없습니다. 내 평가에는 영향이 없습니다.','Hint unavailable. Your review is unchanged.'));
    }
  };
  const note=document.createElement('small');
  setText(note,local('열면 검사 종류와 수치·단위만 OpenAI에 보내 확인할 항목을 고릅니다.',
    'On request, only test types, metrics, values and units go to OpenAI to select a check.'));
  host.append(toggle,note,body);
}
