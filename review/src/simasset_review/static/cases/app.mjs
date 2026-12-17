import { $, esc, icon, name as koreanName } from '../meeting/ui.mjs';
import { ReviewerSession } from '../reviewer-session.mjs';
import { words, filters, metrics } from './labels.mjs';
import { evidenceFor, isTime, mountEvidence, timeKey, matchesEvidence } from './evidence.mjs';

const API = '/api/case-search';
const database = document.querySelector('meta[name="case-source"]')?.content === 'database';
const prefs = new URLSearchParams(location.search);
const demo = prefs.get('asset') || 'D00048';
const getPref = (key) => { try { return localStorage.getItem(key); } catch { return null; } };
const setPref = (key, value) => { try { localStorage.setItem(key, value); } catch { /* Optional setting. */ } };
let lang = (prefs.get('lang') || getPref('simasset-language')) === 'en' ? 'en' : 'ko';
let dark = (prefs.get('theme') || getPref('simasset-theme') || 'dark') === 'dark';
let restrictions = false;
const primaryFilters = ['test', 'condition', 'team', 'channel'];
const secondaryFilters = ['event', 'personal', 'reviewer', 'evidence'];
const performanceMetrics = {
  pick: ['success','fail_code','fail_phase','lift_slip_mm','mass_kg','required_mu','precheck'],
  settle: ['settle_class','jitter','max_jitter_mm'],
  drop: ['toppled','peak_pen','rest_pen'],
  incline: ['mode_match','motion_mode','mu_k_eff'],
  probe: ['probe_pass','probe_depth_ratio','peak_pen'],
  spin: ['expected_stable','axis_dev_max_deg','axis_dev_final_deg'],
};

let query = '', inputTimer, sort = 'relevance', semanticEnabled = true;
let filterValues = {}, ignored = new Set(), discoveredReviewers = [];
let searchResult, resultError, resultTask, detailTask;
let readingRelated = false;
let selectedId, detail, matching, activeEvidence, metricRun, panel = 'opinions';
let pins = [], disposers = [], listScroll = 0, compareOpen = false;
let attention;
let suspended = false;

const bilingual = (pair, fallback) => pair?.[lang === 'en' ? 1 : 0] ?? fallback;
const text = (key, values = {}) => bilingual(words[key], key).replace(/\{(\w+)\}/g, (_, key) => values[key] ?? '');
const optionLabel = (key, value) => bilingual(filters[key]?.options[value], value);
const metricLabel = (key) => bilingual(metrics[key], key);
const blank = (key) => '<p class="empty">' + esc(text(key)) + '</p>';
const label = (key) => esc(text(key));
const status = (value) => optionLabel('team', value);
const badge = (value, prefix = '') => '<span class="badge ' +
  (['pass', 'fail', 'inconclusive'].includes(value) ? value : '') + '">' + esc(prefix + status(value)) + '</span>';
const locale = () => lang === 'en' ? 'en-US' : 'ko-KR';
const numeric = (value, precision = 6) => isTime(value) ?
  new Intl.NumberFormat(locale(), { minimumFractionDigits: 3, maximumFractionDigits: precision, useGrouping: false }).format(value) :
  String(value ?? '');
const time = (value, precision) => numeric(value, precision) + (lang === 'ko' ? '초' : ' s');
const keyAsset = (raw) => /^palatial_([dn]?\d+)-/i.exec(raw)?.[1].toUpperCase() ??
  raw.replace(/^libero_/, '').replace(/_sim$/, '');
function assetName(asset) {
  if (lang === 'ko') return koreanName({ asset });
  const simple = asset.replace(/^(libero_|palatial_([dn]?\d+-)?)/i, '')
    .replace(/_sim$/, '').replace(/-[0-9a-f]{6}$/i, '').replaceAll(/[-_]/g, ' ');
  return simple.replace(/^./, (value) => value.toUpperCase());
}

async function http(path, options = {}) {
  const response = await fetch(path, { cache: 'no-store', ...options });
  if (!response.ok) throw Object.assign(Error(String(response.status)), { status: response.status });
  return response;
}

const session = database ? new ReviewerSession(
  async (path, options) => (await http(path, options)).json(),
  { changed: () => refresh(), warn: () => {}, failed: () => clearAccess() }
) : null;

async function request(path, options = {}) {
  try {
    return await http(path, { ...options, headers: { ...options.headers, ...session?.headers() } });
  } catch (error) {
    if (error.status === 403 && !options.signal?.aborted) clearAccess();
    throw error;
  }
}

function removeMedia() {
  disposers.forEach((dispose) => dispose());
  disposers = [];
}

function clearAccess() {
  restrictions = true;
  searchResult = detail = matching = activeEvidence = null;
  discoveredReviewers = [];
  pins = [];
  attention = null;
  resultTask?.abort();
  detailTask?.abort();
  removeMedia();
  if (compareOpen) {
    compareOpen = false;
    $('search-view').hidden = false;
    $('compare-view').hidden = true;
  }
  $('compare-view').replaceChildren();
  drawFilters();
  drawResults();
  drawDetail();
}

