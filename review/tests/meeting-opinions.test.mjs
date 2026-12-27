import { test } from 'node:test';
import assert from 'node:assert/strict';
import { topicGuide } from '../src/simasset_review/static/meeting/topic.mjs';
import {
  groupOpinions, highlightMemo, opinionMode, runDifferences, saveOpinionMode, relatedSentences, uniqueTopicRun,
  topicEvidence, issueRecord, mountIssueRecord, groupedOpinions, copyIssueRecord, relatedTestOpinions,
} from '../src/simasset_review/static/meeting/opinions.mjs';

const runs = [
  { run_id: 'one', test_type: 'drop', condition: 'base', seed: 0 },
  { run_id: 'two', test_type: 'drop', condition: 'tilt30', seed: 1 },
  { run_id: 'three', test_type: 'drop', condition: 'base', seed: 2 },
];

test('grouping keeps original opinions and an explicit bucket for missing memos', () => {
  const item = { memo: 'RG6로 관통이 없었고 홈 검사에서 무게를 확인했습니다.', outcome: 'pass' };
  const other = { memo: '바닥을 파고듭니다.', reasons: ['penetration'], outcome: 'fail' };
  const blank = { outcome: 'inconclusive' };
  const opinions = [item, other, blank];
  assert.equal(groupOpinions(opinions, runs, 'reviewer')[0].items, opinions);
  const issues = groupOpinions(opinions, runs, 'issue', () => '깊은 관통');
  assert.deepEqual(issues.find((g) => g.key === '관통').items, [item, other]);
  assert.deepEqual(issues.find((g) => g.key === '').items, [blank]);
  assert.deepEqual(issues.find((g) => g.key === '질량').items, [item]);
  assert.deepEqual(issues.find((g) => g.key === 'RG6').items, [item]);
  const tests = groupOpinions(opinions, runs, 'test');
  assert.equal(tests.find((g) => g.key === 'probe').items[0], item);
  assert.equal(tests.find((g) => g.key === 'pick').items[0], item);
  assert.deepEqual(tests.find((g) => g.key === '').items, [other, blank]);
});

test('only directly cited runs contribute seeds and conditions, including zero', () => {
  const a = { evidence_points: [{ run_id: 'one' }, { run_id: 'one' }] };
  const b = { reasons: ['drop:base'], memo: '낙하' };
  const c = { evidence_points: [{ run_id: 'two' }] };
  const d = { evidence_points: [{ run_id: 'unknown' }] };
  const [group] = groupOpinions([a, b, c, d], runs, 'test');
  assert.deepEqual(group.items, [a, b, c]);
  assert.deepEqual(group.runs, runs.slice(0, 2));
  assert.deepEqual(runDifferences(group.runs), ['검사 조건이 다릅니다.', '시드가 다릅니다.']);
  assert.deepEqual(runDifferences(groupOpinions([a, b], runs, 'test')[0].runs), []);
});

test('highlighting keeps the exact text including markup, punctuation and newlines', () => {
  const original = '<b>RG6</b>\n관통이 없습니다. RG60 [a.b]';
  const target = {
    ownerDocument: { createElement: () => ({}) },
    replaceChildren(...parts) { this.parts = parts; },
  };
  highlightMemo(target, original, ['RG6', '관통', '[a.b]']);
  assert.equal(target.parts.map((p) => p.textContent ?? p).join(''), original);
  assert.deepEqual(target.parts.filter((p) => p.textContent).map((p) => p.textContent), ['RG6', '관통', '[a.b]']);
});

test('preferences accept only supported modes and tolerate unavailable storage', () => {
  const previous = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
  const values = new Map();
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true, value: { getItem: (key) => values.get(key), setItem: (key, value) => values.set(key, value) },
  });
  try {
    assert.equal(opinionMode(), 'reviewer');
    saveOpinionMode('issue');
    assert.equal(opinionMode(), 'issue');
    saveOpinionMode('unknown');
    assert.equal(opinionMode(), 'issue');
    delete globalThis.localStorage;
    assert.equal(opinionMode(), 'reviewer');
    saveOpinionMode('test');
  } finally {
    if (previous) Object.defineProperty(globalThis, 'localStorage', previous);
    else delete globalThis.localStorage;
  }
});

test('different tests do not count as a condition or seed mismatch', () => {
  assert.deepEqual(runDifferences([runs[0], {test_type:'probe',condition:'hull',seed:1}]), []);
  for (const test of ['pick', 'probe', 'drop', 'settle', 'incline', 'spin']) {
    const cited = runs.map((run) => ({ ...run, test_type: test }));
    assert.deepEqual(runDifferences(cited), ['검사 조건이 다릅니다.', '시드가 다릅니다.']);
    assert.equal(topicGuide({ key: test }, test === 'drop' ? 'pick' : 'drop').chart, null);
  }
  assert.equal(topicGuide({ key: '관통', runs }, 'pick').chart, null);
});

