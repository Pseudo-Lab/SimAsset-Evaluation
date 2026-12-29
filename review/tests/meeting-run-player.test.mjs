import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  runPlayback,
  resumeState,
  centerView,
  panView,
  rulerTimes,
} from '../src/simasset_review/static/meeting/run-player.mjs';

const columns = [
  { id: 'A', v: 'v1', c: 'c1' },
  { id: 'B', v: 'v2', c: 'c2' },
];
const event = [
  { id: 'lift', seconds: 2.5 },
  { id: 'lift', seconds: 1.5 },
];
function fixture(initial) {
  const media = [];
  const messages = [];
  const player = runPlayback(
    columns,
    () => {
      const video = {
        duration: 5,
        currentTime: 0,
        paused: true,
        readyState: 4,
        play() {
          this.paused = false;
          return Promise.resolve();
        },
        pause() {
          this.paused = true;
        },
        load() {},
        remove() {},
        removeAttribute() {},
      };
      media.push(video);
      return video;
    },
    () => {},
    (message) => messages.push(message),
    initial,
  );
  const ready = () => media.slice(-2).forEach((video) => video.onloadedmetadata());
  player.setChannel(initial?.channel ?? 'v');
  ready();
  return { player, media, ready, messages };
}

test('Changing channels keeps unequal event times, speed, selection and paused state', () => {
  const { player, media, ready } = fixture();
  assert.equal(player.seek([2.5, 1.5], event), true);
  player.setSpeed(0.5);
  player.setChannel('c');
  assert.equal(player.seek([0, 0]), false);
  ready();
  assert.deepEqual(
    media.slice(-2).map((v) => [v.currentTime, v.playbackRate, v.paused]),
    [
      [2.5, 0.5, true],
      [1.5, 0.5, true],
    ],
  );
  assert.equal(player.state.selected, event);
  assert.equal(player.snapshot().channel, 'c');
  player.scrub(3);
  player.scrub(3.5);
  assert.deepEqual(player.snapshot().times, [3.5, 2.5]);
  player.destroy();
});

test('Rapid channel toggles ignore old callbacks and resume only after both metadata events', async () => {
  const { player, media } = fixture();
  player.seek([2.5, 1.5], event);
  await player.play();
  media[0].currentTime = 3;
  media[1].currentTime = 2;
  player.setChannel('c');
  const stale = media[2].onloadedmetadata;
  player.setChannel('v');
  stale();
  media[4].onloadedmetadata();
  assert.equal(player.state.playing, false);
  media[5].onloadedmetadata();
  assert.equal(player.state.playing, true);
  assert.deepEqual(player.snapshot().times, [3, 2]);
  media[4].onended();
  assert.equal(player.state.playing, false);
  assert.equal(media[5].paused, true);
  player.destroy();
});

test('A shorter replacement clip clamps its time, clears the old selection and reports the adjustment', () => {
  const { player, media, ready, messages } = fixture();
  player.seek([2.5, 1.5], event);
  player.setChannel('c');
  media[2].duration = 2;
  ready();
  assert.deepEqual(player.snapshot().times, [2, 1.5]);
  assert.equal(player.state.selected, null);
  assert.ok(messages.at(-1));
  player.destroy();
});

test('Visibility restoration requires the same run and artifact IDs and revalidates event times', () => {
  const { player } = fixture();
  player.seek([2.5, 1.5], event);
  player.setSpeed(0.5);
  const snapshot = {
    ...player.snapshot(),
    zoom: { scale: 2.5, x: 48, y: 55, inset: true, point: { u: 0.5, v: 0.75 } },
  };
  const initial = resumeState(columns, [event], snapshot);
  assert.deepEqual(initial.zoom, snapshot.zoom);
  assert.equal(initial.selected, event);
  const restored = fixture(initial);
  assert.deepEqual(restored.player.snapshot().times, [2.5, 1.5]);
  assert.equal(restored.player.state.playing, false);
  assert.equal(resumeState(columns, [event], { ...snapshot, otherId: 'X' }), null);
  assert.equal(resumeState(columns, [event], { ...snapshot, artifacts: ['v1', 'wrong'] }), null);
  assert.equal(resumeState(columns, [event], { ...snapshot, eventTimes: [1, 1] }).selected, null);
  assert.equal(resumeState(columns, [event], { ...snapshot, zoom: { scale: 100, x: 50, y: 50 } }).zoom, null);
  player.destroy();
  restored.player.destroy();
});

test('Shared zoom starts below center for pick and pan remains inside the frame bounds', () => {
  const view = centerView('pick');
  assert.deepEqual(view, { scale: 2.5, x: 50, y: 55 });
  panView(view, 15, -15, 100, 100);
  assert.deepEqual(view, { scale: 2.5, x: 40, y: 65 });
  panView(view, 500, -500, 100, 100);
  assert.deepEqual(view, { scale: 2.5, x: 0, y: 100 });
  assert.deepEqual(rulerTimes(0, [2.5, 1.5], [5, 5]), [0, 0]);
  assert.deepEqual(rulerTimes(5, [1.5, 2.5], [5, 5]), [5, 5]);
});
