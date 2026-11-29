import assert from 'node:assert/strict'
import test from 'node:test'
import { nextTick, reactive } from 'vue'
import { deferred, loadSfcSetup } from './helpers/sfc-setup.mjs'

async function panel(t, api) {
  const props = reactive({ visible: true, execution: { id: 1, status: 'RUNNING' }, pollIntervalMs: 1200, pollLimit: 60 })
  const h = await loadSfcSetup('src/views/api-testing/components/ApiCaseRunPanel.vue', {
    '@/api/api-test-cases': { getApiCaseExecution: async id => ({ data: { id, status: 'RUNNING' } }), ...api }
  }, {}, props)
  t.after(h.dispose)
  await nextTick()
  return { ...h, input: props }
}

test('old cancellation failure cannot contaminate a new execution or clear its active request', async t => {
  const old = deferred()
  const current = deferred()
  const calls = []
  const h = await panel(t, { cancelApiCaseExecution: id => { calls.push(id); return id === 1 ? old.promise : current.promise } })
  const first = h.state.cancelExecution()
  h.input.execution = { id: 2, status: 'RUNNING' }
  await nextTick()
  const second = h.state.cancelExecution()
  assert.deepEqual(calls, [1, 2])
  old.reject(new Error('Old execution failed'))
  await first
  assert.equal(h.state.canceling.value, true)
  assert.equal(h.state.pollError.value, '')
  assert.equal(h.events.some(([name]) => name === 'poll-error'), false)
  current.resolve({ data: { id: 2, status: 'CANCELLED' } })
  await second
  assert.equal(h.state.currentExecution.value.id, 2)
  assert.equal(h.state.currentExecution.value.status, 'CANCELLED')
  assert.equal(h.state.canceling.value, false)
  assert.deepEqual(h.events.filter(([name]) => name === 'terminal').map(([, value]) => value.id), [2])
})

test('closing a panel invalidates an outstanding cancellation ACK', async t => {
  const gate = deferred()
  const h = await panel(t, { cancelApiCaseExecution: () => gate.promise })
  const cancelling = h.state.cancelExecution()
  h.input.visible = false
  await nextTick()
  gate.resolve({ data: { id: 1, status: 'CANCELLED' } })
  await cancelling
  assert.equal(h.events.some(([name]) => name === 'terminal' || name === 'update:execution'), false)
  assert.equal(h.state.canceling.value, false)
})

test('failed cancellation keeps the execution running and permits recovery through polling', async t => {
  let reads = 0
  const h = await panel(t, {
    cancelApiCaseExecution: async () => { throw new Error('Cannot cancel now') },
    getApiCaseExecution: async id => { reads += 1; return { data: { id, status: 'COMPLETED' } } }
  })
  await h.state.cancelExecution()
  assert.equal(h.state.currentExecution.value.status, 'RUNNING')
  assert.equal(h.state.pollError.value, 'Cannot cancel now')
  assert.equal(h.state.canceling.value, false)
  h.timers[0]()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(reads, 1)
  assert.equal(h.state.currentExecution.value.status, 'COMPLETED')
  assert.equal(h.state.pollError.value, '')
})

test('a poll already in flight cannot undo an acknowledged cancellation', async t => {
  const gate = deferred()
  const h = await panel(t, {
    getApiCaseExecution: () => gate.promise,
    cancelApiCaseExecution: async id => ({ data: { id, status: 'CANCELLED', cancel_requested: true } })
  })
  h.timers[0]()
  await new Promise(resolve => setImmediate(resolve))
  await h.state.cancelExecution()
  gate.resolve({ data: { id: 1, status: 'RUNNING' } })
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(h.state.currentExecution.value.status, 'CANCELLED')
  assert.equal(h.events.filter(([name]) => name === 'terminal').length, 1)
})
