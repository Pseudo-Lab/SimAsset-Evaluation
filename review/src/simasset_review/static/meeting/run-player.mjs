import { icon } from './ui.mjs';
import { eventStage } from './events.mjs';
import { mountInsets } from './inset.mjs';
import { words } from './decision-evidence.mjs';

const clamp = (value, max) => Math.min(max, Math.max(0, value));
const validDuration = (value) => Number.isFinite(value) && value > 0;

export function centerView(test) {
  return test === 'pick' ? { scale: 2.5, x: 50, y: 55 } : { scale: 2, x: 50, y: 50 };
}

export function panView(view, dx, dy, width, height) {
  if (view.scale <= 1 || !width || !height) return;
  view.x = clamp(view.x - (dx * 100) / (width * (view.scale - 1)), 100);
  view.y = clamp(view.y - (dy * 100) / (height * (view.scale - 1)), 100);
}

// The left clip supplies the shared ruler. An event can occur at different times
// in the two recordings, so apply the same elapsed interval to both anchors.
export function rulerTimes(seconds, anchors, durations) {
  return anchors.map((time, i) => clamp(time + seconds - anchors[0], durations[i]));
}

export function resumeState(columns, events, resume) {
  if (
    !resume ||
    columns[0].id !== resume.firstId ||
    columns[1].id !== resume.otherId ||
    !['v', 'c'].includes(resume.channel) ||
    !columns.every((c, i) => c[resume.channel] && c[resume.channel] === resume.artifacts?.[i]) ||
    !Array.isArray(resume.times) ||
    resume.times.length !== 2 ||
    !resume.times.every((value) => Number.isFinite(value) && value >= 0)
  )
    return null;
  const selected = events.find(
    (pair) =>
      pair[0].id === resume.selectedId && pair.every((event, i) => event.seconds === resume.eventTimes?.[i]),
  );
  const speed = [0.25, 0.5, 1, 1.5, 2].includes(resume.speed) ? resume.speed : 1;
  const zoom = resume.zoom;
  const validZoom =
    zoom &&
    Number.isFinite(zoom.scale) &&
    zoom.scale >= 1 &&
    zoom.scale <= 4 &&
    [zoom.x, zoom.y].every((value) => Number.isFinite(value) && value >= 0 && value <= 100);
  const point = zoom?.point;
  const validPoint =
    point && [point.u, point.v].every((value) => Number.isFinite(value) && value >= 0 && value <= 1);
  return {
    channel: resume.channel,
    speed,
    times: [...resume.times],
    selected: selected ?? null,
    zoom: validZoom
      ? {
          scale: zoom.scale,
          x: zoom.x,
          y: zoom.y,
          inset: Boolean(zoom.inset),
          point: validPoint ? { ...point } : null,
        }
      : null,
  };
}

