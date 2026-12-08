import assert from 'node:assert/strict'
import { afterEach, test } from 'node:test'
import { deferred, loadSfcSetup, plain } from './helpers/sfc-setup.mjs'
import * as pendingIdentity from '../src/utils/api-case-pending-identity.mjs'

const instances = []
afterEach(() => instances.splice(0).forEach(instance => instance.dispose()))

function executionFingerprint(revision = 0) {
  return `${'0'.repeat(56)}${Number(revision).toString(16).padStart(8, '0')}`
}

function savedCase(revision = 0) {
  return {
    id: 55,
    project: 7,
    name: 'Saved editor case',
    description: '',
    preconditions: '',
    expected_result: '',
    priority: 'medium',
    status: 'active',
    tags: [],
    variables: { token: 'private-variable' },
    environment: 5,
    stop_on_failure: true,
    linked_testcase: null,
    steps: [],
    execution_fingerprint: executionFingerprint(revision),
  }
}

test('editor starts a fresh attempt on the first retry after a persisted broker failure', async () => {
  let submits = 0
  const failure = { id: 301, project: 7, test_case: 55, executed_by: { id: 1 }, status: 'FAILED', end_time: '2026-12-08T00:00:00Z', error_message: 'Broker unavailable' }
  const h = await setupEditor({ execute: async () => {
    if (++submits === 1) throw Object.assign(new Error('503'), { response: { status: 503, data: failure } })
    return response({ id: 302, status: 'PENDING' })
  } })
  await h.mount()
  await h.state.runCase()
  assert.equal(h.state.currentExecution.value?.id, 301)
  assert.equal(h.state.showRunPanel.value, true)
  assert.equal(h.state.showHistory.value, false)
  assert.equal(h.state.pageError.value, 'Broker unavailable')
  await h.state.runCase()
  const submissions = h.calls.filter(call => call.method === 'execute')
  assert.equal(submissions.length, 2)
  assert.notEqual(submissions[0].data.idempotency_key, submissions[1].data.idempotency_key)
  assert.equal(h.state.currentExecution.value.id, 302)
})

test('editor preserves the retry key for unconfirmed or differently scoped 503 payloads', async () => {
  for (const data of [
    { detail: 'Gateway unavailable' },
    { id: 301, project: 7, test_case: 55, executed_by: { id: 1 }, status: 'RUNNING', end_time: null },
    { id: 301, project: 8, test_case: 55, executed_by: { id: 1 }, status: 'FAILED', end_time: '2026-12-08T00:00:00Z' },
    { id: 301, project: 7, test_case: 56, executed_by: { id: 1 }, status: 'FAILED', end_time: '2026-12-08T00:00:00Z' },
    { id: 301, project: 7, test_case: 55, executed_by: { id: 2 }, status: 'FAILED', end_time: '2026-12-08T00:00:00Z' },
  ]) {
    let submits = 0
    const h = await setupEditor({ execute: async () => {
      if (++submits === 1) throw Object.assign(new Error('503'), { response: { status: 503, data } })
      return response({ id: 302, status: 'PENDING' })
    } })
    await h.mount()
    await h.state.runCase()
    assert.equal(h.state.showHistory.value, true)
    assert.equal(h.state.currentExecution.value, null)
    await h.state.runCase()
    const submissions = h.calls.filter(call => call.method === 'execute')
    assert.equal(submissions[0].data.idempotency_key, submissions[1].data.idempotency_key)
  }
})

function createSessionStorage() {
  const values = new Map()
  return {
    getItem(key) { return values.has(key) ? values.get(key) : null },
    setItem(key, value) { values.set(key, String(value)) },
    values,
  }
}

function response(value) { return { data: value } }

