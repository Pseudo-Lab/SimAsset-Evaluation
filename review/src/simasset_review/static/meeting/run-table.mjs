import { metrics } from '../cases/labels.mjs';
import { conditionLabel } from '../view-model.mjs';
import { t } from '../i18n.mjs';
import { summarize } from './cohort.mjs';
import { esc } from './ui.mjs';

const words = (ko, en) => (globalThis.document?.documentElement.lang === 'en' ? en : ko);
const keys = {
  pick: [
    'lift_slip_mm',
    'grasp_height_mm',
    'required_mu',
    'grasp_width_mm',
    'gripper_max_open_mm',
    'pads_in_contact',
    'grip_pen_mm',
    'transport_slip_mm',
    'place_err_mm',
  ],
  drop: [
    'peak_pen',
    'rest_pen',
    'bounce_height_mm',
    'slide_mm',
    'tilt_final_deg',
    'first_contact_s',
    'n_impacts',
  ],
  settle: ['jitter', 'drift', 'settle_time_s', 'amplitude', 'peak_pen', 'rest_pen', 'horizontal_disp_mm'],
  probe: [
    'probe_depth_ratio',
    'probe_floor_gap',
    'probe_depth',
    'probe_max_depth',
    'asset_moved',
    'peak_pen',
  ],
  incline: ['mu_k_eff', 'travel_m', 'runout_mm', 'slip_ratio', 'mu_applied', 'max_lift_mm', 'peak_pen'],
  spin: [
    'axis_dev_max_deg',
    'axis_dev_final_deg',
    'decl_vs_geom_axis_deg',
    'com_offset_mm',
    'omega_rev_s',
    'momentum_drift_pct',
    't_dev_10deg_s',
  ],
};
const outcomes = {
  pick: 'success',
  drop: 'toppled',
  probe: 'probe_pass',
  incline: 'mode_match',
  spin: 'expected_stable',
};
const names = {
  ...metrics,
  success: ['파지 성공', 'Grasp success'],
  grasp_height_mm: ['파지 높이', 'Grasp height'],
  grasp_width_mm: ['파지 폭', 'Grasp width'],
  gripper_max_open_mm: ['최대 벌림', 'Maximum opening'],
  pads_in_contact: ['접촉 패드 수', 'Pads touching'],
  grip_pen_mm: ['파지 관통', 'Grip penetration'],
  transport_slip_mm: ['운반 미끄러짐', 'Transport slip'],
  place_err_mm: ['놓기 오차', 'Placement error'],
  bounce_height_mm: ['반발 높이', 'Bounce height'],
  slide_mm: ['미끄러진 거리', 'Slide distance'],
  tilt_final_deg: ['최종 기울기', 'Final tilt'],
  first_contact_s: ['첫 접촉', 'First contact'],
  n_impacts: ['충돌 횟수', 'Impacts'],
  drift: ['이동 속도', 'Drift'],
  settle_time_s: ['정지 시간', 'Settling time'],
  amplitude: ['진폭', 'Amplitude'],
  horizontal_disp_mm: ['수평 이동', 'Horizontal displacement'],
  probe_floor_gap: ['바닥 간격', 'Floor gap'],
  probe_depth: ['홈 깊이', 'Probe depth'],
  probe_max_depth: ['최대 깊이', 'Maximum depth'],
  asset_moved: ['에셋 이동', 'Asset movement'],
  travel_m: ['이동 거리', 'Travel'],
  runout_mm: ['바닥 이동 거리', 'Runout'],
  slip_ratio: ['미끄럼 비율', 'Slip ratio'],
  mu_applied: ['적용 마찰계수', 'Applied friction'],
  max_lift_mm: ['들뜸', 'Lift'],
  decl_vs_geom_axis_deg: ['선언 축과 형상 축 편차', 'Declared vs geometric axis'],
  com_offset_mm: ['질량중심 편차', 'Center of mass offset'],
  omega_rev_s: ['회전 속도', 'Rotation speed'],
  momentum_drift_pct: ['운동량 변화', 'Momentum drift'],
  t_dev_10deg_s: ['축 편차 10° 도달 시간', 'Time to 10° deviation'],
};
const phases = {
  precheck: ['사전 검사', 'Precheck'],
  approach: ['접근', 'Approach'],
  close: ['닫기', 'Close'],
  lift: ['들기', 'Lift'],
  transport: ['운반', 'Transport'],
  place: ['놓기', 'Place'],
};
const missing = {
  skipped: ['대상 제외', 'Skipped'],
  error: ['실행 오류', 'Error'],
  missing: ['미산출', 'Unavailable'],
  invalid: ['유효하지 않음', 'Invalid'],
  unit_mismatch: ['단위 불일치', 'Unit mismatch'],
  ambiguous: ['중복', 'Ambiguous'],
};
const selected = new Map();
const label = (key) => (names[key] ? words(...names[key]) : key);

// Keep two decimal places for presentation, with significant digits for small nonzero values.
const rounded = new Intl.NumberFormat('en-US', { maximumFractionDigits: 2, useGrouping: false });
export function measure(value, unit) {
  if (!Number.isFinite(value)) return words(...missing.missing);
  const number =
    value !== 0 && Math.abs(value) < 0.01 ? String(+value.toPrecision(3)) : rounded.format(value);
  return number + (unit && !['bool', '1', '-'].includes(unit) ? ' ' + unit : '');
}

export function repetition(data, key) {
  const unit = data?.metrics?.find((m) => m.metric_name === key)?.unit;
  const phases = new Map();
  let count = 0,
    yes = 0;
  for (const row of data?.seeds ?? []) {
    const cell = row.metrics?.[key];
    if (cell?.status !== 'ok' || ![0, 1].includes(cell.value) || (unit != null && cell.unit !== unit))
      continue;
    count++;
    yes += cell.value;
    if (cell.value === 0 && row.fail_phase) {
      const code = [row.fail_code, row.fail_phase].filter(Boolean).join(' ');
      phases.set(code, (phases.get(code) || 0) + 1);
    }
  }
  return { count, yes, phases };
}