test('mass questions use only a real value from the selected run and retain a generic fallback', () => {
  const question = (value, unit = 'kg') => topicGuide({ key: '질량' }, 'pick', false, {
    physics: { mass_kg: { value, unit } },
  }).question;
  assert.equal(question(2.4), '질량 2.4 kg은 타당한가요?');
  assert.equal(question(0.152), '질량 0.152 kg은 타당한가요?');
  for (const value of [null, undefined, -1, 0, '2.4', NaN, Infinity]) {
    assert.equal(question(value), topicGuide({ key: '질량' }, 'pick').question);
  }
  assert.equal(question(2.4, 'g'), topicGuide({ key: '질량' }, 'pick').question);
  const cohort = { run_id: 'one', seeds: [
    { run_id: 'two', metrics: { mass_kg: { value: 7, unit: 'kg', status: 'ok' } } },
    { run_id: 'one', metrics: { mass_kg: { value: 1.7, unit: 'kg', status: 'ok' } } },
  ] };
  assert.equal(topicGuide({ key: '질량' }, 'pick', true, cohort).question, 'Is a mass of 1.7 kg plausible?');
  assert.equal(topicGuide({ key: '관통' }, 'pick', false, cohort).question, topicGuide({ key: '관통' }, 'pick').question);
});

test('related test opinions retain a scene-only reviewer and exclude primary or unrelated opinions', () => {
  const pick = { run_id: 'pick', test_type: 'pick', condition: 'rg6_160', seed: 0 };
  const other = { ...pick, condition: 'rhp12_106', run_id: 'other' };
  const primary = { memo: '질량이 무거워 들어 올리지 못했습니다.' };
  const original = 'rg6 파지 들기 실패(F4, lift) — 그리퍼 조건 한계로 판단, 에셋 형상·물성 문제 없음.';
  const grip = { memo: original + ' 홈 검사 결과는 정상입니다.' };
  const scene = { evidence_points: [{ run_id: 'pick', seconds: 1 }, { run_id: 'other', seconds: 2 }] };
  const unrelated = { memo: '낙하 시 관통이 보입니다.' };
  const opinions = [primary, grip, scene, unrelated];
  const all = [...runs, pick, other];
  const group = groupOpinions(opinions, all, 'issue').find((g) => g.key === '질량');
  const related = relatedTestOpinions(opinions, all, group, pick);
  assert.deepEqual(related.items, [grip, scene]);
  assert.equal(relatedSentences(grip.memo, related.terms), original);
  assert.deepEqual(topicEvidence(scene, { mode: 'test', group: related }, all).points, scene.evidence_points);
  assert.equal(relatedTestOpinions(opinions, all, { ...group, runs: [runs[0]] }, pick), null);
});

test('extracts original sentences without splitting decimals or losing negation', () => {
  const text = '외형은 정상입니다. 0.917초에 관통 15.11 mm가 보입니다. 다만 판정에서 제외했습니다. 질량은 1 kg입니다.';
  assert.equal(relatedSentences(text, ['관통']), '0.917초에 관통 15.11 mm가 보입니다.\n다만 판정에서 제외했습니다.');
  assert.equal(relatedSentences('첫 문장.\n관통은 없었다. 다른 내용.', ['관통']), '관통은 없었다.');
  assert.equal(relatedSentences('No penetration at 0.2 s. Another observation.', ['penetration']), 'No penetration at 0.2 s.');
  assert.equal(relatedSentences(text, ['RG6']), text);
  assert.equal(relatedSentences(text, []), text);
});

test('only a unique cited run for every matching opinion can be followed', () => {
  const cited = { memo: '낙하', evidence_points: [{ run_id: 'one' }] };
  const another = { memo: '낙하', evidence_points: [{ run_id: 'two' }] };
  const match = (items) => uniqueTopicRun(groupOpinions(items, runs, 'test')[0]);
  assert.equal(match([cited]), runs[0]);
  assert.equal(match([cited, another]), null);
  assert.equal(match([cited, { memo: '낙하' }]), null);
  assert.equal(match([{ reasons: ['drop:base'] }]), null);
  const wrong = { memo: 'RG6', evidence_points: [{ run_id: 'one' }] };
  assert.equal(uniqueTopicRun(groupOpinions([wrong], runs, 'issue')[0]), null);
});

