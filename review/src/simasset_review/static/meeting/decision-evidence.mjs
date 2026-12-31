import { replayLabels } from '../extra-review.mjs';
import { t } from '../i18n.mjs';

const language = () => globalThis.document?.documentElement.lang === 'en';
export const words = (ko, en) => language() ? en : ko;

function describe(name, run, file, seconds, origin, runLabel) {
  const time = seconds === null
    ? words('시점 미기록', 'No recorded time')
    : words(file.channel === 'video' ? '영상' : '시뮬레이션', file.channel === 'video' ? 'Video' : 'Simulation') +
      ' ' + seconds + words('초', ' s');
  const heading = [name, runLabel(run), words('시드 ', 'Seed ') + run.seed];
  const source = [...heading, run.run_id, file.filename, origin + ' ' + time].join(' · ');
  const files = {
    'clip_visual.mp4': run.replay_kind ? t(replayLabels[run.replay_kind]) : words('외형', 'Visual'),
    'clip_collision.mp4': words('충돌 형상', 'Collision'),
    'clip_side.mp4': words('측면', 'Side'),
    'soft_steps.csv': words('연체 시계열', 'Soft body trace'),
    'timeseries.csv': words('시계열', 'Time series'),
    'timeseries_pick.csv': words('파지 시계열', 'Gripper trace'),
    'timeseries_probe.csv': words('탐침 시계열', 'Probe trace'),
    'meta.json': words('실행 정보', 'Run details'),
  };
  const filename = files[file.filename] ?? (file.filename.length > 24
    ? file.filename.slice(0, 13) + '…' + file.filename.slice(-8) : file.filename);
  const short = [...heading, filename, origin + ' ' + time].join(' · ');
  const details = [run.run_id, file.filename, file.artifact_id].join(' · ');
  return { source, short, details };
}

function fullDetails(item) {
  const details = document.createElement('details');
  details.className = 'citation-details';
  const title = document.createElement('summary');
  title.textContent = words('실행 ID와 파일명', 'Run ID and file name');
  details.append(title, item.details);
  return details;
}

export function renderTeamCitations(host, shared, decision, runLabel, select) {
  for (const item of teamCitations(shared, decision, runLabel)) {
    const button = document.createElement('button');
    button.className = 'team-citation';
    button.textContent = item.short;
    button.title = item.source;
    button.onclick = () => select(item.run, item.point);
    host.append(button, fullDetails(item));
  }
}

export function renderDecisionMemo(host, memo, shared) {
  const short = memo.split('\n').map(line => {
    const run = shared.runs.find(r => line.includes(' · ' + r.run_id + ' · '));
    if (!run) return line;
    const file = run.artifacts.find(a => line.includes(' · ' + run.run_id + ' · ' + a.filename));
    return file ? line.replace(' · ' + run.run_id + ' · ' + file.filename, '') : line;
  }).join('\n');
  const paragraph = document.createElement('p');
  paragraph.className = 'team-memo';
  paragraph.textContent = short;
  host.append(paragraph);
  if (short !== memo) {
    const details = document.createElement('details');
    details.className = 'citation-details';
    const title = document.createElement('summary');
    title.textContent = words('전체 기록 보기', 'Show full record');
    const full = document.createElement('p');
    full.className = 'team-memo';
    full.textContent = memo;
    details.append(title, full);
    host.append(details);
  }
}

export function teamCitations(shared, decision, runLabel) {
  const source = decision?.details;
  if ((source?.round_id != null && source.round_id !== shared.round_id) ||
      (source?.asset_hash != null && source.asset_hash !== shared.asset_hash)) return [];
  return (source?.evidence ?? []).flatMap((point) => {
    const owners = shared.runs.filter(r => r.artifacts.some(a => a.artifact_id === point.artifact_id));
    if (owners.length !== 1) return [];
    const [run] = owners;
    if (!run || (point.run_id && point.run_id !== run.run_id)) return [];
    if (point.seconds !== null && (!Number.isFinite(point.seconds) || point.seconds < 0 || !point.channel))
      return [];
    const file = run.artifacts.find((a) => a.artifact_id === point.artifact_id);
    if (['test_type','condition','seed','common_hash'].some(k => point[k] !== undefined && run[k] !== point[k]) ||
        ['channel','artifact_type','filename'].some(k => point[k] !== undefined && file[k] !== point[k])) return [];
    const description = describe(decision.reviewer, run, file, point.seconds, words('팀 기록', 'Team citation'), runLabel);
    return [{ ...description, point, run }];
  });
}

