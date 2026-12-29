import test from 'node:test'
import assert from 'node:assert/strict'
import { matchesAsset, resolveView } from '../src/simasset_review/static/engines/catalog.mjs'

const inventory = { assets: [
  {short_id: 'D00048', asset_id: 'palatial_d00048-bottle_usd', mujoco_result_asset: 'palatial_d00048-bottle'},
  {short_id: 'N00996', asset_id: 'palatial_n00996-knife_usd'},
]}
const cohorts = {
  same: [{ ID: '000076', asset: 'palatial_000076-tool_sim' }, { ID: 'D00048', asset: 'palatial_d00048-bottle' }],
  adjusted: [{ ID: '000076', asset: 'palatial_000076-tool_sim' }, { ID: 'D00219', asset: 'palatial_d00219-croissant_sim' }],
}

test('resolve explicit assets and never substitute a different variant or an unrelated video', () => {
  for (const [id, view] of [
    ['D00048', 'compare'], ['palatial_d00048-bottle_usd', 'compare'], ['000076', 'same'],
    ['d00219', 'adjusted'], ['palatial_d00219-croissant_sim', 'adjusted'], ['N00996', 'quality'],
    ['D0004', 'unknown'], ['trinix_d00048', 'unknown'], ['palatial_d00219-croissant_sim_json', 'unknown'],
    ['', 'unknown'],
  ]) assert.equal(resolveView('', id, cohorts, inventory), view)
  assert.equal(resolveView('', 'D00048', cohorts), 'same')
  assert.equal(resolveView('adjusted', '000076', cohorts, inventory), 'adjusted')
  assert.equal(matchesAsset(inventory.assets[0], 'palatial_d00048-bottle'), true)
  assert.equal(matchesAsset(inventory.assets[0], 'D00048_sim'), false)
})
