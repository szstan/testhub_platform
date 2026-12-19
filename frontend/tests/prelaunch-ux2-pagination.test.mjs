import assert from 'node:assert/strict'
import { test } from 'node:test'
import * as icons from '@element-plus/icons-vue'
import { loadSfcSetup, plain } from './helpers/sfc-setup.mjs'
import { fetchAllApiPages } from '../src/utils/api-test-case-pagination.mjs'
import * as uiContext from '../src/utils/ui-project-context.mjs'
const appHelpers = { getExecutionStatusType: status => status, getExecutionStatusText: status => status, getDisplayStatus: execution => execution.status, formatDateTime: value => value }
import * as devices from '../src/utils/app-automation-device-execution.mjs'

const rows = Array.from({ length: 201 }, (_, index) => ({ id: index + 1, name: `Option ${index + 1}`, package_name: `owned.app${index + 1}` }))
const page = (params, max = 100, values = rows) => {
  const size = Math.min(params?.page_size || 20, max)
  const number = params?.page || 1
  return { count: values.length, results: values.slice((number - 1) * size, number * size), next: number * size < values.length ? '?page=next' : null }
}

test('API report history reaches page two and can retry a failed page without stale rows', async t => {
  let fail = false
  const calls = []
  const h = await loadSfcSetup('src/views/api-testing/ReportView.vue', {
    '@/utils/api': { default: { get: async (_url, options = {}) => {
      const params = options.params || {}
      calls.push({ ...params })
      if (fail) throw new Error('offline')
      return { data: page(params, 100, rows.slice(0, 21)) }
    } } },
    dayjs: { default: () => ({ format: () => '' }) }
  })
  t.after(h.dispose)
  await h.state.loadReports()
  assert.equal(h.state.reports.value.length, 20)
  assert.ok(h.state.currentPage, 'report history exposes server paging')
  h.state.currentPage.value = 2
  await h.state.loadReports()
  assert.deepEqual(plain(h.state.reports.value).map(row => row.id), [21])
  assert.equal(h.state.total.value, 21)
  fail = true
  await h.state.loadReports()
  assert.deepEqual(plain(h.state.reports.value), [])
  assert.ok(h.state.loadError.value)
  fail = false
  await h.state.loadReports()
  assert.equal(h.state.loadError.value, '')
  assert.equal(h.state.reports.value[0].id, 21)
  assert.equal(calls.at(-1).page, 2)
})

const uiApi = (getUiProjects) => ({
  getUiProjects, createTestScript: async () => ({}), getElementTree: async () => ({ data: [] }), getElementGroupTree: async () => ({ data: [] }), validateElementLocator: async () => ({}),
  getTestScripts: async () => ({ data: [] }), updateTestScript: async () => ({}), deleteTestScript: async () => ({}),
  getElements: async () => ({ data: [] }), createElement: async () => ({}), updateElement: async () => ({}), deleteElement: async () => ({}), getElementDetail: async () => ({}), getLocatorStrategies: async () => ({ data: [] }),
  getPageObjects: async () => ({ data: [] }), createPageObject: async () => ({}), updatePageObject: async () => ({}), deletePageObject: async () => ({}), generatePageObjectCode: async () => ({}),
  getPageObjectElements: async () => ({ data: [] }), createPageObjectElement: async () => ({}), updatePageObjectElement: async () => ({}), deletePageObjectElement: async () => ({})
})
for (const component of ['scripts/ScriptEditorEnhanced', 'scripts/ScriptList', 'elements/ElementList', 'page-objects/PageObjectManager']) {
  test(`UI ${component} reaches project101 and rejects incomplete option pages`, async t => {
    let fail = false
    const h = await loadSfcSetup(`src/views/ui-automation/${component}.vue`, {
      '@element-plus/icons-vue': icons,
      '@/utils/ui-project-context.mjs': uiContext,
      '@/utils/script-download.mjs': { downloadScriptFile() {} },
      'vue-router': { useRouter: () => ({ push() {} }) },
      '@/api/ui_automation': uiApi(async params => { if (fail && params.page === 2) throw new Error('page2 offline'); return { data: page(params, 1000, rows.slice(0, 101)) } })
    })
    t.after(h.dispose)
    await h.state.loadProjects()
    assert.equal(h.state.projects.value.length, 101)
    assert.equal(h.state.projects.value.at(-1).id, 101)
    fail = true
    await h.state.loadProjects()
    assert.deepEqual(plain(h.state.projects.value), [])
    assert.equal(h.messages.at(-1).type, 'error')
  })
}

