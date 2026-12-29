import { extraFields, replayLabels } from '../extra-review.mjs';
import { publishedCondition } from '../execution-labels.mjs';
import { initializeLanguage, t } from '../i18n.mjs';
import {customName,exactAlias,onAliasChange,pane,divider} from '../review-layout.mjs';
import { $, esc, icon, name as koreanName } from '../meeting/ui.mjs';
import { ReviewerSession } from '../reviewer-session.mjs';
import { words, filters, metrics } from './labels.mjs';
import { comparableEvidence, evidenceFor, isTime, mountEvidence, timeKey, matchesEvidence } from './evidence.mjs';

import {api as API, source, takeInitial} from './start.mjs';
const thumbnails = new IntersectionObserver(entries => {
  for (const {target, isIntersecting} of entries) {
    if (!isIntersecting || !target.isConnected) continue;
    thumbnails.unobserve(target);
    target.src = target.dataset.src;
  }
}, { root: document.getElementById('results') });
const database = source === 'database';
const prefs = new URLSearchParams(location.search);
const demo = prefs.get('asset') || 'D00048';
initializeLanguage();
let lang = document.documentElement.lang;
let restrictions = false;
const primaryFilters = ['test', 'condition', 'scope', 'team', 'channel'];
const secondaryFilters = ['event', 'personal', 'reviewer', 'evidence'];
const gripperFilters = ['rg6_event', 'rhp12_event'];
const inferredFilters = ['not_team', 'not_event', 'simulator', 'subject', ...gripperFilters];
const countFilters = {
  min_fail: 'minFail', max_fail: 'maxFail',
  min_pass: 'minPass', max_pass: 'maxPass',
  min_inconclusive: 'minHold', max_inconclusive: 'maxHold',
};
const commonCounts = ['min_fail', 'max_fail'];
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
  if(customName(asset))return customName(asset);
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
    if (database && error.status === 404 && path.includes('/artifacts/') && !options.signal?.aborted) {
      checkVisibility();
    }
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

