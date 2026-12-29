import { $, btn, icon } from './ui.mjs';
import { frameAt, frameTime } from '../comparison.mjs';
import { mountInsets } from './inset.mjs';
import { peakDelta } from './sample-summary.mjs';
import { runEvents, eventStage, eventTicks } from './events.mjs';

export const label = (ko, en) => (document.documentElement.lang.startsWith('en') ? en : ko);
const knownRate = (fps) => Number.isFinite(fps) && fps > 0;

export function stepTime(time, duration, fps, direction) {
  if (!knownRate(fps)) return Math.max(0, Math.min(duration, time + direction * 0.1));
  return frameTime(frameAt(time, duration, fps) + direction, duration, fps);
}

export function stepLabels(back, next, fps) {
  back.title = knownRate(fps) ? label('이전 프레임', 'Previous frame') : '−0.1 s';
  next.title = knownRate(fps) ? label('다음 프레임', 'Next frame') : '+0.1 s';
  for (const button of [back, next]) button.setAttribute('aria-label', button.title);
}

export function zoomControls(run, targets, reset) {
  const state = (run.zoomState ??= { scale: 1, x: 50, y: 50, listeners: new Set() });
  const group = document.createElement('div');
  group.className = 'meeting-zoom';
  const button = (text, title, action) => {
    const item = document.createElement('button');
    item.type = 'button';
    item.title = title;
    item.setAttribute('aria-label', title);
    item.textContent = text;
    item.onclick = action;
    return item;
  };
  const out = button('−', label('축소', 'Zoom out'), () => scale(state.scale - 0.25));
  const plus = button('+', label('확대', 'Zoom in'), () => scale(state.scale + 0.25));
  const controls = document.createElement('div');
  controls.className = 'meeting-view-controls';
  reset.replaceWith(controls);
  controls.append(group);
  group.append(out, reset, plus);
  reset.title = label('원래 크기와 중앙으로 복귀', 'Reset size and center');
  reset.setAttribute('aria-label', reset.title);
  reset.onclick = () => scale(1);
  const refresh = () => state.listeners.forEach((listener) => listener());
  const insets = mountInsets(targets, group, state, refresh);
  function scale(amount) {
    state.scale = Math.min(4, Math.max(1, amount));
    if (state.scale === 1) state.x = state.y = 50;
    refresh();
  }
  function render() {
    reset.textContent = state.scale * 100 + '%';
    out.disabled = state.scale === 1;
    plus.disabled = state.scale === 4;
    for (const host of targets) {
      const on = state.scale > 1;
      host.classList.toggle('pannable', on);
      host.classList.toggle(host.id === 'pair' ? 'zoom' : 'meeting-enlarged', on);
      host.tabIndex = on ? 0 : -1;
      host.style.setProperty('--pan', state.x + '% ' + state.y + '%');
      host.style.setProperty('--zoom', state.scale);
    }
    insets.render();
  }
  for (const target of targets) pan(target, state, refresh);
  state.listeners.add(render);
  render();
  return () => {
    state.listeners.delete(render);
    insets.destroy();
  };
}

function pan(host, state, refresh) {
  let drag;
  const clamp = (value) => Math.max(0, Math.min(100, value));
  function move(dx, dy) {
    state.x = clamp(state.x - dx);
    state.y = clamp(state.y - dy);
    refresh();
  }
  host.onpointerdown = (event) => {
    if (state.inset || !host.classList.contains('pannable') || event.button !== 0) return;
    const target = event.target.closest('figure') ?? host;
    drag = { x: event.clientX, y: event.clientY, target };
    host.setPointerCapture(event.pointerId);
  };
  host.onpointermove = (event) => {
    if (!drag) return;
    const dx = event.clientX - drag.x,
      dy = event.clientY - drag.y;
    if (!drag.moved && Math.hypot(dx, dy) < 3) return;
    const factor = 100 / (state.scale - 1);
    move((dx * factor) / drag.target.clientWidth, (dy * factor) / drag.target.clientHeight);
    drag.x = event.clientX;
    drag.y = event.clientY;
    drag.moved = true;
  };
  host.onpointercancel = () => {
    drag = null;
  };
  let dragged = false;
  host.onpointerup = () => {
    dragged = Boolean(drag?.moved);
    drag = null;
  };
  host.addEventListener(
    'click',
    (event) => {
      if (dragged && event.detail) event.stopImmediatePropagation();
      dragged = false;
    },
    true,
  );
  host.onkeydown = (event) => {
    const delta = { ArrowUp: [0, 5], ArrowDown: [0, -5], ArrowLeft: [5, 0], ArrowRight: [-5, 0] }[event.key];
    if (delta && host.classList.contains('pannable')) {
      event.preventDefault();
      move(...delta);
    }
  };
}

