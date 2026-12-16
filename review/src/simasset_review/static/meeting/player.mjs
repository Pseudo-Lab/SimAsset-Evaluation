import { $, btn, icon } from './ui.mjs';
export function player(urls, run, scene, plot, invalid) {
  let mode = 'both',
    speed = 1;
  const host = $('stage'),
    seriesOnly = scene?.files.every((f) => !f.video) && scene.seconds != null,
    at = seriesOnly ? null : scene?.seconds;
  host.innerHTML =
    '<div class="tabline"><div class="tabs" id="modes">' +
    ['나란히 보기', '외형', '충돌 형상', '겹쳐 보기'].map((x) => '<button>' + x + '</button>').join('') +
    '</div><div class="spacer"></div>' +
    btn('zoom', '확대 보기', 'zoom') +
    btn('expand', '영상 전체 화면', 'full') +
    '</div><div class="stage" id="pair">' +
    ['외형', '충돌 형상']
      .map(
        (l) =>
          '<figure><video muted playsinline preload="auto"></video><figcaption>' +
          l +
          '</figcaption></figure>'
      )
      .join('') +
    '</div><div class="controls">' +
    btn('back', '이전 프레임', 'back') +
    btn('play', '함께 재생', 'play') +
    btn('next', '다음 프레임', 'step') +
    '<output id="clock"></output><input type="range" id="track" aria-label="영상 시간" min="0" max="1" step="0.001" value="0"><select id="rate" aria-label="재생 속도">' +
    [0.25, 0.5, 1, 1.5, 2].map((r) => '<option value="' + r + '">' + r + '×</option>').join('') +
    '</select>' +
    (at != null ? '<button id="mark" title="근거 시점으로 이동">근거 ' + at + '초</button>' : '') +
    '</div><div id="notice" class="minor"></div>';
  const pair = $('pair'),
    [a, b] = pair.querySelectorAll('video'),
    vs = [a, b],
    track = $('track'),
    play = $('play');
  let raf = 0,
    disposed = false,
    duration = 0;

  const pause = () => {
    vs.forEach((v) => v.pause());
    cancelAnimationFrame(raf);
    play.innerHTML = icon('play');
    play.setAttribute('aria-label', '함께 재생');
    play.title = '함께 재생';
  };
  const destroy = () => {
    disposed = true;
    pause();
    for (const url of urls) if (url.startsWith('blob:')) URL.revokeObjectURL(url);
    if (plot) plot.seek = null;
    for (const v of vs) {
      v.onended = v.onerror = v.onloadedmetadata = null;
      v.removeAttribute('src');
      v.load();
    }
  };
  function display(t) {
    track.value = t;
    $('clock').textContent = t.toFixed(3) + ' / ' + duration.toFixed(2) + ' s';
    if (!seriesOnly && plot && !plot.disposed) {
      plot.time = t;
      plot.draw(t);
    }
  }
  function seek(t, exact = false) {
    if (!duration) return false;
    if (exact && (!Number.isFinite(t) || t < 0 || t > duration)) {
      $('notice').textContent = '기록 시점이 영상 범위를 벗어납니다.';
      return false;
    }
    $('notice').textContent = '';
    pause();
    t = Math.min(duration, Math.max(0, t));
    for (const v of vs) v.currentTime = t;
    display(t);
    return true;
  }
  function tick() {
    if (disposed) return;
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
    if (!a.paused) {
      pause();
      return;
    }
    if (a.ended || b.ended || a.currentTime >= duration - 0.01) seek(0);
    b.currentTime = a.currentTime;
    Promise.all(vs.map((v) => v.play()))
      .then(() => {
        if (disposed || a.paused) return;
        play.innerHTML = icon('pause');
        play.title = '함께 멈춤';
        play.setAttribute('aria-label', play.title);
        tick();
      })
      .catch(() => {
        if (!disposed && !a.paused) pause();
      });
  }
  const modes = ['both', 'visual', 'collision', 'overlay'];
  function view() {
    const figures = pair.querySelectorAll('figure');
    figures[0].hidden = mode === 'collision';
    figures[1].hidden = mode === 'visual';
    pair.classList.toggle('single', mode !== 'both');
    pair.classList.toggle('overlay', mode === 'overlay');
    figures[0].querySelector('figcaption').textContent = mode === 'overlay' ? '외형 + 충돌 형상' : '외형';
    Array.from($('modes').children).forEach((el, i) => el.setAttribute('aria-pressed', modes[i] === mode));
  }
  Array.from($('modes').children).forEach(
    (el, i) =>
      (el.onclick = () => {
        mode = modes[i];
        view();
      })
  );
  view();
  function zoomView(on) {
    pair.classList.toggle('zoom', on);
    $('zoom').classList.toggle('active', on);
    $('zoom').setAttribute('aria-pressed', on);
    $('zoom').title = on ? '원래 크기' : '확대 보기';
    $('zoom').setAttribute('aria-label', $('zoom').title);
  }
  $('zoom').onclick = () => zoomView(!pair.classList.contains('zoom'));
  zoomView(run.test === 'pick' && at != null);
  $('full').onclick = () => pair.requestFullscreen?.();
  pair.onclick = play.onclick = toggle;
  track.oninput = () => seek(+track.value);
  $('step').onclick = () => seek(a.currentTime + 1 / (run.rates[0] || 30));
  $('back').onclick = () => seek(a.currentTime - 1 / (run.rates[0] || 30));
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
        $('notice').textContent =
          '두 영상을 불러오지 못했습니다. 팀 서버에서 실행 보기를 열어 로그인을 확인해 주세요.';
      }
    };
    v.onloadedmetadata = () => {
      if (vs.every((t) => Number.isFinite(t.duration)) && !disposed) {
        duration = Math.min(a.duration, b.duration);
        track.max = duration;
        if (plot && !seriesOnly) plot.seek = seek;
        if (at != null && (!Number.isFinite(at) || at < 0 || at > duration)) {
          scene = null;
          seek(0);
          invalid();
          $('mark')?.remove();
          $('notice').textContent = '기록 시점이 영상 범위를 벗어납니다.';
        } else seek(seriesOnly ? 0 : (plot?.time ?? at ?? 0));
      }
    };
    v.onended = () => {
      if (!disposed) {
        pause();
        display(duration);
      }
    };
    v.src = urls[i];
    v.playbackRate = speed;
  });
  return {
    urls,
    pause,
    seek,
    view,
    destroy,
    time: () => (duration ? a.currentTime : (at ?? 0)),
    ready: () => duration > 0,
  };
}