function optionMarkup(key, chosen) {
  const spec = filters[key];
  const options = key === 'reviewer' ?
    discoveredReviewers.map((reviewer) => [reviewer.id, reviewer.name]) :
    Object.entries(spec.options).map(([value, pair]) => [value, bilingual(pair)]);
  return [['', bilingual(spec.all)], ...options].map(([value, title]) =>
    '<option class="option-group" value="' + esc(value) + '"' + (value === chosen ? ' selected' : '') +
    '>' + esc(title) + '</option>'
  ).join('');
}
function selectFilter(key) {
  return '<select id="filter-' + key + '" name="' + key + '" data-on="' + Boolean(filterValues[key]) + '" aria-label="' +
    esc(bilingual(filters[key].label)) + '">' + optionMarkup(key, filterValues[key] || '') + '</select>';
}
function drawFilters() {
  const host = $('filters');
  const open = host.querySelector('details')?.open;
  host.innerHTML = primaryFilters.map(selectFilter).join('') +
    '<details' + (open ? ' open' : '') + '><summary>' + label('moreFilters') + '</summary>' +
    '<div class="advanced-panel">' + secondaryFilters.map((key) =>
      '<label>' + esc(bilingual(filters[key].label)) + selectFilter(key) + '</label>').join('') +
    '<div id="range-filter" hidden></div>' +
    '<label class="check"><input id="semantic" type="checkbox"' + (semanticEnabled ? ' checked' : '') + '>' + label('semanticOption') +
    '</label></div></details><button type="button" class="reset">' + label('reset') + '</button>';
  for (const key of [...primaryFilters, ...secondaryFilters]) {
    $('filter-' + key).addEventListener('change', (event) => {
      setFilter(key, event.target.value);
      event.target.dataset.on = Boolean(event.target.value);
      drawThreshold();
      search(false);
    });
  }
  $('semantic').addEventListener('change', (event) => {
    semanticEnabled = event.target.checked;
    if (!semanticEnabled) search(false);
  });
  host.querySelector('.reset').onclick = () => {
    clearTimeout(inputTimer);
    query = $('search-input').value = '';
    filterValues = {};
    ignored.clear();
    drawFilters();
    search(false);
  };
  drawThreshold();
}
function effective(key) {
  return Object.hasOwn(filterValues, key) ? filterValues[key] : (ignored.has(key) ? '' : searchResult?.inferred?.[key]);
}
function setFilter(key, value) {
  if (value === '') {
    delete filterValues[key];
    if (searchResult?.inferred?.[key] !== undefined) ignored.add(key);
  } else {
    filterValues[key] = value;
    ignored.delete(key);
  }
  if (key === 'event') {
    delete filterValues.threshold;
    delete filterValues.op;
  }
}
function drawThreshold() {
  const host = $('range-filter');
  const event = effective('event');
  const active = ['peak20', 'turn90'].includes(event);
  host.hidden = !active;
  if (!active) {
    host.replaceChildren();
    return;
  }
  const suggested = event === 'peak20' ? '20' : '90';
  const op = effective('op') || '>';
  const threshold = effective('threshold') || suggested;
  host.innerHTML = '<label>' + label('operator') + '<select id="threshold-op" aria-label="' + label('operator') +
    '">' + ['>', '>=', '<', '<=', '='].map((symbol) => '<option value="' + esc(symbol) + '"' +
      (symbol === op ? ' selected' : '') + '>' + esc(symbol.replace('>=', '≥').replace('<=', '≤')) + '</option>').join('') +
    '</select></label><label>' + label('threshold') + ' (' + (event === 'peak20' ? 'mm' : '°') + ')<input type="number" id="threshold-value" step="any" min="0" value="' +
    esc(threshold) + '" required></label>';
  const update = () => {
    if (!$('threshold-value').checkValidity()) return;
    filterValues.threshold = $('threshold-value').value;
    filterValues.op = $('threshold-op').value;
    search(false);
  };
  $('threshold-value').addEventListener('change', update);
  $('threshold-op').addEventListener('change', update);
}

function drawConditions() {
  const host = $('conditions');
  const clarification = $('clarification');
  host.replaceChildren();
  host.hidden = !searchResult;
  clarification.replaceChildren();
  clarification.hidden = !searchResult || !/^(실패|fail(?:ure|ed)?)\s*[?.!]*$/i.test(query.trim());
  if (!searchResult) return;
  const detected = Object.entries(searchResult.inferred || {}).filter(([key]) =>
    !['op', 'threshold', 'not_event'].includes(key));
  const descriptions = lang === 'en' ? searchResult.applied_en || [] : searchResult.applied || [];
  const applied = Object.entries(filterValues)
    .filter(([key, value]) => value && primaryFilters.concat(secondaryFilters).includes(key));
  const active = [...applied, ...detected.filter(([key]) => !Object.hasOwn(filterValues, key))];
  if (active.length) {
    const title = document.createElement('span');
    title.textContent = text('inferred');
    title.className = 'muted';
    host.append(title);
  }
  active.forEach(([key, value]) => {
    const chip = document.createElement('span');
    chip.className = 'chip';
    const numericEvent = key === 'event' && ['peak20', 'turn90'].includes(value);
    let caption = optionLabel(key, value);
    if (key === 'reviewer') caption = discoveredReviewers.find(r => r.id === value)?.name || value;
    if (key === 'simulator') caption = text('isaac');
    if (key === 'not_team') caption = text('notTeam') + ' · ' + optionLabel('team', value);
    if (key === 'team' || key === 'personal') caption = bilingual(filters[key].label) + ' · ' + caption;
    if (key === 'event') {
      const join = value.includes('+') ? [' 및 ', ' and '] : [' 또는 ', ' or '];
      caption = value.split(/[+|]/).map(stage => optionLabel(key, stage)).join(bilingual(join));
      if (effective('not_event')) caption = text('notEvent') + ' · ' + caption;
    }
    chip.textContent = caption;
    if (numericEvent) {
      chip.textContent += ' ' + (effective('op') || '>') + ' ' +
        (effective('threshold') || (value === 'peak20' ? 20 : 90)) + (value === 'peak20' ? ' mm' : '°');
    }
    const del = document.createElement('button');
    del.type = 'button';
    del.textContent = '×';
    del.setAttribute('aria-label', text('remove') + ' · ' + chip.textContent);
    del.onclick = () => {
      setFilter(key, '');
      ignored.add(key);
      drawFilters();
      search(false);
    };
    chip.append(del);
    host.append(chip);
  });
  if (descriptions.length && !active.length && clarification.hidden) {
    const description = document.createElement('span');
    description.className = 'muted';
    description.textContent = descriptions.join(' · ');
    host.append(description);
  }
  const mode = document.createElement('span');
  mode.className = 'mode';
  const statuses = { active: 'semanticActive', disabled: 'semanticDisabled', unavailable: 'semanticUnavailable' };
  mode.textContent = text(statuses[searchResult.semantic_status] || 'semanticDisabled');
  host.append(mode);
  if (!clarification.hidden) {
    clarification.append(text('clarification'));
    for (const [key, value, title] of [['event','pick_fail','testFailure'], ['team','fail','teamFailure']]) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'outline';
      button.textContent = text(title);
      button.onclick = () => {
        query = $('search-input').value = '';
        setFilter(key, value);
        drawFilters();
        search(false);
      };
      clarification.append(button);
    }
  }
}