export function teamMarks(run) {
  return (run.teamMarks ?? [])
    .filter(
      (point) =>
        point.run_id === run.id &&
        [run.v, run.c].includes(point.artifact_id) &&
        Number.isFinite(point.seconds) &&
        point.seconds >= 0,
    )
    .map((point) => ({
      run_id: run.id,
      kind: 'team',
      seconds: point.seconds,
      files: [{ id: point.artifact_id, video: true, authors: point.author ? [point.author] : [] }],
    }));
}

export function markSource(mark, file, channel) {
  const authors = file.authors ?? [];
  const kind = mark.kind === 'team' ? label('팀', 'Team') : label('개인', 'Individual');
  return {
    type: mark.kind,
    short: mark.kind === 'team' ? kind : (authors[0] ?? kind),
    source: [kind, channel, ...authors].join(' · '),
  };
}

export function evidenceTicks(host, points, duration, open, offset) {
  host.replaceChildren();
  const grouped = new Map();
  for (const point of points) {
    if (point.seconds > duration) continue;
    const items = grouped.get(point.seconds) ?? [];
    items.push(point);
    grouped.set(point.seconds, items);
  }
  const sorted = [...grouped.entries()].sort(([a], [b]) => a - b);
  let last = -Infinity;
  for (const [seconds, items] of sorted) {
    const button = document.createElement('button');
    button.type = 'button';
    button.style.left = (seconds / duration) * 100 + '%';
    button.dataset.kind = items.find((item) => item.type === 'team')?.type ?? items[0].type;
    const pos = (seconds / duration) * host.clientWidth;
    if (pos - last > 100 && pos > 42 && pos < host.clientWidth - 42) {
      const caption = document.createElement('span');
      caption.textContent =
        (items.find((item) => item.type === 'team') ?? items[0]).short + ' ' + seconds.toFixed(3);
      button.append(caption);
      last = pos;
    }
    button.title = seconds.toFixed(3) + ' s · ' + items.map((item) => item.source).join(' / ');
    const difference = items.some((item) => item.type !== 'metric') && offset?.(seconds);
    if (difference) button.title += ' · ' + difference;
    button.setAttribute('aria-label', button.title);
    button.onclick = () => open(items[0]);
    host.append(button);
  }
}

// The two panes may start at different times. Use the common playable span.
export function segmentLength(starts, ends, durations) {
  const span = Math.min(...starts.map((start, i) => Math.min(ends[i], durations[i]) - start));
  return Number.isFinite(span) && span >= 0.05 - 1e-9 ? span : 0;
}

