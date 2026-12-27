import { words } from './decision-evidence.mjs';
import { timeOffset } from './sample-summary.mjs';

const pickPhases = [
  ['settle', '사전 안착', 'Pre-settle'],
  ['approach', '접근', 'Approach'],
  ['close', '닫기', 'Close'],
  ['lift', '들기', 'Lift'],
  ['transport', '이동', 'Transport'],
  ['place', '놓기', 'Place'],
  ['release', '열기', 'Release'],
  ['retreat', '후퇴', 'Retreat'],
  ['rest', '정지', 'Rest'],
];

// Read only columns whose time base and units match the published series.
function observations(series) {
  if (!series) return null;
  const { columns, units, values, points } = series;
  const rows = points ?? values;
  if (!Array.isArray(rows) || !rows.length || rows.some((row) => !row)) return null;
  const read = (name, unit) => {
    const index = points ? name : columns?.indexOf(name);
    if (units?.[index] !== unit) return () => null;
    return (row) => (Number.isFinite(row[index]) ? row[index] : null);
  };
  const time = read('t', 's');
  if (rows.some((row, i) => time(row) === null || time(row) < 0 || (i && time(row) < time(rows[i - 1]))))
    return null;
  return { rows, time, read };
}

function extreme(rows, measure, direction) {
  let best;
  for (const row of rows) {
    const value = measure(row);
    if (value !== null && (!best || direction * value > direction * measure(best))) best = row;
  }
  return best;
}

export function runEvents(test, series, metrics = []) {
  const data = observations(series);
  if (!data) return [];
  const { rows, time, read } = data;
  const events = [];
  const metric = (key) => {
    const item = metrics?.find((m) => m.metric_name === key && m.valid && m.unit === 's');
    return Number.isFinite(item?.metric_value) && item.metric_value >= 0 ? item.metric_value : null;
  };
  function add(id, seconds, ko, en, source, key, estimated = false, stage = true) {
    if (!Number.isFinite(seconds) || seconds < time(rows[0]) || seconds > time(rows.at(-1)) + 1e-9) return;
    events.push({
      id,
      seconds: Math.min(seconds, time(rows.at(-1))),
      label: words(ko, en),
      source,
      estimated,
      key,
      stage,
    });
  }
  const at = (row) => row && time(row);
  const z = read('z', 'mm');
  if (test === 'pick') {
    const phase = read('phase', 'index');
    const pads = read('pad_contacts', 'count');
    const grip = read('grip_z_mm', 'mm');
    const phases = rows.every(
      (row, i) =>
        Number.isInteger(phase(row)) && pickPhases[phase(row)] && (!i || phase(row) >= phase(rows[i - 1])),
    );
    if (phases) {
      for (const [i, [id, ko, en]] of pickPhases.entries()) {
        const row = rows.find((sample) => phase(sample) === i);
        add(id, at(row), ko, en, 'phase=' + i, 'grip_z_mm');
      }
    }
    const contact = rows.find((row) => pads(row) === 1 || pads(row) === 2);
    add(
      'contact',
      at(contact),
      '패드 접촉',
      'Pad contact',
      'pad_contacts > 0',
      'pad_contacts',
      false,
      !phases,
    );
    const lost = rows.find(
      (row, i) =>
        i && pads(row) === 0 && pads(rows[i - 1]) > 0 && (!phases || phase(row) === 3 || phase(row) === 4),
    );
    add('lost', at(lost), '패드 접촉 끊김', 'Contact lost', 'pad_contacts → 0', 'pad_contacts', false, false);
    if (!phases && contact) {
      const rising = rows.find(
        (row, i) =>
          i &&
          time(row) > time(contact) &&
          grip(row) !== null &&
          grip(rows[i - 1]) !== null &&
          grip(row) > grip(rows[i - 1]),
      );
      add('lift', at(rising), '들기 시작', 'Lift start', 'grip_z_mm ↑', 'grip_z_mm', true);
    }
    const lifted = phases ? rows.filter((row) => phase(row) === 3) : [];
    const top = extreme(lifted, grip, 1);
    add(
      'lift_peak',
      at(top),
      '들기 중 집게 최고점',
      'Lift high point',
      'phase=3 · max(grip_z_mm)',
      'grip_z_mm',
      false,
      false,
    );
  } else if (test === 'probe') {
    const depth = read('depth_mm', 'mm');
    const inside = read('inside_opening', 'bool');
    const observed = rows.find((row) => depth(row) !== null);
    add('observed', at(observed), '공 관측 시작', 'First ball sample', 'depth_mm', 'depth_mm');
    const entering = rows.find((row) => depth(row) > 0 && inside(row) === 1);
    add(
      'entry',
      at(entering),
      '입구 안쪽 양수 깊이',
      'Positive depth inside opening',
      'inside_opening=1 · depth_mm > 0',
      'depth_mm',
    );
    const deepest = extreme(rows, depth, 1);
    add('depth_peak', at(deepest), '최대 깊이', 'Maximum depth', 'max(depth_mm)', 'depth_mm', false, false);
  } else if (['drop', 'settle', 'incline', 'spin'].includes(test)) {
    const pen = read('max_pen', 'mm');
    const positive = rows.find((row) => pen(row) > 0);
    const peak = extreme(rows, pen, 1);
    if (test === 'drop') {
      const first = metric('first_contact_s');
      const anchor = first ?? at(positive);
      add(
        'contact',
        anchor,
        '첫 접촉',
        'First contact',
        first === null ? 'max_pen > 0' : 'first_contact_s',
        'max_pen',
        first === null,
      );
      if (Number.isFinite(anchor)) {
        const after = rows.filter((row) => time(row) >= anchor);
        const top = extreme(after, z, 1);
        add(
          'post_contact_high',
          at(top),
          '접촉 후 최고점',
          'Post-contact high',
          'max(z) · t ≥ ' + anchor + ' s',
          'z',
          first === null,
          false,
        );
      }
    } else {
      add(
        'penetration',
        at(positive),
        '첫 양수 관통',
        'First positive penetration',
        'max_pen > 0',
        'max_pen',
        false,
        false,
      );
    }
    if (positive)
      add('pen_peak', time(peak), '최대 관통', 'Peak penetration', 'max(max_pen)', 'max_pen', false, false);
    if (test === 'spin') {
      add(
        'axis_deviation',
        metric('t_dev_10deg_s'),
        '축 편차 기준 도달',
        'Axis deviation threshold',
        't_dev_10deg_s',
        'z',
      );
    } else {
      const settle = metric('settle_time_s');
      const first = metric('first_contact_s');
      if (settle !== null && (test !== 'drop' || first !== null)) {
        add(
          'settled',
          test === 'drop' ? Number((first + settle).toPrecision(14)) : settle,
          '안착',
          'Settled',
          test === 'drop' ? 'first_contact_s + settle_time_s' : 'settle_time_s',
          'z',
        );
      }
      if (test === 'incline') {
        const low = extreme(rows, z, -1);
        if (low && time(low) > time(rows[0])) {
          add('low', time(low), '질량중심 최저점', 'Lowest center of mass', 'min(z)', 'z', false, false);
        }
      }
    }
  } else return [];
  add('end', time(rows.at(-1)), '마지막 표본', 'Last sample', 't', null, false, false);
  return events.sort((a, b) => a.seconds - b.seconds);
}

