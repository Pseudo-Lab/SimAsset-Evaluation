import { $, btn, esc, icon, fact, name, nameRun } from './ui.mjs';
import { checkedRun, namedMark, preferredRun, samePublication } from './evidence.mjs';
import { chartData, displayMetrics } from './metrics.mjs';
import { mountPlot } from './plot.mjs';
import { player } from './player.mjs';
import { createComparison } from './comparison.mjs';

const label = { pass: '통과', fail: '불통과', inconclusive: '보류' };
const questions = {
  pick: '집게가 올라갈 때 물체도 함께 들렸나요?',
  probe: '탐침이 실제 홈 안으로 들어갔나요?',
  drop: '접촉 직후 어떤 방향으로 튀었나요?',
  settle: '바닥에 놓인 뒤에도 떨림이 이어지나요?',
  spin: '회전 중 중심축이 흔들리나요?',
  incline: '물체가 미끄러지나요, 굴러가나요?',
};
let bridge,
  rows = [],
  order = 1,
  selected,
  shared,
  decision,
  run,
  verified,
  plot,
  pair,
  comparison;
let meeting = false,
  collapsed = matchMedia('(max-width:1050px)').matches;
let caseTask,
  runTask,
  filter = 'all',
  summary = false,
  scroll = 0,
  checking = false;
