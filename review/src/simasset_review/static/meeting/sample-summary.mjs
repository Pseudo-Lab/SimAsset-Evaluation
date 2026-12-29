import { words } from './decision-evidence.mjs';

// Positive sample spans are descriptive. Missing observations end a span and
// an isolated sample has no measurable duration.
const positiveSeries = new Set(['max_pen', 'pad_pen_mm', 'pad_contacts', 'depth_mm']);

export function sampleSummary(series, index) {
  const key = series.columns[index];
  const last = series.values.at(-1);
  if (!last || index <= 0) return null;
  const end = { seconds: last[0], value: Number.isFinite(last[index]) ? last[index] : null };
  let peak = null;
  let span = null;
  let peakSpan = null;
  let intervals = 0;
  for (const row of series.values) {
    const value = row[index];
    if (positiveSeries.has(key) && Number.isFinite(value) && value > 0) {
      if (!span) {
        span = { start: row[0], end: row[0], samples: 0 };
        intervals++;
      }
      span.end = row[0];
      span.samples++;
    } else span = null;
    if (Number.isFinite(value) && (!peak || value > peak.value)) {
      peak = { seconds: row[0], value };
      peakSpan = span;
    }
  }
  return { key, end, peak, peakSpan, intervals };
}

export function timeOffset(seconds, peakSeconds) {
  if (!Number.isFinite(seconds) || !Number.isFinite(peakSeconds)) return '';
  const delta = seconds - peakSeconds;
  if (!delta) return '0 s';
  const magnitude = Number(Math.abs(delta).toPrecision(6));
  return (delta > 0 ? '+' : '−') + magnitude + ' s';
}

export function peakDelta(cues, seconds, key) {
  const peak = cues.find((cue) => cue.kind === 'max' && (!key || cue.key === key));
  if (!peak || !Number.isFinite(seconds)) return '';
  return (
    peak.source +
    ' @ ' +
    peak.seconds +
    ' s · ' +
    words('근거 − 최대', 'Evidence − peak') +
    ' ' +
    timeOffset(seconds, peak.seconds)
  );
}

export function sampleLabel(series, index) {
  const summary = sampleSummary(series, index);
  if (!summary?.peak) return '';
  const { peakSpan, intervals, end } = summary;
  const unit = series.units[index] === 'count' ? words('개', '') : ' ' + series.units[index];
  const final =
    words('끝', 'End') + ' ' + (end.value === null ? '—' : end.value + unit) + ' @ ' + end.seconds + ' s';
  if (!positiveSeries.has(summary.key)) return final;
  if (!peakSpan) return words('양수 표본 없음', 'No positive samples') + ' · ' + final;
  const { start, end: stop, samples } = peakSpan;
  const range =
    stop === start
      ? words('단일 시점', 'One time') + ' ' + start + ' s'
      : start + '–' + stop + ' s (' + Number((stop - start).toPrecision(6)) + ' s)';
  const count = words('양수 구간', 'Positive spans') + ' ' + intervals;
  const peak = words('최대 포함', 'At peak') + ' ' + range + ' · ' + samples + words('표본', ' samples');
  return [count, peak, final].join(' · ');
}

export function evidenceOffsets(host, cues, marks, key, jump) {
  host.replaceChildren();
  const peak = cues.find((cue) => cue.kind === 'max' && cue.key === key);
  if (!peak || !marks.length) return;
  const head = document.createElement('span');
  head.textContent = words('근거 − 최대', 'Evidence − peak') + ' ' + peak.seconds + ' s';
  head.title = words(
    '영상 시각 − 측정 최대 시각. 두 시간축의 정밀 동기화는 확인되지 않았습니다.',
    'Video time minus measured peak time. Exact synchronization is unverified.',
  );
  host.append(head);
  for (const mark of marks) {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent =
      mark.short + ' ' + mark.seconds + ' s (' + timeOffset(mark.seconds, peak.seconds) + ')';
    button.title = mark.source + ' · ' + peakDelta(cues, mark.seconds, key) + ' · ' + head.title;
    button.setAttribute('aria-label', button.title);
    button.onclick = () => jump(mark);
    host.append(button);
  }
}