function eventLabel(value) {
  const join = String(value).includes('+') ? [' 및 ', ' and '] : [' 또는 ', ' or '];
  return String(value).split(/[+|]/).map((stage) => optionLabel('event', stage)).join(bilingual(join));
}
function inferred() {
  return searchResult?.query === query ? searchResult.inferred ?? {} : {};
}
function optionMarkup(key, chosen) {
  const spec = filters[key];
  const options = key === 'reviewer' ?
    discoveredReviewers.map((reviewer) => [reviewer.id, reviewer.name]) :
    Object.entries(spec.options).map(([value, pair]) => [value, bilingual(pair)]);
  if (spec.all) options.unshift(['', bilingual(spec.all)]);
  if (key === 'event' && chosen && !spec.options[chosen]) options.push([chosen, eventLabel(chosen)]);
  return options.map(([value, title]) =>
    '<option class="option-group" value="' + esc(value) + '"' + (value === chosen ? ' selected' : '') +
    '>' + esc(title) + '</option>'
  ).join('');
}
function selectFilter(key) {
  const value = effective(key) || (key === 'scope' ? 'history' : '');
  const scope = key === 'scope';
  const select = '<select id="filter-' + key + '" name="' + key + '" data-on="' +
    Boolean(value && (!scope || value !== 'history')) + '" aria-label="' + esc(bilingual(filters[key].label)) + '"' +
    (scope ? ' aria-describedby="scope-description"' : '') + '>' + optionMarkup(key, value) + '</select>';
  return scope ? '<label class="scope-control"><span class="scope-label">' + label('scope') + '</span>' + select +
    '<span id="scope-description" class="visually-hidden">' +
    esc(bilingual(filters.scope.descriptions[value])) + '</span></label>' : select;
}
function drawFilters() {
  const host = $('filters');
  const focused = host.contains(document.activeElement) ? document.activeElement.id : '';
  const open = host.querySelector('details')?.open;
  const visibleFilters = [...secondaryFilters, ...inferredFilters.filter((key) => effective(key) || ignored.has(key))];
  const visibleCounts = Object.keys(countFilters).filter((key) => commonCounts.includes(key) || effective(key) || ignored.has(key));
  host.innerHTML = primaryFilters.map(selectFilter).join('') +
    '<details' + (open ? ' open' : '') + '><summary>' + label('moreFilters') + '</summary>' +
    '<div class="advanced-panel">' + visibleFilters.map((key) =>
      '<label>' + esc(bilingual(filters[key].label)) + selectFilter(key) + '</label>').join('') +
    visibleCounts.map((key) => '<label>' + label(countFilters[key]) +
      '<input type="number" min="0" max="999999" step="1" id="filter-' + key + '" value="' + esc(effective(key) ?? '') +
      '"></label>').join('') +
    '<div id="range-filter" hidden></div>' +
    '<label class="check"><input id="semantic" type="checkbox"' + (semanticEnabled ? ' checked' : '') + '>' + label('semanticOption') +
    '</label></div></details><button type="button" class="reset" id="reset-search">' + label('reset') + '</button>';
  for (const key of [...primaryFilters, ...visibleFilters]) {
    $('filter-' + key).addEventListener('change', (event) => {
      setFilter(key, event.target.value);
      if (key === 'scope') {
        $('scope-description').textContent = bilingual(filters.scope.descriptions[event.target.value]);
      }
      event.target.dataset.on = Boolean(event.target.value);
      drawThreshold();
      search(false);
    });
  }
  for (const key of visibleCounts) {
    const input = $('filter-' + key);
    const update = () => {
      if (!input.checkValidity()) return;
      const value = input.value === '' ? '' : String(input.valueAsNumber);
      if (String(effective(key) ?? '') === value) return;
      setFilter(key, value);
      search(false);
    };
    input.addEventListener('change', update);
    input.addEventListener('keydown', (event) => {
      if (event.key !== 'Enter') return;
      event.preventDefault();
      input.reportValidity();
      update();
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
  if (focused) $(focused)?.focus({ preventScroll: true });
}
function effective(key) {
  return Object.hasOwn(filterValues, key) ? filterValues[key] : (ignored.has(key) ? '' : inferred()[key]);
}
function setFilter(key, value) {
  if (value === '') {
    delete filterValues[key];
    if (query.trim()) ignored.add(key);
  } else {
    filterValues[key] = value;
    ignored.delete(key);
  }
  if (key === 'event') {
    for (const dependent of ['threshold', 'op', 'not_event']) {
      if (inferred()[dependent] !== undefined) ignored.add(dependent);
      delete filterValues[dependent];
    }
  }
  if (key === 'scope' && value === '' && !filterValues.channel && inferred().channel === 'video') ignored.add('channel');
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
    setFilter('threshold', $('threshold-value').value);
    setFilter('op', $('threshold-op').value);
    search(false);
  };
  $('threshold-value').addEventListener('change', update);
  $('threshold-op').addEventListener('change', update);
}

function focusFilter(key) {
  const input = $(key === 'op' ? 'threshold-op' : key === 'threshold' ? 'threshold-value' : 'filter-' + key);
  if (!input) return false;
  const advanced = input.closest('details');
  if (advanced) advanced.open = true;
  input.focus({ preventScroll: true });
  return true;
}
function conditionLabel(key, value) {
  if (key in countFilters) return text(countFilters[key] + 'Count', { count: value });
  if (key === 'event') return eventLabel(value);
  if (key === 'reviewer') return discoveredReviewers.find((reviewer) => reviewer.id === value)?.name || value;
  const caption = optionLabel(key, value);
  return ['team', 'personal', 'not_team', ...gripperFilters].includes(key) ?
    bilingual(filters[key].label) + ' · ' + caption : caption;
}
function drawConditions() {
  const host = $('conditions');
  const clarification = $('clarification');
  host.replaceChildren();
  host.hidden = !searchResult;
  clarification.replaceChildren();
  clarification.hidden = true;
  if (!searchResult || searchResult.query !== query) return;
  const detected = Object.entries(inferred());
  const descriptions = lang === 'en' ? searchResult.applied_en || [] : searchResult.applied || [];
  const active = [...new Map([...detected, ...Object.entries(filterValues)])].filter(([key, value]) =>
    value && !ignored.has(key) && !['op', 'threshold'].includes(key));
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
    let caption = conditionLabel(key, value);
    if (numericEvent) {
      caption += ' ' + (effective('op') || '>') + ' ' +
        (effective('threshold') || (value === 'peak20' ? 20 : 90)) + (value === 'peak20' ? ' mm' : '°');
    }
    const edit = document.createElement('button');
    edit.type = 'button';
    edit.className = 'chip-edit';
    edit.textContent = caption;
    edit.setAttribute('aria-label', text('edit') + ' · ' + caption);
    edit.onclick = () => focusFilter(numericEvent ? 'threshold' : key);
    const del = document.createElement('button');
    del.type = 'button';
    del.className = 'chip-remove';
    del.textContent = '×';
    del.setAttribute('aria-label', text('remove') + ' · ' + caption);
    del.onclick = () => {
      setFilter(key, '');
      ignored.add(key);
      drawFilters();
      drawConditions();
      if (!focusFilter(key)) $('search-input').focus();
      search(false);
    };
    chip.append(edit, del);
    host.append(chip);
  });
  const message = lang === 'en' ? searchResult.clarification_en : searchResult.clarification;
  const recordedOutcome = !searchResult.results.length && searchResult.named_team_outcome;
  const basicFailure = /^(실패|fail(?:ure|ed)?)\s*[?.!]*$/i.test(query.trim());
  const remaining = active.length ? descriptions.filter(label => /^(ID|에셋|Asset) · /.test(label)) : descriptions;
  if (remaining.length && !message && !basicFailure) {
    const description = document.createElement('span');
    description.className = 'muted';
    description.textContent = remaining.join(' · ');
    host.append(description);
  }
  if (active.some(([key]) => ['test', 'condition', 'event'].includes(key)) && (effective('scope') || 'history') === 'history') {
    const scopeNote = document.createElement('span');
    scopeNote.className = 'scope-note muted';
    scopeNote.textContent = bilingual(filters.scope.descriptions.history);
    host.append(scopeNote);
  }
  const mode = document.createElement('span');
  mode.className = 'mode';
  const statuses = { active: 'semanticActive', disabled: 'semanticDisabled', unavailable: 'semanticUnavailable', key_rejected: 'semanticKeyRejected' };
  mode.textContent = text(statuses[searchResult.semantic_status] || 'semanticDisabled');
  host.append(mode);
  if (recordedOutcome) {
    clarification.hidden = false;
    const outcome = document.createElement('strong');
    outcome.textContent = text('recordedTeamOutcome', { outcome: status(recordedOutcome) });
    clarification.append(outcome);
  }
  if (message || basicFailure) {
    clarification.hidden = false;
    const detail = document.createElement('p');
    detail.textContent = message || text('clarification');
    clarification.append(detail);
  }
  if (basicFailure) {
    for (const [key, value, title] of [['event','pick_fail','testFailure'], ['team','fail','teamFailure']]) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'outline';
      button.textContent = text(title);
      button.onclick = () => {
        query = $('search-input').value = '';
        ignored.clear();
        setFilter(key, value);
        drawFilters();
        focusFilter(key);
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
function searchingCases() {
  return !readingRelated && Boolean(query.trim() || Object.values(filterValues).some(Boolean));
}
function opinionCount(summary) {
  return text(searchingCases() ? 'matchingOpinions' : 'totalOpinions', {
    count: summary.matched, other: summary.other, total: summary.total,
  });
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
  thumbnails.disconnect();
  results.innerHTML = entries.map((entry) => {
    const thumb = entry.thumbnail_url?.startsWith(API + '/') ?
      '<img data-src="' + esc(entry.thumbnail_url) + '" alt="" loading="lazy" decoding="async">' : '';
    const context = entry.snippet_source === '@team' ? text('matchTeam') :
      entry.snippet_source ? discoveredReviewers.find((reviewer) => reviewer.id === entry.snippet_source)?.name || text('matchIndividual') :
      entry.run_ids?.length ? text('matchRun') : '';
    const title = assetName(entry.asset);
    return '<button type="button" class="result" data-id="' + esc(entry.id) + '" aria-current="' + (entry.id === selectedId) + '">' +
      '<span class="thumb">' + thumb + '<svg viewBox="0 0 32 36" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.5"><path d="m16 2 14 8v16l-14 8L2 26V10Z M2 10l14 8 14-8 M16 18v16"/></svg></span>' +
      '<span class="identity"><strong>' + esc(title) + '</strong><span class="id" title="' + esc(entry.id) +
      '">' + esc(keyAsset(entry.asset) + ' · ' + entry.id.slice(0, 8)) + '</span>' +
      (entry.opinions ? '<span class="result-summary muted">' + esc(opinionCount(entry.opinions)) + '</span>' : '') +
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
    const thumb = button.querySelector('img[data-src]');
    if (thumb) thumbnails.observe(thumb);
    thumb?.addEventListener('error', (event) => event.target.remove(), { once: true });
  });
  results.scrollTop = pos || listScroll;
}

async function search(allowSemantic, restore = false) {
  if (suspended) return;
  const submittedQuery = query;
  const alias = exactAlias(query);
  const filtersPayload = { ...Object.fromEntries([...ignored].map((key) => [key, ''])), ...filterValues };
  const first = !searchResult;
  resultTask?.abort();
  detailTask?.abort();
  const task = resultTask = new AbortController();
  $('results').setAttribute('aria-busy', 'true');
  $('search-view').classList.add('searching');
  try {
    const initial = first && !submittedQuery && !Object.keys(filtersPayload).length ? await takeInitial() : null;
    if (task.signal.aborted) return;
    if (initial && !initial.ok) throw Error(String(initial.status));
    const response = initial || await request(API, {
      method: 'POST', signal: task.signal, headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ compact: true, query: alias ?? submittedQuery, filters: filtersPayload, semantic: !alias && allowSemantic && semanticEnabled }),
    });
    const found = await response.json();
    if (task.signal.aborted || submittedQuery !== query) return;
    if (database && searchResult && found.visibility_token !== searchResult.visibility_token) {
      // The current response has already passed the server's final scope check.
      discardPublication(task);
      restore = false;
    }
    restrictions = false;
    readingRelated = false;
    searchResult = { ...found, query: submittedQuery };
    resultError = null;
    const reviewers = found.reviewers || [];
    discoveredReviewers = reviewers;
    drawFilters();
    const current = found.results.find((entry) => entry.id === selectedId);
    const suggested = first && !query && !Object.values(filterValues).some(Boolean) && found.results.find((entry) =>
      entry.id === demo || keyAsset(entry.asset).toLowerCase() === demo.toLowerCase()
    );
    const next = current || (prefs.has('asset') && suggested);
    if (!restore && !current) listScroll = 0;
    await choose(next?.id, { restore: Boolean(restore && selectedId === next?.id) });
    if (suggested && next && !restore) {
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
const frameType = (evidence) => evidence?.kind === 'visual' && evidence.run?.replay_kind
  ? t(replayLabels[evidence.run.replay_kind]) : evidence?.kind ? text(evidence.kind) : text('evidence');
function evidenceTitle(evidence) {
  const { run, kind, point } = evidence;
  const timed = isTime(point.seconds);
  const suffix = timed ? time(point.seconds) : kind === 'timeseries' || kind === 'image' ? '' : text('openVideo');
  return [optionLabel('test', run?.test_type || point.test_type || ''),
    run ? publishedCondition(run, detail.s) : optionLabel('condition', point.condition || ''),
    text('seed') + ' ' + (run?.seed ?? point.seed ?? '—'), kind ? frameType(evidence) : text('missingCitation'),
    kind || timed ? suffix : ''].filter(Boolean).join(' · ');
}
function defaultEvidence(row) {
  const personal = opinionEvidence(row);
  const team = teamEvidence(row);
  const channel = effective('channel');
  const timeRequired = effective('evidence') === 'timed';
  if (effective('evidence') === 'none') return;
  const scope = effective('scope');
  const subject = effective('subject');
  const personalOnly = Boolean(effective('personal') || effective('reviewer') || subject === 'personal' || scope === 'reason');
  const teamOnly = subject === 'team' || (!personalOnly && effective('team') && (scope === 'cited' || channel || effective('evidence')));
  const citedOnly = (scope === 'cited' || matching?.citation_only) && !readingRelated;
  const inScope = (item) => matchesEvidence(item, matching, channel, timeRequired, citedOnly);
  const available = [...personal, ...team].filter(inScope);
  const pick = (items) => items.find((item) => item.kind === 'visual') ?? items[0];
  if (teamOnly) return pick(team.filter(inScope));
  if (matching?.team_match && !personalOnly && team.some(inScope)) {
    return pick(team.filter(inScope));
  }
  if (matching?.run_ids?.length || matching?.reviewers?.length || channel || timeRequired || citedOnly) {
    return pick(available.filter((item) => (!personalOnly || item.owner !== 'team') &&
      (!matching?.reviewers?.length || matching.reviewers.includes(item.owner))));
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
  if (!activeEvidence?.kind) return [];
  const same = [...opinionEvidence(detail), ...teamEvidence(detail)].filter(item =>
    item.point.run_id === activeEvidence.point.run_id && item.owner !== activeEvidence.owner &&
    comparableEvidence(activeEvidence, item) && matchesEvidence(item, matching, effective('channel'),
      effective('evidence') === 'timed', (effective('scope') === 'cited' || matching?.citation_only) && !readingRelated));
  const second = same.find(item => item.kind === 'visual') ?? same[0];
  return second ? [activeEvidence, second] : [];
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
  if (!id) { $('detail').setAttribute('aria-busy', 'false'); return; }
  const task = detailTask = new AbortController();
  $('detail').setAttribute('aria-busy', 'true');
  try {
    const next = await loadDetail(id, task.signal);
    if (task.signal.aborted) return;
    if (next?.id !== id) throw Error();
    detail = next;
    matching = (readingRelated ? searchResult?.related : searchResult?.results)?.find((entry) => entry.id === id);
    if (restore && before && publication(before) !== publication(next)) {
      attention = 'publicationChanged';
    } else {
      if (previousEvidence) activeEvidence = locate(previousEvidence);
      pins = previousPins.map(locate).filter(Boolean);
    }
    activeEvidence ||= defaultEvidence(detail);
    metricRun ||= activeEvidence?.run.run_id || matching?.run_ids?.[0] || detail.s.runs[0]?.run_id;
    if (!restore && matching?.team_match && (!matching.reviewers?.length || activeEvidence?.owner === 'team')) panel = 'team';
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
    if (database && error.status === 404) {
      clearAccess();
      return;
    }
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
function matchContext() {
  if (!matching) return '';
  const scope = effective('scope') || 'history';
  const descriptions = [];
  if (searchingCases()) {
    if (matching.team_match) descriptions.push(text('matchTeam'));
    if (matching.opinions?.matched) descriptions.push(text('individualMatches', { count: matching.opinions.matched }));
    if (matching.run_ids?.length) {
      descriptions.push(optionLabel('scope', scope) + ' · ' + text('runCount', { count: matching.run_ids.length }));
    }
  }
  const teamTests = (matching.team_cited_tests ?? teamEvidence(detail).map((evidence) => evidence.run?.test_type))
    .filter(Boolean).map((code) => optionLabel('test', code));
  return descriptions.length || teamTests.length ? '<dl class="case-context">' +
    (descriptions.length ? '<div><dt>' + label('whyMatched') + '</dt><dd>' + esc(descriptions.join(' / ')) + '</dd></div>' : '') +
    (teamTests.length ? '<div><dt>' + label('teamCitationTests') + '</dt><dd>' + esc([...new Set(teamTests)].join(' · ')) + '</dd></div>' : '') +
    '</dl>' : '';
}
function runLabel(run) {
  if (!run) return '';
  return [optionLabel('test', run.test_type), publishedCondition(run, detail.s), text('seed') + ' ' + (run.seed ?? '—')].join('  /  ');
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
  host.innerHTML = heading(detail) + matchContext() +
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
    const mismatch = pins.length === 1 && index < 0 && !comparableEvidence(pins[0], evidence);
    pin.disabled = !evidence.kind || mismatch || (pins.length >= 2 && index < 0);
    if (mismatch) pin.title = text('pairMismatch');
    pin.onclick = () => {
      if (index >= 0) pins.splice(index, 1);
      else pins.push(evidence);
      const scroll = $('detail-panel').scrollTop;
      drawPanel();
      $('detail-panel').scrollTop = scroll;
      const replacement = [...$('detail-panel').querySelectorAll('.pin')].find(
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
      const run = detail.s.runs.find(r => r.test_type === test && r.condition === condition);
      const caption = run ? publishedCondition(run, detail.s) : optionLabel('condition', condition);
      return '<span>' + esc(optionLabel('test', test) + (condition ? ' · ' + caption : '')) + '</span>';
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
  const reasons = new Set(matching?.reason_reviewers || []);
  const cited = new Set(matching?.cited_reviewers || []);
  const showCitationMatches = effective('scope') === 'cited' || effective('channel') ||
    ['any', 'timed'].includes(effective('evidence'));
  const rows = [...opinions].sort((a, b) => Number(matched.has(b.reviewer_id)) - Number(matched.has(a.reviewer_id)));
  const summary = matching?.opinions ?? {
    total: opinions.length, matched: matched.size, other: opinions.length - matched.size,
    outcomes: detail.s.outcomes || {},
  };
  host.innerHTML = '<div class="panel-head"><span>' + esc(opinionCount(summary)) + '</span>' +
    ['pass','fail','inconclusive'].map((value) => badge(value, (summary.outcomes?.[value] ?? 0) + ' · ')).join('') +
    '<div class="push">' + pinControls() + '</div></div>' +
    (summary.missing ? '<p class="citation-warning">' + esc(text('unavailableFiles', { count: summary.missing })) + '</p>' : '') +
    '<div id="opinion-list"></div>';
  if (!rows.length) {
    $('opinion-list').innerHTML = blank('noOpinions');
    return;
  }
  const list = $('opinion-list');
  for (const opinion of rows) {
    const flag = searchingCases() && matched.has(opinion.reviewer_id);
    const matchLabels = flag ? [
      effective('scope') === 'reason' && reasons.has(opinion.reviewer_id) ? 'reasonMatch' : '',
      showCitationMatches && cited.has(opinion.reviewer_id) ? 'citationMatch' : '',
    ].filter(Boolean) : [];
    if (flag && !matchLabels.length) matchLabels.push('matched');
    const teamOutcome = detail.team?.outcome;
    if (['pass', 'fail'].includes(teamOutcome) && ['pass', 'fail'].includes(opinion.outcome) && teamOutcome !== opinion.outcome) {
      matchLabels.push('disagreesWithTeam');
    }
    const row = document.createElement('section');
    row.className = flag ? 'opinion opinion-match' : 'opinion';
    row.innerHTML = '<div class="opinion-who"><b>' + esc(opinion.reviewer_name || opinion.reviewer_id) + '</b>' +
      badge(opinion.outcome) +
      (matchLabels.length ? '<div class="opinion-flags">' + matchLabels.map((key) => '<span' +
        (key === 'disagreesWithTeam' ? ' class="opinion-differs"' : '') + '>' + label(key) + '</span>').join('') + '</div>' : '') +
      '</div><div class="why">' + memoMarkup(opinion.memo) + reasonMarkup(opinion.reasons) +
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
  const details = team.details || {};
  const refs = teamEvidence(detail);
  const followup = details.followup;
  host.innerHTML = '<div class="panel-head">' + badge(team.outcome, lang === 'ko' ? '팀 ' : '') +
    (team.reviewer ? '<span class="muted">' + esc(text('teamRecorder', { name: team.reviewer })) + '</span>' : '') +
    '<div class="push">' + pinControls() +
    '</div></div><div class="team-notes"><h3>' + label('teamReason') + '</h3>' + memoMarkup(details.memo) + reasonMarkup(details.reasons) +
    (followup ? '<h3>' + label('followup') + '</h3>' +
      (typeof followup === 'object' ? '<p class="muted">' + esc(text('followupMeta', {
        name: followup.reviewer, date: followup.date,
      })) + '</p><p class="full-text">' + esc(followup.check || '') + '</p>' :
        '<p class="full-text">' + esc(followup) + '</p>') : '') +
    '<h3>' + label('selectedByTeam') + '</h3>' +
    (refs.length ? '<div class="evidence-items team-evidence"></div>' : '<p class="muted">' + label('noTeamEvidence') + '</p>') + '</div>';
  if (refs.length) evidenceButtons(host.querySelector('.team-evidence'), refs);
}
function shownValue(run, key) {
  const value = run.metrics?.[key];
  if (value == null || (typeof value === 'string' && !value.trim()) ||
      (typeof value === 'number' && !Number.isFinite(value))) return text('metricNone');
  if (key === 'success' && run.status === 'completed') {
    if (![0, 1, '0', '1', true, false].includes(value)) return text('metricNone');
    return text(Number(value) === 1 ? 'pickSuccess' : 'pickFail');
  }
  if (typeof value !== 'number') return String(value);
  const baseUnit = run.units?.[key];
  const percent = run.extra_kind && key.endsWith('_pct');
  const [amount, unit] = ({
    m: [value * 1000, 'mm'], 'm/s': [value * 1000, 'mm/s'],
    rad: [value * 180 / Math.PI, '°'], bool: [value, ''], 1: percent ? [value * 100, '%'] : [value, ''],
  })[baseUnit] ?? [value, baseUnit];
  return Number(amount.toPrecision(7)) + (unit ? ' ' + unit : '');
}
function metricRows(run, all = false) {
  if (!run?.metrics || !Object.keys(run.metrics).length) return blank('noMeasurements');
  const extra = run.extra_kind ? Object.fromEntries(extraFields(run).map(([key, title]) => [key, t(title)])) : null;
  const featured = extra ? Object.keys(extra) : performanceMetrics[run.test_type] || [];
  const base = Object.keys(run.metrics);
  const keys = all ? base : featured.filter((key) => base.includes(key));
  const row = (key) => '<tr><th scope="row">' + esc(key === 'success' ? text('result') : extra?.[key] ?? metricLabel(key)) +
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
  const physicalStatus = { diverged:'발산', unsettled:'미정지' }[run.source_status];
  const runStatus = { completed: 'completed', not_applicable: 'skipped', skipped: 'skipped', error: 'error' };
  host.innerHTML = '<div class="metric-run"><select class="static-select" id="metric-run" aria-label="' + label('matchRun') + '">' +
    all.map((item) => '<option value="' + esc(item.run_id) + '"' + (item === run ? ' selected' : '') + '>' +
      esc(runLabel(item)) + '</option>').join('') + '</select><b>' + (physicalStatus ? esc(t(physicalStatus)) : label(runStatus[run.status] || 'missing')) +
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
    if (next?.id !== before.id) throw Error();
    if (publication(before) !== publication(next)) {
      removeMedia();
      detail = next;
      matching = activeEvidence = null;
      pins = [];
      metricRun = null;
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
    if (!comparableEvidence(...renewed)) return;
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
  if (!compareOpen || !detail || pins.length !== 2 || !comparableEvidence(...pins)) return;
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
function discardPublication(keepTask = null) {
  // Invalidate in-memory records as well as rendered content. A late
  // response, a language toggle or Back must not resurrect old opinions.
  if (resultTask !== keepTask) resultTask?.abort();
  detailTask?.abort();
  searchResult = detail = matching = activeEvidence = null;
  pins = [];
  metricRun = attention = null;
  panel = 'opinions';
  readingRelated = compareOpen = false;
  $('search-view').hidden = false;
  $('compare-view').hidden = true;
  removeMedia();
  $('results').replaceChildren();
  $('result-count').textContent = '';
  $('conditions').hidden = true;
  $('clarification').hidden = true;
  $('detail').replaceChildren();
  $('compare-view').replaceChildren();
  discoveredReviewers = [];
  drawFilters();
}
function refresh() {
  if (suspended) return;
  discardPublication();
  search(false, true);
}
function drawInterface() {
  document.title = 'SimAsset · ' + text('title');
  document.querySelectorAll('[data-label]').forEach((item) => { item.textContent = text(item.dataset.label); });
  document.querySelectorAll('[data-aria]').forEach((item) => item.setAttribute('aria-label', text(item.dataset.aria)));
  document.querySelectorAll('[data-placeholder]').forEach((item) => { item.placeholder = text(item.dataset.placeholder); });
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
$('refresh').addEventListener('click', refresh);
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
  // A comparison and its parent share a document. Reauthorize before
  // painting either view from browser history on a shared server.
  if (database) {
    refresh();
    return;
  }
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
  listScroll = $('results').scrollTop;
  discardPublication();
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
  window.addEventListener('focus', checkVisibility);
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

const caseRoot=document.querySelector('.workspace');
const toggleRail=document.createElement('button');
toggleRail.className='rail-toggle';toggleRail.type='button';
$('search-form').prepend(toggleRail);
const railHandle=divider(caseRoot,'검색 목록 너비 조절');
function localizeRail(){
  railHandle.title=lang==='ko'?'두 번 누르면 기본 너비':'Double-click to reset width';
  railHandle.setAttribute('aria-label',lang==='ko'?'검색 목록 너비 조절':'Resize search results');
  toggleRail.textContent=caseRoot.classList.contains('pane-closed')?
    (lang==='ko'?'검색 목록 펼치기':'Show results'):(lang==='ko'?'검색 목록 접기':'Hide results');
}
pane({root:caseRoot,side:caseRoot.querySelector('.rail'),handle:railHandle,toggle:toggleRail,
  key:'case-list',min:260,maximum:w=>w*.55,opened:()=>lang==='ko'?'검색 목록 접기':'Hide results',
  closed:()=>lang==='ko'?'검색 목록 펼치기':'Show results'});
localizeRail();
onAliasChange(() => {
  drawResults();
  if (detail && $('case-heading')) $('case-heading').textContent = assetName(detail.s.asset);
});
window.addEventListener('simasset-language-change', () => {
  lang = document.documentElement.lang;
  drawInterface();
  localizeRail();
});
