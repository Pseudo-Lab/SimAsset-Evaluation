export const groups = ['native', 'r0', 'f1', 'f1r0']
export const key = (group, seed, repeat) => [group, seed, repeat].join('-')
export function runMap(data) {
  const result = new Map()
  for (const row of data.runs) {
    const id = key(row.group, row.seed, row.repeat)
    if (result.has(id)) throw Error('Duplicate run ' + id)
    result.set(id, row)
  }
  return result
}
export function nearest(rows, t, getTime = (row) => row[0]) {
  if (!rows?.length) return null
  let low = 0,
    high = rows.length - 1
  while (high > low) {
    const mid = (high + low) >> 1
    if (getTime(rows[mid]) < t) low = mid + 1
    else high = mid
  }
  if (low && t - getTime(rows[low - 1]) <= getTime(rows[low]) - t) low--
  return rows[low]
}
export function fmt(n, digits = 2, unit = '') {
  if (!Number.isFinite(n)) return '–'
  return n.toFixed(digits) + unit
}
export const side = (value) => (Number.isFinite(value) ? value > 45 : null)
export function changes(row) {
  const a = side(row.original_deg),
    b = side(row.second_deg)
  return a == null || b == null ? null : a !== b
}
export function validateTimeline(media, row) {
  if (
    row.group !== media.group ||
    row.seed !== media.seed ||
    row.repeat !== media.repeat ||
    !row.evidence.some((file) => file.sha256 === media.csv_sha256)
  )
    throw Error('Evidence mismatch ' + row.run_key)
  const snapshot = nearest(media.points, 2)
  if (
    !snapshot ||
    snapshot[0] !== 2 ||
    [row.tilt_2s_deg, row.z_2s_mm].some(
      (n, i) =>
        !Number.isFinite(n) ||
        !Number.isFinite(snapshot[i + 1]) ||
        Math.abs(n - snapshot[i + 1]) > 0.001,
    )
  )
    throw Error('Timeline mismatch ' + row.run_key)
}
export function seeds(map, group, repeat) {
  return Array.from({ length: 10 }, (_, i) => side(map.get(key(group, i, repeat))?.tilt_2s_deg))
}
export function qualityFilter(assets, scope, term) {
  const q = term.trim().toLowerCase()
  return assets.filter(
    (a) =>
      (!scope ||
        (scope === 'candidate'
          ? a.proposed_for_production
          : scope === a.comparison_scope || a.quality_flags?.includes(scope))) &&
      [a.short_id, a.asset_id, a.mujoco_result_asset, a.name].some((x) => x?.toLowerCase().includes(q)),
  )
}

export function comparisonKeys(group, seed, pass) {
  // Change one axis at a time: engine, material, or order.
  const reference = pass === 2 ? group : group === 'native' ? 'mj' : 'native'
  return [key(reference, seed, 1), key(group, seed, pass)]
}