test('unrelated cavity and gripper notes do not enter the penetration excerpt', () => {
  const drop = '떨어뜨리기 · 30° 기울여 놓기 : akita bowl 물성상 탄성 있게 밑면이 들어갈 수 없는 구조인데 bowl의 지지면이 탄성 있게 기울어질 때 바닥에 파고드는 것이 보인다.';
  const memo = drop + ' 홈 검사 · 단일 볼록체 : 홈에 물체가 들어가지 않는다.';
  const second = '떨어뜨리기 순간 관통 약 15 mm는 1 m 낙하 공통 기준선이라 판정 근거에서 제외.';
  const other = 'rg6 파지 들기 실패(F4, lift) — 그리퍼 조건 한계로 판단, 에셋 형상·물성 문제 없음. 홈 검사 볼록 분해 통과(구멍 보존). ' +
    second + ' 영상: 그리퍼가 테두리를 잡았으나 그릇이 바닥에서 들리지 않음.';
  const group = groupOpinions([{ memo }, { memo: other }], [], 'issue').find((g) => g.key === '관통');
  assert.equal(relatedSentences(memo, group.terms), drop);
  assert.equal(relatedSentences(other, group.terms), second);
  assert.equal(relatedSentences('관통이 보였다. 하지만 이 관찰만으로 판정하기 어렵다. 홈 검사에서는 문제가 없었다.', group.terms),
    '관통이 보였다.\n하지만 이 관찰만으로 판정하기 어렵다.');
});

test('issue evidence requires an exact authored reason link, including artifact and timestamp', () => {
  const point = { run_id: 'one', artifact_id: 'clip', seconds: 0 };
  const probe = { test_type: 'probe', run_id: 'probe', seed: 0, condition: 'single_hull' };
  const another = { run_id: 'probe', artifact_id: 'cavity', seconds: 1 };
  const item = {
    memo: '관통이 보인다. 홈 검사 중 물체가 들어가지 않는다.',
    reasons: ['penetration', 'gap_filled'],
    evidence_points: [point, { ...point, seconds: 0.5 }, { ...point, artifact_id: 'other' }, another],
    reason_evidence: [{ ...point, reason: 'penetration' }, { ...another, reason: 'gap_filled' }],
  };
  const allRuns = [...runs, probe];
  const group = groupOpinions([item], allRuns, 'issue', (id) => id).find((g) => g.key === '관통');
  assert.deepEqual(group.runs, [runs[0]]);
  const topic = { group, mode: 'issue' };
  assert.deepEqual(topicEvidence(item, topic, allRuns), { runs: [runs[0]], points: [point], reasons: ['penetration'] });
  assert.deepEqual(topicEvidence({ ...item, reason_evidence: [] }, topic, allRuns).points, []);
  assert.deepEqual(topicEvidence(item, { group: { key: 'probe' }, mode: 'test' }, allRuns).points, [another]);
});

test('issue records are isolated by round, variant, hash and topic and can be cleared', () => {
  const shared = { round_id: 'round', variant_id: 'asset', asset_hash: 'hash' };
  const group = { key: '관통' };
  assert.equal(issueRecord(shared, group, 'adopt'), 'adopt');
  for (const key of Object.keys(shared)) assert.equal(issueRecord({ ...shared, [key]: 'other' }, group), undefined);
  assert.equal(issueRecord(shared, { key: '질량' }), undefined);
  assert.equal(issueRecord(shared, group, 'exclude'), 'exclude');
  assert.equal(issueRecord(shared, group, 'defer'), 'defer');
  assert.equal(issueRecord(shared, group, null), undefined);
});

test('grouped views distinguish asset verdicts without inferring a position from the memo', () => {
  const fail = { outcome: 'fail', memo: '해당 장면은 판정에서 제외.' };
  const pass = { outcome: 'pass', memo: '기준 초과를 확인함.' };
  const hold = { outcome: 'inconclusive' };
  const scene = { outcome: 'pass', evidence_points: [{ run_id: 'one', artifact_id: 'clip', seconds: 0 }] };
  const items = [pass, hold, fail, scene];
  for (const mode of ['issue', 'test']) {
    const groups = groupedOpinions(items, mode);
    assert.deepEqual(groups.map((g) => g.items), [[fail], [pass, scene], [hold]]);
    assert.equal(groups[1].label, '에셋 통과 · 2명');
  }
  assert.equal(groupedOpinions(items, 'reviewer')[0].items, items);
});