async function setupEditor({ getCase = () => savedCase(), execute = async () => response({ id: 301, status: 'PENDING' }), actorId = 1, storage = createSessionStorage() } = {}) {
  const calls = []
  let contextReads = 0
  const api = {
    get: async url => {
      if (url === '/api-testing/projects/') return response([{ id: 7, name: 'HTTP project', project_type: 'HTTP' }])
      if (url === '/api-testing/requests/') return response([{ id: 31, collection: 41, name: 'Login', method: 'POST', url: '/login', request_type: 'HTTP' }])
      if (url === '/api-testing/environments/') return response([{ id: 5, name: 'QA', scope: 'LOCAL', project: 7 }])
      if (url === '/testcases/') return response([])
      throw new Error(`Unexpected GET ${url}`)
    },
  }
  const methods = {
    listApiTestCases: async () => response({ count: 0, results: [] }),
    getApiTestCase: async id => {
      calls.push({ method: 'context', id })
      const result = await getCase(id, ++contextReads)
      return result?.data === undefined ? response(result) : result
    },
    createApiTestCase: async data => response({ id: 201, ...plain(data) }),
    updateApiTestCase: async (id, data) => response({ id, ...plain(data) }),
    deleteApiTestCase: async () => response({}),
    duplicateApiTestCase: async () => response({ id: 202 }),
    executeApiTestCase: async (id, data) => {
      calls.push({ method: 'execute', id, data: plain(data) })
      return execute(id, data)
    },
    getApiCaseExecution: async id => response({ id, status: 'COMPLETED' }),
    cancelApiCaseExecution: async id => response({ id, status: 'CANCELLED', cancel_requested: true }),
    getApiTestCaseExecutions: async () => response({ count: 0, results: [] }),
  }
  const route = { params: { id: '55' }, query: {} }
  const userStore = { user: actorId == null ? null : { id: actorId } }
  const memory = new Map()
  const instance = await loadSfcSetup('src/views/api-testing/ApiTestCaseEditor.vue', {
    '@/utils/api': { default: api },
    '@/api/api-test-cases': methods,
    '@/utils/api-test-case-pagination.mjs': { fetchAllApiPages: async (get, url, params) => {
      if (url === '/api-testing/projects/') return (await get(url, params)).data
      if (url === '/api-testing/requests/') return (await get(url, params)).data
      if (url === '/api-testing/environments/') return (await get(url, params)).data
      if (url === '/testcases/') return (await get(url, params)).data
      throw new Error(`Unexpected paged GET ${url}`)
    } },
    '@/utils/api-case-pending-identity.mjs': {
      apiCaseExecutionFingerprint: pendingIdentity.apiCaseExecutionFingerprint,
      apiCaseExecutionRetryFingerprint: pendingIdentity.apiCaseExecutionRetryFingerprint,
      createApiCasePendingIdentityStore: () => pendingIdentity.createApiCasePendingIdentityStore({ storage: () => storage, memory }),
    },
    '@/stores/user': { useUserStore: () => userStore },
    './components/AssertionEditor.vue': { default: {} },
    './components/ApiCaseRunPanel.vue': { default: {} },
    './components/ApiCaseExecutionHistory.vue': { default: {} },
    'vue-router': { useRoute: () => route, useRouter: () => ({ push: async () => {}, replace: async () => {} }) },
  })
  instances.push(instance)
  return { ...instance, calls, route, userStore, storage, pendingStore: pendingIdentity.createApiCasePendingIdentityStore({ storage: () => storage, memory }) }
}

test('editor rejects changed server execution context instead of running a stale page', async () => {
  let current = savedCase(0)
  const instance = await setupEditor({ getCase: async () => current })
  await instance.mount()
  current = savedCase(1)

  await instance.state.runCase()

  assert.equal(instance.calls.filter(call => call.method === 'context').length, 2)
  assert.equal(instance.calls.some(call => call.method === 'execute'), false)
  assert.equal(instance.state.pageError.value, '用例执行配置已变化，请刷新用例后再执行。')
  assert.equal(instance.storage.values.size, 0)
})

test('editor includes the fresh authoritative fingerprint in its execute payload', async () => {
  const current = savedCase(3)
  const instance = await setupEditor({ getCase: async () => current })
  await instance.mount()

  await instance.state.runCase()

  const call = instance.calls.find(item => item.method === 'execute')
  assert.ok(call)
  assert.equal(call.data.execution_fingerprint, current.execution_fingerprint)
  assert.equal(call.data.environment_id, 5)
  assert.deepEqual(call.data.variables, current.variables)
})