function cell(column, key) {
  const row = column.data?.seeds?.find((s) => s.run_id === column.id);
  const metric = row?.metrics?.[key];
  if (column.skipped) return words(...missing.skipped);
  if (metric?.status !== 'ok' || !Number.isFinite(metric.value))
    return words(...(missing[metric?.status] ?? missing.missing));
  const declared = column.data.metrics?.find((m) => m.metric_name === key);
  if (declared && metric.unit !== declared.unit) return words(...missing.unit_mismatch);
  if (metric.unit !== 'bool') return measure(metric.value, metric.unit);
  if (![0, 1].includes(metric.value)) return words(...missing.invalid);
  if (key === 'success' && metric.value === 0) {
    const phase = phases[row.fail_phase];
    return [words('실패', 'Failed'), row.fail_code, phase && words(...phase)].filter(Boolean).join(' · ');
  }
  if (key === 'success') return words('성공', 'Success');
  return metric.value ? words('예', 'Yes') : words('아니요', 'No');
}

function distribution(column, key, axis) {
  const data = column.data;
  if (!data?.scope?.complete || !data.metrics?.some((m) => m.metric_name === key)) return '—';
  const { values, median, unit, all } = summarize(data, axis, key);
  const valid = values.length;
  const count = words('유효 ', 'Valid ') + valid + '/' + all;
  if (!valid) return words(...missing.missing) + ' · ' + count;
  if (axis === 'assets') return measure(median, unit) + ' · ' + count;
  const min = measure(values[0], '');
  const max = measure(values.at(-1), unit);
  return (values[0] === values.at(-1) ? max : min + '–' + max) + ' · ' + count;
}

function header(column) {
  const condition = column.run?.condition;
  if (!condition) return column.label;
  if (condition === 'rg6_160') return 'RG6';
  if (condition === 'rhp12_106') return 'RHP12';
  return t(conditionLabel(condition), {}, words('ko', 'en'));
}

function table(columns, rows) {
  const headings = columns.map(
    (c) => '<th scope="col" title="' + esc(c.label) + '">' + esc(header(c)) + '</th>',
  );
  const lines = rows.map(
    ([title, value]) =>
      '<tr><th scope="row">' +
      esc(title) +
      '</th>' +
      columns.map((c) => '<td>' + esc(value(c)) + '</td>').join('') +
      '</tr>',
  );
  return (
    '<table><thead><tr><th scope="col">' +
    words('검사 측정값', 'Measurements') +
    '</th>' +
    headings.join('') +
    '</tr></thead><tbody>' +
    lines.join('') +
    '</tbody></table>'
  );
}

export function comparisonTable(host, kind, columns) {
  const choices = keys[kind] ?? [];
  const primary = selected.get(kind) ?? choices[0];
  const outcome = outcomes[kind];
  const rows = [],
    detail = [];
  if (outcome) {
    rows.push([
      label(outcome),
      (c) => {
        if (!c.data?.scope?.complete) return cell(c, outcome);
        const r = repetition(c.data, outcome);
        if (!r.count) return cell(c, outcome);
        return r.yes + '/' + r.count;
      },
    ]);
    detail.push([words('현재 실행', 'Current run') + ' · ' + label(outcome), (c) => cell(c, outcome)]);
    detail.push([
      words('유효 반복 / 전체', 'Valid repeats / total'),
      (c) => {
        if (!c.data?.scope?.complete) return '—';
        return repetition(c.data, outcome).count + '/' + c.data.seeds.length;
      },
    ]);
    if (kind === 'pick') {
      detail.push([
        words('반복 실패 단계', 'Failure stages'),
        (c) => {
          const { phases: counts } = repetition(c.data, 'success');
          return (
            [...counts]
              .map(([code, n]) => {
                const parts = code.split(' ');
                const phase = phases[parts.pop()];
                return [...parts, phase && words(...phase)].filter(Boolean).join(' ') + ' × ' + n;
              })
              .join(' · ') || '—'
          );
        },
      ]);
    }
  }
  if (primary) {
    rows.push([label(primary), (c) => cell(c, primary)]);
    rows.push([words('동일 조건 중앙값', 'Same-seed median'), (c) => distribution(c, primary, 'assets')]);
    detail.push([
      words('반복 범위', 'Seed range') + ' · ' + label(primary),
      (c) => distribution(c, primary, 'seeds'),
    ]);
  }
  rows.push([label('mass_kg'), (c) => cell(c, 'mass_kg')]);
  for (const key of choices) {
    if (key !== primary) detail.push([label(key), (c) => cell(c, key)]);
  }
  const expanded = host.querySelector?.('details')?.open;
  host.innerHTML =
    table(columns, rows) +
    '<details' +
    (expanded ? ' open' : '') +
    '><summary>' +
    words('상세 측정값', 'Detailed measurements') +
    '</summary>' +
    table(columns, detail) +
    '</details>';
  if (!primary || !host.querySelector) return;
  const title = host.querySelector('tbody tr:nth-child(' + (outcome ? 2 : 1) + ') th');
  const select = document.createElement('select');
  select.setAttribute('aria-label', words('비교 지표', 'Comparison metric'));
  for (const key of choices) select.add(new Option(label(key), key));
  select.value = primary;
  select.onchange = () => {
    selected.set(kind, select.value);
    comparisonTable(host, kind, columns);
    host.querySelector('select').focus({ preventScroll: true });
  };
  title.replaceChildren(select);
}
