import {sameTestSeed} from '../view-model.mjs';
import {videoView} from '../video-view.mjs';
import { esc, icon } from '../meeting/ui.mjs';
import { tracePath } from '../meeting/metrics.mjs';

export const isTime = (value) => Number.isFinite(value) && value >= 0;
export const timeKey = (point) => [point.run_id, point.artifact_id, point.seconds].join('/');
export const mediaUrl = (id, artifact) =>
  '/api/case-search/' + encodeURIComponent(id) + '/artifacts/' + encodeURIComponent(artifact);

export function artifactKind(file) {
  if (file.artifact_type === 'video') {
    if (file.filename === 'clip_collision.mp4') return 'collision';
    if (file.filename === 'clip_visual.mp4') return 'visual';
    return 'clip';
  }
  if (file.artifact_type === 'screenshot' || /\.(png|jpe?g|webp)$/i.test(file.filename)) return 'image';
  if (file.filename === 'soft_steps.csv' && file.channel === 'soft') return 'timeseries';
  if (/^timeseries[^/]*\.csv$/i.test(file.filename)) return 'timeseries';
  return null;
}

export function evidenceFor(detail, points) {
  return (points ?? []).map((point) => {
    const run = detail.s.runs.find((item) => item.run_id === point.run_id);
    const file = run?.artifacts.find((item) => item.artifact_id === point.artifact_id);
    const matches = file && (point.seconds == null || isTime(point.seconds)) &&
      (!run.asset_version || run.asset_version === detail.s.asset_hash) && ['filename', 'channel', 'artifact_type'].every(
      (key) => point[key] === undefined || point[key] === file[key]
    ) && ['condition', 'seed', 'test_type', 'common_hash'].every(
      (key) => point[key] === undefined || point[key] === run[key]
    );
    return { point, run, file: matches ? file : null, kind: matches ? artifactKind(file) : null };
  });
}

// Evidence stays within one authorized publication. Missing seeds do not define a pair.
export function comparableEvidence(a, b) {
  if (!a?.kind || !b?.kind || !sameTestSeed(a.run, b.run)) return false;
  if (a.run.run_id === b.run.run_id) return true;
  const ready = run => (run.status ?? run.execution_status) === 'completed' &&
    run.source_status !== 'diverged' && run.condition;
  if (!ready(a.run) || !ready(b.run) || a.run.condition === b.run.condition) return false;
  if (a.run.test_type !== 'joint') return true;
  const [x, y] = [a.run.joint_target, b.run.joint_target];
  return Boolean(x?.joint && y && ['low','high'].includes(x.side) && ['mm','deg'].includes(x.unit) &&
    Number.isFinite(x.start) && Number.isFinite(x.goal) &&
    ['joint','side','unit','start','goal'].every(key => x[key] === y[key]) &&
    [a,b].every(item => item.run.condition.replace(/_contact$/, '') === x.joint + '_' + x.side));
}

export function videoTime(seconds, duration) {
  if (seconds === null || seconds === undefined) return 'untimed';
  if (isTime(seconds) && !Number.isFinite(duration)) return 'pending';
  if (isTime(seconds) && seconds < duration) return 'valid';
  if (isTime(seconds) && seconds - duration <= 0.001) return 'edge';
  return 'outside';
}

export function matchesEvidence(item, matching, channel, timed, citedOnly = false) {
  if (!item.kind) return false;
  const channelFits = channel === 'video' ? ['clip', 'visual', 'collision'].includes(item.kind) : channel === item.kind;
  if (channel && !channelFits) return false;
  if (matching?.run_ids?.length && !matching.run_ids.includes(item.run.run_id)) return false;
  if (citedOnly && !matching?.cited_artifact_ids?.includes(item.point.artifact_id)) return false;
  if (!timed) return true;
  if (!isTime(item.point.seconds) || item.kind === 'image') return false;
  return item.kind === 'timeseries' || ['valid', 'pending'].includes(videoTime(item.point.seconds, item.file.duration));
}

export function sampleAt(rows, time) {
  if (!isTime(time)) return null;
  const samples = rows.filter((row) => Math.abs(row[0] - time) < 1e-8);
  return samples.length === 1 ? samples[0] : null;
}

export function parseTimeseries(csv) {
  const [head, ...lines] = csv.trim().split(/\r?\n/);
  const columns = head.replace(/^\uFEFF/, '').split(',').map((h) => h.trim());
  if (columns.join(',') === 'time_s,node_speed_rms_mm_s,lowest_node_z_mm,below_limit_s') columns[0] = 't';
  if (columns.length < 2 || columns[0] !== 't' || new Set(columns).size !== columns.length) throw Error('columns');
  const rows = lines.filter((line) => line.trim()).map((line) =>
    line.split(',').map((field) => field.trim() && Number.isFinite(Number(field)) ? Number(field) : null)
  );
  if (!rows.length || rows.some((row, i) =>
    row.length !== columns.length || !isTime(row[0]) || (i > 0 && row[0] < rows[i - 1][0])
  )) throw Error('series');
  return { columns, rows };
}