export function segmentControls(bar, videos, seek, onError, display) {
  bar.innerHTML =
    '<button type="button"></button><button type="button"></button>' +
    '<button type="button"></button><output role="status"></output>';
  const [first, last, repeat, status] = bar.children;
  const paired = !display;
  const times = () => videos().map((video) => video.currentTime);
  let starts,
    span = 0,
    active = false,
    frame = 0,
    generation = 0;
  function render() {
    const show = (values) => (paired ? values : values.slice(0, 1)).map((t) => t.toFixed(3)).join(' / ');
    first.textContent = label('시작', 'Start') + (starts ? ' ' + show(starts) : '');
    last.textContent = label('끝', 'End') + (span ? ' ' + show(starts.map((t) => t + span)) : '');
    last.disabled = !starts;
    repeat.disabled = !span;
    repeat.textContent = active ? label('반복 정지', 'Stop loop') : label('구간 반복', 'Loop');
    repeat.setAttribute('aria-pressed', String(active));
    first.title = last.title = paired
      ? label('A / B의 현재 위치 지정', 'Set current A / B times')
      : label('현재 위치 지정', 'Set current time');
  }
  function stop(restore = false) {
    if (!active) return;
    active = false;
    generation++;
    cancelAnimationFrame(frame);
    videos().forEach((v) => v.pause());
    if (restore) seek(starts);
    render();
  }
  function reset() {
    stop();
    starts = null;
    span = 0;
    status.textContent = '';
    render();
  }
  function capture() {
    const clips = videos();
    if (clips.some((v) => !v || !Number.isFinite(v.duration) || !v.duration || v.seeking)) {
      status.textContent = label('영상 준비 후 다시 선택하세요.', 'Wait for the videos to load.');
      return false;
    }
    stop();
    clips.forEach((v) => v.pause());
    status.textContent = '';
    return true;
  }
  first.onclick = () => {
    if (!capture()) return;
    starts = times();
    span = 0;
    render();
  };
  last.onclick = () => {
    if (!capture()) return;
    span = segmentLength(
      starts,
      times(),
      videos().map((v) => v.duration),
    );
    if (!span)
      status.textContent = label(
        '각 끝을 시작보다 0.05초 이상 뒤로 지정하세요.',
        'Set each end at least 0.05 s after its start.',
      );
    render();
  };
  function loopPeak(seconds) {
    const durations = videos().map((v) => v?.duration);
    if (!Number.isFinite(seconds) || seconds < 0 || durations.some((d) => !(d >= seconds))) {
      status.textContent = label('영상 범위를 벗어난 시점입니다.', 'Time outside the clip.');
      return false;
    }
    stop();
    starts = durations.map(() => Math.max(0, seconds - 0.3));
    span = segmentLength(
      starts,
      durations.map(() => seconds + 0.3),
      durations,
    );
    render();
    if (!span) return false;
    repeat.onclick();
    return active;
  }
  repeat.onclick = () => {
    if (active) return stop(true);
    if (!capture()) return;
    active = true;
    render();
    const clips = videos();
    const id = ++generation;
    const restart = () => {
      seek(starts);
      return Promise.all(clips.map((v) => v.play()));
    };
    function fail() {
      if (generation !== id) return;
      stop();
      onError();
    }
    function tick() {
      if (generation !== id) return;
      const elapsed = clips[0].currentTime - starts[0];
      if (clips.some((v, i) => v.ended || v.currentTime - starts[i] >= span)) {
        restart().then(tick, fail);
        return;
      }
      if (clips.some((v) => v.paused)) return stop();
      const target = starts[1] + elapsed;
      if (!clips[1].seeking && Math.abs(clips[1].currentTime - target) > 0.045) clips[1].currentTime = target;
      display?.(clips[0].currentTime);
      frame = requestAnimationFrame(tick);
    }
    restart().then(tick, fail);
  };
  render();
  return { stop, reset, loopPeak, active: () => active };
}

