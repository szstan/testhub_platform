import { test } from 'node:test'
import assert from 'node:assert/strict'
import { loadSfcSetup } from './helpers/sfc-setup.mjs'

test('workspace discards a response after a session change and recovers without publishing unknown actions', async t => {
  let generation = 1
  let finish
  const api = { get: () => new Promise(resolve => { finish = resolve }) }
  const store = { user: { id: 11 }, getSessionGeneration: () => generation }
  const h = await loadSfcSetup('src/views/WorkInbox.vue', {
    '@/stores/user': { useUserStore: () => store }, '@/utils/api': { default: api },
  })
  t.after(h.dispose)
  const data = { actor: 11, cards: [{ key: 'reviews', count: 7 }, { key: 'other', count: 9 }] }
  const first = h.state.load()
  generation++
  finish({ data })
  await first
  assert.equal(h.state.error.value, true)
  assert.equal(h.state.cards.value.length, 0)
  const retry = h.state.load()
  finish({ data })
  await retry
  assert.equal(h.state.error.value, false)
  assert.equal(h.state.cards.value.length, 1)
  assert.equal(h.state.cards.value[0].count, 7)
})