export function mountEvidence(host, evidence, context) {
  const { text, time, request, title } = context;
  const task = new AbortController();
  const signal = task.signal;
  const video = ['clip', 'visual', 'collision'].includes(evidence.kind);
  let objectUrl;
  const failure = () => {
    if (!signal.aborted) host.innerHTML = '<p class="stage-blank status-error">' + esc(text('unavailable')) + '</p>';
  };
  const dispose = () => {
    task.abort();
    const player = host.querySelector('video');
    if (player) {
      player.pause();
      player.removeAttribute('src');
      player.load();
    }
    if (objectUrl) URL.revokeObjectURL(objectUrl);
  };
  if (!evidence.kind) {
    failure();
    return dispose;
  }
  host.innerHTML = '<p class="stage-blank">' + esc(text('loading')) + '</p>';

  async function prepare() {
    const url = mediaUrl(context.asset, evidence.file.artifact_id);
    if (evidence.kind === 'timeseries') {
      const response = await request(url, { signal });
      const chart = parseTimeseries(await response.text());
      if (!signal.aborted) mountSeries(host, chart, evidence, context, context.database ? null : url);
      return;
    }
    let source = url;
    if (context.database) {
      const response = await request(url, { signal });
      const bytes = await response.blob();
      if (signal.aborted) return;
      objectUrl = URL.createObjectURL(bytes);
      source = objectUrl;
    }
    if (video) mountVideo(host, source, evidence, { text, time, signal, failure });
    else {
      const image = document.createElement('img');
      image.className = 'still';
      image.alt = title;
      image.addEventListener('error', failure, { once: true, signal });
      host.replaceChildren(image, fileActions(source, text));
      image.src = source;
    }
  }
  prepare().catch(failure);
  return dispose;
}

function fileActions(url, text) {
  const box = document.createElement('div');
  box.className = 'video-info';
  if (url) {
    const link = document.createElement('a');
    link.className = 'link';
    link.href = url;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    link.textContent = text('openFile');
    box.append(link);
  }
  return box;
}

function mountVideo(host, url, { point, file }, { text, time, signal, failure }) {
  host.innerHTML = '<div class="media-warning" hidden></div><video class="video" preload="metadata" playsinline muted></video>' +
    '<div class="video-controls"><button type="button"></button><output></output><input type="range" min="0" max="0" step="0.001" value="0"></div>' +
    '<div class="video-info"><span></span><span></span></div><div class="media-actions" hidden></div>';
  const video = host.querySelector('video');
  const warning = host.querySelector('.media-warning');
  const play = host.querySelector('.video-controls button');
  const position = host.querySelector('output');
  const slider = host.querySelector('input');
  const [citation, shown] = host.querySelectorAll('.video-info span');
  const actions = host.querySelector('.media-actions');
  host.querySelector('.video-controls').append(videoView([video]));
  let duration = file.duration;
  let frame;

  const handle = (node, event, callback, once = false) => node.addEventListener(event, callback, { signal, once });
  const controls = () => {
    const key = video.paused ? 'play' : 'pause';
    play.innerHTML = icon(key);
    play.setAttribute('aria-label', text(key));
    position.textContent = time(video.currentTime);
    slider.value = video.currentTime;
    slider.style.setProperty('--progress', slider.max > 0 ? (100 * slider.value / slider.max) + '%' : '0%');
    slider.setAttribute('aria-valuetext', time(video.currentTime));
  };
  const describe = () => {
    const status = videoTime(point.seconds, duration);
    citation.textContent = status === 'untimed' ? text('allVideo') : text('recorded', { time: time(point.seconds) });
    shown.textContent = isTime(frame) ? text('displayed', { time: time(frame) }) : '';
    const invalid = ['edge', 'outside'].includes(status);
    warning.hidden = !invalid;
    actions.hidden = !invalid;
    if (!invalid) return status;
    warning.textContent = text(status === 'edge' ? 'nearEnd' : 'outOfRange') +
      ' ' + text('duration', { time: time(duration, 6) });
    const open = fileActions(url, text).firstElementChild;
    actions.replaceChildren(open);
    if (isTime(file.last_frame) && file.last_frame < duration) {
      const last = document.createElement('button');
      last.type = 'button';
      last.className = 'link';
      last.textContent = text('lastFrame') + ' · ' + time(file.last_frame);
      last.onclick = () => {
        video.pause();
        video.currentTime = file.last_frame;
      };
      actions.append(last);
    } else {
      actions.append(text('lastFrameUnavailable'));
    }
    return status;
  };

  handle(play, 'click', () => {
    if (video.paused) video.play().catch(() => {});
    else video.pause();
  });
  handle(slider, 'input', () => {
    if (video.readyState >= 1) video.currentTime = Number(slider.value);
  });
  for (const event of ['timeupdate', 'seeked', 'play', 'pause']) handle(video, event, controls);
  handle(video, 'error', failure, true);
  handle(video, 'loadedmetadata', () => {
    if (!isTime(video.duration) || video.duration === 0) return failure();
    duration = isTime(duration) ? Math.min(video.duration, duration) : video.duration;
    slider.max = duration;
    if (describe() === 'valid' && point.seconds < video.duration) video.currentTime = point.seconds;
    controls();
  }, true);
  if (typeof video.requestVideoFrameCallback === 'function') {
    const observe = (_, details) => {
      if (signal.aborted) return;
      frame = details.mediaTime;
      shown.textContent = text('displayed', { time: time(frame) });
      video.requestVideoFrameCallback(observe);
    };
    video.requestVideoFrameCallback(observe);
  }
  slider.setAttribute('aria-label', text('seek'));
  controls();
  describe();
  video.src = url;
}

