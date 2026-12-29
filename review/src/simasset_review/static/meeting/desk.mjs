import {mountRuns,alternatives,physicsInfo} from './runs.mjs';
import {runEvents} from './events.mjs';
import {groupedOpinions,copyIssueRecord} from './opinions.mjs';
let crossTask, snapshotRuns;
import {mountCohort} from './cohort.mjs';
let linkCohort, cohortTopic;
import {topicGuide} from './topic.mjs';
import {installMeetingTools} from './tools.mjs';
import { setLanguage, t } from '../i18n.mjs';
import {displayName,onAliasChange,pane,divider} from '../review-layout.mjs';
import { reasonName, useRubrics } from '../personal-review-reasons.mjs';
import { observationCounts, linkedReasons } from '../observation-filter.mjs';
import { checkFiles } from './side.mjs';
import { createDecisionDrawer, togglePin, noteKey } from './discussion.mjs';
import { teamCitations, renderDecisionMemo, renderTeamCitations, words } from './decision-evidence.mjs';
import { $, esc, icon, fact, matchesAsset } from './ui.mjs';
import { checkedRun, matchesCohort, namedMark, preferredRun, samePublication } from './evidence.mjs';
import { chartData, displayMetrics, mergePickHeights } from './metrics.mjs';
import { mountPlot } from './plot.mjs';
import { player } from './player.mjs';
import { createComparison } from './comparison.mjs';
import { publishedCondition } from '../execution-labels.mjs';
import { testLabel, format } from '../view-model.mjs';
import { extraKind, isExtra, extraMetrics, replayLabels, spinNotes, videoMessage } from '../extra-review.mjs';
import { citedClipTime } from '../comparison.mjs';
import { replayClock } from './scene-link.mjs';
import { seekSharedScene } from '../shared-scenes.mjs';
import { topicEvidence, mountIssueRecord, groupOpinions, highlightMemo, mountOpinionGroups, relatedSentences, uniqueTopicRun } from './opinions.mjs';

const name = row => displayName(row.asset);
const label = { pass: '통과', fail: '불통과', inconclusive: '보류' };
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
  replay,
  comparison;
let meeting = false,
  collapsed = matchMedia('(max-width:1050px)').matches;
let caseTask,
  runTask,
  filter = 'all',
  scroll = 0,
  checking = false;
