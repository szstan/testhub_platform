import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { compileScript, compileTemplate, parse } from '@vue/compiler-sfc'
import * as icons from '@element-plus/icons-vue'
import { deferred, loadSfcSetup } from './helpers/sfc-setup.mjs'

const frontend = resolve(dirname(fileURLToPath(import.meta.url)), '..')

async function compileComponent(relativePath) {
  const filename = resolve(frontend, relativePath)
  const source = await readFile(filename, 'utf8')
  const { descriptor, errors } = parse(source, { filename })
  assert.deepEqual(errors, [], `${relativePath} SFC parse`)
  assert.ok(compileScript(descriptor, { id: relativePath }).content, `${relativePath} script compiles`)
  assert.ok(compileTemplate({ source: descriptor.template.content, filename, id: relativePath }).code, `${relativePath} template compiles`)
  return source
}

const plain = value => JSON.parse(JSON.stringify(value))

function makeStorage() {
  const values = new Map()
  return {
    values,
    getItem: key => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, String(value)),
    removeItem: key => values.delete(key),
  }
}

function taskCenterApis(overrides = {}) {
  return {
    cancelExecutionJob: async () => ({ data: {} }),
    createExecutionJob: async () => ({ data: { id: 91 } }),
    dispatchExecutionJob: async () => ({ data: { receipt: { status: 'running', supported: true } } }),
    getExecutionJobTimeline: async id => ({ data: { job: { id, status: 'running' }, attempts: [], steps: [], artifacts: [] } }),
    listExecutionJobs: async () => ({ data: { results: [], count: 0 } }),
    listExecutionProjects: async () => ({ data: { results: [{ id: 7, name: 'QA project', can_write: true }], count: 1 } }),
    listExecutionSourceBindings: async () => ({ data: { results: [], count: 0 } }),
    listExecutionSourceCatalog: async () => ({ data: { sources: [] } }),
    getExecutionSourceCatalogItem: async () => ({ data: { source: null, sources: [] } }),
    retryExecutionJob: async () => ({ data: {} }),
    ...overrides,
  }
}

async function createTaskCenter({ apis = {}, storage = makeStorage(), intervals = [], userStore = { user: { id: 1 }, getSessionGeneration: () => 1 } } = {}) {
  const sourceBinding = {
    id: 11,
    project: 7,
    can_write: true,
    source_type: 'api',
    source_id: 'api:suite:8',
    source_project_id: '42',
    source_reference: { canonical: 'api:suite:8' },
    metadata: { environment: 'staging' },
    enabled: true,
    route_configured: true,
    executor_status: 'ready',
  }
  const nativeSource = {
    id: 'api:suite:8',
    label: 'Orders suite (suite)',
    environment: { id: 5, name: 'staging-native' },
  }
  const h = await loadSfcSetup('src/views/executions/TaskCenter.vue', {
    '@/api/executions': taskCenterApis(apis),
    '@/utils/execution-workflows.mjs': await import('../src/utils/execution-workflows.mjs'),
    '@/stores/user': { useUserStore: () => userStore },
    '@element-plus/icons-vue': {
      DocumentCopy: icons.DocumentCopy,
      Plus: icons.Plus,
      Refresh: icons.Refresh,
      Search: icons.Search,
    },
    'vue-router': { useRouter: () => ({ push() {} }) },
  }, {
    window: { localStorage: storage },
    crypto: globalThis.crypto,
    AbortController,
    setInterval: callback => { intervals.push(callback); return intervals.length },
    clearInterval() {},
  })
  await h.mount()
  return { ...h, storage, intervals, sourceBinding, nativeSource }
}

async function selectRunSource(h) {
  await h.state.openRunDialog()
  h.state.runForm.value.project = 7
  await h.state.changeRunProject()
  h.state.runForm.value.binding_id = h.sourceBinding.id
  await h.state.selectRunBinding()
}

const timelineResponse = (id, status, details = {}) => ({
  data: {
    job: { id, status, final_status: status === 'passed' ? 'passed' : null, ...details },
    attempts: [], steps: [], artifacts: [],
  },
})