test('editor uncertain retry identity survives component reload without persisting case inputs', async () => {
  const storage = createSessionStorage()
  const first = await setupEditor({ storage, execute: async () => { throw new Error('response lost') } })
  await first.mount()
  await first.state.runCase()

  const records = JSON.parse([...storage.values.values()][0])
  const firstKey = records[0].key
  assert.deepEqual(Object.keys(records[0]).sort(), ['actorId', 'caseId', 'fingerprint', 'key', 'projectId'])
  assert.doesNotMatch(JSON.stringify(records), /private-variable|token/)

  const second = await setupEditor({ storage })
  await second.mount()
  await second.state.runCase()

  const retry = second.calls.find(call => call.method === 'execute')
  assert.equal(retry.data.idempotency_key, firstKey)
  assert.equal(retry.data.execution_fingerprint, executionFingerprint())
  assert.equal(second.state.currentExecution.value.status, 'PENDING')
})

test('editor stops before submission when actor or route changes during context lookup', async () => {
  for (const change of ['actor', 'route']) {
    const context = deferred()
    const instance = await setupEditor({ getCase: (_id, read) => read === 1 ? savedCase() : context.promise })
    await instance.mount()
    const run = instance.state.runCase()
    if (change === 'actor') instance.userStore.user.id = 2
    else instance.route.params.id = '56'
    context.resolve(response(savedCase()))
    await run

    assert.equal(instance.calls.some(call => call.method === 'execute'), false)
    assert.equal(instance.storage.values.size, 0)
    assert.equal(instance.state.running.value, false)
  }
})

test('late definitive editor response cannot clear a replacement pending identity', async () => {
  const pending = deferred()
  const started = deferred()
  const instance = await setupEditor({ execute: async () => { started.resolve(); return pending.promise } })
  await instance.mount()
  const run = instance.state.runCase()
  await started.promise

  const retryFingerprint = await pendingIdentity.apiCaseExecutionRetryFingerprint(executionFingerprint(), {
    environmentId: 5,
    variables: { token: 'private-variable' },
  })
  const identity = { actorId: '1', projectId: '7', caseId: '55', fingerprint: retryFingerprint }
  const submittedKey = instance.calls.find(call => call.method === 'execute').data.idempotency_key
  assert.equal(instance.pendingStore.get(identity), submittedKey)
  assert.equal(instance.pendingStore.forget(identity, submittedKey), true)
  instance.pendingStore.remember(identity, 'replacement-key')

  pending.reject(Object.assign(new Error('conflict'), { response: { status: 409, data: { detail: 'rejection-409' } } }))
  await run

  assert.equal(instance.pendingStore.get(identity), 'replacement-key')
  assert.equal(instance.state.pageError.value, 'rejection-409')
  assert.equal(instance.state.showHistory.value, false)
})

test('late accepted editor response is scoped to its original actor and clears only that identity', async () => {
  const pending = deferred()
  const started = deferred()
  const instance = await setupEditor({ execute: async () => { started.resolve(); return pending.promise } })
  await instance.mount()
  const run = instance.state.runCase()
  await started.promise
  instance.userStore.user.id = 2
  pending.resolve(response({ id: 301, status: 'PENDING' }))
  await run

  assert.equal(instance.state.showRunPanel.value, false)
  assert.equal(instance.state.currentExecution.value, null)
  assert.deepEqual(JSON.parse([...instance.storage.values.values()][0]), [])
})

test('retry fingerprint uses real WebCrypto and TextEncoder with stable, scoped inputs', async () => {
  assert.equal(typeof globalThis.TextEncoder, 'function')
  assert.equal(typeof globalThis.crypto?.subtle?.digest, 'function')
  const fingerprint = executionFingerprint(9)
  const first = await pendingIdentity.apiCaseExecutionRetryFingerprint(fingerprint, {
    environmentId: 5,
    variables: { alpha: 1, nested: { beta: true, gamma: 'value' } },
  })
  const reordered = await pendingIdentity.apiCaseExecutionRetryFingerprint(fingerprint, {
    environmentId: '5',
    variables: { nested: { gamma: 'value', beta: true }, alpha: 1 },
  })
  const differentEnvironment = await pendingIdentity.apiCaseExecutionRetryFingerprint(fingerprint, {
    environmentId: 6,
    variables: { alpha: 1, nested: { beta: true, gamma: 'value' } },
  })
  const differentVariables = await pendingIdentity.apiCaseExecutionRetryFingerprint(fingerprint, {
    environmentId: 5,
    variables: { alpha: 2 },
  })

  assert.match(first, /^[0-9a-f]{64}$/)
  assert.equal(reordered, first)
  assert.notEqual(differentEnvironment, first)
  assert.notEqual(differentVariables, first)
})
