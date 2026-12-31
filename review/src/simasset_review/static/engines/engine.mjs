import {
  comparisonKeys,
  runMap,
  groups,
  fmt,
  seeds,
  changes,
  qualityFilter,
  validateTimeline,
} from './model.mjs'
import { mount } from './timeline.mjs'

import { cohortPage, matchesAsset, resolveView } from './catalog.mjs'

const integrated = !!document.querySelector('[data-workspace="engines"]')
const cohorts = {}
const filters = { same: {}, adjusted: {} }
let catalog, registeredName
const $ = (id) => document.getElementById(id)
const page = $('page')
let en = false
if (!integrated) en = localStorage.getItem('engine-lang') === 'en'
const t = (ko, english) => (en ? english : ko)
const esc = (s) =>
  String(s ?? '–')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
const opt = (v, text, selected) =>
  `<option value="${v}" ${selected === v ? 'selected' : ''}>${text}</option>`
const row = (...cells) => `<tr>${cells.map((x) => `<td>${x}</td>`).join('')}</tr>`
const table = (heads, body) =>
  `<table><thead><tr>${heads.map((x) => `<th scope="col">${x}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table>`
const action = (id, label, text, cls = '') =>
  `<button id="${id}" class="${cls}" title="${label}" aria-label="${label}">${text}</button>`
const icon = (d) =>
  `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${d}"/></svg>`
const options = () => [
  t('원본', 'Original'),
  t('반발 0', 'Restitution 0'),
  t('마찰 1', 'Friction 1'),
  t('마찰 1 + 반발 0', 'Friction 1 + rebound 0'),
]
const groupText = (g) => options()[groups.indexOf(g)]
const title = () => [
  integrated ? t('D00048 · 낙하 영상', 'D00048 · Drop video') : t('엔진 비교', 'Engine comparison'),
  t('에셋 품질', 'Asset quality'),
  t('반복 실행', 'Repeat runs'),
  t('시작 일치', 'Matched start'),
  t('시작 위치 조정', 'Adjusted start'),
]
const views = ['compare', 'quality', 'repeat']
if (integrated) views.push('same', 'adjusted')
let data,
  inventory,
  runs,
  view,
  dispose,
  request = 0
let g = 'native',
  seed = 0,
  pass = 1,
  scope = '',
  term = '',
  onlyChanged = true