test('a scene without a memo or linked reason remains visible by its own test', () => {
  const point = { run_id: 'one', artifact_id: 'clip', seconds: 0 };
  const item = { outcome: 'fail', evidence_points: [point] };
  const [group] = groupOpinions([item], runs, 'issue');
  assert.equal(group.key, 'scene:drop');
  assert.deepEqual(group.items, [item]);
  assert.deepEqual(topicEvidence(item, { mode: 'issue', group }, runs).points, [point]);
  assert.equal(topicGuide(group, 'drop').chart, 'max_pen');
  assert.equal(topicEvidence(item, { mode: 'issue', group: { key: '관통' } }, runs).points.length, 0);
  const linked = { ...item, reasons: ['penetration'], reason_evidence: [{ ...point, reason: 'penetration' }] };
  assert.deepEqual(groupOpinions([linked], runs, 'issue').map((g) => g.key), ['관통']);
});

test('recopying a record replaces only the previously copied, unedited block', () => {
  const draft = { text: '기존 기록' };
  const group = { key: '관통' };
  const first = '쟁점 기록 · 관통 · 제외\n반대 의견: 다른 조건에서 재검사\n제외 사유: 기준 내';
  const second = '쟁점 기록 · 관통 · 보류\n반대 의견: 재검사';
  assert.equal(copyIssueRecord(draft, group, first), '기존 기록\n' + first);
  assert.equal(copyIssueRecord(draft, group, first), '기존 기록\n' + first);
  draft.text += '\n다른 기록';
  assert.equal(copyIssueRecord(draft, group, second), '기존 기록\n' + second + '\n다른 기록');
  draft.text = draft.text.replace('재검사', '사용자 수정');
  assert.equal(copyIssueRecord(draft, group, first), '기존 기록\n' + second.replace('재검사', '사용자 수정') + '\n다른 기록\n' + first);
});

test('copying a decision is explicit and includes only the selected issue', () => {
  const element = () => ({
    dataset: {}, children: [], setAttribute() {},
    append(child) { this.children.push(child); },
    querySelectorAll() { return this.children.filter((child) => child.dataset.choice); },
  });
  const host = element();
  const shared = { round_id: 'round', variant_id: 'asset', asset_hash: 'hash' };
  const group = { key: '관통', label: '관통' };
  const copied = [];
  globalThis.document = { createElement: element };
  try {
    mountIssueRecord(host, shared, group, (line) => copied.push(line));
    const [, adopt, exclude, , transfer] = host.children[0].children;
    assert.equal(transfer.hidden, true);
    adopt.onclick();
    exclude.onclick();
    assert.deepEqual(copied, []);
    assert.equal(transfer.hidden, false);
    transfer.onclick();
    assert.deepEqual(copied, ['쟁점 기록 · 관통 · 제외']);
    exclude.onclick();
    assert.equal(transfer.hidden, true);
    transfer.onclick();
    assert.equal(copied.length, 1);
    const notes = host.children[0].children.at(-1);
    const dissent = notes.children[1].children[0];
    const exclusion = notes.children[2].children[0];
    dissent.value = '조건을 다시 확인';
    dissent.oninput();
    exclusion.value = '다른 시드';
    exclusion.oninput();
    exclude.onclick();
    const next = element();
    mountIssueRecord(next, shared, group, (line) => copied.push(line));
    next.children[0].children[4].onclick();
    assert.equal(copied.at(-1), '쟁점 기록 · 관통 · 제외\n반대 의견: 조건을 다시 확인\n제외 사유: 다른 시드');
    assert.equal(next.children[0].children.at(-1).children[1].children[0].value, '조건을 다시 확인');
  } finally {
    delete globalThis.document;
  }
});

test('the mounted selector initializes and switches between all three modes', async () => {
  const {mountOpinionGroups} = await import('../src/simasset_review/static/meeting/opinions.mjs');
  const el = () => ({
    children: [], dataset: {}, classList: {add() {}}, setAttribute() {},
    append(item) { this.children.push(item); },
    replaceChildren(...items) { this.children = items; },
  });
  const host = el(), states = [];
  const explicit = [];
  globalThis.document = {createElement: el};
  globalThis.Option = class {constructor(label,key) {this.label=label;this.value=key;}};
  try {
    mountOpinionGroups(host,{opinions:[{memo:'RG6'}, {memo:'낙하 관통'}],runs:[],
      render:(items, terms, group, changed) => {
        states.push(items.length);
        explicit.push(changed);
      }});
    const [buttons,select,notice] = host.children;
    for (const b of buttons.children) b.onclick();
    assert.deepEqual(states,[2,2,1,1]);
    assert.deepEqual(explicit,[false,false,false,false]);
    select.selectedIndex = 1;
    select.onchange();
    assert.equal(explicit.at(-1),true);
    assert.equal(select.hidden,false);
    assert.match(notice.textContent,/여러 항목/);
  } finally {
    delete globalThis.document;
    delete globalThis.Option;
  }
});