for (const wrapped of [false, true]) {
  test(`APP context options cross the100row cap (${wrapped ? 'wrapped' : 'plain'}) and fail closed`, async t => {
    let fail = false
    let deviceReads = 0
    const h = await loadSfcSetup('src/views/app-automation/test-cases/TestCaseList.vue', {
      '@element-plus/icons-vue': icons,
      '@/utils/api-test-case-pagination.mjs': { fetchAllApiPages },
      '@/utils/app-automation-helpers': appHelpers,
      '@/utils/app-automation-device-execution.mjs': devices,
      '@/utils/app-automation-report.mjs': { openAppExecutionReport() {} },
      '@/utils/websocket': { buildWebSocketUrl: () => '', issueWebSocketTicket: async () => '' },
      'vue-router': { useRouter: () => ({ push() {} }) },
      '@/stores/user': { useUserStore: () => ({ user: { id: 1 }, getSessionGeneration: () => 1 }) },
      '@/api/app-automation': {
        getAppProjects: async params => ({ data: page(params, 100, rows.slice(0, 101)) }),
        getPackageList: async params => { if (fail && params.page === 2) throw new Error('page2 offline'); const body = page(params, 100, rows.slice(0, 101)); return { data: wrapped ? { success: true, data: body } : body } },
        getTestCaseList: async () => ({ data: [] }), deleteTestCase: async () => {}, executeTestCase: async () => { throw new Error('No device action allowed') },
        getExecutionList: async () => ({ data: [] }), getExecutionDetail: async () => ({}), stopExecution: async () => {}, getWsStatus: async () => ({}),
        getAppDevice: async () => { deviceReads += 1; throw new Error('Do not probe after option failure') }, batchExecuteTestCases: async () => {}
      }
    })
    t.after(h.dispose)
    await h.state.loadProjectList()
    await h.state.loadPackages()
    assert.equal(h.state.projectList.value.length, 101)
    assert.equal(h.state.appPackages.value.at(-1).package_name, 'owned.app101')
    fail = true
    await h.state.loadPackages()
    assert.deepEqual(plain(h.state.appPackages.value), [])
    assert.equal(h.state.optionsLoadError.value, true)
    h.state.availableDevices.value = [{ id: 1, device_id: 'synthetic', status: 'online' }]
    h.state.form.value.deviceId = 1
    await h.state.runCase({ id: 1 })
    assert.equal(deviceReads, 1)
  })
}

test('KB lookup lists include row201 and a failed value page is explicit and retryable', async t => {
  let fail = false
  const methods = {}
  for (const resource of ['KB', 'KBCompany', 'KBPeriod', 'KBMetric', 'KBValue']) {
    methods[`get${resource}List`] = async params => {
      if (resource === 'KBValue' && fail && params.page === 2) throw new Error('page2 offline')
      return { data: page(params, 200) }
    }
    for (const action of ['create', 'update', 'delete']) methods[`${action}${resource}`] = async () => ({ data: {} })
  }
  Object.assign(methods, { exportKB: async () => {}, parseKBText: async () => {}, importKB: async () => {} })
  const h = await loadSfcSetup('src/views/llm-judge/KnowledgeBase.vue', {
    '@element-plus/icons-vue': icons,
    '@/utils/api-test-case-pagination.mjs': { fetchAllApiPages },
    '@/api/llm-judge': methods
  })
  t.after(h.dispose)
  await h.state.loadKBs()
  assert.equal(h.state.kbList.value.length, 201, JSON.stringify(plain(h.state.listErrors)))
  h.state.currentKbId.value = 1
  for (const [load, data] of [['loadCompanies', 'companies'], ['loadPeriods', 'periods'], ['loadMetrics', 'metrics'], ['loadValues', 'values']]) {
    await h.state[load]()
    assert.equal(h.state[data].value.length, 201, JSON.stringify(plain(h.state.listErrors)))
  }
  fail = true
  await h.state.loadValues()
  assert.ok(h.state.lookupLoadError.value)
  assert.deepEqual(plain(h.state.values.value), [])
  fail = false
  await h.state.loadValues()
  assert.equal(h.state.lookupLoadError.value, '')
  assert.equal(h.state.values.value.at(-1).id, 201)
})