const drawer = createDecisionDrawer();
let discussions = [], tools, linkedMetric;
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
  $('theme').title = $('theme').ariaLabel = dark ? words('라이트 테마','Light theme') : words('다크 테마','Dark theme');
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
    .filter((r) => matchesAsset(r.asset, q, name(r)))
    .sort((a, b) => order * (ratio(a) - ratio(b)));
  const progress = $('progress');
  const en = document.documentElement.lang === 'en';
  const done = rows.filter(r => r.decided).length;
  const hold = rows.filter(r => r.decided && r.decision_outcome === 'inconclusive').length;
  const position = entries.findIndex(r => r.variant_id === selected?.variant_id);
  const step = (delta, title) => {
    const target = position >= 0 && entries[position + delta];
    const button = control('', () => choose(target), 'icon');
    button.innerHTML = icon(delta < 0 ? 'left' : 'right');
    button.ariaLabel = button.title = title;
    button.disabled = !target;
    return button;
  };
  const total = $('roundSummary');
  total.textContent = en ? `Open ${rows.length-done} · Decided ${done} (hold ${hold})`
    : `미확정 ${rows.length-done} · 확정 ${done} (보류 ${hold})`;
  total.title = en ? 'Published assets in this round' : '현재 회차의 공개 에셋 기준';
  progress.replaceChildren(step(-1,en?'Previous asset':'이전 에셋'),
    (position < 0 ? '–' : position + 1) + ' / ' + entries.length,step(1,en?'Next asset':'다음 에셋'));
  $('count').textContent = entries.length + words('종',' assets');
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
  if (!entries.length) $('list').textContent = words('일치하는 에셋이 없습니다.', 'No matching assets.');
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
function closeRuns() {
  crossTask?.abort();
  crossTask=null;
  snapshotRuns = null;
  $('crossRuns').hidden=true;
  $('cohort').hidden=$('physics').hidden=$('resultText').hidden=false;
}
function resetRun() {
  closeRuns();
  $('physics').replaceChildren();
  linkCohort=null;
  cohortTopic=null;
  $('cohort').replaceChildren();
  runTask?.abort();
  comparison?.destroy();
  if (verified?.sideURL) URL.revokeObjectURL(verified.sideURL);
  pair?.destroy();
  if (run?.replay_kind) $('stage').querySelector('video')?.pause();
  if (plot) {
    plot.disposed = true;
    plot.observer?.disconnect();
  }
  comparison = pair = replay = verified = plot = null;
  $('comparison').hidden = true;
  $('single').hidden = false;
  for (const id of ['stage', 'chart', 'cues', 'resultText']) $(id).replaceChildren();
  updatePlaybackMode();
}
function clearCase() {
  drawer.reset();
  linkedMetric=null;
  caseTask?.abort();
  resetRun();
  pins = [];
  shared = decision = run = null;
  $('info').replaceChildren();
  $('picker').replaceChildren();
  $('heading').hidden = true;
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
    discussions = fresh.discussions ?? [];
    canRecord = !!fresh.canRecord;
    if (
      !shared.outcomes ||
      !shared.runs?.length ||
      shared.asset_hash !== row.asset_hash ||
      shared.round_id !== row.round_id ||
      row.asset !== shared.asset
    )
      throw Error();
    $('heading').hidden = false;
    const title = $('heading').querySelector('h1');
    title.textContent = name(row);
    title.title = row.asset;
    $('openRail').onclick = () => rail(false);
    $('picker').innerHTML =
      '<div class="line"><select id="runs" aria-label="실행 선택"></select><div class="spacer"></div><a id="detail" target="_blank" rel="noreferrer">실행 보기 ↗</a></div>';
    shared.runs.forEach((r) => $('runs').add(new Option(runLabel(r) + words(' · 시드 ',' · Seed ') + r.seed, r.run_id)));
    $('runs').onchange = () => {
      const state = opinionGroups.get(shared);
      if (state?.linked !== false && state) delete state.key;
      select(shared.runs.find((r) => r.run_id === $('runs').value));
    };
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
    const resumedRun = shared.runs.find((r) => r.run_id === resume?.id);
    if (resumedRun && resume.topic) opinionGroups.set(shared, resume.topic);
    await select(resumedRun ?? preferredRun(shared), resumedRun && resume?.point, resumedRun && resume?.cross);
    if (!resume?.cross && !task.signal.aborted && resume?.id === run?.run_id && meeting && pair) {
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
// Local display only. Never start room sharing or commit a decision.
function showcase(enabled) {
  const active = enabled && meeting;
  if (active) {
    drawer.close();
    if (panel === 'note' || panel === 'summary') {
      panel = 'all';
      renderOpinions();
    }
  }
  document.body.classList.toggle('showcase', active);
  $('viewMode').value = active ? 'slides' : meeting ? 'meeting' : 'basic';
}
function layout() {
  showcase(meeting && document.body.classList.contains('showcase'));
  $('desk').classList.toggle('meeting', meeting);
  document.body.classList.toggle('presenting',meeting);
  rail(collapsed);
  closeCompareMenu();
  $('compareBar').hidden = !meeting;
}
function setMeeting(on) {
  if (!shared || !run) return;
  if (on) scroll = $('list').scrollTop;
  meeting = on;
  layout();
  compare(false);
  renderOpinions();
  if (!on) $('list').scrollTop = scroll;
}
function focusTopic(group, mode, enabled) {
  const guide = enabled && mode !== 'reviewer' && topicGuide(group,run.test_type,document.documentElement.lang==='en');
  cohortTopic = enabled && mode === 'issue' ? group?.key : null;
  linkCohort?.(cohortTopic);
  const key = guide?.chart;
  const target = comparison ?? plot;
  if (!target?.selectMetric) return;
  if (key && (linkedMetric?.target !== target || linkedMetric.key !== key)) {
    const previous = linkedMetric?.target === target ? linkedMetric.previous : target.currentMetric();
    if (target.selectMetric(key)) linkedMetric = {target, key, previous};
  } else if (!key && linkedMetric) {
    if (linkedMetric.target === target && target.currentMetric() === linkedMetric.key && linkedMetric.previous)
      target.selectMetric(linkedMetric.previous);
    linkedMetric = null;
  }
}
function updatePlaybackMode() {
  tools?.refresh();
  const menu = $('compareMenu');
  const active = crossTask ? 'cross' : comparison ? 'dual' : 'same';
  for (const id of ['same','dual','cross']) $(id).setAttribute('aria-pressed', String(id === active));
  $('same').textContent = words('동기 재생', 'Sync');
  $('same').title = words('외형과 충돌 영상을 같은 시점에 재생', 'Play visual and collision videos in sync');
  $('dual').querySelector('span').textContent = words('시점 비교', 'Compare moments');
  $('cross').querySelector('span').textContent = words('조건 비교', 'Compare conditions');
  $('dual').disabled = !pair;
  const other = pair && alternatives(shared.runs,run).length > 0;
  $('cross').disabled = !other || !verified?.cohort;
  $('dual').querySelector('small').textContent = pair
    ? words('같은 실행의 서로 다른 두 시점', 'Two moments in one run')
    : words('외형과 충돌 영상이 필요합니다', 'Both video channels are required');
  $('cross').querySelector('small').textContent = !pair
    ? words('기준 영상이 필요합니다', 'Reference videos required')
    : !other ? words('같은 검사와 시드에 다른 조건이 없습니다', 'No other condition for this test and seed')
    : !verified.cohort ? words('비교 자료를 확인할 수 없습니다', 'Comparison data unavailable')
    : words('같은 검사·시드의 서로 다른 조건', 'Different conditions, same test and seed');
  menu.classList.toggle('active', active !== 'same');
  $('compareLabel').textContent = active === 'same' ? words('비교','Compare') : $(active).querySelector('span').textContent;
}
function closeCompareMenu(focus = false) {
  $('compareMenu').open = false;
  if (focus) $('compareMenu').querySelector('summary').focus();
}
async function fetchAlternative(next,signal){
  const path='/api/runs/'+encodeURIComponent(next.run_id);
  const channel=['pick','probe'].includes(next.test_type)?next.test_type:'asset';
  const [detail,data,raw]=await Promise.all([json(path,signal),json(path+'/cohort',signal),
    next.artifacts.some(a=>a.channel===channel)?json(path+'/series?channel='+channel,signal).catch(()=>null):null]);
  const fresh=await bridge.read(selected,signal);
  if(signal.aborted || !matchesCohort(data,next,selected.variant_id,shared.asset_hash) || isExtra(detail))throw Error();
  if(!samePublication(shared,fresh.shared)){unavailable();throw Error()}
  const checked=checkedRun(shared,fresh.shared,selected.variant_id,next,detail);
  return {...checked,id:next.run_id,run:next,data,skipped:detail.execution_status==='skipped',
    events:runEvents(next.test_type,raw,detail.metrics)};
}
function openRuns(resume){
  if(!verified||!pair||crossTask)return;
  compare(false);
  pair.pause();
  const task=crossTask=new AbortController();
  $('single').hidden=$('cohort').hidden=$('resultText').hidden=$('physics').hidden=true;
  $('crossRuns').hidden=false;
  updatePlaybackMode();
  snapshotRuns = mountRuns($('crossRuns'),{...verified,run,data:verified.cohort},alternatives(shared.runs,run),
    next=>fetchAlternative(next,task.signal),task.signal,resume);
}
function compare(on) {
  closeRuns();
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
  updatePlaybackMode();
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
  return t(testLabel(r.test_type)) + ' · ' + publishedCondition(r,shared);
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
    if (comparison||crossTask) compare(false);
    if (pair.jump ? pair.jump(point.seconds) : pair.seek(point.seconds, true)) highlight(point.seconds);
  }
}
function highlight(time) {
  for (const item of $('cues').querySelectorAll('button[data-seconds]'))
    item.setAttribute('aria-pressed', time != null && Math.abs(Number(item.dataset.seconds) - time) < 0.00051);
}
// Extra runs have a single replay. Its clock must never drive the physics trace.
function renderReplay(detail, seconds) {
  const stage = $('stage');
  if (!verified.v) {
    stage.textContent = t(videoMessage(detail));
    return;
  }
  const group = document.createElement('div');
  group.className = 'stage single';
  const frame = document.createElement('figure');
  const video = document.createElement('video');
  const caption = document.createElement('figcaption');
  caption.textContent = t(replayLabels[detail.replay_kind]);
  video.setAttribute('aria-label', caption.textContent);
  video.controls = video.playsInline = true;
  video.preload = 'auto';
  replay = replayClock(video);
  const message = document.createElement('p');
  message.className = 'minor';
  video.onloadedmetadata = () => {
    if (seekSharedScene(video, seconds) === 'unavailable')
      message.textContent = t('기록 시점이 이 영상 범위를 벗어납니다. 영상은 시작 위치에서 열립니다.');
  };
  video.onerror = () => { message.textContent = t('영상을 재생하지 못했습니다. 원본 영상을 확인해주세요.'); };
  video.src = '/api/artifacts/' + encodeURIComponent(verified.v);
  frame.append(video, caption);
  group.append(frame);
  stage.replaceChildren(group, message);
}
function renderMedia(teamPoint) {
  const { v, c, marks } = verified;
  if (!v || !c) {
    $('stage').textContent =
      '외형과 충돌 영상이 모두 있어야 나란히 볼 수 있습니다. 실행 보기에서 개별 파일을 확인해주세요.';
    return;
  }
  const urls = [v, c].map((id) => '/api/artifacts/' + encodeURIComponent(id));
  const initial = teamPoint
    ? { seconds: teamPoint.seconds, files: [{ id: teamPoint.artifact_id, video: [v, c].includes(teamPoint.artifact_id) }] }
    : marks[0];
  plot.onTime = highlight;
  updatePlaybackMode();
  $('cues').textContent = '';
  const back = control(words('이전 시점','Back'), () => pair.back(), 'link');
  back.hidden = true;
  pair = player(urls, verified, initial, plot, () => highlight(null), available => { back.hidden = !available; });
  $('cues').append(back);
  for (const point of verified.teamMarks) {
    const item = control(words('팀 · ','Team · ')+point.seconds.toFixed(3)+words('초','s'),()=>openMark(point));
    item.dataset.seconds = point.seconds;
    $('cues').append(item);
  }
  for (const mark of marks) {
    const kind = mark.files.map((file) => t(file.id === v ? '외형' : '충돌 형상')).join(' · ');
    const authors = [...new Set(mark.files.flatMap(file => file.authors ?? []))].join(', ');
    const item = control((authors ? authors + ' · ' : '') + kind + ' ' + mark.seconds.toFixed(3) + words('초',' s'), () => openMark(mark));
    item.dataset.seconds = mark.seconds;
    $('cues').append(item);
  }
  highlight(teamPoint ? teamPoint.seconds : marks[0]?.seconds);
}
async function select(next, teamPoint, resumeCross) {
  resetRun();
  run = next;
  $('same').hidden = $('compareMenu').hidden = isExtra(next);
  const task = (runTask = new AbortController());
  $('center').scrollTop = 0;
  $('runs').value = run.run_id;
  $('runs').title = $('runs').selectedOptions[0]?.textContent ?? '';
  const path = '/api/runs/' + encodeURIComponent(run.run_id);
  $('detail').href = '/#' + encodeURIComponent(run.run_id);
  $('stage').textContent = '고정 실행을 확인하고 있습니다.';
  renderOpinions();
  try {
    const detail = await json(path, task.signal);
    if (task.signal.aborted) return;
    const extra = extraKind(detail);
    const channel = ['surface', 'volume'].includes(extra) ? 'soft' :
      ['pick', 'probe'].includes(next.test_type) ? next.test_type : 'asset';
    let rawSeries, series = null,
      seriesError = false;
    if (detail.execution_status === 'completed' && next.artifacts.some((a) => a.channel === channel)) {
      try {
        rawSeries = await json(path + '/series?channel=' + channel, task.signal);
        series = chartData(channel,rawSeries);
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
    if (!samePublication(shared, fresh.shared) ||
        (teamPoint && JSON.stringify(decision) !== JSON.stringify(fresh.decision))) {
      unavailable();
      return;
    }
    decision = fresh.decision;
    discussions = fresh.discussions ?? [];
    canRecord = !!fresh.canRecord;
    verified = checkedRun(shared, fresh.shared, selected.variant_id, next, detail);
    if(verified)verified.events=runEvents(next.test_type,rawSeries,detail.metrics);
    if (!isExtra(detail)) json(path + '/cohort', task.signal).then(data => {
      if (task.signal.aborted) return;
      if (!matchesCohort(data,next,selected.variant_id,shared.asset_hash)) throw Error();
      physicsInfo($('physics'),[{label:runLabel(next),data}]);
      if(verified){
        verified.cohort=data;
        const others = alternatives(shared.runs,next);
        updatePlaybackMode();
        if (meeting && resumeCross && others.some(r => r.run_id === resumeCross.otherId)) openRuns(resumeCross);
      }
      linkCohort = mountCohort($('cohort'), data);
      linkCohort?.(cohortTopic);
    }).catch(() => {
      if (!task.signal.aborted) $('cohort').textContent = words('동일 조건 비교를 불러오지 못했습니다.', 'Comparison unavailable.');
    });
    if (verified && next.test_type === 'pick' && detail.source_run_id) verified.detail = detail;
    if (!verified) {
      $('stage').textContent =
        (detail.execution_status === 'skipped' ? '검사 건너뜀' : '실행 미완료') +
        (detail.status_reason ? ' · ' + detail.status_reason : '');
      return;
    }
    const seriesPoint = Number.isFinite(teamPoint?.seconds) && next.artifacts.some(a => a.channel === 'soft' && a.artifact_id === teamPoint.artifact_id);
    plot = { test: next.test_type,
      time: extra ? (seriesPoint ? teamPoint.seconds : 0) : teamPoint ? teamPoint.seconds ?? 0 : verified.marks[0]?.seconds ?? 0,
      seriesMark: seriesPoint ? teamPoint.seconds : null };
    if (series) mountPlot(plot, series);
    else
      $('chart').textContent = seriesError
        ? words('시계열을 불러오지 못했습니다.', 'Could not load the time series.')
        : extra && detail.config?.extra_manifest ? t('원본 기록은 MinIO에 보관됩니다.')
        : extra === 'parts' ? t('부품별 자세는 상세 자료의 poses.npz에 있습니다.')
        : t(extra ? '물리 단계별 연체 시계열이 기록되지 않았습니다.' : '시계열이 기록되지 않았습니다.');
    const metrics = extra
      ? extraMetrics(detail).map(m => ({...m, title: t(m.label), value: m.value === null ? null : format(m.value,6)}))
      : displayMetrics(next.test_type, detail.metrics);
    const get = (k) => metrics.find((m) => m.key === k)?.value;
    const status = get('success');
    const phase = get('fail_phase');
    const result = extra ? t(({diverged:'발산', unsettled:'미정지'})[detail.source_status] ?? '실행 완료') : [
      status === 1 ? words('파지 성공','Grasp succeeded') : status === 0 ? words('파지 실패','Grasp failed') : '',
      get('fail_code'),
      phase === 'lift' ? words('들어 올리기','Lift') : phase,
    ]
      .filter(value => value != null && value !== '')
      .join(' · ');
    for (const [key, params] of spinNotes(detail)) $('chart').append(' ', t(key, params));
    $('resultText').textContent = result;
    $('resultText').className = status === 0 || detail.source_status === 'diverged' ? 'failed' : '';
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
          t(m.title),
          m.value == null ? t('미측정') : word ? t(word) + ' (' + m.value + ')' : m.value + ' ' + m.unit
        )
      );
    }
    $('chart').append(facts);
    verified.teamMarks = teamCitations(shared,decision,runLabel)
      .filter(({point,run:r}) => r.run_id===run.run_id && point.channel==='video' && Number.isFinite(point.seconds))
      .map(({point}) => ({...point,run_id:run.run_id,author:decision.reviewer}));
    if (extra) {
      renderReplay(detail, teamPoint ? citedClipTime(teamPoint,verified.v) : verified.marks[0]?.seconds);
    } else renderMedia(teamPoint);
    renderOpinions();
  } catch {
    if (task.signal.aborted) return;
    resetRun();
    $('stage').textContent = '이 실행과 공개 근거를 확인하지 못했습니다. ';
    $('stage').append(control('다시 확인', () => select(next), 'link'));
  }
}
const opinionGroups = new WeakMap();
const pinTopics = new WeakMap();
let compact = false;
try { compact = localStorage.getItem('simasset-compact-opinions') === 'true'; } catch {}
function opinion(item, topic) {
  const terms = topic?.group.terms ?? [];
  const excerpt = topic?.state.related && item.memo ? relatedSentences(item.memo, terms) : item.memo;
  const row = document.createElement('article');
  row.className = 'op-row';

  row.innerHTML =
    '<div class="line op-byline"><bdi class="op-author"></bdi><span class="badge"></span></div><p dir="auto"></p><div class="op-links"></div>';
  row.querySelector('bdi').textContent = item.reviewer_name;
  const pinned = pins.includes(item);
  const pin = control(
    t(pinned ? '고정 해제' : '고정'),
    () => {
      pins = togglePin(pins, item);
      if (pinned) pinTopics.delete(item);
      else if (topic) pinTopics.set(item, topic);
      if (!pinned && pins.length === 2) panel = 'pins';
      if (panel === 'pins' && pins.length === 0) panel = 'all';
      renderOpinions();
    },
    'pin-opinion'
  );
  pin.setAttribute('aria-label', item.reviewer_name + ' · ' + pin.textContent);
  pin.setAttribute('aria-pressed', pinned);
  pin.disabled = !pinned && pins.length === 2;
  if (pin.disabled) pin.title = t('고정한 의견을 하나 해제하고 선택해주세요.');
  row.querySelector('.op-byline').append(pin);
  const verdict = row.querySelector('.badge');
  verdict.textContent = t(label[item.outcome]);
  verdict.classList.add(item.outcome);
  if (item.memo?.trim()) highlightMemo(row.querySelector('p'), excerpt, terms);
  else row.querySelector('p').textContent = t('별도 메모가 없습니다.');
  if (item.memo?.trim()) {
    const memo = row.querySelector('p');
    const shortened = excerpt !== item.memo;
    const expand = control(words('원문 보기','Read more'), () => {
      const expanded = memo.classList.toggle('expanded');
      if (shortened) highlightMemo(memo, expanded ? item.memo : excerpt, terms);
      expand.setAttribute('aria-expanded',String(expanded));
      expand.textContent = expanded ? words('접기','Collapse') : words('원문 보기','Read more');
    }, 'op-expand');
    expand.setAttribute('aria-expanded','false');
    if (shortened) expand.classList.add('op-excerpt');
    memo.after(expand);
    const measure = () => {
      if (!memo.classList.contains('expanded')) expand.hidden = !shortened && memo.scrollHeight <= memo.clientHeight + 1;
    };
    requestAnimationFrame(measure);
    if (compact) measure();
  }
  const {runs:cited,points,reasons:scopedReasons} = topicEvidence(item,topic,shared.runs);
  const scenes = points.filter((point) => namedMark(shared, item, point) ||
    (Number.isFinite(point.seconds) && shared.runs.some(r => r.run_id === point.run_id &&
      r.artifacts.some(a => a.artifact_id === point.artifact_id && a.channel === 'soft' &&
        a.references.some(ref => ref.seconds === point.seconds)))));
  if (!item.memo?.trim() && scenes.length) {
    row.querySelector('p').textContent = words('근거 장면 ' + scenes.length + '개', 'Scenes ' + scenes.length);
  }
  const tags = scopedReasons.filter(reasonName);
  if (tags.length) {
    const tag = document.createElement('small');
    tag.textContent = tags.map((id) => t(reasonName(id))).join(' · ');
    row.querySelector('p').before(tag);
  }
  const links = row.querySelector('.op-links');

  for (const r of shared.runs) {
    if (!cited.includes(r) && (topic || !scopedReasons.includes(r.test_type + ':' + r.condition))) continue;
    const heading = [t(testLabel(r.test_type)), publishedCondition(r,shared), t('시드 {seed}', { seed: r.seed })];
    const marks = scenes.filter((point) => point.run_id === r.run_id);
    if (r === run && marks.length && pair) continue;
    for (const point of marks.length ? marks : [undefined]) {
      const file = point && r.artifacts.find(a => a.artifact_id === point.artifact_id);
      const stamp = point ? ' · ' + (file?.channel === 'soft' ? t('연체 시계열') + ' ' : '') +
        point.seconds + words('초',' s') : '';
      const b = control(heading.join(' · ') + stamp + ' ›', () => select(r,point));
      b.setAttribute('aria-pressed', run === r);
      links.append(b);
    }
  }
  for (const point of scenes) {
    if (point.run_id !== run.run_id || !pair) continue;
    const target = document.createElement('div');
    const channel = t(point.artifact_id === verified.v ? '외형' : '충돌');
    const reasons = linkedReasons(item, point).filter(id=>scopedReasons.includes(id)).map(id => t(reasonName(id) ?? id));
    if (reasons.length && !tags.length) target.textContent = reasons.join(' · ') + ' ';
    target.append(control(t('{channel} {seconds}초', { channel, seconds: point.seconds.toFixed(3) }), () => openMark(point)));
    if (meeting) {
      for (const slot of ['A', 'B']) {
        const button = control(t('{slot}에 고정', { slot }), () => openMark(point, slot));
        button.dataset.slot = slot;
        target.append(button);
      }
    }
    links.append(target);
  }
  return row;
}