const queueTask = new AbortController();
const count = (r) => Object.values(r.outcomes).reduce((a, b) => a + b, 0);
const ratio = (r) => r.outcomes.fail / count(r);
const control = (text, click, css = '') => {
  const b = document.createElement('button');
  b.textContent = text;
  b.onclick = click;
  b.className = css;
  return b;
};
function theme(dark) {
  document.documentElement.classList.toggle('dark', dark);
  $('theme').innerHTML = icon(dark ? 'sun' : 'moon');
  $('theme').ariaLabel = dark ? '라이트 테마' : '다크 테마';
  $('theme').onclick = () => theme(!dark);
}
function rail(hide) {
  collapsed = hide;
  $('desk').classList.toggle('slim', meeting || hide);
  if ($('openRail')) $('openRail').hidden = meeting || !hide;
}
function list() {
  const q = $('query').value.trim().toLowerCase();
  const entries = rows
    .filter((r) => (r.asset + ' ' + name(r)).toLowerCase().includes(q))
    .sort((a, b) => order * (ratio(a) - ratio(b)));
  $('count').textContent = entries.length + '종';
  $('list').replaceChildren(
    ...entries.map((row) => {
      const entry = control('', () => choose(row), 'entry');
      entry.setAttribute('aria-pressed', row.variant_id === selected?.variant_id);
      entry.title = row.asset;
      entry.innerHTML =
        '<b>' + esc(name(row)) + '</b><span>' + row.outcomes.fail + ' / ' + count(row) + '</span>';
      return entry;
    })
  );
  if (!entries.length) $('list').textContent = '일치하는 에셋이 없습니다.';
}
async function queue() {
  const all = new Map();
  for (let offset = 0; ; ) {
    const page = await bridge.queue(offset, queueTask.signal);
    for (const row of page.files) {
      if (row.round_id === bridge.row.round_id && row.outcomes) all.set(row.variant_id, row);
    }
    if (!page.has_more || !page.files.length) break;
    offset += page.files.length;
  }
  if (queueTask.signal.aborted) return;
  rows = [...all.values()];
  list();
  $('list').querySelector('[aria-pressed=true]')?.scrollIntoView({ block: 'nearest' });
}
function resetRun() {
  runTask?.abort();
  comparison?.destroy();
  pair?.destroy();
  if (plot) {
    plot.disposed = true;
    plot.observer?.disconnect();
  }
  comparison = pair = verified = plot = null;
  $('comparison').hidden = true;
  $('single').hidden = false;
  for (const id of ['stage', 'chart', 'cues', 'resultText']) $(id).replaceChildren();
  $('dual').disabled = true;
  $('same').setAttribute('aria-pressed', 'true');
  $('dual').setAttribute('aria-pressed', 'false');
}
function clearCase() {
  caseTask?.abort();
  resetRun();
  shared = decision = run = null;
  $('info').replaceChildren();
  $('center').prepend($('picker'));
  $('picker').replaceChildren();
  $('heading').replaceChildren();
}
function unavailable() {
  clearCase();
  $('stage').textContent = '공개 상태나 자료를 확인하지 못했습니다. ';
  $('stage').append(control('다시 확인', () => choose(selected), 'link'));
}
async function recheck() {
  const task = caseTask,
    previous = shared;
  if (!previous || checking || document.hidden) return;
  checking = true;
  try {
    const fresh = await bridge.read(selected, task.signal);
    if (
      !task.signal.aborted &&
      (!samePublication(previous, fresh.shared) ||
        JSON.stringify(decision) !== JSON.stringify(fresh.decision))
    )
      unavailable();
  } catch {
    if (!task.signal.aborted) unavailable();
  } finally {
    checking = false;
  }
}
async function choose(row, restoreId) {
  clearCase();
  selected = row;
  const task = (caseTask = new AbortController());
  filter = 'all';
  summary = false;
  list();
  $('stage').textContent = '공개된 근거를 확인하고 있습니다.';
  try {
    const fresh = await bridge.read(row, task.signal);
    if (task.signal.aborted) return;
    shared = fresh.shared;
    decision = fresh.decision;
    if (
      !shared.outcomes ||
      !shared.runs?.length ||
      shared.asset_hash !== row.asset_hash ||
      shared.round_id !== row.round_id ||
      row.asset !== shared.asset
    )
      throw Error();
    $('heading').innerHTML =
      '<div class="heading">' +
      btn('rail', '목록 펼치기', 'openRail') +
      '<div class="title"><h1></h1></div><div class="spacer"></div><button id="meet"></button></div>';
    const title = $('heading').querySelector('h1');
    title.textContent = name(row);
    title.title = row.asset;
    $('openRail').onclick = () => rail(false);
    $('picker').innerHTML =
      '<div class="line"><select id="runs" aria-label="실행 선택"></select><div class="spacer"></div><a id="detail" target="_blank" rel="noreferrer">실행 보기 ↗</a></div>';
    shared.runs.forEach((r) => $('runs').add(new Option(runLabel(r) + ' · 시드 ' + r.seed, r.run_id)));
    $('runs').onchange = () => select(shared.runs.find((r) => r.run_id === $('runs').value));
    $('meet').onclick = () => setMeeting(!meeting);
    layout();
    $('info').scrollTop = 0;
    select(shared.runs.find((r) => r.run_id === restoreId) ?? preferredRun(shared));
  } catch {
    if (!task.signal.aborted) unavailable();
  }
}
function layout() {
  $('desk').classList.toggle('meeting', meeting);
  rail(collapsed);
  $('meet').innerHTML = meeting ? '회의 보기 종료' + icon('contract') : '회의 보기' + icon('expand');
  $('meet').setAttribute('aria-pressed', meeting);
  $('compareBar').hidden = !meeting;
  if (meeting) $('heading').querySelector('.title').after($('picker'));
  else $('center').prepend($('picker'));
}
function setMeeting(on) {
  if (!shared || !run) return;
  if (on) scroll = $('list').scrollTop;
  meeting = on;
  layout();
  compare(on && hasTwo());
  renderOpinions();
  if (!on) $('list').scrollTop = scroll;
}
function hasTwo() {
  return new Set(verified?.marks.map((m) => m.seconds)).size > 1;
}
function compare(on) {
  if (on && !pair) return;
  comparison?.destroy();
  comparison = null;
  if (on) {
    pair.pause();
    $('comparison').hidden = false;
    comparison = createComparison($('comparison'), {
      urls: pair.urls,
      run: verified,
      scenes: verified.marks,
      initialTime: pair.time(),
      zoom: $('pair').classList.contains('zoom'),
    });
    comparison.setSeries(plot.series);
  }
  $('comparison').hidden = !on;
  $('single').hidden = on;
  $('dual').setAttribute('aria-pressed', on);
  $('same').setAttribute('aria-pressed', !on);
  $('center').scrollTop = 0;
}
function runLabel(r) {
  const el = document.createElement('span');
  el.innerHTML = nameRun(r.test_type, r.condition);
  return el.textContent;
}
async function json(path, signal) {
  const response = await fetch(path, { signal, cache: 'no-store' });
  if (!response.ok) throw Error('자료 요청 실패');
  return response.json();
}
function openMark(point, slot) {
  if (!pair) return;
  if (slot) {
    if (!comparison) compare(true);
    comparison.setPoint(slot, point);
  } else {
    if (comparison) compare(false);
    if (pair.seek(point.seconds, true)) highlight(point.seconds);
  }
}
function highlight(time) {
  for (const item of $('cues').querySelectorAll('button'))
    item.setAttribute('aria-pressed', Number(item.dataset.seconds) === time);
}
function renderMedia() {
  const { v, c, marks } = verified;
  if (!v || !c) {
    $('stage').textContent =
      '외형과 충돌 영상이 모두 있어야 나란히 볼 수 있습니다. 실행 보기에서 개별 파일을 확인해주세요.';
    return;
  }
  const urls = [v, c].map((id) => '/api/artifacts/' + encodeURIComponent(id));
  pair = player(urls, verified, marks[0], plot, () => highlight(null));
  $('dual').disabled = false;
  $('cues').textContent = marks.length ? '근거 장면' : '등록된 영상 시점 없음';
  for (const mark of marks) {
    const kind = mark.files.map((file) => (file.id === v ? '외형' : '충돌')).join(' · ');
    const item = control(kind + ' ' + mark.seconds.toFixed(3) + '초', () => openMark(mark));
    item.dataset.seconds = mark.seconds;
    $('cues').append(item);
  }
  highlight(marks[0]?.seconds);
  if (meeting && hasTwo()) compare(true);
}
async function select(next) {
  resetRun();
  run = next;
  const task = (runTask = new AbortController());
  $('center').scrollTop = 0;
  $('runs').value = run.run_id;
  const path = '/api/runs/' + encodeURIComponent(run.run_id);
  $('detail').href = '/#' + encodeURIComponent(run.run_id);
  $('stage').textContent = '고정 실행을 확인하고 있습니다.';
  renderOpinions();
  try {
    const detail = await json(path, task.signal);
    if (task.signal.aborted) return;
    const channel = ['pick', 'probe'].includes(next.test_type) ? next.test_type : 'asset';
    let series = null,
      seriesError = false;
    if (detail.execution_status === 'completed' && next.artifacts.some((a) => a.channel === channel)) {
      try {
        series = chartData(channel, await json(path + '/series?channel=' + channel, task.signal));
      } catch {
        seriesError = true;
      }
    }
    if (task.signal.aborted) return;
    const fresh = await bridge.read(selected, task.signal);
    if (task.signal.aborted) return;
    if (!samePublication(shared, fresh.shared)) {
      unavailable();
      return;
    }
    decision = fresh.decision;
    verified = checkedRun(shared, fresh.shared, selected.variant_id, next, detail);
    if (!verified) {
      $('stage').textContent =
        (detail.execution_status === 'skipped' ? '검사 건너뜀' : '실행 미완료') +
        (detail.status_reason ? ' · ' + detail.status_reason : '');
      $('discussion').textContent = '이 조건에서 검사를 완료하지 못한 이유를 확인해주세요.';
      return;
    }
    plot = { time: verified.marks[0]?.seconds ?? 0 };
    if (series) mountPlot(plot, series);
    else
      $('chart').textContent = seriesError
        ? '시계열을 불러오지 못했습니다.'
        : '이 실행에는 기록된 시계열이 없습니다.';
    const metrics = displayMetrics(next.test_type, detail.metrics);
    const get = (k) => metrics.find((m) => m.key === k)?.value;
    const status = get('success');
    const phase = get('fail_phase');
    const result = [
      status === 1 ? '파지 성공' : status === 0 ? '파지 실패' : '',
      get('fail_code'),
      phase === 'lift' ? '들어 올리기' : phase,
    ]
      .filter(Boolean)
      .join(' · ');
    $('resultText').textContent = result;
    $('resultText').className = status === 0 ? 'failed' : '';
    const facts = document.createElement('div');
    facts.className = 'metric-strip';
    if (result) {
      const summary = document.createElement('strong');
      summary.className = 'result';
      summary.textContent = result;
      facts.append(summary);
    }
    for (const m of metrics) {
      if (result && ['success', 'fail_code', 'fail_phase'].includes(m.key)) continue;
      const values = { mode_match: ['불일치', '일치'], toppled: ['전도 없음', '전도'] };
      const word = values[m.key]?.[m.value];
      facts.insertAdjacentHTML(
        'beforeend',
        fact(
          m.title,
          m.value == null ? '미산출' : word ? word + ' (' + m.value + ')' : m.value + ' ' + m.unit
        )
      );
    }
    $('chart').append(facts);
    renderMedia();
    renderOpinions();
  } catch {
    if (task.signal.aborted) return;
    resetRun();
    $('stage').textContent = '이 실행과 공개 근거를 확인하지 못했습니다. ';
    $('stage').append(control('다시 확인', () => select(next), 'link'));
  }
}
function opinion(item) {
  const row = document.createElement('article');
  row.className = 'op-row';
  row.innerHTML =
    '<div class="line op-byline"><bdi class="op-author"></bdi><span class="badge"></span></div><p dir="auto"></p><div class="op-links"></div>';
  row.querySelector('bdi').textContent = item.reviewer_name;
  const verdict = row.querySelector('.badge');
  verdict.textContent = label[item.outcome];
  verdict.classList.add(item.outcome);
  row.querySelector('p').textContent = item.memo || '별도 메모가 없습니다.';
  const links = row.querySelector('.op-links');
  for (const r of shared.runs) {
    if (!item.reasons?.includes(r.test_type + ':' + r.condition)) continue;
    const b = control(runLabel(r) + ' ›', () => select(r));
    b.setAttribute('aria-pressed', run === r);
    links.append(b);
  }
  for (const point of item.evidence_points ?? []) {
    if (point.run_id !== run.run_id || !pair || !namedMark(shared, item, point)) continue;
    const target = document.createElement('div');
    const channel = point.artifact_id === verified.v ? '외형' : '충돌';
    target.append(control(channel + ' ' + point.seconds.toFixed(3) + '초', () => openMark(point)));
    if (meeting)
      for (const slot of ['A', 'B']) target.append(control(slot + '에 고정', () => openMark(point, slot)));
    links.append(target);
  }
  return row;
}
function renderOpinions() {
  const host = $('info'),
    votes = shared.outcomes;
  const left = host.querySelector('#opinionList')?.scrollTop || 0;
  const prior = host.scrollTop;
  host.innerHTML =
    '<div class="summary-top"><div class="line"><h2>에셋 평가</h2><span id="decision"></span></div><div class="vote-line"></div><div class="bar"></div></div>' +
    '<div class="read-switch"><div class="tabs"></div><select aria-label="의견 필터" id="opFilter"></select></div>' +
    '<div id="opinionList"></div><div class="discuss"><h3>함께 확인할 점</h3><p id="discussion"></p></div>';
  $('decision').textContent = decision ? '팀 ' + label[decision.outcome] : '팀 미확정';
  $('discussion').textContent = questions[run.test_type] || '이 장면에서 무엇을 확인해야 할까요?';
  $('opFilter').add(new Option('전체', 'all'));
  for (const [code, color] of [
    ['pass', 'green'],
    ['fail', 'red'],
    ['inconclusive', 'amber'],
  ]) {
    const n = Number(votes[code] ?? 0);
    host
      .querySelector('.vote-line')
      .insertAdjacentHTML('beforeend', '<span>' + label[code] + ' <b>' + n + '</b></span>');
    if (n)
      host
        .querySelector('.bar')
        .insertAdjacentHTML('beforeend', '<i style="--t:var(--' + color + ');flex:' + n + '"></i>');
    $('opFilter').add(new Option(label[code], code));
  }
  $('opFilter').value = filter;
  $('opFilter').onchange = () => {
    filter = $('opFilter').value;
    renderOpinions();
    $('opinionList').scrollTop = 0;
  };
  const opinions = shared.opinions ?? [],
    box = $('opinionList');
  const showSummary = summary || !opinions.length;
  for (const [title, state] of [
    ['의견 전문 ' + opinions.length, false],
    ['검토 요약', true],
  ]) {
    if (!state && !opinions.length) continue;
    const button = control(title, () => {
      summary = state;
      renderOpinions();
    });
    button.setAttribute('aria-pressed', state === showSummary);
    host.querySelector('.tabs').append(button);
  }
  $('opFilter').hidden = showSummary;
  if (showSummary) {
    if (!opinions.length) box.textContent = '현재 공개된 집계와 공통 근거만 표시합니다.';
    if (decision?.details?.memo) {
      const p = document.createElement('p');
      p.textContent = decision.details.memo;
      box.append(p);
    }
    for (const reason of shared.reasons) {
      const r = shared.runs.find((r) => r.test_type + ':' + r.condition === reason.reason);
      if (r) box.append(control(runLabel(r) + ' · ' + reason.count + '명', () => select(r), 'reason'));
      else box.insertAdjacentHTML('beforeend', fact(reason.reason, reason.count + '명'));
    }
    box.insertAdjacentHTML(
      'beforeend',
      fact('회차 기준', shared.rubric_version) + fact('에셋 버전', shared.asset_hash.slice(0, 8))
    );
  } else {
    const folded = document.createElement('details');
    folded.className = 'rest';
    const matched = opinions.filter((o) => filter === 'all' || filter === o.outcome);
    for (const item of matched) {
      const include = item.memo?.trim() || item.reasons?.length || item.evidence_points?.length;
      (include ? box : folded).append(opinion(item));
    }
    if (!matched.length) box.textContent = '이 판정의 의견이 없습니다.';
    if (folded.childElementCount) {
      folded.insertAdjacentHTML(
        'afterbegin',
        '<summary>메모 없는 의견 ' + folded.childElementCount + '개</summary>'
      );
      folded.open = !box.childElementCount;
      box.append(folded);
    }
  }
  box.scrollTop = left;
  host.scrollTop = prior;
}
window.startDesk = (options) => {
  bridge = options;
  theme(options.dark);
  $('round').textContent = options.row.round_id;
  $('collapse').innerHTML = icon('rail');
  $('collapse').onclick = $('shade').onclick = () => rail(true);
  $('query').oninput = list;
  $('order').onclick = () => {
    order *= -1;
    $('order').textContent = '불통과 / 제출 ' + (order === 1 ? '↑' : '↓');
    list();
  };
  $('exit').onclick = options.close;
  $('same').onclick = () => compare(false);
  $('dual').onclick = () => compare(true);
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape' || document.fullscreenElement) return;
    e.preventDefault();
    if (meeting) setMeeting(false);
    else options.close();
  });
  let resume;
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      resume = run?.run_id;
      clearCase();
    } else choose(selected, resume);
  });
  window.addEventListener('pagehide', () => {
    queueTask.abort();
    clearCase();
  });
  setInterval(recheck, 30000);
  window.addEventListener('focus', recheck);
  choose(options.row);
  queue().catch(() => {
    $('list').textContent = '목록을 불러오지 못했습니다.';
  });
};
if (window === window.parent)
  document.body.textContent = '함께 검토에서 에셋을 선택한 뒤 비교 화면 열기를 눌러주세요.';
