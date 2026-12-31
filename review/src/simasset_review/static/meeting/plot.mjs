import { $, esc } from './ui.mjs';
import { softFields } from '../extra-review.mjs';
import { t } from '../i18n.mjs';
import { tracePath } from './metrics.mjs';
import { words } from './decision-evidence.mjs';
import { evidenceOffsets, sampleLabel } from './sample-summary.mjs';
import { eventButtons, stageButtons, stageMarks } from './events.mjs';

export const metricName = (key) =>
  ({
    grip_z_mm: words('집게 높이', 'Gripper height'),
    pad_contacts: words('접촉 패드', 'Pad contacts'),
    pad_pen_mm: words('패드 관통', 'Pad penetration'),
    depth_mm: words('깊이', 'Depth'),
    ball_z_mm: words('공 높이', 'Ball height'),
    z: words('물체 질량중심 높이', 'Object center height'),
    max_pen: words('최대 관통', 'Max penetration'),
  })[key] ?? t(softFields[key]?.title ?? key);

export function metricCues(series, indices) {
  const cues = [];
  for (const index of indices) {
    const key = series.columns[index],
      unit = series.units[index];
    if (series.units[0] !== 's' || (!['mm', 'count'].includes(unit) && !(key in softFields && unit === softFields[key].unit))) continue;
    let low, high;
    for (const row of series.values) {
      if (!Number.isFinite(row[index]) || !Number.isFinite(row[0]) || row[0] < 0) continue;
      if (!low || row[index] < low[index]) low = row;
      if (!high || row[index] > high[index]) high = row;
    }
    if (!high) continue;
    for (const [kind, row] of [
      ['max', high],
      ['min', low],
    ]) {
      const short = kind === 'max' ? words('최대', 'Max') : words('최소', 'Min');
      const value = row[index];
      const suffix = unit === 'count' ? words('개', '') : ' ' + unit;
      const source = metricName(key) + ' · ' + short + ' ' + value + suffix;
      cues.push({ key, seconds: row[0], value, unit, kind, short, source, type: 'metric' });
    }
  }
  return cues;
}

// The drop starts at release height. Keep the full trace for scaling, but
// use the contact-based event from runEvents instead of a release-time peak.
export function evidenceCues(extrema, test) {
  return test === 'drop'
    ? extrema.filter(cue => !(cue.key === 'z' && cue.kind === 'max'))
    : extrema;
}

export function cueButtons(host, cues, jump, loop) {
  host.replaceChildren();
  for (const cue of cues) {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = cue.source + ' · ' + cue.seconds + ' s';
    button.title = words('측정 시각으로 이동', 'Jump to measured time');
    button.onclick = () => jump(cue.seconds);
    host.append(button);
    if (cue.kind === 'max' && loop) {
      const repeat = document.createElement('button');
      repeat.type = 'button';
      repeat.textContent = '±0.3 s ↻';
      repeat.title = words('최대 시점 전후 0.3초 반복', 'Loop 0.3 s on either side of the maximum');
      repeat.setAttribute('aria-label', cue.source + ' · ' + repeat.title);
      repeat.onclick = () => loop(cue.seconds);
      host.append(repeat);
    }
  }
}

export function measurementDetails(cues, summary, offsets) {
  const details = document.createElement('details');
  details.className = 'measurement-details';
  const label = document.createElement('summary');
  label.textContent = words('측정값 상세', 'Measurement details');
  details.append(label, cues, summary, offsets);
  return details;
}

