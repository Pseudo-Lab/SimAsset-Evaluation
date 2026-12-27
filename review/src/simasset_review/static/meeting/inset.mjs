import { words } from './decision-evidence.mjs';

// Coordinates are relative to the actual picture, excluding object-fit letterboxing.
export function pictureRect(box, width, height) {
  if (!(box.width > 0 && box.height > 0 && width > 0 && height > 0)) return null;
  const fit = Math.min(box.width / width, box.height / height);
  const w = width * fit;
  const h = height * fit;
  return { left: box.left + (box.width - w) / 2, top: box.top + (box.height - h) / 2, width: w, height: h };
}

export function picturePoint(rect, x, y) {
  if (!rect) return null;
  const u = (x - rect.left) / rect.width;
  const v = (y - rect.top) / rect.height;
  return u >= 0 && u <= 1 && v >= 0 && v <= 1 ? { u, v } : null;
}

const zoom = 4;
export function insetCrop(point, width, height, displayWidth, displayHeight, fit) {
  const w = Math.min(width, displayWidth / (zoom * fit));
  const h = Math.min(height, displayHeight / (zoom * fit));
  return {
    x: Math.max(0, Math.min(width - w, point.u * width - w / 2)),
    y: Math.max(0, Math.min(height - h, point.v * height - h / 2)),
    w,
    h,
  };
}

export function mountInsets(targets, group, state, refresh) {
  const toggle = document.createElement('button');
  toggle.type = 'button';
  toggle.className = 'meeting-inset-toggle';
  toggle.textContent = words('지점 ×4', 'Point ×4');
  toggle.title = words('영상에서 확대할 지점을 선택하세요.', 'Select a point on the video to magnify.');
  toggle.onclick = () => {
    state.inset = !state.inset;
    refresh();
    if (state.inset) targets.find((target) => target.clientWidth)?.focus();
  };
  group.before(toggle);
  const panels = targets.flatMap((target) =>
    target.id === 'pair' ? [...target.querySelectorAll('figure')] : [target],
  );
  const views = panels.map((panel) => {
    const lens = document.createElement('div');
    lens.className = 'meeting-inset';
    lens.setAttribute('aria-hidden', 'true');
    const canvas = document.createElement('canvas');
    const dot = document.createElement('span');
    dot.className = 'meeting-inset-point';
    lens.append(canvas);
    lens.hidden = dot.hidden = true;
    panel.append(lens, dot);
    return { panel, lens, canvas, dot };
  });
  const events = new AbortController();
  const options = { capture: true, signal: events.signal };
  let frame = 0;
  function draw() {
    frame = 0;
    let moving = false;
    for (const { panel, canvas, lens, dot } of views) {
      const video = panel.querySelector('video');
      const visible = state.inset && state.point && video?.readyState >= 2 && panel.clientWidth;
      lens.hidden = dot.hidden = !visible;
      if (!visible) continue;
      const { videoWidth: width, videoHeight: height } = video;
      const rect = pictureRect(video.getBoundingClientRect(), width, height);
      if (!rect) continue;
      const box = panel.getBoundingClientRect();
      const left = rect.left - box.left + state.point.u * rect.width;
      const top = rect.top - box.top + state.point.v * rect.height;
      dot.style.left = left + 'px';
      dot.style.top = top + 'px';
      lens.classList.toggle('on-left', left > box.width * 0.65 && top > box.height * 0.6);
      const displayWidth = canvas.clientWidth,
        displayHeight = canvas.clientHeight;
      if (!displayWidth || !displayHeight) continue;
      const crop = insetCrop(state.point, width, height, displayWidth, displayHeight, rect.width / width);
      const ratio = window.devicePixelRatio || 1;
      const w = Math.round(displayWidth * ratio),
        h = Math.round(displayHeight * ratio);
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
      }
      canvas.getContext('2d').drawImage(video, crop.x, crop.y, crop.w, crop.h, 0, 0, w, h);
      moving ||= !video.paused && !video.ended;
    }
    if (moving) schedule();
  }
  function schedule() {
    if (!frame && state.inset) frame = requestAnimationFrame(draw);
  }
  const observer = new ResizeObserver(schedule);
  for (const target of targets) {
    observer.observe(target);
    for (const type of ['loadeddata', 'seeked', 'play', 'pause', 'emptied', 'error']) {
      target.addEventListener(type, schedule, options);
    }
    target.addEventListener(
      'click',
      (event) => {
        if (!state.inset) return;
        event.stopImmediatePropagation();
        const video = (event.target.closest('figure') ?? target).querySelector('video');
        if (!video) return;
        const rect = pictureRect(video.getBoundingClientRect(), video.videoWidth, video.videoHeight);
        const point = picturePoint(rect, event.clientX, event.clientY);
        if (point) {
          state.point = point;
          refresh();
        }
      },
      options,
    );
    target.addEventListener(
      'keydown',
      (event) => {
        if (!state.inset) return;
        const change = {
          ArrowUp: [0, -0.01],
          ArrowDown: [0, 0.01],
          ArrowLeft: [-0.01, 0],
          ArrowRight: [0.01, 0],
        }[event.key];
        if (!change) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        const point = state.point ?? { u: 0.5, v: 0.5 };
        state.point = {
          u: Math.max(0, Math.min(1, point.u + change[0])),
          v: Math.max(0, Math.min(1, point.v + change[1])),
        };
        refresh();
      },
      options,
    );
  }
  for (const panel of panels) observer.observe(panel);
  return {
    render() {
      toggle.setAttribute('aria-pressed', String(Boolean(state.inset)));
      for (const target of targets) {
        target.classList.toggle('meeting-pointing', Boolean(state.inset));
        if (state.inset) target.tabIndex = 0;
      }
      if (state.inset && !state.point) toggle.textContent = words('지점 선택', 'Pick point');
      else toggle.textContent = words('지점 ×4', 'Point ×4');
      if (!state.inset) {
        cancelAnimationFrame(frame);
        draw();
      } else schedule();
    },
    destroy() {
      events.abort();
      observer.disconnect();
      cancelAnimationFrame(frame);
    },
  };
}
