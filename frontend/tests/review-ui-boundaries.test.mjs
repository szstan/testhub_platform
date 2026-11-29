import assert from 'node:assert/strict'
import test from 'node:test'
import dayjs from 'dayjs'
import { deferred, loadSfcSetup, plain } from './helpers/sfc-setup.mjs'
import { fetchAllApiPages } from '../src/utils/api-test-case-pagination.mjs'

const icons = Object.fromEntries([
  'Folder', 'Link', 'Collection', 'Timer', 'VideoPlay', 'Setting', 'DataAnalysis',
  'Plus', 'Edit', 'Delete', 'Operation', 'Document', 'List', 'Refresh', 'Search', 'Sort'
].map(name => [name, {}]))
const stats = { project_count: 9, interface_count: 8, suite_count: 7, history_count: 6, case_count: 5 }

async function dashboard(t, methods) {
  const h = await loadSfcSetup('src/views/api-testing/Dashboard.vue', {
    '@element-plus/icons-vue': icons,
    '@/router': { default: { push() {} } },
    '@/api/api-testing': methods
  })
  t.after(h.dispose)
  return h
}

test('dashboard stats failure stays visibly failed while successful logs remain available', async t => {
  const h = await dashboard(t, {
    getDashboardStats: async () => { throw new Error('offline') },
    getOperationLogs: async () => ({ data: { results: [{ id: 1, description: 'Known log' }] } })
  })
  await h.state.loadDashboardData()
  assert.equal(h.state.statsError.value, 'apiTesting.dashboard.statsLoadFailed')
  assert.equal(h.state.projectCount.value, null)
  assert.equal(h.state.interfaceCount.value, null)
  assert.deepEqual(plain(h.state.operationLogs.value).map(row => row.id), [1])
  assert.equal(h.state.logsError.value, '')
  assert.equal(h.state.statsLoading.value, false)
  assert.equal(h.state.loading.value, false)
})

test('dashboard log failure does not erase successful stats and retry loads only logs', async t => {
  let statsCalls = 0
  let logsCalls = 0
  const h = await dashboard(t, {
    getDashboardStats: async () => { statsCalls += 1; return { data: stats } },
    getOperationLogs: async () => {
      logsCalls += 1
      if (logsCalls === 1) throw new Error('timeout')
      return { data: { results: [{ id: 2 }] } }
    }
  })
  await h.state.loadDashboardData()
  assert.equal(h.state.projectCount.value, 9)
  assert.equal(h.state.statsError.value, '')
  assert.equal(h.state.logsError.value, 'apiTesting.dashboard.logsLoadFailed')
  await h.state.loadLogs()
  assert.equal(h.state.logsError.value, '')
  assert.deepEqual(plain(h.state.operationLogs.value), [{ id: 2 }])
  assert.equal(statsCalls, 1)
  assert.equal(logsCalls, 2)
})

test('dashboard distinguishes a genuine empty account from a failed refresh and retains prior counts', async t => {
  let attempt = 0
  const h = await dashboard(t, {
    getDashboardStats: async () => {
      attempt += 1
      if (attempt === 2) throw new Error('offline')
      return { data: attempt === 1 ? stats : { project_count: 0, interface_count: 0, suite_count: 0, history_count: 0, case_count: 0 } }
    },
    getOperationLogs: async () => ({ data: { results: [] } })
  })
  await h.state.loadDashboardData()
  await h.state.loadStats()
  assert.equal(h.state.projectCount.value, 9)
  assert.notEqual(h.state.statsError.value, '')
  await h.state.loadStats()
  assert.equal(h.state.projectCount.value, 0)
  assert.equal(h.state.statsError.value, '')
  assert.equal(h.state.logsError.value, '')
})

test('dashboard section loading and retries are independent and duplicate retry is fenced', async t => {
  const gate = deferred()
  let calls = 0
  const h = await dashboard(t, {
    getDashboardStats: () => { calls += 1; return gate.promise },
    getOperationLogs: async () => { throw new Error('offline') }
  })
  const loading = h.state.loadDashboardData()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(h.state.loading.value, false)
  assert.equal(h.state.statsLoading.value, true)
  assert.notEqual(h.state.logsError.value, '')
  await h.state.loadStats()
  assert.equal(calls, 1)
  gate.resolve({ data: stats })
  await loading
  assert.equal(h.state.statsLoading.value, false)
  assert.equal(h.state.projectCount.value, 9)
})

async function suites(t, get, overrides = {}) {
  const methods = Object.fromEntries([
    'addTestSuiteCases', 'createTestSuite', 'deleteTestSuite', 'listTestSuiteCases',
    'listTestSuites', 'removeTestSuiteCase', 'reorderTestSuiteCases', 'updateTestSuite'
  ].map(name => [name, async () => ({ data: [] })]))
  const h = await loadSfcSetup('src/views/testsuites/TestSuiteList.vue', {
    '@/utils/api': { default: { get } },
    '@/utils/api-test-case-pagination.mjs': { fetchAllApiPages },
    '@/api/test-suites': { ...methods, ...overrides },
    '@element-plus/icons-vue': icons,
    dayjs: { default: dayjs }
  })
  t.after(h.dispose)
  return h
}
const firstPage = Array.from({ length: 100 }, (_, index) => ({ id: index + 1, title: `Case ${index + 1}` }))
const page = (rows, count, next = null) => ({ data: { results: rows, count, next } })

