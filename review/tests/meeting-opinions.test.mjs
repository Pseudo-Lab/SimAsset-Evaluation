import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  groupOpinions, highlightMemo, opinionMode, runDifferences, saveOpinionMode, relatedSentences, uniqueTopicRun,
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
