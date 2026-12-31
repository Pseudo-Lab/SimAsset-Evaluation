import { mountRunPlayer } from './run-player.mjs';
import { comparisonTable } from './run-table.mjs';
export { repetition } from './run-table.mjs';
import { isExtra } from '../extra-review.mjs';
import { sameTestSeed } from '../view-model.mjs';
import { conditionCaption } from '../execution-labels.mjs';
const words = (ko, en) => (document.documentElement.lang === 'en' ? en : ko);
// The server pins one original file per run in a combined Isaac assignment.
function sameAssignedTest(a, b) {
  if (!a.source_variant_id || !b.source_variant_id) return sameTestSeed(a, b);
  return a.test_type === b.test_type && a.protocol_version === b.protocol_version &&
    Boolean(a.common_hash) && a.common_hash === b.common_hash &&
    Number.isSafeInteger(a.seed) && a.seed === b.seed &&
    a.isaac_batch === a.source_namespace && b.isaac_batch === b.source_namespace &&
    Boolean(a.isaac_batch) && a.isaac_batch.slice(0, -8) === b.isaac_batch?.slice(0, -8);
}
export const alternatives = (runs, run) =>
  runs.filter(
    (r) =>
      !isExtra(run) && !isExtra(r) &&
      r.run_id !== run.run_id &&
      sameAssignedTest(r, run) &&
      Boolean(r.condition && run.condition) &&
      r.condition !== run.condition,
  );
export function matchingEvents(left, right) {
  return left.flatMap((a) => {
    const b = right.find((x) => x.id === a.id);
    return b && [a, b].every((x) => Number.isFinite(x.seconds) && x.seconds >= 0) ? [[a, b]] : [];
  });
}
export function physicsInfo(host, columns) {
  host.replaceChildren();
  const details = document.createElement('details');
  const summary = document.createElement('summary');
  summary.textContent = words('물성값과 출처', 'Physical properties and sources');
  details.append(summary);
  for (const c of columns) {
    const p = document.createElement('p');
    const list = Object.entries(c.data?.physics || {}).map(
      ([k, m]) => k + ' ' + m.value + ' ' + (m.unit || '') + ' (' + m.source + ')',
    );
    p.textContent = c.label + ' · ' + (list.join(' · ') || words('물성 출처 미기록', 'No source recorded'));
    details.append(p);
  }
  details.append(
    words(
      '입력값의 출처만 표시합니다. 재질·내용물과 실측 근거는 별도로 확인하세요.',
      'Recorded inputs only. Check material, contents and physical reference separately.',
    ),
  );
  host.append(details);
}
export function mountRuns(root, first, others, load, signal, resume) {
  const option = (r) => conditionCaption(r) + ' · ' + words('시드 ', 'Seed ') + r.seed;
  root.innerHTML =
    '<div class="run-tools"><strong></strong><select aria-label="' +
    words('비교할 실행', 'Other run') +
    '"></select></div><div class="run-body"></div>';
  root.querySelector('strong').textContent = option(first.run);
  const chooser = root.querySelector('select');
  const body = root.querySelector('.run-body');
  others.forEach((r) => chooser.add(new Option(option(r), r.run_id)));
  if (first.id === resume?.firstId && others.some((run) => run.run_id === resume.otherId))
    chooser.value = resume.otherId;
  let generation = 0;
  let player;
  const clean = () => {
    player?.destroy();
    player = null;
    body.replaceChildren();
  };
  signal.addEventListener('abort', clean, { once: true });
  async function show() {
    const seq = ++generation;
    clean();
    const selected = others.find((r) => r.run_id === chooser.value);
    if (!selected || signal.aborted) return;
    body.textContent = words('공개된 실행 확인 중…', 'Checking runs…');
    try {
      const column = await load(selected);
      if (signal.aborted || generation !== seq) return;
      if (column.id !== selected.run_id || column.run.run_id !== selected.run_id ||
          !alternatives([column.run], first.run).length || column.run.condition !== selected.condition) throw Error();
      const columns = [first, column];
      body.replaceChildren();
      const add = (tag, cls) => {
        const el = document.createElement(tag);
        el.className = cls;
        body.append(el);
        return el;
      };
      for (const c of columns) c.label = option(c.run);
      const events = matchingEvents(first.events, column.events);
      player = mountRunPlayer(add('section', 'run-player'), columns, events, resume);
      resume = null;
      const hint = add('div', 'minor');
      const scopes = columns.map((c) => c.data?.scope);
      const different =
        scopes.some((s) => !s?.complete) ||
        [
          'engine',
          'engine_version',
          'common_hash',
          'protocol_version',
          'physics_dt',
          'source_namespace',
        ].some((k) => scopes[0][k] !== scopes[1][k]);
      hint.textContent = different
        ? words('실행 환경이 다르거나 확인되지 않았습니다.', 'Different or unverified environments.')
        : words(
            '검사 실패와 에셋 판정은 별개입니다.',
            'Test failure and asset verdict are separate.',
          );
      comparisonTable(add('div', 'run-table'), first.run.test_type, columns);
      physicsInfo(add('div', 'minor'), columns);
    } catch {
      if (!signal.aborted && seq === generation) {
        clean();
        body.textContent = words(
          '공개 상태 또는 비교할 실행을 확인하지 못했습니다.',
          'Cannot verify published runs.',
        );
      }
    }
  }
  chooser.onchange = show;
  show();
  return () => player?.snapshot() ?? {
    ...(resume?.otherId === chooser.value ? resume : {}),
    otherId: chooser.value,
    firstId: first.id,
  };
}