test('Task Center retries the persisted create/dispatch operation and refreshes an open timeline to terminal evidence', async t => {
  const taskCenterSfc = await compileComponent('src/views/executions/TaskCenter.vue')
  assert.match(taskCenterSfc, /import \{ DocumentCopy, Plus, Refresh, Search \} from '@element-plus\/icons-vue'/)
  assert.equal('Copy' in icons, false)
  const storage = makeStorage()
  const intervals = []
  const createCalls = []
  const dispatchCalls = []
  const timelineCalls = []
  const projectCalls = []
  const bindingCalls = []
  let jobListCall = 0
  let dispatchCount = 0
  const apis = taskCenterApis({
    createExecutionJob: async (...args) => { createCalls.push(args); return { data: { id: 91 } } },
    dispatchExecutionJob: async (...args) => {
      dispatchCalls.push(args)
      dispatchCount += 1
      if (dispatchCount === 1) throw new Error('connection closed before response')
      return { data: { receipt: { status: 'running', supported: true } } }
    },
    getExecutionJobTimeline: async id => {
      timelineCalls.push(id)
      if (timelineCalls.length === 1) return timelineResponse(id, 'pending')
      if (timelineCalls.length === 2) return timelineResponse(id, 'running')
      return timelineResponse(id, 'passed', { final_result: { passed: 3 } })
    },
    listExecutionJobs: async params => {
      jobListCall += 1
      return { data: {
        results: jobListCall >= 3 ? [{ id: 91, status: 'passed' }] : jobListCall === 2 ? [{ id: 91, status: 'running' }] : [],
        count: jobListCall > 1 ? 1 : 0,
      } }
    },
    listExecutionProjects: async params => {
      projectCalls.push(params)
      return { data: { results: [{ id: 7, name: 'QA project', can_write: true }], count: 1 } }
    },
    listExecutionSourceBindings: async params => {
      bindingCalls.push(params)
      return { data: { results: [h.sourceBinding], count: 1 } }
    },
    getExecutionSourceCatalogItem: async params => {
      assert.equal(params.source_id, 'api:suite:8')
      assert.equal(params.source_project_id, '42')
      assert.equal('limit' in params, false, 'bound sources are resolved directly rather than scanning one catalog page')
      return { data: { source: h.nativeSource, has_more_sources: false } }
    },
  })
  const h = await createTaskCenter({ apis, storage, intervals })
  t.after(h.dispose)

  await selectRunSource(h)
  assert.equal(h.state.selectedSource.value.environment.name, 'staging-native')
  assert.equal(h.state.ignoredApiEnvironmentMetadata.value, 'staging')
  assert.equal(h.state.bindingReadiness.value, 'ready')
  assert.equal(h.state.canSubmitRun.value, true)
  assert.deepEqual(plain(projectCalls[0]), { page_size: 100, page: 1 })
  assert.equal(bindingCalls[0].project, 7)
  assert.equal(bindingCalls[0].source_type, 'api')
  assert.equal(bindingCalls[0].enabled, true)

  await h.state.submitExecution()
  assert.match(h.state.runSubmissionError.value, /connection closed/)
  assert.equal(createCalls.length, 1)
  const pending = JSON.parse([...storage.values.values()][0])
  assert.equal(pending.jobId, '91')

  await h.state.submitExecution()
  assert.equal(createCalls.length, 1, 'a saved job ID prevents another create')
  assert.deepEqual(dispatchCalls.map(([id]) => String(id)), ['91', '91'])
  assert.equal(pending.key, createCalls[0][1].headers['Idempotency-Key'])
  assert.equal(dispatchCalls[0].length, 1, 'dispatch relies on the backend job/attempt reservation rather than an unsupported header')
  assert.equal(storage.values.size, 0, 'a confirmed receipt clears the pending operation')
  assert.equal(h.state.runSubmissionError.value, '')
  assert.equal(h.state.timeline.value.job.status, 'running')

  await h.state.pollOnce()
  assert.equal(timelineCalls.length, 3, 'polling refreshes the selected detail after the list refresh')
  assert.equal(h.state.timeline.value.job.final_status, 'passed')
  assert.deepEqual(h.state.timeline.value.job.final_result, { passed: 3 })
  assert.ok(intervals.length > 0, 'the in-progress detail scheduled polling')
  assert.equal(icons.DocumentCopy, (await import('@element-plus/icons-vue')).DocumentCopy)
  assert.equal('Copy' in icons, false)
})

