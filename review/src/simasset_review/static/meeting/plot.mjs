import { $, esc } from './ui.mjs';
import { tracePath } from './metrics.mjs';
export function mountPlot(p, m) {
  p.series = m;

  const host = $('chart');
  host.innerHTML = '<div id="plotArea"></div>';
  const area = $('plotArea');
  if (p.seriesMark != null) {
    const note = document.createElement('div');
    note.className = 'line series-mark';
    note.innerHTML =
      '<button class="link">시계열 근거 ' +
      p.seriesMark +
      '초</button><span>영상과의 시각 대응이 확인되지 않아 그래프에서만 이동합니다.</span>';
    note.querySelector('button').onclick = () => {
      p.time = p.seriesMark;
      p.draw(p.time);
    };
    area.before(note);
  }
  const cap = {
    grip_z_mm: '집게 높이',
    pad_contacts: '접촉 패드',
    pad_pen_mm: '패드 관통',
    depth_mm: '깊이',
    ball_z_mm: '공 높이',
    z: '물체 질량중심 높이',
    max_pen: '최대 관통',
  };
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
        ? { label: '높이 (mm)', indices: [grip, objectHeight] }
        : { label: cap[key] || key, indices: [index] },
    ];
  });
  let selected = 0;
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
          chart();
        })
    );
    let min = Infinity,
      max = -Infinity;
    for (const row of vals) {
      for (const index of indices) {
        if (!Number.isFinite(row[index])) continue;
        min = Math.min(min, row[index]);
        max = Math.max(max, row[index]);
      }
    }
    if (!Number.isFinite(min)) {
      p.draw = () => {};
      area.querySelector('.val').textContent = '미산출';
      return;
    }
    const hi = max === min ? max + 1 : max,
      lo = min === max ? min - 1 : min,
      span = hi - lo;
    area.insertAdjacentHTML(
      'beforeend',
      '<svg class="track" role="img" aria-label="물리 시각에 따른 ' +
        esc(indices.map((index) => cap[m.columns[index]] || m.columns[index]).join(', ')) +
        '"></svg>'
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
            '"/>'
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
        const unit = m.units[index] === 'count' ? '개' : ' ' + m.units[index];
        dots[i].style.display = ok ? '' : 'none';
        if (ok) {
          dots[i].setAttribute('cx', px(tm));
          dots[i].setAttribute('cy', py(value));
        }
        const display = ok ? fmt(value) + unit : '미산출';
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
      reading.innerHTML = inside ? esc(tm + '초') + ' · ' + values.join(' · ') : '측정 범위 밖';
    };
    svg.onclick = (e) => {
      const t = Math.max(
        0,
        Math.min(end, ((e.clientX - svg.getBoundingClientRect().left - 55) / (w - 78)) * end)
      );
      if (p.seek) p.seek(t);
      else {
        p.time = t;
        p.draw(t);
      }
    };
    p.draw(p.time);
  }
  chart();
  p.observer = new ResizeObserver(() => {
    if (area.clientWidth && !p.disposed) chart();
  });
  p.observer.observe(area);
}
