import { softFields } from '../extra-review.mjs';

// A chart is accepted only after matching the detail to a run in the frozen manifest.
const specs = {
  pick: [
    ['success', '파지 결과'],
    ['fail_code', '실패 코드'],
    ['fail_phase', '실패 단계'],
  ],
  probe: [['probe_depth_ratio', '홈 깊이 비율']],
  drop: [
    ['bounce_height_mm', '반발 높이'],
    ['toppled', '전도'],
  ],
  settle: [
    ['jitter', '지터'],
    ['settle_class', '정지 분류'],
  ],
  incline: [
    ['mode_match', '모드 일치'],
    ['mu_k_eff', '유효 동마찰계수'],
  ],
  spin: [['axis_dev_final_deg', '최종 축 편차']],
};
const columns = {
  soft: ['t', ...Object.keys(softFields)],
  pick: ['t', 'grip_z_mm', 'pad_contacts', 'pad_pen_mm'],
  probe: ['t', 'depth_mm', 'ball_z_mm'],
  asset: ['t', 'z', 'max_pen'],
};
const expected = {
  ...Object.fromEntries(Object.entries(softFields).map(([key, field]) => [key, field.unit])),
  t: 's',
  grip_z_mm: 'mm',
  pad_contacts: 'count',
  pad_pen_mm: 'mm',
  depth_mm: 'mm',
  ball_z_mm: 'mm',
  z: 'mm',
  max_pen: 'mm',
};
const assert = (ok) => {
  if (!ok) throw Error('changed');
};
export function chartData(channel, series) {
  const keys = columns[channel];
  assert(keys && keys.every((k) => series.units[k] === expected[k]) && Array.isArray(series.points));
  if (!series.points.length) return null;
  const values = series.points.map((row) => keys.map((k) => row[k]));
  assert(
    values.every(
      (v, i) =>
        Number.isFinite(v[0]) &&
        v[0] >= 0 &&
        (!i || v[0] >= values[i - 1][0]) &&
        v.every((q) => q === null || Number.isFinite(q))
    )
  );
  return { columns: keys, values, units: keys.map((k) => series.units[k]) };
}

const hasMillimeters = (chart, column) =>
  chart?.columns?.[0] === 't' &&
  chart.units?.[0] === 's' &&
  chart.units[chart.columns.indexOf(column)] === 'mm';

export function mergePickHeights(pick, asset) {
  if (!hasMillimeters(asset, 'z')) return pick;
  if (!pick) return asset;
  // A valid pick bundle records the same samples in both CSVs.
  if (
    !hasMillimeters(pick, 'grip_z_mm') ||
    pick.values.length !== asset.values.length ||
    !pick.values.every((row, i) => row[0] === asset.values[i][0])
  ) {
    return pick;
  }

  const z = asset.columns.indexOf('z');
  const afterGrip = pick.columns.indexOf('grip_z_mm') + 1;
  const insertHeight = (row, height) => [...row.slice(0, afterGrip), height, ...row.slice(afterGrip)];
  return {
    columns: insertHeight(pick.columns, 'z'),
    units: insertHeight(pick.units, 'mm'),
    values: pick.values.map((row, i) => insertHeight(row, asset.values[i][z])),
  };
}

export function heightDifference(a, b, index) {
  const first = a?.[index];
  const second = b?.[index];
  return Number.isFinite(first) && Number.isFinite(second) ? second - first : null;
}

export function tracePath(rows, index, x, y) {
  let path = '';
  let linked = false;
  for (const [i, row] of rows.entries()) {
    if (!Number.isFinite(row[index])) {
      linked = false;
      continue;
    }
    path += (linked ? 'L' : 'M') + x(row[0]).toFixed(2) + ' ' + y(row[index]).toFixed(2);
    if (!linked && !Number.isFinite(rows[i + 1]?.[index])) path += 'h0';
    linked = true;
  }
  return path;
}

export function displayMetrics(kind, metrics) {
  const out = [];
  for (const [key, title] of specs[kind] ?? []) {
    const m = metrics.find((v) => v.metric_name === key);
    if (!m && ['fail_code', 'fail_phase'].includes(key)) continue;
    let value = null,
      unit = '';
    if (m?.valid) {
      if (Number.isFinite(m.metric_value)) {
        const scale = {
          m: [1000, 'mm'],
          'm/s': [1000, 'mm/s'],
          rad: [180 / Math.PI, '°'],
          bool: [1, ''],
          1: m.raw_unit === '%' ? [100, '%'] : [1, ''],
        };
        const [k, u] = scale[m.unit] || [1, m.unit];
        value = Number((m.metric_value * k).toPrecision(7));
        unit = u;
      } else if (typeof m.metric_text === 'string' && m.metric_text.trim()) value = m.metric_text;
    }
    out.push({ key, title, value, unit });
  }
  return out;
}
