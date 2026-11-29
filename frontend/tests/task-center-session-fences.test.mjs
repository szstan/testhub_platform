import assert from 'node:assert/strict'
import { test } from 'node:test'
import { reactive } from 'vue'
import * as icons from '@element-plus/icons-vue'
import * as workflows from '../src/utils/execution-workflows.mjs'
import { deferred, loadSfcSetup } from './helpers/sfc-setup.mjs'

async function setup(t, overrides = {}, globals = {}) {
  let generation = 1
  const userStore = reactive({ user: { id: 1 }, getSessionGeneration: () => generation })
  const values = new Map()
  const apis = {
    cancelExecutionJob: async () => ({ data: {} }),
    createExecutionJob: async () => ({ data: { id: 91 } }),
    dispatchExecutionJob: async () => ({ data: { receipt: { status: 'running' } } }),
    getExecutionJobTimeline: async id => ({ data: { job: { id, status: 'pending' } } }),
    listExecutionJobs: async () => ({ data: { results: [], count: 0 } }),
    listExecutionProjects: async () => ({ data: { results: [], count: 0 } }),
    listExecutionSourceBindings: async () => ({ data: { results: [], count: 0 } }),
    getExecutionSourceCatalogItem: async () => ({ data: {} }),
    retryExecutionJob: async () => ({ data: {} }),
    ...overrides,
  }
  const h = await loadSfcSetup('src/views/executions/TaskCenter.vue', {
    '@/api/executions': apis,
    '@/stores/user': { useUserStore: () => userStore },
    '@/utils/execution-workflows.mjs': workflows,
    '@element-plus/icons-vue': icons,
    'vue-router': { useRouter: () => ({ push() {} }) },
  }, {
    window: { localStorage: {
      getItem: key => values.get(key) ?? null,
      setItem: (key, value) => values.set(key, value),
      removeItem: key => values.delete(key),
    } },
    AbortController,
    setInterval: () => 1,
    clearInterval() {},
    ...globals,
  })
  t.after(h.dispose)
  const select = () => {
    h.state.runProjects.value = [{ id: 7, name: 'QA project', can_write: true }]
    h.state.runForm.value = { project: 7, source_type: 'api', binding_id: 11 }
    h.state.runBindings.value = [{ id: 11, source_type: 'api', source_id: 'api:suite:8', can_write: true, route_configured: true }]
    h.state.selectedSource.value = { id: 'api:suite:8' }
  }
  return { ...h, values, select, switchActor() { generation += 1; userStore.user = { id: 2 } } }
}

test('a cancellation confirmed after an account switch cannot act under the replacement account', async t => {
  const confirmation = deferred()
  const cancelled = []
  const h = await setup(t, { cancelExecutionJob: async id => { cancelled.push(id); return { data: {} } } }, { confirm: () => confirmation.promise })
  const cancelling = h.state.cancelJob({ id: 91, status: 'running' })
  h.switchActor()
  confirmation.resolve(true)
  await cancelling
  assert.deepEqual(cancelled, [])
})

test('a dispatch receipt arriving after an account switch preserves recovery and cannot open the former job', async t => {
  const dispatched = deferred()
  const h = await setup(t, { dispatchExecutionJob: () => dispatched.promise })
  h.select()
  const submitting = h.state.submitExecution()
  await new Promise(resolve => setImmediate(resolve))
  assert.ok([...h.values.values()].some(value => JSON.parse(value).jobId === '91'))
  h.switchActor()
  dispatched.resolve({ data: { receipt: { status: 'running' } } })
  await submitting
  assert.ok([...h.values.values()].some(value => JSON.parse(value).jobId === '91'))
  assert.equal(h.state.timelineVisible.value, false)
  assert.equal(h.state.runSubmitting.value, false)
  assert.equal(h.messages.some(message => message.type === 'success'), false)
})

test('an unmounted task center cannot dispatch its late create response', async t => {
  const created = deferred()
  const dispatches = []
  const h = await setup(t, {
    createExecutionJob: () => created.promise,
    dispatchExecutionJob: async id => { dispatches.push(id); return { data: { receipt: { status: 'running' } } } },
  })
  h.select()
  const submitting = h.state.submitExecution()
  h.dispose()
  created.resolve({ data: { id: 91 } })
  await submitting
  assert.deepEqual(dispatches, [])
  assert.equal(h.state.timelineVisible.value, false)
})

test('older filtered job responses cannot overwrite the current result page', async t => {
  const first = deferred()
  let calls = 0
  const h = await setup(t, { listExecutionJobs: () => ++calls === 1 ? first.promise : Promise.resolve({ data: { results: [{ id: 92, status: 'passed' }], count: 1 } }) })
  const earlier = h.state.loadJobs()
  h.state.filters.value.search = 'new search'
  await h.state.loadJobs()
  first.resolve({ data: { results: [{ id: 91, status: 'passed' }], count: 1 } })
  await earlier
  assert.deepEqual(Array.from(h.state.jobs.value, row => row.id), [92])
})
