import { t } from '../i18n.mjs';
import { testLabel } from '../view-model.mjs';
import { searchText } from '../unicode.mjs';

const modes = { reviewer: '평가자별', test: '검사별', issue: '쟁점별' };
const preference = 'simasset-opinion-mode';

export function opinionMode() {
  try {
    const saved = localStorage.getItem(preference);
    if (Object.hasOwn(modes, saved)) return saved;
  } catch {
    // Preferences are optional in private browsing.
  }
  return 'reviewer';
}

export function saveOpinionMode(mode) {
  if (!Object.hasOwn(modes, mode)) return;
  try {
    localStorage.setItem(preference, mode);
  } catch {
    // The current selection still works without storage.
  }
}

const testTerms = {
  pick: ['집기', '집어 옮기기', '파지', '그리퍼', 'RG6', 'RHP12', 'pick', 'grasp', 'gripper'],
  probe: ['홈 검사', '홈검사', '탐침', 'probe', 'cavity'],
  drop: ['낙하', '떨어뜨리기', 'drop'],
  spin: ['회전', '스핀', 'spin'],
  incline: ['빗면', 'incline'],
  settle: ['가만히 두기', '안착', 'settle'],
};
const issueTerms = {
  관통: ['관통', '파고드', '파고들', '파고든', 'penetration'],
  질량: ['질량', '무게', 'mass', 'weight'],
  '홈 검사': testTerms.probe,
  RG6: ['RG6'],
  RHP12: ['RHP12'],
  미끄러짐: ['미끄러짐', '미끄러', 'slip', 'slide'],
  떨림: ['떨림', '떨리', 'jitter'],
  접촉: ['접촉', 'contact'],
  회전: ['회전', 'rotation'],
};
const issueTags = { penetration: '관통', mass_only: '질량', gap_filled: '홈 검사' };

function pattern(terms) {
  const choices = terms.filter(Boolean).sort((a, b) => b.length - a.length).map((term) => {
    const escaped = term.replace(/[.*+?^$(){}|[\]\\]/g, '\\$&');
    return /^[a-z0-9]+$/i.test(term) ? '\\b' + escaped + '\\b' : escaped;
  });
  return choices.length ? new RegExp(choices.join('|'), 'giu') : null;
}

export function highlightMemo(element, text, terms = []) {
  const matches = pattern(terms);
  element.textContent = text;
  if (!matches) return;
  let offset = 0;
  const nodes = [];
  for (const match of text.matchAll(matches)) {
    const mark = element.ownerDocument.createElement('mark');
    mark.textContent = match[0];
    nodes.push(text.slice(offset, match.index), mark);
    offset = match.index + match[0].length;
  }
  if (nodes.length) element.replaceChildren(...nodes, text.slice(offset));
}