export function runPlayback(columns, createVideo, render, report, initial) {
  const state = {
    channel: '',
    speed: initial?.speed ?? 1,
    times: initial?.times ?? [0, 0],
    selected: initial?.selected ?? null,
    playing: false,
  };
  let generation = 0;
  let videos = [];
  let pending = [];
  let loaded = [];
  let resumePlayback = false;
  let destroyed = false;
  const durations = () => videos.map((video) => video.duration);
  const ready = () =>
    videos.length === 2 &&
    videos.every((video, i) => loaded[i] && validDuration(video.duration) && !video.error);
  const show = () => render(state, videos, ready());
  const stop = () => {
    state.playing = false;
    videos.forEach((video) => video.pause());
    show();
  };
  function release() {
    generation++;
    for (const video of videos) {
      video.onloadedmetadata = video.ontimeupdate = video.onseeked = video.onended = video.onerror = null;
      video.pause();
      video.removeAttribute('src');
      video.load();
      video.remove();
    }
    videos = [];
  }
  function position(index, seconds) {
    const video = videos[index];
    state.times[index] = seconds;
    pending[index] = seconds;
    video.currentTime = seconds;
    if (!video.seeking && Math.abs(video.currentTime - seconds) < 0.001) pending[index] = null;
  }
  function setChannel(channel) {
    if (
      destroyed ||
      !['v', 'c'].includes(channel) ||
      state.channel === channel ||
      !columns.some((column) => column[channel])
    )
      return false;
    const paired = columns.every((column) => column[channel]);
    if (!paired) state.selected = null;
    resumePlayback = paired && (state.playing || resumePlayback);
    videos.forEach((video, i) => {
      if (pending[i] == null && validDuration(video.duration)) state.times[i] = video.currentTime;
    });
    release();
    state.channel = channel;
    state.playing = false;
    report('');
    const version = generation;
    pending = [...state.times];
    loaded = [false, false];
    videos = columns.map((column, index) => {
      const video = createVideo(index);
      video.hidden = !column[channel];
      video.controls = !paired;
      if (video.hidden) return video;
      video.playbackRate = state.speed;
      video.onloadedmetadata = () => {
        if (version !== generation || loaded[index]) return;
        if (!validDuration(video.duration)) {
          report(words('영상 길이를 확인할 수 없습니다.', 'Clip duration unavailable.'));
          return;
        }
        loaded[index] = true;
        const seconds = clamp(state.times[index], video.duration);
        if (seconds !== state.times[index]) {
          state.selected = null;
          report(words('영상 길이에 맞춰 시각을 조정했습니다.', 'Time adjusted to the clip duration.'));
        }
        position(index, seconds);
        show();
        if (resumePlayback && ready()) {
          resumePlayback = false;
          play();
        }
      };
      video.ontimeupdate = video.onseeked = () => {
        if (version !== generation || video.seeking || !loaded[index]) return;
        if (pending[index] != null && Math.abs(video.currentTime - pending[index]) > 0.001 && video.paused) {
          if (video.readyState < 2) return;
          state.selected = null;
          report(words('지정한 시각으로 이동하지 못했습니다.', 'Could not reach the requested time.'));
        }
        pending[index] = null;
        state.times[index] = video.currentTime;
        show();
      };
      video.onended = () => {
        if (version === generation) stop();
      };
      video.onerror = () => {
        if (version !== generation) return;
        stop();
        report(words('영상을 불러오지 못했습니다.', 'Could not load the clip.'));
      };
      video.src = '/api/artifacts/' + encodeURIComponent(column[channel]);
      return video;
    });
    show();
    return true;
  }
  function seek(seconds, event = null) {
    if (
      !ready() ||
      seconds.length !== 2 ||
      seconds.some((time, i) => !Number.isFinite(time) || time < 0 || time > videos[i].duration)
    )
      return false;
    stop();
    report('');
    state.selected = event;
    seconds.forEach((time, i) => position(i, time));
    show();
    return true;
  }
  function scrub(seconds) {
    const anchors = state.selected?.map((event) => event.seconds) ?? [0, 0];
    return seek(rulerTimes(seconds, anchors, durations()), state.selected);
  }
  function setSpeed(speed) {
    state.speed = speed;
    videos.forEach((video) => (video.playbackRate = speed));
    show();
  }
  async function play() {
    if (!ready()) return;
    if (state.playing) return stop();
    if (videos.some((video) => video.ended || video.currentTime >= video.duration)) seek([0, 0]);
    const version = generation;
    state.playing = true;
    show();
    try {
      await Promise.all(videos.map((video) => video.play()));
    } catch {
      if (version !== generation || !state.playing) return;
      stop();
      report(words('두 영상의 재생 상태를 확인하세요.', 'Check both videos.'));
    }
  }
  return {
    state,
    setChannel,
    seek,
    scrub,
    setSpeed,
    play,
    snapshot() {
      return {
        firstId: columns[0].id,
        otherId: columns[1].id,
        channel: state.channel,
        artifacts: columns.map((c) => c[state.channel]),
        times: videos.map((v, i) => (pending[i] == null && loaded[i] ? v.currentTime : state.times[i])),
        selectedId: state.selected?.[0].id,
        eventTimes: state.selected?.map((event) => event.seconds),
        speed: state.speed,
      };
    },
    destroy() {
      destroyed = true;
      release();
    },
  };
}