export function player(urls, run, scene, plot, invalid, onHistory = () => {}) {
  const visual = label('외형', 'Visual');
  const collision = label('충돌 형상', 'Collision');
  const outside = label('기록 시점이 영상 범위를 벗어납니다.', 'Recorded time is outside this clip.');
  let mode = 'both',
    speed = 1;
  const host = $('stage'),
    seriesOnly = scene?.files.every((f) => !f.video) && scene.seconds != null,
    at = seriesOnly ? null : scene?.seconds;
  host.innerHTML =
    '<div class="tabline"><div class="tabs" id="modes">' +
    [label('나란히 보기', 'Both'), visual, collision, label('겹쳐 보기', 'Overlay')]
      .map((x) => '<button>' + x + '</button>')
      .join('') +
    '</div><div class="spacer"></div>' +
    btn('zoom', label('확대 보기', 'Zoom'), 'zoom') +
    btn('expand', label('영상 전체 화면', 'Full screen'), 'full') +
    '</div><div class="stage" id="pair">' +
    [visual, collision]
      .map(
        (l) =>
          '<figure><video muted playsinline preload="auto"></video><figcaption>' +
          l +
          '</figcaption></figure>',
      )
      .join('') +
    '</div><div class="meeting-segment"></div><div class="controls">' +
    btn('back', '이전 프레임', 'back') +
    btn('play', label('함께 재생', 'Play both'), 'play') +
    btn('next', '다음 프레임', 'step') +
    '<output id="clock"></output><input type="range" id="track" aria-label="' +
    label('영상 시간', 'Video time') +
    '" min="0" max="1" step="0.001" value="0"><select id="rate" aria-label="' +
    label('재생 속도', 'Speed') +
    '">' +
    [0.25, 0.5, 1, 1.5, 2].map((r) => '<option value="' + r + '">' + r + '×</option>').join('') +
    '</select>' +
    (at != null
      ? '<button id="mark" title="' +
        label('근거 시점으로 이동', 'Go to evidence') +
        '">' +
        label('근거', 'Evidence') +
        ' ' +
        at +
        ' s</button>'
      : '') +
    '</div><div id="notice" class="minor"></div>';
  const pair = $('pair'),
    [a, b] = pair.querySelectorAll('video'),
    vs = [a, b],
    track = $('track'),
    play = $('play');
  const events = run.events ?? runEvents(run.test, plot?.series, run.detail?.metrics);
  plot?.showEvents?.(events);
  const fps = run.rates?.[0] === run.rates?.[1] ? run.rates?.[0] : null;
  stepLabels($('back'), $('step'), fps);
  const releaseZoom = zoomControls(run, [pair], $('zoom'));
  const ticks = document.createElement('div');
  ticks.className = 'meeting-ticks';
  const timeline = document.createElement('div');
  timeline.className = 'meeting-timeline';
  track.before(timeline);
  timeline.append(track, ticks);
  const segment = segmentControls(
    host.querySelector('.meeting-segment'),
    () => vs,
    ([time]) => position(time),
    () => {
      $('notice').textContent = label('영상을 재생하지 못했습니다.', 'Could not play the videos.');
    },
    display,
  );
  let raf = 0,
    disposed = false,
    duration = 0;

  function setPlaying(playing) {
    play.innerHTML = icon(playing ? 'pause' : 'play');
    play.title = playing ? label('함께 멈춤', 'Pause both') : label('함께 재생', 'Play both');
    play.setAttribute('aria-label', play.title);
  }
  const pause = () => {
    segment.stop();
    vs.forEach((v) => v.pause());
    cancelAnimationFrame(raf);
  };
  a.onplay = () => setPlaying(true);
  a.onpause = () => setPlaying(false);
  const destroy = () => {
    disposed = true;
    releaseZoom();
    pause();
    for (const url of urls) if (url.startsWith('blob:')) URL.revokeObjectURL(url);
    if (plot) plot.seek = plot.jump = plot.loopPeak = plot.refreshTicks = null;
    for (const v of vs) {
      v.onended = v.onerror = v.onloadedmetadata = v.onplay = v.onpause = null;
      v.removeAttribute('src');
      v.load();
    }
  };
  function display(t) {
    track.value = t;
    $('clock').textContent = t.toFixed(3) + ' / ' + duration.toFixed(2) + ' s';
    if (!seriesOnly && plot && !plot.disposed) {
      plot.time = t;
      plot.onTime?.(t);
      plot.draw?.(t);
    }
  }
  function seek(t, exact = false) {
    if (!duration) return false;
    if (exact && (!Number.isFinite(t) || t < 0 || t > duration)) {
      $('notice').textContent = outside;
      return false;
    }
    $('notice').textContent = '';
    pause();
    position(t);
    return true;
  }
  function position(t) {
    t = Math.min(duration, Math.max(0, t));
    for (const v of vs) v.currentTime = t;
    display(t);
  }
  function tick() {
    if (disposed || segment.active()) return;
    if (a.ended || b.ended || a.currentTime >= duration) {
      pause();
      display(duration);
      return;
    }
    if (a.paused) {
      pause();
      return;
    }
    if (Math.abs(a.currentTime - b.currentTime) > 0.045 && !b.seeking) b.currentTime = a.currentTime;
    display(a.currentTime);
    raf = requestAnimationFrame(tick);
  }
  function toggle() {
    if (!duration) return;
    if (segment.active() || !a.paused) {
      pause();
      return;
    }
    if (a.ended || b.ended || a.currentTime >= duration - 0.01) seek(0);
    b.currentTime = a.currentTime;
    Promise.all(vs.map((v) => v.play()))
      .then(() => {
        if (disposed || a.paused || segment.active()) return;
        tick();
      })
      .catch(() => {
        if (!disposed && !segment.active()) pause();
      });
  }
  const modes = ['both', 'visual', 'collision', 'overlay'];
  function view() {
    const figures = pair.querySelectorAll('figure');
    figures[0].hidden = mode === 'collision';
    figures[1].hidden = mode === 'visual';
    pair.classList.toggle('single', mode !== 'both');
    pair.classList.toggle('overlay', mode === 'overlay');
    figures[0].querySelector('figcaption').textContent =
      mode === 'overlay' ? visual + ' + ' + collision : visual;
    Array.from($('modes').children).forEach((el, i) => el.setAttribute('aria-pressed', modes[i] === mode));
  }
  Array.from($('modes').children).forEach(
    (el, i) =>
      (el.onclick = () => {
        mode = modes[i];
        view();
      }),
  );
  view();
  $('full').onclick = () => pair.requestFullscreen?.();
  pair.onclick = play.onclick = toggle;
  track.oninput = () => seek(+track.value);
  $('step').onclick = () => seek(stepTime(a.currentTime, duration, fps, 1));
  $('back').onclick = () => seek(stepTime(a.currentTime, duration, fps, -1));
  if ($('mark')) $('mark').onclick = () => seek(at, true);
  $('rate').value = speed;
  $('rate').onchange = () => {
    speed = Number($('rate').value);
    vs.forEach((v) => (v.playbackRate = speed));
  };
  vs.forEach((v, i) => {
    v.onerror = () => {
      if (!disposed) {
        pause();
        $('notice').textContent = label(
          '두 영상을 불러오지 못했습니다. 팀 서버에서 실행 보기를 열어 로그인을 확인해 주세요.',
          'Could not load both videos. Open the run on the team server and check your login.',
        );
      }
    };
    v.onloadedmetadata = () => {
      if (vs.every((t) => Number.isFinite(t.duration)) && !disposed) {
        duration = Math.min(a.duration, b.duration);
        track.max = duration;
        if (plot && !seriesOnly) {
          plot.seek = seek;
          plot.jump = jump;
          plot.loopPeak = loopPeak;
          plot.updateCues?.();
        }
        drawTicks();
        if (at != null && (!Number.isFinite(at) || at < 0 || at > duration)) {
          scene = null;
          seek(0);
          invalid();
          $('mark')?.remove();
          $('notice').textContent = outside;
        } else seek(seriesOnly ? 0 : (plot?.time ?? at ?? 0));
      }
    };
    v.onended = () => {
      if (!disposed && !segment.active()) {
        pause();
        display(duration);
      }
    };
    v.src = urls[i];
    v.playbackRate = speed;
  });
  function difference(seconds) {
    if (seriesOnly) return '';
    const stage = eventStage(events, seconds);
    const key = plot?.currentMetric?.();
    if (run.test === 'pick' && ['grip_z_mm', 'z'].includes(key)) return stage;
    return [stage, peakDelta(plot?.cues ?? [], seconds, key)].filter(Boolean).join(' · ');
  }
  function drawTicks() {
    const marks = [...teamMarks(run), ...(run.marks ?? [])];
    const points = marks.flatMap((mark) =>
      mark.files
        .filter((file) => file.video)
        .map((file) => ({
          seconds: mark.seconds,
          ...markSource(mark, file, file.id === run.v ? visual : collision),
        })),
    );
    if (!seriesOnly) {
      plot?.showOffsets?.(points.filter((point) => point.seconds <= duration));
      const cues = plot?.cues ?? [];
      points.push(...cues.filter((cue) => run.test !== 'pick' || !['grip_z_mm', 'z'].includes(cue.key)));
      points.push(...eventTicks(events));
    }
    evidenceTicks(ticks, points, duration, (point) => jump(point.seconds), difference);
  }
  if (plot && !seriesOnly) plot.refreshTicks = drawTicks;
  let previous;
  function jump(seconds) {
    if (disposed || !duration) return false;
    const before = a.currentTime;
    if (!seek(seconds, true)) return false;
    previous = before;
    onHistory(true);
    return true;
  }
  function back() {
    if (previous == null || !seek(previous, true)) return false;
    previous = null;
    onHistory(false);
    return true;
  }
  function loopPeak(seconds) {
    if (disposed || !duration) return false;
    const before = a.currentTime;
    if (!segment.loopPeak(seconds)) return false;
    previous = before;
    onHistory(true);
    return true;
  }
  return {
    events,
    eventStage: (seconds) => eventStage(events, seconds),
    peakDelta: difference,
    jump,
    back,
    loopPeak,
    urls,
    pause,
    seek,
    view,
    destroy,
    time: () => (duration ? a.currentTime : (at ?? 0)),
    ready: () => duration > 0,
  };
}
