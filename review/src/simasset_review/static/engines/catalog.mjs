// Treat full IDs as opaque. In particular, _sim and _sim_json are distinct.
export function matchesAsset(row, asset) {
  if (!asset) return false
  const code = row.ID || row.short_id || row.asset_id?.match(/^palatial_(\d+)-/)?.[1]
  return code === asset.toUpperCase() ||
    [row.asset, row.asset_id, row.mujoco_result_asset].includes(asset)
}

export function resolveView(requested, asset, cohorts, inventory) {
  if (requested) return requested
  if (asset === null) return inventory ? 'compare' : Object.keys(cohorts)[0] || 'compare'
  const item = inventory?.assets.find((row) => matchesAsset(row, asset))
  if (item?.short_id === 'D00048') return 'compare'
  return Object.keys(cohorts).find((key) => cohorts[key].some((r) => matchesAsset(r, asset))) ||
    (item ? 'quality' : 'unknown')
}

export function cohortPage({ page, cohorts, view, asset, t, esc, table, row, fmt, inventory, filters, name }) {
  const adjusted = view === 'adjusted'
  const other = adjusted ? 'same' : 'adjusted'
  const records = cohorts[view]
  const labels = {
    settle: t('가만히 두기', 'Settle'),
    base: t('기본 낙하', 'Drop'),
    tilt30: t('30° 낙하', '30° drop'),
    yaw90: t('빗면', 'Incline'),
  }
  const condition = (r) => r.test === 'settle' ? 'settle' : r.condition
  const status = (v) => v === 'ok'
    ? `<span class="mint">${t('안착', 'Settled')}</span>`
    : `<span class="amber">${t('미정지', 'Unsettled')}</span>`
  const subset = asset === null ? records : records.filter((r) => matchesAsset(r, asset))
  const title = adjusted ? t('시작 위치 조정', 'Adjusted start') : t('시작 일치', 'Matched start')
  const hint = adjusted
    ? t('Isaac Sim의 시작 위치를 조정한 실행입니다. 시작 일치 집계에서 제외합니다.',
        'Isaac Sim start positions were adjusted. These pairs are excluded from matched starts.')
    : t('시작 위치와 자세가 맞아도 물성과 접촉 계산은 다를 수 있습니다.',
        'Initial poses match. Materials and contact models may differ.')
  const otherRows = asset === null ? [] : cohorts[other]?.filter((r) => matchesAsset(r, asset))
  const otherLink = otherRows?.length
    ? `<a class="link" href="?view=${other}&asset=${encodeURIComponent(asset)}">${adjusted ? t('시작 일치', 'Matched start') : t('시작 위치 조정', 'Adjusted start')} · ${otherRows.length} ↗</a>` : ''
  page.innerHTML = `<div class="pair-grid">
    <section class="pair-list">
      <div class="between"><h1>${title} <span class="small">MuJoCo 4.0.1 × Isaac Sim 6.2.0 · ${t('시드', 'Seed')} 0</span></h1>
        <span id="totals" role="status"></span></div>
      <p class="note">${hint} ${t('안착 여부는 속도 기준으로 관측한 결과입니다.', 'Settling is a speed-based observation.')}</p>
      <div class="toolbar">
        ${asset === null ? `<input id="find" type="search" aria-label="${t('에셋 검색', 'Find asset')}" placeholder="${t('에셋 이름·ID 검색', 'Asset ID')}">` :
          `<a class="link" href="?view=${view}">${t('전체 보기', 'Show all')} ×</a><strong>${esc(asset)}</strong>${otherLink}`}
        <select id="scenario" aria-label="${t('검사', 'Test')}"><option value="">${t('모든 검사','All tests')}</option>
          ${Object.entries(labels).map(([k,v]) => `<option value="${k}">${v}</option>`).join('')}</select>
        <button id="changed-status" aria-pressed="false">${t('상태가 다른 쌍', 'Different status')}</button>
      </div>
      <div id="pairs-table" class="scroll"></div>
    </section>
    <aside id="pair-detail" aria-live="polite"></aside>
  </div>`
  const $ = (id) => document.getElementById(id)
  const detail = $('pair-detail')
  function selectPair(r) {
    const catalogLink = document.querySelector('.app-header nav a[href^="/catalog"]')
    if (catalogLink) catalogLink.href = r?.asset ? '/catalog?source=' + encodeURIComponent(r.asset) : '/catalog'
    if (!r) {
      detail.innerHTML = ''
      return
    }
    const metric = (name, key, digits, unit) => row(name,
      ...['mj', 'isaac'].map((engine) => fmt(r[engine + '_' + key], digits, unit)))
    const headers = [t('측정값', 'Metric'), 'MuJoCo', 'Isaac Sim']
    const seconds = [1, 2].map((s) => row(s + ' s', fmt(r['com_gap_' + s + 's_mm'], 3, ' mm'),
      fmt(r['rotation_gap_' + s + 's_deg'], 3, '°'))).join('')
    const axis = r.test === 'incline' ? t('경사면 법선', 'Ramp normal') : t('세계 Z', 'World Z')
    const movement = adjusted
      ? `<p class="note amber">${axis} · ${t('Isaac 이동', 'Isaac shift')} ${fmt(r.moved_mm, 3, ' mm')}<br>
        ${t('조정 전 가상 간격', 'Virtual gap before adjustment')} ${fmt(r.com_matched_gap_mm, 3, ' mm')} →
        ${t('목표', 'Target')} ${fmt(r.want_gap_mm, 3, ' mm')}</p>` : ''
    const incline = r.test === 'incline' ? t(' · 경사 45° · 방향 90°', ' · 45° ramp · 90° yaw') : ''
    const extra = r.test === 'drop'
      ? metric(t('수평 이동', 'Travel'), 'slide_mm', 3, ' mm') +
        metric(t('첫 접촉', 'Contact'), 'first_contact_s', 3, ' s') +
        metric(t('접촉 후 높이 차', 'Rise'), 'bounce_height_mm', 3, ' mm')
      : r.test === 'incline'
        ? metric(t('이동 거리', 'Runout'), 'runout_mm', 3, ' mm') +
          metric(t('옆 이동', 'Lateral drift'), 'lateral_drift_mm', 3, ' mm')
        : metric(t('수평 이동', 'Travel'), 'horizontal_disp_mm', 3, ' mm')
    const quality = inventory?.assets.find((a) => matchesAsset(a, r.asset))
    detail.innerHTML = `<section><h2>${esc(name(r.asset) || r.ID)} · ${labels[condition(r)]}${incline}</h2>
      <p class="small">${r.ID} · ${r.asset}</p>${movement}
      ${table(headers, row(t('상태', 'Status'), status(r.mj_status), status(r.isaac_status)) +
        metric(t('질량', 'Mass'), 'mass_kg', 6, ' kg') +
        metric(t('안착 시각', 'Settled at'), 'settle_time_s', 3, ' s') +
        metric(t('기록 종료', 'End'), 'end_s', 3, ' s') +
        extra)}
      </section><section><h2>${t('같은 시각의 차이', 'At the same time')}</h2>
      ${table([t('시각', 'Time'), t('질량중심 거리', 'COM distance'), t('회전 차이', 'Rotation gap')], seconds)}
      <p class="note">${t('두 기록에 모두 있는 시점만 비교합니다. – 표시는 측정값이 없는 항목입니다.', 'Only shared timestamps are compared. A dash means unavailable.')}</p>
      <details><summary>${t('좌표와 원본 근거', 'Coordinates & sources')}</summary>
      <p class="note">${t('질량 차이는 MuJoCo를 기준으로 계산한 Isaac Sim의 증감률입니다.', 'Mass change is relative to MuJoCo.')}</p>
      ${table(headers, [1,2].flatMap((s) => ['x','y','z'].map((a) =>
        metric(s + ' s · ' + a.toUpperCase(), a + '_' + s + 's_mm', 3, ' mm'))).join(''))}
      ${['MuJoCo','Isaac Sim'].map((name,i) => `<h3>${name} · ${t('실행 ID', 'Run ID')}</h3>
        <p class="hash">${i ? r.isaac_uuid : r.mj_uuid}</p>
        <p class="note">${i ? 'USD' : 'MJCF'} SHA-256</p><p class="hash">${i ? r.usd_sha256 : r.mj_asset_sha256}</p>`).join('')}
      </details>
      ${quality ? `<a class="link" href="?view=quality&asset=${r.asset}">${t('에셋 품질', 'Asset quality')} ↗</a>` : ''}
      ${r.ID === 'D00048' && inventory ? `<a class="link" href="?view=compare&asset=D00048">${t('이전 기본 낙하 영상 · 집계 제외', 'Earlier drop video · separate sample')} ↗</a>` : ''}
      </section>`
  }
  function update() {
    const q = $('find')?.value.toLowerCase().trim() || ''
    const test = $('scenario').value
    const changed = $('changed-status').getAttribute('aria-pressed') === 'true'
    Object.assign(filters, { q, test, changed })
    const found = subset.filter((r) => (!test || test === condition(r)) &&
      (!changed || r.mj_status !== r.isaac_status) &&
      [r.ID, r.asset, name(r.asset) || ''].some((id) => id.toLowerCase().includes(q)))
    const both = found.filter((r) => r.mj_status === 'ok' && r.isaac_status === 'ok').length
    $('totals').textContent = t(`검색 ${found.length}쌍 · 양쪽 안착 ${both}쌍`, `${found.length} pairs · ${both} both settled`)
    const columns = [t('에셋','Asset'), t('검사','Test'), 'MuJoCo', 'Isaac Sim',
      t('질량 차이','Mass Δ'), t('2초 거리','2 s COM gap'), t('2초 회전 차이','2 s rotation')]
    if (adjusted) columns.splice(2, 0, t('위치 조정', 'Shift'))
    const grid = $('pairs-table')
    grid.innerHTML = found.length ? table(columns, found.map((r,i) => row(
      `<button type="button" data-index="${i}" title="${r.asset}">${r.ID} <span class="small">${esc(name(r.asset) || "")}</span></button>`,
      labels[condition(r)], ...(adjusted ? [fmt(r.moved_mm,2,' mm')] : []),
      status(r.mj_status), status(r.isaac_status), fmt(Math.abs(r.mass_delta_pct) < 0.005 && r.mass_delta_pct !== null ? 0 : r.mass_delta_pct,2,'%'),
      fmt(r.com_gap_2s_mm,2,' mm'), fmt(r.rotation_gap_2s_deg,2,'°'))).join(''))
      : `<p class="note">${t('해당 조건에 맞는 비교 자료가 없습니다.', 'No matching pairs.')}</p>`
    grid.scrollTop = 0
    const rows = grid.querySelectorAll('tbody tr')
    const select = (i) => {
      rows.forEach((tr,j) => tr.querySelector('button').setAttribute('aria-pressed', String(i === j)))
      filters.selected = found[i]
      selectPair(found[i])
    }
    rows.forEach((tr,i) => { tr.onclick = () => select(i) })
    select(Math.max(0, found.indexOf(filters.selected)))
    grid.scrollTop = filters.scrollTop || 0
    grid.onscroll = () => { filters.scrollTop = grid.scrollTop }
  }
  if ($('find')) {
    $('find').value = filters.q || ''
    $('find').oninput = update
  }
  $('scenario').value = filters.test || ''
  $('changed-status').setAttribute('aria-pressed', String(!!filters.changed))
  $('scenario').onchange = update
  $('changed-status').onclick = (e) => {
    const btn = e.currentTarget
    btn.setAttribute('aria-pressed', String(btn.getAttribute('aria-pressed') !== 'true'))
    update()
  }
  update()
}