function accessBox() {
  return '<p class="empty status-error">' + label('restricted') +
    (database ? ' <a class="link" href="/">' + label('selectReviewer') + '</a>' : '') + '</p>';
}
function snippet(textValue) {
  const source = String(textValue ?? '');
  const terms = query.normalize('NFC').split(/[\s,!?;]+/).filter((term) => term.length > 1)
    .map((term) => term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  if (!terms.length) return esc(source);
  const matches = new RegExp('(' + terms.join('|') + ')', 'giu');
  return source.split(matches).map((part, i) => i % 2 ? '<mark>' + esc(part) + '</mark>' : esc(part)).join('');
}

function drawResults() {
  const results = $('results');
  const pos = results.scrollTop;
  $('result-count').textContent = searchResult ?
    text('count', { count: searchResult.results.length, total: searchResult.total_assets }) : '';
  if (!searchResult) {
    results.innerHTML = restrictions ? accessBox() : blank(resultError || 'loading');
    drawConditions();
    return;
  }
  drawConditions();
  const entries = [...(readingRelated ? searchResult.related : searchResult.results)];
  if (sort === 'name') entries.sort((a, b) => assetName(a.asset).localeCompare(assetName(b.asset), locale()));
  if (sort === 'relevance' && !query && !Object.values(filterValues).some(Boolean)) {
    const preferred = [demo.toLowerCase(), 'white_bowl', 'red_bowl', 'ketchup', 'd00055'];
    const priority = (entry) => {
      const shortId = keyAsset(entry.asset).toLowerCase();
      const first = preferred.findIndex((id) => id === shortId || id === entry.id);
      return first < 0 ? preferred.length : first;
    };
    entries.sort((a, b) => priority(a) - priority(b));
  }
  if (sort === 'team') {
    const order = { fail: 0, pass: 1, inconclusive: 2, pending: 3 };
    entries.sort((a, b) => order[a.team_outcome] - order[b.team_outcome]);
  }
  results.innerHTML = entries.map((entry) => {
    const thumb = entry.thumbnail_url?.startsWith(API + '/') ?
      '<img src="' + esc(entry.thumbnail_url) + '" alt="" loading="lazy" decoding="async">' : '';
    const context = entry.snippet_source === '@team' ? text('matchTeam') :
      entry.snippet_source ? discoveredReviewers.find((reviewer) => reviewer.id === entry.snippet_source)?.name || text('matchIndividual') :
      entry.run_ids?.length ? text('matchRun') : '';
    const title = assetName(entry.asset);
    return '<button type="button" class="result" data-id="' + esc(entry.id) + '" aria-current="' + (entry.id === selectedId) + '">' +
      '<span class="thumb">' + thumb + '<svg viewBox="0 0 32 36" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.5"><path d="m16 2 14 8v16l-14 8L2 26V10Z M2 10l14 8 14-8 M16 18v16"/></svg></span>' +
      '<span class="identity"><strong>' + esc(title) + '</strong><span class="id" title="' + esc(entry.id) +
      '">' + esc(keyAsset(entry.asset) + ' · ' + entry.id.slice(0, 8)) + '</span>' +
      (entry.snippet ? '<span class="snippet">' + (context ? esc(context) + ' · ' : '') +
        snippet(entry.snippet) + '</span>' : entry.run_ids?.length ?
        '<span class="snippet muted">' + esc(text('runCount', { count: entry.run_ids.length })) + '</span>' : '') +
      '</span>' + badge(entry.team_outcome) + '</button>';
  }).join('') || blank('resultsNone');
  if (searchResult.related?.length && !searchResult.results.length) {
    const note = document.createElement('div');
    note.className = 'related-notice';
    const more = document.createElement('button');
    more.type = 'button';
    more.className = 'link';
    more.textContent = text(readingRelated ? 'hideRelated' : 'showRelated');
    more.onclick = () => {
      readingRelated = !readingRelated;
      choose(readingRelated ? searchResult.related[0].id : undefined);
    };
    if (readingRelated) note.append(text('relatedOnly'), ' ');
    note.append(more);
    if (readingRelated) results.prepend(note);
    else results.append(note);
  }
  results.querySelectorAll('.result').forEach((button) => {
    button.onclick = () => choose(button.dataset.id, { navigate: true });
    button.querySelector('img')?.addEventListener('error', (event) => event.target.remove(), { once: true });
  });
  results.scrollTop = pos || listScroll;
}

async function search(allowSemantic, restore = false) {
  if (suspended) return;
  const filtersPayload = { ...Object.fromEntries([...ignored].map((key) => [key, ''])), ...filterValues };
  const first = !searchResult;
  resultTask?.abort();
  detailTask?.abort();
  const task = resultTask = new AbortController();
  $('results').setAttribute('aria-busy', 'true');
  $('search-view').classList.add('searching');
  try {
    const response = await request(API, {
      method: 'POST', signal: task.signal, headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query, filters: filtersPayload, semantic: allowSemantic && semanticEnabled }),
    });
    const found = await response.json();
    if (task.signal.aborted) return;
    restrictions = false;
    readingRelated = false;
    searchResult = found;
    resultError = null;
    const reviewers = found.reviewers || [];
    if (JSON.stringify(reviewers) !== JSON.stringify(discoveredReviewers)) {
      discoveredReviewers = reviewers;
      drawFilters();
    } else if (!$('range-filter')?.contains(document.activeElement)) drawThreshold();
    const current = found.results.find((entry) => entry.id === selectedId);
    const suggested = first && !query && !Object.values(filterValues).some(Boolean) && found.results.find((entry) =>
      entry.id === demo || keyAsset(entry.asset).toLowerCase() === demo.toLowerCase()
    );
    const next = current || suggested || found.results[0];
    if (!restore && !current) listScroll = 0;
    drawResults();
    await choose(next?.id, { restore: Boolean(restore && selectedId === next?.id) });
    if (suggested && !restore) {
      const row = $('results').querySelector('[aria-current="true"]');
      if (row && row.offsetTop - $('results').offsetTop >= $('results').clientHeight) {
        row.scrollIntoView({ block: 'nearest' });
      }
    }
  } catch (error) {
    if (task.signal.aborted) return;
    searchResult = detail = null;
    discoveredReviewers = [];
    resultError = error.status === 403 ? 'restricted' : 'loadError';
    pins = [];
    if (compareOpen) closeCompare(false);
    removeMedia();
    drawFilters();
    drawResults();
    drawDetail();
  } finally {
    if (resultTask === task) {
      $('results').setAttribute('aria-busy', 'false');
      $('search-view').classList.remove('searching');
    }
  }
}