function mountZoom(host, frames, test, initial) {
  const state = initial ?? (test === 'pick' ? centerView(test) : { scale: 1, x: 50, y: 50 });
  const center = host.querySelector('.run-center');
  const original = host.querySelector('.run-original');
  const size = host.querySelector('.run-size');
  const lens = mountInsets(frames, size, state, render);
  function render() {
    size.textContent = state.scale + '×';
    original.setAttribute('aria-pressed', String(state.scale === 1));
    const preset = centerView(test);
    center.setAttribute(
      'aria-pressed',
      String(state.scale === preset.scale && state.x === preset.x && state.y === preset.y),
    );
    for (const frame of frames) {
      frame.style.setProperty('--zoom', state.scale);
      frame.style.setProperty('--pan', state.x + '% ' + state.y + '%');
      frame.classList.toggle('pannable', state.scale > 1);
      frame.tabIndex = 0;
    }
    lens.render();
  }
  const zoom = (delta) => {
    state.scale = Math.max(1, Math.min(4, state.scale + delta));
    if (state.scale === 1) state.x = state.y = 50;
    render();
  };
  original.onclick = () => {
    Object.assign(state, { scale: 1, x: 50, y: 50 });
    render();
  };
  center.onclick = () => {
    Object.assign(state, centerView(test));
    render();
  };
  size.onclick = () => zoom(state.scale === 4 ? -3 : 0.25);
  for (const frame of frames) {
    let drag;
    frame.onwheel = (event) => {
      if (!event.deltaY || event.ctrlKey || event.metaKey) return;
      event.preventDefault();
      zoom(event.deltaY < 0 ? 0.25 : -0.25);
    };
    frame.onpointerdown = (event) => {
      if (event.button !== 0 || state.inset || state.scale === 1) return;
      drag = { x: event.clientX, y: event.clientY };
      frame.setPointerCapture(event.pointerId);
    };
    frame.onpointermove = (event) => {
      if (!drag || state.inset) return;
      panView(state, event.clientX - drag.x, event.clientY - drag.y, frame.clientWidth, frame.clientHeight);
      drag = { x: event.clientX, y: event.clientY };
      render();
    };
    frame.onpointerup =
      frame.onpointercancel =
      frame.onlostpointercapture =
        () => {
          drag = null;
        };
    frame.onkeydown = (event) => {
      if (event.key === '+' || event.key === '=') zoom(0.25);
      else if (event.key === '-') zoom(-0.25);
      else {
        const change = { ArrowUp: [0, 5], ArrowDown: [0, -5], ArrowLeft: [5, 0], ArrowRight: [-5, 0] }[
          event.key
        ];
        if (!change || state.scale === 1 || state.inset) return;
        state.x = clamp(state.x - change[0], 100);
        state.y = clamp(state.y - change[1], 100);
        render();
      }
      event.preventDefault();
    };
  }
  render();
  return { ...lens, snapshot: () => ({ ...state, point: state.point && { ...state.point } }) };
}