const chart = { time: 2, metric: 1 }
// Only immutable, public engine exports live here. Retry failed or evicted reads.
const requests = new Map()
function read(path) {
  if (requests.has(path)) return requests.get(path)
  if (requests.size >= 16) requests.delete(requests.keys().next().value)
  const job = readExport(path).catch(err => {
    if (requests.get(path) === job) requests.delete(path)
    throw err
  })
  requests.set(path, job)
  return job
}
async function readExport(path) {
  const response = await fetch(path)
  if (!response.ok) throw Error(path + ' · ' + response.status)
  return response.json()
}
const fail = (e) => {
  page.innerHTML = `<p class="error" role="alert">${t('자료를 열지 못했습니다.', 'Could not load data.')} ${esc(e.message)}</p>`
}
function modal(title, body) {
  $('content').innerHTML =
    `<div class="between"><h2>${title}</h2>${action('close', t('닫기', 'Close'), icon('M6 6l12 12M6 18L18 6'))}</div>${body}`
  $('close').onclick = () => $('detail').close()
  $('detail').showModal()
}
function route(v, reset = true) {
  const q = new URLSearchParams(location.search)
  if (v !== view) q.delete('asset')
  for (const [key, value] of Object.entries({ view: v, group: g, seed, pass })) q.set(key, value)
  history.replaceState(null, '', '?' + q)
  if (reset) chart.time = 2
  render().catch(fail)
}
function renderTheme() {
  const light = localStorage.getItem('engine-theme') === 'light'
  document.documentElement.dataset.theme = light ? 'light' : 'dark'
  $('theme').title = light ? t('다크 테마', 'Dark theme') : t('라이트 테마', 'Light theme')
  $('theme').setAttribute('aria-label', $('theme').title)
  $('theme').innerHTML = icon(
    light
      ? 'M20 14A9 9 0 0 1 10 3a9 9 0 1 0 10 11'
      : 'M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 1v2m0 18v2M1 12h2m18 0h2M4 4l1.5 1.5m13 13L20 20M4 20l1.5-1.5m13-13L20 4',
  )
}
async function render() {
  const seq = ++request
  dispose?.()
  const params = new URLSearchParams(location.search)
  const asset = params.get('asset')
  const requested = views.includes(params.get('view')) ? params.get('view') : ''
  view = integrated ? resolveView(requested, asset, cohorts, inventory) : requested || 'compare'
  if (integrated) {
    const link = document.querySelector('.app-header nav a[href^="/catalog"]')
    const focus = view === 'compare' || view === 'repeat' ? (asset ?? 'D00048') : asset
    const name = focus && inventory?.assets.find((r) => matchesAsset(r, focus))?.mujoco_result_asset
    if (link) link.href = name || focus ? '/catalog?source=' + encodeURIComponent(name || focus) : '/catalog'
  }
  if (view !== 'compare') document.body.classList.remove('focus')
  g = groups.includes(params.get('group')) ? params.get('group') : 'native'
  seed = /^[0-9]$/.test(params.get('seed')) ? Number(params.get('seed')) : 0
  pass = params.get('pass') === '2' ? 2 : 1
  document.documentElement.lang = en ? 'en' : 'ko'
  document.title = (title()[views.indexOf(view)] || t('엔진 비교', 'Engine comparison')) + ' | SimAsset'
  $('nav').innerHTML = (integrated ? ['compare','same','adjusted','repeat','quality'] : views)
    .map(
      (v) =>
        `<button data-tab="${v}" ${v === view ? 'aria-current="page"' : ''}>${title()[views.indexOf(v)]}${cohorts[v] ? ' · ' + cohorts[v].length : ''}</button>`,
    )
    .join('')
  $('nav').onclick = (e) => {
    if (e.target.dataset.tab === 'compare') {
      g = 'native'
      pass = 1
    }
    if (e.target.dataset.tab) {
      if (e.target.dataset.tab !== view) {
        scope = term = ''
        if (filters[e.target.dataset.tab]) filters[e.target.dataset.tab] = {}
      }
      route(e.target.dataset.tab)
    }
  }
  const isCohort = view === 'same' || view === 'adjusted'
  const link = $('export')
  link.textContent = isCohort ? t('집단 전체 JSON ↓', 'Full cohort JSON ↓') : t('자료 내려받기', 'Download data')
  link.href = isCohort ? view + '.json' : view === 'quality' ? 'assets.json' : 'runs.json'
  if (integrated) {
    link.hidden = true
    const state = isCohort ? catalog.cohorts[view] : catalog.snapshot
    const unavailable = (message) => {
      page.innerHTML = `<div class="sheet" role="status"><h1>${message}</h1>
        ${asset !== null ? `<p>${esc(asset)}</p>` : ''}
        <a class="link" href="/engines/">${t('엔진 비교 처음으로', 'Engine comparison home')} ↗</a></div>`
    }
    if (view === 'unknown') return unavailable(t('해당 에셋의 비교 자료가 없습니다.', 'No comparison for this asset.'))
    if (state !== 'ready') return unavailable(state === 'invalid'
      ? t('비교 자료를 검증하지 못했습니다.', 'Comparison data failed validation.')
      : t('비교 자료가 연결되지 않았습니다.', 'Comparison data is not configured.'))
    if (isCohort) {
      link.hidden = false
      const key = view
      const group = await read(key + '.json')
      if (seq !== request) return
      cohorts[key] = group
      return cohortPage({ page, cohorts, view, asset, t, esc, table, row, fmt, inventory,
        filters: filters[view], name: (id) => en ? '' : registeredName(id) })
    }
    if (asset !== null && !inventory.assets.some((r) => matchesAsset(r,asset) &&
        (view === 'quality' || r.short_id === 'D00048')))
      return unavailable(t('이 화면에 해당 에셋의 자료가 없습니다.', 'No data for this asset in this view.'))
    link.hidden = false
  } else {
    $('language').textContent = en ? 'EN ⌄' : 'KO ⌄'
    $('language').title = en ? '한국어' : 'English'
    renderTheme()
  }
  if (view === 'quality') {
    const full = await read('assets.json')
    if (seq !== request) return
    inventory = full
    return quality(integrated ? asset : null)
  }
  if (!data) {
    const source = await read('runs.json')
    if (seq !== request) return
    data = source
    runs = runMap(data)
  }
  if (view === 'repeat') return repeats()
  const ids = comparisonKeys(g, seed, pass)
  const pair = ids.map((id) => runs.get(id))
  const media = await Promise.all(ids.map((id) => read('media/' + id + '.json')))
  if (seq !== request) return
  media.forEach((m, i) => validateTimeline(m, pair[i]))
  compare(pair, media)
}
function seedRow(label, group, rep, color) {
  const values = seeds(runs, group, rep)
  return `<div class="seeds" style="--series:var(--${color})"><b>${label}</b>${values
    .map((v, i) => {
      const text = `${label} · ${t('시드', 'Seed')} ${i} · ${v === null ? '–' : v ? '> 45°' : '≤ 45°'}`
      return `<button data-seed="${i}" title="${text}" aria-label="${text}" class="${v ? 'hit ' : ''}${i === seed ? 'active' : ''}">${i}</button>`
    })
    .join(
      '',
    )}<span>${values.filter(Boolean).length} / ${values.filter((v) => v !== null).length}</span></div>`
}
function compare(pair, media) {
  const [a, b] = pair
  const engines = a.group === 'mj'
  const left = engines ? 'MuJoCo' : pass === 2 ? t('기본 순서', 'Original order') : t('원본', 'Original')
  const right = engines ? 'Isaac' : pass === 2 ? t('순서 변경', 'Reordered') : t('변경 물성', 'Modified')
  const hint = engines
    ? t('두 엔진의 마찰과 접촉 계산 방식이 다릅니다.', 'Friction and contact models differ.')
    : pass === 2
      ? t(
          '물성과 시드는 같고 실행 순서와 촬영 방식이 다릅니다.',
          'Same material and seed. Order and recording setup differ.',
        )
      : t(
          '같은 시드에서 Isaac Sim의 원본과 변경 물성을 비교합니다.',
          'Isaac Sim original and modified materials, same seed.',
        )
  const diffs = data.repeat_pairs.filter(changes).length
  const focus = document.body.classList.contains('focus')
  const metric = (label, k, d, unit) => row(label, ...pair.map((p) => fmt(p[k], d, unit)))
  const tableRows = [
    row(
      t('질량', 'Mass'),
      fmt(engines ? a.settings.asset.mass_kg : a.settings.measured_mass_kg, 2, ' kg'),
      fmt(b.settings.measured_mass_kg, 2, ' kg'),
    ),
    metric(t('첫 접촉', 'Contact'), 'contact_s', 3, ' s'),
    metric(t('접촉 후 최고점', 'Peak height'), 'peak_to_2s_mm', 2, ' mm'),
    metric(t('기울기', 'Tilt'), 'tilt_2s_deg', 2, '°'),
    metric(t('수평 이동', 'Travel'), 'xy_2s_mm', 2, ' mm'),
  ]
  const seedText = t('시드', 'Seed')
  page.innerHTML = `<div class="bar">
    ${action('prev', t('이전 시드', 'Previous seed'), icon('M15 5l-7 7 7 7') + '<span>' + t('이전', 'Prev') + '</span>')}
    <h1>${t('병 모양 용기', 'Bottle')}</h1><span class="small">D00048</span><span class="sep">/</span>
    <span>${t('낙하', 'Drop')} · 1 m</span>
    <select id="seed" aria-label="${seedText}">${Array.from({ length: 10 }, (_, i) => opt(i, seedText + ' ' + i, seed)).join('')}</select>
    ${action('next', t('다음 시드', 'Next seed'), '<span>' + t('다음', 'Next') + '</span>' + icon('M9 5l7 7-7 7'))}
    <select id="group" aria-label="Isaac Sim">${groups.map((id) => opt(id, 'B · ' + groupText(id), g)).join('')}</select>
    <select id="pass" aria-label="${t('실행 순서', 'Run order')}">${opt(1, t('기본 순서', 'First order'), pass)}${opt(2, t('순서 변경', 'Reordered'), pass)}</select>
    <button class="right" id="focus">${focus ? t('기본 보기', 'Default view') : t('회의 보기', 'Meeting view')} ${icon('M3 9V3h6m6 0h6v6M3 15v6h6m6 0h6v-6')}</button>
    </div><div class="workspace"><div class="evidence" id="evidence"></div><aside>
    <section><div class="between"><h2>${t('조건과 측정값', 'Conditions & metrics')}</h2><button class="small" id="zoom" aria-pressed="true">${icon('M16 16l5 5M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0M7 10.5h7M10.5 7v7')} ${t('2초 확대', '2 s detail')}</button></div>
    ${table([t('2초 기준', 'At 2 s'), 'A · ' + left, 'B · ' + right], tableRows.join(''))}
    <p class="note amber">${hint}</p>
    <button id="condition" class="link">${t('물성·실행 근거 보기', 'Materials & provenance')} ›</button>
    ${cohorts.same?.some((r) => r.ID === 'D00048') ? `<a class="archive" href="?view=same&asset=D00048">${t('시드 0의 다른 검사 · 영상은 집계 제외', 'Other seed 0 tests · video excluded')} ↗</a>` : ''}</section>
    <section><h2>${t('시드 10개 비교', 'Across 10 seeds')}</h2>
    ${seedRow('A', a.group, 1, 'green')}${seedRow('B', g, pass, 'amber')}
    <p class="note">${t('채워진 칸은 2초에 기울기가 45°를 넘은 경우입니다. 숫자를 누르면 해당 시드가 열립니다.', 'Filled cells mark tilt above 45° at 2 s. This describes posture, not a verdict.')}</p></section>
    <section><h2>${title()[2]}</h2>
    <p>${t(`Isaac Sim ${data.repeat_pairs.length}쌍 중 ${diffs}쌍에서 두 실행의 자세 분류가 달랐습니다.`, `Posture differed in ${diffs} of ${data.repeat_pairs.length} reordered Isaac Sim pairs.`)}</p>
    <button class="link" id="pairs">${t('달라진 시드 보기', 'See changed seeds')} ›</button></section></aside></div>`
  $('pairs').onclick = () => {
    onlyChanged = true
    route('repeat')
  }
  $('focus').onclick = () => {
    document.body.classList.toggle('focus')
    route('compare', false)
  }
  $('condition').onclick = () =>
    modal(
      t('비교 조건과 원본', 'Conditions and sources'),
      `<p>${engines ? t('시드별로 초기 자세를 맞추고 2 ms마다 기록했습니다. 두 엔진의 최저점 기준 낙하 높이는 1 m입니다. 공통 원본의 해시 일치는 확인되지 않았습니다.', 'Initial poses were aligned by seed for a 1 m drop at 2 ms intervals. Common origin hash not verified.') : hint}</p>
    <p>${engines ? t('A는 바닥 접촉 표시, B는 순접촉력 0.0001 N 초과를 첫 접촉으로 기록합니다. 최고점은 첫 접촉부터 2초까지의 질량중심 높이입니다.', 'A uses a floor flag and B a net contact force above 0.0001 N. Peak is the maximum centre of mass height from contact through 2 s.') : t('두 실행 모두 순접촉력이 0.0001 N을 초과한 순간부터 2초까지의 질량중심 최고점을 비교합니다.', 'Both use the peak centre of mass from contact above 0.0001 N through 2 s.')}</p>
    ${pair
      .map(
        (r, i) =>
          `<h3>${i ? 'B' : 'A'} · ${r.group === 'mj' ? 'MuJoCo' : 'Isaac Sim'} ${esc(r.engine_version)}</h3><table>${
            row(
              r.group !== 'mj'
                ? t('정지·동마찰·반발', 'Static / dynamic / restitution')
                : t('미끄럼·비틀림·구름', 'Sliding / torsion / rolling'),
              (r.group !== 'mj' ? r.settings.material : r.settings.asset.friction)
                .map((x) => +x.toFixed(5))
                .join(' / '),
            ) +
            row(
              t('충돌 형상', 'Colliders'),
              esc(r.group !== 'mj' ? r.settings.colliders : r.settings.asset.n_collision_geoms),
            ) +
            row(t('시작 기울기', 'Initial tilt'), fmt(r.initial_deg, 4, '°')) +
            row(t('실행 ID', 'Run ID'), esc(r.source_run_id)) +
            row(t('에셋 SHA-256', 'Asset SHA-256'), `<span class="hash">${esc(r.asset_sha256)}</span>`) +
            row(
              t('원본 시계열', 'Source series'),
              `<a class="link" download href="${esc(media[i].csv)}">CSV ↓</a>`,
            )
          }</table>`,
      )
      .join(
        '',
      )}<p class="note">${engines ? t('A에는 원래 반복 번호가 없습니다. B의 기본 순서 이미지는 시계열이 바이트 단위로 일치하는 별도 촬영본입니다.', 'A has no original repeat index. B first-order frames come from a separate capture with byte-identical trajectory data.') : t('기본 순서 장면은 원본과 시계열이 일치하는 별도 촬영본이며, 순서 변경 장면은 해당 실행에서 촬영했습니다.', 'First-order captures match the source trajectory. Reordered frames were captured during the run.')}</p>`,
    )
  $('group').onchange = (e) => {
    g = e.target.value
    route(view)
  }
  $('pass').onchange = (e) => {
    pass = +e.target.value
    route(view)
  }
  const change = (n) => {
    seed = (n + 10) % 10
    route(view)
  }
  $('seed').onchange = (e) => change(+e.target.value)
  $('prev').onclick = () => change(seed - 1)
  $('next').onclick = () => change(seed + 1)
  page.querySelectorAll('[data-seed]').forEach((btn) => (btn.onclick = () => change(+btn.dataset.seed)))
  dispose = mount({ pair, media, chart, t, icon })
}