export function mountPlot(p, m) {
  p.series = m;

  const host = $('chart');
  host.innerHTML = '<div id="plotArea"></div>';
  const area = $('plotArea');
  if (p.seriesMark != null) {
    const note = document.createElement('div');
    note.className = 'line series-mark';
    note.innerHTML =
      '<button class="link">' +
      words('시계열 근거 ', 'Series evidence ') +
      p.seriesMark +
      words('초', ' s') +
      '</button><span>' +
      words(
        '영상과의 시각 대응이 확인되지 않아 그래프에서만 이동합니다.',
        'The video timing is unverified. Only the chart moves.',
      ) +
      '</span>';
    note.querySelector('button').onclick = () => {
      p.time = p.seriesMark;
      p.draw(p.time);
    };
    area.before(note);
  }
  const cap = Object.fromEntries(m.columns.map((key) => [key, metricName(key)]));
  const vals = m.values,
    end = vals.at(-1)[0] || 1;
  const grip = m.columns.indexOf('grip_z_mm'),
    objectHeight = m.columns.indexOf('z');
  const together = grip > 0 && objectHeight > 0;
  const tabs = m.columns.slice(1).flatMap((key, i) => {
    const index = i + 1;
    if (together && index === objectHeight) return [];
    return [
      together && index === grip
        ? { label: words('높이 (mm)', 'Height (mm)'), indices: [grip, objectHeight] }
        : { label: cap[key] || key, indices: [index] },
    ];
  });
  let selected = 0;
  const cues = document.createElement('div');
  cues.className = 'meeting-cues';
  const events = document.createElement('div');
  events.className = 'meeting-offsets';
  const summary = document.createElement('div');
  summary.className = 'meeting-sample-summary';
  const offsets = document.createElement('div');
  offsets.className = 'meeting-offsets';
  area.before(events, measurementDetails(cues, summary, offsets));
  p.showEvents = (items) => {
    p.events = items;
    eventButtons(events, items, (event) => {
      if (event.key) p.selectMetric(event.key);
      jump(event.seconds);
    });
  };
  p.showOffsets = (marks) => {
    const staged = stageMarks(p.events ?? [], marks);
    const key = p.currentMetric();
    const open = (mark) => jump(mark.seconds);
    if (m.columns.includes('grip_z_mm') && ['grip_z_mm', 'z'].includes(key)) {
      stageButtons(offsets, staged, open);
    } else evidenceOffsets(offsets, p.cues, staged, key, open);
  };
  function jump(seconds) {
    if (p.jump) return p.jump(seconds);
    if (p.seek) return p.seek(seconds, true);
    p.time = seconds;
    p.draw(seconds);
  }
  let activeMetric = m.columns[tabs[selected]?.indices[0]];
  p.currentMetric = () => activeMetric;
  p.selectMetric = (key) => {
    const index = tabs.findIndex((tab) => tab.indices.includes(m.columns.indexOf(key)));
    if (index < 0 || p.disposed) return false;
    activeMetric = key;
    if (index !== selected) {
      selected = index;
      chart();
    } else p.refreshTicks?.();
    return true;
  };
  p.updateCues = () => {
    const pick = m.columns.includes('grip_z_mm');
    const visible = pick ? p.cues.filter((cue) => !['grip_z_mm', 'z'].includes(cue.key)) : p.cues;
    cueButtons(cues, visible, jump, p.loopPeak);
    p.refreshTicks?.();
    p.onMetricChange?.(p.cues);
  };
  function chart() {
    if (p.disposed) return;
    const { label, indices } = tabs[selected];
    const heightPair = indices.length > 1;
    const objectClass = (index) => (heightPair && index === objectHeight ? ' meeting-object-height' : '');
    area.innerHTML =
      '<div class="tabline"><div class="tabs">' +
      tabs
        .map((tab, i) => '<button aria-pressed="' + (i === selected) + '">' + esc(tab.label) + '</button>')
        .join('') +
      '</div><div class="spacer"></div><b class="val" id="reading"></b></div>';
    area.querySelectorAll('button').forEach(
      (el, i) =>
        (el.onclick = () => {
          selected = i;
          activeMetric = m.columns[tabs[selected]?.indices[0]];
          chart();
        }),
    );
    if (p.metricTab !== selected) {
      p.metricTab = selected;
      p.extrema = metricCues(m, indices);
      p.cues = evidenceCues(p.extrema, p.test);
      summary.textContent = indices
        .map((index) => {
          const info = sampleLabel(m, index);
          return info && heightPair ? cap[m.columns[index]] + ' · ' + info : info;
        })
        .filter(Boolean)
        .join(' / ');
      p.updateCues();
    }
    const min = Math.min(...p.extrema.map((cue) => cue.value));
    const max = Math.max(...p.extrema.map((cue) => cue.value));
    if (!Number.isFinite(min)) {
      p.draw = () => {};
      area.querySelector('.val').textContent = words('미산출', 'No data');
      return;
    }
    const hi = max === min ? max + 1 : max,
      lo = min === max ? min - 1 : min,
      span = hi - lo;
    area.insertAdjacentHTML(
      'beforeend',
      '<svg class="track" role="img" aria-label="' +
        words('물리 시각에 따른 ', 'Simulation time · ') +
        esc(indices.map((index) => cap[m.columns[index]] || m.columns[index]).join(', ')) +
        '"></svg>',
    );
    const svg = area.querySelector('svg'),
      w = Math.max(250, svg.clientWidth),
      h = svg.clientHeight;
    const px = (t) => 55 + (t / end) * (w - 78),
      py = (v) => 12 + ((hi - v) / span) * (h - 39);
    const fmt = (n) => Number(n.toPrecision(4));
    let grid = '';
    for (let j = 0; j < 3; j++) {
      let val = hi - (span * j) / 2,
        y = py(val);
      grid +=
        '<line x1="55" y1="' +
        y +
        '" x2="' +
        (w - 23) +
        '" y2="' +
        y +
        '"/><text x="49" y="' +
        (y + 4) +
        '" text-anchor="end">' +
        fmt(val) +
        '</text>';
    }
    for (let j = 0; j <= 5; j++)
      grid +=
        '<text x="' +
        px((end * j) / 5) +
        '" y="' +
        (h - 6) +
        '" text-anchor="middle">' +
        Number(((end * j) / 5).toFixed(2)) +
        (j === 5 ? ' s' : '') +
        '</text>';
    svg.innerHTML =
      grid +
      indices
        .map(
          (index) =>
            '<path class="meeting-trace' +
            objectClass(index) +
            '" d="' +
            tracePath(vals, index, px, py) +
            '"/>',
        )
        .join('') +
      '<path stroke="var(--muted)" stroke-dasharray="3 3" id="cursor"/>' +
      indices.map((index) => '<circle r="4.5" class="meeting-dot' + objectClass(index) + '"/>').join('');
    const dots = svg.querySelectorAll('.meeting-dot');
    const reading = area.querySelector('.val');
    const cursor = svg.querySelector('#cursor');
    p.draw = (t) => {
      if (p.disposed) return;
      let l = 0,
        r = vals.length - 1;
      while (l < r) {
        let i = (l + r) >> 1;
        if (vals[i][0] < t) l = i + 1;
        else r = i;
      }
      if (l && Math.abs(vals[l - 1][0] - t) < Math.abs(vals[l][0] - t)) l--;
      const [tm] = vals[l],
        inside = t <= vals.at(-1)[0] + 0.00001 && t >= vals[0][0];
      cursor.setAttribute('d', inside ? 'M' + px(tm) + ' 8V' + (h - 25) : '');
      const values = indices.map((index, i) => {
        const value = vals[l][index];
        const ok = inside && Number.isFinite(value);
        const unit = m.units[index] === 'count' ? words('개', '') : ' ' + m.units[index];
        dots[i].style.display = ok ? '' : 'none';
        if (ok) {
          dots[i].setAttribute('cx', px(tm));
          dots[i].setAttribute('cy', py(value));
        }
        const display = ok ? fmt(value) + unit : words('미산출', 'No data');
        return heightPair
          ? '<span class="meeting-height-key' +
              objectClass(index) +
              '">' +
              esc(cap[m.columns[index]]) +
              ' <strong>' +
              esc(display) +
              '</strong></span>'
          : esc(display);
      });
      reading.innerHTML = inside
        ? esc(tm + words('초', ' s')) + ' · ' + values.join(' · ')
        : words('측정 범위 밖', 'Outside measured range');
    };
    svg.onclick = (e) => {
      const t = Math.max(
        0,
        Math.min(end, ((e.clientX - svg.getBoundingClientRect().left - 55) / (w - 78)) * end),
      );
      jump(t);
    };
    p.draw(p.time);
  }
  chart();
  p.observer = new ResizeObserver(() => {
    if (area.clientWidth && !p.disposed) chart();
  });
  p.observer.observe(area);
}
