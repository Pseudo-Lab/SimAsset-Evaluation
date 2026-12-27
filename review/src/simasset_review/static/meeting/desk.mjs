import {customName,pane,divider} from '../review-layout.mjs';
import { reasonName, useRubrics } from '../personal-review-reasons.mjs';
import { observationCounts, linkedReasons } from '../observation-filter.mjs';
import { checkFiles } from './side.mjs';
import { togglePin, noteKey, renderNote } from './discussion.mjs';
import { $, btn, esc, icon, fact, name as standardName, nameRun } from './ui.mjs';
import { checkedRun, namedMark, preferredRun, samePublication } from './evidence.mjs';
import { chartData, displayMetrics, mergePickHeights } from './metrics.mjs';
import { mountPlot } from './plot.mjs';
import { player } from './player.mjs';
import { createComparison } from './comparison.mjs';

const name = row => customName(row.asset)||standardName(row);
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
  scroll = 0,
  checking = false;
const drafts = new Map();
let pins = [],
  panel = 'all',
  canRecord = false;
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
  if (verified?.sideURL) URL.revokeObjectURL(verified.sideURL);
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
  pins = [];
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
async function choose(row, resume) {
  clearCase();
  selected = row;
  const task = (caseTask = new AbortController());
  filter = 'all';
  panel = 'all';
  pins = [];
  list();
  $('stage').textContent = '공개된 근거를 확인하고 있습니다.';
  try {
    const fresh = await bridge.read(row, task.signal);
    if (task.signal.aborted) return;
    shared = fresh.shared;
    useRubrics(shared.rubrics);
    decision = fresh.decision;
    canRecord = !!fresh.canRecord;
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
    if (resume) {
      pins = (resume.ids || []).flatMap((id) => {
        const fresh = (shared.opinions || []).filter((o) => o.reviewer_id === id);
        return fresh.length === 1 ? fresh : [];
      });
      panel = resume.panel === 'pins' && !pins.length ? 'all' : resume.panel;
      filter = resume.filter;
    }
    await select(shared.runs.find((r) => r.run_id === resume?.id) ?? preferredRun(shared));
    if (!task.signal.aborted && resume?.id === run?.run_id && meeting && pair) {
      if (!resume.dual) compare(false);
      else {
        if (!comparison) compare(true);
        for (const value of resume.times)
          if (value.channel < 2)
            comparison.setPoint(value.slot, {
              run_id: run.run_id,
              seconds: value.seconds,
              artifact_id: value.channel === 0 ? verified.v : verified.c,
            });
      }
    }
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
      urls: [...pair.urls, verified.sideURL],
      run: verified,
      scenes: verified.marks,
      initialTime: pair.time(),
      zoom: $('pair').classList.contains('zoom'),
    });
    comparison.setSeries(plot.series);
    if (verified.detail) sideLoader(verified, comparison);
  }
  $('comparison').hidden = !on;
  $('single').hidden = on;
  $('dual').setAttribute('aria-pressed', on);
  $('same').setAttribute('aria-pressed', !on);
  $('center').scrollTop = 0;
}
function sideLoader(current, view) {
  const host = $('comparison').querySelector('.meeting-chart-head');
  if (current.sideURL) {
    const loaded = document.createElement('span');
    loaded.className = 'minor';
    loaded.textContent = '측면 연결됨';
    host.append(loaded);
    return;
  }
  const file = document.createElement('input');
  file.type = 'file';
  file.accept = '.json,.mp4';
  file.multiple = true;
  file.hidden = true;
  const error = document.createElement('div');
  error.className = 'minor';
  error.setAttribute('role', 'status');
  const load = control(
    '측면 영상 연결',
    () => {
      if (!window.crypto?.subtle) {
        error.textContent = '파일 검증은 HTTPS 또는 localhost에서 사용할 수 있습니다.';
        return;
      }
      error.textContent =
        '같은 실행의 manifest.json과 clip_side.mp4를 함께 선택하세요. 파일은 이 창에서만 사용합니다.';
      file.click();
    },
    'meeting-align'
  );
  load.title = '로컬 manifest.json과 clip_side.mp4 선택';
  file.onchange = async () => {
    load.disabled = true;
    try {
      const { video, fps } = await checkFiles([...file.files], current.detail);
      if (current !== verified || view !== comparison) return;
      current.sideURL = URL.createObjectURL(video);
      view.attachSide(current.sideURL, fps);
      load.textContent = '측면 연결됨';
      error.textContent = 'B에 측면 영상을 열었습니다. A와 B의 영상 종류에서 측면을 선택할 수 있습니다.';
    } catch {
      file.value = '';
      load.disabled = false;
      error.textContent = '이 실행과 일치하는 manifest.json과 clip_side.mp4(최대 128 MB)를 확인하세요.';
    }
  };
  host.append(load, file);
  host.after(error);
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
    if (
      channel === 'pick' &&
      detail.execution_status === 'completed' &&
      next.artifacts.some((a) => a.channel === 'asset' && a.filename === 'timeseries.csv')
    ) {
      try {
        const asset = chartData('asset', await json(path + '/series?channel=asset', task.signal));
        series = mergePickHeights(series, asset);
      } catch {
        /* Keep only the verified gripper channel if the asset trace is unavailable. */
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
    canRecord = !!fresh.canRecord;
    verified = checkedRun(shared, fresh.shared, selected.variant_id, next, detail);
    if (verified && next.test_type === 'pick' && detail.source_run_id) verified.detail = detail;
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
  const pinned = pins.includes(item);
  const pin = control(
    pinned ? '고정 해제' : '고정',
    () => {
      pins = togglePin(pins, item);
      if (!pinned && pins.length === 2) panel = 'pins';
      if (panel === 'pins' && pins.length === 0) panel = 'all';
      renderOpinions();
    },
    'pin-opinion'
  );
  pin.setAttribute('aria-label', item.reviewer_name + ' 의견 ' + pin.textContent);
  pin.setAttribute('aria-pressed', pinned);
  pin.disabled = !pinned && pins.length === 2;
  if (pin.disabled) pin.title = '고정한 의견을 하나 해제하고 선택해주세요.';
  row.querySelector('.op-byline').append(pin);
  const verdict = row.querySelector('.badge');
  verdict.textContent = label[item.outcome];
  verdict.classList.add(item.outcome);
  row.querySelector('p').textContent = item.memo || '별도 메모가 없습니다.';
  const tags = (item.reasons ?? []).filter(reasonName);
  if (tags.length) {
    const tag = document.createElement('small');
    tag.textContent = tags.map(reasonName).join(' · ');
    row.querySelector('p').before(tag);
  }
  const links = row.querySelector('.op-links');
  for (const r of shared.runs) {
    const tagged = item.reason_evidence?.some(link => link.run_id === r.run_id);
    if (!tagged && !item.reasons?.includes(r.test_type + ':' + r.condition)) continue;
    const b = control(runLabel(r) + ' ›', () => select(r));
    b.setAttribute('aria-pressed', run === r);
    links.append(b);
  }
  for (const point of item.evidence_points ?? []) {
    if (point.run_id !== run.run_id || !pair || !namedMark(shared, item, point)) continue;
    const target = document.createElement('div');
    const channel = point.artifact_id === verified.v ? '외형' : '충돌';
    const reasons = linkedReasons(item, point).map(id => reasonName(id) ?? id);
    if (reasons.length) target.textContent = reasons.join(' · ') + ' ';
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
  for (const [id, count] of observationCounts(shared.opinions ?? [])) {
    $('opFilter').add(new Option(reasonName(id) + ' · ' + count + '명', id));
  }
  $('opFilter').value = filter;
  if (!$('opFilter').value) $('opFilter').value = filter = 'all';
  $('opFilter').title = $('opFilter').selectedOptions[0].text;
  $('opFilter').onchange = () => {
    filter = $('opFilter').value;
    renderOpinions();
    $('opinionList').scrollTop = 0;
  };
  const opinions = shared.opinions ?? [],
    box = $('opinionList');
  if (panel === 'all' && !opinions.length) panel = 'summary';
  for (const [title, state] of [
    ['의견 ' + opinions.length, 'all'],
    ['고정 ' + pins.length + '/2', 'pins'],
    ['요약', 'summary'],
    ['결론 초안', 'note'],
  ]) {
    if (!opinions.length && (state === 'all' || state === 'pins')) continue;
    const button = control(title, () => {
      panel = state;
      renderOpinions();
      $('opinionList').scrollTop = 0;
    });
    button.setAttribute('aria-pressed', state === panel);
    host.querySelector('.tabs').append(button);
  }
  $('opFilter').hidden = panel !== 'all';
  if (panel === 'note') {
    const row = selected,
      publication = shared,
      task = caseTask;
    const key = noteKey(row);
    if (!drafts.has(key)) drafts.set(key, bridge.draft?.(row) ?? { text: '', selection: 'continue' });
    renderNote(
      box,
      drafts.get(key),
      () => ({
        label: runLabel(run) + ' · 시드 ' + run.seed,
        points: comparison ? comparison.getTimes() : pair?.ready() ? [{ seconds: pair.time() }] : [],
      }),
      canRecord && bridge.transfer
        ? async (draft) => {
            const latest = await bridge.read(row, task.signal);
            if (task.signal.aborted || !samePublication(publication, latest.shared) || !latest.canRecord)
              throw Error();
            await bridge.transfer(row, draft);
          }
        : null
    );
  } else if (panel === 'pins') {
    box.classList.add('pinned-opinions');
    if (!pins.length)
      box.textContent = '의견에서 이름 옆의 고정을 누르면 두 사람의 의견을 비교할 수 있습니다.';
    for (const item of pins) box.append(opinion(item));
    if (pins.length === 1)
      box.append(
        control(
          '다른 의견 고르기',
          () => {
            filter = 'all';
            panel = 'all';
            renderOpinions();
          },
          'link'
        )
      );
  } else if (panel === 'summary') {
    if (!opinions.length) box.textContent = '현재 공개된 집계와 공통 근거만 표시합니다.';
    if (decision?.details?.memo) {
      const p = document.createElement('p');
      p.textContent = decision.details.memo;
      box.append(p);
    }
    for (const reason of shared.reasons) {
      const r = shared.runs.find((r) => r.test_type + ':' + r.condition === reason.reason);
      if (r) box.append(control(runLabel(r) + ' · ' + reason.count + '명', () => select(r), 'reason'));
      else box.insertAdjacentHTML('beforeend', fact(reasonName(reason.reason) ?? reason.reason, reason.count + '명'));
    }
    box.insertAdjacentHTML(
      'beforeend',
      fact('회차 기준', shared.rubric_version) + fact('에셋 버전', shared.asset_hash.slice(0, 8))
    );
  } else {
    const folded = document.createElement('details');
    folded.className = 'rest';
    const matched = opinions.filter((o) => filter === 'all' || filter === o.outcome || o.reasons?.includes(filter));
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
  if (panel === 'pins') box.scrollTop = 0;
  else box.scrollTop = left;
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
      if (run)
        resume = {
          id: run.run_id,
          panel,
          filter,
          dual: !!comparison,
          times: comparison?.getTimes() ?? [],
          ids: pins.map((o) => o.reviewer_id).filter(Boolean),
        };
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

else {
  const infoToggle=document.createElement('button');
$('theme').before(infoToggle);
pane({root:$('work'),side:$('info'),toggle:infoToggle,handle:divider($('work'),'의견 너비 조절'),
  key:'meeting-opinions',right:true,min:270,maximum:w=>w*.52,opened:'의견 접기',closed:'의견 펼치기'});
pane({root:$('desk'),side:$('rail'),external:true,handle:divider($('desk'),'목록 너비 조절'),
  key:'meeting-list',min:220,maximum:w=>w*.34});
}