test('Task Center displays unsupported route readiness and returns the backend unsupported receipt', async t => {
  const messages = []
  const binding = {
    id: 12,
    project: 7,
    can_write: true,
    source_type: 'api',
    source_id: 'api:suite:8',
    source_project_id: '42',
    metadata: {},
    enabled: true,
    route_configured: false,
    executor_status: 'unsupported',
  }
  const apis = taskCenterApis({
    listExecutionSourceBindings: async () => ({ data: { results: [binding], count: 1 } }),
    getExecutionSourceCatalogItem: async () => ({ data: { source: { id: 'api:suite:8', label: 'Orders suite', environment: { name: 'native' } } } }),
    dispatchExecutionJob: async () => {
      throw Object.assign(new Error('Unsupported route'), {
        response: { data: { receipt: { status: 'unsupported', supported: false, message: 'No route configured' } } },
      })
    },
    getExecutionJobTimeline: async id => timelineResponse(id, 'unsupported'),
  })
  const storage = makeStorage()
  const h = await loadSfcSetup('src/views/executions/TaskCenter.vue', {
    '@/api/executions': apis,
    '@/utils/execution-workflows.mjs': await import('../src/utils/execution-workflows.mjs'),
    '@/stores/user': { useUserStore: () => ({ user: { id: 1 }, getSessionGeneration: () => 1 }) },
    '@element-plus/icons-vue': { DocumentCopy: icons.DocumentCopy, Plus: icons.Plus, Refresh: icons.Refresh, Search: icons.Search },
    'vue-router': { useRouter: () => ({ push() {} }) },
    'element-plus': {
      ElMessage: {
        error: text => messages.push(['error', text]),
        warning: text => messages.push(['warning', text]),
        success: text => messages.push(['success', text]),
      },
      ElMessageBox: { confirm: async () => true },
    },
  }, {
    window: { localStorage: storage },
    crypto: globalThis.crypto,
    AbortController,
    setInterval: () => 1,
    clearInterval() {},
  })
  t.after(h.dispose)
  await h.mount()
  h.state.runForm.value.project = 7
  await h.state.changeRunProject()
  h.state.runForm.value.binding_id = binding.id
  await h.state.selectRunBinding()

  assert.equal(h.state.bindingReadiness.value, 'unsupported')
  assert.equal(h.state.canSubmitRun.value, true, 'an unsupported route may be submitted to return an explicit receipt')
  await h.state.submitExecution()
  assert.deepEqual(messages.find(([kind]) => kind === 'warning'), ['warning', 'No route configured'])
  assert.equal(storage.values.size, 0)
})

test('Task Center isolates persisted submissions by actor while keeping same-actor reload recovery', async t => {
  const storage = makeStorage()
  const creates = []
  const dispatches = []
  let nextId = 90
  const make = async actorId => {
    const h = await createTaskCenter({
      storage,
      userStore: { user: { id: actorId }, getSessionGeneration: () => 1 },
      apis: {
        listExecutionSourceBindings: async () => ({ data: { results: [h.sourceBinding], count: 1 } }),
        getExecutionSourceCatalogItem: async () => ({ data: { source: h.nativeSource } }),
        createExecutionJob: async (_payload, config) => {
          creates.push({ actorId, key: config.headers['Idempotency-Key'] })
          return { data: { id: ++nextId } }
        },
        getExecutionJobTimeline: async id => timelineResponse(id, 'pending'),
        dispatchExecutionJob: async id => { dispatches.push({ actorId, id: String(id) }); throw new Error('dispatch connection lost') },
      },
    })
    t.after(h.dispose)
    await selectRunSource(h)
    return h
  }
  const alice = await make(1)
  await alice.state.submitExecution()
  const bob = await make(2)
  await bob.state.submitExecution()
  assert.equal(creates.length, 2, 'the second actor creates their own job rather than dispatching another actor’s saved job')
  assert.notEqual(creates[0].key, creates[1].key)
  assert.deepEqual(dispatches, [{ actorId: 1, id: '91' }, { actorId: 2, id: '92' }])
  const aliceReloaded = await make(1)
  await aliceReloaded.state.submitExecution()
  assert.equal(creates.length, 2, 'the same actor still resumes after a page reload')
  assert.deepEqual(dispatches.at(-1), { actorId: 1, id: '91' })
})