function opinionEvidence(row) {
  return (row.s.opinions || []).flatMap((opinion) => evidenceFor(row, opinion.evidence_points).map((evidence) => ({
    ...evidence, opinion, owner: opinion.reviewer_id,
  })));
}
function teamEvidence(row) {
  return evidenceFor(row, row.team?.details?.evidence).map((evidence) => ({
    ...evidence, opinion: { reviewer_name: text('selectedByTeam'), outcome: row.team.outcome }, owner: 'team',
  }));
}
const evidenceId = (evidence) => evidence ? JSON.stringify([evidence.owner, timeKey(evidence.point)]) : '';
const locate = (id) => [...opinionEvidence(detail), ...teamEvidence(detail)].find((item) => evidenceId(item) === id);
const frameType = (evidence) => evidence?.kind ? text(evidence.kind) : text('evidence');
function evidenceTitle(evidence) {
  const { run, kind, point } = evidence;
  const timed = isTime(point.seconds);
  const suffix = timed ? time(point.seconds) : kind === 'timeseries' ? text('timeseries') : kind === 'image' ? '' : text('allVideo');
  return [optionLabel('condition', run?.condition || ''), frameType(evidence), suffix].filter(Boolean).join(' · ');
}
function defaultEvidence(row) {
  const personal = opinionEvidence(row);
  const team = teamEvidence(row);
  const channel = effective('channel');
  const timeRequired = effective('evidence') === 'timed';
  if (effective('evidence') === 'none') return;
  const inScope = item => matchesEvidence(item, matching, channel, timeRequired);
  const available = [...personal, ...team].filter(inScope);
  const pick = (items) => items.find((item) => item.kind === 'visual') ?? items[0];
  if (matching?.team_match && !effective('personal') && !effective('reviewer') && team.some(inScope)) {
    return pick(team.filter(inScope));
  }
  if (matching?.run_ids.length || matching?.reviewers.length || channel || timeRequired) {
    return pick(available.filter(item => !matching?.reviewers.length || matching.reviewers.includes(item.owner)));
  }
  const grouped = new Map();
  personal.forEach((item) => {
    if (!inScope(item)) return;
    const group = grouped.get(item.point.run_id) ?? [];
    group.push(item);
    grouped.set(item.point.run_id, group);
  });
  const groups = [...grouped.values()];
  return pick(groups.find((group) => group[0].run.condition === 'rg6_160' && group.length > 1) ||
    groups.find((group) => group.length > 1) || available);
}
function defaultPair() {
  const refs = opinionEvidence(detail).filter((item) => item.kind);
  for (const runId of [activeEvidence?.run?.run_id, ...new Set(refs.map((item) => item.point.run_id))]) {
    const same = refs.filter((item) => item.point.run_id === runId);
    const first = same.find((item) => item.kind === 'collision') ?? same[0];
    const second = same.find((item) => item.owner !== first?.owner && item.kind === 'visual') ??
      same.find((item) => item.owner !== first?.owner);
    if (first && second) return [first, second];
  }
  return [];
}
const publication = (row) => row?.publication_token ?? JSON.stringify([
  row?.s?.round_id, row?.s?.asset_hash, row?.s?.opinions, row?.s?.runs, row?.team,
], (_, value) => value && typeof value === 'object' && !Array.isArray(value) ?
  Object.fromEntries(Object.keys(value).sort().map((key) => [key, value[key]])) : value);