export function mountRunPlayer(host, columns, events, resume) {
  const initial = resumeState(columns, events, resume);
  host.className = 'run-player';
  host.innerHTML =
    '<div class="run-toolbar"><div class="tabs"><button data-channel="v">' +
    words('외형', 'Visual') +
    '</button><button data-channel="c">' +
    words('충돌', 'Collision') +
    '</button></div><div class="run-view"><button class="run-original">' +
    words('전체', 'Original') +
    '</button><button class="run-center">' +
    words('중심 확대', 'Center zoom') +
    '</button><button class="run-size"></button><button class="run-full icon">' +
    icon('expand') +
    '</button></div></div><div class="run-grid"></div><div class="run-timeline">' +
    '<button class="run-play icon"></button><select aria-label="' +
    words('재생 속도', 'Playback speed') +
    '">' +
    [0.25, 0.5, 1, 1.5, 2].map((rate) => '<option value="' + rate + '">' + rate + '×</option>').join('') +
    '</select><input type="range" min="0" step="0.001" value="0" aria-label="' +
    words('왼쪽 영상 시각', 'Left clip time') +
    '"><output></output></div>' +
    '<div class="run-events"></div><div class="phase-alert" role="status"></div>';
  const find = (selector) => host.querySelector(selector);
  const grid = find('.run-grid');
  const play = find('.run-play');
  const rate = find('select');
  const track = find('input');
  const clock = find('output');
  const alert = find('.phase-alert');
  const full = find('.run-full');
  const channels = host.querySelectorAll('[data-channel]');
  const frames = columns.map((column) => {
    const frame = document.createElement('div');
    frame.className = 'run-frame';
    frame.innerHTML = '<div class="run-caption"><b></b> <span></span></div><div class="run-phase"></div>';
    frame.querySelector('b').textContent = column.label;
    grid.append(frame);
    return frame;
  });
  const lens = mountZoom(host, frames, columns[0].run.test_type, initial?.zoom);
  const buttons = events.map((pair) => {
    const button = document.createElement('button');
    button.textContent = pair[0].label + (pair.some((e) => e.estimated) ? words(' (추정)', ' (est.)') : '');
    button.title = pair.map((e) => e.seconds.toFixed(3) + ' s').join(' / ');
    button.onclick = () =>
      playback.seek(
        pair.map((event) => event.seconds),
        pair,
      );
    find('.run-events').append(button);
    return button;
  });
  let message = '';
  function render(state, videos, ready) {
    for (const button of channels)
      button.setAttribute('aria-pressed', String(button.dataset.channel === state.channel));
    play.disabled = track.disabled = !ready;
    const paired = columns.every((column) => column[state.channel]);
    find('.run-timeline').hidden = !paired;
    find('.run-events').hidden = !paired;
    for (const button of host.querySelectorAll('.run-view button:not(.run-full)')) button.disabled = !paired;
    play.title = state.playing ? words('함께 일시정지', 'Pause both') : words('함께 재생', 'Play both');
    play.setAttribute('aria-label', play.title);
    play.innerHTML = icon(state.playing ? 'pause' : 'play');
    rate.value = state.speed;
    track.max = ready ? videos[0].duration : 0;
    track.value = state.times[0];
    clock.textContent = ready
      ? state.times[0].toFixed(3) + ' / ' + videos[0].duration.toFixed(3) + ' s'
      : '—';
    const stages = frames.map((frame, i) => {
      const seconds = state.times[i];
      const available = columns[i][state.channel];
      frame.querySelector('span').textContent = available ? seconds.toFixed(3) + ' s' : '';
      const stage = eventStage(columns[i].events, seconds);
      frame.querySelector('.run-phase').textContent = !available
        ? columns[i].skipped
          ? words('검사 대상 제외', 'Skipped')
          : words('공개 영상 없음', 'No clip')
        : stage
          ? words('단계 기준 ', 'Relative to ') + stage
          : words('단계 미확인', 'Unknown phase');
      return stage && columns[i].events.findLast((event) => event.stage && event.seconds <= seconds);
    });
    const differs = ready && stages.every(Boolean) && stages[0].id !== stages[1].id;
    alert.textContent =
      message || (differs ? words('현재 두 영상의 단계가 다릅니다.', 'Stages differ.') : '');
    buttons.forEach((button, i) => {
      button.disabled = !ready || events[i].some((event, j) => event.seconds > videos[j].duration);
      button.setAttribute('aria-pressed', String(state.selected === events[i]));
    });
  }
  const playback = runPlayback(
    columns,
    (i) => {
      const video = document.createElement('video');
      video.muted = true;
      video.playsInline = true;
      video.preload = 'auto';
      video.setAttribute('aria-label', columns[i].label);
      frames[i].prepend(video);
      return video;
    },
    render,
    (text) => {
      message = text;
      alert.textContent = text;
    },
    initial,
  );
  for (const button of channels) {
    const hasPair = ['v', 'c'].some((key) => columns.every((column) => column[key]));
    button.disabled = hasPair
      ? !columns.every((column) => column[button.dataset.channel])
      : !columns.some((column) => column[button.dataset.channel]);
    button.onclick = () => playback.setChannel(button.dataset.channel);
  }
  const channel =
    initial?.channel ??
    (columns.every((column) => column.v) || !columns.every((column) => column.c) ? 'v' : 'c');
  playback.setChannel(channel) || playback.setChannel('c') || render(playback.state, [], false);
  if (!events.length)
    find('.run-events').textContent = words('공통 장면을 확인할 수 없습니다.', 'No shared event available.');
  play.onclick = playback.play;
  track.oninput = () => playback.scrub(Number(track.value));
  rate.onchange = () => playback.setSpeed(Number(rate.value));
  find('.run-size').title = words(
    '배율 변경 · 휠로 확대·축소, 드래그로 이동',
    'Zoom level · wheel to zoom, drag to pan',
  );
  full.hidden = !host.requestFullscreen;
  const onFullscreen = () => {
    const active = document.fullscreenElement === host;
    full.title = active ? words('전체 화면 닫기', 'Exit full screen') : words('전체 화면', 'Full screen');
    full.setAttribute('aria-label', full.title);
    full.innerHTML = icon(active ? 'contract' : 'expand');
  };
  onFullscreen();
  document.addEventListener('fullscreenchange', onFullscreen);
  full.onclick = async () => {
    try {
      if (document.fullscreenElement === host) await document.exitFullscreen();
      else await host.requestFullscreen();
    } catch {
      alert.textContent = words('전체 화면을 열 수 없습니다.', 'Could not open full screen.');
    }
  };
  return {
    snapshot: () => ({ ...playback.snapshot(), zoom: lens.snapshot() }),
    destroy() {
      document.removeEventListener('fullscreenchange', onFullscreen);
      lens.destroy();
      playback.destroy();
    },
  };
}
