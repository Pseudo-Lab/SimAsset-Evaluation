import test from 'node:test'
import assert from 'node:assert/strict'
import {
  frameCrop,
  nearest,
  fmt,
  side,
  changes,
  qualityFilter,
  runMap,
  seeds,
  validateTimeline,
} from '../src/simasset_review/static/engines/model.mjs'

test('zero, undefined and strict 45 degree threshold', () => {
  assert.equal(fmt(0, 2, ' mm'), '0.00 mm')
  assert.equal(fmt(null), '–')
  assert.equal(side(45), false)
  assert.equal(side(45.0001), true)
  assert.equal(changes({ original_deg: 45, second_deg: 45.1 }), true)
  assert.equal(changes({ original_deg: null, second_deg: 45.1 }), null)
})
test('nearest frame and absent media', () => {
  const frames = [{ t: 0.42 }, { t: 0.58 }, { t: 1.4 }]
  assert.equal(
    nearest(frames, 0.59, (f) => f.t),
    frames[1],
  )
  assert.equal(nearest([], 0), null)
})
test('never replace missing repeats or blend seeds', () => {
  const r = { group: 'native', seed: 0, repeat: 1, tilt_2s_deg: 0 }
  const map = runMap({ runs: [r, { ...r, repeat: 2, tilt_2s_deg: 90 }] })
  assert.equal(seeds(map, 'native', 1)[0], false)
  assert.equal(seeds(map, 'native', 2)[0], true)
  assert.equal(seeds(map, 'native', 2)[1], null)
  assert.throws(() => runMap({ runs: [r, r] }))
})
test('verify media identity, source hash and two-second measurements', () => {
  const row = {
    group: 'native',
    seed: 1,
    repeat: 2,
    tilt_2s_deg: 45,
    z_2s_mm: 40,
    evidence: [{ sha256: 'hash' }],
  }
  const media = { ...row, csv_sha256: 'hash', points: [[2, 45, 40]] }
  validateTimeline(media, row)
  for (const diff of [
    { seed: 0 },
    { repeat: 1 },
    { group: 'mj' },
    { csv_sha256: 'other' },
    { points: [[2, null, 40]] },
    { points: [[2, 45, 41]] },
  ]) {
    assert.throws(() => validateTimeline({ ...media, ...diff }, row))
  }
})
test('asset quality matches flags, names, original IDs and proposals', () => {
  const rows = [
    {
      short_id: 'D00048',
      name: 'Bottle',
      comparison_scope: 'paired',
      proposed_for_production: true,
      quality_flags: ['flag'],
    },
    { short_id: null, name: '유리 바이알', comparison_scope: 'usd_only' },
  ]
  for (const [scope, query] of [
    ['candidate', ''],
    ['', 'd00048'],
    ['paired', 'bot'],
    ['flag', ''],
    ['usd_only', '유리'],
  ])
    assert.equal(qualityFilter(rows, scope, query).length, 1)
  assert.equal(qualityFilter(rows, 'usd_only', 'bottle').length, 0)
})

import { comparisonKeys } from '../src/simasset_review/static/engines/model.mjs'
test('align each comparison to a same-seed reference', () => {
  assert.deepEqual(comparisonKeys('native', 0, 1), ['mj-0-1', 'native-0-1'])
  assert.deepEqual(comparisonKeys('f1', 6, 1), ['native-6-1', 'f1-6-1'])
  assert.deepEqual(comparisonKeys('f1', 6, 2), ['f1-6-1', 'f1-6-2'])
})

test('the 2 s detail preserves the full view for other times or uncalibrated cameras', () => {
  const frame = { t: 2, focus: [0.625, 0.525] }
  assert.match(frameCrop(frame, false, 480, 270, true), /translate\(-148.*px, -16.*px\) scale\(2.48\)/)
  assert.equal(frameCrop({ ...frame, t: 1.5 }, false, 480, 270, true), 'none')
  assert.equal(frameCrop({ t: 2 }, false, 480, 270, true), 'none')
  assert.equal(frameCrop(frame, false, 480, 270, false), 'none')
  assert.match(frameCrop({ t: 2 }, true, 400, 300, true), /scale\(1.56\)/)
})