// Return only verbatim spans. A period inside 0.917 or 15.11 is not a break.
// Keep a nearby correction or negation with the sentence it qualifies.
export function relatedSentences(text, terms) {
  const matches = pattern(terms);
  if (!matches) return text;
  const sentences = [];
  const boundaries = /[.!?。！？]+[”’"')\]]*(?=\s|$)|[\r\n]+/gu;
  let start = 0;
  for (const match of text.matchAll(boundaries)) {
    const end = match.index + match[0].length;
    const sentence = text.slice(start, end).trim();
    if (sentence) sentences.push(sentence);
    start = end;
  }
  if (text.slice(start).trim()) sentences.push(text.slice(start).trim());
  const selected = new Set();
  const qualifier = /^(?:다만|하지만|그러나|반면|그렇지만|단,|아니|but\b|however\b|not\b|except\b)|않[았는음]|아니[다라]|아님|없[었는음]|제외|무관|\b(?:not|never|no|without)\b/iu;
  sentences.forEach((sentence, index) => {
    matches.lastIndex = 0;
    if (!matches.test(sentence)) return;
    selected.add(index);
    if (index && qualifier.test(sentences[index - 1])) selected.add(index - 1);
    if (index + 1 < sentences.length && qualifier.test(sentences[index + 1])) selected.add(index + 1);
  });
  if (!selected.size || selected.size === sentences.length) return text;
  return sentences.filter((_, index) => selected.has(index)).join('\n');
}

export function uniqueTopicRun(group) {
  if (!group?.key || group.runs.length !== 1 || group.linkedItems?.size !== group.items.length) return null;
  const run = group.runs[0];
  if (group.key === '홈 검사' && run.test_type !== 'probe') return null;
  if (group.key === 'RG6' && run.condition !== 'rg6_160') return null;
  if (group.key === 'RHP12' && run.condition !== 'rhp12_106') return null;
  return run;
}

// Only cited runs carry a seed. A condition tag or a keyword can identify a
// test without identifying which execution the reviewer watched.
export function citedRuns(item, runs) {
  const ids = new Set((item.evidence_points ?? []).map((point) => point.run_id));
  for (const link of item.reason_evidence ?? []) {
    if (item.reasons?.includes(link.reason)) ids.add(link.run_id);
  }
  return runs.filter((run) => ids.has(run.run_id));
}

export function groupOpinions(opinions, runs, mode, reasonName = () => undefined) {
  if (mode === 'reviewer') return [{ key: 'all', label: '전체', items: opinions, terms: [], runs: [] }];
  const groups = new Map();
  const definitions = Object.entries(mode === 'test' ? testTerms : issueTerms)
    .map(([key, terms]) => ({ key, terms, matches: pattern(terms) }));
  const missing = { key: '', label: mode === 'test' ? '검사 미연결' : '쟁점 미분류', items: [], terms: [], runs: [] };
  for (const item of opinions) {
    const cited = citedRuns(item, runs);
    const memo = searchText(item.memo ?? '');
    let found = false;
    function add(key, label, terms, linked = []) {
      if (!groups.has(key)) groups.set(key, { key, label, items: [], terms, runs: [], linkedItems: new Set() });
      const group = groups.get(key);
      if (!group.items.includes(item)) group.items.push(item);
      if (linked.length) group.linkedItems.add(item);
      for (const run of linked) {
        if (!group.runs.includes(run)) group.runs.push(run);
      }
      found = true;
    }

    for (const { key, terms, matches } of definitions) {
      matches.lastIndex = 0;
      if (matches.test(memo)) add(key, mode === 'test' ? testLabel(key) : key, terms, mode === 'issue' ? cited : []);
    }
    if (mode === 'test') {
      for (const run of runs) {
        const key = run.test_type;
        const linked = cited.includes(run);
        if (linked || item.reasons?.includes(key + ':' + run.condition)) {
          add(key, testLabel(key), testTerms[key] ?? [], linked ? [run] : []);
        }
      }
    } else {
      for (const reason of item.reasons ?? []) {
        const name = reasonName(reason);
        if (!name) continue;
        const key = issueTags[reason] ?? reason;
        const links = (item.reason_evidence ?? []).filter((link) => link.reason === reason);
        const linked = links.length ? cited.filter((run) => links.some((link) => link.run_id === run.run_id)) : cited;
        add(key, issueTags[reason] ?? name, issueTerms[key] ?? [name], linked);
      }
    }
    if (!found) missing.items.push(item);
  }
  const result = [...groups.values()].sort((a, b) => b.items.length - a.items.length);
  if (missing.items.length) result.push(missing);
  return result;
}

export function runDifferences(runs) {
  const tests = new Map();
  for (const r of runs) {
    if (!tests.has(r.test_type)) tests.set(r.test_type, []);
    tests.get(r.test_type).push(r);
  }
  const varies = (field) => [...tests.values()].some(list =>
    new Set(list.map(r => r[field]).filter(value => value != null)).size > 1);
  const differences = [];
  if (varies('condition')) differences.push('검사 조건이 다릅니다.');
  if (varies('seed')) differences.push('시드가 다릅니다.');
  return differences;
}

export function mountOpinionGroups(host, { opinions, runs, reasonName, render, currentRun, state = {} }) {
  const buttons = document.createElement('div');
  buttons.className = 'opinion-modes';
  buttons.setAttribute('role', 'group');
  buttons.setAttribute('aria-label', t('의견 보기'));
  const selector = document.createElement('select');
  const notice = document.createElement('div');
  notice.className = 'opinion-notice';
  notice.setAttribute('role', 'status');
  host.classList.add('opinion-groups');
  host.replaceChildren(buttons, selector, notice);

  let groups;
  function choose(explicit = false) {
    const group = groups[selector.selectedIndex];
    state.key = group?.key;
    const warnings = group ? runDifferences(group.runs) : [];
    if (group?.linkedItems && group.linkedItems.size < group.items.length) {
      warnings.push('실행 근거가 없는 의견이 있습니다.');
    }
    if (!currentRun && state.mode !== 'reviewer' && groups.length > 1) {
      warnings.push('한 의견이 여러 항목에 포함될 수 있습니다.');
    }
    notice.textContent = warnings.map((key) => t(key)).join(' ');
    notice.hidden = !notice.textContent;
    render(group?.items ?? [], group?.terms ?? [], group, explicit);
  }
  function show(mode) {
    if (mode !== state.mode) state.key = undefined;
    state.mode = mode;
    for (const button of buttons.children) button.setAttribute('aria-pressed', button.dataset.mode === mode);
    groups = groupOpinions(opinions, runs, mode, reasonName);
    selector.hidden = mode === 'reviewer' || !groups.length;
    selector.setAttribute('aria-label', t(mode === 'test' ? '검사 선택' : '쟁점 선택'));
    selector.replaceChildren(...groups.map((group) => new Option(t(group.label) + ' · ' + group.items.length, group.key)));
    const selected = groups.findIndex((group) => group.key === state.key);
    const related = groups.findIndex(group => group.runs.includes(currentRun));
    selector.selectedIndex = selected >= 0 ? selected : Math.max(0, related);
    choose();
  }
  selector.onchange = () => choose(true);
  for (const [mode, label] of Object.entries(modes)) {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = t(label);
    button.dataset.mode = mode;
    button.onclick = () => {
      saveOpinionMode(mode);
      show(mode);
    };
    buttons.append(button);
  }
  show(Object.hasOwn(modes, state.mode) ? state.mode : opinionMode());
}
