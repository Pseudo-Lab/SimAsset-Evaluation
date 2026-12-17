import { fmt, nearest } from './model.mjs'

export function mount({ pair, media, chart, t, icon }) {
  const $ = (id) => document.getElementById(id)
  const colors = ['var(--green)', 'var(--amber)']
  const end = Math.min(...media.map((m) => m.duration_s))
  const play = icon('M6 3l14 9-14 9Z')
  const pause = icon('M8 4v16M16 4v16')
  const original = t('원본', 'Original')
  const fit = t('전체 장면 / 확대', 'Fit / zoom')
  const tilt = t('세로축 기울기', 'Axis tilt')
  const height = t('질량중심 높이', 'Centre of mass')
  const scene = (m, i) => {
    const visual = m.video
      ? `<video id="video" muted preload="auto" playsinline src="${m.video}"></video>`
      : ''
    return `<section class="scene"><h3 class="row"><b style="color:${colors[i]}">${i ? 'B' : 'A'}</b>
    ${pair[i].group !== 'mj' ? 'Isaac Sim' : 'MuJoCo'} ${pair[i].engine_version}
    <a class="links right" href="${m.csv}" download>CSV ↓</a></h3>
    <div class="stage" id="stage${i}">${visual}
    ${m.frames.length ? `<img id="photo${i}" alt="${pair[i].group !== 'mj' ? 'Isaac Sim' : 'MuJoCo'} · D00048" hidden>` : ''}
    <p class="none" id="empty${i}"></p>
    ${m.video || m.frames.length ? `<button aria-label="${fit}" title="${fit}" id="fit${i}">${icon('M9 4H4v5m11-5h5v5M4 15v5h5m11-5v5h-5')}</button>` : ''}</div>
    <div class="caption"><span id="stamp${i}"></span><a id="raw${i}" target="_blank" rel="noopener">${original} ↗</a></div></section>`
  }
  $('evidence').innerHTML = `<div class="images">${media.map(scene).join('')}</div>
  <div class="controls">
  <button id="start" aria-label="${t('처음', 'Start')}">${icon('M5 4v16M19 4L8 12l11 8Z')}</button>
  <button id="play">${play}</button>
  <div class="track"><input id="range" min="0" max="${end}" step="0.002" type="range" aria-label="${t('시각', 'Time')}">
  ${media[1].frames
    .filter((f) => f.t <= end)
    .map((f) => `<i class="tick" style="left:${(100 * f.t) / end}%"></i>`)
    .join('')}</div>
  <output id="stamp"></output>
  <button class="small" id="contact">${t('첫 접촉 B', 'Contact B')}</button>
  <button class="small" id="peak">${t('최고점 B', 'Peak B')}</button></div>
  <div class="chartHead between"><div class="row"><button id="tilt">${tilt} °</button><button id="height">${height} mm</button></div>
  <div class="row"><span class="mint" id="val0"></span><span class="amber" id="val1"></span></div></div>
  <svg id="graph" role="img"></svg>`
  const svg = $('graph'),
    video = $('video')
  const width = () => svg.clientWidth - 64
  const x = (s) => 42 + (s / end) * width()
  let y,
    raf = 0,
    failed = false
  function draw() {
    const angular = chart.metric === 1
    $('tilt').setAttribute('aria-pressed', angular)
    $('height').setAttribute('aria-pressed', !angular)
    const metric = chart.metric
    const H = svg.clientHeight
    const max = Math.max(
      ...media.flatMap((m) => m.points.filter((p) => p[0] <= end).map((p) => p[metric])),
    )
    const ceiling = angular ? Math.max(100, Math.ceil(max / 10) * 10) : Math.ceil(max / 200) * 200
    y = (v) => H - 26 - (v * (H - 37)) / ceiling
    const ticks = angular
      ? [0, 30, 45, 60, 90, ...(ceiling >= 120 ? [120] : [])]
      : Array.from({ length: ceiling / 200 + 1 }, (_, i) => i * 200)
    const step = width() / end > 280 ? 0.2 : 0.4
    const grid = ticks.map(
      (n) =>
        `<text x="35" y="${y(n) + 4}" text-anchor="end">${n}</text><path d="M42 ${y(n)}H${x(end)}" stroke="var(--${n === 45 ? 'muted' : 'faint'})" ${n === 45 ? 'stroke-dasharray="4 4"' : ''}/>`,
    )
    for (let i = 0; i * step <= end; i++) {
      const left = x(i * step)
      grid.push(
        `<text x="${left}" y="${H - 5}" text-anchor="middle">${(i * step).toFixed(1)} s</text><path d="M${left} 10V${y(0)}" stroke="var(--faint)"/>`,
      )
    }
    svg.setAttribute('aria-label', angular ? tilt : height)
    svg.innerHTML =
      grid.join('') +
      media
        .map((m, i) => {
          const path = m.points
            .filter((p) => p[0] <= end)
            .map((p) => x(p[0]).toFixed(2) + ',' + y(p[metric]).toFixed(2))
            .join(' ')
          return `<polyline points="${path}" fill="none" stroke="${colors[i]}" stroke-width="2.2"/>`
        })
        .reverse()
        .join('') +
      `<path id="guide" stroke="var(--muted)" stroke-dasharray="3 2"/>` +
      colors.map((c, i) => `<circle id="dot${i}" r="4" fill="${c}"/>`).join('')
    update(chart.time)
  }
  function show(m, i, s) {
    const area = $('stage' + i),
      photo = $('photo' + i),
      raw = $('raw' + i)
    const message = $('empty' + i),
      caption = $('stamp' + i)
    const useVideo = !!m.video && !failed && !m.frames.some((f) => f.target_t === s)
    const f = nearest(m.frames, s, (p) => p.t)
    const active = f && s >= m.frames[0].t - 0.002 && s <= m.frames.at(-1).t + 0.003
    if (photo) photo.hidden = useVideo || !active
    if (m.video) video.hidden = !useVideo
    message.hidden = raw.hidden = false
    if (!useVideo && !active) {
      raw.hidden = true
      caption.textContent = t('시계열만 표시', 'Series only')
      message.textContent = f
        ? t('이 구간에 저장된 장면이 없습니다.', 'No frame in this interval.')
        : t('이 시드의 영상이 없습니다.', 'No video for this seed.')
      return
    }
    message.hidden = true
    if (useVideo) {
      const clock = m.video_timing
      const pts = Math.min(clock.last_pts_s, Math.round(s * clock.fps) / clock.fps)
      if (video.readyState >= 1 && Math.abs(pts - video.currentTime) > 0.0001) video.currentTime = pts
      caption.textContent = t('원본 영상', 'Video') + ' · ' + fmt(pts, 3, ' s')
      raw.href = m.video + '#t=' + pts.toFixed(3)
      video.style.transform = s >= 0.45 ? 'scale(1.45)' : 'none'
    } else {
      if (photo.getAttribute('src') !== f.src) {
        photo.style.visibility = 'hidden'
        photo.onload = () => {
          photo.style.visibility = 'visible'
        }
        photo.onerror = () => {
          message.hidden = false
          message.textContent = t('장면을 불러오지 못했습니다.', 'Frame unavailable.')
        }
        photo.src = f.src
      }
      raw.href = m.video && !failed ? m.video + '#t=' + f.t.toFixed(3) : f.src
      const separate = m.frame_source === 'photo_pass_exact_trajectory'
      caption.textContent =
        (separate
          ? t('동일 궤적 별도 촬영', 'Matched capture')
          : !m.video
            ? t('원본 근접 촬영', 'Close capture')
            : t('영상 프레임', 'Video frame')) +
        ' · ' +
        fmt(f.t, 3, ' s') +
        (Math.abs(f.t - s) > 0.001 ? t(' (인접 시점)', ' (nearest)') : '')
      const settled = separate && f.t === 2 && pair[i].xy_2s_mm < 140
      photo.style.objectFit = settled ? 'cover' : 'contain'
      photo.style.transform = m.video
        ? f.t >= 0.45
          ? 'scale(1.45)'
          : 'none'
        : settled
          ? 'scale(1.25)'
          : 'none'
      photo.style.transformOrigin = 'center'
    }
    area.title = caption.textContent
  }
  function update(at) {
    const s = (chart.time = Math.min(end, Math.max(0, Math.round(at * 500) / 500)))
    $('stamp').textContent = fmt(s, 3, ' s')
    $('range').value = s
    $('guide').setAttribute('d', `M${x(s)} 8V${y(0)}`)
    media.forEach((m, i) => {
      const v = nearest(m.points, s)[chart.metric]
      $('dot' + i).setAttribute('cx', x(s))
      $('dot' + i).setAttribute('cy', y(v))
      $('val' + i).textContent = (i ? 'B  ' : 'A  ') + fmt(v, 2, chart.metric === 1 ? '°' : ' mm')
      show(m, i, s)
    })
  }
  function stop() {
    cancelAnimationFrame(raf)
    raf = 0
    $('play').innerHTML = play
    $('play').setAttribute('aria-label', t('0.5배 재생', 'Play at half speed'))
  }
  stop()
  function seek(s) {
    stop()
    update(s)
  }
  $('play').onclick = () => {
    if (raf) return stop()
    const start = performance.now(),
      base = chart.time >= end ? 0 : chart.time
    $('play').innerHTML = pause
    $('play').setAttribute('aria-label', t('정지', 'Pause'))
    function frame(now) {
      update(base + (now - start) / 2000)
      if (chart.time < end) raf = requestAnimationFrame(frame)
      else stop()
    }
    raf = requestAnimationFrame(frame)
  }
  $('range').oninput = (e) => seek(+e.target.value)
  $('start').onclick = () => seek(0)
  $('two').onclick = () => seek(2)
  $('contact').onclick = () => seek(pair[1].contact_s)
  $('peak').onclick = () => seek(pair[1].peak_s)
  $('tilt').onclick = () => {
    chart.metric = 1
    draw()
  }
  $('height').onclick = () => {
    chart.metric = 2
    draw()
  }
  for (let i = 0; i < 2; i++)
    if ($('fit' + i)) $('fit' + i).onclick = () => $('stage' + i).classList.toggle('fit')
  svg.onpointerdown = (e) => {
    svg.setPointerCapture(e.pointerId)
    seek(((e.clientX - svg.getBoundingClientRect().left - 42) / width()) * end)
  }
  svg.onpointermove = (e) => {
    if (svg.hasPointerCapture(e.pointerId))
      seek(((e.clientX - svg.getBoundingClientRect().left - 42) / width()) * end)
  }
  if (video) {
    video.onloadedmetadata = () => update(chart.time)
    video.onerror = () => {
      failed = true
      update(chart.time)
    }
  }
  const watcher = new ResizeObserver(draw)
  watcher.observe(svg)
  draw()
  return () => {
    watcher.disconnect()
    cancelAnimationFrame(raf)
    if (video) video.onerror = video.onloadedmetadata = null
  }
}