function quality(asset = null) {
  const checks = {
    usd_unbound_physical_material: t('물리 재질 미연결', 'Unbound material'),
    usd_multiple_rigid_bodies: t('다중 강체', 'Multiple bodies'),
    reported_bbox_dimensions_differ: t('치수 차이', 'Size mismatch'),
    usd_unresolved_dependency: t('외관 참조 미해결', 'Unresolved visuals'),
  }
  const labels = {
    '': t('전체', 'All'),
    paired_mass_different: t('질량 차이', 'Mass differs'),
    paired_mass_agree_friction_unconfirmed: t(
      '질량 일치 · 마찰 미확인',
      'Mass matches · check friction',
    ),
    usd_only: t('USD 단독', 'USD only'),
    candidate: t('제작 후보', 'Proposed'),
    ...checks,
  }
  const outside = inventory.proposals
    .filter((p) => p.inventory_status === 'outside_inventory')
    .map((p) => p.short_id)
  const shortName = (a) =>
    a.short_id || a.asset_id.match(/^palatial_([0-9]+)/)?.[1] || a.asset_id.split('_')[0].toUpperCase()
  const assetName = (a) => {
    if (!en && registeredName) {
      const shared = registeredName(a.mujoco_result_asset || a.asset_id)
      if (shared) return shared
    }
    let name = a.name || a.asset_id
    if (a.short_id && name.startsWith(a.short_id)) name = name.slice(a.short_id.length)
    if (en && !a.short_id && name.includes('(')) name = name.split('(')[1].replace(')', '')
    return name.replaceAll('_', ' ').trim()
  }
  const mass = (x) => (Number.isFinite(x) ? +x.toFixed(6) + ' kg' : '–')
  const {
    paired = 0, usd_only: only = 0, usd_stages_match_inventory: stages = 0,
    usd_hashes_match_csv_and_provenance: hashes = 0,
  } = inventory.summary
  page.innerHTML = `<div class="sheet"><h1>${t('에셋 품질', 'Asset quality')} · ${inventory.summary.assets}</h1>
    <p class="note">${t(
      `MuJoCo 대응 후보 ${paired}종 중 USD 구조가 일치한 에셋은 ${stages}종, 해시가 일치한 에셋은 ${hashes}종입니다. USD 단독 ${only}종은 목록에서만 확인했습니다. 빈 값은 미확인입니다.`,
      `Of ${paired} MuJoCo candidates, ${stages} have matching USD structures and ${hashes} have matching hashes. ${only} USD-only entries are catalogued only. Dashes indicate unknown values.`,
    )}</p>
    ${asset !== null ? `<a class="link" href="?view=quality">${esc(asset)} ×</a>` : ''}
    <div class="toolbar" id="filters">${Object.entries(labels)
      .map(
        ([id, name]) =>
          `<button data-id="${id}" aria-pressed="${id === scope}">${name} · ${qualityFilter(inventory.assets, id, '').length}</button>`,
      )
      .join('')}
    </div><div class="toolbar"><input id="search" type="search" placeholder="${t('이름 또는 ID 검색', 'Name or ID')}" aria-label="${t('에셋 검색', 'Find asset')}" value="${esc(term)}"></div>
    <p class="note" id="count"></p><div class="scroll" id="assets"></div></div>`
  function update() {
    const found = qualityFilter(inventory.assets, scope, '')
      .filter((a) => qualityFilter([a], '', term).length || assetName(a).includes(term.trim()))
      .filter((r) => asset === null || matchesAsset(r,asset))
    $('count').textContent = t(
      `검색 결과 ${found.length}종. 제작 후보 6종 중 이번 USD 목록에 없는 2종도 MuJoCo 기록이 있습니다. (${outside.join(', ')})`,
      `${found.length} results. ${outside.join(', ')} have MuJoCo runs but are outside this USD inventory.`,
    )
    $('assets').innerHTML = table(
      ['ID', t('에셋', 'Asset'), 'MJCF', 'USD', t('충돌 형상', 'Colliders'), t('검토 항목', 'Review')],
      found
        .map((a, i) =>
          row(
            `<button class="link" title="${esc(a.asset_id)}" data-i="${i}">${esc(shortName(a))}</button>`,
            esc(assetName(a)),
            mass(a.mjcf_mass_kg),
            mass(a.usd_kg),
            esc(a.colliders),
            checks[scope] || labels[a.comparison_scope],
          ),
        )
        .join(''),
    )
    $('assets')
      .querySelectorAll('[data-i]')
      .forEach(
        (btn) =>
          (btn.onclick = () => {
            const a = found[+btn.dataset.i]
            modal(
              esc(a.name || a.asset_id),
              `<p>${[labels[a.comparison_scope], ...a.quality_flags.map((flag) => checks[flag]).filter(Boolean)].join(' · ')}</p>
        <table>${
          row('USD', esc(a.asset_id)) +
          row('MuJoCo', esc(a.mujoco_result_asset)) +
          row(
            t('질량 (MJCF / USD)', 'Mass (MJCF / USD)'),
            mass(a.mjcf_mass_kg) + ' / ' + mass(a.usd_kg),
          ) +
          row(
            t('강체 / 충돌 형상', 'Bodies / colliders'),
            esc(a.bodies) + ' / ' + esc(a.colliders),
          ) +
          row(
            t('정지·동마찰·반발', 'Static / dynamic / restitution'),
            esc(a.static_dynamic_restitution?.map((x) => x.join(' / ')).join(' · ') || '–'),
          ) +
          row(
            t('미해결 참조 / 미연결 재질', 'Unresolved / unbound'),
            esc(a.unresolved) + ' / ' + esc(a.unbound),
          ) +
          row(t('결과 경로 수', 'Result paths'), esc(a.matched_paths)) +
          row('USD SHA-256', `<span class="hash">${esc(a.usd_sha256)}</span>`) +
          (a.usd_path ? row('USD file', esc(a.usd_path)) : '')
        }</table>
        ${a.short_id === 'D00048' ? `<p><button id="bottle" class="link">${t('낙하 비교 열기', 'Open drop comparison')} ›</button></p>` : ''}`,
            )
            if ($('bottle'))
              $('bottle').onclick = () => {
                $('detail').close()
                seed = 0
                g = 'native'
                pass = 1
                route('compare')
              }
          }),
      )
  }
  $('search').oninput = (e) => {
    term = e.target.value
    update()
  }
  $('filters')
    .querySelectorAll('button')
    .forEach(
      (b) =>
        (b.onclick = () => {
          scope = b.dataset.id
          quality(asset)
        }),
    )
  update()
}
function repeats() {
  const all = data.repeat_pairs
  const changed = all.filter(changes)
  const list = onlyChanged ? changed : all
  const heads = [
    t('물성', 'Materials'),
    t('시드', 'Seed'),
    t('기본 순서', 'Original order'),
    t('순서 변경', 'Reordered'),
    t('최고점 차이', 'Peak Δ'),
    t('수평 이동 차이', 'Travel Δ'),
    t('2초 자세', 'At 2 s'),
  ]
  page.innerHTML = `<div class="sheet"><h1>Isaac Sim · ${title()[2]}</h1>
    <p class="note">${t('같은 물성과 시드를 비교합니다. 촬영 방식도 달라 실행 순서의 영향만 분리할 수 없습니다. 순서 변경 열의 각도를 누르면 두 실행을 나란히 볼 수 있습니다. 차이는 순서를 바꾼 값에서 기본값을 뺀 결과입니다.', 'Material and seed match. Both order and recording setup changed. Select a reordered angle to see both runs. Deltas are reordered minus original.')}</p>
    <div class="toolbar"><button id="changed" aria-pressed="${onlyChanged}">${t('45° 경계가 바뀐 쌍', 'Crossed 45°')} · ${changed.length}</button>
    <button id="all" aria-pressed="${!onlyChanged}">${t('모든 쌍', 'All pairs')} · ${all.length}</button></div>
    <div class="scroll">${table(
      heads,
      list
        .map((p, i) =>
          row(
            groupText(p.group),
            p.seed,
            ...[p.original_deg, p.second_deg].map(
              (n, j) =>
                `<button class="link" data-index="${i}" data-pass="${j + 1}">${fmt(n, 3, '°')} ↗</button>`,
            ),
            fmt(p.peak_change_mm, 2, ' mm'),
            fmt(p.horizontal_change_mm, 2, ' mm'),
            changes(p) === null
              ? '–'
              : changes(p)
                ? `<span class="amber">${t('분류 다름', 'Changed')}</span>`
                : t('분류 같음', 'Same'),
          ),
        )
        .join(''),
    )}</div></div>`
  $('all').onclick = () => {
    onlyChanged = false
    repeats()
  }
  $('changed').onclick = () => {
    onlyChanged = true
    repeats()
  }
  page.querySelectorAll('[data-index]').forEach(
    (b) =>
      (b.onclick = () => {
        const record = list[+b.dataset.index]
        g = record.group
        seed = record.seed
        pass = +b.dataset.pass
        route('compare')
      }),
  )
}
if (integrated) {
  const [{ initializeLanguage }, ui] = await Promise.all([import('../i18n.mjs'), import('../meeting/ui.mjs')])
  registeredName = ui.registeredName
  initializeLanguage()
  en = document.documentElement.lang === 'en'
  window.addEventListener('simasset-language-change', () => {
    en = document.documentElement.lang === 'en'
    if ($('detail').open) $('detail').close()
    if (view) render().catch(fail)
  })
  $('refresh').onclick = () => location.reload()
} else {
  $('theme').onclick = () => {
    localStorage.setItem(
      'engine-theme',
      document.documentElement.dataset.theme === 'light' ? 'dark' : 'light',
    )
    renderTheme()
  }
  $('language').onclick = () => {
    en = !en
    localStorage.setItem('engine-lang', en ? 'en' : 'ko')
    route(view, false)
  }
}
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && !$('detail').open && document.body.classList.contains('focus'))
    $('focus').click()
})
try {
  if (integrated) {
    const index = JSON.parse($('engine-index').textContent)
    catalog = index.catalog
    Object.assign(cohorts, index.cohorts)
    if (catalog.snapshot === 'ready') inventory = {assets: index.assets}
  }
  await render()
} catch (err) {
  fail(err)
}