export function citations(shared, runLabel) {
  const items = new Map();
  for (const opinion of shared.opinions ?? []) {
    for (const point of opinion.evidence_points ?? []) {
      const { run_id, artifact_id, seconds } = point;
      const run = shared.runs.find((r) => r.run_id === run_id);
      const file = run?.artifacts.find((a) => a.artifact_id === artifact_id);
      if (!opinion.reviewer_id || !file?.references?.some((ref) => ref.seconds === seconds)) continue;
      if (seconds !== null && (!file.channel || !Number.isFinite(seconds) || seconds < 0 || seconds > 86400))
        continue;
      const key = JSON.stringify([opinion.reviewer_id, run_id, artifact_id, seconds]);
      const description = describe(opinion.reviewer_name, run, file, seconds, words('개인 기록', 'Individual citation'), runLabel);
      items.set(key, { key, ...description, artifact_id, seconds });
    }
  }
  return [...items.values()];
}

export function compileNote(draft, items) {
  const chosen = new Map();
  const lines = [draft.text.trim()];
  let error = '';
  for (const item of items) {
    const choice = draft.choices?.get(item.key);
    if (!choice?.action) continue;
    if (choice.action === 'exclude') {
      const reason = choice.reason?.trim();
      if (!reason) error = words('제외한 근거의 사유를 적어주세요.', 'Explain each exclusion.');
      lines.push(words('제외', 'Excluded') + ' · ' + item.source + ' — ' + (reason || ''));
      continue;
    }
    if (choice.action !== 'adopt') continue;
    const { artifact_id, seconds } = item;
    if (chosen.has(artifact_id) && chosen.get(artifact_id) !== seconds)
      error = words('같은 파일의 시점은 하나만 채택하세요.', 'Adopt one time per file.');
    chosen.set(artifact_id, seconds);
    lines.push(words('채택', 'Adopted') + ' · ' + item.source);
  }
  if (chosen.size > 20) error = words('최대 20개 파일을 채택할 수 있습니다.', 'Adopt up to 20 files.');
  const evidence = chosen.size ? {
    evidence_ids: [...chosen.keys()],
    evidence_points: [...chosen].filter(([, seconds]) => seconds !== null)
      .map(([artifact_id, seconds]) => ({ artifact_id, seconds })),
  } : undefined;
  const text = lines.join('\n');
  return { text, evidence, error };
}

export function renderCitations(host, draft, items, refresh) {
  const list = document.createElement('details');
  list.open = true;
  const title = document.createElement('summary');
  title.textContent = words('개인 근거 선택', 'Review individual evidence') + ' · ' + items.length;
  list.append(title);
  host.append(list);
  if (!items.length) {
    list.append(words('공개된 개인 근거가 없습니다.', 'No published individual evidence.'));
    return;
  }
  draft.choices ??= new Map();
  for (const item of items) {
    const choice = draft.choices.get(item.key) ?? { action: '', reason: '' };
    const row = document.createElement('label');
    row.className = 'citation';
    const description = document.createElement('span');
    description.textContent = item.short;
    description.title = item.source;
    const select = document.createElement('select');
    select.add(new Option(words('미선택', 'Unselected'), ''));
    select.add(new Option(words('채택', 'Adopt'), 'adopt'));
    select.add(new Option(words('제외', 'Exclude'), 'exclude'));
    select.value = choice.action;
    const reason = document.createElement('textarea');
    reason.rows = 2;
    reason.dir = 'auto';
    reason.placeholder = words('제외 사유', 'Reason for exclusion');
    reason.setAttribute('aria-label', reason.placeholder + ' · ' + item.source);
    reason.value = choice.reason;
    reason.hidden = choice.action !== 'exclude';
    select.onchange = () => {
      choice.action = select.value;
      draft.choices.set(item.key, choice);
      reason.hidden = choice.action !== 'exclude';
      refresh();
      if (!reason.hidden) reason.focus();
    };
    reason.oninput = () => {
      choice.reason = reason.value;
      refresh();
    };
    row.append(description, select);
    list.append(row, fullDetails(item), reason);
  }
}
