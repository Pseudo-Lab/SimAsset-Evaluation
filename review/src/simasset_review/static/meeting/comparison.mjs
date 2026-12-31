import { btn, esc, icon } from './ui.mjs';
import { heightDifference, tracePath } from './metrics.mjs';
import {
  evidenceTicks,
  label,
  markSource,
  segmentControls,
  stepLabels,
  stepTime,
  teamMarks,
  zoomControls,
} from './player.mjs';
import { measurementDetails, evidenceCues, cueButtons, metricCues, metricName } from './plot.mjs';
import { evidenceOffsets, peakDelta, sampleLabel } from './sample-summary.mjs';
import { eventButtons, eventStage, eventTicks, runEvents, stageButtons, stageMarks } from './events.mjs';

// The desk owns the URLs and the evidence source. This view only borrows them.
export function createComparison(host, { urls, run, scenes, selected, initialTime }) {
  const area = document.createElement('section');
  area.className = 'meeting-compare';
  area.setAttribute('aria-label', label('시점 비교', 'Compare two moments'));
  host.replaceChildren(area);
  const channels = [
    { id: run.v, label: label('외형', 'Visual') },
    { id: run.c, label: label('충돌 형상', 'Collision') },
  ];
  if (urls[2]) channels.push({ id: 'local-side', label: label('측면', 'Side') });
  const hasMedia = (index) => Boolean(channels[index].id && typeof urls?.[index] === 'string' && urls[index]);
  const isTime = (value) => Number.isFinite(value) && value >= 0;
  const start = isTime(initialTime) ? initialTime : 0;
  const clock = (value) => value.toFixed(3) + label('초', ' s');
  const order = ['A', 'B'];
  const marks = [...teamMarks(run), ...(scenes ?? [])]
    .filter((scene) => scene.run_id === run.id && isTime(scene.seconds))
    .flatMap((scene) =>
      (scene.files ?? [])
        .filter((file) => file.video)
        .flatMap((file) => {
          const channel = channels.findIndex((item) => item.id === file.id);
          return channel >= 0 && hasMedia(channel)
            ? [
                {
                  channel,
                  seconds: scene.seconds,
                  scene,
                  ...markSource(scene, file, channels[channel].label),
                },
              ]
            : [];
        }),
    )
    .sort((a, b) => a.seconds - b.seconds || Number(b.scene === selected) - Number(a.scene === selected));
  const individual = marks.filter((m) => m.scene.kind !== 'team');
  const distinct = individual.filter(
    (mark, index) => index === 0 || mark.seconds !== individual[index - 1].seconds,
  );
  const defaults = distinct.length >= 2 ? distinct.slice(0, 2) : [];
  let series;
  let events = run.events ?? [];
  let columns = [];
  let cues = [];
  let previous;
  let bound;
  let interval = null;
  let frame = 0;
  let destroyed = false;

  area.innerHTML =
    '<div class="meeting-segment"></div><div class="meeting-pair"></div><div class="meeting-chart">' +
    '<div class="meeting-chart-head"><h3>' +
    label('시계열 비교', 'Time series') +
    '</h3><button type="button" class="meeting-range" hidden></button></div>' +
    '<div class="meeting-height-summary" hidden></div>' +
    '<div class="meeting-plot" role="status">' +
    label('시계열 자료를 불러오는 중입니다.', 'Loading time series…') +
    '</div>' +
    '<p class="meeting-note" hidden>' +
    label(
      '같은 실행에서 영상 시각에 가장 가까운 시계열 표본입니다. 정밀 동기화는 확인되지 않았습니다.',
      'Nearest samples from the same run. Exact synchronization is unverified.',
    ) +
    '</p></div>';
  const align = document.createElement('button');
  align.className = 'meeting-align';
  align.type = 'button';
  align.textContent = label('둘 다 외형으로 보기', 'Both visual');
  align.title = label(
    'A와 B의 시각은 유지하고 두 영상의 종류만 맞춥니다.',
    'Match the video type and keep both times.',
  );
  area.querySelector('.meeting-chart-head').append(align);
  const pair = area.querySelector('.meeting-pair');
  const plot = area.querySelector('.meeting-plot');
  const chartTitle = area.querySelector('h3');
  const heightSummary = area.querySelector('.meeting-height-summary');
  const zoomChart = area.querySelector('.meeting-range');
  const note = area.querySelector('.meeting-note');
  const panes = order.map(makePane);
  const releaseZoom = zoomControls(
    run,
    panes.map((p) => p.viewport),
    panes[0].zoomButton,
  );
  panes[1].zoomButton.remove();
  const cueBar = document.createElement('div');
  cueBar.className = 'meeting-cues';
  const target = document.createElement('select');
  target.setAttribute('aria-label', label('이동할 영상', 'Target video'));
  for (const slot of order) target.add(new Option(slot, slot));
  const metricSelect = document.createElement('select');
  metricSelect.setAttribute('aria-label', label('시계열 지표', 'Series metric'));
  metricSelect.onchange = () => selectMetric(metricSelect.value);
  chartTitle.after(metricSelect, target);
  const summary = document.createElement('div');
  summary.className = 'meeting-sample-summary';
  const offsets = document.createElement('div');
  offsets.className = 'meeting-offsets';
  const eventBar = document.createElement('div');
  eventBar.className = 'meeting-offsets';
  heightSummary.before(eventBar, measurementDetails(cueBar, summary, offsets));
  const segment = segmentControls(
    area.querySelector('.meeting-segment'),
    () => panes.map((p) => p.video),
    (times) => panes.forEach((pane, i) => seek(pane, times[i], false)),
    () =>
      panes.forEach((pane) =>
        updatePane(pane, label('영상을 재생하지 못했습니다.', 'Could not play the videos.')),
      ),
  );
  const views = document.createElement('div');
  views.className = 'meeting-views';
  for (const slot of ['', ...order]) {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = slot || label('나란히', 'Both');
    button.setAttribute('aria-pressed', String(!slot));
    button.onclick = () => {
      pair.classList.toggle('focus', Boolean(slot));
      if (slot) target.value = slot;
      panes.forEach((p) => {
        p.panel.hidden = Boolean(slot && slot !== p.slot);
      });
      for (const item of views.querySelectorAll('[aria-pressed]')) {
        item.setAttribute('aria-pressed', String(item === button));
      }
    };
    views.append(button);
  }
  area.querySelector('.meeting-segment').prepend(views);
  const returnButton = document.createElement('button');
  returnButton.type = 'button';
  returnButton.textContent = label('이전 시점', 'Back');
  returnButton.disabled = true;
  returnButton.onclick = back;
  views.append(returnButton);
  area.querySelector('.meeting-segment').append(area.querySelector('.meeting-view-controls'));
  align.onclick = () => {
    segment.stop();
    const channel = panes.every((p) => p.channel === 0) ? 1 : 0;
    if (!hasMedia(channel)) return;
    for (const pane of panes) {
      pane.video?.pause();
      if (pane.channel !== channel) {
        pane.sources.value = '';
        setVideo(pane, channel, pane.time);
      }
    }
  };
  const resize = new ResizeObserver(schedule);
  resize.observe(area);
  zoomChart.onclick = () => {
    if (!bound) return;
    const next = interval ? null : frameInterval();
    interval = next;
    schedule();
  };

  panes.forEach((pane, i) => {
    const mark = defaults[i];
    const preferred = mark?.channel ?? i;
    const available = hasMedia(preferred) ? preferred : channels.findIndex((_, index) => hasMedia(index));
    if (available >= 0) setVideo(pane, available, mark?.seconds ?? start);
    else updatePane(pane, label('연결된 영상이 없습니다.', 'No video linked.'));
    if (mark) pane.sources.value = String(marks.indexOf(mark));
  });
  schedule();

  function makePane(slot) {
    const panel = document.createElement('div');
    panel.className = 'meeting-pane';
    panel.setAttribute('role', 'group');
    panel.setAttribute('aria-label', slot + label(' 영상', ' video'));
    panel.innerHTML =
      '<div class="meeting-pane-head"><strong>' +
      slot +
      '</strong>' +
      '<select class="meeting-channel" aria-label="' +
      slot +
      label(' 영상 종류', ' video type') +
      '"></select>' +
      '<output aria-label="' +
      slot +
      label(' 영상 시각', ' video time') +
      '"></output>' +
      '<select class="meeting-source" aria-label="' +
      slot +
      label(' 근거 장면', ' evidence') +
      '"></select></div>' +
      '<div class="meeting-video"><p role="status">' +
      label('영상 준비 중', 'Loading video…') +
      '</p></div>' +
      '<div class="meeting-controls">' +
      btn('back', '이전 프레임', 'meeting-back-' + slot) +
      btn('play', label('재생', 'Play'), 'meeting-play-' + slot) +
      btn('next', '다음 프레임', 'meeting-next-' + slot) +
      '<div class="meeting-timeline"><input type="range" aria-label="' +
      slot +
      label(' 영상 시간 (초)', ' video time (s)') +
      '" min="0" max="0" step="0.001" value="0" disabled>' +
      '<div class="meeting-ticks"></div></div>' +
      btn('zoom', label('영상 확대', 'Zoom'), 'meeting-zoom-' + slot) +
      btn('expand', label('영상 전체 화면', 'Full screen'), 'meeting-full-' + slot) +
      '</div><div class="meeting-readings"></div>';
    pair.append(panel);
    const pane = {
      slot,
      panel,
      channelSelect: panel.querySelector('.meeting-channel'),
      sources: panel.querySelector('.meeting-source'),
      clock: panel.querySelector('output'),
      viewport: panel.querySelector('.meeting-video'),
      status: panel.querySelector('[role=status]'),
      track: panel.querySelector('input'),
      ticks: panel.querySelector('.meeting-ticks'),
      readings: panel.querySelector('.meeting-readings'),
      play: panel.querySelector('#meeting-play-' + slot),
      back: panel.querySelector('#meeting-back-' + slot),
      next: panel.querySelector('#meeting-next-' + slot),
      zoomButton: panel.querySelector('#meeting-zoom-' + slot),
      full: panel.querySelector('#meeting-full-' + slot),
      channel: -1,
      time: start,
      duration: null,
      video: null,
    };
    const option = (label, value) => new Option(label, value);
    channels.forEach((channel, index) => {
      const entry = option(channel.label, index);
      entry.disabled = !hasMedia(index);
      pane.channelSelect.add(entry);
    });
    pane.channelSelect.disabled = channels.filter((_, index) => hasMedia(index)).length < 2;
    pane.sources.add(option(label('근거 장면', 'Evidence'), ''));
    marks.forEach((mark, index) =>
      pane.sources.add(option(clock(mark.seconds) + ' · ' + mark.source, index)),
    );
    pane.sources.hidden = !marks.length;
    pane.sources.onchange = () => {
      if (pane.sources.value === '') return;
      const mark = marks[Number(pane.sources.value)];
      if (mark) applyPoint(pane, mark.channel, mark.seconds);
    };
    pane.channelSelect.onchange = () => {
      const next = Number(pane.channelSelect.value);
      if (hasMedia(next)) {
        pane.sources.value = '';
        setVideo(pane, next, pane.time);
      }
    };
    pane.track.oninput = () => seek(pane, Number(pane.track.value), true);
    const step = (direction) =>
      seek(pane, stepTime(pane.time, pane.duration, run.rates?.[pane.channel], direction), true);
    pane.back.onclick = () => step(-1);
    pane.next.onclick = () => step(1);
    pane.play.onclick = async () => {
      const video = pane.video;
      if (!video || pane.duration === null) return;
      if (segment.active()) return segment.stop();
      if (!video.paused) {
        video.pause();
        return;
      }
      if (video.ended) seek(pane, 0, true);
      try {
        await video.play();
      } catch {
        if (!destroyed && pane.video === video)
          updatePane(pane, label('영상을 재생하지 못했습니다.', 'Could not play the video.'));
      }
    };
    pane.full.hidden = !pane.viewport.requestFullscreen;
    pane.full.onclick = () =>
      pane.viewport.requestFullscreen?.().catch(() => {
        if (!destroyed)
          updatePane(pane, label('영상 전체 화면을 열 수 없습니다.', 'Could not open full screen.'));
      });
    return pane;
  }

  function difference(seconds) {
    const stage = eventStage(events, seconds);
    if (run.test === 'pick' && ['grip_z_mm', 'z'].includes(metricSelect.value)) return stage;
    return [stage, peakDelta(cues, seconds, metricSelect.value)].filter(Boolean).join(' · ');
  }
  function drawTicks(pane) {
    const points = marks.filter((m) => m.channel === pane.channel);
    if (pane.channel !== 2) {
      points.push(...cues);
      points.push(...eventTicks(events));
    }
    evidenceTicks(
      pane.ticks,
      points,
      pane.duration,
      (point) => jump(pane.slot, point.seconds),
      pane.channel !== 2 ? difference : undefined,
    );
  }
  function setVideo(pane, channel, time) {
    segment.stop();
    if (pane.channel === channel && pane.video && pane.duration === null && !pane.video.error) {
      pane.time = time;
      updatePane(pane);
      return;
    }
    if (pane.channel === channel && pane.duration !== null) {
      seek(pane, time, true);
      return;
    }
    releaseVideo(pane);
    segment.reset();
    pane.ticks.replaceChildren();
    stepLabels(pane.back, pane.next, run.rates?.[channel]);
    pane.channel = channel;
    pane.channelSelect.value = String(channel);
    pane.time = time;
    pane.duration = null;
    const video = document.createElement('video');
    video.muted = true;
    video.playsInline = true;
    video.preload = 'metadata';
    video.setAttribute('aria-label', pane.slot + ' ' + channels[channel].label);
    pane.video = video;
    const ifCurrent = (callback) => () => {
      if (!destroyed && pane.video === video) callback();
    };
    video.onloadedmetadata = ifCurrent(() => {
      if (!Number.isFinite(video.duration) || video.duration <= 0) {
        updatePane(pane, label('영상 재생 길이를 확인할 수 없습니다.', 'Could not read video duration.'));
        return;
      }
      pane.duration = video.duration;
      drawTicks(pane);
      if (pane.time <= pane.duration) seek(pane, pane.time, true);
      else {
        pane.sources.value = '';
        seek(pane, 0, true);
        updatePane(pane, label('지정 시각이 이 영상 범위를 벗어납니다.', 'Time outside this clip.'));
      }
    });
    video.onplay = video.onpause = video.onended = ifCurrent(() => updatePane(pane));
    // A cold progressive download can clamp a metadata-time seek to zero.
    // Keep the requested scene until its frame is available, then retry once.
    video.oncanplaythrough =
      video.onseeked =
      video.onplaying =
        ifCurrent(() => {
          if (pane.pendingTime == null || video.seeking || pane.duration === null) return;
          const target = pane.pendingTime;
          if (Math.abs(video.currentTime - target) > 0.001 && video.paused) {
            if (!pane.retried && video.readyState < 4) {
              video.preload = 'auto';
              return;
            }
            if (!pane.retried) {
              pane.retried = true;
              video.currentTime = target;
              return;
            }
            pane.pendingTime = null;
            pane.time = video.currentTime;
            updatePane(
              pane,
              label(
                '지정 시각으로 이동하지 못했습니다. 재생 위치를 확인해주세요.',
                'Could not seek to this time. Check the playback position.',
              ),
            );
            return;
          }
          pane.pendingTime = null;
          pane.time = video.currentTime;
          updatePane(pane);
        });
    video.ontimeupdate = ifCurrent(() => {
      if (pane.duration !== null && pane.pendingTime == null && !video.seeking) {
        pane.time = video.currentTime;
        updatePane(pane);
      }
    });
    video.onerror = ifCurrent(() => {
      segment.reset();
      pane.duration = null;
      updatePane(pane, label('영상을 불러오지 못했습니다.', 'Could not load video.'));
    });
    pane.viewport.prepend(video);
    updatePane(pane, label('영상 준비 중', 'Loading video…'));
    video.src = urls[channel];
  }
  function releaseVideo(pane) {
    const video = pane.video;
    if (!video) return;
    pane.video = null;
    pane.pendingTime = null;
    video.oncanplaythrough =
      video.onplaying =
      video.onseeked =
      video.onloadedmetadata =
      video.onplay =
      video.onpause =
      video.onended =
      video.ontimeupdate =
      video.onerror =
        null;
    video.pause();
    video.removeAttribute('src');
    video.load();
    video.remove();
  }
  function seek(pane, time, pause) {
    if (!pane.video || pane.duration === null || !Number.isFinite(time)) return;
    if (pause) {
      segment.stop();
      pane.video.pause();
    }
    pane.time = Math.min(pane.duration, Math.max(0, time));
    pane.retried = false;
    pane.pendingTime = pane.time;
    pane.video.currentTime = pane.time;
    if (!pane.video.seeking && Math.abs(pane.video.currentTime - pane.time) <= 0.001) {
      pane.pendingTime = null;
    } else if (!pane.video.seekable.length) {
      pane.video.preload = 'auto';
    }
    updatePane(pane);
  }
  function updatePane(pane, message) {
    const marked = pane.sources.value === '' ? null : marks[Number(pane.sources.value)];
    if (marked && Math.abs(marked.seconds - pane.time) > 0.0005) pane.sources.value = '';
    if (interval && pane.duration !== null && (pane.time < interval[0] || pane.time > interval[1]))
      interval = null;
    pane.clock.textContent = pane.channel < 0 ? '—' : clock(pane.time);
    pane.track.max = String(pane.duration ?? 0);
    pane.track.value = String(pane.time);
    pane.track.style.setProperty(
      '--meeting-progress',
      pane.duration ? (100 * pane.time) / pane.duration + '%' : '0%',
    );
    for (const control of [pane.track, pane.play, pane.back, pane.next])
      control.disabled = pane.duration === null;
    const playing = pane.duration !== null && pane.video && !pane.video.paused && !pane.video.ended;
    const action = playing ? label('일시정지', 'Pause') : label('재생', 'Play');
    if (pane.play.title !== action || pane.play.getAttribute?.('aria-label') !== pane.slot + ' ' + action) {
      pane.play.innerHTML = icon(playing ? 'pause' : 'play');
      pane.play.title = action;
      pane.play.setAttribute('aria-label', pane.slot + ' ' + action);
    }
    if (message !== undefined) {
      pane.status.textContent = message;
      pane.status.hidden = !message;
    } else if (pane.duration !== null) {
      pane.status.hidden = true;
    }
    schedule();
  }
  function applyPoint(pane, channel, seconds) {
    if (!hasMedia(channel) || !isTime(seconds)) return false;
    if (pane.channel === channel && pane.duration !== null && seconds > pane.duration) {
      pane.sources.value = '';
      updatePane(pane, label('지정 시각이 이 영상 범위를 벗어납니다.', 'Time outside this clip.'));
      return false;
    }
    const selectedMark = pane.sources.value === '' ? null : marks[Number(pane.sources.value)];
    if (selectedMark?.channel !== channel || selectedMark.seconds !== seconds) {
      const index = marks.findIndex((mark) => mark.channel === channel && mark.seconds === seconds);
      pane.sources.value = index < 0 ? '' : String(index);
    }
    setVideo(pane, channel, seconds);
    if (interval) interval = frameInterval();
    schedule();
    return true;
  }

  function nearest(time) {
    const rows = series?.values;
    if (!rows?.length || time < rows[0][0] || time > rows.at(-1)[0]) return null;
    let low = 0,
      high = rows.length - 1;
    while (low < high) {
      const mid = (low + high) >> 1;
      if (rows[mid][0] < time) low = mid + 1;
      else high = mid;
    }
    return low && time - rows[low - 1][0] <= rows[low][0] - time ? rows[low - 1] : rows[low];
  }
  function frameInterval() {
    if (!bound) return null;
    if (panes.some((pane) => pane.channel < 0)) return null;
    const [early, late] = panes.map((pane) => pane.time).sort((a, b) => a - b);
    if (early < bound[0] || late > bound[1]) return null;
    const low = Math.max(bound[0], Math.floor((early - 0.12) * 10) / 10);
    const high = Math.min(bound[1], Math.ceil((late + 0.22) * 10) / 10);
    return high > low && (low > bound[0] || high < bound[1]) ? [low, high] : null;
  }
  function renderReading(pane, selectedRow) {
    if (!columns.length) {
      pane.readings.replaceChildren();
      return;
    }
    pane.readings.title = selectedRow
      ? label('가까운 시계열 표본 ', 'Nearest sample ') + clock(selectedRow[0])
      : label('시계열 측정 범위 밖', 'Outside measured range');
    pane.readings.innerHTML = columns
      .slice(0, columns[0].key === 'grip_z_mm' && columns[1]?.key === 'z' ? 3 : 2)
      .map(({ label: metricLabel, index, unit }) => {
        const value = selectedRow?.[index];
        const display = Number.isFinite(value)
          ? unit === 'count'
            ? value + label('개', '')
            : Number(value.toPrecision(4)) + (unit ? ' ' + unit : '')
          : '—';
        return '<div><span>' + esc(metricLabel) + '</span> <strong>' + esc(display) + '</strong></div>';
      })
      .join('');
  }
  function schedule() {
    if (!frame && !destroyed)
      frame = requestAnimationFrame(() => {
        frame = 0;
        const samples = panes.map((pane) => (pane.channel < 0 ? null : nearest(pane.time)));
        panes.forEach((pane, i) => renderReading(pane, samples[i]));
        drawChart(samples);
      });
  }
  function drawChart(samples) {
    align.hidden = !hasMedia(0) || !hasMedia(1);
    align.textContent = panes.every((p) => p.channel === 0)
      ? label('둘 다 충돌 형상으로 보기', 'Both collision')
      : label('둘 다 외형으로 보기', 'Both visual');
    const metric = columns[0];
    const isPick = metric?.key === 'grip_z_mm';
    const traces = isPick
      ? columns.filter(({ key }) => key === 'grip_z_mm' || key === 'z')
      : columns.slice(0, 1);
    const unit = metric?.unit === 'count' ? label('개', '') : metric?.unit;
    const metricTitle = metric
      ? metric.label + (unit ? ' (' + unit + ')' : '')
      : label('시계열 비교', 'Time series');
    chartTitle.textContent = isPick ? label('높이 비교 (mm)', 'Height comparison (mm)') : metricTitle;
    heightSummary.hidden = !isPick;
    if (isPick) {
      heightSummary.innerHTML = traces
        .map(({ label, index, key }) => {
          const difference = heightDifference(samples[0], samples[1], index);
          const sign = difference > 0 ? '+' : '';
          const display = difference === null ? '—' : sign + Number(difference.toPrecision(4)) + ' mm';
          const style = key === 'z' ? ' meeting-object-height' : '';
          return (
            `<div class="meeting-height-item${style}"><span class="meeting-height-key">${esc(label)}</span>` +
            `<span class="meeting-height-change">A → B <strong>${esc(display)}</strong></span></div>`
          );
        })
        .join('');
    }
    zoomChart.hidden = !bound || (!interval && !frameInterval());
    zoomChart.setAttribute('aria-pressed', String(Boolean(interval)));
    zoomChart.textContent = interval
      ? label('구간 확대 · ', 'Zoom · ') +
        interval[0].toFixed(1) +
        '–' +
        interval[1].toFixed(1) +
        label('초', ' s')
      : label('구간 확대', 'Zoom range');
    zoomChart.title = interval
      ? label('전체 구간으로 복귀', 'Show full range')
      : label('두 시점을 포함한 구간 확대', 'Zoom around both times');
    zoomChart.setAttribute(
      'aria-label',
      interval ? zoomChart.title + ' · ' + zoomChart.textContent : zoomChart.textContent,
    );
    note.hidden = !metric;
    if (!metric || !bound) {
      plot.textContent =
        series === undefined
          ? label('시계열 자료를 불러오는 중입니다.', 'Loading time series…')
          : label('이 실행에는 비교할 시계열이 없습니다.', 'No time series for this run.');
      plot.setAttribute('role', 'status');
      return;
    }
    const [from, to] = interval ?? bound;
    const visible = series.values.filter((row) => row[0] >= from && row[0] <= to);
    let low = Infinity,
      high = -Infinity;
    for (const row of visible) {
      for (const { index } of traces) {
        if (!Number.isFinite(row[index])) continue;
        low = Math.min(low, row[index]);
        high = Math.max(high, row[index]);
      }
    }
    if (!Number.isFinite(low)) {
      plot.textContent = label('선택한 구간에 이 측정값이 없습니다.', 'No samples in this range.');
      plot.setAttribute('role', 'status');
      return;
    }
    const pad = high === low ? Math.max(Math.abs(low) * 0.02, 0.1) : (high - low) * 0.08;
    low -= pad;
    high += pad;
    const width = Math.max(280, plot.clientWidth),
      height = Math.max(120, plot.clientHeight);
    const left = 45,
      right = width - 18,
      top = 26,
      bottom = height - 32;
    const x = (time) => left + ((time - from) / (to - from || 1)) * (right - left);
    const y = (value) => bottom - ((value - low) / (high - low)) * (bottom - top);
    const fmt = (value) => Number(value.toPrecision(4));
    let grid = '';
    for (let i = 0; i <= 4; i++) {
      const value = low + ((high - low) * i) / 4,
        at = y(value);
      grid +=
        '<line x1="' +
        left +
        '" y1="' +
        at +
        '" x2="' +
        right +
        '" y2="' +
        at +
        '"/>' +
        '<text x="' +
        (left - 7) +
        '" y="' +
        (at + 4) +
        '" text-anchor="end">' +
        fmt(value) +
        '</text>';
    }
    const ticks = width > 560 ? 7 : 4;
    for (let i = 0; i <= ticks; i++) {
      const time = from + ((to - from) * i) / ticks,
        at = x(time);
      grid +=
        '<line x1="' +
        at +
        '" y1="' +
        top +
        '" x2="' +
        at +
        '" y2="' +
        bottom +
        '"/>' +
        '<text x="' +
        at +
        '" y="' +
        (bottom + 15) +
        '" text-anchor="middle">' +
        Number(time.toFixed(2)) +
        '</text>';
    }
    const curves = traces
      .map(
        ({ index, key }) =>
          '<path class="' +
          (isPick && key === 'z' ? 'meeting-object-height' : '') +
          '" d="' +
          tracePath(visible, index, x, y) +
          '"/>',
      )
      .join('');
    const guides = samples
      .map((sample, i) => {
        if (!sample || sample[0] < from || sample[0] > to) return '';
        const observed = traces.filter(({ index }) => Number.isFinite(sample[index]));
        if (!observed.length) return '';
        const at = x(sample[0]),
          other = samples[1 - i];
        const separate = other && Math.abs(x(other[0]) - at) < 76;
        const textAt = Math.min(right - 35, Math.max(left + 35, separate ? at + (i === 0 ? -36 : 36) : at));
        const textY = separate && i === 1 ? 21 : 10;
        return (
          '<line class="meeting-guide" x1="' +
          at +
          '" y1="' +
          top +
          '" x2="' +
          at +
          '" y2="' +
          bottom +
          '"/>' +
          observed
            .map(
              ({ index, key }) =>
                '<circle class="' +
                (isPick && key === 'z' ? 'meeting-object-height' : '') +
                '" cx="' +
                at +
                '" cy="' +
                y(sample[index]) +
                '" r="4"/>',
            )
            .join('') +
          '<text class="meeting-guide-name" x="' +
          textAt +
          '" y="' +
          textY +
          '" text-anchor="middle">' +
          order[i] +
          ' ' +
          sample[0].toFixed(3) +
          label('초', ' s') +
          '</text>'
        );
      })
      .join('');
    plot.removeAttribute('role');
    plot.innerHTML =
      '<svg viewBox="0 0 ' +
      width +
      ' ' +
      height +
      '" role="img" aria-label="' +
      esc(
        traces.map(({ label }) => label).join(', ') +
          label(' 시계열과 A, B 근접 표본', ' time series and nearest A, B samples'),
      ) +
      '">' +
      grid +
      curves +
      guides +
      '<text x="' +
      (left + right) / 2 +
      '" y="' +
      (height - 3) +
      '" text-anchor="middle">' +
      label('시뮬레이션 시간 (s)', 'Simulation time (s)') +
      '</text></svg>';
  }
  function jump(slot, seconds) {
    const pane = panes[order.indexOf(slot)];
    if (!pane || pane.duration === null || !isTime(seconds) || seconds > pane.duration) return false;
    remember([pane]);
    seek(pane, seconds, true);
    return true;
  }
  function remember(selectedPanes) {
    previous = selectedPanes.map((pane) => ({ pane, time: pane.time, channel: pane.channel }));
    returnButton.disabled = false;
  }
  function back() {
    if (!previous) return false;
    for (const { pane, time, channel } of previous) applyPoint(pane, channel, time);
    previous = null;
    returnButton.disabled = true;
    return true;
  }
  function loopPeak(seconds) {
    const positions = panes.map((pane) => ({ pane, time: pane.time, channel: pane.channel }));
    if (!segment.loopPeak(seconds)) return false;
    previous = positions;
    returnButton.disabled = false;
    return true;
  }
  function selectMetric(key) {
    const index = columns.findIndex((col) => col.key === key);
    if (index < 0 || destroyed) return false;
    const [metric] = columns.splice(index, 1);
    columns.unshift(metric);
    metricSelect.value = key;
    const height = run.test === 'pick' && ['grip_z_mm', 'z'].includes(key);
    cues = height ? [] : evidenceCues(metricCues(series, [metric.index]), run.test);
    summary.textContent = sampleLabel(series, metric.index);
    const staged = stageMarks(events, marks);
    const open = (mark) =>
      setPoint(target.value, {
        run_id: run.id,
        artifact_id: channels[mark.channel].id,
        seconds: mark.seconds,
      });
    if (height) stageButtons(offsets, staged, open);
    else evidenceOffsets(offsets, cues, staged, key, open);
    cueButtons(cueBar, cues, (seconds) => jump(target.value, seconds), loopPeak);
    for (const pane of panes) if (pane.duration !== null) drawTicks(pane);
    schedule();
    return true;
  }
  function setSeries(data) {
    if (destroyed) return;
    series = data?.values?.length && data.columns?.length > 1 ? data : null;
    events = run.events ?? runEvents(run.test, series, run.detail?.metrics);
    eventButtons(eventBar, events, (event) => {
      if (event.key) selectMetric(event.key);
      jump(target.value, event.seconds);
    });
    columns = series
      ? series.columns
          .slice(1)
          .map((key, i) => ({ key, index: i + 1, label: metricName(key), unit: series.units?.[i + 1] }))
      : [];
    metricSelect.replaceChildren(...columns.map((col) => new Option(col.label, col.key)));
    metricSelect.hidden = !columns.length;
    target.hidden = !columns.length;
    if (columns.length) selectMetric(columns[0].key);
    else {
      cues = [];
      summary.textContent = '';
      offsets.replaceChildren();
      cueBar.replaceChildren();
      for (const pane of panes) if (pane.duration !== null) drawTicks(pane);
    }
    bound = series ? [series.values[0][0], series.values.at(-1)[0]] : null;
    interval = defaults.length === 2 ? frameInterval() : null;
    schedule();
  }
  function setPoint(slot, point) {
    if (destroyed || point?.run_id !== run.id || !isTime(point.seconds)) return false;
    const pane = panes[order.indexOf(slot)];
    const channel = channels.findIndex((item) => item.id && item.id === point.artifact_id);
    if (!pane || channel < 0) return false;
    if (pane.duration !== null) remember([pane]);
    return applyPoint(pane, channel, point.seconds);
  }
  function destroy() {
    if (destroyed) return;
    destroyed = true;
    releaseZoom();
    segment.stop();
    resize.disconnect();
    cancelAnimationFrame(frame);
    panes.forEach(releaseVideo);
    area.remove();
  }
  function getTimes() {
    if (panes.some((pane) => pane.pendingTime != null)) return [];
    return panes
      .filter((pane) => pane.duration !== null && pane.channel >= 0)
      .map((pane) => ({ slot: pane.slot, channel: pane.channel, seconds: pane.time }));
  }
  function attachSide(url, fps) {
    if (destroyed || channels.length !== 2) return;
    urls[2] = url;
    run.rates[2] = fps;
    const side = label('측면', 'Side');
    channels.push({ id: 'local-side', label: side });
    for (const pane of panes) pane.channelSelect.add(new Option(side, '2'));
    const b = panes[1];
    b.sources.value = '';
    setVideo(b, 2, b.time);
  }
  return {
    destroy,
    setSeries,
    setPoint,
    getTimes,
    attachSide,
    currentMetric: () => metricSelect.value,
    selectMetric,
    jump,
    back,
    loopPeak,
    peakDelta: difference,
    eventStage: (seconds) => eventStage(events, seconds),
  };
}