async function loadDetail(id, signal) {
  return (await request(API + '/' + encodeURIComponent(id), { signal })).json();
}
async function choose(id, { navigate = false, restore = false } = {}) {
  detailTask?.abort();
  const before = detail;
  const previousId = selectedId;
  const previousEvidence = restore ? evidenceId(activeEvidence) : '';
  const previousPins = restore ? pins.map(evidenceId) : [];
  selectedId = id;
  detail = matching = activeEvidence = null;
  pins = [];
  if (!restore) {
    panel = 'opinions';
    metricRun = null;
    attention = null;
  }
  removeMedia();
  drawResults();
  drawDetail();
  if (!id) return;
  const task = detailTask = new AbortController();
  $('detail').setAttribute('aria-busy', 'true');
  try {
    const next = await loadDetail(id, task.signal);
    if (task.signal.aborted) return;
    detail = next;
    matching = (readingRelated ? searchResult?.related : searchResult?.results)?.find((entry) => entry.id === id);
    if (restore && before && publication(before) !== publication(next)) {
      attention = 'publicationChanged';
    } else {
      if (previousEvidence) activeEvidence = locate(previousEvidence);
      pins = previousPins.map(locate).filter(Boolean);
    }
    activeEvidence ||= defaultEvidence(detail);
    metricRun ||= matching?.run_ids[0] || activeEvidence?.run.run_id || detail.s.runs[0]?.run_id;
    if (!restore && matching?.team_match && !matching.reviewers.length) panel = 'team';
    drawDetail();
    if (compareOpen) {
      if (pins.length === 2) drawCompare();
      else closeCompare(false);
    }
    if (navigate && previousId !== id) {
      if (matchMedia('(max-width: 680px)').matches) $('detail').scrollIntoView({ block: 'start' });
      $('case-heading').focus({ preventScroll: true });
    }
  } catch (error) {
    if (task.signal.aborted) return;
    $('detail').innerHTML = error.status === 403 ? accessBox() : blank('loadError');
  } finally {
    if (detailTask === task) $('detail').setAttribute('aria-busy', 'false');
  }
}
function heading(row) {
  const prefix = lang === 'ko' ? '팀 ' : 'Team · ';
  const outcome = row.team?.outcome ?? 'pending';
  return '<div class="case-heading"><h2 tabindex="-1" id="case-heading">' + esc(assetName(row.s.asset)) + '</h2>' +
    '<span class="id" title="' + esc(row.s.asset + '\n' + row.id) + '">' + esc(keyAsset(row.s.asset)) + '</span>' +
    badge(outcome, prefix) + '</div>';
}
function runLabel(run) {
  if (!run) return '';
  return [optionLabel('test', run.test_type), optionLabel('condition', run.condition), text('seed') + ' ' + run.seed].join('  /  ');
}
function attachEvidence(host, evidence) {
  if (!evidence) {
    host.innerHTML = '<p class="stage-blank">' + label('chooseEvidence') + '</p>';
    return;
  }
  disposers.push(mountEvidence(host, evidence, {
    text, time, metric: metricLabel, title: evidenceTitle(evidence), asset: detail.id, database, request,
  }));
}
function drawDetail() {
  const host = $('detail');
  if (!detail) {
    host.innerHTML = restrictions ? accessBox() : blank(selectedId && searchResult ? 'loading' : 'chooseCase');
    return;
  }
  const run = activeEvidence?.run ?? detail.s.runs.find((candidate) => candidate.run_id === metricRun);
  const pair = defaultPair();
  host.innerHTML = heading(detail) +
    '<div class="case-meta"><p>' + esc(runLabel(run)) + '</p>' +
    (pair.length === 2 ? '<button type="button" class="link" id="suggest-compare">' + label('sameRunCompare') + ' ' + icon('external') + '</button>' : '') +
    '</div>' + (attention ? '<p class="media-warning">' + label(attention) + '</p>' : '') +
    '<div class="stage" id="case-stage"></div>' +
    (activeEvidence ? '<div class="video-info"><b>' + esc(frameType(activeEvidence)) + '</b><span>' +
      esc(activeEvidence.owner === 'team' ? text('selectedByTeam') : activeEvidence.opinion.reviewer_name) + '</span></div>' : '') +
    '<div class="tabbar" role="tablist" aria-label="' + label('detail') + '">' +
    [[ 'opinions','opinions' ], [ 'metrics','metrics' ], [ 'team','teamDecision' ]].map(([key, title]) =>
      '<button type="button" id="tab-' + key + '" role="tab" aria-controls="detail-panel" data-panel="' + key +
      '" aria-selected="' + (key === panel) + '" tabindex="' + (key === panel ? 0 : -1) + '">' + label(title) + '</button>').join('') +
    '</div><section role="tabpanel" id="detail-panel"></section>';
  $('suggest-compare')?.addEventListener('click', () => openCompare(pair));
  const tabs = [...host.querySelectorAll('[role="tab"]')];
  for (const tab of tabs) {
    tab.onclick = () => changePanel(tab.dataset.panel);
    tab.addEventListener('keydown', (event) => {
      const move = { ArrowLeft: -1, ArrowRight: 1 };
      if (!(event.key in move) && !['Home', 'End'].includes(event.key)) return;
      event.preventDefault();
      const target = event.key === 'Home' ? tabs[0] : event.key === 'End' ? tabs.at(-1) :
        tabs[(tabs.length + tabs.indexOf(tab) + move[event.key]) % tabs.length];
      target.click();
      target.focus();
    });
  }
  drawPanel();
  attachEvidence($('case-stage'), activeEvidence);
}
function changePanel(key) {
  panel = key;
  $('detail').querySelectorAll('[role="tab"]').forEach((tab) => {
    const current = tab.dataset.panel === panel;
    tab.setAttribute('aria-selected', current);
    tab.tabIndex = current ? 0 : -1;
  });
  drawPanel();
}