test('Task Center fences a late create response after an authentication session changes', async t => {
  const pending = deferred()
  const storage = makeStorage()
  const dispatches = []
  let generation = 1
  const userStore = { user: { id: 1 }, getSessionGeneration: () => generation }
  const h = await createTaskCenter({
    storage, userStore,
    apis: {
      listExecutionSourceBindings: async () => ({ data: { results: [h.sourceBinding], count: 1 } }),
      getExecutionSourceCatalogItem: async () => ({ data: { source: h.nativeSource } }),
      createExecutionJob: () => pending.promise,
      dispatchExecutionJob: async id => { dispatches.push(id); return { data: { receipt: { status: 'running' } } } },
    },
  })
  t.after(h.dispose)
  await selectRunSource(h)
  const submitting = h.state.submitExecution()
  generation += 1
  pending.resolve({ data: { id: 91 } })
  await submitting
  assert.deepEqual(dispatches, [], 'a response from the prior login must not dispatch with the new session')
  assert.equal([...storage.values.values()].some(value => JSON.parse(value).jobId), false, 'late responses must not overwrite persisted recovery state')
  assert.equal(h.state.timelineVisible.value, false)
})

test('Source Bindings searches scoped native projects and sources and saves canonical catalog selections', async t => {
  const calls = []
  const created = []
  const apis = {
    createExecutionSourceBinding: async payload => { created.push(payload); return { data: { id: 50 } } },
    disableExecutionSourceBinding: async () => ({ data: {} }),
    listExecutionProjects: async () => ({ data: { results: [{ id: 7, name: 'QA project', can_write: true }], count: 1 } }),
    listExecutionSourceBindings: async () => ({ data: { results: [], count: 0 } }),
    listExecutionSourceCatalog: async params => {
      calls.push(params)
      if (!params.source_project_id) return { data: {
        projects: [{ id: 42, name: 'Native API project' }],
        has_more_projects: params.search === 'native',
      } }
      return { data: {
        sources: [{ id: 'api:suite:8', label: 'Orders suite (suite)', environment: { id: 5, name: 'staging-native' } }],
        has_more_sources: false,
      } }
    },
    updateExecutionSourceBinding: async () => ({ data: {} }),
  }
  const h = await loadSfcSetup('src/views/executions/SourceBindings.vue', { '@/api/executions': apis })
  t.after(h.dispose)
  await h.mount()
  await h.state.openCreate()
  await h.state.searchCatalogProjects('native')
  h.state.form.value.project = 7
  h.state.form.value.source_project_id = '42'
  await h.state.changeSourceProject()
  await h.state.searchCatalogSources('Orders')
  h.state.form.value.source_id = 'api:suite:8'
  h.state.form.value.metadataText = '{"environment":"staging"}'

  assert.ok(calls.some(params => params.source_type === 'api' && params.search === 'native'))
  assert.ok(calls.some(params => params.source_project_id === '42' && params.search === 'Orders'))
  assert.equal(h.state.selectedSource.value.environment.name, 'staging-native')
  const source = await compileComponent('src/views/executions/SourceBindings.vue')
  assert.ok(source.includes('Binding metadata is descriptive only. It does not override native source settings or the API suite environment.'))

  await h.state.save()
  assert.deepEqual(plain(created[0]), {
    project: 7,
    source_type: 'api',
    source_id: 'api:suite:8',
    source_project_id: '42',
    metadata: { environment: 'staging' },
    enabled: true,
  })
})