function seriesUnit(column) {
  if (column === 'below_limit_s') return 's';
  if (['x', 'y', 'z', 'max_pen'].includes(column) || column.endsWith('_mm')) return 'mm';
  if (/^v[xyz]$|_mm_s$/.test(column)) return 'mm/s';
  if (/^w[xyz]$/.test(column)) return '°/s';
  return '';
}

function mountSeries(host, { columns, rows }, evidence, { text, time, metric }, url) {
  const span = document.createElement('div');
  span.className = 'chart';
  const options = columns.map((column, index) => ({ column, index })).slice(1).filter(
    ({ index }) => rows.some((row) => Number.isFinite(row[index]))
  );
  if (!options.length) throw Error('empty series');
  const first = ['z', 'grip_z_mm', 'depth_mm'].find((column) => options.some((item) => item.column === column));
  const sample = sampleAt(rows, evidence.point.seconds);
  span.innerHTML = '<div class="chart-head"><select class="static-select"></select><b></b></div><div class="chart-plot"></div>';
  const select = span.querySelector('select');
  select.setAttribute('aria-label', text('metrics'));
  for (const { column, index } of options) select.add(new Option(metric(column), index));
  if (first) select.value = columns.indexOf(first);
  const info = span.querySelector('b');
  const plot = span.querySelector('.chart-plot');
  const cited = evidence.point.seconds;
  const citation = isTime(cited) ? text('recorded', { time: time(cited) }) : text('noPlotTime');
  const rounded = (value) => Number(value.toPrecision(5));
  function draw() {
    const index = Number(select.value);
    const column = columns[index];
    const unit = seriesUnit(column);
    const timespan = rows.at(-1)[0] - rows[0][0] || 1;
    const extent = rows.reduce(([min, max], row) => Number.isFinite(row[index]) ?
      [Math.min(min, row[index]), Math.max(max, row[index])] : [min, max], [Infinity, -Infinity]);
    const [lo, hi] = extent[0] === extent[1] ? [extent[0] - 1, extent[1] + 1] : extent;
    const px = (x) => 67 + ((x - rows[0][0]) / timespan) * 700;
    const py = (y) => 20 + ((hi - y) / (hi - lo)) * 158;
    const value = sample?.[index];
    info.textContent = citation + (sample ?
      ' · ' + text('plotSample', { time: time(sample[0]) }) + ' · ' + (Number.isFinite(value) ? rounded(value) + ' ' + unit : text('metricNone')) :
      (isTime(cited) ? ' · ' + text('noPlotSample') : ''));
    const yGrid = [hi, (hi + lo) / 2, lo].map((y) =>
      '<line x1="67" x2="767" y1="' + py(y) + '" y2="' + py(y) + '"/><text x="62" y="' +
      (py(y) + 4) + '" text-anchor="end">' + rounded(y) + '</text>'
    ).join('');
    const xGrid = Array.from({ length: 5 }, (_, i) => rows[0][0] + timespan * i / 4).map((x) =>
      '<text y="201" x="' + px(x) + '" text-anchor="middle">' + rounded(x) + '</text>'
    ).join('');
    const point = sample && Number.isFinite(value) ?
      '<line x1="' + px(sample[0]) + '" x2="' + px(sample[0]) + '" y1="20" y2="178" stroke-dasharray="4 4"/>' +
      '<circle cx="' + px(sample[0]) + '" cy="' + py(value) + '" r="5"/>' : '';
    plot.innerHTML = '<svg role="img" aria-label="' + esc(metric(column) + ' ' + unit) +
      '" viewBox="0 0 807 210"><text x="9" y="13">' + esc(unit) + '</text>' + yGrid + xGrid +
      '<text x="790" y="201">s</text><path d="' + tracePath(rows, index, px, py) + '"/>' + point + '</svg>';
  }
  select.addEventListener('change', draw);
  host.replaceChildren(span);
  if (url) host.append(fileActions(url, text));
  draw();
}