function evidenceButtons(host, entries) {
  for (const evidence of entries) {
    const key = evidenceId(evidence);
    const wrap = document.createElement('span');
    wrap.className = 'evidence-link';
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'link';
    button.textContent = evidenceTitle(evidence);
    button.disabled = !evidence.kind;
    button.title = evidence.kind ? evidence.file.filename : text('unavailable');
    button.setAttribute('aria-current', String(evidenceId(activeEvidence) === key));
    button.onclick = () => recheckEvidence((current) => {
      const refreshed = current(key);
      if (!refreshed?.kind) return;
      activeEvidence = refreshed;
      metricRun = refreshed.run.run_id;
      removeMedia();
      drawDetail();
      $('case-stage').tabIndex = -1;
      $('case-stage').focus({ preventScroll: true });
      $('case-stage').scrollIntoView({ block: 'nearest' });
    });
    const pin = document.createElement('button');
    pin.type = 'button';
    pin.className = 'pin';
    const index = pins.findIndex((item) => evidenceId(item) === key);
    pin.textContent = index < 0 ? '+' : index === 0 ? 'A' : 'B';
    pin.setAttribute('aria-label', text(index < 0 ? 'chooseCompare' : 'removeCompare') + ' · ' + button.textContent);
    pin.setAttribute('aria-pressed', String(index >= 0));
    pin.title = pin.getAttribute('aria-label');
    pin.disabled = !evidence.kind || (pins.length >= 2 && index < 0);
    pin.onclick = () => {
      if (index >= 0) pins.splice(index, 1);
      else pins.push(evidence);
      drawPanel();
      const replacement = [...host.closest('.detail, .comparison')?.querySelectorAll('.pin') ?? []].find(
        (candidate) => candidate.dataset.evidence === key
      );
      replacement?.focus({ preventScroll: true });
    };
    pin.dataset.evidence = key;
    wrap.append(button, pin);
    host.append(wrap);
  }
}
function memoMarkup(memo) {
  if (!memo) return '<span class="muted">' + label('memoNone') + '</span>';
  if (memo.length <= 75 && !memo.includes('\n')) return '<p class="full-text">' + snippet(memo) + '</p>';
  return '<div class="memo-content"><div class="excerpt" aria-hidden="true">' + snippet(memo) +
    '</div><details class="original"><summary><span class="open-label">' + label('original') +
    '</span><span class="close-label">' + label('closeOriginal') +
    '</span></summary><p class="full-text">' + esc(memo) + '</p></details></div>';
}
function reasonMarkup(reasons) {
  return reasons?.length ? '<div class="reason-list" aria-label="' + label('reasons') + '">' +
    reasons.map((reason) => {
      const [test, condition] = reason.split(':');
      return '<span>' + esc(condition ? optionLabel('test', test) + ' · ' + optionLabel('condition', condition) : reason) + '</span>';
    }).join('') + '</div>' : '';
}
function pinControls() {
  return pins.length === 2 ?
    '<button class="primary" type="button" id="compare-pins">' + label('compareReady') + ' A / B</button>' :
    pins.length === 1 ? '<span class="muted">' + label('compareOne') + '</span>' : '';
}
function drawOpinions(host) {
  const opinions = detail.s.opinions ?? [];
  const matched = new Set(matching?.reviewers || []);
  const rows = [...opinions].sort((a, b) => Number(matched.has(b.reviewer_id)) - Number(matched.has(a.reviewer_id)));
  const aggregate = detail.s.outcomes || {};
  host.innerHTML = '<div class="panel-head"><span>' +
    esc(text(query || Object.values(filterValues).some(Boolean) ? 'matchingOpinions' : 'totalOpinions',
      { count: matched.size, total: opinions.length })) + '</span>' +
    ['pass','fail','inconclusive'].map((value) => badge(value, (aggregate[value] ?? 0) + ' · ')).join('') +
    '<div class="push">' + pinControls() + '</div></div><div id="opinion-list"></div>';
  if (!rows.length) {
    $('opinion-list').innerHTML = blank('noOpinions');
    return;
  }
  const list = $('opinion-list');
  for (const opinion of rows) {
    const flag = matched.has(opinion.reviewer_id);
    const row = document.createElement('section');
    row.className = flag ? 'opinion opinion-match' : 'opinion';
    row.innerHTML = '<div class="opinion-who"><b>' + esc(opinion.reviewer_name || opinion.reviewer_id) + '</b>' +
      badge(opinion.outcome) + '</div><div class="why">' + memoMarkup(opinion.memo) + reasonMarkup(opinion.reasons) +
      '</div><div class="evidence-items"></div>';
    const refs = evidenceFor(detail, opinion.evidence_points).map((evidence) => ({ ...evidence, opinion, owner: opinion.reviewer_id }));
    evidenceButtons(row.querySelector('.evidence-items'), refs.sort((a, b) =>
      (a.run?.condition || '').localeCompare(b.run?.condition || '') || (a.point.seconds ?? 0) - (b.point.seconds ?? 0)
    ));
    list.append(row);
  }
}
function drawTeam(host) {
  const team = detail.team;
  if (!team) {
    host.innerHTML = blank('noTeam');
    return;
  }
  host.innerHTML = '<div class="panel-head">' + badge(team.outcome, lang === 'ko' ? '팀 ' : '') +
    '<b>' + esc(team.reviewer || text('teamDecision')) + '</b><div class="push">' + pinControls() +
    '</div></div><div class="team-notes">' + memoMarkup(team.details?.memo) +
    (team.details?.followup ? '<h3>' + label('followup') + '</h3><p class="full-text">' + esc(team.details.followup) + '</p>' : '') +
    '</div><div class="evidence-items team-evidence"></div>';
  evidenceButtons(host.querySelector('.evidence-items'), teamEvidence(detail));
}
function shownValue(run, key) {
  const value = run.metrics?.[key];
  if (value === null || value === undefined || value === '') return text('metricNone');
  if (key === 'success' && run.status === 'completed') return text(Number(value) === 1 ? 'pickSuccess' : 'pickFail');
  if (typeof value !== 'number') return String(value);
  const baseUnit = run.units?.[key];
  const [amount, unit] = ({
    m: [value * 1000, 'mm'], 'm/s': [value * 1000, 'mm/s'],
    rad: [value * 180 / Math.PI, '°'], bool: [value, ''], 1: [value, ''],
  })[baseUnit] ?? [value, baseUnit];
  return Number(amount.toPrecision(7)) + (unit ? ' ' + unit : '');
}
function metricRows(run, all = false) {
  if (!run?.metrics || !Object.keys(run.metrics).length) return blank('noMeasurements');
  const featured = performanceMetrics[run.test_type] || [];
  const base = Object.keys(run.metrics);
  const keys = all ? base : featured.filter((key) => base.includes(key));
  const row = (key) => '<tr><th scope="row">' + esc(key === 'success' ? text('result') : metricLabel(key)) +
    '</th><td>' + esc(shownValue(run, key)) + '</td></tr>';
  return '<table class="metrics"><tbody>' + (keys.length ? keys : base.slice(0, 8)).map(row).join('') + '</tbody></table>';
}
function drawMetrics(host) {
  const all = detail.s.runs || [];
  const run = all.find((item) => item.run_id === metricRun) ?? all[0];
  if (!run) {
    host.innerHTML = blank('noMeasurements');
    return;
  }
  const runStatus = { completed: 'completed', not_applicable: 'skipped', skipped: 'skipped', error: 'error' };
  host.innerHTML = '<div class="metric-run"><select class="static-select" id="metric-run" aria-label="' + label('matchRun') + '">' +
    all.map((item) => '<option value="' + esc(item.run_id) + '"' + (item === run ? ' selected' : '') + '>' +
      esc(runLabel(item)) + '</option>').join('') + '</select><b>' + label(runStatus[run.status] || 'missing') +
    '</b><span class="muted">' + esc(run.run_id) + '</span></div>' +
    (run.status === 'completed' ? metricRows(run) :
      '<p class="empty">' + label('noMeasurements') + '</p>') +
    (run.status === 'completed' && Object.keys(run.metrics || {}).length ?
      '<details class="original all-metrics"><summary>' + label('metrics') + '</summary>' + metricRows(run, true) + '</details>' : '');
  $('metric-run').onchange = (event) => {
    metricRun = event.target.value;
    drawMetrics(host);
    $('metric-run').focus();
  };
}
function drawPanel() {
  const host = $('detail-panel');
  if (!host || !detail) return;
  host.setAttribute('aria-labelledby', 'tab-' + panel);
  ({ opinions: drawOpinions, metrics: drawMetrics, team: drawTeam })[panel](host);
  $('compare-pins')?.addEventListener('click', () => openCompare(pins));
}

