import { $, esc } from './ui.mjs';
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
  let metric = 1;
  const cap = {
    grip_z_mm: '집게 높이',
    pad_contacts: '접촉 패드',
    pad_pen_mm: '패드 관통',
    depth_mm: '깊이',
    ball_z_mm: '공 높이',
    z: '질량중심 높이',
    max_pen: '최대 관통',
  };
  const vals = m.values,
    end = vals.at(-1)[0] || 1;
  function chart() {
    if (p.disposed) return;
    const units = m.units[metric] === 'count' ? '개' : m.units[metric],
      valid = vals.filter((v) => Number.isFinite(v[metric]));
    area.innerHTML =
      '<div class="tabline"><div class="tabs">' +
      m.columns
        .slice(1)
        .map((k, i) => '<button aria-pressed="' + (i + 1 === metric) + '">' + esc(cap[k] || k) + '</button>')
        .join('') +
      '</div><div class="spacer"></div><b class="val" id="reading"></b></div>';
    area.querySelectorAll('button').forEach(
      (el, i) =>
        (el.onclick = () => {
          metric = i + 1;
          chart();
        })
    );
    if (!valid.length) {
      p.draw = () => {};
      area.querySelector('.val').textContent = '미산출';
      return;
    }
    const min = Math.min(...valid.map((x) => x[metric])),
      max = Math.max(...valid.map((x) => x[metric]));
    const hi = max === min ? max + 1 : max,
      lo = min === max ? min - 1 : min,
      span = hi - lo;
    area.insertAdjacentHTML(
      'beforeend',
      '<svg class="track" role="img" aria-label="물리 시각에 따른 ' + esc(cap[m.columns[metric]]) + '"></svg>'
    );
    const svg = area.querySelector('svg'),
      w = Math.max(250, svg.clientWidth),
      h = svg.clientHeight;
    const px = (t) => 55 + (t / end) * (w - 78),
      py = (v) => 12 + ((hi - v) / span) * (h - 39);
    const fmt = (n) => Number(n.toPrecision(4));
    let grid = '',
      curve = '',
      draw = false;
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
    for (const r of vals) {
      if (!Number.isFinite(r[metric])) {
        draw = false;
        continue;
      }
      curve += (draw ? 'L' : 'M') + px(r[0]).toFixed(2) + ',' + py(r[metric]).toFixed(2);
      draw = true;
    }
    svg.innerHTML =
      grid +
      '<path fill="none" stroke="var(--green)" stroke-width="1.8" d="' +
      curve +
      '"/><path stroke="var(--muted)" stroke-dasharray="3 3" id="cursor"/><circle r="4.5" fill="var(--green)" stroke="var(--paper)" stroke-width="2" id="dot"/>';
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
        v = vals[l][metric],
        inside = t <= vals.at(-1)[0] + 0.00001 && t >= vals[0][0],
        ok = Number.isFinite(v) && inside;
      $('reading').textContent =
        (inside ? tm + '초 · ' : '') +
        (ok ? fmt(v) + (units === '개' ? '' : ' ') + units : inside ? '미산출' : '측정 범위 밖');
      $('cursor').setAttribute('d', inside ? 'M' + px(tm) + ' 8V' + (h - 25) : '');
      $('dot').style.display = ok ? '' : 'none';
      if (ok) {
        $('dot').setAttribute('cx', px(tm));
        $('dot').setAttribute('cy', py(v));
      }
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
