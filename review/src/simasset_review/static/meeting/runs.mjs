import { mountInsets } from './inset.mjs';
import { esc } from './ui.mjs';
import { conditionLabel } from '../view-model.mjs';
import { t } from '../i18n.mjs';
import { eventStage } from './events.mjs';
const words = (ko, en) => (document.documentElement.lang === 'en' ? en : ko);
const labels = {
  pick: ['lift_slip_mm', 'grasp_height_mm', 'required_mu'],
  drop: ['peak_pen', 'rest_pen', 'bounce_height_mm'],
  settle: ['jitter', 'drift', 'settle_time_s'],
  probe: ['probe_depth_ratio', 'probe_floor_gap'],
  incline: ['mode_match', 'mu_k_eff', 'travel_m'],
  spin: ['axis_dev_max_deg', 'axis_dev_final_deg'],
};
const titles = {
  lift_slip_mm: ['들기 미끄러짐', 'Lift slip'],
  grasp_height_mm: ['잡는 높이', 'Grasp height'],
  required_mu: ['필요 마찰계수', 'Required friction'],
  peak_pen: ['최대 관통', 'Peak penetration'],
  rest_pen: ['잔류 관통', 'Rest penetration'],
  bounce_height_mm: ['반발 높이', 'Bounce'],
  jitter: ['떨림', 'Jitter'],
  drift: ['이동', 'Drift'],
  settle_time_s: ['정지 시간', 'Settle time'],
  probe_depth_ratio: ['홈 깊이 비율', 'Depth ratio'],
  probe_floor_gap: ['바닥 간격', 'Floor gap'],
  mode_match: ['모드 일치', 'Mode match'],
  mu_k_eff: ['유효 동마찰계수', 'Effective friction'],
  travel_m: ['이동 거리', 'Travel'],
  axis_dev_max_deg: ['최대 축 편차', 'Max deviation'],
  axis_dev_final_deg: ['최종 축 편차', 'Final deviation'],
  mass_kg: ['질량', 'Mass'],
};
export const alternatives = (runs, run) =>
  runs.filter(
    (r) =>
      r.run_id !== run.run_id &&
      r.test_type === run.test_type &&
      r.seed === run.seed &&
      r.condition !== run.condition,
  );