function topicControls(host, topic, explicit = false) {
  const { group, mode, state } = topic;
  const controls = document.createElement('div');
  controls.className = 'topic-controls';
  host.append(controls);
  for (const [related, label] of [[true, words('관련 문장', 'Related sentences')], [false, words('전체 원문', 'Full text')]]) {
    const button = control(label, () => {
      state.related = related;
      renderOpinions();
    });
    button.setAttribute('aria-pressed', Boolean(state.related) === related);
    controls.append(button);
  }
  if (!group) return;
  const enabled = state.linked !== false;
  const toggle = control(words('연동', 'Link'), () => {
    state.linked = !enabled;
    renderOpinions();
    if (!enabled) jump();
  }, 'topic-link');
  toggle.innerHTML = icon('link');
  toggle.ariaLabel = toggle.title = words('관련 실행과 그래프 연동', 'Link run and chart');
  toggle.setAttribute('aria-pressed', enabled);
  controls.append(toggle);
  function jump() {
    const target = uniqueTopicRun(group);
    if (target && target !== run) select(target);
  }
  focusTopic(group, mode, enabled);
  if(mode==='issue' && group.key && panel==='all'){
    mountIssueRecord($('info'),shared,group,text=>{
      const draft=drafts.get(noteKey(selected));
      if (!draft) return;
      copyIssueRecord(draft,group,text);
      panel='note';
      renderOpinions();
    });
    const issueRow=$('info').querySelector('.issue-record');
    issueRow.querySelector('strong').textContent=words('쟁점 기록 · 임시','Issue · unsaved');
    if (decision) issueRow.querySelector('.issue-copy').textContent=words('검토 메모에 복사','Copy to notes');
  }
  if (explicit && enabled) jump();
}

