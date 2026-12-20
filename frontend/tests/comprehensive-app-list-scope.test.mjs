import assert from 'node:assert/strict'
import { test } from 'node:test'
import { deferred, loadSfcSetup, plain } from './helpers/sfc-setup.mjs'
import * as deviceExecution from '../src/utils/app-automation-device-execution.mjs'

const response = (id, wrapped = false) => {
  const body = { count: 1, results: [{ id, name: `Case ${id}` }] }
  return { data: wrapped ? { success: true, data: body } : body }
}

async function view(t, getTestCaseList) {
  const store = { user: { id: 1 }, getSessionGeneration: () => 1 }
  const calls = []
  const h = await loadSfcSetup('src/views/app-automation/test-cases/TestCaseList.vue', {
    '@element-plus/icons-vue': { Refresh: {}, Search: {} },
    '@/utils/app-automation-helpers': { getExecutionStatusType: value => value, getExecutionStatusText: value => value, getDisplayStatus: () => ({ type: 'info', text: 'owned' }), formatDateTime: value => value },
    '@/utils/app-automation-device-execution.mjs': deviceExecution,
    '@/utils/app-automation-report.mjs': { openAppExecutionReport() {} },
    '@/utils/websocket': { buildWebSocketUrl: () => '', issueWebSocketTicket: async () => '' },
    'vue-router': { useRouter: () => ({ push() {} }) },
    '@/stores/user': { useUserStore: () => store },
    '@/api/app-automation': {
      getTestCaseList: params => { calls.push(plain(params)); return getTestCaseList(params) },
      getAppProjects: async () => ({ data: [] }), getPackageList: async () => ({ data: [] }),
      deleteTestCase: async () => { throw new Error('No destructive action in list tests') },
      executeTestCase: async () => { throw new Error('No device action in list tests') },
      getExecutionList: async () => ({ data: [] }), getExecutionDetail: async () => ({}), stopExecution: async () => {}, getWsStatus: async () => ({}), getAppDevice: async () => ({}), batchExecuteTestCases: async () => {}
    }
  })
  t.after(h.dispose)
  return { ...h, store, calls }
}

for (const wrapped of [false, true]) {
  test(`APP list ignores a reversed prior-project response (${wrapped ? 'wrapped' : 'plain'}) and drops invalid batch selections`, async t => {
    const a = deferred()
    const h = await view(t, params => params.project === 1 ? a.promise : response(202, wrapped))
    h.state.form.value.projectId = 1
    h.state.selectedCases.value = [{ id: 101 }]
    const loadingA = h.state.loadTestCases()
    h.state.form.value.projectId = 2
    await h.state.loadTestCases()
    assert.deepEqual(plain(h.state.selectedCases.value), [])
    assert.deepEqual(plain(h.state.testCases.value).map(row => row.id), [202])
    a.resolve(response(101, wrapped))
    await loadingA
    assert.deepEqual(plain(h.state.testCases.value).map(row => row.id), [202])
    assert.equal(h.state.caseTotal.value, 1)
    assert.deepEqual(h.calls.map(call => call.project), [1, 2])
    h.state.handleSelectionChange([{ id: 101 }, { id: 202 }])
    assert.deepEqual(plain(h.state.selectedCases.value).map(row => row.id), [202])
  })
}

test('an obsolete APP failure or finally cannot clear a later in-flight page', async t => {
  const a = deferred()
  const b = deferred()
  const h = await view(t, params => params.project === 1 ? a.promise : b.promise)
  h.state.form.value.projectId = 1
  const loadingA = h.state.loadTestCases()
  h.state.form.value.projectId = 2
  const loadingB = h.state.loadTestCases()
  a.reject(new Error('Old request failed'))
  await loadingA
  assert.equal(h.state.loading.value, true)
  b.resolve(response(202))
  await loadingB
  assert.equal(h.state.loading.value, false)
  assert.deepEqual(plain(h.state.testCases.value).map(row => row.id), [202])
})

test('APP list drops results after a query or actor changes, or after disposal', async t => {
  for (const change of ['search', 'project', 'actor', 'dispose']) {
    const pending = deferred()
    const h = await view(t, () => pending.promise)
    h.state.form.value.projectId = 1
    const loading = h.state.loadTestCases()
    if (change === 'search') h.state.searchQuery.value = 'Different query'
    if (change === 'project') h.state.form.value.projectId = 2
    if (change === 'actor') h.store.user.id = 2
    if (change === 'dispose') h.dispose()
    pending.resolve(response(101))
    await loading
    assert.deepEqual(plain(h.state.testCases.value), [], change)
  }
})
