// These are discussion prompts, not conclusions or inferred measurements.
const prompts = {
  관통: ['max_pen','관통은 순간적인가요? 접촉 후에도 지속되나요?', 'Does penetration persist after contact?'],
  질량: [null,'질량과 밀도를 뒷받침할 자료가 있나요?', 'What supports the mass and density values?'],
  미끄러짐: ['z','미끄러진 거리와 실제 움직임이 일치하나요?', 'Does the measured slip match the motion?'],
  probe: ['ball_z_mm','충돌 형상에서도 홈이 열려 있나요?', 'Is the cavity open in the collision shape?'],
  pick: ['grip_z_mm','집게와 물체가 함께 올라가나요?', 'Does the object rise with the gripper?'],
  drop: ['max_pen','바닥에 닿는 순간 관통이 얼마나 발생하나요?', 'How deep is penetration at contact?'],
  settle: ['z','놓은 뒤에도 높이가 계속 변하나요?', 'Does height keep changing at rest?'],
  incline: ['z','물체가 미끄러지나요, 굴러가나요?', 'Does it slide or roll?'],
  spin: ['z','회전 중 중심축이 흔들리나요?', 'Does the spin axis wobble?'],
  접촉: ['pad_contacts','접촉 지점이 영상과 일치하나요?', 'Do the contact points match the video?'],
};
export function topicGuide(group, test, english = false, cohort) {
  if (!group?.key) return null;
  const key = group.key.startsWith('scene:') ? group.key.slice(6)
    : ({'홈 검사':'probe',RG6:'pick',RHP12:'pick',회전:'spin',떨림:'settle'})[group.key] ?? group.key;
  const prompt = prompts[key];
  if (!prompt) return null;
  const matchingRun = !group.runs?.length || group.runs.some((run) => run.test_type === test);
  const matchingTest = !['pick', 'probe', 'drop', 'settle', 'incline', 'spin'].includes(key) || key === test;
  const chart = !matchingRun || !matchingTest ? null
    : key === '관통' && test === 'pick' ? 'pad_pen_mm' : prompt[0];
  let question = prompt[english ? 2 : 1];
  if (key === '질량') {
    const measured = cohort?.physics?.mass_kg;
    const sample = cohort?.seeds?.find((row) => row.run_id === cohort.run_id)?.metrics?.mass_kg;
    const mass = measured ?? (sample?.status === 'ok' ? sample : null);
    if (Number.isFinite(mass?.value) && mass.value > 0 && (mass.unit == null || mass.unit === 'kg')) {
      const value = Number(mass.value.toPrecision(6));
      question = english ? 'Is a mass of ' + value + ' kg plausible?' : '질량 ' + value + ' kg은 타당한가요?';
    }
  }
  return {chart, question};
}