export function eventLabel(event) {
  return event.label + (event.estimated ? words(' (추정)', ' (est.)') : '');
}

export function eventStage(events, seconds) {
  if (!events?.length || !Number.isFinite(seconds) || seconds < 0) return '';
  const last = events.find((event) => event.id === 'end');
  if (last && seconds > last.seconds) return '';
  const stage = events.findLast((event) => event.stage && event.seconds <= seconds);
  if (!stage) return '';
  return eventLabel(stage) + ' ' + timeOffset(seconds, stage.seconds);
}

export function eventTicks(events) {
  return events.map((event) => ({
    seconds: event.seconds,
    short: eventLabel(event),
    type: 'metric',
    source: eventLabel(event) + ' · ' + event.source,
  }));
}

export function stageMarks(events, marks) {
  return marks.map((mark) => {
    const stage = eventStage(events, mark.seconds);
    return stage ? { ...mark, short: mark.short + ' · ' + stage, source: mark.source + ' · ' + stage } : mark;
  });
}

export function stageButtons(host, marks, jump) {
  host.replaceChildren();
  for (const mark of marks) {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = mark.short + ' · ' + mark.seconds + ' s';
    button.title = mark.source;
    button.onclick = () => jump(mark);
    host.append(button);
  }
}

export function eventButtons(host, events, jump) {
  host.replaceChildren();
  for (const event of events) {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = eventLabel(event) + ' ' + Number(event.seconds.toPrecision(7)) + ' s';
    button.title = event.source + ' · ' + words('측정 시각으로 이동', 'Jump to sample time');
    button.onclick = () => jump(event);
    host.append(button);
  }
}