async function recheckEvidence(callback) {
  const before = detail;
  if (!before || suspended) return;
  const controller = detailTask = new AbortController();
  try {
    const next = await loadDetail(before.id, controller.signal);
    if (detail !== before || selectedId !== before.id || controller.signal.aborted) return;
    if (publication(before) !== publication(next)) {
      removeMedia();
      detail = next;
      activeEvidence = null;
      pins = [];
      attention = 'publicationChanged';
      if (compareOpen) closeCompare();
      else drawDetail();
      return;
    }
    detail = next;
    callback(locate);
  } catch (error) {
    if (controller.signal.aborted) return;
    clearAccess();
  }
}
function openCompare(items) {
  const ids = items.map(evidenceId);
  if (ids.length !== 2 || ids[0] === ids[1]) return;
  recheckEvidence((current) => {
    const renewed = ids.map(current);
    if (renewed.some((item) => !item?.kind)) return;
    pins = renewed;
    listScroll = $('results').scrollTop;
    history.pushState({ caseCompare: true }, '', location.href);
    compareOpen = true;
    drawCompare();
    $('case-heading').focus({ preventScroll: true });
    window.scrollTo(0, 0);
  });
}
function changeFromCompare() {
  if (history.state?.caseCompare) history.back();
  else closeCompare();
}
function closeCompare(focus = true) {
  if (!compareOpen) return;
  compareOpen = false;
  $('compare-view').hidden = true;
  $('compare-view').replaceChildren();
  $('search-view').hidden = false;
  removeMedia();
  drawDetail();
  $('results').scrollTop = listScroll;
  if (focus) {
    const target = $('suggest-compare') || $('tab-opinions');
    target?.focus({ preventScroll: true });
  }
}
function drawCompare() {
  if (!compareOpen || !detail || pins.length !== 2) return;
  removeMedia();
  $('search-view').hidden = true;
  // Keep one heading ID and avoid retaining a paused video in the hidden search pane.
  $('detail').replaceChildren();
  const host = $('compare-view');
  host.hidden = false;
  const sameRun = pins[0].run.run_id === pins[1].run.run_id;
  host.innerHTML = '<div class="compare-heading"><span class="back"><button type="button" id="compare-back">← ' + label('back') +
    '</button></span><div>' + heading(detail) + '<div class="case-meta"><p>' +
    esc(sameRun ? runLabel(pins[0].run) : text('differentRuns')) + '</p></div></div></div>' +
    '<div class="compare-grid">' + pins.map((item, index) =>
      '<article class="compare-card"><h3><b>' + (index === 0 ? 'A' : 'B') + '</b>' +
      esc(frameType(item)) + '<small class="muted">' + esc(isTime(item.point.seconds) ? time(item.point.seconds) :
        item.kind === 'image' ? '' : item.kind === 'timeseries' ? text('noPlotTime') : text('allVideo')) +
      '</small></h3><div id="compare-stage-' + index + '" class="stage"></div><footer><b>' +
      esc(item.owner === 'team' ? text('selectedByTeam') : item.opinion.reviewer_name) + '</b>' +
      badge(item.opinion.outcome) +
      (!sameRun ? '<span class="muted">' + esc(runLabel(item.run)) + '</span>' : '') +
      '<div class="memo">' + memoMarkup(item.opinion.memo ?? (item.owner === 'team' ? detail.team?.details?.memo : '')) +
      '</div></footer></article>'
    ).join('') + '</div><div class="compare-footer"><div><h3>' + label(sameRun ? 'sameRun' : 'differentRuns') + '</h3>' +
    (sameRun ? metricRows(pins[0].run) : pins.map((item) => '<h4>' + esc(runLabel(item.run)) + '</h4>' + metricRows(item.run)).join('')) +
    '</div><div class="compare-links"><button class="link" type="button" id="other-opinions">' + label('otherOpinions') +
    '</button></div></div>';
  $('compare-back').onclick = changeFromCompare;
  $('other-opinions').onclick = () => {
    panel = 'opinions';
    changeFromCompare();
  };
  pins.forEach((item, index) => attachEvidence($('compare-stage-' + index), item));
}
function refresh() {
  if (suspended) return;
  // Leave no stale result names, counts or media visible while checking current access.
  $('results').replaceChildren();
  $('result-count').textContent = '';
  $('conditions').hidden = true;
  $('detail').replaceChildren();
  $('compare-view').replaceChildren();
  discoveredReviewers = [];
  drawFilters();
  removeMedia();
  search(false, true);
}
function drawInterface() {
  document.documentElement.lang = lang;
  document.documentElement.dataset.theme = dark ? 'dark' : 'light';
  $('round').hidden = database;
  document.title = 'SimAsset · ' + text('title');
  $('review-home').hidden = !database;
  if (!database) document.querySelector('.brand').href = '/case-search';
  document.querySelectorAll('[data-label]').forEach((item) => { item.textContent = text(item.dataset.label); });
  document.querySelectorAll('[data-aria]').forEach((item) => item.setAttribute('aria-label', text(item.dataset.aria)));
  document.querySelectorAll('[data-placeholder]').forEach((item) => { item.placeholder = text(item.dataset.placeholder); });
  $('language').textContent = lang === 'ko' ? 'EN' : '한국어';
  $('language').setAttribute('aria-label', lang === 'ko' ? 'English' : '한국어');
  $('theme').innerHTML = icon(dark ? 'sun' : 'moon');
  $('theme').setAttribute('aria-label', text(dark ? 'themeLight' : 'themeDark'));
  $('theme').title = $('theme').getAttribute('aria-label');
  $('submit-search').innerHTML = icon('search');
  $('sort').replaceChildren(
    new Option(text('relevance'), 'relevance'), new Option(text('nameSort'), 'name'), new Option(text('teamSort'), 'team')
  );
  $('sort').value = sort;
  drawFilters();
  drawResults();
  removeMedia();
  if (compareOpen) drawCompare();
  else drawDetail();
}
function updateQuery() {
  const next = $('search-input').value.slice(0, 400);
  if (next !== query) ignored.clear();
  query = next;
}
$('search-input').addEventListener('input', () => {
  clearTimeout(inputTimer);
  updateQuery();
  inputTimer = setTimeout(() => search(false), 320);
});
$('search-form').addEventListener('submit', (event) => {
  event.preventDefault();
  clearTimeout(inputTimer);
  updateQuery();
  search(true);
});
$('sort').addEventListener('change', (event) => {
  sort = event.target.value;
  drawResults();
});
$('language').onclick = () => {
  lang = lang === 'ko' ? 'en' : 'ko';
  setPref('simasset-language', lang);
  drawInterface();
};
$('theme').onclick = () => {
  dark = !dark;
  setPref('simasset-theme', dark ? 'dark' : 'light');
  document.documentElement.dataset.theme = dark ? 'dark' : 'light';
  $('theme').innerHTML = icon(dark ? 'sun' : 'moon');
  $('theme').setAttribute('aria-label', text(dark ? 'themeLight' : 'themeDark'));
  $('theme').title = $('theme').getAttribute('aria-label');
};
window.addEventListener('keydown', (event) => {
  if (event.key === 'Escape' && compareOpen) {
    event.preventDefault();
    changeFromCompare();
  }
  if (event.key !== '/' || event.altKey || event.metaKey || event.ctrlKey ||
      compareOpen || event.target.matches('input, textarea, select, [contenteditable]')) return;
  event.preventDefault();
  $('search-input').focus();
});
window.addEventListener('popstate', (event) => {
  if (!event.state?.caseCompare) closeCompare();
  else if (!compareOpen && pins.length === 2 && detail) {
    recheckEvidence(() => {
      compareOpen = true;
      drawCompare();
    });
  }
});
function suspend() {
  suspended = true;
  clearTimeout(inputTimer);
  resultTask?.abort();
  detailTask?.abort();
  listScroll = $('results').scrollTop;
  removeMedia();
  $('detail').replaceChildren();
  $('results').replaceChildren();
  $('result-count').textContent = '';
  $('conditions').hidden = true;
  $('clarification').hidden = true;
  $('compare-view').replaceChildren();
  discoveredReviewers = [];
  drawFilters();
}
function resume() {
  if (!suspended || document.hidden) return;
  suspended = false;
  refresh();
}
async function checkVisibility() {
  const cached = searchResult;
  if (document.hidden || suspended || !cached || $('results').matches('[aria-busy="true"]')) return;
  if (!cached.visibility_token) {
    refresh();
    return;
  }
  try {
    const response = await request(API + '/visibility');
    const current = await response.json();
    if (searchResult === cached && current.visibility_token !== cached.visibility_token) refresh();
  } catch {
    if (searchResult === cached) refresh();
  }
}
if (database) {
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) suspend();
    else resume();
  });
  window.addEventListener('pagehide', suspend);
  window.addEventListener('pageshow', resume);
  window.addEventListener('storage', (event) => {
    if (['simasset-review-browser', 'simasset-review-changed'].includes(event.key)) refresh();
  });
  window.setInterval(checkVisibility, 30_000);
}
drawInterface();
if (session) {
  session.open().then(() => search(false)).catch(clearAccess);
} else {
  search(false);
}