export function repetition(data, key) {
  const seeds = data?.seeds || [],
    good = seeds.filter((r) => r.metrics[key]?.status === 'ok' && Number.isFinite(r.metrics[key].value));
  const phases = new Map();
  for (const row of good)
    if (row.metrics[key].value === 0 && row.fail_phase) {
      const code = [row.fail_code, row.fail_phase].filter(Boolean).join(' ');
      phases.set(code, (phases.get(code) || 0) + 1);
    }
  return { count: good.length, yes: good.filter((r) => r.metrics[key].value === 1).length, phases };
}
const num = (n) => String(+n.toPrecision(5));
const measure = (n, u) => num(n) + (u && !['bool', '1', '-'].includes(u) ? ' ' + u : '');
const missing = () => words('미산출', 'Unavailable');
export function matchingEvents(left, right) {
  return left.flatMap((a) => {
    const b = right.find((x) => x.id === a.id);
    return b && [a, b].every((x) => Number.isFinite(x.seconds) && x.seconds >= 0) ? [[a, b]] : [];
  });
}
export function comparisonTable(host, kind, columns) {
  const rows = [];
  const row = (title, get) =>
    rows.push(
      '<tr><th scope="row">' +
        esc(title) +
        '</th>' +
        columns.map((c) => '<td>' + esc(get(c)) + '</td>').join('') +
        '</tr>',
    );
  const primary = labels[kind]?.[0];
  const cell = (c, k) => c.data?.seeds.find((s) => s.run_id === c.id)?.metrics[k];
  const display = (c, k) => {
    if (c.skipped) return words('대상 제외', 'Skipped');
    const m = cell(c, k);
    if (m?.status !== 'ok' || !Number.isFinite(m.value))
      return m?.status === 'skipped' ? words('대상 제외', 'Skipped') : missing();
    return m.unit === 'bool'
      ? m.value
        ? words('예', 'Yes')
        : words('아니요', 'No')
      : measure(m.value, m.unit);
  };
  if (kind === 'pick') {
    row(words('파지 결과', 'Grasp'), (c) => {
      const s = c.data?.seeds.find((s) => s.run_id === c.id);
      const m = cell(c, 'success');
      if (m?.status !== 'ok') return display(c, 'success');
      return m.value === 1
        ? words('성공', 'Success')
        : [
            words('실패', 'Failed'),
            s.fail_code,
            s.fail_phase === 'lift' ? words('들기', 'Lift') : s.fail_phase,
          ]
            .filter(Boolean)
            .join(' · ');
    });
    row(words('성공 / 유효 실행', 'Success / valid'), (c) => {
      const r = repetition(c.data, 'success');
      return r.count
        ? [
            r.yes + ' / ' + r.count,
            ...Array.from(r.phases, ([key, n]) => key.replace(/ lift$/, words(' 들기', ' lift')) + ' × ' + n),
          ].join(' · ')
        : '—';
    });
  }
  for (const key of labels[kind] || []) row(words(...titles[key]), (c) => display(c, key));
  if (primary)
    row(words('반복 · ' + titles[primary][0], 'Repeats · ' + titles[primary][1]), (c) => {
      const r = c.data?.ranges?.[primary];
      if (r?.count) return num(r.min) + ' – ' + measure(r.max, r.unit) + ' (n=' + r.count + ')';
      const b = repetition(c.data, primary);
      return primary === 'mode_match' && b.count ? b.yes + ' / ' + b.count : '—';
    });
  row(words(...titles.mass_kg), (c) => display(c, 'mass_kg'));
  host.innerHTML =
    '<table><thead><tr><th>' +
    words('검사 측정값', 'Measurements') +
    '</th>' +
    columns.map((c) => '<th>' + esc(c.label) + '</th>').join('') +
    '</tr></thead><tbody>' +
    rows.join('') +
    '</tbody></table>';
}
export function physicsInfo(host, columns) {
  host.replaceChildren();
  const details = document.createElement('details');
  const summary = document.createElement('summary');
  summary.textContent = words('물성값과 출처', 'Physical properties and sources');
  details.append(summary);
  for (const c of columns) {
    const p = document.createElement('p');
    const list = Object.entries(c.data?.physics || {}).map(
      ([k, m]) => k + ' ' + m.value + ' ' + (m.unit || '') + ' (' + m.source + ')',
    );
    p.textContent = c.label + ' · ' + (list.join(' · ') || words('물성 출처 미기록', 'No source recorded'));
    details.append(p);
  }
  details.append(
    words(
      '입력값의 출처만 표시합니다. 재질·내용물과 실측 근거는 별도로 확인하세요.',
      'Recorded inputs only. Check material, contents and physical reference separately.',
    ),
  );
  host.append(details);
}
export function mountRuns(root, first, others, load, signal) {
  const option = (r) => t(conditionLabel(r.condition)) + ' · ' + words('시드 ', 'Seed ') + r.seed;
  root.innerHTML =
    '<div class="run-tools"><strong></strong><select aria-label="' +
    words('비교할 실행', 'Other run') +
    '"></select><button></button></div><div class="run-body"></div>';
  root.querySelector('strong').textContent = option(first.run);
  const chooser = root.querySelector('select'),
    body = root.querySelector('.run-body'),
    toggle = root.querySelector('button');
  others.forEach((r) => chooser.add(new Option(option(r), r.run_id)));
  let generation = 0,
    channel = 'v',
    lens;
  const clean = () => {
    lens?.destroy();
    for (const v of body.querySelectorAll('video')) {
      v.pause();
      v.removeAttribute('src');
      v.load();
    }
    body.replaceChildren();
  };
  signal.addEventListener('abort', clean, { once: true });
  async function show() {
    const seq = ++generation;
    clean();
    const selected = others.find((r) => r.run_id === chooser.value);
    body.textContent = words('공개된 실행 확인 중…', 'Checking runs…');
    toggle.disabled = true;
    try {
      const columns = [first, await load(selected)];
      if (signal.aborted || generation !== seq) return;
      body.replaceChildren();
      const add = (tag, cls) => {
        const el = document.createElement(tag);
        el.className = cls;
        body.append(el);
        return el;
      };
      const grid = add('div', 'run-grid');
      const videos = columns.map((c) => {
        c.label = option(c.run);
        const panel = document.createElement('div');
        grid.append(panel);
        const v = document.createElement('video'),
          note = document.createElement('div');
        const frame = document.createElement('div');
        frame.className = 'run-frame';
        frame.append(v);
        panel.append(frame, note);
        v.controls = true;
        v.muted = true;
        v.playsInline = true;
        v.preload = 'auto';
        v.setAttribute('aria-label', c.label);
        if (c[channel]) {
          v.src = '/api/artifacts/' + encodeURIComponent(c[channel]);
          v.ontimeupdate = () =>
            (note.textContent =
              v.currentTime.toFixed(3) +
              ' s · ' +
              (eventStage(c.events, v.currentTime) || words('단계 미확인', 'Unknown phase')));
          v.onloadedmetadata = () => v.ontimeupdate();
          v.onerror = () => (note.textContent = words('영상 로드 실패', 'Video unavailable'));
        } else {
          v.hidden = true;
          note.textContent = c.skipped
            ? words('검사 대상 제외', 'Skipped')
            : words('공개 영상 없음', 'No clip');
        }
        return v;
      });
      toggle.disabled = false;
      toggle.textContent =
        channel === 'v' ? words('충돌 영상으로', 'Show collision') : words('외형 영상으로', 'Show visual');
      toggle.onclick = () => {
        channel = channel === 'v' ? 'c' : 'v';
        show();
      };
      const events = matchingEvents(first.events, columns[1].events);
      const bar = add('div', 'run-events');
      const hint = add('div', 'minor');
      const scopes = columns.map((c) => c.data?.scope);
      const different =
        scopes.some((s) => !s?.complete) ||
        [
          'engine',
          'engine_version',
          'common_hash',
          'protocol_version',
          'physics_dt',
          'source_namespace',
        ].some((k) => scopes[0][k] !== scopes[1][k]);
      hint.textContent = different
        ? words('실행 환경이 다르거나 확인되지 않았습니다.', 'Different or unverified environments.')
        : words(
            '선택한 장면부터 각 영상 속도로 재생합니다. 검사 실패와 에셋 판정은 별개입니다.',
            'Each clip plays at its own rate. Test failure and asset verdict are separate.',
          );
      if (events.length && columns.every((c) => c[channel])) {
        const marker = document.createElement('span');
        bar.append(marker);
        const state = {};
        lens = mountInsets([...grid.querySelectorAll('.run-frame')], marker, state, () => {
          for (const v of videos) v.controls = !state.inset;
          lens.render();
        });
        lens.render();
        marker.remove();
        const play = document.createElement('button');
        play.textContent = words('▶ 함께 재생', '▶ Play both');
        bar.append(play);
        const update = () => {
          const stages = videos.map((v, i) =>
            columns[i].events.findLast((e) => e.stage && e.seconds <= v.currentTime),
          );
          if (stages.every(Boolean) && stages[0].id !== stages[1].id)
            notice.textContent = words('현재 두 영상의 단계가 다릅니다.', 'Stages differ.');
          else notice.textContent = '';
        };
        const notice = add('strong', 'phase-alert');
        for (const v of videos) v.addEventListener('timeupdate', update);
        const stop = () => {
          for (const v of videos) v.pause();
          play.textContent = words('▶ 함께 재생', '▶ Play both');
        };
        for (const v of videos) {
          v.onended = stop;
          v.onpause = () => {
            if (videos.every((video) => video.paused))
              play.textContent = words('▶ 함께 재생', '▶ Play both');
          };
          v.onplay = () => {
            for (const x of bar.querySelectorAll('button:not(.meeting-inset-toggle)'))
              x.removeAttribute('aria-pressed');
          };
        }
        play.onclick = async () => {
          if (videos.some((v) => !v.paused)) {
            stop();
            return;
          }
          if (videos.some((v) => v.ended)) for (const v of videos) v.currentTime = 0;
          try {
            await Promise.all(videos.map((v) => v.play()));
            play.textContent = words('Ⅱ 함께 정지', 'Ⅱ Pause both');
          } catch {
            stop();
            hint.textContent = words('두 영상의 재생 상태를 확인하세요.', 'Check both videos.');
          }
        };
        for (const pair of events) {
          const b = document.createElement('button');
          b.textContent = pair[0].label + (pair.some((e) => e.estimated) ? words(' (추정)', ' (est.)') : '');
          b.title = pair.map((e) => e.seconds.toFixed(3) + ' s').join(' / ');
          b.onclick = () => {
            if (videos.some((v, i) => !(v.duration + 0.05 >= pair[i].seconds))) {
              hint.textContent = words('영상 길이와 시각을 확인하세요.', 'Check clip duration.');
              return;
            }
            stop();
            videos.forEach((v, i) => {
              v.currentTime = pair[i].seconds;
            });
            for (const x of bar.querySelectorAll('button:not(.meeting-inset-toggle)'))
              x.setAttribute('aria-pressed', x === b);
          };
          bar.append(b);
        }
      } else bar.textContent = words('공통 장면을 확인할 수 없습니다.', 'No shared event available.');
      comparisonTable(add('div', 'run-table'), first.run.test_type, columns);
      physicsInfo(add('div', 'minor'), columns);
    } catch {
      if (!signal.aborted && seq === generation)
        body.textContent = words(
          '공개 상태 또는 비교할 실행을 확인하지 못했습니다.',
          'Cannot verify published runs.',
        );
    }
  }
  chooser.onchange = show;
  show();
}