function renderOpinions() {
  const host = $('info'),
    votes = shared.outcomes;
  const left = host.querySelector('#opinionList')?.scrollTop || 0;
  const prior = host.scrollTop;
  delete host.dataset.opinionMode;
  host.innerHTML =
    '<div class="summary-top"><div class="line"><h2>' + words('에셋 전체 판정','Asset verdict') + '</h2><span id="decision"></span></div><div class="vote-line"></div><div class="bar"></div></div>' +
    '<div class="read-switch"><div class="tabs"></div><select aria-label="의견 필터" id="opFilter"></select></div>' +
    '<div id="opinionList"></div>';
  $('decision').textContent = decision
    ? words('팀 ', 'Team · ') + t(label[decision.outcome]) : words('팀 미확정','Undecided');
  const notes = (shared.opinions ?? []).filter(o => o.memo?.trim()).length;
  if (shared.opinions?.length && ['all','pins'].includes(panel)) {
    const toggle = control('', () => {
      compact = !compact;
      try { localStorage.setItem('simasset-compact-opinions',String(compact)); } catch {}
      renderOpinions();
    }, 'op-density');
    function updateDensity() {
      host.classList.toggle('op-compact', compact);
      toggle.textContent = compact ? words('원문 펼치기','Expand notes') : words('짧게 보기','Compact');
      toggle.setAttribute('aria-pressed', String(compact));
    }
    updateDensity();
    host.querySelector('.summary-top .line').insertBefore(toggle, $('decision'));
  }
  if (shared.opinions?.length) {
    const caption = document.createElement('small');
    caption.textContent = (document.documentElement.lang === 'en' ? 'Notes ' : '사유 작성 ') + notes + '/' + shared.opinions.length;
    host.querySelector('.vote-line').append(caption);
  }
  $('opFilter').setAttribute('aria-label', t('의견 필터'));
  $('opFilter').add(new Option(t('전체'), 'all'));
  for (const [code, color] of [
    ['pass', 'green'],
    ['fail', 'red'],
    ['inconclusive', 'amber'],
  ]) {
    const n = Number.isInteger(votes[code]) && votes[code] >= 0 ? votes[code] : null;
    host
      .querySelector('.vote-line')
      .insertAdjacentHTML('beforeend', '<span>' + t(label[code]) + ' <b>' + (n ?? '—') + '</b></span>');
    if (n)
      host
        .querySelector('.bar')
        .insertAdjacentHTML('beforeend', '<i style="--t:var(--' + color + ');flex:' + n + '"></i>');
    $('opFilter').add(new Option(t(label[code]), code));
  }
  for (const [id, count] of observationCounts(shared.opinions ?? [])) {
    $('opFilter').add(new Option(t(reasonName(id)) + ' · ' + count, id));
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
    [t('의견 {count}', { count: opinions.length }), 'all'],
    [t('고정 {count}/2', { count: pins.length }), 'pins'],
    [t('요약'), 'summary'],
    ...(panel === 'note' ? [[t('결론 초안'), 'note']] : []),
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
  if (panel !== 'all' && panel !== 'pins') focusTopic(null, 'reviewer', false);
  {
    const row = selected,
      publication = shared,
      task = caseTask;
    const key = noteKey(row);
    const priorDraft = drafts.get(key);
    if (!priorDraft || !samePublication(priorDraft.publication, publication)) {
      const draft = bridge.draft?.(row) ?? { text: '', selection: '' };
      drafts.set(key, { ...draft, publication });
    }
    drawer.render(
      { panel, box, decision, shared, runLabel, select, discussions,
        showPanel: next => {
          if (next === 'note' && $('infoToggle')?.getAttribute('aria-expanded') === 'false') $('infoToggle').click();
          panel = next; renderOpinions(); } },
      drafts.get(key),
      () => ({
        label: runLabel(run) + words(' · 시드 ', ' · Seed ') + run.seed + ' · ' + run.run_id,
        points: comparison ? comparison.getTimes() : !crossTask && pair?.ready() ? [{ seconds: pair.time() }] : [],
      }),
      canRecord && bridge.transfer
        ? async (draft) => {
            const latest = await bridge.read(row, task.signal);
            if (task.signal.aborted || !samePublication(publication, latest.shared) || !latest.canRecord)
              throw Error();
            await bridge.transfer(row, draft);
          }
        : null,
      publication,
      runLabel,
      publication.ai_enabled && publication.opinions?.length >= 2 && bridge.assist ? async adopted => {
        const answer = await bridge.assist(row, adopted, task.signal);
        if (task.signal.aborted || !samePublication(publication, (await bridge.read(row, task.signal)).shared))
          throw Error();
        return answer;
      } : null
    );
  }
  if(panel==='note' && decision){
    const draft=drafts.get(noteKey(selected));
    const title=document.createElement('label');
    title.textContent=words('검토 메모 · 창을 닫으면 사라집니다. 확정된 판정은 유지됩니다.','Local notes expire on close. The verdict is unchanged.');
    const input=document.createElement('textarea');
    input.rows=4;
    input.value=draft.text;
    input.oninput=()=>{draft.text=input.value;};
    title.append(input);
    title.className='local-issue-note';
    const copyNote=control(words('메모 복사','Copy notes'), async()=>{
      try{await navigator.clipboard.writeText(input.value);copyNote.textContent=words('복사 완료','Copied');}
      catch{input.focus();input.select();}
    });
    box.append(title,copyNote);
  }
  if (panel === 'pins') {
    box.classList.add('pinned-opinions');
    if (!pins.length)
      box.textContent = t('의견에서 이름 옆의 고정을 누르면 두 사람의 의견을 비교할 수 있습니다.');
    const first = pinTopics.get(pins[0]);
    const common = first && pins.every((item) => {
      const topic = pinTopics.get(item);
      return topic?.mode === first.mode && topic.group.key === first.group.key;
    });
    const group = common && groupOpinions(pins, shared.runs, first.mode, reasonName)
      .find((entry) => entry.key === first.group.key);
    if (!group) focusTopic(null, 'reviewer', false);
    if (pins.some((item) => pinTopics.has(item))) {
      const header = document.createElement('div');
      header.className = 'pinned-topics';
      box.before(header);
      if (group) header.textContent = t(group.label);
      topicControls(header, { ...first, state: opinionGroups.get(shared), group });
    }
    for (const item of pins) box.append(opinion(item, pinTopics.get(item)));
    if (pins.length === 1)
      box.append(
        control(
          t('다른 의견 고르기'),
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
      renderDecisionMemo(box, decision.details.memo, shared);
    }
    renderTeamCitations(box, shared, decision, runLabel, select);
    for (const reason of shared.reasons) {
      const targets = shared.runs.filter(r => r.test_type + ':' + r.condition === reason.reason);
      const count = reason.count + words('명',' reviewers');
      if (targets.length === 1) {
        const [r] = targets;
        box.append(control(runLabel(r) + ' · ' + count, () => select(r), 'reason'));
      } else {
        // A condition-level reason carries no seed. Let the reviewer choose explicitly.
        const title = targets.length ? runLabel(targets[0]) : reasonName(reason.reason) ?? reason.reason;
        box.insertAdjacentHTML('beforeend', fact(title, count));
        for (const r of targets) box.append(control(
          t('시드 {seed}', {seed:r.seed}) + ' · ' + r.run_id.slice(0,8), () => select(r), 'reason'));
      }
    }
    box.insertAdjacentHTML(
      'beforeend',
      fact('회차 기준', shared.rubric_version) + fact('에셋 버전', shared.asset_hash.slice(0, 8))
    );
  } else if (panel !== 'note') {
    const matched = opinions.filter((o) => filter === 'all' || filter === o.outcome || o.reasons?.includes(filter));
    if (!opinionGroups.has(shared)) opinionGroups.set(shared, {related:true});
    const state = opinionGroups.get(shared);
    const selector = document.createElement('div');
    box.before(selector);
    mountOpinionGroups(selector, {
      opinions: matched,
      runs: shared.runs,
      reasonName,
      currentRun: run,
      state,
      render(items, terms, group, explicit) {
        box.replaceChildren();
        box.scrollTop = 0;
        const topic = group?.key && state.mode !== 'reviewer' ? { group, mode: state.mode, state } : null;
        host.dataset.opinionMode=state.mode;
        host.querySelector('.issue-record')?.remove();
        selector.querySelector('.topic-controls')?.remove();
        const folded = document.createElement('details');
        folded.className = 'rest';
        for (const section of groupedOpinions(items,state.mode)){
          if(section.label){
            const h=document.createElement('h3');
            h.className='opinion-outcome';
            h.dataset.outcome=section.outcome;
            h.textContent=section.label;
            box.append(h);
          }
          for(const item of section.items){
          const include = item.memo?.trim() || item.reasons?.length || item.evidence_points?.length;
            (include || section.label ? box : folded).append(opinion(item, topic));
          }
        }
        if (!items.length) box.textContent = t('해당 의견이 없습니다.');
        if (folded.childElementCount) {
          const summary = document.createElement('summary');
          summary.textContent = t('메모 없는 의견 {count}개', { count: folded.childElementCount });
          folded.prepend(summary);
          folded.open = !box.childElementCount;
          box.append(folded);
        }
        if (topic) topicControls(selector, topic, explicit);
        else focusTopic(null, 'reviewer', false);
      },
    });
  }
  if (panel === 'pins') box.scrollTop = 0;
  else box.scrollTop = host.dataset.opinionMode === 'issue' ? 0 : left;
  host.scrollTop = prior;
}
window.startDesk = (options) => {
  bridge = options;
  setLanguage(options.lang, false);
  theme(options.dark);
  $('round').textContent = options.row.round_id;
  $('collapse').innerHTML = icon('rail');
  $('collapse').onclick = $('shade').onclick = () => rail(true);
  $('query').oninput = list;
  onAliasChange(() => {
    list();
    if (selected) $('heading').querySelector('h1').textContent = name(selected);
  });
  $('order').onclick = () => {
    order *= -1;
    $('order').textContent = words('불통과 / 제출 ', 'Rejected / submitted ') + (order === 1 ? '↑' : '↓');
    list();
  };
  $('exit').onclick = options.close;
  const action = (id, glyph, text) => {
    const el = $(id);
    el.innerHTML = icon(glyph);
    el.title = el.ariaLabel = text;
  };
  action('exit', 'close', words('비교 닫기','Close comparison'));
  action('openRail', 'rail', words('목록 펼치기','Show list'));
  action('toolMenu', 'share', words('공유 및 보기 설정','Sharing and display'));
  const mode = $('viewMode');
  mode.title = mode.ariaLabel = words('보기 방식','View mode');
  if (options.lang === 'en') {
    ['Basic','Meeting','Present'].forEach((text,i) => mode.options[i].text = text);
    for (const link of document.querySelectorAll('header nav a:not([data-theme-link])'))
      link.textContent = t(link.textContent);
    $('query').placeholder = $('query').ariaLabel = 'Search assets';
    $('rail').querySelector('h2').textContent = 'Review list';
    $('rail').querySelector('.order span').textContent = 'Published';
    $('order').textContent = 'Rejected / submitted ↑';
  }
  mode.onchange = () => {
    const value = mode.value;
    if ((value !== 'basic') !== meeting) setMeeting(value !== 'basic');
    showcase(value === 'slides');
  };
  $('same').onclick = () => { closeCompareMenu(); compare(false); };
  $('dual').onclick = () => { closeCompareMenu(true); if (!comparison) compare(true); };
  $('cross').onclick = () => { closeCompareMenu(true); openRuns(); };
  document.addEventListener('pointerdown', e => {
    if (!$('compareMenu').contains(e.target)) closeCompareMenu();
  });
  $('compareMenu').addEventListener('focusout', e => {
    if (e.relatedTarget && !$('compareMenu').contains(e.relatedTarget)) closeCompareMenu();
  });
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape' || document.fullscreenElement) return;
    e.preventDefault();
    if ($('compareMenu').open) return closeCompareMenu(true);
    if ($('meetingTools').open) { $('meetingTools').open = false; $('toolMenu').focus(); return; }
    if (drawer.close()) return;
    if (document.body.classList.contains('showcase')) return showcase(false);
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
          cross: snapshotRuns?.(),
          topic: opinionGroups.get(shared),
          point: !crossTask && !comparison && (pair ?? replay)?.ready()
            ? {seconds: (pair ?? replay).time(), artifact_id: verified.v} : null,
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
  tools = installMeetingTools({
    bridge, choose, select, setMeeting,
    state: () => ({rows,selected,shared,run,clock:pair ?? replay,comparison:comparison||crossTask,meeting}),
  });
  choose(options.row).then(() => tools.start(options.scene));
  queue().catch(() => {
    $('list').textContent = '목록을 불러오지 못했습니다.';
  });
};
if (window === window.parent)
  document.body.textContent = '함께 검토에서 에셋을 선택한 뒤 비교 화면 열기를 눌러주세요.';

else {
  const infoToggle=document.createElement('button'); infoToggle.id='infoToggle';
  $('theme').before(infoToggle);
  infoToggle.innerHTML = icon('panel');
  infoToggle.setAttribute('aria-controls','info');
pane({root:$('work'),side:$('info'),toggle:infoToggle,handle:divider($('work'),'의견 너비 조절'),
  key:'meeting-opinions',right:true,min:270,maximum:w=>w*.52,opened:()=>words('의견 접기','Hide opinions'),closed:()=>words('의견 펼치기','Show opinions')});
pane({root:$('desk'),side:$('rail'),external:true,handle:divider($('desk'),'목록 너비 조절'),
  key:'meeting-list',min:220,maximum:w=>w*.34});
}