test('suite create and edit can select a case after the first hundred without losing selected IDs', async t => {
  const calls = []
  const h = await suites(t, async (url, { params }) => {
    calls.push({ url, ...params })
    return params.page === 1 ? page(firstPage, 101, '/testcases/?page=2') : page([{ id: 101, title: 'Later case' }], 101)
  })
  h.state.suiteForm.project_id = 7
  h.state.suiteForm.test_case_ids = [101, 2]
  await h.state.loadFormCases()
  assert.equal(h.state.formCases.value.length, 101)
  assert.equal(h.state.formCases.value.at(-1).id, 101)
  assert.deepEqual(plain(h.state.suiteForm.test_case_ids), [101, 2])
  assert.deepEqual(calls.map(row => row.page), [1, 2])
  assert.ok(calls.every(row => row.project === 7 && row.ordering === 'title,id'))
})

test('suite manage cases loads every option page and preserves the existing execution order', async t => {
  const additions = []
  const reorders = []
  const h = await suites(t, async (_url, { params }) => params.page === 1
    ? page(firstPage, 101, '/testcases/?page=2') : page([{ id: 101, title: 'Later case' }], 101), {
    listTestSuiteCases: async () => ({ data: [{ testcase_id: 101 }, { testcase_id: 2 }] }),
    addTestSuiteCases: async (...args) => additions.push(plain(args)),
    reorderTestSuiteCases: async (...args) => reorders.push(plain(args))
  })
  await h.state.openCasesDialog({ id: 3, project_id: 7 })
  assert.equal(h.state.caseOptions.value.length, 101)
  assert.deepEqual(plain(h.state.selectedCaseIds.value), [101, 2])
  h.state.selectedCaseIds.value.push(100)
  await h.state.saveCases()
  assert.deepEqual(additions, [[3, [100]]])
  assert.deepEqual(reorders[0], [3, [
    { test_case_id: 101, order: 0 }, { test_case_id: 2, order: 1 }, { test_case_id: 100, order: 2 }
  ]])
})

test('suite option pagination failure never publishes a partial first page', async t => {
  const h = await suites(t, async (_url, { params }) => {
    if (params.page === 2) throw new Error('offline')
    return page(firstPage, 101, '/testcases/?page=2')
  })
  h.state.suiteForm.project_id = 7
  h.state.suiteForm.test_case_ids = [101]
  await h.state.loadFormCases()
  assert.equal(h.state.formCases.value.length, 0)
  assert.deepEqual(plain(h.state.suiteForm.test_case_ids), [101])
  assert.equal(h.messages.at(-1).text, 'testSuite.loadCasesFailed')
  await h.state.openCasesDialog({ id: 3, project: { id: 7 } })
  assert.equal(h.state.casesDialogVisible.value, false)
  assert.equal(h.state.caseOptions.value.length, 0)
})

test('suite option pagination that stops advancing is rejected as incomplete', async t => {
  let calls = 0
  const h = await suites(t, async () => { calls += 1; return page(firstPage, 101, '/testcases/?page=2') })
  h.state.suiteForm.project_id = 7
  await h.state.loadFormCases()
  assert.equal(calls, 2)
  assert.equal(h.state.formCases.value.length, 0)
  assert.equal(h.messages.at(-1).type, 'error')
})

test('suite project switch clears old selections and discards the earlier request ACK', async t => {
  const gate = deferred()
  const h = await suites(t, async (_url, { params }) => params.project === 7
    ? gate.promise : page([{ id: 201, title: 'Other project case' }], 1))
  h.state.suiteForm.project_id = 7
  h.state.suiteForm.test_case_ids = [101]
  const old = h.state.loadFormCases()
  h.state.suiteForm.project_id = 8
  await h.state.onFormProjectChange()
  assert.deepEqual(plain(h.state.suiteForm.test_case_ids), [])
  gate.resolve(page([{ id: 101, title: 'Stale project case' }], 1))
  await old
  assert.deepEqual(plain(h.state.formCases.value).map(row => row.id), [201])
  assert.equal(h.state.casesLoading.value, false)
})

test('suite management cannot mutate membership while option discovery is incomplete', async t => {
  const gate = deferred()
  const mutations = []
  const h = await suites(t, () => gate.promise, {
    reorderTestSuiteCases: async (...args) => mutations.push(args)
  })
  const opening = h.state.openCasesDialog({ id: 3, project: { id: 7 } })
  assert.equal(h.state.casesLoading.value, true)
  await h.state.saveCases()
  assert.equal(mutations.length, 0)
  gate.resolve(page([], 0))
  await opening
  assert.equal(h.state.casesLoading.value, false)
})

test('suite project options also follow all pages', async t => {
  const h = await suites(t, async (_url, { params }) => params.page === 1
    ? page([{ id: 1, name: 'First project' }], 2, '/projects/?page=2')
    : page([{ id: 2, name: 'Second project' }], 2))
  await h.state.fetchProjects()
  assert.deepEqual(plain(h.state.projects.value).map(row => row.id), [1, 2])
})
